# -*- coding: utf-8 -*-
"""本地看板服务。启动后浏览器自动打开，页面内有刷新按钮。"""
import calendar
import importlib.util
import json
import math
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
    ver_js = json.dumps(updater.APP_VERSION)
    snippet = (
        f"<script>(function(){{const T={tok_js},F=window.fetch;window.__PRISVEST_VERSION__={ver_js};"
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
import routes_books  # noqa: E402
import routes_invest  # noqa: E402
import routes_mail  # noqa: E402
import updater  # noqa: E402
from contextlib import contextmanager  # noqa: E402
from safeio import (  # noqa: E402
    CURRENCIES,
    DEFAULT_PREFERENCES,
    QDII_RADAR_PRESETS,
    asset_category,
    atomic_write_json,
    compute_equity_pct,
    compute_lot_yesterday_pnl,
    convert_amount,
    currency_meta,
    currency_symbol,
    currency_unit,
    effective_fx_to_cny,
    estimate_asset_value,
    fetch_fx_rates,
    fx_rate,
    fx_rates_to_base,
    infer_ticker_currency,
    is_cn_fund_code,
    is_valid_asset_code,
    last_scheduled,
    normalize_asset_code,
    normalize_currency,
    normalize_fx_config,
    normalize_language,
    normalize_preferences,
    enabled_qdii_radars,
    fetch_bond_10y_latest,
    fetch_fund_info,
    fetch_fund_lsjz,
    fetch_qdii_radar,
    fetch_tencent_quotes,
    file_lock,
    format_signal_note,
    infer_fund_meta,
    infer_global_asset_index,
    load_json_with_example,
    parse_iso_date_prefix,
    recompute_fi_derived,
    revalue_data_for_fx,
    strict_currency,
    strict_language,
)


def _finance_root():
    env = os.environ.get("FINANCE_ROOT")
    if env:
        return Path(env)
    return Path(__file__).resolve().parent.parent


CODE_ROOT = Path(__file__).resolve().parent.parent


def _resource(name):
    # 优先用外部文件（改页面不用重新打包），没有则用打包内置副本或源码仓库目录
    external = ROOT / name
    if external.exists():
        return external
    if FROZEN:
        return Path(sys._MEIPASS) / name
    repo_file = CODE_ROOT / name
    if repo_file.exists():
        return repo_file
    return external


ROOT = _finance_root()
BASE = ROOT / "models"
DATA = ROOT / "data.json"
TPL = _resource("dashboard.template.html")
BOOKS = _resource("books.template.html")
WELCOME = _resource("welcome.template.html")
CFG = BASE / "config.json"
PORT = 8765
_DATA_LOCK = threading.RLock()
ON_WAKE = None
ON_QUIT = None


@contextmanager
def _data_write_lock(include_cfg=False):
    """同时获取进程内可重入锁与跨进程文件锁，保护 data.json（及可选 config.json）。"""
    with _DATA_LOCK:
        if include_cfg:
            with file_lock(DATA), file_lock(CFG):
                yield
        else:
            with file_lock(DATA):
                yield

sys.path.insert(0, str(CODE_ROOT / "记账"))
try:
    import ledger  # noqa: E402
except Exception:  # 记账模块缺失时投资页照常工作
    ledger = None
try:
    import mail_sync  # noqa: E402
except Exception:
    mail_sync = None


def _venv_python():
    local = os.environ.get("LOCALAPPDATA")
    if not local:
        return None
    p = Path(local) / "FinanceModel" / "venv" / "Scripts" / "python.exe"
    return p if p.exists() else None


_FAST_BOND_CACHE = {"ts": 0.0, "val": None}
_FAST_NAV_CACHE = {}  # {(data_path_str, fund_code): (ts_mono, rows)}
_FAST_QUOTE_CACHE = {}  # {(data_path_str, tuple_codes): (ts_mono, quotes)}
_FAST_CACHE_LOCK = threading.Lock()
_FAST_NAV_TTL = 60.0
_FAST_QUOTE_TTL = 3.0
_REFRESH_COOLDOWN = 2.0

_REFRESH_STATE_LOCK = threading.Lock()
_REFRESH_INFLIGHT = None  # {"event": threading.Event(), "result": None}
_REFRESH_LAST_OK = {"ts": 0.0, "data_path": "", "result": None}


def _last_scheduled(today_d, day):
    return last_scheduled(today_d, day)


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
                a = None
                if it.get("fund_code"):
                    a = next((x for x in assets if x.get("fund_code") == it.get("fund_code")), None)
                if not a and it.get("key"):
                    a = next((x for x in assets if x.get("key") == it.get("key")), None)
                if not a and it.get("name"):
                    a = next((x for x in assets if x.get("name") == it.get("name")), None)
                if a and a.get("last_dca_month") != plan_ym:
                    return None

    quote_codes = []
    for g in (mkt.get("groups") or []):
        if g.get("title") in ("A股", "海外"):
            quote_codes.extend(r["code"] for r in (g.get("rows") or []) if r.get("code"))
    quote_set = set(quote_codes)

    data_key = str(DATA)
    now_mono = time.monotonic()
    q_cache_key = (data_key, tuple(sorted(quote_codes)))
    cached_quotes = None
    nav_rows = {}
    funds_to_fetch = []
    with _FAST_CACHE_LOCK:
        need_bond = (_FAST_BOND_CACHE["val"] is None) or (now_mono - _FAST_BOND_CACHE["ts"] > 3600)
        q_ent = _FAST_QUOTE_CACHE.get(q_cache_key)
        if q_ent and (now_mono - q_ent[0]) < _FAST_QUOTE_TTL:
            cached_quotes = q_ent[1]
        for a in funds:
            aid = _asset_id(a)
            fcode = a["fund_code"]
            n_ent = _FAST_NAV_CACHE.get((data_key, fcode))
            if n_ent and (now_mono - n_ent[0]) < _FAST_NAV_TTL:
                nav_rows[aid] = n_ent[1]
            else:
                funds_to_fetch.append(a)

    quotes = cached_quotes
    if quotes is None or funds_to_fetch or need_bond:
        try:
            with ThreadPoolExecutor(max_workers=6) as ex:
                q_fut = ex.submit(fetch_tencent_quotes, quote_codes, 8) if quotes is None else None
                nav_futs = {_asset_id(a): (a["fund_code"], ex.submit(fetch_fund_lsjz, a["fund_code"], 5, 8)) for a in funds_to_fetch}
                b_fut = ex.submit(fetch_bond_10y_latest, 8) if need_bond else None
                if q_fut is not None:
                    quotes = q_fut.result()
                    if quotes and (not quote_codes or all(c in quotes for c in quote_codes)):
                        with _FAST_CACHE_LOCK:
                            _FAST_QUOTE_CACHE[q_cache_key] = (now_mono, quotes)
                for aid, (fcode, fut) in nav_futs.items():
                    try:
                        rows = fut.result()
                        if rows and len(rows) >= 2:
                            nav_rows[aid] = rows
                            with _FAST_CACHE_LOCK:
                                _FAST_NAV_CACHE[(data_key, fcode)] = (now_mono, rows)
                    except Exception:
                        # 单只基金净值接口限流/超时时优先复用缓存或沿用现有净值，不触发全量子进程雪崩
                        with _FAST_CACHE_LOCK:
                            old_ent = _FAST_NAV_CACHE.get((data_key, fcode))
                        if old_ent:
                            nav_rows[aid] = old_ent[1]
                if b_fut is not None:
                    try:
                        b_val = b_fut.result()
                        with _FAST_CACHE_LOCK:
                            _FAST_BOND_CACHE["val"] = b_val
                            _FAST_BOND_CACHE["ts"] = now_mono
                    except Exception:
                        pass
        except Exception:
            # 行情接口本身网络超时/限流时直接快速报错，避免误回退到 180s 重型子进程
            return False, "行情接口暂时繁忙或超时，请稍后再试", False

    if quote_codes and (not quotes or any(c not in quotes for c in quote_codes)):
        return None

    now_dt = datetime.now()
    for a in funds:
        rows = nav_rows.get(_asset_id(a)) or []
        if len(rows) < 2:
            if a.get("nav") is not None and a.get("nav_date"):
                continue
            return None
        d1 = rows[-1][0]
        idx = a.get("index")
        if d1 != a.get("nav_date") and idx and idx in quote_set and not (d1 == today_iso and now_dt.hour >= 15 and idx in quotes):
            return None

    with _data_write_lock():
        try:
            data = json.loads(DATA.read_text(encoding="utf-8"))
        except Exception:
            return None
        mkt = data.get("market") or {}
        assets = data.get("assets") or []
        hs_pe = None
        for g in (mkt.get("groups") or []):
            if g.get("title") in ("A股", "海外"):
                for r in (g.get("rows") or []):
                    q = quotes.get(r.get("code"))
                    if q:
                        r["close"] = round(q[0], 2)
                        r["chg"] = round(q[1], 2)
                    if r.get("code") == "sh000300" and r.get("pe"):
                        hs_pe = r.get("pe")
            elif g.get("title") == "利率" and _FAST_BOND_CACHE["val"] is not None:
                y = float(_FAST_BOND_CACHE["val"])
                for r in (g.get("rows") or []):
                    if r.get("name") == "10Y 国债":
                        r["value"] = round(y, 3)
                    elif r.get("name") == "股债性价比" and hs_pe:
                        r["value"] = round(100.0 / float(hs_pe) - y, 2)

        mkt["updated"] = now_dt.strftime("%Y-%m-%d %H:%M")
        mkt["stale"] = False
        mkt.pop("stale_sources", None)

        idx_px = {c: q[0] for c, q in quotes.items()}
        for g in (mkt.get("groups") or []):
            if g.get("title") == "债券":
                for r in (g.get("rows") or []):
                    if r.get("code") and r.get("close") is not None:
                        idx_px[r["code"]] = float(r["close"])

        cfg_fast = load_json_with_example(CFG, default={})
        base_cur_fast = normalize_preferences(cfg_fast)["currency"]
        pnl_rows = []
        for a in assets:
            if not a.get("fund_code"):
                a["est_value"] = a.get("value")
                continue
            if a.get("shares") is None:
                continue
            cur = normalize_currency(a.get("currency") or infer_ticker_currency(a.get("fund_code")))
            rows = nav_rows.get(_asset_id(a))
            if not rows or len(rows) < 2:
                # 净值接口临时限流时沿用现有净值，仅按最新指数行情重算盘中估算市值
                total_shares = float(a.get("shares") or 0)
                n1 = float(a.get("nav") or 0)
                ni, idx = a.get("nav_index"), a.get("index")
                if cur != base_cur_fast:
                    orig_pend = float(a["orig_pending"]) if a.get("orig_pending") is not None else convert_amount(float(a.get("pending") or 0), base_cur_fast, cur, cfg_fast)
                    if total_shares and n1 and ni and idx and idx in quotes and ni > 0:
                        est_native = round(total_shares * n1 * idx_px[idx] / ni + orig_pend, 2)
                        a["est_value"] = round(convert_amount(est_native, cur, base_cur_fast, cfg_fast), 2)
                    else:
                        a["est_value"] = a.get("value")
                else:
                    pend = float(a.get("pending") or 0)
                    if total_shares and n1 and ni and idx and idx in quotes and ni > 0:
                        a["est_value"] = round(total_shares * n1 * idx_px[idx] / ni + pend, 2)
                    else:
                        a["est_value"] = a.get("value")
                if a.get("nav_date") and a.get("yesterday_pnl") is not None:
                    pnl_rows.append((a["name"], a["nav_date"], float(a["yesterday_pnl"])))
                continue
            (d0, n0), (d1, n1) = rows[-2], rows[-1]
            total_shares = float(a.get("shares") or 0)
            pnl_native = compute_lot_yesterday_pnl(a, n1, n0, d0)
            if d1 != a.get("nav_date") and d1 == today_iso and a.get("index") in idx_px:
                a["nav_index"] = idx_px[a["index"]]
            a["nav"] = n1
            a["nav_date"] = d1
            if cur != base_cur_fast:
                orig_pend = float(a["orig_pending"]) if a.get("orig_pending") is not None else convert_amount(float(a.get("pending") or 0), base_cur_fast, cur, cfg_fast)
                orig_val = round(total_shares * n1 + orig_pend, 2)
                a["currency"] = cur
                a["orig_value"] = orig_val
                a["value"] = round(convert_amount(orig_val, cur, base_cur_fast, cfg_fast), 2)
                est_native = estimate_asset_value({**a, "pending": orig_pend, "value": orig_val}, idx_px)
                a["est_value"] = round(convert_amount(float(est_native or orig_val), cur, base_cur_fast, cfg_fast), 2)
                pnl = convert_amount(pnl_native, cur, base_cur_fast, cfg_fast)
                a["yesterday_pnl"] = round(pnl, 2)
            else:
                pnl = pnl_native
                a["yesterday_pnl"] = round(pnl, 2)
                pend = float(a.get("pending") or 0)
                a["value"] = round(total_shares * n1 + pend, 2)
                a["est_value"] = estimate_asset_value(a, idx_px)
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


def _run_refresh_impl(auto=False):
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
        script = CODE_ROOT / "models" / "update_market.py"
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


def run_refresh(auto=False):
    """手动/自动刷新：并发请求合并复用（singleflight）+ 短时防连点冷却，同日优先直连，跨天/待办走全量更新。"""
    global _REFRESH_INFLIGHT
    data_key = str(DATA)
    now_mono = time.monotonic()
    with _REFRESH_STATE_LOCK:
        inflight = _REFRESH_INFLIGHT
        if inflight is None:
            if (
                _REFRESH_LAST_OK["result"] is not None
                and _REFRESH_LAST_OK["data_path"] == data_key
                and (now_mono - _REFRESH_LAST_OK["ts"]) < _REFRESH_COOLDOWN
            ):
                return _REFRESH_LAST_OK["result"]
            inflight = {"event": threading.Event(), "result": None}
            _REFRESH_INFLIGHT = inflight
            is_leader = True
        else:
            is_leader = False

    if not is_leader:
        inflight["event"].wait(timeout=185)
        return inflight["result"] or (False, "等待行情刷新超时", False)

    res = (False, "行情刷新异常中断", False)
    try:
        res = _run_refresh_impl(auto=auto)
        return res
    finally:
        with _REFRESH_STATE_LOCK:
            inflight["result"] = res
            if res and res[0]:
                _REFRESH_LAST_OK["ts"] = time.monotonic()
                _REFRESH_LAST_OK["data_path"] = data_key
                _REFRESH_LAST_OK["result"] = res
            _REFRESH_INFLIGHT = None
            inflight["event"].set()


def _refresh_reconcile_alert(data, dismiss_latest=False):
    """按最新定投计划重算对账告警，并尊重已核对月份。"""
    if ledger is None or not hasattr(ledger, "investment_reconcile"):
        return
    if dismiss_latest and hasattr(ledger, "all_months"):
        try:
            ms = ledger.all_months()
            if ms:
                prev = str(data.get("reconcile_dismissed_month") or "")
                data["reconcile_dismissed_month"] = max(prev, str(ms[-1]))
        except Exception:
            pass
    try:
        rec = ledger.investment_reconcile(data.get("dca"))
    except Exception:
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


def dismiss_reconcile(req=None):
    """将指定账单月标记为已核对，当月及更早月份不再弹对账提示。"""
    req = req if isinstance(req, dict) else {}
    raw_m = str(req.get("month") or "").strip()
    with _data_write_lock():
        data = json.loads(DATA.read_text(encoding="utf-8")) if DATA.exists() else {}
        month = raw_m or str((data.get("reconcile_alert") or {}).get("month") or "").strip()
        if not month and ledger is not None and hasattr(ledger, "all_months"):
            ms = ledger.all_months()
            month = str(ms[-1]) if ms else ""
        if not re.fullmatch(r"\d{4}-\d{2}", month):
            raise ValueError("月份格式无效（需 YYYY-MM）")
        prev = str(data.get("reconcile_dismissed_month") or "")
        data["reconcile_dismissed_month"] = max(prev, month)
        _refresh_reconcile_alert(data)
        atomic_write_json(DATA, data)
    return {"ok": True, "dismissed_month": data["reconcile_dismissed_month"]}


def sync_cashflow_actual():
    """把记账近 12 个月实际收支同步写入 data.json（纯标准库，不依赖 pandas）。"""
    if ledger is None or not DATA.exists():
        return
    try:
        cf = ledger.dashboard_cashflow(12)
    except Exception:
        return
    with _data_write_lock():
        data = json.loads(DATA.read_text(encoding="utf-8"))
        if cf is None:
            data.pop("cashflow_actual", None)
        else:
            data["cashflow_actual"] = cf
        _refresh_reconcile_alert(data)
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
        if isinstance(raw, bool):
            raise ValueError(f"字段 {key} 必须为数字")
        try:
            val = float(default if raw in (None, "") else raw)
        except (TypeError, ValueError):
            raise ValueError(f"字段 {key} 必须为数字")
        if not math.isfinite(val):
            raise ValueError(f"字段 {key} 必须为有限数字")
        if val < lo or val > hi:
            raise ValueError(f"字段 {key} 超出范围 ({lo}..{hi})")
        return val

    start_age = int(round(_num(req.get("start_age"), "start_age", 25, 18, 80)))
    has_inc = req.get("annual_income") not in (None, "")
    has_spend = req.get("annual_spend") not in (None, "")
    has_med = req.get("medical_annual") not in (None, "")
    has_cash = "cash" in req
    cash_param = round(_num(req.get("cash"), "cash", 0.0), 2) if has_cash else None
    has_eq = req.get("equity_ratio") not in (None, "")
    equity_ratio_param = round(_num(req.get("equity_ratio"), "equity_ratio", 60, 0, 100) / 100.0, 4) if has_eq else None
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
        "lots", "pending", "orig_pending", "pending_orders", "pending_order_date",
        "pending_until", "confirm_note", "fee_rate", "settlement_days",
        "last_dca_month", "index", "nav", "nav_date", "nav_index",
    )
    if isinstance(raw_assets, list) and raw_assets:
        raw_assets = req.get("assets")
        if not isinstance(raw_assets, list):
            raise ValueError("资产列表格式无效")
        prefetched_names = {}
        missing_codes = []
        for row in raw_assets:
            if not isinstance(row, dict):
                continue
            rname = str(row.get("name") or "").strip()
            rc = normalize_asset_code(row.get("fund_code"))
            if not rname and is_valid_asset_code(rc) and rc not in prefetched_names and rc not in missing_codes:
                missing_codes.append(rc)
        if missing_codes:
            def _lookup_name(c):
                try:
                    return c, fetch_fund_info(c, timeout=6)["name"]
                except Exception:
                    return c, f"标的 {c}"
            with ThreadPoolExecutor(max_workers=min(4, len(missing_codes))) as _ex_su:
                for c, nm in _ex_su.map(_lookup_name, missing_codes):
                    prefetched_names[c] = nm
        with _data_write_lock(include_cfg=True):
            data = load_json_with_example(DATA, default={})
            cfg_su = load_json_with_example(CFG, default={})
            base_cur_su = normalize_preferences(cfg_su)["currency"]
            old_assets = data.get("assets") or []
            old_by_code = {
                str(a.get("fund_code") or "").strip(): a
                for a in old_assets
                if str(a.get("fund_code") or "").strip()
            }
            key_counts = {}
            for a in old_assets:
                ak = str(a.get("key") or "")
                if ak:
                    key_counts[ak] = key_counts.get(ak, 0) + 1
            old_by_key = {
                str(a.get("key") or ""): a
                for a in old_assets
                if a.get("key") and key_counts.get(str(a.get("key") or "")) == 1
            }
            old_dca = data.get("dca") or {}
            old_dca_day = int(old_dca.get("day", 1) or 1)
            old_dca_codes = {it.get("fund_code") for it in (old_dca.get("items") or []) if it.get("fund_code")}
            old_dca_keys = {it.get("key") for it in (old_dca.get("items") or []) if it.get("key")}
            next_day_s = (date.today() + timedelta(days=1)).isoformat()
            cur_plan_ym = _last_scheduled(date.today(), old_dca_day).strftime("%Y-%m")
            seen_keys = set()
            for i, row in enumerate(raw_assets):
                name = str(row.get("name") or "").strip()
                code_pre = normalize_asset_code(row.get("fund_code"))
                if not name and is_valid_asset_code(code_pre):
                    name = prefetched_names.get(code_pre) or f"标的 {code_pre}"
                if not name:
                    continue
                if name in seen_names:
                    raise ValueError(f"资产名称重复：{name}")
                seen_names.add(name)
                cat = str(row.get("category") or "other").strip().lower()
                if cat not in ("equity", "bond", "cash", "gold", "other"):
                    cat = "other"
                val = round(_num(row.get("value"), f"{name}.value", 0.0), 2)
                mdca = round(_num(row.get("monthly_dca"), f"{name}.monthly_dca", 0.0), 2)
                code = code_pre
                if code:
                    if not is_valid_asset_code(code):
                        raise ValueError(f"代码格式无效：{code}（需为 6 位基金代码或股票/ETF 代码）")
                    if code in seen_codes:
                        raise ValueError(f"代码重复：{code}")
                    seen_codes.add(code)
                raw_key = re.sub(r"[^a-zA-Z0-9_-]", "", str(row.get("key") or ""))
                if not raw_key or raw_key in seen_keys or (code and raw_key in ("equity", "bond", "gold", "other")):
                    base_k = f"fund_{re.sub(r'[^A-Za-z0-9_]', '_', code)}" if code else (raw_key or f"asset_{i + 1}")
                    key = base_k
                    n_dup = 2
                    while key in seen_keys:
                        key = f"{base_k}_{n_dup}"
                        n_dup += 1
                else:
                    key = raw_key
                seen_keys.add(key)
                if cat == "cash":
                    slot = 8
                else:
                    slot = slot_order[invest_slot_idx % len(slot_order)]
                    invest_slot_idx += 1
                if code:
                    old = old_by_code.get(code)
                    if not old:
                        cand = old_by_key.get(raw_key)
                        if cand and not cand.get("fund_code"):
                            old = cand
                else:
                    old = old_by_key.get(raw_key)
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
                    old_cur = normalize_currency(old.get("currency") or base_cur_su)
                    row_cur_chk = normalize_currency(row.get("currency") or old_cur)
                    same_cur = (old_cur == row_cur_chk)
                    same_val = abs(float(old.get("orig_value") if old.get("orig_value") is not None else (old.get("value") or 0)) - val) < 0.005
                    same_code = (old.get("fund_code") or "") == code
                    if not same_code:
                        item.pop("index", None)
                        item.pop("fee_rate", None)
                    if same_val and same_code and same_cur and old.get("shares") is not None:
                        item["shares"] = old["shares"]
                    else:
                        item.pop("nav_index", None)
                        item.pop("nav", None)
                        item.pop("nav_date", None)
                        item.pop("lots", None)
                if cat != "cash" and not item.get("index"):
                    inferred_idx = infer_fund_meta(name).get("index") if (not code or is_cn_fund_code(code)) else infer_global_asset_index(code, name)
                    if inferred_idx:
                        item["index"] = inferred_idx
                raw_rc = row.get("currency")
                if raw_rc not in (None, ""):
                    row_cur = strict_currency(raw_rc)
                    if not row_cur:
                        raise ValueError(f"不支持的币种代码：{raw_rc}")
                else:
                    row_cur = normalize_currency((old.get("currency") if old else None) or base_cur_su)
                if old:
                    old_cur_conv = normalize_currency(old.get("currency") or base_cur_su)
                    if old_cur_conv != row_cur:
                        if row_cur == base_cur_su:
                            item.pop("orig_pending", None)
                            if item.get("pending_orders"):
                                item["pending_orders"] = [
                                    {k: v for k, v in o.items() if k != "orig_amount"}
                                    for o in item["pending_orders"] if isinstance(o, dict)
                                ]
                        else:
                            if item.get("orig_pending") is not None:
                                item["orig_pending"] = round(convert_amount(float(item["orig_pending"]), old_cur_conv, row_cur, cfg_su), 2)
                            elif float(item.get("pending") or 0) > 0:
                                item["orig_pending"] = round(convert_amount(float(item["pending"]), base_cur_su, row_cur, cfg_su), 2)
                            if item.get("pending_orders"):
                                conv_orders = []
                                for o in item["pending_orders"]:
                                    if not isinstance(o, dict):
                                        continue
                                    no = dict(o)
                                    if no.get("orig_amount") is not None:
                                        no["orig_amount"] = round(convert_amount(float(no["orig_amount"]), old_cur_conv, row_cur, cfg_su), 2)
                                    else:
                                        no["orig_amount"] = round(convert_amount(float(no.get("amount") or 0), base_cur_su, row_cur, cfg_su), 2)
                                    conv_orders.append(no)
                                item["pending_orders"] = conv_orders
                val_native = val
                item_val = round(convert_amount(val_native, row_cur, base_cur_su, cfg_su), 2) if row_cur != base_cur_su else val_native
                item["value"] = item_val
                item["est_value"] = item_val
                if row_cur != base_cur_su:
                    item["currency"] = row_cur
                    item["orig_value"] = val_native
                else:
                    item.pop("orig_value", None)
                    item.pop("orig_cost", None)
                    item.pop("orig_pending", None)
                    if row_cur != "CNY":
                        item["currency"] = row_cur
                if cat != "cash":
                    raw_cost = row.get("cost")
                    if raw_cost not in (None, ""):
                        cost_native = round(_num(raw_cost, f"{name}.cost", 0.0), 2)
                    elif old and (old.get("orig_cost") is not None or old.get("cost") is not None):
                        old_cur_c = normalize_currency(old.get("currency") or base_cur_su)
                        if old_cur_c == row_cur:
                            cost_native = round(float(old["orig_cost"] if old.get("orig_cost") is not None else old["cost"]), 2)
                        elif old.get("orig_cost") is not None:
                            cost_native = round(convert_amount(float(old["orig_cost"]), old_cur_c, row_cur, cfg_su), 2)
                        else:
                            cost_native = round(convert_amount(float(old["cost"]), base_cur_su, row_cur, cfg_su), 2)
                    else:
                        cost_native = val_native
                    if row_cur != base_cur_su:
                        cost_v = round(convert_amount(cost_native, row_cur, base_cur_su, cfg_su), 2)
                        item["orig_cost"] = cost_native
                    else:
                        cost_v = cost_native
                    item["cost"] = cost_v
                    item["hold_pnl"] = round(item_val - cost_v, 2)
                    raw_fee = row.get("fee_rate")
                    if raw_fee not in (None, ""):
                        fr = _num(raw_fee, f"{name}.fee_rate", 0.0)
                        if not (0.0 <= fr < 0.1):
                            raise ValueError("申购费率超出合理范围 (0..10%)")
                        item["fee_rate"] = round(fr, 6)
                else:
                    item["hold_pnl"] = None
                new_assets.append(item)
                if mdca > 0:
                    if not item.get("last_dca_month") and code not in old_dca_codes and key not in old_dca_keys:
                        item["last_dca_month"] = cur_plan_ym
                    mdca_base = round(convert_amount(mdca, row_cur, base_cur_su, cfg_su), 2) if row_cur != base_cur_su else mdca
                    dca_item = {"key": key, "name": name, "amount": mdca_base}
                    if row_cur != base_cur_su:
                        dca_item["currency"] = row_cur
                        dca_item["orig_amount"] = round(mdca, 2)
                    if code:
                        dca_item["fund_code"] = code
                    if item.get("fee_rate") is not None:
                        dca_item["fee_rate"] = item["fee_rate"]
                    dca_items.append(dca_item)
                    if cat == "equity":
                        eq_monthly += mdca_base
                    elif cat == "bond":
                        bond_monthly += mdca_base
            if has_cash and not any(a.get("category") == "cash" for a in new_assets):
                old_cash = next((a for a in (data.get("assets") or []) if _asset_category(a) == "cash"), None)
                new_assets.append({
                    "name": (old_cash or {}).get("name") or "现金/货币基金",
                    "key": (old_cash or {}).get("key") or "cash",
                    "category": "cash",
                    "slot": 8,
                    "value": cash_param,
                    "hold_pnl": None,
                    "est_value": cash_param,
                })
            if not new_assets:
                raise ValueError("请至少保留一项资产")

            cfg = load_json_with_example(CFG, default={})
            equity_ratio = equity_ratio_param if has_eq else float((cfg.get("targets") or {}).get("equity_ratio", 0.6))
            old_cf = data.get("cashflow") or {}
            old_fi = cfg.get("fi") or {}
            annual_income = round(_num(req.get("annual_income"), "annual_income", old_cf.get("income", old_fi.get("annual_income", 120000))), 2) if has_inc else float(old_cf.get("income", old_fi.get("annual_income", 120000)))
            annual_spend = round(_num(req.get("annual_spend"), "annual_spend", old_cf.get("spend", old_fi.get("base_spend", 60000)), 1.0), 2) if has_spend else float(old_cf.get("spend", old_fi.get("base_spend", 60000)))
            medical_annual = round(_num(req.get("medical_annual"), "medical_annual", old_fi.get("medical_annual", 0.0)), 2) if has_med else float(old_fi.get("medical_annual", 0.0))
            cfg.setdefault("targets", {})["equity_ratio"] = equity_ratio
            cfg.setdefault("monthly", {})["base_equity"] = round(eq_monthly, 2)
            cfg["monthly"]["bond"] = round(bond_monthly, 2)
            cfg.setdefault("fi", {})["annual_income"] = annual_income
            cfg["fi"]["base_spend"] = annual_spend
            cfg["fi"]["medical_annual"] = medical_annual
            atomic_write_json(CFG, cfg)

            was_demo = (data.get("meta") or {}).get("version") == "演示数据"
            data["meta"] = {"as_of": today_s, "version": "本地配置"}
            data["assets"] = new_assets
            if was_demo:
                data["history"] = []
            if was_demo or not any(a.get("yesterday_pnl") is not None for a in new_assets if a.get("fund_code")):
                _hero = data.setdefault("hero", {})
                for _k in ("daily_pnl", "daily_pnl_date", "daily_pnl_pending"):
                    _hero.pop(_k, None)
            if has_inc or has_spend or not old_cf:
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
            dca = dict(old_dca or {"day": 1})
            if was_demo:
                dca.pop("note", None)
                dca["start"] = next_day_s
            elif dca_items and not dca.get("start") and not (old_dca.get("items") or []):
                dca["start"] = next_day_s
            dca["items"] = dca_items
            data["dca"] = dca
            data.setdefault("signal", {})["target_pct"] = int(round(equity_ratio * 100))
            _refresh_reconcile_alert(data, dismiss_latest=True)
            _recompute_hero(data, cfg)
            recompute_fi_derived(data, cfg)
            atomic_write_json(DATA, data)
    else:
        raise ValueError("请至少添加一项资产")
    return {"ok": True, "as_of": today_s, "assets": len(new_assets)}


