// Адрес страницы — в хеше: пусто или #?q=… — «Сегодня», #projects — список тем, #topic/<имя> — тема.
// ?record=<id> в конце любого из них открывает карточку записи поверх страницы.
export type Page = { page: "home"; q: string } | { page: "projects" } | { page: "topic"; name: string };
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
  const topic = /^topic\/(.+)$/.exec(path);
  if (topic) return { page: "topic", name: decodeURIComponent(topic[1]), record };
  return { page: "home", q: params.get("q") ?? "", record };
}

export function toHash(page: Page, record: number | null = null): string {
  const params = new URLSearchParams();
  if (page.page === "home" && page.q) params.set("q", page.q);
  if (record !== null) params.set("record", String(record));
  const path = page.page === "projects" ? "projects" : page.page === "topic" ? `topic/${encodeURIComponent(page.name)}` : "";
  const query = params.toString();
  return `#${path}${query ? `?${query}` : ""}`;
}

export const topicHref = (name: string) => toHash({ page: "topic", name });
export const go = (hash: string) => { location.hash = hash; };
