"""
What the page of the real system shows, computed from a snapshot of core/live_system.py. Pure functions, no Streamlit, no HTML: every
number below comes from a file of the run or from the contract, and a value that does not exist is None, never replaced. The scores of the
global model are F1 macro and ACC: the runtime computes no weighted F1 (src_fl/simulation.metriques).
"""
import time
from collections import Counter

from demo_lab.core import live_system as LS

AGENTS = tuple(LS.R.NOMS)
VERIFIED, MISMATCH = "ON-CHAIN VERIFIED", "MISMATCH"
AGENT_ACTIONS = {"ATTENTE_ROUND": "attend l'ouverture", "ENTRAINEMENT": "entraîne localement", "PUBLICATION": "envoie son modèle", "EVALUATION_PAIRS": "évalue les autres",
                 "VOTE": "vote", "CONSENSUS": "attend la décision", "VERIFICATION_GLOBAL": "reçoit le global", "REGISTRE": "écrit le registre"}
AGGREGATOR_LABELS = dict(zip(LS.AGGREGATOR_STATES, ("OUVERTURE", "COLLECTE", "CONSENSUS", "AGRÉGATION", "MODÈLE GLOBAL", "BLOCKCHAIN")))
NET_LINE = ("entraînement local, pas de trafic", "modèles → Redis + messages signés", "évaluation locale", "votes → contrat", "finalizeVoting → contrat",
            "agrégation → modèle global", "ancrage du bloc · QBFT")
ACL, WEIGHTS, TX, BLOCK = "acl", "weights", "tx", "block"
SCENARIO_DIR = LS.ROOT / "docker" / "shared_v2" / "scenarios"
CONCERTED_MIN = 2              # malicious agents of a round needed for a concerted vote (collusion)


def frc(v, digits: int = 3) -> str:
    return "—" if v is None else f"{float(v):.{digits}f}".replace(".", ",")


def plural(word: str, names) -> str:
    """« Gateway accepté », « RPi_Zero, Gateway acceptés »."""
    return f"{', '.join(names)} {word}{'s' if len(names) > 1 else ''}"


def scenario_attackers(scenario):
    """Attackers the scenario declares (docker/shared_v2/scenarios/<scenario>.json, read by the runtime), or None if it cannot be read."""
    data = LS.read_json(SCENARIO_DIR / f"{scenario}.json") if scenario else None
    return list(data["attaquants"]) if isinstance(data, dict) and isinstance(data.get("attaquants"), list) else None


def blocks_of(s: dict) -> list:
    return s["registry"]["value"]["aggregator_blocks"]


def verification_of(s: dict) -> dict:
    return s["verification"]["value"]["rounds"] if s["verification"]["state"] == "ok" else {}


def n_rounds_of(s: dict) -> int:
    return max([int(s["run"]["n_rounds"] or 0), *(x["round"] for x in s["rounds"]["value"]), int(s["progress"]["value"]["round"] or 0)])


def is_verified(s: dict, r: int) -> bool:
    x = verification_of(s).get(r)
    return bool(x and x["label"] == VERIFIED)


def status_line(s) -> dict:
    """The light at the top of the page."""
    if s is None:
        return {"text": "Système prêt — aucun run en cours", "kind": "idle", "live": False}
    p, run = s["progress"]["value"], s["run"]
    if p["paused_round"] and run["live"]:
        return {"text": f"Run en pause · R{p['rounds_done']} vérifié · le système attend" if is_verified(s, p["rounds_done"]) else f"Run en pause · R{p['rounds_done']} terminé", "kind": "wait", "live": True}
    if run["live"]:
        if p["round"] and p["phase"]:
            return {"text": f"Run en cours · R{p['round']} · {p['phase']}", "kind": "run", "live": True}
        return {"text": "Run en démarrage" if run["status"] == "demarrage" else "Run en cours", "kind": "run", "live": True}
    n, ok = len(s["rounds"]["value"]), sum(is_verified(s, x["round"]) for x in s["rounds"]["value"])
    if s["verification"]["state"] == "connexion":
        return {"text": f"Run {run['status_label']} — vérification en cours", "kind": "run", "live": False}
    if run["status"] == "interrompu":
        return {"text": f"Run interrompu — {ok}/{n} rounds vérifiés", "kind": "stop", "live": False}
    return {"text": f"Run terminé — {ok}/{n} rounds vérifiés", "kind": "ok" if n and ok == n else "wait", "live": False}


