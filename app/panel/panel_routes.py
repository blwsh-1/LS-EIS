# -*- coding: utf-8 -*-
"""HTTP 路由处理函数：GET/POST 端点实现、会话快照/回收站/页脚辅助。

从 server.py 的 Handler.do_GET / do_POST 的 if 分支搬出（P1-1 第 4 步路由表化，只搬不改）。
server.py 用 _GET_ROUTES / _POST_ROUTES 路由表分发到这些函数；每个 handler 签名
`(h, u, q, body)`：h 是 Handler 实例，u 是 urlparse 结果，q 是 parse_qs 结果，
body 对 GET 为 None、对 POST 为原始请求体 bytes。

不 import server：关闭服务需要的线程服务器句柄由 server.main 通过 set_server() 注入。
"""
from __future__ import annotations

import json
import os
import re
import threading
import time
import uuid
from pathlib import Path
from urllib.parse import parse_qs

import numpy as np

import spectrum_io
from circuit_builder import build_circuit
from fit_engine import (MODEL_NAMES, MODEL_DESC, MODELS,
                        FAMILY_MODELS, FAMILY_LABELS, FAMILY_VISIBLE,
                        expand_models, adopt_note, mid_flank_note,
                        result_state)
from panel_state import (
    _HOME, WS, SNAP_DIR, SNAP_PREFIX, SNAP_RE,
    STATE, LOCK, TRASH_MAX,
    _save_warn, _spectrum_arrays_ok, _spec_stats,
    _normalize_diffusion_bmd, _snap_check_spectra, _finite,
    _strip_plot_curves, _rebuild_plot_curves, _slim_plot_curves,
    _data_rev, SPEC_META_FIELDS, SPEC_META_NUMERIC, _ensure_spec_meta,
)
from panel_cache import PLOT_CACHE, CALC_CACHE
from panel_meta import (
    _canon_cond, _infer_current, _rpol_01hz, _result,
    _adopt_of, _adopt_of_memo, _ADOPT_MEMO,
    _cand_rows, _kk_analyze, _drt_sanitize,
)
from panel_plot import _make_plot
from panel_fitjob import _parse_upload, _run_fit, _safe_name

PANEL = Path(__file__).resolve().parent

# 关闭服务用的后台线程服务器句柄：server.main 通过 set_server() 注入，
# 避免本模块反向 import server。值为 None 时 /api/shutdown 安全跳过。
_SERVER = None


def set_server(srv):
    global _SERVER
    _SERVER = srv


# 会话快照落盘互斥：同一秒内并发保存会算出同一个文件名/同一个 .tmp；
# 只锁落盘（不锁整个请求），快照序列化在锁外完成。
_SNAP_LOCK = threading.Lock()
#: 任务历史保留上限（只算已结束的）。运行中/排队的一条都不删（T17）。
MAX_JOBS = 200
_JOB_LIVE = ('queued', 'running')


def _cache_json(obj):
    """缓存键里的参数规范化：key 顺序无关、非字符串/NaN 不炸。"""
    try:
        return json.dumps(obj, sort_keys=True, ensure_ascii=False,
                          separators=(',', ':'), default=str)
    except Exception:
        return repr(sorted((obj or {}).items()))


# --------------------------------------------------------------------------
# 会话快照：谱 + 结果原样写 JSON，默认落 results/，可整包回灌。
# 文件名带时间/谱数/结果数，列表接口只读文件名，不必每次解析几十 MB 的 JSON。
# --------------------------------------------------------------------------
def _snapshot_payload():
    with LOCK:
        spectra = dict(STATE['spectra'])
        # 派生绘图曲线不写进快照（与 state.json 同口径）：载入时重建；
        # 一份快照通常因此小 4/5。
        results = _strip_plot_curves(dict(STATE['results']))
    return {'format': 'eis-session', 'version': 1,
            'saved_at': time.strftime('%Y-%m-%d %H:%M:%S'),
            'n_spectra': len(spectra), 'n_results': len(results),
            'spectra': spectra, 'results': results}


def _snap_name(nsp, nres):
    return (f'{SNAP_PREFIX}{time.strftime("%Y%m%d_%H%M%S")}'
            f'_{nsp}sp_{nres}res.json')


def _snap_dirs():
    """扫描的快照目录：SNAP_DIR 优先，其次旧口径 <数据根>\\results（只读）。"""
    ds = [SNAP_DIR]
    if _HOME:
        old = Path(_HOME) / 'results'
        try:
            if old.resolve() != SNAP_DIR.resolve() and old.is_dir():
                ds.append(old)
        except OSError:
            pass
    return ds


def _snap_rows():
    rows = []
    seen = set()
    cand = []
    for d in _snap_dirs():
        cand += list(d.glob(SNAP_PREFIX + '*.json'))
    for p in sorted(cand, key=lambda q: q.name, reverse=True):
        if p.name in seen:
            continue
        seen.add(p.name)
        m = SNAP_RE.match(p.name)
        if not m:
            continue
        ts = m.group(1)
        try:
            size = p.stat().st_size
        except OSError:
            continue                   # 扫描与 stat 之间被删/被占用：跳过这一份
        rows.append({
            'name': p.name, 'path': str(p), 'size': size,
            'saved_at': (f'{ts[:4]}-{ts[4:6]}-{ts[6:8]} '
                         f'{ts[9:11]}:{ts[11:13]}:{ts[13:15]}'),
            'n_spectra': int(m.group(2)), 'n_results': int(m.group(3))})
    return rows


def _prune_jobs():
    """丢掉最老的已结束任务，只留 MAX_JOBS 条历史。调用方必须已持 LOCK。

    T17：旧实现从不清理，STATE['jobs'] 单调增长（jobs 不落盘，重启才清空）。
    只在新建任务时触发一次，代价可忽略。state 不是 queued/running 的一律视为
    已结束；运行中/排队的一条都不动，避免「刚提交就查不到」。
    """
    done = [(j.get('started') or 0.0, jid)
            for jid, j in STATE['jobs'].items()
            if j.get('state') not in _JOB_LIVE]
    if len(done) <= MAX_JOBS:
        return 0
    done.sort()
    drop = done[:len(done) - MAX_JOBS]
    for _, jid in drop:
        STATE['jobs'].pop(jid, None)
    return len(drop)


def _trash_put(sid, spec, result):
    """谱删除先入回收站（最多 TRASH_MAX 条），让「撤销」 survive 面板重启。

    T11：超限时丢最老的一条，并把计数累加到 trash_dropped。界面上不能再说
    「可一次放回全部」——放回的永远只是最近 TRASH_MAX 条，这个数字要能报出来。
    第五轮：同 ID 再次入站会覆盖旧条目——旧版本算被丢弃（计 trash_dropped），
    并重新插到队尾，保证「最近一条」顺序与本条实际删除时间一致。
    """
    if sid in STATE['trash']:
        STATE['trash'].pop(sid, None)
        STATE['trash_dropped'] = int(STATE.get('trash_dropped') or 0) + 1
    STATE['trash'][sid] = {'spectrum': spec, 'result': result,
                           'at': time.strftime('%Y-%m-%d %H:%M:%S')}
    while len(STATE['trash']) > TRASH_MAX:
        STATE['trash'].pop(next(iter(STATE['trash'])))
        STATE['trash_dropped'] = int(STATE.get('trash_dropped') or 0) + 1


def _restore_one(sid, item):
    """回收站条目放回 STATE（调用方必须已持 LOCK）。

    返回 (实际放回的 id, 是否因同名 ID 冲突被改名)；条目损坏（不是 dict 或
    spectrum 不是 dict）返回 None，不把 None/脏数据灌进 STATE['spectra']。
    现存同 ID 谱不被覆盖：恢复的谱改用空闲 ID（<sid>_restored[N]），
    其 spectrum/result 的 id 一并改写，两份数据和结果都保留。
    """
    if not isinstance(item, dict):
        return None
    spec = item.get('spectrum')
    if not _spectrum_arrays_ok(spec):
        return None
    spec = dict(spec)
    # 旧回收站条目可能来自去重/合并口径之前：恢复时按同一套规则合并重复
    # 频点、重映射 mask，并按最终数据补齐 data_hash/统计字段。
    try:
        _f2, _r2, _i2, _dup = spectrum_io.merge_duplicate_freq(
            spec['f'], spec['zre'], spec['zim'])
        if _dup['dup_groups']:
            spec['f'] = [float(x) for x in _f2]
            spec['zre'] = [float(x) for x in _r2]
            spec['zim'] = [float(x) for x in _i2]
            _m0 = spec.get('mask')
            if isinstance(_m0, list) and all(
                    isinstance(i, int) and not isinstance(i, bool)
                    and 0 <= i < _dup['n_in'] for i in _m0):
                spec['mask'] = sorted({int(_dup['index_map'][i]) for i in _m0})
            spec['notes'] = list(spec.get('notes') or []) + [
                f"恢复时合并重复频率点 {_dup['dup_groups']} 组"
                f"（{_dup['merged_points']} 点），与 bm_real 同口径取平均"]
            if len(spec['f']) < 4:
                return None
        _spec_stats(spec)
    except Exception:
        return None
    tgt, renamed = sid, False
    if tgt in STATE['spectra']:
        base = f'{sid}_restored'
        tgt = base
        _i = 2
        while tgt in STATE['spectra']:
            tgt = f'{base}{_i}'
            _i += 1
        renamed = True
    spec = dict(spec)
    spec['id'] = tgt
    STATE['spectra'][tgt] = spec
    res = item.get('result')
    if isinstance(res, dict):
        res = dict(res)
        res['id'] = tgt
        STATE['results'][tgt] = res
    return tgt, renamed

_BOOT_TS = time.time()


def _server_rev():
    """本进程的启动时间——真正代表「现在跑的是哪一版代码」。

    之前这里报的是 server.py 的 mtime，于是旧进程也显示最新时间，看起来像
    已经重启过，实际加载的仍是老逻辑（典型症状：页面有 KK 页，点下去 404
    「未知端点」）。改成进程启动时间后，和文件 mtime 一比就能看出该不该重启。
    """
    import datetime as _dt
    return _dt.datetime.fromtimestamp(_BOOT_TS).strftime('%m-%d %H:%M:%S')


def _code_mtime():
    """本进程加载的 .py 里最新的磁盘 mtime（server + 同目录模块）。

    只看 server.py 会漏掉 export_data.py / fit_engine.py / circuit_draw.py
    这类同目录模块：改了它们不重启，进程里仍是旧代码，页面却看不出来。
    """
    newest = 0.0
    for p in (Path(__file__),) + tuple(PANEL.glob('*.py')):
        try:
            newest = max(newest, p.stat().st_mtime)
        except Exception:
            pass
    return newest


