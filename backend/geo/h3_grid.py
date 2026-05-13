"""
Faza 1.2 — Siatka heksagonalna H3 nałożona na Wrocław.

Odpowiada za:
- Generowanie heksagonów H3 (Res 8) pokrywających poligon Wrocławia
- Mapowanie każdego heksagonu na „reprezentatywny" węzeł grafu drogowego (najbliższy)
- Wzbogacenie o dane demograficzne z plików REJSTAT
- Filtrowanie suitability (odrzucenie parków, wody, lasów na podstawie land use)
"""

import logging
from typing import Optional

import geopandas as gpd
import h3
import networkx as nx
import numpy as np
import pandas as pd
from scipy.spatial import cKDTree
from shapely.geometry import Polygon

from backend.config import (
    H3_HEXAGONS_PARQUET,
    H3_RESOLUTION,
    REJSTAT_SHP,
)

logger = logging.getLogger(__name__)


# ============================================
# 1. Generowanie siatki H3
# ============================================

def generate_h3_grid(
    boundary_polygon,
    resolution: int = H3_RESOLUTION,
) -> pd.DataFrame:
    """
    Wygeneruj siatkę H3 pokrywającą poligon Wrocławia.

    Args:
        boundary_polygon: Shapely Polygon/MultiPolygon granic miasta.
        resolution: Rozdzielczość H3 (domyślnie 8 ≈ 1 km).

    Returns:
        DataFrame z kolumnami: h3_index, lat, lng, area_km2
    """
    logger.info("Generowanie siatki H3 (Res %d)...", resolution)

    # Konwertuj Shapely polygon na format h3 — lista (lat, lng) tupli
    if boundary_polygon.geom_type == "MultiPolygon":
        # Weź największy poligon
        polygons = list(boundary_polygon.geoms)
        polygon = max(polygons, key=lambda p: p.area)
    else:
        polygon = boundary_polygon

    # h3.polygon_to_cells oczekuje GeoJSON-like polygon
    coords = list(polygon.exterior.coords)
    h3_polygon = h3.LatLngPoly(
        [(lat, lng) for lng, lat in coords]
    )

    # Generuj heksagony
    hex_set = h3.polygon_to_cells(h3_polygon, resolution)
    logger.info("Wygenerowano %d surowych heksagonów.", len(hex_set))

    # Zbuduj DataFrame
    records = []
    for h3_index in hex_set:
        lat, lng = h3.cell_to_latlng(h3_index)
        area_km2 = h3.cell_area(h3_index, unit="km^2")
        records.append({
            "h3_index": h3_index,
            "lat": lat,
            "lng": lng,
            "area_km2": area_km2,
        })

    df = pd.DataFrame(records)
    logger.info(
        "Siatka H3: %d heksagonów, łączna powierzchnia: %.1f km²",
        len(df),
        df["area_km2"].sum(),
    )
    return df


# ============================================
# 2. Dane demograficzne z REJSTAT
# ============================================

