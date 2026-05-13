"""
Smoke test API — wymaga działającego serwera na localhost:8000.

Użycie:
    python scripts/smoke_api.py

NIE jest to test pytest — to skrypt do ręcznego sprawdzenia czy API odpowiada.
"""

import requests
import sys


def main():
    base = "http://localhost:8000"

    print("=== Smoke Test API ===")

    # Health
    try:
        res = requests.get(f"{base}/api/health", timeout=5)
        print(f"[OK] /api/health → {res.status_code}: {res.json()}")
    except requests.ConnectionError:
        print("[FAIL] Nie można połączyć się z API. Uruchom: ./start-api.sh")
        sys.exit(1)

    # Defaults
    res = requests.get(f"{base}/api/defaults", timeout=5)
    print(f"[OK] /api/defaults → {res.status_code}")

    # Grid
    res = requests.get(f"{base}/api/grid", timeout=5)
    print(f"[{'OK' if 'hexagons' in res.json() else 'WARN'}] /api/grid → {res.status_code}")

    # Simulate (minimal)
    res = requests.post(
        f"{base}/api/simulate",
        json={"dailyDemand": 500, "popSize": 6, "nGen": 3, "maxStations": 5},
        timeout=120,
    )
    body = res.json()
    if "error" in body:
        print(f"[WARN] /api/simulate → error: {body['error']}")
    else:
        n = body.get("metrics", {}).get("total_stations", "?")
        print(f"[OK] /api/simulate → {n} stacji")

    print("=== Done ===")


if __name__ == "__main__":
    main()
