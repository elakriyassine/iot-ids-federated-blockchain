"""
Timeline and IoT agents of PAGE 1, built ONLY from the final ledgers (EMPIRICAL REPLAY) and from the run
configuration docker/docker-compose.yml (PRECOMPUTED). Pure functions except read_agent_config (read-only).

The ledger timestamps are synthetic (2025-01-01 + 60 s per round): the timeline shows ROUNDS only,
never a clock time. docker/output/dashboard/events_history.json is NOT used (excluded by decision).
docker/.env is never read.
"""
import re
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[2]
COMPOSE_REL = "docker/docker-compose.yml"
AGENTS = ("esp32", "rpizero", "rpi3", "jetson", "gateway")
_KEYS = ("DEVICE_TYPE", "IS_BYZANTINE", "BYZANTINE_TYPE")


def read_agent_config(project_root: Path = PROJECT_ROOT) -> dict:
    """DEVICE_TYPE / IS_BYZANTINE / BYZANTINE_TYPE of each agent-<id> service of docker-compose.yml."""
    text = (Path(project_root) / COMPOSE_REL).read_text(encoding="utf-8")
    meta, cur = {}, None
    for line in text.splitlines():
        m = re.match(r"^  agent-([a-z0-9]+):\s*$", line)
        if m:
            cur = m.group(1)
            meta[cur] = {}
            continue
        if re.match(r"^  [A-Za-z]", line):
            cur = None
        if cur:
            m = re.match(r'^\s+(DEVICE_TYPE|IS_BYZANTINE|BYZANTINE_TYPE):\s*"?([^"\n]+?)"?\s*$', line)
            if m:
                meta[cur][m.group(1)] = m.group(2)
    return meta


def _fmt_list(v):
    return ", ".join(sorted(v)) if v else "aucun"


def build_timeline(ledgers: dict) -> list:
    """One entry per round: {round, events: [{kind, text}], model_hash}. Values absent or not confirmed by the
    ledgers are shown as NON CONFIRMÉ, never replaced."""
    rounds = ledgers.get("rounds") or {}
    out, prev_trust, prev_excl = [], None, set()
    for rid in sorted(rounds):
        g = rounds[rid].get("global") or {}
        acc, rej, exc, trust = (g.get("accepted_agents"), g.get("rejected_agents"), g.get("excluded_agents"),
                                g.get("trust_scores"))
        ev = []
        ev.append({"kind": "info", "text": "modèles acceptés : " + (_fmt_list(acc) if acc is not None else "NON CONFIRMÉ")})
        if rej is None:
            ev.append({"kind": "nc", "text": "rejets : NON CONFIRMÉ"})
        elif rej:
            ev.append({"kind": "warn", "text": f"rejeté par le vote des pairs : {_fmt_list(rej)}"})
        if isinstance(trust, dict):
            if isinstance(prev_trust, dict):
                for a in sorted(trust):
                    if a in prev_trust and abs(float(trust[a]) - float(prev_trust[a])) > 1e-12:
                        ev.append({"kind": "warn", "text": f"trust {a} : {float(prev_trust[a]):.2f} → {float(trust[a]):.2f}"})
            prev_trust = trust
        else:
            ev.append({"kind": "nc", "text": "trust : NON CONFIRMÉ"})
        if exc is None:
            ev.append({"kind": "nc", "text": "exclusions : NON CONFIRMÉ"})
        else:
            new = sorted(set(exc) - prev_excl)
            if new:
                ev.append({"kind": "crit", "text": f"EXCLU du fédéré : {', '.join(new)}"})
            prev_excl = set(exc)
        mh = g.get("model_global_hash")
        out.append({"round": int(rid), "events": ev, "model_hash": (str(mh)[:12] + "…") if mh else "NON CONFIRMÉ"})
    return out


def build_agents(ledgers: dict, config: dict) -> list:
    """Card data per agent: config (PRECOMPUTED) + final trust / rejections / exclusion (EMPIRICAL REPLAY)."""
    rounds = ledgers.get("rounds") or {}
    last = max(rounds) if rounds else None
    cards = []
    for a in AGENTS:
        cfg = config.get(a, {})
        rejected = [int(r) for r in sorted(rounds) if a in ((rounds[r].get("global") or {}).get("rejected_agents") or [])]
        excluded = [int(r) for r in sorted(rounds) if a in ((rounds[r].get("global") or {}).get("excluded_agents") or [])]
        trust = ((rounds[last].get("global") or {}).get("trust_scores") or {}).get(a) if last is not None else None
        cards.append({
            "agent": a,
            "device": cfg.get("DEVICE_TYPE", "NON CONFIRMÉ"),
            "byzantine": cfg.get("IS_BYZANTINE") == "true",
            "byzantine_type": cfg.get("BYZANTINE_TYPE", "NON CONFIRMÉ"),
            "final_trust": None if trust is None else float(trust),
            "rejected_rounds": rejected,
            "excluded_from": excluded[0] if excluded else None,
            "last_round": last,
        })
    return cards
