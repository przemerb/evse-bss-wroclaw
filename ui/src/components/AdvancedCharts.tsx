import React, { useEffect, useMemo, useState } from 'react';
import { Line, Bar } from 'react-chartjs-2';
import {
  Chart as ChartJS,
  LineElement,
  PointElement,
  LineController,
  LinearScale,
  CategoryScale,
  Title,
  Tooltip,
  Legend,
  Filler,
} from 'chart.js';
import { API_BASE } from '../lib/api';

ChartJS.register(
  LineElement, PointElement, LineController,
  LinearScale, CategoryScale,
  Title, Tooltip, Legend, Filler,
);

const C = {
  primary: '#00E5A0',
  accent: '#00B4D8',
  evse: '#FFB627',
  bss: '#7B61FF',
  danger: '#FF4D6D',
  text: '#94A3B8',
  muted: '#64748B',
  grid: 'rgba(148, 163, 184, 0.1)',
  bg: '#161E2E',
};

const font = { family: "'Space Grotesk', sans-serif", size: 11 };
const baseScaleOpts = {
  grid: { color: C.grid },
  ticks: { color: C.muted, font },
  border: { display: false },
};

interface Props {
  /** Metryki z ABM (jeśli dostępne) — zawierają all_wait_times_min itp. */
  abmMetrics?: any;
  /** Historia hypervolume z NSGA-II */
  convergence?: { hv_history: number[]; n_generations: number };
}

// ═════════════════════════════════════════════════════════════
// 1. HISTOGRAM CZASÓW OCZEKIWANIA i DOJAZDU (z ABM)
// ═════════════════════════════════════════════════════════════

const WaitTimeHistogram: React.FC<{ metrics: any }> = ({ metrics }) => {
  const waitTimes = (metrics?.all_wait_times_min as number[]) || [];
  const driveTimes = (metrics?.all_drive_times_min as number[]) || [];

  const waitData = useMemo(() => buildHistogram(waitTimes, 8, 'Wait time'), [waitTimes]);
  const driveData = useMemo(() => buildHistogram(driveTimes, 8, 'Drive time'), [driveTimes]);

  if (!waitTimes.length && !driveTimes.length) {
    return (
      <ChartCard title="Rozkład czasów dla kierowców (ABM)" badge="User Experience">
        <Empty text="Brak danych ABM — uruchom symulację z ABM refinement" />
      </ChartCard>
    );
  }

  const chartData = {
    labels: waitData.labels,
    datasets: [
      {
        label: 'Czas oczekiwania [min]',
        data: waitData.counts,
        backgroundColor: C.danger + 'AA',
        borderRadius: 3,
      },
      {
        label: 'Czas dojazdu [min]',
        data: driveData.counts,
        backgroundColor: C.accent + 'AA',
        borderRadius: 3,
      },
    ],
  };

  const opts: any = {
    responsive: true,
    maintainAspectRatio: false,
    plugins: {
      legend: { labels: { color: C.text, font } },
      tooltip: {
        callbacks: {
          label: (ctx: any) => `${ctx.dataset.label}: ${ctx.raw} kierowców`,
        },
      },
    },
    scales: {
      x: { ...baseScaleOpts, title: { display: true, text: 'Minuty', color: C.muted, font } },
      y: { ...baseScaleOpts, title: { display: true, text: 'Liczba kierowców', color: C.muted, font } },
    },
  };

  // Statystyki pod wykresem
  const waitMean = mean(waitTimes);
  const waitP95 = percentile(waitTimes, 95);
  const driveMean = mean(driveTimes);

  return (
    <ChartCard title="Rozkład czasów dla kierowców (ABM)" badge="User Experience" large>
      <div className="h-[240px]">
        <Bar data={chartData} options={opts} />
      </div>
      <div className="grid grid-cols-3 gap-2 mt-3 px-2 text-[0.7rem]">
        <Stat label="Śr. oczekiwanie" value={`${waitMean.toFixed(1)} min`} color="danger" />
        <Stat label="95 percentyl (worst)" value={`${waitP95.toFixed(1)} min`} color="danger" />
        <Stat label="Śr. dojazd" value={`${driveMean.toFixed(1)} min`} color="accent" />
      </div>
    </ChartCard>
  );
};

