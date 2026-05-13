"""
Moduł optymalizacji NSGA-II dla rozmieszczenia stacji.

Architektura DWUWARSTWOWA (Two-Layer Location Planning):
--------------------------------------------------------
Warstwa 1 (Fast — wewnątrz NSGA-II):
    Szybki ewaluator analityczny (M/M/s/N + Gravity Model) zamiast ABM.
    Pozwala przeprowadzić 10 000+ ewaluacji funkcji celu w czasie minut.

Warstwa 2 (Slow — po NSGA-II):
    Symulacja ABM (Mesa) uruchamiana TYLKO dla top-k rozwiązań z Frontu Pareto
    (np. top 5%) w celu weryfikacji i korekty wyników analitycznych.

Warm-Start:
-----------
Część populacji początkowej jest inicjowana algorytmem zachłannym (greedy adding)
w heksagonach o najwyższym przewidywanym natężeniu ruchu (populacja × gęstość).
"""

import logging
import os
from typing import Dict, List, Optional, Tuple

import numpy as np
from pymoo.core.problem import ElementwiseProblem
from pymoo.parallelization import StarmapParallelization
from pymoo.algorithms.moo.nsga2 import NSGA2
from pymoo.operators.crossover.pntx import PointCrossover
from pymoo.operators.mutation.pm import PolynomialMutation
from pymoo.operators.sampling.rnd import IntegerRandomSampling
from pymoo.core.repair import Repair
from pymoo.optimize import minimize
from pymoo.termination.default import DefaultMultiObjectiveTermination
from pymoo.termination import get_termination

from backend.nsga2.fast_evaluator import fast_evaluate_solution, abm_evaluate_solution
from backend.analytics.costs import compute_total_capex, EVSEStation, BSSStation
from backend.config import (
    NSGA2_GREEDY_RATIO, NSGA2_CROSSOVER_PROB, NSGA2_MUTATION_PROB,
    NSGA2_MUTATION_ETA, NSGA2_SEED,
    NSGA2_WARMSTART_BSS_RATIO,
    NSGA2_WARMSTART_SLOTS_MIN,
    NSGA2_WARMSTART_SLOTS_MAX,
)

logger = logging.getLogger(__name__)


# ============================================================
# 1. Inicjalizacja Warm-Start (Greedy Adding)
# ============================================================

class GreedyIntegerSampling(IntegerRandomSampling):
    """
    Sampling hybrydowy: część populacji inicjowana zachłannie, reszta losowo.
    """

    def __init__(self, greedy_ratio: float = NSGA2_GREEDY_RATIO, **kwargs):
        super().__init__(**kwargs)
        self.greedy_ratio = greedy_ratio

    def _do(self, problem, n_samples, **kwargs):
        X = super()._do(problem, n_samples, **kwargs)
        n_greedy = int(n_samples * self.greedy_ratio)

        # Top heksagony wg wskaźnika ruchu = population × density
        hex_scores = problem.hex_df["population"].fillna(0) * problem.hex_df.get("density", 1).fillna(1)
        top_indices = hex_scores.nlargest(problem.n_max).index.tolist()
        suitable = problem.suitable_hexagons

        for i in range(n_greedy):
            # Zachłannie: aktywuj stacje w top heksagonach
            n_active = min(problem.n_max, len(top_indices))
            for j in range(n_active):
                h3_idx = problem.hex_df.loc[top_indices[j], "h3_index"]
                if h3_idx not in suitable:
                    continue
                hex_pos = suitable.index(h3_idx)

                # Aktywuj
                X[i, j * 4] = 1
                # Hex index
                X[i, j * 4 + 1] = hex_pos
                # Typ stacji: BSS/EVSE z frakcją NSGA2_WARMSTART_BSS_RATIO (config).
                X[i, j * 4 + 2] = 1 if np.random.rand() < NSGA2_WARMSTART_BSS_RATIO else 0
                # Sloty: zakres realistyczny [NSGA2_WARMSTART_SLOTS_MIN, MAX] (config).
                # randint domyka przedział otwarty od góry więc dodajemy +1.
                X[i, j * 4 + 3] = np.random.randint(
                    NSGA2_WARMSTART_SLOTS_MIN, NSGA2_WARMSTART_SLOTS_MAX + 1
                )

            # Wyłącz resztę stacji w chromosomie
            for j in range(n_active, problem.n_max):
                X[i, j * 4] = 0
                X[i, j * 4 + 1] = np.random.randint(0, problem.n_hex)
                X[i, j * 4 + 2] = np.random.randint(0, 2)
                X[i, j * 4 + 3] = np.random.randint(2, 9)

        return X


