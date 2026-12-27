# B-3.2.4 验收清单 — 证据矩阵（第二轮，待人工确认）

> 本文件只做**证据补全**，不运行测试、不改生产代码、不冻结判据。
> 每条按「代码位置 / 实际表达式 / 实际返回结构 / 调用方如何解释 / 已有测试」五项给出。
> 三分类标记：
> - **[明确]** 代码明文规定、可直接当验收条目；
> - **[可见无测]** 代码可见但无测试覆盖，需新增测试才能当验收条目；
> - **[待定]** 依赖调用方解释或需人为定义，不能直接当判据。
>
> 代码基线：`panel/fit_engine.py`、`panel/server.py`（与 `LS拟合绿色版/app/panel` 同源）。
> 行号对应本轮读取时的文件状态。

---

## 0. 先回答评审点名要澄清的 7 个问题

### 0.1 `adopt=None` 的真实语义 —— **[待定，且被两处解释成不同含义]**

`adopt_gate()`（fit_engine.py:1792-1881）返回：
- `None`：**没有触发采纳门槛**。触发 None 的条件有三类：
  1. `chosen` 为空（1814-1815 `if not chosen: return None`）；
  2. `rwp_by_model` 里没有有限值（1833-1834 `if not vals: return None`）；
  3. `chosen` 的 rwp 非有限或 `best<=0`（1840-1841）；
  4. `cur <= max(1.5*best, best+0.8)` 且中段侧翼未触发（1870-1872）。
- `dict(ok=False, gate='rwp'|'mid', ...)`：触发门槛。

**注意**：`None` 既可能是「确实可采纳」，也可能是「输入不足以下判」（chosen 空/无有限 rwp）。这两者当前**不可区分**。

调用方对 `None` 的解释出现分歧：
- `server._effective_model`（server.py:1576）：`if ch and ch != 'NONE' and _adopt_of(rec) is None: return ch` → 把 None 当成「用 chosen 画线/引用」。
- `server.py:1195`：`verdict = '不可引用' if (adopt and adopt.get('ok') is False) else '采纳'` → None 显示为「采纳」。

结论：`adopt=None` 在生产里**被当作「可采纳」使用**，但函数本身无法区分「可采纳」与「无法判定」。验收若要断言「None=可采纳」，必须先定义并区分这两种情形，否则会把「无法判定」误当「通过」。**这是需人为定义的行为，不能直接冻结为判据。**

### 0.2 `chosen=None` 的实际触发条件 —— **[明确]**

`decide()`（fit_engine.py:1915-2417）里 `chosen=None` 有两处：
- **A. 全部候选被硬门剔除**（2120-2136）：`ok = [m for m in order if not diag[m]['hard'] and np.isfinite(bic)]`，`if not ok: chosen=None`，reason 列出 winner 被剔原因。**不塞假 fallback**。
- **B. 弧尾复核真外推**（2268-2284）：`chosen` 已选、`not arc_closed`、未允许外推、且最慢峰位 `< f_lo/2` → `chosen=None`。

另外 `server.py:809` 在**落盘层**把 `cm or 'NONE'` 写成字符串 `'NONE'`（`cm` 来自 `out['chosen']`）。所以：
- 引擎层：`chosen` 可能是 `None`；
- 服务层落盘：`chosen` 变成字符串 `'NONE'`。

二者是同一状态在不同层的两种表示，**不能混为一谈**（见 0.5）。

### 0.3 `_fallback_for` 的真实排序规则 —— **[明确]**

fit_engine.py:756-765：
```
ms = list(dict.fromkeys(models or FAMILY_MODELS['V']))
if ms and all(m in NA_ALL for m in ms):
    return 'T15_bmdrt_adr' if 'T15_bmdrt_adr' in ms else ms[0]      # C2
if FALLBACK in ms:
    return FALLBACK                                                  # C1: 'M3_arc_W'
return min(ms, key=lambda m: (_k_of(m) or 99, len(m))) if ms else FALLBACK   # C3
```
所以「最简单」的**真实规则**是：按 `(K 或 99, 名字长度)` 升序取最小，即先比 K（无 K 记 99），K 相同再比名字长度。**不是**主观复杂度判断。

