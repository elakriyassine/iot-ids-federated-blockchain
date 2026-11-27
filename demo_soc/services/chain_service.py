"""
Logic of PAGE 3 — Blockchain + MITRE + LLM (pure functions: no Streamlit, no I/O).
The dashboard functions (comparison, block hash, chain verification, MITRE, report selection) and the verified
protocol functions are passed in by the caller (adapters/chain_bridge.py); nothing is re-implemented here.

Provenance:
  canonical Merkle roots R1..R10 and R10 model re-hash    LIVE (recomputed now from the final ledgers / weights)
  ledger values (votes, consensus, trust, model hashes)   EMPIRICAL REPLAY
  Besu values                                             ON-CHAIN READ-ONLY; comparison ON-CHAIN VERIFIED / MISMATCH
  saved on-chain audit, Besu metrics, NB08b reports/gauges PRECOMPUTED
  Besu not read / unreadable                              NON CONFIRMÉ (never replaced)
"""
import copy
from collections import Counter

AGENTS = ("esp32", "rpizero", "rpi3", "jetson", "gateway")
TAMPER_ROUNDS = (4, 5, 6, 7, 8, 9, 10)   # decision D4: rounds where Jetson's trust differs from 1.0
TAMPER_AGENT = "jetson"
TAMPER_VALUE = 1.0
VERIFIED, MISMATCH, NC = "ON-CHAIN VERIFIED", "MISMATCH", "NON CONFIRMÉ"
# notes sur les ID MITRE enregistres par les rapports NB08b, construites depuis la table unique de la v2
# (config/mitre_mapping.json) par src_fl.mitre.note_id_enregistre ; aucune table ici. Le module ne fait aucune I/O
# lui-meme : la fonction de note est importee a la demande (racine de la v2 sur sys.path via le dashboard).


def _note_nb08b(class_name, saved):
    from src_fl.mitre import note_id_enregistre
    return note_id_enregistre(str(class_name), saved)


METRIC_ROUND_FIELDS = ("tx_count", "successful_tx", "gas_used", "avg_latency_ms", "max_latency_ms", "block_span")
METRIC_GLOBAL_FIELDS = ("total_transactions", "successful_transactions", "failed_transactions", "success_rate",
                        "total_gas_used", "avg_tx_latency_ms")


def hx(v):
    if v is None:
        return None
    s = str(v).strip().lower()
    s = s[2:] if s.startswith("0x") else s
    return s or None


def is_live(snapshot) -> bool:
    return bool(isinstance(snapshot, dict) and snapshot.get("ok") and snapshot.get("status") == "ON-CHAIN READ-ONLY")


# ------------------------------------------------------------------------------------------------ local references
def local_references(ledgers: dict, merkle_fn) -> dict:
    """Per round: canonical root (LIVE), ledger model hash, active agents, votes, trust, exclusions (EMPIRICAL REPLAY).
    A field not confirmed by the ledgers stays None."""
    out = {}
    for r in sorted((ledgers or {}).get("rounds") or {}):
        g = ledgers["rounds"][r].get("global") or {}
        votes, cons, trust = g.get("votes"), g.get("consensus"), g.get("trust_scores")
        root = None
        if merkle_fn is not None and all(isinstance(x, dict) for x in (votes, cons, trust)):
            root = hx(merkle_fn(copy.deepcopy(votes), copy.deepcopy(cons), copy.deepcopy(trust)))
        n_act = len(cons) if isinstance(cons, dict) else None
        out[r] = {"root": root, "model_hash": hx(g.get("model_global_hash")), "active": sorted(cons) if isinstance(cons, dict) else None,
                  "n_active": n_act, "n_votes": sum(len(v) for v in votes.values()) if isinstance(votes, dict) else None,
                  "n_expected": n_act * (n_act - 1) if n_act is not None else None, "trust": trust,
                  "excluded": g.get("excluded_agents")}
    return out


def address_names(audit: dict) -> dict:
    """{address.lower(): agent} from the saved audit (the contract stores addresses, not names)."""
    return {str(v.get("address", "")).lower(): n for n, v in ((audit or {}).get("agents_final") or {}).items()}


