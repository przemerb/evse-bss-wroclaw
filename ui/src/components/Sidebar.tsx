import React from 'react';
import type { SimProgress } from '../hooks/useSimProgress';
import { estimateSimulationTime } from '../lib/estimate';

export interface SimParams {
  h3Resolution: number;
  trafficFactor: number;
  batteryCapacity: number;
  vot: number;
  socThreshold: number;
  popSize: number;
  nGen: number;
  maxStations: number;
  dailyDemand: number;
}

interface SidebarProps {
  params: SimParams;
  onChange: (key: keyof SimParams, value: number) => void;
  onGenerateH3: () => void;
  onRunSim: () => void;
  onStopSim?: () => void;
  onSimulateExisting?: () => void;
  loading: boolean;
  loadingExisting?: boolean;
  progress?: SimProgress;
  children?: React.ReactNode;
}

const resLabels: Record<number, string> = {
  7: '7 (~4.8 km)',
  8: '8 (~0.7 km)',
  9: '9 (~0.2 km)',
  10: '10 (~0.07 km)',
};

const Sidebar: React.FC<SidebarProps> = ({ params, onChange, onGenerateH3, onRunSim, onStopSim, onSimulateExisting, loading, loadingExisting, progress, children }) => {
  // Estymata czasu symulacji — przeliczana za każdym razem gdy zmieniają się parametry.
  // Działa PRZED kliknięciem "Uruchom" — daje user'owi natychmiastowy feedback
  // o wpływie zmian suwaka (np. przesunięcie Gen=100 → 200 pokazuje podwójny czas).
  const estimate = React.useMemo(
    () => estimateSimulationTime({
      popSize: params.popSize,
      nGen: params.nGen,
      maxStations: params.maxStations,
      dailyDemand: params.dailyDemand,
      useParallel: true,  // backend domyślnie używa Pool
      earlyStopping: true,
    }),
    [params.popSize, params.nGen, params.maxStations, params.dailyDemand],
  );

  // Interpolowany progres na podstawie upływu czasu vs estymata.
  // Pokazuje płynny wzrost w okresie zanim backend zacznie raportować postęp
  // (pierwsze ~2s polla) oraz wypełnia luki między aktualizacjami z serwera.
  const [interpolatedPercent, setInterpolatedPercent] = React.useState(0);
  const [elapsedSec, setElapsedSec] = React.useState(0);

  React.useEffect(() => {
    if (!loading) {
      setInterpolatedPercent(0);
      setElapsedSec(0);
      return;
    }
    const startedAt = Date.now();
    const interval = setInterval(() => {
      const elapsed = (Date.now() - startedAt) / 1000;
      setElapsedSec(elapsed);
      // Płynny log-like wzrost: dochodzimy do 90% w czasie `estimate.seconds`,
      // ostatnie 10% czeka na zakończenie (NSGA-II post-processing).
      const ratio = Math.min(0.9, elapsed / Math.max(1, estimate.seconds) * 0.9);
      setInterpolatedPercent(Math.round(ratio * 100));
    }, 200);
    return () => clearInterval(interval);
  }, [loading, estimate.seconds]);

  // Właściwy procent: max(backend, interpolowany) — bierzemy większy
  // żeby nie cofać animacji gdy serwer raportuje 5% a interpolacja już 15%.
  const serverPercent = progress?.percent ?? 0;
  const displayPercent = Math.max(serverPercent, interpolatedPercent);

  // Dynamiczny ETA: preferujemy serwerowy (gdy >0), inaczej liczymy
  // z estymaty: pozostały_czas = estimate.seconds - elapsed.
  const serverEta = progress?.eta_seconds;
  const remainingFromEstimate = Math.max(0, Math.round(estimate.seconds - elapsedSec));
  const displayEta = (serverEta != null && serverEta > 0) ? serverEta : remainingFromEstimate;

  return (
    <aside className="w-[300px] bg-evse-elevated border-r border-evse-border flex flex-col overflow-hidden shrink-0">
      <div className="flex-1 overflow-y-auto p-4 space-y-4">
        {/* H3 Section */}
        <SectionTitle>Siatka H3</SectionTitle>
        <ParamRow label="Rozdzielczość H3" value={resLabels[params.h3Resolution] || `${params.h3Resolution}`}>
          <input
            type="range" min={7} max={10} step={1} value={params.h3Resolution}
            className="param-slider"
            onChange={e => onChange('h3Resolution', parseInt(e.target.value))}
          />
          <div className="text-[0.65rem] text-evse-text-muted mt-1 font-mono">
            7 ≈ 4.8 km · 8 ≈ 0.7 km · 9 ≈ 0.2 km · 10 ≈ 0.07 km
          </div>
        </ParamRow>

        <Divider />

        {/* Simulation Params */}
        <SectionTitle>Parametry Symulacji</SectionTitle>
        <ParamRow label="Traffic Factor" value={`${params.trafficFactor}×`}>
          <input type="range" min={1.0} max={3.0} step={0.1} value={params.trafficFactor}
            className="param-slider" onChange={e => onChange('trafficFactor', parseFloat(e.target.value))} />
        </ParamRow>
        <ParamRow label="Pojemność baterii" value={`${params.batteryCapacity} kWh`}>
          <input type="range" min={30} max={100} step={1} value={params.batteryCapacity}
            className="param-slider" onChange={e => onChange('batteryCapacity', parseInt(e.target.value))} />
        </ParamRow>
        <ParamRow label="Value of Time" value={`${params.vot.toFixed(2)} PLN/min`}>
          <input type="range" min={0.2} max={1.5} step={0.01} value={params.vot}
            className="param-slider" onChange={e => onChange('vot', parseFloat(e.target.value))} />
        </ParamRow>
        <ParamRow label="Próg SoC" value={`${params.socThreshold}%`}>
          <input type="range" min={10} max={40} step={1} value={params.socThreshold}
            className="param-slider" onChange={e => onChange('socThreshold', parseInt(e.target.value))} />
        </ParamRow>

        <Divider />

        {/* NSGA-II */}
        <SectionTitle>Parametry NSGA-II</SectionTitle>
        <ParamRow label="Populacja" value={`${params.popSize}`}>
          <input type="range" min={10} max={400} step={10} value={params.popSize}
            className="param-slider" onChange={e => onChange('popSize', parseInt(e.target.value))} />
        </ParamRow>
        <ParamRow label="Generacje" value={`${params.nGen}`}>
          <input type="range" min={3} max={400} step={5} value={params.nGen}
            className="param-slider" onChange={e => onChange('nGen', parseInt(e.target.value))} />
        </ParamRow>
        <ParamRow label="Maks. stacji" value={`${params.maxStations}`}>
          <input type="range" min={5} max={400} step={5} value={params.maxStations}
            className="param-slider" onChange={e => onChange('maxStations', parseInt(e.target.value))} />
        </ParamRow>
        <ParamRow label="Popyt dzienny" value={`${params.dailyDemand.toLocaleString()}`}>
          <input type="range" min={1000} max={25000} step={500} value={params.dailyDemand}
            className="param-slider" onChange={e => onChange('dailyDemand', parseInt(e.target.value))} />
        </ParamRow>

        <Divider />

        {/* Buttons */}
        <div className="flex flex-col gap-2">
          <button onClick={onGenerateH3} disabled={loading} className="evse-btn-primary disabled:opacity-50">
            <svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2"><polygon points="12 2 22 8.5 22 15.5 12 22 2 15.5 2 8.5"/></svg>
            Generuj Siatkę H3
          </button>

          {!loading ? (
            <>
              {/* ETA preview — pokazuje user'owi przewidywany czas PRZED kliknięciem.
                  Aktualizuje się na bieżąco gdy przesuwa suwaki. */}
              <div className="flex items-center justify-between px-2.5 py-1.5 rounded-md border border-evse-border bg-evse-bg/60 text-[0.68rem]">
                <span className="flex items-center gap-1.5 text-evse-text-muted">
                  <svg width="12" height="12" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2">
                    <circle cx="12" cy="12" r="10"/>
                    <polyline points="12 6 12 12 16 14"/>
                  </svg>
                  Szac. czas
                </span>
                <span className={`font-mono font-semibold ${estimate.uncertain ? 'text-evse-evse' : 'text-evse-primary'}`}>
                  {estimate.formatted}
                  {estimate.uncertain && <span className="ml-1 text-[0.6rem] text-evse-text-muted">(niepewne)</span>}
                </span>
              </div>
              <button onClick={onRunSim} className="evse-btn-secondary">
                <svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2"><polygon points="5 3 19 12 5 21 5 3"/></svg>
                Uruchom Symulację
              </button>
            </>
          ) : (
            <button onClick={onStopSim} className="evse-btn-secondary border-evse-danger/50 text-evse-danger hover:bg-evse-danger/10">
              <svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2"><rect x="6" y="6" width="12" height="12" rx="1"/></svg>
              Zatrzymaj
            </button>
          )}

          {/* Second button: evaluate existing OSM stations */}
          {onSimulateExisting && (
            <button
              onClick={onSimulateExisting}
              disabled={loading || loadingExisting}
              className="evse-btn-secondary disabled:opacity-50 border-evse-accent/40 text-evse-accent hover:bg-evse-accent/10"
            >
              {loadingExisting ? (
                <>
                  <svg className="animate-spin h-3.5 w-3.5" viewBox="0 0 24 24" fill="none">
                    <circle className="opacity-25" cx="12" cy="12" r="10" stroke="currentColor" strokeWidth="4"/>
                    <path className="opacity-75" fill="currentColor" d="M4 12a8 8 0 018-8V0C5.373 0 0 5.373 0 12h4z"/>
                  </svg>
                  Ładowanie OSM...
                </>
              ) : (
                <>
                  <svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2"><circle cx="12" cy="10" r="3"/><path d="M12 2a8 8 0 00-8 8c0 5.4 8 12 8 12s8-6.6 8-12a8 8 0 00-8-8z"/></svg>
                  Symuluj istniejące (OSM)
                </>
              )}
            </button>
          )}

          {/* Progress indicator */}
          {loading && (
            <div className="space-y-1.5">
              <div className="flex items-center gap-2 text-[0.7rem] text-evse-text-muted">
                <svg className="animate-spin h-3.5 w-3.5 text-evse-primary" viewBox="0 0 24 24" fill="none">
                  <circle className="opacity-25" cx="12" cy="12" r="10" stroke="currentColor" strokeWidth="4"/>
                  <path className="opacity-75" fill="currentColor" d="M4 12a8 8 0 018-8V0C5.373 0 0 5.373 0 12h4z"/>
                </svg>
                <span className="flex-1">{progress?.stage_label || 'Inicjalizacja...'}</span>
                {displayPercent > 0 && (
                  <span className="font-mono text-evse-primary font-semibold">{displayPercent}%</span>
                )}
              </div>
              <div className="h-1.5 w-full bg-evse-hover rounded-full overflow-hidden">
                <div
                  className="h-full bg-gradient-to-r from-evse-primary to-evse-accent rounded-full transition-all duration-700 ease-out"
                  style={{ width: `${Math.max(5, displayPercent)}%` }}
                />
              </div>
              <div className="flex items-center justify-between text-[0.65rem] text-evse-text-muted font-mono">
                <span>
                  {elapsedSec > 0 && (
                    <>Upłynęło: {elapsedSec < 60
                      ? `${Math.round(elapsedSec)}s`
                      : `${Math.floor(elapsedSec / 60)}m ${Math.round(elapsedSec % 60)}s`}
                    </>
                  )}
                </span>
                {displayEta > 0 && (
                  <span>
                    ETA: ~{displayEta < 60
                      ? `${displayEta}s`
                      : `${Math.ceil(displayEta / 60)} min`
                    }
                  </span>
                )}
              </div>
            </div>
          )}
        </div>
      </div>

      {/* Console at bottom of sidebar */}
      {children}
    </aside>
  );
};

const SectionTitle: React.FC<{ children: React.ReactNode }> = ({ children }) => (
  <div className="text-[0.65rem] font-semibold text-evse-text-muted uppercase tracking-wider pt-2">{children}</div>
);

const Divider = () => <div className="h-px bg-evse-border my-2" />;

const ParamRow: React.FC<{ label: string; value: string; children: React.ReactNode }> = ({ label, value, children }) => (
  <div>
    <label className="flex justify-between items-center text-[0.78rem] font-medium text-evse-text-secondary mb-1">
      {label}
      <span className="font-mono text-[0.75rem] text-evse-primary font-semibold">{value}</span>
    </label>
    {children}
  </div>
);

export default Sidebar;
