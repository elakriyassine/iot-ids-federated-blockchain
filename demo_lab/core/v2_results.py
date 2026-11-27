"""
Results of the v2 read by demo_lab — pure readers, nothing written, no fallback value.

  - NB08a v2 (results/metrics/08v2_artefacts.npz + 08v2_shap_config.json): global SHAP, PFI, mean attention per
    class, fidelity and SHAP / PFI Spearman (ECS), computed on the model of config/modele_demo.json — the SAME model as
    the LIVE detection. Returned as the dict read by demo_soc.services.xai_service (same keys as the NB08a v1 artefact),
    after checking that the explained model is the model of the demos (SHA-256);
  - NB04 (results/metrics/04_main_mscnn_test_metrics.json): TEST F1 of each class for the model of the demos (checkpoint
    SHA-256 checked), used to choose the injectable classes of the console (core/traffic.py);
  - Docker run costs (fix3_cout_*): gas per transaction type and share of the blockchain in a round.
"""
import json
from pathlib import Path

import numpy as np

NB08A_V2_NPZ = "results/metrics/08v2_artefacts.npz"
NB08A_V2_CONFIG = "results/metrics/08v2_shap_config.json"
NB04_METRICS = "results/metrics/04_main_mscnn_test_metrics.json"
MODEL_CONFIG = "config/modele_demo.json"
RATIO_FLOOR = 1e-6                 # NB08a: ratio = shap_drop / max(rand_drop, 1e-6)


def _json(root: Path, rel: str) -> dict:
    return json.loads((Path(root) / rel).read_text(encoding="utf-8"))


def model_sha(root: Path) -> str:
    return _json(root, MODEL_CONFIG)["sha256"]


def nb08a_v2(root: Path) -> dict:
    """NB08a v2 artefact in the xai_service format. ValueError if it explains another model than the demo's."""
    cfg = _json(root, NB08A_V2_CONFIG)
    sha = model_sha(root)
    if cfg["modele"]["sha256"] != sha:
        raise ValueError(f"NB08a v2 explique {cfg['modele']['fichier']} ({cfg['modele']['sha256'][:12]}…), pas le "
                         f"modèle de la démo ({sha[:12]}…)")
    with np.load(Path(root) / NB08A_V2_NPZ, allow_pickle=False) as z:
        art = {k: z[k] for k in ("feature_importance_shap", "feature_importance_pfi", "attention_by_class",
                                 "attention_entropy")}
        art["feature_names"] = [str(n) for n in z["feature_names"]]
        art["class_names"] = [str(n) for n in z["class_names"]]
    art["fidelity_results"] = [{"K": int(r["K"]), "F1_no_mask": r["F1_no_mask"], "F1_SHAP_mask": r["F1_SHAP_mask"],
                                "F1_random_mask": r["F1_random_mask"],
                                "Ratio": r["SHAP_drop"] / max(r["Random_drop"], RATIO_FLOOR)}
                               for r in cfg["fidelite_globale"]]
    art["ecs_global"] = cfg["spearman_shap_pfi"]["global"]
    art["ecs_by_group"] = dict(cfg["spearman_shap_pfi"]["par_groupe"])
    art["model_file"], art["model_sha256"] = cfg["modele"]["fichier"], cfg["modele"]["sha256"]
    art["config"] = cfg
    return art


def class_f1_test(root: Path, classes) -> dict:
    """{class: TEST F1} of NB04 for the model of the demos. ValueError if the checkpoint is another model or a class
    is missing."""
    r = _json(root, NB04_METRICS)
    if r["checkpoint_sha256"] != model_sha(root):
        raise ValueError(f"{NB04_METRICS} : checkpoint {r['checkpoint_sha256'][:12]}… ≠ modèle de la démo")
    rep = r["classification_report"]
    missing = [c for c in classes if c not in rep]
    if missing:
        raise ValueError(f"classes absentes de {NB04_METRICS} : {missing}")
    return {c: float(rep[c]["f1-score"]) for c in classes}