# ------------------------------------------------------------------------------------------ Verify on Blockchain
REHASH_LABEL_V1 = "roundGlobalModelHash = re-hash final_global_model.pth"
REHASH_LABEL_V2 = "roundGlobalModelHash = re-hash modele_final.safetensors"


def verify(snapshot: dict, refs: dict, rehash_r10, audit: dict, fns, names: dict = None,
           rehash_label: str = REHASH_LABEL_V1) -> dict:
    """Every comparison Besu vs local reference. fns = chain_bridge (compare_live, verify_round_hash, live_agent).
    names {agent: address}: from the saved audit (run v1) or given by the caller (run v2, network_config.json).
    Without a live snapshot every comparison is NON CONFIRMÉ (the dashboard rule)."""
    if names is None:
        names = {n: v.get("address") for n, v in ((audit or {}).get("agents_final") or {}).items()}
    rounds, last = {}, max(refs) if refs else None
    for r, ref in refs.items():
        sr = ((snapshot or {}).get("rounds") or {}).get(str(r)) or {}
        items = [("roundMerkleRoot = racine canonique", fns.verify_round_hash(snapshot, r, "roundMerkleRoot", ref["root"])),
                 ("roundGlobalModelHash = hash du ledger", fns.verify_round_hash(snapshot, r, "roundGlobalModelHash", ref["model_hash"])),
                 ("roundActiveCount", fns.compare_live(snapshot, sr.get("roundActiveCount"), ref["n_active"])),
                 ("roundVoteCount", fns.compare_live(snapshot, sr.get("roundVoteCount"), ref["n_votes"])),
                 ("roundExpectedVoteCount", fns.compare_live(snapshot, sr.get("roundExpectedVoteCount"), ref["n_expected"]))]
        if r == last:
            items.append((rehash_label, fns.verify_round_hash(snapshot, r, "roundGlobalModelHash", hx(rehash_r10))))
        for n, addr in sorted(names.items()):
            rec = (fns.live_agent(snapshot, addr) if addr else None) or {}
            local = (n in ref["active"]) if ref["active"] is not None else None
            items.append((f"wasActiveInRound({n})",
                          fns.compare_live(snapshot, (rec.get("active_in_round") or {}).get(str(r)), local)))
        rounds[r] = items
    final = []
    if last is not None:
        t, x = refs[last]["trust"], refs[last]["excluded"]
        for n, addr in sorted(names.items()):
            rec = (fns.live_agent(snapshot, addr) if addr else None) or {}
            local_t = int(round(float(t[n]) * 1000)) if isinstance(t, dict) and t.get(n) is not None else None
            local_x = (n in x) if isinstance(x, list) else None
            final.append((f"getTrust({n}) [0–1000]", fns.compare_live(snapshot, rec.get("trust"), local_t)))
            final.append((f"isExcluded({n})", fns.compare_live(snapshot, rec.get("excluded"), local_x)))
    counts = Counter(c["label"] for items in list(rounds.values()) + [final] for _, c in items)
    return {"live": is_live(snapshot), "rounds": rounds, "final": final, "counts": dict(counts),
            "total": sum(counts.values()), "last_round": last}


def overall(result) -> dict:
    """{label, text} of a Verify-on-Blockchain result (verify output): ON-CHAIN VERIFIED only if Besu was read live
    now AND every comparison is ON-CHAIN VERIFIED; MISMATCH if one differs; otherwise NON CONFIRMÉ."""
    if result is None:
        return {"label": NC, "text": "références locales indisponibles : aucune comparaison on-chain"}
    c, total = result["counts"], result["total"]
    if not result["live"]:
        return {"label": NC, "text": "Besu non lisible maintenant : aucune valeur n'est déclarée vérifiée sur la chaîne"}
    if c.get(MISMATCH):
        return {"label": MISMATCH, "text": f"{c[MISMATCH]}/{total} comparaison(s) différente(s)"}
    if c.get(NC) or not total:
        n_nc = c[NC] if NC in c else 0          # counts of verify: an absent label was counted 0 times
        return {"label": NC, "text": f"lecture partielle : {n_nc}/{total} comparaison(s) non confirmée(s)"}
    return {"label": VERIFIED, "text": f"{c.get(VERIFIED)}/{total} comparaisons ON-CHAIN VERIFIED"}


