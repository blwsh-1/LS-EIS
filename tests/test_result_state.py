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
    # P3：覆盖声明列（无 coverage 时为空串；有则取 claim）
    assert 'coverage_claim' in shr, shr
    i_c = shr.index('coverage_claim')
    assert by['summary']['rows'][0][i_c] == ''
    rec_c = dict(rec, coverage=dict(claim='声明全集共 76 个规范模型；本谱已评估 25 个'))
    tabs_c = export_data.build_datasets([rec_c], {}, ['summary'],
                                        models=fm.MODELS)
    hc = tabs_c[0]['header']
    assert '声明全集' in str(tabs_c[0]['rows'][0][hc.index('coverage_claim')])
    phr = by['params']['header']
    assert 'rel_se' in phr, phr
    i_r = phr.index('rel_se')
    assert 'R1:63%' in str(by['params']['rows'][0][i_r]), \
        by['params']['rows'][0][i_r]
    # task 1/2a：params 表新增参数可信度四列；旧结果（无 diag）按 rel_se>0.5 回退
    for col in ('cond_number', 'frac_best', 'non_identifiable', 'ci95'):
        assert col in phr, phr
    assert 'R1' in str(by['params']['rows'][0][phr.index('non_identifiable')])
    rec_d = dict(rec, fits=[dict(rec['fits'][0], diag=dict(
        cond=12.5, frac_best=0.75, identifiable={'Rs': True, 'R1': False},
        ci95={'Rs': [4.9, 5.1]}))])
    tabs_d = export_data.build_datasets([rec_d], {}, ['params'],
                                        models=fm.MODELS)
    hd = tabs_d[0]['header']
    rd = tabs_d[0]['rows'][0]
    assert rd[hd.index('cond_number')] == 12.5, rd[hd.index('cond_number')]
    assert rd[hd.index('frac_best')] == 0.75
    assert rd[hd.index('non_identifiable')] == 'R1'
    assert 'Rs:' in str(rd[hd.index('ci95')])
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


def _edge_spectrum():
    """低频端 -Im Z 最大（弧尾贴 f_min 未闭合）的合成谱数据。"""
    f = np.array([100.0, 10.0, 1.0, 0.3, 0.1])
    y = np.array([2.0, 10.0, 40.0, 80.0, 100.0])
    return f, 10.0 - 1j * y


def _closed_spectrum():
    """低频端已回落（峰在窗内）的合成谱数据。"""
    f = np.array([100.0, 10.0, 1.0, 0.3, 0.1])
    y = np.array([2.0, 10.0, 100.0, 40.0, 5.0])
    return f, 10.0 - 1j * y


def test_diagnostics_window_requires_independent_evidence():
    """候选因弧尾外推被剔（risk）≠ 整条谱数据窗不足（需独立证据）。"""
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
    # 1) 无独立证据：window_insufficient=False，risk 标记为 True
    r = fd.result_state(dec)
    assert r['state'] == 'C'
    d = r['diagnostics']
    assert d['window_risk_candidate_seen'] is True
    assert d['window_insufficient'] is False
    assert d['window_evidence_source'] is None
    assert d['window_note'] is None
    assert d['tail_extrapolation_rejected'] is True
    assert d['parameter_nonidentifiable'] is True
    assert d['fit_quality_insufficient'] is False
    assert d['model_mismatch_suspected'] is False
    assert r['admissible'] == ['P-par2-W'] and r['equivalent'] == []

    # 2) 外部注入独立证据（DRT/频段）：window_insufficient=True 且记录来源
    dec2 = dict(dec, window_evidence=dict(insufficient=True, source='drt'))
    d2 = fd.result_state(dec2)['diagnostics']
    assert d2['window_insufficient'] is True
    assert d2['window_evidence_source'] == 'drt'
    assert d2['window_risk_candidate_seen'] is True
    assert d2['tail_extrapolation_rejected'] is True
    assert d2['parameter_nonidentifiable'] is True
    assert d2['window_note'] and '0.003 Hz' in d2['window_note']

    # 3) 纯数据频段证据（f/z 传参）：弧尾贴 f_min → band 证据
    f, z = _edge_spectrum()
    d3 = fd.result_state(dec, f=f, z=z)['diagnostics']
    assert d3['window_insufficient'] is True
    assert d3['window_evidence_source'] == 'band'
    assert d3['window_risk_candidate_seen'] is True
    assert d3['window_note'] and '0.003 Hz' in d3['window_note']

    # 4) 独立检查为阴性：即使有候选外推风险，也不得判 window_insufficient
    f2, z2 = _closed_spectrum()
    d4 = fd.result_state(dec, f=f2, z=z2)['diagnostics']
    assert d4['window_risk_candidate_seen'] is True
    assert d4['window_insufficient'] is False
    assert d4['window_evidence_source'] is None
    assert d4['window_note'] is None


