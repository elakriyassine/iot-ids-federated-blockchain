"""
The two palettes of the console. The dark one is the palette of the validated mock-up; the light one is a real palette, not an inversion: same roles
of colour, darker tints. Text tokens on card tokens reach a contrast of at least 4.5:1 in both (contrast(), checked by the tests and by the checker).
"""
from pathlib import Path

CSS_FILE = Path(__file__).resolve().parents[1] / "assets" / "lab.css"
FONTS_FILE = CSS_FILE.with_name("fonts.css")
DARK, LIGHT = "dark", "light"
SURFACES = ("card", "card2", "field")
TEXTS = ("tx", "mut", "dim", "cy", "gr", "am", "rd", "vi", "bl", "rs", "ag0", "ag1", "ag2", "ag3", "ag4")
TOKENS = {
    DARK: {"bg": "#060A14", "card": "#0B1120", "card2": "#0A0F1C", "field": "#0E1527", "line": "#18223A", "line2": "#223052", "tx": "#E2E8F0", "mut": "#94A3B8", "dim": "#8291A8",
           "cy": "#22D3EE", "gr": "#34D399", "am": "#FBBF24", "rd": "#F87171", "vi": "#A78BFA", "bl": "#60A5FA", "rs": "#FB7185",
           "ag0": "#60A5FA", "ag1": "#C084FC", "ag2": "#2DD4BF", "ag3": "#FBBF24", "ag4": "#FB7185",
           "halo1": "rgba(34,211,238,.11)", "halo2": "rgba(167,139,250,.10)", "halo3": "rgba(52,211,153,.06)", "grid": "rgba(148,163,184,.045)",
           "pill": "rgba(11,17,32,.8)", "shadow": "rgba(0,0,0,.8)", "term": "#05080F", "track": "#16203A", "edge": "#1E2A44", "gl": "#1E2B47", "axis": "#64748B",
           "h1a": "#F1F5F9", "h1b": "#A5F3FC", "h1c": "#C4B5FD", "on-cy": "#03202A", "sec1": "rgba(34,211,238,.32)", "sec2": "rgba(167,139,250,.14)", "sec3": "rgba(24,34,58,.9)",
           "okbg": "rgba(52,211,153,.22)", "nobg": "rgba(248,113,113,.22)", "waitbg": "rgba(251,191,36,.20)", "blbg": "rgba(96,165,250,.20)", "selfbg": "#111A2E", "lowbg": "rgba(251,113,133,.16)",
           "okfg": "#A7F3D0", "nofg": "#FECACA", "waitfg": "#FDE68A", "blfg": "#BFDBFE", "selffg": "#CBD5E1", "blockbg": "linear-gradient(180deg,#0D1E18,#0A1410)", "blockhead": "linear-gradient(90deg,rgba(52,211,153,.22),rgba(34,211,238,.10))", "blockline": "#1D3B30", "blocktxt": "#A7F3D0",
           "stamp": "#7F1D1D", "stampfg": "#FECACA", "alarm": "linear-gradient(90deg,#2A1215,#1A0C10)", "alarmline": "#7F1D1D", "alarmfg": "#FECACA", "stop": "#FCA5A5", "stopline": "#7F1D1D", "man": "#FDE68A", "manline": "#B45309", "manbg": "linear-gradient(135deg,rgba(251,191,36,.16),rgba(251,191,36,.06))", "node": "#0B1222", "seg": "#CBD5E1", "pinbg": "#0F2A33", "pinfg": "#E0F7FA", "hoverbg": "rgba(34,211,238,.10)",
           "colbad": "rgba(248,113,113,.30)", "colbadline": "#F87171", "colgood": "rgba(52,211,153,.22)", "colgoodline": "#34D399"},
    LIGHT: {"bg": "#F5F6F8", "card": "#FFFFFF", "card2": "#FAFBFC", "field": "#F1F4F8", "line": "#DDE3EC", "line2": "#C4CEDC", "tx": "#0F172A", "mut": "#475569", "dim": "#566478",
            "cy": "#0E7490", "gr": "#047857", "am": "#B45309", "rd": "#B91C1C", "vi": "#6D28D9", "bl": "#1D4ED8", "rs": "#BE123C",
            "ag0": "#1D4ED8", "ag1": "#7E22CE", "ag2": "#0F766E", "ag3": "#854D0E", "ag4": "#BE123C",
            "halo1": "rgba(14,116,144,.07)", "halo2": "rgba(109,40,217,.05)", "halo3": "rgba(4,120,87,.04)", "grid": "rgba(71,85,105,.05)",
            "pill": "rgba(255,255,255,.9)", "shadow": "rgba(15,23,42,.14)", "term": "#F8FAFC", "track": "#E2E8F0", "edge": "#CBD5E1", "gl": "#E2E8F0", "axis": "#64748B",
            "h1a": "#0F172A", "h1b": "#0E7490", "h1c": "#6D28D9", "on-cy": "#FFFFFF", "sec1": "rgba(14,116,144,.35)", "sec2": "rgba(109,40,217,.16)", "sec3": "rgba(203,213,225,.9)",
            "okbg": "#D1FAE5", "nobg": "#FEE2E2", "waitbg": "#FEF3C7", "blbg": "#DBEAFE", "selfbg": "#F1F5F9", "lowbg": "#FFE4E6",
            "okfg": "#065F46", "nofg": "#991B1B", "waitfg": "#92400E", "blfg": "#1E40AF", "selffg": "#334155", "blockbg": "linear-gradient(180deg,#F0FDF7,#FFFFFF)", "blockhead": "linear-gradient(90deg,rgba(4,120,87,.14),rgba(14,116,144,.07))", "blockline": "#A7D7C2", "blocktxt": "#047857",
            "stamp": "#B91C1C", "stampfg": "#FFFFFF", "alarm": "linear-gradient(90deg,#FEE2E2,#FEF2F2)", "alarmline": "#B91C1C", "alarmfg": "#7F1D1D", "stop": "#B91C1C", "stopline": "#FCA5A5", "man": "#92400E", "manline": "#D97706", "manbg": "linear-gradient(135deg,rgba(217,119,6,.12),rgba(217,119,6,.04))", "node": "#FFFFFF", "seg": "#334155", "pinbg": "#E0F2FE", "pinfg": "#0C4A6E", "hoverbg": "rgba(14,116,144,.08)",
            "colbad": "rgba(220,38,38,.15)", "colbadline": "#DC2626", "colgood": "rgba(5,150,105,.13)", "colgoodline": "#059669"},
}
PHASES = ("#3B82F6", "#06B6D4", "#8B5CF6", "#EC4899", "#F59E0B", "#10B981", "#94A3B8")
FLOWS = {"acl": "#38BDF8", "weights": "#FB923C", "tx": "#C084FC", "block": "#4ADE80"}


