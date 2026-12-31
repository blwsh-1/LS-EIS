# -*- coding: utf-8 -*-
"""Q3：合成 140 条真值分层标签（2027-01-01，纯离线、无需拟合）。

五类主标签 + 一个库缺口标记（按评审 Q3 口径）：
  identifiable_truth      真值模型库内存在、未被门控拒、参数不在边界/窗口限制、无别名歧义
  boundary_truth          真值参数贴/越当前库模型边界（取 synth_truth_bounds_audit 新口径）
  window_limited_truth    真值 Q 接近频率窗下界（new.q_near 非空）
  topology_ambiguous_truth 真值拓扑在 universe 内有多个结构等价但参数化不同的模型（如 p39:
                          P-arcLpar / T17_bmdrt_nested1；历史模板不计）
  gate_rejected_truth     所有库内等价真值模型在当前门控下均被硬门剔除（取
                          x_integrated_eval.json 的 fits hard）
  no_library_model        库内无对应拓扑（p40，单独列出，不进主 strict 分母）

优先级：no_library_model > gate_rejected_truth > boundary_truth >
        window_limited_truth > topology_ambiguous_truth > identifiable_truth

输出：research/synth_bank/synth_truth_labels.json
"""
from __future__ import annotations

import json
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
BANK = ROOT / 'research' / 'synth_bank'
OUT = BANK / 'synth_truth_labels.json'


def _load_json(p, default=None):
    try:
        return json.loads(Path(p).read_text(encoding='utf-8'))
    except Exception:
        return default if default is not None else {}


def build():
    rows = [json.loads(l) for l in open(BANK / 'synth_140_20261220.jsonl',
                                         encoding='utf-8') if l.strip()]
    bounds = _load_json(BANK / 'synth_truth_bounds_audit.json', {})
    brows = {r['id']: r for r in (bounds.get('rows') or [])}
    eq = _load_json(BANK / 'equiv_audit.json', {})
    tc = (eq.get('truth_circuits') or {})
    xi = _load_json(BANK / 'x_integrated_eval.json', {})
    xres = (xi.get('results') or {})
    out = {}
    for r in rows:
        rid, c = r['id'], r['circuit']
        _tc = tc.get(c) or {}
        matches = list(_tc.get('in_universe') or _tc.get('library_matches') or [])
        br = brows.get(rid) or {}
        new = br.get('new') or {}
        label = 'identifiable_truth'
        why = []
        if not matches:
            label = 'no_library_model'
            why.append('库内无结构等价模型')
        else:
            # 门控拒：所有库内等价真值模型都 hard 非空或被跳过
            xr = xres.get(rid) or {}
            fits = xr.get('fits') or {}
            seen = [m for m in matches if m in fits]
            if seen and all(
                    bool((fits[m].get('hard') or []))
                    or bool(fits[m].get('skipped'))
                    for m in seen):
                label = 'gate_rejected_truth'
                hard_map = {m: (fits[m].get('hard') or [])[:2] for m in seen}
                why.append(f'等价真值模型全部被硬门剔除: {hard_map}')
            elif new.get('out'):
                label = 'boundary_truth'
                why.append('; '.join(new.get('out')[:2]))
            elif new.get('q_near'):
                label = 'window_limited_truth'
                why.append('; '.join(new.get('q_near')[:2]))
            elif len(matches) > 1:
                label = 'topology_ambiguous_truth'
                why.append('库内多个结构等价参数化: ' + ','.join(matches))
        out[rid] = dict(circuit=c, label=label, why=why,
                        library_matches=matches)
    cnt = Counter(v['label'] for v in out.values())
    res = dict(
        meta=dict(generated='2027-01-01',
                  script='research/tools/synth_truth_labels.py',
                  priority='no_library_model > gate_rejected_truth > '
                           'boundary_truth > window_limited_truth > '
                           'topology_ambiguous_truth > identifiable_truth',
                  sources=['synth_140_20261220.jsonl'],
                  counts=dict(cnt)),
        labels=out,
    )
    OUT.write_text(json.dumps(res, ensure_ascii=False, indent=1),
                   encoding='utf-8')
    return res


if __name__ == '__main__':
    res = build()
    print('counts:', res['meta']['counts'])
    for k, v in res['labels'].items():
        if v['label'] != 'identifiable_truth':
            pass
    by = {}
    for k, v in res['labels'].items():
        by.setdefault(v['label'], []).append(k)
    for lab, ids in sorted(by.items()):
        print(lab, len(ids), ids[:8])
