"""Ядро знаний: темы и факты с жизненным циклом.

Факт — одно утверждение по одной теме. Он никогда не удаляется, только меняет статус:
active → replaced (заменён более новым), done (выполнен), cancelled (отменён), wrong (ошибка).
Спека: docs/superpowers/specs/2026-11-28-knowledge-core-design.md.
"""
from __future__ import annotations

import re
import sqlite3
from typing import List, Optional

from .timeutil import now_iso

TYPES = ("state", "decision", "task", "agreement", "priority", "idea")
KINDS = ("project", "person", "area", "self")
STATUSES = ("active", "replaced", "done", "cancelled", "wrong")
DATE = re.compile(r"^\d{4}-\d{2}-\d{2}$")


def normalize(name) -> str:
    return re.sub(r"\s+", " ", str(name or "").lower().replace("ё", "е")).strip()


def add_alias(conn: sqlite3.Connection, topic_id: int, alias: str) -> None:
    key = normalize(alias)
    if key:
        conn.execute("INSERT OR IGNORE INTO topic_aliases (alias, topic_id) VALUES (?, ?)", (key, topic_id))


def find_topic(conn: sqlite3.Connection, name: str) -> Optional[sqlite3.Row]:
    return conn.execute(
        "SELECT t.* FROM topic_aliases a JOIN topics t ON t.id = a.topic_id WHERE a.alias = ?",
        (normalize(name),)).fetchone()


def similar_topics(conn: sqlite3.Connection, name: str, limit: int = 10) -> List[sqlite3.Row]:
    key = normalize(name)
    if not key:
        return []
    return conn.execute(
        """SELECT DISTINCT t.* FROM topic_aliases a JOIN topics t ON t.id = a.topic_id
           WHERE a.alias LIKE ? ORDER BY t.name LIMIT ?""", (f"%{key}%", limit)).fetchall()


def get_or_create_topic(conn: sqlite3.Connection, name: str, kind: str = "area",
                        now: Optional[str] = None) -> sqlite3.Row:
    """Тема по имени или синониму; не нашлась — создаётся. Тема «я» (self) на базу одна:
    новое имя для неё становится синонимом."""
    kind = kind if kind in KINDS else "area"
    if kind == "self":
        row = conn.execute("SELECT * FROM topics WHERE kind = 'self' ORDER BY id LIMIT 1").fetchone()
        if row:
            add_alias(conn, row["id"], name)
            return row
    row = find_topic(conn, name)
    if row:
        return row
    title = " ".join(str(name or "").split()) or "Без темы"
    cur = conn.execute("INSERT INTO topics (name, kind, created_at) VALUES (?, ?, ?)",
                       (title, kind, now or now_iso()))
    add_alias(conn, cur.lastrowid, title)
    return conn.execute("SELECT * FROM topics WHERE id = ?", (cur.lastrowid,)).fetchone()


def list_topics(conn: sqlite3.Connection) -> List[dict]:
    rows = conn.execute(
        """SELECT t.id, t.name, t.kind,
                  (SELECT COUNT(*) FROM facts f WHERE f.topic_id = t.id AND f.status = 'active') AS active,
                  (SELECT GROUP_CONCAT(alias, ', ') FROM topic_aliases a WHERE a.topic_id = t.id) AS aliases
           FROM topics t ORDER BY t.name""").fetchall()
    return [dict(r) for r in rows]


def topics_prompt(conn: sqlite3.Connection) -> str:
    """Список тем для промпта извлечения: модель берёт имя из него или называет новую тему."""
    lines = [f"- {t['name']} ({t['kind']}; синонимы: {t['aliases']})" for t in list_topics(conn)]
    return "Известные темы:\n" + "\n".join(lines) if lines else "Известных тем пока нет."


def get_fact(conn: sqlite3.Connection, fact_id: int) -> Optional[sqlite3.Row]:
    return conn.execute("SELECT * FROM facts WHERE id = ?", (fact_id,)).fetchone()