另外 fit_spectrum.py:2855-2859 有一层**调用方二次修正**：
```
fb = _fallback_for(base)
if fb == FALLBACK and all(m.startswith('V-K') for m in base):
    fb = min(base, key=lambda m: (_k_of(m) or 99, len(m)))
```
即候选池全是 V-K* 时，`M3_arc_W` 会被替换成池内 K 最小的 V-K*。**验证 `_fallback_for` 单元行为时必须区分「函数返回值」与「fit_spectrum 最终采用的 fb」。**

### 0.4 非有限 BIC / RWP 的处理 —— **[明确]**

- BIC：`decide` 的 `ok` 过滤（2120-2121）用 `np.isfinite(fits[m].get('bic', np.nan))`。**NaN 与 Inf 都被 `np.isfinite` 判为 False，同一处理**（都排除出 `ok`）。
- `order = sorted(fits, key=lambda m: fits[m]['bic'])`（1943）：若含 NaN，排序行为不确定（Python 中 NaN 比较恒 False，位置取决于初始顺序）。**这是隐患，但代码未显式处理**。
- RWP：`_resid_quality`（1389-1424）在 `den<=0` 时返回 `nan`。`adopt_gate` 收集 `vals` 时用 `np.isfinite`（1823）过滤，非有限不进 `best`。
- `adopt_gate` 对 `chosen` 自身 rwp 非有限：1840 `if not np.isfinite(cur) or best <= 0: return None` → 落回 None（见 0.1，会被当「可采纳」）。

结论：BIC 的 NaN/Inf 在 `ok` 过滤层面等价，但 `order` 排序对 NaN 无保护；RWP 非有限在 adopt_gate 里等价于「不参与 best」。**`order` 对 NaN 的排序是「可见无测」的隐患，需专门测试。**

### 0.5 空 fits 与 NONE 分支的差别 —— **[明确，但属不同层]**

- **空 fits**（`{}`）：`decide` 中 `order = sorted({}, ...) = []`，`winner = order[0]` → **IndexError**（1943-1944 无空判）。即 `decide({}, ...)` 会抛异常，不会返回 `chosen=None`。→ 空 fits 是**输入异常**，需由调用方拦截，不是 decide 的正常分支。
- **NONE**：是 `chosen` 的字符串取值 `'NONE'`，只出现在 `server.py:809` 落盘层（`cm or 'NONE'`）。`_adopt_of` 显式判 `ch == 'NONE'` 返回 None（server.py:999）。
- **`chosen=None`**（引擎层）：见 0.2，是全候选被剔或弧尾外推。

三者关系：空 fits（异常）→ 引擎层 `chosen=None`（正常拒识）→ 落盘层 `'NONE'`（字符串表示）。**不能合并成一个测试。**

### 0.6 `fit_one` 异常属于哪一层 —— **[明确]**

`fit_one` 本身抛异常时（fit_engine.py:1136-1142 `resid_phys` 抛 `FloatingPointError` 等），**异常处理在 `fit_spectrum` 的调度循环**（2982-2986）：
```
except Exception as e:
    fits[m] = dict(model=m, params={}, p=None, rmse=inf, bic=inf,
                   zmodel=None, rwp=inf, rwp_w=inf, acf=nan,
                   frac_best=0.0, max_corr=nan, q_bound=False, error=...)
```
所以 D1 是**拟合调度层（fit_spectrum）的异常隔离**，不是四个决策函数自身行为。应单列 L2 测试。

### 0.7 E1–E4 中哪些结果无法预先保证 —— **[待定，必须改成可观察记录]**

- **E1 干净双弧 → verdict='采纳'**：**不可保证**。`chosen` 还取决于候选池（`fit_spectrum` 默认 V 族 K=1..4×扩散）、每档拟合结果、硬门、BIC 近优简约、ZARC→RC 降维、adopt 门槛。可能被降维成 RC、可能 chosen≠V-K2-ZARC。
- **E2 低 τ 比 → adopt 或参数退化被标注**：**不可保证**。若两侧都过硬门且 rwp 相近，`adopt=None`；参数退化是否「被标注」取决于 `rel_se` 是否 >0.5 触发硬门，未触发则不会出现在 reason 里。
- **E3 单弧谱喂 K2 → 被 arc_at_lo 或 τ 门拦下**：**不可保证**。多余弧可能以很小的 R 但未贴下界（>1.02×lo）存在，`arc_at_lo` 不触发；τ 间距也可能 >0.5 dec。
- **E4 30dB → 拒识**：**不可保证**。噪声大小 ≠ 不可采纳；若拟合仍收敛且 rwp<10%，`decide` 可能正常采纳。

