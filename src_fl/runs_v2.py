"""Runs multi-agents de la v2 : lecture seule, recalcul independant et comparaisons (NB09 v2).

Sources, toutes lues sans modification dans docker/output/run_<scenario>/ :
  - registre.json des 6 processus (5 agents + agregateur), historique.json et resultat.json de l'agregateur ;
  - acl.jsonl (messages FIPA-ACL : envoye / recu / accepte / refuse), journal.log (etats FSM), transactions.jsonl ;
  - verification_onchain.json (ecrit par docker/v2_verify_onchain.py a la fin du run), contract_deployed.json
    (adresse et ABI du contrat FLTrustRegistry du run), modele_final.safetensors ;
  - scenario : results/byzantin_v2/runs/<scenario>__Vote_Confiance_v2__s42.json (attaquants, attaque, debut).

Recalculs, sans reutiliser les valeurs enregistrees :
  - racine de Merkle et hash de chaque bloc : implementation propre a ce module (feuilles, JSON canonique, SHA-256),
    comparee a celle du runtime (docker/fl_v2/protocole.py) par les tests ;
  - votes, consensus, confiance, exclusions et poids d'agregation : rejoues round par round a partir des scores
    croises et des F1 propres du registre, avec le code de la simulation (src_fl.defenses.VoteConfiance,
    src_fl.attaques.votes_collusion) ; poids = confiance x nombre de votes ACCEPT, normalises ;
  - hash du modele global final : recalcule depuis modele_final.safetensors (meme definition que fl_v2.securite).
Comparaisons : hors ligne (verification_onchain.json, historique de l'agregateur, transactions) ; en ligne si la
chaine v2 repond sur 127.0.0.1:18545 (lectures eth_call / receipts seulement, aucune transaction, aucune cle).
Aucune ecriture dans ce module.
"""
import copy
import hashlib
import json
import re
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
RUNS = ROOT / "docker" / "output"
SIMULATIONS = ROOT / "results" / "byzantin_v2" / "runs"
RESEAU = ROOT / "docker" / "besu" / "network_config.json"
SCENARIOS = ("1att_bruit_gaussien_r1", "2att_collusion_r1", "1att_sign_flip_r1")
DEFENSE, GRAINE = "Vote_Confiance_v2", 42
# (dossier du run, nom de la simulation) dans l'ordre canonique (docker/fl_v2/identites.py, verifie par les tests)
AGENTS = (("esp32", "ESP32"), ("rpizero", "RPi_Zero"), ("rpi3", "RPi_3"), ("jetson", "Jetson_Nano"),
          ("gateway", "Gateway"))
NOMS = tuple(n for _, n in AGENTS)
AGREGATEUR = "aggregateur"
DOSSIERS = {**{n: d for d, n in AGENTS}, AGREGATEUR: AGREGATEUR}
PROTOCOLES = ("fl-round", "fl-update", "fl-vote", "fl-global", "fl-block", "fl-exclusion")
CODES_VOTE = {"ACCEPT": 1, "REJECT": 2, "ABSTAIN": 3}            # enum du contrat FLTrustRegistry
CODES_DECISION = {"ACCEPTED": 1, "REJECTED": 2, "ABSTAIN": 3}
GENESE = "0" * 64
RPC = "http://127.0.0.1:18545"
_ETAT = re.compile(r"^\[(\d\d:\d\d:\d\d)\] (\S+) \| R(\d+) etat (\w+)$")


def canon(objet):
    """JSON canonique (cles triees, sans espaces, ASCII) : definition de fl_v2.securite.json_canonique."""
    return json.dumps(objet, sort_keys=True, separators=(",", ":"), ensure_ascii=True, allow_nan=False)


def ordre(noms):
    return sorted(noms, key=NOMS.index)


# ------------------------------------------------------------------------------------------------ lecture
def _json(chemin):
    return json.loads(Path(chemin).read_text(encoding="utf-8"))


