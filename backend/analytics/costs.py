"""
Faza 2.1 — Modele kosztów infrastruktury EVSE & BSS.

Odpowiada za:
- Obliczanie CAPEX (budowa stanowisk EVSE, stacji BSS, stacji wielousługowych)
- Obliczanie OPEX (energia ToU, degradacja baterii, arbitraż V2G/B2G)
- Modelowanie oszczędności ze współdzielenia infrastruktury
- Profit model z arbitrażu nocnego (B2G)

Wszystkie wartości w PLN, oparte na parametrach z config.py
(pochodzących z parametry_projektu.md).
"""

import logging
from dataclasses import dataclass, field

from backend.config import (
    BSS_BATTERY_COST_PER_KWH,
    BSS_CAPEX_BASE,
    BATTERY_DEGRADATION_COST,
    CYCLING_ARBITRAGE_COST,
    DISCOUNT_RATE,
    ENERGY_PRICE_NIGHT,
    ENERGY_PRICE_OFFPEAK,
    ENERGY_PRICE_PEAK,
    ENERGY_SELL_PRICE_PEAK,
    EV_BATTERY_MEAN_KWH,
    EVSE_CAPEX_PER_SLOT,
    NPV_HORIZON_YEARS,
    SHARED_INFRASTRUCTURE_SAVINGS,
    B2G_MAX_DISCHARGE_FRACTION,
    B2G_DISCHARGE_THRESHOLD_SOC,
    EVSE_LIFETIME_YEARS,
    BSS_INFRASTRUCTURE_LIFETIME_YEARS,
    BSS_BATTERY_LIFETIME_YEARS,
)

logger = logging.getLogger(__name__)


# ============================================
# Modele stacji
# ============================================

@dataclass
class EVSEStation:
    """Stacja ładowania EVSE (DC Fast Charging)."""
    h3_index: str               # lokalizacja na siatce H3
    n_slots: int = 4            # liczba stanowisk ładowania
    power_kw: float = 70.0      # moc stanowiska [kW]

    @property
    def service_time_min(self) -> float:
        """Średni czas ładowania 20→80% baterii [min]."""
        energy_needed = EV_BATTERY_MEAN_KWH * 0.6  # 60% baterii
        return (energy_needed / self.power_kw) * 60


@dataclass
class BSSStation:
    """Stacja wymiany baterii (Battery Swapping Station)."""
    h3_index: str               # lokalizacja na siatce H3
    n_swap_slots: int = 4       # liczba stanowisk wymiany
    n_batteries: int = 13       # zapas baterii w magazynie
    battery_kwh: float = 57.0   # pojemność jednej baterii [kWh]

    # Stan baterii (będzie zarządzany dynamicznie w ABM)
    battery_soc: list = field(default_factory=list)

    def __post_init__(self):
        if not self.battery_soc:
            # Inicjalizacja: wszystkie baterie w pełni naładowane
            self.battery_soc = [1.0] * self.n_batteries

    @property
    def service_time_min(self) -> float:
        """Czas wymiany baterii [min] — stały, jeśli dostępna naładowana."""
        return 5.0

    @property
    def n_charged(self) -> int:
        """Liczba w pełni naładowanych baterii (SoC ≥ 0.8)."""
        return sum(1 for soc in self.battery_soc if soc >= 0.8)


@dataclass
class HybridStation:
    """Stacja wielousługowa (EVSE + BSS ze współdzielonym przyłączem)."""
    h3_index: str
    evse: EVSEStation
    bss: BSSStation


# ============================================
# Obliczanie CAPEX
# ============================================

def compute_capex_evse(station: EVSEStation) -> float:
    """
    Koszt budowy stacji EVSE [PLN].
    CAPEX = n_slots × koszt_per_slot
    """
    return station.n_slots * EVSE_CAPEX_PER_SLOT


def compute_capex_bss(station: BSSStation) -> float:
    """
    Koszt budowy stacji BSS [PLN].
    CAPEX = koszt_bazowy + (n_baterii × pojemność × koszt_per_kWh)
    """
    battery_cost = station.n_batteries * station.battery_kwh * BSS_BATTERY_COST_PER_KWH
    return BSS_CAPEX_BASE + battery_cost


def compute_capex_hybrid(station: HybridStation) -> float:
    """
    Koszt budowy stacji wielousługowej [PLN].
    Wspólne przyłącze = 20% oszczędności na całkowitym CAPEX.
    """
    raw_cost = compute_capex_evse(station.evse) + compute_capex_bss(station.bss)
    savings = raw_cost * SHARED_INFRASTRUCTURE_SAVINGS
    return raw_cost - savings


