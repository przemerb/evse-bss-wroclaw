"""
Agenci (kierowcy EV) w modelu Mesa — ujednolicony typ kierowcy.

Jeden typ kierowcy z VoT losowanym z rozkładu N(VOT_MEAN, VOT_STD).
Wybór stacji na podstawie uogólnionego kosztu (generalized cost):
    GC = koszt_energii + VoT × (dojazd + kolejka + obsługa)
BSS jest droższe pieniężnie (swap fee), ale szybsze — model sam to wyważy.
"""

import logging
from enum import Enum, auto

import numpy as np
from mesa import Agent

from backend.config import (
    BSS_BATTERY_READY_SOC,
    EV_BATTERY_MEAN_KWH,
    EV_CONSUMPTION_KWH_PER_100KM,
    MAX_AGENT_RETRIES,
    PATIENCE_MIN_COMFORT,
    PATIENCE_MIN_CRITICAL,
    PATIENCE_MIN_LOW,
    PATIENCE_MIN_MEDIUM,
    PATIENCE_SOC_COMFORT,
    PATIENCE_SOC_CRITICAL,
    PATIENCE_SOC_LOW,
    RENEGING_PATIENCE_RATIO,
    SOC_START_MIN,
    SOC_START_MAX,
    SOC_URGENCY_THRESHOLD,
    SOC_URGENCY_FACTOR,
    VOT_MEAN,
    VOT_STD,
)

logger = logging.getLogger(__name__)


class DriverState(Enum):
    IDLE = auto()
    DRIVING_TO_STATION = auto()
    WAITING_IN_QUEUE = auto()
    IN_SERVICE = auto()
    DRIVING_TO_DESTINATION = auto()
    FINISHED = auto()
    REJECTED = auto()


