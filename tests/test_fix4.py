"""Tests : modele de demonstration, XAI d'instance, table MITRE unique, rapports ancres, ordre du bruit.

Lancement depuis la racine (env_v2) : python -B -m unittest tests.test_fix4 -v      (~1 min, sans LLM)
Generation LLM reelle (env_llm, 1 rapport court, ~40 s) : FIX4_LLM=1 python -B -m unittest tests.test_fix4.LLM -v
"""
import json
import os
import pickle
import re
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

import numpy as np
import torch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "docker"))

from src_fl import attaques, mitre, modele_demo, rapports, simulation, xai  # noqa: E402
from src_fl.modele import MSCNN_BiLSTM_Attention  # noqa: E402

TMP = ROOT / ".tmp_tests"
ENV_LLM = Path(r"C:\PFE_IOT\env_llm\Scripts\python.exe")


def classes_label_encoder():
    with open(ROOT / "models" / "label_encoder.pkl", "rb") as h:
        return [str(c) for c in pickle.load(h).classes_]


def dossier_tmp():
    TMP.mkdir(exist_ok=True)
    return Path(tempfile.mkdtemp(dir=TMP))


# ------------------------------------------------------------------------------------------------------ MITRE
class TableMitre(unittest.TestCase):

    def test_toutes_les_classes_et_formats(self):
        t = mitre.charger()
        self.assertEqual(sorted(t["classes"]), sorted(classes_label_encoder()))
        self.assertIn("v19.2", t["version_attack"])
        self.assertIn("jamais une attribution", t["usage"].lower())
        for c, e in t["classes"].items():
            if e["technique_id"] is None:
                self.assertEqual(mitre.technique(c), (None, "non associé"))
                self.assertEqual((e["tactiques"], e["url"], e["niveau"]), ([], None, None))
            else:
                self.assertRegex(e["technique_id"], r"^T\d{4}(\.\d{3})?$")
                self.assertTrue(set(e["tactiques"]) <= set(mitre.TACTIQUES), c)
                self.assertTrue(e["url"].startswith("https://attack.mitre.org/techniques/T"), c)
                self.assertIn(e["niveau"], mitre.NIVEAUX)
            self.assertTrue(e["justification"] and e["description_ciciot2023"], c)

    def test_aucune_technique_par_defaut(self):
        self.assertIsNone(mitre.entree("__CLASSE_INCONNUE__"))
        with self.assertRaises(KeyError):
            mitre.technique("__CLASSE_INCONNUE__")
        self.assertEqual(mitre.technique("DDoS-SYN_FLOOD"), mitre.technique("DDOS-SYN_FLOOD"))   # variantes de casse
        self.assertIsNone(mitre.tactiques_de("T0883"))                                         # jamais devinee
        self.assertNotIn("T1105", mitre.ids_table())
        self.assertNotIn("T0883", mitre.ids_table())

    def test_validation_refuse_une_table_incoherente(self):
        d = dossier_tmp()
        try:
            t = json.loads(mitre.CHEMIN.read_text(encoding="utf-8"))
            t["classes"]["XSS"]["technique_id"] = "T18"
            (d / "m.json").write_text(json.dumps(t), encoding="utf-8")
            with self.assertRaises(ValueError):
                mitre.charger(str(d / "m.json"))
        finally:
            shutil.rmtree(d, ignore_errors=True)

    def test_controle_ids(self):
        tid = mitre.technique("DDOS-SYN_FLOOD")[0]
        self.assertTrue(mitre.controler_ids(f"context {tid}", "DDOS-SYN_FLOOD")["conforme"])
        self.assertFalse(mitre.controler_ids(f"{tid} and T1105", "DDOS-SYN_FLOOD")["conforme"])      # hors table
        self.assertFalse(mitre.controler_ids("T1189", "DDOS-SYN_FLOOD")["conforme"])                # autre classe
        self.assertFalse(mitre.controler_ids("no technique", "DDOS-SYN_FLOOD")["conforme"])         # absente
        self.assertTrue(mitre.controler_ids("not associated", "BACKDOOR_MALWARE")["conforme"])
        self.assertFalse(mitre.controler_ids("T1105", "BACKDOOR_MALWARE")["conforme"])

    def test_note_id_historique(self):
        self.assertIsNone(mitre.note_id_enregistre("XSS", mitre.technique("XSS")[0]))
        note = mitre.note_id_enregistre("MIRAI-UDPPLAIN", "T0883")
        self.assertIn("Internet Accessible Device", note)
        self.assertIn(mitre.technique("MIRAI-UDPPLAIN")[0], note)

    def test_source_unique(self):
        """Aucune autre table : aucune ligne de code, notebook (source) ou JSON n'associe une classe CICIoT2023 a un
        ID ATT&CK, ni un ID a une tactique, hors config/mitre_mapping.json et les artefacts historiques declares
        (docs/PROTOCOLE_FIX4.md § 3)."""
        classes = classes_label_encoder()
        motif = re.compile("|".join("[-_]".join(re.escape(x) for x in re.split(r"[-_]", c)) for c in classes), re.I)
        ident = re.compile(r"\bT\d{4}(?:\.\d{3})?\b")
        tact = re.compile(r"['\"]T\d{4}(?:\.\d{3})?['\"]\s*:\s*['\"](" + "|".join(mitre.TACTIQUES) + ")['\"]")
        exclus_dirs = {".git", "legacy", "audit_v2", "results", "output", "__pycache__", ".tmp_tests", "data",
                       "explication", ".ipynb_checkpoints", "shared", "shared_v2"}
        historiques = {"config/mitre_mapping.json", "models/08b_colab_results_v2.json",
                       "notebooks/08b_finetune_colab_v2.ipynb",
                       "tests/test_fix4.py"}        # ce fichier : cas negatifs volontaires (ID faux pour une classe)
        trouves = []
        for p in ROOT.rglob("*"):
            rel = p.relative_to(ROOT).as_posix()
            if not p.is_file() or set(p.relative_to(ROOT).parts) & exclus_dirs or rel in historiques:
                continue
            if p.suffix not in (".py", ".ipynb", ".json", ".js", ".html", ".yml", ".yaml", ".ps1"):
                continue
            texte = p.read_text(encoding="utf-8", errors="ignore")
            if p.suffix == ".ipynb":
                texte = "\n".join("".join(c["source"]) for c in json.loads(texte)["cells"])
            for i, ligne in enumerate(texte.splitlines(), 1):
                if (motif.search(ligne) and ident.search(ligne)) or tact.search(ligne) or \
                        re.search(r"\b(MITRE_NETWORK_MAP|EVENT_TO_MITRE|NB08B_NOTES|NB08B_MITRE_NOTES)\b", ligne):
                    trouves.append(f"{rel}:{i}: {ligne.strip()[:100]}")
        self.assertEqual(trouves, [], "tables MITRE hors config/mitre_mapping.json :\n" + "\n".join(trouves))

    def test_consommateurs_lisent_la_table(self):
        sys.path.insert(0, str(ROOT / "dashboard"))
        from utils.blockchain_utils import MITRE_MAP, MITRE_PROVENANCE, get_mitre_info
        for c in classes_label_encoder():
            self.assertEqual(get_mitre_info(c), mitre.technique(c))
            self.assertEqual(MITRE_MAP[c], mitre.technique(c))
        self.assertEqual(set(MITRE_PROVENANCE), {c for c, e in mitre.charger()["classes"].items() if e["technique_id"]})
        from demo_lab.llm_server import nb08b_prompt as P
        self.assertEqual(P.tactic_of("T1557.002"), "Credential Access, Collection")
        self.assertIsNone(P.tactic_of("T0883"))
        os.environ["MITRE_MAPPING"] = str(mitre.CHEMIN)
        sys.path.insert(0, str(ROOT / "docker" / "llm-reporter"))
        import prompts as reporter
        self.assertEqual(reporter.mitre_for_class("DDoS-HTTP_FLOOD")["id"], mitre.technique("DDOS-HTTP_FLOOD")[0])
        self.assertIsNone(reporter.mitre_for_class("UPLOADING_ATTACK"))
        self.assertIsNone(reporter.mitre_for_event("BYZANTINE_DETECTED"))
        self.assertNotIn("Tot sum, Number", reporter.build_network_attack_prompt("XSS", 0.9, "esp32", 1, []))


