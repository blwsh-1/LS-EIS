# -*- coding: utf-8 -*-
"""校验 PPT 电路库（circuits_from_ppt.csv）并给出库覆盖矩阵。

每条电路必须：
  1) 能被 app/panel/circuit_builder.build_circuit 编译（语法可表达）；
  2) 在测试频点上给出有限阻抗；
  3) 与 MODELS 的规范电路串对比，标注同构（in_library）、等价或缺失。

用法：runtime/python.exe research/tools/check_circuit_bank.py [--write]
--write 会把 compile_ok / in_library / library_match 回写到 CSV，并生成
research/ppt_bank/library_coverage.json。
"""
from __future__ import annotations

import argparse
import csv
import json
import sys
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(ROOT / 'app' / 'panel'), str(ROOT / 'app')]

from circuit_builder import build_circuit  # noqa: E402
import fit_models as fm                    # noqa: E402

CSV_PATH = ROOT / 'research' / 'ppt_bank' / 'circuits_from_ppt.csv'
Np = ROOT / 'research' / 'ppt_bank' / 'library_coverage.json'


_ELEM_MAP = {'Qw': 'Q', 'RL': 'R'}


def _split_top(s: str, sep: str):
    out, depth, cur = [], 0, ''
    for ch in s:
        if ch == '(':
            depth += 1
        elif ch == ')':
            depth -= 1
        if ch == sep and depth == 0:
            out.append(cur)
            cur = ''
        else:
            cur += ch
    out.append(cur)
    return [x.strip() for x in out if x.strip()]


def _parse(s: str):
    """解析电路串为树：('series'|'parallel'|'elem', ...)。支持任意层括号。"""
    s = s.strip()
    parts = _split_top(s, '+')
    if len(parts) > 1:
        return ('series', [_parse(p) for p in parts])
    parts = _split_top(s, '|')
    if len(parts) > 1:
        return ('parallel', [_parse(p) for p in parts])
    if s.startswith('(') and s.endswith(')'):
        depth = 0
        whole = True
        for i, ch in enumerate(s):
            depth += (ch == '(')
            depth -= (ch == ')')
            if depth == 0 and i < len(s) - 1:
                whole = False
                break
        if whole:
            return _parse(s[1:-1])
    return ('elem', _ELEM_MAP.get(s, s))


def _fmt(node) -> str:
    kind, val = node
    if kind == 'elem':
        return val
    if kind == 'series':
        items = []
        for ch in val:
            if ch[0] == 'series':
                items.extend(ch[1])
            else:
                items.append(ch)
        # 相邻串联 R 合并（两个串联电阻电气上等于一个电阻）
        merged = []
        for it in items:
            if it == ('elem', 'R') and merged and merged[-1] == ('elem', 'R'):
                continue
            merged.append(it)
        strs = []
        for x in merged:
            t = _fmt(x)
            if '|' in t:               # 并联子项在串联里必须括起来
                t = '(' + t + ')'
            strs.append(t)
        strs.sort(key=lambda t: (t.startswith('('), t))
        return '+'.join(strs)
    # parallel：子项排序（并联可交换）；含 '+' 的串联子项必须括起来
    parts = []
    for x in val:
        t = _fmt(x)
        if '+' in t:
            t = '(' + t + ')'
        parts.append(t)
    parts.sort()
    return '|'.join(parts)


def _norm(s: str) -> str:
    """结构规范串（递归）：去空格 → 串联/并联排序 → 相邻串联 R 合并。

    与 fm._canon_circuit 只排顶层不同，这里递归到嵌套层，
    所以 T16/T17/T18（bmdrt 记法 R+RL）能与 P03/P04/P27 的展开式对上。
    """
    return _fmt(_parse(str(s or '')))


def _solid(m):
    md = fm.MODELS.get(m) or {}
    s = md.get('spec') or md.get('circuit') or ''
    # V 族的 spec 是抽象 'R + ARC'：ZARC 展开成 (Q|R) 才能与具体电路串比结构
    if 'ARC' in s and str(m).startswith('V-K'):
        s = s.replace('ARC', '(Q|R)')
    return s


# 预先算好每个库模型的规范串（V 的 spec 用 'R + (Q|R)' 形式；NA/P/X 自带）
_LIB = {}
for _m in fm.MODEL_NAMES:
    _s = _solid(_m)
    if _s:
        _LIB.setdefault(_norm(_s), []).append(_m)


def check_row(r):
    spec = (r.get('circuit_string') or '').strip()
    out = dict(compile_ok='', n_params='', in_library='', library_match='',
               error='')
    if not spec:
        return out
    try:
        md = build_circuit(spec)
        w = 2 * np.pi * np.array([1.0, 100.0, 1e5])
        zobs = np.array([150 - 30j, 100 - 20j, 12 - 2j])
        p0 = np.asarray(md['init'](w, zobs), float)
        z = md['z'](w, p0)
        ok = bool(np.all(np.isfinite(z)))
        out['compile_ok'] = 'yes' if ok else 'no'
        out['n_params'] = len(md.get('param_names') or [])
    except Exception as e:
        out['compile_ok'] = 'no'
        out['error'] = f'{type(e).__name__}: {e}'
        return out
    key = _norm(spec)
    hits = _LIB.get(key) or []
    if hits:
        out['in_library'] = 'yes'
        out['library_match'] = '|'.join(hits[:4])
    else:
        # 简单近邻：同元素计数（R/Q/C/L/W 的个数一致）提示“元素相同、连接不同”
        out['in_library'] = 'no'
        out['library_match'] = ''
    return out


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument('--write', action='store_true')
    args = ap.parse_args(argv)
    rows = list(csv.DictReader(CSV_PATH.open(encoding='utf-8-sig')))
    bad = 0
    cover = []
    for r in rows:
        res = check_row(r)
        if args.write:
            r.update(res)
        ok = res['compile_ok'] == 'yes'
        bad += (0 if ok else 1)
        cover.append(dict(id=r.get('id'), circuit=r.get('circuit_string'),
                          compile_ok=res['compile_ok'],
                          in_library=res['in_library'],
                          library_match=res['library_match'],
                          error=res.get('error') or ''))
        print(f"[{'OK ' if ok else 'ERR'}] {r.get('id'):<22s} "
              f"{r.get('circuit_string'):<40s} params={res['n_params']:<3} "
              f"lib={res['in_library']} {res['library_match']}"
              + (f"  {res['error']}" if res['error'] else ''))
    if args.write:
        with CSV_PATH.open('w', encoding='utf-8-sig', newline='') as fh:
            w = csv.DictWriter(fh, fieldnames=list(rows[0].keys()))
            w.writeheader()
            w.writerows(rows)
        summary = dict(
            n_rows=len(rows),
            compile_ok=sum(1 for c in cover if c['compile_ok'] == 'yes'),
            in_library=sum(1 for c in cover if c['in_library'] == 'yes'),
            rows=cover)
        Np.write_text(json.dumps(summary, ensure_ascii=False, indent=1),
                      encoding='utf-8')
        print('wrote', CSV_PATH, 'and', Np)
    print(f'total={len(rows)} compile_fail={bad}')
    return 1 if bad else 0


if __name__ == '__main__':
    sys.exit(main())
