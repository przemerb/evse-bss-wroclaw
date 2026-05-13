"""
Faza 1.1 — Pobranie i cache'owanie granic Wrocławia oraz grafu drogowego.

Odpowiada za:
- Pobranie poligonu Wrocławia z Nominatim (lub z cache)
- Pobranie grafu drogowego z OSMnx (tylko drogi przejezdne dla samochodów)
- Filtrowanie i przygotowanie grafu do dalszych obliczeń (wagi krawędzi: czas przejazdu)
"""

import logging

import geopandas as gpd
import networkx as nx
import numpy as np
import osmnx as ox
import requests

from backend.config import (
    CACHE_DIR,
    CITY_QUERY,
    DEFAULT_SPEED_KMH,
    ROAD_GRAPH_GRAPHML,
    WROCLAW_BOUNDARY_GEOJSON,
)

logger = logging.getLogger(__name__)


# ============================================
# 1. Granice Wrocławia
# ============================================

def get_wroclaw_boundary() -> gpd.GeoDataFrame:
    """
    Pobierz poligon granic Wrocławia.
    Najpierw próbuje załadować z cache, potem z Nominatim API.

    Returns:
        GeoDataFrame z jednym wierszem — poligon Wrocławia w WGS84.
    """
    # Sprawdź cache
    if WROCLAW_BOUNDARY_GEOJSON.exists():
        logger.info("Ładowanie granic Wrocławia z cache: %s", WROCLAW_BOUNDARY_GEOJSON)
        gdf = gpd.read_file(WROCLAW_BOUNDARY_GEOJSON)
        return gdf

    # Pobierz z API Nominatim
    logger.info("Pobieranie granic Wrocławia z Nominatim API...")
    url = (
        "https://nominatim.openstreetmap.org/search"
        "?city=Wrocław&country=Poland&format=geojson&polygon_geojson=1"
    )
    headers = {"User-Agent": "EVSE-BSS-MasterThesis/1.0"}
    response = requests.get(url, headers=headers, timeout=30)
    response.raise_for_status()
    data = response.json()

    if not data.get("features"):
        raise RuntimeError("Nominatim nie zwrócił żadnych wyników dla Wrocławia.")

    # Pierwszy wynik to pełny poligon miasta
    feature = data["features"][0]
    gdf = gpd.GeoDataFrame.from_features([feature], crs="EPSG:4326")

    # Cache na dysk
    gdf.to_file(WROCLAW_BOUNDARY_GEOJSON, driver="GeoJSON")
    logger.info("Granice zapisane do cache: %s", WROCLAW_BOUNDARY_GEOJSON)

    return gdf


def get_wroclaw_polygon():
    """
    Zwraca obiekt Shapely Polygon/MultiPolygon granic Wrocławia.
    """
    gdf = get_wroclaw_boundary()
    return gdf.geometry.iloc[0]


# ============================================
# 2. Graf drogowy OSMnx
# ============================================

def get_road_graph(force_download: bool = False) -> nx.MultiDiGraph:
    """
    Pobierz graf drogowy Wrocławia z OSMnx.

    Graf jest filtrowany do dróg przejezdnych dla samochodów (`network_type='drive'`).
    Dodaje atrybuty `travel_time_s` (czas przejazdu w sekundach) do każdej krawędzi.

    Args:
        force_download: Jeśli True, pobiera graf nawet jeśli cache istnieje.

    Returns:
        nx.MultiDiGraph z wagami czasu przejazdu.
    """
    # Sprawdź cache
    if ROAD_GRAPH_GRAPHML.exists() and not force_download:
        logger.info("Ładowanie grafu drogowego z cache: %s", ROAD_GRAPH_GRAPHML)
        G = ox.load_graphml(ROAD_GRAPH_GRAPHML)
        # GraphML serializuje wszystkie atrybuty jako stringi — musimy skonwertować
        # krytyczne atrybuty wagi z powrotem do float, inaczej Dijkstra wybuchnie.
        _coerce_numeric_edge_attributes(G)
        logger.info(
            "Graf załadowany: %d węzłów, %d krawędzi.",
            G.number_of_nodes(),
            G.number_of_edges(),
        )
        return G

    # Pobierz z OSM
    logger.info("Pobieranie grafu drogowego z OSM dla: '%s'...", CITY_QUERY)
    logger.info("To może potrwać kilka minut przy pierwszym uruchomieniu.")

    G = ox.graph_from_place(
        CITY_QUERY,
        network_type="drive",       # tylko drogi dla samochodów
        simplify=True,              # uproszczony graf (mniej węzłów)
    )

    logger.info(
        "Pobrano graf: %d węzłów, %d krawędzi.",
        G.number_of_nodes(),
        G.number_of_edges(),
    )

    # Dodaj wagi — czas przejazdu
    G = _add_travel_times(G)

    # Cache na dysk
    ox.save_graphml(G, ROAD_GRAPH_GRAPHML)
    logger.info("Graf zapisany do cache: %s", ROAD_GRAPH_GRAPHML)

    return G


