# Plánování služeb lékařů – dokumentace

| | |
|---|---|
| Autor | Stefan Gligorić |
| Kontakt | gligoric@spsejecna.cz |
| Škola | SPŠE Ječná |
| Datum | 1. 1. 2027 |
| Druh práce | školní projekt |

## 1. Požadavky

**Funkční**

- F1: zadat nemocnici, lékaře, kvalifikace a pravidla bez zásahu do kódu
- F2: najít všechny rozpisy (BEZ OMEZENI), nejvýše N rozpisů (LIMIT), nebo hledat nejvýše X sekund (TIMEOUT)
- F3: spustit, sledovat, pozastavit, obnovit, restartovat a ukončit výpočet kdykoli za běhu
- F4: zobrazit rozpisy srozumitelně pro lékaře a uložit je
- F5: zaznamenat činnost procesů tak, aby záznam přežil pád systému
- F6 (navíc): jinou metodou spočítat přesný počet rozpisů a ověřit úplnost hledání
- F7 (navíc): když rozpis neexistuje, vypsat pravidla, která to způsobují

**Nefunkční:** skutečný paralelismus na více jádrech, spuštění bez IDE, bez knihoven třetích stran, okno reaguje i během výpočtu.

```mermaid
flowchart LR
  U((Plánovač služeb)) --> A[Upravit zadání]
  U --> B[Spustit a restartovat výpočet]
  U --> C[Pozastavit a obnovit]
  U --> D[Sledovat stav procesů]
  U --> E[Prohlížet rozpisy]
  U --> F[Zjistit, proč rozpis neexistuje]
```

## 2. Architektura

| Soubor | Úkol |
|---|---|
| `src/main.py` | okno (tkinter), jen zobrazuje a předává pokyny |
| `src/engine.py` | třída `Run` = jeden výpočet: procesy, režimy, pauza, ukládání, záznam |
| `src/solver.py` | hledání, dělení práce, výpočetní procesy, přesný počet |
| `src/model.py` | kontrola konfigurace a převod pravidel na model |
| `test/test_planovac.py` | automatické testy |

```mermaid
flowchart TB
  M[main.py okno] --> E[engine.py Run]
  E --> O[model.py]
  E -->|fronta tasks| W1[pracovník 0]
  E -->|fronta tasks| W2[pracovník n]
  E --> A[kontrolní proces A]
  W1 -->|fronta results| E
  W2 -->|fronta results| E
  A -->|fronta results| E
  E --> S[(rozpisy.csv, zaznam.csv)]
```

Použité vzory: **producent–konzument** (fronta úkolů a výsledků) a **pool pracovníků**.

### Model

Každé závazné pravidlo se převede na jednu ze dvou věcí:

- **povolené týmy** pro konkrétní službu (kolik lidí, kvalifikace, zákazy, kdo s kým),
- **limit**: lékař smí mít v dané množině služeb nejméně *lo* a nejvýše *hi* služeb.

Například „po noční nesmí denní“ je limit nejvýše 1 na dvojici {noční dne d, denní dne d+1}.

### Hledání

Backtracking obsazuje služby od té s nejméně možnými týmy. Větev se opustí, když některý limit překročí maximum, nebo už nejde stihnout minimum.

### Dělení práce

`split` vytvoří různé začátky rozpisu, asi 50 na proces. Každý začátek je samostatná větev stromu, takže se větve nepřekrývají a žádný rozpis se nepočítá dvakrát. Procesy si úkoly berou z fronty samy, rychlejší jich tak zvládne víc.

### Synchronizace

| Prostředek | K čemu | Proč |
|---|---|---|
| `Queue` tasks | rozdání úkolů | každý úkol dostane právě jeden proces |
| `Queue` results, nejvýše 100 zpráv | výsledky a události | plná fronta procesy přibrzdí, paměť se nezaplní |
| `Event` run | pauza | jeden signál pro všechny, čekání nezatěžuje procesor |
| `Array` stats bez zámku | počty kroků a nálezů | do každé buňky píše jediný proces, zámek není potřeba |

Do souborů zapisuje jen hlavní proces, proto ani tam není potřeba zámek. Procesy na sebe navzájem nečekají a žádný nedrží jeden prostředek při čekání na druhý.

## 3. Běh aplikace

```mermaid
sequenceDiagram
  actor U as Uživatel
  participant M as Okno
  participant R as Run
  participant W as Pracovníci
  participant A as Kontrola
  U->>M: Start
  M->>R: konfigurace
  R->>R: build, split
  R->>W: úkoly do fronty
  R->>A: konfigurace
  loop každých 200 ms
    M->>R: poll
    W-->>R: rozpisy, zacatek, hotovo
    A-->>R: přesný počet, příčiny
  end
  R->>W: terminate
  M-->>U: výsledek
```

```mermaid
stateDiagram-v2
  [*] --> BEZI: Start
  BEZI --> POZASTAVENO: Pauza
  POZASTAVENO --> BEZI: Pokračovat
  BEZI --> KONEC: hotovo, limit nebo čas
  BEZI --> CHYBA: pád procesu
  POZASTAVENO --> KONEC: Restart nebo Ukončit
  KONEC --> BEZI: Restart
```

Čas režimu TIMEOUT se během pauzy nepočítá.

## 4. Konfigurace (vstupní formát)

Soubor JSON v kódování UTF-8.

