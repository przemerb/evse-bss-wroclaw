import React from 'react';
import { render, screen, fireEvent } from '@testing-library/react';
import { describe, it, expect, vi, beforeAll, afterAll } from 'vitest';
import { MemoryRouter } from 'react-router-dom';
import Console from '../components/Console';
import Header from '../components/Header';
import ErrorBoundary from '../components/ErrorBoundary';
import Sidebar, { SimParams } from '../components/Sidebar';
import type { LogEntry } from '../hooks/useConsole';

describe('Console', () => {
  const sampleLogs: LogEntry[] = [
    { id: 1, time: '12:00', level: 'info', message: 'Test info' },
    { id: 2, time: '12:01', level: 'error', message: 'Test error' },
    { id: 3, time: '12:02', level: 'success', message: 'Test success' },
  ];

  it('renders all log entries', () => {
    render(<Console logs={sampleLogs} onClear={() => {}} />);
    expect(screen.getByText('Test info')).toBeInTheDocument();
    expect(screen.getByText('Test error')).toBeInTheDocument();
    expect(screen.getByText('Test success')).toBeInTheDocument();
  });

  it('renders empty state without crash', () => {
    render(<Console logs={[]} onClear={() => {}} />);
    expect(screen.getByText('Konsola')).toBeInTheDocument();
  });

  it('calls onClear when button clicked', () => {
    const onClear = vi.fn();
    render(<Console logs={sampleLogs} onClear={onClear} />);
    const btn = screen.getByLabelText('Wyczyść');
    fireEvent.click(btn);
    expect(onClear).toHaveBeenCalledTimes(1);
  });
});

describe('Header', () => {
  it('renders title text', () => {
    render(
      <MemoryRouter>
        <Header />
      </MemoryRouter>
    );
    // Title is split across elements: "EVSE" + "&" + "BSS"
    const header = screen.getByRole('banner');
    expect(header).toBeInTheDocument();
    expect(header.textContent).toContain('EVSE');
    expect(header.textContent).toContain('BSS');
  });

  it('renders custom subtitle', () => {
    render(
      <MemoryRouter>
        <Header subtitle="Custom Sub" />
      </MemoryRouter>
    );
    expect(screen.getByText('Custom Sub')).toBeInTheDocument();
  });

  it('renders navigation links', () => {
    render(
      <MemoryRouter>
        <Header />
      </MemoryRouter>
    );
    expect(screen.getByText('Mapa & Symulacja')).toBeInTheDocument();
    expect(screen.getByText('Statystyki & Analiza')).toBeInTheDocument();
  });
});

describe('ErrorBoundary', () => {
  // Suppress console.error for intentional throws
  const originalError = console.error;
  beforeAll(() => { console.error = vi.fn(); });
  afterAll(() => { console.error = originalError; });

  it('renders children when no error', () => {
    render(
      <ErrorBoundary>
        <div>OK content</div>
      </ErrorBoundary>
    );
    expect(screen.getByText('OK content')).toBeInTheDocument();
  });

  it('renders fallback on error', () => {
    const ThrowingComponent = () => { throw new Error('Boom'); };
    render(
      <ErrorBoundary>
        <ThrowingComponent />
      </ErrorBoundary>
    );
    expect(screen.getByText('Coś poszło nie tak')).toBeInTheDocument();
    expect(screen.getByText('Boom')).toBeInTheDocument();
  });

  it('renders custom fallback', () => {
    const ThrowingComponent = () => { throw new Error('X'); };
    render(
      <ErrorBoundary fallback={<div>Custom fallback</div>}>
        <ThrowingComponent />
      </ErrorBoundary>
    );
    expect(screen.getByText('Custom fallback')).toBeInTheDocument();
  });

  it('recovers after clicking retry button', () => {
    let shouldThrow = true;
    const MaybeThrow = () => {
      if (shouldThrow) throw new Error('Oops');
      return <div>Recovered</div>;
    };

    const { rerender } = render(
      <ErrorBoundary>
        <MaybeThrow />
      </ErrorBoundary>
    );
    expect(screen.getByText('Coś poszło nie tak')).toBeInTheDocument();

    shouldThrow = false;
    fireEvent.click(screen.getByText('Spróbuj ponownie'));
    // After reset, component re-renders without error
    rerender(
      <ErrorBoundary>
        <MaybeThrow />
      </ErrorBoundary>
    );
    expect(screen.getByText('Recovered')).toBeInTheDocument();
  });
});

describe('Sidebar', () => {
  const defaultParams: SimParams = {
    h3Resolution: 8,
    trafficFactor: 1.5,
    batteryCapacity: 57,
    vot: 0.53,
    socThreshold: 25,
    popSize: 100,
    nGen: 100,
    maxStations: 75,
    dailyDemand: 12000,
  };

  it('renders all parameter labels', () => {
    render(
      <Sidebar
        params={defaultParams}
        onChange={() => {}}
        onGenerateH3={() => {}}
        onRunSim={() => {}}
        loading={false}
      />
    );
    expect(screen.getByText('Rozdzielczość H3')).toBeInTheDocument();
    expect(screen.getByText('Traffic Factor')).toBeInTheDocument();
    expect(screen.getByText('Populacja')).toBeInTheDocument();
    expect(screen.getByText('Generacje')).toBeInTheDocument();
  });

  it('calls onGenerateH3 when button clicked', () => {
    const onGen = vi.fn();
    render(
      <Sidebar
        params={defaultParams}
        onChange={() => {}}
        onGenerateH3={onGen}
        onRunSim={() => {}}
        loading={false}
      />
    );
    fireEvent.click(screen.getByText('Generuj Siatkę H3'));
    expect(onGen).toHaveBeenCalledTimes(1);
  });

  it('disables simulation button when loading', () => {
    render(
      <Sidebar
        params={defaultParams}
        onChange={() => {}}
        onGenerateH3={() => {}}
        onRunSim={() => {}}
        loading={true}
      />
    );
    // When loading, the stop button is shown instead of run button
    expect(screen.getByText('Zatrzymaj')).toBeInTheDocument();
  });

  it('shows "Uruchom Symulację" when not loading', () => {
    render(
      <Sidebar
        params={defaultParams}
        onChange={() => {}}
        onGenerateH3={() => {}}
        onRunSim={() => {}}
        loading={false}
      />
    );
    expect(screen.getByText('Uruchom Symulację')).toBeInTheDocument();
  });
});
