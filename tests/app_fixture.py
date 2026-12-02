"""Тестовая база без личных данных и сервер панели для сквозной проверки в браузере.

Запуск: app_fixture.py <папка>. Первой строкой печатает JSON с адресом входа и работает, пока не остановят.
"""
import json
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from test_views import card, make_cfg, record
from brain import db, facts, projects, server
from brain.connectors.base import Record

out = Path(sys.argv[1])
out.mkdir(parents=True, exist_ok=True)
cfg = make_cfg(out)
projects.configure(cfg)
conn = db.connect(cfg["db_path"])
now = datetime.now(timezone.utc).replace(microsecond=0)


def iso(delta_days: int) -> str:
    return (now - timedelta(days=delta_days)).strftime("%Y-%m-%dT%H:%M:%SZ")


a = record(conn, "a", iso(1), title="Субтитры для рилса", project="~/dev/club-landing")
card(conn, a, "[decision] Субтитры вшиваем через ffmpeg\n[todo] Проверить шрифт на телефоне",
     "Собрали рилс с субтитрами", "рилс, субтитры")
b = record(conn, "b", iso(2), title="Шрифты лендинга", project="~/dev/club-landing")
card(conn, b, "[fact] Шрифт Golos", "Выбрали шрифт", "шрифт, рилс")
db.upsert(conn, Record("gmail", "c", "Письмо про аренду", "текст письма", iso(3)))   # запись без темы — серый центр графа
club = facts.get_or_create_topic(conn, "Клуб", "project")
facts.add_alias(conn, club["id"], "club-landing")  # папка привязывается к теме по имени
facts.add_fact(conn, club["id"], "task", "Выложить пост", iso(8), "model",
               due=(now - timedelta(days=3)).date().isoformat(), record_id=a)
facts.add_fact(conn, club["id"], "task", "Проверить шрифт", iso(2), "model")
facts.add_fact(conn, club["id"], "priority", "Запуск модуля", iso(1), "model")
facts.add_fact(conn, club["id"], "decision", "Пишем без ё", iso(1), "model")
conn.commit()
conn.close()

httpd, app = server.make_server(cfg, port=0)
print(json.dumps({"url": server.open_url(app.port, app.token)}), flush=True)
httpd.serve_forever()
