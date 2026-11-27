"""
Service status probes of demo_soc — READ-ONLY.

What this module does, and nothing else:
  - TCP connect probes to 127.0.0.1 only (the service itself is never queried: no RPC call,
    no Redis command, no XMPP stanza, no publication);
  - existence checks of local artefacts (os.path.isfile only: the files are never opened);
  - one fixed line for the LLM (no probe).
It never starts, stops or creates a container, never writes a file and never reads docker/.env.
"""
import os
import socket
import time
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[2]
HOST = "127.0.0.1"
TCP_TIMEOUT_S = 0.3

SERVICES = (
    {"key": "ids_model", "name": "Modèle IDS", "kind": "file",
     "target": "models/mscnn_bilstm_attention_seed42.pth"},
    {"key": "test_data", "name": "Fenêtres TEST", "kind": "file",
     "target": "data/processed/X_test.pkl"},
    {"key": "besu", "name": "Besu RPC", "kind": "tcp", "port": 18545},
    {"key": "redis", "name": "Redis", "kind": "tcp", "port": 16379},
    {"key": "xmpp", "name": "XMPP Prosody", "kind": "tcp", "port": 15222},
    {"key": "llm", "name": "LLM SOC", "kind": "fixed", "state": "NON DISPONIBLE", "mode": "NON DISPONIBLE",
     "detail": "Audit Lot 0-bis : TinyLlama absent du cache, peft absent ; rapport SOC = PRECOMPUTED"},
)


def probe_tcp(port: int, host: str = HOST, timeout: float = TCP_TIMEOUT_S) -> bool:
    """True if a TCP connection to host:port opens now. Only 127.0.0.1 is allowed."""
    if host != HOST:
        raise ValueError(f"only {HOST} may be probed, not {host!r}")
    try:
        with socket.create_connection((host, int(port)), timeout=timeout):
            return True
    except OSError:
        return False


def file_present(rel_path: str) -> bool:
    """True if the project file exists (it is not opened)."""
    return os.path.isfile(PROJECT_ROOT / rel_path)


def get_service_statuses() -> dict:
    """Measure every service now. Returns {"checked_at": "HH:MM:SS", "items": [...]}."""
    items = []
    for s in SERVICES:
        if s["kind"] == "tcp":
            ok = probe_tcp(s["port"])
            items.append({"key": s["key"], "name": s["name"], "ok": ok, "mode": "LIVE",
                          "state": "PORT OUVERT" if ok else "PORT FERMÉ",
                          "detail": f"sonde TCP {HOST}:{s['port']} (le service n'est pas interrogé)"})
        elif s["kind"] == "file":
            ok = file_present(s["target"])
            items.append({"key": s["key"], "name": s["name"], "ok": ok, "mode": "LIVE",
                          "state": "PRÉSENT" if ok else "ABSENT",
                          "detail": f"{s['target']} (existence vérifiée, fichier non chargé)"})
        elif s["kind"] == "fixed":
            items.append({"key": s["key"], "name": s["name"], "ok": False, "mode": s["mode"],
                          "state": s["state"], "detail": s["detail"]})
        else:
            raise ValueError(f"unknown service kind {s['kind']!r}")
    return {"checked_at": time.strftime("%H:%M:%S"), "items": items}
