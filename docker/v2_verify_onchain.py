"""Verification on-chain d'un scenario Docker v2 (lectures seulement, aucune transaction) et sante de la chaine v2.

  python -B docker/v2_verify_onchain.py --sante                 (validateurs QBFT, production de blocs)
  python -B docker/v2_verify_onchain.py --scenario <scenario>   (apres v2_run_scenario.ps1)

Pour chaque round : phase FINALIZED ; roundGlobalModelHash = hash du global du registre ; roundMerkleRoot = racine
du bloc ; hash du modele de chaque actif ; chaque vote (votant -> candidat) ; decision de consensus ; confiance
reconstruite depuis les evenements TrustUpdated / AgentExcluded du recu de finalizeVoting ; exclusions.
Registres : identiques chez les 5 agents et l'agregateur ; chainage, racine de Merkle et hash de chaque bloc recalcules.
Sortie : docker/output/run_<scenario>/verification_onchain.json (+ resume a l'ecran).
"""
import argparse
import json
import sys
import time
from pathlib import Path

DOCKER = Path(__file__).resolve().parent
sys.path.insert(0, str(DOCKER.parent))
sys.path.insert(0, str(DOCKER))
from config.paths import assert_inside_v2  # noqa: E402
from fl_v2 import protocole as P  # noqa: E402
from fl_v2.identites import AGREGATEUR, NOMS, SERVICE_PAR_NOM, adresses as lire_adresses  # noqa: E402
from fl_v2.securite import json_canonique  # noqa: E402

RPC = "http://localhost:18545"
VALIDATEURS_ATTENDUS = 4


def connecter():
    from web3 import Web3
    from web3.middleware import ExtraDataToPOAMiddleware
    w3 = Web3(Web3.HTTPProvider(RPC, request_kwargs={"timeout": 30}))
    w3.middleware_onion.inject(ExtraDataToPOAMiddleware, layer=0)
    if not w3.is_connected():
        raise SystemExit(f"chaine v2 injoignable sur {RPC}")
    return w3


def sante(attente_s=120):
    w3 = connecter()
    debut = w3.eth.block_number
    limite = time.time() + attente_s
    while w3.eth.block_number < debut + 2:
        if time.time() > limite:
            raise SystemExit("la chaine v2 ne produit pas de blocs")
        time.sleep(2)
    validateurs = w3.provider.make_request("qbft_getValidatorsByBlockNumber", ["latest"])["result"]
    n = len(validateurs)
    print(f"OK - chaine v2 : chain id {w3.eth.chain_id}, bloc {w3.eth.block_number}, {n} validateurs QBFT "
          f"(f tolere = {(n - 1) // 3}, n >= 3f + 1)")
    if n != VALIDATEURS_ATTENDUS:
        raise SystemExit(f"{n} validateurs au lieu de {VALIDATEURS_ATTENDUS}")


def evenements(contrat, recu, nom):
    """Evenements `nom` d'un recu : journaux emis par le contrat et dont le topic 0 est la signature de l'evenement,
    decodes strictement (process_log leve une erreur si un journal de cette signature ne se decode pas). Les autres
    evenements du meme recu (ConsensusResult, VotingFinalized...) sont ignores sans avertissement MismatchedABI."""
    from eth_utils import event_abi_to_log_topic
    ev = getattr(contrat.events, nom)()
    topic = event_abi_to_log_topic(ev.abi)
    return [ev.process_log(log) for log in recu["logs"]
            if log["address"].lower() == contrat.address.lower() and log["topics"] and bytes(log["topics"][0]) == topic]


def dossier_processus(nom):
    """Dossier de sortie d'un processus dans docker/output/run_<scenario>/ (docker-compose-fix3.yml)."""
    return "aggregateur" if nom == AGREGATEUR else SERVICE_PAR_NOM[nom]


def verifier_registres(registres):
    """Registres identiques et integres (chainage, Merkle, hash de bloc recalcules)."""
    canon = {n: json_canonique(r) for n, r in registres.items()}
    identiques = len(set(canon.values())) == 1
    integres, precedent = True, P.GENESE
    for bloc in registres[AGREGATEUR]:
        recalcule = P.construire_bloc(bloc["contenu"], precedent)
        integres &= bloc["precedent"] == precedent and recalcule["racine_merkle"] == bloc["racine_merkle"] \
            and recalcule["hash_bloc"] == bloc["hash_bloc"]
        precedent = bloc["hash_bloc"]
    return identiques, integres


