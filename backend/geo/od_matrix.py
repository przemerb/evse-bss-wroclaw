"""
Faza 1.3 — Macierz Origin-Destination (O-D) dla siatki H3.

Odpowiada za:
- Obliczenie najkrótszych czasów przejazdu pomiędzy „reprezentatywnymi" węzłami
  heksagonów H3 (algorytm Dijkstry na grafie drogowym)
- Obliczenie najkrótszych dystansów
- Implementację dynamicznego Traffic Factor (mnożnik czasu w zależności od pory dnia)
- Caching wyników do NumPy (.npy) i Parquet dla szybkiego ponownego ładowania
"""

import logging
import time
from typing import Optional

import networkx as nx
import numpy as np
import pandas as pd

from backend.config import (
    OD_MATRIX_DIST_NPY,
    OD_MATRIX_NPY,
    OD_MATRIX_PARQUET,
    TRAFFIC_FACTOR_NIGHT,
    TRAFFIC_FACTOR_OFFPEAK,
    TRAFFIC_FACTOR_PEAK,
)

logger = logging.getLogger(__name__)

# Przechowywanie macierzy w pamięci po załadowaniu
_cached_time_matrix: Optional[np.ndarray] = None
_cached_dist_matrix: Optional[np.ndarray] = None
_cached_node_index: Optional[dict] = None


# ============================================
# 1. Budowa macierzy O-D
# ============================================

