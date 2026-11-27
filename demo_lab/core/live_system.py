"""
Read-only observer of a real run of the v2 runtime: snapshot(run_dir) gives a dated state of the whole
system. Every field carries its source, the time of its read and a state; a source that does not answer is marked
« indisponible », never replaced by a value.

Sources, all read-only:
  files of the run      journal.log, acl.jsonl, transactions.jsonl, rejets.jsonl (only complete lines, read from the last
                        offset), historique.json (rewritten non-atomically: read again, last valid state kept),
                        registre.json of each process (written atomically at the end of EACH round since lot 2b);
  core/live_chain.py    contract of the run, batched JSON-RPC, verified rounds cached;
  core/live_docker.py   containers, Redis (closed list of commands).

Background: chain and files are read in one thread, Docker in another, only while a page asks for snapshots. snapshot()
itself does no slow read, so a click on the page never waits for `docker stats`.

If registre.json is missing for a round, its block is rebuilt from historique.json and the events of the contract, marked
as such, and compared with registre.json as soon as that file exists.
"""
import datetime
import json
import os
import re
import sys
import threading
import time
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from demo_lab.core import chain_live  # noqa: E402
from demo_lab.core import live_chain as LC  # noqa: E402
from demo_lab.core import live_docker as LD  # noqa: E402
from demo_soc.services import fl_service  # noqa: E402
from src_fl import demo_v2  # noqa: E402
from src_fl import runs_v2 as R  # noqa: E402

OUTPUT = ROOT / "docker" / "output"
LIVE = OUTPUT / "live"
STATE_FILE = LIVE / "en_cours.json"
RUN_FILES = ("journal.log", "acl.jsonl", "transactions.jsonl", "rejets.jsonl")
PROCESSES = (R.AGREGATEUR, *R.NOMS)
SOURCE_RECONSTRUCTED = "reconstruit depuis historique.json et le contrat"
SOURCE_REGISTRY = "registre.json"
NO_AGGREGATION = "aucun modèle agrégé ce round : modèle global inchangé"
ACTIVE_STATES = ("demarrage", "en_cours")
STATUS_LABELS = {"demarrage": "démarrage", "en_cours": "en cours", "termine": "terminé", "termine_avec_ecarts": "terminé avec écarts",
                 "interrompu": "interrompu", "echec": "échec"}
CONNECTING = "en cours de connexion"
AGENT_STATES = ("ATTENTE_ROUND", "ENTRAINEMENT", "PUBLICATION", "EVALUATION_PAIRS", "VOTE", "CONSENSUS", "VERIFICATION_GLOBAL", "REGISTRE")   # fl_v2/sma.py
AGENT_LABELS = ("Attente", "Entraînement", "Envoi", "Évaluation", "Vote", "Consensus", "Vérification", "Registre")
AGGREGATOR_STATES = ("OUVERTURE_ROUND", "COLLECTE", "CONSENSUS", "AGREGATION", "PUBLICATION_GLOBAL", "BLOCKCHAIN")              # fl_v2/sma.py
AGGREGATOR_LABELS = ("Ouverture du round", "Collecte", "Consensus", "Agrégation", "Modèle global", "Ancrage")
BLOB_TYPES = ("update", "global")  # messages whose weights go through Redis (fl_v2/canal_xmpp.py)
MESSAGE_TYPES = {"ouverture": "ouverture du round", "update": "modèle local", "vote": "votes", "global": "modèle global", "bloc": "bloc"}
DEMO_FILE = "run_demo.json"
DEMO_TEXT = "run de démonstration accéléré : limites de CPU des objets IoT non simulées"
PHASES = ("Entraînement", "Envoi", "Évaluation croisée", "Votes", "Décision", "Agrégation", "Ancrage")
AGENT_PHASE = {"ATTENTE_ROUND": 0, "ENTRAINEMENT": 0, "PUBLICATION": 1, "EVALUATION_PAIRS": 2, "VOTE": 3, "CONSENSUS": 4,
               "VERIFICATION_GLOBAL": 5, "REGISTRE": 5}
AGGREGATOR_PHASE = {"CONSENSUS": 4, "AGREGATION": 5, "PUBLICATION_GLOBAL": 5, "BLOCKCHAIN": 6}   # others: the agents decide
DECISION, AGGREGATION, ANCHORING = 4, 5, 6
READ_TRIES, READ_PAUSE_S = 3, 0.05
FILES_PERIOD_S, DOCKER_PERIOD_S, IDLE_S, MIN_PAUSE_S = 1.0, 3.0, 30.0, 0.1
LIVE_LABEL, REPLAY_LABEL, READ_LABEL, NOT_AVAILABLE = "LIVE", "EMPIRICAL REPLAY", "ON-CHAIN READ-ONLY", "NON DISPONIBLE"
VERIFIED_LABEL = "ON-CHAIN VERIFIED"
STATUS_ACCEPTED, STATUS_REJECTED, STATUS_ABSTAIN, STATUS_EXCLUDED = "ACTIF", "REJETÉ", "ABSTAIN", "EXCLU"
STEP_FLAG = "round_par_round"      # file of the aggregator folder: run started round by round (fl_v2/runtime.py)
PRESTART_FLAG, OPEN_FIRST = "pre_demarrage", "continuer_R01"      # prestarted run, and the file of its click (fl_v2/runtime.py)
DECISION_STATUS = {"ACCEPTED": STATUS_ACCEPTED, "REJECTED": STATUS_REJECTED, "ABSTAIN": STATUS_ABSTAIN}      # consensus of the block
_TIME = re.compile(r"^\[(\d\d):(\d\d):(\d\d)\]")
_STATE = re.compile(r"\| R(\d+) etat (\w+)\s*$")
_CONNECTED = re.compile(r"\| agent SPADE (\S+) connecte \(TLS verifie\)")
_PRESENCE = re.compile(r"\| presence XMPP : ([^@\s]+)@\S+ (disponible|indisponible) \(")
_BLOCK = re.compile(r"\| R(\d+) \| consensus=.*\| bloc ([0-9a-f]{12})\s*$")
_ROUND_DONE = re.compile(r"\| R(\d+) \| Val F1=")
_PAUSE_START = re.compile(r"\| R(\d+) pause : attente")
_PAUSE_END = re.compile(r"\| R(\d+) pause levee apres (\d+) s")
_RUN_ID = re.compile(r"-(\d{14})$")


def field(value, source: str, at: float, label: str = LIVE_LABEL) -> dict:
    return {"state": "ok", "value": value, "source": source, "at": at, "label": label, "reason": None}


def unavailable(source: str, at, reason: str) -> dict:
    return {"state": "indisponible", "value": None, "source": source, "at": at, "label": NOT_AVAILABLE, "reason": reason}


def connecting(source: str, at) -> dict:
    """First read not finished yet: nothing has failed, and nothing is confirmed."""
    return {"state": "connexion", "value": None, "source": source, "at": at, "label": "NON CONFIRMÉ", "reason": CONNECTING}


# ---------------------------------------------------------------------------------------------- reading the files
def read_bytes(path: Path):
    """Bytes of a file, or None. A refused opening (the runtime is replacing the file) is tried again, never raised."""
    for attempt in range(READ_TRIES):
        try:
            return Path(path).read_bytes()
        except FileNotFoundError:
            return None
        except OSError:
            if attempt < READ_TRIES - 1:
                time.sleep(READ_PAUSE_S)
    return None


def read_json(path: Path):
    """Parsed JSON, or None if the file is absent or incomplete after READ_TRIES reads."""
    for attempt in range(READ_TRIES):
        raw = read_bytes(path)
        if raw is None:
            return None
        try:
            return json.loads(raw)
        except ValueError:
            if attempt < READ_TRIES - 1:
                time.sleep(READ_PAUSE_S)
    return None


