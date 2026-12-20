# -*- coding: utf-8 -*-
"""上传解析与后台拟合任务：/api/import 单个上传解析、后台拟合执行与结果落盘。

从 server.py 拆出（P1-1 第 4 步，只搬不改）。server.py 显式导入这些名字并沿用原名。
依赖 panel_state（STATE/LOCK/WS/_save_warn/_slim_sig_list/_spec_stats）、
panel_meta（_infer_cond_pot/_infer_current/_derive_ranking）、fit_engine、
spectrum_io 与 circuit_builder；不 import server，不接触 HTTP。
"""
from __future__ import annotations

import base64
import re
import threading
import time
import uuid
from pathlib import Path

import numpy as np

import spectrum_io
from circuit_builder import build_circuit
from fit_engine import fit_spectrum, MODELS
from panel_state import (WS, STATE, LOCK, _save_warn, _slim_sig_list,
                         _spec_stats, _bump_data_rev)
from panel_meta import (_infer_cond_pot, _infer_current, _derive_ranking)

# 自定义电路注册到全局 MODELS 的键名固定为 CUSTOM；用一把锁把「注册→拟合→
# 清理」串起来，避免两个自定义 job 互相覆盖对方的电路串。
CUSTOM_LOCK = threading.Lock()
SAFE = re.compile(r'^[A-Za-z0-9_\-\u4e00-\u9fff\.,\s\(\)\[\]]+$')



def _round_sig(x, sig=6):
    """按有效数字取整。参数跨 1e-12~1e7 量级，固定 6 位小数会把 62 nH 的 L
    显示成 0（看着像「加了 L 但 L=0 还拟合得更好」）。"""
    x = float(x)
    if x == 0.0 or not np.isfinite(x):
        return x
    return float('%.*g' % (sig, x))


def _safe_name(s):
    return bool(SAFE.match(s or '')) and '..' not in (s or '')


