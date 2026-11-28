"""Ядро знаний: темы и факты с жизненным циклом.

Факт — одно утверждение по одной теме. Он никогда не удаляется, только меняет статус:
active → replaced (заменён более новым), done (выполнен), cancelled (отменён), wrong (ошибка).
Спека: docs/superpowers/specs/2026-11-28-knowledge-core-design.md.
"""
from __future__ import annotations

import re
import sqlite3
from datetime import datetime, timedelta, timezone
from typing import Iterable, List, Optional

from .search import query_terms
from .timeutil import now_iso

TYPES = ("state", "decision", "task", "agreement", "priority", "idea")
KINDS = ("project", "person", "area", "self")
STATUSES = ("active", "replaced", "done", "cancelled", "wrong")
DATE = re.compile(r"^\d{4}-\d{2}-\d{2}$")


REPO = re.compile(r"^[\w.-]+/([\w.-]+)$")


def normalize(name) -> str:
    """Ключ синонима: без регистра, пробелов, дефисов и кавычек, у репозитория owner/name — только name.
    Так «Simple Claw» и «SimpleClaw», «club-landing» и «vladilenm/club_landing» — одна тема."""
    text = str(name or "").strip().lower().replace("ё", "е")
    repo = REPO.match(text)
    if repo:
        text = repo.group(1)
    return re.sub(r"[\W_]+", "", text)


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


def clean_candidates(raw) -> List[dict]:
    """Кандидаты из ответа модели. Без текста, без темы или с неизвестным типом — отбрасываются.
    Решение или приоритет другого человека — не решение пользователя: такой кандидат становится состоянием."""
    out = []
    for item in raw if isinstance(raw, list) else []:
        if not isinstance(item, dict):
            continue
        text = " ".join(str(item.get("text") or "").split())
        topic = " ".join(str(item.get("topic") or "").split())
        type_ = str(item.get("type") or "").strip()
        # Модель иногда пишет в тему название типа или вида («state», «project») — это не тема.
        if not text or not topic or type_ not in TYPES or normalize(topic) in TYPES + KINDS:
            continue
        said_by = "other" if str(item.get("said_by") or "").strip() == "other" else "me"
        if said_by == "other" and type_ in ("decision", "priority"):
            type_ = "state"
        kind = str(item.get("topic_kind") or "").strip()
        due = str(item.get("due") or "").strip()
        out.append({"text": text[:500], "topic": topic[:120], "topic_kind": kind if kind in KINDS else "area",
                    "type": type_, "said_by": said_by, "due": due if DATE.match(due) else None})
    return out


def queue_candidates(conn: sqlite3.Connection, record_id: int, valid_from: str, items: Iterable[dict]) -> int:
    """Кандидаты записи в очередь сведения. Несведённые кандидаты прошлой версии записи заменяются:
    модель пересказала запись заново целиком."""
    conn.execute("DELETE FROM fact_candidates WHERE record_id = ? AND status = 'pending'", (record_id,))
    count = 0
    for c in items:
        conn.execute(
            """INSERT INTO fact_candidates (record_id, topic, topic_kind, type, text, said_by, due, valid_from)
               VALUES (?, ?, ?, ?, ?, ?, ?, ?)""",
            (record_id, c["topic"], c["topic_kind"], c["type"], c["text"], c["said_by"], c["due"], valid_from))
        count += 1
    return count


def mark_for_extraction(conn: sqlite3.Connection, days: Optional[int] = None, ids: Optional[List[int]] = None,
                        now: Optional[datetime] = None) -> int:
    """Отправить уже пересказанные записи на пересказ заново, чтобы извлечь из них факты:
    извлечение идёт в том же вызове модели, что карточка."""
    if ids:
        marks = ", ".join("?" * len(ids))
        cur = conn.execute(f"UPDATE records SET summarized_hash = NULL WHERE id IN ({marks})", [int(i) for i in ids])
    else:
        since = ((now or datetime.now(timezone.utc)) - timedelta(days=int(days or 0))).strftime("%Y-%m-%dT%H:%M:%SZ")
        cur = conn.execute("UPDATE records SET summarized_hash = NULL WHERE updated_at > ? AND summarized_at IS NOT NULL",
                           (since,))
    conn.commit()
    return cur.rowcount