def test_window_evidence_from_data():
    """纯数据频段证据：峰在 f_min → insufficient；峰在窗内 → False。"""
    f, z = _edge_spectrum()
    ev = fd.window_evidence_from_data(f, z)
    assert ev['insufficient'] is True
    assert ev['source'] == 'band'
    assert ev['criterion'] == 'peak_at_f_min'
    assert ev['f_min'] == 0.1 and ev['n'] == 5
    assert ev['tail_open_ratio'] == 1.0
    f2, z2 = _closed_spectrum()
    ev2 = fd.window_evidence_from_data(f2, z2)
    assert ev2['insufficient'] is False
    assert ev2['criterion'] == 'peak_inside_window'
    assert fd.window_evidence_from_data([], []) is None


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
    assert not (d['window_insufficient'] or d['window_risk_candidate_seen']
                or d['parameter_nonidentifiable']
                or d['fit_quality_insufficient'] or d['tail_extrapolation_rejected'])
    assert d['window_note'] is None and d['window_evidence_source'] is None
    # 仅有弧尾外推候选时不算「模型失配」
    dec_tail = dict(chosen='V-K1-RC', winner='V-K1-RC',
                    adopt=dict(ok=False, model='V-K1-RC', rwp_w=34.0,
                               best=2.0, ratio=17.0),
                    gates={'V-K1-RC': dict(hard=[], warn=[]),
                           'P-arcRL': dict(hard=['弧尾外推（最慢过程峰位 0.03 Hz）'],
                                           warn=[])},
                    ranking=[_row('P-arcRL', -200.0, '剔除：弧尾外推'),
                             _row('V-K1-RC', -100.0, '采纳')])
    dt = fd.result_state(dec_tail)['diagnostics']
    assert dt['window_risk_candidate_seen'] is True
    assert dt['model_mismatch_suspected'] is False
    clean = fd.result_state(dict(
        chosen='V-K1-ZARC', winner='V-K1-ZARC',
        gates={'V-K1-ZARC': dict(hard=[], warn=[])},
        ranking=[_row('V-K1-ZARC', 100.0, '采纳')]))
    assert clean['state'] == 'A'
    cd = clean['diagnostics']
    assert all(v is False for k, v in cd.items()
               if k not in ('window_note', 'window_evidence_source'))
    assert cd['window_note'] is None and cd['window_evidence_source'] is None


