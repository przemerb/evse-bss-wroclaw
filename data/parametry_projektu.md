# Słownik Parametrów Projektu: Hybrydowy Ekosystem EVSE & BSS

Ten plik służy jako centralne miejsce przechowywania stałych, kosztów i parametrów technicznych niezbędnych do zasilenia modelu analitycznego (Teoria Kolejek) oraz symulacji agentowej (ABM).

## 1. Koszty Infrastruktury (CAPEX)

| Parametr | Opis | Wartość | Jednostka |
| :--- | :--- | :--- | :--- |
| **Koszt EVSE (DC)** | Budowa stanowiska ładowania | ok. **100 000** (stacja 70 kW) / **5 000** (moduł 100 USD/kW) | CHF / USD |
| **Koszt Stacji BSS** | Budowa stacji wymiany (standard NIO) | ok. **322 800** (instalacja) do **14,8 mln** (duże stacje) | EUR |
| **Koszt Baterii BSS** | Koszt 1 zapasowej baterii (bufor) | **200 – 600** (średnio ok. **300**) | USD lub EUR / kWh |
| **Zysk ze współdzielenia** | Wspólne przyłącze EVSE+BSS | **14% – 26%** (oszczędność energii i mocy szczytowej) | % kosztów całk. |

## 2. Koszty Operacyjne (OPEX) i Sieciowe

### Cenniki Energii Time-of-Use (ToU)
*Wartości referencyjne z badań (brak specyficznych danych dla Wrocławia w źródłach):*

- **Szczyt (Drogie godziny):** ok. **0,11 USD/kWh** (komercyjna) lub **0,10 EUR/kWh**
- **Dolina (Tanie godziny):** ok. **0,13 USD/kWh** (domowa - *uwaga: warto zweryfikować relację stawek*)
- **Rekomendacja:** Do symulacji we Wrocławiu warto przyjąć realne stawki Tauron (ok. 0,40 PLN noc / 1,00 PLN dzień z dystrybucją).

### Degradacja i Arbitraż
- **Koszt degradacji baterii (V2G/B2G):** od **0,0023** do **0,0045** EUR/kWh.
- **Koszt arbitrażu (cyklowanie):** ok. **30,23** EUR/MWh (czyli **0,03** EUR/kWh).

## 3. Parametry Agentów (Osoby Prywatne)

### Value of Time (VoT)
*Na podstawie Inicjatywy JASPERS / CUPT (ceny 2015 r.):*

- **Dojazdy do pracy (Commuting):** **0,53** PLN/min (31,96 PLN/h)
- **Inne podróże prywatne:** **0,45** PLN/min (26,82 PLN/h)

### Specyfikacja Techniczna Pojazdów
- **Średnia pojemność baterii:** **57** kWh (np. Tesla M3, Renault ZOE, VW ID.3) do **100** kWh (SUV).
- **Średnie zużycie energii:** Przyjmuje się ok. **15 – 20 kWh / 100 km** dla cyklu miejskiego (dane uzupełniające).
- **Minimalny zapas energii (SoC min):** **20% – 30%** (moment rozpoczęcia poszukiwania stacji).
- **Optymalny zakres SoC:** **20% – 80%** (zarządzanie żywotnością przez systemy BSS).
