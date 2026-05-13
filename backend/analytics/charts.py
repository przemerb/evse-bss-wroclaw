"""
Generator wykresów publikacyjnych (matplotlib) dla pracy magisterskiej.

Automatycznie generuje ~12 typów wykresów po każdej symulacji i porównaniu OSM.
Zapisuje do data/stats/{timestamp}/ jako PNG 300 DPI, gotowe do LaTeX.
"""

import json
import logging
from pathlib import Path
from typing import Any

import matplotlib
matplotlib.use("Agg")  # headless backend
import matplotlib.pyplot as plt
import numpy as np

try:
    import geopandas as gpd
    HAS_GDP = True
except ImportError:
    HAS_GDP = False

logger = logging.getLogger(__name__)

# ── Publikacyjny styl ──
plt.rcParams.update({
    "font.size": 12,
    "axes.titlesize": 14,
    "axes.labelsize": 12,
    "xtick.labelsize": 11,
    "ytick.labelsize": 11,
    "legend.fontsize": 11,
    "figure.facecolor": "white",
    "axes.facecolor": "white",
    "savefig.facecolor": "white",
    "axes.grid": True,
    "grid.alpha": 0.3,
    "grid.linestyle": "--",
    "figure.dpi": 150,
    "savefig.dpi": 300,
    "font.family": "sans-serif",
    "font.sans-serif": ["DejaVu Sans", "Arial", "Helvetica"],
})

COLORS = {
    "primary": "#2E7D32",      # ciemnozielony
    "accent": "#1565C0",       # ciemnoniebieski
    "evse": "#EF6C00",         # pomarańczowy
    "bss": "#6A1B9A",          # fioletowy
    "danger": "#C62828",       # czerwony
    "muted": "#757575",        # szary
    "gold": "#F9A825",         # złoty
    "teal": "#00897B",         # morski
}


def _save(fig: plt.Figure, output_dir: Path, filename: str) -> Path:
    """Zapisuje figurę i zamyka ją."""
    output_dir.mkdir(parents=True, exist_ok=True)
    path = output_dir / filename
    fig.savefig(path, bbox_inches="tight", pad_inches=0.15)
    plt.close(fig)
    logger.info("Wykres zapisany: %s", path)
    return path


def generate_nsga_charts(result: dict, base_dir: Path) -> list[Path]:
    """Generuje wykresy NSGA-II do base_dir/nsga/."""
    out = base_dir / "nsga"
    paths: list[Path] = []
    paths.append(chart_pareto_front(result, out, "NSGA-II"))
    paths.append(chart_npv_breakdown(result, out, "NSGA-II"))
    paths.append(chart_station_types(result, out, "NSGA-II"))
    paths.append(chart_social_cost_breakdown(result, out, "NSGA-II"))
    paths.append(chart_slot_distribution(result, out, "NSGA-II"))
    paths.append(chart_queue_metrics(result, out, "NSGA-II"))
    paths.append(chart_convergence(result, out, "NSGA-II"))
    paths.append(chart_station_map(result, out, "NSGA-II"))
    paths.append(chart_kpi_summary(result, out, "NSGA-II"))
    paths.append(chart_demand_allocation(result, out, "NSGA-II"))
    if result.get("abmMetrics"):
        paths.append(chart_abm_fast_divergence(result, out, "NSGA-II"))
    if result.get("bestEvaluation") and result["bestEvaluation"].get("details"):
        paths.append(chart_station_utilization(result, out, "NSGA-II"))
    paths.append(chart_slots_vs_distance(result, out, "NSGA-II"))
    paths.append(chart_station_concentration(result, out, "NSGA-II"))
    return [p for p in paths if p is not None]


def generate_osm_charts(result: dict, base_dir: Path) -> list[Path]:
    """Generuje wykresy OSM do base_dir/osm/."""
    out = base_dir / "osm"
    paths: list[Path] = []
    paths.append(chart_pareto_front(result, out, "OSM (istniejące)"))
    paths.append(chart_npv_breakdown(result, out, "OSM (istniejące)"))
    paths.append(chart_station_types(result, out, "OSM (istniejące)"))
    paths.append(chart_social_cost_breakdown(result, out, "OSM (istniejące)"))
    paths.append(chart_slot_distribution(result, out, "OSM (istniejące)"))
    paths.append(chart_queue_metrics(result, out, "OSM (istniejące)"))
    paths.append(chart_station_map(result, out, "OSM (istniejące)"))
    paths.append(chart_kpi_summary(result, out, "OSM (istniejące)"))
    paths.append(chart_demand_allocation(result, out, "OSM (istniejące)"))
    if result.get("bestEvaluation") and result["bestEvaluation"].get("details"):
        paths.append(chart_station_utilization(result, out, "OSM (istniejące)"))
    paths.append(chart_slots_vs_distance(result, out, "OSM (istniejące)"))
    paths.append(chart_station_concentration(result, out, "OSM (istniejące)"))
    return [p for p in paths if p is not None]


def generate_comparison_charts(nsga: dict, osm: dict, base_dir: Path) -> list[Path]:
    """Generuje wykres porównawczy do base_dir/comparison/."""
    out = base_dir / "comparison"
    paths: list[Path] = []
    paths.append(chart_comparison_osm_vs_nsga(nsga, osm, out))
    return [p for p in paths if p is not None]


# ═══════════════════════════════════════════════════════════════
# 1. Front Pareto (scatter)
# ═══════════════════════════════════════════════════════════════

