"""
Stacje ładowania (EVSE) i wymiany baterii (BSS) w modelu agentowym (Mesa).

Zmiany vs poprzednia wersja:
- BSS posiada logikę B2G (Battery-to-Grid): w godzinach szczytu sprzedaje nadwyżkę
  energii z magazynu do sieci, zarabiając na arbitrażu cenowym.
- Śledzenie przychodów z B2G i kosztów degradacji baterii.
"""

import logging
from collections import deque
from mesa import Agent

from backend.config import (
    B2G_PEAK_HOURS,
    B2G_DISCHARGE_THRESHOLD_SOC,
    B2G_MAX_DISCHARGE_FRACTION,
    BALKING_PROB_CAP,
    BALKING_RATIO_SLOPE,
    BSS_B2G_INVERTER_KW,
    BSS_BATTERY_READY_SOC,
    BSS_CYCLE_DEGRADATION_COST_PER_KWH,
    BSS_DEFAULT_BATTERY_KWH,
    BSS_STORAGE_CHARGING_KW,
    CC_CV_POWER_RATIO,
    CC_CV_THRESHOLD_SOC,
    ENERGY_PRICE_NIGHT,
    ENERGY_SELL_PRICE_OFFPEAK,
    ENERGY_SELL_PRICE_PEAK,
    EVSE_DEFAULT_POWER_KW,
    HARD_QUEUE_MULTIPLIER,
    MAX_QUEUE_MULTIPLIER,
)

logger = logging.getLogger(__name__)


class BaseStationAgent(Agent):
    """Bazowa klasa dla stacji ładowania/wymiany."""

    def __init__(self, unique_id, model, h3_index: str, slots: int):
        super().__init__(model)
        self.unique_id = unique_id
        self.h3_index = h3_index
        self.slots = slots

        # Stan systemu
        self.in_service = []      # agenci aktualnie obsługiwani
        self.queue = deque()      # kolejka oczekujących (FIFO)

        # Statystyki
        self.total_customers_served = 0
        self.total_queue_time_min = 0.0
        self.rejected_customers = 0
        # Bounded rationality: ilu agentów wybalkowało (nie dołączyło) i ilu
        # zreneggowało (opuściło kolejkę po zbyt długim czekaniu).
        self.balked_customers = 0
        self.reneged_customers = 0

        # Limit kolejki — soft (podatny na balking) i hard (fizyczna pojemność parkingu).
        # Soft limit używany do estymacji czasu oczekiwania przez agenta.
        self.max_queue_length = slots * MAX_QUEUE_MULTIPLIER
        # Hard cap — nawet kierowca zdesperowany nie zmieści się na parkingu.
        self.hard_queue_limit = slots * HARD_QUEUE_MULTIPLIER

    def _estimate_service_time_min(self, driver) -> float:
        """Estymacja czasu obsługi klienta dla potrzeb balkingu.

        Przybliżenie — dokładne modele są w DriverAgent._find_best_station.
        Tutaj potrzebujemy tylko szybkiego oszacowania: ile minut *średnio*
        zajmuje obsłużenie jednego klienta na tym typie stacji.
        Domyślnie 20 min (EVSE fast charging) — overrides w subklasach.
        """
        return 20.0

    def add_to_queue(self, driver) -> bool:
        """
        Dołączenie do kolejki z soft balkingiem (Cumulative Prospect Theory).

        Logika (zgodnie z Wang et al. 2020, Tarar et al. 2023):
        1. Jeśli kolejka przekracza HARD CAP (fizyczna pojemność parkingu) → odrzuć.
        2. Oszacuj czas oczekiwania (queue_len × service_time / slots).
        3. Jeśli est_wait > driver.patience_min → balking probabilistyczny,
           prawdopodobieństwo rośnie liniowo z ratio = est_wait / patience.
        4. W przeciwnym razie — dołącz do kolejki.

        Kluczowa różnica vs M/M/s/N: kierowca z krytycznym SoC (patience=180 min)
        nie wybalkuje nawet przy długiej kolejce — zostaje i czeka.
        """
        queue_len = len(self.queue)

        # 1. Hard cap — fizyczna pojemność parkingu (awaryjna bariera)
        if queue_len >= self.hard_queue_limit:
            driver._rejection_reason = "physical_capacity"
            self.rejected_customers += 1
            return False

        # 2. Oszacuj czas oczekiwania
        est_service_time = self._estimate_service_time_min(driver)
        est_wait_min = queue_len * (est_service_time / max(1, self.slots))

        # 3. Soft balking — probabilistycznie, bazując na patience
        # Defensywny getattr: MagicMock w testach może mieć atrybut patience_min
        # który nie jest liczbą — wtedy używamy komfortowego defaulta 30 min.
        patience_raw = getattr(driver, "patience_min", 30.0)
        try:
            patience = float(patience_raw)
        except (TypeError, ValueError):
            patience = 30.0
        if est_wait_min > patience:
            ratio = est_wait_min / max(1.0, patience)
            # Liniowy wzrost prawdopodobieństwa: ratio=1 → 0%, ratio=3 → 100%
            balking_prob = min(BALKING_PROB_CAP, (ratio - 1.0) * BALKING_RATIO_SLOPE)
            if self.model.rng.random() < balking_prob:
                driver._rejection_reason = "impatience"
                self.balked_customers += 1
                self.rejected_customers += 1
                return False

        # 4. Dołącz do kolejki
        self.queue.append(driver)
        return True


