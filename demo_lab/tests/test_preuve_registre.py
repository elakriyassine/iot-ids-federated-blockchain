"""demo_lab/tests/preuve_registre_fix12.py: the verdict rule fixed before the test and the proofs that
registre.json existed during the run. A fake run is built in a temporary folder from the first 2 blocks of the reference
run; the tool is run as a subprocess, as the user runs it. The reference run is only read."""
import copy
import hashlib
import io
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import _lab

import preuve_registre_fix12 as PR

from demo_lab.core import run_verdict as V

TOOL = _lab.LAB / "tests" / "preuve_registre_fix12.py"
REF = _lab.PROJECT_ROOT / "docker" / "output" / "run_2att_collusion_r1"
PROCESSES = ("aggregateur", "esp32", "rpizero", "rpi3", "jetson", "gateway")
R2_OPEN = 2000.0


def sha(registry, n):
    return hashlib.sha256(json.dumps(registry[:n], indent=1).encode("utf-8")).hexdigest()


class Proof(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="fix12_"))
        self.addCleanup(shutil.rmtree, self.tmp, ignore_errors=True)
        self.run_dir = self.tmp / "run"
        self.blocks = json.loads((REF / "aggregateur" / "registre.json").read_text(encoding="utf-8"))[:2]
        self.hist = json.loads((REF / "aggregateur" / "historique.json").read_text(encoding="utf-8"))[:2]
        self.write_run(self.blocks)
        self.write_watch()

    def write_run(self, blocks, journal_after_r2=False):
        for p in PROCESSES:
            d = self.run_dir / p
            d.mkdir(parents=True, exist_ok=True)
            (d / "registre.json").write_text(json.dumps(blocks, indent=1), encoding="utf-8")
            line = lambda r: f"[00:00:0{r}] x | R{r:02d} registre.json ecrit : {r} bloc(s), sha256 {sha(blocks, r)}"
            state = "[00:00:02] x | R02 etat OUVERTURE_ROUND"
            lines = ["[00:00:00] x | R01 etat OUVERTURE_ROUND"]
            lines += [state, line(1), line(2)] if journal_after_r2 else [line(1), state, line(2)]
            (d / "journal.log").write_text("\n".join(lines) + "\n", encoding="utf-8")
        d = self.run_dir / "aggregateur"
        (d / "historique.json").write_text(json.dumps(self.hist), encoding="utf-8")
        (d / "transactions.jsonl").write_text("\n".join(json.dumps({"type": "openRound", "round": r, "t_recu": R2_OPEN * (r - 1)})
                                                        for r in (1, 2)) + "\n", encoding="utf-8")

    def write_watch(self, first=R2_OPEN - 100, present=False, incomplete=0):
        seen = {f"{p}:1": {"t": first, "sha256": sha(self.blocks, 1), "resultat_present": present} for p in PROCESSES}
        (self.tmp / "suivi.json").write_text(json.dumps({"lectures": 500, "json_incomplet": incomplete, "refus_ouverture": 0,
                                                         "premiere_vue": seen}), encoding="utf-8")

    def tool(self, watch="suivi.json"):
        r = subprocess.run([sys.executable, "-B", str(TOOL), "--analyser", "--run", str(self.run_dir), "--reference", str(REF),
                            "--suivi", str(self.tmp / watch)], capture_output=True, text=True, timeout=60)
        return r.returncode, r.stdout + r.stderr

    def altered(self, change):
        blocks = copy.deepcopy(self.blocks)
        change(blocks)
        return blocks

    def test_identical_blocks_acquired(self):
        code, out = self.tool()
        self.assertEqual(code, 0, out)
        self.assertIn("VERDICT BLOCS : ACQUIS ; VERDICT PRESENCE : ACQUIS", out)
        self.assertIn("R2: hash_bloc identique=True", out)

    def test_known_variant_means_run_again(self):
        for agent, hash_ in (("Gateway", "07911fc6" + "0" * 56), ("RPi_3", "28554089" + "0" * 56)):
            self.write_run(self.altered(lambda b: b[0]["contenu"]["updates"].__setitem__(agent, hash_)))
            code, out = self.tool()
            self.assertEqual(code, 2, out)
            self.assertIn("VERDICT BLOCS : RELANCER", out)

    def test_other_differences_stop(self):
        changes = {"vote": lambda b: b[0]["contenu"]["votes"]["ESP32"].__setitem__("RPi_3", "ACCEPT" if b[0]["contenu"]["votes"]["ESP32"]["RPi_3"] != "ACCEPT" else "REJECT"),
                   "unknown update": lambda b: b[0]["contenu"]["updates"].__setitem__("Gateway", "a" * 64),
                   "update of another agent": lambda b: b[0]["contenu"]["updates"].__setitem__("ESP32", "07911fc6" + "0" * 56),
                   "variant in R2": lambda b: b[1]["contenu"]["updates"].__setitem__("Gateway", "07911fc6" + "0" * 56),
                   "root": lambda b: b[1].__setitem__("racine_merkle", "f" * 64)}
        for label, change in changes.items():
            with self.subTest(label):
                self.write_run(self.altered(change))
                code, out = self.tool()
                self.assertEqual(code, 1, out)
                self.assertIn("VERDICT BLOCS : ARRET", out)
                self.assertIn("premiere difference", out)

    def test_block_written_after_entering_r2_refused(self):
        self.write_run(self.blocks, journal_after_r2=True)
        code, out = self.tool()
        self.assertEqual(code, 1)
        self.assertIn("VERDICT PRESENCE : NON ACQUIS", out)

    def test_logged_hash_different_from_the_final_file_refused(self):
        path = self.run_dir / "rpi3" / "journal.log"
        path.write_text(path.read_text(encoding="utf-8").replace(sha(self.blocks, 1), "e" * 64), encoding="utf-8")
        code, out = self.tool()
        self.assertEqual(code, 1)
        self.assertIn("VERDICT PRESENCE : NON ACQUIS", out)

    def test_seen_too_late_or_after_the_end_refused(self):
        for kwargs in ({"first": R2_OPEN + 5}, {"present": True}):
            with self.subTest(kwargs):
                self.write_watch(**kwargs)
                code, out = self.tool()
                self.assertEqual(code, 1, out)
                self.assertIn("VERDICT PRESENCE : NON ACQUIS", out)

    def test_without_the_watcher_nothing_is_claimed(self):
        code, out = self.tool(watch="absent.json")
        self.assertEqual(code, 1)
        self.assertIn("fichier absent", out)
        self.assertIn("VERDICT PRESENCE : NON ACQUIS", out)


