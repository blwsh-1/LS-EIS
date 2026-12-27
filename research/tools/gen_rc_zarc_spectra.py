# -*- coding: utf-8 -*-
"""生成 RC/ZARC 专项补充合成谱（21 条）。

覆盖 n=0.94~1.00 的近理想 CPE 区域，包括：
- 单弧 ZARC: n=0.95, 0.97, 0.98, 0.99
- 理想 RC: n=1.0
- 双弧混合: RC + ZARC
- 多弧重叠: 近理想 CPE + 扩散
- 不同噪声水平和频率范围

输出格式与 bench_cases_1_42.csv 一致。
"""
import csv
import io
import json
import numpy as np

# 频率范围：与现有 42 条谱一致（61 点，0.01 Hz ~ 100 kHz）
FREQ = np.logspace(-2, 5, 61)  # 0.01 Hz to 100 kHz
W = 2 * np.pi * FREQ


def zarc_z(w, R, tau, n):
    """ZARC 阻抗：R / (1 + (jωτ)^n)"""
    return R / (1.0 + (1j * w * tau) ** n)


def warburg_z(w, sigma):
    """Warburg 阻抗：σ / sqrt(jω)"""
    return sigma / np.sqrt(1j * w)


def generate_spectrum(Rs, arcs, diff_sigma=None, noise=0.003, seed=0):
    """生成一条合成谱。

    Args:
        Rs: 溶液电阻
        arcs: list of (R, tau, n)，每个弧的参数
        diff_sigma: Warburg 系数（None 表示无扩散）
        noise: 噪声水平（相对标准差）
        seed: 随机种子

    Returns:
        f, zre, zim: 频率、实部、虚部
    """
    z = Rs + 1j * 0  # 初始化
    for R, tau, n in arcs:
        z = z + zarc_z(W, R, tau, n)
    if diff_sigma is not None:
        z = z + warburg_z(W, diff_sigma)

    # 加噪声
    rng = np.random.default_rng(seed)
    z_noisy = z * (1 + noise * (rng.standard_normal(z.size)
                                 + 1j * rng.standard_normal(z.size)) / np.sqrt(2))
    return FREQ, z_noisy.real, z_noisy.imag


def write_csv_row(writer, case_id, layout, K_true, diff_true, noise, seed,
                  Rs, sigma, arcs, f, zre, zim):
    """写一行 CSV（每个频点一行）。"""
    # 弧参数（最多 4 个）
    arc_params = []
    for i in range(4):
        if i < len(arcs):
            R, tau, n = arcs[i]
            arc_params.extend([str(R), str(tau), str(n)])
        else:
            arc_params.extend(['', '', ''])

    for j in range(len(f)):
        row = {
            'case': str(case_id),
            'layout': layout,
            'K_true': str(K_true),
            'diff_true': diff_true,
            'noise': str(noise),
            'seed': str(seed),
            'Rs': str(Rs),
            'sigma': str(sigma) if sigma else '',
            'f_Hz': str(f[j]),
            'Zre_ohm': str(zre[j]),
            'Zim_ohm': str(zim[j]),
            'arc1_R': arc_params[0], 'arc1_tau_s': arc_params[1], 'arc1_n': arc_params[2],
            'arc2_R': arc_params[3], 'arc2_tau_s': arc_params[4], 'arc2_n': arc_params[5],
            'arc3_R': arc_params[6], 'arc3_tau_s': arc_params[7], 'arc3_n': arc_params[8],
            'arc4_R': arc_params[9], 'arc4_tau_s': arc_params[10], 'arc4_n': arc_params[11],
        }
        writer.writerow(row)


