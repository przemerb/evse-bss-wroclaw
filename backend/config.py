"""
Centralna konfiguracja projektu — ścieżki, stałe, parametry domyślne.
"""

from pathlib import Path

# ============================================
# Ścieżki projektu
# ============================================

PROJECT_ROOT = Path(__file__).resolve().parent.parent
DATA_DIR = PROJECT_ROOT / "data"
WROCLAW_DIR = DATA_DIR / "wroclaw"
CACHE_DIR = DATA_DIR / "cache"

# Upewnij się, że katalog cache istnieje
CACHE_DIR.mkdir(parents=True, exist_ok=True)

# Pliki danych
REJSTAT_SHP = WROCLAW_DIR / "rejstat_wroclaw_4326.shp"
REJURB_SHP = WROCLAW_DIR / "rejurb_wroclaw_4326.shp"

# Pliki cache
ROAD_GRAPH_GRAPHML = CACHE_DIR / "wroclaw_drive_graph.graphml"
OD_MATRIX_PARQUET = CACHE_DIR / "od_matrix.parquet"
OD_MATRIX_NPY = CACHE_DIR / "od_matrix_time.npy"
OD_MATRIX_DIST_NPY = CACHE_DIR / "od_matrix_dist.npy"
H3_HEXAGONS_PARQUET = CACHE_DIR / "h3_hexagons.parquet"
WROCLAW_BOUNDARY_GEOJSON = CACHE_DIR / "wroclaw_boundary.geojson"


# ============================================
# Parametry — Faza 1: Geoprzestrzenne
# ============================================

# Rozdzielczość siatki H3 (decyzja: Res 8 ≈ 1 km, ~460 hex)
H3_RESOLUTION = 8

# Prędkość bazowa w mieście [km/h] — używana gdy brak atrybutu `maxspeed` w OSM
DEFAULT_SPEED_KMH = 50

# Dynamiczny mnożnik czasu przejazdu (traffic factor)
TRAFFIC_FACTOR_PEAK = 1.5       # godziny szczytu (7-9, 16-18)
TRAFFIC_FACTOR_OFFPEAK = 1.0    # poza szczytem
TRAFFIC_FACTOR_NIGHT = 0.85     # noc (22-06) — płynniejszy ruch

# Nazwa miasta dla OSMnx
CITY_QUERY = "Wrocław, Poland"

# POI (Points of Interest) — tagi OSM do pobrania w Fazie 1
OSM_POI_TAGS = {
    "office": True,
    "industrial": True,
    "shop": "mall",
    "building": "commercial",
}


# ============================================
# Parametry — Faza 2: Koszty i kolejki
# ============================================

# CAPEX [PLN] — przeliczone z EUR/USD na PLN (kurs ~4.3)
EVSE_CAPEX_PER_SLOT = 25_000       # 1 stanowisko DC 70 kW
BSS_CAPEX_BASE = 1_400_000         # stacja BSS (instalacja + osprzęt)
BSS_BATTERY_COST_PER_KWH = 1_300   # koszt 1 kWh baterii zapasowej (~300 USD × 4.3)
SHARED_INFRASTRUCTURE_SAVINGS = 0.20  # 20% oszczędności za współdzielone przyłącze

# OPEX — ceny energii Time-of-Use [PLN/kWh] (Tauron Wrocław)
ENERGY_PRICE_PEAK = 1.00    # dzień (szczyt) PLN/kWh
ENERGY_PRICE_OFFPEAK = 0.60 # reszta dnia
ENERGY_PRICE_NIGHT = 0.40   # noc (taryfa G12w)

# Degradacja baterii [PLN/kWh] przy cyklowaniu (obsługa klientów — normalne zużycie)
# Swap to ~60% DoD (20→80%). Przy zachowawczym cyklowaniu (3000 cykli życia):
# 1300 PLN/kWh ÷ 3000 cykli × DoD_factor(0.6) ≈ 0.26 PLN/kWh.
# Ale nie cały koszt obciąża OPEX — część jest w amortyzacji (CAPEX/lifetime).
# Tu liczymy DODATKOWĄ degradację ponad normalną amortyzację: ~0.08 PLN/kWh.
BATTERY_DEGRADATION_COST = 0.08  # PLN/kWh — dodatkowa degradacja od cyklowania klientów