// ═════════════════════════════════════════════════════════════
// 2. NSGA-II CONVERGENCE (hypervolume per generation)
// ═════════════════════════════════════════════════════════════

const ConvergenceChart: React.FC<{ convergence?: { hv_history: number[]; n_generations: number } }> = ({ convergence }) => {
  const hv = convergence?.hv_history || [];

  if (hv.length < 2) {
    return (
      <ChartCard title="NSGA-II Convergence" badge="Hypervolume">
        <Empty text="Brak historii NSGA-II — uruchom symulację" />
      </ChartCard>
    );
  }

  // Normalizujemy żeby łatwo widzieć % postępu
  const hvMin = Math.min(...hv);
  const hvMax = Math.max(...hv);
  const hvRange = hvMax - hvMin || 1;
  const hvNormalized = hv.map(v => ((v - hvMin) / hvRange) * 100);

  const chartData = {
    labels: hv.map((_, i) => `${i + 1}`),
    datasets: [
      {
        label: 'Hypervolume (norm. %)',
        data: hvNormalized,
        borderColor: C.primary,
        backgroundColor: C.primary + '33',
        fill: true,
        tension: 0.3,
        pointRadius: 2,
        pointHoverRadius: 5,
      },
    ],
  };

  const opts: any = {
    responsive: true,
    maintainAspectRatio: false,
    plugins: {
      legend: { display: false },
      tooltip: {
        callbacks: {
          title: (ctx: any) => `Generacja ${ctx[0].label}`,
          label: (ctx: any) => {
            const gen = ctx.dataIndex;
            const rawHv = hv[gen];
            return [
              `HV (raw): ${rawHv.toExponential(2)}`,
              `Norm: ${ctx.raw.toFixed(1)}%`,
            ];
          },
        },
      },
    },
    scales: {
      x: { ...baseScaleOpts, title: { display: true, text: 'Generacja', color: C.muted, font } },
      y: { ...baseScaleOpts, title: { display: true, text: 'Hypervolume [%]', color: C.muted, font } },
    },
  };

  // Statystyki: która generacja osiągnęła 90%/99% max HV
  const threshold90 = hvMin + hvRange * 0.9;
  const threshold99 = hvMin + hvRange * 0.99;
  const gen90 = hv.findIndex(v => v >= threshold90);
  const gen99 = hv.findIndex(v => v >= threshold99);

  return (
    <ChartCard title="NSGA-II Convergence" badge="Hypervolume">
      <div className="h-[240px]">
        <Line data={chartData} options={opts} />
      </div>
      <div className="grid grid-cols-3 gap-2 mt-3 px-2 text-[0.7rem]">
        <Stat label="Generacji" value={`${hv.length}`} color="text" />
        <Stat label="→ 90% HV" value={gen90 >= 0 ? `gen ${gen90 + 1}` : '—'} color="primary" />
        <Stat label="→ 99% HV" value={gen99 >= 0 ? `gen ${gen99 + 1}` : '—'} color="accent" />
      </div>
    </ChartCard>
  );
};

// ═════════════════════════════════════════════════════════════
// 3. TORNADO CHART — ANALIZA WRAŻLIWOŚCI
// ═════════════════════════════════════════════════════════════

interface SensitivityData {
  baseline: { f1_mln_pln: number; f2_pln: number };
  perturbations: Array<{
    parameter: string;
    description: string;
    range: string;
    f1_low_delta: number;
    f1_high_delta: number;
    f1_range: number;
    f2_low_delta: number;
    f2_high_delta: number;
    f2_range: number;
  }>;
}

