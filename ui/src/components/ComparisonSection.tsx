import React, { useMemo } from 'react';
import { Bar } from 'react-chartjs-2';

/**
 * Sekcja porównawcza: optymalizacja NSGA-II vs istniejące stacje OSM.
 *
 * Czyta wyniki z localStorage (zapisane przez MapPage):
 *  - `lastSimulationResult`   → wyjście `/api/simulate`
 *  - `lastExistingEvaluation` → wyjście `/api/simulate-existing`
 *
 * Pokazuje:
 *  - 4 KPI side-by-side z różnicą procentową
 *  - Chart „Różnice względne” (capex, koszt społ., stacje, BSS)
 *  - Chart „CAPEX i koszt społeczny w skali bezwzględnej”
 *  - Narrację (ile Wrocław oszczędza / straci przy optymalizacji)
 */

const C = {
  primary: '#00E5A0',
  accent: '#00B4D8',
  evse: '#FFB627',
  bss: '#7B61FF',
  danger: '#FF4D6D',
  text: '#94A3B8',
  muted: '#64748B',
  grid: 'rgba(148, 163, 184, 0.1)',
};

const font = { family: "'Space Grotesk', sans-serif", size: 11 };

const baseScaleOpts = {
  grid: { color: C.grid },
  ticks: { color: C.muted, font },
  border: { display: false },
};

interface Props {
  /** Opcjonalny prop — jeśli nie podany, komponent czyta localStorage. */
  simulationResult?: any;
}

