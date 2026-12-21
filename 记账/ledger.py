# -*- coding: utf-8 -*-
"""记账核心：入库、自动分类、查重、汇总。"""
import copy
import hashlib
import json
import os
import re
import shutil
import statistics
import sys
import tempfile
import threading
import uuid
from collections import Counter
from datetime import date, datetime, timedelta
from pathlib import Path

from importers import BANK_NAMES, PLATFORM_BANK, is_bank_platform, parse_file_with_meta

_root_env = os.environ.get("FINANCE_ROOT")
BASE = Path(_root_env) / "记账" if _root_env else Path(__file__).resolve().parent
DATA = BASE / "data"
RULES_PATH = BASE / "rules.json"

SPEND_TYPES = ("expense", "refund")


# ---------------- 存取 ----------------

_MONTH_CACHE = {}
_RULES_CACHE = {"key": None, "value": None}
_WRITE_LOCK = threading.RLock()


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
        bundled = Path(sys._MEIPASS) / "记账" / "rules.json"
        if bundled.exists():
            path.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(bundled, path)
    if not path.exists():
        example = path.with_name("rules.example.json")
        if example.exists():
            path = example
    st = path.stat()
    key = (str(path), st.st_mtime_ns, st.st_size)
    if _RULES_CACHE["key"] == key and _RULES_CACHE["value"] is not None:
        return _RULES_CACHE["value"]
    with open(path, encoding="utf-8") as f:
        data = json.load(f)
    _RULES_CACHE["key"] = key
    _RULES_CACHE["value"] = data
    return data


def load_rules():
    return copy.deepcopy(_load_rules_cached())


def _atomic_write_json(path, data, indent=2):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp_name = tempfile.mkstemp(
        prefix=path.name + ".", suffix=".tmp", dir=str(path.parent)
    )
    try:
        with os.fdopen(fd, "w", encoding="utf-8", newline="\n") as f:
            json.dump(data, f, ensure_ascii=False, indent=indent)
            f.write("\n")
            f.flush()
            os.fsync(f.fileno())
        _backup_existing(path)
        os.replace(tmp_name, path)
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
        _RULES_CACHE["key"] = None
        _RULES_CACHE["value"] = None
        _TREND_CACHE["key"] = None
        _TREND_CACHE["value"] = None


def _validate_month(month):
    if not re.fullmatch(r"\d{4}-\d{2}", str(month or "")):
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
    cached = _MONTH_CACHE.get(str(p))
    if cached and cached[0] == key:
        return cached[1]
    with open(p, encoding="utf-8") as f:
        data = json.load(f)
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
        _MONTH_CACHE.pop(str(p), None)
        _TREND_CACHE["key"] = None
        _TREND_CACHE["value"] = None


def all_months():
    if not DATA.exists():
        return []
    return sorted(p.stem for p in DATA.glob("*.json") if p.stem[:4].isdigit())


def load_all():
    months = {}
    for m in all_months():
        months[m] = load_month(m)
    return months


# ---------------- 分类 ----------------

def _match_keywords(text, keywords, rules):
    for cat, kws in keywords.items():
        for kw in kws:
            if kw and kw.lower() in text.lower():
                return cat
    return None


def _override_cat(txn, rules):
    merchant = (txn.get("merchant") or "").strip()
    overrides = rules.get("merchant_overrides", {})
    # 银行侧商家名打码（***），只按「商家 + 金额」记忆，避免把同名的其他转账也改掉
    amt_key = f"{merchant}|{float(txn.get('amount') or 0):.2f}"
    if amt_key in overrides:
        return overrides[amt_key]
    return overrides.get(merchant)


def _person_cat(txn, rules):
    text = f"{txn.get('merchant') or ''} {txn.get('desc') or ''}".lower()
    for name, cat in (rules.get("person_rules") or {}).items():
        if name.lower() in text:
            return cat
    return None


def classify(txn, rules):
    merchant = (txn.get("merchant") or "").strip()
    text = " ".join(str(txn.get(k) or "") for k in ("merchant", "desc", "raw_cat"))
    ov = _override_cat(txn, rules)
    if ov:
        return ov
    pc = _person_cat(txn, rules)
    if pc and txn.get("type") != "income":
        return pc

    typ = txn["type"]
    if typ == "investment":
        return "投资"
    if typ == "repayment":
        return "还款"
    if typ == "transfer" or typ == "neutral":
        return "内部划转"
    if typ == "income":
        salary = rules.get("salary_keywords", [])
        if any(k in text for k in salary):
            return "工资"
        return "其他收入"
    if typ == "refund":
        raw = txn.get("raw_cat") or ""
        amap = rules.get("alipay_category_map", {})
        if txn.get("platform") == "支付宝" and raw in amap and amap[raw] and amap[raw] != "退款":
            return amap[raw]
        cat = _match_keywords(text, rules["keywords"], rules)
        return cat or "其他"
    # expense
    raw = txn.get("raw_cat") or ""
    amap = rules.get("alipay_category_map", {})
    if txn["platform"] == "支付宝" and raw in amap and amap[raw]:
        return amap[raw]
    cat = _match_keywords(text, rules["keywords"], rules)
    if cat:
        return cat
    if "缴费" in raw:
        return "水电燃气"
    return "其他"