def chart_pareto_front(result: dict, output_dir: Path, label: str) -> Path | None:
    points = result.get("paretoPoints", [])
    if not points:
        return None

    x = [p["capex"] for p in points]
    y = [p["vot"] for p in points]

    fig, ax = plt.subplots(figsize=(10, 7))
    ax.scatter(x, y, c=COLORS["primary"], s=80, alpha=0.7, edgecolors="white", linewidth=0.5, label="Front Pareto")

    # Zaznacz best (najbliżej idealnego) — używamy NPV Total (f1) i kosztu społ. (f2)
    if result.get("bestStations"):
        metrics = result.get("metrics", {})
        bx = metrics.get("npv_total_mln_pln", metrics.get("capex_mln_pln", 0))
        by = metrics.get("vot_cost_pln", 0)
        ax.scatter([bx], [by], c=COLORS["danger"], s=200, marker="*", edgecolors="black", linewidth=1, zorder=5, label="Best (kompromis)")

    ax.set_xlabel("CAPEX + NPV(OPEX) − V2G  [mln PLN]", fontweight="bold")
    ax.set_ylabel("Koszt społeczny  [PLN]", fontweight="bold")
    ax.set_title(f"Front Pareto — {label}", fontweight="bold", pad=15)
    ax.legend(loc="upper right")
    ax.set_xlim(left=0)
    ax.set_ylim(bottom=0)
    return _save(fig, output_dir, "01_pareto_front.png")


# ═══════════════════════════════════════════════════════════════
# 2. NPV Breakdown (stacked horizontal bar)
# ═══════════════════════════════════════════════════════════════

def chart_npv_breakdown(result: dict, output_dir: Path, label: str) -> Path | None:
    bev = result.get("bestEvaluation", {})
    capex = result.get("metrics", {}).get("capex_mln_pln", 0)
    v2g = (bev.get("npv_v2g_revenue", 0) or 0) / 1_000_000
    cov = (bev.get("coverage_penalty", 0) or 0) / 1_000_000
    rej = (bev.get("rejection_penalty", 0) or 0) / 1_000_000

    # OPEX = NPV Total − CAPEX + V2G (przybliżenie)
    npv_total = result.get("metrics", {}).get("npv_total_mln_pln", capex)
    opex = max(0, npv_total - capex + v2g - cov - rej)

    categories = ["CAPEX", "NPV OPEX", "Kara\ncoverage", "Kara\nodrzucenie"]
    values = [capex, opex, cov, rej]
    colors = [COLORS["danger"], COLORS["evse"], COLORS["muted"], COLORS["gold"]]

    fig, ax = plt.subplots(figsize=(10, 5))
    bottoms = np.cumsum([0] + values[:-1])
    bars = ax.barh([label], [sum(values)], color="lightgray", height=0.4, edgecolor="black")
    for val, cat, col, bot in zip(values, categories, colors, bottoms):
        ax.barh([label], [val], left=[bot], color=col, height=0.4, edgecolor="white", linewidth=0.5, label=cat)

    ax.set_xlabel("Wartość  [mln PLN]", fontweight="bold")
    ax.set_title("Skład NPV Total", fontweight="bold", pad=15)
    ax.legend(loc="lower right", ncol=2)
    return _save(fig, output_dir, "02_npv_breakdown.png")


# ═══════════════════════════════════════════════════════════════
# 3. Rozkład typów stacji (pie + bar side-by-side)
# ═══════════════════════════════════════════════════════════════

def chart_station_types(result: dict, output_dir: Path, label: str) -> Path | None:
    m = result.get("metrics", {})
    evse = m.get("evse_stations", 0)
    bss = m.get("bss_stations", 0)
    total_slots = m.get("total_slots", 0)
    if evse + bss == 0:
        return None

    # Pobierz sloty z bestStations
    stations = result.get("bestStations", [])
    evse_slots = sum(s.get("slots", 0) for s in stations if s.get("type") == "EVSE")
    bss_slots = sum(s.get("slots", 0) for s in stations if s.get("type") == "BSS")

    fig, axes = plt.subplots(1, 2, figsize=(12, 5.5))

    # Pie: liczba stacji
    if bss == 0:
        axes[0].bar(["EVSE"], [evse], color=COLORS["evse"], edgecolor="white", linewidth=2)
        axes[0].set_ylabel("Liczba stacji", fontweight="bold")
        axes[0].set_title("Liczba stacji", fontweight="bold")
        for bar in axes[0].patches:
            axes[0].text(bar.get_x() + bar.get_width()/2, bar.get_height() + 0.5,
                        str(evse), ha="center", va="bottom", fontsize=12, fontweight="bold")
    else:
        axes[0].pie(
            [evse, bss], labels=[f"EVSE\n{evse} st.", f"BSS\n{bss} st."],
            colors=[COLORS["evse"], COLORS["bss"]], autopct="%1.1f%%",
            startangle=90, wedgeprops={"edgecolor": "white", "linewidth": 2},
        )
        axes[0].set_title("Liczba stacji", fontweight="bold")

    # Pie / Bar: liczba slotów
    if bss_slots == 0:
        axes[1].bar(["EVSE"], [evse_slots], color=COLORS["evse"], edgecolor="white", linewidth=2)
        axes[1].set_ylabel("Liczba slotów", fontweight="bold")
        axes[1].set_title("Pojemność (sloty)", fontweight="bold")
        for bar in axes[1].patches:
            axes[1].text(bar.get_x() + bar.get_width()/2, bar.get_height() + 0.5,
                        str(evse_slots), ha="center", va="bottom", fontsize=12, fontweight="bold")
    else:
        axes[1].pie(
            [evse_slots, bss_slots], labels=[f"EVSE\n{evse_slots} slotów", f"BSS\n{bss_slots} slotów"],
            colors=[COLORS["evse"], COLORS["bss"]], autopct="%1.1f%%",
            startangle=90, wedgeprops={"edgecolor": "white", "linewidth": 2},
        )
        axes[1].set_title("Pojemność (sloty)", fontweight="bold")

    fig.suptitle(f"Rozkład typów stacji — {label}", fontweight="bold", fontsize=15, y=1.02)
    return _save(fig, output_dir, "03_station_types.png")


