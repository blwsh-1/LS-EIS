# -*- coding: utf-8 -*-
"""
B-3.2.5 第一批（T1–T5）输入矩阵生成器 + 矩阵自检。

本脚本 **不做任何拟合**：只用生产模型定义 `fe.MODELS[m]['z']` 在真值参数上
求值，用于
  1. 把 (R, n, τ) 反解成 Q，把 (R, C) 算成 τ，统一到同一物理口径；
  2. **独立物理正演对照**：用 R/(1+jωRC)、R/(1+RQ(jω)^n) 逐弧相加，
     与生产模型 `MODELS[m]['z']` 逐频点比较，验证「槽位→参数名→参数向量」
     没有把物理量放错位置（附 1% 参数扰动负对照，证明该比对有区分力）；
  3. 校验每条弧的峰值频率落在频段内（留 1 dec 余量）；
  4. 按既有噪声公式逐例算出 RWP 的纯噪声尺度与正确模型预期尺度，
     供预先登记验收阈值；
  5. 生成观测数组并**真正复用**：同一 `shared_obs_group` 的成员拿到的是
     同一个数组对象（不是同 seed 各算一份、也不是只把哈希改成一样），
     并对实际数组做 np.array_equal 校验 + 独立重算的负对照。

拟合、判决、降维一律不在这里跑——按约定，第一批须先审矩阵再执行。

用法：
    python make_b325_matrix_batch1.py
输出：
    B325_test_matrix_batch1.json
"""
import hashlib
import json
import os
import sys

import numpy as np

sys.path.insert(0, r'D:\bmdrt_fit\panel')
import fit_engine as fe                      # noqa: E402
from register_mixed_models import _register_mixed_vk   # noqa: E402

_register_mixed_vk(fe.MODELS, K=2)

HERE = os.path.dirname(os.path.abspath(__file__))

# ---------------------------------------------------------------------------
# 与 B-3.2.3 完全一致的频段/噪声口径（保证跨阶段可比，不另立标准）
#   mid  : 1e-1 .. 1e5 Hz, 80 点
#   wide : 1e-2 .. 1e6 Hz, 120 点
# 噪声 : 复高斯，实部/虚部各自 sigma^2 = P_signal / (2 * SNR_linear)
# ---------------------------------------------------------------------------
GRIDS = {
    'mid':  np.logspace(-1, 5, 80),
    'wide': np.logspace(-2, 6, 120),
}


def rwp_noise_floor_from_spectrum(z_true, snr_db):
    """按本谱真值算 RWP 的理论噪声尺度（百分比）。

    推导（与 B-3.2.3 的噪声生成方式严格一致）：

        P        = mean(|Z_true|²)
        sigma²   = P / (2·SNR_lin)          ← 实部、虚部各自方差
        E|ε|²    = 2·sigma² = P / SNR_lin   ← 复噪声的均方模
        RWP²     = (1/N)·Σ |ε_i|² / |Z_i|²
        E[RWP²]  = (P/SNR_lin)·(1/N)·Σ 1/|Z_i|²

    故
        RWP_noise_rms = 100·sqrt( (P/SNR_lin) · mean(1/|Z_i|²) )

    注意这不是只由 SNR 决定的常数：|Z| 随频率变化时，mean(1/|Z|²) 会被
    |Z| 最小的频段主导（通常高频端趋近 Rs），因此必须**逐例按干净谱**算。
    旧版用的 100/sqrt(2·SNR) 只算了 sigma 而漏掉另一个分量，系统性偏低。
    """
    z = np.asarray(z_true, complex)
    p = float(np.mean(np.abs(z) ** 2))
    snr_lin = 10 ** (snr_db / 10.0)
    inv2 = float(np.mean(1.0 / np.maximum(np.abs(z) ** 2, 1e-300)))
    return 100.0 * float(np.sqrt((p / snr_lin) * inv2))


def rwp_budget(z_true, snr_db, nparam):
    """返回 (纯噪声 RWP 尺度, 正确模型的预期 RWP 尺度)，单位百分比。

    第一项 `floor`：把「观测数据本身」当作拟合结果时相对干净真值的 RWP。
        已用蒙特卡洛核对（200 次实现，T1-a：MC 0.806% vs 公式 0.810%）。

    第二项 `expected`：RWP 是对**干净真值**算的，而正确模型能把 N 个点的
    噪声平均掉，故其误差不是逐点噪声而是**参数估计误差**传播：

        E[RWP_fit²] ≈ (p/N)·RWP_noise²   →   RWP_fit ≈ floor·sqrt(p/N)

    **这是渐近近似模型，不是恒等式。** 它的成立依赖：拟合目标函数与 RWP
    **同一相对 L2 加权形式**（不是同一个度量，详见
    criteria.objective_compatibility：目标分母是观测谱，判据分母是干净真值）、
    噪声在参数处局部线性化、有效自由度约等于 p。而纯噪声是绝对量上的同方差
    复高斯，RWP 却是相对量度，两者并不严格匹配，故 sqrt(p/N) 只能当作
    **预先登记的经验估计**，不作为对任何单条结果的精度承诺。

    实测交叉印证（仅量级）：B-3.2.3 在 60 dB 下 41 条的 RWP 均值 0.155%、
    最大 0.769%；本式对同类谱给出 0.16–0.35%。
    """
    floor = rwp_noise_floor_from_spectrum(z_true, snr_db)
    n = float(np.asarray(z_true).size)
    expected = floor * float(np.sqrt(float(nparam) / n))
    return floor, expected


def noisy_obs(z_clean, snr_db, seed):
    """按 B-3.2.3 完全相同的公式生成观测，并返回两个指纹。

    - `obs_sha1`：加噪后观测数组的指纹。
    - `draw_sha1`：标准正态抽样本身的指纹（不含 sigma 缩放），
      用于证明「同一组随机扰动模式」——配对用例靠它，而不是靠 seed 相同。
    """
    z_clean = np.asarray(z_clean, complex)
    rng = np.random.default_rng(seed)
    p = float(np.mean(np.abs(z_clean) ** 2))
    sigma = np.sqrt(p / (2 * 10 ** (snr_db / 10.0)))
    n = len(z_clean)
    a = rng.standard_normal(n)
    b = rng.standard_normal(n)
    z_obs = z_clean + sigma * (a + 1j * b)
    return (z_obs,
            hashlib.sha1(np.ascontiguousarray(z_obs).tobytes()).hexdigest(),
            hashlib.sha1(a.tobytes() + b.tobytes()).hexdigest())


