# -*- coding: utf-8 -*-
"""B-3.2.5 第一批（T1–T5）**执行器**。

本文件与 `make_b325_matrix_batch1.py`（生成器）的分工：

  * 生成器：只造输入矩阵与预登记阈值，不拟合；
  * 本脚本：**默认只做预检**（--preflight），显式给 `--execute` 才跑 17 条拟合。

本轮提交时**不运行 `--execute`**；预检不调用任何拟合函数。

关键约束（审查重点）：
  1. 观测一律经 `obs_source_case` 解析，且与生成器共用 `resolve_obs()`。
     T4-b 的 `obs_source_case = T4-a`，**不得**按 T4-b 自身真值重新生成；
  2. 每次 `fit_spectrum()` 调用**之前**记录实际输入数组的 SHA1 与数组快照；
     T4-a/T4-b 的哈希必须相同，并执行 `np.array_equal`；
  3. 每次调用之后再次取哈希，确认输入数组未被拟合过程原地修改；
  4. 17 条用例、真值参数、候选池、预登记阈值全部直接读矩阵 JSON，
     执行器不改写、不自适应、不因运行结果回改阈值；
  5. 不修改生产代码。

用法：
    python run_b325_batch1.py                 # 预检（默认，不拟合）
    python run_b325_batch1.py --preflight     # 同上，显式
    python run_b325_batch1.py --execute       # 审查通过后才会使用的拟合入口
"""
import argparse
import hashlib
import json
import datetime
import os
import subprocess
import sys
import time
import traceback

import numpy as np

HERE = os.path.dirname(os.path.abspath(__file__))
PANEL = r'D:\bmdrt_fit\panel'
for _p in (HERE, PANEL):
    if _p not in sys.path:
        sys.path.insert(0, _p)

import fit_engine as fe                       # noqa: E402
import make_b325_matrix_batch1 as gen         # noqa: E402
# gen 在导入时已调用 _register_mixed_vk(fe.MODELS, K=2)；不要重复注册。

MATRIX_PATH = os.path.join(HERE, 'B325_test_matrix_batch1.json')
PREFLIGHT_PATH = os.path.join(HERE, 'B325_batch1_preflight.json')
RESULTS_PATH = os.path.join(HERE, 'B325_batch1_results.json')
SOURCE_AUDIT_PATH = os.path.join(
    HERE, 'B325_batch1_source_audit_posthoc.json')

EXPECTED_IDS = [
    'T1-a', 'T1-b', 'T1-c',
    'T2-a', 'T2-b', 'T2-c', 'T2-d',
    'T3-a', 'T3-b', 'T3-c',
    'T4-a', 'T4-b', 'T4-c', 'T4-d',
    'T5-a', 'T5-b', 'T5-c',
]
SHARED_GROUP_EXPECTED_SOURCE = {'T4ab': 'T4-a'}


# ---------------------------------------------------------------------------
# 指纹与基础工具
# ---------------------------------------------------------------------------
def sha1_complex(z):
    """与生成器 noisy_obs() 完全相同的数组指纹算法。"""
    a = np.ascontiguousarray(np.asarray(z, complex))
    return hashlib.sha1(a.tobytes()).hexdigest()


def _jdump(path, obj):
    with open(path, 'w', encoding='utf-8') as fh:
        json.dump(obj, fh, indent=2, ensure_ascii=False)


def _sha1_file(path):
    with open(path, 'rb') as fh:
        return hashlib.sha1(fh.read()).hexdigest()


def source_audit(note=None):
    """记录实际加载的生产模块来源、SHA256 与仓库版本状态。"""
    fe_file = getattr(fe, '__file__', None)
    fe_file = os.path.abspath(fe_file) if fe_file else None
    fe_sha256 = None
    if fe_file and os.path.isfile(fe_file):
        with open(fe_file, 'rb') as fh:
            fe_sha256 = hashlib.sha256(fh.read()).hexdigest()

    repo = os.path.dirname(HERE)

    def _git(*args):
        try:
            p = subprocess.run(['git', '-C', repo, *args],
                               capture_output=True, text=True, timeout=20)
            return p.stdout.strip() if p.returncode == 0 else None
        except Exception:
            return None

    return dict(
        fe_file=fe_file,
        fe_sha256=fe_sha256,
        git_head=_git('rev-parse', 'HEAD'),
        git_status_porcelain=_git('status', '--porcelain'),
        captured_at=datetime.datetime.now().isoformat(timespec='seconds'),
        note=note or ('执行开始时记录。若为事后生成，必须在使用处明确标注，'
                      '不得伪称为执行当时记录。'),
    )