def verifier_scenario(scenario, run=None, w3=None, adresses=None):
    """run, w3, adresses : injection pour le test d'integration (EVM local) ; sinon dossier, RPC et adresses v2."""
    run = Path(run) if run else DOCKER / "output" / f"run_{scenario}"
    deploiement = json.loads((run / "contract_deployed.json").read_text(encoding="utf-8"))
    adresses = adresses or lire_adresses(DOCKER / "besu" / "network_config.json")
    registres = {n: json.loads((run / dossier_processus(n) / "registre.json").read_text(encoding="utf-8"))
                 for n in (*NOMS, AGREGATEUR)}
    tx_agg = [json.loads(l) for l in (run / "aggregateur" / "transactions.jsonl").read_text(encoding="utf-8")
              .splitlines()]
    finalisations = {t["round"]: t["tx_hash"] for t in tx_agg if t["type"] == "finalizeVoting"}
    w3 = w3 or connecter()
    contrat = w3.eth.contract(address=deploiement["contract_address"], abi=deploiement["abi"])
    f = contrat.functions
    confiance = {a: 1000 for a in NOMS}
    par_adresse = {adresses[a].lower(): a for a in NOMS}
    rounds = []
    for bloc in registres[AGREGATEUR]:
        r, c = bloc["index"], bloc["contenu"]
        ecarts = []
        if f.getRoundPhase(r).call() != 5:
            ecarts.append("phase != FINALIZED")
        if bytes(f.roundGlobalModelHash(r).call()).hex() != c["global_hash"]:
            ecarts.append("hash du global")
        if bytes(f.roundMerkleRoot(r).call()).hex() != bloc["racine_merkle"]:
            ecarts.append("racine de Merkle")
        for a in c["actifs"]:
            if bytes(f.getModelHash(r, adresses[a]).call()).hex() != c["updates"][a]:
                ecarts.append(f"hash du modele de {a}")
            if f.getRoundDecision(r, adresses[a]).call() != P.CODES_DECISION[c["consensus"][a]]:
                ecarts.append(f"decision {a}")
        for v, votes in c["votes"].items():
            for cand, d in votes.items():
                if f.getVote(r, adresses[v], adresses[cand]).call() != P.CODES_VOTE[d]:
                    ecarts.append(f"vote {v}->{cand}")
        recu = w3.eth.get_transaction_receipt(finalisations[r])
        exclus_onchain = []
        for ev in evenements(contrat, recu, "TrustUpdated"):
            confiance[par_adresse[ev["args"]["agent"].lower()]] = ev["args"]["newTrust"]
        for ev in evenements(contrat, recu, "AgentExcluded"):
            exclus_onchain.append(par_adresse[ev["args"]["agent"].lower()])
        for a in NOMS:
            if abs(confiance[a] / 1000.0 - c["confiance"][a]) > 1e-9:
                ecarts.append(f"confiance {a}")
        if sorted(exclus_onchain, key=NOMS.index) != c["nouveaux_exclus"]:
            ecarts.append("exclusions")
        rounds.append({"round": r, "ok": not ecarts, "ecarts": ecarts,
                       "confiance_onchain": {a: confiance[a] for a in NOMS}, "exclus_onchain": exclus_onchain})
    identiques, integres = verifier_registres(registres)
    resultat = {"scenario": scenario, "contrat": deploiement["contract_address"], "rounds": rounds,
                "registres_identiques": identiques, "registres_integres": integres,
                "ok": all(x["ok"] for x in rounds) and identiques and integres and len(rounds) > 0}
    (assert_inside_v2(run / "verification_onchain.json")).write_text(json.dumps(resultat, indent=1), encoding="utf-8")
    print(f"{'OK' if resultat['ok'] else 'NON'} - {scenario} : {sum(x['ok'] for x in rounds)}/{len(rounds)} rounds "
          f"conformes on-chain ; registres identiques={identiques}, integres={integres}")
    for x in rounds:
        if x["ecarts"]:
            print(f"  R{x['round']} : {x['ecarts']}")
    return resultat


if __name__ == "__main__":
    args = argparse.ArgumentParser()
    args.add_argument("--sante", action="store_true")
    args.add_argument("--scenario")
    args.add_argument("--run", help="dossier du run (defaut docker/output/run_<scenario>, ex. run de fumee)")
    a = args.parse_args()
    if a.sante:
        sante()
    if a.scenario:
        verifier_scenario(a.scenario, run=a.run)
