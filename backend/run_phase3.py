"""
Uruchomienie demonstracyjne modelu agentowego (Faza 3).
"""

import logging
import sys
import time

from backend.abm.model import EVSEBSSModel
from backend.geo.h3_grid import load_h3_grid

# Konfiguracja logowania
logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s │ %(name)-28s │ %(levelname)-5s │ %(message)s",
    datefmt="%H:%M:%S",
    handlers=[logging.StreamHandler(sys.stdout)],
)
logger = logging.getLogger("phase3")

def main():
    logger.info("=" * 60)
    logger.info("FAZA 3: Model Agentowy (Mesa) — DEMO")
    logger.info("=" * 60)
    
    # 1. Załadowanie siatki H3
    hex_df = load_h3_grid()
    if hex_df is None:
        logger.error("Brak siatki H3! Uruchom najpierw run_phase1.py")
        sys.exit(1)
        
    # 2. Przykładowa konfiguracja stacji
    # Wybieramy kilka najbardziej zaludnionych heksagonów
    top_hex = hex_df.sort_values(by="population", ascending=False).head(10)
    hex_list = top_hex["h3_index"].tolist()
    
    station_configs = []
    # 5 stacji EVSE
    for i in range(5):
        station_configs.append({
            "h3_index": hex_list[i],
            "type": "EVSE",
            "slots": 4
        })
    # 5 stacji BSS
    for i in range(5, 10):
        station_configs.append({
            "h3_index": hex_list[i],
            "type": "BSS",
            "slots": 4,
            "batteries": 13
        })
        
    logger.info("Konfiguracja stacji: 5x EVSE (4 stanowiska), 5x BSS (4 stanowiska)")
    
    # 3. Uruchomienie modelu
    model = EVSEBSSModel(
        hex_df=hex_df,
        station_configs=station_configs,
        daily_demand_total=5000,  # 5000 aut ładujących się w mieście dziennie
        peak_hour=16.0
    )
    
    logger.info("Rozpoczęcie symulacji...")
    t0 = time.time()
    
    while model.running and model.current_minute < 300: # max 300 minut = 5 godzin symulacji
        model.step()
        if model.current_minute % 30 == 0:
            logger.info(f"  [Minuta {model.current_minute}] "
                        f"Aktywnych agentów: {len(model.abm_agents) - len(model.stations)}")
            
    t1 = time.time()
    logger.info(f"Zakończono w {t1 - t0:.2f} s.")

if __name__ == "__main__":
    main()
