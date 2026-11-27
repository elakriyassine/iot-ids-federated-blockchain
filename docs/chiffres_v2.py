"""Registre des chiffres des documents de la v2 : chaque chiffre est LU dans un fichier de resultats ou de
configuration, jamais ecrit a la main. Une entree = cle -> (texte affiche, source « fichier :: champ »).

Utilise par docs/generer_docs.py (remplit les gabarits docs/gabarits/*.md) et docs/verifier_chiffres.py (verifie que
chaque nombre des documents generes vient d'une entree du registre et que les documents sont a jour).
Sources : NB04 / NB05 (results/metrics, models/*.json), NB07 v2, runs Docker v2, rapports ancres, LLM v2, NB09 v2 (si execute).
Lecture seule.
"""
import csv
import json
import re
import subprocess
from collections import defaultdict
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
COMMIT_FIX4B = "b4e386e"     # commit de reference : mode presentation de demo_lab (valeur historique de l'ERRATA)
M = "results/metrics"
GABARITS = ROOT / "docs" / "gabarits"
DEBUT, FIN = "<!-- FIX4b:debut (section generee par docs/generer_docs.py) -->", "<!-- FIX4b:fin -->"
# gabarit -> (document, mode) ; "complet" : document entier genere ; "section" : section entre DEBUT et FIN, ajoutee a
# la fin du document si elle n'existe pas (aucun texte existant n'est supprime)
CIBLES = {
    "README.md": ("README.md", "complet"),
    "ONE_PAGER.md": ("docs/ONE_PAGER.md", "complet"),
    "GUIDE_SOUTENANCE.md": ("docs/GUIDE_SOUTENANCE.md", "complet"),
    "ERRATA_FIX4B.md": ("ERRATA_ET_PRECISIONS.md", "section"),
    "GUIDE_RUN_V2_FIX4B.md": ("docker/GUIDE_RUN_V2.md", "section"),
}
# noms propres contenant des chiffres (normes, protocoles, modeles) : ce ne sont pas des resultats
LITTERAUX = ("Lab 1 — Détection", "Lab 2 — Fédéré & Byzantin", "Lab 3 — Preuve", "Lab 4 — Rapport SOC",
             "NIST SP 800-61r3", "NIST CSF 2.0", "EIP-191", "FIPA-ACL", "SHA-256", "TinyLlama-1.1B-Chat-v1.0",
             "Qwen2.5-1.5B-Instruct", "TinyLlama-1.1B", "Qwen2.5-1.5B", "Q8_0", "CICIoT2023", "llama.cpp")
_PLACE = re.compile(r"\{\{([A-Za-z0-9_.\-]+)\}\}")
_SI = re.compile(r"<!--si:([A-Za-z0-9_.\-]+)-->(.*?)<!--sinon-->(.*?)<!--fin-->", re.S)
_NOMBRE = re.compile(r"(?<![A-Za-z0-9_.,\-/ ])\d+(?: \d{3})*(?:,\d+)?(?![A-Za-z0-9_ ]|,\d)")


def sans_code(texte):
    """Texte sans blocs de code, sans `code`, sans commentaires HTML, sans liens (cible), sans les noms propres
    chiffres et sans la numerotation des listes et titres : il ne reste que la prose a verifier."""
    t = re.sub(r"```.*?```", " ", texte, flags=re.S)
    t = re.sub(r"`[^`\n]*`", " ", t)
    t = re.sub(r"<!--.*?-->", " ", t, flags=re.S)
    t = re.sub(r"\]\([^)]*\)", "]", t)
    for lit in LITTERAUX:
        t = t.replace(lit, " ")
    t = re.sub(r"(?m)^(\s*)\d+\.\s", r"\1", t)                         # listes numerotees
    t = re.sub(r"(?m)^(#+\s*)\d+\.\s", r"\1", t)                        # titres numerotes
    t = re.sub(r"\bFIX \d+[a-z]?\b", " ", t)                             # noms d'etapes du projet
    return t


def nombres(texte):
    return _NOMBRE.findall(sans_code(texte))


def rendre(gabarit, reg):
    """Blocs conditionnels <!--si:prefixe-->...<!--sinon-->...<!--fin--> puis valeurs {{cle}} du registre."""
    def si(m):
        return m.group(2) if any(k.startswith(m.group(1)) for k in reg.e) else m.group(3)
    t = _SI.sub(si, gabarit)
    manquantes = sorted({k for k in _PLACE.findall(t) if k not in reg.e})
    if manquantes:
        raise KeyError(f"cles absentes du registre : {manquantes}")
    return _PLACE.sub(lambda m: reg[m.group(1)], t)


