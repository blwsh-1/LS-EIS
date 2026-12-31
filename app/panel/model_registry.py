# -*- coding: utf-8 -*-
"""模型注册表：声明全集 U0、别名折叠、父子边（可数值验证的退化映射）。

规格：docs/候选覆盖与调度规格_2026-12-30.md §4。

纯数据 + 纯函数：只在首次调用时从 fit_models.MODELS 元数据构建一次图，
不 import fit_route / fit_decide / fit_pipeline，不写文件、不改 MODELS。

口径：
  * U0 = canonical(FAMILY_MODELS['ALL']) ∪ {V-K1..K4-ZARC-L}
    （canonical(ALL)=72：V 18 + NA 8 + P 13 + X 36 − 3 个已登记别名；
      + 4 个无扩散 -L：AUTO 命中感抗证据时会补这些，全集不能比生产更窄 ⇒ 76）
  * 别名（equivalent_of / ALIAS）折叠到规范名；U0 里只出现规范名。
  * 父子边 = 「一步复杂化」，只有参数映射能被**退化恒等式**验证的边才登记：
      把子模型相对父模型新增的元件置为不贡献（幅值 0 / 新增弧 R→0），
      要求 |Z_子(map(p)) − Z_父(p)| / |Z_父(p)| < 1e-8。
    没有可验证映射的关系（如 N-nested1 → N-nested2）不登记为边，
    避免邻居查询给出错误的结构关系。

  * 退化的极限值：新增弧 R 取 1e-12 而不是精确 0 —— ZARC 的 (jwRQ)^n 在
    R·Q=0 处出 nan（实测 V-K2 的第二弧 R=0 整条曲线变 nan），取 1e-12 时
    相对误差 ~1e-12，仍远小于 1e-8 门限。
"""
from __future__ import annotations

import hashlib
import re

import numpy as np

UNIVERSE_VERSION = 'univ_v0'
EDGE_KINDS = ('add_arc', 'add_diffusion', 'add_L', 'x_qser', 'x_rser')
_DEGEN_EPS_R = 1e-12           # 新增弧 R 的退化极限值（见模块 docstring）
_V_RE = re.compile(r'^V-K(\d+)-ZARC(?:-(W|Ws|Wo))?(-L)?$')
_R_TAIL = re.compile(r'^Rw[so]?\d*$')      # Rws1 / Rw1 / Rwo ...
_TAU_TAIL = re.compile(r'^tau[dsD]?\d*$')  # taus1 / taud1 / tauD（NA 族大写 D）
_NEW_R = re.compile(r'^R\d+$')
_NEW_Q = re.compile(r'^Q\d+$')
_NEW_N = re.compile(r'^n\d+$')

# 显式零化的幅值参数（扩散幅值 / 感抗 / NA 的 Aw）
_ZERO_NAMES = ('sigma1', 'L1', 'Aw', 'Rws', 'Rwo')

_CACHE = {}


# ---------------------------------------------------------------------------
# 基础：规范名 / 等价类
# ---------------------------------------------------------------------------
def canonical(name):
    """别名折叠到规范名：先 ALIAS（旧模板名），再 equivalent_of；未知名原样返回。"""
    from fit_models import ALIAS, canonical_model_name
    s = str(name or '')
    s = ALIAS.get(s, s)
    try:
        return canonical_model_name(s)
    except Exception:
        return s


def equivalent_class(name):
    """同构等价类（规范名在首，其余为已登记别名，按名排序）。"""
    from fit_models import MODELS
    c = canonical(name)
    mem = [m for m in MODELS if canonical(m) == c and m != c]
    return [c] + sorted(mem)


def is_alias(name):
    """是否为已登记别名（非规范名）。"""
    return canonical(name) != str(name or '')


# ---------------------------------------------------------------------------
# 声明全集 U0
# ---------------------------------------------------------------------------
def universe(version=None):
    """声明全集（规范名列表）。v0 = canonical(ALL) + V-K*-ZARC-L = 76。"""
    if version not in (None, UNIVERSE_VERSION):
        raise ValueError(f'未知 universe 版本: {version}')
    from fit_models import FAMILY_MODELS, MODELS
    allm = list(FAMILY_MODELS.get('ALL') or [])
    canon = [m for m in allm if canonical(m) == m]
    l_models = sorted(m for m in MODELS
                      if re.fullmatch(r'V-K\d+-ZARC-L', m))
    out = list(dict.fromkeys(canon + l_models))
    return out


def universe_id(version=None):
    """全集哈希：'univ_v0:' + sha1(sorted(universe))[:12]。结果可比性基准。"""
    ver = version or UNIVERSE_VERSION
    u = universe(ver)
    h = hashlib.sha1('\n'.join(sorted(u)).encode('utf-8')).hexdigest()[:12]
    return f'{ver}:{h}'