def _jsonl(chemin):
    chemin = Path(chemin)
    if not chemin.exists():
        return []
    return [json.loads(l) for l in chemin.read_text(encoding="utf-8").splitlines() if l.strip()]


def dossier_run(scenario):
    return RUNS / f"run_{scenario}"


def charger_run(scenario, dossier=None):
    """Fichiers d'un run (lecture seule). dossier : autre emplacement (tests)."""
    d = Path(dossier) if dossier else dossier_run(scenario)
    procs = (*NOMS, AGREGATEUR)
    deploiement = _json(d / "contract_deployed.json")
    return {
        "scenario": scenario, "dossier": d, "run_id": (d / "run_id.txt").read_text(encoding="utf-8").strip(),
        "registres": {p: _json(d / DOSSIERS[p] / "registre.json") for p in procs},
        "historique": _json(d / AGREGATEUR / "historique.json"),
        "resultat": _json(d / AGREGATEUR / "resultat.json"),
        "acl": {p: _jsonl(d / DOSSIERS[p] / "acl.jsonl") for p in procs},
        "transactions": {p: _jsonl(d / DOSSIERS[p] / "transactions.jsonl") for p in procs},
        "journaux": {p: (d / DOSSIERS[p] / "journal.log").read_text(encoding="utf-8", errors="replace")
                     for p in procs},
        "verification": _json(d / "verification_onchain.json"),
        "contrat": {"adresse": deploiement["contract_address"], "bloc": deploiement.get("block_number"),
                    "abi": deploiement["abi"]},
        "simulation": charger_scenario(scenario),
    }


def charger_scenario(scenario):
    """Attaquants, attaque et debut du scenario, lus dans le JSON de la simulation NB07 v2 (jamais ecrits ici)."""
    r = _json(SIMULATIONS / f"{scenario}__{DEFENSE}__s{GRAINE}.json")
    assert r["scenario"] == scenario and r["defense"] == DEFENSE and r["graine"] == GRAINE
    return {"attaque": r["attaque"], "attaquants": list(r["attaquants"]),
            "debut": r["debut"] if r["debut"] is not None else 10 ** 6}


def adresses():
    """Adresses publiques des agents (network_config.json : adresses et noms seulement)."""
    config = _json(RESEAU)
    par_dossier = {a["name"]: a["address"] for a in config["fl_agents"]}
    return {**{n: par_dossier[d] for d, n in AGENTS}, AGREGATEUR: config["aggregator"]["address"]}


# ------------------------------------------------------------------------------- Merkle et bloc (recalcul)
def feuilles(contenu, precedent):
    """Feuilles du bloc d'un round (meme definition que le runtime, reecrite ici)."""
    f = ["ROUND|%d" % contenu["round"], "PRECEDENT|" + precedent, "ACTIFS|" + canon(contenu["actifs"])]
    f += ["UPDATE|%s|%s" % (a, h) for a, h in contenu["updates"].items()]
    for votant, votes in contenu["votes"].items():
        f += ["VOTE|%s|%s|%s" % (votant, c, d) for c, d in votes.items()]
    f += ["CONSENSUS|%s|%s" % (a, d) for a, d in contenu["consensus"].items()]
    f += ["CONFIANCE|%s|%s" % (a, canon(t)) for a, t in contenu["confiance"].items()]
    f += ["EXCLUS|" + canon(contenu["nouveaux_exclus"]), "POIDS|" + canon(contenu["poids"]),
          "GLOBAL|" + contenu["global_hash"]]
    return f


def racine_merkle(liste):
    """SHA-256 ; feuille = H(0x00 || donnee), noeud = H(0x01 || gauche || droite) ; dernier noeud duplique si impair."""
    niveau = [hashlib.sha256(bytes([0]) + x.encode("utf-8")).digest() for x in liste]
    if not niveau:
        niveau = [hashlib.sha256(bytes([0])).digest()]
    while len(niveau) > 1:
        if len(niveau) % 2 == 1:
            niveau = niveau + [niveau[-1]]
        niveau = [hashlib.sha256(bytes([1]) + niveau[i] + niveau[i + 1]).digest() for i in range(0, len(niveau), 2)]
    return niveau[0].hex()


