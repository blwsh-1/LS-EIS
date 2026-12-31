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


def test_fit_disk_cache_default_and_eviction():
    """task 5：磁盘拟合缓存默认开启（<home>/cache）、跨进程命中、损坏自愈、
    容量淘汰、以及 BMDRT_FIT_CACHE_DIR 关闭开关。"""
    c = Checker('fit_disk_cache')
    base = ("import sys, os; sys.path[:0] = [%r, %r]\n"
            % (str(ROOT / 'app' / 'panel'), str(ROOT / 'app')))
    fit_snip = base + r'''
import numpy as np
import fit_cache as fc
f = np.logspace(-1, 4, 41)
w = 2 * np.pi * f
z = 10.0 + 80.0 / (1 + 1j * w * 0.02)
out = fc.fit_one_cached(w, z, 'V-K1-ZARC', n_starts=2, seed=101)
dd = fc.disk_dir()
meta = (out.get('result_meta') or {}).get('cache') or {}
print('SOURCE', out.get('cache_source'), out.get('cache_hit'),
      meta.get('source'), meta.get('hit'),
      meta.get('key') == out.get('cache_key'), len(out.get('cache_key') or ''))
print('DIR', str(dd))
print('FILES', len(list(dd.glob('*.pkl'))) if dd and dd.is_dir() else -1)
print('KEY', out.get('cache_key'))
'''
    with TempHome('eis_t_fitdisk_') as home:
        env = home.env()
        env.pop('BMDRT_FIT_CACHE_DIR', None)         # 不显式设置 → 默认开启

        def run(snippet, extra=None, e0=None):
            e = dict(e0 if e0 is not None else env)
            if extra:
                e.update({k: str(v) for k, v in extra.items()})
            r = subprocess.run([str(PY), '-c', snippet], env=e,
                               capture_output=True, text=True,
                               encoding='utf-8', errors='replace', timeout=120)
            return r.returncode, r.stdout, r.stderr

        # 1) 首次运行：真实拟合，写入 <home>/cache
        rc, out, err = run(fit_snip)
        c.check(rc == 0, 'default disk cache fit runs', err[-500:])
        c.check('SOURCE fit False fit False True 40' in out,
                'first call fits and records cache metadata', out)
        c.check('DIR ' + str(Path(home.path) / 'cache') in out,
                'default disk dir is <BMDRT_FIT_HOME>/cache', out)
        c.check('FILES 1' in out, 'one payload written to disk cache', out)
        key = ''
        for ln in out.splitlines():
            if ln.startswith('KEY '):
                key = ln.split(' ', 1)[1].strip()
        c.check(len(key) == 40, 'cache key is sha1 hex', key)

        # 2) 损坏的缓存文件：读取失败即删除并重新拟合（不炸、不复用坏档）
        cache_files = list((Path(home.path) / 'cache').glob('*.pkl'))
        c.check(len(cache_files) == 1, 'cache dir holds one pkl', cache_files)
        if cache_files:
            cache_files[0].write_bytes(b'not a pickle')
        rc, out, err = run(fit_snip)
        c.check(rc == 0, 'corrupt disk entry does not crash', err[-500:])
        c.check('SOURCE fit False fit False True 40' in out,
                'corrupt entry falls back to real fit', out)
        c.check('FILES 1' in out, 'recomputed payload rewritten to disk', out)
        c.check(('KEY ' + key) in out, 'same inputs give same cache key', out)

        # 3) 新进程：内存为空但盘上有 → disk 命中，且结果与首次一致
        rc, out, err = run(fit_snip)
        c.check(rc == 0, 'second process runs', err[-500:])
        c.check('SOURCE disk True disk True True 40' in out,
                'second process hits disk cache and marks source=disk', out)
        c.check(('KEY ' + key) in out, 'disk hit uses same key', out)

        # 4) 关闭开关：BMDRT_FIT_CACHE_DIR='' → 不读不写磁盘
        rc, out, err = run(fit_snip, extra={'BMDRT_FIT_CACHE_DIR': ''})
        c.check(rc == 0, 'disabled disk cache runs', err[-500:])
        c.check('SOURCE fit False fit False True 40' in out,
                'empty BMDRT_FIT_CACHE_DIR disables disk reuse', out)
        c.check('FILES -1' in out and 'DIR None' in out,
                'disabled disk dir is None', out)

        # 5) 容量淘汰：max files=2，写 3 条后 prune 删最旧的，保留最新
        evict_snip = base + r'''
import os
import fit_cache as fc
d = fc.disk_dir()
fc.reset(clear_disk=True)
keys = []
for i in range(3):
    k = ('%02d' % i) + ('a' * 38)
    fc.put(k, {'i': i})
    p = fc._disk_path(k)
    t = 1000000 + i * 10
    os.utime(p, (t, t))
    keys.append(k)
res = fc.prune_disk()
left = sorted(x.name for x in d.glob('*.pkl'))
print('EVICT', res['removed'], len(left))
print('KEEP', any(x.startswith('02') for x in left),
      any(x.startswith('00') for x in left))
print('ST', fc.disk_stats()['files'])
'''
        rc, out, err = run(evict_snip, extra={'BMDRT_FIT_CACHE_MAX_FILES': 2})
        c.check(rc == 0, 'eviction snippet runs', err[-500:])
        c.check('EVICT 2 1' in out, 'over-limit cache evicts oldest entries', out)
        c.check('KEEP True False' in out,
                'newest entry survives, oldest removed', out)
        c.check('ST 1' in out, 'disk_stats reports remaining count', out)
    c.finish()
