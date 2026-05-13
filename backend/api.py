"""
Faza 5: API (FastAPI) łączące silnik decyzyjny Pythona z webowym dashboardem.
"""

import json
import logging
import time
from datetime import datetime, timezone
from pathlib import Path

import numpy as np
from fastapi import FastAPI, Query
from fastapi.middleware.cors import CORSMiddleware

from backend.config import (
    WROCLAW_BOUNDARY_GEOJSON,
    UI_H3_RESOLUTION, UI_BATTERY_CAPACITY, UI_VOT, UI_SOC_THRESHOLD,
    UI_POP_SIZE, UI_N_GEN, UI_MAX_STATIONS, UI_DAILY_DEMAND, UI_TRAFFIC_FACTOR,
)
from backend.geo.h3_grid import (
    enrich_with_demographics,
    filter_suitability,
    generate_h3_grid,
    load_h3_grid,
    map_hexagons_to_graph_nodes,
    save_h3_grid,
)
from backend.geo.road_graph import get_road_graph, get_wroclaw_polygon
from backend.nsga2.optimizer import run_optimization
from backend.analytics.charts import generate_nsga_charts, generate_osm_charts, generate_comparison_charts

logging.basicConfig(level=logging.INFO)
logger = logging.getLogger("api")

app = FastAPI(title="EVSE & BSS Hybrid Infrastructure API")

# ============================================
# Globalny stan postępu symulacji (in-memory)
# ============================================
_simulation_progress = {
    "running": False,
    "stage": "",           # "nsga2" | "evaluation" | "done"
    "stage_label": "",     # czytelna etykieta po polsku
    "percent": 0,          # 0-100
    "eta_seconds": None,   # szacowany czas do końca (lub None)
    "started_at": None,    # timestamp startu
}


def _update_progress(stage: str, label: str, percent: int, eta: float = None):
    _simulation_progress["running"] = percent < 100
    _simulation_progress["stage"] = stage
    _simulation_progress["stage_label"] = label
    _simulation_progress["percent"] = percent
    _simulation_progress["eta_seconds"] = round(eta) if eta else None


# ============================================
# Estymacja czasu NSGA-II (symetria z ui/src/lib/estimate.ts)
# ============================================
# Kalibracja na pomiarach 22-core Linux, pymoo 0.6.1, po Pakiecie A+B:
#   - Parallel 8 workers: k = 9.2e-6 s per (pop × gen × max_stations)
#   - Sekwencyjnie:       k = 5.6e-5 s per (pop × gen × max_stations)
# API domyślnie używa parallel (auto-detekcja w run_optimization),
# więc tutaj stosujemy współczynnik parallel.

_NSGA2_EVAL_K_PARALLEL = 9.2e-6
_NSGA2_OVERHEAD_SECONDS = 8
_NSGA2_EARLY_STOPPING_FACTOR = 0.75


def _estimate_nsga2_time(pop_size: int, n_gen: int, max_stations: int, daily_demand: int = 0) -> float:
    """Spójna z ui/src/lib/estimate.ts estymata czasu symulacji w sekundach."""
    pop = max(1, min(500, pop_size))
    gen = max(1, min(500, n_gen))
    max_st = max(5, min(500, max_stations))

    evals_seconds = pop * gen * max_st * _NSGA2_EVAL_K_PARALLEL
    evals_seconds *= _NSGA2_EARLY_STOPPING_FACTOR

    abm_quick = min(30, 5 + daily_demand / 600) if daily_demand > 0 else 0
    return max(5, _NSGA2_OVERHEAD_SECONDS + evals_seconds + abm_quick)


# Konfiguracja CORS (pozwala na odpytywanie z Vite na http://localhost:5173)
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],  # Dla uproszczenia, na produkcji tylko specyficzne domeny
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)


@app.get("/api/health")
def health_check():
    """Sprawdzenie statusu API."""
    return {"status": "ok", "phase": "5"}


@app.get("/api/simulate/status")
def get_simulation_status():
    """Zwraca aktualny postęp symulacji (polling co 1s z frontendu)."""
    return _simulation_progress


