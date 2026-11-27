"""Validation simulation <-> Docker (criteres pre-enregistres dans docker/PROTOCOLE_FIX3.md) et couts.

  python -B docker/v2_compare_sim.py      (apres les 3 scenarios et v2_verify_onchain.py ; lecture seule des runs)

Entrees : results/byzantin_v2/runs/<scenario>__Vote_Confiance_v2__s42.json (simulation NB07 v2 sous Windows,
lecture seule ; criteres (a) et (b)), results/byzantin_v2_linux/runs/<meme nom> (simulation de reference sous Linux,
docker/v2_sim_linux.ps1 ; critere (a')) et docker/output/run_<scenario>/ (resultat, registres, verification on-chain,
transactions, mesures, refus, docker stats).
Sorties :
  results/metrics/fix3_sim_vs_docker.csv     une ligne par scenario x round
  results/metrics/fix3_cout_blockchain.csv   par scenario, round et type de transaction (n, gas, inclusion, calldata)
  results/metrics/fix3_cout_rounds.csv       par scenario et round (temps, part blockchain, signature, octets,
                                             messages et octets XMPP, octets Redis)
  results/metrics/fix3_memoire_conteneurs.csv  memoire maximale par scenario et conteneur (docker stats)
  results/metrics/fix3_resume.json           OK / NON par critere et par scenario (aucun ajustement apres coup)
"""
import csv
import json
import re
import sys
from pathlib import Path

import numpy as np

DOCKER = Path(__file__).resolve().parent
ROOT = DOCKER.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(DOCKER))
from config.paths import assert_inside_v2  # noqa: E402
from v2_prepare_data import SCENARIOS_FIX3, json_simulation  # noqa: E402
from v2_verify_onchain import dossier_processus  # noqa: E402
from fl_v2.identites import AGREGATEUR, NOMS  # noqa: E402

METRICS = ROOT / "results" / "metrics"
TOLERANCE_F1 = 0.01
VALIDATEURS, F_TOLERE = 4, 1          # QBFT : n >= 3f + 1
DECISIONS = ("consensus", "confiance", "exclus", "nouveaux_exclus")
RUNS_LINUX = ROOT / "results" / "byzantin_v2_linux" / "runs"
CRITERES = ("a_decisions_identiques", "a_prime_linux_bit_a_bit", "b_val_f1", "c_onchain_et_registres", "d_securite",
            "e_phases_acl")


def phases_acl(run, r, actifs, nouveaux_exclus):
    """Critere (e) : toutes les phases du round r coordonnees par des messages FIPA-ACL valides (journaux acl.jsonl).
    Agregateur : ouverture envoyee aux 5 agents, mise a jour et vote acceptes de chaque actif, global envoye aux 5,
    bloc accepte des 5, exclusion envoyee si exclusion ; chaque agent : ouverture et global acceptes de
    l'agregateur, mise a jour et vote acceptes de chaque actif."""
    def lignes(p):
        return [l for l in lire_jsonl(run / dossier_processus(p) / "acl.jsonl") if l.get("thread") == r]

    def acceptes(ls, type_):
        return {l["emetteur"] for l in ls if l["sens"] == "accepte" and l["type"] == type_}

    def envoyes(ls, type_):
        return {l["destinataire"] for l in ls if l["sens"] == "envoye" and l["type"] == type_}

    agg, actifs, tous = lignes(AGREGATEUR), set(actifs), set(NOMS)
    ok = (envoyes(agg, "ouverture") == tous and acceptes(agg, "update") == actifs and acceptes(agg, "vote") == actifs
          and envoyes(agg, "global") == tous and acceptes(agg, "bloc") == tous
          and (envoyes(agg, "exclusion") == tous if nouveaux_exclus else True))
    for n in NOMS:
        ls = lignes(n)
        ok &= (acceptes(ls, "ouverture") == {AGREGATEUR} and acceptes(ls, "global") == {AGREGATEUR}
               and acceptes(ls, "update") == actifs and acceptes(ls, "vote") == actifs)
    return bool(ok)