def key_events(rows: list, exclusions=None) -> list:
    """Events written under the cells of the band, each at the start of its round, deduced from the decisions of the run: first acceptance of a
    cheater, first rejection of a cheater, exclusions (« on-chain » only if the contract event has been read), first recovery of the F1
    (LS.recoveries). The other rounds where a cheater is accepted have a dot on their cell (round_cells)."""
    written = {(x["agent"], x["round"]) for x in (exclusions or [])}
    out, accepted, rejected = [], False, False
    first_recovery = next(iter(LS.recoveries(rows)), None)
    for x in rows:
        r = x["round"]
        if not accepted and x["acceptes_malveillants"]:
            accepted = True
            out.append({"round": r, "kind": "wait", "text": f"R{r} · {plural('accepté', x['acceptes_malveillants'])}"})
        refused = [a for a in x["malveillants"] if x["consensus"].get(a) == "REJECTED"]
        if not rejected and refused:
            rejected = True
            out.append({"round": r, "kind": "wait", "text": f"R{r} · {plural('rejeté', refused)}"})
        if x["nouveaux_exclus"]:
            chain = all((a, r) in written for a in x["nouveaux_exclus"])
            out.append({"round": r, "kind": "bad", "text": f"R{r} · exclusion on-chain" if chain else f"R{r} · exclusion"})
        if first_recovery and first_recovery["round"] == r:
            out.append({"round": r, "kind": "ok", "text": f"R{r} · reprise du F1 {frc(first_recovery['before'])} → {frc(first_recovery['after'])}"})
    return out


def column_kind(row: dict) -> str:
    """Background of a column of the scores: the global model of this round holds the model of a cheater or stays frozen (bad), or comes from honest agents only (good)."""
    return LS.global_kind(row)


def score_columns(rows: list, n: int, current=None) -> list:
    """One column per round: F1 macro and ACC of the global model read in historique.json (ACC is written there in %)."""
    by = {x["round"]: x for x in rows}
    return [{"round": r, "f1": by[r]["val_f1"], "acc": by[r]["val_acc"] / 100 if by[r]["val_acc"] is not None else None, "kind": column_kind(by[r]), "current": False}
            if r in by else {"round": r, "f1": None, "acc": None, "kind": None, "current": r == current} for r in range(1, n + 1)]


def f1_delta(rows: list) -> dict:
    """Last F1 and its difference with the round before."""
    if not rows:
        return {"value": None, "acc": None, "delta": None, "previous_round": None}
    last = rows[-1]
    acc = last["val_acc"] / 100 if last["val_acc"] is not None else None
    if len(rows) < 2:
        return {"value": last["val_f1"], "acc": acc, "delta": None, "previous_round": None}
    return {"value": last["val_f1"], "acc": acc, "delta": last["val_f1"] - rows[-2]["val_f1"], "previous_round": rows[-2]["round"]}


def heat_rows(blocks: list, n: int, threshold: float, current=None) -> list:
    """[{agent, cells}]: trust read in the block of each round (the block is compared with the contract), a cross from the round of the exclusion."""
    excluded = {a: b["contenu"]["round"] for b in blocks for a in b["contenu"]["nouveaux_exclus"]}
    by = {b["contenu"]["round"]: b["contenu"] for b in blocks}
    out = []
    for a in AGENTS:
        cells = []
        for r in range(1, n + 1):
            gone = a in excluded and r >= excluded[a]
            if r in by:
                t = by[r]["confiance"][a]
                cells.append({"round": r, "trust": t, "below": t < threshold, "cross": gone, "gone": gone and r > excluded[a], "current": False})
            else:
                cells.append({"round": r, "trust": None, "below": False, "cross": gone, "gone": gone, "current": r == current})
        out.append({"agent": a, "cells": cells})
    return out


def cheaters_of(rows: list) -> list:
    found = {a for x in rows for a in x["malveillants"]}
    return [a for a in AGENTS if a in found]


def trust_of_cheaters(rows: list) -> list:
    """Lowest trust of the cheaters, round by round."""
    cheaters = cheaters_of(rows)
    return [min(x["confiance"][a] for a in cheaters) for x in rows] if cheaters else []


def cheater_free(s: dict) -> bool:
    """True only for a run whose scenario declares no attacker and whose finished rounds name no cheater. Before the end of R1 the roles are not
    known: False."""
    rows = s["rounds"]["value"]
    return bool(rows) and not cheaters_of(rows) and scenario_attackers(s["run"]["scenario"]) == []


def tiles(s: dict, constants: dict) -> dict:
    """The 5 numbers of the band, with their series."""
    rows, blocks = s["rounds"]["value"], blocks_of(s)
    chain = s["chain"]["value"] if s["chain"]["state"] == "ok" else None
    txs = s["transactions"]["value"]
    last = rows[-1] if rows else None
    cheaters = cheaters_of(rows)
    trust = trust_of_cheaters(rows)
    excluded_at = next((x["round"] for x in rows if x["nouveaux_exclus"]), None)
    per_round = txs["per_round"]
    last_tx = per_round[last["round"]]["n"] if last and last["round"] in per_round else None
    ok = sum(is_verified(s, x["round"]) for x in rows)
    return {"f1": {"value": last["val_f1"] if last else None, "acc": last["val_acc"] / 100 if last and last["val_acc"] is not None else None, "series": [x["val_f1"] for x in rows]},
            "trust": {"value": trust[-1] if trust else None, "series": trust, "cheaters": cheaters, "excluded_at": excluded_at, "penalty": constants["raw"]["PENALTY"] / constants["raw"]["TRUST_SCALE"],
                      "none": cheater_free(s)},
            "blocks": {"value": len(blocks)}, "tx": {"value": txs["n"], "last_round": last_tx, "active": len(last["actifs"]) if last else None},
            "verified": {"value": ok, "total": len(rows), "chain": s["chain"]["state"]}}


