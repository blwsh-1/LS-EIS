# -*- coding: utf-8 -*-
"""面板拟合引擎：独立副本，不改 bmdrt 的 bm_*.py（文件锁/身份契约）。

复用：
  - circuit_builder.py（通用电路构建器，与 MoO3 工程同一份）
  - fit 核心从 moo3_analysis/fit_models.py 精简移植（fit_one / decide_topology）
  - 导入用父目录的 spectrum_io.parse（csv/xlsx/txt/z 等）

适合交互式批量：不做 NUTS，走加权复数最小二乘 + 多起点 + BIC/门判据。
NUTS 仍可经 bmdrt.py 原入口跑，面板不替代、不改写它的产物。
"""
from __future__ import annotations

import os
import re
import subprocess
import threading
import numpy as np
# scipy.optimize + scipy.stats 合计要 1.26 s，占整个启动时间的一半，但两者都只在
# 真正拟合时才用到（least_squares 一处、differential_evolution 一处、student_t
# 的 ppf 一处）。改成首次调用时再导入：启动快 1.2 s，代价是第一次点「开始拟合」
# 多等 1.2 s——而那一轮本来就要跑几秒到几十秒，用户感知不到。
_LAZY_FN = {}


def _lazy(mod, name):
    key = (mod, name)
    fn = _LAZY_FN.get(key)
    if fn is None:
        fn = getattr(__import__(mod, fromlist=[name]), name)
        _LAZY_FN[key] = fn
    return fn


def least_squares(*a, **kw):
    return _lazy('scipy.optimize', 'least_squares')(*a, **kw)


def differential_evolution(*a, **kw):
    return _lazy('scipy.optimize', 'differential_evolution')(*a, **kw)


class _StudentT:
    """student_t.ppf(...) 的惰性代理：只有区间估计那一处用到。"""

    def __getattr__(self, name):
        return getattr(_lazy('scipy.stats', 't'), name)


student_t = _StudentT()

from circuit_builder import build_circuit, register_templates, CATALOG
from na_family import NA_ALL, NA_CORE
from lit_lib import P_CONFIGS, register_p
from x_family import (TOPOLOGIES as X_TOPOLOGIES, register_x as register_x_models,
                      x_feature_diag as _x_feature_diag,
                      normal_arc_numbers as _x_normal_arc_numbers,
                      diffusion_param_suffix as _x_diff_suffix)

MODELS = {}
TEMPLATES = register_templates(MODELS)
# ---------------------------------------------------------------------------
# 模型命名规范（2026-12-01 统一）
#   名称 = V-K<K>-<弧类型>[-<扩散>][-L]
#     弧类型   ZARC（R‖CPE，即 bmdrt zeta=1 基底）| RC（理想电容）
#     扩散     W（半无限）| Ws（有限长透射 tanh）| Wo（有限长阻挡 coth）
#   例：V-K2-ZARC-W  = Rs + (R‖Q) + (R‖Q) + Warburg
#   circuit 字段为标准电路串（circuit_builder 语法），alias 为旧名，保证
#   旧结果/脚本/导出 CSV 仍能对上。
#   元件口径与 bmdrt 一致：Wo = R_W·coth(√(jωτ_D))/√(jωτ_D)（bm_diff.z_wopen），
#   Ws = R_W·tanh(·)/·（bm_diff.z_wshort），W = σ/√(jω)。
# ---------------------------------------------------------------------------
K_SCAN_MAX = 4          # K 扫描上限（bmdrt 原生 K_MAX=5，面板默认 4）
# C4 剪枝阈值：同一扩散档内某 K 的参数相关系数已达此值（解已病态、协方差
# 近乎奇异），更大的 K 不再单独拟合。0.9995（Q13，2026-12-31 落默认；原
# 0.995 会把 state_IV 的 X-RSER-K3-ZARC-W 误剪）；剪枝条件同时改为严格更高
# K（kk > 触发K），见 fit_pipeline._c4_skip_hit。设成 1.01 可关闭剪枝；
# 回滚旧口径：BMDRT_PRUNE_CORR=0.995 BMDRT_PRUNE_STRICT=0。
PRUNE_CORR = 0.9995
ARC_TYPE = {'ZARC': 'ARC', 'RC': '(R|C)'}


# ---------------------------------------------------------------------------
# 候选闸（展示层）：跨族合并那一步只按 RMSE 排序，不设门——于是 T15/T16
# 采样失败、或者让用户只勾了 V 族，表里剩下的「候选」会清一色是 V 族，
# 看起来像 V 族绕过了门禁。这里按**族**给候选行打标，不删行（删行会动
# already-saved 结果的可追溯性），只在 verdict/alarm 里写明为什么它不该
# 被当成「这一族的赢家」。
#   · V 族候选行 = BMDRT_K{k}，是同一支 bm_real.run 扫出来的**其他 K**
#     （alt-K），winner 本身仍是 BMDRT_AUTO_K{k}，与面板 rankCell 的口径
#     （前 3 名）一致；跨电位比较请用 winner / chosen 列。
#   · n/a 族若一个可用模型都没跑成（采样失败），合并后的「候选」里就只剩
#     V，这时 reason 必须写清楚，否则看起来像自动判族只跑了一族。
# ---------------------------------------------------------------------------
FAMILY_OF_PREFIX = (('BMDRT_AUTO_', 'V'), ('BMDRT_', 'V'),
                    ('BAYES_V_', 'V'), ('V-K', 'V'),
                    ('X-PALL-', 'X'), ('X-QSER-', 'X'), ('X-RSER-', 'X'),
                    ('N-', 'NA'), ('P-', 'P'),
                    # 旧模板 T01–T14 属于串联骨架（T15–T18 自己带 family 字段，
                    # 走上面那条分支，不受这一行影响）。早先这里写的是 ('T1','NA')，
                    # 把 T10/T11/T12/T13/T14 全误标成了嵌套族。
                    ('T', 'V'),
                    ('CUSTOM', 'CUSTOM'))


def name_family(name):
    """模型名 → 骨架标签（'V' 串联 / 'NA' 嵌套 / 'P' 并列 / 'CUSTOM' / ''）。

    先看模型自己声明的 family 字段（P 族和 n/a 的扩展变体都显式写了），
    再退回前缀表。前缀表兜住拟合期拼出来的名字（BAYES_V_K1_W 这类不在
    MODELS 里的），所以两条路都要留。
    """
    s = str(name or '')
    md = MODELS.get(s) if isinstance(MODELS, dict) else None
    if md and md.get('family'):
        return str(md['family'])
    for pfx, fam in FAMILY_OF_PREFIX:
        if s.startswith(pfx):
            return fam
    return ''


def canonical_model_name(name):
    """同构模型的规范名（Stage A）：如 X-RSER-K1-ZARC-W → N-nested1-W。

    模型元数据 `equivalent_of` 指向规范名（当前仅 X-RSER-K1 与 N-nested1
    同电路）；无别名或规范名不在 MODELS 时原样返回。候选池组装与去重使用。
    """
    s = str(name or '')
    md = MODELS.get(s) if isinstance(MODELS, dict) else None
    eq = md.get('equivalent_of') if isinstance(md, dict) else None
    if eq and (not isinstance(MODELS, dict) or eq in MODELS):
        return str(eq)
    return s


