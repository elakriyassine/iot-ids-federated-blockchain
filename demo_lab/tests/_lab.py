"""Shared helpers of the demo_lab tests (run with: python -B -m unittest discover -s demo_lab/tests -v)."""
import html
import os
import re
import sys
from pathlib import Path

sys.dont_write_bytecode = True
os.environ["PYTHONDONTWRITEBYTECODE"] = "1"
os.environ["DEMO_LAB_READONLY"] = "1"      # no real run started from the tests
PROJECT_ROOT = Path(__file__).resolve().parents[2]
LAB = PROJECT_ROOT / "demo_lab"
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

LABELS = ["LIVE", "EMPIRICAL REPLAY", "PRECOMPUTED", "ON-CHAIN READ-ONLY", "ON-CHAIN VERIFIED", "NON CONFIRMÉ",
          "NON DISPONIBLE"]


def app_test():
    from streamlit.testing.v1 import AppTest
    at = AppTest.from_file(str(LAB / "app.py"), default_timeout=600)
    at.run()
    clean(at)
    return at


def clean(at):
    assert not at.exception, [x.value for x in at.exception]
    assert not at.error, [x.value for x in at.error]


def page(at, rel):
    at.switch_page(rel).run()
    clean(at)
    return at


def md(block) -> str:
    return " ".join(m.value for m in block.markdown)


def chart_text(at) -> str:
    """Text of every Plotly chart of the page, after JSON DECODING of each figure: Plotly escapes non-ASCII
    characters (\\u00e9) when orjson is absent (env_v2), not when it is present; the decoded text is the same."""
    import json
    return " ".join(json.dumps(json.loads(x.proto.spec), ensure_ascii=False) for x in at.get("plotly_chart"))


def badges(block) -> set:
    return {html.unescape(b) for b in re.findall(r'class="ds-badge"[^>]*>([^<]+)<', md(block))}


def main_badges(at) -> set:
    return badges(at.main)


def drop_stale(at, prefix: str):
    """AppTest keeps the elements of the previous page after a page switch made BY THE SCRIPT (st.switch_page in the
    app; the browser clears them), and would replay their state (a stale button even fires its callback): remove the
    widgets of the previous page (key prefix) from the tree before the next run."""
    def walk(node):
        kids = getattr(node, "children", None)
        if not isinstance(kids, dict):
            return
        for k in list(kids):
            if str(getattr(kids[k], "key", None) or "").startswith(prefix):
                del kids[k]
            else:
                walk(kids[k])
    walk(at._tree)
    return at


# ------------------------------------------------------------------------------------------- console helpers
import copy  # noqa: E402

FORBIDDEN_VISIBLE = ("simulation", "simulé", "rejoué", "illustratif", "pas un trafic réel",     # sign-flip shown
                     "classe rare", "hors ligne", "perspective", "erreur", "traceback", "exception", "nb07", "laboratoire")
FORBIDDEN_LABELS = ("EMPIRICAL REPLAY", "NON DISPONIBLE", "NON CONFIRMÉ", "PORT FERMÉ", "SIMULATION")


def visible(block) -> str:
    """Text a viewer reads (styles, tags, tooltip attributes and the sidebar legend removed)."""
    h = " ".join(m.value for m in block.markdown if not m.value.startswith('<div class="ds-legend">'))
    h = re.sub(r"<style.*?</style>", " ", h, flags=re.S)
    h = re.sub(r"<[^>]+>", " ", h)
    return " ".join(html.unescape(h).split())


def provenances(block) -> list:
    """Labels of every « ⓘ provenance » tooltip of a block."""
    return [x for p in re.findall(r'class="cs-prov" data-prov="([^"]+)"', md(block)) for x in html.unescape(p).split("|")]


def open_run(at, folder):
    """The run shown by page 2, as « Historique » opens it."""
    at.session_state["p3_run"] = folder
    at.run()
    clean(at)
    return at


def forbidden_in(text: str) -> list:
    low = text.lower()
    for allowed in ("limites de cpu des objets iot non simulées", "benign rejoué", "le trafic rejoué est normal"):
        low = low.replace(allowed, "")      # sentence of a demonstration run
    return [w for w in FORBIDDEN_VISIBLE if w in low] + [w for w in FORBIDDEN_LABELS if w in text]


class StubReader:
    """Replaces utils.besu_reader.read_onchain_snapshot (no subprocess, no Besu contact)."""

    def __init__(self, snap):
        self.snap, self.calls, self.runs = snap, 0, []

    def __call__(self, run=None):
        self.calls += 1
        self.runs.append(run)
        return copy.deepcopy(self.snap)

    def clear(self):
        pass


def offline():
    return {"schema": "besu_readonly_v1", "ok": False, "status": "OFFLINE", "reason": "no answer (stub)", "rounds": {},
            "agents": [], "call_errors": [], "contract_address": None, "chain_id": None, "block_number": None,
            "current_round": None}


