# -*- coding: utf-8 -*-
"""
抓市场数据并写入 ../data.json 的 market 字段，并按指数涨跌重算
assets / hero / signal 的派生字段；目标配比与阈值从 config.json 读取。
"""
import calendar
import json
import os
import socket
import sys
import threading
from concurrent.futures import ThreadPoolExecutor
from datetime import date, datetime, timedelta
from pathlib import Path

import pandas as pd

if sys.stdout is not None and hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")

_CODE_DIR = Path(__file__).resolve().parent
if str(_CODE_DIR) not in sys.path:
    sys.path.insert(0, str(_CODE_DIR))
from safeio import (  # noqa: E402
    QDII_RADAR_PRESETS,
    asset_category,
    atomic_write_json,
    enabled_qdii_radars,
    evaluate_qdii_radar,
    fetch_fund_lsjz,
    fetch_qdii_radar,
    fetch_sp500_otc_limits,
    fetch_tencent_quotes,
    format_signal_note,
    load_json_with_example,
    parse_iso_date_prefix,
    recompute_fi_derived,
)
import market_data  # noqa: E402

_root_env = os.environ.get("FINANCE_ROOT")
ROOT = Path(_root_env) if _root_env else _CODE_DIR.parent
BASE = ROOT / "models"
LEDGER_DIR = ROOT / "记账"
if str(LEDGER_DIR) not in sys.path:
    sys.path.insert(0, str(LEDGER_DIR))
try:
    import ledger  # noqa: E402
except Exception:
    ledger = None

DATA_JSON = ROOT / "data.json"
CFG = load_json_with_example(BASE / "config.json")
PCT_WINDOW = 2430


_INDEX_CACHE = {}
_INDEX_LOCK = threading.Lock()


def _index(sym, force=False):
    with _INDEX_LOCK:
        if not force and sym in _INDEX_CACHE:
            return _INDEX_CACHE[sym]
    df = market_data.index_history(sym, force=force)
    with _INDEX_LOCK:
        _INDEX_CACHE[sym] = df
    return df


def index_close_on(sym, day_iso):
    """指数在指定日期（含之前最近交易日）的收盘。"""
    try:
        df = _index(sym)
        s = df["close"].loc[:pd.Timestamp(day_iso)].dropna()
        return float(s.iloc[-1]) if len(s) else None
    except Exception:
        return None


def prev_trading_day(asset, day_iso):
    """pending_until 前一个交易日（申购确认日）。"""
    idx = asset.get("index")
    if idx:
        sym = idx[2:] if idx.startswith("sh") else idx
        try:
            df = _index(sym)
            sub = df.index[df.index < pd.Timestamp(day_iso)]
            if len(sub):
                return sub[-1].strftime("%Y-%m-%d")
        except Exception:
            pass
    d = date.fromisoformat(day_iso) - timedelta(days=1)
    while d.weekday() >= 5:
        d -= timedelta(days=1)
    return d.isoformat()


def pct_of(series, value):
    return market_data.pct_of(series, value, min_samples=500)


def decision_signal(pe, day=20, today=None):
    """定投前决策日（每月 day 日或之前最后一个交易日）的 PE 分位。

    27 日定投，20 日或之前出信号，留 7 天缓冲，保证先决策、后买入。
    """
    return market_data.decision_signal(pe, day=day, today=today, window=PCT_WINDOW)


def bond_10y():
    return market_data.bond_10y()


def bond_10y_latest(force=False):
    return market_data.bond_10y_latest(force=force)


def div_yield_series():
    return market_data.div_yield_series()


A_SHARE = [
    ("沪深300", "000300"),
    ("中证红利", "000922"),
    ("中证500", "000905"),
    ("上证50", "000016"),
]
OVERSEAS = [
    ("恒生指数", "hkHSI"),
    ("纳斯达克", "usIXIC"),
    ("标普500", "usINX"),
]
# 债券指数：中证全债（含信用债，贴近债券基金；无腾讯实时行情，按日更新）
BOND_INDEX = [
    ("中证全债", "H11001"),
]


def _quote(codes):
    """腾讯实时行情：返回 {code: (点位, 涨跌幅)}。"""
    return fetch_tencent_quotes(codes)


def _asset_id(a):
    return a.get("key") or a.get("fund_code") or a.get("name")


