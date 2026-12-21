# -*- coding: utf-8 -*-
"""账单解析固定样例单测：微信 CSV/XLSX、支付宝 CSV/ZIP、通用银行卡 CSV/XLSX/PDF、格式识别。"""
import csv
import io
import sys
import tempfile
import unittest
import zipfile
from pathlib import Path

LEDGER_DIR = Path(__file__).resolve().parent.parent
if str(LEDGER_DIR) not in sys.path:
    sys.path.insert(0, str(LEDGER_DIR))

import importers as imp  # noqa: E402

WECHAT_HEADER = ["交易时间", "交易类型", "交易对方", "商品", "收/支",
                 "金额(元)", "支付方式", "当前状态", "交易单号", "备注"]
WECHAT_ROWS = [
    ["2026-11-02 12:30:00", "商户消费", "某餐厅", "午餐", "支出",
     "¥25.00", "建设银行(0000)", "支付成功", "10001", ""],
    ["2026-11-03 09:00:00", "退款", "某餐厅", "退款", "收入",
     "¥25.00", "零钱", "已退款", "10002", ""],
    ["2026-11-04 10:00:00", "转账", "张三", "转账", "收入",
     "¥100.00", "零钱", "已收款", "10003", ""],
    ["2026-11-05 11:00:00", "零钱提现", "零钱", "提现", "/",
     "¥50.00", "零钱", "已完成", "10004", ""],
    ["2026-11-06 12:00:00", "商户消费", "某店", "大额", "支出",
     "¥1,234.56", "建设银行(0000)", "支付成功", "10005", ""],
]

ALIPAY_HEADER = ["交易时间", "交易分类", "交易对方", "商品说明", "收/支",
                 "金额", "收/付款方式", "交易状态", "交易订单号", "备注"]
ALIPAY_ROWS = [
    ["2026-11-02 12:30:00", "餐饮美食", "某餐厅", "午餐", "支出",
     "25.00", "建设银行储蓄卡(0000)", "交易成功", "20261102001", ""],
    ["2026-11-03 09:00:00", "转账红包", "张三", "转账", "收入",
     "100.00", "余额", "交易成功", "20261103001", ""],
    ["2026-11-04 10:00:00", "日用百货", "某店", "订单", "支出",
     "50.00", "余额", "交易关闭", "20261104001", ""],
    ["2026-11-05 11:00:00", "投资理财", "某基金", "申购", "不计收支",
     "1000.00", "余额", "交易成功", "20261105001", ""],
    ["2026-11-06 11:00:00", "信用借还", "某银行", "还款", "不计收支",
     "500.00", "余额", "交易成功", "20261106001", ""],
    ["2026-11-07 11:00:00", "退款", "某店", "退款", "不计收支",
     "25.00", "余额", "退款成功", "20261107001", ""],
    ["2026-11-08 11:00:00", "餐饮美食", "某店", "大额", "支出",
     "¥1,234.56", "余额", "交易成功", "20261108001", ""],
]

BANK_TEXT = "\n".join([
    "1 消费 20261102 -100.00 5000.00 深圳市某商户 张三",
    "2 薪金报酬 20261110 8000.00 13000.00 公司 财务",
    "3 消费退货 20261111 100.00 13100.00 商户 张三",
    "4 基金申购 20261112 -1000.00 12100.00 基金公司 ",
    "5 还款 20261113 -500.00 11600.00 信用卡 ",
    "6 充值 20261114 -2000.00 9600.00 支付宝 ",
    "7 其他 20261115 -10.00 9590.00 某地 某人",
    "8 消费 20261116 30.00 9620.00 商户 张三",
])


def write_csv(path, rows, encoding="utf-8-sig"):
    with open(path, "w", encoding=encoding, newline="") as f:
        csv.writer(f).writerows(rows)


