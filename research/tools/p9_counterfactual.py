# -*- coding: utf-8 -*-
"""P9 反事实回放：噪声估计器 × 乘子 × 残差结构否决 × 联合决策表（只读，不重跑拟合）。

数据来源（均为既有离线拟合产物，脚本不调用 fit_spectrum）：
  route_auto_synth140.json      基线生产 AUTO 结果（首轮状态/首轮 Rwp/是否扩池/终值/耗时）
  routing_eval_140_v2.json      oracle rwp（UNION14 全拟合）与有效样本标记（oracle_ok）
  p9_first_round_struct.json    首轮残差结构指标（acf/band_max/trend/run，旧 d2 噪声估计）
  p9_noise_proto.json           d2 与局域二次(实部)噪声估计 loc
  oracle_fits_140.json          UNION14 逐模型 rwp/bic/hard（新触发扩池的近似终值）

决策表（候选生产方案，见 P9 任务书 §3）：
  1. 首轮状态 C/D/未知或 Rwp 缺失                       → 必扩池（硬条件，不放松）
  2. 首轮 Rwp > max(k·noise_loc, 0.5)                   → 扩池
  3. 首轮状态 A 且 残差结构否决命中                     → 扩池（A 态早停的否决条件）
  4. 首轮状态 B 且 残差结构否决命中                     → 扩池（B 不享受 A 态早停）
  5. 其余（A 干净；或 B 未超阈值且干净）               → 不扩池，提前停止
残差结构否决（任一命中即否决，阈值取首轮拟合后 chosen 候选的残差）：
  acf   >= 0.60   （实/虚残差滞后 1–5 最大自相关，弧形/系统性残余）
  bmr   >= 2.2    （低/中/高三分位带相对 RMS 最大值 / 局域二次噪声估计）
  trend >= 0.30   （相对残差与 log10 f 的 |相关|，单调系统趋势）
  run   >= 0.25   （实部相对残差最长同号段占点数比，连续同向偏差）
"""
import json
from pathlib import Path
import numpy as np

ROOT = Path(__file__).resolve().parents[2]
B = ROOT / 'research' / 'synth_bank'

# 残差结构否决默认阈值（由 140 合成 + 20 缺口 + 22 真实首轮数据校准，见任务书 §3.3）
VETO_ACF = 0.60
VETO_BMR = 2.2
VETO_TREND = 0.30
VETO_RUN = 0.25


def load():
    r = json.loads((B / 'route_auto_synth140.json').read_text(encoding='utf-8'))
    ev = {x['id']: x for x in json.loads(
        (B / 'routing_eval_140_v2.json').read_text(encoding='utf-8'))['rows']}
    st = json.loads((B / 'p9_first_round_struct.json').read_text(encoding='utf-8'))
    npz = json.loads((B / 'p9_noise_proto.json').read_text(encoding='utf-8'))
    of = json.loads((B / 'oracle_fits_140.json').read_text(encoding='utf-8'))
    rows = {}
    for k, v in r.items():
        if st.get(k, {}).get('kind') != 'synth':
            continue
        b = (st[k].get('band') or {})
        vals = [x for x in b.values() if x is not None]
        rows[k] = dict(id=k, route=v['route'], state=v['state'],
                       chosen=v['chosen'], rwp=v['rwp_w_chosen'],
                       first_state=v['route'].get('first_state'),
                       first_rwp=v['route'].get('first_rwp'),
                       first_chosen=st[k]['chosen'],
                       oracle=ev[k]['oracle'], oracle_ok=ev[k]['oracle_ok'],
                       oracle_model=ev[k]['oracle_model'],
                       noise_true=ev[k]['noise_true'],
                       d2=npz[k]['d2'], loc=npz[k]['loc'],
                       acf=st[k]['acf'], bmr=st[k]['band_max_ratio'],
                       bmr_loc=(round(max(vals) / max(npz[k]['loc'], 1e-9), 2)
                                if vals else None),
                       trend=st[k]['trend'], run=st[k]['run'],
                       t_first=st[k]['secs'], t_full=v['secs'])
    return rows, of


def tol(oracle):
    """有效性容差（比 routing_v2 的 pool_ok 更宽：1.5×/ +0.5；routing_v2 是 1.1×/+0.1）。"""
    return max(1.5 * oracle, oracle + 0.5)


def strict_ok(rwp, oracle):
    """routing_v2 原口径：≤ max(1.10×oracle, oracle+0.10)。"""
    return rwp is not None and oracle is not None and rwp <= max(
        1.10 * oracle, oracle + 0.10)


def oracle_best(of, k):
    """UNION14 内可过关（无 hard）候选的最小 rwp 与模型名（≈新触发扩池可达到值）。"""
    fits = of.get(k, {}).get('fits') or {}
    best = None
    bm = None
    for mm, v in fits.items():
        if not isinstance(v, dict) or v.get('rwp_w') is None or v.get('hard'):
            continue
        if best is None or v['rwp_w'] < best:
            best, bm = float(v['rwp_w']), mm
    return best, bm


def veto(m, acf=VETO_ACF, bmr=VETO_BMR, tr=VETO_TREND, run_=VETO_RUN):
    """残差结构否决：返回命中的指标名列表（空 = 干净）。"""
    hit = []
    if m.get('acf') is not None and m['acf'] >= acf:
        hit.append('acf')
    if m.get('bmr_loc') is not None and m['bmr_loc'] >= bmr:
        hit.append('bmr')
    if m.get('trend') is not None and m['trend'] >= tr:
        hit.append('trend')
    if m.get('run') is not None and m['run'] >= run_:
        hit.append('run')
    return hit