def critere_a_prime(sim, sim_linux, res):
    """Critere (a') : Docker multi-agents = simulation Linux (meme torch, 4 threads) bit a bit, a chaque round :
    decisions du critere (a) (consensus, confiance, exclus, nouveaux exclus ; rounds de detection et d'exclusion)
    et F1 VAL du modele global egaux (egalite exacte des flottants). La simulation Linux doit avoir les parametres
    et les attaquants du JSON de NB07 v2 et autant de rounds. Retourne (ok, {round: ligne}, motif si NON)."""
    if sim_linux is None:
        return False, {}, "simulation Linux absente (docker/v2_sim_linux.ps1)"
    if sim_linux.get("parametres") != sim["parametres"] or sim_linux["attaquants"] != sim["attaquants"]:
        return False, {}, "simulation Linux calculee avec d'autres parametres ou attaquants que NB07 v2"
    par_round = {h["round"]: h for h in sim_linux["historique"]}
    lignes = {}
    for h in res["historique"]:
        hl = par_round.get(h["round"])
        lignes[h["round"]] = {
            "decisions_identiques_linux": hl is not None and all(h[c] == hl[c] for c in DECISIONS),
            "scores_identiques_linux": hl is not None and h["scores"] == hl["scores"],
            "val_f1_simulation_linux": None if hl is None else hl["val_f1"],
            "val_f1_identique_linux": hl is not None and h["val_f1"] == hl["val_f1"]}
    rounds = all(sim_linux[k] == res[k] for k in ("round_detection", "round_exclusion_par_attaquant",
                                                   "round_exclusion_tous"))
    complet = len(res["historique"]) == len(sim_linux["historique"]) == len(sim["historique"])
    ok = complet and rounds and all(l["decisions_identiques_linux"] and l["val_f1_identique_linux"]
                                    for l in lignes.values())
    motif = None if ok else ("rounds incomplets" if not complet else "rounds de detection / exclusion differents"
                             if not rounds else "decision ou F1 VAL differents (voir fix3_sim_vs_docker.csv)")
    return ok, lignes, motif


def lire_jsonl(chemin):
    return [json.loads(l) for l in chemin.read_text(encoding="utf-8").splitlines()] if chemin.exists() else []


def octets_memoire(texte):
    valeur, unite = re.match(r"([\d.]+)\s*([KMG]?i?B)", texte.strip()).groups()
    return float(valeur) * {"B": 1, "KiB": 2 ** 10, "MiB": 2 ** 20, "GiB": 2 ** 30, "kB": 1e3, "MB": 1e6,
                            "GB": 1e9}[unite] / 2 ** 20


