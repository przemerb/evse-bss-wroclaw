"""
Faza 2.3 / Faza 4 — Szybki ewaluator dwuwarstwowy (Two-Layer Location Planning).

Warstwa 1 (Fast): Model analityczny M/M/s/N + estymacja czasów dojazdu z macierzy O-D.
Warstwa 2 (Slow): Symulacja ABM (Mesa) uruchamiana TYLKO dla top-k rozwiązań z Frontu Pareto.

Zamiast uruchamiać ABM 10 000 razy wewnątrz NSGA-II, używamy:
- Teorii kolejek do estymacji opóźnień i odrzuceń (O(1) per stacja)
- Macierzy O-D do estymacji czasów dojazdu (O(N_stations))
- Gravitacyjnego modelu przydziału popytu (Huff-like) do rozdziału klientów między stacjami

Główne wyjścia:
- f1: CAPEX + NPV(OPEX) - NPV(Przychody V2G)  [minimalizacja]
- f2: Koszt społeczny (VoT × czas + kary za odrzucenie)  [minimalizacja]
"""

import logging
import math
from typing import Dict, List, Optional, Tuple, TYPE_CHECKING

import numpy as np
import pandas as pd

if TYPE_CHECKING:
    from backend.nsga2.calibration import HexCalibration

from backend.analytics.costs import (
    compute_total_capex,
    compute_solution_costs,
    compute_npv_costs,
    EVSEStation,
    BSSStation,
)
from backend.analytics.queueing import evaluate_peak_scenario, QueueMetrics
from backend.config import (
    EV_BATTERY_MEAN_KWH,
    VOT_COMMUTING,
    ENERGY_PRICE_PEAK,
    ENERGY_PRICE_OFFPEAK,
    ENERGY_PRICE_NIGHT,
    EVSE_RETAIL_PRICE_KWH,
    BSS_RETAIL_PRICE_KWH,
    BSS_SWAP_FEE_PLN,
    COVERAGE_PENALTY_MULTIPLIER,
    REJECTION_PENALTY_MULTIPLIER,
    PEAK_HOUR_FRACTION,
    GRAVITY_RANGE_KM,
    COVERAGE_ZONE_RINGS,
    BSS_ATTRACTIVENESS_MULTIPLIER,
    FAST_BSS_CHARGED_FRACTION,
    REJECTION_DRIVE_PENALTY_MIN,
    ANNUAL_WORKING_DAYS,
    PEAK_HOUR_START,
    MAX_QUEUE_MULTIPLIER,
    BSS_STORAGE_CHARGING_KW,
    BSS_DEFAULT_BATTERY_KWH,
)

logger = logging.getLogger(__name__)


# ============================================================
# 0. Pomocnicza — odległość w km między dwoma punktami
# ============================================================

def _haversine_km(lat1: float, lng1: float, lat2: float, lng2: float) -> float:
    """Odległość haversine [km] między dwoma punktami (lat, lng)."""
    lat1, lng1, lat2, lng2 = map(math.radians, [lat1, lng1, lat2, lng2])
    dlat = lat2 - lat1
    dlng = lng2 - lng1
    a = math.sin(dlat / 2) ** 2 + math.cos(lat1) * math.cos(lat2) * math.sin(dlng / 2) ** 2
    return 6371.0 * 2 * math.atan2(math.sqrt(a), math.sqrt(1 - a))


def _haversine_matrix_km(
    lats1: np.ndarray, lngs1: np.ndarray,
    lats2: np.ndarray, lngs2: np.ndarray,
) -> np.ndarray:
    """
    Macierz odległości haversine [km] między dwoma zestawami punktów.

    Vectorized (numpy) — dla N×M punktów jest ~50× szybsza od pętli Python
    z wywoływaniem _haversine_km.

    Args:
        lats1, lngs1: wektory współrzędnych pierwszego zbioru (shape (N,))
        lats2, lngs2: wektory współrzędnych drugiego zbioru (shape (M,))

    Returns:
        macierz (N, M) z odległościami km.
    """
    lats1_r = np.radians(lats1)[:, None]   # (N, 1)
    lngs1_r = np.radians(lngs1)[:, None]   # (N, 1)
    lats2_r = np.radians(lats2)[None, :]   # (1, M)
    lngs2_r = np.radians(lngs2)[None, :]   # (1, M)

    dlat = lats2_r - lats1_r
    dlng = lngs2_r - lngs1_r
    a = np.sin(dlat / 2) ** 2 + np.cos(lats1_r) * np.cos(lats2_r) * np.sin(dlng / 2) ** 2
    return 6371.0 * 2 * np.arctan2(np.sqrt(a), np.sqrt(1 - a))


