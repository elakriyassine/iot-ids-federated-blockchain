"""v2 content of demo_lab: model of the demos, multi-agent round replayed, Verify on Blockchain of the
v2 run (stub snapshots: offline, simulated live built from the run registry, one value changed), reader refusing an
unknown run, LLM server /rapport_v2 with a FAKE engine (threads of this process, no model). No Besu contact, no
subprocess, nothing written."""
import builtins
import copy
import http.client
import io
import json
import os
import re
import socket
import threading
import unittest
from http.server import ThreadingHTTPServer

import _lab

from demo_lab.core import llm_client as lc
from demo_soc.services import chain_service as proof  # overall + labels (core/proof.py removed)
from demo_lab.llm_server import server as S
from demo_soc.adapters import chain_bridge as cb
from src_fl import demo_v2, runs_v2
from _lab import StubReader, install, offline, simulated_live_v2  # noqa: F401



def free_port() -> int:
    with socket.socket() as so:
        so.bind(("127.0.0.1", 0))
        return so.getsockname()[1]


class VerifyV2(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.run_v2 = cb.load_run_v2()
        assert cls.run_v2["ok"], cls.run_v2["error"]
        cls.refs = cls.run_v2["refs"]

    def test_references_from_the_registry(self):
        reg = demo_v2.run()["registres"][runs_v2.AGREGATEUR]
        self.assertEqual(len(self.refs["rounds"]), len(reg))
        for b in reg:
            v = self.refs["rounds"][b["index"]]
            self.assertEqual(v["root"], b["racine_merkle"])                      # recomputed == registry
            self.assertEqual(v["model_hash"], b["contenu"]["global_hash"])
            self.assertEqual(v["n_votes"], v["n_expected"])
        self.assertEqual(self.refs["rehash_final"], reg[-1]["contenu"]["global_hash"])
        self.assertTrue(self.run_v2["offline"]["ok"])

    def test_offline_never_verified(self):
        stub = StubReader(offline())
        restore = install(stub)
        try:
            state = cb.read_snapshot()
        finally:
            restore()
        self.assertEqual(stub.runs, [demo_v2.SCENARIO_DEMO])
        ov = proof.overall(cb.verify_v2(state, self.run_v2, cb))
        self.assertEqual(ov["label"], proof.NC)

    def test_simulated_live_verified_then_mismatch(self):
        live = simulated_live_v2(self.refs)
        result = cb.verify_v2({"snapshot": live}, self.run_v2, cb)
        n_ag, n_r = len(self.refs["adresses"]), len(self.refs["rounds"])
        self.assertEqual(result["total"], n_r * (5 + n_ag) + 1 + 2 * n_ag)
        self.assertEqual(proof.overall(result)["label"], proof.VERIFIED)
        for change in (("rounds", "7", "roundMerkleRoot", "0x" + "1" * 64),
                       ("rounds", "3", "roundGlobalModelHash", "0x" + "2" * 64)):
            bad = copy.deepcopy(live)
            bad[change[0]][change[1]][change[2]] = change[3]
            self.assertEqual(proof.overall(cb.verify_v2({"snapshot": bad}, self.run_v2, cb))["label"],
                             proof.MISMATCH, change)
        bad = copy.deepcopy(live)
        bad["agents"][1]["excluded"] = not bad["agents"][1]["excluded"]
        self.assertEqual(proof.overall(cb.verify_v2({"snapshot": bad}, self.run_v2, cb))["label"], proof.MISMATCH)

    def test_reader_refuses_unknown_run(self):
        import utils.besu_reader as br
        snap = br.read_onchain_snapshot("run_inconnu")
        self.assertFalse(snap["ok"])
        self.assertEqual(snap["status"], "NON CONFIRMÉ")
        self.assertIn("run refused", snap["reason"])
        self.assertEqual(set(br.RUNS), set(runs_v2.SCENARIOS))


class FakeEngineV2:
    modele = "v2_rev3"

    def __init__(self):
        self.calls = []

    def health(self):
        info = demo_v2.llm_v2()
        return {"description": "FAKE v2", "gguf_sha256": info["gguf_sha256"], "provenance_ok": True,
                "format": "Q8_0", "chat_format": info["chat_format"]}

    def rapport(self, entree):
        self.calls.append(entree["alerte"])
        sections = {"ANALYSIS": "a " * 20, "RESPOND": "b " * 20, "RECOVER": "c " * 20}
        return {"texte": "DETECT\nfake", "sections": sections, "etapes": [], "controle": {}, "contenu_llm": None,
                "jetons_generes": 0, "duree_s": 0.1, "llm": {"gguf_sha256": "fake"}}


class ServerV2(unittest.TestCase):
    def test_rapport_v2_endpoint_with_fake_engine(self):
        eng = FakeEngineV2()
        old = S.Handler.engine
        S.Handler.engine = eng
        port = free_port()
        srv = ThreadingHTTPServer(("127.0.0.1", port), S.Handler)
        th = threading.Thread(target=srv.serve_forever, daemon=True)
        th.start()
        try:
            c = http.client.HTTPConnection("127.0.0.1", port, timeout=10)
            c.request("GET", "/health")
            h = json.loads(c.getresponse().read())
            self.assertEqual(h["modele"], "v2_rev3")
            self.assertTrue(demo_v2.llm_v2_disponible(h))
            body = json.dumps({"entree": {"alerte": "T1", "classe_predite": "DDOS-UDP_FLOOD", "score": 0.9,
                                          "top_features": []}}).encode()
            c.request("POST", "/rapport_v2", body=body, headers={"Content-Type": "application/json"})
            r = c.getresponse()
            self.assertEqual(r.status, 200)
            self.assertEqual(json.loads(r.read())["sections"]["RESPOND"], "b " * 20)
            c.request("POST", "/generate", body=b"{}", headers={"Content-Type": "application/json"})
            r = c.getresponse()
            self.assertEqual(r.status, 404)                         # NB08b audiences not served by the v2 model
            r.read()                                                # body read by the server: connection reused
            c.request("POST", "/rapport_v2", body=b'{"entree": {"alerte": "x"}}',
                      headers={"Content-Type": "application/json"})
            r = c.getresponse()
            self.assertEqual(r.status, 400)                         # incomplete input refused
            r.read()
            self.assertEqual(eng.calls, ["T1"])
            old_port, lc.PORT = lc.PORT, port
            try:
                h2 = lc.health()
            finally:
                lc.PORT = old_port
            self.assertFalse(h2["ok"])                              # demo_lab audience client: v2 server = not NB08b
            self.assertIn("v2_rev3", h2["error"])
            c.close()
        finally:
            srv.shutdown()
            srv.server_close()
            S.Handler.engine = old


if __name__ == "__main__":
    unittest.main()
