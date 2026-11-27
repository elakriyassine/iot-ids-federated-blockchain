"""Verifie que chaque chiffre des documents de la v2 existe dans un fichier de resultats.

    python -B docs/verifier_chiffres.py            controles, derniere ligne « RESULTAT : OK » ou « RESULTAT : NON »
    python -B docs/verifier_chiffres.py --liste    chiffres utilises, avec leur fichier source

Controles :
  1. gabarits (docs/gabarits/*.md) : aucun nombre ecrit a la main dans la prose (hors code, commandes, noms propres
     comme NIST SP 800-61r3) ; tout chiffre passe par une cle {{...}} du registre docs/chiffres_v2.py ;
  2. registre : chaque cle utilisee existe et est relue maintenant dans son fichier source ;
  3. documents generes (README.md, docs/ONE_PAGER.md, docs/GUIDE_SOUTENANCE.md, sections generees de
     ERRATA_ET_PRECISIONS.md et docker/GUIDE_RUN_V2.md) : identiques a la generation d'aujourd'hui (donc a jour avec
     les fichiers de resultats), et chaque nombre de leur prose est la valeur d'une entree du registre ;
  4. XAI-1000 (docs/RESULTATS_XAI1000.md, gabarit docs/gabarits/RESULTATS_XAI1000.md, registre
     docs/resultats_xai1000.py) : memes controles a partir de results/xai_1000, si NB08f a ete execute
     (xai_1000_summary.json present) ; --xai1000 DOSSIER DOC : autre dossier et document (essai).
Lecture seule.
"""
import sys
from pathlib import Path

sys.dont_write_bytecode = True
sys.path.insert(0, str(Path(__file__).resolve().parent))
import chiffres_v2 as C  # noqa: E402
import generer_docs as G  # noqa: E402


def main(argv):
    reg = C.registre()
    erreurs, utilisees, n_nombres = [], set(), 0
    for nom, (doc, mode) in C.CIBLES.items():
        gab = (C.GABARITS / nom).read_text(encoding="utf-8")
        a_la_main = C.nombres(C._PLACE.sub(" ", gab))
        if a_la_main:
            erreurs.append(f"{nom} : nombre(s) écrit(s) à la main dans le gabarit : {a_la_main[:10]}")
        try:
            attendu = G.contenu_attendu(nom, reg, G.lire(doc))
        except KeyError as e:
            erreurs.append(f"{nom} : {e}")
            continue
        utilisees |= set(C.cles(gab)) & set(reg.e)
        actuel = G.lire(doc)
        if actuel != attendu:
            erreurs.append(f"{doc} : pas à jour avec les fichiers de résultats (relancer python -B docs/generer_docs.py)")
        partie = actuel or ""
        if mode == "section" and C.DEBUT in partie:
            partie = partie.split(C.DEBUT, 1)[1].split(C.FIN, 1)[0]
        valeurs = {n for k in C.cles(gab) if k in reg.e for n in C.nombres(reg[k])} | \
                  {reg[k] for k in C.cles(gab) if k in reg.e}
        trouves = C.nombres(partie)
        n_nombres += len(trouves)
        orphelins = [x for x in trouves if x not in valeurs]
        if orphelins:
            erreurs.append(f"{doc} : nombre(s) sans source dans le registre : {orphelins[:10]}")
        print(f"{'OK' if not orphelins and actuel == attendu else 'NON'} — {doc} : {len(trouves)} nombre(s) dans la "
              f"prose, tous lus dans un fichier de résultats" if not orphelins else f"NON — {doc}")
    import resultats_xai1000 as RX
    dossier, doc = RX.SORTIE, RX.DOC
    if "--xai1000" in argv:
        i = argv.index("--xai1000")
        dossier, doc = Path(argv[i + 1]), Path(argv[i + 2])
    if (dossier / RX.RESUME).exists():
        e, n, k = RX.verifier(dossier, doc)
        erreurs += [f"XAI-1000 : {x}" for x in e]
        n_nombres += n
        print(f"{'OK' if not e else 'NON'} — {RX._rel(doc)} : {n} nombre(s) dans la prose, {k} clés du registre XAI-1000, "
              f"tous lus dans {RX._rel(dossier)}")
    else:
        print(f"— {RX._rel(doc)} : non vérifié (NB08f non exécuté, {RX._rel(dossier / RX.RESUME)} absent)")
    if "--liste" in argv:
        print("\nclé | valeur | source")
        for k in sorted(utilisees):
            print(f"{k} | {reg[k]} | {reg.e[k][1]}")
    for e in erreurs:
        print("NON — " + e)
    print(f"{len(utilisees)} chiffres du registre utilisés, {n_nombres} nombres vérifiés dans les documents")
    print("RESULTAT : " + ("OK" if not erreurs else "NON"))
    return 0 if not erreurs else 1


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
