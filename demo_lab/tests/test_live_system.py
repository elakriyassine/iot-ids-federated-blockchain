"""Observer of the real runs: core/live_system.py, live_chain.py, live_docker.py.

A fake run GROWS in a temporary folder, round by round, from the files of the reference run (only read); `docker` is a
fake command runner; the chain is a local EVM (eth-tester) on which the blocks of the reference run are anchored. Checked:
progress round by round, half-written files ignored, a silent source marked « indisponible », closed lists of Docker and
Redis commands, no value of Redis and no password in any argument or output, no forbidden file opened, automatic
verification without a false MISMATCH on the round in progress, rebuilt blocks marked as such and compared with
registre.json, snapshot() never waiting for a slow source."""
import hashlib
import io
import json
import re
import shutil
import subprocess
import tempfile
import threading
import time
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

import _lab

from demo_lab.core import run_verdict as V
from demo_lab.core import live_chain as LC
from demo_lab.core import live_docker as LD
from demo_lab.core import live_system as LS
from src_fl import runs_v2 as R

try:
    import eth_tester  # noqa: F401
    from web3 import EthereumTesterProvider, Web3
    HAVE_EVM = True
except ImportError:
    HAVE_EVM = False

REF = R.dossier_run("2att_collusion_r1")
TAIL = 50
SECRET = "mot-de-passe-de-test-7f3a"
RUN_ID = "2att_collusion_r1-20261009142140"
FOLDERS = {p: R.DOSSIERS[p] for p in LS.PROCESSES}
VALIDATORS = [v["address"] for v in json.loads(R.RESEAU.read_text(encoding="utf-8"))["validators"]]


def ref_lines(p, name):
    path = REF / FOLDERS[p] / name
    return path.read_text(encoding="utf-8").splitlines() if path.exists() else []


class FakeRun:
    """A run that grows: add_round(r) writes what the runtime writes at the end of round r."""

    def __init__(self, folder, deployment=None):
        self.dir = Path(folder)
        for p in LS.PROCESSES:
            (self.dir / FOLDERS[p]).mkdir(parents=True, exist_ok=True)
        (self.dir / "run_id.txt").write_text(RUN_ID, encoding="ascii")
        (self.dir / "contract_deployed.json").write_text(json.dumps(deployment or json.loads(
            (REF / "contract_deployed.json").read_text(encoding="utf-8"))), encoding="utf-8")
        self.registry = json.loads((REF / "aggregateur" / "registre.json").read_text(encoding="utf-8"))
        self.history = json.loads((REF / "aggregateur" / "historique.json").read_text(encoding="utf-8"))

    def append(self, p, name, lines):
        with open(self.dir / FOLDERS[p] / name, "a", encoding="utf-8", newline="\n") as h:
            h.write("".join(x + "\n" for x in lines))

    def state(self, p, r, state):
        self.append(p, "journal.log", [f"[14:30:00] {p} | R{r:02d} etat {state}"])

    def write_registry(self, n, processes=LS.PROCESSES):
        for p in processes:
            (self.dir / FOLDERS[p] / "registre.json").write_text(json.dumps(self.registry[:n], indent=1), encoding="utf-8")

    def add_round(self, r, registry=True):
        for p in LS.PROCESSES:
            self.append(p, "acl.jsonl", [x for x in ref_lines(p, "acl.jsonl") if int(json.loads(x)["thread"]) == r])
            self.append(p, "transactions.jsonl", [x for x in ref_lines(p, "transactions.jsonl") if json.loads(x)["round"] == r])
            self.append(p, "journal.log", [x for x in ref_lines(p, "journal.log") if f"R{r:02d} " in x])
        if registry:
            self.write_registry(r)
        (self.dir / "aggregateur" / "historique.json").write_text(json.dumps(self.history[:r], indent=1), encoding="utf-8")


class FakeDocker:
    """Answers the 3 allowed commands; the secret is in the outputs on purpose: it must never come out."""

    def __init__(self, states=None, redis_code=0, slow_stats=0.0):
        names = LD.containers()
        self.states = {n: "running" for n in names} if states is None else states
        self.calls, self.redis_code, self.slow_stats = [], redis_code, slow_stats
        self.keys = 3

    def __call__(self, argv):
        self.calls.append(list(argv))
        out, err, code = "", "", 0
        if argv[1] == "inspect":
            rows = []
            for n in argv[4:]:
                s = self.states.get(n)
                if s:
                    rows.append(f"/{n}|{s}|{'healthy' if s == 'running' else ''}|2026-10-30T23:33:55.06Z|0001-01-01T00:00:00Z|0|false")
                else:
                    code, err = 1, f"Error: No such object: {n}"
            out = "\n".join(rows)
        elif argv[1] == "stats":
            time.sleep(self.slow_stats)
            out = "\n".join(f"{n}|3.33%|469.1MiB / 1.5GiB|1.2MB / 3kB" for n in argv[5:])
        else:
            code = self.redis_code
            err = f"auth {SECRET}"
            if code == 0:
                out = ("@@ping\nPONG\n@@memory\nused_memory:1234\nused_memory_peak:2345\nused_memory_human:1.2K\n"
                       f"requirepass:{SECRET}\n@@stats\ntotal_net_input_bytes:5000000\ntotal_net_output_bytes:6000\n"
                       f"total_commands_processed:12\ninstantaneous_ops_per_sec:3\nvaleur:{SECRET}\n@@dbsize\n{self.keys}\n"
                       f"@@scan\n       {self.keys}\n")
        return subprocess.CompletedProcess(argv, code, out, err)


class Silent(LC.Rpc):
    """A chain that never answers."""

    def __init__(self):
        super().__init__(transport=self._refuse)

    @staticmethod
    def _refuse(payload):
        raise OSError("refused")


def sources(**k):
    k.setdefault("runner", FakeDocker())
    k.setdefault("rpc", Silent())
    k.setdefault("state_reader", lambda: None)
    k.setdefault("background", False)
    k.setdefault("scale", _lab_scale())
    k["chain_id"] = k["chain_id"] if "chain_id" in k else 1337
    return LS.Sources(**k)


def _lab_scale():
    from demo_soc.services import fl_service
    return fl_service.read_contract_constants(_lab.PROJECT_ROOT)["raw"]["TRUST_SCALE"]


class ClosedLists(unittest.TestCase):
    def test_allowed_commands(self):
        names = list(LD.containers())
        self.assertEqual(len(names), 12)
        for argv in (["docker", "inspect", "-f", LD.INSPECT_TEMPLATE, *names],
                     ["docker", "stats", "--no-stream", "--format", LD.STATS_TEMPLATE, *names],
                     ["docker", "exec", LD.REDIS_CONTAINER, "sh", "-c", LD.redis_script(tuple(LD.REDIS_COMMANDS), RUN_ID)],
                     ["docker", "exec", LD.REDIS_CONTAINER, "sh", "-c", LD.redis_script(("ping",))]):
            self.assertTrue(LD.allowed_argv(argv), argv)

    def test_everything_else_is_refused_and_never_started(self):
        n = next(x for x in LD.containers() if x != LD.REDIS_CONTAINER)
        env = 'export REDISCLI_AUTH="$REDIS_PASSWORD"; '
        refused = [["docker", "ps"], ["docker", "logs", n], ["docker", "rm", n], ["docker", "stop", n], ["docker", "start", n],
                   ["docker", "compose", "config"], ["docker", "inspect", n], ["docker", "inspect", "-f", "{{json .}}", n],
                   ["docker", "inspect", "-f", "{{.Config." + "Env}}", n], ["docker", "inspect", "-f", LD.INSPECT_TEMPLATE, "besu-validator-1"],
                   ["docker", "inspect", "-f", LD.INSPECT_TEMPLATE, "docker_redis_1"], ["docker", "stats", n],
                   ["docker", "stats", "--no-stream", "--format", "{{json .}}", n], ["docker", "exec", n, "sh", "-c", LD.redis_script(("ping",))],
                   ["docker", "exec", LD.REDIS_CONTAINER, "redis-cli", "PING"], ["powershell", "-c", "docker ps"]]
        for command in ("redis-cli GET x", "redis-cli KEYS *", "redis-cli MONITOR", "redis-cli CONFIG GET requirepass", "redis-cli DUMP x",
                        "redis-cli LRANGE x 0 -1", "redis-cli --scan --pattern '*'", "redis-cli --scan --pattern 'fix3:a:*'",
                        "redis-cli INFO", "env", "echo $REDIS_PASSWORD", "redis-cli PING; env"):
            refused.append(["docker", "exec", LD.REDIS_CONTAINER, "sh", "-c", env + command])
        refused.append(["docker", "exec", LD.REDIS_CONTAINER, "sh", "-c", "redis-cli PING"])     # no password: no access
        fake = FakeDocker()
        for argv in refused:
            with self.subTest(argv):
                self.assertFalse(LD.allowed_argv(argv))
                with self.assertRaises(LD.CommandRefused):
                    LD.run(argv, fake)
        self.assertEqual(fake.calls, [])

    def test_redis_script_refuses_other_commands_and_unsafe_run_ids(self):
        for bad in ("get", "keys", "monitor", "GET x"):
            with self.assertRaises(LD.CommandRefused):
                LD.redis_script((bad,))
        for bad in ("a b", "a;env", "a'", "*", "a:*", ""):
            with self.assertRaises(LD.CommandRefused):
                LD.redis_script(("ping",), bad)

    def test_list_of_containers_comes_from_the_compose_files_without_v1(self):
        names = LD.containers()
        self.assertTrue(all(n.startswith("v2-") for n in names), names)

    def test_rpc_methods_are_closed(self):
        calls = []
        rpc = LC.Rpc(transport=lambda p: calls.append(p) or [])
        for m in ("eth_sendRawTransaction", "eth_sendTransaction", "eth_sign", "personal_unlockAccount", "eth_accounts", "admin_peers"):
            with self.assertRaises(ValueError):
                rpc.call(m)
            with self.assertRaises(ValueError):
                rpc.batch([("eth_blockNumber", ()), (m, ())])
        self.assertEqual(calls, [])

    def test_view_functions_are_closed(self):
        deployment = json.loads((REF / "contract_deployed.json").read_text(encoding="utf-8"))
        view = LC.ContractView(deployment)
        for name in ("openRound", "finalizeRound", "submitVote", "deployer", "getTrust"):
            with self.assertRaises(ValueError):
                view.call(name, 1)
        self.assertFalse(set(view.functions) - set(LC.VIEW_FUNCTIONS))


