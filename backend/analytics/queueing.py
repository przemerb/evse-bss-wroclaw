"""
Faza 2.2 — Model Teorii Masowej Obsługi M/M/s i M/M/s/N.

Implementuje klasyczne wzory Erlanga C (M/M/s) i modyfikację M/M/s/N
dla systemów z ograniczoną kolejką (stacje ładowania/wymiany).

Główne metryki wyjściowe:
- P(wait > 0): prawdopodobieństwo, że klient musi czekać
- E[Wq]: oczekiwany czas w kolejce [min]
- E[W]: oczekiwany czas w systemie (kolejka + obsługa) [min]
- Lq: oczekiwana długość kolejki
- P(block): prawdopodobieństwo odrzucenia klienta (M/M/s/N)

Zgodnie z planem: Peak-Hour Logic — ewaluacja oparta na scenariuszu
szczytowym (godzina szczytu), nie na średniej dobowej.
"""

import logging
import math
from dataclasses import dataclass

from backend.config import PEAK_HOUR_FRACTION

logger = logging.getLogger(__name__)


@dataclass
class QueueMetrics:
    """Wyniki modelu kolejkowego."""
    model: str              # "M/M/s" lub "M/M/s/N"
    arrival_rate: float     # λ — intensywność napływu klientów [klient/min]
    service_rate: float     # μ — intensywność obsługi [klient/min]
    servers: int            # s — liczba stanowisk
    capacity: int | None    # N — pojemność systemu (None = nieskończona)
    utilization: float      # ρ = λ / (s × μ) — obciążenie systemu
    p_wait: float           # P(wait > 0) — Erlang C
    p_block: float          # P(odrzucenie) — tylko M/M/s/N
    expected_queue_length: float  # Lq — oczekiwana liczba klientów w kolejce
    expected_system_length: float # L — oczekiwana liczba klientów w systemie
    expected_wait_time_min: float # E[Wq] — oczekiwany czas w kolejce [min]
    expected_system_time_min: float  # E[W] — oczekiwany czas w systemie [min]
    throughput: float       # λ_eff — efektywna przepustowość (po odrzuceniach)


# ============================================
# 1. Model M/M/s (nieograniczona kolejka)
# ============================================

def erlang_c(arrival_rate: float, service_rate: float, servers: int) -> float:
    """
    Oblicz P(wait) — Erlang C probability.

    Prawdopodobieństwo, że przybywający klient musi czekać w kolejce
    (wszystkie serwery zajęte).

    Args:
        arrival_rate: λ [klient/min]
        service_rate: μ [klient/min] (per serwer)
        servers: s — liczba serwerów/stanowisk

    Returns:
        P(wait > 0) w zakresie [0, 1]
    """
    s = servers
    rho = arrival_rate / (s * service_rate)

    if rho >= 1.0:
        # System niestabilny — kolejka rośnie nieskończenie
        return 1.0

    a = arrival_rate / service_rate  # natężenie ruchu (a = λ/μ)

    # Sumuj P0 mianownik
    sum_terms = sum(a**k / math.factorial(k) for k in range(s))
    last_term = (a**s / math.factorial(s)) * (1 / (1 - rho))

    p_wait = last_term / (sum_terms + last_term)
    return p_wait


