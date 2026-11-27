"""Tests : glossaire, playbooks, format de rapport v2, jeu d'affinage, generation en trois etapes, isolation.

Lancement depuis la racine (env_v2) : python -B -m unittest tests.test_fix4c -v      (~10 s)
"""
import json
import pickle
import re
import shutil
import sys
import tempfile
import unittest
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from src_fl import llm_donnees_v2 as D, llm_v2_colab as CO, mitre, rapports, rapports_v2 as R, xai  # noqa: E402
from tests.test_fix4 import entree_test  # noqa: E402

TMP = ROOT / ".tmp_tests"


def noms():
    with open(ROOT / "models" / "label_encoder.pkl", "rb") as h:
        classes = [str(c) for c in pickle.load(h).classes_]
    return classes, xai.charger_noms()[0]


def entree_classe(classe, score):
    e = entree_test(classe)
    e["score"] = score
    return e


class Connaissances(unittest.TestCase):

    def test_glossaire_39_features(self):
        classes, features = noms()
        g = R.glossaire()
        self.assertEqual(sorted(g["features"]), sorted(features))
        self.assertIn("Table 4", g["source"])
        self.assertIn("standardis", g["valeurs"])
        for f, e in g["features"].items():
            self.assertTrue(e["sens"], f)
        self.assertIsNone(g["features"]["IGMP"]["definition_neto2023"])
        self.assertIn("note", g["features"]["IGMP"])

    def test_playbooks_34_classes_et_sources(self):
        classes, _ = noms()
        p = R.playbooks()
        self.assertEqual(sorted(p["classes"]), sorted(classes))
        self.assertEqual(set(p["classes"].values()), set(p["familles"]))
        self.assertEqual(set(p["familles"]), {"DDoS", "DoS", "Mirai", "Recon", "Spoofing/MITM", "Web/injection",
                                              "Brute force", "Malware", "BENIGN"})
        for fam, f in p["familles"].items():
            self.assertTrue(f["respond"] and f["recover"], fam)
        self.assertIn("NIST_800_61r3", p["sources"])
        self.assertIn("doi:10.6028/NIST.SP.800-61r3", p["sources"]["NIST_800_61r3"])
        self.assertEqual(p["seuil_a_confirmer"], 0.6)

    def test_textes_fixes_sans_fait_numerique(self):
        """Glossaire et playbooks n'ajoutent aucun nombre decimal ni pourcentage au rapport (faits non verifiables)."""
        p = R.playbooks()
        textes = [p["a_confirmer"]["action"]] + [x["action"] for f in p["familles"].values()
                                                 for x in f["respond"] + f["recover"]]
        textes += [f["description"] for f in p["familles"].values()]
        textes += [e["sens"] for e in R.glossaire()["features"].values()]
        for t in textes:
            self.assertIsNone(re.search(r"\d+\.\d+|\d+\s*%", t), t)


class FormatV2(unittest.TestCase):

    def test_cible_toutes_classes_fidele_et_conforme(self):
        classes, features = noms()
        for c in classes:
            for score in (0.42, 0.97):
                e = entree_classe(c, score)
                sections = R.cible(e)
                texte = R.assembler(e, sections)
                v = rapports.verifier_faits(texte, e, classes, features)
                self.assertEqual(v["n_non_verifiables"], 0, (c, [f for f in v["faits"] if not f[2]]))
                self.assertTrue(rapports.controle_sortie(texte, e)["conforme"], c)
                respond, recover = R.actions(e)
                for s, admises in (("RESPOND", respond), ("RECOVER", recover)):
                    lignes = [l[2:] for l in sections[s].splitlines()]
                    self.assertTrue(lignes and all(l in admises for l in lignes), (c, s))     # rien hors playbooks
                basse = "is low: the alert is to be confirmed" in sections["ANALYSIS"]
                self.assertEqual(basse, score < 0.6, c)
                self.assertEqual(respond[0] == R.playbooks()["a_confirmer"]["action"], score < 0.6)
                for f in e["top_features"]:
                    self.assertIn(f["feature"], sections["ANALYSIS"])

    def test_detect_ecrit_par_le_code(self):
        e = entree_test()
        d = R.bloc_detect(e)
        self.assertTrue(rapports.rapport_gabarit(e).startswith(d + "\n\nRESPOND\n"))
        texte = R.assembler(e, {"ANALYSIS": "", "RESPOND": "", "RECOVER": ""})
        self.assertEqual(list(R.decouper(texte)), ["DETECT", "ANALYSIS", "RESPOND", "RECOVER"])
        self.assertEqual(R.decouper(texte)["DETECT"], d[len("DETECT\n"):])

    def test_prompt(self):
        e = entree_test()
        p = R.chat_prefixe(e)
        self.assertTrue(p.endswith("<|assistant|>\nANALYSIS\n"))
        self.assertNotIn("BENIGN", R.prompt_utilisateur_v2(e))                  # classe reelle jamais donnee
        self.assertNotIn("Please provide", p)
        for f in e["top_features"]:
            self.assertIn(R.glossaire()["features"][f["feature"]]["sens"], p)
        self.assertTrue(CO.lire_jsonl is not None)

    def test_nettoyer_arret(self):
        self.assertEqual(R.nettoyer("- a\n- b\nRESPOND\n- c"), "- a\n- b")
        self.assertEqual(R.nettoyer("- a\n\nDETECT\nx"), "- a")
        self.assertEqual(R.nettoyer("  - a  "), "- a")
        self.assertEqual(R.texte_assistant(R.cible(entree_test()))[:9], "ANALYSIS\n")