@app.post("/api/simulate/estimate")
def estimate_simulation(params: dict):
    """
    Zwraca przewidywany czas symulacji [s] dla podanych parametrów BEZ jej uruchamiania.

    Używane przez UI przed kliknięciem „Uruchom Symulację" — aby pokazać user'owi
    realistyczny ETA zanim zacznie czekać. Pozwala też dostrajać parametry (np.
    „zmniejszę generacje o połowę żeby było szybciej").
    """
    pop_size = int(params.get("popSize", UI_POP_SIZE))
    n_gen = int(params.get("nGen", UI_N_GEN))
    max_stations = int(params.get("maxStations", UI_MAX_STATIONS))
    daily_demand = int(params.get("dailyDemand", UI_DAILY_DEMAND))

    est_s = _estimate_nsga2_time(pop_size, n_gen, max_stations, daily_demand)
    return {
        "seconds": round(est_s),
        "pop_size": pop_size,
        "n_gen": n_gen,
        "max_stations": max_stations,
        "daily_demand": daily_demand,
    }


@app.get("/api/defaults")
def get_defaults():
    """
    Zwraca domyślne wartości parametrów dla frontendu (suwaki UI).
    Wszystkie wartości pochodzą z backend/config.py — jedyne miejsce do zmiany.
    """
    return {
        "h3Resolution": UI_H3_RESOLUTION,
        "trafficFactor": UI_TRAFFIC_FACTOR,
        "batteryCapacity": UI_BATTERY_CAPACITY,
        "vot": UI_VOT,
        "socThreshold": UI_SOC_THRESHOLD,
        "popSize": UI_POP_SIZE,
        "nGen": UI_N_GEN,
        "maxStations": UI_MAX_STATIONS,
        "dailyDemand": UI_DAILY_DEMAND,
    }


@app.get("/api/boundary")
def get_boundary():
    """Zwraca poligon granic Wrocławia z cache GeoJSON."""
    if WROCLAW_BOUNDARY_GEOJSON.exists():
        with open(WROCLAW_BOUNDARY_GEOJSON, "r", encoding="utf-8") as f:
            return json.load(f)
    return {"error": "Brak cache granic miasta. Uruchom Fazę 1."}


@app.get("/api/grid")
def get_h3_grid():
    """
    Zwraca siatkę H3 Wrocławia ze zcachowanego pliku Parquet.
    Format dla mapy (deck.gl / MapLibre).
    """
    hex_df = load_h3_grid()
    if hex_df is None:
        return {"error": "Brak siatki H3 w cache. Uruchom Fazę 1."}

    # Zwracamy listę obiektów dla Frontendu
    # Optymalizacja payloadu (tylko niezbędne pola)
    records = hex_df[
        ["h3_index", "lat", "lng", "density", "population", "suitable"]
    ].to_dict(orient="records")
    return {"hexagons": records}


@app.post("/api/regenerate-h3")
def regenerate_h3_grid(resolution: int = Query(8, ge=7, le=10)):
    """
    Regeneruje siatkę H3 we Wrocławiu w zadanej rozdzielczości.
    Nie oblicza macierzy O-D (to trwa minuty) — tylko siatkę + demografię + mapowanie na graf.

    Rozdzielczość jest przekazywana jako argument do generate_h3_grid() —
    NIE mutujemy globalnego config.H3_RESOLUTION (race condition przy równoległych requestach).
    """
    logger.info(f"Regeneracja siatki H3 w rozdzielczości {resolution}...")

    try:
        polygon = get_wroclaw_polygon()
        G = get_road_graph()

        hex_df = generate_h3_grid(polygon, resolution)
        hex_df = enrich_with_demographics(hex_df)
        hex_df = map_hexagons_to_graph_nodes(hex_df, G)
        hex_df = filter_suitability(hex_df, polygon)
        save_h3_grid(hex_df)

        n_suitable = (
            hex_df["suitable"].sum() if "suitable" in hex_df.columns else len(hex_df)
        )
        logger.info(
            f"Siatka H3 Res {resolution}: {len(hex_df)} hex, {n_suitable} suitable"
        )

        return {
            "status": "success",
            "resolution": resolution,
            "hex_count": int(len(hex_df)),
            "suitable_count": int(n_suitable),
            "total_population": int(hex_df["population"].sum()),
            "message": f"Siatka H3 Res {resolution} wygenerowana. Uruchom 'Generuj siatkę H3' na mapie.",
        }
    except Exception as e:
        logger.error(f"Błąd regeneracji H3: {e}", exc_info=True)
        return {"error": str(e)}


