# -*- coding: utf-8 -*-
"""本地看板服务。启动后浏览器自动打开，页面内有刷新按钮。"""
import calendar
import importlib.util
import json
import os
import re
import secrets
import socket
import subprocess
import sys
import threading
import time
import webbrowser
from concurrent.futures import ThreadPoolExecutor
from datetime import date, datetime, timedelta
from http.server import BaseHTTPRequestHandler, HTTPServer, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlparse

FROZEN = getattr(sys, "frozen", False)
SESSION_TOKEN = secrets.token_urlsafe(24)


def _asset_id(a):
    return a.get("key") or a.get("fund_code") or a.get("name")


def _inject_session_token(html_str):
    tok_js = json.dumps(SESSION_TOKEN)
    snippet = (
        f"<script>(function(){{const T={tok_js},F=window.fetch;"
        "window.fetch=function(u,o){o=o?Object.assign({},o):{};"
        "const m=(o.method||'GET').toUpperCase();"
        "const url=typeof u==='string'?u:(u&&u.url||'');"
        "if(m==='POST'&&(url.startsWith('/')||url.startsWith(location.origin))){"
        "const h=new Headers(o.headers||{});"
        "if(!h.has('X-Prisvest-Token'))h.set('X-Prisvest-Token',T);"
        "o.headers=h;}return F.call(this,u,o);};})();</script>"
    )
    if "</head>" in html_str:
        return html_str.replace("</head>", snippet + "</head>", 1)
    return snippet + html_str

sys.path.insert(0, str(Path(__file__).resolve().parent))
import updater  # noqa: E402
from safeio import (  # noqa: E402
    QDII_RADAR_PRESETS,
    asset_category,
    atomic_write_json,
    enabled_qdii_radars,
    fetch_bond_10y_latest,
    fetch_fund_lsjz,
    fetch_qdii_radar,
    fetch_tencent_quotes,
    format_signal_note,
    load_json_with_example,
    parse_iso_date_prefix,
    recompute_fi_derived,
)


def _finance_root():
    env = os.environ.get("FINANCE_ROOT")
    if env:
        return Path(env)
    return Path(__file__).resolve().parent.parent


def _resource(name):
    # 优先用外部文件（改页面不用重新打包），没有则用打包内置副本
    external = ROOT / name
    if external.exists():
        return external
    if FROZEN:
        return Path(sys._MEIPASS) / name
    return external


ROOT = _finance_root()
BASE = ROOT / "models"
DATA = ROOT / "data.json"
TPL = _resource("dashboard.template.html")
BOOKS = _resource("books.template.html")
CFG = BASE / "config.json"
PORT = 8765
_DATA_LOCK = threading.Lock()
ON_WAKE = None
ON_QUIT = None

sys.path.insert(0, str(ROOT / "记账"))
try:
    import ledger  # noqa: E402
except Exception:  # 记账模块缺失时投资页照常工作
    ledger = None


def _venv_python():
    local = os.environ.get("LOCALAPPDATA")
    if not local:
        return None
    p = Path(local) / "FinanceModel" / "venv" / "Scripts" / "python.exe"
    return p if p.exists() else None


_FAST_BOND_CACHE = {"ts": 0.0, "val": None}


def _last_scheduled(today_d, day):
    if today_d.day >= day:
        last_d = calendar.monthrange(today_d.year, today_d.month)[1]
        return today_d.replace(day=min(day, last_d))
    prev = today_d.replace(day=1) - timedelta(days=1)
    last_d = calendar.monthrange(prev.year, prev.month)[1]
    return prev.replace(day=min(day, last_d))


