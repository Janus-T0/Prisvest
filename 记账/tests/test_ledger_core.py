# -*- coding: utf-8 -*-
"""记账核心离线单测：对账方向、ID 回退、滚动收支、月度缓存。"""
import json
import sys
import tempfile
import unittest
from pathlib import Path

LEDGER_DIR = Path(__file__).resolve().parent.parent
MODELS_DIR = LEDGER_DIR.parent / "models"
for _p in (LEDGER_DIR, MODELS_DIR):
    if str(_p) not in sys.path:
        sys.path.insert(0, str(_p))

import ledger  # noqa: E402


def txn(typ, amount, cat, **extra):
    d = {"type": typ, "amount": amount, "cat": cat, "dup_of": None}
    d.update(extra)
    return d


class LedgerCoreTest(unittest.TestCase):
    def setUp(self):
        import shutil
        self._old_base = ledger.BASE
        self._old_fx_cache = dict(ledger._FX_CFG_CACHE)
        self._iso_td = tempfile.TemporaryDirectory()
        iso_base = Path(self._iso_td.name) / "记账"
        iso_base.mkdir(parents=True, exist_ok=True)
        src_rules_ex = self._old_base / "rules.example.json"
        if src_rules_ex.exists():
            shutil.copy2(src_rules_ex, iso_base / "rules.example.json")
        ledger.BASE = iso_base
        ledger._FX_CFG_CACHE = {"key": None, "value": ("CNY", {})}

    def tearDown(self):
        ledger.BASE = self._old_base
        ledger._FX_CFG_CACHE = {"key": None, "value": ("CNY", {})}
        self._iso_td.cleanup()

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
            rules_obj = json.loads((ledger.BASE / "rules.example.json").read_text(encoding="utf-8"))
            rules_obj["reimb_fixed_allowance_monthly"] = 0
            rules_obj["reimb_merchants"] = ["示例公司"]
            tmp_rules = Path(td) / "rules.json"
            tmp_rules.write_text(json.dumps(rules_obj, ensure_ascii=False), encoding="utf-8")
            ledger.RULES_PATH = tmp_rules
            ledger._RULES_CACHE = {"key": None, "value": None}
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
                ledger._RULES_CACHE = {"key": None, "value": None}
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

    def test_xiaohebao_classified_as_internal_transfer_and_overrideable(self):
        import csv
        with tempfile.TemporaryDirectory() as td:
            d = Path(td)
            old_data, old_rules, old_base = ledger.DATA, ledger.RULES_PATH, ledger.BASE
            ledger.BASE = d
            ledger.DATA = d / "data"
            ledger.RULES_PATH = d / "rules.json"
            ledger.DATA.mkdir()
            ledger._MONTH_CACHE.clear()
            ledger._RULES_CACHE = {"key": None, "value": None}
            ledger._TREND_CACHE = {"key": None, "value": None}
            rules = json.loads((old_base / "rules.example.json").read_text(encoding="utf-8"))
            ledger.RULES_PATH.write_text(json.dumps(rules, ensure_ascii=False), encoding="utf-8")
            try:
                p = d / "ali.csv"
                with open(p, "w", encoding="utf-8-sig", newline="") as f:
                    w = csv.writer(f)
                    w.writerow(["交易时间", "交易分类", "交易对方", "商品说明", "收/支", "金额", "收/付款方式", "交易状态", "交易订单号", "备注"])
                    w.writerow(["2026-12-01 10:00:00", "其他", "支付宝小荷包(?攒亿点点)", "攒钱", "支出", "10150.00", "余额宝", "交易成功", "A1", ""])
                    w.writerow(["2026-12-02 10:00:00", "其他", "支付宝小荷包(房租与水电)", "转入", "支出", "1550.00", "招商银行储蓄卡(0000)", "交易成功", "A2", ""])
                    w.writerow(["2026-12-03 10:00:00", "餐饮美食", "星巴克", "咖啡", "支出", "35.00", "支付宝小荷包(日常)", "交易成功", "A3", ""])
                ledger.import_files([str(p)])
                s = ledger.summary("2026-12")
                self.assertAlmostEqual(s["totals"]["expense"], 35.0, places=2)
                txns = {t["merchant"]: t for t in ledger.load_month("2026-12")["transactions"]}
                self.assertEqual(txns["支付宝小荷包(?攒亿点点)"]["type"], "transfer")
                self.assertEqual(txns["支付宝小荷包(?攒亿点点)"]["cat"], "内部划转")
                self.assertEqual(txns["支付宝小荷包(房租与水电)"]["type"], "transfer")
                top_names = [x["name"] for x in s["top_merchants"]]
                self.assertNotIn("支付宝小荷包(?攒亿点点)", top_names)
                self.assertNotIn("支付宝小荷包(房租与水电)", top_names)
                # 显式 override 仍可覆盖回指定支出分类
                rules["merchant_overrides"]["支付宝小荷包(房租与水电)"] = "住房"
                ledger.RULES_PATH.write_text(json.dumps(rules, ensure_ascii=False), encoding="utf-8")
                ledger._RULES_CACHE = {"key": None, "value": None}
                p2 = d / "ali2.csv"
                with open(p2, "w", encoding="utf-8-sig", newline="") as f:
                    w = csv.writer(f)
                    w.writerow(["交易时间", "交易分类", "交易对方", "商品说明", "收/支", "金额", "收/付款方式", "交易状态", "交易订单号", "备注"])
                    w.writerow(["2026-12-04 10:00:00", "其他", "支付宝小荷包(房租与水电)", "转入", "支出", "1550.00", "余额", "交易成功", "A4", ""])
                ledger.import_files([str(p2)])
                t4 = next(t for t in ledger.load_month("2026-12")["transactions"] if t["id"].endswith("A4"))
                self.assertEqual(t4["type"], "expense")
                self.assertEqual(t4["cat"], "住房")
            finally:
                ledger.BASE, ledger.DATA, ledger.RULES_PATH = old_base, old_data, old_rules
                ledger._MONTH_CACHE.clear()
                ledger._RULES_CACHE = {"key": None, "value": None}
                ledger._TREND_CACHE = {"key": None, "value": None}

    def test_import_files_mixed_encrypted_and_plain(self):
        import csv
        import io
        import zipfile
        with tempfile.TemporaryDirectory() as td:
            d = Path(td)
            old_data, old_rules, old_base = ledger.DATA, ledger.RULES_PATH, ledger.BASE
            ledger.BASE = d
            ledger.DATA = d / "data"
            ledger.RULES_PATH = d / "rules.json"
            ledger.DATA.mkdir()
            ledger._MONTH_CACHE.clear()
            ledger._RULES_CACHE = {"key": None, "value": None}
            ledger._TREND_CACHE = {"key": None, "value": None}
            rules = json.loads((old_base / "rules.example.json").read_text(encoding="utf-8"))
            ledger.RULES_PATH.write_text(json.dumps(rules, ensure_ascii=False), encoding="utf-8")
            try:
                plain = d / "plain.csv"
                with open(plain, "w", encoding="utf-8-sig", newline="") as f:
                    w = csv.writer(f)
                    w.writerow(["交易时间", "交易分类", "交易对方", "商品说明", "收/支", "金额", "收/付款方式", "交易状态", "交易订单号", "备注"])
                    w.writerow(["2026-12-01 12:00:00", "餐饮美食", "食堂", "午餐", "支出", "20.00", "余额", "交易成功", "P1", ""])

                from pypdf import PdfWriter
                from pypdf.generic import DecodedStreamObject, DictionaryObject, NameObject
                w_pdf = PdfWriter()
                page = w_pdf.add_blank_page(width=612, height=792)
                font = DictionaryObject({
                    NameObject("/Type"): NameObject("/Font"),
                    NameObject("/Subtype"): NameObject("/Type1"),
                    NameObject("/BaseFont"): NameObject("/Helvetica"),
                })
                page[NameObject("/Resources")] = DictionaryObject({
                    NameObject("/Font"): DictionaryObject({NameObject("/F1"): w_pdf._add_object(font)})
                })
                st = DecodedStreamObject()
                st.set_data(b"BT /F1 12 Tf 72 720 Td (2026-12-02 CNY -55.00 1000.00 PAY CAFE) Tj ET")
                page[NameObject("/Contents")] = w_pdf._add_object(st)
                w_pdf.encrypt("778899")
                enc_pdf = d / "enc.pdf"
                with open(enc_pdf, "wb") as f:
                    w_pdf.write(f)

                rep1 = ledger.import_files([str(plain), str(enc_pdf)])
                self.assertEqual(rep1["added"], 1)
                self.assertEqual(rep1["touched_months"], ["2026-12"])
                self.assertEqual(len(rep1["need_password_files"]), 1)
                self.assertFalse(rep1["need_password_files"][0]["wrong_password"])

                rep2 = ledger.import_files([str(enc_pdf)], passwords={str(enc_pdf): "000000"})
                self.assertEqual(rep2["added"], 0)
                self.assertEqual(rep2["touched_months"], [])
                self.assertTrue(rep2["need_password_files"][0]["wrong_password"])

                rep3 = ledger.import_files([str(enc_pdf)], passwords={str(enc_pdf): "778899"})
                self.assertEqual(rep3["added"], 1)
                self.assertEqual(rep3["touched_months"], ["2026-12"])
                self.assertEqual(rep3["need_password_files"], [])
            finally:
                ledger.BASE, ledger.DATA, ledger.RULES_PATH = old_base, old_data, old_rules
                ledger._MONTH_CACHE.clear()
                ledger._RULES_CACHE = {"key": None, "value": None}
                ledger._TREND_CACHE = {"key": None, "value": None}

    def test_override_to_transfer_inv_repay_and_custom_self_wallet(self):
        import csv
        with tempfile.TemporaryDirectory() as td:
            d = Path(td)
            old_data, old_rules, old_base = ledger.DATA, ledger.RULES_PATH, ledger.BASE
            ledger.BASE = d
            ledger.DATA = d / "data"
            ledger.RULES_PATH = d / "rules.json"
            ledger.DATA.mkdir()
            ledger._MONTH_CACHE.clear()
            ledger._RULES_CACHE = {"key": None, "value": None}
            ledger._TREND_CACHE = {"key": None, "value": None}
            rules = json.loads((old_base / "rules.example.json").read_text(encoding="utf-8"))
            rules["merchant_overrides"]["某小众存钱罐"] = "内部划转"
            rules["merchant_overrides"]["某定投平台"] = "投资"
            rules["merchant_overrides"]["某借贷还款"] = "还款"
            rules["self_wallet_keywords"] = ["微众活期"]
            ledger.RULES_PATH.write_text(json.dumps(rules, ensure_ascii=False), encoding="utf-8")
            try:
                p = d / "ali_ov.csv"
                with open(p, "w", encoding="utf-8-sig", newline="") as f:
                    w = csv.writer(f)
                    w.writerow(["交易时间", "交易分类", "交易对方", "商品说明", "收/支", "金额", "收/付款方式", "交易状态", "交易订单号", "备注"])
                    w.writerow(["2026-12-01 10:00:00", "其他", "某小众存钱罐", "转入", "支出", "500.00", "余额", "交易成功", "O1", ""])
                    w.writerow(["2026-12-02 10:00:00", "其他", "某定投平台", "定投", "支出", "1000.00", "余额", "交易成功", "O2", ""])
                    w.writerow(["2026-12-03 10:00:00", "其他", "某借贷还款", "还款", "支出", "300.00", "余额", "交易成功", "O3", ""])
                    w.writerow(["2026-12-04 10:00:00", "其他", "微众活期账户", "转入", "支出", "2000.00", "余额", "交易成功", "O4", ""])
                    w.writerow(["2026-12-05 10:00:00", "收入", "微众活期账户", "昨日收益", "收入", "2.50", "余额", "交易成功", "O5", ""])
                    w.writerow(["2026-12-06 10:00:00", "餐饮美食", "食堂", "午饭", "支出", "25.00", "余额", "交易成功", "O6", ""])
                ledger.import_files([str(p)])
                txns = {t["id"].split(":")[-1]: t for t in ledger.load_month("2026-12")["transactions"]}
                self.assertEqual(txns["O1"]["type"], "transfer")
                self.assertEqual(txns["O1"]["cat"], "内部划转")
                self.assertEqual(txns["O2"]["type"], "investment")
                self.assertEqual(txns["O3"]["type"], "repayment")
                self.assertEqual(txns["O4"]["type"], "transfer")
                self.assertEqual(txns["O4"]["cat"], "内部划转")
                self.assertEqual(txns["O5"]["type"], "income")
                s = ledger.summary("2026-12")
                self.assertAlmostEqual(s["totals"]["expense"], 25.0, places=2)
                self.assertAlmostEqual(s["totals"]["income"], 2.5, places=2)
            finally:
                ledger.BASE, ledger.DATA, ledger.RULES_PATH = old_base, old_data, old_rules
                ledger._MONTH_CACHE.clear()
                ledger._RULES_CACHE = {"key": None, "value": None}
                ledger._TREND_CACHE = {"key": None, "value": None}

    def test_archive_originals_single_and_cross_month(self):
        with tempfile.TemporaryDirectory() as td:
            d = Path(td)
            old_base = ledger.BASE
            ledger.BASE = d
            try:
                f_single = d / "single.csv"
                f_cross = d / "cross.csv"
                f_single.write_text("a", encoding="utf-8")
                f_cross.write_text("b", encoding="utf-8")
                parsed = [
                    ("支付宝", [{"date": "2026-11-05"}, {"date": "2026-11-28"}]),
                    ("支付宝", [{"date": "2026-11-21"}, {"date": "2026-12-01"}, {"date": "2026-12-21"}]),
                ]
                archived, folders = ledger._archive_originals([str(f_single), str(f_cross)], parsed)
                self.assertEqual(sorted(archived), ["cross.csv", "single.csv"])
                self.assertEqual(folders, ["2026-11", "2026-11-21_2026-12-21"])
                self.assertTrue((d / "原始账单" / "2026-11" / "single.csv").exists())
                self.assertTrue((d / "原始账单" / "2026-11-21_2026-12-21" / "cross.csv").exists())
            finally:
                ledger.BASE = old_base

    def test_archive_decrypted_zip_and_pdf_without_password_file(self):
        import csv
        import hashlib
        import hmac
        import io
        import os
        import struct
        import zlib
        from cryptography.hazmat.primitives.ciphers import Cipher, algorithms, modes
        from pypdf import PdfReader, PdfWriter
        from pypdf.generic import DecodedStreamObject, DictionaryObject, NameObject

        def build_aes_zip(zip_path, member_name, data, password):
            co = zlib.compressobj(6, zlib.DEFLATED, -15)
            comp = co.compress(data) + co.flush()
            salt = os.urandom(16)
            dk = hashlib.pbkdf2_hmac("sha1", password.encode("utf-8"), salt, 1000, 66)
            enc_key, auth_key, pw_verify = dk[:32], dk[32:64], dk[64:]
            cipher = Cipher(algorithms.AES(enc_key), modes.ECB()).encryptor()
            blocks = (len(comp) + 15) // 16
            ctr_buf = b"".join((1 + i).to_bytes(16, "little") for i in range(blocks))
            ks = cipher.update(ctr_buf)[:len(comp)]
            ct = (int.from_bytes(comp, "big") ^ int.from_bytes(ks, "big")).to_bytes(len(comp), "big")
            mac = hmac.new(auth_key, ct, hashlib.sha1).digest()[:10]
            payload = salt + pw_verify + ct + mac
            extra = struct.pack("<HHH2sBH", 0x9901, 7, 2, b"AE", 3, 8)
            fname = member_name.encode("utf-8")
            lh = struct.pack("<IHHHHHIIIHH", 0x04034B50, 51, 0x0801, 99, 0, 0,
                             0, len(payload), len(data), len(fname), len(extra))
            ch = struct.pack("<IHHHHHHIIIHHHHHII", 0x02014B50, 51, 51, 0x0801, 99, 0, 0,
                             0, len(payload), len(data), len(fname), len(extra), 0, 0, 0, 0, 0)
            eocd = struct.pack("<IHHHHIIH", 0x06054B50, 0, 0, 1, 1,
                               len(ch) + len(fname) + len(extra),
                               len(lh) + len(fname) + len(extra) + len(payload), 0)
            Path(zip_path).write_bytes(lh + fname + extra + payload + ch + fname + extra + eocd)

        with tempfile.TemporaryDirectory() as td:
            d = Path(td)
            old_data, old_rules, old_base = ledger.DATA, ledger.RULES_PATH, ledger.BASE
            ledger.BASE = d
            ledger.DATA = d / "data"
            ledger.RULES_PATH = d / "rules.json"
            ledger.DATA.mkdir()
            ledger._MONTH_CACHE.clear()
            ledger._RULES_CACHE = {"key": None, "value": None}
            ledger._TREND_CACHE = {"key": None, "value": None}
            rules = json.loads((old_base / "rules.example.json").read_text(encoding="utf-8"))
            ledger.RULES_PATH.write_text(json.dumps(rules, ensure_ascii=False), encoding="utf-8")
            try:
                buf = io.StringIO()
                csv.writer(buf).writerows([
                    ["交易时间", "交易分类", "交易对方", "商品说明", "收/支", "金额", "收/付款方式", "交易状态", "交易订单号", "备注"],
                    ["2026-12-05 12:00:00", "餐饮美食", "某餐馆", "午餐", "支出", "30.00", "余额", "交易成功", "Z1", ""],
                ])
                zp = d / "ali_enc.zip"
                build_aes_zip(zp, "sub/../../ali_plain.csv", buf.getvalue().encode("utf-8-sig"), "112233")

                w_pdf = PdfWriter()
                page = w_pdf.add_blank_page(width=612, height=792)
                font = DictionaryObject({
                    NameObject("/Type"): NameObject("/Font"),
                    NameObject("/Subtype"): NameObject("/Type1"),
                    NameObject("/BaseFont"): NameObject("/Helvetica"),
                })
                page[NameObject("/Resources")] = DictionaryObject({
                    NameObject("/Font"): DictionaryObject({NameObject("/F1"): w_pdf._add_object(font)})
                })
                st = DecodedStreamObject()
                st.set_data(b"BT /F1 12 Tf 72 720 Td (2026-12-06 CNY -88.00 1000.00 PAY CAFE) Tj ET")
                page[NameObject("/Contents")] = w_pdf._add_object(st)
                w_pdf.encrypt("445566")
                enc_pdf = d / "bank_enc.pdf"
                with open(enc_pdf, "wb") as f:
                    w_pdf.write(f)

                rep = ledger.import_files([str(zp), str(enc_pdf)], passwords={str(zp): "112233", str(enc_pdf): "445566"})
                self.assertEqual(rep["added"], 2)
                arch_dir = d / "原始账单" / "2026-12"
                files = sorted(p.name for p in arch_dir.iterdir())
                self.assertEqual(files, ["ali_plain.csv", "bank_enc.pdf"])
                self.assertFalse((d / "原始账单" / "ali_plain.csv").exists())
                self.assertFalse(PdfReader(str(arch_dir / "bank_enc.pdf")).is_encrypted)
                self.assertIn("某餐馆", (arch_dir / "ali_plain.csv").read_text(encoding="utf-8-sig"))

                # 再次导入相同加密压缩包不应生成 _2 副本
                ledger.import_files([str(zp)], passwords={str(zp): "112233"})
                files2 = sorted(p.name for p in arch_dir.iterdir())
                self.assertEqual(files2, ["ali_plain.csv", "bank_enc.pdf"])
            finally:
                ledger.BASE, ledger.DATA, ledger.RULES_PATH = old_base, old_data, old_rules
                ledger._MONTH_CACHE.clear()
                ledger._RULES_CACHE = {"key": None, "value": None}
                ledger._TREND_CACHE = {"key": None, "value": None}

    def test_merchant_rules_crud_and_apply_existing(self):
        with tempfile.TemporaryDirectory() as td:
            d = Path(td)
            old_base, old_data, old_rules = ledger.BASE, ledger.DATA, ledger.RULES_PATH
            try:
                ledger.BASE = d
                ledger.DATA = d / "data"
                ledger.RULES_PATH = d / "rules.json"
                ledger._MONTH_CACHE.clear()
                ledger._RULES_CACHE = {"key": None, "value": None}
                ledger._TREND_CACHE = {"key": None, "value": None}
                # 写入最小规则与一笔自动分类为「其他」的流水 + 一笔已手动改过的流水
                rules = json.loads((old_base / "rules.example.json").read_text(encoding="utf-8"))
                rules["merchant_overrides"] = {}
                ledger.save_rules(rules)
                ledger.save_month({
                    "month": "2026-12",
                    "imports": [],
                    "transactions": [
                        {
                            "id": "wx:1", "platform": "微信支付", "time": "2026-12-01 09:00:00",
                            "date": "2026-12-01", "type": "expense", "amount": 18.0,
                            "merchant": "街角咖啡馆", "desc": "美式", "pay": "零钱",
                            "status": "支付成功", "raw_cat": "其他", "cat": "其他",
                            "note": "", "manual": False, "dup_of": None, "source_file": "a.csv",
                        },
                        {
                            "id": "wx:2", "platform": "微信支付", "time": "2026-12-02 09:00:00",
                            "date": "2026-12-02", "type": "expense", "amount": 25.0,
                            "merchant": "街角咖啡馆", "desc": "礼盒", "pay": "零钱",
                            "status": "支付成功", "raw_cat": "其他", "cat": "人情往来",
                            "note": "", "manual": True, "dup_of": None, "source_file": "a.csv",
                        },
                    ],
                })
                r0 = ledger.list_merchant_rules()
                self.assertTrue(r0["ok"])
                self.assertEqual(r0["rules"], [])
                self.assertIn("餐饮", r0["categories"])

                r1 = ledger.save_merchant_rule("街角咖啡馆", "餐饮", apply_existing=True)
                self.assertTrue(r1["ok"])
                self.assertEqual(r1["updated_txns"], 1)
                self.assertEqual(r1["rules"], [{"merchant": "街角咖啡馆", "cat": "餐饮", "match": "exact"}])
                txns = {t["id"]: t for t in ledger.load_month("2026-12")["transactions"]}
                self.assertEqual(txns["wx:1"]["cat"], "餐饮")
                self.assertEqual(txns["wx:2"]["cat"], "人情往来")  # 手动改过的不被覆盖

                r2 = ledger.delete_merchant_rule("街角咖啡馆")
                self.assertTrue(r2["ok"])
                self.assertTrue(r2["removed"])
                self.assertEqual(r2["rules"], [])
            finally:
                ledger.BASE, ledger.DATA, ledger.RULES_PATH = old_base, old_data, old_rules
                ledger._MONTH_CACHE.clear()
                ledger._RULES_CACHE = {"key": None, "value": None}
                ledger._TREND_CACHE = {"key": None, "value": None}

    def test_sanitized_backup_zip_excludes_credentials(self):
        import io
        import zipfile
        models_dir = Path(__file__).resolve().parents[2] / "models"
        if str(models_dir) not in sys.path:
            sys.path.insert(0, str(models_dir))
        import routes_books

        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            (root / "models").mkdir(parents=True)
            (root / "记账" / "data").mkdir(parents=True)
            (root / "data.json").write_text('{"hero": {"net_worth": 100}}', encoding="utf-8")
            (root / "models" / "config.json").write_text('{"monthly": {"base_equity": 1000}}', encoding="utf-8")
            (root / "记账" / "rules.json").write_text('{"merchant_overrides": {"星巴克": "餐饮"}}', encoding="utf-8")
            (root / "记账" / "data" / "2026-12.json").write_text('{"month": "2026-12", "transactions": []}', encoding="utf-8")
            (root / "记账" / "mail_sync_config.json").write_text(json.dumps({
                "version": 2,
                "accounts": [{
                    "id": "acc1",
                    "provider": "qq",
                    "email": "bills@qq.com",
                    "secret_dpapi": "DPAPI_SUPER_SECRET_BLOB",
                    "lookback_days": 35,
                }],
                "sender_passwords": {
                    "bill@cmbchina.com": "DPAPI_BILL_PWD_BLOB",
                },
            }), encoding="utf-8")

            raw_zip = routes_books.build_sanitized_backup_zip(root, ledger_mod=None)
            with zipfile.ZipFile(io.BytesIO(raw_zip), "r") as zf:
                names = set(zf.namelist())
                self.assertIn("data.json", names)
                self.assertIn("models/config.json", names)
                self.assertIn("记账/rules.json", names)
                self.assertIn("记账/data/2026-12.json", names)
                self.assertIn("记账/mail_sync_config.sanitized.json", names)
                self.assertIn("manifest.json", names)
                sanitized_text = zf.read("记账/mail_sync_config.sanitized.json").decode("utf-8")
                self.assertNotIn("secret_dpapi", sanitized_text)
                self.assertNotIn("DPAPI_SUPER_SECRET_BLOB", sanitized_text)
                self.assertNotIn("sender_passwords", sanitized_text)
                self.assertNotIn("DPAPI_BILL_PWD_BLOB", sanitized_text)
                self.assertIn("bills@qq.com", sanitized_text)

    def test_restore_sanitized_backup_zip_preserves_credentials_and_rejects_bad_paths(self):
        import io
        import zipfile
        models_dir = Path(__file__).resolve().parents[2] / "models"
        if str(models_dir) not in sys.path:
            sys.path.insert(0, str(models_dir))
        import routes_books

        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            (root / "models").mkdir(parents=True)
            (root / "记账" / "data").mkdir(parents=True)
            (root / "data.json").write_text('{"hero": {"net_worth": 100}}', encoding="utf-8")
            (root / "models" / "config.json").write_text('{"monthly": {"base_equity": 1000}}', encoding="utf-8")
            (root / "记账" / "rules.json").write_text('{"merchant_overrides": {"星巴克": "餐饮"}}', encoding="utf-8")
            (root / "记账" / "data" / "2026-12.json").write_text('{"month": "2026-12", "transactions": [{"id": "t1"}]}', encoding="utf-8")
            orig_mail_cfg = json.dumps({
                "version": 2,
                "accounts": [{"id": "acc1", "email": "bills@qq.com", "secret_dpapi": "KEEP_ME_SECRET"}],
                "sender_passwords": {"bill@cmbchina.com": "KEEP_ME_PWD"},
            })
            (root / "记账" / "mail_sync_config.json").write_text(orig_mail_cfg, encoding="utf-8")

            # Export a legitimate backup, then inject a Zip Slip entry & a fake mail_sync_config.json
            raw_zip = routes_books.build_sanitized_backup_zip(root, ledger_mod=None)
            buf = io.BytesIO()
            with zipfile.ZipFile(io.BytesIO(raw_zip), "r") as zin, zipfile.ZipFile(buf, "w") as zout:
                for info in zin.infolist():
                    zout.writestr(info, zin.read(info.filename))
                zout.writestr("../evil.txt", "pwned")
                zout.writestr("记账/mail_sync_config.json", '{"accounts": []}')
            tampered_zip = buf.getvalue()

            # Mutate local data to verify restore overwrites it and creates a pre-restore backup
            (root / "data.json").write_text('{"hero": {"net_worth": 999}}', encoding="utf-8")
            (root / "记账" / "data" / "2026-12.json").write_text('{"month": "2026-12", "transactions": []}', encoding="utf-8")

            res = routes_books.restore_sanitized_backup_zip(tampered_zip, root, ledger_mod=None)
            self.assertTrue(res["ok"])
            self.assertTrue(res["credentials_preserved"])
            self.assertIn("data.json", res["restored"])
            self.assertIn("记账/data/2026-12.json", res["restored"])
            self.assertIn("../evil.txt", res["skipped"])
            self.assertIn("记账/mail_sync_config.json", res["skipped"])

            # Verify data restored, credentials untouched, no Zip Slip, pre-restore backup created
            self.assertEqual(json.loads((root / "data.json").read_text(encoding="utf-8"))["hero"]["net_worth"], 100)
            self.assertEqual(len(json.loads((root / "记账" / "data" / "2026-12.json").read_text(encoding="utf-8"))["transactions"]), 1)
            self.assertEqual((root / "记账" / "mail_sync_config.json").read_text(encoding="utf-8"), orig_mail_cfg)
            self.assertFalse((root.parent / "evil.txt").exists())
            self.assertTrue(Path(res["backup_dir"]).exists())
            self.assertEqual(json.loads((Path(res["backup_dir"]) / "data.json").read_text(encoding="utf-8"))["hero"]["net_worth"], 999)

            # Invalid / non-Prisvest ZIP must be rejected
            with self.assertRaises(ValueError):
                routes_books.restore_sanitized_backup_zip(b"not a zip", root, ledger_mod=None)
            bad_buf = io.BytesIO()
            with zipfile.ZipFile(bad_buf, "w") as zbad:
                zbad.writestr("data.json", "{}")
            with self.assertRaises(ValueError):
                routes_books.restore_sanitized_backup_zip(bad_buf.getvalue(), root, ledger_mod=None)

    def test_build_sanitized_backup_zip_reads_real_mail_sync_config_path(self):
        import io
        import os
        import zipfile
        models_dir = Path(__file__).resolve().parents[2] / "models"
        if str(models_dir) not in sys.path:
            sys.path.insert(0, str(models_dir))
        import routes_books

        with tempfile.TemporaryDirectory() as td, tempfile.TemporaryDirectory() as mail_td:
            root = Path(td)
            (root / "models").mkdir(parents=True)
            (root / "记账" / "data").mkdir(parents=True)
            (root / "data.json").write_text('{"hero": {"net_worth": 100}}', encoding="utf-8")
            mail_cfg = Path(mail_td) / "config.json"
            mail_cfg.write_text(json.dumps({
                "version": 2,
                "accounts": [{
                    "id": "acc_real",
                    "provider": "qq",
                    "email": "real@qq.com",
                    "secret_dpapi": "DPAPI_REAL_SECRET",
                }],
                "sender_passwords": {
                    "bill@cmbchina.com": {"secret_dpapi": "DPAPI_REAL_PWD"},
                },
            }), encoding="utf-8")

            raw_zip = routes_books.build_sanitized_backup_zip(root, ledger_mod=None, mail_cfg_path=mail_cfg)
            with zipfile.ZipFile(io.BytesIO(raw_zip), "r") as zf:
                sanitized_text = zf.read("记账/mail_sync_config.sanitized.json").decode("utf-8")
                self.assertIn("real@qq.com", sanitized_text)
                self.assertNotIn("secret_dpapi", sanitized_text)
                self.assertNotIn("DPAPI_REAL_SECRET", sanitized_text)
                self.assertNotIn("sender_passwords", sanitized_text)
                self.assertNotIn("DPAPI_REAL_PWD", sanitized_text)

            old_env = os.environ.get("PRISVEST_MAIL_DIR")
            os.environ["PRISVEST_MAIL_DIR"] = mail_td
            try:
                raw_zip_env = routes_books.build_sanitized_backup_zip(root, ledger_mod=None)
                with zipfile.ZipFile(io.BytesIO(raw_zip_env), "r") as zf:
                    self.assertIn("real@qq.com", zf.read("记账/mail_sync_config.sanitized.json").decode("utf-8"))
            finally:
                if old_env is None:
                    os.environ.pop("PRISVEST_MAIL_DIR", None)
                else:
                    os.environ["PRISVEST_MAIL_DIR"] = old_env

    def test_restore_backup_zip_limits_locks_and_backup_dir(self):
        import io
        import threading
        import zipfile
        models_dir = Path(__file__).resolve().parents[2] / "models"
        if str(models_dir) not in sys.path:
            sys.path.insert(0, str(models_dir))
        import routes_books

        with tempfile.TemporaryDirectory() as td, tempfile.TemporaryDirectory() as bak_td:
            root = Path(td)
            (root / "models").mkdir(parents=True)
            (root / "记账" / "data").mkdir(parents=True)
            (root / "data.json").write_text('{"hero": {"net_worth": 50}}', encoding="utf-8")
            (root / "记账" / "data" / "2026-12.json").write_text('{"month": "2026-12", "transactions": []}', encoding="utf-8")

            # 1. Valid restore uses external backup_base_dir, lock, and leaves extra month untouched
            ok_buf = io.BytesIO()
            with zipfile.ZipFile(ok_buf, "w") as zok:
                zok.writestr("manifest.json", json.dumps({"app": "Prisvest"}))
                zok.writestr("data.json", '{"hero": {"net_worth": 123}}')
            res = routes_books.restore_sanitized_backup_zip(
                ok_buf.getvalue(), root, ledger_mod=None, backup_base_dir=bak_td, data_lock=threading.RLock()
            )
            self.assertTrue(res["ok"])
            self.assertTrue(Path(res["backup_dir"]).is_relative_to(Path(bak_td)))
            self.assertFalse((root / "backups").exists())
            self.assertTrue((root / "记账" / "data" / "2026-12.json").exists())

            # 2. >200 members must be rejected
            many_buf = io.BytesIO()
            with zipfile.ZipFile(many_buf, "w") as zmany:
                zmany.writestr("manifest.json", json.dumps({"app": "Prisvest"}))
                for i in range(205):
                    zmany.writestr(f"extra_{i}.txt", "x")
            with self.assertRaises(ValueError):
                routes_books.restore_sanitized_backup_zip(many_buf.getvalue(), root, backup_base_dir=bak_td)

            # 3. >20MB single entry must be rejected
            big_buf = io.BytesIO()
            with zipfile.ZipFile(big_buf, "w", compression=zipfile.ZIP_DEFLATED) as zbig:
                zbig.writestr("manifest.json", json.dumps({"app": "Prisvest"}))
                zbig.writestr("data.json", b" " * (20 * 1024 * 1024 + 100))
            with self.assertRaises(ValueError):
                routes_books.restore_sanitized_backup_zip(big_buf.getvalue(), root, backup_base_dir=bak_td)

            # 4. >50MB total uncompressed across 3 allowed entries (each <=20MB) must be rejected
            tot_buf = io.BytesIO()
            chunk = b'{"pad": "' + (b"a" * (18 * 1024 * 1024)) + b'"}'
            with zipfile.ZipFile(tot_buf, "w", compression=zipfile.ZIP_DEFLATED) as ztot:
                ztot.writestr("manifest.json", json.dumps({"app": "Prisvest"}))
                ztot.writestr("记账/data/2026-01.json", chunk)
                ztot.writestr("记账/data/2026-02.json", chunk)
                ztot.writestr("记账/data/2026-03.json", chunk)
            with self.assertRaises(ValueError):
                routes_books.restore_sanitized_backup_zip(tot_buf.getvalue(), root, backup_base_dir=bak_td)

    def test_undo_import_removes_batch_and_clears_bank_dup_of(self):
        import csv
        with tempfile.TemporaryDirectory() as td:
            d = Path(td)
            old_data, old_rules, old_base = ledger.DATA, ledger.RULES_PATH, ledger.BASE
            ledger.BASE, ledger.DATA, ledger.RULES_PATH = d, d / "data", d / "rules.json"
            ledger.DATA.mkdir()
            ledger._MONTH_CACHE.clear()
            ledger._RULES_CACHE = {"key": None, "value": None}
            ledger._TREND_CACHE = {"key": None, "value": None}
            rules = json.loads((old_base / "rules.example.json").read_text(encoding="utf-8"))
            ledger.RULES_PATH.write_text(json.dumps(rules, ensure_ascii=False), encoding="utf-8")
            try:
                plat = d / "alipay.csv"
                with open(plat, "w", encoding="utf-8-sig", newline="") as f:
                    w = csv.writer(f)
                    w.writerow(["交易时间", "交易分类", "交易对方", "商品说明", "收/支", "金额", "收/付款方式", "交易状态", "交易订单号", "备注"])
                    w.writerow(["2026-12-05 10:00:00", "餐饮美食", "瑞幸咖啡", "拿铁", "支出", "18.00", "招商银行信用卡(1234)", "交易成功", "ALI_UNDO_1", ""])
                bank = d / "bank.csv"
                with open(bank, "w", encoding="utf-8-sig", newline="") as f:
                    w = csv.writer(f)
                    w.writerow(["记账日期", "交易金额", "联机余额", "交易摘要", "对手信息", "币种", "卡号"])
                    w.writerow(["2026-12-05", "-18.00", "1000.00", "支付宝-瑞幸咖啡", "瑞幸", "人民币", "****1234"])

                r_plat = ledger.import_files([str(plat)])
                self.assertTrue(r_plat["batch_id"])
                r_bank = ledger.import_files([str(bank)])
                self.assertTrue(r_bank["batch_id"])
                self.assertEqual(r_bank["matched"], 1)
                self.assertEqual(ledger.get_last_import_batch()["batch_id"], r_bank["batch_id"])

                # 撤销平台批次：应移除平台流水并清除银行流水的 dup_of
                u1 = ledger.undo_import(r_plat["batch_id"])
                self.assertEqual(u1["removed"], 1)
                m = ledger.load_month("2026-12")
                self.assertEqual(len(m["transactions"]), 1)
                self.assertIsNone(m["transactions"][0]["dup_of"])

                # 撤销银行批次：空月份文件应被自动清理
                u2 = ledger.undo_import()
                self.assertEqual(u2["removed"], 1)
                self.assertIsNone(ledger.get_last_import_batch())
                self.assertEqual(ledger.all_months(), [])
            finally:
                ledger.BASE, ledger.DATA, ledger.RULES_PATH = old_base, old_data, old_rules
                ledger._MONTH_CACHE.clear()
                ledger._RULES_CACHE = {"key": None, "value": None}
                ledger._TREND_CACHE = {"key": None, "value": None}

    def test_merchant_contains_precedence_and_self_wallet_keywords_ui(self):
        import csv
        with tempfile.TemporaryDirectory() as td:
            d = Path(td)
            old_data, old_rules, old_base = ledger.DATA, ledger.RULES_PATH, ledger.BASE
            ledger.BASE, ledger.DATA, ledger.RULES_PATH = d, d / "data", d / "rules.json"
            ledger.DATA.mkdir()
            ledger._MONTH_CACHE.clear()
            ledger._RULES_CACHE = {"key": None, "value": None}
            ledger._TREND_CACHE = {"key": None, "value": None}
            rules = json.loads((old_base / "rules.example.json").read_text(encoding="utf-8"))
            ledger.RULES_PATH.write_text(json.dumps(rules, ensure_ascii=False), encoding="utf-8")
            try:
                fcsv = d / "ali.csv"
                with open(fcsv, "w", encoding="utf-8-sig", newline="") as f:
                    w = csv.writer(f)
                    w.writerow(["交易时间", "交易分类", "交易对方", "商品说明", "收/支", "金额", "收/付款方式", "交易状态", "交易订单号", "备注"])
                    w.writerow(["2026-12-01 09:00:00", "其他", "瑞幸咖啡朝阳店", "美式", "支出", "9.90", "余额", "交易成功", "C1", ""])
                    w.writerow(["2026-12-01 10:00:00", "其他", "瑞幸咖啡总部", "礼品卡", "支出", "100.00", "余额", "交易成功", "C2", ""])
                    w.writerow(["2026-12-01 11:00:00", "其他", "我的存钱罐", "自动存入", "支出", "500.00", "余额", "交易成功", "W1", ""])
                    w.writerow(["2026-12-01 12:00:00", "其他", "我的存钱罐", "利息收益", "收入", "1.20", "余额", "交易成功", "W2", ""])
                ledger.import_files([str(fcsv)])

                # 先保存精确规则，再保存包含规则并刷历史：精确规则必须优先生效
                ledger.save_merchant_rule("瑞幸咖啡总部", "购物", apply_existing=True, match="exact")
                r_con = ledger.save_merchant_rule("瑞幸咖啡", "餐饮", apply_existing=True, match="contains")
                self.assertEqual(r_con["updated_txns"], 1)
                txns = {t["merchant"]: t for t in ledger.load_month("2026-12")["transactions"]}
                self.assertEqual(txns["瑞幸咖啡朝阳店"]["cat"], "餐饮")
                self.assertEqual(txns["瑞幸咖啡总部"]["cat"], "购物")

                # 自定义自转钱包关键词刷历史：存款转内部划转，利息收益保留收入
                sw = ledger.save_self_wallet_keywords(["存钱罐"], apply_existing=True)
                self.assertEqual(sw["updated_txns"], 1)
                txns2 = {t["id"].split(":")[-1]: t for t in ledger.load_month("2026-12")["transactions"]}
                self.assertEqual(txns2["W1"]["type"], "transfer")
                self.assertEqual(txns2["W1"]["cat"], "内部划转")
                self.assertEqual(txns2["W2"]["type"], "income")
            finally:
                ledger.BASE, ledger.DATA, ledger.RULES_PATH = old_base, old_data, old_rules
                ledger._MONTH_CACHE.clear()
                ledger._RULES_CACHE = {"key": None, "value": None}
                ledger._TREND_CACHE = {"key": None, "value": None}

    def test_restore_backup_restores_mail_shells_only_when_empty(self):
        import io
        import zipfile
        models_dir = Path(__file__).resolve().parents[2] / "models"
        if str(models_dir) not in sys.path:
            sys.path.insert(0, str(models_dir))
        import routes_books

        with tempfile.TemporaryDirectory() as td, tempfile.TemporaryDirectory() as mail_td, tempfile.TemporaryDirectory() as bak_td:
            root = Path(td)
            (root / "models").mkdir(parents=True)
            (root / "记账" / "data").mkdir(parents=True)
            (root / "data.json").write_text('{"hero": {"net_worth": 1}}', encoding="utf-8")
            mail_cfg = Path(mail_td) / "config.json"

            buf = io.BytesIO()
            with zipfile.ZipFile(buf, "w") as zf:
                zf.writestr("manifest.json", json.dumps({"app": "Prisvest"}))
                zf.writestr("data.json", '{"hero": {"net_worth": 2}}')
                zf.writestr("记账/mail_sync_config.sanitized.json", json.dumps({
                    "version": 2,
                    "accounts": [{"id": "acc1", "provider": "qq", "email": "newpc@qq.com", "lookback_days": 35}],
                }))
            zbytes = buf.getvalue()

            # 1. 新机无配置 -> 还原账号壳（secret_dpapi 为空）
            r1 = routes_books.restore_sanitized_backup_zip(zbytes, root, backup_base_dir=bak_td, mail_cfg_path=mail_cfg)
            self.assertEqual(r1["mail_shells_restored"], 1)
            saved1 = json.loads(mail_cfg.read_text(encoding="utf-8"))
            self.assertEqual(saved1["accounts"][0]["email"], "newpc@qq.com")
            self.assertEqual(saved1["accounts"][0]["secret_dpapi"], "")

            # 2. 本机已有账号 -> 绝不覆盖
            saved1["accounts"][0]["secret_dpapi"] = "LOCAL_KEEP"
            mail_cfg.write_text(json.dumps(saved1), encoding="utf-8")
            r2 = routes_books.restore_sanitized_backup_zip(zbytes, root, backup_base_dir=bak_td, mail_cfg_path=mail_cfg)
            self.assertEqual(r2["mail_shells_restored"], 0)
            self.assertEqual(json.loads(mail_cfg.read_text(encoding="utf-8"))["accounts"][0]["secret_dpapi"], "LOCAL_KEEP")

    def test_import_upload_base64_and_password_retry(self):
        import base64
        import csv
        import io
        from pypdf import PdfWriter
        from pypdf.generic import DecodedStreamObject, DictionaryObject, NameObject
        models_dir = Path(__file__).resolve().parents[2] / "models"
        if str(models_dir) not in sys.path:
            sys.path.insert(0, str(models_dir))
        import routes_books

        with tempfile.TemporaryDirectory() as td:
            d = Path(td)
            old_data, old_rules, old_base = ledger.DATA, ledger.RULES_PATH, ledger.BASE
            ledger.BASE, ledger.DATA, ledger.RULES_PATH = d, d / "data", d / "rules.json"
            ledger.DATA.mkdir()
            ledger._MONTH_CACHE.clear()
            ledger._RULES_CACHE = {"key": None, "value": None}
            ledger._TREND_CACHE = {"key": None, "value": None}
            rules = json.loads((old_base / "rules.example.json").read_text(encoding="utf-8"))
            ledger.RULES_PATH.write_text(json.dumps(rules, ensure_ascii=False), encoding="utf-8")
            try:
                csv_buf = io.StringIO()
                w = csv.writer(csv_buf)
                w.writerow(["交易时间", "交易分类", "交易对方", "商品说明", "收/支", "金额", "收/付款方式", "交易状态", "交易订单号", "备注"])
                w.writerow(["2026-12-03 12:00:00", "餐饮美食", "便利店", "饭团", "支出", "12.00", "余额", "交易成功", "DR1", ""])
                csv_b64 = base64.b64encode(csv_buf.getvalue().encode("utf-8-sig")).decode("ascii")

                w_pdf = PdfWriter()
                page = w_pdf.add_blank_page(width=612, height=792)
                font = DictionaryObject({
                    NameObject("/Type"): NameObject("/Font"),
                    NameObject("/Subtype"): NameObject("/Type1"),
                    NameObject("/BaseFont"): NameObject("/Helvetica"),
                })
                page[NameObject("/Resources")] = DictionaryObject({
                    NameObject("/Font"): DictionaryObject({NameObject("/F1"): w_pdf._add_object(font)})
                })
                st = DecodedStreamObject()
                st.set_data(b"BT /F1 12 Tf 72 720 Td (2026-12-04 CNY -30.00 900.00 PAY TEA) Tj ET")
                page[NameObject("/Contents")] = w_pdf._add_object(st)
                w_pdf.encrypt("246810")
                pdf_buf = io.BytesIO()
                w_pdf.write(pdf_buf)
                pdf_b64 = base64.b64encode(pdf_buf.getvalue()).decode("ascii")

                r1 = routes_books.handle_import_upload(
                    {"files": [{"name": "a.csv", "data_b64": csv_b64}, {"name": "b.pdf", "data_b64": pdf_b64}]},
                    ledger, lambda: None,
                )
                self.assertTrue(r1["ok"])
                self.assertEqual(r1["added"], 1)
                self.assertTrue(r1.get("upload_token"))
                self.assertEqual(len(r1["need_password_files"]), 1)

                npf = r1["need_password_files"][0]
                r2 = routes_books.handle_import_upload(
                    {"upload_token": r1["upload_token"], "paths": [npf["path"]], "passwords": {npf["path"]: "246810"}},
                    ledger, lambda: None,
                )
                self.assertTrue(r2["ok"])
                self.assertEqual(r2["added"], 1)
                self.assertEqual(r2["need_password_files"], [])
                self.assertNotIn(r1["upload_token"], routes_books._UPLOAD_STAGES)

                # Ensure Windows 8.3 / non-canonical password map keys still match resolved paths
                p_real = (d / "enc.pdf").resolve()
                p_unnorm = str(d / "." / "enc.pdf")
                self.assertEqual(ledger._lookup_password(str(p_real), {p_unnorm: "pw123"}), "pw123")
                tok_chk, dir_chk = routes_books._create_upload_stage()
                try:
                    self.assertEqual(dir_chk, dir_chk.resolve())
                finally:
                    routes_books._evict_upload_stage(tok_chk)
            finally:
                ledger.BASE, ledger.DATA, ledger.RULES_PATH = old_base, old_data, old_rules
                ledger._MONTH_CACHE.clear()
                ledger._RULES_CACHE = {"key": None, "value": None}
                ledger._TREND_CACHE = {"key": None, "value": None}


    def test_spend_category_add_delete_and_dynamic_budget(self):
        with tempfile.TemporaryDirectory() as td:
            d = Path(td)
            old_data, old_rules, old_base = ledger.DATA, ledger.RULES_PATH, ledger.BASE
            ledger.BASE, ledger.DATA, ledger.RULES_PATH = d, d / "data", d / "rules.json"
            ledger.DATA.mkdir()
            ledger._MONTH_CACHE.clear()
            ledger._RULES_CACHE = {"key": None, "value": None}
            ledger._TREND_CACHE = {"key": None, "value": None}
            rules = json.loads((old_base / "rules.example.json").read_text(encoding="utf-8"))
            ledger.RULES_PATH.write_text(json.dumps(rules, ensure_ascii=False), encoding="utf-8")
            try:
                added = ledger.add_spend_category("宠物", "猫粮,动物医院")
                self.assertTrue(added["ok"])
                sp = added["spend_categories"]
                self.assertIn("宠物", sp)
                self.assertLess(sp.index("宠物"), sp.index("其他"))

                with self.assertRaisesRegex(ValueError, "已存在"):
                    ledger.add_spend_category("宠物")

                # Auto-categorization and manual txn / budget accept new category
                m = ledger.add_manual_txn("2026-12-10", "expense", "宠物", 120.0, "猫粮旗舰店")
                self.assertTrue(m["ok"])
                s = ledger.summary("2026-12")
                self.assertIn("宠物", s["spend_categories_allowed"])
                b_out = ledger.save_budgets({"宠物": 500})
                self.assertEqual(b_out["budgets"]["宠物"], 500.0)
                self.assertEqual(ledger.load_rules().get("monthly_budgets", {}).get("宠物"), 500.0)

                # Cannot delete fallback "其他"
                with self.assertRaisesRegex(ValueError, "不可删除"):
                    ledger.delete_spend_category("其他")

                # Delete clears budget & category but preserves historical txn
                d_out = ledger.delete_spend_category("宠物")
                self.assertTrue(d_out["ok"])
                self.assertNotIn("宠物", d_out["spend_categories"])
                self.assertNotIn("宠物", ledger.load_rules().get("monthly_budgets", {}))
                self.assertNotIn("宠物", ledger.load_rules().get("budgets", {}))
                self.assertEqual(len(ledger.load_month("2026-12")["transactions"]), 1)
            finally:
                ledger.BASE, ledger.DATA, ledger.RULES_PATH = old_base, old_data, old_rules
                ledger._MONTH_CACHE.clear()
                ledger._RULES_CACHE = {"key": None, "value": None}
                ledger._TREND_CACHE = {"key": None, "value": None}


    def test_mixed_platform_zip_reports_all_platforms_and_matches_bank(self):
        import csv
        import io
        import zipfile
        with tempfile.TemporaryDirectory() as td:
            d = Path(td)
            old_data, old_rules, old_base = ledger.DATA, ledger.RULES_PATH, ledger.BASE
            ledger.BASE, ledger.DATA, ledger.RULES_PATH = d, d / "data", d / "rules.json"
            ledger.DATA.mkdir()
            ledger._MONTH_CACHE.clear()
            ledger._RULES_CACHE = {"key": None, "value": None}
            ledger._TREND_CACHE = {"key": None, "value": None}
            rules = json.loads((old_base / "rules.example.json").read_text(encoding="utf-8"))
            ledger.RULES_PATH.write_text(json.dumps(rules, ensure_ascii=False), encoding="utf-8")
            try:
                ali_buf = io.StringIO()
                aw = csv.writer(ali_buf)
                aw.writerow(["交易时间", "交易分类", "交易对方", "商品说明", "收/支", "金额", "收/付款方式", "交易状态", "交易订单号", "备注"])
                aw.writerow(["2026-12-05 10:00:00", "餐饮美食", "瑞幸咖啡", "拿铁", "支出", "18.00", "招商银行信用卡(1234)", "交易成功", "MIX_ALI_1", ""])

                wx_buf = io.StringIO()
                ww = csv.writer(wx_buf)
                ww.writerow(["交易时间", "交易类型", "交易对方", "商品", "收/支", "金额(元)", "支付方式", "当前状态", "交易单号", "商户单号", "备注"])
                ww.writerow(["2026-12-06 12:00:00", "商户消费", "肯德基", "汉堡", "支出", "¥28.00", "零钱", "支付成功", "MIX_WX_1", "M1", ""])

                bk_buf = io.StringIO()
                bw = csv.writer(bk_buf)
                bw.writerow(["记账日期", "交易金额", "联机余额", "交易摘要", "对手信息", "币种", "卡号"])
                bw.writerow(["2026-12-05", "-18.00", "1000.00", "支付宝-瑞幸咖啡", "瑞幸", "人民币", "****1234"])

                zpath = d / "mixed.zip"
                with zipfile.ZipFile(zpath, "w") as zf:
                    zf.writestr("alipay.csv", ali_buf.getvalue().encode("utf-8-sig"))
                    zf.writestr("wechat.csv", wx_buf.getvalue().encode("utf-8-sig"))
                    zf.writestr("bank.csv", bk_buf.getvalue().encode("utf-8-sig"))

                rep = ledger.import_files([str(zpath)])
                self.assertTrue(rep["ok"])
                self.assertEqual(rep["files"][0]["platform"], "支付宝 / 微信支付 / 银行卡")
                self.assertEqual(rep["added"], 3)
                self.assertEqual(rep["matched"], 1)
                txns = ledger.load_month("2026-12")["transactions"]
                ali_txn = next(t for t in txns if t["platform"] == "支付宝")
                bk_txn = next(t for t in txns if ledger.is_bank_platform(t["platform"]))
                self.assertEqual(bk_txn["dup_of"], ali_txn["id"])
            finally:
                ledger.BASE, ledger.DATA, ledger.RULES_PATH = old_base, old_data, old_rules
                ledger._MONTH_CACHE.clear()
                ledger._RULES_CACHE = {"key": None, "value": None}
                ledger._TREND_CACHE = {"key": None, "value": None}


    def test_nested_zip_import_and_depth_limit(self):
        import csv
        import io
        import zipfile
        with tempfile.TemporaryDirectory() as td:
            d = Path(td)
            old_data, old_rules, old_base = ledger.DATA, ledger.RULES_PATH, ledger.BASE
            ledger.BASE, ledger.DATA, ledger.RULES_PATH = d, d / "data", d / "rules.json"
            ledger.DATA.mkdir()
            ledger._MONTH_CACHE.clear()
            ledger._RULES_CACHE = {"key": None, "value": None}
            ledger._TREND_CACHE = {"key": None, "value": None}
            rules = json.loads((old_base / "rules.example.json").read_text(encoding="utf-8"))
            ledger.RULES_PATH.write_text(json.dumps(rules, ensure_ascii=False), encoding="utf-8")
            try:
                ali_buf = io.StringIO()
                aw = csv.writer(ali_buf)
                aw.writerow(["交易时间", "交易分类", "交易对方", "商品说明", "收/支", "金额", "收/付款方式", "交易状态", "交易订单号", "备注"])
                aw.writerow(["2026-12-05 10:00:00", "餐饮美食", "瑞幸咖啡", "拿铁", "支出", "18.00", "招商银行信用卡(1234)", "交易成功", "NEST_ALI_1", ""])

                bk_buf = io.StringIO()
                bw = csv.writer(bk_buf)
                bw.writerow(["记账日期", "交易金额", "联机余额", "交易摘要", "对手信息", "币种", "卡号"])
                bw.writerow(["2026-12-05", "-18.00", "1000.00", "支付宝-瑞幸咖啡", "瑞幸", "人民币", "****1234"])

                # Build depth-3 zip (skipped safely) inside depth-2 zip (supported) inside outer zip
                z3 = io.BytesIO()
                with zipfile.ZipFile(z3, "w") as zf:
                    zf.writestr("deep.csv", bk_buf.getvalue().encode("utf-8-sig"))
                z2 = io.BytesIO()
                with zipfile.ZipFile(z2, "w") as zf:
                    zf.writestr("nested_bank.csv", bk_buf.getvalue().encode("utf-8-sig"))
                    zf.writestr("too_deep.zip", z3.getvalue())
                z1 = io.BytesIO()
                with zipfile.ZipFile(z1, "w") as zf:
                    zf.writestr("level1.zip", z2.getvalue())

                outer = d / "outer.zip"
                with zipfile.ZipFile(outer, "w") as zf:
                    zf.writestr("alipay.csv", ali_buf.getvalue().encode("utf-8-sig"))
                    zf.writestr("inner.zip", z1.getvalue())

                rep = ledger.import_files([str(outer)])
                self.assertTrue(rep["ok"])
                self.assertEqual(rep["files"][0]["platform"], "支付宝 / 银行卡")
                self.assertEqual(rep["added"], 2)
                self.assertEqual(rep["matched"], 1)
                self.assertEqual(rep["files"][0]["skipped_zip_entries"], 1)
            finally:
                ledger.BASE, ledger.DATA, ledger.RULES_PATH = old_base, old_data, old_rules
                ledger._MONTH_CACHE.clear()
                ledger._RULES_CACHE = {"key": None, "value": None}
                ledger._TREND_CACHE = {"key": None, "value": None}

    def test_v1_mail_sanitize_and_sender_passwords_preserve(self):
        import io
        import zipfile
        models_dir = Path(__file__).resolve().parents[2] / "models"
        if str(models_dir) not in sys.path:
            sys.path.insert(0, str(models_dir))
        import routes_books

        sanitized = routes_books._sanitize_mail_config({
            "version": 1,
            "email": "a@qq.com",
            "secret_dpapi": "TOP_SECRET",
            "auth_code": "PLAIN",
            "password": "PWD",
            "sender_passwords": {"b@cmb.com": {"secret_dpapi": "PW"}},
        })
        for k in ("secret_dpapi", "auth_code", "password", "sender_passwords"):
            self.assertNotIn(k, sanitized)

        with tempfile.TemporaryDirectory() as td, tempfile.TemporaryDirectory() as mail_td, tempfile.TemporaryDirectory() as bak_td:
            root = Path(td)
            (root / "models").mkdir(parents=True)
            (root / "记账" / "data").mkdir(parents=True)
            (root / "data.json").write_text('{"hero": {"net_worth": 1}}', encoding="utf-8")
            mail_cfg = Path(mail_td) / "config.json"
            mail_cfg.write_text(json.dumps({
                "version": 2,
                "accounts": [],
                "sender_passwords": {"bill@cmb.com": {"secret_dpapi": "KEEP_ME"}},
            }), encoding="utf-8")

            buf = io.BytesIO()
            with zipfile.ZipFile(buf, "w") as zf:
                zf.writestr("manifest.json", json.dumps({"app": "Prisvest"}))
                zf.writestr("data.json", '{"hero": {"net_worth": 2}}')
                zf.writestr("记账/mail_sync_config.sanitized.json", json.dumps({
                    "version": 2,
                    "accounts": [{"id": "acc1", "provider": "qq", "email": "newpc@qq.com", "lookback_days": 35}],
                }))
            zbytes = buf.getvalue()

            r1 = routes_books.restore_sanitized_backup_zip(zbytes, root, backup_base_dir=bak_td, mail_cfg_path=mail_cfg)
            self.assertEqual(r1["mail_shells_restored"], 1)
            saved1 = json.loads(mail_cfg.read_text(encoding="utf-8"))
            self.assertEqual(saved1["sender_passwords"]["bill@cmb.com"]["secret_dpapi"], "KEEP_ME")

            # Corrupted local mail config must NOT be overwritten
            mail_cfg.write_text("{bad json", encoding="utf-8")
            r2 = routes_books.restore_sanitized_backup_zip(zbytes, root, backup_base_dir=bak_td, mail_cfg_path=mail_cfg)
            self.assertEqual(r2["mail_shells_restored"], 0)
            self.assertEqual(mail_cfg.read_text(encoding="utf-8"), "{bad json")

    def test_core_spend_alert_zero(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            base = root / "记账"
            data_dir = base / "data"
            models_dir = root / "models"
            data_dir.mkdir(parents=True)
            models_dir.mkdir(parents=True)
            (models_dir / "config.json").write_text(json.dumps({"params": {"core_spend_alert_monthly": 0}}), encoding="utf-8")
            rules = json.loads((ledger.BASE / "rules.example.json").read_text(encoding="utf-8"))
            old_base, old_data, old_rules = ledger.BASE, ledger.DATA, ledger.RULES_PATH
            ledger.BASE, ledger.DATA, ledger.RULES_PATH = base, data_dir, base / "rules.json"
            ledger.RULES_PATH.write_text(json.dumps(rules, ensure_ascii=False), encoding="utf-8")
            ledger._MONTH_CACHE.clear()
            ledger._RULES_CACHE = {"key": None, "value": None}
            ledger._TREND_CACHE = {"key": None, "value": None}
            try:
                for m in ("2026-10", "2026-11", "2026-12"):
                    ledger.add_manual_txn(f"{m}-10", "expense", "住房", 6500.0, "房租")
                rc = ledger.rolling_cashflow(months=12)
                self.assertEqual(rc["months"], 3)
                self.assertGreater(rc["core_expense_month_avg"], 5000.0)
                self.assertFalse(rc["core_spend_alert"])
            finally:
                ledger.BASE, ledger.DATA, ledger.RULES_PATH = old_base, old_data, old_rules
                ledger._MONTH_CACHE.clear()
                ledger._RULES_CACHE = {"key": None, "value": None}
                ledger._TREND_CACHE = {"key": None, "value": None}

    def test_backup_restore_rollback_and_stale_month_cleanup(self):
        import io
        import zipfile
        from unittest import mock
        models_dir = Path(__file__).resolve().parents[2] / "models"
        if str(models_dir) not in sys.path:
            sys.path.insert(0, str(models_dir))
        import routes_books

        with tempfile.TemporaryDirectory() as td, tempfile.TemporaryDirectory() as bak_td:
            root = Path(td)
            (root / "models").mkdir(parents=True)
            (root / "记账" / "data").mkdir(parents=True)
            (root / "data.json").write_text('{"hero": {"net_worth": 1}}', encoding="utf-8")
            (root / "记账" / "data" / "2026-12.json").write_text('{"month": "2026-12", "imports": [], "transactions": []}', encoding="utf-8")
            (root / "记账" / "data" / "2026-10.json").write_text('{"month": "2026-10", "imports": [], "transactions": []}', encoding="utf-8")

            buf = io.BytesIO()
            with zipfile.ZipFile(buf, "w") as zf:
                zf.writestr("manifest.json", json.dumps({"app": "Prisvest"}))
                zf.writestr("data.json", '{"hero": {"net_worth": 2}}')
                zf.writestr("记账/data/2026-12.json", '{"month": "2026-12", "imports": [], "transactions": [{"id": "x"}]}')
            zbytes = buf.getvalue()

            # Simulate PermissionError on 2nd write -> must rollback 1st write & keep 2026-10
            orig_write = routes_books._atomic_write_json_file
            calls = {"n": 0}
            def _fail_second(p, obj):
                calls["n"] += 1
                if calls["n"] == 2:
                    raise PermissionError("locked by OneDrive")
                return orig_write(p, obj)
            with mock.patch.object(routes_books, "_atomic_write_json_file", side_effect=_fail_second):
                with self.assertRaises(PermissionError):
                    routes_books.restore_sanitized_backup_zip(zbytes, root, backup_base_dir=bak_td)
            self.assertEqual(json.loads((root / "data.json").read_text(encoding="utf-8"))["hero"]["net_worth"], 1)
            self.assertTrue((root / "记账" / "data" / "2026-10.json").exists())

            # Successful restore prunes stale 2026-10.json
            routes_books.restore_sanitized_backup_zip(zbytes, root, backup_base_dir=bak_td)
            self.assertEqual(json.loads((root / "data.json").read_text(encoding="utf-8"))["hero"]["net_worth"], 2)
            self.assertFalse((root / "记账" / "data" / "2026-10.json").exists())

    def test_cross_month_partial_refund_and_no_negative_dashboard_cats(self):
        with tempfile.TemporaryDirectory() as td:
            old_data, old_rules = ledger.DATA, ledger.RULES_PATH
            ledger.DATA = Path(td) / "data"
            ledger.RULES_PATH = Path(td) / "rules.json"
            ledger.DATA.mkdir()
            ledger._MONTH_CACHE.clear()
            ledger._RULES_CACHE = {"key": None, "value": None}
            ledger._TREND_CACHE = {"key": None, "value": None}
            ledger.RULES_PATH.write_text(json.dumps({
                "spend_categories": ["购物", "餐饮", "其他"],
                "income_categories": ["工资", "差旅报销", "代付回款", "其他收入"],
                "keywords": {}, "merchant_overrides": {},
            }, ensure_ascii=False), encoding="utf-8")
            try:
                (ledger.DATA / "2026-03.json").write_text(json.dumps({
                    "month": "2026-03", "imports": [], "transactions": [
                        {"id": "e1", "date": "2026-03-30", "time": "2026-03-30 12:00:00", "platform": "支付宝",
                         "type": "expense", "amount": 2000.0, "cat": "购物", "merchant": "某旗舰店", "dup_of": None},
                    ],
                }, ensure_ascii=False), encoding="utf-8")
                (ledger.DATA / "2026-04.json").write_text(json.dumps({
                    "month": "2026-04", "imports": [], "transactions": [
                        {"id": "r1", "date": "2026-04-02", "time": "2026-04-02 10:00:00", "platform": "支付宝",
                         "type": "refund", "amount": 600.0, "cat": "购物", "merchant": "某旗舰店", "dup_of": None},
                        {"id": "r2", "date": "2026-04-03", "time": "2026-04-03 10:00:00", "platform": "支付宝",
                         "type": "refund", "amount": 100.0, "cat": "餐饮", "merchant": "餐馆", "dup_of": None},
                    ],
                }, ensure_ascii=False), encoding="utf-8")
                rc = ledger.rolling_cashflow(months=12)
                self.assertAlmostEqual(rc["core_expense_total"], 0.0, places=2)
                self.assertAlmostEqual(rc["non_core_expense_total"], 1400.0, places=2)
                dc = ledger.dashboard_cashflow(months=12)
                for row in dc.get("expenses") or []:
                    self.assertGreater(row["value"], 0.0)
            finally:
                ledger.DATA, ledger.RULES_PATH = old_data, old_rules
                ledger._MONTH_CACHE.clear()
                ledger._RULES_CACHE = {"key": None, "value": None}
                ledger._TREND_CACHE = {"key": None, "value": None}

    def test_undo_import_cross_month_rollback_and_same_day_pair_match(self):
        from unittest import mock

        # 1) Same-day same-amount same-card equal-count 1-to-1 pair matching
        c1 = {"id": "wx:1", "date": "2026-11-05", "time": "2026-11-05 09:00:00", "platform": "微信支付",
              "type": "expense", "amount": 50.0, "pay": "招商银行储蓄卡(6688)"}
        c2 = {"id": "wx:2", "date": "2026-11-05", "time": "2026-11-05 18:00:00", "platform": "微信支付",
              "type": "expense", "amount": 50.0, "pay": "招商银行储蓄卡(6688)"}
        b1 = {"id": "b1", "date": "2026-11-05", "time": "2026-11-05 09:05:00", "type": "expense", "amount": 50.0,
              "raw_cat": "快捷支付", "merchant": "财付通-某店", "desc": "快捷支付", "pay": "招商银行储蓄卡(6688)"}
        b2 = {"id": "b2", "date": "2026-11-05", "time": "2026-11-05 18:05:00", "type": "expense", "amount": 50.0,
              "raw_cat": "快捷支付", "merchant": "财付通-某店", "desc": "快捷支付", "pay": "招商银行储蓄卡(6688)"}
        bm = ledger._match_bank_batch([b1, b2], [c1, c2], set())
        self.assertEqual(len(bm), 2)
        self.assertEqual(bm["b1"]["id"], "wx:1")
        self.assertEqual(bm["b2"]["id"], "wx:2")
        # Unequal count (1 bank vs 2 platform) must stay unmatched
        self.assertEqual(ledger._match_bank_batch([b1], [c1, c2], set()), {})

        # 2) Cross-month undo rollback & delete_spend_category rule cleanup
        with tempfile.TemporaryDirectory() as td:
            old_data, old_rules = ledger.DATA, ledger.RULES_PATH
            ledger.DATA = Path(td) / "data"
            ledger.RULES_PATH = Path(td) / "rules.json"
            ledger.DATA.mkdir()
            ledger._MONTH_CACHE.clear()
            ledger._RULES_CACHE = {"key": None, "value": None}
            ledger._TREND_CACHE = {"key": None, "value": None}
            ledger.RULES_PATH.write_text(json.dumps({
                "spend_categories": ["宠物", "餐饮", "其他"],
                "income_categories": ["工资", "差旅报销", "代付回款", "其他收入"],
                "keywords": {"宠物": ["猫粮"]},
                "merchant_overrides": {"好宠店": "宠物", "餐馆": "餐饮"},
                "merchant_contains": {"猫": "宠物"},
                "person_rules": {"小明": "宠物"},
            }, ensure_ascii=False), encoding="utf-8")
            try:
                ledger.delete_spend_category("宠物")
                r_after = ledger.load_rules()
                self.assertNotIn("好宠店", r_after.get("merchant_overrides", {}))
                self.assertIn("餐馆", r_after.get("merchant_overrides", {}))
                self.assertNotIn("猫", r_after.get("merchant_contains", {}))
                self.assertNotIn("小明", r_after.get("person_rules", {}))

                (ledger.DATA / "2026-08.json").write_text(json.dumps({
                    "month": "2026-08", "imports": [{"batch_id": "B1", "at": "2026-08-31", "added": 1, "files": ["a.csv"]}],
                    "transactions": [{"id": "wx:old", "date": "2026-08-31", "time": "2026-08-31 23:00:00",
                                      "platform": "微信支付", "type": "expense", "amount": 99.0, "batch_id": "B1", "dup_of": None}],
                }, ensure_ascii=False), encoding="utf-8")
                (ledger.DATA / "2026-09.json").write_text(json.dumps({
                    "month": "2026-09", "imports": [],
                    "transactions": [{"id": "bk:new", "date": "2026-09-01", "time": "2026-09-01 08:00:00",
                                      "platform": "银行卡", "type": "expense", "amount": 99.0, "dup_of": "wx:old"}],
                }, ensure_ascii=False), encoding="utf-8")

                with mock.patch.object(ledger, "_unlink_with_retry", side_effect=PermissionError("locked")):
                    with self.assertRaises(PermissionError):
                        ledger.undo_import("B1")
                # Rollback restored 2026-09 dup_of & kept 2026-08 intact
                self.assertTrue((ledger.DATA / "2026-08.json").exists())
                self.assertEqual(ledger.load_month("2026-09")["transactions"][0]["dup_of"], "wx:old")

                # Retry succeeds cleanly with no orphan dup_of
                res = ledger.undo_import("B1")
                self.assertTrue(res["ok"])
                self.assertFalse((ledger.DATA / "2026-08.json").exists())
                self.assertIsNone(ledger.load_month("2026-09")["transactions"][0]["dup_of"])
            finally:
                ledger.DATA, ledger.RULES_PATH = old_data, old_rules
                ledger._MONTH_CACHE.clear()
                ledger._RULES_CACHE = {"key": None, "value": None}
                ledger._TREND_CACHE = {"key": None, "value": None}

    def test_conflict_files_ignored_invalid_month_rejected_and_delete_cleanup(self):
        ex_rules = json.loads((Path(__file__).resolve().parent.parent / "rules.example.json").read_text(encoding="utf-8"))
        self.assertEqual(ex_rules.get("bank_transfer_small_max"), 0)

        with self.assertRaises(ValueError):
            ledger._validate_month("2026-00")
        with self.assertRaises(ValueError):
            ledger._validate_month("2026-13")

        with tempfile.TemporaryDirectory() as td:
            old_data, old_rules = ledger.DATA, ledger.RULES_PATH
            ledger.DATA = Path(td) / "data"
            ledger.RULES_PATH = Path(td) / "rules.json"
            ledger.DATA.mkdir()
            ledger._MONTH_CACHE.clear()
            ledger._RULES_CACHE = {"key": None, "value": None}
            ledger._TREND_CACHE = {"key": None, "value": None}
            ledger.RULES_PATH.write_text(json.dumps({
                "spend_categories": ["医疗", "餐饮", "其他"],
                "income_categories": ["工资", "其他收入"],
                "keywords": {"医疗": ["医院"]},
                "alipay_category_map": {"医疗健康": "医疗"},
                "bank_transfer_rent_cat": "医疗",
                "bank_transfer_other_cat": "医疗",
            }, ensure_ascii=False), encoding="utf-8")
            try:
                (ledger.DATA / "2026-01-DESKTOP-ABC.json").write_text("{}", encoding="utf-8")
                (ledger.DATA / "2026-13.json").write_text("{}", encoding="utf-8")
                (ledger.DATA / "2026-01.json").write_text(json.dumps({"month": "2026-01", "imports": [], "transactions": []}, ensure_ascii=False), encoding="utf-8")
                self.assertEqual(ledger.all_months(), ["2026-01"])

                ledger.delete_spend_category("医疗")
                r = ledger.load_rules()
                self.assertIsNone(r["alipay_category_map"]["医疗健康"])
                self.assertEqual(r["bank_transfer_rent_cat"], "其他")
                self.assertEqual(r["bank_transfer_other_cat"], "其他")

                add = ledger.add_manual_txn("2026-02-10", "expense", "餐饮", 25.0, "快餐")
                self.assertIn("2026-02", ledger.all_months())
                ledger.delete_manual_txn("2026-02", add["id"])
                self.assertNotIn("2026-02", ledger.all_months())
            finally:
                ledger.DATA, ledger.RULES_PATH = old_data, old_rules
                ledger._MONTH_CACHE.clear()
                ledger._RULES_CACHE = {"key": None, "value": None}
                ledger._TREND_CACHE = {"key": None, "value": None}

    def test_multi_currency_manual_txn_summary_and_dedup_isolation(self):
        import csv
        with tempfile.TemporaryDirectory() as td:
            d = Path(td)
            old_data, old_rules, old_base = ledger.DATA, ledger.RULES_PATH, ledger.BASE
            ledger.BASE = d / "记账"
            ledger.BASE.mkdir()
            ledger.DATA = ledger.BASE / "data"
            ledger.RULES_PATH = ledger.BASE / "rules.json"
            ledger.DATA.mkdir()
            (d / "models").mkdir()
            cfg_p = d / "models" / "config.json"
            cfg_p.write_text(json.dumps({
                "preferences": {"currency": "CNY"},
                "fx": {"rates_to_cny": {"USD": 7.0, "HKD": 0.9}},
            }), encoding="utf-8")
            ledger._MONTH_CACHE.clear()
            ledger._RULES_CACHE = {"key": None, "value": None}
            ledger._TREND_CACHE = {"key": None, "value": None}
            ledger._FX_CFG_CACHE = {"key": None, "value": None}
            rules = json.loads((old_base / "rules.example.json").read_text(encoding="utf-8"))
            ledger.RULES_PATH.write_text(json.dumps(rules, ensure_ascii=False), encoding="utf-8")
            try:
                # 1) Manual USD txn stored natively and converted in summary/_public
                res = ledger.add_manual_txn("2026-12-10", "expense", "餐饮", 10.0, "NYC Lunch", currency="USD")
                raw_t = ledger.load_month("2026-12")["transactions"][0]
                self.assertEqual(raw_t.get("currency"), "USD")
                self.assertAlmostEqual(raw_t["amount"], 10.0, places=2)
                s_cny = ledger.summary("2026-12")
                self.assertEqual(s_cny["currency"], "CNY")
                self.assertAlmostEqual(s_cny["totals"]["expense"], 70.0, places=2)
                pub_t = next(x for x in s_cny["transactions"] if x["id"] == res["id"])
                self.assertEqual(pub_t["currency"], "USD")
                self.assertAlmostEqual(pub_t["base_amount"], 70.0, places=2)

                # 2) Switch base currency to USD -> 10 USD stays 10.00
                cfg_p.write_text(json.dumps({
                    "preferences": {"currency": "USD"},
                    "fx": {"rates_to_cny": {"USD": 7.0, "HKD": 0.9}},
                }), encoding="utf-8")
                ledger._FX_CFG_CACHE = {"key": None, "value": None}
                s_usd = ledger.summary("2026-12")
                self.assertEqual(s_usd["currency"], "USD")
                self.assertAlmostEqual(s_usd["totals"]["expense"], 10.0, places=2)

                # 3) Cross-currency bank dedup isolation: ¥100 platform row vs $100 bank row must NOT match
                ali_p = d / "ali.csv"
                with open(ali_p, "w", encoding="utf-8-sig", newline="") as f:
                    w = csv.writer(f)
                    w.writerow(["交易时间", "交易分类", "交易对方", "商品说明", "收/支", "金额", "收/付款方式", "交易状态", "交易订单号", "备注"])
                    w.writerow(["2026-12-15 12:00:00", "餐饮美食", "某商店", "午餐", "支出", "100.00", "招商银行储蓄卡(0001)", "交易成功", "A99", ""])
                bk_p = d / "bk.csv"
                with open(bk_p, "w", encoding="utf-8-sig", newline="") as f:
                    w = csv.writer(f)
                    w.writerow(["交易日期", "币种", "交易金额", "摘要", "对方户名"])
                    w.writerow(["2026-12-15", "USD", "-100.00", "消费", "US Shop"])
                rep = ledger.import_files([str(ali_p), str(bk_p)])
                self.assertEqual(rep["matched"], 0)
            finally:
                ledger.BASE, ledger.DATA, ledger.RULES_PATH = old_base, old_data, old_rules
                ledger._MONTH_CACHE.clear()
                ledger._RULES_CACHE = {"key": None, "value": None}
                ledger._TREND_CACHE = {"key": None, "value": None}
                ledger._FX_CFG_CACHE = {"key": None, "value": None}

    def test_english_merchant_and_salary_keywords(self):
        rules = json.loads((Path(__file__).resolve().parent.parent / "rules.example.json").read_text(encoding="utf-8"))
        cases = [
            ("expense", "STARBUCKS #123", "", "餐饮"),
            ("expense", "UBER EATS", "", "餐饮"),
            ("expense", "UBER TRIP", "", "交通"),
            ("expense", "AMAZON MARKETPLACE", "", "购物"),
            ("expense", "COSTCO WHOLESALE", "", "日用"),
            ("expense", "NETFLIX.COM", "", "娱乐"),
            ("expense", "OPENAI CHATGPT", "", "订阅服务"),
            ("expense", "AIRBNB", "", "旅行"),
            ("income", "ACME PAYROLL", "Direct Deposit", "工资"),
        ]
        for typ, merchant, desc, expected in cases:
            txn = {"type": typ, "platform": "银行卡", "merchant": merchant, "desc": desc, "raw_cat": ""}
            self.assertEqual(ledger.classify(txn, rules), expected, msg=f"{typ} {merchant}")

    def test_ascii_keyword_word_boundary_and_apply_cat_validation(self):
        rules = {
            "spend_categories": ["餐饮", "交通", "订阅服务", "其他"],
            "income_categories": ["工资", "其他收入"],
            "keywords": {
                "订阅服务": ["API", "AWS"],
                "交通": ["gas"],
                "餐饮": ["pet"],
            },
            "alipay_category_map": {},
        }
        self.assertEqual(ledger.classify({"type": "expense", "platform": "银行卡", "merchant": "CAPITAL ONE", "desc": "", "raw_cat": ""}, rules), "其他")
        self.assertEqual(ledger.classify({"type": "expense", "platform": "银行卡", "merchant": "PAWS CLINIC", "desc": "", "raw_cat": ""}, rules), "其他")
        self.assertEqual(ledger.classify({"type": "expense", "platform": "银行卡", "merchant": "LAS VEGAS SHOP", "desc": "", "raw_cat": ""}, rules), "其他")
        self.assertEqual(ledger.classify({"type": "expense", "platform": "银行卡", "merchant": "CARPET WORLD", "desc": "", "raw_cat": ""}, rules), "其他")
        self.assertEqual(ledger.classify({"type": "expense", "platform": "银行卡", "merchant": "OPENAI API", "desc": "", "raw_cat": ""}, rules), "订阅服务")

        with self.assertRaises(ValueError):
            ledger._apply_cat_to_txn({"type": "expense", "cat": "其他"}, "Dining", rules)

    def test_v11_reaudit_keywords_refund_window_threshold_and_v1_mail_restore(self):
        # 1) Punctuation & long stem keywords match real billing descriptors while short words remain bounded
        rules = {
            "spend_categories": ["餐饮", "购物", "娱乐", "交通", "其他"],
            "income_categories": ["工资", "其他收入"],
            "keywords": {
                "娱乐": ["disney+", "steam"],
                "餐饮": ["mcdonald", "trader joe"],
                "交通": ["gas"],
            },
            "alipay_category_map": {},
        }
        self.assertEqual(ledger.classify({"type": "expense", "platform": "银行卡", "merchant": "DISNEY+HOTSTAR", "desc": "", "raw_cat": ""}, rules), "娱乐")
        self.assertEqual(ledger.classify({"type": "expense", "platform": "银行卡", "merchant": "STEAMGAMES.COM", "desc": "", "raw_cat": ""}, rules), "娱乐")
        self.assertEqual(ledger.classify({"type": "expense", "platform": "银行卡", "merchant": "MCDONALDS F1234", "desc": "", "raw_cat": ""}, rules), "餐饮")
        self.assertEqual(ledger.classify({"type": "expense", "platform": "银行卡", "merchant": "TRADER JOES #123", "desc": "", "raw_cat": ""}, rules), "餐饮")
        self.assertEqual(ledger.classify({"type": "expense", "platform": "银行卡", "merchant": "LAS VEGAS SHOP", "desc": "", "raw_cat": ""}, rules), "其他")

        # 2) Cross-month partial refund does NOT inherit future or >45-day non-core purchase
        with tempfile.TemporaryDirectory() as td:
            old_data = ledger.DATA
            ledger.DATA = Path(td)
            ledger._MONTH_CACHE.clear()
            try:
                (Path(td) / "2026-01.json").write_text(json.dumps({
                    "month": "2026-01", "imports": [],
                    "transactions": [
                        txn("expense", 500, "购物", date="2026-01-05", merchant="小店"),
                        txn("refund", 200, "购物", date="2026-01-10", merchant="京东"),
                    ],
                }, ensure_ascii=False), encoding="utf-8")
                (Path(td) / "2026-09.json").write_text(json.dumps({
                    "month": "2026-09", "imports": [],
                    "transactions": [txn("expense", 3000, "购物", date="2026-09-10", merchant="京东")],
                }, ensure_ascii=False), encoding="utf-8")
                cf = ledger.rolling_cashflow(12)
                self.assertAlmostEqual(cf["non_core_expense_total"], 3000.0, places=2)
                self.assertAlmostEqual(cf["core_expense_total"], 300.0, places=2)
            finally:
                ledger.DATA = old_data
                ledger._MONTH_CACHE.clear()

        # 3) _core_spend_threshold fallback scales when config has foreign base currency and no explicit threshold
        cfg_p = ledger.BASE.parent / "models" / "config.json"
        cfg_p.parent.mkdir(parents=True, exist_ok=True)
        cfg_p.write_text(json.dumps({"preferences": {"currency": "JPY"}, "fx": {"rates_to_cny": {"JPY": 0.05}}}), encoding="utf-8")
        ledger._FX_CFG_CACHE = {"key": None, "value": ("CNY", {})}
        self.assertAlmostEqual(ledger._core_spend_threshold(), 100000.0, places=2)

        # 4) Backup restore preserves v1 single-account mail_sync secret_dpapi
        import io as _io
        import zipfile as _zf
        import routes_books as rb
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            mail_cfg = root / "mail_config.json"
            mail_cfg.write_text(json.dumps({"email": "me@example.com", "secret_dpapi": "ENCRYPTED_V1"}), encoding="utf-8")
            buf = _io.BytesIO()
            with _zf.ZipFile(buf, "w") as z:
                z.writestr("manifest.json", json.dumps({"app": "Prisvest", "version": 1, "created_at": "2026-12-29T00:00:00"}))
                z.writestr("记账/mail_sync_config.sanitized.json", json.dumps({"version": 2, "accounts": [{"email": "me@example.com"}]}))
                z.writestr("data.json", json.dumps({"meta": {"initialized": True}, "hero": {"debt": 0}, "assets": []}))
            out = rb.restore_sanitized_backup_zip(buf.getvalue(), root, mail_cfg_path=mail_cfg)
            self.assertEqual(out["mail_shells_restored"], 0)
            after = json.loads(mail_cfg.read_text(encoding="utf-8"))
            self.assertEqual(after.get("secret_dpapi"), "ENCRYPTED_V1")


if __name__ == "__main__":
    unittest.main()
