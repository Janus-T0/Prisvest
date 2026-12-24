# -*- coding: utf-8 -*-
"""
实盘综合策略联合回测 + 平滑提取对比 + 历史 Bootstrap 置信带
==============================================================
1. 联合回测（含 0.20%/年运作费）：对比固定定投 / 估值加权买 / L4 20日降半 / 联合实盘 / 联合+盈利杀护栏
2. 30 岁起抽收益 30% 平滑方案历史对比
3. 历史月度 Bootstrap 置信带（P25/P50/P75）与 85 岁存活率（支持 --write-data 写入 ../data.json）
"""
import json
import os
import random
import sys
from pathlib import Path

import numpy as np
import pandas as pd

sys.stdout.reconfigure(encoding="utf-8", errors="replace")

BASE = Path(__file__).resolve().parent
if str(BASE) not in sys.path:
    sys.path.insert(0, str(BASE))
import market_data  # noqa: E402
from safeio import atomic_write_json, file_lock, load_json_with_example, recompute_fi_derived  # noqa: E402

ROOT = Path(os.environ["FINANCE_ROOT"]) if os.environ.get("FINANCE_ROOT") else BASE.parent
DATA_JSON = ROOT / "data.json"
CFG = load_json_with_example(ROOT / "models" / "config.json")
EQ_MONTHLY = int(CFG["monthly"].get("base_equity", 3500))
BOND_MONTHLY = int(CFG["monthly"].get("bond", 0))
HS_SHARE = float(CFG["targets"]["hs300_share_of_equity"])
DIV_SHARE = float(CFG["targets"]["dividend_share_of_equity"])
EQ_RATIO = float(CFG["targets"]["equity_ratio"])
BOND_ANNUAL = float(CFG["params"].get("bond_annual_rate", 0.020))
INFLATION = float(CFG["fi"].get("inflation", 0.025))
EXIT_EQ_RATIO = EQ_RATIO * (HS_SHARE * float(CFG["params"].get("exit_hs300_scale", 0.5)) + DIV_SHARE)
OP_FEE_ANNUAL = 0.0020
FEE_BUY_HS = 0.0012
FEE_BUY_DV = 0.0006
FEE_SELL = 0.0050
PCT_WINDOW = 2430
DECISION_DAY = 20
K_BANDS = [(20, 2.0), (40, 1.5), (70, 1.0), (90, 0.5), (100, 0.0)]


