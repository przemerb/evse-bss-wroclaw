"""
Testy closed-loop kalibracji (Two-Epoch Optimization).
"""

from __future__ import annotations

import pandas as pd
import pytest

from backend.nsga2.calibration import HexCalibration, learn_from_abm
from backend.nsga2.fast_evaluator import fast_evaluate_solution


# ---------------------------------------------------------------------------
# HexCalibration basic behavior
# ---------------------------------------------------------------------------


class TestHexCalibration:
    def test_empty_calibration_returns_default(self):
        cal = HexCalibration()
        assert cal.is_empty()
        assert cal.get("any_hex") == 1.0
        assert cal.get("any_hex", default=2.0) == 2.0

    def test_get_returns_stored_factor(self):
        cal = HexCalibration(factors={"hex1": 1.5, "hex2": 0.8})
        assert cal.get("hex1") == 1.5
        assert cal.get("hex2") == 0.8
        assert cal.get("hex_unknown") == 1.0

    def test_save_and_load_roundtrip(self, tmp_path):
        cal = HexCalibration(
            factors={"hex1": 1.5, "hex2": 0.8},
            n_samples=10,
            epoch=1,
        )
        path = tmp_path / "test_cal.parquet"
        cal.save(path)

        loaded = HexCalibration.load(path)
        assert loaded is not None
        assert loaded.factors == {"hex1": 1.5, "hex2": 0.8}
        assert loaded.epoch == 1
        assert loaded.n_samples == 10

    def test_load_missing_file_returns_none(self, tmp_path):
        assert HexCalibration.load(tmp_path / "nonexistent.parquet") is None


# ---------------------------------------------------------------------------
# learn_from_abm — uczenie się congestion_factor
# ---------------------------------------------------------------------------


class TestLearnFromABM:
    def test_no_refined_results_returns_empty_calibration(self):
        cal = learn_from_abm(refined_results=[], fast_details_by_solution=[])
        assert cal.is_empty()
        assert cal.epoch == 1

    def test_congestion_factor_when_actual_higher_than_predicted(self):
        """ABM pokazuje wyższe p_block niż Fast → factor > 1."""
        refined = [{
            "pareto_idx": 0,
            "configs": [{"h3_index": "h1", "type": "EVSE", "slots": 4}],
            "abm_metrics": {
                "station_metrics": {
                    0: {
                        "h3_index": "h1",
                        "type": "EVSE",
                        "customers_served": 50,
                        "customers_rejected": 50,  # 50% p_block w ABM
                    }
                }
            },
        }]
        fast_details = [[{"h3_index": "h1", "p_block": 0.10}]]  # 10% predicted

        cal = learn_from_abm(refined, fast_details)
        # factor = 0.50 / 0.10 = 5.0, ale clip do 3.0 (max)
        assert cal.factors["h1"] == pytest.approx(3.0, abs=1e-6)

    def test_congestion_factor_when_actual_lower_than_predicted(self):
        """ABM pokazuje niższe p_block niż Fast → factor < 1."""
        refined = [{
            "pareto_idx": 0,
            "configs": [{"h3_index": "h1", "type": "BSS", "slots": 4}],
            "abm_metrics": {
                "station_metrics": {
                    0: {
                        "h3_index": "h1",
                        "type": "BSS",
                        "customers_served": 95,
                        "customers_rejected": 5,  # 5% p_block
                    }
                }
            },
        }]
        fast_details = [[{"h3_index": "h1", "p_block": 0.30}]]  # 30% predicted

        cal = learn_from_abm(refined, fast_details)
        # factor = 0.05 / 0.30 = 0.167, clip do 0.5 (min)
        assert cal.factors["h1"] == pytest.approx(0.5, abs=1e-6)

    def test_averaging_across_solutions(self):
        """Ten sam heksagon w wielu rozwiązaniach → średnia ważona."""
        refined = [
            {
                "pareto_idx": 0,
                "configs": [{"h3_index": "h1", "type": "EVSE", "slots": 4}],
                "abm_metrics": {"station_metrics": {0: {
                    "h3_index": "h1", "type": "EVSE",
                    "customers_served": 80, "customers_rejected": 20,  # 20%
                }}},
            },
            {
                "pareto_idx": 1,
                "configs": [{"h3_index": "h1", "type": "EVSE", "slots": 4}],
                "abm_metrics": {"station_metrics": {0: {
                    "h3_index": "h1", "type": "EVSE",
                    "customers_served": 60, "customers_rejected": 40,  # 40%
                }}},
            },
        ]
        fast_details = [
            [{"h3_index": "h1", "p_block": 0.10}],
            [{"h3_index": "h1", "p_block": 0.10}],
        ]
        cal = learn_from_abm(refined, fast_details)
        # Średnia: (0.20 + 0.40) / (0.10 + 0.10) = 0.60 / 0.20 = 3.0 (clip max)
        assert cal.factors["h1"] == pytest.approx(3.0, abs=1e-3)

    def test_ema_smoothing_with_previous_calibration(self):
        """Nowa kalibracja jest wygładzana z poprzednią."""
        prev = HexCalibration(factors={"h1": 2.0}, epoch=1, n_samples=5)
        refined = [{
            "pareto_idx": 0,
            "configs": [{"h3_index": "h1", "type": "EVSE", "slots": 4}],
            "abm_metrics": {"station_metrics": {0: {
                "h3_index": "h1", "type": "EVSE",
                "customers_served": 70, "customers_rejected": 30,
            }}},
        }]
        fast_details = [[{"h3_index": "h1", "p_block": 0.10}]]
        # Raw factor = 3.0 (clipped max), smoothing=0.3:
        # new = 0.3 × 3.0 + 0.7 × 2.0 = 0.9 + 1.4 = 2.3
        cal = learn_from_abm(refined, fast_details, prev_calibration=prev, smoothing=0.3)
        assert cal.factors["h1"] == pytest.approx(2.3, rel=1e-3)
        assert cal.epoch == 2

    def test_empty_station_metrics_ignored(self):
        """Stacja z 0 klientów nie wpływa na kalibrację."""
        refined = [{
            "pareto_idx": 0,
            "configs": [{"h3_index": "h1", "type": "EVSE", "slots": 4}],
            "abm_metrics": {"station_metrics": {0: {
                "h3_index": "h1", "type": "EVSE",
                "customers_served": 0, "customers_rejected": 0,
            }}},
        }]
        fast_details = [[{"h3_index": "h1", "p_block": 0.10}]]
        cal = learn_from_abm(refined, fast_details)
        assert "h1" not in cal.factors


