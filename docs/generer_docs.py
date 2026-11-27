"""Genere les documents de la v2 a partir des gabarits docs/gabarits/*.md et du registre docs/chiffres_v2.py (chiffres
LUS dans les fichiers de resultats, jamais ecrits a la main).

    python -B docs/generer_docs.py            (depuis la racine de la v2)

Documents complets : README.md, docs/ONE_PAGER.md, docs/GUIDE_SOUTENANCE.md. Sections ajoutees (entre deux
marqueurs, a la fin du document si absentes, aucun texte existant supprime) : ERRATA_ET_PRECISIONS.md,
docker/GUIDE_RUN_V2.md. A relancer apres NB09 v2 (results/metrics/09v2_resume.json) ; puis
python -B docs/verifier_chiffres.py.
"""
import sys
from pathlib import Path

sys.dont_write_bytecode = True
sys.path.insert(0, str(Path(__file__).resolve().parent))
import chiffres_v2 as C  # noqa: E402

ENTETE = "<!-- Document généré par docs/generer_docs.py à partir de docs/gabarits/{} : chiffres lus dans les fichiers " \
         "de résultats (docs/chiffres_v2.py). Ne pas modifier à la main : modifier le gabarit puis régénérer. -->\n"


def contenu_attendu(nom, reg, actuel=None):
    """Contenu du document cible apres generation (actuel : contenu present, pour les sections)."""
    doc, mode = C.CIBLES[nom]
    texte = C.rendre((C.GABARITS / nom).read_text(encoding="utf-8"), reg).rstrip("\n") + "\n"
    if mode == "complet":
        return ENTETE.format(nom) + texte
    bloc = f"{C.DEBUT}\n{texte}{C.FIN}\n"
    actuel = actuel or ""
    if C.DEBUT in actuel and C.FIN in actuel:
        avant, reste = actuel.split(C.DEBUT, 1)
        apres = reste.split(C.FIN, 1)[1].lstrip("\n")
        return avant + bloc + (("\n" + apres) if apres else "")
    return actuel.rstrip("\n") + "\n\n" + bloc


def lire(doc):
    p = C.ROOT / doc
    return p.read_text(encoding="utf-8") if p.exists() else None


def main():
    reg = C.registre()
    for nom, (doc, _) in C.CIBLES.items():
        nouveau = contenu_attendu(nom, reg, lire(doc))
        p = C.ROOT / doc
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(nouveau, encoding="utf-8", newline="\n")
        print(f"OK — {doc} ({'document complet' if C.CIBLES[nom][1] == 'complet' else 'section FIX 4b'}, "
              f"{len(C.cles((C.GABARITS / nom).read_text(encoding='utf-8')))} chiffres du registre)")


if __name__ == "__main__":
    main()