def enrich_with_demographics(hex_df: pd.DataFrame) -> pd.DataFrame:
    """
    Wzbogać heksagony o dane demograficzne z REJSTAT (populacja i gęstość).

    Logika (Areal Interpolation):
    Zamiast łączyć po centroidach (co gubi heksagony bez centroidów wewnątrz),
    obliczana jest część wspólna (intersection) obszaru heksagonu i rejonów statystycznych.
    Populacja jest przydzielana proporcjonalnie do nakładającej się powierzchni.

    Args:
        hex_df: DataFrame z kolumnami h3_index, lat, lng, area_km2

    Returns:
        DataFrame z dodatkowymi kolumnami: density, population
    """
    if not REJSTAT_SHP.exists():
        logger.warning("Brak pliku REJSTAT: %s. Pomijam dane demograficzne.", REJSTAT_SHP)
        hex_df["density"] = 0.0
        hex_df["population"] = 0
        return hex_df

    logger.info("Ładowanie danych REJSTAT z: %s", REJSTAT_SHP)
    rejstat = gpd.read_file(REJSTAT_SHP)

    # Walidacja: sprawdź czy kolumna populacji istnieje.
    # GUS historycznie używa "SUMA" (ludność ogółem), ale nazwa może się zmienić.
    POP_COLUMN = "SUMA"
    if POP_COLUMN not in rejstat.columns:
        # Próba fallbacku: szukaj kolumny zawierającej "suma" lub "pop" (case-insensitive).
        candidates = [c for c in rejstat.columns if "suma" in c.lower() or "pop" in c.lower()]
        if candidates:
            POP_COLUMN = candidates[0]
            logger.warning(
                "Kolumna 'SUMA' nie znaleziona w REJSTAT. Używam fallbacku: '%s'.", POP_COLUMN
            )
        else:
            logger.error(
                "Brak kolumny populacji w REJSTAT (oczekiwano 'SUMA'). "
                "Dostępne kolumny: %s. Pomijam dane demograficzne.",
                list(rejstat.columns),
            )
            hex_df["density"] = 0.0
            hex_df["population"] = 0
            return hex_df

    # Konwersja na lokalny układ współrzędnych metrycznych dla Polski (EPSG:2180)
    # Jest to wymagane do precyzyjnego obliczania pola powierzchni
    rejstat = rejstat.to_crs(epsg=2180)
    rejstat["tract_area"] = rejstat.geometry.area

    # Zbuduj GeoDataFrame heksagonów
    hex_polygons = []
    for _, row in hex_df.iterrows():
        boundary = h3.cell_to_boundary(row["h3_index"])
        coords = [(lng, lat) for lat, lng in boundary]
        coords.append(coords[0])  # zamknij poligon
        hex_polygons.append(Polygon(coords))

    hex_gdf = gpd.GeoDataFrame(hex_df, geometry=hex_polygons, crs="EPSG:4326")
    hex_gdf = hex_gdf.to_crs(epsg=2180)

    # Intersection (część wspólna)
    logger.info("Wykonuję Areal Interpolation (nakładanie poligonów)...")
    intersections = gpd.overlay(hex_gdf, rejstat, how="intersection")
    
    # Oblicz proporcjonalną populację
    intersections["overlap_area"] = intersections.geometry.area
    # Jeśli dany rejon ma populację POP_COLUMN, to do heksagonu trafia frakcja tej populacji:
    intersections["allocated_pop"] = (
        (intersections["overlap_area"] / intersections["tract_area"])
        * intersections[POP_COLUMN]
    )

    # Agreguj populację per heksagon
    agg = intersections.groupby("h3_index").agg(
        population=("allocated_pop", "sum"),
    ).reset_index()

    # Merge z powrotem do głównego DataFrame
    hex_df = hex_df.merge(agg, on="h3_index", how="left")
    hex_df["population"] = hex_df["population"].fillna(0).round().astype(int)
    
    # Przelicz gęstość na podstawie przypisanej populacji i stałej powierzchni heksagonu
    hex_df["density"] = (hex_df["population"] / hex_df["area_km2"]).round(0)

    total_pop = hex_df["population"].sum()
    logger.info(
        "Areal Interpolation zakończone. Populacja łączna ≈ %s, "
        "średnia gęstość: %.0f os/km²",
        f"{total_pop:,}", hex_df["density"].mean(),
    )
    return hex_df


# ============================================
# 3. Mapowanie H3 → Węzeł grafu drogowego
# ============================================