def round_cells(s: dict) -> list:
    """The cells of the band: verified, anchored, in progress with its share of the 7 phases, or to come."""
    p, rows = s["progress"]["value"], s["rounds"]["value"]
    done = {x["round"]: x for x in rows}
    out = []
    for r in range(1, n_rounds_of(s) + 1):
        if r in done:
            out.append({"round": r, "state": "verified" if is_verified(s, r) else "anchored", "fill": 100, "cheater_in": bool(done[r]["acceptes_malveillants"])})
        elif r == p["round"] and s["run"]["live"] and p["phase_index"] is not None:
            out.append({"round": r, "state": "current", "fill": round(100 * (p["phase_index"] + 1) / len(p["phases"])), "cheater_in": False})
        else:
            out.append({"round": r, "state": "todo", "fill": 0, "cheater_in": False})
    return out


def prestart_of(s):
    """A prestarted run waiting for its click: {ready: its R1 waits (journal of the aggregator), since: time of that wait}, else None."""
    if s is None or not s["run"]["live"]:
        return None
    p = s["progress"]["value"]
    if not p.get("prestart") or p.get("launched_at") is not None:
        return None
    return {"ready": bool(p.get("waiting_click")), "since": p.get("ready_since")}


def waiting_next(s) -> dict:
    """A run round by round in pause: the round it waits for, and whether the last block is verified (the button waits for it, unless the chain is silent)."""
    if s is None:
        return None
    p = s["progress"]["value"]
    if not s["run"]["live"] or not p["paused_round"]:
        return None
    done = p["rounds_done"]
    return {"round": p["paused_round"], "done": done, "verified": is_verified(s, done), "chain_silent": s["chain"]["state"] == "indisponible"}


def mode_line(s) -> dict:
    """The mode of the run, under the cells of the band."""
    if s is None:
        return {"text": "mode : choisir automatique ou round par round", "kind": "auto"}
    p = s["progress"]["value"]
    step = p["step_mode"]
    if prestart_of(s):
        return {"text": "pré-démarré · automatique ou round par round au clic", "kind": "auto"}
    if not s["run"]["live"]:
        when = time.strftime(" le %d/%m/%Y à %H:%M", time.localtime(s["run"]["finished_at"])) if s["run"]["finished_at"] else ""
        return {"text": f"run {s['run']['status_label']}{when} · " + ("round par round" if step else "automatique"), "kind": "wait" if step else "auto"}
    if step and p["paused_round"]:
        return {"text": "round par round · en pause", "kind": "wait"}
    if step:
        return {"text": f"round par round · R{p['round']} en cours" if p["round"] else "round par round", "kind": "wait"}
    return {"text": "automatique · les rounds s'enchaînent", "kind": "auto"}


def identity(s) -> str:
    """Which run this is: a demonstration run says so, always."""
    if s is None:
        return ""
    demo = s["run"]["demo"]
    return " · ".join(x for x in (s["run"]["scenario"], demo["banner"] if demo else None) if x)


def clocks(s: dict) -> dict:
    """Elapsed time of the run, from the journals; time left: rounds left x mean duration of a finished round."""
    p = s["progress"]["value"]
    start = p["run_started_at"]
    if start is None:
        return {"elapsed_s": None, "left_s": None}
    end = s["at"] if s["run"]["live"] else p["last_round_end"]
    return {"elapsed_s": max(0.0, end - start) if end else None, "left_s": p["eta_s"] if s["run"]["live"] else None}


def phase_steps(s: dict) -> dict:
    """The 7 phases of the current round, or of the last round when no round is running: state, real duration or running clock, mean duration."""
    p = s["progress"]["value"]
    names = p["phases"]
    means = p["phase_mean_s"]
    current = p["phase_index"] if s["run"]["live"] else None
    r = p["round"] if current is not None else p["rounds_done"]
    rows = {x["index"]: x for x in p["phase_history"].get(r, [])} if r else {}
    finished = current is None and bool(rows) and not p["paused_round"] and not s["run"]["live"]
    steps = []
    for i, name in enumerate(names):
        mean = means[name] if name in means else None
        if current is not None and i == current:
            steps.append({"name": name, "state": "on", "seconds": p["phase_elapsed_s"], "mean": mean})
        elif (current is not None and i < current) or finished or (current is None and p["paused_round"] and i in rows):
            steps.append({"name": name, "state": "done", "seconds": rows[i]["duration_s"] if i in rows else None, "mean": mean})
        else:
            steps.append({"name": name, "state": "todo", "seconds": None, "mean": mean})
    filled = 1.0 if finished or (current is None and p["paused_round"]) else 0.0
    if current is not None:
        share = min(1.0, (p["phase_elapsed_s"] or 0.0) / mean) if (mean := steps[current]["mean"]) else 0.0
        filled = (current + share) / (len(names) - 1)
    return {"round": r, "steps": steps, "filled": min(1.0, filled), "elapsed_s": p["round_elapsed_s"] if current is not None else None}


