"""
Analiza wrażliwości (Sensitivity Analysis).
Służy do testowania odporności wyników modelu na zmiany parametrów wejściowych.

Scenariusze zmieniają faktycznie parametry przekazywane do EVSEBSSProblem:
- daily_demand: skala popytu
- vot_multiplier: mnożnik VOT_COMMUTING (koszt społeczny czasu)
- bss_fee: nadpisanie opłaty za wymianę BSS (marża operatora)
"""

import logging
import pandas as pd

from backend.config import VOT_COMMUTING, BSS_SWAP_FEE_PLN
from backend.nsga2.optimizer import run_optimization

logger = logging.getLogger(__name__)


class SensitivityAnalyzer:
    def __init__(self, hex_df: pd.DataFrame):
        self.hex_df = hex_df

    def run_scenario(
        self,
        name: str,
        daily_demand: int,
        vot_multiplier: float,
        bss_fee: float,
        pop_size: int = 20,
        n_gen: int = 10,
    ):
        """Uruchamia optymalizację dla danego scenariusza i zwraca wyniki.

        vot_multiplier i bss_fee są *faktycznie* wstrzykiwane do EVSEBSSProblem
        przez override — zmieniają f2 (koszt społeczny, marża operatora).
        """
        logger.info("--- Uruchamianie scenariusza: %s ---", name)
        logger.info(
            "    daily_demand=%d, vot_multiplier=%.2f (VoT=%.3f PLN/min), bss_fee=%.2f PLN",
            daily_demand, vot_multiplier, VOT_COMMUTING * vot_multiplier, bss_fee,
        )

        res, problem, refined = run_optimization(
            self.hex_df,
            pop_size=pop_size,
            n_gen=n_gen,
            daily_demand=daily_demand,
            use_warm_start=True,
            abm_refinement_top_k=0,
            vot_override=VOT_COMMUTING * vot_multiplier,
            bss_fee_override=bss_fee,
        )

        results = []
        if res.F is not None:
            for i, (f1, f2) in enumerate(res.F):
                # Dekodowanie chromosomu: 4 geny na stację (active, hex_idx, type, slots)
                n_active = 0
                x = res.X[i]
                for j in range(problem.n_max):
                    if int(round(x[j * 4])) == 1:
                        n_active += 1

                results.append({
                    "scenario": name,
                    "solution_id": i,
                    "capex_mln": f1 / 1_000_000,
                    "cost_pln": f2,
                    "num_stations": n_active,
                    "daily_demand": daily_demand,
                    "vot_multiplier": vot_multiplier,
                    "bss_fee": bss_fee,
                })
        return results

    def run_all(self):
        # 1. Scenariusz Bazowy
        res_base = self.run_scenario("Base", 5000, 1.0, BSS_SWAP_FEE_PLN)

        # 2. Scenariusz Wysoki Popyt
        res_high_demand = self.run_scenario("High Demand (+50%)", 7500, 1.0, BSS_SWAP_FEE_PLN)

        # 3. Scenariusz Bogate Społeczeństwo (Wysokie VoT)
        res_high_vot = self.run_scenario("High VoT (+30%)", 5000, 1.3, BSS_SWAP_FEE_PLN)

        # 4. Scenariusz Wysoka Marża BSS
        res_high_fee = self.run_scenario("High BSS Fee (+50%)", 5000, 1.0, BSS_SWAP_FEE_PLN * 1.5)

        all_results = res_base + res_high_demand + res_high_vot + res_high_fee
        df = pd.DataFrame(all_results)
        return df
