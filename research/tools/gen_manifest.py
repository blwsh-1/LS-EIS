# -*- coding: utf-8 -*-
"""生成基准数据清单（manifest），固定 75 条谱的组成和来源。

用法：
    python gen_manifest.py [--out manifest.json]
"""
import argparse
import csv
import io
import json
import sys

import numpy as np

# 数据源路径
CSV42 = r'D:/bmdrt_fit/reports/bench_cases_1_42.csv'
STATE24 = r'C:/Users/chiyu/AppData/Local/ls_fit/workspace/state.json'

# 文献谱定义（与 bench_run.py load9() 一致）
LIT_P = ['P-3branch', 'P-ads', 'P-4branch']
LIT_NA = ['N-nested2-Qb', 'N-nested2-R', 'N-nested1-W',
          'N-nested1-Ws', 'N-nested1-Wo', 'T17_bmdrt_nested1']


def load_42_manifest():
    """42 条合成谱清单。"""
    per = {}
    for r in csv.DictReader(open(CSV42, encoding='utf-8-sig')):
        per.setdefault(r['case'], []).append(r)
    out = []
    for case in sorted(per, key=int):
        rows = per[case]
        out.append({
            'tag': 'C%s' % case,
            'category': 'synthetic',
            'source': CSV42,
            'n_points': len(rows),
            'truth': {
                'K': int(rows[0]['K_true']),
                'diff': rows[0]['diff_true'],
                'layout': rows[0]['layout'],
                'noise': float(rows[0]['noise']),
                'seed': rows[0]['seed'],
            }
        })
    return out


def load_lit_manifest():
    """9 条文献谱清单。"""
    out = []
    for name in LIT_P:
        out.append({
            'tag': name,
            'category': 'literature_P',
            'source': 'lit_lib.P_CONFIGS',
            'n_points': 45,  # np.logspace(5, -2, 45)
        })
    for name in LIT_NA:
        out.append({
            'tag': name,
            'category': 'literature_NA',
            'source': 'fit_engine.MODELS (NA family)',
            'n_points': 45,
        })
    return out


def load_24_manifest():
    """24 条真实谱清单。"""
    d = json.load(io.open(STATE24, encoding='utf-8'))
    out = []
    for sid, sp in (d.get('spectra') or {}).items():
        f = sp.get('f') or []
        if not f:
            continue
        out.append({
            'tag': sid,
            'category': 'real',
            'source': STATE24,
            'n_points': len(f),
            'name': sp.get('name', ''),
        })
    return out


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--out', default='D:/bmdrt_fit/reports/benchmark_manifest.json')
    args = ap.parse_args()

    m42 = load_42_manifest()
    mlit = load_lit_manifest()
    m24 = load_24_manifest()

    manifest = {
        'total': len(m42) + len(mlit) + len(m24),
        'synthetic_42': len(m42),
        'literature_9': len(mlit),
        'real_24': len(m24),
        'spectra': {
            'synthetic': m42,
            'literature': mlit,
            'real': m24,
        }
    }

    with io.open(args.out, 'w', encoding='utf-8') as f:
        json.dump(manifest, f, ensure_ascii=False, indent=2)

    print('已写', args.out)
    print('总数: %d (42 合成 + %d 文献 + %d 真实)' %
          (manifest['total'], manifest['literature_9'], manifest['real_24']))


if __name__ == '__main__':
    main()