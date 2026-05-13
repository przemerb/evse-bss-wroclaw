"""
Skrypt pomocniczy do regeneracji macierzy OD z AKTUALNĄ siatką H3.

Użycie:
    python -m scripts.rebuild_od_matrix

Regeneruje wyłącznie macierz OD (Dijkstra na grafie drogowym) — NIE dotyka
innych elementów cache'u (graf, POI, siatka). Potrzebne gdy siatka H3 została
zregenerowana (np. po zmianie rozdzielczości) i macierz OD stała się niespójna.
"""
import logging
import sys
import time

from backend.geo.h3_grid import load_h3_grid
from backend.geo.od_matrix import compute_od_matrix, save_od_matrix
from backend.geo.road_graph import get_road_graph

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s │ %(name)-28s │ %(levelname)-5s │ %(message)s",
    datefmt="%H:%M:%S",
    handlers=[logging.StreamHandler(sys.stdout)],
)
logger = logging.getLogger("rebuild_od")


def main():
    logger.info("=" * 60)
    logger.info("REGENERACJA MACIERZY O-D")
    logger.info("=" * 60)

    hex_df = load_h3_grid()
    if hex_df is None:
        logger.error("Brak siatki H3! Uruchom najpierw run_phase1.py")
        sys.exit(1)

    n_hex = len(hex_df)
    n_nodes = hex_df["graph_node_id"].nunique()
    logger.info("Siatka H3: %d hex, %d unikalnych węzłów grafu", n_hex, n_nodes)

    logger.info("Ładowanie grafu drogowego...")
    G = get_road_graph()

    logger.info("Obliczanie macierzy OD (Dijkstra) — to może potrwać kilka minut...")
    t0 = time.time()
    time_matrix, dist_matrix, node_index = compute_od_matrix(hex_df, G)
    elapsed = time.time() - t0

    save_od_matrix(time_matrix, dist_matrix, node_index)
    logger.info("Macierz zapisana. Czas: %.1fs. Wymiar: %dx%d",
                elapsed, time_matrix.shape[0], time_matrix.shape[1])


if __name__ == "__main__":
    main()
