# -*- coding: utf-8 -*-
"""Stage D4 图：KK/DRT 汇总、DRT 峰位图、截断敏感性图（读 JSON，不重算）。

运行（需 matplotlib 的环境）：
  D:/dmdrt/env/Scripts/python.exe research/tools/moo3_d4_plots.py
输出：research/reports/moo3_d4_figures/*.png
"""
from __future__ import annotations

import json
from pathlib import Path

import matplotlib
matplotlib.use('Agg')
import matplotlib.pyplot as plt
import numpy as np

ROOT = Path(__file__).resolve().parents[2]
BANK = ROOT / 'research' / 'synth_bank'
FIG = ROOT / 'research' / 'reports' / 'moo3_d4_figures'
FIG.mkdir(parents=True, exist_ok=True)
plt.rcParams['font.sans-serif'] = ['Microsoft YaHei', 'SimHei', 'DejaVu Sans']
plt.rcParams['axes.unicode_minus'] = False
plt.rcParams['figure.dpi'] = 120

SCHEMES = [('orig', '原窗'), ('drop_lo1', '去低1'), ('drop_lo2', '去低2'),
           ('drop_lo3', '去低3'), ('drop_hi3', '去高3'), ('drop_hi6', '去高6')]


def short(tag):
    return tag.replace('MoO3-', '')


def fig1(light):
    sp = light['spectra']
    tags = list(sp)
    x = np.arange(len(tags))
    low = [100 * sp[t]['kk']['rms_clean']['low'] for t in tags]
    mid = [100 * sp[t]['kk']['rms_clean']['mid'] for t in tags]
    high = [100 * sp[t]['kk']['rms_clean']['high'] for t in tags]
    out = [100 * sp[t]['drt']['outside_rp_frac'] for t in tags]
    nsup = [sp[t]['drt']['n_supported'] for t in tags]
    fig, axes = plt.subplots(2, 1, figsize=(11, 7), sharex=True)
    ax = axes[0]
    w = 0.27
    ax.bar(x - w, low, w, label='KK 低频残差', color='#d95f02')
    ax.bar(x, mid, w, label='KK 中段残差', color='#1b9e77')
    ax.bar(x + w, high, w, label='KK 高频残差', color='#7570b3')
    ax.axhline(5.0, color='k', ls='--', lw=0.8, label='5% 阈值')
    ax.set_ylabel('Lin-KK 相对残差 RMS (%)')
    ax.set_title('MoO3 14 条谱：Lin-KK 分频段残差（上）与 DRT 窗外 Rp 占比（下）')
    ax.legend(fontsize=8, ncol=4)
    ax = axes[1]
    ax.bar(x, out, color=['#b2182b' if o >= 50 else '#2166ac' for o in out])
    for i, (o, n) in enumerate(zip(out, nsup)):
        ax.text(i, o + 1.5, 'nsup=%d' % n, ha='center', va='bottom', fontsize=7)
    ax.set_ylim(0, 118)
    ax.set_ylabel('DRT 窗外/贴边 Rp 占比 (%)')
    ax.set_xticks(x)
    ax.set_xticklabels([short(t) for t in tags], rotation=45, ha='right', fontsize=8)
    fig.tight_layout()
    p = FIG / 'fig1_kk_drt_summary.png'
    fig.savefig(p)
    plt.close(fig)
    print('wrote', p)


def fig2(light):
    sp = light['spectra']
    tags = list(sp)
    fig, ax = plt.subplots(figsize=(10, 6.5))
    for i, t in enumerate(tags):
        for pk in sp[t]['drt']['peaks']:
            if pk['window_edge'] or pk['outside_window']:
                col, mk = '#d95f02', 'v'
            elif pk['supported']:
                col, mk = '#1b9e77', 'o'
            else:
                col, mk = '#7570b3', 's'
            ax.scatter(pk['tau'], i, s=30 + 350 * pk['frac_rp'], c=col,
                       marker=mk, alpha=0.85, edgecolors='k', linewidths=0.4,
                       label=None)
    ax.set_xscale('log')
    ax.axvline(1.0 / (2 * np.pi * 0.1), color='#b2182b', ls='--', lw=1.2)
    ax.text(1.0 / (2 * np.pi * 0.1) * 1.15, len(tags) - 0.5,
            '窗口上限 τ_max=1.59 s\n(f_min=0.1 Hz)', color='#b2182b',
            fontsize=8, va='top')
    ax.set_yticks(range(len(tags)))
    ax.set_yticklabels([short(t) for t in tags], fontsize=8)
    ax.set_xlabel('DRT 峰 τ (s)   [面积∝峰阻占比；红虚线右侧 = 窗外]')
    ax.set_title('MoO3 14 条谱 DRT 峰位图（cv1se）')
    from matplotlib.lines import Line2D
    h = [Line2D([0], [0], marker='v', color='w', markerfacecolor='#d95f02',
                label='窗外/贴边', markersize=8),
         Line2D([0], [0], marker='o', color='w', markerfacecolor='#1b9e77',
                label='受支持内部峰', markersize=8),
         Line2D([0], [0], marker='s', color='w', markerfacecolor='#7570b3',
                label='未受支持/窗内非峰', markersize=8)]
    ax.legend(handles=h, fontsize=8, loc='lower right')
    fig.tight_layout()
    p = FIG / 'fig2_drt_peaks.png'
    fig.savefig(p)
    plt.close(fig)
    print('wrote', p)


