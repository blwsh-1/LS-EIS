# -*- coding: utf-8 -*-
"""面板进程内 LRU 缓存：出图输出、DRT 逐峰/持久性、Lin-KK 分析结果。

只缓存可重算的派生结果，键里都带数据版本号 panel_state._data_rev()：
任何会改 STATE 的写入（_save_warn / 拟合逐条落结果）递增版本并清空本模块，
所以不会把改掩码/改条件/重拟合前的旧图或旧 DRT 结果当成新的返回。

键不含展示型参数（前端每次带的 t=Date.now()、labels=1、dl/name 头等）；
值与入参解耦前都不做原地修改（调用方只读）。
"""
from __future__ import annotations

import json
import threading
from collections import OrderedDict


def _approx_bytes(v):
    """估算缓存值大小（字节）：bytes 直接计，其余按 JSON 文本长度粗估。"""
    if isinstance(v, (bytes, bytearray, memoryview)):
        return len(v)
    if isinstance(v, str):
        return len(v) * 2
    try:
        return len(json.dumps(v, ensure_ascii=False, default=str).encode('utf-8'))
    except Exception:
        return 4096


class LRUCache:
    """线程安全 LRU：同时按条目数与总字节数设上限；超大值直接不缓存。"""

    def __init__(self, name='', max_items=64, max_bytes=32 * 1024 * 1024):
        self.name = name
        self.max_items = int(max_items)
        self.max_bytes = int(max_bytes)
        self._d = OrderedDict()
        self._bytes = 0
        self._lock = threading.Lock()
        self.hits = 0
        self.misses = 0

    def get(self, key):
        with self._lock:
            item = self._d.get(key)
            if item is None:
                self.misses += 1
                return None
            self._d.move_to_end(key)
            self.hits += 1
            return item[1]

    def set(self, key, value, nbytes=None):
        nb = _approx_bytes(value) if nbytes is None else int(nbytes)
        if nb > self.max_bytes:
            return False
        with self._lock:
            old = self._d.pop(key, None)
            if old is not None:
                self._bytes -= old[0]
            self._d[key] = (nb, value)
            self._bytes += nb
            while self._d and (len(self._d) > self.max_items
                               or self._bytes > self.max_bytes):
                _k, (sz, _v) = self._d.popitem(last=False)
                self._bytes -= sz
        return True

    def clear(self):
        with self._lock:
            self._d.clear()
            self._bytes = 0

    def stats(self):
        with self._lock:
            return dict(name=self.name, items=len(self._d), bytes=self._bytes,
                        max_items=self.max_items, max_bytes=self.max_bytes,
                        hits=self.hits, misses=self.misses)

    def __len__(self):
        with self._lock:
            return len(self._d)


#: 出图结果（PNG/PDF/SVG 字节 + meta[rect/legrect/labels]）
PLOT_CACHE = LRUCache('plot', max_items=64, max_bytes=48 * 1024 * 1024)
#: 可重算的分析结果（Lin-KK、DRT 逐峰、DRT 持久性）
CALC_CACHE = LRUCache('calc', max_items=512, max_bytes=32 * 1024 * 1024)


def clear_all():
    """清空全部派生结果缓存（数据版本变化时由 panel_state 调用）。"""
    PLOT_CACHE.clear()
    CALC_CACHE.clear()