@app.post("/api/simulate")
def run_simulation(params: dict):
    """
    Uruchamia algorytm optymalizacyjny NSGA-II dla zadanych parametrów.
    Raportuje postęp przez globalny _simulation_progress (pollowany przez frontend).
    """
    logger.info(f"Otrzymano żądanie symulacji z parametrami: {params}")

    hex_df = load_h3_grid()
    if hex_df is None:
        return {"error": "Brak siatki H3."}

    # Wyciągamy parametry z UI (wszystkie, nie tylko podstawowe)
    # Wartości domyślne pochodzą z backend/config.py
    daily_demand = params.get("dailyDemand", UI_DAILY_DEMAND)
    pop_size = params.get("popSize", UI_POP_SIZE)
    n_gen = params.get("nGen", UI_N_GEN)
    traffic_factor = params.get("trafficFactor", UI_TRAFFIC_FACTOR)
    max_stations = params.get("maxStations", UI_MAX_STATIONS)
    battery_capacity = params.get("batteryCapacity", UI_BATTERY_CAPACITY)
    vot = params.get("vot", UI_VOT)
    soc_threshold = params.get("socThreshold", UI_SOC_THRESHOLD)

    # Szacowanie czasu (model z ui/src/lib/estimate.ts — zsynchronizowany).
    # Estymata = overhead + pop×gen×max_st × k × early_stopping_factor + ABM_quick
    est_time_s = _estimate_nsga2_time(
        pop_size=pop_size,
        n_gen=n_gen,
        max_stations=max_stations,
        daily_demand=daily_demand,
    )

    _simulation_progress["started_at"] = time.time()
    _update_progress("nsga2", f"NSGA-II ({pop_size}×{n_gen}, max {max_stations} stacji)", 5, est_time_s)

    try:
        # Odpalamy optymalizator synchronicznie
        # API: ABM refinement WYŁĄCZONE (zbyt wolne na synchroniczny HTTP request).
        # ABM uruchamiane jest offline przez backend.run_phase4.
        res, problem, refined = run_optimization(
            hex_df,
            pop_size=pop_size,
            n_gen=n_gen,
            daily_demand=daily_demand,
            traffic_multiplier=traffic_factor,
            n_max_stations=max_stations,
            use_warm_start=True,
            abm_refinement_top_k=0,
            abm_max_minutes=0,
            seed=42,
        )

        # NSGA-II zakończone — aktualizuj postęp
        elapsed = time.time() - _simulation_progress["started_at"]
        _update_progress("decoding", "Dekodowanie Frontu Pareto", 70, 5)

        pareto_points = []
        best_config = None
        min_capex = 0.0
        best_vot = 0.0
        best_capex_pln = 0.0
        best_npv_total_pln = 0.0

        # Pobieramy punkty Pareto
        if res.F is not None and len(res.F) > 0:
            # Normalizacja do znalezienia punktu kompromisowego
            f1_min, f1_max = res.F[:, 0].min(), res.F[:, 0].max()
            f2_min, f2_max = res.F[:, 1].min(), res.F[:, 1].max()

            best_dist = float("inf")

            for i, (f1, f2) in enumerate(res.F):
                capex_mln = f1 / 1_000_000
                cost_pln = f2
                pareto_points.append({"capex": capex_mln, "vot": cost_pln})

                # Szukamy punktu kompromisowego (najbliżej idealnego 0,0 w przestrzeni znormalizowanej)
                s1 = (f1 - f1_min) / (f1_max - f1_min) if f1_max > f1_min else 0
                s2 = (f2 - f2_min) / (f2_max - f2_min) if f2_max > f2_min else 0
                dist = np.sqrt(s1**2 + s2**2)

                if dist < best_dist:
                    best_dist = dist
                    best_config = res.X[i].tolist()
                    min_capex = capex_mln
                    best_vot = cost_pln

        # Dekodowanie best_config do listy stacji (4 geny: active, hex_idx, type, n_slots)
        best_stations_decoded = []
        total_slots = 0

        if best_config is not None:
            suitable_hexagons = problem.suitable_hexagons
            for i in range(problem.n_max):
                is_active = int(round(best_config[i * 4]))
                if is_active == 1:
                    h3_idx = suitable_hexagons[int(round(best_config[i * 4 + 1]))]
                    st_type = (
                        "EVSE" if int(round(best_config[i * 4 + 2])) == 0 else "BSS"
                    )
                    n_slots = max(2, min(8, int(round(best_config[i * 4 + 3]))))
                    n_batteries = n_slots * 3 + 1 if st_type == "BSS" else 0
                    total_slots += n_slots
                    # Pobierz lat, lng z df
                    hex_row = hex_df[hex_df["h3_index"] == h3_idx].iloc[0]
                    best_stations_decoded.append(
                        {
                            "h3Index": h3_idx,
                            "lat": float(hex_row["lat"]),
                            "lng": float(hex_row["lng"]),
                            "type": st_type,
                            "slots": n_slots,
                            "power": 70 if st_type == "EVSE" else None,
                            "batteries": n_batteries if st_type == "BSS" else None,
                        }
                    )

        # Podsumowanie typów stacji
        n_evse = sum(1 for s in best_stations_decoded if s["type"] == "EVSE")
        n_bss = sum(1 for s in best_stations_decoded if s["type"] == "BSS")

        # Dekodujemy wszystkie punkty Pareto do tabeli (bez kosztownej ewaluacji)
        pareto_details = []
        if res.F is not None:
            suitable_hexagons = problem.suitable_hexagons
            for i, (f1, f2) in enumerate(res.F):
                x = res.X[i]
                stations_i = []
                for j in range(problem.n_max):
                    is_active = int(round(x[j * 4]))
                    if is_active == 1:
                        h3_idx = suitable_hexagons[int(round(x[j * 4 + 1]))]
                        st_type = "EVSE" if int(round(x[j * 4 + 2])) == 0 else "BSS"
                        n_slots = max(2, min(8, int(round(x[j * 4 + 3]))))
                        stations_i.append({"type": st_type, "slots": n_slots})
                n_evse_i = sum(1 for s in stations_i if s["type"] == "EVSE")
                n_bss_i = sum(1 for s in stations_i if s["type"] == "BSS")
                total_slots_i = sum(s["slots"] for s in stations_i)
                evse_slots_i = sum(s["slots"] for s in stations_i if s["type"] == "EVSE")
                bss_slots_i = sum(s["slots"] for s in stations_i if s["type"] == "BSS")
                pareto_details.append(
                    {
                        "id": i,
                        "capex": round(f1 / 1_000_000, 4),
                        "social_cost": round(f2, 2),
                        "total_stations": len(stations_i),
                        "evse": n_evse_i,
                        "bss": n_bss_i,
                        "total_slots": total_slots_i,
                        "evse_slots": evse_slots_i,
                        "bss_slots": bss_slots_i,
                        "avg_slots": round(total_slots_i / max(1, len(stations_i)), 1),
                        "bss_ratio": round(n_bss_i / max(1, len(stations_i)) * 100, 1),
                    }
                )

        # Szczegółowa ewaluacja najlepszego rozwiązania (fast evaluator)
        _update_progress("evaluation", "Ewaluacja najlepszego rozwiązania", 85, 2)
        best_evaluation = None
        abm_metrics_best = None
        if best_stations_decoded:
            from backend.nsga2.fast_evaluator import fast_evaluate_solution, abm_evaluate_solution

            eval_input = []
            for s in best_stations_decoded:
                eval_input.append(
                    {
                        "h3_index": s["h3Index"],
                        "type": s["type"],
                        "slots": s["slots"],
                        "batteries": s.get("batteries", 0),
                    }
                )
            eval_res = fast_evaluate_solution(
                eval_input, hex_df, daily_demand, traffic_factor
            )

            # Quick ABM dla best solution — żeby UI miało histogram czasów
            # (używa krótkiego windowa, żeby nie blokować requesta za długo).
            _update_progress("abm", "ABM dla best solution (histogram)", 92, 30)
            try:
                abm_res = abm_evaluate_solution(
                    eval_input, hex_df, daily_demand, traffic_factor,
                    max_minutes=180,  # 3h — dość żeby okno szczytu się skończyło
                    rng=np.random.default_rng(42),
                )
                abm_metrics_best = abm_res.get("abm_metrics", {})
                # Usuń duże listy jeśli są za długie (limit ~5000 rekordów per histogram)
                for key in ["all_wait_times_min", "all_drive_times_min", "all_total_trip_times_min"]:
                    vals = abm_metrics_best.get(key, [])
                    if len(vals) > 5000:
                        abm_metrics_best[key] = vals[:5000]
            except Exception as e:
                logger.warning(f"Quick-ABM failed: {e}")
                abm_metrics_best = None

            details = eval_res.get("details", [])
            best_capex_pln = eval_res.get("capex", 0)
            best_npv_total_pln = eval_res.get("npv_total", 0)
            best_evaluation = {
                "details": details,
                "capex": round(best_capex_pln, 2),
                "npv_total": round(best_npv_total_pln, 2),
                "social_breakdown": {
                    "wait": round(
                        sum(d.get("social_wait_cost_pln", 0) for d in details), 2
                    ),
                    "drive": round(
                        sum(d.get("social_drive_cost_pln", 0) for d in details), 2
                    ),
                    "rejection": round(
                        sum(d.get("penalty_rejection_pln", 0) for d in details), 2
                    ),
                },
                "coverage_penalty": round(eval_res.get("coverage_penalty", 0), 2),
                "rejection_penalty": round(eval_res.get("rejection_penalty", 0), 2),
                "npv_v2g_revenue": round(eval_res.get("npv_v2g_revenue", 0), 2),
            }

        # Odsyłamy wynik
        result = {
            "status": "success",
            "paretoPoints": pareto_points,
            "paretoDetails": pareto_details,
            "dominatedPoints": [],
            "metrics": {
                "capex_mln_pln": round(best_capex_pln / 1_000_000, 2),
                "npv_total_mln_pln": round(best_npv_total_pln / 1_000_000, 2),
                "vot_cost_pln": round(best_vot) if best_vot else 0,
                "total_stations": len(best_stations_decoded),
                "evse_stations": n_evse,
                "bss_stations": n_bss,
                "total_slots": total_slots,
                "avg_slots_per_station": round(
                    total_slots / max(1, len(best_stations_decoded)), 1
                ),
                "rejected_rate": f"{len(best_stations_decoded)} stacji ({n_evse} EVSE, {n_bss} BSS)",
            },
            "bestStations": best_stations_decoded,
            "bestEvaluation": best_evaluation,
            "abmMetrics": abm_metrics_best,
            "convergence": {
                "hv_history": list(getattr(res, "hv_history", []) or []),
                "n_generations": n_gen,
            },
        }

        global _latest_simulation_result

        _update_progress("done", "Gotowe!", 100, 0)

        _latest_simulation_result = {
            **result,
            "_timestamp": datetime.now(timezone.utc).isoformat(),
        }

        # Generowanie wykresów publikacyjnych
        try:
            ts = datetime.now().strftime("%Y%m%d_%H%M")
            out_dir = Path(__file__).parent.parent / "data" / "stats" / ts
            chart_paths = generate_nsga_charts(result, out_dir)
            if _latest_existing_result:
                chart_paths += generate_comparison_charts(result, _latest_existing_result, out_dir)
            logger.info("Wygenerowano %d wykresów do: %s", len(chart_paths), out_dir)
        except Exception as chart_err:
            logger.warning("Błąd generowania wykresów: %s", chart_err, exc_info=True)

        return result

    except Exception as e:
        logger.error(f"Błąd symulacji: {e}", exc_info=True)
        _update_progress("error", f"Błąd: {str(e)[:50]}", 0, 0)
        return {"error": str(e)}


