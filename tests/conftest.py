"""
Konfiguracja pytest dla całego workspace.

Część plików w tym katalogu to historyczne skrypty eksploracyjne, nie testy
pytest (np. `test_api.py` wykonuje zapytanie HTTP na działający serwer,
`test_fastapi.py` wywołuje pełny NSGA-II przy imporcie). Pytest próbuje je
zaimportować podczas collectu i przez to cały suite się wywala albo trwa
w nieskończoność.

Trzymamy je w repo (AGENTS.md o tym mówi), ale wyłączamy z dyskusji pytesta.
"""

# Skrypty eksploracyjne ignorowane przez pytest — kod module-level wykonuje
# kosztowne operacje albo wymaga działającego serwera.
collect_ignore_glob = [
    "test_fastapi.py",
    "test_h3_buffer.py",
    "test_join.py",
    "test_poly.py",
]
