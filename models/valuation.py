# -*- coding: utf-8 -*-
"""
估值驱动定投原型 v0.1
=====================
输入：../data.json（仓位）+ config.json（目标 + 参数）
输出：本月定投金额 / 再平衡信号 / 权益目标比例

三个模型：
  [1] 估值加权定投  沪深300 PE 历史分位 → 当月倍数 k
  [2] 阈值再平衡    权益占比偏离目标 ±5pp 触发
  [3] ERP 股债性价比 盈利收益率−10Y国债 的历史分位 → 权益目标比例

数据说明：
  - 沪深300 PE 为中证官方日度序列（H00300/000300），与 update_market.py 共用缓存
  - 中证红利股息率由 全收益(H00922)/价格(000922) 比值反推
  - akshare 返回的列名为乱码，部分接口按位置索引取值
"""
import json
import os
import sys
from pathlib import Path
from datetime import date, datetime

import pandas as pd

sys.stdout.reconfigure(encoding="utf-8", errors="replace")

BASE = Path(__file__).resolve().parent
ROOT = Path(os.environ["FINANCE_ROOT"]) if os.environ.get("FINANCE_ROOT") else BASE.parent
if str(BASE) not in sys.path:
    sys.path.insert(0, str(BASE))
import market_data  # noqa: E402
from safeio import asset_category, compute_equity_pct, load_json_with_example  # noqa: E402

CFG = load_json_with_example(ROOT / "models" / "config.json")
DATA = load_json_with_example(ROOT / "data.json")


def _sum_asset_values(keys, fallback_names=(), category=None):
    """仓位以 data.json.assets 为唯一来源；汇总多只同类别资产。"""
    if category is not None:
        cat_matched = [float(x["value"]) for x in DATA["assets"] if asset_category(x) == category]
        if cat_matched:
            return sum(cat_matched)
    matched = [float(x["value"]) for x in DATA["assets"] if x.get("key") in keys]
    if matched:
        return sum(matched)
    return sum(float(x["value"]) for x in DATA["assets"] if x.get("name") in fallback_names)


def _snapshot_date():
    return DATA.get("market", {}).get("updated") or DATA.get("meta", {}).get("as_of") or "未知"


def _stale_days():
    s = DATA.get("market", {}).get("updated")
    if not s:
        return None
    try:
        return (datetime.now() - datetime.strptime(s, "%Y-%m-%d %H:%M")).days
    except ValueError:
        return None


# ---------------------------------------------------------------- 数据层
def fetch_hs300_pe():
    """沪深300 滚动PE 日度序列（中证官方 000300），与 update_market.py 共用缓存。"""
    return market_data.index_history("000300")["pe"].dropna()


def fetch_bond_10y_monthly():
    """中国 10Y 国债收益率，月度末值（共享缓存）。"""
    return market_data.bond_10y().resample("ME").last().dropna()


def fetch_dividend_now():
    """中证红利 000922 当前估值。位置: 0=日期 6=PE1 8=股息率1"""
    import akshare as ak
    df = ak.index_value_csindex(symbol="000922")
    row = df.iloc[0]
    return {
        "date": row.iloc[0],
        "pe": float(row.iloc[6]),
        "div_yield": float(row.iloc[8]),
    }


def fetch_dividend_yield():
    """用 全收益(H00922) / 价格(000922) 比值反推中证红利历史股息率(%)（共享缓存）。"""
    return market_data.div_yield_series()


def try_fetch(name, fn, *args):
    try:
        return fn(*args), None
    except Exception as e:
        print(f"  [warn] {name} 抓取失败: {type(e).__name__}: {e}", file=sys.stderr)
        return None, e


# ---------------------------------------------------------------- 模型层
def percentile_of(series, value):
    return market_data.pct_of(series, value)


def k_multiple(pct, bands):
    return market_data.k_multiple(pct, bands)


def ratio_from_bands(pct, bands):
    for upper, r in bands:
        if pct < upper:
            return r
    return bands[-1][1]


