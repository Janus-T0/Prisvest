# -*- coding: utf-8 -*-
"""记账统计、现金流折算、投资对账、渠道覆盖率与周期支出雷达子模块（从 ledger.py 拆分）。"""
import statistics
from collections import Counter
from datetime import datetime

from importers import PLATFORM_BANK, is_bank_platform
from ledger_classify import _is_masked_merchant, clean_merchant

NON_CORE_CATS = {"人情往来", "旅行"}
LARGE_NON_CORE_THRESHOLD = 1000.0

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

COVERAGE_CHANNELS = ("微信支付", "支付宝", PLATFORM_BANK)
_FAST_RECUR_CATS = {"订阅服务", "住房", "通讯"}


def rolling_cashflow(months=12):
    """近 N 个月实际收支与分类合计（含差旅报销对冲与核心/非核心拆分）。"""
    import ledger as _L

    rules = _L._load_rules_cached()
    base_cur, fx_cfg = _L._fx_context()
    sym = _L._cur_sym(base_cur)
    cny_scale = _L._cny_scale(base_cur, fx_cfg)
    large_thr = LARGE_NON_CORE_THRESHOLD * cny_scale
    keys = _L.all_months()[-months:]
    all_data = {m: _L._load_month_cached(m) for m in keys}
    salary_income = other_income = reimb_total = reimb_allow_total = repay_offset_total = expense = core_expense = non_core_expense = inv_buy = inv_sell = 0.0
    cats = {}
    # 跨整个统计窗口预收集大额非核心消费，供跨月部分退款继承非核心桶
    non_core_exps = [
        t for mk in keys for t in all_data[mk]["transactions"]
        if not t.get("dup_of")
        and t["type"] == "expense"
        and ((t.get("cat") or "其他") not in ("住房",) and _L._txn_amt(t, base_cur, fx_cfg) >= large_thr
             or (t.get("cat") or "其他") in NON_CORE_CATS)
    ]
    for m in keys:
        m_raw_reimb = 0.0
        txns = [t for t in all_data[m]["transactions"] if not t.get("dup_of")]
        for t in txns:
            typ, amt = t["type"], _L._txn_amt(t, base_cur, fx_cfg)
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
                if cat in NON_CORE_CATS or (cat != "住房" and amt >= large_thr):
                    non_core_expense += amt
                else:
                    core_expense += amt
            elif typ == "refund":
                expense -= amt
                cat = t.get("cat") or "其他"
                cats[cat] = cats.get(cat, 0.0) - amt
                merch = (t.get("merchant") or "").strip()
                t_dt = None
                try:
                    t_dt = datetime.strptime(str(t.get("date") or "")[:10], "%Y-%m-%d")
                except ValueError:
                    t_dt = None

                def _match_non_core_exp(e):
                    if (e.get("cat") or "其他") != cat:
                        return False
                    if _L._txn_amt(e, base_cur, fx_cfg) + 0.005 < amt:
                        return False
                    em = (e.get("merchant") or "").strip()
                    exact_m = bool(merch and em == merch)
                    masked_m = _is_masked_merchant(merch) or _is_masked_merchant(em)
                    if not (exact_m or masked_m):
                        return False
                    if t_dt is not None:
                        try:
                            e_dt = datetime.strptime(str(e.get("date") or "")[:10], "%Y-%m-%d")
                        except ValueError:
                            return False
                        diff_days = (t_dt - e_dt).days
                        if diff_days < 0 or diff_days > (45 if exact_m else 15):
                            return False
                    return True

                inherits_non_core = any(_match_non_core_exp(e) for e in non_core_exps)
                if cat in NON_CORE_CATS or (cat != "住房" and amt >= large_thr) or inherits_non_core:
                    non_core_expense -= amt
                else:
                    core_expense -= amt
            elif typ == "investment":
                kind = _L._inv_kind(t)
                if kind == "buy":
                    inv_buy += amt
                elif kind == "sell":
                    inv_sell += amt
        m_allow, m_reimb = _L._split_reimb_allowance(m_raw_reimb, rules)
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
    thresh = _L._core_spend_threshold()
    core_alert = bool(n >= 3 and thresh > 0 and core_avg > thresh)
    core_note = (f"近 {n} 个月核心消费月均 {sym}{core_avg:,.0f} > {sym}{thresh:,.0f}，建议重算 FI 支出基线"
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
    """按已导入的投资流水与定投计划做月度金额对账告警（不推份额）。"""
    import ledger as _L

    ms = _L.all_months()
    if not ms:
        return {"alert": False, "status": "no_data", "month": None}
    base_cur, fx_cfg = _L._fx_context()
    sym = _L._cur_sym(base_cur)
    m = month if (month and month in ms) else ms[-1]
    txns = [t for t in _L._load_month_cached(m).get("transactions", [])
            if not t.get("dup_of") and t.get("type") == "investment"]
    buy = sell = 0.0
    for t in txns:
        kind = _L._inv_kind(t)
        amt = _L._txn_amt(t, base_cur, fx_cfg)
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
    tol = 50.0 * _L._cny_scale(base_cur, fx_cfg)
    alert = bool(abs(diff) > tol or sell > 0.0)
    act_parts = []
    if abs(diff) > tol or buy > 0.0:
        act_parts.append(f"投资买入 {sym}{buy:,.0f}")
    if sell > 0.0:
        act_parts.append(f"赎回 {sym}{sell:,.0f}")
    clauses = ["、".join(act_parts)] if act_parts else []
    if abs(diff) > tol:
        clauses.append(f"与定投计划 {sym}{expected:,.0f} 相差 {diff:+,.0f}")
    msg = f"{m} " + "，".join(clauses) + "，请去投资页「校准」核对份额" if alert else ""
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
        [{"name": k, "value": round(v / n * 12, 2)} for k, v in cats.items() if v > 0.004],
        key=lambda x: -x["value"],
    )
    cf["note"] = (f"按已导入 {n} 个月折算；满 12 个月后改为真实 12 个月合计"
                  if cf.get("partial") else "近 12 个月记账实际")
    return cf