# ------------------------------------------------------------------------------------------- modele de demo
class ModeleDemo(unittest.TestCase):

    def test_regle_val_seule(self):
        lignes = [{"fichier": "a", "f1_macro_val": 0.80, "f1_macro_test": 0.99},
                  {"fichier": "b", "f1_macro_val": 0.81, "f1_macro_test": 0.10},
                  {"fichier": "c", "f1_macro_val": 0.81, "f1_macro_test": 0.50}]
        self.assertEqual(modele_demo.choisir(lignes)["fichier"], "b")        # TEST ignore, egalite : premier
        self.assertEqual([c[0] for c in modele_demo.CANDIDATS][:2], ["models/main_model.pth",
                                                                      "models/05_final_fl_model.pth"])

    def test_config_jamais_reecrite_et_sha_verifie(self):
        d = dossier_tmp()
        try:
            torch.manual_seed(0)
            torch.save(MSCNN_BiLSTM_Attention().state_dict(), d / "m.pth")
            sha = modele_demo.sha256_fichier(d / "m.pth")
            cfg = {"fichier": "m.pth", "sha256": sha}
            modele_demo.ecrire_config(cfg, d / "c.json")
            self.assertEqual(modele_demo.ecrire_config(dict(cfg), d / "c.json"), cfg)       # meme choix : relu
            with self.assertRaises(RuntimeError):
                modele_demo.ecrire_config({"fichier": "autre.pth", "sha256": "0"}, d / "c.json")
            modele, lu = modele_demo.charger_modele_demo(d / "c.json", racine=d)
            self.assertEqual(lu["sha256"], sha)
            torch.save(MSCNN_BiLSTM_Attention().state_dict(), d / "m.pth")                  # fichier change
            with self.assertRaises(AssertionError):
                modele_demo.charger_modele_demo(d / "c.json", racine=d)
            with self.assertRaises(SystemExit):
                modele_demo.main(["--limite", "5"])                                         # essai -> officiel
        finally:
            shutil.rmtree(d, ignore_errors=True)

    @unittest.skipUnless((ROOT / "docker/output/run_1att_sign_flip_r1/aggregateur/historique.json").exists(),
                         "sorties FIX3 absentes")
    def test_trace_fix3(self):
        hist = json.loads((ROOT / "docker/output/run_1att_sign_flip_r1/aggregateur/historique.json")
                          .read_text(encoding="utf-8"))
        t = modele_demo.tracer(hist[-1]["global_hash"])
        self.assertEqual((t["type"], t["round"], t["hash_bloc"]), ("modele global d'un run FIX3", 10,
                                                                    hist[-1]["hash_bloc"]))
        self.assertTrue(t["ancre_besu"] and t["besu_tx_register"].startswith("0x"))
        manifeste = json.loads((ROOT / "docker/shared_v2/manifeste.json").read_text(encoding="utf-8"))
        t = modele_demo.tracer(manifeste["modele_initial_hash"])
        self.assertEqual((t["type"], t["round"], t["ancre_besu"]), ("modele d'entree des runs FIX3", 1, False))
        self.assertEqual(modele_demo.tracer("0" * 64)["type"], "aucune trace FIX3")