| Položka | Povinná | Význam |
|---|---|---|
| `rezim` | ano | `BEZ OMEZENI`, `LIMIT`, `TIMEOUT` |
| `hodnota` | pro LIMIT a TIMEOUT | počet rozpisů, nebo sekundy |
| `procesy` | ano | počet výpočetních procesů, alespoň 1 |
| `max_ulozenych` | ne, 1000 | kolik rozpisů uložit v režimech BEZ OMEZENI a TIMEOUT; počítají se všechny |
| `seed` | ne, 1 | jiné číslo = jiné pořadí nalezených rozpisů |
| `pocet_dni` | ano | délka období |
| `prvni_den` | ano | `Po`, `Út`, `St`, `Čt`, `Pá`, `So`, `Ne` |
| `smeny` | ano | například `["D", "N"]` |
| `lekari` | ano | jméno: seznam kvalifikací |
| `pravidla` | ano | seznam pravidel |

Společné nepovinné položky pravidel. Co chybí, platí pro všechny:

- `veta`: původní znění, vypisuje se při hledání příčiny
- `lekari`: jména nebo kvalifikace
- `dny`: `"Po"`, `"So-Ne"`, číslo dne `8`, rozsah `"8-14"`; `krome` stejným způsobem dny vyjímá
- `smeny`: na které směny se pravidlo vztahuje

| `typ` | Další položky | Význam |
|---|---|---|
| `tym` | `min`, `max` | kolik lékařů z `lekari` je na každé vybrané službě; `max: 0` = nikdo z nich |
| `pocet` | `min`, `max`, `za` (`den`, `tyden`, `obdobi`; výchozí `obdobi`) | kolik služeb má každý z `lekari` |
| `navaznost` | `po`, `nesmi` | po směně `po` nesmí mít druhý den směnu `nesmi` |
| `max_v_rade` | `max` | nejvýše kolik dnů za sebou smí sloužit |
| `jen_s` | `s` | slouží jen tehdy, když je s ním někdo z `s` |
| `preference` | – | nezávazné přání; jen řadí uložené rozpisy |

U `tym` a `pocet` musí být aspoň jedno z `min` a `max`. Týden je kalendářní, od pondělí do neděle.

## 5. Výstupní formát

CSV oddělené středníkem, UTF-8 s BOM (otevře ho Excel). Složka `vystupy/datum_čas_PID`.

- `rozpisy.csv`: rozpis; body; den; den v týdnu; směna; lékaři
- `zaznam.csv`: čas; proces; událost; detail

Každý řádek záznamu se hned vynutí na disk (`fsync`). Pokud chybí poslední řádek KONEC nebo CHYBA, běh byl násilně přerušen a ze záznamu je vidět, který proces na čem pracoval.

## 6. Instalace a spuštění

Viz [README](../README.md).

## 7. Chybové stavy

| Situace | Chování |
|---|---|
| chyba v JSON | okno s číslem řádku a sloupce |
| překlep ve jménu, dni, směně nebo klíči | výpočet se nespustí, vypíše se neznámá hodnota |
| chybí povinná položka | vypíše se její název |
| příliš mnoho týmů pro jednu službu (nad 200 000) | výzva k omezení počtu lékařů na službě |
| pravidla si odporují | „žádný přípustný rozpis neexistuje“ a seznam příčin |
| pád výpočetního procesu | stav CHYBA, výsledek označen jako neúplný |
| zánik hlavního programu | výpočetní procesy to zjistí při nejbližší kontrole a ukončí se |
| dva spuštěné programy | nevadí, každý má vlastní procesy i složku, jen se dělí o výkon |

## 8. Testování

`python test/test_planovac.py`

| Test | Ověřuje |
|---|---|
| 150 náhodných zadání proti hrubé síle | stejné rozpisy, žádný navíc, chybějící ani dvakrát; stejný přesný počet |
| VO1 | přesně 4 rozpisy |
| překlepy | každý se ohlásí |
| VU3, LIMIT 10 | přesně 10 různých platných rozpisů |
| O4V | jeden platný rozpis na 4 týdny |
| R5X | 0 rozpisů a správná příčina |
| TIMEOUT | skončí včas |
| pauza | počitadla procesů stojí, po obnovení rostou |

Všech 9 testů prošlo (Python 3.12 a 3.13, Linux). Hrubá síla v testu vyhodnocuje pravidla jiným kódem než aplikace.

| Zadání | Výsledek |
|---|---|
| VO1 | 4 rozpisy |
| VT2 | 4 066 278 rozpisů; hledání i kontrolní metoda se shodují |
| VU3 | 10 nalezeno, celkem jich existuje 32 563 086 696 000 |
| O4V | 1 nalezen, celkový počet je na přesné spočítání příliš velký |
| R5X | neexistuje; v pátek jsou k dispozici dva lékaři, potřeba jsou čtyři |

Požadavky F1 až F7 jsou splněny.

## 9. Omezení, známé problémy a verze

- Hledání nezaručuje nejlepší rozpis podle přání, jen seřadí uložené rozpisy.
- Pravidla typu „když slouží A, musí druhý den B“ zatím zapsat nejdou.
- Přesný počet se u velkých zadání nezjistí (omezení paměti).
- Přerušený výpočet po restartu počítače nepokračuje, začíná znovu.
- Aplikace neposuzuje, zda je rozpis etický. Ukazuje však počet služeb a nejdelší řadu dnů každého lékaře.

| Verze | Změny |
|---|---|
| 1.0 | první verze |

## 10. Závislosti, právní a licenční informace

Python (licence PSF) a jeho standardní knihovna včetně tkinter. Žádné knihovny třetích stran, externí služby, databáze ani síťová komunikace. Fronty a sdílená paměť fungují jen uvnitř jednoho počítače.

Projekt je školní dílo autora. Při návrhu, psaní kódu a dokumentace byl použit nástroj AI (Claude). Pravidla plánování jsou modelová, aplikace není určena pro skutečný provoz nemocnice. Zadání neobsahují údaje skutečných osob.