# ═══════════════════════════════════════════════════════════════
# 4. Koszt społeczny (pie)
# ═══════════════════════════════════════════════════════════════

def chart_social_cost_breakdown(result: dict, output_dir: Path, label: str) -> Path | None:
    sb = result.get("bestEvaluation", {}).get("social_breakdown", {})
    if not sb:
        return None

    values = [sb.get("wait", 0), sb.get("drive", 0), sb.get("rejection", 0)]
    total = sum(values)
    if total == 0:
        return None

    labels = [f"Oczekiwanie\n{values[0]/1000:.1f}k PLN", f"Dojazd\n{values[1]/1000:.1f}k PLN", f"Odrzucenie\n{values[2]/1000:.1f}k PLN"]
    colors = [COLORS["primary"], COLORS["accent"], COLORS["danger"]]

    fig, ax = plt.subplots(figsize=(8, 7))
    wedges, texts, autotexts = ax.pie(
        values, labels=labels, colors=colors, autopct=lambda pct: f"{pct:.1f}%",
        startangle=90, wedgeprops={"edgecolor": "white", "linewidth": 2},
    )
    ax.set_title(f"Koszt społeczny — {label}\n(razem: {total/1000:.1f}k PLN)", fontweight="bold", pad=15)
    return _save(fig, output_dir, "04_social_cost.png")


# ═══════════════════════════════════════════════════════════════
# 5. Rozkład slotów (horizontal bar)
# ═══════════════════════════════════════════════════════════════

def chart_slot_distribution(result: dict, output_dir: Path, label: str) -> Path | None:
    stations = result.get("bestStations", [])
    if not stations:
        return None

    dist: dict[int, dict[str, int]] = {i: {"evse": 0, "bss": 0} for i in range(2, 9)}
    for s in stations:
        slots = s.get("slots", 0)
        if 2 <= slots <= 8:
            t = s.get("type", "EVSE").lower()
            dist[slots][t] = dist[slots].get(t, 0) + 1

    labels = [str(i) for i in range(2, 9)]
    evse_counts = [dist[i]["evse"] for i in range(2, 9)]
    bss_counts = [dist[i]["bss"] for i in range(2, 9)]

    fig, ax = plt.subplots(figsize=(10, 6))
    y = np.arange(len(labels))
    height = 0.35
    ax.barh(y - height / 2, evse_counts, height, label="EVSE", color=COLORS["evse"], edgecolor="white")
    ax.barh(y + height / 2, bss_counts, height, label="BSS", color=COLORS["bss"], edgecolor="white")

    ax.set_yticks(y)
    ax.set_yticklabels(labels)
    ax.set_xlabel("Liczba stacji", fontweight="bold")
    ax.set_ylabel("Liczba slotów", fontweight="bold")
    ax.set_title(f"Rozkład slotów per stacja — {label}", fontweight="bold", pad=15)
    ax.legend()
    return _save(fig, output_dir, "05_slot_distribution.png")


# ═══════════════════════════════════════════════════════════════
# 6. Metryki kolejkowe per typ stacji (grouped bar)
# ═══════════════════════════════════════════════════════════════

def chart_queue_metrics(result: dict, output_dir: Path, label: str) -> Path | None:
    details = result.get("bestEvaluation", {}).get("details", [])
    if not details:
        return None

    evse_metrics = {"peak": [], "wait": [], "rej": []}
    bss_metrics = {"peak": [], "wait": [], "rej": []}

    for d in details:
        t = d.get("type", "EVSE")
        target = evse_metrics if t == "EVSE" else bss_metrics
        target["peak"].append(d.get("peak_arrivals", 0))
        target["wait"].append(d.get("expected_wait_min", 0))
        target["rej"].append(d.get("p_block", 0) * 100)  # p_block to prawd. blokady

    if not evse_metrics["peak"] and not bss_metrics["peak"]:
        return None

    fig, axes = plt.subplots(1, 3, figsize=(14, 5))
    metrics = [
        ("peak", "Śr. popyt szczytowy", "[EV/h]"),
        ("wait", "Śr. czas oczekiwania", "[min]"),
        ("rej", "Prawd. blokady (Erlang B)", "[%]"),
    ]

    for ax, (key, title, unit) in zip(axes, metrics):
        evse_vals = evse_metrics[key]
        bss_vals = bss_metrics[key]
        data_to_plot = []
        labels = []
        colors = []
        if evse_vals:
            data_to_plot.append(np.mean(evse_vals))
            labels.append("EVSE")
            colors.append(COLORS["evse"])
        if bss_vals:
            data_to_plot.append(np.mean(bss_vals))
            labels.append("BSS")
            colors.append(COLORS["bss"])

        bars = ax.bar(labels, data_to_plot, color=colors, edgecolor="white", linewidth=1.5)
        ax.set_ylabel(unit, fontweight="bold")
        ax.set_title(title, fontweight="bold")
        for bar, val in zip(bars, data_to_plot):
            ax.text(bar.get_x() + bar.get_width() / 2, bar.get_height() + max(data_to_plot) * 0.02,
                    f"{val:.1f}", ha="center", va="bottom", fontsize=10, fontweight="bold")

    fig.suptitle(f"Metryki kolejkowe M/M/s/N — {label}", fontweight="bold", fontsize=14, y=1.02)
    return _save(fig, output_dir, "06_queue_metrics.png")


# ═══════════════════════════════════════════════════════════════
# 7. Zbieżność HV (line)
# ═══════════════════════════════════════════════════════════════

