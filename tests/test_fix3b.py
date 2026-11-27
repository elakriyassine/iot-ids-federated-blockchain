"""Tests : systeme multi-agents SPADE / XMPP (FIPA-ACL) du runtime v2.

Lancement (env_v2) : python -B -m unittest tests.test_fix3b -v
Integration multi-agents (6 processus SPADE + serveur XMPP pyjabber local en TLS verifie, 2 rounds de
2att_collusion_r1, environ 2 min) : FIX3B_SMA=1 python -B -m unittest tests.test_fix3b.IntegrationSMA -v
"""
import json
import os
import shutil
import socket
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path

import torch

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "docker"))

from eth_account import Account  # noqa: E402

from fl_v2 import pki  # noqa: E402
from fl_v2.canal_xmpp import ACL, ONTOLOGIE, CanalXMPP  # noqa: E402
from fl_v2.identites import AGREGATEUR, NOMS, SERVICE_PAR_NOM  # noqa: E402
from fl_v2.securite import Signataire, json_canonique, serialiser  # noqa: E402
from fl_v2.transport import MemoireRedis  # noqa: E402

SHARED = ROOT / "docker" / "shared_v2"
PY = sys.executable


def comptes():
    cles = {n: Account.create() for n in (*NOMS, AGREGATEUR)}
    return {n: c.key.hex() for n, c in cles.items()}, {n: c.address for n, c in cles.items()}


def jids_test(domaine="localhost"):
    j = {n: f"{SERVICE_PAR_NOM[n]}@{domaine}" for n in NOMS}
    j[AGREGATEUR] = f"aggregator@{domaine}"
    return j


