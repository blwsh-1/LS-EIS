# -*- coding: utf-8 -*-
"""Q15：多来源真实谱 shadow 回放与 shadow_scoreboard 落盘闭环验证。

原则（Q15 / Q17 约束）：
  * 不修改 `BMDRT_SCHED` 默认值（仍为 off）；
  * 通过生产公开入口 `fit_engine.fit_spectrum(..., models=['AUTO'])` 在
    `BMDRT_SCHED=shadow` 下运行，而不是旁路直调调度器；
  * 前 24 条额外做无磁盘缓存（cache_dir=''）+ fc.reset() 的 `off` vs `shadow`
    背靠背生产不变量核验（chosen / state / bic / rwp_w / winner / 逐模型 BIC）；
  * 结果经真实 `panel_store.put` 写入独立回放工作区的内容寻址 blob + schema 4
    state.json 索引（绝不触碰 data/workspace 等用户工作区），再用
    `research/tools/shadow_scoreboard.py` 的库函数和子进程 CLI 双路读取核对。

用法：
  runtime/python.exe research/tools/q15_shadow_replay.py --build-sample
  runtime/python.exe research/tools/q15_shadow_replay.py --part 0 --parts 2
  runtime/python.exe research/tools/q15_shadow_replay.py --part 1 --parts 2
  runtime/python.exe research/tools/q15_shadow_replay.py --persist-and-score
"""
from __future__ import annotations

import argparse
import json
import math
import os
import sys
import time
from collections import Counter, defaultdict
from concurrent.futures import ProcessPoolExecutor, as_completed
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
for _p in (str(ROOT / 'app' / 'panel'), str(ROOT / 'app'),
           str(ROOT / 'research' / 'tools')):
    if _p not in sys.path:
        sys.path.insert(0, _p)

BANK = ROOT / 'research' / 'synth_bank'
SAMPLE_JSON = BANK / 'q15_shadow_sample.json'
ROWS_JSON = BANK / 'q15_shadow_replay_rows.json'
WS_DIR = BANK / 'q15_shadow_replay_ws'
OUT_JSON = BANK / 'q15_shadow_scoreboard_result.json'
SEED = 20270102
INV_N = 24


def _fingerprint(f, zre, zim):
    import real_fullpool_audit as A
    return A._fingerprint(f, zre, zim)


