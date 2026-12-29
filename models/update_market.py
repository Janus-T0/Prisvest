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
    compute_equity_pct,
    compute_lot_yesterday_pnl,
    convert_amount,
    estimate_asset_value,
    enabled_qdii_radars,
    fetch_fx_rates,
    file_lock,
    last_scheduled as _shared_last_scheduled,
    evaluate_qdii_radar,
    fetch_fund_lsjz,
    fetch_qdii_radar,
    fetch_sp500_otc_limits,
    fetch_tencent_quotes,
    format_signal_note,
    infer_ticker_currency,
    is_cn_fund_code,
    load_json_with_example,
    normalize_currency,
    normalize_fx_config,
    normalize_preferences,
    parse_iso_date_prefix,
    recompute_fi_derived,
    revalue_data_for_fx,
)
from safeio import _fetch_yahoo_chart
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
    erp = (100.0 / hs_pe - y) if hs_pe > 0 else 0.0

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

    stale_sources.update(market_data.get_stale_sources())
    is_stale = bool(stale_sources)
    prev_upd = (prev_market or {}).get("updated") or ""
    updated_s = prev_upd if (is_stale and prev_upd) else ("" if is_stale else datetime.now().strftime("%Y-%m-%d %H:%M"))

    out = {
        "updated": updated_s,
        "stale": is_stale,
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


_GLOBAL_IDX_YAHOO = {"usINX": "^GSPC", "usIXIC": "^IXIC", "hkHSI": "^HSI"}
_GLOBAL_IDX_CACHE = {}


def _global_index_close_on(idx_code, day_iso):
    ys = _GLOBAL_IDX_YAHOO.get(idx_code)
    if not ys or not day_iso:
        return None
    with _INDEX_LOCK:
        rows = _GLOBAL_IDX_CACHE.get(ys)
    if rows is None:
        try:
            rows = _fetch_yahoo_chart(ys, range_s="1mo", timeout=6).get("rows") or []
        except Exception:
            rows = []
        with _INDEX_LOCK:
            _GLOBAL_IDX_CACHE[ys] = rows
    best = None
    for d, v in rows:
        if d <= day_iso:
            best = float(v)
    return best


def nav_index_for(asset, day_iso):
    idx = asset.get("index")
    if not idx or not day_iso:
        return None
    if idx in _GLOBAL_IDX_YAHOO:
        return _global_index_close_on(idx, day_iso)
    sym = idx[2:] if idx.startswith("sh") else idx
    return index_close_on(sym, day_iso)


def ensure_shares(data):
    """一次性迁移：由旧 base_value/base_date 推导 shares，并补齐净值与指数锚点。"""
    base_cur = normalize_preferences(CFG)["currency"]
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
        cur = normalize_currency(a.get("currency") or infer_ticker_currency(code))
        if cur != base_cur:
            orig_pend = float(a["orig_pending"]) if a.get("orig_pending") is not None else convert_amount(float(a.get("pending") or 0), base_cur, cur, CFG)
            if a.get("orig_value") is not None:
                base_v = max(0.0, float(a["orig_value"]) - orig_pend)
            else:
                base_v = convert_amount(max(0.0, float(a.get("value") or 0) - float(a.get("pending") or 0)), base_cur, cur, CFG)
        else:
            pending_v = float(a.get("pending") or 0)
            if a.get("base_value") is not None:
                base_v = float(a.get("base_value") or 0)
            else:
                base_v = max(0.0, float(a.get("value") or 0) - pending_v)
        if base_v > 0 and a.get("base_date"):
            nav_at_base, _ = nav_since(code, a["base_date"])
            shares = round(base_v / nav_at_base, 4) if nav_at_base else 0.0
        else:
            shares = round(base_v / n1, 4) if n1 else 0.0
        a["shares"] = shares
        a["nav"] = n1
        a["nav_date"] = d1
        a["nav_index"] = nav_index_for(a, d1)
        if cur != base_cur:
            a["currency"] = cur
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
    return estimate_asset_value(a, quotes)


def _ensure_shares_nav(data):
    """兼容调用：预热缺失 shares 的基金净值。"""
    pass


def compute_values(data, states, quotes):
    """按最新净值重算市值、昨日收益与盘中估算。

    昨日收益按每笔份额的买入基准算：买入日在 n0（前一净值日）之后的
    份额只承担买入净值到最新净值的涨跌，其余份额承担 n0→n1。

    汇总口径：只累加 nav_date 等于「最新净值日」的基金。各基金
    净值公布时间不同（如债券 T+1 晚间才出），直接相加会把 12-07 的收益
    混进 12-08；未更新的基金放进 pending 返回，由调用方标注日期。
    返回 {"pnl": float, "date": str|None, "pending": [{"name", "nav_date"}]}。
    """
    base_cur = normalize_preferences(CFG)["currency"]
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
        if a.get("shares") is None:
            continue
        n1, n0, d1, d0 = st
        cur = normalize_currency(a.get("currency") or infer_ticker_currency(code))
        pnl_native = compute_lot_yesterday_pnl(a, n1, n0, d0)
        prev_nav_date = a.get("nav_date")
        a["nav"] = n1
        a["nav_date"] = d1
        new_nav_idx = nav_index_for(a, d1)
        if new_nav_idx is not None:
            a["nav_index"] = new_nav_idx
        elif prev_nav_date and prev_nav_date != d1:
            a["nav_index"] = None
        if cur != base_cur:
            orig_pend = float(a["orig_pending"]) if a.get("orig_pending") is not None else convert_amount(float(a.get("pending") or 0), base_cur, cur, CFG)
            orig_val = round((a.get("shares") or 0) * n1 + orig_pend, 2)
            a["currency"] = cur
            a["orig_value"] = orig_val
            val_base = round(convert_amount(orig_val, cur, base_cur, CFG), 2)
            est_native = estimate_value({**a, "pending": orig_pend, "value": orig_val}, quotes)
            est_base = round(convert_amount(float(est_native or orig_val), cur, base_cur, CFG), 2)
            pnl = convert_amount(pnl_native, cur, base_cur, CFG)
            a["value"] = val_base
            a["est_value"] = est_base
            a["yesterday_pnl"] = round(pnl, 2)
        else:
            pnl = pnl_native
            a["yesterday_pnl"] = round(pnl, 2)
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
    return _shared_last_scheduled(today, day)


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
        if item.get("fund_code"):
            a = next((x for x in data["assets"] if x.get("fund_code") == item.get("fund_code")), None)
            if a:
                return a
        if item.get("key"):
            a = next((x for x in data["assets"] if x.get("key") == item.get("key")), None)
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
        amount = round(float(item.get("amount") or 0), 2)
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
        default_fee = 0.001 if is_cn_fund_code(fund_code) else 0.0
        _raw_fr = item.get("fee_rate") if item.get("fee_rate") is not None else asset.get("fee_rate")
        fee_rate = float(default_fee if _raw_fr is None else _raw_fr)
        base_cur = normalize_preferences(CFG)["currency"]
        asset_cur = normalize_currency(asset.get("currency") or infer_ticker_currency(fund_code))
        if asset_cur != base_cur and item.get("orig_amount") is not None:
            amt_native = round(float(item["orig_amount"]), 2)
            amount_base = round(convert_amount(amt_native, asset_cur, base_cur, CFG), 2)
        elif asset_cur != base_cur:
            amt_native = convert_amount(amount, base_cur, asset_cur, CFG)
            amount_base = amount
        else:
            amt_native = float(amount)
            amount_base = amount
        share_dec = 2 if is_cn_fund_code(fund_code) else 4
        shares = round(amt_native / (1.0 + fee_rate) / nav, share_dec)
        asset["shares"] = round((asset.get("shares") or 0) + shares, share_dec)
        old_cost_base = float(asset.get("cost") or 0)
        asset["cost"] = round(old_cost_base + amount_base, 2)
        if asset_cur != base_cur:
            asset["currency"] = asset_cur
            prev_orig_cost = float(asset["orig_cost"]) if asset.get("orig_cost") is not None else convert_amount(old_cost_base, base_cur, asset_cur, CFG)
            asset["orig_cost"] = round(prev_orig_cost + amt_native, 2)
        asset["last_dca_month"] = plan_ym
        asset.pop("dca_check_note", None)
        nd = nav_date.isoformat() if hasattr(nav_date, "isoformat") else str(nav_date)
        asset.setdefault("lots", []).append({"shares": shares, "nav": nav, "date": nd, "amount": round(float(amt_native), 2)})
        done.append((asset["name"], amount_base, shares, nav_date, nav))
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
    base_cur = normalize_preferences(CFG)["currency"]
    settled = []
    for a in data["assets"]:
        code = a.get("fund_code")
        if not code:
            continue
        cur = normalize_currency(a.get("currency") or infer_ticker_currency(code))
        is_fx = cur != base_cur
        default_fee = 0.001 if is_cn_fund_code(code) else 0.0
        share_dec = 2 if is_cn_fund_code(code) else 4
        orders = a.get("pending_orders")
        if orders:
            remaining = []
            fee_rate = float(a.get("fee_rate", default_fee))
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
                if is_fx:
                    pend_native = float(o["orig_amount"]) if o.get("orig_amount") is not None else convert_amount(pend, base_cur, cur, CFG)
                else:
                    pend_native = pend
                shares = round(pend_native / (1.0 + fee_rate) / nav, share_dec)
                a["shares"] = round((a.get("shares") or 0) + shares, share_dec)
                nd = nav_date.isoformat() if hasattr(nav_date, "isoformat") else str(nav_date)
                a["confirm_note"] = f"{until} 确认，{shares} 份，已并入"
                a.setdefault("lots", []).append({"shares": shares, "nav": nav, "date": nd, "amount": round(pend_native, 2)})
                settled.append((a["name"], shares, nav, nd))
            if remaining:
                remaining.sort(key=lambda x: (x.get("until") or "", x.get("order_date") or ""))
                a["pending_orders"] = remaining
                a["pending"] = round(sum(float(x["amount"]) for x in remaining), 2)
                if is_fx:
                    a["orig_pending"] = round(sum(
                        float(x["orig_amount"]) if x.get("orig_amount") is not None else convert_amount(float(x["amount"]), base_cur, cur, CFG)
                        for x in remaining
                    ), 2)
                a["pending_order_date"] = remaining[0]["order_date"]
                a["pending_until"] = remaining[0]["until"]
            else:
                a["pending"] = 0
                a.pop("orig_pending", None)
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
        fee_rate = float(a.get("fee_rate", default_fee))
        if is_fx:
            pend_native = float(a["orig_pending"]) if a.get("orig_pending") is not None else convert_amount(float(pend), base_cur, cur, CFG)
        else:
            pend_native = float(pend)
        shares = round(pend_native / (1.0 + fee_rate) / nav, share_dec)
        a["shares"] = round((a.get("shares") or 0) + shares, share_dec)
        a["pending"] = 0
        a.pop("orig_pending", None)
        a.pop("pending_until", None)
        a.pop("pending_order_date", None)
        a["confirm_note"] = f"{until} 确认，{shares} 份，已并入"
        nd = nav_date.isoformat() if hasattr(nav_date, "isoformat") else str(nav_date)
        # 记录这批份额的买入基准净值与实付金额：首日收益需扣减申购费
        a.setdefault("lots", []).append({"shares": shares, "nav": nav, "date": nd, "amount": round(pend_native, 2)})
        settled.append((a["name"], shares, nav, nd))
    return settled


def update_signal(data, market, today=None):
    """更新指数估值快照与固定定投参考金额。"""
    today = today or date.today()
    sig = data["signal"]
    base_eq = CFG["targets"]["equity_ratio"]
    hs_share = CFG["targets"]["hs300_share_of_equity"]
    base_r = int(base_eq * 100 + 0.5)
    for old_k in ("exit_on", "l4_as_of", "l4_pct", "l4_guard_blocked", "hs300_k"):
        sig.pop(old_k, None)
    sig["target_pct"] = base_r

    a_rows = (market.get("groups") or [{}])[0].get("rows") or []
    hs_row = next((r for r in a_rows if r.get("code") == "sh000300" or r.get("name") == "沪深300"), {})
    pe_k = hs_row.get("pe")
    pct_k = hs_row.get("pct")
    as_of_k = (market.get("updated") or "")[:10] or today.isoformat()
    sig["hs300_pe"] = round(pe_k, 2) if pe_k is not None else None
    sig["hs300_pct"] = round(pct_k, 1) if pct_k is not None else None
    sig["hs300_amt"] = round(CFG["monthly"]["base_equity"] * hs_share)
    sig["div_amt"] = round(CFG["monthly"]["base_equity"] * CFG["targets"]["dividend_share_of_equity"])
    sig["hs300_as_of"] = as_of_k
    sig["hs300_basis"] = "日频"
    sig["as_of"] = today.isoformat()
    for row in a_rows:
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
    dismissed = str(data.get("reconcile_dismissed_month") or "")
    if rec and rec.get("alert"):
        rec_m = str(rec.get("month") or "")
        if dismissed and rec_m and rec_m <= dismissed:
            data.pop("reconcile_alert", None)
        else:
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
    """按已导入的投资申购/赎回流水 + 当前持仓总市值计算实盘年化 XIRR（%）。"""
    assets = data.get("assets") or []
    total_cost = round(sum(float(a.get("cost") or 0) for a in assets if a.get("fund_code")), 2)
    term_val = round(sum(float(a.get("value") or 0) for a in assets if a.get("fund_code")), 2)
    data.setdefault("hero", {})["total_cost"] = total_cost
    if ledger is None or total_cost <= 0 or term_val <= 0:
        data["hero"]["xirr"] = None
        return None
    try:
        months = ledger.load_all()
    except Exception:
        data["hero"]["xirr"] = None
        return None
    base_cur = normalize_preferences(CFG)["currency"]
    cfs = []
    buy_sum = sell_sum = 0.0
    for md in months.values():
        for t in md.get("transactions") or []:
            if t.get("dup_of") or t.get("type") != "investment":
                continue
            kind = ledger._inv_kind(t)
            amt = float(ledger._txn_amt(t, base_cur, CFG))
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
    cfs.append((end_d, term_val))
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
    today_local = date.today().isoformat()
    fx_meta = CFG.get("fx") or {}
    if force_all or (fx_meta.get("fetched_on") or fx_meta.get("updated")) != today_local:
        try:
            fx_fetched = fetch_fx_rates(timeout=5)
            with file_lock(BASE / "config.json"):
                fresh_cfg = load_json_with_example(BASE / "config.json", default={})
                fx_cfg = normalize_fx_config(fresh_cfg)
                merged_rates = dict(fx_cfg["rates_to_cny"])
                merged_rates.update(fx_fetched["rates_to_cny"])
                fx_cfg["rates_to_cny"] = merged_rates
                fx_cfg["updated"] = fx_fetched["updated"]
                fx_cfg["fetched_on"] = fx_fetched.get("fetched_on") or today_local
                fx_cfg["source"] = fx_fetched["source"]
                fresh_cfg["fx"] = fx_cfg
                atomic_write_json(BASE / "config.json", fresh_cfg)
                CFG = fresh_cfg
        except Exception as e:
            print(f"  [warn] 汇率更新失败（沿用本地缓存）: {e}", file=sys.stderr)
    before_bytes = DATA_JSON.read_bytes() if DATA_JSON.exists() else None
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
        # Pre-warm global index history and any due nav_since queries BEFORE acquiring cross-process file locks
        warm_futs = []
        seen_gidx = set()
        today_s = date.today().isoformat()
        for a in (data.get("assets") or []):
            code = a.get("fund_code")
            if not code:
                continue
            st = states.get(_asset_id(a))
            idx_code = a.get("index")
            if st and idx_code in ("usINX", "usIXIC", "hkHSI") and (idx_code, st[2]) not in seen_gidx:
                seen_gidx.add((idx_code, st[2]))
                warm_futs.append(ex.submit(nav_index_for, a, st[2]))
            if a.get("shares") is None:
                warm_futs.append(ex.submit(nav_pair, code, False))
            for o in (a.get("pending_orders") or []):
                u = o.get("until")
                if u and today_s >= u and float(o.get("amount") or 0) > 0:
                    warm_futs.append(ex.submit(nav_since, code, o.get("order_date") or prev_trading_day(a, u)))
            u_leg = a.get("pending_until")
            if not a.get("pending_orders") and u_leg and today_s >= u_leg and float(a.get("pending") or 0) > 0:
                warm_futs.append(ex.submit(nav_since, code, a.get("pending_order_date") or prev_trading_day(a, u_leg)))
        dca_plan = data.get("dca") or {}
        if dca_plan.get("items"):
            sched_d = last_scheduled(date.today(), dca_plan.get("day", 27))
            start_d = parse_iso_date_prefix(dca_plan.get("start"))
            if not start_d or sched_d >= start_d:
                sched_iso = sched_d.isoformat()
                for it in dca_plan["items"]:
                    c = it.get("fund_code")
                    if c and float(it.get("amount") or 0) > 0:
                        warm_futs.append(ex.submit(nav_since, c, sched_iso))
        for wf in warm_futs:
            try:
                wf.result()
            except Exception:
                pass

    # 在跨进程文件锁外完成全部外网拉取；若期间 data.json 被并发修改，缺净值的基金在锁外补抓后重试合并
    market = build_market(data.get("market"))
    for _attempt in range(2):
        missing_funds = []
        with file_lock(DATA_JSON), file_lock(BASE / "config.json"):
            CFG = load_json_with_example(BASE / "config.json")
            cur_bytes = DATA_JSON.read_bytes() if DATA_JSON.exists() else None
            if cur_bytes != before_bytes:
                data = load_json_with_example(DATA_JSON)
                before_bytes = cur_bytes
                if _attempt == 0:
                    missing_funds = [
                        a for a in (data.get("assets") or [])
                        if a.get("fund_code") and _asset_id(a) not in states
                    ]
            if not missing_funds:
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
                revalue_data_for_fx(data, CFG)
                daily = compute_values(data, states, quotes)
                data["hero"]["daily_pnl"] = daily["pnl"]
                data["hero"]["daily_pnl_date"] = daily["date"]
                data["hero"]["daily_pnl_pending"] = daily["pending"]

                # 重算派生字段
                attach_cashflow_actual(data)
                total = sum(float(x.get("value") or 0) for x in data["assets"])
                data["hero"].pop("gjj", None)
                data["hero"]["net_worth"] = round(total - float(data["hero"].get("debt") or 0))
                # FI 口径：可投资金不含现金/应急金与负债
                invest = sum(float(x.get("value") or 0) for x in data["assets"] if asset_category(x) != "cash")
                data["hero"]["fi_base"] = round(invest)
                if "projection" in data:
                    data["projection"]["balance"] = data["hero"]["fi_base"]
                recompute_fi_derived(data, CFG)
                data["hero"]["pending_total"] = round(sum(a.get("pending", 0) for a in data["assets"]), 2)
                for a in data["assets"]:
                    cost = a.get("cost")
                    a["hold_pnl"] = None if (cost is None or asset_category(a) == "cash") else round(float(a["value"]) - float(cost), 2)
                eq_pct = compute_equity_pct(data["assets"], CFG)
                if eq_pct is not None:
                    data["signal"]["equity_pct"] = eq_pct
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
                break
        extra_states = refresh_nav_states({"assets": missing_funds}, force_nav)
        states.update(extra_states)
    print(f"已写入 {DATA_JSON}")
    for g in market["groups"]:
        print(f"  [{g['title']}]")
        for r in g["rows"]:
            print("    ", r)
    for a in data["assets"]:
        print(f"   {a['name']}: {a['value']:,.2f}")


if __name__ == "__main__":
    main()
