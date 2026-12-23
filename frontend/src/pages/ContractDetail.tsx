import { useCallback, useEffect, useState } from "react";
import { useNavigate, useParams } from "react-router-dom";
import { api, type ContractDetail as CD, type Run, type SearchResponse } from "../api/client";
import { useAuth } from "../auth";
import { Card, ErrorBox, pretty, RiskBadge, Stat } from "../components/ui";

const TABS = ["risks", "clauses", "compliance", "comparisons", "obligations", "agent trace", "knowledge graph", "text"] as const;
type Tab = (typeof TABS)[number];

export default function ContractDetail() {
  const id = Number(useParams().id);
  const nav = useNavigate();
  const { can } = useAuth();
  const [c, setC] = useState<CD | null>(null);
  const [runs, setRuns] = useState<Run[]>([]);
  const [graph, setGraph] = useState<Record<string, any> | null>(null);
  const [tab, setTab] = useState<Tab>("risks");
  const [prec, setPrec] = useState<{ clauseId: number; res: SearchResponse } | null>(null);
  const [error, setError] = useState<string | null>(null);

  const load = useCallback(() => {
    api.contract(id).then(setC).catch(e => setError(e.message));
    api.runs(id).then(setRuns).catch(() => undefined);
  }, [id]);
  useEffect(load, [load]);
  useEffect(() => {
    if (c?.status !== "analyzing") return;
    const t = setInterval(load, 2000);
    return () => clearInterval(t);
  }, [c?.status, load]);
  useEffect(() => { if (tab === "knowledge graph") api.contractGraph(id).then(setGraph); }, [tab, id]);

  if (!c) return <ErrorBox error={error} />;
  const meta = c.metadata_json || {};
  const run = runs[0];

  const reanalyze = async () => {
    try { await api.analyze(id); load(); } catch (e) { setError((e as Error).message); }
  };
  const remove = async () => {
    if (!confirm("Delete this contract?")) return;
    await api.deleteContract(id); nav("/");
  };
  const findPrecedents = async (clauseId: number) => {
    setPrec({ clauseId, res: await api.precedents(clauseId) });
  };

  return (
    <>
      <div className="title-row">
        <h1>{c.title}</h1>
        <div className="actions">
          {can("analysis:run") && <button onClick={reanalyze} disabled={c.status === "analyzing"}>
            {c.status === "analyzing" ? "Agents running…" : "Re-run agents"}</button>}
          {can("contracts:delete") && <button className="danger" onClick={remove}>Delete</button>}
        </div>
      </div>
      <ErrorBox error={error} />
      <div className="stats">
        <Stat label="Risk level" value={<RiskBadge level={c.risk_level} />} />
        <Stat label="Risk score" value={c.risk_score ?? "–"} />
        <Stat label="Type" value={pretty(c.contract_type)} />
        <Stat label="Clauses" value={c.clauses.length} />
        <Stat label="Governing law" value={meta.governing_law || "–"} />
        <Stat label="LLM" value={run?.llm_provider ?? "–"} />
      </div>
      {c.summary && <Card title="Executive summary"><p>{c.summary}</p>
        {meta.parties?.length > 0 && <p className="muted">Parties: {meta.parties.join(" · ")}{meta.effective_date ? ` · Effective ${meta.effective_date}` : ""}</p>}
      </Card>}

      <div className="tabs">
        {TABS.map(t => <button key={t} className={t === tab ? "active" : ""} onClick={() => setTab(t)}>{t}</button>)}
      </div>

      {tab === "risks" && (
        <Card>
          {c.risks.length === 0 && <p className="muted">No risks identified.</p>}
          {c.risks.map(r => (
            <div key={r.id} className={`risk sev-border-${r.severity}`}>
              <div className="risk-head"><RiskBadge level={r.severity} /><strong>{r.title}</strong>
                <span className="muted">{pretty(r.clause_type)} · {r.source_agent}</span></div>
              <p>{r.description}</p>
              {r.evidence && <blockquote>{r.evidence}</blockquote>}
              {r.recommendation && <p className="rec">💡 {r.recommendation}</p>}
            </div>
          ))}
        </Card>
      )}

      {tab === "clauses" && (
        <Card>
          {c.clauses.map(cl => (
            <div key={cl.id} className="clause">
              <div className="risk-head"><span className="badge type">{pretty(cl.clause_type)}</span>
                <strong>{cl.heading}</strong><span className="muted">confidence {cl.confidence.toFixed(2)}</span>
                {can("search:use") && <button className="small" onClick={() => findPrecedents(cl.id)}>Find precedents</button>}
              </div>
              <p className="clause-text">{cl.text}</p>
              {prec?.clauseId === cl.id && (
                <div className="precedents">
                  {prec.res.hits.length === 0 && <p className="muted">No precedents in other contracts.</p>}
                  {prec.res.hits.map(h => (
                    <div key={h.clause_id} className="hit">
                      <div><strong>{h.contract_title}</strong> <span className="muted">score {h.score.toFixed(3)}</span></div>
                      <p className="clause-text">{h.text}</p>
                    </div>
                  ))}
                </div>
              )}
            </div>
          ))}
        </Card>
      )}

      {tab === "compliance" && (
        <Card title="Playbook checks">
          <table><tbody>
            {(meta.compliance || []).map((r: any, i: number) => (
              <tr key={i}><td>{r.passed ? "✅" : "❌"}</td><td>{r.rule}</td></tr>
            ))}
          </tbody></table>
          {(meta.critique || []).length > 0 && <><h4>Reflection notes</h4><ul>{meta.critique.map((x: string, i: number) => <li key={i}>{x}</li>)}</ul></>}
        </Card>
      )}

      {tab === "comparisons" && (
        <Card title="Deviation from company standard & closest precedent">
          <table>
            <thead><tr><th>Clause</th><th>Similarity</th><th>Deviation</th><th>Differences</th><th>Closest precedent</th></tr></thead>
            <tbody>
              {(meta.comparisons || []).map((r: any) => (
                <tr key={r.clause_type}>
                  <td>{pretty(r.clause_type)}</td><td>{r.similarity_to_standard}</td>
                  <td><RiskBadge level={r.deviation} /></td>
                  <td><ul>{r.differences.map((d: string, i: number) => <li key={i}>{d}</li>)}</ul></td>
                  <td>{r.closest_precedent ? `${r.closest_precedent.contract_title} (${r.closest_precedent.score})` : "–"}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </Card>
      )}

      {tab === "obligations" && (
        <Card>
          <table>
            <thead><tr><th>Obligor</th><th>Kind</th><th>Obligation</th><th>Deadline</th></tr></thead>
            <tbody>
              {(meta.obligations || []).map((o: any, i: number) => (
                <tr key={i}><td>{o.obligor}</td><td>{o.kind}</td><td>{o.text}</td><td>{o.deadline || "–"}</td></tr>
              ))}
            </tbody>
          </table>
        </Card>
      )}

      {tab === "agent trace" && (
        <Card title={run ? `Run #${run.id} · ${run.status} · ${run.trace.length} steps · reflection rounds: ${run.result?.reflection_rounds ?? 0}` : "No runs"}>
          {run?.error && <pre className="error">{run.error}</pre>}
          <ol className="trace">
            {run?.trace.map((t, i) => (
              <li key={i} className={`kind-${t.kind || "step"}`}>
                <span className="agent">{t.agent}</span> {t.message}
                {t.action && <span className="muted"> → {t.action}{t.observation ? `: ${t.observation}` : ""}</span>}
              </li>
            ))}
          </ol>
        </Card>
      )}

      {tab === "knowledge graph" && (
        <Card title="Neo4j neighbourhood">
          {!graph ? <p>Loading…</p> : (
            <>
              <p><strong>Parties:</strong> {(graph.parties || []).join(", ") || "–"} · <strong>Jurisdiction:</strong> {(graph.jurisdictions || []).join(", ") || "–"}</p>
              <p><strong>Clause nodes:</strong> {(graph.clauses || []).length}</p>
              <h4>SIMILAR_TO links to other contracts</h4>
              <ul>{(graph.similar || []).map((s: any, i: number) => (
                <li key={i}>clause #{s.from} ↔ clause #{s.to} in <em>{s.contract_title}</em> (score {Number(s.score).toFixed(3)})</li>
              ))}</ul>
            </>
          )}
        </Card>
      )}

      {tab === "text" && <Card><pre className="contract-text">{c.text}</pre></Card>}
    </>
  );
}
