"""Clause taxonomy, keyword signals, compliance playbook and standard clause language."""
import re

CLAUSE_TYPES: dict[str, dict] = {
    "parties": {"heading": ["parties", "preamble"], "body": [r"by and between", r"entered into .* between"]},
    "definitions": {"heading": ["definition", "interpretation"], "body": [r"shall mean", r"means\s"]},
    "scope_of_services": {"heading": ["services", "scope", "statement of work", "deliverables", "duties", "position"],
                          "body": [r"shall (provide|perform|deliver)", r"statement of work", r"the services"]},
    "term": {"heading": ["term", "duration"], "body": [r"shall commence", r"initial term", r"remain in (full )?(force|effect)"]},
    "auto_renewal": {"heading": ["renewal"], "body": [r"automatically renew", r"auto-?renew", r"successive .* (terms|periods)"]},
    "termination": {"heading": ["termination"], "body": [r"may terminate", r"right to terminate", r"upon termination", r"for convenience"]},
    "payment": {"heading": ["payment", "fees", "compensation", "pricing", "invoic", "salary"],
                "body": [r"invoice", r"net \d+", r"payable", r"fees?\s", r"late payment", r"base salary"]},
    "confidentiality": {"heading": ["confidential", "non-disclosure", "nondisclosure"],
                        "body": [r"confidential information", r"shall not disclose", r"non-disclosure"]},
    "intellectual_property": {"heading": ["intellectual property", "ownership", "ip rights", "license", "work product"],
                              "body": [r"intellectual property", r"work product", r"hereby assigns", r"license to use"]},
    "data_protection": {"heading": ["data protection", "privacy", "personal data", "security"],
                        "body": [r"personal data", r"gdpr", r"data protection", r"data breach", r"processor"]},
    "warranty": {"heading": ["warrant", "representation"], "body": [r"warrants that", r"as is", r"disclaims", r"represents and warrants"]},
    "indemnification": {"heading": ["indemn"], "body": [r"indemnif", r"hold harmless", r"defend"]},
    "limitation_of_liability": {"heading": ["limitation of liability", "liability"],
                                "body": [r"in no event shall", r"aggregate liability", r"consequential damages", r"liability .* (exceed|limited)"]},
    "insurance": {"heading": ["insurance"], "body": [r"maintain .* insurance", r"insurance coverage"]},
    "non_compete": {"heading": ["non-compet", "non-solicit", "restrictive covenant", "exclusivity"],
                    "body": [r"not .*compet", r"non-?solicit", r"engage in any business", r"exclusive (dealing|supplier|provider)"]},
    "assignment": {"heading": ["assignment"], "body": [r"may not assign", r"shall not assign", r"assign .* without"]},
    "force_majeure": {"heading": ["force majeure"], "body": [r"force majeure", r"acts of god", r"beyond (its|their) reasonable control"]},
    "governing_law": {"heading": ["governing law", "choice of law"], "body": [r"governed by (and construed in accordance with )?the laws"]},
    "dispute_resolution": {"heading": ["dispute", "arbitration", "jurisdiction"], "body": [r"arbitration", r"exclusive jurisdiction", r"dispute"]},
    "notices": {"heading": ["notice"], "body": [r"notices? (shall|must) be (given|sent|in writing)"]},
    "audit": {"heading": ["audit", "records"], "body": [r"right to audit", r"audit .* records"]},
    "service_levels": {"heading": ["service level", "sla", "availability", "uptime"], "body": [r"uptime", r"service credits?", r"\d{2}\.\d+%"]},
}

SEVERITY_WEIGHT = {"low": 1, "medium": 3, "high": 6, "critical": 10}

CONTRACT_TYPE_SIGNALS = [
    ("nda", [r"non-?disclosure agreement", r"confidentiality agreement"]),
    ("saas", [r"software[- ]as[- ]a[- ]service", r"subscription agreement", r"saas"]),
    ("msa", [r"master services agreement", r"master service agreement"]),
    ("employment", [r"employment agreement", r"employee", r"employer"]),
    ("supply", [r"supply agreement", r"supplier", r"purchase order"]),
    ("license", [r"license agreement", r"licen[cs]e grant"]),
    ("lease", [r"lease agreement", r"landlord", r"tenant"]),
]

# ---------------------------------------------------------------- playbook
PLAYBOOK = {
    "required_clauses": {
        "nda": ["confidentiality", "term", "governing_law"],
        "msa": ["scope_of_services", "payment", "termination", "limitation_of_liability", "indemnification",
                "confidentiality", "governing_law", "intellectual_property", "data_protection"],
        "saas": ["payment", "term", "termination", "limitation_of_liability", "data_protection",
                 "service_levels", "confidentiality", "governing_law", "warranty"],
        "employment": ["payment", "term", "termination", "confidentiality", "intellectual_property", "governing_law"],
        "supply": ["payment", "warranty", "termination", "limitation_of_liability", "indemnification",
                   "force_majeure", "governing_law"],
        "default": ["payment", "termination", "limitation_of_liability", "governing_law", "confidentiality"],
    },
    "approved_governing_law": ["delaware", "new york", "california", "england and wales", "england", "india"],
    "max_payment_days": 45,
    "max_non_compete_months": 12,
    "max_renewal_notice_days": 60,
}

