# -*- coding: utf-8 -*-
"""记账核心：入库、自动分类、查重、汇总。"""
import copy
import hashlib
import json
import math
import os
import re
import shutil
import statistics
import sys
import tempfile
import threading
import time
import uuid
from collections import Counter
from datetime import date, datetime, timedelta
from pathlib import Path

from importers import BANK_NAMES, PLATFORM_BANK, PasswordRequiredError, is_bank_platform, parse_file_with_meta
from ledger_analytics import (
    COVERAGE_CHANNELS,
    DASH_EXPENSE_CATS,
    EXPENSE_MAP,
    LARGE_NON_CORE_THRESHOLD,
    NON_CORE_CATS,
    _FAST_RECUR_CATS,
    coverage,
    dashboard_cashflow,
    detect_recurring,
    investment_reconcile,
    pending_counts,
    rolling_cashflow,
)
from ledger_classify import (
    _MERCHANT_NOISE_RE,
    _MERCHANT_PREFIX_RE,
    _TAIL_RE,
    _apply_cat_to_txn,
    _date,
    _extract_bank_name,
    _extract_card_tail,
    _is_masked_merchant,
    _match_bank,
    _match_bank_batch,
    _match_keywords,
    _override_cat,
    _pay_is_card,
    _person_cat,
    _txn_id,
    _type_compatible,
    clean_merchant,
    classify,
)

_root_env = os.environ.get("FINANCE_ROOT")
BASE = Path(_root_env) / "记账" if _root_env else Path(__file__).resolve().parent
DATA = BASE / "data"
RULES_PATH = BASE / "rules.json"

SPEND_TYPES = ("expense", "refund")


# ---------------- 存取 ----------------

_MONTH_CACHE = {}
_RULES_CACHE = {"key": None, "value": None}
_WRITE_LOCK = threading.RLock()
_CACHE_LOCK = threading.RLock()
_LAST_BATCH_NS = 0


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
        olds = sorted(bdir.glob(f"{path.stem}_*{path.suffix}"))
        for old in olds[:-keep]:
            try:
                old.unlink()
            except OSError:
                pass
    except OSError:
        pass


def _load_rules_cached():
    # 打包成 exe 后 rules.json 在外部；首次运行若缺失，从内置副本复制一份
    path = RULES_PATH
    if not path.exists() and getattr(sys, "frozen", False):
        meipass = Path(sys._MEIPASS)
        for cand in (meipass / "记账" / "rules.json", meipass / "记账" / "rules.example.json"):
            if cand.exists():
                try:
                    path.parent.mkdir(parents=True, exist_ok=True)
                    shutil.copy2(cand, path)
                except OSError:
                    path = cand
                break
    if not path.exists():
        example = path.with_name("rules.example.json")
        if example.exists():
            path = example
        else:
            repo_example = Path(__file__).resolve().parent / "rules.example.json"
            if repo_example.exists():
                path = repo_example
    st = path.stat()
    key = (str(path), st.st_mtime_ns, st.st_size)
    with _CACHE_LOCK:
        if _RULES_CACHE["key"] == key and _RULES_CACHE["value"] is not None:
            return _RULES_CACHE["value"]
    with open(path, encoding="utf-8") as f:
        data = json.load(f)
    with _CACHE_LOCK:
        _RULES_CACHE["key"] = key
        _RULES_CACHE["value"] = data
    return data


def load_rules():
    return copy.deepcopy(_load_rules_cached())


def _replace_with_retry(src, dst, retries=10, delay=0.05):
    for i in range(retries):
        try:
            os.replace(src, dst)
            return
        except PermissionError:
            if i == retries - 1:
                raise
            time.sleep(delay * (i + 1))


def _unlink_with_retry(path, retries=8, delay=0.05):
    p = Path(path)
    for i in range(retries):
        try:
            p.unlink(missing_ok=True)
            return
        except PermissionError:
            if i == retries - 1:
                raise
            time.sleep(delay * (i + 1))


def _file_lock_ctx(path):
    try:
        from safeio import file_lock
        return file_lock(path)
    except Exception:
        from contextlib import nullcontext
        return nullcontext()


def _atomic_write_json(path, data, indent=2):
    try:
        import safeio
        safeio.atomic_write_json(path, data, indent=indent, ensure_ascii=False)
        return
    except ImportError:
        pass
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    with _file_lock_ctx(path):
        fd, tmp_name = tempfile.mkstemp(
            prefix=path.name + ".", suffix=".tmp", dir=str(path.parent)
        )
        try:
            with os.fdopen(fd, "w", encoding="utf-8", newline="\n") as f:
                json.dump(data, f, ensure_ascii=False, indent=indent, allow_nan=False)
                f.write("\n")
                f.flush()
                os.fsync(f.fileno())
            _backup_existing(path)
            _replace_with_retry(tmp_name, path)
            tmp_name = None
        finally:
            if tmp_name:
                try:
                    os.unlink(tmp_name)
                except OSError:
                    pass


def save_rules(rules):
    with _WRITE_LOCK:
        _atomic_write_json(RULES_PATH, rules, indent=2)
        with _CACHE_LOCK:
            _RULES_CACHE["key"] = None
            _RULES_CACHE["value"] = None
            _TREND_CACHE["key"] = None
            _TREND_CACHE["value"] = None


def _validate_month(month):
    if not re.fullmatch(r"\d{4}-(0[1-9]|1[0-2])", str(month or "")):
        raise ValueError(f"无效月份格式: {month}")
    return str(month)


def month_file(month):
    return DATA / f"{_validate_month(month)}.json"


def _load_month_cached(month):
    p = month_file(month)
    if not p.exists():
        return {"month": month, "imports": [], "transactions": []}
    st = p.stat()
    key = (str(p), st.st_mtime_ns, st.st_size)
    with _CACHE_LOCK:
        cached = _MONTH_CACHE.get(str(p))
        if cached and cached[0] == key:
            return cached[1]
    with open(p, encoding="utf-8") as f:
        data = json.load(f)
    with _CACHE_LOCK:
        _MONTH_CACHE[str(p)] = (key, data)
    return data


def load_month(month):
    return copy.deepcopy(_load_month_cached(month))


def save_month(data):
    with _WRITE_LOCK:
        DATA.mkdir(parents=True, exist_ok=True)
        p = month_file(data["month"])
        data["transactions"].sort(key=lambda t: (t["time"], t["id"]))
        _atomic_write_json(p, data, indent=1)
        with _CACHE_LOCK:
            _MONTH_CACHE.pop(str(p), None)
            _TREND_CACHE["key"] = None
            _TREND_CACHE["value"] = None


def all_months():
    if not DATA.exists():
        return []
    return sorted(p.stem for p in DATA.glob("*.json") if re.fullmatch(r"\d{4}-(0[1-9]|1[0-2])", p.stem))


def load_all():
    months = {}
    for m in all_months():
        months[m] = load_month(m)
    return months


# ---------------- 入库 ----------------


def _file_hash(path):
    h = hashlib.sha1()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def _archive_originals(paths, parsed, archive_items=None):
    """把成功解析的原始账单归档到 原始账单/YYYY-MM/（跨月用 YYYY-MM-DD_YYYY-MM-DD/），加密文件存明文副本，同名同内容跳过。"""
    archived, months = [], []
    if archive_items is None:
        archive_items = [None] * len(paths)
    for path, item, extracted in zip(paths, parsed, archive_items):
        if not item:
            continue
        _, rows = item
        row_dates = [r["date"] for r in rows if r.get("date")]
        if not row_dates:
            continue
        d_min, d_max = min(row_dates), max(row_dates)
        folder = d_min[:7] if d_min[:7] == d_max[:7] else f"{d_min}_{d_max}"
        dest_dir = BASE / "原始账单" / folder
        dest_dir.mkdir(parents=True, exist_ok=True)
        if extracted:
            for fname, data in extracted:
                if not data:
                    continue
                dest = dest_dir / fname
                stem, suf = Path(fname).stem, Path(fname).suffix
                try:
                    data_hash = hashlib.sha1(data).hexdigest()
                    n = 2
                    while dest.exists():
                        if _file_hash(dest) == data_hash:
                            break
                        dest = dest_dir / f"{stem}_{n}{suf}"
                        n += 1
                    if not dest.exists():
                        dest.write_bytes(data)
                        archived.append(dest.name)
                        months.append(folder)
                except OSError:
                    continue
            continue
        src = Path(path)
        dest = dest_dir / src.name
        try:
            if src.resolve() == dest.resolve():
                continue
            src_hash = _file_hash(src)
            n = 2
            while dest.exists():
                if _file_hash(dest) == src_hash:
                    break
                dest = dest_dir / f"{src.stem}_{n}{src.suffix}"
                n += 1
            if not dest.exists():
                shutil.copy2(src, dest)
                archived.append(dest.name)
                months.append(folder)
        except OSError:
            continue
    return archived, sorted(set(months))