class DriverAgent(Agent):
    """
    Agent reprezentujący kierowcę EV.

    VoT losowany z N(VOT_MEAN, VOT_STD) — jeden ujednolicony typ.
    Wybór stacji minimalizuje generalized_cost = koszt pieniężny + VoT × czas.
    """

    def __init__(
        self,
        unique_id,
        model,
        origin_h3: str,
        destination_h3: str,
        target_soc: float = 0.8,
        battery_capacity_kwh: float = EV_BATTERY_MEAN_KWH,
        vot_pln_per_min: float = None,
    ):
        super().__init__(model)
        self.unique_id = unique_id
        self.current_h3 = origin_h3
        self.origin_h3 = origin_h3
        self.destination_h3 = destination_h3

        # Pojazd
        self.battery_capacity_kwh = battery_capacity_kwh
        # SoC startu losowany z U[SOC_START_MIN, SOC_START_MAX] — odzwierciedla
        # różne poziomy "pilności" kierowców (range anxiety).
        self.current_soc = float(self.model.rng.uniform(SOC_START_MIN, SOC_START_MAX))
        self.target_soc = target_soc

        # Ekonomia — VoT z jednego rozkładu (clip zabezpiecza przed ujemnym ogonem).
        if vot_pln_per_min is None:
            raw = self.model.rng.normal(VOT_MEAN, VOT_STD)
            self.vot = float(np.clip(raw, 0.1, None))
        else:
            self.vot = max(0.1, float(vot_pln_per_min))

        # Stan i tracking
        self.state = DriverState.IDLE
        self.target_station = None
        self.tried_stations: list = []
        self.max_retries = MAX_AGENT_RETRIES

        self.drive_time_remaining = 0
        self.actual_drive_time_min = 0
        self.queue_time_spent = 0
        self.service_time_remaining = 0

        # Cumulative Prospect Theory: patience threshold jako funkcja SoC.
        # Liczony RAZ na początku — kierowca ma "swój" SoC startowy, który
        # definiuje jego tolerancję (agent z SoC 10% nie zmieni nagle swojej
        # cierpliwości nawet gdy SoC spadnie dalej w kolejce).
        self.patience_min = self._compute_patience(self.current_soc)

        # Tracking przyczyny odrzucenia — do analizy (rejection breakdown)
        self._rejection_reason: str = "unknown"
        # Flaga czy agent zreneggował (opuścił kolejkę)
        self._reneged_count = 0

        # Ostateczne metryki do raportu
        self.total_trip_time_min = 0
        self.total_cost_pln = 0.0
        self.battery_degradation_cost = 0.0

    @staticmethod
    def _compute_patience(soc: float) -> float:
        """Cierpliwość kierowcy jako funkcja SoC (CPT).

        Niższy SoC → większa desperacja → dłuższa akceptowalna kolejka.
        Wartości z empirycznych badań EV charging (Nicholas 2019, Smart 2017,
        Tarar et al. 2023): 15-30 min przy komforcie, 60-180 min przy krytycznym.
        """
        if soc < PATIENCE_SOC_CRITICAL:
            return PATIENCE_MIN_CRITICAL
        if soc < PATIENCE_SOC_LOW:
            return PATIENCE_MIN_LOW
        if soc < PATIENCE_SOC_COMFORT:
            return PATIENCE_MIN_MEDIUM
        return PATIENCE_MIN_COMFORT

    def step(self):
        """Maszyna stanów dla kroku (1 minuta)."""

        if self.state == DriverState.FINISHED or self.state == DriverState.REJECTED:
            return

        self.total_trip_time_min += 1

        if self.state == DriverState.IDLE:
            self._make_decision()

        elif self.state == DriverState.DRIVING_TO_STATION:
            self.drive_time_remaining -= 1
            if self.drive_time_remaining <= 0:
                self._arrive_at_station()

        elif self.state == DriverState.WAITING_IN_QUEUE:
            self.queue_time_spent += 1

            # RENEGING (CPT): po przekroczeniu patience × ratio kierowca rozważa
            # opuszczenie kolejki. Tylko jeśli ma zasięg na alternatywną stację —
            # "lepiej czekać niż utknąć bez baterii".
            if self.queue_time_spent > self.patience_min * RENEGING_PATIENCE_RATIO:
                self._try_reneging()

        elif self.state == DriverState.IN_SERVICE:
            pass  # aktualizowany przez stację

        elif self.state == DriverState.DRIVING_TO_DESTINATION:
            self.drive_time_remaining -= 1
            if self.drive_time_remaining <= 0:
                self.state = DriverState.FINISHED

    def _find_best_station(self, exclude_stations: list = None):
        """
        Wybór optymalnej stacji na podstawie uogólnionego kosztu.

        generalized_cost = koszt_pieniężny + VoT × łączny_czas × urgency_factor

        Range Anxiety (Tarar et al. 2023):
        - Gdy SoC < SOC_URGENCY_THRESHOLD, urgency_factor > 1 → kierowca priorytetyzuje
          bliskość stacji nad cenę (panika zasięgowa).
        - Constraint fizyczny: jeśli dojazd zużyje więcej energii niż zostało → stacja
          jest nieosiągalna.

        Returns:
            (station, drive_time_min) lub (None, 0) gdy brak osiągalnej.
        """
        exclude = exclude_stations or []
        best_station = None
        best_cost = float('inf')
        best_drive_time = 0

        # Urgency factor: przy niskim SoC kierowca priorytetyzuje czas dojazdu
        urgency = SOC_URGENCY_FACTOR if self.current_soc < SOC_URGENCY_THRESHOLD else 1.0

        # Zasięg fizyczny: ile km mogę jeszcze przejechać z obecnym SoC
        remaining_energy_kwh = self.current_soc * self.battery_capacity_kwh
        max_range_km = (remaining_energy_kwh / EV_CONSUMPTION_KWH_PER_100KM) * 100

        for st_id, station in self.model.stations.items():
            if station in exclude:
                continue

            drive_time_min = self.model.get_travel_time_min(self.current_h3, station.h3_index)
            if drive_time_min == float('inf'):
                continue

            # Constraint zasięgu: czy fizycznie dojade?
            # Szacowana odległość = drive_time × avg_speed (30 km/h w mieście)
            est_distance_km = drive_time_min * 0.5  # 30 km/h = 0.5 km/min
            if est_distance_km > max_range_km * 0.9:  # 10% margines bezpieczeństwa
                continue  # nie dojade — stacja nieosiągalna

            queue_len = len(station.queue)

            if isinstance(station, self.model.EVSE_CLASS):
                energy_needed = (self.target_soc - self.current_soc) * self.battery_capacity_kwh
                est_service_min = max(5.0, (energy_needed / station.power_kw) * 60.0)
                est_queue_min = queue_len * (est_service_min / max(1, station.slots))
                energy_cost = energy_needed * self.model.EVSE_PRICE_KWH
            else:
                n_charged = sum(
                    1 for soc in station.batteries_soc if soc >= BSS_BATTERY_READY_SOC
                )
                if n_charged == 0:
                    est_service_min = 45.0
                elif n_charged < station.slots:
                    ratio_ok = n_charged / station.slots
                    est_service_min = ratio_ok * 5.0 + (1.0 - ratio_ok) * 45.0
                else:
                    est_service_min = 5.0
                est_queue_min = queue_len * (est_service_min / max(1, station.slots))
                energy_cost = (
                    self.model.BSS_SWAP_FEE
                    + (self.target_soc - self.current_soc)
                    * self.battery_capacity_kwh
                    * self.model.BSS_PRICE_KWH
                )

            # Generalized cost z urgency factor na czas dojazdu
            total_time = drive_time_min * urgency + est_queue_min + est_service_min
            generalized_cost = energy_cost + (total_time * self.vot)

            if generalized_cost < best_cost:
                best_cost = generalized_cost
                best_station = station
                best_drive_time = drive_time_min

        return best_station, best_drive_time

    def _make_decision(self):
        """Wybór optymalnej stacji (pierwsza próba, bez blacklisty)."""
        best_station, best_drive_time = self._find_best_station()

        if best_station:
            self.target_station = best_station
            self.drive_time_remaining = max(1, int(best_drive_time))
            self.actual_drive_time_min = self.drive_time_remaining
            self.state = DriverState.DRIVING_TO_STATION
        else:
            # Brak żadnej osiągalnej stacji (constraint zasięgu) → out of range
            self._rejection_reason = "out_of_range"
            self.state = DriverState.REJECTED

    def _arrive_at_station(self):
        """Próba dodania do kolejki stacji. Jeśli odrzucona — próbuje następnej (retry)."""
        self.current_h3 = self.target_station.h3_index
        success = self.target_station.add_to_queue(self)

        if success:
            self.state = DriverState.WAITING_IN_QUEUE
            self.tried_stations = []
            return

        # Odrzucono przez stację — dziedziczymy powód z add_to_queue
        # (może być: impatience / physical_capacity). Jeśli wyczerpiemy retry
        # i nadal nie ma stacji → exhausted_retries.
        self.tried_stations.append(self.target_station)

        if len(self.tried_stations) >= self.max_retries:
            self._rejection_reason = "exhausted_retries"
            self.state = DriverState.REJECTED
            return

        best_station, best_drive_time = self._find_best_station(self.tried_stations)

        if best_station is None or best_drive_time == float('inf'):
            # Nie ma już stacji w zasięgu — spatial spillover całkowity
            self._rejection_reason = "exhausted_retries"
            self.state = DriverState.REJECTED
            return

        # Jedź do następnej stacji
        self.target_station = best_station
        self.drive_time_remaining = max(1, int(best_drive_time))
        self.actual_drive_time_min += self.drive_time_remaining
        self.state = DriverState.DRIVING_TO_STATION

    def _try_reneging(self):
        """
        Reneging: po przekroczeniu patience × RENEGING_PATIENCE_RATIO kierowca
        rewaliduje czy nadal warto czekać. Jeśli jest alternatywa w zasięgu —
        opuszcza kolejkę i jedzie tam. Jeśli nie — czeka dalej (CPT: "lepiej
        czekać niż utknąć").
        """
        # Nie reneguj jeśli już wyczerpano retry (spatial spillover)
        if self._reneged_count >= self.max_retries:
            return

        # Dodaj aktualną stację do blacklisty
        if self.target_station not in self.tried_stations:
            self.tried_stations.append(self.target_station)

        # Szukaj alternatywy
        alternative, drive_time = self._find_best_station(self.tried_stations)
        if alternative is None or drive_time == float('inf'):
            # Brak alternatywy — czekaj dalej (patience już ZOSTAŁ przekroczony,
            # więc ostatecznie jeśli kolejka się nie ruszy → agent utknie do końca
            # symulacji, co jest pożądanym zachowaniem w CPT).
            return

        # Opuść aktualną kolejkę i jedź do nowej stacji
        try:
            self.target_station.queue.remove(self)
            self.target_station.reneged_customers += 1
        except ValueError:
            # Już nie ma mnie w kolejce (race condition) — ignoruj
            pass

        self._reneged_count += 1
        self.target_station = alternative
        self.drive_time_remaining = max(1, int(drive_time))
        self.actual_drive_time_min += self.drive_time_remaining
        self.queue_time_spent = 0  # reset — w nowej kolejce zaczynam od zera
        self.state = DriverState.DRIVING_TO_STATION

    def start_service(self, service_type: str, swap_time: int = 5):
        """Wołane przez stację, gdy przychodzi kolej."""
        self.state = DriverState.IN_SERVICE
        self.target_station.total_queue_time_min += self.queue_time_spent
        if service_type == "BSS":
            self.service_time_remaining = swap_time
            self.total_cost_pln = (
                self.model.BSS_SWAP_FEE
                + (self.target_soc - self.current_soc)
                * self.battery_capacity_kwh
                * self.model.BSS_PRICE_KWH
            )
            # Degradacja przy wymianie: bardzo niska (system BSS chroni baterie)
            self.battery_degradation_cost = 0.5
        else:
            self.total_cost_pln = (
                (self.target_soc - self.current_soc)
                * self.battery_capacity_kwh
                * self.model.EVSE_PRICE_KWH
            )
            # Degradacja przy szybkim ładowaniu DC
            self.battery_degradation_cost = 2.0

    def finish_service(self):
        """Wołane przez stację, gdy ładowanie/wymiana się kończy."""
        drive_to_dest = self.model.get_travel_time_min(self.current_h3, self.destination_h3)
        if drive_to_dest == float('inf'):
            self.state = DriverState.FINISHED
        else:
            self.drive_time_remaining = max(1, int(drive_to_dest))
            self.actual_drive_time_min += self.drive_time_remaining
            self.state = DriverState.DRIVING_TO_DESTINATION
