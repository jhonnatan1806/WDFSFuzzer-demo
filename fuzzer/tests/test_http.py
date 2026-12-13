"""Prueba del transporte contra un servidor HTTP local de la biblioteca estándar."""

import json
import threading
from http.server import BaseHTTPRequestHandler, HTTPServer

import pytest

from wdfs.http import Request, UrllibTransport


class Handler(BaseHTTPRequestHandler):
    def _reply(self, status, payload):
        data = json.dumps(payload).encode()
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def do_GET(self):
        if self.path.startswith("/boom"):
            self._reply(500, {"error": "boom"})
        else:
            self._reply(200, {"path": self.path})

    def do_POST(self):
        n = int(self.headers.get("Content-Length", 0))
        body = json.loads(self.rfile.read(n))
        self._reply(201, {"id": 1, "echo": body, "ctype": self.headers.get("Content-Type")})

    def log_message(self, *args):
        pass


@pytest.fixture(scope="module")
def base_url():
    srv = HTTPServer(("127.0.0.1", 0), Handler)
    th = threading.Thread(target=srv.serve_forever, daemon=True)
    th.start()
    yield f"http://127.0.0.1:{srv.server_address[1]}"
    srv.shutdown()


def test_get_con_parametros(base_url):
    t = UrllibTransport(base_url)
    r = t(Request("GET /c/{id}", "GET", "/c/{id}", path_params={"id": "a b"}, query={"p": 2}))
    assert r.status == 200 and r.body == {"path": "/c/a%20b?p=2"}


def test_post_json(base_url):
    t = UrllibTransport(base_url)
    r = t(Request("POST /c", "POST", "/c", body={"x": None}, has_body=True))
    assert r.ok and r.body["echo"] == {"x": None} and r.body["ctype"] == "application/json"


def test_500(base_url):
    r = UrllibTransport(base_url)(Request("GET /boom", "GET", "/boom"))
    assert r.status == 500 and r.body == {"error": "boom"}


def test_error_de_transporte():
    r = UrllibTransport("http://127.0.0.1:1", timeout=1)(Request("GET /", "GET", "/"))
    assert r.status == 0 and not r.ok