# ============================================
# Degradacja baterii BSS przy arbitrażu B2G
# ============================================
# Model oparty na Tarar et al. (2023) i Arora et al. (2023):
#
# Koszt_cyklu = CAPEX_per_kWh / szacowana_liczba_cykli
#
# Żywotność zależy od DoD i strategii:
#   - Agresywne (DoD 90%, 1C): ~1500 cykli → 0.87 PLN/kWh
#   - Zachowawcze (DoD 50%, 0.5C): ~3000 cykli → 0.43 PLN/kWh
#   - Bardzo zachowawcze (DoD 30%): ~5000 cykli → 0.26 PLN/kWh
#
# Nasza stacja BSS rozładowuje od 100% do B2G_DISCHARGE_THRESHOLD_SOC (50%),
# czyli DoD = 50% — zachowawcze cyklowanie.
# Dodatkowo: B2G zwiększa degradację o ~67% vs normalne użytkowanie (Horak et al.)
#
# Koszt = 1300 / 3000 × 1.0 = 0.43 PLN/kWh (bez korekty Horak, bo 3000 cykli
# już uwzględnia B2G-level stress; Horak dotyczy porównania z brakiem B2G).
BSS_CYCLE_DEGRADATION_COST_PER_KWH = 0.43  # PLN/kWh — koszt degradacji B2G (DoD 50%, 3000 cykli)

# Arbitraż cyklowania [PLN/kWh] — używany w compute_daily_opex_bss (Warstwa 1)
# Musi być spójny z BSS_CYCLE_DEGRADATION_COST_PER_KWH.
CYCLING_ARBITRAGE_COST = 0.43  # PLN/kWh — = BSS_CYCLE_DEGRADATION_COST_PER_KWH

# Próg opłacalności B2G w ABM (Warstwa 2):
# Stacja realizuje B2G tylko gdy: cena_sprzedaży - cena_zakupu > BSS_CYCLE_DEGRADATION_COST_PER_KWH
# Przy obecnych cenach: 1.20 - 0.40 = 0.80 > 0.43 → B2G jest opłacalne.
# Marża netto: 0.80 - 0.43 = 0.37 PLN/kWh.


# ============================================
# Parametry — Faza 3: Agenci
# ============================================

# Value of Time [PLN/min] (JASPERS/CUPT 2015 + inflacja)
# Jeden ujednolicony typ kierowcy — VoT losowany z rozkładu N(VOT_MEAN, VOT_STD).
VOT_COMMUTING = 0.53    # średnia VoT (używana też w fast evaluatorze jako stała)
VOT_MEAN = 0.53         # średnia rozkładu VoT dla agentów ABM
VOT_STD = 0.12          # odchylenie standardowe VoT
VOT_OTHER = 0.45        # inne podróże (legacy — nieużywane w ABM, zachowane dla kompatybilności)

# Specyfikacja pojazdów
EV_BATTERY_MEAN_KWH = 57       # średnia pojemność baterii [kWh]
EV_BATTERY_STD_KWH = 15        # odchylenie standardowe
EV_CONSUMPTION_KWH_PER_100KM = 17.5  # średnie zużycie [kWh/100km]
SOC_MIN_THRESHOLD = 0.25       # próg SoC — szukaj stacji
SOC_OPTIMAL_RANGE = (0.20, 0.80)  # optymalny zakres zarządzania żywotnością

# Range Anxiety — psychologia zasięgu w ABM
SOC_START_MIN = 0.10            # minimum SoC przy którym agent wchodzi do symulacji
SOC_START_MAX = 0.35            # maximum SoC startu (losowane z U[min, max])
SOC_URGENCY_THRESHOLD = 0.15   # SoC poniżej którego urgency_factor się aktywuje
SOC_URGENCY_FACTOR = 1.5       # mnożnik wagi czasu dojazdu przy niskim SoC

