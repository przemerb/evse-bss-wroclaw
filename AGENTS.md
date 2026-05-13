# AGENTS.md: Hybrydowy Ekosystem EVSE & BSS

## Tech Stack

- **Backend:** Python 3.12+ (aktywnie testowane na 3.14), FastAPI, pymoo (NSGA-II), Mesa (ABM), NumPy, pandas, geopandas, OSMnx, H3, scipy
- **Frontend:** React 19 + TypeScript, Vite 8 (multi-page), TailwindCSS 3, MapLibre GL, deck.gl, Chart.js
- **Data:** Shapefiles REJSTAT/REJURB, GeoJSON, Parquet, GraphML, OSM via OSMnx
- **Test:** pytest

## Developer Quickstart

```bash
# Python backend
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
pip install -r requirements-dev.txt

# Run API
./start-api.sh          # = .venv/bin/python -m backend.api  (port 8000)

# Run frontend
cd ui && npm install
./start-ui.sh           # = cd ui && npm run dev  (port 5173)

# Tests
pytest                  # z katalogu głównego, z aktywnym .venv
```

## Repo Structure

- `backend/` — Python monolith (brak pyproject.toml/setup.py). Importy z prefiksem `backend.` (np. `from backend.nsga2 import ...`).
- `ui/` — React + Vite. Multi-page build: `index.html` (mapa) + `stats.html` (wykresy).
- `tests/` — pytest.
- `data/wroclaw/` — shapefiles (w repo).
- `data/cache/` — generowane artefakty (NIE w repo): graf drogowy, macierz OD, siatka H3.

## Architektura Systemu (Two-Layer Location Planning)

### Warstwa 1 — Szybka (Fast Layer, NSGA-II)
- **Ewaluator:** `backend/nsga2/fast_evaluator.py`
- **Model:** Teoria kolejek M/M/s/N + Gravity Model (Huff-like) przydziału popytu.
- **Złożoność:** O(N_stations) per ewaluacja — pozwala na 10 000+ ewaluacji w minutach.
- **Funkcja celu f1:** NPV(CAPEX + OPEX − V2G Revenue) przez 5 lat (dyskontowanie 6%).
- **Funkcja celu f2:** Koszt społeczny = VoT×czas_oczekiwania + VoT×czas_dojazdu + kara_za_odrzucenie + kara_za_coverage.

### Warstwa 2 — Wolna (Slow Layer, ABM Refinement)
- **Ewaluator:** `backend/abm/model.py` (Mesa)
- **Uruchamianie:** TYLKO dla top-k rozwiązań z Frontu Pareto (np. top 5%) po zakończeniu NSGA-II.
- **Cel:** Weryfikacja i korekta wyników analitycznych (f1/f2) na podstawie rzeczywistej symulacji agentowej.

## Kluczowe Moduły

### `backend/nsga2/optimizer.py`
- `EVSEBSSProblem`: Problem optymalizacyjny dla pymoo (2 cele, 1 constraint).
- `GreedyIntegerSampling`: Warm-start — 30% populacji inicjowane zachłannie w heksagonach o najwyższej `population × density`.
- `run_optimization()`: Orkiestrator dwuwarstwowy. Zwraca `(res, problem, refined_results)`.

### `backend/nsga2/fast_evaluator.py`
- `assign_demand_to_stations()`: Przydziela popyt ze względu na odległość (inverse-square) i liczbę stanowisk.
- `evaluate_station_queue_metrics()`: M/M/s/N per stacja + koszty ekonomiczne odrzuceń.
- `fast_evaluate_solution()`: Główna funkcja f1/f2 dla NSGA-II (bez ABM).
- `abm_evaluate_solution()`: Główna funkcja f1/f2 dla Warstwy 2 (z ABM).

### `backend/abm/model.py`
- Generowanie agentów z `origin_h3` (populacja) i `destination_h3` (attractor_score / POI).
- Agenci posiadają VoT parametryzowane w konfiguracji, podejmują decyzje optymalizując czas i koszty.
- Agenci po obsłudze na stacji kontynuują podróż do `destination_h3`.
- BSS aktywnie sprzedają energię do sieci (B2G) w godzinach szczytu.

### `backend/abm/agents.py`
- `DriverAgent` z maszyną stanów: IDLE → DRIVING_TO_STATION → WAITING → IN_SERVICE → DRIVING_TO_DESTINATION → FINISHED.
- Agenci wybierają stację uwzględniając najniższy `generalized_cost` (czas podróży, oczekiwania i obsługi).
- Śledzenie kosztu degradacji baterii (EVSE = 2.0 PLN, BSS = 0.5 PLN).

### `backend/abm/stations.py`
- `EVSEStationAgent`: Logika CC-CV (spadek mocy powyżej 80% SoC).
- `BSSStationAgent`:
  - B2G: W szczycie sprzedaje energię z magazynu (max 20% SoC, min threshold 50%).
  - Śledzenie `b2g_revenue_pln`, `b2g_energy_sold_kwh`, `total_degradation_cost_pln`.
  - Ładowanie magazynu 50 kW ciągłe.

