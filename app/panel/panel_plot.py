# -*- coding: utf-8 -*-
"""出图与绘图样式辅助（matplotlib）：Nyquist / Bode / 残差 / DRT / KK / 特征图 / 电路图。

从 server.py 拆出（P1-1 第 3 步，只搬不改）。server.py 显式导入这些名字并沿用原名。
本模块依赖 panel_state（STATE/LOCK）、panel_meta（adopt / DRT / 特征量）与 fit_engine；
不 import server，不接触 HTTP。PLOT_LOCK 留在本模块（_make_plot 内加锁）。
"""
from __future__ import annotations

import io
import math
import re
import threading
from pathlib import Path

import numpy as np

import matplotlib
matplotlib.use('Agg')
from matplotlib.lines import Line2D
from matplotlib.transforms import Bbox

import figstyle as FS
plt = FS.plt        # 惰性 pyplot 代理（见 figstyle）：第一次真正画图才导入

from fit_engine import MODELS
from panel_state import LOCK, STATE
from panel_meta import (
    _drt_gauss_curve, _drt_sanitize, _effective_model, _fit_model,
    _infer_cond_pot, _infer_current, _kk_analyze, _picked_model,
    _rct_of, _rpol_01hz, _result,
)

# matplotlib 的 rc_context 是"改全局再改回来"，不是线程安全的。面板是
# ThreadingHTTPServer，两个请求同时出图会互相串样式（A 图的刻度方向跑到 B 图上）。
# 出图本身 ~0.1-0.3 s，串行化的代价可以接受，换来的是不会出现"偶发的怪图"。
PLOT_LOCK = threading.Lock()

# 颜色不再在这里定义：走 figstyle.PALETTES（okabe_ito / npg / tab10 / mono），
# 按主题+调色板取。点形和线型仍在这里，因为它们跟"第几条谱"绑定，
# 是数据身份的一部分，不属于样式层。
AUTO_MARKERS = ['o', 's', '^', 'D', 'v', 'x', '+']
AUTO_LS = ['-', '--', '-.', ':']


def _alt_ls(base):
    """多阶曲线用：取一个与 base 不同的线型，保证一阶/二阶能区分。"""
    for cand in ('--', '-.', ':', '-'):
        if cand != base:
            return cand
    return '-'


def _series_style(rec, opts, idx, ls_key='ls_ny'):
    """逐条样式优先；未设置时按索引自动分配颜色/点形/线型。

    ls_key：ls_ny = Nyquist + Bode 共用；ls_drt = DRT / Tafel / Rpol 共用。
    旧版只有 ls_fq，读取时作为 ls_drt 的回退。
    """
    st = (opts.get('styles') or {}).get(rec.get('id')) or {}
    if st.get('hide'):
        return None
    # 配色索引必须按「全部结果的固定顺序」，不能按本次勾选的顺序：
    # 前端取色器按 results 全局序号取色，勾两条谱时服务端若从 0 重排，
    # 0100mA 在取色器里是紫色、图上却画成蓝色。colorder 由前端随请求下发。
    order = opts.get('colorder') or []
    if rec.get('id') in order:
        idx = order.index(rec['id'])
    # 取色走调色板（figstyle.PALETTES），不再钉死 tab10：
    # 换配色 = 面板上换一个下拉，9 张图一起变，且同一条谱跨图同色。
    color = FS.series_color(idx)
    ls = st.get(ls_key)
    if not ls and ls_key == 'ls_drt':
        ls = st.get('ls_fq')

    def _f(x):
        try:
            v = float(x)
        except (TypeError, ValueError):
            return None
        return v if np.isfinite(v) and v > 0 else None

    return dict(
        # 用户显式点过颜色 → 后面不要被"单谱双色"覆盖掉
        explicit=bool(st.get('color') or st.get('pcolor')),
        line=(st.get('color') or color),
        # 线色点色已合并成一个「颜色」：pcolor 只剩旧存档才有的字段，
        # 有就优先（尊重历史设置），没有就跟着 color 走，最后才回落自动色。
        point=(st.get('pcolor') or st.get('color') or color),
        marker=(st.get('marker') or AUTO_MARKERS[idx % len(AUTO_MARKERS)]),
        ls=(ls or AUTO_LS[idx % len(AUTO_LS)]),
        # 点大小 / 线宽：None = 用各图自己的默认（Nyquist 3.5、Bode 4、线 2）
        ms=_f(st.get('ms')), lw=_f(st.get('lw')),
        model=(st.get('model') or ''))


def _resid_ylim(vals, ref=None, floor=1.0):
    """残差图纵轴：按数据量级定框，参考线（±5% / KK 阈值）放得下才为它撑高。

    原来拟合残差图写死 ±40%，残差都在 ±5% 时整张图大半是空的；KK 残差图
    则被 5×median 的阈值线撑到 ±10% 以上。统一成「数据定框」：参考线在
    1.35 倍以内就一起收进来，超出就不为它留白（调用方把图例文案改成
    「超出显示范围」）。返回 (±lim 的半幅, 参考线是否在范围内)。
    """
    v = np.abs(np.asarray(vals, float)).ravel()
    v = v[np.isfinite(v)]
    dmax = float(v.max()) if v.size else 0.0
    lim = max(dmax * 1.18, float(floor))
    if ref is None:
        return lim, False
    ok = float(ref) <= lim * 1.35
    if ok:
        lim = max(lim, float(ref) * 1.12)
    return lim, ok


def _legend(ax, opts=None, **kw):
    """统一图例：可拖拽定位（轴内归一坐标），底色/边框/字号跟主题走。

    位置语义：
      legendx/legendy < 0（默认 -1）→ 自动，交给 matplotlib 找空白处；
      ≥ 0 → 图例**左上角**钉在 (x, y) 这个轴内归一坐标上（0,0 左下，1,1 右上）。
    这样前端把鼠标位置换算成轴内坐标直接传进来即可，拖到哪就是哪。
    """
    opts = opts or {}
    kw.setdefault('fontsize', plt.rcParams.get('legend.fontsize', 7))
    kw.setdefault('ncol', 2)
    try:
        lx = float(opts.get('legendx', -1.0))
        ly = float(opts.get('legendy', -1.0))
    except (TypeError, ValueError):
        lx, ly = -1.0, -1.0
    # 兼容旧值：以前默认是 1.0/1.0（右上锚点），当成"自动"
    if abs(lx - 1.0) < 1e-9 and abs(ly - 1.0) < 1e-9:
        lx = ly = -1.0
    if lx >= 0 and ly >= 0:
        kw.setdefault('loc', 'upper left')
        # 注意 'best' 不能配 bbox_to_anchor（会把图例甩到坐标框外），所以自动档不传锚点
        kw.setdefault('bbox_to_anchor', (lx, ly))
        kw.setdefault('bbox_transform', ax.transAxes)
        # 锚点=图例左上角本身。默认 borderaxespad=0.5 会再顶开半个字号，
        # 导致"设 0.30 实际落在 0.308"，拖起来图例会跟手慢半拍。
        kw.setdefault('borderaxespad', 0.0)
    else:
        kw.setdefault('loc', 'best')
    kw.setdefault('frameon', plt.rcParams.get('legend.frameon', True))
    # 底色/边框不再写死。原来这里钉的是 framealpha=0 + edgecolor='none'，
    # 结果图例文字直接压在数据点和网格上（"看不清"的主因之一）。
    kw.setdefault('framealpha', plt.rcParams.get('legend.framealpha', 1.0))
    kw.setdefault('edgecolor', plt.rcParams.get('legend.edgecolor', 'black'))
    kw.setdefault('fancybox', plt.rcParams.get('legend.fancybox', False))
    leg = ax.legend(**kw)
    # 轴外图例（bbox_to_anchor 落在坐标框下方）必须参与 tight bbox，
    # 否则 savefig(bbox_inches='tight') 会把它裁掉——KK 重建图的图例
    # 就是这样消失的。轴内图例则关掉 in_layout，避免把坐标框推歪。
    ba = kw.get('bbox_to_anchor')
    outside = bool(ba and isinstance(ba, (tuple, list)) and len(ba) > 1
                   and float(ba[1]) < 0)
    leg.set_in_layout(bool(outside))
    leg._eis_outside = outside
    # 没有可见底色的图例压在数据上会看不清：给文字加一圈白描边，比整块白底干净。
    # 判定要看 alpha，不能只看 frameon——透明底是 frameon=True + framealpha=0，
    # 只看 get_visible() 会漏掉它，结果图例在曲线上一团糊。
    # 默认：看不见底 → 2pt 描边；有可见底 → 不描。样式面板可覆盖（0 = 不描）。
    _halo = (opts.get('style') or {}).get('leghalo')
    try:
        halo = 2.0 if _halo in (None, '') else max(0.0, float(_halo))
    except (TypeError, ValueError):
        halo = 2.0
    fr = leg.get_frame()
    fa = fr.get_alpha()
    see_through = (not fr.get_visible()) or (fa is not None and float(fa) <= 0.01)
    if halo and see_through:
        import matplotlib.patheffects as pe
        for t in leg.get_texts():
            t.set_path_effects([pe.withStroke(linewidth=halo,
                                              foreground='white')])
    # 挂在轴上：_finish 里据此算出图例在轴内的矩形，前端只在图例上按下才拖
    ax._eis_legend = leg
    ax._eis_legend_auto = not (lx >= 0 and ly >= 0)
    # 太宽时要按新字号**重建**（Legend 没有 set_fontsize），所以把建图例的
    # 参数和描边值一起存下来。
    leg._eis_kw = dict(kw)
    leg._eis_halo = halo if see_through else 0
    # 用户在面板里显式填了图例字号，就别让 _shrink_legend 又悄悄缩回去
    try:
        leg._eis_user_fs = 'legfs' in (FS.parse_style(opts.get('style')) or {})
    except Exception:
        leg._eis_user_fs = False
    # 轴内图例不该反过来让 tight_layout 为它腾地方（比画幅还宽的图例会把
    # 坐标框整个推右）；轴外图例则要参与 tight bbox，否则会被裁掉。
    leg.set_in_layout(bool(getattr(leg, '_eis_outside', False)))
    return leg