class RedisRead(unittest.TestCase):
    def test_password_never_in_arguments_nor_outputs(self):
        fake = FakeDocker()
        values = LD.read_redis(RUN_ID, fake)
        argv = fake.calls[0]
        self.assertNotIn(SECRET, " ".join(argv))
        self.assertIn('REDISCLI_AUTH="$REDIS_PASSWORD"', argv[5])         # the name of the variable, expanded in the container
        self.assertEqual(argv[:5], ["docker", "exec", LD.REDIS_CONTAINER, "sh", "-c"])
        self.assertNotIn(SECRET, json.dumps(values))
        self.assertEqual(values, {"pong": True, "used_memory": 1234, "used_memory_peak": 2345, "total_net_input_bytes": 5000000,
                                  "total_net_output_bytes": 6000, "total_commands_processed": 12, "instantaneous_ops_per_sec": 3,
                                  "dbsize": 3, "run_keys": 3})

    def test_a_failure_gives_a_sober_reason(self):
        with self.assertRaises(LD.DockerUnavailable) as e:
            LD.read_redis(RUN_ID, FakeDocker(redis_code=1))
        self.assertNotIn(SECRET, str(e.exception))

    def test_only_the_count_of_keys_comes_out(self):
        script = LD.redis_script(("dbsize",), RUN_ID)
        self.assertIn(f"redis-cli --scan --pattern 'fix3:{RUN_ID}:*' | wc -l", script)
        for word in (" GET", " KEYS", "MONITOR", "CONFIG", "DUMP", "LRANGE", "HGET"):
            self.assertNotIn(word, script)

    def test_whole_snapshot_is_free_of_the_password(self):
        with tempfile.TemporaryDirectory(prefix="fix12_") as d:
            FakeRun(d).add_round(1)
            fake = FakeDocker()
            for code in (0, 1):
                fake.redis_code = code
                s = LS.snapshot(d, sources(runner=fake), tail=TAIL)
                self.assertNotIn(SECRET, json.dumps(s, default=str))
        self.assertTrue(all(SECRET not in " ".join(c) for c in fake.calls))

    def test_redis_rate_between_two_reads(self):
        fake, clock = FakeDocker(), [1000.0]
        src = sources(runner=fake, clock=lambda: clock[0])
        src.refresh_docker()
        self.assertIsNone(src.redis_rate)
        clock[0] += 10
        original = fake.__call__

        class More:
            def __call__(self, argv):
                p = original(argv)
                if argv[1] == "exec":
                    p.stdout = p.stdout.replace("total_net_input_bytes:5000000", "total_net_input_bytes:5001000")
                return p
        src.runner = More()
        src.refresh_docker()
        self.assertEqual(src.redis_rate, 100.0)


class Containers(unittest.TestCase):
    def test_parsing(self):
        names = list(LD.containers())
        fake = FakeDocker(states={n: "running" for n in names[:2]} | {names[2]: "exited"})
        rows = LD.read_containers(names, fake)
        self.assertEqual(rows[names[0]]["state"], "running")
        self.assertEqual(rows[names[0]]["health"], "healthy")
        self.assertEqual(rows[names[2]]["state"], "exited")
        self.assertEqual(rows[names[3]]["state"], "absent")
        self.assertIsNone(rows[names[0]]["finished_at"])
        self.assertEqual(LD.read_stats(names[:1], fake)[names[0]],
                         {"cpu_pct": 3.33, "mem_mib": 469.1, "mem_limit_mib": 1536.0, "net_in_bytes": 1200000.0, "net_out_bytes": 3000.0})

    def test_source_cut_marked_unavailable(self):
        def absent(argv):
            raise FileNotFoundError("docker")

        def late(argv):
            raise subprocess.TimeoutExpired(argv, 1)

        def stopped(argv):
            return subprocess.CompletedProcess(argv, 1, "", "cannot connect to the Docker daemon")
        with tempfile.TemporaryDirectory(prefix="fix12_") as d:
            FakeRun(d).add_round(1)
            for runner in (absent, late, stopped):
                s = LS.snapshot(d, sources(runner=runner))
                for key in ("containers", "redis"):
                    self.assertEqual((s[key]["state"], s[key]["label"]), ("indisponible", "NON DISPONIBLE"), key)
                    self.assertIsNone(s[key]["value"])
                    self.assertTrue(s[key]["reason"])
                self.assertEqual(s["rounds"]["state"], "ok")

    def test_redis_container_stopped(self):
        states = {n: "running" for n in LD.containers()}
        states[LD.REDIS_CONTAINER] = "exited"
        fake = FakeDocker(states=states)
        with tempfile.TemporaryDirectory(prefix="fix12_") as d:
            FakeRun(d).add_round(1)
            s = LS.snapshot(d, sources(runner=fake))
        self.assertEqual(s["redis"]["reason"], "conteneur Redis arrêté")
        self.assertFalse([c for c in fake.calls if c[1] == "exec"])
        self.assertFalse([c for c in fake.calls if c[1] == "stats" and LD.REDIS_CONTAINER in c])