def is_duplicate_alias(name):
    """是否为已登记的同构别名（原注册名保留，但 AUTO 候选池不再重复计数）。"""
    md = MODELS.get(str(name or '')) if isinstance(MODELS, dict) else None
    return bool(isinstance(md, dict) and md.get('equivalent_of'))


def _samp_brief(p):
    """把采样越线项压成一句：R̂=1.669/ESS=5/div=63。无诊断则返回空串。

    展示层专用：两条判族路径（bmdrt_auto 与 merge）都要把“未过门禁”说清，
    只写“未收敛”用户看不出差多少——0005mA 上 K2 的 R̂=1.669 与 K3 的
    1.031 在旧文案里长得一模一样。
    """
    def _f(x):
        try:
            x = float(x)
            return x if np.isfinite(x) else None
        except (TypeError, ValueError):
            return None
    bits = []
    r, b, t = _f(p.get('rhat_max')), _f(p.get('bulk_min')), _f(p.get('tail_min'))
    d = _f(p.get('divergences'))
    if r is not None and r > 1.01:
        bits.append('R̂=%.3f' % r)
    if b is not None and b < 400:
        bits.append('ESS=%.0f' % b)
    elif t is not None and t < 400:
        bits.append('ESS=%.0f' % t)
    if d:
        bits.append('div=%d' % int(d))
    return '/'.join(bits)


#: bm_real.select_k 在「没做过 K 比较」时写这个状态（单 K 单跑、K_force
#: 固定 K、ls_fastk 指定 K 都会走到）。它不是门禁结论，只是「没比过」。
_NO_COMPARE = 'not_compared'


def _gate_attribution(st, gr):
    """bmdrt 的 selection_status / grade → 一句话归因（原因 + 要不要补预算）。

    为什么不能一句「门禁未过、采样预算不足」包打天下：`selection_status`
    有四种来源，只有一种是预算问题，其余三种说「加 warmup/samples」是把
    用户往错的方向推。

      · not_compared  ← len(res_list)==1，压根没跑 compare_models / select_k。
                        全自动档传 krange='K,K' 时**每条谱都是这个状态**，
                        旧文案把它写成「门禁未过（rejected/grade=2）」，
                        而 grade=2 恰恰是严格通过——状态与分级直接打架。
      · rejected      ← 分两种情况：grade≥1 说明被硬筛掉的不是采样而是物理/
                        LOO 规则（φζ>1、Pareto-k、LOO 不可用），加预算没用；
                        grade=0 才是采样真的没过。按 grade 分开说。
      · degraded      ← 只到「可用」档（grade=1）。差点没到严格线，补预算
                        有救，但也可能只是模型本身不合格——两种都说。
      · exploratory   ← quick 档（800/400/2）。预算与严格线不在同一尺度，
                        这不是「模型被否证」，就是预算不足，只能重跑正式档。

    返回 (tag, why, remedy)，三者都可能是空串。tag 是给候选行/说明用的
    短归类词，why 是原因，remedy 是建议动作。
    """
    st = str(st or '')
    try:
        g = int(gr) if gr is not None and str(gr) != '' else None
    except (TypeError, ValueError):
        g = None
    if st == _NO_COMPARE:
        return ('未做 K 比较',
                '本次只跑了一个 K（krange 固定或 fast_k 指定），'
                '没跑 compare_models / select_k，'
                + ('该 K 采样已达严格线' if g == 2 else
                   '该 K 采样只到「可用」档' if g == 1 else
                   '该 K 采样未过门禁' if g == 0 else '采样分级未知'),
                '这不是模型选择结论：要比较 K 请放开 K 扫描')
    if st == 'exploratory':
        return ('quick 档探索性结果',
                '采样预算 800/400/2，与严格收敛线（R̂≤1.01/ESS≥400/div=0）'
                '不在同一尺度，因此判 rejected/degraded **不代表模型被否证**',
                '要引用 K 请用正式档（3000/1000/3）重跑，别加大当前的 quick 档')
    if st == 'converged' and g == 2:
        # 正常通过：调用方通常在进本函数前就跳过这一档，但状态是
        # converged 而 grade 落后于 tier（版本差异）时也会走到这里。
        # 不能落到下面的「严格档但仍被规则剔除」——那会把一次成功说成剔除。
        return '', '', ''
    if g == 0:
        # grade=0 有两种成因，bm_real.grade() 的 grade_loose 已写明越线项，
        # 这里只把两类列出来，不去猜是哪一类（猜错就是新的错误归因）。
        return ('采样未过门禁',
                '采样分级 0：R̂/ESS/div 主观上越线（R̂≥1.05 / ESS≤100 / '
                'div>0.5%），或 φζ>1 超容忍、Pareto-k>0.7 超 10%、LOO 不可用',
                '先补 warmup/samples 重跑；若预算已足仍 grade=0，'
                '问题在模型基底或噪声水平，加预算救不回来')
    if g == 1:
        return ('只到「可用」档',
                '有 K 只到「可用」档（R̂<1.05/ESS>100），未达严格线'
                '（R̂≤1.01/ESS≥400/div=0）',
                '可试加大 warmup/samples；若补预算仍如此，说明该 K 本身欠拟合')
    if g == 2:
        return ('严格档但仍被规则剔除',
                '采样已达严格线（R̂/ESS/div 全部通过），被剔除的原因是'
                '物理有效性或 LOO 规则（φζ>1 超容忍 / Pareto-k>0.7 超 10% / '
                'LOO 不可用），**不是采样预算**',
                '加预算没用：要动的是模型基底、频窗或噪声口径')
    return ('状态未明', 'bmdrt 未给出可解释的状态/分级', '查看 bmdrt 六联图与 k_selection')


def _row_verdict(nm, p, winner, compare_label='未参与 K 比较（对照）'):
    """候选行标签：采样未过时把越线项写进去，别只给一句“未收敛”。"""
    unc = (bool(p.get('unconverged'))
           or str(p.get('selection_status') or '') == 'rejected')
    brief = _samp_brief(p)
    if nm == winner:
        if not unc:
            return '采纳'
        return (('采纳（采样未过：%s，仅相对最优）' % brief) if brief
                else '采纳（采样未过门禁，仅相对最优）')
    if str(p.get('selection_status') or '') == 'not_compared':
        return compare_label
    if unc:
        return (('未收敛对照（%s，不引用）' % brief) if brief
                else '未收敛对照（不引用）')
    return '候选'


