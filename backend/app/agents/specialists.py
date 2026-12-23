"""The specialised agents. Each is a LangGraph node: (state) -> partial state update.

Every agent has an LLM path (Gemini) and a deterministic heuristic path. The
heuristic path is also used as the fallback if a Gemini call fails.
"""
from __future__ import annotations

import json
import re

from app.agents.react import run_react
from app.agents.state import ContractState, trace
from app.agents.taxonomy import (
    CLAUSE_TYPES, CONTRACT_TYPE_SIGNALS, PLAYBOOK, REDLINE_TEMPLATES, SEVERITY_WEIGHT,
    STANDARD_CLAUSES, find_durations, score_clause_types,
)
from app.config import get_settings
from app.graphrag.store import get_graph_store
from app.llm.provider import cosine, get_llm

_SENT_SPLIT = re.compile(r"(?<=[.;])\s+(?=[A-Z(])")
_HEADING = re.compile(
    r"^\s*(?:(?:section|article|clause)\s+)?(\d+(?:\.\d+)*|[IVXLC]+)[.)]?\s+([A-Z][A-Za-z ,&/\-']{2,80})\.?\s*$"
    r"|^\s*([A-Z][A-Z ,&/\-']{3,80})\s*$",
    re.I,
)


def _done(state: ContractState, name: str) -> list[str]:
    return [*[c for c in state.get("completed", []) if c != name], name]


# =================================================================== 1. parser
def document_parser(state: ContractState) -> dict:
    """Segments raw contract text into numbered sections with headings."""
    lines = state["text"].splitlines()
    sections: list[dict] = []
    current = {"heading": "Preamble", "lines": []}
    for line in lines:
        m = _HEADING.match(line) if len(line) < 100 else None
        if m and (m.group(2) or (m.group(3) and m.group(3).isupper())):
            if any(l.strip() for l in current["lines"]):
                sections.append(current)
            current = {"heading": (m.group(2) or m.group(3)).strip().title(), "lines": []}
        else:
            current["lines"].append(line)
    if any(l.strip() for l in current["lines"]):
        sections.append(current)

    if len(sections) <= 1:  # no headings: fall back to paragraph chunks
        paras = [p.strip() for p in re.split(r"\n\s*\n", state["text"]) if p.strip()]
        sections = [{"heading": f"Paragraph {i + 1}", "lines": [p]} for i, p in enumerate(paras)]

    out = [
        {"index": i, "heading": s["heading"], "text": " ".join(" ".join(s["lines"]).split())}
        for i, s in enumerate(sections)
    ]
    return {"sections": out, "completed": _done(state, "document_parser"),
            "trace": [trace("document_parser", f"Segmented contract into {len(out)} sections.")]}


# ========================================================= 2. metadata extractor
def _heuristic_metadata(text: str, title: str) -> dict:
    low = (title + " " + text[:3000]).lower()
    ctype = "unknown"
    for name, pats in CONTRACT_TYPE_SIGNALS:
        if any(re.search(p, low) for p in pats):
            ctype = name
            break
    parties: list[str] = []
    m = re.search(r"between\s+(.+?)\s*(?:\(|,)\s*.*?\band\s+(.+?)\s*(?:\(|,)", text[:2500], re.S | re.I)
    if m:
        parties = [" ".join(p.split()).strip(' "') for p in (m.group(1), m.group(2))]
        parties = [p[:120] for p in parties if 2 < len(p) < 150]
    law = None
    lm = re.search(r"governed by[^.]*?laws? of (?:the )?(?:state of )?([A-Z][A-Za-z ]+?)(?:[,.;]| without| and)", text)
    if lm:
        law = lm.group(1).strip()
    dm = re.search(
        r"(?:effective|dated|as of)[^.]{0,40}?((?:January|February|March|April|May|June|July|August|September|"
        r"October|November|December) \d{1,2}, \d{4}|\d{4}-\d{2}-\d{2})", text, re.I)
    term_months = None
    tm = re.search(r"(?:initial term|term of)[^.]{0,60}?(\w+)\s*(?:\((\d+)\))?\s*(year|month)s?", text, re.I)
    if tm:
        n = find_durations(tm.group(0), tm.group(3) + "s?")
        if n:
            term_months = n[0] * (12 if tm.group(3).lower() == "year" else 1)
    value = re.search(r"\$\s?([\d,]+(?:\.\d+)?)", text)
    return {
        "contract_type": ctype, "parties": parties, "governing_law": law,
        "effective_date": dm.group(1) if dm else None, "term_months": term_months,
        "headline_value": f"${value.group(1)}" if value else None,
    }


