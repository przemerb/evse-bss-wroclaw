"""
Testy dla hybrydowej implementacji bounded rationality w ABM:
- Opcja 1 (rejection penalty) — ZOSTAJE w Warstwie 1 (fast_evaluator, nie tu)
- Opcja 3 (rerouting + reneging) — testowane niżej
- Opcja 4 (CPT / patience threshold) — testowane niżej

Referencje literaturowe:
- Wang et al. 2020: Cumulative Prospect Theory for EV charging
- Tarar et al. 2023: patience zależne od SoC
- Nicholas 2019 / Smart 2017: empiryczne rozkłady akceptowalnego czasu oczekiwania
"""

import pytest
from unittest.mock import MagicMock
import numpy as np

from backend.abm.agents import DriverAgent, DriverState
from backend.abm.stations import EVSEStationAgent, BSSStationAgent
from backend.config import (
    PATIENCE_MIN_COMFORT,
    PATIENCE_MIN_CRITICAL,
    PATIENCE_MIN_LOW,
    PATIENCE_MIN_MEDIUM,
    PATIENCE_SOC_COMFORT,
    PATIENCE_SOC_CRITICAL,
    PATIENCE_SOC_LOW,
    RENEGING_PATIENCE_RATIO,
)


@pytest.fixture
def mock_model():
    """Model mock z podstawowymi atrybutami wymaganymi przez DriverAgent / stacje."""
    m = MagicMock()
    m.rng = np.random.default_rng(42)
    m.current_hour = 17.0
    m.EVSE_PRICE_KWH = 2.3
    m.BSS_PRICE_KWH = 2.1
    m.BSS_SWAP_FEE = 15.0
    m.EVSE_CLASS = EVSEStationAgent
    m.BSS_CLASS = BSSStationAgent
    m.get_travel_time_min = MagicMock(return_value=5.0)
    return m


# ═══════════════════════════════════════════════════════════════════════════
# 1. CPT: patience jako funkcja SoC
# ═══════════════════════════════════════════════════════════════════════════


class TestPatienceByCPT:
    """Patience threshold skaluje się odwrotnie do SoC."""

    def test_critical_soc_has_highest_patience(self):
        """SoC < CRITICAL → desperacki kierowca akceptuje długie kolejki."""
        p = DriverAgent._compute_patience(0.05)
        assert p == PATIENCE_MIN_CRITICAL
        assert p >= 120  # co najmniej 2h

    def test_low_soc_has_high_patience(self):
        p = DriverAgent._compute_patience(0.15)
        assert p == PATIENCE_MIN_LOW

    def test_medium_soc_has_medium_patience(self):
        p = DriverAgent._compute_patience(0.30)
        assert p == PATIENCE_MIN_MEDIUM

    def test_comfort_soc_has_lowest_patience(self):
        """SoC >= COMFORT → ma alternatywy, szybko balkuje."""
        p = DriverAgent._compute_patience(0.50)
        assert p == PATIENCE_MIN_COMFORT
        assert p <= 30  # najbliżej granicy akceptowalnej

    def test_monotonicity(self):
        """Patience maleje monotonicznie z SoC."""
        p_critical = DriverAgent._compute_patience(0.05)
        p_low = DriverAgent._compute_patience(0.15)
        p_med = DriverAgent._compute_patience(0.30)
        p_comfort = DriverAgent._compute_patience(0.50)
        assert p_critical >= p_low >= p_med >= p_comfort

    def test_driver_init_sets_patience(self, mock_model):
        """DriverAgent.__init__ ustawia patience_min na podstawie SoC."""
        driver = DriverAgent("D1", mock_model, "o", "d")
        assert hasattr(driver, "patience_min")
        assert driver.patience_min > 0
        # Patience odpowiada zakresowi SoC startowego
        expected = DriverAgent._compute_patience(driver.current_soc)
        assert driver.patience_min == expected


# ═══════════════════════════════════════════════════════════════════════════
# 2. Soft balking: probabilistyczne odrzucenie przy długiej kolejce
# ═══════════════════════════════════════════════════════════════════════════