def build_sample():
    import numpy as np
    import real_fullpool_audit as A

    items, _ = A._load_all(['real22', 'moo3', '2emc', 'holdout'])
    cand = []
    for it in items:
        if it['kind'] != 'real':
            continue
        grp = str(it.get('origin') or it['source'])
        cand.append(dict(tag=f"{it['source']}:{it['tag']}", group=f"real63:{grp}",
                         source_group=it['source'],
                         f=list(map(float, it['f'])),
                         zre=list(map(float, it['zre'])),
                         zim=list(map(float, it['zim']))))

    # 用户 P4 工作区 4 条真实上传曲线
    p4st = json.loads((ROOT / 'p4_service_home' / 'workspace' / 'state.json').read_text(encoding='utf-8'))
    for rec in (p4st.get('results') or {}).values():
        if not isinstance(rec, dict) or not rec.get('f') or not rec.get('z'):
            continue
        cand.append(dict(tag='P4:' + str(rec.get('name')), group='P4_workspace',
                         source_group='P4_workspace',
                         f=list(map(float, rec['f'])),
                         zre=list(map(float, rec['z'])),
                         zim=list(map(float, rec['zi']))))

    # manifest 分层补充（固定随机种子）
    manifest = json.loads((ROOT / 'research' / 'real_eis' / 'manifest.json').read_text(encoding='utf-8'))['spectra']
    by_src = defaultdict(list)
    for m in manifest:
        by_src[m['source']].append(m)
    for k in by_src:
        by_src[k].sort(key=lambda x: (x['origin_file'], x['id']))

    import random
    rng = random.Random(SEED)
    targets = {
        'zenodo_15795175': ('stride', 26),
        'zenodo_3633835': ('rand', 12),
        'zenodo_15422339': ('rand', 6),
        'zenodo_15528138': ('rand', 6),
        'zenodo_24564758': ('all', 0),
    }
    extra_picked = []
    for src, (mode, n) in targets.items():
        lst = by_src.get(src) or []
        if mode == 'stride' and n < len(lst):
            idxs = [int(round(i * (len(lst) - 1) / float(n - 1))) for i in range(n)]
            picked = [lst[i] for i in sorted(set(idxs))]
        elif mode == 'rand':
            picked = rng.sample(lst, min(n, len(lst)))
        else:
            picked = lst
        for m in picked:
            extra_picked.append((src, m))

    def _read_std(m):
        p = ROOT / 'research' / 'real_eis' / 'standard' / m['path']
        if not p.exists():
            return None
        arr = np.loadtxt(p, delimiter=',', skiprows=1)
        if arr.ndim != 2 or arr.shape[0] < 9:
            return None
        return arr[:, 0].tolist(), arr[:, 1].tolist(), arr[:, 2].tolist()

    seen = set()
    out = []
    n_target_min = 105
    stats = {'manifest_targets': {k: v[1] for k, v in targets.items()}, 'seed': SEED}

    def _try_add(entry):
        f, zr, zi = entry['f'], entry['zre'], entry['zim']
        if not f or len(f) < 9 or len(f) != len(zr) or len(f) != len(zi):
            return False
        fp = _fingerprint(f, zr, zi)
        if fp in seen:
            return False
        seen.add(fp)
        entry['n_freq'] = len(f)
        out.append(entry)
        return True

    for e in cand:
        _try_add(e)
    base_kept = len(out)
    for src, m in extra_picked:
        arr = _read_std(m)
        if arr is None:
            continue
        _try_add(dict(tag=f"manifest:{src}:{m['id']}", group=f"manifest:{src}",
                      source_group=src, f=arr[0], zre=arr[1], zim=arr[2],
                      origin_file=m['origin_file']))
    # 若去重后不足 105，从 15795175 余量按固定步长补足到 ≥105
    if len(out) < n_target_min:
        lst = by_src['zenodo_15795175']
        step = max(1, len(lst) // 150)
        for i in range(0, len(lst), step):
            m = lst[i]
            arr = _read_std(m)
            if arr is None:
                continue
            _try_add(dict(tag=f"manifest:zenodo_15795175:{m['id']}", group='manifest:zenodo_15795175',
                          source_group='zenodo_15795175', f=arr[0], zre=arr[1], zim=arr[2],
                          origin_file=m['origin_file']))
            if len(out) >= n_target_min:
                break

    # 轮询交错各 group，使前 INV_N 条覆盖尽量多来源系列（同时分 part 时也均匀）
    by_grp = defaultdict(list)
    for e in out:
        by_grp[e['group']].append(e)
    interleaved = []
    keys = sorted(by_grp)
    idx = 0
    while True:
        added = False
        for k in keys:
            if idx < len(by_grp[k]):
                interleaved.append(by_grp[k][idx])
                added = True
        if not added:
            break
        idx += 1

    stats['base_real63_plus_P4_kept'] = base_kept
    stats['final_unique_n'] = len(interleaved)
    stats['group_counts'] = dict(Counter(e['group'] for e in interleaved))
    stats['source_group_counts'] = dict(Counter(e['source_group'] for e in interleaved))
    stats['distinct_groups'] = len({e['group'] for e in interleaved})
    SAMPLE_JSON.write_text(json.dumps(dict(stats=stats, items=interleaved), ensure_ascii=False), encoding='utf-8')
    print(json.dumps(stats, ensure_ascii=False, indent=1))


def _clean_json(obj):
    if isinstance(obj, float):
        return obj if math.isfinite(obj) else None
    if isinstance(obj, dict):
        return {k: _clean_json(v) for k, v in obj.items()}
    if isinstance(obj, (list, tuple)):
        return [_clean_json(v) for v in obj]
    return obj


def run_one(task):
    sys.path[:0] = [str(ROOT / 'app' / 'panel'), str(ROOT / 'app')]
    import numpy as np
    import fit_cache as fc
    import fit_engine as fe

    idx, entry = task
    for k in ('OMP_NUM_THREADS', 'OPENBLAS_NUM_THREADS', 'MKL_NUM_THREADS'):
        os.environ[k] = '1'
    os.environ['BMDRT_SEED_MODE'] = 'model'
    f = np.asarray(entry['f'], float)
    zre = np.asarray(entry['zre'], float)
    zim = np.asarray(entry['zim'], float)

    old_dir = os.environ.get('BMDRT_FIT_CACHE_DIR')
    t0 = time.time()
    # 前 INV_N 条做无磁盘缓存 off vs shadow 背靠背不变量检验
    is_inv = (idx < INV_N)
    if is_inv:
        os.environ['BMDRT_FIT_CACHE_DIR'] = ''
        fc.reset()
        os.environ['BMDRT_SCHED'] = 'off'
        r_off = fe.fit_spectrum(f, zre, zim, models=['AUTO'], auto=True)
        w_off = time.time() - t0
        fc.reset()
        t1 = time.time()
        os.environ['BMDRT_SCHED'] = 'shadow'
        r_sh = fe.fit_spectrum(f, zre, zim, models=['AUTO'], auto=True)
        w_sh = time.time() - t1
        os.environ.pop('BMDRT_SCHED', None)
        if old_dir is None:
            os.environ.pop('BMDRT_FIT_CACHE_DIR', None)
        else:
            os.environ['BMDRT_FIT_CACHE_DIR'] = old_dir
        d_off, d_sh = r_off.get('dec') or {}, r_sh.get('dec') or {}
        fits_eq = ({m: (v or {}).get('bic') for m, v in (r_off.get('fits') or {}).items()}
                   == {m: (v or {}).get('bic') for m, v in (r_sh.get('fits') or {}).items()})
        rk_off = [(x or {}).get('model') for x in (d_off.get('ranking') or [])]
        rk_sh = [(x or {}).get('model') for x in (d_sh.get('ranking') or [])]
        prod_same = (r_off.get('chosen') == r_sh.get('chosen')
                     and d_off.get('state') == d_sh.get('state')
                     and d_off.get('winner') == d_sh.get('winner')
                     and d_off.get('dbic') == d_sh.get('dbic')
                     and fits_eq and rk_off == rk_sh)
        inv_rec = dict(prod_same=bool(prod_same), fits_bic_equal=bool(fits_eq),
                       ranking_equal=(rk_off == rk_sh),
                       off_chosen=r_off.get('chosen'), sh_chosen=r_sh.get('chosen'),
                       off_state=d_off.get('state'), sh_state=d_sh.get('state'),
                       off_bic=((r_off.get('fits') or {}).get(r_off.get('chosen')) or {}).get('bic'),
                       wall_off_uncached_s=round(w_off, 2),
                       wall_shadow_total_uncached_s=round(w_sh, 2))
        res = r_sh
        wall = w_sh
    else:
        os.environ.pop('BMDRT_FIT_CACHE_DIR', None)  # 默认磁盘缓存开启（真实面板常态）
        os.environ['BMDRT_SCHED'] = 'shadow'
        try:
            res = fe.fit_spectrum(f, zre, zim, models=['AUTO'], auto=True)
        finally:
            os.environ.pop('BMDRT_SCHED', None)
        wall = time.time() - t0
        inv_rec = None

    dec = res.get('dec') or {}
    rt = dec.get('route') or {}
    fits = res.get('fits') or {}
    fit_compact = {m: dict(bic=(round(float(v['bic']), 3)
                                 if isinstance(v, dict) and v.get('bic') is not None and math.isfinite(v['bic']) else None),
                           rwp_w=v.get('rwp_w') if isinstance(v, dict) else None)
                   for m, v in fits.items() if isinstance(v, dict)}
    # 按 panel_fitjob 落盘结构构造精简结果记录（route 原样带 shadow_sched）
    payload = dict(
        id=f'replay_{idx:03d}', name=entry['tag'], chosen=res.get('chosen') or 'NONE',
        state=dec.get('state'), reason=(dec.get('reason') or '')[:600],
        route=_clean_json(rt), fits=_clean_json(fit_compact),
        coverage=_clean_json(res.get('coverage') or rt.get('coverage')),
        f=[round(x, 6) for x in entry['f'][:5]],
        replay_meta=dict(source_group=entry['source_group'], group=entry['group'],
                         wall_total_s=round(wall, 2), invariant_check=inv_rec),
    )
    sh = rt.get('shadow_sched') if isinstance(rt.get('shadow_sched'), dict) else None
    summary_row = dict(
        idx=idx, tag=entry['tag'], group=entry['group'], source_group=entry['source_group'],
        prod_chosen=res.get('chosen'), prod_state=dec.get('state'),
        prod_bic=payload['fits'].get(res.get('chosen'), {}).get('bic'),
        has_shadow_sched=sh is not None,
        sh_error=(sh.get('error') if sh else 'missing'),
        sh_chosen=(sh.get('chosen') if sh else None), sh_state=(sh.get('state') if sh else None),
        sh_bic=(sh.get('bic') if sh else None),
        same_chosen=(sh.get('same_chosen') if sh else None),
        truncated=(bool(sh.get('truncated')) if sh else None),
        l0_elapsed_s=(sh.get('l0_elapsed_s') if sh else None),
        l1_elapsed_s=(sh.get('l1_elapsed_s') if sh else None),
        sh_total_s=(sh.get('total_s') if sh else None),
        wall_total_s=round(wall, 2),
        invariant=inv_rec,
    )
    return idx, payload, summary_row


def _run_parts(part, parts, workers):
    sample = json.loads(SAMPLE_JSON.read_text(encoding='utf-8'))['items']
    n = len(sample)
    idxs = [i for i in range(n) if i % parts == part]
    rows_all = json.loads(ROWS_JSON.read_text(encoding='utf-8')) if ROWS_JSON.exists() else {}
    todo = [i for i in idxs if str(i) not in rows_all]
    print(f'part {part}/{parts}: {len(todo)} todo of {len(idxs)} (sample total {n})', flush=True)
    t0 = time.time()
    with ProcessPoolExecutor(max_workers=workers) as ex:
        futs = [ex.submit(run_one, (i, sample[i])) for i in todo]
        for k, fu in enumerate(as_completed(futs), 1):
            i, payload, srow = fu.result()
            rows_all[str(i)] = dict(payload=payload, summary=srow)
            ROWS_JSON.write_text(json.dumps(rows_all, ensure_ascii=False), encoding='utf-8')
            inv = srow.get('invariant')
            inv_txt = (f"INV_eq={inv['prod_same']}" if inv else '')
            print(f"[{part}] done {k}/{len(todo)} idx={i} {srow['tag'][:40]} "
                  f"prod={srow['prod_chosen']}/{srow['prod_state']} sh={srow['sh_chosen']}/{srow['sh_state']} "
                  f"same={srow['same_chosen']} w={srow['wall_total_s']}s {inv_txt}", flush=True)
    print(f'part {part} wall {time.time()-t0:.1f}s', flush=True)


def _persist_and_score(workers=1):
    import subprocess
    import panel_store
    import shadow_scoreboard as ss

    rows_all = json.loads(ROWS_JSON.read_text(encoding='utf-8'))
    sample_meta = json.loads(SAMPLE_JSON.read_text(encoding='utf-8'))['stats']
    n_rows = len(rows_all)
    # 重建专属回放工作区的 results 目录（只清理本脚本自己创建的目录内 *.json）
    rdir = WS_DIR / 'results'
    rdir.mkdir(parents=True, exist_ok=True)
    for p in rdir.glob('*.json'):
        p.unlink()
    panel_store.configure(rdir)

    index = {}
    for k in sorted(rows_all, key=lambda x: int(x)):
        rec = rows_all[k]['payload']
        h = panel_store.put(_clean_json(rec))
        index[rec['id']] = dict(_ref=h, id=rec['id'], name=rec['name'],
                               chosen=rec['chosen'], state=rec['state'], stale=None)
    st = dict(schema=4, spectra={}, results=index, trash={}, trash_dropped=0)
    (WS_DIR / 'state.json').write_text(json.dumps(st, ensure_ascii=False, indent=1), encoding='utf-8')

    # 1) 库函数读取（走与面板重启后相同的 blob + state.json 读取）
    lib_res = ss.run(workspace=str(WS_DIR), limit=50)
    # 2) 官方 CLI 子进程读取
    cli_json = str(BANK / 'q15_shadow_scoreboard_cli.json')
    env = dict(os.environ)
    cp = subprocess.run([sys.executable, str(ROOT / 'research' / 'tools' / 'shadow_scoreboard.py'),
                         '--workspace', str(WS_DIR), '--json', cli_json, '--limit', '50'],
                        capture_output=True, text=True, encoding='utf-8', env=env)
    cli_out = json.loads(Path(cli_json).read_text(encoding='utf-8')) if cp.returncode == 0 else None

    # 3) 用原始 summary 明细复核行级一致性（每条的 sh_chosen/sh_bic 与库函数 shadow_row 对齐）
    lib_rows, records_scanned = ss.collect(workspace=str(WS_DIR))
    row_map = {r['tag']: r for r in lib_rows}
    mismatches = []
    inv_rows = [v['summary']['invariant'] for k, v in rows_all.items() if v['summary'].get('invariant')]
    for k, v in rows_all.items():
        sr = v['summary']
        lr = row_map.get(sr['tag'])
        if lr is None:
            mismatches.append((sr['tag'], 'not_in_scoreboard'))
            continue
        exp_delta = (round(float(lr['shadow_bic']) - float(lr['prod_bic']), 2)
                     if lr.get('shadow_bic') is not None and lr.get('prod_bic') is not None else None)
        if (lr.get('shadow_chosen') != sr['sh_chosen'] or lr.get('prod_chosen') != sr['prod_chosen']
                or lr.get('shadow_state') != sr['sh_state'] or lr.get('prod_state') != sr['prod_state']
                or lr.get('bic_delta') != exp_delta):
            mismatches.append((sr['tag'], 'field_mismatch'))

    # 汇总扩展指标（直接调用记分板 shadow_row 保证 bic_dir/state_dir 口径完全一致，
    # 按 8 个物理来源分组）
    def _phys_group(tag):
        for key in ('15422339', '15528138', '15795175', '24564758', '3633835'):
            if key in tag:
                return 'zenodo_' + key
        if tag.startswith('moo3:'):
            return 'MoO3(OER/环氧化)'
        if tag.startswith('2emc:'):
            return '2EMC(电流系列)'
        if tag.startswith('P4:'):
            return 'P4上传工作区'
        return tag

    by_src = defaultdict(list)
    all_sr = [v['summary'] for v in rows_all.values()]
    for k, v in rows_all.items():
        sr = ss.shadow_row(v['payload'])
        by_src[_phys_group(sr['tag'] if 'tag' in sr else v['payload']['name'])].append(sr)
    src_summary = {}
    for g, lst in sorted(by_src.items()):
        ok = [r for r in lst if not r.get('error')]
        n = len(lst)
        sc = sum(1 for r in ok if r['same_chosen'])
        src_summary[g] = dict(
            n=n, same_chosen=sc, same_chosen_pct=(round(100.0 * sc / n, 1) if n else None),
            bic_better=sum(1 for r in ok if r['bic_dir'] == 'better'),
            bic_worse=sum(1 for r in ok if r['bic_dir'] == 'worse'),
            bic_tie=sum(1 for r in ok if r['bic_dir'] == 'same'),
            bic_unknown=n - sum(1 for r in ok if r['bic_dir'] in ('better', 'worse', 'same')),
            state_improve=sum(1 for r in ok if r['state_dir'] == 'improve'),
            state_regress=sum(1 for r in ok if r['state_dir'] == 'regress'),
            need_review=sum(1 for r in lst if r.get('need_review')))

    # 真实面板用户工作区现状扫描（不修改）
    user_ws_scans = {}
    for w in ('data/workspace', 'p4_service_home/workspace', 'app/panel/workspace'):
        ws_abs = str(ROOT / w)
        ures = ss.run(workspace=ws_abs)
        user_ws_scans[w] = dict(records_scanned=ures['summary'].get('records_scanned'),
                                n_shadow_rows=ures['summary'].get('n'),
                                note=ures['summary'].get('note'))

    out = dict(
        meta=dict(sample_stats=sample_meta, rows_saved=n_rows, inv_n_target=INV_N,
                  workspace=str(WS_DIR), note='存量多来源真实谱分层回放（非线上自然新增流量）'),
        scoreboard_lib=lib_res['summary'],
        scoreboard_cli_summary=(cli_out or {}).get('summary'),
        cli_returncode=cp.returncode, cli_stderr=(cp.stderr or '')[-500:],
        records_scanned_lib=records_scanned,
        persistence_checks=dict(
            lib_n_matches_saved=(lib_res['summary'].get('n') == n_rows),
            cli_matches_lib=(cli_out is not None and cli_out.get('summary') == lib_res['summary']),
            dedup_state_index_ok=(records_scanned == n_rows and len(lib_rows) == n_rows),
            field_mismatches=mismatches),
        invariance_checks=dict(
            n=len(inv_rows), all_prod_same=all(r['prod_same'] for r in inv_rows) if inv_rows else None,
            fails=[r for r in inv_rows if not r['prod_same']],
            mean_wall_off_uncached=round(sum(r['wall_off_uncached_s'] for r in inv_rows) / len(inv_rows), 2) if inv_rows else None,
            mean_wall_shadow_total_uncached=round(sum(r['wall_shadow_total_uncached_s'] for r in inv_rows) / len(inv_rows), 2) if inv_rows else None,
        ),
        by_source_group=src_summary,
        wall_replay_total_mean_s=round(sum(r['wall_total_s'] for r in all_sr) / max(len(all_sr), 1), 2),
        user_workspaces_current=user_ws_scans,
    )
    OUT_JSON.write_text(json.dumps(out, ensure_ascii=False, indent=1), encoding='utf-8')
    print(json.dumps(out, ensure_ascii=False, indent=1)[:12000], flush=True)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--build-sample', action='store_true')
    ap.add_argument('--part', type=int, default=0)
    ap.add_argument('--parts', type=int, default=2)
    ap.add_argument('--workers', type=int, default=6)
    ap.add_argument('--persist-and-score', action='store_true')
    ap.add_argument('--rerun-truncated', action='store_true')
    args = ap.parse_args()
    if args.build_sample:
        build_sample()
    elif args.rerun_truncated:
        sample = json.loads(SAMPLE_JSON.read_text(encoding='utf-8'))['items']
        rows_all = json.loads(ROWS_JSON.read_text(encoding='utf-8'))
        todo = [int(k) for k, v in sorted(rows_all.items(), key=lambda kv: int(kv[0]))
                if (v['summary'] or {}).get('truncated')]
        print(f'rerunning {len(todo)} previously L0-truncated spectra with aligned budget', flush=True)
        with ProcessPoolExecutor(max_workers=6) as ex:
            futs = [ex.submit(run_one, (i, sample[i])) for i in todo]
            for fu in as_completed(futs):
                i, payload, srow = fu.result()
                old = rows_all[str(i)]
                assert payload['chosen'] == old['payload']['chosen'], (
                    i, old['payload']['chosen'], payload['chosen'])
                assert srow['prod_bic'] == old['summary']['prod_bic'], (i, 'prod bic changed')
                rows_all[str(i)] = dict(payload=payload, summary=srow)
                print(f"idx={i} {srow['tag'][:44]} new_sh={srow['sh_chosen']}/{srow['sh_state']} "
                      f"trunc={srow['truncated']} l0_s={srow['l0_elapsed_s']}", flush=True)
        ROWS_JSON.write_text(json.dumps(rows_all, ensure_ascii=False), encoding='utf-8')
        # 核对所有非截断谱 L0 是否都已完整评估（shadow claim 无超时未评估）
        non_trunc_l0_incomplete = [
            v['summary']['tag'] for v in rows_all.values()
            if not v['summary']['truncated'] and '未评估 0 个' not in (
                ((v['payload']['route']['shadow_sched'] or {}).get('coverage') or {}).get('claim') or '')]
        print('non-truncated rows still claiming unevaluated:', non_trunc_l0_incomplete, flush=True)
        _persist_and_score()
    elif args.persist_and_score:
        _persist_and_score()
    else:
        _run_parts(args.part, args.parts, args.workers)


if __name__ == '__main__':
    main()
