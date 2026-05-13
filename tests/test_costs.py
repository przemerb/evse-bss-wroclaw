import pytest

from backend.analytics.costs import (
    EVSEStation,
    BSSStation,
    HybridStation,
    compute_capex_evse,
    compute_capex_bss,
    compute_capex_hybrid,
    compute_total_capex,
    compute_daily_opex_evse,
    compute_daily_opex_bss,
    compute_solution_costs,
    npv_annuity_factor,
    compute_npv_costs,
)
from backend.config import EVSE_CAPEX_PER_SLOT, BSS_CAPEX_BASE


class TestEVSEStation:
    def test_service_time(self):
        st = EVSEStation(h3_index="test", n_slots=4, power_kw=70.0)
        # 57 kWh * 0.6 / 70 kW * 60 min
        assert st.service_time_min > 20.0
        assert st.service_time_min < 35.0


class TestBSSStation:
    def test_default_soc(self):
        st = BSSStation(h3_index="test", n_swap_slots=4, n_batteries=13)
        assert len(st.battery_soc) == 13
        assert all(s == 1.0 for s in st.battery_soc)

    def test_n_charged(self):
        st = BSSStation(h3_index="test", n_swap_slots=4, n_batteries=13)
        assert st.n_charged == 13
        st.battery_soc[0] = 0.5
        assert st.n_charged == 12


class TestComputeCapex:
    def test_evse(self):
        st = EVSEStation(h3_index="test", n_slots=4)
        assert compute_capex_evse(st) == 4 * EVSE_CAPEX_PER_SLOT

    def test_bss(self):
        st = BSSStation(h3_index="test", n_swap_slots=4, n_batteries=13)
        cost = compute_capex_bss(st)
        assert cost > BSS_CAPEX_BASE
        assert cost == pytest.approx(BSS_CAPEX_BASE + 13 * 57 * 1300, abs=1)

    def test_hybrid_savings(self):
        evse = EVSEStation(h3_index="test", n_slots=2)
        bss = BSSStation(h3_index="test", n_swap_slots=2, n_batteries=10)
        hybrid = HybridStation(h3_index="test", evse=evse, bss=bss)
        raw = compute_capex_evse(evse) + compute_capex_bss(bss)
        savings = raw * 0.20
        assert compute_capex_hybrid(hybrid) == pytest.approx(raw - savings, abs=1)


class TestComputeTotalCapex:
    def test_mixed(self):
        stations = [
            EVSEStation("a", 4),
            BSSStation("b", 4, 13),
        ]
        result = compute_total_capex(stations)
        assert result["n_stations"] == 2
        assert result["total_capex_pln"] > 0


class TestDailyOpexEVSE:
    def test_zero_customers(self):
        st = EVSEStation("a", 4)
        opex = compute_daily_opex_evse(st, daily_customers=0)
        assert opex["energy_cost_pln"] == 0.0

    def test_positive(self):
        st = EVSEStation("a", 4)
        opex = compute_daily_opex_evse(st, daily_customers=10)
        assert opex["energy_cost_pln"] > 0.0
        assert opex["energy_kwh"] > 0.0


class TestDailyOpexBSS:
    def test_net_cost(self):
        st = BSSStation("a", 4, 13)
        opex = compute_daily_opex_bss(st, daily_customers=10)
        assert "net_opex_pln" in opex
        assert opex["charging_cost_pln"] > 0.0


class TestNPVAnnuity:
    def test_zero_rate(self):
        assert npv_annuity_factor(0.0, 5) == 5.0

    def test_positive_rate(self):
        a = npv_annuity_factor(0.06, 5)
        # (1 - 1.06^-5) / 0.06
        assert a == pytest.approx(4.21236, abs=1e-4)


class TestComputeNPV:
    def test_basic(self):
        stations = [EVSEStation("a", 4)]
        demand = {"a": 10}
        result = compute_npv_costs(stations, demand)
        assert result["npv_total_pln"] > result["npv_capex_pln"]
        assert result["annuity_factor"] > 0.0