def compute_od_matrix(
    hex_df: pd.DataFrame,
    G: nx.MultiDiGraph,
    weight: str = "travel_time_s",
) -> tuple[np.ndarray, np.ndarray, dict]:
    """
    Oblicz macierz O-D (czasy i dystanse) pomiędzy węzłami heksagonów.

    Algorytm: Dijkstra z jednego źródła (SSSP) uruchomiony dla każdego
    unikalnego węzła. Dla N węzłów: O(N × (V + E log V)).

    Przy Res 8 (~460 hex) i unikalnych węzłach (~300-400): 
    oczekiwany czas ≈ 2-5 minut.

    Args:
        hex_df: DataFrame z kolumną `graph_node_id`
        G: Graf drogowy z atrybutem `travel_time_s` na krawędziach
        weight: Nazwa atrybutu wagi krawędzi

    Returns:
        time_matrix: macierz NxN czasów przejazdu [s] (float64)
        dist_matrix: macierz NxN dystansów [m] (float64)
        node_index: dict {graph_node_id: index} mapujący node → pozycja w macierzy
    """
    global _cached_time_matrix, _cached_dist_matrix, _cached_node_index

    # Unikalne węzły (hex → graph_node — kilka hexów może mieć ten sam węzeł)
    unique_nodes = hex_df["graph_node_id"].unique()
    n_nodes = len(unique_nodes)

    # Mapping: node_id → index w macierzy
    node_index = {node: idx for idx, node in enumerate(unique_nodes)}

    logger.info(
        "Obliczanie macierzy O-D dla %d unikalnych węzłów "
        "(z %d heksagonów)...",
        n_nodes, len(hex_df),
    )

    # Inicjalizacja macierzy
    time_matrix = np.full((n_nodes, n_nodes), np.inf, dtype=np.float64)
    dist_matrix = np.full((n_nodes, n_nodes), np.inf, dtype=np.float64)
    np.fill_diagonal(time_matrix, 0)
    np.fill_diagonal(dist_matrix, 0)

    # SSSP Dijkstra z każdego węzła źródłowego
    t_start = time.time()
    nodes_done = 0
    log_interval = max(1, n_nodes // 10)  # loguj co 10%

    for src_node in unique_nodes:
        src_idx = node_index[src_node]

        if src_node not in G:
            # Węzeł nie istnieje w grafie (edge case)
            continue

        try:
            # Dijkstra — najkrótsze ścieżki wg czasu przejazdu
            lengths_time = nx.single_source_dijkstra_path_length(
                G, src_node, weight=weight
            )
            # Dijkstra — najkrótsze ścieżki wg dystansu
            lengths_dist = nx.single_source_dijkstra_path_length(
                G, src_node, weight="length"
            )

            for dst_node in unique_nodes:
                dst_idx = node_index[dst_node]
                if dst_node in lengths_time:
                    time_matrix[src_idx, dst_idx] = lengths_time[dst_node]
                if dst_node in lengths_dist:
                    dist_matrix[src_idx, dst_idx] = lengths_dist[dst_node]

        except nx.NetworkXError as e:
            logger.warning("Błąd Dijkstry z węzła %s: %s", src_node, e)

        nodes_done += 1
        if nodes_done % log_interval == 0:
            pct = 100 * nodes_done / n_nodes
            elapsed = time.time() - t_start
            eta = (elapsed / nodes_done) * (n_nodes - nodes_done)
            logger.info(
                "  O-D: %d/%d (%.0f%%) · elapsed: %.1fs · ETA: %.1fs",
                nodes_done, n_nodes, pct, elapsed, eta,
            )

    elapsed_total = time.time() - t_start
    logger.info(
        "Macierz O-D obliczona w %.1fs. Wymiary: %dx%d.",
        elapsed_total, n_nodes, n_nodes,
    )

    # Statystyki
    finite_mask = np.isfinite(time_matrix) & (time_matrix > 0)
    if finite_mask.any():
        logger.info(
            "  Czas przejazdu: min=%.0fs, śr.=%.0fs, max=%.0fs",
            time_matrix[finite_mask].min(),
            time_matrix[finite_mask].mean(),
            time_matrix[finite_mask].max(),
        )
    
    n_unreachable = np.sum(np.isinf(time_matrix)) - n_nodes  # odejmij diagonal
    if n_unreachable > 0:
        logger.warning(
            "  %d par węzłów nieosiągalnych (%.1f%%).",
            n_unreachable,
            100 * n_unreachable / (n_nodes * n_nodes - n_nodes),
        )

    # Cache w pamięci
    _cached_time_matrix = time_matrix
    _cached_dist_matrix = dist_matrix
    _cached_node_index = node_index

    return time_matrix, dist_matrix, node_index


# ============================================
# 2. Traffic Factor — dynamiczny mnożnik
# ============================================

def get_travel_time(
    src_node: int,
    dst_node: int,
    hour: float = 12.0,
    node_index: dict = None,
    time_matrix: np.ndarray = None,
) -> float:
    """
    Pobierz czas przejazdu pomiędzy dwoma węzłami z uwzględnieniem Traffic Factor.

    Traffic Factor:
    - Peak (7-9, 16-18): ×1.5 — korki
    - Off-peak (9-16, 18-22): ×1.0 — normalny ruch
    - Night (22-06): ×0.85 — płynny ruch

    Args:
        src_node: ID węzła źródłowego (graph_node_id)
        dst_node: ID węzła docelowego
        hour: Godzina dnia (0-24, float dla precyzji)
        node_index: Mapowanie node → index (opcjonalne, użyje cache)
        time_matrix: Macierz czasów (opcjonalne, użyje cache)

    Returns:
        Czas przejazdu w sekundach (z uwzględnieniem traffic factor)
    """
    ni = node_index if node_index is not None else _cached_node_index
    tm = time_matrix if time_matrix is not None else _cached_time_matrix

    if ni is None or tm is None:
        raise RuntimeError("Macierz O-D nie została jeszcze obliczona. Uruchom compute_od_matrix().")

    src_idx = ni.get(src_node)
    dst_idx = ni.get(dst_node)

    if src_idx is None or dst_idx is None:
        return float("inf")

    base_time = tm[src_idx, dst_idx]

    if np.isinf(base_time):
        return float("inf")

    factor = get_traffic_factor(hour)
    return base_time * factor


def get_traffic_factor(hour: float) -> float:
    """
    Zwraca mnożnik Traffic Factor dla podanej godziny.

    Args:
        hour: Godzina dnia (0.0 – 24.0)

    Returns:
        Mnożnik czasu przejazdu
    """
    h = hour % 24

    # Peak: 7-9, 16-18
    if (7 <= h < 9) or (16 <= h < 18):
        return TRAFFIC_FACTOR_PEAK

    # Night: 22-06
    if h >= 22 or h < 6:
        return TRAFFIC_FACTOR_NIGHT

    # Off-peak: reszta
    return TRAFFIC_FACTOR_OFFPEAK


def get_distance(
    src_node: int,
    dst_node: int,
    node_index: dict = None,
    dist_matrix: np.ndarray = None,
) -> float:
    """
    Pobierz dystans [m] pomiędzy dwoma węzłami.
    """
    ni = node_index if node_index is not None else _cached_node_index
    dm = dist_matrix if dist_matrix is not None else _cached_dist_matrix

    if ni is None or dm is None:
        raise RuntimeError("Macierz O-D nie została obliczona.")

    src_idx = ni.get(src_node)
    dst_idx = ni.get(dst_node)

    if src_idx is None or dst_idx is None:
        return float("inf")

    return dm[src_idx, dst_idx]


# ============================================
# 3. Cache na dysk
# ============================================

def save_od_matrix(
    time_matrix: np.ndarray,
    dist_matrix: np.ndarray,
    node_index: dict,
):
    """
    Zapisz macierz O-D na dysk (NumPy .npy + index jako Parquet).
    """
    np.save(OD_MATRIX_NPY, time_matrix)
    np.save(OD_MATRIX_DIST_NPY, dist_matrix)

    # Zapisz mapping node_id → index
    idx_df = pd.DataFrame(
        list(node_index.items()),
        columns=["graph_node_id", "matrix_index"],
    )
    idx_df.to_parquet(OD_MATRIX_PARQUET, index=False)

    logger.info(
        "Macierz O-D zapisana: %s (%.1f MB), %s (%.1f MB)",
        OD_MATRIX_NPY,
        time_matrix.nbytes / 1e6,
        OD_MATRIX_DIST_NPY,
        dist_matrix.nbytes / 1e6,
    )


def load_od_matrix(
    hex_df: Optional[pd.DataFrame] = None,
    coverage_threshold: float = 0.9,
) -> Optional[tuple[np.ndarray, np.ndarray, dict]]:
    """
    Wczytaj macierz O-D z dysku (jeśli istnieje).

    Args:
        hex_df: Opcjonalny DataFrame siatki H3 — jeśli podany, funkcja
            waliduje czy cache zawiera wystarczającą liczbę węzłów siatki.
            Gdy coverage < `coverage_threshold`, cache jest odrzucany
            (zwraca None), co wymusza regenerację macierzy.
        coverage_threshold: Minimalna frakcja unikalnych `graph_node_id`
            z hex_df która musi być obecna w cache'u.

    Returns:
        (time_matrix, dist_matrix, node_index) lub None (gdy brak cache'u
        lub cache niespójny z aktualną siatką).
    """
    global _cached_time_matrix, _cached_dist_matrix, _cached_node_index

    if not (OD_MATRIX_NPY.exists() and OD_MATRIX_DIST_NPY.exists() and OD_MATRIX_PARQUET.exists()):
        return None

    time_matrix = np.load(OD_MATRIX_NPY)
    dist_matrix = np.load(OD_MATRIX_DIST_NPY)
    idx_df = pd.read_parquet(OD_MATRIX_PARQUET)
    node_index = dict(zip(idx_df["graph_node_id"], idx_df["matrix_index"]))

    # Walidacja spójności cache'u z aktualną siatką H3. Bez tego testu stara
    # macierz OD (np. z niższej rozdzielczości) jest używana bez ostrzeżenia,
    # co powoduje że większość heksagonów jest niepołączona (wszystkie czasy = inf)
    # i w ABM agenci masowo mają rejection_reason=out_of_range.
    if hex_df is not None:
        unique_nodes = set(hex_df["graph_node_id"].dropna().unique())
        if unique_nodes:
            mapped = sum(1 for n in unique_nodes if n in node_index)
            coverage = mapped / len(unique_nodes)
            if coverage < coverage_threshold:
                logger.warning(
                    "Cache macierzy OD NIESPÓJNY z siatką H3: %d/%d węzłów "
                    "(%.1f%% < threshold %.1f%%). Cache zostanie odrzucony — "
                    "zregeneruj macierz (python -m scripts.rebuild_od_matrix).",
                    mapped, len(unique_nodes),
                    coverage * 100, coverage_threshold * 100,
                )
                return None

    _cached_time_matrix = time_matrix
    _cached_dist_matrix = dist_matrix
    _cached_node_index = node_index

    logger.info(
        "Macierz O-D załadowana z cache: %dx%d (%.1f MB)",
        time_matrix.shape[0], time_matrix.shape[1],
        time_matrix.nbytes / 1e6,
    )

    return time_matrix, dist_matrix, node_index
