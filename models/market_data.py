# -*- coding: utf-8 -*-
"""共享行情/净值数据层：统一取数、列名映射与本地日级缓存。

缓存放在 %LOCALAPPDATA%\\FinanceModel\\cache（不进 OneDrive），
同一台电脑上的 6 个脚本共用，避免重复请求中证/天天基金接口。
"""
import calendar
import json
import math
import os
import re
import socket
import sys
import tempfile
import threading
import time
from datetime import date, datetime, timedelta
from pathlib import Path

import pandas as pd

if socket.getdefaulttimeout() is None:
    socket.setdefaulttimeout(15)

_BASE_DIR = Path(__file__).resolve().parent
if str(_BASE_DIR) not in sys.path:
    sys.path.insert(0, str(_BASE_DIR))
import safeio  # noqa: E402

_MINI_RACER_LOCK = threading.Lock()
_STALE_LOCK = threading.Lock()
STALE_SOURCES = set()


def reset_stale_sources():
    with _STALE_LOCK:
        STALE_SOURCES.clear()


def mark_stale(key):
    with _STALE_LOCK:
        STALE_SOURCES.add(str(key))


def get_stale_sources():
    with _STALE_LOCK:
        return sorted(STALE_SOURCES)

CACHE_DIR = (Path(os.environ.get("LOCALAPPDATA") or (Path.home() / "AppData" / "Local"))
             / "FinanceModel" / "cache")
INDEX_TTL = 3600           # 指数/国债/股息率缓存 1 小时
NAV_TTL = 600              # 当天净值未出时，10 分钟后重查
NAV_TTL_TODAY = 6 * 3600   # 当天净值已出，6 小时内复用
_START = "20040101"


def _end():
    return date.today().strftime("%Y%m%d")


def _cache_path(key):
    safe = "".join(c if c.isalnum() or c in "-_." else "_" for c in key)
    return CACHE_DIR / f"{safe}.json"


def _serialize_cache_value(data):
    if isinstance(data, pd.DataFrame):
        df = data.copy()
        idx_is_dt = isinstance(df.index, pd.DatetimeIndex)
        idx_vals = [x.isoformat() for x in df.index] if idx_is_dt else list(df.index)
        rows = []
        for row in df.itertuples(index=False, name=None):
            rows.append([
                None if (pd.isna(v) or (isinstance(v, float) and not math.isfinite(v)))
                else (float(v) if isinstance(v, (int, float)) and not isinstance(v, bool) else v)
                for v in row
            ])
        return {
            "__type__": "df",
            "index_name": df.index.name,
            "index_dt": idx_is_dt,
            "index": idx_vals,
            "columns": list(df.columns),
            "rows": rows,
        }
    if isinstance(data, pd.Series):
        idx_is_dt = isinstance(data.index, pd.DatetimeIndex)
        idx_vals = [x.isoformat() for x in data.index] if idx_is_dt else list(data.index)
        vals = [
            None if (pd.isna(v) or (isinstance(v, float) and not math.isfinite(v)))
            else (float(v) if isinstance(v, (int, float)) and not isinstance(v, bool) else v)
            for v in data.values
        ]
        return {
            "__type__": "series",
            "name": data.name,
            "index_name": data.index.name,
            "index_dt": idx_is_dt,
            "index": idx_vals,
            "values": vals,
        }
    return {"__type__": "raw", "value": data}


def _deserialize_cache_value(wrap):
    if not isinstance(wrap, dict):
        return wrap
    t = wrap.get("__type__")
    if t == "df":
        idx = pd.to_datetime(wrap["index"]) if wrap.get("index_dt") else pd.Index(wrap["index"])
        idx.name = wrap.get("index_name")
        return pd.DataFrame(wrap["rows"], index=idx, columns=wrap["columns"])
    if t == "series":
        idx = pd.to_datetime(wrap["index"]) if wrap.get("index_dt") else pd.Index(wrap["index"])
        idx.name = wrap.get("index_name")
        return pd.Series(wrap["values"], index=idx, name=wrap.get("name"))
    if t == "raw":
        return wrap.get("value")
    return wrap


