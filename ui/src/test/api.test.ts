import { describe, it, expect } from 'vitest';
import { API_BASE } from '../lib/api';

describe('API_BASE', () => {
  it('defaults to localhost:8000 when env not set', () => {
    // In test environment VITE_API_URL is not set
    expect(API_BASE).toBe('http://localhost:8000');
  });

  it('is a valid URL string', () => {
    expect(API_BASE).toMatch(/^https?:\/\//);
  });
});
