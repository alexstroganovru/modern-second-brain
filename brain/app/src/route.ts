// Адрес страницы — в хеше: пусто или #?q=… — «Сегодня», #projects — список тем, #topic/<имя> — тема,
// #base?type=…&topic=… — «База» с фильтрами ленты. ?record=<id> открывает карточку записи поверх любой страницы.
export type BaseFilters = { q: string; topic: string; days: number; type: string; source: string; status: string };
export const NO_FILTERS: BaseFilters = { q: "", topic: "", days: 0, type: "", source: "", status: "" };
export type Page =
  | { page: "home"; q: string } | { page: "projects" } | { page: "topic"; name: string }
  | { page: "base"; filters: BaseFilters };
export type Route = Page & { record: number | null };

export function parseHash(hash: string): Route {
  const raw = hash.replace(/^#/, "");
  const legacy = /^record\/(\d+)$/.exec(raw); // адрес карточки из этапа 1
  if (legacy) return { page: "home", q: "", record: Number(legacy[1]) };
  const cut = raw.indexOf("?");
  const path = cut < 0 ? raw : raw.slice(0, cut);
  const params = new URLSearchParams(cut < 0 ? "" : raw.slice(cut + 1));
  const record = /^\d+$/.test(params.get("record") ?? "") ? Number(params.get("record")) : null;
  if (path === "projects") return { page: "projects", record };
  if (path === "base") {
    const get = (k: string) => params.get(k) ?? "";
    const days = Number(get("days"));
    return { page: "base", record, filters: {
      q: get("q"), topic: get("topic"), days: Number.isInteger(days) && days > 0 ? days : 0,
      type: get("type"), source: get("source"), status: get("status"),
    } };
  }
  const topic = /^topic\/(.+)$/.exec(path);
  if (topic) return { page: "topic", name: decodeURIComponent(topic[1]), record };
  return { page: "home", q: params.get("q") ?? "", record };
}

export function toHash(page: Page, record: number | null = null): string {
  const params = new URLSearchParams();
  if (page.page === "home" && page.q) params.set("q", page.q);
  if (page.page === "base") {
    for (const [k, v] of Object.entries(page.filters)) if (v) params.set(k, String(v));
  }
  if (record !== null) params.set("record", String(record));
  const path = page.page === "projects" ? "projects" : page.page === "topic" ? `topic/${encodeURIComponent(page.name)}`
    : page.page === "base" ? "base" : "";
  const query = params.toString();
  return `#${path}${query ? `?${query}` : ""}`;
}

// Страница без карточки записи.
export function pageOf(route: Route): Page {
  if (route.page === "home") return { page: "home", q: route.q };
  if (route.page === "topic") return { page: "topic", name: route.name };
  if (route.page === "base") return { page: "base", filters: route.filters };
  return { page: "projects" };
}

export const topicHref = (name: string) => toHash({ page: "topic", name });
export const go = (hash: string) => { location.hash = hash; };
