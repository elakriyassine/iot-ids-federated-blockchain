"""Measure of the observer during a REAL run, read-only, in a second window:

    python -B demo_lab/tests/mesure_live_fix12.py

One snapshot per second with the background readers of the page, until the run of docker/output/live/en_cours.json ends.
Reported: time of a snapshot and of each background read, delay between a line written in a container and its reading on
the host (shared folder of Docker Desktop), delay between finalizeRound and the verified tile, Redis values, snapshots
where a source was « en cours de connexion » or « indisponible », the 7 phases of each round (read from the sequence of the
journals). Only docker/output/live/mesure_live_<run>.json is written. Numbers only: no value of Redis is read.
"""
import json
import statistics
import sys
import time

import _lab

from demo_lab.core import live_system as LS

FIELDS = ("containers", "xmpp", "redis", "progress", "rounds", "registry", "messages", "transactions", "chain", "verification")


def summary(values: list) -> dict:
    if not values:
        return {"n": 0}
    return {"n": len(values), "median": round(statistics.median(values), 3), "max": round(max(values), 3)}


def main() -> int:
    limit = time.time() + 300
    state = None
    while time.time() < limit:
        state = LS.read_state_file()
        if state and state.get("statut") in LS.ACTIVE_STATES:
            break
        time.sleep(1)
    else:
        print("no run in progress: start demo\\lancer_systeme_reel.ps1 first")
        return 1
    run = LS.OUTPUT / state["dossier_run"]
    print(f"run {state['run_id']}: one snapshot per second", flush=True)
    src = LS.Sources()
    LS.preheat(src, run)                                 # as the console does when it opens
    took, reads, mount, verified = [], {}, [], {}
    unavailable, connecting, redis_keys, last_t = {k: 0 for k in FIELDS}, {k: 0 for k in FIELDS}, [], None
    last_print, n = 0.0, 0
    try:
        while True:
            t0 = time.perf_counter()
            s = LS.snapshot(run, src, tail=1)
            took.append(time.perf_counter() - t0)
            now, n = time.time(), n + 1
            for k, v in src.timings.items():
                reads.setdefault(k, []).append(v)
            for k in FIELDS:
                unavailable[k] += s[k]["state"] == "indisponible"
                connecting[k] += s[k]["state"] == "connexion"
            last = s["messages"]["value"]["last"]
            if last and last[-1]["t"] != last_t:
                last_t = last[-1]["t"]
                mount.append(now - last_t)
            p = s["progress"]["value"]
            if s["redis"]["state"] == "ok":
                redis_keys.append(s["redis"]["value"]["run_keys"])
            if s["verification"]["state"] == "ok":
                ends = {t["round"]: t["t_recu"] for t in LS.read_finalized(run)}
                for r, x in s["verification"]["value"]["rounds"].items():
                    if r not in verified and r in ends:
                        verified[r] = {"label": x["label"], "n_ok": x["n_ok"], "n": x["n"], "delai_s": round(x["at"] - ends[r], 2)}
            if now - last_print > 30:
                last_print = now
                print(f"{time.strftime('%H:%M:%S')} R{p['round']} {p['phase']} | snapshot {took[-1] * 1000:.0f} ms | "
                      f"tuiles {verified} | Redis {s['redis']['state']}", flush=True)
            if not s["run"]["live"]:
                break
            time.sleep(max(0.0, 1.0 - (time.perf_counter() - t0)))
    finally:
        src.stop()
    limit = time.time() + 300                            # the launcher checks the run after the end of the aggregator
    while time.time() < limit and (LS.read_state_file() or {}).get("statut") in LS.ACTIVE_STATES:
        time.sleep(1)
    final = LS.snapshot(run, LS.Sources(background=False), tail=1)
    history = final["progress"]["value"]["phase_history"]
    out = {"run_id": state["run_id"], "snapshots": n, "snapshot_s": summary(took),
           "lectures_s": {k: summary(v) for k, v in reads.items()}, "delai_montage_s": summary(mount),
           "verification_par_round": verified, "connexion_par_champ": connecting, "indisponible_par_champ": unavailable,
           "redis_cles_du_run": {"max": max((x for x in redis_keys if x is not None), default=None), "lectures": len(redis_keys)},
           "phases_par_round": {r: [x["phase"] for x in rows] for r, rows in history.items()},
           "phase_moyenne_s": {k: round(v, 1) for k, v in final["progress"]["value"]["phase_mean_s"].items()},
           "fin": {"status": final["run"]["status_label"], "verifies": final["verification"]["value"] and final["verification"]["value"]["n_verified"],
                   "copies_identiques": final["registry"]["value"]["copies_identical"], "reconstruits": final["registry"]["value"]["reconstructed_rounds"]}}
    path = LS.LIVE / f"mesure_live_{run.name}.json"
    path.write_text(json.dumps(out, indent=1, ensure_ascii=False), encoding="utf-8")
    print(json.dumps(out, indent=1, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    sys.exit(main())