# ---------------- 查重 / 入库 ----------------

def _date(s):
    return datetime.strptime(s[:10], "%Y-%m-%d")


def _pay_is_card(pay):
    p = pay or ""
    return any(k in p for k in ("银行", "储蓄卡", "借记卡", "信用卡", "建行", "招行", "工行", "农行", "中行", "交行", "邮储"))


def _type_compatible(bank_type, plat_type, bank_raw_cat="", plat_status=""):
    if bank_type == "expense" and plat_type == "neutral" and plat_status == "交易关闭":
        return True
    if bank_type == "refund" and plat_type == "neutral" and plat_status == "退款成功":
        return True
    if bank_raw_cat in ("充值", "缴费"):
        return plat_type in ("transfer", "neutral", "expense")
    if bank_type == "transfer" and bank_raw_cat == "银联入账":
        return plat_type in ("transfer", "neutral", "investment")
    if bank_type in ("transfer", "neutral"):
        return plat_type in ("transfer", "neutral")
    if bank_type == "expense":
        return plat_type in ("expense", "repayment", "investment")
    return bank_type == plat_type


_TAIL_RE = re.compile(r"[（(](\d{4})[)）]")


def _extract_bank_name(text):
    t = text or ""
    for b in BANK_NAMES:
        if b in t:
            return b
    return ""


def _extract_card_tail(pay):
    m = _TAIL_RE.search(pay or "")
    return m.group(1) if m else ""


def _match_bank(bank_txn, candidates, consumed):
    """在平台明细中找同一笔（金额同、日期±2天、银行卡支付、渠道/发卡行/尾号不冲突、唯一最优匹配）。"""
    if bank_txn.get("type") == "income" or bank_txn.get("no_auto_match"):
        return None
    d0 = _date(bank_txn["date"])
    raw_cat = bank_txn.get("raw_cat") or ""
    b_text = f"{bank_txn.get('merchant') or ''} {bank_txn.get('desc') or ''} {bank_txn.get('note') or ''}"
    # 渠道硬线索
    want_plat = None
    if any(k in b_text for k in ("财付通", "微信")):
        want_plat = "微信支付"
    elif any(k in b_text for k in ("支付宝", "蚂蚁")):
        want_plat = "支付宝"
    b_bank = _extract_bank_name(bank_txn.get("pay"))
    b_tail = _extract_card_tail(bank_txn.get("pay"))

    scored = []
    for c in candidates:
        if c["id"] in consumed:
            continue
        if c["type"] == "income":
            continue
        if want_plat and c.get("platform") and c["platform"] != want_plat:
            continue
        if not _type_compatible(bank_txn["type"], c["type"], raw_cat, c.get("status") or ""):
            continue
        if abs(c["amount"] - bank_txn["amount"]) > 0.005:
            continue
        if not _pay_is_card(c.get("pay")):
            continue
        c_bank = _extract_bank_name(c.get("pay"))
        if b_bank and c_bank and b_bank != c_bank:
            continue
        c_tail = _extract_card_tail(c.get("pay"))
        if b_tail and c_tail and b_tail != c_tail:
            continue
        dd = abs((_date(c["date"]) - d0).days)
        if dd > 2:
            continue
        score = (0 if c["type"] == bank_txn["type"] else 1, dd)
        scored.append((score, c))
    if not scored:
        return None
    scored.sort(key=lambda x: x[0])
    best_score = scored[0][0]
    ties = [c for sc, c in scored if sc == best_score]
    # 无唯一最优匹配时不自动合并，避免隐藏真实消费
    if len(ties) > 1:
        return None
    return ties[0]


def _txn_id(r):
    """平台流水 ID：优先交易单号；缺失时用内容指纹，避免空单号撞 ID。"""
    no = str(r.get("trade_no") or "").strip()
    if no:
        return f"{r['platform'][:2]}:{no}"
    key = "|".join(str(r.get(k) or "") for k in
                   ("platform", "time", "date", "amount", "merchant",
                    "desc", "type", "pay", "raw_cat"))
    return f"{r['platform'][:2]}:sha1:{hashlib.sha1(key.encode('utf-8')).hexdigest()[:20]}"


