# -*- coding: utf-8 -*-
"""结果四态（A/B/C/D）与候选集合输出测试（2026-12-20）。

覆盖：
1. result_state 纯函数四态分支：A 唯一可采纳 / B 多候选等价 / C 不可采纳 / D 无候选
2. unsampled_families 族覆盖声明
3. fit_spectrum 真实拟合：dec 带四态字段且不改变 chosen 语义
4. 导出：summary 带 state/state_note、params 带 rel_se、压缩包 README 带声明
"""
from __future__ import annotations

import io
import sys
import zipfile
from pathlib import Path

_ROOT = Path(__file__).resolve().parents[1]
for _p in (str(_ROOT / 'app' / 'panel'), str(_ROOT / 'app')):
    if _p not in sys.path:
        sys.path.insert(0, _p)

import numpy as np

import fit_decide as fd
import fit_models as fm


def _row(m, bic, verdict='候选', metric='BIC'):
    return dict(model=m, value=bic, metric=metric, verdict=verdict)


# ---------------------------------------------------------------------------
# 1. 纯函数四态
# ---------------------------------------------------------------------------
def test_state_a_unique():
    dec = dict(chosen='V-K1-ZARC', winner='V-K1-ZARC',
               ranking=[_row('V-K1-ZARC', 100.0, '采纳'),
                        _row('V-K2-ZARC', 120.0, '基本无支持')])
    r = fd.result_state(dec)
    assert r['state'] == 'A', r
    assert r['admissible'] == ['V-K1-ZARC', 'V-K2-ZARC'], r
    assert r['equivalent'] == [], r
    assert '唯一可采纳' in r['state_note'], r


def test_state_b_equivalent():
    dec = dict(chosen='V-K1-ZARC', winner='V-K2-ZARC',
               ranking=[_row('V-K2-ZARC', 100.0, '稍弱'),
                        _row('V-K1-ZARC', 104.0, '采纳')])
    r = fd.result_state(dec)
    assert r['state'] == 'B', r
    assert r['equivalent'] == ['V-K2-ZARC'], r
    assert r['admissible'][0] == 'V-K2-ZARC', r


def test_state_c_adopt_and_gate():
    ad = dict(ok=False, model='V-K1-ZARC', rwp_w=3.2, best=1.7, ratio=1.9)
    dec = dict(chosen='V-K1-ZARC', winner='V-K1-ZARC', adopt=ad,
               ranking=[_row('V-K1-ZARC', 100.0, '采纳'),
                        _row('V-K2-ZARC', 101.0, '候选')])
    r = fd.result_state(dec)
    assert r['state'] == 'C', r
    assert '未过采纳门槛' in r['state_note'], r
    # 硬门全剔（chosen=None，仍有 winner/候选）
    dec2 = dict(chosen=None, winner='V-K1-ZARC', reason='无候选通过可用门（共 8 条）',
                ranking=[_row('V-K1-ZARC', 100.0, '剔除：Rs 偏差 +40%')])
    r2 = fd.result_state(dec2)
    assert r2['state'] == 'C', r2
    assert r2['admissible'] == [], r2
    # 贝叶斯采样门禁未过
    dec3 = dict(chosen='T15_bmdrt_adr', winner='T15_bmdrt_adr',
                selection_status='rejected',
                ranking=[_row('T15_bmdrt_adr', 0.01, '采纳', metric='RMSE')])
    r3 = fd.result_state(dec3)
    assert r3['state'] == 'C' and '采样门禁' in r3['state_note'], r3


def test_state_d_empty():
    r = fd.result_state(dict(chosen=None, winner=None, ranking=[]))
    assert r['state'] == 'D', r
    assert '无法解释' in r['state_note'], r


def test_state_never_changes_decision():
    """纯展示层：调用前后 dec 的 chosen/winner 不变。"""
    dec = dict(chosen='V-K1-ZARC', winner='V-K1-ZARC',
               ranking=[_row('V-K1-ZARC', 100.0, '采纳')])
    before = (dec['chosen'], dec['winner'])
    fd.result_state(dec)
    assert (dec['chosen'], dec['winner']) == before


# ---------------------------------------------------------------------------
# 2. 未采样族
# ---------------------------------------------------------------------------
def test_unsampled_families():
    assert fm.unsampled_families(['V']) == ['NA', 'P', 'X']
    assert fm.unsampled_families(['V', 'NA', 'P']) == ['X']
    assert fm.unsampled_families(['ALL']) == []
    assert fm.unsampled_families(['P']) == ['V', 'NA', 'X']


# ---------------------------------------------------------------------------
# 3. 真实拟合：dec 带四态 + 未采样族，且不改 chosen
# ---------------------------------------------------------------------------
def test_fit_spectrum_attaches_state():
    from fit_pipeline import fit_spectrum

    rs, rct, q, n, fpk = 5.0, 200.0, 1.0 / (200.0 * (2 * np.pi * 10.0)), 0.9, 10.0
    f = np.logspace(-2, 5, 41)
    w = 2 * np.pi * f
    z = rs + 1.0 / (q * (1j * w) ** n + 1.0 / rct)
    rng = np.random.default_rng(20261220)
    z = z * (1 + 0.003 * (rng.standard_normal(z.shape)
                          + 1j * rng.standard_normal(z.shape)))
    out = fit_spectrum(f, z.real, z.imag, models=['V-K1-ZARC'], n_starts=2)
    dec = out['dec']
    assert dec.get('state') in ('A', 'B'), dec.get('state')
    assert dec.get('state_note'), dec
    assert dec.get('unsampled_families') == ['NA', 'P', 'X'], dec
    assert dec.get('admissible'), dec
    assert dec.get('chosen') == out.get('chosen')


