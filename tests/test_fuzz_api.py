# -*- coding: utf-8 -*-
"""全接口畸形请求 fuzz：任何端点收到畸形/异常输入都不能断开连接或回 5xx。

判定：所有响应必须是 HTTP 状态码（非连接中断）且 < 500；服务日志无 Traceback。
"""
from __future__ import annotations

import base64
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from _common import ServerProc, TempHome


def test_fuzz_api():
    with TempHome('eis_fuzz_') as home, ServerProc(home) as srv:
        # 先导入一条合法谱，让 fuzz 有可操作的状态（id 故意取文件名 "a.csv"）
        csv = 'f,Zre,Zim\n1,1,-1\n2,2,-1\n5,2,-1\n10,1,0\n'
        srv.req('POST', '/api/import', {
            'files': [{'name': 'a.csv',
                       'b64': base64.b64encode(csv.encode()).decode(),
                       'zim_sign': 1}]})

        payloads = [b'', b'[]', b'null', b'{}', b'"abc"', b'123',
                    b'{"id": {}}', b'{"id": []}', b'{"id": 5}', b'{"id": "x"}',
                    b'{"ids": [null]}', b'{"ids": ["a.csv"]}', b'{"ids": [{}]}',
                    b'{"mask": "abc"}', b'{"mask": [null]}', b'{"mask": [0]}',
                    b'{"mode": "auto"}', b'{"mode": {}}',
                    b'{"f": "abc", "zre": [], "zim": []}',
                    b'{"f": [1,2,3,4], "zre": [1,2,3,4], "zim": [1,2,3,4]}',
                    b'{"files": [null]}', b'{"files": {"a": 1}}',
                    b'{"spec": {}}', b'{"spec": "R + (", "n_max": "abc"}',
                    b'{"spec": 123}',
                    b'{"name": {"a": 1}, "content": []}',
                    b'{"name": "x.json"}', b'{"content": "notjson"}',
                    b'{"content": "{}"}', b'{"all": {}}',
                    b'{"condition": 5, "id": "x"}',
                    b'{"n_max": "abc", "spec": "R"}', b'{"new": 1}']
        posts = ['/api/import', '/api/custom/check', '/api/fit', '/api/derive',
                 '/api/mask', '/api/job/cancel', '/api/set_points',
                 '/api/set_condition', '/api/dedup', '/api/remove',
                 '/api/restore', '/api/clear', '/api/session/save',
                 '/api/session/load']
        gets = ['/api/health', '/api/models', '/api/spectra', '/api/points',
                '/api/points?id=%7B%7D', '/api/trash', '/api/session/list',
                '/api/job', '/api/job?id=%5B%5D', '/api/results',
                '/api/candidates', '/api/candidates?id=x', '/api/kk',
                '/api/kk?id=x', '/api/plot',
                '/api/plot?kind=compare&ids=%7B%7D',
                '/api/plot?kind=drt&ids=a.csv&legend=%5B%5D&styles=1'
                '&style=x&drtlambda=abc&drtgrid=',
                '/api/plot?kind=rpol&ids=a.csv&xaxis=bogus&legendx=nan'
                '&legendy=inf',
                '/api/plot?kind=candall&ids=a.csv&models=x',
                '/api/plot?kind=circuit&ids=a.csv&sourceid=zzz',
                '/api/drtpeaks?ids=a.csv&drtgrid=x&drtmodel=pwl&drtcvk=abc',
                '/api/drtpersist?ids=a.csv&nmc=abc&noise=zz&rel=abc&dex=abc',
                '/api/export', '/api/export?ids=all',
                '/api/export?what=summary&fmt=weird']

        bad = []
        for ep in posts:
            for raw in payloads:
                try:
                    code, body, _ = srv.req('POST', ep, raw=raw, timeout=30)
                except Exception as e:
                    bad.append(('DROP', ep, raw[:50], repr(e)[:100]))
                    continue
                if isinstance(code, int) and code >= 500:
                    bad.append((ep, raw[:50], code, body[:120]))
        for ep in gets:
            try:
                code, body, _ = srv.req('GET', ep, timeout=60)
            except Exception as e:
                bad.append(('DROP', 'GET ' + ep, repr(e)[:100]))
                continue
            if isinstance(code, int) and code >= 500:
                bad.append(('GET ' + ep, code, body[:120]))

        log = srv.log_tail(60000)
        tbs = [ln for ln in log.splitlines() if 'Traceback' in ln]
        if bad or tbs:
            raise AssertionError(
                f'fuzz 发现 {len(bad)} 个坏响应 / {len(tbs)} 个 traceback:\n'
                + '\n'.join(f'  {x}' for x in bad[:15])
                + ('\n' + '\n'.join(tbs[:5]) if tbs else ''))