def _file_rev():
    """代码文件在磁盘上的最后修改时间。"""
    try:
        import datetime as _dt
        return _dt.datetime.fromtimestamp(
            _code_mtime()).strftime('%m-%d %H:%M:%S')
    except Exception:                    # pragma: no cover
        return '?'


def _is_stale():
    """磁盘文件比进程新 = 改了代码没重启，进程里跑的还是旧逻辑。"""
    return _code_mtime() > _BOOT_TS + 1


def _snap_name_ok(name):
    """快照文件名：只接受结果目录下的纯 .json 文件名（拒绝路径穿越）。

    保存时的 label 可带任意用户输入，不能自己存下来的文件却因为
    `_safe_name` 白名单更窄而读不回（例如含 & / +）。这里只拦路径分隔符、
    Windows 非法字符、控制字符与 '..'，其余放开。
    """
    if not isinstance(name, str) or not name or len(name) > 200:
        return False
    if name != name.strip() or not name.lower().endswith('.json'):
        return False
    if '..' in name or re.search(r'[<>:"/\\|?*\x00-\x1f]', name):
        return False
    return True


def _panel_page(h, u, q, body):
    p = PANEL / 'panel.html'
    if not p.exists():
        return h._json({'error': 'panel.html 缺失'}, 404)
    return h._send(p.read_bytes(), 'text/html; charset=utf-8')


#: 同源静态资源白名单：只允许这两个固定文件，路径不拼用户输入。
_STATIC_ASSETS = {
    '/panel.css': ('panel.css', 'text/css; charset=utf-8'),
    '/panel.js': ('panel.js', 'application/javascript; charset=utf-8'),
}


def _panel_asset(h, u, q, body):
    item = _STATIC_ASSETS.get(u.path)
    if item is None:
        return h._json({'error': '未知端点'}, 404)
    name, ctype = item
    p = PANEL / name
    if not p.exists():
        return h._json({'error': f'{name} 缺失'}, 404)
    # _send 已统一带 Cache-Control: no-store：改完 css/js 刷新即拿新文件。
    return h._send(p.read_bytes(), ctype)


def _api_health(h, u, q, body):
    # rev/caps 是给前端做「代码是否真的加载了」的握手：Python 模块在进程
    # 启动时加载，改了 server.py 不重启就还是旧逻辑，页面却已经是新的。
    # 前端发现 caps 缺项时直接提示「重启面板」，不用再猜。
    return h._json({'ok': True, 'service': 'eis-batch-panel',
                       'rev': _server_rev(),
                       'rev_file': _file_rev(),
                       'stale': _is_stale(),
                       'paths': {'data': str(WS),
                                 'results': str(SNAP_DIR)},
                       'caps': {'finite_json': True, 'custom': True,
                                'persist': True,
                                # KK 相关能力：谱体检页先握手再放行，
                                # 旧进程没有 /api/kk，前端直接提示重启，
                                # 不会再把 404 的「未知端点」丢给用户
                                'kk': True, 'kk_plot': True,
                                'mask_kk': True,
                                # 导出接口版本：2 = 可选表/格式/表头，
                                # 旧进程只有一表 CSV，前端据此提示重启
                                'export': 2,
                                # 会话快照/回收站：旧进程没有这三个端点
                                'session': True, 'trash': True}})


def _api_models(h, u, q, body):
    from fit_engine import (MODEL_CIRCUIT, ALIAS, MODELS as _MODELS,
                            K_SCAN_MAX, NA_LABELS, name_family)
    models_out = [dict(name=n,
                       label=(NA_LABELS.get(n) or _MODELS[n].get('label')),
                       desc=MODEL_DESC.get(n, ''),
                       circuit=MODEL_CIRCUIT.get(n, ''),
                       alias=ALIAS.get(n),
                       K=_MODELS[n].get('K'),
                       diffusion=_MODELS[n].get('diffusion'),
                       with_L=_MODELS[n].get('with_L'),
                       family=(name_family(n) or 'V'))
                  for n in MODEL_NAMES]
    if 'AUTO' in FAMILY_MODELS:
        # 指纹路由是伪模型令牌（不是固定电路），让前端候选列表能把它当一项勾选
        models_out.append(dict(
            name='AUTO', label='指纹路由（自动选候选）',
            desc='按 f/z 指纹给候选短名单；状态 C/D 或 Rwp 超噪声阈值扩到二档筛选池重拟',
            circuit='', alias=None, K=None, diffusion=None, with_L=None,
            family='AUTO'))
    return h._json({'ok': True,
                       'models': models_out,
                       'families': [dict(key=k, label=FAMILY_LABELS.get(k, k),
                                         models=FAMILY_MODELS[k])
                                    for k in FAMILY_VISIBLE],
                       'k_scan_max': K_SCAN_MAX,
                       'naming': 'V-K<K>-<弧类型>[-<扩散>][-L]；'
                                 'X-{PALL|QSER|RSER}-K<K>-ZARC-{W|Ws|Wo}；'
                                 '扩散 W=半无限, Ws=有限长透射(tanh), '
                                 'Wo=有限长阻挡(coth)；与 bmdrt bm_diff 同式。'
                                 'X 特殊弧 τ_form 非物理 ZARC 时间常数'})


def _api_spectra(h, u, q, body):
    with LOCK:
        items = [{k: v for k, v in s.items() if k not in ('f','zre','zim')}
                 for s in STATE['spectra'].values()]
    return h._json({'ok': True, 'spectra': items})


def _api_points(h, u, q, body):
    one = lambda k, d='': (q.get(k) or [d])[0]
    # 原始数据点：给左侧编辑表用。`/api/spectra` 故意不回 f/zre/zim
    # （谱表只要元信息，几十条谱的原始点会让列表接口涨到几百 KB），
    # 所以单开一个按 id 取的端点。
    sid = one('id')
    with LOCK:
        rec = STATE['spectra'].get(sid)
        if rec is None:
            return h._json({'ok': False, 'error': '谱不存在'}, 404)
        return h._json({'ok': True, 'id': sid,
                           'name': rec.get('name') or sid,
                           'n': int(rec.get('n') or 0),
                           'f': list(rec.get('f') or []),
                           'zre': list(rec.get('zre') or []),
                           'zim': list(rec.get('zim') or [])})


def _api_trash(h, u, q, body):
    # 回收站列表（只给元信息，不传谱数组）：前端「回收站」对话框据此
    # 逐条恢复。没有这个入口时，多次删除后只有最近一条能靠「撤销删除」
    # 拿回，更早的条目在界面上不可见、不可恢复。
    with LOCK:
        rows = []
        for k, it in STATE['trash'].items():
            if not isinstance(it, dict):
                continue
            sp = it.get('spectrum')
            sp = sp if isinstance(sp, dict) else {}
            try:
                _n_tr = int(sp.get('n') or len(sp.get('f') or []))
            except (TypeError, ValueError):
                _n_tr = len(sp.get('f') or [])
            rows.append({
                'id': k,
                'name': sp.get('name') or k,
                'n': _n_tr,
                'has_result': isinstance(it.get('result'), dict),
                'at': str(it.get('at') or ''),
                'valid': _spectrum_arrays_ok(sp),
            })
        cap = TRASH_MAX
        dropped = int(STATE.get('trash_dropped') or 0)
    return h._json({'ok': True, 'rows': rows, 'cap': cap,
                       'dropped': dropped})


def _api_session_list(h, u, q, body):
    return h._json({'ok': True, 'dir': str(SNAP_DIR),
                       'files': _snap_rows()})


def _api_job(h, u, q, body):
    one = lambda k, d='': (q.get(k) or [d])[0]
    with LOCK:
        job = STATE['jobs'].get(one('id'))
    return h._json({'ok': bool(job), 'job': job})


def _api_results(h, u, q, body):
    with LOCK:
        items = [{k: v for k, v in r.items()
                  if k not in ('f','z','zi','zfit','zifit','zfits',
                               'zfits_plot','fplot',
                               'f_all','z_all','zi_all')}
                 for r in STATE['results'].values()]
    for it in items:                       # 旧结果补算采纳门槛标记
        # `adopt` 键存在但为 None 是**最常见的旧结果**（旧版把 None 落盘了，
        # 表示当时可采纳）；只判 `'adopt' not in it` 会让中段新门在这批
        # 结果上永远不生效。所以 None 也补算——补算只读、不写回 state。
        #
        # **必须用 STATE 里的原始 rec 补算**：`items` 已经把 f/z/zfits 这些
        # 大数组剥掉了（避免每次刷新传几十 MB），而中段门要用落盘曲线现算
        # band——拿剥过的 item 去算只会静默失败、返回 None，看起来像
        # 「已判定可采纳」，比不补算更有害。
        if it.get('adopt') is None:
            with LOCK:
                raw = STATE['results'].get(it.get('id')) or it
            ad = _adopt_of_memo(raw)
            it['adopt'] = ad
            if ad:                         # 理由也补上，与重拟合后一致
                it['reason'] = adopt_note(ad) + (it.get('reason') or '')
                if ad.get('mid_flank'):
                    it['reason'] += ('；中段对照：'
                                     + mid_flank_note(ad['mid_flank']))
        else:
            it['adopt'] = it.get('adopt')
            # 旧版落盘的 ok=False 只有全谱门，没有中段对照；补一句中段
            # 侧翼（若现算有），避免「全谱打平却被标不可采纳」无解释。
            if '中段' not in (it.get('reason') or ''):
                with LOCK:
                    raw = STATE['results'].get(it.get('id')) or {}
                _ad2 = _adopt_of_memo({**raw, 'adopt': None})
                if _ad2 and _ad2.get('mid_flank'):
                    it['reason'] = ((it.get('reason') or '')
                                    + '；中段对照：'
                                    + mid_flank_note(_ad2['mid_flank']))
    for it in items:                       # 旧结果补电流（不写回 state）
        if it.get('current_mA') is None:
            cv = _infer_current(it.get('name') or '')
            if np.isfinite(cv):
                it['current_mA'] = float(cv)
    for it in items:                       # 四态/候选集合：旧结果补算（只读）
        if it.get('state'):
            continue
        try:
            _rs = result_state(it)
        except Exception:
            continue
        it.update(_rs)
        if it.get('unsampled_families') is None:
            it['unsampled_families'] = []
    return h._json({'ok': True, 'results': items})


def _api_candidates(h, u, q, body):
    one = lambda k, d='': (q.get(k) or [d])[0]
    """候选模型页的数据：一条谱的全部候选 + AICc/Δ + 可辨识性判定。

    只读，不重跑拟合（AICc 由已存 BIC 反推），所以旧结果也能看。
    """
    sid = one('id')
    with LOCK:
        rec = STATE['results'].get(sid)
    if rec is None:
        return h._json({'ok': False, 'error': '结果不存在'}, 404)
    try:
        out = _cand_rows(rec)
    except Exception as e:
        return h._json({'ok': False,
                           'error': f'{type(e).__name__}: {e}'}, 400)
    return h._json(dict(ok=True, id=sid, name=rec.get('name'),
                           potential_V=rec.get('potential_V'),
                           reason=rec.get('reason'), **out))