# ------------------------------------------------------------------------------------------------------- XAI
class XAI(unittest.TestCase):

    @classmethod
    def setUpClass(cls):
        torch.manual_seed(1)
        rng = np.random.default_rng(0)
        cls.X = rng.normal(size=(60, 15, 39)).astype(np.float32)
        cls.y = np.arange(60) % 34
        feats = [f"f{i}" for i in range(39)]
        cls.ctx = xai.ContexteXAI(MSCNN_BiLSTM_Attention().eval(), cls.X[:8], feats, [f"C{i}" for i in range(34)],
                                  nsamples=60)

    def test_stratified_sample_identique_a_nb08a(self):
        nb = json.loads((ROOT / "notebooks" / "08a_shap_attention.ipynb").read_text(encoding="utf-8"))
        espace = {"np": np, "SEED": 42}
        exec("".join(nb["cells"][5]["source"]), espace)
        for taille, graine in ((20, 42), (45, 43), (100, 44)):
            self.assertTrue(np.array_equal(espace["stratified_sample"](self.X, self.y, taille, seed=graine),
                                           xai.stratified_sample(self.X, self.y, taille, seed=graine)))

    def test_tirer_alertes(self):
        pred = np.array([1] * 10 + [0] * 5 + [2] * 5 + [3] * 2)
        a = xai.tirer_alertes(pred, classe_benigne=1, n=6, graine=42)
        self.assertEqual(a, xai.tirer_alertes(pred, classe_benigne=1, n=6, graine=42))
        self.assertEqual(len(set(a)), 6)
        self.assertTrue(all(pred[i] != 1 for i in a))
        self.assertEqual(sorted(set(pred[a[:3]])), [0, 2, 3])                               # une par classe d'abord
        self.assertEqual(len(xai.tirer_alertes(pred, 1, n=100)), 12)                         # borne : toutes les alertes

    def test_expliquer_instance(self):
        e = xai.expliquer_instance(self.X[10], self.ctx, k=5)
        self.assertEqual(len(e["top_features"]), 5)
        self.assertEqual(len(e["shap"]), 39)
        self.assertEqual(len(e["attention"]), 15)
        self.assertAlmostEqual(sum(e["attention"]), 1.0, places=5)
        p = self.ctx.proba(self.X[10:11])[0]
        self.assertAlmostEqual(e["score"], float(p.max()), places=6)
        base = float(self.ctx.explainer.expected_value[e["indice_classe"]])
        self.assertAlmostEqual(sum(e["shap"]) + base, float(self.ctx.predire_moyenne(self.X[10].mean(axis=0)[None])
                                                             [0][e["indice_classe"]]), places=4)     # efficacite SHAP
        self.assertEqual(e["shap"], xai.expliquer_instance(self.X[10], self.ctx, k=5)["shap"])          # graine
        tops = [abs(f["shap"]) for f in e["top_features"]]
        self.assertEqual(tops, sorted(tops, reverse=True))
        self.assertGreaterEqual(e["temps_shap_s"], 0)

    def test_fidelite_instance(self):
        e = xai.expliquer_instance(self.X[11], self.ctx, k=5)
        l1 = xai.fidelite_instance(self.ctx, self.X[11], e["shap"], e["indice_classe"], ks=(1, 3))
        l2 = xai.fidelite_instance(self.ctx, self.X[11], e["shap"], e["indice_classe"], ks=(1, 3))
        self.assertEqual(l1, l2)
        self.assertEqual([r["k"] for r in l1], [1, 3])
        for r in l1:
            self.assertAlmostEqual(r["baisse_topk"], r["p_initiale"] - r["p_topk"], places=12)