def comparer(scenario):
    run = DOCKER / "output" / f"run_{scenario}"
    sim = json.loads(json_simulation(scenario).read_text(encoding="utf-8"))
    chemin_linux = RUNS_LINUX / json_simulation(scenario).name
    sim_linux = json.loads(chemin_linux.read_text(encoding="utf-8")) if chemin_linux.exists() else None
    res = json.loads((run / "aggregateur" / "resultat.json").read_text(encoding="utf-8"))
    verif = json.loads((run / "verification_onchain.json").read_text(encoding="utf-8"))
    onchain = {x["round"]: x for x in verif["rounds"]}
    a_prime, lignes_linux, motif_linux = critere_a_prime(sim, sim_linux, res)
    lignes = []
    for h_sim, h in zip(sim["historique"], res["historique"]):
        r = h["round"]
        ligne = {"scenario": scenario, "round": r}
        for cle in DECISIONS:
            ligne[f"{cle}_identique"] = h[cle] == h_sim[cle]
        ligne.update({"scores_identiques": h["scores"] == h_sim["scores"],
                      "val_f1_simulation": h_sim["val_f1"], "val_f1_docker": h["val_f1"],
                      "ecart_val_f1": abs(h["val_f1"] - h_sim["val_f1"]),
                      **lignes_linux.get(r, {"decisions_identiques_linux": False, "scores_identiques_linux": False,
                                             "val_f1_simulation_linux": None, "val_f1_identique_linux": False}),
                      "blocs_divergents": "|".join(h["blocs_divergents"]),
                      "controle_onchain_agregateur": not h["controle_onchain"].get("ecarts"),
                      "verification_onchain": onchain.get(r, {}).get("ok", False),
                      "ecarts_onchain": "|".join(onchain.get(r, {}).get("ecarts", [])),
                      "t_round_s": h["t_round_s"], "t_blockchain_s": h["t_blockchain_s"],
                      "phases_acl": phases_acl(run, r, h["actifs"], h["nouveaux_exclus"]),
                      "absents_xmpp": "|".join((h.get("presence") or {}).get("absents", []))})
        lignes.append(ligne)
    complet = len(res["historique"]) == len(sim["historique"])
    rounds_sim = {k: sim[k] for k in ("round_detection", "round_exclusion_par_attaquant", "round_exclusion_tous")}
    rounds_docker = {k: res[k] for k in rounds_sim}
    refus = [x for p in (*NOMS, AGREGATEUR) for x in lire_jsonl(run / dossier_processus(p) / "rejets.jsonl")]
    criteres = {
        "a_decisions_identiques": complet and all(all(l[f"{c}_identique"] for c in DECISIONS) for l in lignes)
        and rounds_sim == rounds_docker,
        "b_ecart_val_f1_max": max((l["ecart_val_f1"] for l in lignes), default=None),
        "a_prime_linux_bit_a_bit": a_prime,
        "c_onchain_et_registres": bool(verif["ok"]) and all(l["controle_onchain_agregateur"] for l in lignes),
        "d_honnetes_exclus": res["n_honnetes_exclus_a_tort"],
    }
    criteres["b_val_f1"] = complet and criteres["b_ecart_val_f1_max"] is not None and \
        criteres["b_ecart_val_f1_max"] <= TOLERANCE_F1
    # (d) : tout message accepte est signe par construction (transport.Canal) ; les refus sont comptes
    criteres["d_securite"] = criteres["d_honnetes_exclus"] == 0
    criteres["e_phases_acl"] = complet and all(l["phases_acl"] for l in lignes)
    resume = {"scenario": scenario, "rounds_docker": len(res["historique"]), "rounds_simulation": len(sim["historique"]),
              "rounds_detection_exclusion": {"simulation": rounds_sim, "docker": rounds_docker},
              "test_f1": {"simulation": sim["test_f1"], "docker": res["test_f1"]},
              "motif_a_prime": motif_linux,
              "simulation_linux": None if sim_linux is None else {
                  "test_f1": sim_linux["test_f1"],
                  # information : ecart Linux / Windows de la simulation elle-meme (aucun critere)
                  "ecart_val_f1_max_vs_nb07": max((abs(a["val_f1"] - b["val_f1"]) for a, b in
                                                   zip(sim_linux["historique"], sim["historique"])), default=None)},
              "messages_refuses": len(refus), "raisons_refus": sorted({x["raison"] for x in refus}),
              "criteres": {k: criteres[k] for k in CRITERES},
              "ecart_val_f1_max": criteres["b_ecart_val_f1_max"], "honnetes_exclus": criteres["d_honnetes_exclus"]}
    return lignes, resume, couts(scenario, run, res)


