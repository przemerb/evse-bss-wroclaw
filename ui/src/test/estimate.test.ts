import { describe, it, expect } from 'vitest';
import { estimateSimulationTime, formatDuration } from '../lib/estimate';

describe('estimateSimulationTime', () => {
  it('returns reasonable estimate for small config', () => {
    const est = estimateSimulationTime({
      popSize: 30, nGen: 20, maxStations: 20, dailyDemand: 3000,
    });
    // Mały scenariusz: kilka-kilkanaście sekund
    expect(est.seconds).toBeGreaterThan(5);
    expect(est.seconds).toBeLessThan(40);
    expect(est.uncertain).toBe(false);
    expect(est.formatted).toMatch(/^~\d+/);
  });

  it('scales roughly linearly with pop × gen × max_st', () => {
    const small = estimateSimulationTime({
      popSize: 100, nGen: 50, maxStations: 200, dailyDemand: 0,
    });
    const doubled = estimateSimulationTime({
      popSize: 200, nGen: 100, maxStations: 200, dailyDemand: 0,
    });
    // 4× więcej ewaluacji → czas powinien być wyraźnie większy
    expect(doubled.seconds).toBeGreaterThan(small.seconds * 2);
  });

  it('flags uncertain for extreme parameters', () => {
    const extreme = estimateSimulationTime({
      popSize: 200, nGen: 200, maxStations: 300, dailyDemand: 25000,
    });
    expect(extreme.uncertain).toBe(true);
  });

  it('sequential mode is much slower than parallel', () => {
    const seq = estimateSimulationTime({
      popSize: 100, nGen: 100, maxStations: 200,
      useParallel: false, dailyDemand: 0,
    });
    const par = estimateSimulationTime({
      popSize: 100, nGen: 100, maxStations: 200,
      useParallel: true, dailyDemand: 0,
    });
    // Parallel ~6× szybszy na czystych ewaluacjach
    expect(seq.seconds).toBeGreaterThan(par.seconds * 3);
  });

  it('early stopping reduces estimated time', () => {
    const withES = estimateSimulationTime({
      popSize: 100, nGen: 100, maxStations: 200,
      earlyStopping: true, dailyDemand: 0,
    });
    const withoutES = estimateSimulationTime({
      popSize: 100, nGen: 100, maxStations: 200,
      earlyStopping: false, dailyDemand: 0,
    });
    expect(withES.seconds).toBeLessThan(withoutES.seconds);
  });

  it('returns at least 5 seconds (minimum)', () => {
    const tiny = estimateSimulationTime({
      popSize: 1, nGen: 1, maxStations: 5, dailyDemand: 0,
    });
    expect(tiny.seconds).toBeGreaterThanOrEqual(5);
  });
});

describe('formatDuration', () => {
  it('formats seconds', () => {
    expect(formatDuration(12)).toBe('~12s');
    expect(formatDuration(45)).toBe('~45s');
  });

  it('formats minutes without seconds when close', () => {
    expect(formatDuration(60)).toBe('~1 min');
    expect(formatDuration(65)).toBe('~1 min');  // 5s < 10
  });

  it('formats minutes with seconds', () => {
    expect(formatDuration(90)).toBe('~1 min 30s');
    expect(formatDuration(150)).toBe('~2 min 30s');
  });

  it('formats hours', () => {
    expect(formatDuration(3700)).toBe('~1h 1 min');
    expect(formatDuration(7200)).toBe('~2h 0 min');
  });
});
