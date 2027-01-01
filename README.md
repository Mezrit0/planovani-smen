# Plánování služeb lékařů

Aplikace hledá přípustné rozpisy denních a nočních služeb podle zadaných pravidel. Počítá paralelně ve více procesech. Školní projekt.

- **Škola:** SPŠE Ječná
- **Jméno:** Stefan Gligorić
- **Kontakt:** gligoric@spsejecna.cz

Při návrhu, psaní kódu a dokumentace byl použit nástroj AI (Claude).

## Spuštění

Je potřeba Python 3.9 nebo novější. Žádné další knihovny se neinstalují.

- Windows: dvojklik na `spustit.bat`
- příkazová řádka: `python src/main.py`
- testy: `python test/test_planovac.py`

## Použití

1. **Otevřít zadání** načte soubor ze složky `config`, nebo upravte text vlevo. **Vložit pravidlo** vloží vzor na místo kurzoru.
2. **Start** spustí výpočet podle textu v editoru. Sám od sebe se výpočet nikdy nespustí.
3. **Pauza** a **Pokračovat** výpočet zastaví a obnoví. **Restart** začne znovu, a to už se změněným zadáním.
4. **Ukončit** okamžitě ukončí aplikaci i všechny procesy.
5. Šipkami ◀ ▶ se prochází nalezené rozpisy.

Každý běh má svou složku ve `vystupy`: `rozpisy.csv` (výsledky pro Excel) a `zaznam.csv` (činnost procesů).

Popis konfigurace, architektury a testů je v [doc/dokumentace.md](doc/dokumentace.md).