def build_market(prev_market=None):
    market_data.reset_stale_sources()
    hs = _index("000300")
    dv = _index("000922")
    y = bond_10y_latest()
    dy = div_yield_series()

    hs_pe = float(hs["pe"].dropna().iloc[-1])
    hs_pct = pct_of(hs["pe"].dropna().iloc[-PCT_WINDOW:], hs_pe)
    cur_dy = float(dy.iloc[-1])
    dv_pct_yield = pct_of(dy.iloc[-PCT_WINDOW:], cur_dy)
    erp = 100.0 / hs_pe - y

    # 实时点位（快）
    stale_sources = set(market_data.get_stale_sources())
    try:
        quotes = _quote([f"sh{c}" for _, c in A_SHARE] + [c for _, c in OVERSEAS])
    except Exception:
        quotes = {}
        stale_sources.add("quotes")
    for _, code in A_SHARE:
        if f"sh{code}" not in quotes:
            stale_sources.add(f"quote_sh{code}")
    for _, code in OVERSEAS:
        if code not in quotes:
            stale_sources.add(f"quote_{code}")

    a_rows = []
    for name, code in A_SHARE:
        df = hs if code == "000300" else (dv if code == "000922" else _index(code))
        pe = float(df["pe"].dropna().iloc[-1])
        pct = pct_of(df["pe"].dropna().iloc[-PCT_WINDOW:], pe)
        q = quotes.get(f"sh{code}")
        row = {
            "name": name,
            "code": f"sh{code}",
            "close": round(q[0], 2) if q else round(float(df["close"].iloc[-1]), 2),
            "chg": round(q[1], 2) if q else round(float(df["chg"].iloc[-1]), 2),
            "pe": round(pe, 2),
            "pct": round(pct, 1) if pct is not None else None,
        }
        if code == "000922":
            row["div"] = round(cur_dy, 2)
            row["div_pct"] = round(dv_pct_yield, 1) if dv_pct_yield is not None else None
        a_rows.append(row)

    # 行情接口失败或部分缺项时，保留旧表里的对应行，避免用空数组覆盖海外指数
    prev_overseas = {}
    for g in (prev_market or {}).get("groups", []):
        if g.get("title") == "海外":
            prev_overseas = {r.get("name"): r for r in g.get("rows", [])}
            break

    o_rows = []
    for name, code in OVERSEAS:
        q = quotes.get(code)
        if q:
            o_rows.append({"name": name, "code": code, "close": round(q[0], 2), "chg": round(q[1], 2)})
        elif name in prev_overseas:
            o_rows.append(prev_overseas[name])

    # 债券指数：无实时行情，取中证官网最近交易日收盘；失败时保留上次的行
    prev_bond = {}
    for g in (prev_market or {}).get("groups", []):
        if g.get("title") == "债券":
            prev_bond = {r.get("name"): r for r in g.get("rows", [])}
            break

    b_rows = []
    for name, code in BOND_INDEX:
        try:
            df = _index(code)
            b_rows.append({
                "name": name,
                "code": code,
                "close": round(float(df["close"].dropna().iloc[-1]), 2),
                "chg": round(float(df["chg"].dropna().iloc[-1]), 2),
            })
        except Exception as e:
            print(f"  [warn] {name} 行情查询失败: {e}", file=sys.stderr)
            stale_sources.add(f"bond_{code}")
            if name in prev_bond:
                b_rows.append(prev_bond[name])

    # L4 上涨触发参考：近 10 年 PE 的 80% 分位对应点位（假设盈利不变）
    pe_win = hs["pe"].dropna().iloc[-PCT_WINDOW:]
    pe_p80 = float(pe_win.quantile(0.8))
    close_now = a_rows[0]["close"] if a_rows else float(hs["close"].iloc[-1])
    trigger = close_now * pe_p80 / hs_pe
    l4 = {
        "pe": round(hs_pe, 2),
        "pct": round(hs_pct, 1) if hs_pct is not None else None,
        "pe_p80": round(pe_p80, 2),
        "trigger_close": round(trigger, 1),
        "upside_pct": round((trigger / close_now - 1) * 100, 1),
        "window": "近10年",
    }

    stale_sources.update(market_data.get_stale_sources())
    is_stale = bool(stale_sources)
    prev_upd = (prev_market or {}).get("updated") or ""
    updated_s = prev_upd if (is_stale and prev_upd) else ("" if is_stale else datetime.now().strftime("%Y-%m-%d %H:%M"))

    out = {
        "updated": updated_s,
        "stale": is_stale,
        "l4": l4,
        "l4_decision": decision_signal(hs["pe"], day=20),
        "cape_guard": market_data.cape_guardrail(hs),
        "groups": [
            {"title": "A股", "rows": a_rows},
            {"title": "海外", "rows": o_rows},
            {"title": "债券", "rows": b_rows},
            {"title": "利率", "rows": [
                {"name": "10Y 国债", "value": round(y, 3), "unit": "%"},
                {"name": "股债性价比", "value": round(erp, 2), "unit": "%",
                 "note": "偏高来自债券端，不可信"},
            ]},
        ],
    }
    if is_stale:
        out["stale_sources"] = sorted(stale_sources)
    return out


def latest_nav(code):
    return market_data.fund_latest_nav(code)


def nav_pair(code, force=False):
    return market_data.fund_nav_pair(code, force=force)


def nav_index_for(asset, day_iso):
    idx = asset.get("index")
    if not idx or not day_iso:
        return None
    sym = idx[2:] if idx.startswith("sh") else idx
    return index_close_on(sym, day_iso)


