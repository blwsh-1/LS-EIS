# -*- coding: utf-8 -*-
"""状态文件安全性与单实例：绘图曲线瘦身、坏档保留与回退、自动备份、schema、
launcher 端口识别与跨端口单实例扫描。

全部在独立临时目录完成；不碰真实 data/。
"""
from __future__ import annotations

import json
import os
import subprocess
import sys
import threading
import time
import urllib.request
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path

_HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(_HERE))
from _common import (PY, ROOT, Checker, ServerProc, TempHome, ensure_app_path,
                     free_port)


def _run_import(home, snippet):
    """在临时 home 下导入 server 并执行 snippet（独立子进程，避免模块级
    _load_state 互相污染；也能捕获 import 期崩溃）。"""
    code = ("import sys; sys.path[:0] = [%r, %r]; import server; "
            % (str(ROOT / 'app' / 'panel'), str(ROOT / 'app'))) + snippet
    r = subprocess.run([str(PY), '-c', code], env=home.env(),
                       capture_output=True, text=True, encoding='utf-8',
                       errors='replace', timeout=120)
    return r.returncode, r.stdout, r.stderr


def test_slim_sig_list():
    c = Checker('slim_sig_list')
    with TempHome('eis_t_slim_') as home:
        rc, out, err = _run_import(home, (
            "import json\n"
            "from server import _slim_sig_list\n"
            "print('R1', json.dumps(_slim_sig_list("
            "[26.654690010014207, 0.0, -0.123456789012, 100000.0])))\n"
            "print('R2', json.dumps(_slim_sig_list([float('nan'), 1.0])))\n"
            "print('R3', json.dumps(_slim_sig_list([])))\n"
            "print('R4', repr(_slim_sig_list([None, 1.0])))\n"
            "print('R5', json.dumps(_slim_sig_list([[1.23456789, 2.3456789]])))\n"
        ))
    c.check(rc == 0, 'slim helper runs', err[-500:])
    c.check('R1 [26.6547, 0.0, -0.123457, 100000.0]' in out,
            'slim keeps 6 significant digits', out)
    c.check('R2 [NaN, 1.0]' in out, 'slim leaves non-finite untouched', out)
    c.check('R3 []' in out, 'slim empty list', out)
    c.check("R4 [None, 1.0]" in out,
            'slim leaves list containing None untouched', out)
    c.check('R5 [[1.23456789, 2.3456789]]' in out,
            'slim passes 2-D list through untouched', out)
    c.finish()


def _mk_state():
    """一条旧格式（全精度曲线）结果：用于验证坏档回退与精度迁移。"""
    f = [1.0, 2.0, 5.0, 10.0]
    rec = {'id': 's1', 'name': 'a.csv', 'f': f, 'zre': [10] * 4,
           'zim': [-1] * 4, 'mask': [], 'condition': 'OER',
           'chosen': 'V-K1-ZARC',
           'fits': [{'model': 'V-K1-ZARC', 'params': {'Rs': 10},
                     'rwp_w': 5.0, 'bic': -100.0, 'rmse': 0.01, 'band': {}}],
           'zfits_plot': {'V-K1-ZARC': [
               [26.654690010014207] * 3, [-12.3456789012345] * 3]},
           'fplot': [1.123456789012, 2.234567890123, 5.345678901234]}
    return {'spectra': {'s1': {'id': 's1', 'name': 'a.csv', 'f': f,
                               'zre': [10.0] * 4, 'zim': [-1.0] * 4,
                               'mask': [], 'n': 4, 'condition': 'OER'}},
            'results': {'s1': rec}, 'trash': {}, 'trash_dropped': 0}


