"""
Faza 5: Two-Epoch Optimization — closed-loop kalibracja Warstwy 1 na podstawie ABM.

Architektura:
    Epoch 1: NSGA-II (default) → top-k → ABM → metryki rozbieżności
    Kalibracja: congestion_factor per heksagon (learn_from_abm)
    Epoch 2: NSGA-II (skalibrowany) → top-k → ABM → porównanie

Cel: pokazać że system uczy się na swoich błędach i poprawia Front Pareto
     w kolejnej iteracji. Zgodnie z literaturą (closed-loop feedback).

Użycie:
    python -m backend.run_phase5
"""

import json
import logging
import sys
from pathlib import Path

from backend.geo.h3_grid import load_h3_grid
from backend.nsga2.optimizer import run_optimization
from backend.nsga2.calibration import HexCalibration, learn_from_abm
from backend.analytics.charts import generate_epoch_charts
from backend.config import (
    NSGA2_POPULATION_SIZE, NSGA2_GENERATIONS, NSGA2_MAX_STATIONS,
    DAILY_DEMAND, TRAFFIC_MULTIPLIER,
    ABM_REFINEMENT_TOP_K, ABM_MAX_MINUTES, USE_WARM_START, NSGA2_SEED,
    PROJECT_ROOT,
)

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s │ %(name)-28s │ %(levelname)-5s │ %(message)s",
    datefmt="%H:%M:%S",
    handlers=[logging.StreamHandler(sys.stdout)],
)
logger = logging.getLogger("phase5")


def _epoch_to_dict(label: str, res, refined, calibration=None):
    """Serializuje wyniki epoki do JSON-friendly dict."""
    pareto = []
    if res.F is not None:
        for i, (f1, f2) in enumerate(res.F):
            pareto.append({
                "id": i,
                "capex_mln": round(float(f1) / 1e6, 4),
                "social_cost": round(float(f2), 2),
            })

    refined_list = []
    if refined:
        for r in refined:
            configs = r.get("configs", [])
            n_evse = sum(1 for c in configs if c.get("type") == "EVSE")
            n_bss = sum(1 for c in configs if c.get("type") == "BSS")
            refined_list.append({
                "pareto_idx": int(r["pareto_idx"]),
                "fast_f1_mln": round(float(r["fast_f1"]) / 1e6, 4),
                "fast_f2": round(float(r["fast_f2"]), 2),
                "abm_f1_mln": round(float(r["abm_f1"]) / 1e6, 4),
                "abm_f2": round(float(r["abm_f2"]), 2),
                "delta_f1_pct": round(
                    (float(r["abm_f1"]) - float(r["fast_f1"]))
                    / max(abs(float(r["fast_f1"])), 1) * 100, 2,
                ),
                "delta_f2_pct": round(
                    (float(r["abm_f2"]) - float(r["fast_f2"]))
                    / max(abs(float(r["fast_f2"])), 1) * 100, 2,
                ),
                "n_stations": len(configs),
                "n_evse": n_evse,
                "n_bss": n_bss,
            })

    result = {
        "label": label,
        "pareto": pareto,
        "refined": refined_list,
    }

    if calibration is not None:
        # Top-10 najbardziej "gorących" heksagonów
        hot_hexes = sorted(
            calibration.factors.items(),
            key=lambda x: x[1],
            reverse=True,
        )[:20]
        result["calibration"] = {
            "epoch": calibration.epoch,
            "n_samples": calibration.n_samples,
            "n_hexes": len(calibration.factors),
            "hot_hexes": [{"h3_index": h, "factor": round(f, 3)} for h, f in hot_hexes],
        }

    return result


def _save_two_epoch_results(epoch1, epoch2, calibration, comparison):
    """Zapisuje wyniki obu epok do JSON (dla frontend)."""
    output = {
        "epoch1": epoch1,
        "epoch2": epoch2,
        "comparison": comparison,
    }
    out_path = PROJECT_ROOT / "data" / "two_epoch_results.json"
    out_path.parent.mkdir(parents=True, exist_ok=True)
    with open(out_path, "w", encoding="utf-8") as f:
        json.dump(output, f, indent=2, ensure_ascii=False)
    logger.info("Wyniki two-epoch zapisane do: %s", out_path)