def hash_bloc(bloc):
    entete = {"index": bloc["index"], "precedent": bloc["precedent"], "contenu": bloc["contenu"],
              "racine_merkle": bloc["racine_merkle"]}
    return hashlib.sha256(canon(entete).encode("utf-8")).hexdigest()


def verifier_chaine(registre):
    """Chainage, racine de Merkle et hash de chaque bloc recalcules. Liste des ecarts par round (vide = intact)."""
    lignes, precedent = [], GENESE
    for bloc in registre:
        ecarts = []
        if bloc["precedent"] != precedent:
            ecarts.append("chainage")
        racine = racine_merkle(feuilles(bloc["contenu"], bloc["precedent"]))
        if racine != bloc["racine_merkle"]:
            ecarts.append("racine de Merkle")
        if hash_bloc({**bloc, "racine_merkle": racine}) != bloc["hash_bloc"]:
            ecarts.append("hash du bloc")
        lignes.append({"round": bloc["index"], "racine_recalculee": racine, "ecarts": ecarts})
        precedent = bloc["hash_bloc"]
    return lignes


# ------------------------------------------------------------------------ decisions (rejeu de la simulation)
def rejouer_decisions(run):
    """Rejoue votes, consensus, confiance, exclusions et poids round par round, depuis les scores croises et les F1
    propres du registre, avec le code de la simulation. Retourne une ligne par round avec les valeurs recalculees."""
    from src_fl import attaques, defenses
    sc = run["simulation"]
    vc = defenses.VoteConfiance(list(NOMS), mode_majorite=defenses.mode_majorite(DEFENSE),
                                controle_direction=defenses.controle_direction(DEFENSE))
    assert vc.vote.majority_mode == "relative" and not vc.controle_direction
    lignes = []
    for bloc in run["registres"][AGREGATEUR]:
        c, r = bloc["contenu"], bloc["index"]
        actifs = vc.actifs()
        mal = [a for a in actifs if a in sc["attaquants"] and attaques.attaque_active(sc["attaque"], r, sc["debut"])]
        votes = {}
        for v in actifs:
            if sc["attaque"] == "collusion" and v in mal:
                votes[v] = attaques.votes_collusion(v, actifs, set(mal))
            else:
                votes[v] = vc.vote.cast_votes({k: c["scores"][v][k] for k in actifs if k != v}, c["f1_propres"][v])
        d = vc.decider({v: votes[v] for v in ordre(votes)})
        brut = {a: d["confiance"][a] * d["nb_accept"][a] for a in d["acceptes"]}
        total = sum(brut.values())
        poids = {a: brut[a] / total for a in d["acceptes"]} if d["acceptes"] and total > 0 else {}
        lignes.append({"round": r, "actifs": actifs, "malveillants": mal, "votes": votes,
                       "consensus": dict(d["consensus"]), "confiance": dict(d["confiance"]),
                       "nouveaux_exclus": ordre(d["nouveaux_exclus"]),          # registre : ordre canonique
                       "votants_insuffisants": ordre(d["votants_insuffisants"]), "acceptes": list(d["acceptes"]),
                       "poids": poids, "aucun_accepte": not d["acceptes"]})
    return lignes


def _egal_poids(a, b, tol=1e-12):
    return sorted(a) == sorted(b) and all(abs(a[k] - b[k]) <= tol for k in a)