def load_matrix():
    with open(MATRIX_PATH, encoding='utf-8') as fh:
        doc = json.load(fh)
    assert doc.get('stage') == 'B-3.2.5', '矩阵阶段不符'
    assert doc.get('batch') == 1, '矩阵批次不符'
    assert doc.get('n_cases') == 17, '矩阵用例数不是 17'
    ids = [c['case_id'] for c in doc['cases']]
    assert ids == EXPECTED_IDS, f'用例顺序/集合被改动：{ids}'
    return doc


def build_truth_maps(doc):
    """按矩阵里的真值参数与 param_order 复原干净谱，供观测解析使用。

    这里刻意**复用生成器同一套模型函数**（MODELS[m]['z']），但绝不调用
    gen.build()：矩阵已经是冻结输入，执行器只读取，不重新造用例。
    """
    zmap, snrmap, seedmap, fmap, obs_source = {}, {}, {}, {}, {}
    for c in doc['cases']:
        cid = c['case_id']
        grid = c['freq']['grid']
        f = gen.GRIDS[grid]
        assert len(f) == c['freq']['n_points'], f'{cid}: 频点数与矩阵不符'
        assert np.isclose(f[0], c['freq']['f_min']) and \
            np.isclose(f[-1], c['freq']['f_max']), f'{cid}: 频段与矩阵不符'
        model = c['model_truth']
        md = fe.MODELS.get(model)
        assert md is not None, f'{cid}: 真值模型 {model} 不在 MODELS'
        pnames = list(md['param_names'])
        assert pnames == list(c['param_order']), f'{cid}: 参数顺序与矩阵不符'
        pvec = np.array([c['params_truth'][p] for p in pnames], float)
        zmap[cid] = np.asarray(md['z'](2 * np.pi * f, pvec), complex)
        snrmap[cid] = c['snr_db']
        seedmap[cid] = c['seed']
        fmap[cid] = f
        src = c['obs_fingerprint']['obs_source_case']
        assert src in {x['case_id'] for x in doc['cases']}, \
            f'{cid}: obs_source_case={src} 不存在'
        obs_source[cid] = src
    return zmap, snrmap, seedmap, fmap, obs_source


def resolve_group_sources(doc, obs_source):
    """校验共享观测组的规范成员，防止 T4-b 指回自己。"""
    by_id = {c['case_id']: c for c in doc['cases']}
    for cid, c in by_id.items():
        g = c.get('shared_obs_group')
        if not g:
            continue
        want = SHARED_GROUP_EXPECTED_SOURCE.get(g)
        assert want is not None, f'{cid}: 未登记的共享观测组 {g}'
        assert obs_source[cid] == want, \
            f'{cid}: obs_source_case={obs_source[cid]}，应为 {want}；' \
            f'禁止按自身真值重新生成'
    return by_id