# ---------------------------------------------------------------------------
# 画幅与收尾：全项目共用一张表 + 一个函数
# ---------------------------------------------------------------------------
# 原来 9 个分支各写 plt.subplots(figsize=(7.5, 6)) / (7.5, 6.6) / (7.5, 4.9)
# / (7.5, 4.6) / (7.5, 5) / (10, _h)，7 种写法散在各处；改画幅要逐个找。
# 现在按"图种"查表，想统一改宽度只动这里一行。
FIGSIZE = {
    'bode':   (7.5, 6.6),    # 上下两联，要高
    'nyq':    (7.5, 6.0),    # Nyquist / 对比 / 候选叠图 / KK 重建
    'resid':  (7.5, 4.6),    # 拟合残差（单条谱）
    'kkres':  (7.5, 4.9),    # KK 残差
    'drt':    (7.5, 5.0),
    'feature': (7.5, 5.0),     # Rpol / Rct 特征对比
    'circuit': (10.0, 4.5),  # 电路图随层数长高，见 _circuit_height
}
KIND_FIG = {'bode': 'bode', 'compare': 'nyq', 'fit': 'nyq', 'candall': 'nyq',
            'kkrec': 'nyq', 'kkres': 'kkres', 'kk': 'kkres', 'resid': 'resid',
            'drt': 'drt', 'rpol': 'feature', 'rct': 'feature',
            'circuit': 'circuit'}

# 画幅覆盖（英寸），由 _make_plot 在 PLOT_LOCK 内设置、出图后复位。
# 用模块变量而不是参数：_fig 有 9 个调用点，逐处传 opts 只会把样式泄漏回
# 各个分支——那正是这次重构要消灭的东西。锁保证同一时刻只有一个出图在跑。
_FIGSIZE_OVERRIDE = [None]          # [w_in, h_in] 或 None


def _mm_opt(opts, key):
    """从 opts['style'] 取毫米值，转英寸；没设或 <=0 返回 None。"""
    try:
        v = float((opts.get('style') or {}).get(key) or 0)
    except (TypeError, ValueError):
        return None
    return v / 25.4 if v > 0 else None


def _nice_upper(v):
    """把坐标上限抬到一个整齐刻度（1/1.2/1.5/2/2.5/3/4/5/6/8 ×10^k）。"""
    if not np.isfinite(v) or v <= 0:
        return v
    e = math.floor(math.log10(v))
    for m in (1.0, 1.2, 1.5, 2.0, 2.5, 3.0, 4.0, 5.0, 6.0, 8.0, 10.0):
        if v <= m * 10**e:
            return m * 10**e
    return 10.0**(e + 1)


def _nyquist_limit(recs, ratio=3.0):
    """Nyquist 等比例轴上限；**只在真的出现离群长尾时**才返回数值。

    为什么需要：一条 OCV 阻塞谱的尾巴可以比半圆高一个数量级，autoscale
    会把所有半圆压成贴着横轴的一条线——图没画错，是坐标被一个点定了。

    判据（与 ElectrochemMaster 的 robust axis limit 同思路，阈值自定）：
    若 全谱最大坐标 > max(各谱最大值的中位数×ratio, 全体 p95×2.5)，
    认定存在离群尾，把上限收到核心尺度（中位数×1.15 与 p95×1.35 取大）；
    否则返回 None，保持 autoscale——正常谱不该被这条规则改坐标。

    有负的 Z' 时直接放弃（等比例轴从 0 起会把负区裁掉，那种谱留给 autoscale）。
    """
    vals, per_max = [], []
    for rec in recs:
        zr = np.asarray(rec.get('z_all') or rec.get('z') or [], float)
        zi = np.asarray(rec.get('zi_all') or rec.get('zi') or [], float)
        if not zr.size or not zi.size:
            continue
        if float(np.nanmin(zr)) < 0:
            return None
        v = np.concatenate([zr, -zi])
        v = v[np.isfinite(v) & (v >= 0)]
        if not v.size:
            continue
        vals.append(v)
        per_max.append(float(np.max(v)))
    if not vals:
        return None
    n = len(vals)
    if n < 2:
        # 单条谱的尾巴就是它自己的信息（阻塞尾/扩散尾要看形状），不裁。
        return None
    allv = np.concatenate(vals)
    abs_max = float(np.max(allv))
    # 核心尺度：≥3 条取各谱最大值的中位数（单条离群谱不会污染中位）；
    # 只有 2 条时取较小者——由「干净的那条」定义半圆尺度。
    core = float(np.median(per_max)) if n >= 3 else float(np.min(per_max))
    if not (core > 0):
        return None
    if abs_max <= core * 5.0:
        return None
    return _nice_upper(core * 1.6)


def _fig(kind, nrows=1, sharex=False, height=None):
    """按图种取画幅。height 覆盖高度（电路图按层数长高）。

    画幅覆盖的语义：给了宽就按原比例缩放高度（只填"单栏 89mm"不用算高）；
    宽高都给就照办。这样"换画幅"不会顺手把图的形状改了。
    """
    w, h = FIGSIZE[KIND_FIG.get(kind, 'nyq')]
    if height:
        h = height
    ov = _FIGSIZE_OVERRIDE[0]
    if ov:
        ow, oh = ov
        if ow:
            if not oh:
                h = h * (ow / w)      # 只给宽：等比缩放，不变形
            w = ow
        if oh:
            h = oh
    if nrows > 1:
        return plt.subplots(nrows, 1, figsize=(w, h), sharex=sharex)
    return plt.subplots(figsize=(w, h))


def _axes_rect(fig, ax, dpi, crop=True):
    """算出坐标框在**最终 PNG 像素**里的位置，给前端做"拖图例"用。

    难点：savefig 用了 bbox_inches='tight'，图片被裁过，坐标框不在固定位置。
    这里用 get_tightbbox 复现同一个裁剪框，再换算成像素。
    crop=False（指定了毫米画幅、不裁）时按整张画幅算，pad 也不加。
    返回 [x, y, w, h, iw, ih]，原点在图片左上角。
    """
    fig.canvas.draw()
    r = fig.canvas.get_renderer()
    bb = ax.get_window_extent(r)                   # 单位：像素 @ fig.dpi
    f = float(fig.dpi)
    if crop:
        tb = fig.get_tightbbox(r)                  # 单位：英寸
        pad = matplotlib.rcParams.get('savefig.pad_inches', 0.1)
    else:
        tb = Bbox([[0.0, 0.0], list(fig.get_size_inches())])
        pad = 0.0
    return [
        round(float((bb.x0 / f - tb.x0 + pad) * dpi), 1),
        round(float((tb.y1 + pad - bb.y1 / f) * dpi), 1),
        round(float(bb.width / f * dpi), 1),
        round(float(bb.height / f * dpi), 1),
        round(float((tb.width + 2 * pad) * dpi), 1),
        round(float((tb.height + 2 * pad) * dpi), 1),
    ]