# ---------------------------------------------------------------------------
# 4. 导出列与声明
# ---------------------------------------------------------------------------
def test_export_state_and_notes():
    import export_data

    f = np.logspace(-2, 4, 15)
    rec = dict(
        id='s1', name='demo-1.0V', chosen='V-K1-ZARC', winner='V-K1-ZARC',
        state='A', state_note='唯一可采纳：V-K1-ZARC 通过全部门禁',
        reason='BIC 最优且通过可用门',
        f=f.tolist(), z=[float(x) for x in f], zi=[float(-x) for x in f],
        Rs_hf=5.0, Rpol=200.0, f_peak=10.0,
        fits=[dict(model='V-K1-ZARC', rmse=0.01, bic=10.0, rwp=1.0,
                   rwp_w=1.0, acf=0.1, params={'Rs': 5.0, 'R1': 200.0},
                   rel_se={'R1': 0.63, 'Rs': 0.05})],
        ranking=[_row('V-K1-ZARC', 10.0, '采纳')],
    )
    tabs = export_data.build_datasets([rec], {}, ['summary', 'params'],
                                      models=fm.MODELS)
    by = {t['key']: t for t in tabs}
    shr = by['summary']['header']
    assert 'state' in shr and 'state_note' in shr, shr
    i_s, i_n = shr.index('state'), shr.index('state_note')
    assert by['summary']['rows'][0][i_s] == 'A', by['summary']['rows'][0]
    assert '唯一可采纳' in by['summary']['rows'][0][i_n]
    phr = by['params']['header']
    assert 'rel_se' in phr, phr
    i_r = phr.index('rel_se')
    assert 'R1:63%' in str(by['params']['rows'][0][i_r]), \
        by['params']['rows'][0][i_r]
    # zip README 带固定声明
    zb = export_data.to_zip(tabs, {'谱数': 1})
    rd = zipfile.ZipFile(io.BytesIO(zb)).read('README.txt').decode('utf-8-sig')
    assert 'EIS 拟合导出声明' in rd and '权重' in rd and '物理解释' in rd
    # 旧结果缺 state：导出时只读补算
    rec2 = dict(rec, state=None, state_note=None)
    tabs2 = export_data.build_datasets([rec2], {}, ['summary'],
                                       models=fm.MODELS)
    h2 = tabs2[0]['header']
    assert tabs2[0]['rows'][0][h2.index('state')] in ('A', 'B', 'C', 'D')


def test_diagnostics_window_and_parameter_flags():
    """Stage D1：窗口不足与参数不可辨识可同时成立，不误判为模型失配。"""
    ad = dict(ok=False, model='P-par2-W', rwp_w=4.10, best=2.14, ratio=1.91)
    gates = {
        'P-par2-W': dict(hard=[], warn=['参数强相关（C2↔C1 ρ=1.0000）',
                                       '近优多解（2 簇参数不同的解）']),
        'P-3arcRL': dict(hard=['R1 标准误 ±60%（该电阻不可辨识）',
                               '弧尾外推（最慢过程峰位 0.0315 Hz < f_min/2=0.05 Hz）']),
    }
    dec = dict(chosen='P-par2-W', winner='P-par2-W', adopt=ad, gates=gates,
               ranking=[_row('P-3arcRL', -969.3, '剔除：弧尾外推'),
                        _row('P-par2-W', -825.2, '采纳')])
    r = fd.result_state(dec)
    assert r['state'] == 'C'
    d = r['diagnostics']
    assert d['window_insufficient'] is True
    assert d['tail_extrapolation_rejected'] is True
    assert d['parameter_nonidentifiable'] is True
    assert d['fit_quality_insufficient'] is False
    assert d['model_mismatch_suspected'] is False
    assert d['window_note'] and '0.003 Hz' in d['window_note']
    # 不得改变原有四态与集合字段
    assert r['admissible'] == ['P-par2-W'] and r['equivalent'] == []


def test_diagnostics_mismatch_and_a_state():
    """无可解释硬门时标记 model_mismatch_suspected；A 态全 False。"""
    ad = dict(ok=False, model='V-K1-RC', rwp_w=34.39, best=2.27, ratio=15.2)
    dec = dict(chosen='V-K1-RC', winner='V-K1-RC', adopt=ad,
               gates={'V-K1-RC': dict(hard=[], warn=[])},
               ranking=[_row('V-K1-RC', -100.0, '采纳')])
    r = fd.result_state(dec)
    assert r['state'] == 'C'
    d = r['diagnostics']
    assert d['model_mismatch_suspected'] is True
    assert not (d['window_insufficient'] or d['parameter_nonidentifiable']
                or d['fit_quality_insufficient'] or d['tail_extrapolation_rejected'])
    assert d['window_note'] is None
    clean = fd.result_state(dict(
        chosen='V-K1-ZARC', winner='V-K1-ZARC',
        gates={'V-K1-ZARC': dict(hard=[], warn=[])},
        ranking=[_row('V-K1-ZARC', 100.0, '采纳')]))
    assert clean['state'] == 'A'
    assert all(v is False for k, v in clean['diagnostics'].items()
               if k != 'window_note')
    assert clean['diagnostics']['window_note'] is None


if __name__ == '__main__':
    for _n, _f in list(globals().items()):
        if _n.startswith('test_') and callable(_f):
            _f()
            print('PASS', _n)
