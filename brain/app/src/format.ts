// Числа, склонения и даты по-русски.
const nf = new Intl.NumberFormat("ru-RU");
export const n = (x: number) => nf.format(x);

export type Forms = [string, string, string];

export function plural(x: number, [one, few, many]: Forms): string {
  const a = Math.abs(x) % 100;
  const b = a % 10;
  if (a > 10 && a < 20) return many;
  if (b === 1) return one;
  return b >= 2 && b <= 4 ? few : many;
}

export const words = (x: number, forms: Forms) => `${n(x)} ${plural(x, forms)}`;

// «2026-12-02» без времени — полдень, чтобы дата не съехала на день в часовых поясах западнее UTC.
const date = (iso: string) => new Date(/^\d{4}-\d\d-\d\d$/.test(iso) ? `${iso}T12:00:00` : iso);
export const dm = (iso: string) => date(iso).toLocaleDateString("ru-RU", { day: "numeric", month: "short" }).replace(".", "");
export const hm = (iso: string) => date(iso).toLocaleTimeString("ru-RU", { hour: "2-digit", minute: "2-digit" });

// Цвет источника — по его месту в списке источников главного экрана.
export function sourceColor(sources: { source: string }[], key: string): string {
  const i = sources.findIndex((s) => s.source === key);
  return `var(--s${(Math.max(i, 0) % 7) + 1})`;
}

export const RECORDS: Forms = ["запись", "записи", "записей"];