# Czasy obsługi [min]
EVSE_CHARGE_TIME_MEAN = 35     # DC 70 kW: 20-80% ≈ 35 min
BSS_SWAP_TIME_MEAN = 5         # wymiana baterii ≈ 5 min
BSS_SWAP_TIME_EMPTY = 45       # gdy brak naładowanej baterii → czekaj


# =============================================================================
# ╔═══════════════════════════════════════════════════════════════════════════╗
# ║         PARAMETRY SYMULACJI — EDYTUJ TUTAJ (JEDYNY PLIK DO ZMIANY)      ║
# ╚═══════════════════════════════════════════════════════════════════════════╝
# 
# Ten plik jest JEDYNYM miejscem gdzie zmienia się parametry algorytmu.
# Wszystkie moduły Pythona czytają wartości stąd (przez import).
# Frontend pobiera domyślne przez endpoint GET /api/defaults.
# 
# Aby zmienić parametry: edytuj liczby poniżej → uruchom ponownie.
# =============================================================================

# ═══════════════════════════════════════════════════════════
# 1. NSGA-II — Algorytm Genetyczny
# ═══════════════════════════════════════════════════════════
# Populacja × Generacje = łączna liczba ewaluacji.
# Większe wartości = dokładniejszy wynik, liniowo dłuższy czas.

NSGA2_POPULATION_SIZE = 150          # Liczba osobników w populacji (10–200+).
                                      # Więcej = lepsza eksploracja przestrzeni rozwiązań.
NSGA2_GENERATIONS = 200              # Liczba generacji ewolucji (3–500+).
                                      # Więcej = lepsza zbieżność do Frontu Pareto.
NSGA2_MAX_STATIONS = 75              # Maksymalna liczba stacji w rozwiązaniu.
                                      # Chromosom = 4 × ta wartość. Więcej = większa przestrzeń.
NSGA2_GREEDY_RATIO = 0.50            # Frakcja populacji inicjowana zachłannie (0.0–1.0).
                                      # 0.5 = połowa osobników startuje w dobrych heksagonach.
NSGA2_CROSSOVER_PROB = 0.85          # Prawdopodobieństwo krzyżowania (0.5–1.0).
NSGA2_MUTATION_PROB = 0.15           # Prawdopodobieństwo mutacji (0.01–0.5).
                                      # Więcej = więcej eksploracji, mniej ryzyka lokalnych optimów.
NSGA2_MUTATION_ETA = 15              # Parametr η (eta) mutacji wielomianowej (5–50).
                                      # Mniejszy = mocniejsza mutacja, większy = delikatniejsza.
NSGA2_SEED = 42                      # Ziarno losowości (dla powtarzalności wyników).

# ═══════════════════════════════════════════════════════════
# 2. Symulacja — Warstwa 1 (Fast M/M/s/N) i Warstwa 2 (ABM)
# ═══════════════════════════════════════════════════════════

DAILY_DEMAND = 12000                 # Dzienny popyt — liczba sesji ładowania / wymiany baterii.
TRAFFIC_MULTIPLIER = 1.5             # Mnożnik czasu dojazdu.
                                      # 1.0 = off-peak (płynny ruch), 1.5 = lekkie korki, 3.0 = ekstremalne.

# --- Warstwa 2: ABM Refinement ---
ABM_REFINEMENT_TOP_K = 10            # Liczba top rozwiązań z Frontu Pareto do weryfikacji ABM.
                                      # 0 = wyłączone (tylko fast evaluator), 5 = demo, 10 = dokładne.
                                      # ⚠ ABM jest ~100× wolniejszy: ~5 min / rozwiązanie.
ABM_MAX_MINUTES = 300                # Maksymalny czas symulacji ABM na jedno rozwiązanie [min].
USE_WARM_START = True                # Czy użyć inicjalizacji zachłannej (warm-start).

MAX_AGENT_RETRIES = 3                # Maks. liczba prób znalezienia stacji przez agenta.
                                     # Gdy stacja odrzuci (pełna kolejka), agent próbuje następnej.
                                     # Dopiero po MAX_RETRIES nieudanych próbach → REJECTED.

# --- Fast Evaluator: model grawitacyjny i kolejkowy ---
PEAK_HOUR_FRACTION = 0.15           # Udział dziennego popytu w godzinie szczytu.
                                     # 0.15 = 15% popytu w jednej godzinie (standard transportowy).
