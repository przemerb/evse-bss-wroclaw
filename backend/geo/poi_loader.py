"""
Faza 1.4 — Pobieranie punktów POI (Points of Interest) z OSM.

Służy do generowania realistycznych celów podróży (Destination) dla agentów.
Kierowcy jeżdżą do biur, magazynów i galerii handlowych.
"""

import logging
from typing import Optional

import geopandas as gpd
import osmnx as ox
import pandas as pd
from shapely.geometry import Point

from backend.config import CACHE_DIR, CITY_QUERY, OSM_POI_TAGS

logger = logging.getLogger(__name__)

POI_CACHE_PARQUET = CACHE_DIR / "poi_attractors.parquet"


def fetch_poi_gdf(boundary_gdf: Optional[gpd.GeoDataFrame] = None) -> Optional[gpd.GeoDataFrame]:
    """
    Pobierz POI z OpenStreetMap dla Wrocławia.

    Używa osmnx.geometries_from_place lub geometries_from_polygon.
    Filtruje tagi z OSM_POI_TAGS (biura, strefy przemysłowe, galerie).

    Zwraca GeoDataFrame z kolumnami: osmid, geometry, poi_type, name.
    """
    logger.info("Pobieranie POI z OSM dla: %s", CITY_QUERY)

    try:
        if boundary_gdf is not None:
            polygon = boundary_gdf.unary_union
            gdf = ox.features_from_polygon(polygon, tags=OSM_POI_TAGS)
        else:
            gdf = ox.features_from_place(CITY_QUERY, tags=OSM_POI_TAGS)
    except Exception as e:
        logger.warning("Nie udało się pobrać POI z OSM: %s", e)
        return None

    if gdf is None or gdf.empty:
        logger.warning("Brak POI dla podanych tagów.")
        return None

    # Uprość: zachowaj tylko punkty i polygony (centroidy dla polygonów)
    gdf = gdf.reset_index()
    gdf["geometry"] = gdf.geometry.centroid

    # Wybierz istotne kolumny
    cols = [c for c in ["osmid", "name", "office", "industrial", "shop", "building"] if c in gdf.columns]
    gdf = gdf[["geometry"] + cols].copy()

    # Nadaj typ POI
    def classify_poi(row):
        if row.get("office") or row.get("building") == "commercial":
            return "office"
        if row.get("industrial"):
            return "industrial"
        if row.get("shop") == "mall":
            return "mall"
        return "other"

    gdf["poi_type"] = gdf.apply(classify_poi, axis=1)
    gdf = gdf[gdf["poi_type"] != "other"].copy()

    logger.info("Pobrano %d punktów POI.", len(gdf))
    return gdf


def map_poi_to_h3(poi_gdf: gpd.GeoDataFrame, hex_df: pd.DataFrame) -> pd.DataFrame:
    """
    Mapuj POI na heksagony H3 (spatial join).

    Zwraca DataFrame z kolumnami: h3_index, poi_count, poi_office, poi_industrial, poi_mall.
    """
    import h3

    # Zbuduj GeoDataFrame heksagonów
    hex_polygons = []
    for _, row in hex_df.iterrows():
        boundary = h3.cell_to_boundary(row["h3_index"])
        coords = [(lng, lat) for lat, lng in boundary]
        from shapely.geometry import Polygon
        hex_polygons.append(Polygon(coords))

    hex_gdf = gpd.GeoDataFrame(hex_df[["h3_index"]].copy(), geometry=hex_polygons, crs="EPSG:4326")

    # Spatial join (POI w heksagonie)
    poi_gdf = poi_gdf.set_crs("EPSG:4326", allow_override=True)
    joined = gpd.sjoin(poi_gdf, hex_gdf, predicate="within", how="inner")

    # Agreguj per heksagon
    agg = joined.groupby("h3_index").agg(
        poi_count=("poi_type", "size"),
        poi_office=("poi_type", lambda x: (x == "office").sum()),
        poi_industrial=("poi_type", lambda x: (x == "industrial").sum()),
        poi_mall=("poi_type", lambda x: (x == "mall").sum()),
    ).reset_index()

    return agg


def build_attractor_map(hex_df: pd.DataFrame, boundary_gdf: Optional[gpd.GeoDataFrame] = None) -> pd.DataFrame:
    """
    Zbuduj mapę 'attractorów' (heksagony docelowe) dla modelu ruchu.

    Logika:
    - Jeśli mamy POI: atrakcyjność = waga_office × poi_office + waga_industrial × poi_industrial + waga_mall × poi_mall
    - Jeśli nie ma POI: atrakcyjność = density (gęstość zaludnienia jako proxy miejsc pracy)

    Zwraca DataFrame z kolumnami: h3_index, attractor_score.
    """
    if POI_CACHE_PARQUET.exists():
        logger.info("Wczytuję POI z cache: %s", POI_CACHE_PARQUET)
        poi_mapped = pd.read_parquet(POI_CACHE_PARQUET)
    else:
        logger.info("Pobieram POI z OSM (pierwsze uruchomienie)...")
        poi_gdf = fetch_poi_gdf(boundary_gdf)
        if poi_gdf is not None:
            poi_mapped = map_poi_to_h3(poi_gdf, hex_df)
            poi_mapped.to_parquet(POI_CACHE_PARQUET, index=False)
            logger.info("POI zapisane do cache.")
        else:
            poi_mapped = None

    hex_df = hex_df.copy()
    hex_df["attractor_score"] = 0.0

    if poi_mapped is not None:
        hex_df = hex_df.merge(poi_mapped, on="h3_index", how="left")
        hex_df["poi_count"] = hex_df["poi_count"].fillna(0)
        hex_df["poi_office"] = hex_df["poi_office"].fillna(0)
        hex_df["poi_industrial"] = hex_df["poi_industrial"].fillna(0)
        hex_df["poi_mall"] = hex_df["poi_mall"].fillna(0)

        # Wagi: biura = 1.0, przemysł = 1.5 (kurierzy!), galerie = 0.8
        hex_df["attractor_score"] = (
            hex_df["poi_office"] * 1.0 +
            hex_df["poi_industrial"] * 1.5 +
            hex_df["poi_mall"] * 0.8
        )
    else:
        hex_df["poi_count"] = 0
        hex_df["poi_office"] = 0
        hex_df["poi_industrial"] = 0
        hex_df["poi_mall"] = 0

    # Fallback: jeśli attractor_score = 0, użyj gęstości jako proxy
    zero_mask = hex_df["attractor_score"] == 0
    if zero_mask.any():
        hex_df.loc[zero_mask, "attractor_score"] = hex_df.loc[zero_mask, "density"].fillna(0) * 0.01

    return hex_df