def mms_model(
    arrival_rate: float,
    service_rate: float,
    servers: int,
) -> QueueMetrics:
    """
    Model M/M/s — stacja z nieograniczoną kolejką.

    Args:
        arrival_rate: λ [klient/min] — intensywność napływu
        service_rate: μ [klient/min] — tempo obsługi jednego stanowiska
        servers: s — liczba stanowisk

    Returns:
        QueueMetrics z pełnymi wynikami
    """
    s = servers
    mu = service_rate
    lam = arrival_rate

    rho = lam / (s * mu)

    if rho >= 1.0:
        logger.warning(
            "System niestabilny: ρ=%.2f ≥ 1.0 (λ=%.3f, s=%d, μ=%.3f). "
            "Kolejka rośnie nieskończenie.",
            rho, lam, s, mu,
        )
        return QueueMetrics(
            model="M/M/s",
            arrival_rate=lam,
            service_rate=mu,
            servers=s,
            capacity=None,
            utilization=rho,
            p_wait=1.0,
            p_block=0.0,
            expected_queue_length=float("inf"),
            expected_system_length=float("inf"),
            expected_wait_time_min=float("inf"),
            expected_system_time_min=float("inf"),
            throughput=lam,
        )

    p_wait = erlang_c(lam, mu, s)

    # Oczekiwana długość kolejki
    lq = p_wait * rho / (1 - rho)

    # Oczekiwana liczba w systemie
    ls = lq + lam / mu

    # Oczekiwany czas w kolejce [min]
    wq = lq / lam if lam > 0 else 0

    # Oczekiwany czas w systemie [min]
    ws = wq + 1 / mu

    return QueueMetrics(
        model="M/M/s",
        arrival_rate=lam,
        service_rate=mu,
        servers=s,
        capacity=None,
        utilization=rho,
        p_wait=p_wait,
        p_block=0.0,
        expected_queue_length=lq,
        expected_system_length=ls,
        expected_wait_time_min=wq,
        expected_system_time_min=ws,
        throughput=lam,
    )


# ============================================
# 2. Model M/M/s/N (ograniczona kolejka)
# ============================================

def mmsn_model(
    arrival_rate: float,
    service_rate: float,
    servers: int,
    capacity: int,
) -> QueueMetrics:
    """
    Model M/M/s/N — stacja z ograniczoną pojemnością systemu.

    Klient, który przybywa gdy system jest pełny (N osób),
    zostaje odrzucony (lost customer).

    Args:
        arrival_rate: λ [klient/min]
        service_rate: μ [klient/min]
        servers: s — liczba stanowisk
        capacity: N — max. pojemność systemu (stanowiska + kolejka)

    Returns:
        QueueMetrics z p_block > 0
    """
    s = servers
    mu = service_rate
    lam = arrival_rate
    N = capacity

    a = lam / mu  # natężenie ruchu

    # Oblicz prawdopodobieństwa stanu P(n) przez normalizację
    # P(n) / P(0) dla n = 0, 1, ..., N
    p_ratios = []
    for n in range(N + 1):
        if n <= s:
            ratio = (a ** n) / math.factorial(n)
        else:
            ratio = (a ** n) / (math.factorial(s) * (s ** (n - s)))
        p_ratios.append(ratio)

    # P(0)
    p0 = 1.0 / sum(p_ratios)

    # P(n) dla każdego stanu
    p_n = [ratio * p0 for ratio in p_ratios]

    # P(block) = P(N) — prawdopodobieństwo odrzucenia
    p_block = p_n[N] if N < len(p_n) else 0.0

    # Efektywna intensywność napływu
    lam_eff = lam * (1 - p_block)

    # Obciążenie (efektywne)
    rho = lam_eff / (s * mu) if s * mu > 0 else 0

    # Oczekiwana liczba w systemie
    ls = sum(n * p_n[n] for n in range(N + 1))

    # Oczekiwana liczba w obsłudze
    # E[number being served] = Σ min(n, s) × P(n)
    in_service = sum(min(n, s) * p_n[n] for n in range(N + 1))

    # Oczekiwana długość kolejki
    lq = ls - in_service

    # Czasy (Little's Law z λ_eff)
    ws = ls / lam_eff if lam_eff > 0 else 0
    wq = lq / lam_eff if lam_eff > 0 else 0

    # P(wait) = P(n ≥ s)
    p_wait = sum(p_n[n] for n in range(s, N + 1))

    return QueueMetrics(
        model="M/M/s/N",
        arrival_rate=lam,
        service_rate=mu,
        servers=s,
        capacity=N,
        utilization=rho,
        p_wait=p_wait,
        p_block=p_block,
        expected_queue_length=max(0, lq),
        expected_system_length=max(0, ls),
        expected_wait_time_min=max(0, wq),
        expected_system_time_min=max(0, ws),
        throughput=lam_eff,
    )


