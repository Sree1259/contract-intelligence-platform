import { useState, type FormEvent } from "react";
import { Link } from "react-router-dom";
import { api, type SearchResponse } from "../api/client";
import { Card, ErrorBox, pretty } from "../components/ui";

const TYPES = ["", "limitation_of_liability", "indemnification", "termination", "payment", "confidentiality",
  "intellectual_property", "data_protection", "auto_renewal", "non_compete", "warranty", "governing_law"];
const EXAMPLES = ["Which contracts have uncapped liability?", "auto renewal with long notice period",
  "who owns intellectual property in deliverables", "termination without notice"];

export default function Search() {
  const [q, setQ] = useState("");
  const [type, setType] = useState("");
  const [res, setRes] = useState<SearchResponse | null>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const run = async (query: string) => {
    setBusy(true); setError(null);
    try { setRes(await api.search(query, type)); } catch (e) { setError((e as Error).message); } finally { setBusy(false); }
  };
  const submit = (e: FormEvent) => { e.preventDefault(); run(q); };

  return (
    <>
      <h1>GraphRAG semantic search</h1>
      <Card>
        <form onSubmit={submit} className="row">
          <input className="grow" value={q} onChange={e => setQ(e.target.value)} placeholder="Ask about clauses across all contracts…" />
          <select value={type} onChange={e => setType(e.target.value)}>
            {TYPES.map(t => <option key={t} value={t}>{t ? pretty(t) : "all clause types"}</option>)}
          </select>
          <button className="primary" disabled={busy || q.length < 2}>{busy ? "Searching…" : "Search"}</button>
        </form>
        <div className="chips">{EXAMPLES.map(x => <button key={x} className="chip" onClick={() => { setQ(x); run(x); }}>{x}</button>)}</div>
      </Card>
      <ErrorBox error={error} />
      {res && (
        <>
          {res.answer && <Card title={`Answer (graph backend: ${res.backend})`}><p>{res.answer}</p></Card>}
          <Card title={`${res.hits.length} matching clauses`}>
            {res.hits.map((h, i) => (
              <div key={h.clause_id} className="hit">
                <div className="risk-head">
                  <span className="muted">[{i + 1}]</span>
                  <Link to={`/contracts/${h.contract_id}`}><strong>{h.contract_title}</strong></Link>
                  <span className="badge type">{pretty(h.clause_type)}</span>
                  <span className="muted">score {h.score.toFixed(3)}</span>
                </div>
                <p className="clause-text">{h.text}</p>
                <div className="chips">
                  {h.related.map((r, j) => (
                    <span key={j} className={`chip static rel-${r.kind}`}>
                      {r.kind}: {r.name || r.title || r.contract_title}{r.severity ? ` (${r.severity})` : ""}{r.risk_level ? ` (${r.risk_level})` : ""}
                    </span>
                  ))}
                </div>
              </div>
            ))}
          </Card>
        </>
      )}
    </>
  );
}
