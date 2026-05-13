"""
Closed-loop kalibracja Warstwy 1 na podstawie wyników ABM (Warstwa 2).

Idea (Two-Epoch Optimization):
    Epoch 1: NSGA-II z defaultowymi wagami → top-k → ABM → metryki rozbieżności
    Kalibracja: dla każdego heksagonu liczy congestion_factor = actual_p_block / predicted
    Epoch 2: NSGA-II z zaktualizowanymi wagami → top-k → ABM → porównanie

Zgodnie z rekomendacją z literatury (closed-loop feedback między warstwami planowania
i operacyjną), system uczy się na swoich błędach i koryguje Front Pareto w kolejnej iteracji.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass, field
from pathlib import Path
from typing import Dict, List, Optional

import pandas as pd

from backend.config import CACHE_DIR

logger = logging.getLogger(__name__)

CALIBRATION_PARQUET = CACHE_DIR / "h3_calibration.parquet"


@dataclass
class HexCalibration:
    """
    Mapa skalibrowanych wag per heksagon.

    congestion_factor > 1.0 → heksagon jest "gorętszy" niż przewiduje model Huffa.
        Warstwa 1 niedoszacowuje kolejek → w Epoch 2 zmniejszamy atrakcyjność.
    congestion_factor < 1.0 → heksagon jest "zimniejszy" niż przewiduje Huff.
        Warstwa 1 przeszacowuje popyt → w Epoch 2 zwiększamy atrakcyjność.
    congestion_factor = 1.0 → neutralny (brak korekty).

    Klucz słownika: h3_index (str). Wartość: float w zakresie [0.5, 3.0].
    """
    factors: Dict[str, float] = field(default_factory=dict)
    # Metadane — ile iteracji ABM użyto do kalibracji i kiedy
    n_samples: int = 0
    epoch: int = 0

    def get(self, h3_index: str, default: float = 1.0) -> float:
        """Zwraca congestion_factor dla heksagonu (1.0 jeśli brak danych)."""
        return self.factors.get(h3_index, default)

    def is_empty(self) -> bool:
        return len(self.factors) == 0

    def save(self, path: Path = CALIBRATION_PARQUET) -> None:
        """Zapis do parquet (h3_index, factor, epoch, n_samples)."""
        rows = [
            {"h3_index": h, "factor": f, "epoch": self.epoch, "n_samples": self.n_samples}
            for h, f in self.factors.items()
        ]
        if not rows:
            logger.warning("Brak danych kalibracji do zapisu.")
            return
        df = pd.DataFrame(rows)
        df.to_parquet(path, index=False)
        logger.info(
            "Kalibracja zapisana: %s (%d heksagonów, epoch=%d, n_samples=%d)",
            path, len(df), self.epoch, self.n_samples,
        )

    @classmethod
    def load(cls, path: Path = CALIBRATION_PARQUET) -> Optional["HexCalibration"]:
        """Wczytuje kalibrację z parquet. Zwraca None jeśli nie istnieje."""
        if not path.exists():
            return None
        df = pd.read_parquet(path)
        if df.empty:
            return None
        factors = dict(zip(df["h3_index"], df["factor"]))
        epoch = int(df["epoch"].iloc[0]) if "epoch" in df.columns else 0
        n_samples = int(df["n_samples"].iloc[0]) if "n_samples" in df.columns else 0
        logger.info(
            "Kalibracja wczytana: %s (%d heksagonów, epoch=%d)",
            path, len(factors), epoch,
        )
        return cls(factors=factors, epoch=epoch, n_samples=n_samples)


def learn_from_abm(
    refined_results: List[Dict],
    fast_details_by_solution: List[List[Dict]],
    prev_calibration: Optional[HexCalibration] = None,
    smoothing: float = 0.3,
    clip_range: tuple = (0.5, 3.0),
) -> HexCalibration:
    """
    Oblicz congestion_factor per heksagon na podstawie rozbieżności Fast vs ABM.

    Dla każdego heksagonu stacji w top-k rozwiązaniach:
        congestion_factor = actual_p_block / max(predicted_p_block, epsilon)

    Jeśli ten sam heksagon pojawia się w wielu rozwiązaniach, uśredniamy factors.
    Wygładzamy z poprzednią kalibracją (exponential moving average) żeby uniknąć
    nagłych skoków między epokami.

    Args:
        refined_results: Wyniki ABM z run_optimization() — lista dict z kluczami:
            "pareto_idx", "configs", "abm_metrics".
        fast_details_by_solution: Lista list details z fast_evaluator per rozwiązanie.
            Używana do wyciągnięcia predicted p_block per heksagon.
        prev_calibration: Poprzednia kalibracja (opcjonalna) do wygładzania.
        smoothing: Waga nowej kalibracji w EMA: new = smoothing*new + (1-smoothing)*prev.
        clip_range: Zakres w jakim clampujemy factory (unika outlierów).

    Returns:
        HexCalibration z nowymi factors.
    """
    if not refined_results:
        logger.warning("Brak wyników ABM do kalibracji — zwracam pustą kalibrację.")
        return HexCalibration(epoch=(prev_calibration.epoch + 1) if prev_calibration else 1)

    # Dict: h3_index → list of (predicted, actual) par
    hex_measurements: Dict[str, List[tuple]] = {}

    for sol_idx, refined in enumerate(refined_results):
        abm_metrics = refined.get("abm_metrics", {})
        station_metrics = abm_metrics.get("station_metrics", {})
        if not station_metrics:
            continue

        # Mapa: h3_index → fast predicted p_block (z details tej samej konfiguracji)
        fast_details = (
            fast_details_by_solution[sol_idx]
            if sol_idx < len(fast_details_by_solution)
            else []
        )
        predicted_map = {d["h3_index"]: d.get("p_block", 0.0) for d in fast_details}

        # Dla każdej stacji w ABM: porównaj actual vs predicted
        for st_id, sm in station_metrics.items():
            h3 = sm.get("h3_index")
            if not h3:
                continue
            served = sm.get("customers_served", 0)
            rejected = sm.get("customers_rejected", 0)
            total = served + rejected
            if total == 0:
                continue  # Brak ruchu na stacji — nie uczymy się
            actual_p_block = rejected / total
            predicted = predicted_map.get(h3, 0.01)
            # Unikaj dzielenia przez 0
            predicted = max(predicted, 0.01)

            hex_measurements.setdefault(h3, []).append((predicted, actual_p_block))

    # Uśrednij per heksagon i clip
    eps = 1e-6
    new_factors: Dict[str, float] = {}
    for h3, measurements in hex_measurements.items():
        # Średnia ważona: suma aktualnych / suma przewidywanych
        sum_pred = sum(p for p, _ in measurements) + eps
        sum_actual = sum(a for _, a in measurements)
        raw_factor = sum_actual / sum_pred
        # Clip
        factor = max(clip_range[0], min(clip_range[1], raw_factor))
        new_factors[h3] = factor

    # Exponential moving average z poprzednią kalibracją
    if prev_calibration and not prev_calibration.is_empty():
        merged: Dict[str, float] = {}
        all_hexes = set(new_factors.keys()) | set(prev_calibration.factors.keys())
        for h3 in all_hexes:
            new_v = new_factors.get(h3, 1.0)
            prev_v = prev_calibration.factors.get(h3, 1.0)
            merged[h3] = smoothing * new_v + (1 - smoothing) * prev_v
        new_factors = merged

    calibration = HexCalibration(
        factors=new_factors,
        n_samples=len(refined_results),
        epoch=(prev_calibration.epoch + 1) if prev_calibration else 1,
    )

    # Diagnostyka
    factors_arr = list(new_factors.values())
    if factors_arr:
        import numpy as np
        logger.info(
            "Kalibracja Epoch %d: %d heksagonów, factor min=%.2f mean=%.2f max=%.2f",
            calibration.epoch,
            len(factors_arr),
            min(factors_arr),
            np.mean(factors_arr),
            max(factors_arr),
        )
        # Heksagony "gorące" (chronicznie niedoszacowane)
        hot = [h for h, f in new_factors.items() if f > 1.5]
        if hot:
            logger.info("  %d heksagonów wymaga korekty > 1.5× (niedoszacowane)", len(hot))

    return calibration