def _fast_refresh_in_process(auto=False):
    """同日无待办事件时，纯标准库并发直连刷新（~0.3-0.5s，零子进程）；不满足条件返回 None。"""
    if not DATA.exists():
        return None
    try:
        data = json.loads(DATA.read_text(encoding="utf-8"))
    except Exception:
        return None
    today_d = date.today()
    today_iso = today_d.isoformat()
    mkt = data.get("market") or {}
    if (mkt.get("updated") or "")[:10] != today_iso:
        return None
    assets = data.get("assets") or []
    funds = [a for a in assets if a.get("fund_code")]
    if not funds or any(a.get("shares") is None for a in funds):
        return None
    for a in funds:
        for o in (a.get("pending_orders") or []):
            if o.get("until") and float(o.get("amount") or 0) > 0 and today_iso >= o["until"]:
                return None
        if float(a.get("pending") or 0) > 0 and a.get("pending_until") and today_iso >= a["pending_until"]:
            return None
    dca = data.get("dca") or {}
    if dca.get("items"):
        sched = _last_scheduled(today_d, int(dca.get("day", 27)))
        start_d = parse_iso_date_prefix(dca.get("start"))
        if not start_d or sched >= start_d:
            plan_ym = sched.strftime("%Y-%m")
            for it in dca["items"]:
                a = next((x for x in assets if it.get("key") and x.get("key") == it.get("key")), None)
                if not a and it.get("fund_code"):
                    a = next((x for x in assets if x.get("fund_code") == it.get("fund_code")), None)
                if not a:
                    a = next((x for x in assets if x.get("name") == it.get("name")), None)
                if a and a.get("last_dca_month") != plan_ym:
                    return None

    quote_codes = []
    for g in (mkt.get("groups") or []):
        if g.get("title") in ("A股", "海外"):
            quote_codes.extend(r["code"] for r in (g.get("rows") or []) if r.get("code"))
    quote_set = set(quote_codes)

    now_mono = time.monotonic()
    need_bond = (_FAST_BOND_CACHE["val"] is None) or (now_mono - _FAST_BOND_CACHE["ts"] > 3600)

    try:
        with ThreadPoolExecutor(max_workers=6) as ex:
            q_fut = ex.submit(fetch_tencent_quotes, quote_codes, 8)
            nav_futs = {_asset_id(a): ex.submit(fetch_fund_lsjz, a["fund_code"], 5, 8) for a in funds}
            b_fut = ex.submit(fetch_bond_10y_latest, 8) if need_bond else None
            quotes = q_fut.result()
            nav_rows = {aid: fut.result() for aid, fut in nav_futs.items()}
            if b_fut is not None:
                _FAST_BOND_CACHE["val"] = b_fut.result()
                _FAST_BOND_CACHE["ts"] = now_mono
    except Exception:
        return None

    if quote_codes and (not quotes or any(c not in quotes for c in quote_codes)):
        return None

    now_dt = datetime.now()
    for a in funds:
        rows = nav_rows.get(_asset_id(a)) or []
        if len(rows) < 2:
            return None
        d1 = rows[-1][0]
        idx = a.get("index")
        if d1 != a.get("nav_date") and idx and idx in quote_set and not (d1 == today_iso and now_dt.hour >= 15 and idx in quotes):
            return None

    for g in (mkt.get("groups") or []):
        if g.get("title") in ("A股", "海外"):
            for r in (g.get("rows") or []):
                q = quotes.get(r.get("code"))
                if q:
                    r["close"] = round(q[0], 2)
                    r["chg"] = round(q[1], 2)
        elif g.get("title") == "利率" and _FAST_BOND_CACHE["val"] is not None:
            y = float(_FAST_BOND_CACHE["val"])
            hs_pe = (mkt.get("l4") or {}).get("pe")
            for r in (g.get("rows") or []):
                if r.get("name") == "10Y 国债":
                    r["value"] = round(y, 3)
                elif r.get("name") == "股债性价比" and hs_pe:
                    r["value"] = round(100.0 / float(hs_pe) - y, 2)

    l4 = mkt.get("l4") or {}
    hs_q = quotes.get("sh000300")
    if hs_q and l4.get("pe") and l4.get("pe_p80"):
        close_now = hs_q[0]
        trigger = close_now * float(l4["pe_p80"]) / float(l4["pe"])
        l4["trigger_close"] = round(trigger, 1)
        l4["upside_pct"] = round((trigger / close_now - 1) * 100, 1)
    mkt["updated"] = now_dt.strftime("%Y-%m-%d %H:%M")
    mkt["stale"] = False
    mkt.pop("stale_sources", None)

    idx_px = {c: q[0] for c, q in quotes.items()}
    for g in (mkt.get("groups") or []):
        if g.get("title") == "债券":
            for r in (g.get("rows") or []):
                if r.get("code") and r.get("close") is not None:
                    idx_px[r["code"]] = float(r["close"])

    pnl_rows = []
    for a in assets:
        if not a.get("fund_code"):
            a["est_value"] = a.get("value")
            continue
        rows = nav_rows[_asset_id(a)]
        (d0, n0), (d1, n1) = rows[-2], rows[-1]
        total_shares = float(a.get("shares") or 0)
        lots = [l for l in (a.get("lots") or []) if l.get("date") and l["date"] >= d0 and l.get("shares") and l.get("nav")]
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
        if d1 != a.get("nav_date") and d1 == today_iso and a.get("index") in idx_px:
            a["nav_index"] = idx_px[a["index"]]
        a["nav"] = n1
        a["nav_date"] = d1
        pend = float(a.get("pending") or 0)
        a["value"] = round(total_shares * n1 + pend, 2)
        ni, idx = a.get("nav_index"), a.get("index")
        if total_shares and n1 and ni and idx and idx in quotes and ni > 0:
            a["est_value"] = round(total_shares * n1 * idx_px[idx] / ni + pend, 2)
        else:
            a["est_value"] = a["value"]
        pnl_rows.append((a["name"], d1, pnl))

    if pnl_rows:
        latest = max(d for _, d, _ in pnl_rows)
        hero = data.setdefault("hero", {})
        hero["daily_pnl"] = round(sum(p for _, d, p in pnl_rows if d == latest), 2)
        hero["daily_pnl_date"] = latest
        hero["daily_pnl_pending"] = [{"name": n, "nav_date": d} for n, d, _ in pnl_rows if d != latest]

    _recompute_hero(data)
    atomic_write_json(DATA, data)
    return True, "", False


def _can_run_embedded_update():
    if not FROZEN:
        return False
    return all(importlib.util.find_spec(m) is not None for m in ("update_market", "pandas", "akshare"))


def run_refresh(auto=False):
    """手动/自动刷新：同日优先走进程内纯标准库直连（~0.3-0.5s），跨天/待办走内置模式或 update_market.py。"""
    if auto and CFG.exists():
        try:
            host = (json.loads(CFG.read_text(encoding="utf-8")).get("primary_writer_host") or "").strip().lower()
            if host and socket.gethostname().strip().lower() != host:
                return True, "", True
        except Exception:
            pass
    fast = _fast_refresh_in_process(auto=auto)
    if fast is not None:
        return fast
    flag = "--auto" if auto else "--force-nav"
    env = os.environ.copy()
    env["FINANCE_ROOT"] = str(ROOT)
    if _can_run_embedded_update():
        args = [sys.executable, "--update-market", flag]
    else:
        py = _venv_python()
        if py is None and not FROZEN:
            py = Path(sys.executable)
        if py is None:
            return False, "当前轻量版 exe 未内置全量行情依赖，请改用 GitHub Releases 免安装版或先运行 models/setup.bat", False
        script = BASE / "update_market.py"
        args = [str(py), "-I", str(script), flag]
    try:
        r = subprocess.run(
            args,
            capture_output=True, text=True, encoding="utf-8", errors="replace",
            timeout=180,
            stdin=subprocess.DEVNULL,
            env=env,
            creationflags=subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0,
        )
    except subprocess.TimeoutExpired:
        return False, "更新超时（>180 秒）", False
    if r.returncode != 0:
        msg = ((r.stderr or "") + (r.stdout or "")).strip()[-300:]
        return False, msg or "update_market.py 执行失败", False
    skipped = auto and ("跳过自动写盘" in (r.stdout or ""))
    return True, "", skipped


def sync_cashflow_actual():
    """把记账近 12 个月实际收支同步写入 data.json（纯标准库，不依赖 pandas）。"""
    if ledger is None or not DATA.exists():
        return
    try:
        cf = ledger.dashboard_cashflow(12)
    except Exception:
        return
    with _DATA_LOCK:
        data = json.loads(DATA.read_text(encoding="utf-8"))
        if cf is None:
            data.pop("cashflow_actual", None)
        else:
            data["cashflow_actual"] = cf
        if hasattr(ledger, "investment_reconcile"):
            rec = ledger.investment_reconcile(data.get("dca"))
            if rec and rec.get("alert"):
                data["reconcile_alert"] = rec
            else:
                data.pop("reconcile_alert", None)
        _recompute_hero(data)
        atomic_write_json(DATA, data)


def _next_workday(d):
    while d.weekday() >= 5:
        d += timedelta(days=1)
    return d