def saved_audit_rows(audit: dict, refs: dict) -> list:
    """Offline view: saved on-chain audit (PRECOMPUTED) compared with the local references (never an on-chain claim)."""
    rows = []
    ar = (audit or {}).get("rounds") or {}
    for r, ref in refs.items():
        a = ar.get(str(r)) or {}
        act = a.get("active_agents")
        saved_active = sorted(k for k, v in act.items() if v is True) if isinstance(act, dict) else None
        rows.append({"round": r, "saved_root": hx(a.get("canonical_merkle_root")), "local_root": ref["root"],
                     "root_same": None if a.get("canonical_merkle_root") is None or ref["root"] is None
                     else hx(a.get("canonical_merkle_root")) == ref["root"],
                     "saved_model": hx(a.get("global_model_hash")), "local_model": ref["model_hash"],
                     "model_same": None if a.get("global_model_hash") is None or ref["model_hash"] is None
                     else hx(a.get("global_model_hash")) == ref["model_hash"],
                     "active_same": None if saved_active is None or ref["active"] is None else saved_active == ref["active"]})
    return rows


def banner(snapshot_state, result, incident: dict) -> dict:
    """INCIDENT ANALYSIS COMPLETE banner. It ALWAYS states the blockchain state (decision of 29/09/2026):
    never a global 'verified' when Besu was not read or when a comparison failed."""
    cls, rep = incident.get("class_name"), incident.get("report_label")
    detail = f"Incident : {cls} · MITRE {incident.get('mitre')} · rapport SOC {rep}"
    if not cls:
        return {"kind": "pending", "text": "ANALYSE EN COURS · AUCUNE CLASSE D'INCIDENT",
                "detail": "Lancez l'analyse en page 1 ou choisissez une classe dans l'onglet « MITRE + rapport SOC »."}
    if not snapshot_state:
        return {"kind": "pending", "text": "ANALYSE EN COURS · BLOCKCHAIN NON LUE",
                "detail": detail + " · cliquez « Verify on Blockchain » pour lire Besu."}
    snap = snapshot_state["snapshot"]
    when = f"lu à {snapshot_state['read_at']}"
    if result is None:
        return {"kind": "nc", "text": "INCIDENT ANALYSIS COMPLETE · ON-CHAIN NON CONFIRMÉ",
                "detail": detail + " · références locales indisponibles : aucune comparaison on-chain."}
    c = result["counts"]
    if not result["live"]:
        return {"kind": "nc", "text": "INCIDENT ANALYSIS COMPLETE · ON-CHAIN NON CONFIRMÉ",
                "detail": detail + f" · Besu non lisible ({when}) : {snap.get('reason')}. Aucune valeur n'a été "
                                   "vérifiée sur la chaîne ; seules les références locales et l'audit sauvegardé sont affichés."}
    if c.get(MISMATCH):
        return {"kind": "bad", "text": f"INCIDENT ANALYSIS COMPLETE · MISMATCH ON-CHAIN ({c[MISMATCH]}/{result['total']})",
                "detail": detail + f" · bloc {snap.get('block_number')}, {when}."}
    if c.get(NC) or not result["total"]:
        return {"kind": "nc", "text": f"INCIDENT ANALYSIS COMPLETE · ON-CHAIN NON CONFIRMÉ ({c.get(NC, 0)}/{result['total']})",
                "detail": detail + f" · bloc {snap.get('block_number')}, {when} : lecture partielle."}
    return {"kind": "ok", "text": "INCIDENT ANALYSIS COMPLETE · ON-CHAIN VERIFIED",
            "detail": detail + f" · {c.get(VERIFIED)}/{result['total']} comparaisons ON-CHAIN VERIFIED · bloc "
                               f"{snap.get('block_number')}, {when}."}