def map_hexagons_to_graph_nodes(
    hex_df: pd.DataFrame,
    G: nx.MultiDiGraph,
) -> pd.DataFrame:
    """
    Dla każdego heksagonu znajdź najbliższy węzeł grafu drogowego (nearest neighbor).

    Używa scipy cKDTree dla wydajności (zamiast pytać OSMnx o każdy punkt osobno).

    Args:
        hex_df: DataFrame z kolumnami lat, lng
        G: Graf drogowy z OSMnx

    Returns:
        DataFrame z dodatkową kolumną: graph_node_id
    """
    logger.info("Mapowanie %d heksagonów na węzły grafu drogowego...", len(hex_df))

    # Pobierz współrzędne węzłów grafu
    nodes = list(G.nodes(data=True))
    node_ids = [n[0] for n in nodes]
    node_coords = np.array([[n[1]["y"], n[1]["x"]] for n in nodes])  # [lat, lng]

    # Zbuduj drzewo KD dla szybkiego nearest-neighbor
    tree = cKDTree(node_coords)

    # Znajdź najbliższy węzeł dla każdego heksagonu
    hex_coords = hex_df[["lat", "lng"]].values
    distances, indices = tree.query(hex_coords, k=1)

    hex_df = hex_df.copy()
    hex_df["graph_node_id"] = [node_ids[i] for i in indices]
    hex_df["dist_to_node_m"] = distances * 111_320  # przybliżona konwersja stopni → metry

    mean_dist = hex_df["dist_to_node_m"].mean()
    max_dist = hex_df["dist_to_node_m"].max()
    logger.info(
        "Mapowanie ukończone. Średnia odległość do węzła: %.0f m, max: %.0f m",
        mean_dist, max_dist,
    )

    return hex_df


# ============================================
# 4. Filtrowanie suitability
# ============================================

def filter_suitability(
    hex_df: pd.DataFrame,
    boundary_polygon,
    min_density: float = 10,
) -> pd.DataFrame:
    """
    Odfiltruj heksagony nienadające się pod zabudowę infrastruktury.

    Kryteria:
    - Heksagony, których centroid leży poza granicami miasta → odrzuć
    - Heksagony z bardzo niską gęstością lub brakiem populacji → odrzuć (np. lasy, pola, rzeki)

    Args:
        hex_df: DataFrame z kolumnami lat, lng, density, population
        boundary_polygon: Shapely polygon granic
        min_density: Minimalna gęstość (domyślnie 10 os/km²) do uznania za „suitable"

    Returns:
        DataFrame z dodatkową kolumną: suitable (bool)
    """
    logger.info("Filtrowanie suitability map (min_density=%d)...", min_density)

    hex_df = hex_df.copy()

    # Kryterium 1: Centroid w granicach miasta
    from shapely.geometry import Point
    in_boundary = hex_df.apply(
        lambda row: boundary_polygon.contains(Point(row["lng"], row["lat"])),
        axis=1
    )

    # Kryterium 2: Minimalna gęstość zaludnienia ORAZ populacja większa od zera
    has_population = (hex_df["density"] >= min_density) & (hex_df["population"] > 0)

    # Połącz kryteria
    hex_df["suitable"] = in_boundary & has_population

    n_suitable = hex_df["suitable"].sum()
    n_total = len(hex_df)
    logger.info(
        "Suitability: %d/%d heksagonów nadaje się pod infrastrukturę (%.1f%%)",
        n_suitable, n_total, 100 * n_suitable / n_total if n_total > 0 else 0,
    )

    return hex_df


# ============================================
# 5. Cache / zapis
# ============================================

def save_h3_grid(hex_df: pd.DataFrame, path=None):
    """Zapisz siatkę H3 do pliku Parquet."""
    path = path or H3_HEXAGONS_PARQUET
    hex_df.to_parquet(path, index=False)
    logger.info("Siatka H3 zapisana do: %s", path)


def load_h3_grid(path=None) -> Optional[pd.DataFrame]:
    """Wczytaj siatkę H3 z pliku Parquet."""
    path = path or H3_HEXAGONS_PARQUET
    if path.exists():
        df = pd.read_parquet(path)
        logger.info("Siatka H3 załadowana z cache: %s (%d hex)", path, len(df))
        return df
    return None
