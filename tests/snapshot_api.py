# -*- coding: utf-8 -*-
"""接口响应快照工具（重构前后行为对比用，不被 run_all 自动执行）。

用法（在仓库根目录）：
    runtime/python.exe tests/snapshot_api.py --out D:/Temp/api_before.json
    runtime/python.exe tests/snapshot_api.py --out D:/Temp/api_after.json
    runtime/python.exe tests/snapshot_api.py --cmp D:/Temp/api_before.json D:/Temp/api_after.json

固定合成数据 + 固定请求序列，全部在临时 BMDRT_FIT_HOME（随机端口）里运行；
结果做归一化（临时路径、时间戳、uuid、rev 等）后落盘，浮点比较带容差。
"""
from __future__ import annotations

import argparse
import base64
import json
import math
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from _common import ServerProc, TempHome

_UUID_RE = re.compile(
    r'^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$|'
    r'^[0-9a-f]{12,32}$', re.I)
_TIME_KEYS = ('elapsed', 'duration', 'started', 'finished', 'saved_at',
              'created', 'updated', 'timestamp', 'mtime', 'seconds')


def _norm(obj, subs):
    """递归归一化：替换临时路径/端口，删时间/版本类不确定字段，uuid 占位。"""
    if isinstance(obj, dict):
        out = {}
        for k, v in obj.items():
            lk = str(k).lower()
            if lk in ('rev', 'rev_file', 'stale'):
                continue
            if lk in _TIME_KEYS:
                out[k] = '<TIME>'
                continue
            if (lk == 'id' and isinstance(v, str)
                    and re.fullmatch(r'[0-9a-f]{6,32}', v)):
                out[k] = '<ID>'            # 任务 id 等随机短串
                continue
            out[k] = _norm(v, subs)
        return out
    if isinstance(obj, list):
        return [_norm(v, subs) for v in obj]
    if isinstance(obj, str):
        s = obj
        for a, b in subs:
            s = s.replace(a, b)
        if _UUID_RE.match(s):
            return '<ID>'
        if re.match(r'^\d{4}-\d{2}-\d{2}[ T]\d{2}:\d{2}:\d{2}$', s):
            return '<TS>'
        return s
    if isinstance(obj, float):
        return round(obj, 10)
    return obj


def _compare(a, b, path='', diffs=None, tol=1e-6):
    if diffs is None:
        diffs = []
    if type(a) is not type(b):
        if isinstance(a, (int, float)) and isinstance(b, (int, float)) \
                and not isinstance(a, bool) and not isinstance(b, bool):
            pass
        else:
            diffs.append(f'{path}: type {type(a).__name__} != {type(b).__name__}')
            return diffs
    if isinstance(a, dict):
        for k in sorted(set(a) | set(b)):
            if k not in a:
                diffs.append(f'{path}.{k}: missing in left')
            elif k not in b:
                diffs.append(f'{path}.{k}: missing in right')
            else:
                _compare(a[k], b[k], f'{path}.{k}', diffs, tol)
    elif isinstance(a, list):
        if len(a) != len(b):
            diffs.append(f'{path}: list len {len(a)} != {len(b)}')
        else:
            for i, (x, y) in enumerate(zip(a, b)):
                _compare(x, y, f'{path}[{i}]', diffs, tol)
    elif isinstance(a, (int, float)) and not isinstance(a, bool):
        if math.isnan(a) and math.isnan(b):
            return diffs
        if abs(a - b) > tol * max(1.0, abs(a), abs(b)):
            diffs.append(f'{path}: {a!r} != {b!r}')
    else:
        if a != b:
            diffs.append(f'{path}: {str(a)[:120]!r} != {str(b)[:120]!r}')
    return diffs


