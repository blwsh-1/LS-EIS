# -*- coding: utf-8 -*-
"""拓扑描述 → 正向模型（numpy / JAX 双后端）。

**目的**：把「电路长什么样」和「怎么算它」分开。此前 `nested`（梯形并联）与
`adr`（单节点三支路）各写了一份 numpy 正演 + 一份 jax 正演，加一个拓扑要在
`sampled_keys` / `z_*` / `j_z_*` / `*_prior_table` / `_loglik_*` / `fit_*` /
面板画图 等 8 处同步改，已经出现过「图按 R+L 画、模型其实是 R∥L」的不同步。

这里只做一件事：把电路串解析成一棵静态节点树，再用同一个求值器跑 numpy 或
jax。树在 jax 追踪期是 Python 对象（不是 traec 值），所以天然可 jit，没有动态
形状问题。

语法（与面板 `circuit_builder` 历史语法一致，向后兼容）
----------------------------------------------------
    '+'  串联      '|' 或 '||'  并联      括号分组
    元件：R C Q Qw RL W Wo Ws L
    缩写：ARC = (R|Q)   RC = (R|C)   CPE = Q

元件式（全部按**角频率 ω**，与 `bm_top` / `fit_models` 一致）
----------------------------------------------------------
    R   : R
    C   : 1/(jωC)
    Q   : 1/(Q(jω)^n)                     导纳系数参数化
    Qw  : Q·(ω_ref/ω)^n·exp(-jnπ/2)       窗口幅值参数化（= bm_top.z_cpe）
    RL  : R·jωτ/(1+jωτ)                   R∥L（= bm_top.z_rl_parallel）
    W   : A/√(jω)                         半无限扩散（= bm_diff.z_winf）
    Wo  : R_W·coth(√(jωτ))/√(jωτ)         阻挡边界（= bm_diff.z_wopen）
    Ws  : R_W·tanh(√(jωτ))/√(jωτ)         透射边界（= bm_diff.z_wshort）
    L   : jωL

注意 `Wo`/`Ws` 的 coth/tanh 直接复用 `bm_diff` 的数值稳定实现（三段分支），
不在这里重写——重写一份就等于又埋一个不同步源。

用法
----
    m = compile_spec('R + (Qw|(R + RL))')
    z = m.z_np(omega, {'Rs': 1.0, 'Qw1': 5.0, ...})     # numpy
    zj = m.z_jax(omega, {'Rs': 1.0, ...})               # jax（可 jit/trace）
"""
from __future__ import annotations

import re

import numpy as np

try:                                    # 扩散元件的数值稳定实现，numpy/jax 各一份
    import ls_diff as _DF
except Exception:                       # pragma: no cover
    _DF = None


# --------------------------------------------------------------------------
# 元件表：(参数名模板, 下界, 上界, 初值函数)
# --------------------------------------------------------------------------
def _r_init(k, z):
    """首个 R 取高频截距，其余取极化幅度的一半。"""
    base = float(np.min(z.real))
    span = float(np.max(z.real) - base)
    return base if k == 1 else max(span / 2.0, 1e-3)


def _l_init(w, z):
    """串联电感初值：高频段正虚部处按 L≈Im Z/ω 估。

    固定 1e-3 H 在 100 kHz 就贡献 628 Ω，对 |Z|≈0.5 Ω 的谱是灾难性起点；
    没有正虚部（纯容性）时给 1e-9，交给优化器自己长。
    """
    w = np.asarray(w, float)
    z = np.asarray(z, complex)
    top = w >= float(np.max(w)) / 10.0
    pos = z.imag[top] > 0
    if not pos.any():
        return 1e-9
    return float(np.clip(np.median(z.imag[top][pos] / w[top][pos]), 1e-10, 1e-2))