def ensure_shares(data):
    """一次性迁移：由旧 base_value/base_date 推导 shares，并补齐净值与指数锚点。"""
    changed = []
    for a in data["assets"]:
        code = a.get("fund_code")
        if not code or a.get("shares") is not None:
            continue
        try:
            n1, n0, d1, d0 = nav_pair(code)
        except Exception as e:
            print(f"  [warn] {a['name']} 净值查询失败，暂不迁移份额: {e}", file=sys.stderr)
            continue
        base_v = a.get("base_value") or a.get("value") or 0
        if base_v > 0 and a.get("base_date"):
            nav_at_base, _ = nav_since(code, a["base_date"])
            shares = round(base_v / nav_at_base, 4) if nav_at_base else 0.0
        else:
            shares = round(base_v / n1, 4) if n1 else 0.0
        a["shares"] = shares
        a["nav"] = n1
        a["nav_date"] = d1
        a["nav_index"] = nav_index_for(a, d1)
        for k in ("base_value", "base_index", "base_date"):
            a.pop(k, None)
        changed.append((a["name"], shares, n1, d1))
    return changed


def refresh_nav_states(data, force=False):
    """每只基金只拉一次最新净值（并发），返回 {名称: (今日净值, 昨日净值, 今日日期, 昨日日期)}。"""
    funds = [a for a in data["assets"] if a.get("fund_code")]
    states = {}
    if not funds:
        return states
    with ThreadPoolExecutor(max_workers=min(4, len(funds))) as ex:
        futs = {ex.submit(nav_pair, a["fund_code"], force): a for a in funds}
        for fut, a in futs.items():
            try:
                states[_asset_id(a)] = fut.result()
            except Exception as e:
                print(f"  [warn] {a['name']} 净值查询失败: {e}", file=sys.stderr)
    return states


def estimate_value(a, quotes):
    """盘中参考市值：已确认份额按指数涨跌估算，在途按本金。不写回权威 value。"""
    shares = a.get("shares") or 0
    nav = a.get("nav")
    nav_idx = a.get("nav_index")
    idx = a.get("index")
    pending = a.get("pending") or 0
    if shares and nav and nav_idx and idx and quotes.get(idx) and nav_idx > 0:
        return round(shares * nav * quotes[idx] / nav_idx + pending, 2)
    return a.get("value")


def compute_values(data, states, quotes):
    """按最新净值重算市值、昨日收益与盘中估算。

    昨日收益按每笔份额的买入基准算：买入日在 n0（前一净值日）之后的
    份额只承担买入净值到最新净值的涨跌，其余份额承担 n0→n1。

    汇总口径：只累加 nav_date 等于「最新净值日」的基金。各基金
    净值公布时间不同（如债券 T+1 晚间才出），直接相加会把 12-07 的收益
    混进 12-08；未更新的基金放进 pending 返回，由调用方标注日期。
    返回 {"pnl": float, "date": str|None, "pending": [{"name", "nav_date"}]}。
    """
    rows = []  # (名称, 净值日, 收益)
    for a in data["assets"]:
        code = a.get("fund_code")
        if not code:
            a["est_value"] = a.get("value")
            continue
        st = states.get(_asset_id(a))
        if not st:
            a["yesterday_pnl"] = None
            continue
        n1, n0, d1, d0 = st
        total_shares = a.get("shares") or 0
        lots = [l for l in (a.get("lots") or [])
                if l.get("date") and l["date"] >= d0
                and l.get("shares") and l.get("nav")]
        if lots:
            a["lots"] = lots
        else:
            a.pop("lots", None)
        lot_shares = sum(l["shares"] for l in lots)
        pnl = (total_shares - lot_shares) * (n1 - n0)
        for l in lots:
            if l["date"] == d0 and l.get("amount") is not None:
                pnl += l["shares"] * n1 - float(l["amount"])
            else:
                pnl += l["shares"] * (n1 - l["nav"])
        a["yesterday_pnl"] = round(pnl, 2)
        a["nav"] = n1
        a["nav_date"] = d1
        a["nav_index"] = nav_index_for(a, d1) or a.get("nav_index")
        a["value"] = round((a.get("shares") or 0) * n1 + (a.get("pending") or 0), 2)
        a["est_value"] = estimate_value(a, quotes)
        rows.append((a["name"], d1, pnl))

    if not rows:
        return {"pnl": 0.0, "date": None, "pending": []}
    latest = max(d for _, d, _ in rows)
    return {
        "pnl": round(sum(p for _, d, p in rows if d == latest), 2),
        "date": latest,
        "pending": [{"name": n, "nav_date": d} for n, d, _ in rows if d != latest],
    }


def nav_since(code, day_iso):
    return market_data.fund_nav_since(code, day_iso)