# ---------------------------------------------------------------------------
# Integracja: fast_evaluate_solution z kalibracją
# ---------------------------------------------------------------------------


class TestFastEvaluatorWithCalibration:
    @pytest.fixture
    def hex_df(self):
        return pd.DataFrame({
            "h3_index": ["881e2040e9fffff", "881e2040e1fffff"],
            "lat": [51.1, 51.11],
            "lng": [17.03, 17.04],
            "population": [1000, 1000],
            "density": [1000.0, 1000.0],
            "suitable": [True, True],
        })

    def test_calibration_reduces_demand_in_hot_hexagon(self, hex_df):
        """Heksagon z factor > 1 dostaje mniej popytu."""
        configs = [
            {"h3_index": "881e2040e9fffff", "type": "EVSE", "slots": 4},
            {"h3_index": "881e2040e1fffff", "type": "EVSE", "slots": 4},
        ]
        # Bez kalibracji: oba heksagony mają podobną atrakcyjność → podobny popyt
        no_cal = fast_evaluate_solution(configs, hex_df, daily_demand_total=1000)

        # Z kalibracją: hex1 jest "gorący" (factor=3) → powinien dostać mniej popytu
        cal = HexCalibration(factors={"881e2040e9fffff": 3.0})
        with_cal = fast_evaluate_solution(
            configs, hex_df, daily_demand_total=1000, calibration=cal,
        )

        # Details są posortowane po h3_index; znajdź rekordy
        def find_hex(details, h3):
            return next((d for d in details if d["h3_index"] == h3), None)

        d1_no = find_hex(no_cal["details"], "881e2040e9fffff")
        d1_with = find_hex(with_cal["details"], "881e2040e9fffff")

        assert d1_no["peak_arrivals"] > d1_with["peak_arrivals"], (
            "Heksagon z factor=3 powinien dostać mniej popytu niż bez kalibracji"
        )

    def test_no_calibration_equals_default(self, hex_df):
        """fast_evaluate bez kalibracji = z pustą kalibracją."""
        configs = [{"h3_index": "881e2040e9fffff", "type": "EVSE", "slots": 4}]
        no_cal = fast_evaluate_solution(configs, hex_df, daily_demand_total=1000)
        empty_cal = HexCalibration()
        with_empty = fast_evaluate_solution(
            configs, hex_df, daily_demand_total=1000, calibration=empty_cal,
        )
        assert no_cal["f1"] == with_empty["f1"]
        assert no_cal["f2"] == with_empty["f2"]
