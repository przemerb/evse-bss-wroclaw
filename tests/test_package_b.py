"""
Testy regresyjne dla Pakietu B (spójność z config.py — SINGLE SOURCE OF TRUTH).

Każdy test sprawdza, że zmiana wartości w config.py jest faktycznie honorowana
przez kod (a nie że stałe są zahardcodowane w module).
"""

from __future__ import annotations

from unittest.mock import MagicMock

import numpy as np
import pytest

from backend.abm.model import EVSEBSSModel
from backend.abm.stations import BSSStationAgent, EVSEStationAgent
from backend import config


# ---------------------------------------------------------------------------
# B1/B2 — Ceny w EVSEBSSModel pochodzą z configa
# ---------------------------------------------------------------------------


class TestModelPricesFromConfig:
    def test_evse_price_matches_config(self):
        assert EVSEBSSModel.EVSE_PRICE_KWH == config.EVSE_RETAIL_PRICE_KWH

    def test_bss_price_matches_config(self):
        assert EVSEBSSModel.BSS_PRICE_KWH == config.BSS_RETAIL_PRICE_KWH

    def test_swap_fee_matches_config(self):
        assert EVSEBSSModel.BSS_SWAP_FEE == config.BSS_SWAP_FEE_PLN


# ---------------------------------------------------------------------------
# B3 — EVSEStationAgent, BSSStationAgent używają parametrów z configa
# ---------------------------------------------------------------------------


@pytest.fixture
def mock_model():
    m = MagicMock()
    m.current_hour = 12.0  # poza peak — żeby B2G nie zakłócał
    return m


class TestStationDefaultsFromConfig:
    def test_evse_default_power(self, mock_model):
        st = EVSEStationAgent(1, mock_model, "hex1", slots=4)
        assert st.power_kw == config.EVSE_DEFAULT_POWER_KW

    def test_bss_default_battery_kwh(self, mock_model):
        st = BSSStationAgent(1, mock_model, "hex1", slots=4, n_batteries=13)
        assert st.battery_kwh == config.BSS_DEFAULT_BATTERY_KWH

    def test_bss_storage_charging_kw(self, mock_model):
        st = BSSStationAgent(1, mock_model, "hex1", slots=4, n_batteries=13)
        assert st.charging_power_kw == config.BSS_STORAGE_CHARGING_KW

    def test_max_queue_from_config(self, mock_model):
        st = EVSEStationAgent(1, mock_model, "hex1", slots=5)
        assert st.max_queue_length == 5 * config.MAX_QUEUE_MULTIPLIER


class TestCcCvCurve:
    """Krzywa ładowania CC-CV używa progu i ratio z configa."""

    def test_high_soc_triggers_reduced_power(self, mock_model):
        st = EVSEStationAgent(1, mock_model, "hex1", slots=1)
        driver = MagicMock()
        # SoC tuż nad progiem — moc ma spaść do CC_CV_POWER_RATIO × nominalna.
        driver.current_soc = config.CC_CV_THRESHOLD_SOC + 0.01
        driver.target_soc = 0.99
        driver.battery_capacity_kwh = 50.0
        st.in_service.append(driver)
        before = driver.current_soc
        st.step()
        # Przyrost SoC w 1 minucie przy mocy ograniczonej.
        expected_power = config.EVSE_DEFAULT_POWER_KW * config.CC_CV_POWER_RATIO
        expected_delta = (expected_power / 60.0) / driver.battery_capacity_kwh
        assert driver.current_soc == pytest.approx(before + expected_delta, rel=1e-6)


# ---------------------------------------------------------------------------
# B4 — BSS B2G inverter jest wspólny (a nie per-bateria)
# ---------------------------------------------------------------------------


class TestSharedB2GInverter:
    def test_b2g_power_bounded_by_inverter(self, monkeypatch):
        """W jednej minucie nie sprzedajemy więcej energii niż inverter przepuści."""
        # Wymuśmy peak hour.
        mock = MagicMock()
        mock.current_hour = 17.0  # peak

        st = BSSStationAgent(1, mock, "hex1", slots=4, n_batteries=10)
        # Wszystkie baterie pełne (> threshold).
        st.batteries_soc = [1.0] * 10
        # Ogromna quota — nie ona ma być ograniczeniem.
        st._b2g_quota_remaining = 1000.0

        st.step()

        max_possible_in_one_min = config.BSS_B2G_INVERTER_KW / 60.0
        # Z tolerancją zaokrągleń, ale bez luki większej niż budżet.
        assert st.b2g_energy_sold_kwh <= max_possible_in_one_min + 1e-9, (
            f"B2G sprzedało {st.b2g_energy_sold_kwh} kWh w minutę przy "
            f"inverter {config.BSS_B2G_INVERTER_KW} kW (max {max_possible_in_one_min})"
        )

    def test_b2g_stops_when_quota_exhausted(self):
        mock = MagicMock()
        mock.current_hour = 17.0

        st = BSSStationAgent(1, mock, "hex1", slots=4, n_batteries=10)
        # Sztucznie niska quota — jedna minuta ma ją wyczerpać.
        st._b2g_quota_remaining = 0.1

        st.step()

        assert st.b2g_energy_sold_kwh == pytest.approx(0.1, abs=1e-6)
        assert st._b2g_quota_remaining == pytest.approx(0.0, abs=1e-6)


