"""Tests : verification des runs multi-agents v2 (src_fl/runs_v2.py, NB09 v2) et couche commune des demos.

Lancement depuis la racine (env_v2) : python -B -m unittest tests.test_fix4b -v      (~30 s, sans chaine ni Docker)
"""
import copy
import hashlib
import json
import random
import sys
import unittest
from pathlib import Path

import torch

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "docker"))

from fl_v2 import identites, protocole as P  # noqa: E402
from fl_v2.securite import hash_modele as hash_runtime, json_canonique  # noqa: E402
from src_fl import runs_v2 as R  # noqa: E402

NB09V2 = ROOT / "notebooks" / "09_fl_chain_mas_v2.ipynb"


def empreintes_runs():
    out = {}
    for sc in R.SCENARIOS:
        for p in sorted(R.dossier_run(sc).rglob("*")):
            if p.is_file():
                out[str(p)] = hashlib.sha256(p.read_bytes()).hexdigest()
    return out


class RunsCharges:
    RUNS = {}

    @classmethod
    def run(cls, sc):
        if sc not in cls.RUNS:
            cls.RUNS[sc] = R.charger_run(sc)
        return cls.RUNS[sc]


class RecalculIndependant(unittest.TestCase):

    def test_identites_identiques_au_runtime(self):
        self.assertEqual(R.AGENTS, identites.AGENTS)
        self.assertEqual(R.AGREGATEUR, identites.AGREGATEUR)
        self.assertEqual(R.CODES_VOTE, P.CODES_VOTE)
        self.assertEqual(R.CODES_DECISION, P.CODES_DECISION)
        self.assertEqual(R.GENESE, P.GENESE)

    def test_merkle_et_canon_egaux_au_runtime(self):
        rnd = random.Random(0)
        for n in range(0, 13):
            f = [f"x{rnd.random()}" for _ in range(n)]
            self.assertEqual(R.racine_merkle(f), P.racine_merkle(f), n)
        obj = {"b": [1, 2.5, "é"], "a": {"z": None, "y": True}}
        self.assertEqual(R.canon(obj), json_canonique(obj))

    def test_feuilles_et_bloc_egaux_au_runtime_sur_les_runs(self):
        for sc in R.SCENARIOS:
            for bloc in RunsCharges.run(sc)["registres"][R.AGREGATEUR]:
                self.assertEqual(R.feuilles(bloc["contenu"], bloc["precedent"]),
                                 P.feuilles(bloc["contenu"], bloc["precedent"]))
                ref = P.construire_bloc(bloc["contenu"], bloc["precedent"])
                self.assertEqual(R.hash_bloc(ref), ref["hash_bloc"])

    def test_hash_modele_egal_au_runtime(self):
        torch.manual_seed(0)
        etat = {"b.w": torch.randn(3, 4), "a.b": torch.randn(5), "n": torch.tensor([3], dtype=torch.long)}
        self.assertEqual(R.hash_modele(etat), hash_runtime(etat))


class Runs(unittest.TestCase):

    def test_hors_ligne_conforme_sur_les_3_runs(self):
        for sc in R.SCENARIOS:
            h = R.comparer_hors_ligne(RunsCharges.run(sc))
            self.assertTrue(h["ok"], [(x["round"], x["ecarts"]) for x in h["rounds"] if x["ecarts"]])
            self.assertEqual(len(h["rounds"]), 10)
            self.assertTrue(h["registres_identiques"])

    def test_rejeu_exclusions_lues_dans_les_registres(self):
        exclus = {sc: {x["round"]: x["nouveaux_exclus"] for x in R.rejouer_decisions(RunsCharges.run(sc))
                       if x["nouveaux_exclus"]} for sc in R.SCENARIOS}
        for sc in R.SCENARIOS:
            attendu = {b["index"]: b["contenu"]["nouveaux_exclus"]
                       for b in RunsCharges.run(sc)["registres"][R.AGREGATEUR] if b["contenu"]["nouveaux_exclus"]}
            self.assertEqual(exclus[sc], attendu, sc)

    def test_falsifications_detectees_fichiers_inchanges(self):
        avant = empreintes_runs()
        for sc in R.SCENARIOS:
            run = RunsCharges.run(sc)
            copie = copy.deepcopy(run["registres"])
            cas = R.falsifier(run)
            self.assertEqual(len(cas), 3)
            self.assertTrue(all(c["detectee"] for c in cas), cas)
            self.assertTrue(all("hash du bloc" in c["detecte_par"] for c in cas), cas)
            self.assertEqual(run["registres"], copie)                   # copie en memoire seulement
        self.assertEqual(empreintes_runs(), avant)

    def test_registre_falsifie_detecte_hors_ligne(self):
        run = copy.deepcopy(RunsCharges.run("2att_collusion_r1"))
        bloc = run["registres"][R.AGREGATEUR][3]
        bloc["contenu"]["confiance"]["Gateway"] = 1.0
        h = R.comparer_hors_ligne(run)
        self.assertFalse(h["ok"])
        self.assertTrue({"racine de Merkle", "hash du bloc", "confiance Gateway"} <= set(h["rounds"][3]["ecarts"]))
        self.assertFalse(h["registres_identiques"])

    def test_comparaison_en_ligne(self):
        """Lectures simulees a partir du registre (codes du contrat) : conformes ; une valeur changee : detectee."""
        run = RunsCharges.run("2att_collusion_r1")
        rejeu = R.rejouer_decisions(run)
        lectures = []
        for b, x in zip(run["registres"][R.AGREGATEUR], rejeu):
            c = b["contenu"]
            lectures.append({"round": b["index"], "phase": 5, "global_hash": c["global_hash"],
                             "racine_merkle": b["racine_merkle"], "updates": dict(c["updates"]),
                             "decisions": {a: R.CODES_DECISION[c["consensus"][a]] for a in c["actifs"]},
                             "votes": {v: {k: R.CODES_VOTE[d] for k, d in vs.items()} for v, vs in c["votes"].items()},
                             "confiance": {a: round(c["confiance"][a] * 1000) for a in R.NOMS},
                             "exclus": list(c["nouveaux_exclus"])})
        self.assertTrue(R.comparer_onchain(run, lectures, rejeu)["ok"])
        lectures[4]["votes"]["ESP32"]["RPi_Zero"] = 3
        lectures[6]["exclus"] = []
        res = R.comparer_onchain(run, lectures, rejeu)
        self.assertFalse(res["ok"])
        self.assertIn("vote ESP32->RPi_Zero", res["rounds"][4]["ecarts"])
        self.assertIn("exclusions", res["rounds"][6]["ecarts"])

    def test_chaine_joignable_refuse_autre_hote(self):
        with self.assertRaises(AssertionError):
            R.chaine_joignable("http://10.0.0.1:8545")

    def test_stats_acl(self):
        for sc in R.SCENARIOS:
            s = R.stats_acl(RunsCharges.run(sc))
            self.assertEqual(s["n_recus"], s["n_acceptes"])
            self.assertEqual(s["n_refuses"], 0)
            self.assertEqual(set(s["statuts"]), {"signature valide"})
            self.assertEqual(len(s["par_round"]), 10)
            self.assertEqual(s["par_protocole"]["fl-round"], 50)               # 5 agents x 10 rounds
            self.assertTrue(all(len(x["absents"]) == 0 for x in s["presence"]))

    def test_vue_round(self):
        run = RunsCharges.run("2att_collusion_r1")
        v = R.vue_round(run, 7)
        self.assertEqual(v["nouveaux_exclus"], ["RPi_Zero", "Gateway"])
        self.assertEqual(set(v["etats"]), set(R.NOMS) | {R.AGREGATEUR})
        self.assertEqual([e for _, e in v["etats"]["ESP32"]][0], "ATTENTE_ROUND")
        self.assertEqual([e for _, e in v["etats"][R.AGREGATEUR]][-1], "BLOCKCHAIN")
        self.assertTrue(v["messages"] and all(m["round"] == 7 for m in v["messages"]))
        self.assertIsInstance(v["bloc_besu_finalisation"], int)
        self.assertEqual(v["gas_total"], sum(t["gas_utilise"] for t in v["transactions"]))
        self.assertEqual(v["contrat"], run["contrat"]["adresse"])