def test_plot_curves_strip_and_rebuild():
    """P2-1：zfits_plot 落盘剥离，载入时按模型参数/插值重建回内存。"""
    c = Checker('plot_curves_rebuild')
    with TempHome('eis_t_curve_') as home:
        rc, out, err = _run_import(home, (
            "import numpy as np\n"
            "import panel_state as ps\n"
            "import fit_engine as fe\n"
            "f = np.logspace(-1, 4, 21)\n"
            "w = 2 * np.pi * f\n"
            "z = 10.0 + 60.0 / (1 + 1j * w * 0.02)\n"
            "r = fe.fit_one(w, z, 'V-K1-ZARC', n_starts=1)\n"
            "params = {k: round(float(v), 6) for k, v in r['params'].items()\n"
            "          if isinstance(v, (int, float, np.floating))}\n"
            "zm = np.asarray(r['zmodel']).astype(complex).ravel()\n"
            "fplot = np.logspace(-1, 4, 541)\n"
            "rec = {'f': f.tolist(), 'fplot': fplot.tolist(),\n"
            "       'fits': [{'model': 'V-K1-ZARC', 'params': params}],\n"
            "       'zfits': {'V-K1-ZARC': [zm.real.tolist(), zm.imag.tolist()],\n"
            "                 'BAYES_V_K1_W': [zm.real.tolist(), zm.imag.tolist()]},\n"
            "       'zfits_plot': {'V-K1-ZARC': [[1.0] * 541, [2.0] * 541]}}\n"
            "out = ps._strip_plot_curves({'s': rec})\n"
            "print('STRIPPED', 'zfits_plot' in out['s'],\n"
            "      'ORIG_KEPT', 'zfits_plot' in rec)\n"
            "keep = ps._rebuild_plot_curves({'k': rec})\n"
            "print('KEEP', keep, rec['zfits_plot']['V-K1-ZARC'][0][0])\n"
            "n = ps._rebuild_plot_curves(out)\n"
            "zp = out['s'].get('zfits_plot') or {}\n"
            "print('REBUILT', n, sorted(zp))\n"
            "for m in sorted(zp):\n"
            "    a, b = zp[m]\n"
            "    print('SHAPE', m, len(a), len(b),\n"
            "          bool(np.all(np.isfinite(a)) and np.all(np.isfinite(b))))\n"
            "pv = np.array([params[k] for k in\n"
            "               fe.MODELS['V-K1-ZARC']['param_names']], float)\n"
            "zm2 = fe.MODELS['V-K1-ZARC']['z'](2 * np.pi * fplot, pv)\n"
            "e = np.max(np.abs(np.asarray(zp['V-K1-ZARC'][0]) - zm2.real)\n"
            "           / np.maximum(np.abs(zm2.real), 1e-12))\n"
            "print('ERR_OK', bool(e < 2e-5), round(float(e), 8))\n"
        ))
        c.check(rc == 0, 'curve rebuild snippet runs', err[-500:])
        c.check('STRIPPED False ORIG_KEPT True' in out,
                '_strip_plot_curves copies and removes only from copy', out)
        c.check('KEEP 0 1.0' in out,
                'existing zfits_plot is kept untouched on load', out)
        c.check('REBUILT 2' in out and 'BAYES_V_K1_W' in out
                and 'V-K1-ZARC' in out,
                'strip+rebuild restores both MODELS & fallback curves', out)
        c.check('SHAPE V-K1-ZARC 541 541 True' in out,
                'rebuilt model curve matches fplot length & is finite', out)
        c.check('SHAPE BAYES_V_K1_W 541 541 True' in out,
                'interpolated fallback curve matches fplot length', out)
        c.check('ERR_OK True' in out, 'rebuilt curve matches model evaluation', out)
    c.finish()


