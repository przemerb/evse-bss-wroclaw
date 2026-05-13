"""
Benchmark Pakietu B: parallelizacja NSGA-II przez StarmapParallelization.

Porównuje ten sam scenariusz przy różnej liczbie procesów:
  - n_processes=1 (sekwencyjnie, baseline)
  - n_processes=4 (quad-core)
  - n_processes=auto (domyślny: min(8, CPU-1))
"""
import logging
import os
import sys
import time

from backend.geo.h3_grid import load_h3_grid
from backend.nsga2.optimizer import run_optimization

logging.basicConfig(level=logging.WARNING, format="%(message)s", stream=sys.stdout)


def run(hex_df, n_procs, label):
    t0 = time.perf_counter()
    res, problem, _ = run_optimization(
        hex_df,
        pop_size=100,
        n_gen=60,
        n_max_stations=75,
        daily_demand=12000,
        traffic_multiplier=1.5,
        use_warm_start=True,
        abm_refinement_top_k=0,
        seed=42,
        early_stopping=True,
        n_processes=n_procs,
    )
    elapsed = time.perf_counter() - t0
    actual_gen = len(res.history) if res.history else 60
    n_front = len(res.F) if res.F is not None else 0
    print(f"  {label:18s} {elapsed:6.1f}s | {actual_gen}/60 gen | front {n_front} sol")
    return elapsed


def main():
    hex_df = load_h3_grid()
    print(f"Siatka H3: {len(hex_df)} hex")
    print(f"CPU cores: {os.cpu_count()}")
    print()
    print("Benchmark NSGA-II (pop=100, gen=60, max_st=75, demand=12000):")
    print()

    t_seq = run(hex_df, n_procs=1, label="sekwencyjnie (1 proc)")
    t_4 = run(hex_df, n_procs=4, label="4 workers")
    t_auto = run(hex_df, n_procs=None, label="auto (default)")

    print()
    print("=" * 70)
    print(f"SPEEDUP vs sekwencyjny:")
    print(f"  4 workers: {t_seq/t_4:.2f}× ({t_seq-t_4:+.1f}s)")
    print(f"  auto:      {t_seq/t_auto:.2f}× ({t_seq-t_auto:+.1f}s)")
    print("=" * 70)


if __name__ == "__main__":
    main()
