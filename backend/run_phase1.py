"""
Faza 1 — Orkiestrator: Fundamenty Geoprzestrzenne.

Uruchamia po kolei:
1. Pobranie granic Wrocławia
2. Pobranie grafu drogowego (OSMnx)
3. Generowanie siatki H3 + dane demograficzne
4. Mapowanie H3 → węzły grafu
5. Filtrowanie suitability
6. Obliczanie macierzy O-D (najdłuższy krok)

Użycie:
    python -m backend.run_phase1
"""

import logging
import sys
import time

# Konfiguracja logowania
logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s │ %(name)-28s │ %(levelname)-5s │ %(message)s",
    datefmt="%H:%M:%S",
    handlers=[logging.StreamHandler(sys.stdout)],
)
logger = logging.getLogger("phase1")


def main():
    t0 = time.time()
    logger.info("=" * 60)
    logger.info("FAZA 1: Fundamenty Geoprzestrzenne — START")
    logger.info("=" * 60)

    # --- Import wewnątrz main(), żeby logging był skonfigurowany ---
    from backend.geo.road_graph import (
        get_road_graph,
        get_graph_stats,
        get_wroclaw_boundary,
        get_wroclaw_polygon,
    )
    from backend.geo.h3_grid import (
        generate_h3_grid,
        enrich_with_demographics,
        map_hexagons_to_graph_nodes,
        filter_suitability,
        save_h3_grid,
        load_h3_grid,
    )
    from backend.geo.poi_loader import build_attractor_map
    from backend.geo.od_matrix import (
        compute_od_matrix,
        save_od_matrix,
        load_od_matrix,
    )
    from backend.config import H3_RESOLUTION

    # ── Krok 1: Granice Wrocławia ──
    logger.info("─" * 40)
    logger.info("Krok 1/6: Granice Wrocławia")
    gdf_boundary = get_wroclaw_boundary()
    polygon = get_wroclaw_polygon()
    logger.info("  Typ geometrii: %s", polygon.geom_type)

    # ── Krok 2: Graf drogowy ──
    logger.info("─" * 40)
    logger.info("Krok 2/6: Graf drogowy (OSMnx)")
    G = get_road_graph()
    stats = get_graph_stats(G)
    logger.info("  Statystyki: %s", stats)

    # ── Krok 3: Siatka H3 ──
    logger.info("─" * 40)
    logger.info("Krok 3/6: Siatka H3 (Res %d)", H3_RESOLUTION)

    # Sprawdź cache
    hex_df = load_h3_grid()
    if hex_df is None:
        hex_df = generate_h3_grid(polygon, H3_RESOLUTION)
        hex_df = enrich_with_demographics(hex_df)
    else:
        logger.info("  Użyto cache — pomijam generowanie.")

    # ── Krok 4: Mapowanie H3 → graf ──
    logger.info("─" * 40)
    logger.info("Krok 4/6: Mapowanie H3 → węzły grafu")
    if "graph_node_id" not in hex_df.columns:
        hex_df = map_hexagons_to_graph_nodes(hex_df, G)

    # ── Krok 5: Filtrowanie suitability + POI attractors ──
    logger.info("─" * 40)
    logger.info("Krok 5/6: Filtrowanie suitability + POI attractors")
    hex_df = filter_suitability(hex_df, polygon)
    hex_df = build_attractor_map(hex_df, boundary_gdf=gdf_boundary)

    # Zapisz siatkę H3
    save_h3_grid(hex_df)

    # Podsumowanie siatki
    n_suitable = hex_df["suitable"].sum() if "suitable" in hex_df.columns else len(hex_df)
    logger.info(
        "  Heksagony: %d total, %d suitable | "
        "Populacja: %s | Średnia gęstość: %.0f os/km²",
        len(hex_df),
        n_suitable,
        f"{hex_df['population'].sum():,}",
        hex_df["density"].mean(),
    )

    # ── Krok 6: Macierz O-D ──
    logger.info("─" * 40)
    logger.info("Krok 6/6: Macierz Origin-Destination")

    cached = load_od_matrix(hex_df=hex_df)
    if cached is not None:
        time_matrix, dist_matrix, node_index = cached
        logger.info("  Użyto cache macierzy O-D.")
    else:
        logger.info("  Obliczanie macierzy O-D (to może potrwać kilka minut)...")
        time_matrix, dist_matrix, node_index = compute_od_matrix(hex_df, G)
        save_od_matrix(time_matrix, dist_matrix, node_index)

    # ── Podsumowanie ──
    elapsed = time.time() - t0
    logger.info("=" * 60)
    logger.info("FAZA 1: ZAKOŃCZONA w %.1fs (%.1f min)", elapsed, elapsed / 60)
    logger.info("=" * 60)
    logger.info("Artefakty:")
    logger.info("  • Siatka H3:   %d heksagonów (%d suitable)", len(hex_df), n_suitable)
    logger.info("  • Graf:         %d węzłów, %d krawędzi", G.number_of_nodes(), G.number_of_edges())
    logger.info("  • Macierz O-D:  %dx%d", time_matrix.shape[0], time_matrix.shape[1])
    logger.info("  • Cache w:      data/cache/")
    logger.info("=" * 60)

    return hex_df, G, time_matrix, dist_matrix, node_index


if __name__ == "__main__":
    main()
