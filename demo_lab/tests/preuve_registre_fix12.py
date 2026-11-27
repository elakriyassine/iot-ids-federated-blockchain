"""Proof: registre.json exists at the end of each round, DURING the run, and the blocks are unchanged.

    python -B demo_lab/tests/preuve_registre_fix12.py --suivre     (second window, during the run: read-only polling)
    python -B demo_lab/tests/preuve_registre_fix12.py --analyser   (after the run: compares with the reference run)
    python -B demo_lab/tests/preuve_registre_fix12.py --demo       (point 4: a -Demo run against the reference run)
    python -B demo_lab/tests/preuve_registre_fix12.py --bilan      (every real run against its reference: the four levels)

--suivre reads the 6 registre.json files of the current run (docker/output/live/en_cours.json) every 0.2 s and records,
on the host clock, when each block count is first seen; it only writes docker/output/live/preuve_registre_<run>.json.
It reads the files the way the console will: an open file without share-delete, the worst case for os.replace.

--analyser gives three independent proofs that the file existed at the end of R1 during the run (registre.json is
rewritten at the end of the run, so its final timestamp proves nothing):
  journal   each process logged « R01 registre.json ecrit » BEFORE it entered R2;
  content   the SHA-256 logged at that moment = SHA-256 of the first block(s) of the final file;
  time      the watcher saw the block before the openRound of R2 was confirmed, and before resultat.json existed.
Verdict on the blocks (rule fixed before the test, docs/AVANCEMENT_FIX12.md): ACQUIS (identical); RELANCER (a known
variant of RPi_3 or Gateway in R1, the non-determinism of docker/RESULTATS_FIX3.md); ARRET (any other difference).
"""
import argparse
import hashlib
import json
import re
import sys
import time
from collections import Counter
from pathlib import Path

import _lab  # noqa: F401  (root of the project on sys.path: this tool is run from anywhere)

from demo_lab.core import run_verdict as V
from demo_lab.core.live_chain import ChainUnavailable, Rpc

ROOT = Path(__file__).resolve().parents[2]
OUTPUT = ROOT / "docker" / "output"
LIVE = OUTPUT / "live"
REFERENCE = OUTPUT / "run_2att_collusion_r1"
EXPECTED_TX_DIFFERENCES = ("submitModelHash", "registerGlobalModelHash")    # a hash of update, a global model, a Merkle root: nothing else
PROCESSES = ("aggregateur", "esp32", "rpizero", "rpi3", "jetson", "gateway")
KNOWN_VARIANTS = {"RPi_3": "28554089", "Gateway": "07911fc6"}
ACTIVE, FINISHED = ("demarrage", "en_cours"), ("termine", "termine_avec_ecarts", "interrompu", "echec")
WRITTEN = re.compile(r"\| R(\d+) registre\.json ecrit : (\d+) bloc\(s\), sha256 ([0-9a-f]{64})$")
STATE = re.compile(r"\| R(\d+) etat (\w+)$")


def read_json(path: Path):
    return json.loads(path.read_text(encoding="utf-8"))


def block_sha(registry: list, n: int) -> str:
    return hashlib.sha256(json.dumps(registry[:n], indent=1).encode("utf-8")).hexdigest()


# ------------------------------------------------------------------------------------------------- during the run
def follow(period: float = 0.2, wait_s: float = 300.0) -> int:
    limit = time.time() + wait_s
    while True:
        state = read_json(LIVE / "en_cours.json") if (LIVE / "en_cours.json").exists() else {}
        if state.get("statut") in ACTIVE:
            break
        if time.time() > limit:
            print("no run in progress: start demo\\lancer_systeme_reel.ps1 first")
            return 1
        time.sleep(1.0)
    run = OUTPUT / state["dossier_run"]
    print(f"run {state['run_id']}: reading the 6 registries every {period} s", flush=True)
    seen, reads, incomplete, refused = {}, 0, 0, 0
    while True:
        for p in PROCESSES:
            try:
                raw = (run / p / "registre.json").read_bytes()
            except FileNotFoundError:
                continue
            except OSError:
                refused += 1
                continue
            reads += 1
            try:
                n = len(json.loads(raw))
            except ValueError:
                incomplete += 1
                continue
            key = f"{p}:{n}"
            if key not in seen:
                seen[key] = {"t": time.time(), "sha256": hashlib.sha256(raw).hexdigest(),
                             "resultat_present": (run / "aggregateur" / "resultat.json").exists()}
                print(f"{time.strftime('%H:%M:%S')} {p}: {n} block(s) seen", flush=True)
        if read_json(LIVE / "en_cours.json").get("statut") in FINISHED:
            break
        time.sleep(period)
    out = LIVE / f"preuve_registre_{run.name}.json"
    out.write_text(json.dumps({"run_id": state["run_id"], "lectures": reads, "json_incomplet": incomplete,
                               "refus_ouverture": refused, "premiere_vue": seen}, indent=1), encoding="utf-8")
    print(f"{reads} complete reads, {incomplete} incomplete, {refused} refused -> {out.name}")
    return 0


