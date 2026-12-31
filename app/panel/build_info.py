# -*- coding: utf-8 -*-
"""构建标识（task 2a）。

安装版与绿色包没有 `.git`，`source_commit()` 以前只能落 `'unknown'`；
这里给出手工维护的构建号作为兜底，随 `app/panel/*.py` 一起打包进安装包。

维护约定：凡是影响拟合/判决数值或结果 schema 的改动要发布时，升一次
`BUILD_ID`（日期 + 序号即可）；在带 `.git` 的源码树里 source_commit()
仍优先用真实 commit，不受本文件影响。也可用环境变量 BMDRT_FIT_BUILD 覆盖。
"""
from __future__ import annotations

#: 构建号：日期 + 当日序号
BUILD_ID = 'lsfit-2026-12-30.1'

__all__ = ['BUILD_ID']
