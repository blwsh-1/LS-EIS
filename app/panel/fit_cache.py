# -*- coding: utf-8 -*-
"""统一拟合缓存（P9 P1-1）：同一谱 + 同一模型 + 同一配置不重复拟合。

键（sha1）至少包含四类信息（任务书 §3.4）：
  1. 谱数据与预处理版本：f、z（按 |z| 归一后量化到 1e-12）、点数、
     `PREP_VERSION`（zim_sign / mask / 排序 / f_phase_deg / auto_L 都折算到
     调用方已处理后的 f、z 上，版本号再兜一层）；
  2. 模型拓扑及参数约束版本：模型名 + `MODEL_VERSION`（bounds/circuit 由
     fit_models 决定，改动时同步升版本号）；
  3. 拟合算法与关键配置：`LOGSPACE_FIT`、`EXPLICIT_JAC`、`EARLY_STOP_TOL`、
     `JAC_REL_STEP`、`WEIGHT_FLOOR_REL`、起点数模式（drt/auto/int）；
  4. 随机种子 `seed`（或采样配置）。

存储：进程内 LRU（默认 512 条，`BMDRT_FIT_CACHE_N` 可调）+ 可选磁盘缓存
（设 `BMDRT_FIT_CACHE_DIR` 才启用；默认关，避免临时目录/调试残留污染结果）。
`fit_one_cached` 包装 `fit_core.fit_one`：命中直接返回深拷贝并计数，未命中
才真跑并把结果写回。`fits[m]['cache_hit']` 标记命中，`stats()` 供验收报告
统计 cache_hits/actual_fits。
"""
from __future__ import annotations

import copy
import hashlib
import json
import os
import threading
import zlib
from collections import OrderedDict
from pathlib import Path

import numpy as np

#: 预处理/模型/算法版本：任何会影响拟合数值的口径改动都要升版本号，否则
#: 旧缓存会被错误复用（宁可整批失效，不可静默用旧结果）。
PREP_VERSION = 'p9_prep1'
MODEL_VERSION = 'p9_model1'
ALGO_VERSION = 'p9_algo1'

_LOCK = threading.RLock()
_MAXN = int(os.environ.get('BMDRT_FIT_CACHE_N') or 512)
_LRU: 'OrderedDict[str, dict]' = OrderedDict()
_STAT = {'hits': 0, 'misses': 0, 'puts': 0, 'evict': 0, 'disk_hits': 0}
_DISK = os.environ.get('BMDRT_FIT_CACHE_DIR') or ''


def reset():
    """清空进程内缓存与计数（测试/调参用）。"""
    with _LOCK:
        _LRU.clear()
        for k in _STAT:
            _STAT[k] = 0


def stats():
    with _LOCK:
        return dict(_STAT, size=len(_LRU), max=_MAXN)


def _cfg_sig(n_starts, seed, cfg=None):
    cfg = cfg or {}
    return dict(prep=PREP_VERSION, model=MODEL_VERSION, algo=ALGO_VERSION,
                n_starts=str(n_starts), seed=int(seed),
                cfg={k: str(v) for k, v in sorted(cfg.items())})


def _q(a):
    """量化：相对 1e-12 的分辨率（float64 约 1e-16，12 位足够去掉求和顺序噪声）。"""
    a = np.asarray(a)
    if a.dtype == complex or np.iscomplexobj(a):
        a = np.concatenate([np.asarray(a.real, float), np.asarray(a.imag, float)])
    a = np.asarray(a, float)
    scale = max(float(np.max(np.abs(a))) if a.size else 0.0, 1e-300)
    return np.round(a / scale, 12)