const SensitivityTornado: React.FC = () => {
  const [data, setData] = useState<SensitivityData | null>(null);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const runAnalysis = async () => {
    setLoading(true);
    setError(null);
    try {
      const res = await fetch(`${API_BASE}/api/sensitivity`, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({}),
      });
      const body = await res.json();
      if (body.error) {
        setError(body.error);
      } else {
        setData(body);
      }
    } catch (e: any) {
      setError(e.message || 'Błąd połączenia');
    } finally {
      setLoading(false);
    }
  };

  const tornadoData = useMemo(() => {
    if (!data) return null;
    const labels = data.perturbations.map(p => p.parameter);
    return {
      labels,
      datasets: [
        {
          label: 'Δ f2 przy -20%',
          data: data.perturbations.map(p => p.f2_low_delta),
          backgroundColor: C.accent + 'CC',
          borderRadius: 3,
        },
        {
          label: 'Δ f2 przy +20%',
          data: data.perturbations.map(p => p.f2_high_delta),
          backgroundColor: C.danger + 'CC',
          borderRadius: 3,
        },
      ],
    };
  }, [data]);

  const tornadoOpts: any = useMemo(() => ({
    responsive: true,
    maintainAspectRatio: false,
    indexAxis: 'y' as const,
    plugins: {
      legend: { labels: { color: C.text, font } },
      tooltip: {
        callbacks: {
          label: (ctx: any) => {
            const p = data?.perturbations[ctx.dataIndex];
            return [
              `${ctx.dataset.label}: ${ctx.raw > 0 ? '+' : ''}${ctx.raw.toFixed(1)}%`,
              p ? `Zakres: ${p.range}` : '',
            ].filter(Boolean);
          },
        },
      },
    },
    scales: {
      x: { ...baseScaleOpts, title: { display: true, text: 'Δ f2 [%] vs baseline', color: C.muted, font } },
      y: baseScaleOpts,
    },
  }), [data]);

  return (
    <ChartCard title="Analiza Wrażliwości (Tornado)" badge="Sensitivity" large>
      {!data && !loading && !error && (
        <div className="flex flex-col items-center justify-center h-full gap-3 py-8">
          <p className="text-[0.75rem] text-evse-text-muted text-center max-w-md">
            Uruchom szybką analizę wrażliwości: dla każdego parametru (VoT, traffic, popyt, BSS fee)
            mierzymy wpływ ±20% na f1 i f2.
          </p>
          <button
            onClick={runAnalysis}
            className="evse-btn-primary text-xs py-2 px-5"
          >
            <svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2">
              <circle cx="12" cy="12" r="10"/>
              <line x1="12" y1="8" x2="12" y2="12"/>
              <line x1="12" y1="16" x2="12.01" y2="16"/>
            </svg>
            Uruchom analizę (~1 min)
          </button>
        </div>
      )}
      {loading && (
        <div className="flex items-center justify-center h-full gap-3">
          <svg className="animate-spin h-4 w-4 text-evse-primary" viewBox="0 0 24 24" fill="none">
            <circle className="opacity-25" cx="12" cy="12" r="10" stroke="currentColor" strokeWidth="4"/>
            <path className="opacity-75" fill="currentColor" d="M4 12a8 8 0 018-8V0C5.373 0 0 5.373 0 12h4z"/>
          </svg>
          <span className="text-[0.75rem] text-evse-text-muted">Analiza w toku (8 pass'ów)...</span>
        </div>
      )}
      {error && (
        <div className="flex flex-col items-center justify-center h-full gap-3 py-8">
          <p className="text-[0.75rem] text-evse-danger">⚠ {error}</p>
          <button onClick={runAnalysis} className="evse-btn-secondary text-xs py-1.5 px-3">
            Spróbuj ponownie
          </button>
        </div>
      )}
      {data && tornadoData && (
        <>
          <div className="h-[240px]">
            <Bar data={tornadoData} options={tornadoOpts} />
          </div>
          <div className="mt-2 px-2 text-[0.65rem] text-evse-text-muted">
            Baseline: f1 = {data.baseline.f1_mln_pln.toFixed(2)} mln PLN ·
            {' '}f2 = {data.baseline.f2_pln.toLocaleString()} PLN.
            Parametry posortowane wg wrażliwości f2 (najbardziej wpływowy u góry).
          </div>
        </>
      )}
    </ChartCard>
  );
};