# ---------------------------------------------------------------------------
# B3 — BSS_BATTERY_READY_SOC
# ---------------------------------------------------------------------------


class TestBssBatteryReadySoc:
    def test_swap_only_batteries_above_ready_soc(self):
        mock = MagicMock()
        mock.current_hour = 12.0  # poza peak

        st = BSSStationAgent(1, mock, "hex1", slots=2, n_batteries=5)
        # Baterie na tyle nisko, że nawet po 1 minucie ładowania nie osiągną progu.
        # SoC increase/min ≈ (BSS_STORAGE_CHARGING_KW/60) / BSS_DEFAULT_BATTERY_KWH ≈ 0.0146.
        # Ustawiamy na 0.73 → po step() będzie ~0.7446 < 0.75.
        st.batteries_soc = [0.73] * 5
        driver = MagicMock()
        st.queue.append(driver)
        st.step()
        # Brak gotowej baterii — kierowca nie został obsłużony.
        assert len(st.queue) == 1
        assert len(st.in_service) == 0

    def test_swap_proceeds_at_ready_soc(self):
        mock = MagicMock()
        mock.current_hour = 12.0

        st = BSSStationAgent(1, mock, "hex1", slots=2, n_batteries=5)
        # Jedna bateria dokładnie na progu gotowości.
        st.batteries_soc = [0.3, 0.3, config.BSS_BATTERY_READY_SOC, 0.3, 0.3]

        driver = MagicMock()
        driver.current_soc = 0.2
        driver.service_time_remaining = 5
        driver.finish_service = MagicMock()
        st.queue.append(driver)
        st.step()
        # Swap się zaczął.
        assert len(st.queue) == 0
        assert driver in st.in_service


# ---------------------------------------------------------------------------
# B6 — NSGA2 warm-start czyta ratio BSS z configa
# ---------------------------------------------------------------------------


class TestWarmStartConfig:
    def test_warmstart_constants_are_in_sensible_range(self):
        # Nie jesteśmy w stanie łatwo mockować np.random.rand w GreedyIntegerSampling,
        # ale sprawdzamy że stałe istnieją i mają sens.
        assert 0.0 <= config.NSGA2_WARMSTART_BSS_RATIO <= 1.0
        assert config.NSGA2_WARMSTART_SLOTS_MIN >= 2
        assert config.NSGA2_WARMSTART_SLOTS_MAX <= 8
        assert config.NSGA2_WARMSTART_SLOTS_MIN <= config.NSGA2_WARMSTART_SLOTS_MAX

    def test_greedy_sampling_uses_config_ratio(self, monkeypatch):
        from backend.nsga2.optimizer import GreedyIntegerSampling

        captured_rand_calls = []
        # Wymusimy sekwencję wywołań rand(): wszystkie mają być < ratio
        # więc wszystkie stacje z warm-startu będą BSS.
        monkeypatch.setattr(
            "numpy.random.rand",
            lambda: (captured_rand_calls.append(1) or 0.0),
        )
        # Sekwencja randint — deterministycznie zwracamy MIN slotów.
        monkeypatch.setattr(
            "numpy.random.randint",
            lambda a, b=None: a if b is None else a,
        )

        # Fake problem
        class FakeProblem:
            import pandas as pd
            hex_df = pd.DataFrame({"h3_index": ["h1", "h2", "h3"], "population": [100, 50, 10], "density": [1, 1, 1]})
            suitable_hexagons = ["h1", "h2", "h3"]
            n_max = 2
            n_hex = 3

        sampler = GreedyIntegerSampling(greedy_ratio=1.0)
        X = np.zeros((1, 4 * 2), dtype=int)

        # Wywołanie _do (pymoo zwykle woła przez super()._do, a tu prosto):
        # Trick: super()._do w GreedyIntegerSampling dziedziczy z IntegerRandomSampling,
        # którego _do wymaga pełnego pymoo Problem. Dlatego patch'ujemy super().
        import backend.nsga2.optimizer as opt_module
        monkeypatch.setattr(
            opt_module.IntegerRandomSampling, "_do", lambda self, prob, n, **kw: X
        )

        result = sampler._do(FakeProblem(), 1)
        # Wszystkie aktywne stacje mają typ=1 (BSS)
        for j in range(2):
            if result[0, j * 4] == 1:  # is_active
                assert result[0, j * 4 + 2] == 1, "warmstart powinien dawać BSS przy rand()=0"