# ---------------------------------------------------------------------------
# 预检：不拟合，只验证执行期路径与矩阵一致性
# ---------------------------------------------------------------------------
def preflight(doc):
    zmap, snrmap, seedmap, fmap, obs_source = build_truth_maps(doc)
    by_id = resolve_group_sources(doc, obs_source)
    cache = {}
    rows, problems = [], []

    for c in doc['cases']:
        cid = c['case_id']
        z_obs, sha, draw = gen.resolve_obs(
            cid, obs_source, zmap, snrmap, seedmap, cache)
        expected_sha = c['obs_fingerprint']['obs_sha1']
        expected_draw = c['obs_fingerprint']['noise_draw_sha1']
        row = dict(
            case_id=cid,
            obs_source_case=obs_source[cid],
            input_sha1=sha1_complex(z_obs),
            registered_sha1=expected_sha,
            sha_match=bool(sha == expected_sha == sha1_complex(z_obs)),
            noise_draw_match=bool(draw == expected_draw),
            shape=list(np.asarray(z_obs).shape),
            dtype=str(np.asarray(z_obs).dtype),
        )
        if not row['sha_match']:
            problems.append(f'{cid}: 执行期观测 SHA1 与矩阵登记不一致')
        if not row['noise_draw_match']:
            problems.append(f'{cid}: 执行期噪声抽样指纹与矩阵登记不一致')
        for m in c['pool']:
            if m not in fe.MODELS:
                problems.append(f'{cid}: 候选 {m} 不在 MODELS')
        for m in c['acceptable_chosen']:
            if m not in c['pool']:
                problems.append(f'{cid}: acceptable_chosen {m} 不在候选池')
        rows.append(row)

    # T4-a/T4-b：执行期实际数组的哈希与 array_equal 双重核对
    pair_ids = [cid for cid, c in by_id.items()
                if c.get('shared_obs_group') == 'T4ab']
    pair_check = None
    if pair_ids:
        zs = [gen.resolve_obs(cid, obs_source, zmap, snrmap,
                              seedmap, cache)[0] for cid in pair_ids]
        shas = [sha1_complex(z) for z in zs]
        pair_check = dict(
            members=pair_ids,
            source_cases=[obs_source[cid] for cid in pair_ids],
            sha1=shas,
            sha1_equal=bool(len(set(shas)) == 1),
            array_equal=bool(np.array_equal(zs[0], zs[1])),
            same_object=bool(zs[0] is zs[1]),
        )
        if not (pair_check['sha1_equal'] and pair_check['array_equal']):
            problems.append('T4ab: 执行期两例实际输入数组不一致')
        if any(s != 'T4-a' for s in pair_check['source_cases']):
            problems.append('T4ab: 存在未指向 T4-a 的成员')

        # 负对照：T4-b 按自身真值独立重算必须产生**不同**数组
        zb_self, sha_self, _ = gen.noisy_obs(
            zmap['T4-b'], snrmap['T4-b'], seedmap['T4-b'])
        pair_check['negative_control'] = dict(
            method='T4-b 按自身真值独立重算',
            sha1=sha1_complex(zb_self),
            equal_to_shared=bool(np.array_equal(zb_self, zs[0])),
        )
        if pair_check['negative_control']['equal_to_shared']:
            problems.append('T4ab: 负对照失效，独立重算竟得到同一数组')

    report = dict(
        stage='B-3.2.5', batch=1,
        mode='PREFLIGHT_ONLY_NO_FIT_CALLED',
        matrix_sha1=_sha1_file(MATRIX_PATH),
        n_cases=len(doc['cases']),
        fit_calls=0,
        cases=rows,
        shared_obs_pair_check=pair_check,
        problems=problems,
        passed=bool(not problems),
    )
    return report, zmap, snrmap, seedmap, fmap, obs_source, cache


# ---------------------------------------------------------------------------
# 参数/物理量提取：按 compile_spec 的真实命名顺序，不按槽位硬写
# ---------------------------------------------------------------------------
def model_arcs_from_params(model, params):
    """从 chosen 模型的参数字典提取物理弧（只支持本批无扩散的 V-K*）。

    与生成器 arc_param_map() 同一套计数器规则：R、C、Q/n 各自独立递增。
    """
    parts = model.split('-')
    if len(parts) < 3 or parts[0] != 'V' or not parts[1].startswith('K'):
        return []
    try:
        k = int(parts[1][1:])
    except ValueError:
        return []
    tokens = parts[2:]
    # 同构模型名只写一个类型词元：V-K2-RC 有 2 条 RC 弧，V-K3-ZARC 有 3 条。
    # 混合模型名按拓扑顺序逐个写：V-K2-RC-ZARC 的 tokens 正好有 K 个。
    if len(tokens) == 1 and k > 1:
        arc_types = tokens * k
    elif len(tokens) == k:
        arc_types = list(tokens)
    else:
        return []                      # 词元数与 K 不符，拒绝猜测
    if any(p not in ('RC', 'ZARC') for p in arc_types):
        return []                      # 扩散/感抗档不在本批候选池
    names = list(fe.MODELS[model]['param_names'])
    r_seq = [n for n in names if n.startswith('R') and n != 'Rs']
    c_seq = [n for n in names if n.startswith('C')]
    q_seq = [n for n in names if n.startswith('Q')]
    n_seq = [n for n in names if n.startswith('n')]
    arcs, ri, ci, qi = [], 0, 0, 0
    for typ in arc_types:
        if ri >= len(r_seq):
            return []
        R = float(params[r_seq[ri]])
        ri += 1
        if typ == 'RC':
            if ci >= len(c_seq):
                return []
            C = float(params[c_seq[ci]])
            ci += 1
            arcs.append(dict(type='RC', R=R, C=C,
                             tau=R * C, n=1.0))
        else:
            if qi >= len(q_seq) or qi >= len(n_seq):
                return []
            Q, n = float(params[q_seq[qi]]), float(params[n_seq[qi]])
            qi += 1
            tau = (R * Q) ** (1.0 / n) if R > 0 and Q > 0 and n > 0 else np.nan
            arcs.append(dict(type='ZARC', R=R, Q=Q, n=n, tau=tau))
    return arcs