# ============================================================
# 1. Model przydziału popydu (Huff-like gravity model)
# ============================================================

def assign_demand_to_stations(
    station_configs: List[Dict],
    hex_df: pd.DataFrame,
    daily_demand_total: int,
    peak_hour_fraction: float = PEAK_HOUR_FRACTION,
    calibration: Optional["HexCalibration"] = None,
) -> Dict[str, Dict]:
    """
    Przydziel dzienny popyt (w szczycie) do każdej stacji metodą grawitacyjną.

    Logika:
    - Każdy heksagon generuje popyt proporcjonalny do populacji.
    - Popyt z heksagonu jest rozdzielany między stacje wg odległości (inverse-square).
    - Stacje BSS mają wyższą atrakcyjność (szybsza obsługa) — mnożnik z config.py.
    - Uwzględniamy tylko heksagony w zasięgu GRAVITY_RANGE_KM (domyślnie 3 km).
    - Odległości liczone haversine VECTORIZED — numpy broadcasting zamiast pętli Python
      (~30× szybsze dla 2965 hex × 100 stacji).
    - Jeśli podano `calibration` (z HexCalibration.learn_from_abm), atrakcyjność
      jest dzielona przez congestion_factor heksagonu stacji — chronicznie przeciążone
      stacje dostają proporcjonalnie mniej popytu (closed-loop feedback z ABM).

    Zwraca dict:
        {h3_index_stacji: {"peak_arrivals": float, "coverage_pop": int, "avg_drive_time_min": float}}
    """
    if not station_configs:
        return {}

    # ── 1. Przygotuj tablice heksagonów ──────────────────────────────────
    # Preferujemy suitable, ale odfiltrowujemy tylko jeśli kolumna istnieje.
    if "suitable" in hex_df.columns:
        hex_sub = hex_df[hex_df["suitable"].fillna(True).astype(bool)]
    else:
        hex_sub = hex_df
    # Filtracja heksagonów z populacją > 0 (optymalizacja: bez wpływu na wynik,
    # bo hex_pop=0 → hex_peak_demand=0 → share=0 dla każdej stacji).
    hex_sub = hex_sub[hex_sub["population"].fillna(0) > 0]
    if hex_sub.empty:
        return {h3: {"peak_arrivals": 0.0, "coverage_pop": 0,
                     "avg_drive_time_min": 0.0, "config": s}
                for s in station_configs for h3 in [s["h3_index"]]}

    hex_lats = hex_sub["lat"].to_numpy(dtype=np.float64)
    hex_lngs = hex_sub["lng"].to_numpy(dtype=np.float64)
    hex_pops = hex_sub["population"].fillna(0).to_numpy(dtype=np.float64)
    total_pop = hex_pops.sum()
    if total_pop <= 0:
        return {s["h3_index"]: {"peak_arrivals": 0.0, "coverage_pop": 0,
                                "avg_drive_time_min": 0.0, "config": s}
                for s in station_configs}

    # Popyt każdego heksagonu w godzinie szczytu — wektor (N_hex,)
    hex_peak_demand = (hex_pops / total_pop) * daily_demand_total * peak_hour_fraction

    # ── 2. Przygotuj tablice stacji ──────────────────────────────────────
    # Lookup współrzędnych heksagonów dla mapowania stacji.
    hex_coords = hex_df.set_index("h3_index")[["lat", "lng"]]
    st_h3s: List[str] = []
    st_lats: List[float] = []
    st_lngs: List[float] = []
    st_slots: List[float] = []
    st_is_bss: List[bool] = []
    st_configs_valid: List[Dict] = []
    for s in station_configs:
        h3 = s["h3_index"]
        if h3 not in hex_coords.index:
            continue
        row = hex_coords.loc[h3]
        st_h3s.append(h3)
        st_lats.append(float(row["lat"]))
        st_lngs.append(float(row["lng"]))
        st_slots.append(float(s.get("slots", 4)))
        st_is_bss.append(s.get("type") == "BSS")
        st_configs_valid.append(s)

    if not st_h3s:
        return {}

    st_lats_arr = np.asarray(st_lats, dtype=np.float64)
    st_lngs_arr = np.asarray(st_lngs, dtype=np.float64)
    st_slots_arr = np.asarray(st_slots, dtype=np.float64)
    bss_mask = np.asarray(st_is_bss, dtype=bool)

    # Wektor mnożników kalibracji per stacja (1.0 = brak kalibracji)
    if calibration is not None:
        calib_mult = np.asarray(
            [calibration.get(h3, default=1.0) for h3 in st_h3s], dtype=np.float64
        )
    else:
        calib_mult = np.ones(len(st_h3s), dtype=np.float64)

    # ── 3. Macierz odległości hex × station — jedno numpy wywołanie ──────
    # Shape: (N_hex, N_stations)
    dist_km = _haversine_matrix_km(hex_lats, hex_lngs, st_lats_arr, st_lngs_arr)

    # Maska: w zasięgu GRAVITY_RANGE_KM
    in_range = dist_km <= GRAVITY_RANGE_KM

    # Atrakcyjność = slots / (dist² + 1) × BSS_multiplier × 1/calibration
    attractiveness = st_slots_arr[None, :] / (dist_km ** 2 + 1.0)
    # BSS premium
    bss_factor = np.where(bss_mask, BSS_ATTRACTIVENESS_MULTIPLIER, 1.0)
    attractiveness *= bss_factor[None, :]
    # Kalibracja per stacja — chronicznie przeciążone heksagony dostają mniej
    attractiveness /= calib_mult[None, :]
    # Zeruj poza zasięgiem
    attractiveness = np.where(in_range, attractiveness, 0.0)

    # Suma atrakcyjności per heksagon (do normalizacji Huff)
    attr_sum_per_hex = attractiveness.sum(axis=1)  # (N_hex,)

    # Heksagony które nie mają żadnej stacji w zasięgu — skip
    valid_hex_mask = attr_sum_per_hex > 0
    if not np.any(valid_hex_mask):
        return {s["h3_index"]: {"peak_arrivals": 0.0, "coverage_pop": 0,
                                "avg_drive_time_min": 0.0, "config": s}
                for s in station_configs}

    # Normalizacja Huff — shares[hex, station] = attr / sum_attr
    # Dla hexów bez stacji w zasięgu pozostawiamy 0 (eps chroni przed /0)
    safe_sum = np.where(valid_hex_mask, attr_sum_per_hex, 1.0)
    shares = attractiveness / safe_sum[:, None]  # (N_hex, N_stations)

    # Popyt per stacja = Σ_hex shares[hex, st] × hex_peak_demand[hex]
    peak_arrivals = (shares * hex_peak_demand[:, None]).sum(axis=0)  # (N_st,)

    # Coverage pop: Σ_hex shares[hex, st] × hex_pop[hex]
    coverage_pop = (shares * hex_pops[:, None]).sum(axis=0)  # (N_st,)

    # Avg drive time: Σ share × hex_peak_demand × drive_time / peak_arrivals
    # drive_time = dist_km / 0.5  (30 km/h)
    drive_time = dist_km / 0.5  # (N_hex, N_stations) — min
    drive_time_weighted = (shares * hex_peak_demand[:, None] * drive_time).sum(axis=0)
    avg_drive = np.where(peak_arrivals > 0, drive_time_weighted / np.maximum(peak_arrivals, 1e-9), 0.0)

    # ── 4. Zbuduj słownik wyjściowy ──────────────────────────────────────
    result: Dict[str, Dict] = {}
    for i, h3 in enumerate(st_h3s):
        result[h3] = {
            "peak_arrivals": float(peak_arrivals[i]),
            "coverage_pop": int(coverage_pop[i]),
            "avg_drive_time_min": float(avg_drive[i]),
            "config": st_configs_valid[i],
        }

    return result


