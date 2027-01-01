"""Testy. Spravnost se overuje proti hrube sile, ktera pravidla vyhodnocuje uplne jinym zpusobem."""
import json
import random
import sys
import time
import unittest
from itertools import combinations, product
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "src"))
from engine import Run  # noqa: E402
from model import WEEK, build, pick_days, pick_doctors  # noqa: E402
from solver import count, replay, search, split  # noqa: E402


def load(name, **changes):
    return {**json.loads((ROOT / "config" / f"{name}.json").read_text(encoding="utf-8")), **changes}


def valid(cfg, schedule):
    """Nezavisla kontrola hotoveho rozpisu {(den, smena): tym} primo podle vet v pravidlech."""
    for r in cfg["pravidla"]:
        who = pick_doctors(r.get("lekari", list(cfg["lekari"])), cfg)
        days = pick_days(r.get("dny", ["Po-Ne"]), cfg) - pick_days(r.get("krome", []), cfg)
        shifts, lo, hi = r.get("smeny", cfg["smeny"]), r.get("min", 0), r.get("max", 10**9)
        mine = {k: set(t) for k, t in schedule.items() if k[0] in days and k[1] in shifts}
        for d in who:
            work = [k for k, t in mine.items() if d in t]
            if r["typ"] == "jen_s" and any(not (mine[k] - {d}) & pick_doctors(r["s"], cfg) for k in work):
                return False
            if r["typ"] == "navaznost" and any(
                    d in schedule[k] and k[0] in days and k[1] == r["po"]
                    and d in schedule.get((k[0] + 1, r["nesmi"]), ()) for k in schedule):
                return False
            if r["typ"] == "max_v_rade":
                run = 0
                for day in range(1, cfg["pocet_dni"] + 1):
                    run = run + 1 if any(k[0] == day for k in work) else 0
                    if run > hi:
                        return False
            if r["typ"] == "pocet":
                period = {"den": lambda x: x, "obdobi": lambda x: 0,
                          "tyden": lambda x: (x - 1 + WEEK.index(cfg["prvni_den"])) // 7}[r.get("za", "obdobi")]
                for p in {period(x) for x in days}:
                    if not lo <= sum(period(k[0]) == p for k in work) <= hi:
                        return False
        if r["typ"] == "tym" and any(not lo <= len(t & who) <= hi for t in mine.values()):
            return False
    return True


def brute_force(cfg):
    slots = [(d, s) for d in range(1, cfg["pocet_dni"] + 1) for s in cfg["smeny"]]
    names = list(cfg["lekari"])
    teams = [t for size in range(len(names) + 1) for t in combinations(names, size)]
    return {c for c in product(teams, repeat=len(slots)) if valid(cfg, dict(zip(slots, c)))}


def all_by_search(cfg):
    m, found = build(cfg), []
    for path in split(m, 20):
        search(m, path, replay(m, path), lambda p: found.append(dict(zip(m.slots, p))), lambda: None)
    order = sorted(m.slots, key=lambda s: (s[0], cfg["smeny"].index(s[1])))
    return [tuple(f[s] for s in order) for f in found]


def exact(cfg):
    m = build(cfg, hardest_first=False)
    return count(m, 0, [0] * len(m.highs), {}, lambda: None)


def random_rule(rng, shifts):
    names = rng.sample("ABC", rng.randint(1, 2))
    common = {"lekari": names} if rng.random() < .7 else {}
    if rng.random() < .3:
        common["dny"] = [rng.choice(["Pá", "So-Ne", 2, "1-2"])]
    lo_hi = rng.choice([{"min": 1}, {"max": 1}, {"max": 2}, {"min": 1, "max": 2}, {"max": 0}])
    return {**common, **rng.choice([
        {"typ": "tym", **lo_hi}, {"typ": "tym", "smeny": ["N"], **lo_hi},
        {"typ": "pocet", "za": rng.choice(["den", "tyden", "obdobi"]), **lo_hi},
        {"typ": "navaznost", "po": "N", "nesmi": shifts[0]}, {"typ": "max_v_rade", "max": rng.randint(1, 2)},
        {"typ": "max_v_rade", "smeny": ["N"], "max": 1}, {"typ": "jen_s", "s": [rng.choice("ABC"), "x"]}])}


class Correctness(unittest.TestCase):
    def test_vo1_has_four_schedules(self):
        self.assertEqual(len(all_by_search(load("VO1"))), 4)

    def test_random_rules_against_brute_force(self):
        rng = random.Random(2026)
        for number in range(150):
            cfg = load("VO1", pocet_dni=3, prvni_den=rng.choice(["Po", "Pá", "So"]),
                       lekari={"A": ["x"], "B": [], "C": ["x"]}, smeny=["D", "N"] if number % 3 == 0 else ["N"])
            if number % 3 == 0:
                cfg["pocet_dni"] = 2
            cfg["pravidla"] = [random_rule(rng, cfg["smeny"]) for _ in range(rng.randint(1, 4))]
            found, expected = all_by_search(cfg), brute_force(cfg)
            with self.subTest(cfg["pravidla"]):
                self.assertEqual(len(found), len(set(found)), "nějaký rozpis je dvakrát")
                self.assertEqual(set(found), expected)
                self.assertEqual(exact(cfg), len(expected))

    def test_typo_is_reported(self):
        for bad in ({"typ": "tym", "lekari": ["Adma"], "max": 0}, {"typ": "tym", "mxa": 1},
                    {"typ": "tym", "dny": ["Pondělí"], "max": 0}, {"typ": "tymy", "max": 1}, {"typ": "tym"}):
            with self.assertRaises(ValueError):
                build(load("VO1", pravidla=[bad]))


class Running(unittest.TestCase):
    """Zkousi skutecne procesy."""

    def finish(self, cfg, seconds=60):
        run, end = Run(cfg), time.monotonic() + seconds
        self.addCleanup(run.finish, "test")
        while run.state != "KONEC" and time.monotonic() < end:
            run.poll()
            time.sleep(.02)
        self.assertEqual(run.state, "KONEC", run.reason)
        self.assertFalse(any(p.is_alive() for p in run.procs.values()))
        for _, schedule in run.saved:
            self.assertTrue(valid(cfg, schedule))
        return run

    def test_all_matches_exact_count(self):
        run = self.finish(load("VO1"))
        self.assertEqual((run.found, run.total, len(run.saved)), (4, 4, 4))

    def test_limit_gives_exactly_n_different(self):
        run = self.finish(load("VU3"))
        self.assertEqual(len({str(s) for _, s in run.saved}), 10)

    def test_four_weeks(self):
        self.assertEqual(self.finish(load("O4V")).found, 1)

    def test_impossible_is_explained(self):
        run = self.finish(load("R5X"))
        self.assertEqual((run.found, run.total), (0, 0))
        self.assertIn("V pátek jsou tři lékaři na konferenci", run.causes)

    def test_timeout(self):
        run = self.finish(load("VU3", rezim="TIMEOUT", hodnota=2))
        self.assertTrue(2 <= run.elapsed < 3)

    def test_pause_really_stops_work(self):
        run = Run(load("VU3", rezim="BEZ OMEZENI"))
        self.addCleanup(run.finish, "test")
        while run.found == 0:
            run.poll()
            time.sleep(.02)
        run.pause()
        for _ in range(20):
            run.poll()
            time.sleep(.05)
        before = list(run.stats)
        time.sleep(1)
        self.assertEqual(before, list(run.stats))
        run.resume()
        time.sleep(1)
        self.assertGreater(sum(run.stats), sum(before))


if __name__ == "__main__":
    unittest.main()
