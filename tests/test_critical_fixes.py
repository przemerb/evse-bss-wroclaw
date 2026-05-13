"""
Testy regresyjne pod 6 błędów krytycznych naprawionych w ramach audytu.

Każdy test dokumentuje, które zachowanie zostało naprawione. Używają
TEST_* parametrów z config, żeby całość wykonywała się w sekundach.
"""

from __future__ import annotations

from unittest.mock import MagicMock

import numpy as np
import pandas as pd
import pytest

from backend.abm.model import EVSEBSSModel
from backend.abm.stations import BSSStationAgent
from backend.config import (
    ANNUAL_WORKING_DAYS,
    BSS_SWAP_FEE_PLN,
    COVERAGE_ZONE_RINGS,
    PEAK_DURATION_MINUTES,
    PEAK_HOUR_FRACTION,
    TEST_DAILY_DEMAND,
    VOT_COMMUTING,
)
from backend.nsga2.fast_evaluator import (
    evaluate_station_queue_metrics,
    fast_evaluate_solution,
)


# ---------------------------------------------------------------------------
# Wspólna minimalna siatka H3 (trzy heksagony obok siebie we Wrocławiu)
# ---------------------------------------------------------------------------


@pytest.fixture
def tiny_hex_df():
    return pd.DataFrame(
        {
            "h3_index": ["881e2040e9fffff", "881e2040e1fffff", "881e2040e3fffff"],
            "lat": [51.1, 51.11, 51.12],
            "lng": [17.03, 17.04, 17.05],
            "population": [1000, 2000, 500],
            "density": [1000.0, 2000.0, 500.0],
            "suitable": [True, True, True],
            # ABM wymaga mapowania na graf drogowy; w testach podajemy ID syntetyczne.
            "graph_node_id": [1, 2, 3],
            # attractor_score omija build_attractor_map (fetcha OSM) w EVSEBSSModel.
            "attractor_score": [1.0, 2.0, 0.5],
        }
    )


# ---------------------------------------------------------------------------
# BUG #1 — spójna semantyka peak-hour pomiędzy Warstwą 1 a ABM.
# ---------------------------------------------------------------------------


class TestPeakHourSemantics:
    def test_abm_arrival_rate_matches_fast_evaluator(self, tiny_hex_df):
        """λ [klient/min] w ABM musi być identyczne z modelem M/M/s/N.

        Warstwa 1 używa peak_hour_fraction jako 1/h. ABM powinien rozlać ten
        sam wolumen na peak_duration_minutes — niezależnie od długości okna
        intensywność na minutę musi pozostać taka sama.
        """
        configs = [{"h3_index": "881e2040e9fffff", "type": "EVSE", "slots": 4}]

        # Nie musimy puszczać symulacji — wystarczy sprawdzić pole modelu.
        # Ale load_od_matrix w __init__ wymaga cache'a; jeśli go nie ma,
        # pomijamy test (środowisko bez cache'u).
        try:
            model = EVSEBSSModel(
                hex_df=tiny_hex_df,
                station_configs=configs,
                daily_demand_total=TEST_DAILY_DEMAND,
                rng=np.random.default_rng(42),
            )
        except RuntimeError as exc:
            pytest.skip(f"Brak cache'u O-D: {exc}")

        expected_lambda_per_min = TEST_DAILY_DEMAND * PEAK_HOUR_FRACTION / 60.0
        assert model.demand_per_minute == pytest.approx(expected_lambda_per_min, rel=1e-6)

        # Okno spawnowania musi zgadzać się z configem.
        assert model.peak_duration_minutes == PEAK_DURATION_MINUTES


# ---------------------------------------------------------------------------
# BUG #2 — brak double-counting V2G/degradacji w abm_evaluate_solution.
# ---------------------------------------------------------------------------