def import_files(paths, passwords=None):
    with _WRITE_LOCK:
        return _import_files(paths, passwords=passwords)


def _lookup_password(path, passwords):
    if not passwords:
        return None
    sp = str(path)
    if sp in passwords:
        return passwords[sp]
    try:
        rp = str(Path(path).resolve())
        if rp in passwords:
            return passwords[rp]
        for k, v in passwords.items():
            try:
                if str(Path(str(k)).resolve()) == rp:
                    return v
            except OSError:
                continue
    except OSError:
        pass
    name = Path(path).name
    return passwords.get(name)


def _import_files(paths, passwords=None):
    rules = load_rules()
    months = load_all()
    existing_ids = set()
    consumed = set()
    for m in months.values():
        for t in m["transactions"]:
            existing_ids.add(t["id"])
            if t.get("dup_of"):
                consumed.add(t["dup_of"])

    parsed = []
    archive_items = []
    report = []
    for path in paths:
        try:
            pwd = _lookup_password(path, passwords)
            platform, rows, meta = parse_file_with_meta(path, password=pwd)
            parsed.append((platform, rows))
            archive_items.append(meta.get("archive_files"))
            report.append({"name": Path(path).name, "platform": platform, "rows": len(rows),
                           "added": 0, "dup": 0, "matched": 0, "closed": 0,
                           "skipped_invalid": meta.get("skipped_invalid", 0),
                           "skipped_zip_entries": meta.get("skipped_zip_entries", 0)})
        except PasswordRequiredError as e:
            parsed.append(None)
            archive_items.append(None)
            report.append({"name": Path(path).name, "path": str(path),
                           "need_password": True,
                           "wrong_password": bool(e.wrong_password),
                           "error": str(e)})
        except Exception as e:
            parsed.append(None)
            archive_items.append(None)
            report.append({"name": Path(path).name, "error": str(e)})

    def prepare(r):
        ov = _override_cat(r, rules)
        pc = _person_cat(r, rules)
        r["cat"] = classify(r, rules)
        # 明确归类过的人物或商家+金额，双向同步 type（支出 <-> 内部划转/投资/还款）
        if ov or pc:
            if r["cat"] == "内部划转":
                r["type"] = "transfer"
            elif r["cat"] == "投资":
                r["type"] = "investment"
            elif r["cat"] == "还款":
                r["type"] = "repayment"
            elif r["type"] in ("transfer", "neutral") and r["cat"] in rules["spend_categories"]:
                r["type"] = "expense"
        elif r["type"] in ("expense", "income"):
            custom_sw = rules.get("self_wallet_keywords") or []
            if custom_sw:
                m_name = (r.get("merchant") or "").strip()
                d_text = f"{r.get('desc') or ''} {r.get('raw_cat') or ''}"
                is_inc_yield = r["type"] == "income" and any(k in d_text for k in ("收益", "利息", "分红"))
                if not is_inc_yield and any(k and k in m_name for k in custom_sw):
                    r["type"] = "transfer"
                    r["cat"] = "内部划转"
        # 银行「充值」类转账：按 rules.json 配置的金额阈值区分房租与小额日常转账
        if (not (ov or pc) and is_bank_platform(r["platform"])
                and r["type"] == "transfer" and r.get("raw_cat") == "充值"):
            rent = rules.get("bank_transfer_rent_amount")
            small_max = rules.get("bank_transfer_small_max")
            if rent and abs(float(r["amount"]) - float(rent)) < 0.005:
                r["type"] = "expense"
                r["cat"] = rules.get("bank_transfer_rent_cat", "住房")
            elif small_max and float(r["amount"]) <= float(small_max):
                r["type"] = "expense"
                r["cat"] = rules.get("bank_transfer_other_cat", "餐饮")
            # 更大的转账（如给家人的 520/1000）先保持内部划转，等平台账单核对
        r["note"] = r.get("note") or ""
        r["manual"] = False
        r["dup_of"] = None
        r.pop("_signed", None)

    # 第一遍：平台明细（微信/支付宝），按每条流水自身平台分流以兼容混合平台 ZIP
    pending_by_month = {}
    platform_new = []
    for (item, rep) in zip(parsed, report):
        if not item:
            continue
        _, rows = item
        for r in rows:
            if is_bank_platform(r["platform"]):
                continue
            if r["type"] == "neutral" and r["platform"] == "支付宝" and r.get("status") == "交易关闭":
                rep["closed"] += 1
            tid = _txn_id(r)
            if tid in existing_ids:
                rep["dup"] += 1
                continue
            r["id"] = tid
            existing_ids.add(tid)
            prepare(r)
            platform_new.append(r)
            pending_by_month.setdefault(r["date"][:7], []).append(r)
            rep["added"] += 1

    # 第二遍：银行流水，与平台明细核对（支持同日同额同卡等笔数成对核销）
    all_platform = [t for m in months.values() for t in m["transactions"]
                    if not is_bank_platform(t["platform"])]
    all_platform.extend(platform_new)

    bank_new = []
    for (item, rep) in zip(parsed, report):
        if not item:
            continue
        _, rows = item
        for r in rows:
            if not is_bank_platform(r["platform"]):
                continue
            tid = _txn_id(r)
            if tid in existing_ids:
                rep["dup"] += 1
                continue
            r["id"] = tid
            existing_ids.add(tid)
            prepare(r)
            bank_new.append((r, rep))
            pending_by_month.setdefault(r["date"][:7], []).append(r)
            rep["added"] += 1
    if bank_new:
        b_matches = _match_bank_batch([r for r, _ in bank_new], all_platform, consumed)
        for r, rep in bank_new:
            m = b_matches.get(r["id"])
            if m:
                r["dup_of"] = m["id"]
                r["cat"] = m.get("cat") or r["cat"]
                rep["matched"] += 1

    now = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    batch_id = None
    if pending_by_month:
        global _LAST_BATCH_NS
        _LAST_BATCH_NS = max(time.time_ns(), _LAST_BATCH_NS + 1)
        batch_id = f"imp_{_LAST_BATCH_NS:020d}_{uuid.uuid4().hex[:6]}"
    batch_files = [r["name"] for r in report if not r.get("error") and not r.get("need_password") and r.get("added", 0) > 0]
    for month, txns in pending_by_month.items():
        mdata = months.get(month) or load_month(month)
        for t in txns:
            t["batch_id"] = batch_id
        mdata["transactions"].extend(txns)
        mdata.setdefault("imports", []).append({"at": now, "added": len(txns), "batch_id": batch_id, "files": batch_files})
        save_month(mdata)
        months[month] = mdata

    archived, archive_months = _archive_originals(paths, parsed, archive_items=archive_items)

    # 平台账单晚于银行导入时，回头核对已经存在的银行流水
    platform_all = [t for m in months.values() for t in m["transactions"]
                    if not is_bank_platform(t["platform"])]
    cand_banks = [
        (m, t)
        for m in months.values()
        for t in m["transactions"]
        if is_bank_platform(t["platform"]) and not t.get("dup_of") and t["type"] != "income"
    ]
    rematched = 0
    touched_map = {}
    if cand_banks:
        rm_matches = _match_bank_batch([t for _, t in cand_banks], platform_all, consumed)
        for m, t in cand_banks:
            mm = rm_matches.get(t["id"])
            if mm:
                t["dup_of"] = mm["id"]
                t["cat"] = mm.get("cat") or t["cat"]
                touched_map[m["month"]] = m
                rematched += 1
    touched = list(touched_map.values())
    for m in touched:
        save_month(m)

    neutralized_months = _neutralize_closed_alipay_refunds(months, rules)
    for m in neutralized_months:
        save_month(m)

    aligned_months = _align_refund_categories(months)
    for m in aligned_months:
        save_month(m)

    touched_months = sorted(
        set(pending_by_month.keys())
        | {m["month"] for m in touched}
        | {m["month"] for m in neutralized_months}
        | {m["month"] for m in aligned_months}
    )
    return {"ok": True, "files": report,
            "added": sum(r.get("added", 0) for r in report),
            "matched": sum(r.get("matched", 0) for r in report),
            "rematched": rematched,
            "dup": sum(r.get("dup", 0) for r in report),
            "archived": archived,
            "archive_months": archive_months,
            "touched_months": touched_months,
            "batch_id": batch_id,
            "need_password_files": [
                {"path": r["path"], "name": r["name"],
                 "wrong_password": r["wrong_password"], "error": r["error"]}
                for r in report if r.get("need_password")
            ]}