def _load_cache(key):
    p = _cache_path(key)
    if not p.exists():
        return None, None
    try:
        obj = json.loads(p.read_text(encoding="utf-8"))
        return _deserialize_cache_value(obj.get("payload")), obj.get("fetched_at")
    except Exception:
        return None, None


def _save_cache(key, data):
    CACHE_DIR.mkdir(parents=True, exist_ok=True)
    p = _cache_path(key)
    safeio.atomic_write_json(
        p,
        {"fetched_at": datetime.now().isoformat(), "payload": _serialize_cache_value(data)},
        indent=None,
        backup=False,
    )
    # 顺手清理 30 天前的旧缓存（JSON 与遗留 PKL）
    cutoff = datetime.now().timestamp() - 30 * 86400
    for pat in ("*.json", "*.pkl"):
        for old in CACHE_DIR.glob(pat):
            try:
                if old.stat().st_mtime < cutoff:
                    old.unlink()
            except OSError:
                pass


def _fresh(fetched_at, ttl):
    if not fetched_at:
        return False
    try:
        return (datetime.now() - datetime.fromisoformat(fetched_at)).total_seconds() <= ttl
    except Exception:
        return False


def load_cache(key, ttl):
    """通用缓存读取：未过期返回 data，否则返回 None。"""
    data, ts = _load_cache(key)
    if data is not None and _fresh(ts, ttl):
        return data
    return None


def save_cache(key, data):
    """通用缓存写入。"""
    _save_cache(key, data)


def _pick(df, names, fallback):
    for n in names:
        if n in df.columns:
            return df[n]
    return df.iloc[:, fallback]


def _retry(fn, attempts=3, delay=3):
    last = None
    for i in range(attempts):
        try:
            return fn(), None
        except Exception as e:
            last = e
            if i < attempts - 1:
                time.sleep(delay)
    return None, last


def _parse_csindex(raw):
    if raw is None or len(raw) == 0:
        return pd.DataFrame(columns=["close", "chg", "pe"], index=pd.DatetimeIndex([], name="date"))
    out = pd.DataFrame({
        "date": pd.to_datetime(_pick(raw, ["日期"], 0)),
        "close": pd.to_numeric(_pick(raw, ["收盘"], 9), errors="coerce"),
        "chg": pd.to_numeric(_pick(raw, ["涨跌幅"], 11), errors="coerce"),
        "pe": pd.to_numeric(_pick(raw, ["滚动市盈率"], 15), errors="coerce"),
    })
    return out.dropna(subset=["close"]).set_index("date").sort_index()


def _load_index_cache(symbol):
    data, ts = _load_cache(f"index_{symbol}")
    if data is not None:
        return data, ts, False
    if CACHE_DIR.exists():
        legacy = sorted(CACHE_DIR.glob(f"index_{symbol}_{_START}_*.json"))
        if legacy:
            try:
                obj = json.loads(legacy[-1].read_text(encoding="utf-8"))
                return _deserialize_cache_value(obj.get("payload")), obj.get("fetched_at"), True
            except Exception:
                pass
    return None, None, False


def _cleanup_legacy_index(symbol):
    if not CACHE_DIR.exists():
        return
    for ext in ("json", "pkl"):
        for old in CACHE_DIR.glob(f"index_{symbol}_{_START}_*.{ext}"):
            try:
                old.unlink()
            except OSError:
                pass


