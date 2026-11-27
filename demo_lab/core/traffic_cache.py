"""
Windows of the TEST split well and badly classified by the model of the demos, computed once and kept in a dated cache.

    python -B -m demo_lab.core.traffic_cache        (from the root of the project, env_v2): writes demo_lab/config/fenetres_classees.json

Every TEST window is classified by resources.predict_window, the very function of the live stream, one window at a time. The cache keeps, for
each class, its number of windows and the windows the model classifies in another class (index, predicted class). It names the model (file and
SHA-256 of config/modele_demo.json, SHA-256 recomputed by the loader of the dashboard) and the data (SHA-256 of X_test and y_test). load() refuses a
cache whose model or data differ: no fallback. The console never writes it.
"""
import datetime
import hashlib
import json
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parents[2]
CONFIG = ROOT / "demo_lab" / "config" / "trafic_demo.json"
MODEL_CONFIG = ROOT / "config" / "modele_demo.json"


def config() -> dict:
    return json.loads(CONFIG.read_text(encoding="utf-8"))


def cache_path() -> Path:
    return ROOT / config()["cache"]


def data_sha(X, y) -> dict:
    """SHA-256 of the TEST windows and of their labels, as loaded by the console."""
    def sha(a):
        a = np.ascontiguousarray(a)
        return hashlib.sha256(str((a.dtype.str, a.shape)).encode() + a.tobytes()).hexdigest()
    return {"sha256_X": sha(X), "sha256_y": sha(np.asarray(y).astype(np.int64))}


def build(bundle: dict, predict) -> dict:
    """predict(i) = resources.predict_window(bundle, i). Returns the content of the cache."""
    model = json.loads(MODEL_CONFIG.read_text(encoding="utf-8"))
    if bundle["info"]["sha256"] != model["sha256"]:
        raise ValueError("le modèle chargé n'est pas celui de config/modele_demo.json")
    y, classes = np.asarray(bundle["y"]).astype(int), bundle["classes"]
    out = {c: {"fenetres": int((y == i).sum()), "mal_classees": []} for i, c in enumerate(classes)}
    for i in range(len(y)):
        d = predict(i)
        true = classes[int(y[i])]
        if d["class_name"] != true:
            out[true]["mal_classees"].append([i, d["class_name"]])
    return {"cree_le": datetime.datetime.now().isoformat(timespec="seconds"),
            "outil": "demo_lab/core/traffic_cache.py : resources.predict_window, fenêtre par fenêtre",
            "modele": {"fichier": model["fichier"], "sha256": model["sha256"], "source": "config/modele_demo.json"},
            "donnees": {"jeu": "TEST", "fenetres": int(len(y)), **data_sha(bundle["X"], y)},
            "classes": out}


def load(bundle: dict) -> dict:
    """{wrong: {class: indices badly classified}, right: {class: number of windows well classified}, meta}. ValueError if the cache is not the
    one of the model and the data loaded now."""
    raw = json.loads(cache_path().read_text(encoding="utf-8"))
    model = json.loads(MODEL_CONFIG.read_text(encoding="utf-8"))
    if not raw["modele"]["sha256"] == model["sha256"] == bundle["info"]["sha256"]:
        raise ValueError("cache des fenêtres : modèle différent de config/modele_demo.json")
    y = np.asarray(bundle["y"]).astype(int)
    if {k: raw["donnees"][k] for k in ("sha256_X", "sha256_y")} != data_sha(bundle["X"], y):
        raise ValueError("cache des fenêtres : données TEST différentes")
    classes = bundle["classes"]
    if set(raw["classes"]) != set(classes):
        raise ValueError("cache des fenêtres : classes différentes")
    wrong = {c: np.array(sorted(i for i, _ in raw["classes"][c]["mal_classees"]), dtype=int) for c in classes}
    for k, c in enumerate(classes):
        if raw["classes"][c]["fenetres"] != int((y == k).sum()) or (len(wrong[c]) and not np.all(y[wrong[c]] == k)):
            raise ValueError(f"cache des fenêtres : classe {c} différente")
    right = {c: raw["classes"][c]["fenetres"] - len(wrong[c]) for c in classes}
    return {"wrong": wrong, "right": right, "predicted": {int(i): p for c in classes for i, p in raw["classes"][c]["mal_classees"]},
            "meta": {k: raw[k] for k in ("cree_le", "outil", "modele", "donnees")}}


if __name__ == "__main__":
    import sys
    import time
    if str(ROOT) not in sys.path:
        sys.path.insert(0, str(ROOT))
    from demo_lab.core import resources as res
    b = res.ids_bundle()
    t0 = time.time()
    content = build(b, lambda i: res.predict_window(b, i))
    path = cache_path()
    path.write_text(json.dumps(content, ensure_ascii=False, indent=1) + "\n", encoding="utf-8", newline="\r\n")
    n_wrong = sum(len(x["mal_classees"]) for x in content["classes"].values())
    print(f"{path.relative_to(ROOT)} : {content['donnees']['fenetres']} fenêtres, {n_wrong} mal classées, {time.time() - t0:.0f} s")