class ContenuLLM(unittest.TestCase):
    """Critere 5 de docs/PROTOCOLE_FIX4C.md (rapports_v2.contenu_llm)."""

    def test_cibles_des_classes_d_attaque(self):
        classes, _ = noms()
        for c in classes:
            for score in (0.42, 0.97):
                e = entree_classe(c, score)
                r = R.contenu_llm(R.cible(e), e)
                self.assertEqual(r["ok"], c != "BENIGN", (c, r))        # BENIGN n'est jamais une alerte

    def test_sections_courtes_ou_vides(self):
        e = entree_classe("DOS-SYN_FLOOD", 0.97)
        s = R.cible(e)
        self.assertFalse(R.contenu_llm({}, e)["ok"])
        self.assertFalse(R.contenu_llm(dict(s, RECOVER=""), e)["sections_non_vides"])
        court = " ".join(["word"] * (R.MOTS_MIN - 1))
        self.assertFalse(R.contenu_llm(dict(s, ANALYSIS=court), e)["ok"])
        self.assertTrue(R.contenu_llm(dict(s, ANALYSIS=court + " word"), e)["sections_non_vides"])
        self.assertEqual(len(R.mots("- a -- 3.5% ;")), 2)                        # puces et ponctuation ignorees

    def test_action_respond_de_la_famille(self):
        e = entree_classe("DOS-SYN_FLOOD", 0.42)
        respond_fam = [x["action"] for x in R.playbooks()["familles"]["DoS"]["respond"]]
        remplissage = "Monitor the affected service closely and keep the network team informed about the evolution."
        seul_confirmer = "- " + R.playbooks()["a_confirmer"]["action"] + "\n- " + remplissage
        s = dict(R.cible(e), RESPOND=seul_confirmer)
        self.assertFalse(R.contenu_llm(s, e)["action_respond_playbook"])           # action generique : non comptee
        autre_famille = "- " + R.playbooks()["familles"]["Mirai"]["respond"][0]["action"] + "\n- " + remplissage
        self.assertFalse(R.contenu_llm(dict(s, RESPOND=autre_famille), e)["action_respond_playbook"])
        numerote = "1. " + respond_fam[1].rstrip(".").upper() + "\n2) " + remplissage
        self.assertTrue(R.contenu_llm(dict(s, RESPOND=numerote), e)["ok"])          # normalisation

    def test_08e_calcule_le_critere(self):
        code = "\n".join("".join(c["source"]) for c in json.loads(
            (ROOT / "notebooks" / "08e_evaluation_llm_v2.ipynb").read_text(encoding="utf-8"))["cells"]
            if c["cell_type"] == "code")
        self.assertIn("rapports_v2.contenu_llm(sections_v2, entree)", code)
        self.assertIn("'contenu_llm_90': v2['part_contenu_llm_ok'] is not None and v2['part_contenu_llm_ok'] >= 0.90",
                      code)
        self.assertIn("DEMO = 'llm_v2' if all(CRITERES.values()) else 'gabarit'", code)
        protocole = (ROOT / "docs" / "PROTOCOLE_FIX4C.md").read_text(encoding="utf-8")
        self.assertIn("5. **contenu rédigé par le LLM**", protocole)
        self.assertIn("passe les cinq critères", protocole)