def prestart_of(run_dir) -> tuple:
    """(prestarted, time of the click or None): flag pre_demarrage of the launcher, file continuer_R01 written by the console."""
    agg = Path(run_dir) / R.AGREGATEUR
    if not (agg / PRESTART_FLAG).exists():
        return False, None
    try:
        return True, (agg / OPEN_FIRST).stat().st_mtime
    except OSError:
        return True, None


class TailFile:
    """New COMPLETE lines of a growing file: a line without its end of line waits for the next read."""

    def __init__(self, path: Path):
        self.path, self.offset = Path(path), 0

    def new_lines(self) -> list:
        raw = read_bytes(self.path)
        if raw is None:
            return []
        if len(raw) < self.offset:          # a file that shrinks is another file
            self.offset = 0
        end = raw.rfind(b"\n", self.offset)
        if end < 0:
            return []
        text = raw[self.offset:end + 1]
        self.offset = end + 1
        return text.decode("utf-8", errors="replace").splitlines()


class RunFiles:
    """Everything read in the folder of one run, kept between two reads."""

    def __init__(self, run_dir):
        self.dir = Path(run_dir)
        self.tails = {(p, f): TailFile(self.dir / R.DOSSIERS[p] / f) for p in PROCESSES for f in RUN_FILES}
        self.deployment = None
        self.run_id = None
        self.demo = None                                    # content of run_demo.json for a demonstration run
        self.history, self.registries = [], {p: [] for p in PROCESSES}
        self.registry_hash = {}
        self.states = {p: [] for p in PROCESSES}            # [(round, state, epoch or None)]
        self.connected, self.presence, self.finished_process, self.stopped = {}, {}, {}, {}
        self.block_prefix = {p: {} for p in PROCESSES}
        self.round_end = {}                                 # round -> time of the line « Rnn | Val F1= » of the aggregator
        self.pauses = {}                                    # round -> {start, end, seconds}: wait before its opening, round by round only
        self.step_mode = False
        self.prestart, self.launched_at = False, None       # prestarted run; time of continuer_R01 (the click), None before it
        self.messages, self.transactions, self.rejections = [], [], []
        self.bad_lines = 0
        self.at = None
        self._date, self._last_seconds = None, {}

    def _clock(self, p: str, line: str):
        """Journals give %H:%M:%S at the time of the container (UTC), without a date: date of the run identifier, one more
        day when the clock of this process goes back."""
        m = _TIME.match(line)
        if not m or self._date is None:
            return None
        h, mi, s = map(int, m.groups())
        seconds = h * 3600 + mi * 60 + s
        days, last = self._last_seconds.get(p, (0, None))
        if last is not None and seconds < last - 3600:
            days += 1
        self._last_seconds[p] = (days, seconds)
        return self._date.timestamp() + days * 86400 + seconds

    def _read_identity(self):
        if self.run_id is None:
            raw = read_bytes(self.dir / "run_id.txt")
            if raw:
                self.run_id = raw.decode("ascii", errors="replace").strip()
                m = _RUN_ID.search(self.run_id)
                if m:
                    started = datetime.datetime.strptime(m.group(1), "%Y%m%d%H%M%S").astimezone(datetime.timezone.utc)
                    self._date = started.replace(hour=0, minute=0, second=0)
        if self.deployment is None:
            self.deployment = read_json(self.dir / "contract_deployed.json")
        if self.demo is None:
            self.demo = read_json(self.dir / DEMO_FILE)
        self.step_mode = (self.dir / R.AGREGATEUR / STEP_FLAG).exists()
        self.prestart, self.launched_at = prestart_of(self.dir)

    def _journal(self, p: str, line: str):
        t = self._clock(p, line)
        m = _STATE.search(line)
        if m:
            self.states[p].append((int(m.group(1)), m.group(2), t))
            return
        m = _BLOCK.search(line)
        if m:
            self.block_prefix[p][int(m.group(1))] = m.group(2)
            return
        if p == R.AGREGATEUR:
            m = _PAUSE_START.search(line)
            if m:
                self.pauses[int(m.group(1))] = {"start": t, "end": None, "seconds": None}
                return
            m = _PAUSE_END.search(line)
            if m:
                self.pauses.setdefault(int(m.group(1)), {"start": None}).update(end=t, seconds=int(m.group(2)))
                return
        m = _ROUND_DONE.search(line)
        if m and p == R.AGREGATEUR:
            self.round_end[int(m.group(1))] = t
            return
        m = _CONNECTED.search(line)
        if m:
            self.connected[p] = t
            return
        m = _PRESENCE.search(line)
        if m and p == R.AGREGATEUR:
            self.presence[m.group(1)] = m.group(2) == "disponible"
            return
        if "| termine" in line:
            self.finished_process[p] = t
        elif "ARRET SUR ERREUR" in line:
            self.stopped[p] = t

    def _jsonl(self, lines: list) -> list:
        out = []
        for line in lines:
            try:
                out.append(json.loads(line))
            except ValueError:
                self.bad_lines += 1
        return out

    def refresh(self, now: float) -> None:
        self._read_identity()
        for p in PROCESSES:
            for line in self.tails[(p, "journal.log")].new_lines():
                self._journal(p, line)
            for x in self._jsonl(self.tails[(p, "acl.jsonl")].new_lines()):
                self.messages.append({**x, "process": p, "round": int(x["thread"])})
            self.transactions += [{**x, "process": p} for x in self._jsonl(self.tails[(p, "transactions.jsonl")].new_lines())]
            self.rejections += [{**x, "process": p} for x in self._jsonl(self.tails[(p, "rejets.jsonl")].new_lines())]
            registry = read_json(self.dir / R.DOSSIERS[p] / SOURCE_REGISTRY)
            if isinstance(registry, list) and len(registry) >= len(self.registries[p]):
                self.registries[p] = registry
        history = read_json(self.dir / R.AGREGATEUR / "historique.json")
        if isinstance(history, list) and len(history) >= len(self.history):
            self.history = history
        self.at = now


# ---------------------------------------------------------------------------------------------------- computations
def reconstruct_block(row: dict, updates: dict, votes: dict, previous: str) -> dict:
    """Block of a round rebuilt from one line of historique.json and the events of the contract (secours du lot 2b)."""
    actifs = R.ordre(row["actifs"])
    contenu = {"round": row["round"], "actifs": actifs, "updates": {a: updates[a] for a in actifs},
               "votes": {v: {c: votes[v][c] for c in R.ordre(votes[v])} for v in R.ordre(votes)},
               "scores": {v: {c: row["scores"][v][c] for c in R.ordre(row["scores"][v])} for v in R.ordre(row["scores"])},
               "f1_propres": {v: row["f1_propres"][v] for v in R.ordre(row["f1_propres"])},
               "consensus": {a: row["consensus"][a] for a in actifs}, "confiance": {a: row["confiance"][a] for a in R.NOMS},
               "nouveaux_exclus": R.ordre(row["nouveaux_exclus"]), "votants_insuffisants": R.ordre(row["votants_insuffisants"]),
               "acceptes": [a for a in actifs if row["consensus"][a] == "ACCEPTED"], "poids": row["info"].get("poids", {}),
               "aucun_accepte": bool(row["info"].get("aucun_accepte", False)), "global_hash": row["global_hash"]}
    root = R.racine_merkle(R.feuilles(contenu, previous))
    block = {"index": row["round"], "precedent": previous, "contenu": contenu, "racine_merkle": root}
    block["hash_bloc"] = R.hash_bloc(block)
    return block