def _parse_upload(payload: dict) -> dict:
    """payload: {name, b64, zim_sign, xlsx_sheet, phase_unit} → 解析后的谱。"""
    if not isinstance(payload, dict):
        return {'ok': False, 'error': '上传项格式不正确（必须是对象）'}
    name = payload.get('name') or 'spectrum'
    if not _safe_name(name):
        return {'ok': False, 'error': f'非法文件名：{name}'}
    try:
        raw = base64.b64decode(payload.get('b64') or '')
    except Exception as e:
        return {'ok': False, 'error': f'base64 解码失败：{e}'}
    tmp = WS / ('upload_' + uuid.uuid4().hex[:8] + Path(name).suffix)
    tmp.write_bytes(raw)
    try:
        p = spectrum_io.parse(tmp, sheet=payload.get('xlsx_sheet') or None)
        notes = list(p.notes)
        if p.kind == '|Z|/phase':
            mag, ph = p.v1, p.v2
            # T01 修复：单位判定统一走 spectrum_io.phase_unit（列名标记 >
            # 值域硬规则，判不出报错不猜）。旧判据 `max|ph|<=360 即度制`
            # 把弧度谱（max|ph|≤π）误当角度再 deg2rad 一遍，Zre 偏差可达
            # 数欧姆。payload 可选 phase_unit='deg'/'rad' 显式指定。
            forced = str(payload.get('phase_unit') or '').lower().strip()
            if forced not in ('deg', 'rad'):
                forced = ''
            unit = forced or spectrum_io.phase_unit(ph, p.phase_name)
            if unit is None:
                return {'ok': False,
                        'error': f'相位单位判不出来（列名 {p.phase_name!r} 无 '
                                 f'deg/rad，数值又都 ≤π，度/弧度皆可能）。'
                                 f'请重导并在界面选择相位单位（度/弧度），'
                                 f'或把表头改成 phase_deg / phase_rad。'}
            rad = np.deg2rad(ph) if unit == 'deg' else ph
            zre, zim = mag*np.cos(rad), mag*np.sin(rad)
            src = '（手动指定）' if forced else '（按列名/值域判定）'
            notes.append(f'|Z|/phase → Zre/Zim（相位按{"度" if unit == "deg" else "弧度"}）{src}')
        else:
            zre, zim = p.v1, p.v2
        # 自动判号与 dmdrt/bm_real.load_spectrum 同口径：
        # Im Z 几乎全为正（>=98%）说明导出的是 -Im 绘图量，取共轭还原。
        raw_sign = payload.get('zim_sign', 'auto')
        finite = np.isfinite(zim)
        pos_frac = float(np.mean(zim[finite] > 0)) if finite.any() else 0.0
        if raw_sign in ('auto', '', None, 0, '0'):
            sign = -1 if pos_frac >= 0.98 else 1
            notes.append(f'自动判号：Im>0 占 {pos_frac:.0%} → '
                         + ('取反（原列为 −Z"）' if sign == -1 else '保持原符号'))
        else:
            try:
                sign = int(raw_sign)
            except (TypeError, ValueError):
                sign = 1
            if sign not in (1, -1):
                sign = 1
            notes.append('手动指定虚部符号' + ('（取反）' if sign == -1 else ''))
        z = zre + 1j*zim*sign
        ok = np.isfinite(p.f).all() and np.isfinite(z.real).all() and np.isfinite(z.imag).all()
        if not ok or len(p.f) < 4 or np.any(p.f <= 0):
            return {'ok': False, 'error': '频率/阻抗含非有限值或频点不足 4 个'}
        # T13：重复频率点在这里合并，和 bm_real / fit_store 同口径（组内取平均）。
        # 以前面板只 argsort，重复点按两次权重进残差，同一份文件在面板与命令行
        # 结果不同，且界面上完全看不出来。合并放在原始校验之后：先按文件本身的
        # 点数判"够不够"，再合并；合并后不够 4 点时单独报，别混成"频点不足"。
        p.f, zre, zim, _dup = spectrum_io.merge_duplicate_freq(p.f, zre, zim)
        if _dup['dup_groups']:
            notes.append(f"重复频率点 {_dup['dup_groups']} 组"
                         f"（合并 {_dup['merged_points']} 点）已按 bm_real "
                         f"同口径取平均")
            if p.f.size < 4:
                return {'ok': False,
                        'error': f'合并 {_dup["merged_points"]} 个重复频率点后'
                                 f'只剩 {p.f.size} 点，至少要 4 个'}
            z = zre + 1j*zim*sign
        # T12：去重判定、stem 冲突判定、写入必须在同一把锁里完成。
        # 旧写法是「锁内查重 → 出锁算 key → 再进锁写入」，两个同名不同内容的
        # 请求会各自看到 stem 不存在、算出同一个 key，后写的静默覆盖先写的。
        cond0, pot0 = _infer_cond_pot(name)
        cur0 = _infer_current(name)
        stem = Path(name).stem
        rec_common = dict(name=name, f=p.f.tolist(), zre=z.real.tolist(),
                          zim=z.imag.tolist(), kind=p.kind, sign=sign,
                          notes=notes, condition=cond0,
                          current_mA=(float(cur0) if np.isfinite(cur0) else None),
                          potential_V=(float(pot0) if np.isfinite(pot0) else None))
        _spec_stats(rec_common)
        data_hash = rec_common['data_hash']
        with LOCK:
            dup = next((sid for sid, s in STATE['spectra'].items()
                        if s.get('data_hash') == data_hash), None)
            if dup:
                return {'ok': True, 'id': dup, 'duplicate': True,
                        'notes': notes + ['内容重复，已跳过（沿用首次导入）']}
            key = stem
            while key in STATE['spectra']:
                key = f'{stem}_{uuid.uuid4().hex[:4]}'
            rec = dict(rec_common, id=key)
            STATE['spectra'][key] = rec
        sw = _save_warn()
        return {'ok': True, 'id': key, 'n': rec['n'], 'notes': notes,
                **({'persist_error': sw} if sw else {})}
    except Exception as e:
        return {'ok': False, 'error': f'{type(e).__name__}: {e}'}
    finally:
        try: tmp.unlink()
        except Exception: pass