def _api_kk(h, u, q, body):
    one = lambda k, d='': (q.get(k) or [d])[0]
    """Lin-KK 检验（JSON）：残差/重建数组 + M/μ + 建议坏点。

    谱体检页用：先拿这份 JSON 填信息行与「应用建议」，再请求
    /api/plot?kind=kk 出图。数组直接给前端，页面不二次解析图。
    """
    sid = one('id')
    with LOCK:
        rec = STATE['spectra'].get(sid)
    if rec is None:
        return h._json({'ok': False, 'error': '谱不存在'}, 404)
    try:
        kk = _kk_analyze(rec)
    except Exception as e:
        return h._json({'ok': False,
                           'error': f'Lin-KK 检验失败：'
                                    f'{type(e).__name__}: {e}'}, 400)
    return h._json({'ok': True, 'id': sid, 'name': rec.get('name'),
                       **kk})


def _api_plot(h, u, q, body):
    one = lambda k, d='': (q.get(k) or [d])[0]
    ids_raw = one('ids')
    ids = ([x for x in ids_raw.split('|') if x] if '|' in ids_raw
           else [x for x in ids_raw.split(',') if x])
    # DRTtools 同款 Gaussian-RBF DRT 参数
    def _num(key, dflt):
        try:
            v = float(one(key, str(dflt)))
        except (TypeError, ValueError):
            return float(dflt)
        return v if np.isfinite(v) else float(dflt)
    try:
        drtL = one('drtL', '0').lower() in ('1', 'true', 'yes', 'on')
    except Exception:
        drtL = False
    try:
        legend = json.loads(one('legend', '{}')) or {}
        if not isinstance(legend, dict):
            legend = {}
    except (ValueError, TypeError):
        legend = {}
    try:
        styles = json.loads(one('styles', '{}')) or {}
        if not isinstance(styles, dict):
            styles = {}
    except (ValueError, TypeError):
        styles = {}
    # 全局样式（主题之上逐项覆盖）：字号/刻度/边框/网格/图例底色/点线颜色。
    # 以前这层没接：figstyle.parse_style 收到空字典，样式面板等于摆设。
    try:
        style = json.loads(one('style', '{}')) or {}
        if not isinstance(style, dict):
            style = {}
    except (ValueError, TypeError):
        style = {}
    try:
        legendx = float(one('legendx', '1.0'))
        legendy = float(one('legendy', '1.0'))
        if not (np.isfinite(legendx) and np.isfinite(legendy)):
            raise ValueError
    except ValueError:
        legendx, legendy = 1.0, 1.0
    opts = dict(show_data=one('data', '1') != '0',
                show_fit=one('fit', '1') != '0',
                order=one('order', '1'),
                linecolor=one('linecolor', 'auto'),
                linestyle=one('linestyle', 'auto'),
                pointcolor=one('pointcolor', 'auto'),
                marker=one('marker', 'auto'), model=one('model', 'auto'),
                xaxis=one('xaxis', 'auto'), models=one('models', ''),
resms=one('resms', ''),
# 单谱图（电路图/残差图）按前端上方「数据」下拉选谱
sourceid=one('sourceid', '') or one('circuitid', ''),
styles=styles, style=style,
                # 全部结果的固定顺序（前端 results），用于自动配色对齐取色器
                colorder=[x for x in one('colorder', '').split('|') if x],
                legendx=legendx, legendy=legendy,
                title=one('title', ''), legend=legend,
                drtmodel=one('drtmodel', 'gauss'),
                drtgrid=one('drtgrid', 'pyDRTtools'),
                drtlmode=one('drtlmode', 'cv1se'),
                drtlambda=_num('drtlambda', 1e-3),
                drtshape=_num('drtshape', 0.5),
                drtL=drtL,
                drtnoclip=one('drtnoclip', '1').lower() in ('1', 'true', 'yes', 'on'),
                # 仅显示平滑：不改拟合/λ 选择/逐峰表，导出默认不带
                drtsmooth=one('drtsmooth', '0').lower() in ('1', 'true', 'yes', 'on'),
                drtfastdec=_num('drtfastdec', 2),
                drtslowdec=_num('drtslowdec', 1),
                drtcvk=int(_num('drtcvk', 3)),
                drtcvrobust=one('drtcvrobust', '0').lower() in ('1', 'true', 'yes', 'on'),
                # 出图主题：screen（面板预览）/ origin（仿 Origin）/ journal（期刊单栏）
                theme=one('theme', 'screen'),
                palette=one('palette', 'okabe_ito'),
                # 输出格式：预览 png；「存图」pdf/svg/png@300
                fmt=one('fmt', 'png').lower(),
                dpi=_num('dpi', 0))
    kind = one('kind', 'compare')
    # 出图结果缓存：键 = 数据版本 + 图种 + 谱 id + 规范化 opts（语义完整）。
    # 前端 plotQuery 每次带 t=Date.now() 只进查询串不进 opts，不影响命中；
    # labels / dl / name 只改响应形式（JSON 图例列表 / 下载头），也不进键。
    ckey = ('plot', _data_rev(), kind, tuple(ids), _cache_json(opts))
    cached = PLOT_CACHE.get(ckey)
    if cached is not None:
        png = cached[0]
        meta = dict(cached[1])
    else:
        meta = {}
        try:
            png = _make_plot(kind, ids, opts, meta)
        except ValueError as e:
            # KK 拟合失败 / Rct 无可用采纳参数等可解释错误：回 JSON，
            # 别让异常直接断连接（前端只能显示 Failed to fetch）。
            return h._json({'error': str(e)}, 400)
        except Exception as e:
            return h._json({'error': f'绘图失败：{type(e).__name__}: {e}'}, 500)
        if png is not None:
            # meta 只有 rect/legrect/labels，几 KB 以内；PNG/矢量字节单独计量，
            # PLOT_CACHE 同时按 64 条与 48 MB 上限淘汰。
            PLOT_CACHE.set(ckey, (png, dict(meta)),
                           nbytes=len(png) + 256)
    if png is None:
        return h._json({'error': '无可绘图数据'}, 404)
    # 图例编辑面板要拿「当前图上真实画出来的条目」，复用同一套出图参数，
    # 否则改名框里的名字和图上对不上。
    if one('labels', '0').lower() in ('1', 'true', 'yes', 'on'):
        return h._json({'ok': True, 'labels': meta.get('labels') or []})
    # 坐标框像素位置：前端拿它把鼠标坐标换算成轴内归一坐标（拖图例）
    extra = {}
    if meta.get('rect'):
        extra['X-Axes-Rect'] = ','.join(f'{v:g}' for v in meta['rect'])
    if meta.get('legrect'):
        extra['X-Legend-Rect'] = ','.join(f'{v:g}' for v in meta['legrect'])
    fmt = str(opts.get('fmt') or 'png').lower()
    ctype = {'pdf': 'application/pdf',
             'svg': 'image/svg+xml',
             'eps': 'application/postscript'}.get(fmt, 'image/png')
    if one('dl', '0') in ('1', 'true', 'yes', 'on'):
        # 存图：给个像样的文件名，别让浏览器存成 "plot(3).pdf"
        name = one('name', 'EIS_plot').strip() or 'EIS_plot'
        name = re.sub(r'[\\/:*?"<>|\s]+', '_', name)[:80]
        extra['Content-Disposition'] = \
            f'attachment; filename="{name}.{fmt}"'
    return h._send(png, ctype, extra=extra)


def _api_drtpeaks(h, u, q, body):
    one = lambda k, d='': (q.get(k) or [d])[0]
    """逐峰表：积分电阻 / λ 敏感性 / 窗口边缘 / 是否为内部峰。"""
    ids_raw = one('ids')
    ids = ([x for x in ids_raw.split('|') if x] if '|' in ids_raw
           else [x for x in ids_raw.split(',') if x])
    def _num2(key, dflt):
        try:
            v = float(one(key, str(dflt)))
        except (TypeError, ValueError):
            return float(dflt)
        return v if np.isfinite(v) else float(dflt)
    try:
        pL = one('drtL', '0').lower() in ('1', 'true', 'yes', 'on')
    except Exception:
        pL = False
    pkw = dict(lam=_num2('drtlambda', 1e-3),
               mode=str(one('drtgrid', 'pyDRTtools')),
               lambda_method=str(one('drtlmode', 'cv1se')).lower(),
               derivative_order=int(_num2('order', 1)),
               shape_coeff=_num2('drtshape', 0.5),
               include_L=pL,
               fast_dec=_num2('drtfastdec', 2),
               slow_dec=_num2('drtslowdec', 1),
               cv_k=int(_num2('drtcvk', 3)),
               cv_robust=one('drtcvrobust', '0').lower() in ('1', 'true', 'yes', 'on'),
               basis=('pwl' if str(one('drtmodel', 'gauss')).lower()
                      in ('pwl', 'piecewise', 'piecewise_linear')
                      else 'gaussian'))
    pkw = _drt_sanitize(pkw)
    from drt_gaussian import analyze_peaks
    rev = _data_rev()
    pkey = _cache_json(pkw)
    rows = []
    for sid in ids:
        rec = _result(sid)
        if rec is None:
            continue
        ckey = ('drtpeaks', rev, sid, pkey)
        cached = CALC_CACHE.get(ckey)
        if cached is not None:
            rows.append(dict(cached))
            continue
        try:
            f = np.asarray(rec['f'], float)
            z = np.asarray(rec['z'], float) + 1j*np.asarray(rec['zi'], float)
            r = analyze_peaks(f, z, **pkw)
            r['id'] = sid
            r['name'] = rec['name']
            CALC_CACHE.set(ckey, dict(r))
            rows.append(r)
        except Exception as e:
            rows.append(dict(id=sid, name=rec.get('name', sid),
                             error=f'{type(e).__name__}: {e}', peaks=[]))
    return h._json({'ok': True, 'rows': rows, 'params': pkw})


