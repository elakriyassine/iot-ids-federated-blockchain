"""
Falsification attempts on a COPY of the registry of one agent of a v2 Docker run (page 3) — pure functions. 
any run, running or finished, with or without an exclusion: possible() says why a falsification cannot be tried yet.

The registry of each process of the run (docker/output/run_<scenario>/<agent>/registre.json, read once by
src_fl.runs_v2.charger_run) is a chain of blocks {index, precedent, contenu, racine_merkle, hash_bloc}. A falsification
is applied to a deep copy in memory (files never written, Besu only read); it is then checked by:
  1. block hash: hash of each block recomputed (runs_v2.verifier_chaine);
  2. chaining: `precedent` of each block = hash of the block before it (runs_v2.verifier_chaine);
  3. Merkle root: root recomputed from the content of each block (runs_v2.verifier_chaine);
  4. the 4 other copies: same block (canonical JSON) in the registries of the other agents of the run;
  5. on-chain: root of each round read in the contract of the run (read when the chain answers; page 3 reads it
     automatically at the falsification).
"""
import copy

from src_fl import runs_v2

KINDS = {"vote": "Inverser un vote",
         "global_hash": "Changer le hash du modèle global",
         "trust": "Augmenter la confiance d'un tricheur",
         "exclusion": "Effacer une exclusion",
         "delete": "Supprimer un bloc",
         "swap": "Échanger deux blocs",
         "rehash": "Recalculer le hash du bloc falsifié pour masquer la fraude"}
CHANNELS = ("hash du bloc", "chaînage", "racine de Merkle", "autres copies", "valeur on-chain")
_RUNTIME = {"hash du bloc": "hash du bloc", "chainage": "chaînage", "racine de Merkle": "racine de Merkle"}


def exclusion_round(reg):
    """Round of the first exclusion, or None (run without an exclusion, or stopped before it)."""
    return next((b["index"] for b in reg if b["contenu"]["nouveaux_exclus"]), None)


def _position(reg, r: int) -> int:
    return next(i for i, b in enumerate(reg) if b["index"] == r)


def _cheater(reg, block=None, cheaters=()) -> str:
    """The agent the fraudster protects: the first one excluded, else the first malicious agent the run names (historique.json; a block does
    not say who is malicious), else the agent with the lowest trust in this block."""
    rex = exclusion_round(reg)
    if rex is not None:
        return runs_v2.ordre(reg[_position(reg, rex)]["contenu"]["nouveaux_exclus"])[0]
    trust = (block or reg[-1])["contenu"]["confiance"]
    known = [a for a in runs_v2.ordre(trust) if a in set(cheaters)]
    return known[0] if known else min(runs_v2.ordre(trust), key=trust.__getitem__)


def _raised(old: float) -> float:
    """New trust of the falsification: a changed value in every case, also for an agent still at full trust."""
    return 1.0 if old != 1.0 else 0.5


def _fr(v: float) -> str:
    return f"{v:.2f}".replace(".", ",")


def _trust_text(cheater: str, old: float) -> str:
    """« confiance de Gateway : 0,10 → 1,00 »; an agent already at full trust can only get a lower value, and the text says so."""
    return f"confiance de {cheater} : {_fr(old)} → {_fr(_raised(old))}" + (" (déjà au maximum : valeur baissée)" if old == 1.0 else "")


def possible(reg: list, kind: str):
    """None if the falsification can be tried on this registry, else the reason shown on the page."""
    if not reg:
        return "aucun bloc dans ce registre pour l'instant"
    if kind == "exclusion" and exclusion_round(reg) is None:
        return "aucune exclusion dans ce registre pour l'instant"
    if kind == "swap" and len(reg) < 2:
        return "il faut au moins 2 blocs pour les échanger"
    return None


