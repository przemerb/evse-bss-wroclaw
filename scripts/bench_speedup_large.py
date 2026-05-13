"""
Benchmark na realistyczny scenariusz: pop=100, gen=100, max_st=100.
Mierzy czas pełnego NSGA-II + cache hit rate.
"""
import logging
import sys
import time

import numpy as np

from backend.geo.h3_grid import load_h3_grid
from backend.nsga2.optimizer import run_optimization

logging.basicConfig(
    level=logging.WARNING,
    format="%(message)s",
    stream=sys.stdout,
)


def main():
    hex_df = load_h3_grid()
    print(f"Siatka H3: {len(hex_df)} hex")
    print()

    # Scenariusz z dokumentacji: pop=100, gen=100, max_stations=100, demand=12000
    print("Pełny NSGA-II (pop=100, max_gen=100, max_stations=100, demand=12000):")
    print()

    t0 = time.perf_counter()
    res, problem, _ = run_optimization(
        hex_df,
        pop_size=100,
        n_gen=100,
        n_max_stations=100,
        daily_demand=12000,
        traffic_multiplier=1.5,
        use_warm_start=True,
        abm_refinement_top_k=0,
        seed=42,
        early_stopping=True,
    )
    elapsed = time.perf_counter() - t0

    actual_gen = len(res.history) if res.history else 100
    hit_rate = 0.0
    total = problem._cache_hits + problem._cache_misses
    if total > 0:
        hit_rate = 100 * problem._cache_hits / total

    print()
    print("=" * 70)
    print(f"REZULTAT: {elapsed:.1f}s")
    print(f"  Generacji: {actual_gen}/100{' (early stop)' if actual_gen < 100 else ''}")
    print(f"  Cache hits: {problem._cache_hits} / {total} ({hit_rate:.1f}%)")
    print(f"  Front Pareto: {len(res.F) if res.F is not None else 0} rozwiązań")
    print("=" * 70)


if __name__ == "__main__":
    main()
