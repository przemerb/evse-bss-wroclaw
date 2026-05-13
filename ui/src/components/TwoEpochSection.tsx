import React, { useEffect, useMemo, useState } from 'react';
import { Scatter, Bar } from 'react-chartjs-2';
import { API_BASE } from '../lib/api';

const C = {
  primary: '#00E5A0',
  accent: '#00B4D8',
  evse: '#FFB627',
  bss: '#7B61FF',
  danger: '#FF4D6D',
  epoch1: '#FF4D6D',  // czerwony dla Epoch 1 (bez kalibracji)
  epoch2: '#00E5A0',  // zielony dla Epoch 2 (ze kalibracją)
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

interface TwoEpochData {
  epoch1: {
    label: string;
    pareto: Array<{ id: number; capex_mln: number; social_cost: number }>;
    refined: Array<any>;
  };
  epoch2: {
    label: string;
    pareto: Array<{ id: number; capex_mln: number; social_cost: number }>;
    refined: Array<any>;
    calibration?: {
      epoch: number;
      n_samples: number;
      n_hexes: number;
      hot_hexes: Array<{ h3_index: string; factor: number }>;
    };
  };
  comparison: {
    avg_abm_f1_mln_epoch1: number;
    avg_abm_f1_mln_epoch2: number;
    avg_abm_f2_epoch1: number;
    avg_abm_f2_epoch2: number;
    delta_f1_pct: number;
    delta_f2_pct: number;
    correlation_epoch1: number;
    correlation_epoch2: number;
  };
}

const TwoEpochSection: React.FC = () => {
  const [data, setData] = useState<TwoEpochData | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    const load = async () => {
      try {
        const res = await fetch(`${API_BASE}/api/two-epoch`);
        const body = await res.json();
        if (body.status === 'ok') {
          setData(body);
        } else {
          setError(body.message || 'Brak danych two-epoch');
        }
      } catch {
        setError('Nie można pobrać danych two-epoch');
      } finally {
        setLoading(false);
      }
    };
    load();
  }, []);

  const combinedParetoData = useMemo(() => {
    if (!data) return null;
    return {
      datasets: [
        {
          label: 'Epoch 1 (bez kalibracji)',
          data: data.epoch1.pareto.map(p => ({ x: p.capex_mln, y: p.social_cost, ...p })),
          backgroundColor: C.epoch1,
          pointRadius: 6,
          pointHoverRadius: 9,
        },
        {
          label: 'Epoch 2 (ze kalibracją)',
          data: data.epoch2.pareto.map(p => ({ x: p.capex_mln, y: p.social_cost, ...p })),
          backgroundColor: C.epoch2,
          pointRadius: 6,
          pointHoverRadius: 9,
        },
      ],
    };
  }, [data]);

  const paretoOpts: any = useMemo(() => ({
    responsive: true,
    maintainAspectRatio: false,
    plugins: {
      legend: { labels: { color: C.text, font } },
      tooltip: {
        backgroundColor: '#1E293B',
        titleColor: C.primary,
        bodyColor: C.text,
        bodyFont: { family: "'JetBrains Mono', monospace", size: 11 },
        callbacks: {
          label: (ctx: any) => [
            `CAPEX: ${ctx.raw.capex_mln?.toFixed(2)} mln PLN`,
            `Koszt społ.: ${ctx.raw.social_cost?.toLocaleString()} PLN`,
          ],
        },
      },
    },
    scales: {
      x: { ...baseScaleOpts, title: { display: true, text: 'CAPEX [mln PLN]', color: C.muted, font } },
      y: { ...baseScaleOpts, title: { display: true, text: 'Koszt Społeczny [PLN]', color: C.muted, font } },
    },
  }), []);

  // Fast vs ABM divergence — bar chart dla każdej epoki
  const divergenceData = useMemo(() => {
    if (!data) return null;
    const labels = ['f1 (CAPEX+OPEX)', 'f2 (koszt społeczny)'];
    return {
      labels,
      datasets: [
        {
          label: 'Epoch 1',
          data: [
            avgDivergence(data.epoch1.refined, 'delta_f1_pct'),
            avgDivergence(data.epoch1.refined, 'delta_f2_pct'),
          ],
          backgroundColor: C.epoch1,
          borderRadius: 4,
        },
        {
          label: 'Epoch 2',
          data: [
            avgDivergence(data.epoch2.refined, 'delta_f1_pct'),
            avgDivergence(data.epoch2.refined, 'delta_f2_pct'),
          ],
          backgroundColor: C.epoch2,
          borderRadius: 4,
        },
      ],
    };
  }, [data]);

  const divergenceOpts: any = useMemo(() => ({
    responsive: true,
    maintainAspectRatio: false,
    plugins: {
      legend: { labels: { color: C.text, font } },
      tooltip: {
        callbacks: {
          label: (ctx: any) => `${ctx.dataset.label}: ${ctx.raw.toFixed(1)}% rozbieżności`,
        },
      },
    },
    scales: {
      x: baseScaleOpts,
      y: { ...baseScaleOpts, title: { display: true, text: 'Δ Fast→ABM [%]', color: C.muted, font } },
    },
  }), []);

  // Correlation improvement
  const correlationData = useMemo(() => {
    if (!data) return null;
    return {
      labels: ['Korelacja Fast↔ABM (f2)'],
      datasets: [
        { label: 'Epoch 1', data: [data.comparison.correlation_epoch1], backgroundColor: C.epoch1, borderRadius: 4 },
        { label: 'Epoch 2', data: [data.comparison.correlation_epoch2], backgroundColor: C.epoch2, borderRadius: 4 },
      ],
    };
  }, [data]);

  const correlationOpts: any = useMemo(() => ({
    responsive: true,
    maintainAspectRatio: false,
    plugins: {
      legend: { labels: { color: C.text, font } },
      tooltip: {
        callbacks: {
          label: (ctx: any) => `${ctx.dataset.label}: ρ = ${ctx.raw.toFixed(3)}`,
        },
      },
    },
    scales: {
      x: baseScaleOpts,
      y: { ...baseScaleOpts, min: 0, max: 1, title: { display: true, text: 'Współczynnik korelacji', color: C.muted, font } },
    },
  }), []);

  // Hot hexagons — which hexes needed calibration most
  const hotHexData = useMemo(() => {
    if (!data?.epoch2.calibration?.hot_hexes) return null;
    const hot = data.epoch2.calibration.hot_hexes.slice(0, 10);
    return {
      labels: hot.map(h => h.h3_index.slice(-6)), // ostatnie 6 znaków dla czytelności
      datasets: [{
        label: 'Congestion factor',
        data: hot.map(h => h.factor),
        backgroundColor: hot.map(h => h.factor > 2 ? C.danger : h.factor > 1.5 ? C.evse : C.primary),
        borderRadius: 4,
      }],
    };
  }, [data]);

  const hotHexOpts: any = useMemo(() => ({
    responsive: true,
    maintainAspectRatio: false,
    indexAxis: 'y' as const,
    plugins: { legend: { display: false } },
    scales: {
      x: { ...baseScaleOpts, title: { display: true, text: 'Factor (>1 = niedoszacowane)', color: C.muted, font } },
      y: baseScaleOpts,
    },
  }), []);

  if (loading) {
    return (
      <div className="evse-card p-8 flex items-center justify-center">
        <span className="text-evse-text-muted text-sm">Ładowanie wyników two-epoch...</span>
      </div>
    );
  }

  if (error || !data) {
    return (
      <div className="evse-card p-6">
        <div className="flex items-start gap-3">
          <span className="text-2xl">🔬</span>
          <div>
            <h3 className="text-[0.9rem] font-semibold text-evse-text">Two-Epoch Optimization</h3>
            <p className="text-[0.75rem] text-evse-text-muted mt-1">
              {error || 'Brak danych'}. Uruchom w terminalu:
            </p>
            <code className="block mt-2 text-[0.7rem] font-mono bg-evse-bg px-3 py-2 rounded border border-evse-border">
              python -m backend.run_phase5
            </code>
          </div>
        </div>
      </div>
    );
  }

  const comp = data.comparison;
  const f1Improvement = comp.delta_f1_pct;
  const f2Improvement = comp.delta_f2_pct;
  const corrImprovement = ((comp.correlation_epoch2 - comp.correlation_epoch1) / Math.max(comp.correlation_epoch1, 0.01)) * 100;

  return (
    <div className="space-y-5">
      {/* Header */}
      <div className="evse-card p-5">
        <div className="flex items-center gap-3 mb-3">
          <span className="text-2xl">🔬</span>
          <div>
            <h2 className="text-lg font-bold text-evse-text">Two-Epoch Optimization</h2>
            <p className="text-[0.75rem] text-evse-text-muted">
              Closed-loop kalibracja Warstwy 1 (NSGA-II) na podstawie ABM
            </p>
          </div>
        </div>
      </div>

      {/* KPI comparison */}
      <div className="grid grid-cols-4 gap-3 max-md:grid-cols-2 max-sm:grid-cols-1">
        <EpochKpi
          title="f1 (CAPEX+OPEX)"
          e1={comp.avg_abm_f1_mln_epoch1}
          e2={comp.avg_abm_f1_mln_epoch2}
          delta={f1Improvement}
          unit="mln PLN"
        />
        <EpochKpi
          title="f2 (koszt społ.)"
          e1={comp.avg_abm_f2_epoch1 / 1000}
          e2={comp.avg_abm_f2_epoch2 / 1000}
          delta={f2Improvement}
          unit="tys PLN"
        />
        <EpochKpi
          title="Korelacja Fast↔ABM"
          e1={comp.correlation_epoch1}
          e2={comp.correlation_epoch2}
          delta={corrImprovement}
          unit=""
          higherIsBetter
        />
        <div className="evse-card p-4">
          <div className="text-[0.65rem] font-semibold text-evse-text-muted uppercase tracking-wider mb-2">
            🎯 Skalibrowane heksagony
          </div>
          <div className="font-mono text-2xl font-bold text-evse-text mb-1">
            {data.epoch2.calibration?.n_hexes ?? '—'}
          </div>
          <div className="text-[0.7rem] text-evse-text-muted">
            z próbki {data.epoch2.calibration?.n_samples ?? '—'} rozwiązań ABM
          </div>
        </div>
      </div>

      {/* Charts */}
      <div className="grid grid-cols-2 gap-4 max-md:grid-cols-1">
        <ChartCard title="Front Pareto: Epoch 1 vs Epoch 2" badge="Porównanie">
          <div className="h-[280px]">
            {combinedParetoData && <Scatter data={combinedParetoData} options={paretoOpts} />}
          </div>
        </ChartCard>

        <ChartCard title="Rozbieżność Fast → ABM" badge="Kalibracja">
          <div className="h-[280px]">
            {divergenceData && <Bar data={divergenceData} options={divergenceOpts} />}
          </div>
        </ChartCard>

        <ChartCard title="Korelacja Fast↔ABM" badge="Jakość modelu">
          <div className="h-[240px]">
            {correlationData && <Bar data={correlationData} options={correlationOpts} />}
          </div>
        </ChartCard>

        <ChartCard title="Top-10 'gorących' heksagonów" badge="Congestion factor">
          <div className="h-[240px]">
            {hotHexData ? <Bar data={hotHexData} options={hotHexOpts} /> :
              <div className="absolute inset-0 flex items-center justify-center text-evse-text-muted text-sm">
                Brak danych kalibracji
              </div>
            }
          </div>
        </ChartCard>
      </div>

      {/* Refined comparison table */}
      <div className="evse-card overflow-hidden">
        <div className="px-4 py-3 border-b border-evse-border">
          <h3 className="text-[0.85rem] font-semibold">
            Porównanie top-{data.epoch1.refined.length} rozwiązań w obu epokach
          </h3>
        </div>
        <div className="overflow-x-auto max-h-96 overflow-y-auto">
          <table className="w-full text-[0.72rem]">
            <thead className="sticky top-0 z-10">
              <tr className="bg-evse-hover">
                {['#', 'Epoch', 'Stacje', 'EVSE', 'BSS',
                  'Fast f1', 'ABM f1', 'Δ f1', 'Fast f2', 'ABM f2', 'Δ f2'].map(h => (
                  <th key={h} className="px-2 py-2 text-left text-[0.6rem] font-semibold text-evse-text-muted uppercase whitespace-nowrap">{h}</th>
                ))}
              </tr>
            </thead>
            <tbody>
              {[
                ...data.epoch1.refined.map((r, i) => ({ ...r, epoch: 1, rank: i + 1 })),
                ...data.epoch2.refined.map((r, i) => ({ ...r, epoch: 2, rank: i + 1 })),
              ].map((r: any, i: number) => (
                <tr key={i} className="border-b border-evse-border hover:bg-evse-hover">
                  <td className="px-2 py-1.5 text-evse-text-muted font-mono">{r.rank}</td>
                  <td className="px-2 py-1.5 font-mono">
                    <span className={r.epoch === 1 ? 'text-evse-danger' : 'text-evse-primary'}>
                      E{r.epoch}
                    </span>
                  </td>
                  <td className="px-2 py-1.5 font-mono">{r.n_stations}</td>
                  <td className="px-2 py-1.5 font-mono text-evse-evse">{r.n_evse}</td>
                  <td className="px-2 py-1.5 font-mono text-evse-bss">{r.n_bss}</td>
                  <td className="px-2 py-1.5 font-mono">{r.fast_f1_mln?.toFixed(2)}M</td>
                  <td className="px-2 py-1.5 font-mono">{r.abm_f1_mln?.toFixed(2)}M</td>
                  <td className={`px-2 py-1.5 font-mono ${Math.abs(r.delta_f1_pct) > 10 ? 'text-evse-danger' : 'text-evse-text-muted'}`}>
                    {r.delta_f1_pct > 0 ? '+' : ''}{r.delta_f1_pct?.toFixed(1)}%
                  </td>
                  <td className="px-2 py-1.5 font-mono">{r.fast_f2?.toLocaleString()}</td>
                  <td className="px-2 py-1.5 font-mono">{r.abm_f2?.toLocaleString()}</td>
                  <td className={`px-2 py-1.5 font-mono ${Math.abs(r.delta_f2_pct) > 20 ? 'text-evse-danger' : 'text-evse-text-muted'}`}>
                    {r.delta_f2_pct > 0 ? '+' : ''}{r.delta_f2_pct?.toFixed(1)}%
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </div>
    </div>
  );
};

// Helper components

function avgDivergence(refined: any[], key: string): number {
  if (!refined.length) return 0;
  const sum = refined.reduce((acc: number, r: any) => acc + Math.abs(r[key] || 0), 0);
  return sum / refined.length;
}

const EpochKpi: React.FC<{
  title: string;
  e1: number;
  e2: number;
  delta: number;
  unit: string;
  higherIsBetter?: boolean;
}> = ({ title, e1, e2, delta, unit, higherIsBetter }) => {
  const isImprovement = higherIsBetter ? delta > 0 : delta < 0;
  return (
    <div className="evse-card p-4">
      <div className="text-[0.65rem] font-semibold text-evse-text-muted uppercase tracking-wider mb-2">
        {title}
      </div>
      <div className="flex items-baseline gap-2 mb-1">
        <span className="font-mono text-sm text-evse-danger">{e1.toFixed(2)}</span>
        <span className="text-evse-text-muted">→</span>
        <span className="font-mono text-lg font-bold text-evse-primary">{e2.toFixed(2)}</span>
        {unit && <span className="text-[0.65rem] text-evse-text-muted">{unit}</span>}
      </div>
      <div className={`text-[0.7rem] font-mono ${isImprovement ? 'text-evse-primary' : 'text-evse-danger'}`}>
        {delta > 0 ? '+' : ''}{delta.toFixed(1)}% {isImprovement ? '↓ lepiej' : '↑ gorzej'}
      </div>
    </div>
  );
};

const ChartCard: React.FC<{ title: string; badge: string; children: React.ReactNode }> = ({ title, badge, children }) => (
  <div className="evse-card flex flex-col overflow-hidden">
    <div className="flex items-center justify-between px-4 py-3 border-b border-evse-border">
      <h3 className="text-[0.8rem] font-semibold text-evse-text">{title}</h3>
      <span className="text-[0.6rem] font-semibold text-evse-primary bg-evse-primary/10 px-2 py-0.5 rounded uppercase tracking-wider">{badge}</span>
    </div>
    <div className="flex-1 p-3 relative">{children}</div>
  </div>
);

export default TwoEpochSection;