def _file_hash(path):
    h = hashlib.sha1()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def _archive_originals(paths, parsed):
    """把成功解析的原始账单复制到 原始账单/YYYY-MM/，同名同内容跳过。"""
    archived, months = [], []
    for path, item in zip(paths, parsed):
        if not item:
            continue
        _, rows = item
        row_months = [r["date"][:7] for r in rows if r.get("date")]
        if not row_months:
            continue
        month = Counter(row_months).most_common(1)[0][0]
        dest_dir = BASE / "原始账单" / month
        dest_dir.mkdir(parents=True, exist_ok=True)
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
                months.append(month)
        except OSError:
            continue
    return archived, sorted(set(months))


def import_files(paths):
    with _WRITE_LOCK:
        return _import_files(paths)


def _import_files(paths):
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
    report = []
    for path in paths:
        try:
            platform, rows, meta = parse_file_with_meta(path)
            parsed.append((platform, rows))
            report.append({"name": Path(path).name, "platform": platform, "rows": len(rows),
                           "added": 0, "dup": 0, "matched": 0, "closed": 0,
                           "skipped_invalid": meta.get("skipped_invalid", 0),
                           "skipped_zip_entries": meta.get("skipped_zip_entries", 0)})
        except Exception as e:
            parsed.append(None)
            report.append({"name": Path(path).name, "error": str(e)})

    def prepare(r):
        ov = _override_cat(r, rules)
        pc = _person_cat(r, rules)
        r["cat"] = classify(r, rules)
        # 明确归类过的人物或商家+金额，直接计入支出
        if (ov or pc) and r["type"] in ("transfer", "neutral") and r["cat"] in rules["spend_categories"]:
            r["type"] = "expense"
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

    # 第一遍：平台明细（微信/支付宝），它们是主账
    pending_by_month = {}
    platform_new = []
    for (item, rep) in zip(parsed, report):
        if not item:
            continue
        platform, rows = item
        if is_bank_platform(platform):
            continue
        for r in rows:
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

    # 第二遍：银行流水，与平台明细核对
    all_platform = [t for m in months.values() for t in m["transactions"]
                    if not is_bank_platform(t["platform"])]
    all_platform.extend(platform_new)

    for (item, rep) in zip(parsed, report):
        if not item:
            continue
        platform, rows = item
        if not is_bank_platform(platform):
            continue
        for r in rows:
            tid = _txn_id(r)
            if tid in existing_ids:
                rep["dup"] += 1
                continue
            r["id"] = tid
            existing_ids.add(tid)
            prepare(r)
            m = _match_bank(r, all_platform, consumed)
            if m:
                r["dup_of"] = m["id"]
                r["cat"] = m.get("cat") or r["cat"]
                consumed.add(m["id"])
                rep["matched"] += 1
            pending_by_month.setdefault(r["date"][:7], []).append(r)
            rep["added"] += 1

    archived, archive_months = _archive_originals(paths, parsed)

    now = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    for month, txns in pending_by_month.items():
        mdata = months.get(month) or load_month(month)
        mdata["transactions"].extend(txns)
        mdata.setdefault("imports", []).append({"at": now, "added": len(txns)})
        save_month(mdata)
        months[month] = mdata

    # 平台账单晚于银行导入时，回头核对已经存在的银行流水
    platform_all = [t for m in months.values() for t in m["transactions"]
                    if not is_bank_platform(t["platform"])]
    rematched = 0
    touched = []
    for m in months.values():
        hit = False
        for t in m["transactions"]:
            if not is_bank_platform(t["platform"]) or t.get("dup_of") or t["type"] == "income":
                continue
            mm = _match_bank(t, platform_all, consumed)
            if mm:
                t["dup_of"] = mm["id"]
                t["cat"] = mm.get("cat") or t["cat"]
                consumed.add(mm["id"])
                hit = True
                rematched += 1
        if hit:
            touched.append(m)
    for m in touched:
        save_month(m)

    neutralized_months = _neutralize_closed_alipay_refunds(months, rules)
    for m in neutralized_months:
        save_month(m)

    aligned_months = _align_refund_categories(months)
    for m in aligned_months:
        save_month(m)

    return {"ok": True, "files": report,
            "added": sum(r.get("added", 0) for r in report),
            "matched": sum(r.get("matched", 0) for r in report),
            "rematched": rematched,
            "dup": sum(r.get("dup", 0) for r in report),
            "archived": archived,
            "archive_months": archive_months}


def _is_masked_merchant(name):
    s = (name or "").strip()
    return not s or "*" in s or s == "/"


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
            for t in m["transactions"]:
                if not is_bank_platform(t["platform"]) or t.get("dup_of") or t["type"] == "income":
                    continue
                mm = _match_bank(t, platform_all, consumed)
                if mm:
                    t["dup_of"] = mm["id"]
                    t["cat"] = mm.get("cat") or t["cat"]
                    consumed.add(mm["id"])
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
        return float((cfg.get("params") or {}).get("core_spend_alert_monthly", 5200.0))
    except Exception:
        return 5200.0


