# -*- coding: utf-8 -*-
"""LS 拟合专用电路绘图原语。

从 bm_circuit.py 摘出 circuit_draw.py 实际用到的字体切换与元件符号函数；
不依赖 bm_core / bm_grade / jax，只有 matplotlib。
"""
import matplotlib
import matplotlib.pyplot as plt
from matplotlib.patches import Arc, FancyBboxPatch

INK = "#2b2b2b"
ACC = "#1f4e79"
MUTE = "#6b6b6b"
CIRCUIT_FONT = "Times New Roman"


def set_circuit_font():
    """设置电路图字体，返回原值供调用方在 savefig 后恢复。"""
    old = matplotlib.rcParams["font.family"]
    matplotlib.rcParams["font.family"] = CIRCUIT_FONT
    return old


def restore_font(old):
    matplotlib.rcParams["font.family"] = old


def _wire(ax, x0, x1, y=0.0, lw=1.6):
    ax.plot([x0, x1], [y, y], color=INK, lw=lw,
            solid_capstyle="round", zorder=2)


def _dot(ax, x, y=0.0, r=0.04):
    ax.add_patch(plt.Circle((x, y), r, color=INK, zorder=4))


def _resistor(ax, x0, x1, y=0.0, amp=0.16, n=6):
    step = (x1 - x0) / n
    xs, ys = [x0], [y]
    for i in range(n):
        xs.append(x0 + step * (i + 0.5))
        ys.append(y + (amp if i % 2 == 0 else -amp))
    xs.append(x1)
    ys.append(y)
    ax.plot(xs, ys, color=INK, lw=1.6,
            solid_joinstyle="miter", zorder=3)


def _inductor(ax, x0, x1, y=0.0, n=3, amp=0.18):
    w = (x1 - x0) / n
    for i in range(n):
        ax.add_patch(Arc((x0 + w * (i + 0.5), y), w, 2 * amp,
                         theta1=0, theta2=180, color=INK, lw=1.6, zorder=3))


def _warburg(ax, x0, x1, y=0.0, blocked=False, n=3, half=0.20):
    """扩散阻抗：三道 45° 斜线；blocked=True 时右端加阻挡墙。"""
    span = x1 - x0
    d = span * 0.11
    xa = x0 + span * 0.16
    for i in range(n):
        xi = xa + i * span * 0.19
        ax.plot([xi, xi + d], [y - half, y + half],
                color=INK, lw=1.9, zorder=3)
    last = xa + (n - 1) * span * 0.19 + d
    _wire(ax, x0, xa, y)
    _wire(ax, last, x1, y)
    if blocked:
        xw = last + 0.09
        ax.plot([xw, xw], [y - half, y + half],
                color=INK, lw=2.4, zorder=4)
        _wire(ax, xw, x1, y)


def _cpe(ax, x0, x1, y=0.0, gap=0.05, half=0.21, slash=True):
    xm = 0.5 * (x0 + x1)
    _wire(ax, x0, xm - gap, y)
    _wire(ax, xm + gap, x1, y)
    for sx in (xm - gap, xm + gap):
        ax.plot([sx, sx], [y - half, y + half],
                color=INK, lw=2.1, zorder=3)
    if slash:
        ax.plot([xm - 0.15, xm + 0.15], [y - 0.19, y + 0.25],
                color=INK, lw=1.0, zorder=4)


def _hn_box(ax, x0, x1, y0, y1, zeta):
    ax.add_patch(FancyBboxPatch(
        (x0, y0), x1 - x0, y1 - y0,
        boxstyle="round,pad=0.03,rounding_size=0.09",
        fc="#f7f7f7", ec=INK, ls=(0, (4, 2)), lw=1.1, zorder=3))
    ax.text(0.5 * (x0 + x1), 0.5 * (y0 + y1),
            "Z$_{HN}$", ha="center", va="center",
            fontsize=9.0, color=INK, zorder=4)
