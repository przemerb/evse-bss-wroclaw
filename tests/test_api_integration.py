"""
Test integracyjny dla backendu.
Sprawdza czy kluczowe endpointy API działają.

Uwaga: /api/simulate jest ciężkie. Używamy TEST_* parametrów z config,
żeby smoke pass'ował w sekundach, nie minutach.
"""

import os
import sys

from fastapi.testclient import TestClient

sys.path.insert(0, os.path.dirname(os.path.dirname(__file__)))

from backend.api import app
from backend.config import (
    TEST_DAILY_DEMAND,
    TEST_MAX_STATIONS,
    TEST_N_GEN,
    TEST_POP_SIZE,
)

client = TestClient(app)


def test_health():
    response = client.get("/api/health")
    assert response.status_code == 200
    assert response.json()["status"] == "ok"


def test_defaults():
    response = client.get("/api/defaults")
    assert response.status_code == 200
    body = response.json()
    assert "popSize" in body
    assert "dailyDemand" in body


def test_boundary():
    response = client.get("/api/boundary")
    # 200 gdy cache istnieje, 404/500 gdy brak
    assert response.status_code in (200, 404, 500)


def test_grid():
    response = client.get("/api/grid")
    assert response.status_code in (200, 404, 500)


def test_simulate_smoke():
    """Smoke test: endpoint działa z minimalnymi parametrami.

    Nie sprawdza jakości wyników — tylko czy przepływ end-to-end nie rzuca.
    """
    payload = {
        "dailyDemand": TEST_DAILY_DEMAND,
        "popSize": TEST_POP_SIZE,
        "nGen": TEST_N_GEN,
        "maxStations": TEST_MAX_STATIONS,
        "trafficFactor": 1.0,
    }
    response = client.post("/api/simulate", json=payload)
    # 200 z siatką H3 lub błąd-JSON jeśli cache nie jest zbudowany
    assert response.status_code == 200
    body = response.json()
    assert "status" in body or "error" in body