def index_history(symbol, start=_START, end=None, force=False):
    """中证指数历史日线，返回 date/close/chg/pe 四列，按日期升序（支持增量缓存）。"""
    end = end or _end()
    today_iso = date.today().isoformat()
    key = f"index_{symbol}"
    base, ts, migrated = _load_index_cache(symbol)

    def _slice(df):
        return df.loc[pd.Timestamp(start):pd.Timestamp(end)]

    if base is not None and len(base) > 0 and start >= _START and not force:
        if end < _end() and base.index[-1] >= pd.Timestamp(end):
            return _slice(base)
        if _fresh(ts, INDEX_TTL) and (ts or "")[:10] == today_iso:
            if migrated:
                _save_cache(key, base)
                _cleanup_legacy_index(symbol)
            return _slice(base)

    is_inc = (base is not None and len(base) >= 100 and start >= _START and not force)
    if is_inc:
        overlap_start = (base.index[-1].date() - timedelta(days=14)).strftime("%Y%m%d")
        fetch_start = max(start, overlap_start)
    else:
        fetch_start = start

    import akshare as ak
    raw, err = _retry(lambda: ak.index_hist_csindex(symbol=symbol, start_date=fetch_start, end_date=end))
    if err is not None:
        if base is not None and len(base) > 0 and start >= _START:
            mark_stale(key)
            return _slice(base)
        raise err

    parsed = _parse_csindex(raw)
    if is_inc:
        if len(parsed) > 0:
            out = pd.concat([base, parsed])
            out = out[~out.index.duplicated(keep="last")].sort_index()
        else:
            out = base
    else:
        out = parsed

    if len(out) > 0 and (is_inc or start <= _START):
        _save_cache(key, out)
        _cleanup_legacy_index(symbol)
    return _slice(out)


def bond_10y(force=False):
    """中国 10 年期国债收益率日度序列（东方财富）。"""
    key = "bond_10y"
    data, ts = _load_cache(key)
    if data is not None and not force and _fresh(ts, INDEX_TTL):
        return data

    import akshare as ak
    raw, err = _retry(ak.bond_zh_us_yield_em)
    if err is not None:
        if data is not None:
            mark_stale(key)
            return data
        raise err
    s = pd.Series(
        pd.to_numeric(_pick(raw, ["中国10年"], 3), errors="coerce").values,
        index=pd.to_datetime(_pick(raw, ["日期"], 0)),
    ).dropna().sort_index()
    _save_cache(key, s)
    return s


def bond_10y_latest(force=False):
    """仅取最新中国 10 年期国债收益率（单页直连，~0.3s；比全历史 19 页快 20 倍）。"""
    key = "bond_10y_latest"
    data, ts = _load_cache(key)
    if data is not None and not force and _fresh(ts, INDEX_TTL):
        return float(data)
    if not force:
        full_s, full_ts = _load_cache("bond_10y")
        if full_s is not None and len(full_s) and _fresh(full_ts, INDEX_TTL):
            val = float(full_s.iloc[-1])
            _save_cache(key, val)
            return val
    try:
        val = safeio.fetch_bond_10y_latest(timeout=10)
        _save_cache(key, val)
        return val
    except Exception:
        pass
    try:
        import akshare as ak
        start_s = (date.today() - timedelta(days=30)).strftime("%Y%m%d")
        raw, err = _retry(lambda: ak.bond_zh_us_yield_em(start_date=start_s))
        if err is None and raw is not None and len(raw):
            s = pd.to_numeric(_pick(raw, ["中国10年"], 3), errors="coerce").dropna()
            if len(s):
                val = float(s.iloc[-1])
                _save_cache(key, val)
                return val
    except Exception:
        pass
    if data is not None:
        mark_stale(key)
        return float(data)
    return float(bond_10y(force=force).iloc[-1])


def div_yield_series(force=False):
    """用 全收益(H00922)/价格(000922) 比值反推中证红利历史股息率(%)。"""
    key = "div_yield"
    data, ts = _load_cache(key)
    if data is not None and not force and _fresh(ts, INDEX_TTL):
        return data

    full = index_history("H00922")["close"]
    price = index_history("000922")["close"]
    idx = full.index.intersection(price.index)
    price_pos = price.loc[idx].where(price.loc[idx] > 0)
    ratio = (full.loc[idx] / price_pos).dropna()
    s = ((ratio / ratio.shift(250) - 1) * 100).dropna()
    _save_cache(key, s)
    return s


