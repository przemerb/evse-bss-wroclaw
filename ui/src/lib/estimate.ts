/**
 * Estymator czasu trwania symulacji NSGA-II.
 *
 * Model kalibrowany na realnych pomiarach (22-core Linux, pymoo 0.6.1):
 *   - Sekwencyjnie: ~5e-4 s per (eval × slots_avg)
 *   - Parallel 8 workers: ~8e-5 s per (eval × slots_avg) → ~6× speedup
 *
 * Dodatkowe stałe overhead:
 *   - Init/decode/ABM quick: ~15-30s (niezależne od pop/gen)
 *   - ABM quick dla best solution: ~20s (tylko gdy daily_demand > 0)
 *
 * Formuła:
 *   T = overhead + (pop × gen × max_stations × k) / parallel_factor
 */

import {
  NSGA2_EVAL_K_SEQ,
  NSGA2_EVAL_K_PARALLEL,
  NSGA2_OVERHEAD_SECONDS,
  NSGA2_PARALLEL_DEFAULT_WORKERS,
  NSGA2_EARLY_STOPPING_FACTOR,
} from './estimateConfig';

export interface SimEstimateParams {
  popSize: number;
  nGen: number;
  maxStations: number;
  dailyDemand?: number;   // wpływa na ABM quick
  useParallel?: boolean;  // domyślnie true (backend auto)
  earlyStopping?: boolean; // domyślnie true — oszczędza ~30% generacji
}

export interface SimEstimate {
  /** Przewidywany czas w sekundach. */
  seconds: number;
  /** Sformatowany string (np. "~2 min 15s"). */
  formatted: string;
  /** Czy przewidywanie jest niepewne (dużo parametrów skrajnych). */
  uncertain: boolean;
}

/**
 * Estymuje czas pojedynczego uruchomienia NSGA-II + post-processingu.
 * Wartości są przybliżone — rzeczywisty czas zależy od sprzętu, cache'u CPU itd.
 */
export function estimateSimulationTime(params: SimEstimateParams): SimEstimate {
  const {
    popSize,
    nGen,
    maxStations,
    dailyDemand = 0,
    useParallel = true,
    earlyStopping = true,
  } = params;

  // Clamp inputów — zapobiega absurdalnym estymatom
  const pop = Math.max(1, Math.min(500, popSize));
  const gen = Math.max(1, Math.min(500, nGen));
  const maxSt = Math.max(5, Math.min(500, maxStations));

  const k = useParallel ? NSGA2_EVAL_K_PARALLEL : NSGA2_EVAL_K_SEQ;
  const parallelFactor = useParallel ? NSGA2_PARALLEL_DEFAULT_WORKERS / 8 : 1; // normalizacja
  // k już uwzględnia parallel, więc parallelFactor nie jest potrzebny w formule;
  // zachowany dla czytelności (jeśli w przyszłości ktoś zmieni liczbę workerów).

  // Ewaluacje: pop × gen × max_stations (im większy chromosom, tym wolniej)
  let evalsSeconds = pop * gen * maxSt * k;

  // Early stopping oszczędza ~30% generacji w typowym scenariuszu
  if (earlyStopping) {
    evalsSeconds *= NSGA2_EARLY_STOPPING_FACTOR;
  }

  // ABM quick dla best solution (API zawsze go uruchamia, skaluje z popytem)
  const abmQuickSeconds = dailyDemand > 0
    ? Math.min(30, 5 + dailyDemand / 600)  // 5-30s dla 0-15000 popytu
    : 0;

  const total = NSGA2_OVERHEAD_SECONDS + evalsSeconds + abmQuickSeconds;

  // Niepewność: gdy parametry są skrajne (max_stations > 200 lub pop × gen > 30k)
  const uncertain = maxSt > 200 || pop * gen > 30000;

  return {
    seconds: Math.max(5, Math.round(total)),
    formatted: formatDuration(total),
    uncertain,
  };
}

/**
 * Formatuje czas w sekundach jako czytelny string.
 * Przykłady: "~12s", "~2 min", "~5 min 30s", "~1h 20 min"
 */
export function formatDuration(seconds: number): string {
  if (seconds < 60) {
    return `~${Math.round(seconds)}s`;
  }
  if (seconds < 3600) {
    const min = Math.floor(seconds / 60);
    const sec = Math.round(seconds % 60);
    if (sec < 10) return `~${min} min`;
    return `~${min} min ${sec}s`;
  }
  const h = Math.floor(seconds / 3600);
  const min = Math.floor((seconds % 3600) / 60);
  return `~${h}h ${min} min`;
}
