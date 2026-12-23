import { NavLink, Outlet } from "react-router-dom";
import { useAuth } from "../auth";

export default function Layout() {
  const { user, logout, can } = useAuth();
  return (
    <div className="shell">
      <aside className="sidebar">
        <div className="brand">⚖️ Contract<br />Intelligence</div>
        <nav>
          <NavLink to="/" end>Dashboard</NavLink>
          <NavLink to="/search">Semantic search</NavLink>
          <NavLink to="/compare">Compare contracts</NavLink>
          <NavLink to="/agents">Agent workflow</NavLink>
          {can("users:manage") && <NavLink to="/admin">Users &amp; roles</NavLink>}
        </nav>
        <div className="who">
          <div>{user?.full_name || user?.email}</div>
          <span className="badge role">{user?.role}</span>
          <button className="link" onClick={logout}>Sign out</button>
        </div>
      </aside>
      <main className="content"><Outlet /></main>
    </div>
  );
}