def frise(s: dict) -> dict:
    """One line per round, a width per phase: measured durations; a phase in progress grows with the display. A pause is written apart."""
    p = s["progress"]["value"]
    now = s["at"] if s["run"]["live"] else None
    rows = []
    for r in sorted(p["phase_history"]):
        parts = []
        for x in p["phase_history"][r]:
            d = x["duration_s"] if x["duration_s"] is not None else (max(0.0, now - x["started_at"]) if now is not None else 0.0)
            parts.append({"index": x["index"], "seconds": d})
        pause = p["pauses"].get(r)
        if parts or pause:
            rows.append({"round": r, "parts": parts, "total": sum(x["seconds"] for x in parts), "pause_s": pause["seconds"] if pause else None,
                         "pause_open": bool(pause and pause["end"] is None), "pause_now_s": p["paused_since_s"] if pause and pause["end"] is None else None})
    return {"rows": rows, "longest": max([x["total"] for x in rows] + [1.0])}


def card_rows(s: dict, threshold: float) -> list:
    """One card per agent, from the last block and the journals."""
    blocks, rows = blocks_of(s), s["rounds"]["value"]
    base = LS.agent_rows(blocks, rows)
    agents = s["agents"]["value"]
    m = s["messages"]["value"]
    chain = s["chain"]["value"] if s["chain"]["state"] == "ok" else None
    tx = Counter(str(t["sender"]) for t in (chain["transactions"] if chain else []))
    links = Counter()
    for k, v in m["links"].items():
        links[k.split(">")[0]] += v
    last = blocks[-1]["contenu"] if blocks else None
    words = {"ACCEPTED": "ACCEPTED", "REJECTED": "REJECTED", "ABSTAIN": "ABSTAIN"}
    live = s["run"]["live"]
    out = []
    for a in AGENTS:
        c, now = base[a], agents[a]
        if c["status"] == LS.STATUS_EXCLUDED:
            status = "EXCLU"
        elif last and a in last["consensus"]:
            status = words[last["consensus"][a]]
        else:
            status = "en cours" if live else "en attente"
        running = live and status != "EXCLU" and now["label"] is not None and not s["progress"]["value"]["paused_round"]
        doing = ("exclu, ne participe plus" if status == "EXCLU" else AGENT_ACTIONS.get(now["state"], now["label"]) if running
                 else "attend le round suivant" if live and s["progress"]["value"]["paused_round"] else f"run {s['run']['status_label']}" if s["run"]["status_label"] else "—")
        out.append({"agent": a, "status": status, "excluded_round": c["excluded_round"], "malicious": c["malicious"], "trust": c["trust"], "previous": c["previous_trust"], "threshold": threshold,
                    "own_f1": c["own_f1"], "doing": doing, "busy": bool(running), "n_msg": links[a] if a in links else 0, "n_tx": (tx[a] if a in tx else 0) if chain else None})
    return out


def decision_of(s: dict, chosen=None) -> dict:
    """The round shown by the matrix and the consensus: the choice, else the round in progress once the votes have started, else the last block. Each cell is
    read in the block; during the round, only the votes already on the chain."""
    blocks = {b["contenu"]["round"]: b for b in blocks_of(s)}
    rows = {x["round"]: x for x in s["rounds"]["value"]}
    live = s.get("live_round")
    done = sorted(blocks)
    options = done + ([live["round"]] if live else [])
    r = chosen if chosen in options else None
    if r is None:
        r = live["round"] if live and live["n_votes"] else (done[-1] if done else (live["round"] if live else None))
    if r is None:
        return {"round": None, "options": [], "view": None, "live": None}
    if r in blocks:
        view = LS.round_view(blocks[r])
        cheaters = rows[r]["malveillants"] if r in rows else []
        before = blocks[r - 1]["contenu"]["confiance"] if r - 1 in blocks else {}
        for x in view["consensus"]:
            x["trust_before"] = before.get(x["agent"])
        together = len(cheaters) >= CONCERTED_MIN            # a single cheater has no one to vote with
        for a in view["matrix"]:
            for b in view["matrix"][a]:
                view["matrix"][a][b]["concerted"] = together and a in cheaters and a != b
        return {"round": r, "options": options, "view": view, "live": None}
    n = len(live["active"])
    majority = LS.majority_of(n - 1)
    matrix = {i: {j: {"f1": None, "vote": (live["votes"].get(i) or {}).get(j) if i != j else None, "concerted": False} for j in live["active"]} for i in live["active"]}
    consensus = []
    for a in live["active"]:
        cast = [(live["votes"].get(v) or {}).get(a) for v in live["active"] if v != a]
        consensus.append({"agent": a, "accept": cast.count("ACCEPT"), "reject": cast.count("REJECT"), "majority": majority, "decision": live["decisions"].get(a), "trust": None, "weight": None})
    view = {"round": r, "active": list(live["active"]), "matrix": matrix, "consensus": consensus, "new_excluded": [], "no_aggregation": False, "not_enough_voters": []}
    return {"round": r, "options": options, "view": view, "live": {"n_votes": live["n_votes"], "n_expected": live["n_expected"],
                                                                   "decided": n > 0 and all(a in live["decisions"] for a in live["active"])}}


