"""Vyhledavani rozpisu: backtracking, deleni prace, vypocetni procesy a kontrolni analyza.

Pojmy pouzite v celem souboru:
  path  - rozpracovany rozpis, seznam tymu; path[0] je tym pro model.slots[0] atd.
  pos   - pozice sluzby, kterou prave obsazujeme
  used  - pocitadla limitu; used[i] = kolik sluzeb uz je zapocitano v limitu cislo i
"""
import multiprocessing as mp
import os

from model import build

CHECK_EVERY = 1000     # po kolika krocich proces zkontroluje pauzu a odesle vysledky
MAX_MEMORY = 300_000   # kolik mezivysledku si smi analyza pamatovat


def steps(model, pos, used):
    """Generator: postupne vraci tymy, ktere jde dat na sluzbu pos.

    yield funkci pozastavi a preda tym volajicimu. Ten s nim prozkouma celou vetev a teprve
    kdyz chce dalsi tym, pokracuje se za yield, kde se pocitadla vrati zpet.
    """
    for team, limits in model.moves[pos].items():
        # 1) neprekrocil by nektery lekar maximum?
        if any(used[i] >= model.highs[i] for i in limits):
            continue
        # 2) tym zkusime pouzit
        for i in limits:
            used[i] += 1
        # 3) da se jeste stihnout kazde minimum?
        if all(used[i] >= minimum for i, minimum in model.needs[pos]):
            yield team
        # 4) krok zpet (backtracking): uklidime po sobe, aby dalsi tym zacinal stejne
        for i in limits:
            used[i] -= 1


def replay(model, path):
    """Spocita pocitadla limitu pro uz obsazeny zacatek rozpisu (pracovnik dostal jen path)."""
    used = [0] * len(model.highs)
    for pos, team in enumerate(path):
        for i in model.moves[pos][team]:
            used[i] += 1
    return used


def search(model, path, used, visit, tick):
    """Rekurzivne projde vsechna dokonceni rozpisu path a kazdy cely preda funkci visit.

    tick se vola pri kazdem kroku, pracovnik v nem resi pauzu a odesilani vysledku.
    """
    tick()
    if len(path) == len(model.slots):  # konec rekurze: vsechny sluzby jsou obsazene
        visit(path)
        return
    for team in steps(model, len(path), used):
        path.append(team)
        search(model, path, used, visit, tick)
        path.pop()


def split(model, target):
    """Rozdeli praci na ukoly. Ukol = jiny zacatek rozpisu.

    Priklad: [] -> [A], [B] -> [A,A], [A,B], [B,A], [B,B] ... dokud neni ukolu aspon target.
    Dva ruzne zacatky nemuzou dat stejny rozpis, proto se zadna prace neudela dvakrat.
    """
    tasks = [[]]
    for pos in range(len(model.slots) // 2):  # aspon polovina rozpisu zbyde na pracovniky
        if len(tasks) >= target:
            break
        longer = []
        for path in tasks:
            for team in steps(model, pos, replay(model, path)):
                longer.append(path + [team])
        tasks = longer
    return tasks


def count(model, pos, used, memory, tick, only_exists=False):
    """Presny pocet rozpisu bez jejich vypisovani (memoizace).

    Kdyz dve ruzne cesty dojdou na stejnou pozici se stejnymi pocitadly, maji i stejne
    mnoho dokonceni. Proto si vysledek ulozime do slovniku memory a podruhe ho nepocitame.
    only_exists=True: staci zjistit, jestli nejaky rozpis existuje, skonci u prvniho.
    """
    if pos == len(model.slots):
        return 1  # dosli jsme na konec, to je prave jeden hotovy rozpis
    state = tuple(used[i] for i in model.still_open[pos])
    key = (pos, state)
    if key in memory:
        return memory[key]

    tick()
    if len(memory) >= MAX_MEMORY:
        raise OverflowError
    total = 0
    for _ in steps(model, pos, used):  # tym nepotrebujeme, steps uz zmenil pocitadla
        total += count(model, pos + 1, used, memory, tick, only_exists)
        if only_exists and total > 0:
            return total
    memory[key] = total
    return total


def checkpoint(run):
    """Ceka, dokud je pauza. Kdyz hlavni program zanikne, ukonci se i tento proces."""
    while True:
        if not mp.parent_process().is_alive():
            os._exit(1)
        # wait vrati True hned, kdyz se pocita; pri pauze po 1 s vrati False a zkusime to znovu
        if run.wait(1):
            return


def worker(number, model, keep, tasks, results, run, stats):
    """Vypocetni proces. Bere ukoly z fronty, dokud nedostane None.

    keep = kolik rozpisu staci poslat k ulozeni, dalsi uz se jen pocitaji.
    """
    my_steps = 2 * number        # kazdy proces ma ve sdilenem poli dve vlastni bunky,
    my_found = 2 * number + 1    # nikdo jiny do nich nepise, proto neni potreba zamek
    batch = []                   # nalezene rozpisy posilame po davkach, je to rychlejsi

    def flush():
        if batch:
            # kopie batch[:] je nutna: fronta odesila na pozadi a clear by ji data smazal
            results.put(("rozpisy", number, batch[:]))
            batch.clear()

    def tick():
        stats[my_steps] += 1
        if stats[my_steps] % CHECK_EVERY == 0:
            flush()
            checkpoint(run)

    def visit(path):
        stats[my_found] += 1
        if stats[my_found] <= keep:
            batch.append(tuple(path))  # tuple = kopie, samotny path se dal meni

    while True:
        task = tasks.get()  # ceka na ukol; jeden ukol dostane vzdy jen jeden proces
        if task is None:
            break
        task_number, path = task
        checkpoint(run)
        results.put(("zacatek", number, task_number))
        search(model, path, replay(model, path), visit, tick)
        flush()
        results.put(("hotovo", number, task_number))
    results.put(("konec", number, None))


def analyst(cfg, results, run):
    """Kontrolni proces "A": spocita presny pocet rozpisu a pri nule hleda pricinu."""
    calls = 0

    def tick():
        nonlocal calls  # menime promennou z vnejsi funkce
        calls += 1
        if calls % CHECK_EVERY == 0:
            checkpoint(run)

    def solve(config, only_exists):
        # dny jdou po sobe (hardest_first=False), tak je mene ruznych stavu k zapamatovani
        model = build(config, hardest_first=False)
        return count(model, 0, [0] * len(model.highs), {}, tick, only_exists)

    total, causes = None, []
    try:
        total = solve(cfg, False)
    except OverflowError:
        pass  # uloha je na presny pocet moc velka, total zustane None

    if total == 0:
        # kazde pravidlo zkusime vynechat; kdyz pak reseni existuje, je pravidlo jednou z pricin
        for rule in cfg["pravidla"]:
            others = [r for r in cfg["pravidla"] if r is not rule]
            try:
                if solve({**cfg, "pravidla": others}, True) > 0:
                    causes.append(rule.get("veta", str(rule)))
            except (OverflowError, ValueError):
                pass  # bez tohoto pravidla je uloha moc velka, nelze rozhodnout
    results.put(("analyza", "A", (total, causes)))
