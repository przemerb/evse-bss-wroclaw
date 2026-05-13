"""
Benchmark Baseline dla porównania z NSGA-II.

Zawiera:
- Greedy Baseline: umieszcza stacje w heksagonach o najwyższej populacji
- Random Baseline: losowe rozmieszczenie stacji
- OSM Existing Baseline: rozmieszczenie oparte na istniejących stacjach z OSM
"""

import logging
from typing import Dict, List

import numpy as np
import pandas as pd

from backend.nsga2.fast_evaluator import fast_evaluate_solution, abm_evaluate_solution

logger = logging.getLogger(__name__)


def greedy_baseline(
    hex_df: pd.DataFrame,
    n_stations: int = 10,
    evse_ratio: float = 0.5,
    daily_demand: int = 12000,
    traffic_multiplier: float = 1.0,
    use_abm: bool = False,
    abm_max_minutes: int = 180,
) -> Dict:
    """
    Zachłanne rozmieszczenie stacji w heksagonach o najwyższej populacji.

    Args:
        hex_df: DataFrame z siatką H3
        n_stations: liczba stacji do umieszczenia
        evse_ratio: udział EVSE (reszta = BSS)
        daily_demand: dzienny popyt
        traffic_multiplier: mnożnik ruchu
        use_abm: czy uruchomić ABM (wolne)
        abm_max_minutes: max czas ABM

    Returns:
        dict z wynikami ewaluacji
    """
    suitable = hex_df[hex_df.get("suitable", True)].copy()
    if suitable.empty:
        suitable = hex_df.copy()

    # Sortuj po populacji malejąco
    top = suitable.sort_values(by="population", ascending=False).head(n_stations)

    n_evse = int(n_stations * evse_ratio)
    configs = []
    for idx, row in top.iterrows():
        st_type = "EVSE" if len(configs) < n_evse else "BSS"
        n_slots = 4
        n_batteries = n_slots * 3 + 1 if st_type == "BSS" else 0
        configs.append({
            "h3_index": row["h3_index"],
            "type": st_type,
            "slots": n_slots,
            "batteries": n_batteries,
        })

    logger.info("Greedy baseline: %d stacji (%d EVSE, %d BSS)", n_stations, n_evse, n_stations - n_evse)

    result = fast_evaluate_solution(
        configs, hex_df, daily_demand, traffic_multiplier,
    )
    result["method"] = "greedy"
    result["configs"] = configs

    if use_abm:
        abm_res = abm_evaluate_solution(
            configs, hex_df, daily_demand, traffic_multiplier, abm_max_minutes
        )
        result["abm"] = abm_res

    return result


def random_baseline(
    hex_df: pd.DataFrame,
    n_stations: int = 10,
    evse_ratio: float = 0.5,
    daily_demand: int = 12000,
    traffic_multiplier: float = 1.0,
    use_abm: bool = False,
    abm_max_minutes: int = 180,
    seed: int = 42,
) -> Dict:
    """
    Losowe rozmieszczenie stacji w suitable heksagonach.
    """
    rng = np.random.default_rng(seed)
    suitable = hex_df[hex_df.get("suitable", True)].copy()
    if suitable.empty:
        suitable = hex_df.copy()

    sampled = suitable.sample(n=min(n_stations, len(suitable)), random_state=seed)
    n_evse = int(n_stations * evse_ratio)

    configs = []
    for idx, row in sampled.iterrows():
        st_type = "EVSE" if len(configs) < n_evse else "BSS"
        n_slots = 4
        n_batteries = n_slots * 3 + 1 if st_type == "BSS" else 0
        configs.append({
            "h3_index": row["h3_index"],
            "type": st_type,
            "slots": n_slots,
            "batteries": n_batteries,
        })

    logger.info("Random baseline: %d stacji (%d EVSE, %d BSS)", n_stations, n_evse, n_stations - n_evse)

    result = fast_evaluate_solution(
        configs, hex_df, daily_demand, traffic_multiplier,
    )
    result["method"] = "random"
    result["configs"] = configs

    if use_abm:
        abm_res = abm_evaluate_solution(
            configs, hex_df, daily_demand, traffic_multiplier, abm_max_minutes
        )
        result["abm"] = abm_res

    return result


def run_baseline_comparison(
    hex_df: pd.DataFrame,
    n_stations_list: List[int] = [5, 10, 15],
    daily_demand: int = 12000,
    traffic_multiplier: float = 1.0,
    use_abm: bool = False,
    seed: int = 42,
) -> pd.DataFrame:
    """
    Uruchamia greedy i random baseline dla różnych liczb stacji.

    Returns:
        DataFrame z kolumnami: method, n_stations, f1, f2, capex, social_cost, coverage_penalty
    """
    rows = []
    for n in n_stations_list:
        for method_name, method_fn in [("greedy", greedy_baseline), ("random", random_baseline)]:
            res = method_fn(
                hex_df,
                n_stations=n,
                daily_demand=daily_demand,
                traffic_multiplier=traffic_multiplier,
                use_abm=use_abm,
                seed=seed,
            )
            rows.append({
                "method": method_name,
                "n_stations": n,
                "f1": res["f1"],
                "f2": res["f2"],
                "capex": res.get("capex", 0),
                "npv_total": res.get("npv_total", 0),
                "social_cost": res.get("social_cost", 0),
                "coverage_penalty": res.get("coverage_penalty", 0),
                "rejection_penalty": res.get("rejection_penalty", 0),
            })
    return pd.DataFrame(rows)