def compute_total_capex(stations: list) -> dict:
    """
    Oblicz łączny CAPEX dla zestawu stacji.

    Args:
        stations: Lista obiektów EVSEStation, BSSStation lub HybridStation

    Returns:
        dict z rozbiciem kosztów
    """
    total = 0.0
    evse_cost = 0.0
    bss_cost = 0.0
    hybrid_savings = 0.0

    for s in stations:
        if isinstance(s, HybridStation):
            cost = compute_capex_hybrid(s)
            evse_raw = compute_capex_evse(s.evse)
            bss_raw = compute_capex_bss(s.bss)
            hybrid_savings += (evse_raw + bss_raw) * SHARED_INFRASTRUCTURE_SAVINGS
            evse_cost += evse_raw
            bss_cost += bss_raw
            total += cost
        elif isinstance(s, EVSEStation):
            cost = compute_capex_evse(s)
            evse_cost += cost
            total += cost
        elif isinstance(s, BSSStation):
            cost = compute_capex_bss(s)
            bss_cost += cost
            total += cost

    return {
        "total_capex_pln": round(total),
        "evse_capex_pln": round(evse_cost),
        "bss_capex_pln": round(bss_cost),
        "hybrid_savings_pln": round(hybrid_savings),
        "n_stations": len(stations),
    }


# ============================================
# Obliczanie OPEX (dzienny)
# ============================================

def compute_daily_opex_evse(
    station: EVSEStation,
    daily_customers: int,
    peak_ratio: float = 0.4,
) -> dict:
    """
    Dzienny koszt operacyjny stacji EVSE [PLN/dzień].

    Model:
    - Koszt energii = suma klientów × energia_per_klient × cena_ToU
    - 40% klientów ładuje w szczycie (droższa energia)

    Args:
        station: Stacja EVSE
        daily_customers: Dzienna liczba klientów
        peak_ratio: Udział klientów w godzinach szczytu (0-1)

    Returns:
        dict z rozbiciem kosztów
    """
    energy_per_customer = EV_BATTERY_MEAN_KWH * 0.6  # 20→80%

    n_peak = int(daily_customers * peak_ratio)
    n_offpeak = daily_customers - n_peak

    energy_cost_peak = n_peak * energy_per_customer * ENERGY_PRICE_PEAK
    energy_cost_offpeak = n_offpeak * energy_per_customer * ENERGY_PRICE_OFFPEAK

    total_energy = daily_customers * energy_per_customer
    total_cost = energy_cost_peak + energy_cost_offpeak

    return {
        "energy_cost_pln": round(total_cost, 2),
        "energy_kwh": round(total_energy, 1),
        "cost_per_customer_pln": round(total_cost / max(daily_customers, 1), 2),
    }


def compute_daily_opex_bss(
    station: BSSStation,
    daily_customers: int,
) -> dict:
    """
    Dzienny koszt/zysk operacyjny stacji BSS [PLN/dzień].

    Model:
    - Koszt energii na ładowanie baterii (noc = tania taryfa)
    - Koszt degradacji baterii z cyklowania (obsługa klientów)
    - Zysk z arbitrażu B2G (oddawanie energii w szczycie)

    Parametry B2G z config.py:
    - B2G_MAX_DISCHARGE_FRACTION: max % energii baterii sprzedawanej w cyklu
    - B2G_DISCHARGE_THRESHOLD_SOC: min SoC do sprzedaży
    - Marża = ENERGY_PRICE_PEAK - ENERGY_PRICE_NIGHT - CYCLING_ARBITRAGE_COST
    """
    energy_per_swap = station.battery_kwh * 0.6  # 20→80% SoC

    # Koszty
    charging_cost = daily_customers * energy_per_swap * ENERGY_PRICE_NIGHT
    degradation_cost = daily_customers * energy_per_swap * BATTERY_DEGRADATION_COST

    # Zysk z arbitrażu B2G — spójnie z parametrami z config.py.
    # Dostępna energia do sprzedaży = n_batteries × battery_kwh × (1.0 - threshold) × max_fraction.
    # (1.0 - threshold) = zakres SoC powyżej progu, max_fraction = limit cyklowania.
    # Marża = cena SPRZEDAŻY B2G (nie zakupu!) − koszt zakupu nocą − degradacja.
    available_soc_range = 1.0 - B2G_DISCHARGE_THRESHOLD_SOC
    v2g_energy = (
        station.n_batteries
        * station.battery_kwh
        * available_soc_range
        * B2G_MAX_DISCHARGE_FRACTION
    )
    v2g_revenue = v2g_energy * (ENERGY_SELL_PRICE_PEAK - ENERGY_PRICE_NIGHT - CYCLING_ARBITRAGE_COST)

    net_cost = charging_cost + degradation_cost - v2g_revenue

    return {
        "charging_cost_pln": round(charging_cost, 2),
        "degradation_cost_pln": round(degradation_cost, 2),
        "v2g_revenue_pln": round(v2g_revenue, 2),
        "net_opex_pln": round(net_cost, 2),
        "cost_per_customer_pln": round(net_cost / max(daily_customers, 1), 2),
    }