def run_combined(hs, dv, start, use_val=False, use_l4=False, use_guard=False, k_scale=1.0):
    dates = hs.index.intersection(dv.index)
    hs, dv = hs.loc[dates], dv.loc[dates]
    pe = hs["pe"].dropna()
    eps = (hs["close"] / hs["pe"]).replace([np.inf, -np.inf], np.nan).dropna()
    eps_smooth = eps.rolling(750, min_periods=750).mean()
    cape = (hs["close"] / eps_smooth).dropna()

    month_end = [d for d in hs.groupby(hs.index.to_period("M")).tail(1).index
                 if d >= pd.Timestamp(start)]
    dec_dates = {}
    for d in month_end:
        sub = hs.index[(hs.index.year == d.year) & (hs.index.month == d.month)
                       & (hs.index.day <= DECISION_DAY)]
        dec_dates[d] = sub[-1] if len(sub) else None

    has_hs = has_dv = bond = 0.0
    m_bond_r = (1 + BOND_ANNUAL) ** (1 / 12) - 1
    m_op_drag = (1 - OP_FEE_ANNUAL) ** (1 / 12)
    target = EQ_RATIO
    exit_on = False
    prev_exit = False
    last_year = None
    ks, cfs, curve = [], [], []

    for i, d in enumerate(month_end):
        dd = dec_dates.get(d)
        pct = None
        if dd is not None and dd in pe.index:
            hist = pe.loc[:dd].iloc[-(PCT_WINDOW + 1):-1]
            if len(hist) >= 500:
                pct = float((hist < pe.loc[dd]).mean() * 100)

        k = market_data.k_multiple(pct, K_BANDS) if use_val else 1.0
        ks.append(k)

        if use_l4 and pct is not None:
            if pct > 80:
                blocked = False
                if use_guard and dd in cape.index:
                    c_hist = cape.loc[:dd].iloc[-(PCT_WINDOW + 1):-1]
                    if len(c_hist) >= 500:
                        c_pct = float((c_hist < cape.loc[dd]).mean() * 100)
                        if c_pct < 60:
                            blocked = True
                if not blocked:
                    exit_on = True
            elif pct < 50:
                exit_on = False
        target = EXIT_EQ_RATIO if (use_l4 and exit_on) else EQ_RATIO

        if use_l4 and exit_on:
            hs_in = 0.0
            dv_in = EQ_MONTHLY * DIV_SHARE
            b_in = EQ_MONTHLY * HS_SHARE + BOND_MONTHLY
        else:
            hs_in = EQ_MONTHLY * HS_SHARE * k * k_scale
            dv_in = EQ_MONTHLY * DIV_SHARE
            b_in = BOND_MONTHLY
        if hs_in > 0:
            has_hs += hs_in * (1 - FEE_BUY_HS) / hs.loc[d, "close"]
        has_dv += dv_in * (1 - FEE_BUY_DV) / dv.loc[d, "close"]
        bond += b_in
        cfs.append((d, -(hs_in + dv_in + b_in)))

        has_hs *= m_op_drag
        has_dv *= m_op_drag
        bond *= (1 + m_bond_r)

        hs_v = has_hs * hs.loc[d, "close"]
        dv_v = has_dv * dv.loc[d, "close"]
        tot = hs_v + dv_v + bond
        if tot > 0:
            is_annual = (i > 0 and d.year != last_year)
            need_rebal = is_annual or (use_l4 and exit_on != prev_exit)
            prev_exit = exit_on
            if need_rebal:
                hs_scale = float(CFG["params"].get("exit_hs300_scale", 0.5)) if (use_l4 and exit_on) else 1.0
                tgt_hs = EQ_RATIO * HS_SHARE * hs_scale
                d_hs = tot * tgt_hs - hs_v
                if d_hs < 0:
                    sell = min(-d_hs, hs_v)
                    has_hs = max(0.0, has_hs - sell / hs.loc[d, "close"])
                    bond += sell * (1 - FEE_SELL)
                elif d_hs > 0:
                    buy = min(d_hs, bond)
                    bond -= buy
                    has_hs += buy * (1 - FEE_BUY_HS) / hs.loc[d, "close"]
                if is_annual and not (use_l4 and exit_on):
                    tgt_dv = EQ_RATIO * DIV_SHARE
                    d_dv = tot * tgt_dv - dv_v
                    if d_dv < 0:
                        sell = min(-d_dv, dv_v)
                        has_dv = max(0.0, has_dv - sell / dv.loc[d, "close"])
                        bond += sell * (1 - FEE_SELL)
                    elif d_dv > 0:
                        buy = min(d_dv, bond)
                        bond -= buy
                        has_dv += buy * (1 - FEE_BUY_DV) / dv.loc[d, "close"]
        last_year = d.year
        curve.append((d, has_hs * hs.loc[d, "close"] + has_dv * dv.loc[d, "close"] + bond))

    if not curve:
        return {"final": 0.0, "in": 0.0, "irr": None, "mdd": 0.0, "ks": []}
    s = pd.Series(dict(curve)).sort_index()
    cfs.append((s.index[-1], float(s.iloc[-1])))
    return {
        "final": float(s.iloc[-1]),
        "in": sum(-a for _, a in cfs[:-1]),
        "irr": market_data.irr(cfs),
        "mdd": float((s / s.cummax() - 1).min() * 100),
        "ks": ks,
    }


