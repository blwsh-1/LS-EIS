# -*- coding: utf-8 -*-
"""B-3.2.5 第一批执行器定点验收测试（**不调用 fit_spectrum**）。

覆盖本轮 4 项必修：
  1. C 超限必须让 par_ok=False（tol_C_percent 真正执行）；
  2. omitted 不得掩盖已匹配弧的 R/τ/C/n 超限；
  3. tau_sep 有限超限 / NaN record_only 两类；
  4. effective_path 只按决策载荷证据判定，不从 chosen 名称反推。

所有 out/fits/dec 都是手工构造的假判决载荷，只喂给 evaluate_axes()；
不跑拟合、不改矩阵、不碰生产代码。
"""
import copy
import json
import os
import sys
import unittest

import numpy as np

HERE = os.path.dirname(os.path.abspath(__file__))
for _p in (HERE, r'D:\bmdrt_fit\panel'):
    if _p not in sys.path:
        sys.path.insert(0, _p)

import fit_engine as fe                       # noqa: E402
import make_b325_matrix_batch1 as gen         # noqa: E402
import run_b325_batch1 as ex                  # noqa: E402

MATRIX = os.path.join(HERE, 'B325_test_matrix_batch1.json')


def base_case(case_id='T1-a'):
    with open(MATRIX, encoding='utf-8') as fh:
        doc = json.load(fh)
    return copy.deepcopy(next(c for c in doc['cases']
                              if c['case_id'] == case_id))


def fake_out(chosen, params, gates=None, reason='', adopt=None):
    """用生产模型的正演造一条自洽谱，保证 fit_ok 为 True。"""
    f = gen.GRIDS['mid']
    md = fe.MODELS[chosen]
    pvec = np.array([params[p] for p in md['param_names']], float)
    z = np.asarray(md['z'](2 * np.pi * f, pvec), complex)
    fits = {chosen: dict(params=dict(params), bic=0.0, rss_w=1.0,
                         rwp_w=0.0, rel_se={}, frac_best=1.0,
                         opt=dict(converged=True))}
    dec = dict(chosen=chosen, reason=reason, adopt=adopt,
               gates=gates if gates is not None
               else {chosen: dict(hard=[], warn=[])},
               ranking=[])
    out = dict(f=f, z=z, fits=fits, dec=dec, chosen=chosen)
    return out, z, f


