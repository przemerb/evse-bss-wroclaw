"""
Pobieranie istniejących stacji ładowania (EVSE) z OpenStreetMap.

Tag OSM: amenity=charging_station
Może zwrócić również stacje z tagiem socket:* jeśli dostępne.
"""

import logging
from pathlib import Path
from typing import Optional

import geopandas as gpd
import osmnx as ox
import pandas as pd

from backend.config import CACHE_DIR, CITY_QUERY

logger = logging.getLogger(__name__)

CHARGING_STATIONS_CACHE = CACHE_DIR / "existing_charging_stations.parquet"


def fetch_existing_evse_stations(
    force_download: bool = False,
) -> Optional[gpd.GeoDataFrame]:
    """
    Pobierz istniejące stacje ładowania z OSM dla Wrocławia.

    Returns:
        GeoDataFrame z kolumnami: osmid, name, operator, capacity, geometry
        lub None jeśli brak danych.
    """
    if CHARGING_STATIONS_CACHE.exists() and not force_download:
        logger.info("Ładowanie istniejących stacji z cache: %s", CHARGING_STATIONS_CACHE)
        return gpd.read_parquet(CHARGING_STATIONS_CACHE)

    logger.info("Pobieranie istniejących stacji ładowania z OSM...")
    tags = {"amenity": "charging_station"}
    try:
        gdf = ox.features_from_place(CITY_QUERY, tags=tags)
    except Exception as e:
        logger.warning("Nie udało się pobrać stacji z OSM: %s", e)
        return None

    if gdf is None or gdf.empty:
        logger.warning("Brak stacji ładowania w OSM dla %s", CITY_QUERY)
        return None

    gdf = gdf.reset_index()

    # Zachowaj tylko punkty (jeśli polygon → centroid)
    gdf["geometry"] = gdf.geometry.centroid

    # Wybierz przydatne kolumny
    keep_cols = ["osmid", "name", "operator", "capacity", "geometry"]
    available = [c for c in keep_cols if c in gdf.columns]
    gdf = gdf[available].copy()

    # capacity może być stringiem
    if "capacity" in gdf.columns:
        gdf["capacity"] = pd.to_numeric(gdf["capacity"], errors="coerce").fillna(2).astype(int)
    else:
        gdf["capacity"] = 2  # domyślnie 2 stanowiska jeśli brak info

    logger.info("Pobrano %d istniejących stacji ładowania.", len(gdf))

    # Zapisz cache
    gdf.to_parquet(CHARGING_STATIONS_CACHE)
    logger.info("Zapisano cache: %s", CHARGING_STATIONS_CACHE)
    return gdf


def map_existing_stations_to_h3(
    existing_gdf: gpd.GeoDataFrame,
    hex_df: pd.DataFrame,
) -> pd.DataFrame:
    """
    Mapuj istniejące stacje na heksagony H3 (spatial join).

    Returns:
        DataFrame z kolumnami: h3_index, n_stations, total_capacity
    """
    import h3
    from shapely.geometry import Polygon

    # Zbuduj GeoDataFrame heksagonów
    hex_polygons = []
    for _, row in hex_df.iterrows():
        boundary = h3.cell_to_boundary(row["h3_index"])
        coords = [(lng, lat) for lat, lng in boundary]
        hex_polygons.append(Polygon(coords))

    hex_gdf = gpd.GeoDataFrame(hex_df[["h3_index"]].copy(), geometry=hex_polygons, crs="EPSG:4326")

    existing_gdf = existing_gdf.set_crs("EPSG:4326", allow_override=True)
    joined = gpd.sjoin(existing_gdf, hex_gdf, predicate="within", how="inner")

    agg = joined.groupby("h3_index").agg(
        n_existing_stations=("capacity", "size"),
        total_existing_capacity=("capacity", "sum"),
    ).reset_index()

    return agg


def build_existing_baseline_config(
    hex_df: pd.DataFrame,
) -> list:
    """
    Zbuduj config stacji na podstawie istniejących stacji z OSM.

    Returns:
        Lista dictów kompatybilna z fast_evaluate_solution.
    """
    gdf = fetch_existing_evse_stations()
    if gdf is None or gdf.empty:
        logger.warning("Brak danych o istniejących stacjach — zwracam pustą listę.")
        return []

    mapped = map_existing_stations_to_h3(gdf, hex_df)
    configs = []
    for _, row in mapped.iterrows():
        configs.append({
            "h3_index": row["h3_index"],
            "type": "EVSE",
            "slots": max(2, min(8, int(row["total_existing_capacity"]))),
            "batteries": 0,
        })

    logger.info("OSM baseline: %d heksagonów z %d istniejącymi stacjami.",
                len(configs), mapped["n_existing_stations"].sum())
    return configs


def evaluate_existing_baseline(
    hex_df: pd.DataFrame,
    daily_demand: int = 12000,
    traffic_multiplier: float = 1.0,
) -> dict:
    """
    Ewaluacja istniejącej infrastruktury z OSM.
    """
    configs = build_existing_baseline_config(hex_df)
    if not configs:
        return {
            "method": "osm_existing",
            "f1": float("inf"),
            "f2": float("inf"),
            "configs": [],
            "note": "Brak istniejących stacji w OSM.",
        }

    result = fast_evaluate_solution(
        configs, hex_df, daily_demand, traffic_multiplier,
    )
    result["method"] = "osm_existing"
    result["configs"] = configs
    return result
