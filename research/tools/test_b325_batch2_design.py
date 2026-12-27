# -*- coding: utf-8 -*-
"""第二批设计冻结不变量测试（只读 JSON，不调用拟合）。"""
import hashlib
import json
import os
import sys
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
if HERE not in sys.path:
    sys.path.insert(0, HERE)

import make_b325_matrix_batch2 as gen2    # noqa: E402
MATRIX = os.path.join(HERE, 'B325_test_matrix_batch2.json')
PREFLIGHT = os.path.join(HERE, 'B325_batch2_preflight.json')

EXPECTED_IDS = [
    'T6-a', 'T6-b', 'T6-c',
    'T7-a', 'T7-b', 'T7-c',
    'T8-a', 'T8-b', 'T8-c', 'T8-d',
    'T9-a', 'T9-b', 'T9-c',
]


class DesignTests(unittest.TestCase):

    @classmethod
    def setUpClass(cls):
        with open(MATRIX, encoding='utf-8') as fh:
            cls.matrix = json.load(fh)
        with open(PREFLIGHT, encoding='utf-8') as fh:
            cls.preflight = json.load(fh)
        cls.by_id = {c['case_id']: c for c in cls.matrix['cases']}

    def test_01_matrix_shape_and_preflight_no_fit(self):
        self.assertEqual(self.matrix['n_cases'], 13)
        self.assertEqual([c['case_id'] for c in self.matrix['cases']],
                         EXPECTED_IDS)
        self.assertEqual(self.preflight['fit_calls'], 0)
        self.assertTrue(self.preflight['passed'])
        self.assertEqual(self.preflight['n_cases'], 13)
        with open(MATRIX, 'rb') as fh:
            actual = hashlib.sha1(fh.read()).hexdigest()
        self.assertEqual(self.preflight['matrix_sha1'], actual)

    def test_02_T6_c_is_over_rejection_challenge(self):
        c = self.by_id['T6-c']
        self.assertEqual(c['path_expectation'],
                         'identifiability_hard_gate_challenge')
        self.assertEqual(c['challenge_type'], 'possible_over_rejection')
        for k in ('tau_gate_hard', 'cpe_gate_pass',
                  'chosen_before_adopt', 'chosen_after_adopt', 'gates_raw'):
            self.assertIn(k, c['must_record'])

    def test_03_T7_weak_arc_fields_registered(self):
        for cid in ('T7-a', 'T7-b', 'T7-c'):
            crit = self.by_id[cid]['criteria']
            for k in ('weak_arc_detected', 'weak_arc_omitted',
                      'omission_justified'):
                self.assertIn(k, crit['weak_arc_fields'])
            self.assertIn('rss_delta', crit['omission_justification_inputs'])
            self.assertAlmostEqual(self.by_id[cid]['weak_arc_fraction'],
                                   10.0 / 210.0, places=10)

    def test_04_T8_n_rules_single_authority_and_frozen_tol(self):
        for cid in ('T8-a', 'T8-b', 'T8-c', 'T8-d'):
            crit = self.by_id[cid]['criteria']
            self.assertEqual(crit['n_evaluation_authority'],
                             'criteria.n_evaluation_rules')
            self.assertIn('legacy', crit['par_rules_note'].lower())
            rules = crit['n_evaluation_rules']
            for k in ('RC_truth_to_ZARC_fit', 'ZARC_truth_to_ZARC_fit',
                      'ZARC_truth_to_RC_fit',
                      'ZARC_truth_missing_n_to_RC_fit'):
                self.assertIn(k, rules)
            self.assertIn('fail_closed',
                          rules['ZARC_truth_missing_n_to_RC_fit'])
            self.assertEqual(rules['tol_n_abs'], 0.02)
            self.assertEqual(rules['n_ideal_value'], 1.0)

    def test_05_T8_d_hook_contract(self):
        c = self.by_id['T8-d']
        self.assertEqual(c['entry'], 'hook_direct')
        hc = c['criteria']['hook_probe_contract']
        self.assertNotIn('已被硬门筛除', ''.join(hc['steps']))
        self.assertIn('CPE 硬门筛除但 fits 条目完整有效时允许探针',
                      ''.join(hc['steps']))
        self.assertEqual(hc['source'], 'real_fit_spectrum_fits')
        self.assertTrue(hc['require_real_candidate'])
        self.assertTrue(hc['forbid_synthetic_candidate'])
        self.assertFalse(hc['chain_reachability_claim'])
        for k in ('pre_screen_hit', 'accepted', 'baseline_intact',
                  'side_effects'):
            self.assertIn(k, hc['output_fields'])

    def test_06_seven_state_verdict_policy_is_unique(self):
        expected = {
            'PASS', 'ACCEPTED_SIMPLIFICATION', 'EXPECTED_REJECTION',
            'UNEXPECTED_REJECTION', 'UNEXPECTED_REDUCTION',
            'FIT_FAILURE', 'INDETERMINATE',
        }
        for c in self.matrix['cases']:
            vp = c['criteria']['verdict_policy']
            self.assertEqual(set(vp['states']), expected)
            self.assertIn('path_ok', vp['path_ok_participation'])
            self.assertIn('gates[rejected_model].hard',
                          vp['rejection_evidence_rule'])
            self.assertEqual(vp['state_precedence'], [
                'FIT_FAILURE', 'EXPECTED_REJECTION',
                'UNEXPECTED_REJECTION', 'UNEXPECTED_REDUCTION',
                'INDETERMINATE', 'PASS', 'ACCEPTED_SIMPLIFICATION'])
            self.assertIn('INDETERMINATE',
                          ''.join(vp['unexpected_reduction_vs_indeterminate']))
            self.assertIn('FIT_FAILURE',
                          vp['fit_failure_vs_indeterminate'])
            self.assertIn('有明确降维证据',
                          vp['states']['UNEXPECTED_REDUCTION'])
            self.assertNotIn('路径证据不足',
                             vp['states']['UNEXPECTED_REDUCTION'])
            mapping = vp['gate_type_evidence_mapping']
            self.assertEqual(
                {r['type'] for r in mapping['rules']},
                {'tau_sep_hard', 'cpe_hard_gate'})
            self.assertIn('gate_type_from_raw',
                          mapping['mapping_function'])
            self.assertIn('expected_rejection_evidence_ok',
                          mapping['evidence_check_function'])
            self.assertIn('rejected_gate_raw',
                          vp['rejection_evidence_rule'])
            legacy = c['criteria']['verdict_policy_legacy_v3']
            self.assertIn('LEGACY', legacy['note'])

    def test_07_expected_rejection_targets_registered(self):
        expectations = {
            'T6-a': ('tau_sep_hard', 'V-K2-ZARC'),
            'T6-c': ('tau_sep_hard', 'V-K2-ZARC'),
            'T8-b': ('cpe_hard_gate', 'V-K1-ZARC'),
            'T8-c': ('cpe_hard_gate', 'V-K1-ZARC'),
        }
        for cid, (gate, model) in expectations.items():
            crit = self.by_id[cid]['criteria']
            self.assertEqual(crit['expected_gate_type'], gate)
            self.assertEqual(crit['expected_rejected_model'], model)
            self.assertTrue(crit['must_record_rejected_model'])

    def test_08_T8_d_hook_interface_audit_registered(self):
        c = self.by_id['T8-d']
        a = c['criteria']['hook_interface_audit']
        self.assertIn('chosen_model: str', a['signature'])
        self.assertIn('zarc_rc_reduction_integration.py:537', a['source'])
        self.assertTrue(a['hard_gate_retains_candidate'])
        self.assertFalse(a['chain_reachability_claim'])
        self.assertIn('INPUT_INSUFFICIENT', a['input_insufficient_record'])
        self.assertIn('CPE 硬门排除不等于', a['candidate_availability_rule'])
        self.assertIn('skipped', a['input_insufficient_record'])
        self.assertIn('chosen/reason/gates', a['side_effect_boundary'])
        for key in ('accepted', 'original_model', 'target_model',
                    'decision', 'all_eval_results'):
            self.assertIn(key, a['return_keys'])

    def test_09_path_expectations_unique_and_recorded(self):
        paths = [c['path_expectation'] for c in self.matrix['cases']]
        self.assertEqual(len(paths), 13)
        self.assertTrue(all(paths))
        self.assertEqual(self.preflight['path_expectations'],
                         {c['case_id']: c['path_expectation']
                          for c in self.matrix['cases']})

    def test_10_gate_raw_mapping_closed_loop(self):
        rules = self.matrix['cases'][0]['criteria'][
            'verdict_policy']['gate_type_evidence_mapping']['rules']
        by_type = {r['type']: r for r in rules}
        tau_raw = by_type['tau_sep_hard']['raw_example']
        cpe_raw = by_type['cpe_hard_gate']['raw_example']

        self.assertEqual(gen2.gate_type_from_raw(tau_raw), 'tau_sep_hard')
        self.assertEqual(gen2.gate_type_from_raw(cpe_raw), 'cpe_hard_gate')
        self.assertEqual(gen2.gate_type_from_raw('Rs 偏差 30% >25%'), 'other')
        self.assertEqual(gen2.gate_type_from_raw(None), 'other')
        self.assertEqual(gen2.gate_type_from_raw(''), 'other')

        # 原文示例必须确实包含映射关键词，关键词来自生产表达式。
        for k in by_type['tau_sep_hard']['keywords']:
            self.assertIn(k, tau_raw)
        for k in by_type['cpe_hard_gate']['keywords']:
            self.assertIn(k, cpe_raw)

    def test_11_expected_rejection_requires_real_raw_evidence(self):
        raw = '多弧 τ 间距 0.30 dec 重合退化'
        gates = {'V-K2-ZARC': {'hard': [raw]}, 'V-K1-ZARC': {'hard': []}}
        self.assertTrue(gen2.expected_rejection_evidence_ok(
            raw, 'V-K2-ZARC', gates))
        self.assertFalse(gen2.expected_rejection_evidence_ok(
            raw, 'V-K1-ZARC', gates))       # 原文不属于该 model
        self.assertFalse(gen2.expected_rejection_evidence_ok(
            None, 'V-K2-ZARC', gates))      # 缺 rejected_gate_raw
        self.assertFalse(gen2.expected_rejection_evidence_ok(
            raw, 'V-K2-ZARC', {}))          # 缺 rejected_model 对应 hard

    def test_12_no_backfill_from_expected_or_case_id(self):
        rule = self.matrix['cases'][0]['criteria'][
            'verdict_policy']['gate_type_evidence_mapping']['rule']
        self.assertIn('case_id', rule)
        self.assertIn('expected_gate_type', rule)
        self.assertIn('chosen', rule)
        # 映射函数只接受原文，不接受 expected/case_id/chosen。
        self.assertEqual(
            list(__import__('inspect').signature(
                gen2.gate_type_from_raw).parameters.keys()), ['raw'])


if __name__ == '__main__':
    unittest.main(verbosity=2)
