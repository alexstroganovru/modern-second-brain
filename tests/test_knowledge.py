"""Тесты ядра знаний: /usr/bin/python3 -m unittest tests.test_knowledge (из корня проекта)."""
from __future__ import annotations

import contextlib
import copy
import io
import json
import os
import sys
import tempfile
import unittest
from datetime import datetime, timezone
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from brain import config, db, facts, summarize  # noqa: E402
from brain.connectors.base import Record  # noqa: E402

NOW = datetime(2026, 11, 28, 12, 0, tzinfo=timezone.utc)


def make_cfg(tmp: Path) -> dict:
    cfg = copy.deepcopy(config.DEFAULTS)
    cfg["db_path"] = str(tmp / "brain.db")
    cfg["llm"].update(base_url="http://llm.invalid/v1", model="m", min_chars=0)
    cfg.setdefault("knowledge", {})["enabled"] = True
    return cfg


def fresh_db():
    cfg = make_cfg(Path(tempfile.mkdtemp()))
    return cfg, db.connect(cfg["db_path"])


def record(conn, ext, updated, body="текст записи", title="Запись") -> int:
    db.upsert(conn, Record("codex", ext, title, body, updated))
    conn.commit()
    return conn.execute("SELECT id FROM records WHERE external_id = ?", (ext,)).fetchone()[0]


class TopicTests(unittest.TestCase):
    def setUp(self):
        self.cfg, self.conn = fresh_db()

    def test_topic_is_found_by_any_alias_ignoring_case_and_yo(self):
        t = facts.get_or_create_topic(self.conn, "Клуб Незаменимые", "project")
        facts.add_alias(self.conn, t["id"], "Клуб")
        self.assertEqual(facts.find_topic(self.conn, "  клуб   незаменимые ")["id"], t["id"])
        self.assertEqual(facts.get_or_create_topic(self.conn, "КЛУБ", "area")["id"], t["id"])
        self.assertEqual(facts.normalize("Ёлка  Новая"), "елка новая")

    def test_self_topic_is_single(self):
        me = facts.get_or_create_topic(self.conn, "я", "self")
        again = facts.get_or_create_topic(self.conn, "Владилен", "self")
        self.assertEqual(me["id"], again["id"])
        self.assertEqual(facts.find_topic(self.conn, "владилен")["id"], me["id"])

    def test_unknown_kind_becomes_area(self):
        self.assertEqual(facts.get_or_create_topic(self.conn, "Финансы", "что-то")["kind"], "area")

    def test_topics_prompt_lists_names_and_aliases(self):
        self.assertEqual(facts.topics_prompt(self.conn), "Известных тем пока нет.")
        t = facts.get_or_create_topic(self.conn, "Клуб", "project")
        facts.add_alias(self.conn, t["id"], "Незаменимые")
        self.assertIn("- Клуб (project; синонимы: ", facts.topics_prompt(self.conn))
        self.assertIn("незаменимые", facts.topics_prompt(self.conn))


class FactStoreTests(unittest.TestCase):
    def setUp(self):
        self.cfg, self.conn = fresh_db()
        self.topic = facts.get_or_create_topic(self.conn, "Клуб", "project")

    def add(self, text, when, type_="state"):
        return facts.add_fact(self.conn, self.topic["id"], type_, text, when, "model")

    def test_add_fact_links_source_and_is_searchable_while_active(self):
        rid = record(self.conn, "r1", "2026-11-01T00:00:00Z")
        fid = facts.add_fact(self.conn, self.topic["id"], "state", "Цена клуба 5000",
                             "2026-11-01T00:00:00Z", "model", record_id=rid)
        sources = [r[0] for r in self.conn.execute("SELECT record_id FROM fact_sources WHERE fact_id = ?", (fid,))]
        self.assertEqual(sources, [rid])
        hits = lambda: [r[0] for r in self.conn.execute("SELECT rowid FROM facts_fts WHERE facts_fts MATCH '\"цена\"'")]
        self.assertEqual(hits(), [fid])
        facts.change_status(self.conn, fid, "done", closed_at="2026-11-02T00:00:00Z")
        self.assertEqual(hits(), [])
        row = facts.get_fact(self.conn, fid)
        self.assertEqual((row["status"], row["closed_at"]), ("done", "2026-11-02T00:00:00Z"))

    def test_add_source_keeps_latest_mention(self):
        fid = self.add("Ревью лендинга", "2026-11-05T00:00:00Z", "task")
        facts.add_source(self.conn, fid, record(self.conn, "a", "2026-11-03T00:00:00Z"), "2026-11-03T00:00:00Z")
        self.assertEqual(facts.get_fact(self.conn, fid)["last_mentioned_at"], "2026-11-05T00:00:00Z")
        facts.add_source(self.conn, fid, record(self.conn, "b", "2026-11-09T00:00:00Z"), "2026-11-09T00:00:00Z")
        self.assertEqual(facts.get_fact(self.conn, fid)["last_mentioned_at"], "2026-11-09T00:00:00Z")

    def test_current_follows_replacement_chain(self):
        a = self.add("Цена 3000", "2026-10-01T00:00:00Z")
        b = self.add("Цена 5000", "2026-11-01T00:00:00Z")
        c = self.add("Цена 7000", "2026-11-20T00:00:00Z")
        facts.change_status(self.conn, a, "replaced", replaced_by=b)
        facts.change_status(self.conn, b, "replaced", replaced_by=c)
        self.assertEqual(facts.current(self.conn, a)["id"], c)
        self.assertIsNone(facts.current(self.conn, 999))

    def test_conflict_note(self):
        fid = self.add("Цена 7000", "2026-11-20T00:00:00Z")
        facts.set_conflict(self.conn, fid, "возможно, устарело")
        self.assertEqual(facts.get_fact(self.conn, fid)["conflict_note"], "возможно, устарело")

    def test_merge_moves_facts_and_keeps_old_name_as_alias(self):
        dup = facts.get_or_create_topic(self.conn, "Незаменимые", "project")
        fid = facts.add_fact(self.conn, dup["id"], "decision", "Уходим в автоматизацию", "2026-11-01T00:00:00Z", "model")
        msg = facts.merge_topics(self.conn, "Незаменимые", "Клуб")
        self.assertIn("фактов перенесено 1", msg)
        self.assertEqual(facts.get_fact(self.conn, fid)["topic_id"], self.topic["id"])
        self.assertEqual(facts.find_topic(self.conn, "незаменимые")["id"], self.topic["id"])
        self.assertEqual(self.conn.execute("SELECT topic FROM facts_fts WHERE rowid = ?", (fid,)).fetchone()[0], "Клуб")
        with self.assertRaises(ValueError):
            facts.merge_topics(self.conn, "нет такой", "Клуб")
        with self.assertRaises(ValueError):
            facts.merge_topics(self.conn, "Клуб", "незаменимые")