def _l_init_par(k, w, z):
    """并联 (L|R) 支路的 L 初值（拓扑感知，2026-12-21）。

    原 `_l_init` 用高频段 Im Z/ω 估串联 L；L∥R 在高频被 R 分流，Im/ω 比
    真值小几个数量级（实测 G09/P41 真值 0.0955 H，旧初值给 1e-9，池内只能
    靠随机起点撞好盆地，seed 一变 rwp 从 0.35% 掉到 2.5%）。L∥R 的 Im 峰
    在 ω≈R/L 附近，取中频 ω_mid 与支路电阻估计 R≈ptp(Re Z)/2 给
    L≈R/ω_mid（与 R 元件的初值 `_r_init` 同口径）。
    """
    w = np.asarray(w, float)
    z = np.asarray(z, complex)
    span = float(np.ptp(z.real))
    if span > 1e-9 and np.all(np.isfinite(w)) and w.min() > 0:
        omid = float(np.sqrt(float(np.max(w)) * float(np.min(w))))
        r_guess = max(span / 2.0, 1e-3)
        return float(np.clip(r_guess / max(omid, 1e-12), 1e-10, 1e2))
    return _l_init(w, z)   # k 不使用：初值只依赖 w,z（与其余元件同口径）


ELEMENTS = {
    'R':  dict(names=lambda k: [f'R{k}'],
               bounds=[(1e-3, 1e7)],
               init=lambda k, w, z: _r_init(k, z)),
    'C':  dict(names=lambda k: [f'C{k}'],
               bounds=[(1e-12, 1e2)],
               init=lambda k, w, z: 1e-5),
    'Q':  dict(names=lambda k: [f'Q{k}', f'n{k}'],
               bounds=[(1e-12, 1e2), (0.3, 1.0)],
               init=lambda k, w, z: None),      # 见 _assign_params
    'W':  dict(names=lambda k: [f'sigma{k}'],
               bounds=[(0.0, 1e6)],
               init=lambda k, w, z: 100.0),
    'Wo': dict(names=lambda k: [f'Rw{k}', f'taud{k}'],
               bounds=[(0.0, 1e7), (1e-6, 1e6)],
               init=lambda k, w, z: None),
    'Ws': dict(names=lambda k: [f'Rws{k}', f'taus{k}'],
               bounds=[(0.0, 1e7), (1e-6, 1e6)],
               init=lambda k, w, z: None),
    'L':  dict(names=lambda k: [f'L{k}'],
               bounds=[(0.0, 1e3)],
               init=lambda k, w, z: _l_init(w, z)),
    'RL': dict(names=lambda k: [f'Rrl{k}', f'tau{k}'],
               bounds=[(1e-3, 1e7), (1e-6, 1e6)],
               init=lambda k, w, z: None),
    'Qw': dict(names=lambda k: [f'Qw{k}', f'nw{k}'],
               bounds=[(1e-12, 1e7), (0.3, 1.0)],
               init=lambda k, w, z: None),
}

EXPANSIONS = {'ARC': '(R|Q)', 'RC': '(R|C)', 'CPE': 'Q'}

_TOKEN = re.compile(r'ARC|RC|Wo|Ws|CPE|Qw|RL|\|\||[|()+]|[RQCLW]')


# --------------------------------------------------------------------------
# 节点树 / 解析
# --------------------------------------------------------------------------
class Node:
    __slots__ = ('kind', 'children', 'elem', 'params')

    def __init__(self, kind, elem=None, children=None):
        self.kind = kind          # 'elem' | 'series' | 'parallel'
        self.elem = elem
        self.children = children or []
        self.params = []          # [(name, lo, hi, initfn)]


def tokenize(spec: str):
    spec = spec.replace(' ', '')
    for short, long in EXPANSIONS.items():
        spec = spec.replace(short, long)
    tokens = _TOKEN.findall(spec)
    if ''.join(tokens) != spec:
        bad = spec
        for t in tokens:
            bad = bad.replace(t, '', 1)
        raise ValueError(f'电路描述含无法识别的字符：{bad!r}；完整串：{spec!r}')
    return tokens