def chart_convergence(result: dict, output_dir: Path, label: str) -> Path | None:
    hv = result.get("convergence", {}).get("hv_history", [])
    if not hv or len(hv) < 2:
        return None

    fig, ax = plt.subplots(figsize=(10, 6))
    gens = list(range(1, len(hv) + 1))
    ax.plot(gens, hv, color=COLORS["primary"], linewidth=2, marker="o", markersize=4)
    ax.fill_between(gens, hv, alpha=0.15, color=COLORS["primary"])

    ax.set_xlabel("Generacja", fontweight="bold")
    ax.set_ylabel("Hypervolume", fontweight="bold")
    ax.set_title(f"Zbieżność NSGA-II (Hypervolume) — {label}", fontweight="bold", pad=15)
    ax.set_xlim(left=1)
    return _save(fig, output_dir, "07_convergence.png")


# ═══════════════════════════════════════════════════════════════
# 8. Mapa stacji (scatter geo)
# ═══════════════════════════════════════════════════════════════

def chart_station_map(result: dict, output_dir: Path, label: str) -> Path | None:
    stations = result.get("bestStations", [])
    if not stations:
        return None

    lats = [s["lat"] for s in stations]
    lngs = [s["lng"] for s in stations]
    types = [s.get("type", "EVSE") for s in stations]
    slots = [s.get("slots", 4) for s in stations]

    fig, ax = plt.subplots(figsize=(11, 11))

    # Kontur Wrocławia (shapefile REJSTAT)
    if HAS_GDP:
        try:
            wro_boundary = Path(__file__).parent.parent.parent / "data" / "wroclaw" / "rejstat_wroclaw_4326.shp"
            if wro_boundary.exists():
                gdf = gpd.read_file(wro_boundary)
                gdf.boundary.plot(ax=ax, color="#333333", linewidth=1.2, alpha=0.6, label="Granica Wrocławia")
        except Exception:
            pass

    for t, color, marker in [("EVSE", COLORS["evse"], "o"), ("BSS", COLORS["bss"], "s")]:
        mask = [tp == t for tp in types]
        t_lats = [l for l, m in zip(lats, mask) if m]
        t_lngs = [l for l, m in zip(lngs, mask) if m]
        t_slots = [s for s, m in zip(slots, mask) if m]
        ax.scatter(t_lngs, t_lats, c=color, s=[min(400, s * 30) for s in t_slots],
                   marker=marker, alpha=0.8, edgecolors="black", linewidth=0.6, zorder=5, label=t)

    ax.set_xlabel("Długość geograficzna  [°E]", fontweight="bold")
    ax.set_ylabel("Szerokość geograficzna  [°N]", fontweight="bold")
    ax.set_title(f"Lokalizacje stacji — {label}", fontweight="bold", pad=15)
    ax.legend(loc="upper right", title="Typ (rozmiar = sloty)")
    ax.set_aspect("equal", adjustable="box")
    ax.set_facecolor("#f8f9fa")
    return _save(fig, output_dir, "08_station_map.png")


# ═══════════════════════════════════════════════════════════════
# 9. Porównanie OSM vs NSGA-II (grouped bar)
# ═══════════════════════════════════════════════════════════════

def chart_comparison_osm_vs_nsga(nsga: dict, osm: dict, output_dir: Path) -> Path | None:
    nm = nsga.get("metrics", {})
    om = osm.get("metrics", {})

    categories = ["CAPEX\n[mln PLN]", "NPV Total\n[mln PLN]", "Koszt społ.\n[tys. PLN]", "Stacje", "Sloty"]
    nsga_vals = [
        nm.get("capex_mln_pln", 0),
        nm.get("npv_total_mln_pln", 0),
        (nm.get("vot_cost_pln", 0) or nm.get("social_cost_pln", 0)) / 1000,
        nm.get("total_stations", 0),
        nm.get("total_slots", 0),
    ]
    osm_vals = [
        om.get("capex_mln_pln", 0),
        om.get("npv_total_mln_pln", 0),
        (om.get("social_cost_pln", 0) or om.get("vot_cost_pln", 0)) / 1000,
        om.get("total_stations", 0),
        om.get("total_slots", 0),
    ]

    fig, ax = plt.subplots(figsize=(12, 6))
    x = np.arange(len(categories))
    width = 0.35

    bars1 = ax.bar(x - width / 2, osm_vals, width, label="OSM (istniejące)", color=COLORS["accent"], edgecolor="white", linewidth=1.5)
    bars2 = ax.bar(x + width / 2, nsga_vals, width, label="NSGA-II (optymalizacja)", color=COLORS["primary"], edgecolor="white", linewidth=1.5)

    ax.set_ylabel("Wartość", fontweight="bold")
    ax.set_title("Porównanie: OSM vs NSGA-II", fontweight="bold", pad=15)
    ax.set_xticks(x)
    ax.set_xticklabels(categories)
    ax.legend()

    # wartości na słupkach
    for bars in [bars1, bars2]:
        for bar in bars:
            h = bar.get_height()
            ax.text(bar.get_x() + bar.get_width() / 2, h + max(osm_vals + nsga_vals) * 0.01,
                    f"{h:.1f}", ha="center", va="bottom", fontsize=9, fontweight="bold")

    return _save(fig, output_dir, "09_comparison_osm_vs_nsga.png")


# ═══════════════════════════════════════════════════════════════
# 10. KPI Summary (tekstowy infographic)
# ═══════════════════════════════════════════════════════════════