# -------------------------------------------------------------------------------------------------- rapports
def entree_test(classe="DDOS-HTTP_FLOOD", trace=True):
    expl = {"classe_predite": classe, "score": 0.98765, "pas_attention_max": 7,
            "top_features": [{"rang": r + 1, "feature": f, "shap": s, "signe": "+" if s > 0 else "-", "valeur": v}
                             for r, (f, s, v) in enumerate([("HTTP", 0.2604, 2.147), ("ack_flag_number", 0.1354, 1.5),
                                                            ("Header_Length", -0.0421, 0.3), ("Rate", 0.01, -0.59),
                                                            ("Tot sum", 0.005, -0.005)])]}
    cfg = {"fichier": "models/x.pth", "sha256": "ab" * 32,
           "trace_fix3": ({"type": "modele global d'un run FIX3", "scenario": "1att_sign_flip_r1", "round": 10,
                           "global_hash": "ed7afca372d932ba" + "0" * 48, "hash_bloc": "5b33674922eb8dfa" + "1" * 48,
                           "besu_tx_register": "0x6d8285b1f9b44f2e" + "2" * 48, "besu_bloc_register": 8025,
                           "ancre_besu": True} if trace else {"type": "aucune trace FIX3", "round": None})}
    return rapports.construire_entree("A01", expl, cfg, classe_reelle="BENIGN")


