"""
Guided demonstration of the console: the steps are announced by a banner; « Étape suivante ▶ » moves to the
next step and opens its page; the page runs the step's action once (guide.pending -> action -> guide.done), with the
same functions as its buttons. State: st.session_state["guide"] = {"step": i, "done": bool} or absent.
"""
from demo_lab.core import state as S

STEPS = (
    ("p1", "start", "Trafic IoT en flux",
     "Page 1. Des fenêtres réelles de CICIoT2023 arrivent une à une ; le modèle les classe à l'instant."),
    ("p1", "inject", "Injection d'une attaque DDoS",
     "Des fenêtres DDoS rejoignent le flux, un repère marque le moment sur le graphe, et les alertes entrent dans le tableau."),
    ("p1", "analyze", "Alerte épinglée et explication",
     "Une alerte reste épinglée dans l'enquête : la détection, puis SHAP, qui explique la décision."),
    ("p1", "report", "Rapport de l'analyste SOC",
     "Le LLM v2 rédige le rapport section par section (DETECT écrit par le code à partir des faits vérifiés) ; "
     "gabarit v2 si son serveur ne répond pas."),
    ("p3", "run", "Système en production : le run réel",
     "Page 2. Le vrai système : le run en cours ou le dernier terminé. Chaque round est entraîné, voté, décidé par le contrat, agrégé, scellé dans un bloc et vérifié."),
    ("p3", "scores", "Scores et confiance",
     "F1 macro et ACC du modèle global, round par round ; la confiance de chaque agent, lue dans chaque bloc, et les tricheurs qui passent sous le seuil."),
    ("p3", "decision", "Décision du contrat",
     "L'évaluation croisée et le consensus du round de l'exclusion : chaque vote, la majorité requise, la décision et la confiance."),
    ("p3", "network", "Réseau",
     "Les transferts de chaque phase : messages FIPA-ACL signés, poids par Redis, transactions vers le contrat, blocs entre validateurs."),
    ("p3", "block", "Preuve blockchain",
     "Le détail d'un bloc : hash, racine de Merkle, modèle global, ancrage Besu et vérification on-chain, comparée au contrat sans aucune action."),
    ("p3", "tamper", "Tentative de falsification",
     "Un fraudeur remonte la confiance d'un tricheur et recalcule le hash du bloc : la fraude est détectée sur la copie, le registre d'origine reste intact."),
)
PAGES = {"p1": S.PAGE1, "p3": S.PAGE3}
# bricks of the presentation banner, in the order of the steps
BRICKS = (("SOC", "Flux d'alertes"), ("IA", "Explication"), ("Rapport", "Rapport d'incident"),
          ("Production", "Système réel, preuve Besu"))
BRICK_OF_STEP = (0, 0, 1, 2, 3, 3, 3, 3, 3, 3)


def start(ss) -> str:
    """Clears the console and starts at step 1; returns the page to open."""
    S.reset(ss)
    ss["guide"] = {"step": 0, "done": False}
    return PAGES[STEPS[0][0]]


def current(ss):
    g = ss.get("guide")
    return None if not g else (g["step"], STEPS[g["step"]])


def pending(ss, page: str):
    """Action of the current step if it belongs to `page` and has not run yet, else None."""
    g = ss.get("guide")
    if not g or g["done"] or STEPS[g["step"]][0] != page:
        return None
    return STEPS[g["step"]][1]


def done(ss) -> None:
    if ss.get("guide"):
        ss["guide"]["done"] = True


def advance(ss):
    """Next step; returns its page, or None at the end (guide closed)."""
    g = ss.get("guide")
    if not g:
        return None
    if g["step"] + 1 >= len(STEPS):
        ss.pop("guide", None)
        return None
    ss["guide"] = {"step": g["step"] + 1, "done": False}
    return PAGES[STEPS[g["step"] + 1][0]]


def stop(ss) -> None:
    ss.pop("guide", None)