def chart_kpi_summary(result: dict, output_dir: Path, label: str) -> Path | None:
    m = result.get("metrics", {})
    bev = result.get("bestEvaluation", {})

    lines = [
        f"{'='*50}",
        f"  PODSUMOWANIE SYMULACJI — {label.upper()}",
        f"{'='*50}",
        "",
        f"  CAPEX:           {m.get('capex_mln_pln', 0):.2f} mln PLN",
        f"  NPV Total:       {m.get('npv_total_mln_pln', 0):.2f} mln PLN",
        f"  Koszt społeczny: {(m.get('vot_cost_pln', 0) or m.get('social_cost_pln', 0)):,.0f} PLN",
        "",
        f"  Stacje:          {m.get('total_stations', 0)}  ({m.get('evse_stations', 0)} EVSE + {m.get('bss_stations', 0)} BSS)",
        f"  Sloty:           {m.get('total_slots', 0)}  (śr. {m.get('avg_slots_per_station', 0)} per stacja)",
        "",
    ]
    if bev.get("coverage_penalty"):
        lines.append(f"  Kara coverage:   {bev['coverage_penalty']:,.0f} PLN")
    if bev.get("rejection_penalty"):
        lines.append(f"  Kara odrzucenia: {bev['rejection_penalty']:,.0f} PLN")
    if bev.get("npv_v2g_revenue"):
        lines.append(f"  V2G revenue:     {bev['npv_v2g_revenue']:,.0f} PLN")

    lines.append("")
    lines.append(f"{'='*50}")

    text = "\n".join(lines)

    fig, ax = plt.subplots(figsize=(10, 6))
    ax.text(0.05, 0.95, text, transform=ax.transAxes, fontsize=13,
            verticalalignment="top", fontfamily="monospace",
            bbox=dict(boxstyle="round,pad=0.8", facecolor="#f5f5f5", edgecolor="#333333", linewidth=2))
    ax.set_xlim(0, 1)
    ax.set_ylim(0, 1)
    ax.axis("off")
    ax.set_title("Podsumowanie liczbowe", fontweight="bold", pad=15)
    return _save(fig, output_dir, "10_kpi_summary.png")


# ═══════════════════════════════════════════════════════════════
# 11. Demand allocation (heatmap bar per hex)
# ═══════════════════════════════════════════════════════════════

def chart_demand_allocation(result: dict, output_dir: Path, label: str) -> Path | None:
    """
    Pokazuje demand przypisany do stacji (top-20 heksagonów z największym demand).
    Wymaga details z fast_evaluator.
    """
    details = result.get("bestEvaluation", {}).get("details", [])
    if not details:
        return None

    # Agreguj demand per hex (fast_evaluator zwraca peak_arrivals)
    hex_demand: dict[str, float] = {}
    for d in details:
        h3 = d.get("h3_index", "unknown")
        demand = d.get("peak_arrivals", 0)
        hex_demand[h3] = hex_demand.get(h3, 0) + demand

    if not hex_demand:
        return None

    top = sorted(hex_demand.items(), key=lambda x: x[1], reverse=True)[:20]
    labels = [h[:8] + "…" for h, _ in top]
    values = [v for _, v in top]

    fig, ax = plt.subplots(figsize=(12, 7))
    colors = plt.cm.YlOrRd(np.linspace(0.3, 0.9, len(values)))
    bars = ax.barh(range(len(labels)), values, color=colors, edgecolor="white", linewidth=0.5)
    ax.set_yticks(range(len(labels)))
    ax.set_yticklabels(labels)
    ax.invert_yaxis()
    ax.set_xlabel("Przydzielony popyt [EV/dzień]", fontweight="bold")
    ax.set_ylabel("H3 Index (top-20)", fontweight="bold")
    ax.set_title(f"Przydział popytu do heksagonów — {label}", fontweight="bold", pad=15)

    for bar, val in zip(bars, values):
        ax.text(val + max(values) * 0.01, bar.get_y() + bar.get_height() / 2,
                f"{val:.0f}", va="center", fontsize=9)

    return _save(fig, output_dir, "11_demand_allocation.png")


# ═══════════════════════════════════════════════════════════════
# 12. ABM vs Fast divergence (scatter)
# ═══════════════════════════════════════════════════════════════

def chart_abm_fast_divergence(result: dict, output_dir: Path, label: str) -> Path | None:
    """
    Porównuje metryki ABM vs Fast evaluator (jeśli dostępne w abmMetrics).
    """
    abm = result.get("abmMetrics", {})
    if not abm:
        return None

    # Próbujemy wyciągnąć przydatne dane
    wait_times = abm.get("all_wait_times_min", [])
    drive_times = abm.get("all_drive_times_min", [])
    trip_times = abm.get("all_total_trip_times_min", [])

    if not wait_times or not drive_times:
        return None

    fig, axes = plt.subplots(1, 3, figsize=(15, 5))

    data_sets = [
        (wait_times, "Czas oczekiwania", "[min]", COLORS["danger"]),
        (drive_times, "Czas dojazdu", "[min]", COLORS["accent"]),
        (trip_times, "Całkowity czas obsługi", "[min]", COLORS["primary"]),
    ]

    for ax, (vals, title, unit, color) in zip(axes, data_sets):
        if not vals:
            continue
        vals_arr = np.array(vals)
        # Pomiń ekstremalne outliery (>99 percentyl) dla lepszej czytelności
        vmax = np.percentile(vals_arr, 99)
        vmin = max(0, np.percentile(vals_arr, 1))
        filtered = vals_arr[(vals_arr >= vmin) & (vals_arr <= vmax)]
        ax.hist(filtered, bins=30, color=color, edgecolor="white", alpha=0.85, range=(vmin, vmax))
        ax.axvline(np.mean(vals_arr), color="black", linestyle="--", linewidth=2, label=f"μ = {np.mean(vals_arr):.1f}")
        ax.set_xlabel(unit, fontweight="bold")
        ax.set_ylabel("Liczba agentów", fontweight="bold")
        ax.set_title(title, fontweight="bold")
        ax.legend()

    fig.suptitle(f"Rozkłady czasów ABM — {label}", fontweight="bold", fontsize=14, y=1.02)
    return _save(fig, output_dir, "12_abm_histograms.png")