def _neutralize_closed_alipay_refunds(months, rules):
    """关闭订单对应的支付宝退款转为中性（避免 0 - 金额双重扣减）；历史误归为中性的部分退款恢复为 refund。"""
    closed_bases = {
        t["id"].split("_")[0]
        for m in months.values()
        for t in m["transactions"]
        if t.get("platform") == "支付宝" and t.get("status") == "交易关闭" and t.get("type") == "neutral"
    }
    touched_keys = set()
    for k, m in sorted(months.items()):
        for t in m["transactions"]:
            if t.get("platform") != "支付宝" or t.get("dup_of") or t.get("manual"):
                continue
            base_id = t["id"].split("_")[0]
            if base_id in closed_bases and t.get("type") == "refund":
                t["type"] = "neutral"
                t["cat"] = "内部划转"
                touched_keys.add(k)
            elif base_id not in closed_bases and t.get("status") == "退款成功" and t.get("type") == "neutral":
                t["type"] = "refund"
                t["cat"] = classify(t, rules)
                touched_keys.add(k)
    return [months[k] for k in sorted(touched_keys)]


def _align_refund_categories(months):
    """将归类为「其他」的退款或打码消费与同额同商户（或打码）的对应交易对齐分类。"""
    expenses = []
    refunds = []
    for m in sorted(months):
        for t in months[m]["transactions"]:
            if t.get("dup_of"):
                continue
            if t["type"] == "expense":
                expenses.append((m, t))
            elif t["type"] == "refund":
                refunds.append((m, t))

    used_exp = set()
    touched_keys = set()
    for rm, r in refunds:
        rd = _date(r["date"])
        ramt = float(r["amount"])
        rmerch = (r.get("merchant") or "").strip()
        best = None
        for em, e in expenses:
            if e["id"] in used_exp:
                continue
            if abs(float(e["amount"]) - ramt) > 0.005:
                continue
            dd = (rd - _date(e["date"])).days
            if dd < 0 or dd > 15:
                continue
            emerch = (e.get("merchant") or "").strip()
            same_merch = (rmerch == emerch and bool(rmerch))
            if not same_merch and not (_is_masked_merchant(rmerch) or _is_masked_merchant(emerch)):
                continue
            score = (0 if same_merch else 1, dd)
            if best is None or score < best[0]:
                best = (score, em, e)
        if best is None:
            continue
        _, em, e = best
        used_exp.add(e["id"])
        rcat, ecat = r.get("cat"), e.get("cat")
        if rcat == "其他" and not r.get("manual") and ecat and ecat != "其他":
            r["cat"] = ecat
            touched_keys.add(rm)
        elif ecat == "其他" and not e.get("manual") and rcat and rcat != "其他":
            e["cat"] = rcat
            touched_keys.add(em)
    return [months[k] for k in sorted(touched_keys)]


def reconcile_all():
    """对全部已导入月份重跑银行跨平台对账与退款分类对齐。"""
    with _WRITE_LOCK:
        months = load_all()
        consumed = {t["dup_of"] for m in months.values() for t in m["transactions"] if t.get("dup_of")}
        platform_all = [t for m in months.values() for t in m["transactions"] if not is_bank_platform(t["platform"])]
        rematched = 0
        touched_keys = set()
        for k, m in sorted(months.items()):
            bank_candidates = [
                t for t in m["transactions"]
                if is_bank_platform(t["platform"]) and not t.get("dup_of") and t["type"] != "income"
            ]
            batch_matches = _match_bank_batch(bank_candidates, platform_all, consumed)
            for t in bank_candidates:
                mm = batch_matches.get(t["id"])
                if mm:
                    t["dup_of"] = mm["id"]
                    t["cat"] = mm.get("cat") or t["cat"]
                    touched_keys.add(k)
                    rematched += 1
        neutralized = _neutralize_closed_alipay_refunds(months, load_rules())
        for m in neutralized:
            touched_keys.add(m["month"])
        aligned_months = _align_refund_categories(months)
        for m in aligned_months:
            touched_keys.add(m["month"])
        for k in sorted(touched_keys):
            save_month(months[k])
        return {"rematched": rematched, "aligned": len(aligned_months)}


# ---------------- 汇总 ----------------

def _days_in_month(month):
    y, m = map(int, month.split("-"))
    if m == 12:
        return 31
    return (datetime(y, m + 1, 1) - timedelta(days=1)).day


def _is_unreviewed_reimb(t, rules=None):
    merchants = (rules or {}).get("reimb_merchants") or ["示例公司"]
    m = t.get("merchant") or ""
    return (
        not t.get("dup_of")
        and is_bank_platform(t.get("platform"))
        and t.get("type") == "income"
        and t.get("raw_cat") == "其他款项"
        and any(k in m for k in merchants)
        and not t.get("manual")
    )


def _split_reimb_allowance(raw_reimb, rules):
    """把每月随差旅报销一同发放的固定补贴（如通讯补贴 ¥300/月）拆回个人收入，剩余才是真实差旅报销。"""
    cap = max(0.0, float((rules or {}).get("reimb_fixed_allowance_monthly") or 0.0))
    if raw_reimb <= 0 or cap <= 0:
        return 0.0, raw_reimb
    allowance = min(raw_reimb, cap)
    return allowance, max(0.0, raw_reimb - allowance)


def _core_spend_threshold():
    try:
        cfg = json.loads((BASE.parent / "models" / "config.json").read_text(encoding="utf-8"))
        params = cfg.get("params") or {}
        if "core_spend_alert_monthly" in params and params["core_spend_alert_monthly"] not in (None, ""):
            v = float(params["core_spend_alert_monthly"])
            if math.isfinite(v) and v >= 0:
                return v
    except Exception:
        pass
    return round(5000.0 * _cny_scale(*_fx_context()), 2)


_TREND_CACHE = {"key": None, "value": None}
_FX_CFG_CACHE = {"key": None, "value": ("CNY", {})}


def _safeio_mod():
    try:
        import safeio
        return safeio
    except ImportError:
        m_dir = str(BASE.parent / "models")
        if m_dir not in sys.path:
            sys.path.insert(0, m_dir)
        try:
            import safeio
            return safeio
        except ImportError:
            return None


def _fx_context():
    """读取主币种与汇率配置（按 mtime+size 缓存，兼容单测切换 DATA/BASE）。"""
    cfg_p = BASE.parent / "models" / "config.json"
    if not cfg_p.exists():
        return "CNY", {}
    try:
        st = cfg_p.stat()
        key = (str(cfg_p), st.st_mtime_ns, st.st_size)
    except OSError:
        return "CNY", {}
    with _CACHE_LOCK:
        if _FX_CFG_CACHE["key"] == key:
            return _FX_CFG_CACHE["value"]
    try:
        cfg = json.loads(cfg_p.read_text(encoding="utf-8"))
        sio = _safeio_mod()
        base_cur = sio.normalize_preferences(cfg)["currency"] if sio is not None else "CNY"
        val = (base_cur, cfg if isinstance(cfg, dict) else {})
    except Exception:
        val = ("CNY", {})
    with _CACHE_LOCK:
        _FX_CFG_CACHE["key"] = key
        _FX_CFG_CACHE["value"] = val
    return val


def _txn_amt(t, base_cur=None, cfg=None):
    """返回交易折算到主币种的金额；同币种零误差直返原值。"""
    amt = float(t.get("amount") or 0.0)
    raw_cur = t.get("currency")
    if not raw_cur:
        raw_cur = "CNY"
    if base_cur is None:
        base_cur, cfg = _fx_context()
    sio = _safeio_mod()
    if sio is None:
        return amt
    cur = sio.normalize_currency(raw_cur)
    if cur == base_cur:
        return amt
    return round(sio.convert_amount(amt, cur, base_cur, cfg), 2)


def _cur_meta(code):
    sio = _safeio_mod()
    if sio is not None:
        return sio.currency_meta(code)
    return {"code": "CNY", "symbol": "¥", "name": "人民币", "unit": "元", "decimals": 2}


