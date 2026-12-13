"""Servidor simulado en memoria para probar M3 y M6 sin red."""

from __future__ import annotations

from itertools import count

from wdfs.http import Request, Response
from wdfs.oas_parser import Operation
from wdfs.state import Registry


class FakeBank:
    """Simula banco_mini.yaml: crea recursos, responde 404 si no existen y
    500 en las operaciones listadas en ``crash``."""

    def __init__(self, crash: set[str] | None = None, reject: set[str] | None = None):
        self.crash = crash or set()
        self.reject = reject or set()
        self.next_id = count(1)
        self.clientes: set[int] = set()
        self.cuentas: set[int] = set()
        self.received: list[Request] = []

    def __call__(self, req: Request) -> Response:
        self.received.append(req)
        k = req.op_key
        if k in self.crash:
            return Response(500, None, "NullPointerException")
        if k in self.reject:
            return Response(409, {"error": "duplicado"})
        if k == "POST /clientes":
            i = next(self.next_id)
            self.clientes.add(i)
            return Response(201, {"id": i, "nombre": "x"})
        if k == "GET /clientes/{clienteId}":
            ok = req.path_params["clienteId"] in self.clientes
            return Response(200, {"id": req.path_params["clienteId"]}) if ok else Response(404)
        if k == "DELETE /clientes/{clienteId}":
            cid = req.path_params["clienteId"]
            if cid not in self.clientes:
                return Response(404)
            self.clientes.remove(cid)
            return Response(204)
        if k == "POST /clientes/{clienteId}/cuentas":
            if req.path_params["clienteId"] not in self.clientes:
                return Response(404)
            i = next(self.next_id)
            self.cuentas.add(i)
            return Response(201, {"cuentaId": i, "saldo": 0})
        if k == "POST /transacciones":
            if req.body.get("cuenta_id") not in self.cuentas:
                return Response(422)
            return Response(201, {"transaccionId": next(self.next_id)})
        return Response(200, {})


def nominal_request(op: Operation, reg: Registry) -> Request:
    """Solicitud nominal mínima (sustituto de M5 para las pruebas)."""
    req = Request(op.key, op.method, op.path)
    body = {}
    for tau, bindings in op.consumes.items():
        value = reg.latest(tau)
        req.refs[tau] = value
        for b in bindings:
            if b.location == "path":
                req.path_params[b.name] = value
            else:
                body[b.name] = value
    if op.request_schema is not None:
        req.has_body = True
        req.body = body
    return req