# ═══════════════════════════════════════════════════════════════
# 13. Utilization per station (bar)
# ═══════════════════════════════════════════════════════════════

def chart_station_utilization(result: dict, output_dir: Path, label: str) -> Path | None:
    details = result.get("bestEvaluation", {}).get("details", [])
    if not details:
        return None

    # Top-20 stacji z najwyższym p_block (Erlang B)
    sorted_details = sorted(details, key=lambda d: d.get("p_block", 0), reverse=True)[:20]
    labels = [f"{d.get('type', 'EVSE')}\n{d.get('h3_index', '???')[:6]}" for d in sorted_details]
    pblocks = [d.get("p_block", 0) * 100 for d in sorted_details]

    fig, ax = plt.subplots(figsize=(12, 7))
    colors = [COLORS["evse"] if d.get("type") == "EVSE" else COLORS["bss"] for d in sorted_details]
    bars = ax.barh(range(len(labels)), pblocks, color=colors, edgecolor="white", linewidth=0.5)
    ax.set_yticks(range(len(labels)))
    ax.set_yticklabels(labels, fontsize=8)
    ax.invert_yaxis()
    ax.set_xlabel("Prawdopodobieństwo blokady (Erlang B) [%]", fontweight="bold")
    ax.set_title(f"Najbardziej przeciążone stacje (top-20) — {label}", fontweight="bold", pad=15)

    for bar, val in zip(bars, pblocks):
        ax.text(val + max(pblocks) * 0.01, bar.get_y() + bar.get_height() / 2, f"{val:.1f}%",
                va="center", fontsize=8, fontweight="bold")

    return _save(fig, output_dir, "13_station_utilization.png")


# ═══════════════════════════════════════════════════════════════
# 14. Sloty vs odległość od centrum (bar)
# ═══════════════════════════════════════════════════════════════

def _haversine_km(lat1: float, lng1: float, lat2: float, lng2: float) -> float:
    """Odległość haversine [km]."""
    R = 6371.0
    phi1, phi2 = np.radians(lat1), np.radians(lat2)
    dphi = np.radians(lat2 - lat1)
    dlambda = np.radians(lng2 - lng1)
    a = np.sin(dphi / 2) ** 2 + np.cos(phi1) * np.cos(phi2) * np.sin(dlambda / 2) ** 2
    return 2 * R * np.arctan2(np.sqrt(a), np.sqrt(1 - a))


def chart_slots_vs_distance(result: dict, output_dir: Path, label: str) -> Path | None:
    stations = result.get("bestStations", [])
    if not stations:
        return None

    WRO_CENTER = (51.1079, 17.0385)

    # Przedziały odległości [km]
    bins = [0, 1, 2, 3, 4, 5, 7, 10, 15, 20]
    bin_labels = ["0–1", "1–2", "2–3", "3–4", "4–5", "5–7", "7–10", "10–15", "15–20"]

    def avg_slots(stations_subset):
        if not stations_subset:
            return [0] * len(bin_labels)
        dists = [_haversine_km(s["lat"], s["lng"], WRO_CENTER[0], WRO_CENTER[1]) for s in stations_subset]
        slots = [s.get("slots", 0) for s in stations_subset]
        means = []
        for i in range(len(bins) - 1):
            vals = [sl for d, sl in zip(dists, slots) if bins[i] <= d < bins[i + 1]]
            means.append(sum(vals) / len(vals) if vals else 0)
        return means

    evse = [s for s in stations if s.get("type") == "EVSE"]
    bss = [s for s in stations if s.get("type") == "BSS"]

    evse_means = avg_slots(evse)
    bss_means = avg_slots(bss)
    all_means = avg_slots(stations)

    fig, axes = plt.subplots(1, 3, figsize=(15, 5.5))
    data_sets = [
        (evse_means, "EVSE", COLORS["evse"]),
        (bss_means, "BSS", COLORS["bss"]),
        (all_means, "Wszystkie stacje", COLORS["primary"]),
    ]

    for ax, (means, title, color) in zip(axes, data_sets):
        bars = ax.bar(bin_labels, means, color=color, edgecolor="white", linewidth=1.5, alpha=0.85)
        ax.set_xlabel("Odległość od centrum Wrocławia [km]", fontweight="bold")
        ax.set_ylabel("Śr. liczba slotów", fontweight="bold")
        ax.set_title(title, fontweight="bold")
        ax.set_ylim(bottom=0)
        # wartości na słupkach
        for bar, val in zip(bars, means):
            if val > 0:
                ax.text(bar.get_x() + bar.get_width() / 2, bar.get_height() + max(means) * 0.02,
                        f"{val:.1f}", ha="center", va="bottom", fontsize=9, fontweight="bold")

    fig.suptitle(f"Średnia liczba slotów vs odległość od centrum — {label}", fontweight="bold", fontsize=14, y=1.02)
    return _save(fig, output_dir, "14_slots_vs_distance.png")


# ═══════════════════════════════════════════════════════════════
# 15. Skupienie stacji w centrum vs przedmieścia (grouped bar)
# ═══════════════════════════════════════════════════════════════