def parse(spec: str) -> Node:
    raw = str(spec or '')
    tokens = tokenize(raw)
    pos = [0]

    def peek():
        return tokens[pos[0]] if pos[0] < len(tokens) else None

    def take():
        t = peek()
        if t is None:
            # 断在串尾时，「缺元件」和「缺右括号」是完全不同的改法：前者要在
            # '+W' 后面补一项，后者要在末尾补 ')'。按括号收支分清楚再报。
            depth = (sum(1 for x in tokens if x == '(')
                     - sum(1 for x in tokens if x == ')'))
            head = (f'电路描述意外结束：缺 {depth} 个右括号' if depth > 0
                    else '电路描述意外结束：还缺一个元件')
            raise ValueError(head + _where())
        pos[0] += 1
        return t

    def _where():
        """出错点上下文。

        只报「电路描述意外结束」，用户既不知道断在哪个 '+'，也不知道自己
        输入框里到底是什么串（面板把串放在右侧一栏，报错却弹在左侧进度条
        下面）——2026-12-12 实测用户就是卡在这条无信息的红字上。把「已读到
        哪、还剩什么、完整串是什么」一起带上，一眼能看出缺的是元件还是 ')'。
        """
        got = ''.join(tokens[:pos[0]])
        rest = ''.join(tokens[pos[0]:])
        if rest:
            return (f'；电路串：{raw!r}'
                    f'（已读到 {got!r}，后面还剩 {rest!r}）')
        return f'；电路串：{raw!r}（断在串尾）'

    def factor():
        t = take()
        if t == '(':
            node = expr()
            if take() != ')':
                raise ValueError('括号未闭合：这里应该是 ")"' + _where())
            return node
        if t in ELEMENTS:
            return Node('elem', elem=t)
        if t == ')':
            raise ValueError('多了一个右括号' + _where())
        raise ValueError(f'元素 {t!r} 不是元件，也不是左括号')

    def term():
        node = factor()
        while peek() in ('||', '|'):
            take()
            node = Node('parallel', children=[node, factor()])
        return node

    def expr():
        node = term()
        while peek() == '+':
            take()
            node = Node('series', children=[node, term()])
        return node

    root = expr()
    if pos[0] != len(tokens):
        raise ValueError(f'电路描述尾部有多余内容：{tokens[pos[0]:]}')
    return root