def _cur_sym(code):
    return _cur_meta(code)["symbol"]


def _cny_scale(base_cur=None, fx_cfg=None):
    if base_cur is None:
        base_cur, fx_cfg = _fx_context()
    if base_cur == "CNY":
        return 1.0
    sio = _safeio_mod()
    if sio is None:
        return 1.0
    try:
        return float(sio.fx_rate("CNY", base_cur, fx_cfg))
    except Exception:
        return 1.0


def _budgets_for_base(rules, base_cur, fx_cfg):
    raw_b = rules.get("monthly_budgets") or {}
    if not isinstance(raw_b, dict) or not raw_b:
        return {}
    sio = _safeio_mod()
    b_cur = sio.normalize_currency(rules.get("budgets_currency") or "CNY") if sio is not None else (rules.get("budgets_currency") or "CNY")
    if sio is None or b_cur == base_cur:
        return raw_b
    return {k: round(sio.convert_amount(float(v), b_cur, base_cur, fx_cfg), 2) for k, v in raw_b.items() if v is not None}


def _summary_net_and_cats(month, rules, base_cur=None, fx_cfg=None):
    """快速计算单月净支出与分类净额（仅用于基线对比，不返回明细）。"""
    if base_cur is None:
        base_cur, fx_cfg = _fx_context()
    txns = _load_month_cached(month).get("transactions", [])
    exp = refund = repay_off = 0.0
    cats = {}
    for t in txns:
        if t.get("dup_of"):
            continue
        typ, amt = t["type"], _txn_amt(t, base_cur, fx_cfg)
        if typ == "expense":
            exp += amt
            c = t.get("cat") or "其他"
            cats[c] = cats.get(c, 0.0) + amt
        elif typ == "refund":
            refund += amt
            c = t.get("cat") or "其他"
            cats[c] = cats.get(c, 0.0) - amt
        elif typ == "income" and t.get("cat") == "代付回款":
            repay_off += amt
    return max(0.0, exp - refund - repay_off), cats


def summary(month, include_dups=False):
    data = _load_month_cached(month)
    rules = _load_rules_cached()
    base_cur, fx_cfg = _fx_context()
    all_txns = data["transactions"]
    txns = [t for t in all_txns if not t.get("dup_of")]

    cat_sum = {}
    cat_count = {}
    income_sum = {}
    daily = {}
    merchants = {}
    neutral = {"投资": 0.0, "还款": 0.0, "内部划转": 0.0}
    pending = 0
    expense_total = income_total = refund_total = raw_reimb = repay_offset = 0.0

    for t in txns:
        typ = t["type"]
        amt = _txn_amt(t, base_cur, fx_cfg)
        if typ == "expense":
            cat = t.get("cat") or "其他"
            cat_sum[cat] = cat_sum.get(cat, 0.0) + amt
            cat_count[cat] = cat_count.get(cat, 0) + 1
            expense_total += amt
            day = t["date"][8:10].lstrip("0") or "0"
            daily[day] = daily.get(day, 0.0) + amt
            key = (t.get("merchant") or "未知").strip() or "未知"
            merchants[key] = merchants.get(key, 0.0) + amt
            if not t.get("cat") or t.get("cat") == "其他":
                pending += 1
        elif typ == "refund":
            cat = t.get("cat") or "其他"
            cat_sum[cat] = cat_sum.get(cat, 0.0) - amt
            refund_total += amt
            day = t["date"][8:10].lstrip("0") or "0"
            daily[day] = daily.get(day, 0.0) - amt
            key = (t.get("merchant") or "未知").strip() or "未知"
            merchants[key] = merchants.get(key, 0.0) - amt
        elif typ == "income":
            cat = t.get("cat") or "其他收入"
            if cat == "差旅报销":
                raw_reimb += amt
            elif cat == "代付回款":
                repay_offset += amt
            else:
                income_sum[cat] = income_sum.get(cat, 0.0) + amt
                income_total += amt
        elif typ in ("investment", "repayment", "transfer", "neutral"):
            key = {"investment": "投资", "repayment": "还款"}.get(typ, "内部划转")
            neutral[key] = neutral.get(key, 0.0) + abs(amt)

    allow_label = (rules.get("reimb_fixed_allowance_label") or "通讯补贴").strip() or "通讯补贴"
    reimb_allow, reimb_total = _split_reimb_allowance(raw_reimb, rules)
    if reimb_allow > 0:
        income_sum[allow_label] = income_sum.get(allow_label, 0.0) + reimb_allow
        income_total += reimb_allow

    inv_items = []
    inv_sum = {"buy": 0.0, "sell": 0.0, "income": 0.0, "internal": 0.0, "other": 0.0}
    for t in txns:
        if t["type"] == "investment":
            kind = _inv_kind(t)
            inv_sum[kind] += _txn_amt(t, base_cur, fx_cfg)
            item = _public(t, base_cur, fx_cfg)
            item["kind"] = kind
            inv_items.append(item)

    categories = [
        {"name": k, "amount": round(v, 2), "count": cat_count.get(k, 0)}
        for k, v in cat_sum.items() if abs(v) > 0.004
    ]
    categories.sort(key=lambda x: -x["amount"])
    income_cats = [{"name": k, "amount": round(v, 2)} for k, v in income_sum.items()]
    income_cats.sort(key=lambda x: -x["amount"])

    n_days = _days_in_month(month)
    daily_series = [{"day": d, "amount": max(0.0, round(daily.get(str(d), 0.0), 2))} for d in range(1, n_days + 1)]
    top_merchants = sorted(
        [{"name": k, "amount": round(v, 2)} for k, v in merchants.items() if v > 0.004],
        key=lambda x: -x["amount"])[:10]

    raw_net_exp = expense_total - refund_total - repay_offset
    net_exp = max(0.0, raw_net_exp)
    ms_all = all_months()
    prior_ms = [m for m in ms_all if m < month][-6:]
    compare = {"baseline_months": len(prior_ms), "avg_expense": None, "delta_pct": None, "cat_anomalies": {}}
    if len(prior_ms) >= 3:
        p_exps = []
        p_cats = {}
        for pm in prior_ms:
            pe, pc = _summary_net_and_cats(pm, rules, base_cur, fx_cfg)
            p_exps.append(pe)
            for ck, cv in pc.items():
                p_cats[ck] = p_cats.get(ck, 0.0) + max(0.0, cv)
        avg_e = sum(p_exps) / len(prior_ms)
        compare["avg_expense"] = round(avg_e, 2)
        if avg_e > 0:
            compare["delta_pct"] = round((net_exp - avg_e) / avg_e * 100, 1)
        anom_thr = 300.0 * _cny_scale(base_cur, fx_cfg)
        for ck, cv in cat_sum.items():
            if cv < anom_thr:
                continue
            avg_c = p_cats.get(ck, 0.0) / len(prior_ms)
            if avg_c > 0 and cv >= 1.5 * avg_c and (cv - avg_c) >= anom_thr:
                compare["cat_anomalies"][ck] = {
                    "avg": round(avg_c, 2),
                    "delta": round(cv - avg_c, 2),
                    "ratio": round(cv / avg_c, 2),
                }
    return {
        "ok": True,
        "month": month,
        "months": ms_all,
        "is_empty": not txns,
        "currency": base_cur,
        "currency_info": _cur_meta(base_cur),
        "totals": {
            "income": round(income_total, 2),
            "reimbursement": round(reimb_total, 2),
            "reimb_allowance": round(reimb_allow, 2),
            "reimb_gross": round(raw_reimb, 2),
            "repay_offset": round(repay_offset, 2),
            "expense": round(net_exp, 2),
            "expense_net_reimb": round(max(0.0, raw_net_exp - reimb_total), 2),
            "expense_gross": round(expense_total, 2),
            "refund": round(refund_total, 2),
            "balance": round((income_total + reimb_total) - raw_net_exp, 2),
            "daily_avg": round(net_exp / n_days, 2),
            "count": sum(1 for t in txns if t["type"] == "expense"),
        },
        "compare": compare,
        "budgets": _budgets_for_base(rules, base_cur, fx_cfg),
        "categories": categories,
        "income_categories": income_cats,
        "daily": daily_series,
        "top_merchants": top_merchants,
        "neutral": {k: round(v, 2) for k, v in neutral.items()},
        "investment": {
            **{k: round(v, 2) for k, v in inv_sum.items()},
            "count": len(inv_items),
            "items": sorted(inv_items, key=lambda x: x["time"], reverse=True),
        },
        "pending": pending,
        "unconfirmed": [
            _public(t, base_cur, fx_cfg) for t in txns
            if t["type"] == "transfer" and is_bank_platform(t["platform"]) and t.get("raw_cat") == "充值"
        ],
        "unreviewed_reimb": [_public(t, base_cur, fx_cfg) for t in txns if _is_unreviewed_reimb(t, rules)],
        "trend": trend(),
        "categories_allowed": rules["spend_categories"] + rules["income_categories"] + ["投资", "还款", "内部划转", "退款"],
        "spend_categories_allowed": list(rules["spend_categories"]),
        "income_categories_allowed": list(rules["income_categories"]),
        "last_import_batch": get_last_import_batch(),
        "transactions": [_public(t, base_cur, fx_cfg) for t in (all_txns if include_dups else txns)],
    }


