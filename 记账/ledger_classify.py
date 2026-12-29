# -*- coding: utf-8 -*-
"""记账分类、商家名清洗与银行流水匹配子模块（从 ledger.py 拆分）。"""
import hashlib
import re
from datetime import datetime

from importers import BANK_NAMES


# ---------------- 自动分类 ----------------

def _match_keywords(text, keywords, rules):
    t_low = text.lower()
    for cat, kws in keywords.items():
        for kw in kws:
            if not kw:
                continue
            kw_s = str(kw)
            if kw_s.isascii():
                kw_low = kw_s.lower()
                lead = r"(?<![A-Za-z0-9])" if kw_low[0].isalnum() else ""
                if not kw_low[-1].isalnum() or len(kw_low) >= 5:
                    trail = ""
                else:
                    trail = r"(?![A-Za-z0-9])"
                if re.search(rf"{lead}{re.escape(kw_low)}{trail}", t_low):
                    return cat
            elif kw_s.lower() in t_low:
                return cat
    return None


def _override_cat(txn, rules):
    merchant = (txn.get("merchant") or "").strip()
    overrides = rules.get("merchant_overrides", {})
    # 银行侧商家名打码（***），只按「商家 + 金额」记忆，避免把同名的其他转账也改掉
    amt_key = f"{merchant}|{float(txn.get('amount') or 0):.2f}"
    if amt_key in overrides:
        return overrides[amt_key]
    if merchant in overrides:
        return overrides[merchant]
    contains = rules.get("merchant_contains") or {}
    if merchant and contains:
        m_low = merchant.lower()
        for kw in sorted(contains.keys(), key=len, reverse=True):
            if kw and kw.lower() in m_low:
                return contains[kw]
    return None


def _person_cat(txn, rules):
    text = f"{txn.get('merchant') or ''} {txn.get('desc') or ''}".lower()
    for name, cat in (rules.get("person_rules") or {}).items():
        if name.lower() in text:
            return cat
    return None


def classify(txn, rules):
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
        text_low = text.lower()
        if any(k and k.lower() in text_low for k in salary):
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


def _apply_cat_to_txn(t, cat, rules):
    allowed = set(rules.get("spend_categories") or []) | set(rules.get("income_categories") or []) | {"投资", "还款", "退款", "内部划转"}
    if cat not in allowed:
        raise ValueError(f"分类不在允许范围内: {cat}")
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


# ---------------- 查重与银行流水匹配 ----------------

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


def _score_bank_candidates(bank_txn, candidates, consumed):
    """为单笔银行流水打分并筛选最优同日/±2天平台候选。"""
    if bank_txn.get("type") == "income" or bank_txn.get("no_auto_match"):
        return None, []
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
        if (c.get("currency") or "CNY").upper() != (bank_txn.get("currency") or "CNY").upper():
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
        return None, []
    scored.sort(key=lambda x: x[0])
    best_score = scored[0][0]
    ties = [c for sc, c in scored if sc == best_score]
    return best_score, ties


def _match_bank(bank_txn, candidates, consumed):
    """在平台明细中找同一笔（金额同、日期±2天、银行卡支付、渠道/发卡行/尾号不冲突、唯一最优匹配）。"""
    _, ties = _score_bank_candidates(bank_txn, candidates, consumed)
    # 无唯一最优匹配时不自动合并，避免隐藏真实消费
    if len(ties) != 1:
        return None
    return ties[0]


def _match_bank_batch(bank_txns, candidates, consumed):
    """批量匹配银行流水：先处理唯一最优匹配，再对同日同额同卡且笔数相等的平局组按序成对核销。"""
    matches = {}
    unmatched = []
    for b in bank_txns:
        m = _match_bank(b, candidates, consumed)
        if m:
            matches[b["id"]] = m
            consumed.add(m["id"])
        else:
            unmatched.append(b)
    if not unmatched:
        return matches

    groups = {}
    for b in unmatched:
        best_score, ties = _score_bank_candidates(b, candidates, consumed)
        if best_score is not None and best_score[1] == 0 and len(ties) >= 2:
            tie_ids = frozenset(c["id"] for c in ties)
            groups.setdefault(tie_ids, {"banks": [], "cands": {c["id"]: c for c in ties}})
            groups[tie_ids]["banks"].append(b)

    for tie_ids, grp in groups.items():
        if any(cid in consumed for cid in tie_ids):
            continue
        grp_banks = grp["banks"]
        if len(grp_banks) != len(tie_ids):
            continue
        grp_banks.sort(key=lambda x: (x.get("time") or "", x.get("id") or ""))
        grp_cands = sorted(grp["cands"].values(), key=lambda x: (x.get("time") or "", x.get("id") or ""))
        for b, c in zip(grp_banks, grp_cands):
            if c["id"] not in consumed:
                matches[b["id"]] = c
                consumed.add(c["id"])
    return matches


def _txn_id(r):
    """平台流水 ID：优先交易单号；缺失时用内容指纹，避免空单号撞 ID。"""
    no = str(r.get("trade_no") or "").strip()
    if no:
        return f"{r['platform'][:2]}:{no}"
    key = "|".join(str(r.get(k) or "") for k in
                   ("platform", "time", "date", "amount", "merchant",
                    "desc", "type", "pay", "raw_cat"))
    return f"{r['platform'][:2]}:sha1:{hashlib.sha1(key.encode('utf-8')).hexdigest()[:20]}"


def _is_masked_merchant(name):
    s = (name or "").strip()
    return not s or "*" in s or s == "/"


# ---------------- 商家名清洗 ----------------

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