class CanalACL(unittest.TestCase):
    """Canal FIPA-ACL hors reseau : routeur en memoire qui livre les messages ACL avec le JID de l'expediteur."""

    def setUp(self):
        self.cles, self.adresses = comptes()
        self.stockage, self.rejets, self.jids = MemoireRedis(), [], jids_test()
        self.canaux = {}
        for n in (*NOMS, AGREGATEUR):
            c = CanalXMPP(self.stockage, "t", Signataire(self.cles[n]), n, self.adresses, self.jids, self.rejets.append,
                          attente_s=0.01)
            c.envoyer = self.routeur(n)
            self.canaux[n] = c

    def routeur(self, emetteur):
        par_jid = {j: n for n, j in jids_test().items()}

        def envoyer(messages):
            for to, corps, performative, protocole, thread in messages:
                self.canaux[par_jid[to]].deposer(corps, self.jids[emetteur] + "/res", performative, protocole,
                                                 thread, ONTOLOGIE)
        return envoyer

    def test_message_valide_et_blob_par_hash(self):
        blob = serialiser({"w": torch.ones(3)})
        entete = self.canaux["ESP32"].publier("update", 1, {"model_hash": "h"}, blob)
        self.assertEqual(entete["cle_redis"], f"fix3:t:blob:{entete['blob_sha256']}")
        recus = self.canaux[AGREGATEUR].attendre("update", 1, ["ESP32"], 1)
        self.assertEqual(recus["ESP32"][1], blob)
        self.assertIn("ESP32", self.canaux["ESP32"].attendre("update", 1, ["ESP32"], 1))   # copie locale
        self.assertEqual(self.rejets, [])
        self.assertEqual(self.canaux["ESP32"].compteurs[1]["messages_xmpp"], 5)

    def test_journal_acl_donne_la_duree_de_la_verification(self):
        lignes = []
        self.canaux[AGREGATEUR].journal_acl = lignes.append
        self.canaux["ESP32"].publier("update", 1, {"model_hash": "h"}, serialiser({"w": torch.ones(3)}))
        self.canaux[AGREGATEUR].attendre("update", 1, ["ESP32"], 1)
        acceptes = [x for x in lignes if x["sens"] == "accepte"]
        self.assertEqual(len(acceptes), 1)
        self.assertEqual(acceptes[0]["verif_ms"], round(self.canaux[AGREGATEUR].durees_verif_ms[-1], 1))

    def deposer_brut(self, dest, corps, expediteur_nom, performative="inform", protocole="fl-vote", thread="1",
                     ontologie=ONTOLOGIE):
        self.canaux[dest].deposer(corps, self.jids[expediteur_nom], performative, protocole, thread, ontologie)

    def corps_signe(self, nom, type_, round_, contenu, cle=None):
        entete = dict(contenu, run="t", type=type_, round=round_, emetteur=nom)
        return json_canonique({"entete": entete, "signature": Signataire(cle or self.cles[nom]).signer(entete)})

    def attendre_echec(self, type_, round_, emetteurs):
        with self.assertRaises(TimeoutError):
            self.canaux[AGREGATEUR].attendre(type_, round_, emetteurs, 0.2)
        return [r["raison"] for r in self.rejets]

    def test_expediteur_xmpp_different(self):
        self.deposer_brut(AGREGATEUR, self.corps_signe("ESP32", "vote", 1, {"votes": {}}), "RPi_3")
        self.assertEqual(self.attendre_echec("vote", 1, ["ESP32"]), ["expediteur XMPP different de l'emetteur signe"])

    def test_metadonnees_fipa_non_conformes(self):
        corps = self.corps_signe("ESP32", "vote", 1, {"votes": {}})
        self.deposer_brut(AGREGATEUR, corps, "ESP32", performative="request")               # mauvaise performative
        self.deposer_brut(AGREGATEUR, corps, "ESP32", ontologie="autre")                     # mauvaise ontologie
        self.assertEqual(self.attendre_echec("vote", 1, ["ESP32"]), ["metadonnees FIPA non conformes"] * 2)

    def test_signature_invalide(self):
        corps = self.corps_signe("ESP32", "vote", 1, {"votes": {}}, cle=Account.create().key.hex())
        self.deposer_brut(AGREGATEUR, corps, "ESP32")
        self.assertEqual(self.attendre_echec("vote", 1, ["ESP32"]), ["signature absente ou invalide"])

    def test_rejeu_d_un_autre_round(self):
        corps = self.corps_signe("ESP32", "vote", 1, {"votes": {}})
        self.deposer_brut(AGREGATEUR, corps, "ESP32", thread="2")                            # message R1 rejoue en R2
        self.assertEqual(self.attendre_echec("vote", 2, ["ESP32"]), ["run, type ou round different (rejeu)"])

    def test_expediteur_exclu(self):
        self.deposer_brut(AGREGATEUR, self.corps_signe("Gateway", "vote", 3, {"votes": {}}), "Gateway", thread="3")
        self.assertEqual(self.attendre_echec("vote", 3, ["ESP32"]), ["emetteur non attendu"])

    def test_blob_redis_altere(self):
        blob = serialiser({"w": torch.ones(3)})
        entete = self.canaux["ESP32"].publier("update", 1, {"model_hash": "h"}, blob)
        self.stockage.set(entete["cle_redis"], serialiser({"w": torch.zeros(3)}))           # blob remplace sur Redis
        self.assertEqual(self.attendre_echec("update", 1, ["ESP32"]), ["blob absent ou altere"])

    def test_correspondance_acl(self):
        self.assertEqual(ACL["ouverture"], ("request", "fl-round"))
        self.assertEqual({p for _, p in ACL.values()},
                         {"fl-round", "fl-update", "fl-vote", "fl-global", "fl-block", "fl-exclusion"})


# ------------------------------------------------------------------------------------- serveur XMPP local
def port_libre():
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def arreter_arbre(proc):
    """Arrete un processus et ses enfants (pyjabber lance des processus multiprocessing)."""
    import psutil
    try:
        parent = psutil.Process(proc.pid)
        for enfant in parent.children(recursive=True):
            enfant.kill()
        parent.kill()
    except psutil.NoSuchProcess:
        pass


def lancer_serveur_xmpp(dossier_pki, port, journal):
    """pyjabber (serveur XMPP Python installe avec SPADE) en TLS avec le certificat signe par l'AC de test."""
    code = ("import asyncio\nfrom pyjabber.server import Server\nfrom pyjabber.server_parameters import Parameters\n"
            f"p = Parameters(host='localhost', client_port={port}, server_port=0, database_in_memory=True, "
            f"cert_path=r'{dossier_pki}', message_persistence=True)\nasyncio.run(Server(p).run_server())\n")
    proc = subprocess.Popen([PY, "-B", "-c", code], stdout=journal, stderr=subprocess.STDOUT)
    limite = time.time() + 30
    while time.time() < limite:
        try:
            with socket.create_connection(("127.0.0.1", port), timeout=1):
                return proc
        except OSError:
            time.sleep(0.5)
    proc.kill()
    raise RuntimeError("serveur XMPP local non demarre")