def _summary_net_and_cats(month, rules):
    """快速计算单月净支出与分类净额（仅用于基线对比，不返回明细）。"""
    txns = _load_month_cached(month).get("transactions", [])
    exp = refund = repay_off = 0.0
    cats = {}
    for t in txns:
        if t.get("dup_of"):
            continue
        typ, amt = t["type"], float(t["amount"])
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
        amt = float(t["amount"])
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
            inv_sum[kind] += float(t["amount"])
            item = _public(t)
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
            pe, pc = _summary_net_and_cats(pm, rules)
            p_exps.append(pe)
            for ck, cv in pc.items():
                p_cats[ck] = p_cats.get(ck, 0.0) + max(0.0, cv)
        avg_e = sum(p_exps) / len(prior_ms)
        compare["avg_expense"] = round(avg_e, 2)
        if avg_e > 0:
            compare["delta_pct"] = round((net_exp - avg_e) / avg_e * 100, 1)
        for ck, cv in cat_sum.items():
            if cv < 300:
                continue
            avg_c = p_cats.get(ck, 0.0) / len(prior_ms)
            if avg_c > 0 and cv >= 1.5 * avg_c and (cv - avg_c) >= 300:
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
        "budgets": rules.get("monthly_budgets") or {},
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
            _public(t) for t in txns
            if t["type"] == "transfer" and is_bank_platform(t["platform"]) and t.get("raw_cat") == "充值"
        ],
        "unreviewed_reimb": [_public(t) for t in txns if _is_unreviewed_reimb(t, rules)],
        "trend": trend(),
        "categories_allowed": rules["spend_categories"] + rules["income_categories"] + ["投资", "还款", "内部划转", "退款"],
        "transactions": [_public(t) for t in (all_txns if include_dups else txns)],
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
            amt = float(t["amount"])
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
                it = _public(t)
                it["kind"] = kind
                inv_items.append(it)
            if typ == "transfer" and is_bank_platform(t.get("platform")) and t.get("raw_cat") == "充值":
                unconfirmed.append(_public(t))
            if _is_unreviewed_reimb(t, rules):
                unreviewed_reimb.append(_public(t))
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
        out_txns.extend(_public(t) for t in (all_t if include_dups else txns))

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
        "budgets": rules.get("monthly_budgets") or {},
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
        "transactions": out_txns,
    }


def _inv_kind(t):
    text = f"{t.get('desc') or ''} {t.get('raw_cat') or ''}"
    if "赎回" in text or "卖出" in text:
        return "sell"
    if "收益" in text or "分红" in text:
        return "income"
    if "自动转入" in text or "转入" in text:
        return "internal"
    if "买入" in text or "申购" in text:
        return "buy"
    return "other"


def _public(t):
    return {k: t.get(k) for k in (
        "id", "time", "date", "platform", "type", "amount", "merchant", "desc",
        "cat", "pay", "status", "note", "dup_of", "manual", "raw_cat", "source_file",
    )}


_TREND_CACHE = {"key": None, "value": None}


def _months_signature():
    if not DATA.exists():
        return ()
    sig = [(p.name, p.stat().st_mtime_ns, p.stat().st_size)
           for p in sorted(DATA.glob("*.json"))]
    if RULES_PATH.exists():
        st = RULES_PATH.stat()
        sig.append((RULES_PATH.name, st.st_mtime_ns, st.st_size))
    return tuple(sig)


def _trend_from(months, limit=12):
    rules = _load_rules_cached()
    keys = sorted(months)[-limit:]
    out = []
    for m in keys:
        inc = exp = raw_reimb = m_repay_offset = 0.0
        for t in months[m]["transactions"]:
            if t.get("dup_of"):
                continue
            if t["type"] == "income":
                if t.get("cat") == "差旅报销":
                    raw_reimb += t["amount"]
                elif t.get("cat") == "代付回款":
                    m_repay_offset += t["amount"]
                else:
                    inc += t["amount"]
            elif t["type"] == "expense":
                exp += t["amount"]
            elif t["type"] == "refund":
                exp -= t["amount"]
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
    if _TREND_CACHE["key"] == sig and _TREND_CACHE["value"] is not None:
        return _TREND_CACHE["value"]
    out = _trend_from({m: _load_month_cached(m) for m in all_months()}, limit)
    _TREND_CACHE["key"] = sig
    _TREND_CACHE["value"] = out
    return out


NON_CORE_CATS = {"人情往来", "旅行"}
LARGE_NON_CORE_THRESHOLD = 1000.0


