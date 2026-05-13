# EVSE & BSS Hybrid Optimizer — Wrocław

System optymalizacji lokalizacji stacji ładowania (EVSE) i stacji wymiany baterii (BSS) we Wrocławiu przy użyciu dwuwarstwowego modelu obliczeniowego: szybkiej optymalizacji wielokryterialnej (NSGA-II) oraz agentowej symulacji ruchu (ABM).

---

## Spis treści

- [Co to jest?](#co-to-jest)
- [Architektura](#architektura)
  - [Warstwa 1 — NSGA-II (Fast Layer)](#warstwa-1--nsga-ii-fast-layer)
  - [Warstwa 2 — ABM (Slow Layer)](#warstwa-2--abm-slow-layer)
- [Stack technologiczny](#stack-technologiczny)
- [Szybki start](#szybki-start)
- [Workflow](#workflow)
- [Struktura repozytorium](#struktura-repozytorium)
- [Parametry kluczowe](#parametry-kluczowe)
- [Autor](#autor)

---

## Co to jest?

Projekt mający na celu wsparcie decyzji inwestycyjnych w infrastrukturę elektromobilności we Wrocławiu. System odpowiada na pytania:

- **Gdzie** postawić stacje EVSE / BSS?
- **Ile** stanowisk / wymiennych baterii?
- **Jaki** jest kompromis między rentownością inwestora a kosztem społecznym kierowców?

Dane wejściowe: siatka H3, dane demograficzne (REJSTAT/REJURB), POI z OpenStreetMap, graf drogowy z OSMnx.

---

## Architektura

### Warstwa 1 — NSGA-II (Fast Layer)

- **Ewaluator:** `backend/nsga2/fast_evaluator.py`
- **Model:** Teoria kolejek M/M/s/N + model grawitacyjny (Huff-like) przydziału popytu
- **Złożoność:** O(N_stations) na ewaluację — pozwala na 10 000+ ewaluacji w minutach
- **Cel f1:** NPV kosztów (CAPEX + OPEX − przychody V2G) przez 5 lat (dyskonto 6%)
- **Cel f2:** Koszt społeczny = czas oczekiwania × VoT + czas dojazdu × VoT + kary za odrzucenie + kara za coverage

### Warstwa 2 — ABM (Slow Layer)

- **Ewaluator:** `backend/abm/model.py` (Mesa)
- **Uruchamianie:** TYLKO dla top-k rozwiązań z Frontu Pareto (np. top 5%)
- **Cel:** Weryfikacja i korekta wyników analitycznych na podstawie rzeczywistej symulacji agentowej

**Agenci:**
- **COURIER** (40%, VoT ~0.80 PLN/min) — silnie preferują BSS
- **PRIVATE** (60%, VoT ~0.45 PLN/min) — elastyczni

**Stacje BSS:** aktywnie sprzedają energię do sieci (B2G) w godzinach szczytu.

---

## Stack technologiczny

| Warstwa | Technologie |
|---------|-------------|
| Backend | Python 3.12+, FastAPI, pymoo (NSGA-II), Mesa (ABM), NumPy, pandas, geopandas, OSMnx, H3, scipy |
| Frontend | React 19 + TypeScript, Vite 8, TailwindCSS 3, MapLibre GL, deck.gl, Chart.js |
| Dane | Shapefiles REJSTAT/REJURB, GeoJSON, Parquet, GraphML, OSM via OSMnx |
| Testy | pytest |

---

## Szybki start

### 1. Klonowanie i środowisko Python

```bash
git clone https://github.com/przemerb/evse-bss-wroclaw.git
cd evse-bss-wroclaw
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
pip install -r requirements-dev.txt
```

### 2. Geo-pipeline (jednorazowo, długie — generuje cache)

```bash
python -m backend.run_phase1
```

Generuje do `data/cache/`: graf drogowy, macierz OD, siatkę H3. Bez cache wiele skryptów się wysypie lub będą liczyć od nowa (minuty).

### 3. Optymalizacja NSGA-II + opcjonalnie ABM refinement

```bash
python -m backend.run_phase4
```

### 4. API + UI (dwa terminale)

```bash
# Terminal 1 — backend API (port 8000)
./start-api.sh

# Terminal 2 — frontend dev server (port 5173)
cd ui && npm install
./start-ui.sh
```

Otwórz przeglądarkę: http://localhost:5173

### 5. Testy

```bash
pytest
```

---

## Workflow

```
┌─────────────────┐     ┌─────────────────┐     ┌─────────────────┐
│   Geo-pipeline  │────▶│  NSGA-II Fast   │────▶│   ABM Refine    │
│  (run_phase1)   │     │  (run_phase4)   │     │  (run_phase4)   │
│  Generuje cache │     │  Pareto front   │     │  Top-k weryf.   │
└─────────────────┘     └─────────────────┘     └─────────────────┘
         │                                               │
         ▼                                               ▼
  data/cache/                                     Wyniki + wykresy
  ├── h3_hexagons.parquet                         data/stats/
  ├── od_matrix.parquet
  ├── wroclaw_drive_graph.graphml
  └── ...
```

Inne skrypty:
- `python -m backend.run_phase3` — demo ABM dla ręcznej konfiguracji
- `python -m backend.run_benchmark` — benchmark baseline vs NSGA-II

---

## Struktura repozytorium

```
├── backend/
│   ├── abm/              # Agent-based model (Mesa)
│   ├── analytics/        # Koszty, kolejki, wykresy
│   ├── geo/              # H3, OSM, grafy, POI
│   ├── nsga2/            # Optymalizator NSGA-II
│   ├── api.py            # FastAPI endpoint
│   ├── benchmark.py      # Benchmarki
│   ├── config.py         # Parametry globalne
│   └── run_phase*.py     # Skrypty uruchamiające
├── ui/                   # React + Vite frontend
│   ├── src/
│   │   ├── components/   # MapView, Sidebar, Charts
│   │   ├── pages/        # MapPage, StatsPage
│   │   └── lib/          # API client, estymacje
│   └── vite.config.js    # Multi-page build
├── tests/                # pytest
├── data/
│   ├── wroclaw/          # Shapefiles REJSTAT/REJURB
│   └── cache/            # Generowane artefakty (NIE w repo)
├── scripts/              # Skrypty pomocnicze
├── requirements.txt
└── requirements-dev.txt
```

---

## Parametry kluczowe

| Parametr | Wartość | Opis |
|---|---|---|
| `DISCOUNT_RATE` | 6% | Stopa dyskontowa NPV |
| `NPV_HORIZON_YEARS` | 5 | Horyzont inwestycji |
| `COURIER_FRACTION` | 40% | Udział kurierów w ruchu |
| `B2G_DISCHARGE_THRESHOLD_SOC` | 50% | Min. SoC do sprzedaży B2G |
| `B2G_MAX_DISCHARGE_FRACTION` | 20% | Max % energii sprzedawanej w cyklu |
| `BSS_CYCLE_DEGRADATION_COST_PER_KWH` | 0.15 PLN | Koszt degradacji cyklowania |
| `ENERGY_SELL_PRICE_PEAK` | 1.20 PLN/kWh | Cena sprzedaży B2G w szczycie |

Pełna lista parametrów: `backend/config.py` oraz `data/parametry_projektu.md`.

---

## Autor

Przemysław Erbert  
Praca magisterska — Politechnika Wrocławska

---

## Licencja

MIT (lub do uzupełnienia)