def _next_confirm_date(order_time_str=None):
    """按基金申购规则：15:00 前算当日，15:00 后顺延下一工作日；T+1 确认，T+2 起计收益。"""
    if order_time_str:
        s = str(order_time_str).strip().replace("T", " ")
        dt = None
        for fmt in ("%Y-%m-%d %H:%M", "%Y-%m-%d %H:%M:%S", "%Y-%m-%d"):
            try:
                dt = datetime.strptime(s, fmt)
                break
            except ValueError:
                pass
        if dt is None:
            raise ValueError(f"无效下单时间: {order_time_str}")
    else:
        dt = datetime.now()
    order_d = dt.date()
    if dt.hour >= 15 or order_d.weekday() >= 5:
        if order_d.weekday() < 5 and dt.hour >= 15:
            order_d += timedelta(days=1)
        order_d = _next_workday(order_d)
    confirm_d = _next_workday(order_d + timedelta(days=1))
    return order_d.isoformat(), confirm_d.isoformat()


def _asset_category(a):
    return asset_category(a)


def setup_init(req):
    """通用初始化配置向导：支持任意资产列表、类别、代码与月定投，写入 data.json / config.json。"""
    def _num(raw, key, default=0.0, lo=0.0, hi=1e9):
        try:
            val = float(default if raw in (None, "") else raw)
        except (TypeError, ValueError):
            raise ValueError(f"字段 {key} 必须为数字")
        if val < lo or val > hi:
            raise ValueError(f"字段 {key} 超出范围 ({lo}..{hi})")
        return val

    start_age = int(round(_num(req.get("start_age"), "start_age", 25, 18, 80)))
    annual_income = round(_num(req.get("annual_income"), "annual_income", 120000), 2)
    annual_spend = round(_num(req.get("annual_spend"), "annual_spend", 60000, 1.0), 2)
    medical_annual = round(_num(req.get("medical_annual"), "medical_annual", 6000), 2)
    equity_ratio = round(_num(req.get("equity_ratio"), "equity_ratio", 80, 0, 100) / 100.0, 4)
    today_s = date.today().strftime("%Y-%m-%d")

    raw_assets = req.get("assets")
    new_assets = []
    dca_items = []
    eq_monthly = 0.0
    bond_monthly = 0.0
    slot_order = (1, 5, 3, 2, 6, 7, 4, 8)
    invest_slot_idx = 0
    seen_names = set()
    seen_codes = set()
    keep_fields = (
        "lots", "pending", "pending_orders", "pending_order_date",
        "pending_until", "confirm_note", "fee_rate", "settlement_days",
        "last_dca_month", "index", "nav", "nav_date", "nav_index",
    )
    if isinstance(raw_assets, list) and raw_assets:
        with _DATA_LOCK:
            data = load_json_with_example(DATA, default={})
            old_by_key = {
                str(a.get("key") or ""): a
                for a in (data.get("assets") or [])
                if a.get("key")
            }
            for i, row in enumerate(raw_assets):
                name = str(row.get("name") or "").strip()
                if not name:
                    continue
                if name in seen_names:
                    raise ValueError(f"资产名称重复：{name}")
                seen_names.add(name)
                cat = str(row.get("category") or "other").strip().lower()
                if cat not in ("equity", "bond", "cash", "gold", "other"):
                    cat = "other"
                key = re.sub(r"[^a-zA-Z0-9_-]", "", str(row.get("key") or "")) or f"asset_{i + 1}"
                val = round(_num(row.get("value"), f"{name}.value", 0.0), 2)
                mdca = round(_num(row.get("monthly_dca"), f"{name}.monthly_dca", 0.0), 2)
                code = str(row.get("fund_code") or "").strip()
                if code:
                    if code in seen_codes:
                        raise ValueError(f"基金代码重复：{code}")
                    seen_codes.add(code)
                if cat == "cash":
                    slot = 8
                else:
                    slot = slot_order[invest_slot_idx % len(slot_order)]
                    invest_slot_idx += 1
                old = old_by_key.get(key)
                item = {
                    "name": name,
                    "key": key,
                    "category": cat,
                    "slot": slot,
                    "value": val,
                    "est_value": val,
                }
                if code:
                    item["fund_code"] = code
                if old:
                    for fk in keep_fields:
                        if fk in old and old[fk] is not None:
                            item[fk] = old[fk]
                    same_val = abs(float(old.get("value") or 0) - val) < 0.005
                    same_code = (old.get("fund_code") or "") == code
                    if same_val and same_code and old.get("shares") is not None:
                        item["shares"] = old["shares"]
                    else:
                        item.pop("nav_index", None)
                        item.pop("nav", None)
                        item.pop("nav_date", None)
                if cat != "cash":
                    raw_cost = row.get("cost")
                    if raw_cost not in (None, ""):
                        cost_v = round(_num(raw_cost, f"{name}.cost", 0.0), 2)
                    elif old and old.get("cost") is not None:
                        cost_v = round(float(old["cost"]), 2)
                    else:
                        cost_v = val
                    item["cost"] = cost_v
                    item["hold_pnl"] = round(val - cost_v, 2) if cost_v > 0 else 0.0
                else:
                    item["hold_pnl"] = None
                new_assets.append(item)
                if mdca > 0:
                    dca_item = {"key": key, "name": name, "amount": mdca}
                    if code:
                        dca_item["fund_code"] = code
                    dca_items.append(dca_item)
                    if cat == "equity":
                        eq_monthly += mdca
                    elif cat == "bond":
                        bond_monthly += mdca
            if not new_assets:
                raise ValueError("请至少保留一项资产")

            cfg = load_json_with_example(CFG, default={})
            cfg.setdefault("targets", {})["equity_ratio"] = equity_ratio
            cfg.setdefault("monthly", {})["base_equity"] = round(eq_monthly, 2)
            cfg["monthly"]["bond"] = round(bond_monthly, 2)
            cfg.setdefault("fi", {})["annual_income"] = annual_income
            cfg["fi"]["base_spend"] = annual_spend
            cfg["fi"]["medical_annual"] = medical_annual
            atomic_write_json(CFG, cfg)

            data["meta"] = {"as_of": today_s, "version": "本地配置"}
            data["assets"] = new_assets
            data["cashflow"] = {
                "income": annual_income,
                "spend": annual_spend,
                "save": round(annual_income - annual_spend, 2),
                "source": "setup",
                "label": "初始化填写",
            }
            proj = dict(data.get("projection") or {})
            proj.update({
                "start_age": start_age,
                "annual_save": round(max(0.0, annual_income - annual_spend), 2),
                "end_age": max(start_age + 25, 55),
            })
            data["projection"] = proj
            dca = dict(data.get("dca") or {"day": 27})
            dca["items"] = dca_items
            data["dca"] = dca
            data.setdefault("signal", {})["target_pct"] = int(round(equity_ratio * 100))
            _recompute_hero(data)
            recompute_fi_derived(data, cfg)
            atomic_write_json(DATA, data)
    else:
        raise ValueError("请至少添加一项资产")
    return {"ok": True, "as_of": today_s, "assets": len(new_assets)}