def metadata_extractor(state: ContractState) -> dict:
    """Extracts contract type, parties, effective date, term and governing law."""
    llm = get_llm()
    fallback = lambda: _heuristic_metadata(state["text"], state.get("title", ""))
    meta = llm.generate_json(
        "Extract contract metadata as JSON with keys contract_type (one of nda, msa, saas, employment, supply, "
        "license, lease, unknown), parties (list of legal names), governing_law, effective_date, term_months (int), "
        f"headline_value.\n\nCONTRACT:\n{state['text'][:12000]}",
        fallback=fallback,
    )
    if not isinstance(meta, dict):
        meta = fallback()
    base = fallback()
    meta = {**base, **{k: v for k, v in meta.items() if v}}
    return {"metadata": meta, "completed": _done(state, "metadata_extractor"),
            "trace": [trace("metadata_extractor",
                            f"Type={meta.get('contract_type')}, parties={meta.get('parties')}, "
                            f"law={meta.get('governing_law')}")]}


# ===================================================== 3. clause extractor (ReAct)
def clause_extractor(state: ContractState) -> dict:
    """ReAct agent: plans over the document with tools to locate and record clauses."""
    sections = state["sections"]
    focus = state.get("focus_clause_types") or []
    recorded: dict[tuple, dict] = {(c["clause_type"], c["position"]): c for c in state.get("clauses", [])}

    def list_sections(_=None):
        return [f"{s['index']}: {s['heading']}" for s in sections]

    def read_section(i):
        s = sections[int(i)]
        return s["text"][:2500]

    def keyword_search(ctype):
        sig = CLAUSE_TYPES.get(ctype)
        if not sig:
            return f"unknown clause type {ctype}"
        hits = []
        for s in sections:
            for sent in _SENT_SPLIT.split(s["text"]):
                if any(re.search(p, sent.lower()) for p in sig["body"]):
                    hits.append({"section": s["index"], "sentence": sent[:400]})
        return hits[:5]

    def record_clause(arg):
        items = arg if isinstance(arg, list) else [arg]
        n = 0
        for a in items:
            if isinstance(a, str):
                a = json.loads(a)
            ctype = a.get("clause_type")
            if ctype not in CLAUSE_TYPES:
                continue
            idx = int(a.get("section_index", 0))
            sec = sections[idx]
            text = a.get("text") or sec["text"]
            recorded[(ctype, idx)] = {
                "clause_type": ctype, "heading": sec["heading"], "text": text, "position": idx,
                "confidence": float(a.get("confidence", 0.7)), "attributes": {},
            }
            n += 1
        return f"recorded {n} clause(s)"

    def policy():
        yield {"thought": "First I need an overview of the document structure.", "action": "list_sections",
               "action_input": None}
        for s in sections:
            scores = score_clause_types(s["heading"], s["text"])
            yield {"thought": f"Inspect section {s['index']} '{s['heading']}' to see which clause it contains.",
                   "action": "read_section", "action_input": s["index"]}
            if not scores:
                continue
            best = max(scores.values())
            picks = [t for t, v in scores.items() if v >= max(best - 1, 1.0) and (v >= 3 or v == best)]
            payload = [{"clause_type": t, "section_index": s["index"],
                        "confidence": round(min(0.95, 0.45 + 0.12 * scores[t]), 2)} for t in picks[:3]]
            yield {"thought": f"Section matches {', '.join(picks[:3])}; recording.",
                   "action": "record_clause", "action_input": payload}
        for ctype in focus:
            yield {"thought": f"Reviewer asked me to look again for '{ctype}'. Search sentence-level signals.",
                   "action": "keyword_search", "action_input": ctype}
            hits = keyword_search(ctype)
            if isinstance(hits, list) and hits:
                h = hits[0]
                yield {"thought": f"Found evidence of {ctype} in section {h['section']}.",
                       "action": "record_clause",
                       "action_input": {"clause_type": ctype, "section_index": h["section"],
                                        "text": h["sentence"], "confidence": 0.55}}

    goal = (
        "Identify every legal clause in the contract and record it with record_clause. Clause types: "
        + ", ".join(CLAUSE_TYPES)
        + (f". The reviewer flagged these as possibly missed, search for them explicitly: {focus}" if focus else "")
    )
    steps = run_react(
        goal,
        tools={"list_sections": list_sections, "read_section": read_section,
               "keyword_search": keyword_search, "record_clause": record_clause},
        tool_docs={
            "list_sections": "no input; returns 'index: heading' lines",
            "read_section": "input: section index (int); returns its text",
            "keyword_search": "input: clause type; returns matching sentences with section index",
            "record_clause": "input: {clause_type, section_index, confidence, text?} or a list of them",
            "finish": "no input; call when every clause is recorded",
        },
        policy=policy, max_steps=get_settings().react_max_steps * (2 if not focus else 3),
        agent_name="clause_extractor",
    )
    clauses = sorted(recorded.values(), key=lambda c: (c["position"], c["clause_type"]))
    react_trace = [trace("clause_extractor", s["thought"], action=s["action"],
                         observation=str(s["observation"])[:200]) for s in steps
                   if s["action"] in ("record_clause", "keyword_search", "list_sections", "finish")]
    return {"clauses": clauses, "focus_clause_types": [], "completed": _done(state, "clause_extractor"),
            "trace": react_trace + [trace("clause_extractor",
                                          f"ReAct loop finished in {len(steps)} steps; {len(clauses)} clauses.")]}


