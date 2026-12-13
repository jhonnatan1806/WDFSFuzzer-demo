"""M2 ``DependencyGraphBuilder``: grafo de dependencias G = (V, E).

Implementa la Definición del grafo de dependencias (Ecuación de aristas):
E = {(u, v) en V x V : P(u) ∩ C(v) ≠ ∅}, con D(u, v) = P(u) ∩ C(v).
El grafo no lleva pesos; la ponderación es la función W(r, S) de M4.

Costo de construcción: se indexan los consumidores por tipo y, para cada u y
cada tipo de P(u), se recorren sus consumidores. Con |T| acotado, el tiempo es
O(|V| + |E| · |T|) y la memoria O(|V| + |E| · |T|) por los conjuntos D(u, v).
"""

from __future__ import annotations

import sys
from dataclasses import dataclass

from .oas_parser import ApiModel, Operation, parse


@dataclass
class DependencyGraph:
    nodes: list[Operation]
    edges: dict[tuple[str, str], frozenset[str]]  # (u.key, v.key) -> D(u, v)
    successors: dict[str, list[str]]  # u.key -> claves de v con (u, v) en E, en orden de V

    def D(self, u: Operation | str, v: Operation | str) -> frozenset[str]:
        uk = u if isinstance(u, str) else u.key
        vk = v if isinstance(v, str) else v.key
        return self.edges.get((uk, vk), frozenset())

    def out_degree(self, r: Operation | str) -> int:
        return len(self.successors[r if isinstance(r, str) else r.key])

    @property
    def delta_max(self) -> int:
        return max((len(s) for s in self.successors.values()), default=0)

    def entry_points(self) -> list[Operation]:
        """Operaciones con C(r) = ∅, es decir, C_adm(ε)."""
        return [op for op in self.nodes if not op.C]


def build(model: ApiModel) -> DependencyGraph:
    consumers: dict[str, list[Operation]] = {}
    for v in model.operations:
        for tau in v.C:
            consumers.setdefault(tau, []).append(v)

    order = {op.key: i for i, op in enumerate(model.operations)}
    edges: dict[tuple[str, str], set[str]] = {}
    for u in model.operations:
        for tau in u.P:
            for v in consumers.get(tau, []):
                edges.setdefault((u.key, v.key), set()).add(tau)

    successors: dict[str, list[str]] = {op.key: [] for op in model.operations}
    for (uk, vk) in edges:
        successors[uk].append(vk)
    for uk in successors:
        successors[uk].sort(key=order.__getitem__)

    return DependencyGraph(
        nodes=list(model.operations),
        edges={k: frozenset(v) for k, v in edges.items()},
        successors=successors,
    )


def describe(graph: DependencyGraph) -> str:
    lines = [f"|V| = {len(graph.nodes)}, |E| = {len(graph.edges)}, Delta_max = {graph.delta_max}",
             "Puntos de entrada (C vacio): " + ", ".join(op.key for op in graph.entry_points()), ""]
    for op in graph.nodes:
        lines.append(f"{op.key:45s} C={sorted(op.C)} P={sorted(op.P)} X={sorted(op.X)}")
    lines.append("")
    for (uk, vk), d in graph.edges.items():
        lines.append(f"{uk}  ->  {vk}   D={sorted(d)}")
    return "\n".join(lines)


if __name__ == "__main__":
    if len(sys.argv) != 2:
        print("Uso: python -m wdfs.graph <openapi.yaml|json>")
        sys.exit(2)
    print(describe(build(parse(sys.argv[1]))))
