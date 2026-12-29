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

    def test_bank_csv_does_not_misdetect_bank_from_counterparty(self):
        with tempfile.TemporaryDirectory() as td:
            p1 = Path(td) / "bank_12m.csv"
            write_csv(p1, [
                ["交易日期", "摘要", "支出金额", "收入金额", "对方户名"],
                ["2026-11-08", "消费", "265.00", "", "盒马鲜生"],
                ["2026-11-25", "还款", "1000.00", "", "招商银行信用卡"],
            ])
            plat1, rows1, _ = imp.parse_file_with_meta(p1)
            self.assertEqual(plat1, imp.PLATFORM_BANK)
            self.assertEqual(rows1[0]["pay"], "银行卡")

            p2 = Path(td) / "statement.csv"
            write_csv(p2, [
                ["招商银行交易流水"],
                ["交易日期", "摘要", "支出金额", "收入金额", "对方户名"],
                ["2026-11-08", "消费", "265.00", "", "盒马鲜生"],
            ])
            _, rows2, _ = imp.parse_file_with_meta(p2)
            self.assertEqual(rows2[0]["pay"], "招商银行储蓄卡")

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

    def test_alipay_xiaohebao_is_transfer_not_expense(self):
        with tempfile.TemporaryDirectory() as td:
            rows = [ALIPAY_HEADER, [
                "2026-12-01 10:00:00", "其他", "支付宝小荷包(?攒亿点点)", "攒钱", "支出",
                "10150.00", "余额宝", "交易成功", "20261201001", ""
            ], [
                "2026-12-02 10:00:00", "其他", "支付宝小荷包(房租与水电)", "转入", "支出",
                "1550.00", "招商银行储蓄卡(0000)", "交易成功", "20261202001", ""
            ], [
                "2026-12-03 10:00:00", "账户存取", "支付宝小荷包(日常)", "资金转出", "收入",
                "500.00", "余额", "交易成功", "20261203001", ""
            ], [
                "2026-12-04 10:00:00", "收入", "支付宝小荷包(日常)", "小荷包收益", "收入",
                "1.25", "支付宝小荷包(日常)", "交易成功", "20261204001", ""
            ], [
                "2026-12-05 10:00:00", "餐饮美食", "星巴克", "咖啡", "支出",
                "35.00", "支付宝小荷包(日常)", "交易成功", "20261205001", ""
            ]]
            p = Path(td) / "alipay_xhb.csv"
            write_csv(p, rows)
            out = imp.parse_alipay_csv(p)
            self.assertEqual([r["type"] for r in out],
                             ["transfer", "transfer", "transfer", "income", "expense"])

    def _build_aes256_zip(self, zip_path, member_name, data, password):
        import hashlib
        import hmac
        import os
        import struct
        import zlib
        from cryptography.hazmat.primitives.ciphers import Cipher, algorithms, modes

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
        crc = 0
        lh = struct.pack("<IHHHHHIIIHH", 0x04034B50, 51, 0x0801, 99, 0, 0,
                         crc, len(payload), len(data), len(fname), len(extra))
        ch = struct.pack("<IHHHHHHIIIHHHHHII", 0x02014B50, 51, 51, 0x0801, 99, 0, 0,
                         crc, len(payload), len(data), len(fname), len(extra), 0, 0, 0, 0, 0)
        eocd = struct.pack("<IHHHHIIH", 0x06054B50, 0, 0, 1, 1,
                           len(ch) + len(fname) + len(extra),
                           len(lh) + len(fname) + len(extra) + len(payload), 0)
        Path(zip_path).write_bytes(lh + fname + extra + payload + ch + fname + extra + eocd)

    def _build_zipcrypto_zip(self, zip_path, member_name, data, password):
        import struct
        import zlib

        def _crc32_byte(c, b):
            return (~zlib.crc32(bytes([b]), (~c) & 0xFFFFFFFF)) & 0xFFFFFFFF

        def _zipcrypto_encrypt(raw, pwd, check_byte):
            k0, k1, k2 = 0x12345678, 0x23456789, 0x34567890
            def upd(b):
                nonlocal k0, k1, k2
                k0 = _crc32_byte(k0, b)
                k1 = ((k1 + (k0 & 0xFF)) * 134775813 + 1) & 0xFFFFFFFF
                k2 = _crc32_byte(k2, (k1 >> 24) & 0xFF)
            def stream():
                t = (k2 | 2) & 0xFFFF
                return ((t * (t ^ 1)) >> 8) & 0xFF
            for b in pwd.encode("utf-8"):
                upd(b)
            hdr = bytes([1, 2, 3, 4, 5, 6, 7, 8, 9, 10, 11, check_byte])
            out = bytearray()
            for b in hdr + raw:
                out.append(b ^ stream())
                upd(b)
            return bytes(out)

        crc = zlib.crc32(data) & 0xFFFFFFFF
        co = zlib.compressobj(6, zlib.DEFLATED, -15)
        comp = co.compress(data) + co.flush()
        payload = _zipcrypto_encrypt(comp, password, (crc >> 24) & 0xFF)
        fname = member_name.encode("utf-8")
        lh = struct.pack("<IHHHHHIIIHH", 0x04034B50, 20, 0x0801, 8, 0, 0,
                         crc, len(payload), len(data), len(fname), 0)
        ch = struct.pack("<IHHHHHHIIIHHHHHII", 0x02014B50, 20, 20, 0x0801, 8, 0, 0,
                         crc, len(payload), len(data), len(fname), 0, 0, 0, 0, 0, 0)
        eocd = struct.pack("<IHHHHIIH", 0x06054B50, 0, 0, 1, 1,
                           len(ch) + len(fname), len(lh) + len(fname) + len(payload), 0)
        Path(zip_path).write_bytes(lh + fname + payload + ch + fname + eocd)

    def test_wechat_zip_aes256_encrypted_xlsx(self):
        import openpyxl
        with tempfile.TemporaryDirectory() as td:
            d = Path(td)
            xp = d / "wechat.xlsx"
            wb = openpyxl.Workbook()
            ws = wb.active
            for row in [WECHAT_HEADER] + WECHAT_ROWS[:2]:
                ws.append(row)
            wb.save(xp)
            zp = d / "wechat_aes.zip"
            self._build_aes256_zip(zp, "微信支付账单.xlsx", xp.read_bytes(), "123456")

            with self.assertRaises(imp.PasswordRequiredError) as ctx1:
                imp.parse_file_with_meta(zp)
            self.assertFalse(ctx1.exception.wrong_password)

            with self.assertRaises(imp.PasswordRequiredError) as ctx2:
                imp.parse_file_with_meta(zp, password="wrong")
            self.assertTrue(ctx2.exception.wrong_password)

            plat, rows, _ = imp.parse_file_with_meta(zp, password="123456")
            self.assertEqual(plat, imp.PLATFORM_WECHAT)
            self.assertEqual(len(rows), 2)
            self.assertEqual(rows[0]["amount"], 25.0)

    def test_alipay_zip_zipcrypto_encrypted_csv(self):
        with tempfile.TemporaryDirectory() as td:
            buf = io.StringIO()
            csv.writer(buf).writerows([ALIPAY_HEADER] + ALIPAY_ROWS[:2])
            zp = Path(td) / "alipay_enc.zip"
            self._build_zipcrypto_zip(zp, "alipay.csv", buf.getvalue().encode("utf-8-sig"), "abc123")

            with self.assertRaises(imp.PasswordRequiredError) as ctx1:
                imp.parse_file_with_meta(zp)
            self.assertFalse(ctx1.exception.wrong_password)

            with self.assertRaises(imp.PasswordRequiredError) as ctx2:
                imp.parse_file_with_meta(zp, password="bad")
            self.assertTrue(ctx2.exception.wrong_password)

            plat, rows, _ = imp.parse_file_with_meta(zp, password="abc123")
            self.assertEqual(plat, imp.PLATFORM_ALIPAY)
            self.assertEqual(len(rows), 2)

    def test_encrypted_bank_pdf_direct_and_in_zip(self):
        from pypdf import PdfWriter
        from pypdf.generic import DecodedStreamObject, DictionaryObject, NameObject

        def make_encrypted_pdf(line, pwd):
            w = PdfWriter()
            page = w.add_blank_page(width=612, height=792)
            font = DictionaryObject({
                NameObject("/Type"): NameObject("/Font"),
                NameObject("/Subtype"): NameObject("/Type1"),
                NameObject("/BaseFont"): NameObject("/Helvetica"),
            })
            page[NameObject("/Resources")] = DictionaryObject({
                NameObject("/Font"): DictionaryObject({NameObject("/F1"): w._add_object(font)})
            })
            stream = DecodedStreamObject()
            stream.set_data(f"BT /F1 12 Tf 72 720 Td ({line}) Tj ET".encode("latin1"))
            page[NameObject("/Contents")] = w._add_object(stream)
            w.encrypt(pwd)
            buf = io.BytesIO()
            w.write(buf)
            return buf.getvalue()

        with tempfile.TemporaryDirectory() as td:
            d = Path(td)
            pdf_bytes = make_encrypted_pdf("2026-11-01 CNY -128.50 10000.00 PAY SHOP", "654321")
            pdf_p = d / "bank_enc.pdf"
            pdf_p.write_bytes(pdf_bytes)

            with self.assertRaises(imp.PasswordRequiredError) as ctx1:
                imp.parse_file_with_meta(pdf_p)
            self.assertFalse(ctx1.exception.wrong_password)

            with self.assertRaises(imp.PasswordRequiredError) as ctx2:
                imp.parse_file_with_meta(pdf_p, password="000000")
            self.assertTrue(ctx2.exception.wrong_password)

            plat, rows, _ = imp.parse_file_with_meta(pdf_p, password="654321")
            self.assertEqual(plat, imp.PLATFORM_BANK)
            self.assertEqual(len(rows), 1)
            self.assertAlmostEqual(rows[0]["amount"], 128.5)

            zp = d / "bank_pdf.zip"
            with zipfile.ZipFile(zp, "w") as z:
                z.writestr("stmt.pdf", pdf_bytes)
            with self.assertRaises(imp.PasswordRequiredError):
                imp.parse_file_with_meta(zp)
            plat2, rows2, _ = imp.parse_file_with_meta(zp, password="654321")
            self.assertEqual(plat2, imp.PLATFORM_BANK)
            self.assertEqual(len(rows2), 1)

    def test_gbk_4000_boundary_and_bank_dir_and_nan(self):
        import math

        with tempfile.TemporaryDirectory() as td:
            d = Path(td)
            header = (
                "支付宝交易记录明细查询\n"
                "交易时间,交易分类,交易对方,商品说明,收/支,金额,收/付款方式,交易状态,交易订单号,备注\n"
            )
            row = "2026-12-10 12:30:00,餐饮美食,测试商家甲乙丙,拿铁咖啡,支出,32.00,余额宝,交易成功,202612100009,\n"
            buf = header.encode("gb18030")
            # Pad so byte offset 4000 lands inside a 2-byte GBK Chinese character.
            pad_len = 0
            while len(buf) < 3999:
                buf += "2026-12-01 08:00:00,日用百货,商店,纸巾,支出,10.00,余额,交易成功,PAD001,\n".encode("gb18030")
                pad_len += 1
            if len(buf) == 3999:
                buf += "汉".encode("gb18030")
            else:
                buf = buf[:3999] + "汉".encode("gb18030") + b"\n"
            buf += (row * 30).encode("gb18030")
            ali_p = d / "alipay_gbk_big.csv"
            ali_p.write_bytes(buf)
            self.assertEqual(imp.detect_platform(ali_p), imp.PLATFORM_ALIPAY)

            bank_csv = (
                "交易日期,借贷标志,发生额,摘要,对方户名\n"
                "2026-12-10 09:30,借方,100.00,消费,咖啡店\n"
                "2026-12-11 10:15,贷方,500.00,转入,工资\n"
                "2026-12-12 11:00,借方,NaN,异常1,测试\n"
                "2026-12-13 11:00,借方,inf,异常2,测试\n"
                "2026-12-14 12:00,,(50.00),括号负数,超市\n"
            )
            bp = d / "bank_dir.csv"
            bp.write_text(bank_csv, encoding="utf-8-sig")
            plat, rows, meta = imp.parse_file_with_meta(bp)
            self.assertEqual(plat, imp.PLATFORM_BANK)
            self.assertEqual(len(rows), 3)
            self.assertEqual(meta["skipped_invalid"], 2)
            self.assertEqual(rows[0]["type"], "expense")
            self.assertAlmostEqual(rows[0]["amount"], 100.0)
            self.assertEqual(rows[1]["type"], "income")
            self.assertAlmostEqual(rows[1]["amount"], 500.0)
            self.assertEqual(rows[2]["type"], "expense")
            self.assertAlmostEqual(rows[2]["amount"], 50.0)
            for r in rows:
                self.assertTrue(math.isfinite(r["amount"]))

    def test_safe_archive_name_reserved_devices_and_xlsx_zip_bomb(self):
        self.assertTrue(imp._safe_archive_name("CON.csv").startswith("_"))
        self.assertTrue(imp._safe_archive_name("nul").startswith("_"))
        self.assertEqual(imp._safe_archive_name("normal.csv"), "normal.csv")

        buf = io.BytesIO()
        with zipfile.ZipFile(buf, "w") as z:
            z.writestr("a.xml", b"ok")
        with self.assertRaises(ValueError):
            imp._check_xlsx_zip_limits(buf.getvalue(), max_members=0)
        with self.assertRaises(ValueError):
            imp._check_xlsx_zip_limits(buf.getvalue(), max_bytes=1)

    def test_wechat_alipay_leading_empty_column_not_skipped(self):
        wx_rows = [
            ["微信支付账单明细"],
            ["", "交易时间", "交易类型", "交易对方", "商品", "收/支", "金额(元)", "支付方式", "当前状态", "交易单号", "备注"],
            ["", "2026-12-10 12:00:00", "商户消费", "咖啡店", "美式", "支出", "¥18.00", "零钱", "支付成功", "WX123", ""],
        ]
        out = imp._wechat_from_rows(wx_rows)
        self.assertEqual(len(out), 1)
        self.assertAlmostEqual(out[0]["amount"], 18.0)

    def test_owner_password_only_pdf_auto_unlocks_without_prompt(self):
        from pypdf import PdfReader, PdfWriter

        w = PdfWriter()
        w.add_blank_page(width=200, height=200)
        w.encrypt(user_password="", owner_password="owner_secret_only")
        buf = io.BytesIO()
        w.write(buf)
        raw = buf.getvalue()
        self.assertTrue(PdfReader(io.BytesIO(raw)).is_encrypted)
        # Blank page decrypted cleanly with empty password (raises ValueError for no rows, NOT PasswordRequiredError)
        with self.assertRaises(ValueError) as ctx:
            imp._parse_bank_pdf_bytes(raw)
        self.assertNotIsInstance(ctx.exception, imp.PasswordRequiredError)

    def test_bank_csv_currency_column_and_cmb_pdf_multi_currency(self):
        with tempfile.TemporaryDirectory() as td:
            bp = Path(td) / "bank_fx.csv"
            bp.write_text(
                "交易日期,币种,交易金额,摘要,对方户名\n"
                "2026-12-10,USD,-100.00,消费,Apple US\n"
                "2026-12-11,港币,-200.00,消费,HK Cafe\n"
                "2026-12-12,EUR,50.00,入账,Refund\n"
                "2026-12-13,人民币,-30.00,消费,食堂\n",
                encoding="utf-8-sig",
            )
            plat, rows, _ = imp.parse_file_with_meta(bp)
            self.assertEqual(plat, imp.PLATFORM_BANK)
            self.assertEqual(len(rows), 4)
            self.assertEqual(rows[0].get("currency"), "USD")
            self.assertEqual(rows[1].get("currency"), "HKD")
            self.assertEqual(rows[2].get("currency"), "EUR")
            self.assertNotIn("currency", rows[3])

        # CMB regex matches USD / HKD / JPY / EUR / RMB
        m_usd = imp.CMB_ROW_RE.match("2026-12-01 USD -45.00 1000.00 CARD AMAZON")
        self.assertIsNotNone(m_usd)
        self.assertEqual(m_usd.group(2), "USD")
        m_hkd = imp.CMB_ROW_RE.match("2026-12-02 HKD -120.50 5000.00 POS MTR")
        self.assertIsNotNone(m_hkd)
        self.assertEqual(m_hkd.group(2), "HKD")

    def test_english_bank_csv_headers_dates_and_currency_inference(self):
        with tempfile.TemporaryDirectory() as td:
            d = Path(td)

            # 1) English headers + mixed currency symbols + MM/DD/YYYY & ISO timestamps
            p1 = d / "overseas_mixed.csv"
            p1.write_text(
                "Transaction Date,Description,Amount\n"
                "12/15/2026,Coffee Shop,-$45.00\n"
                "2026-12-16T14:30:00Z,Refund,($20.00)\n"
                "12/17/2026,Paris Cafe,-€30.50\n"
                "12/18/2026,MTR,-HK$120\n"
                "12/19/2026,London Tube,-£15\n"
                "12/20/2026,Toronto Store,-CA$18\n"
                "12/21/2026,SG Hawker,-S$22\n"
                "12/22/2026,Taipei Shop,-NT$300\n"
                "12/23/2026,Tokyo Ramen,\"-1,200円\"\n"
                "12/24/2026,Cloud Service,-USD 12.50\n",
                encoding="utf-8-sig",
            )
            self.assertEqual(imp.detect_platform(p1), imp.PLATFORM_BANK)
            plat, rows, _ = imp.parse_file_with_meta(p1)
            self.assertEqual(plat, imp.PLATFORM_BANK)
            self.assertEqual(len(rows), 10)
            expected = [
                ("2026-12-15", "USD", 45.0, "Coffee Shop"),
                ("2026-12-16", "USD", 20.0, "Refund"),
                ("2026-12-17", "EUR", 30.5, "Paris Cafe"),
                ("2026-12-18", "HKD", 120.0, "MTR"),
                ("2026-12-19", "GBP", 15.0, "London Tube"),
                ("2026-12-20", "CAD", 18.0, "Toronto Store"),
                ("2026-12-21", "SGD", 22.0, "SG Hawker"),
                ("2026-12-22", "TWD", 300.0, "Taipei Shop"),
                ("2026-12-23", "JPY", 1200.0, "Tokyo Ramen"),
                ("2026-12-24", "USD", 12.5, "Cloud Service"),
            ]
            for r, (dt_s, cur, amt, merch) in zip(rows, expected):
                self.assertEqual(r["date"], dt_s)
                self.assertEqual(r.get("currency"), cur)
                self.assertAlmostEqual(r["amount"], amt, places=2)
                self.assertEqual(r["merchant"], merch)

            # 2) DMY auto-detection + split Debit/Credit (HKD) header inference
            p2 = d / "hk_split.csv"
            p2.write_text(
                "Date,Description,Debit (HKD),Credit (HKD)\n"
                "15/12/2026,Octopus,50.00,\n"
                "02/12/2026,Salary,,12000.00\n",
                encoding="utf-8-sig",
            )
            _, rows2, _ = imp.parse_file_with_meta(p2)
            self.assertEqual([r["date"] for r in rows2], ["2026-12-15", "2026-12-02"])
            self.assertEqual([r.get("currency") for r in rows2], ["HKD", "HKD"])
            self.assertEqual(rows2[0]["type"], "expense")
            self.assertEqual(rows2[1]["type"], "income")

            # 3) Amount (JPY) header with ¥ cell stays JPY
            p3 = d / "jp_stmt.csv"
            p3.write_text(
                "Date,Description,Amount (JPY)\n"
                "2026-12-01,Lawson,\"-¥1,200\"\n",
                encoding="utf-8-sig",
            )
            _, rows3, _ = imp.parse_file_with_meta(p3)
            self.assertEqual(rows3[0].get("currency"), "JPY")
            self.assertAlmostEqual(rows3[0]["amount"], 1200.0, places=2)

            # 4) Preamble Account Currency fallback
            p4 = d / "sg_preamble.csv"
            p4.write_text(
                "DBS Bank Statement\n"
                "Account Currency: SGD\n"
                "Transaction Date,Details,Amount\n"
                "05 Dec 2026,Grab,-18.50\n",
                encoding="utf-8-sig",
            )
            _, rows4, _ = imp.parse_file_with_meta(p4)
            self.assertEqual(rows4[0]["date"], "2026-12-05")
            self.assertEqual(rows4[0].get("currency"), "SGD")
            self.assertAlmostEqual(rows4[0]["amount"], 18.5, places=2)

            # 5) Guards: Debit/Credit not treated as split cols; Credit Card type doesn't flip sign; false-positive words
            p5 = d / "guards.csv"
            p5.write_text(
                "Date,Type,Description,Debit/Credit,Amount\n"
                "2026-12-05,Credit Card,EUROPE AUDIT FACADE,,-50.00\n",
                encoding="utf-8-sig",
            )
            _, rows5, _ = imp.parse_file_with_meta(p5)
            self.assertEqual(rows5[0]["type"], "expense")
            self.assertAlmostEqual(rows5[0]["amount"], 50.0, places=2)
            self.assertNotIn("currency", rows5[0])
            self.assertIsNone(imp._detect_currency("EUROPE"))
            self.assertIsNone(imp._detect_currency("AUDIT"))
            self.assertIsNone(imp._detect_currency("FACADE"))

            # 6) PDF preamble Currency fallback on generic bank row
            pdf_rows = imp._bank_from_text(
                "Monthly Statement\n"
                "Currency: USD\n"
                "2026-12-01 -42.00 1000.00 AMAZON MARKETPLACE\n"
            )
            self.assertEqual(len(pdf_rows), 1)
            self.assertEqual(pdf_rows[0].get("currency"), "USD")
            self.assertAlmostEqual(pdf_rows[0]["amount"], 42.0, places=2)

    def test_european_decimal_and_overseas_bank_directions(self):
        self.assertAlmostEqual(imp.parse_amount("12,50 €"), 12.50, places=2)
        self.assertAlmostEqual(imp.parse_amount("1.234,56 EUR"), 1234.56, places=2)
        self.assertAlmostEqual(imp.parse_amount("-€1.234,56"), -1234.56, places=2)
        self.assertAlmostEqual(imp.parse_amount("($12.34)"), -12.34, places=2)
        self.assertAlmostEqual(imp.parse_amount("$(12.50)"), -12.50, places=2)
        self.assertAlmostEqual(imp.parse_amount("€(12,50)"), -12.50, places=2)

        with tempfile.TemporaryDirectory() as td:
            p = Path(td) / "revolut.csv"
            p.write_text(
                "Date,Type,Description,Amount,Currency\n"
                "2026-12-01,SALE,WHOLE FOODS,45.20,USD\n"
                "2026-12-02,REFUND,AMAZON,12.50,USD\n"
                "2026-12-03,TOPUP,Bank transfer,500.00,USD\n"
                "2026-12-04,CARD_PAYMENT,Payment thank you,200.00,USD\n"
                "2026-12-05,PAYMENT,Landlord Rent,-1200.00,GBP\n"
                "2026-12-06,PAYMENT,ONLINE PAYMENT,500.00,USD\n"
                "2026-12-07,TRANSFER,To Savings,-300.00,USD\n"
                "2026-12-08,CARD_REFUND,Amazon,25.00,USD\n",
                encoding="utf-8-sig",
            )
            _, rows, _ = imp.parse_file_with_meta(p)
            self.assertEqual(rows[0]["type"], "expense")
            self.assertEqual(rows[1]["type"], "refund")
            self.assertEqual(rows[2]["type"], "transfer")
            self.assertEqual(rows[3]["type"], "expense")
            self.assertEqual(rows[4]["type"], "expense")
            self.assertAlmostEqual(rows[4]["amount"], 1200.0, places=2)
            self.assertEqual(rows[5]["type"], "repayment")
            self.assertEqual(rows[6]["type"], "transfer")
            self.assertEqual(rows[7]["type"], "refund")


if __name__ == "__main__":
    unittest.main()