结论：E 组只能**记录实际返回值**（chosen/reason/adopt/gates/ranking），**不得预设通过或拒识**。这与评审意见一致。

---

## 1. A 组：拒识硬门（decide 内逐候选）

| 项 | 代码位置 | 实际表达式 | 返回/落点 | 分类 |
|---|---|---|---|---|
| A1 frac_best<0.5 | fit_engine.py:2022-2038 | `if dg.get('frac_best',1.0) < 0.5:` → `if md_.get('custom'): warn.append(...)` `else: hard.append(...)` | 仅 **custom=False（NA 族）**进 hard；custom=True 只 warn；`frac_best` 缺失默认 1.0（不触发） | **[明确]** |
| A2 rel_se>0.5 | fit_engine.py:2045-2052 | `for nm3,v3 in rel.items(): if not nm3.startswith('R') or not finite: continue; if v3>0.5: hard.append(...) elif v3>0.2: warn` | 只对名字以 `R` 开头且有限的项；>0.5 hard，>0.2 warn | **[明确]** |
| A3 CPE n 贴界 | fit_engine.py:2001-2003 | `ns=[v for kk,v in p.items() if _cpe_index_name(kk)]; if not all(0.32<v<0.98 for v in ns) if ns else False: hard.append('CPE 指数贴界')` | **逐一检查所有 CPE 指数参数**（n/n1/n2/n_b…，由 `_cpe_index_name` 827-834 匹配 `n_?[A-Za-z0-9]*`）；无 n 参数则跳过 | **[明确]** |
| A4 q_bound | fit_engine.py:2004-2005 | `if dg.get('q_bound',False): hard.append('Q 贴界（对数空间）')` | 由 `_diag_from_p` 1049-1058 计算：对数空间离任一端 <2% | **[明确]** |
| A5 arc_at_lo | fit_engine.py:2013-2016 | `_alo=dg.get('arc_at_lo') or []; if _alo: hard.append(...)` | `_diag_from_p` 1061-1069：`R[i] <= lo[i]*1.02` 的 R 名 | **[明确]** |
| A6 τ_sep<0.5dec | fit_engine.py:2077-2081 | `ids,taus=_tau_list(p); tau_sep=max(log10(max/min),0) if len(taus)>=2 and min>0 else nan; if len(taus)>=2 and finite and tau_sep<0.5: hard` | 对象=各弧 τ=(R·Q)^(1/n)；单位=decade(log10)；**仅 ≥2 弧**才判 | **[明确]** |
| A7 Rs 偏差>25% | fit_engine.py:1977-1982 | `rs_dev=100*(rs-rs_hf)/rs_hf; if abs>25: hard elif abs>10: warn` | `rs_hf` 默认 `median(z.real[-3:])`；custom 拓扑用 `zmodel[-1].real` | **[明确]** |
| A8 弧尾外推 | fit_engine.py:2095-2101 | `if not arc_closed and not allow_extrapolate: _ts=_slow_tau(p); if _ts and f_lo: _fa=1/(2π_ts); if _fa<f_lo/2: hard` | 顺序：先判 arc_closed（`f_peak>0.15` 或 None），再判 allow_extrapolate，再比 f_lo/2 | **[明确]** |
| A9 全被剔→chosen=None | fit_engine.py:2120-2136 | `ok=[...]; if not ok: chosen=None; reason=...` | **代码实际返回 chosen=None**（非期望），并列出 winner 被剔原因；不塞假 fallback | **[明确]** |

补充（A 组未列但同层）：
- `skipped` 候选（前瞻/C4 剪枝）进 hard（1962-1963）。
- 未收敛 `opt.converged is False` 进 hard（1965-1968）。
- 扩散顶替 `_usurp_diagnose`（1658-1723）进 hard（2017-2018）。

