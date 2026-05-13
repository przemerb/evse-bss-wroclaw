"""
Uruchomienie demonstracyjne optymalizatora NSGA-II (Faza 4).

Nowa architektura dwuwarstwowa:
1. Warstwa Szybka (Fast): NSGA-II z ewaluatorem M/M/s/N (bez ABM w pętli).
2. Warstwa Wolna (Slow): ABM (Mesa) uruchamiany TYLKO dla top-k rozwiązań z Frontu Pareto.
"""

import logging
import sys

from backend.geo.h3_grid import load_h3_grid
from backend.nsga2.optimizer import run_optimization
from backend.config import (
    NSGA2_POPULATION_SIZE, NSGA2_GENERATIONS, NSGA2_MAX_STATIONS,
    DAILY_DEMAND, TRAFFIC_MULTIPLIER,
    ABM_REFINEMENT_TOP_K, ABM_MAX_MINUTES, USE_WARM_START, NSGA2_SEED,
)

# Konfiguracja logowania
logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s │ %(name)-28s │ %(levelname)-5s │ %(message)s",
    datefmt="%H:%M:%S",
    handlers=[logging.StreamHandler(sys.stdout)],
)
logger = logging.getLogger("phase4")


def main():
    logger.info("=" * 60)
    logger.info("FAZA 4: Optymalizacja NSGA-II — Two-Layer Architecture")
    logger.info("=" * 60)

    # Załadowanie siatki H3
    hex_df = load_h3_grid()
    if hex_df is None:
        logger.error("Brak siatki H3! Uruchom najpierw run_phase1.py")
        sys.exit(1)

    # Uruchom optymalizację — pełna konfiguracja (może trwać godzinami)
    # Warstwa 1 (Fast NSGA-II): duża populacja + wiele generacji dla dobrej zbieżności
    # Warstwa 2 (ABM Refinement): top-10 rozwiązań zweryfikowanych symulacją agentową
    res, problem, refined = run_optimization(
        hex_df,
        pop_size=NSGA2_POPULATION_SIZE,
        n_gen=NSGA2_GENERATIONS,
        daily_demand=DAILY_DEMAND,
        traffic_multiplier=TRAFFIC_MULTIPLIER,
        n_max_stations=NSGA2_MAX_STATIONS,
        use_warm_start=USE_WARM_START,
        abm_refinement_top_k=ABM_REFINEMENT_TOP_K,
        abm_max_minutes=ABM_MAX_MINUTES,
        seed=NSGA2_SEED,
    )

    logger.info("=" * 60)
    logger.info("Wyniki Warstwy 1 (Fast — Front Pareto):")
    if res.F is not None:
        for i, (f1, f2) in enumerate(res.F):
            logger.info(f"  Rozwiązanie {i+1}: CAPEX+OPEX = {f1/1e6:.2f} mln PLN | Koszt Społeczny = {f2/1e3:.1f} tys. PLN")
    else:
        logger.warning("Nie znaleziono rozwiązań spełniających kryteria.")

    if refined:
        logger.info("=" * 60)
        logger.info("Wyniki Warstwy 2 (ABM Refinement — top-%d):", len(refined))
        for r in refined:
            logger.info(
                "  Rozwiązanie z idx=%d: Fast[f1=%.2fM, f2=%.1fk] → ABM[f1=%.2fM, f2=%.1fk] | Stacje: %d",
                r["pareto_idx"],
                r["fast_f1"] / 1e6, r["fast_f2"] / 1e3,
                r["abm_f1"] / 1e6, r["abm_f2"] / 1e3,
                len(r["configs"]),
            )

    logger.info("=" * 60)


if __name__ == "__main__":
    main()
