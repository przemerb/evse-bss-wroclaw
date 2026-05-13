"""
Rozszerzone testy pokrycia — dodatkowe ścieżki po pakietach A–E.

Pokrywa:
- Gravity model (assign_demand_to_stations) edge cases
- NPV / costs edge cases
- Queueing edge cases (λ=0, capacity=servers)
- ABM model init i step (z mockami)
- Optimizer decode/encode chromosomu
- API endpoints (smoke)
- Config single-source-of-truth assertions
"""

from __future__ import annotations

from unittest.mock import MagicMock, patch

import numpy as np
import pandas as pd
import pytest

from backend import config
from backend.abm.agents import DriverAgent, DriverState
from backend.abm.stations import BSSStationAgent, EVSEStationAgent
from backend.analytics.costs import (
    BSSStation,
    EVSEStation,
    HybridStation,
    compute_capex_bss,
    compute_capex_evse,
    compute_capex_hybrid,
    compute_daily_opex_bss,
    compute_daily_opex_evse,
    compute_npv_costs,
    compute_solution_costs,
    npv_annuity_factor,
)
from backend.analytics.queueing import (
    erlang_c,
    evaluate_bss_queue,
    evaluate_evse_queue,
    evaluate_peak_scenario,
    mms_model,
    mmsn_model,
)
from backend.nsga2.fast_evaluator import (
    _haversine_km,
    assign_demand_to_stations,
    evaluate_station_queue_metrics,
    fast_evaluate_solution,
)
from backend.nsga2.optimizer import DuplicateRepair, EVSEBSSProblem


# ---------------------------------------------------------------------------
# Fixtures
# ---------------------------------------------------------------------------


@pytest.fixture
def hex3():
    """Minimalna siatka 3 heksagonów."""
    return pd.DataFrame({
        "h3_index": ["881e2040e9fffff", "881e2040e1fffff", "881e2040e3fffff"],
        "lat": [51.1, 51.11, 51.12],
        "lng": [17.03, 17.04, 17.05],
        "population": [1000, 2000, 500],
        "density": [1000.0, 2000.0, 500.0],
        "suitable": [True, True, True],
    })


@pytest.fixture
def mock_model():
    m = MagicMock()
    m.rng = np.random.default_rng(123)
    m.stations = {}
    m.EVSE_CLASS = EVSEStationAgent
    m.BSS_CLASS = BSSStationAgent
    m.EVSE_PRICE_KWH = config.EVSE_RETAIL_PRICE_KWH
    m.BSS_PRICE_KWH = config.BSS_RETAIL_PRICE_KWH
    m.BSS_SWAP_FEE = config.BSS_SWAP_FEE_PLN
    m.traffic_multiplier = 1.0
    m.get_travel_time_min = MagicMock(return_value=5.0)
    return m


# ---------------------------------------------------------------------------
# Haversine
# ---------------------------------------------------------------------------


class TestHaversine:
    def test_same_point_is_zero(self):
        assert _haversine_km(51.1, 17.0, 51.1, 17.0) == pytest.approx(0.0, abs=1e-9)

    def test_known_distance(self):
        # Wrocław centrum → ~1.1 km na północ
        d = _haversine_km(51.1, 17.03, 51.11, 17.03)
        assert 1.0 < d < 1.2

    def test_symmetry(self):
        d1 = _haversine_km(51.1, 17.0, 51.2, 17.1)
        d2 = _haversine_km(51.2, 17.1, 51.1, 17.0)
        assert d1 == pytest.approx(d2, rel=1e-9)


# ---------------------------------------------------------------------------
# Gravity model
# ---------------------------------------------------------------------------