def comparer_decisions(run, rejeu=None):
    """Valeurs recalculees == registre de l'agregateur, round par round. Liste des ecarts par round."""
    rejeu = rejeu or rejouer_decisions(run)
    lignes = []
    for x, bloc in zip(rejeu, run["registres"][AGREGATEUR]):
        c, ecarts = bloc["contenu"], []
        if x["actifs"] != c["actifs"]:
            ecarts.append("actifs")
        for v, votes in x["votes"].items():
            for k, dec in votes.items():
                if c["votes"].get(v, {}).get(k) != dec:
                    ecarts.append(f"vote {v}->{k}")
        if sorted(c["votes"]) != sorted(x["votes"]) or any(sorted(c["votes"][v]) != sorted(x["votes"][v])
                                                           for v in x["votes"]):
            ecarts.append("ensemble des votes")
        for a in x["actifs"]:
            if c["consensus"].get(a) != x["consensus"][a]:
                ecarts.append(f"consensus {a}")
        for a in NOMS:
            if abs(c["confiance"][a] - x["confiance"][a]) > 1e-12:
                ecarts.append(f"confiance {a}")
        for cle in ("nouveaux_exclus", "votants_insuffisants", "acceptes", "aucun_accepte"):
            if c[cle] != x[cle]:
                ecarts.append(cle)
        if not _egal_poids(c["poids"], x["poids"]):
            ecarts.append("poids")
        lignes.append({"round": x["round"], "ecarts": ecarts})
    return lignes


# ---------------------------------------------------------------------------------------- modele global
def hash_modele(etat):
    """Hash d'un state_dict : cles triees, dtype, forme, octets (definition de fl_v2.securite.hash_modele)."""
    h = hashlib.sha256()
    for cle in sorted(etat):
        t = etat[cle].detach().cpu().contiguous()
        h.update(cle.encode("utf-8"))
        h.update(str(t.dtype).encode("ascii"))
        h.update(str(tuple(t.shape)).encode("ascii"))
        h.update(t.numpy().tobytes())
    return h.hexdigest()


def hash_modele_final(run):
    from safetensors.torch import load_file
    return hash_modele(load_file(str(run["dossier"] / AGREGATEUR / "modele_final.safetensors")))


# ----------------------------------------------------------------------------------- comparaisons hors ligne
def comparer_hors_ligne(run, rejeu=None):
    """Recalcul == registres, historique, verification_onchain.json et transactions, round par round."""
    rejeu = rejeu or rejouer_decisions(run)
    reg = run["registres"][AGREGATEUR]
    identiques = len({canon(r) for r in run["registres"].values()}) == 1
    chaine = verifier_chaine(reg)
    decisions = comparer_decisions(run, rejeu)
    hist = {h["round"]: h for h in run["historique"]}
    verif = {x["round"]: x for x in run["verification"]["rounds"]}
    tx = [t for p in run["transactions"].values() for t in p]
    final = hash_modele_final(run)
    lignes = []
    for bloc, x, ch, de in zip(reg, rejeu, chaine, decisions):
        r, c = bloc["index"], bloc["contenu"]
        h, v = hist.get(r, {}), verif.get(r, {})
        ecarts = list(ch["ecarts"]) + list(de["ecarts"])
        for cle_h, valeur in (("global_hash", c["global_hash"]), ("racine_merkle", ch["racine_recalculee"]),
                              ("hash_bloc", bloc["hash_bloc"]), ("consensus", x["consensus"]),
                              ("nouveaux_exclus", x["nouveaux_exclus"]), ("actifs", x["actifs"])):
            lu = h.get(cle_h)
            if cle_h == "nouveaux_exclus" and isinstance(lu, list):
                lu = ordre(lu)                                  # historique : ordre alphabetique, meme ensemble
            if lu != valeur:
                ecarts.append(f"historique {cle_h}")
        if any(abs(h.get("confiance", {}).get(a, -1) - x["confiance"][a]) > 1e-12 for a in NOMS):
            ecarts.append("historique confiance")
        if not v.get("ok") or v.get("ecarts"):
            ecarts.append("verification on-chain du run")
        if any(v.get("confiance_onchain", {}).get(a) != round(x["confiance"][a] * 1000) for a in NOMS):
            ecarts.append("confiance on-chain (verification_onchain.json)")
        if ordre(v.get("exclus_onchain", [])) != x["nouveaux_exclus"]:
            ecarts.append("exclusions on-chain (verification_onchain.json)")
        tx_r = [t for t in tx if t["round"] == r]
        n_hash = sum(t["type"] == "submitModelHash" for t in tx_r)
        n_votes = sum(t["type"] == "submitVote" for t in tx_r)
        if n_hash != len(x["actifs"]):
            ecarts.append("transactions submitModelHash")
        if n_votes != sum(len(vs) for vs in x["votes"].values()):
            ecarts.append("transactions submitVote")
        if any(t["statut"] != 1 for t in tx_r):
            ecarts.append("transaction annulee")
        if r == reg[-1]["index"] and final != c["global_hash"]:
            ecarts.append("hash du modele final")
        lignes.append({"round": r, "ok": not ecarts, "ecarts": ecarts, "racine_merkle": ch["racine_recalculee"],
                       "global_hash": c["global_hash"], "n_votes": n_votes, "n_hash": n_hash,
                       "exclus": x["nouveaux_exclus"], "confiance": x["confiance"]})
    return {"scenario": run["scenario"], "registres_identiques": identiques,
            "hash_modele_final": final, "rounds": lignes,
            "ok": identiques and all(x["ok"] for x in lignes) and len(lignes) > 0}