def recomputed_root(block: dict) -> str:
    return R.racine_merkle(R.feuilles(block["contenu"], block["precedent"]))


def round_rows(history: list, registry: list) -> list:
    """One line per finished round, with what the page must say about the aggregation."""
    blocks = {b["index"]: b["contenu"] for b in registry}
    rows, previous = [], None
    for h in sorted(history, key=lambda x: x["round"]):
        c = blocks.get(h["round"], {})
        accepted = c["acceptes"] if "acceptes" in c else [a for a in h["actifs"] if h["consensus"][a] == "ACCEPTED"]
        none_accepted = bool(h["info"].get("aucun_accepte", False))
        rows.append({"round": h["round"], "val_f1": h["val_f1"], "val_acc": h.get("val_acc"), "consensus": h["consensus"], "confiance": h["confiance"],
                     "exclus": h["exclus"], "nouveaux_exclus": h["nouveaux_exclus"], "actifs": h["actifs"],
                     "malveillants": h["malveillants"], "acceptes": accepted, "aucun_accepte": none_accepted,
                     "poids": h["info"].get("poids", {}), "global_hash": h["global_hash"],
                     "global_inchange": previous == h["global_hash"], "note": NO_AGGREGATION if none_accepted else None,
                     "acceptes_malveillants": [a for a in accepted if a in h["malveillants"]],
                     "t_round_s": h["t_round_s"], "t_blockchain_s": h["t_blockchain_s"], "hash_bloc": h["hash_bloc"],
                     "racine_merkle": h["racine_merkle"], "blocs_divergents": h["blocs_divergents"],
                     "controle_onchain": h["controle_onchain"], "presence": h.get("presence")})
        previous = h["global_hash"]
    return rows


def global_kind(row: dict) -> str:
    """'bad': the global model of the round holds the model of a cheater, or stays frozen (no model accepted); 'good': honest agents only."""
    return "bad" if row["acceptes_malveillants"] or row["aucun_accepte"] else "good"


def recoveries(rows: list) -> list:
    """Recoveries of the F1: a round whose global model comes from honest agents only, right after a round whose global model held the model
    of a cheater or stayed frozen, with a F1 that rises at the precision shown (3 decimals). [{round, before, after, after_frozen, cheaters}]"""
    out = []
    for prev, x in zip(rows, rows[1:]):
        if (x["round"] == prev["round"] + 1 and global_kind(prev) == "bad" and global_kind(x) == "good"
                and round(x["val_f1"], 3) > round(prev["val_f1"], 3)):
            out.append({"round": x["round"], "before": prev["val_f1"], "after": x["val_f1"], "after_frozen": prev["aucun_accepte"],
                        "cheaters": list(prev["acceptes_malveillants"])})
    return out


def active_agents(files: RunFiles, r: int) -> list:
    """Agents of round r: its line of historique.json, else those left after the previous round."""
    rows = {h["round"]: h for h in files.history}
    if r in rows:
        return list(rows[r]["actifs"])
    if r - 1 in rows:
        return [a for a in rows[r - 1]["actifs"] if a not in rows[r - 1]["nouveaux_exclus"]]
    return list(R.NOMS)


def active_agents_of(rows: list, r: int) -> list:
    """Same rule from the lines of a snapshot."""
    by = {x["round"]: x for x in rows}
    if r in by:
        return list(by[r]["actifs"])
    if r - 1 in by:
        return [a for a in by[r - 1]["actifs"] if a not in by[r - 1]["nouveaux_exclus"]]
    return list(R.NOMS)


def phase_timeline(files: RunFiles, r: int) -> list:
    """The 7 phases of round r from the SEQUENCE of states of the journals, so that no phase is missed, however short.
    An agent phase starts when the slowest active agent reaches it; Décision when the aggregator or the slowest agent gets
    there; Agrégation and Ancrage are aggregator states. Resolution: 1 s (time of the journal lines)."""
    def first(process, wanted):
        return next((t for rr, s, t in files.states[process] if rr == r and wanted(s)), None)

    def slowest(k):
        times = [first(a, lambda s, k=k: s in AGENT_PHASE and AGENT_PHASE[s] >= k) for a in active_agents(files, r)]
        return max(times) if times and all(t is not None for t in times) else None

    agg = R.AGREGATEUR
    opened = first(agg, lambda s: s == "OUVERTURE_ROUND")
    pause = files.pauses.get(r)
    if pause:                                             # round by round: the wait is not part of the round
        if pause["end"] is None:
            return []
        opened = pause["end"]
    decision = [t for t in (first(agg, lambda s: s == "CONSENSUS"), slowest(DECISION)) if t is not None]
    starts = [opened if opened is not None else slowest(0), slowest(1), slowest(2), slowest(3), min(decision) if decision else None,
              first(agg, lambda s: AGGREGATOR_PHASE.get(s, None) == AGGREGATION),
              first(agg, lambda s: AGGREGATOR_PHASE.get(s, None) == ANCHORING)]
    last = max((k for k, t in enumerate(starts) if t is not None), default=None)
    if last is None:
        return []
    for k in range(last - 1, -1, -1):                     # a later phase has started: the earlier ones took place
        if starts[k] is None:
            starts[k] = starts[k + 1]
    for k in range(1, last + 1):
        starts[k] = max(starts[k], starts[k - 1])
    ended = files.round_end.get(r)
    rows = []
    for k in range(last + 1):
        end = starts[k + 1] if k < last else ended
        rows.append({"index": k, "phase": PHASES[k], "started_at": starts[k], "ended_at": end,
                     "duration_s": end - starts[k] if end is not None else None})
    return rows


def current_progress(files: RunFiles, n_rounds, now: float) -> dict:
    """Round and phase. The aggregator gives the round: the agents enter the next round before it has finished anchoring."""
    last = {p: files.states[p][-1] if files.states[p] else None for p in PROCESSES}
    agg = last[R.AGREGATEUR]
    seen = [x[0] for x in last.values() if x]
    round_ = agg[0] if agg else (max(seen) if seen else None)
    done = len(files.history)
    history = {r: phase_timeline(files, r) for r in range(1, (round_ or 0) + 1)}
    running = round_ is not None and round_ > done
    current = history.get(round_) if running else None
    phase_elapsed = now - current[-1]["started_at"] if current else None
    durations = [h["t_round_s"] for h in files.history]
    mean = sum(durations) / len(durations) if durations else None
    left = None if n_rounds is None or mean is None else max(0, int(n_rounds) - done)
    started = current[0]["started_at"] if current else None
    per_phase = {}
    for rows in history.values():
        for x in rows:
            if x["duration_s"] is not None:
                per_phase.setdefault(x["phase"], []).append(x["duration_s"])
    first_rows = next((history[r] for r in sorted(history) if history[r]), None)
    open_pause = next((r for r, x in files.pauses.items() if x["end"] is None and not (r == 1 and files.prestart)), None)   # R1 waits for its click, no pause
    first = files.pauses.get(1) if files.prestart else None
    waiting_click = bool(first and first["end"] is None and files.launched_at is None)
    return {"prestart": files.prestart, "launched_at": files.launched_at, "ready_since": first["start"] if waiting_click else None,
            "waiting_click": waiting_click,
            "step_mode": files.step_mode, "paused_round": open_pause, "pauses": {r: dict(x) for r, x in files.pauses.items()},
            "paused_since_s": now - files.pauses[open_pause]["start"] if open_pause and files.pauses[open_pause]["start"] else None,
            "run_started_at": first_rows[0]["started_at"] if first_rows else None, "last_round_end": max((t for t in files.round_end.values() if t), default=None),
            "round": round_, "n_rounds": n_rounds, "rounds_done": done, "phase_index": current[-1]["index"] if current else None,
            "phase": current[-1]["phase"] if current else None, "phases": PHASES, "phase_elapsed_s": phase_elapsed,
            "round_started_at": started, "round_elapsed_s": (now - started) if started else None, "mean_round_s": mean,
            "eta_s": left * mean if left is not None else None, "phase_history": history,
            "phase_mean_s": {k: sum(v) / len(v) for k, v in per_phase.items()},
            "processes": {p: {"round": x[0], "state": x[1]} if x else None for p, x in last.items()},
            "timeline": {p: list(v) for p, v in files.states.items()}}