def compare_drawdown_smoothing(hs, dv):
    dates = hs.index.intersection(dv.index)
    hs_m = hs.loc[dates, "close"].resample("ME").last().pct_change().dropna()
    dv_m = dv.loc[dates, "close"].resample("ME").last().pct_change().dropna()
    idx = hs_m.index.intersection(dv_m.index)
    idx = idx[idx >= pd.Timestamp("2008-01-01")]
    m_bond = (1 + BOND_ANNUAL) ** (1 / 12) - 1
    m_port = (EQ_RATIO * HS_SHARE) * hs_m.loc[idx] + (EQ_RATIO * DIV_SHARE) * dv_m.loc[idx] + (1.0 - EQ_RATIO) * m_bond
    yr_r = (1 + m_port).groupby(m_port.index.year).prod() - 1

    results = {}
    for mode in ("annual_30", "avg3_30", "hwm_1pct"):
        bal = 500000.0
        hwm = bal
        hist_g = []
        draws = []
        for r in yr_r.values:
            gain = bal * float(r)
            bal += gain
            hist_g.append(max(0.0, gain))
            if mode == "annual_30":
                d = max(0.0, gain) * 0.30
            elif mode == "avg3_30":
                d = (sum(hist_g[-3:]) / len(hist_g[-3:])) * 0.30
            else:
                d = max(0.0, bal - hwm) * 0.01 if bal > hwm else 0.0
                hwm = max(hwm, bal)
            bal = max(0.0, bal - d)
            draws.append(d)
        results[mode] = {
            "mean": float(np.mean(draws)),
            "std": float(np.std(draws)),
            "zeros": int(sum(1 for x in draws if x < 1.0)),
            "final": bal,
        }
    return results