def range_summary(start_month=None, end_month=None, include_dups=False):
    """后端一次性汇总多月区间，替代前端连发多次 /api/books/summary。"""
    ms = all_months()
    if not ms:
        cur = datetime.now().strftime("%Y-%m")
        return summary(cur, include_dups=include_dups)
    s = _validate_month(start_month) if start_month else ms[0]
    e = _validate_month(end_month) if end_month else ms[-1]
    if s > e:
        s, e = e, s
    picked = [m for m in ms if s <= m <= e]
    if not picked:
        return summary(ms[-1], include_dups=include_dups)
    if len(picked) == 1:
        return summary(picked[0], include_dups=include_dups)

    rules = _load_rules_cached()
    base_cur, fx_cfg = _fx_context()
    allow_label = (rules.get("reimb_fixed_allowance_label") or "通讯补贴").strip() or "通讯补贴"
    months_map = {m: _load_month_cached(m) for m in picked}
    income_total = reimb_total = reimb_allow_total = reimb_gross_total = repay_offset_total = expense_total = refund_total = 0.0
    total_days = pending = count = 0
    cat_sum, cat_count, inc_sum, merch_sum = {}, {}, {}, {}
    neutral = {"投资": 0.0, "还款": 0.0, "内部划转": 0.0}
    inv_sum = {"buy": 0.0, "sell": 0.0, "income": 0.0, "internal": 0.0, "other": 0.0}
    inv_items, unconfirmed, unreviewed_reimb, daily_series, out_txns = [], [], [], [], []

    for m in picked:
        all_t = months_map[m]["transactions"]
        txns = [t for t in all_t if not t.get("dup_of")]
        n_days = _days_in_month(m)
        total_days += n_days
        day_map = {}
        m_raw_reimb = 0.0
        for t in txns:
            typ = t["type"]
            amt = _txn_amt(t, base_cur, fx_cfg)
            if typ == "expense":
                count += 1
                cat = t.get("cat") or "其他"
                cat_sum[cat] = cat_sum.get(cat, 0.0) + amt
                cat_count[cat] = cat_count.get(cat, 0) + 1
                expense_total += amt
                d_key = t["date"][8:10].lstrip("0") or "0"
                day_map[d_key] = day_map.get(d_key, 0.0) + amt
                mk = (t.get("merchant") or "未知").strip() or "未知"
                merch_sum[mk] = merch_sum.get(mk, 0.0) + amt
                if not t.get("cat") or t.get("cat") == "其他":
                    pending += 1
            elif typ == "refund":
                cat = t.get("cat") or "其他"
                cat_sum[cat] = cat_sum.get(cat, 0.0) - amt
                refund_total += amt
                d_key = t["date"][8:10].lstrip("0") or "0"
                day_map[d_key] = day_map.get(d_key, 0.0) - amt
                mk = (t.get("merchant") or "未知").strip() or "未知"
                merch_sum[mk] = merch_sum.get(mk, 0.0) - amt
            elif typ == "income":
                cat = t.get("cat") or "其他收入"
                if cat == "差旅报销":
                    m_raw_reimb += amt
                elif cat == "代付回款":
                    repay_offset_total += amt
                else:
                    inc_sum[cat] = inc_sum.get(cat, 0.0) + amt
                    income_total += amt
            elif typ in ("investment", "repayment", "transfer", "neutral"):
                k_neu = {"investment": "投资", "repayment": "还款"}.get(typ, "内部划转")
                neutral[k_neu] = neutral.get(k_neu, 0.0) + abs(amt)
            if typ == "investment":
                kind = _inv_kind(t)
                inv_sum[kind] += amt
                it = _public(t, base_cur, fx_cfg)
                it["kind"] = kind
                inv_items.append(it)
            if typ == "transfer" and is_bank_platform(t.get("platform")) and t.get("raw_cat") == "充值":
                unconfirmed.append(_public(t, base_cur, fx_cfg))
            if _is_unreviewed_reimb(t, rules):
                unreviewed_reimb.append(_public(t, base_cur, fx_cfg))
        m_allow, m_reimb = _split_reimb_allowance(m_raw_reimb, rules)
        if m_allow > 0:
            inc_sum[allow_label] = inc_sum.get(allow_label, 0.0) + m_allow
            income_total += m_allow
        reimb_allow_total += m_allow
        reimb_total += m_reimb
        reimb_gross_total += m_raw_reimb
        for d_idx in range(1, n_days + 1):
            daily_series.append({
                "day": d_idx,
                "date": f"{m}-{d_idx:02d}",
                "amount": max(0.0, round(day_map.get(str(d_idx), 0.0), 2)),
            })
        out_txns.extend(_public(t, base_cur, fx_cfg) for t in (all_t if include_dups else txns))

    raw_net_exp = expense_total - refund_total - repay_offset_total
    net_exp = max(0.0, raw_net_exp)
    categories = sorted(
        [{"name": k, "amount": round(v, 2), "count": cat_count.get(k, 0)} for k, v in cat_sum.items() if abs(v) > 0.004],
        key=lambda x: -x["amount"],
    )
    income_cats = sorted(
        [{"name": k, "amount": round(v, 2)} for k, v in inc_sum.items()],
        key=lambda x: -x["amount"],
    )
    top_merchants = sorted(
        [{"name": k, "amount": round(v, 2)} for k, v in merch_sum.items() if v > 0.004],
        key=lambda x: -x["amount"],
    )[:10]

    return {
        "ok": True,
        "month": picked[-1],
        "months": ms,
        "is_empty": not out_txns,
        "is_range": True,
        "currency": base_cur,
        "currency_info": _cur_meta(base_cur),
        "range_start": picked[0],
        "range_end": picked[-1],
        "range_months": len(picked),
        "totals": {
            "income": round(income_total, 2),
            "reimbursement": round(reimb_total, 2),
            "reimb_allowance": round(reimb_allow_total, 2),
            "reimb_gross": round(reimb_gross_total, 2),
            "repay_offset": round(repay_offset_total, 2),
            "expense": round(net_exp, 2),
            "expense_net_reimb": round(max(0.0, raw_net_exp - reimb_total), 2),
            "expense_gross": round(expense_total, 2),
            "refund": round(refund_total, 2),
            "balance": round((income_total + reimb_total) - raw_net_exp, 2),
            "daily_avg": round(net_exp / total_days, 2) if total_days else 0.0,
            "count": count,
        },
        "budgets": _budgets_for_base(rules, base_cur, fx_cfg),
        "categories": categories,
        "income_categories": income_cats,
        "daily": daily_series,
        "top_merchants": top_merchants,
        "neutral": {k: round(v, 2) for k, v in neutral.items()},
        "investment": {
            **{k: round(v, 2) for k, v in inv_sum.items()},
            "count": len(inv_items),
            "items": sorted(inv_items, key=lambda x: x["time"], reverse=True),
        },
        "pending": pending,
        "unconfirmed": unconfirmed,
        "unreviewed_reimb": unreviewed_reimb,
        "trend": trend(),
        "categories_allowed": rules["spend_categories"] + rules["income_categories"] + ["投资", "还款", "内部划转", "退款"],
        "spend_categories_allowed": list(rules["spend_categories"]),
        "income_categories_allowed": list(rules["income_categories"]),
        "last_import_batch": get_last_import_batch(),
        "transactions": out_txns,
    }


def _inv_kind(t):
    text = f"{t.get('desc') or ''} {t.get('raw_cat') or ''}"
    t_low = text.lower()
    if "赎回" in text or "卖出" in text or any(k in t_low for k in ("redeem", "redemption", "etf sale", "sell ")):
        return "sell"
    if "收益" in text or "分红" in text or any(k in t_low for k in ("dividend", "interest", "distribution")):
        return "income"
    if "自动转入" in text or "转入" in text:
        return "internal"
    if "买入" in text or "申购" in text or any(k in t_low for k in ("buy ", "purchase", "etf purchase", "vanguard", "fidelity", "schwab")):
        return "buy"
    return "other"


