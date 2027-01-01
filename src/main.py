"""Okno aplikace. Spusteni: python src/main.py (nebo spustit.bat)."""
import json
import tkinter as tk
from pathlib import Path
from tkinter import filedialog, messagebox, ttk

from engine import Run
from model import WEEK, weekday

CONFIG = Path(__file__).resolve().parent.parent / "config"
TEMPLATES = {
    "Počet lékařů na službě": '{"veta": "", "typ": "tym", "dny": ["Po-Ne"], "smeny": ["D", "N"], "min": 1, "max": 1}',
    "Potřebná kvalifikace": '{"veta": "", "typ": "tym", "lekari": ["chirurgie"], "min": 1}',
    "Lékař nemůže (dny, směny)": '{"veta": "", "typ": "tym", "lekari": ["Adam"], "dny": ["Po"], "smeny": ["D", "N"], "max": 0}',
    "Nesmějí sloužit spolu": '{"veta": "", "typ": "tym", "lekari": ["Adam", "Barbora"], "max": 1}',
    "Smí sloužit jen s někým": '{"veta": "", "typ": "jen_s", "lekari": ["David"], "s": ["Adam"]}',
    "Počet služeb lékaře": '{"veta": "", "typ": "pocet", "lekari": ["Adam"], "za": "tyden", "min": 0, "max": 3}',
    "Nejvýše jedna služba denně": '{"veta": "Nejvýše jedna služba denně", "typ": "pocet", "za": "den", "max": 1}',
    "Po směně nesmí druhý den": '{"veta": "", "typ": "navaznost", "po": "N", "nesmi": "D"}',
    "Nejvýše dnů v řadě": '{"veta": "", "typ": "max_v_rade", "lekari": ["Adam"], "max": 3}',
    "Přání (nezávazné)": '{"veta": "", "typ": "preference", "lekari": ["Adam"], "smeny": ["N"]}',
}


def number(n):
    """1234567 -> 1 234 567"""
    return f"{n:,}".replace(",", " ")