def build_erp_series(pe_d, bond_m):
    """PE 日度重采样到月末后，按自然月对齐 10Y国债。返回 (erp, pe, bond, n)。"""
    pe = pe_d.resample("ME").last().dropna()
    pe.index = pe.index.to_period("M")
    bd = bond_m.copy()
    bd.index = bd.index.to_period("M")
    idx = pe.index.intersection(bd.index)
    if len(idx) < 60:
        return None, None, None, len(idx)
    pe2, bd2 = pe.loc[idx], bd.loc[idx]
    erp = (100.0 / pe2 - bd2).dropna()
    keep = erp.index
    return erp, pe2.loc[keep], bd2.loc[keep], len(erp)


# ---------------------------------------------------------------- 输出层
def main():
    print("=" * 68)
    stale = _stale_days()
    warn = f"  [!] 行情已 {stale} 天未更新，请跑 update_market.py" if stale is not None and stale > 35 else ""
    print(f"  估值信号  |  运行 {date.today()}  |  仓位快照 {_snapshot_date()}{warn}")
    print("=" * 68)

    tg, params = CFG["targets"], CFG["params"]
    equity = _sum_asset_values(("hs300", "dividend", "overseas"), ("沪深300", "中证红利"), category="equity")
    bond = _sum_asset_values(("bond",), ("债券基金",), category="bond")
    total = equity + bond
    erp_verdict = None

    # ---------- 数据抓取
    print("\n抓取数据...")
    pe_d, err = try_fetch("沪深300 PE", fetch_hs300_pe)
    bond_m, err2 = try_fetch("10Y国债", fetch_bond_10y_monthly)
    div, err3 = try_fetch("中证红利", fetch_dividend_now)
    dy_series, err3b = try_fetch("红利股息率", fetch_dividend_yield)

    # ---------- 模型 1：沪深300 估值监控（定投已改为固定金额，仅参考）
    print("\n【1】沪深300 估值监控（定投已改为固定金额，仅参考）")
    pe_now = None
    pct = None
    if pe_d is not None and len(pe_d) > 100:
        pe_now = float(pe_d.iloc[-1])
        print(f"  数据   中证官方 沪深300 滚动PE（日度，{len(pe_d)} 天，"
              f"{pe_d.index[0].date()} ~ {pe_d.index[-1].date()}）")
        print(f"  当前   PE {pe_now:.2f}")
        windows = [("全历史", len(pe_d)), ("近10年", 2430),
                   ("近5年", 1215), ("近3年", 730)]
        pcts = {}
        print("  分位对比（同一 PE，不同窗口）")
        for label, n in windows:
            sub = pe_d.iloc[-min(n, len(pe_d)):]
            p = percentile_of(sub, pe_now)
            pcts[label] = p
            print(f"    {label:>6} (n={len(sub):>4})  {p:6.1f}%")
        main_label = params.get("pe_window_label", "近10年")
        pct = pcts.get(main_label, pcts.get("近10年", 50.0))
        spread = max(pcts.values()) - min(pcts.values())
        verdict = "低估" if pct < 40 else ("正常" if pct < 70 else "偏高")
        print(f"  主口径 {main_label}  分位 {pct:.1f}%  →  {verdict}（定投固定，不按估值加权）")
        if spread > 30:
            print(f"  [!] 窗口敏感度 {spread:.0f}pp > 30pp：信号不稳定，仅作参考")
    else:
        print("  ✗ PE 数据不可用")

    base = CFG["monthly"]["base_equity"]

    # ---------- 模型 1b：中证红利（股息率估值）
    print("\n【1b】中证红利（股息率估值，仅展示）")
    dy_pct = None
    if dy_series is not None and len(dy_series) > 500:
        cur_dy = float(dy_series.iloc[-1])
        print(f"  推算股息率 {cur_dy:.2f}%（全收益/价格比值，{len(dy_series)} 天，"
              f"{dy_series.index[0].date()} 起）")
        if div:
            print(f"  官方对照   {div['date']} 股息率 {div['div_yield']:.2f}%  PE {div['pe']:.2f}")
        windows_dy = [("全历史", len(dy_series)), ("近10年", 2430),
                      ("近5年", 1215), ("近3年", 730)]
        pcts_dy = {}
        print("  股息率分位（越高越便宜）")
        for label, n in windows_dy:
            sub = dy_series.iloc[-min(n, len(dy_series)):]
            p = float((sub < cur_dy).mean() * 100)
            pcts_dy[label] = p
            print(f"    {label:>5} (n={len(sub):>4})  中位 {sub.median():.2f}%  分位 {p:5.1f}%")
        main_label = params.get("pe_window_label", "近10年")
        dy_pct = pcts_dy.get(main_label, 50.0)
        spread_dy = max(pcts_dy.values()) - min(pcts_dy.values())
        verdict_dy = "便宜" if dy_pct > 70 else ("正常" if dy_pct > 30 else "偏贵")
        print(f"  主口径 {main_label}  分位 {dy_pct:.1f}%  →  {verdict_dy}"
              f"（仅展示，不参与定投金额）")
        if spread_dy > 30:
            print(f"  [!] 窗口敏感度 {spread_dy:.0f}pp > 30pp：信号不稳定")
    else:
        print("  ✗ 数据不可用，沿用基础金额（k=1.0）")

    # ---------- 本月定投金额
    print("\n  本月定投（固定金额）")
    print(f"    沪深300   {base*tg['hs300_share_of_equity']:>7,.0f} 元   固定金额")
    print(f"    中证红利  {base*tg['dividend_share_of_equity']:>7,.0f} 元   固定金额")
    print(f"    债券      {CFG['monthly']['bond']:>7,} 元（不变）")

    # ---------- 模型 2：目标权益（L4 估值止盈）与偏离监控
    print("\n【2】目标权益与偏离监控（L4 仅沪深300降半 + CAPE护栏）")
    sig = DATA.get("signal", {})
    dec_l4 = market_data.decision_signal(pe_d, day=20) if pe_d is not None and len(pe_d) > 100 else None
    l4_pct = dec_l4["pct"] if dec_l4 else sig.get("l4_pct")
    l4_as_of = dec_l4["as_of"] if dec_l4 else sig.get("l4_as_of")
    pct_l4 = l4_pct if l4_pct is not None else pct
    basis = f"{l4_as_of} 决策日" if l4_as_of else "实时分位"
    hs_scale = params.get("exit_hs300_scale", 0.5)
    exit_ratio = tg["equity_ratio"] * (tg["hs300_share_of_equity"] * hs_scale + (1.0 - tg["hs300_share_of_equity"]))
    prev_r = sig.get("target_pct") or round(tg["equity_ratio"] * 100)
    target_r = prev_r / 100
    cg = None
    try:
        cg = market_data.cape_guardrail(market_data.index_history("000300"))
    except Exception:
        pass
    enable_l4 = bool(params.get("enable_l4", False))
    if not enable_l4:
        target_r = tg["equity_ratio"]
        print(f"  L4  已关闭（params.enable_l4=false），维持目标权益 {target_r*100:.0f}%")
    elif pct_l4 is not None:
        hi = params["exit_high_pct"]
        lo = params["exit_low_pct"]
        if pct_l4 > hi:
            if cg and cg.get("warn"):
                print(f"  L4  分位 {pct_l4:.1f}%（{basis}） > {hi}%，但盈利杀护栏阻断（CAPE 分位 {cg['cape_pct']}%） → 维持 {target_r*100:.0f}%")
            else:
                target_r = exit_ratio
                print(f"  L4  分位 {pct_l4:.1f}%（{basis}） > {hi}%  →  仅沪深300降半，总权益目标 {target_r*100:.0f}%（停买沪深300转债/货基）")
        elif pct_l4 < lo:
            target_r = tg["equity_ratio"]
            print(f"  L4  分位 {pct_l4:.1f}%（{basis}） < {lo}%  →  目标权益 {target_r*100:.0f}%（恢复）")
        else:
            print(f"  L4  分位 {pct_l4:.1f}%（{basis}） 在 {lo}–{hi}% 之间  →  维持 {target_r*100:.0f}%")
    else:
        print(f"  L4  无估值数据，目标权益 {target_r*100:.0f}%")

    if cg:
        tag = " [!] 盈利下行推高 PE，已阻断 L4" if cg["warn"] else ""
        print(f"  盈利杀护栏  3年平滑PE {cg['cape']:.2f}（分位 {cg['cape_pct']}%）{tag}")

    eq_pct = compute_equity_pct(DATA.get("assets") or [], CFG)
    use_5class = bool(isinstance(tg.get("allocation"), dict) and tg.get("allocation"))
    if use_5class:
        total = sum(float(x.get("value") or 0) for x in (DATA.get("assets") or []))
        ratio = (eq_pct / 100.0) if eq_pct is not None else 0.0
        denom_label = "总资产"
    else:
        ratio = (equity / total) if total > 0 else 0.0
        denom_label = "投资仓"
    dev = (ratio - target_r) * 100
    band = params["rebalance_band_pp"]
    strong = params["rebalance_strong_pp"]
    print(f"  权益 {equity:,.0f} / {denom_label} {total:,.0f} = {ratio*100:.1f}%"
          f"（目标 {target_r*100:.0f}%，偏离 {dev:+.1f}pp）")
    if abs(dev) >= band:
        tag = "强" if abs(dev) >= strong else "常规"
        if dev > 0:
            print(f"  → 权益超配（{tag}）→ 卖出 {(ratio-target_r)*total:,.0f} 元权益，补债券")
        else:
            need = (target_r - ratio) * total
            print(f"  → 权益低配（{tag}）→ 需补 {need:,.0f} 元权益")
            if CFG["constraints"]["bond_locked"]:
                print(f"     债券锁定（{CFG['constraints']['bond_lock_note']}）")
                eq_m = CFG["monthly"]["base_equity"]
                bond_mo = CFG["monthly"]["bond"]

                def months_to_target(e0, b0, de, db):
                    for n in range(1, 361):
                        e, b = e0 + de * n, b0 + db * n
                        if e + b > 0 and e / (e + b) >= target_r:
                            return n
                    return None

                if bond_mo > 0:
                    n_a = months_to_target(equity, bond, eq_m + bond_mo, 0)
                    n_b = months_to_target(equity, bond, eq_m, bond_mo)
                    print(f"     方案A 暂停债券定投、全部投权益：约 {n_a} 个月回到 {target_r*100:.0f}%")
                    print(f"     方案B 维持现有结构：约 {n_b} 个月回到 {target_r*100:.0f}%")
                else:
                    n = months_to_target(equity, bond, eq_m, 0)
                    print(f"     债券定投已暂停，当前设置约 {n} 个月回到 {target_r*100:.0f}%")
    else:
        print(f"  → 在 ±{band}pp 容忍带内，无需调整")

    # ---------- 模型 3：ERP
    print("\n【3】ERP 股债性价比（仅展示，不作配比依据）")
    if pe_d is not None and bond_m is not None:
        erp_series, pe_al, bd_al, n = build_erp_series(pe_d, bond_m)
        if erp_series is not None:
            pe_ref = float(pe_al.iloc[-1]) if (len(pe_al) and float(pe_al.iloc[-1]) > 0) else (pe_now if (pe_now is not None and pe_now > 0) else None)
            if pe_ref is None:
                print("  ✗ PE 数值无效，跳过 ERP 计算")
            else:
                erp_now = float(erp_series.iloc[-1])
                ey_now = 100.0 / pe_ref
                bond_now = float(bd_al.iloc[-1])
                print(f"  对齐样本 {n} 个月（{erp_series.index[0]} ~ {erp_series.index[-1]}）")
                print(f"  当前   ERP {erp_now:.2f}%  =  盈利收益率 {ey_now:.2f}% - 10Y国债 {bond_now:.2f}%")

                bands = params["erp_percentile_bands"]
                windows = [("全历史", len(erp_series)), ("近10年", 120),
                           ("近5年", 60), ("近3年", 36)]
                pcts = {}
                print("  分位对比（同一 ERP，不同窗口）")
                for label, w in windows:
                    sub = erp_series.iloc[-min(w, len(erp_series)):]
                    p = percentile_of(sub, erp_now)
                    t = ratio_from_bands(p, bands)
                    pcts[label] = p
                    print(f"    {label:>6} (n={len(sub):>3})  {p:6.1f}%  ->  权益 {t*100:.0f}%")

                main_label = params.get("pe_window_label", "近10年")
                erp_pct = pcts.get(main_label, pcts.get("近10年", 50.0))
                target = ratio_from_bands(erp_pct, bands)
                spread = max(pcts.values()) - min(pcts.values())
                print(f"  主口径 {main_label}  分位 {erp_pct:.1f}%  ->  权益目标 "
                      f"{target*100:.0f}%（当前 {tg['equity_ratio']*100:.0f}%）")

                # ---- 关键拆解：ERP 偏高来自股票便宜，还是债券太贵？
                w = params.get("pe_window_months", 120)
                sub_idx = erp_series.index[-min(w, len(erp_series)):]
                ey_med = float((100.0 / pe_al.loc[sub_idx]).median())
                bond_med = float(bd_al.loc[sub_idx].median())
                erp_med = ey_med - bond_med
                d_stock = ey_now - ey_med          # 股票端：盈利收益率高于中位=便宜
                d_bond = bond_now - bond_med       # 债券端：利率低于中位=债券贵
                print(f"  拆解（{main_label}中位数）")
                print(f"    盈利收益率 中位 {ey_med:.2f}%  当前 {ey_now:.2f}%  "
                      f"股票端贡献 {d_stock:+.2f}pp（正=股票更便宜）")
                print(f"    10Y国债    中位 {bond_med:.2f}%  当前 {bond_now:.2f}%  "
                      f"债券端贡献 {-d_bond:+.2f}pp（正=债券更贵，推高 ERP）")
                print(f"    正常 ERP {erp_med:.2f}%  当前 {erp_now:.2f}%  "
                      f"偏离 {erp_now-erp_med:+.2f}pp = 债券端 {-d_bond:+.2f} + 股票端 {d_stock:+.2f}")
                unreliable = False
                if erp_now - erp_med > 0 and (-d_bond) > 0 and abs(-d_bond) > abs(d_stock):
                    unreliable = True
                    print(f"  [!] ERP 偏高主要来自国债利率下行（债券变贵），股票端贡献 {d_stock:+.2f}pp")
                    print(f"      -> 股票并没有更便宜，ERP 高的信号不可信")
                elif erp_now - erp_med > 0 and d_stock > 0:
                    print(f"  [+] ERP 偏高来自股票端（盈利收益率高于中位），信号相对可信")

                if spread > 30:
                    print(f"  [!] 窗口敏感度 {spread:.0f}pp > 30pp：ERP 信号不稳定，仅作弱参考")

                if unreliable:
                    print("  => 仅展示：ERP 偏高主要来自债券端，不能据此动仓位")
                else:
                    print("  => 仅展示：ERP 不作配比依据，目标权益以配置目标与 L4 为准")
        else:
            print(f"  ✗ 对齐样本不足（{n} 个月）")
    else:
        print("  ✗ 缺少 PE 或国债数据")

    # ---------- 摘要
    print("\n" + "=" * 68)
    print("  摘要")
    act = [f"本月权益固定定投 {base:,.0f} 元（沪深300 {base*tg['hs300_share_of_equity']:,.0f} + 红利 {base*tg['dividend_share_of_equity']:,.0f}）"]
    if abs(dev) >= band:
        if dev > 0:
            act.append(f"权益超配 {dev:+.1f}pp，需卖出 {(ratio - target_r) * total:,.0f} 元补债券")
        else:
            eq_m = CFG["monthly"]["base_equity"]
            bond_mo = CFG["monthly"]["bond"]
            de = eq_m + (bond_mo if CFG["constraints"]["bond_locked"] and bond_mo > 0 else 0)
            n_rec = next((n for n in range(1, 361) if (total + de * n) > 0 and (equity + de * n) / (total + de * n) >= target_r), None)
            hint = f"约{n_rec}个月可回补" if n_rec else "需长期回补"
            act.append(f"权益低配 {dev:+.1f}pp（{hint}）")
    if pct_l4 is not None:
        act.append(f"L4 目标权益 {target_r*100:.0f}%（分位 {pct_l4:.1f}%，{basis}）")
    else:
        act.append(f"L4 目标权益 {target_r*100:.0f}%")
    print("  · " + "；".join(act) if act else "  · 无动作")
    print("  · 以上为信号参考，不自动交易。")
    print("=" * 68)


if __name__ == "__main__":
    main()