### `backend/analytics/costs.py`
- `compute_npv_costs()`: NPV przez horyzont 5 lat przy stopie dyskontowej 6%.
- `compute_daily_opex_bss()`: Uwzględnia koszt energii nocnej, degradację i zysk V2G.
- `npv_annuity_factor()`: Czynnik renty do dyskontowania strumienia rocznego.

### `backend/analytics/queueing.py`
- `mms_model()` i `mmsn_model()`: Klasyczne wzory Erlanga C i M/M/s/N.
- `evaluate_peak_scenario()`: Szczytowy scenariusz (15% dziennego popytu w 1h).
- Kara za odrzucenie = utracone zyski operatora (marża × odrzuceni) + koszt społeczny (kierowca jedzie dalej).

### `backend/geo/poi_loader.py`
- Pobieranie POI z OSMnx (biura, strefy przemysłowe, galerie).
- Spatial join POI → heksagony H3.
- `build_attractor_map()`: Tworzy `attractor_score` (wagi: office=1.0, industrial=1.5, mall=0.8).
- Fallback: jeśli brak POI, używa `density` jako proxy.

## Toolchain Quirks

- **Backend to skrypty, nie pakiet.** Brak `pyproject.toml` / `setup.py`. Skrypty uruchamiaj jako moduły: `python -m backend.run_phase1`, NIE `python backend/run_phase1.py`.
- **Cache jest wymagany.** Faza 1 generuje drogie artefakty do `data/cache/` (graf drogowy, macierz OD, siatka H3). Bez cache wiele skryptów się wysypie lub będą liczyć od nowa (minuty).
- **Macierz OD jest pre-komputowana.** Dijkstra między wszystkimi heksagonami H3. Ładowanie z cache = sub-sekunda, generowanie = minuty.
- **API `/api/simulate` jest synchroniczne** i wyłącza ABM refinement (`abm_refinement_top_k=0`). ABM jest za wolne na HTTP request/response.
- **API `/api/regenerate-h3` mutuje `backend.config.H3_RESOLUTION` w runtime.** Jest to globalny stan.
- **CORS w API to `allow_origins=["*"]`** — wyłącznie dev.
- **Frontend: multi-page Vite.** `vite.config.js` ma dwa rollup inputs: `index.html` (dashboard) i `stats.html` (wykresy Pareto).
- **Frontend: stan symulacji w localStorage.** Klucz `lastSimulationResult` — przywracany przy starcie.
- **Większość kodu i komentarzy jest po polsku.** Parametry ekonomiczne w PLN.

## Parametry Kluczowe (config.py)

| Parametr | Wartość | Opis |
|---|---|---|
| `DISCOUNT_RATE` | 0.06 | Stopa dyskontowa NPV |
| `NPV_HORIZON_YEARS` | 5 | Horyzont inwestycji |
| `B2G_DISCHARGE_THRESHOLD_SOC` | 0.50 | Min. SoC do sprzedaży B2G |
| `B2G_MAX_DISCHARGE_FRACTION` | 0.20 | Max % energii sprzedawanej w cyklu |
| `BSS_CYCLE_DEGRADATION_COST_PER_KWH` | 0.15 PLN | Koszt degradacji przy cyklowaniu arbitrażowym |
| `ENERGY_SELL_PRICE_PEAK` | 1.20 PLN/kWh | Cena sprzedaży B2G w szczycie |

## Workflow Uruchamiania

```bash
# 1. Geo-pipeline (jednorazowo, długie — generuje cache)
python -m backend.run_phase1

# 2. NSGA-II + opcjonalnie ABM refinement
python -m backend.run_phase4

# 3. Demo ABM dla ręcznej konfiguracji
python -m backend.run_phase3

# 4. Benchmark baseline vs NSGA-II
python -m backend.run_benchmark

# 5. API + UI (dwa terminale)
./start-api.sh      # port 8000
./start-ui.sh       # port 5173 → http://localhost:5173
```

## Testing

- `pytest` z katalogu głównego (wymaga aktywnego `.venv`).
- `tests/test_api.py` to 3-linijkowy skrypt requests — NIE jest prawdziwym testem pytest. Prawdziwe testy API są w `test_fastapi.py` i `test_api_integration.py` (używają FastAPI `TestClient`).
- `test_fast_evaluator.py` ma fixture `simple_hex_df` — minimalny 3-heksagonowy DataFrame z prawdziwymi indeksami H3.

## Zmiany vs Poprzednia Wersja

1. **Brak ABM w pętli NSGA-II** → zastąpiony szybkim ewaluatorem M/M/s/N.
2. **Dwuwarstwowość** → ABM tylko dla top-k po ewolucji.
3. **Warm-starting** → Greedy initialization w top heksagonach.
4. **Cele podróży** → Agenci mają origin i destination (POI z OSM).
5. **Typy agentów** → Ujednolicono do jednego typu kierowcy prywatnego z konfigurowalnym parametrem VoT.
6. **B2G / V2G** → BSS sprzedaje energię w szczycie; NPV uwzględnia przychody i degradację.
7. **Kary za odrzucenie** → Z modelu M/M/s/N (utracone zyski + koszt dojazdu do kolejnej stacji).
