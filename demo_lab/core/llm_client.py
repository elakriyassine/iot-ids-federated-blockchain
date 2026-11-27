"""
Client of the LIVE LLM server (demo_lab/llm_server/server.py, started BY HAND with env_llm). Standard library only:
demo_lab never starts the server, never imports llama_cpp / transformers, and talks to 127.0.0.1:18504 only.

  health()                     -> {"ok": bool, "info": dict | None, "error": str | None}
  llm_facts(incident, facts)   -> the exact facts sent to the model (keys of nb08b_prompt.FACT_KEYS), all from the session
  stream(facts, audience, out) -> generator of text pieces; `out` receives text / stats / error / stopped as it goes
"""
import codecs
import http.client
import json
import time
from http import HTTPStatus

from demo_lab.llm_server import nb08b_prompt as P

HOST, PORT = "127.0.0.1", 18504
HEALTH_TIMEOUT_S = 0.8
TIMEOUT_S = 120.0
STATS_SEP = "\x1e"
LIVE_TEXT = "LLM LIVE"
DOWN_TEXT = "LLM en direct : NON DISPONIBLE (serveur arrêté)"


def mention(fmt: str) -> str:
    return (f"Généré maintenant par TinyLlama + adaptateur LoRA NB08b (fusionné, quantifié GGUF {fmt}), sur CPU. "
            "Un petit modèle de langage peut se tromper : vérifiez avec les faits affichés à gauche.")


def health(timeout: float = HEALTH_TIMEOUT_S) -> dict:
    conn = http.client.HTTPConnection(HOST, PORT, timeout=timeout)
    try:
        conn.request("GET", "/health")
        r = conn.getresponse()
        info = json.loads(r.read().decode("utf-8"))
        if r.status != HTTPStatus.OK or info.get("status") != "ok":
            return {"ok": False, "info": info, "error": f"HTTP {r.status}"}
        if info.get("modele", "nb08b") != "nb08b":      # server started with the LLM v2 (hybrid report only)
            return {"ok": False, "info": info, "error": f"serveur LLM en mode {info.get('modele')} : rapports par "
                                                       "audience du LLM NB08b non disponibles"}
        return {"ok": True, "info": info, "error": None}
    except Exception as e:
        return {"ok": False, "info": None, "error": f"{type(e).__name__}: {e}"}
    finally:
        conn.close()


def _fl_state(sim) -> str:
    if not sim:
        return None
    exc = "; ".join(f"{a} at {r}" for a, r in sim["excluded"]) or "none"
    rej = "; ".join(f"{a} in {r}" for a, r in sim["rejected"]) or "none"
    return (f"demo_lab simulation, rounds {sim['rounds']}, defense {sim['defense']}, attackers {sim['attackers']} "
            f"({sim['attack']} from {sim['start']}); rejected: {rej}; excluded: {exc}; "
            f"global F1-macro {sim['f1_init']} before, {sim['f1_last']} at last round")


def _proof_state(proof) -> str:
    p = proof or {}
    if p.get("sim_blocks") is None:
        led = "simulation ledger not built"
    else:
        led = (f"simulation ledger {p['sim_blocks']} blocks, {'intact' if p['sim_ok'] else 'NOT intact'}, "
               f"last Merkle root {str(p['last_root'])[:16]}…")
    dock = ("validated Docker run: Besu not read (NOT CONFIRMED)" if p.get("docker_label") is None else
            f"validated Docker run: {p['docker_label']} ({p['docker_text']})")
    return f"{led}; {dock}"


def llm_facts(incident: dict, facts: dict, shap_features=None) -> dict:
    """Facts given to the model: Lab 1 incident + Lab 2 simulation + Lab 3 proof (report.build_facts), nothing else.
    shap_features: names of the top features of a SHAP LIVE result of the SAME incident window (ui/xai_panel); when
    given they replace the occlusion features and features_method says « shap »."""
    kt = incident.get("key_timestep")
    feats = [str(n) for n in shap_features][:5] if shap_features else [str(n) for n, _ in incident["top_features"]][:5]
    return {"class_name": str(incident["class_name"]), "confidence": round(float(incident["confidence"]), 4),
            "mitre_id": incident["mitre_id"] or None, "mitre_name": incident["mitre_name"] if incident["mitre_id"] else None,
            "top_features": feats, "key_timestep": None if kt is None else int(kt),
            "fl_state": _fl_state(facts.get("sim")), "proof_state": _proof_state(facts.get("proof")),
            "features_method": "shap" if shap_features else "occlusion"}


def stream(facts: dict, audience: str, out: dict, timeout: float = TIMEOUT_S):
    """POST /generate and yield the text as it arrives. out: text (so far), stats, error, stopped, seconds.
    If the caller stops iterating (« ⏹ Arrêter », page rerun) the connection is closed and the server stops."""
    P.validate(facts, audience)
    out.update(text="", stats=None, error=None, stopped=True, seconds=None)
    t0 = time.perf_counter()
    conn = http.client.HTTPConnection(HOST, PORT, timeout=timeout)
    try:
        body = json.dumps({"facts": facts, "audience": audience}).encode("utf-8")
        conn.request("POST", "/generate", body=body, headers={"Content-Type": "application/json"})
        r = conn.getresponse()
        if r.status != HTTPStatus.OK:
            msg = r.read().decode("utf-8", "replace")
            out.update(error=f"HTTP {r.status} {msg}", stopped=False)
            return
        dec = codecs.getincrementaldecoder("utf-8")()
        tail = None
        while True:
            if time.perf_counter() - t0 > timeout:
                out.update(error=f"délai dépassé ({timeout:.0f} s)", stopped=False)
                return
            raw = r.read1(4096)
            if not raw:
                break
            piece = dec.decode(raw)
            if tail is not None:
                tail += piece
                continue
            if STATS_SEP in piece:
                piece, tail = piece.split(STATS_SEP, 1)
            if piece:
                out["text"] += piece
                yield piece
        stats = json.loads(tail) if tail else None
        if stats and "error" in stats:
            out["error"] = stats["error"]
        else:
            out["stats"] = stats
        out["stopped"] = False
    except Exception as e:
        out.update(error=f"{type(e).__name__}: {e}", stopped=False)
    finally:
        out["seconds"] = time.perf_counter() - t0
        conn.close()
