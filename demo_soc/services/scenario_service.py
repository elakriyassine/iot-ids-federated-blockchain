"""
Replay scenarios of PAGE 1 (pure functions, no Streamlit, no I/O).

Each scenario is an ordered list of REAL TEST window indices. The prediction itself is LIVE; the window is
EMPIRICAL REPLAY. Design decisions:
  - 11 scenarios meeting the criteria (>= 20 windows, recall >= 0.95, mean confidence >= 0.90);
  - "Cas difficile : reconnaissance" = RECON-PORTSCAN (recall 0.5636, real errors shown);
  - "Trafic mixte" = every TEST window, order = numpy default_rng(42).permutation;
  - DDOS-SLOWLORIS excluded from the menu (14 windows only);
  - replay loops at the end, with a visible pass counter.
"""
import numpy as np

MIXED_SEED = 42
SCENARIOS = (
    {"key": "DNS_SPOOFING", "label": "DNS spoofing", "kind": "class", "class": "DNS_SPOOFING"},
    {"key": "DOS-HTTP_FLOOD", "label": "DoS HTTP flood", "kind": "class", "class": "DOS-HTTP_FLOOD"},
    {"key": "DOS-UDP_FLOOD", "label": "DoS UDP flood", "kind": "class", "class": "DOS-UDP_FLOOD"},
    {"key": "DOS-SYN_FLOOD", "label": "DoS SYN flood", "kind": "class", "class": "DOS-SYN_FLOOD"},
    {"key": "VULNERABILITYSCAN", "label": "Scan de vulnérabilités", "kind": "class", "class": "VULNERABILITYSCAN"},
    {"key": "BENIGN", "label": "Trafic bénin", "kind": "class", "class": "BENIGN"},
    {"key": "DDOS-ICMP_FRAGMENTATION", "label": "DDoS ICMP fragmentation", "kind": "class",
     "class": "DDOS-ICMP_FRAGMENTATION"},
    {"key": "DDOS-UDP_FRAGMENTATION", "label": "DDoS UDP fragmentation", "kind": "class",
     "class": "DDOS-UDP_FRAGMENTATION"},
    {"key": "MIRAI-GREETH_FLOOD", "label": "Botnet Mirai GRE-Eth flood", "kind": "class", "class": "MIRAI-GREETH_FLOOD"},
    {"key": "MIRAI-GREIP_FLOOD", "label": "Botnet Mirai GRE-IP flood", "kind": "class", "class": "MIRAI-GREIP_FLOOD"},
    {"key": "MIRAI-UDPPLAIN", "label": "Botnet Mirai UDP plain", "kind": "class", "class": "MIRAI-UDPPLAIN"},
    {"key": "HARD_RECON", "label": "Cas difficile : reconnaissance (RECON-PORTSCAN)", "kind": "class",
     "class": "RECON-PORTSCAN"},
    {"key": "MIXED", "label": "Trafic mixte (toutes classes, graine 42)", "kind": "mixed", "class": None},
)
SCENARIO_KEYS = tuple(s["key"] for s in SCENARIOS)


def get_scenario(key: str) -> dict:
    for s in SCENARIOS:
        if s["key"] == key:
            return s
    raise ValueError(f"unknown scenario {key!r}")


def build_order(scenario_key: str, y, classes) -> np.ndarray:
    """Ordered TEST indices of a scenario. ValueError if the class is absent (no substitute scenario)."""
    s = get_scenario(scenario_key)
    y = np.asarray(y).astype(int)
    if s["kind"] == "mixed":
        return np.random.default_rng(MIXED_SEED).permutation(len(y))
    names = [str(c) for c in classes]
    if s["class"] not in names:
        raise ValueError(f"class {s['class']!r} not in the label encoder")
    order = np.flatnonzero(y == names.index(s["class"]))
    if len(order) == 0:
        raise ValueError(f"no TEST window for {s['class']!r}")
    return order


def position(cursor: int, n: int) -> dict:
    """Window for replay step `cursor` (0-based) in an order of length n: loops, with a pass counter."""
    if n <= 0:
        raise ValueError("empty scenario")
    c = int(cursor)
    if c < 0:
        raise ValueError("negative cursor")
    return {"offset": c % n, "window_number": c % n + 1, "total": n, "pass_number": c // n + 1}
