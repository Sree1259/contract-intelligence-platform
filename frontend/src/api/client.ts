export type Role = "admin" | "analyst" | "viewer";

export interface Me {
  id: number; email: string; full_name: string; role: Role; is_active: boolean; permissions: string[];
}
export interface ContractSummary {
  id: number; title: string; contract_type: string; counterparty: string; status: string;
  risk_score: number | null; risk_level: string | null; created_at: string;
}
export interface Clause {
  id: number; clause_type: string; heading: string; text: string; position: number; confidence: number;
  attributes: Record<string, unknown>;
}
export interface Risk {
  id: number; clause_type: string; severity: string; title: string; description: string;
  recommendation: string; evidence: string; source_agent: string;
}
export interface ContractDetail extends ContractSummary {
  text: string; summary: string | null; metadata_json: Record<string, any>; clauses: Clause[]; risks: Risk[];
}
export interface TraceEntry { agent: string; message: string; ts: number; kind?: string; action?: string; observation?: string }
export interface Run {
  id: number; status: string; llm_provider: string; trace: TraceEntry[]; result: Record<string, any>;
  error: string | null; started_at: string; finished_at: string | null;
}
export interface SearchHit {
  clause_id: number; contract_id: number; contract_title: string; clause_type: string; heading: string;
  text: string; score: number; related: Record<string, any>[];
}
export interface SearchResponse { query: string; hits: SearchHit[]; answer: string | null; backend: string }
export interface CompareRow {
  clause_type: string; a_text: string | null; b_text: string | null; similarity: number | null;
  differences: string[]; favourable: "a" | "b" | null;
}
export interface CompareResponse {
  contract_a: ContractSummary; contract_b: ContractSummary; rows: CompareRow[]; narrative: string;
}
export interface UserRow { id: number; email: string; full_name: string; role: Role; is_active: boolean }

const TOKEN_KEY = "cip_token";
export const tokenStore = {
  get: () => localStorage.getItem(TOKEN_KEY),
  set: (t: string) => localStorage.setItem(TOKEN_KEY, t),
  clear: () => localStorage.removeItem(TOKEN_KEY),
};

export class ApiError extends Error {
  constructor(public status: number, message: string) { super(message); }
}

async function request<T>(path: string, init: RequestInit = {}): Promise<T> {
  const headers = new Headers(init.headers);
  const token = tokenStore.get();
  if (token) headers.set("Authorization", `Bearer ${token}`);
  if (init.body && !(init.body instanceof FormData) && !(init.body instanceof URLSearchParams))
    headers.set("Content-Type", "application/json");
  const res = await fetch(`/api${path}`, { ...init, headers });
  if (res.status === 401 && token) {
    tokenStore.clear();
    window.location.href = "/login";
  }
  if (!res.ok) {
    let msg = res.statusText;
    try { const j = await res.json(); msg = typeof j.detail === "string" ? j.detail : JSON.stringify(j.detail); } catch { /* ignore */ }
    throw new ApiError(res.status, msg);
  }
  return res.status === 204 ? (undefined as T) : res.json();
}

export const api = {
  login: async (email: string, password: string) => {
    const body = new URLSearchParams({ username: email, password });
    const r = await request<{ access_token: string }>("/auth/login", { method: "POST", body });
    tokenStore.set(r.access_token);
  },
  register: (email: string, password: string, full_name: string) =>
    request<UserRow>("/auth/register", { method: "POST", body: JSON.stringify({ email, password, full_name }) }),
  me: () => request<Me>("/auth/me"),
  contracts: () => request<ContractSummary[]>("/contracts"),
  contract: (id: number) => request<ContractDetail>(`/contracts/${id}`),
  createContract: (title: string, text: string) =>
    request<ContractSummary>("/contracts", { method: "POST", body: JSON.stringify({ title, text }) }),
  uploadContract: (file: File, title: string) => {
    const fd = new FormData(); fd.append("file", file); fd.append("title", title);
    return request<ContractSummary>("/contracts/upload", { method: "POST", body: fd });
  },
  deleteContract: (id: number) => request<void>(`/contracts/${id}`, { method: "DELETE" }),
  analyze: (id: number) => request<Run>(`/contracts/${id}/analyze`, { method: "POST" }),
  runs: (id: number) => request<Run[]>(`/contracts/${id}/runs`),
  contractGraph: (id: number) => request<Record<string, any>>(`/contracts/${id}/graph`),
  search: (query: string, clause_type?: string) =>
    request<SearchResponse>("/search", { method: "POST", body: JSON.stringify({ query, top_k: 8, clause_type: clause_type || null }) }),
  precedents: (clause_id: number) =>
    request<SearchResponse>("/precedents", { method: "POST", body: JSON.stringify({ clause_id, top_k: 5 }) }),
  compare: (a: number, b: number) =>
    request<CompareResponse>("/compare", { method: "POST", body: JSON.stringify({ contract_a: a, contract_b: b }) }),
  graphStats: () => request<Record<string, any>>("/graph/stats"),
  agents: () => request<{ llm_provider: string; agents: { name: string; depends_on: string[] }[]; mermaid: string }>("/agents"),
  users: () => request<UserRow[]>("/users"),
  updateUser: (id: number, role: Role, is_active?: boolean) =>
    request<UserRow>(`/users/${id}`, { method: "PATCH", body: JSON.stringify({ role, is_active }) }),
};
