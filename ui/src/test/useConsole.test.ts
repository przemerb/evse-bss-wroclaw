import { renderHook, act } from '@testing-library/react';
import { describe, it, expect } from 'vitest';
import { useConsole } from '../hooks/useConsole';

describe('useConsole', () => {
  it('starts with empty logs', () => {
    const { result } = renderHook(() => useConsole());
    expect(result.current.logs).toHaveLength(0);
  });

  it('adds a log entry', () => {
    const { result } = renderHook(() => useConsole());
    act(() => {
      result.current.log('info', 'Hello');
    });
    expect(result.current.logs).toHaveLength(1);
    expect(result.current.logs[0].message).toBe('Hello');
    expect(result.current.logs[0].level).toBe('info');
  });

  it('supports all log levels', () => {
    const { result } = renderHook(() => useConsole());
    const levels = ['info', 'success', 'warn', 'error', 'data'] as const;
    act(() => {
      levels.forEach(l => result.current.log(l, `msg-${l}`));
    });
    expect(result.current.logs).toHaveLength(5);
    levels.forEach((l, i) => {
      expect(result.current.logs[i].level).toBe(l);
    });
  });

  it('clear resets logs and adds info message', () => {
    const { result } = renderHook(() => useConsole());
    act(() => {
      result.current.log('info', 'A');
      result.current.log('error', 'B');
    });
    expect(result.current.logs).toHaveLength(2);
    act(() => {
      result.current.clear();
    });
    // After clear: only the "Konsola wyczyszczona." message
    expect(result.current.logs).toHaveLength(1);
    expect(result.current.logs[0].message).toContain('wyczyszczona');
  });

  it('log entries have incrementing ids', () => {
    const { result } = renderHook(() => useConsole());
    act(() => {
      result.current.log('info', 'A');
      result.current.log('info', 'B');
    });
    expect(result.current.logs[1].id).toBeGreaterThan(result.current.logs[0].id);
  });

  it('log entries have time string', () => {
    const { result } = renderHook(() => useConsole());
    act(() => {
      result.current.log('info', 'test');
    });
    // Format: HH:MM
    expect(result.current.logs[0].time).toMatch(/^\d{2}:\d{2}$/);
  });
});
