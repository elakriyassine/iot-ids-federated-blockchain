"""PAGE 4 — Système v2: model of the demos, explanation of the displayed instance, incident report chosen by
rapport_demo (hybrid report of the LLM v2, or templates shown as such), multi-agent system of the Docker v2 runs (replayed
from their files) and verification of the run (offline recomputation, then the v2 chain on click)."""
from demo_soc.components import v2_page
from demo_soc.components.layout import page_header

page_header("PAGE 4 · v2", "Système v2 — modèle, rapport hybride, multi-agents",
            "Modèle de la démo, explication de l'instance affichée, rapport d'incident, run multi-agents et preuve.")
v2_page.render("ds")