INTRUS = r'''
import asyncio, json, os, sys
sys.path.insert(0, os.environ["RACINE_DOCKER"])
import spade
from spade.agent import Agent
from spade.behaviour import OneShotBehaviour
from spade.message import Message
from eth_account import Account
from fl_v2.securite import Signataire, json_canonique

class Intrus(Agent):
    async def _async_connect(self):
        self.client.ssl_context.load_verify_locations(cafile=os.environ["XMPP_CA"])
        await super()._async_connect()
    class B(OneShotBehaviour):
        async def run(self):
            entete = {"run": os.environ["RUN_ID"], "type": "update", "round": 1, "emetteur": "ESP32", "model_hash": "0" * 64}
            corps = json_canonique({"entete": entete, "signature": Signataire(Account.create().key.hex()).signer(entete)})
            for to in ("aggregator@localhost", "rpi3@localhost"):
                m = Message(to=to, body=corps, thread="1")
                for k, v in (("performative", "inform"), ("protocol", "fl-update"), ("ontology", "pfe-fl-v2")):
                    m.set_metadata(k, v)
                await self.send(m)
    async def setup(self):
        self.add_behaviour(self.B())

async def main():
    a = Intrus("intrus@localhost", "intrus-test", port=int(os.environ["XMPP_PORT"]), verify_security=True)
    await a.start(auto_register=True)
    await asyncio.sleep(5)
    await a.stop()
spade.run(main())
'''