def _recompute_hero(data):
    """按 assets / gjj / debt 重算派生字段。"""
    hero = data.setdefault("hero", {})
    assets = data.get("assets") or []
    for a in assets:
        if a.get("fund_code"):
            cost = a.get("cost")
            a["hold_pnl"] = round(float(a["value"]) - float(cost), 2) if cost else None
    total = sum(float(a.get("value") or 0) for a in assets)
    hero["net_worth"] = round(total + float(hero.get("gjj") or 0) - float(hero.get("debt") or 0))
    invest = sum(float(a.get("value") or 0) for a in assets if _asset_category(a) != "cash")
    hero["fi_base"] = round(invest)
    hero["pending_total"] = round(sum(float(a.get("pending") or 0) for a in assets), 2)
    if "projection" in data:
        data["projection"]["balance"] = hero["fi_base"]
    if CFG.exists():
        try:
            recompute_fi_derived(data, json.loads(CFG.read_text(encoding="utf-8")))
        except Exception:
            pass

    eq = sum(float(x.get("value") or 0) for x in assets if _asset_category(x) == "equity")
    bond = sum(float(x.get("value") or 0) for x in assets if _asset_category(x) == "bond")
    if eq + bond > 0:
        data.setdefault("signal", {})["equity_pct"] = round(eq / (eq + bond) * 100, 1)
    format_signal_note(data.get("signal") or {})

    ym = date.today().strftime("%Y-%m")
    hist = data.setdefault("history", [])
    total_cost = round(sum(float(a.get("cost") or 0) for a in assets if a.get("fund_code")), 2)
    hero["total_cost"] = total_cost
    snap = {
        "month": ym,
        "fi_base": hero["fi_base"],
        "net_worth": hero["net_worth"],
        "equity_pct": (data.get("signal") or {}).get("equity_pct"),
        "cost": total_cost,
    }
    hist[:] = [h for h in hist if h.get("month") != ym] + [snap]
    data["history"] = sorted(hist, key=lambda h: h["month"])[-120:]


def get_sidebar_badges(data=None):
    """汇总侧边栏徽章与数据新鲜度状态。"""
    invest_todos = 0
    invest_alert = False
    sp500_open = False
    data_status = "stale"
    data_updated = ""
    if data is not None:
        d = data
    else:
        try:
            d = load_json_with_example(DATA, default=None)
        except Exception:
            d = None
    if d is not None:
        try:
            cur_ym = date.today().strftime("%Y-%m")
            for c in (d.get("checklist") or []):
                if c.get("status") == "done":
                    continue
                due = c.get("due")
                if not due or due <= cur_ym:
                    invest_todos += 1
            invest_alert = bool((d.get("signal") or {}).get("exit_on"))
            cfg_for_radar = load_json_with_example(CFG, default={})
            r_ids = enabled_qdii_radars(cfg_for_radar)
            r_map = {r.get("id"): r for r in (d.get("qdii_radars") or []) if isinstance(r, dict)}
            if not r_map and "sp500" in r_ids and isinstance(d.get("sp500_window"), dict):
                r_map["sp500"] = d["sp500_window"]
            sp500_open = any(bool((r_map.get(rid) or {}).get("open")) for rid in r_ids)
            upd = (d.get("market") or {}).get("updated") or ""
            data_updated = upd
            if upd:
                dt = datetime.strptime(upd[:16], "%Y-%m-%d %H:%M")
                days = (datetime.now() - dt).days
                if upd[:10] == date.today().isoformat():
                    data_status = "fresh"
                elif days <= 35:
                    data_status = "warn"
                else:
                    data_status = "stale"
        except Exception:
            pass
    books_pending = 0
    books_unconfirmed = 0
    books_unreviewed_reimb = 0
    if ledger is not None:
        try:
            pc = ledger.pending_counts()
            books_pending = pc.get("pending", 0)
            books_unconfirmed = pc.get("unconfirmed", 0)
            books_unreviewed_reimb = pc.get("unreviewed_reimb", 0)
        except Exception:
            pass
    return {
        "invest_todos": invest_todos,
        "invest_alert": invest_alert,
        "sp500_open": sp500_open,
        "books_pending": books_pending,
        "books_unconfirmed": books_unconfirmed,
        "books_unreviewed_reimb": books_unreviewed_reimb,
        "data_status": data_status,
        "data_updated": data_updated,
    }