def apply(reg: list, kind: str, round_=None, cheaters=()) -> dict:
    """Falsifies `reg` IN PLACE (the caller passes a copy) on the block of round `round_` (the block selected on the page; None: a block in the
    middle, which has a next one, so that chaining can reveal the fraud). An option that has no meaning on this block takes the nearest block
    where it has one, and says so. Returns {round, rounds, what, moved}: `rounds` = the blocks changed, `moved` = why it is not `round_`."""
    reason = possible(reg, kind)
    if reason:
        raise ValueError(reason)
    known = [b["index"] for b in reg]
    late = None
    if round_ is not None and round_ not in known:          # during a run, a copy can be one block behind the aggregator
        late = f"le bloc R{round_} n'est pas encore dans cette copie : son dernier bloc"
        round_ = known[-1]
    chosen = round_ is not None
    at = _position(reg, round_) if chosen else (len(reg) - 1) // 2
    rex = exclusion_round(reg)
    if kind == "vote":
        c = reg[at]["contenu"]
        v = next(iter(c["votes"]))
        k = next(iter(c["votes"][v]))
        old = c["votes"][v][k]
        c["votes"][v][k] = "ACCEPT" if old != "ACCEPT" else "REJECT"
        return _done(reg[at]["index"], [reg[at]["index"]], f"vote {v} → {k} : {old} → {c['votes'][v][k]}", late)
    if kind == "global_hash":
        reg[at]["contenu"]["global_hash"] = "f" * 64
        return _done(reg[at]["index"], [reg[at]["index"]], "hash du modèle global remplacé", late)
    if kind == "trust":
        b = reg[at] if chosen else reg[_position(reg, rex)] if rex is not None else reg[-1]
        cheater = _cheater(reg, b, cheaters)
        c = b["contenu"]
        old = c["confiance"][cheater]
        c["confiance"][cheater] = _raised(old)
        return _done(b["index"], [b["index"]], _trust_text(cheater, old), late)
    if kind == "exclusion":
        mine = reg[at]["contenu"]["nouveaux_exclus"] if chosen else []
        b = reg[at] if mine else reg[_position(reg, rex)]
        old = list(b["contenu"]["nouveaux_exclus"])
        b["contenu"]["nouveaux_exclus"] = []
        moved = f"le bloc R{round_} n'a pas d'exclusion : bloc de l'exclusion" if chosen and not mine else late
        return _done(b["index"], [b["index"]], f"exclusion de {', '.join(old)} effacée", moved)
    if kind == "delete":
        r = reg[at]["index"]
        del reg[at]
        return _done(r, [r], f"bloc du round {r} supprimé", late)
    if kind == "swap":
        first = at if at + 1 < len(reg) else at - 1             # the last block is swapped with the one before it
        r1, r2 = reg[first]["index"], reg[first + 1]["index"]
        reg[first], reg[first + 1] = reg[first + 1], reg[first]
        moved = f"R{round_} est le dernier bloc : échangé avec le précédent" if chosen and first != at else late
        return _done(r1, [r1, r2], f"blocs des rounds {r1} et {r2} échangés", moved)
    if kind == "rehash":
        b = reg[at]
        cheater = _cheater(reg, b, cheaters)
        old = b["contenu"]["confiance"][cheater]
        b["contenu"]["confiance"][cheater] = _raised(old)
        b["racine_merkle"] = runs_v2.racine_merkle(runs_v2.feuilles(b["contenu"], b["precedent"]))
        b["hash_bloc"] = runs_v2.hash_bloc(b)
        return _done(b["index"], [b["index"]], f"{_trust_text(cheater, old)}, racine de Merkle et hash "
                                               "du bloc recalculés par le fraudeur", late)
    raise ValueError(f"falsification inconnue : {kind}")


def _done(r: int, rounds: list, what: str, moved=None) -> dict:
    return {"round": r, "rounds": rounds, "what": what, "moved": moved}


def detect(reg: list, others: dict, onchain_roots=None) -> dict:
    """{channel: (detected, detail)} for a (possibly falsified) registry copy."""
    out = {}
    chain = runs_v2.verifier_chaine(reg)
    for ch in ("hash du bloc", "chainage", "racine de Merkle"):
        bad = [x["round"] for x in chain if ch in x["ecarts"]]
        out[_RUNTIME[ch]] = (bool(bad), f"rounds {', '.join(f'R{r}' for r in bad)}" if bad else "aucun écart")
    mine = [runs_v2.canon(b) for b in reg]
    diff = {a: sum(1 for i, b in enumerate(o) if i >= len(mine) or runs_v2.canon(b) != mine[i]) + max(0, len(mine) - len(o))
            for a, o in others.items()}
    n_diff = sum(1 for v in diff.values() if v)
    out["autres copies"] = (n_diff > 0, f"{n_diff} / {len(others)} copies différentes")
    if onchain_roots:
        by_index = {b["index"]: runs_v2.racine_merkle(runs_v2.feuilles(b["contenu"], b["precedent"])) for b in reg}
        bad = [r for r, root in onchain_roots.items() if by_index.get(r) != root]
        out["valeur on-chain"] = (bool(bad), f"racine ≠ contrat : {', '.join(f'R{r}' for r in bad)}" if bad else
                                  "aucun écart")
    else:
        out["valeur on-chain"] = (None, "chaîne Besu sans réponse : comparaison impossible")
    return out


