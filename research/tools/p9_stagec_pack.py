# -*- coding: utf-8 -*-
"""Stage C 交付打包：复制数据/代码快照到 delivery/P9_2026-12-23，LF 规范化，
最后重算 MANIFEST.json（sha1 = 文件原始字节 sha1，LIST 不含 MANIFEST 自身）。

只读源文件（research/synth_bank、research/reports、app/panel、tests），
只写 delivery/P9_2026-12-23。

用法：
    python research/tools/p9_stagec_pack.py            # 复制 + LF 规范化 + 写 MANIFEST
    python research/tools/p9_stagec_pack.py --manifest-only
"""
from __future__ import annotations

import argparse
import hashlib
import io
import json
import shutil
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
BANK = ROOT / 'research' / 'synth_bank'
REPORTS = ROOT / 'research' / 'reports'
DELIV = ROOT / 'delivery' / 'P9_2026-12-23'

# (源, 目标相对 delivery 的路径)
COPIES = [
    # 第二组：逐谱回归数据（P9 归档取 Stage C 重生成版；基线不动）
    (BANK / 'route_auto_synth140_p9.json', '02_regression_data/route_auto_synth140_p9.json'),
    (BANK / 'route_auto_synth140.json', '02_regression_data/route_auto_synth140.json'),
    (BANK / 'route_auto_real22_p9.json', '02_regression_data/route_auto_real22_p9.json'),
    (BANK / 'route_auto_real22.json', '02_regression_data/route_auto_real22.json'),
    (BANK / 'route_auto_real22_p9_rollback_ab.json', '02_regression_data/route_auto_real22_p9_rollback_ab.json'),
    (BANK / 'route_auto_gaps20_p9.json', '02_regression_data/route_auto_gaps20_p9.json'),
    (BANK / 'route_auto_gaps20.json', '02_regression_data/route_auto_gaps20.json'),
    # 第三组：代码快照
    (ROOT / 'app' / 'panel' / 'fit_route.py', '03_early_stop_code/fit_route.py'),
    (ROOT / 'app' / 'panel' / 'fit_cache.py', '03_early_stop_code/fit_cache.py'),
    (ROOT / 'tests' / 'test_route.py', '03_early_stop_code/test_route.py'),
    # 第四组：补充验证
    (BANK / 'p9_8deg_scan.json', '04_supplementary/p9_8deg_scan.json'),
    (BANK / 'p9_early_stop_verify_stageb.json', '04_supplementary/p9_early_stop_verify.json'),
    (BANK / 'p9_early_stop_verify_gaps_stageb.json', '04_supplementary/p9_early_stop_verify_gaps.json'),
    (REPORTS / 'bench_101_refresh.json', '04_supplementary/bench_101_refresh.json'),
    (REPORTS / 'bench_101_refresh_legacy30.json', '04_supplementary/bench_101_refresh_legacy30.json'),
    (REPORTS / 'bench_101_refresh_report.md', '04_supplementary/bench_101_refresh_report.md'),
    # 旧 101 报告留档（2026-12-12 基线，原样照抄）
    (REPORTS / 'bench_101_baseline_report.md', '04_supplementary/bench_101_baseline_report_2026-12-12.md'),
]

# 需确认是 LF 的文本后缀（JSON 数据/代码统一 LF，避免 Windows CRLF 造成 sha1 漂移）
TEXT_EXT = {'.json', '.py', '.md', '.txt', '.jsonl'}


def _lf(raw: bytes) -> bytes:
    return raw.replace(b'\r\n', b'\n').replace(b'\r', b'\n')


def copy_all():
    for src, rel in COPIES:
        if not src.exists():
            raise SystemExit('missing source: %s' % src)
        dst = DELIV / rel
        dst.parent.mkdir(parents=True, exist_ok=True)
        raw = src.read_bytes()
        if dst.suffix in TEXT_EXT:
            raw = _lf(raw)
        dst.write_bytes(raw)
        print('copy %-58s %8d B' % (rel, len(raw)))


def normalize_all():
    """把交付目录内所有文本文件统一规范成 LF（含 audit 写出的 metrics 与手写报告）。"""
    n = 0
    for p in sorted(DELIV.rglob('*')):
        if p.is_file() and p.suffix in TEXT_EXT:
            raw = p.read_bytes()
            lf = _lf(raw)
            if lf != raw:
                p.write_bytes(lf)
                n += 1
    print('normalized LF: %d files' % n)


def manifest():
    files = []
    for p in sorted(DELIV.rglob('*')):
        if not p.is_file():
            continue
        rel = p.relative_to(DELIV).as_posix()
        if rel == 'MANIFEST.json':
            continue
        b = p.read_bytes()
        files.append({'path': rel, 'bytes': len(b),
                      'sha1': hashlib.sha1(b).hexdigest()})
    m = {'generated': time.strftime('%Y-%m-%d %H:%M:%S'),
         'n_files': len(files),
         'total_bytes': sum(x['bytes'] for x in files),
         'files': files}
    (DELIV / 'MANIFEST.json').write_bytes(
        (json.dumps(m, ensure_ascii=False, indent=1) + '\n').encode('utf-8'))
    print('MANIFEST: %d files, %d bytes' % (m['n_files'], m['total_bytes']))
    return m


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--manifest-only', action='store_true')
    a = ap.parse_args()
    if not a.manifest_only:
        copy_all()
    normalize_all()
    manifest()


if __name__ == '__main__':
    main()
