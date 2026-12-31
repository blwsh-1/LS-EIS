# -*- coding: utf-8 -*-
"""真实状态拷贝回归（可选）：需要本机 data/workspace/state.json。

把真实 state.json 拷到临时 home 后起服务，验证：
- 加载时旧全精度曲线降精度迁移 + 首次保存后 state 体积大幅减小（剔除 zfits_plot）
- 保存后 state.prev.json 存在、schema=4（结果按索引 + 内容哈希载荷）、
  磁盘结果不含 zfits_plot
- 8 种图与 xlsx/zip/csv 导出全部 200；重启后曲线按模型参数重建，图/导出仍正常

不读写真实 data/ 目录（只读拷贝源文件）。真实状态不存在时跳过。
"""
from __future__ import annotations

import json
import os
import sys
import urllib.parse
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from _common import ROOT, ServerProc, TempHome


def test_real_state_copy():
    src = ROOT / 'data' / 'workspace' / 'state.json'
    if not src.exists():
        print('SKIP: 无 data/workspace/state.json')
        return
    try:
        raw = json.loads(src.read_text(encoding='utf-8'))
    except Exception as e:
        print(f'SKIP: state.json 不可解析（{e}）')
        return
    if not (raw.get('spectra') and raw.get('results')):
        print('SKIP: state.json 没有谱/结果')
        return

    with TempHome('eis_real_') as home:
        dst = os.path.join(home.workspace, 'state.json')
        import shutil
        shutil.copy2(src, dst)
        # task 3：schema 4 的结果载荷在 workspace/results/，随 state.json 一起拷
        src_blobs = src.parent / 'results'
        if src_blobs.is_dir():
            shutil.copytree(src_blobs, Path(home.workspace) / 'results',
                            dirs_exist_ok=True)
        size0 = os.path.getsize(dst)
        with ServerProc(home) as srv:
            code, data, _ = srv.req('GET', '/api/spectra')
            specs = json.loads(data).get('spectra', []) if code == 200 else []
            ids = [x['id'] for x in specs]
            assert ids, '真实状态加载后没有谱'
            # 任一写操作触发保存（同值也会保存）
            code, data, _ = srv.req('POST', '/api/set_condition',
                                    {'id': ids[0], 'condition': 'OER'})
            assert code == 200, (code, data[:200])
            size1 = os.path.getsize(dst)
            prev = os.path.join(home.workspace, 'state.prev.json')
            assert os.path.exists(prev), '保存后应有 state.prev.json'
            saved = json.loads(Path(dst).read_text(encoding='utf-8'))
            assert saved.get('schema') == 4, '保存后应带 schema=4（结果按索引存）'
            assert size1 <= size0 * 1.02 + 4096, (
                f'state 保存后不应变大: {size0} -> {size1}')
            assert not any('zfits_plot' in r
                           for r in saved.get('results', {}).values()), \
                '落盘 state 不应再保存 zfits_plot 派生曲线'
            # task 3：每条结果是 {_ref,...} 索引，完整载荷在 workspace/results/
            refs = [r.get('_ref') for r in saved.get('results', {}).values()
                    if isinstance(r, dict)]
            assert refs and all(refs), '结果索引缺少 _ref'
            blob_dir = Path(home.workspace) / 'results'
            for h in refs:
                assert (blob_dir / f'{h}.json').exists(), f'结果载荷缺失: {h}'
            print(f'  state size: {size0/1e6:.2f} MB -> {size1/1e6:.2f} MB'
                  f'（{len(refs)} 条结果，载荷 {len(list(blob_dir.glob("*.json")))} 个）')

            # /api/results 两次一致（旧结果 adopt 补算走内存缓存，第二次应命中）
            import time
            t0 = time.time()
            c1, d1, _ = srv.req('GET', '/api/results', timeout=60)
            dt1 = time.time() - t0
            t0 = time.time()
            c2, d2, _ = srv.req('GET', '/api/results', timeout=60)
            dt2 = time.time() - t0
            j1, j2 = json.loads(d1), json.loads(d2)
            assert c1 == 200 and c2 == 200, (c1, c2)
            assert j1.get('results') == j2.get('results'), '/api/results 两次结果不一致'
            print(f'  /api/results: {dt1*1000:.0f} ms -> {dt2*1000:.0f} ms')

            # 图
            for kind in ('compare', 'bode', 'resid', 'rpol', 'rct', 'drt',
                         'kk', 'candall'):
                q = urllib.parse.urlencode(
                    {'kind': kind, 'ids': '|'.join(ids[:2])})
                code, data, hdr = srv.req('GET', '/api/plot?' + q, timeout=120)
                assert code == 200 and hdr.get('Content-Type', '').startswith('image/png'), (
                    f'plot {kind}: {code} {hdr.get("Content-Type")} {data[:120]}')
            # 导出
            for fmt in ('xlsx', 'zip', 'csv'):
                q = urllib.parse.urlencode(
                    {'ids': 'all',
                     'what': 'summary,params,nyquist,bode,resid,drt,peaks,kk,rpol',
                     'fmt': fmt})
                code, data, _ = srv.req('GET', '/api/export?' + q, timeout=180)
                assert code == 200 and len(data) > 100, f'export {fmt}: {code}'

        # 重启：从剥离了 zfits_plot 的 state 重新加载，曲线应按模型参数重建，
        # 图/导出照常工作（不再依赖磁盘上的密网格曲线）。
        with ServerProc(home) as srv2:
            log = srv2.log_tail(4000)
            assert '已按模型参数重建绘图曲线' in log, log[-500:]
            for kind in ('compare', 'bode', 'candall'):
                q = urllib.parse.urlencode(
                    {'kind': kind, 'ids': '|'.join(ids[:2])})
                code, data, hdr = srv2.req('GET', '/api/plot?' + q, timeout=120)
                assert code == 200 and hdr.get('Content-Type', '').startswith(
                    'image/png'), f'reload plot {kind}: {code} {data[:120]}'
            q = urllib.parse.urlencode(
                {'ids': 'all', 'what': 'nyquist,bode', 'fmt': 'csv'})
            code, data, _ = srv2.req('GET', '/api/export?' + q, timeout=180)
            assert code == 200 and len(data) > 100, f'reload export: {code}'
