# -*- coding: utf-8 -*-
"""Stage D4：从 moo3_d4_light/fits/special.json 生成报告用 Markdown 表格。

用法：python research/tools/moo3_d4_report_tables.py [--out research/reports/moo3_d4_tables.md]
"""
from __future__ import annotations

import argparse
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
BANK = ROOT / 'research' / 'synth_bank'
SCHEMES = [('orig', '原窗 0.1–100k'), ('drop_lo1', '去最低1点'),
           ('drop_lo2', '去最低2点'), ('drop_lo3', '去最低3点'),
           ('drop_hi3', '去最高3点'), ('drop_hi6', '去最高6点')]


def load(name):
    p = BANK / name
    return json.loads(p.read_text(encoding='utf-8')) if p.exists() else None


def pct(x, nd=2):
    return '-' if x is None else ('%.' + str(nd) + 'f') % (100.0 * x)


def table_a(light):
    sp = light['spectra']
    out = ['| 谱 | KK | μ | 中段% | 低频% | 高频% | 相位°(系统) | f_min–f_max | n | f_peak | 尾开 y0/ymax | Rp(Ω) | DRT 峰/支持/贴边 | 窗外Rp% |',
           '|---|---|---|---|---|---|---|---|---|---|---|---|---|---|']
    for tag, v in sp.items():
        kk = v['kk']
        pr = kk['phase_resid'] or {}
        dr = v['drt']
        out.append('| %s | %s | %s | %s | %s | %s | %s(%s) | %.3g–%.3g | %d | %.3g | %.2f | %.0f | %d/%d/%d | %s |' % (
            tag, kk['status'], ('%.2f' % kk['mu']) if kk['mu'] is not None else '-',
            pct(kk['rms_clean']['mid']), pct(kk['rms_clean']['low']),
            pct(kk['rms_clean']['high']),
            ('%.2f' % pr.get('rms_deg')) if pr.get('rms_deg') is not None else '-',
            '是' if pr.get('systematic') else '否',
            v['f_min'], v['f_max'], v['n'], v['f_peak_hz'],
            v['band_evidence'].get('tail_open_ratio') or 0,
            dr['rp'], dr['n_peaks'], dr['n_supported'], dr['n_window_edge'],
            pct(dr['outside_rp_frac'], 1)))
    return '\n'.join(out)


def table_drt_peaks(light):
    sp = light['spectra']
    out = ['| 谱 | τ(s) | f(Hz) | 峰阻占比% | 贴边 | 受支持 | λ敏感性 |', '|---|---|---|---|---|---|---|']
    for tag, v in sp.items():
        for p in v['drt']['peaks']:
            out.append('| %s | %.3g | %.4g | %.1f | %s | %s | %s |' % (
                tag, p['tau'], p['f'], 100 * p['frac_rp'],
                '是' if p['window_edge'] else '否',
                '是' if p['supported'] else '否',
                '%s(%s)' % (p['lambda_sensitivity'], p['sensitivity_detail'])))
    return '\n'.join(out)