def rolling_cashflow(months=12):
    """近 N 个月实际收支与分类合计（含差旅报销对冲与核心/非核心拆分）。"""
    rules = _load_rules_cached()
    keys = all_months()[-months:]
    all_data = {m: _load_month_cached(m) for m in keys}
    salary_income = other_income = reimb_total = reimb_allow_total = repay_offset_total = expense = core_expense = non_core_expense = inv_buy = inv_sell = 0.0
    cats = {}
    for m in keys:
        m_raw_reimb = 0.0
        txns = [t for t in all_data[m]["transactions"] if not t.get("dup_of")]
        # 记录窗口内大额非核心消费，供同商户/同分类部分退款继承非核心桶
        non_core_exps = [
            t for t in txns
            if t["type"] == "expense"
            and ((t.get("cat") or "其他") not in ("住房",) and float(t["amount"]) >= LARGE_NON_CORE_THRESHOLD
                 or (t.get("cat") or "其他") in NON_CORE_CATS)
        ]
        for t in txns:
            typ, amt = t["type"], float(t["amount"])
            if typ == "income":
                cat = t.get("cat") or "其他收入"
                if cat == "差旅报销":
                    m_raw_reimb += amt
                elif cat == "代付回款":
                    repay_offset_total += amt
                elif cat == "工资":
                    salary_income += amt
                else:
                    other_income += amt
            elif typ == "expense":
                expense += amt
                cat = t.get("cat") or "其他"
                cats[cat] = cats.get(cat, 0.0) + amt
                if cat in NON_CORE_CATS or (cat != "住房" and amt >= LARGE_NON_CORE_THRESHOLD):
                    non_core_expense += amt
                else:
                    core_expense += amt
            elif typ == "refund":
                expense -= amt
                cat = t.get("cat") or "其他"
                cats[cat] = cats.get(cat, 0.0) - amt
                merch = (t.get("merchant") or "").strip()
                inherits_non_core = any(
                    (e.get("cat") or "其他") == cat
                    and float(e["amount"]) + 0.005 >= amt
                    and ((merch and (e.get("merchant") or "").strip() == merch)
                         or _is_masked_merchant(merch) or _is_masked_merchant(e.get("merchant")))
                    for e in non_core_exps
                )
                if cat in NON_CORE_CATS or (cat != "住房" and amt >= LARGE_NON_CORE_THRESHOLD) or inherits_non_core:
                    non_core_expense -= amt
                else:
                    core_expense -= amt
            elif typ == "investment":
                kind = _inv_kind(t)
                if kind == "buy":
                    inv_buy += amt
                elif kind == "sell":
                    inv_sell += amt
        m_allow, m_reimb = _split_reimb_allowance(m_raw_reimb, rules)
        salary_income += m_allow
        reimb_allow_total += m_allow
        reimb_total += m_reimb
    n = len(keys)
    if n == 0:
        return {
            "as_of": None, "months": 0, "partial": True,
            "income_total": 0.0, "expense_total": 0.0,
            "salary_income_total": 0.0, "other_income_total": 0.0,
            "reimbursement_total": 0.0, "reimb_allowance_total": 0.0,
            "repay_offset_total": 0.0,
            "gross_income_total": 0.0, "gross_expense_total": 0.0,
            "core_expense_total": 0.0, "non_core_expense_total": 0.0,
            "inv_buy_total": 0.0, "inv_sell_total": 0.0, "inv_net_total": 0.0,
            "income_month_avg": 0.0, "expense_month_avg": 0.0,
            "core_expense_month_avg": 0.0, "core_spend_alert": False, "core_spend_note": "",
            "annualized_income": 0.0, "annualized_salary": 0.0, "annualized_expense": 0.0,
            "categories": {}, "months_list": [],
        }
    income_net = salary_income + other_income
    expense_net = max(0.0, expense - reimb_total - repay_offset_total)
    travel_cat = max(0.0, cats.get("旅行", 0.0))
    reimb_non_core = min(reimb_total, travel_cat)
    reimb_core = reimb_total - reimb_non_core
    core_after_reimb = max(0.0, core_expense - reimb_core)
    non_core_after_reimb = max(0.0, non_core_expense - reimb_non_core)
    offset_non_core = min(repay_offset_total, non_core_after_reimb)
    offset_core = repay_offset_total - offset_non_core
    non_core_expense_net = max(0.0, non_core_after_reimb - offset_non_core)
    core_expense_net = max(0.0, core_after_reimb - offset_core)

    avg_in, avg_exp = income_net / n, expense_net / n
    core_avg = round(core_expense_net / n, 2)
    thresh = _core_spend_threshold()
    core_alert = bool(n >= 3 and core_avg > thresh)
    core_note = (f"近 {n} 个月核心消费月均 ¥{core_avg:,.0f} > ¥{thresh:,.0f}，建议重算 FI 支出基线"
                 if core_alert else "")
    return {
        "as_of": keys[-1],
        "months": n,
        "partial": n < months,
        "income_total": round(income_net, 2),
        "expense_total": round(expense_net, 2),
        "salary_income_total": round(salary_income, 2),
        "other_income_total": round(other_income, 2),
        "reimbursement_total": round(reimb_total, 2),
        "reimb_allowance_total": round(reimb_allow_total, 2),
        "repay_offset_total": round(repay_offset_total, 2),
        "gross_income_total": round(income_net + reimb_total + repay_offset_total, 2),
        "gross_expense_total": round(expense, 2),
        "core_expense_total": round(core_expense_net, 2),
        "non_core_expense_total": round(non_core_expense_net, 2),
        "inv_buy_total": round(inv_buy, 2),
        "inv_sell_total": round(inv_sell, 2),
        "inv_net_total": round(inv_buy - inv_sell, 2),
        "income_month_avg": round(avg_in, 2),
        "expense_month_avg": round(avg_exp, 2),
        "core_expense_month_avg": core_avg,
        "core_spend_alert": core_alert,
        "core_spend_note": core_note,
        "annualized_income": round(avg_in * 12, 2),
        "annualized_salary": round(salary_income / n * 12, 2),
        "annualized_expense": round(avg_exp * 12, 2),
        "categories": {k: round(v, 2) for k, v in cats.items() if abs(v) > 0.004},
        "months_list": keys,
    }