def registry_view(files: RunFiles, reconstructed: list) -> dict:
    """Blocks of each process, integrity recomputed at this read, equality of the copies."""
    rows = {}
    for p in PROCESSES:
        reg = files.registries[p]
        chain = R.verifier_chaine(reg) if reg else []
        rows[p] = {"blocks": len(reg), "intact": not any(x["ecarts"] for x in chain), "differences": [x for x in chain if x["ecarts"]],
                   "last_hash": reg[-1]["hash_bloc"] if reg else None, "source": SOURCE_REGISTRY}
    common = min(x["blocks"] for x in rows.values())
    same = len({R.canon(files.registries[p][:common]) for p in PROCESSES}) == 1
    agg = files.registries[R.AGREGATEUR]
    done = {b["index"] for b in agg}
    extra = [b for b in reconstructed if b["index"] not in done]
    comparison = []
    by_index = {b["index"]: b for b in agg}
    for b in reconstructed:
        if b["index"] in by_index:
            comparison.append({"round": b["index"], "identical": R.canon(b) == R.canon(by_index[b["index"]])})
    return {"processes": rows, "copies_identical": same, "common_blocks": common,
            "all_same_length": len({x["blocks"] for x in rows.values()}) == 1, "aggregator_blocks": agg + extra,
            "reconstructed_rounds": [b["index"] for b in extra], "source_reconstructed": SOURCE_RECONSTRUCTED if extra else None,
            "comparison_with_registry": comparison}


def last_messages(messages: list, tail: int) -> list:
    """One line per message: sender, receiver, type, and what the receiver did with it (signature checked in x ms, or refused).
    A process checking its own message has no line. verif_ms: journals written since 31/10/2026, absent before."""
    by_key, rows = {}, []
    ordered = sorted(messages, key=lambda x: x["t"])
    for m in ordered:
        if m["sens"] == "envoye":
            row = {"t": m["t"], "kind": "envoye", "performative": m.get("performative"), "protocol": m.get("protocol"), "type": MESSAGE_TYPES.get(m.get("type"), m.get("type")),
                   "sender": m["process"], "receiver": m.get("destinataire"), "round": m["round"], "signature_ok": None, "verif_ms": None, "status": None}
            rows.append(row)
            by_key[(m["round"], m.get("type"), m["process"], m.get("destinataire"))] = row
        elif m["sens"] == "refuse":
            rows.append({"t": m["t"], "kind": "refuse", "performative": None, "protocol": None, "type": MESSAGE_TYPES.get(m.get("type"), m.get("type")),
                         "sender": m.get("emetteur_annonce"), "receiver": m["process"], "round": m["round"], "signature_ok": False, "verif_ms": None, "status": m.get("statut")})
    for m in ordered:                 # second pass: a fast receiver can log its acceptance before the sender logs the sending
        if m["sens"] == "accepte":
            row = by_key.get((m["round"], m.get("type"), m.get("emetteur"), m["process"]))
            if row:
                row.update(kind="accepte", signature_ok=True, verif_ms=m.get("verif_ms"), status=m.get("statut"))
    return rows[-int(tail):]


def agent_view(files: RunFiles) -> dict:
    """{agent: {state, label, fraction, round}}: last state of its journal; fraction = its place in the 8 states of a round."""
    out = {}
    for a in R.NOMS:
        last = files.states[a][-1] if files.states[a] else None
        known = bool(last) and last[1] in AGENT_STATES
        out[a] = {"state": last[1] if last else None, "round": last[0] if last else None,
                  "label": AGENT_LABELS[AGENT_STATES.index(last[1])] if known else (last[1] if last else None),
                  "fraction": (AGENT_STATES.index(last[1]) + 1) / len(AGENT_STATES) if known else None}
    return out


def startup_view(files: RunFiles) -> dict:
    """What the start of a run shows: XMPP connections in their order, contract deployed."""
    d = files.deployment or {}
    return {"connected": sorted(files.connected, key=lambda p: files.connected[p] or 0), "address": d.get("contract_address"), "block": d.get("block_number")}


def event_feed(files: RunFiles, rows: list, exclusions=None) -> list:
    """Key events of the run, in order, read in its files and, for the exclusions, on the chain: {t, round, kind, text}."""
    written = {(x["agent"], x["round"]): x["block"] for x in (exclusions or [])}
    events, seen = [], set()
    recovered = {x["round"]: x for x in recoveries(rows)}
    for x in rows:
        r, t = x["round"], files.round_end.get(x["round"])
        rejected = [a for a in x["consensus"] if x["consensus"][a] == "REJECTED"]
        first = [a for a in rejected if a not in seen]
        if first:
            events.append({"t": t, "round": r, "kind": "detection", "text": f"détection : {', '.join(first)} rejeté{'s' if len(first) > 1 else ''} par le vote pour la première fois"})
        elif rejected:
            events.append({"t": t, "round": r, "kind": "rejet", "text": f"rejet par le vote : {', '.join(rejected)}"})
        seen.update(rejected)
        if x["nouveaux_exclus"]:                       # one line naming every agent excluded in the round
            names = sorted(x["nouveaux_exclus"], key=lambda a: R.NOMS.index(a) if a in R.NOMS else len(R.NOMS))
            on = {a: written.get((a, r)) for a in names}
            blocks = sorted({b for b in on.values() if b})
            if all(on.values()):
                text = f"exclusion on-chain de {' et '.join(names)} (bloc{'s' if len(blocks) > 1 else ''} {', '.join(map(str, blocks))})"
            else:
                read = [a for a in names if on[a]]
                text = f"exclusion de {' et '.join(names)} (registre du round ; " + (f"on-chain pour {' et '.join(read)})" if read else "chaîne non lue)")
            events.append({"t": t, "round": r, "kind": "exclusion", "text": text})
        if x["aucun_accepte"]:
            events.append({"t": t, "round": r, "kind": "gel", "text": NO_AGGREGATION})
        elif r in recovered:
            y = recovered[r]
            why = f"modèle global figé au R{r - 1}" if y["after_frozen"] else f"modèle global du R{r - 1} avec {', '.join(y['cheaters'])}"
            events.append({"t": t, "round": r, "kind": "reprise", "text": f"reprise du F1 VAL : {y['before']:.3f} → {y['after']:.3f}, seuls honnêtes après un {why}".replace(".", ",")})
    return events


def message_view(files: RunFiles, tail: int) -> dict:
    """Numbers by type and by round, and the last messages: performative, sender, receiver, round, signature result."""
    sent = [m for m in files.messages if m["sens"] == "envoye"]
    by = Counter(f"{m['protocol']}|{m['round']}" for m in sent)
    links = Counter(f"{m['process']}>{m.get('destinataire')}" for m in sent)
    last = last_messages(files.messages, tail) if tail else []
    blobs = Counter(p for p, _, _ in {(m["process"], m["round"], m.get("type")) for m in sent if m.get("type") in BLOB_TYPES})
    return {"blobs": dict(blobs), "sent": len(sent), "received": sum(m["sens"] == "recu" for m in files.messages),
            "accepted": sum(m["sens"] == "accepte" for m in files.messages),
            "refused": sum(m["sens"] == "refuse" for m in files.messages),
            "by_protocol_and_round": dict(by), "links": dict(links), "last": last, "rejections": list(files.rejections),
            "bad_lines": files.bad_lines}


