/**
 * Konfiguracja stałych do estymatora czasu symulacji NSGA-II.
 *
 * KALIBRACJA (22-core Linux, pymoo 0.6.1, po Pakiecie A+B):
 * ---------------------------------------------------------
 * Benchmark pop=100, gen=60, max_st=75, demand=12000:
 *   - Sekwencyjnie (1 proc):  221s → k = 221 / (100×60×75) = 4.9e-5
 *   - 4 workers:               50s → k = 50  / (100×60×75) = 1.1e-5
 *   - 8 workers (auto):        36s → k = 36  / (100×60×75) = 8.0e-6
 *
 * Dodajemy konserwatywny margines (×1.15) na wariancję sprzętu użytkownika.
 *
 * UWAGA: te stałe muszą być zsynchronizowane z podobnymi w backend/api.py
 * (est_time_s w run_simulation).
 */

/** Współczynnik sekwencyjny [s per (pop × gen × max_stations)]. */
export const NSGA2_EVAL_K_SEQ = 5.6e-5;

/** Współczynnik parallel (8 workers auto) [s per (pop × gen × max_stations)]. */
export const NSGA2_EVAL_K_PARALLEL = 9.2e-6;

/** Statyczny overhead (init + decode + save) [s]. */
export const NSGA2_OVERHEAD_SECONDS = 8;

/** Domyślna liczba workerów w parallel (dla sanity). */
export const NSGA2_PARALLEL_DEFAULT_WORKERS = 8;

/** Oszczędność early stopping (~ ile generacji się pomija). */
export const NSGA2_EARLY_STOPPING_FACTOR = 0.75;  // -25% średnio