# In-memory cache for latest simulation results
_latest_simulation_result = None
_latest_existing_result = None
_latest_two_epoch_result = None


@app.get("/api/stats")
def get_stats():
    """
    Zwraca ostatnie wyniki symulacji (cache z /api/simulate).
    """
    if _latest_simulation_result is None:
        return {"error": "Brak wyników symulacji. Uruchom najpierw /api/simulate."}
    return {
        "status": "ok",
        "last_updated": _latest_simulation_result.get("_timestamp"),
        **{k: v for k, v in _latest_simulation_result.items() if k != "_timestamp"},
    }


@app.get("/api/two-epoch")
def get_two_epoch_results():
    """
    Zwraca wyniki Two-Epoch Optimization (closed-loop kalibracja).
    Cache z run_phase5.py — sprawdzany najpierw in-memory, potem plik.
    """
    global _latest_two_epoch_result
    if _latest_two_epoch_result is not None:
        return {"status": "ok", **_latest_two_epoch_result}

    # Fallback: spróbuj wczytać z cache na dysku
    from pathlib import Path
    cache_path = Path(__file__).parent.parent / "data" / "two_epoch_results.json"
    if cache_path.exists():
        with open(cache_path, "r", encoding="utf-8") as f:
            _latest_two_epoch_result = json.load(f)
        return {"status": "ok", **_latest_two_epoch_result}

    return {
        "status": "no_data",
        "message": "Uruchom backend.run_phase5 aby wygenerować wyniki two-epoch.",
    }