---

## 2. B 组：采纳门槛（adopt_gate）

| 项 | 代码位置 | 实际表达式 | 返回/落点 | 分类 |
|---|---|---|---|---|
| B1 全谱超门 | fit_engine.py:1870-1881 | `if cur <= max(1.5*best, best+0.8): ... else: return dict(ok=False, gate='rwp', model, rwp_w, best, ratio)` | 边界：`cur == max(...)` 时走 **<=** 分支（不触发 rwp 门）；`best=min(所有有限 rwp)`，**含 chosen 自身** | **[明确]** |
| B2 中段侧翼 | fit_engine.py:1844-1878 | `cond = mv>0 and mid_of[chosen]/mv>=1.8 and mid_of[chosen]-mv>=0.5 and rw<=cur*1.0 and cur-rw>=0.3`；命中→`gate='mid'` | `mid` 来自 `band.mid`（`_band_resid` 1355-1386，按 log f 三分位）；需 `len(mid_of)>=2` 且 chosen 在 mid_of | **[明确]** |
| B3 可采纳 | fit_engine.py:1814-1841,1870-1872 | 命中 `cur<=max(...)` 且无 mid_flank → `return None` | **None 语义见 0.1：既含「可采纳」也含「无法判定」，不可直接断言** | **[待定]** |
| B4 采纳池口径 | fit_engine.py:2293-2300；server.py:1023-1030 | decide：`adopt_pool=[m for m in order if not unconverged]`；`_adopt_of`：`conv_fits=[...]`，全未收敛时 `conv_fits=fits`（兜底） | 两处**兜底策略不同**：decide 不兜底（全未收敛则 adopt_pool 空→vals 空→None），`_adopt_of` 兜底回全池 | **[可见无测]** 需独立测试，非 adopt_gate 单元 |

边界补充（B1）：
- `best` 计算范围：`rwp_by_model` 中所有 `np.isfinite` 值（1817-1835）。
- chosen 是否参与 best：是（chosen 在 rwp_by_model 里，若有限则参与）。
- 非有限 RWP：不参与 best；chosen 自身非有限 → 1840 返回 None。

---

## 3. C 组：回退

| 项 | 代码位置 | 实际表达式 | 返回/落点 | 分类 |
|---|---|---|---|---|
| C1 含 M3_arc_W | fit_engine.py:761-762 | `if FALLBACK in ms: return FALLBACK`（`FALLBACK='M3_arc_W'`，560） | 直接返回 `M3_arc_W` | **[明确]** |
| C2 全 n/a 族 | fit_engine.py:759-760 | `if ms and all(m in NA_ALL for m in ms): return 'T15_bmdrt_adr' if 'T15_bmdrt_adr' in ms else ms[0]` | 返回 T15 或池首 | **[明确]** |
| C3 无 M3_arc_W | fit_engine.py:765 | `return min(ms, key=lambda m: (_k_of(m) or 99, len(m))) if ms else FALLBACK` | 真实排序=(K 或 99, 名字长度)；**非主观复杂度** | **[明确]** |
| C4 fallback 不在 fits | fit_engine.py:1942 | `fallback = fallback if fallback in fits else FALLBACK` | decide 内回落常量 | **[明确]** |
| C5 状态副作用 | zarc_rc_reduction_integration.py:741-742；fit_spectrum 2855-2860 | 降维钩子会 `fits[target]=final_raw`（写回）；`_fallback_for` 只读 `base` 不改 fits | **`decide` 内可能新增 fits 键（降维）**；回退选择本身不改 fits | **[可见无测]** 需专门测状态完整性 |

---

## 4. D 组：异常处理（按评审要求拆分）

### D-1 决策函数输入异常
| 项 | 代码位置 | 实际表达式 | 返回/落点 | 分类 |
|---|---|---|---|---|
| D1a 空 fits | fit_engine.py:1943-1944 | `order=sorted(fits,...); winner=order[0]` | **IndexError**（无空判）→ 调用方须拦截 | **[明确]** |
| D1b 全 BIC 非有限 | fit_engine.py:2120-2136 | `ok=[m for m in order if finite(bic)]; if not ok: chosen=None` | `chosen=None`，不崩；但 `winner=order[0]` 可能是非有限者 | **[明确]** |
| D1c NaN 排序 | fit_engine.py:1943 | `sorted(fits, key=lambda m: fits[m]['bic'])` | NaN 位置不确定（未显式处理） | **[可见无测]** |