def resolve_obs(case_id, obs_source, zmap, snrmap, seedmap, cache):
    """按 `obs_source` 解析出该用例**实际应使用的观测数组**。

    这是执行期也必须遵守的同一条规则：
      · 若 case_id 是某观测组的成员，则一律返回**规范成员生成的那一个数组**；
      · 否则用自己的干净谱生成。
    缓存保证组内成员拿到的是同一个 ndarray 对象（`is` 为真），
    而不只是哈希相同。

    为什么不能靠「同 seed 各算一份」：串联阻抗可交换，但浮点加法不可交换，
    `Rs+Z_RC+Z_ZARC` 与 `Rs+Z_ZARC+Z_RC` 末位不同（实测 1.9e-16），
    于是 P、sigma、z_obs 全都不同——各算一份得到的不是同一份观测。
    """
    src = obs_source.get(case_id, case_id)
    if src in cache:
        return cache[src]
    z_obs, sha, draw = noisy_obs(zmap[src], snrmap[src], seedmap[src])
    cache[src] = (z_obs, sha, draw)
    return cache[src]


def z_independent(Rs, arcs_phys, w):
    """独立物理正演：不经过生产模型的参数名映射与编译。

        RC   : Z = R / (1 + j·ω·R·C)
        ZARC : Z = R / (1 + R·Q·(j·ω)^n)
        total: Z = Rs + Σ Z_k

    `arcs_phys` 每项需含 type 与 R，RC 另含 C，ZARC 另含 Q、n。
    这个函数是自检的**独立参照**：它与 `MODELS[m]['z']` 走完全不同的代码路径，
    因此能验证「槽位→参数名→参数向量」这条链是否把物理量放对了位置。
    """
    w = np.asarray(w, float)
    z = np.full_like(w, float(Rs), dtype=complex)
    for a in arcs_phys:
        R = float(a['R'])
        if a['type'] == 'RC':
            z = z + R / (1.0 + 1j * w * R * float(a['C']))
        else:
            z = z + R / (1.0 + R * float(a['Q']) * (1j * w) ** float(a['n']))
    return z


def tau_zarc(R, Q, n):
    return (R * Q) ** (1.0 / n)


def q_from_tau(R, n, tau):
    """由物理上可解释的 τ 反解 Q：τ = (R·Q)^(1/n) → Q = τ^n / R。"""
    return tau ** n / R


def arc_param_map(model_name, arcs):
    """槽位 → 真实参数名。

    不能按槽位硬写 `R{i}/Q{i}/n{i}`：`compile_spec` 的 R 计数器与 C/C 计数器
    是**彼此独立**的，于是
        R + (R|C) + ARC  →  ['Rs','R1','C1','R2','Q1','n1']
    即第 2 条弧的 CPE 参数叫 Q1/n1，而它的 R 叫 R2。
    同一份生产代码还让 `decide` 的 τ 间距判据用 `R{i}` 去配 `Q{i}/n{i}`，
    在混合拓扑上因此配不出任何一条弧（见 STAGE_B325_DESIGN.md §6 R2）。

    这里按「同类元件出现顺序」还原真实命名：R 计数器、C 计数器、CPE 计数器
    各自递增，与 compile_spec 一致。
    """
    names = list(fe.MODELS[model_name]['param_names'])
    r_seq = [n for n in names if n.startswith('R') and n != 'Rs']
    c_seq = [n for n in names if n.startswith('C')]
    q_seq = [n for n in names if n.startswith('Q')]
    n_seq = [n for n in names if n.startswith('n')]
    ri = ci = qi = 0
    out = {}
    for a in arcs:
        slot = a['slot']
        m = dict(R=r_seq[ri])
        ri += 1
        if a['type'] == 'RC':
            m['C'] = c_seq[ci]
            ci += 1
        else:
            m['Q'] = q_seq[qi]
            m['n'] = n_seq[qi]
            qi += 1
        out[slot] = m
    # 自校验：映射覆盖的参数必须与模型声明完全一致
    covered = {'Rs'} | {v for m in out.values() for v in m.values()}
    assert covered == set(names), f'{model_name}: 映射 {sorted(covered)} != 声明 {sorted(names)}'
    return out


def f_peak_of(tau):
    return 1.0 / (2.0 * np.pi * tau)


# ---------------------------------------------------------------------------
# 用例定义
#   arcs 里存物理量（R + τ + n，或 R + C），Q 由脚本反解，避免手算错。
#   slot 是「串联顺序」，即参数名里的编号顺序（R1/Q1/n1 在前，R2/Q2/n2 在后）。
# ---------------------------------------------------------------------------
def case(case_id, T, title, Rs, arcs, model_truth, grid, snr_db, seed,
         pool, expected_chosen, acceptable, purpose, delta, extra=None):
    return dict(case_id=case_id, T=T, title=title, Rs=Rs, arcs=arcs,
                model_truth=model_truth, grid=grid, snr_db=snr_db, seed=seed,
                pool=pool, expected_chosen=expected_chosen,
                acceptable_chosen=acceptable, purpose=purpose,
                delta_vs_b323=delta, extra=extra or {})


P_T1 = ['V-K1-RC', 'V-K1-ZARC', 'V-K2-RC', 'V-K2-ZARC']
P_T2 = ['V-K1-ZARC', 'V-K1-RC', 'V-K2-ZARC', 'V-K2-RC']
P_T3 = ['V-K1-ZARC', 'V-K2-ZARC', 'V-K3-ZARC', 'V-K1-RC', 'V-K2-RC']
P_T4 = ['V-K2-RC-ZARC', 'V-K2-ZARC-RC', 'V-K2-ZARC', 'V-K2-RC',
        'V-K1-RC', 'V-K1-ZARC']
P_T5 = ['V-K2-RC', 'V-K2-ZARC', 'V-K2-RC-ZARC', 'V-K2-ZARC-RC', 'V-K1-RC']