def test_corrupt_state_fallback_and_backup():
    c = Checker('corrupt_state_fallback')
    with TempHome('eis_t_prev_') as home:
        ws = home.workspace
        with open(os.path.join(ws, 'state.json'), 'w', encoding='utf-8') as fh:
            fh.write('{broken json')
        with open(os.path.join(ws, 'state.prev.json'), 'w', encoding='utf-8') as fh:
            json.dump(_mk_state(), fh, ensure_ascii=False)
        rc, out, err = _run_import(home, (
            "print('COUNTS', len(server.STATE['spectra']), "
            "len(server.STATE['results']))\n"
            "r = server.STATE['results'].get('s1', {})\n"
            "print('CURVE', r.get('zfits_plot', {}).get('V-K1-ZARC', [None])[0][:1],"
            " r.get('fplot', [])[:2])\n"
            "ok, e = server._save_state(); print('SAVE', ok, e)\n"
        ))
        c.check(rc == 0, 'corrupt+prev import runs', err[-500:])
        c.check('COUNTS 1 1' in out, 'fallback to state.prev.json restores data', out)
        c.check('[26.6547]' in out and '[1.12346, 2.23457]' in out,
                'old full-precision curves slimmed in memory', out)
        c.check('SAVE True' in out, 'save after fallback ok', out + err[-300:])
        corrupts = [x for x in os.listdir(ws) if x.startswith('state.corrupt-')]
        c.check(len(corrupts) == 1, 'corrupt file preserved under new name',
                os.listdir(ws))
        with open(os.path.join(ws, 'state.json'), encoding='utf-8') as fh:
            saved_text = fh.read()
        saved = json.loads(saved_text)
        c.check(saved.get('schema') == 4, 'saved state has schema marker',
                saved.get('schema'))
        idx = saved['results']['s1']
        c.check('_ref' in idx and 'zfits_plot' not in idx,
                'saved state stores result index (no derived plot curves)',
                sorted(idx.keys()))
        c.check(len(saved_text) < 2000, 'saved state is slim (index only)',
                len(saved_text))
        # task 3：完整载荷在 workspace/results/<hash>.json，内容哈希可校验
        blob = os.path.join(ws, 'results', idx['_ref'] + '.json')
        c.check(os.path.exists(blob), 'result payload blob exists', blob)
        if os.path.exists(blob):
            with open(blob, encoding='utf-8') as fh:
                body = json.load(fh)
            c.check(body.get('id') == 's1' and 'fits' in body
                    and 'zfits_plot' not in body,
                    'blob holds full result payload without zfits_plot',
                    sorted(body.keys())[:12])
        c.check(os.path.exists(os.path.join(ws, 'state.prev.json')),
                'prev backup exists after save')
        # 第二次保存也成功
        rc, out, err = _run_import(
            home, "ok, e = server._save_state(); print('SAVE2', ok)\n")
        c.check('SAVE2 True' in out, 'second save ok', out + err[-200:])
        # task 3 回读：清空内存后重新加载，结果应按索引从 blob 完整恢复
        rc, out, err = _run_import(
            home,
            "import panel_state as ps\n"
            "ps.STATE['results'].clear(); ps._load_state()\n"
            "r = ps.STATE['results'].get('s1') or {}\n"
            "print('RELOAD', len(ps.STATE['results']), 'fits' in r,\n"
            "      (r.get('fits') or [{}])[0].get('model'))\n")
        c.check('RELOAD 1 True V-K1-ZARC' in out,
                'index + blob restores full result on reload', out + err[-300:])
    c.finish()


def test_corrupt_state_without_backup():
    c = Checker('corrupt_state_no_backup')
    with TempHome('eis_t_nobak_') as home:
        ws = home.workspace
        with open(os.path.join(ws, 'state.json'), 'w', encoding='utf-8') as fh:
            fh.write('not json at all')
        rc, out, err = _run_import(
            home, "print('EMPTY', len(server.STATE['spectra']), "
                  "len(server.STATE['results']))\n")
        c.check(rc == 0 and 'EMPTY 0 0' in out,
                'corrupt without backup starts empty, no crash', out + err[-300:])
        corrupts = [x for x in os.listdir(ws) if x.startswith('state.corrupt-')]
        c.check(len(corrupts) == 1
                and not os.path.exists(os.path.join(ws, 'state.json')),
                'corrupt file renamed not overwritten', os.listdir(ws))
    c.finish()