class EVSEStationAgent(BaseStationAgent):
    """Stacja szybkiego ładowania (DC Fast Charging)."""

    def __init__(
        self, unique_id, model, h3_index: str, slots: int,
        power_kw: float = EVSE_DEFAULT_POWER_KW,
    ):
        super().__init__(unique_id, model, h3_index, slots)
        self.power_kw = power_kw
        self.total_energy_dispensed_kwh = 0.0

    def _estimate_service_time_min(self, driver) -> float:
        """EVSE: czas ładowania = energia_potrzebna / moc.

        Typowo 15-30 min dla ładowania 20-80% przy 70 kW.
        Defensywny — akceptuje drivery bez pełnych atrybutów (np. w testach
        z MagicMock). Wtedy używa sensownego defaultu.
        """
        try:
            soc_delta = float(driver.target_soc) - float(driver.current_soc)
            capacity = float(driver.battery_capacity_kwh)
            energy_needed = max(5.0, soc_delta * capacity)
            return max(5.0, (energy_needed / self.power_kw) * 60.0)
        except (AttributeError, TypeError):
            return 20.0  # default: typowa sesja ładowania

    def step(self):
        """Krok symulacji (1 minuta)."""

        # 1. Ładowanie pojazdów aktualnie obsługiwanych.
        # Krzywa CC-CV: powyżej CC_CV_THRESHOLD_SOC moc spada do CC_CV_POWER_RATIO × nominalna.
        for driver in list(self.in_service):
            if driver.current_soc > CC_CV_THRESHOLD_SOC:
                effective_power = self.power_kw * CC_CV_POWER_RATIO
            else:
                effective_power = self.power_kw

            energy_delivered = (effective_power / 60.0)
            soc_increase = energy_delivered / driver.battery_capacity_kwh
            driver.current_soc += soc_increase
            self.total_energy_dispensed_kwh += energy_delivered

            if driver.current_soc >= driver.target_soc:
                driver.current_soc = min(1.0, driver.current_soc)
                self.in_service.remove(driver)
                driver.finish_service()
                self.total_customers_served += 1

        # 2. Przenoszenie agentów z kolejki na stanowiska
        while len(self.in_service) < self.slots and self.queue:
            driver = self.queue.popleft()
            self.in_service.append(driver)
            driver.start_service("EVSE")