# ===================================================== 4. clause classifier
def _attributes(ctype: str, text: str) -> dict:
    low = text.lower()
    a: dict = {}
    days = find_durations(text, r"days?")
    months = find_durations(text, r"months?")
    years = find_durations(text, r"years?")
    if days:
        a["days"] = days
    if months:
        a["months"] = months
    if years:
        a["years"] = years
    hours = find_durations(text, r"hours?")
    if hours:
        a["hours"] = hours
    a["mutual"] = bool(re.search(r"\beach party\b|\beither party\b|\bmutual", low))
    if ctype == "limitation_of_liability":
        a["capped"] = bool(re.search(r"shall not exceed|limited to|aggregate liability", low)) and "unlimited" not in low
        a["excludes_consequential"] = "consequential" in low
    if ctype == "payment":
        net = re.search(r"net\s*(\d+)", low)
        if net:
            a.setdefault("days", []).insert(0, int(net.group(1)))
    if ctype == "termination":
        a["for_convenience"] = "convenience" in low
    return a


def clause_classifier(state: ContractState) -> dict:
    """Refines clause types, merges duplicates and extracts structured attributes."""
    llm = get_llm()
    clauses = []
    seen = set()
    for c in state.get("clauses", []):
        key = (c["clause_type"], c["text"][:80])
        if key in seen:
            continue
        seen.add(key)
        clauses.append({**c, "attributes": {**c.get("attributes", {}), **_attributes(c["clause_type"], c["text"])}})

    if not llm.is_mock and clauses:
        payload = [{"i": i, "type": c["clause_type"], "text": c["text"][:500]} for i, c in enumerate(clauses)]
        res = llm.generate_json(
            "For each clause verify the clause_type (allowed: " + ", ".join(CLAUSE_TYPES) + ") and give a "
            'confidence 0-1. Return JSON list [{"i": int, "type": str, "confidence": float}].\n'
            + json.dumps(payload),
            fallback=lambda: [],
        )
        for r in res if isinstance(res, list) else []:
            try:
                c = clauses[int(r["i"])]
                if r.get("type") in CLAUSE_TYPES:
                    c["clause_type"] = r["type"]
                c["confidence"] = float(r.get("confidence", c["confidence"]))
            except (KeyError, ValueError, IndexError, TypeError):
                continue
    types = sorted({c["clause_type"] for c in clauses})
    return {"clauses": clauses, "completed": _done(state, "clause_classifier"),
            "trace": [trace("clause_classifier", f"Classified {len(clauses)} clauses across {len(types)} types.")]}


# ===================================================== 5. obligation extractor
def obligation_extractor(state: ContractState) -> dict:
    """Pulls out who must do what, by when."""
    obligations = []
    for s in state["sections"]:
        for sent in _SENT_SPLIT.split(s["text"]):
            m = re.search(r"\b(shall not|shall|must|agrees to|will not)\b", sent)
            if not m or len(sent) < 25:
                continue
            subj = sent[: m.start()].strip()
            subj = re.sub(r"^(?:\d+(?:\.\d+)*\s*)", "", subj)[-60:] or "Party"
            deadline = re.search(r"within\s+[\w\-]+\s*(?:\(\d+\))?\s*(?:business\s+|calendar\s+)?(days|months|hours)", sent, re.I)
            obligations.append({
                "obligor": subj, "kind": "prohibition" if "not" in m.group(1) else "obligation",
                "text": sent[:300], "deadline": deadline.group(0) if deadline else None, "section": s["heading"],
            })
    return {"obligations": obligations[:60], "completed": _done(state, "obligation_extractor"),
            "trace": [trace("obligation_extractor", f"Found {len(obligations)} obligations/prohibitions.")]}