# ============================================================
# 2. Szybka ewaluacja kolejkowa + koszt społeczny
# ============================================================

def evaluate_station_queue_metrics(
    st_conf: Dict,
    peak_arrivals: float,
    avg_drive_time_min: float,
    vot_override: Optional[float] = None,
    bss_fee_override: Optional[float] = None,
) -> Tuple[QueueMetrics, Dict]:
    """
    Ewaluacja M/M/s/N dla pojedynczej stacji + ekonomiczne konsekwencje.

    Args:
        st_conf: Konfiguracja stacji {"type", "slots", "batteries", "h3_index"}.
        peak_arrivals: Szczytowa liczba klientów/h dla stacji.
        avg_drive_time_min: Średni czas dojazdu [min].
        vot_override: Jeśli podany, zastępuje VOT_COMMUTING przy liczeniu kosztu społecznego.
        bss_fee_override: Jeśli podany, zastępuje BSS_SWAP_FEE_PLN przy liczeniu marży.

    Zwraca (QueueMetrics, dict z kosztami).
    """
    vot = VOT_COMMUTING if vot_override is None else float(vot_override)
    bss_fee = BSS_SWAP_FEE_PLN if bss_fee_override is None else float(bss_fee_override)

    st_type = st_conf["type"]
    slots = st_conf.get("slots", 4)
    batteries = st_conf.get("batteries", 0)

    # M/M/s/N: pojemność kolejki = slots * MAX_QUEUE_MULTIPLIER (spójnie z ABM).
    max_queue = slots * MAX_QUEUE_MULTIPLIER

    # Konwersja peak_arrivals [szt/h] → daily_demand dla evaluate_peak_scenario,
    # które samo wraca do peak przez * PEAK_HOUR_FRACTION. Zabezpieczamy przed
    # daily=0 (skutkuje λ=0 i dzieleniem przez zero w formułach Erlanga).
    synthetic_daily = max(1, int(peak_arrivals / PEAK_HOUR_FRACTION))

    if st_type == "EVSE":
        qm = evaluate_peak_scenario(
            station_slots=slots,
            station_type="EVSE",
            daily_demand=synthetic_daily,
            peak_hour_fraction=PEAK_HOUR_FRACTION,
            max_queue=max_queue,
        )
    else:  # BSS
        # Dla BSS: model M/D/s/N z dynamiczną liczbą serwerów.
        # Wąskie gardło = min(slots, dostępne baterie w steady-state szczytu).
        n_charged = max(1, int(batteries * FAST_BSS_CHARGED_FRACTION))
        qm = evaluate_peak_scenario(
            station_slots=slots,
            station_type="BSS",
            daily_demand=synthetic_daily,
            peak_hour_fraction=PEAK_HOUR_FRACTION,
            n_charged_batteries=n_charged,
            max_queue=max_queue,
            n_total_batteries=batteries,
            charging_power_kw=BSS_STORAGE_CHARGING_KW,
            battery_kwh=BSS_DEFAULT_BATTERY_KWH,
            peak_duration_min=60.0,  # 1h szczytu (spójne z PEAK_HOUR_FRACTION)
        )

    # Kara za odrzucenie (M/M/s/N): koszt utraconych zysków + koszt społeczny
    # Utracone zyski operatora: odrzuceni klienci × marża na kliencie
    energy_per_customer = EV_BATTERY_MEAN_KWH * 0.6  # 20→80%
    if st_type == "EVSE":
        margin_per_customer = energy_per_customer * (EVSE_RETAIL_PRICE_KWH - ENERGY_PRICE_OFFPEAK)
    else:
        # BSS: opłata za wymianę + energia
        margin_per_customer = bss_fee + energy_per_customer * (BSS_RETAIL_PRICE_KWH - ENERGY_PRICE_NIGHT)

    rejected_customers = peak_arrivals * qm.p_block
    lost_revenue = rejected_customers * margin_per_customer

    # Koszt społeczny odrzucenia: kierowca musi pojechać do kolejnej stacji
    # Szacujemy dodatkowy dojazd + większy stres (×2 VoT)
    penalty_rejection = rejected_customers * (REJECTION_DRIVE_PENALTY_MIN * vot * 2.0)

    # Koszt oczekiwania i dojazdu dla obsłużonych
    served_customers = peak_arrivals * (1 - qm.p_block)
    social_wait_cost = served_customers * qm.expected_wait_time_min * vot
    social_drive_cost = served_customers * avg_drive_time_min * (vot * 0.6)  # dojazd = mniejszy VoT

    costs = {
        "lost_revenue_pln": lost_revenue,
        "penalty_rejection_pln": penalty_rejection,
        "social_wait_cost_pln": social_wait_cost,
        "social_drive_cost_pln": social_drive_cost,
        "total_social_cost_pln": social_wait_cost + social_drive_cost + penalty_rejection,
        "operator_cost_pln": lost_revenue,  # z punktu widzenia operatora
    }

    return qm, costs