### D-2 拟合候选执行异常（调度层）
| 项 | 代码位置 | 实际表达式 | 返回/落点 | 分类 |
|---|---|---|---|---|
| D2a fit_one 抛异常 | fit_engine.py:2982-2986 | `except Exception as e: fits[m]=dict(bic=inf,rwp_w=inf,error=...)` | 该候选填 inf 占位，其余候选继续 | **[明确]** 属 fit_spectrum 层 |
| D2b 剪枝跳过 | fit_engine.py:2913-2934 | `fits[m]=dict(...,skipped=True,skip_reason=...)` | 占位 skipped | **[明确]** |

### D-3 全候选失败
| 项 | 代码位置 | 实际表达式 | 返回/落点 | 分类 |
|---|---|---|---|---|
| D3 | fit_engine.py:2120-2136 | 同 D1b | `chosen=None` + reason | **[明确]** |

### D-4 空候选池及 NONE
| 项 | 代码位置 | 实际表达式 | 返回/落点 | 分类 |
|---|---|---|---|---|
| D4a `_adopt_of` 空/NONE | server.py:995-1000 | `if not rec or rec.get('adopt') is not None: return ...; if not ch or ch=='NONE' or not fits: return None` | 返回 None，不抛 | **[明确]** |
| D4b decide 空 fits | fit_engine.py:1943 | 同 D1a | IndexError | **[明确]** |

---

## 5. E 组：端到端（只记录，不预设）

| 项 | 场景 | 可观察记录字段（来自 `fit_spectrum` 返回 3051-3054 + `dec` 2411-2417） | 不可预设 |
|---|---|---|---|
| E1 | 干净双弧 τ≈10, 60dB | `chosen, reason, adopt, gates, ranking, dbic_chosen, low_f_reliability` | 不能预设 chosen=V-K2-ZARC 或 verdict='采纳' |
| E2 | 低 τ 比 1.5 双弧 | 同上 + `gates[m].hard` 里是否含 rel_se/τ_sep | 不能预设 adopt 非 None 或参数退化被标注 |
| E3 | 单弧谱喂默认 V 池 | 同上 + 多余弧候选的 `arc_at_lo`/`tau_sep` | 不能预设 K2 必被拦 |
| E4 | 30dB 高噪 | 同上 | 不能预设拒识 |

**E 组验收方式（建议）**：断言「返回结构完整、字段类型正确、无异常抛出」，并把实际 `chosen/reason/adopt/gates` 原样落盘供人工判读。**不断言业务结论。**

---

## 6. 三分类汇总

- **[明确]** 可直接当验收条目：A1–A9、B1–B2、C1–C4、D1a/D1b、D2a/D2b、D3、D4a/D4b。
- **[可见无测]** 需新增测试才能冻结：B4（两处兜底口径差异）、C5（降维写回副作用）、D1c（NaN 排序）。
- **[待定]** 需人为定义后才能冻结：B3/0.1（adopt=None 二义性）、E1–E4（业务结论不可预设）。

---

## 7. 待人工确认的决策点

1. **adopt=None 二义性**：是否接受「None 表示不触发门槛，不区分可采纳/无法判定」？若要区分，需新增一个显式状态（会触及生产返回结构 → 超出「不改代码」范围）。
2. **B4 两处兜底不一致**：decide 不兜底、`_adopt_of` 兜底。这是**现状差异**，是否作为「已知差异」记录，还是要求统一（改代码）？
3. **C5 降维写回**：`decide` 会新增 `fits[target]` 键。验收是否要求「decide 不得修改入参 fits」？若要求，则是新增约束（改代码）。
4. **D1c NaN 排序**：是否要求 `order` 排序对 NaN 稳定？现状未处理。
5. **E 组**：确认只做「结构完整性 + 落盘记录」，不做业务结论断言。

以上 5 点确认后，A–E 才能冻结为正式验收清单。在此之前不开始正式测试。
