# -*- coding: utf-8 -*-
"""派生结果缓存（panel_cache）：LRU 上限、出图缓存键/命中、写状态失效、DRT/KK 缓存。

全部在临时 BMDRT_FIT_HOME 的子进程里验证，不碰真实 data/。
"""
from __future__ import annotations

import subprocess
import sys
from pathlib import Path

_HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(_HERE))
from _common import PY, ROOT, Checker, TempHome, ensure_app_path  # noqa: E402


def _run(home, snippet):
    code = ("import sys; sys.path[:0] = [%r, %r]; "
            % (str(ROOT / 'app' / 'panel'), str(ROOT / 'app'))) + snippet
    r = subprocess.run([str(PY), '-c', code], env=home.env(),
                       capture_output=True, text=True, encoding='utf-8',
                       errors='replace', timeout=120)
    return r.returncode, r.stdout, r.stderr


def test_lru_cache_unit():
    c = Checker('lru_cache')
    ensure_app_path()
    from panel_cache import LRUCache
    c1 = LRUCache('t', max_items=2, max_bytes=1000)
    c1.set('a', b'1', nbytes=10)
    c1.set('b', b'2', nbytes=10)
    c1.get('a')                       # a 变为最近使用
    c1.set('c', b'3', nbytes=10)      # 淘汰最久未用的 b
    c.check(c1.get('b') is None and c1.get('a') == b'1'
            and c1.get('c') == b'3', 'LRU evicts least recently used', c1.stats())
    c.check(c1.stats()['bytes'] == 20, 'byte accounting after eviction',
            c1.stats())
    c2 = LRUCache('t2', max_items=10, max_bytes=25)
    c2.set('x', b'0' * 20, nbytes=20)
    c2.set('y', b'0' * 10, nbytes=10)  # 超字节上限 → 淘汰 x
    c.check(c2.get('x') is None and c2.get('y') is not None,
            'byte cap evicts oldest entries', c2.stats())
    big = LRUCache('big', max_items=10, max_bytes=5)
    c.check(big.set('z', b'123456', nbytes=6) is False and len(big) == 0,
            'oversized value is not cached')
    c2.clear()
    c.check(len(c2) == 0 and c2.stats()['bytes'] == 0, 'clear resets cache')
    c.finish()


def test_plot_cache_and_invalidation():
    c = Checker('plot_cache')
    with TempHome('eis_t_cache_plot_') as home:
        rc, out, err = _run(home, r'''
import json
import panel_routes as pr
import panel_cache
from panel_state import _bump_data_rev

calls = {'n': 0}

def fake(kind, ids, opts, meta):
    calls['n'] += 1
    meta.update(rect=[0, 0, 1, 1, 1, 1], legrect=None,
                labels=['L%d' % calls['n']])
    if kind == 'empty':
        return None
    return b'PNG:' + kind.encode() + b':' + str(calls['n']).encode()

pr._make_plot = fake

class H:
    def _json(self, obj, code=200, extra=None):
        return ('json', code, obj)
    def _send(self, data, ctype='application/json', code=200, extra=None):
        return ('send', code, data, ctype, extra)

h = H()

def call(q):
    return pr._api_plot(h, None, {k: [v] for k, v in q.items()}, None)

r1 = call({'kind': 'compare', 'ids': 'a|b', 't': '1'})
r2 = call({'kind': 'compare', 'ids': 'a|b', 't': '2'})
print('PLOT1', r1 == r2, calls['n'], r1[2])
r3 = call({'kind': 'compare', 'ids': 'a|b', 'style': '{"legfs":12}'})
print('PLOT2', calls['n'])
r4 = call({'kind': 'compare', 'ids': 'a'})
print('PLOT3', calls['n'])
r5 = call({'kind': 'bode', 'ids': 'a|b'})
print('PLOT4', calls['n'])
r6 = call({'kind': 'compare', 'ids': 'a|b', 'labels': '1'})
print('LABELS', r6[0], r6[2], 'calls', calls['n'])
r7 = call({'kind': 'empty', 'ids': 'a'})
r8 = call({'kind': 'empty', 'ids': 'a'})
print('EMPTY', r7[0], r7[1], 'calls', calls['n'])
st = panel_cache.PLOT_CACHE.stats()
print('STAT', st['hits'], st['misses'], st['items'])
_bump_data_rev()
r9 = call({'kind': 'compare', 'ids': 'a|b'})
print('BUMP', calls['n'], r9[2])
''')
    c.check(rc == 0, 'plot cache snippet runs', err[-500:])
    c.check('PLOT1 True 1' in out,
            'identical plot request hits cache despite t=Date.now()', out)
    c.check('PLOT2 2' in out, 'changed opts miss cache', out)
    c.check('PLOT3 3' in out, 'changed ids miss cache', out)
    c.check('PLOT4 4' in out, 'changed kind miss cache', out)
    c.check("LABELS json {'ok': True, 'labels': ['L1']} calls 4" in out,
            'labels=1 reuses cached plot meta without recomputing', out)
    c.check("EMPTY json 404 calls 6" in out,
            'empty plots are not cached', out)
    c.check('BUMP 7' in out, 'data revision clears plot cache', out)
    c.finish()


