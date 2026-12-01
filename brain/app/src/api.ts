// Запросы к серверу панели и формы его ответов (brain/views.py).
export type Fact = {
  id: number; topic: string; type: string; text: string; valid_from: string;
  due: string | null; overdue_days: number; age_days: number; records: number[];
};
export type Change = {
  id: number; topic: string; text: string; kind: "replaced" | "done" | "cancelled" | "decision";
  old_text: string | null; at: string;
};
export type Source = {
  source: string; title: string; about: string; records: number; week: number;
  error: string | null; silent_days: number | null;
};
export type Sync = {
  state: string; finished_at: string | null;
  progress: { done: number; total: number; current: string | null } | null;
  errors: { source: string; error: string }[];
};
export type Home = {
  generated_at: string;
  counts: { sources_on: number; sources_all: number; records: number; knowledge: number; facts: number; topics: number };
  attention: { overdue: Fact[]; open: Fact[]; stale: Fact[]; priorities: Fact[] };
  changes: { total: number; items: Change[] };
  work: { records: number; projects: number; items: { key: string; name: string; count: number; last_title: string }[] };
  weekly: { week: string; count: number }[];
  sources: Source[];
  week_topics: string[];
  fact_types: { type: string; title: string; count: number }[];
  topics: { total: number; kinds: Record<string, number>; top: { name: string; kind: string; total: number }[] };
  sync: Sync;
};
export type Atom = { type: string; text: string };
export type SearchItem = {
  id: number; title: string; source: string; source_title: string; project: string; updated_at: string; atom: Atom | null;
};
export type SearchResult = { total: number; capped: boolean; items: SearchItem[] };
export type RecordCard = {
  id: number; source: string; source_title: string; title: string; project: { key: string; name: string } | null;
  location: string | null; started_at: string | null; updated_at: string; summary: string | null;
  questions: string[]; keywords: string[]; atoms: Atom[];
  facts: { id: number; topic: string; type: string; text: string; status: string }[];
  similar: { id: number; source: string; title: string; updated_at: string; score: number }[];
  preview: string; body_len: number;
};
export type SearchParams = { q: string; type: string; days: number; source: string };

export class ApiError extends Error {
  status: number;
  constructor(status: number, message: string) {
    super(message);
    this.status = status;
  }
}

async function request<T>(path: string, init?: RequestInit, retry = true): Promise<T> {
  let res: Response;
  try {
    res = await fetch(path, { credentials: "same-origin", ...init });
  } catch (e) {
    if ((e as Error).name === "AbortError") throw e;
    throw new ApiError(0, "Сервер остановлен. Открой базу из значка в меню.");
  }
  // База занята синхронизацией: одна повторная попытка.
  if (res.status === 503 && retry) {
    await new Promise((done) => setTimeout(done, 800));
    return request<T>(path, init, false);
  }
  const data = await res.json().catch(() => ({}));
  if (!res.ok) throw new ApiError(res.status, (data as { error?: string }).error || `Ошибка ${res.status}`);
  return data as T;
}

export const api = {
  home: () => request<Home>("/api/home"),
  status: () => request<Sync>("/api/status"),
  search: (p: SearchParams, signal?: AbortSignal) => {
    const query = new URLSearchParams({ q: p.q });
    if (p.type) query.set("type", p.type);
    if (p.days) query.set("days", String(p.days));
    if (p.source) query.set("source", p.source);
    return request<SearchResult>(`/api/search?${query}`, { signal });
  },
  record: (id: number) => request<RecordCard>(`/api/records/${id}`),
  setStatus: (id: number, status: "done" | "active") =>
    request<{ ok: boolean; message: string }>(`/api/facts/${id}/status`, {
      method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ status }),
    }),
};
