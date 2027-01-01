"""Prevod konfigurace (JSON) na model, se kterym umi pracovat vyhledavani.

Hlavni myslenka: vsechna zavazna pravidla prevedeme jen na dve veci:
  1) povolene tymy - pro kazdou sluzbu seznam skupin lekaru, ktere ji smi slouzit
  2) limity        - "lekar X smi mit v techto sluzbach nejmene LOW a nejvyse HIGH sluzeb"

Diky tomu vyhledavani (solver.py) nemusi znat jednotlive typy pravidel.

Sluzba (slot) je vsude dvojice (cislo dne, smena), napriklad (1, "N").
"""
import random
from itertools import combinations, product

WEEK = ["Po", "Út", "St", "Čt", "Pá", "So", "Ne"]
MODES = ["BEZ OMEZENI", "LIMIT", "TIMEOUT"]
PERIODS = ["den", "tyden", "obdobi"]
MAX_TEAMS = 200_000  # pojistka, aby se nezaplnila pamet

# polozky, ktere muze mit kazde pravidlo
COMMON_KEYS = {"veta", "typ", "lekari", "dny", "krome", "smeny"}
# polozky navic podle typu pravidla
RULE_KEYS = {
    "tym": {"min", "max"},
    "pocet": {"min", "max", "za"},
    "navaznost": {"po", "nesmi"},
    "max_v_rade": {"max"},
    "jen_s": {"s"},
    "preference": set(),
}


class Rule:
    """Jedno pravidlo po kontrole a s doplnenymi vychozimi hodnotami."""

    def __init__(self, raw, cfg):
        check([raw["typ"]], RULE_KEYS, "Typ pravidla")
        check(raw, COMMON_KEYS | RULE_KEYS[raw["typ"]], f"Pravidlo {raw}")
        if raw["typ"] in ("tym", "pocet") and "min" not in raw and "max" not in raw:
            raise ValueError(f"Pravidlo {raw}: chybí min nebo max")

        # druhy parametr u get je vychozi hodnota: co neni uvedeno, plati pro vsechny
        self.raw = raw
        self.type = raw["typ"]
        self.doctors = pick_doctors(raw.get("lekari", list(cfg["lekari"])), cfg)
        self.days = pick_days(raw.get("dny", ["Po-Ne"]), cfg) - pick_days(raw.get("krome", []), cfg)
        self.shifts = raw.get("smeny", cfg["smeny"])
        self.low = raw.get("min", 0)
        self.high = raw.get("max", float("inf"))  # inf = nekonecno, tedy bez omezeni
        check(self.shifts, cfg["smeny"], "Směny")


class Model:
    """Hotova data pro vyhledavani. Seznamy jsou indexovane pozici sluzby v seznamu slots."""

    def __init__(self, slots, rules):
        self.slots = slots                                # poradi, ve kterem se sluzby obsazuji
        self.moves = []                                   # moves[pozice] = {tym: cisla limitu}
        self.lows = []                                    # lows[cislo limitu] = minimum
        self.highs = []                                   # highs[cislo limitu] = maximum
        self.needs = [[] for _ in slots]                  # kontrola minim, viz add_needs
        self.still_open = [[] for _ in slots]             # rozpracovane limity, viz add_needs
        self.preferences = [r for r in rules if r.type == "preference"]


def check(items, allowed, what):
    """Preklep musi skoncit chybou. Kdyby se pravidlo tise ignorovalo, rozpis by byl spatne."""
    for item in items:
        if item not in allowed:
            raise ValueError(f"{what}: neznámá hodnota {item}")


def pick_doctors(items, cfg):
    """Vrati mnozinu jmen. Polozka je jmeno lekare, nebo kvalifikace (= vsichni, kdo ji maji)."""
    known = set(cfg["lekari"])
    for skills in cfg["lekari"].values():
        known.update(skills)
    check(items, known, "Lékaři")

    chosen = set()
    for name, skills in cfg["lekari"].items():
        if name in items or any(skill in items for skill in skills):
            chosen.add(name)
    return chosen


def pick_days(items, cfg):
    """Vrati mnozinu cisel dnu. Polozka muze byt "Po", "Po-Pá", 8 nebo "8-14"."""
    count = cfg["pocet_dni"]
    chosen = set()
    for item in items:
        # partition rozdeli text podle pomlcky: "8-14" -> "8", "-", "14"
        start, _, end = str(item).partition("-")
        if end == "":
            end = start  # jeden den je rozsah od-do sama sebe
        if start in WEEK and end in WEEK:
            # pocitame od dne start; modulo 7 zaridi, ze funguje i rozsah pres nedeli ("So-Po")
            length = (WEEK.index(end) - WEEK.index(start)) % 7
            for day in range(1, count + 1):
                if (weekday(day, cfg) - WEEK.index(start)) % 7 <= length:
                    chosen.add(day)
        elif start.isdigit() and end.isdigit() and 1 <= int(start) <= int(end) <= count:
            chosen.update(range(int(start), int(end) + 1))
        else:
            raise ValueError(f"Dny: neznámá hodnota {item}")
    return chosen


