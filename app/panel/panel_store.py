# -*- coding: utf-8 -*-
"""结果载荷的内容寻址存储（task 3）：一次拟合 = 一份不可变结果文件。

背景：`state.json` 原来把每条结果的完整载荷（fits 候选、zfits、f 数组、
ranking……）整个内联在内，每一次写状态都要把全部结果重新序列化、整文件
替换、再整份复制成 state.prev.json。只有 10 条谱/7 条结果时已经 540 KB；
多谱联合分析动辄十几条谱 × 20+ 候选，每次保存都会变成数 MB 的全量重写。

本模块把载荷从 state.json 里拆出来：
  - 载荷按「规范化 JSON（键排序、无 NaN/Inf）+ sha256 前 32 位」命名，
    写入 `workspace/results/<hash>.json`；同一内容只存一份、只写一次；
  - state.json 只保留每条结果的索引（`_ref` + 摘要字段）；
  - 加载时按 `_ref` 读回，整块内容可校验（读回时重算哈希，防半截文件/
    手工改动）；
  - 未被当前版本或上一版 state.prev.json 引用的 blob 在保存后回收。

载荷文件是纯派生缓存性质的持久化：即使 `results/` 被清空，state.json 也
只是丢了结果（谱数据仍在），不会损坏状态文件本身。
"""
from __future__ import annotations

import hashlib
import json
import os
import re
import time
import uuid
from pathlib import Path

#: blob 目录（由 panel_state 在确定 WS 之后 configure 注入）
BLOB_DIR: Path = Path('workspace') / 'results'
_HEX32 = re.compile(r'^[0-9a-f]{32}$')


def configure(d):
    """设置 blob 目录（panel_state 导入时调用一次）。"""
    global BLOB_DIR
    BLOB_DIR = Path(d)


def canon_text(obj) -> str:
    """规范化 JSON 文本：键排序、紧凑分隔、拒绝 NaN/Inf（保证可校验）。"""
    return json.dumps(obj, ensure_ascii=False, sort_keys=True,
                      separators=(',', ':'), allow_nan=False)


def digest_text(text: str) -> str:
    return hashlib.sha256(text.encode('utf-8')).hexdigest()[:32]


def put(payload) -> str:
    """写入一份载荷并返回内容哈希（已存在则直接复用，不重复写盘）。"""
    text = canon_text(payload)
    h = digest_text(text)
    path = BLOB_DIR / (h + '.json')
    if path.exists():
        return h
    BLOB_DIR.mkdir(parents=True, exist_ok=True)
    tmp = BLOB_DIR / (h + '.' + uuid.uuid4().hex[:8] + '.tmp')
    try:
        tmp.write_text(text, encoding='utf-8')
        os.replace(tmp, path)
    except Exception:
        try:
            tmp.unlink()
        except OSError:
            pass
        raise
    return h


def get(h) -> dict | None:
    """按哈希读回载荷；文件缺失/损坏/内容与哈希不符时返回 None。"""
    if not isinstance(h, str) or not _HEX32.match(h):
        return None
    path = BLOB_DIR / (h + '.json')
    try:
        text = path.read_text(encoding='utf-8')
    except OSError:
        return None
    if digest_text(text) != h:
        return None                     # 半截文件或手工改动：拒绝而不是带病加载
    try:
        obj = json.loads(text)
    except Exception:
        return None
    return obj if isinstance(obj, dict) else None


def gc(keep) -> int:
    """删除未被引用的 blob（只动 <32位hex>.json，不碰目录里其它文件）。

    keep 由调用方给出「当前 state + 上一版 state.prev.json」引用的哈希集合，
    因此回退到 state.prev.json 时结果仍能读回。返回删除个数。
    """
    keep = set(keep or ())
    if not BLOB_DIR.is_dir():
        return 0
    removed = 0
    now = time.time()
    for p in BLOB_DIR.iterdir():
        try:
            if p.suffix == '.json' and _HEX32.match(p.stem) and p.stem not in keep:
                p.unlink()
                removed += 1
            elif p.suffix == '.tmp' and now - p.stat().st_mtime > 3600:
                p.unlink()              # 进程崩溃残留的临时文件
        except OSError:
            pass
    return removed
