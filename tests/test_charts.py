"""
Szybki test generatora wykresów — z mock danymi, bez uruchamiania symulacji.
"""

import tempfile
from pathlib import Path

from backend.analytics.charts import generate_nsga_charts, generate_osm_charts, generate_comparison_charts, generate_epoch_charts

MOCK_RESULT = {
    "status": "success",
    "paretoPoints": [
        {"capex": 50, "vot": 800000},
        {"capex": 70, "vot": 600000},
        {"capex": 90, "vot": 400000},
        {"capex": 120, "vot": 200000},
    ],
    "paretoDetails": [
        {"id": 0, "capex": 50, "social_cost": 800000, "total_stations": 20, "evse": 12, "bss": 8, "total_slots": 80, "evse_slots": 40, "bss_slots": 40, "avg_slots": 4.0, "bss_ratio": 40.0},
        {"id": 1, "capex": 70, "social_cost": 600000, "total_stations": 30, "evse": 18, "bss": 12, "total_slots": 120, "evse_slots": 60, "bss_slots": 60, "avg_slots": 4.0, "bss_ratio": 40.0},
    ],
    "metrics": {
        "capex_mln_pln": 70.0,
        "npv_total_mln_pln": 95.0,
        "vot_cost_pln": 600000,
        "total_stations": 30,
        "evse_stations": 18,
        "bss_stations": 12,
        "total_slots": 120,
        "avg_slots_per_station": 4.0,
        "rejected_rate": "30 stacji (18 EVSE, 12 BSS)",
    },
    "bestStations": [
        {"h3Index": "1234", "lat": 51.1, "lng": 17.0, "type": "EVSE", "slots": 4, "power": 70, "batteries": None},
        {"h3Index": "1235", "lat": 51.11, "lng": 17.01, "type": "EVSE", "slots": 6, "power": 70, "batteries": None},
        {"h3Index": "1236", "lat": 51.09, "lng": 17.02, "type": "BSS", "slots": 4, "power": None, "batteries": 13},
        {"h3Index": "1237", "lat": 51.12, "lng": 16.99, "type": "BSS", "slots": 6, "power": None, "batteries": 19},
    ] * 8,
    "bestEvaluation": {
        "details": [
            {"h3_index": "1234", "type": "EVSE", "peak_arrivals": 75, "expected_wait_min": 3.5, "p_block": 0.05, "assigned_demand": 150, "social_wait_cost_pln": 12000, "social_drive_cost_pln": 8000, "penalty_rejection_pln": 5000},
            {"h3_index": "1235", "type": "EVSE", "peak_arrivals": 120, "expected_wait_min": 2.8, "p_block": 0.03, "assigned_demand": 200, "social_wait_cost_pln": 15000, "social_drive_cost_pln": 10000, "penalty_rejection_pln": 3000},
            {"h3_index": "1236", "type": "BSS", "peak_arrivals": 90, "expected_wait_min": 1.2, "p_block": 0.01, "assigned_demand": 180, "social_wait_cost_pln": 5000, "social_drive_cost_pln": 4000, "penalty_rejection_pln": 1000},
            {"h3_index": "1237", "type": "BSS", "peak_arrivals": 110, "expected_wait_min": 1.5, "p_block": 0.02, "assigned_demand": 220, "social_wait_cost_pln": 7000, "social_drive_cost_pln": 5000, "penalty_rejection_pln": 2000},
        ] * 8,
        "capex": 70_000_000,
        "npv_total": 95_000_000,
        "social_breakdown": {"wait": 50000, "drive": 40000, "rejection": 15000},
        "coverage_penalty": 8000,
        "rejection_penalty": 15000,
        "npv_v2g_revenue": 25000,
    },
    "abmMetrics": {
        "all_wait_times_min": [1.0, 2.5, 3.0, 1.5, 4.0, 2.0] * 50,
        "all_drive_times_min": [5.0, 8.0, 6.5, 7.0, 9.0, 10.0] * 50,
        "all_total_trip_times_min": [8.0, 12.0, 10.5, 11.0, 14.0, 15.0] * 50,
    },
    "convergence": {
        "hv_history": [0.5, 0.55, 0.60, 0.63, 0.66, 0.68, 0.70, 0.71, 0.72, 0.725],
        "n_generations": 10,
    },
}

