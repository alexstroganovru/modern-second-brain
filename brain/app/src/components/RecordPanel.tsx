import { useEffect, useState } from "react";
import { api, type RecordCard } from "../api";
import { dm, n, sourceColor } from "../format";
import { Icon } from "./Icon";
import { TYPE_WORD } from "./SearchHero";

const STATUS: Record<string, string> = { active: "", replaced: "заменён", done: "выполнено", cancelled: "отменено", wrong: "ошибка" };

// Карточка записи боковой панелью: пересказ, знания, факты из неё, похожие записи и начало текста.
export function RecordPanel({ id, sources, onClose, onOpen }: {
  id: number; sources: { source: string }[]; onClose: () => void; onOpen: (id: number) => void;
}) {
  const [rec, setRec] = useState<RecordCard | null>(null);
  const [failed, setFailed] = useState<string | null>(null);

  useEffect(() => {
    let alive = true;
    setRec(null);
    setFailed(null);
    api.record(id).then((r) => { if (alive) setRec(r); }).catch((e: Error) => { if (alive) setFailed(e.message); });
    return () => { alive = false; };
  }, [id]);

  useEffect(() => {
    const key = (e: KeyboardEvent) => { if (e.key === "Escape") onClose(); };
    document.addEventListener("keydown", key);
    return () => document.removeEventListener("keydown", key);
  }, [onClose]);

  return (
    <>
      <div className="scrim" onClick={onClose} />
      <aside className="rp" role="dialog" aria-modal="true" aria-label="Карточка записи">
        <div className="rp-head">
          <div>
            {rec && (
              <div className="meta">
                <span className="dot" style={{ background: sourceColor(sources, rec.source) }} />
                <span>{rec.source_title}</span>
                {rec.project && <span className="topic">{rec.project.name}</span>}
                <span>{dm(rec.updated_at)}</span>
              </div>
            )}
            <h2>{rec ? rec.title : failed ? "Запись не открылась" : "Загрузка…"}</h2>
          </div>
          <button className="check" type="button" aria-label="Закрыть" title="Закрыть (Esc)" onClick={onClose}><Icon name="x" /></button>
        </div>
        {failed && <p className="banner">{failed}</p>}
        {rec && (
          <>
            {rec.summary && (<><h3>Кратко</h3><p>{rec.summary}</p></>)}
            {rec.atoms.length > 0 && (
              <>
                <h3>Знания · {rec.atoms.length}</h3>
                <ul>{rec.atoms.map((a, i) => <li key={i}><span className="ty">{TYPE_WORD[a.type] ?? (a.type || "знание")}</span>{a.text}</li>)}</ul>
              </>
            )}
            {rec.facts.length > 0 && (
              <>
                <h3>Факты из этой записи</h3>
                <ul>{rec.facts.map((f) => <li key={f.id}><span className="ty">{f.topic}</span>{f.text}{STATUS[f.status] && <span className="hint"> — {STATUS[f.status]}</span>}</li>)}</ul>
              </>
            )}
            {rec.questions.length > 0 && (<><h3>Как это будут искать</h3><ul>{rec.questions.map((q) => <li key={q}>{q}</li>)}</ul></>)}
            {rec.similar.length > 0 && (
              <>
                <h3>Похожие записи</h3>
                <ul>{rec.similar.map((s) => <li key={s.id}><button className="sim" type="button" onClick={() => onOpen(s.id)}>{s.title}</button></li>)}</ul>
              </>
            )}
            <h3>Начало записи · {n(rec.body_len)} знаков</h3>
            <pre>{rec.preview}{rec.body_len > rec.preview.length && "…"}</pre>
          </>
        )}
      </aside>
    </>
  );
}
