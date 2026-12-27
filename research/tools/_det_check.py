# -*- coding: utf-8 -*-
"""同一函数两次独立进程重跑同 chunk：检验是否存在运行间边界不收敛翻转。"""
import json
import math
import sys
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(ROOT / 'research' / 'tools'),
                str(ROOT / 'app' / 'panel'), str(ROOT / 'app')]
BANK = ROOT / 'research' / 'synth_bank'
TAG, BLK, CI = 'MoO3-OER-0.8V', 4, 0


def run(_):
    import _probe_chunk_equal2 as pe
    r = pe._run((TAG, BLK, CI))
    return r[3]


def main():
    with ProcessPoolExecutor(max_workers=2) as ex:
        a, b = list(ex.map(run, [0, 1]))
    old = json.loads((BANK / '_probe_chunk_equal2_out.json').read_text(encoding='utf-8'))[f'{TAG}|{BLK}|{CI}']

    def cmp(x, y, name):
        bad = []
        for fi in range(4):
            for r in range(75):
                xv = x[str(fi)] if str(fi) in x else x[fi]
                yv = y[str(fi)] if str(fi) in y else y[fi]
                p, q = xv[r], yv[r]
                pn = isinstance(p, float) and math.isnan(p)
                qn = isinstance(q, float) and math.isnan(q)
                if pn and qn:
                    continue
                if pn != qn or (not pn and p != q):
                    bad.append((fi, r, p, q))
        print(name, 'ndiff', len(bad), bad[:6], flush=True)

    cmp(a, b, 'run1_vs_run2')
    cmp(a, old, 'run1_vs_earlier_probe')


if __name__ == '__main__':
    main()
