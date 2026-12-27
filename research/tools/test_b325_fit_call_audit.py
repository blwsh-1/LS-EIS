# -*- coding: utf-8 -*-
"""B-3.2.5 执行器拟合调用审计测试（**不调用真实拟合**）。

用假的 `call_fit_spectrum()` 替换唯一调用点，模拟：
  A. 17 条全部正常返回；
  B. 某条拟合本身抛异常；
  C. 拟合已返回、但后续 evaluate_axes() 抛异常。
证明调用次数按"是否真的进入/返回 fit"统计，而不是按结果是否整理成功统计。

默认预检的 `fit_calls=0` 契约也在本文件复核。
"""
import json
import os
import sys
import tempfile
import unittest

import numpy as np

HERE = os.path.dirname(os.path.abspath(__file__))
for _p in (HERE, r'D:\bmdrt_fit\panel'):
    if _p not in sys.path:
        sys.path.insert(0, _p)

import fit_engine as fe                       # noqa: E402
import run_b325_batch1 as ex                  # noqa: E402


def synthetic_out(c, f):
    """用矩阵真值参数造一个自洽的假 decide 载荷（不是真实拟合结果）。"""
    model = c['model_truth']
    md = fe.MODELS[model]
    pvec = np.array([c['params_truth'][p] for p in md['param_names']], float)
    z = np.asarray(md['z'](2 * np.pi * f, pvec), complex)
    fits = {model: dict(params=dict(c['params_truth']), bic=0.0, rss_w=1.0,
                        rwp_w=0.0, rel_se={}, frac_best=1.0,
                        opt=dict(converged=True))}
    dec = dict(chosen=model, reason='synthetic decide (no real fit)',
               adopt=None, ranking=[],
               gates={model: dict(hard=[], warn=[])})
    return dict(f=f, z=z, fits=fits, dec=dec, chosen=model)


def fake_fit_factory(doc, raise_at=None):
    counter = [0]

    def fake_fit(f, zre, zim, **kwargs):
        i = counter[0]
        counter[0] += 1
        c = doc['cases'][i]
        if raise_at is not None and i == raise_at:
            raise RuntimeError('synthetic fit failure')
        return synthetic_out(c, f)

    return fake_fit


class FitCallAuditTests(unittest.TestCase):

    def setUp(self):
        self.doc = ex.load_matrix()
        self.pf = ex.preflight(self.doc)
        self.assertTrue(self.pf[0]['passed'])
        self._orig_fit = ex.call_fit_spectrum
        self._orig_eval = ex.evaluate_axes
        self._orig_results = ex.RESULTS_PATH
        fd, self.tmp_path = tempfile.mkstemp(suffix='.json')
        os.close(fd)
        ex.RESULTS_PATH = self.tmp_path

    def tearDown(self):
        ex.call_fit_spectrum = self._orig_fit
        ex.evaluate_axes = self._orig_eval
        ex.RESULTS_PATH = self._orig_results
        if os.path.exists(self.tmp_path):
            os.remove(self.tmp_path)

    def test_01_all_calls_completed_counted(self):
        ex.call_fit_spectrum = fake_fit_factory(self.doc)
        res = ex.run_execute(self.doc, self.pf)
        self.assertEqual(res['n_fit_calls_started'], 17)
        self.assertEqual(res['n_fit_calls_completed'], 17)
        self.assertEqual(res['n_fit_calls_raised'], 0)
        self.assertEqual(res['n_cases_with_evaluation_error'], 0)
        self.assertEqual(len(res['cases']), 17)
        for r in res['cases']:
            self.assertTrue(r['fit_call_audit']['started'])
            self.assertTrue(r['fit_call_audit']['completed'])

    def test_02_fit_raise_is_counted_as_started_and_raised(self):
        # 第 3 条（下标 2）拟合本身抛异常
        ex.call_fit_spectrum = fake_fit_factory(self.doc, raise_at=2)
        res = ex.run_execute(self.doc, self.pf)
        self.assertEqual(res['n_fit_calls_started'], 17)
        self.assertEqual(res['n_fit_calls_completed'], 16)
        self.assertEqual(res['n_fit_calls_raised'], 1)
        self.assertEqual(res['n_cases_with_evaluation_error'], 0)

        err = [r for r in res['cases'] if 'error' in r]
        self.assertEqual(len(err), 1)
        self.assertEqual(err[0]['case_id'], self.doc['cases'][2]['case_id'])
        a = err[0]['fit_call_audit']
        self.assertTrue(a['started'])
        self.assertFalse(a['completed'])
        self.assertTrue(a['raised'])
        self.assertFalse(a['evaluation_error'])
        self.assertIn('sha1_before_fit', err[0])

    def test_03_evaluation_error_after_fit_keeps_call_count(self):
        ex.call_fit_spectrum = fake_fit_factory(self.doc)
        orig_eval = ex.evaluate_axes

        def boom(c, out, z_true, z_obs, f):
            if c['case_id'] == 'T1-b':
                raise RuntimeError('synthetic evaluation failure')
            return orig_eval(c, out, z_true, z_obs, f)

        ex.evaluate_axes = boom
        res = ex.run_execute(self.doc, self.pf)

        # 关键：拟合已经返回，评价阶段失败不得把这条调用从审计里抹掉。
        self.assertEqual(res['n_fit_calls_started'], 17)
        self.assertEqual(res['n_fit_calls_completed'], 17)
        self.assertEqual(res['n_fit_calls_raised'], 0)
        self.assertEqual(res['n_cases_with_evaluation_error'], 1)

        err = [r for r in res['cases'] if 'error' in r]
        self.assertEqual(len(err), 1)
        self.assertEqual(err[0]['case_id'], 'T1-b')
        a = err[0]['fit_call_audit']
        self.assertTrue(a['started'])
        self.assertTrue(a['completed'])
        self.assertFalse(a['raised'])
        self.assertTrue(a['evaluation_error'])
        self.assertIsNotNone(err[0]['fit_reason'])

    def test_04_preflight_still_makes_zero_fit_calls(self):
        report, zmap, _, _, _, obs_source, _ = ex.preflight(self.doc)
        self.assertEqual(report['fit_calls'], 0)
        self.assertEqual(report['n_cases'], 17)
        self.assertTrue(report['passed'])
        pc = report['shared_obs_pair_check']
        self.assertTrue(pc['sha1_equal'])
        self.assertTrue(pc['array_equal'])
        self.assertFalse(pc['negative_control']['equal_to_shared'])
        self.assertEqual(obs_source['T4-b'], 'T4-a')
        self.assertEqual(len(zmap), 17)

    def test_06_source_audit_fields_are_complete(self):
        a = ex.source_audit('unit test')
        self.assertTrue(a['fe_file'].replace('\\', '/').endswith('fit_engine.py'))
        self.assertEqual(len(a['fe_sha256']), 64)
        self.assertEqual(len(a['git_head']), 40)
        self.assertIsInstance(a['git_status_porcelain'], str)
        self.assertIn('unit test', a['note'])
        self.assertTrue(a['captured_at'])

    def test_05_effective_path_fields_survive_in_results(self):
        ex.call_fit_spectrum = fake_fit_factory(self.doc)
        res = ex.run_execute(self.doc, self.pf)
        for r in res['cases']:
            notes = r['metrics']['notes']
            self.assertIn('effective_path_determinate', notes)
            self.assertIn('effective_path_detail', notes)
            detail = notes['effective_path_detail']
            self.assertIn('determinate', detail)
            self.assertIn('reason', detail['evidence'])
            self.assertIsNotNone(r['fit']['reason'])


if __name__ == '__main__':
    unittest.main(verbosity=2)
