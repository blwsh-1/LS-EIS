# -*- coding: utf-8 -*-
"""重复扫频噪声分析（只读，不拟合、不改任何判据）。

用途：对同一电极/同一电位/同一仪器参数下连续 m 次（建议 m=3）扫频，估计
独立于拟合模型的测量重复性，并给出漂移与平稳性的**描述性**指标。

核心定义（与复阻抗加权残差同口径）：
    sigma_repeat(f) = sqrt( 1/(m-1) * sum_j (Z_j(f) - mean_j Z(f))^2 )
    实部、虚部分开计算。

    sigma_Z(f)   = sqrt( sigma_re(f)^2 + sigma_im(f)^2 )        ← 复阻抗合成尺度
    noise_rwp    = 100 * sqrt( mean_f[ sigma_Z(f)^2 / |mean_j Z(f)|^2 ] )

注意（审核 2026-12-14）：
  - 不得再用 std(|Z|)*sqrt(2) 代替 sigma_Z：std(|Z|) 丢弃扰动方向，沿模值方向
    与垂直方向的扰动对 |Z| 的贡献不同，无法还原实虚部合成尺度。
  - 本量是**重复性噪声估计**，不代表已验证测量噪声服从高斯分布。
  - re_rms/im_rms/z_rms 是「逐频点样本标准差的 RMS 汇总」，均方意义下有意义，
    但不保证是 sigma 的严格无偏估计。

漂移指标是**描述性**的：不输出「是否漂移」的硬判决。三点独立高斯测量下，
normalized 指标 >1 的概率本身很高（见 --selftest 的假阳性率实测），
因此未经校准不得当门用。

输入二选一：
  1) --files a.csv b.csv c.csv
     CSV 需含表头，列名可用 f/freq/frequency、zre/z_real/re、zim/z_imag/im；
     也接受 JSON：{"f": [...], "zre": [...], "zim": [...]}
  2) --state <state.json> --ids id1 id2 id3

输出：JSON（默认 B326_repeat_scan_analysis.json）+ 控制台摘要。

自测：python B326_repeat_scan_analysis.py --selftest
  含已知噪声恢复、无漂移假阳性率、频率乱序/缺失/长度不符/非有限数据负对照。
"""
import argparse
import json
import os

import numpy as np

HERE = os.path.dirname(os.path.abspath(__file__))
DEFAULT_OUT = os.path.join(HERE, 'B326_repeat_scan_analysis.json')
SELFTEST_OUT = os.path.join(HERE, 'B326_repeat_scan_selftest.json')

F_KEYS = ('f', 'freq', 'frequency', 'hz')
RE_KEYS = ('zre', 'z_real', 're', 'real', 'z_re')
IM_KEYS = ('zim', 'z_imag', 'im', 'imag', 'z_im')


def _pick(row, keys):
    low = {str(k).strip().lower(): v for k, v in row.items()}
    for k in keys:
        if k in low and low[k] not in ('', None):
            return low[k]
    return None


def load_csv(path):
    import csv
    with open(path, encoding='utf-8-sig', newline='') as fh:
        rows = list(csv.DictReader(fh))
    if not rows:
        raise ValueError('%s: 空文件' % path)
    f, zre, zim = [], [], []
    for i, r in enumerate(rows, start=2):
        vf, vre, vim = _pick(r, F_KEYS), _pick(r, RE_KEYS), _pick(r, IM_KEYS)
        if vf is None or vre is None or vim is None:
            raise ValueError('%s: 第 %d 行缺少 f/zre/zim 列（表头需可识别）'
                             % (path, i))
        f.append(vf); zre.append(vre); zim.append(vim)
    return np.array(f, float), np.array(zre, float), np.array(zim, float)


def load_json(path):
    d = json.load(open(path, encoding='utf-8'))
    if isinstance(d, list):
        d = d[0]
    return (np.asarray(d['f'], float),
            np.asarray(d['zre'], float),
            np.asarray(d['zim'], float))


def load_any(path):
    return load_json(path) if path.lower().endswith('.json') else load_csv(path)