def last_scheduled(today, day):
    """最近一个已到期的“每月 day 号”（可能落在上个月），短月份自动夹紧到月末。"""
    if today.day >= day:
        last_d = calendar.monthrange(today.year, today.month)[1]
        return today.replace(day=min(day, last_d))
    prev = today.replace(day=1) - timedelta(days=1)
    last_d = calendar.monthrange(prev.year, prev.month)[1]
    return prev.replace(day=min(day, last_d))


def apply_dca(data, today=None):
    """定投到期自动记账：按信号金额买入，累加 shares 与 cost。

    27 日遇周末/节假日会顺延到下一交易日；这里用“最近一个已到期的 27 日”
    作为计划月份，并等净值日期 >= 该日才记账，避免用周五净值记周一扣款。
    每只基金单独记录 last_dca_month，某只净值未出不会拖累另一只，也不会重复买入。
    """
    plan = data.get("dca")
    if not plan:
        return []
    today = today or date.today()
    day = plan.get("day", 27)
    scheduled = last_scheduled(today, day)
    start_d = parse_iso_date_prefix(plan.get("start"))
    if start_d and scheduled < start_d:
        return []
    plan_ym = scheduled.strftime("%Y-%m")
    sig = data.get("signal", {})
    done = []
    def _match_dca_asset(item):
        if item.get("key"):
            a = next((x for x in data["assets"] if x.get("key") == item.get("key")), None)
            if a:
                return a
        if item.get("fund_code"):
            a = next((x for x in data["assets"] if x.get("fund_code") == item.get("fund_code")), None)
            if a:
                return a
        return next((x for x in data["assets"] if x.get("name") == item.get("name")), None)

    for item in plan.get("items", []):
        asset = _match_dca_asset(item)
        if not asset:
            continue
        if asset.get("last_dca_month") == plan_ym:
            continue
        fund_code = item.get("fund_code") or asset.get("fund_code")
        if not fund_code:
            continue
        amount = int(round(item.get("amount", 0)))
        if amount <= 0:
            asset["last_dca_month"] = plan_ym
            asset.pop("dca_check_note", None)
            continue
        try:
            nav, nav_date = nav_since(fund_code, scheduled.isoformat())
        except Exception as e:
            print(f"  [warn] {item['name']} 定投净值查询失败: {e}", file=sys.stderr)
            continue
        if not nav or nav_date is None:
            print(f"  [wait] {item['name']}: {scheduled} 之后的净值未出")
            continue
        fee_rate = float(item.get("fee_rate", asset.get("fee_rate", 0.001)))
        shares = round(amount / (1.0 + fee_rate) / nav, 2)
        asset["shares"] = round((asset.get("shares") or 0) + shares, 4)
        asset["cost"] = round((asset.get("cost") or 0) + amount, 2)
        asset["last_dca_month"] = plan_ym
        asset.pop("dca_check_note", None)
        nd = nav_date.isoformat() if hasattr(nav_date, "isoformat") else str(nav_date)
        asset.setdefault("lots", []).append({"shares": shares, "nav": nav, "date": nd, "amount": round(float(amount), 2)})
        if sig.get("exit_on") and asset.get("key") == "hs300":
            print(f"  [注意] L4 止盈生效中，{asset['name']} 仍按固定计划 ¥{amount} 记账；若尚未在支付宝暂停，请手动处理")
        done.append((asset["name"], amount, shares, nav_date, nav))
    items = plan.get("items", [])
    if items and all(
        (_match_dca_asset(it) or {}).get("last_dca_month") == plan_ym
        for it in items
    ):
        data["last_dca_month"] = plan_ym
    return done