def compute_fi_bootstrap(hs, dv, fi_base, annual_save, fi_target,
                         start_age=25, end_age=55, post_fi=None, n_sim=1000, seed=42,
                         spend_fi=60000, fi_target_40=1500000, bond_r=BOND_ANNUAL,
                         repay_first_year=0, eq_ratio=EQ_RATIO, hs_share=HS_SHARE,
                         div_share=DIV_SHARE, inflation=INFLATION, block_months=24):
    dates = hs.index.intersection(dv.index)
    hs_m = hs.loc[dates, "close"].resample("ME").last().pct_change().dropna()
    dv_m = dv.loc[dates, "close"].resample("ME").last().pct_change().dropna()
    idx = hs_m.index.intersection(dv_m.index)
    m_bond = (1 + bond_r) ** (1 / 12) - 1
    w_hs = eq_ratio * hs_share
    w_dv = eq_ratio * div_share
    w_bd = 1.0 - eq_ratio

    def _sample_stationary(arr, n_months, avg_block, rng):
        n = len(arr)
        if n == 0:
            return np.zeros(n_months)
        p_new = 1.0 / max(1, int(avg_block))
        out = np.empty(n_months)
        pos = rng.randrange(n)
        for t in range(n_months):
            if t > 0 and rng.random() < p_new:
                pos = rng.randrange(n)
            else:
                pos = (pos + 1) % n
            out[t] = arr[pos]
        return out

    def _sim_regime(sub_idx):
        m_nom = (w_hs * hs_m.loc[sub_idx] + w_dv * dv_m.loc[sub_idx] + w_bd * m_bond).values
        m_real = (1.0 + m_nom) * ((1 - OP_FEE_ANNUAL) ** (1 / 12)) / ((1.0 + inflation) ** (1 / 12)) - 1.0

        ret_eq = min(eq_ratio, 0.60)
        ret_whs = ret_eq * hs_share
        ret_wdv = ret_eq * div_share
        ret_wbd = 1.0 - ret_eq
        ret_nom = (ret_whs * hs_m.loc[sub_idx] + ret_wdv * dv_m.loc[sub_idx] + ret_wbd * m_bond).values
        ret_real = (1.0 + ret_nom) * ((1 - OP_FEE_ANNUAL) ** (1 / 12)) / ((1.0 + inflation) ** (1 / 12)) - 1.0

        rng = random.Random(seed)

        n_years = max(1, int(end_age) - int(start_age))
        eff_end_age = int(start_age) + n_years
        paths = np.zeros((n_sim, n_years + 1))
        hit_ages = []
        m_save = annual_save / 12.0

        for s in range(n_sim):
            b = float(fi_base)
            paths[s, 0] = b
            hit = None
            path = _sample_stationary(m_real, n_years * 12, block_months, rng)
            for y in range(n_years):
                blk = path[y * 12:(y + 1) * 12]
                for mi, mr in enumerate(blk):
                    s_in = m_save - (float(repay_first_year) if (y == 0 and mi == 1) else 0.0)
                    b = max(0.0, (b + s_in) * (1.0 + float(mr)))
                paths[s, y + 1] = b
                if hit is None and b >= fi_target:
                    hit = start_age + y + 1
            hit_ages.append(hit if hit is not None else end_age + 5)

        p25 = [round(float(x)) for x in np.percentile(paths, 25, axis=0)]
        p50 = [round(float(x)) for x in np.percentile(paths, 50, axis=0)]
        p75 = [round(float(x)) for x in np.percentile(paths, 75, axis=0)]

        def _surv(start_bal, annual_spend, s_age, e_age=85, dynamic_cut=0.0, late_60_rate=None, switch_age=60, use_glide=False):
            alive = 0
            series = ret_real if use_glide else m_real
            n_m = max(0, e_age - s_age) * 12
            for _ in range(n_sim):
                b = float(start_bal)
                prev_b = b
                path = _sample_stationary(series, n_m, block_months, rng)
                for yi, age in enumerate(range(s_age, e_age)):
                    if late_60_rate is not None and age >= switch_age:
                        w = max(annual_spend, b * late_60_rate)
                    else:
                        w = annual_spend * (1.0 - dynamic_cut) if (dynamic_cut > 0 and b < prev_b) else annual_spend
                    prev_b = b
                    b = b - w
                    if b <= 0:
                        b = 0.0
                        break
                    for mr in path[yi * 12:(yi + 1) * 12]:
                        b = max(0.0, b * (1.0 + float(mr)))
                if b > 0:
                    alive += 1
            return round(alive / n_sim * 100, 1)

        pf = post_fi or {}
        s_age = int(pf.get("start_age", 46))
        sw = int(pf.get("switch_age", 60))
        e_age = int(pf.get("end_age", 85))
        s_age_40 = max(start_age + 1, s_age - 2)
        def _age_q(q):
            v = int(np.percentile(hit_ages, q))
            return None if v > end_age else v

        return {
            "ages": list(range(start_age, end_age + 1)),
            "p25": p25,
            "p50": p50,
            "p75": p75,
            "age_p25": _age_q(25),
            "age_p50": _age_q(50),
            "age_p75": _age_q(75),
            "survival_35": _surv(fi_target, spend_fi, s_age, e_age),
            "survival_40": _surv(fi_target_40, spend_fi, s_age_40, e_age),
            "survival_40_dyn": _surv(fi_target_40, spend_fi, s_age_40, e_age, dynamic_cut=0.10),
            "survival_60_12": _surv(fi_target, spend_fi, s_age, e_age, late_60_rate=float(pf.get("late_rate", 0.12)), switch_age=sw),
            "survival_35_glide": _surv(fi_target, spend_fi, s_age, e_age, use_glide=True),
            "survival_40_dyn_glide": _surv(fi_target_40, spend_fi, s_age_40, e_age, dynamic_cut=0.10, use_glide=True),
            "ret_weights": f"{round(ret_eq * 100)}/{round(ret_wbd * 100)}",
        }

    ex_idx = idx[idx >= pd.Timestamp("2009-01-01")]
    primary = _sim_regime(ex_idx if len(ex_idx) >= 24 else idx)
    full = _sim_regime(idx)
    primary["basis"] = f"2009+（去06-08极端，{int(block_months)}月平稳块）"
    primary["block_months"] = int(block_months)
    primary["weights"] = f"{round(eq_ratio * 100)}/{round((1.0 - eq_ratio) * 100)}"
    primary["bond_rate"] = bond_r
    primary["spend_fi"] = spend_fi
    primary["full"] = {
        "age_p25": full["age_p25"],
        "age_p50": full["age_p50"],
        "age_p75": full["age_p75"],
        "survival_35": full["survival_35"],
        "survival_40": full["survival_40"],
        "survival_40_dyn": full["survival_40_dyn"],
        "survival_60_12": full["survival_60_12"],
        "survival_35_glide": full["survival_35_glide"],
        "survival_40_dyn_glide": full["survival_40_dyn_glide"],
    }
    return primary