def gate_candidate_rows(fits, ranking, chosen, na_error='', fam=None):
    """给 ranking 的每个候选行补 family/alt_k 与族级提示，返回新列表。

    纯展示层：不改 rmse/rwp/acf，不改 chosen，不触发重拟合。已有 alarm
    的保留（用「；」接上），避免覆盖残差告警。`fam` 是
    detect_spectrum_family 的结果：数据侧判 V 族不适用时，V 行一并标明。
    """
    ch_fam = name_family(chosen)
    fam_bad = bool(fam and fam.get('verdict') == 'caveat')
    out = []
    for row in ranking or []:
        r = dict(row)
        nm = r.get('model')
        fami = name_family(nm)
        r['family'] = fami
        notes = []
        if fami == 'V' and fam_bad:
            notes.append('数据侧判 V 族不适用（低频感抗尾 / 无完整弧峰，'
                         '见 reason），V 曲线只作对照，参数不宜引用')
        if r.get('verdict') != '采纳':
            if fami == 'V' and str(nm).startswith('BMDRT_K'):
                notes.append('同支 V 族 alt-K（bm_real 扫描中的其他 K 值），'
                             '不是单独假设；V 支的比较对象请用 winner 行')
            elif fami == 'NA' and ch_fam == 'V':
                notes.append('n/a 族候选：本表 chosen 来自 V 支，'
                             'n/a 支没有可用模型（见 reason）' if na_error
                             else 'n/a 族候选（RMSE 劣于 winner）')
        if fami and fami != ch_fam and ch_fam and not (fami == 'V' and fam_bad):
            notes.append(f'跨族：{ch_fam} 支胜出，本行为 {fami} 族参考')
        if notes:
            base = r.get('alarm')
            r['alarm'] = '；'.join(([base] if base else []) + notes)
        out.append(r)
    return out


def _na_failure_note(na_models, na_error):
    """n/a 支一个都没跑成时的说明串（空串表示正常）。"""
    if na_models and na_error:
        return (f'n/a 支（{"、".join(na_models)}）全部失败：{na_error}——'
                '本表只剩 V 支候选，跨族比较**没有发生**，chosen 只是 V 支内部的最优')
    return ''


#: 结构预检：Im Z / max|Z| 超过该阈值才算「有感抗」。与上游 bmdrt
#: bm_select.IND_TOL_SPEC 同值（REF: REFS_DIGEST §2.I ⑥）。
_IND_TOL_SPEC = 0.05
#: 低频感抗至少要几个点才认作真特征。上游没有下限，但短接谱（|Z|~50 mΩ）
#: 上 1–2 个噪声穿越会误触发；3 点是实测能把 AZ31（9–12 点）与噪声分开的
#: 保守下限。仍只是标注，不替用户拍板。
_IND_LO_MIN = 3