def summarize_epoch(label: str, res, refined):
    """Loguje podsumowanie frontu Pareto i średnie z ABM."""
    logger.info("=" * 60)
    logger.info("PODSUMOWANIE %s", label)
    logger.info("=" * 60)

    if res.F is not None:
        f1_min, f1_mean, f1_max = res.F[:, 0].min(), res.F[:, 0].mean(), res.F[:, 0].max()
        f2_min, f2_mean, f2_max = res.F[:, 1].min(), res.F[:, 1].mean(), res.F[:, 1].max()
        logger.info(
            "  Front Pareto (%d rozwiązań):", len(res.F)
        )
        logger.info(
            "    f1 [mln PLN]: min=%.2f mean=%.2f max=%.2f",
            f1_min / 1e6, f1_mean / 1e6, f1_max / 1e6,
        )
        logger.info(
            "    f2 [tys PLN]: min=%.1f mean=%.1f max=%.1f",
            f2_min / 1e3, f2_mean / 1e3, f2_max / 1e3,
        )

    if refined:
        logger.info("  ABM Refinement (top-%d):", len(refined))
        fast_f1_avg = sum(r["fast_f1"] for r in refined) / len(refined) / 1e6
        abm_f1_avg = sum(r["abm_f1"] for r in refined) / len(refined) / 1e6
        fast_f2_avg = sum(r["fast_f2"] for r in refined) / len(refined) / 1e3
        abm_f2_avg = sum(r["abm_f2"] for r in refined) / len(refined) / 1e3
        logger.info(
            "    f1 Fast→ABM: %.2f → %.2f mln PLN (Δ = %+.1f%%)",
            fast_f1_avg, abm_f1_avg,
            (abm_f1_avg - fast_f1_avg) / fast_f1_avg * 100 if fast_f1_avg else 0,
        )
        logger.info(
            "    f2 Fast→ABM: %.1f → %.1f tys PLN (Δ = %+.1f%%)",
            fast_f2_avg, abm_f2_avg,
            (abm_f2_avg - fast_f2_avg) / fast_f2_avg * 100 if fast_f2_avg else 0,
        )