class Presence(unittest.TestCase):
    """Detection de presence de l'agent agregateur (fl_v2/sma.py), sans reseau : stanzas simules."""

    def agent(self):
        from types import SimpleNamespace
        from slixmpp import JID
        from fl_v2.sma import AgentSMA
        journal = []
        stub = SimpleNamespace(jid=JID("aggregator@prosody"), avec_presence=True, disponibles={},
                               canal=SimpleNamespace(jids=jids_test("prosody")),
                               processus=SimpleNamespace(log=journal.append),
                               presence=SimpleNamespace(get_contact=lambda jid: (_ for _ in ()).throw(KeyError(jid))))
        return AgentSMA, stub, journal

    def stanza(self, de, type_):
        from slixmpp import JID
        return {"from": JID(de), "type": type_}

    def test_presence_directe_sans_roster(self):
        AgentSMA, a, journal = self.agent()
        for n, jid in jids_test("prosody").items():
            if n != AGREGATEUR:
                AgentSMA._presence_recue(a, self.stanza(jid + "/res", "chat"))        # show=chat, comme SPADE
        AgentSMA._presence_recue(a, self.stanza("esp32@prosody/res", "subscribe"))    # ignore
        self.assertEqual(AgentSMA.presents(a), list(NOMS))                             # contacts absents du roster
        self.assertEqual(len(journal), 5)
        AgentSMA._presence_recue(a, self.stanza("gateway@prosody/res", "unavailable"))
        self.assertEqual(AgentSMA.presents(a), [n for n in NOMS if n != "Gateway"])

    def test_presence_obligatoire(self):
        AgentSMA, a, journal = self.agent()
        a.presents = lambda: ["ESP32"]
        os.environ.update(PRESENCE_S="0.2", PRESENCE_OBLIGATOIRE="1")
        try:
            with self.assertRaises(RuntimeError):
                AgentSMA.attendre_presence(a, 2)
            os.environ["PRESENCE_OBLIGATOIRE"] = "0"
            self.assertEqual(AgentSMA.attendre_presence(a, 2)["absents"], [n for n in NOMS if n != "ESP32"])
        finally:
            for k in ("PRESENCE_S", "PRESENCE_OBLIGATOIRE"):
                os.environ.pop(k, None)

    def test_controle_run(self):
        """docker/v2_controle_presence.py (controle de v2_run_scenario.ps1) sur un journal au format du 2e run de
        fumee : indisponibles avant la connexion, disponibles au R1, rien de neuf au R2, deconnexions en fin de run."""
        from v2_controle_presence import controler
        jid = {n: f"{SERVICE_PAR_NOM[n]}@prosody" for n in NOMS}
        debut = [f"[12:25:29] aggregateur | presence XMPP : {jid[n]} indisponible (unavailable)" for n in NOMS]
        dispo = {n: f"[12:25:30] aggregateur | presence XMPP : {jid[n]} disponible (chat)" for n in NOMS}
        r2 = ["[12:30:12] aggregateur | R02 etat OUVERTURE_ROUND", "[12:30:20] aggregateur | R02 etat COLLECTE"]
        fin = [f"[12:34:22] aggregateur | presence XMPP : {jid[n]} indisponible (unavailable)" for n in NOMS]
        historique = [{"round": r, "presence": {"presents": list(NOMS), "absents": [], "attente_s": 0.0}}
                      for r in (1, 2)]

        def ecarts(lignes, hist=historique):
            (ROOT / ".tmp_tests").mkdir(exist_ok=True)
            d = Path(tempfile.mkdtemp(dir=ROOT / ".tmp_tests"))
            try:
                (d / "journal.log").write_text("".join(l + "\n" for l in lignes), encoding="utf-8")
                (d / "historique.json").write_text(json.dumps(hist), encoding="utf-8")
                return controler(d)
            finally:
                shutil.rmtree(d, ignore_errors=True)

        r1 = ["[12:25:29] aggregateur | R01 etat OUVERTURE_ROUND", *debut, *dispo.values(),
              "[12:25:48] aggregateur | R01 etat COLLECTE"]
        self.assertEqual(ecarts(r1 + r2 + fin), [])
        sans_esp32 = [l for l in r1 if l != dispo["ESP32"]]
        self.assertEqual(len(ecarts(sans_esp32 + r2 + fin)), 2)                         # R1 et R2
        parti = r1 + [fin[2]] + r2
        self.assertIn("RPi_3", " ".join(ecarts(parti)))                                  # RPi_3 parti avant R2
        absents = r1 + ["[12:30:19] aggregateur | R02 presence XMPP : absents ['Gateway'] apres 300 s"] + r2
        self.assertTrue(ecarts(absents))
        hist_absent = [historique[0], {"round": 2, "presence": {"presents": list(NOMS[:4]), "absents": ["Gateway"]}}]
        self.assertTrue(ecarts(r1 + r2, hist_absent))
        self.assertTrue(ecarts(r1))                                                     # R2 jamais ouvert
        self.assertIn("v2_controle_presence.py", (ROOT / "docker" / "v2_run_scenario.ps1").read_text(encoding="utf-8"))


class TLSVerifie(unittest.TestCase):
    """Le client SPADE refuse un serveur dont le certificat n'est pas signe par l'autorite configuree."""

    @unittest.skipUnless(os.environ.get("FIX3B_SMA") == "1", "serveur XMPP local : FIX3B_SMA=1")
    def test_autorite_inconnue_refusee(self):
        (ROOT / ".tmp_tests").mkdir(exist_ok=True)
        d = Path(tempfile.mkdtemp(dir=ROOT / ".tmp_tests"))
        try:
            pki.generer(d / "serveur", "localhost")
            autre_ca = pki.generer(d / "autre", "localhost")         # AC differente de celle du serveur
            port = port_libre()
            with open(d / "serveur.log", "w") as journal:
                serveur = lancer_serveur_xmpp(d / "serveur", port, journal)
                try:
                    code = ("import asyncio, sys\nimport spade\nfrom spade.agent import Agent\n"
                            "class A(Agent):\n    async def _async_connect(self):\n"
                            f"        self.client.ssl_context.load_verify_locations(cafile=r'{autre_ca}')\n"
                            "        await super()._async_connect()\n"
                            "async def main():\n"
                            f"    a = A('x@localhost', 'x', port={port}, verify_security=True)\n"
                            "    try:\n        await asyncio.wait_for(a.start(auto_register=True), 20)\n"
                            "        print('CONNECTE', a.client.is_connected())\n"
                            "    except Exception as e:\n        print('REFUS', type(e).__name__)\n"
                            "spade.run(main())\n")
                    sortie = subprocess.run([PY, "-B", "-c", code], capture_output=True, text=True, timeout=60).stdout
                finally:
                    arreter_arbre(serveur)
            self.assertNotIn("CONNECTE True", sortie)
        finally:
            shutil.rmtree(d, ignore_errors=True)


