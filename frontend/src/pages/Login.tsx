import { useState, type FormEvent } from "react";
import { Navigate, useNavigate } from "react-router-dom";
import { api } from "../api/client";
import { useAuth } from "../auth";
import { ErrorBox } from "../components/ui";

const DEMO = [
  ["admin@cip.local", "Admin@12345", "admin"],
  ["analyst@cip.local", "Analyst@12345", "analyst"],
  ["viewer@cip.local", "Viewer@12345", "viewer"],
];

export default function Login() {
  const { user, login } = useAuth();
  const nav = useNavigate();
  const [mode, setMode] = useState<"login" | "register">("login");
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [name, setName] = useState("");
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  if (user) return <Navigate to="/" />;

  const submit = async (e: FormEvent) => {
    e.preventDefault();
    setError(null); setBusy(true);
    try {
      if (mode === "register") await api.register(email, password, name);
      await login(email, password);
      nav("/");
    } catch (err) {
      setError((err as Error).message);
    } finally { setBusy(false); }
  };

  return (
    <div className="login-wrap">
      <form className="card login" onSubmit={submit}>
        <h2>⚖️ Contract Intelligence</h2>
        <p className="muted">{mode === "login" ? "Sign in to continue" : "Create an account (new users get the viewer role)"}</p>
        {mode === "register" && <input placeholder="Full name" value={name} onChange={e => setName(e.target.value)} />}
        <input placeholder="Email" type="email" value={email} onChange={e => setEmail(e.target.value)} required />
        <input placeholder="Password (min 8 chars)" type="password" value={password} onChange={e => setPassword(e.target.value)} required />
        <ErrorBox error={error} />
        <button className="primary" disabled={busy}>{busy ? "…" : mode === "login" ? "Sign in" : "Register"}</button>
        <button type="button" className="link" onClick={() => setMode(mode === "login" ? "register" : "login")}>
          {mode === "login" ? "No account? Register" : "Have an account? Sign in"}
        </button>
        <div className="demo">
          <div className="muted">Demo accounts</div>
          {DEMO.map(([e, p, r]) => (
            <button type="button" key={e} className="chip" onClick={() => { setEmail(e); setPassword(p); setMode("login"); }}>
              {r}: {e}
            </button>
          ))}
        </div>
      </form>
    </div>
  );
}