def assign_params(root: Node, overrides=None, names=None):
    """遍历树，为每个元件实例分配参数名、界、初值。

    自动命名与面板口径一致（Rs / R1 / Q1,n1 / …）：
      R（及 RL 里的 R）共用一条电阻序号：第一个**裸 R**叫 Rs，其余 R1、R2…；
      Q 与 Qw 共用一条 CPE 序号：Q1/n1、Q2/n2…（图上显示 CPE1…）；
      C/L/sigma/Rw/Rws 各自编号。RL 的 τ 跟它的 R 编号（R2 → tau2）。

    overrides：高级元件模式
      {'R': {'lo': -1e7, 'first_lo': 1e-3}, 'Q': {'n_hi': 1.5}, ...}
      `first_lo` 只作用第一个 R 元件（惯例是 Rs）——串联欧姆电阻必须为正，
      放开负 R 是为了表达吸附/钝化体系的感抗环，不该把 Rs 拖负。

    names：按**文档顺序**显式指定参数名（长度必须等于自动分配的数量），
      供 `bm_top` 把 spec 参数名映射回它自己的键名（Rs/R1/Q1/n1…）。
    """
    overrides = overrides or {}
    counters = {}              # 每种元件类型自己的计数（界/初值 overrides 用）
    r_seq = 0                  # 电阻统一序号（R 与 RL 共用）
    r_bare = 0                 # 是否已经出现过裸 R（第一个才叫 Rs）
    q_seq = 0                  # CPE 统一序号（Q 与 Qw 共用）
    auto = []      # [(name, lo, hi, initfn)]

    def r_name(is_bare):
        nonlocal r_seq, r_bare
        r_seq += 1
        if is_bare and r_bare == 0:
            r_bare = 1
            return 'Rs'
        # Rs 槽位还没被裸 R 用掉时（电路以 RL 开头），RL 的 R 顶替普通序号
        return f'R{r_seq - 1}' if r_bare else f'R{r_seq}'

    def q_name():
        nonlocal q_seq
        q_seq += 1
        return f'Q{q_seq}', f'n{q_seq}'

    def walk(node, parent=None):
        if node.kind == 'elem':
            t = node.elem
            k = counters.get(t, 0) + 1
            counters[t] = k
            if t == 'R':
                pnames = [r_name(is_bare=True)]
            elif t == 'RL':
                rn = r_name(is_bare=False)
                pnames = [rn, f'tau{rn[1:]}']
            elif t in ('Q', 'Qw'):
                pnames = list(q_name())
            else:
                pnames = ELEMENTS[t]['names'](k)
            bounds = list(ELEMENTS[t]['bounds'])
            ov = overrides.get(t) or {}
            if ov:
                if 'lo' in ov:
                    lo0 = ov['first_lo'] if (k == 1 and 'first_lo' in ov) else ov['lo']
                    bounds[0] = (lo0, bounds[0][1])
                if 'n_hi' in ov and len(bounds) > 1:
                    bounds[1] = (bounds[1][0], ov['n_hi'])
            if t in ('Q', 'Qw'):
                raw = [(pnames[0], bounds[0][0], bounds[0][1],
                        (lambda w, z: float(np.max(np.abs(z)))) if t == 'Qw'
                        else (lambda w, z: 1e-4)),
                       (pnames[1], bounds[1][0], bounds[1][1], lambda w, z: 0.85)]
            elif t == 'RL':
                raw = [(pnames[0], bounds[0][0], bounds[0][1],
                        lambda w, z: max(float(np.max(z.real) - np.min(z.real)), 1e-3)),
                       (pnames[1], bounds[1][0], bounds[1][1],
                        lambda w, z: 1.0 / max(float(w[0]), 1e-12))]
            elif t in ('Wo', 'Ws'):
                raw = [(pnames[0], bounds[0][0], bounds[0][1],
                        lambda w, z: max(float(np.ptp(z.real)), 1.0)),
                       (pnames[1], bounds[1][0], bounds[1][1],
                        lambda w, z: 1.0 / max(float(w[0]), 1e-12))]
            else:
                fn = ELEMENTS[t]['init']
                if t == 'L' and parent is not None \
                        and parent.kind == 'parallel' \
                        and any(c.kind == 'elem' and c.elem == 'R'
                                for c in parent.children):
                    # (L|R) 并联支路的初值不能按串联 L 估（R 分流会低估几个
                    # 数量级），见 _l_init_par。
                    fn = _l_init_par
                raw = [(pn, bd[0], bd[1], (lambda w, z, f=fn, kk=k: f(kk, w, z)))
                       for pn, bd in zip(pnames, bounds)]
            node.params = raw
            auto.extend(raw)
        else:
            for c in node.children:
                walk(c, node)

    walk(root)
    if names is not None:
        if len(names) != len(auto):
            raise ValueError(f'names 长度 {len(names)} 与电路参数数 {len(auto)} 不符')
        # 重新写回名字：按文档顺序替换
        it = iter(names)
        for node in _iter_nodes(root):
            for i, item in enumerate(node.params):
                node.params[i] = (next(it), item[1], item[2], item[3])
    los = [p[1] for p in auto]
    his = [p[2] for p in auto]
    inits = [p[3] for p in auto]
    final_names = list(names) if names is not None else [p[0] for p in auto]
    return final_names, los, his, inits


def _iter_nodes(root: Node):
    stack = [root]
    while stack:
        n = stack.pop(0)
        if n.kind == 'elem':
            yield n
        else:
            stack = list(n.children) + stack


# --------------------------------------------------------------------------
# 求值：同一个树，两套数组后端
# --------------------------------------------------------------------------
def _coth_over_z(z, xp):
    """coth(z)/z：np 走 bm_diff 的分段实现，jax 走它的 clip 版。"""
    if xp is np:
        return _DF._coth_over_z(z)
    return _DF._coth_over_z(z)


def _tanh_over_z(z, xp):
    if xp is np:
        return _DF._tanh_over_z(z)
    return _DF._tanh_over_z(z)


