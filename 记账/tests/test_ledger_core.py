# -*- coding: utf-8 -*-
"""记账核心离线单测：对账方向、ID 回退、滚动收支、月度缓存。"""
import json
import sys
import tempfile
import unittest
from pathlib import Path

LEDGER_DIR = Path(__file__).resolve().parent.parent
if str(LEDGER_DIR) not in sys.path:
    sys.path.insert(0, str(LEDGER_DIR))

import ledger  # noqa: E402


def txn(typ, amount, cat, **extra):
    d = {"type": typ, "amount": amount, "cat": cat, "dup_of": None}
    d.update(extra)
    return d


class LedgerCoreTest(unittest.TestCase):
    def test_match_bank_direction(self):
        exp = {"id": "e1", "type": "expense", "date": "2026-11-02",
               "amount": 100, "pay": "建设银行(0000)"}
        ref = {"id": "r1", "type": "refund", "date": "2026-11-02",
               "amount": 100, "pay": "建设银行(0000)"}
        bank_exp = {"type": "expense", "date": "2026-11-01", "amount": 100}
        bank_ref = {"type": "refund", "date": "2026-11-01", "amount": 100}
        self.assertEqual(ledger._match_bank(bank_exp, [ref, exp], set())["id"], "e1")
        self.assertEqual(ledger._match_bank(bank_ref, [exp, ref], set())["id"], "r1")
        bank_inc = {"type": "income", "date": "2026-11-01", "amount": 100}
        self.assertIsNone(ledger._match_bank(bank_inc, [exp], set()))

    def test_txn_id_fallback(self):
        a = {"platform": "微信", "trade_no": "", "time": "2026-11-01 12:00:00",
             "date": "2026-11-01", "amount": 10, "merchant": "A", "desc": "x",
             "type": "expense", "pay": "零钱", "raw_cat": "餐饮"}
        self.assertTrue(ledger._txn_id(a).startswith("微信:sha1:"))
        self.assertEqual(ledger._txn_id(a), ledger._txn_id(dict(a)))
        self.assertNotEqual(ledger._txn_id(a), ledger._txn_id(dict(a, amount=11)))
        self.assertEqual(ledger._txn_id(dict(a, trade_no="123")), "微信:123")

    def test_rolling_cashflow_and_trend_cache(self):
        with tempfile.TemporaryDirectory() as td:
            old_data = ledger.DATA
            ledger.DATA = Path(td)
            ledger._TREND_CACHE = {"key": None, "value": None}
            try:
                months = {
                    "2026-10": [
                        txn("income", 8000, "工资"),
                        txn("expense", 1000, "餐饮"),
                        txn("refund", 100, "餐饮"),
                    ],
                    "2026-11": [
                        txn("income", 9000, "工资"),
                        txn("expense", 2000, "住房"),
                    ],
                }
                for m, rows in months.items():
                    (Path(td) / f"{m}.json").write_text(
                        json.dumps({"month": m, "imports": [], "transactions": rows},
                                   ensure_ascii=False),
                        encoding="utf-8",
                    )
                cf = ledger.rolling_cashflow(12)
                self.assertEqual(cf["months"], 2)
                self.assertTrue(cf["partial"])
                self.assertAlmostEqual(cf["income_total"], 17000)
                self.assertAlmostEqual(cf["expense_total"], 2900)
                self.assertAlmostEqual(cf["income_month_avg"], 8500)
                self.assertAlmostEqual(cf["expense_month_avg"], 1450)
                self.assertAlmostEqual(cf["categories"]["餐饮"], 900)
                self.assertAlmostEqual(cf["categories"]["住房"], 2000)

                tr = ledger.trend()
                self.assertEqual(len(tr), 2)
                (Path(td) / "2026-12.json").write_text(
                    json.dumps({"month": "2026-12", "imports": [],
                                "transactions": [txn("expense", 50, "通讯")]},
                               ensure_ascii=False),
                    encoding="utf-8",
                )
                tr2 = ledger.trend()
                self.assertEqual(len(tr2), 3)   # 文件变化后缓存失效
            finally:
                ledger.DATA = old_data
                ledger._TREND_CACHE = {"key": None, "value": None}

    def test_match_bank_type_isolation(self):
        exp = {"id": "e1", "type": "expense", "date": "2026-11-02",
               "amount": 100, "pay": "建设银行(0000)"}
        bank_transfer = {"type": "transfer", "date": "2026-11-02", "amount": 100}
        self.assertIsNone(ledger._match_bank(bank_transfer, [exp], set()))

    def test_update_txn_switches_type_from_investment_and_expense(self):
        with tempfile.TemporaryDirectory() as td:
            old_data = ledger.DATA
            ledger.DATA = Path(td)
            try:
                (Path(td) / "2026-11.json").write_text(
                    json.dumps({
                        "month": "2026-11", "imports": [],
                        "transactions": [
                            {"id": "t1", "time": "2026-11-01 12:00:00", "date": "2026-11-01",
                             "type": "investment", "amount": 50, "cat": "投资", "merchant": "M"}
                        ],
                    }, ensure_ascii=False),
                    encoding="utf-8",
                )
                out = ledger.update_txn("2026-11", "t1", cat="餐饮")
                self.assertTrue(out["ok"])
                saved = ledger.load_month("2026-11")["transactions"][0]
                self.assertEqual(saved["type"], "expense")
                out2 = ledger.update_txn("2026-11", "t1", cat="工资")
                self.assertTrue(out2["ok"])
                saved2 = ledger.load_month("2026-11")["transactions"][0]
                self.assertEqual(saved2["type"], "income")
            finally:
                ledger.DATA = old_data

    def test_summary_refund_deducts_daily_and_merchants(self):
        with tempfile.TemporaryDirectory() as td:
            old_data = ledger.DATA
            ledger.DATA = Path(td)
            try:
                (Path(td) / "2026-11.json").write_text(
                    json.dumps({
                        "month": "2026-11", "imports": [],
                        "transactions": [
                            {"id": "e1", "time": "2026-11-02 12:00:00", "date": "2026-11-02",
                             "type": "expense", "amount": 100, "cat": "餐饮", "merchant": "某店", "platform": "微信支付"},
                            {"id": "r1", "time": "2026-11-02 13:00:00", "date": "2026-11-02",
                             "type": "refund", "amount": 40, "cat": "餐饮", "merchant": "某店", "platform": "微信支付"},
                        ],
                    }, ensure_ascii=False),
                    encoding="utf-8",
                )
                s = ledger.summary("2026-11")
                self.assertEqual(s["daily"][1]["amount"], 60.0)
                self.assertEqual(s["top_merchants"][0]["amount"], 60.0)
            finally:
                ledger.DATA = old_data

    def test_month_file_rejects_traversal(self):
        with self.assertRaises(ValueError):
            ledger.month_file("../../data")

    def test_update_txn_batch_same_merchant_and_masked_isolation(self):
        with tempfile.TemporaryDirectory() as td:
            old_data = ledger.DATA
            ledger.DATA = Path(td)
            try:
                (Path(td) / "2026-11.json").write_text(
                    json.dumps({
                        "month": "2026-11", "imports": [],
                        "transactions": [
                            {"id": "a1", "time": "2026-11-01 12:00:00", "date": "2026-11-01",
                             "type": "transfer", "amount": 50, "cat": "内部划转", "merchant": "Z***|A", "manual": False},
                            {"id": "a2", "time": "2026-11-02 12:00:00", "date": "2026-11-02",
                             "type": "transfer", "amount": 50, "cat": "内部划转", "merchant": "Z***|A", "manual": False},
                            {"id": "a3", "time": "2026-11-03 12:00:00", "date": "2026-11-03",
                             "type": "transfer", "amount": 1800, "cat": "内部划转", "merchant": "Z***|A", "manual": False},
                        ],
                    }, ensure_ascii=False),
                    encoding="utf-8",
                )
                out = ledger.update_txn("2026-11", "a1", cat="餐饮", apply_same_merchant=True)
                self.assertEqual(out["updated"], 2)
                txns = {t["id"]: t for t in ledger.load_month("2026-11")["transactions"]}
                self.assertEqual(txns["a2"]["cat"], "餐饮")
                self.assertEqual(txns["a3"]["cat"], "内部划转")
            finally:
                ledger.DATA = old_data

    def test_update_txn_note_only_preserves_cat_and_type(self):
        with tempfile.TemporaryDirectory() as td:
            old_data = ledger.DATA
            ledger.DATA = Path(td)
            try:
                (Path(td) / "2026-11.json").write_text(
                    json.dumps({
                        "month": "2026-11", "imports": [],
                        "transactions": [
                            {"id": "n1", "time": "2026-11-01 12:00:00", "date": "2026-11-01",
                             "type": "expense", "amount": 20, "cat": "餐饮", "merchant": "M", "note": ""}
                        ],
                    }, ensure_ascii=False),
                    encoding="utf-8",
                )
                out = ledger.update_txn("2026-11", "n1", note="加班餐")
                self.assertTrue(out["ok"])
                t = ledger.load_month("2026-11")["transactions"][0]
                self.assertEqual(t["cat"], "餐饮")
                self.assertEqual(t["type"], "expense")
                self.assertEqual(t["note"], "加班餐")
            finally:
                ledger.DATA = old_data

    def test_pending_counts(self):
        with tempfile.TemporaryDirectory() as td:
            old_data = ledger.DATA
            ledger.DATA = Path(td)
            try:
                (Path(td) / "2026-11.json").write_text(
                    json.dumps({
                        "month": "2026-11", "imports": [],
                        "transactions": [
                            {"id": "p1", "type": "expense", "cat": "其他", "dup_of": None},
                            {"id": "p2", "type": "transfer", "platform": "建设银行", "raw_cat": "充值", "dup_of": None},
                        ],
                    }, ensure_ascii=False),
                    encoding="utf-8",
                )
                pc = ledger.pending_counts()
                self.assertEqual(pc["pending"], 1)
                self.assertEqual(pc["unconfirmed"], 1)
            finally:
                ledger.DATA = old_data

    def test_rolling_cashflow_core_expense_excludes_non_core(self):
        with tempfile.TemporaryDirectory() as td:
            old_data = ledger.DATA
            ledger.DATA = Path(td)
            try:
                for m in ("2026-10", "2026-11", "2026-12"):
                    (Path(td) / f"{m}.json").write_text(
                        json.dumps({
                            "month": m, "imports": [],
                            "transactions": [
                                {"id": "e1", "type": "expense", "cat": "住房", "amount": 1800, "dup_of": None},
                                {"id": "e2a", "type": "expense", "cat": "餐饮", "amount": 900, "dup_of": None},
                                {"id": "e2b", "type": "expense", "cat": "餐饮", "amount": 900, "dup_of": None},
                                {"id": "e2c", "type": "expense", "cat": "餐饮", "amount": 900, "dup_of": None},
                                {"id": "e2d", "type": "expense", "cat": "餐饮", "amount": 900, "dup_of": None},
                                {"id": "e3", "type": "expense", "cat": "人情往来", "amount": 1500, "dup_of": None},
                                {"id": "e4", "type": "expense", "cat": "旅行", "amount": 800, "dup_of": None},
                            ],
                        }, ensure_ascii=False),
                        encoding="utf-8",
                    )
                cf = ledger.rolling_cashflow(12)
                self.assertAlmostEqual(cf["core_expense_month_avg"], 5400.0, places=2)
                self.assertTrue(cf["core_spend_alert"])
            finally:
                ledger.DATA = old_data

    def test_investment_reconcile_detects_diff_and_sell(self):
        with tempfile.TemporaryDirectory() as td:
            old_data = ledger.DATA
            ledger.DATA = Path(td)
            try:
                dca = {"start": "2026-12-27", "items": [{"name": "沪深300", "amount": 2450}, {"name": "中证红利", "amount": 1050}]}
                (Path(td) / "2026-11.json").write_text(
                    json.dumps({
                        "month": "2026-11", "imports": [],
                        "transactions": [{"id": "i1", "type": "investment", "platform": "支付宝", "amount": 500, "desc": "买入", "dup_of": None}],
                    }, ensure_ascii=False),
                    encoding="utf-8",
                )
                r_pre = ledger.investment_reconcile(dca, month="2026-11")
                self.assertFalse(r_pre["alert"])
                self.assertEqual(r_pre["status"], "pre_dca")

                (Path(td) / "2026-12.json").write_text(
                    json.dumps({
                        "month": "2026-12", "imports": [],
                        "transactions": [{"id": "i2", "type": "investment", "platform": "支付宝", "amount": 2450, "desc": "买入", "dup_of": None}],
                    }, ensure_ascii=False),
                    encoding="utf-8",
                )
                r_diff = ledger.investment_reconcile(dca, month="2026-12")
                self.assertTrue(r_diff["alert"])
                self.assertAlmostEqual(r_diff["diff"], -1050.0, places=2)
            finally:
                ledger.DATA = old_data

    def test_match_bank_matches_investment_and_prefers_exact_type(self):
        inv = {"id": "inv1", "type": "investment", "date": "2025-12-29",
               "amount": 5991.12, "pay": "建设银行储蓄卡(0000)"}
        exp = {"id": "exp1", "type": "expense", "date": "2025-12-29",
               "amount": 5991.12, "pay": "建设银行储蓄卡(0000)"}
        bank_exp = {"type": "expense", "date": "2025-12-29", "amount": 5991.12}
        self.assertEqual(ledger._match_bank(bank_exp, [inv], set())["id"], "inv1")
        self.assertEqual(ledger._match_bank(bank_exp, [inv, exp], set())["id"], "exp1")

    def test_match_bank_recharge_fee_and_unionpay_investment(self):
        exp = {"id": "e1", "type": "expense", "date": "2026-01-13",
               "amount": 288, "pay": "建设银行储蓄卡(0000)"}
        inv = {"id": "i1", "type": "investment", "date": "2026-03-18",
               "amount": 2000, "pay": "中国建设银行储蓄卡(0000)"}
        b_chg = {"type": "transfer", "raw_cat": "充值", "date": "2026-01-13", "amount": 288}
        b_fee = {"type": "neutral", "raw_cat": "缴费", "date": "2026-01-13", "amount": 288}
        b_inv = {"type": "transfer", "raw_cat": "银联入账", "date": "2026-03-18", "amount": 2000}
        self.assertEqual(ledger._match_bank(b_chg, [exp], set())["id"], "e1")
        self.assertEqual(ledger._match_bank(b_fee, [exp], set())["id"], "e1")
        self.assertEqual(ledger._match_bank(b_inv, [inv], set())["id"], "i1")

    def test_match_bank_matches_alipay_closed_order_and_neutral_refund(self):
        ali_closed = {"id": "a1", "type": "neutral", "status": "交易关闭", "date": "2026-07-01",
                      "amount": 154.99, "pay": "建设银行储蓄卡(0000)"}
        ali_ref = {"id": "a2", "type": "neutral", "status": "退款成功", "date": "2026-05-17",
                   "amount": 394.5, "pay": "建设银行储蓄卡(0000)"}
        b_exp = {"type": "expense", "raw_cat": "消费", "date": "2026-07-01", "amount": 154.99}
        b_ref = {"type": "refund", "raw_cat": "消费退货", "date": "2026-05-17", "amount": 394.5}
        self.assertEqual(ledger._match_bank(b_exp, [ali_closed], set())["id"], "a1")
        self.assertEqual(ledger._match_bank(b_ref, [ali_ref], set())["id"], "a2")

    def test_align_refund_categories_both_directions_and_order(self):
        months = {
            "2026-03": {
                "month": "2026-03",
                "transactions": [
                    {"id": "e1", "date": "2026-03-02", "type": "expense", "amount": 100.0, "cat": "旅行", "merchant": "华住会", "dup_of": None},
                    {"id": "r1", "date": "2026-03-02", "type": "refund", "amount": 100.0, "cat": "其他", "merchant": "华住会", "dup_of": None},
                    {"id": "e2", "date": "2026-03-10", "type": "expense", "amount": 200.0, "cat": "其他", "merchant": "4******0000/***商户", "dup_of": None},
                    {"id": "r2", "date": "2026-03-10", "type": "refund", "amount": 200.0, "cat": "购物", "merchant": "拼多多", "dup_of": None},
                    {"id": "r_early", "date": "2026-03-20", "type": "refund", "amount": 50.0, "cat": "其他", "merchant": "某店", "dup_of": None},
                    {"id": "e_late", "date": "2026-03-22", "type": "expense", "amount": 50.0, "cat": "餐饮", "merchant": "某店", "dup_of": None},
                ],
            }
        }
        touched = ledger._align_refund_categories(months)
        self.assertEqual(len(touched), 1)
        txns = {t["id"]: t for t in months["2026-03"]["transactions"]}
        self.assertEqual(txns["r1"]["cat"], "旅行")
        self.assertEqual(txns["e2"]["cat"], "购物")
        self.assertEqual(txns["r_early"]["cat"], "其他")

    def test_neutralize_closed_alipay_refunds_and_keep_refund_type_on_recat(self):
        rules = ledger.load_rules()
        months = {
            "2026-05": {
                "month": "2026-05",
                "transactions": [
                    {"id": "支付:1001", "platform": "支付宝", "type": "neutral", "status": "交易关闭", "cat": "内部划转", "amount": 659.0, "dup_of": None},
                    {"id": "支付:1001_refund", "platform": "支付宝", "type": "refund", "status": "退款成功", "cat": "购物", "amount": 659.0, "dup_of": None},
                    {"id": "支付:2002", "platform": "支付宝", "type": "neutral", "status": "退款成功", "raw_cat": "交通出行", "cat": "内部划转", "amount": 52.0, "dup_of": None},
                ],
            }
        }
        touched = ledger._neutralize_closed_alipay_refunds(months, rules)
        self.assertEqual(len(touched), 1)
        txns = {t["id"]: t for t in months["2026-05"]["transactions"]}
        self.assertEqual(txns["支付:1001_refund"]["type"], "neutral")
        self.assertEqual(txns["支付:2002"]["type"], "refund")
        self.assertEqual(txns["支付:2002"]["cat"], "交通")

        with tempfile.TemporaryDirectory() as td:
            old_data = ledger.DATA
            ledger.DATA = Path(td)
            try:
                (Path(td) / "2026-05.json").write_text(json.dumps({
                    "month": "2026-05", "imports": [],
                    "transactions": [{"id": "r1", "time": "2026-05-01 10:00:00", "date": "2026-05-01", "type": "refund", "amount": 100.0, "cat": "其他", "merchant": "M", "dup_of": None}],
                }, ensure_ascii=False), encoding="utf-8")
                ledger.update_txn("2026-05", "r1", cat="购物")
                saved = ledger.load_month("2026-05")["transactions"][0]
                self.assertEqual(saved["type"], "refund")
                self.assertEqual(saved["cat"], "购物")
            finally:
                ledger.DATA = old_data

    def test_reimb_offset_unreviewed_range_and_manual_txn(self):
        with tempfile.TemporaryDirectory() as td:
            old_data, old_rules = ledger.DATA, ledger.RULES_PATH
            ledger.DATA = Path(td)
            rules_obj = ledger.load_rules()
            rules_obj["reimb_fixed_allowance_monthly"] = 0
            tmp_rules = Path(td) / "rules.json"
            tmp_rules.write_text(json.dumps(rules_obj, ensure_ascii=False), encoding="utf-8")
            ledger.RULES_PATH = tmp_rules
            ledger._TREND_CACHE = {"key": None, "value": None}
            try:
                (Path(td) / "2026-10.json").write_text(json.dumps({
                    "month": "2026-10", "imports": [],
                    "transactions": [
                        {"id": "s1", "time": "2026-10-26 10:00:00", "date": "2026-10-26", "platform": "建设银行",
                         "type": "income", "amount": 8000.0, "cat": "工资", "raw_cat": "薪金报酬", "merchant": "示例公司", "manual": True, "dup_of": None},
                        {"id": "r1", "time": "2026-10-26 10:00:01", "date": "2026-10-26", "platform": "建设银行",
                         "type": "income", "amount": 3000.0, "cat": "差旅报销", "raw_cat": "其他款项", "merchant": "示例公司", "manual": True, "dup_of": None},
                        {"id": "u1", "time": "2026-10-26 10:00:02", "date": "2026-10-26", "platform": "建设银行",
                         "type": "income", "amount": 500.0, "cat": "工资", "raw_cat": "其他款项", "merchant": "818/示例公司", "manual": False, "dup_of": None},
                        {"id": "e1", "time": "2026-10-10 12:00:00", "date": "2026-10-10", "platform": "微信支付",
                         "type": "expense", "amount": 3000.0, "cat": "旅行", "merchant": "华住会", "dup_of": None},
                        {"id": "e2", "time": "2026-10-12 12:00:00", "date": "2026-10-12", "platform": "微信支付",
                         "type": "expense", "amount": 2000.0, "cat": "住房", "merchant": "房东", "dup_of": None},
                    ],
                }, ensure_ascii=False), encoding="utf-8")
                (Path(td) / "2026-11.json").write_text(json.dumps({
                    "month": "2026-11", "imports": [],
                    "transactions": [
                        {"id": "s2", "time": "2026-11-26 10:00:00", "date": "2026-11-26", "platform": "建设银行",
                         "type": "income", "amount": 8000.0, "cat": "工资", "raw_cat": "薪金报酬", "merchant": "示例公司", "manual": True, "dup_of": None},
                        {"id": "e3", "time": "2026-11-05 12:00:00", "date": "2026-11-05", "platform": "微信支付",
                         "type": "expense", "amount": 800.0, "cat": "餐饮", "merchant": "餐馆", "dup_of": None},
                    ],
                }, ensure_ascii=False), encoding="utf-8")

                s10 = ledger.summary("2026-10")
                self.assertAlmostEqual(s10["totals"]["income"], 8500.0)
                self.assertAlmostEqual(s10["totals"]["reimbursement"], 3000.0)
                self.assertAlmostEqual(s10["totals"]["expense_net_reimb"], 2000.0)
                self.assertAlmostEqual(s10["totals"]["balance"], 6500.0)
                self.assertEqual(len(s10["unreviewed_reimb"]), 1)

                cf = ledger.rolling_cashflow(12)
                self.assertAlmostEqual(cf["reimbursement_total"], 3000.0)
                self.assertAlmostEqual(cf["expense_total"], 2800.0)
                self.assertAlmostEqual(cf["core_expense_total"], 2800.0)
                self.assertFalse(cf["core_spend_alert"])

                rs = ledger.range_summary("2026-10", "2026-11")
                self.assertTrue(rs["is_range"])
                self.assertAlmostEqual(rs["totals"]["income"], 16500.0)
                self.assertAlmostEqual(rs["totals"]["reimbursement"], 3000.0)

                out = ledger.add_manual_txn("2026-11-15", "expense", "餐饮", 88.5, "便利店")
                self.assertTrue(out["ok"])
                rs2 = ledger.range_summary("2026-10", "2026-11")
                self.assertAlmostEqual(rs2["totals"]["expense"], 5888.5)
                with self.assertRaises(ValueError):
                    ledger.add_manual_txn("2026-11-15", "expense", "不存在分类", 10, "A")
            finally:
                ledger.DATA = old_data
                ledger.RULES_PATH = old_rules
                ledger._TREND_CACHE = {"key": None, "value": None}

    def test_rolling_cashflow_tracks_investment_buy_sell_net(self):
        with tempfile.TemporaryDirectory() as td:
            old_data = ledger.DATA
            ledger.DATA = Path(td)
            ledger._TREND_CACHE = {"key": None, "value": None}
            try:
                (Path(td) / "2026-11.json").write_text(json.dumps({
                    "month": "2026-11", "imports": [],
                    "transactions": [
                        {"id": "b1", "type": "investment", "amount": 5000.0, "desc": "蚂蚁财富-沪深300-买入", "raw_cat": "投资理财", "dup_of": None},
                        {"id": "b2", "type": "investment", "amount": 3000.0, "desc": "蚂蚁财富-债券-申购", "raw_cat": "投资理财", "dup_of": None},
                        {"id": "s1", "type": "investment", "amount": 1200.0, "desc": "蚂蚁财富-债券-卖出至余额宝", "raw_cat": "投资理财", "dup_of": None},
                        {"id": "i1", "type": "investment", "amount": 4000.0, "desc": "余额宝-自动转入", "raw_cat": "投资理财", "dup_of": None},
                        {"id": "y1", "type": "investment", "amount": 12.34, "desc": "余额宝-收益发放", "raw_cat": "投资理财", "dup_of": None},
                        {"id": "dup1", "type": "investment", "amount": 5000.0, "desc": "建行买入", "raw_cat": "投资理财", "dup_of": "b1"},
                    ],
                }, ensure_ascii=False), encoding="utf-8")
                cf = ledger.rolling_cashflow(12)
                self.assertAlmostEqual(cf["inv_buy_total"], 8000.0)
                self.assertAlmostEqual(cf["inv_sell_total"], 1200.0)
                self.assertAlmostEqual(cf["inv_net_total"], 6800.0)
            finally:
                ledger.DATA = old_data
                ledger._TREND_CACHE = {"key": None, "value": None}

    def test_reimb_fixed_allowance_split(self):
        with tempfile.TemporaryDirectory() as td:
            old_data, old_rules = ledger.DATA, ledger.RULES_PATH
            ledger.DATA = Path(td)
            rules_obj = ledger.load_rules()
            rules_obj["reimb_fixed_allowance_monthly"] = 300
            rules_obj["reimb_fixed_allowance_label"] = "通讯补贴"
            tmp_rules = Path(td) / "rules.json"
            tmp_rules.write_text(json.dumps(rules_obj, ensure_ascii=False), encoding="utf-8")
            ledger.RULES_PATH = tmp_rules
            ledger._TREND_CACHE = {"key": None, "value": None}
            try:
                (Path(td) / "2026-09.json").write_text(json.dumps({
                    "month": "2026-09", "imports": [],
                    "transactions": [
                        {"id": "s9", "time": "2026-09-26 10:00:00", "date": "2026-09-26", "platform": "建设银行",
                         "type": "income", "amount": 8000.0, "cat": "工资", "raw_cat": "薪金报酬", "merchant": "示例公司", "manual": True, "dup_of": None},
                        {"id": "e9", "time": "2026-09-10 12:00:00", "date": "2026-09-10", "platform": "微信支付",
                         "type": "expense", "amount": 1000.0, "cat": "餐饮", "merchant": "餐馆", "dup_of": None},
                    ],
                }, ensure_ascii=False), encoding="utf-8")
                (Path(td) / "2026-10.json").write_text(json.dumps({
                    "month": "2026-10", "imports": [],
                    "transactions": [
                        {"id": "s10", "time": "2026-10-26 10:00:00", "date": "2026-10-26", "platform": "建设银行",
                         "type": "income", "amount": 8000.0, "cat": "工资", "raw_cat": "薪金报酬", "merchant": "示例公司", "manual": True, "dup_of": None},
                        {"id": "r10", "time": "2026-10-26 10:00:01", "date": "2026-10-26", "platform": "建设银行",
                         "type": "income", "amount": 200.0, "cat": "差旅报销", "raw_cat": "其他款项", "merchant": "示例公司", "manual": True, "dup_of": None},
                        {"id": "e10", "time": "2026-10-10 12:00:00", "date": "2026-10-10", "platform": "微信支付",
                         "type": "expense", "amount": 1000.0, "cat": "餐饮", "merchant": "餐馆", "dup_of": None},
                    ],
                }, ensure_ascii=False), encoding="utf-8")
                (Path(td) / "2026-11.json").write_text(json.dumps({
                    "month": "2026-11", "imports": [],
                    "transactions": [
                        {"id": "s11", "time": "2026-11-26 10:00:00", "date": "2026-11-26", "platform": "建设银行",
                         "type": "income", "amount": 8000.0, "cat": "工资", "raw_cat": "薪金报酬", "merchant": "示例公司", "manual": True, "dup_of": None},
                        {"id": "r11", "time": "2026-11-26 10:00:01", "date": "2026-11-26", "platform": "建设银行",
                         "type": "income", "amount": 563.20, "cat": "差旅报销", "raw_cat": "其他款项", "merchant": "示例公司", "manual": True, "dup_of": None},
                        {"id": "e11", "time": "2026-11-10 12:00:00", "date": "2026-11-10", "platform": "微信支付",
                         "type": "expense", "amount": 1000.0, "cat": "餐饮", "merchant": "餐馆", "dup_of": None},
                    ],
                }, ensure_ascii=False), encoding="utf-8")

                s11 = ledger.summary("2026-11")
                self.assertAlmostEqual(s11["totals"]["reimb_allowance"], 300.0)
                self.assertAlmostEqual(s11["totals"]["reimbursement"], 263.20)
                self.assertAlmostEqual(s11["totals"]["income"], 8300.0)
                self.assertAlmostEqual(s11["totals"]["balance"], 7563.20)
                self.assertTrue(any(c["name"] == "通讯补贴" and abs(c["amount"] - 300.0) < 0.01 for c in s11["income_categories"]))

                s10 = ledger.summary("2026-10")
                self.assertAlmostEqual(s10["totals"]["reimb_allowance"], 200.0)
                self.assertAlmostEqual(s10["totals"]["reimbursement"], 0.0)
                self.assertAlmostEqual(s10["totals"]["income"], 8200.0)

                s09 = ledger.summary("2026-09")
                self.assertAlmostEqual(s09["totals"]["reimb_allowance"], 0.0)
                self.assertAlmostEqual(s09["totals"]["reimbursement"], 0.0)

                rs = ledger.range_summary("2026-09", "2026-11")
                self.assertAlmostEqual(rs["totals"]["reimb_allowance"], 500.0)
                self.assertAlmostEqual(rs["totals"]["reimbursement"], 263.20)
                self.assertAlmostEqual(rs["totals"]["income"], 24500.0)

                cf = ledger.rolling_cashflow(12)
                self.assertAlmostEqual(cf["reimb_allowance_total"], 500.0)
                self.assertAlmostEqual(cf["reimbursement_total"], 263.20)
                self.assertAlmostEqual(cf["salary_income_total"], 24500.0)
                self.assertAlmostEqual(cf["expense_total"], 2736.80)
                tr = {x["month"]: x for x in ledger.trend()}
                self.assertAlmostEqual(tr["2026-11"]["income"], 8300.0)
                self.assertAlmostEqual(tr["2026-11"]["reimbursement"], 263.20)
            finally:
                ledger.DATA = old_data
                ledger.RULES_PATH = old_rules
                ledger._TREND_CACHE = {"key": None, "value": None}

    def test_repay_offset_reduces_expense_not_income(self):
        with tempfile.TemporaryDirectory() as td:
            old_data, old_rules = ledger.DATA, ledger.RULES_PATH
            ledger.DATA = Path(td)
            rules_p = Path(td) / "rules.json"
            rules_p.write_text(json.dumps(ledger.load_rules(), ensure_ascii=False), encoding="utf-8")
            ledger.RULES_PATH = rules_p
            ledger._TREND_CACHE = {"key": None, "value": None}
            try:
                (Path(td) / "2026-08.json").write_text(json.dumps({
                    "month": "2026-08", "imports": [],
                    "transactions": [
                        {"id": "s8", "time": "2026-08-26 10:00:00", "date": "2026-08-26", "platform": "建设银行",
                         "type": "income", "amount": 8000.0, "cat": "工资", "raw_cat": "薪金报酬", "merchant": "示例公司", "manual": True, "dup_of": None},
                        {"id": "o8", "time": "2026-08-21 12:00:00", "date": "2026-08-21", "platform": "微信支付",
                         "type": "income", "amount": 1000.0, "cat": "代付回款", "raw_cat": "微信转账", "merchant": "好友A", "manual": True, "dup_of": None},
                        {"id": "e8a", "time": "2026-08-21 12:05:00", "date": "2026-08-21", "platform": "微信支付",
                         "type": "expense", "amount": 1500.0, "cat": "旅行", "merchant": "酒店", "dup_of": None},
                        {"id": "e8b", "time": "2026-08-10 12:00:00", "date": "2026-08-10", "platform": "微信支付",
                         "type": "expense", "amount": 600.0, "cat": "餐饮", "merchant": "餐馆", "dup_of": None},
                    ],
                }, ensure_ascii=False), encoding="utf-8")
                (Path(td) / "2026-09.json").write_text(json.dumps({
                    "month": "2026-09", "imports": [],
                    "transactions": [
                        {"id": "s9", "time": "2026-09-26 10:00:00", "date": "2026-09-26", "platform": "建设银行",
                         "type": "income", "amount": 8000.0, "cat": "工资", "raw_cat": "薪金报酬", "merchant": "示例公司", "manual": True, "dup_of": None},
                        {"id": "e9", "time": "2026-09-10 12:00:00", "date": "2026-09-10", "platform": "微信支付",
                         "type": "expense", "amount": 400.0, "cat": "餐饮", "merchant": "餐馆", "dup_of": None},
                    ],
                }, ensure_ascii=False), encoding="utf-8")

                s8 = ledger.summary("2026-08")
                self.assertAlmostEqual(s8["totals"]["income"], 8000.0)
                self.assertAlmostEqual(s8["totals"]["repay_offset"], 1000.0)
                self.assertAlmostEqual(s8["totals"]["reimb_allowance"], 0.0)
                self.assertAlmostEqual(s8["totals"]["expense"], 1100.0)
                self.assertAlmostEqual(s8["totals"]["balance"], 6900.0)

                rs = ledger.range_summary("2026-08", "2026-09")
                self.assertAlmostEqual(rs["totals"]["income"], 16000.0)
                self.assertAlmostEqual(rs["totals"]["repay_offset"], 1000.0)
                self.assertAlmostEqual(rs["totals"]["expense"], 1500.0)
                self.assertAlmostEqual(rs["totals"]["balance"], 14500.0)

                cf = ledger.rolling_cashflow(12)
                self.assertAlmostEqual(cf["repay_offset_total"], 1000.0)
                self.assertAlmostEqual(cf["income_total"], 16000.0)
                self.assertAlmostEqual(cf["expense_total"], 1500.0)
                self.assertAlmostEqual(cf["core_expense_total"] + cf["non_core_expense_total"], cf["expense_total"])

                tr = {x["month"]: x for x in ledger.trend()}
                self.assertAlmostEqual(tr["2026-08"]["income"], 8000.0)
                self.assertAlmostEqual(tr["2026-08"]["expense"], 1100.0)
                self.assertAlmostEqual(tr["2026-08"]["repay_offset"], 1000.0)
            finally:
                ledger.DATA = old_data
                ledger.RULES_PATH = old_rules
                ledger._TREND_CACHE = {"key": None, "value": None}

    def test_clean_merchant_strips_noise(self):
        self.assertEqual(ledger.clean_merchant("财付通-瑞幸咖啡(1234)"), "瑞幸咖啡")
        self.assertEqual(ledger.clean_merchant("微信转账-张三第2分店 20261219001"), "张三")
        self.assertEqual(ledger.clean_merchant("A"), "A")

    def test_coverage_recurring_price_alert_and_dismiss(self):
        with tempfile.TemporaryDirectory() as td:
            old_data, old_rules = ledger.DATA, ledger.RULES_PATH
            ledger.DATA = Path(td) / "data"
            ledger.RULES_PATH = Path(td) / "rules.json"
            ledger.DATA.mkdir()
            ledger._MONTH_CACHE.clear()
            ledger._RULES_CACHE = {"key": None, "value": None}
            ledger._TREND_CACHE = {"key": None, "value": None}
            rules = {
                "spend_categories": ["订阅服务", "餐饮", "住房", "通讯", "其他"],
                "income_categories": ["工资", "差旅报销", "代付回款", "其他收入"],
                "keywords": {}, "merchant_overrides": {},
            }
            ledger.RULES_PATH.write_text(json.dumps(rules, ensure_ascii=False), encoding="utf-8")
            try:
                for m, amt in (("2026-08", 20.0), ("2026-09", 20.0), ("2026-10", 23.0)):
                    txns = [
                        {"id": f"wx_{m}", "time": f"{m}-15 10:00:00", "date": f"{m}-15", "platform": "微信支付",
                         "type": "expense", "amount": amt, "cat": "订阅服务", "merchant": "iCloud订阅", "dup_of": None},
                    ]
                    if m != "2026-09":
                        txns.append({"id": f"ali_{m}", "time": f"{m}-16 10:00:00", "date": f"{m}-16", "platform": "支付宝",
                                     "type": "expense", "amount": 50.0, "cat": "餐饮", "merchant": "午餐", "dup_of": None})
                    (ledger.DATA / f"{m}.json").write_text(
                        json.dumps({"month": m, "imports": [], "transactions": txns}, ensure_ascii=False),
                        encoding="utf-8",
                    )
                cov = ledger.coverage(12)
                self.assertEqual(cov["total_slots"], 9)
                self.assertEqual(cov["covered_slots"], 5)
                self.assertIn({"month": "2026-09", "platform": "支付宝"}, cov["missing_items"])
                self.assertIn("银行卡", cov["channels"])

                rec = ledger.detect_recurring(12)
                self.assertEqual(len(rec["items"]), 1)
                it = rec["items"][0]
                self.assertEqual(it["merchant"], "iCloud订阅")
                self.assertTrue(it["price_alert"])
                self.assertAlmostEqual(it["price_change_pct"], 15.0, places=1)

                ledger.dismiss_recurring(it["key"])
                self.assertEqual(len(ledger.detect_recurring(12)["items"]), 0)
                ledger.restore_recurring()
                self.assertEqual(len(ledger.detect_recurring(12)["items"]), 1)

                # 同时验证历史 "建设银行" 与新 "银行卡" 均计入 "银行卡" 渠道
                self.assertTrue(ledger._pay_is_card("招商银行储蓄卡(1234)"))
                self.assertTrue(ledger._pay_is_card("工商银行借记卡"))
                self.assertTrue(ledger._pay_is_card("农业银行"))
                self.assertTrue(ledger._pay_is_card("中国银行"))
                self.assertTrue(ledger._pay_is_card("建设银行(0000)"))
                self.assertFalse(ledger._pay_is_card("零钱"))
                self.assertFalse(ledger._pay_is_card("余额"))
                self.assertFalse(ledger._pay_is_card("花呗"))
                (ledger.DATA / "2026-08.json").write_text(
                    json.dumps({"month": "2026-08", "imports": [], "transactions": [
                        {"id": "b1", "time": "2026-08-01 10:00:00", "date": "2026-08-01", "platform": "建设银行",
                         "type": "expense", "amount": 10.0, "cat": "餐饮", "merchant": "店", "dup_of": None},
                    ]}, ensure_ascii=False),
                    encoding="utf-8",
                )
                (ledger.DATA / "2026-09.json").write_text(
                    json.dumps({"month": "2026-09", "imports": [], "transactions": [
                        {"id": "b2", "time": "2026-09-01 10:00:00", "date": "2026-09-01", "platform": "银行卡",
                         "type": "expense", "amount": 12.0, "cat": "餐饮", "merchant": "店", "dup_of": None},
                    ]}, ensure_ascii=False),
                    encoding="utf-8",
                )
                ledger._MONTH_CACHE.clear()
                cov2 = ledger.coverage(12)
                by_m = {r["month"]: r["counts"] for r in cov2["months"]}
                self.assertEqual(by_m["2026-08"]["银行卡"], 1)
                self.assertEqual(by_m["2026-09"]["银行卡"], 1)
            finally:
                ledger.DATA, ledger.RULES_PATH = old_data, old_rules
                ledger._MONTH_CACHE.clear()
                ledger._RULES_CACHE = {"key": None, "value": None}
                ledger._TREND_CACHE = {"key": None, "value": None}

    def test_bulk_update_delete_manual_budgets_and_compare(self):
        with tempfile.TemporaryDirectory() as td:
            old_data, old_rules = ledger.DATA, ledger.RULES_PATH
            ledger.DATA = Path(td) / "data"
            ledger.RULES_PATH = Path(td) / "rules.json"
            ledger.DATA.mkdir()
            ledger._MONTH_CACHE.clear()
            ledger._RULES_CACHE = {"key": None, "value": None}
            ledger._TREND_CACHE = {"key": None, "value": None}
            rules = {
                "spend_categories": ["餐饮", "购物", "其他"],
                "income_categories": ["工资", "差旅报销", "代付回款", "其他收入"],
                "keywords": {}, "merchant_overrides": {},
            }
            ledger.RULES_PATH.write_text(json.dumps(rules, ensure_ascii=False), encoding="utf-8")
            try:
                for m, amt in (("2026-07", 200.0), ("2026-08", 200.0), ("2026-09", 200.0)):
                    (ledger.DATA / f"{m}.json").write_text(json.dumps({
                        "month": m, "imports": [],
                        "transactions": [
                            {"id": f"e_{m}", "time": f"{m}-05 12:00:00", "date": f"{m}-05", "platform": "微信支付",
                             "type": "expense", "amount": amt, "cat": "餐饮", "merchant": "饭店", "dup_of": None},
                        ],
                    }, ensure_ascii=False), encoding="utf-8")
                (ledger.DATA / "2026-10.json").write_text(json.dumps({
                    "month": "2026-10", "imports": [],
                    "transactions": [
                        {"id": "imp1", "time": "2026-10-05 12:00:00", "date": "2026-10-05", "platform": "微信支付",
                         "type": "expense", "amount": 600.0, "cat": "餐饮", "merchant": "大餐", "dup_of": None},
                        {"id": "man1", "time": "2026-10-06 12:00:00", "date": "2026-10-06", "platform": "手动记账",
                         "source_file": "manual", "type": "expense", "amount": 50.0, "cat": "其他", "merchant": "现金", "dup_of": None},
                    ],
                }, ensure_ascii=False), encoding="utf-8")

                s10 = ledger.summary("2026-10")
                self.assertEqual(s10["compare"]["baseline_months"], 3)
                self.assertIn("餐饮", s10["compare"]["cat_anomalies"])

                out_b = ledger.save_budgets({"餐饮": 500, "购物": 0})
                self.assertEqual(out_b["budgets"], {"餐饮": 500.0})

                out_bulk = ledger.bulk_update_txns([{"month": "2026-10", "id": "imp1"}, {"month": "2026-10", "id": "man1"}], cat="购物")
                self.assertEqual(out_bulk["updated"], 2)
                txns = {t["id"]: t for t in ledger.load_month("2026-10")["transactions"]}
                self.assertEqual(txns["imp1"]["cat"], "购物")
                self.assertEqual(txns["man1"]["cat"], "购物")

                with self.assertRaises(ValueError):
                    ledger.delete_manual_txn("2026-10", "imp1")
                ledger.delete_manual_txn("2026-10", "man1")
                self.assertEqual(len(ledger.load_month("2026-10")["transactions"]), 1)
            finally:
                ledger.DATA, ledger.RULES_PATH = old_data, old_rules
                ledger._MONTH_CACHE.clear()
                ledger._RULES_CACHE = {"key": None, "value": None}
                ledger._TREND_CACHE = {"key": None, "value": None}

    def test_bank_match_conflicts_ties_and_unlink(self):
        bank_wx = {"id": "b1", "date": "2026-11-05", "type": "expense", "amount": 50.0,
                   "raw_cat": "快捷支付", "merchant": "财付通-某店", "desc": "快捷支付", "pay": "招商银行储蓄卡(6688)"}
        ali_cand = {"id": "a1", "date": "2026-11-05", "platform": "支付宝", "type": "expense",
                    "amount": 50.0, "pay": "招商银行储蓄卡(6688)"}
        self.assertIsNone(ledger._match_bank(bank_wx, [ali_cand], set()))

        wrong_tail = {"id": "w1", "date": "2026-11-05", "platform": "微信支付", "type": "expense",
                      "amount": 50.0, "pay": "招商银行储蓄卡(1234)"}
        self.assertIsNone(ledger._match_bank(bank_wx, [wrong_tail], set()))

        w_tie1 = {"id": "wt1", "date": "2026-11-05", "platform": "微信支付", "type": "expense",
                  "amount": 50.0, "pay": "招商银行储蓄卡(6688)"}
        w_tie2 = {"id": "wt2", "date": "2026-11-05", "platform": "微信支付", "type": "expense",
                  "amount": 50.0, "pay": "招商银行储蓄卡(6688)"}
        self.assertIsNone(ledger._match_bank(bank_wx, [w_tie1, w_tie2], set()))

        self.assertEqual(ledger._match_bank(bank_wx, [w_tie1], set())["id"], "wt1")
        bank_wx["no_auto_match"] = True
        self.assertIsNone(ledger._match_bank(bank_wx, [w_tie1], set()))

    def test_partial_refund_inherits_non_core_bucket(self):
        with tempfile.TemporaryDirectory() as td:
            old_data, old_rules = ledger.DATA, ledger.RULES_PATH
            ledger.DATA = Path(td) / "data"
            ledger.RULES_PATH = Path(td) / "rules.json"
            ledger.DATA.mkdir()
            ledger._MONTH_CACHE.clear()
            ledger._RULES_CACHE = {"key": None, "value": None}
            ledger.RULES_PATH.write_text(json.dumps({
                "spend_categories": ["购物", "餐饮", "其他"],
                "income_categories": ["工资", "差旅报销", "代付回款", "其他收入"],
                "keywords": {}, "merchant_overrides": {},
            }, ensure_ascii=False), encoding="utf-8")
            try:
                (ledger.DATA / "2026-11.json").write_text(json.dumps({
                    "month": "2026-11", "imports": [], "transactions": [
                        {"id": "e1", "date": "2026-11-02", "platform": "支付宝", "type": "expense",
                         "amount": 1200.0, "cat": "购物", "merchant": "某旗舰店", "dup_of": None},
                        {"id": "r1", "date": "2026-11-05", "platform": "支付宝", "type": "refund",
                         "amount": 200.0, "cat": "购物", "merchant": "某旗舰店", "dup_of": None},
                    ],
                }, ensure_ascii=False), encoding="utf-8")
                cf = ledger.rolling_cashflow(12)
                self.assertAlmostEqual(cf["core_expense_total"], 0.0, places=2)
                self.assertAlmostEqual(cf["non_core_expense_total"], 1000.0, places=2)
            finally:
                ledger.DATA, ledger.RULES_PATH = old_data, old_rules
                ledger._MONTH_CACHE.clear()
                ledger._RULES_CACHE = {"key": None, "value": None}


if __name__ == "__main__":
    unittest.main()
