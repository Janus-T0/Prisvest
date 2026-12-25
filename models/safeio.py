# -*- coding: utf-8 -*-
"""原子写 JSON：同目录临时文件 + fsync + os.replace + 线程/跨进程文件锁，避免写到一半或并发覆盖。"""
from contextlib import contextmanager
import calendar
import hashlib
import json
import math
import os
import re
import shutil
import sys
import tempfile
import threading
import time
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from datetime import date, datetime, timedelta
from pathlib import Path

_PATH_LOCKS_GUARD = threading.Lock()
_PATH_LOCKS = {}
_LOCK_DEPTH = threading.local()


def _lock_file_path(path):
    try:
        resolved = str(Path(path).resolve())
    except OSError:
        resolved = os.path.abspath(str(path))
    key = resolved.lower() if os.name == "nt" else resolved
    digest = hashlib.sha256(key.encode("utf-8")).hexdigest()[:20]
    lock_dir = Path(tempfile.gettempdir()) / "prisvest_locks"
    lock_dir.mkdir(parents=True, exist_ok=True)
    return str(lock_dir / f"{digest}.lock")


def _get_thread_lock(lock_key):
    with _PATH_LOCKS_GUARD:
        lk = _PATH_LOCKS.get(lock_key)
        if lk is None:
            lk = threading.RLock()
            _PATH_LOCKS[lock_key] = lk
        return lk