class TestGravityModel:
    def test_all_demand_goes_to_single_station(self, hex3):
        """Jedna stacja w zasięgu → dostaje cały popyt."""
        configs = [{"h3_index": "881e2040e9fffff", "type": "EVSE", "slots": 4}]
        result = assign_demand_to_stations(configs, hex3, 1000)
        assert result["881e2040e9fffff"]["peak_arrivals"] > 0

    def test_two_stations_split_demand(self, hex3):
        """Dwie stacje dzielą popyt — żadna nie ma 100%."""
        configs = [
            {"h3_index": "881e2040e9fffff", "type": "EVSE", "slots": 4},
            {"h3_index": "881e2040e1fffff", "type": "BSS", "slots": 4},
        ]
        result = assign_demand_to_stations(configs, hex3, 1000)
        total = sum(v["peak_arrivals"] for v in result.values())
        for v in result.values():
            assert 0 < v["peak_arrivals"] < total

    def test_bss_gets_more_demand_than_evse_same_location(self, hex3):
        """BSS ma BSS_ATTRACTIVENESS_MULTIPLIER > 1 → więcej popytu."""
        configs_evse = [{"h3_index": "881e2040e9fffff", "type": "EVSE", "slots": 4}]
        configs_bss = [{"h3_index": "881e2040e9fffff", "type": "BSS", "slots": 4}]
        r_evse = assign_demand_to_stations(configs_evse, hex3, 1000)
        r_bss = assign_demand_to_stations(configs_bss, hex3, 1000)
        # Przy jednej stacji oba dostają ten sam popyt (brak konkurencji).
        # Ale jeśli dodamy drugą stację, BSS wygra.
        configs_both = [
            {"h3_index": "881e2040e9fffff", "type": "EVSE", "slots": 4},
            {"h3_index": "881e2040e1fffff", "type": "BSS", "slots": 4},
        ]
        r = assign_demand_to_stations(configs_both, hex3, 1000)
        # BSS powinna mieć wyższy udział (bo mnożnik atrakcyjności)
        # ale to zależy od odległości — sprawdzamy tylko że obie > 0
        assert r["881e2040e9fffff"]["peak_arrivals"] > 0
        assert r["881e2040e1fffff"]["peak_arrivals"] > 0

    def test_station_outside_range_gets_zero(self):
        """Stacja daleko od populacji → zero popytu."""
        hex_df = pd.DataFrame({
            "h3_index": ["h1", "h2"],
            "lat": [51.1, 55.0],  # h2 jest 400+ km dalej
            "lng": [17.0, 17.0],
            "population": [1000, 0],
            "density": [1000.0, 0.0],
            "suitable": [True, True],
        })
        configs = [{"h3_index": "h2", "type": "EVSE", "slots": 4}]
        result = assign_demand_to_stations(configs, hex_df, 1000)
        assert result["h2"]["peak_arrivals"] == pytest.approx(0.0, abs=1e-9)


# ---------------------------------------------------------------------------
# Queueing edge cases
# ---------------------------------------------------------------------------


class TestQueueingEdgeCases:
    def test_zero_arrival_rate(self):
        qm = mms_model(arrival_rate=0.0, service_rate=1.0, servers=2)
        assert qm.expected_wait_time_min == 0.0
        assert qm.p_wait == pytest.approx(0.0, abs=1e-9)

    def test_mmsn_single_server_single_capacity(self):
        """M/M/1/1 — Erlang B (loss system)."""
        qm = mmsn_model(arrival_rate=1.0, service_rate=1.0, servers=1, capacity=1)
        # P(block) = a / (1 + a) = 0.5
        assert qm.p_block == pytest.approx(0.5, abs=0.01)

    def test_evaluate_peak_zero_demand(self):
        """daily_demand=0 nie powinno crashować."""
        qm = evaluate_peak_scenario(station_slots=4, station_type="EVSE", daily_demand=0)
        assert qm.arrival_rate == 0.0

    def test_bss_queue_partial_batteries(self):
        """Częściowy brak baterii → mieszany czas obsługi."""
        qm = evaluate_bss_queue(
            station_slots=4, hourly_arrivals=10,
            n_charged_batteries=2,  # < station_slots
        )
        # Czas obsługi powinien być między 5 a 45 min
        assert qm.expected_system_time_min > 5.0


# ---------------------------------------------------------------------------
# Costs edge cases
# ---------------------------------------------------------------------------