def calibrate(req):
    """本地校准/记一笔接口（balances / trade / reconcile）。"""
    mode = req.get("mode")
    with _DATA_LOCK:
        data = load_json_with_example(DATA)
        assets = data.get("assets") or []
        hero = data.setdefault("hero", {})
        if mode == "balances":
            cash_val = float(req.get("cash"))
            debt_val = float(req.get("debt"))
            gjj_val = float(req.get("gjj"))
            if cash_val < 0 or debt_val < 0 or gjj_val < 0:
                raise ValueError("金额不能为负数")
            cash_asset = next((a for a in assets if asset_category(a) == "cash"), None)
            if not cash_asset:
                raise ValueError("未找到现金资产项")
            cash_asset["value"] = round(cash_val, 2)
            cash_asset["est_value"] = round(cash_val, 2)
            hero["debt"] = round(debt_val, 2)
            hero["gjj"] = round(gjj_val, 2)
        elif mode == "trade":
            code = str(req.get("fund_code") or "").strip()
            action = req.get("action")
            amount = float(req.get("amount"))
            if amount <= 0:
                raise ValueError("交易金额必须大于 0")
            a = next((x for x in assets if x.get("fund_code") == code), None)
            if not a:
                raise ValueError(f"未找到基金 {code}")
            if action == "buy":
                order_d, until_d = _next_confirm_date(req.get("order_time"))
                orders = list(a.get("pending_orders") or [])
                if not orders and float(a.get("pending") or 0) > 0 and a.get("pending_until"):
                    orders.append({
                        "amount": round(float(a["pending"]), 2),
                        "order_date": a.get("pending_order_date") or a["pending_until"],
                        "until": a["pending_until"],
                    })
                merged = False
                for o in orders:
                    if o.get("order_date") == order_d and o.get("until") == until_d:
                        o["amount"] = round(float(o["amount"]) + amount, 2)
                        merged = True
                        break
                if not merged:
                    orders.append({"amount": round(amount, 2), "order_date": order_d, "until": until_d})
                orders.sort(key=lambda x: (x["until"], x["order_date"]))
                a["pending_orders"] = orders
                a["pending"] = round(sum(float(o["amount"]) for o in orders), 2)
                a["cost"] = round(float(a.get("cost") or 0) + amount, 2)
                a["pending_order_date"] = orders[0]["order_date"]
                a["pending_until"] = orders[0]["until"]
                a["confirm_note"] = f"{order_d} 申购 ¥{amount:,.2f}，预计 {until_d} 起计收益"
                a["value"] = round(float(a.get("shares") or 0) * float(a.get("nav") or 0) + a["pending"], 2)
                a["est_value"] = a["value"]
            elif action == "sell":
                nav = float(a.get("nav") or 0)
                if nav <= 0:
                    raise ValueError("当前净值无效，无法按份额扣减")
                old_shares = float(a.get("shares") or 0)
                pending = float(a.get("pending") or 0)
                confirmed_val = old_shares * nav
                if amount > confirmed_val + 0.01:
                    raise ValueError("赎回金额不能超过已确认市值")
                sell_shares = min(old_shares, round(amount / nav, 4))
                new_shares = max(0.0, round(old_shares - sell_shares, 4))
                if old_shares > 0 and a.get("cost"):
                    confirmed_cost = max(0.0, float(a["cost"]) - pending)
                    a["cost"] = round(confirmed_cost * (new_shares / old_shares) + pending, 2)
                a["shares"] = new_shares
                # 按 FIFO 同步扣减 lots 份额与按比例缩减 amount，保持昨日盈亏口径一致
                if new_shares <= 0:
                    a.pop("lots", None)
                elif a.get("lots"):
                    rem = sell_shares
                    kept = []
                    for l in a["lots"]:
                        ls = float(l.get("shares") or 0)
                        if rem <= 1e-6:
                            kept.append(l)
                            continue
                        if ls <= rem + 1e-6:
                            rem = max(0.0, rem - ls)
                            continue
                        new_ls = round(ls - rem, 4)
                        ratio = new_ls / ls if ls > 0 else 0.0
                        nl = dict(l)
                        nl["shares"] = new_ls
                        if nl.get("amount") is not None:
                            nl["amount"] = round(float(nl["amount"]) * ratio, 2)
                        kept.append(nl)
                        rem = 0.0
                    # 确保 sum(lots.shares) <= new_shares
                    if kept:
                        a["lots"] = kept
                    else:
                        a.pop("lots", None)
                a["value"] = round(new_shares * nav + pending, 2)
                a["est_value"] = a["value"]
            else:
                raise ValueError("无效交易类型")
        elif mode == "reconcile":
            code = str(req.get("fund_code") or "").strip()
            shares = float(req.get("shares"))
            if shares < 0:
                raise ValueError("份额不能为负数")
            a = next((x for x in assets if x.get("fund_code") == code), None)
            if not a:
                raise ValueError(f"未找到基金 {code}")
            a["shares"] = round(shares, 4)
            if req.get("cost") is not None and str(req.get("cost")).strip() != "":
                cost_v = float(req.get("cost"))
                if cost_v < 0:
                    raise ValueError("持仓成本不能为负数")
                a["cost"] = round(cost_v, 2)
            a["value"] = round(a["shares"] * float(a.get("nav") or 0) + float(a.get("pending") or 0), 2)
            a["est_value"] = a["value"]
            a.pop("dca_check_note", None)
        elif mode == "add_fund":
            code = str(req.get("fund_code") or "").strip()
            name = str(req.get("name") or "").strip()
            key = str(req.get("key") or "").strip()
            if not re.fullmatch(r"\d{6}", code):
                raise ValueError("基金代码必须为 6 位数字")
            if not name:
                raise ValueError("基金名称不能为空")
            if key not in ("hs300", "dividend", "overseas", "bond", "equity", "gold", "other"):
                raise ValueError("无效资产类别")
            cat_map = {
                "hs300": "equity",
                "dividend": "equity",
                "overseas": "equity",
                "equity": "equity",
                "bond": "bond",
                "gold": "gold",
                "other": "other",
            }
            cat = cat_map[key]
            if any(x.get("fund_code") == code for x in assets):
                raise ValueError(f"基金代码 {code} 已存在")
            if any(x.get("name") == name for x in assets):
                raise ValueError(f"基金名称 {name} 已存在")

            shares = float(req.get("shares") or 0)
            cost = float(req.get("cost") or 0)
            pending = float(req.get("pending") or 0)
            dca_amount = float(req.get("dca_amount") or 0)
            fee_rate = float(req.get("fee_rate") if req.get("fee_rate") not in (None, "") else 0.0012)
            if shares < 0 or cost < 0 or pending < 0 or dca_amount < 0:
                raise ValueError("份额、成本、在途或定投金额不能为负数")
            if not (0 <= fee_rate < 0.1):
                raise ValueError("申购费率范围应为 0% ~ 10%")

            try:
                rows = fetch_fund_lsjz(code, page_size=5, timeout=8)
            except Exception as e:
                raise ValueError(f"无法查询基金 {code} 净值: {e}") from e
            if not rows:
                raise ValueError(f"未查到基金 {code} 净值，请确认代码")
            d1, n1 = rows[-1]
            d0, n0 = rows[-2] if len(rows) >= 2 else (d1, n1)

            raw_idx = req.get("index")
            if raw_idx in ("none", ""):
                idx = None
            elif raw_idx is None:
                idx = {"hs300": "sh000300", "dividend": "sh000922", "overseas": "usINX", "bond": "H11001"}.get(key)
            else:
                idx = str(raw_idx).strip() or None

            nav_idx = None
            if idx:
                for g in (data.get("market") or {}).get("groups") or []:
                    for r in g.get("rows") or []:
                        if r.get("code") == idx and r.get("close") is not None:
                            nav_idx = float(r["close"])
                            break

            slot = max((int(x.get("slot") or 0) for x in assets), default=0) + 1
            val = round(shares * n1 + pending, 2)
            if pending > 0 and cost == 0:
                cost = round(pending, 2)
            new_asset = {
                "name": name,
                "key": key,
                "category": cat,
                "fund_code": code,
                "slot": slot,
                "shares": round(shares, 4),
                "nav": n1,
                "nav_date": d1,
                "cost": round(cost, 2),
                "pending": round(pending, 2),
                "value": val,
                "est_value": val,
                "fee_rate": round(fee_rate, 6),
                "yesterday_pnl": round(shares * (n1 - n0), 2),
            }
            if idx:
                new_asset["index"] = idx
            if nav_idx is not None:
                new_asset["nav_index"] = nav_idx
            if key == "overseas":
                new_asset["settlement_days"] = 2
            if pending > 0:
                order_d, until_d = _next_confirm_date()
                new_asset["pending_orders"] = [{"amount": round(pending, 2), "order_date": order_d, "until": until_d}]
                new_asset["pending_order_date"] = order_d
                new_asset["pending_until"] = until_d
                new_asset["confirm_note"] = f"{order_d} 申购 ¥{pending:,.2f}，预计 {until_d} 起计收益"

            cash_idx = next((i for i, x in enumerate(assets) if asset_category(x) == "cash"), len(assets))
            assets.insert(cash_idx, new_asset)

            if dca_amount > 0:
                dca_amt_i = int(round(dca_amount))
                dca = data.setdefault("dca", {"day": 27, "items": []})
                dca.setdefault("items", []).append({
                    "name": name,
                    "amount": dca_amt_i,
                    "fund_code": code,
                    "fee_rate": round(fee_rate, 6),
                })
                if CFG.exists():
                    cfg = json.loads(CFG.read_text(encoding="utf-8"))
                    m_cfg = cfg.setdefault("monthly", {})
                    if key == "bond":
                        m_cfg["bond"] = int(m_cfg.get("bond", 0)) + dca_amt_i
                    else:
                        m_cfg["base_equity"] = int(m_cfg.get("base_equity", 0)) + dca_amt_i
                    atomic_write_json(CFG, cfg)
        else:
            raise ValueError("无效校准模式")
        _recompute_hero(data)
        atomic_write_json(DATA, data)
    return {"ok": True, "hero": data["hero"]}