def settle_pending(data, today=None):
    """在途申购到期后，按申购确认日净值转成份额；cost 已含在途本金，不再重复加。"""
    today = today or date.today()
    today_iso = today.isoformat() if hasattr(today, "isoformat") else str(today)
    settled = []
    for a in data["assets"]:
        code = a.get("fund_code")
        if not code:
            continue
        orders = a.get("pending_orders")
        if orders:
            remaining = []
            fee_rate = float(a.get("fee_rate", 0.001))
            for o in orders:
                until = o.get("until")
                pend = float(o.get("amount") or 0)
                if not until or today_iso < until or pend <= 0:
                    if pend > 0:
                        remaining.append(o)
                    continue
                order_date = o.get("order_date") or prev_trading_day(a, until)
                try:
                    nav, nav_date = nav_since(code, order_date)
                except Exception as e:
                    print(f"  [warn] {a['name']} 确认净值查询失败: {e}", file=sys.stderr)
                    remaining.append(o)
                    continue
                if not nav or nav_date is None:
                    print(f"  [wait] {a['name']}: {order_date} 的确认净值未出")
                    remaining.append(o)
                    continue
                shares = round(pend / (1.0 + fee_rate) / nav, 2)
                a["shares"] = round((a.get("shares") or 0) + shares, 4)
                nd = nav_date.isoformat() if hasattr(nav_date, "isoformat") else str(nav_date)
                a["confirm_note"] = f"{until} 确认，{shares} 份，已并入"
                a.setdefault("lots", []).append({"shares": shares, "nav": nav, "date": nd, "amount": round(pend, 2)})
                settled.append((a["name"], shares, nav, nd))
            if remaining:
                remaining.sort(key=lambda x: (x["until"], x["order_date"]))
                a["pending_orders"] = remaining
                a["pending"] = round(sum(float(x["amount"]) for x in remaining), 2)
                a["pending_order_date"] = remaining[0]["order_date"]
                a["pending_until"] = remaining[0]["until"]
            else:
                a["pending"] = 0
                a.pop("pending_orders", None)
                a.pop("pending_until", None)
                a.pop("pending_order_date", None)
            continue

        until = a.get("pending_until")
        pend = a.get("pending") or 0
        if not until or today_iso < until or pend <= 0:
            continue
        order_date = a.get("pending_order_date") or prev_trading_day(a, until)
        try:
            nav, nav_date = nav_since(code, order_date)
        except Exception as e:
            print(f"  [warn] {a['name']} 确认净值查询失败: {e}", file=sys.stderr)
            continue
        if not nav or nav_date is None:
            print(f"  [wait] {a['name']}: {order_date} 的确认净值未出")
            continue
        fee_rate = float(a.get("fee_rate", 0.001))
        shares = round(pend / (1.0 + fee_rate) / nav, 2)
        a["shares"] = round((a.get("shares") or 0) + shares, 4)
        a["pending"] = 0
        a.pop("pending_until", None)
        a.pop("pending_order_date", None)
        a["confirm_note"] = f"{until} 确认，{shares} 份，已并入"
        nd = nav_date.isoformat() if hasattr(nav_date, "isoformat") else str(nav_date)
        # 记录这批份额的买入基准净值与实付金额：首日收益需扣减申购费
        a.setdefault("lots", []).append({"shares": shares, "nav": nav, "date": nd, "amount": round(float(pend), 2)})
        settled.append((a["name"], shares, nav, nd))
    return settled


def update_signal(data, market, today=None):
    """更新 L4 状态（仅沪深300降半 + CAPE 护栏）与固定定投参考金额。"""
    today = today or date.today()
    lm = market.get("l4_decision")
    sig = data["signal"]
    base_eq = CFG["targets"]["equity_ratio"]
    hs_share = CFG["targets"]["hs300_share_of_equity"]
    hs_scale = CFG["params"].get("exit_hs300_scale", 0.5)
    base_r = int(base_eq * 100 + 0.5)
    exit_r = int(base_eq * (hs_share * hs_scale + (1.0 - hs_share)) * 100 + 0.5)
    enable_l4 = bool(CFG.get("params", {}).get("enable_l4", False))
    if lm:
        if enable_l4 and sig.get("l4_as_of") != lm["as_of"]:
            hi = CFG["params"]["exit_high_pct"]
            lo = CFG["params"]["exit_low_pct"]
            prev_exit = bool(sig.get("exit_on"))
            guard_warn = bool((market.get("cape_guard") or {}).get("warn"))
            if lm["pct"] > hi:
                if guard_warn:
                    sig["exit_on"] = prev_exit
                    sig["l4_guard_blocked"] = True
                else:
                    sig["exit_on"] = True
                    sig["l4_guard_blocked"] = False
            elif lm["pct"] < lo:
                sig["exit_on"] = False
                sig["l4_guard_blocked"] = False
            else:
                sig["exit_on"] = prev_exit
                sig["l4_guard_blocked"] = False
        sig["l4_as_of"] = lm["as_of"]
        sig["l4_pct"] = lm["pct"]
    if not enable_l4:
        sig["exit_on"] = False
        sig["l4_guard_blocked"] = False
    sig["target_pct"] = exit_r if sig.get("exit_on") else base_r

    use_dec = bool(
        lm and lm.get("as_of")
        and lm["as_of"][:7] == today.strftime("%Y-%m")
        and lm["as_of"] <= today.isoformat()
    )
    if use_dec:
        pct_k, pe_k, as_of_k, basis = lm["pct"], lm["pe"], lm["as_of"], "决策日"
    else:
        pct_k, pe_k = market["l4"].get("pct"), market["l4"].get("pe")
        as_of_k = (market.get("updated") or "")[:10] or today.isoformat()
        basis = "日频"
    sig.pop("hs300_k", None)
    sig["hs300_pe"] = round(pe_k, 2) if pe_k is not None else None
    sig["hs300_pct"] = round(pct_k, 1) if pct_k is not None else None
    sig["hs300_amt"] = round(CFG["monthly"]["base_equity"] * hs_share)
    sig["div_amt"] = round(CFG["monthly"]["base_equity"] * CFG["targets"]["dividend_share_of_equity"])
    sig["hs300_as_of"] = as_of_k
    sig["hs300_basis"] = basis
    sig["as_of"] = today.isoformat()
    for row in market["groups"][0]["rows"]:
        if row.get("name") == "中证红利":
            if row.get("div") is not None:
                sig["div_yield"] = row["div"]
            if row.get("div_pct") is not None:
                sig["div_pct"] = row["div_pct"]
    return 1.0