def _api_drtpersist(h, u, q, body):
    one = lambda k, d='': (q.get(k) or [d])[0]
    """MC 峰持久性：给定噪声模型下每个 DRT 峰的重现率（只读）。

    与 /api/drtpeaks 同一套 DRT 参数，另加：
      nmc=50      重采样次数（上限 2000）
      noise=auto  auto|kk|manual；auto=KK 可用就用 KK，否则退回 DRT 残差
      rel=        手动相对噪声（noise=manual 或给了它就直接用它）
      dex=0.15    峰匹配容差（log10 τ）
      seed=0
    返回的 persistence 是**条件概率**（只在 noise_model 假设下成立），
    noise_model / noise_rel 必须跟着结果一起展示，否则数字无法复现。
    """
    ids_raw = one('ids')
    ids = ([x for x in ids_raw.split('|') if x] if '|' in ids_raw
           else [x for x in ids_raw.split(',') if x])

    def _num3(key, dflt):
        try:
            v = float(one(key, str(dflt)))
        except (TypeError, ValueError):
            return float(dflt)
        return v if np.isfinite(v) else float(dflt)
    try:
        pL = one('drtL', '0').lower() in ('1', 'true', 'yes', 'on')
    except Exception:
        pL = False
    pkw = dict(lam=_num3('drtlambda', 1e-3),
               mode=str(one('drtgrid', 'pyDRTtools')),
               lambda_method=str(one('drtlmode', 'cv1se')).lower(),
               derivative_order=int(_num3('order', 1)),
               shape_coeff=_num3('drtshape', 0.5),
               include_L=pL,
               fast_dec=_num3('drtfastdec', 2),
               slow_dec=_num3('drtslowdec', 1),
               cv_k=int(_num3('drtcvk', 3)),
               cv_robust=one('drtcvrobust', '0').lower() in ('1', 'true', 'yes', 'on'),
               basis=('pwl' if str(one('drtmodel', 'gauss')).lower()
                      in ('pwl', 'piecewise', 'piecewise_linear')
                      else 'gaussian'))
    pkw = _drt_sanitize(pkw)
    noise = str(one('noise', 'auto')).lower()
    rel_raw = one('rel', '')
    noise_rel = None
    if rel_raw not in ('', 'nan'):
        try:
            noise_rel = float(rel_raw)
        except ValueError:
            noise_rel = None
    if noise_rel is not None and (not np.isfinite(noise_rel)
                                  or noise_rel <= 0):
        noise_rel = None
    if noise_rel is not None:
        noise = 'manual'
    n_mc = int(max(1, min(2000, _num3('nmc', 50))))
    dex = float(max(1e-3, _num3('dex', 0.15)))
    seed = int(_num3('seed', 0))
    from drt_gaussian import drt_persistence
    rev = _data_rev()
    pkey = _cache_json(pkw)
    rows = []
    for sid in ids:
        rec = _result(sid)
        if rec is None:
            continue
        ckey = ('drtpersist', rev, sid, pkey, n_mc, noise, noise_rel,
                dex, seed)
        cached = CALC_CACHE.get(ckey)
        if cached is not None:
            row = dict(cached)
            row['elapsed_s'] = 0.0      # 命中缓存，未重新计算
            rows.append(row)
            continue
        t0 = time.time()
        try:
            f = np.asarray(rec['f'], float)
            z = np.asarray(rec['z'], float) + 1j*np.asarray(rec['zi'], float)
            r = drt_persistence(f, z, n_mc=n_mc, noise=noise,
                                noise_rel=noise_rel, delta_dex=dex,
                                seed=seed, **pkw)
            r['id'] = sid
            r['name'] = rec.get('name')
            r['elapsed_s'] = round(time.time() - t0, 3)
            CALC_CACHE.set(ckey, dict(r))
            rows.append(r)
        except Exception as e:
            rows.append(dict(id=sid, name=rec.get('name', sid),
                             error=f'{type(e).__name__}: {e}',
                             peaks=[]))
    return h._json({'ok': True, 'rows': rows,
                       'params': dict(pkw, n_mc=n_mc, noise=noise,
                                      noise_rel=noise_rel, dex=dex,
                                      seed=seed)})


def _api_export(h, u, q, body):
    one = lambda k, d='': (q.get(k) or [d])[0]
    """导出：范围 / 内容 / 格式 / 表头都由前端传，默认「勾选的全部表」。

    ids=all|a|b  what=summary,params,nyquist,bode,resid,drt,peaks,kk,rpol
    fmt=xlsx|zip|csv  header=1|0  fitall=1（拟合线含全部候选）
    model=名字 只导这一条拟合线；默认不可采纳改用 winner
    按图拆：每条谱、每张图各一个数据集，Origin 直接可用
    drt* 与 /api/plot 同口径，保证导出的 DRT 与屏幕上是同一条。
    """
    import export_data
    ids_raw = one('ids') or 'all'
    with LOCK:
        items = list(STATE['results'].values())
        specs = dict(STATE['spectra'])
    if ids_raw not in ('all', '*'):
        want = [x for x in re.split(r'[|,]', ids_raw) if x]
        order = {sid: i for i, sid in enumerate(want)}
        items = [r for r in items if r.get('id') in order]
        items.sort(key=lambda r: order.get(r.get('id'), 1 << 30))
    if not items:
        return h._json({'error': '没有可导出的结果'}, 404)
    # 旧结果补算采纳标记（汇总表的 adoptable 列要用），只动副本
    items = [dict(r, adopt=_adopt_of(r)) for r in items]
    what = [w.strip() for w in (one('what') or '').split(',') if w.strip()]
    if not what:
        what = ['summary', 'params', 'nyquist', 'bode', 'resid']
    # 旧前端/旧书签：data=实测点、spec=实测+拟合+残差、fit=拟合线，
    # 现在都并进按图拆分的 nyquist/bode/resid
    what = [{'data': 'nyquist', 'spec': 'nyquist', 'fit': 'nyquist'}
            .get(w, w) for w in what]
    fmt = (one('fmt') or 'xlsx').lower()
    header = (one('header', '1') or '1').lower() not in (
        '0', 'false', 'no', 'off')
    fit_all = (one('fitall', '0') or '0').lower() in (
        '1', 'true', 'yes', 'on')
    # 指定模型画拟合线：留空走默认（不可采纳→winner），
    # 指定后该谱没有这条曲线就只导实测点，不偷偷换线。
    fit_model = str(one('model', '') or '').strip()
    try:
        drtL = one('drtL', '0').lower() in ('1', 'true', 'yes', 'on')
    except Exception:
        drtL = False
    try:
        def _qf(key, dflt):
            try:
                v = float(one(key, str(dflt)) or dflt)
            except (TypeError, ValueError):
                return float(dflt)
            return v if np.isfinite(v) else float(dflt)
        _order = str(one('order', '1') or '1')
        _orders = ([1, 2] if _order == 'both'
                   else [2 if _order == '2' else 1])
        try:
            _cvk = int(_qf('drtcvk', 3))
        except (OverflowError, ValueError):
            _cvk = 3
        drt_kw = _drt_sanitize(dict(
            mode=one('drtgrid', 'pyDRTtools') or 'pyDRTtools',
            lambda_method=(one('drtlmode', 'cv1se') or 'cv1se').lower(),
            lam=_qf('drtlambda', 1e-3),
            shape_coeff=_qf('drtshape', 0.5),
            include_L=drtL,
            fast_dec=_qf('drtfastdec', 2),
            slow_dec=_qf('drtslowdec', 1),
            cv_k=_cvk,
            cv_robust=(one('drtcvrobust', '0') or '0').lower() in (
                '1', 'true', 'yes', 'on'),
            basis=('pwl' if str(one('drtmodel', 'gauss')).lower()
                   in ('pwl', 'piecewise', 'piecewise_linear')
                   else 'gaussian'),
            derivative_order=_orders[0], orders=_orders))
    except Exception:
        drt_kw = _drt_sanitize(dict(
            mode='pyDRTtools', lambda_method='cv1se',
            lam=1e-3, shape_coeff=0.5, include_L=False,
            fast_dec=2, slow_dec=1, cv_k=3, cv_robust=False,
            basis='gaussian',
            derivative_order=1, orders=[1]))
    try:
        tables = export_data.build_datasets(
            items, specs, what, models=MODELS, drt_kw=drt_kw,
            kk_fn=_kk_analyze, rpol_fn=_rpol_01hz,
            header=header, fit_all=fit_all, fit_model=fit_model)
    except Exception as e:
        return h._json({'error': f'导出失败：'
                                    f'{type(e).__name__}: {e}'}, 500)
    if not tables:
        return h._json({'error': '没有选中的导出内容'}, 400)
    ts = export_data.stamp()
    meta = {'导出时间': time.strftime('%Y-%m-%d %H:%M:%S'),
            '谱数': len(items),
            '内容': '、'.join(dict.fromkeys(t['group'] for t in tables)),
            '表头': '有' if header else '无（纯数值）',
            '拟合线': (f'指定 {fit_model}（没有该模型的谱不导拟合线）'
                      if fit_model else
                      ('全部候选' if fit_all else
                       '默认：可采纳用 chosen，不可采纳用 winner')),
            'DRT 参数': f"λ={drt_kw['lam']:g}，"
                        f"{drt_kw['lambda_method']}，"
                        f"{drt_kw['mode']}，"
                        f"阶={drt_kw['derivative_order']}"}
    try:
        if fmt == 'zip':
            data = export_data.to_zip(tables, meta)
            ext, ctype = 'zip', 'application/zip'
        elif fmt == 'csv' and len(tables) == 1:
            data = export_data.to_csv(tables)
            ext, ctype = 'csv', 'text/csv; charset=utf-8'
        else:
            data = export_data.to_xlsx(tables, meta)
            ext = 'xlsx'
            ctype = ('application/vnd.openxmlformats-officedocument'
                     '.spreadsheetml.sheet')
    except Exception as e:
        return h._json({'error': f'打包失败：'
                                    f'{type(e).__name__}: {e}'}, 500)
    fn = f'EIS_export_{len(items)}sp_{ts}.{ext}'
    return h._send(data, ctype, extra={
        'Content-Disposition': f'attachment; filename="{fn}"'})


def _api_shutdown(h, u, q, body):
    # 关掉面板窗口时前端发 sendBeacon 到这里，连带结束后台 Python 服务。
    # shutdown() 不能从 serve_forever 所在线程直接调，另起线程延迟执行。
    def _bye():
        time.sleep(0.3)
        srv = globals().get('_SERVER')
        if srv is not None:
            try:
                srv.shutdown()
            except Exception:
                pass
    threading.Thread(target=_bye, daemon=True).start()
    return h._json({'ok': True})


def _api_import(h, u, q, body):
    raw = body
    try:
        body = json.loads(raw.decode('utf-8'))
    except Exception as e:
        return h._json({'ok': False, 'error': str(e)}, 400)
    if not isinstance(body, dict):
        return h._json({'ok': False,
                           'error': '请求体必须是 JSON 对象'}, 400)
    files = body.get('files')
    if files is None:
        files = []
    if not isinstance(files, list):
        return h._json({'ok': False,
                           'error': 'files 必须是数组'}, 400)
    out = []
    for it in files:
        out.append(_parse_upload(it))
    return h._json({'ok': True, 'items': out})


