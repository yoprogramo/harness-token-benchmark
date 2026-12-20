#!/usr/bin/env python3
"""Agrega runs/*/usage.jsonl + runs/results.jsonl en una tabla de coste y éxito.

Solo cuenta tokens reportados por el UPSTREAM a través del proxy (no telemetría
del harness). Lee el modelo y tarifas opcionales (MODEL_PRICE_*) desde .env.
"""
import json
import os
import pathlib
import sys
from collections import defaultdict

ROOT = pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "proxy"))
from env_config import get_model_config

CFG = get_model_config()

# $ por millón de tokens — configurable en .env con MODEL_PRICE_*
PRECIOS = {
    "input": float(os.environ.get("MODEL_PRICE_INPUT", "3.0")),
    "cached_input": float(os.environ.get("MODEL_PRICE_CACHED_INPUT", "0.30")),
    "output": float(os.environ.get("MODEL_PRICE_OUTPUT", "15.0")),
}


def coste(in_tok: int, cached: int, out_tok: int) -> float:
    sin_cache = max(in_tok - cached, 0)
    return (
        sin_cache * PRECIOS["input"]
        + cached * PRECIOS["cached_input"]
        + out_tok * PRECIOS["output"]
    ) / 1e6


def main():
    results = defaultdict(list)
    resfile = ROOT / "runs" / "results.jsonl"
    if resfile.exists():
        for line in resfile.read_text(encoding="utf-8").splitlines():
            if not line.strip():
                continue
            r = json.loads(line)
            results[(r["harness"], r["task"])].append(r)

    agg = defaultdict(lambda: {
        "in": 0, "cached": 0, "out": 0, "reqs": 0, "sin_usage": 0, "latencia_ms": 0
    })
    for f in sorted((ROOT / "runs").glob("*/*/run*/usage.jsonl")):
        harness, task = f.parts[-4], f.parts[-3]
        for line in f.read_text(encoding="utf-8").splitlines():
            if not line.strip():
                continue
            row = json.loads(line)
            a = agg[(harness, task)]
            a["reqs"] += 1
            u = row.get("usage")
            if not u:
                a["sin_usage"] += 1
                continue
            a["in"] += u.get("prompt_tokens") if "prompt_tokens" in u else u.get("input_tokens", 0)
            a["out"] += u.get("completion_tokens") if "completion_tokens" in u else u.get("output_tokens", 0)
            details = u.get("prompt_tokens_details") or u.get("input_tokens_details") or {}
            a["cached"] += details.get("cached_tokens", 0)
            a["latencia_ms"] += row.get("latency_ms", 0)

    combos = sorted(set(results) | set(agg))
    if not combos:
        sys.exit("No hay datos aún: lanza runner/run_bench.sh primero.")

    print(f"Modelo (.env): {CFG['model_id'] or '(sin definir)'}")
    print(
        f"Precios $/Mtok: input={PRECIOS['input']} cached={PRECIOS['cached_input']} "
        f"output={PRECIOS['output']}\n"
    )

    hdr = (
        f"{'harness':<10} {'task':<28} {'runs':>4} {'ok':>3} {'reqs':>5} {'in':>9} "
        f"{'in_cach':>9} {'out':>8} {'coste/run':>10} {'$por_exito':>11} {'wall_s':>7}"
    )
    print(hdr)
    print("-" * len(hdr))

    by_harness = defaultdict(lambda: {
        "runs": 0, "ok": 0, "reqs": 0, "in": 0, "cached": 0, "out": 0, "wall_s": 0
    })

    for key in combos:
        harness, task = key
        a = agg.get(key, {"in": 0, "cached": 0, "out": 0, "reqs": 0, "sin_usage": 0})
        rs = results.get(key, [])
        n = len(rs)
        ok = sum(1 for r in rs if r.get("ok"))
        total_cost = coste(a["in"], a["cached"], a["out"])
        coste_run = total_cost / n if n else 0.0
        coste_exito = total_cost / ok if ok else float("inf")
        wall = sum(r["wall_s"] for r in rs) / n if n else 0.0
        aviso = f" (!{a['sin_usage']} req sin usage)" if a.get("sin_usage") else ""
        print(
            f"{harness:<10} {task:<28} {n:>4} {ok:>3} {a['reqs']:>5} {a['in']:>9} "
            f"{a['cached']:>9} {a['out']:>8} {coste_run:>10.4f} "
            f"{'—' if ok == 0 else f'{coste_exito:.4f}':>11} {wall:>7.1f}{aviso}"
        )

        h = by_harness[harness]
        h["runs"] += n
        h["ok"] += ok
        h["reqs"] += a["reqs"]
        h["in"] += a["in"]
        h["cached"] += a["cached"]
        h["out"] += a["out"]
        h["wall_s"] += sum(r["wall_s"] for r in rs)

    print("\nResumen acumulado por harness (todas las tareas):")
    shdr = (
        f"{'harness':<10} {'runs':>4} {'ok':>4} {'exito%':>7} {'reqs':>6} {'in':>10} "
        f"{'in_cach':>10} {'out':>9} {'coste_tot':>10} {'$por_exito':>11} {'wall_med':>8}"
    )
    print(shdr)
    print("-" * len(shdr))
    for harness in sorted(by_harness):
        h = by_harness[harness]
        pct = (100.0 * h["ok"] / h["runs"]) if h["runs"] else 0.0
        tot_c = coste(h["in"], h["cached"], h["out"])
        c_ok = tot_c / h["ok"] if h["ok"] else float("inf")
        w_med = h["wall_s"] / h["runs"] if h["runs"] else 0.0
        print(
            f"{harness:<10} {h['runs']:>4} {h['ok']:>4} {pct:>6.1f}% {h['reqs']:>6} "
            f"{h['in']:>10} {h['cached']:>10} {h['out']:>9} {tot_c:>10.4f} "
            f"{'—' if h['ok'] == 0 else f'{c_ok:.4f}':>11} {w_med:>8.1f}"
        )

    print(
        "\n$por_exito = coste total de tokens / runs que PASARON la validación. "
        "Es la métrica que importa: un harness barato que no resuelve sale caro."
    )


if __name__ == "__main__":
    main()
