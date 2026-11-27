"""
Comprehensive Test Suite for FL-IDS-IoT SOC Dashboard (3 Pages Architecture).
Automates verification of all 15 critical checklist requirements.
"""

import ast
import copy
import hashlib
import json
import os
import sys
import unittest
from pathlib import Path

# Add dashboard root
DASHBOARD_DIR = Path(__file__).resolve().parent
PROJECT_ROOT = DASHBOARD_DIR.parent
sys.path.insert(0, str(DASHBOARD_DIR))
sys.path.insert(0, str(PROJECT_ROOT))

from utils.data_loader import load_all_data, BASE_DIR
from utils.style import apply_theme, metric_card, agent_card, DARK_THEME_CSS
from utils.charts import DARK_LAYOUT, _apply_dark_layout, create_gauge_chart, create_shap_horizontal_bar
from utils.blockchain_utils import (MITRE_MAP, MITRE_PROVENANCE, MITRE_UNKNOWN, get_mitre_info, verify_chain,
                                    _hash_payload)
from utils.model_loader import load_model, predict_sample
from utils.data_loader import load_final_ledgers, MAS_AGENTS, LEDGER_PATH_TEMPLATE
from utils.protocol_adapter import build_protocol
from utils import pipeline

# ---------------------------------------------------------------------------
# Non-regression expectations of the FINAL run (5 agent ledgers
# docker/output/{agent}/blockchain_{agent}.json + saved on-chain audit).
# These are expected results of that run, checked by tests 07/08/09.
# They are NOT dashboard fallback values: the pages never read them.
# ---------------------------------------------------------------------------
FINAL_RUN_ROUNDS = 10
FINAL_RUN_BLOCKS_PER_LEDGER = 11                 # genesis + R1..R10
FINAL_RUN_EXCLUDED = {"jetson": 9}               # agent -> first round in excluded_agents
FINAL_RUN_EXCLUDED_TRUST = 0.10                  # trust after R10 on the 0-1 scale (ledger)
FINAL_RUN_EXCLUDED_TRUST_SAVED_ONCHAIN = 100     # saved on-chain audit, 0-1000 scale
FINAL_RUN_ACTIVE_R10 = 4                         # agents judged in the R10 consensus
FINAL_RUN_TRUST_SCALE = 1000
TAMPER_BLOCK_INDEX = 5

# ---------------------------------------------------------------------------
# single MITRE table of the v2 (config/mitre_mapping.json): the dashboard holds no table of its own;
# test 05 checks that MITRE_MAP and MITRE_PROVENANCE are exactly derived from that file.
# ---------------------------------------------------------------------------
MITRE_TABLE_PATH = os.path.join(str(PROJECT_ROOT), 'config', 'mitre_mapping.json')
# NB08b PRECOMPUTED artefacts: historical, never modified (SHA-256 pinned, checked by test 05).
NB08B_PRECOMPUTED_SHA256 = {
    'notebooks/08b_finetune_colab_v2.ipynb': 'c6537ba43ad15d531491d6c9b3fb4c0c61a031cd7ba9e06242357cbcc1e38b97',
    'models/08b_colab_results_v2.json': '0d5bf1607904a60eb41bcca12f5468fa8de1fbdbecb68eb6487c1bbe7e04d002',
    'results/metrics/08b_evaluation_v2.csv': '8f7554a45874f3a6f055f5322e51883e529dd03850f40ec3d81b8152ef7650ab',
    'results/metrics/08b_metrics_by_group_v2.csv': '3223d4708cca69d9f8b8f5d837c1c64333660557227c9badbb8149670b59cb55',
}


def _ledger_file_sha256():
    """SHA-256 of the 5 final ledger files (read-only)."""
    out = {}
    for agent in MAS_AGENTS:
        rel = LEDGER_PATH_TEMPLATE.format(agent=agent)
        with open(os.path.join(BASE_DIR, rel.replace('/', os.sep)), 'rb') as f:
            out[agent] = hashlib.sha256(f.read()).hexdigest()
    return out