GRAVITY_RANGE_KM = 3.0              # Zasięg oddziaływania stacji w modelu grawitacyjnym [km].
                                     # Heksagony dalej niż ta odległość nie są przydzielane do stacji.
COVERAGE_ZONE_RINGS = 2             # Liczba pierścieni H3 uznawanych za "pokryte" przez stację.
                                     # 1 = tylko heksagon stacji, 2 = + sąsiedzi, 3 = + dalsi sąsiedzi.
BSS_ATTRACTIVENESS_MULTIPLIER = 1.5 # Mnożnik atrakcyjności BSS vs EVSE w modelu grawitacyjnym.
                                     # BSS (5 min wymiana) jest bardziej atrakcyjne niż EVSE (35 min ładowanie).
FAST_BSS_CHARGED_FRACTION = 0.7     # Szacowana frakcja naładowanych baterii w BSS w szczycie.
                                     # 0.7 = 70% baterii gotowych (reszta się ładuje po poprzednich wymianach).
REJECTION_DRIVE_PENALTY_MIN = 8.0   # Szacowany dodatkowy czas dojazdu po odrzuceniu [min].
                                     # Używany w fast evaluatorze (który nie modeluje retry).

# --- ABM: parametry symulacji ---
PEAK_HOUR_START = 16.0              # Godzina rozpoczęcia szczytu (dla ABM).
PEAK_DURATION_MINUTES = 120         # Czas trwania szczytu [min]. Agenci generowani tylko w tym oknie.
ANNUAL_WORKING_DAYS = 250           # Liczba dni roboczych w roku (do anualizacji B2G).

# ═══════════════════════════════════════════════════════════
# 3. Kary w Funkcji Celu — wpływ na kształt Frontu Pareto
# ═══════════════════════════════════════════════════════════

COVERAGE_PENALTY_MULTIPLIER = 10_000_000  # Kara za niepokrytą populację [PLN].
                                           # Większa = algorytm preferuje gęstszą sieć stacji.
REJECTION_PENALTY_MULTIPLIER = 5.0        # Mnożnik kary za odrzuconych klientów.
                                           # Większy = bardziej karane przepełnione stacje.

# ═══════════════════════════════════════════════════════════
# 4. UI — wartości domyślne wyświetlane we frontendzie
# ═══════════════════════════════════════════════════════════
# Te wartości są serwowane frontendowi przez GET /api/defaults.
# Zmień je, aby zmienić początkowe położenie suwaków w przeglądarce.

UI_H3_RESOLUTION = 9                 # Rozdzielczość siatki H3 (7=4.8km, 8=0.7km, 9=0.2km, 10=0.07km).
UI_BATTERY_CAPACITY = 57             # Pojemność baterii EV [kWh].
UI_VOT = 0.53                        # Value of Time [PLN/min].
UI_SOC_THRESHOLD = 25                # Próg SoC — kierowca szuka stacji [%].
UI_POP_SIZE = 100                    # Domyślna wartość suwaka "Populacja" w UI.
UI_N_GEN = 100                       # Domyślna wartość suwaka "Generacje" w UI.
UI_MAX_STATIONS = 75                 # Domyślna wartość suwaka "Maks. stacji" w UI.
UI_DAILY_DEMAND = 12000              # Domyślna wartość suwaka "Popyt dzienny" w UI.
UI_TRAFFIC_FACTOR = 1.5              # Domyślna wartość suwaka "Traffic Factor" w UI.


# ═══════════════════════════════════════════════════════════
# 5. Parametry testowe (smoke tests, CI)
# ═══════════════════════════════════════════════════════════
# Używane w testach integracyjnych i szybkich sanity checkach.
# Nie dotykają wyników naukowych — służą wyłącznie do sprawdzania, czy kod w ogóle
# działa (przepływ danych, spójność API, brak wyjątków). Trzymamy je tutaj, żeby
# nie mnożyć magic numbers po testach.