# --------------------------------------------------------------------------------------- tamper (in-memory copy)
def tamper(chain: list, round_n: int, verify_chain, hash_block, merkle_fn, global_round: dict, anchored_root) -> dict:
    """Modify Jetson's trust in the block of `round_n` of a DEEP COPY of one ledger (never the file, never Besu).
    (1) value changed, stored hash kept; (2) value changed and block hash recomputed; (3) canonical root of the
    tampered round vs the anchored root. The original chain object is not modified."""
    if int(round_n) not in TAMPER_ROUNDS:
        raise ValueError(f"round R{round_n} not allowed for the tamper demonstration (R4..R10 only)")
    pos = next(i for i, b in enumerate(chain) if str(b.get("round_id")) == str(int(round_n)))
    old = chain[pos]["trust_scores"][TAMPER_AGENT]
    c1 = copy.deepcopy(chain)
    c1[pos]["trust_scores"][TAMPER_AGENT] = TAMPER_VALUE
    v1 = [x for x in verify_chain(c1) if not x["valid"]]
    c2 = copy.deepcopy(c1)
    c2[pos]["hash"] = hash_block(c2[pos])
    v2 = [x for x in verify_chain(c2) if not x["valid"]]
    trust = copy.deepcopy(global_round["trust_scores"])
    trust[TAMPER_AGENT] = TAMPER_VALUE
    root_t = hx(merkle_fn(copy.deepcopy(global_round["votes"]), copy.deepcopy(global_round["consensus"]), trust)) \
        if merkle_fn is not None else None
    return {"position": pos, "index": chain[pos].get("index"), "old": old, "new": TAMPER_VALUE,
            "is_last": pos == len(chain) - 1, "step1": v1, "step2": v2, "tampered_root": root_t,
            "anchored_root": hx(anchored_root),
            "root_differs": None if root_t is None or anchored_root is None else root_t != hx(anchored_root)}


# ----------------------------------------------------------------------------------------------- MITRE + report
def mitre_view(class_name: str, report, get_mitre_info, provenance: dict) -> dict:
    canon_id, canon_name = get_mitre_info(str(class_name))
    view = {"class_name": class_name, "canonical_id": canon_id, "canonical_name": canon_name,
            "benign": canon_id is None, "provenance": (provenance or {}).get(str(class_name).upper()),
            "report": report, "saved_id": None, "state": None, "note": None}
    if report is not None:
        saved = report.get("mitre_id")
        saved = None if saved in (None, "NONE") else str(saved)
        note = _note_nb08b(class_name, saved) if saved != canon_id else None
        if note is not None:
            state = "DIVERGENT"
        elif saved == canon_id:
            state = "IDENTIQUE"
        elif saved and canon_id and saved.startswith(canon_id + "."):
            state = "SOUS-TECHNIQUE"
        else:
            state = "DIVERGENT"
        view.update(saved_id=saved, state=state, note=note)
    return view


def gauges(llm: dict) -> dict:
    """NB08b evaluation (PRECOMPUTED): MITRE awareness % and NIST compliance, base -> fine-tuned. None if absent."""
    m, n = (llm or {}).get("mitre_awareness") or {}, (llm or {}).get("nist_compliance") or {}
    return {"mitre": (m.get("base_pct"), m.get("ft_pct")), "nist": (n.get("base_mean"), n.get("ft_mean"))}


# ------------------------------------------------------------------------------------------------ Besu metrics
def metrics_view(metrics: dict) -> dict:
    """Global and per-round metrics of the final run (PRECOMPUTED). Fields empty in every round are listed, never shown."""
    rr = (metrics or {}).get("rounds") or {}
    keys = sorted(rr, key=int)
    empty = sorted({k for r in keys for k in (rr[r] or {})
                    if all((rr[x] or {}).get(k) in (None, 0, 0.0, [], {}) for x in keys)})
    g = (metrics or {}).get("global_metrics") or {}
    return {"global": {k: g.get(k) for k in METRIC_GLOBAL_FIELDS},
            "rounds": [{"round": int(r), **{k: (rr[r] or {}).get(k) for k in METRIC_ROUND_FIELDS}} for r in keys],
            "empty": empty, "exported_at": (metrics or {}).get("exported_at"),
            "sum_ok": bool(keys) and sum((rr[r] or {}).get("tx_count") or 0 for r in keys) == g.get("total_transactions")}