# ===================================================== 6. risk assessor (+ self-reflection)
def _rule_risks(state: ContractState) -> list[dict]:
    meta = state.get("metadata", {})
    ctype = meta.get("contract_type", "unknown")
    by_type: dict[str, list[dict]] = {}
    for c in state.get("clauses", []):
        by_type.setdefault(c["clause_type"], []).append(c)
    risks: list[dict] = []

    def add(ct, sev, title, desc, evidence=""):
        risks.append({"clause_type": ct, "severity": sev, "title": title, "description": desc,
                      "evidence": evidence[:400], "source_agent": "risk_assessor"})

    for c in by_type.get("limitation_of_liability", []):
        low = c["text"].lower()
        if "unlimited" in low or "shall not be limited" in low:
            add("limitation_of_liability", "critical", "Unlimited liability exposure",
                "Liability is expressly unlimited, exposing the company to uncapped damages.", c["text"])
        elif not c["attributes"].get("capped"):
            add("limitation_of_liability", "high", "Liability cap is unclear",
                "The clause does not set a clear monetary cap on liability.", c["text"])
        if not c["attributes"].get("excludes_consequential"):
            add("limitation_of_liability", "medium", "Consequential damages not excluded",
                "Indirect and consequential damages are not excluded.", c["text"])
    if "limitation_of_liability" not in by_type and ctype in ("msa", "saas", "supply", "license"):
        add("limitation_of_liability", "high", "No limitation of liability",
            "The contract has no limitation of liability clause.")

    for c in by_type.get("indemnification", []):
        low = c["text"].lower()
        if ("any and all" in low or "all claims" in low) and not c["attributes"].get("mutual"):
            add("indemnification", "high", "Broad one-sided indemnity",
                "Indemnity covers 'any and all' claims and only one party indemnifies.", c["text"])

    for c in by_type.get("termination", []):
        low = c["text"].lower()
        days = c["attributes"].get("days", [])
        if re.search(r"at any time(?: and)? without (?:prior )?notice", low) or (
            c["attributes"].get("for_convenience") and days and min(days) < 30):
            add("termination", "high", "Short or no-notice termination",
                "Counterparty can terminate on very short notice, creating revenue/continuity risk.", c["text"])
        elif not c["attributes"].get("mutual") and "convenience" in low:
            add("termination", "medium", "One-sided termination for convenience",
                "Only one party may terminate for convenience.", c["text"])

    for c in by_type.get("auto_renewal", []):
        days = c["attributes"].get("days", [])
        if days and max(days) > PLAYBOOK["max_renewal_notice_days"]:
            add("auto_renewal", "medium", "Long non-renewal notice window",
                f"Auto-renews unless notice is given {max(days)} days in advance.", c["text"])
        else:
            add("auto_renewal", "low", "Automatic renewal", "Contract renews automatically; track the notice date.",
                c["text"])

    for c in by_type.get("payment", []):
        days = c["attributes"].get("days", [])
        if days and max(days) > PLAYBOOK["max_payment_days"]:
            add("payment", "medium", "Extended payment terms",
                f"Payment terms of {max(days)} days exceed the {PLAYBOOK['max_payment_days']}-day policy.", c["text"])
        m = re.search(r"(\d+(?:\.\d+)?)\s*%\s*per\s*month", c["text"].lower())
        if m and float(m.group(1)) > 1.5:
            add("payment", "medium", "High late-payment interest", f"Late interest of {m.group(1)}% per month.",
                c["text"])

    for c in by_type.get("non_compete", []):
        months = c["attributes"].get("months", []) + [y * 12 for y in c["attributes"].get("years", [])]
        if months and max(months) > PLAYBOOK["max_non_compete_months"]:
            add("non_compete", "high", "Overly long restrictive covenant",
                f"Restriction lasts {max(months)} months, beyond the {PLAYBOOK['max_non_compete_months']}-month limit "
                "and may be unenforceable or harmful.", c["text"])

    for c in by_type.get("intellectual_property", []):
        low = c["text"].lower()
        if "hereby assigns" in low and ("pre-existing" in low or "all intellectual property" in low) and \
                "retain" not in low:
            add("intellectual_property", "high", "Broad IP assignment",
                "All IP, potentially including pre-existing IP, is assigned to the counterparty.", c["text"])

    for c in by_type.get("warranty", []):
        if re.search(r"\bas is\b", c["text"].lower()):
            add("warranty", "medium", "Warranties disclaimed ('as is')",
                "Provider disclaims all warranties; limited recourse for defects.", c["text"])

    for c in by_type.get("confidentiality", []):
        if re.search(r"perpetu|indefinite", c["text"].lower()):
            add("confidentiality", "low", "Perpetual confidentiality",
                "Confidentiality obligations never expire, increasing compliance burden.", c["text"])

    for c in by_type.get("data_protection", []):
        low = c["text"].lower()
        if "privacy policy" in low or "from time to time" in low:
            add("data_protection", "medium", "Data processing under vendor's own policy",
                "Personal data handling is governed by a policy the vendor can change unilaterally; no DPA.",
                c["text"])
        if re.search(r"breach", low) and any(d > 72 for d in c["attributes"].get("hours", [])):
            add("data_protection", "medium", "Slow breach notification", "Breach notice exceeds 72 hours.", c["text"])

    if ctype in ("msa", "saas") and "data_protection" not in by_type:
        add("data_protection", "high", "No data protection terms",
            "Personal data may be processed without GDPR/DPA commitments.")
    if "governing_law" not in by_type:
        add("governing_law", "low", "Governing law not specified", "No choice-of-law clause was found.")
    if "force_majeure" not in by_type and ctype in ("supply", "msa"):
        add("force_majeure", "low", "No force majeure", "No relief for events beyond reasonable control.")
    return risks