def fund_nav_series(code, force=False):
    """基金历史单位净值或全球标的收盘价，返回 date/nav/chg 三列，按日期升序。"""
    code = safeio.normalize_asset_code(code)
    safe_key = re.sub(r"[^A-Za-z0-9_.-]", "_", code)
    key = f"fund_nav_{safe_key}"
    data, ts = _load_cache(key)
    if data is not None and not force:
        last = data.index[-1].date().isoformat() if len(data) else ""
        ttl = NAV_TTL_TODAY if (safeio.is_cn_fund_code(code) and last == date.today().isoformat()) else NAV_TTL
        if _fresh(ts, ttl):
            return data

    if not safeio.is_cn_fund_code(code):
        try:
            rows = safeio.fetch_global_ticker_history(code, page_size=250, timeout=10)
        except Exception as e:
            if data is not None:
                mark_stale(f"global_{code}")
                return data
            raise e
        if not rows:
            if data is not None:
                mark_stale(f"global_{code}")
                return data
            raise ValueError(f"标的 {code} 无可用行情数据")
        df = pd.DataFrame(rows, columns=["date", "nav"])
        df["date"] = pd.to_datetime(df["date"])
        df["nav"] = pd.to_numeric(df["nav"], errors="coerce")
        df = df.dropna(subset=["nav"]).set_index("date").sort_index()
        df["chg"] = df["nav"].pct_change() * 100.0
        _save_cache(key, df)
        return df

    import akshare as ak
    with _MINI_RACER_LOCK:
        raw, err = _retry(lambda: ak.fund_open_fund_info_em(symbol=code, indicator="单位净值走势"))
    if err is not None:
        if data is not None:
            return data
        raise err
    df = pd.DataFrame({
        "date": pd.to_datetime(raw.iloc[:, 0]),
        "nav": pd.to_numeric(raw.iloc[:, 1], errors="coerce"),
        "chg": pd.to_numeric(raw.iloc[:, 2], errors="coerce"),
    }).dropna(subset=["nav"]).set_index("date").sort_index()
    _save_cache(key, df)
    return df


def _fund_nav_recent(code, force=False):
    """优先走纯 JSON 轻量接口获取近 20 个交易日净值/收盘价（线程安全，不触发 py_mini_racer）。"""
    code = safeio.normalize_asset_code(code)
    safe_key = re.sub(r"[^A-Za-z0-9_.-]", "_", code)
    key = f"fund_nav_recent_{safe_key}"
    data, ts = _load_cache(key)
    if data is not None and not force:
        last = data[-1][0] if data else ""
        ttl = NAV_TTL_TODAY if (safeio.is_cn_fund_code(code) and last == date.today().isoformat()) else NAV_TTL
        if _fresh(ts, ttl):
            return data
    try:
        rows = safeio.fetch_fund_lsjz(code, page_size=20, timeout=8)
        if rows:
            _save_cache(key, rows)
            return rows
    except Exception:
        pass
    return data


def fund_nav_pair(code, force=False):
    """最近两个交易日的净值：(今日净值, 昨日净值, 今日日期, 昨日日期)。新基金仅 1 天净值时退化为同日。"""
    recent = _fund_nav_recent(code, force=force)
    if recent and len(recent) >= 2:
        (d0, n0), (d1, n1) = recent[-2], recent[-1]
        return float(n1), float(n0), d1, d0
    if recent and len(recent) == 1:
        d1, n1 = recent[-1]
        return float(n1), float(n1), d1, d1
    df = fund_nav_series(code, force=force)
    if df.empty:
        raise ValueError(f"基金 {code} 无可用净值数据")
    if len(df) == 1:
        n1 = float(df.iloc[-1, 0])
        d1 = df.index[-1].date().isoformat()
        return n1, n1, d1, d1
    return (float(df.iloc[-1, 0]), float(df.iloc[-2, 0]),
            df.index[-1].date().isoformat(), df.index[-2].date().isoformat())


def fund_latest_nav(code, force=False):
    recent = _fund_nav_recent(code, force=force)
    if recent:
        return float(recent[-1][1])
    return float(fund_nav_series(code, force=force).iloc[-1, 0])


def fund_nav_since(code, day_iso):
    """指定日期（含）之后第一个交易日的净值：(nav, date)；没有则 (None, None)。"""
    recent = _fund_nav_recent(code)
    if recent and recent[0][0] <= day_iso:
        for d, n in recent:
            if d >= day_iso:
                return float(n), date.fromisoformat(d)
        return None, None
    df = fund_nav_series(code)
    sub = df[df.index >= pd.Timestamp(day_iso)]
    if sub.empty:
        return None, None
    return float(sub.iloc[0, 0]), sub.index[0].date()


