# -*- coding: utf-8 -*-
"""从工作区快照提取 101 基线用过的 24 条真实谱，写成仓库内自包含数据文件。

背景：旧 `bench_run.load24()` 读的是安装版 `ls_fit/workspace/state.json`。
该文件后来被更新（只剩 15 条 MoO3，`1` 与 2EMC1-1 系列被删），而旧 101 基线
（commit 1a6fc0b，2026-12-13）用的 24 条谱与 61 点 `1.txt` 只能在一份
2026-12-15 的 WorkBuddy 工作区快照里找到，且与旧基线逐条数值吻合
（抽样 `/tmp` 复核：`1`→V-K2-ZARC-W rwp 0.413、MoO3-OER-0.8V→N-nested2-R
1.640、2EMC1-1_0005mA→T17 29.046，均与 bench_101_baseline.json 一致）。

本脚本只读快照、只写 `research/reports/bench_cases_real24.json`，字段与旧
`load24` 的用法对齐：tag = state key，f/zre/zim 原样（不套 mask，与旧基线
一致），truth.n = state 的 n 或 len(f)。
"""
from __future__ import annotations

import argparse
import io
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
DEFAULT_SRC = (r'C:/Users/chiyu/.workbuddy/workspace/sessions/'
               r'40b9c9c1-a6da-4c04-ac66-0bce89f8d69b/modify_backup_v2/'
               r'commits/13/snapshots/13.d.9f4eb74b.state.json')
DEFAULT_OUT = ROOT / 'research' / 'reports' / 'bench_cases_real24.json'

# 旧 101 基线 real_24 的 tag 顺序（取自 research/reports/benchmark_manifest.json）
TAG_ORDER = [
    '1', 'MoO3-OER-0.8V', 'MoO3-OER-0.9V', 'MoO3-OER-1.0V', 'MoO3-OER-1.1V',
    'MoO3-OER-1.2V', 'MoO3-OER-1.3V', 'MoO3-环氧化-1V', '2EMC1-1_0005mA',
    '2EMC1-1_0005mA_clean', '2EMC1-1_0050mA', '2EMC1-1_0100mA',
    '2EMC1-1_0150mA', '2EMC1-1_0200mA', '2EMC1-1_0350mA', '2EMC1-1_0500mA',
    '2EMC1-1_0670mA', '2EMC1-1_0750mA', 'MoO3-环氧化-0.7V',
    'MoO3-环氧化-0.8V', 'MoO3-环氧化-0.9V', 'MoO3-环氧化-1.1V',
    'MoO3-环氧化-1.2V', 'MoO3-环氧化-1.3V',
]


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--src', default=DEFAULT_SRC)
    ap.add_argument('--out', default=str(DEFAULT_OUT))
    a = ap.parse_args()

    d = json.load(io.open(a.src, encoding='utf-8'))
    sp = d.get('spectra') or {}
    missing = [t for t in TAG_ORDER if t not in sp]
    if missing:
        raise SystemExit('快照缺少 tag: %r' % missing)

    rows = []
    for tag in TAG_ORDER:
        s = sp[tag]
        f = [float(x) for x in s['f']]
        rows.append({
            'tag': tag,
            'name': s.get('name', ''),
            'n': int(s.get('n') or len(f)),
            'n_points': len(f),
            'sign': s.get('sign'),
            'im_pos_frac': s.get('im_pos_frac'),
            'mask': s.get('mask'),
            'data_hash': s.get('data_hash'),
            'f': f,
            'zre': [float(x) for x in s['zre']],
            'zim': [float(x) for x in s['zim']],
        })

    out = {
        'description': '101 基线 real_24 谱数据（自 state 快照提取，与原 load24 同口径）',
        'source_snapshot': a.src,
        'source_mtime': '2026-12-15 16:41',
        'n_spectra': len(rows),
        'note': 'mask 字段仅作记录；旧 load24 不套 mask，f/zre/zim 全量参与拟合',
        'spectra': rows,
    }
    with io.open(a.out, 'w', encoding='utf-8') as fh:
        json.dump(out, fh, ensure_ascii=False, indent=1)
    print('wrote', a.out, 'n', len(rows),
          'bytes', Path(a.out).stat().st_size)


if __name__ == '__main__':
    main()