CASES = [
    # ---------------- T1 单弧 RC：理想电容弧 ----------------
    case('T1-a', 'T1', '单弧 RC，中频峰 7.96 Hz，60 dB',
         Rs=10.0,
         arcs=[dict(slot=1, type='RC', R=200.0, C=1e-4)],
         model_truth='V-K1-RC', grid='mid', snr_db=60, seed=3101,
         pool=P_T1, expected_chosen=['V-K1-RC'], acceptable=['V-K1-RC'],
         purpose='理想电容弧必须由 RC 承接；ZARC 拟合该谱会把 n 推到 1.0 贴界，'
                 '验证「RC 变体存在」这一设计的实际效果。'
                 '与 T2-a 配对：同 seed、同 Rs/R/τ、同池，只把 n 由 1 改成 0.85。',
         extra=dict(paired_with='T2-a', pairing_basis='同 seed 的标准正态抽样 + '
                                                    '同 Rs/R/τ + 同候选池，只换真值拓扑'),
         delta='B-3.2.3 的 69 条全为 ZARC+ZARC；B-3.2.2 虽拟合过 RC，但模型是给定的、'
               '无候选竞争与 decide，判据仅 converged+rwp<10。此处测「选模」而非「拟合」。'),

    case('T1-b', 'T1', '单弧 RC，高频峰 796 Hz，60 dB',
         Rs=10.0,
         arcs=[dict(slot=1, type='RC', R=200.0, C=1e-6)],
         model_truth='V-K1-RC', grid='mid', snr_db=60, seed=3002,
         pool=P_T1, expected_chosen=['V-K1-RC'], acceptable=['V-K1-RC'],
         purpose='峰位换到高频，检验 RC 承接能力不依赖峰在频段中部。',
         delta='同上；且 B-3.2.3 的 τ 扫描只移动 ZARC 的 τ，未测高频 RC 弧的选模。'),

    case('T1-c', 'T1', '单弧 RC，318 Hz，40 dB',
         Rs=10.0,
         arcs=[dict(slot=1, type='RC', R=50.0, C=1e-5)],
         model_truth='V-K1-RC', grid='mid', snr_db=40, seed=3003,
         pool=P_T1, expected_chosen=['V-K1-RC'], acceptable=['V-K1-RC'],
         purpose='降噪到 40 dB，检验 RC/ZARC 竞争在噪声抬高后是否翻转'
                 '（ZARC 多一个参数，BIC 更吃亏，理论上更稳）。',
         delta='B-3.2.3 的 40 dB 只覆盖 ZARC+ZARC；此处 40 dB 下 RC 与 ZARC 同池竞争。'),

    # ---------------- T2 单弧 ZARC：n/R/Q 恢复 ----------------
    case('T2-a', 'T2', '单弧 ZARC，n=0.85，τ=20 ms，60 dB',
         Rs=10.0,
         arcs=[dict(slot=1, type='ZARC', R=200.0, tau=0.02, n=0.85)],
         model_truth='V-K1-ZARC', grid='mid', snr_db=60, seed=3101,
         pool=P_T2, expected_chosen=['V-K1-ZARC'], acceptable=['V-K1-ZARC'],
         purpose='典型压扁弧，ZARC 必须胜过参数更少的 RC（RC 拟合会丢 RSS）。'
                 '这是 T1 的对照组：与 T1-a 同 seed、同 Rs/R/τ、同池，'
                 '只把真值拓扑由 RC 改成 n=0.85。',
         delta='B-3.2.1 做过单弧，但未与 RC 同池竞争；此处补「复杂度是否值得」这一维。',
         extra=dict(paired_with='T1-a', pairing_basis='同 seed 的标准正态抽样 + '
                                                    '同 Rs/R/τ + 同候选池，只换真值拓扑')),

    case('T2-b', 'T2', '单弧 ZARC，n=0.90，τ=10 ms，60 dB',
         Rs=10.0,
         arcs=[dict(slot=1, type='ZARC', R=150.0, tau=0.01, n=0.90)],
         model_truth='V-K1-ZARC', grid='mid', snr_db=60, seed=3005,
         pool=P_T2, expected_chosen=['V-K1-ZARC'], acceptable=['V-K1-ZARC'],
         purpose='n 更接近 1，ZARC 相对 RC 的优势变小，检验判决仍在 ZARC 侧。',
         delta='同上。'),

    case('T2-c', 'T2', '单弧 ZARC，n=0.75，τ=50 ms，60 dB',
         Rs=10.0,
         arcs=[dict(slot=1, type='ZARC', R=300.0, tau=0.05, n=0.75)],
         model_truth='V-K1-ZARC', grid='mid', snr_db=60, seed=3006,
         pool=P_T2, expected_chosen=['V-K1-ZARC'], acceptable=['V-K1-ZARC'],
         purpose='强压扁弧，n 远离上界，检验 n 恢复精度与 RC 的明显劣化。',
         delta='同上。'),

    case('T2-d', 'T2', '单弧 ZARC，n=0.96（边界附近，仅记录）',
         Rs=10.0,
         arcs=[dict(slot=1, type='ZARC', R=200.0, tau=0.02, n=0.96)],
         model_truth='V-K1-ZARC', grid='mid', snr_db=60, seed=3007,
         pool=P_T2, expected_chosen=['V-K1-ZARC'], acceptable=['V-K1-ZARC', 'V-K1-RC'],
         purpose='n=0.96 已逼近硬门上界 0.98。此处只记录 chosen / n̂ / BIC 差，'
                 '不把「必须选 ZARC」写成判据——它是 T8 的前哨。',
         delta='B-3.2.3 scan D 已测双弧 n=0.99/1.0 的降维资格边界（报告 §6.4 定论：'
               '边界本身不触发降维）；此例增量只在「单弧 + RC 同池」，不重复该结论。'),

    # ---------------- T3 双弧 ZARC+ZARC：身份 + 复杂度 ----------------
    case('T3-a', 'T3', '双弧 ZARC，τ 比 100，n=0.90/0.80',
         Rs=10.0,
         arcs=[dict(slot=1, type='ZARC', R=100.0, tau=0.002, n=0.90),
               dict(slot=2, type='ZARC', R=300.0, tau=0.2, n=0.80)],
         model_truth='V-K2-ZARC', grid='wide', snr_db=60, seed=3008,
         pool=P_T3, expected_chosen=['V-K2-ZARC'], acceptable=['V-K2-ZARC'],
         purpose='两条弧的 R 与 n 都不同，身份必须按 (R, n) 配对而非按槽位；'
                 '同时检验 K=2 的 BIC 优于 K=1（复杂度被数据支持）。',
         delta='B-3.2.3 的 69 条里两弧 n 多为同值或近似，身份靠 τ 排序即可；'
               '本用例让 n 也参与区分，堵住「按槽位硬配」的假通过。'),

    case('T3-b', 'T3', '双弧 ZARC，R 相等 200/200，n=0.88/0.85',
         Rs=10.0,
         arcs=[dict(slot=1, type='ZARC', R=200.0, tau=0.005, n=0.88),
               dict(slot=2, type='ZARC', R=200.0, tau=0.5, n=0.85)],
         model_truth='V-K2-ZARC', grid='wide', snr_db=60, seed=3009,
         pool=P_T3, expected_chosen=['V-K2-ZARC'], acceptable=['V-K2-ZARC'],
         purpose='两弧 R 完全相同，只剩 n 与 τ 可区分。检验身份配对在'
                 '「R 退化」时不靠 R 排序也能成立。',
         delta='B-3.2.3 的 R 比固定 100:200，未测 R 相等这一退化情形。'),

    case('T3-c', 'T3', '双弧 ZARC，强弱 5:1，n=0.92/0.78',
         Rs=10.0,
         arcs=[dict(slot=1, type='ZARC', R=80.0, tau=0.001, n=0.92),
               dict(slot=2, type='ZARC', R=400.0, tau=0.1, n=0.78)],
         model_truth='V-K2-ZARC', grid='wide', snr_db=60, seed=3010,
         pool=P_T3, expected_chosen=['V-K2-ZARC'], acceptable=['V-K2-ZARC'],
         purpose='弱弧 R=80 只占 16%，检验弱弧参数是否仍可恢复、'
                 '以及 K=1 是否会被 BIC 误选（漏掉弱弧）。',
         delta='B-3.2.3 的强弱比最高 100:200=2:1，未测 5:1 的弱弧。'),

    # ---------------- T4 双弧 RC+ZARC：混合拓扑 ----------------
    case('T4-a', 'T4', '混合 RC(1.3 kHz)+ZARC(8 Hz)，RC 在前',
         Rs=10.0,
         arcs=[dict(slot=1, type='RC', R=60.0, C=2e-6),
               dict(slot=2, type='ZARC', R=250.0, tau=0.02, n=0.85)],
         model_truth='V-K2-RC-ZARC', grid='wide', snr_db=60, seed=3111,
         pool=P_T4, expected_chosen=['V-K2-RC-ZARC', 'V-K2-ZARC-RC'],
         acceptable=['V-K2-RC-ZARC', 'V-K2-ZARC-RC'],
         purpose='真值为混合拓扑，检验混合模型能否被选中，且 BIC 优于'
                 '全 ZARC（V-K2-ZARC）与全 RC（V-K2-RC）两个替代。'
                 '注意：Z_RC+Z_ZARC 与 Z_ZARC+Z_RC 是同一物理阻抗，'
                 '两个混合模型的**标签不可由数据判别**，故两者都算合格。',
         delta='B-3.2.2 拟合过 V-K2-RC-ZARC，但模型是给定的（fit_one），无同池竞争、'
               '无 decide；此处测的是「多拓扑同池时能否选到混合拓扑」。',
         extra=dict(shared_obs_group='T4ab',
                    shared_obs_note='与 T4-b 共用同一份观测数组（同 seed、同物理谱），'
                                    '用于顺序置换一致性检验；判据见 permutation_test。')),



    case('T4-b', 'T4', '混合 ZARC(8 Hz)+RC(1.3 kHz)，槽位对调',
         Rs=10.0,
         arcs=[dict(slot=1, type='ZARC', R=250.0, tau=0.02, n=0.85),
               dict(slot=2, type='RC', R=60.0, C=2e-6)],
         model_truth='V-K2-ZARC-RC', grid='wide', snr_db=60, seed=3111,
         pool=P_T4, expected_chosen=['V-K2-RC-ZARC', 'V-K2-ZARC-RC'],
         acceptable=['V-K2-RC-ZARC', 'V-K2-ZARC-RC'],
         purpose='与 T4-a 共用同一份观测数组，只是串联顺序不同。'
                 '因串联阻抗可交换，两者物理等价，**不要求**标签反转；'
                 '检验的是两次拟合的物理参数映射、RSS、BIC、复阻抗是否一致。',
         delta='同上；此例是「同一观测、两种等价参数化」的一致性检验，不是标签判别检验。',
         extra=dict(shared_obs_group='T4ab',
                    shared_obs_note='与 T4-a 共用同一份观测数组（同 seed、同物理谱）。',
                    permutation_test=dict(
                        pair='T4-a',
                        same_obs_required=True,
                        assert_z_obs_identical=True,
                        compare=['rss_w', 'bic', 'z_fit_max_absdiff',
                                 'physical_arc_params(R,tau,n)'],
                        not_compared=['model_label'],
                        note='模型名允许不同；比的是物理量与拟合量。'))),



    case('T4-c', 'T4', '混合 RC(200)+弱 ZARC(R=30)',
         Rs=10.0,
         arcs=[dict(slot=1, type='RC', R=200.0, C=1e-5),
               dict(slot=2, type='ZARC', R=30.0, tau=0.02, n=0.85)],
         model_truth='V-K2-RC-ZARC', grid='wide', snr_db=60, seed=3013,
         pool=P_T4, expected_chosen=['V-K2-RC-ZARC'],
         acceptable=['V-K2-RC-ZARC', 'V-K1-RC'],
         purpose='弱 ZARC 只占 13%，若被吞掉则退化为 V-K1-RC。'
                 '本用例预期「可能退化」，因此 acceptable 含 V-K1-RC，'
                 '但要求退化时必须能从 BIC 差与 R2 贴界记录中看出原因。'
                 '**选 K1-RC 只让判决轴通过，参数恢复轴必须记为未恢复**。',
         delta='B-3.2.2 的混合例未测弱弧；此处测「弱弧被吞后能否从 BIC/贴界看出原因」。',
         extra=dict(simplification_allowed=True,
                    omitted_arc_expected=['slot2(ZARC,R=30)'],
                    axis_note='chosen=V-K1-RC 时：dec_ok 可为 True（保守简化），'
                              'par_ok 必须为 omitted（弱弧参数不存在，不能算恢复成功），'
                              '总判为 ACCEPTED_SIMPLIFICATION 而非 PASS。')),

    case('T4-d', 'T4', '混合 RC+ZARC，40 dB',
         Rs=10.0,
         arcs=[dict(slot=1, type='RC', R=60.0, C=2e-6),
               dict(slot=2, type='ZARC', R=250.0, tau=0.02, n=0.85)],
         model_truth='V-K2-RC-ZARC', grid='wide', snr_db=40, seed=3014,
         pool=P_T4, expected_chosen=['V-K2-RC-ZARC'],
         acceptable=['V-K2-RC-ZARC', 'V-K2-ZARC'],
         purpose='噪声抬高后混合拓扑是否仍可分辨；允许退回 V-K2-ZARC（ZARC 可'
                 '用 n→1 吸收理想电容），但必须记录退回原因。'
                 '退回 V-K2-ZARC 是**允许的近似模型选择**，不等于真实拓扑恢复成功：'
                 '参数按 (R, τ) 比，RC 弧的 n 与理想值 1.0 比。',
         delta='同上。',
         extra=dict(simplification_allowed=True,
                    omitted_arc_expected=[],
                    axis_note='chosen=V-K2-ZARC 时：两弧都在，无省略；'
                              'RC 弧以 ZARC 参数化，按 R/τ 比、n 对 1.0 比；'
                              'par_ok 可为 True，但必须记录 parametrization_shift。')),

    # ---------------- T5 双弧 RC+RC ----------------
    case('T5-a', 'T5', '双 RC，τ 比 40（15.9 Hz / 0.40 Hz）',
         Rs=10.0,
         arcs=[dict(slot=1, type='RC', R=100.0, C=1e-4),
               dict(slot=2, type='RC', R=200.0, C=2e-3)],
         model_truth='V-K2-RC', grid='wide', snr_db=60, seed=3015,
         pool=P_T5, expected_chosen=['V-K2-RC'], acceptable=['V-K2-RC'],
         purpose='两条理想电容弧，V-K2-RC 必须胜出；检验 ZARC 是否靠多出的 n'
                 '参数虚假胜出，以及混合模型是否被误选。',
         delta='B-3.2.2 拟合过 V-K2-RC 但未与 ZARC 同池；此处直接对照「复杂度是否值得」。'),

    case('T5-b', 'T5', '双 RC，τ 比 62.5（250 Hz / 0.64 Hz）',
         Rs=10.0,
         arcs=[dict(slot=1, type='RC', R=80.0, C=5e-5),
               dict(slot=2, type='RC', R=250.0, C=1e-3)],
         model_truth='V-K2-RC', grid='wide', snr_db=60, seed=3016,
         pool=P_T5, expected_chosen=['V-K2-RC'], acceptable=['V-K2-RC'],
         purpose='换一组 τ 与 R，避免只测一组数就下结论。',
         delta='同上。'),

    case('T5-c', 'T5', '双 RC，40 dB',
         Rs=10.0,
         arcs=[dict(slot=1, type='RC', R=100.0, C=1e-4),
               dict(slot=2, type='RC', R=200.0, C=2e-3)],
         model_truth='V-K2-RC', grid='wide', snr_db=40, seed=3017,
         pool=P_T5, expected_chosen=['V-K2-RC'], acceptable=['V-K2-RC'],
         purpose='噪声抬高后双 RC 是否仍被正确识别（C 的估计对噪声更敏感）。',
         delta='同上。'),
]


