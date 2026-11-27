"""Document docs/RESULTATS_XAI1000.md (XAI-1000) : genere a partir des fichiers de results/xai_1000 et des sorties de
NB08a v2 (lecture seule), par le gabarit docs/gabarits/RESULTATS_XAI1000.md ; aucun chiffre ecrit a la main.

    python -B docs/resultats_xai1000.py                       genere docs/RESULTATS_XAI1000.md
    python -B docs/resultats_xai1000.py --dossier D --doc F   autre dossier de resultats (essai) et autre document

Appele par notebooks/08f_xai_1000.ipynb (derniere cellule) et par docs/verifier_chiffres.py (verifier()).
Registre : cle -> (texte, source « fichier :: champ »), comme docs/chiffres_v2.py.
"""
import csv
import json
import sys
from pathlib import Path

sys.dont_write_bytecode = True
sys.path.insert(0, str(Path(__file__).resolve().parent))
import chiffres_v2 as C  # noqa: E402

ROOT = C.ROOT
GABARIT = C.GABARITS / "RESULTATS_XAI1000.md"
SORTIE = ROOT / "results" / "xai_1000"
DOC = ROOT / "docs" / "RESULTATS_XAI1000.md"
RESUME = "xai_1000_summary.json"
ENTETE = "<!-- Document généré par docs/resultats_xai1000.py (notebook 08f) à partir de docs/gabarits/RESULTATS_XAI1000.md " \
         "et des fichiers de results/xai_1000 : chiffres lus dans les fichiers. Ne pas modifier à la main. -->\n"


def _rel(p):
    p = Path(p).resolve()
    try:
        return p.relative_to(ROOT).as_posix()
    except ValueError:
        return p.as_posix()


def _csv(p):
    with open(p, encoding="utf-8", newline="") as h:
        return list(csv.DictReader(h))


def sci(x):
    return f"{float(x):.2e}".replace(".", ",")


def f(x, d=4):
    """Nombre au format francais ; NaN ou vide -> tiret."""
    if x is None or x == "" or (isinstance(x, float) and x != x):
        return "—"
    x = float(x)
    if x != x:
        return "—"
    return C.nombre(x, d) if d else C.nombre(x)


def pc(x, d=1):
    """Pourcentage ; vide ou NaN -> tiret."""
    if x is None or x == "" or float(x) != float(x):
        return "—"
    return C.pct(x, d)


def ic(lo, hi, d=4):
    return f"[{f(lo, d)} ; {f(hi, d)}]"


def valeur(cle, v):
    """Format generique d'une valeur du resume selon le nom de son champ."""
    nom = cle.rsplit(".", 1)[-1]
    if v is None:
        return "—"
    if isinstance(v, bool):
        return "oui" if v else "non"
    if isinstance(v, str):
        return v
    if isinstance(v, list):
        if all(isinstance(x, str) for x in v):
            return ", ".join(v) if v else "aucune"
        if len(v) == 2 and all(isinstance(x, (int, float)) or x is None for x in v):
            return ic(v[0], v[1])
        return "; ".join(valeur(cle, x) for x in v)
    if isinstance(v, int):
        return C.nombre(v)
    if cle == "seuils.freq_topk":
        return C.pct(v, 0)
    if cle.startswith("seuils."):
        return C.nombre(v, 2)
    if nom.startswith("duree") and nom.endswith("_s"):
        return f"{f(v, 0 if v >= 100 else 1)} s"
    if nom.endswith("duree_min"):
        return f"{f(v, 1)} min"
    if nom == "p" or nom.startswith("p_"):
        return sci(v)
    if nom.startswith("part"):
        return pc(v)
    if nom.startswith("fraction"):
        return sci(v)
    return f(v, 4)


def _aplatir(d, prefixe=""):
    for k, v in d.items():
        cle = f"{prefixe}.{k}" if prefixe else k
        if isinstance(v, dict):
            yield from _aplatir(v, cle)
        else:
            yield cle, v


def _table(entetes, lignes):
    t = ["| " + " | ".join(entetes) + " |", "|" + "|".join("---" for _ in entetes) + "|"]
    t += ["| " + " | ".join(str(c) for c in l) + " |" for l in lignes]
    return "\n".join(t)