def update_signal_note(data):
    """按当前权益占比与目标动态生成信号说明。"""
    format_signal_note(data.get("signal") or {})


def attach_cashflow_actual(data):
    """把记账近 12 个月实际收支写进 data.json，仅作展示，不动 FI 预算基线。"""
    if ledger is None:
        return
    try:
        cf = ledger.dashboard_cashflow(12)
    except Exception as e:
        print(f"  [warn] 记账现金流读取失败: {e}", file=sys.stderr)
        return
    if cf is None:
        data.pop("cashflow_actual", None)
        return
    data["cashflow_actual"] = cf


def attach_reconcile_alert(data):
    """把最近月份投资流水与定投计划的金额对账告警写入 data.json。"""
    if ledger is None or not hasattr(ledger, "investment_reconcile"):
        return
    try:
        rec = ledger.investment_reconcile(data.get("dca"))
    except Exception as e:
        print(f"  [warn] 投资对账检查失败: {e}", file=sys.stderr)
        return
    if rec and rec.get("alert"):
        data["reconcile_alert"] = rec
    else:
        data.pop("reconcile_alert", None)


SP500_OTC = [
    ("050025", "博时标普500联接A"),
    ("161125", "易方达标普500A"),
    ("018064", "华夏标普500联接A"),
    ("017028", "国泰标普500联接A"),
    ("007721", "天弘标普500A"),
    ("017641", "摩根标普500A"),
]
SP500_ETF = [
    ("sh513500", "513500", "博时标普500ETF"),
    ("sh513650", "513650", "南方标普500ETF"),
    ("sz159655", "159655", "华夏标普500ETF"),
    ("sz159612", "159612", "国泰标普500ETF"),
]


def evaluate_sp500_window(otc_rows, etf_rows, min_daily=300, max_premium_pct=1.0, checked_at=None):
    """纯函数：根据场外限额与场内溢价率判定标普500 是否出现买入窗口。"""
    return evaluate_qdii_radar(
        "标普500", otc_rows, etf_rows,
        min_daily=min_daily, max_premium_pct=max_premium_pct,
        checked_at=checked_at, has_otc=True,
    )


def check_sp500_window(prev=None, force=False):
    """抓取标普500 场外 QDII 限额与场内 ETF 溢价率；失败时不阻断主流程。"""
    import urllib.request
    if not force:
        cached = market_data.load_cache("sp500_window", market_data.INDEX_TTL)
        if cached is not None:
            return cached
    ov = CFG.get("overseas") or {}
    min_daily = float(ov.get("otc_min_daily_limit", 300))
    max_prem = float(ov.get("etf_max_premium_pct", 1.0))

    def _fetch_otc():
        try:
            rows = fetch_sp500_otc_limits(SP500_OTC)
            if rows:
                return rows
        except Exception:
            pass
        rows = []
        try:
            import akshare as ak
            df = ak.fund_purchase_em()
            sub = df[df["基金代码"].isin([c for c, _ in SP500_OTC])]
            name_map = dict(SP500_OTC)
            for _, r in sub.iterrows():
                code = str(r["基金代码"])
                lim = r.get("日累计限定金额")
                rows.append({
                    "code": code,
                    "name": name_map.get(code, str(r.get("基金简称", code))),
                    "status": str(r.get("申购状态") or ""),
                    "limit": float(lim) if pd.notna(lim) else 0.0,
                })
        except Exception as e:
            print(f"  [warn] 标普500 场外限额查询失败: {e}", file=sys.stderr)
        return rows

    def _fetch_lsjz(fcode):
        rows = fetch_fund_lsjz(fcode, page_size=1, timeout=8)
        if rows:
            return {"FSRQ": rows[-1][0], "DWJZ": str(rows[-1][1])}
        return None

    def _fetch_etfs():
        rows = []
        try:
            with ThreadPoolExecutor(max_workers=5) as ex:
                q_fut = ex.submit(_quote, [q for q, _, _ in SP500_ETF])
                ls_futs = {fcode: ex.submit(_fetch_lsjz, fcode) for _, fcode, _ in SP500_ETF}
                quotes = q_fut.result()
                for qcode, fcode, name in SP500_ETF:
                    px = (quotes.get(qcode) or (None,))[0]
                    if not px:
                        continue
                    row = ls_futs[fcode].result()
                    if row and row.get("DWJZ"):
                        nav = float(row["DWJZ"])
                        rows.append({
                            "code": fcode,
                            "name": name,
                            "price": round(px, 4),
                            "nav": round(nav, 4),
                            "nav_date": row.get("FSRQ"),
                            "premium_pct": round((px / nav - 1) * 100, 2),
                        })
        except Exception as e:
            print(f"  [warn] 标普500 场内溢价查询失败: {e}", file=sys.stderr)
        return rows

    with ThreadPoolExecutor(max_workers=2) as ex:
        otc_fut = ex.submit(_fetch_otc)
        etf_fut = ex.submit(_fetch_etfs)
        otc_rows = otc_fut.result()
        etf_rows = etf_fut.result()

    if not otc_rows and not etf_rows:
        return prev
    res = evaluate_sp500_window(otc_rows, etf_rows, min_daily=min_daily, max_premium_pct=max_prem)
    market_data.save_cache("sp500_window", res)
    return res