def normalize(f, zre, zim, name='spectrum', tol=1e-9):
    """校验 + 按频率升序统一排序。fail-closed：任何异常直接抛错。

    排序在比较之前做，避免「第一条本身无序」导致后续被错误拒绝。
    """
    f = np.asarray(f, float).ravel()
    zre = np.asarray(zre, float).ravel()
    zim = np.asarray(zim, float).ravel()

    if not (len(f) == len(zre) == len(zim)):
        raise ValueError('%s: 数组长度不一致 f=%d zre=%d zim=%d'
                         % (name, len(f), len(zre), len(zim)))
    if len(f) == 0:
        raise ValueError('%s: 空数组' % name)
    if not np.all(np.isfinite(f)):
        raise ValueError('%s: 频率含非有限值（NaN/Inf）' % name)
    if not (np.all(np.isfinite(zre)) and np.all(np.isfinite(zim))):
        raise ValueError('%s: 阻抗含非有限值（NaN/Inf）' % name)
    if np.any(f <= 0):
        raise ValueError('%s: 频率必须为正（最小值 %.3g）' % (name, f.min()))
    if len(np.unique(f)) != len(f):
        raise ValueError('%s: 频率点存在重复' % name)

    o = np.argsort(f)
    f, zre, zim = f[o], zre[o], zim[o]
    if len(f) > 1 and np.any(np.diff(f) <= 0):
        raise ValueError('%s: 排序后频率仍非严格递增' % name)
    if len(f) > 1 and np.min(np.diff(f)) < tol:
        raise ValueError('%s: 相邻频率间隔 < %.1e，疑似重复点' % (name, tol))
    return f, zre, zim


def align(spectra, names=None):
    """统一排序后逐点比较频率；不一致则 fail-closed 并给出偏差摘要。"""
    names = names or ['#%d' % (i + 1) for i in range(len(spectra))]
    f_ref, zre0, zim0 = normalize(*(tuple(spectra[0]) + (names[0],)))
    out = [(zre0, zim0)]
    for i, s in enumerate(spectra[1:], start=1):
        f, zre, zim = normalize(*(tuple(s) + (names[i],)))
        if len(f) != len(f_ref):
            raise ValueError('%s: 点数 %d != 参考 %d（%s）'
                             % (names[i], len(f), len(f_ref), names[0]))
        if not np.allclose(f, f_ref, rtol=1e-12, atol=1e-12):
            d = np.abs(f - f_ref)
            j = int(np.argmax(d))
            raise ValueError(
                '%s: 频率点与 %s 不一致（%d 处偏差 > 1e-12），最大偏差 %.3e Hz '
                '（f=%.6g vs %.6g）。重复测量要求同一频率序列，请勿重采样/插值。'
                % (names[i], names[0], int(np.sum(d > 1e-12)), d[j],
                   f[j], f_ref[j]))
        out.append((zre, zim))
    return f_ref, out


