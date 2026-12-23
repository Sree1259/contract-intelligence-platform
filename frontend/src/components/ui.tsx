import type { ReactNode } from "react";

export function RiskBadge({ level }: { level: string | null | undefined }) {
  if (!level) return <span className="badge muted">n/a</span>;
  return <span className={`badge sev-${level}`}>{level}</span>;
}

export function Card({ title, children, actions }: { title?: string; children: ReactNode; actions?: ReactNode }) {
  return (
    <section className="card">
      {(title || actions) && (
        <div className="card-head">
          {title && <h3>{title}</h3>}
          <div>{actions}</div>
        </div>
      )}
      {children}
    </section>
  );
}

export function Stat({ label, value }: { label: string; value: ReactNode }) {
  return (
    <div className="stat">
      <div className="stat-value">{value}</div>
      <div className="stat-label">{label}</div>
    </div>
  );
}

export const pretty = (s: string) => s.replace(/_/g, " ");

export function ErrorBox({ error }: { error: string | null }) {
  return error ? <div className="error">{error}</div> : null;
}