def registre(dossier=SORTIE):
    """Registre des chiffres du document, lus dans les fichiers de `dossier` et les sorties 08v2 (lecture seule)."""
    dossier = Path(dossier)
    r = C.Registre()
    src = _rel(dossier / RESUME)
    res = json.loads((dossier / RESUME).read_text(encoding="utf-8"))
    for cle, v in _aplatir(res):
        if isinstance(v, list) and any(isinstance(x, dict) for x in v):
            continue                                          # listes de lignes : tables ci-dessous
        r.add(f"s.{cle}", valeur(cle, v), f"{src} :: {cle}")
    D = lambda nom: _rel(dossier / nom)  # noqa: E731

    # reproductibilite : controles du § 2 (resume)
    r.add("t.repro", _table(["Contrôle", "Résultat", "Détail"],
                            [(c["nom"], c["statut"], c["detail"] or "—") for c in res["reproductibilite"]["controles"]]),
          f"{src} :: reproductibilite.controles")

    # classements SHAP et PFI (39 features)
    sh = {x["Feature"]: x for x in _csv(dossier / "xai_1000_shap_ranking.csv")}
    pf = {x["Feature"]: x for x in _csv(dossier / "xai_1000_pfi.csv")}
    lignes = sorted(sh, key=lambda k: int(sh[k]["rang"]))
    r.add("t.classements", _table(
        ["Feature", "Rang SHAP", "Importance SHAP", "Rang PFI", "PFI (baisse de F1)", "PFI écart-type"],
        [(k, sh[k]["rang"], f(sh[k]["importance"], 6), pf[k]["rang"], f(pf[k]["PFI_mean_drop"], 6),
          f(pf[k]["PFI_std_drop"], 6)) for k in lignes]),
        f"{D('xai_1000_shap_ranking.csv')} et {D('xai_1000_pfi.csv')}")

    # frequences Top-K
    fq = _csv(dossier / "xai_1000_topk_frequences.csv")
    fq = sorted(fq, key=lambda x: (-float(x["freq_top10_shap"]), -float(x["freq_top10_pfi"]), x["Feature"]))
    fq = [x for x in fq if max(float(x["freq_top20_shap"]), float(x["freq_top20_pfi"])) > 0]
    r.add("t.topk", _table(["Feature", "Top-10 SHAP", "Top-10 PFI", "Top-20 SHAP", "Top-20 PFI"],
                           [(x["Feature"], pc(x["freq_top10_shap"]), pc(x["freq_top10_pfi"]),
                             pc(x["freq_top20_shap"]), pc(x["freq_top20_pfi"])) for x in fq]),
          f"{D('xai_1000_topk_frequences.csv')}")

    # groupes
    gr = _csv(dossier / "xai_1000_ecs_groupes.csv")
    r.add("t.groupes", _table(
        ["Groupe", "Classes", "Fenêtres", "ECS_groupe (SHAP groupe / PFI globale)", "IC95 percentile", "IC95 BCa",
         "NB08a v2 (300 fenêtres, anciens groupes)", "Classes NB08a v2", "300 fenêtres, groupes corrigés"],
        [(x["groupe"], x["n_classes"], x["n_fenetres"], f(x["ecs"]), ic(x["ic_bas"], x["ic_haut"]),
          ic(x["bca_bas"], x["bca_haut"]), f(x["ecs_08v2"]), x["n_classes_08v2"], f(x["ecs_300_groupes_corriges"]))
         for x in gr]), f"{D('xai_1000_ecs_groupes.csv')}")
    gc = _csv(dossier / "xai_1000_groups.csv")
    r.add("t.groupes_def", _table(["Groupe", "Classes"],
                                  [(g, ", ".join(x["classe"] for x in gc if x["groupe"] == g))
                                   for g in dict.fromkeys(x["groupe"] for x in gc)]), f"{D('xai_1000_groups.csv')}")

    # attention
    at = _csv(dossier / "xai_1000_attention_entropy.csv")
    seuil = res["seuils"]["n_min_classe"]
    r.add("t.attention", _table(
        ["Classe", "n", "Entropie du profil moyen (bits)", "Entropie normalisée", "Entropie moyenne par fenêtre",
         "Pas max", "Poids max"],
        [(x["classe"] + (" *" if int(x["n"]) < seuil else ""), x["n"], f(x["entropie_profil_moyen"]),
          f(x["entropie_normalisee"]), f(x["entropie_moyenne_par_fenetre"]), f"T{x['pas_max']}", f(x["poids_max"]))
         for x in at]), f"{D('xai_1000_attention_entropy.csv')}")

    # fidelite globale
    fg = _csv(dossier / "xai_1000_fidelity_global.csv")
    r.add("t.fid_globale", _table(
        ["Classement", "K", "F1 sans masque", "F1 masque SHAP", "F1 masque aléatoire (écart-type)", "SHAP_drop",
         "Random_drop", "Ratio"],
        [(x["classement"], x["K"], f(x["F1_no_mask"]), f(x["F1_SHAP_mask"]),
          f"{f(x['F1_random_mask'])} ({f(x['F1_random_std'])})", f(x["SHAP_drop"]), f(x["Random_drop"]),
          f(x["ratio"])) for x in fg]), f"{D('xai_1000_fidelity_global.csv')}")

    # fidelite locale
    fl = _csv(dossier / "xai_1000_fidelity_local.csv")
    r.add("t.fid_locale", _table(
        ["Ensemble", "k", "n", "Baisse top-k", "Baisse hasard", "Ratio", "SHAP > hasard", "Part", "IC95 Wilson"],
        [(x["ensemble"], x["k"], x["n"], f(x["baisse_topk_moyenne"]), f(x["baisse_aleatoire_moyenne"]), f(x["ratio"]),
          x["n_topk_superieure"], pc(x["part_topk_superieure"]), f"[{pc(x['wilson_bas'])} ; {pc(x['wilson_haut'])}]")
         for x in fl]), f"{D('xai_1000_fidelity_local.csv')}")

    # exemples
    ex = json.loads((dossier / "xai_1000_exemples.json").read_text(encoding="utf-8"))
    lignes = []
    for e in ex["exemples"]:
        top = " ; ".join(f"{t['feature']} ({t['signe']}{f(abs(t['shap']), 6)})" for t in e["top5"])
        lignes.append((e["alerte"], e["role"], e["classe_reelle"], e["classe_predite"], f(e["score"]), top,
                       f"T{e['pas_attention_max']}", f(e["poids_attention_max"])))
    r.add("t.exemples", _table(["Alerte", "Cas", "Classe réelle", "Classe prédite", "Score",
                                "Top 5 SHAP (signe et valeur)", "Pas d'attention max", "Poids"], lignes),
          f"{D('xai_1000_exemples.json')} (lu dans results/metrics/08v2_explications_alertes.json)")

    # comparaison avec NB08a v2
    cp = res["comparaison"]
    r.add("t.comparaison", _table(["Mesure", "NB08a v2", "XAI-1000"],
                                  [(x["mesure"], valeur(x["format"], x["nb08a_v2"]), valeur(x["format"], x["xai_1000"]))
                                   for x in cp]), f"{src} :: comparaison")

    # reponses aux 7 questions (regles du § 13 du protocole)
    q = res["questions"]
    r.add("q.ecs_dans_ic", "est dans" if q["ecs_08v2_dans_ic"] else "n'est pas dans", f"{src} :: questions.ecs_08v2_dans_ic")
    r.add("q.significatif", "significative selon la règle fixée" if q["significatif"] else
          "non significative selon la règle fixée", f"{src} :: questions.significatif")
    r.add("q.mode", "**Essai : chiffres non valables (sous-échantillon, B réduit).**\n\n" if res["essai"] else "",
          f"{src} :: essai")
    return r