def cles(gabarit):
    return sorted(set(_PLACE.findall(gabarit)))


def _json(rel):
    return json.loads((ROOT / rel).read_text(encoding="utf-8"))


def _csv(rel):
    with open(ROOT / rel, encoding="utf-8", newline="") as h:
        return list(csv.DictReader(h))


def nombre(x, d=0):
    """Nombre au format francais : espace fine des milliers, virgule decimale."""
    s = f"{float(x):,.{d}f}" if d else f"{int(round(float(x))):,}"
    return s.replace(",", " ").replace(".", ",")


def pct(x, d=1):
    return f"{nombre(100 * float(x), d)} %"


class Registre:
    def __init__(self):
        self.e = {}

    def add(self, cle, texte, source):
        assert cle not in self.e, cle
        self.e[cle] = (str(texte), source)

    def __getitem__(self, cle):
        return self.e[cle][0]


def registre():
    r = Registre()
    # ------------------------------------------------------------------------------------- donnees et modele
    rep = _json("results/dataset/00_dataset_construction_report.json")
    r.add("data.lignes", nombre(rep["total_rows"]), "results/dataset/00_dataset_construction_report.json :: total_rows")
    r.add("data.fichiers", nombre(rep["number_of_source_files"]),
          "results/dataset/00_dataset_construction_report.json :: number_of_source_files")
    expl = _json(f"{M}/08v2_explications_alertes.json")
    a0 = expl["alertes"][0]
    r.add("data.pas", nombre(len(a0["attention"])), f"{M}/08v2_explications_alertes.json :: len(alertes[0].attention)")
    r.add("data.features", nombre(len(a0["shap"])), f"{M}/08v2_explications_alertes.json :: len(alertes[0].shap)")
    m04 = _json(f"{M}/04_main_mscnn_test_metrics.json")
    n_cls = len([k for k in m04["classification_report"] if k not in ("accuracy", "macro avg", "weighted avg")])
    r.add("data.classes", nombre(n_cls), f"{M}/04_main_mscnn_test_metrics.json :: classification_report (classes)")
    r.add("data.n_test", nombre(m04["n_test"]), f"{M}/04_main_mscnn_test_metrics.json :: n_test")
    c04 = _json("models/04_best_main_config.json")
    r.add("mod.params", nombre(c04["parameters"]), "models/04_best_main_config.json :: parameters")
    r.add("mod.f1_val", nombre(c04["validation_f1_macro"], 4), "models/04_best_main_config.json :: validation_f1_macro")
    r.add("mod.f1_test", nombre(c04["test_f1_macro"], 4), "models/04_best_main_config.json :: test_f1_macro")
    r.add("mod.acc_test", f"{nombre(c04['test_accuracy'], 2)} %", "models/04_best_main_config.json :: test_accuracy")
    r.add("mod.multiseed_moy", nombre(c04["multiseed_f1_mean"], 4), "models/04_best_main_config.json :: multiseed_f1_mean")
    r.add("mod.multiseed_et", nombre(c04["multiseed_f1_std"], 4), "models/04_best_main_config.json :: multiseed_f1_std")
    r.add("mod.graines", nombre(len(c04["validation_f1_macro_by_seed"])),
          "models/04_best_main_config.json :: len(validation_f1_macro_by_seed)")
    demo = _json("config/modele_demo.json")
    r.add("mod.sha", demo["sha256"][:16], "config/modele_demo.json :: sha256 (16 premiers caracteres)")
    r.add("det.acc", f"{nombre(m04['test_metrics']['Accuracy'], 2)} %", f"{M}/04_main_mscnn_test_metrics.json :: test_metrics.Accuracy")
    r.add("det.f1_pondere", nombre(m04["test_metrics"]["F1_weighted"], 3),
          f"{M}/04_main_mscnn_test_metrics.json :: test_metrics.F1_weighted")
    r.add("det.f1_macro", nombre(m04["test_metrics"]["F1_macro"], 4), f"{M}/04_main_mscnn_test_metrics.json :: test_metrics.F1_macro")
    # ----------------------------------------------------------------------------------------- NB05 (FL)
    cmp05 = _csv(f"{M}/05_comparison_cent_fed.csv")
    cent = next(x for x in cmp05 if x["Configuration"].startswith("Centralis"))
    fed = next(x for x in cmp05 if x["Configuration"].startswith("Fédéré"))
    if (ROOT / "models/05_fl_config.json").exists():
        fl = _json("models/05_fl_config.json")
        r.add("fl.rounds", nombre(fl["n_rounds"]), "models/05_fl_config.json :: n_rounds")
        r.add("fl.config", fl["selected_config"], "models/05_fl_config.json :: selected_config")
        r.add("fl.scenario", fl["selected_scenario"], "models/05_fl_config.json :: selected_scenario")
        r.add("fl.f1_test", nombre(fl["federated_test_f1_macro"], 4), "models/05_fl_config.json :: federated_test_f1_macro")
        r.add("fl.ecart", nombre(fl["gap_centralized_minus_federated_f1_macro"], 4),
              "models/05_fl_config.json :: gap_centralized_minus_federated_f1_macro")
    else:
        # models/ n'est pas versionne : memes valeurs relues dans les resultats de NB05
        config, scenario = fed["Configuration"].split(" ", 1)[1].split(" — ")
        hist = [x for x in _csv(f"{M}/05_all_histories.csv") if x["Scenario"] == scenario and x["Config"] == config]
        r.add("fl.rounds", nombre(max(int(x["Round"]) for x in hist)), f"{M}/05_all_histories.csv :: max(Round) ({config}, {scenario})")
        r.add("fl.config", config, f"{M}/05_comparison_cent_fed.csv :: Configuration (ligne fédérée)")
        r.add("fl.scenario", scenario, f"{M}/05_comparison_cent_fed.csv :: Configuration (ligne fédérée)")
        r.add("fl.f1_test", nombre(fed["Test_F1_macro"], 4), f"{M}/05_comparison_cent_fed.csv :: Test_F1_macro (ligne fédérée)")
        r.add("fl.ecart", nombre(fed["Gap_Centralized_Minus_FL_F1_macro"], 4),
              f"{M}/05_comparison_cent_fed.csv :: Gap_Centralized_Minus_FL_F1_macro (ligne fédérée)")
    src05 = f"{M}/05_comparison_cent_fed.csv"
    r.add("fed.f1", nombre(fed["Test_F1_macro"], 4), f"{src05} :: Test_F1_macro (ligne fédérée)")
    r.add("fed.f1_arrondi", nombre(fed["Test_F1_macro"], 3), f"{src05} :: Test_F1_macro (ligne fédérée, 3 décimales)")
    r.add("fed.acc", f"{nombre(fed['Test_Accuracy'], 2)} %", f"{src05} :: Test_Accuracy (ligne fédérée)")
    r.add("fed.acc_arrondi", f"{nombre(fed['Test_Accuracy'], 1)} %", f"{src05} :: Test_Accuracy (ligne fédérée, 1 décimale)")
    r.add("fed.f1_cent", nombre(cent["Test_F1_macro"], 4), f"{src05} :: Test_F1_macro (ligne centralisée)")
    ratio = float(fed["Test_F1_macro"]) / float(cent["Test_F1_macro"])
    r.add("fed.ratio", nombre(ratio, 3), f"{src05} :: Test_F1_macro fédéré / Test_F1_macro centralisé")
    r.add("fed.ratio_pct", pct(ratio, 0), f"{src05} :: Test_F1_macro fédéré / Test_F1_macro centralisé (en %)")
    clients = {x["Client"] for x in _csv(f"{M}/05_per_client.csv")}
    r.add("fed.agents", nombre(len(clients)), f"{M}/05_per_client.csv :: nombre de valeurs distinctes de Client")
    # ------------------------------------------------------------------------------------ NB07 v2 (byzantin)
    crit = _json(f"{M}/07v2_critere_vote_v2.json")
    r.add("b.defense", crit["defense_vote_retenue"], f"{M}/07v2_critere_vote_v2.json :: defense_vote_retenue")
    syn = {(x["Scenario"], x["Defense"]): x for x in _csv(f"{M}/07v2_synthese.csv")}
    for sc in ("0att", "1att_sign_flip_r1", "1att_bruit_gaussien_r1", "2att_collusion_r1"):
        for d, k in (("FedAvg", "fedavg"), ("Vote_Confiance_v2", "v2")):
            x = syn[(sc, d)]
            r.add(f"b.{sc}.{k}", nombre(x["Test_F1_moyen"], 4),
                  f"{M}/07v2_synthese.csv :: {sc}, {d}, Test_F1_moyen")
        r.add(f"b.{sc}.graines", nombre(syn[(sc, "Vote_Confiance_v2")]["N_graines"]),
              f"{M}/07v2_synthese.csv :: {sc}, Vote_Confiance_v2, N_graines")
    cb = _json("src_fl/config_byzantin.json")
    r.add("b.k_commun", nombre(cb["attaques"]["sign_flip"]["facteur"]),
          "src_fl/config_byzantin.json :: attaques.sign_flip.facteur")
    # le mode presentation n'utilise plus de sign-flip ; la valeur citee par la section generee de l'ERRATA est
    # relue dans le fichier tel qu'il etait au commit de reference (git show, lecture seule). Si ce commit est absent
    # de l'historique : le fichier courant s'il existe, sinon la valeur deja publiee dans la section de l'ERRATA.
    try:
        git = subprocess.run(["git", "show", f"{COMMIT_FIX4B}:demo_lab/views/presentation.py"], cwd=ROOT,
                             capture_output=True, text=True, encoding="utf-8")
    except OSError:
        git = None
    pres = ROOT / "demo_lab/views/presentation.py"
    if git is not None and git.returncode == 0:
        m_k = re.search(r"^FL_K = ([0-9.]+)", git.stdout, re.M)
        src_k = f"demo_lab/views/presentation.py au commit FIX 4b {COMMIT_FIX4B} :: FL_K"
    elif pres.exists():
        m_k = re.search(r"^FL_K = ([0-9.]+)", pres.read_text(encoding="utf-8"), re.M)
        src_k = "demo_lab/views/presentation.py :: FL_K (commit de reference absent)"
    else:
        errata = (ROOT / "ERRATA_ET_PRECISIONS.md").read_text(encoding="utf-8")
        m_k = re.search(r"sign-flip ×([0-9]+)", errata.split(DEBUT, 1)[1].split(FIN, 1)[0])
        src_k = f"ERRATA_ET_PRECISIONS.md :: section generee (valeur publiee du commit {COMMIT_FIX4B}, absent de l'historique)"
    r.add("demo.k_presentation", nombre(float(m_k.group(1))), src_k)
    cfg7 = _json(f"{M}/07v2_config.json")
    r.add("b.n_configs", nombre(cfg7["n_configurations"]), f"{M}/07v2_config.json :: n_configurations")
    r.add("b.n_graines", nombre(len(cfg7["graines"])), f"{M}/07v2_config.json :: len(graines)")
    for sc in ("1att_bruit_gaussien_r1", "2att_collusion_r1", "1att_sign_flip_r1"):
        rel = f"results/byzantin_v2/runs/{sc}__Vote_Confiance_v2__s42.json"
        r.add(f"b.att.{sc}", ", ".join(_json(rel)["attaquants"]), f"{rel} :: attaquants")
    # ------------------------------------------------------------------------------------- runs Docker v2
    mem = _csv(f"{M}/fix3_memoire_conteneurs.csv")
    sc0 = mem[0]["scenario"]
    agents = {x["conteneur"] for x in mem if x["scenario"] == sc0 and x["conteneur"].startswith("v2-fix3-agent-")}
    r.add("sma.agents", nombre(len(agents)), f"{M}/fix3_memoire_conteneurs.csv :: conteneurs v2-fix3-agent-* ({sc0})")
    f3 = _json(f"{M}/fix3_resume.json")
    r.add("f3.validateurs", nombre(f3["validateurs_qbft"]), f"{M}/fix3_resume.json :: validateurs_qbft")
    r.add("f3.f_tolere", nombre(f3["f_tolere"]), f"{M}/fix3_resume.json :: f_tolere")
    r.add("f3.n_scenarios", nombre(len(f3["scenarios"])), f"{M}/fix3_resume.json :: len(scenarios)")
    n_ok = {k: sum(bool(s["criteres"][k]) for s in f3["scenarios"]) for k in f3["scenarios"][0]["criteres"]}
    for k, v in n_ok.items():
        r.add(f"f3.ok.{k}", nombre(v), f"{M}/fix3_resume.json :: scenarios[*].criteres.{k} (nombre de vrais)")
    for s in f3["scenarios"]:
        sc = s["scenario"]
        r.add(f"f3.{sc}.rounds", nombre(s["rounds_docker"]), f"{M}/fix3_resume.json :: {sc}.rounds_docker")
        r.add(f"f3.{sc}.f1_docker", nombre(s["test_f1"]["docker"], 4), f"{M}/fix3_resume.json :: {sc}.test_f1.docker")
        r.add(f"f3.{sc}.f1_sim", nombre(s["test_f1"]["simulation"], 4),
              f"{M}/fix3_resume.json :: {sc}.test_f1.simulation (NB07 v2)")
        r.add(f"f3.{sc}.f1_linux", nombre(s["simulation_linux"]["test_f1"], 4),
              f"{M}/fix3_resume.json :: {sc}.simulation_linux.test_f1")
        r.add(f"f3.{sc}.ecart_val", nombre(s["ecart_val_f1_max"], 3), f"{M}/fix3_resume.json :: {sc}.ecart_val_f1_max")
        d = s["rounds_detection_exclusion"]["docker"]
        r.add(f"f3.{sc}.detection", "—" if d["round_detection"] is None else f"R{d['round_detection']}",
              f"{M}/fix3_resume.json :: {sc}.rounds_detection_exclusion.docker.round_detection")
        r.add(f"f3.{sc}.exclusion", "—" if d["round_exclusion_tous"] is None else f"R{d['round_exclusion_tous']}",
              f"{M}/fix3_resume.json :: {sc}.rounds_detection_exclusion.docker.round_exclusion_tous")
        r.add(f"f3.{sc}.refus", nombre(s["messages_refuses"]), f"{M}/fix3_resume.json :: {sc}.messages_refuses")
        r.add(f"f3.{sc}.honnetes_exclus", nombre(s["honnetes_exclus"]), f"{M}/fix3_resume.json :: {sc}.honnetes_exclus")
    r.add("f3.refus_total", nombre(sum(s["messages_refuses"] for s in f3["scenarios"])),
          f"{M}/fix3_resume.json :: somme scenarios[*].messages_refuses")
    r.add("f3.honnetes_exclus_total", nombre(sum(s["honnetes_exclus"] for s in f3["scenarios"])),
          f"{M}/fix3_resume.json :: somme scenarios[*].honnetes_exclus")
    gas, tx, revert = defaultdict(int), defaultdict(int), 0
    for x in _csv(f"{M}/fix3_cout_blockchain.csv"):
        gas[x["scenario"]] += int(x["gas_total"])
        tx[x["scenario"]] += int(x["n_transactions"])
        revert += int(x["revert"])
    for sc in gas:
        r.add(f"f3.{sc}.gas_m", f"{nombre(gas[sc] / 1e6, 1)} M", f"{M}/fix3_cout_blockchain.csv :: somme gas_total ({sc})")
        r.add(f"f3.{sc}.tx", nombre(tx[sc]), f"{M}/fix3_cout_blockchain.csv :: somme n_transactions ({sc})")
    r.add("f3.revert", nombre(revert), f"{M}/fix3_cout_blockchain.csv :: somme revert")
    rounds = defaultdict(list)
    for x in _csv(f"{M}/fix3_cout_rounds.csv"):
        rounds[x["scenario"]].append(x)
    for sc, xs in rounds.items():
        r.add(f"f3.{sc}.t_round", f"{nombre(sum(float(x['t_round_s']) for x in xs) / len(xs))} s",
              f"{M}/fix3_cout_rounds.csv :: moyenne t_round_s ({sc})")
        r.add(f"f3.{sc}.part_bc", pct(sum(float(x["part_blockchain"]) for x in xs) / len(xs), 0),
              f"{M}/fix3_cout_rounds.csv :: moyenne part_blockchain ({sc})")
    # ---------------------------------------------------------------------------------- rapports ancres
    f4 = _json(f"{M}/fix4_fidelite_rapports_resume.json")
    r.add("f4.n", nombre(f4["n_alertes"]), f"{M}/fix4_fidelite_rapports_resume.json :: n_alertes")
    for t in ("gabarit", "llm"):
        x = f4["resume"][t]
        r.add(f"f4.{t}.conformes", pct(x["part_conformes_controle"]),
              f"{M}/fix4_fidelite_rapports_resume.json :: {t}.part_conformes_controle")
        r.add(f"f4.{t}.nv", pct(x["taux_non_verifiables_moyen"]),
              f"{M}/fix4_fidelite_rapports_resume.json :: {t}.taux_non_verifiables_moyen")
    # ---------------------------------------------------------------------------------- LLM v2
    c = _json(f"{M}/fix4c_resume.json")
    r.add("f4c.rapport_demo", c["rapport_demo"], f"{M}/fix4c_resume.json :: rapport_demo")
    r.add("f4c.criteres_ok", nombre(sum(bool(v) for v in c["criteres_llm_v2"].values())),
          f"{M}/fix4c_resume.json :: criteres_llm_v2 (nombre de vrais)")
    r.add("f4c.criteres_n", nombre(len(c["criteres_llm_v2"])), f"{M}/fix4c_resume.json :: len(criteres_llm_v2)")
    for t in ("gabarit", "llm", "llm_v2"):
        x = c["resume"][t]["60_alertes"]
        r.add(f"f4c.{t}.n", nombre(x["n"]), f"{M}/fix4c_resume.json :: resume.{t}.60_alertes.n")
        r.add(f"f4c.{t}.conformite", pct(x["conformite"]), f"{M}/fix4c_resume.json :: resume.{t}.60_alertes.conformite")
        r.add(f"f4c.{t}.mitre", pct(x["mitre_conforme"]), f"{M}/fix4c_resume.json :: resume.{t}.60_alertes.mitre_conforme")
        r.add(f"f4c.{t}.nv", pct(x["taux_non_verifiables_moyen"], 2),
              f"{M}/fix4c_resume.json :: resume.{t}.60_alertes.taux_non_verifiables_moyen")
        if x.get("duree_moyenne_s") is not None:
            r.add(f"f4c.{t}.duree", f"{nombre(x['duree_moyenne_s'])} s",
                  f"{M}/fix4c_resume.json :: resume.{t}.60_alertes.duree_moyenne_s")
    x = c["resume"]["llm_v2"]["60_alertes"]
    r.add("f4c.llm_v2.contenu", pct(x["part_contenu_llm_ok"]), f"{M}/fix4c_resume.json :: resume.llm_v2.60_alertes.part_contenu_llm_ok")
    r.add("f4c.llm_v2.playbook", pct(x["part_actions_playbook_moyenne"]),
          f"{M}/fix4c_resume.json :: resume.llm_v2.60_alertes.part_actions_playbook_moyenne")
    p = _json("config/llm_v2_provenance.json")
    r.add("f4c.base", p["base_model"], "config/llm_v2_provenance.json :: base_model")
    r.add("f4c.epoque", nombre(p["epoque_retenue"]), "config/llm_v2_provenance.json :: epoque_retenue")
    for b, v in p["selection_val"].items():
        r.add(f"f4c.val.{b}.c5", pct(v["part_critere5"]), f"config/llm_v2_provenance.json :: selection_val.{b}.part_critere5")
        r.add(f"f4c.val.{b}.n", nombre(v["n"]), f"config/llm_v2_provenance.json :: selection_val.{b}.n")
    # ------------------------------------------------------------------------------- NB09 v2 (si execute)
    f09 = ROOT / M / "09v2_resume.json"
    if f09.exists():
        n9 = _json(f"{M}/09v2_resume.json")
        for sc, v in n9["scenarios"].items():
            r.add(f"n9.{sc}.rounds_ok", nombre(v["rounds_conformes_hors_ligne"]),
                  f"{M}/09v2_resume.json :: {sc}.rounds_conformes_hors_ligne")
            r.add(f"n9.{sc}.rounds", nombre(v["n_rounds"]), f"{M}/09v2_resume.json :: {sc}.n_rounds")
            r.add(f"n9.{sc}.falsif_ok", nombre(v["falsifications_detectees"]),
                  f"{M}/09v2_resume.json :: {sc}.falsifications_detectees")
            r.add(f"n9.{sc}.falsif", nombre(v["falsifications"]), f"{M}/09v2_resume.json :: {sc}.falsifications")
            r.add(f"n9.{sc}.acl_acceptes", nombre(v["messages_acl"]["n_acceptes"]),
                  f"{M}/09v2_resume.json :: {sc}.messages_acl.n_acceptes")
            r.add(f"n9.{sc}.acl_refuses", nombre(v["messages_acl"]["n_refuses"]),
                  f"{M}/09v2_resume.json :: {sc}.messages_acl.n_refuses")
    return r
