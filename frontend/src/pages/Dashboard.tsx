import { useCallback, useEffect, useState, type FormEvent } from "react";
import { Link } from "react-router-dom";
import { api, type ContractSummary } from "../api/client";
import { useAuth } from "../auth";
import { Card, ErrorBox, pretty, RiskBadge, Stat } from "../components/ui";

export default function Dashboard() {
  const { can } = useAuth();
  const [contracts, setContracts] = useState<ContractSummary[]>([]);
  const [graph, setGraph] = useState<Record<string, any>>({});
  const [error, setError] = useState<string | null>(null);
  const [title, setTitle] = useState("");
  const [text, setText] = useState("");
  const [file, setFile] = useState<File | null>(null);
  const [busy, setBusy] = useState(false);

  const load = useCallback(() => {
    api.contracts().then(setContracts).catch(e => setError(e.message));
    api.graphStats().then(setGraph).catch(() => undefined);
  }, []);
  useEffect(load, [load]);
  useEffect(() => {
    if (!contracts.some(c => c.status === "analyzing")) return;
    const t = setInterval(load, 2500);
    return () => clearInterval(t);
  }, [contracts, load]);

  const submit = async (e: FormEvent) => {
    e.preventDefault(); setBusy(true); setError(null);
    try {
      if (file) await api.uploadContract(file, title);
      else await api.createContract(title || "Untitled contract", text);
      setTitle(""); setText(""); setFile(null); load();
    } catch (err) { setError((err as Error).message); } finally { setBusy(false); }
  };

  const high = contracts.filter(c => c.risk_level === "high" || c.risk_level === "critical").length;
  const analyzed = contracts.filter(c => c.risk_score !== null);
  const avg = analyzed.length ? (analyzed.reduce((s, c) => s + (c.risk_score || 0), 0) / analyzed.length).toFixed(1) : "–";

  return (
    <>
      <h1>Portfolio dashboard</h1>
      <div className="stats">
        <Stat label="Contracts" value={contracts.length} />
        <Stat label="High / critical risk" value={high} />
        <Stat label="Avg risk score" value={avg} />
        <Stat label={`Graph clauses (${graph.backend ?? "…"})`} value={graph.clauses ?? "–"} />
        <Stat label="Precedent links" value={graph.similar_links ?? "–"} />
      </div>
      <ErrorBox error={error} />
      <Card title="Contracts">
        <table>
          <thead><tr><th>Title</th><th>Type</th><th>Counterparty</th><th>Status</th><th>Risk</th><th>Score</th></tr></thead>
          <tbody>
            {contracts.map(c => (
              <tr key={c.id}>
                <td><Link to={`/contracts/${c.id}`}>{c.title}</Link></td>
                <td>{pretty(c.contract_type)}</td>
                <td>{c.counterparty}</td>
                <td><span className={`status st-${c.status}`}>{c.status}</span></td>
                <td><RiskBadge level={c.risk_level} /></td>
                <td>{c.risk_score ?? "–"}</td>
              </tr>
            ))}
            {!contracts.length && <tr><td colSpan={6} className="muted">No contracts yet. Seeding may still be running; refresh in a moment.</td></tr>}
          </tbody>
        </table>
      </Card>
      {can("contracts:write") && (
        <Card title="Add a contract">
          <form onSubmit={submit} className="stack">
            <input placeholder="Title" value={title} onChange={e => setTitle(e.target.value)} />
            <label className="muted">Upload a .txt or .pdf file…</label>
            <input type="file" accept=".txt,.pdf" onChange={e => setFile(e.target.files?.[0] ?? null)} />
            <label className="muted">…or paste the contract text</label>
            <textarea rows={8} value={text} onChange={e => setText(e.target.value)} disabled={!!file}
              placeholder="MASTER SERVICES AGREEMENT&#10;1. Services&#10;…" />
            <button className="primary" disabled={busy || (!file && text.length < 50)}>
              {busy ? "Submitting…" : "Upload & analyse with agents"}
            </button>
          </form>
        </Card>
      )}
    </>
  );
}