class PagesV2(unittest.TestCase):
    """Page « Systeme v2 » de demo_soc et du dashboard (AppTest) : modele de la demo, choix du rapport, run multi-agents,
    verification hors ligne ; aucun fichier ecrit."""

    def _page(self, app, page):
        import builtins
        import io
        import os
        from streamlit.testing.v1 import AppTest
        writes, real_open, real_io = [], builtins.open, io.open

        def spy(file, mode="r", *a, **k):
            if any(c in str(mode) for c in "wax+") and isinstance(file, (str, bytes, os.PathLike)):
                writes.append(os.fsdecode(file))
            return real_open(file, mode, *a, **k)

        builtins.open, io.open = spy, spy
        try:
            at = AppTest.from_file(str(app), default_timeout=300)
            at.run()
            if page:
                at.switch_page(page).run()
            self.assertFalse(at.exception, [x.value for x in at.exception])
            texte = " ".join(m.value for m in at.main.markdown).replace("&#x27;", "'")
        finally:
            builtins.open, io.open = real_open, real_io
        self.assertEqual(writes, [])
        return texte

    def _contenu(self, texte):
        from src_fl import demo_v2
        m = demo_v2.modele_demo()
        self.assertTrue(m["sha256_ok"])
        self.assertIn(m["sha256"][:16], texte)
        self.assertIn("Rapport d'incident de la démo", texte)
        self.assertIn("Système multi-agents — round", texte)
        self.assertIn("Vérification hors ligne du run", texte)
        self.assertNotIn("ÉCART", texte)

    def test_demo_soc(self):
        self._contenu(self._page(ROOT / "demo_soc" / "app.py", "views/systeme_v2.py"))

    def test_dashboard(self):
        self._contenu(self._page(ROOT / "dashboard" / "pages" / "3_Systeme_v2.py", None))


class NB09v2(unittest.TestCase):

    def test_sorties_nouveaux_noms_et_sans_sortie(self):
        nb = json.loads(NB09V2.read_text(encoding="utf-8"))
        code = "\n".join("".join(c["source"]) for c in nb["cells"] if c["cell_type"] == "code")
        self.assertIn("PREFIXE = '09v2_'", code)
        for interdit in ("metrics/09_", "'09_", "09_llm_reports", "llm-reporter", "events_history", "report_"):
            self.assertNotIn(interdit, code)
        self.assertTrue(all(not c.get("outputs") and c.get("execution_count") is None
                            for c in nb["cells"] if c["cell_type"] == "code"))
        self.assertEqual(nb["metadata"]["kernelspec"]["name"], "env_v2")

    def test_module_sans_ecriture_ni_source_interdite(self):
        t = (ROOT / "src_fl" / "runs_v2.py").read_text(encoding="utf-8")
        for interdit in ("write_text", "open(", ".env", "runtime_keys", "secrets", "validator", "events_history",
                         "09_", "report_", "send_raw_transaction", "build_transaction", "private"):
            self.assertNotIn(interdit, t, interdit)


if __name__ == "__main__":
    unittest.main()