class TestSOCDashboard(unittest.TestCase):

    @classmethod
    def setUpClass(cls):
        cls.data = load_all_data()

    def test_01_four_pages_only(self):
        """Check that exactly 4 pages exist (app.py + 3 subpages in pages/; 3_Systeme_v2.py)."""
        pages_dir = DASHBOARD_DIR / "pages"
        py_pages = list(pages_dir.glob("*.py"))
        self.assertEqual(len(py_pages), 3, f"Expected exactly 3 pages in pages/, found: {py_pages}")
        page_names = sorted([p.name for p in py_pages])
        self.assertEqual(page_names, ["1_FL_Security.py", "2_Intelligence.py", "3_Systeme_v2.py"])
        self.assertTrue((DASHBOARD_DIR / "app.py").exists(), "app.py entrypoint missing")

    def test_02_all_pages_set_page_config_wide(self):
        """Check st.set_page_config(layout='wide') on every page."""
        all_pages = [
            DASHBOARD_DIR / "app.py",
            DASHBOARD_DIR / "pages" / "1_FL_Security.py",
            DASHBOARD_DIR / "pages" / "2_Intelligence.py",
            DASHBOARD_DIR / "pages" / "3_Systeme_v2.py",
        ]
        for p in all_pages:
            content = p.read_text(encoding="utf-8")
            self.assertIn("layout=\"wide\"", content, f"{p.name} missing layout='wide'")
            self.assertIn("apply_theme()", content, f"{p.name} missing apply_theme()")
            self.assertIn("render_sidebar()", content, f"{p.name} missing render_sidebar()")

    def test_03_data_loader_all_artifacts(self):
        """Verify data loader loads real files without crashing."""
        self.assertIsNotNone(self.data)
        critical_keys = [
            'ml_baselines', 'dl_all', 'fl_comparison', 'dp_summary',
            'byz_pivot', 'xai_artifacts', 'pfi_results', 'llm_results',
            'besu_audit', 'besu_metrics', 'X_test', 'label_encoder'
        ]
        for k in critical_keys:
            self.assertIn(k, self.data, f"Missing key {k} in data_loader dict")
            self.assertIsNotNone(self.data[k], f"Key {k} is None in data_loader")

        # Guard: the old sources (earlier runs, incl. the historical NB09
        # exports) must never be loaded again. The final run is read via load_final_ledgers()
        # (tests 07/08/09); dashboard votes come only from the final ledgers.
        old_keys = ('blockchain', 'trust_history', 'votes', 'fl_perf', 'training_times',
                    'llm_docker_reports')
        old_paths = ('09_blockchain_full', '09_trust_history', '09_votes_all_rounds',
                     '09_fl_performance', '09_agent_training_times', '09_llm_reports')
        for k in old_keys:
            self.assertNotIn(k, self.data, f"old key {k} loaded again")
            self.assertNotIn(k, self.data.get('_sources', {}), f"old key {k} in _sources")
            self.assertNotIn(k, self.data.get('_errors', {}), f"old key {k} in _errors")
        for where in ('_sources', '_errors'):
            for k, v in (self.data.get(where) or {}).items():
                for p in old_paths:
                    self.assertNotIn(p, str(v), f"{where}[{k}] refers to old source {p}")
        loader_tree = ast.parse((DASHBOARD_DIR / "utils" / "data_loader.py").read_text(encoding="utf-8"))
        load_fn = [n for n in ast.walk(loader_tree)
                   if isinstance(n, ast.FunctionDef) and n.name == 'load_all_data']
        self.assertEqual(len(load_fn), 1, "load_all_data not found in data_loader.py")
        used = [c.value for c in ast.walk(load_fn[0])
                if isinstance(c, ast.Constant) and isinstance(c.value, str)]
        for p in old_paths:
            self.assertEqual([u for u in used if p in u], [], f"load_all_data still uses old source {p}")
        for k in old_keys:
            self.assertNotIn(k, used, f"load_all_data still uses old key {k}")

    def test_04_llm_tokens_cleaned(self):
        """Verify LLM tokens like <|system|>, <|user|>, </s> are stripped."""
        llm = self.data.get('llm_results')
        self.assertIsNotNone(llm)
        comps = llm.get('comparisons', [])
        self.assertTrue(len(comps) > 0)
        tokens = ['<|system|>', '<|user|>', '<|assistant|>', '</s>', '<s>']
        for c in comps:
            for k in ['response_base', 'response_ft']:
                text = c.get(k, '')
                for tok in tokens:
                    self.assertNotIn(tok, text, f"Token {tok} found in {c.get('incident_id')} {k}")

    def test_05_mitre_map_all_34_classes(self):
        """Verify MITRE_MAP covers all 34 classes from label_encoder.pkl: no real class may resolve to
        MITRE_UNKNOWN, and an unknown name must resolve to MITRE_UNKNOWN, never to a technique.
        Every class resolves to its entry of the single table config/mitre_mapping.json (technique or
        'non associé'), and the NB08b PRECOMPUTED artefacts are never modified (SHA-256 pinned)."""
        le = self.data.get('label_encoder')
        self.assertIsNotNone(le)
        self.assertEqual(len(le.classes_), 34)
        with open(MITRE_TABLE_PATH, encoding='utf-8') as f:
            table = json.load(f)['classes']
        self.assertEqual(sorted(table), sorted(le.classes_), "config/mitre_mapping.json must cover the 34 classes")
        for cls_name in le.classes_:
            e = table[cls_name]
            self.assertNotEqual(get_mitre_info(cls_name), MITRE_UNKNOWN, f"Class {cls_name} resolved to MITRE_UNKNOWN")
            self.assertEqual(get_mitre_info(cls_name), (e['technique_id'], e['technique_nom'] or 'non associé'))
            self.assertEqual(MITRE_MAP[cls_name], get_mitre_info(cls_name))
        self.assertEqual(get_mitre_info('__NOT_A_CICIOT_CLASS__'), MITRE_UNKNOWN,
                         "an unknown class must resolve to MITRE_UNKNOWN (no fallback technique)")
        # provenance: one entry per associated class, derived from the table
        self.assertEqual(sorted(MITRE_PROVENANCE), sorted(c for c, e in table.items() if e['technique_id']))
        for cls_name, prov in MITRE_PROVENANCE.items():
            e = table[prov['mitre_map_key']]
            self.assertEqual((prov['technique_id'], prov['technique_name'], prov['attack_url']),
                             (e['technique_id'], e['technique_nom'], e['url']))
            self.assertEqual(prov['confidence'], 'CONFIRMÉ' if e['niveau'] == 'explicite' else 'PLAUSIBLE')
        # NB08b PRECOMPUTED artefacts: historical, never modified
        for rel, expected in NB08B_PRECOMPUTED_SHA256.items():
            with open(os.path.join(BASE_DIR, rel.replace('/', os.sep)), 'rb') as f:
                self.assertEqual(hashlib.sha256(f.read()).hexdigest(), expected,
                                 f"PRECOMPUTED artefact {rel} was modified")

    def test_06_real_model_loading_and_inference(self):
        """Verify real PyTorch model loads and predicts real X_test sample."""
        model = load_model()
        self.assertIsNotNone(model, "Failed to load real PyTorch model")
        X_test = self.data.get('X_test')
        self.assertIsNotNone(X_test)
        self.assertEqual(X_test.shape[1:], (15, 39))
        sample = X_test[0]
        res = predict_sample(model, sample, self.data.get('label_encoder'), self.data.get('xai_artifacts'))
        self.assertIn('class_name', res)
        self.assertIn('confidence', res)
        self.assertIn('severity', res)
        self.assertTrue(0.0 <= res['confidence'] <= 1.0)
        self.assertIn(res['severity'], ['CRITICAL', 'HIGH', 'MEDIUM', 'LOW', 'BENIGN'])

    def test_07_final_ledgers_sha256_verification(self):
        """Final run: live SHA-256 + previous_hash on every block of the 5 agent ledgers (55/55)."""
        led = load_final_ledgers()
        self.assertEqual(sorted(led['loaded_agents']), sorted(MAS_AGENTS))
        self.assertEqual(led['missing_agents'], [])
        self.assertEqual(led['integrity_issues'], [], "declared length / last_hash mismatch")
        self.assertEqual(led['schema_issues'], [], "block field missing")
        total = valid = 0
        for agent in MAS_AGENTS:
            res = verify_chain(led['agents'][agent]['chain'])
            self.assertEqual(len(res), FINAL_RUN_BLOCKS_PER_LEDGER, f"{agent}: block count")
            for blk in res:
                self.assertTrue(blk['hash_valid'], f"{agent} block {blk['index']}: recomputed hash != stored hash")
                self.assertTrue(blk['previous_hash_valid'], f"{agent} block {blk['index']}: previous_hash link broken")
            total += len(res)
            valid += sum(1 for blk in res if blk['valid'])
        expected_total = len(MAS_AGENTS) * FINAL_RUN_BLOCKS_PER_LEDGER
        self.assertEqual((valid, total), (expected_total, expected_total))
        self.assertEqual(sorted(led['rounds']), list(range(1, FINAL_RUN_ROUNDS + 1)))
        for r in sorted(led['rounds']):
            self.assertTrue(led['rounds'][r]['coverage_complete'], f"R{r}: not present in the 5 ledgers")
        not_coherent = [(c['round'], c['field'], c['status']) for c in led['consistency']
                        if c['kind'] == 'GLOBAL' and c['status_code'] != 'COHERENT']
        self.assertEqual(not_coherent, [], "global fields must be identical in the 5 ledgers")

    def test_08_final_ledger_tamper_detection(self):
        """Final run: tampering a memory copy of block 5 is detected by verify_chain (files untouched)."""
        sha_before = _ledger_file_sha256()
        led = load_final_ledgers()
        for agent in MAS_AGENTS:
            original = led['agents'][agent]['chain']
            snapshot = copy.deepcopy(original)
            chain = copy.deepcopy(original)
            blk = chain[TAMPER_BLOCK_INDEX]
            nxt = chain[TAMPER_BLOCK_INDEX + 1]
            self.assertTrue(all(b['valid'] for b in verify_chain(chain)), f"{agent}: copy not valid before tampering")
            key = sorted(blk['trust_scores'])[0]
            old = blk['trust_scores'][key]
            blk['trust_scores'][key] = 0.5 if old != 0.5 else 0.25

            # Case A: payload altered, stored hash kept -> the tampered block itself is invalid
            res_a = verify_chain(chain)
            self.assertEqual([b['index'] for b in res_a if not b['valid']], [blk['index']],
                             f"{agent} case A: only the tampered block must be invalid")
            self.assertFalse(res_a[TAMPER_BLOCK_INDEX]['hash_valid'])

            # Case B: attacker also recomputes the hash -> the next block's previous_hash breaks
            blk['hash'] = _hash_payload(blk)
            res_b = verify_chain(chain)
            self.assertEqual([b['index'] for b in res_b if not b['valid']], [nxt['index']],
                             f"{agent} case B: only the next block must be invalid")
            self.assertTrue(res_b[TAMPER_BLOCK_INDEX]['valid'])
            self.assertTrue(res_b[TAMPER_BLOCK_INDEX + 1]['hash_valid'])
            self.assertFalse(res_b[TAMPER_BLOCK_INDEX + 1]['previous_hash_valid'])

            self.assertEqual(original, snapshot, f"{agent}: loaded chain modified in memory")
        self.assertEqual(_ledger_file_sha256(), sha_before, "ledger files changed on disk")

    def test_09_final_trust_replayed_with_real_protocol(self):
        """Final run: trust R1->R10 replayed with the real TrustContract == ledgers; final state == saved on-chain audit."""
        led = load_final_ledgers()
        L = pipeline._Ledger(led)
        protocol = build_protocol()
        TrustContract = protocol.get('TrustContract')
        self.assertIsNotNone(TrustContract, "TrustContract not loaded from docker/agent/contracts.py")
        params = protocol['params']
        reward = params['reward']['value']
        penalty = params['penalty']['value']
        threshold = params['threshold']['value']
        self.assertNotIn(None, (reward, penalty, threshold), "trust parameters not read from src_fl/config_byzantin.json")

        # R1 explicitly: genesis trust is empty in every ledger -> update_scores({}, consensus_R1)
        for agent in MAS_AGENTS:
            genesis = led['agents'][agent]['chain'][0]
            self.assertLess(genesis['round_id'], 1)
            self.assertEqual(genesis['trust_scores'], {}, f"{agent}: genesis trust_scores not empty")
        cons1, _ = L.get(1, 'consensus')
        trust1, _ = L.get(1, 'trust_scores')
        excl1, _ = L.get(1, 'excluded_agents')
        self.assertIsInstance(cons1, dict)
        tc = TrustContract(reward=reward, penalty=penalty, threshold=threshold)
        new1 = tc.update_scores({}, dict(cons1))
        self.assertEqual(set(new1), set(trust1))
        for a in new1:
            self.assertAlmostEqual(new1[a], trust1[a], places=9, msg=f"R1 trust {a}")
        self.assertEqual(sorted(tc.check_exclusion(new1)), sorted(excl1))

        # R2 -> R10 with the pipeline (same TrustContract, previous ledger block as 'before')
        st6 = pipeline.step_trust_exclusion(L, range(2, FINAL_RUN_ROUNDS + 1), protocol)
        self.assertEqual(st6['status'], pipeline.OK, st6.get('reason'))
        self.assertEqual(len(st6['checks']), 2 * (FINAL_RUN_ROUNDS - 1))
        failed = [c['name'] for c in st6['checks'] if c['ok'] is not True]
        self.assertEqual(failed, [])

        # Exclusion round derived from the ledgers, compared with the known final-run result
        derived = {}
        for r in range(1, FINAL_RUN_ROUNDS + 1):
            excl_r, _ = L.get(r, 'excluded_agents')
            for a in excl_r or []:
                derived.setdefault(a, r)
        self.assertEqual(derived, FINAL_RUN_EXCLUDED)

        # Active agents: every agent judged in R1..R(exclusion), the excluded one absent in R10
        for r in range(1, FINAL_RUN_ROUNDS):
            cons_r, _ = L.get(r, 'consensus')
            self.assertEqual(sorted(cons_r), sorted(MAS_AGENTS), f"R{r}: judged agents")
        cons10, _ = L.get(FINAL_RUN_ROUNDS, 'consensus')
        self.assertEqual(len(cons10), FINAL_RUN_ACTIVE_R10)
        self.assertEqual(led['rounds'][FINAL_RUN_ROUNDS]['inferred_fl_agent_count'], FINAL_RUN_ACTIVE_R10)
        for a in FINAL_RUN_EXCLUDED:
            self.assertNotIn(a, cons10)

        # Final trust of the excluded agent (ledger, 0-1 scale)
        final_trust, _ = L.get(FINAL_RUN_ROUNDS, 'trust_scores')
        for a in FINAL_RUN_EXCLUDED:
            self.assertAlmostEqual(final_trust[a], FINAL_RUN_EXCLUDED_TRUST, places=6)
            self.assertLess(final_trust[a], threshold)

        # FINAL STATE ONLY vs saved on-chain audit (0-1000 integers); historical trust never compared
        self.assertEqual(protocol['sol_constants'].get('TRUST_SCALE'), FINAL_RUN_TRUST_SCALE)
        agents_final = (self.data.get('besu_audit') or {}).get('agents_final') or {}
        for a in MAS_AGENTS:
            self.assertIn(a, agents_final)
            self.assertEqual(int(round(final_trust[a] * FINAL_RUN_TRUST_SCALE)), int(agents_final[a]['trust']),
                             f"{a}: final ledger trust x1000 != saved on-chain trust")
        for a in FINAL_RUN_EXCLUDED:
            self.assertEqual(int(agents_final[a]['trust']), FINAL_RUN_EXCLUDED_TRUST_SAVED_ONCHAIN)

    def test_10_besu_audit_data(self):
        """Verify Besu audit JSON contains 10 finalized rounds and jetson exclusion."""
        ba = self.data.get('besu_audit')
        self.assertIsNotNone(ba)
        self.assertEqual(ba.get('current_round'), 10)
        agents_f = ba.get('agents_final', {})
        self.assertTrue(agents_f.get('jetson', {}).get('excluded'))
        self.assertFalse(agents_f.get('esp32', {}).get('excluded'))


if __name__ == "__main__":
    unittest.main()