def investment_reconcile(dca_plan, month=None):
    """按支付宝投资流水与定投计划做月度金额对账告警（不推份额）。"""
    ms = all_months()
    if not ms:
        return {"alert": False, "status": "no_data", "month": None}
    m = month if (month and month in ms) else ms[-1]
    txns = [t for t in _load_month_cached(m).get("transactions", [])
            if not t.get("dup_of") and t.get("type") == "investment" and t.get("platform") == "支付宝"]
    buy = sell = 0.0
    for t in txns:
        kind = _inv_kind(t)
        amt = float(t.get("amount") or 0)
        if kind == "buy":
            buy += amt
        elif kind == "sell":
            sell += amt
    expected = sum(float(it.get("amount", 0)) for it in (dca_plan or {}).get("items", []))
    start_ym = ((dca_plan or {}).get("start") or "")[:7]
    if start_ym and m < start_ym:
        return {
            "alert": False,
            "status": "pre_dca",
            "month": m,
            "actual_buy": round(buy, 2),
            "actual_sell": round(sell, 2),
            "expected_buy": round(expected, 2),
            "diff": 0.0,
            "message": "",
        }
    diff = round(buy - expected, 2)
    alert = bool(abs(diff) > 50.0 or sell > 0.0)
    parts = []
    if abs(diff) > 50.0:
        parts.append(f"支付宝买入 ¥{buy:,.0f} 与定投计划 ¥{expected:,.0f} 相差 {diff:+,.0f}")
    if sell > 0.0:
        parts.append(f"存在赎回 ¥{sell:,.0f}")
    msg = f"{m} " + "、".join(parts) + "，请去投资页「校准」核对份额" if alert else ""
    return {
        "alert": alert,
        "status": "checked",
        "month": m,
        "actual_buy": round(buy, 2),
        "actual_sell": round(sell, 2),
        "expected_buy": round(expected, 2),
        "diff": diff,
        "message": msg,
    }


DASH_EXPENSE_CATS = ["房租", "网购日用", "旅行", "通勤交通", "餐饮",
                     "人情往来", "水电燃气", "通讯", "娱乐/医疗/其他"]
EXPENSE_MAP = {
    "住房": "房租",
    "餐饮": "餐饮",
    "购物": "网购日用", "日用": "网购日用", "订阅服务": "网购日用",
    "交通": "通勤交通",
    "旅行": "旅行",
    "人情往来": "人情往来",
    "水电燃气": "水电燃气",
    "通讯": "通讯",
    "娱乐": "娱乐/医疗/其他", "医疗": "娱乐/医疗/其他",
    "学习": "娱乐/医疗/其他", "其他": "娱乐/医疗/其他",
}


def dashboard_cashflow(months=12):
    """生成写入 data.json.cashflow_actual 的结构；无数据时返回 None。"""
    cf = rolling_cashflow(months)
    n = cf.get("months") or 0
    if n <= 0:
        return None
    cats = {k: 0.0 for k in DASH_EXPENSE_CATS}
    for cat, amt in (cf.get("categories") or {}).items():
        cats[EXPENSE_MAP.get(cat, "娱乐/医疗/其他")] += amt
    cf["expenses"] = sorted(
        [{"name": k, "value": round(v / n * 12, 2)} for k, v in cats.items() if abs(v) > 0.004],
        key=lambda x: -x["value"],
    )
    cf["note"] = (f"按已导入 {n} 个月折算；满 12 个月后改为真实 12 个月合计"
                  if cf.get("partial") else "近 12 个月记账实际")
    return cf


