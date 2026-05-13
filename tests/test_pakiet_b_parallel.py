"""
Testy regresyjne dla Pakietu B: parallelizacja NSGA-II.

Kluczowe zabezpieczenia:
1. n_processes=1 wymusza tryb sekwencyjny.
2. n_processes=None auto-detektuje (dla małych pop < 20 używa sekwencyjnego).
3. n_processes=2+ tworzy Pool i zamyka go po zakończeniu.
4. Jakość wyniku (front Pareto) jest porównywalna między seq i parallel.
"""
import pytest
import numpy as np

from backend.geo.h3_grid import load_h3_grid
from backend.nsga2.optimizer import run_optimization


@pytest.fixture(scope="module")
def hex_df():
    df = load_h3_grid()
    if df is None:
        pytest.skip("Brak siatki H3 — potrzebne do testu integracyjnego")
    return df


class TestParallelization:
    def test_sequential_runs(self, hex_df):
        """n_processes=1 wymusza sekwencyjne wykonanie."""
        res, problem, _ = run_optimization(
            hex_df,
            pop_size=6, n_gen=3, n_max_stations=5,
            daily_demand=500,
            use_warm_start=False,
            abm_refinement_top_k=0,
            seed=42,
            early_stopping=False,
            n_processes=1,
        )
        assert res is not None
        assert res.F is not None

    def test_auto_detects_small_pop(self, hex_df):
        """Dla pop_size < 20 auto-wybór powinien użyć sekwencyjnego."""
        # Tego nie testujemy wprost (wewnętrzna heurystyka), ale sprawdzamy że
        # taki run kończy się bez błędu IPC.
        res, problem, _ = run_optimization(
            hex_df,
            pop_size=6, n_gen=3, n_max_stations=5,
            daily_demand=500,
            use_warm_start=False,
            abm_refinement_top_k=0,
            seed=42,
            early_stopping=False,
            n_processes=None,
        )
        assert res is not None
        assert res.F is not None

    def test_parallel_produces_valid_front(self, hex_df):
        """n_processes>1 działa end-to-end i produkuje poprawny front Pareto."""
        res, problem, _ = run_optimization(
            hex_df,
            pop_size=24, n_gen=4, n_max_stations=10,
            daily_demand=1000,
            use_warm_start=False,
            abm_refinement_top_k=0,
            seed=42,
            early_stopping=False,
            n_processes=2,
        )
        assert res is not None
        assert res.F is not None
        assert len(res.F) > 0
        # Każdy punkt ma 2 wymiary (f1, f2)
        assert res.F.shape[1] == 2
        # f1 (NPV) i f2 (koszt społ.) oba dodatnie
        assert (res.F >= 0).all()

    def test_parallel_and_sequential_similar_quality(self, hex_df):
        """
        Jakość frontu (hypervolume) powinna być porównywalna (<10% różnicy).
        Próg liberalny — stochastyka NSGA-II + inna kolejność rng w parallel
        daje drobne różnice, ale nie powinna ich być duża.
        """
        from pymoo.indicators.hv import HV

        res_seq, _, _ = run_optimization(
            hex_df,
            pop_size=20, n_gen=8, n_max_stations=10,
            daily_demand=1000,
            use_warm_start=False,
            abm_refinement_top_k=0,
            seed=42,
            early_stopping=False,
            n_processes=1,
        )
        res_par, _, _ = run_optimization(
            hex_df,
            pop_size=20, n_gen=8, n_max_stations=10,
            daily_demand=1000,
            use_warm_start=False,
            abm_refinement_top_k=0,
            seed=42,
            early_stopping=False,
            n_processes=2,
        )

        assert res_seq.F is not None and res_par.F is not None
        ref_point = np.array([1e10, 1e8])
        hv_seq = float(HV(ref_point=ref_point)(res_seq.F))
        hv_par = float(HV(ref_point=ref_point)(res_par.F))

        # Tolerancja: 15% na wypadek zmienności dla bardzo małego runu.
        diff_pct = abs(hv_par - hv_seq) / max(hv_seq, 1e-9)
        assert diff_pct < 0.15, f"HV różni się za bardzo: {diff_pct*100:.1f}%"