# ============================================
# 3. Wrappers dla stacji EVSE i BSS
# ============================================

def evaluate_evse_queue(
    station_slots: int,
    hourly_arrivals: float,
    charge_time_min: float = 35.0,
    max_queue: int | None = None,
) -> QueueMetrics:
    """
    Ewaluacja kolejki dla stacji EVSE.

    Args:
        station_slots: Liczba stanowisk ładowania
        hourly_arrivals: Liczba klientów na godzinę (szczyt!)
        charge_time_min: Średni czas ładowania [min]
        max_queue: Max. długość kolejki (None = nieograniczona)

    Returns:
        QueueMetrics
    """
    lam = hourly_arrivals / 60  # λ [klient/min]
    mu = 1 / charge_time_min    # μ [klient/min per serwer]

    if max_queue is not None:
        capacity = station_slots + max_queue
        return mmsn_model(lam, mu, station_slots, capacity)
    else:
        return mms_model(lam, mu, station_slots)


def evaluate_bss_queue(
    station_slots: int,
    hourly_arrivals: float,
    swap_time_min: float = 5.0,
    n_charged_batteries: int = 13,
    max_queue: int | None = 10,
    n_total_batteries: int = 13,
    charging_power_kw: float = 50.0,
    battery_kwh: float = 57.0,
    peak_duration_min: float = 60.0,
) -> QueueMetrics:
    """
    Ewaluacja kolejki dla stacji BSS — model M/D/s/N z dynamiczną liczbą serwerów.

    Kluczowe różnice vs klasyczny M/M/s/N:
    1. Czas obsługi jest deterministyczny (swap ~5 min) → stosujemy korektę M/D/s
       (Lq ≈ Lq_MMs × 0.5, bo C²_s = 0 dla rozkładu deterministycznego).
    2. Wąskie gardło to min(slots, dostępne_baterie) — nie same stanowiska.
    3. Baterie wyczerpują się w szczycie (każdy swap zużywa jedną naładowaną)
       i ładują się w tle. Model liczy steady-state dostępności baterii.

    Args:
        station_slots: Liczba stanowisk wymiany (fizycznych miejsc)
        hourly_arrivals: Klienci na godzinę (szczyt!)
        swap_time_min: Czas wymiany [min] — deterministyczny
        n_charged_batteries: Liczba naładowanych baterii na początku szczytu
        max_queue: Max. długość kolejki (None = nieograniczona)
        n_total_batteries: Łączna liczba baterii w magazynie
        charging_power_kw: Moc ładowania magazynu [kW]
        battery_kwh: Pojemność jednej baterii [kWh]
        peak_duration_min: Czas trwania szczytu [min]

    Returns:
        QueueMetrics (model="M/D/s/N")
    """
    lam = hourly_arrivals / 60  # λ [klient/min]

    if lam <= 0:
        return QueueMetrics(
            model="M/D/s/N", arrival_rate=0, service_rate=1/swap_time_min,
            servers=station_slots, capacity=(station_slots + (max_queue or 10)),
            utilization=0, p_wait=0, p_block=0,
            expected_queue_length=0, expected_system_length=0,
            expected_wait_time_min=0, expected_system_time_min=swap_time_min,
            throughput=0,
        )

    # ─── Krok 1: Oblicz steady-state dostępności baterii w szczycie ───
    # Ładowanie: ile baterii per minutę wraca do puli (czas ładowania 20→80% ≈ 40 min)
    charge_time_per_battery_min = (battery_kwh * 0.6) / charging_power_kw * 60  # ~40 min
    charging_rate = n_total_batteries / charge_time_per_battery_min  # [baterii/min] max throughput

    # Konsumpcja: λ baterii/min (każdy klient zużywa jedną naładowaną)
    consumption_rate = lam

    # Steady-state: ile baterii jest średnio dostępnych w trakcie szczytu
    # Jeśli consumption > charging → baterie się wyczerpują liniowo
    net_drain_rate = max(0, consumption_rate - charging_rate)  # [baterii/min]
    # Średnia dostępność w szczycie (liniowy spadek od n_charged do min)
    avg_charged_in_peak = max(
        0,
        n_charged_batteries - net_drain_rate * peak_duration_min / 2
    )

    # ─── Krok 2: Efektywna liczba serwerów = min(slots, dostępne baterie) ───
    effective_servers = max(1, min(station_slots, int(avg_charged_in_peak)))

    # ─── Krok 3: M/M/s/N jako baza, potem korekta na M/D/s ───
    mu = 1 / swap_time_min  # μ [klient/min per serwer]

    if max_queue is not None:
        capacity = effective_servers + max_queue
    else:
        capacity = effective_servers + 20  # duża kolejka jako fallback

    # Oblicz M/M/s/N z efektywnymi serwerami
    qm_mm = mmsn_model(lam, mu, effective_servers, capacity)

    # ─── Krok 4: Korekta M/D/s (Pollaczek-Khinchine) ───
    # Dla deterministycznego czasu obsługi: Lq(M/D/s) ≈ Lq(M/M/s) × (1 + C²_s) / 2
    # C²_s = Var[S] / E[S]² = 0 dla deterministycznego → mnożnik = 0.5
    # Ale p_block i p_wait pozostają zbliżone (zależą głównie od ρ i N).
    md_correction = 0.5  # redukcja kolejki o 50% vs M/M/s

    corrected_lq = qm_mm.expected_queue_length * md_correction
    corrected_wq = corrected_lq / (lam * (1 - qm_mm.p_block)) if lam * (1 - qm_mm.p_block) > 0 else 0
    corrected_ws = corrected_wq + swap_time_min

    return QueueMetrics(
        model="M/D/s/N",
        arrival_rate=lam,
        service_rate=mu,
        servers=effective_servers,
        capacity=capacity,
        utilization=qm_mm.utilization,
        p_wait=qm_mm.p_wait,
        p_block=qm_mm.p_block,
        expected_queue_length=max(0, corrected_lq),
        expected_system_length=max(0, corrected_lq + qm_mm.throughput / mu),
        expected_wait_time_min=max(0, corrected_wq),
        expected_system_time_min=max(0, corrected_ws),
        throughput=qm_mm.throughput,
    )