const ComparisonSection: React.FC<Props> = ({ simulationResult }) => {
  // 1. Dane NSGA-II (z prop lub localStorage)
  const nsga = useMemo(() => {
    if (simulationResult) return simulationResult;
    try {
      const raw = localStorage.getItem('lastSimulationResult');
      return raw ? JSON.parse(raw) : null;
    } catch {
      return null;
    }
  }, [simulationResult]);

  // 2. Dane OSM (tylko localStorage)
  const existing = useMemo(() => {
    try {
      const raw = localStorage.getItem('lastExistingEvaluation');
      return raw ? JSON.parse(raw) : null;
    } catch {
      return null;
    }
  }, []);

  // Brak OSM → pokaż placeholder
  if (!existing) {
    return (
      <div className="evse-card p-5">
        <div className="flex items-start gap-3 mb-3">
          <span className="text-xl">📍</span>
          <div>
            <h3 className="text-[0.9rem] font-semibold text-evse-text">Porównanie: NSGA-II vs istniejące stacje OSM</h3>
            <p className="text-[0.75rem] text-evse-text-muted mt-1">
              Kliknij <span className="text-evse-accent font-semibold">„Symuluj istniejące (OSM)”</span> w panelu bocznym na stronie mapy,
              aby pobrać realne lokalizacje ładowarek we Wrocławiu i zestawić je z rozwiązaniem optymalizatora.
            </p>
          </div>
        </div>
      </div>
    );
  }

  const osmM = existing.metrics || {};
  const nsgaM = nsga?.metrics || {};

  // KPI rows: [label, osm, nsga, unit, lower_is_better]
  const kpis: [string, number, number, string, boolean][] = [
    ['CAPEX [mln PLN]', osmM.capex_mln_pln ?? 0, nsgaM.capex_mln_pln ?? 0, 'M', true],
    ['NPV Total [mln PLN]', osmM.npv_total_mln_pln ?? 0, nsgaM.npv_total_mln_pln ?? 0, 'M', true],
    ['Koszt społeczny [PLN]', osmM.social_cost_pln ?? 0, nsgaM.vot_cost_pln ?? nsgaM.social_cost_pln ?? 0, '', true],
    ['Liczba stacji', osmM.total_stations ?? 0, nsgaM.total_stations ?? 0, '', false],
    ['Stacje BSS', osmM.bss_stations ?? 0, nsgaM.bss_stations ?? 0, '', false],
  ];

  const diff = (osm: number, nsga: number, lowerIsBetter: boolean) => {
    if (!osm || osm === 0) return { pct: null, better: null as boolean | null };
    const pct = ((nsga - osm) / osm) * 100;
    // "better" — czy NSGA-II jest lepsze niż OSM
    const better = lowerIsBetter ? nsga < osm : nsga > osm;
    return { pct, better };
  };

  // Chart 1: Procentowa zmiana
  const deltaData = {
    labels: kpis.map(([l]) => l),
    datasets: [{
      label: 'Δ NSGA-II vs OSM [%]',
      data: kpis.map(([, osm, ns, , low]) => {
        if (!osm) return 0;
        const raw = ((ns - osm) / osm) * 100;
        // Dla wskaźników "lower is better" odwracamy znak — ujemny = lepiej
        return low ? raw : -raw;
      }),
      backgroundColor: kpis.map(([, osm, ns, , low]) => {
        if (!osm) return C.muted;
        const better = low ? ns < osm : ns > osm;
        return better ? C.primary : C.danger;
      }),
      borderRadius: 4,
    }],
  };

  // Chart 2: Absolutne wartości CAPEX + NPV Total + koszt społ.
  const absData = {
    labels: ['CAPEX [mln]', 'NPV Total [mln]', 'Koszt społ. [tys.]'],
    datasets: [
      {
        label: 'OSM (istniejące)',
        data: [
          osmM.capex_mln_pln ?? 0,
          osmM.npv_total_mln_pln ?? 0,
          (osmM.social_cost_pln ?? 0) / 1000,
        ],
        backgroundColor: C.accent,
        borderRadius: 4,
      },
      {
        label: 'NSGA-II (optymalizacja)',
        data: [
          nsgaM.capex_mln_pln ?? 0,
          nsgaM.npv_total_mln_pln ?? 0,
          ((nsgaM.vot_cost_pln ?? nsgaM.social_cost_pln ?? 0)) / 1000,
        ],
        backgroundColor: C.primary,
        borderRadius: 4,
      },
    ],
  };

  // Narracja
  const capexDiff = diff(osmM.capex_mln_pln, nsgaM.capex_mln_pln, true);
  const npvDiff = diff(osmM.npv_total_mln_pln, nsgaM.npv_total_mln_pln, true);
  const socialDiff = diff(osmM.social_cost_pln, nsgaM.vot_cost_pln ?? nsgaM.social_cost_pln, true);

  return (
    <div className="evse-card p-5 space-y-5">
      <div className="flex items-start gap-3">
        <span className="text-xl">⚖️</span>
        <div className="flex-1">
          <h3 className="text-[0.9rem] font-semibold text-evse-text">Porównanie: NSGA-II vs istniejące stacje OSM</h3>
          <p className="text-[0.75rem] text-evse-text-muted mt-1">
            Ewaluacja rzeczywistych ładowarek z OpenStreetMap przez ten sam fast evaluator
            (Huff + M/D/s/N + NPV 10 lat), więc metryki są bezpośrednio porównywalne.
          </p>
        </div>
      </div>

      {/* KPIs: side-by-side table */}
      <div className="grid grid-cols-4 gap-3 max-xl:grid-cols-2 max-md:grid-cols-1">
        {kpis.map(([label, osmVal, nsgaVal, unit, low]) => {
          const d = diff(osmVal, nsgaVal, low);
          return (
            <div key={label} className="bg-evse-bg/50 border border-evse-border rounded-lg p-3">
              <div className="text-[0.65rem] font-semibold text-evse-text-muted uppercase tracking-wider mb-2">{label}</div>
              <div className="flex items-baseline justify-between mb-1">
                <div className="text-[0.65rem] text-evse-accent">OSM</div>
                <div className="font-mono text-[0.85rem] font-semibold text-evse-text">
                  {formatNum(osmVal)}{unit}
                </div>
              </div>
              <div className="flex items-baseline justify-between mb-2">
                <div className="text-[0.65rem] text-evse-primary">NSGA-II</div>
                <div className="font-mono text-[0.85rem] font-semibold text-evse-text">
                  {formatNum(nsgaVal)}{unit}
                </div>
              </div>
              {d.pct !== null && (
                <div className={`text-[0.7rem] font-mono font-semibold ${
                  d.better === true ? 'text-evse-primary' : d.better === false ? 'text-evse-danger' : 'text-evse-text-muted'
                }`}>
                  {d.pct > 0 ? '+' : ''}{d.pct.toFixed(1)}%
                  {d.better === true && ' ✓ lepiej'}
                  {d.better === false && ' ✗ gorzej'}
                </div>
              )}
            </div>
          );
        })}
      </div>

      {/* Narracja */}
      <div className="bg-evse-bg/50 border-l-2 border-evse-primary rounded px-4 py-3 text-[0.78rem] text-evse-text-secondary leading-relaxed">
        <strong className="text-evse-text">Wniosek:</strong>{' '}
        {nsgaM.total_stations == null ? (
          <span className="text-evse-text-muted">Brak wyników NSGA-II — uruchom najpierw symulację na stronie mapy.</span>
        ) : (
          <>
            Optymalizator proponuje{' '}
            <span className="font-semibold text-evse-text">{nsgaM.total_stations}</span> stacji
            (<span className="text-evse-evse">{nsgaM.evse_stations ?? '?'}&nbsp;EVSE</span> +{' '}
            <span className="text-evse-bss">{nsgaM.bss_stations ?? '?'}&nbsp;BSS</span>)
            {' '}kontra <span className="font-semibold text-evse-text">{osmM.total_stations ?? '?'}</span> istniejących EVSE z OSM.{' '}
            {capexDiff.pct !== null && (
              <>CAPEX {capexDiff.better ? 'spada' : 'rośnie'} o{' '}
                <span className={`font-mono font-semibold ${capexDiff.better ? 'text-evse-primary' : 'text-evse-danger'}`}>
                  {Math.abs(capexDiff.pct).toFixed(1)}%
                </span>
                {', '}
              </>
            )}
            {npvDiff.pct !== null && (
              <>NPV Total {npvDiff.better ? 'spada' : 'rośnie'} o{' '}
                <span className={`font-mono font-semibold ${npvDiff.better ? 'text-evse-primary' : 'text-evse-danger'}`}>
                  {Math.abs(npvDiff.pct).toFixed(1)}%
                </span>
                {'. '}
              </>
            )}
            {socialDiff.pct !== null && (
              <>Koszt społeczny {socialDiff.better ? 'spada' : 'rośnie'} o{' '}
                <span className={`font-mono font-semibold ${socialDiff.better ? 'text-evse-primary' : 'text-evse-danger'}`}>
                  {Math.abs(socialDiff.pct).toFixed(1)}%
                </span>
                {' '}(VoT + kary za odrzucenie).{' '}
              </>
            )}
            {(nsgaM.bss_stations ?? 0) > 0 && (osmM.bss_stations ?? 0) === 0 && (
              <span className="italic">Optymalizator wprowadza BSS, których w istniejącej infrastrukturze nie ma — to główny przyrost pojemności obsługowej.</span>
            )}
          </>
        )}
      </div>

      {/* Charts */}
      <div className="grid grid-cols-2 gap-4 max-md:grid-cols-1">
        <div>
          <div className="flex items-center justify-between mb-2">
            <div className="text-[0.75rem] font-semibold text-evse-text">Zmiana względem OSM [%]</div>
            <span className="text-[0.6rem] font-semibold text-evse-primary bg-evse-primary/10 px-2 py-0.5 rounded uppercase">zielone = korzyść</span>
          </div>
          <div className="h-[220px]">
            <Bar data={deltaData} options={{
              responsive: true, maintainAspectRatio: false,
              plugins: {
                legend: { display: false },
                tooltip: {
                  callbacks: {
                    label: (ctx: any) => `${ctx.raw > 0 ? '+' : ''}${ctx.raw.toFixed(1)}%`,
                  },
                },
              },
              scales: {
                x: { ...baseScaleOpts, ticks: { ...baseScaleOpts.ticks, maxRotation: 20, minRotation: 0 } },
                y: { ...baseScaleOpts, title: { display: true, text: 'Lepiej ↓ / Gorzej ↑ [%]', color: C.muted, font } },
              },
            }} />
          </div>
        </div>

        <div>
          <div className="flex items-center justify-between mb-2">
            <div className="text-[0.75rem] font-semibold text-evse-text">Wartości bezwzględne</div>
            <span className="text-[0.6rem] font-semibold text-evse-accent bg-evse-accent/10 px-2 py-0.5 rounded uppercase">OSM vs NSGA-II</span>
          </div>
          <div className="h-[220px]">
            <Bar data={absData} options={{
              responsive: true, maintainAspectRatio: false,
              plugins: { legend: { labels: { color: C.text, font } } },
              scales: {
                x: baseScaleOpts,
                y: { ...baseScaleOpts, title: { display: true, text: '', color: C.muted, font } },
              },
            }} />
          </div>
        </div>
      </div>
    </div>
  );
};

function formatNum(n: number | null | undefined): string {
  if (n == null) return '—';
  if (Math.abs(n) >= 1_000_000) return (n / 1_000_000).toFixed(2) + 'M';
  if (Math.abs(n) >= 1_000) return (n / 1_000).toFixed(1) + 'k';
  if (Math.abs(n) >= 100) return n.toFixed(0);
  if (Math.abs(n) >= 1) return n.toFixed(2);
  return n.toFixed(3);
}

export default ComparisonSection;
