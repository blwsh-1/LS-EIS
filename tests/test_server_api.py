# -*- coding: utf-8 -*-
"""接口回归：在临时数据目录上起真实面板服务，覆盖主要读写端点。

覆盖：导入（CSV/4 点/坏条目）、畸形 body、拟合作业、结果/候选、11 种图（含 DRT 脏参数）、
自动/手动掩码、DRT 峰表与持久性、导出、点表编辑与重复频点合并、回收站/清空/恢复、
会话快照保存与 replace 载入。

不触碰真实 data/：全程使用临时 BMDRT_FIT_HOME 与随机端口。
"""
from __future__ import annotations

import base64
import json
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from _common import Checker, ServerProc, TempHome


def test_server_api():
    import numpy as np

    with TempHome('eis_srv_api_') as home, ServerProc(home) as srv:
        c = Checker('server_api')
        req = srv.req
        reqj = srv.reqj

        ck, jj, _ = reqj('GET', '/api/health')
        c.check(ck == 200 and jj.get('ok') and 'paths' in jj, 'health')

        # 合成谱：负虚部，zim_sign=1 时原样保留
        f = np.logspace(-1, 4, 31)
        w = 2 * np.pi * f
        z = 10.0 + 80.0 / (1 + 1j * w * 0.01)
        csv1 = 'f,Zre,Zim\n' + '\n'.join(
            f'{a:.6g},{b:.6g},{d_:.6g}' for a, b, d_ in zip(f, z.real, z.imag))
        csv4 = 'f,Zre,Zim\n' + '\n'.join(
            f'{a:.6g},{b:.6g},{d_:.6g}'
            for a, b, d_ in zip(f[:4], z[:4].real, z[:4].imag))
        imp = {'files': [
            {'name': 's1.csv', 'b64': base64.b64encode(csv1.encode()).decode(),
             'zim_sign': 1},
            {'name': 's4.csv', 'b64': base64.b64encode(csv4.encode()).decode(),
             'zim_sign': 1},
            {'name': 'bad.csv', 'b64': base64.b64encode(b'x').decode()},
            {'name': 's2.csv',
             'b64': base64.b64encode(csv1.replace('s1', 's2').encode()).decode(),
             'zim_sign': 1},
        ]}
        ck, jj, _ = reqj('POST', '/api/import', imp)
        c.check(ck == 200 and jj.get('ok') and len(jj.get('items', [])) == 4,
                'import shape')
        items = jj.get('items', [])
        c.check(items and items[0].get('ok') and items[0].get('n') == 31,
                'import 31pt ok')
        c.check(len(items) > 1 and items[1].get('ok') and items[1].get('n') == 4,
                '4-point CSV ok')
        c.check(len(items) > 2 and not items[2].get('ok'),
                'bad upload rejected item')
        sid = items[0]['id']

        # 畸形 body 类型校验
        ck, jj, _ = reqj('POST', '/api/import', {'files': 'no'})
        c.check(ck == 400, 'import files non-list 400')
        ck, jj, _ = reqj('POST', '/api/import', [1, 2])
        c.check(ck == 400, 'import body list 400')
        ck, jj, _ = reqj('POST', '/api/import', {'files': [123]})
        c.check(ck == 200 and jj['items'][0].get('ok') is False,
                'import item non-dict handled')
        for path, body, want in [
            ('/api/derive', {'id': {}}, 400),
            ('/api/derive', {'id': 'nope', 'mask': [0]}, 404),
            ('/api/mask', {'id': {}, 'mask': []}, 400),
            ('/api/mask', {'id': sid, 'mode': 'auto'}, 400),   # 尚无结果
            ('/api/set_condition', {'id': [], 'condition': 'OER'}, 400),
            ('/api/restore', {'id': {}}, 400),
            ('/api/fit', {'ids': [{}], 'models': ['V']}, 400),
            ('/api/fit', {'ids': ['x'], 'models': [[1]]}, 400),
            ('/api/fit', {'ids': ['x'], 'models': [None]}, 400),
            ('/api/fit', {'ids': 'x', 'models': ['V']}, 400),
            # LS-only 构建（task 4）：贝叶斯 / bmdrt 引擎明确 400
            ('/api/fit', {'ids': [sid], 'models': ['V'], 'engine': 'bayes'}, 400),
            ('/api/fit', {'ids': [sid], 'models': ['V'], 'engine': 'bmdrt_auto'}, 400),
        ]:
            ck, jj, _ = reqj('POST', path, body)
            c.check(ck == want,
                    f'{path} {str(body)[:40]} -> {ck} (want {want})')

        # job cancel 缺 id 不崩
        ck, jj, _ = reqj('POST', '/api/job/cancel', {})
        c.check(ck == 404 and not jj.get('ok'),
                'job/cancel missing id 404 no crash')
        ck, jj, _ = reqj('POST', '/api/job/cancel?id=abc')
        c.check(ck == 404, 'job/cancel query id 404')

        # 会话快照畸形输入
        snap_bad = {'format': 'eis-session', 'spectra': {'s': {
            'id': 's', 'name': 'x', 'f': [1, 2, 3, 4],
            'zre': [10**400] * 4, 'zim': [0.1] * 4}}, 'results': {}}
        ck, jj, _ = reqj('POST', '/api/session/load',
                         {'content': json.dumps(snap_bad)})
        c.check(ck == 400 and not jj.get('ok')
                and '校验失败' in (jj.get('error') or ''),
                'session load huge int 400', (ck, str(jj)[:120]))
        snap_bad2 = {'format': 'eis-session', 'spectra': [], 'results': {}}
        ck, jj, _ = reqj('POST', '/api/session/load',
                         {'content': json.dumps(snap_bad2)})
        c.check(ck == 400, 'session load spectra list 400')
        ck, jj, _ = reqj('POST', '/api/session/load', {'name': '../evil.json'})
        c.check(ck == 400, 'session load bad name 400')

        # 拟合一条谱并轮询到结束
        ck, jj, _ = reqj('POST', '/api/fit',
                         {'ids': [sid], 'models': ['V-K1-ZARC'], 'n_starts': 2})
        c.check(ck == 202 and jj.get('id'), 'fit accepted')
        jid = jj.get('id')
        job = None
        for _ in range(300):
            ck, jj, _ = reqj('GET', f'/api/job?id={jid}')
            job = jj.get('job')
            if job and job.get('state') in ('done', 'error', 'cancelled'):
                break
            time.sleep(0.2)
        c.check(job and job.get('state') == 'done',
                'fit done', (job and job.get('state'),
                             job and job.get('errors')))
        ck, jj, _ = reqj('GET', '/api/results')
        c.check(ck == 200 and len(jj.get('results', [])) == 1,
                'results contains 1')
        res0 = (jj.get('results') or [{}])[0]
        prov = res0.get('provenance') or {}
        c.check(prov.get('engine') == 'ls'
                and bool((prov.get('software') or {}).get('source_commit'))
                and bool((prov.get('software') or {}).get('build'))
                and prov.get('software', {}).get('build') != 'unknown'
                and (prov.get('rules') or {}).get('decide_version')
                and len(str((prov.get('rules') or {}).get('thresholds_sha1') or '')) == 12
                and prov.get('data_hash')
                and isinstance(prov.get('models'), list) and prov['models'],
                'result carries provenance (software/rules/data/models)', prov)
        ck, jj, _ = reqj('GET', f'/api/candidates?id={sid}')
        c.check(ck == 200 and jj.get('ok'), 'candidates ok')
        cr0 = (jj.get('rows') or [{}])[0]
        c.check(all(k in cr0 for k in ('cond', 'frac_best', 'ident_bad',
                                       'corr_pairs', 'diag')),
                'candidate row exposes diag summary fields',
                sorted(cr0.keys()))
        # task 7：窗口证据 + 归因诊断随结果落盘（yashu 合成谱峰在窗内 → False）
        we0 = res0.get('window_evidence')
        c.check(isinstance(we0, dict) and 'criterion' in we0
                and we0.get('n') == 31 and we0.get('source') == 'band',
                'result carries window_evidence from data', we0)
        c.check(isinstance(res0.get('diagnostics'), dict)
                and 'window_insufficient' in res0['diagnostics'],
                'result carries diagnostics flags',
                sorted((res0.get('diagnostics') or {}).keys())[:6])

        # task 7：结构化实验条件 /api/set_meta
        ck, jj, _ = reqj('POST', '/api/set_meta',
                         {'id': sid, 'meta': {'electrode': 'MoO3',
                                              'temperature_C': '25',
                                              'test_order': 1}})
        c.check(ck == 200 and jj.get('ok')
                and jj['meta'].get('electrode') == 'MoO3'
                and jj['meta'].get('temperature_C') == 25.0
                and jj['meta_src'].get('temperature_C') == 'user'
                and jj['meta_src'].get('potential_V') in ('inferred', 'missing'),
                'set_meta stores values + user source', jj)
        ck, jj, _ = reqj('POST', '/api/set_meta',
                         {'id': sid, 'meta': {'bogus': 1}})
        c.check(ck == 400, 'set_meta rejects unknown field')
        ck, jj, _ = reqj('POST', '/api/set_meta', {'id': sid, 'meta': 'x'})
        c.check(ck == 400, 'set_meta rejects non-dict')
        ck, jj, _ = reqj('POST', '/api/set_meta',
                         {'id': sid, 'meta': {'temperature_C': 'hot'}})
        c.check(ck == 400, 'set_meta rejects non-numeric temperature')
        ck, jj, _ = reqj('POST', '/api/set_meta',
                         {'id': sid, 'meta': {'electrode': None}})
        c.check(ck == 200 and jj['meta'].get('electrode') is None
                and jj['meta_src'].get('electrode') == 'missing',
                'set_meta clears value and marks missing', jj)
        ck, jj, _ = reqj('GET', '/api/spectra')
        s0 = next((x for x in (jj.get('spectra') or [])
                   if x.get('id') == sid), {})
        c.check((s0.get('meta') or {}).get('temperature_C') == 25.0
                and (s0.get('meta_src') or {}).get('temperature_C') == 'user',
                'spectra list exposes meta/meta_src', s0.get('meta'))

        # 出图（含 DRT 脏参数净化）
        for qs in [
            f'kind=compare&ids={sid}',
            f'kind=bode&ids={sid}',
            f'kind=resid&ids={sid}',
            f'kind=circuit&ids={sid}',
            f'kind=rpol&ids={sid}',
            f'kind=rct&ids={sid}',
            f'kind=drt&ids={sid}&drtcvk=0&drtlmode=cv1se&drtlambda=-2'
            f'&drtshape=0.5&drtfastdec=nan',
            f'kind=drt&ids={sid}&drtshape=-1',
            f'kind=drt&ids={sid}&drtgrid=bogus',
            f'kind=kk&ids={sid}',
            f'kind=candall&ids={sid}',
        ]:
            ck, data, hdr = req('GET', '/api/plot?' + qs)
            c.check(ck == 200 and hdr.get('Content-Type', '').startswith('image/png'),
                    f'plot {qs[:56]}', (ck, hdr.get('Content-Type')))

        # 手动掩码 → 结果标 stale；auto / kk 检测
        ck, jj, _ = reqj('POST', '/api/mask', {'id': sid, 'mask': [0]})
        c.check(ck == 200 and jj.get('mask') == [0], 'mask manual ok')
        ck, jj, _ = reqj('GET', '/api/results')
        c.check(ck == 200
                and '坏点' in (jj['results'][0].get('stale') or ''),
                'mask marks result stale')
        ck, jj, _ = reqj('POST', '/api/mask', {'id': sid, 'mode': 'auto'})
        c.check(ck == 200 and isinstance(jj.get('suggested'), list),
                'mask auto ok')
        ck, jj, _ = reqj('POST', '/api/mask', {'id': sid, 'mode': 'kk'})
        c.check(ck == 200 and isinstance(jj.get('suggested'), list),
                'mask kk ok')

        # DRT 峰表 / 持久性（脏参数）
        ck, jj, _ = reqj('GET', f'/api/drtpeaks?ids={sid}'
                                f'&drtcvk=0&drtlambda=nan&drtshape=-2')
        rows = jj.get('rows') or []
        c.check(ck == 200 and rows and 'error' not in rows[0],
                'drtpeaks sanitize', rows[0].get('error') if rows else None)
        ck, jj, _ = reqj('GET', f'/api/drtpersist?ids={sid}&nmc=3&drtcvk=0'
                                f'&noise=manual&rel=inf')
        rows = jj.get('rows') or []
        c.check(ck == 200 and rows and 'error' not in rows[0],
                'drtpersist inf rel falls back')
        ck, jj, _ = reqj('GET', f'/api/drtpersist?ids={sid}&nmc=3&drtcvk=1'
                                f'&noise=manual&rel=0.002')
        rows = jj.get('rows') or []
        r0 = rows[0] if rows else {}
        c.check(ck == 200 and 'error' not in r0
                and r0.get('noise_model') == 'manual'
                and abs((r0.get('noise_rel') or 0) - 0.002) < 1e-9,
                'drtpersist manual rel ok', str(r0)[:120])

        # 导出
        ck, data, hdr = req('GET', '/api/export?ids=all'
                                   '&what=summary,params,nyquist,drt,peaks,rpol'
                                   '&fmt=xlsx&drtcvk=0&drtlambda=nan')
        c.check(ck == 200 and 'spreadsheetml' in hdr.get('Content-Type', ''),
                f'export xlsx dirty params -> {ck}')
        ck, data, hdr = req('GET', '/api/export?ids=no_such&what=summary')
        c.check(ck == 404, 'export unknown ids 404')

        # 点表编辑：重复频点合并；合并后不足 4 点拒绝
        body = {'id': sid, 'name': 's1.csv', 'f': [1, 10, 100, 100, 1000],
                'zre': [1, 1, 1, 3, 1], 'zim': [0, 0, 0, 0, 0]}
        ck, jj, _ = reqj('POST', '/api/set_points', body)
        c.check(ck == 200 and jj.get('ok')
                and jj.get('merged_duplicates') == 1 and jj.get('n') == 4,
                'set_points merge dup', (ck, str(jj)[:90]))
        ck, jj, _ = reqj('POST', '/api/set_points',
                         {'id': sid, 'new': True, 'name': 'tiny.csv',
                          'f': [1, 2, 2, 3], 'zre': [1, 1, 1, 1],
                          'zim': [0, 0, 0, 0]})
        c.check(ck == 400, 'set_points merge to <4 400')

        # 删除/回收站/恢复/清空
        ck, jj, _ = reqj('POST', '/api/remove', {'id': 'nonexistent'})
        c.check(ck == 404, 'remove missing 404')
        ck, jj, _ = reqj('POST', '/api/remove', {'id': sid})
        c.check(ck == 200 and jj.get('ok'), 'remove ok')
        ck, jj, _ = reqj('GET', '/api/trash')
        c.check(ck == 200 and len(jj.get('rows', [])) >= 1, 'trash list')
        ck, jj, _ = reqj('POST', '/api/restore', {})
        c.check(ck == 200 and jj.get('ok'), 'restore last ok')
        ck, jj, _ = reqj('POST', '/api/clear', {})
        c.check(ck == 200 and jj.get('ok'), 'clear ok')
        ck, jj, _ = reqj('GET', '/api/spectra')
        c.check(ck == 200 and len(jj.get('spectra', [])) == 0,
                'spectra empty after clear')
        ck, jj, _ = reqj('POST', '/api/restore', {'all': True})
        c.check(ck == 200 and jj.get('ok'), 'restore all ok')

        # 会话快照保存/列表/replace 载入
        ck, jj, _ = reqj('POST', '/api/session/save', {'name': '测试 保存/<x>'})
        c.check(ck == 200 and jj.get('ok'), 'session save ok')
        ck, jj, _ = reqj('GET', '/api/session/list')
        files = jj.get('files', [])
        c.check(ck == 200 and len(files) >= 1, 'session list')
        if files:
            fname = files[0]['name']
            ck, jj, _ = reqj('POST', '/api/session/load',
                             {'name': fname, 'mode': 'replace'})
            c.check(ck == 200 and jj.get('ok'), 'session load replace ok')
            ck, jj, _ = reqj('GET', '/api/spectra')
            c.check(ck == 200 and len(jj.get('spectra', [])) >= 1,
                    'spectra restored after replace')

        if c.fails:
            raise AssertionError(
                f'{len(c.fails)} 项失败:\n  ' + '\n  '.join(c.fails)
                + '\n--- server log tail ---\n' + srv.log_tail())