def decision_state(s: dict, d: dict) -> dict:
    """Where the decision of the round shown is: votes read on the chain, decision of the contract read (ConsensusResult, emitted by
    finalizeVoting), then the block of the round written by the aggregator and compared with the contract. {text, kind}."""
    if d["view"] is None:
        return {"text": "", "kind": "off"}
    r = d["round"]
    if d["live"]:
        x = d["live"]
        if x["decided"]:
            return {"text": f"décision du contrat lue (finalizeVoting) · bloc R{r} en préparation", "kind": "run"}
        if x["n_votes"] < x["n_expected"]:
            return {"text": f"votes en cours {x['n_votes']}/{x['n_expected']}", "kind": "run"}
        return {"text": f"votes reçus {x['n_votes']}/{x['n_expected']} · en attente de finalizeVoting", "kind": "run"}
    res = verification_of(s).get(r)
    if res and res["label"] == VERIFIED:
        return {"text": f"bloc R{r} écrit et vérifié", "kind": "ok"}
    if res and res["label"] == MISMATCH:
        return {"text": f"bloc R{r} écrit · écart avec le contrat", "kind": "bad"}
    return {"text": f"bloc R{r} écrit · vérification on-chain en cours", "kind": "off"}


def decision_note(s: dict, d: dict) -> str:
    """The sentence under the consensus, written from the decisions of the block; nothing before the block (decision_state says where it is)."""
    view = d["view"]
    if view is None or d["live"]:
        return ""
    rows = {x["round"]: x for x in s["rounds"]["value"]}
    x = rows.get(d["round"])
    if x is None:
        return ""
    if x["aucun_accepte"]:
        text = "Aucun modèle accepté : le modèle global reste inchangé."
    elif x["acceptes_malveillants"]:
        text = f"{', '.join(x['acceptes_malveillants'])} acceptés : le modèle global contient des modèles de tricheurs (F1 {frc(x['val_f1'])})."
    else:
        text = f"{', '.join(x['acceptes'])} acceptés : le modèle global vient des seuls honnêtes (F1 {frc(x['val_f1'])})."
    if x["nouveaux_exclus"]:
        text += f" Exclusion : {', '.join(x['nouveaux_exclus'])}."
    return text


def block_rows(s: dict, threshold: float) -> list:
    """Everything the row of blocks and the panel « Bloc sélectionné » say, one entry per block."""
    blocks = blocks_of(s)
    rows = {x["round"]: x for x in s["rounds"]["value"]}
    chain = s["chain"]["value"] if s["chain"]["state"] == "ok" else None
    txs = chain["transactions"] if chain else []
    results = verification_of(s)
    excluded = {a: b["contenu"]["round"] for b in blocks for a in b["contenu"]["nouveaux_exclus"]}
    reg = s["registry"]["value"]
    bad = {d["round"] for d in reg["processes"][LS.R.AGREGATEUR]["differences"]}
    out = []
    for b in blocks:
        c = b["contenu"]
        r = c["round"]
        x = rows.get(r)
        cheaters = (x["malveillants"] if x else []) or []
        mine = [t for t in txs if t["round"] == r]
        counts = Counter(c["consensus"].values())
        accepted = list(c["acceptes"])
        if accepted:
            bad_ones = [a for a in accepted if a in cheaters]
            who = ", ".join(bad_ones) if bad_ones and len(bad_ones) == len(accepted) else f"dont {', '.join(bad_ones)}" if bad_ones else "honnêtes"
            text, kind = f"{len(accepted)} accepté{'s' if len(accepted) > 1 else ''} · {who}", "wait" if bad_ones else "ok"
        else:
            parts = []
            if counts["REJECTED"]:
                parts.append(f"{counts['REJECTED']} rejeté{'s' if counts['REJECTED'] > 1 else ''}")
            if counts["ABSTAIN"]:
                parts.append(f"{counts['ABSTAIN']} abstention{'s' if counts['ABSTAIN'] > 1 else ''}")
            text, kind = " · ".join(parts) or "aucune décision", "wait"
        res = results.get(r)
        state = "verified" if res and res["label"] == VERIFIED else "mismatch" if res and res["label"] == MISMATCH else "waiting"
        honest = sorted({c["confiance"][a] for a in AGENTS if a not in set(cheaters) and a not in excluded})
        bad_trust = sorted({c["confiance"][a] for a in cheaters})
        new = list(c["nouveaux_exclus"])
        since = [a for a in AGENTS if a in excluded and excluded[a] < r]
        if new:
            exclusion = f"{', '.join(new)} (confiance {frc(c['confiance'][new[0]], 2)} < {frc(threshold, 2)})"
        elif since:
            exclusion = f"{', '.join(since)} (depuis R{min(excluded[a] for a in since)})"
        else:
            exclusion = "aucun"
        out.append({"round": r, "state": state, "n_ok": res["n_ok"] if res else None, "n": res["n"] if res else None, "differences": res["differences"] if res else [],
                    "decision": text, "kind": kind, "besu_block": max(t["block"] for t in mine) if mine else None, "n_tx": len(mine) if chain else None, "gas": sum(t["gas"] for t in mine) if mine else None,
                    "hash": b["hash_bloc"], "previous": b["precedent"], "merkle": b["racine_merkle"], "global_hash": c["global_hash"], "accepted": accepted, "frozen": bool(c["aucun_accepte"]),
                    "f1": x["val_f1"] if x else None, "acc": x["val_acc"] / 100 if x and x["val_acc"] is not None else None, "n_active": len(c["actifs"]), "n_votes": sum(len(v) for v in c["votes"].values()),
                    "trust_honest": honest, "trust_cheaters": bad_trust, "excluded_text": exclusion, "excluded": bool(new or since), "intact": r not in bad})
    return out