def main():
    print("加载数据...")
    hs = market_data.index_history("H00300")
    dv = market_data.index_history("H00922")

    print("\n=== [1] 实盘综合策略联合回测（含 0.20%/年运作费） ===")
    for start in ("2012-01-01", "2015-01-01", "2018-01-01"):
        a = run_combined(hs, dv, start, False, False, False)
        b_raw = run_combined(hs, dv, start, True, False, False)
        sb = len(b_raw["ks"]) / sum(b_raw["ks"]) if sum(b_raw["ks"]) > 0 else 1.0
        b = run_combined(hs, dv, start, True, False, False, k_scale=sb)
        c = run_combined(hs, dv, start, False, True, False)
        d = run_combined(hs, dv, start, True, True, False, k_scale=sb)
        e = run_combined(hs, dv, start, True, True, True, k_scale=sb)
        print(f"\n起点 {start}")
        print(f"{'策略':<16}{'终值':>11}{'IRR':>8}{'回撤':>8}")
        for name, r in [("A 固定定投", a), ("B 估值加权买", b), ("C L4降半", c), ("D 联合(B+C)", d), ("E 联合+护栏", e)]:
            print(f"{name:<16}{r['final']:>11,.0f}{r['irr']*100:>7.2f}%{r['mdd']:>7.1f}%")

    data = load_json_with_example(DATA_JSON)
    cfg = load_json_with_example(BASE / "config.json")
    recompute_fi_derived(data, cfg)
    fi_cfg = cfg.get("fi", {})
    mc = compute_fi_bootstrap(
        hs, dv,
        fi_base=data["hero"]["fi_base"],
        annual_save=data["projection"]["annual_save"],
        fi_target=data["hero"]["fi_target"],
        start_age=data["projection"]["start_age"],
        end_age=data["projection"]["end_age"],
        post_fi=cfg.get("post_fi"),
        spend_fi=data["hero"].get("spend_fi", 60000),
        fi_target_40=data["hero"].get("fi_target_40", 1500000),
        bond_r=cfg.get("params", {}).get("bond_annual_rate", BOND_ANNUAL),
        repay_first_year=data["projection"].get("repay_first_year", fi_cfg.get("repay_first_year", fi_cfg.get("repay_2027", 0))),
        eq_ratio=float(cfg["targets"]["equity_ratio"]),
        hs_share=float(cfg["targets"]["hs300_share_of_equity"]),
        div_share=float(cfg["targets"]["dividend_share_of_equity"]),
        inflation=float(fi_cfg.get("inflation", INFLATION)),
    )
    print(f"\n=== [3] 历史 Bootstrap 置信带（{mc['basis']}） ===")
    end_a = data["projection"]["end_age"]
    _fa = lambda v: f"{end_a}+" if v is None else str(v)
    print(f"  到达年龄 P25/P50/P75: {_fa(mc['age_p25'])} / {_fa(mc['age_p50'])} / {_fa(mc['age_p75'])} 岁"
          f"（全历史2005+: {_fa(mc['full']['age_p25'])} / {_fa(mc['full']['age_p50'])} / {_fa(mc['full']['age_p75'])} 岁）")
    print(f"  85 岁存活率(2009+去06-08极端): 3.5%={mc['survival_35']}% | 4%={mc['survival_40']}% | 4%动态={mc['survival_40_dyn']}% | 60岁后12%={mc['survival_60_12']}%")
    print(f"  85 岁存活率(全历史2005+):      3.5%={mc['full']['survival_35']}% | 4%={mc['full']['survival_40']}% | 4%动态={mc['full']['survival_40_dyn']}%")

    if "--write-data" in sys.argv:
        with file_lock(DATA_JSON):
            latest_data = load_json_with_example(DATA_JSON)
            latest_data["fi_mc"] = mc
            atomic_write_json(DATA_JSON, latest_data)
        print(f"已写入 {DATA_JSON} 的 fi_mc 字段")


if __name__ == "__main__":
    main()
