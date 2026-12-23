import { StrictMode, type ReactNode } from "react";
import { createRoot } from "react-dom/client";
import { BrowserRouter, Navigate, Route, Routes } from "react-router-dom";
import { AuthProvider, useAuth } from "./auth";
import Layout from "./components/Layout";
import Admin from "./pages/Admin";
import Agents from "./pages/Agents";
import Compare from "./pages/Compare";
import ContractDetail from "./pages/ContractDetail";
import Dashboard from "./pages/Dashboard";
import Login from "./pages/Login";
import Search from "./pages/Search";
import "./styles.css";

function Protected({ children, perm }: { children: ReactNode; perm?: string }) {
  const { user, loading, can } = useAuth();
  if (loading) return <p style={{ padding: 24 }}>Loading…</p>;
  if (!user) return <Navigate to="/login" />;
  if (perm && !can(perm)) return <p style={{ padding: 24 }}>You do not have permission to view this page.</p>;
  return <>{children}</>;
}

createRoot(document.getElementById("root")!).render(
  <StrictMode>
    <AuthProvider>
      <BrowserRouter>
        <Routes>
          <Route path="/login" element={<Login />} />
          <Route element={<Protected><Layout /></Protected>}>
            <Route path="/" element={<Dashboard />} />
            <Route path="/contracts/:id" element={<ContractDetail />} />
            <Route path="/search" element={<Search />} />
            <Route path="/compare" element={<Compare />} />
            <Route path="/agents" element={<Agents />} />
            <Route path="/admin" element={<Protected perm="users:manage"><Admin /></Protected>} />
          </Route>
        </Routes>
      </BrowserRouter>
    </AuthProvider>
  </StrictMode>,
);