def live_round(files: RunFiles, chain, round_):
    """Round in progress: active agents and what the contract has already received. The votes are events read on the chain; the F1 of a
    vote is in no live source: it arrives with the block."""
    if chain is None or not round_ or round_ <= len(files.history):
        return None
    active = active_agents(files, round_)
    votes = chain.votes(round_)
    return {"round": round_, "active": active, "votes": votes, "decisions": chain.decisions(round_), "n_votes": sum(len(v) for v in votes.values()),
            "n_expected": len(active) * (len(active) - 1)}


def transaction_view(files: RunFiles) -> dict:
    """transactions.jsonl of the 6 processes: bilan per round (the events read on the chain are in the chain field)."""
    per_round = {}
    for t in files.transactions:
        x = per_round.setdefault(int(t["round"]), {"n": 0, "gas": 0, "types": Counter()})
        x["n"] += 1
        x["gas"] += t["gas_utilise"]
        x["types"][t["type"]] += 1
    for x in per_round.values():
        x["types"] = dict(x["types"])
    return {"n": len(files.transactions), "gas": sum(t["gas_utilise"] for t in files.transactions), "per_round": per_round}


def majority_of(n_voters: int):
    """Votes needed to decide a candidate: FLTrustRegistry.sol, votersPerCandidate / 2 + 1; under 2 voters, no decision."""
    return n_voters // 2 + 1 if n_voters >= 2 else None


def round_view(block: dict) -> dict:
    """Cross evaluation, votes and consensus of one round, from its real block and nothing else: matrix[evaluator][model] =
    {f1, vote}, the diagonal being the F1 of the agent on its own model (vote None)."""
    c = block["contenu"]
    active = list(c["actifs"])

    def cell(evaluator, model):
        if evaluator == model:
            return {"f1": c["f1_propres"].get(evaluator), "vote": None}
        return {"f1": (c["scores"].get(evaluator) or {}).get(model), "vote": (c["votes"].get(evaluator) or {}).get(model)}
    rows = []
    for a in active:
        cast = [(c["votes"].get(v) or {}).get(a) for v in active if v != a]
        rows.append({"agent": a, "accept": cast.count("ACCEPT"), "reject": cast.count("REJECT"), "majority": majority_of(len(cast)),
                     "decision": c["consensus"][a], "trust": c["confiance"][a], "weight": c["poids"].get(a)})
    return {"round": c["round"], "active": active, "matrix": {i: {j: cell(i, j) for j in active} for i in active}, "consensus": rows,
            "new_excluded": list(c["nouveaux_exclus"]), "no_aggregation": bool(c["aucun_accepte"]), "not_enough_voters": list(c["votants_insuffisants"])}


def agent_rows(blocks: list, rows: list) -> dict:
    """What the card of each agent says about the last block: status, trust and the value before it, own F1, and its role, read in
    historique.json, known from the end of the first round. An agent without a value has None: nothing replaces it."""
    last = blocks[-1]["contenu"] if blocks else None
    before = blocks[-2]["contenu"] if len(blocks) > 1 else None
    excluded = {a: b["contenu"]["round"] for b in blocks for a in b["contenu"]["nouveaux_exclus"]}
    cheaters = {a for x in rows for a in x["malveillants"]}
    out = {}
    for a in R.NOMS:
        status = None
        if a in excluded:
            status = STATUS_EXCLUDED
        elif last and a in last["consensus"]:
            status = DECISION_STATUS[last["consensus"][a]]
        out[a] = {"status": status, "excluded_round": excluded.get(a), "round": last["round"] if last else None,
                  "trust": last["confiance"].get(a) if last else None, "previous_trust": before["confiance"].get(a) if before else None,
                  "own_f1": last["f1_propres"].get(a) if last else None, "malicious": (a in cheaters) if rows else None}
    return out


def demo_view(files: RunFiles):
    """A demonstration run says what it is. Its comparison with a reference run is given by the proof tool, for the report."""
    return {"is_demo": True, "banner": DEMO_TEXT} if files.demo else None


def read_finalized(run_dir) -> list:
    """finalizeRound transactions of the aggregator (round, t_recu), read from its journal of transactions."""
    raw = read_bytes(Path(run_dir) / R.AGREGATEUR / "transactions.jsonl")
    rows = []
    for line in (raw or b"").decode("utf-8", errors="replace").splitlines():
        try:
            x = json.loads(line)
        except ValueError:
            continue
        if x.get("type") == "finalizeRound":
            rows.append({"round": x["round"], "t_recu": x["t_recu"]})
    return rows


def run_scenario(run_id):
    return run_id.rsplit("-", 1)[0] if run_id and "-" in run_id else None


def read_state_file():
    state = read_json(STATE_FILE)
    return state if isinstance(state, dict) else None


def list_runs() -> list:
    """Real runs, newest first: {dir, name, scenario, run_id, started_at, finished_at, status, prestart}. A prestarted run that ended
    without its click never ran a round: it is not a run of the list."""
    state = read_state_file() or {}
    folders = sorted(LIVE.glob("run_*")) if LIVE.exists() else []
    folders += [OUTPUT / f"run_{s}" for s in R.SCENARIOS]
    rows = []
    for d in folders:
        raw = read_bytes(d / "run_id.txt")
        if raw is None:
            continue
        run_id = raw.decode("ascii", errors="replace").strip()
        m = _RUN_ID.search(run_id)
        started = datetime.datetime.strptime(m.group(1), "%Y%m%d%H%M%S").timestamp() if m else None
        prestart, clicked = prestart_of(d)
        info = run_status(d, run_id, state, _default.containers if _default else None)
        if prestart and clicked is None and info["status"] not in ACTIVE_STATES:
            continue
        rows.append({"dir": str(d), "name": d.name, "run_id": run_id, "scenario": run_scenario(run_id), "started_at": started,
                     "demo": (d / DEMO_FILE).exists(), "prestart": prestart, **info})
    return sorted(rows, key=lambda x: x["started_at"] or 0, reverse=True)


_FOLDER_TIME = re.compile(r"_(\d{8}_\d{6})(?:_demo)?$")
_R1_OPEN = re.compile(r"^\[(\d\d):(\d\d):(\d\d)\] aggregateur \| R01 etat OUVERTURE_ROUND")
_startup_cache = {}


def startup_seconds(run_dir):
    """Seconds from the folder of a run (its name holds the time the launcher took after its first controls) to the opening of R1 in the journal
    of the aggregator; None if either is missing. A finished run never changes: read once."""
    run_dir = Path(run_dir)
    if run_dir.name in _startup_cache:
        return _startup_cache[run_dir.name]
    m = _FOLDER_TIME.search(run_dir.name)
    raw = read_bytes(run_dir / R.AGREGATEUR / "journal.log")
    value = None
    if m and raw is not None:
        start = datetime.datetime.strptime(m.group(1), "%Y%m%d_%H%M%S")
        for line in raw.decode("utf-8", errors="replace").splitlines():
            o = _R1_OPEN.match(line)
            if o:
                opened = start.replace(hour=int(o.group(1)), minute=int(o.group(2)), second=int(o.group(3)))
                value = (opened - start).total_seconds() % 86400          # a run started before midnight opens R1 after it
                break
    _startup_cache[run_dir.name] = value
    return value