def test_window_evidence_persisted_in_result_state():
    """task 7：窗口证据（纯数据频段诊断）随 result_state 返回，可落盘。"""
    import fit_decide as fd

    f, z = _edge_spectrum()          # -Im Z 峰贴 f_min → 低频弧尾未闭合
    ev = fd.window_evidence_from_data(f, z)
    assert ev and ev['insufficient'] is True
    assert ev['criterion'] == 'peak_at_f_min'
    assert abs(ev['tail_open_ratio'] - 1.0) < 1e-9
    dec = {'chosen': 'V-K1-ZARC',
           'ranking': [{'model': 'V-K1-ZARC', 'value': -100.0, 'bic': -100.0,
                        'verdict': '采纳'}]}
    rs = fd.result_state(dec, f=f, z=z)
    we = rs.get('window_evidence')
    assert isinstance(we, dict), rs.keys()
    assert we['insufficient'] is True and we['source'] == 'band'
    assert we['n'] == 5 and we['f_min'] == 0.1 and we['f_max'] == 100.0
    assert we['f_peak_hz'] == 0.1
    assert (rs.get('diagnostics') or {}).get('window_insufficient') is True

    f2, z2 = _closed_spectrum()      # 峰在窗内 → 非 insufficient
    rs2 = fd.result_state(dec, f=f2, z=z2)
    we2 = rs2.get('window_evidence')
    assert isinstance(we2, dict) and we2['insufficient'] is False
    assert we2['criterion'] == 'peak_inside_window'

    # 外部注入 window_evidence 时优先保留（不被现算覆盖）
    dec_ev = dict(dec, window_evidence={'insufficient': False,
                                        'source': 'drt', 'note': 'x'})
    rs3 = fd.result_state(dec_ev, f=f, z=z)
    assert rs3['window_evidence'].get('source') == 'drt'


def test_fit_spectrum_attaches_window_evidence():
    """fit_spectrum 的 dec 附带 window_evidence（_attach_state 经 result_state）。"""
    import fit_engine as fe

    f, z = _edge_spectrum()
    out = fe.fit_spectrum(f, z.real, z.imag, models=['V-K1-ZARC'],
                          n_starts=1, auto=True)
    we = (out.get('dec') or {}).get('window_evidence')
    assert isinstance(we, dict) and we.get('insufficient') is True, we
    dg = (out.get('dec') or {}).get('diagnostics') or {}
    assert dg.get('window_insufficient') is True
    assert dg.get('window_evidence_source') == 'band'


def test_rc_arc_slow_tau():
    """理想 C 弧 τ=R·C 也进 _slow_tau（2026-12-23：P-par2-W 曾逃弧尾外推门）。

    `(C|R)` 配对按电路字符串 + 命名顺序解析；裸露 C（P-4branch C1）与
    纯串联 C（T12_RQ_C）不构成 Debye 弧，不配对。
    """
    assert fd._rc_pairs('P-par2-W') == {'C1': 'R1', 'C2': 'R2', 'C3': 'R3'}
    assert fd._rc_pairs('P-4branch') == {'C2': 'R1'}
    assert fd._rc_pairs('T12_RQ_C') == {}
    assert fd._rc_pairs('T14_RQ_RC') == {'C1': 'R2'}
    assert fd._rc_pairs('V-K2-RC') == {'C1': 'R1', 'C2': 'R2'}
    assert fd._rc_pairs('V-K1-ZARC-W') == {}
    # par2-W：三支 (R·C) = 1.977 / 5.756 / 0.105 s → 最慢 5.756 s
    p = dict(Rs=8.5448, C1=2.4846e-4, R1=7958.85, C2=3.4130e-4,
             R2=16864.96, C3=4.9589e-4, R3=212.70, sigma1=304.27)
    t = fd._slow_tau(p, 'P-par2-W')
    assert abs(t - 5.756) < 0.01, t
    # 有 Q 弧时取 max（ZARC τ=4.0 s 与 C 弧 τ=2.0 s → 4.0）
    assert abs(fd._slow_tau(dict(Rs=1, C1=1e-3, C2=2e-3, R1=1000, R2=5,
                                 R3=10, L1=1e-6, R4=10, L2=1e-6),
                            'P-4branch') - 2.0) < 1e-6
    assert abs(fd._slow_tau(dict(R1=100.0, Q1=0.1, n1=2.0, R2=1.0, C1=4.0),
                            'T14_RQ_RC') - 4.0) < 1e-6
    # 纯串联 C 不产 τ → 只剩 Q 弧 τ=(R·Q)^(1/n)=1.0
    assert abs(fd._slow_tau(dict(R1=100.0, Q1=1.0, n1=2.0, C1=1e-6),
                            'T12_RQ_C') - 10.0) < 1e-6


if __name__ == '__main__':
    for _n, _f in list(globals().items()):
        if _n.startswith('test_') and callable(_f):
            _f()
            print('PASS', _n)