def test_adopt_memo_cache():
    """旧结果 adopt 补算的内存缓存：同签名复用，拟合字段变化后重新计算。"""
    c = Checker('adopt_memo_cache')
    with TempHome('eis_t_adopt_') as home:
        rc, out, err = _run_import(home, (
            "from server import _adopt_of_memo, _ADOPT_MEMO\n"
            "rec = {'id': 's1', 'chosen': 'V-K1-ZARC',\n"
            "       'f': [1.0, 2.0, 5.0, 10.0], 'z': [10.0]*4, 'zi': [-1.0]*4,\n"
            "       'fits': [{'model': 'V-K1-ZARC', 'rwp_w': 5.0, 'params': {}},\n"
            "                {'model': 'V-K1-ZARC-W', 'rwp_w': 6.0, 'params': {}}],\n"
            "       'zfits': {'V-K1-ZARC': [[10.0]*4, [-1.0]*4],\n"
            "                 'V-K1-ZARC-W': [[10.0]*4, [-1.0]*4]}}\n"
            "a = _adopt_of_memo(rec); n1 = len(_ADOPT_MEMO)\n"
            "b = _adopt_of_memo(rec); same = a is b; n2 = len(_ADOPT_MEMO)\n"
            "rec2 = dict(rec); rec2['fits'] = [\n"
            "    {'model': 'V-K1-ZARC', 'rwp_w': 90.0, 'params': {}},\n"
            "    {'model': 'V-K1-ZARC-W', 'rwp_w': 6.0, 'params': {}}]\n"
            "_ = _adopt_of_memo(rec2); n3 = len(_ADOPT_MEMO)\n"
            "rec3 = dict(rec); rec3['fits'] = [\n"
            "    {'model': 'V-K1-ZARC', 'rwp_w': 5.0, 'params': {}},\n"
            "    {'model': 'V-K1-ZARC-W', 'rwp_w': 6.0,\n"
            "     'params': {'unconverged': True}}]\n"
            "_ = _adopt_of_memo(rec3); n4 = len(_ADOPT_MEMO)\n"
            "print('MEMO', n1, same, n2 == n1, 'new_after_rwp', n3 == n1 + 1,\n"
            "      'new_after_unconv', n4 == n1 + 2)\n"
        ))
    c.check(rc == 0, 'adopt memo import runs', err[-400:])
    c.check('MEMO 1 True True new_after_rwp True new_after_unconv True' in out,
            'adopt memo caches by signature and invalidates on fit change', out)
    c.finish()


def test_launcher_detects_panel_and_drift():
    c = Checker('launcher_single_instance')
    with TempHome('eis_t_launch_') as home, ServerProc(home) as srv:
        other_port = free_port()
        closed_port = free_port()

        class Foreign(BaseHTTPRequestHandler):
            def do_GET(self):
                body = b'{"ok": true, "hello": "not-panel"}'
                self.send_response(200)
                self.send_header('Content-Type', 'application/json')
                self.send_header('Content-Length', str(len(body)))
                self.end_headers()
                self.wfile.write(body)

            def log_message(self, *a):
                pass

        other = HTTPServer(('127.0.0.1', other_port), Foreign)
        threading.Thread(target=other.serve_forever, daemon=True).start()
        try:
            ensure_app_path()
            import launcher
            c.check(launcher._serving(srv.port) is True,
                    'launcher _serving true for real panel')
            c.check(launcher._serving(other_port) is False,
                    'launcher _serving false for foreign 200 service')
            c.check(launcher._serving(closed_port) is False,
                    'launcher _serving false for closed port')
            start = max(1, srv.port - 2)
            got = launcher._running_panel_port(start, span=10)
            c.check(got == srv.port,
                    '_running_panel_port finds drifted panel port', got)
            past = srv.port + 1 if srv.port + 1 <= 65535 else 1
            c.check(launcher._running_panel_port(past, span=3) is None,
                    '_running_panel_port ignores ports without panel')
        finally:
            other.shutdown()
    c.finish()


