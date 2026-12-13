"""Campaña piloto en Swagger Petstore (calibración de B, L_max y coeficientes).

Uso, desde la raíz del repositorio y con la API levantada (apis/petstore):

    .venv/Scripts/python scripts/piloto.py etapa1
    .venv/Scripts/python scripts/piloto.py etapa2 --B 5000
    .venv/Scripts/python scripts/piloto.py etapa3 --B 5000 --L-max 5

Antes de cada campaña reinicia el contenedor (``docker compose restart``) y
espera a que esté sano, para que todas partan del mismo estado inicial. Cada
campaña escribe en resultados/crudos/piloto/<etapa>/<config>/s<semilla>/.
Una campaña ya completa (con campania.json) no se repite.

Protocolo (2026-11-14):

* Etapa 1: las tres estrategias, B = 20000, L_max = 5, semillas 1 a 3.
* Etapa 2: W-DFS con el B elegido, L_max en {3, 5, 7}, semillas 1 a 3.
* Etapa 3: W-DFS con B y L_max elegidos; configuración base, pesos iguales y
  ablación de un término a la vez (el resto reescalado a suma 1), semillas 1 a 5.
"""

from __future__ import annotations

import argparse
import json
import subprocess
import sys
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent.parent  # raíz del repositorio
API_DIR = HERE / "apis" / "petstore"
CONFIG = HERE / "configs" / "petstore.json"
OUT = HERE / "resultados" / "crudos" / "piloto"
CONTAINER = "petstore"

BASE = {"alpha": 0.4, "beta": 0.3, "gamma": 0.2, "delta": 0.1}


def ablation(term: str) -> dict[str, float]:
    rest = {k: v for k, v in BASE.items() if k != term}
    total = sum(rest.values())
    coef = {k: v / total for k, v in rest.items()}  # sin redondear: M4 exige suma 1
    coef[term] = 0.0
    return coef


COEF_CONFIGS = {
    "base": BASE,
    "iguales": {"alpha": 0.25, "beta": 0.25, "gamma": 0.25, "delta": 0.25},
    "sin_H": ablation("alpha"),
    "sin_F": ablation("beta"),
    "sin_N": ablation("gamma"),
    "sin_R": ablation("delta"),
}


def restart_api(timeout: float = 180.0) -> None:
    subprocess.run(["docker", "compose", "restart"], cwd=API_DIR, check=True,
                   stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    t0 = time.time()
    while time.time() - t0 < timeout:
        r = subprocess.run(["docker", "inspect", CONTAINER, "--format", "{{.State.Health.Status}}"],
                           capture_output=True, text=True)
        if r.stdout.strip() == "healthy":
            return
        time.sleep(1)
    raise RuntimeError("La API no quedó sana tras el reinicio")


def campaign(out: Path, seed: int, **overrides) -> None:
    if (out / "campania.json").exists():
        print(f"ya existe: {out.relative_to(HERE)}")
        return
    restart_api()
    cmd = [sys.executable, "-m", "wdfs.run", "--config", str(CONFIG), "--seed", str(seed),
           "--out", str(out)]
    for k, v in overrides.items():
        cmd += [f"--{k.replace('_', '-')}" if k in ("L_max", "K_mut") else f"--{k}", str(v)]
    t0 = time.time()
    r = subprocess.run(cmd, cwd=HERE / "fuzzer", capture_output=True, text=True)
    if r.returncode != 0:
        raise RuntimeError(r.stderr)
    print(f"{out.relative_to(HERE)}  ({time.time() - t0:.0f} s)  {r.stdout.strip()}")


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("etapa", choices=["etapa1", "etapa2", "etapa3"])
    ap.add_argument("--B", type=int)
    ap.add_argument("--L-max", dest="L_max", type=int)
    a = ap.parse_args()

    if a.etapa == "etapa1":
        for st in ("wdfs", "dfs", "random"):
            for s in (1, 2, 3):
                campaign(OUT / "etapa1" / st / f"s{s:02d}", s, strategy=st, B=20000, L_max=5, **BASE)
    elif a.etapa == "etapa2":
        if a.B is None:
            ap.error("etapa2 necesita --B")
        for L in (3, 5, 7):
            for s in (1, 2, 3):
                campaign(OUT / "etapa2" / f"L{L}" / f"s{s:02d}", s, strategy="wdfs", B=a.B, L_max=L, **BASE)
    else:
        if a.B is None or a.L_max is None:
            ap.error("etapa3 necesita --B y --L-max")
        for name, coef in COEF_CONFIGS.items():
            for s in range(1, 6):
                campaign(OUT / "etapa3" / name / f"s{s:02d}", s, strategy="wdfs", B=a.B, L_max=a.L_max, **coef)
    (OUT / "protocolo.json").write_text(json.dumps(
        {"coeficientes_etapa3": COEF_CONFIGS, "base": BASE}, indent=2), encoding="utf-8")
    return 0


if __name__ == "__main__":
    sys.exit(main())