def couts(scenario, run, res):
    tx = [t for p in (*NOMS, AGREGATEUR) for t in lire_jsonl(run / dossier_processus(p) / "transactions.jsonl")]
    par_type = {}
    for t in tx:
        par_type.setdefault((t["round"], t["type"]), []).append(t)
    lignes_tx = [{"scenario": scenario, "round": r, "type_transaction": ty, "n_transactions": len(ts),
                  "gas_moyen": float(np.mean([t["gas_utilise"] for t in ts])),
                  "gas_total": int(sum(t["gas_utilise"] for t in ts)),
                  "inclusion_moyenne_s": float(np.mean([t["inclusion_s"] for t in ts])),
                  "inclusion_max_s": float(max(t["inclusion_s"] for t in ts)),
                  "octets_calldata_total": int(sum(t["octets_calldata"] for t in ts)),
                  "revert": int(sum(t["statut"] != 1 for t in ts))}
                 for (r, ty), ts in sorted(par_type.items())]
    mesures = {p: json.loads((run / dossier_processus(p) / "mesures.json").read_text(encoding="utf-8"))
               for p in (*NOMS, AGREGATEUR)}
    signatures = [x for m in mesures.values() for x in m["signature_ms"]]
    verifications = [x for m in mesures.values() for x in m["verification_ms"]]
    lignes_rounds = []
    for h in res["historique"]:
        r = h["round"]
        octets = {k: sum(v for m in mesures.values() for c, v in m["octets_emis"].items() if c == f"{k}:{r}")
                  for k in ("update", "vote", "global", "bloc", "ouverture")}
        xmpp = [m.get("xmpp", {}).get(str(r), {}) for m in mesures.values()]
        lignes_rounds.append({"scenario": scenario, "round": r, "t_round_s": h["t_round_s"],
                              "t_blockchain_agregateur_s": h["t_blockchain_s"],
                              "part_blockchain": h["t_blockchain_s"] / h["t_round_s"] if h["t_round_s"] else None,
                              "n_transactions": sum(1 for t in tx if t["round"] == r),
                              "signature_ms_moyenne_run": float(np.mean(signatures)) if signatures else None,
                              "verification_ms_moyenne_run": float(np.mean(verifications)) if verifications else None,
                              **{f"octets_{k}": v for k, v in octets.items()},
                              "messages_xmpp": sum(x.get("messages_xmpp", 0) for x in xmpp),
                              "octets_xmpp": sum(x.get("octets_xmpp", 0) for x in xmpp),
                              "octets_redis": sum(x.get("octets_stockage", 0) for x in xmpp)})
    memoire = {}
    stats = run / "docker_stats.csv"
    if stats.exists():
        with open(stats, encoding="utf-8") as h:
            for ligne in csv.DictReader(h, delimiter=";"):
                mo = octets_memoire(ligne["memoire"].split("/")[0])
                memoire[ligne["conteneur"]] = max(memoire.get(ligne["conteneur"], 0.0), mo)
    lignes_mem = [{"scenario": scenario, "conteneur": c, "memoire_max_mio": round(v, 1)}
                  for c, v in sorted(memoire.items())]
    return lignes_tx, lignes_rounds, lignes_mem


def ecrire_csv(nom, lignes):
    if not lignes:
        return
    with open(assert_inside_v2(METRICS / nom), "w", newline="", encoding="utf-8") as h:
        w = csv.DictWriter(h, fieldnames=list(lignes[0]))
        w.writeheader()
        w.writerows(lignes)


def main():
    toutes, resumes, tx, rounds, mem = [], [], [], [], []
    for scenario in SCENARIOS_FIX3:
        if not (DOCKER / "output" / f"run_{scenario}" / "verification_onchain.json").exists():
            print(f"NON - {scenario} : run ou verification on-chain absents")
            resumes.append({"scenario": scenario, "absent": True})
            continue
        lignes, resume, (l_tx, l_rounds, l_mem) = comparer(scenario)
        toutes += lignes
        resumes.append(resume)
        tx += l_tx
        rounds += l_rounds
        mem += l_mem
        print(f"{scenario} : " + " ; ".join(f"{k} {'OK' if v else 'NON'}" for k, v in resume["criteres"].items())
              + f" (ecart VAL max {resume['ecart_val_f1_max']:.2e}, {resume['messages_refuses']} message(s) refuse(s))")
        if resume["motif_a_prime"]:
            print(f"  (a') NON : {resume['motif_a_prime']}")
    ecrire_csv("fix3_sim_vs_docker.csv", toutes)
    ecrire_csv("fix3_cout_blockchain.csv", tx)
    ecrire_csv("fix3_cout_rounds.csv", rounds)
    ecrire_csv("fix3_memoire_conteneurs.csv", mem)
    global_ok = {c: all(r.get("criteres", {}).get(c, False) for r in resumes) for c in CRITERES}
    (assert_inside_v2(METRICS / "fix3_resume.json")).write_text(json.dumps(
        {"protocole": "docker/PROTOCOLE_FIX3.md", "validateurs_qbft": VALIDATEURS, "f_tolere": F_TOLERE,
         "tolerance_val_f1": TOLERANCE_F1, "criteres": global_ok, "scenarios": resumes}, indent=1), encoding="utf-8")
    print("Resume : " + " ; ".join(f"{k} {'OK' if v else 'NON'}" for k, v in global_ok.items()))


if __name__ == "__main__":
    main()