class App(tk.Tk):
    """Hlavni okno. Jen zobrazuje a predava pokyny, vypocet ridi trida Run v engine.py."""

    def __init__(self):
        super().__init__()
        self.title("Plánování služeb lékařů")
        self.geometry("1280x760")
        self.run = None    # aktualni vypocet, po spusteni aplikace zadny neni
        self.order = []    # rozpisy v poradi, ve kterem se zobrazuji
        self.shown = 0     # index prave zobrazeneho rozpisu
        # krizek okna musi ukoncit i vypocetni procesy
        self.protocol("WM_DELETE_WINDOW", self.quit_app)

        bar = ttk.Frame(self, padding=6)
        bar.pack(fill="x")
        self.buttons = {}
        for text, command in [("Start", self.start), ("Pauza", self.pause), ("Pokračovat", self.resume),
                              ("Restart", self.start), ("Ukončit", self.quit_app)]:
            self.buttons[text] = ttk.Button(bar, text=text, command=command)
            self.buttons[text].pack(side="left", padx=3)
        self.progress = ttk.Progressbar(bar, length=200)
        self.progress.pack(side="left", padx=12)
        self.status = ttk.Label(bar, text="Připraveno. Vyberte zadání a stiskněte Start.")
        self.status.pack(side="left")

        panes = ttk.PanedWindow(self, orient="horizontal")
        panes.pack(fill="both", expand=True, padx=6, pady=6)
        self.build_editor(panes)
        self.build_results(panes)
        self.open_file(CONFIG / "VO1.json")
        self.refresh()  # spusti opakovanou obnovu okna, ne vypocet

    def build_editor(self, panes):
        left = ttk.Frame(panes)
        panes.add(left, weight=1)
        bar = ttk.Frame(left)
        bar.pack(fill="x", pady=3)
        ttk.Button(bar, text="Otevřít zadání", command=self.open_file).pack(side="left")
        ttk.Button(bar, text="Uložit jako", command=self.save_file).pack(side="left", padx=4)
        menu = ttk.Menubutton(bar, text="Vložit pravidlo")
        menu["menu"] = items = tk.Menu(menu, tearoff=False)
        for name, template in TEMPLATES.items():
            # t=template: bez toho by vsechny polozky vkladaly posledni vzor z cyklu
            items.add_command(label=name, command=lambda t=template: self.editor.insert("insert", t))
        menu.pack(side="left")
        self.editor = tk.Text(left, wrap="none", undo=True, width=70, font=("Consolas", 10))
        scroll = ttk.Scrollbar(left, orient="horizontal", command=self.editor.xview)
        self.editor["xscrollcommand"] = scroll.set
        scroll.pack(side="bottom", fill="x")
        self.editor.pack(fill="both", expand=True)

    def build_results(self, panes):
        right = ttk.Frame(panes)
        panes.add(right, weight=1)
        self.workers = self.table(right, ["Proces", "PID", "Stav", "Úkol", "Prošlo kroků", "Nalezeno"], 5)
        self.workers.pack(fill="x")
        self.analysis = ttk.Label(right, wraplength=600, padding=6, justify="left")
        self.analysis.pack(fill="x")
        bar = ttk.Frame(right)
        bar.pack(fill="x")
        ttk.Button(bar, text="◀", width=3, command=lambda: self.show(self.shown - 1)).pack(side="left")
        ttk.Button(bar, text="▶", width=3, command=lambda: self.show(self.shown + 1)).pack(side="left")
        self.caption = ttk.Label(bar, padding=6)
        self.caption.pack(side="left")
        self.calendar = self.table(right, ["Den"], 12)
        self.calendar.pack(fill="both", expand=True)
        self.summary = self.table(right, ["Lékař", "Služeb celkem", "Nejvíc dnů v řadě"], 7)
        self.summary.pack(fill="x", pady=6)

    @staticmethod
    def table(parent, columns, height):
        tree = ttk.Treeview(parent, show="headings", height=height)
        App.set_columns(tree, columns)
        return tree

    @staticmethod
    def set_columns(tree, columns):
        tree["columns"] = columns
        for c in columns:
            tree.heading(c, text=c)
            tree.column(c, width=90)

    @staticmethod
    def fill(tree, rows):
        tree.delete(*tree.get_children())
        for row in rows:
            tree.insert("", "end", values=row)

    # ---- soubory ----
    def open_file(self, path=None):
        path = path or filedialog.askopenfilename(initialdir=CONFIG, filetypes=[("Zadání", "*.json")])
        if path:
            try:
                text = Path(path).read_text(encoding="utf-8")
            except (OSError, UnicodeError) as error:
                messagebox.showerror("Soubor nelze otevřít", str(error))
                return
            self.editor.delete("1.0", "end")
            self.editor.insert("1.0", text)

    def save_file(self):
        path = filedialog.asksaveasfilename(initialdir=CONFIG, defaultextension=".json")
        if path:
            try:
                Path(path).write_text(self.editor.get("1.0", "end-1c"), encoding="utf-8")
            except OSError as error:
                messagebox.showerror("Soubor nelze uložit", str(error))

    # ---- ovladani vypoctu ----
    def start(self):
        """Start i Restart: ukonci pripadny beh a zacne znovu podle textu v editoru."""
        if self.run:
            self.run.finish("restart uživatelem")
        self.run = None
        self.status["text"] = "Zadání obsahuje chybu, opravte ji a stiskněte Start."  # pri uspechu ho prepise refresh
        try:
            self.run = Run(json.loads(self.editor.get("1.0", "end")))
        except json.JSONDecodeError as error:
            messagebox.showerror("Chyba v zápisu", f"Řádek {error.lineno}, sloupec {error.colno}: {error.msg}")
        except KeyError as error:
            messagebox.showerror("Chyba v zadání", f"Chybí povinná položka {error}")
        except (ValueError, TypeError, AttributeError, OSError) as error:
            messagebox.showerror("Chyba v zadání", str(error))
        self.order = []
        self.show(0)

    def pause(self):
        self.run.pause()

    def resume(self):
        self.run.resume()

    def quit_app(self):
        if self.run:
            self.run.finish("ukončeno uživatelem")
        self.destroy()

    # ---- zobrazeni ----
    def refresh(self):
        """Kazdych 200 ms prevezme vysledky.

        Pocitaji jine procesy, okno jen kratce vyzvedne zpravy. Proto reaguje i behem vypoctu.
        """
        if self.run and self.run.state in ("BĚŽÍ", "POZASTAVENO"):
            self.run.poll()
            self.show_status()
        state = self.run.state if self.run else None
        for name, enabled in [("Start", state not in ("BĚŽÍ", "POZASTAVENO")), ("Pauza", state == "BĚŽÍ"),
                              ("Pokračovat", state == "POZASTAVENO"), ("Restart", state is not None)]:
            self.buttons[name]["state"] = "normal" if enabled else "disabled"
        self.after(200, self.refresh)  # naplanuje dalsi zavolani sebe sama

    def show_status(self):
        r = self.run
        self.progress["maximum"], self.progress["value"] = max(r.task_count, 1), r.done_tasks
        self.status["text"] = (f"{r.state} {r.reason}  |  nalezeno {number(r.found)}  |  "
                               f"úkoly {r.done_tasks}/{r.task_count}  |  {r.elapsed:.1f} s")
        rows = []
        for wid, p in r.procs.items():
            state = r.state
            if state == "BĚŽÍ":
                state = "počítá" if wid in r.active else "hotovo"
            if wid == "A":
                rows.append((wid, p.pid, state, "kontrola", "", ""))
            else:
                rows.append((wid, p.pid, state, r.current[wid],
                             number(r.stats[2 * wid]), number(r.stats[2 * wid + 1])))
        self.fill(self.workers, rows)

        # vysledek kontrolniho procesu
        if r.total is None:
            text = "Přesný počet: počítá se" if "A" in r.active and r.state == "BĚŽÍ" else "Přesný počet: nezjištěn"
        else:
            text = f"Přesný počet všech přípustných rozpisů: {number(r.total)}"
            # porovnat jde jen tehdy, kdyz hledani proslo uplne vsechny ukoly
            if r.active <= {"A"} and r.done_tasks == r.task_count and r.cfg["rezim"] != "LIMIT":
                text += "  (souhlasí s hledáním)" if r.total == r.found else "  (NESOUHLASÍ s hledáním!)"
        if r.total == 0:
            text += "\nŘešení by existovalo, kdyby neplatilo jedno z těchto pravidel:\n"
            text += "\n".join(f"  • {c}" for c in r.causes) or "  žádné jednotlivé, je nutné uvolnit více pravidel"
        self.analysis["text"] = text
        # nejlepsi podle prani prvni; behem vypoctu se poradi nemeni, aby rozpis neutikal
        if r.saved and (not self.order or r.state in ("KONEC", "CHYBA")):
            self.order = sorted(r.saved, key=lambda item: -item[0])
            self.show(0)

    def show(self, index):
        if not self.order:
            self.caption["text"] = "Zatím žádný rozpis"
            self.fill(self.calendar, [])
            self.fill(self.summary, [])
            return
        self.shown = index % len(self.order)
        points, schedule = self.order[self.shown]
        cfg = self.run.cfg
        shifts, days = cfg["smeny"], range(1, cfg["pocet_dni"] + 1)
        self.caption["text"] = f"Rozpis {self.shown + 1} z {len(self.order)} uložených, body za přání: {points}"

        # horni tabulka: radek = den, sloupec = smena
        self.set_columns(self.calendar, ["Den", *shifts])
        rows = []
        for day in days:
            teams = [", ".join(schedule[day, shift]) for shift in shifts]
            rows.append((f"{day}. {WEEK[weekday(day, cfg)]}", *teams))
        self.fill(self.calendar, rows)

        # dolni tabulka: vytizeni lekaru, aby bylo videt, jestli neni nekdo pretizeny
        self.set_columns(self.summary, ["Lékař", "Služeb celkem", *shifts, "Nejvíc dnů v řadě"])
        rows = []
        for name in cfg["lekari"]:
            per_shift = []
            for shift in shifts:
                per_shift.append(sum(name in schedule[day, shift] for day in days))  # True = 1
            streak = longest = 0
            for day in days:
                if any(name in schedule[day, shift] for shift in shifts):
                    streak += 1
                else:
                    streak = 0
                longest = max(longest, streak)
            rows.append((name, sum(per_shift), *per_shift, longest))
        self.fill(self.summary, rows)


# Podminka je nutna: kazdy novy proces ve Windows tento soubor znovu nacte
# a bez ni by otevrel dalsi okno.
if __name__ == "__main__":
    App().mainloop()