# ---------------------------------------------------------------------------
# 预先登记的验收阈值（三批通用，执行后不得因结果不利而放宽）
# ---------------------------------------------------------------------------
def criteria_for(snr_db, topology, floor, expected, nparam, npts):
    """按拓扑与 SNR 给出预登记阈值。这里的数字在跑拟合之前就固定。

    `floor` / `expected` 由该例**干净真值谱**与其参数量、点数算出
    （见 rwp_noise_floor_from_spectrum 与 rwp_budget），不是只由 SNR 决定的常数。
    """
    # RWP 上限：正确模型预期 RWP 的 3 倍，但不低于绝对兜底 0.5%（60 dB）/ 2%（40 dB）
    base = 0.5 if snr_db >= 60 else 2.0
    rwp_max = max(3.0 * expected, base)
    single = (topology == 'single')
    return dict(
        rwp_max_percent=round(rwp_max, 4),
        rwp_noise_floor_percent=round(floor, 4),
        rwp_expected_fit_percent=round(expected, 4),
        rwp_max_rule='max(3 x rwp_expected_fit_percent, 0.5 @>=60dB else 2.0)',
        rwp_budget_inputs=dict(nparam=int(nparam), n_points=int(npts)),
        # 交叉印证：上一阶段同类谱的**描述性统计**（只作量级参照，不参与定阈值）
        prior_stage_reference=dict(
            source='B-3.2.3 / B323_scan_results.json',
            rwp_60dB=dict(n=41, mean=0.1546, max=0.7694,
                          grids='mid 24 条 + wide 17 条'),
            rwp_40dB=dict(n=24, mean=3.6510, max=31.0921,
                          grids='mid 12 条 + wide 12 条'),
            note_60dB='60 dB 组基本为正常拟合，可作量级参照。',
            note_40dB='40 dB 组是**全部 24 条样本的描述性统计**，其中包含明显'
                      '退化案例（最大 31.09%，含参数恢复失败与拟合失败）；'
                      '它**不是**「40 dB 良好拟合精度」的证据，不能据此声称'
                      '本式已被良好拟合验证。',
            usage='仅核对本式给出的量级是否与历史实测同阶；不用于定阈值，'
                  '也不得因本轮结果反向调整已登记的 rwp_max。'),
        # 优化目标与 RWP 度量的相容性（已核对生产代码）
        objective_compatibility=dict(
            fit_objective='_weights_for_z 返回 1/max(|Z|,floor)，拟合目标 '
                          'Σ|ΔZ·w|² = Σ(|ΔZ|/max(|Z|,floor))²；远离 floor '
                          '时为相对 L2(1/|Z|) 形式',
            cost_semantics='SciPy least_squares 的 cost 是半平方和：'
                           'cost = 0.5·Σ|r|²，其中 r=(Zm−Z_obs)·w；'
                           '引擎 rss_w = 2·cost = Σ|Zm−Z_obs|²/|Z_obs|²'
                           '（fit_engine.py:1297-1303）',
            engine_rwp='BIC 用的 n = 2·N_pts（实部+虚部）。引擎自报 '
                       'rwp_w·100 = sqrt(2·rss_w/n) = sqrt(rss_w/N_pts)'
                       '（fit_engine.py:1304-1310）；把 rss_w 当作残差平方和'
                       '后再乘 2 会重复计因子 2，这是此前表述的因子 2 错位。',
            strict_identity='【恒等式，仅同一参考谱成立】若参考谱固定为同一条 '
                            'Z_ref（例如拿观测谱同时做残差分母和 RWP 分母），'
                            '则 rwp_w·100 = 100·sqrt(mean(|Zm−Z_ref|²/|Z_ref|²)) '
                            '严格成立，前提是远离 floor 且 mask 相同。',
            same_form_only='【仅同形式，非恒等】判据 RWP 的分母是干净真值 '
                           'Z_true，引擎 rwp_w 的分母是观测谱 Z_obs；两者同为 '
                           '相对 L2(1/|Z|) 形式，但参考对象不同，'
                           'Z_obs = Z_true + ε ⇒ 数值不能互换，也不存在恒等式。',
            conclusion='目标函数与判据 RWP 是「同一相对 L2 加权形式」，'
                       '不是「同一个度量」。可据此用自由度收缩近似描述'
                       '最优解离真值多远（仍为渐近近似、非严格承诺），'
                       '但绝不能把引擎 rwp_w 直接当成判据 RWP。'),
        # 参数恢复：R 相对误差；τ 相对误差；n 绝对误差
        tol_R_percent=3.0 if single else 5.0,
        tol_tau_percent=5.0 if single else 8.0,
        tol_n_abs=0.02 if single else 0.03,
        tol_C_percent=5.0 if single else 8.0,
        # 可辨识性：直接引用 decide 已冻结的门限，不自定新门
        require_no_identifiability_hard_gate=True,
        rel_se_max=0.5,          # 与 decide 硬门一致
        tau_sep_min_dec=0.5,     # 与 decide 硬门一致
        frac_best_min=0.5,       # 与 decide 硬门一致
        # τ 间距在「无 Q/n 参数」的拓扑（纯 RC、混合）上算不出来，decide 此时
        # 本来就不施加该门。执行时按 record_only 处理：记录 nan 与原因，
        # 不以 nan 判失败，也不以 nan 判通过——id_ok 只由 hard 门清单决定。
        tau_sep_when_nan='record_only',
        # 判决：chosen 必须落在 acceptable_chosen
        require_chosen_in_acceptable=True,
        # 参数恢复的比对规则（物理量优先，参数化差异单独记录）
        par_rules=dict(
            always_compare=['R', 'tau'],
            compare_n='only_when_both_sides_have_n',
            n_vs_ideal_when='truth_is_RC_and_fit_is_ZARC',
            n_ideal_value=1.0,
            omitted_arc_result='omitted',
            identity_match_by=['R', 'tau', 'n'],
            identity_match_not_by=['slot'],
        ),
        # 总判口径：判决合理但真值弧被省略时，不得记为 PASS
        verdict_policy=dict(
            PASS='fit_ok and par_ok is True and id_ok and dec_ok',
            ACCEPTED_SIMPLIFICATION="fit_ok and par_ok == 'omitted' and id_ok and dec_ok",
            FAIL='otherwise',
            note='par_ok 三值：True / False / "omitted"；"omitted" 表示真值弧在 '
                 'chosen 中不存在，参数无从比较，必须显式记录 omitted_truth_arcs。',
        ),
    )