def main():
    # 定义 21 条新谱
    # case_id 从 43 开始（接现有 42 条）
    spectra = []

    # === 单弧 ZARC（8 条）===
    # n=0.94 (2 条)
    for i, n in enumerate([0.94, 0.94]):
        case_id = 43 + i
        Rs = 10.0
        arcs = [(50.0, 0.1, n)]  # R=50, tau=0.1s
        noise = 0.003 if i == 0 else 0.010
        f, zre, zim = generate_spectrum(Rs, arcs, noise=noise, seed=300 + i)
        spectra.append((case_id, 'sep', 1, 'none', noise, 300 + i, Rs, None, arcs, f, zre, zim))

    # n=0.95 (3 条)
    for i, n in enumerate([0.95, 0.95, 0.95]):
        case_id = 45 + i
        Rs = 10.0
        arcs = [(50.0, 0.1, n)]
        noise = 0.003 if i < 2 else 0.010
        f, zre, zim = generate_spectrum(Rs, arcs, noise=noise, seed=310 + i)
        spectra.append((case_id, 'sep', 1, 'none', noise, 310 + i, Rs, None, arcs, f, zre, zim))

    # n=0.97 (3 条)
    for i, n in enumerate([0.97, 0.97, 0.97]):
        case_id = 48 + i
        Rs = 10.0
        arcs = [(50.0, 0.1, n)]
        noise = 0.003 if i < 2 else 0.010
        f, zre, zim = generate_spectrum(Rs, arcs, noise=noise, seed=320 + i)
        spectra.append((case_id, 'sep', 1, 'none', noise, 320 + i, Rs, None, arcs, f, zre, zim))

    # n=0.98 (3 条)
    for i, n in enumerate([0.98, 0.98, 0.98]):
        case_id = 51 + i
        Rs = 10.0
        arcs = [(50.0, 0.1, n)]
        noise = 0.003 if i < 2 else 0.010
        f, zre, zim = generate_spectrum(Rs, arcs, noise=noise, seed=330 + i)
        spectra.append((case_id, 'sep', 1, 'none', noise, 330 + i, Rs, None, arcs, f, zre, zim))

    # n=0.99 (3 条)
    for i, n in enumerate([0.99, 0.99, 0.99]):
        case_id = 54 + i
        Rs = 10.0
        arcs = [(50.0, 0.1, n)]
        noise = 0.003 if i < 2 else 0.010
        f, zre, zim = generate_spectrum(Rs, arcs, noise=noise, seed=340 + i)
        spectra.append((case_id, 'sep', 1, 'none', noise, 340 + i, Rs, None, arcs, f, zre, zim))

    # n=1.0 理想 RC (2 条)
    for i, n in enumerate([1.0, 1.0]):
        case_id = 57 + i
        Rs = 10.0
        arcs = [(50.0, 0.1, n)]
        noise = 0.003 if i == 0 else 0.010
        f, zre, zim = generate_spectrum(Rs, arcs, noise=noise, seed=350 + i)
        spectra.append((case_id, 'sep', 1, 'none', noise, 350 + i, Rs, None, arcs, f, zre, zim))

    # === 双弧混合（4 条）===
    # RC + ZARC(n=0.95)
    case_id = 59
    Rs = 10.0
    arcs = [(50.0, 0.1, 1.0), (30.0, 0.01, 0.95)]  # RC + ZARC
    f, zre, zim = generate_spectrum(Rs, arcs, noise=0.003, seed=360)
    spectra.append((case_id, 'sep', 2, 'none', 0.003, 360, Rs, None, arcs, f, zre, zim))

    # RC + ZARC(n=0.98)
    case_id = 60
    Rs = 10.0
    arcs = [(50.0, 0.1, 1.0), (30.0, 0.01, 0.98)]
    f, zre, zim = generate_spectrum(Rs, arcs, noise=0.003, seed=361)
    spectra.append((case_id, 'sep', 2, 'none', 0.003, 361, Rs, None, arcs, f, zre, zim))

    # ZARC(n=0.99) + ZARC(n=0.80)
    case_id = 61
    Rs = 10.0
    arcs = [(50.0, 0.1, 0.99), (30.0, 0.01, 0.80)]
    f, zre, zim = generate_spectrum(Rs, arcs, noise=0.003, seed=362)
    spectra.append((case_id, 'sep', 2, 'none', 0.003, 362, Rs, None, arcs, f, zre,zim))

    # 近理想 CPE(n=0.98) + ZARC(n=0.85)
    case_id = 62
    Rs = 10.0
    arcs = [(50.0, 0.1, 0.98), (30.0, 0.01, 0.85)]
    f, zre, zim = generate_spectrum(Rs, arcs, noise=0.003, seed=363)
    spectra.append((case_id, 'sep', 2, 'none', 0.003, 363, Rs, None, arcs, f, zre, zim))

    # === 多弧重叠（3 条）===
    # 近理想 CPE + 扩散
    case_id = 63
    Rs = 10.0
    arcs = [(50.0, 0.1, 0.98)]
    sigma = 100.0  # Warburg 系数
    f, zre, zim = generate_spectrum(Rs, arcs, diff_sigma=sigma, noise=0.003, seed=370)
    spectra.append((case_id, 'sep', 1, 'W', 0.003, 370, Rs, sigma, arcs, f, zre, zim))

    # 双弧 + 扩散
    case_id = 64
    Rs = 10.0
    arcs = [(50.0, 0.1, 0.95), (30.0, 0.01, 0.85)]
    sigma = 50.0
    f, zre, zim = generate_spectrum(Rs, arcs, diff_sigma=sigma, noise=0.003, seed=371)
    spectra.append((case_id, 'sep', 2, 'W', 0.003, 371, Rs, sigma, arcs, f, zre, zim))

    # 高噪声下的 RC
    case_id = 65
    Rs = 10.0
    arcs = [(50.0, 0.1, 1.0)]
    noise = 0.05  # 高噪声
    f, zre, zim = generate_spectrum(Rs, arcs, noise=noise, seed=372)
    spectra.append((case_id, 'sep', 1, 'none', noise, 372, Rs, None, arcs, f, zre, zim))

    # === 不同频率范围（1 条）===
    # 窄频率范围（只覆盖弧的一部分）
    case_id = 66
    Rs = 10.0
    arcs = [(50.0, 0.1, 0.98)]
    # 修改频率范围：只覆盖 1 Hz ~ 1 kHz
    FREQ_NARROW = np.logspace(0, 3, 61)  # 1 Hz to 1 kHz
    W_NARROW = 2 * np.pi * FREQ_NARROW

    z = Rs + 1j * 0
    for R, tau, n in arcs:
        z = z + zarc_z(W_NARROW, R, tau, n)

    rng = np.random.default_rng(380)
    z_noisy = z * (1 + 0.003 * (rng.standard_normal(z.size)
                                 + 1j * rng.standard_normal(z.size)) / np.sqrt(2))
    f, zre, zim = FREQ_NARROW, z_noisy.real, z_noisy.imag
    spectra.append((case_id, 'sep', 1, 'none', 0.003, 380, Rs, None, arcs, f, zre, zim))

    # === 补充：n=0.96 (2 条，填补 0.95~0.97 之间的空档）===
    for i, n in enumerate([0.96, 0.96]):
        case_id = 67 + i
        Rs = 10.0
        arcs = [(50.0, 0.1, n)]
        noise = 0.003 if i == 0 else 0.010
        f, zre, zim = generate_spectrum(Rs, arcs, noise=noise, seed=390 + i)
        spectra.append((case_id, 'sep', 1, 'none', noise, 390 + i, Rs, None, arcs, f, zre, zim))

    # 写 CSV
    out_path = r'D:/bmdrt_fit/reports/bench_cases_43_66_rc_zarc.csv'
    with open(out_path, 'w', encoding='utf-8', newline='') as f:
        fieldnames = ['case', 'layout', 'K_true', 'diff_true', 'noise', 'seed',
                      'Rs', 'sigma', 'f_Hz', 'Zre_ohm', 'Zim_ohm',
                      'arc1_R', 'arc1_tau_s', 'arc1_n',
                      'arc2_R', 'arc2_tau_s', 'arc2_n',
                      'arc3_R', 'arc3_tau_s', 'arc3_n',
                      'arc4_R', 'arc4_tau_s', 'arc4_n']
        writer = csv.DictWriter(f, fieldnames=fieldnames)
        writer.writeheader()

        for spec in spectra:
            (case_id, layout, K_true, diff_true, noise, seed,
             Rs, sigma, arcs, f, zre, zim) = spec
            write_csv_row(writer, case_id, layout, K_true, diff_true, noise, seed,
                          Rs, sigma, arcs, f, zre, zim)

    print('已生成 %d 条谱，写入 %s' % (len(spectra), out_path))

    # 统计 n 值分布
    n_values = []
    for spec in spectra:
        arcs = spec[8]
        for R, tau, n in arcs:
            n_values.append(n)

    print('\n=== n 值分布 ===')
    from collections import Counter
    n_dist = Counter(n_values)
    for n in sorted(n_dist.keys()):
        print('  n=%.2f: %d 个弧' % (n, n_dist[n]))


if __name__ == '__main__':
    main()