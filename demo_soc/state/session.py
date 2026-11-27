"""
Session state of PAGE 1. All counters are computed from the detections of THIS session (LIVE); nothing is preset.
Keys (prefix ds_): ds_scenario, ds_running, ds_cursor, ds_feed (latest first, capped), ds_stats, ds_last.
"""
import streamlit as st

FEED_MAX = 12
DEFAULT_SCENARIO = "DNS_SPOOFING"


def empty_stats() -> dict:
    return {"windows": 0, "correct": 0, "wrong": 0, "attacks": 0, "benign": 0}


def init_state() -> None:
    st.session_state.setdefault("ds_scenario", DEFAULT_SCENARIO)
    st.session_state.setdefault("ds_running", False)
    st.session_state.setdefault("ds_cursor", 0)
    st.session_state.setdefault("ds_feed", [])
    st.session_state.setdefault("ds_stats", empty_stats())


def reset_replay() -> None:
    """Called when the scenario changes or on RESET: stops the analysis and clears the session detections."""
    st.session_state["ds_running"] = False
    st.session_state["ds_cursor"] = 0
    st.session_state["ds_feed"] = []
    st.session_state["ds_stats"] = empty_stats()
    st.session_state.pop("ds_last", None)


def start() -> None:
    st.session_state["ds_running"] = True


def stop() -> None:
    st.session_state["ds_running"] = False


def record(stats: dict, feed: list, det: dict, meta: dict) -> None:
    """Add one LIVE detection to the session counters and feed (pure update of the given objects)."""
    stats["windows"] += 1
    if det["correct"] is True:
        stats["correct"] += 1
    elif det["correct"] is False:
        stats["wrong"] += 1
    if str(det["class_name"]).upper() == "BENIGN":
        stats["benign"] += 1
    else:
        stats["attacks"] += 1
    feed.insert(0, {**meta, "class_name": det["class_name"], "confidence": det["confidence"],
                    "true_class_name": det["true_class_name"], "correct": det["correct"],
                    "severity": det["severity"], "sev_color": det["sev_color"],
                    "mitre_id": det["mitre_id"], "mitre_technique": det["mitre_technique"]})
    del feed[FEED_MAX:]
