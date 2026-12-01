"""Тесты сервера панели: /usr/bin/python3 -m unittest tests.test_server (из корня проекта)."""
from __future__ import annotations

import http.client
import json
import sys
import tempfile
import threading
import unittest
import urllib.error
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(Path(__file__).resolve().parent))

from test_views import make_cfg, seed  # noqa: E402
from brain import db, facts, projects, server  # noqa: E402


class ServerCase(unittest.TestCase):
    dev = False

    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        self.cfg = make_cfg(self.tmp)
        projects.configure(self.cfg)
        conn = db.connect(self.cfg["db_path"])
        self.ids, self.a, self.b = seed(conn)
        conn.close()
        self.dist = self.tmp / "dist"
        self.dist.mkdir()
        (self.dist / "index.html").write_text("<!doctype html><title>приложение</title>", encoding="utf-8")
        (self.dist / "app.js").write_text("console.log(1)", encoding="utf-8")
        self.httpd, self.app = server.make_server(self.cfg, port=0, token="secret", dist=self.dist, dev=self.dev)
        threading.Thread(target=self.httpd.serve_forever, daemon=True).start()
        self.addCleanup(self.httpd.server_close)
        self.addCleanup(self.httpd.shutdown)
        self.base = f"http://127.0.0.1:{self.app.port}"

    def call(self, path, method="GET", body=None, cookie=True, headers=None):
        """(код, тело как JSON или текст, заголовки)."""
        h = {"Cookie": "brain_token=secret"} if cookie else {}
        data = None
        if body is not None:
            data = json.dumps(body).encode("utf-8")
            h.update({"Content-Type": "application/json", "Origin": self.base})
        h.update(headers or {})
        req = urllib.request.Request(self.base + path, data=data, method=method, headers=h)
        try:
            with urllib.request.urlopen(req, timeout=5) as r:
                status, raw, got = r.status, r.read(), r.headers
        except urllib.error.HTTPError as e:
            status, raw, got = e.code, e.read(), e.headers
        text = raw.decode("utf-8")
        try:
            return status, json.loads(text), got
        except ValueError:
            return status, text, got


class AccessTests(ServerCase):
    def test_api_without_cookie_is_401_and_ping_is_open(self):
        status, body, _ = self.call("/api/home", cookie=False)
        self.assertEqual(status, 401)
        self.assertIn("error", body)
        self.assertEqual(self.call("/api/home", headers={"Cookie": "brain_token=wrong"})[0], 401)
        self.assertEqual(self.call("/api/ping", cookie=False)[:2], (200, {"ok": True, "app": "brain"}))

    def test_foreign_host_is_403(self):
        conn = http.client.HTTPConnection("127.0.0.1", self.app.port, timeout=5)
        conn.request("GET", "/api/ping", headers={"Host": "evil.example"})
        self.assertEqual(conn.getresponse().status, 403)
        conn.close()

    def test_login_sets_cookie_and_redirects(self):
        conn = http.client.HTTPConnection("127.0.0.1", self.app.port, timeout=5)
        conn.request("GET", "/?t=secret")
        r = conn.getresponse()
        cookie = r.getheader("Set-Cookie")
        self.assertEqual((r.status, r.getheader("Location")), (303, "/"))
        self.assertIn("brain_token=secret", cookie)
        self.assertIn("HttpOnly", cookie)
        self.assertIn("SameSite=Strict", cookie)
        conn.close()
        self.assertEqual(self.call("/?t=wrong", cookie=False)[0], 401)

    def test_write_needs_own_origin_and_json(self):
        path = f"/api/facts/{self.ids['open']}/status"
        self.assertEqual(self.call(path, "POST", {"status": "done"}, headers={"Origin": "http://evil.example"})[0], 403)
        self.assertEqual(self.call(path, "POST", {"status": "done"}, headers={"Content-Type": "text/plain"})[0], 415)
        self.assertEqual(self.call(path, "POST", {"status": "done"}, cookie=False)[0], 401)
        conn = db.connect(self.cfg["db_path"])
        self.assertEqual(facts.get_fact(conn, self.ids["open"])["status"], "active")
        conn.close()

    def test_no_cors_headers(self):
        _, _, headers = self.call("/api/home")
        self.assertIsNone(headers.get("Access-Control-Allow-Origin"))


