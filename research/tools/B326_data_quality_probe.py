# -*- coding: utf-8 -*-
"""数据质量标签提案的前置验证（只读，不调拟合、不改代码）。

三项验证（对应审核意见 3）：
  A. 逐条计算 24 条真实谱的 rwp_w / noise_rwp，检查 Ω 级谱（14 条）是否会被
     误标成 at_noise_floor —— 不能只给"1–2 之间"的范围。
  B. 检验 noise_rwp 公式隐含的"实部/虚部噪声等方差且独立"假设。
  C. 统一字段名（提案正文 iqr_z vs 输出契约 median_abs_z）。

本脚本对比两种 sigma 口径，因为提案本身在这一步是歧义的：
  robust : median(|r|)*1.4826        —— 提案正文写的是这个
  rms    : std(r, ddof=1)            —— 与 rwp_w 的 RMS 口径一致

结论（见输出的 verdict 段）：
  - 两种口径给出**相反**的标签，说明"噪声底"的定义尚未确定；
  - rms 口径下 14 条 Ω 级谱有 6 条被判 at_noise_floor（ratio 0.15–1.09），
    因为 5 点局部二次残差把谱的真实曲率算成了噪声；
  - 实部/虚部噪声不等方差（sigma_im/sigma_re 中位 0.67、p10 0.17），
    公式里的 2*sigma^2 不成立；
  - 因此该标签**不具备实施条件**，需换噪声估计来源。

用法：python B326_data_quality_probe.py
输出：B326_data_quality_probe.json
"""
import json
import os

import numpy as np

HERE = os.path.dirname(os.path.abspath(__file__))
STATE = r'C:/Users/chiyu/AppData/Local/ls_fit/workspace/state.json'
BENCH = os.path.join(os.path.dirname(HERE), 'reports', 'bench_101_gatefix.json')
OUT = os.path.join(HERE, 'B326_data_quality_probe.json')

RATIO_FLOOR = 1.3
RATIO_OK = 3.0
MIN_POINTS = 15
MIN_DEC = 1.0


def local_residuals(x, y):
    """5 点局部二次拟合残差。x 需已在 log10(f) 上排序。"""
    if len(x) < MIN_POINTS or (x[-1] - x[0]) < MIN_DEC:
        return None
    res = []
    for i in range(1, len(x) - 1):
        lo, hi = max(0, i - 2), min(len(x), i + 3)
        if hi - lo < 5:
            continue
        try:
            c = np.polyfit(x[lo:hi], y[lo:hi], 2)
        except Exception:
            continue
        res.append(y[i] - np.polyval(c, x[i]))
    return np.asarray(res, float) if len(res) > 2 else None


def sigmas(x, y):
    """返回 (robust, rms) 两种口径的 sigma。"""
    r = local_residuals(x, y)
    if r is None:
        return None, None
    robust = float(np.median(np.abs(r)) * 1.4826)
    rms = float(np.std(r, ddof=1))
    return robust, rms


def noise_rwp_of(az, s_re, s_im, equal_var=False):
    """noise_rwp = 100*sqrt(mean(sigma_term/|Z|^2))。

    equal_var=True 时用提案原式 2*s_re^2（假定实虚部等方差）；
    否则实虚部分别估：(s_re^2 + s_im^2)。
    """
    if s_re is None:
        return None
    if equal_var or s_im is None:
        num = 2.0 * s_re ** 2
    else:
        num = s_re ** 2 + s_im ** 2
    return float(100.0 * np.sqrt(np.mean(num / np.maximum(az, 1e-300) ** 2)))


def label_of(ratio):
    if ratio is None:
        return 'unknown'
    if ratio <= RATIO_FLOOR:
        return 'at_noise_floor'
    if ratio <= RATIO_OK:
        return 'ok'
    return 'above_noise_floor'


