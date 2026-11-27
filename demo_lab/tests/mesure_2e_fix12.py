"""Measures: where the time and the memory go in a real run. Read-only.

    python -B demo_lab/tests/mesure_2e_fix12.py --suivre             (second window, during the run: memory of the host)
    python -B demo_lab/tests/mesure_2e_fix12.py --analyser <run>...  (any finished run: no Docker, no chain)

Time: the 7 phases of each round from the sequence of the journals (core/live_system.phase_timeline, resolution 1 s), the
states of each process, the transactions by type. Memory: docker_stats.csv of the run (each container, and all of them at
the same instant) and, with --suivre, the console, the LLM server and the other big processes of the host, every 5 s.
Only docker/output/live/mesure_2e_<run>.json is written, by --suivre. No command line, no value of Redis is recorded.
"""
import argparse
import csv
import json
import re
import statistics
import sys
import time
from collections import Counter
from pathlib import Path

import _lab  # noqa: F401

from demo_lab.core import live_system as LS

R = LS.R
PERIOD_S = 5.0
UNITS = {"KiB": 1 / 1024, "MiB": 1.0, "GiB": 1024.0, "B": 1 / 1048576, "kB": 1 / 1024, "MB": 1.0, "GB": 1024.0}


def resume(values: list) -> dict:
    values = [v for v in values if v is not None]
    if not values:
        return {"n": 0}
    return {"n": len(values), "moyenne": round(statistics.mean(values), 1), "min": round(min(values), 1), "max": round(max(values), 1)}


def mib(text: str):
    m = re.match(r"\s*([\d.]+)\s*([A-Za-z]+)", text or "")
    return float(m.group(1)) * UNITS[m.group(2)] if m and m.group(2) in UNITS else None


def docker_memory(run: Path) -> dict:
    """Peak and mean of each container, CPU, and the sum at the same instant (docker_stats.csv, every 15 s or so)."""
    path = run / "docker_stats.csv"
    if not path.exists():
        return {}
    per, cpu, total = {}, {}, Counter()
    with open(path, encoding="utf-8-sig", newline="") as h:
        for row in csv.DictReader(h, delimiter=";"):
            used = mib(row["memoire"].split("/")[0])
            if used is None:
                continue
            per.setdefault(row["conteneur"], []).append(used)
            total[row["horodatage"]] += used
            m = re.match(r"([\d.]+)%", row["cpu"].strip())
            if m:
                cpu.setdefault(row["conteneur"], []).append(float(m.group(1)))
    return {"conteneurs": {c: {"pic_mio": round(max(v)), "moyenne_mio": round(statistics.mean(v)),
                               "cpu_moyen_pct": round(statistics.mean(cpu[c]), 1) if c in cpu else None} for c, v in sorted(per.items())},
            "somme_au_meme_instant_mio": {"pic": round(max(total.values())), "mediane": round(statistics.median(total.values()))} if total else None}


def analyse(run_dir) -> dict:
    run = Path(run_dir)
    files = LS.RunFiles(run)
    files.refresh(time.time())
    rows = sorted(files.history, key=lambda h: h["round"])
    per_phase, per_phase_5, per_phase_less, openings = {}, {}, {}, []
    per_round = {}
    for h in rows:
        r = h["round"]
        timeline = LS.phase_timeline(files, r)
        per_round[r] = {x["phase"]: x["duration_s"] for x in timeline}
        group = per_phase_5 if len(h["actifs"]) == len(R.NOMS) else per_phase_less
        for x in timeline:
            per_phase.setdefault(x["phase"], []).append(x["duration_s"])
            group.setdefault(x["phase"], []).append(x["duration_s"])
        opened = next((t for rr, s, t in files.states[R.AGREGATEUR] if rr == r and s == "OUVERTURE_ROUND"), None)
        collect = next((t for rr, s, t in files.states[R.AGREGATEUR] if rr == r and s == "COLLECTE"), None)
        if opened is not None and collect is not None:
            openings.append(collect - opened)
    states = {}
    for p, seq in files.states.items():
        d = {}
        for (r1, s1, t1), (_, _, t2) in zip(seq, seq[1:]):
            if t1 is not None and t2 is not None:
                d.setdefault(s1, []).append(t2 - t1)
        states[p] = {s: round(statistics.mean(v), 1) for s, v in d.items()}
    tx = {}
    for t in files.transactions:
        tx.setdefault(t["type"], []).append(t)
    tx_view = {k: {"n": len(v), "inclusion_moyenne_s": round(statistics.mean(x["inclusion_s"] for x in v), 2),
                   "gas_moyen": round(statistics.mean(x["gas_utilise"] for x in v))} for k, v in sorted(tx.items())}
    rounds_s = [h["t_round_s"] for h in rows]
    summed = sum(statistics.mean(v) for v in per_phase.values()) if per_phase else None
    return {"run": run.name, "rounds": len(rows), "duree_round_s": resume(rounds_s),
            "blockchain_agregateur_s": resume([h["t_blockchain_s"] for h in rows]),
            "phases_s": {p: resume(per_phase.get(p, [])) for p in LS.PHASES},
            "phases_part_du_round_pct": {p: round(100 * statistics.mean(per_phase[p]) / summed, 1) for p in LS.PHASES if p in per_phase} if summed else {},
            "phases_a_5_agents_s": {p: resume(per_phase_5.get(p, [])) for p in LS.PHASES},
            "phases_apres_exclusion_s": {p: resume(per_phase_less.get(p, [])) for p in LS.PHASES},
            "ouverture_dans_entrainement_s": resume(openings), "phases_par_round_s": per_round,
            "etats_par_processus_s": states, "transactions": tx_view, "memoire_docker": docker_memory(run)}