def relative(a, b):
    return abs(float(a) - float(b)) / max(abs(float(b)), 1e-300)


def c_error_of(truth_arc, fit_arc):
    """C 误差只在两侧都有显式电容（RC↔RC）时适用。

    不能拿 R/τ 推导值冒充显式 C：T1/T5 的真值是 RC，选中的 RC 模型有独立
    C 参数，矩阵已登记 `tol_C_percent`，必须真正判定。ZARC 侧没有 C 元件，
    或真值是 ZARC 而拟合是 RC，都记为不适用并写明原因。
    """
    if (truth_arc.get('type') == 'RC' and fit_arc.get('type') == 'RC'
            and truth_arc.get('C') is not None
            and fit_arc.get('C') is not None
            and float(fit_arc['C']) != 0.0):
        return (relative(fit_arc['C'], truth_arc['C']), True,
                'RC<->RC: 两侧均有显式 C 参数')
    return (None, False,
            f"C 不适用: truth={truth_arc.get('type')}, fit={fit_arc.get('type')}")


def tau_sep_check(dec, fitted_params, crit):
    """按生产同款 _tau_list 复算 tau_sep，并核对 decide 的硬门是否一致。

    生产实现（fit_engine.py:2077-2081）：
      ids, taus = _tau_list(p)
      tau_sep = max(log10(max/min), 0) if len(taus)>=2 and min>0 else NaN
      if len(taus)>=2 and isfinite(tau_sep) and tau_sep < 0.5: hard.append(...)

    本执行器用矩阵冻结的 `tau_sep_min_dec` 独立复算同一阈值；NaN/单弧严格
    `record_only`，不把它当成通过任何硬门的证据。
    """
    ids, taus = fe._tau_list(dict(fitted_params or {}))
    tau_sep = (float(max(np.log10(max(taus) / min(taus)), 0.0))
               if len(taus) >= 2 and min(taus) > 0 else np.nan)
    chosen_key = dec.get('chosen') or ''
    gates = (dec.get('gates') or {}).get(chosen_key) or {}
    hard = list(gates.get('hard') or [])
    prod_tau_hard = [h for h in hard if 'τ 间距' in str(h)]
    applicable = bool(len(taus) >= 2 and np.isfinite(tau_sep))
    if not applicable:
        return dict(
            tau_sep=tau_sep, tau_ids=list(ids),
            applicability='not_applicable',
            handling=crit.get('tau_sep_when_nan', 'record_only'),
            threshold_dec=crit.get('tau_sep_min_dec'),
            production_hard_gate=prod_tau_hard,
            executor_gate_triggered=False,
            consistent=bool(not prod_tau_hard),
            note='单弧或 tau_sep=NaN：record_only，不产生硬门，也不视作已过门。',
        ), []
    violation = bool(tau_sep < float(crit['tau_sep_min_dec']))
    consistent = bool(violation == bool(prod_tau_hard))
    extra = []
    if violation and not prod_tau_hard:
        extra.append(
            f'执行器：tau_sep={tau_sep:.3f} dec < '
            f"{crit['tau_sep_min_dec']}（生产 hard gate 未记录）")
    if prod_tau_hard and not violation:
        extra.append(
            f'执行器：生产 τ 间距硬门与冻结阈值不一致 '
            f'(tau_sep={tau_sep:.3f} dec)')
    return dict(
        tau_sep=tau_sep, tau_ids=list(ids),
        applicability='applicable' if applicable else 'not_applicable',
        handling='gate_checked',
        threshold_dec=crit.get('tau_sep_min_dec'),
        production_hard_gate=prod_tau_hard,
        executor_gate_triggered=violation,
        consistent=consistent,
        note=('_tau_list 按索引配 R{i}/Q{i}/n{i}；混合拓扑可能是跨弧伪 τ，'
              '记录原样，不在执行器内修正。'),
    ), extra


