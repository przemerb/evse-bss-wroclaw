import { useState, useEffect, useRef } from 'react';
import { API_BASE } from '../lib/api';

export interface SimProgress {
  running: boolean;
  stage: string;
  stage_label: string;
  percent: number;
  eta_seconds: number | null;
}

const EMPTY: SimProgress = {
  running: false,
  stage: '',
  stage_label: '',
  percent: 0,
  eta_seconds: null,
};

/**
 * Hook pollujący /api/simulate/status co 1s gdy symulacja jest aktywna.
 * Zwraca aktualny postęp (etap, procent, ETA).
 */
export function useSimProgress(isRunning: boolean): SimProgress {
  const [progress, setProgress] = useState<SimProgress>(EMPTY);
  const intervalRef = useRef<ReturnType<typeof setInterval> | null>(null);

  useEffect(() => {
    if (!isRunning) {
      if (intervalRef.current) {
        clearInterval(intervalRef.current);
        intervalRef.current = null;
      }
      setProgress(EMPTY);
      return;
    }

    const poll = async () => {
      try {
        const res = await fetch(`${API_BASE}/api/simulate/status`);
        if (res.ok) {
          const data = await res.json();
          setProgress(data);
        }
      } catch {
        // API niedostępne — ignoruj
      }
    };

    // Natychmiast + co 1s
    poll();
    intervalRef.current = setInterval(poll, 1000);

    return () => {
      if (intervalRef.current) {
        clearInterval(intervalRef.current);
        intervalRef.current = null;
      }
    };
  }, [isRunning]);

  return progress;
}