# --------------------------------------------------------------------------------------------------- after the run
def compare_blocks(run: Path, reference: Path) -> dict:
    """Blocks of the run vs the same rounds of the reference run; verdict of the rule fixed before the test."""
    blocks, ref = read_json(run / "aggregateur" / "registre.json"), read_json(reference / "aggregateur" / "registre.json")
    hist = {h["round"]: h for h in read_json(run / "aggregateur" / "historique.json")}
    hist_ref = {h["round"]: h for h in read_json(reference / "aggregateur" / "historique.json")}
    rounds = []
    for b, r in zip(blocks, ref):
        fields = sorted(k for k in set(b["contenu"]) | set(r["contenu"]) if b["contenu"].get(k) != r["contenu"].get(k))
        i = b["index"]
        rounds.append({"round": i, "hash_bloc": b["hash_bloc"] == r["hash_bloc"], "racine_merkle": b["racine_merkle"] == r["racine_merkle"],
                       "contenu_different": fields, "val_f1": (hist[i]["val_f1"], hist_ref[i]["val_f1"]),
                       "updates_differents": {a: h[:12] for a, h in b["contenu"]["updates"].items() if h != r["contenu"]["updates"].get(a)}})
    same = bool(rounds) and all(x["hash_bloc"] and x["racine_merkle"] and not x["contenu_different"] for x in rounds)
    if same:
        return {"verdict": "ACQUIS", "rounds": rounds}
    first = next(x for x in rounds if not (x["hash_bloc"] and x["racine_merkle"] and not x["contenu_different"]))
    known = first["round"] == 1 and first["updates_differents"] and all(
        a in KNOWN_VARIANTS and h.startswith(KNOWN_VARIANTS[a]) for a, h in first["updates_differents"].items())
    return {"verdict": "RELANCER" if known else "ARRET", "rounds": rounds, "premiere_difference": first}


def presence_proof(run: Path, watch=None) -> dict:
    """Journal, content and time proofs, per process; `watch` = the file written by --suivre (or None)."""
    final = {p: read_json(run / p / "registre.json") for p in PROCESSES}
    rows, tx = {}, []
    path = run / "aggregateur" / "transactions.jsonl"
    if path.exists():
        tx = [json.loads(x) for x in path.read_text(encoding="utf-8").splitlines() if x.strip()]
    confirmed = {t["round"]: t["t_recu"] for t in tx if t["type"] == "openRound"}
    n_rounds = len(final["aggregateur"])
    for p in PROCESSES:
        lines = (run / p / "journal.log").read_text(encoding="utf-8").splitlines()
        row = {"journal": True, "contenu": True, "heure": None, "marge_s": None}
        for r in range(1, n_rounds + 1):
            written = [(i, m) for i, m in enumerate(map(WRITTEN.search, lines)) if m and int(m.group(1)) == r]
            next_state = [i for i, m in enumerate(map(STATE.search, lines)) if m and int(m.group(1)) == r + 1]
            if not written or (r < n_rounds and (not next_state or written[0][0] > next_state[0])):
                row["journal"] = False
                continue
            if written[0][1].group(3) != block_sha(final[p], r) or int(written[0][1].group(2)) != r:
                row["contenu"] = False
        if watch and n_rounds >= 2:
            first = watch["premiere_vue"].get(f"{p}:1")
            row["heure"] = bool(first and first["t"] < confirmed[2] and not first["resultat_present"]
                                and first["sha256"] == block_sha(final[p], 1))
            row["marge_s"] = round(confirmed[2] - first["t"], 1) if first else None
        rows[p] = row
    return {"processus": rows, "copies_identiques": len({json.dumps(x, sort_keys=True) for x in final.values()}) == 1,
            "ok": all(x["journal"] and x["contenu"] and x["heure"] is not False for x in rows.values()),
            "lectures": None if not watch else {k: watch[k] for k in ("lectures", "json_incomplet", "refus_ouverture")}}


