"""
Provenance badges of demo_soc (display only).

Exactly seven labels are allowed. An unknown label raises ValueError: a typo can never
silently produce a misleading badge, and there is no default label.

  LIVE                computed or measured now, in this session
  EMPIRICAL REPLAY    replayed from real recorded data (TEST windows, final FL run ledgers)
  PRECOMPUTED         loaded from a saved artefact, computed earlier
  ON-CHAIN READ-ONLY  read now from FLTrustRegistry with .call() only
  ON-CHAIN VERIFIED   local value == on-chain value (real comparison)
  NON CONFIRMÉ        not proven right now (source unreachable or not yet checked)
  NON DISPONIBLE      not available in this installation (proven by the audits)

Colours of the labels shared with dashboard/utils/provenance.py are identical.
"""
import html

MODES = {
    "LIVE":               ("#00d4ff", "Calculé ou mesuré maintenant, dans cette session"),
    "EMPIRICAL REPLAY":   ("#f59e0b", "Rejoué depuis des données réelles enregistrées"),
    "PRECOMPUTED":        ("#94a3b8", "Chargé depuis un artefact sauvegardé"),
    "ON-CHAIN READ-ONLY": ("#8b5cf6", "Lu maintenant sur FLTrustRegistry (.call() uniquement)"),
    "ON-CHAIN VERIFIED":  ("#10b981", "Valeur locale identique à la valeur on-chain"),
    "NON CONFIRMÉ":       ("#ef4444", "Non prouvé pour l'instant"),
    "NON DISPONIBLE":     ("#64748b", "Non disponible dans cette installation"),
}


def badge_html(mode: str, tooltip: str = "") -> str:
    """HTML badge for one of the seven provenance labels (ValueError otherwise)."""
    if mode not in MODES:
        raise ValueError(f"Unknown provenance label: {mode!r}")
    color, desc = MODES[mode]
    tip = html.escape(tooltip or desc, quote=True)
    return (f'<span class="ds-badge" style="--c:{color}" title="{tip}">'
            f'{html.escape(mode)}</span>')


def legend_html() -> str:
    """Legend of the seven labels (one line each)."""
    rows = "".join(f'<div class="ds-legend-row">{badge_html(m)}'
                   f'<span class="ds-legend-desc">{html.escape(d)}</span></div>'
                   for m, (_, d) in MODES.items())
    return f'<div class="ds-legend"><div class="ds-legend-title">Provenance des valeurs</div>{rows}</div>'