class ImportersTest(unittest.TestCase):
    def test_wechat_csv_utf8_and_gbk(self):
        with tempfile.TemporaryDirectory() as td:
            rows = [["微信支付账单明细"], ["账号: test"]] + [WECHAT_HEADER] + WECHAT_ROWS
            p = Path(td) / "wechat.csv"
            write_csv(p, rows)
            out = imp.parse_wechat_csv(p)
            self.assertEqual([r["type"] for r in out],
                             ["expense", "refund", "income", "neutral", "expense"])
            self.assertEqual(out[0]["amount"], 25.0)
            self.assertEqual(out[4]["amount"], 1234.56)
            self.assertEqual(out[0]["merchant"], "某餐厅")
            self.assertEqual(out[0]["pay"], "建设银行(0000)")
            self.assertEqual(out[1]["trade_no"], "10002")
            self.assertEqual(out[3]["type"], "neutral")

            p2 = Path(td) / "wechat_gbk.csv"
            write_csv(p2, rows, encoding="gb18030")
            out2 = imp.parse_wechat_csv(p2)
            self.assertEqual(len(out2), 5)
            self.assertEqual(out2[0]["type"], "expense")

    def test_wechat_xlsx(self):
        import openpyxl
        with tempfile.TemporaryDirectory() as td:
            p = Path(td) / "wechat.xlsx"
            wb = openpyxl.Workbook()
            ws = wb.active
            for row in [WECHAT_HEADER] + WECHAT_ROWS[:2]:
                ws.append(row)
            wb.save(p)
            out = imp.parse_wechat_xlsx(p)
            self.assertEqual(len(out), 2)
            self.assertEqual(out[0]["type"], "expense")
            self.assertEqual(out[1]["type"], "refund")
            self.assertEqual(out[1]["amount"], 25.0)

    def test_bank_transfer_and_huabei_account_repayment(self):
        # 虚构测试样例（全部为合成整数/整齐金额与假流水号）
        sample = "\n".join([
            "1 银联入账 20260420 2,000.00 10,000.00 *** 0000000000000000001/蚂蚁（杭州）基金销售有限公司",
            "2 消费 20260408 -1,000.00 9,000.00 *** Z******0001/***账户",
            "3 还款 20260617 -500.00 8,500.00 *** Z******0002/**白条",
            "4 消费 20260606 -300.00 8,200.00 *** 4******0003/***月付",
            "5 消费 20260608 -200.00 8,000.00 *** Z******0004/***月付",
        ])
        out = imp._bank_from_text(sample)
        self.assertEqual(out[0]["type"], "transfer")
        self.assertEqual(out[1]["type"], "repayment")
        self.assertEqual(out[2]["type"], "expense")
        self.assertEqual(out[2]["note"], "京东白条")
        self.assertEqual(out[3]["note"], "美团月付")
        self.assertEqual(out[4]["note"], "美团月付")

    def test_alipay_csv_and_zip(self):
        with tempfile.TemporaryDirectory() as td:
            rows = ([["支付宝交易记录明细查询"], ["账号:[test]"]]
                    + [ALIPAY_HEADER] + ALIPAY_ROWS)
            p = Path(td) / "alipay.csv"
            write_csv(p, rows)
            out = imp.parse_alipay_csv(p)
            self.assertEqual([r["type"] for r in out],
                             ["expense", "income", "neutral", "investment",
                              "repayment", "refund", "expense"])
            self.assertEqual(out[0]["amount"], 25.0)
            self.assertEqual(out[6]["amount"], 1234.56)
            self.assertEqual(out[0]["raw_cat"], "餐饮美食")
            self.assertEqual(out[2]["type"], "neutral")   # 交易关闭
            self.assertEqual(out[5]["type"], "refund")

            buf = io.StringIO()
            csv.writer(buf).writerows(rows)
            zp = Path(td) / "alipay.zip"
            with zipfile.ZipFile(zp, "w") as z:
                z.writestr("bill.csv", buf.getvalue().encode("utf-8"))
            outz = imp.parse_alipay_zip(zp)
            self.assertEqual(len(outz), 7)
            self.assertEqual(outz[3]["type"], "investment")

    def test_bank_from_text(self):
        out = imp._bank_from_text(BANK_TEXT)
        self.assertEqual([r["type"] for r in out],
                         ["expense", "income", "refund", "investment",
                          "repayment", "transfer", "neutral", "refund"])
        self.assertEqual(out[0]["amount"], 100.0)
        self.assertEqual(out[0]["merchant"], "张三")
        self.assertEqual(out[1]["amount"], 8000.0)
        self.assertEqual(out[1]["merchant"], "财务")
        self.assertTrue(all(r["trade_no"].startswith("B") for r in out))
        self.assertEqual(len({r["trade_no"] for r in out}), len(out))
        self.assertEqual(out[0]["pay"], "建设银行储蓄卡")
        self.assertEqual(out[0]["_signed"], -100.0)
        with self.assertRaises(ValueError):
            imp._bank_from_text("没有流水行")

    def test_detect_platform_and_parse_file(self):
        with tempfile.TemporaryDirectory() as td:
            d = Path(td)
            w = d / "w.csv"
            write_csv(w, [WECHAT_HEADER] + WECHAT_ROWS[:1])
            a = d / "a.csv"
            write_csv(a, [ALIPAY_HEADER] + ALIPAY_ROWS[:1])
            self.assertEqual(imp.detect_platform(w), imp.PLATFORM_WECHAT)
            self.assertEqual(imp.detect_platform(a), imp.PLATFORM_ALIPAY)
            self.assertEqual(imp.detect_platform(d / "x.xlsx"), imp.PLATFORM_WECHAT)
            self.assertEqual(imp.detect_platform(d / "x.zip"), imp.PLATFORM_ALIPAY)
            self.assertEqual(imp.detect_platform(d / "x.pdf"), imp.PLATFORM_BANK)
            self.assertIsNone(imp.detect_platform(d / "x.txt"))

            platform, rows = imp.parse_file(w)
            self.assertEqual(platform, imp.PLATFORM_WECHAT)
            self.assertEqual(rows[0]["source_file"], "w.csv")
            platform2, rows2 = imp.parse_file(a)
            self.assertEqual(platform2, imp.PLATFORM_ALIPAY)
            self.assertEqual(rows2[0]["source_file"], "a.csv")
            with self.assertRaises(ValueError):
                imp.parse_file(d / "x.txt")

    def test_alipay_income_refund_and_bank_zip_detection(self):
        with tempfile.TemporaryDirectory() as td:
            d = Path(td)
            rows = [ALIPAY_HEADER, [
                "2026-11-09 10:00:00", "退款", "某店", "商品退款", "收入",
                "30.00", "余额", "退款成功", "20261109001", ""
            ]]
            p = d / "alipay_ref.csv"
            write_csv(p, rows)
            out = imp.parse_alipay_csv(p)
            self.assertEqual(out[0]["type"], "refund")

            bz = d / "bank.zip"
            with zipfile.ZipFile(bz, "w") as z:
                z.writestr("hqmx.pdf", b"%PDF-1.4")
            self.assertEqual(imp.detect_platform(bz), imp.PLATFORM_BANK)

    def test_bank_self_service_card_consumption_is_expense(self):
        rows = imp._bank_from_text("1 有卡自助消费 20260903 -100.00 5000.00 深圳 308440341110033/深圳市深圳通有限 公司\n")
        self.assertEqual(rows[0]["type"], "expense")

    def test_alipay_partial_refund_under_non_refund_category(self):
        with tempfile.TemporaryDirectory() as td:
            rows = [ALIPAY_HEADER, [
                "2026-02-23 10:00:00", "交通出行", "12306", "退款-火车票", "不计收支",
                "1.00", "花呗", "退款成功", "20260223001", ""
            ]]
            p = Path(td) / "alipay_partial_ref.csv"
            write_csv(p, rows)
            out = imp.parse_alipay_csv(p)
            self.assertEqual(out[0]["type"], "refund")

    def test_generic_bank_csv_split_columns(self):
        with tempfile.TemporaryDirectory() as td:
            p = Path(td) / "工商银行明细.csv"
            rows = [
                ["工商银行历史明细"],
                ["交易日期", "摘要", "收入金额", "支出金额", "余额", "对方户名"],
                ["2026/11/01", "工资", "12000.00", "", "25000.00", "某某科技"],
                ["2026/11/02", "快捷支付", "", "38.50", "24961.50", "财付通"],
                ["2026/11/03", "跨行转账", "", "500.00", "24461.50", "张三"],
            ]
            write_csv(p, rows)
            plat, out = imp.parse_file(p)
            self.assertEqual(plat, imp.PLATFORM_BANK)
            self.assertEqual([r["type"] for r in out], ["income", "expense", "transfer"])
            self.assertEqual(out[0]["pay"], "工商银行储蓄卡")
            self.assertEqual(out[1]["amount"], 38.5)

    def test_generic_bank_csv_single_amount_with_dir(self):
        with tempfile.TemporaryDirectory() as td:
            p = Path(td) / "bank_dir.csv"
            rows = [
                ["记账日期", "交易金额", "借贷标志", "余额", "业务摘要", "对方名称"],
                ["2026-11-05", "100.00", "借", "1000.00", "网上支付", "支付宝"],
                ["2026-11-06", "20.00", "贷", "1020.00", "退款", "某店"],
            ]
            write_csv(p, rows)
            self.assertEqual(imp.detect_platform(p), imp.PLATFORM_BANK)
            out = imp.parse_bank_csv(p)
            self.assertEqual([r["type"] for r in out], ["expense", "refund"])
            self.assertEqual(out[0]["_signed"], -100.0)
            self.assertEqual(out[1]["_signed"], 20.0)

    def test_generic_bank_xlsx(self):
        import openpyxl
        with tempfile.TemporaryDirectory() as td:
            p = Path(td) / "招商银行流水.xlsx"
            wb = openpyxl.Workbook()
            ws = wb.active
            ws.append(["交易日期", "摘要", "收入", "支出", "账户余额", "对手信息"])
            ws.append(["2026-11-08", "代发工资", 9500.00, 0, 19500.00, "某公司"])
            ws.append(["2026-11-09", "快捷支付", 0, 45.20, 19454.80, "美团"])
            wb.save(p)
            plat, out = imp.parse_file(p)
            self.assertEqual(plat, imp.PLATFORM_BANK)
            self.assertEqual([r["type"] for r in out], ["income", "expense"])
            self.assertEqual(out[0]["pay"], "招商银行储蓄卡")

    def test_cmb_pdf_text(self):
        sample = "\n".join([
            "招商银行交易流水",
            "2026-11-01 CNY -128.50 10000.00 快捷支付 支付宝-某餐厅",
            "2026-11-10 CNY 15,000.00 25000.00 代发工资 某某公司",
        ])
        out = imp._bank_from_text(sample)
        self.assertEqual([r["type"] for r in out], ["expense", "income"])
        self.assertEqual(out[0]["pay"], "招商银行储蓄卡")
        self.assertEqual(out[1]["amount"], 15000.0)

    def test_bank_duplicate_same_day_no_balance_and_invalid_skip(self):
        rows = [
            ["交易日期", "摘要", "支出金额", "收入金额", "对方户名"],
            ["2026-11-01", "消费", "30.00", "", "便利店"],
            ["2026-11-01", "消费", "30.00", "", "便利店"],
            ["bad-date", "消费", "10.00", "", "无效行"],
            ["2026-11-02", "消费", "0.00", "", "零元行"],
        ]
        out, skipped = imp._bank_from_rows_with_meta(rows)
        self.assertEqual(len(out), 2)
        self.assertNotEqual(out[0]["trade_no"], out[1]["trade_no"])
        self.assertEqual(skipped, 2)

    def test_bank_zip_merges_multiple_csvs_and_rejects_oversize(self):
        with tempfile.TemporaryDirectory() as td:
            zp = Path(td) / "bank_multi.zip"
            buf1 = io.StringIO()
            csv.writer(buf1).writerows([
                ["交易日期", "摘要", "支出金额", "收入金额", "对方户名"],
                ["2026-10-01", "消费", "20.00", "", "店A"],
            ])
            buf2 = io.StringIO()
            csv.writer(buf2).writerows([
                ["交易日期", "摘要", "支出金额", "收入金额", "对方户名"],
                ["2026-11-01", "消费", "30.00", "", "店B"],
            ])
            with zipfile.ZipFile(zp, "w") as z:
                z.writestr("a.csv", buf1.getvalue().encode("utf-8-sig"))
                z.writestr("b.csv", buf2.getvalue().encode("utf-8-sig"))
                z.writestr("readme.txt", b"ignore me")
            plat, rows, meta = imp.parse_file_with_meta(zp)
            self.assertEqual(plat, imp.PLATFORM_BANK)
            self.assertEqual(len(rows), 2)
            self.assertEqual(meta["skipped_zip_entries"], 1)

            old_lim = imp.MAX_ZIP_UNCOMPRESSED_BYTES
            imp.MAX_ZIP_UNCOMPRESSED_BYTES = 10
            try:
                with self.assertRaises(ValueError):
                    imp.parse_file_with_meta(zp)
            finally:
                imp.MAX_ZIP_UNCOMPRESSED_BYTES = old_lim


if __name__ == "__main__":
    unittest.main()