def startup_history(runs=None) -> dict:
    """Typical start of the real system: median of startup_seconds over the demonstration runs that have ended, started normally (a
    prestarted run opens R1 at its click, not at the end of its start). {median_s, n, source}."""
    rows = [x for x in (runs if runs is not None else list_runs()) if x["demo"] and x["status"] in ("termine", "termine_avec_ecarts") and not x.get("prestart")]
    values = sorted(v for v in (startup_seconds(x["dir"]) for x in rows) if v is not None)
    median = (values[len(values) // 2] if len(values) % 2 else (values[len(values) // 2 - 1] + values[len(values) // 2]) / 2) if values else None
    return {"median_s": median, "n": len(values), "source": "dossier du run → ouverture du R1, journal de l'agrégateur"}


def run_status(run_dir: Path, run_id, state, containers) -> dict:
    """{status, status_label, finished_at}: en_cours.json for the run it names, else the files of the run. A run announced
    as running whose aggregator has stopped: finished if it ended normally (the launcher is still checking the run and
    has not updated en_cours.json yet), else interrupted."""
    run_dir = Path(run_dir)
    result = run_dir / R.AGREGATEUR / "resultat.json"
    finished_at = os.path.getmtime(result) if result.exists() else None
    if state and state.get("run_id") == run_id:
        status = state.get("statut")
        if status == "en_cours" and containers is not None:
            aggregator = containers.get("v2-fix3-aggregator", {})
            if aggregator.get("state") != "running":
                status = "termine" if finished_at is not None and aggregator.get("exit_code") in (0, None) else "interrompu"
        if status not in ACTIVE_STATES and finished_at is None:
            journal = run_dir / R.AGREGATEUR / "journal.log"
            finished_at = os.path.getmtime(journal) if journal.exists() else None
        return {"status": status, "status_label": STATUS_LABELS.get(status, status), "finished_at": finished_at}
    if finished_at is not None:
        return {"status": "termine", "status_label": STATUS_LABELS["termine"], "finished_at": finished_at}
    journal = run_dir / R.AGREGATEUR / "journal.log"
    return {"status": "interrompu", "status_label": STATUS_LABELS["interrompu"],
            "finished_at": os.path.getmtime(journal) if journal.exists() else None}


# -------------------------------------------------------------------------------------------------------- sources
class Sources:
    """Reads kept between two snapshots. background=True: two daemon threads, stopped while no page asks (IDLE_S)."""

    def __init__(self, runner=None, rpc=None, addresses=None, compare=None, background=True, clock=time.time,
                 scale=None, chain_id=None, state_reader=read_state_file):
        self.runner, self.rpc, self.compare, self.background, self.clock = runner, rpc or LC.Rpc(), compare, background, clock
        self.addresses, self.scale, self.chain_id, self.state_reader = addresses, scale, chain_id, state_reader
        self.lock = threading.RLock()
        self.chain_lock = threading.Lock()
        self.files, self.chains, self.verifications, self.final_model, self.chain_errors = {}, {}, {}, {}, {}
        self.chain_at, self.reconstructed = {}, {}
        self.containers = None
        self.stats, self.redis, self.prosody, self.docker_reason = None, None, None, None
        self.docker_at, self.stats_at, self.redis_at = None, None, None
        self.llm, self.llm_at = None, None
        self.head_state = None
        self.redis_rate, self._redis_previous = None, None
        self.redis_reason = None
        self.timings = {}
        self.selected, self.last_request = None, 0.0
        self.names = LD.containers()
        self._threads, self._stop = [], threading.Event()

    # ---------------------------------------------------------------------------------------------------- lifecycle
    def start(self):
        with self.lock:
            if self._threads:
                return
            self._stop.clear()
            for target in (self._files_loop, self._docker_loop):
                t = threading.Thread(target=target, daemon=True, name=f"live-{target.__name__}")
                t.start()
                self._threads.append(t)

    def stop(self):
        self._stop.set()
        for t in self._threads:
            t.join(LD.TIMEOUT_S + 2)
        self._threads = []

    def _wanted(self) -> bool:
        return time.monotonic() - self.last_request < IDLE_S

    def _files_loop(self):
        while not self._stop.is_set():
            t0 = time.monotonic()
            if self.selected is not None and self._wanted():
                self.refresh_run(self.selected)
            self._stop.wait(max(MIN_PAUSE_S, FILES_PERIOD_S - (time.monotonic() - t0)))

    def _docker_loop(self):
        while not self._stop.is_set():
            t0 = time.monotonic()
            if self._wanted():
                self.refresh_docker()                     # `docker stats` alone takes about 2 s: period, not pause
            self._stop.wait(max(MIN_PAUSE_S, DOCKER_PERIOD_S - (time.monotonic() - t0)))

    # ------------------------------------------------------------------------------------------------------- reads
    def _files_of(self, run_dir) -> RunFiles:
        key = str(run_dir)
        with self.lock:
            if key not in self.files:
                self.files[key] = RunFiles(run_dir)
            return self.files[key]

    def refresh_files(self, run_dir) -> RunFiles:
        t0 = time.perf_counter()
        files = self._files_of(run_dir)
        with self.lock:
            files.refresh(self.clock())
        self.timings["files_s"] = time.perf_counter() - t0
        return files

    def _chain_of(self, key: str, files: RunFiles):
        if key in self.chains or not files.deployment:
            return self.chains.get(key)
        scale = self.scale or fl_service.read_contract_constants(ROOT)["raw"]["TRUST_SCALE"]
        chain_id = self.chain_id if self.chain_id is not None else chain_live.config()["chain_id"]
        network = read_json(R.RESEAU) or {}
        names = {x["name"]: x["address"] for x in network["validators"]} if "validators" in network else {}
        self.chains[key] = LC.ChainReader(files.deployment, self.rpc, self.addresses or R.adresses(), R.NOMS, scale,
                                          compare=self.compare, chain_id=chain_id, validator_names=names)
        return self.chains[key]

    def refresh_chain(self, run_dir) -> None:
        """One read at a time: the button and the background thread would read the same events twice, and count them twice."""
        with self.chain_lock:
            self._refresh_chain(run_dir)

    def _refresh_chain(self, run_dir) -> None:
        """New events, then the rounds that are not verified yet (the registry of the round is the reference)."""
        t0 = time.perf_counter()
        key, files = str(run_dir), self._files_of(run_dir)
        try:
            chain = self._chain_of(key, files)
            if chain is None:
                self.chain_errors[key] = "contrat du run absent du dossier"
                return
            ended = (Path(run_dir) / R.AGREGATEUR / "resultat.json").exists()
            blocks_tx = [t["bloc"] for t in files.transactions]
            chain.poll(max(blocks_tx) if ended and blocks_tx else None)
            with self.lock:
                agg = list(files.registries[R.AGREGATEUR])
                self._rebuild_missing(key, files, chain)
                extra = self.reconstructed.get(key, [])
                done = {b["index"] for b in agg}
                missing = [b for b in extra if b["index"] not in done]
            self.verifications[key] = chain.verify(agg + missing, recomputed_root, [b["index"] for b in missing])
            self.chain_errors[key], self.chain_at[key] = None, self.clock()
        except LC.ChainUnavailable as e:
            self.chain_errors[key] = str(e)
        except Exception as e:                       # a read never stops the page; the type is enough to know why
            self.chain_errors[key] = f"lecture de la chaîne interrompue ({type(e).__name__})"
        finally:
            self.timings["chain_s"] = time.perf_counter() - t0

    def _rebuild_missing(self, key: str, files: RunFiles, chain) -> None:
        """Rounds of historique.json without registre.json: block rebuilt, kept for the comparison with the later file."""
        known = {b["index"]: b for b in self.reconstructed.get(key, [])}
        registry = {b["index"]: b for b in files.registries[R.AGREGATEUR]}
        previous = R.GENESE
        for h in sorted(files.history, key=lambda x: x["round"]):
            r = h["round"]
            if r not in registry and r not in known and chain.round_finalized(r):
                known[r] = reconstruct_block(h, chain.updates(r), chain.votes(r), previous)
            previous = h["hash_bloc"]
        self.reconstructed[key] = [known[r] for r in sorted(known)]

    def refresh_run(self, run_dir) -> None:
        self.refresh_files(run_dir)
        self.refresh_chain(run_dir)

    def refresh_docker(self) -> None:
        t0 = time.perf_counter()
        now = self.clock()
        try:
            self.containers = LD.read_containers(self.names, self.runner)
            self.docker_at, self.docker_reason = now, None
        except (LD.DockerUnavailable, LD.CommandRefused) as e:
            self.containers, self.docker_reason = None, str(e)
        self.timings["inspect_s"] = time.perf_counter() - t0
        self.prosody = LD.probe_tcp(LD.PROSODY_PORT)
        self.llm, self.llm_at = {"health": demo_v2.sante_llm()}, now
        self.head_state = chain_live.read_state()
        self._refresh_redis(now)
        t0 = time.perf_counter()
        running = [n for n, c in (self.containers or {}).items() if c["state"] == "running"]
        try:
            self.stats = LD.read_stats(running, self.runner)
            self.stats_at = self.clock()
        except (LD.DockerUnavailable, LD.CommandRefused):
            self.stats = None
        self.timings["stats_s"] = time.perf_counter() - t0

    def _refresh_redis(self, now: float) -> None:
        t0 = time.perf_counter()
        run_id = None
        if self.selected is not None:
            run_id = self._files_of(self.selected).run_id
        if not self.containers or self.containers.get(LD.REDIS_CONTAINER, {}).get("state") != "running":
            self.redis, self.redis_rate, self._redis_previous = None, None, None
            self.redis_reason = "conteneur Redis arrêté"
            return
        try:
            values = LD.read_redis(run_id, self.runner)
        except (LD.DockerUnavailable, LD.CommandRefused) as e:
            self.redis, self.redis_reason = None, str(e)
            return
        previous = self._redis_previous
        total = values.get("total_net_input_bytes")
        if previous and total is not None and now > previous[0]:
            self.redis_rate = (total - previous[1]) / (now - previous[0])
        self._redis_previous = (now, total) if total is not None else None
        self.redis, self.redis_reason, self.redis_at = values, None, now
        self.timings["redis_s"] = time.perf_counter() - t0

    def verify_again(self, run_dir) -> None:
        """« Tout revérifier maintenant »: the cache of the verified rounds is emptied."""
        chain = self.chains.get(str(run_dir))
        if chain is not None:
            chain.verified = {}

    # ---------------------------------------------------------------------------------------------------- the state
    def _final_model(self, key: str, files: RunFiles, blocks: list):
        """End of the run: hash of modele_final.safetensors recomputed once, compared with the last block."""
        path = files.dir / R.AGREGATEUR / "modele_final.safetensors"
        if key in self.final_model or not path.exists() or not blocks:
            return self.final_model.get(key)
        try:
            value = R.hash_modele_final({"dossier": files.dir})
            self.final_model[key] = {"hash": value, "same_as_last_block": value == blocks[-1]["contenu"]["global_hash"]}
        except Exception as e:
            self.final_model[key] = {"hash": None, "same_as_last_block": None, "reason": type(e).__name__}
        return self.final_model[key]

    def compose(self, run_dir, tail: int = 0) -> dict:
        key, now = str(run_dir), self.clock()
        files = self._files_of(run_dir)
        with self.lock:
            state = self.state_reader()
            info = run_status(files.dir, files.run_id, state, self.containers)
            live_run = info["status"] in ACTIVE_STATES
            n_rounds = None
            result = read_json(files.dir / R.AGREGATEUR / "resultat.json") if not live_run else None
            if state and state.get("run_id") == files.run_id:
                n_rounds = state.get("rounds")
            elif result:
                n_rounds = result.get("n_rounds")
            label = LIVE_LABEL if live_run else REPLAY_LABEL
            registry = registry_view(files, self.reconstructed.get(key, []))
            rows = round_rows(files.history, registry["aggregator_blocks"])
            where = str(files.dir.relative_to(ROOT)).replace("\\", "/") if files.dir.is_relative_to(ROOT) else files.dir.name
            out = {"at": now, "run": {"dir": str(files.dir), "name": files.dir.name, "run_id": files.run_id,
                                      "scenario": run_scenario(files.run_id), "status": info["status"],
                                      "status_label": info["status_label"], "live": live_run,
                                      "finished_at": info["finished_at"], "n_rounds": n_rounds, "label": label, "demo": None},
                   "progress": field(current_progress(files, n_rounds, now), f"{where}/*/journal.log", files.at, label),
                   "rounds": field(rows, f"{where}/aggregateur/historique.json", files.at, label),
                   "registry": field(registry, f"{where}/*/registre.json", files.at, label),
                   "messages": field(message_view(files, tail), f"{where}/*/acl.jsonl", files.at, label),
                   "transactions": field(transaction_view(files), f"{where}/*/transactions.jsonl", files.at, label),
                   "agents": field(agent_view(files), f"{where}/*/journal.log", files.at, label),
                   "startup": field(startup_view(files), f"{where}/contract_deployed.json, journaux du run", files.at, label)}
            out["run"]["demo"] = demo_view(files)
            events_rows = rows
        out["containers"] = self._containers_field(now)
        out["xmpp"] = self._xmpp_field(files, now, label)
        out["redis"] = self._redis_field(info["status"], now)
        out["llm"] = self._llm_field(now)
        out["head"] = self.head_state
        out.update(self._chain_fields(key, files, registry, now, info["status"]))
        progress_value = out["progress"]["value"]
        out["live_round"] = live_round(files, self.chains.get(key) if out["chain"]["state"] == "ok" else None, progress_value["round"]) if live_run else None
        chain = out["chain"]["value"] if out["chain"]["state"] == "ok" else None
        out["events"] = field(event_feed(files, events_rows, chain["exclusions"] if chain else None), f"{where}/aggregateur, événements du contrat", files.at, label)
        return out

    def system(self) -> dict:
        """The services without any run: what the page shows at rest."""
        now = self.clock()
        return {"containers": self._containers_field(now), "redis": self._redis_field("", now), "llm": self._llm_field(now), "head": self.head_state,
                "prosody": self.prosody}

    def _containers_field(self, now: float) -> dict:
        source = "docker inspect, docker stats"
        if self.containers is None:
            if self.docker_reason is None:
                return connecting(source, now)
            return unavailable(source, self.docker_at or now, self.docker_reason)
        rows = {}
        for name, c in self.containers.items():
            s = (self.stats or {}).get(name) or {}
            rows[name] = {**c, "uptime_s": now - c["started_at"] if c["state"] == "running" and c["started_at"] else None,
                          "cpu_pct": s.get("cpu_pct"), "mem_mib": s.get("mem_mib"), "mem_limit_mib": s.get("mem_limit_mib"),
                          "stats_at": self.stats_at if s else None}
        return field(rows, source, self.docker_at)

    def _xmpp_field(self, files: RunFiles, now: float, label: str) -> dict:
        names = {service: nom for service, nom in R.AGENTS}
        presence = {names[k]: v for k, v in files.presence.items() if k in names}
        source = "port 15222, journaux du run"
        if self.prosody is None:
            return connecting(source, now)
        return field({"reachable": self.prosody, "connected": sorted(files.connected), "presence": presence,
                      "health": (self.containers or {}).get("v2-prosody", {}).get("health")}, source, self.docker_at or now, label)

    def _redis_field(self, status: str, now: float) -> dict:
        source = "docker exec v2-fix3-redis : PING, INFO memory, INFO stats, DBSIZE, comptage SCAN"
        if not self.redis:
            health = (self.containers or {}).get(LD.REDIS_CONTAINER, {}).get("health")
            if self.redis_reason is None or health == "starting" or status == "demarrage":
                return connecting(source, now)
            return unavailable(source, self.redis_at or now, self.redis_reason)
        return field({**self.redis, "input_rate_bytes_s": self.redis_rate}, source, self.redis_at)

    def _llm_field(self, now: float) -> dict:
        source = "/health du serveur LLM, 127.0.0.1:18504"
        if self.llm is None:
            return connecting(source, now)
        h = self.llm["health"]
        if not h:
            return unavailable(source, self.llm_at, "serveur LLM arrêté")
        return field({"modele": h.get("modele"), "busy": bool(h.get("busy")), "provenance_ok": bool(h.get("provenance_ok"))}, source, self.llm_at)

    def _chain_fields(self, key: str, files: RunFiles, registry: dict, now: float, status: str) -> dict:
        chain, reason = self.chains.get(key), self.chain_errors.get(key)
        source = "JSON-RPC 127.0.0.1:18545, contrat du dossier du run"
        if chain is None or self.chain_at.get(key) is None:
            if reason is None or status == "demarrage":      # the contract of a run that starts may not be deployed yet
                return {"chain": connecting(source, now), "verification": connecting(source, now)}
            return {"chain": unavailable(source, now, reason), "verification": unavailable(source, now, reason)}
        value = {"head": chain.head, "validators": chain.validators, "peers": chain.peers, "contract": chain.view.address,
                 "first_block": chain.view.first_block, "transactions": chain.transactions(), "n_events": len(chain.logs),
                 "by_validator": chain.per_validator(), "exclusions": chain.exclusions(), "deploy_gas": chain.deploy_gas,
                 "rpc_batches": self.rpc.requests}
        # chain silent: never its last values as if they were current; the rounds already verified stay, with their time
        chain_field = unavailable(source, self.chain_at[key], reason) if reason else field(value, source, self.chain_at[key], READ_LABEL)
        results = dict(self.verifications.get(key) or {})
        verdict = {"rounds": results, "n_rounds": len(results),
                   "n_verified": sum(x["label"] == LC.VERIFIED for x in results.values()),
                   "n_mismatch": sum(x["label"] == LC.MISMATCH for x in results.values()),
                   "chain_answering": reason is None, "final_model": self._final_model(key, files, registry["aggregator_blocks"])}
        label = VERIFIED_LABEL if results and verdict["n_verified"] == len(results) else READ_LABEL
        return {"chain": chain_field, "verification": field(verdict, source, self.chain_at[key], label)}


_default = None
_default_lock = threading.Lock()


def default_sources() -> Sources:
    """One set of background readers per server process."""
    global _default
    with _default_lock:
        if _default is None:
            _default = Sources()
        return _default


_preheat_started = False


def latest_run():
    """Folder of the newest real run, or None."""
    runs = list_runs()
    return runs[0]["dir"] if runs else None


def active_run():
    """Folder of the run in progress, or None. en_cours.json first: the page asks at each refresh."""
    state = read_state_file()
    if not state or state.get("statut") not in ACTIVE_STATES or not state.get("dossier_run"):
        return None
    folder = OUTPUT / state["dossier_run"]
    info = run_status(folder, state.get("run_id"), state, _default.containers if _default else None)
    return str(folder) if info["status"] in ACTIVE_STATES else None


def waiting_click(run_dir) -> bool:
    """A prestarted run that has not been launched (no continuer_R01): no round has run."""
    prestart, clicked = prestart_of(run_dir)
    return prestart and clicked is None


def shown_run(session):
    """Run shown by the page: the run in progress, else the run opened in this session (started here, « Historique », ?run=), else None: the page is at rest.
    A prestarted run waiting for its click does not replace a finished run that the session shows (« Historique », the run just ended)."""
    active = active_run()
    if active:
        chosen = session["p3_run"] if "p3_run" in session else None
        if chosen and chosen != active and waiting_click(active) and not waiting_click(chosen):
            return chosen
        session["p3_run"] = active
        return active
    return session["p3_run"] if "p3_run" in session else None


def default_run(finished: bool = False):
    """Run shown by default: the run in progress (unless finished=True), else the newest finished run, else None."""
    runs = list_runs()
    for wanted in (() if finished else ACTIVE_STATES, ("termine", "termine_avec_ecarts")):
        for x in runs:
            if x["status"] in wanted:
                return x["dir"]
    return None


def system_snapshot(sources: Sources = None) -> dict:
    """State of the services, with or without a run. Reads nothing itself: the readers run in the background."""
    src = sources or default_sources()
    src.last_request = time.monotonic()
    if src.background:
        src.start()
    else:
        src.refresh_docker()
    return src.system()


def history_rows() -> list:
    """Runs that have ended, newest first, read only when « Historique » is open: date, scenario, rounds and verdict of the launcher."""
    out = []
    for x in list_runs():
        if x["status"] in ACTIVE_STATES:
            continue
        folder = Path(x["dir"])
        verification = read_json(folder / "verification_onchain.json")
        result = read_json(folder / R.AGREGATEUR / "resultat.json")
        n = result.get("n_rounds") if isinstance(result, dict) else None
        ok = verification.get("ok") if isinstance(verification, dict) else None
        out.append({**x, "n_rounds": n, "verified": ok})
    return out


def registries(run_dir, sources: Sources = None) -> dict:
    """Copies of the registries of a run, for the falsification of page 3. {process: list of blocks}."""
    src = sources or default_sources()
    files = src._files_of(run_dir)
    if files.at is None:
        src.refresh_files(run_dir)
    with src.lock:
        return {p: list(v) for p, v in files.registries.items()}


def verify_now(run_dir, sources: Sources = None) -> None:
    """« Tout revérifier maintenant »: every round compared again with the contract, at once."""
    src = sources or default_sources()
    src.verify_again(run_dir)
    src.refresh_run(run_dir)


def preheat(sources: Sources = None, run_dir=None) -> threading.Thread:
    """Called when the console opens, so that the first look at the live page does not pay for the imports of web3 and of
    the dashboard (about 9 s, measured): imports and a first read of the newest run, in the background. Once per process."""
    global _preheat_started
    with _default_lock:
        if _preheat_started and sources is None:
            return None
        _preheat_started = True

    def warm():
        try:
            LC.preload()
            src = sources or default_sources()
            target = run_dir or latest_run()
            if target is not None:
                src.refresh_run(target)
        except Exception:                 # a console without a chain or a run opens normally
            pass
    t = threading.Thread(target=warm, daemon=True, name="live-preheat")
    t.start()
    return t


def snapshot(run_dir, sources: Sources = None, tail: int = 0) -> dict:
    """Dated state of the whole system for one run (`tail`: number of last messages). Never raises for a missing source."""
    src = sources or default_sources()
    src.selected = str(run_dir)
    src.last_request = time.monotonic()
    if src.background:
        if src._files_of(run_dir).at is None:           # first look at this run: its files are read at once (milliseconds)
            src.refresh_files(run_dir)
        src.start()
    else:
        src.refresh_docker()
        src.refresh_run(run_dir)
    return src.compose(run_dir, tail)
