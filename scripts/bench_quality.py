"""
Weryfikacja: czy parallelizacja psuje JAKOŚĆ Frontu Pareto?

Uruchamia ten sam scenariusz sekwencyjnie i parallel, porównuje hypervolume.
Jeśli HV jest porównywalne (<5% różnicy), parallelizacja jest bezpieczna.
"""
import logging
import sys
import time

import numpy as np

from backend.geo.h3_grid import load_h3_grid
from backend.nsga2.optimizer import run_optimization

logging.basicConfig(level=logging.WARNING, format="%(message)s", stream=sys.stdout)


def run(hex_df, n_procs, seed, label):
    t0 = time.perf_counter()
    res, problem, _ = run_optimization(
        hex_df,
        pop_size=60,
        n_gen=40,
        n_max_stations=40,
        daily_demand=8000,
        traffic_multiplier=1.3,
        use_warm_start=True,
        abm_refinement_top_k=0,
        seed=seed,
        early_stopping=False,  # wyłączamy żeby zawsze wykonało 40 gen
        n_processes=n_procs,
    )
    elapsed = time.perf_counter() - t0

    # Hypervolume — miara jakości frontu (wyższe = lepsze pokrycie)
    from pymoo.indicators.hv import HV
    if res.F is None or len(res.F) == 0:
        return elapsed, 0.0, 0

    # Wspólny punkt referencyjny do porównania — duży, bezpieczny sufit
    ref_point = np.array([1e10, 1e8])
    hv = float(HV(ref_point=ref_point)(res.F))
    n_front = len(res.F)

    # Best f1 i best f2
    best_f1 = res.F[:, 0].min() / 1e6
    best_f2 = res.F[:, 1].min()

    print(f"  {label:18s} {elapsed:6.1f}s | {n_front:3d} sol | "
          f"HV={hv:.3e} | best_f1={best_f1:.2f}M | best_f2={best_f2:.0f}")
    return elapsed, hv, n_front


def main():
    hex_df = load_h3_grid()
    print("Jakość: NSGA-II (pop=60, gen=40, max_st=40, demand=8000), no early stop")
    print("Każdy run: 3× z różnymi seedami (42, 1, 7)")
    print()

    for seed in [42, 1, 7]:
        print(f"SEED={seed}:")
        _, hv_seq, n_seq = run(hex_df, 1, seed, "sekwencyjnie")
        _, hv_par, n_par = run(hex_df, None, seed, "auto parallel")
        diff_pct = abs(hv_par - hv_seq) / max(hv_seq, 1e-6) * 100
        print(f"  → różnica HV: {diff_pct:.2f}%")
        print()


if __name__ == "__main__":
    main()