SHOWN = 12                       # characters of a hash shown as a proof
PROOFS = 3                       # rounds shown at most per control


def _h(value) -> str:
    return str(value)[:SHOWN]


def evidence(reg: list, original: list, others: dict, onchain_roots=None) -> dict:
    """For each control that detects something on the copy: per round, the value the copy holds and the value it is compared with, with the
    source of that value. The same comparisons as detect(): runs_v2.verifier_chaine on the copy, the other copies, the roots of the contract."""
    out = {ch: [] for ch in CHANNELS}
    first = {b["index"]: b for b in original}
    chain = runs_v2.verifier_chaine(reg)
    previous = runs_v2.GENESE
    for b, x in zip(reg, chain):
        r, mine = b["index"], first.get(b["index"])
        if "hash du bloc" in x["ecarts"]:
            out["hash du bloc"].append({"round": r, "copy": _h(runs_v2.hash_bloc({**b, "racine_merkle": x["racine_recalculee"]})), "what": "hash recalculé sur la copie",
                                        "reference": _h(mine["hash_bloc"]) if mine else "absent", "source": "registre d'origine"})
        if "racine de Merkle" in x["ecarts"]:
            out["racine de Merkle"].append({"round": r, "copy": _h(x["racine_recalculee"]), "what": "racine recalculée sur la copie",
                                            "reference": _h(mine["racine_merkle"]) if mine else "absent", "source": "registre d'origine"})
        if "chainage" in x["ecarts"]:
            out["chaînage"].append({"round": r, "copy": _h(b["precedent"]), "what": "« précédent » écrit dans le bloc", "reference": _h(previous),
                                    "source": "hash du bloc avant lui dans la copie"})
        previous = b["hash_bloc"]
    recomputed = [runs_v2.hash_bloc({**b, "racine_merkle": x["racine_recalculee"]}) for b, x in zip(reg, chain)]
    for agent, theirs in others.items():                    # block by block at the same place, as detect() does
        for i, t in enumerate(theirs):
            if i >= len(reg) or runs_v2.canon(reg[i]) != runs_v2.canon(t):
                out["autres copies"].append({"round": t["index"], "copy": _h(recomputed[i]) if i < len(reg) else "absent", "what": "hash recalculé du bloc à cette place dans la copie",
                                             "reference": _h(t["hash_bloc"]), "source": f"copie de {agent}"})
                break
    if onchain_roots:
        roots = {b["index"]: x["racine_recalculee"] for b, x in zip(reg, chain)}
        for r, root in sorted(onchain_roots.items()):
            if roots.get(r) != root:
                out["valeur on-chain"].append({"round": r, "copy": _h(roots[r]) if r in roots else "absent", "what": "racine recalculée sur la copie",
                                               "reference": _h(root), "source": "contrat du run, roundMerkleRoot"})
    return {ch: rows[:PROOFS] for ch, rows in out.items()}


def attempt(run: dict, agent: str, kind: str, onchain_roots=None, round_=None, cheaters=()) -> dict:
    """Falsification `kind` on a copy of the registry of `agent`, on the block of round `round_` (apply); the registries of the run stay intact."""
    before = runs_v2.canon(run["registres"])
    reg = copy.deepcopy(run["registres"][agent])
    info = apply(reg, kind, round_, cheaters)
    others = {a: r for a, r in run["registres"].items() if a != agent and a != runs_v2.AGREGATEUR}
    found = detect(reg, others, onchain_roots)
    proofs = evidence(reg, run["registres"][agent], others, onchain_roots)
    intact = runs_v2.canon(run["registres"]) == before
    return {"kind": kind, "label": KINDS[kind], "agent": agent, **info, "detections": found, "evidence": proofs,
            "detected": any(v[0] for v in found.values()), "original_intact": intact}