def fit_cache_key(f, z, model, n_starts=None, seed=0, cfg=None, p0_extra=None):
    """键 = sha1(谱 f/z 量化 + 模型名 + 算法配置 + seed + 结构化初值)。

    `p0_extra`（DRT 峰/热启动拆解出来的初值）会改变起点集合，必须进键：
    同一谱同一模型的 DRT 峰是确定性的，进键后仍能跨池命中；反过来若同一
    谱换了初值策略（例如 auto_L 补了 -L 候选），键自然不同、不会错用旧解。
    """
    f = np.asarray(f, float)
    z = np.asarray(z, complex)
    h = hashlib.sha1()
    h.update(_q(f).tobytes())
    h.update(_q(z).tobytes())
    h.update(str(int(f.size)).encode())
    h.update(str(model).encode('utf-8'))
    h.update(json.dumps(_cfg_sig(n_starts, seed, cfg), sort_keys=True,
                        ensure_ascii=False).encode('utf-8'))
    for arr in (p0_extra or []):
        try:
            h.update(_q(np.asarray(arr, float)).tobytes())
        except Exception:
            h.update(str(arr).encode())
    return h.hexdigest()


def _disk_path(key):
    if not _DISK:
        return None
    d = Path(_DISK)
    try:
        d.mkdir(parents=True, exist_ok=True)
    except Exception:
        return None
    return d / (key[:2] + '_' + key[2:] + '.pkl')


def get(key):
    """取缓存（深拷贝）；未命中返回 None 并计入 misses。"""
    import pickle
    with _LOCK:
        if key in _LRU:
            _LRU.move_to_end(key)
            _STAT['hits'] += 1
            return copy.deepcopy(_LRU[key])
        _STAT['misses'] += 1
    p = _disk_path(key)
    if p is not None and p.is_file():
        try:
            with open(p, 'rb') as fh:
                val = pickle.load(fh)
            with _LOCK:
                _STAT['disk_hits'] += 1
                _STAT['hits'] += 1
                _put_mem(key, val)
            return copy.deepcopy(val)
        except Exception:
            pass
    return None


def _put_mem(key, val):
    _LRU[key] = copy.deepcopy(val)
    _LRU.move_to_end(key)
    while len(_LRU) > max(_MAXN, 1):
        _LRU.popitem(last=False)
        _STAT['evict'] += 1
    _STAT['puts'] += 1


def put(key, val):
    import pickle
    with _LOCK:
        _put_mem(key, val)
    p = _disk_path(key)
    if p is not None:
        try:
            tmp = p.with_suffix('.tmp%d' % os.getpid())
            with open(tmp, 'wb') as fh:
                pickle.dump(val, fh, protocol=4)
            os.replace(tmp, p)
        except Exception:
            pass


def fit_one_cached(w, z, model, n_starts=None, seed=0, diag=True,
                   p0_extra=None, progress=None, cfg=None):
    """`fit_core.fit_one` 的缓存包装：命中直接返回（深拷贝 + cache_hit=True）。

    `p0_extra`（DRT 峰/热启动）进键而不是绕过：同一谱同一模型的峰是确定的，
    跨池仍可复用；命中时 `progress` 按计划起点数一次性回调（没有真跑起点）。
    """
    from fit_core import fit_one
    f = np.asarray(w, float) / (2 * np.pi)
    key = fit_cache_key(f, z, model, n_starts=n_starts, seed=seed, cfg=cfg,
                        p0_extra=p0_extra)
    hit = get(key)
    if hit is not None:
        if progress is not None:
            try:
                kt = int((hit.get('opt') or {}).get('n_starts_planned') or 0)
                progress(kt, max(kt, 1))
            except Exception:
                pass
        hit['cache_hit'] = True
        return hit
    out = fit_one(w, z, model, n_starts=n_starts, seed=seed, diag=diag,
                  p0_extra=p0_extra, progress=progress)
    out['cache_hit'] = False
    put(key, out)
    return out


def check_versions():
    """诊断用：返回当前版本三元组（写进 route 元数据，便于对照缓存是否失效）。"""
    return dict(prep=PREP_VERSION, model=MODEL_VERSION, algo=ALGO_VERSION)
