import { useCallback, useEffect, useRef, useState } from "react";
import { api, ApiError, type Home } from "./api";
import { StatStrip } from "./components/StatStrip";
import { TopBar } from "./components/TopBar";

export type AttTab = "overdue" | "open" | "stale" | "priorities";
export type Step = "sources" | "records" | "facts" | "topics";

const message = (e: unknown) => (e instanceof ApiError ? e.message : "Не получилось загрузить данные");

function Skeleton() {
  return (
    <div aria-busy="true" aria-label="Загрузка">
      <div className="skel" style={{ height: 180, marginTop: 44 }} />
      <div className="skel" style={{ height: 56, marginTop: 28 }} />
      <div className="skel" style={{ height: 320, marginTop: 28 }} />
    </div>
  );
}

export function App() {
  const [home, setHome] = useState<Home | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [tab, setTab] = useState<AttTab>("overdue");
  const picked = useRef(false);

  const load = useCallback(async () => {
    try {
      const data = await api.home();
      setHome(data);
      setError(null);
      if (!picked.current) {
        picked.current = true;
        setTab(data.attention.overdue.length ? "overdue" : "open");
      }
    } catch (e) {
      setError(message(e));
    }
  }, []);

  useEffect(() => { void load(); }, [load]);

  // Сервер недоступен — пробуем снова раз в 5 секунд.
  useEffect(() => {
    if (!error) return;
    const id = setInterval(() => { void load(); }, 5000);
    return () => clearInterval(id);
  }, [error, load]);

  // Раз в 30 секунд сверяем состояние синхронизации; закончилась новая — перечитываем экран.
  const finished = home?.sync.finished_at ?? null;
  useEffect(() => {
    if (error) return;
    const id = setInterval(async () => {
      try {
        const sync = await api.status();
        if (sync.finished_at !== finished) void load();
        else setHome((h) => h && { ...h, sync });
      } catch (e) {
        setError(message(e));
      }
    }, 30000);
    return () => clearInterval(id);
  }, [error, finished, load]);

  return (
    <>
      <TopBar sync={home?.sync ?? null} onSync={() => undefined} />
      <main className="wrap">
        {error && <p className="banner" role="alert">{error}</p>}
        {home ? (
          <StatStrip home={home} tab={tab} onTab={setTab} onWeek={() => undefined} />
        ) : (
          !error && <Skeleton />
        )}
      </main>
    </>
  );
}