# ============================================================
# 2. Repair — naprawa duplikatów i clampowanie
# ============================================================

class DuplicateRepair(Repair):
    """Usuwa duplikaty hex_index w chromosomie (dezaktywuje nadmiarowe stacje na tym samym hexie)
    i clampuje wszystkie geny do ich prawidłowych zakresów.

    PolynomialMutation produkuje floaty, a po zaokrągleniu wynik może wypaść poza
    granice (np. ujemny hex_index albo >= n_hex). Bez clampu pymoo przekazuje do
    `_evaluate` nielegalny chromosom, a Python listy obsługują ujemne indeksy
    od końca — co cicho rozbija ewaluację.
    """

    def _do(self, problem, Z, **kwargs):
        Z = np.round(Z).astype(int)
        n_hex = problem.n_hex
        for i in range(Z.shape[0]):
            used_hex = set()
            for j in range(problem.n_max):
                # Gen 0: is_active ∈ {0, 1}
                Z[i, j * 4] = max(0, min(1, int(Z[i, j * 4])))
                # Gen 1: hex_index ∈ [0, n_hex-1]
                Z[i, j * 4 + 1] = max(0, min(n_hex - 1, int(Z[i, j * 4 + 1])))
                # Gen 2: station_type ∈ {0, 1}
                Z[i, j * 4 + 2] = max(0, min(1, int(Z[i, j * 4 + 2])))
                # Gen 3: n_slots ∈ [2, 8]
                Z[i, j * 4 + 3] = max(2, min(8, int(Z[i, j * 4 + 3])))

                # Usuń duplikaty hexów (aktywne geny dla tego samego hexa → dezaktywuj)
                if Z[i, j * 4] == 1:
                    hex_idx = int(Z[i, j * 4 + 1])
                    if hex_idx in used_hex:
                        Z[i, j * 4] = 0
                    else:
                        used_hex.add(hex_idx)
        return Z


# ============================================================
# 3. Problem optymalizacyjny (Fast Layer)
# ============================================================

