import React, { useEffect, useRef, useCallback, useState } from 'react';
import maplibregl from 'maplibre-gl';
import 'maplibre-gl/dist/maplibre-gl.css';
import * as h3 from 'h3-js';

const WROCLAW_CENTER: [number, number] = [17.0385, 51.1079];
const WROCLAW_ZOOM = 11.5;

export interface Station {
  h3Index: string;
  lat: number;
  lng: number;
  type: 'EVSE' | 'BSS';
  slots?: number;
  power?: number;
  batteries?: number;
}

export interface HexData {
  h3Index: string;
  lat: number;
  lng: number;
  density: number;
  population: number;
  suitable: boolean;
}

interface MapViewProps {
  hexData: HexData[];
  stations: Station[];
  existingStations?: Station[];
  onMapReady?: (map: maplibregl.Map) => void;
}

export default function MapView({ hexData, stations, existingStations, onMapReady }: MapViewProps) {
  const mapContainer = useRef<HTMLDivElement>(null);
  const mapRef = useRef<maplibregl.Map | null>(null);
  const [mapReady, setMapReady] = React.useState(false);

  // Init map
  useEffect(() => {
    if (!mapContainer.current || mapRef.current) return;

    const map = new maplibregl.Map({
      container: mapContainer.current,
      style: {
        version: 8,
        name: 'EVSE Dark',
        sources: {
          'osm-tiles': {
            type: 'raster',
            tiles: ['https://tiles.stadiamaps.com/tiles/alidade_smooth_dark/{z}/{x}/{y}.png'],
            tileSize: 256,
            attribution: '&copy; Stadia Maps, OpenMapTiles &copy; OpenStreetMap',
          },
        },
        layers: [{ id: 'osm-base', type: 'raster', source: 'osm-tiles', minzoom: 0, maxzoom: 19 }],
      },
      center: WROCLAW_CENTER,
      zoom: WROCLAW_ZOOM,
      maxBounds: [[16.7, 50.9], [17.4, 51.3]],
    });

    map.addControl(new maplibregl.NavigationControl(), 'bottom-right');

    map.on('load', () => {
      addWroclawBoundary(map);
      mapRef.current = map;
      setMapReady(true);
      onMapReady?.(map);
    });

    return () => {
      map.remove();
      mapRef.current = null;
      setMapReady(false);
    };
  }, [onMapReady]);

  // Update H3 layer
  useEffect(() => {
    const map = mapRef.current;
    if (!mapReady || !map || !hexData.length) return;

    const geojson = hexToGeoJSON(hexData);

    if (map.getSource('h3-grid')) {
      (map.getSource('h3-grid') as maplibregl.GeoJSONSource).setData(geojson);
    } else {
      map.addSource('h3-grid', { type: 'geojson', data: geojson });
      map.addLayer({
        id: 'h3-fill',
        type: 'fill',
        source: 'h3-grid',
        paint: {
          'fill-color': ['interpolate', ['linear'], ['get', 'density'],
            0, 'rgba(12, 20, 40, 0.25)',
            3000, 'rgba(18, 150, 130, 0.55)',
            6000, 'rgba(100, 190, 50, 0.62)',
            10000, 'rgba(170, 210, 30, 0.68)',
            15000, 'rgba(255, 130, 30, 0.72)',
            22000, 'rgba(240, 40, 60, 0.78)',
            30000, 'rgba(160, 10, 120, 0.82)',
          ],
          'fill-opacity': 0.75,
        },
      });
      map.addLayer({
        id: 'h3-outline',
        type: 'line',
        source: 'h3-grid',
        paint: { 'line-color': '#00E5A0', 'line-width': 0.5, 'line-opacity': 0.35 },
      });

      // Popup on click
      map.on('click', 'h3-fill', (e) => {
        if (!e.features?.length) return;
        const props = e.features[0].properties;
        new maplibregl.Popup({ className: 'hex-popup', maxWidth: '240px' })
          .setLngLat(e.lngLat)
          .setHTML(`
            <div style="font-family:'Space Grotesk',sans-serif;padding:4px 0;">
              <div style="font-size:0.65rem;color:#64748B;font-family:'JetBrains Mono',monospace;margin-bottom:6px;">${props.h3_index}</div>
              <div style="font-size:0.8rem;font-weight:600;color:#F1F5F9;margin-bottom:4px;">Gęstość: <span style="color:#00E5A0;">${(props.density || 0).toLocaleString()}</span> os/km²</div>
              <div style="font-size:0.75rem;color:#94A3B8;">Populacja: ${(props.population || 0).toLocaleString()}</div>
            </div>
          `)
          .addTo(map);
      });
    }
  }, [hexData, mapReady]);

  // Update stations (wyniki NSGA-II)
  useEffect(() => {
    const map = mapRef.current;
    if (!mapReady || !map || !stations.length) return;

    const evse = stations.filter(s => s.type === 'EVSE');
    const bss = stations.filter(s => s.type === 'BSS');

    updatePointLayer(map, 'evse', evse, '#FFB627', 5);
    updatePointLayer(map, 'bss', bss, '#7B61FF', 6);
  }, [stations, mapReady]);

  // Update existing stations (OSM — obok wyników NSGA-II, inny kolor)
  // Renderujemy jako "pierścień" (hollow circle) — większy radius, przezroczyste wypełnienie,
  // gruba obwódka. Dzięki temu stacje OSM i NSGA-II w tym samym hex są widoczne
  // jako koncentryczne okręgi zamiast nakładających się kropek.
  useEffect(() => {
    const map = mapRef.current;
    if (!mapReady || !map) return;
    const existing = existingStations || [];
    updateHollowLayer(map, 'existing', existing, '#00B4D8', 7);
  }, [existingStations, mapReady]);

  return <div ref={mapContainer} className="w-full h-full relative" />;
}

