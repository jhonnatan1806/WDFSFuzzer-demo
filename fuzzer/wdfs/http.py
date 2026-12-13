"""Solicitudes, respuestas y transporte HTTP compartidos por M3 a M6.

El transporte usa solo la biblioteca estándar (``urllib``) para no añadir
dependencias. Un error de red o de tiempo de espera se representa con
``status = 0``: la solicitud se envió y cuenta en el presupuesto, pero no hubo
respuesta HTTP.
"""

from __future__ import annotations

import json
import urllib.error
import urllib.parse
import urllib.request
from dataclasses import dataclass, field
from typing import Any, Callable, Protocol


@dataclass
class Request:
    """Una solicitud concreta de la operación ``op_key``.

    ``refs`` guarda, por tipo de C(r), el identificador del registro que se usó.
    M3 lo necesita para quitar de Σ el identificador eliminado por un DELETE, y
    M5 para conservar las referencias en las variantes mutadas.
    """

    op_key: str
    method: str
    path_template: str
    path_params: dict[str, Any] = field(default_factory=dict)
    query: dict[str, Any] = field(default_factory=dict)
    headers: dict[str, str] = field(default_factory=dict)
    body: Any = None
    has_body: bool = False
    refs: dict[str, Any] = field(default_factory=dict)
    media: str = "application/json"  # o "application/x-www-form-urlencoded"

    def path(self) -> str:
        p = self.path_template
        for name, value in self.path_params.items():
            p = p.replace("{" + name + "}", urllib.parse.quote(str(value), safe=""))
        return p

    def to_dict(self) -> dict[str, Any]:
        d = {
            "op": self.op_key,
            "method": self.method,
            "path": self.path(),
            "query": self.query,
            "refs": self.refs,
        }
        if self.headers:
            d["headers"] = self.headers
        if self.has_body:
            d["body"] = self.body
            if self.media != "application/json":
                d["media"] = self.media
        return d


@dataclass
class Response:
    status: int
    body: Any = None  # JSON decodificado o None
    text: str = ""

    @property
    def ok(self) -> bool:
        return 200 <= self.status < 300


class Transport(Protocol):
    def __call__(self, req: Request) -> Response: ...


def _form_value(v: Any) -> str:
    if v is None:
        return ""
    if isinstance(v, bool):
        return "true" if v else "false"
    if isinstance(v, (dict, list)):
        return json.dumps(v)
    return str(v)


def encode_body(req: Request) -> tuple[bytes, str]:
    """Cuerpo codificado y su Content-Type. Un formulario se codifica como pares
    clave-valor; si el cuerpo no es un objeto (p. ej. una variante mutada que
    lo reemplazó por un escalar), se envía tal cual como texto."""
    if req.media == "application/x-www-form-urlencoded":
        if isinstance(req.body, dict):
            data = urllib.parse.urlencode({k: _form_value(v) for k, v in req.body.items()})
        else:
            data = _form_value(req.body)
        return data.encode("utf-8"), req.media
    return json.dumps(req.body).encode("utf-8"), "application/json"


def _decode(raw: bytes) -> tuple[Any, str]:
    text = raw.decode("utf-8", errors="replace")
    try:
        return json.loads(text), text
    except ValueError:
        return None, text


class UrllibTransport:
    """Envía solicitudes reales a ``base_url``."""

    def __init__(self, base_url: str, timeout: float = 10.0, max_text: int = 2000):
        self.base_url = base_url.rstrip("/")
        self.timeout = timeout
        self.max_text = max_text

    def __call__(self, req: Request) -> Response:
        url = self.base_url + req.path()
        if req.query:
            url += "?" + urllib.parse.urlencode(req.query, doseq=True)
        headers = {"Accept": "application/json", **req.headers}
        data = None
        if req.has_body:
            data, ctype = encode_body(req)
            headers.setdefault("Content-Type", ctype)
        r = urllib.request.Request(url, data=data, headers=headers, method=req.method)
        try:
            with urllib.request.urlopen(r, timeout=self.timeout) as resp:
                body, text = _decode(resp.read())
                return Response(resp.status, body, text[: self.max_text])
        except urllib.error.HTTPError as e:
            body, text = _decode(e.read())
            return Response(e.code, body, text[: self.max_text])
        except (urllib.error.URLError, TimeoutError, ConnectionError, OSError) as e:
            return Response(0, None, f"error de transporte: {e}")


TransportFn = Callable[[Request], Response]