def _public(t, base_cur=None, cfg=None):
    out = {k: t.get(k) for k in (
        "id", "time", "date", "platform", "type", "amount", "merchant", "desc",
        "cat", "pay", "status", "note", "dup_of", "manual", "raw_cat", "source_file",
    )}
    sio = _safeio_mod()
    cur = sio.normalize_currency(t.get("currency") or "CNY") if sio is not None else (t.get("currency") or "CNY")
    out["currency"] = cur
    out["base_amount"] = round(_txn_amt(t, base_cur, cfg), 2)
    return out


def _months_signature():
    if not DATA.exists():
        return ()
    sig = [(p.name, p.stat().st_mtime_ns, p.stat().st_size)
           for p in sorted(DATA.glob("*.json"))]
    if RULES_PATH.exists():
        st = RULES_PATH.stat()
        sig.append((RULES_PATH.name, st.st_mtime_ns, st.st_size))
    cfg_p = BASE.parent / "models" / "config.json"
    if cfg_p.exists():
        st = cfg_p.stat()
        sig.append((cfg_p.name, st.st_mtime_ns, st.st_size))
    return tuple(sig)


def _trend_from(months, limit=12):
    rules = _load_rules_cached()
    base_cur, fx_cfg = _fx_context()
    keys = sorted(months)[-limit:]
    out = []
    for m in keys:
        inc = exp = raw_reimb = m_repay_offset = 0.0
        for t in months[m]["transactions"]:
            if t.get("dup_of"):
                continue
            tamt = _txn_amt(t, base_cur, fx_cfg)
            if t["type"] == "income":
                if t.get("cat") == "差旅报销":
                    raw_reimb += tamt
                elif t.get("cat") == "代付回款":
                    m_repay_offset += tamt
                else:
                    inc += tamt
            elif t["type"] == "expense":
                exp += tamt
            elif t["type"] == "refund":
                exp -= tamt
        m_allow, m_reimb = _split_reimb_allowance(raw_reimb, rules)
        inc += m_allow
        out.append({
            "month": m, "income": round(inc, 2), "expense": round(max(0.0, exp - m_repay_offset), 2),
            "reimbursement": round(m_reimb, 2), "reimb_allowance": round(m_allow, 2),
            "repay_offset": round(m_repay_offset, 2),
        })
    return out


def trend(months=None, limit=12):
    if months is not None:
        return _trend_from(months, limit)
    sig = _months_signature()
    with _CACHE_LOCK:
        if _TREND_CACHE["key"] == sig and _TREND_CACHE["value"] is not None:
            return _TREND_CACHE["value"]
    out = _trend_from({m: _load_month_cached(m) for m in all_months()}, limit)
    with _CACHE_LOCK:
        _TREND_CACHE["key"] = sig
        _TREND_CACHE["value"] = out
    return out



def add_manual_txn(date_str, txn_type, cat, amount, merchant, desc="", note="", pay="手动记账", currency=None):
    """手动录入单笔日常收支（现金/AA 等补充流水）。"""
    try:
        d_parsed = datetime.strptime(str(date_str or "").strip(), "%Y-%m-%d")
    except ValueError:
        raise ValueError(f"无效日期格式（需 YYYY-MM-DD）: {date_str}")
    if txn_type not in ("expense", "income"):
        raise ValueError(f"不支持的记账类型: {txn_type}")
    if isinstance(amount, bool):
        raise ValueError("金额必须为有效数字")
    try:
        amt_raw = float(amount)
    except (TypeError, ValueError):
        raise ValueError("金额必须为有效数字")
    if not math.isfinite(amt_raw):
        raise ValueError("金额必须为有限数字")
    amt = round(amt_raw, 2)
    if amt <= 0:
        raise ValueError("金额必须大于 0")
    rules = load_rules()
    allowed = rules["spend_categories"] if txn_type == "expense" else rules["income_categories"]
    if cat not in allowed:
        raise ValueError(f"分类不在允许范围内: {cat}")
    merch = (merchant or "").strip() or "手动记账"
    month = d_parsed.strftime("%Y-%m")
    tid = f"手动:{uuid.uuid4().hex[:10]}"
    base_cur, _ = _fx_context()
    sio = _safeio_mod()
    if currency not in (None, ""):
        if sio is not None:
            cur = sio.strict_currency(currency)
            if not cur:
                raise ValueError(f"不支持的币种代码: {currency}")
        else:
            cur = str(currency).strip().upper()
    else:
        cur = base_cur
    txn = {
        "id": tid,
        "platform": "手动记账",
        "time": f"{d_parsed:%Y-%m-%d} 12:00:00",
        "date": f"{d_parsed:%Y-%m-%d}",
        "type": txn_type,
        "amount": amt,
        "merchant": merch,
        "desc": (desc or "").strip() or merch,
        "pay": (pay or "").strip() or "现金/手动",
        "status": "手动录入",
        "raw_cat": cat,
        "cat": cat,
        "note": (note or "").strip(),
        "manual": True,
        "dup_of": None,
        "source_file": "manual",
    }
    if cur != "CNY":
        txn["currency"] = cur
    with _WRITE_LOCK:
        data = load_month(month)
        data["transactions"].append(txn)
        save_month(data)
    return {"ok": True, "id": tid, "month": month}


def update_txn(month, tid, cat=None, note=None, remember=False, apply_same_merchant=False):
    with _WRITE_LOCK:
        return _update_txn(month, tid, cat=cat, note=note, remember=remember,
                           apply_same_merchant=apply_same_merchant)



def _update_txn(month, tid, cat=None, note=None, remember=False, apply_same_merchant=False):
    data = load_month(month)
    target = next((t for t in data["transactions"] if t["id"] == tid), None)
    if not target:
        return {"ok": False, "err": "未找到该笔交易"}
    rules = load_rules()
    updated = 1
    if cat:
        _apply_cat_to_txn(target, cat, rules)
        if apply_same_merchant:
            merchant = (target.get("merchant") or "").strip()
            if merchant:
                is_masked = "*" in merchant
                amt = float(target.get("amount") or 0)
                for t in data["transactions"]:
                    if t["id"] == tid or t.get("dup_of") or t.get("manual"):
                        continue
                    if (t.get("merchant") or "").strip() != merchant:
                        continue
                    if is_masked and abs(float(t.get("amount") or 0) - amt) > 0.005:
                        continue
                    _apply_cat_to_txn(t, cat, rules)
                    updated += 1
    if note is not None:
        target["note"] = note
    save_month(data)
    if remember and cat:
        merchant = (target.get("merchant") or "").strip()
        if merchant:
            if "*" in merchant:  # 打码商家按金额记忆
                key = f"{merchant}|{float(target.get('amount') or 0):.2f}"
            else:
                key = merchant
            rules.setdefault("merchant_overrides", {})[key] = cat
            save_rules(rules)
    return {"ok": True, "updated": updated}


def unlink_dup(month, tid):
    """撤销银行流水的自动核对标记，并禁止后续自动重新合并。"""
    with _WRITE_LOCK:
        data = load_month(month)
        target = next((t for t in data["transactions"] if t["id"] == tid), None)
        if not target:
            return {"ok": False, "err": "未找到该笔交易"}
        if not target.get("dup_of"):
            return {"ok": True, "changed": False}
        target["dup_of"] = None
        target["no_auto_match"] = True
        save_month(data)
        return {"ok": True, "changed": True}


# ---------------- 规则管理 / 预算 / 批量 ----------------


def _all_allowed_categories(rules):
    out = []
    for k in ("spend_categories", "income_categories", "non_spend_categories"):
        for c in (rules.get(k) or []):
            if c not in out:
                out.append(c)
    return out


