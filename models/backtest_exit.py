# -*- coding: utf-8 -*-
"""
高估卖出回测
============
验证不同高估减仓策略在历史窗口下的表现。

三种策略，同一现金流（按 config.json 配置）：
  hold    一直持有 80/20，年度再平衡（基准）
  reduce  PE 分位 >80% 降到 50% 权益；<50% 恢复到 80%
  clear   PE 分位 >80% 清空权益；<50% 恢复 80%

用中证 H00300 日度 PE 分位（10 年窗口），与估值信号同口径。
决策日 = 每月 20 日或之前最后一个交易日（定投前决策）；定投仍按月。
实盘 update_market.py 也按这个决策日更新 L4 状态。
"""
import json
import sys
from pathlib import Path

import pandas as pd

sys.stdout.reconfigure(encoding="utf-8", errors="replace")

BASE = Path(__file__).resolve().parent
if str(BASE) not in sys.path:
    sys.path.insert(0, str(BASE))
import market_data  # noqa: E402
from safeio import load_json_with_example  # noqa: E402

CFG = load_json_with_example(BASE / "config.json")
EQ_MONTHLY = int(CFG["monthly"].get("base_equity", 3500))
BOND_MONTHLY = int(CFG["monthly"].get("bond", 0))
HS_SHARE = float(CFG["targets"].get("hs300_share_of_equity", 0.70))
DIV_SHARE = float(CFG["targets"].get("dividend_share_of_equity", 0.30))
FEE_BUY, FEE_SELL = 0.0010, 0.0050
BOND_ANNUAL = float(CFG["params"].get("bond_annual_rate", 0.020))
PCT_WINDOW = 2430
EQ_RATIO = float(CFG["targets"].get("equity_ratio", 0.90))
DECISION_DAY = 20


def load():
    hs = market_data.index_history("H00300")
    dv = market_data.index_history("H00922")
    pe = hs["pe"].dropna()
    return hs, dv, pe


def irr(cfs):
    return market_data.irr(cfs)


def mdd(curve):
    return float((curve / curve.cummax() - 1).min() * 100)


def apply_sell(has_hs, has_dv, bond, sell, px_hs, px_dv, fee_sell=FEE_SELL):
    """按当前市值比例卖出权益，只扣一次赎回费，避免负持仓。"""
    hs_v = has_hs * px_hs
    dv_v = has_dv * px_dv
    eq_v = hs_v + dv_v
    if eq_v <= 0 or sell <= 0:
        return has_hs, has_dv, bond
    sell = min(sell, eq_v)
    prop = hs_v / eq_v
    has_hs = max(0.0, has_hs - sell * prop / px_hs)
    has_dv = max(0.0, has_dv - sell * (1 - prop) / px_dv)
    bond += sell * (1 - fee_sell)
    return has_hs, has_dv, bond