def build_snapshot():
    import numpy as np

    snap = {}
    with TempHome('eis_snap_') as home, ServerProc(home) as srv:
        subs = [(home.path.replace('\\', '/'), '<HOME>'),
                (srv.base, '<BASE>'),
                (str(home.path), '<HOME>')]

        def rec(name, code, data, json_body=True, headers=None):
            if json_body:
                try:
                    body = json.loads(data.decode('utf-8'))
                except Exception:
                    body = {'_raw': data[:300].decode('utf-8', 'replace')}
            else:
                body = {'_len': len(data),
                        '_type': (headers or {}).get('Content-Type', '')}
            snap[name] = {'code': code, 'body': _norm(body, subs)}

        code, data, hdr = srv.req('GET', '/api/health')
        rec('health', code, data)

        code, data, hdr = srv.req('GET', '/api/models')
        rec('models', code, data)

        f = np.logspace(-1, 4, 31)
        w = 2 * np.pi * f
        z = 10.0 + 80.0 / (1 + 1j * w * 0.01)
        csv1 = 'f,Zre,Zim\n' + '\n'.join(
            f'{a:.6g},{b:.6g},{d_:.6g}' for a, b, d_ in zip(f, z.real, z.imag))
        csv2 = 'f,Zre,Zim\n1,10,-1\n2,10,-2\n5,9,-1\n10,9,-0.5\n'
        code, data, hdr = srv.req('POST', '/api/import', {'files': [
            {'name': 's1.csv', 'b64': base64.b64encode(csv1.encode()).decode(),
             'zim_sign': 1},
            {'name': 's2.csv', 'b64': base64.b64encode(csv2.encode()).decode(),
             'zim_sign': 1},
        ]})
        rec('import', code, data)

        for name, path in [
            ('spectra', '/api/spectra'),
            ('points_s1', '/api/points?id=s1.csv'),
            ('points_s2', '/api/points?id=s2.csv'),
        ]:
            code, data, hdr = srv.req('GET', path)
            rec(name, code, data)

        # derive：剔除 s1 的坏点，生成新谱
        code, data, hdr = srv.req('POST', '/api/derive',
                                  {'id': 's1.csv', 'mask': [1, 2]})
        rec('derive', code, data)
        code, data, hdr = srv.req('GET', '/api/spectra')
        rec('spectra_after_derive', code, data)

        # 拟合 s1（固定模型与起点数）
        code, data, hdr = srv.req('POST', '/api/fit', {
            'ids': ['s1.csv'], 'models': ['V-K1-ZARC'], 'n_starts': 2})
        rec('fit_start', code, data)
        jid = json.loads(data.decode()).get('id') if code == 202 else None
        job = None
        if jid:
            import time
            for _ in range(400):
                c2, d2, h2 = srv.req('GET', f'/api/job?id={jid}')
                job = json.loads(d2.decode()).get('job')
                if job and job.get('state') in ('done', 'error', 'cancelled'):
                    snap['job_final'] = {'code': 200,
                                         'body': _norm({'job': job}, subs)}
                    break
                time.sleep(0.15)
        if job and job.get('state') == 'done':
            for name, path in [
                ('results', '/api/results'),
                ('candidates', '/api/candidates?id=s1.csv'),
                ('drtpeaks', '/api/drtpeaks?ids=s1.csv'),
                ('drtpersist',
                 '/api/drtpersist?ids=s1.csv&nmc=3&noise=manual&rel=0.002'),
            ]:
                code, data, hdr = srv.req('GET', path, timeout=120)
                rec(name, code, data)
            for kind in ('compare', 'bode', 'resid', 'circuit', 'rpol', 'rct',
                         'drt', 'kk', 'candall'):
                code, data, hdr = srv.req('GET', f'/api/plot?kind={kind}'
                                                 f'&ids=s1.csv', timeout=120)
                rec(f'plot_{kind}', code, data, json_body=False, headers=hdr)
            code, data, hdr = srv.req(
                'GET', '/api/export?ids=all&what=summary,params,nyquist,bode,'
                       'resid,drt,peaks,kk,rpol&fmt=csv', timeout=120)
            rec('export_csv', code, data, json_body=False, headers=hdr)

            # 掩码 → 结果状态
            code, data, hdr = srv.req('POST', '/api/mask',
                                      {'id': 's1.csv', 'mask': [0]})
            rec('mask', code, data)
            code, data, hdr = srv.req('GET', '/api/results')
            rec('results_after_mask', code, data)

        # 点表 / 分组 / 去重
        code, data, hdr = srv.req('POST', '/api/set_points', {
            'id': 's2.csv', 'f': [1, 2, 5, 10, 20],
            'zre': [10, 10, 9, 9, 8], 'zim': [-1, -2, -1, -0.5, -0.2]})
        rec('set_points', code, data)
        code, data, hdr = srv.req('POST', '/api/set_condition',
                                  {'id': 's1.csv', 'condition': 'OER'})
        rec('set_condition', code, data)
        code, data, hdr = srv.req('GET', '/api/spectra')
        rec('spectra_after_cond', code, data)
        code, data, hdr = srv.req('POST', '/api/dedup', {})
        rec('dedup', code, data)
        code, data, hdr = srv.req('GET', '/api/spectra')
        rec('spectra_after_dedup', code, data)

        # 回收站 / 清空 / 恢复
        code, data, hdr = srv.req('POST', '/api/remove', {'id': 's2.csv'})
        rec('remove', code, data)
        code, data, hdr = srv.req('GET', '/api/trash')
        rec('trash', code, data)
        code, data, hdr = srv.req('POST', '/api/restore', {})
        rec('restore_one', code, data)
        code, data, hdr = srv.req('POST', '/api/clear', {})
        rec('clear', code, data)
        code, data, hdr = srv.req('GET', '/api/spectra')
        rec('spectra_after_clear', code, data)
        code, data, hdr = srv.req('POST', '/api/restore', {'all': True})
        rec('restore_all', code, data)
        code, data, hdr = srv.req('GET', '/api/spectra')
        rec('spectra_after_restore', code, data)

        # 错误路径
        for name, path, body in [
            ('err_fit_body', '/api/fit', {'ids': [{}], 'models': ['V']}),
            ('err_derive_id', '/api/derive', {'id': {}}),
            ('err_mask_auto_nores', '/api/mask',
             {'id': 's2.csv', 'mode': 'auto'}),
            ('err_restore_id', '/api/restore', {'id': []}),
        ]:
            code, data, hdr = srv.req('POST', path, body)
            rec(name, code, data)

        # 会话快照保存/列表（名称含时间，只记结构）
        code, data, hdr = srv.req('POST', '/api/session/save', {'name': 'snap'})
        snap['session_save'] = {'code': code,
                                'ok': json.loads(data.decode()).get('ok')}
        code, data, hdr = srv.req('GET', '/api/session/list')
        jl = json.loads(data.decode())
        snap['session_list'] = {
            'code': code, 'ok': jl.get('ok'),
            'count': len(jl.get('files', [])),
            'names_ok': all(f.get('name', '').startswith('session_')
                            for f in jl.get('files', []))}

    return snap


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument('--out')
    ap.add_argument('--cmp', nargs=2, metavar=('LEFT', 'RIGHT'))
    args = ap.parse_args(argv)
    if args.out:
        snap = build_snapshot()
        Path(args.out).write_text(
            json.dumps(snap, ensure_ascii=False, indent=1, sort_keys=True),
            encoding='utf-8')
        print(f'wrote {len(snap)} entries -> {args.out}')
    if args.cmp:
        a = json.loads(Path(args.cmp[0]).read_text(encoding='utf-8'))
        b = json.loads(Path(args.cmp[1]).read_text(encoding='utf-8'))
        diffs = _compare(a, b)
        if diffs:
            print(f'DIFFS {len(diffs)}:')
            for d in diffs[:40]:
                print('  ', d)
            return 1
        print('SNAPSHOT MATCH')
    if not args.out and not args.cmp:
        ap.print_help()
        return 2
    return 0


if __name__ == '__main__':
    sys.exit(main())