def _reflect_on_risks(risks: list[dict], text: str) -> tuple[list[dict], list[str]]:
    """Self-reflection: drop findings whose evidence isn't in the contract; de-duplicate."""
    notes, kept, seen = [], [], set()
    norm_text = " ".join(text.split()).lower()
    for r in risks:
        key = (r["clause_type"], r["title"].lower())
        if key in seen:
            notes.append(f"Removed duplicate finding '{r['title']}'.")
            continue
        ev = " ".join((r.get("evidence") or "").split()).lower()
        if ev and ev[:60] not in norm_text:
            notes.append(f"Dropped '{r['title']}': evidence not found verbatim in the contract.")
            continue
        if r.get("severity") not in SEVERITY_WEIGHT:
            r["severity"] = "medium"
            notes.append(f"Normalised severity of '{r['title']}'.")
        seen.add(key)
        kept.append(r)
    return kept, notes


def risk_assessor(state: ContractState) -> dict:
    """Scores risk per clause using rules + Gemini, then self-reflects on its own findings."""
    llm = get_llm()
    risks = _rule_risks(state)
    if not llm.is_mock:
        payload = [{"type": c["clause_type"], "text": c["text"][:700]} for c in state.get("clauses", [])]
        extra = llm.generate_json(
            "You are a senior contract lawyer reviewing for the company's side. Identify risks NOT already listed. "
            'Return a JSON list of {"clause_type","severity"(low|medium|high|critical),"title","description",'
            '"evidence"(verbatim quote)}.\nAlready found: '
            + json.dumps([r["title"] for r in risks]) + "\nCLAUSES:\n" + json.dumps(payload)[:14000],
            fallback=lambda: [],
        )
        for r in extra if isinstance(extra, list) else []:
            if isinstance(r, dict) and r.get("title"):
                risks.append({"clause_type": r.get("clause_type", "general"), "severity": r.get("severity", "medium"),
                              "title": r["title"], "description": r.get("description", ""),
                              "evidence": r.get("evidence", ""), "source_agent": "risk_assessor(gemini)"})
    risks, notes = _reflect_on_risks(risks, state["text"])
    risks.sort(key=lambda r: -SEVERITY_WEIGHT[r["severity"]])
    t = [trace("risk_assessor", f"Identified {len(risks)} risks.")]
    t += [trace("risk_assessor", f"Self-reflection: {n}", kind="reflection") for n in notes]
    if not notes:
        t.append(trace("risk_assessor", "Self-reflection: all findings grounded in contract text.", kind="reflection"))
    return {"risks": risks, "completed": _done(state, "risk_assessor"), "trace": t}