def pending_counts():
    """返回最新月份的待分类、未核对银行转出与待确认公司其他款项计数（纯标准库）。"""
    import ledger as _L

    ms = _L.all_months()
    if not ms:
        return {"pending": 0, "unconfirmed": 0, "unreviewed_reimb": 0, "month": None}
    m = ms[-1]
    txns = [t for t in _L._load_month_cached(m).get("transactions", []) if not t.get("dup_of")]
    pending = sum(1 for t in txns if t.get("type") == "expense" and (not t.get("cat") or t.get("cat") == "其他"))
    unconfirmed = sum(1 for t in txns if t.get("type") == "transfer" and is_bank_platform(t.get("platform")) and t.get("raw_cat") == "充值")
    rules = _L.load_rules()
    unreviewed_reimb = sum(1 for t in txns if _L._is_unreviewed_reimb(t, rules))
    return {"pending": pending, "unconfirmed": unconfirmed, "unreviewed_reimb": unreviewed_reimb, "month": m}


def coverage(months=12):
    """统计近 N 个自然月 × 3 渠道（微信/支付宝/银行卡）账单覆盖率与缺漏。"""
    import ledger as _L

    ms = _L.all_months()
    if not ms:
        return {"months": [], "channels": list(COVERAGE_CHANNELS), "total_slots": 0, "covered_slots": 0, "missing_items": []}
    picked = ms[-months:]
    rows = []
    missing_items = []
    total_slots = covered_slots = 0
    for m in picked:
        counts = {c: 0 for c in COVERAGE_CHANNELS}
        for t in _L._load_month_cached(m).get("transactions", []):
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


def detect_recurring(months=12):
    """识别近 N 个月的周期固定支出，并标出 ≥10% 涨价/变动（参考 Sure RecurringTransaction + PriceChange）。"""
    import ledger as _L

    rules = _L._load_rules_cached()
    dismissed = set(rules.get("recurring_dismissed") or [])
    keys = _L.all_months()[-months:]
    if not keys:
        return {"items": [], "monthly_total": 0.0, "annual_total": 0.0, "dismissed_count": len(dismissed)}

    by_merch = {}
    base_cur, fx_cfg = _L._fx_context()
    min_recur = 5.0 * _L._cny_scale(base_cur, fx_cfg)
    for m in keys:
        for t in _L._load_month_cached(m).get("transactions", []):
            if t.get("dup_of") or t.get("type") != "expense":
                continue
            amt = _L._txn_amt(t, base_cur, fx_cfg)
            if amt < min_recur:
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