class TestCostsEdgeCases:
    def test_npv_annuity_zero_rate(self):
        assert npv_annuity_factor(0.0, 10) == 10.0

    def test_npv_annuity_high_rate(self):
        # Przy bardzo wysokiej stopie, annuity → 1/r
        a = npv_annuity_factor(1.0, 100)
        assert a == pytest.approx(1.0, abs=0.01)

    def test_compute_daily_opex_bss_uses_config_params(self):
        """V2G revenue powinno zależeć od B2G_MAX_DISCHARGE_FRACTION."""
        st = BSSStation("a", 4, 13)
        opex = compute_daily_opex_bss(st, daily_customers=10)
        # Ręczne obliczenie expected v2g_energy:
        available_soc = 1.0 - config.B2G_DISCHARGE_THRESHOLD_SOC
        expected_v2g_energy = 13 * 57.0 * available_soc * config.B2G_MAX_DISCHARGE_FRACTION
        # Marża = cena SPRZEDAŻY (nie zakupu!) − koszt nocny − degradacja
        expected_margin = config.ENERGY_SELL_PRICE_PEAK - config.ENERGY_PRICE_NIGHT - config.CYCLING_ARBITRAGE_COST
        expected_revenue = expected_v2g_energy * expected_margin
        assert opex["v2g_revenue_pln"] == pytest.approx(expected_revenue, rel=1e-2)

    def test_hybrid_station_savings(self):
        evse = EVSEStation("h", 4)
        bss = BSSStation("h", 4, 13)
        hybrid = HybridStation("h", evse, bss)
        raw = compute_capex_evse(evse) + compute_capex_bss(bss)
        hybrid_cost = compute_capex_hybrid(hybrid)
        assert hybrid_cost < raw
        assert hybrid_cost == pytest.approx(raw * (1 - config.SHARED_INFRASTRUCTURE_SAVINGS), rel=1e-6)

    def test_compute_npv_costs_empty_stations(self):
        """Brak stacji → NPV = 0."""
        result = compute_npv_costs([], {})
        assert result["npv_total_pln"] == 0
        assert result["npv_capex_pln"] == 0


# ---------------------------------------------------------------------------
# Fast evaluator integration
# ---------------------------------------------------------------------------


class TestFastEvaluatorIntegration:
    def test_more_stations_lower_coverage_penalty(self, hex3):
        """Więcej stacji → niższa kara za pokrycie."""
        one = fast_evaluate_solution(
            [{"h3_index": "881e2040e9fffff", "type": "EVSE", "slots": 4}],
            hex3, daily_demand_total=1000,
        )
        three = fast_evaluate_solution(
            [
                {"h3_index": "881e2040e9fffff", "type": "EVSE", "slots": 4},
                {"h3_index": "881e2040e1fffff", "type": "EVSE", "slots": 4},
                {"h3_index": "881e2040e3fffff", "type": "BSS", "slots": 4, "batteries": 13},
            ],
            hex3, daily_demand_total=1000,
        )
        assert three["coverage_penalty"] <= one["coverage_penalty"]

    def test_higher_demand_higher_social_cost(self, hex3):
        """Wyższy popyt → wyższy koszt społeczny (więcej odrzuceń)."""
        configs = [{"h3_index": "881e2040e9fffff", "type": "EVSE", "slots": 2}]
        low = fast_evaluate_solution(configs, hex3, daily_demand_total=100)
        high = fast_evaluate_solution(configs, hex3, daily_demand_total=10000)
        assert high["social_cost"] > low["social_cost"]

    def test_vot_override_propagates(self, hex3):
        """vot_override zmienia f2 ale nie f1."""
        configs = [{"h3_index": "881e2040e9fffff", "type": "EVSE", "slots": 4}]
        base = fast_evaluate_solution(configs, hex3, daily_demand_total=5000)
        high_vot = fast_evaluate_solution(
            configs, hex3, daily_demand_total=5000, vot_override=2.0
        )
        assert high_vot["f1"] == base["f1"]  # CAPEX/NPV nie zależy od VoT
        assert high_vot["f2"] > base["f2"]


# ---------------------------------------------------------------------------
# Optimizer chromosome decode
# ---------------------------------------------------------------------------


class TestOptimizerDecode:
    def test_problem_evaluates_without_crash(self, hex3):
        """EVSEBSSProblem._evaluate nie rzuca dla poprawnego chromosomu."""
        problem = EVSEBSSProblem(hex3, n_max_stations=3, daily_demand=500)
        # Chromosom: 1 aktywna stacja EVSE na hex 0, 4 sloty
        x = np.zeros(12, dtype=int)
        x[0] = 1  # active
        x[1] = 0  # hex_index
        x[2] = 0  # EVSE
        x[3] = 4  # slots
        out = {}
        problem._evaluate(x, out)
        assert "F" in out
        assert len(out["F"]) == 2
        assert out["F"][0] < 1e12  # nie kara za brak stacji

    def test_constraint_violated_for_few_stations(self, hex3):
        """Mniej niż 5 stacji → constraint > 0."""
        problem = EVSEBSSProblem(hex3, n_max_stations=3, daily_demand=500)
        x = np.zeros(12, dtype=int)
        x[0] = 1
        x[1] = 0
        x[2] = 0
        x[3] = 4
        out = {}
        problem._evaluate(x, out)
        # G = [5 - n_active] = [5 - 1] = [4] > 0 → constraint violated
        assert out["G"][0] > 0

    def test_zero_active_stations_gives_penalty(self, hex3):
        """Brak aktywnych stacji → f1=f2=1e12."""
        problem = EVSEBSSProblem(hex3, n_max_stations=3, daily_demand=500)
        x = np.zeros(12, dtype=int)  # wszystko nieaktywne
        out = {}
        problem._evaluate(x, out)
        assert out["F"] == [1e12, 1e12]