# ===================================================== 7. compliance checker
def compliance_checker(state: ContractState) -> dict:
    """Checks the contract against the company playbook (required clauses, approved law)."""
    meta = state.get("metadata", {})
    ctype = meta.get("contract_type", "unknown")
    required = PLAYBOOK["required_clauses"].get(ctype, PLAYBOOK["required_clauses"]["default"])
    present = {c["clause_type"] for c in state.get("clauses", [])}
    checks = [{"rule": f"Required clause: {r.replace('_', ' ')}", "passed": r in present, "clause_type": r}
              for r in required]
    law = (meta.get("governing_law") or "").lower()
    if law:
        ok = any(a in law for a in PLAYBOOK["approved_governing_law"])
        checks.append({"rule": f"Governing law approved ({meta.get('governing_law')})", "passed": ok,
                       "clause_type": "governing_law"})
    failed = [c for c in checks if not c["passed"]]
    return {"compliance": checks, "completed": _done(state, "compliance_checker"),
            "trace": [trace("compliance_checker",
                            f"{len(checks) - len(failed)}/{len(checks)} playbook checks passed for '{ctype}'.")]}


# ===================================================== 8. precedent retriever (GraphRAG)
KEY_TYPES = ["limitation_of_liability", "indemnification", "termination", "payment", "confidentiality",
             "intellectual_property", "data_protection", "auto_renewal", "non_compete", "warranty", "governing_law"]


def precedent_retriever(state: ContractState) -> dict:
    """GraphRAG: vector search in Neo4j for similar clauses in other contracts + graph context."""
    store = get_graph_store()
    llm = get_llm()
    targets = []
    for c in state.get("clauses", []):
        if c["clause_type"] in KEY_TYPES and c["clause_type"] not in {t["clause_type"] for t in targets}:
            targets.append(c)
    if not targets:
        return {"precedents": [], "completed": _done(state, "precedent_retriever"),
                "trace": [trace("precedent_retriever", "No key clauses to look up.")]}
    vecs = llm.embed([t["text"] for t in targets])
    precedents = []
    for c, v in zip(targets, vecs):
        hits = store.vector_search(v, 3, clause_type=c["clause_type"], exclude_contract=state.get("contract_id"))
        for h in hits:
            ctx = store.clause_context(h["clause_id"])
            h["contract_risk"] = ctx.get("contract_risk")
            h["risks"] = ctx.get("risks", [])
            h["text"] = h["text"][:600]
        precedents.append({"clause_type": c["clause_type"], "query_text": c["text"][:600], "matches": hits})
    n = sum(len(p["matches"]) for p in precedents)
    return {"precedents": precedents, "completed": _done(state, "precedent_retriever"),
            "trace": [trace("precedent_retriever",
                            f"Retrieved {n} precedent clauses for {len(targets)} clause types via {store.backend}.")]}


# ===================================================== 9. clause comparator
def _diff_points(a: str, b: str) -> list[str]:
    pts = []
    la, lb = a.lower(), b.lower()
    na, nb = set(re.findall(r"\d+", la)), set(re.findall(r"\d+", lb))
    if na != nb and (na or nb):
        pts.append(f"Numeric terms differ ({', '.join(sorted(na)) or 'none'} vs standard {', '.join(sorted(nb)) or 'none'}).")
    for term in ["mutual", "each party", "either party", "reasonable", "exceed", "consequential", "gross negligence",
                 "written notice", "cure", "unlimited", "any and all", "perpetual", "as is"]:
        if (term in la) != (term in lb):
            pts.append(f"'{term}' {'present' if term in la else 'missing'} compared with the standard.")
    return pts[:6]


