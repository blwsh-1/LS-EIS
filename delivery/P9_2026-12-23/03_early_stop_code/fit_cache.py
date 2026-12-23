# -*- coding: utf-8 -*-
"""统一拟合缓存（P9 P1-1；Stage A 修键）：同一谱 + 同一模型 + 同一配置不重复拟合。

键（sha1）至少包含五类信息（任务书 §3.4 + Stage A 审查补全）：
  1. 谱数据与预处理版本：f、z 的**原始数组**（按绝对尺度归一化量化到 1e-12
     **并把绝对尺度本身写入键**）、点数、`PREP_VERSION`。绝对尺度必须进键：
     只按各数组自身 max 归一化会让 f×10、Z×100 得到同一个键（静默复用错解）。
  2. 模型拓扑及参数约束：模型名 + `MODEL_VERSION` + **运行时模型签名**
     （spec/circuit/param_names/nparam/with_L/diffusion + 在固定探针 (w,z) 上
     求出的 bounds 数值摘要）。改 bounds/约束/自定义电路串（CUSTOM）会换键，
     不再只靠手工升 `MODEL_VERSION`。
  3. 拟合算法与关键配置：`LOGSPACE_FIT`、`EXPLICIT_JAC`、`DE_GLOBAL_CHECK`、
     `EARLY_STOP_TOL`、`JAC_REL_STEP`、`WEIGHT_FLOOR_REL`（运行时从 fit_core
     读取）、起点数模式（drt/auto/int）、调用方传入的 cfg；
  4. 随机种子 `seed`（或采样配置）；
  5. 结构化初值 `p0_extra`（DRT 峰/热启动；同样带绝对尺度进键）。
`ALGO_VERSION` 升到 `p9_algo2`（Stage A：键语义变化，旧缓存整批失效）。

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
from collections import OrderedDict
from pathlib import Path

import numpy as np

#: 预处理/模型/算法版本：任何会影响拟合数值的口径改动都要升版本号，否则
#: 旧缓存会被错误复用（宁可整批失效，不可静默用旧结果）。
PREP_VERSION = 'p9_prep1'
MODEL_VERSION = 'p9_model1'
ALGO_VERSION = 'p9_algo2'     # Stage A：键加入绝对尺度/模型签名/env 开关

#: 绑定探测（模型 bounds 签名用）：固定 w/z，与具体谱无关。
_PROBE_F = np.logspace(-1, 5, 12)
_PROBE_W = 2.0 * np.pi * _PROBE_F
_PROBE_Z = 5.0 + 1.0 / (1.0 / 50.0 + 1j * _PROBE_W * 1e-6)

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


def _q(a):
    """量化：相对 1e-12 的分辨率（float64 约 1e-16，12 位足够去掉求和顺序噪声）。

    仅返回按自身最大绝对值归一化后的数组；**不复用于缓存键本身**——键用
    `_arr_digest`（带绝对尺度）。保留此函数供调试/对照。
    """
    a = np.asarray(a)
    if a.dtype == complex or np.iscomplexobj(a):
        a = np.concatenate([np.asarray(a.real, float), np.asarray(a.imag, float)])
    a = np.asarray(a, float)
    scale = max(float(np.max(np.abs(a))) if a.size else 0.0, 1e-300)
    return np.round(a / scale, 12)


def _arr_digest(a):
    """数组摘要（20 字节 sha1）：绝对尺度 + 归一化量化值 + 形状。

    绝对尺度以 12 位有效数字的字符串进哈希（对最后几位浮点噪声不敏感，
    但 f×10 / Z×100 这类整体缩放一定不同）；量化值保留 1e-12 相对分辨率，
    去掉不同求和路径带来的尾数噪声。顺序变化（同一组值重排）必然不同。
    """
    a = np.asarray(a)
    if np.iscomplexobj(a):
        parts = [np.asarray(a.real, float), np.asarray(a.imag, float)]
    else:
        parts = [np.asarray(a, float)]
    h = hashlib.sha1()
    for p in parts:
        h.update(str(p.shape).encode())
        amax = float(np.max(np.abs(p))) if p.size else 0.0
        h.update(('%.12e' % max(amax, 0.0)).encode())
        if amax > 0:
            q = np.round(p / amax, 12)
        else:
            q = p
        h.update(q.astype('<f8').tobytes())
    return h.digest()


def _algo_switches():
    """运行时算法开关（从 fit_core 读；env 切换必须换键，不能靠人工升版本）。"""
    try:
        import fit_core as _fc
        return dict(
            logspace=bool(getattr(_fc, 'LOGSPACE_FIT', True)),
            explicit_jac=bool(getattr(_fc, 'EXPLICIT_JAC', True)),
            de_check=bool(getattr(_fc, 'DE_GLOBAL_CHECK', True)),
            early_stop_tol=repr(float(getattr(_fc, 'EARLY_STOP_TOL', 0.0))),
            jac_rel_step=repr(float(getattr(_fc, 'JAC_REL_STEP', 0.0))),
            weight_floor=repr(float(getattr(_fc, 'WEIGHT_FLOOR_REL', 0.0))),
        )
    except Exception:
        return {}


def _model_sig(model):
    """模型拓扑 + 参数约束签名（运行时从 MODELS 读，随 bounds/spec 变更而变）。

    覆盖：
      - spec/circuit/param_names/nparam/with_L/diffusion（拓扑与参数名）；
      - bounds：静态序列取数值摘要；callable 在固定探针 (w,z) 上求值再取
        数值摘要（这样 bounds 闭包里的常数/上下界改动也会反映出来）。
    """
    try:
        import fit_models as _fm
        md = (_fm.MODELS or {}).get(model)
    except Exception:
        md = None
    if not isinstance(md, dict):
        return dict(model=model, present=False)
    sig = dict(
        model=model, present=True,
        spec=str(md.get('spec')), circuit=str(md.get('circuit')),
        param_names=[str(x) for x in (md.get('param_names') or [])],
        nparam=md.get('nparam'), with_L=bool(md.get('with_L')),
        diffusion=str(md.get('diffusion')),
    )
    b = md.get('bounds')
    try:
        if callable(b):
            lo, hi = b(_PROBE_W, _PROBE_Z)
            sig['bounds_kind'] = 'callable'
        else:
            lo, hi = b[0], b[1]
            sig['bounds_kind'] = 'static'
        sig['lo'] = _arr_digest(np.asarray(lo, float)).hex()
        sig['hi'] = _arr_digest(np.asarray(hi, float)).hex()
    except Exception as e:                      # 理论上不会发生；不阻断拟合
        sig['bounds_kind'] = 'error:' + type(e).__name__
    return sig


def _cfg_sig(n_starts, seed, cfg=None, model=None):
    cfg = cfg or {}
    return dict(prep=PREP_VERSION, model=MODEL_VERSION, algo=ALGO_VERSION,
                n_starts=str(n_starts), seed=int(seed),
                cfg={k: str(v) for k, v in sorted(cfg.items())},
                env=_algo_switches(), model_sig=_model_sig(model))


def fit_cache_key(f, z, model, n_starts=None, seed=0, cfg=None, p0_extra=None):
    """键 = sha1(谱 f/z 绝对尺度+量化值 + 模型名/签名 + 算法配置 + seed + 初值)。

    f、z、p0_extra 都用带绝对尺度的 `_arr_digest` 进键：整体缩放（f×10、
    Z×100）不会碰撞；顺序变化也不会碰撞（数组按给定顺序进哈希）。
    """
    f = np.asarray(f, float)
    z = np.asarray(z, complex)
    h = hashlib.sha1()
    h.update(_arr_digest(f))
    h.update(_arr_digest(z))
    h.update(str(int(f.size)).encode())
    h.update(str(model).encode('utf-8'))
    h.update(json.dumps(_cfg_sig(n_starts, seed, cfg, model=model),
                        sort_keys=True, ensure_ascii=False).encode('utf-8'))
    for arr in (p0_extra or []):
        try:
            h.update(_arr_digest(np.asarray(arr, float)))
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
