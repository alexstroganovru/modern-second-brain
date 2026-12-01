"""Данные для панели-приложения: те же выборки, что у страниц для ИИ (pages), но структурой для JSON.

Сервер (server.py) только отдаёт то, что собрано здесь. Спека:
docs/superpowers/specs/2026-12-01-dashboard-app-design.md.
"""
from __future__ import annotations

import sqlite3
from collections import Counter
from datetime import datetime, timedelta, timezone
from typing import Dict, List, Optional

from . import connectors, context, dashboard, facts, health, pages, projects, topics
from . import status as status_mod
from .timeutil import age_days, parse

ISO = "%Y-%m-%dT%H:%M:%SZ"
WEEKS, WORK_DAYS = 12, 7
WORK_LIMIT, CHANGES_LIMIT, TOPICS_LIMIT, WEEK_TOPICS = 5, 20, 8, 7


def _now(now: Optional[datetime]) -> datetime:
    return now or datetime.now(timezone.utc)


def _since(days: int, now: Optional[datetime]) -> str:
    return (_now(now) - timedelta(days=days)).strftime(ISO)


def fact_json(conn: sqlite3.Connection, f, now: Optional[datetime] = None) -> dict:
    records = [r[0] for r in conn.execute(
        "SELECT record_id FROM fact_sources WHERE fact_id = ? ORDER BY record_id DESC LIMIT 3", (f["id"],))]
    return {"id": f["id"], "topic": f["topic_name"], "type": f["type"], "text": f["text"],
            "valid_from": f["valid_from"], "due": f["due"], "overdue_days": pages.overdue_days(f, now),
            "age_days": int(age_days(f["valid_from"], _now(now))), "records": records}


def attention(conn: sqlite3.Connection, cfg: dict, now: Optional[datetime] = None) -> dict:
    """Открытые задачи и договорённости — так же, как на странице open_items, и свежие приоритеты."""
    stale_days = int(cfg["knowledge"]["stale_days"])
    rows = pages.open_sorted(pages._facts(conn, "f.status = 'active' AND f.type IN ('task', 'agreement')"))
    priorities = [f for f in pages._facts(conn, "f.status = 'active' AND f.type = 'priority'")
                  if not pages.is_stale(f, now, stale_days)]

    def to_json(items) -> List[dict]:
        return [fact_json(conn, f, now) for f in items]

    return {
        "overdue": to_json(f for f in rows if pages.overdue_days(f, now)),
        "open": to_json(f for f in rows if not pages.overdue_days(f, now) and not pages.is_stale(f, now, stale_days)),
        "stale": to_json(f for f in rows if pages.is_stale(f, now, stale_days)),
        "priorities": to_json(priorities),
    }


def topic_stats(conn: sqlite3.Connection) -> dict:
    """Темы с актуальными фактами в них самих или в частях: сколько их, каких видов и самые наполненные."""
    tree = facts.list_topics(conn)
    total = {t["id"]: t["active"] for t in tree}
    for t in reversed(tree):  # части стоят после родителя: снизу вверх суммы доходят до верхних тем
        if t["parent_id"] in total:
            total[t["parent_id"]] += total[t["id"]]
    shown = [t for t in tree if total[t["id"]]]
    top = sorted((t for t in shown if t["depth"] == 0), key=lambda t: -total[t["id"]])[:TOPICS_LIMIT]
    return {"total": len(shown), "kinds": dict(Counter(t["kind"] for t in shown)),
            "top": [{"name": t["name"], "kind": t["kind"], "total": total[t["id"]]} for t in top]}


def counts(conn: sqlite3.Connection, topics_total: int) -> dict:
    registry = connectors.registry()
    with_records = {r[0] for r in conn.execute("SELECT DISTINCT source FROM records")}
    knowledge = sum(len(context.atoms_of(r[0])) for r in conn.execute(
        "SELECT atoms FROM records WHERE atoms IS NOT NULL AND atoms != ''"))
    return {
        "sources_on": sum(1 for m in registry if m["source"] in with_records),
        "sources_all": len(registry),
        "records": conn.execute("SELECT COUNT(*) FROM records").fetchone()[0],
        "knowledge": knowledge,
        "facts": conn.execute("SELECT COUNT(*) FROM facts WHERE status = 'active'").fetchone()[0],
        "topics": topics_total,
    }


def work(conn: sqlite3.Connection, now: Optional[datetime] = None) -> dict:
    """Где шла работа: записи за неделю по проектам. Проект — папка или репозиторий (projects.project_key)."""
    groups: Dict[str, dict] = {}
    total = 0
    for r in conn.execute(
            """SELECT project, COALESCE(ai_title, title) AS title FROM records
               WHERE updated_at > ? ORDER BY updated_at DESC""", (_since(WORK_DAYS, now),)):
        total += 1
        key, name = projects.project_key(r["project"])
        if not key:
            continue
        group = groups.setdefault(key, {"key": key, "name": name, "count": 0, "last_title": r["title"]})
        group["count"] += 1
    items = sorted(groups.values(), key=lambda g: -g["count"])
    return {"records": total, "projects": len(items), "items": items[:WORK_LIMIT]}