def table_trunc_light(light):
    tr = light['trunc']
    tags = list(light['spectra'])
    out = []
    out.append('| 方案 | n | KK ok | 中段%最大 | 窗外Rp%中位 | n_supported 分布(0/1/2+) |')
    out.append('|---|---|---|---|---|---|')
    from collections import Counter
    for name, lab in SCHEMES:
        ks = [tr[name][t]['kk'] for t in tags]
        ds = [tr[name][t]['drt'] for t in tags]
        c = Counter(d['n_supported'] for d in ds)
        out.append('| %s | %d | %d/14 | %s | %s | %d/%d/%d |' % (
            name, tr[name][tags[0]]['n'],
            sum(1 for k in ks if k['status'] == 'ok'),
            pct(max(k['rms_clean']['mid'] for k in ks)),
            pct(sorted(d['outside_rp_frac'] for d in ds)[len(ds) // 2], 1),
            c.get(0, 0), c.get(1, 0), c.get(2, 0) + c.get(3, 0)))
    return '\n'.join(out)


def table_trunc_fits(fits, kind):
    res = fits['results']
    tags = list(light_tags(fits))
    out = ['| 谱 | ' + ' | '.join('%s chosen[state]' % n for n, _ in SCHEMES) + ' |',
           '|---|' + '---|' * len(SCHEMES)]
    for tag in tags:
        row = []
        for name, _ in SCHEMES:
            r = res.get('%s|%s|%s' % (name, tag, kind)) or {}
            if r.get('error'):
                row.append('ERR')
            elif not r:
                row.append('-')
            else:
                row.append('%s[%s]' % (r.get('chosen'), r.get('state')))
        out.append('| %s | %s |' % (tag, ' | '.join(row)))
    return '\n'.join(out)


def light_tags(fits):
    tags = []
    for k, v in fits['results'].items():
        if v.get('tag') and v['tag'] not in tags:
            tags.append(v['tag'])
    order = []
    sp = load('moo3_d4_light.json')['spectra']
    for t in sp:
        if t in tags:
            order.append(t)
    for t in tags:
        if t not in order:
            order.append(t)
    return order


def table_fit_agg(fits):
    res = fits['results']
    tags = light_tags(fits)
    out = ['| 方案 | 路径 | chosen 相对原窗变化 | state 变化 | 平均 Rwp_w% | 平均耗时 s |',
           '|---|---|---|---|---|---|']
    for name, _ in SCHEMES:
        for kind in ('V', 'AUTO'):
            rows = [res.get('%s|%s|%s' % (name, t, kind)) or {} for t in tags]
            base = [res.get('orig|%s|%s' % (t, kind)) or {} for t in tags]
            nch = sum(1 for a, b in zip(rows, base)
                      if a.get('chosen') != b.get('chosen'))
            nst = sum(1 for a, b in zip(rows, base)
                      if a.get('state') != b.get('state'))
            rw = [a['rwp_w_chosen'] for a in rows if a.get('rwp_w_chosen') is not None]
            sec = [a.get('secs') or 0 for a in rows]
            out.append('| %s | %s | %d/%d | %d/%d | %.2f | %.1f |' % (
                name, kind, nch, len(tags), nst, len(tags),
                (sum(rw) / len(rw)) if rw else 0, sum(sec) / len(sec) if sec else 0))
    return '\n'.join(out)


def table_special(spec):
    out = ['| 模型 | 路径 | Rwp_w% | BIC | 硬门数 | 告警数 | max_corr | cond | corr_top |',
           '|---|---|---|---|---|---|---|---|---|']
    for m, v in spec['candidates'].items():
        for kind, x in v.items():
            out.append('| %s | %s | %s | %s | %d | %d | %s | %s | %s |' % (
                m, kind, x.get('rwp_w'), x.get('bic'),
                len(x.get('hard') or []), len(x.get('warn') or []),
                x.get('max_corr'), x.get('cond_number'),
                x.get('corr_top')))
    return '\n'.join(out)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--out', default=str(ROOT / 'research' / 'reports' / 'moo3_d4_tables.md'))
    a = ap.parse_args()
    light = load('moo3_d4_light.json')
    fits = load('moo3_d4_fits.json')
    spec = load('moo3_d4_special.json')
    parts = ['# D4 数据表（自动生成）', '']
    if light:
        parts += ['## A. 逐谱 KK / 频段 / DRT 窗口',
                  table_a(light), '', '## B. DRT 峰明细', table_drt_peaks(light), '',
                  '## D-light. 截断后 KK/DRT 汇总', table_trunc_light(light), '']
    if fits:
        parts += ['## D-fit. 截断方案总体对比（相对原窗）', table_fit_agg(fits), '',
                  '## D-fit-V. V 族逐谱 chosen[state]', table_trunc_fits(fits, 'V'), '',
                  '## D-fit-AUTO. AUTO 逐谱 chosen[state]', table_trunc_fits(fits, 'AUTO'), '']
    if spec:
        parts += ['## C. 环氧化-0.7V 候选明细', table_special(spec), '']
    p = Path(a.out)
    p.write_text('\n'.join(parts), encoding='utf-8')
    print('wrote', p, 'chars', sum(len(x) for x in parts))


if __name__ == '__main__':
    main()
