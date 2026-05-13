"""Benchmark mniejszego scenariusza gdzie early stopping powinien zadziałać."""
import logging
import sys
import time

from backend.geo.h3_grid import load_h3_grid
from backend.nsga2.optimizer import run_optimization

logging.basicConfig(level=logging.WARNING, format="%(message)s", stream=sys.stdout)


def main():
    hex_df = load_h3_grid()
    print(f"Siatka H3: {len(hex_df)} hex\n")

    # Mały scenariusz — mniej trudny
    for es in [False, True]:
        t0 = time.perf_counter()
        res, problem, _ = run_optimization(
            hex_df,
            pop_size=30,
            n_gen=60,
            n_max_stations=15,
            daily_demand=3000,
            traffic_multiplier=1.0,
            use_warm_start=True,
            abm_refinement_top_k=0,
            seed=42,
            early_stopping=es,
        )
        elapsed = time.perf_counter() - t0
        actual = len(res.history) if res.history else 60
        total = problem._cache_hits + problem._cache_misses
        hr = 100 * problem._cache_hits / total if total else 0
        label = "Z early stopping " if es else "Bez early stop.  "
        print(f"{label}: {elapsed:6.1f}s | {actual}/60 gen | cache {hr:.1f}% | front {len(res.F) if res.F is not None else 0}")


if __name__ == "__main__":
    main()