class Alertes(unittest.TestCase):

    @staticmethod
    def ancien(y_pred, classe_benigne, n=30, graine=42):
        """tirer_alertes d'origine, recopie a l'identique."""
        y_pred = np.asarray(y_pred)
        rng = np.random.default_rng(graine)
        classes = rng.permutation(sorted(int(c) for c in np.unique(y_pred) if int(c) != int(classe_benigne)))
        restants = {int(c): list(np.flatnonzero(y_pred == c)) for c in classes}
        alertes = []
        while len(alertes) < n and any(restants.values()):
            for c in classes:
                if len(alertes) == n:
                    break
                if restants[int(c)]:
                    j = int(rng.integers(len(restants[int(c)])))
                    alertes.append(int(restants[int(c)].pop(j)))
        return alertes

    def test_tirage_fix4a_inchange_et_exclusion(self):
        rng = np.random.default_rng(0)
        pred = rng.integers(0, 34, size=5000)
        for g in (42, 43):
            self.assertEqual(xai.tirer_alertes(pred, 1, 30, g), self.ancien(pred, 1, 30, g))
        a = xai.tirer_alertes(pred, 1, 30, 42)
        b = xai.tirer_alertes(pred, 1, 30, 43, exclus=a)
        self.assertEqual(len(b), 30)
        self.assertFalse(set(a) & set(b))


class JeuAffinage(unittest.TestCase):

    def test_choix_train_strates(self):
        pred = np.array([0] * 30 + [1] * 30)
        vrai = np.array([0] * 20 + [2] * 10 + [1] * 30)
        score = np.array([0.4] * 8 + [0.9] * 22 + [0.95] * 30)
        choisis = D.choisir_train(pred, vrai, score, 0.6, exclus={0, 1}, n=12)
        c0 = [i for i in choisis if pred[i] == 0]
        self.assertEqual(len(c0), 12)
        self.assertEqual(sum(score[i] < 0.6 for i in c0), D.N_FAIBLES)            # faibles d'abord
        self.assertGreaterEqual(sum(vrai[i] != 0 and score[i] >= 0.6 for i in c0), D.N_ERREURS)  # reste : hasard
        self.assertFalse({0, 1} & set(choisis))                                     # exclusion (empreinte TEST)
        self.assertEqual(choisis, D.choisir_train(pred, vrai, score, 0.6, exclus={0, 1}, n=12))

    def test_choix_val_tour_de_role(self):
        pred = np.repeat(np.arange(5), 20)
        v = D.choisir_val(pred, exclus=set(), n=12)
        self.assertEqual(len(set(v)), 12)
        self.assertEqual(sorted(np.bincount(pred[v]).tolist()), [2, 2, 2, 3, 3])
        self.assertEqual(v, D.choisir_val(pred, exclus=set(), n=12))

    def test_agrandissement_prefixe(self):
        """Selection agrandie (modification du 10/10/2026) : la selection initiale reste en tete, dans le meme ordre,
        et chaque classe garde toutes ses fenetres si elle en a moins que N_PAR_CLASSE."""
        rng = np.random.default_rng(1)
        pred = np.concatenate([np.repeat(np.arange(6), 50), np.full(7, 6)])          # classe 6 : 7 fenetres
        vrai = np.where(rng.random(len(pred)) < 0.1, (pred + 1) % 7, pred)
        score = rng.random(len(pred))
        initiale = D.choisir_train(pred, vrai, score, 0.6, set(), n=D.N_PAR_CLASSE_INITIAL)
        ordre = D.ordre_train(pred, vrai, score, 0.6, set())
        self.assertEqual(ordre[:len(initiale)], initiale)
        self.assertEqual(len(set(ordre)), len(ordre))
        self.assertEqual(sorted(np.bincount(pred[ordre]).tolist()), [7] + [D.N_PAR_CLASSE] * 6)
        v = D.ordre_val(pred, set())
        self.assertEqual(v[:D.N_VAL_INITIAL], D.choisir_val(pred, set(), n=D.N_VAL_INITIAL))
        self.assertEqual(len(v), D.N_VAL)
        self.assertEqual((D.N_PAR_CLASSE, D.N_VAL, D.N_PAR_CLASSE_INITIAL, D.N_VAL_INITIAL), (36, 150, 18, 90))

    def test_essai_jamais_vers_officiel(self):
        with self.assertRaises(SystemExit):
            D.main(["--essai", "2"])

    def test_empreinte_fenetre(self):
        x = np.ones((15, 39), dtype=np.float32)
        self.assertEqual(D.empreinte_fenetre(x), D.empreinte_fenetre(x.copy()))
        self.assertNotEqual(D.empreinte_fenetre(x), D.empreinte_fenetre(x * 2))