def get_last_import_batch():
    """返回最近一次仍存在流水的导入批次摘要，供一键撤销使用。"""
    batches = {}
    counts = {}
    for m in all_months():
        data = _load_month_cached(m)
        for imp in (data.get("imports") or []):
            bid = imp.get("batch_id")
            if not bid:
                continue
            b = batches.setdefault(bid, {"batch_id": bid, "at": imp.get("at") or "", "months": [], "files": []})
            if (imp.get("at") or "") > b["at"]:
                b["at"] = imp.get("at") or ""
            if m not in b["months"]:
                b["months"].append(m)
            for fn in (imp.get("files") or []):
                if fn not in b["files"]:
                    b["files"].append(fn)
        for t in (data.get("transactions") or []):
            bid = t.get("batch_id")
            if bid:
                counts[bid] = counts.get(bid, 0) + 1
    alive = []
    for bid, b in batches.items():
        cnt = counts.get(bid, 0)
        if cnt > 0:
            b["count"] = cnt
            alive.append(b)
    if not alive:
        return None
    alive.sort(key=lambda x: (x["at"], x["batch_id"]), reverse=True)
    return alive[0]


def undo_import(batch_id=None):
    """按 batch_id 整批撤销导入流水，并同步解除被引用银行流水的 dup_of 标记。"""
    with _WRITE_LOCK:
        bid = str(batch_id or "").strip()
        if not bid:
            last = get_last_import_batch()
            if not last:
                raise ValueError("没有可撤销的导入记录")
            bid = last["batch_id"]
        months = load_all()
        removed_ids = {
            t["id"]
            for m in months.values()
            for t in (m.get("transactions") or [])
            if t.get("batch_id") == bid
        }
        if not removed_ids:
            raise ValueError("未找到该批次的导入流水（可能已撤销）")
        ref_only_updates = []
        batch_updates = []
        for mk, data in sorted(months.items()):
            orig_txns = data.get("transactions") or []
            orig_imps = data.get("imports") or []
            new_txns = []
            removed_from_month = False
            cleared_dup = False
            for t in orig_txns:
                if t.get("batch_id") == bid:
                    removed_from_month = True
                    continue
                if t.get("dup_of") in removed_ids:
                    t["dup_of"] = None
                    cleared_dup = True
                new_txns.append(t)
            new_imps = [imp for imp in orig_imps if imp.get("batch_id") != bid]
            imp_changed = len(new_imps) != len(orig_imps)
            if not (removed_from_month or cleared_dup or imp_changed):
                continue
            data["transactions"] = new_txns
            data["imports"] = new_imps
            if removed_from_month or imp_changed:
                batch_updates.append((mk, data))
            else:
                ref_only_updates.append((mk, data))

        # 先更新仅解除 dup_of 的引用月，再删除/改写批次月，避免中途失败留下孤儿 dup_of
        ordered = ref_only_updates + batch_updates
        touched_months = sorted(mk for mk, _ in ordered)
        orig_snapshots = {}
        for mk, _ in ordered:
            p = month_file(mk)
            orig_snapshots[mk] = p.read_bytes() if p.exists() else None
        written_months = []
        try:
            for mk, data in ordered:
                p = month_file(mk)
                written_months.append(mk)
                if not data["transactions"] and not data["imports"]:
                    if p.exists():
                        _unlink_with_retry(p)
                    with _CACHE_LOCK:
                        _MONTH_CACHE.pop(str(p), None)
                        _TREND_CACHE["key"] = None
                        _TREND_CACHE["value"] = None
                else:
                    save_month(data)
        except Exception:
            for mk in reversed(written_months):
                p = month_file(mk)
                snap = orig_snapshots.get(mk)
                try:
                    if snap is None:
                        _unlink_with_retry(p)
                    else:
                        p.parent.mkdir(parents=True, exist_ok=True)
                        fd, tmp_name = tempfile.mkstemp(prefix=p.name + ".", suffix=".tmp", dir=str(p.parent))
                        try:
                            with os.fdopen(fd, "wb") as f:
                                f.write(snap)
                                f.flush()
                                os.fsync(f.fileno())
                            _replace_with_retry(tmp_name, p)
                            tmp_name = None
                        finally:
                            if tmp_name:
                                try:
                                    os.unlink(tmp_name)
                                except OSError:
                                    pass
                except OSError:
                    pass
                with _CACHE_LOCK:
                    _MONTH_CACHE.pop(str(p), None)
            with _CACHE_LOCK:
                _TREND_CACHE["key"] = None
                _TREND_CACHE["value"] = None
            raise
    return {"ok": True, "batch_id": bid, "removed": len(removed_ids), "months": touched_months}


def _format_merchant_rules(rules):
    items = [
        {"merchant": k, "cat": v, "match": "exact"}
        for k, v in (rules.get("merchant_overrides") or {}).items()
    ]
    items.extend(
        {"merchant": k, "cat": v, "match": "contains"}
        for k, v in (rules.get("merchant_contains") or {}).items()
    )
    items.sort(key=lambda it: (0 if it["match"] == "exact" else 1, it["merchant"].lower()))
    return items


def list_merchant_rules():
    """返回已保存的商户分类覆盖规则（精确 + 包含关键词）、自转钱包关键词与可选分类。"""
    rules = load_rules()
    return {
        "ok": True,
        "rules": _format_merchant_rules(rules),
        "self_wallet_keywords": list(rules.get("self_wallet_keywords") or []),
        "categories": _all_allowed_categories(rules),
        "spend_categories": list(rules.get("spend_categories") or []),
        "income_categories": list(rules.get("income_categories") or []),
        "non_spend_categories": list(rules.get("non_spend_categories") or []),
    }


def save_merchant_rule(merchant, cat, apply_existing=False, match="exact"):
    """新增或更新单条商户分类规则（exact 或 contains）；可选同步刷新历史未手动改过的流水。"""
    key = str(merchant or "").strip()
    if not key:
        raise ValueError("请填写商家名称或关键词")
    mode = str(match or "exact").strip().lower()
    if mode not in ("exact", "contains"):
        raise ValueError("无效的匹配模式")
    cat = str(cat or "").strip()
    with _WRITE_LOCK:
        rules = load_rules()
        allowed = set(_all_allowed_categories(rules))
        if cat not in allowed:
            raise ValueError(f"无效分类: {cat}")
        bucket = "merchant_contains" if mode == "contains" else "merchant_overrides"
        rules.setdefault(bucket, {})[key] = cat
        save_rules(rules)
        updated_txns = 0
        if apply_existing:
            exact_ov = rules.get("merchant_overrides") or {}
            amt_filter = None
            match_merch = key
            if mode == "exact" and "|" in key:
                parts = key.rsplit("|", 1)
                try:
                    amt_filter = round(float(parts[1]), 2)
                    match_merch = parts[0]
                except ValueError:
                    amt_filter = None
            key_low = key.lower()
            for m in all_months():
                data = load_month(m)
                hit = False
                for t in data.get("transactions", []):
                    if t.get("dup_of") or t.get("manual"):
                        continue
                    tm = (t.get("merchant") or "").strip()
                    if mode == "exact":
                        if tm != match_merch:
                            continue
                        if amt_filter is not None and abs(float(t.get("amount") or 0) - amt_filter) > 0.005:
                            continue
                    else:
                        if not tm or key_low not in tm.lower():
                            continue
                        amt_key = f"{tm}|{float(t.get('amount') or 0):.2f}"
                        if amt_key in exact_ov or tm in exact_ov:
                            continue
                    _apply_cat_to_txn(t, cat, rules)
                    t["manual"] = False
                    updated_txns += 1
                    hit = True
                if hit:
                    save_month(data)
        items = _format_merchant_rules(rules)
    return {"ok": True, "rules": items, "updated_txns": updated_txns}


def delete_merchant_rule(merchant, match="exact"):
    """删除单条已保存的商户分类规则（exact 或 contains）。"""
    key = str(merchant or "").strip()
    if not key:
        raise ValueError("缺少商家名称")
    mode = str(match or "exact").strip().lower()
    if mode not in ("exact", "contains"):
        raise ValueError("无效的匹配模式")
    bucket = "merchant_contains" if mode == "contains" else "merchant_overrides"
    with _WRITE_LOCK:
        rules = load_rules()
        d = dict(rules.get(bucket) or {})
        removed = d.pop(key, None) is not None
        if removed:
            rules[bucket] = d
            save_rules(rules)
        items = _format_merchant_rules(rules)
    return {"ok": True, "removed": removed, "rules": items}