class BSSStationAgent(BaseStationAgent):
    """Stacja wymiany baterii (Battery Swapping Station) z B2G."""

    def __init__(
        self, unique_id, model, h3_index: str, slots: int,
        n_batteries: int, battery_kwh: float = BSS_DEFAULT_BATTERY_KWH,
    ):
        super().__init__(unique_id, model, h3_index, slots)
        self.n_batteries = n_batteries
        self.battery_kwh = battery_kwh

        # Stan każdej baterii z osobna (1.0 = 100%)
        self.batteries_soc = [1.0] * n_batteries

        # Ładowanie magazynu (z configa — realistyczna moc ładowarki zbiorczej).
        self.charging_power_kw = BSS_STORAGE_CHARGING_KW
        self.total_energy_dispensed_kwh = 0.0
        self.total_storage_charging_kwh = 0.0

        # B2G / Arbitraż
        self.b2g_energy_sold_kwh = 0.0
        self.b2g_revenue_pln = 0.0
        self.total_degradation_cost_pln = 0.0
        # Całkowity limit sprzedaży B2G w cyklu (max % pojemności magazynu)
        self._b2g_quota_remaining = self.n_batteries * self.battery_kwh * B2G_MAX_DISCHARGE_FRACTION

    def _estimate_service_time_min(self, driver) -> float:
        """BSS: swap = 5 min, ale gdy brak naładowanych baterii → czekanie na ładowanie.

        Używa aktualnego stanu baterii dla realistycznej estymacji —
        klient widzi ile baterii jest gotowych.
        """
        n_charged = sum(1 for soc in self.batteries_soc if soc >= BSS_BATTERY_READY_SOC)
        if n_charged >= self.slots:
            return 5.0  # optymalne: wszystkie baterie gotowe
        if n_charged == 0:
            return 45.0  # brak gotowych — trzeba czekać na naładowanie
        # Mieszane: niektóre baterie gotowe, inne nie
        ratio = n_charged / max(1, self.slots)
        return ratio * 5.0 + (1.0 - ratio) * 45.0

    def _is_peak_hour(self) -> bool:
        """Sprawdź czy obecna godzina to szczyt (peak)."""
        h = self.model.current_hour
        return any(start <= h < end for start, end in zip(B2G_PEAK_HOURS[::2], B2G_PEAK_HOURS[1::2]))

    def _get_sell_price(self) -> float:
        return ENERGY_SELL_PRICE_PEAK if self._is_peak_hour() else ENERGY_SELL_PRICE_OFFPEAK

    def step(self):
        """Krok symulacji (1 minuta) — z logiką B2G."""

        # 1. B2G: sprzedaż energii do sieci (przed obsługą klientów, aby zachować zapas).
        # Jeden inwerter o mocy BSS_B2G_INVERTER_KW [kW] współdzielony przez wszystkie
        # baterie — nie możemy sprzedać więcej energii na minutę niż inverter przepuści.
        # Dynamiczna decyzja: B2G realizowane TYLKO gdy marża > koszt degradacji.
        if self._is_peak_hour() and self._b2g_quota_remaining > 0:
            sell_price = self._get_sell_price()
            # Sprawdź opłacalność: marża musi pokryć koszt degradacji
            # (zgodnie z Tarar et al. 2023 — B2G opłaca się tylko przy płytkich cyklach)
            net_margin = sell_price - ENERGY_PRICE_NIGHT - BSS_CYCLE_DEGRADATION_COST_PER_KWH
            if net_margin <= 0:
                pass  # B2G nieopłacalne przy obecnych cenach — nie sprzedajemy
            else:
                # Budżet mocy na tę minutę (1/60h × kW = kWh/min).
                power_budget_kwh = BSS_B2G_INVERTER_KW / 60.0

                for i in range(len(self.batteries_soc)):
                    if power_budget_kwh <= 0 or self._b2g_quota_remaining <= 0:
                        break
                    if self.batteries_soc[i] <= B2G_DISCHARGE_THRESHOLD_SOC:
                        continue
                    available = (self.batteries_soc[i] - B2G_DISCHARGE_THRESHOLD_SOC) * self.battery_kwh
                    sold = min(power_budget_kwh, available, self._b2g_quota_remaining)
                    if sold <= 0:
                        continue
                    self.batteries_soc[i] -= sold / self.battery_kwh
                    self.b2g_energy_sold_kwh += sold
                    self.b2g_revenue_pln += sold * net_margin  # revenue = marża netto (po degradacji)
                    self._b2g_quota_remaining -= sold
                    power_budget_kwh -= sold
                    # Koszt degradacji od cyklowania (księgowany osobno dla NPV)
                    deg_cost = sold * BSS_CYCLE_DEGRADATION_COST_PER_KWH
                    self.total_degradation_cost_pln += deg_cost

        # 2. Ładowanie baterii w magazynie (noc = tania energia, ale symulujemy ciągle)
        energy_per_min = self.charging_power_kw / 60.0
        soc_increase = energy_per_min / self.battery_kwh

        for i in range(len(self.batteries_soc)):
            if self.batteries_soc[i] < 1.0:
                self.batteries_soc[i] = min(1.0, self.batteries_soc[i] + soc_increase)
                self.total_storage_charging_kwh += energy_per_min

        # 3. Obsługa trwających wymian
        for driver in list(self.in_service):
            driver.service_time_remaining -= 1
            if driver.service_time_remaining <= 0:
                self.in_service.remove(driver)
                driver.finish_service()
                self.total_customers_served += 1

        # 4. Rozpoczęcie nowych wymian
        while len(self.in_service) < self.slots and self.queue:
            charged_idx = next(
                (i for i, soc in enumerate(self.batteries_soc)
                 if soc >= BSS_BATTERY_READY_SOC),
                None,
            )

            if charged_idx is not None:
                driver = self.queue.popleft()
                depleted_soc = driver.current_soc
                driver.current_soc = self.batteries_soc[charged_idx]
                self.batteries_soc[charged_idx] = depleted_soc

                self.in_service.append(driver)
                driver.start_service("BSS", swap_time=5)
            else:
                break