# ----------------------------------------------------------------------------------------- lecture en ligne
def chaine_joignable(rpc=RPC, delai_s=2.0):
    """Vrai si un noeud v2 repond sur 127.0.0.1:18545 (sonde TCP seulement)."""
    import socket
    from urllib.parse import urlparse
    u = urlparse(rpc)
    assert u.hostname in ("127.0.0.1", "localhost") and u.port == 18545, rpc
    try:
        with socket.create_connection((u.hostname, u.port), timeout=delai_s):
            return True
    except OSError:
        return False


def lire_onchain(run, rpc=RPC, w3=None):
    """Lecture du contrat du run (eth_call et recus de transactions seulement ; aucune transaction, aucune cle).
    w3 : injection pour les tests. Retourne, par round, les valeurs lues sur la chaine."""
    from web3 import Web3
    if w3 is None:
        from web3.middleware import ExtraDataToPOAMiddleware
        w3 = Web3(Web3.HTTPProvider(rpc, request_kwargs={"timeout": 30}))
        w3.middleware_onion.inject(ExtraDataToPOAMiddleware, layer=0)
    contrat = w3.eth.contract(address=run["contrat"]["adresse"], abi=run["contrat"]["abi"])
    f, adr = contrat.functions, adresses()
    par_adresse = {adr[a].lower(): a for a in NOMS}
    finalisations = {t["round"]: t["tx_hash"] for t in run["transactions"][AGREGATEUR] if t["type"] == "finalizeVoting"}
    confiance, lignes = {a: 1000 for a in NOMS}, []
    from eth_utils import event_abi_to_log_topic
    evts = {n: getattr(contrat.events, n)() for n in ("TrustUpdated", "AgentExcluded")}
    for bloc in run["registres"][AGREGATEUR]:
        r, c = bloc["index"], bloc["contenu"]
        recu = w3.eth.get_transaction_receipt(finalisations[r])
        exclus = []
        for nom, ev in evts.items():
            topic = event_abi_to_log_topic(ev.abi)
            for log in recu["logs"]:
                if log["address"].lower() == contrat.address.lower() and log["topics"] and \
                        bytes(log["topics"][0]) == topic:
                    args = ev.process_log(log)["args"]
                    if nom == "TrustUpdated":
                        confiance[par_adresse[args["agent"].lower()]] = int(args["newTrust"])
                    else:
                        exclus.append(par_adresse[args["agent"].lower()])
        lignes.append({
            "round": r, "phase": f.getRoundPhase(r).call(),
            "global_hash": bytes(f.roundGlobalModelHash(r).call()).hex(),
            "racine_merkle": bytes(f.roundMerkleRoot(r).call()).hex(),
            "updates": {a: bytes(f.getModelHash(r, adr[a]).call()).hex() for a in c["actifs"]},
            "decisions": {a: f.getRoundDecision(r, adr[a]).call() for a in c["actifs"]},
            "votes": {v: {k: f.getVote(r, adr[v], adr[k]).call() for k in vs} for v, vs in c["votes"].items()},
            "confiance": dict(confiance), "exclus": ordre(exclus), "bloc_finalisation": recu["blockNumber"]})
    return lignes