def build():
    out = []
    problems = []
    zmap = {}
    snrmap = {}
    seedmap = {}
    obscache = {}

    # 观测组的规范成员 = 组内**第一个**出现的用例（CASES 顺序）
    obs_source = {}
    _first = {}
    for c in CASES:
        g = (c.get('extra') or {}).get('shared_obs_group')
        if not g:
            continue
        if g not in _first:
            _first[g] = c['case_id']
        elif c['case_id'] != _first[g]:
            obs_source[c['case_id']] = _first[g]

    for c in CASES:
        grid = GRIDS[c['grid']]
        f = np.asarray(grid, float)
        w = 2 * np.pi * f
        Rs = c['Rs']

        # --- 1) 把物理量翻成参数向量（按真实参数名，不按槽位硬写） ---
        amap = arc_param_map(c['model_truth'], c['arcs'])
        params = {'Rs': float(Rs)}
        arcs_out = []
        for a in c['arcs']:
            i = a['slot']
            nm = amap[i]
            if a['type'] == 'RC':
                C = float(a['C'])
                R = float(a['R'])
                tau = R * C
                params[nm['R']] = R
                params[nm['C']] = C
                arcs_out.append(dict(slot=i, type='RC', R=R, C=C,
                                     tau=tau, f_peak=1.0 / (2 * np.pi * tau),
                                     Q=None, n=None,
                                     param_names=dict(nm)))
            else:
                R = float(a['R'])
                n = float(a['n'])
                tau = float(a['tau'])
                Q = q_from_tau(R, n, tau)
                params[nm['R']] = R
                params[nm['Q']] = Q
                params[nm['n']] = n
                arcs_out.append(dict(slot=i, type='ZARC', R=R, C=None,
                                     tau=tau, f_peak=1.0 / (2 * np.pi * tau),
                                     Q=Q, n=n, param_names=dict(nm)))

        # --- 2) 与模型 param_names 对齐，求值验证映射正确 ---
        md = fe.MODELS.get(c['model_truth'])
        if md is None:
            problems.append(f"{c['case_id']}: 模型 {c['model_truth']} 不在 MODELS 里")
            continue
        pnames = md['param_names']
        missing = [p for p in pnames if p not in params]
        extra = [p for p in params if p not in pnames]
        if missing or extra:
            problems.append(f"{c['case_id']}: 参数名不匹配 missing={missing} extra={extra}")
            continue
        pvec = np.array([params[p] for p in pnames], float)
        z_true = md['z'](w, pvec)

        # --- 2b) 独立物理正演对照（不复用 arc_param_map 作依据） ---
        # 独立路径：直接用 R/(1+jwRC) 与 R/(1+RQ(jw)^n) 逐弧相加。
        # 生产路径：按 param_names 顺序装配参数向量后调 md['z']。
        # 两者一致 → 证明「槽位→参数名→参数向量」这条链把物理量放对了位置。
        z_ind = z_independent(Rs, arcs_out, w)
        denom = np.maximum(np.abs(z_true), 1e-300)
        ind_abs = float(np.max(np.abs(z_ind - z_true)))
        ind_rel = float(np.max(np.abs(z_ind - z_true) / denom)) * 100.0

        # 负对照：把首个非 Rs 参数放大 1.01，独立正演不变、生产正演必须变。
        # 若这个对照也「一致」，说明该自检没有区分力，不能作为证据。
        ctrl_rel = 0.0
        for i, nm in enumerate(pnames):
            if nm == 'Rs':
                continue
            p2 = pvec.copy()
            p2[i] = p2[i] * 1.01
            z2 = md['z'](w, p2)
            ctrl_rel = float(np.max(np.abs(z2 - z_true) / denom)) * 100.0
            break

        if ind_rel > 1e-6:
            problems.append(
                f"{c['case_id']}: 独立正演与生产模型不一致 "
                f"max_rel={ind_rel:.3e}%（参数映射可能错位）")
        if ctrl_rel < 1e-3:
            problems.append(
                f"{c['case_id']}: 独立正演自检无区分力（1% 参数扰动只造成 "
                f"{ctrl_rel:.3e}% 阻抗变化）")

        # --- 3) 峰值频率是否落在频段内（留 1 dec 余量） ---
        f_lo, f_hi = f.min() * 10, f.max() / 10
        for a in arcs_out:
            if not (f_lo <= a['f_peak'] <= f_hi):
                problems.append(
                    f"{c['case_id']}: slot{a['slot']} 峰 {a['f_peak']:.3g} Hz "
                    f"越出可用频段 [{f_lo:.3g}, {f_hi:.3g}]")

        # --- 4) τ 比（双弧用） ---
        taus = [a['tau'] for a in arcs_out]
        tau_ratio = (max(taus) / min(taus)) if len(taus) > 1 else None

        topo = 'single' if len(arcs_out) == 1 else (
            'dual_hom' if len({a['type'] for a in arcs_out}) == 1 else 'dual_mixed')

        floor, expected = rwp_budget(z_true, c['snr_db'], len(pnames))

        # --- 5) 观测数组：按 obs_source 解析，组内成员拿到**同一个数组** ---
        # 注意不是「同 seed 各算一份、再把哈希改成一样」。解析器走的是执行期
        # 同一条路径：先看本用例是否指定了 obs_source，是则取规范成员的数组。
        zmap[c['case_id']] = z_true
        snrmap[c['case_id']] = c['snr_db']
        seedmap[c['case_id']] = c['seed']
        z_obs_used, obs_sha1, draw_sha1 = resolve_obs(
            c['case_id'], obs_source, zmap, snrmap, seedmap, obscache)

        out.append(dict(
            case_id=c['case_id'], T=c['T'], title=c['title'],
            topology_truth=[a['type'] for a in arcs_out],
            model_truth=c['model_truth'],
            Rs=float(Rs),
            arcs=arcs_out,
            tau_ratio=(round(tau_ratio, 4) if tau_ratio else None),
            params_truth={k: float(v) for k, v in params.items()},
            param_order=list(pnames),
            freq=dict(grid=c['grid'], f_min=float(f.min()), f_max=float(f.max()),
                      n_points=int(len(f))),
            snr_db=c['snr_db'], seed=c['seed'],
            obs_fingerprint=dict(
                obs_sha1=obs_sha1, noise_draw_sha1=draw_sha1,
                obs_source_case=obs_source.get(c['case_id'], c['case_id']),
                obs_build_rule='build from obs_source_case clean spectrum, '
                               'then reuse that exact array; never regenerate',
                n_points=int(len(z_obs_used)),
                dtype=str(np.asarray(z_obs_used).dtype),
                formula='sigma*(randn+1j*randn), '
                        'sigma=sqrt(P/(2*SNR)), P=mean|Z_clean|^2'),
            pool=list(c['pool']),
            expected_chosen=c['expected_chosen'],
            acceptable_chosen=c['acceptable_chosen'],
            criteria=criteria_for(c['snr_db'], topo, floor, expected,
                                  len(pnames), len(f)),
            purpose=c['purpose'],
            delta_vs_b323=c['delta_vs_b323'],
            self_check=dict(
                # 独立物理正演 vs 生产模型正演：这是参数映射的**独立**证据
                independent_forward=dict(
                    method='Rs + Σ R/(1+jωRC) 与 R/(1+RQ(jω)^n)，逐弧相加',
                    max_abs_diff=ind_abs,
                    max_rel_diff_percent=ind_rel,
                    passed=bool(ind_rel <= 1e-6)),
                # 负对照：1% 参数扰动必须被这套比对察觉
                discrimination_control=dict(
                    method='首个非 Rs 参数 ×1.01',
                    max_rel_diff_percent=ctrl_rel,
                    passed=bool(ctrl_rel >= 1e-3)),
                param_names_match=True,
                note='旧版的 rss_truth（同一函数求值两次恒为 0）已移除：'
                     '它只证明重复求值一致，不能验证参数映射。',
            ),
            **c['extra'],
        ))

    # --- 6) 分组一致性硬校验：比**实际数组**，不是比元数据 ---
    # 同一观测组（如 T4-a/T4-b）必须真的是同一份 z_obs，否则「置换一致性」
    # 就退化成「两条不同噪声谱的巧合比较」。
    by_id = {r['case_id']: r for r in out}
    groups = {}
    for r in out:
        g = r.get('shared_obs_group')
        if g:
            groups.setdefault(g, []).append(r)
    for g, rows in groups.items():
        src = obs_source.get(rows[-1]['case_id'], rows[0]['case_id'])
        z_src_obs, sha_src, _ = resolve_obs(src, obs_source, zmap, snrmap,
                                            seedmap, obscache)
        # 干净谱：物理等价，但浮点末位会差（加法不可交换），只作为说明记录
        rel = 0.0
        for r in rows:
            if r['case_id'] == src:
                continue
            a, b = zmap[r['case_id']], zmap[src]
            rel = max(rel, float(np.max(np.abs(a - b)
                                        / np.maximum(np.abs(b), 1e-300))))
        for r in rows:
            # 按执行期同一条规则再解析一次，拿到该用例**实际会传给拟合**的数组
            z_obs_mine, sha_mine, _ = resolve_obs(r['case_id'], obs_source,
                                                  zmap, snrmap, seedmap, obscache)
            same_obj = (z_obs_mine is z_src_obs)
            same_val = bool(np.array_equal(z_obs_mine, z_src_obs))
            same_shape = (np.asarray(z_obs_mine).shape
                          == np.asarray(z_src_obs).shape)
            same_sha = (sha_mine == sha_src)
            r['obs_fingerprint']['obs_sha1'] = sha_mine
            r['obs_fingerprint']['obs_source_case'] = obs_source.get(
                r['case_id'], r['case_id'])
            r['obs_reuse'] = dict(
                source_case=src,
                same_object=bool(same_obj),
                same_shape=bool(same_shape),
                array_equal=same_val,
                sha_equal=bool(same_sha),
                note='same_object 只对规范成员及其别名成立；判定以 '
                     'same_shape + array_equal + sha_equal 为准。')
            # shared_obs_verified 必须来自真实数组比较
            r['shared_obs_verified'] = bool(same_shape and same_val and same_sha)
            r['clean_spectrum_max_reldiff'] = rel

            # 负对照：按**自己的** seed 独立重算一份，比较必须能发现不同
            z_ind_obs, sha_ind, _ = noisy_obs(zmap[r['case_id']],
                                              snrmap[r['case_id']],
                                              seedmap[r['case_id']])
            ind_equal = bool(np.array_equal(z_ind_obs, z_src_obs))
            r['obs_reuse']['independent_regen_equal'] = ind_equal
            r['obs_reuse']['independent_regen_sha'] = sha_ind
            # 规范成员的「独立重算」就是它自己，必然相等，无区分意义；
            # 该字段只对非规范成员构成负对照。
            r['obs_reuse']['negative_control_applicable'] = bool(
                r['case_id'] != src)
            if r['case_id'] != src and ind_equal:
                problems.append(
                    f"{r['case_id']}: 独立重算竟与规范观测完全相同——"
                    f"负对照无区分力，无法证明复用生效")
            if not r['shared_obs_verified']:
                problems.append(
                    f"{r['case_id']}: 与规范成员 {src} 的观测数组不一致 "
                    f"(shape={same_shape}, equal={same_val}, sha={same_sha})")
        if rel > 1e-12:
            problems.append(
                f'观测组 {g}: 各成员干净谱相对差 {rel:.2e} 超过 1e-12，'
                f'说明它们并非同一物理系统，不能共用观测')

    # 配对组（如 T1-a/T2-a）：真值谱不同，z_obs 必然不同，但标准正态抽样必须
    # 完全一致，这样两者的差异只来自真值拓扑本身，而不是另一次随机实现。
    for r in out:
        pw = r.get('paired_with')
        if not pw:
            continue
        o = by_id.get(pw)
        if o is None:
            problems.append(f"{r['case_id']}: paired_with={pw} 不存在")
            continue
        same_draw = (r['obs_fingerprint']['noise_draw_sha1']
                     == o['obs_fingerprint']['noise_draw_sha1'])
        r['paired_noise_draw_identical'] = bool(same_draw)
        if not same_draw:
            problems.append(
                f"{r['case_id']} 与 {pw} 的扰动模式不一致（配对设计失效）")

    return out, problems