def analyse(f, zs, source='', names=None):
    m = len(zs)
    zre = np.stack([z[0] for z in zs])
    zim = np.stack([z[1] for z in zs])
    z = zre + 1j * zim

    mean_re, mean_im = zre.mean(axis=0), zim.mean(axis=0)
    mean_z = mean_re + 1j * mean_im
    mean_abs = np.abs(mean_z)

    # 相对量必须有非零分母。静默排除（原 ok 掩码）会让结果悄悄少算频点，
    # 且操作者不知道哪一点被丢；改为 fail-closed 并报告位置。前置到此处，
    # 避免在无定义的数据上继续做后续统计。
    zero = np.flatnonzero(~(mean_abs > 0))
    if zero.size:
        pos = [(int(i), float(f[i])) for i in zero[:10]]
        raise ValueError(
            '频率点 |mean Z| = 0，相对量（noise_rwp / 相对端点变化）无定义；'
            '拒绝计算，不静默排除。共 %d 点，前 %d 点 (index, f/Hz)=%s%s'
            % (zero.size, len(pos), pos, ' …' if zero.size > 10 else ''))

    # 逐频点样本标准差（样本方差在独立同分布下无偏；开方汇总不保证严格无偏）
    s_re = zre.std(axis=0, ddof=1) if m > 1 else np.zeros_like(mean_re)
    s_im = zim.std(axis=0, ddof=1) if m > 1 else np.zeros_like(mean_im)

    # 复阻抗合成尺度：不得用 std(|Z|) 代替
    s_z = np.sqrt(s_re ** 2 + s_im ** 2)

    # 漂移：对测量序号做线性回归，取斜率（描述性）
    idx = np.arange(m, dtype=float)

    def slope(y):
        if m < 2:
            return np.zeros(y.shape[1])
        xc = idx - idx.mean()
        den = float(np.sum(xc ** 2))
        return np.array([float(np.sum(xc * (y[:, i] - y[:, i].mean())) / den)
                         for i in range(y.shape[1])])

    drift_re, drift_im = slope(zre), slope(zim)
    span = max(m - 1, 1)
    # 端点累积变化（|斜率|×间隔数）与逐点离散之比：仅作描述，不作判决。
    # 用 divide(where=...) 避免 s==0 时的除零告警（np.where 会两边都求值）。
    norm_re = np.full(drift_re.shape, np.nan)
    norm_im = np.full(drift_im.shape, np.nan)
    np.divide(np.abs(drift_re) * span, s_re, out=norm_re, where=s_re > 0)
    np.divide(np.abs(drift_im) * span, s_im, out=norm_im, where=s_im > 0)

    def cv(v):
        v = v[np.isfinite(v)]
        if len(v) < 2 or v.mean() == 0:
            return None
        return float(v.std(ddof=1) / v.mean())

    def corr(a, b):
        a, b = a[np.isfinite(a)], b[np.isfinite(b)]
        if len(a) < 3 or a.std() == 0 or b.std() == 0:
            return None
        return float(np.corrcoef(a, b)[0, 1])

    noise_rwp = float(100.0 * np.sqrt(np.mean(
        (s_z ** 2) / (mean_abs ** 2))))

    def rms_of_ratio(sig):
        v = sig / mean_abs
        return float(100.0 * np.sqrt(np.mean(v ** 2)))

    # 端点累积变化（Ω）与其相对版本（%）。后者以逐频点 |Z̄| 归一化，
    # 与 rwp_w 同量纲，才可直接比较；原始 Ω 指标保留供物理核对。
    re_endp = np.abs(drift_re) * span
    im_endp = np.abs(drift_im) * span
    re_endp_pct = float(100.0 * np.sqrt(np.mean((re_endp / mean_abs) ** 2)))
    im_endp_pct = float(100.0 * np.sqrt(np.mean((im_endp / mean_abs) ** 2)))

    return dict(
        source=source, n_meas=m, n_points=int(len(f)),
        names=list(names or []),
        freq=dict(min=float(f.min()), max=float(f.max()),
                  span_dec=float(np.log10(f.max() / f.min()))),
        definitions=dict(
            sigma_repeat='sqrt(1/(m-1) * sum_j (Z_j(f)-mean Z(f))^2)，实虚部分列',
            sigma_Z='sqrt(sigma_re^2 + sigma_im^2)，逐频点复阻抗合成尺度',
            noise_rwp='100*sqrt(mean_f[sigma_Z^2/|mean Z|^2])，与 rwp_w 同分母口径',
            note='本量是重复性估计，不证明测量噪声服从高斯分布。',
        ),
        sigma_repeat=dict(
            # 严格表述：逐频点样本标准差的 RMS 汇总（均方意义），
            # 不保证是 sigma 的严格无偏估计。
            re_rms=float(np.sqrt(np.mean(s_re ** 2))),
            im_rms=float(np.sqrt(np.mean(s_im ** 2))),
            z_rms=float(np.sqrt(np.mean(s_z ** 2))),
            re_median=float(np.median(s_re)),
            im_median=float(np.median(s_im)),
            z_median=float(np.median(s_z)),
            im_over_re=(float(np.median(s_im) / np.median(s_re))
                        if np.median(s_re) > 0 else None),
            re_p10=float(np.percentile(s_re, 10)),
            re_p90=float(np.percentile(s_re, 90)),
            note='re_rms/im_rms/z_rms = 逐频点样本标准差的 RMS 汇总（均方意义）；'
                 '建议引用这一组。median 仅作稳健参考（m=3 时系统性偏低）。',
        ),
        relative=dict(
            re_rms_pct=rms_of_ratio(s_re),
            im_rms_pct=rms_of_ratio(s_im),
            noise_rwp_pct=noise_rwp,
            note='noise_rwp_pct 用 sigma_Z 逐点合成，不再用 std(|Z|)*sqrt(2)。',
        ),
        drift=dict(
            re_slope_median=float(np.nanmedian(drift_re)) if m > 1 else 0.0,
            im_slope_median=float(np.nanmedian(drift_im)) if m > 1 else 0.0,
            # 绝对端点累积变化（Ω）：物理量级核对用
            re_endpoint_change_median=float(
                np.nanmedian(re_endp)) if m > 1 else 0.0,
            im_endpoint_change_median=float(
                np.nanmedian(im_endp)) if m > 1 else 0.0,
            # 相对端点累积变化（%）：逐频点以 |Z̄| 归一化后 RMS 汇总，
            # 与 rwp_w 同量纲，可直接比较
            re_endpoint_change_pct_rms=re_endp_pct,
            im_endpoint_change_pct_rms=im_endp_pct,
            re_normalized_median=(float(np.nanmedian(norm_re))
                                  if np.any(np.isfinite(norm_re)) else None),
            im_normalized_median=(float(np.nanmedian(norm_im))
                                  if np.any(np.isfinite(norm_im)) else None),
            re_normalized_p90=(float(np.nanpercentile(norm_re, 90))
                               if np.any(np.isfinite(norm_re)) else None),
            im_normalized_p90=(float(np.nanpercentile(norm_im, 90))
                               if np.any(np.isfinite(norm_im)) else None),
            calibrated=False,
            decision=None,
            note='纯描述性，不输出漂移判决。endpoint_change_* 为 Ω（物理量级），'
                 '*_pct_rms 为 %（逐频点除以 |Z̄| 后 RMS），后者才可与 rwp_w 比较；'
                 'normalized=|斜率|*(m-1)/逐点离散，实测三点独立高斯无漂移时 '
                 'median(normalized)>1 比例 0.995，不得当门用。',
        ),
        stationarity=dict(
            sigma_re_cv=cv(s_re), sigma_im_cv=cv(s_im),
            sigma_re_vs_absz_corr=corr(s_re, mean_abs),
            note='CV 小且 corr≈0 → 噪声近似与频率/阻抗无关；corr 显著为正 → '
                 '比例噪声；noise_rwp 已按逐点分母计算，比例噪声下仍有效。',
        ),
        per_point=dict(
            f=[float(x) for x in f],
            mean_abs_z=[float(x) for x in mean_abs],
            sigma_re=[float(x) for x in s_re],
            sigma_im=[float(x) for x in s_im],
            sigma_z=[float(x) for x in s_z],
            drift_re=[float(x) for x in drift_re],
            drift_im=[float(x) for x in drift_im],
        ),
    )