def save_radars(req):
    """保存用户勾选的 QDII 雷达预设与阈值，并即时拉取最新限额/溢价。"""
    raw_ids = req.get("radars")
    if not isinstance(raw_ids, list):
        raise ValueError("radars 必须为列表")
    valid_ids = []
    for rid in raw_ids:
        k = str(rid).strip().lower()
        if k in QDII_RADAR_PRESETS and k not in valid_ids:
            valid_ids.append(k)
    try:
        min_daily = float(300 if req.get("min_daily") in (None, "") else req.get("min_daily"))
        max_prem = float(1.0 if req.get("max_premium_pct") in (None, "") else req.get("max_premium_pct"))
    except (TypeError, ValueError):
        raise ValueError("阈值必须为数字")
    if min_daily < 0:
        raise ValueError("场外日限额阈值不能为负数")
    if not (-10 <= max_prem <= 50):
        raise ValueError("场内溢价阈值范围应为 -10% ~ 50%")

    results = []
    if valid_ids:
        def _fetch_one(rid):
            spec = QDII_RADAR_PRESETS[rid]
            try:
                return fetch_qdii_radar(rid, min_daily=min_daily, max_premium_pct=max_prem, timeout=6)
            except Exception as e:
                return {
                    "id": rid,
                    "name": spec["name"],
                    "checked_at": datetime.now().strftime("%Y-%m-%d %H:%M"),
                    "open": False,
                    "has_otc": bool(spec.get("otc")),
                    "min_daily": min_daily,
                    "max_premium_pct": max_prem,
                    "otc_hits": [], "etf_hits": [], "otc_all": [], "etf_all": [],
                    "summary": f"{spec['name']} 暂时获取失败：{str(e)[:80]}",
                }
        with ThreadPoolExecutor(max_workers=min(4, len(valid_ids))) as ex:
            results = list(ex.map(_fetch_one, valid_ids))

    with _DATA_LOCK:
        cfg = load_json_with_example(CFG, default={})
        ov = cfg.setdefault("overseas", {})
        ov["radars"] = valid_ids
        ov["otc_min_daily_limit"] = round(min_daily, 2)
        ov["etf_max_premium_pct"] = round(max_prem, 2)
        ov.pop("enable_sp500_radar", None)
        atomic_write_json(CFG, cfg)

        data = load_json_with_example(DATA, default={})
        data.pop("sp500_window", None)
        if valid_ids:
            data["qdii_radars"] = results
        else:
            data.pop("qdii_radars", None)
        atomic_write_json(DATA, data)
    return {"ok": True, "radars": valid_ids, "qdii_radars": results}


def render():
    data = load_json_with_example(DATA)
    # 规则/参数从 config.json 合并（目标配比、阈值等），并实时重算 FI 派生字段
    cfg = load_json_with_example(CFG, default=None)
    if cfg is not None:
        recompute_fi_derived(data, cfg)
        data["rules"] = cfg
    data["radar_catalog"] = [
        {"id": k, "name": v["name"], "desc": v["desc"]}
        for k, v in QDII_RADAR_PRESETS.items()
    ]
    data["app_info"] = {
        "version": updater.APP_VERSION,
        "repo": updater.GITHUB_REPO,
        "frozen": FROZEN,
    }
    data["sidebar_badges"] = get_sidebar_badges(data=data)
    tpl = TPL.read_text(encoding="utf-8")
    payload = json.dumps(data, ensure_ascii=False, indent=2).replace("<", "\\u003c")
    return _inject_session_token(tpl.replace("__DATA__", payload))