class TestNoDoubleCountingV2G:
    def test_npv_uses_abm_v2g_not_analytic(self, tiny_hex_df, monkeypatch):
        """Gdy ABM raportuje B2G, analityczna część NPV nie może pozostać.

        Sprawdzamy, że po zastąpieniu wyniku ABM (duży przychód B2G) NPV
        maleje monotonicznie — gdyby double-counting dalej miał miejsce,
        wielki przychód mógłby zostać zignorowany albo podwójnie odjęty.
        """
        from backend.abm import model as abm_model
        from backend.nsga2 import fast_evaluator

        configs = [
            {
                "h3_index": "881e2040e9fffff",
                "type": "BSS",
                "slots": 4,
                "batteries": 13,
            }
        ]

        calls = {"count": 0}

        class FakeModel:
            def __init__(self, *_, **__):
                self.running = False
                self.current_minute = 0
                self.metrics = {
                    "total_drivers_spawned": 0,
                    "total_finished": 0,
                    "total_rejected": 0,
                    "total_waiting_time_min": 0.0,
                    "total_driving_time_min": 0.0,
                    "total_b2g_revenue_pln": 0.0,
                    "total_b2g_energy_kwh": 0.0,
                    "station_degradation_cost_pln": 0.0,
                    "vehicle_degradation_cost_pln": 0.0,
                    "total_degradation_cost_pln": 0.0,
                    "total_rejected_drive_time_min": 0.0,
                    "station_metrics": {
                        0: {
                            "h3_index": "881e2040e9fffff",
                            "type": "BSS",
                            "customers_served": 10,
                        }
                    },
                }

            def step(self):
                pass

            def _aggregate_final_metrics(self):
                calls["count"] += 1

        # Scenariusz A: brak przychodów B2G.
        fake_a = FakeModel()
        monkeypatch.setattr(abm_model, "EVSEBSSModel", lambda *a, **kw: fake_a)
        res_a = fast_evaluator.abm_evaluate_solution(
            configs, tiny_hex_df, daily_demand_total=TEST_DAILY_DEMAND, max_minutes=1
        )

        # Scenariusz B: duży przychód B2G z ABM.
        fake_b = FakeModel()
        fake_b.metrics["total_b2g_revenue_pln"] = 5000.0
        monkeypatch.setattr(abm_model, "EVSEBSSModel", lambda *a, **kw: fake_b)
        res_b = fast_evaluator.abm_evaluate_solution(
            configs, tiny_hex_df, daily_demand_total=TEST_DAILY_DEMAND, max_minutes=1
        )

        # Duże przychody B2G → niższa wartość NPV (mniej kosztuje).
        assert res_b["npv_total"] < res_a["npv_total"]
        # Aggregate został wywołany w obu przebiegach (BUG #3 sanity check).
        assert calls["count"] == 2


# ---------------------------------------------------------------------------
# BUG #3 — _aggregate_final_metrics wywoływane także przy timeoucie.
# ---------------------------------------------------------------------------


class TestAggregateOnTimeout:
    def test_aggregate_idempotent_and_populates_station_metrics(self):
        """Wielokrotne wołanie agregacji nie duplikuje metryk."""
        hex_df = pd.DataFrame(
            {
                "h3_index": ["881e2040e9fffff"],
                "lat": [51.1],
                "lng": [17.03],
                "population": [1000],
                "density": [1000.0],
                "suitable": [True],
                "graph_node_id": [1],
                "attractor_score": [1.0],
            }
        )
        configs = [{"h3_index": "881e2040e9fffff", "type": "BSS", "slots": 4, "batteries": 13}]

        try:
            model = EVSEBSSModel(
                hex_df=hex_df,
                station_configs=configs,
                daily_demand_total=100,
                rng=np.random.default_rng(42),
            )
        except RuntimeError as exc:
            pytest.skip(f"Brak cache'u O-D: {exc}")

        # Wymuszamy B2G na stacji, żeby agregacja miała coś do zsumowania.
        station = next(iter(model.stations.values()))
        assert isinstance(station, BSSStationAgent)
        station.b2g_revenue_pln = 123.0
        station.b2g_energy_sold_kwh = 45.0
        station.total_degradation_cost_pln = 9.0

        model._aggregate_final_metrics()
        first = dict(model.metrics)
        assert first["station_metrics"] != {}
        assert first["total_b2g_revenue_pln"] == pytest.approx(123.0)
        assert first["station_degradation_cost_pln"] == pytest.approx(9.0)

        # Drugie wywołanie — musi dać identyczny wynik, nie zdublować.
        model._aggregate_final_metrics()
        assert model.metrics["total_b2g_revenue_pln"] == pytest.approx(123.0)
        assert model.metrics["station_degradation_cost_pln"] == pytest.approx(9.0)


# ---------------------------------------------------------------------------
# BUG #4 — sensitivity override faktycznie zmienia wynik.
# ---------------------------------------------------------------------------


