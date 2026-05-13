"""
Skrypt do uruchomienia benchmarku i porównania z NSGA-II.

Użycie:
    python -m backend.run_benchmark
"""

import logging
import sys

import pandas as pd

from backend.geo.h3_grid import load_h3_grid
from backend.benchmark import run_baseline_comparison
from backend.nsga2.optimizer import run_optimization

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s │ %(name)-28s │ %(levelname)-5s │ %(message)s",
    datefmt="%H:%M:%S",
    handlers=[logging.StreamHandler(sys.stdout)],
)
logger = logging.getLogger("benchmark")


def main():
    logger.info("=" * 60)
    logger.info("BENCHMARK: Baselines vs NSGA-II")
    logger.info("=" * 60)

    hex_df = load_h3_grid()
    if hex_df is None:
        logger.error("Brak siatki H3! Uruchom najpierw run_phase1.py")
        sys.exit(1)

    daily_demand = 8000
    n_stations_list = [5, 10, 15, 20]

    # 1. Uruchom baseline'y
    logger.info("--- Uruchamianie baseline'ów ---")
    baseline_df = run_baseline_comparison(
        hex_df,
        n_stations_list=n_stations_list,
        daily_demand=daily_demand,
        use_abm=False,
    )
    logger.info("Baseline'y zakończone.\n%s", baseline_df.to_string(index=False))

    # 2. Uruchom NSGA-II (krótki przebieg)
    logger.info("--- Uruchamianie NSGA-II (krótki przebieg) ---")
    res, problem, refined = run_optimization(
        hex_df,
        pop_size=20,
        n_gen=10,
        daily_demand=daily_demand,
        use_warm_start=True,
        abm_refinement_top_k=0,
        seed=42,
    )

    nsga_rows = []
    if res.F is not None:
        for i, (f1, f2) in enumerate(res.F):
            n_active = 0
            x = res.X[i]
            for j in range(problem.n_max):
                if int(round(x[j * 4])) == 1:
                    n_active += 1
            nsga_rows.append({
                "method": "nsga2",
                "n_stations": n_active,
                "f1": f1,
                "f2": f2,
                "capex": f1,  # przybliżenie
                "npv_total": f1,
                "social_cost": f2,
                "coverage_penalty": 0,
                "rejection_penalty": 0,
            })
    nsga_df = pd.DataFrame(nsga_rows)
    logger.info("NSGA-II zakończone. Rozwiązań na froncie: %d", len(nsga_df))

    # 3. Zapisz raport
    all_df = pd.concat([baseline_df, nsga_df], ignore_index=True)
    report_path = "data/benchmark_report.csv"
    all_df.to_csv(report_path, index=False)
    logger.info("Raport zapisany do: %s", report_path)

    # 4. Podsumowanie
    logger.info("=" * 60)
    logger.info("PODSUMOWANIE")
    logger.info("=" * 60)
    for method in ["greedy", "random", "nsga2"]:
        subset = all_df[all_df["method"] == method]
        if subset.empty:
            continue
        logger.info("  %s: f1 avg=%.2fM | f2 avg=%.2f | n_stations avg=%.1f",
                    method,
                    subset["f1"].mean() / 1e6,
                    subset["f2"].mean(),
                    subset["n_stations"].mean())
    logger.info("=" * 60)


if __name__ == "__main__":
    main()
