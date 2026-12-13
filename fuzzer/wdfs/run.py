"""Lanza una campaña de W-DFS, de DFS no ponderada o del fuzzer aleatorio.

Uso::

    python -m wdfs.run --config ../configs/ejemplo.json --seed 1 --out ../resultados/crudos/x

La configuración es un JSON con las claves ``spec``, ``base_url``,
``strategy`` (``wdfs``, ``dfs`` o ``random``), ``B``, ``L_max``, ``K_mut`` y, para W-DFS,
``alpha``, ``beta``, ``gamma`` y ``delta``. Las rutas relativas de ``spec`` se
resuelven desde la carpeta del archivo de configuración. Cualquier clave se
puede sobrescribir por línea de comandos.
"""

from __future__ import annotations

import argparse
import json
import platform
import random
import sys
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from . import __version__
from .explorer import FIXED, WEIGHTED, Coefficients, WeightedDFSExplorer
from .graph import build
from .http import TransportFn, UrllibTransport
from .mutator import BoundedStateMutator
from .oas_parser import parse
from .oracle import FaultOracleLogger

STRATEGIES = {"wdfs": WEIGHTED, "dfs": FIXED, "random": None}


def run_campaign(cfg: dict[str, Any], seed: int, transport: TransportFn | None = None,
                 out: str | Path | None = None) -> FaultOracleLogger:
    strategy = cfg["strategy"]
    if strategy not in STRATEGIES:
        raise ValueError(f"Estrategia desconocida: {strategy}")
    model = parse(cfg["spec"])
    graph = build(model)
    if transport is None:
        transport = UrllibTransport(cfg["base_url"], timeout=float(cfg.get("timeout", 10)))
    oracle = FaultOracleLogger(transport, int(cfg["B"]))
    mutator = BoundedStateMutator(model.resolver, random.Random(seed), int(cfg.get("K_mut", 5)))
    coef = None
    if strategy == "wdfs":
        coef = Coefficients(cfg["alpha"], cfg["beta"], cfg["gamma"], cfg["delta"])
    if strategy == "random":
        from baselines.random_fuzzer import RandomFuzzer

        # Generador propio para la selección, derivado de la semilla, para que
        # los valores generados no dependan del número de selecciones.
        explorer: Any = RandomFuzzer(model, mutator, oracle, int(cfg["L_max"]),
                                     random.Random(f"seleccion-{seed}"))
    else:
        # Orden de desempate ≺_s: permutación de V derivada de la semilla, con un
        # generador propio para que no dependa de los valores generados.
        explorer = WeightedDFSExplorer(graph, mutator, oracle, int(cfg["L_max"]), coef,
                                       STRATEGIES[strategy], random.Random(f"orden-{seed}"))
    started = datetime.now(timezone.utc).isoformat(timespec="seconds")
    explorer.run()
    if out is not None:
        meta = {k: v for k, v in cfg.items() if k != "spec"}
        meta.update({
            "spec": str(cfg["spec"]),
            "semilla": seed,
            "inicio_utc": started,
            "iteraciones": getattr(explorer, "iterations", None),
            "secuencias_aleatorias": getattr(explorer, "sequences", None),
            "V": len(graph.nodes),
            "E": len(graph.edges),
            "delta_max": graph.delta_max,
            "wdfs_version": __version__,
            "python": platform.python_version(),
        })
        oracle.write(out, meta)
    return oracle


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--config", required=True)
    ap.add_argument("--seed", type=int, required=True)
    ap.add_argument("--out", required=True)
    ap.add_argument("--strategy", choices=sorted(STRATEGIES))
    ap.add_argument("--base-url")
    ap.add_argument("--B", type=int)
    ap.add_argument("--L-max", dest="L_max", type=int)
    ap.add_argument("--K-mut", dest="K_mut", type=int)
    for c in ("alpha", "beta", "gamma", "delta"):
        ap.add_argument(f"--{c}", type=float)
    args = ap.parse_args(argv)

    cfg_path = Path(args.config)
    cfg = json.loads(cfg_path.read_text(encoding="utf-8"))
    for k in ("strategy", "B", "L_max", "K_mut", "alpha", "beta", "gamma", "delta"):
        if getattr(args, k) is not None:
            cfg[k] = getattr(args, k)
    if args.base_url:
        cfg["base_url"] = args.base_url
    spec = Path(cfg["spec"])
    cfg["spec"] = spec if spec.is_absolute() else (cfg_path.parent / spec).resolve()

    oracle = run_campaign(cfg, args.seed, out=args.out)
    print(f"n = {oracle.n} de B = {oracle.B}; fallos únicos = {len(oracle.faults)}; salida en {args.out}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