# ============================================
# Podsumowanie kosztów per rozwiązanie
# ============================================

def compute_solution_costs(
    stations: list,
    daily_demand_per_hex: dict[str, int],
    simulation_days: int = 365,
) -> dict:
    """
    Oblicz pełne koszty (CAPEX + roczny OPEX) dla kompletnego rozwiązania.

    Args:
        stations: Lista stacji (EVSEStation, BSSStation, HybridStation)
        daily_demand_per_hex: dict {h3_index: daily_customers}
        simulation_days: Liczba dni do OPEX (domyślnie 365 = rok)

    Returns:
        dict z pełnym rozbiciem finansowym
    """
    capex = compute_total_capex(stations)

    total_opex = 0.0
    total_v2g = 0.0

    for s in stations:
        h3_idx = s.h3_index if not isinstance(s, HybridStation) else s.evse.h3_index
        demand = daily_demand_per_hex.get(h3_idx, 5)  # domyślnie 5 klientów/dzień

        if isinstance(s, EVSEStation):
            opex = compute_daily_opex_evse(s, demand)
            total_opex += opex["energy_cost_pln"] * simulation_days

        elif isinstance(s, BSSStation):
            opex = compute_daily_opex_bss(s, demand)
            total_opex += opex["net_opex_pln"] * simulation_days
            total_v2g += opex["v2g_revenue_pln"] * simulation_days

        elif isinstance(s, HybridStation):
            evse_demand = int(demand * 0.6)
            bss_demand = demand - evse_demand
            opex_evse = compute_daily_opex_evse(s.evse, evse_demand)
            opex_bss = compute_daily_opex_bss(s.bss, bss_demand)
            total_opex += (opex_evse["energy_cost_pln"] + opex_bss["net_opex_pln"]) * simulation_days
            total_v2g += opex_bss["v2g_revenue_pln"] * simulation_days

    return {
        **capex,
        "annual_opex_pln": round(total_opex),
        "annual_v2g_revenue_pln": round(total_v2g),
        "total_tco_pln": round(capex["total_capex_pln"] + total_opex),
    }


# ============================================
# NPV — Wartość Bieżąca Netto
# ============================================

def npv_annuity_factor(rate: float, years: int) -> float:
    """
    Oblicz czynnik renty dla NPV.
    
    NPV = Initial + Annual × [(1 - (1+r)^-n) / r]
    
    Zwraca wartość [(1 - (1+r)^-n) / r].
    """
    if rate <= 0:
        return float(years)
    return (1 - (1 + rate) ** (-years)) / rate