def test_rule_version_and_build_id():
    """task 2a：规则版本/阈值指纹、build id 兜底与 result_meta 携带。"""
    c = Checker('rule_build_provenance')
    with TempHome('eis_t_rule_') as home:
        rc, out, err = _run_import(home, (
            "import fit_core, fit_decide, fit_route, build_info\n"
            "rp = fit_decide.rule_fingerprint()\n"
            "print('RULE', rp.get('decide_version'),\n"
            "      len(str(rp.get('thresholds_sha1') or '')),\n"
            "      rp.get('route_policy'))\n"
            "a = rp.get('thresholds_sha1')\n"
            "fit_route.K_MULT = 9.9; fit_decide._RULE_FP = None\n"
            "b = fit_decide.rule_fingerprint().get('thresholds_sha1')\n"
            "print('FP_CHANGES', bool(a) and a != b)\n"
            "print('BUILD', fit_core.build_id() == build_info.BUILD_ID,\n"
            "      fit_core.build_id() != 'unknown',\n"
            "      fit_core.source_commit() != 'unknown')\n"
            "meta = fit_core._result_meta('V-K1-ZARC',\n"
            "                             fit_core.MODELS['V-K1-ZARC'])\n"
            "print('META', meta.get('build_id') == build_info.BUILD_ID,\n"
            "      sorted(meta.get('rule') or {}) ==\n"
            "      ['decide_version', 'route_policy', 'thresholds_sha1'],\n"
            "      meta.get('source_commit') != 'unknown',\n"
            "      str(meta.get('universe_id') or '').startswith('univ_v0:'))\n"
        ))
    c.check(rc == 0, 'rule/build snippet runs', err[-500:])
    c.check('RULE p9_decide_v1 12 p9_v1' in out,
            'rule fingerprint carries version, 12-hex hash, route policy', out)
    c.check('FP_CHANGES True' in out,
            'threshold change changes fingerprint', out)
    c.check('BUILD True True True' in out,
            'build id + source_commit fallback non-empty', out)
    c.check('META True True True True' in out,
            'result_meta carries build id + rule block + source_commit + universe',
            out)
    c.finish()


def test_fit_engine_split_reexports():
    """P1-3 拆分回归：fit_engine 兼容入口保留名字，四模块共享同一 MODELS。"""
    c = Checker('fit_engine_split')
    ensure_app_path()
    import fit_engine as fe
    import fit_models
    import fit_core
    import fit_decide
    import fit_pipeline
    needed = [
        'MODELS', 'MODEL_NAMES', 'MODEL_DESC', 'ALIAS', 'FAMILY_MODELS',
        'FAMILY_LABELS', 'FAMILY_VISIBLE', 'expand_models', 'n_free_params',
        'fit_one', 'fit_spectrum', 'decide', 'adopt_gate', 'adopt_note',
        'detect_spectrum_family', 'least_squares', 'differential_evolution',
        '_k_of', '_diff_label', '_lookahead_stop', '_band_resid',
        '_weights_for_z', '_result_meta', '_apply_mask', '_CAND_META',
    ]
    missing = [n for n in needed if not hasattr(fe, n)]
    c.check(not missing, 'fit_engine re-exports all sampled old names', missing)
    # task 4（LS-only 构建）：贝叶斯 / bmdrt 全自动入口不再导出
    gone = [n for n in ('fit_spectrum_bayes', 'fit_spectrum_bmdrt_auto',
                        '_bayes_na', '_bayes_voigt', '_bayes_topo')
            if hasattr(fe, n)]
    c.check(not gone, 'bayes/bmdrt entry points removed from LS-only build',
            gone)
    c.check(fe.MODELS is fit_models.MODELS is fit_core.MODELS
            is fit_decide.MODELS is fit_pipeline.MODELS,
            'all split modules share the same MODELS dict')
    c.check(fe.fit_one is fit_core.fit_one
            and fe.fit_spectrum is fit_pipeline.fit_spectrum
            and fe.decide is fit_decide.decide
            and fe.least_squares is fit_models.least_squares,
            'key functions are the exact objects from split modules')
    c.check(fe._k_of('V-K2-ZARC') == 2 and fe._diff_label('Winf') == 'W 半无限',
            'moved helpers behave as before',
            (fe._k_of('V-K2-ZARC'), fe._diff_label('Winf')))
    c.finish()