def _recompute_hero(data, cfg=None):
    """按 assets / debt 重算派生字段。"""
    hero = data.setdefault("hero", {})
    hero.pop("gjj", None)
    assets = data.get("assets") or []
    for a in assets:
        if a.get("fund_code"):
            cost = a.get("cost")
            a["hold_pnl"] = None if (cost is None or _asset_category(a) == "cash") else round(float(a["value"]) - float(cost), 2)
    total = sum(float(a.get("value") or 0) for a in assets)
    hero["net_worth"] = round(total - float(hero.get("debt") or 0))
    invest = sum(float(a.get("value") or 0) for a in assets if _asset_category(a) != "cash")
    hero["fi_base"] = round(invest)
    hero["pending_total"] = round(sum(float(a.get("pending") or 0) for a in assets), 2)
    if "projection" in data:
        data["projection"]["balance"] = hero["fi_base"]
    cfg_use = cfg
    if cfg_use is None and CFG.exists():
        try:
            cfg_use = json.loads(CFG.read_text(encoding="utf-8"))
        except Exception:
            cfg_use = None
    if cfg_use is not None:
        try:
            recompute_fi_derived(data, cfg_use)
        except Exception:
            pass

    eq_pct = compute_equity_pct(assets, cfg_use)
    sig = data.setdefault("signal", {})
    sig["equity_pct"] = eq_pct
    if eq_pct is None:
        sig["note"] = ""
    else:
        format_signal_note(sig)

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
            invest_alert = False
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
        "mail_pending": mail_sync.get_pending_count() if mail_sync is not None else 0,
        "data_status": data_status,
        "data_updated": data_updated,
    }