def main():
    logger.info("=" * 60)
    logger.info("FAZA 5: Two-Epoch Optimization (Closed-Loop)")
    logger.info("=" * 60)

    hex_df = load_h3_grid()
    if hex_df is None:
        logger.error("Brak siatki H3! Uruchom najpierw run_phase1.py")
        sys.exit(1)

    # ──────────────────────────────────────────────────────────
    # EPOCH 1: NSGA-II z defaultowymi wagami Huffa
    # ──────────────────────────────────────────────────────────
    logger.info("\n" + "█" * 60)
    logger.info("█  EPOCH 1: NSGA-II (default, bez kalibracji)")
    logger.info("█" * 60)

    res1, problem1, refined1 = run_optimization(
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
        calibration=None,  # Epoch 1: bez kalibracji
    )
    summarize_epoch("EPOCH 1", res1, refined1)

    if not refined1:
        logger.error(
            "Epoch 1 nie zwróciło wyników ABM (ABM_REFINEMENT_TOP_K=%d). "
            "Kalibracja niemożliwa — kończę.",
            ABM_REFINEMENT_TOP_K,
        )
        sys.exit(1)

    # ──────────────────────────────────────────────────────────
    # KALIBRACJA: learn_from_abm
    # ──────────────────────────────────────────────────────────
    logger.info("\n" + "█" * 60)
    logger.info("█  KALIBRACJA: congestion_factor per heksagon")
    logger.info("█" * 60)

    fast_details_by_solution = [r.get("fast_details", []) for r in refined1]
    calibration = learn_from_abm(
        refined_results=refined1,
        fast_details_by_solution=fast_details_by_solution,
        prev_calibration=None,
    )
    calibration.save()

    # ──────────────────────────────────────────────────────────
    # EPOCH 2: NSGA-II z skalibrowanymi wagami
    # ──────────────────────────────────────────────────────────
    logger.info("\n" + "█" * 60)
    logger.info("█  EPOCH 2: NSGA-II (ze skalibrowaną wagą Huffa)")
    logger.info("█" * 60)

    res2, problem2, refined2 = run_optimization(
        hex_df,
        pop_size=NSGA2_POPULATION_SIZE,
        n_gen=NSGA2_GENERATIONS,
        daily_demand=DAILY_DEMAND,
        traffic_multiplier=TRAFFIC_MULTIPLIER,
        n_max_stations=NSGA2_MAX_STATIONS,
        use_warm_start=USE_WARM_START,
        abm_refinement_top_k=ABM_REFINEMENT_TOP_K,
        abm_max_minutes=ABM_MAX_MINUTES,
        seed=NSGA2_SEED + 1,  # inny seed żeby nie reprodukować Epoch 1
        calibration=calibration,  # Epoch 2: z kalibracją!
    )
    summarize_epoch("EPOCH 2", res2, refined2)

    # ──────────────────────────────────────────────────────────
    # PORÓWNANIE
    # ──────────────────────────────────────────────────────────
    logger.info("\n" + "█" * 60)
    logger.info("█  PORÓWNANIE EPOCH 1 vs EPOCH 2")
    logger.info("█" * 60)

    if refined1 and refined2:
        e1_f1 = sum(r["abm_f1"] for r in refined1) / len(refined1) / 1e6
        e2_f1 = sum(r["abm_f1"] for r in refined2) / len(refined2) / 1e6
        e1_f2 = sum(r["abm_f2"] for r in refined1) / len(refined1) / 1e3
        e2_f2 = sum(r["abm_f2"] for r in refined2) / len(refined2) / 1e3

        logger.info("  Średnie ABM (top-%d):", ABM_REFINEMENT_TOP_K)
        logger.info(
            "    f1 (CAPEX+OPEX): %.2f → %.2f mln PLN (Δ = %+.1f%%)",
            e1_f1, e2_f1, (e2_f1 - e1_f1) / e1_f1 * 100 if e1_f1 else 0,
        )
        logger.info(
            "    f2 (koszt społ.): %.1f → %.1f tys PLN (Δ = %+.1f%%)",
            e1_f2, e2_f2, (e2_f2 - e1_f2) / e1_f2 * 100 if e1_f2 else 0,
        )

        # Korelacja Fast vs ABM w obu epokach
        import numpy as np
        r1_fast = np.array([r["fast_f2"] for r in refined1])
        r1_abm = np.array([r["abm_f2"] for r in refined1])
        r2_fast = np.array([r["fast_f2"] for r in refined2])
        r2_abm = np.array([r["abm_f2"] for r in refined2])

        corr1 = 0.0
        corr2 = 0.0
        if len(r1_fast) >= 3:
            corr1 = float(np.corrcoef(r1_fast, r1_abm)[0, 1]) if r1_fast.std() > 0 else 0
            corr2 = float(np.corrcoef(r2_fast, r2_abm)[0, 1]) if r2_fast.std() > 0 else 0
            logger.info(
                "    Korelacja Fast↔ABM (f2): %.3f → %.3f (wyższa = lepsza kalibracja)",
                corr1, corr2,
            )

        # Zapisz wyniki do JSON dla frontend
        comparison = {
            "avg_abm_f1_mln_epoch1": round(e1_f1, 4),
            "avg_abm_f1_mln_epoch2": round(e2_f1, 4),
            "avg_abm_f2_epoch1": round(e1_f2 * 1000, 2),
            "avg_abm_f2_epoch2": round(e2_f2 * 1000, 2),
            "delta_f1_pct": round((e2_f1 - e1_f1) / e1_f1 * 100 if e1_f1 else 0, 2),
            "delta_f2_pct": round((e2_f2 - e1_f2) / e1_f2 * 100 if e1_f2 else 0, 2),
            "correlation_epoch1": round(corr1, 3),
            "correlation_epoch2": round(corr2, 3),
        }
        epoch1_dict = _epoch_to_dict("Epoch 1", res1, refined1, calibration=None)
        epoch2_dict = _epoch_to_dict("Epoch 2", res2, refined2, calibration=calibration)
        _save_two_epoch_results(epoch1_dict, epoch2_dict, calibration, comparison)

        # Generowanie wykresów publikacyjnych
        try:
            from datetime import datetime
            from pathlib import Path
            ts = datetime.now().strftime("%Y%m%d_%H%M")
            out_dir = Path(__file__).parent.parent / "data" / "stats" / ts
            two_epoch_data = {"epoch1": epoch1_dict, "epoch2": epoch2_dict, "comparison": comparison}
            chart_paths = generate_epoch_charts(two_epoch_data, out_dir)
            logger.info("Wygenerowano %d wykresów two-epoch do: %s", len(chart_paths), out_dir)
        except Exception as chart_err:
            logger.warning("Błąd generowania wykresów two-epoch: %s", chart_err, exc_info=True)

    logger.info("=" * 60)
    logger.info("FAZA 5 ZAKOŃCZONA")
    logger.info("=" * 60)


if __name__ == "__main__":
    main()
