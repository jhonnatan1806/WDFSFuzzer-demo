"""Campañas definitivas y análisis de sensibilidad (PI4) en las APIs de evaluación.

Uso, desde la raíz del repositorio:

    .venv/Scripts/python scripts/campanias.py principal
    .venv/Scripts/python scripts/campanias.py sensibilidad

Protocolo (2026-11-18):

* principal: W-DFS, DFS no ponderada y aleatorio en features-service y
  user-management, B = 2000, L_max = 5, K_mut = 5, coeficientes base
  (0.4, 0.3, 0.2, 0.1) y semillas 1 a M = 30. Para cada semilla se ejecutan
  las tres estrategias seguidas, de modo que una deriva del equipo durante la
  campaña afecte a las tres por igual.
* sensibilidad: W-DFS con pesos iguales y con la ablación de un término a la
  vez (los otros tres de la base reescalados a suma 1), mismas APIs, B y L_max,
  semillas 1 a 10. La configuración base se toma de las campañas principales.

Antes de cada campaña se reinicia el contenedor de la API (y el de MySQL en
user-management) y se espera a que esté sano. Solo se levanta la API que se
evalúa. Una campaña ya completa (con campania.json) no se repite. La traza se
guarda comprimida (traza.jsonl.gz) para que los resultados crudos se puedan
versionar.
"""

from __future__ import annotations

import argparse
import gzip
import json
import os
import shutil
import subprocess
import sys
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent.parent  # raíz del repositorio
OUT = HERE / "resultados" / "crudos"
APIS = {"features-service": "features-service", "user-management": "user-management"}
STRATEGIES = ("wdfs", "dfs", "random")
M = 30
M_SENS = 10

BASE = {"alpha": 0.4, "beta": 0.3, "gamma": 0.2, "delta": 0.1}


def ablation(term: str) -> dict[str, float]:
    rest = {k: v for k, v in BASE.items() if k != term}
    total = sum(rest.values())
    coef = {k: v / total for k, v in rest.items()}
    coef[term] = 0.0
    return coef


SENS_CONFIGS = {
    "iguales": {"alpha": 0.25, "beta": 0.25, "gamma": 0.25, "delta": 0.25},
    "sin_H": ablation("alpha"),
    "sin_F": ablation("beta"),
    "sin_N": ablation("gamma"),
    "sin_R": ablation("delta"),
}


def compose(api: str, *args: str) -> None:
    subprocess.run(["docker", "compose", *args], cwd=HERE / "apis" / api, check=True,
                   stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)


def wait_healthy(container: str, timeout: float = 300.0) -> None:
    t0 = time.time()
    while time.time() - t0 < timeout:
        r = subprocess.run(["docker", "inspect", container, "--format", "{{.State.Health.Status}}"],
                           capture_output=True, text=True)
        if r.stdout.strip() == "healthy":
            return
        time.sleep(1)
    raise RuntimeError(f"{container} no quedó sano tras el reinicio")


def only_up(api: str) -> None:
    for other in ("petstore", *APIS):
        if other != api:
            compose(other, "stop")
    compose(api, "up", "-d", "--wait")


def restart_api(api: str) -> None:
    if api == "user-management":
        # MySQL guarda sus datos en tmpfs: al reiniciarlo la base queda vacía y
        # la API vuelve a crear el esquema y los datos iniciales al arrancar.
        compose(api, "restart", "db")
        wait_healthy("user-management-db")
        compose(api, "restart", "user-management")
    else:
        compose(api, "restart")
    wait_healthy(APIS[api])


def campaign(api: str, out: Path, seed: int, **overrides) -> None:
    if (out / "campania.json").exists():
        return
    restart_api(api)
    if out.exists():
        shutil.rmtree(out)  # restos de una campaña interrumpida
    cmd = [sys.executable, "-m", "wdfs.run", "--config", str(HERE / "configs" / f"{api}.json"),
           "--seed", str(seed), "--out", str(out)]
    for k, v in overrides.items():
        cmd += [f"--{k.replace('_', '-')}" if k in ("L_max", "K_mut") else f"--{k}", str(v)]
    t0 = time.time()
    env = {**os.environ, "PYTHONIOENCODING": "utf-8"}
    r = subprocess.run(cmd, cwd=HERE / "fuzzer", capture_output=True, text=True, encoding="utf-8",
                       env=env)
    if r.returncode != 0:
        raise RuntimeError(r.stderr)
    trace = out / "traza.jsonl"
    with open(trace, "rb") as src, gzip.open(out / "traza.jsonl.gz", "wb", compresslevel=9) as dst:
        shutil.copyfileobj(src, dst)
    trace.unlink()
    print(f"{out.relative_to(HERE)}  ({time.time() - t0:.0f} s)  {r.stdout.strip()}", flush=True)


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("etapa", choices=["principal", "sensibilidad"])
    ap.add_argument("--api", choices=sorted(APIS))
    a = ap.parse_args()
    apis = [a.api] if a.api else list(APIS)
    common = {"B": 2000, "L_max": 5, "K_mut": 5}

    for api in apis:
        only_up(api)
        if a.etapa == "principal":
            for s in range(1, M + 1):
                for st in STRATEGIES:
                    campaign(api, OUT / "principal" / api / st / f"s{s:02d}", s,
                             strategy=st, **common, **BASE)
        else:
            for s in range(1, M_SENS + 1):
                for name, coef in SENS_CONFIGS.items():
                    campaign(api, OUT / "sensibilidad" / api / name / f"s{s:02d}", s,
                             strategy="wdfs", **common, **coef)
        compose(api, "stop")

    proto = OUT / a.etapa / "protocolo.json"
    proto.parent.mkdir(parents=True, exist_ok=True)
    proto.write_text(json.dumps({
        "comun": common, "base": BASE, "M": M if a.etapa == "principal" else M_SENS,
        "estrategias": list(STRATEGIES) if a.etapa == "principal" else ["wdfs"],
        "coeficientes": {"base": BASE} if a.etapa == "principal" else SENS_CONFIGS,
    }, indent=2), encoding="utf-8")
    return 0


if __name__ == "__main__":
    sys.exit(main())
