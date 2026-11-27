"""
Traffic of the detection centre — pure logic, no Streamlit, nothing written.

The traffic is made of real windows of the TEST split of CICIoT2023 (15 consecutive flows x 39 features), streamed one
after the other: BENIGN windows, and after « Injecter », windows of the chosen target mixed in. Families are those of
config/playbooks.json (classes -> family: DDoS, DoS, Mirai, Recon, Spoofing/MITM, Web/injection, Brute force, Malware),
read through src_fl.rapports_v2.playbooks, never written here. Two kinds of targets:
  - a family: its classes retained by the family rule (TEST F1 of NB04 >= F1_MIN and >= MIN_WINDOWS TEST windows):
    default traffic and guided demonstration;
  - an attack class that has at least RIGHT_MIN windows the model classifies well.
Composition of the stream (demo_lab/config/trafic_demo.json, the only place of these numbers, never shown): a BENIGN window is drawn among
those the model classifies BENIGN, except a share FP_SHARE drawn among those it classifies as an attack (its real false positives); a window of
an injection is drawn among those of its class the model classifies well, except a share MISS_SHARE drawn among those it classifies in another
class (its real false negatives), when the target has any. The share is drawn stratified: exactly one window in each block of 1 / share draws,
at a position of the seed (about one false positive a minute, about one error in 20 injected windows). Which windows are well or badly classified comes from core/traffic_cache.py (the same
model, window by window, cache checked against the model and the data). Windows are drawn at random with the seed in each pool; every window is
then detected now by the model (predict(test_index) = the dashboard predict_sample): the console never writes a decision. The true class is kept
for the counts of an injection only, never shown.
"""
import json
import time
from collections import Counter
from functools import lru_cache
from pathlib import Path

import numpy as np

from src_fl import rapports_v2

CONFIG = Path(__file__).resolve().parents[1] / "config" / "trafic_demo.json"
_config = json.loads(CONFIG.read_text(encoding="utf-8"))
F1_MIN = 0.95            # TEST F1 (NB04) of a class injected with its family
MIN_WINDOWS = 20         # TEST windows of such a class (random draws without repetition in a demo)
SEED = int(_config["graine"])                                   # seed of the traffic (benign draws, injected draws)
FP_SHARE = float(_config["fond"]["part_mal_classees"])          # BENIGN windows the model classifies as an attack
MISS_SHARE = float(_config["injection"]["part_mal_classees"])   # injected windows the model classifies in another class
RIGHT_MIN = int(_config["injection"]["bien_classees_min"])      # windows well classified of an injectable class
FP_EVERY, MISS_EVERY = round(1 / FP_SHARE), round(1 / MISS_SHARE)   # one badly classified window per block of that many draws (200, 20)
BURST = 10               # windows of the injected target per injection, by default
BURST_MIN, BURST_MAX = 1, 30   # size chosen on the page
ATTACK_SHARE = 0.6       # share of attack windows while a burst is running
ALERT_SEVERITIES = ("HIGH", "CRITICAL")
BENIGN = "BENIGN"


@lru_cache(maxsize=1)
def families() -> dict:
    """{family: [classes]} of config/playbooks.json, in its order, BENIGN excluded."""
    p = rapports_v2.playbooks()
    out = {f: [] for f in p["familles"] if f != BENIGN}
    for c, f in sorted(p["classes"].items()):
        if f != BENIGN:
            out[f].append(c)
    return {f: cs for f, cs in out.items() if cs}


def family_of(class_name: str):
    for fam, cs in families().items():
        if class_name in cs:
            return fam
    return None


def target_label(target: str) -> str:
    """« Mirai › MIRAI-GREIP_FLOOD » for a class, the name of the family for a family."""
    fam = family_of(target)
    return f"{fam} › {target}" if fam else target


def injectable(right: dict = None) -> list:
    """Attack classes the menu offers: at least RIGHT_MIN windows the model classifies well, so that an injection follows the rule.
    right=None (no cache given): every attack class."""
    return [c for cs in families().values() for c in cs if right is None or (c in right and int(right[c]) >= RIGHT_MIN)]


def removed(right: dict) -> list:
    """Attack classes left out of the menu: fewer than RIGHT_MIN windows well classified."""
    kept = set(injectable(right))
    return [c for cs in families().values() for c in cs if c not in kept]


def eligible_classes(f1: dict, counts: dict, right: dict = None) -> dict:
    """{family: [classes]} of the classes injected with their family (rule F1_MIN / MIN_WINDOWS, and injectable)."""
    out = {}
    kept = set(injectable(right))
    for fam, cs in families().items():
        ok = [c for c in cs if c in f1 and f1[c] >= F1_MIN and int(counts[c]) >= MIN_WINDOWS and c in kept]
        if ok:
            out[fam] = ok
    return out


def targets(eligible: dict, right: dict = None) -> list:
    """Options of « Injecter », grouped by family: [(kind, name)] with kind "family" (classes of the rule) or "class" (injectable classes)."""
    out = []
    kept = set(injectable(right))
    for fam, cs in families().items():
        if fam in eligible:
            out.append(("family", fam))
        out += [("class", c) for c in cs if c in kept]
    return out