def pending_counts():
    """返回最新月份的待分类、未核对银行转出与待确认公司其他款项计数（纯标准库）。"""
    ms = all_months()
    if not ms:
        return {"pending": 0, "unconfirmed": 0, "unreviewed_reimb": 0, "month": None}
    m = ms[-1]
    txns = [t for t in _load_month_cached(m).get("transactions", []) if not t.get("dup_of")]
    pending = sum(1 for t in txns if t.get("type") == "expense" and (not t.get("cat") or t.get("cat") == "其他"))
    unconfirmed = sum(1 for t in txns if t.get("type") == "transfer" and is_bank_platform(t.get("platform")) and t.get("raw_cat") == "充值")
    rules = load_rules()
    unreviewed_reimb = sum(1 for t in txns if _is_unreviewed_reimb(t, rules))
    return {"pending": pending, "unconfirmed": unconfirmed, "unreviewed_reimb": unreviewed_reimb, "month": m}


def add_manual_txn(date_str, txn_type, cat, amount, merchant, desc="", note="", pay="手动记账"):
    """手动录入单笔日常收支（现金/AA 等补充流水）。"""
    try:
        d_parsed = datetime.strptime(str(date_str or "").strip(), "%Y-%m-%d")
    except ValueError:
        raise ValueError(f"无效日期格式（需 YYYY-MM-DD）: {date_str}")
    if txn_type not in ("expense", "income"):
        raise ValueError(f"不支持的记账类型: {txn_type}")
    amt = round(float(amount), 2)
    if amt <= 0:
        raise ValueError("金额必须大于 0")
    rules = load_rules()
    allowed = rules["spend_categories"] if txn_type == "expense" else rules["income_categories"]
    if cat not in allowed:
        raise ValueError(f"分类不在允许范围内: {cat}")
    merch = (merchant or "").strip() or "手动记账"
    month = d_parsed.strftime("%Y-%m")
    tid = f"手动:{uuid.uuid4().hex[:10]}"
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
    with _WRITE_LOCK:
        data = load_month(month)
        data["transactions"].append(txn)
        save_month(data)
        _TREND_CACHE["key"] = None
        _TREND_CACHE["value"] = None
    return {"ok": True, "id": tid, "month": month}


def update_txn(month, tid, cat=None, note=None, remember=False, apply_same_merchant=False):
    with _WRITE_LOCK:
        return _update_txn(month, tid, cat=cat, note=note, remember=remember,
                           apply_same_merchant=apply_same_merchant)


def _apply_cat_to_txn(t, cat, rules):
    t["cat"] = cat
    t["manual"] = True
    if cat == "投资":
        t["type"] = "investment"
    elif cat == "还款":
        t["type"] = "repayment"
    elif cat == "退款":
        t["type"] = "refund"
    elif cat == "内部划转":
        t["type"] = "transfer"
    elif cat in rules["spend_categories"]:
        if t.get("type") != "refund":
            t["type"] = "expense"
    elif cat in rules["income_categories"]:
        t["type"] = "income"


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


# ---------------- 清洗 / 覆盖率 / 周期雷达 / 预算 / 批量 ----------------

_MERCHANT_PREFIX_RE = re.compile(r"^(?:微信转账|财付通|支付宝|微信支付|美团支付|网联清算)\s*[-—:：]\s*")
_MERCHANT_NOISE_RE = re.compile(r"(?:\(\d{4,}\)|（\d{4,}）|第\d+分店|\b\d{6,}\b)")


def clean_merchant(name):
    """确定性商家名清洗：去除通道前缀、长串单号/尾号与多余空白。"""
    raw = str(name or "").strip()
    if not raw:
        return ""
    s = _MERCHANT_PREFIX_RE.sub("", raw)
    s = _MERCHANT_NOISE_RE.sub(" ", s)
    s = re.sub(r"\s+", " ", s).strip(" -—_/|·")
    return s if len(s) >= 2 else raw


COVERAGE_CHANNELS = ("微信支付", "支付宝", PLATFORM_BANK)


