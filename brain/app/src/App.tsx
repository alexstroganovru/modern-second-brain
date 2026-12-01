import { useCallback, useEffect, useRef, useState } from "react";
import { api, ApiError, type Fact, type Home } from "./api";
import { Activity } from "./components/Activity";
import { AttentionCard } from "./components/AttentionCard";
import { ChangesCard } from "./components/ChangesCard";
import { HowItWorks, type HowState } from "./components/HowItWorks";
import { RecordPanel } from "./components/RecordPanel";
import { SearchHero } from "./components/SearchHero";
import { StatStrip } from "./components/StatStrip";
import { Toast, type ToastState } from "./components/Toast";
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

// Карточка записи живёт в адресе: #record/123 — её можно открыть по ссылке и закрыть кнопкой «Назад».
const readHash = (): number | null => {
  const m = /^#record\/(\d+)$/.exec(location.hash);
  return m ? Number(m[1]) : null;
};

export function App() {
  const [home, setHome] = useState<Home | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [tab, setTab] = useState<AttTab>("overdue");
  const picked = useRef(false);
  const [how, setHow] = useState<HowState>({ open: false, step: null });
  const [toast, setToast] = useState<ToastState | null>(null);
  const closeToast = useCallback(() => setToast(null), []);
  const [recordId, setRecordId] = useState<number | null>(readHash);
  useEffect(() => {
    const onHash = () => setRecordId(readHash());
    addEventListener("hashchange", onHash);
    return () => removeEventListener("hashchange", onHash);
  }, []);
  const openRecord = useCallback((id: number) => { location.hash = `record/${id}`; }, []);
  const closeRecord = useCallback(() => {
    history.replaceState(null, "", location.pathname + location.search);
    setRecordId(null);
  }, []);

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

  // «Готово»: задача сразу уходит из списка; не получилось — возвращаем и говорим об этом.
  const closeTask = async (fact: Fact) => {
    const without = (list: Fact[]) => list.filter((f) => f.id !== fact.id);
    setHome((h) => h && {
      ...h, attention: { ...h.attention, overdue: without(h.attention.overdue), open: without(h.attention.open), stale: without(h.attention.stale) },
    });
    try {
      await api.setStatus(fact.id, "done");
      setToast({
        text: "Задача закрыта",
        action: {
          label: "Вернуть",
          run: () => {
            api.setStatus(fact.id, "active").catch((e) => setToast({ text: `Не получилось вернуть задачу: ${message(e)}` })).finally(() => void load());
          },
        },
      });
    } catch (e) {
      setToast({ text: `Не получилось закрыть задачу: ${message(e)}` });
      void load();
    }
  };
  const toChanges = () => document.getElementById("changes")?.scrollIntoView({ behavior: "smooth", block: "center" });

  return (
    <>
      <TopBar sync={home?.sync ?? null} onSync={() => setHow({ open: true, step: "sources" })} />
      <main className="wrap">
        {error && <p className="banner" role="alert">{error}</p>}
        {home ? (
          <>
            <SearchHero home={home} onOpen={openRecord} />
            <StatStrip home={home} tab={tab} onTab={setTab} onWeek={toChanges} />
            <div className="section rise">
              <div className="sec-head"><h2>Сейчас</h2></div>
              <div className="grid cols-2-1">
                <AttentionCard attention={home.attention} tab={tab} onTab={setTab} onDone={closeTask} />
                <ChangesCard changes={home.changes} />
              </div>
            </div>
            <Activity home={home} />
            <HowItWorks home={home} open={how.open} step={how.step} onChange={setHow} />
            <footer />
          </>
        ) : (
          !error && <Skeleton />
        )}
      </main>
      {recordId !== null && <RecordPanel id={recordId} sources={home?.sources ?? []} onClose={closeRecord} onOpen={openRecord} />}
      {toast && <Toast {...toast} onClose={closeToast} />}
    </>
  );
}