def weekday(day, cfg):
    """Cislo dne v tydnu: 0 = pondeli ... 6 = nedele. Dny rozpisu se cisluji od 1."""
    return (day - 1 + WEEK.index(cfg["prvni_den"])) % 7


def is_team_ok(team, team_rules, with_rules, cfg):
    """Zkontroluje jeden tym podle pravidel typu "tym" a "jen_s"."""
    members = set(team)
    for rule in team_rules:
        # & je prunik mnozin: kolik clenu tymu patri do skupiny z pravidla
        if not rule.low <= len(members & rule.doctors) <= rule.high:
            return False
    for rule in with_rules:
        partners = pick_doctors(rule.raw["s"], cfg)
        for doctor in members & rule.doctors:
            # lekar nemuze byt partnerem sam sobe, proto ho z partneru odebereme
            if not members & (partners - {doctor}):
                return False
    return True


def allowed_teams(slot, rules, cfg):
    """Vsechny skupiny lekaru, ktere smi slouzit sluzbu slot."""
    day, shift = slot
    active = [r for r in rules if day in r.days and shift in r.shifts]
    team_rules = [r for r in active if r.type == "tym"]
    with_rules = [r for r in active if r.type == "jen_s"]

    # zrychleni 1: lekare se zakazem (max 0) vubec nezkousime
    free = set(cfg["lekari"])
    for rule in team_rules:
        if rule.high == 0:
            free -= rule.doctors

    # zrychleni 2: pravidla pro vsechny lekare rovnou urcuji velikost tymu
    smallest, largest = 0, len(free)
    for rule in team_rules:
        if rule.doctors == set(cfg["lekari"]):
            smallest = max(smallest, rule.low)
            largest = min(largest, rule.high)

    teams = []
    # sorted: mnozina nema pevne poradi, bez razeni by kazde spusteni davalo jine vysledky
    for size in range(smallest, largest + 1):
        for team in combinations(sorted(free), size):
            if is_team_ok(team, team_rules, with_rules, cfg):
                teams.append(team)
                if len(teams) > MAX_TEAMS:
                    raise ValueError("Příliš mnoho možných týmů, omezte počet lékařů na službě.")
    return teams


def rule_limits(rule, cfg):
    """Prevede pravidlo na seznam limitu (seznam sluzeb, minimum, maximum).

    Kazdy limit pak plati zvlast pro kazdeho lekare z pravidla.
    """
    limits = []

    if rule.type == "pocet":
        # sluzby rozdelime do skupin podle obdobi: kazdy den / kazdy tyden / vse dohromady
        period = rule.raw.get("za", "obdobi")
        check([period], PERIODS, "Období")
        groups = {}
        for day in sorted(rule.days):
            if period == "den":
                key = day
            elif period == "tyden":
                key = (day - 1 + WEEK.index(cfg["prvni_den"])) // 7  # poradi kalendarniho tydne
            else:
                key = 0
            for shift in rule.shifts:
                groups.setdefault(key, []).append((day, shift))
        for slots in groups.values():
            limits.append((slots, rule.low, rule.high))

    elif rule.type == "navaznost":
        # "po nocni nesmi denni" = z dvojice (dnes N, zitra D) smi mit nejvyse jednu sluzbu
        check([rule.raw["po"], rule.raw["nesmi"]], cfg["smeny"], "Směny")
        for day in rule.days:
            pair = [(day, rule.raw["po"]), (day + 1, rule.raw["nesmi"])]
            limits.append((pair, 0, 1))

    elif rule.type == "max_v_rade":
        # "nejvyse 3 dny v rade" = v zadnych 4 dnech po sobe nesmi slouzit kazdy den.
        # Nevime, kterou smenu ktery den slouzi, proto product projde vsechny kombinace
        # smen (DDDD, DDDN, DDND...) a kazda z nich dostane limit nejvyse 3.
        for start in rule.days:
            window = list(range(start, start + rule.high + 1))
            if set(window) <= rule.days:  # <= u mnozin znamena "je podmnozinou"
                for shifts in product(rule.shifts, repeat=len(window)):
                    limits.append((list(zip(window, shifts)), 0, rule.high))

    return limits