def comparer_onchain(run, lectures, rejeu=None):
    """Recalcul == valeurs lues sur la chaine, round par round."""
    rejeu = rejeu or rejouer_decisions(run)
    chaine = verifier_chaine(run["registres"][AGREGATEUR])
    lignes = []
    for bloc, x, ch, l in zip(run["registres"][AGREGATEUR], rejeu, chaine, lectures):
        c, ecarts = bloc["contenu"], []
        if l["phase"] != 5:
            ecarts.append("phase != FINALIZED")
        if l["global_hash"] != c["global_hash"]:
            ecarts.append("hash du global")
        if l["racine_merkle"] != ch["racine_recalculee"]:
            ecarts.append("racine de Merkle")
        ecarts += [f"hash du modele de {a}" for a in x["actifs"] if l["updates"].get(a) != c["updates"][a]]
        ecarts += [f"decision {a}" for a in x["actifs"] if l["decisions"].get(a) != CODES_DECISION[x["consensus"][a]]]
        ecarts += [f"vote {v}->{k}" for v, vs in x["votes"].items() for k, d in vs.items()
                   if l["votes"].get(v, {}).get(k) != CODES_VOTE[d]]
        ecarts += [f"confiance {a}" for a in NOMS if l["confiance"][a] != round(x["confiance"][a] * 1000)]
        if l["exclus"] != x["nouveaux_exclus"]:
            ecarts.append("exclusions")
        lignes.append({"round": x["round"], "ok": not ecarts, "ecarts": ecarts})
    return {"scenario": run["scenario"], "rounds": lignes, "ok": all(x["ok"] for x in lignes) and len(lignes) > 0}


# ------------------------------------------------------------------------------------- falsification
def falsifier(run):
    """Trois falsifications d'une COPIE en memoire du registre de l'agregateur (round du milieu) ; chacune doit etre
    detectee par le recalcul. Les fichiers ne sont jamais modifies."""
    reg = run["registres"][AGREGATEUR]
    i = (len(reg) - 1) // 2
    r = reg[i]["index"]
    cas = []

    def essai(nom, modifier):
        """Verification complete de la copie : chaine (Merkle, hash de bloc) et rejeu des decisions."""
        copie = copy.deepcopy(run)
        modifier(copie["registres"][AGREGATEUR][i]["contenu"])
        chaine = {e for x in verifier_chaine(copie["registres"][AGREGATEUR]) for e in x["ecarts"]}
        rejeu = {e.split(" ")[0] for x in comparer_decisions(copie) for e in x["ecarts"]}
        cas.append({"falsification": nom, "round": r, "detecte_par": sorted(chaine | rejeu)})

    v = next(iter(reg[i]["contenu"]["votes"]))
    k = next(iter(reg[i]["contenu"]["votes"][v]))
    autre = {"ACCEPT": "REJECT", "REJECT": "ACCEPT", "ABSTAIN": "ACCEPT"}
    essai(f"vote {v}->{k} inverse", lambda c: c["votes"][v].__setitem__(k, autre[c["votes"][v][k]]))
    a = reg[i]["contenu"]["actifs"][0]
    essai(f"hash de la mise a jour de {a}", lambda c: c["updates"].__setitem__(a, "f" * 64))
    essai(f"score {v}->{k} (F1 croise) mis a 0", lambda c: c["scores"][v].__setitem__(k, 0.0))
    for x in cas:
        x["detectee"] = bool(x["detecte_par"])
    return cas