def calibrate(req):
    """本地校准/记一笔接口（balances / trade / reconcile）。"""
    mode = req.get("mode")
    # Pre-fetch network data outside _data_write_lock so slow upstream never stalls dashboard reads
    prefetched_info = None
    prefetched_rows = None
    if mode == "add_fund":
        pre_code = normalize_asset_code(req.get("fund_code"))
        if not is_valid_asset_code(pre_code):
            raise ValueError("代码格式无效（需为 6 位基金代码或股票/ETF 代码，如 VOO、2800.HK）")
        pre_name = str(req.get("name") or "").strip()
        pre_raw_cur = req.get("currency")
        if not pre_name or pre_raw_cur in (None, ""):
            try:
                prefetched_info = fetch_fund_info(pre_code, timeout=6)
            except Exception as e:
                if not pre_name:
                    raise ValueError(f"未查到标的 {pre_code} 名称，请手动填写") from e
        try:
            prefetched_rows = fetch_fund_lsjz(pre_code, page_size=5, timeout=8)
        except Exception as e:
            raise ValueError(f"无法查询标的 {pre_code} 行情: {e}") from e
    elif mode in ("reconcile", "trade") and (mode == "reconcile" or req.get("action") == "sell"):
        pre_code = normalize_asset_code(req.get("fund_code"))
        if pre_code:
            with _DATA_LOCK:
                snap = load_json_with_example(DATA, default={})
            hit = next((x for x in (snap.get("assets") or []) if normalize_asset_code(x.get("fund_code")) == pre_code), None)
            if hit and float(hit.get("nav") or 0) <= 0:
                try:
                    prefetched_rows = fetch_fund_lsjz(pre_code, page_size=5, timeout=6)
                except Exception as e:
                    raise ValueError("当前基金尚无净值，请先点击「刷新行情」后再操作") from e

    with _data_write_lock(include_cfg=(mode == "add_fund")):
        data = load_json_with_example(DATA)
        assets = data.get("assets")
        if not isinstance(assets, list):
            assets = []
        data["assets"] = assets
        hero = data.setdefault("hero", {})
        def _fnum(v, label="数值", default=0.0, required=False):
            if isinstance(v, bool):
                raise ValueError(f"{label}必须为数字")
            if v is None or str(v).strip() == "":
                if required:
                    raise ValueError(f"请填写{label}")
                return float(default)
            try:
                val = float(v)
            except (TypeError, ValueError):
                raise ValueError(f"{label}必须为数字")
            if not math.isfinite(val):
                raise ValueError(f"{label}必须为有限数字")
            return val
        _f0 = lambda v: _fnum(v, "金额", 0.0, False)

        def _ensure_nav(asset):
            nav_v = float(asset.get("nav") or 0)
            if nav_v > 0:
                return nav_v
            fcode = str(asset.get("fund_code") or "").strip()
            if not fcode:
                raise ValueError("当前基金尚无净值，请先点击「刷新行情」后再操作")
            rows = prefetched_rows
            if rows is None:
                try:
                    rows = fetch_fund_lsjz(fcode, page_size=5, timeout=6)
                except Exception as e:
                    raise ValueError("当前基金尚无净值，请先点击「刷新行情」后再操作") from e
            if not rows or float(rows[-1][1] or 0) <= 0:
                raise ValueError("当前基金尚无净值，请先点击「刷新行情」后再操作")
            nd, nv = rows[-1]
            asset["nav"] = float(nv)
            asset["nav_date"] = nd
            if asset.get("shares") is None:
                cfg_nav = load_json_with_example(CFG, default={})
                base_cur_nav = normalize_preferences(cfg_nav)["currency"]
                asset_cur_nav = normalize_currency(asset.get("currency") or infer_ticker_currency(fcode))
                if asset_cur_nav != base_cur_nav:
                    asset["currency"] = asset_cur_nav
                    orig_pend = float(asset["orig_pending"]) if asset.get("orig_pending") is not None else convert_amount(float(asset.get("pending") or 0), base_cur_nav, asset_cur_nav, cfg_nav)
                    if asset.get("orig_value") is not None:
                        confirmed = max(0.0, float(asset["orig_value"]) - orig_pend)
                    else:
                        confirmed = max(0.0, convert_amount(float(asset.get("value") or 0) - float(asset.get("pending") or 0), base_cur_nav, asset_cur_nav, cfg_nav))
                else:
                    confirmed = max(0.0, float(asset.get("value") or 0) - float(asset.get("pending") or 0))
                if confirmed > 0:
                    asset["shares"] = round(confirmed / asset["nav"], 4)
            return asset["nav"]

        if mode == "balances":
            cash_val = _f0(req.get("cash"))
            debt_val = _f0(req.get("debt"))
            if cash_val < 0 or debt_val < 0:
                raise ValueError("金额不能为负数")
            base_cur_bal = normalize_preferences(load_json_with_example(CFG, default={}))["currency"]
            cash_asset = next((a for a in assets if asset_category(a) == "cash"), None)
            if not cash_asset:
                slot = max((int(x.get("slot") or 0) for x in assets), default=0) + 1
                cash_asset = {
                    "name": "现金/货币基金",
                    "key": "cash",
                    "category": "cash",
                    "slot": slot,
                    "value": round(cash_val, 2),
                    "hold_pnl": None,
                    "est_value": round(cash_val, 2),
                }
                if base_cur_bal != "CNY":
                    cash_asset["currency"] = base_cur_bal
                assets.append(cash_asset)
            else:
                cash_asset["value"] = round(cash_val, 2)
                cash_asset["est_value"] = round(cash_val, 2)
                cash_asset.pop("orig_value", None)
                if base_cur_bal == "CNY":
                    cash_asset.pop("currency", None)
                else:
                    cash_asset["currency"] = base_cur_bal
            hero["debt"] = round(debt_val, 2)
            hero.pop("orig_debt", None)
            hero.pop("debt_currency", None)
            hero.pop("gjj", None)
        elif mode == "emergency":
            cash_val = _f0(req.get("cash"))
            if cash_val < 0:
                raise ValueError("应急金不能为负数")
            base_cur_em = normalize_preferences(load_json_with_example(CFG, default={}))["currency"]
            cash_asset = next((a for a in assets if asset_category(a) == "cash"), None)
            if not cash_asset:
                slot = max((int(x.get("slot") or 0) for x in assets), default=0) + 1
                cash_asset = {
                    "name": "现金/货币基金",
                    "key": "cash",
                    "category": "cash",
                    "slot": slot,
                    "value": round(cash_val, 2),
                    "hold_pnl": None,
                    "est_value": round(cash_val, 2),
                }
                if base_cur_em != "CNY":
                    cash_asset["currency"] = base_cur_em
                assets.append(cash_asset)
            else:
                cash_asset["value"] = round(cash_val, 2)
                cash_asset["est_value"] = round(cash_val, 2)
                cash_asset.pop("orig_value", None)
                if base_cur_em == "CNY":
                    cash_asset.pop("currency", None)
                else:
                    cash_asset["currency"] = base_cur_em
            hero.pop("emergency_months", None)
        elif mode == "debt":
            debt_val = _f0(req.get("debt"))
            if debt_val < 0:
                raise ValueError("负债不能为负数")
            hero["debt"] = round(debt_val, 2)
            hero.pop("orig_debt", None)
            hero.pop("debt_currency", None)
        elif mode == "trade":
            code = normalize_asset_code(req.get("fund_code"))
            action = req.get("action")
            amount = _fnum(req.get("amount"), "交易金额", required=True)
            if amount <= 0:
                raise ValueError("交易金额必须大于 0")
            a = next((x for x in assets if normalize_asset_code(x.get("fund_code")) == code), None)
            if not a:
                raise ValueError(f"未找到标的 {code}")
            cfg_tr = load_json_with_example(CFG, default={})
            base_cur_tr = normalize_preferences(cfg_tr)["currency"]
            asset_cur_tr = normalize_currency(a.get("currency") or infer_ticker_currency(code))
            is_fx_tr = asset_cur_tr != base_cur_tr
            amt_native = convert_amount(amount, base_cur_tr, asset_cur_tr, cfg_tr) if is_fx_tr else amount
            if action == "buy":
                order_d, until_d = _next_confirm_date(req.get("order_time"))
                orders = list(a.get("pending_orders") or [])
                if not orders and float(a.get("pending") or 0) > 0 and a.get("pending_until"):
                    seed_order = {
                        "amount": round(float(a["pending"]), 2),
                        "order_date": a.get("pending_order_date") or a["pending_until"],
                        "until": a["pending_until"],
                    }
                    if is_fx_tr:
                        seed_orig = float(a["orig_pending"]) if a.get("orig_pending") is not None else convert_amount(float(a["pending"]), base_cur_tr, asset_cur_tr, cfg_tr)
                        seed_order["orig_amount"] = round(seed_orig, 2)
                    orders.append(seed_order)
                merged = False
                for o in orders:
                    if o.get("order_date") == order_d and o.get("until") == until_d:
                        o["amount"] = round(float(o["amount"]) + amount, 2)
                        if is_fx_tr:
                            prev_orig = float(o["orig_amount"]) if o.get("orig_amount") is not None else convert_amount(float(o["amount"]) - amount, base_cur_tr, asset_cur_tr, cfg_tr)
                            o["orig_amount"] = round(prev_orig + amt_native, 2)
                        merged = True
                        break
                if not merged:
                    new_ord = {"amount": round(amount, 2), "order_date": order_d, "until": until_d}
                    if is_fx_tr:
                        new_ord["orig_amount"] = round(amt_native, 2)
                    orders.append(new_ord)
                orders.sort(key=lambda x: (x["until"], x["order_date"]))
                a["pending_orders"] = orders
                a["pending"] = round(sum(float(o["amount"]) for o in orders), 2)
                old_cost_base = float(a.get("cost") or 0)
                a["cost"] = round(old_cost_base + amount, 2)
                a["pending_order_date"] = orders[0]["order_date"]
                a["pending_until"] = orders[0]["until"]
                a["confirm_note"] = f"{order_d} 申购 {currency_symbol(base_cur_tr)}{amount:,.2f}，预计 {until_d} 起计收益"
                if is_fx_tr:
                    a["currency"] = asset_cur_tr
                    a["orig_pending"] = round(sum(
                        float(o["orig_amount"]) if o.get("orig_amount") is not None else convert_amount(float(o.get("amount") or 0), base_cur_tr, asset_cur_tr, cfg_tr)
                        for o in orders
                    ), 2)
                    base_orig_cost = float(a["orig_cost"]) if a.get("orig_cost") is not None else convert_amount(old_cost_base, base_cur_tr, asset_cur_tr, cfg_tr)
                    a["orig_cost"] = round(base_orig_cost + amt_native, 2)
                    if a.get("shares") is not None and float(a.get("nav") or 0) > 0:
                        a["orig_value"] = round(float(a["shares"]) * float(a["nav"]) + a["orig_pending"], 2)
                        a["value"] = round(convert_amount(a["orig_value"], asset_cur_tr, base_cur_tr, cfg_tr), 2)
                    else:
                        prev_orig_val = float(a["orig_value"]) if a.get("orig_value") is not None else convert_amount(float(a.get("value") or 0), base_cur_tr, asset_cur_tr, cfg_tr)
                        a["orig_value"] = round(prev_orig_val + amt_native, 2)
                        a["value"] = round(convert_amount(a["orig_value"], asset_cur_tr, base_cur_tr, cfg_tr), 2)
                elif a.get("shares") is not None and float(a.get("nav") or 0) > 0:
                    a["value"] = round(float(a["shares"]) * float(a["nav"]) + a["pending"], 2)
                else:
                    a["value"] = round(float(a.get("value") or 0) + amount, 2)
                a["est_value"] = a["value"]
            elif action == "sell":
                nav = _ensure_nav(a)
                if nav <= 0:
                    raise ValueError("当前净值无效，无法按份额扣减")
                old_shares = float(a.get("shares") or 0)
                pending = float(a.get("pending") or 0)
                orig_pend = float(a["orig_pending"]) if a.get("orig_pending") is not None else (convert_amount(pending, base_cur_tr, asset_cur_tr, cfg_tr) if is_fx_tr else pending)
                confirmed_val = old_shares * nav
                if amt_native > confirmed_val + 0.01:
                    raise ValueError("赎回金额不能超过已确认市值")
                sell_shares = min(old_shares, round(amt_native / nav, 4))
                new_shares = max(0.0, round(old_shares - sell_shares, 4))
                if old_shares > 0 and a.get("cost"):
                    confirmed_cost = max(0.0, float(a["cost"]) - pending)
                    a["cost"] = round(confirmed_cost * (new_shares / old_shares) + pending, 2)
                    if is_fx_tr and a.get("orig_cost") is not None:
                        conf_oc = max(0.0, float(a["orig_cost"]) - orig_pend)
                        a["orig_cost"] = round(conf_oc * (new_shares / old_shares) + orig_pend, 2)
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
                if is_fx_tr:
                    a["currency"] = asset_cur_tr
                    a["orig_value"] = round(new_shares * nav + orig_pend, 2)
                    a["value"] = round(convert_amount(a["orig_value"], asset_cur_tr, base_cur_tr, cfg_tr), 2)
                else:
                    a["value"] = round(new_shares * nav + pending, 2)
                a["est_value"] = a["value"]
            else:
                raise ValueError("无效交易类型")
        elif mode == "reconcile":
            code = normalize_asset_code(req.get("fund_code"))
            shares = _fnum(req.get("shares"), "份额", required=True)
            if shares < 0:
                raise ValueError("份额不能为负数")
            a = next((x for x in assets if normalize_asset_code(x.get("fund_code")) == code), None)
            if not a:
                raise ValueError(f"未找到标的 {code}")
            nav = _ensure_nav(a)
            a["shares"] = round(shares, 4)
            if a["shares"] <= 0:
                a.pop("lots", None)
            elif a.get("lots"):
                lot_sum = sum(float(l.get("shares") or 0) for l in a["lots"])
                if lot_sum > a["shares"] + 1e-6:
                    scale = a["shares"] / lot_sum if lot_sum > 0 else 0.0
                    trimmed = []
                    for l in a["lots"]:
                        ns = round(float(l.get("shares") or 0) * scale, 4)
                        if ns > 1e-6:
                            nl = dict(l)
                            nl["shares"] = ns
                            if nl.get("amount") is not None:
                                nl["amount"] = round(float(nl["amount"]) * scale, 2)
                            trimmed.append(nl)
                    if trimmed:
                        a["lots"] = trimmed
                    else:
                        a.pop("lots", None)
            cfg_rc = load_json_with_example(CFG, default={})
            base_cur_rc = normalize_preferences(cfg_rc)["currency"]
            asset_cur_rc = normalize_currency(a.get("currency") or infer_ticker_currency(code))
            if req.get("cost") is not None and str(req.get("cost")).strip() != "":
                cost_v = _fnum(req.get("cost"), "持仓成本", required=True)
                if cost_v < 0:
                    raise ValueError("持仓成本不能为负数")
                a["cost"] = round(cost_v, 2)
                if asset_cur_rc != base_cur_rc:
                    a["orig_cost"] = round(convert_amount(cost_v, base_cur_rc, asset_cur_rc, cfg_rc), 2)
            if asset_cur_rc != base_cur_rc:
                a["currency"] = asset_cur_rc
                orig_pend = float(a["orig_pending"]) if a.get("orig_pending") is not None else convert_amount(float(a.get("pending") or 0), base_cur_rc, asset_cur_rc, cfg_rc)
                a["orig_value"] = round(a["shares"] * nav + orig_pend, 2)
                a["value"] = round(convert_amount(a["orig_value"], asset_cur_rc, base_cur_rc, cfg_rc), 2)
            else:
                a["value"] = round(a["shares"] * nav + float(a.get("pending") or 0), 2)
            a["est_value"] = a["value"]
            a.pop("dca_check_note", None)
        elif mode == "add_fund":
            code = normalize_asset_code(req.get("fund_code"))
            name = str(req.get("name") or "").strip()
            key = str(req.get("key") or "").strip()
            if not is_valid_asset_code(code):
                raise ValueError("代码格式无效（需为 6 位基金代码或股票/ETF 代码，如 VOO、2800.HK）")
            fetched_info = prefetched_info
            raw_cur_req = req.get("currency")
            if not name and fetched_info:
                name = fetched_info["name"]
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
            if any(normalize_asset_code(x.get("fund_code")) == code for x in assets if x.get("fund_code")):
                raise ValueError(f"代码 {code} 已存在")
            if any(x.get("name") == name for x in assets):
                raise ValueError(f"名称 {name} 已存在")

            shares = _fnum(req.get("shares"), "当前份额", 0.0)
            cost = _fnum(req.get("cost"), "累计成本", 0.0)
            pending = _fnum(req.get("pending"), "在途金额", 0.0)
            dca_amount = _fnum(req.get("dca_amount"), "月定投金额", 0.0)
            fee_rate = _fnum(req.get("fee_rate"), "申购费率", 0.0012 if is_cn_fund_code(code) else 0.0)
            if shares < 0 or cost < 0 or pending < 0 or dca_amount < 0:
                raise ValueError("份额、成本、在途或定投金额不能为负数")
            if not (0 <= fee_rate < 0.1):
                raise ValueError("申购费率范围应为 0% ~ 10%")

            rows = prefetched_rows
            if not rows:
                raise ValueError(f"未查到标的 {code} 净值/收盘价，请确认代码")
            d1, n1 = rows[-1]
            d0, n0 = rows[-2] if len(rows) >= 2 else (d1, n1)

            raw_idx = req.get("index")
            if raw_idx in ("none", ""):
                idx = None
            elif raw_idx is None:
                idx = infer_fund_meta(name).get("index") if is_cn_fund_code(code) else infer_global_asset_index(code, name)
                if is_cn_fund_code(code) and not idx:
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
            cfg_cur = load_json_with_example(CFG, default={})
            base_cur = normalize_preferences(cfg_cur)["currency"]
            if raw_cur_req not in (None, ""):
                fund_cur = strict_currency(raw_cur_req)
                if not fund_cur:
                    raise ValueError(f"不支持的币种代码：{raw_cur_req}")
            else:
                fund_cur = normalize_currency((fetched_info or {}).get("currency") or infer_ticker_currency(code))
            val_native = round(shares * n1 + pending, 2)
            cost_native = round(cost if not (pending > 0 and cost == 0) else pending, 2)
            pend_native = round(pending, 2)
            yest_native = round(shares * (n1 - n0), 2)
            if fund_cur != base_cur:
                val = round(convert_amount(val_native, fund_cur, base_cur, cfg_cur), 2)
                cost_base = round(convert_amount(cost_native, fund_cur, base_cur, cfg_cur), 2)
                pend_base = round(convert_amount(pend_native, fund_cur, base_cur, cfg_cur), 2)
                yest_base = round(convert_amount(yest_native, fund_cur, base_cur, cfg_cur), 2)
            else:
                val, cost_base, pend_base, yest_base = val_native, cost_native, pend_native, yest_native
            existing_keys = {str(x.get("key") or "") for x in assets}
            asset_key = f"fund_{re.sub(r'[^A-Za-z0-9_]', '_', code)}"
            if asset_key in existing_keys:
                n_dup = 2
                while f"{asset_key}_{n_dup}" in existing_keys:
                    n_dup += 1
                asset_key = f"{asset_key}_{n_dup}"
            new_asset = {
                "name": name,
                "key": asset_key,
                "category": cat,
                "fund_code": code,
                "slot": slot,
                "shares": round(shares, 4),
                "nav": n1,
                "nav_date": d1,
                "cost": cost_base,
                "pending": pend_base,
                "value": val,
                "est_value": val,
                "fee_rate": round(fee_rate, 6),
                "yesterday_pnl": yest_base,
            }
            if fund_cur != base_cur:
                new_asset["currency"] = fund_cur
                new_asset["orig_value"] = val_native
                new_asset["orig_cost"] = cost_native
                if pend_native > 0:
                    new_asset["orig_pending"] = pend_native
            elif fund_cur != "CNY":
                new_asset["currency"] = fund_cur
            if idx:
                new_asset["index"] = idx
            if nav_idx is not None:
                new_asset["nav_index"] = nav_idx
            if key == "overseas" or (is_cn_fund_code(code) and ((fetched_info or {}).get("key") == "overseas" or infer_fund_meta(name).get("key") == "overseas")):
                new_asset["settlement_days"] = 2
            if pending > 0:
                order_d, until_d = _next_confirm_date()
                p_order = {"amount": pend_base, "order_date": order_d, "until": until_d}
                if fund_cur != base_cur:
                    p_order["orig_amount"] = pend_native
                new_asset["pending_orders"] = [p_order]
                new_asset["pending_order_date"] = order_d
                new_asset["pending_until"] = until_d
                new_asset["confirm_note"] = f"{order_d} 申购 {currency_symbol(fund_cur)}{pending:,.2f}，预计 {until_d} 起计收益"

            cash_idx = next((i for i, x in enumerate(assets) if asset_category(x) == "cash"), len(assets))
            assets.insert(cash_idx, new_asset)

            if (data.get("meta") or {}).get("version") == "演示数据":
                data["meta"] = {"as_of": date.today().isoformat(), "version": "本地配置"}
            if dca_amount > 0:
                dca_native = round(dca_amount, 2)
                dca_base = round(convert_amount(dca_native, fund_cur, base_cur, cfg_cur), 2) if fund_cur != base_cur else dca_native
                dca = data.setdefault("dca", {"day": 1, "items": []})
                dca_day = int(dca.get("day", 1) or 1)
                if not dca.get("start") and not (dca.get("items") or []):
                    dca["start"] = (date.today() + timedelta(days=1)).isoformat()
                new_asset["last_dca_month"] = _last_scheduled(date.today(), dca_day).strftime("%Y-%m")
                dca_item = {
                    "key": asset_key,
                    "name": name,
                    "amount": dca_base,
                    "fund_code": code,
                    "fee_rate": round(fee_rate, 6),
                }
                if fund_cur != base_cur:
                    dca_item["currency"] = fund_cur
                    dca_item["orig_amount"] = dca_native
                dca.setdefault("items", []).append(dca_item)
                if cat in ("equity", "bond"):
                    cfg = load_json_with_example(CFG, default={})
                    m_cfg = cfg.setdefault("monthly", {})
                    if cat == "bond":
                        m_cfg["bond"] = round(float(m_cfg.get("bond", 0)) + dca_base, 2)
                    elif cat == "equity":
                        m_cfg["base_equity"] = round(float(m_cfg.get("base_equity", 0)) + dca_base, 2)
                    atomic_write_json(CFG, cfg)
        else:
            raise ValueError("无效校准模式")
        if mode == "reconcile":
            _refresh_reconcile_alert(data, dismiss_latest=True)
        elif mode == "add_fund":
            _refresh_reconcile_alert(data, dismiss_latest=False)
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
    raw_min = req.get("min_daily")
    raw_prem = req.get("max_premium_pct")
    if isinstance(raw_min, bool) or isinstance(raw_prem, bool):
        raise ValueError("阈值必须为数字")
    try:
        min_daily = float(300 if raw_min in (None, "") else raw_min)
        max_prem = float(1.0 if raw_prem in (None, "") else raw_prem)
    except (TypeError, ValueError):
        raise ValueError("阈值必须为数字")
    if not (math.isfinite(min_daily) and math.isfinite(max_prem)):
        raise ValueError("阈值必须为有限数字")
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

    with _data_write_lock(include_cfg=True):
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


