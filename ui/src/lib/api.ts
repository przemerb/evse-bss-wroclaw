/// <reference types="vite/client" />
/**
 * Bazowy URL API backendu.
 *
 * W dev: http://localhost:8000 (domyślnie).
 * W produkcji: ustawić VITE_API_URL w .env lub zmiennych środowiskowych.
 *
 * Użycie: import { API_BASE } from '../lib/api';
 */
export const API_BASE = import.meta.env.VITE_API_URL || 'http://localhost:8000';