class Rapports(unittest.TestCase):

    def setUp(self):
        self.classes = classes_label_encoder()
        self.features, _ = xai.charger_noms()

    def test_classe_reelle_jamais_donnee(self):
        e = entree_test()
        for texte in (rapports.prompt_utilisateur(e), rapports.chat_prompt(e), rapports.rapport_gabarit(e)):
            self.assertNotIn("BENIGN", texte)
        self.assertEqual(e["evaluation_seulement"]["classe_reelle"], "BENIGN")

    def test_gabarit_fidele_et_complet(self):
        for trace in (True, False):
            e = entree_test(trace=trace)
            g = rapports.rapport_gabarit(e)
            v = rapports.verifier_faits(g, e, self.classes, self.features)
            self.assertEqual(v["n_non_verifiables"], 0, v["faits"])
            self.assertEqual(v["sections"], list(rapports.SECTIONS_NIST))
            self.assertTrue(all(c in (True, None) for c in v["couverture"].values()), v["couverture"])
            self.assertTrue(rapports.controle_sortie(g, e)["conforme"])

    def test_classe_non_associee(self):
        e = entree_test("BACKDOOR_MALWARE")
        g = rapports.rapport_gabarit(e)
        self.assertNotRegex(g, r"T\d{4}")
        self.assertTrue(rapports.verifier_faits(g, e, self.classes, self.features)["couverture"]["mitre"])
        self.assertFalse(rapports.controle_sortie(g + "\nT1105", e)["conforme"])

    def test_faits_inventes_detectes(self):
        e = entree_test()
        texte = (rapports.rapport_gabarit(e) + "\nAlso DDOS-UDP_FLOOD, confidence 91.2%, Time_To_Live, round 3, "
                 "hash deadbeef1234, T1105, value 0.3333. TCP and HTTP traffic.")
        v = rapports.verifier_faits(texte, e, self.classes, self.features)
        faux = {(t, x) for t, x, ok in v["faits"] if not ok}
        self.assertEqual(faux, {("classe", "DDOS-UDP_FLOOD"), ("nombre", "91.2%"), ("feature", "Time_To_Live"),
                                ("round", "round 3"), ("hash", "deadbeef1234"), ("mitre", "T1105"),
                                ("nombre", "0.3333")})
        self.assertNotIn(("feature", "TCP"), faux)                                        # nom ambigu : ignore
        c = rapports.controle_sortie(texte, e)
        self.assertFalse(c["conforme"])
        self.assertIn("T1105 absent de la table", c["motifs"])

    def test_sections_nist(self):
        self.assertEqual(rapports.sections("**SECTION 1: DETECT**\n## Respond\n3. RECOVER: x"),
                         ["DETECT", "RESPOND", "RECOVER"])
        self.assertEqual(rapports.sections("We detect the flood. Respond quickly.\nDetection & Analysis"), [])

    def test_empreinte_stable(self):
        self.assertEqual(rapports.empreinte(entree_test()), rapports.empreinte(entree_test()))
        self.assertNotEqual(rapports.empreinte(entree_test()), rapports.empreinte(entree_test(trace=False)))


# ------------------------------------------------------------------------------------------- runtime Docker
class OrdreBruitRuntime(unittest.TestCase):
    """docker/fl_v2/protocole.mise_a_jour_locale : meme graine -> meme modele bruite que la simulation, bit a bit."""

    def test_bruit_gaussien_identique_a_la_simulation(self):
        from fl_v2 import protocole as P
        from fl_v2.securite import deserialiser, serialiser
        torch.manual_seed(0)
        etat = {k: v.clone() for k, v in MSCNN_BiLSTM_Attention().state_dict().items()}
        blob = deserialiser(serialiser(etat))
        self.assertNotEqual(list(blob), list(etat))                       # ordre des cles different (safetensors)
        sc = {"graine": 42, "attaque": "bruit_gaussien", "attaquants": ["Gateway"], "debut": 1,
              "p": simulation.Params()}
        for r in (1, 2):
            graine = 42 * 1_000_003 + 97 * r + 4
            sim = attaques.bruit_gaussien(etat, generator=torch.Generator().manual_seed(graine))
            run = P.mise_a_jour_locale("Gateway", r, sc, blob, None, MSCNN_BiLSTM_Attention(), None)
            self.assertTrue(all(torch.equal(sim[k], run[k]) for k in sim), f"R{r}")
            ancien = attaques.bruit_gaussien(blob, generator=torch.Generator().manual_seed(graine))
            self.assertFalse(all(torch.equal(sim[k], ancien[k]) for k in sim))    # l'ancien chemin differait

    def test_ordre_module_copie(self):
        from fl_v2 import protocole as P
        m = MSCNN_BiLSTM_Attention()
        etat = P.ordre_module(m.state_dict(), m)
        with torch.no_grad():
            next(m.parameters()).add_(1.0)
        self.assertFalse(torch.equal(next(m.parameters()), etat[next(iter(etat))]))       # aucune liaison


