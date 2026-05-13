import React from 'react';
import ReactDOM from 'react-dom/client';
import { BrowserRouter } from 'react-router-dom';
import './index.css';
import ErrorBoundary from './components/ErrorBoundary';
import StatsPage from './pages/StatsPage';

/**
 * Entry point dla stats.html (multi-page Vite build).
 * Renderuje TYLKO StatsPage — bez pełnego routingu.
 * BrowserRouter jest potrzebny bo Header używa useLocation() i Link.
 */
ReactDOM.createRoot(document.getElementById('root')!).render(
  <React.StrictMode>
    <ErrorBoundary>
      <BrowserRouter>
        <StatsPage />
      </BrowserRouter>
    </ErrorBoundary>
  </React.StrictMode>
);