def save_self_wallet_keywords(keywords, apply_existing=False):
    """保存用户自定义自转钱包关键词；可选同步重算历史非手动流水。"""
    if not isinstance(keywords, list):
        raise ValueError("关键词格式错误")
    cleaned = []
    seen = set()
    for raw in keywords:
        kw = str(raw or "").strip()
        if kw and kw.lower() not in seen:
            seen.add(kw.lower())
            cleaned.append(kw)
    with _WRITE_LOCK:
        rules = load_rules()
        rules["self_wallet_keywords"] = cleaned
        save_rules(rules)
        updated_txns = 0
        if apply_existing and cleaned:
            for m in all_months():
                data = load_month(m)
                hit = False
                for t in data.get("transactions", []):
                    if t.get("dup_of") or t.get("manual"):
                        continue
                    if t.get("type") not in ("expense", "income"):
                        continue
                    m_name = (t.get("merchant") or "").strip()
                    d_text = f"{t.get('desc') or ''} {t.get('raw_cat') or ''}"
                    if t.get("type") == "income" and any(k in d_text for k in ("收益", "利息", "分红")):
                        continue
                    if any(k in m_name for k in cleaned):
                        t["type"] = "transfer"
                        t["cat"] = "内部划转"
                        updated_txns += 1
                        hit = True
                if hit:
                    save_month(data)
    return {"ok": True, "self_wallet_keywords": cleaned, "updated_txns": updated_txns}



def _parse_kw_list(keywords):
    if keywords is None:
        return []
    raw_list = keywords if isinstance(keywords, list) else re.split(r"[,，、;\s]+", str(keywords))
    out, seen = [], set()
    for item in raw_list:
        s = str(item or "").strip()
        if s and s.lower() not in seen:
            seen.add(s.lower())
            out.append(s)
    return out


def add_spend_category(name, keywords=None):
    """新增自定义消费分类（插入「其他」之前），可选附带自动匹配关键词。"""
    cat = str(name or "").strip()
    if not cat or len(cat) > 20:
        raise ValueError("分类名称须为 1–20 个字符")
    kws = _parse_kw_list(keywords)
    with _WRITE_LOCK:
        rules = load_rules()
        if cat in _all_allowed_categories(rules):
            raise ValueError(f"分类「{cat}」已存在")
        spends = list(rules.get("spend_categories") or [])
        if "其他" in spends:
            spends.insert(spends.index("其他"), cat)
        else:
            spends.append(cat)
        rules["spend_categories"] = spends
        if kws:
            kw_map = dict(rules.get("keywords") or {})
            kw_map[cat] = kws
            rules["keywords"] = kw_map
        save_rules(rules)
        return {
            "ok": True,
            "name": cat,
            "spend_categories": list(rules["spend_categories"]),
            "income_categories": list(rules.get("income_categories") or []),
            "categories": _all_allowed_categories(rules),
        }


def delete_spend_category(name):
    """删除自定义消费分类（保留「其他」兜底，不修改历史账单文件）。"""
    cat = str(name or "").strip()
    if not cat:
        raise ValueError("缺少分类名称")
    if cat == "其他":
        raise ValueError("「其他」为兜底分类，不可删除")
    with _WRITE_LOCK:
        rules = load_rules()
        spends = list(rules.get("spend_categories") or [])
        if cat not in spends:
            raise ValueError(f"未找到消费分类：{cat}")
        if len(spends) <= 2:
            raise ValueError("至少保留 2 个消费分类")
        spends.remove(cat)
        rules["spend_categories"] = spends
        for bkey in ("monthly_budgets", "budgets"):
            if isinstance(rules.get(bkey), dict) and cat in rules[bkey]:
                b = dict(rules[bkey])
                b.pop(cat, None)
                rules[bkey] = b
        if isinstance(rules.get("keywords"), dict) and cat in rules["keywords"]:
            km = dict(rules["keywords"])
            km.pop(cat, None)
            rules["keywords"] = km
        for rkey in ("merchant_overrides", "merchant_contains", "person_rules"):
            if isinstance(rules.get(rkey), dict):
                cleaned_map = {k: v for k, v in rules[rkey].items() if v != cat}
                if len(cleaned_map) != len(rules[rkey]):
                    rules[rkey] = cleaned_map
        if isinstance(rules.get("alipay_category_map"), dict):
            amap = dict(rules["alipay_category_map"])
            changed_a = False
            for k, v in list(amap.items()):
                if v == cat:
                    amap[k] = None
                    changed_a = True
            if changed_a:
                rules["alipay_category_map"] = amap
        for bcat_key in ("bank_transfer_rent_cat", "bank_transfer_other_cat"):
            if rules.get(bcat_key) == cat:
                rules[bcat_key] = "其他"
        save_rules(rules)
        return {
            "ok": True,
            "removed": cat,
            "spend_categories": list(rules["spend_categories"]),
            "income_categories": list(rules.get("income_categories") or []),
            "categories": _all_allowed_categories(rules),
        }


def dismiss_recurring(key):
    k = str(key or "").strip()
    if not k:
        raise ValueError("缺少忽略键")
    with _WRITE_LOCK:
        rules = load_rules()
        arr = list(rules.get("recurring_dismissed") or [])
        if k not in arr:
            arr.append(k)
        rules["recurring_dismissed"] = arr
        save_rules(rules)
    return {"ok": True, "dismissed_count": len(arr)}


def restore_recurring():
    with _WRITE_LOCK:
        rules = load_rules()
        rules["recurring_dismissed"] = []
        save_rules(rules)
    return {"ok": True, "dismissed_count": 0}


def save_budgets(budgets):
    if not isinstance(budgets, dict):
        raise ValueError("预算数据格式错误")
    with _WRITE_LOCK:
        rules = load_rules()
        allowed = set(rules.get("spend_categories") or [])
        cleaned = {}
        for cat, val in budgets.items():
            if cat not in allowed:
                raise ValueError(f"无效支出分类: {cat}")
            if val in (None, ""):
                continue
            try:
                val_f = float(val)
            except (TypeError, ValueError):
                raise ValueError(f"预算必须为有效数字: {cat}")
            if not math.isfinite(val_f):
                raise ValueError(f"预算必须为有限数字: {cat}")
            num = round(val_f, 2)
            if num < 0:
                raise ValueError(f"预算不能为负数: {cat}")
            if num > 0:
                cleaned[cat] = num
        rules["monthly_budgets"] = cleaned
        base_cur_b, _ = _fx_context()
        rules["budgets_currency"] = base_cur_b
        save_rules(rules)
    return {"ok": True, "budgets": cleaned}


def bulk_update_txns(items, cat=None, note=None):
    """批量修改多笔交易的分类/备注，按月分组单次写盘。"""
    if not isinstance(items, list) or not items:
        raise ValueError("未选择任何交易")
    if not cat and note is None:
        raise ValueError("缺少要修改的字段")
    by_month = {}
    for it in items:
        if not isinstance(it, dict):
            continue
        m = _validate_month(it.get("month"))
        tid = str(it.get("id") or "").strip()
        if tid:
            by_month.setdefault(m, set()).add(tid)
    if not by_month:
        raise ValueError("未找到有效交易 ID")
    with _WRITE_LOCK:
        rules = _load_rules_cached()
        updated = 0
        for m, id_set in sorted(by_month.items()):
            data = load_month(m)
            hit = False
            for t in data["transactions"]:
                if t.get("id") in id_set:
                    if cat:
                        _apply_cat_to_txn(t, cat, rules)
                    if note is not None:
                        t["note"] = note
                    updated += 1
                    hit = True
            if hit:
                save_month(data)
    return {"ok": True, "updated": updated}


def delete_manual_txn(month, tid):
    """仅允许删除手动录入的交易，禁止误删导入的微信/支付宝/银行流水。"""
    m = _validate_month(month)
    tid = str(tid or "").strip()
    if not tid:
        raise ValueError("缺少交易 ID")
    with _WRITE_LOCK:
        data = load_month(m)
        target = next((t for t in data["transactions"] if t.get("id") == tid), None)
        if not target:
            raise ValueError("未找到该笔交易")
        if target.get("platform") != "手动记账" and target.get("source_file") != "manual":
            raise ValueError("仅允许删除手动录入的记录")
        data["transactions"] = [t for t in data["transactions"] if t.get("id") != tid]
        p = month_file(m)
        if not data["transactions"] and not data.get("imports"):
            if p.exists():
                _unlink_with_retry(p)
            with _CACHE_LOCK:
                _MONTH_CACHE.pop(str(p), None)
                _TREND_CACHE["key"] = None
                _TREND_CACHE["value"] = None
        else:
            save_month(data)
        for mk in all_months():
            mdata = load_month(mk)
            changed = False
            for t in mdata.get("transactions") or []:
                if t.get("dup_of") == tid:
                    t["dup_of"] = None
                    changed = True
            if changed:
                save_month(mdata)
    return {"ok": True, "month": m, "id": tid}