class Stream:
    """Stream of TEST windows. step(predict) detects the next window; inject(target) starts a burst. wrong = {class: indices of the windows the
    model classifies in another class} (core/traffic_cache.load); None: no window is known as badly classified."""

    def __init__(self, y, classes, eligible: dict, seed: int = SEED, wrong: dict = None):
        self.y = np.asarray(y).astype(int)
        self.classes = list(classes)
        self.eligible = eligible
        self.seed = int(seed)
        self.rng = np.random.default_rng(seed)
        self.wrong = {c: np.asarray(v, dtype=int) for c, v in (wrong or {}).items()}
        self.right = None if wrong is None else {c: int((self.y == k).sum()) - len(self.wrong.get(c, ())) for k, c in enumerate(self.classes)}
        self.pools, self.cursor = {}, {}
        self.slots = {}                           # kind -> [draws of that kind, position of the badly classified window in the current block]
        self.events, self.burst, self.target, self.target_classes = [], 0, None, []
        self.injections = []                      # [{t, target, n, end, drawn, first, last}]: the injection zones of the traffic chart
        self.t_first = None
        self._from = None                         # injection the window just drawn belongs to

    def _pool(self, c: str, well: bool = True) -> np.ndarray:
        """Random order of the TEST windows of class c the model classifies well (well=True) or badly (own generator: independent of the order of
        the injections)."""
        key = (c, well)
        if key not in self.pools:
            k = self.classes.index(c)
            members = np.flatnonzero(self.y == k)
            bad = self.wrong.get(c, np.array([], dtype=int))
            members = members[~np.isin(members, bad)] if well else np.intersect1d(members, bad)
            rng = np.random.default_rng([self.seed, k] if well else [self.seed, k, 1])
            self.pools[key] = rng.permutation(members)
            self.cursor[key] = 0
        return self.pools[key]

    def _draw(self, c: str, well: bool = True) -> int:
        pool = self._pool(c, well)
        i = int(pool[self.cursor[(c, well)] % len(pool)])
        self.cursor[(c, well)] += 1
        return i

    def _has_wrong(self, c: str) -> bool:
        return len(self.wrong.get(c, ())) > 0

    def _slot(self, kind: str, every: int) -> bool:
        """Stratified draw: in each block of `every` draws of this kind, exactly one goes to the badly classified windows, at a position drawn with
        the seed when the block starts. Over any number of blocks the share is exactly 1 / every, spread evenly."""
        n, at = self.slots.get(kind, (0, None))
        if n % every == 0:
            at = int(self.rng.integers(every))
        self.slots[kind] = (n + 1, at)
        return n % every == at

    def inject(self, target: str, clock=time.time, n: int = BURST) -> None:
        """target = a family of the rule (its eligible classes) or one attack class; n = windows of the burst."""
        if not BURST_MIN <= int(n) <= BURST_MAX:
            raise ValueError(f"taille d'attaque hors limites : {n}")
        if target in self.eligible:
            cs = list(self.eligible[target])
        elif target in self.classes and target != BENIGN and family_of(target) and target in injectable(self.right):
            cs = [target]
        else:
            raise ValueError(f"cible non injectable : {target}")
        if self.injections and self.injections[-1]["end"] is None:      # a burst cut by the next one ends here
            self.injections[-1]["end"] = clock()
        self.target, self.target_classes, self.burst = target, cs, int(n)
        self.injections.append({"t": clock(), "target": target, "n": int(n), "end": None, "drawn": 0, "first": None, "last": None})

    def _next(self) -> tuple:
        """(index, injection it belongs to or None): a window of the burst (ATTACK_SHARE of the steps while it runs) or a BENIGN window; then its
        pool: one draw in MISS_EVERY (burst) or in FP_EVERY (BENIGN) among the windows the model classifies badly, when there are any (_slot).
        The injection is returned with its window, never read back from the stream (two refreshes of the page can overlap)."""
        if self.burst and self.rng.random() < ATTACK_SHARE:
            self.burst -= 1
            k = len(self.injections) - 1
            missed = [c for c in self.target_classes if self._has_wrong(c)]
            if self._slot("injection", MISS_EVERY) and missed:
                return self._draw(missed[int(self.rng.integers(len(missed)))], False), k
            return self._draw(self.target_classes[int(self.rng.integers(len(self.target_classes)))]), k
        return self._draw(BENIGN, not (self._slot("fond", FP_EVERY) and self._has_wrong(BENIGN))), None

    def next_index(self) -> int:
        i, self._from = self._next()
        return i

    def step(self, predict, clock=time.time) -> dict:
        ti, src = self._next()
        self._from = src
        d = predict(ti)
        now = clock()
        self.t_first = self.t_first or now
        if src is not None:                                                                 # a window of the burst, classified now
            x = self.injections[src]
            x["drawn"], x["first"], x["last"] = x["drawn"] + 1, x["first"] or now, now
        if self.burst == 0 and self.injections and self.injections[-1]["end"] is None:      # the last window of the burst has just been drawn
            self.injections[-1]["end"] = now
        ev = {"n": len(self.events) + 1, "t": now, "test_index": ti, "class_name": d["class_name"],
              "confidence": float(d["confidence"]), "severity": d["severity"], "sev_color": d["sev_color"],
              "mitre_id": d["mitre_id"], "mitre_technique": d["mitre_technique"], "latency_ms": float(d["latency_ms"]),
              "alert": d["class_name"] != BENIGN, "true_class": d["true_class_name"], "injection": src}
        self.events.append(ev)
        return ev

    # ------------------------------------------------------------------------------------------- indicators
    def alerts(self) -> list:
        """Windows the model classifies as an attack (prediction != BENIGN)."""
        return [e for e in self.events if e["alert"]]

    def kpis(self, now=None, window_s: float = 10.0, running: bool = True) -> dict:
        """Windows analysed, alerts, share of attacks among the predictions (%), rate over the last 10 s (None when the stream is stopped
        or in pause: no window arrives), mean latency."""
        now = now or time.time()
        recent = [e for e in self.events if now - e["t"] <= window_s]
        span = min(window_s, now - self.t_first) if self.t_first else 0.0
        lat = [e["latency_ms"] for e in self.events]
        n, a = len(self.events), len(self.alerts())
        return {"n": n, "alerts": a, "attack_share": 100.0 * a / n if n else None,
                "critical": sum(e["severity"] in ALERT_SEVERITIES for e in self.events),
                "rate": None if not running else len(recent) / span if span > 0 else 0.0,
                "latency_ms": float(np.mean(lat)) if lat else None}

    def last_seconds(self, n: int = 30) -> list:
        """[(age in seconds, normal, alerts)], one line per second of the last n, oldest first, 0 = now; the clock of a stream in
        pause stops at its last window. Seconds without traffic are written, at zero."""
        if not self.events:
            return [(age, 0, 0) for age in range(n - 1, -1, -1)]
        last = int(self.events[-1]["t"])
        rows = {age: [0, 0] for age in range(n)}
        for e in reversed(self.events):
            age = last - int(e["t"])
            if age >= n:
                break
            rows[age][1 if e["alert"] else 0] += 1
        return [(age, rows[age][0], rows[age][1]) for age in range(n - 1, -1, -1)]

    def injection_zones(self, n: int = 30) -> list:
        """[{start, end, target, label, windows, planned, done}] of the injections visible in the last n seconds, in positions of the chart (0 to
        n, oldest on the left): from the second of the first window of the burst classified by the model to the second of its last one, read in
        the times of the stream. An injection none of whose windows has been classified yet has no zone."""
        if not self.events:
            return []
        last = int(self.events[-1]["t"])
        out = []
        for x in self.injections:
            if x["first"] is None:
                continue
            start_pos, end_pos = n - 1 - (last - int(x["first"])), n - (last - int(x["last"]))
            if end_pos > 0 and start_pos < n:
                out.append({"start": max(0, start_pos), "end": min(n, end_pos), "target": x["target"], "label": target_label(x["target"]),
                            "windows": x["drawn"], "planned": x["n"], "done": x["end"] is not None})
        return out

    def burst_running(self) -> bool:
        return self.burst > 0

    def injection_summary(self):
        """The last injection: {target, family, planned, windows, detected, confused, missed, done}, from the outputs of the model: detected =
        classified in the class of the window, confused = in another attack class, missed = BENIGN. None before any injection."""
        if not self.injections:
            return None
        k = len(self.injections) - 1
        x = self.injections[k]
        mine = [e for e in self.events if e["injection"] == k]
        detected = sum(e["class_name"] == e["true_class"] for e in mine)
        missed = sum(e["class_name"] == BENIGN != e["true_class"] for e in mine)
        confused = sum(e["class_name"] not in (e["true_class"], BENIGN) for e in mine)
        return {"target": x["target"], "family": x["target"] in self.eligible, "planned": x["n"], "windows": len(mine), "detected": detected,
                "confused": confused, "missed": missed, "done": x["end"] is not None}

    def family_counts(self) -> list:
        """[(family, alerts)] for every family of config/playbooks.json, in its order, BENIGN excluded."""
        found = Counter(family_of(e["class_name"]) for e in self.alerts())
        return [(f, found[f]) for f in families()]

    def severity_counts(self) -> dict:
        """{severity: alerts}, the highest severities first; only severities really seen."""
        found = Counter(e["severity"] for e in self.alerts())
        return {s: found[s] for s in ("CRITICAL", "HIGH", "MEDIUM", "LOW") if found[s]} | {s: n for s, n in found.items() if s not in ("CRITICAL", "HIGH", "MEDIUM", "LOW")}

    def dominant_family(self):
        """Family with the most alerts, or None."""
        found = Counter(family_of(e["class_name"]) for e in self.alerts() if family_of(e["class_name"]))
        return found.most_common(1)[0][0] if found else None

    def class_counts(self) -> list:
        """[(predicted class, windows)] most frequent first."""
        return Counter(e["class_name"] for e in self.events).most_common()