def search_facts(conn: sqlite3.Connection, query: str, limit: int = 5) -> List[sqlite3.Row]:
    """Актуальные факты под запрос — то же усечение слов, что у поиска по записям."""
    terms = query_terms(query)
    if not terms:
        return []
    match = " OR ".join('"' + t.replace('"', '""') + '"' for t in terms)
    return conn.execute(
        """SELECT f.*, t.name AS topic_name FROM facts_fts JOIN facts f ON f.id = facts_fts.rowid
           JOIN topics t ON t.id = f.topic_id
           WHERE facts_fts MATCH ? AND f.status = 'active'
           ORDER BY bm25(facts_fts), f.valid_from DESC LIMIT ?""", (match, limit)).fetchall()


STATUS_DONE_WORDS = {"done": "выполнено", "cancelled": "отменено", "wrong": "помечено как ошибка"}


def remember(conn: sqlite3.Connection, text, topic: str, type_: str, topic_kind: Optional[str] = None,
             due: Optional[str] = None, replaces: Iterable[int] = (), closes: Iterable[int] = (),
             client: Optional[str] = None, now: Optional[str] = None) -> str:
    """Факт со слов человека. Главнее вывода модели: фоновое сведение его не меняет.
    Заменяемые и закрываемые номера выбирает ИИ, с которым человек говорит. Всё проверяется до записи."""
    text = " ".join(str(text or "").split())
    if not text:
        raise ValueError("text: пустой факт")
    if not " ".join(str(topic or "").split()):
        raise ValueError("topic: нужна тема — проект, человек, область или «я»")
    if type_ not in TYPES:
        raise ValueError("type: одно из " + ", ".join(TYPES))
    due = str(due or "").strip() or None
    if due and not DATE.match(due):
        raise ValueError("due: дата в виде ГГГГ-ММ-ДД")
    replaces, closes = [int(x) for x in replaces or []], [int(x) for x in closes or []]
    targets = {}
    for fact_id in replaces + closes:
        row = get_fact(conn, fact_id)
        if row is None or row["status"] != "active":
            raise ValueError(f"№{fact_id} нет или он уже не актуален — открой topic и возьми номер оттуда")
        targets[fact_id] = row
    now = now or now_iso()
    t = get_or_create_topic(conn, topic, topic_kind or "area", now)
    new_id = add_fact(conn, t["id"], type_, text, now, "human", client=client, due=due, now=now)
    notes = [f"Записал №{new_id} в тему «{t['name']}»."]
    for fact_id in replaces:
        old = targets[fact_id]
        change_status(conn, fact_id, "replaced", replaced_by=new_id, closed_at=now, now=now)
        notes.append(f"Заменил №{fact_id} ({old['text']}, от {old['valid_from'][:10]}).")
    for fact_id in closes:
        change_status(conn, fact_id, "done", closed_at=now, now=now)
        notes.append(f"Закрыл №{fact_id} ({targets[fact_id]['text']}).")
    conn.commit()
    return " ".join(notes)


def set_status(conn: sqlite3.Connection, fact_id, status: str, now: Optional[str] = None) -> str:
    if status not in STATUS_DONE_WORDS:
        raise ValueError("status: одно из " + ", ".join(STATUS_DONE_WORDS))
    try:
        row = get_fact(conn, int(fact_id))
    except (TypeError, ValueError):
        row = None
    if row is None:
        raise ValueError(f"№{fact_id} нет")
    change_status(conn, row["id"], status, now=now)
    conn.commit()
    return f"№{row['id']} ({row['text']}) — {STATUS_DONE_WORDS[status]}. Факт остаётся в истории."