class SelectionEpoque(unittest.TestCase):

    @staticmethod
    def ev(c5, nv):
        return {"part_critere5": c5, "taux_non_verifiables_moyen": nv}

    def test_regle_epoque(self):
        pertes = {1: 0.50, 2: 0.30, 3: 0.30, 4: 0.40, 5: 0.45}
        self.assertEqual(CO.candidates(pertes), [2, 3])
        ev = self.ev
        self.assertEqual(CO.choisir_epoque(pertes, {2: ev(0.8, 0.1), 3: ev(0.9, 0.3)}), 3)    # critere 5 d'abord
        self.assertEqual(CO.choisir_epoque(pertes, {2: ev(0.9, 0.2), 3: ev(0.9, 0.1)}), 3)    # puis non verifiables
        self.assertEqual(CO.choisir_epoque({2: 0.35, 3: 0.30}, {2: ev(0.9, 0.1), 3: ev(0.9, 0.1)}), 3)   # perte
        self.assertEqual(CO.choisir_epoque(pertes, {2: ev(0.9, 0.1), 3: ev(0.9, 0.1)}), 2)    # plus petite epoque

    def test_regle_modele(self):
        r = {"tinyllama": dict(self.ev(0.85, 0.05), n_parametres=1.1e9),
             "qwen2.5": dict(self.ev(0.92, 0.10), n_parametres=1.5e9)}
        self.assertEqual(CO.choisir_modele(r), "qwen2.5")                                     # critere 5 d'abord
        r["qwen2.5"]["part_critere5"] = 0.85
        self.assertEqual(CO.choisir_modele(r), "tinyllama")                                   # puis non verifiables
        r["qwen2.5"]["taux_non_verifiables_moyen"] = 0.05
        self.assertEqual(CO.choisir_modele(r), "tinyllama")                                   # puis plus petit

    def test_bases_candidates(self):
        self.assertEqual(CO.BASES["tinyllama"]["nom"], "TinyLlama/TinyLlama-1.1B-Chat-v1.0")
        self.assertEqual(CO.BASES["tinyllama"]["revision"], "fe8a4ea1ffedaf415f4da2f062534de366a451e6")
        self.assertEqual(CO.BASES["qwen2.5"]["nom"], "Qwen/Qwen2.5-1.5B-Instruct")
        self.assertEqual(CO.BASES["qwen2.5"]["revision"], "989aa7980e4cf806f80c7fef2b1adb7bc71aa306")
        self.assertEqual({b["format"] for b in CO.BASES.values()}, set(R.FORMATS))
        self.assertTrue(all(b["licence"] == "apache-2.0" for b in CO.BASES.values()))


class GabaritsConversation(unittest.TestCase):

    def test_zephyr_inchange_et_chatml(self):
        e = entree_test()
        u = R.prompt_utilisateur_v2(e)
        self.assertEqual(R.chat_prefixe(e),
                         f"<|system|>\n{R.SYSTEME_V2}</s>\n<|user|>\n{u}</s>\n<|assistant|>\nANALYSIS\n")
        self.assertEqual(R.chat_prefixe(e, "zephyr"), R.chat_prefixe(e))
        self.assertEqual(R.chat_prefixe(e, "chatml"),
                         f"<|im_start|>system\n{R.SYSTEME_V2}<|im_end|>\n<|im_start|>user\n"
                         f"{u}<|im_end|>\n<|im_start|>assistant\nANALYSIS\n")
        self.assertEqual(R.nettoyer("- a<|im_end|>x"), "- a")
        with self.assertRaises(KeyError):
            R.chat_prefixe(e, "inconnu")

    @unittest.skipUnless((ROOT / ".tmp_tests" / "qwen" / "tokenizer_config.json").exists()
                         and __import__("importlib").util.find_spec("transformers") is not None,
                         "tokenizer Qwen2.5 (.tmp_tests/qwen) ou transformers absent : lancer dans env_llm")
    def test_gabarits_hf(self):
        from transformers import AutoTokenizer
        ex = CO.lire_jsonl(D.SORTIE / "val.jsonl")[:5]
        for d, fmt in ((ROOT / ".tmp_tests" / "qwen", "chatml"),):
            tok = AutoTokenizer.from_pretrained(str(d), local_files_only=True)
            self.assertTrue(all(CO.verifier_format(tok, x, fmt) for x in ex))