def chart_station_concentration(result: dict, output_dir: Path, label: str) -> Path | None:
    stations = result.get("bestStations", []) or result.get("stations", [])
    if not stations:
        return None

    WRO_CENTER = (51.1079, 17.0385)

    # Przedziały odległości [km] — szersze, żeby pokazać centrum vs przedmieścia
    bins = [0, 2, 4, 6, 8, 10, 15, 20]
    bin_labels = ["0–2", "2–4", "4–6", "6–8", "8–10", "10–15", "15–20"]

    def count_stations(stations_subset):
        if not stations_subset:
            return [0] * len(bin_labels)
        dists = [_haversine_km(s["lat"], s["lng"], WRO_CENTER[0], WRO_CENTER[1]) for s in stations_subset]
        counts = []
        for i in range(len(bins) - 1):
            cnt = sum(1 for d in dists if bins[i] <= d < bins[i + 1])
            counts.append(cnt)
        return counts

    evse = [s for s in stations if s.get("type") == "EVSE"]
    bss = [s for s in stations if s.get("type") == "BSS"]

    evse_counts = count_stations(evse)
    bss_counts = count_stations(bss)

    fig, ax = plt.subplots(figsize=(12, 6))
    x = np.arange(len(bin_labels))
    width = 0.35

    bars1 = ax.bar(x - width / 2, evse_counts, width, label="EVSE", color=COLORS["evse"], edgecolor="white", linewidth=1.5)
    bars2 = ax.bar(x + width / 2, bss_counts, width, label="BSS", color=COLORS["bss"], edgecolor="white", linewidth=1.5)

    ax.set_xlabel("Odległość od centrum Wrocławia [km]", fontweight="bold")
    ax.set_ylabel("Liczba stacji", fontweight="bold")
    ax.set_title(f"Rozmieszczenie stacji: centrum vs przedmieścia — {label}", fontweight="bold", pad=15)
    ax.set_xticks(x)
    ax.set_xticklabels(bin_labels)
    ax.legend()

    # wartości na słupkach
    for bars in [bars1, bars2]:
        for bar in bars:
            h = bar.get_height()
            if h > 0:
                ax.text(bar.get_x() + bar.get_width() / 2, h + max(max(evse_counts), max(bss_counts)) * 0.02,
                        str(int(h)), ha="center", va="bottom", fontsize=9, fontweight="bold")

    # Dodaj pionowe linie rozdzielające strefy
    ax.axvline(x=1.5, color="gray", linestyle="--", alpha=0.3, linewidth=1)
    ax.axvline(x=4.5, color="gray", linestyle="--", alpha=0.3, linewidth=1)
    ax.text(0.5, ax.get_ylim()[1] * 0.95, "Centrum", ha="center", va="top", fontsize=9, color="gray", fontstyle="italic")
    ax.text(3, ax.get_ylim()[1] * 0.95, "Śródmieście", ha="center", va="top", fontsize=9, color="gray", fontstyle="italic")
    ax.text(5.5, ax.get_ylim()[1] * 0.95, "Przedmieścia", ha="center", va="top", fontsize=9, color="gray", fontstyle="italic")

    return _save(fig, output_dir, "15_station_concentration.png")


# ═══════════════════════════════════════════════════════════════
# 16-20. Two-Epoch charts (kalibracja closed-loop)
# ═══════════════════════════════════════════════════════════════

def generate_epoch_charts(two_epoch_data: dict, base_dir: Path) -> list[Path]:
    """Generuje wykresy Two-Epoch do base_dir/epochs/."""
    out = base_dir / "epochs"
    paths: list[Path] = []
    paths.append(chart_epoch_pareto(two_epoch_data, out))
    paths.append(chart_epoch_divergence(two_epoch_data, out))
    paths.append(chart_epoch_correlation(two_epoch_data, out))
    paths.append(chart_epoch_hot_hexes(two_epoch_data, out))
    paths.append(chart_epoch_kpi(two_epoch_data, out))
    return [p for p in paths if p is not None]


def chart_epoch_pareto(data: dict, output_dir: Path) -> Path | None:
    """Scatter: Epoch 1 vs Epoch 2 Front Pareto."""
    e1 = data.get("epoch1", {}).get("pareto", [])
    e2 = data.get("epoch2", {}).get("pareto", [])
    if not e1 or not e2:
        return None

    fig, ax = plt.subplots(figsize=(10, 7))
    ax.scatter(
        [p["capex_mln"] for p in e1], [p["social_cost"] for p in e1],
        c=COLORS["danger"], s=60, alpha=0.7, edgecolors="white", linewidth=0.5, label="Epoch 1 (bez kalibracji)",
    )
    ax.scatter(
        [p["capex_mln"] for p in e2], [p["social_cost"] for p in e2],
        c=COLORS["primary"], s=60, alpha=0.7, edgecolors="white", linewidth=0.5, label="Epoch 2 (ze kalibracją)",
    )
    ax.set_xlabel("NPV Total  [mln PLN]", fontweight="bold")
    ax.set_ylabel("Koszt społeczny  [PLN]", fontweight="bold")
    ax.set_title("Front Pareto: Epoch 1 vs Epoch 2", fontweight="bold", pad=15)
    ax.legend(loc="upper right")
    ax.set_xlim(left=0)
    ax.set_ylim(bottom=0)
    return _save(fig, output_dir, "15_epoch_pareto.png")