def _legend_rect(fig, axes):
    """图例在**轴内归一坐标**里的矩形 [x0, y0, w, h]，给前端做"只从图例上开始拖"。

    为什么不复用 _axes_rect 的像素坐标：图例锚点是轴内归一坐标，拖拽时
    直接算 (指针 − 抓取偏移) 就是新锚点，少一次换算、也不受 tight 裁剪影响
    （bbox_inches='tight' 只平移裁切、不缩放，轴内坐标因此保持不变）。
    """
    for a in axes:
        leg = getattr(a, '_eis_legend', None)
        if leg is None:
            continue
        try:
            fig.canvas.draw()                      # 图例尺寸要 draw 后才定
            p = leg.get_window_extent().transformed(a.transAxes.inverted())
            return [round(float(p.x0), 4), round(float(p.y0), 4),
                    round(float(p.width), 4), round(float(p.height), 4)]
        except Exception:
            return None
    return None


def _shrink_legend(fig, axes):
    """图例比画幅还宽就按比例缩字号（缩到放得下为止）。

    单栏 89mm 放 6 条「谱名 + 模型名」的图例，原字号能宽到 3.9in（比画幅宽）。
    matplotlib 的 Legend 没有 set_fontsize，所以按新字号把图例**重建**一次，
    重建后再补上文字白描边。4.5pt 是兜底：那种情况本来就该用双栏 183mm，
    或者少画几条谱。
    """
    fig.canvas.draw()
    r = fig.canvas.get_renderer()
    w_fig = float(fig.get_size_inches()[0]) * 0.95
    for a in axes:
        leg = getattr(a, '_eis_legend', None)
        kw = getattr(leg, '_eis_kw', None)
        if leg is None or not kw:
            continue
        try:
            # 用户自己填了字号就按他填的来：自动缩字本来是给默认长图例兜底，
            # 不能把显式设的 14pt 又压回 7pt（表现成"字号控件没用"）。
            if not getattr(leg, '_eis_user_fs', False):
                # 约束是**坐标框宽度**，不是画幅宽度：图例画在坐标框里，坐标框
                # 左边还有刻度/轴标签占位，按画幅宽度算出来的图例照样会顶出右边界。
                w_f = min(w_fig, a.get_window_extent(r).width / float(fig.dpi))
                w = leg.get_window_extent(r).width / float(fig.dpi)
                fs = float(kw.get('fontsize') or 7)
                if w > w_f > 0:
                    new = max(4.5, fs * w_f / w)
                    if new < fs - 0.1:
                        outside = bool(getattr(leg, '_eis_outside', False))
                        leg.remove()
                        kw2 = dict(kw, fontsize=new)
                        leg = a.legend(**kw2)
                        leg._eis_outside = outside
                        leg.set_in_layout(outside)
                        halo = getattr(leg, '_eis_halo', 0) or 0
                        if halo:
                            import matplotlib.patheffects as pe
                            for t in leg.get_texts():
                                t.set_path_effects(
                                    [pe.withStroke(linewidth=halo,
                                                   foreground='white')])
                        a._eis_legend = leg
                        fig.canvas.draw()
            # 4.5pt 兜底还放不下（条目实在太多）：贴齐坐标框左上角，
            # 别让 'best' 把它甩到左边盖住 y 刻度。自动档才动，用户摆过的不碰。
            if getattr(a, '_eis_legend_auto', True):
                w2 = leg.get_window_extent(r).width / float(fig.dpi)
                if w2 > a.get_window_extent(r).width / float(fig.dpi):
                    leg.set_loc('upper left')
                    leg.set_bbox_to_anchor((0.0, 1.0), a.transAxes)
        except Exception:
            pass


def _shrink_title(fig, ax):
    """标题比画幅还宽就按比例缩字号。

    指定毫米画幅后不裁边（见 _finish 里的 crop），标题一旦超宽就是被切掉，
    不是被裁到画幅外——所以只能缩。89mm 单栏 + 长谱名/模型名最容易撞上。
    """
    t = ax.title
    if not t.get_text():
        return
    fig.canvas.draw()
    r = fig.canvas.get_renderer()
    w_t = t.get_window_extent(r).width / float(fig.dpi)     # 英寸
    w_f = float(fig.get_size_inches()[0]) * 0.98
    if w_t > w_f > 0:
        t.set_fontsize(max(5.5, float(t.get_fontsize()) * w_f / w_t))


def _finish(fig, axes, opts, title_ax=None, meta=None):
    """所有图共用的收尾：轴装饰 → 布局 → 标题 → 出图。

    以前这段在 15 个分支里各写一遍（ax.grid(alpha=.3) 8 处、tight_layout
    8 处、savefig 1 处），任何一处漏了就是"这张图跟别的不一样"。
    现在样式只在这里落地一次：刻度方向、四边框、次刻度、网格、标签留白
    全部由当前主题（figstyle.THEMES）决定，分支里不再出现样式代码。

    meta 不为 None 时，把坐标框像素位置写进 meta['rect']，前端据此把鼠标
    位置换算成轴内坐标（拖图例）。

    opts['fmt'] / opts['dpi'] 决定输出格式：预览用 png+主题 dpi，
    "存图"用 pdf/svg（矢量，投稿可直接放进 AI/Inkscape 改）或 png@300。
    """
    for a in axes:
        FS.decorate(a)
    fig.tight_layout()
    t = opts.get('title')
    if t:
        (title_ax or axes[0]).set_title(t)
    # 指定了毫米画幅就**不裁边**：bbox_inches='tight' 会把画幅改掉（设 89mm
    # 实际输出 91.8mm），投稿尺寸就对不上了。不裁时 tight_layout 已经排好版。
    crop = _FIGSIZE_OVERRIDE[0] is None
    try:
        _shrink_legend(fig, axes)
    except Exception:
        pass
    try:
        _shrink_title(fig, title_ax or axes[0])
    except Exception:
        pass                              # 缩不了就让它超，不影响出图
    if meta is not None:
        try:
            meta['rect'] = _axes_rect(fig, title_ax or axes[0], fig.dpi, crop)
        except Exception:                     # 取不到就退回"不可拖"，不影响出图
            meta['rect'] = None
        try:
            meta['legrect'] = _legend_rect(fig, axes)
        except Exception:
            meta['legrect'] = None
        # 当前图上真实画出来的图例条目：前端「逐条改名」直接照这个列表填，
        # 不用猜模型名，改完整条目就能把括号里的模型名删掉。
        try:
            meta['labels'] = [t.get_text() for a in axes
                              if getattr(a, '_eis_legend', None) is not None
                              for t in a._eis_legend.get_texts()]
        except Exception:
            meta['labels'] = None
    fmt = str(opts.get('fmt') or 'png').lower()
    if fmt not in ('png', 'pdf', 'svg', 'eps'):
        fmt = 'png'
    try:
        dpi = float(opts.get('dpi') or 0)
    except (TypeError, ValueError):
        dpi = 0.0
    # dpi 跟主题走（screen/origin 150、legacy 130）：预览要小、导出再抬高
    if dpi > 0:
        fig.set_dpi(dpi)
    buf = io.BytesIO()
    fig.savefig(buf, format=fmt, dpi=fig.dpi,
                bbox_inches='tight' if crop else None)
    plt.close(fig)
    return buf.getvalue()


def _model_z_on(rec, mname, f_all):
    """在给定频点上取某模型的 Z，返回复数数组（取不到返回 None）。

    两条路：
      1. mname 在 MODELS 里 → 用参数化 z 函数按频点重算（可覆盖被屏蔽的点）；
      2. 不在 MODELS 里（BAYES_V_K1_W 这类拟合期拼出来的名字）→ 参数不足以
         重建整条谱，改用拟合时落盘的 zfits 曲线；频点不一致时按 log f 插值，
         插值范围外给 NaN（调用方按有限值过滤，不会画出假数据）。
    之前 resid 只认第 1 条，贝叶斯结果因此直接出空图。
    """
    f_all = np.asarray(f_all, float)
    # n/a 族（T15–T18）的 param_names 不含运行时 detect_L 补上的 L，不能按
    # param_names 重算——会画出丢掉 L 的另一条曲线（与 _plot_data 同口径，
    # 直接落到下面用拟合时落盘的 zfits 曲线插值）。
    _na = str(mname).startswith(('T15_', 'T16_', 'T17_', 'T18_'))
    if mname in MODELS and not _na:
        row = next((q for q in (rec.get('fits') or [])
                    if q.get('model') == mname), None)
        pn = MODELS[mname].get('param_names') or []
        if row and row.get('params') and pn:
            try:
                pv = np.array([row['params'][k] for k in pn], float)
                return np.asarray(MODELS[mname]['z'](2*np.pi*f_all, pv),
                                  dtype=complex)
            except Exception:
                pass
    zf = (rec.get('zfits') or {}).get(mname)
    ff = np.asarray(rec.get('f') or [], float)
    if not zf or not ff.size:
        return None
    zf = np.asarray(zf[0], float) + 1j*np.asarray(zf[1], float)
    if zf.size != ff.size:
        return None
    if zf.size == f_all.size and np.allclose(ff, f_all):
        return zf
    _o = np.argsort(ff)
    lf, la = np.log10(ff[_o]), np.log10(f_all)
    lo, hi = float(lf.min()), float(lf.max())
    out = np.full(f_all.size, np.nan + 1j*np.nan)
    ok = (la >= lo) & (la <= hi)
    out[ok] = (np.interp(la[ok], lf, zf[_o].real)
               + 1j*np.interp(la[ok], lf, zf[_o].imag))
    return out