class ApiTests(ServerCase):
    def test_home_shape(self):
        status, body, headers = self.call("/api/home")
        self.assertEqual(status, 200)
        self.assertEqual(headers.get("Content-Type"), "application/json; charset=utf-8")
        self.assertEqual(set(body), {"generated_at", "counts", "attention", "changes", "work", "weekly", "sources",
                                     "week_topics", "fact_types", "topics", "sync"})
        self.assertEqual([f["text"] for f in body["attention"]["overdue"]], ["Выложить пост"])

    def test_status_and_search(self):
        self.assertEqual(self.call("/api/status")[1]["state"], "none")
        status, body, _ = self.call("/api/search?q=%D1%81%D1%83%D0%B1%D1%82%D0%B8%D1%82%D1%80%D1%8B&type=todo")
        self.assertEqual((status, body["total"], body["items"][0]["atom"]["type"]), (200, 1, "todo"))
        self.assertEqual(self.call("/api/search?q=x&type=nonsense")[0], 400)
        self.assertEqual(self.call("/api/search?q=x&days=abc")[0], 400)

    def test_record_and_missing(self):
        status, body, _ = self.call(f"/api/records/{self.a}")
        self.assertEqual((status, body["title"]), (200, "Субтитры для рилса"))
        self.assertEqual(self.call("/api/records/999")[0], 404)
        self.assertEqual(self.call("/api/nothing")[0], 404)

    def test_done_and_back(self):
        path = f"/api/facts/{self.ids['open']}/status"
        status, body, _ = self.call(path, "POST", {"status": "done"})
        self.assertEqual((status, body["ok"]), (200, True))
        self.assertEqual([f["id"] for f in self.call("/api/home")[1]["attention"]["open"]], [])
        self.assertEqual(self.call(path, "POST", {"status": "active"})[0], 200)
        conn = db.connect(self.cfg["db_path"])
        self.assertEqual(facts.get_fact(conn, self.ids["open"])["status"], "active")
        conn.close()
        self.assertEqual(self.call(path, "POST", {"status": "nope"})[0], 400)
        self.assertEqual(self.call("/api/facts/999/status", "POST", {"status": "done"})[0], 400)


class StaticTests(ServerCase):
    def test_static_files_and_app_fallback(self):
        status, body, headers = self.call("/", cookie=False)
        self.assertEqual(status, 200)
        self.assertIn("приложение", body)
        self.assertEqual(headers.get("Content-Type"), "text/html; charset=utf-8")
        self.assertEqual(self.call("/app.js", cookie=False)[1], "console.log(1)")
        self.assertIn("приложение", self.call("/some/page", cookie=False)[1])
        self.assertIn("приложение", self.call("/../../etc/passwd", cookie=False)[1])

    def test_legacy_panel_needs_login_and_is_built(self):
        self.assertEqual(self.call("/legacy/", cookie=False)[0], 401)
        status, body, _ = self.call("/legacy/")
        self.assertEqual(status, 200)
        self.assertIn("<title>Второй мозг</title>", body)


class DevTests(ServerCase):
    dev = True

    def test_dev_lets_vite_in_without_cookie(self):
        self.assertEqual(self.call("/api/home", cookie=False)[0], 200)
        conn = http.client.HTTPConnection("127.0.0.1", self.app.port, timeout=5)
        conn.request("GET", "/api/home", headers={"Host": "localhost:5173"})
        self.assertEqual(conn.getresponse().status, 200)
        conn.close()
        path = f"/api/facts/{self.ids['open']}/status"
        self.assertEqual(self.call(path, "POST", {"status": "done"}, headers={"Origin": "http://localhost:5173"})[0], 200)


if __name__ == "__main__":
    unittest.main()
