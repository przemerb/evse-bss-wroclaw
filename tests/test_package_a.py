"""
Testy regresyjne dla Pakietu A (szybkie poprawki po audycie).

Każdy test dokumentuje, które zachowanie zostało utwardzone:
A1 — DuplicateRepair clampuje wszystkie geny, nie tylko sloty
A2 — VoT nigdy nie jest ujemny ani bliski zera
A3 — shuffle w ABM używa self.rng (reprodukowalność)
A4 — origin == destination retry while (limit prób)
A5 — fast_evaluate dla małego peak_arrivals nie dzieli przez 0
A6 — fast_evaluate_solution nie akceptuje już include_opex_and_v2g
A7 — importy posprzątane (nie sanity-sprawdzany tutaj bo to lint task)
"""

from __future__ import annotations

from unittest.mock import MagicMock

import numpy as np
import pandas as pd
import pytest

from backend.abm.agents import DriverAgent
from backend.abm.stations import EVSEStationAgent, BSSStationAgent
from backend.nsga2.fast_evaluator import (
    evaluate_station_queue_metrics,
    fast_evaluate_solution,
)


# ---------------------------------------------------------------------------
# A1 — DuplicateRepair: clamp wszystkich genów
# ---------------------------------------------------------------------------


class TestDuplicateRepairClamp:
    def test_repair_clamps_out_of_range_hex_index(self):
        from backend.nsga2.optimizer import DuplicateRepair

        # Problem z n_max=3 stacji, n_hex=5 suitable
        class FakeProblem:
            n_max = 3
            n_hex = 5

        repair = DuplicateRepair()
        # Chromosom z rozwalonymi wartościami po mutacji:
        # - is_active = -1 (za mały) i 3 (za duży)
        # - hex_index = 99 (poza zakresem) i -7 (ujemny)
        # - st_type = 5
        # - n_slots = 100
        Z = np.array([
            [-1, 99, 5, 100,     # stacja 1
              3, -7, -3, -5,     # stacja 2
              1, 2, 0, 4],       # stacja 3 (w zakresie)
        ], dtype=float)

        repaired = repair._do(FakeProblem(), Z)

        # is_active ∈ {0, 1}
        assert repaired[0, 0] in (0, 1)
        assert repaired[0, 4] in (0, 1)
        assert repaired[0, 8] in (0, 1)
        # hex_index ∈ [0, 4]
        for j in range(3):
            assert 0 <= int(repaired[0, j * 4 + 1]) <= 4
        # st_type ∈ {0, 1}
        for j in range(3):
            assert repaired[0, j * 4 + 2] in (0, 1)
        # n_slots ∈ [2, 8]
        for j in range(3):
            assert 2 <= int(repaired[0, j * 4 + 3]) <= 8

    def test_repair_deactivates_duplicates(self):
        from backend.nsga2.optimizer import DuplicateRepair

        class FakeProblem:
            n_max = 3
            n_hex = 10

        repair = DuplicateRepair()
        # Trzy aktywne stacje na tym samym hex_index=7 → dwie muszą zostać dezaktywowane.
        Z = np.array([
            [1, 7, 0, 4,
             1, 7, 1, 5,
             1, 7, 0, 6],
        ], dtype=float)
        repaired = repair._do(FakeProblem(), Z)
        actives = [int(repaired[0, j * 4]) for j in range(3)]
        assert sum(actives) == 1


# ---------------------------------------------------------------------------
# A2 — VoT nie jest ujemny
# ---------------------------------------------------------------------------


@pytest.fixture
def mock_model():
    m = MagicMock()
    # Generator który zawsze zwraca silnie ujemną wartość dla normal()
    # tak żeby sprawdzić zabezpieczenie clipping.
    m.rng = MagicMock()
    m.rng.normal = MagicMock(return_value=-5.0)
    m.stations = {}
    m.EVSE_CLASS = EVSEStationAgent
    m.BSS_CLASS = BSSStationAgent
    m.traffic_multiplier = 1.0
    return m


class TestVoTClip:
    def test_vot_never_negative_even_with_malicious_rng(self, mock_model):
        agent = DriverAgent("D1", mock_model, "o", "d")
        assert agent.vot >= 0.1

    def test_explicit_negative_vot_is_also_clipped(self, mock_model):
        agent = DriverAgent(
            "D3", mock_model, "o", "d",
            vot_pln_per_min=-1.5,
        )
        assert agent.vot >= 0.1


# ---------------------------------------------------------------------------
# A3 — shuffle używa self.rng
# ---------------------------------------------------------------------------


