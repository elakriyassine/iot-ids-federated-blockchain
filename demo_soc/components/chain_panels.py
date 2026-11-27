"""Page 3 panels (display only): HTML blocks and tables. Every value comes from the caller; nothing is computed here."""
import html
from pathlib import Path

import streamlit as st

from demo_soc.components.badges import badge_html

e = html.escape
CSS_PATH = Path(__file__).resolve().parents[1] / "assets" / "page3.css"
RESULT_CLASS = {"ON-CHAIN VERIFIED": "ds-p3-ok", "MISMATCH": "ds-p3-bad", "NON CONFIRMÉ": "ds-p3-nc"}


def inject_page_css() -> None:
    st.markdown(f"<style>{CSS_PATH.read_text(encoding='utf-8')}</style>", unsafe_allow_html=True)


def title(text: str, *modes: str, tips: tuple = ()) -> str:
    badges = " ".join(badge_html(m, t) for m, t in zip(modes, tips or ("",) * len(modes)))
    return f'<div class="ds-p3-title">{e(text)} {badges}</div>'


def result_chip(label: str) -> str:
    """Result of ONE comparison (ON-CHAIN VERIFIED / MISMATCH / NON CONFIRMÉ). MISMATCH is a result, not a provenance."""
    if label not in RESULT_CLASS:
        raise ValueError(f"unknown comparison result {label!r}")
    return f'<span class="ds-p3-chip {RESULT_CLASS[label]}">{e(label)}</span>'


def same_chip(value) -> str:
    if value is None:
        return '<span class="ds-p3-chip ds-p3-nc">NON CONFIRMÉ</span>'
    return ('<span class="ds-p3-chip ds-p3-ok">= AUDIT SAUVEGARDÉ</span>' if value
            else '<span class="ds-p3-chip ds-p3-bad">≠ AUDIT SAUVEGARDÉ</span>')


def short(v, n: int = 12) -> str:
    return "—" if v in (None, "") else "0x" + e(str(v)[:n]) + "…"


def banner(b: dict) -> str:
    return (f'<div class="ds-p3-banner ds-p3-banner-{e(b["kind"])}"><div class="ds-p3-banner-t">{e(b["text"])}</div>'
            f'<div class="ds-p3-banner-d">{e(b["detail"])}</div></div>')


def kv(pairs) -> str:
    cells = "".join(f'<div><span class="ds-p3-k">{e(str(k))}</span><span class="ds-p3-v">{e(str(v))}</span></div>'
                    for k, v in pairs)
    return f'<div class="ds-p3-kv">{cells}</div>'


def table(headers, rows) -> str:
    """rows: lists of cells already escaped / rendered as HTML by the caller."""
    head = "".join(f"<th>{e(h)}</th>" for h in headers)
    body = "".join("<tr>" + "".join(f"<td>{c}</td>" for c in r) + "</tr>" for r in rows)
    return f'<table class="ds-p3-table"><thead><tr>{head}</tr></thead><tbody>{body}</tbody></table>'


def box(inner: str) -> str:
    return f'<div class="ds-p3-box">{inner}</div>'


def note(text: str) -> str:
    return f'<div class="ds-p3-note">{e(text)}</div>'


def step(n: int, text: str, ok) -> str:
    cls, tag = {True: ("ds-p3-ok", "DÉTECTÉ"), False: ("ds-p3-bad", "NON DÉTECTÉ"), None: ("ds-p3-nc", "NON APPLICABLE")}[ok]
    return (f'<div class="ds-p3-step"><span class="ds-p3-stepn">{int(n)}</span><span class="ds-p3-stept">{e(text)}</span>'
            f'<span class="ds-p3-chip {cls}">{tag}</span></div>')


def compare_bar(label: str, before, after, unit: str = "") -> str:
    """Before -> after of a PRECOMPUTED evaluation value (NB08b), drawn as two bars; values come from the artefact."""
    def pct(v):
        return 0.0 if v is None else max(0.0, min(100.0, float(v) * (1.0 if unit == "%" else 100.0)))

    def txt(v):
        return "—" if v is None else (f"{float(v):.1f} %" if unit == "%" else f"{float(v):.3f}")

    return (f'<div class="ds-p3-gauge"><div class="ds-p3-gauge-l">{e(label)}</div>'
            f'<div class="ds-p3-gauge-row"><span>modèle de base</span><div class="ds-p3-bar"><i style="width:{pct(before):.1f}%"></i></div>'
            f'<b>{txt(before)}</b></div>'
            f'<div class="ds-p3-gauge-row"><span>modèle affiné</span><div class="ds-p3-bar ds-p3-bar-ft"><i style="width:{pct(after):.1f}%"></i></div>'
            f'<b>{txt(after)}</b></div></div>')


def report_text(text: str) -> str:
    """Full NB08b text, escaped, line breaks kept (no blank line inside the HTML block, so Markdown never re-parses it)."""
    return f'<div class="ds-p3-report">{e(str(text)).replace(chr(10), "<br>")}</div>'