def check_qdii_radars(radar_ids, prev_list=None, force=False):
    """按用户开启的预设雷达列表并发抓取并缓存结果；单雷达失败时保留旧值。"""
    if not radar_ids:
        return []
    ov = CFG.get("overseas") or {}
    min_daily = float(ov.get("otc_min_daily_limit", 300))
    max_prem = float(ov.get("etf_max_premium_pct", 1.0))
    prev_map = {r.get("id"): r for r in (prev_list or []) if isinstance(r, dict) and r.get("id")}

    def _one(rid):
        ckey = f"qdii_radar_{rid}"
        if not force:
            cached = market_data.load_cache(ckey, market_data.INDEX_TTL)
            if isinstance(cached, dict) and cached.get("min_daily") == min_daily and cached.get("max_premium_pct") == max_prem:
                return cached
        try:
            res = fetch_qdii_radar(rid, min_daily=min_daily, max_premium_pct=max_prem)
            if res.get("otc_all") or res.get("etf_all"):
                market_data.save_cache(ckey, res)
                return res
        except Exception as e:
            print(f"  [warn] 雷达 {rid} 查询失败: {e}", file=sys.stderr)
        return prev_map.get(rid)

    with ThreadPoolExecutor(max_workers=min(4, len(radar_ids))) as ex:
        return [r for r in ex.map(_one, radar_ids) if r is not None]


def attach_sp500_window(data):
    """将标普500 买入窗口监测结果写入 data.json。"""
    res = check_sp500_window(data.get("sp500_window"))
    if res:
        data["sp500_window"] = res


def compute_portfolio_xirr(data, today=None):
    """按支付宝基金申购/赎回现金流 + 当前持仓总市值计算实盘年化 XIRR（%）。"""
    assets = data.get("assets") or []
    total_cost = round(sum(float(a.get("cost") or 0) for a in assets if a.get("fund_code")), 2)
    fi_base = float((data.get("hero") or {}).get("fi_base") or 0)
    data.setdefault("hero", {})["total_cost"] = total_cost
    if ledger is None or total_cost <= 0 or fi_base <= 0:
        data["hero"]["xirr"] = None
        return None
    try:
        months = ledger.load_all()
    except Exception:
        data["hero"]["xirr"] = None
        return None
    cfs = []
    buy_sum = sell_sum = 0.0
    for md in months.values():
        for t in md.get("transactions") or []:
            if t.get("dup_of") or t.get("type") != "investment" or t.get("platform") != "支付宝":
                continue
            kind = ledger._inv_kind(t)
            amt = float(t.get("amount") or 0)
            if amt <= 0 or kind not in ("buy", "sell"):
                continue
            try:
                d = date.fromisoformat(t["date"])
            except Exception:
                continue
            if kind == "buy":
                cfs.append((d, -amt))
                buy_sum += amt
            else:
                cfs.append((d, amt))
                sell_sum += amt
    net_in = buy_sum - sell_sum
    end_d = today or date.today()
    if len(cfs) < 2 or abs(net_in - total_cost) / total_cost > 0.25:
        data["hero"]["xirr"] = None
        return None
    cfs.sort(key=lambda x: x[0])
    if (end_d - cfs[0][0]).days < 14:
        data["hero"]["xirr"] = None
        return None
    cfs.append((end_d, fi_base))
    r = market_data.irr(cfs)
    if r is None:
        data["hero"]["xirr"] = None
        return None
    data["hero"]["xirr"] = round(r * 100, 2)
    return data["hero"]["xirr"]


def is_primary_writer():
    host = (CFG.get("primary_writer_host") or "").strip().lower()
    return not host or socket.gethostname().strip().lower() == host


