"""
Provenance and split badges for the FL-IDS-IoT SOC Dashboard.

DISPLAY ONLY: this module never reads project artifacts, never computes metrics,
never touches Docker, Redis or Besu. It only formats labels.

Labels (strict meaning):
  LIVE                      computed now, in this dashboard session
  PRECOMPUTED               computed earlier, loaded from a saved artifact
  EMPIRICAL REPLAY          replayed from the real final Docker run (ledgers)
  SAVED ON-CHAIN AUDIT      saved file from a past Besu read
  ON-CHAIN READ-ONLY        read now from FLTrustRegistry via Web3 .call()
  ON-CHAIN VERIFIED         local value == on-chain value (real comparison)
  MISMATCH                  local value != on-chain value (real comparison)
  LIVE CRYPTOGRAPHIC AUDIT  local cryptographic recomputation (not blockchain)
  CRYPTOGRAPHIC AUDIT ONLY  local audit, no on-chain comparison possible
  NON CONFIRMÉ              not proven by code or artifacts
"""

import html
from typing import Optional

PROVENANCE = {
    "LIVE":                     {"color": "#00d4ff", "desc": "Computed now in this session"},
    "PRECOMPUTED":              {"color": "#94a3b8", "desc": "Loaded from a saved artifact"},
    "EMPIRICAL REPLAY":         {"color": "#f59e0b", "desc": "Replayed from the real final Docker run"},
    "SAVED ON-CHAIN AUDIT":     {"color": "#a78bfa", "desc": "Saved file from a past Besu read"},
    "ON-CHAIN READ-ONLY":       {"color": "#8b5cf6", "desc": "Read now from FLTrustRegistry via .call()"},
    "ON-CHAIN VERIFIED":        {"color": "#10b981", "desc": "Local value == on-chain value"},
    "MISMATCH":                 {"color": "#ef4444", "desc": "Local value != on-chain value"},
    "LIVE CRYPTOGRAPHIC AUDIT": {"color": "#22d3ee", "desc": "Local cryptographic recomputation (not blockchain)"},
    "CRYPTOGRAPHIC AUDIT ONLY": {"color": "#f97316", "desc": "Local audit, no on-chain comparison performed"},
    "NON CONFIRMÉ":             {"color": "#ef4444", "desc": "Not proven by code or artifacts"},
}

SPLITS = {
    "TRAIN": "#94a3b8",
    "VAL":   "#eab308",
    "TEST":  "#22c55e",
}


def badge(label: str, source: Optional[str] = None) -> str:
    """Return an HTML provenance badge. `source` is shown as hover tooltip.

    Raises ValueError on unknown label, so a typo can never silently
    produce a misleading badge.
    """
    if label not in PROVENANCE:
        raise ValueError(f"Unknown provenance label: {label!r}")
    color = PROVENANCE[label]["color"]
    tip = html.escape(source if source else PROVENANCE[label]["desc"], quote=True)
    return (
        f'<span title="{tip}" style="border:1px solid {color};color:{color};'
        f'border-radius:4px;padding:1px 6px;font-size:10px;font-weight:600;'
        f'letter-spacing:.5px;font-family:monospace;white-space:nowrap;">'
        f'{html.escape(label)}</span>'
    )


def split_badge(split: str) -> str:
    """Return an HTML badge for the data split (TRAIN / VAL / TEST)."""
    if split not in SPLITS:
        raise ValueError(f"Unknown split: {split!r}")
    color = SPLITS[split]
    return (
        f'<span style="background:{color}22;color:{color};border-radius:4px;'
        f'padding:1px 6px;font-size:10px;font-weight:600;font-family:monospace;'
        f'white-space:nowrap;">{split}</span>'
    )


def badges_for(metric: dict) -> str:
    """Badges (provenance + optional split) for a dict returned by
    data_loader.get_metric() or provenance.missing()."""
    parts = [badge(metric.get("label", "NON CONFIRMÉ"), metric.get("source"))]
    if metric.get("split"):
        parts.append(split_badge(metric["split"]))
    return " ".join(parts)


def missing(reason: str) -> dict:
    """Explicit replacement for silent fallbacks: value is None, label NON CONFIRMÉ."""
    return {"value": None, "label": "NON CONFIRMÉ", "source": reason, "split": None}