def effective_path_of(dec):
    """只从决策载荷中的证据判路径，绝不从 chosen 名称反推。"""
    gates = dec.get('gates') or {}
    red = gates.get('zarc_rc_reduction')
    reason = str(dec.get('reason') or '')
    if red:
        return dict(
            path='hook_zarc_to_rc_reduction',
            determinate=True,
            evidence=dict(zarc_rc_reduction=red),
            note='decide 的 gates 中存在降维记录，判为钩子路径。')
    if 'ZARC→RC 降维' in reason:
        if 'ΔBIC=' in reason and '>0.97' in reason:
            return dict(
                path='inline_bic_reduction',
                determinate=True,
                evidence=dict(reason=reason),
                note='reason 含 n>0.97 与 ΔBIC<6 标记，判为内联 BIC 降维。')
        return dict(
            path='zarc_to_rc_reduction_unspecified',
            determinate=False,
            evidence=dict(reason=reason),
            note='reason 提到降维但缺少可区分内联/钩子的证据，不强行归因。')
    return dict(
        path='no_reduction_evidence',
        determinate=False,
        evidence=dict(reason=reason, adopt=dec.get('adopt')),
        note='决策载荷未含降维标记；不得由 chosen 模型名反推实际路径。')


def evaluate_axes(c, out, z_true, z_obs, f):
    """按矩阵 criteria 预登记的口径计算四轴，不回改阈值。"""
    crit = c['criteria']
    dec = out['dec']
    fits = out['fits']
    chosen = dec['chosen']
    w = 2 * np.pi * np.asarray(f, float)

    # ---- 拟合质量：判据 RWP 对干净真值算，不用引擎 rwp_w ----
    md = fe.MODELS.get(chosen)
    params = dict((fits.get(chosen) or {}).get('params') or {})
    z_fit = None
    if md is not None and params:
        try:
            pvec = np.array([params[p] for p in md['param_names']], float)
            z_fit = np.asarray(md['z'](w, pvec), complex)
        except Exception:
            z_fit = None
    if z_fit is None:
        rwp_pct = np.inf
        rss_fit = np.inf
    else:
        denom = np.maximum(np.abs(z_true), 1e-300)
        rwp_pct = 100.0 * float(np.sqrt(
            np.mean(np.abs(z_fit - z_true) ** 2 / denom ** 2)))
        wt = getattr(fe, '_weights_for_z', None)
        if wt is not None:
            ww = np.asarray(wt(z_obs), float)
            rss_fit = float(np.sum(np.abs(z_fit - z_obs) ** 2 * ww ** 2))
        else:
            ww = 1.0 / np.maximum(np.abs(z_obs), 1e-30)
            rss_fit = float(np.sum(np.abs(z_fit - z_obs) ** 2 * ww ** 2))
    ww0 = 1.0 / np.maximum(np.abs(z_obs), 1e-30)
    rss_at_truth = float(np.sum(np.abs(z_true - z_obs) ** 2 * ww0 ** 2))
    fit_ok = bool(np.isfinite(rss_fit) and rwp_pct <= crit['rwp_max_percent'])

    # ---- 参数真实性：按 R/τ/C/n 的物理身份匹配，不按槽位 ----
    truth_arcs = list(c['arcs'])
    fit_arcs = model_arcs_from_params(chosen, params)
    used, param_error, omitted = set(), {}, []
    for ta in truth_arcs:
        best = None
        for j, fa in enumerate(fit_arcs):
            if j in used:
                continue
            eR = relative(fa['R'], ta['R'])
            eT = relative(fa['tau'], ta['tau'])
            score = eR / (crit['tol_R_percent'] / 100.0) + \
                eT / (crit['tol_tau_percent'] / 100.0)
            if best is None or score < best[0]:
                best = (score, j, fa, eR, eT)
        if best is None:
            omitted.append(dict(R=ta['R'], tau=ta['tau'], type=ta['type'],
                                C=ta.get('C'), n=ta.get('n')))
            continue
        _, j, fa, eR, eT = best
        used.add(j)
        eC, c_applicable, c_reason = c_error_of(ta, fa)
        en, n_rule, n_fail_closed = None, 'not_applicable', False
        rule = crit['par_rules']
        ideal = float(rule['n_ideal_value'])
        if ta['type'] == 'RC' and fa['type'] == 'ZARC':
            # 真值 RC（n=1）、拟合 ZARC：检查拟合 n 是否逼近理想值。
            en = abs(fa['n'] - ideal)
            n_rule = 'fit_n_vs_ideal (truth RC -> fit ZARC)'
        elif ta['type'] == 'ZARC' and fa['type'] == 'RC':
            # 反向简化：拟合侧没有 n，不能静默跳过。检查真值 n 是否本就
            # 接近 1（否则 RC 替代会丢掉真实 CPE 信息）。使用同一冻结
            # tol_n_abs 与 n_ideal_value，不改矩阵字段/阈值。
            if ta.get('n') is not None:
                en = abs(float(ta['n']) - ideal)
                n_rule = 'truth_n_vs_ideal (truth ZARC -> fit RC)'
            else:
                # 真值是 ZARC 却没有 n，无法确认它本就接近理想 RC；
                # 此时 fail-closed，不允许 RC 拟合在该弧上判参数恢复通过。
                n_rule = 'not_applicable: ZARC 真值缺少 n，无法评价简化方向'
                n_fail_closed = True
        elif ta.get('n') is not None and fa.get('n') is not None:
            en = abs(fa['n'] - ta['n'])
            n_rule = 'fit_n_vs_truth_n'
        else:
            n_rule = ('not_applicable: 两侧无 n 且不构成 RC/ZARC 简化方向')
        param_error[f"arc{ta['slot']}"] = dict(
            R_rel=eR, tau_rel=eT, C_rel=eC, C_applicable=c_applicable,
            C_reason=c_reason, n_abs=en, n_rule=n_rule,
            n_fail_closed=n_fail_closed,
            fit_type=fa['type'], truth_type=ta['type'])

    def _arc_passes(v):
        return bool(
            v['R_rel'] <= crit['tol_R_percent'] / 100.0 and
            v['tau_rel'] <= crit['tol_tau_percent'] / 100.0 and
            (not v['C_applicable'] or
             v['C_rel'] <= crit['tol_C_percent'] / 100.0) and
            (v['n_abs'] is None or v['n_abs'] <= crit['tol_n_abs']) and
            not v.get('n_fail_closed', False))

    # omitted 不得掩盖已匹配弧的失败：先看匹配到的每一条，再看是否有省略。
    matched_all_ok = all(_arc_passes(v) for v in param_error.values())
    if not matched_all_ok:
        par_ok = False
    elif omitted and param_error:
        par_ok = 'omitted'
    elif omitted:
        # 没有任何匹配弧却声称"简化后恢复成功"是不可接受的兜底。
        par_ok = False
    else:
        par_ok = True

    # ---- 可辨识性：门值全部来自冻结判据，不在执行器里自适应 ----
    gates = (dec.get('gates') or {}).get(chosen) or {}
    hard = list(gates.get('hard') or [])
    rel_se = dict((fits.get(chosen) or {}).get('rel_se') or {})
    rel_se_max = max(
        [abs(v) for k, v in rel_se.items()
         if str(k).startswith('R') and np.isfinite(v)] or [0.0])
    frac_best = float((fits.get(chosen) or {}).get('frac_best', 1.0))
    if rel_se_max > crit['rel_se_max']:
        hard.append(f'执行器：rel_se_max={rel_se_max:.3f} 超过预登记门')
    if frac_best < crit['frac_best_min']:
        hard.append(f'执行器：frac_best={frac_best:.3f} 低于预登记门')
    tau_info, tau_extra = tau_sep_check(dec, params, crit)
    hard.extend(tau_extra)
    id_ok = bool(not hard)

    # ---- 判决轴 ----
    dec_ok = bool(chosen in c['acceptable_chosen'])
    verdict = ('PASS' if (fit_ok and par_ok is True and id_ok and dec_ok)
               else 'ACCEPTED_SIMPLIFICATION'
               if (fit_ok and par_ok == 'omitted' and id_ok and dec_ok)
               else 'FAIL')
    path = effective_path_of(dec)

    return dict(
        rwp_percent=rwp_pct,
        rwp_noise_floor_percent=crit['rwp_noise_floor_percent'],
        rwp_expected_fit_percent=crit['rwp_expected_fit_percent'],
        rwp_max_percent=crit['rwp_max_percent'],
        rss_fit=rss_fit, rss_at_truth=rss_at_truth,
        bic=(fits.get(chosen) or {}).get('bic'),
        param_error=param_error, omitted_truth_arcs=omitted,
        rel_se_max=rel_se_max, frac_best=frac_best,
        axes=dict(fit_ok=fit_ok, par_ok=par_ok, id_ok=id_ok,
                  dec_ok=dec_ok, verdict=verdict),
        notes=dict(effective_path=path['path'],
                   effective_path_determinate=bool(path['determinate']),
                   effective_path_detail=path,
                   tau_sep=tau_info,
                   hard_gates=hard,
                   note='converged 仅记录，不作为任何轴的判据。'),
    )