function hexToGeoJSON(hexData: HexData[]): GeoJSON.FeatureCollection {
  return {
    type: 'FeatureCollection',
    features: hexData.map((hex, idx) => {
      const boundary = h3.cellToBoundary(hex.h3Index);
      const coords = boundary.map(([lat, lng]) => [lng, lat] as [number, number]);
      coords.push(coords[0]);
      return {
        type: 'Feature',
        id: idx,
        properties: { h3_index: hex.h3Index, density: hex.density, population: hex.population },
        geometry: { type: 'Polygon', coordinates: [coords] },
      };
    }),
  };
}

function updatePointLayer(map: maplibregl.Map, id: string, points: Station[], color: string, radius: number) {
  const sourceId = `${id}-stations`;
  const geojson: GeoJSON.FeatureCollection = {
    type: 'FeatureCollection',
    features: points.map((s, i) => ({
      type: 'Feature',
      id: i,
      geometry: { type: 'Point', coordinates: [s.lng, s.lat] },
      properties: { type: s.type, slots: s.slots },
    })),
  };

  if (map.getSource(sourceId)) {
    (map.getSource(sourceId) as maplibregl.GeoJSONSource).setData(geojson);
  } else {
    map.addSource(sourceId, { type: 'geojson', data: geojson });
    map.addLayer({
      id: `${id}-glow`, type: 'circle', source: sourceId,
      paint: { 'circle-radius': radius + 7, 'circle-color': color, 'circle-opacity': 0.15, 'circle-blur': 1 },
    });
    map.addLayer({
      id: `${id}-points`, type: 'circle', source: sourceId,
      paint: { 'circle-radius': radius, 'circle-color': color, 'circle-stroke-width': 1.5, 'circle-stroke-color': '#0A0E17' },
    });
  }
}

function updateHollowLayer(map: maplibregl.Map, id: string, points: Station[], color: string, radius: number) {
  const sourceId = `${id}-stations`;
  const geojson: GeoJSON.FeatureCollection = {
    type: 'FeatureCollection',
    features: points.map((s, i) => ({
      type: 'Feature',
      id: i,
      geometry: { type: 'Point', coordinates: [s.lng, s.lat] },
      properties: { type: s.type, slots: s.slots },
    })),
  };

  if (map.getSource(sourceId)) {
    (map.getSource(sourceId) as maplibregl.GeoJSONSource).setData(geojson);
  } else {
    map.addSource(sourceId, { type: 'geojson', data: geojson });
    // Pierścień — przezroczyste wypełnienie, gruba obwódka
    map.addLayer({
      id: `${id}-ring`, type: 'circle', source: sourceId,
      paint: {
        'circle-radius': radius,
        'circle-color': 'rgba(0,0,0,0)',
        'circle-stroke-width': 3,
        'circle-stroke-color': color,
        'circle-opacity': 1,
      },
    });
    // Mały punkt w środku (dla widoczności gdy nie ma nakładania)
    map.addLayer({
      id: `${id}-dot`, type: 'circle', source: sourceId,
      paint: {
        'circle-radius': 2,
        'circle-color': color,
      },
    });
  }
}

async function addWroclawBoundary(map: maplibregl.Map) {
  try {
    // Używamy backendu (cache) zamiast bezpośredniego Nominatim (rate limiting, wolniejsze).
    const API_URL = (import.meta as any).env?.VITE_API_URL || 'http://localhost:8000';
    const res = await fetch(`${API_URL}/api/boundary`);
    const data = await res.json();
    if (data.error || !data.features?.length) return;

    map.addSource('wroclaw-boundary', {
      type: 'geojson',
      data: { type: 'FeatureCollection', features: data.features ?? [data] },
    });
    map.addLayer({
      id: 'wroclaw-boundary-glow', type: 'line', source: 'wroclaw-boundary',
      paint: { 'line-color': '#00E5A0', 'line-width': 6, 'line-opacity': 0.15, 'line-blur': 6 },
    });
    map.addLayer({
      id: 'wroclaw-boundary-line', type: 'line', source: 'wroclaw-boundary',
      paint: { 'line-color': '#00E5A0', 'line-width': 2, 'line-opacity': 0.6, 'line-dasharray': [4, 3] },
    });
  } catch {
    // ignore — boundary jest opcjonalny
  }
}
