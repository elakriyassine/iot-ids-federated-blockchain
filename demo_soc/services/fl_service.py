"""
Federated rounds R1..R10 (EMPIRICAL REPLAY, final ledgers through the dashboard loader) and the trust rules of
docker/besu/contracts/FLTrustRegistry.sol (read as text; the contract is never deployed nor called).
No value is hard-coded: penalty and threshold come from the .sol file; an absent ledger value is None
(displayed NON CONFIRMÉ).
"""
import re
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[2]
SOL_REL = "docker/besu/contracts/FLTrustRegistry.sol"
AGENTS = ("esp32", "rpizero", "rpi3", "jetson", "gateway")


def read_contract_constants(project_root: Path = PROJECT_ROOT) -> dict:
    """uint256 public constant NAME = value; of FLTrustRegistry.sol, plus the values normalised by TRUST_SCALE."""
    text = (Path(project_root) / SOL_REL).read_text(encoding="utf-8")
    const = {k: int(v) for k, v in re.findall(r"uint256\s+public\s+constant\s+([A-Z_]+)\s*=\s*(\d+)\s*;", text)}
    missing = [k for k in ("TRUST_SCALE", "PENALTY", "THRESHOLD", "REWARD") if k not in const]
    if missing:
        raise ValueError(f"constants not found in {SOL_REL}: {missing}")
    scale = const["TRUST_SCALE"]
    return {"raw": const, "penalty": const["PENALTY"] / scale, "threshold": const["THRESHOLD"] / scale,
            "reward": const["REWARD"] / scale, "source": SOL_REL}


def _first_observed(obs: dict, field: str):
    vals = list(((obs or {}).get(field) or {}).values())
    return vals[0] if vals else None


def build_rounds(ledgers: dict) -> dict:
    """{round: {matrix, votes, consensus, trust, accepted, rejected, excluded, model_hash, voters, n_votes}}.
    matrix / votes come from the ledgers' shared fields (identical in the 5 ledgers, checked)."""
    out = {}
    for rid in sorted((ledgers or {}).get("rounds") or {}):
        r = ledgers["rounds"][rid]
        g = r.get("global") or {}
        matrix = _first_observed(r.get("observed"), "evaluation_matrix")
        votes = _first_observed(r.get("observed"), "votes")
        out[int(rid)] = {
            "matrix": matrix, "votes": votes, "consensus": g.get("consensus"), "trust": g.get("trust_scores"),
            "accepted": g.get("accepted_agents"), "rejected": g.get("rejected_agents"),
            "excluded": g.get("excluded_agents"), "model_hash": g.get("model_global_hash"),
            "voters": sorted(votes) if isinstance(votes, dict) else None,
            "n_votes": sum(len(v) for v in votes.values()) if isinstance(votes, dict) else None,
        }
    return out


def reject_votes_received(rnd: dict) -> dict:
    votes = rnd.get("votes")
    if not isinstance(votes, dict):
        return None
    out = {}
    for voter, row in votes.items():
        for target, d in row.items():
            out.setdefault(target, [0, 0])
            out[target][0 if d == "REJECT" else 1] += 1
    return {t: {"reject": v[0], "accept": v[1]} for t, v in out.items()}


def trust_trajectories(rounds: dict) -> dict:
    """{agent: [trust R1..Rn]} (None where the ledgers have no value)."""
    ids = sorted(rounds)
    return {a: [(rounds[r]["trust"] or {}).get(a) if isinstance(rounds[r]["trust"], dict) else None for r in ids]
            for a in AGENTS}


def exclusion_round(rounds: dict, agent: str):
    for r in sorted(rounds):
        if agent in (rounds[r]["excluded"] or []):
            return r
    return None