@contextmanager
def file_lock(path, timeout=15.0):
    """线程可重入 + 跨进程文件锁（锁文件置于系统临时目录，不污染 OneDrive）。"""
    lock_path = _lock_file_path(path)
    tlock = _get_thread_lock(lock_path)
    depths = getattr(_LOCK_DEPTH, "counts", None)
    if depths is None:
        depths = {}
        _LOCK_DEPTH.counts = depths

    with tlock:
        depth = depths.get(lock_path, 0)
        if depth > 0:
            depths[lock_path] = depth + 1
            try:
                yield
            finally:
                depths[lock_path] -= 1
            return

        fh = None
        locked = False
        deadline = time.monotonic() + max(0.1, float(timeout))
        try:
            fh = open(lock_path, "a+b")
            fh.seek(0, os.SEEK_END)
            if fh.tell() == 0:
                fh.write(b"\0")
                fh.flush()
            while True:
                try:
                    fh.seek(0)
                    if os.name == "nt":
                        import msvcrt
                        msvcrt.locking(fh.fileno(), msvcrt.LK_NBLCK, 1)
                    else:
                        import fcntl
                        fcntl.flock(fh.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
                    locked = True
                    break
                except OSError:
                    if time.monotonic() >= deadline:
                        raise TimeoutError(f"等待文件锁超时: {path}")
                    time.sleep(0.02)
            depths[lock_path] = 1
            yield
        finally:
            if locked:
                depths.pop(lock_path, None)
                try:
                    fh.seek(0)
                    if os.name == "nt":
                        import msvcrt
                        msvcrt.locking(fh.fileno(), msvcrt.LK_UNLCK, 1)
                    else:
                        import fcntl
                        fcntl.flock(fh.fileno(), fcntl.LOCK_UN)
                except OSError:
                    pass
            if fh is not None:
                try:
                    fh.close()
                except OSError:
                    pass


def _backup_dir():
    local = os.environ.get("LOCALAPPDATA") or str(Path.home() / "AppData" / "Local")
    return Path(local) / "FinanceModel" / "backups"


def _is_temp_path(path):
    try:
        p = Path(path).resolve()
        tmp = Path(tempfile.gettempdir()).resolve()
        return tmp == p or tmp in p.parents
    except OSError:
        return False


def _backup_existing(path, backup_dir=None, keep=14):
    """每日一次滚动备份原文件到 %LOCALAPPDATA%\\FinanceModel\\backups（跳过临时目录）。"""
    path = Path(path)
    if not path.exists():
        return
    if backup_dir is None and _is_temp_path(path):
        return
    try:
        bdir = Path(backup_dir) if backup_dir is not None else _backup_dir()
        bdir.mkdir(parents=True, exist_ok=True)
        stamp = date.today().strftime("%Y%m%d")
        dest = bdir / f"{path.stem}_{stamp}{path.suffix}"
        if not dest.exists():
            shutil.copy2(path, dest)
        bak_re = re.compile(rf"^{re.escape(path.stem)}_\d{{8}}{re.escape(path.suffix)}$")
        olds = sorted(p for p in bdir.iterdir() if p.is_file() and bak_re.match(p.name))
        for old in olds[:-keep]:
            try:
                old.unlink()
            except OSError:
                pass
    except OSError:
        pass


def _replace_with_retry(src, dst, retries=10, delay=0.05):
    """兼容 OneDrive/杀毒软件瞬时占用，对 os.replace 的 PermissionError 做短间隔重试。"""
    for i in range(retries):
        try:
            os.replace(src, dst)
            return
        except PermissionError:
            if i == retries - 1:
                raise
            time.sleep(delay * (i + 1))


def atomic_write_json(path, data, *, indent=2, ensure_ascii=False, backup=True):
    """持文件锁先写同目录唯一临时文件，再原子替换目标文件。"""
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    with file_lock(path):
        fd, tmp_name = tempfile.mkstemp(
            prefix=path.name + ".", suffix=".tmp", dir=str(path.parent)
        )
        try:
            with os.fdopen(fd, "w", encoding="utf-8", newline="\n") as f:
                json.dump(data, f, ensure_ascii=ensure_ascii, indent=indent, allow_nan=False)
                f.write("\n")
                f.flush()
                os.fsync(f.fileno())
            if backup:
                _backup_existing(path)
            _replace_with_retry(tmp_name, path)
            tmp_name = None
        finally:
            if tmp_name:
                try:
                    os.unlink(tmp_name)
                except OSError:
                    pass


def asset_category(a):
    """统一资产分类口径：equity / bond / cash / gold / other。"""
    cat = (a.get("category") or "").strip().lower()
    if cat in ("equity", "bond", "cash", "gold", "other"):
        return cat
    k = (a.get("key") or "").strip().lower()
    name = (a.get("name") or "").strip()
    if k in ("hs300", "dividend", "overseas", "equity") or name in ("沪深300", "中证红利"):
        return "equity"
    if k == "bond" or name == "债券基金":
        return "bond"
    if k == "cash" or name in ("现金/余额宝", "现金/货币基金", "现金/应急金"):
        return "cash"
    return "other"


def compute_equity_pct(assets, cfg=None):
    """统一权益占比口径：有 5 类 allocation 时按总资产占比，否则回退股+债 2 类占比。"""
    eq = sum(float(x.get("value") or 0) for x in assets if asset_category(x) == "equity")
    alloc = ((cfg or {}).get("targets") or {}).get("allocation")
    if isinstance(alloc, dict) and alloc:
        total = sum(float(x.get("value") or 0) for x in assets)
        return round(eq / total * 100, 1) if total > 0 else None
    bond = sum(float(x.get("value") or 0) for x in assets if asset_category(x) == "bond")
    return round(eq / (eq + bond) * 100, 1) if (eq + bond) > 0 else None


def parse_iso_date_prefix(s):
    """解析 YYYY-MM 或 YYYY-MM-DD 字符串为 date；空或非法返回 None。"""
    if not s:
        return None
    txt = str(s).strip()
    if not txt:
        return None
    try:
        if len(txt) == 7 and txt[4] == "-":
            return date.fromisoformat(txt + "-01")
        return date.fromisoformat(txt[:10])
    except ValueError:
        return None


def resolve_with_example(path):
    """若目标文件存在则返回其路径，否则回退到同目录 *.example.*、打包内置副本或源码仓库示例。"""
    p = Path(path)
    if p.exists():
        return p
    ex = p.with_name(f"{p.stem}.example{p.suffix}")
    if ex.exists():
        return ex
    if getattr(sys, "frozen", False) and hasattr(sys, "_MEIPASS"):
        meipass = Path(sys._MEIPASS)
        for cand in (
            meipass / ex.name,
            meipass / p.parent.name / ex.name,
            meipass / p.parent.name / p.name,
            meipass / p.name,
        ):
            if cand.exists():
                return cand
    else:
        code_root = Path(__file__).resolve().parent.parent
        for cand in (
            code_root / ex.name,
            code_root / p.parent.name / ex.name,
        ):
            if cand.exists():
                return cand
    return p


def load_json_with_example(path, default=None):
    """读取 JSON；缺失时自动回退到同目录 *.example.* 文件。"""
    p = resolve_with_example(path)
    if p.exists():
        return json.loads(p.read_text(encoding="utf-8"))
    if default is not None:
        return default
    raise FileNotFoundError(f"配置文件缺失: {path}")


def _fi_age_for(target, fi_base, annual_save, repay, rate, start_age, end_age):
    if not target:
        return None
    b = float(fi_base)
    for a in range(start_age, end_age):
        save = annual_save - (repay if a == start_age else 0.0)
        b = (b + save) * (1.0 + rate)
        if b >= target:
            return a + 1
    return None


DEFAULT_PREFERENCES = {
    "goal_mode": "none",  # "none" | "custom" | "fire"
    "custom_goal_name": "储蓄目标",
    "custom_goal_amount": 500000,
    "modules": {
        "action_plan": True,
        "rebalance_hint": True,
        "valuation_ref": False,
        "badges": False,
        "projection": False,
        "post_fi": False,
        "scenarios": False,
        "stress_test": False,
        "strategy_notes": False,
    },
    "strategy_memo": "",
    "nav_order": ["invest", "books"],
    "enable_invest": True,
}


def normalize_preferences(cfg):
    """安全补齐 preferences 字段，向后兼容旧 config.json。"""
    raw = ((cfg or {}).get("preferences") or {}) if isinstance(cfg, dict) else {}
    mode = str(raw.get("goal_mode") or DEFAULT_PREFERENCES["goal_mode"]).strip().lower()
    if mode not in ("none", "custom", "fire"):
        mode = "none"
    name = str(raw.get("custom_goal_name") or "").strip()[:40] or DEFAULT_PREFERENCES["custom_goal_name"]
    try:
        amt = float(raw.get("custom_goal_amount", DEFAULT_PREFERENCES["custom_goal_amount"]))
        if not math.isfinite(amt) or amt < 0:
            amt = float(DEFAULT_PREFERENCES["custom_goal_amount"])
    except (TypeError, ValueError):
        amt = float(DEFAULT_PREFERENCES["custom_goal_amount"])
    raw_mods = raw.get("modules") if isinstance(raw.get("modules"), dict) else {}
    mods = {}
    for k, dv in DEFAULT_PREFERENCES["modules"].items():
        mods[k] = bool(raw_mods[k]) if k in raw_mods else dv
    memo = str(raw.get("strategy_memo") or "")[:2000]
    raw_order = raw.get("nav_order")
    if isinstance(raw_order, list) and len(raw_order) == 2 and set(raw_order) == {"invest", "books"}:
        nav_order = [str(raw_order[0]), str(raw_order[1])]
    else:
        nav_order = list(DEFAULT_PREFERENCES["nav_order"])
    enable_invest = bool(raw["enable_invest"]) if "enable_invest" in raw else True
    return {
        "goal_mode": mode,
        "custom_goal_name": name,
        "custom_goal_amount": round(amt, 2),
        "modules": mods,
        "strategy_memo": memo,
        "nav_order": nav_order,
        "enable_invest": enable_invest,
    }


def recompute_fi_derived(data, cfg):
    """由原始参数（config.fi + 近12月记账实际 + hero.fi_base）统一重算全部 FI 与目标派生字段。"""
    prefs = normalize_preferences(cfg)
    hero_init = data.setdefault("hero", {})
    hero_init["goal_mode"] = prefs["goal_mode"]
    hero_init["custom_goal_name"] = prefs["custom_goal_name"]
    hero_init["custom_goal_amount"] = prefs["custom_goal_amount"]
    fi = (cfg or {}).get("fi") or {}
    if not fi:
        return
    ca = data.get("cashflow_actual") or {}
    use_actual = (
        fi.get("baseline_mode") == "actual_12m"
        and (ca.get("months") or 0) >= 6
        and float(ca.get("annualized_salary") or 0) > 0
        and float(ca.get("annualized_expense") or 0) > 0
    )
    if use_actual:
        annual_income = float(ca["annualized_salary"])
        base_spend = float(ca["annualized_expense"])
        cf_source = "actual_12m"
        repay_off = float(ca.get("repay_offset_total") or 0)
        cf_label = (f"记账实际 · 近 {ca['months']} 月（纯工资 / 扣报销与回款净消费）"
                    if repay_off > 0 else f"记账实际 · 近 {ca['months']} 月（纯工资 / 扣报销净消费）")
    else:
        base_spend = float(fi.get("base_spend", 60000))
        annual_income = float(fi.get("annual_income", (data.get("cashflow") or {}).get("income", 120000)))
        cf_source = "budget"
        cf_label = "预算基线 · 年度"

    medical = float(fi.get("medical_annual", 0))
    spend_fi = round(base_spend + medical)
    annual_save = round(annual_income - base_spend)
    inf = float(fi.get("inflation", 0.025))
    if not math.isfinite(inf) or inf <= -0.99:
        inf = 0.025
    wr35 = float(fi.get("primary_wr", 0.035) or 0.035)
    if not math.isfinite(wr35) or wr35 <= 0:
        wr35 = 0.035
    wr40 = float(fi.get("dynamic_wr", 0.04) or 0.04)
    if not math.isfinite(wr40) or wr40 <= 0:
        wr40 = 0.04
    fi_target = round(spend_fi / wr35)
    fi_target_40 = round(spend_fi / wr40)
    rate = float(fi.get("real_return_rate", 0.036))
    repay = float(fi.get("repay_first_year", fi.get("repay_2027", 0)))

    prj = data.setdefault("projection", {})
    start_age = int(prj.get("start_age", 25))
    hero = data.setdefault("hero", {})
    fi_base = float(hero.get("fi_base", prj.get("balance", 0)))

    age35 = _fi_age_for(fi_target, fi_base, annual_save, repay, rate, start_age, 75)
    end_age = max(start_age + 1, 55, min(65, (age35 + 2) if (age35 and age35 > 53) else 55))
    years_to_fi = max(1, (age35 or end_age) - start_age)
    fi_target_nominal = round(fi_target * ((1.0 + inf) ** years_to_fi))

    data["cashflow"] = {
        "income": round(annual_income),
        "spend": round(base_spend),
        "save": annual_save,
        "source": cf_source,
        "label": cf_label,
        "reimbursement": round(float(ca.get("reimbursement_total") or 0), 2),
        "repay_offset": round(float(ca.get("repay_offset_total") or 0), 2),
    }
    hero["spend_fi"] = spend_fi
    hero["medical_annual"] = round(medical)
    hero["inflation"] = inf
    hero["fi_target"] = fi_target
    hero["fi_target_40"] = fi_target_40
    hero["fi_target_nominal"] = fi_target_nominal

    prj["start_age"] = start_age
    prj["end_age"] = end_age
    prj["balance"] = round(fi_base)
    prj["annual_save"] = max(0, annual_save)
    prj["repay_first_year"] = round(repay)
    prj["rate"] = rate

    milestone_save = max(0, annual_save)
    med_suffix = "（含医保）" if medical > 0 else ""
    data["milestones"] = [
        {"name": "阶段一 · 25×年储蓄", "target": round(milestone_save * 25)},
        {"name": f"阶段二 · 4% 提款目标{med_suffix}", "target": fi_target_40},
        {"name": f"主目标 · 3.5% 安全提款{med_suffix}", "target": fi_target},
    ]

    if "scenario_nominal_rates" in cfg:
        cfg["scenario_rates"] = [
            round((1.0 + float(r)) / (1.0 + inf) - 1.0, 4)
            for r in cfg["scenario_nominal_rates"]
        ]
    cfg.setdefault("post_fi", {})["start_age"] = age35 or max(start_age, 45)


def format_signal_note(sig):
    """按当前权益占比与目标动态生成信号说明，返回更新后的 note 或 None。"""
    if not sig:
        return None
    eq = sig.get("equity_pct")
    target = sig.get("target_pct")
    if eq is None or target is None:
        return None
    buy_txt = "按既定计划固定金额定投。"
    gap = round(target - eq, 1)
    if gap >= 1:
        note = f"{buy_txt}权益低配 {gap}pp，暂停债券定投，靠新增资金回补。"
    elif gap <= -1:
        note = f"{buy_txt}权益超配 {abs(gap)}pp，后续新增资金优先补债券。"
    else:
        note = f"{buy_txt}权益 {eq}% 接近目标 {target}%，按计划定投。"
    sig["note"] = note
    return note


def _http_read_capped(req, timeout=8, max_bytes=2 * 1024 * 1024):
    """带显式 close 与响应体积上限的 urlopen 读取。"""
    resp = urllib.request.urlopen(req, timeout=timeout)
    try:
        data = resp.read(max_bytes + 1)
    finally:
        close = getattr(resp, "close", None)
        if callable(close):
            close()
    if len(data) > max_bytes:
        raise ValueError("远程响应体积超过上限")
    return data


def last_scheduled(today_d, day):
    """最近一个已到期的“每月 day 号”（可能落在上个月），短月份自动夹紧到月末。"""
    day_i = max(1, min(31, int(day)))
    if today_d.day >= day_i:
        last_d = calendar.monthrange(today_d.year, today_d.month)[1]
        return today_d.replace(day=min(day_i, last_d))
    prev = today_d.replace(day=1) - timedelta(days=1)
    last_d = calendar.monthrange(prev.year, prev.month)[1]
    return prev.replace(day=min(day_i, last_d))


def compute_lot_yesterday_pnl(a, n1, n0, d0):
    """按 lots 买入基准重算昨日收益并修剪过期 lots（原地更新 a['lots']）。"""
    total_shares = float(a.get("shares") or 0)
    lots = [
        l for l in (a.get("lots") or [])
        if l.get("date") and l["date"] >= d0 and l.get("shares") and l.get("nav")
    ]
    if lots:
        a["lots"] = lots
    else:
        a.pop("lots", None)
    lot_shares = sum(float(l["shares"]) for l in lots)
    pnl = (total_shares - lot_shares) * (n1 - n0)
    for l in lots:
        if l["date"] == d0 and l.get("amount") is not None:
            pnl += float(l["shares"]) * n1 - float(l["amount"])
        else:
            pnl += float(l["shares"]) * (n1 - float(l["nav"]))
    return pnl


def estimate_asset_value(a, quotes):
    """盘中参考市值：已确认份额按指数涨跌估算，在途按本金。不写回权威 value。"""
    shares = float(a.get("shares") or 0)
    nav = a.get("nav")
    nav_idx = a.get("nav_index")
    idx = a.get("index")
    pending = float(a.get("pending") or 0)
    if shares and nav and nav_idx and idx and quotes.get(idx) and nav_idx > 0:
        return round(shares * float(nav) * float(quotes[idx]) / float(nav_idx) + pending, 2)
    return a.get("value")


def fetch_fund_lsjz(code, page_size=20, timeout=8):
    """纯标准库抓取东财基金净值列表，返回按日期升序 [(fsrq_iso, nav_float), ...]。"""
    code_s = str(code or "").strip()
    if not re.fullmatch(r"\d{6}", code_s):
        raise ValueError("基金代码必须为 6 位数字")
    url = f"https://api.fund.eastmoney.com/f10/lsjz?fundCode={code_s}&pageIndex=1&pageSize={page_size}"
    req = urllib.request.Request(
        url, headers={"Referer": "http://fundf10.eastmoney.com/", "User-Agent": "Mozilla/5.0"}
    )
    j = json.loads(_http_read_capped(req, timeout=timeout).decode("utf-8"))
    rows = []
    for r in (j.get("Data") or {}).get("LSJZList") or []:
        d, v = r.get("FSRQ"), r.get("DWJZ")
        if d and v not in (None, ""):
            try:
                fv = float(v)
            except (TypeError, ValueError):
                continue
            if math.isfinite(fv):
                rows.append((str(d)[:10], fv))
    rows.sort(key=lambda x: x[0])
    return rows


def fetch_tencent_quotes(codes, timeout=10):
    """纯标准库抓取腾讯实时行情，返回 {code: (close_float, chg_float)}。"""
    valid = [str(c).strip() for c in (codes or []) if re.fullmatch(r"[A-Za-z0-9_]{2,20}", str(c).strip())]
    if not valid:
        return {}
    url = "https://qt.gtimg.cn/q=" + ",".join(valid)
    req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"})
    raw = _http_read_capped(req, timeout=timeout).decode("gbk", errors="replace")
    out = {}
    for line in raw.strip().split("\n"):
        if "=" not in line:
            continue
        k, v = line.split("=", 1)
        p = v.strip().strip(";").strip('"').split("~")
        if len(p) > 32 and p[3]:
            try:
                close_v = float(p[3])
                if not math.isfinite(close_v):
                    continue
                chg_raw = str(p[32]).strip()
                chg_v = float(chg_raw) if chg_raw else 0.0
                if not math.isfinite(chg_v):
                    chg_v = 0.0
            except (TypeError, ValueError):
                continue
            out[k.strip().replace("v_", "")] = (close_v, chg_v)
    return out


def fetch_bond_10y_latest(timeout=8):
    """纯标准库单页抓取最新中国 10 年期国债收益率。"""
    url = (
        "https://datacenter.eastmoney.com/api/data/get"
        "?type=RPTA_WEB_TREASURYYIELD&sty=SOLAR_DATE,EMM00166466"
        "&st=SOLAR_DATE&sr=-1&p=1&ps=10&token=894050c76af8597a853f5b408b759f5d"
    )
    req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"})
    j = json.loads(_http_read_capped(req, timeout=timeout).decode("utf-8"))
    for row in (j.get("result") or {}).get("data") or []:
        v = row.get("EMM00166466")
        if v is not None and str(v).strip() != "":
            try:
                fv = float(v)
            except (TypeError, ValueError):
                continue
            if math.isfinite(fv):
                return fv
    raise ValueError("10Y 国债数据为空")


def infer_fund_meta(name, ftype=""):
    """根据基金简称与类型推断 category / key / index（纯函数）。"""
    s = f"{name or ''} {ftype or ''}".upper()
    n = str(name or "")
    idx = None
    key = "equity"
    cat = "equity"

    if any(k in s for k in ("货币", "现金", "理财")):
        return {"category": "cash", "key": "cash", "index": None}
    if any(k in s for k in ("黄金", "金ETF", "上海金", "AU9999")):
        return {"category": "gold", "key": "gold", "index": None}
    if any(k in s for k in ("REIT", "基础设施")):
        return {"category": "other", "key": "other", "index": None}
    if any(k in s for k in ("债", "纯债", "短债", "国债", "政金债", "同业存单")) and not any(k in n for k in ("可转债",)):
        return {"category": "bond", "key": "bond", "index": "H11001"}

    if "沪深300" in n or ("300" in n and "沪深" in n):
        key, idx = "equity", "sh000300"
    elif "中证红利" in n or ("红利" in n and "低波" not in n and "港股" not in n):
        key, idx = "equity", "sh000922"
    elif "中证500" in n:
        key, idx = "equity", "sh000905"
    elif "上证50" in n:
        key, idx = "equity", "sh000016"
    elif any(k in s for k in ("纳斯达克", "纳指", "NASDAQ")):
        key, idx = "overseas", "usIXIC"
    elif any(k in s for k in ("标普500", "标普", "S&P")):
        key, idx = "overseas", "usINX"
    elif any(k in s for k in ("恒生", "港股", "HSI")):
        key, idx = "overseas", "hkHSI"
    elif any(k in s for k in ("QDII", "海外", "美股", "日经", "德国", "全球", "亚太")):
        key, idx = "overseas", None
    return {"category": cat, "key": key, "index": idx}


def fetch_fund_info(code, timeout=6):
    """纯标准库查询东财基金基本信息，返回简称、类型及推断的资产类别与基准指数。"""
    code_s = str(code or "").strip()
    if not re.fullmatch(r"\d{6}", code_s):
        raise ValueError("基金代码必须为 6 位数字")
    url = (
        "https://fundmobapi.eastmoney.com/FundMNewApi/FundMNBasicInformation"
        f"?product=EFund&deviceid=1&plat=Iphone&version=6.5.5&FCODE={code_s}"
    )
    req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"})
    j = json.loads(_http_read_capped(req, timeout=timeout).decode("utf-8"))
    d = j.get("Datas") or {}
    name = str(d.get("SHORTNAME") or d.get("FULLNAME") or "").strip()
    if not name:
        raise ValueError(f"未查到基金 {code_s} 的名称信息")
    ftype = str(d.get("FTYPE") or "").strip()
    meta = infer_fund_meta(name, ftype)
    fee_rate = None
    fee_rate_pct = None
    for raw_r in (d.get("RATE"), d.get("SOURCERATE")):
        s = str(raw_r or "").strip().replace("%", "").strip()
        if not s or s == "--":
            continue
        try:
            pct = float(s)
            if math.isfinite(pct) and 0.0 <= pct < 10.0:
                fee_rate_pct = round(pct, 4)
                fee_rate = round(pct / 100.0, 6)
                break
        except (TypeError, ValueError):
            continue
    return {
        "code": str(code),
        "name": name,
        "type": ftype,
        "category": meta["category"],
        "key": meta["key"],
        "index": meta["index"],
        "fee_rate": fee_rate,
        "fee_rate_pct": fee_rate_pct,
    }


def fetch_sp500_otc_limits(otc_specs, timeout=8):
    """纯标准库并发抓取场外标普500 QDII 申购状态与日限额（不拉全市场 3 万只基金表）。"""
    def _one(spec):
        code, name = spec
        try:
            url = (
                "https://fundmobapi.eastmoney.com/FundMNewApi/FundMNBasicInformation"
                f"?product=EFund&deviceid=1&plat=Iphone&version=6.5.5&FCODE={code}"
            )
            req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"})
            j = json.loads(_http_read_capped(req, timeout=timeout).decode("utf-8"))
            d = j.get("Datas") or {}
            if not d:
                return None
            try:
                lim = float(d.get("MAXSG") or 0)
            except (TypeError, ValueError):
                lim = 0.0
            return {
                "code": code,
                "name": name,
                "status": str(d.get("SGZT") or ""),
                "limit": lim,
            }
        except Exception:
            return None

    with ThreadPoolExecutor(max_workers=min(6, max(1, len(otc_specs)))) as ex:
        rows = [r for r in ex.map(_one, otc_specs) if r is not None]
    return rows


QDII_RADAR_PRESETS = {
    "sp500": {
        "name": "标普500",
        "desc": "6 只场外 QDII 限额 + 4 只场内 ETF 溢价",
        "otc": [
            ("050025", "博时标普500联接A"),
            ("161125", "易方达标普500A"),
            ("018064", "华夏标普500联接A"),
            ("017028", "国泰标普500联接A"),
            ("007721", "天弘标普500A"),
            ("017641", "摩根标普500A"),
        ],
        "etf": [
            ("sh513500", "513500", "博时标普500ETF"),
            ("sh513650", "513650", "南方标普500ETF"),
            ("sz159655", "159655", "华夏标普500ETF"),
            ("sz159612", "159612", "国泰标普500ETF"),
        ],
    },
    "nasdaq100": {
        "name": "纳指100",
        "desc": "6 只场外 QDII 限额 + 4 只场内 ETF 溢价",
        "otc": [
            ("270042", "广发纳指100A"),
            ("161130", "易方达纳指100A"),
            ("000834", "大成纳指100A"),
            ("016055", "博时纳指100A"),
            ("016532", "华夏纳指100A"),
            ("017091", "建信纳指100A"),
        ],
        "etf": [
            ("sh513100", "513100", "国泰纳指ETF"),
            ("sz159941", "159941", "广发纳指ETF"),
            ("sh513300", "513300", "华夏纳指ETF"),
            ("sz159632", "159632", "华安纳指ETF"),
        ],
    },
    "nikkei225": {
        "name": "日经225",
        "desc": "2 只场外 QDII 限额 + 4 只场内 ETF 溢价",
        "otc": [
            ("017638", "华安日经225联接A"),
            ("020712", "易方达日经225联接A"),
        ],
        "etf": [
            ("sh513520", "513520", "华夏野村日经ETF"),
            ("sh513000", "513000", "易方达日经ETF"),
            ("sh513880", "513880", "华安日经ETF"),
            ("sz159866", "159866", "工银日经ETF"),
        ],
    },
    "dax": {
        "name": "德国DAX",
        "desc": "2 只场内 ETF 溢价",
        "otc": [],
        "etf": [
            ("sh513030", "513030", "华安德国ETF"),
            ("sz159561", "159561", "嘉实德国ETF"),
        ],
    },
}


def enabled_qdii_radars(cfg):
    """返回已启用的 QDII 雷达 ID 列表（保序去重），兼容旧 enable_sp500_radar。"""
    ov = (cfg or {}).get("overseas") or {}
    raw = ov.get("radars")
    if raw is None:
        return ["sp500"] if ov.get("enable_sp500_radar") else []
    out = []
    for rid in raw:
        k = str(rid).strip().lower()
        if k in QDII_RADAR_PRESETS and k not in out:
            out.append(k)
    return out


def evaluate_qdii_radar(label, otc_rows, etf_rows, min_daily=300, max_premium_pct=1.0, checked_at=None, has_otc=True):
    """纯函数：根据场外限额与场内溢价率判定指定指数是否出现买入窗口。"""
    openable = []
    otc_hits = []
    otc_all = []
    for row in otc_rows:
        status = str(row.get("status") or "").strip()
        limit = float(row.get("limit") or 0)
        item = {"code": row["code"], "name": row["name"], "status": status or "未知", "limit": limit}
        otc_all.append(item)
        if not status or "暂停" in status or "封闭" in status:
            continue
        openable.append(item)
        if limit >= min_daily or (status == "开放申购" and limit <= 0):
            otc_hits.append(item)
    otc_all.sort(
        key=lambda x: (
            0 if ("暂停" in x["status"] or "封闭" in x["status"] or x["status"] == "未知") else 1,
            1 if (x["status"] == "开放申购" and x["limit"] <= 0) else 0,
            x["limit"],
        ),
        reverse=True,
    )
    best_otc = max(openable, key=lambda x: (1 if (x["status"] == "开放申购" and x["limit"] <= 0) else 0, x["limit"])) if openable else None

    valid_etf = sorted([r for r in etf_rows if r.get("premium_pct") is not None], key=lambda x: x["premium_pct"])
    etf_hits = [r for r in valid_etf if r["premium_pct"] <= max_premium_pct]
    best_etf = valid_etf[0] if valid_etf else None

    is_open = bool(otc_hits or etf_hits)
    if is_open:
        parts = []
        if otc_hits:
            txt = "、".join(
                f"{x['name']}({x['code']}) " + ("不限额" if (x["status"] == "开放申购" and x["limit"] <= 0) else f"≥{int(x['limit'])}元/天")
                for x in otc_hits
            )
            parts.append(f"场外达标：{txt}")
        if etf_hits:
            txt = "、".join(f"{x['name']}({x['code']}) {x['premium_pct']:+.2f}%" for x in etf_hits)
            parts.append(f"场内低溢价：{txt}（场内下单前确认实时 IOPV）")
        summary = f"{label} 出现买入窗口：" + "；".join(parts)
    else:
        parts = []
        if has_otc or otc_rows:
            parts.append(f"场外最高 {best_otc['name']} {int(best_otc['limit'])} 元/天" if best_otc else "场外全暂停")
        parts.append(f"场内最低溢价 {best_etf['name']} {best_etf['premium_pct']:+.2f}%（未含隔夜波动）" if best_etf else "场内溢价待查")
        summary = f"{label} 暂未达标（{' · '.join(parts)}）"

    return {
        "checked_at": checked_at or datetime.now().strftime("%Y-%m-%d %H:%M"),
        "open": is_open,
        "has_otc": bool(has_otc),
        "min_daily": min_daily,
        "max_premium_pct": max_premium_pct,
        "otc_hits": otc_hits,
        "etf_hits": etf_hits,
        "otc_all": otc_all,
        "etf_all": valid_etf,
        "best_otc": best_otc,
        "best_etf": best_etf,
        "summary": summary,
    }


def fetch_qdii_radar(radar_id, min_daily=300, max_premium_pct=1.0, timeout=8):
    """纯标准库并发抓取指定预设 QDII 雷达的场外限额与场内 ETF 溢价率。"""
    spec = QDII_RADAR_PRESETS.get(radar_id)
    if not spec:
        raise ValueError(f"未知雷达预设: {radar_id}")
    otc_specs = spec.get("otc") or []
    etf_specs = spec.get("etf") or []

    def _fetch_otc():
        if not otc_specs:
            return []
        try:
            return fetch_sp500_otc_limits(otc_specs, timeout=timeout)
        except Exception:
            return []

    def _fetch_etfs():
        if not etf_specs:
            return []
        rows = []
        try:
            with ThreadPoolExecutor(max_workers=min(5, len(etf_specs) + 1)) as ex:
                q_fut = ex.submit(fetch_tencent_quotes, [q for q, _, _ in etf_specs], timeout)
                ls_futs = {fcode: ex.submit(fetch_fund_lsjz, fcode, 1, timeout) for _, fcode, _ in etf_specs}
                quotes = q_fut.result()
                for qcode, fcode, name in etf_specs:
                    px = (quotes.get(qcode) or (None,))[0]
                    if not px:
                        continue
                    try:
                        ls = ls_futs[fcode].result()
                    except Exception:
                        continue
                    if ls:
                        nav_date, nav = ls[-1]
                        if nav > 0:
                            rows.append({
                                "code": fcode,
                                "name": name,
                                "price": round(px, 4),
                                "nav": round(nav, 4),
                                "nav_date": nav_date,
                                "premium_pct": round((px / nav - 1) * 100, 2),
                            })
        except Exception:
            pass
        return rows

    with ThreadPoolExecutor(max_workers=2) as ex:
        otc_fut = ex.submit(_fetch_otc)
        etf_fut = ex.submit(_fetch_etfs)
        otc_rows = otc_fut.result()
        etf_rows = etf_fut.result()

    res = evaluate_qdii_radar(
        spec["name"], otc_rows, etf_rows,
        min_daily=min_daily, max_premium_pct=max_premium_pct,
        has_otc=bool(otc_specs),
    )
    res["id"] = radar_id
    res["name"] = spec["name"]
    return res