def test_drt_and_kk_cache():
    c = Checker('drt_kk_cache')
    with TempHome('eis_t_cache_calc_') as home:
        rc, out, err = _run(home, r'''
import numpy as np
import panel_routes as pr
import drt_gaussian as dg
import ls_kk
import panel_meta as pm
from panel_state import STATE, _bump_data_rev

STATE['results']['r1'] = {
    'id': 'r1', 'name': 'x.csv', 'f': [1.0, 2.0, 5.0, 10.0],
    'z': [1.0, 1.0, 1.0, 1.0], 'zi': [-1.0, -1.0, -1.0, -1.0]}
calls = {'p': 0, 'q': 0}

def fake_peaks(f, z, **kw):
    calls['p'] += 1
    return {'peaks': [{'index': 1, 'tau': 0.1}], 'rp': 1.0}

def fake_persist(f, z, **kw):
    calls['q'] += 1
    return {'peaks': [{'index': 1}], 'n_ok': 1}

dg.analyze_peaks = fake_peaks
dg.drt_persistence = fake_persist

class H:
    def _json(self, obj, code=200, extra=None):
        return ('json', code, obj)

h = H()

def get_peaks(q):
    return pr._api_drtpeaks(h, None, {k: [v] for k, v in q.items()}, None)

def get_persist(q):
    return pr._api_drtpersist(h, None, {k: [v] for k, v in q.items()}, None)

a = get_peaks({'ids': 'r1'})
b = get_peaks({'ids': 'r1'})
print('PEAKS_HIT', calls['p'], a[2]['rows'] == b[2]['rows'])
get_peaks({'ids': 'r1', 'drtshape': '0.6'})
print('PEAKS_PARAM', calls['p'])
p1 = get_persist({'ids': 'r1', 'nmc': '3', 'noise': 'manual', 'rel': '0.002'})
p2 = get_persist({'ids': 'r1', 'nmc': '3', 'noise': 'manual', 'rel': '0.002'})
row1, row2 = p1[2]['rows'][0], p2[2]['rows'][0]
print('PERSIST_HIT', calls['q'], row1['n_ok'] == row2['n_ok'],
      row2['elapsed_s'], 'elapsed1_ge0', row1['elapsed_s'] >= 0)
get_persist({'ids': 'r1', 'nmc': '4', 'noise': 'manual', 'rel': '0.002'})
print('PERSIST_PARAM', calls['q'])
_bump_data_rev()
get_peaks({'ids': 'r1'})
print('PEAKS_BUMP', calls['p'])

rec = {'id': 's1', 'f': [1.0, 2.0, 5.0, 10.0],
       'zre': [1.0, 1.0, 1.0, 1.0], 'zim': [-1.0, -1.0, -1.0, -1.0],
       'mask': []}
k = {'n': 0}

def fake_lin(f, z):
    k['n'] += 1
    n = len(f)
    return {'res_re': np.zeros(n), 'res_im': np.zeros(n),
            'Z_fit': np.ones(n) + 0j, 'M': 3, 'mu': 1e-3,
            'M_scanned': 5, 'L_fit': 0.0, 'rms_band': {}, 'band_f': {}}

ls_kk.lin_kk = fake_lin
k1 = pm._kk_analyze(rec)
k2 = pm._kk_analyze(rec)
print('KK_HIT', k['n'], k1 is k2, k1['M'], len(k1['suggested']))
_bump_data_rev()
pm._kk_analyze(rec)
print('KK_BUMP', k['n'])
''')
    c.check(rc == 0, 'drt/kk cache snippet runs', err[-600:])
    c.check('PEAKS_HIT 1 True' in out,
            'drtpeaks repeat uses cached row', out)
    c.check('PEAKS_PARAM 2' in out, 'drtpeaks different param recomputes', out)
    c.check('PERSIST_HIT 1 True 0.0 elapsed1_ge0 True' in out,
            'drtpersist repeat uses cache and reports elapsed_s=0.0', out)
    c.check('PERSIST_PARAM 2' in out,
            'drtpersist different nmc recomputes', out)
    c.check('PEAKS_BUMP 3' in out, 'data revision invalidates DRT cache', out)
    c.check('KK_HIT 1 True 3 0' in out,
            '_kk_analyze caches by (sid, data_rev) and returns same result', out)
    c.check('KK_BUMP 2' in out, 'data revision invalidates KK cache', out)
    c.finish()