def _revalue_assets_for_fx(data, cfg, old_base=None):
    return revalue_data_for_fx(data, cfg, old_base=old_base)


def get_fx_state():
    cfg = load_json_with_example(CFG, default={})
    base_cur = normalize_preferences(cfg)["currency"]
    return {
        "ok": True,
        "currency": base_cur,
        "currency_info": currency_meta(base_cur),
        "currencies": list(CURRENCIES.values()),
        "fx": normalize_fx_config(cfg),
        "rates_to_base": fx_rates_to_base(base_cur, cfg),
    }


def refresh_fx():
    fetched = fetch_fx_rates(timeout=6)
    with _data_write_lock(include_cfg=True):
        cfg = load_json_with_example(CFG, default={})
        data = load_json_with_example(DATA, default={})
        fx = normalize_fx_config(cfg)
        merged_rates = dict(fx["rates_to_cny"])
        merged_rates.update(fetched["rates_to_cny"])
        fx["rates_to_cny"] = merged_rates
        fx["updated"] = fetched["updated"]
        fx["fetched_on"] = fetched.get("fetched_on") or date.today().isoformat()
        fx["source"] = fetched["source"]
        cfg["fx"] = fx
        _revalue_assets_for_fx(data, cfg)
        _recompute_hero(data, cfg)
        recompute_fi_derived(data, cfg)
        atomic_write_json(CFG, cfg)
        atomic_write_json(DATA, data)
    try:
        sync_cashflow_actual()
    except Exception:
        pass
    return get_fx_state()