class LLMv2(unittest.TestCase):

    def test_verification_provenance(self):
        from src_fl import llm_rapports as L
        TMP.mkdir(exist_ok=True)
        d = Path(tempfile.mkdtemp(dir=TMP))
        try:
            with self.assertRaises(FileNotFoundError):
                L.verifier_llm_v2(d / "absent.json", d)
            (d / "m.gguf").write_bytes(b"gguf")
            prov = {"gguf": "m.gguf", "gguf_sha256": L.sha256(d / "m.gguf"), "base_model": "b", "base_revision": "r",
                    "adapter_sha256": "a" * 64, "chat_format": "chatml", "base_retenue": "qwen2.5"}
            (d / "p.json").write_text(json.dumps(prov), encoding="utf-8")
            info = L.verifier_llm_v2(d / "p.json", d)[1]
            self.assertEqual((info["gguf"], info["chat_format"], info["base_retenue"]), ("m.gguf", "chatml", "qwen2.5"))
            (d / "m.gguf").write_bytes(b"autre")
            with self.assertRaises(RuntimeError):
                L.verifier_llm_v2(d / "p.json", d)
        finally:
            shutil.rmtree(d, ignore_errors=True)

    def test_ancien_gguf_jamais_ecrase(self):
        from src_fl import llm_rapports as L
        self.assertNotEqual(L.DOSSIER_V2.resolve(), L.GGUF.parent.resolve())
        self.assertEqual(L.PROVENANCE_V2, ROOT / "config" / "llm_v2_provenance.json")


class Isolation(unittest.TestCase):

    def code(self, nb):
        cellules = json.loads((ROOT / "notebooks" / nb).read_text(encoding="utf-8"))["cells"]
        return "\n".join("".join(c["source"]) for c in cellules if c["cell_type"] == "code")

    def test_colab_sans_test(self):
        code = self.code("08d_finetune_colab_v2_rev3.ipynb")
        for interdit in ("X_test", "y_test", "tirer_alertes", "entrees/A", "llm_v2/fix4c", "llm_v2/entrees"):
            self.assertNotIn(interdit, code)
        for attendu in ("lora_alpha=64", "r=32", "num_train_epochs=5", "learning_rate=1e-4", "for base_id in C.BASES",
                        "drive.mount", "resume_from_checkpoint", "C.choisir_epoque", "C.choisir_modele",
                        "C.evaluer(modele, tok, VAL", "'chat_format': b['format']", "'base_retenue': BASE"):
            self.assertIn(attendu, code)
        self.assertEqual(code.count("convert_hf_to_gguf.py', FUSION"), 1)        # un seul export : la base retenue

    def test_sources_interdites_et_fix4a_en_lecture(self):
        fichiers = ["src_fl/rapports_v2.py", "src_fl/llm_donnees_v2.py", "src_fl/llm_v2_colab.py",
                    "src_fl/llm_rapports.py"]
        textes = {f: (ROOT / f).read_text(encoding="utf-8") for f in fichiers}
        textes["08e"] = self.code("08e_evaluation_llm_v2.ipynb")
        textes["08d"] = self.code("08d_finetune_colab_v2_rev3.ipynb")
        for f, t in textes.items():
            for interdit in ("09_llm_reports", "llm-reporter", "metrics/09_", "events_history"):
                self.assertNotIn(interdit, t, f"{f} : {interdit}")
            self.assertNotRegex(t, r"report_(?!to\b)", f)                    # report_*.json (report_to : option HF)
        e = textes["08e"]
        self.assertNotIn("to_csv(METRICS_DIR / 'fix4_", e)
        self.assertNotRegex(e, r"FIX4A_(RAPPORTS|ENTREES) / [^\n]*write_text")
        self.assertEqual(D.SORTIE, ROOT / "results" / "llm_v2" / "affinage")

    def test_fichiers_colab_existent(self):
        for f in D.FICHIERS_COLAB:
            self.assertTrue((ROOT / f).exists(), f)


if __name__ == "__main__":
    unittest.main()
