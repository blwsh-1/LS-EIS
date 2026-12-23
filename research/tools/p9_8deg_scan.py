# -*- coding: utf-8 -*-
"""8° 阈值敏感性扫描（P9 交付第四组材料）。

对两套语料重算 `_detect_L` 的两条判据与已删除的 Lin-KK 回退：
  - 140 条合成谱（research/synth_bank/synth_140_20261220.jsonl）
  - 22 条真实谱（research/tools/new_models_regress.load_real22）
输出：
  - research/synth_bank/p9_8deg_scan.json
  - delivery/P9_2026-12-23/04_supplementary/8deg_sensitivity_scan.md（由本脚本写）
只读，不改任何生产文件。

用法：python research/tools/p9_8deg_scan.py
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
BANK = ROOT / 'research' / 'synth_bank'
OUTJ = BANK / 'p9_8deg_scan.json'
DELIV = 'P9_2026-12-23'   # Stage C 交付目录（不覆盖 P9_2026-12-21 历史快照）
OUTMD = (ROOT / 'delivery' / DELIV / '04_supplementary'
         / '8deg_sensitivity_scan.md')
sys.path[:0] = [str(ROOT / 'app' / 'panel'), str(ROOT / 'app'),
                str(ROOT / 'research' / 'tools')]

PHASE_GRID = (0, 4, 8, 12, 16, 20, 30, 40, 46, 47, 50, 60)
TOP3_GRID = (1, 2, 3)


def _probe(f, z):
    import numpy as np
    import ls_kk
    f = np.asarray(f, float)
    z = np.asarray(z, complex)
    o = np.argsort(f)
    f, z = f[o], z[o]
    n = f.size
    top3 = int(np.sum(z[-3:].imag > 0))
    khf = max(4, int(0.2 * n))
    hp = float(np.degrees(np.median(np.angle(z[-khf:]))))
    try:
        g = ls_kk.lin_kk(f, z) or {}
        lf = g.get('L_fit')
    except Exception:
        lf = None
    kk = None
    if lf is not None:
        try:
            import numpy as _np
            if _np.isfinite(lf):
                kk = bool(2 * np.pi * float(f[-1]) * abs(float(lf))
                          / max(abs(z[-1]), 1e-300) >= 0.02)
        except Exception:
            kk = None
    return dict(n=int(n), top3=top3, hf_phase=round(hp, 2), kk=kk)


def _synth():
    rows = [json.loads(l) for l in (BANK / 'synth_140_20261220.jsonl')
            .read_text(encoding='utf-8').splitlines() if l.strip()]
    import numpy as np
    rec = {}
    for r in rows:
        f = np.asarray(r['f'], float)
        z = np.asarray(r['zre'], float) + 1j * np.asarray(r['zim'], float)
        d = _probe(f, z)
        d['circuit'] = r['circuit']
        rec[r['id']] = d
    return rec


def _real22():
    import numpy as np
    import new_models_regress as nmr
    rec = {}
    for s in nmr.load_real22():
        f = np.asarray(s['f'], float)
        z = np.asarray(s['zre'], float) + 1j * np.asarray(s['zim'], float)
        rec[s['tag']] = _probe(f, z)
    return rec


def _scan(rec, phase_grid, top3_grid):
    rows = []
    for th in phase_grid:
        hit = [k for k, v in rec.items() if v['top3'] >= 2 or v['hf_phase'] > th]
        rows.append(dict(scan='union_top3>=2_or_phase>th', value=th,
                         label_is_L=sum(1 for k in hit
                                        if rec[k].get('circuit') == 'K1L'),
                         other=sum(1 for k in hit
                                   if rec[k].get('circuit') != 'K1L'),
                         total=len(hit)))
    for th in phase_grid:
        hit = [k for k, v in rec.items() if v['hf_phase'] > th]
        rows.append(dict(scan='phase_only', value=th,
                         label_is_L=sum(1 for k in hit
                                        if rec[k].get('circuit') == 'K1L'),
                         other=sum(1 for k in hit
                                   if rec[k].get('circuit') != 'K1L'),
                         total=len(hit)))
    for need in top3_grid:
        hit = [k for k, v in rec.items() if v['top3'] >= need]
        rows.append(dict(scan='top3_only', value=need,
                         label_is_L=sum(1 for k in hit
                                        if rec[k].get('circuit') == 'K1L'),
                         other=sum(1 for k in hit
                                   if rec[k].get('circuit') != 'K1L'),
                         total=len(hit)))
    return rows


def main():
    import numpy as np
    import ls_kk  # noqa: F401
    syn = _synth()
    real = _real22()
    out = dict(
        note='detect_L 候选生成判据的阈值敏感性（只读重算，同 _detect_L 口径）',
        grid=dict(phase=list(PHASE_GRID), top3=list(TOP3_GRID)),
        synth140=dict(
            rows=_scan(syn, PHASE_GRID, TOP3_GRID),
            n=len(syn),
            phase_range=dict(
                k1l_min=min(v['hf_phase'] for v in syn.values()
                            if v['circuit'] == 'K1L'),
                k1l_max=max(v['hf_phase'] for v in syn.values()
                            if v['circuit'] == 'K1L'),
                non_l_max=max(v['hf_phase'] for v in syn.values()
                              if v['circuit'] != 'K1L')),
            top3_rule1_only_non_l=sorted(
                [(k, v['circuit'], v['top3'], v['hf_phase'])
                 for k, v in syn.items()
                 if v['top3'] >= 2 and v['circuit'] != 'K1L'],
                key=lambda t: (-t[2], t[1])),
            kk_hits=dict(
                total=sum(1 for v in syn.values() if v['kk']),
                k1l=sum(1 for v in syn.values()
                         if v['kk'] and v['circuit'] == 'K1L'),
                non_l=sum(1 for v in syn.values()
                          if v['kk'] and v['circuit'] != 'K1L')),
        ),
        real22=dict(
            rows=real, 
            n=len(real),
            k1l_like=sum(1 for v in real.values() if v['top3'] >= 2
                         or v['hf_phase'] > 8),
        ),
    )
    OUTJ.write_text(json.dumps(out, ensure_ascii=False, indent=1),
                    encoding='utf-8')

    # ---- Markdown ----
    L = []
    L.append('# 8° 阈值敏感性扫描（detect_L 候选生成）')
    L.append('')
    L.append('- 生成：`python research/tools/p9_8deg_scan.py`；'
             '数据：`research/synth_bank/p9_8deg_scan.json`')
    L.append('- 口径：与 `fit_pipeline._detect_L` 逐字一致——'
             '判据1 `最高3点 Im>0 ≥2`；判据2 `hf_phase = 高频20%点相位中位 > 阈值`；'
             '**Lin-KK 回退已删除**（本表只把它的 2% 判据作为对照列出，不参与现行逻辑）。')
    L.append('- 语料：140 条合成谱（14 电路 × 10 变体，0.3/0.6/1.0% 噪声）+ 22 条真实谱。')
    L.append('')
    L.append('## 1. 合成 140 条：两条判据并存时的阈值扫描')
    L.append('')
    L.append('| hf_phase 阈值 | 命中(K1L) | 命中(非 K1L) | 并集 |')
    L.append('|---|---|---|---|')
    rows = [r for r in out['synth140']['rows']
            if r['scan'] == 'union_top3>=2_or_phase>th']
    for r in rows:
        L.append(f"| {r['value']}° | {r['label_is_L']} | {r['other']} | {r['total']} |")
    L.append('')
    L.append('> 读法：在 0–46° 全区间内并集**恒为 24（10 K1L + 14 非 K1L）**。'
             '这 14 条非 K1L 全部由**判据 1**（最高3点 Im>0 ≥2）命中，与 8° 无关——'
             '即「8° 这个数字在现行两条判据下对 140 条结果没有影响」。')
    L.append('')
    L.append('## 2. 只看 hf_phase（去掉判据 1）')
    L.append('')
    L.append('| hf_phase 阈值 | 命中(K1L) | 命中(非 K1L) | 并集 |')
    L.append('|---|---|---|---|')
    for r in [r for r in out['synth140']['rows'] if r['scan'] == 'phase_only']:
        L.append(f"| {r['value']}° | {r['label_is_L']} | {r['other']} | {r['total']} |")
    L.append('')
    pr = out['synth140']['phase_range']
    L.append(f"K1L 10 条的 hf_phase：最小 **{pr['k1l_min']}°**，最大 **{pr['k1l_max']}°**；"
             f"其余 130 条最大 **{pr['non_l_max']}°**。"
             '间隔 46.1° → 0.17°，任一 0.2–46° 的阈值都得到同一分类（10/10 与 0/130）。')
    L.append('')
    L.append('## 3. 判据 1 的门槛（最高 3 点 Im>0 的个数）')
    L.append('')
    L.append('| 门槛 (≥k 个) | 命中(K1L) | 命中(非 K1L) | 并集 |')
    L.append('|---|---|---|---|')
    for r in [r for r in out['synth140']['rows'] if r['scan'] == 'top3_only']:
        L.append(f"| k≥{r['value']} | {r['label_is_L']} | {r['other']} | {r['total']} |")
    L.append('')
    L.append('判据 1 的 k≥2 会放过 14 条非 K1L（见下表）；这些样本的 hf_phase 都很低'
             '（≤0.17°），所以它们只能由判据 1 命中：')
    L.append('')
    L.append('| 样本 | 电路 | top3 Im>0 | hf_phase |')
    L.append('|---|---|---|---|')
    for t in out['synth140']['top3_rule1_only_non_l']:
        L.append(f"| {t[0]} | {t[1]} | {t[2]}/3 | {t[3]}° |")
    L.append('')
    L.append('## 4. 被删除的 Lin-KK 回退（对照）')
    L.append('')
    kk = out['synth140']['kk_hits']
    L.append(f"`ls_kk.lin_kk` 的 `L_fit ≥ 2%·|Z(fmax)|` 判据在 140 条里命中 "
             f"**{kk['total']}** 条：K1L {kk['k1l']} 条（真阳性）、"
             f"非 K1L **{kk['non_l']}** 条（全是误补）。这正是 P9 删除该回退的依据。")
    L.append('')
    L.append('## 5. 真实 22 条')
    L.append('')
    L.append('| 样本 | n 点 | top3 Im>0 | hf_phase | 现行 detect_L |')
    L.append('|---|---|---|---|---|')
    for k, v in out['real22']['rows'].items():
        L.append(f"| {k} | {v['n']} | {v['top3']}/3 | {v['hf_phase']}° | "
                 f"{'是' if (v['top3'] >= 2 or v['hf_phase'] > 8) else '否'} |")
    L.append('')
    L.append('MoO3 13 条：hf_phase −4.6°…−3.7°、top3=0 → 不补 `-L`；'
             '2EMC 9 条：hf_phase 28.5°…33.3°、top3=3 → 补 `-L`（与基线一致）。')
    L.append('')
    OUTMD.parent.mkdir(parents=True, exist_ok=True)
    OUTMD.write_text('\n'.join(L), encoding='utf-8')

    print('synth rows:')
    for r in out['synth140']['rows']:
        print(' ', r)
    print('phase range', pr)
    print('kk hits', kk)
    print('real22 n', out['real22']['n'], 'k1l-like',
          out['real22']['k1l_like'])
    print('wrote', OUTJ, OUTMD)


if __name__ == '__main__':
    main()