def _api_custom_check(h, u, q, body):
    raw = body
    # 自选电路串的即时校验：给可视化搭建器用。参数名/个数必须走
    # ls_topo.assign_params（第一条裸 R 叫 Rs、Q 与 Qw 共用一条 CPE
    # 序号…），前端照抄一份迟早会和引擎对不上，所以只在这里算一次。
    # 用 POST 而不是 GET：串里有 + | ( )，走 query 要先 encodeURIComponent，
    # 少一层编码少一处出错。
    try:
        body = json.loads(raw.decode('utf-8') or '{}')
    except Exception as e:
        return h._json({'ok': False, 'error': str(e)}, 400)
    if not isinstance(body, dict):
        return h._json({'ok': False,
                           'error': '请求体必须是 JSON 对象'}, 400)
    spec = str(body.get('spec') or '').strip()
    if not spec:
        return h._json({'ok': False, 'error': '电路串为空'}, 200)
    if len(spec) > 400:
        return h._json({'ok': False, 'error': '电路串过长'}, 200)
    try:
        m = build_circuit(spec, description='校验',
                          n_max=float(body.get('n_max', 1.0) or 1.0),
                          neg_r=bool(body.get('neg_r', False)))
        return h._json({'ok': True, 'spec': spec,
                           'nparam': int(m['nparam']),
                           'names': list(m.get('param_names') or [])})
    except Exception as e:
        return h._json({'ok': False,
                           'error': f'{type(e).__name__}: {e}'}, 200)


def _api_fit(h, u, q, body):
    raw = body
    try:
        body = json.loads(raw.decode('utf-8'))
    except Exception as e:
        return h._json({'ok': False, 'error': str(e)}, 400)
    if not isinstance(body, dict):
        return h._json({'ok': False,
                           'error': '请求体必须是 JSON 对象'}, 400)
    _ids = body.get('ids')
    if _ids is None:
        ids = list(STATE['spectra'])
    elif not isinstance(_ids, list):
        return h._json({'ok': False,
                           'error': 'ids 必须是数组'}, 400)
    else:
        if not all(isinstance(x, str) for x in _ids):
            return h._json({'ok': False,
                               'error': 'ids 里每一项必须是字符串'}, 400)
        ids = _ids
    _ms = body.get('models')
    if _ms is not None and not isinstance(_ms, list):
        return h._json({'ok': False,
                           'error': 'models 必须是数组'}, 400)
    if isinstance(_ms, list) and not all(isinstance(x, str) for x in _ms):
        return h._json({'ok': False,
                           'error': 'models 里每一项必须是字符串'}, 400)
    spec = str(body.get('custom') or '').strip()
    # 只填了自定义电路、一个模板都没勾时，不要回落到「整个 V 族」——
    # 那会把 8–12 个模板一起跑（用户没要求，还慢几十秒）。
    models = expand_models(
        body.get('models') or ([] if spec else ['V']))
    # ---- 自定义电路：先编译校验 ----
    # 自定义电路只是**额外**候选，不是整批的前提。勾了模板、这一栏又留了
    # 半截串（编辑到一半、或上次粘贴的残留，实测就是 "R + ("）时，不该
    # 让 18 个模板全部作废——那种 400 在前端只表现为「进度 0% + 一行红
    # 字」，看着像整批拟合坏了，用户还以为是自己选的候选有问题。
    # 有其它候选就降级成「跳过自定义 + 带串提醒」，只有它单独跑才报错。
    custom = None
    custom_warn = None
    if spec:
        adv = bool(body.get('custom_adv', False))
        try:
            probe = build_circuit(spec, n_max=1.5 if adv else 1.0,
                                  neg_r=adv)
        except Exception as e:
            if not models:
                return h._json({'ok': False,
                                   'error': f'电路串解析失败：{e}'}, 400)
            custom_warn = (f'自定义电路串无效，本轮已跳过：{e}'
                           f'；其余 {len(models)} 个候选照常拟合')
            spec = ''
        else:
            if probe['nparam'] > 20:
                too_many = (f'参数太多（{probe["nparam"]} 个），'
                            f'超过 20 个基本无法定解')
                if not models:
                    return h._json({'ok': False,
                                       'error': f'{too_many}；电路串：{spec!r}'},
                                      400)
                custom_warn = f'自定义电路{too_many}，本轮已跳过'
                spec = ''
            else:
                custom = dict(spec=spec, adv=adv,
                              n_max=1.5 if adv else 1.0, neg_r=adv)
                if 'CUSTOM' not in models:
                    models = list(models) + ['CUSTOM']
    # AUTO 是 /api/models 暴露的伪模型令牌（不是固定电路），由 fit_spectrum
    # 在展开前拦截进 fit_route；不能按固定电路名白名单拒绝。
    _known = set(MODELS) | {'CUSTOM'}
    if 'AUTO' in FAMILY_MODELS:
        _known.add('AUTO')
    bad = [m for m in models if m not in _known]
    if bad:
        return h._json({'ok': False,
                           'error': f'未知电路 {bad}；用 /api/models 查可用列表'}, 400)
    models = [m for m in models if m != 'CUSTOM' or custom]
    # 起点数：默认 None = 按参数量自适应（4 参 12 / 7 参 9 / 10+ 参 8）。
    # 实测 8 起点与 16 起点收敛到同一 Rwp，耗时降到 1/3。
    _ns = body.get('n_starts')
    try:
        n_starts = (max(1, min(40, int(_ns)))
                    if _ns not in (None, '', 0) else None)
    except (TypeError, ValueError, OverflowError):
        n_starts = None
    # 自定义电路给足起点：它的初值启发式（首 R 取高频截距、其余取
    # span/2）是按「Rs + 若干相似弧」设计的，套到任意拓扑上命中率低。
    # 实测 3E-3 上 p9 电路 8 起点停在 wRwp 2.55%，16 起点到 2.22%，
    # 24/32 不再改善；单次约 1 s，值得。
    if custom and (n_starts is None or n_starts < 16):
        n_starts = 16
    auto = bool(body.get('auto', True))
    # LS-only 构建（task 4）：贝叶斯 / bmdrt 全自动引擎已移除，只接受 'ls'
    # （缺省视作 'ls'）。其它取值明确 400，不静默按最小二乘跑。
    engine = body.get('engine')
    if engine not in (None, '', 'ls'):
        return h._json({'ok': False,
                           'error': f'本构建只含加权复数最小二乘引擎，'
                                    f'不支持 engine={engine!r}'}, 400)
    allow_extrapolate = bool(body.get('allow_extrapolate', False))
    if not ids:
        return h._json({'ok': False, 'error': '没有可拟合的谱'}, 400)
    job_id = uuid.uuid4().hex[:8]
    with LOCK:
        STATE['jobs'][job_id] = dict(id=job_id, state='queued', total=len(ids),
                                     done=0, current='', errors=[],
                                     cancel=False, cancelled=False,
                                     started=time.time(),
                                     # 谱内子进度（0–1）+ 当前候选与起点
                                     sub=0.0, cur_model='',
                                     cur_start=0, cur_starts=0,
                                     updated=time.time())
        _prune_jobs()
    th = threading.Thread(target=_run_fit,
                          args=(job_id, ids, models, n_starts, auto,
                                allow_extrapolate, custom), daemon=True)
    th.start()
    _resp = {'ok': True, 'id': job_id}
    if custom_warn:
        _resp['warn'] = custom_warn
    return h._json(_resp, 202)


def _api_derive(h, u, q, body):
    raw = body
    # 按坏点下标"另存新谱"：把坏点从数据里真正剔除，生成一条新谱，
    # 原谱和原结果完全不动。前端随后用当前电路设置拟合新谱。
    # 之所以不做成"改原谱的 mask"，是因为那样必须重拟合且会覆盖结果，
    # KK 又故意用全量数据，用户看到的就是"应用了但什么都没变"。
    try:
        body = json.loads(raw.decode('utf-8'))
    except Exception as e:
        return h._json({'ok': False, 'error': str(e)}, 400)
    if not isinstance(body, dict):
        return h._json({'ok': False,
                           'error': '请求体必须是 JSON 对象'}, 400)
    sid = body.get('id')
    if not isinstance(sid, str) or not sid:
        return h._json({'ok': False, 'error': '谱 ID 非法'}, 400)
    with LOCK:
        rec = STATE['spectra'].get(sid)
        if rec is not None:
            # 锁内快照：出锁后再读 rec 的列表，可能被并发的
            # set_points/mask 改掉一半，派生出混合版本。
            rec = {k: (list(v) if isinstance(v, list) else v)
                   for k, v in rec.items()}
    if rec is None:
        return h._json({'ok': False, 'error': '谱不存在'}, 404)
    try:
        mask = sorted({int(i) for i in (body.get('mask') or [])})
    except (TypeError, ValueError):
        return h._json({'ok': False, 'error': '坏点下标必须是整数'}, 400)
    if not mask:
        return h._json({'ok': False, 'error': '没有要剔除的点'}, 400)
    f0, zr0, zi0 = (list(rec['f']), list(rec['zre']), list(rec['zim']))
    n0 = len(f0)
    if mask[0] < 0 or mask[-1] >= n0:
        return h._json({'ok': False,
                           'error': f'下标越界（谱共 {n0} 点，0–{n0-1}）'}, 400)
    drop = set(mask)
    keep = [i for i in range(n0) if i not in drop]
    if len(keep) < 4:
        return h._json({'ok': False,
                           'error': '剔除后不足 4 点，无法拟合'}, 400)
    new = {k: (list(v) if isinstance(v, list) else v)
           for k, v in rec.items()}
    new['f'] = [f0[i] for i in keep]
    new['zre'] = [zr0[i] for i in keep]
    new['zim'] = [zi0[i] for i in keep]
    new['mask'] = []
    stem = Path(str(rec.get('name') or sid)).stem
    suffix = ''
    with LOCK:
        while (sid + '_clean' + suffix) in STATE['spectra']:
            suffix = str(int(suffix or '0') + 1) if suffix else '2'
        new['id'] = sid + '_clean' + suffix
        new['name'] = f"{stem}_去{len(mask)}点.csv"
        new['notes'] = list(rec.get('notes') or []) + [
            f'由 {stem} 剔除坏点 {mask} 派生（原谱保留）']
        # 派生后点数/范围/指纹一起按新数据重算；以前只改 n/fmin/fmax，
        # zmin/zmax/im_pos_frac 留旧谱的，data_hash 还另用 json.dumps 口径。
        _spec_stats(new)
        STATE['spectra'][new['id']] = new
    sw = _save_warn()
    return h._json({'ok': True, 'id': new['id'], 'name': new['name'],
                       'n': new['n'], 'removed': len(mask),
                       **({'persist_error': sw} if sw else {})})