def detect_spectrum_family(f, z):
    """数据侧的族判据：V 族（串联 K 个 R‖Q 弧）到底能不能解释这条谱。

    自动判族在跨族合并那一步**只看 RMSE**，不看形状，所以「V 族没赢」和
    「V 族本就不该出现在这条谱里」在表里长得一模一样。这里补的是后者——
    只读数据，不读任何拟合结果。

    **主判据（2026-12-06 由上游 bmdrt 的 bm_select.voigt_can_represent 移植）**
    是确定性的分频段预检，不做拟合：

      · 感抗点 = `Im Z > 0.05·max|Z|`（只看正虚部）；
      · 分界 = 几何中频 `sqrt(f_min·f_max)`，不是物理阈值，只是把「低频
        吸附环」和「高频仪器电感」分开；
      · 低频有 ≥3 个感抗点 → `family='NA'`：V 族只有**串联** jωL（贡献
        ωL，高频大、低频小），结构上造不出低频 R∥L 环。AZ31 五个真实谱
        实测 0.01–0.373 Hz 有 9–12 个这样的点，上游 out/meta.json 也判 nested；
      · 只有高频感抗 → `family='V+L'`：V 挂 include_L 就能表达，**不是**改族
        理由（上游 `_voigt_excluded_only_by_L` 踩过这个坑：3E 谱误切 nested
        后 rms 10.38%，留在 voigt+L 只有 0.78%）。

    另保留两条形状启发式（容性占比、弧峰位置），只追加说明、不单独改 family。
    返回 dict(family='V'|'V+L'|'NA', verdict='ok'|'caveat', notes=[], stats={})。
    只在 reason/alarm 里标注，**不改 chosen**：结构上做不出 ≠ 拟合上不该选，
    真正胜出仍由采样门禁 + 跨族 ΔRMSE 保护决定。
    """
    f = np.asarray(f, float)
    z = np.asarray(z, complex)
    o = np.argsort(f)
    f, z = f[o], z[o]
    neg = -z.imag                      # -Im Z，容性为正
    n = len(f)
    out = dict(family='V', verdict='ok', notes=[], stats={})
    if n < 6:
        return out

    # ---- 主判据：确定性分频段预检 ----
    zmax = float(np.max(np.abs(z))) or 1.0
    fi = f[z.imag / zmax > _IND_TOL_SPEC]
    split = float(np.sqrt(f.min() * f.max()))
    lo, hi = fi[fi <= split], fi[fi > split]
    out['stats'].update(
        f_split=round(split, 4), n_ind_lo=int(lo.size), n_ind_hi=int(hi.size),
        f_ind_lo=([round(float(lo.min()), 4), round(float(lo.max()), 4)]
                  if lo.size else None),
        f_ind_hi=([round(float(hi.min()), 4), round(float(hi.max()), 4)]
                  if hi.size else None))
    if lo.size >= _IND_LO_MIN:
        out['family'] = 'NA'
        out['verdict'] = 'caveat'
        out['notes'].append(
            f'数据侧：低频感抗 {lo.min():.3g}–{lo.max():.3g} Hz（{lo.size} 点，'
            f'Im Z>{_IND_TOL_SPEC:.0%}·max|Z|，分界 {split:.3g} Hz）——'
            'V 族只有串联 jωL（高频感抗），结构上造不出低频 R∥L 环；'
            '这条谱的 V 曲线只能作对照，参数不宜引用')
    elif hi.size:
        out['family'] = 'V+L'
        out['notes'].append(
            f'数据侧：高频感抗 {hi.min():.3g}–{hi.max():.3g} Hz（{hi.size} 点）'
            '可用 V 族的 include_L（串联 jωL）表达，不构成改族理由')

    # ---- 辅助形状启发式（不单独改 family） ----
    k = max(2, n // 3)
    frac_pos = float(np.mean(neg > 0))
    imax = int(np.argmax(neg))
    peak_in = 0 < imax < n - 1
    low_inductive = bool(np.mean(neg[:k] < 0) > 0.6 and
                         np.median(neg[:k]) < np.median(neg[-k:]))
    out['stats'].update(frac_im_pos=round(frac_pos, 3),
                        peak_at=('floor' if imax == 0 else
                                 'ceil' if imax == n - 1 else 'inside'),
                        f_peak=float(f[imax]), low_negz=bool(low_inductive))
    if frac_pos < 0.5:
        out['verdict'] = 'caveat'
        out['notes'].append(
            f'数据侧：全谱只有 {frac_pos*100:.0f}% 的点 -Im Z>0，多数点在感抗'
            '侧，V 族的容性弧假设前提不足')
    if not peak_in:
        out['verdict'] = 'caveat'
        out['notes'].append(
            f'数据侧：-Im Z 极大值落在频窗{"下" if imax == 0 else "上"}边缘'
            f'（f={f[imax]:.3g} Hz），窗内没有完整的弧峰，K 再叠加也只是在'
            '拟窗外尾巴')
    return out


def _vk_name(K, arc='ZARC', diff=None, with_L=False):
    return f"V-K{K}-{arc}" + (f"-{diff}" if diff else '') + ('-L' if with_L else '')


def _vk_circuit(K, arc='ZARC', diff=None, with_L=False):
    """标准电路串。L 写在串尾（'R + ARC + L'），与旧模板 T06/T13 写法一致，
    这样 `_canon_circuit` 判等才能认出它们是同一个电路（串联可交换）。"""
    a = ARC_TYPE[arc]
    s = 'R' + ''.join(f' + {a}' for _ in range(K))
    if diff:
        s += f' + {diff}'
    if with_L:
        s += ' + L'
    return s


def _vk_desc(K, arc='ZARC', diff=None, with_L=False):
    d = {'W': '半无限 Warburg', 'Ws': '有限长透射 Warburg(tanh)',
         'Wo': '有限长阻挡 Warburg(coth)'}
    s = f'Rs + {K}×{"R‖CPE" if arc == "ZARC" else "R‖C"}'
    if diff:
        s += ' + ' + d[diff]
    if with_L:
        s += ' + L'
    return s


def _v_q_lo_exp():
    """V 族 Q 下界包络指数：默认 1.0（n=1 端最小包络，Track 1 修正口径）。

    2026-12-27：原实现用 0.3（n=0.3 端），把高 n 的快弧 Q 下界抬得过高——
    synth 真值审计（research/reports/SYNTH_TRUTH_BOUNDS_AUDIT_2026-12-27.md）
    中 S007/S029 真值贴/越下界，V 模型被判「Q 贴界」后由 P 族替代。
    设 BMDRT_V_Q_ENV_EXP=0.3 可回旧口径做 A/B 对照（仅调试用）。
    """
    s = os.environ.get('BMDRT_V_Q_ENV_EXP', '')
    if s:
        try:
            return float(s)
        except ValueError:
            pass
    return 1.0


def _register_vk(models):
    """bmdrt 同款 V 族：K=1..K_SCAN_MAX 个 ZARC 弧 × 扩散 {none,W,Ws,Wo} × L{无,有}。

    V-K* 的 bounds 是 callable(w, z)：每个弧的 Q 按当前频率窗口收窄，使
    τ_i=(R_i Q_i)^(1/n_i) 落在 [1/(2π f_max)/10, 1/(2π f_min)·10]（bmdrt tau
    先验 pad≈1 dec）。这样 ZARC 无法退化成纯电阻/纯电容去冒充 Rs 或 C。

    2026-12-27（Track 1）：Q 下界包络改按 n∈[0.3,1] 的真实最小值
    Q_lo = tau_lo / r_max（n=1 端；τ<1 时 τ^n 在 n=1 取最小），不再用
    tau_lo**0.3/r_max。原式把高 n 弧（如 n≈0.8–0.9）的 Q 下界抬高了
    1–2 个数量级，连窗内峰位的合法弧都会被挡；详见 _v_q_lo_exp 注释。
    """
    made = []
    for K in range(1, K_SCAN_MAX + 1):
        for diff in (None, 'W', 'Ws', 'Wo'):
            for with_L in (False, True):
                nm = _vk_name(K, 'ZARC', diff, with_L)
                md = build_circuit(_vk_circuit(K, 'ZARC', diff, with_L),
                                   _vk_desc(K, 'ZARC', diff, with_L))
                md['circuit'] = _vk_circuit(K, 'ZARC', diff, with_L)
                md['K'] = K
                md['diffusion'] = diff
                md['with_L'] = with_L
                static_lo, static_hi = md['bounds']
                pn = md['param_names']
                q_idx = [i for i, p_ in enumerate(pn) if p_.startswith('Q')]
                # bm_topo 自动命名：Rs=串联，R1..RK=各弧（'Rs' 不匹配 R\d+）
                r_idx = [i for i, p_ in enumerate(pn) if re.fullmatch(r'R\d+', p_)]
                rs_idx = (pn.index('Rs') if 'Rs' in pn
                          else (pn.index('R1') if 'R1' in pn else None))
                # Q_i 窗口：τ=(R·Q)^(1/n) 落在 [1/(ω_max·10), 10/ω_min]，
                # R∈[1e-3,R_max]，n∈[0.3,1] 的包络 Q = τ^n/R；下界取 n=1 端
                # 的 τ_lo/r_max（τ_lo<1 时 τ_lo^n 在 n=1 最小；旧版 0.3 指数
                # 是错的，会把高 n 快弧的合法解挡在界外，见 Track 1 审计）
                # R_i 上界：≤ 10·max|Z|，防止用巨大 R + 极小 Q 伪装高频弧
                # Rs 下界：≥ 0.3·min(Re Z)，防止某个 ZARC 退化成纯电阻把 Rs 抢到 0
                def _bounds(w, z, _lo=list(static_lo), _hi=list(static_hi),
                            _qi=q_idx, _ri=r_idx, _rs=rs_idx):
                    lo, hi = list(_lo), list(_hi)
                    w = np.asarray(w, float)
                    w_min, w_max = max(float(np.min(w)), 1e-12), float(np.max(w))
                    zmax = max(float(np.max(np.abs(z))), 1e-9)
                    r_max = 10.0*zmax
                    # 2026-12-12：原来取 1%·max|Z|。宽频带谱（|Z| 跨 2.5 个数量级）
                    # 里，比 max|Z| 小两数量级的真弧会被顶在这条**人工**下界上，
                    # 再被 arc_at_lo 当「退化成短路」硬剔除，还连带把 rel_se 放大
                    # → 又撞 ±50% 门（实测 MoO3-环氧化-0.7V：R3=28.73 vs 下界 28.28，
                    # 六个 2.6–2.9% 的候选全灭）。降到 0.1%，退化保护仍由 arc_at_lo
                    # 与 BIC 惩罚承担。
                    r_min = 0.01*zmax        # 一个可见弧的电阻至少占 |Z| 的 1%
                    tau_lo, tau_hi = 1.0/w_max/10.0, 10.0/w_min
                    q_exp = _v_q_lo_exp()
                    for i in _qi:
                        lo[i] = max(lo[i], tau_lo ** q_exp / r_max)
                        hi[i] = min(hi[i], tau_hi / r_min)
                    for i in _ri:
                        lo[i] = max(lo[i], r_min)
                        hi[i] = min(hi[i], r_max)
                    if _rs is not None:
                        lo[_rs] = max(lo[_rs], 0.3*float(np.min(np.real(z))))
                        hi[_rs] = min(hi[_rs], r_max)
                    return (lo, hi)
                md['bounds'] = _bounds
                models[nm] = md
                made.append(nm)
    return made


def _register_rc(models):
    """纯电容弧（R‖C）：K=1,2 两条，补「数据本来就是理想电容」这一档。

    为什么必须单独加：ZARC 用 CPE 指数 n 描述弧的压扁程度，n 的上界就是 1.0
    ——理想电容正好是 n=1 的极限。碰到纯电容主导的谱，最优解必然是 n=1.000，
    而 decide 的硬门写的是 `0.32 < n < 0.98`，于是 BIC 最好的候选被自己判成
    「CPE 指数贴界（不可辨识）」，只剩一个欠拟合的候选过门。
    实测（PPT 四支路合成谱，Rwp 噪声底 0.29%）：V-K2-ZARC 的 n1=0.998/n2=1.000
    被贴界剔除，最后选中的 V-K1-ZARC-W 是 1.735%。有 RC 变体后，这种情况有
    一个 n 不参与、参数更少的等价模型可走。

    只补 K=1,2、不带扩散/感抗：RC 弧表达的就是「理想电容」这一档，再叠扩散或
    感抗只会让 R 与 C 互相抵消；K≥3 的纯电容谱在实测里还没出现过。
    """
    made = []
    for K in (1, 2):
        nm = _vk_name(K, 'RC')
        spec = _vk_circuit(K, 'RC')
        md = build_circuit(spec, _vk_desc(K, 'RC'))
        md['circuit'] = spec
        md['K'] = K
        md['diffusion'] = None
        md['with_L'] = False
        static_lo, static_hi = md['bounds']
        pn = md['param_names']
        c_idx = [i for i, p_ in enumerate(pn) if re.fullmatch(r'C\d+', p_)]
        r_idx = [i for i, p_ in enumerate(pn) if re.fullmatch(r'R\d+', p_)]
        rs_idx = (pn.index('Rs') if 'Rs' in pn
                  else (pn.index('R1') if 'R1' in pn else None))

        def _bounds(w, z, _lo=list(static_lo), _hi=list(static_hi),
                    _ci=c_idx, _ri=r_idx, _rs=rs_idx):
            lo, hi = list(_lo), list(_hi)
            w = np.asarray(w, float)
            w_min, w_max = max(float(np.min(w)), 1e-12), float(np.max(w))
            zmax = max(float(np.max(np.abs(z))), 1e-9)
            r_max = 10.0*zmax
            r_min = 0.01*zmax       # 与 _register_vk 同口径（见那里的注释）
            tau_lo, tau_hi = 1.0/w_max/10.0, 10.0/w_min
            for i in _ci:
                # n=1 时 C = τ/R，不需要 CPE 那种按 n∈[0.3,1] 取的包络
                lo[i] = max(lo[i], tau_lo/r_max)
                hi[i] = min(hi[i], tau_hi/r_min)
            for i in _ri:
                lo[i] = max(lo[i], r_min)
                hi[i] = min(hi[i], r_max)
            if _rs is not None:
                lo[_rs] = max(lo[_rs], 0.3*float(np.min(np.real(z))))
                hi[_rs] = min(hi[_rs], r_max)
            return (lo, hi)
        md['bounds'] = _bounds
        models[nm] = md
        made.append(nm)
    return made


VK_MODELS = _register_vk(MODELS) + _register_rc(MODELS)
# X 族：沿用 V 的 K 弧骨架，只把一个扩散元件嵌入第 1 弧（36 个基础模型）。
# 独立注册函数，不改 V 的定义/边界/默认池；族键见 FAMILY_MODELS。
X_MODELS = register_x_models(MODELS, build_circuit)
# P 族（PPT 文献电路库，见 lit_lib）：并列骨架（同一节点挂三条以上支路）+
# 弧内感性支路（V 的 -L 只能串主干）+ 无弧直扩散 R+W。
P_MODELS = register_p(MODELS, build_circuit)
# adr 是最简的 P（三支路平铺在一个节点），归 P 池；N 池只留真正的梯形。
MODELS['T15_bmdrt_adr']['family'] = 'P'
P_POOL = ['T15_bmdrt_adr'] + list(P_MODELS)
NA_NESTED = [m for m in NA_ALL if m != 'T15_bmdrt_adr']

# 手写基准（与 moo3_analysis 对齐，便于面板与脚本结果互认）
def _coth_over_s(s):
    """coth(s)/s，s→0 时用级数 1/s²+1/3 防 0/0（与 circuit_builder 同式）。"""
    s = np.asarray(s, dtype=complex)
    tiny = np.abs(s) < 1e-4
    ss = np.where(tiny, 1.0, s)
    with np.errstate(over='ignore'):      # tanh 内部 exp 中间量溢出，结果仍饱和到 ±1
        out = (1.0/np.tanh(ss))/ss
    if np.any(tiny):
        out = np.where(tiny, 1.0/np.where(tiny, s, 1.0)**2 + 1.0/3.0, out)
    return out


MODELS.update({
    'M1_Rs_RctCPE': dict(nparam=4,
        z=lambda w,p: p[0] + p[1]/(1+(1j*w*p[1]*p[2])**p[3]),
        unpack=lambda p: dict(Rs=p[0],Rct=p[1],Q=p[2],n=p[3]),
        init=lambda w,z: [np.min(z.real),np.ptp(z.real),1e-5,0.85],
        bounds=([0,1e-3,1e-12,0.3],[1e3,1e7,1e2,1.0]),
        circuit='R + ARC'),
    'M3_arc_W': dict(nparam=5,
        z=lambda w,p: p[0]+p[1]/(1+(1j*w*p[1]*p[2])**p[3])+p[4]/np.sqrt(1j*w),
        unpack=lambda p: dict(Rs=p[0],Rct=p[1],Q=p[2],n=p[3],sigma=p[4]),
        init=lambda w,z: [np.min(z.real),0.6*np.ptp(z.real),1e-4,0.85,100.0],
        bounds=([0,1e-3,1e-12,0.3,0],[1e3,1e7,1e2,1.0,1e6]),
        circuit='R + ARC + W'),
    # 有限长**阻挡式**（open）扩散：Z = R_W·coth(√(jωτ_D))/√(jωτ_D)，
    # 与 bm_diff.z_wopen、circuit_builder 的 Wo 同式。旧版这里误用 tanh
    # （那是透射式 Ws），名不符实，已修正。
    'M4_arc_Wo': dict(nparam=6,
        z=lambda w,p: (p[0] + p[1]/(1+(1j*w*p[1]*p[2])**p[3])
                       + p[4]*_coth_over_s(np.sqrt(1j*w*p[5]))),
        unpack=lambda p: dict(Rs=p[0],Rct=p[1],Q=p[2],n=p[3],sigma=p[4],tau_d=p[5]),
        init=lambda w,z: [np.min(z.real),0.5*np.ptp(z.real),1e-4,0.85,100.0,10.0],
        bounds=([0,1e-3,1e-12,0.3,0,1e-6],[1e3,1e7,1e2,1.0,1e6,1e6]),
        circuit='R + ARC + Wo'),
})
FALLBACK = 'M3_arc_W'

# 采纳门槛（decide 用）：过了数值门（硬门）≠ 能描述这条谱。
# chosen 若比「全池最优」（含被硬门剔除的候选）差太多，说明这条谱需要的结构
# 在数值上不可辨识——此时报「不可采纳」比硬报一个明显欠拟合的 K1 诚实。
# 案例 MoO3-环氧化-1V：K1 的 rwp_w 4.35%，K4 2.11%，但 K2/K3/K4 全被硬门
# 剔除（n 贴界、max_corr≈1、多起点 25%），K1 只是唯一幸存者。
ADOPT_RATIO = 1.5     # chosen 的 rwp_w 不得超过全池最优的 1.5 倍
ADOPT_DELTA = 0.8     # 且至少差 0.8 个百分点（防 0.2% vs 0.3% 这种量级误报）
# 中段（结构证据）侧翼门槛：全谱不差太多、但中段被侧翼碾压，同样算「结构缺失」。
# 案例 2EMC1-1_0200mA：V-K1-ZARC-L 全谱 8.543 vs V-K3-ZARC-L 8.111（只差 5%）
# 但中段 2.44 vs 1.21 = 2.0×——两端都被扩散/感抗吸收，K1 只是「够用」。
MID_FLANK_MIN_RATIO = 1.8   # 中段倍数
MID_FLANK_MIN_GAP = 0.5     # 绝对差（百分点），防 0.4% vs 0.2% 这种小量级
FRONT_RWP_DELTA = 0.3       # 侧翼全谱 rwp_w 至少比 chosen 好多少（百分点）（代码口径：cur-rw>=0.3）

MODEL_NAMES = list(MODELS)
MODEL_DESC = {n: MODELS[n].get('description', '') for n in MODELS}
MODEL_DESC.update({'M1_Rs_RctCPE': '手写单弧', 'M3_arc_W': '手写弧+扩散（回退）',
                   'M4_arc_Wo': '手写弧+有限扩散'})

# 旧名 → 新规范名（供结果表/导出/旧脚本对照）。T14 是混合弧，无单一新名。
ALIAS = {
    'M1_Rs_RctCPE': 'V-K1-ZARC', 'T03_RQ': 'V-K1-ZARC',
    'M3_arc_W': 'V-K1-ZARC-W', 'T04_RQ_W': 'V-K1-ZARC-W',
    'T05_RQ_Wo': 'V-K1-ZARC-Wo',
    'M4_arc_Wo': 'V-K1-ZARC-Wo',   # M4 已改为 coth（阻挡式），与 V-K1-ZARC-Wo 同式
    'T06_RQ_L': 'V-K1-ZARC-L',
    'T08_2RQ': 'V-K2-ZARC', 'T09_3RQ': 'V-K3-ZARC',
    'T10_2RQ_W': 'V-K2-ZARC-W', 'T11_2RQ_Wo': 'V-K2-ZARC-Wo',
    'T02_RC': 'V-K1-RC',
}
MODEL_CIRCUIT = {n: (MODELS[n].get('circuit') or MODELS[n].get('spec') or '')
                 for n in MODELS}

# 族级候选池
def _canon_circuit(s):
    """串联电路的规范形式：按顶层 ' + ' 拆分、排序、重拼，用于判等。

    串联元件可交换，'L + R + ARC' 与 'R + ARC + L' 是同一个电路；只拆顶层
    （并联型 n/a 电路的 '+' 都在括号内，不受影响）。
    """
    parts = [p.strip() for p in str(s or '').split(' + ')]
    return ' + '.join(sorted(p for p in parts if p))


V_LEGACY = ['M1_Rs_RctCPE', 'M3_arc_W', 'M4_arc_Wo'] + [n for n, _, _ in CATALOG]
_VK_CANON = {_canon_circuit(MODEL_CIRCUIT[n]) for n in VK_MODELS}
# 旧模板里与某个 V-K* 电路完全相同的（M1/T03→K1、M3/T04→K1-W、M4/T05→K1-Wo、
# T06/T13→K1-L、T08→K2、T09→K3、T10→K2-W、T11→K2-Wo）。这些只留在 V:legacy
# 供旧结果对名，不再进「全部」池——否则同一电路要拟合两遍。
V_LEGACY_DUP = [n for n in V_LEGACY if _canon_circuit(MODEL_CIRCUIT[n]) in _VK_CANON]
V_LEGACY_UNIQUE = [n for n in V_LEGACY if n not in V_LEGACY_DUP]
VK_SCAN = [n for n in VK_MODELS if not MODELS[n]['with_L']]      # K 扫描 × 扩散（无 L）
VK_NO_L = list(VK_SCAN)
V_ALL = list(dict.fromkeys(VK_MODELS + V_LEGACY_UNIQUE))
FAMILY_MODELS = {
    # 默认 V 族 = bmdrt 同款 K=1..4 个 ZARC 弧 × 扩散 {无, W, Ws, Wo}，16 个。
    # 早先这里只放 无/W 两档，于是最小二乘**根本不会去拟合 Wo**，用户在贝叶斯
    # 里看到 Wo 明显更好时，LS 却只能报 Ws/无扩散——候选池里就没有那个模型。
    # 四档一起进池的代价可以忽略：C4 剪枝会跳过同档高 K，实测 1V 谱 8 模型
    # 20.5 s、16 模型 21.8 s。含感抗的谱由 fit_spectrum 的 auto_L 自动补
    # V-K*-L（detect_L 命中才加，见该函数注释）
    'V': list(VK_SCAN),
    'V:kscan': VK_SCAN,
    'V:all': V_ALL,
    # 以下两族不进 UI 下拉（列表保持 3 个：V / NA / MIX），
    # 仅供旧结果对照与旧脚本显式调用。
    'V:legacy': V_LEGACY,
    'NA': list(NA_NESTED),
    'NA:all': list(NA_NESTED),
    # 跨族混池：最小二乘本来就接受任意模型列表（V-K* / 旧模板 / n/a 梯形
    # 的 BIC 可直接比，只是机制解释口径不同）。UI 原来按族单选，看不到这个
    # 能力；加一个显式族把两族同时摆进多选列表。
    'MIX': list(dict.fromkeys(V_ALL + NA_NESTED)),
    # X 族：特殊连接结构（PALL/QSER/RSER × W/Ws/Wo × K1..4，36 个）。
    # 独立族；不塞进 V，避免改变 V 默认池的耗时与结果。注意这是数学连接
    # 形式而非已证实的反应机理；X-RSER-K1 与 N-nested1 同电路（注册元数据
    # equivalent_of 指向 N 规范名，进入 AUTO 候选池时按规范名去重）。
    'X': list(X_MODELS),
    # V+X 同池对照：V 的 K 扫描 + X 全部；用于同数据、同权重公平竞争。
    'VX': list(dict.fromkeys(VK_SCAN + X_MODELS)),
    # 并列骨架（P）：同一节点挂三条以上支路、支路内还能再嵌套。
    # adr（T15）是「最简的 P」——Qw ∥ Rct ∥ RL 三条支路平铺在一个节点上，
    # 结构上属于并列而不是梯形，所以它在 P 池里、不在 N 池里（`NA_ALL` 仍
    # 保留它，因为 bmdrt 的 n/a 族本来就是 adr + nested 两条腿，族判定要用）。
    'P': P_POOL,
    # 全池用 VK_SCAN（18，K=1–4 × 扩散四档 + 2 条 RC，不含 -L）而不是 V_ALL：
    # V_ALL 里的 32 个含 L 变体 + 4 个旧模板会让池子涨到 50+，单条谱 40 s 起；
    # 含感抗的谱由 auto_L 在 detect_L 命中时补 V-K*-L，效果一样但只在该补时补。
    # ALL 现在显式含 X；默认族仍是 V，ALL 仍不是默认入口。
    'ALL': list(dict.fromkeys(VK_SCAN + NA_NESTED + P_POOL + X_MODELS)),
    # 指纹路由（2026-12-21）：不是一组固定模型，而是按 f/z 指纹给候选短名单
    # （首轮 1–2 族），证据不足时自动扩到 V+NA+P。见 fit_route.py。
    # 令牌保持 ['AUTO']，由 fit_spectrum 在展开前拦截；不进入默认 V 池。
    'AUTO': ['AUTO'],
}
# UI 下拉：S 串联（默认，key 仍叫 V，老脚本/会话快照都按这个 key 取）/ N 嵌套 /
# 跨族 / P 文献 / X 弧内扩散 / VX 弧外对弧内 / 全池。
# key 不改是为了兼容已存结果与旧脚本，只改显示名。
FAMILY_VISIBLE = ('AUTO', 'V', 'NA', 'MIX', 'P', 'X', 'VX', 'ALL')
# 下拉框只有一行的宽度：标签只留「骨架 + 规模」，细节在框下面的 FAMILY_NOTES 里
# （原来把整句说明塞进 option，右侧被截成半句，看着像文字出框）。
FAMILY_LABELS = {
    'AUTO': '指纹路由 · 自动选候选（证据不足自动扩池）',
    'V': 'S 串联 · K=1–4 · 扩散四档 + RC',
    'V:kscan': 'S 串联 · 全扩散 K×4',
    'V:all': 'S 串联 · 全部（含旧模板 %d）' % len(V_LEGACY_UNIQUE),
    'V:legacy': 'S 串联 · 旧模板（对照）',
    'NA': 'N 嵌套 · 梯形 + 弧内扩散（%d）' % len(NA_NESTED),
    'NA:all': 'N 嵌套 · 全部（%d）' % len(NA_NESTED),
    'MIX': '跨族 · S + N（同池比较）',
    'P': 'P 文献 · 并列/弧内感性支路/直扩散（%d）' % len(P_POOL),
    'X': 'X 特殊连接 · PALL/QSER/RSER（%d）' % len(X_MODELS),
    'VX': 'VX 对照 · V 弧外 + X 弧内（%d）' % len(FAMILY_MODELS['VX']),
    'ALL': '全池 · S + N + P + X（%d）'
           % len(FAMILY_MODELS['ALL']),
}

#: n/a 族的对外显示名：T15/T16 是内部编号，用户没法从名字验证电路长什么样。
#: key 不改——结果表、CSV、脚本都按 key 取，改动只影响显示。
NA_LABELS = {
    'T15_bmdrt_adr': 'adr（T15）· Qw∥Rct∥R∥L',
    'T16_bmdrt_nested2': 'nested-2（T16）· 两层梯形',
    'T17_bmdrt_nested1': 'nested-1（T17）· 单层梯形',
    'T18_bmdrt_nested3': 'nested-3（T18）· 三层梯形',
    'N-nested1-W': 'nested-1 + 弧内 W',
    'N-nested1-Ws': 'nested-1 + 弧内 Ws',
    'N-nested1-Wo': 'nested-1 + 弧内 Wo',
    'N-nested2-Qb': 'nested-2 + 最内层裸 CPE',
    'N-nested2-R': 'nested-2 · 最内层纯 R（7 参）',
}

#: NUTS 侧唯一没有模型定义的 n/a 拓扑（`bm_top` 只到 nested-2）。
#: 选「n/a 族 · 全部」时会在 `expand_models` 里被带进来，必须在贝叶斯入口
#: 剔除；最小二乘侧照旧可用。
_T18 = 'T18_bmdrt_nested3'
_T18_NUTS_NOTE = 'T18 三层不在贝叶斯档（bm_top 只到 nested-2），仅最小二乘可用'

# ---------------------------------------------------------------------------
# 参数计数（跨越两族比较与候选表共用，所以放在引擎层而不是 server）
# ---------------------------------------------------------------------------
#: params 里混着的元信息 / 别名 / 派生量，不算独立拟合参数。
#: 不剔掉它们，BIC 的 k·ln n 惩罚会虚高（T15 报 16、实为 7，惩罚差 43），
#: 而「复杂模型被 BIC 罚」正是候选表要展示的东西——不能罚错。
_CAND_META = {'K', 'W', 'R_inf', 's_rel', 'G', 'L_ad',
              'include_L', 'include_L_source', 'diffusion', 'diffusion_bmd',
              'diffusion_mode', 'sigma_mode', 'diffusion_scan',
              'selection_status', 'grade', 'elpd', 'elpd_diff', 'candidate',
              'k_forced', 'ls_k_hint', 'auto_mechanism'}
#: 真·电路参数的键名（白名单）：params 里只存元信息时（BMDRT_*）兜底用
_CAND_PARAM_RE = re.compile(
    r'^(Rs|R\d+|Q\d*|n\d*|Rct|R_ad|tau_ad|Aw|Rw|Rws\d*|Rwo\d*|'
    r'taus\d*|taud\d*|sigma\d*|L\d*)$')


def n_free_params(params, model=''):
    """数真正独立的拟合参数。

    三种来源，按可靠度取：
      1. 拟合时直接落的 `k = len(p)`（新结果才有，最准）；
      2. `MODELS[model]['nparam']`——电路结构声明的个数（扩散项 Aw/sigma 与
         顶层 L 不一定在内，按 params 补）；
      3. 贝叶斯/BMDRT 的 params 只有元信息，按 V 族结构算：`1+3K+扩散+L`；
      4. 再不行才数白名单键名。
    元信息与别名（`R_inf≡Rs`、`W≡R1`、`G`、`L_ad`）一律不计。

    2026-12-06 从 `server` 移到引擎层：跨族简约保护（`_merge_bmdrt_families`
    的 na_margin）以前用 `len(params)` 当 k，而两族的 params 键数口径根本
    不同——LS 分支的 T15 只有 8 个键且含派生量 G/L_ad（少算），后验分支的
    T15 是 11–12 个键且含扩散/σ/元信息（多算）。同一个模型在两支里 k 不同，
    「n/a 多几个参数」这句话本身就不成立。现在两条路径共用一个口径。
    """
    params = params or {}
    if params.get('k') is not None:
        try:
            return int(params['k'])
        except (TypeError, ValueError):
            pass
    diff = str(params.get('diffusion_bmd')
               or params.get('diffusion') or 'None').lower()
    has_diff = diff not in ('none', 'null', '')
    # 扩散项吃几个参数，看参数名而不是看标签：`W` 只有 σ（或 Aw）一个，
    # `Ws`/`Wo` 有 R+τ 两个。标签（diffusion_bmd）与实际结构不一定一致，
    # 例如 OER 的 BAYES_V_K1_W 标着 Ws，但参数里只有 Aw。
    if any(re.fullmatch(r'(Rws|Rwo|taus|taud)\d*', str(kk))
           for kk in params):
        d_extra = 2
    else:
        d_extra = 1 if has_diff else 0
    md = MODELS.get(model)
    if md is not None:
        k = int(md['nparam'])
        # MODELS 的 nparam 是裸电路；扩散系数 Aw 与顶层 L 另外算
        if d_extra == 1 and 'Aw' in params:
            k += 1
    elif 'K' in params:
        try:
            nk = max(1, int(round(float(params.get('K') or 1))))
        except (TypeError, ValueError):
            nk = 1
        k = 1 + 3 * nk + d_extra
    else:
        k = sum(1 for nm, v in params.items()
                if nm not in _CAND_META and not isinstance(v, bool)
                and isinstance(v, (int, float, np.integer, np.floating))
                and _CAND_PARAM_RE.match(nm))
    if float(params.get('include_L') or 0):
        k += 1
    return max(1, k)


def _fallback_for(models):
    """全 n/a 候选时不混进 V 族 M3：回退用 T15（或候选中的首个 n/a 模型）。"""
    ms = list(dict.fromkeys(models or FAMILY_MODELS['V']))
    if ms and all(m in NA_ALL for m in ms):
        return 'T15_bmdrt_adr' if 'T15_bmdrt_adr' in ms else ms[0]
    if FALLBACK in ms:
        return FALLBACK
    # 回退模型不在候选池里（V:all 已剔除重复旧模板、或池里只有 V-K*）：
    # 取池内最简单的那个（K 最小、名字最短），与 bmdrt「退到最小 K」同口径。
    return min(ms, key=lambda m: (_k_of(m) or 99, len(m))) if ms else FALLBACK


def expand_models(tokens):
    """族键 → 具体模型名；单个模型名原样保留。

    注意 `tokens is None` 才回落默认族：**空列表是"不要任何模板"**，
    不能当成"没指定"。自定义电路只在面板填了电路串、一个模板都没勾时会
    传 []——若这里回落成 V 族，就会把 8–12 个模板一起跑（慢几十秒）。
    """
    if tokens is None:
        tokens = FAMILY_MODELS['V']
    out = []
    for tok in tokens:
        key = next((k for k in FAMILY_MODELS if k.lower() == tok.lower()), tok)
        if key in FAMILY_MODELS:
            out.extend(FAMILY_MODELS[key])
        else:
            out.append(tok)
    return list(dict.fromkeys(out))


#: 结果页「未采样族」提示用的已知族（顺序即展示顺序）。
KNOWN_FAMILIES = ('V', 'NA', 'P', 'X')
FAMILY_CN = {'V': 'S 串联（V）', 'NA': 'N 嵌套（NA）',
             'P': 'P 文献', 'X': 'X 特殊连接（数学结构）'}


def unsampled_families(models=None):
    """本次拟合**没有采样**的已知族（只读声明，纯展示层）。

    `models` 与 fit_spectrum 同口径：'V' / ['V','NA','P'] / 'ALL' / 'VX' …
    默认（None 或 ['V']）会返回 ['NA','P','X']。只用于结果里写「哪些族未参与
    比较」，避免把「没跑」读成「跑了但输了」。
    """
    try:
        _toks = ([models] if isinstance(models, str)
                 else list(models) if models is not None else ['V'])
        if any(str(t).strip().upper() == 'AUTO' for t in _toks):
            # AUTO 的实际候选池要到路由时才确定（X-QSER 已在二档池里），
            # 无法静态断言哪个族未采样；如实覆盖交由结果里的 coverage
            # （顶层 coverage / route['coverage']）声明，不再硬编码 ['X']。
            return []
        base = expand_models(_toks)
    except Exception:
        return []
    have = set()
    for m in base:
        f = name_family(m)
        if f in KNOWN_FAMILIES:
            have.add(f)
    return [f for f in KNOWN_FAMILIES if f not in have]


def _auto_starts(nparam):
    """起点数按参数量自适应：4 参 12 个、7 参 9 个、10+ 参 8 个。

    实测（0.7V 大 Rct 谱，K3/K4-W）：8 起点与 16 起点收敛到同一 Rwp，
    耗时降到 1/3。参数越多，单起点越贵，收益递减。

    注意这只是**上限**：`fit_one` 现在会提前停止（见 EARLY_STOP_TOL），
    实测 126 个 V-K* 候选全部在跑到一半以内就停了。
    """
    return int(max(8, min(12, 16 - nparam)))


def _k_of(m):
    """模型名里的 K（V-Kn-…）；旧模板/手写模型按弧数推断。"""
    md = MODELS.get(m)
    if md is not None and md.get('K') is not None:
        return int(md['K'])
    mt = re.match(r'V-K(\d+)', m)
    return int(mt.group(1)) if mt else None


_DIFF_LABEL = {None: '无', 'W': 'W 半无限', 'Ws': 'Ws 透射', 'Wo': 'Wo 阻挡'}


def _diff_label(d):
    """面板口径的扩散名。

    必须把内核名一起认掉：`_bayes_na` 的逐档循环传下来的是面板名
    （None/'W'/'Ws'/'Wo'），但 `_bayes_na_one` 的失败信息、以及
    `bm_top`/`bm_core` 抛出的异常文本里出现的是**内核名**
    （None/'Winf'/'Wshort'/'Wo'）。以前只认面板名，`_DIFF_LABEL.get('Winf')`
    落到默认分支，于是 reason 里冒出「Winf: ValueError: ...」——用户按面板
    的「W 半无限 / Ws 透射 / Wo 阻挡」根本对不上号。两套名字都映射到同一个
    中文标签，异常原文本仍原样保留在冒号后面，不丢信息。
    """
    if d is None or str(d).strip() == '':
        return _DIFF_LABEL[None]
    k = str(d).strip()
    # 注意 'Ws' 和 'Wshort' 是两个不同口径下的**同一个模型**（tanh 透射）：
    # 面板叫 Ws、bm_top/bm_core 叫 Wshort，两者都要映到「Ws 透射」。
    # 'Winf' 才是半无限（面板 'W'）。这里不能写成 {'Ws':'W'} 那种简写，
    # 否则面板选 Ws 会被显示成 W 半无限——正好把两个模型对调。
    alias = {'Winf': 'W', 'Wshort': 'Ws', 'Ws': 'Ws', 'Wo': 'Wo'}.get(k, k)
    return _DIFF_LABEL.get(alias, k)