def network(s) -> dict:
    """What the diagram draws: the state of each node and the packets of the REAL current phase of the run. No phase, no packet."""
    if s is None:
        return {"phase": None, "line": "aucun trafic", "agents": {a: {"action": "en attente", "off": False, "malicious": False, "excluded_round": None, "active": False} for a in AGENTS},
                "aggregator": "en attente", "round": None, "packets": [], "head": None, "prosody_on": False, "redis_on": False}
    p, run = s["progress"]["value"], s["run"]
    rows = s["rounds"]["value"]
    live = run["live"]
    phase = p["phase_index"] if live else None
    blocks = blocks_of(s)
    excluded = {a: b["contenu"]["round"] for b in blocks for a in b["contenu"]["nouveaux_exclus"]}
    cheaters = {a for x in rows for a in x["malveillants"]}
    active = LS.active_agents_of(rows, p["round"]) if p["round"] else list(AGENTS)
    head = s["chain"]["value"]["head"] if s["chain"]["state"] == "ok" else (s["head"]["block"] if s.get("head") and s["head"]["ok"] else None)
    agents = {}
    for a in AGENTS:
        state = s["agents"]["value"][a]["state"]
        off = a in excluded
        if off:
            action = f"exclu au R{excluded[a]} · ne participe plus"
        elif live and p["paused_round"]:
            action = "attend le round suivant"
        elif live:
            action = AGENT_ACTIONS.get(state, "en attente")
        else:
            action = f"run {run['status_label']}"
        agents[a] = {"action": action, "off": off, "malicious": a in cheaters, "excluded_round": excluded.get(a), "active": live and not off and phase is not None}
    aggregator_state = p["processes"][LS.R.AGREGATEUR]["state"] if p["processes"].get(LS.R.AGREGATEUR) else None
    aggregator = ("EN PAUSE" if p["paused_round"] and live else AGGREGATOR_LABELS.get(aggregator_state, "en attente") if live else f"run {run['status_label']}")
    return {"phase": phase, "line": NET_LINE[phase] if phase is not None else "en pause, aucun trafic" if live and p["paused_round"] else f"run {run['status_label']}, aucun trafic",
            "agents": agents, "aggregator": aggregator, "round": p["round"] if live else None, "packets": packets_of(phase, [a for a in active if a not in excluded], head),
            "head": head, "prosody_on": phase in (1, 3, 5), "redis_on": phase in (1, 5)}


def packets_of(phase, active: list, head) -> list:
    """Packets of a phase: (route, kind, label). `route` names a link of the diagram; routes of an agent carry its name. Nothing is drawn without a phase."""
    if phase is None:
        return []
    out = []
    if phase == 1:
        for a in active:
            out += [(("agent_redis", a), WEIGHTS, "poids"), (("agent_prosody", a), ACL, "ACL · modèle prêt")]
    elif phase == 3:
        for a in active:
            out += [(("agent_prosody", a), ACL, "ACL · votes"), (("agent_chain", a), TX, "tx submitVote")]
    elif phase == 4:
        out += [(("agg_chain", 0), TX, "tx finalizeVoting"), (("agg_prosody", None), ACL, "ACL · décision")]
    elif phase == 5:
        out += [(("redis_agg", None), WEIGHTS, "poids acceptés"), (("agg_prosody", None), ACL, "ACL · global prêt")]
        out += [(("prosody_agent", a), ACL, "ACL · global") for a in active]
    elif phase == 6:
        out.append((("agg_chain", 0), TX, "tx ancrage"))
        if head is not None:
            out += [(("validators", j), BLOCK, f"bloc #{head}") for j in (1, 2, 3)]
    return out