def main():
    global CFG
    CFG = load_json_with_example(BASE / "config.json")
    if "--auto" in sys.argv and not is_primary_writer():
        print(f"当前主机 {socket.gethostname()} 不是主写机，跳过自动写盘")
        return
    force_all = "--force" in sys.argv
    force_nav = force_all or ("--force-nav" in sys.argv)
    print("抓取市场数据...")
    data = load_json_with_example(DATA_JSON)
    radar_ids = enabled_qdii_radars(CFG)
    with ThreadPoolExecutor(max_workers=8) as ex:
        idx_futs = [ex.submit(_index, sym, force_all) for sym in ("000300", "000922", "000905", "000016", "H00922", "H11001")]
        bond_fut = ex.submit(bond_10y_latest, force_all)
        nav_fut = ex.submit(refresh_nav_states, data, force_nav)
        rd_fut = ex.submit(check_qdii_radars, radar_ids, data.get("qdii_radars"), force_all) if radar_ids else None
        for fut in idx_futs:
            try:
                fut.result()
            except Exception:
                pass
        try:
            bond_fut.result()
        except Exception:
            pass
        states = nav_fut.result()
        qdii_radars_res = rd_fut.result() if rd_fut is not None else []

    market = build_market(data.get("market"))
    data["market"] = market
    data.setdefault("meta", {})["as_of"] = date.today().isoformat()
    update_signal(data, market)

    # 旧结构迁移：base_value/base_index -> shares/nav/nav_index
    migrated = ensure_shares(data)
    for name, shares, nav, nav_date in migrated:
        print(f"  已迁移份额 {name}: {shares} 份（{nav_date} 净值 {nav}）")

    # 在途确认 / 定投记账（新份额带买入基准，昨日收益从买入日算起）
    settled = settle_pending(data)
    for name, shares, nav, nav_date in settled:
        print(f"  已确认 {name}: {shares} 份（{nav_date} 净值 {nav}）")
    dca_done = apply_dca(data)
    for name, amount, shares, nav_date, nav in dca_done:
        print(f"  定投已记账 {name}: ¥{amount:,} → {shares} 份（{nav_date} 净值）")

    # 按最新净值重算市值/昨日收益；盘中指数估算单独放 est_value
    a_rows = market["groups"][0]["rows"]
    overseas_rows = next((g["rows"] for g in market["groups"] if g.get("title") == "海外"), [])
    bond_rows = next((g["rows"] for g in market["groups"] if g.get("title") == "债券"), [])
    quotes = {r["code"]: r["close"] for r in a_rows + overseas_rows + bond_rows if r.get("code") and r.get("close") is not None}
    daily = compute_values(data, states, quotes)
    data["hero"]["daily_pnl"] = daily["pnl"]
    data["hero"]["daily_pnl_date"] = daily["date"]
    data["hero"]["daily_pnl_pending"] = daily["pending"]

    # 重算派生字段
    attach_cashflow_actual(data)
    total = sum(float(x.get("value") or 0) for x in data["assets"])
    data["hero"]["net_worth"] = round(total + data["hero"]["gjj"] - data["hero"]["debt"])
    # FI 口径：可投资金不含现金/应急金与负债、公积金
    invest = sum(float(x.get("value") or 0) for x in data["assets"] if asset_category(x) != "cash")
    data["hero"]["fi_base"] = round(invest)
    if "projection" in data:
        data["projection"]["balance"] = data["hero"]["fi_base"]
    recompute_fi_derived(data, CFG)
    data["hero"]["pending_total"] = round(sum(a.get("pending", 0) for a in data["assets"]), 2)
    for a in data["assets"]:
        cost = a.get("cost")
        a["hold_pnl"] = round(a["value"] - cost, 2) if cost else None
    eq = sum(float(x.get("value") or 0) for x in data["assets"] if asset_category(x) == "equity")
    bond = sum(float(x.get("value") or 0) for x in data["assets"] if asset_category(x) == "bond")
    if eq + bond:
        data["signal"]["equity_pct"] = round(eq / (eq + bond) * 100, 1)
    update_signal_note(data)
    attach_reconcile_alert(data)
    data.pop("sp500_window", None)
    if radar_ids:
        if qdii_radars_res:
            data["qdii_radars"] = qdii_radars_res
    else:
        data.pop("qdii_radars", None)
    compute_portfolio_xirr(data)
    for r in (data.get("qdii_radars") or []):
        print(" ", r.get("summary", ""))

    # 月度快照：同月覆盖，保留最近 120 个月，供看板以后画真实净值曲线
    today = date.today()
    hist = data.setdefault("history", [])
    snap = {
        "month": today.strftime("%Y-%m"),
        "fi_base": data["hero"]["fi_base"],
        "net_worth": data["hero"]["net_worth"],
        "equity_pct": data["signal"].get("equity_pct"),
        "cost": data["hero"].get("total_cost"),
    }
    hist[:] = [h for h in hist if h.get("month") != snap["month"]] + [snap]
    data["history"] = sorted(hist, key=lambda h: h["month"])[-120:]

    atomic_write_json(DATA_JSON, data)
    print(f"已写入 {DATA_JSON}")
    for g in market["groups"]:
        print(f"  [{g['title']}]")
        for r in g["rows"]:
            print("    ", r)
    for a in data["assets"]:
        print(f"   {a['name']}: {a['value']:,.2f}")


if __name__ == "__main__":
    main()
