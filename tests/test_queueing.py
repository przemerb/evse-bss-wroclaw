import math
import pytest

from backend.analytics.queueing import (
    erlang_c,
    mms_model,
    mmsn_model,
    evaluate_evse_queue,
    evaluate_bss_queue,
    evaluate_peak_scenario,
)


class TestErlangC:
    def test_erlang_c_zero_load(self):
        """Przy zerowym obciążeniu P(wait) = 0."""
        p = erlang_c(arrival_rate=0.0, service_rate=1.0, servers=2)
        assert p == pytest.approx(0.0, abs=1e-9)

    def test_erlang_c_high_load(self):
        """Przy obciążeniu bliskim 1 P(wait) → 1."""
        p = erlang_c(arrival_rate=1.9, service_rate=1.0, servers=2)
        assert p > 0.9

    def test_erlang_c_unstable(self):
        """Przy ρ >= 1 zwraca 1.0."""
        p = erlang_c(arrival_rate=3.0, service_rate=1.0, servers=2)
        assert p == 1.0


class TestMMSModel:
    def test_basic_metrics(self):
        qm = mms_model(arrival_rate=2.0, service_rate=1.0, servers=3)
        assert qm.model == "M/M/s"
        assert qm.servers == 3
        assert qm.utilization == pytest.approx(2 / 3, abs=1e-6)
        assert qm.p_block == 0.0  # M/M/s nie ma blokady

    def test_unstable_system(self):
        qm = mms_model(arrival_rate=5.0, service_rate=1.0, servers=3)
        assert qm.utilization >= 1.0
        assert math.isinf(qm.expected_wait_time_min)


class TestMMSNModel:
    def test_no_block_with_low_load(self):
        """Przy małym obciążeniu p_block ≈ 0."""
        qm = mmsn_model(arrival_rate=0.5, service_rate=1.0, servers=2, capacity=4)
        assert qm.p_block < 0.05
        assert qm.throughput == pytest.approx(0.5, rel=0.1)

    def test_block_with_high_load(self):
        """Przy dużym obciążeniu p_block > 0."""
        qm = mmsn_model(arrival_rate=5.0, service_rate=1.0, servers=2, capacity=4)
        assert qm.p_block > 0.1
        assert qm.throughput < qm.arrival_rate

    def test_capacity_equals_servers(self):
        """Jeśli capacity == servers (brak kolejki), każdy klient poza serwerem jest odrzucony."""
        qm = mmsn_model(arrival_rate=2.0, service_rate=1.0, servers=2, capacity=2)
        # Bez kolejki p_block = prawdopodobieństwo że system jest pełny (2 osoby)
        assert qm.p_block > 0.0


class TestEvaluateEVSEQueue:
    def test_typical_evse(self):
        qm = evaluate_evse_queue(station_slots=4, hourly_arrivals=8, charge_time_min=35.0)
        assert qm.model in ("M/M/s", "M/M/s/N")
        assert qm.servers == 4

    def test_max_queue(self):
        qm = evaluate_evse_queue(station_slots=2, hourly_arrivals=10, max_queue=4)
        assert qm.model == "M/M/s/N"
        assert qm.capacity == 6  # 2 + 4


class TestEvaluateBSSQueue:
    def test_typical_bss(self):
        qm = evaluate_bss_queue(station_slots=4, hourly_arrivals=20, swap_time_min=5.0)
        assert qm.servers == 4

    def test_no_batteries(self):
        qm = evaluate_bss_queue(station_slots=4, hourly_arrivals=10, n_charged_batteries=0)
        # Czas obsługi wydłużony do 45 min → niższe μ → wyższe opóźnienia
        assert qm.expected_wait_time_min > 0.0


class TestEvaluatePeakScenario:
    def test_evse_peak(self):
        qm = evaluate_peak_scenario(
            station_slots=4,
            station_type="EVSE",
            daily_demand=120,
            peak_hour_fraction=0.15,
        )
        # 15% z 120 = 18 klientów w szczycie
        assert qm.arrival_rate == pytest.approx(18 / 60, abs=1e-9)

    def test_bss_peak(self):
        qm = evaluate_peak_scenario(
            station_slots=2,
            station_type="BSS",
            daily_demand=200,
            peak_hour_fraction=0.15,
        )
        assert qm.servers == 2

    def test_invalid_type(self):
        with pytest.raises(ValueError):
            evaluate_peak_scenario(2, "UNKNOWN", 100)