def simulated_live_v2(refs):
    """Snapshot built from the v2 run REGISTRY (test stub, never presented as a chain contact)."""
    rounds = {str(r): {"roundPhase": 5, "roundVoteCount": v["n_votes"], "roundExpectedVoteCount": v["n_expected"],
                       "roundActiveCount": v["n_active"], "roundGlobalModelHash": "0x" + v["model_hash"],
                       "roundMerkleRoot": "0x" + v["root"]} for r, v in refs["rounds"].items()}
    last = refs["rounds"][max(refs["rounds"])]
    agents = [{"address": adr, "trust": int(round(last["trust"][n] * 1000)), "excluded": n in last["excluded"],
               "active_in_round": {str(r): n in v["active"] for r, v in refs["rounds"].items()}}
              for n, adr in refs["adresses"].items()]
    return {"schema": "besu_readonly_v1", "status": "ON-CHAIN READ-ONLY", "ok": True, "reason": None,
            "run": refs["scenario"], "contract_address": refs["contrat"], "chain_id": 1337, "block_number": 424242,
            "current_round": len(rounds), "rounds": rounds, "agents": agents, "call_errors": []}


def install(stub):
    from demo_lab.core import resources  # noqa: F401  (dashboard/ on sys.path)
    import utils.besu_reader as br
    orig = br.read_onchain_snapshot
    br.read_onchain_snapshot = stub
    return lambda: setattr(br, "read_onchain_snapshot", orig)


def free_port() -> int:
    import socket
    with socket.socket() as so:
        so.bind(("127.0.0.1", 0))
        return so.getsockname()[1]


class LLMDown:
    """Context: the LLM v2 server is considered absent (free port)."""

    def __enter__(self):
        from src_fl import demo_v2
        self.old, demo_v2.LLM_PORT = demo_v2.LLM_PORT, free_port()
        return self

    def __exit__(self, *a):
        from src_fl import demo_v2
        demo_v2.LLM_PORT = self.old


def log_size() -> int:
    """Size of demo_lab/logs/console.log (0 if absent): an error logged by the console changes it."""
    from demo_lab.core import safe
    return safe.LOG_FILE.stat().st_size if safe.LOG_FILE.exists() else 0


# ------------------------------------------------------------------------------------------- screen checks
RAW_TOKENS = ('"ok":', "Conv1d(", "LSTM(", "array(", "'ok':", "MSCNN_BiLSTM_Attention(")


def raw_dumps(at) -> list:
    """Raw objects written to the page (st.json, a dict, a PyTorch repr, a numpy repr): must be empty."""
    found = [f"st.json x{len(at.get('json'))}"] if at.get("json") else []
    for block in (at.main, at.sidebar):
        for m in list(block.markdown) + list(block.get("text")):
            v = str(m.value)
            hit = [t for t in RAW_TOKENS if t in v]
            if hit:
                found.append(f"{hit} in {v[:80]!r}")
    return found


def card_titles(block) -> list:
    h = md(block)
    pats = (r'class="dl-title">([^<]*)', r'class="v2-t">([^<]*)', r'class="ds-p3-banner-t">([^<]*)',
            r'class="cs-title"><span>([^<]*)', r'class="cx-sec"><span>([^<]*)', r'class="cx-h1">([^<]*)')
    return [html.unescape(t).strip() for p in pats for t in re.findall(p, h) if html.unescape(t).strip()]


def chart_titles(at) -> list:
    import json
    out = []
    for x in at.get("plotly_chart"):
        t = json.loads(x.proto.spec).get("layout", {}).get("title", {})
        t = t.get("text", "") if isinstance(t, dict) else str(t)
        if t:
            out.append(t)
    return out


def duplicates(at) -> list:
    """Card titles or chart titles shown twice on the current page."""
    from collections import Counter
    c = Counter(card_titles(at.main)) + Counter(chart_titles(at))
    return sorted(k for k, n in c.items() if n > 1)


# ------------------------------------------------------------------------------------------- design checks
EMOJI = re.compile("[\U0001F000-\U0001FAFF\u2600-\u27BF\u2B00-\u2BFF\uFE0F]")


def figures(at) -> list:
    """Decoded Plotly figures of the page."""
    import json
    return [json.loads(x.proto.spec) for x in at.get("plotly_chart")]


def section_titles(at) -> list:
    """Every title a viewer reads as a heading: card / section titles, page header, chart titles, tab labels and
    expander labels (icons are allowed on buttons only)."""
    tabs = [t.label for t in at.get("tab")]
    exps = [x.label for x in at.get("expander")]
    return card_titles(at.main) + card_titles(at.sidebar) + chart_titles(at) + tabs + exps


def emoji_titles(at) -> list:
    return [t for t in section_titles(at) if EMOJI.search(t)]


def legend_problems(at) -> list:
    """Figures whose legend could cover the title or an axis title: a shown legend must sit OUTSIDE the plot area on
    the right (x >= 1, xanchor left), below the title (y <= 1, yanchor top)."""
    bad = []
    for fig in figures(at):
        lay = fig.get("layout", {})
        title = (lay.get("title") or {}).get("text", "")
        shown = [t for t in fig.get("data", []) if t.get("showlegend", True) and t.get("name")]
        if lay.get("showlegend") is False or len(shown) < 2:
            continue
        lg = lay.get("legend") or {}
        if not (lg.get("x") is not None and lg["x"] >= 1 and lg.get("xanchor") == "left" and lg.get("y") is not None and lg["y"] <= 1
                and lg.get("yanchor") == "top"):
            bad.append((title, lg))
    return bad