COST_TX = "results/metrics/fix3_cout_blockchain.csv"
COST_ROUNDS = "results/metrics/fix3_cout_rounds.csv"


def blockchain_costs(root: Path, scenario: str) -> dict:
    """Gas per transaction type (mean over the rounds) and share of the blockchain in a round, for one Docker v2 run
    (read in fix3_cout_blockchain.csv / fix3_cout_rounds.csv)."""
    import csv
    with open(Path(root) / COST_TX, encoding="utf-8", newline="") as f:
        tx = [r for r in csv.DictReader(f) if r["scenario"] == scenario]
    with open(Path(root) / COST_ROUNDS, encoding="utf-8", newline="") as f:
        rounds = [r for r in csv.DictReader(f) if r["scenario"] == scenario]
    by_type = {}
    for r in tx:
        d = by_type.setdefault(r["type_transaction"], {"n": 0, "gas": 0})
        d["n"] += int(r["n_transactions"])
        d["gas"] += int(r["gas_total"])
    types = sorted(((t, d["gas"] / d["n"], d["n"]) for t, d in by_type.items()), key=lambda x: -x[1])
    shares = [float(r["part_blockchain"]) for r in rounds]
    return {"types": types, "share_mean": float(np.mean(shares)), "n_rounds": len(rounds),
            "tx_per_round": float(np.mean([int(r["n_transactions"]) for r in rounds])),
            "sources": (COST_TX, COST_ROUNDS)}


PFI_CSV = "results/metrics/08v2_pfi_results.csv"


def pfi_v2(root: Path) -> list:
    """[(feature, mean drop of F1-macro, std)] of NB08a v2 (permutation importance), most important first."""
    import csv
    with open(Path(root) / PFI_CSV, encoding="utf-8", newline="") as f:
        rows = [(r["Feature"], float(r["PFI_mean_drop"]), float(r["PFI_std_drop"])) for r in csv.DictReader(f)]
    return sorted(rows, key=lambda r: -r[1])


XAI1000_CONFIG = "results/xai_1000/xai_1000_config.json"
XAI1000_ECS = "results/xai_1000/xai_1000_ecs.json"
XAI1000_ECS_GROUPS = "results/xai_1000/xai_1000_ecs_groupes.csv"
XAI1000_CI = ("ic95_percentile", "IC95 percentile")   # CI used by the decision rules of the protocol (§ 13, points 1, 3)


def xai1000_ecs(root: Path) -> dict:
    """SHAP / PFI Spearman (ECS) of XAI-1000 (08f, 1 000 common TEST windows, corrected groups): global value, its
    percentile CI95 (paired bootstrap), value per group and number of windows. ValueError if XAI-1000 explains another
    model than the demo's."""
    import csv
    cfg = _json(root, XAI1000_CONFIG)
    if cfg["modele"]["sha256"] != model_sha(root):
        raise ValueError(f"XAI-1000 explique {cfg['modele']['fichier']} ({cfg['modele']['sha256'][:12]}…), pas le "
                         f"modèle de la démo")
    ec = _json(root, XAI1000_ECS)
    with open(Path(root) / XAI1000_ECS_GROUPS, encoding="utf-8", newline="") as f:
        groups = {r["groupe"]: float(r["ecs"]) for r in csv.DictReader(f)}
    key, name = XAI1000_CI
    return {"global": float(ec["ecs_same_1000"]), "ci": tuple(float(x) for x in ec[key]), "ci_name": name,
            "B": int(ec["B"]), "n": int(ec["n_fenetres"]), "by_group": groups,
            "sources": (XAI1000_ECS, XAI1000_ECS_GROUPS)}


def nb08a_v2_shap_windows(root: Path) -> int:
    """Number of windows explained by SHAP in NB08a v2 (08v2_shap_config.json)."""
    return int(_json(root, NB08A_V2_CONFIG)["shap"]["expliquees"])