class TestSoftBalking:
    """Balking = kierowca nie dołącza do kolejki gdy est_wait >> patience."""

    def test_driver_with_high_patience_joins_long_queue(self, mock_model):
        """Krytyczny kierowca (patience=180) dołącza mimo długiej kolejki."""
        st = EVSEStationAgent(1, mock_model, "hex1", slots=2)
        # Wypełnij kolejkę kilkoma agentami (ale poniżej hard cap)
        for _ in range(3):
            st.queue.append(MagicMock())

        # Krytyczny kierowca — patience 180 min, akceptuje kolejkę
        driver = MagicMock()
        driver.patience_min = 180.0
        driver.target_soc = 0.8
        driver.current_soc = 0.05
        driver.battery_capacity_kwh = 57.0

        # Wymuszamy deterministyczny rng (MagicMock) dla powtarzalności testu
        rng_mock = MagicMock()
        rng_mock.random = MagicMock(return_value=0.5)
        mock_model.rng = rng_mock
        success = st.add_to_queue(driver)
        assert success is True  # Krytyczny zostaje
        assert st.balked_customers == 0

    def test_driver_with_low_patience_balks_at_long_queue(self, mock_model):
        """Komfortowy kierowca (patience=15) balkuje przy długiej kolejce."""
        st = EVSEStationAgent(1, mock_model, "hex1", slots=2)
        # Długa kolejka: 10 agentów × ~20 min / 2 slots = 100 min oczekiwania
        for _ in range(10):
            st.queue.append(MagicMock())

        driver = MagicMock()
        driver.patience_min = 15.0  # komfort
        driver.target_soc = 0.8
        driver.current_soc = 0.5
        driver.battery_capacity_kwh = 57.0

        # Rng zwraca 0.01 → zawsze balkuje przy wysokim ratio
        rng_mock = MagicMock()
        rng_mock.random = MagicMock(return_value=0.01)
        mock_model.rng = rng_mock
        success = st.add_to_queue(driver)
        assert success is False
        assert st.balked_customers == 1
        assert driver._rejection_reason == "impatience"

    def test_empty_queue_never_balks(self, mock_model):
        """Pusta kolejka = 0 min oczekiwania → zawsze dołącza."""
        st = EVSEStationAgent(1, mock_model, "hex1", slots=2)
        driver = MagicMock()
        driver.patience_min = 15.0
        driver.target_soc = 0.8
        driver.current_soc = 0.5
        driver.battery_capacity_kwh = 57.0

        assert st.add_to_queue(driver) is True
        assert st.balked_customers == 0

    def test_hard_cap_always_rejects(self, mock_model):
        """Gdy kolejka przekroczy hard_queue_limit → odrzut niezależnie od patience."""
        st = EVSEStationAgent(1, mock_model, "hex1", slots=1)
        st.hard_queue_limit = 2
        # Zapełnij kolejkę do hard cap
        for _ in range(2):
            st.queue.append(MagicMock())

        # Nawet desperat z nieskończoną patience nie zmieści się
        driver = MagicMock()
        driver.patience_min = 10000.0
        driver.target_soc = 0.8
        driver.current_soc = 0.01
        driver.battery_capacity_kwh = 57.0

        success = st.add_to_queue(driver)
        assert success is False
        assert driver._rejection_reason == "physical_capacity"


# ═══════════════════════════════════════════════════════════════════════════
# 3. BSS service time estimation (dla balking)
# ═══════════════════════════════════════════════════════════════════════════


class TestBSSServiceEstimation:
    def test_all_batteries_ready_gives_fast_estimate(self, mock_model):
        """Gdy wszystkie baterie naładowane → ~5 min swap."""
        st = BSSStationAgent(1, mock_model, "hex1", slots=2, n_batteries=5)
        # Wszystkie baterie pełne (default)
        est = st._estimate_service_time_min(MagicMock())
        assert est <= 5.5

    def test_no_ready_batteries_gives_slow_estimate(self, mock_model):
        """Brak naładowanych baterii → długi czas (oczekiwanie na ładowanie)."""
        st = BSSStationAgent(1, mock_model, "hex1", slots=2, n_batteries=5)
        # Rozładuj wszystkie baterie poniżej progu gotowości
        st.batteries_soc = [0.3] * 5
        est = st._estimate_service_time_min(MagicMock())
        assert est >= 30.0  # powinno być znacznie dłuższe niż 5 min swap


# ═══════════════════════════════════════════════════════════════════════════
# 4. Reneging: opuszczanie kolejki po przekroczeniu patience
# ═══════════════════════════════════════════════════════════════════════════