def eval_node(node: Node, omega, pm, w_ref, xp):
    """按节点树求值。omega 为角频率；pm 为 {参数名: 值}。"""
    if node.kind == 'elem':
        t = node.elem
        p = [pm[nm] for nm, _, _, _ in node.params]
        jw = 1j * omega
        if t == 'R':
            return p[0] * xp.ones_like(omega, dtype=complex)
        if t == 'C':
            return 1.0 / (jw * p[0])
        if t == 'Q':
            return 1.0 / (p[0] * jw ** p[1])
        if t == 'Qw':
            wr = w_ref if w_ref is not None else float(np.sqrt(np.min(omega) * np.max(omega)))
            return p[0] * (wr / omega) ** p[1] * xp.exp(-1j * p[1] * np.pi / 2.0)
        if t == 'RL':
            x = omega * p[1]
            return p[0] * (1j * x) / (1.0 + 1j * x)
        if t == 'W':
            return p[0] / xp.sqrt(jw)
        if t == 'Wo':
            return p[0] * _coth_over_z(xp.sqrt(jw * p[1]), xp)
        if t == 'Ws':
            return p[0] * _tanh_over_z(xp.sqrt(jw * p[1]), xp)
        if t == 'L':
            return jw * p[0]
        raise ValueError(t)
    parts = [eval_node(c, omega, pm, w_ref, xp) for c in node.children]
    if node.kind == 'series':
        z = parts[0]
        for q in parts[1:]:
            z = z + q
        return z
    inv = 1.0 / parts[0]
    for q in parts[1:]:
        inv = inv + 1.0 / q
    return 1.0 / inv


class Model:
    """编译后的电路：树 + 参数表 + 两个后端。"""

    __slots__ = ('spec', 'root', 'names', 'bounds', 'inits', 'nparam')

    def __init__(self, spec, root, names, bounds, inits):
        self.spec = spec
        self.root = root
        self.names = tuple(names)
        self.bounds = (tuple(b[0] for b in bounds), tuple(b[1] for b in bounds))
        self.inits = tuple(inits)
        self.nparam = len(names)

    # -- 后端 --
    def z_np(self, omega, pm, w_ref=None):
        return eval_node(self.root, np.asarray(omega, float), pm, w_ref, np)

    def z_jax(self, omega, pm, w_ref=None, jnp=None):
        if jnp is None:
            import jax.numpy as jnp
        return eval_node(self.root, omega, pm, w_ref, jnp)

    # -- 初值 --
    def init_from(self, omega, z):
        return np.array([fn(omega, z) for fn in self.inits], dtype=float)

    def unpack(self, values):
        return dict(zip(self.names, values))

    def __repr__(self):
        return f'Model({self.spec!r}, nparam={self.nparam})'


def compile_spec(spec: str, *, names=None, overrides=None) -> Model:
    root = parse(spec)
    nm, los, his, inits = assign_params(root, overrides=overrides, names=names)
    return Model(spec, root, nm, list(zip(los, his)), inits)


def _selftest():
    """极简自检：解析、两条后端一致、参数名映射。"""
    m = compile_spec('R + (Qw|(R + RL))')
    assert m.names == ('Rs', 'Q1', 'n1', 'R1', 'R2', 'tau2'), m.names
    w = 2 * np.pi * np.logspace(-2, 5, 12)
    pm = {'Rs': 1.0, 'Q1': 10.0, 'n1': 0.85, 'R1': 20.0, 'R2': 5.0, 'tau2': 1e-3}
    z1 = m.z_np(w, pm)
    z2 = m.z_jax(w, pm)
    assert np.allclose(z1, np.asarray(z2), rtol=0, atol=1e-12 * np.max(np.abs(z1)))
    m2 = compile_spec('R + (Qw|(R + RL))',
                      names=('Rs', 'Q1', 'n1', 'R1', 'R_ad', 'tau_ad'))
    assert m2.names[0] == 'Rs' and m2.names[-1] == 'tau_ad'
    print('bm_topo selftest ok:', m, '|', m2)


if __name__ == '__main__':
    _selftest()