// ═════════════════════════════════════════════════════════════
// Main export
// ═════════════════════════════════════════════════════════════

const AdvancedCharts: React.FC<Props> = ({ abmMetrics, convergence }) => {
  return (
    <div className="space-y-4">
      <div className="flex items-center gap-3 px-2">
        <span className="text-2xl">📈</span>
        <h2 className="text-lg font-bold text-evse-text">Zaawansowana Analiza</h2>
      </div>
      <div className="grid grid-cols-3 gap-4 max-xl:grid-cols-2 max-md:grid-cols-1">
        <WaitTimeHistogram metrics={abmMetrics} />
        <ConvergenceChart convergence={convergence} />
        <SensitivityTornado />
      </div>
    </div>
  );
};

// ═════════════════════════════════════════════════════════════
// Helpers
// ═════════════════════════════════════════════════════════════

function buildHistogram(values: number[], n_bins: number = 8, _label: string = '') {
  if (!values.length) return { labels: [], counts: [] };
  const min = 0; // czas zawsze ≥ 0
  const max = Math.ceil(Math.max(...values));
  const binSize = Math.max(1, Math.ceil(max / n_bins));
  const labels: string[] = [];
  const counts: number[] = Array(n_bins).fill(0);
  for (let i = 0; i < n_bins; i++) {
    const lo = i * binSize;
    const hi = (i + 1) * binSize;
    labels.push(`${lo}-${hi}`);
  }
  for (const v of values) {
    const binIdx = Math.min(n_bins - 1, Math.floor(v / binSize));
    counts[binIdx]++;
  }
  return { labels, counts };
}

function mean(arr: number[]): number {
  if (!arr.length) return 0;
  return arr.reduce((a, b) => a + b, 0) / arr.length;
}

function percentile(arr: number[], p: number): number {
  if (!arr.length) return 0;
  const sorted = [...arr].sort((a, b) => a - b);
  const idx = Math.floor((p / 100) * sorted.length);
  return sorted[Math.min(idx, sorted.length - 1)];
}

const ChartCard: React.FC<{ title: string; badge: string; large?: boolean; children: React.ReactNode }> = ({ title, badge, large, children }) => (
  <div className={`evse-card flex flex-col overflow-hidden ${large ? 'col-span-2 max-md:col-span-1' : ''}`}>
    <div className="flex items-center justify-between px-4 py-3 border-b border-evse-border">
      <h3 className="text-[0.8rem] font-semibold text-evse-text">{title}</h3>
      <span className="text-[0.6rem] font-semibold text-evse-primary bg-evse-primary/10 px-2 py-0.5 rounded uppercase tracking-wider">{badge}</span>
    </div>
    <div className="flex-1 p-3 relative">{children}</div>
  </div>
);

const Empty: React.FC<{ text?: string }> = ({ text = 'Brak danych' }) => (
  <div className="absolute inset-0 flex items-center justify-center text-evse-text-muted text-sm text-center px-4">{text}</div>
);

const Stat: React.FC<{ label: string; value: string; color: 'primary' | 'accent' | 'danger' | 'text' }> = ({ label, value, color }) => {
  const colorClass = {
    primary: 'text-evse-primary',
    accent: 'text-evse-accent',
    danger: 'text-evse-danger',
    text: 'text-evse-text',
  }[color];
  return (
    <div className="flex flex-col items-center">
      <span className="text-evse-text-muted uppercase tracking-wider text-[0.6rem]">{label}</span>
      <span className={`font-mono font-bold ${colorClass}`}>{value}</span>
    </div>
  );
};

export default AdvancedCharts;