def clause_comparator(state: ContractState) -> dict:
    """Compares each key clause to the company standard and to the closest precedent."""
    llm = get_llm()
    rows = []
    by_type = {}
    for c in state.get("clauses", []):
        by_type.setdefault(c["clause_type"], c)
    prec = {p["clause_type"]: p for p in state.get("precedents", [])}
    types = [t for t in by_type if t in STANDARD_CLAUSES]
    if types:
        vecs = llm.embed([by_type[t]["text"] for t in types] + [STANDARD_CLAUSES[t] for t in types])
        n = len(types)
        for i, t in enumerate(types):
            sim = cosine(vecs[i], vecs[n + i])
            best = (prec.get(t) or {}).get("matches") or []
            rows.append({
                "clause_type": t,
                "similarity_to_standard": round(sim, 3),
                "deviation": "high" if sim < 0.35 else "medium" if sim < 0.6 else "low",
                "differences": _diff_points(by_type[t]["text"], STANDARD_CLAUSES[t]),
                "closest_precedent": {"contract_title": best[0]["contract_title"], "score": round(best[0]["score"], 3)}
                if best else None,
            })
    if not llm.is_mock and rows:
        notes = llm.generate_json(
            "For each clause, explain in one sentence how it deviates from the standard. Return JSON "
            '{"<clause_type>": "<sentence>"}.\n'
            + json.dumps({t: {"clause": by_type[t]["text"][:500], "standard": STANDARD_CLAUSES[t]} for t in types}),
            fallback=lambda: {},
        )
        for r in rows:
            if isinstance(notes, dict) and notes.get(r["clause_type"]):
                r["differences"].insert(0, notes[r["clause_type"]])
    high = sum(1 for r in rows if r["deviation"] == "high")
    return {"comparisons": rows, "completed": _done(state, "clause_comparator"),
            "trace": [trace("clause_comparator", f"Compared {len(rows)} clauses with the playbook; {high} high deviation.")]}


# ===================================================== 10. negotiation advisor
def negotiation_advisor(state: ContractState) -> dict:
    """Drafts redlines and negotiation positions for material risks."""
    llm = get_llm()
    recs = []
    for r in state.get("risks", []):
        if r["severity"] not in ("high", "critical", "medium"):
            continue
        template = REDLINE_TEMPLATES.get(r["clause_type"])
        fallback_text = (f"Propose replacing with company-standard language: \"{template}\"" if template
                         else "Request that the counterparty narrow this provision to market-standard terms.")
        recs.append({"clause_type": r["clause_type"], "risk": r["title"], "priority": r["severity"],
                     "recommendation": fallback_text, "fallback_position": template})
    if not llm.is_mock and recs:
        out = llm.generate_json(
            "Write a concise negotiation recommendation (max 2 sentences) for each risk. Return JSON list of strings "
            "in the same order.\n" + json.dumps([{"risk": r["risk"], "type": r["clause_type"]} for r in recs]),
            fallback=lambda: [],
        )
        if isinstance(out, list):
            for r, txt in zip(recs, out):
                if isinstance(txt, str) and txt:
                    r["recommendation"] = txt
    risks = [dict(r) for r in state.get("risks", [])]
    rec_by_title = {r["risk"]: r["recommendation"] for r in recs}
    for r in risks:
        r["recommendation"] = rec_by_title.get(r["title"], r.get("recommendation", "Monitor."))
    return {"recommendations": recs, "risks": risks, "completed": _done(state, "negotiation_advisor"),
            "trace": [trace("negotiation_advisor", f"Drafted {len(recs)} negotiation recommendations.")]}


# ===================================================== 11. reflection critic
def reflection_critic(state: ContractState) -> dict:
    """Self-reflection over the whole analysis; can send work back to other agents."""
    max_rounds = get_settings().max_reflection_rounds
    rnd = state.get("reflection_round", 0)
    critique, requests = [], []
    present = {c["clause_type"] for c in state.get("clauses", [])}

    failed = [c["clause_type"] for c in state.get("compliance", []) if not c["passed"]
              and c["clause_type"] not in present]
    # Only ask for clauses that have some textual signal: avoids endless loops on truly missing clauses.
    text = state["text"].lower()
    missed = [t for t in failed if any(re.search(p, text) for p in CLAUSE_TYPES.get(t, {}).get("body", []))]
    if missed:
        critique.append(f"Clauses {missed} appear in the text but were not extracted.")
        requests.append({"agent": "clause_extractor", "reason": "possible missed clauses", "focus": missed})

    low_conf = [c for c in state.get("clauses", []) if c["confidence"] < 0.5]
    if low_conf:
        critique.append(f"{len(low_conf)} clauses have low confidence (<0.5).")

    ungrounded = [r for r in state.get("risks", []) if r["severity"] in ("high", "critical")
                  and not r.get("evidence") and r["clause_type"] in present]
    if ungrounded:
        critique.append(f"{len(ungrounded)} high-severity risks lack evidence quotes.")
        requests.append({"agent": "risk_assessor", "reason": "add evidence to high-severity findings"})

    llm = get_llm()
    if not llm.is_mock:
        verdict = llm.generate_json(
            "You are reviewing an AI contract analysis for gaps or errors. Reply JSON "
            '{"issues": [str], "rerun": [agent names from clause_extractor, risk_assessor]}.\n'
            + json.dumps({"clause_types": sorted(present), "risks": [r["title"] for r in state.get("risks", [])],
                          "compliance_failures": failed})[:8000],
            fallback=lambda: {"issues": [], "rerun": []},
        )
        if isinstance(verdict, dict):
            critique += [str(i) for i in verdict.get("issues", [])][:5]
            for a in verdict.get("rerun", []):
                if a in ("clause_extractor", "risk_assessor") and a not in [r["agent"] for r in requests]:
                    requests.append({"agent": a, "reason": "LLM critic request"})

    if rnd >= max_rounds:
        if requests:
            critique.append(f"Reflection budget ({max_rounds}) reached; accepting current analysis.")
        requests = []

    update: dict = {"critique": critique, "reflection_round": rnd + (1 if requests else 0),
                    "revision_requests": requests}
    if requests:
        update["focus_clause_types"] = next((r.get("focus", []) for r in requests if r.get("focus")), [])
        update["completed"] = state.get("completed", [])  # supervisor resets dependants
        msg = f"Round {rnd + 1}: requesting revisions from {[r['agent'] for r in requests]}."
    else:
        update["completed"] = _done(state, "reflection_critic")
        msg = "Analysis accepted." + (f" Notes: {'; '.join(critique)}" if critique else "")
    update["trace"] = [trace("reflection_critic", msg, kind="reflection")]
    return update