@app.get("/api/benchmark")
def get_benchmark():
    """
    Zwraca wyniki benchmarku baseline vs NSGA-II (jeśli dostępne).
    """
    import os

    report_path = os.path.join(
        os.path.dirname(__file__), "..", "data", "benchmark_report.csv"
    )
    if os.path.exists(report_path):
        import pandas as pd

        df = pd.read_csv(report_path)
        return {
            "status": "ok",
            "methods": df["method"].unique().tolist(),
            "data": df.to_dict(orient="records"),
        }
    return {
        "status": "no_data",
        "message": "Uruchom backend/run_benchmark.py, aby wygenerować benchmark.",
    }


@app.post("/api/simulate-existing")
def simulate_existing_stations(params: dict = None):
    """
    Ewaluuje istniejące stacje ładowania EVSE z OpenStreetMap (tag amenity=charging_station).

    Używa tego samego fast evaluatora co `/api/simulate`, ale zamiast NSGA-II wyszukiwać
    optymalne lokalizacje, bierze realne stacje z OSM we Wrocławiu. Zwraca struktury
    kompatybilne z frontendem — można je wyświetlić obok wyników optymalizatora na mapie
    i porównać metryki (CAPEX, koszt społeczny, pokrycie).

    Args:
        params: dict z kluczami (wszystkie opcjonalne):
            - dailyDemand (int)
            - trafficFactor (float)
    """
    logger.info("Ewaluacja istniejących stacji z OSM...")

    hex_df = load_h3_grid()
    if hex_df is None:
        return {"error": "Brak siatki H3. Uruchom najpierw Fazę 1."}

    params = params or {}
    daily_demand = params.get("dailyDemand", UI_DAILY_DEMAND)
    traffic_factor = params.get("trafficFactor", UI_TRAFFIC_FACTOR)

    try:
        from backend.geo.osm_evse import build_existing_baseline_config
        from backend.nsga2.fast_evaluator import fast_evaluate_solution

        configs = build_existing_baseline_config(hex_df)
        if not configs:
            return {
                "error": "Brak danych o istniejących stacjach z OSM. "
                         "Sprawdź połączenie internetowe lub cache.",
            }

        # Dedup — jeden hex = jedna stacja (sumujemy kapacy, ale nigdy >8 slotów)
        seen = set()
        deduped = []
        for c in configs:
            h3 = c["h3_index"]
            if h3 in seen:
                continue
            seen.add(h3)
            deduped.append(c)
        configs = deduped

        eval_res = fast_evaluate_solution(configs, hex_df, daily_demand, traffic_factor)

        # Zbuduj listę stacji w formacie frontendu (HexData + coords)
        stations_for_ui = []
        for conf in configs:
            h3 = conf["h3_index"]
            match = hex_df[hex_df["h3_index"] == h3]
            if match.empty:
                continue
            row = match.iloc[0]
            stations_for_ui.append({
                "h3Index": h3,
                "lat": float(row["lat"]),
                "lng": float(row["lng"]),
                "type": "EVSE",
                "slots": int(conf["slots"]),
                "power": 70,
                "batteries": None,
            })

        # Metryki sumaryczne
        details = eval_res.get("details", [])
        n_evse = len(stations_for_ui)
        total_slots = sum(s["slots"] for s in stations_for_ui)

        result = {
            "status": "ok",
            "source": "osm_existing",
            "metrics": {
                "capex_mln_pln": round(eval_res["capex"] / 1_000_000, 2),
                "npv_total_mln_pln": round(eval_res["npv_total"] / 1_000_000, 2),
                "social_cost_pln": round(eval_res["f2"]),
                "coverage_penalty_pln": round(eval_res.get("coverage_penalty", 0)),
                "rejection_penalty_pln": round(eval_res.get("rejection_penalty", 0)),
                "total_stations": n_evse,
                "evse_stations": n_evse,
                "bss_stations": 0,
                "total_slots": total_slots,
                "avg_slots_per_station": round(total_slots / max(1, n_evse), 1),
            },
            "stations": stations_for_ui,
            "evaluation": {
                "details": details,
                "social_breakdown": {
                    "wait": round(sum(d.get("social_wait_cost_pln", 0) for d in details), 2),
                    "drive": round(sum(d.get("social_drive_cost_pln", 0) for d in details), 2),
                    "rejection": round(sum(d.get("penalty_rejection_pln", 0) for d in details), 2),
                },
                "coverage_penalty": round(eval_res.get("coverage_penalty", 0), 2),
                "npv_v2g_revenue": round(eval_res.get("npv_v2g_revenue", 0), 2),
            },
        }
        global _latest_existing_result
        _latest_existing_result = result

        logger.info(
            "OSM baseline: %d stacji, CAPEX=%.2f M, f2=%.0f PLN",
            n_evse, result["metrics"]["capex_mln_pln"], result["metrics"]["social_cost_pln"],
        )

        # Generowanie wykresów publikacyjnych
        try:
            ts = datetime.now().strftime("%Y%m%d_%H%M")
            out_dir = Path(__file__).parent.parent / "data" / "stats" / ts
            chart_paths = generate_osm_charts(result, out_dir)
            if _latest_simulation_result:
                chart_paths += generate_comparison_charts(_latest_simulation_result, result, out_dir)
            logger.info("Wygenerowano %d wykresów OSM do: %s", len(chart_paths), out_dir)
        except Exception as chart_err:
            logger.warning("Błąd generowania wykresów OSM: %s", chart_err, exc_info=True)

        return result

    except Exception as e:
        logger.error(f"Błąd ewaluacji istniejących stacji: {e}", exc_info=True)
        return {"error": str(e)}