def _style_str(opts, key, dflt=''):
    """取字符串型样式项（颜色等）；空值返回 dflt。"""
    v = (opts.get('style') or {}).get(key)
    return str(v) if v not in (None, '', 'auto') else dflt


def _style(opts, key, dflt):
    """从 opts['style'] 取一个逐项样式；没有就返回该图种的默认值。"""
    v = (opts.get('style') or {}).get(key)
    try:
        return float(v) if v not in (None, '', 'auto') else dflt
    except (TypeError, ValueError):
        return dflt


def _legend_label(legend, key, default):
    """图例改名：完整键优先，其次用最长的前缀键（省得输入整个模型名）。

    「MoO3-OER-1.0V=新名」改该谱的数据+拟合两条；
    「MoO3-OER-1.0V 拟合=新名」命中该谱全部拟合条目，不必写出 (模型名)。
    """
    if not legend:
        return default
    if key in legend:
        return legend[key]
    hits = [k for k in legend if k and k in key]
    if hits:
        return legend[max(hits, key=len)]
    return default


def _data_arrays(rec):
    """实测点三列 (f, zre, zim)：优先全量 f_all/z_all/zi_all（含屏蔽点）。

    旧结果可能缺其中一列或三列长度不齐：只有三列齐、非空、等长才用全量；
    否则回落拟合输入的 f/z/zi 并按最短长度截齐，避免广播成错误点数或
    绘图 x/y 长度不一致直接 ValueError。
    """
    vals = [rec.get(k) for k in ('f_all', 'z_all', 'zi_all')]
    if all(v is not None for v in vals):
        try:
            arr = [np.asarray(v, dtype=float).ravel() for v in vals]
            if arr[0].size and arr[0].size == arr[1].size == arr[2].size:
                return arr
        except (TypeError, ValueError):
            pass
    try:
        arr = [np.asarray(v if v is not None else [], dtype=float).ravel()
               for v in (rec.get('f'), rec.get('z'), rec.get('zi'))]
    except (TypeError, ValueError):
        return (np.array([], dtype=float), np.array([], dtype=float),
                np.array([], dtype=float))
    n = min(a.size for a in arr)
    return arr[0][:n], arr[1][:n], arr[2][:n]


def _z_pair(pair):
    """(re_list, im_list) → (re ndarray, im ndarray)；成对、非空、等长才有效。"""
    if not isinstance(pair, (list, tuple)) or len(pair) != 2:
        return None
    try:
        a = np.asarray(pair[0], dtype=float).ravel()
        b = np.asarray(pair[1], dtype=float).ravel()
    except (TypeError, ValueError):
        return None
    if not a.size or a.size != b.size:
        return None
    return a, b


def _plot_data(ax, rec, label, opts, phase=False, magnitude=False,
               idx=0, ls_key='ls_ny'):
    """按开关叠加实测点与拟合曲线；逐条样式优先，未设时自动区分。"""
    st = _series_style(rec, opts, idx, ls_key=ls_key)
    if st is None:
        return
    legend = opts.get('legend', {})
    base = _legend_label(legend, label, label)
    # 数据点用全量数组（含被屏蔽的点）：屏蔽点画空心圈留在原位。
    # 三列必须成对等长才用全量，否则按 _data_arrays 的回落/截齐。
    f, _zre, _zim = _data_arrays(rec)
    z = _zre + 1j * _zim
    pcolor, lcolor = st['point'], st['line']
    # 只有一条谱时，"第 0 条/第 1 条谱"这种区分没意义，改成"实测 vs 拟合"
    # 分色——否则换配色在单谱图上一点反应都没有（点和线都是 palette[0]）。
    # 但用户逐条指定过颜色时以他为准，不能被这套默认盖掉。
    if opts.get('_dual') and not st.get('explicit'):
        pcolor = _style_str(opts, 'c_data') or pcolor
        lcolor = _style_str(opts, 'c_fit') or FS.series_color(1)
    ls, marker = st['ls'], st['marker']
    # 逐条样式 > 全局样式面板 > 本图种默认
    ms_pt = st.get('ms') or _style(opts, 'ms', 4.0 if (phase or magnitude) else 3.5)
    lw_ln = st.get('lw') or _style(opts, 'lw', 2.0)
    if opts['show_data'] and marker != 'none':
        if phase:
            y, x = np.degrees(np.arctan2(z.imag, z.real)), f
        elif magnitude:
            y, x = np.abs(z), f
        else:
            y, x = -z.imag, z.real
        # 单谱图只有一条谱，标签再带文件名就是废话（"2EMC1-1_0005mA 数据"），
        # 而且两列图例会宽到压出坐标框。这里只留"实测 / 拟合 · 模型"。
        lab = ('实测' if opts.get('_dual')
               else _legend_label(legend, label+' 数据', base+' 数据'))
        # 坏点下标存在**谱**上（STATE['spectra'][id]['mask']），result 里只有
        # nmask 计数。以前这里读 rec['mask']（result），永远为空——
        # 于是"重拟合剔除坏点"在图上完全看不出来，坏点还是实心点。
        # 按 id 回谱里取真正的下标，才画得出空心灰圈。
        sid = rec.get('id')
        with LOCK:
            spec = STATE['spectra'].get(sid) if sid else None
            raw_mask = list((spec or {}).get('mask') or [])
        try:
            mk = np.asarray(raw_mask or (rec.get('mask') or []),
                            dtype=int).ravel()
            # 负下标/越界下标一律忽略：以前只滤 < len(x)，-1 会把末点误标成
            # 坏点（bad[-1]=True），坏点与正常点一起画错。
            mk = mk[(mk >= 0) & (mk < x.size)]
        except (TypeError, ValueError):
            mk = np.array([], dtype=int)
        if mk.size:
            # 屏蔽点画成空心灰圈（不进拟合，但留在图上供人工检查）
            bad = np.zeros(x.size, bool)
            bad[mk] = True
            ax.plot(x[~bad], y[~bad], marker=marker, ms=ms_pt,
                    lw=0, color=pcolor, label=lab)
            ax.plot(x[bad], y[bad], marker=marker, ms=ms_pt + 1.0, lw=0,
                    markerfacecolor='none', markeredgecolor='#999999',
                    markeredgewidth=1.2, linestyle='none')
        else:
            ax.plot(x, y, marker=marker, ms=ms_pt,
                    lw=0, color=pcolor, label=lab)
    if opts['show_fit']:
        # 出图模型优先级：全局统一（opts.model）> 逐条样式（st.model）> 自动
        picked = _effective_model(opts, st)
        # picked 不在该谱候选里时回落；不可采纳的谱改画 winner
        mname = _fit_model(rec, picked)
        if picked and picked not in ('auto', mname) \
                and not (rec.get('zfits') and picked in rec['zfits']):
            picked = mname  # 统一模型对该谱无曲线：回落，标注实际模型
        zfr, zfi = [], []
        # 拟合曲线按屏蔽后频点计算（rec['f'] 是升序屏蔽后频点）；数据点用全量
        # 数组。两套 x 必须各自等长配对：以前 xf 固定取全量 f，旧结果没有
        # zfits_plot/fplot 时 zfit(M 点) 配 f(N 点) 直接 ValueError。
        f_fit = np.asarray(rec.get('f') or [], dtype=float).ravel()
        xf = np.asarray(f, dtype=float)
        _p = _z_pair((rec.get('zfit'), rec.get('zifit')))
        if _p is not None and f_fit.size and _p[0].size == f_fit.size:
            zfr, zfi, xf = _p[0], _p[1], f_fit
        elif _p is not None and _p[0].size == xf.size:
            zfr, zfi = _p
        _zf = rec.get('zfits')
        _p = _z_pair(_zf.get(mname)) if (mname and isinstance(_zf, dict)) else None
        if _p is not None:
            if f_fit.size and _p[0].size == f_fit.size:
                zfr, zfi, xf = _p[0], _p[1], f_fit
            elif _p[0].size == xf.size:
                zfr, zfi = _p
        # 后验曲线有独立的密频率网格：只有 fplot 与曲线等长才改用它。
        # 旧结果缺 fplot 或长度不符时保持上面的逐点曲线，不能把 N 点 f
        # 硬配给 1200 点密网格（x/y 长度不等 → 整张图 500）。
        _zp = rec.get('zfits_plot')
        _p = _z_pair(_zp.get(mname)) if (mname and isinstance(_zp, dict)) else None
        if _p is not None:
            fp = np.asarray(rec.get('fplot') or [], dtype=float).ravel()
            if fp.size == _p[0].size:
                zfr, zfi, xf = _p[0], _p[1], fp
            # 旧结果只存了 400 点密网格：低频弧尾单段仍有上百 Ω，图上看得
            # 出折角。这里按已拟合参数在 1200 点重算，只影响线的顺滑度，
            # 不重拟合、不改任何指标；参数缺失时静默退回原曲线。
            #
            # 但 n/a 族（T15–T17）的 param_names 不含 L/include_L，而实际
            # 拟合带了 L（detect_L）——按 param_names 重算会丢掉 L，画出
            # **另一条曲线**，和候选页直接读 zfits_plot 的结果对不上。
            # 这类模型一律不重算，直接用已存的密网格。
            _na = str(mname).startswith(('T15_', 'T16_', 'T17_', 'T18_'))
            if not _na and len(zfr) < 800 and mname in MODELS:
                row = next((q for q in (rec.get('fits') or [])
                            if q.get('model') == mname), None)
                if row and row.get('params'):
                    try:
                        pn = MODELS[mname].get('param_names') or []
                        pv = np.array([row['params'][k] for k in pn], float)
                        fa = np.asarray(rec.get('f_all') or rec.get('f') or [], float)
                        fd = np.logspace(np.log10(fa.min()), np.log10(fa.max()),
                                         1200)
                        zm = MODELS[mname]['z'](2*np.pi*fd, pv)
                        zfr, zfi = zm.real.tolist(), zm.imag.tolist()
                        xf = fd
                    except Exception:
                        pass
        if len(zfr):
            zf = (np.asarray(zfr, dtype=float)
                  + 1j*np.asarray(zfi, dtype=float))
            if phase:
                y, x = np.degrees(np.arctan2(zf.imag, zf.real)), xf
            elif magnitude:
                y, x = np.abs(zf), xf
            else:
                y, x = -zf.imag, zf.real
            full = label+f" 拟合({mname})"
            lab = (f"拟合 · {mname}" if opts.get('_dual')
                   else _legend_label(legend, full, base+f" 拟合({mname})"))
            ax.plot(x, y, linestyle=ls, lw=lw_ln, color=lcolor, label=lab)
        else:
            ax.plot([], [], linestyle=ls, lw=1.5, color=lcolor,
                    label=_legend_label(legend, label+' 无采纳拟合',
                                        base+' 无采纳拟合'))