# ===================================================== 12. summarizer
def summarizer(state: ContractState) -> dict:
    """Computes the overall risk score and writes the executive summary."""
    risks = state.get("risks", [])
    raw = sum(SEVERITY_WEIGHT[r["severity"]] for r in risks)
    failed = sum(1 for c in state.get("compliance", []) if not c["passed"])
    score = round(min(100.0, raw * 2.5 + failed * 4), 1)
    level = "critical" if score >= 75 else "high" if score >= 50 else "medium" if score >= 25 else "low"
    meta = state.get("metadata", {})

    def fallback():
        top = "; ".join(f"{r['title']} ({r['severity']})" for r in risks[:4]) or "no material risks"
        parties = " and ".join(meta.get("parties") or []) or "the parties"
        return (
            f"{state.get('title', 'This contract')} is a {meta.get('contract_type', 'commercial').upper()} between "
            f"{parties}"
            + (f", governed by {meta['governing_law']} law" if meta.get("governing_law") else "")
            + f". {len(state.get('clauses', []))} clauses and {len(state.get('obligations', []))} obligations were "
            f"extracted. Overall risk is {level.upper()} ({score}/100). Key issues: {top}. "
            f"{failed} playbook check(s) failed."
        )

    summary = get_llm().generate_text(
        "Write a 4-6 sentence executive summary of this contract review for a general counsel.\n"
        + json.dumps({"title": state.get("title"), "metadata": meta, "risk_score": score, "risk_level": level,
                      "risks": [{k: r[k] for k in ("title", "severity")} for r in risks[:10]],
                      "compliance_failures": [c["rule"] for c in state.get("compliance", []) if not c["passed"]]}),
        fallback=fallback,
    )
    return {"summary": summary, "risk_score": score, "risk_level": level,
            "completed": _done(state, "summarizer"),
            "trace": [trace("summarizer", f"Risk score {score} ({level}).")]}


# ===================================================== 13. knowledge graph builder
def graph_builder(state: ContractState) -> dict:
    """Persists results to PostgreSQL and writes the contract into the Neo4j knowledge graph."""
    from app.services.persistence import persist_analysis

    info = persist_analysis(state)
    return {"persisted": info, "completed": _done(state, "graph_builder"),
            "trace": [trace("graph_builder",
                            f"Stored {info['clauses']} clauses / {info['risks']} risks; graph={info['graph_backend']}, "
                            f"{info['similar_links']} SIMILAR_TO links.")]}


AGENTS = {
    "document_parser": document_parser,
    "metadata_extractor": metadata_extractor,
    "clause_extractor": clause_extractor,
    "clause_classifier": clause_classifier,
    "obligation_extractor": obligation_extractor,
    "risk_assessor": risk_assessor,
    "compliance_checker": compliance_checker,
    "precedent_retriever": precedent_retriever,
    "clause_comparator": clause_comparator,
    "negotiation_advisor": negotiation_advisor,
    "reflection_critic": reflection_critic,
    "summarizer": summarizer,
    "graph_builder": graph_builder,
}
