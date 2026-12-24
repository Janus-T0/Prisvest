# -*- coding: utf-8 -*-
"""
红利高估暂停回测
================
只买中证红利（H00922 全收益），按固定月定投金额对比：

  fixed     固定金额定投
  pause     股息率分位 <30%（偏贵）时暂停买入
  weighted  按股息率分位决定倍数 k

股息率用 全收益/价格 比值反推（与 valuation.py 同法）。
分位窗口 10 年，滚动计算，无前视。
"""
import sys
from pathlib import Path
import pandas as pd

sys.stdout.reconfigure(encoding="utf-8", errors="replace")

BASE = Path(__file__).resolve().parent
if str(BASE) not in sys.path:
    sys.path.insert(0, str(BASE))
import market_data  # noqa: E402
from safeio import load_json_with_example  # noqa: E402

_CFG = load_json_with_example(BASE / "config.json", default={})
MONTHLY = int(((_CFG.get("monthly") or {}).get("base_equity", 2000)) * ((_CFG.get("targets") or {}).get("dividend_share_of_equity", 0.5))) or 1000
FEE = 0.0010
BANDS = [(10, 0.0), (30, 0.5), (70, 1.0), (90, 1.5), (100, 2.0)]


def get_close(sym):
    return market_data.index_history(sym)["close"]


def k_from(pct):
    return market_data.k_multiple(pct, BANDS)


def irr(cfs):
    return market_data.irr(cfs)


def run(full, dy, start, mode):
    month_end = [d for d in full.groupby(full.index.to_period("M")).tail(1).index
                 if d >= pd.Timestamp(start)]
    shares, cfs, curve = 0.0, [], []
    for d in month_end:
        k = 1.0
        if mode != "fixed" and d in dy.index:
            hist = dy.loc[:d].iloc[-2431:-1]
            if len(hist) >= 500:
                p = float((hist < dy.loc[d]).mean() * 100)
                if mode == "pause":
                    k = 0.0 if p < 30 else 1.0
                elif mode == "weighted":
                    k = k_from(p)
        amt = MONTHLY * k
        if amt > 0:
            shares += amt * (1 - FEE) / full.loc[d]
            cfs.append((d, -amt))
        curve.append((d, shares * full.loc[d]))
    if not curve:
        return {"final": 0.0, "in": 0.0, "irr": None, "mdd": 0.0}
    s = pd.Series(dict(curve)).sort_index()
    cfs.append((s.index[-1], float(s.iloc[-1])))
    total_in = sum(-a for _, a in cfs if a < 0)
    return {
        "final": float(s.iloc[-1]),
        "in": total_in,
        "irr": irr(cfs),
        "mdd": float((s / s.cummax() - 1).min() * 100),
    }


def main():
    print("加载数据...")
    full = get_close("H00922")
    price = get_close("000922")
    idx = full.index.intersection(price.index)
    price_pos = price.loc[idx].where(price.loc[idx] > 0)
    r = (full.loc[idx] / price_pos).dropna()
    dy = ((r / r.shift(250) - 1) * 100).dropna()
    print(f"  股息率序列 {dy.index[0].date()} ~ {dy.index[-1].date()}  {len(dy)} 天")
    print(f"  当前股息率 {dy.iloc[-1]:.2f}%\n")

    for start in ["2015-01-01", "2018-01-01"]:
        print("=" * 70)
        print(f"起点 {start}   每月 {MONTHLY} 元买中证红利")
        print("-" * 70)
        print(f"{'策略':<12}{'总投入':>11}{'终值':>12}{'倍数':>8}{'IRR':>9}{'回撤':>9}")
        for mode, label in [("fixed", "固定定投"), ("pause", "高估暂停"), ("weighted", "估值加权")]:
            r = run(full, dy, start, mode)
            mult = r["final"] / r["in"] if r["in"] else 0
            irr_s = f"{r['irr']*100:5.2f}%" if r["irr"] else "  n/a"
            print(f"{label:<12}{r['in']:>11,.0f}{r['final']:>12,.0f}"
                  f"{mult:>8.2f}{irr_s:>9}{r['mdd']:>8.1f}%")
        print()

    print("=" * 70)
    print("说明：")
    print("  - 暂停线：股息率分位 <30%（越贵越停）")
    print("  - 加权模式按分位给倍数：<10%停，10-30%减半，30-70%正常，>70%加码")
    print("  - 暂停期间不买入，但已有持仓不动")


if __name__ == "__main__":
    main()