class AcceptanceTests(unittest.TestCase):

    def test_01_C_over_tolerance_fails_even_if_R_and_tau_pass(self):
        """负对照：C 超限必须单独把 par_ok 打成 False。"""
        c = base_case()
        r_true, tau_true = 200.0, 0.02
        r_fit = r_true * (1 - 0.029)              # R 2.9% < 3%
        tau_fit = tau_true * (1 + 0.049)          # τ 4.9% < 5%
        c_fit = tau_fit / r_fit                   # C 8.03% > 5%
        params = dict(Rs=10.0, R1=r_fit, C1=c_fit)
        out, z, f = fake_out('V-K1-RC', params)
        res = ex.evaluate_axes(c, out, z, z, f)
        pe = list(res['param_error'].values())[0]

        self.assertLessEqual(pe['R_rel'], 0.03)
        self.assertLessEqual(pe['tau_rel'], 0.05)
        self.assertTrue(pe['C_applicable'], pe['C_reason'])
        self.assertGreater(pe['C_rel'], c['criteria']['tol_C_percent'] / 100.0)
        self.assertIs(res['axes']['par_ok'], False)
        self.assertEqual(res['axes']['verdict'], 'FAIL')

    def test_02_C_within_tolerance_passes(self):
        """正向对照：C 判据不能把所有 RC 都误杀。"""
        c = base_case()
        params = dict(Rs=10.0, R1=198.0, C1=1.01e-4)
        out, z, f = fake_out('V-K1-RC', params)
        res = ex.evaluate_axes(c, out, z, z, f)
        self.assertIs(res['axes']['par_ok'], True)
        self.assertEqual(res['axes']['verdict'], 'PASS')

    def test_03_omitted_does_not_mask_retention_failure(self):
        """负对照：省略弱弧但保留弧 R 超 50%，不得记 ACCEPTED_SIMPLIFICATION。"""
        c = base_case()
        c['arcs'] = [
            dict(slot=1, type='RC', R=200.0, C=1e-4, tau=0.02, n=None),
            dict(slot=2, type='RC', R=50.0, C=1e-3, tau=0.05, n=None),
        ]
        c['expected_chosen'] = ['V-K2-RC']
        c['acceptable_chosen'] = ['V-K1-RC']
        params = dict(Rs=10.0, R1=300.0, C1=0.02 / 300.0)  # τ 准、R +50%
        out, z, f = fake_out('V-K1-RC', params)
        res = ex.evaluate_axes(c, out, z, z, f)

        self.assertEqual(len(res['omitted_truth_arcs']), 1)
        self.assertIs(res['axes']['par_ok'], False)
        self.assertEqual(res['axes']['verdict'], 'FAIL')

    def test_04_omitted_with_all_matched_passing_is_accepted(self):
        """正向对照：真有省略且保留弧全过时，才允许 'omitted'。"""
        c = base_case()
        c['arcs'] = [
            dict(slot=1, type='RC', R=200.0, C=1e-4, tau=0.02, n=None),
            dict(slot=2, type='RC', R=50.0, C=1e-3, tau=0.05, n=None),
        ]
        c['expected_chosen'] = ['V-K2-RC']
        c['acceptable_chosen'] = ['V-K1-RC']
        params = dict(Rs=10.0, R1=200.0, C1=1e-4)
        out, z, f = fake_out('V-K1-RC', params)
        res = ex.evaluate_axes(c, out, z, z, f)

        self.assertEqual(len(res['omitted_truth_arcs']), 1)
        self.assertEqual(res['axes']['par_ok'], 'omitted')
        self.assertEqual(res['axes']['verdict'], 'ACCEPTED_SIMPLIFICATION')

    def test_05_tau_sep_finite_below_threshold_is_hard_gate(self):
        """有限 tau_sep=0.2 dec < 0.5：生产硬门须被读取且执行器复算一致。"""
        c = base_case()
        chosen = 'V-K2-ZARC'
        tau1, sep = 0.01, 0.2
        tau2 = tau1 * 10 ** sep
        n1 = n2 = 0.85
        r1 = r2 = 100.0
        params = dict(Rs=10.0, R1=r1, Q1=tau1 ** n1 / r1, n1=n1,
                      R2=r2, Q2=tau2 ** n2 / r2, n2=n2)
        hard = [f'多弧 τ 间距 {sep:.2f} dec 重合退化']
        out, z, f = fake_out(chosen, params,
                             gates={chosen: dict(hard=hard, warn=[])})
        res = ex.evaluate_axes(c, out, z, z, f)
        ti = res['notes']['tau_sep']

        self.assertEqual(ti['applicability'], 'applicable')
        self.assertEqual(ti['handling'], 'gate_checked')
        self.assertTrue(ti['executor_gate_triggered'])
        self.assertTrue(ti['production_hard_gate'])
        self.assertTrue(ti['consistent'])
        self.assertIs(res['axes']['id_ok'], False)

    def test_06_tau_sep_nan_is_record_only_not_auto_pass(self):
        """NaN：严格 record_only；但其他硬门仍然生效。"""
        c = base_case()
        chosen = 'V-K2-RC'
        params = dict(Rs=10.0, R1=200.0, C1=1e-4, R2=50.0, C2=1e-3)
        out, z, f = fake_out(chosen, params)
        res = ex.evaluate_axes(c, out, z, z, f)
        ti = res['notes']['tau_sep']

        self.assertEqual(ti['handling'], c['criteria']['tau_sep_when_nan'])
        self.assertEqual(ti['applicability'], 'not_applicable')
        self.assertTrue(np.isnan(ti['tau_sep']))
        self.assertFalse(ti['executor_gate_triggered'])
        self.assertIs(res['axes']['id_ok'], True)   # 无其他硬门

        out2, z2, f2 = fake_out(
            chosen, params,
            gates={chosen: dict(hard=['Rs 偏差 30% >25%'], warn=[])})
        res2 = ex.evaluate_axes(c, out2, z2, z2, f2)
        self.assertIs(res2['axes']['id_ok'], False)  # NaN 不吞掉别的门

    def test_07_effective_path_uses_evidence_not_model_name(self):
        """effective_path 只从 dec 载荷判；裸 RC 名不得反推内联降维。"""
        inline = ex.effective_path_of(dict(
            chosen='V-K1-RC', adopt=None,
            reason='ZARC→RC 降维（n=0.9750>0.97，ΔBIC=1.0<6）；简约优先'))
        self.assertEqual(inline['path'], 'inline_bic_reduction')
        self.assertTrue(inline['determinate'])

        hook = ex.effective_path_of(dict(
            chosen='V-K1-RC', adopt=None, reason='简约优先',
            gates={'zarc_rc_reduction': [{
                'original_model': 'V-K1-ZARC',
                'target_model': 'V-K1-RC',
                'decision': {'reason': 'accepted'}}]}))
        self.assertEqual(hook['path'], 'hook_zarc_to_rc_reduction')

        unknown = ex.effective_path_of(dict(
            chosen='V-K1-RC', adopt=None, reason='简约优先'))
        self.assertEqual(unknown['path'], 'no_reduction_evidence')
        self.assertFalse(unknown['determinate'])

    def test_11_RC_truth_to_ZARC_fit_n_inside_tolerance(self):
        """RC→ZARC：拟合 n 与理想值 1 接近时允许。"""
        c = base_case()
        c['arcs'] = [dict(slot=1, type='RC', R=200.0, C=1e-4,
                          tau=0.02, n=None)]
        n, r, tau = 0.99, 200.0, 0.02
        params = dict(Rs=10.0, R1=r, Q1=tau ** n / r, n1=n)
        out, z, f = fake_out('V-K1-ZARC', params)
        res = ex.evaluate_axes(c, out, z, z, f)
        pe = list(res['param_error'].values())[0]
        self.assertAlmostEqual(pe['n_abs'], 0.01, places=12)
        self.assertIn('truth RC -> fit ZARC', pe['n_rule'])
        self.assertIs(res['axes']['par_ok'], True)

    def test_12_RC_truth_to_ZARC_fit_n_outside_tolerance(self):
        """RC→ZARC：拟合 n=0.90 远离理想值，n 门必须执行。"""
        c = base_case()
        c['arcs'] = [dict(slot=1, type='RC', R=200.0, C=1e-4,
                          tau=0.02, n=None)]
        n, r, tau = 0.90, 200.0, 0.02
        params = dict(Rs=10.0, R1=r, Q1=tau ** n / r, n1=n)
        out, z, f = fake_out('V-K1-ZARC', params)
        res = ex.evaluate_axes(c, out, z, z, f)
        pe = list(res['param_error'].values())[0]
        self.assertAlmostEqual(pe['n_abs'], 0.10, places=12)
        self.assertIs(res['axes']['par_ok'], False)
        self.assertEqual(res['axes']['verdict'], 'FAIL')

    def test_13_ZARC_truth_to_RC_fit_n_inside_tolerance(self):
        """ZARC→RC（新增规则）：真值 n=0.99 接近 1，允许简化。"""
        c = base_case()
        c['arcs'] = [dict(slot=1, type='ZARC', R=200.0, n=0.99,
                          tau=0.02, C=None)]
        params = dict(Rs=10.0, R1=200.0, C1=1e-4)
        out, z, f = fake_out('V-K1-RC', params)
        res = ex.evaluate_axes(c, out, z, z, f)
        pe = list(res['param_error'].values())[0]
        self.assertAlmostEqual(pe['n_abs'], 0.01, places=12)
        self.assertIn('truth ZARC -> fit RC', pe['n_rule'])
        self.assertIs(res['axes']['par_ok'], True)

    def test_14_ZARC_truth_to_RC_fit_n_outside_tolerance(self):
        """ZARC→RC（新增规则）：真值 n=0.90，不得因拟合无 n 而静默跳过。"""
        c = base_case()
        c['arcs'] = [dict(slot=1, type='ZARC', R=200.0, n=0.90,
                          tau=0.02, C=None)]
        params = dict(Rs=10.0, R1=200.0, C1=1e-4)
        out, z, f = fake_out('V-K1-RC', params)
        res = ex.evaluate_axes(c, out, z, z, f)
        pe = list(res['param_error'].values())[0]
        self.assertAlmostEqual(pe['n_abs'], 0.10, places=12)
        self.assertIn('truth ZARC -> fit RC', pe['n_rule'])
        self.assertIs(res['axes']['par_ok'], False)
        self.assertEqual(res['axes']['verdict'], 'FAIL')

    def test_15_ZARC_truth_missing_n_to_RC_fit_fails_closed(self):
        """最后边界：ZARC 真值缺 n + RC 拟合正常，也不得判参数恢复通过。"""
        c = base_case()
        c['arcs'] = [dict(slot=1, type='ZARC', R=200.0, n=None,
                          tau=0.02, C=None)]
        params = dict(Rs=10.0, R1=200.0, C1=1e-4)   # R/τ 完全正确
        out, z, f = fake_out('V-K1-RC', params)
        res = ex.evaluate_axes(c, out, z, z, f)
        pe = list(res['param_error'].values())[0]

        self.assertLessEqual(pe['R_rel'], 0.03)
        self.assertLessEqual(pe['tau_rel'], 0.05)
        self.assertIsNone(pe['n_abs'])
        self.assertTrue(pe['n_fail_closed'])
        self.assertIn('ZARC 真值缺少 n', pe['n_rule'])
        self.assertIs(res['axes']['par_ok'], False)
        self.assertEqual(res['axes']['verdict'], 'FAIL')

    def test_09_homogeneous_K_arcs_are_not_dropped(self):
        """回归：V-K2-RC / V-K2-ZARC 名字只有一个词元，但必须按 K 展开全部弧。"""
        p_rc = dict(Rs=10.0, R1=100.0, C1=1e-4, R2=200.0, C2=2e-3)
        arcs = ex.model_arcs_from_params('V-K2-RC', p_rc)
        self.assertEqual(len(arcs), 2)
        self.assertEqual([a['tau'] for a in arcs], [0.01, 0.4])

        p_z = dict(Rs=10.0, R1=100.0, Q1=0.002 ** 0.9 / 100.0, n1=0.9,
                   R2=200.0, Q2=0.2 ** 0.8 / 200.0, n2=0.8)
        arcs_z = ex.model_arcs_from_params('V-K2-ZARC', p_z)
        self.assertEqual(len(arcs_z), 2)
        self.assertAlmostEqual(arcs_z[0]['tau'], 0.002, places=12)
        self.assertAlmostEqual(arcs_z[1]['tau'], 0.2, places=12)

        # 混合拓扑的真实命名：RC 用 R1/C1，ZARC 用 R2/Q1/n1（独立计数器）
        p_mix = dict(Rs=10.0, R1=60.0, C1=2e-6, R2=250.0,
                     Q1=0.02 ** 0.85 / 250.0, n1=0.85)
        self.assertEqual(
            len(ex.model_arcs_from_params('V-K2-RC-ZARC', p_mix)), 2)

    def test_10_two_homogeneous_arcs_all_match_no_omission(self):
        """回归：双 RC 真值 + 双 RC 选择，不得把第二条弧误记 omitted。"""
        c = base_case()
        c['arcs'] = [
            dict(slot=1, type='RC', R=100.0, C=1e-4, tau=0.01, n=None),
            dict(slot=2, type='RC', R=200.0, C=2e-3, tau=0.4, n=None),
        ]
        c['expected_chosen'] = ['V-K2-RC']
        c['acceptable_chosen'] = ['V-K2-RC']
        params = dict(Rs=10.0, R1=100.0, C1=1e-4, R2=200.0, C2=2e-3)
        out, z, f = fake_out('V-K2-RC', params)
        res = ex.evaluate_axes(c, out, z, z, f)
        self.assertEqual(len(res['param_error']), 2)
        self.assertEqual(res['omitted_truth_arcs'], [])
        self.assertIs(res['axes']['par_ok'], True)
        self.assertEqual(res['axes']['verdict'], 'PASS')

    def test_08_matrix_and_preflight_contract_untouched(self):
        """矩阵 17 例与预检不拟合契约保持不变。"""
        with open(MATRIX, encoding='utf-8') as fh:
            doc = json.load(fh)
        self.assertEqual(doc['n_cases'], 17)
        self.assertEqual(doc['status'], 'DESIGN_ONLY_NOT_EXECUTED')
        self.assertEqual(len(ex.EXPECTED_IDS), 17)
        for c in doc['cases']:
            self.assertIn('tol_C_percent', c['criteria'])
            self.assertIn('tau_sep_min_dec', c['criteria'])
            self.assertIn('strict_identity',
                          c['criteria']['objective_compatibility'])


if __name__ == '__main__':
    unittest.main(verbosity=2)