class Handler(BaseHTTPRequestHandler):
    def _send(self, code, body, ctype):
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("X-Frame-Options", "DENY")
        self.send_header("Referrer-Policy", "no-referrer")
        self.send_header("Connection", "close")
        self.end_headers()
        self.wfile.write(body)

    def _json(self, payload, code=200):
        self._send(code, json.dumps(payload, ensure_ascii=False).encode("utf-8"),
                   "application/json; charset=utf-8")

    def _is_local_request(self, require_token=False):
        raw_host = (self.headers.get("Host") or "").strip()
        host_parts = raw_host.split(":")
        host = host_parts[0].lower()
        host_port = host_parts[1] if len(host_parts) > 1 else ""
        if host not in ("127.0.0.1", "localhost"):
            return False
        for hdr in ("Origin", "Referer"):
            val = self.headers.get(hdr)
            if val:
                if val.strip().lower() == "null":
                    return False
                u = urlparse(val)
                if (u.hostname or "").lower() not in ("127.0.0.1", "localhost"):
                    return False
                if host_port and u.port is not None and str(u.port) != host_port:
                    return False
        if require_token:
            tok = self.headers.get("X-Prisvest-Token") or ""
            if not tok or not secrets.compare_digest(tok, SESSION_TOKEN):
                return False
        return True

    def do_GET(self):
        if not self._is_local_request():
            self._json({"ok": False, "err": "forbidden"}, 403)
            return
        parsed = urlparse(self.path)
        path = parsed.path
        if path == "/api/ping":
            self._json({"ok": True})
        elif path == "/api/update/check":
            q = parse_qs(parsed.query)
            force = (q.get("force") or ["0"])[0] == "1"
            res = updater.check_update(force=force)
            res["frozen"] = FROZEN
            self._json(res)
        elif path == "/api/quotes":
            q = parse_qs(parsed.query)
            raw_codes = (q.get("codes") or [""])[0]
            codes = [c.strip() for c in raw_codes.split(",") if c.strip()]
            valid = [c for c in codes if re.fullmatch(r"[A-Za-z0-9_]{2,20}", c)][:30]
            if not valid:
                self._json({"ok": True, "quotes": {}})
                return
            try:
                raw_q = fetch_tencent_quotes(valid, timeout=6)
                out = {k: {"close": v[0], "chg": v[1]} for k, v in raw_q.items()}
                self._json({"ok": True, "quotes": out})
            except Exception as e:
                self._json({"ok": False, "err": str(e)[:200]}, 502)
        elif path in ("/", "/index.html", "/invest"):
            self._send(200, render().encode("utf-8"), "text/html; charset=utf-8")
        elif path == "/books":
            if BOOKS.exists():
                bhtml = _inject_session_token(BOOKS.read_text(encoding="utf-8"))
                self._send(200, bhtml.encode("utf-8"), "text/html; charset=utf-8")
            else:
                self.send_error(404)
        elif path == "/api/books/summary":
            if ledger is None:
                self._json({"ok": False, "err": "记账模块未加载"}, 500)
                return
            try:
                q = parse_qs(parsed.query)
                month = (q.get("month") or [None])[0]
                months = ledger.all_months()
                if not month:
                    month = months[-1] if months else datetime.now().strftime("%Y-%m")
                include_dups = (q.get("dups") or ["0"])[0] == "1"
                res = ledger.summary(month, include_dups=include_dups)
                res["sidebar_badges"] = get_sidebar_badges()
                if DATA.exists() and hasattr(ledger, "investment_reconcile"):
                    try:
                        dca = json.loads(DATA.read_text(encoding="utf-8")).get("dca")
                        res["reconcile_alert"] = ledger.investment_reconcile(dca, month=month)
                    except Exception:
                        pass
                self._json(res)
            except ValueError as e:
                self._json({"ok": False, "err": str(e)[:300]}, 400)
            except Exception as e:
                self._json({"ok": False, "err": str(e)[:300]}, 500)
        elif path == "/api/books/range":
            if ledger is None:
                self._json({"ok": False, "err": "记账模块未加载"}, 500)
                return
            try:
                q = parse_qs(parsed.query)
                start_m = (q.get("start") or [None])[0]
                end_m = (q.get("end") or [None])[0]
                include_dups = (q.get("dups") or ["0"])[0] == "1"
                res = ledger.range_summary(start_m, end_m, include_dups=include_dups)
                res["sidebar_badges"] = get_sidebar_badges()
                if DATA.exists() and hasattr(ledger, "investment_reconcile"):
                    try:
                        dca = json.loads(DATA.read_text(encoding="utf-8")).get("dca")
                        res["reconcile_alert"] = ledger.investment_reconcile(dca, month=res.get("month"))
                    except Exception:
                        pass
                self._json(res)
            except ValueError as e:
                self._json({"ok": False, "err": str(e)[:300]}, 400)
            except Exception as e:
                self._json({"ok": False, "err": str(e)[:300]}, 500)
        elif path == "/api/books/insights":
            if ledger is None:
                self._json({"ok": False, "err": "记账模块未加载"}, 500)
                return
            try:
                self._json({
                    "ok": True,
                    "coverage": ledger.coverage(12),
                    "recurring": ledger.detect_recurring(12),
                    "budgets": (ledger.load_rules().get("monthly_budgets") or {}),
                })
            except Exception as e:
                self._json({"ok": False, "err": str(e)[:300]}, 500)
        else:
            self.send_error(404)

    def do_POST(self):
        parsed = urlparse(self.path)
        need_tok = parsed.path != "/api/wake"
        if not self._is_local_request(require_token=need_tok):
            self._json({"ok": False, "err": "forbidden"}, 403)
            return
        try:
            length = int(self.headers.get("Content-Length") or 0)
        except ValueError:
            self._json({"ok": False, "err": "invalid content-length"}, 400)
            return
        if length < 0 or length > 10 * 1024 * 1024:
            self._json({"ok": False, "err": "payload too large"}, 413)
            return
        body = self.rfile.read(length) if length else b"{}"
        if parsed.path == "/api/refresh":
            q = parse_qs(parsed.query)
            auto = (q.get("auto") or ["0"])[0] == "1"
            def _snap():
                try:
                    d = json.loads(DATA.read_text(encoding="utf-8"))
                    return ((d.get("market") or {}).get("updated"),
                            (d.get("hero") or {}).get("daily_pnl_date"),
                            (d.get("hero") or {}).get("fi_base"))
                except Exception:
                    return None
            before = _snap()
            with _DATA_LOCK:
                ok, err, skipped = run_refresh(auto=auto)
            if ok:
                after = _snap()
                upd = after[0] if after else None
                changed = bool(not skipped and before != after)
                self._json({"ok": True, "updated": upd, "skipped": skipped, "changed": changed})
            else:
                self._json({"ok": False, "err": err}, 500)
        elif parsed.path == "/api/wake":
            try:
                if callable(ON_WAKE):
                    ON_WAKE()
                self._json({"ok": True})
            except Exception as e:
                self._json({"ok": False, "err": str(e)[:300]}, 500)
        elif parsed.path == "/api/update/apply":
            try:
                out = updater.download_and_apply(ROOT, pid=os.getpid())
                def _quit_soon():
                    try:
                        if callable(ON_QUIT):
                            ON_QUIT()
                        else:
                            os._exit(0)
                    except Exception:
                        os._exit(0)
                threading.Timer(0.6, _quit_soon).start()
                self._json(out)
            except ValueError as e:
                self._json({"ok": False, "err": str(e)[:300]}, 400)
            except Exception as e:
                self._json({"ok": False, "err": str(e)[:300]}, 500)
        elif parsed.path == "/api/books/txn":
            if ledger is None:
                self._json({"ok": False, "err": "记账模块未加载"}, 500)
                return
            try:
                req = json.loads(body.decode("utf-8"))
                out = ledger.update_txn(
                    req.get("month"),
                    req.get("id"),
                    cat=req.get("cat"),
                    note=req.get("note"),
                    remember=bool(req.get("remember")),
                    apply_same_merchant=bool(req.get("apply_same_merchant")),
                )
                if out.get("ok"):
                    sync_cashflow_actual()
                self._json(out)
            except ValueError as e:
                self._json({"ok": False, "err": str(e)[:300]}, 400)
            except Exception as e:
                self._json({"ok": False, "err": str(e)[:300]}, 500)
        elif parsed.path == "/api/books/manual":
            if ledger is None:
                self._json({"ok": False, "err": "记账模块未加载"}, 500)
                return
            try:
                req = json.loads(body.decode("utf-8"))
                out = ledger.add_manual_txn(
                    req.get("date"),
                    req.get("type"),
                    req.get("cat"),
                    req.get("amount"),
                    req.get("merchant"),
                    desc=req.get("desc", ""),
                    note=req.get("note", ""),
                    pay=req.get("pay", "手动记账"),
                )
                if out.get("ok"):
                    sync_cashflow_actual()
                self._json(out)
            except ValueError as e:
                self._json({"ok": False, "err": str(e)[:300]}, 400)
            except Exception as e:
                self._json({"ok": False, "err": str(e)[:300]}, 500)
        elif parsed.path == "/api/books/bulk":
            if ledger is None:
                self._json({"ok": False, "err": "记账模块未加载"}, 500)
                return
            try:
                req = json.loads(body.decode("utf-8"))
                out = ledger.bulk_update_txns(
                    req.get("items") or [],
                    cat=req.get("cat"),
                    note=req.get("note"),
                )
                if out.get("ok"):
                    sync_cashflow_actual()
                self._json(out)
            except ValueError as e:
                self._json({"ok": False, "err": str(e)[:300]}, 400)
            except Exception as e:
                self._json({"ok": False, "err": str(e)[:300]}, 500)
        elif parsed.path == "/api/books/delete_manual":
            if ledger is None:
                self._json({"ok": False, "err": "记账模块未加载"}, 500)
                return
            try:
                req = json.loads(body.decode("utf-8"))
                out = ledger.delete_manual_txn(req.get("month"), req.get("id"))
                if out.get("ok"):
                    sync_cashflow_actual()
                self._json(out)
            except ValueError as e:
                self._json({"ok": False, "err": str(e)[:300]}, 400)
            except Exception as e:
                self._json({"ok": False, "err": str(e)[:300]}, 500)
        elif parsed.path == "/api/books/unlink_dup":
            if ledger is None:
                self._json({"ok": False, "err": "记账模块未加载"}, 500)
                return
            try:
                req = json.loads(body.decode("utf-8"))
                out = ledger.unlink_dup(req.get("month"), req.get("id"))
                if out.get("ok"):
                    sync_cashflow_actual()
                self._json(out)
            except ValueError as e:
                self._json({"ok": False, "err": str(e)[:300]}, 400)
            except Exception as e:
                self._json({"ok": False, "err": str(e)[:300]}, 500)
        elif parsed.path == "/api/books/budgets":
            if ledger is None:
                self._json({"ok": False, "err": "记账模块未加载"}, 500)
                return
            try:
                req = json.loads(body.decode("utf-8"))
                self._json(ledger.save_budgets(req.get("budgets") or {}))
            except ValueError as e:
                self._json({"ok": False, "err": str(e)[:300]}, 400)
            except Exception as e:
                self._json({"ok": False, "err": str(e)[:300]}, 500)
        elif parsed.path == "/api/books/recurring_dismiss":
            if ledger is None:
                self._json({"ok": False, "err": "记账模块未加载"}, 500)
                return
            try:
                req = json.loads(body.decode("utf-8"))
                if req.get("restore"):
                    self._json(ledger.restore_recurring())
                else:
                    self._json(ledger.dismiss_recurring(req.get("key")))
            except ValueError as e:
                self._json({"ok": False, "err": str(e)[:300]}, 400)
            except Exception as e:
                self._json({"ok": False, "err": str(e)[:300]}, 500)
        elif parsed.path == "/api/setup":
            try:
                req = json.loads(body.decode("utf-8"))
                self._json(setup_init(req))
            except ValueError as e:
                self._json({"ok": False, "err": str(e)[:300]}, 400)
            except Exception as e:
                self._json({"ok": False, "err": str(e)[:300]}, 500)
        elif parsed.path == "/api/radars":
            try:
                req = json.loads(body.decode("utf-8"))
                self._json(save_radars(req))
            except ValueError as e:
                self._json({"ok": False, "err": str(e)[:300]}, 400)
            except Exception as e:
                self._json({"ok": False, "err": str(e)[:300]}, 500)
        elif parsed.path == "/api/calibrate":
            try:
                req = json.loads(body.decode("utf-8"))
                self._json(calibrate(req))
            except ValueError as e:
                self._json({"ok": False, "err": str(e)[:300]}, 400)
            except Exception as e:
                self._json({"ok": False, "err": str(e)[:300]}, 500)
        elif parsed.path == "/api/checklist":
            try:
                req = json.loads(body.decode("utf-8"))
                idx = int(req.get("index"))
                done = bool(req.get("done"))
                with _DATA_LOCK:
                    data = load_json_with_example(DATA)
                    items = data.get("checklist") or []
                    if idx < 0 or idx >= len(items):
                        raise ValueError("清单索引越界")
                    items[idx]["status"] = "done" if done else "pending"
                    atomic_write_json(DATA, data)
                self._json({"ok": True, "index": idx, "status": items[idx]["status"]})
            except Exception as e:
                self._json({"ok": False, "err": str(e)[:300]}, 500)
        else:
            self.send_error(404)

    def log_message(self, *args):
        pass


class _LocalServer(ThreadingHTTPServer):
    daemon_threads = True
    allow_reuse_address = True

    def server_bind(self):
        super(HTTPServer, self).server_bind()
        host, port = self.server_address[:2]
        self.server_name = host
        self.server_port = port


def create_server(port=PORT):
    """创建本地 HTTP 服务（未启动）。端口占用时抛 OSError。"""
    return _LocalServer(("127.0.0.1", port), Handler)


def main():
    url = f"http://127.0.0.1:{PORT}/"
    threading.Timer(1.2, lambda: webbrowser.open(url)).start()
    print(f"看板已启动：{url}")
    print("关闭此窗口即停止服务。")
    try:
        with create_server() as httpd:
            httpd.serve_forever()
    except KeyboardInterrupt:
        pass
    except OSError as e:
        print(f"启动失败（端口被占用？）：{e}")


if __name__ == "__main__":
    main()
