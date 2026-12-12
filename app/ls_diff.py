# -*- coding: utf-8 -*-
"""LS 拟合专用扩散元件正演（numpy）。

从 bm_diff.py 摘出 LS 电路编译真正需要的数值稳定实现：
不含 jax、bm_grade 及任何贝叶斯采样代码。
返回值口径与原实现逐位一致（同一段代码原样保留）。
"""
from __future__ import annotations

import numpy as np


def z_winf(f, A):
    """半无限 Warburg：Z = A / sqrt(jω)。A 单位 Ω·s^(-1/2)。"""
    return A / np.sqrt(1j * 2 * np.pi * np.asarray(f, float))


def _coth_over_z(z):
    """coth(z)/z，数值稳定版（|z|>~350 不溢出）。"""
    az = np.abs(z)
    out = np.empty_like(z)
    sm = az < 1e-3
    lg = az > 30.0
    mid = ~(sm | lg)
    zs, zm_, zl = z[sm], z[mid], z[lg]
    out[sm] = 1.0 / zs ** 2 + 1.0 / 3.0 - zs ** 2 / 45.0
    e2 = np.exp(2.0 * zm_)
    out[mid] = (e2 + 1.0) / (e2 - 1.0) / zm_
    out[lg] = 1.0 / zl
    return out


def _tanh_over_z(z):
    """tanh(z)/z，数值稳定版。"""
    az = np.abs(z)
    out = np.empty_like(z)
    sm = az < 1e-3
    lg = az > 30.0
    mid = ~(sm | lg)
    zs, zm_, zl = z[sm], z[mid], z[lg]
    out[sm] = 1.0 - zs ** 2 / 3.0 + 2.0 * zs ** 4 / 15.0
    e2 = np.exp(-2.0 * zm_)
    out[mid] = (1.0 - e2) / (1.0 + e2) / zm_
    out[lg] = 1.0 / zl
    return out


def z_wopen(f, Rw, tauD):
    """有限长阻挡（开路）：Z = R_W·coth(z)/z，z = sqrt(jωτ_D)。"""
    z = np.sqrt(1j * 2 * np.pi * np.asarray(f, float) * tauD)
    return Rw * _coth_over_z(z)


def z_wshort(f, Rw, tauD):
    """有限长透射（短路）：Z = R_W·tanh(z)/z。"""
    z = np.sqrt(1j * 2 * np.pi * np.asarray(f, float) * tauD)
    return Rw * _tanh_over_z(z)