def fig3(fits):
    res = fits['results']
    tags = list(json.loads((BANK / 'moo3_d4_light.json')
                           .read_text(encoding='utf-8'))['spectra'])
    names = [s for s, _ in SCHEMES]
    for kind in ('V', 'AUTO'):
        fig, ax = plt.subplots(figsize=(10.5, 5.5))
        cmap = plt.get_cmap('tab10')
        for i, t in enumerate(tags):
            ys = []
            for n in names:
                r = res.get('%s|%s|%s' % (n, t, kind)) or {}
                ys.append(r.get('rwp_w_chosen'))
            ax.plot(range(len(names)), ys, marker='o', ms=3, lw=1.0,
                    color=cmap(i % 10), label=short(t) if i < 10 else None)
        ax.set_xticks(range(len(names)))
        ax.set_xticklabels([lab for _, lab in SCHEMES], fontsize=8)
        ax.set_yscale('log')
        ax.set_ylabel('chosen Rwp_w (%)')
        ax.set_title('MoO3 14 条谱：频段截断下 %s 路径 chosen Rwp（对数轴）' % kind)
        ax.legend(fontsize=6.5, ncol=2, loc='upper left')
        ax.grid(alpha=0.25)
        fig.tight_layout()
        p = FIG / ('fig3_trunc_%s_rwp.png' % kind)
        fig.savefig(p)
        plt.close(fig)
        print('wrote', p)


def fig4(light, spec):
    # 环氧化-0.7V：DRT 峰 + KK 分频段
    v = light['spectra']['MoO3-环氧化-0.7V']
    dr = v['drt']
    fig, axes = plt.subplots(1, 2, figsize=(10.5, 4.2))
    ax = axes[0]
    taus = [p['tau'] for p in dr['peaks']]
    fr = [100 * p['frac_rp'] for p in dr['peaks']]
    cols = ['#d95f02' if (p['window_edge'] or p['outside_window'])
            else ('#1b9e77' if p['supported'] else '#7570b3')
            for p in dr['peaks']]
    ax.bar(range(len(taus)), fr, color=cols)
    for i, p in enumerate(dr['peaks']):
        ax.text(i, fr[i] + 2, 'τ=%.3g s\nf=%.4g Hz\n%s' % (
            p['tau'], p['f'], '窗外/贴边' if p['window_edge'] else '窗内'),
                ha='center', fontsize=7)
    ax.set_xticks(range(len(taus)))
    ax.set_xticklabels(['峰%d' % (i + 1) for i in range(len(taus))])
    ax.set_ylim(0, 118)
    ax.set_ylabel('峰阻占 Rp (%)')
    ax.set_title('环氧化-0.7V DRT (cv1se): Rp=%.0f Ω, n_sup=%d, 窗外=%.1f%%'
                 % (dr['rp'], dr['n_supported'], 100 * dr['outside_rp_frac']))
    ax = axes[1]
    kk = v['kk']
    b = kk['rms_clean']
    ax.bar(['低频', '中段', '高频'],
           [100 * b['low'], 100 * b['mid'], 100 * b['high']],
           color=['#d95f02', '#1b9e77', '#7570b3'])
    for i, val in enumerate([100 * b['low'], 100 * b['mid'], 100 * b['high']]):
        ax.text(i, val + 0.1, '%.2f%%' % val, ha='center', fontsize=8)
    ax.axhline(5, color='k', ls='--', lw=0.8)
    ax.set_ylim(0, max(6, 1.25 * 100 * max(b['low'], b['mid'], b['high'])))
    ax.set_ylabel('Lin-KK 相对残差 RMS (%)')
    ax.set_title('KK: ok, μ=%.2f, 中段 %.2f%%, 相位残差 %.2f°(系统)'
                 % (kk['mu'] or 0, 100 * kk['rms_clean']['mid'],
                    (kk['phase_resid'] or {}).get('rms_deg', 0)))
    fig.tight_layout()
    p = FIG / 'fig4_epox07.png'
    fig.savefig(p)
    plt.close(fig)
    print('wrote', p)


def main():
    light = json.loads((BANK / 'moo3_d4_light.json').read_text(encoding='utf-8'))
    fig1(light)
    fig2(light)
    fig4(light, None)
    fp = BANK / 'moo3_d4_fits.json'
    if fp.exists():
        fig3(json.loads(fp.read_text(encoding='utf-8')))


if __name__ == '__main__':
    main()