class TestReneging:
    """Kierowca w kolejce rewaliduje po patience × RENEGING_PATIENCE_RATIO."""

    def test_reneging_requires_alternative_station(self, mock_model):
        """Bez alternatywy — kierowca NIE reneguje (lepiej czekać niż utknąć)."""
        st1 = EVSEStationAgent(1, mock_model, "hex1", slots=2)
        # Tylko jedna stacja w modelu
        mock_model.stations = {1: st1}

        driver = DriverAgent("D1", mock_model, "o", "d")
        driver.target_station = st1
        driver.state = DriverState.WAITING_IN_QUEUE
        st1.queue.append(driver)

        # Ustaw patience tak, żeby _try_reneging się uruchomił
        driver.patience_min = 5.0
        driver.queue_time_spent = int(5.0 * RENEGING_PATIENCE_RATIO) + 1

        driver._try_reneging()
        # Driver wciąż w kolejce — nie ma alternatywy
        assert driver.state == DriverState.WAITING_IN_QUEUE
        assert driver in st1.queue

    def test_reneging_switches_to_alternative(self, mock_model):
        """Z alternatywą — kierowca opuszcza kolejkę i jedzie do nowej stacji."""
        st1 = EVSEStationAgent(1, mock_model, "hex1", slots=2)
        st2 = EVSEStationAgent(2, mock_model, "hex2", slots=4)
        mock_model.stations = {1: st1, 2: st2}

        driver = DriverAgent("D1", mock_model, "o", "d")
        driver.target_station = st1
        driver.state = DriverState.WAITING_IN_QUEUE
        driver.current_h3 = "hex1"
        st1.queue.append(driver)

        # Wymuś reneging: queue_time_spent > patience × ratio
        driver.patience_min = 5.0
        driver.queue_time_spent = 10

        driver._try_reneging()

        # Driver opuścił st1 i jedzie do st2 (lub gdziekolwiek innym)
        assert driver.state == DriverState.DRIVING_TO_STATION
        assert driver not in st1.queue
        assert st1.reneged_customers == 1
        assert driver._reneged_count == 1

    def test_reneged_count_increments(self, mock_model):
        """Każde pomyślne reneging zwiększa licznik."""
        st1 = EVSEStationAgent(1, mock_model, "hex1", slots=2)
        st2 = EVSEStationAgent(2, mock_model, "hex2", slots=4)
        mock_model.stations = {1: st1, 2: st2}

        driver = DriverAgent("D1", mock_model, "o", "d")
        driver.target_station = st1
        driver.state = DriverState.WAITING_IN_QUEUE
        driver.current_h3 = "hex1"
        st1.queue.append(driver)

        driver.patience_min = 5.0
        driver.queue_time_spent = 10

        driver._try_reneging()
        assert driver._reneged_count == 1


# ═══════════════════════════════════════════════════════════════════════════
# 5. Rejection breakdown — przyczyny odrzucenia są trackowane
# ═══════════════════════════════════════════════════════════════════════════


class TestRejectionBreakdown:
    """Powód odrzucenia (`_rejection_reason`) jest zapisywany w każdym scenariuszu."""

    def test_out_of_range_when_no_reachable_station(self, mock_model):
        """Brak stacji w zasięgu → REJECTED z reason=out_of_range."""
        # Żadnej stacji nie da się osiągnąć (zawsze inf)
        mock_model.stations = {}
        mock_model.get_travel_time_min = MagicMock(return_value=float("inf"))

        driver = DriverAgent("D1", mock_model, "o", "d")
        driver.current_soc = 0.05  # krytyczny — ale stacji nie ma
        driver._make_decision()

        assert driver.state == DriverState.REJECTED
        assert driver._rejection_reason == "out_of_range"

    def test_exhausted_retries_after_repeated_rejections(self, mock_model):
        """Po 3 próbach wszystkie stacje odrzuciły → reason=exhausted_retries."""
        st1 = EVSEStationAgent(1, mock_model, "hex1", slots=1)
        st1.hard_queue_limit = 0
        st2 = EVSEStationAgent(2, mock_model, "hex2", slots=1)
        st2.hard_queue_limit = 0
        st3 = EVSEStationAgent(3, mock_model, "hex3", slots=1)
        st3.hard_queue_limit = 0
        mock_model.stations = {1: st1, 2: st2, 3: st3}
        mock_model.get_travel_time_min = MagicMock(return_value=1.0)

        driver = DriverAgent("D1", mock_model, "o", "d")
        driver.max_retries = 3
        # Ustaw target
        driver.target_station = st1
        driver.drive_time_remaining = 0

        # Pierwsza próba → odrzucenie → druga stacja → odrzucenie → trzecia → REJECTED
        driver._arrive_at_station()
        # Teraz driver jedzie do innej stacji lub został odrzucony
        # Pętla aż będzie REJECTED albo DRIVING (iterujemy)
        for _ in range(5):
            if driver.state == DriverState.REJECTED:
                break
            if driver.state == DriverState.DRIVING_TO_STATION:
                driver.drive_time_remaining = 0
                driver._arrive_at_station()

        assert driver.state == DriverState.REJECTED
        assert driver._rejection_reason == "exhausted_retries"