TEST_POP_SIZE = 6                    # Minimalna populacja dla smoke testów NSGA-II.
TEST_N_GEN = 3                       # Minimalna liczba generacji.
TEST_MAX_STATIONS = 10               # Mały chromosom.
TEST_DAILY_DEMAND = 500              # Mały popyt — szybkie ewaluacje kolejkowe.
TEST_ABM_MAX_MINUTES = 30            # Górny limit czasu ABM dla testów.
TEST_ABM_REFINEMENT_TOP_K = 0        # ABM refinement wyłączone w testach.


# ============================================
# Parametry — NPV i Ekonomika V2G/B2G
# ============================================

DISCOUNT_RATE = 0.06  # stopa dyskontowa 6% (koszt kapitału dla infrastruktury)
NPV_HORIZON_YEARS = 10  # horyzont inwestycji [lata] — realistyczny dla infrastruktury EV

# ============================================
# Czas życia infrastruktury (do wartości rezydualnej)
# ============================================
# Po NPV_HORIZON_YEARS latach eksploatacji, infrastruktura zachowuje pewną
# wartość księgową (salvage value). Odzwierciedla to amortyzację liniową.
#
# EVSE (ładowarki DC 70 kW):
#   - Moduły mocy ~8-10 lat, cała stacja ~10 lat
EVSE_LIFETIME_YEARS = 10

# BSS — rozdzielamy infrastrukturę i baterie (różne czasy życia):
#   - Infrastruktura (budynek, roboty swap, przyłącze energetyczne): ~20 lat
#   - Baterie LFP: ~8 lat przy regularnym cyklowaniu (~1500 cykli)
BSS_INFRASTRUCTURE_LIFETIME_YEARS = 20
BSS_BATTERY_LIFETIME_YEARS = 8

# Parametry B2G (Battery-to-Grid) w ABM
B2G_PEAK_HOURS = (7, 9, 16, 20)  # godziny szczytu (tuple par: start, end)
B2G_DISCHARGE_THRESHOLD_SOC = 0.50  # minimalny SoC baterii do sprzedaży
B2G_MAX_DISCHARGE_FRACTION = 0.20  # max % energii baterii sprzedawanej w cyklu

# Taryfy energii per godzina (dla symulacji ABM — cena sprzedaży B2G)
ENERGY_SELL_PRICE_PEAK = 1.20  # PLN/kWh (sprzedaż w szczycie)
ENERGY_SELL_PRICE_OFFPEAK = 0.50  # PLN/kWh (sprzedaż poza szczytem)

# Degradacja baterii BSS przy cyklowaniu arbitrażowym
BSS_CYCLE_DEGRADATION_COST_PER_KWH = 0.15  # PLN/kWh (suma degradacji + utraty pojemności)

# ============================================
# Ceny detaliczne (do modelu przychodów)
# ============================================
EVSE_RETAIL_PRICE_KWH = 2.50  # PLN/kWh — cena dla klienta EVSE
BSS_RETAIL_PRICE_KWH = 2.00   # PLN/kWh — cena energii w BSS
BSS_SWAP_FEE_PLN = 15.0       # PLN — opłata za wymianę baterii


# ============================================
# Parametry techniczne stacji (ABM)
# ============================================
# Wyniesione z klas stacji — ABM i fast evaluator mają czytać je stąd.

EVSE_DEFAULT_POWER_KW = 70.0        # Moc stanowiska EVSE DC [kW].
BSS_DEFAULT_BATTERY_KWH = 57.0      # Pojemność baterii BSS [kWh].
BSS_STORAGE_CHARGING_KW = 50.0      # Moc ładowania magazynu BSS [kW] — ciągłe doładowywanie.

# Krzywa ładowania CC-CV (constant current / constant voltage).
# Powyżej progu SoC moc spada do CC_CV_POWER_RATIO × nominalna.
CC_CV_THRESHOLD_SOC = 0.80
CC_CV_POWER_RATIO = 0.25

# Próg uznania baterii za "gotową do wymiany" — używany przez:
#   - DriverAgent._find_best_station (do estymacji czasu obsługi BSS),
#   - BSSStationAgent.step (wybór baterii do swap).
BSS_BATTERY_READY_SOC = 0.75