# --------------------------------------------------------------------------------- statistiques multi-agents
def messages(run):
    """Toutes les lignes ACL, avec le processus qui les a journalisees et le round (thread)."""
    out = []
    for p, lignes in run["acl"].items():
        for l in lignes:
            out.append({**l, "processus": p, "round": int(l["thread"])})
    return sorted(out, key=lambda x: x["t"])


def stats_acl(run):
    """Messages envoyes par protocole et par round, statuts des messages recus (signature), presence XMPP."""
    msgs = messages(run)
    envoyes = Counter((m["protocol"], m["round"]) for m in msgs if m["sens"] == "envoye")
    statuts = Counter(m.get("statut") for m in msgs if m["sens"] in ("accepte", "refuse"))
    refus = [m for m in msgs if m["sens"] == "refuse"]
    rounds = sorted({m["round"] for m in msgs})
    par_round = [{"round": r, **{p: envoyes.get((p, r), 0) for p in PROTOCOLES}} for r in rounds]
    presence = [{"round": h["round"], "presents": len(h.get("presence", {}).get("presents", [])),
                 "absents": list(h.get("presence", {}).get("absents", [])),
                 "attente_s": h.get("presence", {}).get("attente_s")} for h in run["historique"]]
    return {"scenario": run["scenario"], "par_round": par_round,
            "par_protocole": {p: sum(envoyes.get((p, r), 0) for r in rounds) for p in PROTOCOLES},
            "n_envoyes": sum(m["sens"] == "envoye" for m in msgs), "n_recus": sum(m["sens"] == "recu" for m in msgs),
            "n_acceptes": sum(m["sens"] == "accepte" for m in msgs), "n_refuses": len(refus),
            "statuts": dict(statuts), "presence": presence}


# ------------------------------------------------------------------------------------- vue d'un round (demos)
def etats_fsm(run, r):
    """Etats FSM traverses par chaque processus au round r (journal.log) : [(heure, etat), ...]."""
    out = {}
    for p, texte in run["journaux"].items():
        out[p] = [(m.group(1), m.group(4)) for m in map(_ETAT.match, texte.splitlines())
                  if m and int(m.group(3)) == r]
    return out


def vue_round(run, r):
    """Tout ce qu'affichent les demos pour un round : etats FSM, messages ACL (rejoues dans l'ordre), decision,
    exclusions, bloc du registre, transactions Besu (bloc, gas)."""
    bloc = next(b for b in run["registres"][AGREGATEUR] if b["index"] == r)
    hist = next(h for h in run["historique"] if h["round"] == r)
    tx = sorted((t for p in run["transactions"].values() for t in p if t["round"] == r), key=lambda t: t["t_envoi"])
    msgs = [m for m in messages(run) if m["round"] == r]
    return {"round": r, "etats": etats_fsm(run, r), "messages": msgs,
            "consensus": bloc["contenu"]["consensus"], "votes": bloc["contenu"]["votes"],
            "confiance": bloc["contenu"]["confiance"], "nouveaux_exclus": bloc["contenu"]["nouveaux_exclus"],
            "exclus": hist.get("exclus", []), "acceptes": bloc["contenu"]["acceptes"],
            "poids": bloc["contenu"]["poids"], "global_hash": bloc["contenu"]["global_hash"],
            "hash_bloc": bloc["hash_bloc"], "racine_merkle": bloc["racine_merkle"],
            "transactions": [{k: t[k] for k in ("type", "emetteur", "bloc", "gas_utilise", "statut", "tx_hash",
                                                 "inclusion_s")} for t in tx],
            "bloc_besu_finalisation": next((t["bloc"] for t in tx if t["type"] == "finalizeRound"), None),
            "gas_total": sum(t["gas_utilise"] for t in tx), "contrat": run["contrat"]["adresse"],
            "presence": hist.get("presence", {}), "val_f1": hist.get("val_f1")}