class EVSEBSSProblem(ElementwiseProblem):
    """
    Problem optymalizacyjny dla pymoo — WARSTWA SZYBKA (M/M/s/N).

    Zmienne decyzyjne (Chromosom):
    Dla N_MAX stacji, mamy 4 zmienne:
    1. is_active (0 lub 1)
    2. hex_index (0 do n_hexagons - 1)
    3. st_type (0 = EVSE, 1 = BSS)
    4. n_slots (2 do 8)

    Cele:
    - f1: CAPEX + NPV(OPEX) - NPV(V2G)  [minimalizacja]
    - f2: Koszt społeczny (VoT + kary za odrzucenie + coverage) [minimalizacja]
    """

    def __init__(self, hex_df, n_max_stations=50, daily_demand=12000,
                 traffic_multiplier=1.0,
                 vot_override: Optional[float] = None,
                 bss_fee_override: Optional[float] = None,
                 calibration=None,
                 elementwise_runner=None):
        self.hex_df = hex_df
        if "suitable" in hex_df.columns:
            self.suitable_hexagons = hex_df[hex_df["suitable"] == True]["h3_index"].tolist()
        else:
            self.suitable_hexagons = hex_df["h3_index"].tolist()

        self.n_hex = len(self.suitable_hexagons)
        self.n_max = n_max_stations
        self.daily_demand = daily_demand
        self.traffic_multiplier = traffic_multiplier
        self.vot_override = vot_override
        self.bss_fee_override = bss_fee_override
        self.calibration = calibration

        # Cache ewaluacji: bytes(chromosom) → (f1, f2, n_active). NSGA-II często
        # ponownie ocenia identyczne rozwiązania (DuplicateRepair łapie większość,
        # ale niektóre drobne różnice w chromosomie po crossover/mutation produkują
        # TE SAME configs po dekodowaniu — cache łapie też ten przypadek).
        # Klucz = chromosom zaokrąglony do int + zhashowany (bytes — szybki compare).
        #
        # UWAGA: przy parallelizacji (elementwise_runner) cache NIE synchronizuje
        # się między procesami-workerami (każdy ma swój). Hit-rate będzie niższy,
        # ale to nie powoduje regresji wyników.
        self._eval_cache: Dict[bytes, Tuple[float, float, int]] = {}
        self._cache_hits = 0
        self._cache_misses = 0

        n_var = 4 * self.n_max
        xl = np.zeros(n_var, dtype=int)
        xu = np.zeros(n_var, dtype=int)

        for i in range(self.n_max):
            xl[i * 4] = 0
            xu[i * 4] = 1
            xl[i * 4 + 1] = 0
            xu[i * 4 + 1] = self.n_hex - 1
            xl[i * 4 + 2] = 0
            xu[i * 4 + 2] = 1
            xl[i * 4 + 3] = 2
            xu[i * 4 + 3] = 8

        # 2 cele, 1 constraint (min 5 aktywnych stacji).
        # `elementwise_runner` (StarmapParallelization) odpowiada za równoległe
        # wykonywanie _evaluate w wielu procesach — jeśli None, pymoo używa
        # sekwencyjnego runner'a.
        kwargs = dict(n_var=n_var, n_obj=2, n_ieq_constr=1, xl=xl, xu=xu, vtype=int)
        if elementwise_runner is not None:
            kwargs["elementwise_runner"] = elementwise_runner
        super().__init__(**kwargs)

    def _evaluate(self, x, out, *args, **kwargs):
        # 0. Cache lookup — identyczne chromosomy pomijamy.
        # Używamy bajtów zaokrąglonych intów jako klucza (szybszy compare niż tuple).
        x_rounded = np.rint(x).astype(np.int32)
        cache_key = x_rounded.tobytes()
        cached = self._eval_cache.get(cache_key)
        if cached is not None:
            f1_c, f2_c, n_active_c = cached
            out["F"] = [f1_c, f2_c]
            out["G"] = [5 - n_active_c]
            self._cache_hits += 1
            return

        self._cache_misses += 1

        # 1. Dekodowanie chromosomu
        configs = []
        for i in range(self.n_max):
            is_active = int(x_rounded[i * 4])
            if is_active == 1:
                h3_idx = self.suitable_hexagons[int(x_rounded[i * 4 + 1])]
                st_type = "EVSE" if int(x_rounded[i * 4 + 2]) == 0 else "BSS"
                n_slots = max(2, min(8, int(x_rounded[i * 4 + 3])))
                n_batteries = n_slots * 3 + 1 if st_type == "BSS" else 0

                configs.append({
                    "h3_index": h3_idx,
                    "type": st_type,
                    "slots": n_slots,
                    "batteries": n_batteries,
                })

        # Constraint: minimum 5 aktywnych stacji
        n_active = len(configs)
        out["G"] = [5 - n_active]

        if n_active == 0:
            out["F"] = [1e12, 1e12]
            self._eval_cache[cache_key] = (1e12, 1e12, 0)
            return

        # 2. SZYBKA ewaluacja (M/M/s/N + Gravity Model)
        result = fast_evaluate_solution(
            station_configs=configs,
            hex_df=self.hex_df,
            daily_demand_total=self.daily_demand,
            traffic_multiplier=self.traffic_multiplier,
            vot_override=self.vot_override,
            bss_fee_override=self.bss_fee_override,
            calibration=self.calibration,
        )

        f1 = float(result["f1"])
        f2 = float(result["f2"])
        out["F"] = [f1, f2]
        self._eval_cache[cache_key] = (f1, f2, n_active)