STANDARD_CLAUSES = {
    "limitation_of_liability": "Except for breaches of confidentiality and indemnification obligations, neither party's "
    "aggregate liability shall exceed the fees paid in the twelve (12) months preceding the claim. In no event shall "
    "either party be liable for indirect, incidental or consequential damages.",
    "indemnification": "Each party shall indemnify, defend and hold harmless the other party from third-party claims "
    "arising from its gross negligence, wilful misconduct or infringement, subject to the limitation of liability.",
    "termination": "Either party may terminate this Agreement for material breach not cured within thirty (30) days of "
    "written notice. Either party may terminate for convenience on ninety (90) days written notice.",
    "payment": "Customer shall pay undisputed invoices within thirty (30) days of receipt. Late amounts bear interest at "
    "the lesser of 1% per month or the maximum lawful rate.",
    "confidentiality": "Each party shall protect the other party's Confidential Information with reasonable care and use "
    "it only to perform this Agreement, for a period of five (5) years after disclosure.",
    "data_protection": "Each party shall comply with applicable data protection laws, including GDPR. The processor "
    "shall process personal data only on documented instructions and notify the controller of any data breach "
    "within forty-eight (48) hours.",
    "auto_renewal": "This Agreement renews for successive one-year terms unless either party gives notice of "
    "non-renewal at least thirty (30) days before the end of the then-current term.",
    "non_compete": "During the term and for six (6) months thereafter, Employee shall not solicit customers of the "
    "Company with whom Employee had material contact.",
    "governing_law": "This Agreement shall be governed by the laws of the State of Delaware.",
    "intellectual_property": "Each party retains its pre-existing intellectual property. Deliverables created "
    "specifically for Customer under this Agreement are assigned to Customer upon full payment.",
    "warranty": "Provider warrants that the services will be performed in a professional and workmanlike manner "
    "and will materially conform to the documentation.",
    "force_majeure": "Neither party is liable for delay caused by events beyond its reasonable control, provided it "
    "gives prompt notice and uses reasonable efforts to mitigate.",
}

REDLINE_TEMPLATES = {
    "limitation_of_liability": STANDARD_CLAUSES["limitation_of_liability"],
    "indemnification": STANDARD_CLAUSES["indemnification"],
    "termination": STANDARD_CLAUSES["termination"],
    "payment": STANDARD_CLAUSES["payment"],
    "auto_renewal": STANDARD_CLAUSES["auto_renewal"],
    "non_compete": STANDARD_CLAUSES["non_compete"],
    "data_protection": STANDARD_CLAUSES["data_protection"],
    "intellectual_property": STANDARD_CLAUSES["intellectual_property"],
    "confidentiality": STANDARD_CLAUSES["confidentiality"],
    "governing_law": STANDARD_CLAUSES["governing_law"],
    "warranty": STANDARD_CLAUSES["warranty"],
    "force_majeure": STANDARD_CLAUSES["force_majeure"],
}

NUM_WORDS = {
    "one": 1, "two": 2, "three": 3, "four": 4, "five": 5, "six": 6, "seven": 7, "eight": 8, "nine": 9,
    "ten": 10, "eleven": 11, "twelve": 12, "fifteen": 15, "eighteen": 18, "twenty": 20, "twenty-four": 24,
    "thirty": 30, "forty-five": 45, "sixty": 60, "ninety": 90,
}


def score_clause_types(heading: str, body: str) -> dict[str, float]:
    """Keyword scoring of a section against every clause type (heading hits weigh more)."""
    h, b = heading.lower(), body.lower()
    scores: dict[str, float] = {}
    for ctype, sig in CLAUSE_TYPES.items():
        s = 0.0
        for kw in sig["heading"]:
            if kw in h:
                s += 3.0
        for pat in sig["body"]:
            if re.search(pat, b):
                s += 1.0
        if s:
            scores[ctype] = s
    return scores


def find_durations(text: str, unit: str) -> list[int]:
    """Return numbers attached to a unit, e.g. find_durations(t, 'days') -> [30, 90]."""
    out = []
    for m in re.finditer(rf"(\(?\d+\)?|[a-z\-]+)\s*(?:\((\d+)\))?\s*(?:calendar\s+|business\s+)?{unit}", text.lower()):
        if m.group(2):
            out.append(int(m.group(2)))
            continue
        tok = m.group(1).strip("()")
        if tok.isdigit():
            out.append(int(tok))
        elif tok in NUM_WORDS:
            out.append(NUM_WORDS[tok])
    return out