def demo_verdict(run: Path, reference: Path) -> dict:
    """The four levels of core/run_verdict.py, on the registries of the aggregator."""
    r = V.compare_runs(read_json(run / "aggregateur" / "registre.json"), read_json(reference / "aggregateur" / "registre.json"))
    return {**r, "verdict": r["level"]}


def transactions_conform(tx: dict, level: str) -> bool:
    """Same number, no gap, all valid. Content: identical at the first level; with different updates, only the transactions that
    carry a hash can differ (a different vote, opening or finalization is never expected)."""
    if tx["n"] != tx["n_reference"] or tx["nonces_avec_trou"] or not tx["tous_valides"]:
        return False
    if level == V.BIT_IDENTICAL:
        return not tx["differences"]
    return level in (V.SAME_DECISIONS, V.VALUES_PROPAGATED) and all(x.get("type") in EXPECTED_TX_DIFFERENCES and x.get("champs") == ["input"] for x in tx["differences"])


def reference_of(run: Path) -> Path:
    run_id = (run / "run_id.txt").read_text(encoding="ascii").strip()
    return OUTPUT / f"run_{run_id.rsplit('-', 1)[0]}"


def bilan(folder: Path = LIVE) -> list:
    """Every finished or stopped real run with a registry, oldest first, against the run of reference of its scenario."""
    rows = []
    for run in sorted(folder.glob("run_*")):
        path, reference = run / "aggregateur" / "registre.json", reference_of(run)
        if not path.exists():
            continue
        r = demo_verdict(run, reference)
        rows.append({"run": run.name, "mode": "démo" if (run / "run_demo.json").exists() else "normal", "rounds": len(r["rounds"]), "niveau": r["verdict"],
                     "premier_round_valeurs": r["first_value_round"], "origine": r["origin"], "ecart_decision": r["first_decision_gap"],
                     "mises_a_jour_premier_round": sorted(r["rounds"][0]["updates_different"]) if r["rounds"] else [],
                     "rounds_valeurs": [x["round"] for x in r["rounds"] if x["value_fields"]],
                     "champs_valeurs": sorted({k for x in r["rounds"] for k in x["value_fields"]})})
    return rows


def transactions_of(run: Path, rounds: int) -> dict:
    """{process: [line of transactions.jsonl]} for the first `rounds` rounds, one list per sender, in the order of the file."""
    out = {}
    for p in PROCESSES:
        path = run / p / "transactions.jsonl"
        if path.exists():
            out[p] = [x for x in map(json.loads, path.read_text(encoding="utf-8").splitlines()) if x["round"] <= rounds]
    return out


def compare_transactions(run: Path, reference: Path, rpc, rounds: int) -> dict:
    """Same transactions: for each sender, in the order of the nonces, same type, round, sender, gas limit, gas price and
    content (calldata); nonces without a gap. The address of the contract and the times differ by construction. A hash of
    an update inside a calldata differs when that update differs: those lines are listed, not hidden."""
    def read(folder):
        rows = {}
        for p, lines in transactions_of(folder, rounds).items():
            chain = rpc.batch([("eth_getTransactionByHash", (x["tx_hash"],)) for x in lines]) if lines else []
            merged = [{"type": x["type"], "round": x["round"], "input": c["input"], "from": str(c["from"]).lower(), "gas": int(c["gas"], 16),
                       "gas_price": int(c["gasPrice"], 16), "nonce": int(c["nonce"], 16), "gas_used": x["gas_utilise"], "statut": x["statut"]}
                      for x, c in zip(lines, chain)]
            rows[p] = sorted(merged, key=lambda x: x["nonce"])
        return rows
    new, ref = read(run), read(reference)
    different, totals_new, totals_ref = [], Counter(), Counter()
    for p in sorted(set(new) | set(ref)):
        a, b = new.get(p, []), ref.get(p, [])
        if len(a) != len(b):
            different.append({"processus": p, "ecart": f"{len(a)} transactions contre {len(b)}"})
        for x, y in zip(a, b):
            fields = [k for k in ("type", "round", "input", "from", "gas", "gas_price", "statut") if x[k] != y[k]]
            if fields:
                different.append({"processus": p, "type": x["type"], "round": x["round"], "champs": fields})
        for rows, totals in ((a, totals_new), (b, totals_ref)):
            for x in rows:
                totals[(x["round"], x["type"])] += x["gas_used"]
    gaps = [p for p, rows in new.items() if [x["nonce"] for x in rows] != list(range(rows[0]["nonce"], rows[0]["nonce"] + len(rows)))]
    return {"n": sum(len(v) for v in new.values()), "n_reference": sum(len(v) for v in ref.values()), "differences": different,
            "nonces_avec_trou": gaps, "gas_par_round_et_type_identique": totals_new == totals_ref, "tous_valides": all(x["statut"] == 1 for v in new.values() for x in v)}


