import React, { useEffect, useMemo, useState } from 'react';
import Header from '../components/Header';
import Console from '../components/Console';
import TwoEpochSection from '../components/TwoEpochSection';
import AdvancedCharts from '../components/AdvancedCharts';
import ComparisonSection from '../components/ComparisonSection';
import { useConsole } from '../hooks/useConsole';
import { API_BASE } from '../lib/api';
import {
  Chart as ChartJS,
  CategoryScale,
  LinearScale,
  PointElement,
  BarElement,
  ArcElement,
  ScatterController,
  BarController,
  DoughnutController,
  PieController,
  Title,
  Tooltip,
  Legend,
  Filler,
} from 'chart.js';
import { Scatter, Bar, Doughnut, Pie } from 'react-chartjs-2';

ChartJS.register(
  CategoryScale, LinearScale, PointElement, BarElement, ArcElement,
  ScatterController, BarController, DoughnutController, PieController,
  Title, Tooltip, Legend, Filler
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

const StatsPage: React.FC = () => {
  const { logs, log, clear } = useConsole();
  const [data, setData] = useState<any>(null);
  const [benchmark, setBenchmark] = useState<any[] | null>(null);
  const [existingData, setExistingData] = useState<any>(null);
  const [loading, setLoading] = useState(true);

  useEffect(() => {
    let cancelled = false;
    setLoading(true);
    const load = async () => {
      // Pobierz dane symulacji (API lub localStorage)
      try {
        const res = await fetch(`${API_BASE}/api/stats`);
        const apiData = await res.json();
        if (!cancelled) {
          if (!apiData.error) setData(apiData);
          else {
            const cached = localStorage.getItem('lastSimulationResult');
            if (cached) setData(JSON.parse(cached));
          }
        }
      } catch {
        if (!cancelled) {
          const cached = localStorage.getItem('lastSimulationResult');
          if (cached) setData(JSON.parse(cached));
        }
      }
      // Pobierz dane OSM z localStorage
      try {
        const raw = localStorage.getItem('lastExistingEvaluation');
        if (raw && !cancelled) setExistingData(JSON.parse(raw));
      } catch { /* ignore */ }
      // Pobierz benchmark
      try {
        const bRes = await fetch(`${API_BASE}/api/benchmark`);
        const bData = await bRes.json();
        if (!cancelled && bData.status === 'ok' && Array.isArray(bData.data)) setBenchmark(bData.data);
      } catch { /* ignore */ }
      if (!cancelled) setLoading(false);
    };
    load();
    return () => { cancelled = true; };
  }, []);

  const stations = data?.bestStations || [];
  const evse = stations.filter((s: any) => s.type === 'EVSE');
  const bss = stations.filter((s: any) => s.type === 'BSS');
  const paretoDetails: any[] = data?.paretoDetails || [];
  const bestEval = data?.bestEvaluation;
  const details: any[] = bestEval?.details || [];

  // ═══════════════════════════════════════════════════════
  // 1. FRONT PARETO z tooltipem
  // ═══════════════════════════════════════════════════════
  const paretoData = useMemo(() => ({
    datasets: [{
      label: 'Front Pareto',
      data: paretoDetails.map((p: any) => ({ x: p.capex, y: p.social_cost ?? p.vot ?? 0, ...p })),
      backgroundColor: C.primary,
      pointRadius: 7,
      pointHoverRadius: 11,
      pointHoverBackgroundColor: C.accent,
    }],
  }), [paretoDetails]);

  const paretoOpts: any = useMemo(() => ({
    responsive: true, maintainAspectRatio: false,
    plugins: {
      legend: { display: false },
      tooltip: {
        backgroundColor: '#1E293B',
        titleColor: C.primary,
        bodyColor: C.text,
        borderColor: 'rgba(0,229,160,0.3)',
        borderWidth: 1,
        padding: 12,
        bodyFont: { family: "'JetBrains Mono', monospace", size: 11 },
        callbacks: {
          title: (ctx: any) => `Rozwiązanie #${ctx[0]?.raw?.id + 1 ?? '?'}`,
          label: (ctx: any) => {
            const p = ctx.raw;
            return [
              `CAPEX: ${p.capex?.toFixed(2)} mln PLN`,
              `Koszt społ.: ${(p.social_cost ?? p.vot ?? 0).toLocaleString()} PLN`,
              `Stacje: ${p.total_stations} (${p.evse} EVSE + ${p.bss} BSS)`,
              `Sloty: ${p.total_slots} (śr. ${p.avg_slots})`,
              `BSS ratio: ${p.bss_ratio}%`,
            ];
          },
        },
      },
    },
    scales: {
      x: { ...baseScaleOpts, title: { display: true, text: 'CAPEX [mln PLN]', color: C.muted, font } },
      y: { ...baseScaleOpts, title: { display: true, text: 'Koszt Społeczny [PLN]', color: C.muted, font } },
    },
  }), []);

  // ═══════════════════════════════════════════════════════
  // 2. NPV BREAKDOWN (stacked bar)
  // ═══════════════════════════════════════════════════════
  const npvData = useMemo(() => {
    if (!bestEval) return null;
    const capex = data?.metrics?.capex_mln_pln || 0;
    const opex = (bestEval?.details || []).length > 0 ? capex * 0.3 : 0; // przybliżenie
    const v2g = (bestEval?.npv_v2g_revenue || 0) / 1_000_000;
    return {
      labels: ['CAPEX', 'NPV OPEX (5 lat)', 'NPV V2G Revenue'],
      datasets: [{
        data: [capex, opex, v2g],
        backgroundColor: [C.danger, C.evse, C.primary],
        borderRadius: 4,
      }],
    };
  }, [bestEval, data]);

  // ═══════════════════════════════════════════════════════
  // 3. ROZKŁAD TYPÓW (doughnut)
  // ═══════════════════════════════════════════════════════
  const typesData = useMemo(() => (
    stations.length > 0 ? {
      labels: ['EVSE', 'BSS'],
      datasets: [{
        data: [evse.length, bss.length],
        backgroundColor: [C.evse, C.bss],
        borderColor: C.bg, borderWidth: 3,
      }],
    } : null
  ), [stations.length, evse.length, bss.length]);

  // ═══════════════════════════════════════════════════════
  // 4. KOSZT SPOŁECZNY BREAKDOWN (pie)
  // ═══════════════════════════════════════════════════════
  const socialData = useMemo(() => {
    if (!bestEval?.social_breakdown) return null;
    const sb = bestEval.social_breakdown;
    const values = [sb.wait || 0, sb.drive || 0, sb.rejection || 0];
    if (!values.some((v: number) => v > 0)) return null;
    return {
      labels: ['Oczekiwanie w kolejce', 'Czas dojazdu', 'Kara za odrzucenie'],
      datasets: [{
        data: values,
        backgroundColor: [C.primary, C.accent, C.danger],
        borderColor: C.bg, borderWidth: 3,
      }],
    };
  }, [bestEval]);

  // ═══════════════════════════════════════════════════════
  // 5. ROZKŁAD SLOTÓW (horizontal bar)
  // ═══════════════════════════════════════════════════════
  const slotData = useMemo(() => {
    if (stations.length === 0) return null;
    const dist: Record<number, { evse: number; bss: number }> = {};
    for (let i = 2; i <= 8; i++) dist[i] = { evse: 0, bss: 0 };
    stations.forEach((s: any) => {
      const slots = Number(s.slots) || 0;
      if (dist[slots]) {
        if (s.type === 'EVSE') dist[slots].evse++;
        else dist[slots].bss++;
      }
    });
    const labels = Object.keys(dist).filter(k => dist[Number(k)].evse + dist[Number(k)].bss > 0);
    if (labels.length === 0) return null;
    return {
      labels: labels.map(l => `${l} slotów`),
      datasets: [
        { label: 'EVSE', data: labels.map(k => dist[Number(k)].evse), backgroundColor: C.evse, borderRadius: 4 },
        { label: 'BSS', data: labels.map(k => dist[Number(k)].bss), backgroundColor: C.bss, borderRadius: 4 },
      ],
    };
  }, [stations]);

  // ═══════════════════════════════════════════════════════
  // 6. METRYKI KOLEJKOWE per stacja (bar: p_block + wait time)
  // ═══════════════════════════════════════════════════════
  const queueData = useMemo(() => {
    if (details.length === 0) return null;
    const labels = details.map((d: any, i: number) => `${d.type} #${i + 1}`);
    return {
      labels,
      datasets: [
        {
          label: 'P(odrzucenie) [%]',
          data: details.map((d: any) => round2(d.p_block * 100)),
          backgroundColor: C.danger + 'CC',
          borderRadius: 4,
          yAxisID: 'y',
        },
        {
          label: 'Czas oczekiwania [min]',
          data: details.map((d: any) => round2(d.expected_wait_min)),
          backgroundColor: C.accent + 'CC',
          borderRadius: 4,
          yAxisID: 'y1',
        },
      ],
    };
  }, [details]);

  // ═══════════════════════════════════════════════════════
  // 7. BSS RATIO vs CAPEX (scatter — jak BSS ratio wpływa na koszt)
  // ═══════════════════════════════════════════════════════
  const bssRatioData = useMemo(() => {
    if (paretoDetails.length === 0) return null;
    return {
      datasets: [{
        label: 'BSS Ratio vs CAPEX',
        data: paretoDetails.map((p: any) => ({ x: p.bss_ratio || 0, y: p.capex })),
        backgroundColor: C.bss,
        pointRadius: 5,
        pointHoverRadius: 8,
      }],
    };
  }, [paretoDetails]);

  // ═══════════════════════════════════════════════════════
  // 8. BASELINE COMPARISON (bar) — NSGA-II vs OSM vs Benchmark
  // ═══════════════════════════════════════════════════════
  const baselineData = useMemo(() => {
    const nsCapex = data?.metrics?.capex_mln_pln ?? null;
    const nsSocial = data?.metrics?.vot_cost_pln ?? data?.metrics?.social_cost_pln ?? null;
    const osmCapex = existingData?.metrics?.capex_mln_pln ?? null;
    const osmSocial = existingData?.metrics?.social_cost_pln ?? null;

    let labels: string[] = [];
    const capexData: number[] = [];
    const socialData: number[] = [];
    const colors: string[] = [];

    // Dodaj benchmark jeśli dostępny
    if (benchmark && benchmark.length > 0) {
      const agg: Record<string, number[]> = {};
      benchmark.forEach((row: any) => {
        const m = row.method || 'Unknown';
        if (!agg[m]) agg[m] = [];
        agg[m].push(Number(row.f1 ?? row.capex ?? 0) / 1_000_000);
      });
      Object.entries(agg).forEach(([m, vals]) => {
        labels.push(m);
        capexData.push(vals.reduce((a, b) => a + b, 0) / vals.length);
        socialData.push(0);
        colors.push(m === 'nsga2' ? C.primary : m === 'greedy' ? C.evse : C.bss);
      });
    }

    // Dodaj NSGA-II
    if (nsCapex !== null && !labels.includes('nsga2')) {
      labels.push('NSGA-II');
      capexData.push(nsCapex);
      socialData.push(nsSocial != null ? nsSocial / 1000 : 0);
      colors.push(C.primary);
    }

    // Dodaj OSM (istniejące)
    if (osmCapex !== null) {
      labels.push('OSM (istn.)');
      capexData.push(osmCapex);
      socialData.push(osmSocial != null ? osmSocial / 1000 : 0);
      colors.push(C.accent);
    }

    if (labels.length < 2) return null;

    return {
      labels,
      datasets: [
        { label: 'CAPEX [mln PLN]', data: capexData, backgroundColor: colors, borderRadius: 4 },
      ],
    };
  }, [benchmark, data, existingData]);

  // ═══════════════════════════════════════════════════════
  // EXPORT CSV
  // ═══════════════════════════════════════════════════════
  const exportCSV = () => {
    if (!paretoDetails.length) { log('warn', 'Brak danych do eksportu.'); return; }
    const header = 'id,capex_mln,social_cost,total_stations,evse,bss,total_slots,avg_slots,bss_ratio';
    const rows = paretoDetails.map((p: any) =>
      `${p.id},${p.capex},${p.social_cost ?? p.vot ?? ''},${p.total_stations},${p.evse},${p.bss},${p.total_slots},${p.avg_slots},${p.bss_ratio}`
    );
    const csv = header + '\n' + rows.join('\n');
    const blob = new Blob([csv], { type: 'text/csv' });
    const url = URL.createObjectURL(blob);
    const a = document.createElement('a');
    a.href = url; a.download = 'pareto_front.csv'; a.click();
    URL.revokeObjectURL(url);
    log('success', 'Wyeksportowano pareto_front.csv');
  };

  return (
    <div className="h-screen flex flex-col">
      <Header subtitle="Statystyki & Analiza · Wrocław" />
      <main className="flex-1 overflow-y-auto p-5 space-y-5">
        {loading && (
          <div className="flex items-center justify-center py-16">
            <div className="flex items-center gap-3 text-evse-text-muted">
              <svg className="animate-spin h-5 w-5" viewBox="0 0 24 24" fill="none">
                <circle className="opacity-25" cx="12" cy="12" r="10" stroke="currentColor" strokeWidth="4"/>
                <path className="opacity-75" fill="currentColor" d="M4 12a8 8 0 018-8V0C5.373 0 0 5.373 0 12h4z"/>
              </svg>
              <span className="text-sm">Ładowanie danych...</span>
            </div>
          </div>
        )}
        {!loading && (
        <>
        {/* KPIs */}
        <div className="grid grid-cols-7 gap-3 max-xl:grid-cols-4 max-md:grid-cols-2 max-sm:grid-cols-1">
          <KpiCard icon="⚡" title="Stacje EVSE" value={evse.length || '—'} sub={`${evse.reduce((s: number, x: any) => s + (x.slots || 0), 0)} slotów łącznie`} />
          <KpiCard icon="🔋" title="Stacje BSS" value={bss.length || '—'} sub={`${bss.reduce((s: number, x: any) => s + (x.slots || 0), 0)} slotów łącznie`} />
          <KpiCard icon="💰" title="CAPEX" value={data?.metrics?.capex_mln_pln ? `${data.metrics.capex_mln_pln}M` : '—'} sub="Nakłady inwestycyjne [PLN]" />
          <KpiCard icon="📈" title="NPV Total" value={data?.metrics?.npv_total_mln_pln ? `${data.metrics.npv_total_mln_pln}M` : '—'} sub="10 lat · 6% dyskonta" />
          <KpiCard icon="⏱️" title="Koszt Społeczny" value={data?.metrics?.vot_cost_pln ? `${(data.metrics.vot_cost_pln / 1000).toFixed(1)}k` : '—'} sub="VoT + kary" />
          <KpiCard icon="📊" title="Front Pareto" value={paretoDetails.length || '—'} sub="rozwiązań niezdominowanych" />
          <KpiCard icon="🔌" title="Przychód B2G" value={bestEval?.npv_v2g_revenue ? `${(bestEval.npv_v2g_revenue / 1000).toFixed(1)}k` : '—'} sub="NPV arbitrażu [PLN]" />
        </div>

        {/* Charts Row 1 — Main */}
        <div className="grid grid-cols-3 gap-4 max-xl:grid-cols-2 max-md:grid-cols-1">
          <ChartCard title="Front Pareto" badge="NSGA-II" large>
            <div className="h-[280px]">
              {paretoDetails.length > 0 ? <Scatter data={paretoData} options={paretoOpts} /> : <Empty />}
            </div>
          </ChartCard>

          <ChartCard title="Metryki Kolejkowe" badge="M/M/s/N">
            <div className="h-[280px]">
              {queueData ? <Bar data={queueData} options={{
                responsive: true, maintainAspectRatio: false,
                plugins: { legend: { labels: { color: C.text, font } } },
                scales: {
                  x: { ...baseScaleOpts, ticks: { ...baseScaleOpts.ticks, maxRotation: 45 } },
                  y: { ...baseScaleOpts, position: 'left' as const, title: { display: true, text: 'P(block) [%]', color: C.muted, font } },
                  y1: { ...baseScaleOpts, position: 'right' as const, title: { display: true, text: 'Wait [min]', color: C.muted, font }, grid: { display: false } },
                },
              }} /> : <Empty text="Uruchom symulację" />}
            </div>
          </ChartCard>
        </div>

        {/* Charts Row 2 */}
        <div className="grid grid-cols-3 gap-4 max-xl:grid-cols-2 max-md:grid-cols-1">
          <ChartCard title="Rozkład Typów" badge="Kompromis">
            <div className="h-[240px]">
              {typesData ? <Doughnut data={typesData} options={{
                responsive: true, maintainAspectRatio: false, cutout: '60%',
                plugins: { legend: { position: 'bottom' as const, labels: { color: C.text, font, padding: 16 } } },
              }} /> : <Empty />}
            </div>
          </ChartCard>

          <ChartCard title="Koszt Społeczny" badge="Rozbicie">
            <div className="h-[240px]">
              {socialData ? <Pie data={socialData} options={{
                responsive: true, maintainAspectRatio: false,
                plugins: { legend: { position: 'bottom' as const, labels: { color: C.text, font, padding: 12 } } },
              }} /> : <Empty text="Brak rozbicia" />}
            </div>
          </ChartCard>

          <ChartCard title="Rozkład Slotów" badge="EVSE vs BSS">
            <div className="h-[240px]">
              {slotData ? <Bar data={slotData} options={{
                responsive: true, maintainAspectRatio: false, indexAxis: 'y' as const,
                plugins: { legend: { labels: { color: C.text, font } } },
                scales: { x: baseScaleOpts, y: baseScaleOpts },
              }} /> : <Empty />}
            </div>
          </ChartCard>
        </div>

        {/* Charts Row 3 */}
        <div className="grid grid-cols-3 gap-4 max-xl:grid-cols-2 max-md:grid-cols-1">
          <ChartCard title="BSS Ratio vs CAPEX" badge="Trade-off">
            <div className="h-[240px]">
              {bssRatioData ? <Scatter data={bssRatioData} options={{
                responsive: true, maintainAspectRatio: false,
                plugins: { legend: { display: false }, tooltip: { callbacks: {
                  label: (ctx: any) => `BSS: ${ctx.raw.x}% · CAPEX: ${ctx.raw.y?.toFixed(2)}M`,
                } } },
                scales: {
                  x: { ...baseScaleOpts, title: { display: true, text: 'BSS Ratio [%]', color: C.muted, font } },
                  y: { ...baseScaleOpts, title: { display: true, text: 'CAPEX [mln PLN]', color: C.muted, font } },
                },
              }} /> : <Empty />}
            </div>
          </ChartCard>

          <ChartCard title="Porównanie z Baseline" badge="Benchmark">
            <div className="h-[240px]">
              {baselineData ? <Bar data={baselineData} options={{
                responsive: true, maintainAspectRatio: false,
                plugins: { legend: { display: false } },
                scales: { x: baseScaleOpts, y: { ...baseScaleOpts, title: { display: true, text: 'CAPEX [mln PLN]', color: C.muted, font } } },
              }} /> : <Empty text="Uruchom benchmark" />}
            </div>
          </ChartCard>

          <ChartCard title="NPV Breakdown" badge="Ekonomika">
            <div className="h-[240px]">
              {npvData ? <Bar data={npvData} options={{
                responsive: true, maintainAspectRatio: false, indexAxis: 'y' as const,
                plugins: { legend: { display: false } },
                scales: { x: { ...baseScaleOpts, title: { display: true, text: '[mln PLN]', color: C.muted, font } }, y: baseScaleOpts },
              }} /> : <Empty />}
            </div>
          </ChartCard>
        </div>

        {/* Zaawansowana analiza: histogramy, convergence, tornado */}
        <AdvancedCharts
          abmMetrics={data?.abmMetrics}
          convergence={data?.convergence}
        />

        {/* Porównanie z istniejącymi stacjami OSM */}
        <ComparisonSection simulationResult={data} />

        {/* Two-Epoch Section (closed-loop kalibracja) */}
        <TwoEpochSection />

        {/* Table */}
        <div className="evse-card overflow-hidden">
          <div className="flex items-center justify-between px-4 py-3 border-b border-evse-border">
            <h3 className="text-[0.85rem] font-semibold">Szczegóły Rozwiązań na Froncie Pareto ({paretoDetails.length})</h3>
            <button onClick={exportCSV} className="evse-btn-secondary text-xs py-1.5 px-3">
              <svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2"><path d="M21 15v4a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2v-4"/><polyline points="7 10 12 15 17 10"/><line x1="12" y1="15" x2="12" y2="3"/></svg>
              Eksport CSV
            </button>
          </div>
          <div className="overflow-x-auto max-h-96 overflow-y-auto">
            <table className="w-full text-[0.75rem]">
              <thead className="sticky top-0 z-10">
                <tr className="bg-evse-hover">
                  {['#', 'CAPEX [mln]', 'Koszt Społ.', 'Stacje', 'EVSE', 'BSS', 'Sloty', 'Śr. Slots', 'BSS %'].map(h => (
                    <th key={h} className="px-3 py-2 text-left text-[0.6rem] font-semibold text-evse-text-muted uppercase tracking-wider whitespace-nowrap">{h}</th>
                  ))}
                </tr>
              </thead>
              <tbody>
                {paretoDetails.length ? paretoDetails.map((p: any, i: number) => (
                  <tr key={i} className="border-b border-evse-border hover:bg-evse-hover">
                    <td className="px-3 py-1.5 text-evse-primary font-semibold font-mono">{i + 1}{i === 0 ? ' ★' : ''}</td>
                    <td className="px-3 py-1.5 font-mono">{p.capex?.toFixed(2)}M</td>
                    <td className="px-3 py-1.5 font-mono">{(p.social_cost ?? p.vot ?? 0).toLocaleString()}</td>
                    <td className="px-3 py-1.5 font-mono">{p.total_stations}</td>
                    <td className="px-3 py-1.5 font-mono text-evse-evse">{p.evse}</td>
                    <td className="px-3 py-1.5 font-mono text-evse-bss">{p.bss}</td>
                    <td className="px-3 py-1.5 font-mono">{p.total_slots}</td>
                    <td className="px-3 py-1.5 font-mono">{p.avg_slots}</td>
                    <td className="px-3 py-1.5 font-mono">{p.bss_ratio}%</td>
                  </tr>
                )) : (
                  <tr><td colSpan={9} className="text-center text-evse-text-muted py-16">Brak danych — uruchom symulację na stronie głównej.</td></tr>
                )}
              </tbody>
            </table>
          </div>
        </div>

        <Console logs={logs} onClear={clear} />
        </>
        )}
      </main>
    </div>
  );
};

// ═══════════════════════════════════════════════════════
// Helper components
// ═══════════════════════════════════════════════════════

function round2(n: number) { return Math.round(n * 100) / 100; }

const KpiCard: React.FC<{ icon: string; title: string; value: string | number; sub: string }> = ({ icon, title, value, sub }) => (
  <div className="evse-card p-4 hover:border-evse-primary/40 hover:shadow-[0_0_30px_rgba(0,229,160,0.08)] hover:-translate-y-0.5 transition-all duration-150">
    <div className="flex items-center gap-2 mb-3">
      <span className="text-lg">{icon}</span>
      <span className="text-[0.65rem] font-semibold text-evse-text-muted uppercase tracking-wider">{title}</span>
    </div>
    <div className="font-mono text-2xl font-bold text-evse-text mb-1">{value}</div>
    <div className="text-[0.7rem] text-evse-text-muted">{sub}</div>
  </div>
);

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
  <div className="absolute inset-0 flex items-center justify-center text-evse-text-muted text-sm">{text}</div>
);

export default StatsPage;