def decide(m, k, est='loc', vkw=None, use_veto=True):
    """联合决策表：返回 (是否扩池, 原因标签)。"""
    ne = m[est] if isinstance(est, str) else est
    thr = max(k * ne, 0.5)
    st = m['first_state']
    rw = m['first_rwp']
    if st in ('C', 'D', None) or rw is None:
        return True, 'hard'
    if rw > thr:
        return True, 'rwp'
    if use_veto and veto(m, **(vkw or {})):
        return True, 'veto'
    return False, 'stop'


def evaluate(rows, of, k=1.5, est='loc', vkw=None, use_veto=True):
    """回放决策表，返回统计（含 S119/S121、丢失的实质增益、近似耗时）。"""
    med_inc = float(np.median([
        m['t_full'] - m['t_first'] for m in rows.values()
        if m['route']['escalated']]))
    out = dict(esc=0, add=[], drop=[], lost_gain=[], vfail=0, vfail_strict=0,
               valid=0, t_mean=0.0, s119=None, s121=None, reasons={})
    t = 0.0
    for rid, m in rows.items():
        esc, why = decide(m, k, est, vkw, use_veto)
        out['reasons'][why] = out['reasons'].get(why, 0) + 1
        out['esc'] += int(esc)
        base = m['route']['escalated']
        if esc and not base:
            out['add'].append(rid)
        if base and not esc:
            out['drop'].append(rid)
            ob = m['union_best']
            if (ob is not None and m['first_rwp']
                    and ob <= 0.85 * m['first_rwp']):
                out['lost_gain'].append((rid, round(m['first_rwp'], 3),
                                         round(ob, 3)))
        if m['oracle_ok']:
            out['valid'] += 1
            fin = (m['first_rwp'] if not esc
                   else (m['rwp'] if base else m['union_best']))
            if fin is None or fin > tol(m['oracle']):
                out['vfail'] += 1
            if not strict_ok(fin, m['oracle']):
                out['vfail_strict'] += 1
        t += m['t_first'] + (med_inc if esc else 0.0)
        if rid.startswith('S119_'):
            out['s119'] = esc
        if rid.startswith('S121_'):
            out['s121'] = esc
    out['t_mean'] = round(t / max(len(rows), 1), 1)
    out['add'] = len(out['add'])
    out['drop'] = len(out['drop'])
    return out


if __name__ == '__main__':
    rows, of = load()
    for m in rows.values():
        ob, _ = oracle_best(of, m['id'])
        m['union_best'] = ob
    res = {}
    print('== 1) 估计器 × 乘子（不启用残差否决，即现有 need_escalate 口径）==')
    print('%-4s %-4s %4s %4s %4s %4s %5s %6s %6s %6s %s' % (
        'est', 'k', 'esc', 'add', 'drop', 'vfail', 'vstr', 't', 'S119', 'S121', 'lost_gain'))
    for est in ('d2', 'loc'):
        for k in (0.95, 1.10, 1.25, 1.50):
            o = evaluate(rows, of, k, est, use_veto=False)
            res['grid_%s_%.2f' % (est, k)] = o
            print('%-4s %.2f %4d %4d %4d %4d %5d %6.1f %6s %6s %s' % (
                est, k, o['esc'], o['add'], o['drop'], o['vfail'],
                o['vfail_strict'], o['t_mean'], o['s119'], o['s121'],
                o['lost_gain']))
    print('\n== 2) loc + 残差否决（联合决策表）==')
    print('%-5s %4s %4s %4s %4s %5s %6s %6s %6s %s' % (
        'k', 'esc', 'add', 'drop', 'vfail', 'vstr', 't', 'S119', 'S121', 'lost_gain'))
    for k in (0.95, 1.10, 1.25, 1.35, 1.40, 1.45, 1.50, 1.55):
        o = evaluate(rows, of, k, 'loc', use_veto=True)
        res['jt_loc_%.2f' % k] = o
        print('%.2f %4d %4d %4d %4d %5d %6.1f %6s %6s %s' % (
            k, o['esc'], o['add'], o['drop'], o['vfail'], o['vfail_strict'],
            o['t_mean'], o['s119'], o['s121'], o['lost_gain']))
    print('\n== 3) 否决阈值敏感性（k=1.40）==')
    for (a, b, t, r) in ((0.55, 2.0, 0.25, 0.22), (0.60, 2.2, 0.30, 0.25),
                         (0.65, 2.5, 0.30, 0.28), (0.70, 3.0, 0.35, 0.30)):
        o = evaluate(rows, of, 1.40, 'loc', dict(acf=a, bmr=b, tr=t, run_=r),
                     use_veto=True)
        res['veto_%.2f_%.1f_%.2f_%.2f' % (a, b, t, r)] = o
        print('acf>=%.2f bmr>=%.1f tr>=%.2f run>=%.2f: esc=%d add=%d drop=%d vfail=%d vstr=%d t=%.1f lost=%s'
              % (a, b, t, r, o['esc'], o['add'], o['drop'], o['vfail'],
                 o['vfail_strict'], o['t_mean'], o['lost_gain']))
    (B / 'p9_counterfactual.json').write_text(
        json.dumps(res, ensure_ascii=False, indent=1), encoding='utf-8')
    print('\nwrote', B / 'p9_counterfactual.json')