def _rgb(colour: str) -> tuple:
    h = colour.lstrip("#")
    return tuple(int(h[i:i + 2], 16) / 255 for i in (0, 2, 4))


def luminance(colour: str) -> float:
    def f(c):
        return c / 12.92 if c <= 0.03928 else ((c + 0.055) / 1.055) ** 2.4
    r, g, b = _rgb(colour)
    return 0.2126 * f(r) + 0.7152 * f(g) + 0.0722 * f(b)


def contrast(a: str, b: str) -> float:
    """WCAG contrast ratio of two #RRGGBB colours."""
    x, y = sorted((luminance(a), luminance(b)), reverse=True)
    return (x + 0.05) / (y + 0.05)


def worst_contrast(theme: str) -> tuple:
    """(ratio, text, surface) of the weakest text token on the weakest card token of a palette."""
    t = TOKENS[theme]
    return min((contrast(t[x], t[y]), x, y) for x in TEXTS for y in SURFACES)


def variables(theme: str) -> str:
    """The palette as CSS variables."""
    t = TOKENS[theme]
    rows = [f"--{k}:{v}" for k, v in t.items()] + [f"--ph{i}:{c}" for i, c in enumerate(PHASES)] + [f"--f-{k}:{c}" for k, c in FLOWS.items()]
    return ":root{" + ";".join(rows) + "}"


def css(theme: str) -> str:
    return f"<style>{variables(theme)}{FONTS_FILE.read_text(encoding='utf-8')}{CSS_FILE.read_text(encoding='utf-8')}</style>"


def toggle(ss) -> None:
    """Kept in the session: same theme on both pages."""
    ss["cs_palette"] = LIGHT if current(ss) == DARK else DARK


def current(ss) -> str:
    return ss["cs_palette"] if "cs_palette" in ss else DARK


def button_label(ss) -> str:
    return "☾ Mode sombre" if current(ss) == LIGHT else "☀ Mode clair"