def _run_fit(job_id, ids, models, n_starts, auto, engine='ls', bayes=None,
             allow_extrapolate=False, custom=None):
    if custom and engine == 'bayes':
        # 贝叶斯走 bm_top.fit_topo，直接吃电路串，不需要往 MODELS 里注册；
        # 注册了反而会和 CUSTOM_LOCK 抢同一把锁。
        _run_fit_inner(job_id, ids, models, n_starts, auto, engine, bayes,
                       allow_extrapolate, custom_spec=custom['spec'])
        return
    if custom:
        # 自定义电路：临时注册成 MODELS['CUSTOM']，整轮拟合持锁，结束后删除。
        with CUSTOM_LOCK:
            MODELS['CUSTOM'] = build_circuit(
                custom['spec'], description='自定义电路',
                n_max=float(custom.get('n_max', 1.0)),
                neg_r=bool(custom.get('neg_r', False)))
            try:
                _run_fit_inner(job_id, ids, models, n_starts, auto, engine,
                               bayes, allow_extrapolate,
                               custom_spec=custom['spec'])
            finally:
                MODELS.pop('CUSTOM', None)
        return
    _run_fit_inner(job_id, ids, models, n_starts, auto, engine, bayes,
                   allow_extrapolate)


def _run_fit_inner(job_id, ids, models, n_starts, auto, engine='ls', bayes=None,
                   allow_extrapolate=False, custom_spec=None):
    cancelled = False
    # 谱内子进度回调：拟合线程每跑完一个起点就调一次，直接写进 job。
    # 以前前端只能拿「完成几条」，单条谱跑十几秒时进度条只能靠固定节拍的
    # 假爬升顶着（400 ms 涨 0.5%），看着像卡死；现在有真值了。
    # 只在变化够大时才写，避免几千次起点把 LOCK 抢得太频繁。
    _prog_state = {'last': -1.0}

    def _progress(frac, model='', k=0, kt=0):
        try:
            f = float(frac)
        except (TypeError, ValueError):
            return
        if model and _prog_state['last'] >= 0 and f - _prog_state['last'] < 0.01 \
                and f < 1.0:
            return
        _prog_state['last'] = f
        with LOCK:
            j = STATE['jobs'].get(job_id)
            if j is not None:
                j['sub'] = round(f, 4)
                j['cur_model'] = str(model or '')
                j['cur_start'] = int(k)
                j['cur_starts'] = int(kt)
                j['updated'] = time.time()

    try:
        with LOCK:
            STATE['jobs'][job_id]['state'] = 'running'
            STATE['jobs'][job_id]['total'] = len(ids)
        done = []
        for i, sid in enumerate(ids):
            # 取消只在**谱与谱之间**生效：单条谱内部的 LS 多起点 / NUTS 采样
            # 没有中断点，硬杀会留下半截结果。所以这里查到标志就停在这一条
            # 之前，已完成的结果原样保留，done 报实际完成数而不是 total。
            with LOCK:
                if STATE['jobs'][job_id].get('cancel'):
                    cancelled = True
            if cancelled:
                break
            with LOCK:
                rec = STATE['spectra'].get(sid)
            if rec is None:
                continue
            # 每条谱开始时把子进度清零，前端 (done+sub)/total 才连续
            _prog_state['last'] = -1.0
            with LOCK:
                j = STATE['jobs'].get(job_id)
                if j is not None:
                    j['sub'] = 0.0
                    j['cur_model'] = ''
                    j['cur_start'] = 0
                    j['cur_starts'] = 0
            try:
                _mask = rec.get('mask') or []
                # T05–T07：记录启动时的输入版本（数据 hash + mask）。完成时
                # 谱已删 → 丢弃不写回；输入变了 → 写回但标过期，不伪装成
                # 当前谱的结果。
                _dh0 = rec.get('data_hash') or ''
                out = fit_spectrum(np.array(rec['f']), np.array(rec['zre']),
                                   np.array(rec['zim']), models=models,
                                   n_starts=n_starts, auto=auto,
                                   engine=engine, bayes=bayes,
                                   allow_extrapolate=allow_extrapolate,
                                   custom=custom_spec, mask=_mask,
                                   progress=_progress)
                fit_rows, zfits, zfits_plot = [], {}, {}
                # 密网格出图：最小二乘的 zmodel 只算在实测频点上，61 个点连成
                # 折线看着"不平滑"（不是模型问题，是画法问题）。这里在频窗内重采样
                # 1200 点，图线才顺；数据点仍用原始频率。
                # 400 点不够：logspace 按频率均匀，而 Nyquist 弧长在低频端急剧
                # 增大（0.7V 弧尾未闭合时尤甚），0.1–0.13 Hz 只剩几个点、单段
                # 弧长上百 Ω，图上仍看得出折角。1200 点把该段压到 ~25 Ω/段。
                _f = np.asarray(rec['f'], float)
                fplot = np.logspace(np.log10(_f.min()), np.log10(_f.max()), 1200)
                for m, r in out['fits'].items():
                    zm = r.get('zmodel')
                    if zm is not None:
                        zfits[m] = [np.asarray(zm).real.tolist(),
                                    np.asarray(zm).imag.tolist()]
                    zm_plot = r.get('zmodel_plot')
                    if zm_plot is None and r.get('p') is not None and m in MODELS:
                        try:
                            zm_plot = MODELS[m]['z'](2*np.pi*fplot,
                                                     np.asarray(r['p'], float))
                        except Exception:
                            zm_plot = None
                    if zm_plot is not None:
                        # 密网格只是画图用的派生曲线：按 6 位有效数字存，
                        # 避免每条结果把 state.json 撑大数 MB（详见 _slim_sig_list）
                        zfits_plot[m] = [
                            _slim_sig_list(np.asarray(zm_plot).real),
                            _slim_sig_list(np.asarray(zm_plot).imag)]
                    row = dict(model=m, rmse=round(r['rmse'], 5),
                               # 独立参数个数：直接数优化向量，比事后从 params
                               # 猜（里面混着元信息与别名）可靠得多
                               k=(int(np.size(r['p'])) if r.get('p') is not None
                                  else None),
                               bic=(None if r.get('bic') is None else round(r['bic'], 2)),
                               rwp=(round(float(r['rwp']), 3)
                                    if isinstance(r.get('rwp'), (int, float))
                                    and np.isfinite(r['rwp']) else None),
                               rwp_w=(round(float(r['rwp_w']), 3)
                                      if isinstance(r.get('rwp_w'), (int, float))
                                      and np.isfinite(r['rwp_w']) else None),
                               acf=(round(float(r['acf']), 3)
                                    if isinstance(r.get('acf'), (int, float))
                                    and np.isfinite(r['acf']) else None),
                               # 低/中/高三段相对残差（fit_engine._band_resid）。
                               # 这里是逐字段挑选，漏掉就整列显示「—」——旧结果
                               # 没有这个键，下面 _cand_rows 会拿 zfits 现算兜底。
                               band=(r.get('band') or None),
                               params={k: _round_sig(v) if isinstance(
                                   v, (int, float, np.floating)) else v
                                       for k, v in r['params'].items()},
                               # 参数可信度：相对标准误（±值）与相关性最强的一对。
                               # 决策门看前者，后者只作解释（RQ 元件天生高相关）。
                               rel_se=({k: round(float(v), 4) for k, v
                                        in (r.get('rel_se') or {}).items()}
                                       or None),
                               corr_top=(list(r['corr_top'][:2])
                                         + [round(float(r['corr_top'][2]), 4)]
                                         if r.get('corr_top') else None),
                               # T02：优化器状态（LS 候选才有）。未收敛候选在
                               # decide 里已判剔除，这里把 status/nfev/消息一并
                               # 落盘，界面、快照、导出都能看到终止原因。
                               opt=(r['opt'] if isinstance(r.get('opt'), dict)
                                    else None),
                               # T03：贝叶斯候选的采样诊断随结果行落盘
                               # （ranking 里已有 sample_verdict，这里保留
                               # 原始数值供导出与追溯）。
                               rhat_max=(float(r['rhat_max'])
                                         if isinstance(r.get('rhat_max'),
                                                       (int, float))
                                         and np.isfinite(r['rhat_max'])
                                         else None),
                               ess_min=(float(r['ess_min'])
                                        if isinstance(r.get('ess_min'),
                                                      (int, float))
                                        and np.isfinite(r['ess_min'])
                                        else None),
                               divergences=(int(r['divergences'])
                                            if isinstance(r.get('divergences'),
                                                          (int, float))
                                            else None),
                               bayes_notes=(list(r.get('bayes_notes') or [])
                                            or None))
                    fit_rows.append(row)
                cm = out['chosen']
                zfit = (out['fits'][cm]['zmodel'] if cm else None)
                with LOCK:
                    # T05–T07：完成时先对版本。谱已被删除/清空 → 直接丢弃
                    # （不重建孤立结果）；数据或 mask 变了 → 结果仍落盘但
                    # 标 stale，不伪装成当前输入算出的结果。
                    _cur = STATE['spectra'].get(sid)
                    if _cur is None:
                        STATE['jobs'][job_id]['errors'].append(
                            f'{sid}: 结果已丢弃（谱在拟合期间被删除）')
                        continue
                    # 条件/电位取完成时的当前谱：拟合期间用户改过分组
                    # （/api/set_condition）时，结果不能还挂着旧条件名。
                    cond_inf, pot_inf = _infer_cond_pot(
                        _cur.get('name', rec['name']))
                    cond_use = _cur.get('condition') or cond_inf
                    pot_use = _cur.get('potential_V')
                    if pot_use is None or not np.isfinite(pot_use):
                        pot_use = pot_inf
                    _stale = ''
                    if (_cur.get('data_hash') or '') != _dh0:
                        _stale = '谱数据在拟合期间被替换（快照加载/重新导入）'
                    _mask_now = list(_cur.get('mask') or [])
                    if not _stale and _mask_now != list(_mask):
                        _n = len(_mask_now)
                        _stale = (f'坏点在拟合期间已改为 {_n} 个'
                                  f'（本结果按 {len(_mask)} 个坏点计算）')
                    STATE['results'][sid] = dict(
                        id=sid, name=_cur.get('name', rec['name']),
                        chosen=cm or 'NONE',
                        stale=_stale or None,
                        stale_mask=list(_mask_now),
                        condition=cond_use,
                        current_mA=(None if rec.get('current_mA') is None
                                    else round(float(rec['current_mA']), 4)),
                        potential_V=(None if pot_use is None or not np.isfinite(pot_use)
                                     else round(float(pot_use), 4)),
                        reason=(('已屏蔽 %d 个坏点；' % len(_mask)) if _mask
                                else '') + out['dec']['reason'],
                        nmask=len(_mask),
                        winner=out['dec']['winner'],
                        style=out['dec'].get('style'),
                        pruned=(out['dec'].get('pruned') or []),
                        # dbic=top1−top2；dbic_chosen=采纳者比全池最优差多少
                        dbic_chosen=(None if out['dec'].get('dbic_chosen') is None
                                     else round(float(out['dec']['dbic_chosen']), 2)),
                        dbic=(None if out['dec'].get('dbic') is None else
                              (round(float(out['dec']['dbic']), 2)
                               if np.isfinite(out['dec']['dbic']) else None)),
                        adopt=(out['dec'].get('adopt') or None),
                        # 结果四态（纯展示层）：A 唯一可采纳 / B 多候选等价 /
                        # C 拟合最优但不可采纳 / D 模型库无法解释。
                        # admissible=过数值硬门的候选，equivalent=与 chosen 的
                        # |ΔBIC|<6 的等价候选，unsampled_families=本次未采样的族。
                        state=out['dec'].get('state'),
                        state_label=out['dec'].get('state_label'),
                        state_note=out['dec'].get('state_note'),
                        admissible=(list(out['dec'].get('admissible') or [])),
                        equivalent=(list(out['dec'].get('equivalent') or [])),
                        unsampled_families=(list(
                            out['dec'].get('unsampled_families') or [])),
                        # 指纹路由（AUTO 族）过程记录：首轮候选、flags、是否扩池
                        # 与扩池原因；普通手动选族时为 None。
                        route=(out['dec'].get('route') or None),
                        # 低频可靠性只读诊断（2026-12-09）：reliable/near_edge/
                        # extrapolated，不参与判型，仅提示参数是否靠外推。
                        low_f_reliability=out['dec'].get('low_f_reliability'),
                        Rs_hf=round(out['Rs_hf'], 4),
                        Rpol=round(out['Rpol'], 4),
                        f_peak=round(out['f_peak'], 4),
                        ranking=(out['dec'].get('ranking')
                                 or _derive_ranking(fit_rows, cm)),
                        fits=fit_rows, f=out['f'].tolist(),
                        z=out['z'].real.tolist(), zi=out['z'].imag.tolist(),
                        # 全量数组（含被屏蔽的点，导入序）：画图用——屏蔽点要
                        # 以空心圈出现在原位，不能因为拟合滤掉就消失
                        f_all=[float(v) for v in rec['f']],
                        z_all=[float(v) for v in rec['zre']],
                        zi_all=[float(v) for v in rec['zim']],
                        zfit=(zfit.real.tolist() if zfit is not None else []),
                        zifit=(zfit.imag.tolist() if zfit is not None else []),
                        zfits=zfits, zfits_plot=zfits_plot,
                        fplot=_slim_sig_list(
                            out['fplot'] if out.get('fplot') is not None
                            else fplot))
                # 每落一条结果立即递增数据版本并清缓存（不等整批作业结束）：
                # 后台拟合进行中刷新界面也能看到新结果的图，旧缓存不会串用。
                _bump_data_rev()
                done.append(sid)
            except Exception as e:
                # 报错只留一句 type+msg 时，用户拿到 "ImportError: cannot
                # import name 'convert_to_dataset' from 'arviz.data'" 也无从
                # 下手。把 traceback 末几帧（文件:行号 的函数名）一并记下，
                # 不改变对外的失败语义，只加定位信息。
                import traceback as _tb
                _frames = [f"{Path(fr.filename).name}:{fr.lineno} {fr.name}"
                           for fr in _tb.extract_tb(e.__traceback__)
                           if 'site-packages' not in fr.filename][-4:]
                with LOCK:
                    STATE['jobs'][job_id]['errors'].append(
                        f'{sid}: {type(e).__name__}: {e}'
                        + (f"（{' ← '.join(_frames)}）" if _frames else ''))
            with LOCK:
                STATE['jobs'][job_id]['done'] = i+1
                STATE['jobs'][job_id]['current'] = sid
                # 本条已完成：子进度归零，否则前端会看到 (done+1)/total 之后再
                # 叠一条旧的 sub，直接越过下一条谱的进度
                STATE['jobs'][job_id]['sub'] = 0.0
                STATE['jobs'][job_id]['cur_model'] = ''
        with LOCK:
            STATE['jobs'][job_id].update(
                state=('cancelled' if cancelled else 'done'),
                sub=0.0, cur_model='',
                done=(len(done) if cancelled else len(ids)),
                finished=time.time(), results=done,
                cancelled=bool(cancelled))
        if cancelled:
            with LOCK:
                STATE['jobs'][job_id]['errors'].append(
                    f'已取消：完成 {len(done)}/{len(ids)} 条（'
                    f'单条谱内部不可中断，停在当前谱之前）')
        sw = _save_warn()
        if sw:
            with LOCK:
                STATE['jobs'][job_id]['errors'].append(
                    f'状态持久化失败（重启后会丢）：{sw}')
    except Exception as e:
        with LOCK:
            STATE['jobs'][job_id].update(state='error',
                                         errors=[f'{type(e).__name__}: {e}'])
