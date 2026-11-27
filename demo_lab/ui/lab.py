"""
HTML helpers of the earlier design (demo_lab/ui/common.py) still used by the console: markdown, notes, boxes,
key / value grids, tables (dl-* classes of assets/lab.css). Figures and section titles: ui/figures.py and ui/style.py
. No visible provenance badge (one « ⓘ » tooltip per block), no warning / error box.
"""
import html

import streamlit as st

from demo_lab.ui.common import AGENT_COLORS  # noqa: F401
from demo_lab.ui.console import prov  # noqa: F401  (one tooltip per block)

e = html.escape


def md(html_text: str) -> None:
    st.markdown(html_text, unsafe_allow_html=True)


def note(text: str) -> str:
    return f'<div class="dl-note">{e(text)}</div>'


def box(inner: str, extra: str = "") -> str:
    return f'<div class="dl-box {extra}">{inner}</div>'


def kv(pairs) -> str:
    cells = "".join(f'<div><span class="dl-k">{e(str(k))}</span><span class="dl-v">{v}</span></div>' for k, v in pairs)
    return f'<div class="dl-kv">{cells}</div>'


def table(headers, rows, row_classes=None) -> str:
    """rows: lists of cells already escaped / rendered by the caller."""
    head = "".join(f"<th>{e(str(h))}</th>" for h in headers)
    rc = row_classes or [""] * len(rows)
    body = "".join(f'<tr class="{c}">' + "".join(f"<td>{x}</td>" for x in r) + "</tr>" for r, c in zip(rows, rc))
    return f'<div class="dl-table-wrap"><table class="dl-table"><thead><tr>{head}</tr></thead><tbody>{body}</tbody></table></div>'


