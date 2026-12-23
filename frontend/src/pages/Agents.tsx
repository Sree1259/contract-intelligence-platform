import { useEffect, useState } from "react";
import { api } from "../api/client";
import { Card, pretty } from "../components/ui";

const DESCRIPTIONS: Record<string, string> = {
  document_parser: "Segments raw text into numbered sections.",
  metadata_extractor: "Contract type, parties, dates, term, governing law.",
  clause_extractor: "ReAct agent: plans with tools (list/read/search/record) to locate clauses.",
  clause_classifier: "Verifies clause types, de-duplicates, extracts attributes (caps, notice periods).",
  obligation_extractor: "Who must do what, by when.",
  risk_assessor: "Rules + Gemini risk scoring, followed by a self-reflection pass on its own findings.",
  compliance_checker: "Checks the company playbook: required clauses, approved governing law.",
  precedent_retriever: "GraphRAG: Neo4j vector search + graph context for similar clauses in other contracts.",
  clause_comparator: "Compares clauses to standard language and to the closest precedent.",
  negotiation_advisor: "Drafts redlines and fallback positions for material risks.",
  reflection_critic: "Self-reflection over the whole analysis; sends work back to agents when gaps are found.",
  summarizer: "Overall risk score and executive summary.",
  graph_builder: "Persists to PostgreSQL and writes the contract into the Neo4j knowledge graph.",
};

export default function Agents() {
  const [data, setData] = useState<Awaited<ReturnType<typeof api.agents>> | null>(null);
  useEffect(() => { api.agents().then(setData); }, []);
  if (!data) return <p>Loading…</p>;
  return (
    <>
      <h1>Multi-agent workflow</h1>
      <Card title={`Supervisor + ${data.agents.length} specialist agents · LLM: ${data.llm_provider}`}>
        <p className="muted">The supervisor plans the run, routes to the next eligible agent (Gemini-chosen when a key is set),
          and re-plans when the reflection critic requests revisions.</p>
        <table>
          <thead><tr><th>#</th><th>Agent</th><th>Role</th><th>Depends on</th></tr></thead>
          <tbody>{data.agents.map((a, i) => (
            <tr key={a.name}><td>{i + 1}</td><td><strong>{pretty(a.name)}</strong></td><td>{DESCRIPTIONS[a.name]}</td>
              <td className="muted">{a.depends_on.map(pretty).join(", ") || "—"}</td></tr>
          ))}</tbody>
        </table>
      </Card>
      {data.mermaid && <Card title="LangGraph topology (Mermaid)"><pre className="contract-text">{data.mermaid}</pre></Card>}
    </>
  );
}