def save_fx_overrides(req):
    if not isinstance(req, dict):
        raise ValueError("请求体必须为 JSON 对象")
    with _data_write_lock(include_cfg=True):
        cfg = load_json_with_example(CFG, default={})
        data = load_json_with_example(DATA, default={})
        base_cur = normalize_preferences(cfg)["currency"]
        fx = normalize_fx_config(cfg)
        if req.get("clear"):
            fx["overrides"] = {}
            fx["overrides_to_base"] = {}
        else:
            raw_ov = req.get("overrides") or {}
            if not isinstance(raw_ov, dict):
                raise ValueError("overrides 必须为对象")
            ov_cny = dict(fx["overrides"])
            ov_by_base = {k: dict(v) for k, v in (fx.get("overrides_to_base") or {}).items()}
            for k, v in raw_ov.items():
                ck = strict_currency(k)
                if not ck:
                    raise ValueError(f"不支持的币种代码：{k}")
                if ck == base_cur:
                    continue
                if isinstance(v, bool):
                    raise ValueError(f"{ck} 汇率必须为数字")
                if v in (None, ""):
                    if base_cur == "CNY":
                        ov_cny.pop(ck, None)
                    elif base_cur in ov_by_base:
                        ov_by_base[base_cur].pop(ck, None)
                        if not ov_by_base[base_cur]:
                            ov_by_base.pop(base_cur, None)
                    continue
                try:
                    fv = float(v)
                except (TypeError, ValueError):
                    raise ValueError(f"{ck} 汇率必须为数字")
                if not math.isfinite(fv) or not (1e-6 < fv < 1e6):
                    raise ValueError(f"{ck} 汇率超出有效范围")
                if base_cur == "CNY":
                    ov_cny[ck] = round(fv, 6)
                else:
                    ov_by_base.setdefault(base_cur, {})[ck] = round(fv, 6)
            fx["overrides"] = ov_cny
            fx["overrides_to_base"] = ov_by_base
        cfg["fx"] = fx
        _revalue_assets_for_fx(data, cfg)
        _recompute_hero(data, cfg)
        recompute_fi_derived(data, cfg)
        atomic_write_json(CFG, cfg)
        atomic_write_json(DATA, data)
    try:
        sync_cashflow_actual()
    except Exception:
        pass
    return get_fx_state()