# ------------------------------------------------------------------------------------------- NB07 v2, sorties
class NB07v2TexteSeulement(unittest.TestCase):

    def test_code_et_sorties_identiques_a_head(self):
        r = subprocess.run(["git", "show", "HEAD:notebooks/07_byzantine_v2.ipynb"], cwd=ROOT, capture_output=True)
        if r.returncode != 0:
            self.skipTest("git indisponible")
        tete = json.loads(r.stdout.decode("utf-8"))
        local = json.loads((ROOT / "notebooks" / "07_byzantine_v2.ipynb").read_text(encoding="utf-8"))
        self.assertEqual(len(tete["cells"]), len(local["cells"]))
        for a, b in zip(tete["cells"], local["cells"]):
            self.assertEqual(a["cell_type"], b["cell_type"])
            if a["cell_type"] == "code":
                self.assertEqual((a["source"], a.get("outputs")), (b["source"], b.get("outputs")))
        alie = "".join(local["cells"][0]["source"])
        self.assertIn("omnisciente", alie)
        self.assertIn("Baruch", alie)

    def test_sorties_fix4_sans_sources_interdites(self):
        for f in ("src_fl/xai.py", "src_fl/rapports.py", "src_fl/llm_rapports.py", "src_fl/modele_demo.py",
                  "notebooks/08a_shap_attention_v2.ipynb", "notebooks/08b_rapports_llm_v2.ipynb",
                  "notebooks/08c_fidelite_rapports.ipynb"):
            t = (ROOT / f).read_text(encoding="utf-8")
            if f.endswith(".ipynb"):
                t = "\n".join("".join(c["source"]) for c in json.loads(t)["cells"] if c["cell_type"] == "code")
            for interdit in ("09_llm_reports", "llm-reporter", "metrics/09_", "events_history", "report_"):
                self.assertNotIn(interdit, t, f"{f} : {interdit}")
            self.assertNotIn("08a_", t.replace("08a_shap_attention", ""), f"{f} : sortie NB08a")


# ------------------------------------------------------------------------------------------------------- LLM
@unittest.skipUnless(os.environ.get("FIX4_LLM") == "1" and ENV_LLM.exists(), "LLM reel : FIX4_LLM=1 (env_llm)")
class LLM(unittest.TestCase):

    def test_un_rapport_court_et_reprise(self):
        d = dossier_tmp()
        try:
            (d / "entrees").mkdir()
            (d / "entrees" / "A01.json").write_text(json.dumps(entree_test()), encoding="utf-8")
            cmd = [str(ENV_LLM), "-B", "-m", "src_fl.llm_rapports", "--entrees", str(d / "entrees"),
                   "--sortie", str(d / "rapports"), "--max-tokens", "40"]
            env = dict(os.environ, HF_HUB_OFFLINE="1", PYTHONIOENCODING="utf-8")
            p = subprocess.run(cmd, cwd=ROOT, capture_output=True, text=True, encoding="utf-8", env=env, timeout=600)
            self.assertEqual(p.returncode, 0, p.stdout + p.stderr)
            r = json.loads((d / "rapports" / "A01__llm.json").read_text(encoding="utf-8"))
            self.assertTrue(r["texte"])
            self.assertEqual(r["llm"]["gguf_sha256"][:12], "864443e9a72a")
            self.assertTrue(r["llm"]["adaptateur_v2_verifie"])
            self.assertEqual(r["controle"], rapports.controle_sortie(r["texte"], entree_test()))
            p = subprocess.run(cmd, cwd=ROOT, capture_output=True, text=True, encoding="utf-8", env=env, timeout=600)
            self.assertIn("1 rapport(s) deja faits, 0 a generer", p.stdout)
        finally:
            shutil.rmtree(d, ignore_errors=True)


if __name__ == "__main__":
    unittest.main()