def threads_of(run: Path) -> dict:
    """Line « torch ... | threads 4 (interop 1) » of each process (fl_v2/sma.py)."""
    pattern = re.compile(r"\| threads (\d+) \(interop (\d+)\)")
    out = {}
    for p in PROCESSES:
        found = [m.groups() for m in map(pattern.search, (run / p / "journal.log").read_text(encoding="utf-8").splitlines()) if m]
        out[p] = "/".join(found[0]) if found else None
    return out


def votes_by_slot(run: Path) -> dict:
    """Blocks used by the votes of each agent in each round: the gain of the grouped votes, read in the run."""
    out = {}
    for p, lines in transactions_of(run, 10 ** 6).items():
        for x in lines:
            if x["type"] == "submitVote":
                out.setdefault(x["round"], {}).setdefault(p, set()).add(x["bloc"])
    return {r: {p: len(b) for p, b in v.items()} for r, v in out.items()}


def parallel_lines(run: Path) -> dict:
    """Line « parallele | OpenMP [...] | OMP_WAIT_POLICY=... | n threads » of each process (fl_v2/protocole.py)."""
    pattern = re.compile(r"\| (parallele \|.*)$")
    out = {}
    for p in PROCESSES:
        found = [m.group(1) for m in map(pattern.search, (run / p / "journal.log").read_text(encoding="utf-8").splitlines()) if m]
        out[p] = found[0] if found else None
    return out


def inclusion(run: Path, rpc) -> dict:
    """Validator that proposed each block holding a transaction, read on the chain, and the delay between sending and receipt.
    A remainder modulo 4 does not name a validator: one round change of QBFT shifts the rotation for good."""
    lines = [x for v in transactions_of(run, 10 ** 6).values() for x in v]
    blocks = sorted({x["bloc"] for x in lines})
    answers = rpc.batch([("eth_getBlockByNumber", (hex(b), False)) for b in blocks]) if blocks else []
    names = {v["address"].lower(): v["name"] for v in read_json(ROOT / "docker" / "besu" / "network_config.json")["validators"]}
    miner = {b: names.get(str(a["miner"]).lower(), a["miner"]) for b, a in zip(blocks, answers)}
    delays = {}
    for x in lines:
        delays.setdefault(x["type"], []).append(x["inclusion_s"])
    return {"transactions_par_proposant": dict(sorted(Counter(miner[x["bloc"]] for x in lines).items())),
            "inclusion_moyenne_s": {k: round(sum(v) / len(v), 2) for k, v in sorted(delays.items())}}