def run(hs, dv, pe, start, mode, hi=80, lo=50, end=None, bond_r=BOND_ANNUAL, use_guard=True):
    import numpy as np
    dates = hs.index.intersection(dv.index)
    hs, dv = hs.loc[dates], dv.loc[dates]
    eps = (hs["close"] / hs["pe"]).replace([np.inf, -np.inf], np.nan).dropna()
    cape = (hs["close"] / eps.rolling(750, min_periods=750).mean()).dropna()
    month_end = [d for d in hs.groupby(hs.index.to_period("M")).tail(1).index
                 if d >= pd.Timestamp(start) and (end is None or d <= pd.Timestamp(end))]

    has_hs = has_dv = bond = 0.0
    month_bond_r = (1 + bond_r) ** (1 / 12) - 1
    cfs, curve = [], []
    exit_on = False
    prev_exit = False
    last_year = None

    # 决策日：每月 20 日或之前最后一个交易日（定投前决策）
    dec_dates = {}
    for d in month_end:
        same_month = hs.index[(hs.index.year == d.year) & (hs.index.month == d.month)
                              & (hs.index.day <= DECISION_DAY)]
        dec_dates[d] = same_month[-1] if len(same_month) else None

    for i, d in enumerate(month_end):
        pct = None
        dd = dec_dates.get(d)
        if dd is not None and dd in pe.index:
            hist = pe.loc[:dd].iloc[-(PCT_WINDOW + 1):-1]
            if len(hist) >= 500:
                pct = float((hist < pe.loc[dd]).mean() * 100)

        if mode == "reduce" and pct is not None:
            if pct > hi:
                blocked = False
                if use_guard and dd in cape.index:
                    ch = cape.loc[:dd].iloc[-(PCT_WINDOW + 1):-1]
                    if len(ch) >= 500 and float((ch < cape.loc[dd]).mean() * 100) < 60:
                        blocked = True
                if not blocked:
                    exit_on = True
            elif pct < lo:
                exit_on = False

        # 固定定投：常态 沪深300 2100 + 红利 900 + 债 500；L4 生效期沪深300 停买转债
        if mode == "reduce" and exit_on:
            hs_in, dv_in, b_in = 0.0, EQ_MONTHLY * DIV_SHARE, EQ_MONTHLY * HS_SHARE + BOND_MONTHLY
        else:
            hs_in, dv_in, b_in = EQ_MONTHLY * HS_SHARE, EQ_MONTHLY * DIV_SHARE, BOND_MONTHLY
        if hs_in > 0:
            has_hs += hs_in * (1 - FEE_BUY) / hs.loc[d, "close"]
        has_dv += dv_in * (1 - FEE_BUY) / dv.loc[d, "close"]
        bond += b_in
        cfs.append((d, -(EQ_MONTHLY + BOND_MONTHLY)))
        bond *= (1 + month_bond_r)

        # 年度再平衡（服从 L4 目标）或 L4 状态切换：仅动沪深300，不动红利
        hs_v = has_hs * hs.loc[d, "close"]
        dv_v = has_dv * dv.loc[d, "close"]
        tot = hs_v + dv_v + bond
        if tot > 0:
            is_annual = (i > 0 and d.year != last_year)
            need_rebal = is_annual or (mode == "reduce" and exit_on != prev_exit)
            prev_exit = exit_on
            if need_rebal:
                tgt_hs = EQ_RATIO * HS_SHARE * (0.5 if (mode == "reduce" and exit_on) else 1.0)
                d_hs = tot * tgt_hs - hs_v
                if d_hs < 0:
                    sell = min(-d_hs, hs_v)
                    has_hs = max(0.0, has_hs - sell / hs.loc[d, "close"])
                    bond += sell * (1 - FEE_SELL)
                elif d_hs > 0:
                    buy = min(d_hs, bond)
                    bond -= buy
                    has_hs += buy * (1 - FEE_BUY) / hs.loc[d, "close"]
                if is_annual and not (mode == "reduce" and exit_on):
                    tgt_dv = EQ_RATIO * DIV_SHARE
                    d_dv = tot * tgt_dv - dv_v
                    if d_dv < 0:
                        sell = min(-d_dv, dv_v)
                        has_dv = max(0.0, has_dv - sell / dv.loc[d, "close"])
                        bond += sell * (1 - FEE_SELL)
                    elif d_dv > 0:
                        buy = min(d_dv, bond)
                        bond -= buy
                        has_dv += buy * (1 - FEE_BUY) / dv.loc[d, "close"]
        last_year = d.year

        hs_v = has_hs * hs.loc[d, "close"]
        dv_v = has_dv * dv.loc[d, "close"]
        curve.append((d, hs_v + dv_v + bond))

    if not curve:
        return {"final": 0.0, "in": 0, "curve": pd.Series(dtype=float), "irr": None, "mdd": 0.0}
    s = pd.Series(dict(curve)).sort_index()
    cfs.append((s.index[-1], float(s.iloc[-1])))
    return {
        "final": float(s.iloc[-1]),
        "in": (EQ_MONTHLY + BOND_MONTHLY) * len(month_end),
        "curve": s,
        "irr": irr(cfs),
        "mdd": mdd(s),
    }


def main():
    print("加载数据...")
    hs, dv, pe = load()
    print(f"  PE 有效 {pe.index[0].date()} ~ {pe.index[-1].date()}  {len(pe)} 天\n")

    print("=== 4 起点对比（仅沪深300降半 + CAPE护栏 + 停买转债，债息 2.0%） ===")
    for start in ["2012-01-01", "2015-01-01", "2018-01-01", "2021-01-01"]:
        hold = run(hs, dv, pe, start, "hold")
        red = run(hs, dv, pe, start, "reduce", hi=80, use_guard=True)
        print(f"  {start}: 持有 {hold['irr']*100:.2f}% / MDD {hold['mdd']:.1f}%  |  "
              f"L4 {red['irr']*100:.2f}% ({(red['irr']-hold['irr'])*100:+.2f}pp) / "
              f"MDD {red['mdd']:.1f}% ({red['mdd']-hold['mdd']:+.1f}pp)")

    print("\n=== 债息敏感性（2015 起点） ===")
    for br in [0.015, 0.020, 0.025]:
        hold = run(hs, dv, pe, "2015-01-01", "hold", bond_r=br)
        red = run(hs, dv, pe, "2015-01-01", "reduce", hi=80, bond_r=br, use_guard=True)
        print(f"  债息 {br*100:.1f}%: 持有 {hold['irr']*100:.2f}%  |  L4 {red['irr']*100:.2f}% ({(red['irr']-hold['irr'])*100:+.2f}pp)")

    print("\n=== 滚动 10 年窗口（2012~2016 起点，债息 2.0%） ===")
    for y in range(2012, 2017):
        st, en = f"{y}-01-01", f"{y+10}-01-01"
        hold = run(hs, dv, pe, st, "hold", end=en)
        red = run(hs, dv, pe, st, "reduce", hi=80, end=en, use_guard=True)
        print(f"  {st}~{en}: dIRR={(red['irr']-hold['irr'])*100:+.2f}pp, dMDD={red['mdd']-hold['mdd']:+.1f}pp")


if __name__ == "__main__":
    main()