def compute_residual_value(stations: list, horizon_years: int = NPV_HORIZON_YEARS) -> float:
    """
    Oblicz wartość rezydualną (salvage value) infrastruktury po horizont latach.

    Amortyzacja liniowa: salvage = CAPEX × max(0, 1 - horizon/lifetime).

    Dla BSS CAPEX jest rozdzielone:
    - Infrastruktura (BSS_CAPEX_BASE, budynek + roboty): lifetime 20 lat
    - Baterie (n_batteries × kWh × 1300 PLN): lifetime 8 lat

    Dla EVSE: wszystko razem, lifetime 10 lat.

    Zwraca sumę wartości rezydualnej wszystkich stacji [PLN].
    Ta wartość zostanie odjęta od NPV (jako "dodatni przepływ" w roku horyzontu).
    """
    total_residual = 0.0

    for s in stations:
        if isinstance(s, EVSEStation):
            capex = compute_capex_evse(s)
            salvage_ratio = max(0.0, 1.0 - horizon_years / EVSE_LIFETIME_YEARS)
            total_residual += capex * salvage_ratio

        elif isinstance(s, BSSStation):
            # Rozdziel CAPEX BSS na infrastrukturę i baterie
            battery_cost = s.n_batteries * s.battery_kwh * BSS_BATTERY_COST_PER_KWH
            infrastructure_cost = BSS_CAPEX_BASE

            # Infrastruktura starzeje się wolniej (20 lat)
            infra_salvage_ratio = max(
                0.0, 1.0 - horizon_years / BSS_INFRASTRUCTURE_LIFETIME_YEARS
            )
            # Baterie szybciej (8 lat)
            battery_salvage_ratio = max(
                0.0, 1.0 - horizon_years / BSS_BATTERY_LIFETIME_YEARS
            )

            total_residual += (
                infrastructure_cost * infra_salvage_ratio
                + battery_cost * battery_salvage_ratio
            )

        elif isinstance(s, HybridStation):
            # Hybrid: osobno EVSE i BSS, z uwzględnieniem oszczędności ze współdzielenia
            # Oszczędności dotyczą infrastruktury, więc zmniejszają jej salvage proporcjonalnie.
            evse_capex = compute_capex_evse(s.evse)
            battery_cost = s.bss.n_batteries * s.bss.battery_kwh * BSS_BATTERY_COST_PER_KWH
            infra_cost = BSS_CAPEX_BASE

            savings_factor = 1.0 - SHARED_INFRASTRUCTURE_SAVINGS
            evse_capex *= savings_factor
            infra_cost *= savings_factor

            total_residual += (
                evse_capex * max(0.0, 1.0 - horizon_years / EVSE_LIFETIME_YEARS)
                + infra_cost * max(0.0, 1.0 - horizon_years / BSS_INFRASTRUCTURE_LIFETIME_YEARS)
                + battery_cost * max(0.0, 1.0 - horizon_years / BSS_BATTERY_LIFETIME_YEARS)
            )

    return total_residual


def compute_npv_costs(
    stations: list,
    daily_demand_per_hex: dict[str, int],
) -> dict:
    """
    Oblicz NPV kosztów inwestycji przez horyzont czasowy (domyślnie 10 lat).

    Model przepływów pieniężnych:
    - Rok 0: CAPEX (pełna kwota, negatywny przepływ)
    - Lata 1..N: OPEX (koszt) − V2G Revenue (przychód)
    - Rok N: Salvage value (wartość rezydualna, dyskontowana)

    NPV = CAPEX + NPV(OPEX) − NPV(V2G) − Discounted_Salvage

    Wartość rezydualna jest odejmowana od NPV bo to "dodatni przepływ" — zmniejsza
    efektywny koszt netto inwestycji. Odzwierciedla fakt że po horyzoncie
    infrastruktura wciąż ma wartość rynkową/księgową.
    """
    annual = compute_solution_costs(stations, daily_demand_per_hex, simulation_days=365)
    capex = annual["total_capex_pln"]
    annual_opex = annual["annual_opex_pln"]
    annual_v2g = annual["annual_v2g_revenue_pln"]

    annuity = npv_annuity_factor(DISCOUNT_RATE, NPV_HORIZON_YEARS)
    npv_opex = annual_opex * annuity
    npv_v2g = annual_v2g * annuity

    # Salvage value — wartość rezydualna w roku horyzontu, zdyskontowana do dziś.
    salvage_undiscounted = compute_residual_value(stations, NPV_HORIZON_YEARS)
    discount_factor_horizon = 1.0 / ((1.0 + DISCOUNT_RATE) ** NPV_HORIZON_YEARS)
    npv_salvage = salvage_undiscounted * discount_factor_horizon

    # NPV = CAPEX + OPEX − V2G − Salvage (salvage jest zyskiem, więc odejmujemy)
    npv_total = capex + npv_opex - npv_v2g - npv_salvage

    return {
        "npv_total_pln": round(npv_total),
        "npv_capex_pln": round(capex),
        "npv_opex_pln": round(npv_opex),
        "npv_v2g_revenue_pln": round(npv_v2g),
        "npv_salvage_value_pln": round(npv_salvage),
        "undiscounted_salvage_pln": round(salvage_undiscounted),
        "annuity_factor": round(annuity, 4),
        "horizon_years": NPV_HORIZON_YEARS,
        "annual_opex_pln": annual["annual_opex_pln"],
        "annual_v2g_revenue_pln": annual["annual_v2g_revenue_pln"],
        "payback_years": round(capex / max(annual_v2g - annual_opex, 1), 2) if annual_v2g > annual_opex else None,
    }
