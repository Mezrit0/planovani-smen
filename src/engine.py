"""Rizeni jednoho vypoctu: spusteni procesu, pauza, rezimy, sber vysledku a zaznam na disk."""
import csv
import multiprocessing as mp
import os
import queue
import time
from datetime import datetime
from pathlib import Path

from model import WEEK, build, score, weekday
from solver import analyst, split, worker

OUTPUT = Path(__file__).resolve().parent.parent / "vystupy"
TASKS_PER_WORKER = 50  # vic mensich ukolu = prace se mezi procesy rozdeli rovnomerneji


class Run:
    """Jeden vypocet od startu do konce. Restart znamena vytvorit novy objekt Run."""

    def __init__(self, cfg):
        self.cfg = cfg
        self.model = build(cfg)  # pri chybe v zadani skonci vyjimkou driv, nez se neco spusti
        self.state, self.reason = "BĚŽÍ", ""
        self.saved = []                      # ulozene rozpisy jako dvojice (body, rozpis)
        self.total, self.causes = None, []   # vysledek kontrolniho procesu
        self.done_tasks = 0
        self.elapsed, self.last = 0.0, time.monotonic()
        if cfg["rezim"] == "LIMIT":
            self.keep = cfg["hodnota"]
        else:
            self.keep = cfg.get("max_ulozenych", 1000)
        self.open_files()
        self.start_processes()

    def open_files(self):
        # cas a PID v nazvu: dva soucasne spustene programy si neprepisi soubory
        self.folder = OUTPUT / f"{datetime.now():%Y-%m-%d_%H-%M-%S-%f}_{os.getpid()}"
        self.folder.mkdir(parents=True)
        # utf-8-sig a strednik kvuli ceskemu Excelu
        self.log_file = open(self.folder / "zaznam.csv", "w", encoding="utf-8-sig", newline="")
        self.out_file = open(self.folder / "rozpisy.csv", "w", encoding="utf-8-sig", newline="")
        self.out = csv.writer(self.out_file, delimiter=";")
        self.out.writerow(["rozpis", "body", "den", "den v týdnu", "směna", "lékaři"])

    def start_processes(self):
        count = self.cfg["procesy"]
        task_list = split(self.model, count * TASKS_PER_WORKER)
        self.task_count = len(task_list)
        self.current = ["-"] * count  # na cem ktery proces prave pracuje

        # spawn = novy proces zacina s cistym Pythonem; ve Windows to jinak ani nejde
        ctx = mp.get_context("spawn")

        # --- synchronizacni prostredky ---
        # Event je spolecny semafor: nastaveny = pocitej, zruseny = pauza
        self.run = ctx.Event()
        self.run.set()
        # fronta ukolu: procesy si berou praci samy, rychlejsi jich udela vic
        self.tasks = ctx.Queue()
        # fronta vysledku: kdyz je plna (100 zprav), procesy pockaji a nezaplni se pamet
        self.results = ctx.Queue(maxsize=100)
        # sdilene pole cisel: kazdy proces ma dve vlastni bunky (kroky, nalezene), proto lock=False
        self.stats = ctx.Array("q", 2 * count, lock=False)

        for task in enumerate(task_list):  # dvojice (cislo ukolu, zacatek rozpisu)
            self.tasks.put(task)
        for _ in range(count):
            self.tasks.put(None)  # jedno None pro kazdy proces = uz neni co delat

        self.procs = {}
        for i in range(count):
            self.procs[i] = ctx.Process(target=worker, daemon=True, args=(
                i, self.model, self.keep, self.tasks, self.results, self.run, self.stats))
        self.procs["A"] = ctx.Process(target=analyst, daemon=True,
                                      args=(self.cfg, self.results, self.run))
        self.active = set(self.procs)  # kdo jeste neohlasil konec
        for name, process in self.procs.items():
            process.start()
            self.log(name, "spuštěn proces", process.pid)
        self.log("hlavní", "start", f"{self.cfg['rezim']} {self.cfg.get('hodnota', '')}, "
                                    f"úkolů {self.task_count}")

    def log(self, who, event, detail=""):
        """Zapise radek do zaznamu. Pise jen hlavni proces, proto soubor nepotrebuje zamek."""
        now = datetime.now().isoformat(timespec="milliseconds")
        csv.writer(self.log_file, delimiter=";").writerow([now, who, event, detail])
        self.log_file.flush()               # z Pythonu do operacniho systemu
        os.fsync(self.log_file.fileno())    # z operacniho systemu opravdu na disk

    @property
    def found(self):
        """Pocet nalezenych rozpisu. V poli stats jsou nalezene na lichych pozicich."""
        if self.cfg["rezim"] == "LIMIT":
            return len(self.saved)
        return sum(self.stats[1::2])

    def pause(self):
        if self.state == "BĚŽÍ":
            self.run.clear()
            self.state = "POZASTAVENO"
            self.log("hlavní", "pauza")

    def resume(self):
        if self.state == "POZASTAVENO":
            self.run.set()
            self.state = "BĚŽÍ"
            self.log("hlavní", "pokračování")

    def save(self, paths):
        """Ulozi davku rozpisu do pameti i do CSV, nejvyse vsak do poctu keep."""
        shift_order = self.cfg["smeny"]
        for path in paths[:self.keep - len(self.saved)]:
            # sluzby se obsazovaly od nejtezsi, pro lidi je seradime podle dne a smeny
            schedule = dict(zip(self.model.slots, path))
            ordered = sorted(schedule, key=lambda slot: (slot[0], shift_order.index(slot[1])))
            points = score(self.model, schedule)
            self.saved.append((points, schedule))
            for day, shift in ordered:
                self.out.writerow([len(self.saved), points, day, WEEK[weekday(day, self.cfg)],
                                   shift, ", ".join(schedule[day, shift])])
        self.out_file.flush()

    def handle(self, kind, who, data):
        """Zpracuje jednu zpravu od vypocetniho procesu."""
        if kind == "rozpisy":
            self.save(data)
            return  # davky se do zaznamu nepisou, bylo by jich moc
        if kind == "zacatek":
            self.current[who] = data
        elif kind == "hotovo":
            self.done_tasks += 1
        elif kind == "konec":
            self.active.discard(who)
        elif kind == "analyza":
            self.active.discard(who)
            self.total, self.causes = data
        self.log(who, kind, data)

    def poll(self):
        """Vola se pravidelne z okna: vyzvedne zpravy a rozhodne, jestli uz vypocet konci."""
        if self.state not in ("BĚŽÍ", "POZASTAVENO"):
            return
        now = time.monotonic()
        if self.state == "BĚŽÍ":  # cas pauzy se do TIMEOUT nepocita
            self.elapsed += now - self.last
        self.last = now

        # exitcode je None (bezi), 0 (skoncil v poradku) nebo jine cislo (spadl)
        crashed = [name for name in self.active if self.procs[name].exitcode]
        try:
            for _ in range(500):  # nejvyse 500 zprav najednou, aby okno nezamrzlo
                kind, who, data = self.results.get_nowait()
                self.handle(kind, who, data)
        except queue.Empty:
            pass  # fronta je prazdna, to je v poradku

        mode, value = self.cfg["rezim"], self.cfg.get("hodnota")
        if mode == "LIMIT" and len(self.saved) >= value:
            self.finish(f"nalezeno požadovaných {value} rozpisů")
        elif mode == "TIMEOUT" and self.elapsed >= value:
            self.finish(f"vypršel čas {value} s, výsledek nemusí být úplný")
        elif self.total == 0:
            self.finish("dokázáno, že žádný přípustný rozpis neexistuje")
        elif not self.active:
            self.finish("prohledány všechny možnosti")
        elif crashed:
            self.finish(f"proces {crashed} spadl, výsledek není úplný", "CHYBA")

    def finish(self, reason, state="KONEC"):
        """Okamzite ukonci vsechny procesy. Fronty se zahodi, dalsi beh ma vlastni nove."""
        if self.state not in ("BĚŽÍ", "POZASTAVENO"):
            return
        self.state, self.reason = state, reason
        for process in self.procs.values():
            process.terminate()
        for process in self.procs.values():
            process.join()  # pockame, az opravdu skonci
        self.tasks.cancel_join_thread()  # necekat na odeslani ukolu, ktere uz nikdo nechce
        self.log("hlavní", state, f"{reason}; nalezeno {self.found}; {self.elapsed:.1f} s")
        self.log_file.close()
        self.out_file.close()