# ---------------------------------------------------------------------------
# 父子边（可达性 + 退化映射）
# ---------------------------------------------------------------------------
def _degen_value(nm):
    """子模型新增参数（父模型没有的）的退化取值。"""
    if nm in _ZERO_NAMES:
        return 0.0
    if _R_TAIL.match(nm):
        return 0.0
    if _TAU_TAIL.match(nm):
        return 1.0                # 幅值为 0 时 tau 不起作用
    if _NEW_R.match(nm):
        return _DEGEN_EPS_R       # 新增弧 R→0（精确 0 会出 nan）
    if _NEW_Q.match(nm) or _NEW_N.match(nm):
        return 1.0
    return 0.0


def _build_edges():
    from fit_models import MODELS
    K_MAX = 4
    edges = []
    seen = set()

    def add(p, c, kind):
        if p == c or (p, c) in seen:
            return
        if p not in MODELS or c not in MODELS:
            return
        seen.add((p, c))
        edges.append((p, c, kind))

    for nm in sorted(MODELS):
        mt = _V_RE.match(nm)
        if not mt:
            continue
        K = int(mt.group(1))
        d = mt.group(2) or None
        L = bool(mt.group(3))
        if K < K_MAX:
            ch = 'V-K%d-ZARC%s%s' % (K + 1, ('-' + d) if d else '',
                                     '-L' if L else '')
            add(nm, ch, 'add_arc')
        if d is None:
            for d2 in ('W', 'Ws', 'Wo'):
                ch = 'V-K%d-ZARC-%s%s' % (K, d2, '-L' if L else '')
                add(nm, ch, 'add_diffusion')
        if not L:
            ch = 'V-K%d-ZARC%s-L' % (K, ('-' + d) if d else '')
            add(nm, ch, 'add_L')
    # X 特殊连接：QSER / RSER 在扩散幅值→0 时退化为同 K 的 V-K*-ZARC。
    # X-RSER-K1-ZARC-* 已登记等价于 N-nested1-*（canonical 折叠），
    # 边终点用规范名，从而把 NA 族的三个模型也接进父子图（实测 Aw/Rwo→0 严格相等）。
    for K in range(1, K_MAX + 1):
        for d in ('W', 'Ws', 'Wo'):
            for topo in ('QSER', 'RSER'):
                raw = f'X-{topo}-K{K}-ZARC-{d}'
                if raw not in MODELS:
                    continue
                ch = canonical(raw)
                pa = f'V-K{K}-ZARC'
                add(pa, ch, 'x_' + topo.lower())
    return edges


def _graph():
    if 'g' not in _CACHE:
        edges = _build_edges()
        ch = {}
        pa = {}
        kind = {}
        for p, c, k in edges:
            ch.setdefault(p, []).append(c)
            pa.setdefault(c, []).append(p)
            kind[(p, c)] = k
        _CACHE['g'] = dict(edges=edges,
                           children={k: sorted(set(v)) for k, v in ch.items()},
                           parents={k: sorted(set(v)) for k, v in pa.items()},
                           kind=kind)
    return _CACHE['g']


def edges():
    """全部已登记边 [(parent, child, kind), ...]（稳定顺序）。"""
    return list(_graph()['edges'])


def children(name):
    """一步复杂化（父→子）。"""
    g = _graph()
    return list(g['children'].get(canonical(name), ()))


def parents(name):
    """一步简化（子→父）。"""
    g = _graph()
    return list(g['parents'].get(canonical(name), ()))


def neighbors(name):
    """结构邻域 = children ∪ parents（L2 邻域补查用）。"""
    c = canonical(name)
    return sorted(set(children(c)) | set(parents(c)))


def edge_kind(parent, child):
    """边类型；不是边返回 None。"""
    g = _graph()
    return g['kind'].get((canonical(parent), canonical(child)))


def degenerate_map(parent, child, p):
    """把父模型参数 p 映射成子模型参数，使子模型阻抗 == 父模型（新增元件不贡献）。

    返回 np.ndarray（长度 == child 的参数个数）；不是边或长度不符返回 None。
    只依赖参数名对齐：同名复制，新增名按 _degen_value 取退化值。
    """
    try:
        from fit_models import MODELS
        pc = canonical(parent)
        cc = canonical(child)
        if (pc, cc) not in _graph()['kind']:
            return None
        mp, mc = MODELS.get(pc), MODELS.get(cc)
        if not mp or not mc:
            return None
        pn = list(mp.get('param_names') or [])
        cn = list(mc.get('param_names') or [])
        vals = np.asarray(p, float).reshape(-1)
        if vals.size != len(pn):
            return None
        src = dict(zip(pn, (float(x) for x in vals)))
        out = [src[nm] if nm in src else float(_degen_value(nm))
               for nm in cn]
        return np.asarray(out, float)
    except Exception:
        return None