def card(items) -> str:
    return json.dumps({"title": "Карточка", "summary": "Кратко", "questions": [], "keywords": [],
                       "atoms": [], "facts": items}, ensure_ascii=False)


class ExtractionTests(unittest.TestCase):
    def setUp(self):
        self.cfg, self.conn = fresh_db()

    def summarize_with(self, *answers):
        with mock.patch.object(summarize, "chat", side_effect=list(answers)) as chat:
            summarize.summarize_pending(self.conn, self.cfg, log=lambda *_: None)
        return chat

    def test_clean_candidates(self):
        raw = [
            {"text": " Цена клуба  7000 ", "type": "state", "topic": "Клуб", "topic_kind": "project",
             "said_by": "me", "due": ""},
            {"text": "Подрядчик решил делать на Tilda", "type": "decision", "topic": "Сайт", "said_by": "other"},
            {"text": "Без типа", "type": "мысль", "topic": "Клуб"},
            {"text": "", "type": "idea", "topic": "Клуб"},
            {"text": "Сдать сценарий", "type": "task", "topic": "Видео", "topic_kind": "странный", "due": "2026-12-01"},
            "строка вместо объекта",
        ]
        out = facts.clean_candidates(raw)
        self.assertEqual([c["text"] for c in out], ["Цена клуба 7000", "Подрядчик решил делать на Tilda", "Сдать сценарий"])
        self.assertEqual(out[1]["type"], "state")  # чужое решение — не моё решение
        self.assertEqual((out[2]["topic_kind"], out[2]["due"]), ("area", "2026-12-01"))
        self.assertIsNone(out[0]["due"])
        self.assertEqual(facts.clean_candidates("не список"), [])

    def test_fresh_record_queues_candidates_with_its_date(self):
        from brain.timeutil import now_iso
        updated = now_iso()
        rid = record(self.conn, "r1", updated)
        facts.get_or_create_topic(self.conn, "Клуб", "project")
        self.conn.commit()
        chat = self.summarize_with(card([{"text": "Цена клуба 7000", "type": "state", "topic": "Клуб",
                                          "topic_kind": "project"}]))
        system, user = chat.call_args[0][1], chat.call_args[0][2]
        self.assertIn('"facts"', system)
        self.assertIn("Известные темы:\n- Клуб", user)
        row = self.conn.execute("SELECT * FROM fact_candidates").fetchone()
        self.assertEqual((row["record_id"], row["valid_from"], row["status"], row["text"]),
                         (rid, updated, "pending", "Цена клуба 7000"))

    def test_disabled_knowledge_keeps_old_prompt_and_queue(self):
        from brain.timeutil import now_iso
        self.cfg["knowledge"]["enabled"] = False
        record(self.conn, "r1", now_iso())
        chat = self.summarize_with(card([{"text": "Цена 100", "type": "state", "topic": "Клуб"}]))
        self.assertNotIn('"facts"', chat.call_args[0][1])
        self.assertNotIn("Известн", chat.call_args[0][2])
        self.assertEqual(self.conn.execute("SELECT COUNT(*) FROM fact_candidates").fetchone()[0], 0)

    def test_old_record_gives_no_candidates(self):
        record(self.conn, "old", "2020-01-01T00:00:00Z")
        self.summarize_with(card([{"text": "Цена 100", "type": "state", "topic": "Клуб"}]))
        self.assertEqual(self.conn.execute("SELECT COUNT(*) FROM fact_candidates").fetchone()[0], 0)

    def test_resummarized_record_replaces_pending_candidates(self):
        from brain.timeutil import now_iso
        rid = record(self.conn, "r1", now_iso())
        facts.queue_candidates(self.conn, rid, now_iso(), [dict(text="старое", type="idea", topic="Клуб",
                                                                topic_kind="project", said_by="me", due=None)])
        self.conn.commit()
        self.summarize_with(card([{"text": "новое", "type": "idea", "topic": "Клуб"}]))
        self.assertEqual([r[0] for r in self.conn.execute("SELECT text FROM fact_candidates")], ["новое"])

    def test_backfill_marks_summarized_records(self):
        from brain.timeutil import now_iso
        rid = record(self.conn, "r1", now_iso())
        record(self.conn, "old", "2020-01-01T00:00:00Z")
        self.summarize_with(card([]), card([]))
        self.assertEqual(summarize.pending_count(self.conn), 0)
        self.assertEqual(facts.mark_for_extraction(self.conn, days=14), 1)
        self.assertEqual(summarize.pending_count(self.conn), 1)
        self.assertEqual(facts.mark_for_extraction(self.conn, ids=[rid]), 1)


if __name__ == "__main__":
    unittest.main()