def save_preferences(req):
    """保存开源可配偏好：目标模式、模块开关、5 类目标配比、定投/再平衡/推演/FIRE 参数与个人投资纪律。"""
    if not isinstance(req, dict):
        raise ValueError("请求体必须为 JSON 对象")

    def _num(raw, field, default=0.0, lo=0.0, hi=1e12):
        if isinstance(raw, bool):
            raise ValueError(f"字段 {field} 必须为数字")
        if raw is None or raw == "":
            return float(default)
        try:
            v = float(raw)
        except (TypeError, ValueError):
            raise ValueError(f"字段 {field} 必须为数字")
        if not math.isfinite(v):
            raise ValueError(f"字段 {field} 必须为有限数字")
        if v < lo or v > hi:
            raise ValueError(f"字段 {field} 超出范围 ({lo}..{hi})")
        return v

    with _data_write_lock(include_cfg=True):
        cfg = load_json_with_example(CFG, default={})
        data = load_json_with_example(DATA, default={})

        cur_prefs = normalize_preferences(cfg, default_lang=_legacy_default_lang())
        old_currency = cur_prefs["currency"]
        currency_changed = False
        if "currency" in req and req.get("currency") not in (None, ""):
            new_cur = strict_currency(req.get("currency"))
            if not new_cur:
                raise ValueError("不支持的币种代码")
            cur_prefs["currency"] = new_cur
            currency_changed = (new_cur != old_currency)
        if "language" in req and req.get("language") not in (None, ""):
            new_lang = strict_language(req.get("language"))
            if not new_lang:
                raise ValueError("不支持的语言代码")
            cur_prefs["language"] = new_lang
        cfg["preferences"] = cur_prefs
        # Revalue existing stored figures BEFORE applying explicitly co-submitted monetary inputs
        if currency_changed:
            _revalue_assets_for_fx(data, cfg, old_base=old_currency)
            cur_prefs = normalize_preferences(cfg, default_lang=_legacy_default_lang())

        if "goal_mode" in req:
            gm = str(req.get("goal_mode") or "").strip().lower()
            if gm not in ("none", "custom", "fire"):
                raise ValueError("goal_mode 必须为 none / custom / fire")
            cur_prefs["goal_mode"] = gm
        if "custom_goal_name" in req:
            cur_prefs["custom_goal_name"] = str(req.get("custom_goal_name") or "").strip()[:40] or "储蓄目标"
        if "custom_goal_amount" in req:
            cur_prefs["custom_goal_amount"] = round(_num(req.get("custom_goal_amount"), "custom_goal_amount", cur_prefs["custom_goal_amount"], 0.0, 1e11), 2)
        if isinstance(req.get("modules"), dict):
            for k in DEFAULT_PREFERENCES["modules"]:
                if k in req["modules"]:
                    cur_prefs["modules"][k] = bool(req["modules"][k])
        if "strategy_memo" in req:
            cur_prefs["strategy_memo"] = str(req.get("strategy_memo") or "")[:2000]
        if "nav_order" in req:
            ro = req.get("nav_order")
            if not (isinstance(ro, list) and len(ro) == 2 and set(ro) == {"invest", "books"}):
                raise ValueError("nav_order 必须为 invest 与 books 的排列")
            cur_prefs["nav_order"] = [str(ro[0]), str(ro[1])]
        if "enable_invest" in req:
            cur_prefs["enable_invest"] = bool(req.get("enable_invest"))
        cfg["preferences"] = cur_prefs

        if isinstance(req.get("allocation"), dict):
            cats = ("equity", "bond", "gold", "cash", "other")
            alloc = {}
            for c in cats:
                alloc[c] = round(_num(req["allocation"].get(c), f"allocation.{c}", 0.0, 0.0, 100.0), 2)
            total_pct = sum(alloc.values())
            if total_pct < 99.5 or total_pct > 100.5:
                raise ValueError(f"各类别目标占比之和必须为 100%（当前 {total_pct:.1f}%）")
            cfg.setdefault("targets", {})["allocation"] = alloc
            eq_ratio = round(alloc["equity"] / 100.0, 4)
            cfg["targets"]["equity_ratio"] = eq_ratio
            data.setdefault("signal", {})["target_pct"] = int(round(alloc["equity"]))

        if "dca_day" in req and req.get("dca_day") not in (None, ""):
            dca_day = int(round(_num(req.get("dca_day"), "dca_day", 1, 1, 28)))
            data.setdefault("dca", {})["day"] = dca_day

        params = cfg.setdefault("params", {})
        if "rebalance_band_pp" in req and req.get("rebalance_band_pp") not in (None, ""):
            params["rebalance_band_pp"] = round(_num(req.get("rebalance_band_pp"), "rebalance_band_pp", params.get("rebalance_band_pp", 5), 0.0, 50.0), 2)
        if "core_spend_alert_monthly" in req and req.get("core_spend_alert_monthly") not in (None, ""):
            params["core_spend_alert_monthly"] = round(_num(req.get("core_spend_alert_monthly"), "core_spend_alert_monthly", params.get("core_spend_alert_monthly", 5000), 0.0, 1e7), 2)

        fi = cfg.setdefault("fi", {})
        if "annual_income" in req and req.get("annual_income") not in (None, ""):
            fi["annual_income"] = round(_num(req.get("annual_income"), "annual_income", fi.get("annual_income", 120000), 0.0, 1e10), 2)
        if "base_spend" in req and req.get("base_spend") not in (None, ""):
            fi["base_spend"] = round(_num(req.get("base_spend"), "base_spend", fi.get("base_spend", 60000), 1.0, 1e10), 2)
        if "medical_annual" in req and req.get("medical_annual") not in (None, ""):
            fi["medical_annual"] = round(_num(req.get("medical_annual"), "medical_annual", fi.get("medical_annual", 0), 0.0, 1e8), 2)
        if "inflation_pct" in req and req.get("inflation_pct") not in (None, ""):
            fi["inflation"] = round(_num(req.get("inflation_pct"), "inflation_pct", 2.5, 0.0, 20.0) / 100.0, 5)
        if "real_return_pct" in req and req.get("real_return_pct") not in (None, ""):
            fi["real_return_rate"] = round(_num(req.get("real_return_pct"), "real_return_pct", 3.6, -5.0, 25.0) / 100.0, 5)
        if "primary_wr_pct" in req and req.get("primary_wr_pct") not in (None, ""):
            fi["primary_wr"] = round(_num(req.get("primary_wr_pct"), "primary_wr_pct", 3.5, 1.0, 15.0) / 100.0, 5)
        if "dynamic_wr_pct" in req and req.get("dynamic_wr_pct") not in (None, ""):
            fi["dynamic_wr"] = round(_num(req.get("dynamic_wr_pct"), "dynamic_wr_pct", 4.0, 1.0, 20.0) / 100.0, 5)
        if "dynamic_bad_year_cut_pct" in req and req.get("dynamic_bad_year_cut_pct") not in (None, ""):
            fi["dynamic_bad_year_cut"] = round(_num(req.get("dynamic_bad_year_cut_pct"), "dynamic_bad_year_cut_pct", 10.0, 0.0, 50.0) / 100.0, 5)
        if "ratchet_ratio_pct" in req and req.get("ratchet_ratio_pct") not in (None, ""):
            fi["ratchet_ratio"] = round(_num(req.get("ratchet_ratio_pct"), "ratchet_ratio_pct", 75.0, 0.0, 100.0) / 100.0, 5)

        cur_start_age = int(round(_num(req.get("start_age"), "start_age", 25, 18, 80))) if "start_age" in req and req.get("start_age") not in (None, "") else int((data.get("projection") or {}).get("start_age", 25))

        post_fi = cfg.setdefault("post_fi", {})
        sw_age = int(round(_num(req.get("switch_age"), "switch_age", post_fi.get("switch_age", 60), 30, 90))) if "switch_age" in req and req.get("switch_age") not in (None, "") else int(post_fi.get("switch_age", 60))
        end_age = int(round(_num(req.get("end_age"), "end_age", post_fi.get("end_age", 85), 40, 110))) if "end_age" in req and req.get("end_age") not in (None, "") else int(post_fi.get("end_age", 85))
        check_ages = (
            cur_prefs.get("goal_mode") == "fire"
            or any(k in req and req.get(k) not in (None, "") for k in ("start_age", "switch_age", "end_age"))
        )
        if check_ages:
            if end_age <= sw_age:
                raise ValueError("终了年龄必须大于切换年龄")
            if cur_start_age >= end_age:
                raise ValueError("终了年龄必须大于当前年龄")
            if cur_start_age > sw_age:
                raise ValueError("切换年龄不能小于当前年龄")
        if "start_age" in req and req.get("start_age") not in (None, ""):
            data.setdefault("projection", {})["start_age"] = cur_start_age
        post_fi["switch_age"] = sw_age
        post_fi["end_age"] = end_age
        if "late_rate_pct" in req and req.get("late_rate_pct") not in (None, ""):
            post_fi["late_rate"] = round(_num(req.get("late_rate_pct"), "late_rate_pct", 12.0, 1.0, 50.0) / 100.0, 5)
        if "primary_wr" in fi:
            post_fi["early_rate"] = fi["primary_wr"]

        _recompute_hero(data, cfg)
        recompute_fi_derived(data, cfg)
        atomic_write_json(CFG, cfg)
        atomic_write_json(DATA, data)
    _REFRESH_LAST_OK["result"] = None
    if currency_changed:
        try:
            sync_cashflow_actual()
        except Exception:
            pass
    return {"ok": True, "preferences": cur_prefs}


def _legacy_default_lang():
    """老版本 v1.0 用户（已有 config.json 或 data.json 但无 language 字段）保持简体中文；新安装默认英文。"""
    return "zh-CN" if (CFG.exists() or DATA.exists()) else DEFAULT_PREFERENCES["language"]


def build_dashboard_data():
    with _DATA_LOCK:
        data = load_json_with_example(DATA)
        # 规则/参数从 config.json 合并（目标配比、阈值等），并实时重算 FI 派生字段
        cfg = load_json_with_example(CFG, default={})
        if cfg:
            recompute_fi_derived(data, cfg)
            data["rules"] = cfg
        prefs = normalize_preferences(cfg or {}, default_lang=_legacy_default_lang())
        base_cur = prefs["currency"]
        data.setdefault("rules", {})["preferences"] = prefs
        data["currency"] = base_cur
        data["currency_info"] = currency_meta(base_cur)
        data["fx"] = normalize_fx_config(cfg or {})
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
        return data


def _is_initialized():
    """本地 data.json 不存在，或显式标记 meta.initialized == False 时视为未初始化。"""
    if not DATA.exists():
        return False
    try:
        d = json.loads(DATA.read_text(encoding="utf-8"))
        if not isinstance(d, dict):
            return False
        if (d.get("meta") or {}).get("initialized") is False:
            return False
        return True
    except Exception:
        return False


def _current_prefs():
    try:
        cfg = load_json_with_example(CFG, default={})
        return normalize_preferences(cfg, default_lang=_legacy_default_lang())
    except Exception:
        return normalize_preferences({}, default_lang=_legacy_default_lang())


def _current_nav_order():
    return _current_prefs().get("nav_order") or ["invest", "books"]


