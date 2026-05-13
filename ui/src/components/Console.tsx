import React, { useRef, useEffect } from 'react';
import { LogEntry } from '../hooks/useConsole';

interface ConsoleProps {
  logs: LogEntry[];
  onClear: () => void;
}

const levelColors: Record<string, string> = {
  info: 'text-evse-text-secondary',
  success: 'text-evse-primary',
  warn: 'text-evse-evse',
  error: 'text-evse-danger',
  data: 'text-evse-accent',
};

const Console: React.FC<ConsoleProps> = ({ logs, onClear }) => {
  const bottomRef = useRef<HTMLDivElement>(null);

  useEffect(() => {
    bottomRef.current?.scrollIntoView({ behavior: 'smooth' });
  }, [logs]);

  return (
    <div className="border-t border-evse-border pt-3 shrink-0">
      <div className="flex items-center justify-between mb-2 px-1">
        <h3 className="text-[0.8rem] font-semibold">Konsola</h3>
        <button
          onClick={onClear}
          className="w-7 h-7 flex items-center justify-center rounded-md border border-evse-border text-evse-text-muted hover:text-evse-text-secondary hover:bg-evse-hover transition-all"
          aria-label="Wyczyść"
        >
          <svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2">
            <path d="M3 6h18M19 6v14a2 2 0 01-2 2H7a2 2 0 01-2-2V6M8 6V4a2 2 0 012-2h4a2 2 0 012 2v2"/>
          </svg>
        </button>
      </div>
      <div className="bg-evse-bg border border-evse-border rounded-md p-2 font-mono text-[0.68rem] max-h-[140px] overflow-y-auto leading-relaxed">
        {logs.map(entry => (
          <div key={entry.id} className="flex gap-2 py-px">
            <span className="text-evse-text-muted shrink-0 min-w-[36px]">{entry.time}</span>
            <span className={levelColors[entry.level] || 'text-evse-text-secondary'}>{entry.message}</span>
          </div>
        ))}
        <div ref={bottomRef} />
      </div>
    </div>
  );
};

export default Console;
