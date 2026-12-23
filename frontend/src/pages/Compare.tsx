import { useEffect, useState } from "react";
import { api, type CompareResponse, type ContractSummary } from "../api/client";
import { Card, ErrorBox, pretty } from "../components/ui";

export default function Compare() {
  const [contracts, setContracts] = useState<ContractSummary[]>([]);
  const [a, setA] = useState<number>(0);
  const [b, setB] = useState<number>(0);
  const [res, setRes] = useState<CompareResponse | null>(null);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    api.contracts().then(cs => {
      setContracts(cs);
      if (cs.length > 1) { setA(cs[0].id); setB(cs[1].id); }
    });
  }, []);

  const run = async () => {
    setError(null);
    try { setRes(await api.compare(a, b)); } catch (e) { setError((e as Error).message); }
  };

  const sel = (v: number, set: (n: number) => void) => (
    <select value={v} onChange={e => set(Number(e.target.value))}>
      {contracts.map(c => <option key={c.id} value={c.id}>{c.title}</option>)}
    </select>
  );

  return (
    <>
      <h1>Clause-by-clause comparison</h1>
      <Card>
        <div className="row">{sel(a, setA)}<span>vs</span>{sel(b, setB)}
          <button className="primary" onClick={run} disabled={!a || !b || a === b}>Compare</button></div>
      </Card>
      <ErrorBox error={error} />
      {res && (
        <>
          <Card title="Summary"><p>{res.narrative}</p></Card>
          <Card>
            <table className="compare">
              <thead><tr><th>Clause</th><th>{res.contract_a.title}</th><th>{res.contract_b.title}</th><th>Similarity</th><th>Differences</th></tr></thead>
              <tbody>
                {res.rows.map(r => (
                  <tr key={r.clause_type}>
                    <td>{pretty(r.clause_type)}</td>
                    <td className={r.favourable === "a" ? "fav" : ""}>{r.a_text ?? <span className="muted">—</span>}</td>
                    <td className={r.favourable === "b" ? "fav" : ""}>{r.b_text ?? <span className="muted">—</span>}</td>
                    <td>{r.similarity ?? "–"}</td>
                    <td><ul>{r.differences.map((d, i) => <li key={i}>{d}</li>)}</ul></td>
                  </tr>
                ))}
              </tbody>
            </table>
            <p className="muted">Green cell = more favourable (lower risk) side.</p>
          </Card>
        </>
      )}
    </>
  );
}