class WithoutPythonPath(unittest.TestCase):
    """The tool is run by hand, from any folder, without PYTHONPATH (bug of 31/10/2026: No module named 'demo_lab')."""

    def test_demo_mode_starts_from_another_folder(self):
        env = {k: v for k, v in os.environ.items() if k != "PYTHONPATH"}
        with tempfile.TemporaryDirectory(prefix="fix12_") as d:
            env["PYTHONIOENCODING"] = "utf-8"
            r = subprocess.run([sys.executable, "-B", str(TOOL), "--demo", "--run", str(REF), "--reference", str(REF)], cwd=d, env=env,
                               capture_output=True, text=True, timeout=180, encoding="utf-8", errors="replace")
        self.assertNotIn("ModuleNotFoundError", r.stderr)
        self.assertNotIn("Traceback", r.stderr)
        self.assertIn("VERDICT", r.stdout)
        self.assertIn("IDENTIQUE AU BIT PRÈS", r.stdout)


VALIDATOR = json.loads((_lab.PROJECT_ROOT / "docker" / "besu" / "network_config.json").read_text(encoding="utf-8"))["validators"][0]


class FakeRpc:
    """eth_getTransactionByHash on a table, and one proposer for every block; nothing else can be asked."""

    def __init__(self, table):
        self.table = table

    def batch(self, calls):
        assert {m for m, _ in calls} <= {"eth_getTransactionByHash", "eth_getBlockByNumber"}
        return [self.table[p[0]] if m == "eth_getTransactionByHash" else {"miner": VALIDATOR["address"]} for m, p in calls]