def coverage(months=12):
    """统计近 N 个自然月 × 3 渠道（微信/支付宝/银行卡）账单覆盖率与缺漏。"""
    ms = all_months()
    if not ms:
        return {"months": [], "channels": list(COVERAGE_CHANNELS), "total_slots": 0, "covered_slots": 0, "missing_items": []}
    picked = ms[-months:]
    rows = []
    missing_items = []
    total_slots = covered_slots = 0
    for m in picked:
        counts = {c: 0 for c in COVERAGE_CHANNELS}
        for t in _load_month_cached(m).get("transactions", []):
            p = t.get("platform")
            if is_bank_platform(p):
                counts[PLATFORM_BANK] += 1
            elif p in counts:
                counts[p] += 1
        missing = [c for c in COVERAGE_CHANNELS if counts[c] == 0]
        total_slots += len(COVERAGE_CHANNELS)
        covered_slots += len(COVERAGE_CHANNELS) - len(missing)
        for c in missing:
            missing_items.append({"month": m, "platform": c})
        rows.append({"month": m, "counts": counts, "missing": missing})
    return {
        "months": rows,
        "channels": list(COVERAGE_CHANNELS),
        "total_slots": total_slots,
        "covered_slots": covered_slots,
        "missing_items": missing_items,
    }


_FAST_RECUR_CATS = {"订阅服务", "住房", "通讯"}


def detect_recurring(months=12):
    """识别近 N 个月的周期固定支出，并标出 ≥10% 涨价/变动（参考 Sure RecurringTransaction + PriceChange）。"""
    rules = _load_rules_cached()
    dismissed = set(rules.get("recurring_dismissed") or [])
    keys = all_months()[-months:]
    if not keys:
        return {"items": [], "monthly_total": 0.0, "annual_total": 0.0, "dismissed_count": len(dismissed)}

    by_merch = {}
    for m in keys:
        for t in _load_month_cached(m).get("transactions", []):
            if t.get("dup_of") or t.get("type") != "expense":
                continue
            amt = float(t.get("amount") or 0)
            if amt < 5.0:
                continue
            raw_m = (t.get("merchant") or "").strip()
            if _is_masked_merchant(raw_m):
                continue
            cm = clean_merchant(raw_m)
            if len(cm) < 2:
                continue
            by_merch.setdefault(cm, []).append((m, t.get("date") or "", amt, t.get("cat") or "其他"))

    items = []
    for cm, txns in by_merch.items():
        txns.sort(key=lambda x: x[1])
        clusters = []
        for row in txns:
            amt = row[2]
            placed = False
            for cl in clusters:
                med = statistics.median(x[2] for x in cl)
                if med > 0 and abs(amt - med) / med <= 0.15:
                    cl.append(row)
                    placed = True
                    break
            if not placed:
                clusters.append([row])

        for cl in clusters:
            distinct_months = sorted({x[0] for x in cl})
            cats = Counter(x[3] for x in cl)
            top_cat = cats.most_common(1)[0][0]
            min_m = 2 if top_cat in _FAST_RECUR_CATS else 3
            if len(distinct_months) < min_m:
                continue
            # 取每月最新一笔做价格对比，避免同月重复扣款干扰
            per_month = {}
            for row in cl:
                per_month[row[0]] = row
            seq = [per_month[mm] for mm in sorted(per_month)]
            med_amt = round(statistics.median(x[2] for x in seq), 2)
            key = f"{cm}|{int(round(med_amt))}"
            if key in dismissed:
                continue
            latest_m, latest_d, latest_amt, _ = seq[-1]
            price_change_pct = None
            if len(seq) >= 3:
                prev_med = statistics.median(x[2] for x in seq[:-1])
                if prev_med > 0:
                    price_change_pct = round((latest_amt - prev_med) / prev_med * 100, 1)
            price_alert = bool(price_change_pct is not None and abs(price_change_pct) >= 10.0)
            days = []
            for _, ds, _, _ in seq:
                try:
                    days.append(int(ds[8:10]))
                except (ValueError, IndexError):
                    pass
            typical_day = int(round(statistics.median(days))) if days else 1
            items.append({
                "key": key,
                "merchant": cm,
                "category": top_cat,
                "months_count": len(distinct_months),
                "median_amount": med_amt,
                "latest_amount": round(latest_amt, 2),
                "latest_date": latest_d,
                "typical_day": typical_day,
                "price_change_pct": price_change_pct,
                "price_alert": price_alert,
                "annual_est": round(latest_amt * 12, 2),
            })

    items.sort(key=lambda x: (x["price_alert"], x["latest_date"], x["latest_amount"]), reverse=True)
    monthly_total = round(sum(x["latest_amount"] for x in items), 2)
    return {
        "items": items,
        "monthly_total": monthly_total,
        "annual_total": round(monthly_total * 12, 2),
        "dismissed_count": len(dismissed),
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
            num = round(float(val), 2)
            if num < 0:
                raise ValueError(f"预算不能为负数: {cat}")
            if num > 0:
                cleaned[cat] = num
        rules["monthly_budgets"] = cleaned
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
        save_month(data)
    return {"ok": True, "month": m, "id": tid}
    return {"ok": True, "updated": updated}