MOCK_OSM = {
    "status": "ok",
    "metrics": {
        "capex_mln_pln": 4.6,
        "npv_total_mln_pln": 831.0,
        "social_cost_pln": 4_890_000,
        "total_stations": 67,
        "evse_stations": 67,
        "bss_stations": 0,
        "total_slots": 180,
        "avg_slots_per_station": 2.7,
    },
    "stations": [
        {"h3Index": "o1", "lat": 51.1, "lng": 17.0, "type": "EVSE", "slots": 2},
        {"h3Index": "o2", "lat": 51.11, "lng": 17.01, "type": "EVSE", "slots": 4},
    ],
    "bestEvaluation": {
        "details": [
            {"h3_index": "o1", "type": "EVSE", "peak_arrivals": 30, "expected_wait_min": 8.0, "p_block": 0.12, "assigned_demand": 50, "social_wait_cost_pln": 120000, "social_drive_cost_pln": 90000, "penalty_rejection_pln": 45000},
            {"h3_index": "o2", "type": "EVSE", "peak_arrivals": 40, "expected_wait_min": 6.5, "p_block": 0.10, "assigned_demand": 80, "social_wait_cost_pln": 100000, "social_drive_cost_pln": 80000, "penalty_rejection_pln": 30000},
        ],
        "social_breakdown": {"wait": 120000, "drive": 90000, "rejection": 45000},
        "coverage_penalty": 25000,
        "npv_v2g_revenue": 0,
    },
}


MOCK_EPOCH = {
    "epoch1": {
        "label": "Epoch 1",
        "pareto": [
            {"id": 0, "capex_mln": 100, "social_cost": 500000},
            {"id": 1, "capex_mln": 120, "social_cost": 400000},
        ],
        "refined": [
            {"pareto_idx": 0, "fast_f1_mln": 100, "fast_f2": 500000, "abm_f1_mln": 110, "abm_f2": 520000, "delta_f1_pct": 10.0, "delta_f2_pct": 4.0, "n_stations": 20, "n_evse": 12, "n_bss": 8},
        ],
    },
    "epoch2": {
        "label": "Epoch 2",
        "pareto": [
            {"id": 0, "capex_mln": 95, "social_cost": 450000},
            {"id": 1, "capex_mln": 110, "social_cost": 380000},
        ],
        "refined": [
            {"pareto_idx": 0, "fast_f1_mln": 95, "fast_f2": 450000, "abm_f1_mln": 98, "abm_f2": 455000, "delta_f1_pct": 3.0, "delta_f2_pct": 1.1, "n_stations": 22, "n_evse": 14, "n_bss": 8},
        ],
        "calibration": {
            "epoch": 1,
            "n_samples": 5,
            "n_hexes": 15,
            "hot_hexes": [
                {"h3_index": "891e24b5b4bffff", "factor": 2.5},
                {"h3_index": "891e24b5b4b0001", "factor": 1.8},
                {"h3_index": "891e24b5b4b0002", "factor": 1.3},
            ],
        },
    },
    "comparison": {
        "avg_abm_f1_mln_epoch1": 110.0,
        "avg_abm_f1_mln_epoch2": 98.0,
        "avg_abm_f2_epoch1": 520000.0,
        "avg_abm_f2_epoch2": 455000.0,
        "delta_f1_pct": -10.9,
        "delta_f2_pct": -12.5,
        "correlation_epoch1": 0.72,
        "correlation_epoch2": 0.91,
    },
}


def test_generate_all():
    with tempfile.TemporaryDirectory() as tmpdir:
        out = Path(tmpdir)
        paths = generate_nsga_charts(MOCK_RESULT, out)
        paths += generate_osm_charts(MOCK_OSM, out)
        paths += generate_comparison_charts(MOCK_RESULT, MOCK_OSM, out)
        paths += generate_epoch_charts(MOCK_EPOCH, out)
        print(f"Wygenerowano {len(paths)} wykresów:")
        for p in paths:
            size_kb = p.stat().st_size / 1024
            print(f"  {p.parent.name}/{p.name:35s} {size_kb:6.1f} KB")
        assert len(paths) >= 15
        # Sprawdź strukturę folderów
        assert (out / "nsga").exists()
        assert (out / "osm").exists()
        assert (out / "comparison").exists()
        assert (out / "epochs").exists()
        # Sprawdź czy nowy wykres istnieje
        assert (out / "nsga" / "14_slots_vs_distance.png").exists()
        assert (out / "nsga" / "15_station_concentration.png").exists()


if __name__ == "__main__":
    test_generate_all()