def _add_travel_times(G: nx.MultiDiGraph) -> nx.MultiDiGraph:
    """
    Dodaje atrybut `travel_time_s` do każdej krawędzi grafu.

    Logika:
    1. Użyj `maxspeed` z OSM jeśli dostępny
    2. W przeciwnym razie użyj DEFAULT_SPEED_KMH
    3. travel_time_s = length_m / (speed_kmh / 3.6)
    """
    for u, v, key, data in G.edges(keys=True, data=True):
        length_m = data.get("length", 0)

        # Parsuj maxspeed z danych OSM
        speed_kmh = _parse_maxspeed(data.get("maxspeed", None))

        # Oblicz czas przejazdu [s]
        if speed_kmh > 0:
            travel_time_s = length_m / (speed_kmh / 3.6)
        else:
            travel_time_s = length_m / (DEFAULT_SPEED_KMH / 3.6)

        data["travel_time_s"] = round(travel_time_s, 2)
        data["speed_kmh"] = speed_kmh

    logger.info("Dodano atrybuty travel_time_s do %d krawędzi.", G.number_of_edges())
    return G


def _coerce_numeric_edge_attributes(G: nx.MultiDiGraph) -> None:
    """
    GraphML zawsze serializuje atrybuty jako stringi. Po `ox.load_graphml`
    trzeba przekonwertować krytyczne atrybuty wagi (`travel_time_s`, `length`,
    `speed_kmh`) z powrotem do typów numerycznych — inaczej Dijkstra podnosi
    ``TypeError: unsupported operand type(s) for +: 'int' and 'str'``.
    """
    numeric_attrs = ("travel_time_s", "length", "speed_kmh")
    for _u, _v, _k, data in G.edges(keys=True, data=True):
        for attr in numeric_attrs:
            val = data.get(attr)
            if isinstance(val, (int, float)):
                continue
            if val is None:
                continue
            try:
                data[attr] = float(val)
            except (TypeError, ValueError):
                # Atrybut niekonwertowalny — pozostaw, ale zaloguj (rzadkie)
                pass


def _parse_maxspeed(maxspeed) -> float:
    """
    Parsuj wartość maxspeed z danych OSM.
    Może być: int, str ("50"), lista ["50", "30"], None.
    """
    if maxspeed is None:
        return DEFAULT_SPEED_KMH

    if isinstance(maxspeed, (int, float)):
        return float(maxspeed)

    if isinstance(maxspeed, list):
        # Weź maksymalną wartość z listy
        speeds = [_parse_maxspeed(s) for s in maxspeed]
        return max(speeds) if speeds else DEFAULT_SPEED_KMH

    if isinstance(maxspeed, str):
        # Usuń jednostki ("50 km/h" → "50")
        cleaned = maxspeed.replace("km/h", "").replace("mph", "").strip()
        try:
            speed = float(cleaned)
            # Konwersja mph → km/h jeśli oryginalnie w mph
            if "mph" in maxspeed:
                speed *= 1.60934
            return speed
        except ValueError:
            return DEFAULT_SPEED_KMH

    return DEFAULT_SPEED_KMH


def get_graph_stats(G: nx.MultiDiGraph) -> dict:
    """
    Zwraca statystyki grafu drogowego.
    """
    lengths = [float(d["length"]) for _, _, d in G.edges(data=True) if "length" in d]
    times = [float(d["travel_time_s"]) for _, _, d in G.edges(data=True) if "travel_time_s" in d]

    return {
        "nodes": G.number_of_nodes(),
        "edges": G.number_of_edges(),
        "total_road_km": round(sum(lengths) / 1000, 1),
        "mean_edge_length_m": round(np.mean(lengths), 1) if lengths else 0,
        "mean_travel_time_s": round(np.mean(times), 1) if times else 0,
    }