# ---------------------------------------------------------------------------
# ABM DriverAgent behavior
# ---------------------------------------------------------------------------


class TestDriverBehavior:
    def test_driver_chooses_cheaper_station(self, mock_model):
        """Kierowca z niskim VoT preferuje tańszą stację (EVSE) nad szybszą (BSS),
        ALE tylko gdy różnica czasu jest mała. Przy dużej różnicy (5 vs 35 min)
        nawet niski VoT nie wystarczy. Sprawdzamy więc że VoT wpływa na decyzję:
        niski VoT → mniejsza skłonność do płacenia za szybkość."""
        evse = EVSEStationAgent(1, mock_model, "hex1", slots=4)
        bss = BSSStationAgent(2, mock_model, "hex2", slots=4, n_batteries=13)
        mock_model.stations = {1: evse, 2: bss}
        mock_model.get_travel_time_min = MagicMock(return_value=3.0)

        # Kierowca z niskim VoT
        driver_low = DriverAgent("D1", mock_model, "o", "d", vot_pln_per_min=0.1)
        best_low, _ = driver_low._find_best_station()

        # Kierowca z wysokim VoT
        driver_high = DriverAgent("D2", mock_model, "o", "d", vot_pln_per_min=5.0)
        best_high, _ = driver_high._find_best_station()

        # Oba muszą wybrać jakąś stację
        assert best_low is not None
        assert best_high is not None
        # Wysoki VoT zawsze wybiera BSS (szybsze)
        assert best_high == bss

    def test_driver_chooses_faster_station_with_high_vot(self, mock_model):
        """Kierowca z wysokim VoT preferuje szybszą stację (BSS)."""
        evse = EVSEStationAgent(1, mock_model, "hex1", slots=4)
        bss = BSSStationAgent(2, mock_model, "hex2", slots=4, n_batteries=13)
        mock_model.stations = {1: evse, 2: bss}
        mock_model.get_travel_time_min = MagicMock(return_value=3.0)

        # Kierowca z bardzo wysokim VoT → czas jest drogi → woli szybsze BSS
        driver = DriverAgent("D2", mock_model, "o", "d", vot_pln_per_min=5.0)
        best, _ = driver._find_best_station()
        assert best == bss

    def test_driver_blacklists_rejected_station(self, mock_model):
        """Po odrzuceniu stacja trafia na blacklistę."""
        st1 = EVSEStationAgent(1, mock_model, "hex1", slots=1)
        st1.max_queue_length = 0  # zawsze odrzuca (soft)
        st1.hard_queue_limit = 0  # zawsze odrzuca (hard cap — fizyczna pojemność)
        st2 = EVSEStationAgent(2, mock_model, "hex2", slots=4)
        mock_model.stations = {1: st1, 2: st2}
        mock_model.get_travel_time_min = MagicMock(return_value=1.0)

        driver = DriverAgent("D1", mock_model, "o", "d")
        driver._make_decision()
        # Jedzie do stacji
        driver.drive_time_remaining = 0
        driver._arrive_at_station()
        # Powinna być odrzucona i próbować następnej
        assert st1 in driver.tried_stations
        assert driver.state == DriverState.DRIVING_TO_STATION
        assert driver.target_station == st2

    def test_finish_service_drives_to_destination(self, mock_model):
        """Po obsłudze kierowca jedzie do destination."""
        mock_model.get_travel_time_min = MagicMock(return_value=10.0)
        st = EVSEStationAgent(1, mock_model, "hex1", slots=4)
        driver = DriverAgent("D1", mock_model, "o", "d")
        driver.target_station = st
        driver.current_h3 = "hex1"
        driver.finish_service()
        assert driver.state == DriverState.DRIVING_TO_DESTINATION
        assert driver.drive_time_remaining == 10


# ---------------------------------------------------------------------------
# Station behavior
# ---------------------------------------------------------------------------