# Moc inwertera B2G stacji BSS [kW] — współdzielona przez WSZYSTKIE baterie.
# Ograniczenie fizyczne: jeden falownik obsługuje cały magazyn.
BSS_B2G_INVERTER_KW = 30.0


# ============================================
# Limity kolejek (ABM i M/M/s/N)
# ============================================
# Pojemność systemu = slots * MAX_QUEUE_MULTIPLIER (stanowiska + kolejka).
MAX_QUEUE_MULTIPLIER = 2

# ============================================
# ABM: Bounded Rationality / Cumulative Prospect Theory
# ============================================
# Kierowcy w ABM nie są odrzucani twardym limitem kolejki (M/M/s/N) — zamiast tego
# stosujemy model opisany przez Wang et al. 2020 (CPT) i Tarar et al. 2023:
#
# 1) SOFT BALKING: kierowca decyduje czy dołączyć do kolejki na podstawie
#    estymowanego czasu oczekiwania vs własna cierpliwość (patience).
# 2) PATIENCE zależy od SoC — kierowca z krytycznie niską baterią akceptuje
#    dłuższe kolejki (desperacja, range anxiety), komfortowy SoC → szybciej balkuje.
# 3) RENEGING: kierowca w kolejce co minutę rewaliduje czy nadal warto czekać;
#    jeśli przekroczy patience i ma zasięg na alternatywę — opuszcza kolejkę.
# 4) HARD CAP (fizyczna pojemność parkingu) — bardzo duży, dla bezpieczeństwa.

# Patience [min] jako funkcja progowa SoC.
# Ustawione na realistyczne wartości zebrane z badań empirycznych (Nicholas 2019,
# Smart 2017): 90. percentyl akceptowanego czasu oczekiwania 15-30 min przy
# komfortowym SoC, 60-120 min przy krytycznym.
PATIENCE_SOC_CRITICAL = 0.10       # próg "desperacji"
PATIENCE_SOC_LOW = 0.20            # próg "pilnego"
PATIENCE_SOC_COMFORT = 0.35        # próg "komfortowego"
PATIENCE_MIN_CRITICAL = 180.0      # [min] przy SoC < CRITICAL
PATIENCE_MIN_LOW = 90.0            # [min] przy SoC < LOW
PATIENCE_MIN_MEDIUM = 30.0         # [min] przy SoC < COMFORT
PATIENCE_MIN_COMFORT = 15.0        # [min] przy SoC >= COMFORT

# Balking: prawdopodobieństwo NIE-dołączania rośnie gdy est_wait > patience.
# Funkcja liniowa ratio = est_wait / patience: ratio=1 → 0%, ratio=2 → 50%, ratio=3 → 95%.
BALKING_RATIO_SLOPE = 0.5          # nachylenie prawdopodobieństwa balkingu
BALKING_PROB_CAP = 0.95            # maksymalne prawdopodobieństwo balkingu

# Fizyczna pojemność parkingu stacji (hard cap po wyczerpaniu innych mechanizmów).
# Znacznie większa niż MAX_QUEUE_MULTIPLIER — tylko awaryjna bariera.
HARD_QUEUE_MULTIPLIER = 6          # slots * 6 (nawet 48 aut przy 8 stanowiskach)

# Reneging: wymuszamy szukanie alternatywy po przekroczeniu patience × ratio.
# Agent NIE opuszcza kolejki jeśli nie znajdzie stacji w zasięgu — CPT dictate:
# "lepiej czekać niż utknąć bez baterii".
RENEGING_PATIENCE_RATIO = 1.5      # reneging dopiero po 1.5 × patience


# ============================================
# Warm-start NSGA-II (wewnątrz GreedyIntegerSampling)
# ============================================
# Frakcja stacji typu BSS wśród osobników inicjowanych zachłannie.
# BSS jest obiektywnie szybsze (5 min vs 35 min), więc sensowna jest wartość > 0.5.
NSGA2_WARMSTART_BSS_RATIO = 0.70
# Zakresy slotów dla inicjalizacji zachłannej.
NSGA2_WARMSTART_SLOTS_MIN = 3
NSGA2_WARMSTART_SLOTS_MAX = 6