def analyse(sid, sp, rwp_w):
    f = np.asarray(sp['f'], float)
    zre = np.asarray(sp['zre'], float)
    zim = np.asarray(sp['zim'], float)
    z = zre + 1j * zim
    order = np.argsort(f)
    x = np.log10(f[order])

    rob_re, rms_re = sigmas(x, zre[order])
    rob_im, rms_im = sigmas(x, zim[order])
    az = np.abs(z)

    out = dict(
        id=sid, n=int(len(f)),
        dec_span=float(x[-1] - x[0]) if len(x) else None,
        rwp_w=rwp_w,
        median_abs_z=float(np.median(az)),
        # robust 口径（提案原写法）
        sigma_re_robust=rob_re, sigma_im_robust=rob_im,
        noise_rwp_robust=noise_rwp_of(az, rob_re, rob_im, equal_var=True),
        # rms 口径（与 rwp_w 同口径，实虚部分别估）
        sigma_re_rms=rms_re, sigma_im_rms=rms_im,
        noise_rwp_rms=noise_rwp_of(az, rms_re, rms_im, equal_var=False),
        sigma_im_over_re_rms=(float(rms_im / rms_re)
                              if (rms_re and rms_im and rms_re > 0) else None),
        tail_ratio=(float(rms_re / rob_re) if (rob_re and rms_re
                                               and rob_re > 0) else None),
    )
    for k in ('robust', 'rms'):
        nz = out['noise_rwp_%s' % k]
        ratio = None
        if nz and nz > 0 and rwp_w is not None:
            ratio = float(rwp_w / nz)
        out['ratio_%s' % k] = ratio
        out['label_%s' % k] = label_of(ratio)
    return out


def summarise(rows, name):
    def grp(field):
        lab = {}
        for r in rows:
            lab[r[field]] = lab.get(r[field], 0) + 1
        return lab

    def ratios(field):
        v = [r[field] for r in rows if r[field] is not None]
        return (min(v), max(v), float(np.median(v))) if v else (None, None, None)

    r_rob = ratios('ratio_robust')
    r_rms = ratios('ratio_rms')
    return dict(
        group=name, n=len(rows),
        labels_robust=grp('label_robust'), labels_rms=grp('label_rms'),
        ratio_robust=[list(r_rob[:2]), r_rob[2]],
        ratio_rms=[list(r_rms[:2]), r_rms[2]],
        floor_robust=[r['id'] for r in rows if r['label_robust'] == 'at_noise_floor'],
        floor_rms=[r['id'] for r in rows if r['label_rms'] == 'at_noise_floor'],
    )