def ranking_rows(out):
    rows = []
    dec = out['dec']
    for r in (dec.get('ranking') or []):
        m = r['model']
        fit = (out['fits'].get(m) or {})
        g = (dec.get('gates') or {}).get(m) or {}
        rows.append(dict(
            model=m, bic=r.get('value'), dbic=r.get('delta'),
            rss_w=fit.get('rss_w'), rwp_w=r.get('rwp_w'),
            rwp=r.get('rwp'), params=fit.get('params'),
            rel_se=fit.get('rel_se'), frac_best=fit.get('frac_best'),
            verdict=r.get('verdict'), hard=g.get('hard'), warn=g.get('warn'),
            converged=(fit.get('opt') or {}).get('converged'),
        ))
    return rows


# ---------------------------------------------------------------------------
# 执行：仅在显式 --execute 时调用；默认路径绝不进入这里
# ---------------------------------------------------------------------------
def call_fit_spectrum(f, zre, zim, **kwargs):
    """唯一的真实拟合调用点；测试可替换此函数以模拟返回/抛异常。"""
    return fe.fit_spectrum(f, zre, zim, **kwargs)


def _call_audit_counts(cases):
    """按逐案例调用审计统计，异常案例不会被漏计。"""
    def _get(r, key):
        return bool((r.get('fit_call_audit') or {}).get(key, False))
    return dict(
        n_fit_calls_started=sum(_get(r, 'started') for r in cases),
        n_fit_calls_completed=sum(_get(r, 'completed') for r in cases),
        n_fit_calls_raised=sum(_get(r, 'raised') for r in cases),
        n_cases_with_evaluation_error=sum(
            _get(r, 'evaluation_error') for r in cases),
    )