def _api_mask(h, u, q, body):
    raw = body
    # 坏点屏蔽：手动给下标列表，或 mode='auto' 按采纳模型的残差建议。
    # 下标一律是**导入序**（与 rec['f']/谱表顺序一致），0 基。
    try:
        body = json.loads(raw.decode('utf-8'))
    except Exception as e:
        return h._json({'ok': False, 'error': str(e)}, 400)
    if not isinstance(body, dict):
        return h._json({'ok': False,
                           'error': '请求体必须是 JSON 对象'}, 400)
    sid = body.get('id')
    if not isinstance(sid, str) or not sid:
        return h._json({'ok': False, 'error': '谱 ID 非法'}, 400)
    mode = body.get('mode')
    if mode == 'auto':
        # 自动检测：r_i = |Z_i − Z_fit_i| / |Z_i|，r > max(5×中位数, 5%)
        # 判为离群。没有拟合结果时给不出建议。
        # 注意这是**模型相关**的残差法：模型错了好点也会上榜，与坏点
        # 互相污染；要模型无关的自洽性检验用 mode='kk'（Lin-KK）。
        with LOCK:
            rec = STATE['spectra'].get(sid)
            res = STATE['results'].get(sid)
            if rec is not None:
                rec = {k: (list(v) if isinstance(v, list) else v)
                       for k, v in rec.items()}
            if isinstance(res, dict):
                res = {k: (list(v) if isinstance(v, list) else v)
                       for k, v in res.items()}
        if rec is None:
            return h._json({'ok': False, 'error': '谱不存在'}, 404)
        # 结果里 z/zfit 是实部数组，虚部单独存在 zi/zifit——以前把实部
        # 直接当 complex 读，虚部信息整列丢失，残差算成 |Re−Re|/|Re|。
        # 先确认四列都是非空数组（标量/空值直接 400，别让 len() 炸掉连接）。
        def _nonempty_arr(v):
            return isinstance(v, (list, tuple)) and len(v) > 0
        if not isinstance(res, dict) or not all(
                _nonempty_arr(res.get(k))
                for k in ('z', 'zi', 'zfit', 'zifit')):
            return h._json({'ok': False,
                               'error': '该谱还没有完整拟合结果，无法按残差检测'}, 400)
        try:
            zr = np.asarray(res['z'], float).ravel()
            zi_ = np.asarray(res['zi'], float).ravel()
            fr = np.asarray(res['zfit'], float).ravel()
            fi = np.asarray(res['zifit'], float).ravel()
        except (TypeError, ValueError, OverflowError):
            return h._json({'ok': False,
                               'error': '拟合结果数组不是数值，无法按残差检测'},
                              400)
        if not zr.size or not (zr.size == zi_.size == fr.size == fi.size):
            return h._json({'ok': False,
                               'error': '拟合曲线与残差数组长度不一致'
                                        '（旧结果可能缺曲线，请重新拟合）'}, 400)
        z = zr + 1j*zi_
        zf = fr + 1j*fi
        amp = np.abs(z)
        if not np.all(amp > 0):
            return h._json({'ok': False,
                               'error': '残差检测遇到 |Z|=0 的点，无法判相对偏差'},
                              400)
        r = np.abs(z - zf) / amp
        thr = max(5.0 * float(np.median(r)), 0.05)
        hit = np.where(r > thr)[0]
        # res['z']/res['f'] 是拟合输入（已屏蔽 + 升序），不是导入序！
        # 以前直接返回 where 的下标 → 降频导入谱建议整体错位、已有
        # mask 时还落在被屏蔽点之后。这里按频率对回原始 rec['f'] 下标。
        f0 = np.asarray(rec.get('f') or [], float).ravel()
        rf = np.asarray(res.get('f') or [], float).ravel()
        pos = {float(v): i for i, v in enumerate(f0.tolist())}
        orig = None
        if rf.size == z.size and all(float(v) in pos for v in rf.tolist()):
            orig = [pos[float(v)] for v in rf.tolist()]
        if orig is None:
            old_mask = {int(i) for i in (rec.get('mask') or [])}
            order = sorted((i for i in range(f0.size)
                            if i not in old_mask),
                           key=lambda i: float(f0[i]))
            if len(order) == z.size:
                orig = order
        if orig is None:
            return h._json({'ok': False,
                               'error': '无法把残差建议映射回原始点序'
                                        '（拟合输入点数与谱不符，请重新拟合）'},
                              400)
        sug = sorted({int(orig[int(i)]) for i in hit})
        return h._json({'ok': True, 'suggested': sug, 'threshold': thr})
    if mode == 'kk':
        # Lin-KK 检验（模型无关）：一串线性 RC 元件柔性拟合全谱，
        # 与其余谱线不自洽的点（毛刺/漂移/非线性）残差冒尖。
        # 用全量数据（不套当前 mask）——迭代用法：KK 建议 → 屏蔽 → 再 KK。
        with LOCK:
            rec = STATE['spectra'].get(sid)
            if rec is not None:
                rec = {k: (list(v) if isinstance(v, list) else v)
                       for k, v in rec.items()}
        if rec is None:
            return h._json({'ok': False, 'error': '谱不存在'}, 404)
        try:
            import ls_kk
        except Exception as e:
            return h._json({'ok': False,
                               'error': f'KK 模块不可用（需 impedance.py）：'
                                        f'{type(e).__name__}: {e}'}, 400)
        try:
            f = np.asarray(rec['f'], float)
            z = np.asarray(rec['zre'], float) + 1j*np.asarray(rec['zim'], float)
        except (KeyError, TypeError, ValueError):
            return h._json({'ok': False,
                               'error': '谱数据不完整，无法做 KK 检验'}, 400)
        try:
            g = ls_kk.lin_kk(f, z)
            r = np.sqrt(np.asarray(g['res_re'])**2
                        + np.asarray(g['res_im'])**2)
        except Exception as e:
            return h._json({'ok': False,
                               'error': f'Lin-KK 拟合失败：'
                                        f'{type(e).__name__}: {e}'}, 400)
        thr = max(5.0 * float(np.median(r)), 0.05)
        sug = [int(i) for i in np.where(r > thr)[0]]
        return h._json({'ok': True, 'suggested': sug, 'threshold': thr,
                           'kk': {'M': g['M'], 'mu': g['mu'],
                                  'r_all': float(np.sqrt(np.mean(r**2)))}})
    try:
        mask = sorted({int(i) for i in (body.get('mask') or [])})
    except (TypeError, ValueError):
        return h._json({'ok': False, 'error': '坏点下标必须是整数'}, 400)
    with LOCK:
        rec = STATE['spectra'].get(sid)
        if rec is None:
            return h._json({'ok': False, 'error': '谱不存在'}, 404)
        n = len(rec.get('f') or [])
        if mask and (mask[0] < 0 or mask[-1] >= n):
            return h._json({'ok': False,
                               'error': f'下标越界（谱共 {n} 点，0–{n-1}）'},
                              400)
        old_mask = list(rec.get('mask') or [])
        if mask != old_mask:
            # 写时复制：不原地改 STATE 里的 rec/result，避免并发拟合线程
            # 与快照序列化拿到半更新的同一对象（内存与落盘口径不一致）。
            rec2 = dict(rec)
            rec2['mask'] = mask
            STATE['spectra'][sid] = rec2
            res = STATE['results'].get(sid)
            if isinstance(res, dict):
                res2 = dict(res)
                # nmask 是「本结果拟合时用的坏点数」，不能改成新 mask
                # 长度冒充结果跟着变了；改为标 stale，界面显示⏳过期。
                prev = str(res2.get('stale') or '').strip()
                _msg = (f'坏点已改为 {len(mask)} 个（本结果按 '
                        f'{len(old_mask)} 个坏点拟合），请重新拟合')
                if not prev:
                    res2['stale'] = _msg
                elif '坏点' not in prev:
                    res2['stale'] = prev + '；' + _msg
                res2['stale_mask'] = list(mask)
                STATE['results'][sid] = res2
    sw = _save_warn()
    return h._json({'ok': True, 'mask': mask,
                       'note': '重新拟合后生效',
                       **({'persist_error': sw} if sw else {})})


def _api_job_cancel(h, u, q, body):
    one = lambda k, d='': (q.get(k) or [d])[0]
    raw = body
    """请求取消一个正在跑的拟合 job（幂等）。

    语义是「不再开始下一条谱」，不是「立刻停」：单条谱内部的 LS
    多起点 / NUTS 采样没有中断点。已完成的结果全部保留，job 的
    done 报实际完成数，state 置 'cancelled'。
    """
    try:
        body = json.loads(raw.decode('utf-8') or '{}')
    except Exception:
        body = {}
    if not isinstance(body, dict):
        return h._json({'ok': False,
                           'error': '请求体必须是 JSON 对象'}, 400)
    # do_POST 没有 do_GET 里的 one() 局部函数：此前 body 缺 id 时这里
    # 会抛 NameError 直接断连接。顺带支持 ?id=xxx 查询参数（curl 方便）。
    _qid = (parse_qs(u.query).get('id') or [''])[0]
    jid = str(body.get('id') or _qid or '')
    with LOCK:
        j = STATE['jobs'].get(jid)
        if j is None:
            return h._json({'ok': False, 'error': 'job 不存在'}, 404)
        if j.get('state') in ('done', 'error', 'cancelled'):
            return h._json({'ok': True, 'job': j,
                               'note': 'job 已结束，无需取消'})
        j['cancel'] = True
        j['cancel_at'] = time.time()
        snap = dict(j)
    return h._json({'ok': True, 'job': snap,
                       'note': '取消已登记：将在当前这条谱结束后生效'
                               '（单条谱内部不可中断）'})


