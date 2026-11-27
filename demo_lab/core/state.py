"""
State of the SOC console kept in st.session_state, reset in one go, compared with a new session (tests).

« 🔄 Réinitialiser le système » clears the whole session state: traffic stopped and emptied, counters and alerts at
zero, investigation and report cleared, falsification cleared, guided demo stopped. Nothing else is touched: no file, no result,
no LLM server, no run; resources cached with st.cache_resource (model, explanations) stay loaded.
"""

PAGE1, PAGE3 = "views/p1_detection.py", "views/p3_preuve.py"


def reset(session_state) -> None:
    for k in list(session_state.keys()):
        del session_state[k]


def fingerprint(ss) -> dict:
    """What a presenter sees of the console state (no clock, no object identity): equal for a new session and for a
    session just reset."""
    def get(k):
        return ss[k] if k in ss else None

    p1, p3 = get("p1") or {}, get("p3") or {}
    stream = p1.get("stream")
    return {"traffic_running": bool(p1.get("running")), "events": len(stream.events) if stream else 0,
            "alerts": len(stream.alerts()) if stream else 0, "selected": p1.get("selected"),
            "reports": len(get("p1_report") or {}), "explanations": len(get("cs_expl") or {}),
            "verify": p3.get("verify") is not None, "tamper": p3.get("tamper") is not None, "run_opened": "p3_run" in ss,
            "guide": get("guide")}