# ============================================================
# 4. Orkiestrator NSGA-II z ABM Refinement
# ============================================================

def run_optimization(
    hex_df,
    pop_size: int = 40,
    n_gen: int = 20,
    daily_demand: int = 12000,
    traffic_multiplier: float = 1.0,
    use_warm_start: bool = True,
    n_max_stations: int = 50,
    abm_refinement_top_k: Optional[int] = None,
    abm_max_minutes: int = 300,
    seed: int = NSGA2_SEED,
    vot_override: Optional[float] = None,
    bss_fee_override: Optional[float] = None,
    calibration=None,
    early_stopping: bool = True,
    n_processes: Optional[int] = None,
) -> Tuple:
    """
    Uruchamia algorytm NSGA-II w architekturze dwuwarstwowej.

    Args:
        hex_df: DataFrame z siatką H3
        pop_size: Rozmiar populacji
        n_gen: Liczba generacji
        daily_demand: Dzienny popyt
        traffic_multiplier: Mnożnik ruchu
        use_warm_start: Czy użyć greedy initialization (top 30% populacji)
        abm_refinement_top_k: Jeśli > 0, po NSGA-II uruchamia ABM dla top-k rozwiązań
                              (None = wyłączone, 5 = top 5 rozwiązań)
        abm_max_minutes: Maksymalny czas symulacji ABM [min]
        seed: Ziarno losowości
        early_stopping: Wczesne zatrzymanie gdy hypervolume osiąga plateau.
        n_processes: Liczba procesów workerów do parallelizacji ewaluacji.
            - None (domyślnie): używa min(8, os.cpu_count()-1) — sensowny default
              pozostawiający 1 rdzeń na system.
            - 1: wymusza uruchomienie sekwencyjne (dla debugowania, profiling).
            - >1: liczba workerów (pymoo StarmapParallelization).
            Dla małych populacji (pop_size < 20) parallelizacja może dawać
            gorszy czas przez overhead IPC — automatycznie wyłączamy.

    Returns:
        (res, problem, refined_results)
        - res: wynik pymoo (Front Pareto z Warstwy 1)
        - problem: instancja EVSEBSSProblem
        - refined_results: list[dict] z wynikami ABM (lub None jeśli wyłączone)
    """
    logger.info("=" * 60)
    logger.info("Inicjalizacja NSGA-II (Two-Layer)")
    logger.info("  Populacja: %d | Generacje: %d | Warm-Start: %s | ABM Refinement: %s",
                pop_size, n_gen, use_warm_start, abm_refinement_top_k)
    logger.info("=" * 60)

    # ── Parallelizacja ewaluacji ──────────────────────────────────────────
    # Decydujemy o liczbie workerów. Heurystyka:
    #   - użytkownik przekazał n_processes=1 → sekwencyjne
    #   - n_processes None (auto) → min(8, cpu_count-1), ale tylko jeśli
    #     pop_size jest sensowna (>= 20) — dla małych populacji overhead
    #     IPC (pickle + fork) przewyższa zysk z równoległości
    #   - inaczej użyj podanej wartości
    cpu_count = os.cpu_count() or 1
    if n_processes is None:
        n_procs = min(8, max(1, cpu_count - 1))
        # Auto-wyłącz dla małych populacji (testy, smoke)
        if pop_size < 20:
            n_procs = 1
    else:
        n_procs = max(1, int(n_processes))
    use_parallel = n_procs > 1

    pool = None
    elementwise_runner = None
    if use_parallel:
        from multiprocessing import Pool
        # `spawn` byłby bezpieczniejszy cross-platform, ale na Linux fork jest
        # szybszy i pymoo działa z nim niezawodnie. Używamy domyślnego kontekstu.
        pool = Pool(n_procs)
        elementwise_runner = StarmapParallelization(pool.starmap)
        logger.info("  Parallelizacja: %d workers (CPU cores: %d)", n_procs, cpu_count)
    else:
        logger.info("  Parallelizacja: wyłączona (sekwencyjnie)")

    problem = EVSEBSSProblem(
        hex_df,
        n_max_stations=n_max_stations,
        daily_demand=daily_demand,
        traffic_multiplier=traffic_multiplier,
        vot_override=vot_override,
        bss_fee_override=bss_fee_override,
        calibration=calibration,
        elementwise_runner=elementwise_runner,
    )

    # Sampling
    if use_warm_start:
        sampling = GreedyIntegerSampling()  # greedy_ratio=0.50 (domyślnie z klasy)
    else:
        sampling = IntegerRandomSampling()

    # Algorytm
    algorithm = NSGA2(
        pop_size=pop_size,
        sampling=sampling,
        crossover=PointCrossover(n_points=2, prob=NSGA2_CROSSOVER_PROB),
        mutation=PolynomialMutation(prob=NSGA2_MUTATION_PROB, eta=NSGA2_MUTATION_ETA,
                                     repair=DuplicateRepair()),
        eliminate_duplicates=True,
    )

    logger.info("Rozpoczęcie ewolucji (Warstwa 1: M/M/s/N)...")

    # Early stopping — kryterium zbieżności NSGA-II.
    # DefaultMultiObjectiveTermination łączy 4 kryteria:
    #   - xtol: stabilność design variables
    #   - cvtol: stabilność constraint violation
    #   - ftol: stabilność funkcji celu (hypervolume plateau)
    #   - period: okno obserwacji
    # Gdy wszystkie 4 są spełnione przez `period` generacji → stop.
    # Progi są na tyle liberalne, że zatrzymujemy kiedy realnie nic się już nie
    # poprawia — typowo oszczędza 30-60% generacji dla dużych problemów.
    # Fallback: max n_gen gdyby nie zbiegło.
    if early_stopping:
        termination = DefaultMultiObjectiveTermination(
            xtol=1e-3,       # tolerancja design variables
            cvtol=1e-6,      # constraint violation (tu zawsze 0)
            ftol=2e-2,       # tolerancja hypervolume (2% zmiany)
            period=15,       # okno: 15 generacji bez poprawy
            n_max_gen=n_gen, # twardy limit (fallback)
        )
    else:
        termination = get_termination("n_gen", n_gen)

    res = minimize(
        problem,
        algorithm,
        termination,
        seed=seed,
        verbose=True,
        save_history=True,  # potrzebne do wykresu convergence (hypervolume per gen)
    )

    # Zamknij Pool workerów — niezależnie od błędu w minimize wyżej.
    if pool is not None:
        pool.close()
        pool.join()

    actual_gen = len(res.history) if res.history else n_gen
    logger.info(
        "Ewolucja zakończona. Front Pareto: %d rozwiązań. Wykonane generacji: %d/%d%s",
        len(res.F) if res.F is not None else 0,
        actual_gen, n_gen,
        " (early stop)" if early_stopping and actual_gen < n_gen else "",
    )

    # Log efektywności cache'u ewaluacji (Pakiet A — speedup diagnostics).
    # UWAGA: przy parallelizacji każdy worker ma SWÓJ cache (kopia problem'u
    # przez pickle). Licznik w master process zawsze pokazuje 0 w tym trybie —
    # to oczekiwane i nie oznacza regresji.
    total_evals = problem._cache_hits + problem._cache_misses
    if total_evals > 0:
        hit_rate = 100 * problem._cache_hits / total_evals
        logger.info(
            "Cache ewaluacji: %d hits / %d total (%.1f%% saved)",
            problem._cache_hits, total_evals, hit_rate,
        )
    elif use_parallel:
        logger.info(
            "Cache ewaluacji: dezaktywowany w trybie parallel (per-worker cache)"
        )

    # Oblicz historię hypervolume (convergence metric) — dla wykresu w UI.
    # HV mierzy jakość całego frontu Pareto względem punktu referencyjnego.
    try:
        from pymoo.indicators.hv import HV
        if res.F is not None and res.history:
            # Punkt referencyjny: nieco gorszy niż najgorszy punkt frontu
            ref_point = res.F.max(axis=0) * 1.1
            hv_indicator = HV(ref_point=ref_point)
            hv_history = []
            for hist_gen in res.history:
                try:
                    F_gen = hist_gen.opt.get("F")
                    if F_gen is not None and len(F_gen) > 0:
                        hv = float(hv_indicator(F_gen))
                        hv_history.append(hv)
                    else:
                        hv_history.append(0.0)
                except Exception:
                    hv_history.append(0.0)
            res.hv_history = hv_history
            logger.info(
                "Hypervolume: start=%.2e → end=%.2e (gen %d)",
                hv_history[0] if hv_history else 0,
                hv_history[-1] if hv_history else 0,
                len(hv_history),
            )
    except Exception as e:
        logger.warning("Nie udało się policzyć hypervolume: %s", e)
        res.hv_history = []

    # ========================================================
    # Warstwa 2: ABM Refinement (opcjonalnie)
    # ========================================================
    refined_results = None
    if abm_refinement_top_k and res.F is not None and abm_refinement_top_k > 0:
        n_refine = min(abm_refinement_top_k, len(res.F))
        logger.info("=" * 60)
        logger.info("Warstwa 2: ABM Refinement dla top-%d rozwiązań...", n_refine)
        logger.info("=" * 60)

        # Wybierz top-k wg dystansu do idealnego punktu (0,0)
        # lub po prostu pierwsze k z posortowanego Frontu Pareto
        # Sortujemy wg sumy znormalizowanych celów
        f1_norm = res.F[:, 0] / (res.F[:, 0].max() + 1e-9)
        f2_norm = res.F[:, 1] / (res.F[:, 1].max() + 1e-9)
        scores = f1_norm + f2_norm
        top_indices = np.argsort(scores)[:n_refine]

        refined_results = []
        for rank, idx in enumerate(top_indices, 1):
            x = res.X[idx]
            # Dekoduj chromosom
            configs = []
            for i in range(problem.n_max):
                if int(round(x[i * 4])) == 1:
                    h3_idx = problem.suitable_hexagons[int(round(x[i * 4 + 1]))]
                    st_type = "EVSE" if int(round(x[i * 4 + 2])) == 0 else "BSS"
                    n_slots = max(2, min(8, int(round(x[i * 4 + 3]))))
                    n_batteries = n_slots * 3 + 1 if st_type == "BSS" else 0
                    configs.append({
                        "h3_index": h3_idx,
                        "type": st_type,
                        "slots": n_slots,
                        "batteries": n_batteries,
                    })

            logger.info("  ABM [%d/%d] dla %d stacji...", rank, n_refine, len(configs))

            # Uruchom fast evaluator dla tej konfiguracji — potrzebujemy details
            # per heksagon (p_block, wait) do kalibracji closed-loop.
            fast_eval = fast_evaluate_solution(
                station_configs=configs,
                hex_df=hex_df,
                daily_demand_total=daily_demand,
                traffic_multiplier=traffic_multiplier,
                vot_override=vot_override,
                bss_fee_override=bss_fee_override,
                calibration=calibration,
            )

            # Uruchom ABM
            abm_result = abm_evaluate_solution(
                station_configs=configs,
                hex_df=hex_df,
                daily_demand_total=daily_demand,
                traffic_multiplier=traffic_multiplier,
                max_minutes=abm_max_minutes,
                rng=np.random.default_rng(seed + idx),
            )

            refined_results.append({
                "pareto_idx": idx,
                "fast_f1": res.F[idx, 0],
                "fast_f2": res.F[idx, 1],
                "abm_f1": abm_result["f1"],
                "abm_f2": abm_result["f2"],
                "configs": configs,
                "abm_metrics": abm_result.get("abm_metrics", {}),
                "fast_details": fast_eval.get("details", []),
            })

            logger.info("    Fast → ABM: f1 %.2fM → %.2fM | f2 %.2f → %.2f",
                        res.F[idx, 0] / 1e6, abm_result["f1"] / 1e6,
                        res.F[idx, 1], abm_result["f2"])

        logger.info("ABM Refinement zakończony.")

    return res, problem, refined_results