def _api_set_points(h, u, q, body):
    raw = body
    # 左侧「原始数据点」表的保存。有 id → 覆盖该谱；new=True → 新建。
    # 改点等于换了数据：该谱原有的拟合结果和出图缓存必须一起清掉，
    # 否则结果表里会留着一条和数据对不上的旧结论。
    try:
        body = json.loads(raw.decode('utf-8'))
    except Exception as e:
        return h._json({'ok': False, 'error': str(e)}, 400)
    if not isinstance(body, dict):
        return h._json({'ok': False,
                           'error': '请求体必须是 JSON 对象'}, 400)
    try:
        f = np.asarray(body.get('f') or [], float)
        zre = np.asarray(body.get('zre') or [], float)
        zim = np.asarray(body.get('zim') or [], float)
    except (TypeError, ValueError):
        return h._json({'ok': False,
                           'error': '频率/实部/虚部必须都是数字'}, 400)
    if not (len(f) == len(zre) == len(zim)):
        return h._json({'ok': False,
                           'error': '三列长度不一致（%d/%d/%d）'
                                    % (len(f), len(zre), len(zim))}, 400)
    if len(f) < 4:
        return h._json({'ok': False,
                           'error': '至少需要 4 个点（拟合下限）'}, 400)
    if not (np.isfinite(f).all() and np.isfinite(zre).all()
            and np.isfinite(zim).all()):
        return h._json({'ok': False, 'error': '有非数字/NaN/Inf 的单元格'}, 400)
    if (f <= 0).any():
        return h._json({'ok': False, 'error': '频率必须 > 0（对数横轴）'}, 400)
    raw_n = len(f)
    o = np.argsort(f, kind='stable')
    f, zre, zim = f[o], zre[o], zim[o]
    # 第五轮：重复频点合并在本入口也必须做，与导入 / 快照 / 启动恢复
    # 同口径（组内取平均）；否则手工表里出现同频两点时，拟合会给它
    # 双倍权重，且这份数据落盘后和同内容的导入谱指纹也对不上。
    f, zre, zim, _dup = spectrum_io.merge_duplicate_freq(f, zre, zim)
    if f.size < 4:
        return h._json({'ok': False,
                           'error': f'合并 {_dup["merged_points"]} 个重复频率点后'
                                    f'只剩 {f.size} 点，至少需要 4 个点'}, 400)
    # 原表行号 → 排序后下标 → 合并后下标，旧 mask 靠它跟到新数据上
    _inv = np.empty(raw_n, dtype=int)
    _inv[o] = np.arange(raw_n, dtype=int)
    _map = np.asarray(_dup['index_map'], dtype=int)[_inv]
    dup_note = None
    if _dup['dup_groups']:
        dup_note = (f"重复频率点 {_dup['dup_groups']} 组"
                    f"（合并 {_dup['merged_points']} 点）已按 bm_real "
                    f"同口径取平均")
    sid = str(body.get('id') or '')
    is_new = bool(body.get('new'))
    name = str(body.get('name') or '').strip()
    with LOCK:
        if is_new:
            # id 会进 URL（/api/points?id=）和快照文件名，只留 ASCII
            # 安全字符；显示名（rec['name']）保留用户输入的原文。
            _raw = name or 'manual'
            base = re.sub(r'[^0-9A-Za-z_.-]+', '_', _raw).strip('_.-')
            if not base:
                base = 'manual'
            elif base != _raw:
                # 原名含中文/空格：保留可读的 ASCII 部分，但加前缀，
                # 免得「手工谱A」被剥成光秃秃的 'A' 看不出是哪条。
                base = 'manual_' + base
            sid = base
            _i = 2
            while sid in STATE['spectra']:
                sid = '%s_%d' % (base, _i)
                _i += 1
            rec = {'id': sid, 'notes': ['手工编辑（原始数据点表）'],
                   'condition': '', 'kind': 'manual', 'sign': 1}
        else:
            rec = STATE['spectra'].get(sid)
            if rec is None:
                return h._json({'ok': False, 'error': '谱不存在'}, 404)
            rec = {k: (list(v) if isinstance(v, list) else v)
                   for k, v in rec.items()}
        old_n = len(rec.get('f') or ()) if not is_new else 0
        old_mask = list(rec.get('mask') or [])
        rec.update(
            name=(name or rec.get('name') or sid),
            f=f.tolist(), zre=zre.tolist(), zim=zim.tolist())
        if dup_note:
            rec['notes'] = list(rec.get('notes') or []) + [dup_note]
        # 点数变了旧坏点下标失效；点数没变也要按「排序 + 去重合并」
        # 的映射重排（导入谱可能是降频顺序，排序后下标会翻转）。
        if raw_n != old_n:
            rec['mask'] = []
        elif old_mask:
            rec['mask'] = sorted({int(_map[i]) for i in old_mask
                                  if 0 <= int(i) < raw_n})
        # 第五轮：data_hash 按最终三列数据统一计算（不再写 None），
        # 派生元数据一并按合并后的数据重算。
        _spec_stats(rec)
        STATE['spectra'][sid] = rec
        STATE['results'].pop(sid, None)
    sw = _save_warn()
    return h._json({'ok': True, 'id': sid, 'n': int(len(f)),
                       'note': '已写入；该谱原有的拟合结果已清除',
                       **({'merged_duplicates': int(_dup['merged_points'])}
                          if _dup['dup_groups'] else {}),
                       **({'persist_error': sw} if sw else {})})


def _api_set_condition(h, u, q, body):
    raw = body
    try:
        body = json.loads(raw.decode('utf-8'))
    except Exception as e:
        return h._json({'ok': False, 'error': str(e)}, 400)
    if not isinstance(body, dict):
        return h._json({'ok': False,
                           'error': '请求体必须是 JSON 对象'}, 400)
    sid = body.get('id')
    if sid is not None and not isinstance(sid, str):
        return h._json({'ok': False, 'error': '谱 ID 非法'}, 400)
    cond = str(body.get('condition') or '').strip()[:40]
    if not _safe_name(cond or 'x'):
        return h._json({'ok': False, 'error': f'非法组名：{cond}'}, 400)
    cond_use = _canon_cond(cond)
    with LOCK:
        rec = STATE['spectra'].get(sid)
        if rec is None:
            return h._json({'ok': False, 'error': '谱不存在'}, 404)
        rec2 = dict(rec)
        rec2['condition'] = cond_use
        # task 7：条件名由用户显式设置 → 来源标 user（旧记录无 meta_src 时先补）
        _ensure_spec_meta(rec2)
        _src = dict(rec2.get('meta_src') or {})
        _src['condition'] = 'user' if cond_use else 'missing'
        rec2['meta_src'] = _src
        STATE['spectra'][sid] = rec2
        res = STATE['results'].get(sid)
        if isinstance(res, dict):
            res2 = dict(res)
            res2['condition'] = cond_use
            STATE['results'][sid] = res2
    sw = _save_warn()
    return h._json({'ok': True, 'condition': cond_use,
                       'meta_src': _src,
                       **({'persist_error': sw} if sw else {})})


def _api_set_meta(h, u, q, body):
    """结构化实验条件设置（task 7）：POST {id, meta: {字段: 值}}。

    只接受 panel_state.SPEC_META_FIELDS 里的字段（电极/批次/电解液/温度/pH/
    反应物/浓度/测试顺序/时间）；值为 null 或空串表示清空并把来源标 missing，
    否则来源标 user。数值字段（temperature_C / pH / reactant_conc）接受数值
    或可解析的数值字符串，其余为 ≤80 字符字符串；非标量（dict/list/bool）
    一律 400。返回该谱更新后的 meta / meta_src。
    """
    raw = body
    try:
        body = json.loads(raw.decode('utf-8'))
    except Exception as e:
        return h._json({'ok': False, 'error': str(e)}, 400)
    if not isinstance(body, dict):
        return h._json({'ok': False,
                        'error': '请求体必须是 JSON 对象'}, 400)
    sid = body.get('id')
    if not isinstance(sid, str) or not sid:
        return h._json({'ok': False, 'error': '谱 ID 非法'}, 400)
    upd = body.get('meta')
    if not isinstance(upd, dict):
        return h._json({'ok': False, 'error': 'meta 必须是对象'}, 400)
    unknown = [str(k) for k in upd if k not in SPEC_META_FIELDS]
    if unknown:
        return h._json({'ok': False,
                        'error': f'未知实验条件字段 {unknown}；'
                                 f'可用字段：{list(SPEC_META_FIELDS)}'}, 400)
    new_vals = {}
    for k, v in upd.items():
        if v is None:
            new_vals[k] = None
            continue
        if isinstance(v, bool) or isinstance(v, (dict, list, tuple)):
            return h._json({'ok': False,
                            'error': f'{k} 必须是标量（字符串或数值）'}, 400)
        if isinstance(v, str):
            sv = v.strip()
            if not sv:
                new_vals[k] = None
                continue
            if k not in SPEC_META_NUMERIC:
                new_vals[k] = sv[:80]
                continue
            try:
                fv = float(sv)
            except (TypeError, ValueError):
                return h._json({'ok': False,
                                'error': f'{k} 必须是数值'}, 400)
            if not np.isfinite(fv):
                return h._json({'ok': False,
                                'error': f'{k} 必须是有限数值'}, 400)
            new_vals[k] = fv
        elif isinstance(v, (int, float, np.integer, np.floating)):
            fv = float(v)
            if k not in SPEC_META_NUMERIC:
                new_vals[k] = str(v)[:80]
            elif not np.isfinite(fv):
                return h._json({'ok': False,
                                'error': f'{k} 必须是有限数值'}, 400)
            else:
                new_vals[k] = fv
        else:
            return h._json({'ok': False,
                            'error': f'{k} 类型不支持'}, 400)
    with LOCK:
        rec = STATE['spectra'].get(sid)
        if rec is None:
            return h._json({'ok': False, 'error': '谱不存在'}, 404)
        rec2 = dict(rec)
        _ensure_spec_meta(rec2)
        m = dict(rec2.get('meta') or {})
        src = dict(rec2.get('meta_src') or {})
        for k, v in new_vals.items():
            m[k] = v
            src[k] = 'missing' if v is None else 'user'
        rec2['meta'] = m
        rec2['meta_src'] = src
        STATE['spectra'][sid] = rec2
    sw = _save_warn()
    return h._json({'ok': True, 'id': sid, 'meta': m, 'meta_src': src,
                    **({'persist_error': sw} if sw else {})})


def _api_dedup(h, u, q, body):
    with LOCK:
        groups = {}
        for sid, s in STATE['spectra'].items():
            _dh = s.get('data_hash')
            if _dh:
                groups.setdefault(_dh, []).append(sid)
        drop = []
        for _h, ids in groups.items():
            if len(ids) < 2:
                continue
            # 同数据保留「已有拟合结果」的那条（并列时留先导入的）；
            # 其余连同结果移入回收站（可撤销），不再无声删除。
            keep = next((sid for sid in ids
                         if isinstance(STATE['results'].get(sid),
                                       dict)), ids[0])
            drop.extend(sid for sid in ids if sid != keep)
        for sid in drop:
            spec = STATE['spectra'].pop(sid, None)
            res = STATE['results'].pop(sid, None)
            if spec is not None:
                _trash_put(sid, spec, res)
        trash_n = len(STATE['trash'])
        dropped_n = int(STATE.get('trash_dropped') or 0)
    sw = _save_warn() if drop else None
    return h._json({'ok': True, 'removed': len(drop), 'ids': drop,
                       'trash_n': trash_n,
                       'trash_dropped': dropped_n,
                       **({'persist_error': sw} if sw else {})})