def _apply_html_prefs(html_str, prefs=None):
    pf = prefs if isinstance(prefs, dict) else _current_prefs()
    attrs = []
    order = pf.get("nav_order") or ["invest", "books"]
    if order and order[0] == "books":
        attrs.append('data-nav-order="books-first"')
    if not pf.get("enable_invest", True):
        attrs.append('data-invest-off="1"')
    cur = normalize_currency(pf.get("currency") or "CNY")
    attrs.append(f'data-currency="{cur}"')
    lang = normalize_language(pf.get("language"), default=_legacy_default_lang())
    attrs.append(f'data-lang="{lang}"')
    return html_str.replace('<html lang="zh-CN">', f'<html lang="{lang}" {" ".join(attrs)}>', 1)


def _apply_nav_order(html_str, nav_order=None):
    pf = dict(_current_prefs())
    if nav_order is not None:
        pf["nav_order"] = nav_order
    return _apply_html_prefs(html_str, pf)


def _build_blank_data(today_s, cfg):
    """生成干净的空白初始档（不含任何演示假持仓）。"""
    tgt = (cfg or {}).get("targets") or {}
    eq_ratio = float(tgt.get("equity_ratio", 0.6))
    fi = (cfg or {}).get("fi") or {}
    inc = float(fi.get("annual_income", 120000))
    spd = float(fi.get("base_spend", 60000))
    rate = float(fi.get("real_return_rate", 0.036))
    next_day_s = (date.fromisoformat(today_s) + timedelta(days=1)).isoformat()
    return {
        "meta": {"as_of": today_s, "version": "本地配置", "initialized": True},
        "hero": {
            "net_worth": 0,
            "debt": 0.0,
            "fi_base": 0,
            "pending_total": 0.0,
            "total_cost": 0.0,
            "xirr": None,
        },
        "assets": [],
        "signal": {"as_of": today_s, "target_pct": int(round(eq_ratio * 100)), "equity_pct": None, "note": ""},
        "cashflow": {
            "income": inc,
            "spend": spd,
            "save": inc - spd,
            "source": "budget",
            "label": "预算基线 · 年度",
        },
        "expenses": [],
        "milestones": [],
        "projection": {
            "start_age": 25,
            "balance": 0,
            "annual_save": max(0.0, inc - spd),
            "rate": rate,
            "end_age": 55,
        },
        "history": [],
        "checklist": [],
        "dca": {"day": 1, "start": next_day_s, "items": []},
        "market": {"updated": "", "stale": False, "groups": []},
    }


def welcome_complete(req):
    """冷启动欢迎页 / 分步初始化向导提交：原子写入 data.json、config.json 及可选 rules.json。"""
    if not isinstance(req, dict):
        raise ValueError("请求体必须为 JSON 对象")
    mode = str(req.get("mode") or "full").strip().lower()
    if mode not in ("skip", "books_only", "full"):
        raise ValueError("mode 必须为 skip / books_only / full")

    def _num(raw, field, default=0.0, lo=0.0, hi=1e12):
        if isinstance(raw, bool):
            raise ValueError(f"字段 {field} 必须为数字")
        if raw is None or raw == "":
            return float(default)
        try:
            v = float(raw)
        except (TypeError, ValueError):
            raise ValueError(f"字段 {field} 必须为数字")
        if not math.isfinite(v):
            raise ValueError(f"字段 {field} 必须为有限数字")
        if v < lo or v > hi:
            raise ValueError(f"字段 {field} 超出范围 ({lo}..{hi})")
        return v

    today_s = date.today().isoformat()
    with _data_write_lock(include_cfg=True):
        cfg = json.loads(json.dumps(load_json_with_example(CFG, default={})))
        cfg.setdefault("monthly", {})["base_equity"] = 0
        cfg["monthly"]["bond"] = 0
        cfg["monthly"]["normal_bond"] = 0
        data = _build_blank_data(today_s, cfg)
        prefs = normalize_preferences(cfg, default_lang=_legacy_default_lang())
        old_cfg_cur = prefs["currency"]
        if req.get("currency") not in (None, ""):
            wl_cur = strict_currency(req.get("currency"))
            if not wl_cur:
                raise ValueError("不支持的币种代码")
            prefs["currency"] = wl_cur
        if req.get("language") not in (None, ""):
            wl_lang = strict_language(req.get("language"))
            if not wl_lang:
                raise ValueError("不支持的语言代码")
            prefs["language"] = wl_lang
        base_cur_wl = prefs["currency"]
        cfg["preferences"] = prefs
        # Scale template budgets/targets only when changing away from existing config currency
        if base_cur_wl != old_cfg_cur:
            wl_scale = fx_rate(old_cfg_cur, base_cur_wl, cfg)
            fi_wl = cfg.setdefault("fi", {})
            for fk in ("annual_income", "base_spend", "medical_annual", "repay_first_year"):
                if fi_wl.get(fk) is not None:
                    fi_wl[fk] = round(float(fi_wl[fk]) * wl_scale, 2)
            params_wl = cfg.setdefault("params", {})
            if params_wl.get("core_spend_alert_monthly") is not None:
                params_wl["core_spend_alert_monthly"] = round(float(params_wl["core_spend_alert_monthly"]) * wl_scale, 2)
            if prefs.get("custom_goal_amount") is not None:
                prefs["custom_goal_amount"] = round(float(prefs["custom_goal_amount"]) * wl_scale, 2)

        if mode == "skip":
            prefs["enable_invest"] = True
            prefs["goal_mode"] = "none"
            prefs["nav_order"] = ["invest", "books"]
        elif mode == "books_only":
            prefs["enable_invest"] = False
            prefs["goal_mode"] = "none"
            prefs["nav_order"] = ["books", "invest"]
            if "core_spend_alert_monthly" in req and req.get("core_spend_alert_monthly") not in (None, ""):
                cfg.setdefault("params", {})["core_spend_alert_monthly"] = round(
                    _num(req.get("core_spend_alert_monthly"), "core_spend_alert_monthly", 5000, 0.0, 1e7), 2
                )
        else:
            prefs["enable_invest"] = True
            nav_first = str(req.get("nav_first") or "invest").strip().lower()
            prefs["nav_order"] = ["books", "invest"] if nav_first == "books" else ["invest", "books"]

            gm = str(req.get("goal_mode") or "none").strip().lower()
            if gm not in ("none", "custom", "fire"):
                raise ValueError("goal_mode 必须为 none / custom / fire")
            prefs["goal_mode"] = gm
            if "custom_goal_name" in req:
                prefs["custom_goal_name"] = str(req.get("custom_goal_name") or "").strip()[:40] or "储蓄目标"
            if "custom_goal_amount" in req and req.get("custom_goal_amount") not in (None, ""):
                prefs["custom_goal_amount"] = round(_num(req.get("custom_goal_amount"), "custom_goal_amount", 500000, 0.0, 1e11), 2)
            if gm == "fire":
                prefs["modules"]["projection"] = True
                prefs["modules"]["post_fi"] = True
                fi = cfg.setdefault("fi", {})
                if req.get("start_age") not in (None, ""):
                    sa = int(round(_num(req.get("start_age"), "start_age", 25, 18, 80)))
                    data["projection"]["start_age"] = sa
                    data["projection"]["end_age"] = max(sa + 25, 55)
                if req.get("annual_income") not in (None, ""):
                    fi["annual_income"] = round(_num(req.get("annual_income"), "annual_income", fi.get("annual_income", 120000), 0.0, 1e10), 2)
                if req.get("base_spend") not in (None, ""):
                    fi["base_spend"] = round(_num(req.get("base_spend"), "base_spend", fi.get("base_spend", 60000), 1.0, 1e10), 2)

            if "core_spend_alert_monthly" in req and req.get("core_spend_alert_monthly") not in (None, ""):
                cfg.setdefault("params", {})["core_spend_alert_monthly"] = round(
                    _num(req.get("core_spend_alert_monthly"), "core_spend_alert_monthly", 5000, 0.0, 1e7), 2
                )

            if isinstance(req.get("allocation"), dict):
                cats = ("equity", "bond", "gold", "cash", "other")
                alloc = {c: round(_num(req["allocation"].get(c), f"allocation.{c}", 0.0, 0.0, 100.0), 2) for c in cats}
                total_pct = sum(alloc.values())
                if total_pct < 99.5 or total_pct > 100.5:
                    raise ValueError(f"各类别目标占比之和必须为 100%（当前 {total_pct:.1f}%）")
                cfg.setdefault("targets", {})["allocation"] = alloc
                cfg["targets"]["equity_ratio"] = round(alloc["equity"] / 100.0, 4)
                data["signal"]["target_pct"] = int(round(alloc["equity"]))

            if req.get("dca_day") not in (None, ""):
                data["dca"]["day"] = int(round(_num(req.get("dca_day"), "dca_day", 1, 1, 28)))

            debt_v = round(_num(req.get("debt"), "debt", 0.0, 0.0, 1e12), 2)
            cash_v = round(_num(req.get("cash"), "cash", 0.0, 0.0, 1e12), 2)
            data["hero"]["debt"] = debt_v

            raw_assets = req.get("assets")
            if raw_assets is None:
                raw_assets = []
            if not isinstance(raw_assets, list):
                raise ValueError("assets 必须为数组")

            new_assets = []
            dca_items = []
            seen_names = set()
            seen_codes = set()
            seen_keys = set()
            slot_order = [1, 5, 3, 2, 6, 7, 4]
            invest_slot_idx = 0
            eq_monthly = 0.0
            bond_monthly = 0.0

            for i, row in enumerate(raw_assets):
                if not isinstance(row, dict):
                    continue
                name = str(row.get("name") or "").strip()[:60]
                code = normalize_asset_code(row.get("fund_code"))
                if not name and not code:
                    continue
                if not name:
                    raise ValueError(f"第 {i + 1} 行持仓名称不能为空")
                if name in seen_names:
                    raise ValueError(f"持仓名称重复：{name}")
                seen_names.add(name)
                if code:
                    if not is_valid_asset_code(code):
                        raise ValueError(f"代码格式无效：{code}（需为 6 位基金代码或股票/ETF 代码）")
                    if code in seen_codes:
                        raise ValueError(f"代码重复：{code}")
                    seen_codes.add(code)
                cat = str(row.get("category") or "other").strip().lower()
                if cat not in ("equity", "bond", "cash", "gold", "other"):
                    cat = "other"
                val = round(_num(row.get("value"), f"{name}.value", 0.0), 2)
                mdca = round(_num(row.get("monthly_dca"), f"{name}.monthly_dca", 0.0), 2)
                base_k = f"fund_{re.sub(r'[^A-Za-z0-9_]', '_', code)}" if code else f"asset_{i + 1}"
                key = base_k
                n_dup = 2
                while key in seen_keys:
                    key = f"{base_k}_{n_dup}"
                    n_dup += 1
                seen_keys.add(key)
                if cat == "cash":
                    slot = 8
                else:
                    slot = slot_order[invest_slot_idx % len(slot_order)]
                    invest_slot_idx += 1
                raw_rc_wl = row.get("currency")
                if raw_rc_wl not in (None, ""):
                    row_cur = strict_currency(raw_rc_wl)
                    if not row_cur:
                        raise ValueError(f"不支持的币种代码：{raw_rc_wl}")
                else:
                    row_cur = base_cur_wl
                val_native = val
                item_val = round(convert_amount(val_native, row_cur, base_cur_wl, cfg), 2) if row_cur != base_cur_wl else val_native
                item = {
                    "name": name,
                    "key": key,
                    "category": cat,
                    "slot": slot,
                    "value": item_val,
                    "est_value": item_val,
                }
                if row_cur != base_cur_wl:
                    item["currency"] = row_cur
                    item["orig_value"] = val_native
                elif row_cur != "CNY":
                    item["currency"] = row_cur
                if code:
                    item["fund_code"] = code
                if cat != "cash":
                    inferred_idx = infer_fund_meta(name).get("index") if (not code or is_cn_fund_code(code)) else infer_global_asset_index(code, name)
                    if inferred_idx:
                        item["index"] = inferred_idx
                    raw_cost = row.get("cost")
                    cost_native = round(_num(raw_cost, f"{name}.cost", val_native), 2) if raw_cost not in (None, "") else val_native
                    cost_v = round(convert_amount(cost_native, row_cur, base_cur_wl, cfg), 2) if row_cur != base_cur_wl else cost_native
                    if row_cur != base_cur_wl:
                        item["orig_cost"] = cost_native
                    item["cost"] = cost_v
                    item["hold_pnl"] = round(item_val - cost_v, 2)
                    raw_fee = row.get("fee_rate")
                    if raw_fee not in (None, ""):
                        fr = _num(raw_fee, f"{name}.fee_rate", 0.0)
                        if not (0.0 <= fr < 0.1):
                            raise ValueError("申购费率超出合理范围 (0..10%)")
                        item["fee_rate"] = round(fr, 6)
                else:
                    item["hold_pnl"] = None
                new_assets.append(item)
                if mdca > 0:
                    mdca_base = round(convert_amount(mdca, row_cur, base_cur_wl, cfg), 2) if row_cur != base_cur_wl else mdca
                    di = {"key": key, "name": name, "amount": mdca_base}
                    if row_cur != base_cur_wl:
                        di["currency"] = row_cur
                        di["orig_amount"] = round(mdca, 2)
                    if code:
                        di["fund_code"] = code
                    if item.get("fee_rate") is not None:
                        di["fee_rate"] = item["fee_rate"]
                    dca_items.append(di)
                    if cat == "equity":
                        eq_monthly += mdca_base
                    elif cat == "bond":
                        bond_monthly += mdca_base

            if cash_v > 0 and not any(a.get("category") == "cash" for a in new_assets):
                new_assets.append({
                    "name": "现金/应急金",
                    "key": "cash",
                    "category": "cash",
                    "slot": 8,
                    "value": cash_v,
                    "est_value": cash_v,
                    "hold_pnl": None,
                })

            data["assets"] = new_assets
            data["dca"]["items"] = dca_items
            cfg["monthly"]["base_equity"] = round(eq_monthly, 2)
            cfg["monthly"]["bond"] = round(bond_monthly, 2)

        cfg["preferences"] = prefs
        _refresh_reconcile_alert(data, dismiss_latest=True)
        _recompute_hero(data, cfg)
        recompute_fi_derived(data, cfg)
        data["signal"]["equity_pct"] = compute_equity_pct(data["assets"], cfg)
        format_signal_note(data["signal"])
        atomic_write_json(CFG, cfg)
        atomic_write_json(DATA, data)

    # 锁外写入记账自划转关键词与同步收支
    kws = req.get("self_wallet_keywords")
    if mode in ("books_only", "full") and kws and ledger is not None and hasattr(ledger, "save_self_wallet_keywords"):
        if isinstance(kws, str):
            kws = [x.strip() for x in re.split(r"[,，\n;；]+", kws) if x.strip()]
        if isinstance(kws, list) and kws:
            try:
                ledger.save_self_wallet_keywords(kws, apply_existing=True)
            except Exception:
                pass
    if ledger is not None and hasattr(ledger, "all_months"):
        try:
            if ledger.all_months():
                sync_cashflow_actual()
        except Exception:
            pass

    target = "/books" if (not prefs["enable_invest"] or prefs["nav_order"][0] == "books") else "/invest"
    return {
        "ok": True,
        "redirect": target,
        "enable_invest": prefs["enable_invest"],
        "nav_order": prefs["nav_order"],
    }