# ============================================
# 4. Peak-Hour Logic — szybka ewaluacja
# ============================================

def evaluate_peak_scenario(
    station_slots: int,
    station_type: str,
    daily_demand: int,
    peak_hour_fraction: float = PEAK_HOUR_FRACTION,
    **kwargs,
) -> QueueMetrics:
    """
    Szybka ewaluacja kolejki w scenariuszu szczytowym.

    Peak-Hour Logic: zakłada, że 15% dziennego popytu koncentruje
    się w jednej godzinie szczytu (pessimistic, ale realistyczne
    dla ruchu dojazdowego).

    Args:
        station_slots: Liczba stanowisk
        station_type: "EVSE" lub "BSS"
        daily_demand: Dzienny popyt (klienci/dzień)
        peak_hour_fraction: Udział popytu w godzinie szczytowej (domyślnie 15%)
        **kwargs: Dodatkowe argumenty przekazywane do evaluate_*_queue

    Returns:
        QueueMetrics dla scenariusza szczytowego
    """
    peak_arrivals = daily_demand * peak_hour_fraction

    if station_type.upper() == "EVSE":
        return evaluate_evse_queue(station_slots, peak_arrivals, **kwargs)
    elif station_type.upper() == "BSS":
        return evaluate_bss_queue(station_slots, peak_arrivals, **kwargs)
    else:
        raise ValueError(f"Nieznany typ stacji: {station_type}")