def _api_remove(h, u, q, body):
    raw = body
    try:
        body = json.loads(raw.decode('utf-8'))
    except Exception:
        body = {}
    if not isinstance(body, dict):
        return h._json({'ok': False,
                           'error': '请求体必须是 JSON 对象'}, 400)
    sid = body.get('id')
    if not isinstance(sid, str) or not sid:
        return h._json({'ok': False, 'error': '谱 ID 非法'}, 400)
    with LOCK:
        spec = STATE['spectra'].pop(sid, None)
        res = STATE['results'].pop(sid, None)
        existed = spec is not None
        if existed:
            _trash_put(sid, spec, res)
    if not existed:
        # 与 /api/mask、/api/set_condition 一致：不存在的谱报 404，
        # 不能让前端以为「已删除」而把还没删的条目从勾选里清掉。
        return h._json({'ok': False, 'error': '谱不存在'}, 404)
    sw = _save_warn()
    return h._json({'ok': True, 'removed': 1, 'id': sid,
                       **({'persist_error': sw} if sw else {})})


def _api_restore(h, u, q, body):
    raw = body
    try:
        body = json.loads(raw.decode('utf-8'))
    except Exception:
        body = {}
    if not isinstance(body, dict):
        return h._json({'ok': False,
                           'error': '请求体必须是 JSON 对象'}, 400)
    restore_all = str(body.get('all') or '').lower() in (
        '1', 'true', 'yes', 'on')
    with LOCK:
        if restore_all:
            ids = list(STATE['trash'])
            if not ids:
                return h._json({'ok': False, 'error': '回收站是空的'}, 404)
            restored = renamed = skipped = 0
            for k in ids:
                item = STATE['trash'].pop(k, None)
                got = _restore_one(k, item)
                if got is None:
                    skipped += 1
                    continue
                restored += 1
                renamed += int(got[1])
            return_id = f'{restored} 条'
            n_restored = restored
        else:
            sid = body.get('id') or next(reversed(list(STATE['trash'])), None)
            if not isinstance(sid, str):
                return h._json({'ok': False,
                                   'error': '回收站条目 ID 非法'}, 400)
            item = STATE['trash'].get(sid)
            if item is None:
                return h._json({'ok': False,
                                   'error': '回收站里没有这条谱'}, 404)
            STATE['trash'].pop(sid, None)
            got = _restore_one(sid, item)
            if got is None:
                sw = _save_warn()
                return h._json(
                    {'ok': False, 'error': '回收站条目损坏，无法恢复'},
                    400,
                    extra=({'persist_error': sw} if sw else None))
            return_id, _ren = got
            renamed, skipped = int(_ren), 0
            n_restored = 1
    sw = _save_warn()
    return h._json({'ok': True, 'id': return_id,
                       'restored': n_restored,
                       'renamed': renamed,
                       **({'skipped': skipped} if skipped else {}),
                       'trash_cap': TRASH_MAX,
                       'trash_dropped': int(STATE.get('trash_dropped') or 0),
                       'n_spectra': len(STATE['spectra']),
                       **({'persist_error': sw} if sw else {})})


def _api_clear(h, u, q, body):
    with LOCK:
        removed = len(STATE['spectra'])
        for sid in list(STATE['spectra']):
            _trash_put(sid, STATE['spectra'][sid],
                       STATE['results'].get(sid))
        STATE['spectra'].clear(); STATE['results'].clear()
        trash_n = len(STATE['trash'])
        dropped = int(STATE.get('trash_dropped') or 0)
    sw = _save_warn()
    return h._json({'ok': True, 'removed': removed,
                       'trash_n': trash_n, 'trash_cap': TRASH_MAX,
                       'trash_dropped': dropped,
                       **({'persist_error': sw} if sw else {})})


def _api_session_save(h, u, q, body):
    raw = body
    try:
        body = json.loads(raw.decode('utf-8')) if raw else {}
    except Exception:
        body = {}
    if not isinstance(body, dict):
        return h._json({'ok': False,
                           'error': '请求体必须是 JSON 对象'}, 400)
    # label 用与文件名同一套安全字符（含 & / + 等会变成 _），避免
    # 存下的快照文件名通不过读取校验。
    label = re.sub(r'[^0-9A-Za-z_\-\u4e00-\u9fff.]+', '_',
                   str(body.get('name') or ''))
    label = re.sub(r'\.{2,}', '.', label).strip('_.')[:40].rstrip('_.')
    payload = _snapshot_payload()
    base = (f'{SNAP_PREFIX}{time.strftime("%Y%m%d_%H%M%S")}'
            f'_{payload["n_spectra"]}sp_{payload["n_results"]}res')
    try:
        text = json.dumps(_finite(payload), ensure_ascii=False, indent=1)
    except Exception as e:
        return h._json({'ok': False,
                           'error': f'快照序列化失败：'
                                    f'{type(e).__name__}: {e}'}, 500)
    with _SNAP_LOCK:
        name = base + ('_' + label if label else '') + '.json'
        while (SNAP_DIR / name).exists():   # 同一秒内连点两次/并发
            name = base + '_' + uuid.uuid4().hex[:4] + '.json'
        path = SNAP_DIR / name
        tmp = path.with_name(
            f'{path.stem}.{uuid.uuid4().hex[:8]}.tmp')
        try:
            tmp.write_text(text, encoding='utf-8')
            os.replace(tmp, path)           # 原子落盘，唯一临时名
            size = path.stat().st_size
        except Exception as e:
            try:
                tmp.unlink()
            except OSError:
                pass
            return h._json({'ok': False,
                               'error': f'快照保存失败：'
                                        f'{type(e).__name__}: {e}'}, 500)
    return h._json({'ok': True, 'name': name, 'path': str(path),
                       'n_spectra': payload['n_spectra'],
                       'n_results': payload['n_results'],
                       'bytes': size})


def _api_session_load(h, u, q, body):
    raw = body
    try:
        body = json.loads(raw.decode('utf-8'))
    except Exception as e:
        return h._json({'ok': False, 'error': f'请求不是合法 JSON：{e}'}, 400)
    if not isinstance(body, dict):
        return h._json({'ok': False,
                           'error': '请求体必须是 JSON 对象'}, 400)
    content = body.get('content')
    name = str(body.get('name') or '')
    if content is not None:
        try:
            payload = json.loads(content) if isinstance(content, str) else content
        except Exception as e:
            return h._json({'ok': False,
                               'error': f'快照 JSON 解析失败：{e}'}, 400)
        src = '上传文件'
    else:
        if not _snap_name_ok(name):
            return h._json({'ok': False, 'error': '快照文件名非法'}, 400)
        path = SNAP_DIR / name
        if not path.exists():
            return h._json({'ok': False, 'error': '快照不存在'}, 404)
        try:
            payload = json.loads(path.read_text(encoding='utf-8'))
        except Exception as e:
            return h._json({'ok': False,
                               'error': f'快照读取失败：{e}'}, 500)
        src = name
    if not isinstance(payload, dict):
        return h._json({'ok': False, 'error': '快照内容不是对象'}, 400)
    if payload.get('format') not in (None, 'eis-session'):
        return h._json({'ok': False, 'error': '不是 EIS 会话快照'}, 400)
    _sp_raw = payload.get('spectra')
    _rs_raw = payload.get('results')
    sp = {} if _sp_raw is None else _sp_raw
    rs = {} if _rs_raw is None else _rs_raw
    if not isinstance(sp, dict) or not isinstance(rs, dict):
        return h._json({'ok': False, 'error': '快照结构不正确'}, 400)
    # T09：改动任何现有状态之前先整体校验。校验不过直接拒绝，
    # replace 不再出现「先清空、后灌入损坏数据」。
    sp_ok, errs = _snap_check_spectra(sp)
    rs_ok = {}
    for k, v in rs.items():
        if not isinstance(v, dict) or not isinstance(k, str) \
                or not k or len(k) > 80:
            errs.append(f'结果 {str(k)[:30]!r}：对象非法')
            continue
        if not isinstance(v.get('chosen'), str) or not v.get('chosen'):
            errs.append(f'结果 {k}：缺 chosen 字段')
            continue
        rs_ok[k] = v
    if errs:
        return h._json({
            'ok': False, 'error': '快照校验失败，未做任何改动',
            'details': errs[:12], 'n_errors': len(errs)}, 400)
    mode = str(body.get('mode') or 'merge').lower()
    _nd = _normalize_diffusion_bmd(rs_ok)
    if _nd:
        print(f'[session/load] 旧扩散名归一化：{_nd} 个候选 '
              f'diffusion_bmd Ws→Winf', flush=True)
    _slim_plot_curves(rs_ok)
    _nb = _rebuild_plot_curves(rs_ok)
    if _nb:
        print(f'[session/load] 已按模型参数重建绘图曲线：{_nb} 条',
              flush=True)
    with LOCK:
        pre_s = set(STATE['spectra'])
        if mode == 'replace':
            STATE['spectra'].clear(); STATE['results'].clear()
        # T10：merge 的同 ID 冲突不再静默覆盖——进来的谱改 ID 另存
        # （与导入重名同规则），结果跟着新 ID；明确报冲突数。
        conflicts = 0
        remap = {}
        for k, v in sorted(sp_ok.items()):
            tgt = k
            cur = STATE['spectra'].get(k)
            _h_new = v.get('data_hash')
            _h_cur = cur.get('data_hash') if cur is not None else None
            # 两边都有指纹且相同才算同一份；任一边缺失（旧快照/旧状态）
            # 不能当相等——None == None 曾让 merge 静默覆盖同名谱。
            if cur is not None and not (
                    _h_cur and _h_new and _h_cur == _h_new):
                tgt = f'{k}_{uuid.uuid4().hex[:4]}'
                while tgt in STATE['spectra']:
                    tgt = f'{k}_{uuid.uuid4().hex[:4]}'
                remap[k] = tgt
                conflicts += 1
            vv = dict(v)
            vv['id'] = tgt
            STATE['spectra'][tgt] = vv
        added_r = dropped_r = 0
        for k, v in sorted(rs_ok.items()):
            tgt = remap.get(k, k)
            if tgt not in STATE['spectra']:
                dropped_r += 1        # 悬空引用：谱没进来，结果不跟
                continue
            if tgt in STATE['results']:
                conflicts += 1
            else:
                added_r += 1
            vv = dict(v)
            vv['id'] = tgt
            STATE['results'][tgt] = vv
        # new_spectra 语义不变：加载前不存在的 ID 数
        # 载入可能整批替换结果（同 id 不同曲线）：清掉 adopt 补算缓存
        _ADOPT_MEMO.clear()
        added_s = sum(1 for k in sp_ok if k not in pre_s)
        sw = _save_warn()
    return h._json({
        'ok': True, 'source': src, 'mode': mode,
        'loaded_spectra': len(sp_ok), 'loaded_results': len(rs_ok),
        'new_spectra': added_s, 'new_results': added_r,
        'conflicts': conflicts, 'dropped_results': dropped_r,
        'n_spectra': len(STATE['spectra']),
        'n_results': len(STATE['results']),
        **({'persist_error': sw} if sw else {})})