def current(conn: sqlite3.Connection, fact_id: int) -> Optional[sqlite3.Row]:
    """Факт по номеру; если его заменили — тот, что действует сейчас."""
    row, seen = get_fact(conn, fact_id), set()
    while row is not None and row["status"] == "replaced" and row["replaced_by"] and row["id"] not in seen:
        seen.add(row["id"])
        row = get_fact(conn, row["replaced_by"])
    return row


def reindex_fact(conn: sqlite3.Connection, fact_id: int) -> None:
    """В поиск попадают только актуальные факты."""
    conn.execute("DELETE FROM facts_fts WHERE rowid = ?", (fact_id,))
    row = conn.execute(
        "SELECT f.text, f.status, t.name FROM facts f JOIN topics t ON t.id = f.topic_id WHERE f.id = ?",
        (fact_id,)).fetchone()
    if row and row["status"] == "active":
        conn.execute("INSERT INTO facts_fts (rowid, text, topic) VALUES (?, ?, ?)",
                     (fact_id, row["text"], row["name"]))


def add_source(conn: sqlite3.Connection, fact_id: int, record_id: int, mentioned_at: str) -> None:
    conn.execute("INSERT OR IGNORE INTO fact_sources (fact_id, record_id) VALUES (?, ?)", (fact_id, record_id))
    conn.execute("UPDATE facts SET last_mentioned_at = MAX(last_mentioned_at, ?) WHERE id = ?",
                 (mentioned_at, fact_id))


def add_fact(conn: sqlite3.Connection, topic_id: int, type_: str, text: str, valid_from: str, author: str,
             status: str = "active", replaced_by: Optional[int] = None, client: Optional[str] = None,
             due: Optional[str] = None, record_id: Optional[int] = None, now: Optional[str] = None) -> int:
    now = now or now_iso()
    cur = conn.execute(
        """INSERT INTO facts (topic_id, type, text, status, replaced_by, valid_from, last_mentioned_at,
               due, author, client, created_at, updated_at)
           VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
        (topic_id, type_, text, status, replaced_by, valid_from, valid_from, due, author, client, now, now))
    fact_id = cur.lastrowid
    if record_id is not None:
        add_source(conn, fact_id, record_id, valid_from)
    reindex_fact(conn, fact_id)
    return fact_id


def change_status(conn: sqlite3.Connection, fact_id: int, status: str, replaced_by: Optional[int] = None,
                  closed_at: Optional[str] = None, now: Optional[str] = None) -> None:
    now = now or now_iso()
    conn.execute(
        """UPDATE facts SET status = ?, replaced_by = COALESCE(?, replaced_by), closed_at = ?, updated_at = ?
           WHERE id = ?""",
        (status, replaced_by, closed_at or now, now, fact_id))
    reindex_fact(conn, fact_id)


def set_conflict(conn: sqlite3.Connection, fact_id: int, note: str, now: Optional[str] = None) -> None:
    conn.execute("UPDATE facts SET conflict_note = ?, updated_at = ? WHERE id = ?", (note, now or now_iso(), fact_id))


def merge_topics(conn: sqlite3.Connection, source: str, target: str) -> str:
    """Факты темы source переезжают в target, её имя и синонимы становятся синонимами target."""
    src, dst = find_topic(conn, source), find_topic(conn, target)
    if src is None or dst is None:
        raise ValueError(f"тема не найдена: {source if src is None else target}")
    if src["id"] == dst["id"]:
        raise ValueError("это одна и та же тема")
    moved = conn.execute("UPDATE facts SET topic_id = ? WHERE topic_id = ?", (dst["id"], src["id"])).rowcount
    conn.execute("UPDATE topic_aliases SET topic_id = ? WHERE topic_id = ?", (dst["id"], src["id"]))
    conn.execute("DELETE FROM topics WHERE id = ?", (src["id"],))
    for (fact_id,) in conn.execute("SELECT id FROM facts WHERE topic_id = ?", (dst["id"],)).fetchall():
        reindex_fact(conn, fact_id)
    conn.commit()
    return f"«{src['name']}» влита в «{dst['name']}»: фактов перенесено {moved}, имя стало синонимом"
