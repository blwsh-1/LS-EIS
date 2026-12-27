# -*- coding: utf-8 -*-
"""合成 140 条命中率统计（统一口径，2026-12-27）。

输入任意结果 JSON：顶层 {'results': {rid: {...}}}，每行至少有
chosen / state / rwp_w_chosen；可选 fits（含 rwp/bic）。

口径：
  · strict_topology：chosen 属于真值电路的库内等价模型集合；
    （p40 真值库内无对应拓扑 → 该 10 条必然不命中，报告单列上限 130/140）
  · oracle_tol：chosen 的 rwp_w <= max(1.1×oracle, oracle+0.1)，
    oracle 取 research/synth_bank/oracle_fits_140.json（UNION14 并集池）；
  · oracle_tol_valid：仅 oracle_ok 样本（oracle rwp <= max(0.8, 2×noise%)）；
  · state A/B（可采纳/较弱可采纳）与 C/D 分布。
用法：python research/tools/synth140_hit_metrics.py FILE [FILE2 ...]
"""
from __future__ import annotations

import json
import sys
from collections import Counter, defaultdict
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
BANK = ROOT / 'research' / 'synth_bank'

# 真值电路 → 库内同拓扑（或已证等价）模型集合
EQUIV = {
    'K1': {'V-K1-ZARC'},
    'K2': {'V-K2-ZARC'},
    'K3': {'V-K3-ZARC'},
    'K1W': {'V-K1-ZARC-W'},
    'K1L': {'V-K1-ZARC-L'},
    'RW': {'P-RW'},
    'arcRL': {'P-arcRL'},
    'arc3RL': {'P-3arcRL'},
    'nested1': {'N-nested2-R'},
    'p03': {'N-nested2-R'},
    'p39': {'P-arcLpar', 'T17_bmdrt_nested1'},
    'p40': set(),
    'p3branch': {'P-3branch'},
    'pads': {'P-ads'},
}
TRUTH_FAM = {
    'K1': 'V', 'K2': 'V', 'K3': 'V', 'K1W': 'V', 'K1L': 'V',
    'nested1': 'N', 'p03': 'N',
    'RW': 'P', 'arcRL': 'P', 'arc3RL': 'P', 'p39': 'P',
    'p40': 'P', 'p3branch': 'P', 'pads': 'P',
}


def _fam(m):
    if not m:
        return 'None'
    if str(m) == 'T17_bmdrt_nested1':
        return 'P'
    if str(m) == 'T16_bmdrt_nested2':
        return 'N'
    p = str(m).split('-')[0].split('_')[0]
    return p if p in ('V', 'N', 'P', 'X') else 'T'


def load_truth():
    rows = [json.loads(l) for l in open(BANK / 'synth_140_20261220.jsonl',
                                         encoding='utf-8') if l.strip()]
    info = {}
    for r in rows:
        info[r['id']] = dict(circuit=r['circuit'], noise=float(r['noise']))
    return info


def load_oracle():
    """oracle 参考与 routing_eval_140_v2 同源（UNION14 并集池，valid 122）。"""
    d = json.load(open(BANK / 'routing_eval_140_v2.json', encoding='utf-8'))
    out = {}
    for r in d['rows']:
        out[r['id']] = dict(chosen=r.get('oracle_model'),
                            rwp_w=r.get('oracle'),
                            valid=bool(r.get('oracle_ok')))
    return out


def evaluate(path, truth, oracle, verbose=True):
    d = json.load(open(path, encoding='utf-8'))
    res = d.get('results') or d
    ids = sorted(truth)
    rows = []
    for rid in ids:
        v = res.get(rid) or {}
        t = truth[rid]
        ch = v.get('chosen')
        st = v.get('state')
        rw = v.get('rwp_w_chosen')
        o = oracle.get(rid) or {}
        orc = o.get('rwp_w')
        strict = bool(ch in EQUIV[t['circuit']])
        fam_ok = (_fam(ch) == TRUTH_FAM[t['circuit']])
        otol = None
        if rw is not None and orc is not None:
            otol = bool(float(rw) <= max(1.1 * float(orc), float(orc) + 0.1))
        valid = bool(o.get('valid'))
        rows.append(dict(rid=rid, circuit=t['circuit'], chosen=ch, state=st,
                         rwp_w=rw, oracle=orc, strict=strict, fam_ok=fam_ok,
                         otol=otol, valid=valid))
    n = len(rows)
    strict = sum(r['strict'] for r in rows)
    poss = sum(1 for r in rows if EQUIV[r['circuit']])
    fam = sum(r['fam_ok'] for r in rows)
    otol_rows = [r for r in rows if r['otol'] is not None]
    otol = sum(r['otol'] for r in otol_rows)
    vrows = [r for r in rows if r['valid'] and r['otol'] is not None]
    votol = sum(r['otol'] for r in vrows)
    st = Counter(r['state'] for r in rows)
    by_fam = {}
    for tf in ('V', 'N', 'P'):
        sub = [r for r in rows if TRUTH_FAM[r['circuit']] == tf]
        by_fam[tf] = dict(
            n=len(sub), strict=sum(r['strict'] for r in sub),
            strict_possible=sum(1 for r in sub if EQUIV[r['circuit']]),
            fam=sum(r['fam_ok'] for r in sub),
            otol=sum(1 for r in sub if r['otol']),
            A=sum(1 for r in sub if r['state'] == 'A'),
            B=sum(1 for r in sub if r['state'] == 'B'),
            C=sum(1 for r in sub if r['state'] == 'C'))
    out = dict(
        file=str(path), n=n,
        strict=dict(hits=strict, total=n,
                    possible=poss, pct=round(100 * strict / n, 1)),
        family=dict(hits=fam, total=n, pct=round(100 * fam / n, 1)),
        oracle_tol=dict(hits=otol, total=len(otol_rows),
                        pct=round(100 * otol / max(len(otol_rows), 1), 1)),
        oracle_tol_valid=dict(hits=votol, total=len(vrows),
                              pct=round(100 * votol / max(len(vrows), 1), 1)),
        states={k: int(st.get(k, 0)) for k in ('A', 'B', 'C', 'D')},
        by_family=by_fam,
        per_circuit={c: dict(
            n=sum(1 for r in rows if r['circuit'] == c),
            strict=sum(1 for r in rows if r['circuit'] == c and r['strict']),
            chosen=dict(Counter(r['chosen'] for r in rows if r['circuit'] == c)))
            for c in EQUIV},
        rows=rows,
    )
    if verbose:
        print('=' * 78)
        print(path)
        print(f"  n={n}  strict_topology={strict}/{n} ({100*strict/n:.1f}%)"
              f"  [可命中上限 {poss}]  family={fam}/{n} ({100*fam/n:.1f}%)")
        print(f"  oracle_tol={otol}/{len(otol_rows)} ({100*otol/max(len(otol_rows),1):.1f}%)"
              f"  oracle_tol_valid={votol}/{len(vrows)} ({100*votol/max(len(vrows),1):.1f}%)")
        print('  states:', out['states'])
        for tf in ('V', 'N', 'P'):
            print('   ', tf, by_fam[tf])
        for c in EQUIV:
            if c in ('p40',):
                continue
            pc = out['per_circuit'][c]
            if pc['chosen']:
                top = Counter({k: v for k, v in pc['chosen'].items()}).most_common(3)
                print(f"    {c:9s} {pc['strict']}/{pc['n']}  {top}")
    return out


if __name__ == '__main__':
    truth = load_truth()
    oracle = load_oracle()
    for f in sys.argv[1:]:
        evaluate(f, truth, oracle)