class TestRngShuffle:
    def test_model_does_not_import_top_level_random(self):
        """Najprostszy regression guard — plik model.py nie może importować
        globalnego modułu random, bo wtedy byłoby ryzyko powrotu do
        random.shuffle (poza seedem)."""
        import inspect
        import backend.abm.model as model_module

        src = inspect.getsource(model_module)
        # Sprawdzamy, że w module nie ma już samodzielnego `import random`
        # (poza stringami/komentarzami — ale to jest heurystyka).
        assert "import random" not in src
        assert "random.shuffle" not in src


# ---------------------------------------------------------------------------
# A5 — fast_evaluate przeżywa małe peak_arrivals
# ---------------------------------------------------------------------------


class TestSmallPeakArrivals:
    def test_evse_with_tiny_arrivals_does_not_crash(self):
        conf = {"type": "EVSE", "slots": 4, "batteries": 0, "h3_index": "x"}
        # peak_arrivals = 0.05 → przy old kodzie int(0.05/0.15) = 0, daily_demand=0
        qm, costs = evaluate_station_queue_metrics(
            conf, peak_arrivals=0.05, avg_drive_time_min=1.0
        )
        # Wszystkie koszty muszą być skończone
        assert all(np.isfinite(v) for v in costs.values()), costs
        assert 0.0 <= qm.p_block <= 1.0

    def test_bss_with_tiny_arrivals_does_not_crash(self):
        conf = {"type": "BSS", "slots": 2, "batteries": 7, "h3_index": "x"}
        qm, costs = evaluate_station_queue_metrics(
            conf, peak_arrivals=0.01, avg_drive_time_min=1.0
        )
        assert all(np.isfinite(v) for v in costs.values()), costs


# ---------------------------------------------------------------------------
# A6 — fast_evaluate_solution bez include_opex_and_v2g
# ---------------------------------------------------------------------------


class TestDeadParamRemoved:
    def test_include_opex_and_v2g_is_not_accepted(self):
        hex_df = pd.DataFrame({
            "h3_index": ["881e2040e9fffff"],
            "lat": [51.1], "lng": [17.03],
            "population": [1000], "density": [1000.0],
            "suitable": [True],
        })
        configs = [{"h3_index": "881e2040e9fffff", "type": "EVSE", "slots": 4}]

        with pytest.raises(TypeError):
            fast_evaluate_solution(
                configs, hex_df, daily_demand_total=500, include_opex_and_v2g=True
            )


# ---------------------------------------------------------------------------
# A4 — brak nieskończonej pętli przy dominującym rozkładzie dest
# ---------------------------------------------------------------------------


class TestOriginDestinationRetry:
    def test_model_skips_agent_when_all_dests_equal_origin(self, monkeypatch):
        """Skrajny przypadek: jeden h3 z probability=1 w origin i destination.

        Retry while musi zakończyć się po max_tries, a agent ma być pominięty
        (nie spawn'owany w nieskończoność).
        """
        hex_df = pd.DataFrame({
            "h3_index": ["881e2040e9fffff"],
            "lat": [51.1],
            "lng": [17.03],
            "population": [1],
            "density": [1.0],
            "suitable": [True],
            "graph_node_id": [1],
            "attractor_score": [1.0],
        })
        configs = [{"h3_index": "881e2040e9fffff", "type": "EVSE", "slots": 4}]

        try:
            from backend.abm.model import EVSEBSSModel

            model = EVSEBSSModel(
                hex_df=hex_df,
                station_configs=configs,
                daily_demand_total=1000,
                rng=np.random.default_rng(42),
            )
        except RuntimeError as exc:
            pytest.skip(f"Brak cache'u O-D: {exc}")

        # Forsujemy Poisson spawn > 0, żeby step() wszedł w pętlę for
        def mock_poisson(_):
            return 3  # 3 agenty do wygenerowania

        model.rng = MagicMock()
        model.rng.poisson = mock_poisson
        model.rng.choice = MagicMock(return_value="881e2040e9fffff")
        model.rng.random = MagicMock(return_value=0.5)
        model.rng.normal = MagicMock(return_value=57.0)
        model.rng.shuffle = lambda x: None

        before = len(model.abm_agents)
        model.step()  # musi wrócić bez zawieszenia
        after = len(model.abm_agents)

        # Żaden kierowca nie został dodany (origin == dest → skip),
        # ale stacja była już w abm_agents więc after == before.
        drivers_added = sum(
            1 for a in model.abm_agents
            if isinstance(a, DriverAgent)
        )
        assert drivers_added == 0