def main():
    matrix, problems = build()
    doc = dict(
        stage='B-3.2.5',
        batch=1,
        batch_scope=['T1', 'T2', 'T3', 'T4', 'T5'],
        status='DESIGN_ONLY_NOT_EXECUTED',
        engine='fit_engine.fit_spectrum (real LS engine + real decide)',
        noise_model='complex Gaussian, var(Re)=var(Im)=P_signal/(2*SNR_linear)',
        grids={k: dict(n=len(v), f_min=float(v.min()), f_max=float(v.max()))
               for k, v in GRIDS.items()},
        note='本文件只含输入与预登记阈值；拟合结果另存 B325_batch1_results.json。',
        n_cases=len(matrix),
        cases=matrix,
    )
    dest = os.path.join(HERE, 'B325_test_matrix_batch1.json')
    json.dump(doc, open(dest, 'w', encoding='utf-8'), indent=2, ensure_ascii=False)

    print(f'cases={len(matrix)}  problems={len(problems)}')
    for p in problems:
        print('  [!]', p)
    print()
    print(f"{'case':<7}{'topo':<12}{'model':<15}{'tau_ratio':<11}"
          f"{'rwp_max':<9}{'seed':<7}peak Hz")
    for c in matrix:
        pk = ', '.join(f"{a['f_peak']:.3g}" for a in c['arcs'])
        print(f"{c['case_id']:<7}{'-'.join(c['topology_truth']):<12}"
              f"{c['model_truth']:<15}"
              f"{(c['tau_ratio'] if c['tau_ratio'] else '-'):<11}"
              f"{c['criteria']['rwp_max_percent']:<9}{c['seed']:<7}{pk}")
    print()
    print('saved:', dest)
    return 1 if problems else 0


if __name__ == '__main__':
    sys.exit(main())