def chart_epoch_divergence(data: dict, output_dir: Path) -> Path | None:
    """Bar chart: średnia rozbieżność Fast↔ABM per epoch."""
    e1r = data.get("epoch1", {}).get("refined", [])
    e2r = data.get("epoch2", {}).get("refined", [])
    if not e1r or not e2r:
        return None

    def avg_delta(refined, key):
        vals = [abs(r.get(key, 0)) for r in refined if r.get(key) is not None]
        return sum(vals) / len(vals) if vals else 0

    e1_f1 = avg_delta(e1r, "delta_f1_pct")
    e1_f2 = avg_delta(e1r, "delta_f2_pct")
    e2_f1 = avg_delta(e2r, "delta_f1_pct")
    e2_f2 = avg_delta(e2r, "delta_f2_pct")

    fig, ax = plt.subplots(figsize=(10, 6))
    x = np.arange(2)
    width = 0.35
    bars1 = ax.bar(x - width / 2, [e1_f1, e1_f2], width, label="Epoch 1", color=COLORS["danger"], edgecolor="white", linewidth=1.5)
    bars2 = ax.bar(x + width / 2, [e2_f1, e2_f2], width, label="Epoch 2", color=COLORS["primary"], edgecolor="white", linewidth=1.5)

    ax.set_ylabel("Śr. rozbieżność Fast↔ABM  [%]", fontweight="bold")
    ax.set_title("Rozbieżność modelu analitycznego vs ABM", fontweight="bold", pad=15)
    ax.set_xticks(x)
    ax.set_xticklabels(["f1 (NPV Total)", "f2 (koszt społ.)"])
    ax.legend()

    for bars in [bars1, bars2]:
        for bar in bars:
            h = bar.get_height()
            ax.text(bar.get_x() + bar.get_width() / 2, h + max([e1_f1, e1_f2, e2_f1, e2_f2]) * 0.02,
                    f"{h:.1f}%", ha="center", va="bottom", fontsize=10, fontweight="bold")

    return _save(fig, output_dir, "16_epoch_divergence.png")


def chart_epoch_correlation(data: dict, output_dir: Path) -> Path | None:
    """Bar chart: korelacja Fast↔ABM (f2)."""
    comp = data.get("comparison", {})
    c1 = comp.get("correlation_epoch1", 0)
    c2 = comp.get("correlation_epoch2", 0)
    if c1 == 0 and c2 == 0:
        return None

    fig, ax = plt.subplots(figsize=(8, 6))
    bars = ax.bar(
        ["Epoch 1", "Epoch 2"], [c1, c2],
        color=[COLORS["danger"], COLORS["primary"]], edgecolor="white", linewidth=1.5,
    )
    ax.set_ylabel("Współczynnik korelacji ρ", fontweight="bold")
    ax.set_title("Korelacja Fast↔ABM (f2)", fontweight="bold", pad=15)
    ax.set_ylim(0, 1)

    for bar, val in zip(bars, [c1, c2]):
        ax.text(bar.get_x() + bar.get_width() / 2, val + 0.02,
                f"{val:.3f}", ha="center", va="bottom", fontsize=12, fontweight="bold")

    return _save(fig, output_dir, "17_epoch_correlation.png")


def chart_epoch_hot_hexes(data: dict, output_dir: Path) -> Path | None:
    """Horizontal bar: top-15 hot hexagony (congestion factor)."""
    hot = data.get("epoch2", {}).get("calibration", {}).get("hot_hexes", [])
    if not hot:
        return None

    top = hot[:15]
    labels = [h["h3_index"][-6:] for h in top]
    factors = [h["factor"] for h in top]

    fig, ax = plt.subplots(figsize=(10, 7))
    colors = [COLORS["danger"] if f > 2 else COLORS["evse"] if f > 1.5 else COLORS["primary"] for f in factors]
    bars = ax.barh(range(len(labels)), factors, color=colors, edgecolor="white", linewidth=0.5)
    ax.set_yticks(range(len(labels)))
    ax.set_yticklabels(labels)
    ax.invert_yaxis()
    ax.set_xlabel("Congestion factor (>1 = niedoszacowane)", fontweight="bold")
    ax.set_ylabel("H3 Index (ostatnie 6 znaków)", fontweight="bold")
    ax.set_title("Top-15 'gorących' heksagonów po kalibracji", fontweight="bold", pad=15)

    for bar, val in zip(bars, factors):
        ax.text(val + 0.02, bar.get_y() + bar.get_height() / 2, f"{val:.2f}",
                va="center", fontsize=9, fontweight="bold")

    return _save(fig, output_dir, "18_epoch_hot_hexes.png")


def chart_epoch_kpi(data: dict, output_dir: Path) -> Path | None:
    """Tekstowy podsumowanie Two-Epoch."""
    comp = data.get("comparison", {})
    if not comp:
        return None

    lines = [
        f"{'='*55}",
        "  TWO-EPOCH OPTIMIZATION — PODSUMOWANIE",
        f"{'='*55}",
        "",
        f"  Śr. ABM f1 (NPV Total):",
        f"    Epoch 1: {comp.get('avg_abm_f1_mln_epoch1', 0):.2f} mln PLN",
        f"    Epoch 2: {comp.get('avg_abm_f1_mln_epoch2', 0):.2f} mln PLN",
        f"    Δ:       {comp.get('delta_f1_pct', 0):+.1f}%",
        "",
        f"  Śr. ABM f2 (koszt społ.):",
        f"    Epoch 1: {comp.get('avg_abm_f2_epoch1', 0):,.0f} PLN",
        f"    Epoch 2: {comp.get('avg_abm_f2_epoch2', 0):,.0f} PLN",
        f"    Δ:       {comp.get('delta_f2_pct', 0):+.1f}%",
        "",
        f"  Korelacja Fast↔ABM (f2):",
        f"    Epoch 1: ρ = {comp.get('correlation_epoch1', 0):.3f}",
        f"    Epoch 2: ρ = {comp.get('correlation_epoch2', 0):.3f}",
        "",
        f"{'='*55}",
    ]

    text = "\n".join(lines)
    fig, ax = plt.subplots(figsize=(10, 7))
    ax.text(0.05, 0.95, text, transform=ax.transAxes, fontsize=12,
            verticalalignment="top", fontfamily="monospace",
            bbox=dict(boxstyle="round,pad=0.8", facecolor="#f5f5f5", edgecolor="#333333", linewidth=2))
    ax.set_xlim(0, 1)
    ax.set_ylim(0, 1)
    ax.axis("off")
    ax.set_title("Podsumowanie kalibracji Two-Epoch", fontweight="bold", pad=15)
    return _save(fig, output_dir, "19_epoch_kpi.png")