@app.post("/api/sensitivity")
def run_sensitivity_analysis(params: dict = None):
    """
    Uruchamia szybką analizę wrażliwości wokół aktualnych parametrów.

    Dla każdego z kluczowych parametrów (VoT, traffic, popyt, BSS fee) robi
    2 punkty (-20%, +20%) i mierzy wpływ na f1 i f2.
    Wynik: tornado chart data (absolutny wpływ każdego parametru).

    Uwaga: używa TEST_* params (szybka ewaluacja, nie pełna optymalizacja) —
    to tornado pokazuje WRAŻLIWOŚĆ, nie optymalizację.
    """
    hex_df = load_h3_grid()
    if hex_df is None:
        return {"error": "Brak siatki H3."}

    params = params or {}
    # Baseline params
    daily_demand = params.get("dailyDemand", UI_DAILY_DEMAND)
    traffic_factor = params.get("trafficFactor", UI_TRAFFIC_FACTOR)

    from backend.config import (
        VOT_COMMUTING, BSS_SWAP_FEE_PLN,
        TEST_POP_SIZE, TEST_N_GEN, TEST_MAX_STATIONS,
    )

    def run_with(vot_mult=1.0, traffic_mult=1.0, demand_mult=1.0, fee_mult=1.0):
        """Uruchamia szybką optymalizację z zmodyfikowanymi parametrami."""
        try:
            res, _problem, _ = run_optimization(
                hex_df,
                pop_size=TEST_POP_SIZE * 2,  # 12 — trochę więcej niż minimum
                n_gen=TEST_N_GEN * 2,        # 6
                daily_demand=int(daily_demand * demand_mult),
                traffic_multiplier=traffic_factor * traffic_mult,
                n_max_stations=TEST_MAX_STATIONS,
                use_warm_start=True,
                abm_refinement_top_k=0,
                vot_override=VOT_COMMUTING * vot_mult,
                bss_fee_override=BSS_SWAP_FEE_PLN * fee_mult,
                seed=42,
            )
            if res.F is None or len(res.F) == 0:
                return None
            return {
                "f1_avg": float(res.F[:, 0].mean()) / 1e6,
                "f2_avg": float(res.F[:, 1].mean()),
            }
        except Exception as e:
            logger.error(f"Sensitivity run error: {e}", exc_info=True)
            return None

    logger.info("Rozpoczęcie analizy wrażliwości (8 pass'ów)...")
    _update_progress("sensitivity", "Analiza wrażliwości (baseline)", 5, 60)

    baseline = run_with()
    if baseline is None:
        return {"error": "Baseline sensitivity failed."}

    # Perturbacje: ±20% per parametr
    perturbations = [
        ("VoT",        "vot_mult",     0.8, 1.2, "Value of Time (koszt społeczny)"),
        ("Traffic",    "traffic_mult", 0.8, 1.2, "Mnożnik czasu dojazdu"),
        ("Popyt",      "demand_mult",  0.8, 1.2, "Dzienny popyt"),
        ("BSS Fee",    "fee_mult",     0.5, 1.5, "Opłata za wymianę BSS (±50%)"),
    ]

    results = []
    for idx, (name, arg, low, high, desc) in enumerate(perturbations):
        _update_progress(
            "sensitivity",
            f"Wrażliwość: {name} ({idx+1}/{len(perturbations)})",
            int(15 + (idx + 1) * 80 / len(perturbations)),
            max(0, (len(perturbations) - idx - 1) * 30),
        )
        kwargs_low = {arg: low}
        kwargs_high = {arg: high}
        res_low = run_with(**kwargs_low)
        res_high = run_with(**kwargs_high)
        if res_low and res_high:
            # Δ f1 i Δ f2 jako % vs baseline
            f1_low_delta = (res_low["f1_avg"] - baseline["f1_avg"]) / baseline["f1_avg"] * 100
            f1_high_delta = (res_high["f1_avg"] - baseline["f1_avg"]) / baseline["f1_avg"] * 100
            f2_low_delta = (res_low["f2_avg"] - baseline["f2_avg"]) / baseline["f2_avg"] * 100
            f2_high_delta = (res_high["f2_avg"] - baseline["f2_avg"]) / baseline["f2_avg"] * 100
            results.append({
                "parameter": name,
                "description": desc,
                "range": f"{int((low-1)*100):+d}% / {int((high-1)*100):+d}%",
                "f1_low_delta": round(f1_low_delta, 2),
                "f1_high_delta": round(f1_high_delta, 2),
                "f1_range": round(abs(f1_high_delta - f1_low_delta), 2),
                "f2_low_delta": round(f2_low_delta, 2),
                "f2_high_delta": round(f2_high_delta, 2),
                "f2_range": round(abs(f2_high_delta - f2_low_delta), 2),
            })

    # Sortuj po f2_range (im większy zakres, tym bardziej wrażliwy parametr)
    results.sort(key=lambda r: r["f2_range"], reverse=True)

    _update_progress("done", "Analiza wrażliwości zakończona", 100, 0)

    return {
        "status": "ok",
        "baseline": {
            "f1_mln_pln": round(baseline["f1_avg"], 4),
            "f2_pln": round(baseline["f2_avg"], 2),
        },
        "perturbations": results,
    }


if __name__ == "__main__":
    import uvicorn

    uvicorn.run("backend.api:app", host="0.0.0.0", port=8000, reload=True)
