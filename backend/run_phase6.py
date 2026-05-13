"""
Uruchomienie Fazy 6: Ewaluacja i Analiza Wrażliwości.
"""

import logging
import sys
import os

from backend.geo.h3_grid import load_h3_grid
from backend.analytics.sensitivity import SensitivityAnalyzer

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s │ %(name)-28s │ %(levelname)-5s │ %(message)s",
    datefmt="%H:%M:%S",
    handlers=[logging.StreamHandler(sys.stdout)],
)
logger = logging.getLogger("phase6")

def main():
    logger.info("=" * 60)
    logger.info("FAZA 6: Analiza Wrażliwości i Ewaluacja Modelu")
    logger.info("=" * 60)
    
    hex_df = load_h3_grid()
    if hex_df is None:
        logger.error("Brak siatki H3!")
        sys.exit(1)
        
    analyzer = SensitivityAnalyzer(hex_df)
    logger.info("Rozpoczęcie analizy dla różnych scenariuszy (może potrwać kilka minut)...")
    
    results_df = analyzer.run_all()
    
    # Podsumowanie i statystyki
    logger.info("\n--- Wyniki Analizy Wrażliwości ---")
    summary = results_df.groupby("scenario").agg(
        min_capex=("capex_mln", "min"),
        avg_cost=("cost_pln", "mean"),
        avg_stations=("num_stations", "mean")
    )
    
    print("\n" + summary.to_string())
    
    # Zapis raportu do CSV
    report_path = os.path.join(os.path.dirname(__file__), "..", "data", "sensitivity_report.csv")
    results_df.to_csv(report_path, index=False)
    logger.info(f"\nPełny raport zapisany do: {report_path}")
    logger.info("Faza 6 zakończona sukcesem.")

if __name__ == "__main__":
    main()
