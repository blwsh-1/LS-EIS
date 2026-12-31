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


def load_equiv_audit():
    """结构等价审计（equiv_audit.json）：模型 → 规范结构类；真值 → 库内匹配。"""
    try:
        d = json.load(open(BANK / 'equiv_audit.json', encoding='utf-8'))
    except Exception:
        return {}, {}
    cls = {}
    for g in d.get('duplicate_groups') or []:
        for m in g.get('models') or []:
            cls[m] = g.get('canonical')
    tm = {}
    for k, v in (d.get('truth_circuits') or {}).items():
        tm[k] = list(v.get('in_universe') or v.get('library_matches') or [])
    return cls, tm


def load_labels():
    """Q3 真值分层标签（synth_truth_labels.json），不存在时返回 {}。"""
    try:
        d = json.load(open(BANK / 'synth_truth_labels.json', encoding='utf-8'))
        return {k: v.get('label') for k, v in (d.get('labels') or {}).items()}
    except Exception:
        return {}


def _cls_of(m, cls):
    return cls.get(m, m)


def evaluate(path, truth, oracle, verbose=True, labels=None):
    d = json.load(open(path, encoding='utf-8'))
    res = d.get('results') or d
    ids = sorted(truth)
    cls, tm = load_equiv_audit()
    if labels is None:
        labels = load_labels()
    rows = []
    for rid in ids:
        v = res.get(rid) or {}
        t = truth[rid]
        ch = v.get('chosen')
        st = v.get('state')
        rw = v.get('rwp_w_chosen')
        o = oracle.get(rid) or {}
        orc = o.get('rwp_w')
        oc = o.get('chosen')
        strict = bool(ch in EQUIV[t['circuit']])
        matches = tm.get(t['circuit']) or sorted(EQUIV[t['circuit']])
        named = bool(ch is not None and ch == (matches[0] if matches else None))
        fam_ok = (_fam(ch) == TRUTH_FAM[t['circuit']])
        otol = None
        if rw is not None and orc is not None:
            otol = bool(float(rw) <= max(1.1 * float(orc), float(orc) + 0.1))
        same_top = (bool(_cls_of(ch, cls) == _cls_of(oc, cls))
                    if (ch and oc) else None)
        valid = bool(o.get('valid'))
        rows.append(dict(rid=rid, circuit=t['circuit'], chosen=ch, state=st,
                         rwp_w=rw, oracle=orc, oracle_chosen=oc,
                         strict=strict, strict_named=named, fam_ok=fam_ok,
                         oracle_best_topology=same_top, otol=otol, valid=valid,
                         label=labels.get(rid)))
    n = len(rows)
    strict = sum(r['strict'] for r in rows)
    named = sum(r['strict_named'] for r in rows)
    poss = sum(1 for r in rows if EQUIV[r['circuit']])
    fam = sum(r['fam_ok'] for r in rows)
    otol_rows = [r for r in rows if r['otol'] is not None]
    otol = sum(r['otol'] for r in otol_rows)
    vrows = [r for r in rows if r['valid'] and r['otol'] is not None]
    votol = sum(r['otol'] for r in vrows)
    best_rows = [r for r in rows if r['oracle_best_topology'] is not None]
    best = sum(r['oracle_best_topology'] for r in best_rows)
    vbest_rows = [r for r in best_rows if r['valid']]
    vbest = sum(r['oracle_best_topology'] for r in vbest_rows)
    # oracle 容差内但拓扑不同（非 oracle 最优拓扑）
    diff_topo = sum(1 for r in otol_rows
                    if r['otol'] and not r['oracle_best_topology'])
    # 按真值标签分组（Q3）
    by_label = {}
    for r in rows:
        lb = r['label'] or 'unknown'
        g = by_label.setdefault(lb, dict(n=0, strict=0, strict_named=0,
                                         otol=0, otol_n=0, A=0, B=0, C=0, D=0))
        g['n'] += 1
        g['strict'] += int(r['strict'])
        g['strict_named'] += int(r['strict_named'])
        g['otol'] += int(bool(r['otol']))
        g['otol_n'] += int(r['otol'] is not None)
        if r['state'] in ('A', 'B', 'C', 'D'):
            g[r['state']] += 1
    ident = [r for r in rows if r['label'] == 'identifiable_truth']
    idn = len(ident)
    id_strict = sum(1 for r in ident if r['strict'])
    id_named = sum(1 for r in ident if r['strict_named'])
    id_otol = sum(1 for r in ident if r['otol'])
    id_otol_n = sum(1 for r in ident if r['otol'] is not None)
    st = Counter(r['state'] for r in rows)
    by_fam = {}
    for tf in ('V', 'N', 'P'):
        sub = [r for r in rows if TRUTH_FAM[r['circuit']] == tf]
        by_fam[tf] = dict(
            n=len(sub), strict=sum(r['strict'] for r in sub),
            strict_named=sum(r['strict_named'] for r in sub),
            strict_possible=sum(1 for r in sub if EQUIV[r['circuit']]),
            fam=sum(r['fam_ok'] for r in sub),
            otol=sum(1 for r in sub if r['otol']),
            best_topo=sum(1 for r in sub if r['oracle_best_topology']),
            A=sum(1 for r in sub if r['state'] == 'A'),
            B=sum(1 for r in sub if r['state'] == 'B'),
            C=sum(1 for r in sub if r['state'] == 'C'))
    out = dict(
        file=str(path), n=n,
        strict=dict(hits=strict, total=n,
                    possible=poss, pct=round(100 * strict / n, 1)),
        strict_named=dict(hits=named, total=n, pct=round(100 * named / n, 1)),
        equivalent_topology=dict(hits=strict, total=n, possible=poss,
                                 pct=round(100 * strict / n, 1),
                                 note='与 strict 同口径（EQUIV 为结构等价类）；'
                                      'strict_named 才要求规范库名本身'),
        family=dict(hits=fam, total=n, pct=round(100 * fam / n, 1)),
        oracle_tol=dict(hits=otol, total=len(otol_rows),
                        pct=round(100 * otol / max(len(otol_rows), 1), 1)),
        oracle_tol_valid=dict(hits=votol, total=len(vrows),
                              pct=round(100 * votol / max(len(vrows), 1), 1)),
        oracle_best_topology=dict(
            hits=best, total=len(best_rows),
            pct=round(100 * best / max(len(best_rows), 1), 1),
            valid_hits=vbest, valid_total=len(vbest_rows),
            valid_pct=round(100 * vbest / max(len(vbest_rows), 1), 1)),
        oracle_tol_diff_topology=diff_topo,
        labels=dict(by_label=by_label,
                    identifiable=dict(
                        n=idn, strict=id_strict, strict_named=id_named,
                        strict_pct=round(100 * id_strict / max(idn, 1), 1),
                        strict_named_pct=round(100 * id_named / max(idn, 1), 1),
                        otol=id_otol, otol_n=id_otol_n,
                        otol_pct=round(100 * id_otol / max(id_otol_n, 1), 1))),
        states={k: int(st.get(k, 0)) for k in ('A', 'B', 'C', 'D')},
        by_family=by_fam,
        per_circuit={c: dict(
            n=sum(1 for r in rows if r['circuit'] == c),
            strict=sum(1 for r in rows if r['circuit'] == c and r['strict']),
            strict_named=sum(1 for r in rows if r['circuit'] == c
                             and r['strict_named']),
            chosen=dict(Counter(r['chosen'] for r in rows if r['circuit'] == c)))
            for c in EQUIV},
        rows=rows,
    )
    if verbose:
        print('=' * 78)
        print(path)
        print(f"  n={n}  strict_topology={strict}/{n} ({100*strict/n:.1f}%)"
              f"  [可命中上限 {poss}]  strict_named={named}/{n}"
              f"  family={fam}/{n} ({100*fam/n:.1f}%)")
        print(f"  oracle_best_topology={best}/{len(best_rows)}"
              f" ({100*best/max(len(best_rows),1):.1f}%)"
              f"  valid={vbest}/{len(vbest_rows)}"
              f"  oracle_tol={otol}/{len(otol_rows)}"
              f" ({100*otol/max(len(otol_rows),1):.1f}%)"
              f"  tol_diff_topo={diff_topo}")
        print(f"  oracle_tol_valid={votol}/{len(vrows)}"
              f" ({100*votol/max(len(vrows),1):.1f}%)")
        print(f"  identifiable_truth: n={idn} strict={id_strict}"
              f" ({100*id_strict/max(idn,1):.1f}%) named={id_named}")
        print('  labels:', {k: v['n'] for k, v in sorted(by_label.items())})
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
        evaluate(f, truth, oracle, labels=load_labels())
