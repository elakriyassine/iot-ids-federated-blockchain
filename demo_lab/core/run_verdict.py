"""
A real run compared with its run of reference, block by block: the same four levels in the proof tool and in the console.

  IDENTIQUE AU BIT PRÈS                     every block is identical;
  DÉCISIONS IDENTIQUES                      same decisions, same values; only updates that were not aggregated differ, and with
                                            them, by chaining, the Merkle roots and the block hashes;
  DÉCISIONS IDENTIQUES, VALEURS PROPAGÉES   same decisions; a numerical difference reached the values (scores, F1, weights, global
                                            model), usually from the update of an accepted agent;
  ÉCART DE DÉCISION                         a vote, a consensus, a trust, an exclusion, an active agent or an aggregated agent differs.

No file is read here: the caller gives the two lists of blocks.
"""

BIT_IDENTICAL = "IDENTIQUE AU BIT PRÈS"
SAME_DECISIONS = "DÉCISIONS IDENTIQUES"
VALUES_PROPAGATED = "DÉCISIONS IDENTIQUES, VALEURS PROPAGÉES"
DECISION_GAP = "ÉCART DE DÉCISION"
NOT_COMPARED = "NON COMPARÉ"                     # no round to compare yet: not a fifth level, nothing is claimed
LEVELS = (BIT_IDENTICAL, SAME_DECISIONS, VALUES_PROPAGATED, DECISION_GAP)
DECISION_FIELDS = ("actifs", "votes", "consensus", "confiance", "nouveaux_exclus", "votants_insuffisants", "acceptes", "aucun_accepte")
UPDATES = "updates"                              # compared on their own: a different hash is not yet a different value


def compare_round(block: dict, reference: dict) -> dict:
    """One block against the same round of the reference."""
    c, d = block["contenu"], reference["contenu"]
    others = sorted(k for k in set(c) | set(d) if k not in DECISION_FIELDS and k != UPDATES and c.get(k) != d.get(k))
    different = {a: h[:12] for a, h in c[UPDATES].items() if h != d[UPDATES].get(a)}
    return {"round": block["index"], "block_identical": block == reference,      # the whole block: a stored hash alone can be stale
            "root_identical": block["racine_merkle"] == reference["racine_merkle"],
            "decision_fields": [k for k in DECISION_FIELDS if c.get(k) != d.get(k)], "value_fields": others,
            "updates_different": different, "accepted_different": sorted(a for a in different if c["consensus"].get(a) == "ACCEPTED")}


def classify(rows: list) -> str:
    if not rows:
        return NOT_COMPARED
    if any(x["decision_fields"] for x in rows):
        return DECISION_GAP
    if all(x["block_identical"] for x in rows):
        return BIT_IDENTICAL
    if any(x["value_fields"] or x["accepted_different"] for x in rows):
        return VALUES_PROPAGATED
    return SAME_DECISIONS


def compare_runs(blocks: list, reference: list) -> dict:
    """{level, rounds, first_decision_gap, first_value_round, origin}. origin: accepted agents whose update differs, in the first
    round where the values differ. Empty: the origin is not established, and the page says so."""
    rows = [compare_round(b, r) for b, r in zip(blocks or [], reference or [])]
    gaps = [x["round"] for x in rows if x["decision_fields"]]
    moved = [x for x in rows if x["value_fields"] or x["accepted_different"]]
    return {"level": classify(rows), "rounds": rows, "first_decision_gap": gaps[0] if gaps else None,
            "first_value_round": moved[0]["round"] if moved else None, "origin": moved[0]["accepted_different"] if moved else []}


def conclusion(result: dict) -> str:
    """The comparison in one sentence, for the page. « vérifié » is only given by this measure."""
    level = result["level"]
    if level == DECISION_GAP:
        return f"écart de décision mesuré avec le run de référence au round {result['first_decision_gap']}"
    if level == BIT_IDENTICAL:
        return "identique au bit près au run de référence (vérifié)"
    if level == SAME_DECISIONS:
        return "décisions identiques au run de référence (vérifié)"
    if level == VALUES_PROPAGATED:
        origin = f"mise à jour acceptée de {', '.join(result['origin'])}" if result["origin"] else "origine non établie"
        return f"décisions identiques au run de référence (vérifié), valeurs propagées depuis le round {result['first_value_round']} ({origin})"
    return "comparaison au run de référence en attente du premier round"
