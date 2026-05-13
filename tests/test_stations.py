import pytest
from unittest.mock import MagicMock

import numpy as np

from backend.abm.stations import EVSEStationAgent, BSSStationAgent
from backend.config import B2G_DISCHARGE_THRESHOLD_SOC


@pytest.fixture
def mock_model():
    m = MagicMock()
    m.current_hour = 17.0  # peak hour
    return m


class TestEVSEStation:
    def test_init(self, mock_model):
        st = EVSEStationAgent(1, mock_model, "hex1", slots=4)
        assert st.slots == 4
        assert st.power_kw == 70.0
        assert len(st.queue) == 0

    def test_add_to_queue(self, mock_model):
        st = EVSEStationAgent(1, mock_model, "hex1", slots=2)
        driver = MagicMock()
        assert st.add_to_queue(driver) is True
        assert len(st.queue) == 1

    def test_queue_full(self, mock_model):
        st = EVSEStationAgent(1, mock_model, "hex1", slots=1)
        st.max_queue_length = 1
        st.hard_queue_limit = 1  # fizyczna pojemność parkingu = 1 (edge case)
        d1 = MagicMock()
        d2 = MagicMock()
        assert st.add_to_queue(d1) is True
        assert st.add_to_queue(d2) is False
        assert st.rejected_customers == 1

    def test_cc_cv_charging(self, mock_model):
        st = EVSEStationAgent(1, mock_model, "hex1", slots=1)
        driver = MagicMock()
        driver.current_soc = 0.85  # powyżej 80%
        driver.target_soc = 0.90
        driver.battery_capacity_kwh = 50.0
        st.in_service.append(driver)
        st.step()
        # Powyżej 80% moc spada do 25%
        assert driver.current_soc > 0.85

    def test_finish_service(self, mock_model):
        st = EVSEStationAgent(1, mock_model, "hex1", slots=1)
        driver = MagicMock()
        driver.current_soc = 0.85
        driver.target_soc = 0.80
        driver.finish_service = MagicMock()
        driver.battery_capacity_kwh = 50.0
        st.in_service.append(driver)
        st.step()
        assert driver.finish_service.called
        assert st.total_customers_served == 1


class TestBSSStation:
    def test_init(self, mock_model):
        st = BSSStationAgent(1, mock_model, "hex1", slots=4, n_batteries=13)
        assert st.n_batteries == 13
        assert len(st.batteries_soc) == 13
        assert all(s == 1.0 for s in st.batteries_soc)

    def test_b2g_sells_energy(self, mock_model):
        st = BSSStationAgent(1, mock_model, "hex1", slots=4, n_batteries=13)
        st.step()
        assert st.b2g_energy_sold_kwh > 0.0
        assert st.b2g_revenue_pln > 0.0

    def test_b2g_quota_limit(self, mock_model):
        st = BSSStationAgent(1, mock_model, "hex1", slots=4, n_batteries=13)
        total_capacity = 13 * 57.0
        max_allowed = total_capacity * 0.20  # B2G_MAX_DISCHARGE_FRACTION
        # Wykonaj wiele kroków
        for _ in range(200):
            st.step()
        assert st.b2g_energy_sold_kwh <= max_allowed + 1e-6

    def test_b2g_only_above_threshold(self, mock_model):
        st = BSSStationAgent(1, mock_model, "hex1", slots=4, n_batteries=13)
        st.batteries_soc = [0.4] * 13  # poniżej threshold
        st._b2g_quota_remaining = 1000.0
        st.step()
        # Brak sprzedaży bo SoC < 0.50
        assert st.b2g_energy_sold_kwh == 0.0

    def test_swap_reduces_queue(self, mock_model):
        st = BSSStationAgent(1, mock_model, "hex1", slots=4, n_batteries=13)
        driver = MagicMock()
        driver.current_soc = 0.20
        driver.service_time_remaining = 5
        driver.finish_service = MagicMock()
        st.queue.append(driver)
        st.step()
        assert len(st.queue) == 0
        assert driver in st.in_service

    def test_swap_with_no_charged_batteries(self, mock_model):
        st = BSSStationAgent(1, mock_model, "hex1", slots=4, n_batteries=13)
        st.batteries_soc = [0.5] * 13  # poniżej 0.75, brak gotowych
        driver = MagicMock()
        st.queue.append(driver)
        st.step()
        # Kierowca zostaje w kolejce bo nie ma naładowanych baterii
        assert len(st.queue) == 1

    def test_charging_batteries(self, mock_model):
        st = BSSStationAgent(1, mock_model, "hex1", slots=4, n_batteries=13)
        st.batteries_soc = [0.5] * 13
        st.step()
        # Baterie są ładowane
        assert all(s > 0.5 for s in st.batteries_soc)
