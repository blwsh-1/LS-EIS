# -*- coding: utf-8 -*-
"""面板接口回归：/api/models 暴露的 AUTO 伪模型令牌须能被 /api/fit 接受。

背景：AUTO 不是固定电路，由 fit_spectrum 在展开前拦截进 fit_route；
但 /api/fit 的电路名白名单只认 MODELS，导致面板勾选「指纹路由」提交时
报「未知电路 ['AUTO']」。本测试同时守住非法电路名仍被拒绝。
"""
from __future__ import annotations

import base64
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from _common import Checker, ServerProc, TempHome


def test_api_auto_token():
    import numpy as np

    with TempHome('eis_api_auto_') as home, ServerProc(home) as srv:
        c = Checker('api_auto_token')
        reqj = srv.reqj

        ck, jj, _ = reqj('GET', '/api/models')
        c.check(ck == 200 and any(m.get('name') == 'AUTO'
                                  for m in jj.get('models', [])),
                '/api/models exposes AUTO token')

        f = np.logspace(-1, 4, 31)
        w = 2 * np.pi * f
        z = 10.0 + 80.0 / (1 + 1j * w * 0.01)
        csv = 'f,Zre,Zim\n' + '\n'.join(
            f'{a:.6g},{b:.6g},{d_:.6g}' for a, b, d_ in zip(f, z.real, z.imag))
        ck, jj, _ = reqj('POST', '/api/import', {'files': [
            {'name': 'auto.csv',
             'b64': base64.b64encode(csv.encode()).decode(), 'zim_sign': 1}]})
        c.check(ck == 200 and jj.get('items', [{}])[0].get('ok'), 'import ok')
        sid = jj['items'][0]['id']

        # 非法电路仍须拒绝；AUTO 须受理并真正完成拟合。
        ck, jj, _ = reqj('POST', '/api/fit',
                         {'ids': [sid], 'models': ['NO_SUCH_CIRCUIT']})
        c.check(ck == 400 and '未知电路' in (jj.get('error') or ''),
                'unknown circuit rejected', (ck, jj))

        ck, jj, _ = reqj('POST', '/api/fit',
                         {'ids': [sid], 'models': ['AUTO'], 'n_starts': 1})
        c.check(ck == 202 and jj.get('id'), 'AUTO fit accepted', (ck, jj))
        jid = jj.get('id')
        job = None
        if jid:
            for _ in range(200):
                ck, jj, _ = reqj('GET', f'/api/job?id={jid}')
                job = jj.get('job')
                if job and job.get('state') in ('done', 'error', 'cancelled'):
                    break
                time.sleep(0.2)
        c.check(job and job.get('state') == 'done',
                'AUTO fit done', (job and job.get('state'),
                                  job and job.get('errors')))
        ck, jj, _ = reqj('GET', '/api/results')
        c.check(ck == 200 and len(jj.get('results', [])) == 1,
                'AUTO result stored')
        c.finish()
