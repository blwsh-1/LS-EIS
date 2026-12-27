# -*- coding: utf-8 -*-
"""PPT 图片分拣（启发式）：区分电路图 / 曲线图 / 文字截图 / 照片 / 其他。

输入：`research/ppt_bank/slides_index.json` + 提取的 PNG 目录（默认
`D:/Temp/ppt_extract/{basic,adv,complex}`，由提取脚本导出，按 sNN_media 命名）。
输出：`research/ppt_bank/figure_index.csv`（逐图一行，含像素特征与 kind）。

这只是人工核对的起点：启发式把「电路候选」筛出来，最终电路转写以
`circuits_from_ppt.csv` 的人工/视觉核对为准。kind 取值：
  circuit  白底线图（电路候选）
  chart    曲线/谱图（彩色点线）
  text     论文截图/文字（大量小连通域）
  photo    照片/彩色图
  other    其他
"""
from __future__ import annotations

import csv
import json
import re
from pathlib import Path

import numpy as np
from PIL import Image
from scipy import ndimage

ROOT = Path(__file__).resolve().parents[1]
INDEX = ROOT / 'ppt_bank' / 'slides_index.json'
OUT = ROOT / 'ppt_bank' / 'figure_index.csv'
EXTRACT = Path('D:/Temp/ppt_extract')


def features(path: Path):
    im = Image.open(path).convert('RGB')
    a = np.asarray(im, dtype=np.float32)
    mx = a.max(2)
    mn = a.min(2)
    sat = mx - mn
    white = float((mn > 235).mean())
    color = float(((sat > 40) & (mx > 60)).mean())
    dark = float((mx < 110).mean())
    mask = mx < 140
    lab, n = ndimage.label(mask)
    if n:
        sizes = np.bincount(lab.ravel())[1:]
        sizes = sizes[sizes > 0]
        small = float((sizes < 40).sum()) / max(len(sizes), 1)
        big = int((sizes >= 600).sum())
        med = int(((sizes >= 40) & (sizes < 600)).sum())
    else:
        small, big, med = 1.0, 0, 0
    return dict(w=im.width, h=im.height, white=white, color=color, dark=dark,
                cc=int(n), cc_small=small, cc_big=big, cc_med=med)


def classify(f):
    if f['color'] > 0.18 and f['white'] < 0.35:
        return 'photo'
    if f['white'] > 0.35 and f['color'] > 0.015 and f['dark'] < 0.2:
        return 'chart'
    if f['dark'] > 0.02 and (f['cc_small'] > 0.80 or f['cc'] > 2500):
        return 'text'
    if (f['white'] > 0.5 and f['color'] <= 0.02
            and 0.004 < f['dark'] < 0.22 and f['cc_small'] <= 0.80
            and 6 <= f['cc'] <= 900):
        return 'circuit'
    return 'other'


def main():
    data = json.loads(INDEX.read_text(encoding='utf-8'))
    tag_dir = {'EIS基础': 'basic', '阻抗谱进阶': 'adv', '复杂阻抗谱': 'complex'}
    rows = []
    cache = {}
    for deck in data:
        tag = deck['tag']
        d = tag_dir.get(tag, tag)
        for sl in deck['slides']:
            for img in sl.get('images') or []:
                media = img['media']
                p = EXTRACT / d / f"s{int(sl['slide']):02d}_{media}"
                if not p.exists():
                    # 重复媒体只在第一页有文件：搜索同 media 的任意文件
                    cand = sorted((EXTRACT / d).glob(f's??_{media}'))
                    p = cand[0] if cand else p
                key = str(p)
                if key not in cache:
                    try:
                        cache[key] = features(p) if p.exists() else {}
                    except Exception:
                        cache[key] = {}
                f = cache[key]
                if not f:
                    kind = 'missing'
                else:
                    kind = classify(f)
                rows.append(dict(
                    deck=tag, slide=sl['slide'], section=sl.get('section') or '',
                    media=media, sha1=img.get('sha1') or '',
                    w=img.get('w'), h=img.get('h'), kb=img.get('kb'),
                    path=(str(p).replace('\\', '/') if p.exists() else ''),
                    white=(round(f.get('white', 0), 3) if f else ''),
                    color=(round(f.get('color', 0), 3) if f else ''),
                    dark=(round(f.get('dark', 3), 3) if f else ''),
                    cc=(f.get('cc', '') if f else ''),
                    cc_small=(round(f.get('cc_small', 0), 2) if f else ''),
                    kind=kind))
    OUT.parent.mkdir(parents=True, exist_ok=True)
    with OUT.open('w', encoding='utf-8-sig', newline='') as fh:
        w = csv.DictWriter(fh, fieldnames=list(rows[0].keys()))
        w.writeheader()
        w.writerows(rows)
    from collections import Counter
    print('rows', len(rows), Counter(r['kind'] for r in rows))
    print('complex circuit candidates:',
          sum(1 for r in rows if r['deck'] == '复杂阻抗谱' and r['kind'] == 'circuit'))
    print('wrote', OUT)


if __name__ == '__main__':
    main()