def log_events(s: dict) -> list:
    """Journal of the events, oldest first: the events of the run, the anchoring and the verification of each block."""
    results = verification_of(s)
    by_round = {}
    for b in block_rows(s, 0.0):
        by_round[b["round"]] = b
    rows = []
    feed = s["events"]["value"]
    for x in s["rounds"]["value"]:
        r = x["round"]
        ended = s["progress"]["value"]["phase_history"].get(r) or []
        t = ended[-1]["ended_at"] if ended else None
        if r in by_round and by_round[r]["besu_block"] is not None:
            rows.append({"t": t, "round": r, "text": f"bloc R{r} ancré · Besu #{by_round[r]['besu_block']}", "kind": ""})
        for e in (e for e in feed if e["round"] == r):
            rows.append({"t": e["t"], "round": r, "text": e["text"], "kind": {"exclusion": "bad", "detection": "bad", "reprise": "ok"}.get(e["kind"], "")})
        res = results.get(r)
        if res and res["label"] == VERIFIED:
            rows.append({"t": res["at"], "round": r, "text": f"R{r} ON-CHAIN VERIFIED {res['n_ok']}/{res['n']}", "kind": "ok"})
        elif res and res["label"] == MISMATCH:
            rows.append({"t": res["at"], "round": r, "text": f"R{r} écart avec le contrat : {', '.join(res['differences'])}", "kind": "bad"})
    again = [x for x in results.values() if "rechecked_at" in x]
    if again:                                    # one line for « Revérifier maintenant »: the lines above keep their time
        at = max(x["rechecked_at"] for x in again)
        ok = sum(x["label"] == VERIFIED for x in again)
        rows.append({"t": at, "round": None, "text": f"revérifié à {time.strftime('%H:%M:%S', time.localtime(at))} : {ok}/{len(again)} rounds ON-CHAIN VERIFIED", "kind": "ok"})
    return rows


def log_transactions(s: dict) -> list:
    """Journal of the transactions read on the chain, oldest first, with the summary of each round. Time: timestamp of the Besu block of the transaction."""
    if s["chain"]["state"] != "ok":
        return []
    results = verification_of(s)
    rows, per = [], {}
    for t in s["chain"]["value"]["transactions"]:
        per.setdefault(t["round"], []).append(t)
    for r in sorted(x for x in per if x is not None):
        for t in per[r]:
            rows.append({"t": t.get("time"), "round": r, "text": f"[#{t['block']}] {str(t['sender']).replace('aggregateur', 'agrégateur')} · {t['type']} · gas {t['gas']:,}".replace(",", " ") + " ✓", "kind": ""})
        res = results.get(r)
        verdict = "décisions du contrat = console ✓" if res and res["label"] == VERIFIED else "écart avec le contrat" if res and res["label"] == MISMATCH else "vérification en cours"
        times = [t["time"] for t in per[r] if t.get("time") is not None]
        rows.append({"t": max(times) if times else None, "round": r, "text": f"bilan : {len(per[r])} transactions · {verdict}", "kind": "ok" if res and res["label"] == VERIFIED else "bad" if res and res["label"] == MISMATCH else ""})
    return rows


def log_messages(s: dict) -> list:
    """Journal of the FIPA-ACL messages, oldest first."""
    rows = []
    for m in s["messages"]["value"]["last"]:
        who = f"{str(m['sender']).replace('aggregateur', 'agrégateur')} → {str(m['receiver']).replace('aggregateur', 'agrégateur')}"
        if m["kind"] == "refuse":
            rows.append({"t": m["t"], "round": m["round"], "text": f"{who} · {m['type']} · REFUSÉ : {m['status']}", "kind": "bad"})
        elif m["kind"] == "accepte":
            ms = f" en {frc(m['verif_ms'], 1)} ms" if m["verif_ms"] is not None else ""
            rows.append({"t": m["t"], "round": m["round"], "text": f"{who} · {m['type']} · signature ✓{ms}", "kind": ""})
        else:
            rows.append({"t": m["t"], "round": m["round"], "text": f"{who} · {m['type']} · envoyé", "kind": ""})
    return rows


RUN_CONTAINERS = tuple(n for n in LS.LD.containers() if "besu" not in n)
BOOT_PROCESSES = tuple(p for p in LS.PROCESSES if p != LS.R.AGREGATEUR)


def boot_steps(log: list, containers, s, started_at, now: float) -> dict:
    """The start of the real system, from its traces only: lines of the launcher, files of the run, start time of the containers, journals of the
    agents and of the aggregator. {steps: [{label, done}], elapsed_s}. A step without any trace yet is written as to come, never as done."""
    log = log or []
    seen = lambda mark: any(x.startswith(mark) for x in log)
    v = s["startup"]["value"] if s else {"connected": [], "address": None}
    rows = [{"label": "contrôles et chaîne Besu", "done": seen("[4/8]") or s is not None}, {"label": "contrat du run déployé", "done": bool(v["address"])}]
    c = containers or {}
    fresh = [n for n in RUN_CONTAINERS if n in c and c[n]["state"] == "running" and (started_at is None or (c[n]["started_at"] or 0) >= started_at - 2)]
    rows.append({"label": f"conteneurs {len(fresh)}/{len(RUN_CONTAINERS)} démarrés", "done": len(fresh) == len(RUN_CONTAINERS)})
    healthy = [n for n in (LS.LD.REDIS_CONTAINER, "v2-prosody") if n in fresh and c[n]["health"] == "healthy"]
    rows.append({"label": "Redis et Prosody sains", "done": len(healthy) == 2})
    agents = [p for p in v["connected"] if p in BOOT_PROCESSES]
    rows.append({"label": f"agents connectés {len(agents)}/{len(BOOT_PROCESSES)}", "done": len(agents) == len(BOOT_PROCESSES)})
    rows.append({"label": "agrégateur connecté", "done": LS.R.AGREGATEUR in v["connected"]})
    presence = s["xmpp"]["value"]["presence"] if s and s["xmpp"]["state"] == "ok" else {}
    up = sum(1 for x in presence.values() if x)
    rows.append({"label": f"présence XMPP {up}/{len(AGENTS)}", "done": up == len(AGENTS)})
    return {"steps": rows, "elapsed_s": now - started_at if started_at else None}