# ============================================================
# 3. Główna funkcja ewaluacji (Warstwa 1 — Fast)
# ============================================================

def fast_evaluate_solution(
    station_configs: List[Dict],
    hex_df: pd.DataFrame,
    daily_demand_total: int = 12000,
    traffic_multiplier: float = 1.0,
    vot_override: Optional[float] = None,
    bss_fee_override: Optional[float] = None,
    calibration: Optional["HexCalibration"] = None,
) -> Dict:
    """
    Szybka ewaluacja rozwiązania bez uruchamiania ABM.

    Args:
        station_configs: Lista konfiguracji stacji.
        hex_df: Siatka H3 z populacją i współrzędnymi.
        daily_demand_total: Dzienny popyt (liczba sesji).
        traffic_multiplier: Mnożnik czasu dojazdu.
        vot_override: Jeśli podany, zastępuje VOT_COMMUTING w liczeniu kosztu społecznego
                      (do analizy wrażliwości).
        bss_fee_override: Jeśli podany, zastępuje BSS_SWAP_FEE_PLN.
        calibration: Jeśli podana (z poprzedniej epoki ABM), model grawitacyjny
                     koryguje atrakcyjność heksagonów na podstawie historycznej
                     kongestii — closed-loop feedback z Warstwy 2.

    Zwraca dict z kluczami:
        f1: CAPEX + NPV(OPEX) - NPV(V2G)  [minimalizacja]
        f2: Koszt społeczny (VoT + kary)    [minimalizacja]
        details: szczegółowe rozbicie per stacja
    """
    # 1. Przydział popytu (gravity model).
    # Uwaga: dla pustej listy station_configs demand_map={}, station_objs=[],
    # NPV=0 (brak kosztów), ale f2 dostaje pełną karę za brak pokrycia.
    demand_map = assign_demand_to_stations(
        station_configs, hex_df, daily_demand_total, calibration=calibration,
    )

    # 2. CAPEX + NPV(OPEX/V2G) przez compute_npv_costs
    station_objs = []
    daily_demand_per_hex: Dict[str, int] = {}
    for conf in station_configs:
        h3 = conf["h3_index"]
        if conf["type"] == "EVSE":
            station_objs.append(EVSEStation(h3, conf.get("slots", 4)))
        else:
            station_objs.append(BSSStation(h3, conf.get("slots", 4), conf.get("batteries", 13)))
        # Dzienny popyt = peak / PEAK_HOUR_FRACTION
        peak_arr = demand_map.get(h3, {}).get("peak_arrivals", 0)
        daily_demand_per_hex[h3] = max(1, int(peak_arr / PEAK_HOUR_FRACTION))

    npv = compute_npv_costs(station_objs, daily_demand_per_hex)
    capex = npv["npv_capex_pln"]
    npv_total = npv["npv_total_pln"]

    # 3. Koszt społeczny + kary z modelu M/M/s/N
    total_social_cost = 0.0
    total_lost_revenue = 0.0
    details = []

    for h3, info in demand_map.items():
        conf = info["config"]
        peak_arr = info["peak_arrivals"]
        avg_drive = info["avg_drive_time_min"] * traffic_multiplier

        qm, costs = evaluate_station_queue_metrics(
            conf, peak_arr, avg_drive,
            vot_override=vot_override,
            bss_fee_override=bss_fee_override,
        )

        total_social_cost += costs["total_social_cost_pln"]
        total_lost_revenue += costs["lost_revenue_pln"]

        details.append({
            "h3_index": h3,
            "type": conf["type"],
            "peak_arrivals": peak_arr,
            "p_block": qm.p_block,
            "expected_wait_min": qm.expected_wait_time_min,
            "avg_drive_min": avg_drive,
            "social_cost_pln": costs["total_social_cost_pln"],
            "social_wait_cost_pln": costs["social_wait_cost_pln"],
            "social_drive_cost_pln": costs["social_drive_cost_pln"],
            "penalty_rejection_pln": costs["penalty_rejection_pln"],
            "lost_revenue_pln": costs["lost_revenue_pln"],
        })

    # 4. Kara za słabe pokrycie populacji
    try:
        import h3 as h3lib
        covered_hexes = set()
        for s in station_configs:
            covered_hexes.add(s["h3_index"])
            if COVERAGE_ZONE_RINGS <= 0:
                continue
            try:
                # h3.grid_disk(cell, k) zwraca wszystkie heksagony w pierścieniach 0..k,
                # więc jedno wywołanie wystarcza zamiast pętli po ring.
                covered_hexes.update(h3lib.grid_disk(s["h3_index"], COVERAGE_ZONE_RINGS))
            except Exception:
                pass
        total_pop = hex_df["population"].sum()
        covered_pop = hex_df[hex_df["h3_index"].isin(covered_hexes)]["population"].sum()
        coverage_ratio = covered_pop / max(1, total_pop)
        coverage_penalty = (1.0 - coverage_ratio) * COVERAGE_PENALTY_MULTIPLIER
    except Exception:
        coverage_penalty = 0.0

    # 5. Kara za odrzucenie (utracone zyski operatora + koszt społeczny)
    rejection_penalty = total_lost_revenue * REJECTION_PENALTY_MULTIPLIER

    f1 = npv_total
    f2 = total_social_cost + rejection_penalty + coverage_penalty

    return {
        "f1": f1,
        "f2": f2,
        "capex": capex,
        "npv_total": npv_total,
        "npv_opex": npv["npv_opex_pln"],
        "npv_v2g_revenue": npv["npv_v2g_revenue_pln"],
        "social_cost": total_social_cost,
        "rejection_penalty": rejection_penalty,
        "coverage_penalty": coverage_penalty,
        "details": details,
    }