# ---------------------------------------------------------------- selftest

def builtin_spectrum(n=61, fmin=0.1, fmax=1e5):
    """内置合成谱形状（Rs + 双弧，CPE 指数），自测不依赖任何个人数据。

    |Z| 约 5–57 Ω，覆盖 6 个十倍频程，与真实 EIS 谱形态接近。
    """
    f = np.logspace(np.log10(fmin), np.log10(fmax), n)
    w = 2.0 * np.pi * f
    z = (5.0
         + 40.0 / (1.0 + (1j * w * 0.02) ** 0.85)
         + 12.0 / (1.0 + (1j * w * 2e-4) ** 0.95))
    return f, z.real, z.imag


def _synth_spectrum(state_path=None, target='MoO3-环氧化-0.8V'):
    """自测用的谱形状。

    有 --selftest-state 时用该 state.json 中的真实谱（优先 target，退化为第一条
    可用谱）；**没有时使用内置合成形状**，保证任何环境都能跑 --selftest。
    """
    if not state_path:
        return builtin_spectrum()
    st = json.load(open(state_path, encoding='utf-8'))['spectra']
    sp = st.get(target)
    if sp is None:
        sp = next((v for v in st.values() if v.get('f')), None)
    if sp is None:
        raise SystemExit('%s: 没有可用谱（缺 f/zre/zim）' % state_path)
    return (np.asarray(sp['f'], float), np.asarray(sp['zre'], float),
            np.asarray(sp['zim'], float))


def _expect_reject(fn, label, results):
    try:
        fn()
    except Exception as exc:
        results.append(dict(case=label, rejected=True,
                            error='%s: %s' % (type(exc).__name__, exc)))
        return True
    results.append(dict(case=label, rejected=False, error=None))
    return False


