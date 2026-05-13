import { useState, useCallback } from 'react';

export type LogLevel = 'info' | 'success' | 'warn' | 'error' | 'data';

export interface LogEntry {
  id: number;
  time: string;
  level: LogLevel;
  message: string;
}

let idCounter = 0;

export function useConsole() {
  const [logs, setLogs] = useState<LogEntry[]>([]);

  const log = useCallback((level: LogLevel, message: string) => {
    const now = new Date();
    const time = `${String(now.getHours()).padStart(2, '0')}:${String(now.getMinutes()).padStart(2, '0')}`;
    setLogs(prev => [...prev, { id: ++idCounter, time, level, message }]);
  }, []);

  const clear = useCallback(() => {
    setLogs([]);
    log('info', 'Konsola wyczyszczona.');
  }, [log]);

  return { logs, log, clear };
}