class TestSensitivityOverride:
    def test_vot_override_affects_social_cost(self, tiny_hex_df):
        """Podnoszenie VoT musi podnosić koszt społeczny f2."""
        configs = [{"h3_index": "881e2040e9fffff", "type": "EVSE", "slots": 4}]

        baseline = fast_evaluate_solution(
            configs, tiny_hex_df, daily_demand_total=5000, vot_override=VOT_COMMUTING
        )
        raised = fast_evaluate_solution(
            configs, tiny_hex_df, daily_demand_total=5000, vot_override=VOT_COMMUTING * 2.0
        )
        assert raised["social_cost"] > baseline["social_cost"]

    def test_bss_fee_override_affects_operator_margin(self, tiny_hex_df):
        """Wyższy bss_fee_override → wyższa marża → większe lost_revenue
        przy tych samych odrzuceniach."""
        conf = {"type": "BSS", "slots": 2, "batteries": 7, "h3_index": "x"}

        _, low = evaluate_station_queue_metrics(
            conf, peak_arrivals=50.0, avg_drive_time_min=3.0,
            bss_fee_override=5.0,
        )
        _, high = evaluate_station_queue_metrics(
            conf, peak_arrivals=50.0, avg_drive_time_min=3.0,
            bss_fee_override=50.0,
        )
        assert high["lost_revenue_pln"] > low["lost_revenue_pln"]


# ---------------------------------------------------------------------------
# BUG #5 — API nie uruchamia ABM w synchronicznym requeście.
# ---------------------------------------------------------------------------


class TestApiNoAbmRefinement:
    def test_api_simulate_calls_with_abm_disabled(self, monkeypatch):
        """/api/simulate wywołuje run_optimization z abm_refinement_top_k=0.

        Zamieniamy run_optimization na stuba, który zapamiętuje kwargs,
        i sprawdzamy wartości.
        """
        from backend import api as api_module
        from fastapi.testclient import TestClient

        captured = {}

        class StubRes:
            F = np.array([[1.0, 1.0]])
            X = np.zeros((1, 4 * 10), dtype=int)

        class StubProblem:
            n_max = 10
            suitable_hexagons = ["881e2040e9fffff"]

        def fake_run_optimization(hex_df, **kwargs):
            captured.update(kwargs)
            return StubRes(), StubProblem(), None

        monkeypatch.setattr(api_module, "run_optimization", fake_run_optimization)

        # load_h3_grid też stubujemy — żeby nie wymagać cache'u.
        monkeypatch.setattr(
            api_module,
            "load_h3_grid",
            lambda: pd.DataFrame(
                {
                    "h3_index": ["881e2040e9fffff"],
                    "lat": [51.1],
                    "lng": [17.03],
                    "population": [1000],
                    "density": [1000.0],
                    "suitable": [True],
                }
            ),
        )

        client = TestClient(api_module.app)
        resp = client.post(
            "/api/simulate",
            json={"dailyDemand": 500, "popSize": 4, "nGen": 2, "maxStations": 5},
        )
        assert resp.status_code == 200
        assert captured.get("abm_refinement_top_k") == 0
        assert captured.get("abm_max_minutes") == 0


# ---------------------------------------------------------------------------
# BUG #6 — coverage penalty używa pojedynczego grid_disk, a nie pętli.
# ---------------------------------------------------------------------------


class TestCoverageGridDisk:
    def test_grid_disk_called_once_per_station(self, tiny_hex_df, monkeypatch):
        import backend.nsga2.fast_evaluator as fe

        calls = {"n": 0}

        real_grid_disk = __import__("h3").grid_disk

        def counting_grid_disk(cell, k):
            calls["n"] += 1
            return real_grid_disk(cell, k)

        import h3 as h3lib

        monkeypatch.setattr(h3lib, "grid_disk", counting_grid_disk)

        configs = [
            {"h3_index": "881e2040e9fffff", "type": "EVSE", "slots": 4},
            {"h3_index": "881e2040e1fffff", "type": "BSS", "slots": 4, "batteries": 13},
        ]
        fe.fast_evaluate_solution(configs, tiny_hex_df, daily_demand_total=500)

        # Dokładnie jedno wywołanie grid_disk per stacja.
        assert calls["n"] == len(configs), (
            f"Oczekiwano {len(configs)} wywołań, było {calls['n']} "
            f"(COVERAGE_ZONE_RINGS={COVERAGE_ZONE_RINGS})"
        )
