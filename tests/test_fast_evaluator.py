import pandas as pd
import pytest

from backend.nsga2.fast_evaluator import (
    assign_demand_to_stations,
    evaluate_station_queue_metrics,
    fast_evaluate_solution,
)


@pytest.fixture
def simple_hex_df():
    return pd.DataFrame({
        "h3_index": ["881e2040e9fffff", "881e2040e1fffff", "881e2040e3fffff"],
        "lat": [51.1, 51.11, 51.12],
        "lng": [17.03, 17.04, 17.05],
        "population": [1000, 2000, 500],
        "density": [1000.0, 2000.0, 500.0],
        "suitable": [True, True, True],
    })


class TestAssignDemand:
    def test_empty_configs(self, simple_hex_df):
        result = assign_demand_to_stations([], simple_hex_df, 1000)
        assert result == {}

    def test_single_station(self, simple_hex_df):
        configs = [{"h3_index": "881e2040e9fffff", "type": "EVSE", "slots": 4}]
        result = assign_demand_to_stations(configs, simple_hex_df, 1000)
        assert "881e2040e9fffff" in result
        assert result["881e2040e9fffff"]["peak_arrivals"] > 0.0

    def test_coverage_pop(self, simple_hex_df):
        configs = [{"h3_index": "881e2040e9fffff", "type": "EVSE", "slots": 4}]
        result = assign_demand_to_stations(configs, simple_hex_df, 1000)
        assert result["881e2040e9fffff"]["coverage_pop"] >= 0


class TestEvaluateStationQueueMetrics:
    def test_evse_metrics(self):
        conf = {"type": "EVSE", "slots": 4, "batteries": 0}
        qm, costs = evaluate_station_queue_metrics(conf, peak_arrivals=10.0, avg_drive_time_min=5.0)
        assert qm.model in ("M/M/s", "M/M/s/N")
        assert costs["lost_revenue_pln"] >= 0.0
        assert costs["total_social_cost_pln"] >= 0.0

    def test_bss_metrics(self):
        conf = {"type": "BSS", "slots": 4, "batteries": 13}
        qm, costs = evaluate_station_queue_metrics(conf, peak_arrivals=20.0, avg_drive_time_min=3.0)
        assert costs["lost_revenue_pln"] >= 0.0


class TestFastEvaluateSolution:
    def test_empty_solution(self, simple_hex_df):
        result = fast_evaluate_solution([], simple_hex_df, daily_demand_total=1000)
        # Pusta lista → brak stacji, wysokie kary za coverage
        assert result["f1"] == 0.0  # brak CAPEX
        assert result["f2"] > 4_000_000  # kara za brak pokrycia

    def test_single_station(self, simple_hex_df):
        configs = [{"h3_index": "881e2040e9fffff", "type": "EVSE", "slots": 4}]
        result = fast_evaluate_solution(configs, simple_hex_df, daily_demand_total=1000)
        assert result["f1"] < 1e11
        assert result["f2"] < 1e11
        assert "details" in result
        assert len(result["details"]) == 1

    def test_coverage_penalty_low(self, simple_hex_df):
        # Wiele stacji pokrywa wszystko → kara za coverage niska
        configs = [
            {"h3_index": "881e2040e9fffff", "type": "EVSE", "slots": 4},
            {"h3_index": "881e2040e1fffff", "type": "EVSE", "slots": 4},
            {"h3_index": "881e2040e3fffff", "type": "EVSE", "slots": 4},
        ]
        result = fast_evaluate_solution(configs, simple_hex_df, daily_demand_total=1000)
        assert result["coverage_penalty"] < 5_000_000  # maksymalna kara to 5M