def pct_of(series, value, min_samples=0):
    s = pd.Series(series).dropna()
    if len(s) < min_samples:
        return None
    return float((s < value).mean() * 100)


def k_multiple(pct, bands):
    if pct is None:
        return 1.0
    for upper, k in bands:
        if pct < upper:
            return k
    return bands[-1][1]


def cape_guardrail(hs_df, window=2430, smooth_days=750):
    """用 3 年平滑盈利估算 CAPE 护栏，识别「盈利骤降推高 TTM PE」的误判。"""
    df = hs_df[["close", "pe"]].dropna()
    df = df[df["pe"] > 0]
    if len(df) < smooth_days + 250:
        return None
    eps = df["close"] / df["pe"]
    eps_smooth = eps.rolling(smooth_days, min_periods=smooth_days).mean()
    cape = (df["close"] / eps_smooth).dropna()
    pe_sub = df["pe"].loc[cape.index]
    pe_win = pe_sub.iloc[-min(window, len(pe_sub)):]
    cape_win = cape.iloc[-min(window, len(cape)):]
    pe_now = float(pe_sub.iloc[-1])
    cape_now = float(cape.iloc[-1])
    pe_pct = pct_of(pe_win, pe_now)
    cape_pct = pct_of(cape_win, cape_now)
    eps_yoy = float((eps.iloc[-1] / eps.iloc[-250] - 1) * 100) if len(eps) > 250 else None
    warn = bool(pe_pct is not None and cape_pct is not None and pe_pct > 80 and cape_pct < 60)
    return {
        "pe_pct": round(pe_pct, 1) if pe_pct is not None else None,
        "cape": round(cape_now, 2),
        "cape_pct": round(cape_pct, 1) if cape_pct is not None else None,
        "eps_yoy": round(eps_yoy, 1) if eps_yoy is not None else None,
        "warn": warn,
    }


def decision_signal(pe, day=20, today=None, window=2430):
    """定投前决策日（每月 day 日或之前最后一个交易日）的 PE 分位。"""
    pe = pe.dropna()
    today = pd.Timestamp(today) if today is not None else pd.Timestamp.today()
    anchor = today.normalize()
    if anchor.day < day:
        prev_m = anchor.replace(day=1) - pd.Timedelta(days=1)
        last_d = calendar.monthrange(prev_m.year, prev_m.month)[1]
        anchor = prev_m.replace(day=min(day, last_d))
    else:
        last_d = calendar.monthrange(anchor.year, anchor.month)[1]
        anchor = anchor.replace(day=min(day, last_d))
    sub = pe.loc[:anchor]
    if sub.empty:
        return None
    d, v = sub.index[-1], float(sub.iloc[-1])
    hist = pe.loc[:d].iloc[-(window + 1):-1]
    if len(hist) < 500:
        return None
    return {
        "as_of": d.strftime("%Y-%m-%d"),
        "pe": round(v, 2),
        "pct": round(float((hist < v).mean() * 100), 1),
    }


def irr(cashflows):
    """现金流 [(date, amount)] 的年化 IRR，负数=投入。"""
    if not cashflows or len(cashflows) < 2:
        return None
    cfs = sorted(cashflows, key=lambda x: x[0])
    t0 = cfs[0][0]
    if (cfs[-1][0] - t0).days <= 0:
        return None

    def npv(r):
        if r <= -1.0:
            return None
        total = 0.0
        try:
            for d, a in cfs:
                exp = (d - t0).days / 365.25
                total += float(a) / ((1.0 + r) ** exp)
        except (OverflowError, ZeroDivisionError, ValueError):
            return None
        if not (total == total) or total in (float("inf"), float("-inf")):
            return None
        return total

    hi = 10.0
    v_hi = npv(hi)
    if v_hi is None or v_hi > 0:
        return None
    lo = None
    for cand in (-0.95, -0.99):
        v = npv(cand)
        if v is not None and v >= 0:
            lo = cand
            break
    if lo is None:
        return None
    for _ in range(300):
        mid = (lo + hi) / 2.0
        vm = npv(mid)
        if vm is None:
            return None
        if vm > 0:
            lo = mid
        else:
            hi = mid
    return (lo + hi) / 2.0