def weekly(conn: sqlite3.Connection, now: Optional[datetime] = None) -> List[dict]:
    """Записи по неделям (понедельник — начало), по дате последней активности. Старые недели первыми."""
    today = _now(now).date()
    monday = today - timedelta(days=today.weekday())
    starts = [monday - timedelta(weeks=i) for i in range(WEEKS - 1, -1, -1)]
    since = datetime.combine(starts[0], datetime.min.time(), timezone.utc).strftime(ISO)
    count: Counter = Counter()
    for (updated,) in conn.execute("SELECT updated_at FROM records WHERE updated_at >= ?", (since,)):
        dt = parse(updated)
        if dt is not None:
            day = dt.date()
            count[day - timedelta(days=day.weekday())] += 1
    return [{"week": s.isoformat(), "count": count[s]} for s in starts]


def sources(conn: sqlite3.Connection, now: Optional[datetime] = None) -> List[dict]:
    total = dict(conn.execute("SELECT source, COUNT(*) FROM records GROUP BY source").fetchall())
    week = dict(conn.execute("SELECT source, COUNT(*) FROM records WHERE updated_at > ? GROUP BY source",
                             (_since(WORK_DAYS, now),)).fetchall())
    # sync_state ведётся по имени коннектора, записи — по источнику (connectors.registry).
    errors = dict(conn.execute("SELECT source, last_error FROM sync_state WHERE last_error IS NOT NULL").fetchall())
    silent = {s["source"]: s["silent_days"] for s in health.sources(conn, now)}
    return [{"source": m["source"], "title": m["title"], "about": m["about"],
             "records": total.get(m["source"], 0), "week": week.get(m["source"], 0),
             "error": errors.get(m["connector"]), "silent_days": silent.get(m["source"])}
            for m in connectors.registry()]


def week_topics(conn: sqlite3.Connection, cfg: dict, now: Optional[datetime] = None) -> List[str]:
    """Темы недели: ключевые слова карточек, которые встретились в записях недели хотя бы дважды."""
    banned = {topics.normalize(s) for s in (cfg.get("topic_stopwords") or ())}
    count: Counter = Counter()
    display: Dict[str, str] = {}
    for r in conn.execute(
            """SELECT keywords, COALESCE(ai_title, title) AS title FROM records
               WHERE updated_at > ? AND keywords IS NOT NULL AND keywords != ''""", (_since(WORK_DAYS, now),)):
        for key, word in topics.record_topics(r["keywords"], r["title"]):
            if key not in banned:
                count[key] += 1
                display.setdefault(key, word)
    return [display[k] for k, c in count.most_common(WEEK_TOPICS) if c >= 2]


def fact_types(conn: sqlite3.Connection) -> List[dict]:
    rows = dict(conn.execute("SELECT type, COUNT(*) FROM facts WHERE status = 'active' GROUP BY type").fetchall())
    return [{"type": t, "title": pages.TYPE_TITLES[t], "count": rows[t]} for t in facts.TYPES if rows.get(t)]


def sync_state(conn: sqlite3.Connection, cfg: dict) -> dict:
    """Что brain делает сейчас (data/status.json) и ошибки источников."""
    st = status_mod.read(status_mod.status_path(cfg))
    state = st.get("state") or "none"
    if state in ("sync", "summarize") and not dashboard._alive(st.get("pid")):
        state = "interrupted"
    errors = [{"source": r["source"], "error": r["last_error"]} for r in conn.execute(
        "SELECT source, last_error FROM sync_state WHERE last_error IS NOT NULL ORDER BY source")]
    return {"state": state, "finished_at": st.get("finished_at"), "progress": st.get("progress"), "errors": errors}


def home(conn: sqlite3.Connection, cfg: dict, now: Optional[datetime] = None) -> dict:
    changed = pages.change_items(conn, now)
    stats = topic_stats(conn)
    return {
        "generated_at": _now(now).strftime(ISO),
        "counts": counts(conn, stats["total"]),
        "attention": attention(conn, cfg, now),
        "changes": {"total": len(changed), "items": changed[:CHANGES_LIMIT]},
        "work": work(conn, now),
        "weekly": weekly(conn, now),
        "sources": sources(conn, now),
        "week_topics": week_topics(conn, cfg, now),
        "fact_types": fact_types(conn),
        "topics": stats,
        "sync": sync_state(conn, cfg),
    }
