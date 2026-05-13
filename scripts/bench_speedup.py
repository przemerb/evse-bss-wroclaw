"""
Benchmark Pakietu A: vectorized gravity + cache + early stopping.

Mierzy 3 rzeczy:
  1. Czas pojedynczego fast_evaluate_solution (vectorized matrix haversine)
  2. Czas pełnego NSGA-II z early stopping vs bez
  3. Cache hit-rate w typowym uruchomieniu
"""
import logging
import sys
import time

import numpy as np

from backend.geo.h3_grid import load_h3_grid
from backend.nsga2.fast_evaluator import fast_evaluate_solution
from backend.nsga2.optimizer import run_optimization

logging.basicConfig(
    level=logging.WARNING,
    format="%(message)s",
    stream=sys.stdout,
)


def bench_fast_evaluate(hex_df, n_configs: int, n_iters: int = 20) -> float:
    """Zmierz średni czas fast_evaluate_solution dla N_configs stacji."""
    top = hex_df.sort_values("population", ascending=False).head(n_configs)
    configs = [
        {
            "h3_index": row["h3_index"],
            "type": "EVSE" if i % 2 == 0 else "BSS",
            "slots": 4,
            "batteries": 13 if i % 2 else 0,
        }
        for i, (_, row) in enumerate(top.iterrows())
    ]

    # Warmup
    fast_evaluate_solution(configs, hex_df, daily_demand_total=12000)

    t0 = time.perf_counter()
    for _ in range(n_iters):
        fast_evaluate_solution(configs, hex_df, daily_demand_total=12000)
    elapsed = time.perf_counter() - t0
    return elapsed / n_iters


def bench_full_optimization(hex_df, pop_size: int, n_gen: int, n_max: int, early_stopping: bool):
    """Zmierz czas pełnego run_optimization."""
    t0 = time.perf_counter()
    res, problem, _ = run_optimization(
        hex_df,
        pop_size=pop_size,
        n_gen=n_gen,
        n_max_stations=n_max,
        daily_demand=5000,
        traffic_multiplier=1.0,
        use_warm_start=True,
        abm_refinement_top_k=0,
        seed=42,
        early_stopping=early_stopping,
    )
    elapsed = time.perf_counter() - t0
    actual_gen = len(res.history) if res.history else n_gen
    hit_rate = 0.0
    total = problem._cache_hits + problem._cache_misses
    if total > 0:
        hit_rate = 100 * problem._cache_hits / total
    return elapsed, actual_gen, hit_rate, len(res.F) if res.F is not None else 0


def main():
    print("=" * 70)
    print("BENCHMARK PAKIETU A: vectorization + cache + early stopping")
    print("=" * 70)
    hex_df = load_h3_grid()
    print(f"Siatka H3: {len(hex_df)} hex")
    print()

    # 1. Pojedyncze fast_evaluate
    print("1. Fast evaluate (vectorized haversine) — średni czas per ewaluacja:")
    for n in [20, 50, 100, 200]:
        t = bench_fast_evaluate(hex_df, n, n_iters=20)
        print(f"   {n:3d} stacji: {t*1000:7.2f} ms")
    print()

    # 2. Pełne NSGA-II — z early stopping i bez
    print("2. Pełny NSGA-II (pop=50, max_gen=50, max_stations=30, demand=5000):")
    elapsed_no_es, gen_no_es, hit_no_es, pf_no_es = bench_full_optimization(
        hex_df, pop_size=50, n_gen=50, n_max=30, early_stopping=False
    )
    print(f"   Bez early stopping: {elapsed_no_es:6.1f}s | {gen_no_es} gen | "
          f"cache {hit_no_es:.1f}% | front {pf_no_es} sol")

    elapsed_es, gen_es, hit_es, pf_es = bench_full_optimization(
        hex_df, pop_size=50, n_gen=50, n_max=30, early_stopping=True
    )
    print(f"   Z early stopping:   {elapsed_es:6.1f}s | {gen_es} gen | "
          f"cache {hit_es:.1f}% | front {pf_es} sol")

    speedup = elapsed_no_es / elapsed_es if elapsed_es > 0 else 1.0
    print()
    print(f"   SPEEDUP (early stopping): {speedup:.2f}× "
          f"({elapsed_no_es - elapsed_es:+.1f}s)")

    print()
    print("=" * 70)


if __name__ == "__main__":
    main()
