#!/usr/bin/env python3
"""Agrega runs/*/usage.jsonl + runs/results.jsonl en una tabla de coste.

Solo cuenta tokens reportados por el UPSTREAM a través del proxy (no telemetría
del harness). Edita PRECIOS ($/Mtok) con las tarifas del modelo usado.
"""
import json
import pathlib
import sys
from collections import defaultdict

ROOT = pathlib.Path(__file__).resolve().parent.parent

# $ por millón de tokens — AJUSTAR al precio real del modelo del benchmark.
# cached_input: los proveedores cobran menos el prompt cacheado; separarlo
# importa porque los harness gestionan la caché de forma muy distinta.
PRECIOS = {"input": 3.0, "cached_input": 0.30, "output": 15.0}


def coste(in_tok, cached, out_tok):
    sin_cache = max(in_tok - cached, 0)
    return (sin_cache * PRECIOS["input"] + cached * PRECIOS["cached_input"]
            + out_tok * PRECIOS["output"]) / 1e6


def main():
    # resultados por (harness, task)
    results = defaultdict(list)
    resfile = ROOT / "runs" / "results.jsonl"
    if resfile.exists():
        for line in resfile.read_text().splitlines():
            r = json.loads(line)
            results[(r["harness"], r["task"])].append(r)

    # tokens por (harness, task)
    agg = defaultdict(lambda: {"in": 0, "cached": 0, "out": 0, "reqs": 0,
                               "sin_usage": 0, "latencia_ms": 0})
    for f in sorted((ROOT / "runs").glob("*/*/run*/usage.jsonl")):
        harness, task = f.parts[-4], f.parts[-3]
        for line in f.read_text().splitlines():
            row = json.loads(line)
            a = agg[(harness, task)]
            a["reqs"] += 1
            u = row.get("usage")
            if not u:
                a["sin_usage"] += 1
                continue
            a["in"] += u.get("prompt_tokens", 0)
            a["out"] += u.get("completion_tokens", 0)
            a["cached"] += (u.get("prompt_tokens_details") or {}).get("cached_tokens", 0)
            a["latencia_ms"] += row.get("latency_ms", 0)

    combos = sorted(set(results) | set(agg))
    if not combos:
        sys.exit("No hay datos aún: lanza runner/run_bench.sh primero.")

    print(f"Precios $/Mtok: input={PRECIOS['input']} cached={PRECIOS['cached_input']} "
          f"output={PRECIOS['output']}\n")
    hdr = f"{'harness':<12} {'task':<18} {'runs':>4} {'ok':>3} {'reqs':>5} {'in':>9} " \
          f"{'in_cach':>9} {'out':>8} {'coste/run':>10} {'$por_exito':>11} {'wall_s':>7}"
    print(hdr)
    print("-" * len(hdr))
    for key in combos:
        harness, task = key
        a = agg.get(key, {"in": 0, "cached": 0, "out": 0, "reqs": 0, "sin_usage": 0})
        rs = results.get(key, [])
        n = len(rs)
        ok = sum(1 for r in rs if r.get("ok"))
        coste_run = coste(a["in"], a["cached"], a["out"]) / n if n else 0.0
        coste_exito = coste(a["in"], a["cached"], a["out"]) / ok if ok else float("inf")
        wall = sum(r["wall_s"] for r in rs) / n if n else 0
        aviso = f" (!{a['sin_usage']} req sin usage)" if a.get("sin_usage") else ""
        print(f"{harness:<12} {task:<18} {n:>4} {ok:>3} {a['reqs']:>5} {a['in']:>9} "
              f"{a['cached']:>9} {a['out']:>8} {coste_run:>10.4f} "
              f"{'—' if ok == 0 else f'{coste_exito:.4f}':>11} {wall:>7.1f}{aviso}")
    print("\n$por_exito = coste total de tokens / runs que PASARON la validación. "
          "Es la métrica que importa: un harness barato que no resuelve sale caro.")


if __name__ == "__main__":
    main()