class GrowingRun(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="fix12_"))
        self.addCleanup(shutil.rmtree, self.tmp, ignore_errors=True)
        self.run_ = FakeRun(self.tmp / "run")
        self.src = sources(state_reader=lambda: {"run_id": RUN_ID, "statut": "en_cours", "rounds": 10})

    def look(self):
        return LS.snapshot(self.run_.dir, self.src, tail=TAIL)

    def test_progress_round_by_round(self):
        for n in range(1, 4):
            self.run_.add_round(n)
            s = self.look()
            self.assertEqual(s["progress"]["value"]["rounds_done"], n)
            self.assertEqual(len(s["rounds"]["value"]), n)
            self.assertEqual(s["registry"]["value"]["processes"]["ESP32"]["blocks"], n)
            self.assertTrue(s["registry"]["value"]["copies_identical"])
            self.assertTrue(all(x["intact"] for x in s["registry"]["value"]["processes"].values()))
            self.assertEqual(s["run"]["status"], "en_cours")
            self.assertTrue(s["run"]["live"])
        self.assertGreater(s["messages"]["value"]["sent"], 100)
        self.assertEqual(s["transactions"]["value"]["n"], 90)
        self.assertEqual(s["progress"]["value"]["n_rounds"], 10)
        self.assertEqual(s["progress"]["value"]["eta_s"], 7 * s["progress"]["value"]["mean_round_s"])

    def test_seven_phases(self):
        self.run_.add_round(1)
        expected = [("ENTRAINEMENT", None, 0), ("PUBLICATION", None, 1), ("EVALUATION_PAIRS", None, 2), ("VOTE", None, 3),
                    ("CONSENSUS", "CONSENSUS", 4), ("VERIFICATION_GLOBAL", "AGREGATION", 5),
                    ("VERIFICATION_GLOBAL", "PUBLICATION_GLOBAL", 5), ("REGISTRE", "BLOCKCHAIN", 6)]
        self.run_.state(R.AGREGATEUR, 2, "OUVERTURE_ROUND")
        for agent_state, agg_state, index in expected:
            for a in R.NOMS:
                self.run_.state(a, 2, agent_state)
            if agg_state:
                self.run_.state(R.AGREGATEUR, 2, agg_state)
            p = self.look()["progress"]["value"]
            self.assertEqual((p["round"], p["phase_index"], p["phase"]), (2, index, LS.PHASES[index]), agent_state)
        self.assertIsNotNone(p["round_started_at"])
        self.assertIsNotNone(p["round_elapsed_s"])
        self.run_.add_round(2)
        p = self.look()["progress"]["value"]
        self.assertEqual((p["rounds_done"], p["phase_index"]), (2, None))

    def test_slowest_agent_decides_the_phase(self):
        self.run_.add_round(1)
        self.run_.state(R.AGREGATEUR, 2, "COLLECTE")
        for a in R.NOMS:
            if a != "ESP32":
                self.run_.state(a, 2, "VOTE")
        self.run_.state("ESP32", 2, "ENTRAINEMENT")
        self.assertEqual(self.look()["progress"]["value"]["phase_index"], 0)
        self.run_.state("ESP32", 2, "PUBLICATION")
        self.assertEqual(self.look()["progress"]["value"]["phase_index"], 1)

    def test_anchoring_is_not_hidden_by_agents_already_in_the_next_round(self):
        """Run of 31/10/2026: agents enter R2 at 11:30:57, the aggregator anchors R1 until 11:31:11."""
        self.run_.state(R.AGREGATEUR, 1, "OUVERTURE_ROUND")
        self.run_.state(R.AGREGATEUR, 1, "BLOCKCHAIN")
        for a in R.NOMS:
            self.run_.state(a, 1, "REGISTRE")
            self.run_.state(a, 2, "ATTENTE_ROUND")
        p = self.look()["progress"]["value"]
        self.assertEqual((p["round"], p["phase_index"], p["phase"]), (1, 6, "Ancrage"))

    def test_no_phase_is_missed_even_between_two_reads(self):
        """Nothing is read while the whole round goes by: the 7 phases still come from the sequence of the journal."""
        line = lambda t, p, r, s: f"[{t}] {p} | R{r:02d} etat {s}"
        self.run_.append(R.AGREGATEUR, "journal.log", [line("11:27:17", R.AGREGATEUR, 1, "OUVERTURE_ROUND"), line("11:27:35", R.AGREGATEUR, 1, "COLLECTE")])
        for a, delay in zip(R.NOMS, (120, 60, 30, 20, 10)):
            mm, ss = divmod(35 + delay, 60)
            self.run_.append(a, "journal.log", [line("11:27:35", a, 1, "ENTRAINEMENT"), line(f"11:{27 + mm:02d}:{ss:02d}", a, 1, "PUBLICATION"),
                                                line("11:29:40", a, 1, "EVALUATION_PAIRS"), line("11:29:50", a, 1, "VOTE"),
                                                line("11:30:31", a, 1, "CONSENSUS"), line("11:30:31", a, 1, "VERIFICATION_GLOBAL"),
                                                line("11:30:57", a, 1, "REGISTRE"), line("11:30:57", a, 2, "ATTENTE_ROUND")])
        self.run_.append(R.AGREGATEUR, "journal.log", [line("11:30:31", R.AGREGATEUR, 1, "CONSENSUS"), line("11:30:40", R.AGREGATEUR, 1, "AGREGATION"),
                                                       line("11:30:57", R.AGREGATEUR, 1, "PUBLICATION_GLOBAL"), line("11:30:57", R.AGREGATEUR, 1, "BLOCKCHAIN"),
                                                       "[11:31:11] aggregateur | R01 | Val F1=0.5368 | consensus={} | 14s"])
        rows = self.look()["progress"]["value"]["phase_history"][1]
        self.assertEqual([x["phase"] for x in rows], list(LS.PHASES))
        self.assertEqual([x["duration_s"] for x in rows], [138.0, 5.0, 10.0, 41.0, 9.0, 17.0, 14.0])

    def test_a_short_phase_without_its_own_line_is_kept(self):
        """A later phase has started: the earlier ones took place, with a duration of zero if needed."""
        self.run_.state(R.AGREGATEUR, 1, "OUVERTURE_ROUND")
        self.run_.state(R.AGREGATEUR, 1, "BLOCKCHAIN")
        rows = self.look()["progress"]["value"]["phase_history"][1]
        self.assertEqual([x["phase"] for x in rows], list(LS.PHASES))
        self.assertEqual(rows[0]["duration_s"], 0.0)

    def test_excluded_agents_do_not_hold_the_phase(self):
        for r in range(1, 8):
            self.run_.add_round(r)
        self.run_.state(R.AGREGATEUR, 8, "COLLECTE")
        for a in ("ESP32", "RPi_3", "Jetson_Nano"):
            self.run_.state(a, 8, "VOTE")
        self.assertEqual(self.look()["progress"]["value"]["phase_index"], 3)

    def test_half_written_files_are_ignored(self):
        self.run_.add_round(1)
        self.look()
        h = self.run_.dir / "aggregateur" / "historique.json"
        full = json.dumps(self.run_.history[:2], indent=1)
        h.write_text(full[:len(full) // 2], encoding="utf-8")                    # non-atomic rewrite, caught half way
        s = self.look()
        self.assertEqual(len(s["rounds"]["value"]), 1)
        h.write_text("", encoding="utf-8")
        self.assertEqual(len(self.look()["rounds"]["value"]), 1)
        h.write_text("[]", encoding="utf-8")                                     # never back to fewer rounds
        self.assertEqual(len(self.look()["rounds"]["value"]), 1)
        h.write_text(full, encoding="utf-8")
        self.assertEqual(len(self.look()["rounds"]["value"]), 2)

    def test_half_line_waits_and_bad_line_is_counted(self):
        self.run_.add_round(1)
        n = self.look()["messages"]["value"]["sent"]
        path = self.run_.dir / "aggregateur" / "acl.jsonl"
        line = json.dumps({"sens": "envoye", "performative": "inform", "protocol": "fl-global", "thread": 2, "destinataire": "ESP32", "t": 1.0})
        with open(path, "a", encoding="utf-8", newline="\n") as f:
            f.write(line[:20])
        s = self.look()["messages"]["value"]
        self.assertEqual((s["sent"], s["bad_lines"]), (n, 0))
        with open(path, "a", encoding="utf-8", newline="\n") as f:
            f.write(line[20:] + "\n{pas du json\n")
        s = self.look()["messages"]["value"]
        self.assertEqual((s["sent"], s["bad_lines"]), (n + 1, 1))

    def test_half_written_registry_keeps_the_last_valid_one(self):
        self.run_.add_round(1)
        self.look()
        p = self.run_.dir / "esp32" / "registre.json"
        p.write_text('[{"index"', encoding="utf-8")
        self.assertEqual(self.look()["registry"]["value"]["processes"]["ESP32"]["blocks"], 1)

    def test_writer_and_reader_at_the_same_time(self):
        self.run_.add_round(1)
        stop, seen = threading.Event(), []
        path = self.run_.dir / "aggregateur" / "historique.json"
        text = json.dumps(self.run_.history[:3], indent=1)

        def writer():
            while not stop.is_set():
                with open(path, "w", encoding="utf-8", newline="\n") as f:
                    f.write(text[:len(text) // 2])
                    f.flush()
                    f.write(text[len(text) // 2:])
        t = threading.Thread(target=writer)
        t.start()
        try:
            for _ in range(60):
                seen.append(len(LS.snapshot(self.run_.dir, self.src)["rounds"]["value"]))
        finally:
            stop.set()
            t.join(10)
        self.assertEqual(seen, sorted(seen))
        self.assertTrue(set(seen) <= {1, 3})

    def test_a_copy_behind_is_reported_without_a_false_difference(self):
        self.run_.add_round(1)
        self.run_.write_registry(2, ("ESP32", "RPi_3"))                          # agents write a few seconds before the others
        r = self.look()["registry"]["value"]
        self.assertTrue(r["copies_identical"])
        self.assertFalse(r["all_same_length"])
        self.assertEqual(r["common_blocks"], 1)

    def test_a_falsified_copy_is_reported(self):
        self.run_.add_round(2)
        path = self.run_.dir / "gateway" / "registre.json"
        reg = json.loads(path.read_text(encoding="utf-8"))
        reg[0]["contenu"]["confiance"]["Gateway"] = 1.5
        path.write_text(json.dumps(reg, indent=1), encoding="utf-8")
        r = self.look()["registry"]["value"]
        self.assertFalse(r["copies_identical"])
        self.assertFalse(r["processes"]["Gateway"]["intact"])
        self.assertTrue(r["processes"]["ESP32"]["intact"])

    def test_no_forbidden_file_is_opened(self):
        self.run_.add_round(1)
        decoys = ["." + "env", "report_" + "x.json", "attempt" + "1.json", "events_" + "history.json", "agent." + "key"]
        for name in decoys:
            (self.run_.dir / name).write_text("secret", encoding="utf-8")
            (self.run_.dir / "aggregateur" / name).write_text("secret", encoding="utf-8")
        opened, real = [], io.open

        def spy(file, *a, **k):
            if not isinstance(file, int):       # a descriptor is a pipe of subprocess (a background reader), not a file name
                opened.append(str(file))
            return real(file, *a, **k)
        with mock.patch("io.open", spy):
            LS.snapshot(self.run_.dir, self.src, tail=TAIL)
        self.assertTrue(opened)
        names = {Path(x).name for x in opened}
        self.assertFalse(names & set(decoys), names)
        allowed = {"run_id.txt", "run_demo.json", "contract_deployed.json", "resultat.json", "historique.json", "registre.json", "journal.log", "acl.jsonl",
                   "transactions.jsonl", "rejets.jsonl", "docker-compose-fix3.yml", "docker-compose-besu.yml",
                   "genesis.json", "network_config.json", "FLTrustRegistry.sol",
                   f"2att_collusion_r1__{R.DEFENSE}__s{R.GRAINE}.json"}
        self.assertFalse(names - allowed, names - allowed)

    def test_status_when_the_aggregator_stops_without_a_result(self):
        self.run_.add_round(1)
        fake = FakeDocker()
        fake.states["v2-fix3-aggregator"] = "exited"
        src = sources(runner=fake, state_reader=lambda: {"run_id": RUN_ID, "statut": "en_cours", "rounds": 10})
        s = LS.snapshot(self.run_.dir, src)
        self.assertEqual((s["run"]["status"], s["run"]["status_label"], s["run"]["live"]), ("interrompu", "interrompu", False))
        self.assertIsNotNone(s["run"]["finished_at"])
        self.assertEqual(s["progress"]["label"], "EMPIRICAL REPLAY")

    def test_finished_while_the_launcher_still_checks_the_run(self):
        """Run of 31/10/2026: the aggregator ends at 11:35:08, the launcher writes « termine » at 11:35:55."""
        self.run_.add_round(1)
        (self.run_.dir / "aggregateur" / "resultat.json").write_text('{"n_rounds": 1}', encoding="utf-8")
        fake = FakeDocker()
        fake.states["v2-fix3-aggregator"] = "exited"
        src = sources(runner=fake, state_reader=lambda: {"run_id": RUN_ID, "statut": "en_cours", "rounds": 1})
        run = LS.snapshot(self.run_.dir, src)["run"]
        self.assertEqual((run["status"], run["status_label"], run["live"]), ("termine", "terminé", False))

    def test_stopped_with_an_error_code_stays_interrupted_even_with_a_result(self):
        self.run_.add_round(1)
        (self.run_.dir / "aggregateur" / "resultat.json").write_text('{"n_rounds": 1}', encoding="utf-8")
        class Failed(FakeDocker):
            def __call__(self, argv):
                p = super().__call__(argv)
                if argv[1] == "inspect":
                    p.stdout = p.stdout.replace("v2-fix3-aggregator|exited||2026-10-30T23:33:55.06Z|0001-01-01T00:00:00Z|0|", "v2-fix3-aggregator|exited||2026-10-30T23:33:55.06Z|0001-01-01T00:00:00Z|137|")
                return p
        fake = Failed()
        fake.states["v2-fix3-aggregator"] = "exited"
        src = sources(runner=fake, state_reader=lambda: {"run_id": RUN_ID, "statut": "en_cours", "rounds": 1})
        self.assertEqual(LS.snapshot(self.run_.dir, src)["run"]["status"], "interrompu")

    def test_while_connecting_nothing_is_called_unavailable(self):
        """Before the first read has finished: « en cours de connexion », not « indisponible »."""
        self.run_.add_round(1)
        src = sources()
        src.refresh_files(self.run_.dir)
        s = src.compose(self.run_.dir)
        for key in ("containers", "xmpp", "redis", "chain", "verification"):
            self.assertEqual((s[key]["state"], s[key]["reason"], s[key]["value"]), ("connexion", "en cours de connexion", None), key)
            self.assertNotEqual(s[key]["label"], "NON DISPONIBLE", key)
        src.refresh_docker()
        src.refresh_run(self.run_.dir)
        s = src.compose(self.run_.dir)
        self.assertEqual(s["containers"]["state"], "ok")
        self.assertEqual(s["chain"]["state"], "indisponible")

    def test_redis_starting_is_connecting_and_a_real_failure_is_not(self):
        self.run_.add_round(1)
        states = {n: "running" for n in LD.containers()}
        class Starting(FakeDocker):
            def __call__(self, argv):
                p = super().__call__(argv)
                if argv[1] == "inspect":
                    p.stdout = p.stdout.replace("v2-fix3-redis|running|healthy|", "v2-fix3-redis|running|starting|")
                return p
        s = LS.snapshot(self.run_.dir, sources(runner=Starting(states=states, redis_code=1)))
        self.assertEqual(s["redis"]["state"], "connexion")
        s = LS.snapshot(self.run_.dir, sources(runner=FakeDocker(states=states, redis_code=1)))
        self.assertEqual((s["redis"]["state"], s["redis"]["reason"]), ("indisponible", "Redis ne répond pas"))

    def test_preheat_prepares_the_first_read_in_the_background(self):
        self.run_.add_round(1)
        src = sources(background=True)
        try:
            t0 = time.perf_counter()
            t = LS.preheat(src, self.run_.dir)
            self.assertLess(time.perf_counter() - t0, 0.5)
            t.join(120)
            self.assertFalse(t.is_alive())
            self.assertEqual(src._files_of(self.run_.dir).at is not None, True)
            self.assertIsNotNone(src.chain_errors.get(str(self.run_.dir)))                # silent chain here: tried, not blocking
        finally:
            src.stop()

    def test_states_of_this_module_are_those_of_the_runtime(self):
        src = (R.ROOT / "docker" / "fl_v2" / "sma.py").read_text(encoding="utf-8")
        for name, states in (("ETATS_AGENT", LS.AGENT_STATES), ("ETATS_AGREGATEUR", LS.AGGREGATOR_STATES)):
            text = src[src.index(name + " = ("):]
            self.assertEqual(tuple(re.findall(r'"([A-Z_]+)"', text[:text.index(")")])), states)

    def test_agent_view_is_the_last_state_of_its_journal(self):
        self.run_.state("ESP32", 1, "ENTRAINEMENT")
        self.run_.state("ESP32", 1, "VOTE")
        a = self.look()["agents"]["value"]
        self.assertEqual((a["ESP32"]["state"], a["ESP32"]["label"], a["ESP32"]["round"]), ("VOTE", "Vote", 1))
        self.assertEqual(a["ESP32"]["fraction"], 5 / 8)
        self.assertEqual(a["RPi_3"], {"state": None, "round": None, "label": None, "fraction": None})

    def test_events_are_read_not_written(self):
        rows = [{"round": 1, "consensus": {"A": "ACCEPTED", "B": "ACCEPTED"}, "nouveaux_exclus": [], "aucun_accepte": False, "val_f1": 0.5, "acceptes_malveillants": []},
                {"round": 2, "consensus": {"A": "ACCEPTED", "B": "REJECTED"}, "nouveaux_exclus": [], "aucun_accepte": True, "val_f1": 0.5, "acceptes_malveillants": []},
                {"round": 3, "consensus": {"A": "ACCEPTED", "B": "REJECTED"}, "nouveaux_exclus": ["B"], "aucun_accepte": False, "val_f1": 0.75, "acceptes_malveillants": []},
                {"round": 4, "consensus": {"A": "ACCEPTED"}, "nouveaux_exclus": [], "aucun_accepte": False, "val_f1": 0.7505, "acceptes_malveillants": []}]   # after an honest round: a rise, not a recovery
        files = SimpleNamespace(round_end={1: 10.0, 3: 30.0})
        ev = LS.event_feed(files, rows, [{"agent": "B", "round": 3, "block": 77}])
        self.assertEqual([(x["round"], x["kind"]) for x in ev], [(2, "detection"), (2, "gel"), (3, "rejet"), (3, "exclusion"), (3, "reprise")])
        self.assertIn("exclusion on-chain de B (bloc 77)", ev[3]["text"])
        self.assertEqual(ev[4]["text"], "reprise du F1 VAL : 0,500 → 0,750, seuls honnêtes après un modèle global figé au R2")
        self.assertIn("chaîne non lue", LS.event_feed(files, rows)[3]["text"])
        self.assertEqual((ev[0]["t"], ev[3]["t"]), (None, 30.0))

    def test_one_line_names_every_agent_excluded_in_a_round(self):
        """The exclusion of R7 of a collusion run names RPi_Zero AND Gateway, in the order of the agents."""
        row = {"round": 7, "consensus": {"RPi_Zero": "REJECTED", "Gateway": "REJECTED"}, "nouveaux_exclus": ["Gateway", "RPi_Zero"], "aucun_accepte": True,
               "val_f1": 0.5, "acceptes_malveillants": []}
        files = SimpleNamespace(round_end={7: 70.0})
        both = [{"agent": "Gateway", "round": 7, "block": 90}, {"agent": "RPi_Zero", "round": 7, "block": 90}]
        lines = [x["text"] for x in LS.event_feed(files, [row], both) if x["kind"] == "exclusion"]
        self.assertEqual(lines, ["exclusion on-chain de RPi_Zero et Gateway (bloc 90)"])
        lines = [x["text"] for x in LS.event_feed(files, [row], both[:1]) if x["kind"] == "exclusion"]
        self.assertEqual(lines, ["exclusion de RPi_Zero et Gateway (registre du round ; on-chain pour Gateway)"])
        lines = [x["text"] for x in LS.event_feed(files, [row], None) if x["kind"] == "exclusion"]
        self.assertEqual(lines, ["exclusion de RPi_Zero et Gateway (registre du round ; chaîne non lue)"])

    def test_a_recovery_follows_a_global_model_with_a_cheater_or_frozen(self):
        """The first round of honest agents only, right after a round whose global model held a cheater or stayed frozen, if the F1
        rises at the precision shown; never a simple variation of the F1."""
        def row(r, f1, bad=(), frozen=False):
            return {"round": r, "val_f1": f1, "acceptes_malveillants": list(bad), "aucun_accepte": frozen}
        rows = [row(1, 0.767, ["Gateway"]), row(2, 0.785), row(3, 0.813), row(4, 0.714, ["Gateway"]), row(5, 0.828), row(6, 0.804),
                row(7, 0.733, ["Gateway"]), row(8, 0.795), row(9, 0.698, ["Gateway"]), row(10, 0.797)]          # sign-flip of 02/11/2026
        self.assertEqual([x["round"] for x in LS.recoveries(rows)], [2, 5, 8, 10])
        self.assertEqual([x["cheaters"] for x in LS.recoveries(rows)][0], ["Gateway"])
        noise = [row(r, f) for r, f in enumerate((0.800, 0.812, 0.783, 0.830, 0.826, 0.803, 0.829), 1)]       # every global model honest
        self.assertEqual(LS.recoveries(noise), [], "a variation of the F1 is not a recovery")
        self.assertEqual(LS.recoveries([row(1, 0.5, frozen=True), row(2, 0.75)])[0]["after_frozen"], True)
        self.assertEqual(LS.recoveries([row(1, 0.5, ["G"]), row(2, 0.4)]), [], "the F1 must rise")
        self.assertEqual(LS.recoveries([row(1, 0.5, ["G"]), row(2, 0.5004)]), [], "a rise under the precision shown")
        self.assertEqual(LS.recoveries([row(1, 0.5, ["G"]), row(3, 0.75)]), [], "the round right after")
        self.assertEqual(LS.recoveries([row(1, 0.5, ["G"]), row(2, 0.75, ["G"])]), [], "honest agents only")

    def test_blobs_counted_once_per_publication(self):
        self.run_.add_round(1)
        m = self.look()["messages"]["value"]
        self.assertEqual(m["blobs"]["ESP32"], 1)
        self.assertEqual(m["blobs"][R.AGREGATEUR], 1)

    def test_tail_is_given_by_the_caller(self):
        self.run_.add_round(1)
        last = self.look()["messages"]["value"]["last"]
        self.assertEqual(len(last), TAIL)
        self.assertEqual([m["t"] for m in last], sorted(m["t"] for m in last))
        self.assertTrue({m["kind"] for m in last} <= {"envoye", "accepte", "refuse"})
        self.assertEqual(LS.snapshot(self.run_.dir, self.src)["messages"]["value"]["last"], [])

    def test_one_line_per_message_with_the_time_of_its_signature(self):
        rows = [{"sens": "envoye", "process": "ESP32", "destinataire": "aggregateur", "type": "update", "protocol": "fl-update", "performative": "inform", "round": 1, "t": 1.0},
                {"sens": "recu", "process": "aggregateur", "expediteur": "esp32@prosody", "protocol": "fl-update", "round": 1, "t": 1.1},
                {"sens": "accepte", "process": "aggregateur", "emetteur": "ESP32", "type": "update", "statut": "signature valide", "verif_ms": 12.3, "round": 1, "t": 1.2},
                {"sens": "accepte", "process": "ESP32", "emetteur": "ESP32", "type": "update", "statut": "signature valide", "verif_ms": 9.0, "round": 1, "t": 1.3},
                {"sens": "envoye", "process": "ESP32", "destinataire": "RPi_3", "type": "update", "protocol": "fl-update", "performative": "inform", "round": 1, "t": 1.4},
                {"sens": "refuse", "process": "Gateway", "emetteur_annonce": "ESP32", "type": "update", "statut": "signature absente", "round": 1, "t": 1.5}]
        self.assertEqual([(m["sender"], m["receiver"], m["kind"], m["verif_ms"], m["type"]) for m in LS.last_messages(rows, 10)],
                         [("ESP32", "aggregateur", "accepte", 12.3, "modèle local"), ("ESP32", "RPi_3", "envoye", None, "modèle local"),
                          ("ESP32", "Gateway", "refuse", None, "modèle local")])
        self.assertEqual(len(LS.last_messages(rows, 1)), 1)

    def test_an_acceptance_logged_before_the_sending_still_counts(self):
        rows = [{"sens": "accepte", "process": "RPi_3", "emetteur": "aggregateur", "type": "global", "statut": "signature valide", "round": 1, "t": 1.0},
                {"sens": "envoye", "process": "aggregateur", "destinataire": "RPi_3", "type": "global", "protocol": "fl-global", "performative": "inform", "round": 1, "t": 1.1}]
        self.assertEqual([(m["kind"], m["signature_ok"]) for m in LS.last_messages(rows, 10)], [("accepte", True)])


class DemonstrationRun(unittest.TestCase):
    """The proof tool says « vérifié » only if the comparison with the run of reference, measured round by round, allows it. The console
    no longer shows that comparison; core/run_verdict.py stays for the report."""

    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="fix12_"))
        self.addCleanup(shutil.rmtree, self.tmp, ignore_errors=True)
        self.run_ = FakeRun(self.tmp / "run")
        (self.run_.dir / LS.DEMO_FILE).write_text(json.dumps({"mode": "demonstration_acceleree", "reference": "run_2att_collusion_r1"}), encoding="utf-8")
        self.src = sources(state_reader=lambda: {"run_id": RUN_ID, "statut": "en_cours", "rounds": 2})

    def demo(self):
        reg = LS.read_json(self.run_.dir / "aggregateur" / "registre.json") or []
        result = V.compare_runs(reg, LS.read_json(REF / "aggregateur" / "registre.json"))
        return {**result, "text": V.conclusion(result), "verified": result["level"] in V.LEVELS and result["level"] != V.DECISION_GAP,
                "blocks_identical": result["level"] == V.BIT_IDENTICAL}

    def test_the_console_says_what_it_is_and_nothing_more(self):
        self.run_.add_round(1)
        s = LS.snapshot(self.run_.dir, self.src)
        self.assertEqual(s["run"]["demo"], {"is_demo": True, "banner": "run de démonstration accéléré : limites de CPU des objets IoT non simulées"})
        self.assertNotIn("reference", s)
        self.assertNotIn("reproducibility", s)

    def write_registry(self, change):
        reg = json.loads(json.dumps(self.run_.registry[:2]))
        change(reg)
        for p in LS.PROCESSES:
            (self.run_.dir / FOLDERS[p] / "registre.json").write_text(json.dumps(reg, indent=1), encoding="utf-8")

    def test_waiting_for_the_first_round(self):
        d = self.demo()
        self.assertFalse(d["verified"])
        self.assertEqual(d["text"], "comparaison au run de référence en attente du premier round")

    def test_identical_rounds_say_verified(self):
        self.run_.add_round(1)
        self.run_.add_round(2)
        d = self.demo()
        self.assertTrue(d["verified"] and d["blocks_identical"])
        self.assertEqual(d["level"], "IDENTIQUE AU BIT PRÈS")
        self.assertEqual(d["text"], "identique au bit près au run de référence (vérifié)")

    def test_one_update_hash_different_keeps_the_decisions_but_not_the_blocks(self):
        """Measured on 31/10/2026 without any acceleration: Jetson_Nano in R1, nothing else in the 10 rounds."""
        self.run_.add_round(2, registry=False)

        def change(reg):
            reg[0]["contenu"]["updates"]["Jetson_Nano"] = "5d7da0a2" + "0" * 56
            reg[0]["hash_bloc"] = "a" * 64
        self.write_registry(change)
        d = self.demo()
        self.assertTrue(d["verified"])
        self.assertFalse(d["blocks_identical"])
        self.assertEqual(sorted(d["rounds"][0]["updates_different"]), ["Jetson_Nano"])
        self.assertEqual(d["level"], "DÉCISIONS IDENTIQUES")
        self.assertEqual(d["text"], "décisions identiques au run de référence (vérifié)")

    def test_an_accepted_update_says_the_values_are_propagated(self):
        """The run of 31/10/2026 at 22:38: RPi_Zero accepted in R1, no decision differs, the values do."""
        self.run_.add_round(2, registry=False)

        def change(reg):
            reg[0]["contenu"]["updates"]["RPi_Zero"] = "e" * 64
            reg[0]["contenu"]["global_hash"] = "f" * 64
            reg[1]["contenu"]["scores"] = {}
            reg[0]["hash_bloc"] = "a" * 64
        self.write_registry(change)
        d = self.demo()
        self.assertTrue(d["verified"])
        self.assertFalse(d["blocks_identical"])
        self.assertEqual((d["level"], d["first_value_round"], d["origin"]), ("DÉCISIONS IDENTIQUES, VALEURS PROPAGÉES", 1, ["RPi_Zero"]))
        self.assertTrue(d["text"].endswith("décisions identiques au run de référence (vérifié), valeurs propagées depuis le round 1 "
                                           "(mise à jour acceptée de RPi_Zero)"), d["text"])
        self.assertNotIn("écart", d["text"])

    def test_values_alone_are_never_called_a_decision_gap(self):
        self.run_.add_round(2, registry=False)
        for field_, value in (("global_hash", "f" * 64), ("poids", {"x": 1.0}), ("scores", {}), ("f1_propres", {})):
            with self.subTest(field_):
                self.write_registry(lambda reg: reg[1]["contenu"].__setitem__(field_, value))
                d = self.demo()
                self.assertEqual(d["level"], "DÉCISIONS IDENTIQUES, VALEURS PROPAGÉES")
                self.assertNotIn("écart", d["text"])

    def test_a_different_decision_never_says_verified(self):
        self.run_.add_round(2, registry=False)
        for field_, value in (("consensus", {"ESP32": "REJECTED"}), ("votes", {}), ("confiance", {}), ("nouveaux_exclus", ["ESP32"])):
            with self.subTest(field_):
                self.write_registry(lambda reg: reg[1]["contenu"].__setitem__(field_, value))
                d = self.demo()
                self.assertFalse(d["verified"])
                self.assertEqual(d["level"], "ÉCART DE DÉCISION")
                self.assertIn("écart de décision mesuré avec le run de référence au round 2", d["text"])
                self.assertNotIn("vérifié", d["text"])

    def test_an_ordinary_run_is_never_called_a_demonstration(self):
        (self.run_.dir / LS.DEMO_FILE).unlink()
        self.run_.add_round(1)
        self.assertIsNone(LS.snapshot(self.run_.dir, sources())["run"]["demo"])

    def test_listed_as_a_demonstration(self):
        self.assertTrue(all(x["demo"] is False for x in LS.list_runs() if not x["name"].endswith("_demo")))


class ReferenceRun(unittest.TestCase):
    """The run of 09/10/2026, without Docker and without a chain: everything still answers, dated as a finished run."""

    @classmethod
    def setUpClass(cls):
        cls.s = LS.snapshot(REF, sources(), tail=TAIL)

    def test_finished_and_dated(self):
        run = self.s["run"]
        self.assertEqual((run["status"], run["live"], run["n_rounds"], run["run_id"]), ("termine", False, 10, RUN_ID))
        self.assertIsNotNone(run["finished_at"])
        for key in ("progress", "rounds", "registry", "messages", "transactions"):
            self.assertEqual((self.s[key]["state"], self.s[key]["label"]), ("ok", "EMPIRICAL REPLAY"), key)

    def test_values_read_from_the_files(self):
        run = R.charger_run("2att_collusion_r1")
        acl = R.stats_acl(run)
        m = self.s["messages"]["value"]
        self.assertEqual((m["sent"], m["received"], m["accepted"], m["refused"]), (acl["n_envoyes"], acl["n_recus"], acl["n_acceptes"], acl["n_refuses"]))
        tx = [t for p in run["transactions"].values() for t in p]
        self.assertEqual(self.s["transactions"]["value"]["n"], len(tx))
        self.assertEqual(self.s["transactions"]["value"]["gas"], sum(t["gas_utilise"] for t in tx))
        self.assertTrue(self.s["registry"]["value"]["copies_identical"])
        self.assertEqual(self.s["registry"]["value"]["common_blocks"], 10)

    def test_rounds_without_aggregation_are_said_clearly(self):
        rows = self.s["rounds"]["value"]
        for x in rows:
            frozen = 2 <= x["round"] <= 7
            self.assertEqual(x["aucun_accepte"], frozen, x["round"])
            self.assertEqual(x["note"], "aucun modèle agrégé ce round : modèle global inchangé" if frozen else None)
            self.assertEqual(x["global_inchange"], frozen, x["round"])
            if frozen:
                self.assertEqual(x["val_f1"], rows[0]["val_f1"])
                self.assertEqual(x["acceptes"], [])

    def test_attackers_aggregated_in_the_first_round_are_visible(self):
        rows = self.s["rounds"]["value"]
        self.assertEqual(rows[0]["acceptes_malveillants"], rows[0]["malveillants"])
        self.assertEqual(sorted(rows[0]["acceptes"]), sorted(rows[0]["malveillants"]))
        self.assertTrue(all(not x["acceptes_malveillants"] for x in rows[1:]))

    def test_chain_silent_means_unavailable(self):
        for key in ("chain", "verification"):
            self.assertEqual((self.s[key]["state"], self.s[key]["label"]), ("indisponible", "NON DISPONIBLE"), key)
            self.assertIsNone(self.s[key]["value"])

    def test_no_value_from_outside_the_run(self):
        self.assertNotIn("reference", self.s)
        self.assertNotIn("reproducibility", self.s)
        self.assertFalse(hasattr(LS, "nb07_reference"))

    def test_every_block_can_be_rebuilt_from_history_and_events(self):
        """The fallback of lot 2b, on real data: hash and votes taken from the registry as the events would give them."""
        registry = json.loads((REF / "aggregateur" / "registre.json").read_text(encoding="utf-8"))
        history = json.loads((REF / "aggregateur" / "historique.json").read_text(encoding="utf-8"))
        previous = R.GENESE
        for h, b in zip(history, registry):
            rebuilt = LS.reconstruct_block(h, b["contenu"]["updates"], b["contenu"]["votes"], previous)
            self.assertEqual(R.canon(rebuilt), R.canon(b), h["round"])
            previous = b["hash_bloc"]

    def test_runs_listed_newest_first_with_a_date(self):
        runs = LS.list_runs()
        self.assertIn(RUN_ID, [x["run_id"] for x in runs])
        dates = [x["started_at"] for x in runs]
        self.assertEqual(dates, sorted(dates, reverse=True))
        self.assertTrue(all(x["finished_at"] for x in runs if x["status"] == "termine"))


@unittest.skipUnless(HAVE_EVM, "eth-tester absent")
class LocalChain(unittest.TestCase):
    """Blocks of the reference run anchored on a local EVM, with the transactions of the runtime; the contract recomputes
    decisions and trust by itself. No contact with the v2 chain."""

    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="fix12_"))
        self.addCleanup(shutil.rmtree, self.tmp, ignore_errors=True)
        self.w3 = Web3(EthereumTesterProvider())
        accounts = self.w3.eth.accounts
        self.adr = {n: accounts[i + 1] for i, n in enumerate(R.NOMS)}
        self.agg = accounts[6]
        a = json.loads((Path(LS.__file__).parents[1] / "assets" / "FLTrustRegistry_session.json").read_text(encoding="utf-8"))
        tx = self.w3.eth.contract(abi=a["abi"], bytecode=a["bytecode"]).constructor(
            [self.adr[n] for n in R.NOMS], list(R.NOMS), self.agg).transact({"from": accounts[0]})
        rc = self.w3.eth.get_transaction_receipt(tx)
        self.contract = self.w3.eth.contract(address=rc.contractAddress, abi=a["abi"])
        self.run_ = FakeRun(self.tmp / "run", {"contract_address": rc.contractAddress, "block_number": rc.blockNumber, "abi": a["abi"]})
        self.calls = []
        self.rpc = LC.Rpc(transport=self.transport)
        self.src = sources(rpc=self.rpc, addresses={**self.adr, R.AGREGATEUR: self.agg}, chain_id=self.w3.eth.chain_id,
                           state_reader=lambda: {"run_id": RUN_ID, "statut": "en_cours", "rounds": 10})

    def transport(self, payload):
        """JSON-RPC as Besu answers it (hexadecimal), on top of the local EVM."""
        def hx(value):
            return "0x" + bytes(value).hex()

        def log(x):
            return {"address": x["address"], "topics": [hx(t) for t in x["topics"]], "data": hx(x["data"]),
                    "blockNumber": hex(x["blockNumber"]), "transactionHash": hx(x["transactionHash"])}

        def answer(method, params):
            e = self.w3.eth
            if method == "eth_blockNumber":
                return hex(e.block_number)
            if method == "eth_chainId":
                return hex(e.chain_id)
            if method == "eth_getCode":
                return hx(e.get_code(Web3.to_checksum_address(params[0])))
            if method == "eth_call":
                return hx(e.call({"to": Web3.to_checksum_address(params[0]["to"]), "data": params[0]["data"]}))
            if method == "eth_getLogs":
                q = params[0]
                return [log(x) for x in e.get_logs({"address": Web3.to_checksum_address(q["address"]),
                                                    "fromBlock": int(q["fromBlock"], 16), "toBlock": int(q["toBlock"], 16)})]
            if method == "eth_getBlockByNumber":
                return {"miner": VALIDATORS[0], "timestamp": hex(e.get_block(int(params[0], 16))["timestamp"])}
            if method == "qbft_getSignerMetrics":
                return [{"address": a, "proposedBlockCount": hex(7)} for a in VALIDATORS]
            if method == "eth_getTransactionReceipt":
                rc = e.get_transaction_receipt(params[0])
                return {"gasUsed": hex(rc["gasUsed"]), "blockNumber": hex(rc["blockNumber"]), "status": hex(rc["status"]), "from": rc["from"]}
            raise KeyError(method)
        out = []
        for q in payload:
            self.calls.append(q["method"])
            try:
                out.append({"id": q["id"], "result": answer(q["method"], q["params"])})
            except KeyError:
                out.append({"id": q["id"], "error": {"message": "not supported"}})
        return out

    def open_round(self, r):
        f = self.contract.functions
        c = self.run_.registry[r - 1]["contenu"]
        f.openRound(r).transact({"from": self.agg})
        for a in c["actifs"]:
            f.submitModelHash(r, bytes.fromhex(c["updates"][a])).transact({"from": self.adr[a]})
        f.startVotingPhase(r).transact({"from": self.agg})
        for v, votes in c["votes"].items():
            for k, d in votes.items():
                f.submitVote(r, self.adr[k], R.CODES_VOTE[d]).transact({"from": self.adr[v]})
        f.finalizeVoting(r).transact({"from": self.agg})

    def finish_round(self, r):
        f = self.contract.functions
        b = self.run_.registry[r - 1]
        f.registerGlobalModelHash(r, bytes.fromhex(b["contenu"]["global_hash"]), bytes.fromhex(b["racine_merkle"])).transact({"from": self.agg})
        f.finalizeRound(r).transact({"from": self.agg})

    def anchor(self, r):
        self.open_round(r)
        self.finish_round(r)

    def look(self):
        return LS.snapshot(self.run_.dir, self.src, tail=TAIL)

    def test_time_of_each_transaction_is_the_time_of_its_block(self):
        """The timestamp of the block of each transaction, read with the miner (eth_getBlockByNumber, already asked)."""
        self.anchor(1)
        self.run_.add_round(1)
        s = self.look()
        txs = s["chain"]["value"]["transactions"]
        self.assertTrue(txs)
        for t in txs:
            self.assertEqual(t["time"], self.w3.eth.get_block(t["block"])["timestamp"])

    def test_verify_again_keeps_the_time_of_each_line(self):
        """« Revérifier maintenant » never rewrites the time of a line ON-CHAIN VERIFIED; one line says when it was verified again."""
        from demo_lab.core import run_view as RV
        self.anchor(1)
        self.run_.add_round(1)
        first = self.look()["verification"]["value"]["rounds"][1]["at"]
        time.sleep(1.1)
        LS.verify_now(self.run_.dir, self.src)
        s = self.look()
        x = s["verification"]["value"]["rounds"][1]
        self.assertEqual(x["at"], first)
        self.assertGreater(x["rechecked_at"], first)
        rows = RV.log_events(s)
        self.assertEqual([r["t"] for r in rows if "ON-CHAIN VERIFIED" in r["text"] and r["round"] == 1], [first])
        again = [r for r in rows if r["text"].startswith("revérifié à")]
        self.assertEqual(len(again), 1)
        self.assertIn("1/1 rounds ON-CHAIN VERIFIED", again[0]["text"])

    def test_each_round_becomes_verified_without_any_action(self):
        for r in (1, 2):
            self.anchor(r)
            self.run_.add_round(r)
            s = self.look()
            v = s["verification"]["value"]
            self.assertEqual((v["n_rounds"], v["n_verified"], v["n_mismatch"]), (r, r, 0), v["rounds"])
            self.assertEqual(s["verification"]["label"], "ON-CHAIN VERIFIED")
            x = v["rounds"][r]
            self.assertEqual(x["n_ok"], x["n"])
            self.assertEqual(x["differences"], [])
            self.assertFalse(x["reconstructed"])
        chain = s["chain"]["value"]
        self.assertEqual(s["chain"]["label"], "ON-CHAIN READ-ONLY")
        self.assertEqual(chain["head"], self.w3.eth.block_number)
        self.assertEqual(chain["contract"], self.contract.address)
        rows = [t for t in chain["transactions"] if t["round"] == 1]
        kinds = {k: sum(t["type"] == k for t in rows) for k in {t["type"] for t in rows}}
        self.assertEqual(kinds, {"openRound": 1, "submitModelHash": 5, "startVotingPhase": 1, "submitVote": 20, "finalizeVoting": 1,
                                 "registerGlobalModelHash": 1, "finalizeRound": 1})
        self.assertTrue(all(t["gas"] > 0 and t["status"] == 1 and t["block"] > 0 and t["sender"] for t in rows))
        self.assertEqual({t["sender"] for t in rows if t["type"] == "openRound"}, {R.AGREGATEUR})

    def test_no_false_mismatch_while_the_next_round_is_running(self):
        """finalizeVoting of the next round changes getTrust: rounds already finished must stay verified."""
        for r in (1, 2):
            self.anchor(r)
            self.run_.add_round(r)
        self.assertEqual(self.look()["verification"]["value"]["n_verified"], 2)
        self.open_round(3)                                                     # R3: trust has moved, block not written yet
        self.src.verify_again(self.run_.dir)
        v = self.look()["verification"]["value"]
        self.assertEqual((v["n_verified"], v["n_mismatch"]), (2, 0), v["rounds"])
        self.assertNotEqual(self.contract.functions.getTrust(self.adr["Gateway"]).call(),
                            round(self.run_.registry[1]["contenu"]["confiance"]["Gateway"] * _lab_scale()))

    def test_a_round_not_finalized_is_not_compared_yet(self):
        self.open_round(1)
        self.run_.add_round(1)
        v = self.look()["verification"]["value"]
        self.assertEqual(v["n_rounds"], 0)
        self.finish_round(1)
        self.assertEqual(self.look()["verification"]["value"]["n_verified"], 1)

    def test_verified_rounds_are_not_read_again(self):
        for r in (1, 2):
            self.anchor(r)
            self.run_.add_round(r)
        self.look()
        self.calls.clear()
        self.look()
        self.assertNotIn("eth_call", self.calls)
        self.assertNotIn("eth_getTransactionReceipt", self.calls)
        self.src.verify_again(self.run_.dir)
        self.look()
        self.assertIn("eth_call", self.calls)

    def test_two_readers_never_read_the_chain_at_the_same_time(self):
        self.anchor(1)
        self.run_.add_round(1)
        self.look()
        chain = self.src.chains[str(self.run_.dir)]
        poll, running, overlaps = chain.poll, [], []

        def slow(to_block=None):
            overlaps.append(len(running))
            running.append(1)
            time.sleep(0.1)
            poll(to_block)
            running.pop()
        chain.poll = slow
        threads = [threading.Thread(target=self.src.refresh_chain, args=(self.run_.dir,)) for _ in range(3)]
        for t in threads:
            t.start()
        for t in threads:
            t.join()
        self.assertEqual(overlaps, [0, 0, 0])

    def test_exclusions_and_gas_of_the_deployment_read_on_the_chain(self):
        for r in range(1, 8):
            self.anchor(r)
        self.run_.add_round(1)
        v = self.look()["chain"]["value"]
        self.assertEqual(sorted((x["agent"], x["round"]) for x in v["exclusions"]), [("Gateway", 7), ("RPi_Zero", 7)])
        self.assertIsNone(v["deploy_gas"])            # no transaction_hash in this deployment file: not read, never invented

    def test_only_read_methods_leave_the_process(self):
        self.anchor(1)
        self.run_.add_round(1)
        self.look()
        self.assertTrue(set(self.calls) <= set(LC.READ_METHODS), set(self.calls))
        self.assertFalse(hasattr(self.src.chains[str(self.run_.dir)], "account"))

    def test_falsified_registry_gives_a_mismatch_with_its_field(self):
        self.anchor(1)
        self.run_.add_round(1)
        self.assertEqual(self.look()["verification"]["value"]["n_verified"], 1)
        reg = json.loads((self.run_.dir / "aggregateur" / "registre.json").read_text(encoding="utf-8"))
        voter = next(iter(reg[0]["contenu"]["votes"]))
        cand = next(iter(reg[0]["contenu"]["votes"][voter]))
        old = reg[0]["contenu"]["votes"][voter][cand]
        reg[0]["contenu"]["votes"][voter][cand] = "ACCEPT" if old != "ACCEPT" else "REJECT"
        (self.run_.dir / "aggregateur" / "registre.json").write_text(json.dumps(reg, indent=1), encoding="utf-8")
        self.src.verify_again(self.run_.dir)
        s = self.look()
        v = s["verification"]["value"]
        self.assertEqual((v["n_verified"], v["n_mismatch"]), (0, 1))
        self.assertIn("racine de Merkle", v["rounds"][1]["differences"])
        self.assertIn(f"vote {voter} → {cand}", v["rounds"][1]["differences"])
        self.assertEqual(s["verification"]["label"], "ON-CHAIN READ-ONLY")

    def test_chain_cut_marks_it_unavailable_and_keeps_only_dated_verifications(self):
        self.anchor(1)
        self.run_.add_round(1)
        self.assertEqual(self.look()["chain"]["state"], "ok")
        self.rpc.transport = Silent._refuse
        s = self.look()
        self.assertEqual((s["chain"]["state"], s["chain"]["label"]), ("indisponible", "NON DISPONIBLE"))
        self.assertIsNone(s["chain"]["value"])
        v = s["verification"]["value"]
        self.assertFalse(v["chain_answering"])
        self.assertEqual(v["n_verified"], 1)
        self.assertIsNotNone(v["rounds"][1]["at"])
        self.rpc.transport = self.transport
        self.assertEqual(self.look()["chain"]["state"], "ok")

    def test_wrong_chain_or_no_contract_refused(self):
        self.anchor(1)
        self.run_.add_round(1)
        src = sources(rpc=self.rpc, addresses={**self.adr, R.AGREGATEUR: self.agg}, chain_id=999)
        s = LS.snapshot(self.run_.dir, src)
        self.assertEqual(s["chain"]["reason"], "autre chaîne que la chaîne v2")
        other = FakeRun(self.tmp / "other", {"contract_address": "0x" + "1" * 40, "block_number": 0, "abi": self.contract.abi})
        other.add_round(1)
        src = sources(rpc=self.rpc, addresses={**self.adr, R.AGREGATEUR: self.agg}, chain_id=self.w3.eth.chain_id)
        self.assertEqual(LS.snapshot(other.dir, src)["chain"]["reason"], "aucun contrat à cette adresse")

    def test_missing_registry_rebuilt_marked_then_compared(self):
        self.anchor(1)
        self.run_.add_round(1, registry=False)
        s = self.look()
        r = s["registry"]["value"]
        self.assertEqual(r["reconstructed_rounds"], [1])
        self.assertEqual(r["source_reconstructed"], "reconstruit depuis historique.json et le contrat")
        self.assertEqual(R.canon(r["aggregator_blocks"][0]), R.canon(self.run_.registry[0]))
        v = s["verification"]["value"]
        self.assertEqual(v["n_verified"], 1)
        self.assertTrue(v["rounds"][1]["reconstructed"])
        self.assertFalse([d for d in [v["rounds"][1]["n"]] if d > 30], "votes and hashes not compared with themselves")
        self.run_.write_registry(1)
        r = self.look()["registry"]["value"]
        self.assertEqual(r["reconstructed_rounds"], [])
        self.assertEqual(r["comparison_with_registry"], [{"round": 1, "identical": True}])


class Background(unittest.TestCase):
    def test_a_slow_source_never_blocks_a_snapshot(self):
        with tempfile.TemporaryDirectory(prefix="fix12_") as d:
            FakeRun(d).add_round(1)
            src = sources(runner=FakeDocker(slow_stats=1.5), background=True)
            try:
                t0 = time.perf_counter()
                first = LS.snapshot(d, src, tail=TAIL)
                took = time.perf_counter() - t0
                self.assertLess(took, 1.0, "first snapshot")
                self.assertEqual(first["rounds"]["state"], "ok")
                self.assertEqual(len(first["rounds"]["value"]), 1)
                limit = time.monotonic() + 15
                while time.monotonic() < limit:
                    t0 = time.perf_counter()
                    s = LS.snapshot(d, src, tail=TAIL)
                    self.assertLess(time.perf_counter() - t0, 1.0)
                    if s["containers"]["state"] == "ok" and s["containers"]["value"]["v2-prosody"]["cpu_pct"] is not None:
                        break
                    time.sleep(0.1)
                self.assertEqual(s["containers"]["state"], "ok")
                self.assertEqual(s["containers"]["value"]["v2-prosody"]["cpu_pct"], 3.33)
                self.assertEqual(s["redis"]["value"]["dbsize"], 3)
            finally:
                src.stop()

    def test_no_read_when_no_page_is_asking(self):
        with tempfile.TemporaryDirectory(prefix="fix12_") as d:
            FakeRun(d).add_round(1)
            fake = FakeDocker()
            src = sources(runner=fake, background=True)
            # the real LLM server and Prosody port are not part of this test (a stopped LLM server costs its 1 s timeout per refresh)
            with mock.patch.object(LS, "IDLE_S", 0.2), mock.patch.object(LS, "DOCKER_PERIOD_S", 0.05), mock.patch.object(LS, "FILES_PERIOD_S", 0.05), \
                    mock.patch.object(LS.demo_v2, "sante_llm", lambda: None), mock.patch.object(LD, "probe_tcp", lambda port: False):
                try:
                    LS.snapshot(d, src)
                    time.sleep(0.6)
                    n = len(fake.calls)
                    self.assertGreater(n, 0)
                    time.sleep(0.5)
                    self.assertEqual(len(fake.calls), n)
                finally:
                    src.stop()


if __name__ == "__main__":
    unittest.main()
