"""
Number formats of the 2 pages and the section title of a block, with its single « ⓘ » provenance tooltip. Colours and sizes: ui/theme.py and assets/lab.css. Display only.
"""
import html

e = html.escape


def num(n) -> str:
    """Integer with a thin space as thousands separator."""
    return f"{int(n):,}".replace(",", " ")


def fr(v, digits: int = 1) -> str:
    """French decimal comma, thin space as thousands separator."""
    return "—" if v is None else f"{float(v):,.{digits}f}".replace(",", " ").replace(".", ",")


def duration(seconds) -> str:
    """« 3 min 12 s », « 45 s »."""
    if seconds is None:
        return "—"
    m, s = divmod(int(round(seconds)), 60)
    return f"{m} min {s:02d} s" if m else f"{s} s"


def score(v) -> str:
    return fr(v, 3)