@unittest.skipUnless(os.environ.get("FIX3B_SMA") == "1" and (SHARED / "manifeste.json").exists(),
                     "integration SMA : FIX3B_SMA=1 et docker/shared_v2 (v2_prepare_data.py)")
class IntegrationSMA(unittest.TestCase):
    """6 agents SPADE en processus separes (comme les conteneurs), serveur XMPP local en TLS verifie, stockage de
    blobs partage sur fichiers, sans chaine : 2 rounds de 2att_collusion_r1 (graine 42) identiques a la simulation ;
    phases coordonnees par messages ACL valides ; message ACL d'un intrus refuse."""
    SCENARIO, N_ROUNDS = "2att_collusion_r1", 2

    def test_deux_rounds_multi_agents(self):
        from v2_compare_sim import phases_acl
        from v2_verify_onchain import dossier_processus, verifier_registres
        (ROOT / ".tmp_tests").mkdir(exist_ok=True)
        d = Path(tempfile.mkdtemp(dir=ROOT / ".tmp_tests"))
        processus, serveur = {}, None
        try:
            ca = pki.generer(d / "pki", "localhost")
            port = port_libre()
            journal_serveur = open(d / "serveur.log", "w")
            serveur = lancer_serveur_xmpp(d / "pki", port, journal_serveur)
            cles, adresses = comptes()
            (d / "cles").mkdir()
            for n, c in cles.items():
                (d / "cles" / f"{n}.key").write_text(c, encoding="ascii")
            reseau = {"fl_agents": [{"name": SERVICE_PAR_NOM[n], "address": adresses[n]} for n in NOMS],
                      "aggregator": {"address": adresses[AGREGATEUR]}}
            (d / "reseau.json").write_text(json.dumps(reseau), encoding="utf-8")
            commun = {**os.environ, "RUN_ID": "sma-test", "SCENARIO": self.SCENARIO, "DONNEES": str(SHARED),
                      "STOCKAGE": f"fichiers:{d / 'stockage'}", "CHAINE_ACTIVE": "false", "TORCH_THREADS": "4",
                      "N_ROUNDS_MAX": str(self.N_ROUNDS), "XMPP_DOMAINE": "localhost", "XMPP_PORT": str(port),
                      "XMPP_CA": str(ca), "XMPP_INSCRIPTION": "1", "PRESENCE_S": "120", "PRESENCE_OBLIGATOIRE": "1", "DELAI_S": "600",
                      "RESEAU": str(d / "reseau.json"), "PYTHONPATH": f"{ROOT}{os.pathsep}{ROOT / 'docker'}",
                      "RACINE_DOCKER": str(ROOT / "docker")}
            for n in (*NOMS, AGREGATEUR):
                env = dict(commun, ROLE="aggregateur" if n == AGREGATEUR else "agent",
                           AGENT=SERVICE_PAR_NOM.get(n, ""), XMPP_PASSWORD=f"test-{n}",
                           CLE=str(d / "cles" / f"{n}.key"), SORTIE=str(d / dossier_processus(n)))
                journal = open(d / f"{n}.stdout", "w")
                processus[n] = (subprocess.Popen([PY, "-B", "-m", "fl_v2.sma"], cwd=ROOT / "docker", env=env,
                                                 stdout=journal, stderr=subprocess.STDOUT), journal)
                time.sleep(2 if n != NOMS[-1] else 4)                # connexions echelonnees, agregateur en dernier
            import psutil
            import threading
            memoire, arret = {n: 0 for n in processus}, threading.Event()

            def relever():                               # memoire maximale (RSS, Mo) de chaque processus agent
                while not arret.is_set():
                    for n, (p, _) in processus.items():
                        try:                         # lanceur du venv + interpreteur reel (processus enfant)
                            pr = psutil.Process(p.pid)
                            rss = sum(x.memory_info().rss for x in [pr, *pr.children(recursive=True)])
                            memoire[n] = max(memoire[n], rss / 2 ** 20)
                        except psutil.NoSuchProcess:
                            pass
                    time.sleep(0.5)
            threading.Thread(target=relever, daemon=True).start()
            limite = time.time() + 120                   # l'intrus attend que l'agregateur soit connecte et a l'ecoute
            while "connecte (TLS verifie)" not in (d / "aggregateur.stdout").read_text(errors="ignore") \
                    and time.time() < limite:
                time.sleep(0.5)
            time.sleep(1)
            intrus = subprocess.run([PY, "-B", "-c", INTRUS], env=commun, capture_output=True, text=True, timeout=120)
            codes = {n: p.wait(timeout=900) for n, (p, _) in processus.items()}
            arret.set()
            (d.parent / "fix3b_memoire_sma.json").write_text(json.dumps({n: round(v, 1) for n, v in memoire.items()}),
                                                              encoding="utf-8")
            self.assertEqual(codes, {n: 0 for n in codes}, f"codes de sortie {codes} ; intrus : {intrus.stderr[-500:]}")
            res = json.loads((d / "aggregateur" / "resultat.json").read_text(encoding="utf-8"))
            sim = json.loads((ROOT / f"results/byzantin_v2/runs/{self.SCENARIO}__Vote_Confiance_v2__s42.json")
                             .read_text(encoding="utf-8"))
            for h, s in zip(res["historique"], sim["historique"][:self.N_ROUNDS], strict=True):
                for cle in ("actifs", "malveillants", "consensus", "confiance", "exclus", "nouveaux_exclus",
                            "scores", "f1_propres", "val_f1"):
                    self.assertEqual(h[cle], s[cle], f"R{h['round']} {cle}")
                self.assertEqual(h["blocs_divergents"], [])
                self.assertEqual(h["presence"]["absents"], [])
            journal_agg = (d / "aggregateur" / "journal.log").read_text(encoding="utf-8")
            from v2_controle_presence import controler
            self.assertEqual(controler(d / "aggregateur"), [])          # controle de v2_run_scenario.ps1
            for n in NOMS:                                # presence vue par l'ecoute directe des stanzas
                self.assertIn(f"presence XMPP : {jids_test()[n]} disponible", journal_agg)
                self.assertTrue(phases_acl(d, h["round"], h["actifs"], h["nouveaux_exclus"]), f"R{h['round']} ACL")
            registres = {n: json.loads((d / dossier_processus(n) / "registre.json").read_text(encoding="utf-8"))
                         for n in (*NOMS, AGREGATEUR)}
            self.assertEqual(len({json_canonique(r) for r in registres.values()}), 1)
            self.assertEqual(verifier_registres(registres), (True, True))
            rejets = {n: [json.loads(l) for l in (d / dossier_processus(n) / "rejets.jsonl").read_text(encoding="utf-8")
                          .splitlines()] if (d / dossier_processus(n) / "rejets.jsonl").exists() else []
                      for n in (*NOMS, AGREGATEUR)}
            self.assertTrue(rejets[AGREGATEUR] and rejets["RPi_3"])          # destinataires de l'intrus
            tous = [r for liste in rejets.values() for r in liste]
            # aucun message legitime refuse : tous les refus, dans les 6 processus, sont ceux de l'intrus
            self.assertTrue(all((r["raison"], r["type"], r["round"], r["emetteur_annonce"]) ==
                                ("expediteur XMPP different de l'emetteur signe", "update", 1, "ESP32") for r in tous),
                            tous)
            rejets = tous
            mesures = json.loads((d / "aggregateur" / "mesures.json").read_text(encoding="utf-8"))
            self.assertGreater(mesures["xmpp"]["1"]["messages_xmpp"], 0)
            print(f"\nSMA : VAL R1-R2 = {[round(h['val_f1'], 4) for h in res['historique']]} ; "
                  f"{len(rejets)} refus de l'intrus ; messages XMPP agregateur R1 = {mesures['xmpp']['1']} ; "
                  f"memoire max (Mo) = { {n: round(v) for n, v in memoire.items()} }")
        finally:
            for p, journal in processus.values():
                if p.poll() is None:
                    p.kill()
                journal.close()
            if serveur:
                arreter_arbre(serveur)
                journal_serveur.close()
            if os.environ.get("FIX3B_GARDER") != "1":
                shutil.rmtree(d, ignore_errors=True)
            else:
                print(f"sorties conservees : {d}")
