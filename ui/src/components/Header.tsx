import React from 'react';
import { Link, useLocation } from 'react-router-dom';

interface HeaderProps {
  subtitle?: string;
}

const Header: React.FC<HeaderProps> = ({ subtitle = 'Hybrydowy Ekosystem · Wrocław' }) => {
  const location = useLocation();
  const isMap = location.pathname === '/';

  return (
    <header className="h-14 bg-evse-elevated border-b border-evse-border flex items-center justify-between px-5 relative z-50">
      {/* gradient line under header */}
      <div className="absolute bottom-0 left-0 right-0 h-px bg-gradient-to-r from-transparent via-evse-primary to-evse-accent opacity-40" />

      <div className="flex items-center gap-3">
        <div className="flex items-center justify-center animate-pulse drop-shadow-[0_0_4px_rgba(0,229,160,0.3)]">
          <svg width="28" height="28" viewBox="0 0 28 28" fill="none">
            <circle cx="14" cy="14" r="12" stroke="url(#grad-logo)" strokeWidth="2.5" fill="none"/>
            <path d="M9 14 L14 8 L19 14 L14 20Z" fill="url(#grad-logo)" opacity="0.8"/>
            <defs>
              <linearGradient id="grad-logo" x1="0" y1="0" x2="28" y2="28">
                <stop offset="0%" stopColor="#00E5A0"/>
                <stop offset="100%" stopColor="#00B4D8"/>
              </linearGradient>
            </defs>
          </svg>
        </div>
        <div>
          <h1 className="text-base font-bold tracking-tight leading-none">
            EVSE <span className="font-light bg-gradient-to-br from-evse-primary to-evse-accent bg-clip-text text-transparent">&</span> BSS
          </h1>
          <span className="text-[0.72rem] text-evse-text-muted uppercase tracking-wider font-medium">{subtitle}</span>
        </div>
      </div>

      <nav className="flex items-center gap-1 bg-evse-card border border-evse-border rounded-lg p-0.5">
        <Link
          to="/"
          className={`px-3 py-1 rounded-md text-xs font-semibold transition-all ${
            isMap
              ? 'text-evse-primary bg-evse-primary/10'
              : 'text-evse-text-muted hover:text-evse-text-secondary hover:bg-evse-hover'
          }`}
        >
          Mapa & Symulacja
        </Link>
        <Link
          to="/stats"
          className={`px-3 py-1 rounded-md text-xs font-semibold transition-all ${
            !isMap
              ? 'text-evse-primary bg-evse-primary/10'
              : 'text-evse-text-muted hover:text-evse-text-secondary hover:bg-evse-hover'
          }`}
        >
          Statystyki & Analiza
        </Link>
      </nav>
    </header>
  );
};

export default Header;