def run_execute(doc, preflight_result):
    _, zmap, _, _, _, obs_source, cache = preflight_result
    snrmap = {c['case_id']: c['snr_db'] for c in doc['cases']}
    seedmap = {c['case_id']: c['seed'] for c in doc['cases']}
    fmap = {c['case_id']: gen.GRIDS[c['freq']['grid']] for c in doc['cases']}

    results = dict(stage='B-3.2.5', batch=1, mode='EXECUTED',
                   matrix_sha1=_sha1_file(MATRIX_PATH),
                   source_audit=source_audit(
                       '执行开始时记录：实际加载模块与仓库状态。'),
                   n_cases=len(doc['cases']), cases=[])
    prefit_records = []
    for idx, c in enumerate(doc['cases'], 1):
        cid = c['case_id']
        print(f'[{idx:02d}/{len(doc["cases"])}] {cid} ...', flush=True)
        # 调用审计必须独立于结果整理：即使后续评价抛错，已发生的调用也留存。
        call_audit = dict(started=False, completed=False, raised=False,
                          evaluation_error=False)
        pre, sha_before, fit_reason = None, None, None
        try:
            z_obs, sha, draw = gen.resolve_obs(
                cid, obs_source, zmap, snrmap, seedmap, cache)
            assert sha == c['obs_fingerprint']['obs_sha1']
            assert draw == c['obs_fingerprint']['noise_draw_sha1']
            snap = np.array(z_obs, copy=True)
            sha_before = sha1_complex(snap)
            pre = dict(case_id=cid, obs_source_case=obs_source[cid],
                       sha1_before_fit=sha_before,
                       same_as_registered=bool(
                           sha_before == c['obs_fingerprint']['obs_sha1']),
                       shape=list(snap.shape), dtype=str(snap.dtype))
            if c.get('shared_obs_group') == 'T4ab':
                other = 'T4-b' if cid == 'T4-a' else 'T4-a'
                z_other = gen.resolve_obs(
                    other, obs_source, zmap, snrmap, seedmap, cache)[0]
                sha_other = sha1_complex(z_other)
                pre['pair_check'] = dict(
                    other_case=other, other_sha1=sha_other,
                    sha1_equal=bool(sha_before == sha_other),
                    array_equal=bool(np.array_equal(snap, z_other)),
                    same_object=bool(z_obs is z_other))
                if not (pre['pair_check']['sha1_equal']
                        and pre['pair_check']['array_equal']):
                    raise AssertionError(
                        f'{cid}/{other}: 拟合前输入数组不一致，中止')
            prefit_records.append(pre)

            f = fmap[cid]
            t0 = time.time()
            call_audit['started'] = True
            try:
                out = call_fit_spectrum(f, snap.real, snap.imag,
                                        models=list(c['pool']),
                                        n_starts=10, auto=True, auto_L=False,
                                        zim_sign=1)
                call_audit['completed'] = True
            except Exception:
                call_audit['raised'] = True
                raise
            elapsed = time.time() - t0
            fit_reason = (out.get('dec') or {}).get('reason')
            try:
                sha_after = sha1_complex(snap)
                if sha_after != sha_before:
                    raise AssertionError(f'{cid}: 输入数组在拟合中被改动')

                metrics = evaluate_axes(c, out, zmap[cid], snap, f)
                chosen = out['dec']['chosen']
                results['cases'].append(dict(
                    case_id=cid,
                    input=dict(freq=c['freq'], snr_db=c['snr_db'],
                               seed=c['seed'], pool=list(c['pool']),
                               auto_L=False, n_starts=10,
                               obs_source_case=obs_source[cid]),
                    truth=dict(model=c['model_truth'],
                               params=c['params_truth'], arcs=c['arcs'],
                               tau_ratio=c['tau_ratio']),
                    spectrum=dict(obs_sha1=sha_before,
                                  noise_draw_sha1=draw,
                                  n_points=int(len(snap))),
                    fit=dict(chosen=chosen, reason=out['dec'].get('reason'),
                             adopt=out['dec'].get('adopt'),
                             expected_chosen=c['expected_chosen'],
                             acceptable_chosen=c['acceptable_chosen'],
                             ranking=ranking_rows(out)),
                    metrics=metrics,
                    prefit=pre,
                    timing=dict(elapsed_s=elapsed),
                    fit_call_audit=dict(call_audit),
                ))
            except Exception:
                call_audit['evaluation_error'] = True
                raise
        except Exception as exc:
            results['cases'].append(dict(
                case_id=cid, error=repr(exc),
                traceback=traceback.format_exc()[-2000:],
                prefit=pre,
                sha1_before_fit=sha_before,
                fit_reason=fit_reason,
                fit_call_audit=dict(call_audit)))
            print(f'  [!] {cid}: {exc}', flush=True)
        _jdump(RESULTS_PATH, results)   # 增量落盘，失败案例不隐藏

    results['prefit_records'] = prefit_records
    # 审计计数按"调用是否真的发生"统计，不按结果是否整理成功统计。
    counts = _call_audit_counts(results['cases'])
    results.update(counts)
    results['n_fit_calls'] = counts['n_fit_calls_started']  # 兼容旧字段名
    _jdump(RESULTS_PATH, results)
    return results


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--preflight', action='store_true',
                    help='只做预检（默认行为），不调用拟合')
    ap.add_argument('--execute', action='store_true',
                    help='显式启用 17 条拟合；本轮提交时禁止使用')
    ap.add_argument('--source-audit', action='store_true',
                    help='生成第一批执行来源的事后补充审计（不拟合）')
    args = ap.parse_args()
    if args.execute and args.preflight:
        raise SystemExit('--execute 与 --preflight 不能同时给')

    if args.source_audit:
        audit = source_audit(
            '事后补充：第一批 17 条拟合已完成，无法恢复执行当时状态；'
            '本记录只说明当前实际加载模块与当前仓库状态，不得伪称为执行当时记录。')
        _jdump(SOURCE_AUDIT_PATH, audit)
        print('saved:', SOURCE_AUDIT_PATH)
        return 0

    doc = load_matrix()
    pf = preflight(doc)
    report = pf[0]
    _jdump(PREFLIGHT_PATH, report)
    print('preflight:', 'PASS' if report['passed'] else 'FAIL',
          f"cases={report['n_cases']}  fit_calls={report['fit_calls']}")
    for p in report['problems']:
        print('  [!]', p)
    if report['shared_obs_pair_check']:
        pc = report['shared_obs_pair_check']
        print('T4ab:', 'sha1_equal=%s array_equal=%s same_object=%s'
              % (pc['sha1_equal'], pc['array_equal'], pc['same_object']))
        print('T4 negative control: equal_to_shared=%s'
              % pc['negative_control']['equal_to_shared'])

    if not args.execute:
        print('未进入拟合路径。需要执行时请显式加 --execute（审查通过后）。')
        return 0 if report['passed'] else 1

    if not report['passed']:
        print('预检未通过，拒绝执行拟合。')
        return 1
    results = run_execute(doc, pf)
    print('fit calls: started=%d completed=%d raised=%d evaluation_error=%d'
          % (results['n_fit_calls_started'],
             results['n_fit_calls_completed'],
             results['n_fit_calls_raised'],
             results['n_cases_with_evaluation_error']))
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
