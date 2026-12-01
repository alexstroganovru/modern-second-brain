import { useEffect, useState } from "react";
import type { Sync } from "../api";
import { dm, hm, plural } from "../format";
import { Icon } from "./Icon";

// «Проекты», «Граф» и «База» на этапе 1 открывают старую панель в новой вкладке.
const LEGACY: [string, string][] = [["Проекты", "/legacy/#projects"], ["Граф", "/legacy/#graph"], ["База", "/legacy/#records"]];
const THEME_KEY = "brain.theme";

function syncLabel(sync: Sync): string {
  if (sync.state === "sync" || sync.state === "summarize") return "Идёт синхронизация";
  if (!sync.finished_at) return "Синхронизации ещё не было";
  return `${dm(sync.finished_at)}, ${hm(sync.finished_at)}`;
}

export function TopBar({ sync, onSync }: { sync: Sync | null; onSync: () => void }) {
  const [theme, setTheme] = useState<string | null>(() => localStorage.getItem(THEME_KEY));

  useEffect(() => {
    if (theme) document.documentElement.dataset.theme = theme;
  }, [theme]);

  const toggle = () => {
    const dark = theme ? theme === "dark" : matchMedia("(prefers-color-scheme: dark)").matches;
    const next = dark ? "light" : "dark";
    localStorage.setItem(THEME_KEY, next);
    setTheme(next);
  };
  const errors = sync?.errors.length ?? 0;

  return (
    <header className="top">
      <div className="wrap">
        <span className="brand">Второй мозг</span>
        <nav className="tabs" aria-label="Разделы">
          <button type="button" aria-current="page">Сегодня</button>
          {LEGACY.map(([name, href]) => (
            <a key={href} className="tablink" href={href} target="_blank" rel="noopener" title="Откроется прежняя панель">
              {name}<Icon name="out" />
            </a>
          ))}
        </nav>
        <span className="sp" />
        {sync && (
          <button className="chip" type="button" id="sync" onClick={onSync} title="Когда обновлялись данные и состояние источников">
            <span className={`dot${errors ? " err" : ""}`} />
            {syncLabel(sync)}
            {errors > 0 && <span className="warn"> · {errors} {plural(errors, ["ошибка", "ошибки", "ошибок"])}</span>}
          </button>
        )}
        <button className="chip" type="button" id="theme" onClick={toggle}>Тема</button>
      </div>
    </header>
  );
}