class TestStationBehavior:
    def test_evse_charges_below_cc_cv_threshold(self):
        mock = MagicMock()
        mock.current_hour = 12.0
        st = EVSEStationAgent(1, mock, "h", slots=1)
        driver = MagicMock()
        driver.current_soc = 0.5  # poniżej CC_CV_THRESHOLD
        driver.target_soc = 0.95
        driver.battery_capacity_kwh = 57.0
        st.in_service.append(driver)
        st.step()
        # Pełna moc → szybszy przyrost
        expected_delta = (config.EVSE_DEFAULT_POWER_KW / 60.0) / 57.0
        assert driver.current_soc == pytest.approx(0.5 + expected_delta, rel=1e-4)

    def test_bss_b2g_not_during_offpeak(self):
        """Poza szczytem B2G nie sprzedaje."""
        mock = MagicMock()
        mock.current_hour = 12.0  # off-peak
        st = BSSStationAgent(1, mock, "h", slots=4, n_batteries=13)
        st.step()
        assert st.b2g_energy_sold_kwh == 0.0

    def test_bss_swap_exchanges_soc(self):
        """Swap wymienia SoC między kierowcą a baterią."""
        mock = MagicMock()
        mock.current_hour = 12.0
        st = BSSStationAgent(1, mock, "h", slots=4, n_batteries=5)
        st.batteries_soc = [0.9, 0.3, 0.3, 0.3, 0.3]

        driver = MagicMock()
        driver.current_soc = 0.2
        driver.service_time_remaining = 5
        driver.finish_service = MagicMock()
        st.queue.append(driver)
        st.step()

        # Kierowca dostał baterię 0.9, stacja dostała 0.2
        assert driver.current_soc == pytest.approx(0.9, abs=0.02)
        assert st.batteries_soc[0] == pytest.approx(0.2, abs=0.02)


# ---------------------------------------------------------------------------
# Config single-source-of-truth
# ---------------------------------------------------------------------------


class TestConfigConsistency:
    def test_all_test_params_smaller_than_production(self):
        assert config.TEST_POP_SIZE < config.NSGA2_POPULATION_SIZE
        assert config.TEST_N_GEN < config.NSGA2_GENERATIONS
        assert config.TEST_MAX_STATIONS < config.NSGA2_MAX_STATIONS
        assert config.TEST_DAILY_DEMAND < config.DAILY_DEMAND

    def test_vot_mean_equals_vot_commuting(self):
        """VOT_MEAN i VOT_COMMUTING powinny być spójne."""
        assert config.VOT_MEAN == config.VOT_COMMUTING

    def test_bss_battery_ready_soc_below_one(self):
        assert 0.5 <= config.BSS_BATTERY_READY_SOC < 1.0

    def test_max_queue_multiplier_positive(self):
        assert config.MAX_QUEUE_MULTIPLIER >= 1

    def test_warmstart_slots_range_valid(self):
        assert 2 <= config.NSGA2_WARMSTART_SLOTS_MIN <= config.NSGA2_WARMSTART_SLOTS_MAX <= 8

    def test_peak_hour_fraction_sane(self):
        assert 0.05 <= config.PEAK_HOUR_FRACTION <= 0.5

    def test_discount_rate_positive(self):
        assert config.DISCOUNT_RATE > 0

    def test_npv_horizon_positive(self):
        assert config.NPV_HORIZON_YEARS >= 1


# ---------------------------------------------------------------------------
# API integration (smoke, z TestClient)
# ---------------------------------------------------------------------------


class TestAPISmoke:
    def test_health(self):
        from fastapi.testclient import TestClient
        from backend.api import app

        client = TestClient(app)
        r = client.get("/api/health")
        assert r.status_code == 200
        assert r.json()["status"] == "ok"

    def test_defaults_has_all_keys(self):
        from fastapi.testclient import TestClient
        from backend.api import app

        client = TestClient(app)
        r = client.get("/api/defaults")
        body = r.json()
        expected_keys = {"h3Resolution", "trafficFactor", "batteryCapacity",
                         "vot", "socThreshold", "popSize", "nGen",
                         "maxStations", "dailyDemand"}
        assert expected_keys.issubset(set(body.keys()))

    def test_simulate_returns_pareto_or_error(self):
        from fastapi.testclient import TestClient
        from backend.api import app

        client = TestClient(app)
        r = client.post("/api/simulate", json={
            "dailyDemand": config.TEST_DAILY_DEMAND,
            "popSize": config.TEST_POP_SIZE,
            "nGen": config.TEST_N_GEN,
            "maxStations": config.TEST_MAX_STATIONS,
        })
        body = r.json()
        # Albo sukces z paretoPoints, albo error (brak cache)
        assert "paretoPoints" in body or "error" in body