def booting(s, running: bool, finishing: bool) -> bool:
    """The real system is starting: a start script runs and is not checking the end of a run, or en_cours.json says « demarrage », and the
    aggregator has not opened R1 yet (its journal has no state; the agents enter « ATTENTE_ROUND » of R1 as soon as they are connected, before it)."""
    if finishing:
        return False
    opened = bool(s and (s["rounds"]["value"] or s["progress"]["value"]["processes"].get(LS.R.AGREGATEUR)))
    return not opened and (running or bool(s and s["run"]["status"] == "demarrage"))


def services(system: dict, failing: bool = False, phase=None) -> list:
    """The 5 lights of the section Pilotage, read in the containers, Redis, the chain and the health of the LLM server: [{name, kind, value, detail}]. Grey: stopped. Green: running.
    Amber: the system starts (phase « starting ») or the launcher checks the end of a run (« finishing »). Red: a failure during a run, out of these phases."""
    rows = _services(system, failing and phase is None)
    word = {"starting": "démarrage…", "finishing": "contrôles de fin…"}.get(phase)
    if word:
        for x in rows[:3]:                                 # SPADE, Prosody, Redis: the containers of the run
            if x["kind"] != "ok" or (phase == "finishing" and x["name"] == "SPADE"):
                x["kind"], x["value"] = "wait", word
    return rows


def _services(system: dict, failing: bool) -> list:
    containers = system["containers"]
    if containers["state"] != "ok":
        word = "connexion…" if containers["state"] == "connexion" else "indisponible"
        rows = [{"name": n, "kind": "wait" if word == "connexion…" else "off", "value": word, "detail": d} for n, d in (("SPADE", "agents + agrégateur"), ("Prosody / XMPP", "messages signés"), ("Redis", "poids des modèles"))]
    else:
        c = containers["value"]
        spade = [x for k, x in c.items() if "aggregator" in k or "-agent-" in k]
        up = sum(x["state"] == "running" for x in spade)
        ended = up and all(x["state"] == "running" or x["exit_code"] == 0 for x in spade)   # agents done before the aggregator (exit 0): not a failure
        kind = "ok" if spade and up == len(spade) else "wait" if failing and ended else "bad" if failing else "off"
        rows = [{"name": "SPADE", "kind": kind, "value": f"{up} / {len(spade)} en marche" if up else "arrêtés", "detail": "agents + agrégateur"}]
        prosody = [x for k, x in c.items() if "prosody" in k]
        on = any(x["state"] == "running" for x in prosody)
        rows.append({"name": "Prosody / XMPP", "kind": "ok" if on and system["prosody"] else "bad" if failing else "off", "value": "port joignable" if on and system["prosody"] else "arrêté", "detail": "TLS vérifié" if on else "messages signés"})
        redis = system["redis"]
        if redis["state"] == "connexion":           # not read yet (console just started), never a failure
            rows.append({"name": "Redis", "kind": "wait", "value": "connexion…", "detail": "poids des modèles"})
        else:
            rows.append({"name": "Redis", "kind": "ok" if redis["state"] == "ok" else "bad" if failing else "off", "value": "PONG" if redis["state"] == "ok" else "arrêté", "detail": "poids des modèles"})
    head = system["head"]
    besu = [x for k, x in containers["value"].items() if "besu" in k] if containers["state"] == "ok" else []
    up = sum(x["state"] == "running" for x in besu)
    if head and head["ok"]:
        rows.append({"name": "Besu QBFT", "kind": "ok", "value": f"{up} / {len(besu)} validateurs" if besu else f"{head['validators']} validateurs", "detail": f"bloc #{head['block']}"})
    else:
        rows.append({"name": "Besu QBFT", "kind": "bad" if failing else "off", "value": f"{up} / {len(besu)} validateurs" if besu else "sans réponse", "detail": "chaîne sans réponse"})
    llm = system["llm"]
    if llm["state"] == "ok":
        rows.append({"name": "LLM v2", "kind": "ok", "value": "génère un rapport" if llm["value"]["busy"] else "prêt", "detail": "rapports de la page 1"})
    else:
        rows.append({"name": "LLM v2", "kind": "wait" if llm["state"] == "connexion" else "off", "value": "connexion…" if llm["state"] == "connexion" else "arrêté", "detail": "rapports de la page 1"})
    return rows