def _ensure_initialized_after_restore():
    """纯记账备份恢复后若本地仍无 data.json，补一份空白已初始化档，避免跳转后死循环回 /welcome。"""
    if not _is_initialized():
        welcome_complete({"mode": "books_only"})


def render_welcome():
    tpl = WELCOME.read_text(encoding="utf-8")
    if CFG.exists():
        return _apply_html_prefs(_inject_session_token(tpl))
    return _inject_session_token(tpl.replace('<html lang="zh-CN">', '<html lang="en" data-currency="CNY" data-lang="en">', 1))


def render():
    data = build_dashboard_data()
    tpl = TPL.read_text(encoding="utf-8")
    payload = json.dumps(data, ensure_ascii=False, indent=2).replace("<", "\\u003c")
    prefs = ((data.get("rules") or {}).get("preferences") or {})
    return _apply_html_prefs(_inject_session_token(tpl.replace("__DATA__", payload)), prefs)


_STATIC_MIME = {
    ".js": "application/javascript; charset=utf-8",
    ".css": "text/css; charset=utf-8",
    ".svg": "image/svg+xml",
    ".ico": "image/x-icon",
    ".png": "image/png",
    ".jpg": "image/jpeg",
    ".jpeg": "image/jpeg",
    ".json": "application/json; charset=utf-8",
}


def _resolve_static_file(rel_path):
    """安全定位 static/ 下的静态资源（优先外部目录，回退打包内置目录，严防路径穿越）。"""
    rel = str(rel_path or "").lstrip("/")
    if not rel or "\\" in rel or ".." in Path(rel).parts:
        return None
    roots = [ROOT / "static"]
    if FROZEN and hasattr(sys, "_MEIPASS"):
        roots.append(Path(sys._MEIPASS) / "static")
    elif CODE_ROOT != ROOT:
        roots.append(CODE_ROOT / "static")
    for base in roots:
        try:
            base_resolved = base.resolve()
            target = (base_resolved / rel).resolve()
        except OSError:
            continue
        if base_resolved in target.parents and target.is_file():
            return target
    return None


class Handler(BaseHTTPRequestHandler):
    def _send(self, code, body, ctype):
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("X-Frame-Options", "DENY")
        self.send_header("Referrer-Policy", "no-referrer")
        self.send_header(
            "Content-Security-Policy",
            "default-src 'self'; script-src 'self' 'unsafe-inline'; style-src 'self' 'unsafe-inline'; "
            "img-src 'self' data: blob:; font-src 'self' data:; connect-src 'self'; "
            "object-src 'none'; base-uri 'self'; frame-ancestors 'none'",
        )
        self.send_header("Connection", "close")
        self.end_headers()
        self.wfile.write(body)

    def _json(self, payload, code=200):
        self._send(code, json.dumps(payload, ensure_ascii=False).encode("utf-8"),
                   "application/json; charset=utf-8")

    def _redirect(self, location, code=302):
        self.send_response(code)
        self.send_header("Location", location)
        self.send_header("Content-Length", "0")
        self.send_header("Cache-Control", "no-store")
        self.send_header("Connection", "close")
        self.end_headers()

    def _is_local_request(self, require_token=False):
        raw_host = (self.headers.get("Host") or "").strip()
        host_parts = raw_host.split(":")
        host = host_parts[0].lower()
        host_port = host_parts[1] if len(host_parts) > 1 else ""
        if host not in ("127.0.0.1", "localhost"):
            return False
        sfs = (self.headers.get("Sec-Fetch-Site") or "").strip().lower()
        if sfs and sfs not in ("same-origin", "none"):
            return False
        for hdr in ("Origin", "Referer"):
            val = self.headers.get(hdr)
            if val:
                if val.strip().lower() == "null":
                    return False
                try:
                    u = urlparse(val)
                    u_port = u.port or (443 if u.scheme == "https" else (80 if u.scheme == "http" else None))
                except ValueError:
                    return False
                if (u.hostname or "").lower() not in ("127.0.0.1", "localhost"):
                    return False
                if host_port and str(u_port or "") != host_port:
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
        if path.startswith("/static/"):
            target = _resolve_static_file(path[len("/static/"):])
            if target is None:
                self.send_error(404)
                return
            ctype = _STATIC_MIME.get(target.suffix.lower())
            if not ctype:
                self.send_error(403)
                return
            self._send(200, target.read_bytes(), ctype)
            return
        if path == "/welcome":
            if _is_initialized():
                self._redirect("/")
                return
            if WELCOME.exists():
                self._send(200, render_welcome().encode("utf-8"), "text/html; charset=utf-8")
            else:
                self.send_error(404)
            return
        if path in ("/", "/index.html", "/invest", "/books"):
            if not _is_initialized():
                self._redirect("/welcome")
                return
            prefs = _current_prefs()
            enable_invest = bool(prefs.get("enable_invest", True))
            order = prefs.get("nav_order") or ["invest", "books"]
            if path in ("/", "/index.html"):
                if (not enable_invest or order[0] == "books") and BOOKS.exists():
                    bhtml = _apply_html_prefs(_inject_session_token(BOOKS.read_text(encoding="utf-8")), prefs)
                    self._send(200, bhtml.encode("utf-8"), "text/html; charset=utf-8")
                else:
                    self._send(200, render().encode("utf-8"), "text/html; charset=utf-8")
                return
            if path == "/invest":
                if not enable_invest:
                    self._redirect("/books")
                    return
                self._send(200, render().encode("utf-8"), "text/html; charset=utf-8")
                return
            if BOOKS.exists():
                bhtml = _apply_html_prefs(_inject_session_token(BOOKS.read_text(encoding="utf-8")), prefs)
                self._send(200, bhtml.encode("utf-8"), "text/html; charset=utf-8")
            else:
                self.send_error(404)
            return
        if routes_invest.handle_get(
            self, path, parsed,
            updater=updater, frozen=FROZEN,
            fetch_tencent_quotes=fetch_tencent_quotes,
            fetch_fund_info=fetch_fund_info,
            is_initialized=_is_initialized,
            ledger=ledger,
            get_default_core_alert=lambda: ((load_json_with_example(CFG, default={}).get("params") or {}).get("core_spend_alert_monthly", 5000)),
            get_fx_state=get_fx_state,
        ):
            return
        if routes_mail.handle_get(self, path, parsed, mail_sync):
            return
        if routes_books.handle_get(self, path, parsed, ledger, DATA, get_sidebar_badges, mail_sync=mail_sync, data_lock=_DATA_LOCK):
            return
        self.send_error(404)

    def do_POST(self):
        parsed = urlparse(self.path)
        need_tok = parsed.path != "/api/wake"
        if not self._is_local_request(require_token=need_tok):
            # 排空小请求体后再返回 403，避免 Windows TCP 在未读缓冲区关闭时发 RST (WinError 10053)
            try:
                cl = int(self.headers.get("Content-Length") or 0)
                if 0 < cl <= 65536:
                    self.rfile.read(cl)
            except Exception:
                pass
            self._json({"ok": False, "err": "forbidden"}, 403)
            return
        try:
            length = int(self.headers.get("Content-Length") or 0)
        except ValueError:
            self._json({"ok": False, "err": "invalid content-length"}, 400)
            return
        max_body = 75 * 1024 * 1024 if parsed.path == "/api/books/import_upload" else 10 * 1024 * 1024
        if length < 0 or length > max_body:
            self._json({"ok": False, "err": "payload too large"}, 413)
            return
        body = self.rfile.read(length) if length else b"{}"
        path = parsed.path
        if routes_mail.handle_post(self, path, body, mail_sync, sync_cashflow_actual):
            return
        if routes_books.handle_post(self, path, body, ledger, sync_cashflow_actual, data_lock=_DATA_LOCK, mail_sync=mail_sync, ensure_initialized=_ensure_initialized_after_restore, data_path=DATA):
            return
        if routes_invest.handle_post(
            self, path, parsed, body,
            data_path=DATA, data_lock=_DATA_LOCK, run_refresh=run_refresh,
            on_wake=ON_WAKE, on_quit=ON_QUIT, updater=updater, root=ROOT,
            setup_init=setup_init, save_radars=save_radars, calibrate=calibrate,
            load_json_with_example=load_json_with_example, atomic_write_json=atomic_write_json,
            build_dashboard_data=build_dashboard_data, save_preferences=save_preferences,
            welcome_complete=welcome_complete, dismiss_reconcile=dismiss_reconcile,
            refresh_fx=refresh_fx, save_fx_overrides=save_fx_overrides,
        ):
            return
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