def _make_plot(kind, ids, opts=None, meta=None):
    """出图入口：定主题 → 加锁 → 交给 _draw。

    主题只在这一层定（opts['theme']，默认 screen）。_draw 里一个样式参数都不写，
    全部走 figstyle：换主题 = 换一个字符串，不用碰任何画图分支。

    meta：传一个 dict 进来，出图后会被填上 {'rect': [x,y,w,h,iw,ih]}，
    供前端把鼠标位置换算成轴内坐标（拖图例）。
    """
    opts = _default_opts(opts)
    theme = str(opts.get('theme') or 'screen')
    with PLOT_LOCK, FS.apply_theme(theme, opts.get('palette')):
        # 主题只是"一组默认值"，用户在样式面板里逐项改过就以他的为准
        FS.override(**FS.parse_style(opts.get('style')))
        ow, oh = _mm_opt(opts, 'wmm'), _mm_opt(opts, 'hmm')
        _FIGSIZE_OVERRIDE[0] = (ow, oh) if (ow or oh) else None
        try:
            return _draw(kind, ids, opts, meta)
        finally:
            _FIGSIZE_OVERRIDE[0] = None      # 不留到下一次出图


def _default_opts(opts=None):
    """补齐出图参数默认值。原来这段 dict 写在 _make_plot 里，
    调用方要自己拼一份完整的 opts 才能指定主题，容易漏字段。"""
    base = dict(show_data=True, show_fit=True, order='1',
                linecolor='auto', linestyle='auto', pointcolor='auto',
                marker='auto', model='auto', xaxis='auto', models='',
                resms='', styles={}, legendx=1.0, legendy=1.0, title='',
                legend={}, theme='screen', palette='okabe_ito', style={},
                sourceid='', colorder=[], fmt='png', dpi=0)
    if opts:
        base.update(opts)
    return base


def _source_rec(recs, opts):
    """单谱图（电路图/残差图）跟随前端「数据」下拉，别固定画第一条勾选谱。"""
    cid = str(opts.get('sourceid') or '').strip()
    if cid:
        r = _result(cid)
        if r is not None:
            return r
    return recs[0] if recs else None