# ============================================================
# 4. Warstwa 2 — ABM dla top-k rozwiązań (opcjonalnie)
# ============================================================

def abm_evaluate_solution(
    station_configs: List[Dict],
    hex_df: pd.DataFrame,
    daily_demand_total: int = 12000,
    traffic_multiplier: float = 1.0,
    max_minutes: int = 300,
    rng: np.random.Generator = None,
) -> Dict:
    """
    Wolna ewaluacja przez symulację ABM (Mesa).

    Używana TYLKO dla top-k rozwiązań z Frontu Pareto.
    Zwraca dict z f1, f2 (spójne z fast_evaluate_solution).
    """
    from backend.abm.model import EVSEBSSModel

    if rng is None:
        rng = np.random.default_rng()

    model = EVSEBSSModel(
        hex_df=hex_df,
        station_configs=station_configs,
        daily_demand_total=daily_demand_total,
        peak_hour=PEAK_HOUR_START,
        rng=rng,
        traffic_multiplier=traffic_multiplier,
    )

    while model.running and model.current_minute < max_minutes:
        model.step()

    # Wymuś agregację metryk stacji także w przypadku timeoutu
    # (normalnie wywoływane gdy active_drivers==0; idempotentne przy ponownym wołaniu).
    model._aggregate_final_metrics()
    metrics = model.metrics

    # CAPEX + NPV(OPEX/V2G-analitycznie) — estymacja z metryk stacji.
    station_objs = []
    daily_demand_per_hex: Dict[str, int] = {}
    for conf in station_configs:
        h3 = conf["h3_index"]
        if conf["type"] == "EVSE":
            station_objs.append(EVSEStation(h3, conf.get("slots", 4)))
        else:
            station_objs.append(BSSStation(h3, conf.get("slots", 4), conf.get("batteries", 13)))
        # Popyt dzienny z metryk stacji (customers_served / PEAK_HOUR_FRACTION,
        # bo symulacja obejmuje tylko okno szczytowe).
        st_metrics = metrics.get("station_metrics", {})
        served = 0
        for sm in st_metrics.values():
            if sm.get("h3_index") == h3:
                served = sm.get("customers_served", 0)
                break
        daily_demand_per_hex[h3] = max(1, int(served / PEAK_HOUR_FRACTION)) if served > 0 else 5

    npv = compute_npv_costs(station_objs, daily_demand_per_hex)
    capex = npv["npv_capex_pln"]
    # Baza NPV BEZ analitycznego V2G — unikamy podwójnego księgowania.
    # compute_npv_costs() liczy v2g analitycznie przez hardcoded formułę w
    # compute_daily_opex_bss. Odrzucamy tę część i zastępujemy ją wynikiem ABM.
    npv_without_v2g = npv["npv_total_pln"] + npv["npv_v2g_revenue_pln"]

    # Korekta NPV o B2G i degradację z ABM (dokładniejsza niż model analityczny)
    b2g_revenue_peak = metrics.get("total_b2g_revenue_pln", 0.0)
    # Degradacja operatorska (B2G cycling) — wyłącznie ze stacji, nie od kierowców.
    station_deg_peak = metrics.get("station_degradation_cost_pln", 0.0)

    # Anualizacja: symulacja to 1 okno szczytowe × ANNUAL_WORKING_DAYS dni roboczych.
    annual_b2g = b2g_revenue_peak * ANNUAL_WORKING_DAYS
    annual_deg = station_deg_peak * ANNUAL_WORKING_DAYS

    # Dyskontowanie
    from backend.analytics.costs import npv_annuity_factor, DISCOUNT_RATE, NPV_HORIZON_YEARS
    annuity = npv_annuity_factor(DISCOUNT_RATE, NPV_HORIZON_YEARS)
    # NPV = CAPEX + NPV(OPEX) + NPV(degradacja B2G) - NPV(przychody B2G)
    npv_total = npv_without_v2g + (annual_deg * annuity) - (annual_b2g * annuity)

    # Koszt społeczny z ABM.
    # rejected (metrics["total_rejected"]) nie jest tu potrzebne jako osobna zmienna —
    # koszt dojazdu odrzuconych kierowców jest już ujęty w rejected_drive_time.
    wait_time = metrics["total_waiting_time_min"]
    drive_time = metrics["total_driving_time_min"]
    rejected_drive_time = metrics.get("total_rejected_drive_time_min", 0.0)

    # rejected_drive_time zawiera już rzeczywisty czas dojazdu odrzuconych agentów
    # (wliczając dojazdy między stacjami z retry). Nie dodajemy dodatkowej kary.
    social_cost = (
        (wait_time * VOT_COMMUTING)
        + (drive_time * VOT_COMMUTING * 0.6)
        + (rejected_drive_time * VOT_COMMUTING * 0.6)
    )
    rejection_penalty = 0.0  # już ujęte w social_cost przez rejected_drive_time

    f1 = npv_total
    f2 = social_cost + rejection_penalty

    return {
        "f1": f1,
        "f2": f2,
        "capex": capex,
        "npv_total": npv_total,
        "annual_b2g_revenue": annual_b2g,
        "annual_degradation_cost": annual_deg,
        "social_cost": social_cost,
        "rejection_penalty": rejection_penalty,
        "abm_metrics": metrics,
    }