def categories():
    """RSS in MiB of the big processes of the host, by category. Command lines are only tested, never recorded."""
    import psutil
    out = {"console": 0.0, "llm": 0.0, "observateur": 0.0, "vmmem_docker": 0.0, "vs_code": 0.0, "chrome": 0.0, "edge": 0.0, "docker_desktop": 0.0, "autres": 0.0}
    for p in psutil.process_iter(["name", "memory_info"]):
        try:
            name, rss = (p.info["name"] or "").lower(), p.info["memory_info"].rss / 2 ** 20
            if name.startswith("python"):
                line = " ".join(p.cmdline()).lower()
                key = ("console" if "streamlit" in line else "llm" if "llm_server" in line
                       else "observateur" if "mesure_live" in line else "autres")
            elif name.startswith("vmmem"):
                key = "vmmem_docker"
            elif name == "code.exe":
                key = "vs_code"
            elif name == "chrome.exe":
                key = "chrome"
            elif name.startswith("msedge"):
                key = "edge"
            elif name.startswith("docker"):
                key = "docker_desktop"
            else:
                key = "autres"
            out[key] += rss
        except (psutil.Error, OSError, TypeError, AttributeError):
            continue
    v = psutil.virtual_memory()
    return out, v.available / 2 ** 20, v.total / 2 ** 20


def follow() -> int:
    limit = time.time() + 300
    while True:
        state = LS.read_state_file()
        if state and state.get("statut") in LS.ACTIVE_STATES:
            break
        if time.time() > limit:
            print("no run in progress: start demo\\lancer_systeme_reel.ps1 first")
            return 1
        time.sleep(1.0)
    run = LS.OUTPUT / state["dossier_run"]
    print(f"run {state['run_id']}: memory of the host every {PERIOD_S:.0f} s until the end", flush=True)
    samples, available, total, last = [], [], None, 0.0
    while True:
        cats, free, total = categories()
        samples.append(cats)
        available.append(free)
        if time.time() - last > 60:
            last = time.time()
            print(f"{time.strftime('%H:%M:%S')} disponible {free:.0f} Mio | console {cats['console']:.0f} | LLM {cats['llm']:.0f} | "
                  f"vmmem {cats['vmmem_docker']:.0f} | VS Code {cats['vs_code']:.0f} | Chrome {cats['chrome']:.0f}", flush=True)
        now = LS.read_state_file() or {}
        if now.get("statut") not in LS.ACTIVE_STATES:
            break
        time.sleep(PERIOD_S)
    host = {"total_mio": round(total), "disponible_min_mio": round(min(available)), "disponible_median_mio": round(statistics.median(available)),
            "pic_par_categorie_mio": {k: round(max(s[k] for s in samples)) for k in samples[0]},
            "mediane_par_categorie_mio": {k: round(statistics.median(s[k] for s in samples)) for k in samples[0]}, "echantillons": len(samples)}
    out = {"hote": host, **analyse(run)}
    (LS.LIVE / f"mesure_2e_{run.name}.json").write_text(json.dumps(out, indent=1, ensure_ascii=False), encoding="utf-8")
    print(json.dumps(out, indent=1, ensure_ascii=False))
    return 0


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--suivre", action="store_true")
    ap.add_argument("--analyser", nargs="*", default=None)
    a = ap.parse_args()
    if a.suivre:
        return follow()
    for d in a.analyser or []:
        print(json.dumps(analyse(d), indent=1, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    sys.exit(main())