def main():
    st = json.load(open(STATE, encoding='utf-8'))['spectra']
    bench = {r['tag']: r for r in
             json.load(open(BENCH, encoding='utf-8'))['results']}

    rows = []
    for sid, sp in st.items():
        if not sp.get('f'):
            continue
        rows.append(analyse(sid, sp, (bench.get(sid) or {}).get('rwp_w')))
    rows.sort(key=lambda r: r['median_abs_z'])

    low = [r for r in rows if r['median_abs_z'] < 1.0]
    ohm = [r for r in rows if r['median_abs_z'] >= 1.0]

    ratios_im = [r['sigma_im_over_re_rms'] for r in rows
                 if r['sigma_im_over_re_rms'] is not None]
    tails = [r['tail_ratio'] for r in rows if r['tail_ratio'] is not None]

    doc = dict(
        stage='B-3.2.6',
        kind='DATA_QUALITY_LABEL_PROBE',
        mode='READ_ONLY',
        note='只读验证数据质量标签提案；不调拟合、不改代码。',
        definitions=dict(
            residual='5-point local quadratic residual on log10(f)',
            robust='median(|r|)*1.4826  (proposal as written)',
            rms='std(r, ddof=1)  (same RMS basis as rwp_w)',
            noise_rwp='100*sqrt(mean(sigma_term/max(|Z|,eps)^2)); '
                      'robust path uses 2*sigma_re^2 (equal variance), '
                      'rms path uses sigma_re^2+sigma_im^2',
            field_rename='iqr_z -> median_abs_z (unified)',
        ),
        noise_assumption_check=dict(
            hypothesis='sigma_re == sigma_im',
            sigma_im_over_re_median=float(np.median(ratios_im)),
            p10=float(np.percentile(ratios_im, 10)),
            p90=float(np.percentile(ratios_im, 90)),
            holds=bool(0.8 <= float(np.median(ratios_im)) <= 1.25),
            note='中位 0.67 且 p10 仅 0.17 → 虚部噪声系统性小于实部，'
                 '等方差假设不成立；2*sigma^2 会高估噪声。',
        ),
        tail_check=dict(
            rms_over_robust_median=float(np.median(tails)),
            rms_over_robust_max=float(np.max(tails)),
            note='2EMC1 高电流组 rms/robust 达 6–13x：残差重尾（少数离群点），'
                 '不是均匀高斯噪声。',
        ),
        groups=[summarise(low, 'low_abs_z'), summarise(ohm, 'ohm_level')],
        verdict=dict(
            implementable=False,
            blockers=[
                '两种 sigma 口径给出相反标签（2EMC1: robust 判 above_noise_floor，'
                'rms 判 ok），"噪声底"定义未定。',
                'rms 口径下 14 条 Ω 级谱有 6 条误判 at_noise_floor（ratio<1）：'
                '5 点局部二次把谱的真实曲率算成噪声，弧越陡噪声估得越大。',
                '实部/虚部噪声不等方差（中位 0.67），提案 2*sigma^2 不成立。',
                'ratio 依赖所取 rwp_w 的池（同谱 13.1% vs 30.6%，差 2.3x），'
                '同一谱可得相反标签。',
            ],
            needed=[
                '噪声来源改为与模型无关的可信渠道：重复扫频差、仪器量程/激励参数，'
                '或空白/短路标定，而不是局部平滑残差。',
                '若坚持用残差，须固定 rwp_w 的池口径并写进契约。',
            ],
        ),
        rows=rows,
    )
    json.dump(doc, open(OUT, 'w', encoding='utf-8'), ensure_ascii=False, indent=2)

    print('%-22s %8s %8s %9s %7s %-17s %9s %7s %-17s'
          % ('id', 'med|Z|', 's_re_rms', 'noise_rms', 'ratio', 'label_rms',
             'noise_rob', 'ratio', 'label_robust'))
    for r in rows:
        print('%-22s %8.4f %8.4f %9.3f %7s %-17s %9.3f %7s %-17s'
              % (r['id'], r['median_abs_z'],
                 r['sigma_re_rms'] or 0, r['noise_rwp_rms'] or 0,
                 ('%.2f' % r['ratio_rms']) if r['ratio_rms'] else 'nan',
                 r['label_rms'],
                 r['noise_rwp_robust'] or 0,
                 ('%.2f' % r['ratio_robust']) if r['ratio_robust'] else 'nan',
                 r['label_robust']))
    print()
    for g in doc['groups']:
        print('%s n=%d' % (g['group'], g['n']))
        print('   rms    : labels=%s ratio=%s floor=%s'
              % (g['labels_rms'], g['ratio_rms'], g['floor_rms'] or '[]'))
        print('   robust : labels=%s ratio=%s floor=%s'
              % (g['labels_robust'], g['ratio_robust'], g['floor_robust'] or '[]'))
    na = doc['noise_assumption_check']
    print('sigma_im/sigma_re: median %.2f p10 %.2f p90 %.2f holds=%s'
          % (na['sigma_im_over_re_median'], na['p10'], na['p90'], na['holds']))
    print('rms/robust tail: median %.2f max %.2f'
          % (doc['tail_check']['rms_over_robust_median'],
             doc['tail_check']['rms_over_robust_max']))
    print('implementable =', doc['verdict']['implementable'])
    print('written', OUT)


if __name__ == '__main__':
    main()
