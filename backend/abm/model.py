"""
Silnik symulacji agentowej (ABM) w Mesa — z celami podróży i B2G.

Jeden ujednolicony typ kierowcy (VoT ~ N(VOT_MEAN, VOT_STD)).
Agenci mają origin_h3 (skąd) i destination_h3 (dokąd).
Po obsłudze na stacji agent jedzie do destination.
BSS śledzą przychody B2G i koszty degradacji.
Metryki obejmują cały łańcuch podróży.
"""

import logging
from typing import Dict, List

import numpy as np
import pandas as pd
from mesa import Model

from backend.abm.agents import DriverAgent, DriverState
from backend.abm.stations import BSSStationAgent, EVSEStationAgent
from backend.geo.od_matrix import get_travel_time, load_od_matrix
from backend.geo.poi_loader import build_attractor_map
from backend.config import (
    PEAK_HOUR_FRACTION,
    PEAK_DURATION_MINUTES,
    EVSE_RETAIL_PRICE_KWH,
    BSS_RETAIL_PRICE_KWH,
    BSS_SWAP_FEE_PLN,
)

logger = logging.getLogger(__name__)


class EVSEBSSModel(Model):
    """
    Model hybrydowego ekosystemu EVSE i BSS we Wrocławiu.
    1 krok symulacji (tick) = 1 minuta.
    """

    EVSE_CLASS = EVSEStationAgent
    BSS_CLASS = BSSStationAgent

    # Parametry ekonomiczne — SINGLE SOURCE OF TRUTH: backend/config.py.
    # Atrybuty klasowe są utrzymane tylko dla wstecznej zgodności z kodem,
    # który odwołuje się do self.model.EVSE_PRICE_KWH (DriverAgent itp.).
    EVSE_PRICE_KWH = EVSE_RETAIL_PRICE_KWH
    BSS_PRICE_KWH = BSS_RETAIL_PRICE_KWH
    BSS_SWAP_FEE = BSS_SWAP_FEE_PLN

    def __init__(
        self,
        hex_df: pd.DataFrame,
        station_configs: List[Dict],
        daily_demand_total: int = 10000,
        peak_hour: float = 17.0,
        rng: np.random.Generator = None,
        traffic_multiplier: float = 1.0,
        use_poi_attractors: bool = True,
    ):
        super().__init__()

        self.rng = rng if rng is not None else np.random.default_rng()
        self.traffic_multiplier = traffic_multiplier

        self.abm_agents = []
        self.running = True
        self.current_minute = 0
        self.current_hour = peak_hour

        self.hex_df = hex_df
        self.h3_to_node = dict(zip(hex_df["h3_index"], hex_df["graph_node_id"]))
        self.h3_hexagons = list(hex_df["h3_index"].values)

        # Prawdopodobieństwo origin (bazuje na populacji)
        pops = hex_df["population"].fillna(0).values
        total_pop = np.sum(pops)
        if total_pop > 0:
            self.h3_origin_probs = pops / total_pop
        else:
            self.h3_origin_probs = np.ones(len(pops)) / len(pops)

        # Prawdopodobieństwo destination (bazuje na attractor_score z POI)
        if use_poi_attractors and "attractor_score" not in hex_df.columns:
            hex_df = build_attractor_map(hex_df)
        if "attractor_score" in hex_df.columns:
            scores = hex_df["attractor_score"].fillna(0).values
            total_score = np.sum(scores)
            if total_score > 0:
                self.h3_dest_probs = scores / total_score
            else:
                self.h3_dest_probs = self.h3_origin_probs.copy()
        else:
            self.h3_dest_probs = self.h3_origin_probs.copy()

        # Okno szczytowe w ABM:
        # PEAK_HOUR_FRACTION [1/h] definiuje intensywność przyjazdów w godzinie szczytu
        # (spójnie z evaluate_peak_scenario w Warstwie 1 — 1h bazowa).
        # Rozciągamy to na PEAK_DURATION_MINUTES minut spawnowania tak, aby
        # łączna intensywność była identyczna jak w modelu M/M/s/N:
        #     λ [klient/min] = daily_demand * PEAK_HOUR_FRACTION / 60
        # (niezależnie od długości okna).
        self.peak_duration_minutes = int(PEAK_DURATION_MINUTES)
        self.arrivals_per_hour = daily_demand_total * PEAK_HOUR_FRACTION
        self.demand_per_minute = self.arrivals_per_hour / 60.0
        # Dla raportu końcowego (oczekiwana liczba spawnowanych agentów)
        self.peak_demand = int(round(self.demand_per_minute * self.peak_duration_minutes))

        # Ładowanie macierzy O-D (z walidacją spójności z siatką H3).
        # Walidacja zapobiega używaniu stale cache'u — gdy siatka H3 została
        # zregenerowana po zbudowaniu macierzy, mnóstwo agentów dostaje
        # travel_time=inf i masowo jest odrzucanych jako out_of_range.
        cached = load_od_matrix(hex_df=hex_df)

        if cached is None:
            raise RuntimeError(
                "Brak zcachowanej macierzy O-D lub cache niespójny z siatką H3! "
                "Zregeneruj: python -m scripts.rebuild_od_matrix"
            )
        self.time_matrix, _, self.node_index = cached

        # Inicjalizacja stacji
        self.stations = {}
        self._init_stations(station_configs)

        # Metryki globalne
        self.metrics = {
            "total_drivers_spawned": 0,
            "total_finished": 0,
            "total_rejected": 0,
            "total_waiting_time_min": 0.0,
            "total_driving_time_min": 0.0,
            "total_energy_delivered_kwh": 0.0,
            "total_b2g_revenue_pln": 0.0,
            "total_b2g_energy_kwh": 0.0,
            # Degradacja operatora (BSS B2G cycling) — koszt dla operatora stacji.
            "station_degradation_cost_pln": 0.0,
            # Degradacja pojazdu kierowcy (EVSE DC fast / BSS swap) — koszt zewnętrzny.
            "vehicle_degradation_cost_pln": 0.0,
            # Zachowane dla kompatybilności (agreguje station + vehicle)
            "total_degradation_cost_pln": 0.0,
            "total_rejected_drive_time_min": 0.0,
            # Indywidualne czasy per agent (do histogramów UX)
            "all_wait_times_min": [],
            "all_drive_times_min": [],
            "all_total_trip_times_min": [],
            "station_metrics": {},
            # Bounded rationality / CPT: breakdown przyczyn odrzucenia.
            # impatience          = balking (za długo w kolejce przy komfortowym SoC)
            # physical_capacity   = hard cap parkingu wyczerpany
            # out_of_range        = SoC za niski żeby dojechać do jakiejkolwiek stacji
            # exhausted_retries   = spatial spillover (3 stacje pod rząd odmówiły)
            "rejection_breakdown": {
                "impatience": 0,
                "physical_capacity": 0,
                "out_of_range": 0,
                "exhausted_retries": 0,
                "unknown": 0,
            },
            # Zliczenie reneggingu (opuszczenia kolejki w poszukiwaniu alternatywy)
            "total_reneged": 0,
        }

    def _init_stations(self, configs: List[Dict]):
        """Tworzy agentów-stacje na podstawie konfiguracji."""
        agent_id = 0
        for conf in configs:
            h3_idx = conf["h3_index"]
            st_type = conf["type"]

            if st_type == "EVSE":
                st = EVSEStationAgent(
                    agent_id, self, h3_idx,
                    slots=conf.get("slots", 4)
                )
            elif st_type == "BSS":
                st = BSSStationAgent(
                    agent_id, self, h3_idx,
                    slots=conf.get("slots", 4),
                    n_batteries=conf.get("batteries", 13)
                )
            else:
                continue

            self.abm_agents.append(st)
            self.stations[agent_id] = st
            agent_id += 1

        logger.info("Zainicjalizowano %d stacji na planszy.", len(self.stations))

    def get_travel_time_min(self, origin_h3: str, dest_h3: str) -> float:
        """Odpytuje macierz O-D o czas przejazdu w minutach.

        Uwzględnia traffic_multiplier przekazany do modelu (spójnie z Warstwą 1).
        """
        src_node = self.h3_to_node.get(origin_h3)
        dst_node = self.h3_to_node.get(dest_h3)

        if src_node is None or dst_node is None:
            return float('inf')

        time_s = get_travel_time(
            src_node, dst_node,
            hour=self.current_hour,
            node_index=self.node_index,
            time_matrix=self.time_matrix
        )
        return (time_s / 60.0) * self.traffic_multiplier

    def step(self):
        """Krok symulacji = 1 minuta macro-ruchu."""
        self.current_minute += 1
        self.current_hour = (self.current_hour + 1 / 60.0) % 24

        # 1. Generowanie nowych agentów-kierowców (Poisson)
        if self.current_minute <= self.peak_duration_minutes:
            spawns = self.rng.poisson(self.demand_per_minute)
            for _ in range(spawns):
                origin = self.rng.choice(self.h3_hexagons, p=self.h3_origin_probs)
                destination = self.rng.choice(self.h3_hexagons, p=self.h3_dest_probs)

                # Unikaj origin == destination (ważne dla rozkładów z dominantą,
                # gdzie jedno wylosowanie może trafić ten sam heksagon kilkakrotnie).
                max_tries = 5
                tries = 0
                while destination == origin and tries < max_tries:
                    destination = self.rng.choice(self.h3_hexagons, p=self.h3_dest_probs)
                    tries += 1
                if destination == origin:
                    # Gdy po kilku próbach wciąż ten sam hex, pomiń tego agenta
                    # zamiast generować artefakt (podróż zero-kilometrową).
                    continue

                driver = DriverAgent(
                    unique_id=f"D_{self.metrics['total_drivers_spawned']}",
                    model=self,
                    origin_h3=origin,
                    destination_h3=destination,
                    battery_capacity_kwh=np.clip(self.rng.normal(57.0, 10.0), 30, 100),
                )
                self.abm_agents.append(driver)
                self.metrics["total_drivers_spawned"] += 1

        # 2. Wykonaj akcje wszystkich agentów w losowej kolejności.
        # Używamy self.rng (a nie globalnego random), żeby symulacja była
        # reprodukowalna dla danego seeda przekazanego do modelu.
        self.rng.shuffle(self.abm_agents)
        for agent in self.abm_agents:
            agent.step()

        # 3. Zbieranie metryk i usuwanie zakończonych agentów
        to_remove = []
        for agent in self.abm_agents:
            if isinstance(agent, DriverAgent):
                if agent.state == DriverState.FINISHED:
                    self.metrics["total_finished"] += 1
                    self.metrics["total_waiting_time_min"] += agent.queue_time_spent
                    self.metrics["total_driving_time_min"] += agent.actual_drive_time_min
                    self.metrics["vehicle_degradation_cost_pln"] += agent.battery_degradation_cost
                    # Indywidualne metryki dla histogramów
                    self.metrics["all_wait_times_min"].append(float(agent.queue_time_spent))
                    self.metrics["all_drive_times_min"].append(float(agent.actual_drive_time_min))
                    self.metrics["all_total_trip_times_min"].append(float(agent.total_trip_time_min))
                    # Zlicz reneging również dla agentów którzy ostatecznie dojechali
                    self.metrics["total_reneged"] += getattr(agent, "_reneged_count", 0)
                    to_remove.append(agent)
                elif agent.state == DriverState.REJECTED:
                    self.metrics["total_rejected"] += 1
                    self.metrics["total_rejected_drive_time_min"] += agent.actual_drive_time_min
                    # Zapisz przyczynę odrzucenia do breakdownu (CPT / bounded rationality)
                    reason = getattr(agent, "_rejection_reason", "unknown")
                    if reason not in self.metrics["rejection_breakdown"]:
                        reason = "unknown"
                    self.metrics["rejection_breakdown"][reason] += 1
                    # Zlicz reneging
                    self.metrics["total_reneged"] += getattr(agent, "_reneged_count", 0)
                    to_remove.append(agent)

        for agent in to_remove:
            self.abm_agents.remove(agent)

        # 4. Zatrzymanie symulacji
        active_drivers = sum(1 for a in self.abm_agents if isinstance(a, DriverAgent))
        if self.current_minute > self.peak_duration_minutes and active_drivers == 0:
            self.running = False
            self._aggregate_final_metrics()

    def _aggregate_final_metrics(self):
        """Podsumowanie po zakończeniu symulacji (idempotentne — można wołać wielokrotnie)."""
        # Reset, aby uniknąć podwójnego sumowania przy wielokrotnym wywołaniu
        self.metrics["station_metrics"] = {}
        self.metrics["total_energy_delivered_kwh"] = 0.0
        self.metrics["total_b2g_revenue_pln"] = 0.0
        self.metrics["total_b2g_energy_kwh"] = 0.0
        # Uwaga: total_degradation_cost_pln (z kierowców) akumulowane jest w step();
        # tutaj dodajemy tylko część pochodzącą ze stacji (B2G cycling).
        station_degradation_total = 0.0

        for st_id, st in self.stations.items():
            self.metrics["total_energy_delivered_kwh"] += st.total_energy_dispensed_kwh

            sm = {
                "h3_index": st.h3_index,
                "type": "EVSE" if isinstance(st, EVSEStationAgent) else "BSS",
                "slots": st.slots,
                "customers_served": st.total_customers_served,
                "customers_rejected": st.rejected_customers,
                "total_queue_time_min": round(st.total_queue_time_min, 1),
                "energy_dispensed_kwh": round(st.total_energy_dispensed_kwh, 1),
            }

            if isinstance(st, BSSStationAgent):
                sm["b2g_revenue_pln"] = round(st.b2g_revenue_pln, 2)
                sm["b2g_energy_kwh"] = round(st.b2g_energy_sold_kwh, 2)
                sm["degradation_cost_pln"] = round(st.total_degradation_cost_pln, 2)
                self.metrics["total_b2g_revenue_pln"] += st.b2g_revenue_pln
                self.metrics["total_b2g_energy_kwh"] += st.b2g_energy_sold_kwh
                station_degradation_total += st.total_degradation_cost_pln

            self.metrics["station_metrics"][st_id] = sm

        # Zachowaj rozdział degradacji operatorskiej (stacje) vs kierowcy (pojazdy)
        self.metrics["station_degradation_cost_pln"] = station_degradation_total
        self.metrics["total_degradation_cost_pln"] = (
            station_degradation_total + self.metrics["vehicle_degradation_cost_pln"]
        )

        logger.info("=" * 40)
        logger.info("SYMULACJA ABM ZAKOŃCZONA")
        logger.info("Czas trwania symulacji: %d min", self.current_minute)
        logger.info("Wygenerowanych agentów: %d",
                    self.metrics["total_drivers_spawned"])
        logger.info("Obsłużonych pomyślnie: %d", self.metrics["total_finished"])
        logger.info("Odrzuconych (balking): %d", self.metrics["total_rejected"])
        rb = self.metrics.get("rejection_breakdown", {})
        if self.metrics["total_rejected"] > 0 and rb:
            logger.info(
                "  breakdown: impatience=%d, physical=%d, out_of_range=%d, exhausted=%d",
                rb.get("impatience", 0),
                rb.get("physical_capacity", 0),
                rb.get("out_of_range", 0),
                rb.get("exhausted_retries", 0),
            )
        if self.metrics.get("total_reneged", 0) > 0:
            logger.info("Reneged (opuścili kolejkę): %d", self.metrics["total_reneged"])
        logger.info("Przychód B2G: %.2f PLN | Energia B2G: %.2f kWh",
                    self.metrics["total_b2g_revenue_pln"],
                    self.metrics["total_b2g_energy_kwh"])
        logger.info("Koszt degradacji baterii: %.2f PLN",
                    self.metrics["total_degradation_cost_pln"])

        if self.metrics["total_finished"] > 0:
            avg_wait = self.metrics["total_waiting_time_min"] / self.metrics["total_finished"]
            avg_drive = self.metrics["total_driving_time_min"] / self.metrics["total_finished"]
            logger.info("Średni czas oczekiwania: %.1f min", avg_wait)
            logger.info("Średni czas dojazdu: %.1f min", avg_drive)

        logger.info("=" * 40)