# ---------------------------------------------------------------------------
# 校验
# ---------------------------------------------------------------------------
def validate():
    """结构自检：返回问题列表（空 = 通过）。不跑数值恒等式（见 verify_mappings）。"""
    from fit_models import MODELS
    probs = []
    u = universe()
    if len(set(u)) != len(u):
        probs.append('U0 有重复项')
    for m in u:
        if m not in MODELS:
            probs.append(f'U0 成员不在 MODELS: {m}')
        if canonical(m) != m:
            probs.append(f'U0 含非规范名: {m} → {canonical(m)}')
    # 别名目标必须存在且是规范名
    for m, md in MODELS.items():
        eq = (md or {}).get('equivalent_of')
        if eq:
            if eq not in MODELS:
                probs.append(f'别名目标不存在: {m} → {eq}')
            elif canonical(eq) != eq:
                probs.append(f'别名目标不是规范名: {m} → {eq}')
    g = _graph()
    for p, c, k in g['edges']:
        if p not in MODELS or c not in MODELS:
            probs.append(f'边端点不在 MODELS: {p} → {c}')
            continue
        if canonical(p) != p or canonical(c) != c:
            probs.append(f'边端点含别名: {p} → {c}')
        if k not in EDGE_KINDS:
            probs.append(f'未知边类型: {p} → {c} ({k})')
        mp, mc = MODELS[p], MODELS[c]
        cn = list(mc.get('param_names') or [])
        pn = list(mp.get('param_names') or [])
        # 每条边都必须可映射且长度匹配
        q = degenerate_map(p, c, [1.0] * len(pn))
        if q is None or q.size != len(cn):
            probs.append(f'边不可映射: {p} → {c}')
    # 有向无环
    color = {}

    def _dfs(x):
        color[x] = 1
        for y in g['children'].get(x, ()):
            if color.get(y) == 1:
                return False
            if color.get(y) is None and not _dfs(y):
                return False
        color[x] = 2
        return True

    for x in list(g['children']):
        if color.get(x) is None and not _dfs(x):
            probs.append(f'父子图有环（经 {x}）')
            break
    return probs


def verify_mappings(n=3, seed=7, rtol=1e-8):
    """数值验收：对每条边做 n 组随机参数的退化恒等式检查，返回问题列表。

    只做检查、不改任何状态；约 1–2 秒（88 条边 × n 组 × 41 点）。
    """
    from fit_models import MODELS
    rng = np.random.default_rng(int(seed))
    w = 2.0 * np.pi * np.logspace(-2, 5, 41)
    probs = []
    for p, c, k in _graph()['edges']:
        mp, mc = MODELS[p], MODELS[c]
        for _ in range(int(n)):
            pn = list(mp.get('param_names') or [])
            vals = []
            for nm in pn:
                if nm == 'Rs':
                    vals.append(rng.uniform(1.0, 20.0))
                elif re.fullmatch(r'R\d+|Rws\d*|Rw\d*', nm):
                    vals.append(10 ** rng.uniform(0.0, 2.5))
                elif re.fullmatch(r'Q\d+', nm):
                    vals.append(10 ** rng.uniform(-6.0, -2.0))
                elif re.fullmatch(r'n\d+', nm):
                    vals.append(rng.uniform(0.5, 0.98))
                elif nm == 'sigma1':
                    vals.append(10 ** rng.uniform(-1.0, 1.5))
                elif re.fullmatch(r'tau[ds]?\d*', nm):
                    vals.append(10 ** rng.uniform(-3.0, 1.0))
                elif nm == 'L1':
                    vals.append(10 ** rng.uniform(-9.0, -5.0))
                else:
                    vals.append(1.0)
            pp = np.asarray(vals, float)
            pc = degenerate_map(p, c, pp)
            if pc is None:
                probs.append(f'{p}→{c}: 映射失败')
                break
            try:
                za = mp['z'](w, pp)
                with np.errstate(all='ignore'):
                    zb = mc['z'](w, pc)
            except Exception as e:              # pragma: no cover
                probs.append(f'{p}→{c}: z 抛错 {type(e).__name__}: {e}')
                break
            if not (np.all(np.isfinite(za)) and np.all(np.isfinite(zb))):
                probs.append(f'{p}→{c}: 非有限值')
                break
            scale = max(float(np.max(np.abs(za))), 1e-30)
            err = float(np.max(np.abs(zb - za))) / scale
            if not (err < rtol):
                probs.append(f'{p}→{c}: 退化误差 {err:.3e} ≥ {rtol}')
                break
    return probs