def add_limits(model, rules, can_work, cfg):
    """Ocisluje limity a vrati slovnik touch[(sluzba, lekar)] = cisla limitu, kterych se tyka.

    Druha navratova hodnota je False, kdyz nektere minimum nejde splnit nikdy.
    """
    touch, possible = {}, True
    for rule in rules:
        for slots, low, high in rule_limits(rule, cfg):
            for doctor in rule.doctors:
                # jen sluzby, ktere existuji a na ktere lekar vubec smi
                usable = [s for s in slots if s in can_work and doctor in can_work[s]]
                if len(usable) < low:
                    possible = False
                if low == 0 and len(usable) <= high:
                    continue  # tento limit nejde porusit, nema smysl ho hlidat
                number = len(model.lows)
                model.lows.append(low)
                model.highs.append(high)
                for slot in usable:
                    touch.setdefault((slot, doctor), []).append(number)
    return touch, possible


def add_needs(model):
    """Pripravi dve pomucky, aby se pri hledani nemuselo nic slozite pocitat."""
    # positions[limit] = na kterych pozicich (v jakem poradi) se limit muze zvysit
    positions = {}
    for pos, teams in enumerate(model.moves):
        numbers = set()
        for limits in teams.values():
            numbers.update(limits)
        for i in numbers:
            positions.setdefault(i, []).append(pos)

    for i, places in positions.items():
        # needs: David musi mit alespon 2 sluzby. Kdyz po teto pozici zbyva uz jen 1 prilezitost,
        # musi mit v tuto chvili aspon 2 - 1 = 1 sluzbu, jinak nema cenu pokracovat.
        for index, pos in enumerate(places):
            remaining = len(places) - index - 1
            minimum_now = model.lows[i] - remaining
            if minimum_now > 0:
                model.needs[pos].append((i, minimum_now))
        # still_open: limit uz zacal, ale jeste neskoncil. Jen na techto limitech zavisi,
        # jak pujde dokoncit zbytek rozpisu (pouziva funkce count v solver.py).
        for pos in range(places[0] + 1, places[-1] + 1):
            model.still_open[pos].append(i)


def build(cfg, hardest_first=True):
    """Z konfigurace sestavi cely model."""
    check([cfg["rezim"]], MODES, "Režim")
    if cfg["procesy"] < 1 or cfg["pocet_dni"] < 1:
        raise ValueError("procesy a pocet_dni musí být kladné.")
    if cfg["rezim"] != "BEZ OMEZENI" and cfg["hodnota"] <= 0:
        raise ValueError("hodnota musí být kladná.")

    rules = [Rule(raw, cfg) for raw in cfg["pravidla"]]
    slots = [(day, shift) for day in range(1, cfg["pocet_dni"] + 1) for shift in cfg["smeny"]]
    teams = {slot: allowed_teams(slot, rules, cfg) for slot in slots}

    # Zacneme sluzbami, ktere maji nejmene moznosti. Kdyz je problem treba az v patek,
    # narazime na nej hned a nezkousime zbytecne vsechny kombinace od pondeli do ctvrtka.
    if hardest_first:
        slots.sort(key=lambda slot: len(teams[slot]))

    # can_work[sluzba] = lekari, kteri jsou aspon v jednom povolenem tymu
    can_work = {}
    for slot in slots:
        can_work[slot] = {doctor for team in teams[slot] for doctor in team}

    model = Model(slots, rules)
    touch, possible = add_limits(model, rules, can_work, cfg)

    # Zamichani dava pestrejsi rozpisy. Stejny seed = vzdy stejne poradi, beh jde zopakovat.
    rng = random.Random(cfg.get("seed", 1))
    for slot in slots:
        rng.shuffle(teams[slot])
        options = {}
        for team in teams[slot]:
            # cisla vsech limitu, kterym se zvysi pocitadlo, kdyz tento tym slouzi
            options[team] = [i for doctor in team for i in touch.get((slot, doctor), [])]
        model.moves.append(options)
    add_needs(model)

    if not possible:
        model.moves[0] = {}  # zadny tym na prvni sluzbu = hledani hned skonci s nulou
    return model


def score(model, schedule):
    """Body za nezavazna prani: +1 za sluzbu podle prani, -1 za sluzbu mimo prani."""
    points = 0
    for rule in model.preferences:
        for (day, shift), team in schedule.items():
            wanted = day in rule.days and shift in rule.shifts
            for doctor in team:
                if doctor in rule.doctors:
                    points += 1 if wanted else -1
    return points
