import React, { useState, useCallback, useRef, useEffect } from 'react';
import type maplibregl from 'maplibre-gl';
import Header from '../components/Header';
import Sidebar, { SimParams } from '../components/Sidebar';
import Console from '../components/Console';
import MapView, { HexData, Station } from '../components/MapView';
import { useConsole } from '../hooks/useConsole';
import { useSimProgress } from '../hooks/useSimProgress';
import { API_BASE } from '../lib/api';

const defaultParams: SimParams = {
  h3Resolution: 9,
  trafficFactor: 1.5,
  batteryCapacity: 57,
  vot: 0.53,
  socThreshold: 25,
  popSize: 100,
  nGen: 100,
  maxStations: 75,
  dailyDemand: 12000,
};

const MapPage: React.FC = () => {
  const [params, setParams] = useState<SimParams>(defaultParams);
  const [hexData, setHexData] = useState<HexData[]>([]);
  const [stations, setStations] = useState<Station[]>([]);
  const [existingStations, setExistingStations] = useState<Station[]>([]);
  const [loading, setLoading] = useState(false);
  const [loadingExisting, setLoadingExisting] = useState(false);
  const abortRef = useRef<AbortController | null>(null);
  const simProgress = useSimProgress(loading);
  const [hexCount, setHexCount] = useState(0);
  const [totalPopulation, setTotalPopulation] = useState(0);
  const [evseCount, setEvseCount] = useState(0);
  const [bssCount, setBssCount] = useState(0);
  const { logs, log, clear } = useConsole();
  const mapRef = useRef<maplibregl.Map | null>(null);

  // Initialize: fetch defaults from backend + restore last simulation from localStorage
  useEffect(() => {
    log('info', 'System EVSE & BSS zainicjalizowany.');

    // Pobierz domyślne parametry z backendu (config.py)
    fetch(`${API_BASE}/api/defaults`)
      .then(res => res.json())
      .then(defaults => {
        setParams(prev => ({ ...prev, ...defaults }));
        log('data', `H3 Res: ${defaults.h3Resolution} · Traffic: ${defaults.trafficFactor}× · VoT: ${defaults.vot} PLN/min`);
      })
      .catch(() => {
        log('data', `H3 Res: ${defaultParams.h3Resolution} · Traffic: ${defaultParams.trafficFactor}× · VoT: ${defaultParams.vot} PLN/min`);
      });

    // Przywróć siatkę H3 z localStorage (żeby mapa przeżyła nawigację)
    const cachedHex = localStorage.getItem('lastHexData');
    if (cachedHex) {
      try {
        const hexes: HexData[] = JSON.parse(cachedHex);
        if (hexes.length > 0) {
          setHexData(hexes);
          setHexCount(hexes.length);
          setTotalPopulation(hexes.reduce((sum, h) => sum + h.population, 0));
          log('info', `Przywrócono ${hexes.length} heksagonów z cache.`);
        }
      } catch {
        // ignore
      }
    }

    // Przywróć stacje z ostatniej symulacji
    const cached = localStorage.getItem('lastSimulationResult');
    if (cached) {
      try {
        const data = JSON.parse(cached);
        const best = data.bestStations || [];
        if (best.length > 0) {
          setStations(best.map((s: any) => ({
            h3Index: s.h3Index,
            lat: s.lat,
            lng: s.lng,
            type: s.type,
            slots: s.slots,
            power: s.power,
            batteries: s.batteries,
          })));
          setEvseCount(best.filter((s: any) => s.type === 'EVSE').length);
          setBssCount(best.filter((s: any) => s.type === 'BSS').length);
          log('info', `Przywrócono ${best.length} stacji z ostatniej symulacji.`);
        }
      } catch {
        // ignore invalid cache
      }
    }

    // Przywróć istniejące stacje OSM (jeśli wcześniej pobrane)
    const cachedExisting = localStorage.getItem('lastExistingStations');
    if (cachedExisting) {
      try {
        const existing: Station[] = JSON.parse(cachedExisting);
        if (existing.length > 0) {
          setExistingStations(existing);
          log('info', `Przywrócono ${existing.length} istniejących stacji OSM.`);
        }
      } catch {
        // ignore
      }
    }
  }, []);

  const handleParamChange = useCallback((key: keyof SimParams, value: number) => {
    setParams(prev => ({ ...prev, [key]: value }));
  }, []);

  const generateH3 = useCallback(async () => {
    log('info', `⬡ Pobieranie siatki H3 (Res ${params.h3Resolution})...`);
    try {
      // FIX: always regenerate to ensure data exists
      const regRes = await fetch(`${API_BASE}/api/regenerate-h3?resolution=${params.h3Resolution}`, {
        method: 'POST'
      });
      const regData = await regRes.json();
      if (regData.error) {
        log('error', `Błąd regeneracji: ${regData.error}`);
        return;
      }
      log('success', `Backend: ${regData.hex_count} heksagonów (Res ${regData.resolution}).`);

      const res = await fetch(`${API_BASE}/api/grid`);
      if (!res.ok) throw new Error('Błąd pobierania siatki');
      const data = await res.json();
      if (data.error) throw new Error(data.error);

      const mapped: HexData[] = data.hexagons.map((hex: any, idx: number) => ({
        h3Index: hex.h3_index,
        lat: hex.lat,
        lng: hex.lng,
        density: hex.density || 0,
        population: hex.population || 0,
        suitable: hex.suitable ?? true,
      }));

      setHexData(mapped);
      setHexCount(mapped.length);
      setTotalPopulation(mapped.reduce((sum: number, h: HexData) => sum + h.population, 0));
      // Zapisz do localStorage żeby przeżyło nawigację między stronami
      localStorage.setItem('lastHexData', JSON.stringify(mapped));
      log('success', `Załadowano ${mapped.length} heksagonów.`);
    } catch (e: any) {
      log('error', `Błąd H3: ${e.message}`);
    }
  }, [params.h3Resolution, log]);

  const runSimulation = useCallback(async () => {
    log('info', '▶ Uruchamianie NSGA-II...');
    log('data', `Pop=${params.popSize}, Gen=${params.nGen}, Demand=${params.dailyDemand}`);
    setLoading(true);

    const controller = new AbortController();
    abortRef.current = controller;

    try {
      const res = await fetch(`${API_BASE}/api/simulate`, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({
          dailyDemand: params.dailyDemand,
          popSize: params.popSize,
          nGen: params.nGen,
          trafficFactor: params.trafficFactor,
          maxStations: params.maxStations,
          batteryCapacity: params.batteryCapacity,
          vot: params.vot,
          socThreshold: params.socThreshold,
        }),
        signal: controller.signal,
      });
      if (!res.ok) throw new Error('Błąd serwera');
      const data = await res.json();
      if (data.error) throw new Error(data.error);

      log('success', `Symulacja zakończona! ${data.metrics?.total_stations || 0} stacji.`);

      const best = data.bestStations || [];
      setStations(best.map((s: any) => ({
        h3Index: s.h3Index,
        lat: s.lat,
        lng: s.lng,
        type: s.type,
        slots: s.slots,
        power: s.power,
        batteries: s.batteries,
      })));
      setEvseCount(best.filter((s: any) => s.type === 'EVSE').length);
      setBssCount(best.filter((s: any) => s.type === 'BSS').length);

      // save for stats page
      localStorage.setItem('lastSimulationResult', JSON.stringify(data));
    } catch (e: any) {
      if (e.name === 'AbortError') {
        log('warn', '⏹ Symulacja zatrzymana przez użytkownika.');
      } else {
        log('error', `Błąd symulacji: ${e.message}`);
      }
    } finally {
      abortRef.current = null;
      setLoading(false);
    }
  }, [params, log]);

  const stopSimulation = useCallback(() => {
    if (abortRef.current) {
      abortRef.current.abort();
    }
  }, []);

  const simulateExisting = useCallback(async () => {
    log('info', '▶ Ewaluacja istniejących stacji OSM...');
    setLoadingExisting(true);
    try {
      const res = await fetch(`${API_BASE}/api/simulate-existing`, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({
          dailyDemand: params.dailyDemand,
          trafficFactor: params.trafficFactor,
        }),
      });
      if (!res.ok) throw new Error('Błąd serwera');
      const data = await res.json();
      if (data.error) throw new Error(data.error);

      const existing: Station[] = (data.stations || []).map((s: any) => ({
        h3Index: s.h3Index,
        lat: s.lat,
        lng: s.lng,
        type: s.type,
        slots: s.slots,
        power: s.power,
        batteries: s.batteries,
      }));
      setExistingStations(existing);
      localStorage.setItem('lastExistingStations', JSON.stringify(existing));
      localStorage.setItem('lastExistingEvaluation', JSON.stringify(data));

      const capex = data.metrics?.capex_mln_pln ?? 0;
      const npvTotal = data.metrics?.npv_total_mln_pln ?? 0;
      const social = data.metrics?.social_cost_pln ?? 0;
      log('success',
        `Istniejące OSM: ${existing.length} stacji · CAPEX ${capex}M · NPV Total ${npvTotal}M · koszt społ. ${Math.round(social).toLocaleString()} PLN`,
      );
      log('data', 'Porównanie z optymalizatorem dostępne w zakładce „Statystyki → Analiza”.');
    } catch (e: any) {
      log('error', `Błąd ewaluacji OSM: ${e.message}`);
    } finally {
      setLoadingExisting(false);
    }
  }, [params.dailyDemand, params.trafficFactor, log]);

  const onMapReady = useCallback((map: maplibregl.Map) => {
    mapRef.current = map;
  }, []);

  return (
    <div className="h-screen flex flex-col">
      <Header />
      <div className="flex flex-1 overflow-hidden">
        <Sidebar
          params={params}
          onChange={handleParamChange}
          onGenerateH3={generateH3}
          onRunSim={runSimulation}
          onStopSim={stopSimulation}
          onSimulateExisting={simulateExisting}
          loading={loading}
          loadingExisting={loadingExisting}
          progress={simProgress}
        >
          <Console logs={logs} onClear={clear} />
        </Sidebar>

        <div className="flex-1 relative">
          <MapView hexData={hexData} stations={stations} existingStations={existingStations} onMapReady={onMapReady} />

          {/* Map overlay stats */}
          <div className="absolute top-4 left-1/2 -translate-x-1/2 flex gap-2 z-10">
            <StatChip icon="⬡" value={hexCount.toLocaleString()} label="Heksagonów" />
            <StatChip icon="⚡" value={evseCount.toString()} label="EVSE" />
            <StatChip icon="🔋" value={bssCount.toString()} label="BSS" />
            {existingStations.length > 0 && (
              <StatChip icon="📍" value={existingStations.length.toString()} label="OSM (istn.)" />
            )}
            <StatChip icon="👥" value={totalPopulation > 0 ? `${Math.round(totalPopulation / 1000)}k` : '—'} label="Populacja" />
          </div>

          {/* Legend */}
          <div className="absolute bottom-4 left-4 p-3 bg-evse-bg/75 backdrop-blur-md border border-evse-border rounded-lg z-10 min-w-[200px]">
            <div className="text-[0.7rem] font-semibold text-evse-text-secondary mb-2">Gęstość zaludnienia (os/km²)</div>
            <div className="h-2 rounded-full" style={{
              background: 'linear-gradient(to right, #0a0e17, #1b4332, #2d6a4f, #40916c, #52b788, #95d5b2, #ffb627)',
            }} />
            <div className="flex justify-between mt-1 text-[0.6rem] text-evse-text-muted font-mono">
              <span>0</span><span>3k</span><span>6k</span><span>10k</span><span>15k</span><span>20k</span><span>30k+</span>
            </div>
            <div className="mt-3 pt-2 border-t border-evse-border space-y-1 text-[0.65rem] text-evse-text-secondary">
              <div className="flex items-center gap-2">
                <span className="inline-block w-3 h-3 rounded-full" style={{ background: '#FFB627' }} />
                <span>EVSE (NSGA-II)</span>
              </div>
              <div className="flex items-center gap-2">
                <span className="inline-block w-3 h-3 rounded-full" style={{ background: '#7B61FF' }} />
                <span>BSS (NSGA-II)</span>
              </div>
              <div className="flex items-center gap-2">
                <span className="inline-block w-3 h-3 rounded-full" style={{ background: '#00B4D8' }} />
                <span>Istniejące (OSM)</span>
              </div>
            </div>
          </div>
        </div>
      </div>
    </div>
  );
};

const StatChip: React.FC<{ icon: string; value: string; label: string }> = ({ icon, value, label }) => (
  <div className="flex items-center gap-2 px-3 py-2 bg-evse-bg/75 backdrop-blur-md border border-evse-border rounded-lg shadow-lg">
    <span className="text-lg leading-none">{icon}</span>
    <div className="flex flex-col">
      <span className="font-mono text-[0.9rem] font-bold text-evse-text">{value}</span>
      <span className="text-[0.6rem] text-evse-text-muted uppercase tracking-wider">{label}</span>
    </div>
  </div>
);

export default MapPage;