class DemoProof(unittest.TestCase):
    """Rule fixed before the -Demo run: same blocks, same decisions, same transactions (content, not times)."""

    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="fix12_"))
        self.addCleanup(shutil.rmtree, self.tmp, ignore_errors=True)
        self.ref, self.new = self.tmp / "ref", self.tmp / "new"
        blocks = json.loads((REF / "aggregateur" / "registre.json").read_text(encoding="utf-8"))[:2]
        self.table, n = {}, 0
        for folder in (self.ref, self.new):
            for p in PROCESSES:
                (folder / p).mkdir(parents=True)
                (folder / p / "registre.json").write_text(json.dumps(blocks), encoding="utf-8")
                (folder / p / "journal.log").write_text("[10:00:00] x | torch 2.11.0+cpu | threads 4 (interop 1) | linux\n", encoding="utf-8")
                lines = [json.loads(x) for x in (REF / p / "transactions.jsonl").read_text(encoding="utf-8").splitlines() if json.loads(x)["round"] <= 2] \
                    if (REF / p / "transactions.jsonl").exists() else []
                out = []
                for i, x in enumerate(lines):
                    n += 1
                    h = f"0x{n:064x}"
                    self.table[h] = {"input": f"0xdata{p}{i}", "from": f"0x{p}", "gas": hex(3000000), "gasPrice": "0x0", "nonce": hex(100 + i)}
                    out.append({**x, "tx_hash": h, "t_envoi": 1.0 * n, "bloc": n})
                (folder / p / "transactions.jsonl").write_text("".join(json.dumps(x) + "\n" for x in out), encoding="utf-8")
        self.blocks = blocks

    def write_blocks(self, change):
        reg = json.loads(json.dumps(self.blocks))
        change(reg)
        (self.new / "aggregateur" / "registre.json").write_text(json.dumps(reg), encoding="utf-8")

    def compare(self):
        return PR.compare_transactions(self.new, self.ref, FakeRpc(self.table), 2)

    def new_hashes(self, process):
        return [json.loads(x)["tx_hash"] for x in (self.new / process / "transactions.jsonl").read_text(encoding="utf-8").splitlines()]

    def test_identical(self):
        self.assertEqual(PR.demo_verdict(self.new, self.ref)["verdict"], V.BIT_IDENTICAL)
        c = self.compare()
        self.assertEqual((c["differences"], c["nonces_avec_trou"]), ([], []))
        self.assertTrue(c["gas_par_round_et_type_identique"] and c["tous_valides"] and c["n"] == c["n_reference"] > 0)
        self.assertTrue(PR.transactions_conform(c, V.BIT_IDENTICAL))

    def test_an_update_that_was_not_aggregated_keeps_decisions_and_values(self):
        def change(reg):
            self.assertEqual(reg[0]["contenu"]["consensus"]["Jetson_Nano"], "ABSTAIN")
            reg[0]["contenu"]["updates"]["Jetson_Nano"] = "5d7da0a2" + "0" * 56
            reg[0]["hash_bloc"], reg[0]["racine_merkle"], reg[1]["hash_bloc"] = "a" * 64, "b" * 64, "c" * 64
        self.write_blocks(change)
        v = PR.demo_verdict(self.new, self.ref)
        self.assertEqual(v["verdict"], V.SAME_DECISIONS)
        self.assertEqual(v["rounds"][0]["updates_different"], {"Jetson_Nano": "5d7da0a20000"})
        self.assertEqual(v["rounds"][0]["accepted_different"], [])
        self.assertEqual(v["origin"], [])

    def test_the_run_of_22_38_an_accepted_update_propagates_to_the_values(self):
        """31/10/2026, 22:38: RPi_Zero differs in R1 and is accepted; global model, scores, F1 differ after it; no decision differs."""
        def change(reg):
            self.assertEqual(reg[0]["contenu"]["consensus"]["RPi_Zero"], "ACCEPTED")
            reg[0]["contenu"]["updates"]["RPi_Zero"] = "e" * 64
            reg[0]["contenu"]["global_hash"] = "f" * 64
            reg[1]["contenu"]["scores"] = {"ESP32": {}}
            reg[1]["contenu"]["f1_propres"] = {"ESP32": 0.5}
            for b in reg:
                b["hash_bloc"], b["racine_merkle"] = "a" * 64, "b" * 64
        self.write_blocks(change)
        v = PR.demo_verdict(self.new, self.ref)
        self.assertEqual(v["verdict"], V.VALUES_PROPAGATED)
        self.assertEqual((v["first_value_round"], v["origin"]), (1, ["RPi_Zero"]))
        self.assertEqual(v["rounds"][0]["value_fields"], ["global_hash"])
        self.assertEqual(v["rounds"][1]["value_fields"], ["f1_propres", "scores"])
        self.assertEqual([x["decision_fields"] for x in v["rounds"]], [[], []])

    def test_an_accepted_update_is_never_level_two_even_without_another_value(self):
        def change(reg):
            reg[0]["contenu"]["updates"]["RPi_Zero"] = "e" * 64
            reg[0]["hash_bloc"] = "a" * 64
        self.write_blocks(change)
        self.assertEqual(PR.demo_verdict(self.new, self.ref)["verdict"], V.VALUES_PROPAGATED)

    def test_values_without_an_accepted_update_say_the_origin_is_not_established(self):
        def change(reg):
            reg[1]["contenu"]["scores"] = {}
            reg[1]["hash_bloc"] = "a" * 64
        self.write_blocks(change)
        v = PR.demo_verdict(self.new, self.ref)
        self.assertEqual((v["verdict"], v["first_value_round"], v["origin"]), (V.VALUES_PROPAGATED, 2, []))
        self.assertIn("origine non établie", V.conclusion(v))

    def test_every_decision_field_is_a_decision_gap(self):
        self.assertEqual(set(V.DECISION_FIELDS) & {"votes", "consensus", "confiance", "nouveaux_exclus"}, {"votes", "consensus", "confiance", "nouveaux_exclus"})
        for name in V.DECISION_FIELDS:
            with self.subTest(name):
                self.write_blocks(lambda reg: (reg[1]["contenu"].__setitem__(name, "autre"), reg[1].__setitem__("hash_bloc", "c" * 64)))
                v = PR.demo_verdict(self.new, self.ref)
                self.assertEqual(v["verdict"], V.DECISION_GAP)
                self.assertEqual(v["rounds"][1]["decision_fields"], [name])
                self.assertEqual(v["first_decision_gap"], 2)

    def test_a_decision_gap_wins_over_a_propagation(self):
        def change(reg):
            reg[0]["contenu"]["updates"]["RPi_Zero"] = "e" * 64
            reg[0]["contenu"]["global_hash"] = "f" * 64
            reg[1]["contenu"]["consensus"]["ESP32"] = "REJECTED"
        self.write_blocks(change)
        self.assertEqual(PR.demo_verdict(self.new, self.ref)["verdict"], V.DECISION_GAP)

    def test_a_different_content_under_the_same_stored_hash_is_never_bit_identical(self):
        self.write_blocks(lambda reg: reg[1]["contenu"].__setitem__("scores", {}))
        v = PR.demo_verdict(self.new, self.ref)
        self.assertEqual(v["verdict"], V.VALUES_PROPAGATED)
        self.assertFalse(v["rounds"][1]["block_identical"])

    def test_every_other_field_is_a_value_not_a_decision(self):
        for name in ("scores", "f1_propres", "poids", "global_hash", "champ_inconnu"):
            with self.subTest(name):
                self.write_blocks(lambda reg: (reg[1]["contenu"].__setitem__(name, "autre"), reg[1].__setitem__("hash_bloc", "c" * 64)))
                self.assertEqual(PR.demo_verdict(self.new, self.ref)["verdict"], V.VALUES_PROPAGATED)

    def test_no_round_claims_nothing(self):
        self.write_blocks(lambda reg: reg.clear())
        v = PR.demo_verdict(self.new, self.ref)
        self.assertEqual(v["verdict"], V.NOT_COMPARED)
        self.assertNotIn(V.NOT_COMPARED, V.LEVELS)

    def test_only_transactions_carrying_a_hash_may_differ(self):
        base = {"n": 2, "n_reference": 2, "nonces_avec_trou": [], "tous_valides": True}
        expected = [{"processus": "esp32", "type": "submitModelHash", "round": 1, "champs": ["input"]},
                    {"processus": "aggregateur", "type": "registerGlobalModelHash", "round": 1, "champs": ["input"]}]
        for level in (V.SAME_DECISIONS, V.VALUES_PROPAGATED):
            self.assertTrue(PR.transactions_conform({**base, "differences": expected}, level))
            self.assertFalse(PR.transactions_conform({**base, "differences": [{"type": "submitVote", "round": 1, "champs": ["input"]}]}, level))
            self.assertFalse(PR.transactions_conform({**base, "differences": [{"type": "submitModelHash", "round": 1, "champs": ["input", "gas"]}]}, level))
            self.assertFalse(PR.transactions_conform({**base, "differences": [{"processus": "esp32", "ecart": "1 transactions contre 2"}]}, level))
        self.assertFalse(PR.transactions_conform({**base, "differences": expected}, V.BIT_IDENTICAL))
        self.assertFalse(PR.transactions_conform({**base, "differences": []}, V.DECISION_GAP))
        self.assertFalse(PR.transactions_conform({**base, "differences": [], "n": 1}, V.BIT_IDENTICAL))
        self.assertFalse(PR.transactions_conform({**base, "differences": [], "tous_valides": False}, V.BIT_IDENTICAL))

    def proof_code(self):
        with mock.patch.object(PR, "Rpc", lambda: FakeRpc(self.table)), mock.patch("sys.stdout", io.StringIO()) as out:
            code = PR.demo_proof(self.new, self.ref)
        return code, out.getvalue()

    def test_exit_code_and_verdict_line_of_each_level(self):
        code, out = self.proof_code()
        self.assertEqual(code, 0)
        self.assertIn("VERDICT : IDENTIQUE AU BIT PRÈS ; THREADS IDENTIQUES ; TRANSACTIONS CONFORMES", out)

        def not_aggregated(reg):
            reg[0]["contenu"]["updates"]["Jetson_Nano"] = "e" * 64
            reg[0]["hash_bloc"] = "a" * 64
        self.write_blocks(not_aggregated)
        code, out = self.proof_code()
        self.assertEqual(code, 2)
        self.assertIn("VERDICT : DÉCISIONS IDENTIQUES ; ", out)

        def accepted(reg):
            reg[0]["contenu"]["updates"]["RPi_Zero"] = "e" * 64
            reg[0]["hash_bloc"] = "a" * 64
        self.write_blocks(accepted)
        code, out = self.proof_code()
        self.assertEqual(code, 3)
        self.assertIn("VERDICT : DÉCISIONS IDENTIQUES, VALEURS PROPAGÉES ; ", out)
        self.assertIn("valeurs propagees depuis R1, origine : ['RPi_Zero']", out)

        self.write_blocks(lambda reg: reg[1]["contenu"].__setitem__("votes", {}))
        code, out = self.proof_code()
        self.assertEqual(code, 1)
        self.assertIn("VERDICT : ÉCART DE DÉCISION ; ", out)

    def test_different_threads_never_exit_as_a_success(self):
        (self.new / "rpi3" / "journal.log").write_text("[10:00:00] x | torch | threads 2 (interop 1) | linux\n", encoding="utf-8")
        code, out = self.proof_code()
        self.assertEqual(code, 1)
        self.assertIn("THREADS DIFFERENTS", out)

    def test_bilan_of_a_folder_of_runs(self):
        live = self.tmp / "live"
        live.mkdir()
        run = live / "run_x_demo"
        shutil.copytree(self.new, run)
        (run / "run_id.txt").write_text("sc-20261031223838", encoding="ascii")
        (run / "run_demo.json").write_text("{}", encoding="utf-8")
        (live / "run_sans_registre").mkdir()
        (live / "run_sans_registre" / "run_id.txt").write_text("sc-20261031223839", encoding="ascii")
        original = PR.OUTPUT
        PR.OUTPUT = self.tmp
        self.addCleanup(setattr, PR, "OUTPUT", original)
        shutil.copytree(self.ref, self.tmp / "run_sc")
        rows = PR.bilan(live)
        self.assertEqual([(x["run"], x["mode"], x["rounds"], x["niveau"]) for x in rows], [("run_x_demo", "démo", 2, V.BIT_IDENTICAL)])

    def test_changed_content_order_gap_and_missing_transaction_are_seen(self):
        table = self.table
        h = self.new_hashes("esp32")
        original = table[h[0]]
        table[h[0]] = {**original, "input": "0xautre"}
        self.assertEqual(self.compare()["differences"][0]["champs"], ["input"])
        table[h[0]] = original
        a, b = dict(table[h[0]]), dict(table[h[1]])
        table[h[0]], table[h[1]] = {**a, "nonce": b["nonce"]}, {**b, "nonce": a["nonce"]}     # votes in another order
        self.assertTrue(self.compare()["differences"])
        table[h[0]], table[h[1]] = a, b
        table[h[-1]] = {**table[h[-1]], "nonce": hex(500)}
        self.assertEqual(self.compare()["nonces_avec_trou"], ["esp32"])
        table[h[-1]] = {**table[h[-1]], "nonce": hex(100 + len(h) - 1)}
        path = self.new / "esp32" / "transactions.jsonl"
        path.write_text("".join(x + "\n" for x in path.read_text(encoding="utf-8").splitlines()[:-1]), encoding="utf-8")
        self.assertIn("transactions contre", str(self.compare()["differences"]))

    def test_openmp_line_and_inclusion(self):
        self.assertEqual(PR.parallel_lines(self.new)["esp32"], None)
        (self.new / "esp32" / "journal.log").write_text("[10:00:00] x | parallele | OpenMP ['libgomp-a.so.1'] | OMP_WAIT_POLICY=PASSIVE | 4 threads\n", encoding="utf-8")
        self.assertIn("libgomp-a.so.1", PR.parallel_lines(self.new)["esp32"])
        i = PR.inclusion(self.new, FakeRpc(self.table))
        self.assertEqual(i["transactions_par_proposant"], {VALIDATOR["name"]: sum(len(v) for v in PR.transactions_of(self.new, 10 ** 6).values())})

    def test_threads_and_slots(self):
        self.assertEqual(PR.threads_of(self.new), {p: "4/1" for p in PROCESSES})
        (self.new / "rpi3" / "journal.log").write_text("[10:00:00] x | torch | threads 2 (interop 1) | linux\n", encoding="utf-8")
        self.assertEqual(PR.threads_of(self.new)["rpi3"], "2/1")
        slots = PR.votes_by_slot(self.new)
        self.assertEqual(sorted(slots), [1, 2])
        self.assertEqual(slots[1]["esp32"], 4)


if __name__ == "__main__":
    unittest.main()