def demo_proof(run: Path, reference: Path) -> int:
    decisions = demo_verdict(run, reference)
    threads, threads_ref = threads_of(run), threads_of(reference)
    try:
        tx = compare_transactions(run, reference, Rpc(), len(decisions["rounds"]))
    except ChainUnavailable as e:
        print(f"VERDICT BLOCS : {decisions['verdict']} ; TRANSACTIONS NON LUES : {e}")
        return 1
    print(f"run {run.name} vs {reference.name}")
    for x in decisions["rounds"]:
        print(f"  R{x['round']}: bloc identique={x['block_identical']}, racine identique={x['root_identical']}, champs de decision differents={x['decision_fields']}, "
              f"valeurs differentes={x['value_fields']}, mises a jour differentes={x['updates_different']}, dont agregees={x['accepted_different']}")
    if decisions["verdict"] == V.VALUES_PROPAGATED:
        print(f"valeurs propagees depuis R{decisions['first_value_round']}, origine : {decisions['origin'] or 'non etablie'}")
    print(f"threads torch (threads/interop) identiques a la reference : {threads == threads_ref} {threads}")
    print(f"transactions : {tx['n']} / {tx['n_reference']}, {len(tx['differences'])} ligne(s) differente(s) {tx['differences'][:8]}")
    print(f"nonces sans trou : {not tx['nonces_avec_trou']} ; gas par round et par type identique : {tx['gas_par_round_et_type_identique']} ; toutes valides : {tx['tous_valides']}")
    print(f"blocs utilises par les votes de chaque agent : {votes_by_slot(run)}")
    print(f"inclusion : {inclusion(run, Rpc())}")
    for p, line in parallel_lines(run).items():
        print(f"  {p:12} {line}")
    conform = transactions_conform(tx, decisions["verdict"])
    print(f"VERDICT : {decisions['verdict']} ; THREADS {'IDENTIQUES' if threads == threads_ref else 'DIFFERENTS'} ; "
          f"TRANSACTIONS {'CONFORMES' if conform else 'NON CONFORMES'}")
    if not conform or threads != threads_ref:
        return 1
    return {V.BIT_IDENTICAL: 0, V.SAME_DECISIONS: 2, V.VALUES_PROPAGATED: 3}[decisions["verdict"]]      # a gap is never conform


def analyse(run: Path, reference: Path, watch_path: Path) -> int:
    watch = read_json(watch_path) if watch_path.exists() else None
    blocks = compare_blocks(run, reference)
    proof = presence_proof(run, watch)
    print(f"run {run.name} vs {reference.name}")
    for x in blocks["rounds"]:
        print(f"  R{x['round']}: hash_bloc identique={x['hash_bloc']}, racine identique={x['racine_merkle']}, "
              f"champs differents={x['contenu_different']}, F1 VAL {x['val_f1'][0]} / {x['val_f1'][1]}")
    print(f"registre.json pendant le run (suivi : {'oui' if watch else 'NON, fichier absent'} ; lectures : {proof['lectures']})")
    for p, x in proof["processus"].items():
        print(f"  {p:12} journal avant le round suivant={x['journal']}, SHA du journal = debut du fichier final={x['contenu']}, "
              f"vu avant openRound R2={x['heure']} (marge {x['marge_s']} s)")
    print(f"copies identiques : {proof['copies_identiques']}")
    if blocks["verdict"] != "ACQUIS":
        print(f"premiere difference : {blocks['premiere_difference']}")
    print(f"VERDICT BLOCS : {blocks['verdict']} ; VERDICT PRESENCE : {'ACQUIS' if proof['ok'] and watch else 'NON ACQUIS'}")
    return 0 if blocks["verdict"] == "ACQUIS" and proof["ok"] and watch else 2 if blocks["verdict"] == "RELANCER" else 1


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--suivre", action="store_true")
    ap.add_argument("--analyser", action="store_true")
    ap.add_argument("--demo", action="store_true")
    ap.add_argument("--bilan", action="store_true")
    ap.add_argument("--run", help="run folder (default: the run of docker/output/live/en_cours.json)")
    ap.add_argument("--reference", default=str(REFERENCE))
    ap.add_argument("--suivi", help="file written by --suivre (default: next to en_cours.json)")
    a = ap.parse_args()
    sys.stdout.reconfigure(errors="replace")           # the accents of the verdicts never stop the tool, whatever the console
    if a.bilan:
        for x in bilan():
            print(json.dumps(x, ensure_ascii=False))
        return 0
    if a.suivre:
        return follow()
    run = Path(a.run) if a.run else OUTPUT / read_json(LIVE / "en_cours.json")["dossier_run"]
    if a.demo:
        return demo_proof(run, Path(a.reference))
    return analyse(run, Path(a.reference), Path(a.suivi) if a.suivi else LIVE / f"preuve_registre_{run.name}.json")


if __name__ == "__main__":
    sys.exit(main())
