# -*- coding: utf-8 -*-
"""
定投策略回测
============
对比三套策略，同一现金流、同一资产、同一区间：

  A 现状     固定金额定投 + 每年 12 月再平衡
  B 模型1    估值加权定投（按沪深300 PE 分位调 k）+ 年度再平衡
  C 模型1+2  估值加权定投 + 阈值再平衡（偏离 5pp）
  D 一次性   期初全投，作为对照（不算定投策略）

数据：
  沪深300 全收益 H00300（含分红、含日度 PE）
  中证红利 全收益 H00922（含分红）
  债券：固定年化 3.5% 模拟（用户实际持短债基金）

防前视偏差：
  每月最后一个交易日收盘后才算分位，决定的是【下个月】的投入倍数。

成本：
  买入 0.10%（申购费一折），卖出 0.50%（赎回费近似）
"""
import sys
from pathlib import Path

import pandas as pd

sys.stdout.reconfigure(encoding="utf-8", errors="replace")

BASE = Path(__file__).resolve().parent
if str(BASE) not in sys.path:
    sys.path.insert(0, str(BASE))
import market_data  # noqa: E402

# ---------------------------------------------------------------- 参数
START = "2015-01-01"      # 有完整 10 年分位历史的起点
END = "2026-12-04"
EQ_TOTAL = 3000           # 每月权益基准金额
BOND_MONTHLY = 500        # 每月债券金额
EQ_RATIO = 0.80
HS_SHARE = 0.70           # 权益内部 沪深300 占比
DIV_SHARE = 0.30
BOND_ANNUAL = 0.035
FEE_BUY = 0.0010
FEE_SELL = 0.0050
PCT_WINDOW = 2430         # 约 10 年交易日
BAND_PP = 0.05
K_BANDS = [(20, 2.0), (40, 1.5), (70, 1.0), (90, 0.5), (100, 0.0)]


# ---------------------------------------------------------------- 数据
def load_indices():
    return market_data.index_history("H00300"), market_data.index_history("H00922")


def k_multiple(pct):
    return market_data.k_multiple(pct, K_BANDS)


# ---------------------------------------------------------------- 回测引擎
def run_strategy(hs, dv, use_valuation, use_threshold_rebal,
                 lumpsum=False, start=START, k_scale=1.0):
    dates = hs.index.intersection(dv.index)
    hs, dv = hs.loc[dates], dv.loc[dates]
    pe = hs["pe"]

    # 每月最后一个交易日
    month_end = hs.groupby(hs.index.to_period("M")).tail(1).index
    month_end = [d for d in month_end if d >= pd.Timestamp(start)]
    if not month_end:
        return {"final": 0.0, "in": 0.0, "irr": None, "mdd": 0.0, "ks": [], "curve": pd.Series(dtype=float)}

    has_hs = has_dv = has_bond = 0.0
    bond_val = 0.0
    ks = []
    cashflows = []          # (date, amount) 负数=投入
    equity_curve = []
    total_in = 0.0
    last_rebal_year = None
    monthly_bond = (1 + BOND_ANNUAL) ** (1 / 12) - 1

    if lumpsum:
        # 一次性：期初投入等额现值（按定投总额），用第一个月价格买入
        first = month_end[0]
        lump = EQ_TOTAL * len(month_end) + BOND_MONTHLY * len(month_end)
        cashflows.append((first, -lump))
        total_in = lump
        # 一次性全投权益（80/20）
        has_hs = lump * EQ_RATIO * HS_SHARE * (1 - FEE_BUY) / hs.loc[first, "close"]
        has_dv = lump * EQ_RATIO * DIV_SHARE * (1 - FEE_BUY) / dv.loc[first, "close"]
        bond_val = lump * (1 - EQ_RATIO)
        month_end = month_end[1:]

    prev_month_end = None
    for i, d in enumerate(month_end):
        # ---- 用「上月收盘」的 PE 分位决定本月投入倍数
        k = 1.0
        pct = None
        if use_valuation and prev_month_end is not None:
            hist = pe.loc[:prev_month_end].iloc[-(PCT_WINDOW + 1):-1]
            if len(hist) >= 500:
                cur = pe.loc[prev_month_end]
                pct = float((hist < cur).mean() * 100)
                k = k_multiple(pct)

        hs_in = EQ_TOTAL * HS_SHARE * k * k_scale * (1 if not lumpsum else 0)
        dv_in = EQ_TOTAL * DIV_SHARE * (1 if not lumpsum else 0)
        eq_in = hs_in + dv_in
        ks.append(k)
        # ---- 买入
        if not lumpsum:
            if hs_in > 0:
                has_hs += hs_in * (1 - FEE_BUY) / hs.loc[d, "close"]
            if dv_in > 0:
                has_dv += dv_in * (1 - FEE_BUY) / dv.loc[d, "close"]
            bond_add = BOND_MONTHLY
            bond_val += bond_add
            spend = eq_in + bond_add
            cashflows.append((d, -spend))
            total_in += spend

        # ---- 债券计息
        bond_val *= (1 + monthly_bond)

        # ---- 再平衡
        hs_val = has_hs * hs.loc[d, "close"]
        dv_val = has_dv * dv.loc[d, "close"]
        eq_val = hs_val + dv_val
        total_val = eq_val + bond_val
        if total_val > 0:
            dev = eq_val / total_val - EQ_RATIO
            do_rebal = False
            yr = d.year
            if use_threshold_rebal:
                do_rebal = abs(dev) >= BAND_PP
            else:
                if i > 0 and last_rebal_year != yr and d.month == 12:
                    do_rebal = True
            if do_rebal:
                last_rebal_year = yr
            if do_rebal and abs(dev) > 1e-9:
                # 把权益调到目标
                target_eq = total_val * EQ_RATIO
                delta = target_eq - eq_val
                # delta>0: 用债券补权益；delta<0: 卖权益买债券
                if delta > 0:
                    move = min(delta, bond_val)
                    bond_val -= move
                    # 按 7:3 补
                    fee = move * FEE_BUY
                    has_hs += (move - fee) * HS_SHARE / hs.loc[d, "close"]
                    has_dv += (move - fee) * DIV_SHARE / dv.loc[d, "close"]
                else:
                    sell = -delta
                    # 按当前市值比例卖出
                    prop_h = hs_val / eq_val if eq_val > 0 else 0
                    sell_h = sell * prop_h
                    sell_d = sell * (1 - prop_h)
                    has_hs = max(0.0, has_hs - sell_h / hs.loc[d, "close"])
                    has_dv = max(0.0, has_dv - sell_d / dv.loc[d, "close"])
                    bond_val += sell * (1 - FEE_SELL)

        # ---- 记录
        hs_val = has_hs * hs.loc[d, "close"]
        dv_val = has_dv * dv.loc[d, "close"]
        eq_val = hs_val + dv_val
        total_val = eq_val + bond_val
        equity_curve.append((d, total_val))
        prev_month_end = d

    curve = pd.Series(dict(equity_curve)).sort_index()
    final = float(curve.iloc[-1])
    cashflows.append((curve.index[-1], final))
    return {
        "final": final,
        "total_in": total_in,
        "curve": curve,
        "cashflows": cashflows,
        "ks": ks,
    }


