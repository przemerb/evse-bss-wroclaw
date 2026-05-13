import pytest
from unittest.mock import MagicMock

import numpy as np

from backend.abm.agents import DriverAgent, DriverState
from backend.abm.stations import EVSEStationAgent, BSSStationAgent


@pytest.fixture
def mock_model():
    m = MagicMock()
    m.rng = np.random.default_rng(42)
    m.stations = {}
    m.EVSE_CLASS = EVSEStationAgent
    m.BSS_CLASS = BSSStationAgent
    m.EVSE_PRICE_KWH = 2.50
    m.BSS_PRICE_KWH = 2.00
    m.BSS_SWAP_FEE = 15.0
    m.traffic_multiplier = 1.0
    m.get_travel_time_min = MagicMock(return_value=5.0)
    return m


class TestDriverStateMachine:
    def test_initial_state(self, mock_model):
        agent = DriverAgent("D1", mock_model, "origin", "dest")
        assert agent.state == DriverState.IDLE
        # SoC losowany z U[SOC_START_MIN, SOC_START_MAX]
        from backend.config import SOC_START_MIN, SOC_START_MAX
        assert SOC_START_MIN <= agent.current_soc <= SOC_START_MAX

    def test_rejected_when_no_stations(self, mock_model):
        mock_model.stations = {}
        agent = DriverAgent("D1", mock_model, "origin", "dest")
        agent.step()
        assert agent.state == DriverState.REJECTED

    def test_drive_to_station(self, mock_model):
        st = EVSEStationAgent(1, mock_model, "hex1", slots=4)
        mock_model.stations = {1: st}
        agent = DriverAgent("D1", mock_model, "origin", "hex1")
        agent.step()
        assert agent.state == DriverState.DRIVING_TO_STATION
        assert agent.drive_time_remaining > 0

    def test_finish_drive_arrives(self, mock_model):
        st = EVSEStationAgent(1, mock_model, "hex1", slots=4)
        mock_model.stations = {1: st}
        agent = DriverAgent("D1", mock_model, "origin", "hex1")
        agent.step()  # IDLE -> DRIVING
        agent.drive_time_remaining = 1
        agent.step()  # DRIVING -> WAITING (jeśli kolejka niepełna)
        assert agent.state in (DriverState.WAITING_IN_QUEUE, DriverState.REJECTED)

    def test_waiting_counts_time(self, mock_model):
        st = EVSEStationAgent(1, mock_model, "hex1", slots=4)
        mock_model.stations = {1: st}
        agent = DriverAgent("D1", mock_model, "origin", "hex1")
        agent.state = DriverState.WAITING_IN_QUEUE
        agent.queue_time_spent = 0
        agent.step()
        assert agent.queue_time_spent == 1

    def test_in_service_no_change(self, mock_model):
        agent = DriverAgent("D1", mock_model, "origin", "dest")
        agent.state = DriverState.IN_SERVICE
        agent.step()
        assert agent.state == DriverState.IN_SERVICE

    def test_finished_ignored(self, mock_model):
        agent = DriverAgent("D1", mock_model, "origin", "dest")
        agent.state = DriverState.FINISHED
        agent.total_trip_time_min = 10
        agent.step()
        assert agent.total_trip_time_min == 10  # nie zmienia się


class TestVoTDistribution:
    def test_vot_is_positive(self, mock_model):
        agent = DriverAgent("D1", mock_model, "origin", "dest")
        assert agent.vot >= 0.1

    def test_vot_around_mean(self, mock_model):
        """VoT powinien być w okolicach VOT_MEAN=0.53."""
        vots = []
        for i in range(100):
            a = DriverAgent(f"D{i}", mock_model, "o", "d")
            vots.append(a.vot)
        mean_vot = np.mean(vots)
        assert 0.3 < mean_vot < 0.8


class TestDriverServiceCosts:
    def test_bss_cost(self, mock_model):
        st = BSSStationAgent(1, mock_model, "hex1", slots=4, n_batteries=13)
        agent = DriverAgent("D1", mock_model, "origin", "dest")
        agent.battery_capacity_kwh = 50.0
        agent.target_soc = 0.8
        agent.target_station = st
        agent.start_service("BSS", swap_time=5)
        assert agent.total_cost_pln > 0.0
        assert agent.battery_degradation_cost == 0.5

    def test_evse_cost(self, mock_model):
        st = EVSEStationAgent(1, mock_model, "hex1", slots=4)
        agent = DriverAgent("D1", mock_model, "origin", "dest")
        agent.battery_capacity_kwh = 50.0
        agent.target_soc = 0.8
        agent.target_station = st
        agent.start_service("EVSE")
        assert agent.total_cost_pln > 0.0
        assert agent.battery_degradation_cost == 2.0