def _draw(kind, ids, opts, meta=None):
    """按勾选谱出图：compare/bode 同图叠数据与拟合；drt/rpol/rct 为特征图。

    这里只负责"画什么"——数据、坐标、标注。所有"长什么样"（刻度方向、
    四边框、次刻度、网格、图例底色、画幅、导出）在 _fig/_finish/figstyle 里，
    分支内不出现任何样式字面量。
    """
    recs = [r for sid in ids if (r := _result(sid)) is not None]
    if not recs and kind not in ('kkres', 'kkrec', 'kk'):
        # KK 三种 kind 走谱记录（模型无关检验，不要求先拟合）；其余依赖拟合结果
        return None
    # 点/线默认同色：每条谱由配色板分一个颜色，实测点与拟合线都用这个颜色。
    # 以前单谱走 _dual（实测蓝点 + 拟合橙线），但这会让"一条谱一个颜色"的
    # 视觉约定失效，切换谱时颜色跳来跳去。用户要求点线同色，故不再置 _dual。
    title_ax = None
    if kind == 'bode':
        fig, (axm, axp) = _fig('bode', nrows=2, sharex=True)
        title_ax = axm
        for i, rec in enumerate(recs):
            label = Path(rec['name']).stem
            _plot_data(axm, rec, label, opts,
                       magnitude=True, idx=i, ls_key='ls_ny')
            _plot_data(axp, rec, label, opts,
                       phase=True, idx=i, ls_key='ls_ny')
        for ax in (axm, axp):
            ax.set_xscale('log')
        axm.set_yscale('log')
        axm.set_ylabel('|Z| (Ω)'); axp.set_ylabel('相位 (°)')
        axp.set_xlabel('f (Hz)')
        axm.set_title('Bode：|Z| 与相位（数据点 + 拟合）')
        _legend(axm, opts, ncol=2)
    elif kind in ('compare', 'fit'):
        # Nyquist 已合并：'fit' 只是旧入口的别名，和 'compare' 出完全一样的图。
        # 单条谱 = 只画那一条；多条谱 = 全部叠在一张图上。
        fig, ax = _fig(kind)
        use = recs
        for i, rec in enumerate(use):
            label = Path(rec['name']).stem
            _plot_data(ax, rec, label, opts, idx=i)
        ax.set_xlabel("Z' (Ω)"); ax.set_ylabel("-Z'' (Ω)")
        if len(use) == 1:
            st0 = _series_style(use[0], opts, 0) or {}
            title_model = _fit_model(use[0], _effective_model(opts, st0))
            ax.set_title(f"Nyquist Plot — {Path(use[0]['name']).stem}"
                         f" — {title_model}")
        else:
            gm = str(opts.get('model') or '')
            if gm and gm != 'auto' and not any(
                    rec.get('zfits') and gm in rec['zfits'] for rec in recs):
                gm = ''  # 没有任何谱有该模型曲线：视同未选，标题回落
            ax.set_title('Nyquist Plot — 多条谱对比（数据点 + 采纳拟合）'
                         if gm in ('', 'auto')
                         else f"Nyquist Plot — 多条谱对比（统一模型：{gm}）")
        # 离群尾把半圆压平时才收坐标；正常谱保持 autoscale。
        # 「出图样式」里 nyqclip=0 可关掉这条规则。
        if str(opts.get('nyqclip', '1')).lower() not in ('0', 'false', 'no', 'off'):
            _lim = _nyquist_limit(use)
            if _lim:
                ax.set_xlim(0.0, _lim)
                ax.set_ylim(0.0, _lim)
        _legend(ax, opts, ncol=2)
    elif kind == 'candall':
        # 候选叠图（05 候选模型页）：一条谱的实测点 + 全部候选拟合曲线。
        # 目的不是「看谁贴得好」——残差小的往往是把低频尾巴用贴界的假电容
        # 补出来的；把它们画在一起，那条在窗口外才有峰的曲线就藏不住了。
        rec = recs[0]
        fig, ax = _fig('candall')
        o2 = dict(opts)
        o2['show_fit'] = False
        _plot_data(ax, rec, Path(rec['name']).stem, o2, idx=0)
        zf_all = rec.get('zfits_plot') or rec.get('zfits') or {}
        rows = {r.get('model'): r for r in (rec.get('fits') or [])}
        order = [r.get('model') for r in (rec.get('ranking') or [])
                 if r.get('model') in zf_all]
        order += [m for m in zf_all if m not in order]
        picked = [x for x in str(opts.get('models') or '').split('|') if x]
        if picked:
            order = [m for m in picked if m in zf_all] or order
        for j, m in enumerate(order):
            pair = _z_pair(zf_all.get(m))
            if pair is None:
                continue
            zz = pair[0] + 1j * pair[1]
            rw = (rows.get(m) or {}).get('rwp_w')
            lab = m + (f'  {rw}%' if rw is not None else '')
            ax.plot(zz.real, -zz.imag, '-', lw=1.5,
                    color=FS.series_color(j), label=lab, zorder=2)
        ax.set_xlabel("Z' (Ω)"); ax.set_ylabel("-Z'' (Ω)")
        ax.set_title(f"Nyquist — {Path(rec['name']).stem} — "
                     + ('指定候选' if picked else '全部候选')
                     + f"（{len(order)} 条）")
        if str(opts.get('nyqclip', '1')).lower() not in ('0', 'false', 'no', 'off'):
            _lim = _nyquist_limit([rec])
            if _lim:
                ax.set_xlim(0.0, _lim)
                ax.set_ylim(0.0, _lim)
        # 图例固定放左上：弧顶在右上，数据点全在弧上，左上这块是空的；
        # 用默认的 _legend（居中偏上）会压在弧顶的数据点上。
        _legend(ax, opts, loc='upper left', ncol=1,
                borderaxespad=.4)
    elif kind in ('kkres', 'kkrec', 'kk'):
        # Lin-KK 出图拆成两张独立单图，出图方式与 03 的拟合图一致
        # （单张 7.5 in 宽、同一套配色/字号/网格，点开可放大）：
        #   kkres = Re / Im 逐点相对残差 vs 频率（诊断标准）
        #   kkrec = Nyquist 测量 vs KK 重建（直观核对）
        # 数据来自谱本身（模型无关），不要求先有拟合结果。
        # 'kk' 保留为 kkres 的旧别名，老页面/旧书签仍能出图。
        #
        # 残差本身是复数：KK 的拟合误差 err=(Z−Z_KK)/|Z|，实部/虚部各自
        # 反映「阻性 / 容性」哪一侧不自洽，只画模 |err| 会把方向信息压掉。
        # 图例一律放到坐标轴外面（下方），不压在数据点上。
        sid_kk = ids[0] if ids else ''
        with LOCK:
            rec = STATE['spectra'].get(sid_kk) if sid_kk else None
        if rec is None:
            return None
        try:
            kk = _kk_analyze(rec)
        except Exception as e:
            raise ValueError(f'Lin-KK 检验失败：{e}') from None
        stem = Path(rec['name']).stem
        mu_txt = 'n/a' if kk['mu'] is None else f"{kk['mu']:.3f}"
        mask = set(kk['mask']); sug = set(kk['suggested'])
        if kind == 'kkrec':
            # Nyquist：测量点 + KK 重建曲线（与拟合图的 Nyquist 同观感）
            z = np.asarray(rec['zre'], float) + 1j*np.asarray(rec['zim'], float)
            zk = (np.asarray(kk['zkk_re'], float)
                  + 1j*np.asarray(kk['zkk_im'], float))
            fig, ax = _fig('kkrec')
            title_ax = ax
            p1, = ax.plot(z.real, -z.imag, 'o', ms=5.0,
                          color=FS.series_color(0), label='测量')
            p2, = ax.plot(zk.real, -zk.imag, '-', lw=1.8,
                          color=FS.series_color(1),
                          label=f"KK 重建（M={kk['M']} RC 串）")
            # 残差图会标红圈（建议）/灰叉（已屏蔽），重建图以前什么都不标——
            # 用户根本看不出哪些点被剔了。补上同一套标记。
            hid = sorted(i for i in mask if 0 <= i < len(z))
            if hid:
                idx = np.asarray(hid, int)
                p3, = ax.plot(z.real[idx], -z.imag[idx], 'o', ms=8.0,
                              mfc='none', mec='#888888', mew=1.3,
                              ls='none', label=f'已屏蔽 {len(idx)} 点')
            hot = sorted(i for i in sug
                         if i not in mask and 0 <= i < len(z))
            if hot:
                idx = np.asarray(hot, int)
                p4, = ax.plot(z.real[idx], -z.imag[idx], 'o', ms=8.5,
                              mfc='none', mec='#d62728', mew=1.5,
                              ls='none', label=f'建议屏蔽 {len(idx)} 点')
            ax.set_xlabel("Z' (Ω)"); ax.set_ylabel("-Z'' (Ω)")
            ax.set_title(f"{stem} — KK 重建 vs 测量"
                         f"（M={kk['M']}, μ={mu_txt}）")
            # 不强制 equal aspect：与 03 的拟合图一致，按画幅给比例，
            # 否则窄频段数据会把 x 轴撑到几千 Ω、图上一大片空白
            # 图例放坐标轴外（下方），不压数据点；新增的屏蔽/建议标记也要列出来
            handles = [p1, p2]
            if hid:
                handles.append(p3)
            if hot:
                handles.append(p4)
            _legend(ax, opts, handles=handles, loc='upper center',
                    bbox_to_anchor=(0.5, -0.13), ncol=2,
                    frameon=False, borderaxespad=0, handletextpad=0.5,
                    columnspacing=1.6)
        else:
            # 残差：Re / Im 各一条相对残差
            f = np.asarray(kk['f'], float)
            rre = np.asarray(kk['res_re'], float) * 100.0
            rim = np.asarray(kk['res_im'], float) * 100.0
            thr = kk['threshold'] * 100.0
            fig, ax = _fig('kkres')
            title_ax = ax
            keep = [i for i in range(f.size) if i not in mask]
            # 纵轴自适应：KK 阈值是 5×median，常常到 ±10%，而残差只有 ±3%，
            # 为了那条线把半张图留白不值得。数据量级定框；阈值线放得下就一起
            # 给出来，放不下就不为它撑高，改在图例里注明超出显示范围。
            _lim, _thr_in = _resid_ylim(np.concatenate([rre, rim]), thr,
                                        floor=1.0)
            l_re, = ax.semilogx(f[keep], rre[keep], '-o', ms=4.2, lw=1.0,
                                color='#1f77b4', label='Re 相对残差', zorder=3)
            l_im, = ax.semilogx(f[keep], rim[keep], '-s', ms=4.0, lw=1.0,
                                color='#ff7f0e', label='Im 相对残差', zorder=3)
            l_th = ax.axhline(thr, color='#d62728', ls='--', lw=1.1,
                              label=(f'阈值 ±{thr:.1f}%' if _thr_in else
                                     f'阈值 ±{thr:.1f}%（超出显示范围）'))
            ax.axhline(-thr, color='#d62728', ls='--', lw=1.1)
            handles = [l_re, l_im, l_th]
            hot = [i for i in keep if i in sug]
            if hot:
                ax.semilogx(f[hot], rre[hot], 'o', ms=8.5, mfc='none',
                            mec='#d62728', mew=1.5, zorder=4)
                ax.semilogx(f[hot], rim[hot], 'o', ms=8.5, mfc='none',
                            mec='#d62728', mew=1.5, zorder=4)
                handles.append(Line2D([], [], marker='o', ls='none', ms=8.5,
                                      mfc='none', mec='#d62728', mew=1.5,
                                      label=f'建议屏蔽 {len(hot)} 点'))
            hidden = [i for i in sorted(mask) if 0 <= i < f.size]
            if hidden:
                ax.semilogx(f[hidden], rre[hidden], 'x', ms=6,
                            color='#999999', zorder=2)
                ax.semilogx(f[hidden], rim[hidden], 'x', ms=6,
                            color='#999999', zorder=2)
                handles.append(Line2D([], [], marker='x', ls='none', ms=6,
                                      color='#999999',
                                      label=f'已屏蔽 {len(hidden)} 点'))
            ax.set_xscale('log')
            ax.set_xlabel('f (Hz)')
            ax.set_ylabel('相对残差 (%)')
            ax.set_ylim(-_lim, _lim)
            ax.set_title(f"{stem} — KK 残差（M={kk['M']}, μ={mu_txt}）")
            _legend(ax, opts, handles=handles, loc='upper center',
                    bbox_to_anchor=(0.5, -0.16), ncol=5,
                    frameon=False, borderaxespad=0, handletextpad=0.5,
                    columnspacing=1.6)
    elif kind == 'resid':
        # 拟合残差图：采纳模型在**全量**频点上重算（含被屏蔽点，空心标记），
        # Re / Im 相对残差各一条。看模型在哪段频段结构性偏差，Nyquist 图
        # 压得好不代表残差是白的。
        rec = _source_rec(recs, opts)
        if rec is None:
            return None
        # 残差图也必须跟「逐条样式 → 模型」和「统一模型」走：之前这里写死
        # `_effective_model(opts, {})`，把逐条样式丢掉了，右侧选了 V-K1-ZARC-W-L
        # 图上却仍画采纳模型的残差。
        st0 = _series_style(rec, opts, 0) or {}
        mname = _fit_model(rec, _effective_model(opts, st0))
        f_all, zre_all, zim_all = _data_arrays(rec)
        if not f_all.size or not mname:
            return None
        z_all = zre_all + 1j*zim_all
        zm_all = _model_z_on(rec, mname, f_all)
        if zm_all is None:
            return None
        with np.errstate(divide='ignore', invalid='ignore'):
            err = (z_all - zm_all) / np.abs(zm_all)
        ok = np.isfinite(err.real) & np.isfinite(err.imag)
        sid_r = rec.get('id')
        with LOCK:
            _sp_r = STATE['spectra'].get(sid_r) if sid_r else None
            _raw_m = list((_sp_r or {}).get('mask') or [])
        mask = set()
        for _mi in _raw_m:
            try:
                mask.add(int(_mi))
            except (TypeError, ValueError):
                continue
        keep = [i for i in range(f_all.size) if i not in mask and ok[i]]
        # 负下标/越界下标不能参与：老写法 hidden 只判 i < ok.size，-1 会被
        # 当成末点画成「已屏蔽」。
        hidden = [i for i in sorted(mask) if 0 <= i < ok.size and ok[i]]
        if not keep:
            return None
        fig, ax = _fig('resid')
        title_ax = ax
        # 纵轴按残差量级自适应：原来写死 ±40%，残差都在 ±5% 时整张图一大半
        # 是空的。±5% 判据线放得下就一起收进来，放不下就不为它留白。
        _lim, _ref_in = _resid_ylim(
            np.concatenate([err[keep].real*100, err[keep].imag*100]),
            5.0, floor=2.0)
        # 残差图是单条谱，跟着「逐条样式」里的点大小/线宽走（颜色仍按 Re/Im
        # 区分）。这里只有散点没有连线，所以线宽落在点描边上；描边封顶 2pt，
        # 否则线宽调到 4 以上时标记会糊成一团色块。
        _st = st0
        _ms = _st.get('ms') or 3.0
        # 残差点太多、太密时会糊成一片：单独给一个残差图点大小（03 页输入），
        # 不给就比 Nyquist 图的默认点小一档。
        try:
            _resms = float(opts.get('resms') or 0)
            if _resms > 0:
                _ms = _resms
        except (TypeError, ValueError):
            pass
        _lw = min(_st.get('lw') or 1.0, 2.0)
        ax.axhline(0, color='#666666', lw=1.0)
        for pm in (5, -5):
            ax.axhline(pm, color='#d62728', ls='--', lw=0.9, alpha=.7,
                       label=('±5% 判据' if (pm > 0 and _ref_in) else None))
        ax.semilogx(f_all[keep], err[keep].real*100, 'o',
                    ms=_ms, mew=_lw,
                    color='#1f77b4', label="Re 相对残差")
        ax.semilogx(f_all[keep], err[keep].imag*100, 's',
                    ms=_ms, mew=_lw,
                    color='#ff7f0e', label="Im 相对残差")
        if hidden:
            ax.semilogx(f_all[hidden], err[hidden].real*100, 'o', ms=_ms + 1.5,
                        mfc='none', mec='#999999', mew=max(_lw, 1.2),
                        label=f'已屏蔽 {len(hidden)} 点')
        ax.set_xscale('log')
        ax.set_xlabel('f (Hz)'); ax.set_ylabel('相对残差 (%)')
        ax.set_ylim(-_lim, _lim)
        ax.set_title(f"{Path(rec['name']).stem} — 残差（{mname}）")
        _legend(ax, opts, ncol=3)
    elif kind == 'drt':
        fig, ax = _fig('drt')
        _ord = str(opts.get('order') or '1').strip().lower()
        if _ord == 'both':
            orders = [1, 2]
        else:
            try:
                _o = int(float(_ord))
            except (TypeError, ValueError):
                _o = 1
            orders = [_o if _o in (1, 2) else 1]

        # DRTtools 同款 Gaussian-RBF DRT（复数联合、精确导数惩罚）
        gk = dict(mode=str(opts.get('drtgrid', 'pyDRTtools')),
                  lambda_method=str(opts.get('drtlmode', 'cv1se')).lower(),
                  lam=float(opts.get('drtlambda', 1e-3)),
                  shape_coeff=float(opts.get('drtshape', 0.5)),
                  include_L=bool(opts.get('drtL', False)),
                  fast_dec=float(opts.get('drtfastdec', 2)),
                  slow_dec=float(opts.get('drtslowdec', 1)),
                  cv_k=int(opts.get('drtcvk', 3)),
                  cv_robust=bool(opts.get('drtcvrobust', False)),
                  basis=('pwl' if str(opts.get('drtmodel', 'gauss')).lower()
                         in ('pwl', 'piecewise', 'piecewise_linear')
                         else 'gaussian'))
        # 与 drtpeaks/drtpersist/export 同一口径：λ/shape/dec/折数夹到安全区间
        gk = _drt_sanitize(gk)
        # 所有谱共用一个 log τ 显示网格（pyDRTtools 两端多留 0.5 dec）
        pad = 0.5*np.log(10) if gk['mode'] == 'pyDRTtools' else 0.0
        lo = min(np.log(1.0/np.max(np.asarray(r['f'], float))) - pad
                 for r in recs)
        hi = max(np.log(1.0/np.min(np.asarray(r['f'], float))) + pad
                 for r in recs)
        grid_lg = np.linspace(lo, hi, 600)
        grid_tau = np.exp(grid_lg)
        # 数据频窗边界：τ=1/f 端点；默认只画窗内，取消勾选才显示窗外淡橙区
        win_lo = min(1.0/np.max(np.asarray(r['f'], float)) for r in recs)
        win_hi = max(1.0/np.min(np.asarray(r['f'], float)) for r in recs)
        no_clip = bool(opts.get('drtnoclip', True))
        if no_clip:
            m = (grid_tau >= win_lo) & (grid_tau <= win_hi)
            grid_lg, grid_tau = grid_lg[m], grid_tau[m]
        else:
            ax.axvspan(np.exp(lo), win_lo, color='#FAC775', alpha=.13, lw=0)
            ax.axvspan(win_hi, np.exp(hi), color='#FAC775', alpha=.13, lw=0)
            for tv in (win_lo, win_hi):
                ax.axvline(tv, color='#BA7517', ls=':', lw=0.9, alpha=.8)
        chosen_lams = []
        for i, rec in enumerate(recs):
            st = _series_style(rec, opts, i, ls_key='ls_drt')
            if st is None:
                continue
            f = np.array(rec['f'])
            z = np.array(rec['z'])+1j*np.array(rec['zi'])
            stem = Path(rec['name']).stem
            stem = _legend_label(opts.get('legend', {}), stem, stem)
            try:
                for od in orders:
                    res = _drt_gauss_curve(f, z, order=od, **gk)
                    chosen_lams.append(res['lambda_'])
                    # 每条谱的中心 τ 网格可能不同，插值到公共显示网格
                    g = np.interp(grid_lg, np.log(res['tau']), res['gamma'])
                    if opts.get('drtsmooth'):
                        # 压掉 RBF 逐频点带来的 <1% 起伏；只在显示层做，
                        # 峰表 / 导出仍是原始 gamma，避免改峰位和 Rp。
                        from scipy.signal import savgol_filter
                        win = min(31, (len(g) // 2) * 2 - 1)
                        if win >= 5:
                            g = savgol_filter(g, win, 3)
                    ls = st['ls'] if (len(orders) == 1 or od == 1) else _alt_ls(st['ls'])
                    tag = f"{od}阶" if len(orders) > 1 else ''
                    ax.semilogx(grid_tau, g, linestyle=ls, marker='',
                                color=st['line'], lw=(st.get('lw') or 1.8),
                                label=f"{stem} {tag}".strip())
            except Exception as e:
                ax.plot([], [], linestyle=st['ls'], color=st['line'],
                        label=f"{stem} 计算失败({type(e).__name__})")
        # 积分是 ∫γ dlnτ = Rp，dlnτ 无量纲，故 γ(lnτ) 量纲为 Ω；
        # Ω/s 对应的是 γ(τ)=γ(lnτ)/τ，别混用。
        ax.set_ylabel('γ(lnτ) (Ω)')
        lm = gk['lambda_method']
        if lm == 'manual' or not chosen_lams:
            lt = f"手动 λ={gk['lam']:g}"
        elif lm.startswith('cv'):
            lt = f"CV1SE λ={float(np.median(chosen_lams)):.2g}"
        else:
            lt = f"GCV λ={float(np.median(chosen_lams)):.2g}"
        otxt = '1+2阶' if len(orders) > 1 else f'{orders[0]}阶'
        if opts.get('drtsmooth'):
            otxt += ' · 平滑显示'
        btxt = 'PWL' if gk['basis'] == 'pwl' else 'Gaussian'
        ax.set_title(f"DRTtools DRT · {btxt} · {lt} · {otxt}")
        ax.set_xlabel('τ (s)')
        _legend(ax, opts, ncol=2)
    elif kind in ('rpol', 'rct'):
        fig, ax = _fig('feature')
        rows = []
        # 横轴优先用电流：一批「2EMC1-1_0050mA」这种文件名只有电流、没有电位，
        # 以前只能退化成导入序号（图上 1..9 的那个 bug）。
        want = str(opts.get('xaxis') or 'auto')
        cur_list = [rec.get('current_mA')
                    if rec.get('current_mA') is not None
                    else _infer_current(rec['name']) for rec in recs]
        pot_list = [rec.get('potential_V') for rec in recs]
        has_cur = all(v is not None and np.isfinite(v) for v in cur_list)
        has_pot = all(v is not None and np.isfinite(v) for v in pot_list)
        if want == 'current' or (want == 'auto' and has_cur and not has_pot):
            xmode = 'current'
        elif want == 'potential' or (want == 'auto' and has_pot):
            xmode = 'potential'
        elif want == 'index':
            xmode = 'index'
        else:
            xmode = 'potential'
        for i, rec in enumerate(recs):
            cond_inf, _ = _infer_cond_pot(rec['name'])
            cond = rec.get('condition') or cond_inf
            if xmode == 'current':
                cv = rec.get('current_mA')
                xval = (float(cv) if cv is not None
                        else float(_infer_current(rec['name'])))
                if not np.isfinite(xval):
                    xval = i + 1
            elif xmode == 'potential':
                xval = (float(rec['potential_V'])
                        if rec.get('potential_V') is not None
                        and np.isfinite(rec['potential_V']) else i + 1)
            else:
                xval = i + 1
            yval = _rct_of(rec) if kind == 'rct' else _rpol_01hz(rec)
            if kind == 'rct' and not (np.isfinite(yval) and yval > 0):
                continue
            rows.append((cond, float(xval), yval,
                         Path(rec['name']).stem, i))
        if not rows:
            if kind == 'rct':
                raise ValueError('所选谱没有可用的 Rct：需要已有采纳模型，'
                                 '且其参数包含 Rct 或 R1')
            return None
        legend = opts.get('legend', {})
        for cond in dict.fromkeys(r[0] for r in rows):
            sub = sorted([r for r in rows if r[0] == cond], key=lambda x: x[1])
            idx0 = sub[0][4]
            st = _series_style(recs[idx0], opts, idx0, ls_key='ls_drt')
            if st is None:
                continue
            v = [r[1] for r in sub]; iv = [r[2] for r in sub]
            lab = legend.get(cond, cond)
            mk = '' if st['marker'] == 'none' else st['marker']
            ax.plot(v, iv, linestyle=st['ls'], marker=mk,
                    color=st['line'], markerfacecolor=st['point'],
                    markeredgecolor=st['point'],
                    lw=(st.get('lw') or 1.5), ms=(st.get('ms') or 6),
                    label=lab)
        xlabel = {'current': '电流 (mA)', 'potential': '电位 (V)',
                  'index': '导入序号'}[xmode]
        if xmode != 'index':
            xlabel += '（缺该值时按导入序号）'
        ax.set_xlabel(xlabel)
        if kind == 'rct':
            ax.set_ylabel('Rct (Ω)'); ax.set_yscale('log')
            ax.set_title('Rct 电荷转移电阻对比 vs ' + xlabel.split('（')[0]
                         + '（采纳模型 Rct/R1）')
        else:
            ax.set_ylabel('Rpol,0.1Hz (Ω)'); ax.set_yscale('log')
            ax.set_title('Rpol,0.1Hz 阻抗对比 vs ' + xlabel.split('（')[0]
                         + '（模型无关）')
        _legend(ax, opts, )
    elif kind == 'circuit':
        # 电路图只画一条谱。以前固定取 recs[0]，多谱勾选时上方「数据」
        # 下拉切到谁都不变，看着像切换坏了；现在按 sourceid 取谱。
        rec = _source_rec(recs, opts)
        if rec is None:
            return None
        st0 = _series_style(rec, opts, 0) or {}
        picked = _picked_model(rec, _effective_model(opts, st0))
        # 电路图不需要曲线，只要该模型拟合过（有 params）就能画
        want = _effective_model(opts, st0)
        if want and want != 'auto' and any(f['model'] == want for f in rec.get('fits', [])):
            picked = want
        if not picked:
            picked = 'M1_Rs_RctCPE'
        params = next((f['params'] for f in rec.get('fits', [])
                       if f['model'] == picked), {})
        # 电路图只认权威 result_meta：把所选候选的 result_meta 原样放进
        # params 视图，draw_circuit 优先读 result_meta.circuit_spec。
        # 这里不复制、不改写候选的 params 本体，仅拼一个传参视图；
        # 旧结果没有 result_meta 时 draw_circuit 会退回 params.spec。
        _fit = next((f for f in rec.get('fits', [])
                     if f['model'] == picked), None)
        if _fit is not None:
            _meta = _fit.get('result_meta') or _fit.get('params', {}).get('result_meta')
            if _meta:
                params = dict(params)
                params['result_meta'] = _meta
        # 画幅随层数长高：n/a 族每多一层就多一对横轨，固定 4.5 in 会把
        # 6 个单位的纵向压扁，R_ad/L_ad 的标签就压在元件符号上
        _mp = str(picked).upper()
        _h = 4.5
        if 'T18' in _mp or 'NESTED3' in _mp:
            _h = 6.6
        elif 'T16' in _mp or 'NESTED2' in _mp:
            _h = 5.6
        fig, ax = _fig('circuit', height=_h)
        from circuit_draw import draw_circuit
        show_vals = str(opts.get('values', '1')).lower() not in ('0', 'false', 'no', '')
        draw_circuit(ax, picked, params, stem=Path(rec['name']).stem,
                     show_values=show_vals)
        # 数据来源小标题（左对齐、小字灰色）：文件名 + 电位 + 采纳的电路模型。
        # 用户在「图标题」里填了内容时，末尾的 opts['title'] 会覆盖这一行。
        _src = f"数据来源：{rec['name']}"
        _pot = rec.get('potential_V')
        if _pot is not None:
            try:
                _src += f"（{float(_pot):.1f} V）"
            except (TypeError, ValueError):
                pass
        # 旧版贝叶斯结果只落了 R_inf/Rw/W/s_rel/Aw，没有逐弧的 R_i/n_i/Q_i，
        # 图下数值行会只剩 Rs 和扩散项。不说明的话看着就是「数值丢了」。
        # 中文在电路图那套字体下是方块，所以这句放在标题行（用中文字体），
        # 不塞进 draw_circuit。
        _hint = ''
        if re.match(r'BAYES_V_K\d+', str(picked).upper()) and 'R1' not in params:
            _hint = ' ｜ 旧版拟合结果缺逐弧 R/CPE 数值，重新拟合即可显示'
        ax.set_title(f"{_src} · {picked}{_hint}", loc='left',
                     fontsize=9.5, color='#555555')
    else:
        return None

    if title_ax is None:
        title_ax = ax
    # 收尾统一走 _finish：轴装饰（四边框/刻度/次刻度/网格）+ 布局 + 标题 + 出图。
    # 分支里不再出现 grid/tight_layout/savefig 这类样式代码。
    return _finish(fig, fig.axes, opts, title_ax, meta)