# ---------------------------------------------------------------- 指标
def irr(cashflows):
    return market_data.irr(cashflows)


def max_drawdown(curve):
    peak = curve.cummax()
    dd = (curve / peak - 1)
    return float(dd.min() * 100)


# ---------------------------------------------------------------- 输出
def run_block(hs, dv, start):
    """跑一个起点下的四套策略。B/C 做 k 归一化，使总投入与 A 相同。"""
    a = run_strategy(hs, dv, False, False, start=start)
    b_raw = run_strategy(hs, dv, True, False, start=start)
    sb = len(b_raw["ks"]) / sum(b_raw["ks"]) if sum(b_raw["ks"]) > 0 else 1.0
    b = run_strategy(hs, dv, True, False, start=start, k_scale=sb)
    c_raw = run_strategy(hs, dv, True, True, start=start)
    sc = len(c_raw["ks"]) / sum(c_raw["ks"]) if sum(c_raw["ks"]) > 0 else 1.0
    c = run_strategy(hs, dv, True, True, start=start, k_scale=sc)
    d = run_strategy(hs, dv, False, False, lumpsum=True, start=start)
    for r in (a, b, c, d):
        r["irr"] = irr(r["cashflows"])
        r["mdd"] = max_drawdown(r["curve"])
    return {"A": a, "B": b, "C": c, "D": d}


def main():
    print("加载数据...")
    hs, dv = load_indices()
    print(f"  沪深300全收益 {hs.index[0].date()} ~ {hs.index[-1].date()}  {len(hs)} 天")
    print(f"  中证红利全收益 {dv.index[0].date()} ~ {dv.index[-1].date()}  {len(dv)} 天")
    print("  分位窗口 10 年（起点早于 2014 时窗口不足，退化为已有全部历史）")

    starts = ["2008-01-01", "2012-01-01", "2015-01-01", "2018-01-01"]
    summary = []
    for start in starts:
        res = run_block(hs, dv, start)
        print("\n" + "=" * 78)
        print(f"起点 {start}   每月权益 3000 + 债券 500")
        print("-" * 78)
        print(f"{'策略':<10}{'总投入':>11}{'终值':>12}{'倍数':>7}{'IRR':>8}{'回撤':>8}")
        for key, label in [("A", "A 现状"), ("B", "B 模型1"),
                           ("C", "C 模型1+2"), ("D", "D 一次性")]:
            r = res[key]
            mult = r["final"] / r["total_in"] if r["total_in"] else 0
            irr_s = f"{r['irr']*100:5.2f}%" if r["irr"] is not None else "  n/a"
            print(f"{label:<10}{r['total_in']:>11,.0f}{r['final']:>12,.0f}"
                  f"{mult:>7.2f}{irr_s:>8}{r['mdd']:>7.1f}%")
        a, b, c, d = res["A"], res["B"], res["C"], res["D"]
        summary.append((start,
                        (b["irr"] - a["irr"]) * 100,
                        (c["irr"] - a["irr"]) * 100,
                        d["irr"] * 100))

    print("\n" + "=" * 78)
    print("跨起点汇总（B/C 已归一化，总投入与 A 相同）")
    print("-" * 78)
    print(f"{'起点':<12}{'B-A':>12}{'C-A':>12}{'D 一次性IRR':>14}")
    for start, db, dc, dd in summary:
        print(f"{start:<12}{db:>+11.2f}pp{dc:>+12.2f}pp{dd:>13.2f}%")
    print("=" * 78)

    print("\n注：")
    print("  - 全收益指数含分红再投资，比实际基金略优（未扣管理费 0.15%~0.5%）")
    print("  - 债券按年化 3.5% 模拟，非实际短债基金净值")
    print("  - 卖出按 0.5% 赎回费近似，实际持有越久越低")
    print("  - 最大回撤按月末市值计算，会低估真实回撤")


if __name__ == "__main__":
    main()
