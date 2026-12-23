# -*- coding: utf-8 -*-
"""Stage D1 收尾：核对 Stage C 归档逐条一致（chosen/state/rwp + P9 边界字段）。

对比三组：synth140 / gaps20 / real22 的 Stage C 归档 vs 当前代码重跑输出
（route_prod_eval.py / route_real_eval.py 写到临时路径，不覆盖归档）。
同时检查 BMDRT_ROUTE_P9=0 回滚字段集（另由 tests 覆盖）。

用法：
  python research/tools/staged_d1_regress_verify.py \
      --synth research/reports/_regress_synth140.json \
      --gaps research/reports/_regress_gaps20.json \
      --real research/reports/_regress_real22.json
"""
from __future__ import annotations

import argparse
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
BANK = ROOT / 'research' / 'synth_bank'


def load(p):
    d = json.loads(Path(p).read_text(encoding='utf-8'))
    # synth/gaps 的输出形如 {id: {...}}；real 也是 {tag: {...}}
    out = {}
    for k, v in d.items():
        if not isinstance(v, dict):
            continue
        tid = v.get('id') or v.get('tag') or k
        out[tid] = v
    return out


def cmp_pair(name, arch_p, new_p):
    a = load(arch_p)
    b = load(new_p)
    keys = sorted(set(a) & set(b))
    diffs = []
    for k in keys:
        ra, rb = a[k], b[k]
        for fld in ('chosen', 'state'):
            if ra.get(fld) != rb.get(fld):
                diffs.append((k, fld, ra.get(fld), rb.get(fld)))
        va, vb = ra.get('rwp_w_chosen'), rb.get('rwp_w_chosen')
        if va is None and vb is None:
            pass
        elif va is None or vb is None or abs(float(va) - float(vb)) > 1e-6:
            diffs.append((k, 'rwp', va, vb))
        # P9 边界字段
        rta = ra.get('route') or {}
        rtb = rb.get('route') or {}
        for fld in ('search_scope', 'search_complete', 'early_stop'):
            if fld in rta or fld in rtb:
                if rta.get(fld) != rtb.get(fld):
                    diffs.append((k, 'route.' + fld, rta.get(fld), rtb.get(fld)))
    miss = sorted(set(a) ^ set(b))
    print('== %s: archive %d, new %d, matched %d, diffs %d, missing %d'
          % (name, len(a), len(b), len(keys), len(diffs), len(miss)))
    for d in diffs[:40]:
        print('   DIFF', d)
    if miss:
        print('   missing keys:', miss[:20])
    return dict(n_archive=len(a), n_new=len(b), n_compared=len(keys),
                n_diff=len(diffs), diffs=[list(x) for x in diffs],
                missing=miss)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--synth', default=str(ROOT / 'research' / 'reports' / '_regress_synth140.json'))
    ap.add_argument('--gaps', default=str(ROOT / 'research' / 'reports' / '_regress_gaps20.json'))
    ap.add_argument('--real', default=str(ROOT / 'research' / 'reports' / '_regress_real22.json'))
    a = ap.parse_args()
    res = dict(
        synth140=cmp_pair('synth140', BANK / 'route_auto_synth140_p9.json', a.synth),
        gaps20=cmp_pair('gaps20', BANK / 'route_auto_gaps20_p9.json', a.gaps),
        real22=cmp_pair('real22', BANK / 'route_auto_real22_p9.json', a.real),
    )
    p = ROOT / 'research' / 'reports' / '_staged_d1_regress_verify.json'
    p.write_text(json.dumps(res, ensure_ascii=False, indent=1), encoding='utf-8')
    print('wrote', p)


if __name__ == '__main__':
    main()