def selftest(state_path=None):
    f, zre, zim = _synth_spectrum(state_path)
    az = np.abs(zre + 1j * zim)
    rng = np.random.default_rng(20261214)
    doc = dict(kind='REPEAT_SCAN_SELFTEST', stage='B-3.2.6', mode='READ_ONLY',
               shape_source=('state:' + state_path if state_path
                             else 'builtin synthetic'))
    print('谱形状来源:', doc['shape_source'], '| 点数 %d' % len(f))
    ok = True

    # 1) 已知噪声恢复
    print('== 1. 已知噪声恢复（3 次合成，逐分量 sigma 相同） ==')
    print('%-10s %12s %12s %14s %10s'
          % ('rel_noise', 'sig_component', 'est_z_rms', 'true_sigma_z', 'err%'))
    rec = []
    for rel in (0.002, 0.01, 0.05):
        sig = rel * np.median(az)
        zs = [(zre + rng.normal(0, sig, len(f)), zim + rng.normal(0, sig, len(f)))
              for _ in range(3)]
        r = analyse(f, zs, source='selftest')
        est = r['sigma_repeat']['z_rms']
        true_z = sig * np.sqrt(2)
        err = 100 * (est - true_z) / true_z
        print('%-10.3f %12.3e %12.3e %14.3e %9.1f%%'
              % (rel, sig, est, true_z, err))
        rec.append(dict(rel_noise=rel, true_sigma_per_component=sig,
                        est_z_rms=est, true_sigma_z=true_z,
                        err_vs_sigma_z_pct=err))
        ok &= abs(err) < 30
    doc['known_noise'] = dict(rows=rec, pass_=bool(all(
        abs(x['err_vs_sigma_z_pct']) < 30 for x in rec)))

    # 2) 无漂移假阳性率
    print('\n== 2. 无漂移假阳性率（三点独立高斯，threshold=1.0） ==')
    trials = 2000
    hits = 0
    for _ in range(trials):
        sig = 0.01 * np.median(az)
        zs = [(zre + rng.normal(0, sig, len(f)), zim + rng.normal(0, sig, len(f)))
              for _ in range(3)]
        n = analyse(f, zs)['drift']['re_normalized_median']
        if n is not None and n > 1.0:
            hits += 1
    fpr = hits / trials
    print('re_normalized_median > 1 的比例: %.3f (%d/%d)' % (fpr, hits, trials))
    print('=> 无漂移时该指标超过 1 并不罕见，故不输出判决。')
    doc['false_positive'] = dict(
        trials=trials, threshold=1.0, rate=fpr,
        interpretation='无真实漂移时 normalized>1 概率很高；drift 段仅描述，'
                       'decision=None、calibrated=False。')

    # 2b) 相对端点变化指标：单位与计算核对
    # 构造对称线性序列 [9.5, 10, 10.5]，使 mean=10、|Z̄|=10、端点变化恰好 1 Ω，
    # 从而相对量应精确为 1/10 = 10%。（若用 [10,10,11]，mean=10.333，则为 9.68%。）
    print('\n== 2b. 相对端点变化指标核对（|Z|=10 Ω 恒定，端点 +1 Ω 线性） ==')
    fu = np.logspace(-1, 3, 20)
    z10 = 10.0
    zsu = [(np.full(len(fu), z10 + k * 0.5), np.zeros(len(fu)))
           for k in (-1, 0, 1)]
    ru = analyse(fu, zsu, source='unit-check')
    got_abs = ru['drift']['re_endpoint_change_median']
    got_pct = ru['drift']['re_endpoint_change_pct_rms']
    exp_abs, exp_pct = 1.0, 10.0
    ok_u = (abs(got_abs - exp_abs) < 1e-9 and abs(got_pct - exp_pct) < 1e-9)
    print('endpoint_change: %.6f Ω (期望 %.1f) | _pct_rms: %.6f %% (期望 %.1f)'
          % (got_abs, exp_abs, got_pct, exp_pct))
    print('  构造：zre=[9.5,10,10.5] → mean=10、slope=0.5 Ω/次、'
          'endpoint=0.5×2=1 Ω、相对=1/10=10%')
    ok &= ok_u
    doc['unit_check'] = dict(
        construction='zre 三次为 [9.5,10,10.5]（zim=0）→ |Z̄|=10 Ω，端点变化 1 Ω',
        re_endpoint_change_ohm=got_abs, expected_ohm=exp_abs,
        re_endpoint_change_pct_rms=got_pct, expected_pct=exp_pct,
        noise_rwp_pct=ru['relative']['noise_rwp_pct'],
        pass_=bool(ok_u))

    # 3) 漂移注入：与无漂移基线对比，仅说明指标有响应
    print('\n== 3. 漂移注入（描述性响应） ==')
    sig = 0.01 * np.median(az)

    def rand_set():
        return [(zre + rng.normal(0, sig, len(f)),
                 zim + rng.normal(0, sig, len(f))) for _ in range(3)]

    base = analyse(f, rand_set())['drift']['re_normalized_median']
    ramp = np.linspace(0, 3 * sig, len(f))
    zs = rand_set()[:2]
    zs.append((zre + ramp + rng.normal(0, sig, len(f)),
               zim + rng.normal(0, sig, len(f))))
    inj = analyse(f, zs)['drift']['re_normalized_median']
    print('注入: %.2f | 无漂移基线: %.2f' % (inj, base))
    doc['drift_injection'] = dict(
        injected=inj, baseline=base,
        note='仅说明对明显斜坡有响应，不能证明正常测量不误报。')

    # 4) 负对照：必须 fail-closed
    print('\n== 4. 负对照（应全部拒绝）+ 乱序正对照 ==')
    neg = []
    f2, zre2, zim2 = f.copy(), zre.copy(), zim.copy()
    ok &= _expect_reject(
        lambda: normalize(f2, zre2[:-1], zim2, 'len-mismatch'), '长度不一致', neg)
    ok &= _expect_reject(
        lambda: normalize(f2, np.where(np.arange(len(f2)) == 3, np.nan, zre2),
                          zim2, 'nan-zre'), '实部含 NaN', neg)
    ok &= _expect_reject(
        lambda: normalize(f2, zre2, np.where(np.arange(len(f2)) == 5, np.inf, zim2),
                          'inf-zim'), '虚部含 Inf', neg)
    fneg = f2.copy(); fneg[0] = -1.0
    ok &= _expect_reject(lambda: normalize(fneg, zre2, zim2, 'neg-f'), '负频率', neg)
    fdup = f2.copy(); fdup[1] = fdup[0]
    ok &= _expect_reject(lambda: normalize(fdup, zre2, zim2, 'dup-f'), '重复频率', neg)
    ok &= _expect_reject(
        lambda: align([(f2, zre2, zim2), (f2[:-1], zre2[:-1], zim2[:-1])], ['a', 'b']),
        '点数不同', neg)
    fmiss = f2.copy(); fmiss[10] = fmiss[10] * 1.0001
    ok &= _expect_reject(
        lambda: align([(f2, zre2, zim2), (fmiss, zre2, zim2)], ['a', 'b']),
        '频率点错位', neg)
    # 零阻抗均值：相对量无定义，必须 fail-closed（不得静默排除该频点）
    ok &= _expect_reject(
        lambda: analyse(fu, [(np.zeros(len(fu)), np.zeros(len(fu)))] * 3,
                        source='zero-mean'),
        '零阻抗均值', neg)
    # 部分频点 |Z|=0：同样拒绝，且错误信息须含位置
    zre_p = zre2.copy(); zim_p = zim2.copy()
    zre_p[7] = 0.0; zim_p[7] = 0.0
    ok &= _expect_reject(
        lambda: analyse(f2, [(zre_p, zim_p)] * 3, source='zero-partial'),
        '单点零阻抗', neg)

    perm = rng.permutation(len(f2))
    passed = True
    try:
        fa, zsx = align([(f2, zre2, zim2),
                         (f2[perm], zre2[perm], zim2[perm])], ['a', 'b'])
        passed = bool(np.allclose(fa, np.sort(f2)) and len(zsx) == 2)
    except Exception as exc:
        passed = False
        print('  正对照异常:', exc)
    print('  乱序输入被正确接受:', passed)
    ok &= passed
    for c in neg:
        extra = ''
        if '零阻抗' in c['case'] and c.get('error'):
            extra = '  → ' + c['error'][:110]
        print('  %-14s rejected=%s%s' % (c['case'], c['rejected'], extra))
    doc['negative_controls'] = dict(cases=neg, shuffled_accepted=passed,
                                    pass_=bool(ok))

    # 5) 输出结构样例（1% 合成噪声，接近真实量级）
    sig = 0.01 * np.median(az)
    zs_demo = [(zre2 + rng.normal(0, sig, len(f2)),
                zim2 + rng.normal(0, sig, len(f2))) for _ in range(3)]
    sample = analyse(f2, zs_demo, source='sample(1% synthetic)',
                     names=['r1', 'r2', 'r3'])
    sample.pop('per_point', None)
    doc['sample_output'] = sample

    doc['all_pass'] = bool(ok)
    json.dump(doc, open(SELFTEST_OUT, 'w', encoding='utf-8'),
              ensure_ascii=False, indent=2)
    print('\nSELFTEST', 'PASS' if doc['all_pass'] else 'FAIL',
          '->', SELFTEST_OUT)
    return 0 if doc['all_pass'] else 1


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument('--files', nargs='+', help='重复测量的原始谱文件（CSV/JSON）')
    ap.add_argument('--state', help='state.json 路径（配 --ids 使用）')
    ap.add_argument('--ids', nargs='+', help='state.json 中的谱 id（按测量顺序）')
    ap.add_argument('--out', default=DEFAULT_OUT)
    ap.add_argument('--selftest', action='store_true')
    ap.add_argument('--selftest-state',
                    help='可选：用该 state.json 里的一条真实谱形状做自测；'
                         '不提供则使用内置合成谱形状（不依赖任何个人路径）')
    args = ap.parse_args(argv)

    if args.selftest:
        return selftest(args.selftest_state)

    spectra, names = [], []
    if args.files:
        for p in args.files:
            spectra.append(load_any(p))
            names.append(os.path.basename(p))
        source = 'files:' + ','.join(names)
    elif args.state and args.ids:
        st = json.load(open(args.state, encoding='utf-8'))['spectra']
        for i in args.ids:
            sp = st[i]
            spectra.append((np.asarray(sp['f'], float),
                            np.asarray(sp['zre'], float),
                            np.asarray(sp['zim'], float)))
            names.append(i)
        source = 'state:' + ','.join(args.ids)
    else:
        ap.error('需要 --files 或 --state/--ids')

    if len(spectra) < 2:
        raise SystemExit('至少需要 2 次测量（建议 3 次）；当前 %d 次' % len(spectra))

    f, zs = align(spectra, names)
    doc = analyse(f, zs, source=source, names=names)
    doc['kind'] = 'REPEAT_SCAN_NOISE'
    doc['stage'] = 'B-3.2.6'
    doc['mode'] = 'READ_ONLY'
    json.dump(doc, open(args.out, 'w', encoding='utf-8'),
              ensure_ascii=False, indent=2)

    sr = doc['sigma_repeat']
    print('测量次数 %d | 点数 %d | %s' % (doc['n_meas'], doc['n_points'], source))
    print('sigma_repeat(RMS 汇总): re=%.4e im=%.4e z=%.4e | im/re=%.3f'
          % (sr['re_rms'], sr['im_rms'], sr['z_rms'], sr['im_over_re'] or 0))
    print('  median 参考: re=%.4e im=%.4e（m=3 偏低，勿直接引用）'
          % (sr['re_median'], sr['im_median']))
    print('相对噪声: re=%.3f%% im=%.3f%%  noise_rwp(sigma_Z)=%.3f%%'
          % (doc['relative']['re_rms_pct'], doc['relative']['im_rms_pct'],
             doc['relative']['noise_rwp_pct'] or 0))
    d = doc['drift']
    print('漂移(描述性,无判决): re_normalized=%.2f im_normalized=%.2f calibrated=%s'
          % (d['re_normalized_median'] or 0, d['im_normalized_median'] or 0,
             d['calibrated']))
    stt = doc['stationarity']
    print('平稳性: sigma_re CV=%s corr(|Z|)=%s'
          % (('%.3f' % stt['sigma_re_cv']) if stt['sigma_re_cv'] is not None else 'n/a',
             ('%.3f' % stt['sigma_re_vs_absz_corr'])
             if stt['sigma_re_vs_absz_corr'] is not None else 'n/a'))
    print('written', args.out)
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
