# -*- coding: utf-8 -*-
"""PPT 例子索引：把三个 PPT 的逐页文字、图片关系、去重哈希落成可查询清单。

只读源 PPT，不改内容；不复制图片（只记 ppt/media 路径、尺寸、SHA1、重复指向）。
源目录默认 `D:/eis训练数据/电化学阻抗谱文献和ppt分享`。

产物（research/ppt_bank/）：
  slides_index.json   逐页：deck / slide / section / text / images[]
  slides_index.md     人读版目录（按 section 分组）
  image_index.csv     逐图：deck, slide, media, w, h, kb, sha1, dupe_of
"""
from __future__ import annotations

import argparse
import csv
import hashlib
import io
import json
import re
import zipfile
from pathlib import Path

DEFAULT_PPT_DIR = Path(r'D:/eis训练数据/电化学阻抗谱文献和ppt分享')
OUT_DIR = Path(__file__).resolve().parents[1] / 'ppt_bank'

# 复杂阻抗谱 PPT 的章节分段（按幻灯片标题页划；1-based slide 编号）
COMPLEX_SECTIONS = [
    (2, 4, '单容抗弧'),
    (5, 9, '高频容抗弧+低频感抗弧'),
    (10, 11, '高频+中频容抗弧+低频感抗弧'),
    (12, 13, '圆弧不全'),
    (14, 19, '对勾型'),
    (20, 23, '类直线'),
    (24, 34, '奇异容抗弧'),
    (35, 41, '奇异感抗弧'),
    (42, 45, '复杂螺旋'),
    (46, 48, '低频信号倾角低甚至水平'),
    (49, 51, '一般情况下可能遇到的信号'),
]

DECK_TAGS = [
    ('复杂', '复杂阻抗谱'),
    ('EIS基础', 'EIS基础'),
    ('进阶', '阻抗谱进阶'),
]


def deck_tag(name: str) -> str:
    for k, v in DECK_TAGS:
        if k in name:
            return v
    return name


def section_of(tag: str, slide: int) -> str:
    if tag == '复杂阻抗谱':
        for lo, hi, sec in COMPLEX_SECTIONS:
            if lo <= slide <= hi:
                return sec
        return '封面/其他'
    return tag


def parse_pptx(path: Path):
    z = zipfile.ZipFile(path)
    names = z.namelist()

    def num(n):
        m = re.search(r'(\d+)', n)
        return int(m.group(1)) if m else 0

    slides = sorted([n for n in names if re.match(r'ppt/slides/slide\d+\.xml$', n)],
                    key=num)
    rows = []
    for s in slides:
        sn = num(s)
        xml = z.read(s).decode('utf-8', 'ignore')
        texts = [t.strip() for t in re.findall(r'<a:t>(.*?)</a:t>', xml)
                 if t.strip()]
        rel = f'ppt/slides/_rels/slide{sn}.xml.rels'
        imgs = []
        if rel in names:
            for m in re.finditer(r'Target="\.\./media/([^"]+)"',
                                 z.read(rel).decode('utf-8', 'ignore')):
                media = 'ppt/media/' + m.group(1)
                if media not in names:
                    continue
                raw = z.read(media)
                w = h = None
                try:
                    from PIL import Image
                    im = Image.open(io.BytesIO(raw))
                    w, h = im.size
                except Exception:
                    pass
                imgs.append(dict(media=m.group(1), w=w, h=h,
                                 kb=round(len(raw) / 1024.0, 1),
                                 sha1=hashlib.sha1(raw).hexdigest()))
        rows.append(dict(slide=sn, text=' | '.join(texts), images=imgs))
    return rows, z.getinfo('ppt/presentation.xml').file_size if False else None


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--ppt-dir', default=str(DEFAULT_PPT_DIR))
    ap.add_argument('--out', default=str(OUT_DIR))
    args = ap.parse_args()
    ppt_dir = Path(args.ppt_dir)
    out = Path(args.out)
    out.mkdir(parents=True, exist_ok=True)

    decks = []
    for p in sorted(ppt_dir.glob('*.pptx')):
        rows, _ = parse_pptx(p)
        tag = deck_tag(p.name)
        for r in rows:
            r['section'] = section_of(tag, r['slide'])
        decks.append(dict(file=p.name, tag=tag, n_slides=len(rows),
                          raw_sha1=hashlib.sha1(p.read_bytes()).hexdigest(),
                          slides=rows))

    # dedupe index across images
    seen = {}
    img_rows = []
    for d in decks:
        for s in d['slides']:
            for im in s['images']:
                key = im['sha1']
                dupe = seen.get(key)
                if dupe is None:
                    seen[key] = f"{d['tag']}#s{s['slide']:02d}/{im['media']}"
                img_rows.append([d['tag'], s['slide'], s['section'],
                                 im['media'], im['w'], im['h'], im['kb'],
                                 key, dupe or ''])

    (out / 'slides_index.json').write_text(
        json.dumps(decks, ensure_ascii=False, indent=1), encoding='utf-8')
    with (out / 'image_index.csv').open('w', newline='', encoding='utf-8-sig') as fh:
        wri = csv.writer(fh)
        wri.writerow(['deck', 'slide', 'section', 'media', 'w', 'h', 'kb',
                      'sha1', 'dupe_of'])
        wri.writerows(img_rows)

    lines = ['# PPT 例子索引（自动抽取，待逐图转写电路）', '']
    for d in decks:
        n_img = sum(len(s['images']) for s in d['slides'])
        lines.append(f"## {d['tag']}（{d['n_slides']} 页 / {n_img} 个媒体引用）")
        lines.append('')
        cur = None
        for s in d['slides']:
            if s['section'] != cur:
                cur = s['section']
                lines += ['', f'### {cur}', '', '| 页 | 文字 | 图片 |', '|---|---|---|']
            txt = (s['text'] or '').replace('|', '/')[:80]
            ims = ', '.join(f"{im['media']}({im['w']}x{im['h']})"
                            for im in s['images'])
            lines.append(f"| {s['slide']:02d} | {txt} | {ims} |")
        lines.append('')
    (out / 'slides_index.md').write_text('\n'.join(lines), encoding='utf-8')

    print(f'decks={len(decks)}')
    for d in decks:
        n_img = sum(len(s['images']) for s in d['slides'])
        print(f"  {d['tag']}: slides={d['n_slides']} media_refs={n_img}")
    print(f'media refs total={len(img_rows)} unique={len(seen)} -> {out}')


if __name__ == '__main__':
    main()