def generer(dossier=SORTIE):
    reg = registre(dossier)
    return ENTETE + C.rendre(GABARIT.read_text(encoding="utf-8"), reg).rstrip("\n") + "\n", reg


def verifier(dossier=SORTIE, doc=DOC):
    """Erreurs (liste vide si OK) : gabarit sans chiffre ecrit a la main ; document identique a la generation
    d'aujourd'hui a partir des fichiers ; chaque nombre de sa prose est la valeur d'une entree du registre."""
    gab = GABARIT.read_text(encoding="utf-8")
    erreurs = []
    a_la_main = C.nombres(C._PLACE.sub(" ", gab))
    if a_la_main:
        erreurs.append(f"gabarit RESULTATS_XAI1000.md : nombre(s) écrit(s) à la main : {a_la_main[:10]}")
    attendu, reg = generer(dossier)
    actuel = Path(doc).read_text(encoding="utf-8") if Path(doc).exists() else None
    if actuel != attendu:
        erreurs.append(f"{_rel(doc)} : absent ou pas à jour avec {_rel(dossier)} (relancer la dernière cellule de 08f)")
    valeurs = {n for k in C.cles(gab) if k in reg.e for n in C.nombres(reg[k])} | \
              {reg[k] for k in C.cles(gab) if k in reg.e}
    orphelins = [x for x in C.nombres(actuel or "") if x not in valeurs]
    if orphelins:
        erreurs.append(f"{_rel(doc)} : nombre(s) sans source dans le registre : {orphelins[:10]}")
    return erreurs, len(C.nombres(actuel or "")), len(C.cles(gab))


def main(argv):
    dossier, doc = SORTIE, DOC
    if "--dossier" in argv:
        dossier = Path(argv[argv.index("--dossier") + 1])
    if "--doc" in argv:
        doc = Path(argv[argv.index("--doc") + 1])
    texte, reg = generer(dossier)
    Path(doc).write_text(texte, encoding="utf-8", newline="\n")
    print(f"OK — {_rel(doc)} ({len(C.cles(GABARIT.read_text(encoding='utf-8')))} clés du registre)")


if __name__ == "__main__":
    main(sys.argv[1:])
