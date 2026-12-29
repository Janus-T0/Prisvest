# -*- coding: utf-8 -*-
"""邮箱账单同步（mail_sync.py）单元测试。"""
import base64
import io
import json
import os
import sys
import tempfile
import unittest
from email.header import Header
from email.mime.application import MIMEApplication
from email.mime.multipart import MIMEMultipart
from email.mime.text import MIMEText
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import ledger  # noqa: E402
import mail_sync  # noqa: E402

_REAL_DPAPI_DECRYPT = mail_sync.dpapi_decrypt


ALIPAY_SAMPLE_CSV = (
    "支付宝交易记录明细查询\n"
    "交易时间,交易分类,交易对方,对方账号,商品说明,收/支,金额,收/付款方式,交易状态,交易订单号,商家订单号,备注\n"
    "2026-12-10 12:30:00,餐饮美食,星巴克,sbux@alipay.com,拿铁咖啡,支出,32.00,余额宝,交易成功,202612100001,,\n"
)


def _make_encrypted_pdf_bytes(password):
    from pypdf import PdfWriter
    from pypdf.generic import DecodedStreamObject, DictionaryObject, NameObject
    writer = PdfWriter()
    page = writer.add_blank_page(width=600, height=400)
    font = DictionaryObject({
        NameObject("/Type"): NameObject("/Font"),
        NameObject("/Subtype"): NameObject("/Type1"),
        NameObject("/BaseFont"): NameObject("/Helvetica"),
    })
    font_ref = writer._add_object(font)
    page[NameObject("/Resources")] = DictionaryObject({
        NameObject("/Font"): DictionaryObject({NameObject("/F1"): font_ref})
    })
    stream = DecodedStreamObject()
    stream.set_data(b"BT /F1 10 Tf 40 350 Td (2026-12-15 CNY -128.50 8871.50 POS CoffeeShop) Tj ET")
    page[NameObject("/Contents")] = writer._add_object(stream)
    writer.encrypt(password)
    buf = io.BytesIO()
    writer.write(buf)
    return buf.getvalue()


def _build_email_bytes(sender, subject, message_id, date_str="Fri, 18 Dec 2026 10:00:00 +0800",
                       body_text="", attachments=None):
    msg = MIMEMultipart()
    msg["From"] = sender
    msg["Subject"] = str(Header(subject, "utf-8"))
    msg["Message-ID"] = message_id
    msg["Date"] = date_str
    if body_text:
        msg.attach(MIMEText(body_text, "plain", "utf-8"))
    for fname, payload in (attachments or []):
        part = MIMEApplication(payload)
        part.add_header("Content-Disposition", "attachment", filename=("utf-8", "", fname))
        msg.attach(part)
    return msg.as_bytes()


class FakeIMAP:
    """纯内存模拟 IMAP4_SSL，用于验证只读选择、网易 ID 命令、拉头过滤与正文拉取。"""

    def __init__(self, messages_by_uid, fail_login=None, fail_select=None):
        self.messages = dict(messages_by_uid)
        self.fail_login = fail_login
        self.fail_select = fail_select
        self.logged_in = None
        self.selected = None
        self.commands = []
        self.fetched_full_uids = []
        self.logged_out = False

    def login(self, user, secret):
        if self.fail_login:
            raise self.fail_login
        self.logged_in = (user, secret)
        return "OK", [b"LOGIN ok"]

    def _simple_command(self, name, *args):
        self.commands.append((name, args))
        return "OK", [b"ID ok"]

    def select(self, folder="INBOX", readonly=False):
        if self.fail_select:
            return "NO", [self.fail_select.encode("utf-8")]
        self.selected = (folder, readonly)
        return "OK", [str(len(self.messages)).encode("ascii")]

    def uid(self, cmd, *args):
        c = cmd.upper()
        if c == "SEARCH":
            uids = " ".join(sorted(self.messages.keys(), key=int)).encode("ascii")
            return "OK", [uids]
        if c == "FETCH":
            uid_spec, what = args[0], args[1]
            uid_list = [u.strip() for u in str(uid_spec).split(",") if u.strip()]
            out = []
            for u in uid_list:
                raw = self.messages.get(u)
                if not raw:
                    continue
                if "HEADER.FIELDS" in str(what):
                    hdr_end = raw.find(b"\r\n\r\n")
                    if hdr_end < 0:
                        hdr_end = raw.find(b"\n\n")
                    hdr = raw[:hdr_end + 2] if hdr_end >= 0 else raw
                    out.append((f"{u} (UID {u} BODY[HEADER.FIELDS] {{{len(hdr)}}})".encode("ascii"), hdr))
                else:
                    self.fetched_full_uids.append(u)
                    out.append((f"{u} (UID {u} BODY[] {{{len(raw)}}})".encode("ascii"), raw))
            return "OK", out
        return "NO", []

    def logout(self):
        self.logged_out = True
        return "BYE", [b"logout"]


class MailSyncTest(unittest.TestCase):
    def setUp(self):
        self.td = tempfile.TemporaryDirectory()
        self.root = Path(self.td.name)
        self.mail_dir = self.root / "mail"
        self.ledger_data = self.root / "ledger_data"
        self.ledger_data.mkdir(parents=True, exist_ok=True)

        self._patches = [
            mock.patch.dict(os.environ, {"PRISVEST_MAIL_DIR": str(self.mail_dir)}),
            mock.patch.object(ledger, "DATA", self.ledger_data),
            mock.patch.object(ledger, "BASE", self.root),
            mock.patch.object(ledger, "RULES_PATH", ROOT / "rules.example.json"),
            mock.patch.object(ledger, "_MONTH_CACHE", {}),
            mock.patch.object(mail_sync, "dpapi_encrypt", side_effect=lambda s: "ENC:" + base64.b64encode(s.encode()).decode()),
            mock.patch.object(mail_sync, "dpapi_decrypt", side_effect=lambda s: base64.b64decode(s[4:].encode()).decode() if s.startswith("ENC:") else ""),
        ]
        for p in self._patches:
            p.start()

    def tearDown(self):
        for p in reversed(self._patches):
            p.stop()
        self.td.cleanup()

    def test_config_save_mask_and_163_id_flag(self):
        saved = mail_sync.save_config({
            "enabled": True,
            "provider": "163",
            "email": "bills@163.com",
            "auth_code": "MYSECRET163",
            "lookback_days": 45,
        })
        self.assertTrue(saved["enabled"])
        self.assertTrue(saved["has_secret"])
        self.assertTrue(saved["send_imap_id"])
        self.assertEqual(saved["imap_host"], "imap.163.com")
        self.assertNotIn("secret_dpapi", saved)
        self.assertNotIn("MYSECRET163", str(saved))
        raw_disk = mail_sync.config_path().read_text(encoding="utf-8")
        self.assertNotIn("MYSECRET163", raw_disk)

    def test_connection_sends_netease_id_and_readonly(self):
        mail_sync.save_config({
            "enabled": True,
            "provider": "163",
            "email": "bills@163.com",
            "auth_code": "AUTH123",
        })
        fake = FakeIMAP({"1": b"From: a@b.com\r\nSubject: hi\r\n\r\nhello"})
        with mock.patch.object(mail_sync, "_create_imap_client", return_value=fake):
            res = mail_sync.test_connection()
        self.assertTrue(res["ok"])
        self.assertEqual(res["inbox_count"], 1)
        self.assertEqual(fake.selected, ("INBOX", True))
        self.assertTrue(any(cmd == "ID" for cmd, _ in fake.commands))

    def test_connection_unsafe_login_error_code(self):
        mail_sync.save_config({
            "enabled": True,
            "provider": "163",
            "email": "bills@163.com",
            "auth_code": "AUTH123",
        })
        fake = FakeIMAP({}, fail_select="Unsafe Login. Please contact kefu@188.com")
        with mock.patch.object(mail_sync, "_create_imap_client", return_value=fake):
            with self.assertRaises(mail_sync.MailSyncError) as ctx:
                mail_sync.test_connection()
        self.assertEqual(ctx.exception.code, "unsafe_login")

    def test_sync_check_only_and_full_routing_and_unlock(self):
        mail_sync.save_config({
            "enabled": True,
            "provider": "qq",
            "email": "bills@qq.com",
            "auth_code": "QQAUTH",
            "check_on_startup": True,
        })
        m1 = _build_email_bytes(
            "service@mail.alipay.com", "支付宝交易流水明细", "<m1@alipay.com>",
            attachments=[("alipay_202612.csv", ALIPAY_SAMPLE_CSV.encode("utf-8"))],
        )
        m2 = _build_email_bytes(
            "wechatpay@tencent.com", "微信支付交易明细证明", "<m2@tenpay.com>",
            attachments=[("招商银行202612.pdf", _make_encrypted_pdf_bytes("888888"))],
        )
        m3 = _build_email_bytes(
            "bill@cmbchina.com", "招商银行12月电子账单", "<m3@cmb.com>",
            body_text="请登录网银页面下载本期电子账单",
        )
        m4 = _build_email_bytes(
            "service@mail.alipay.com", "支付宝登录验证码", "<m4@alipay.com>",
            body_text="您的验证码是 123456",
        )
        fake = FakeIMAP({"1": m1, "2": m2, "3": m3, "4": m4})

        with mock.patch.object(mail_sync, "_create_imap_client", return_value=fake):
            chk = mail_sync.sync_mailbox(mode="check_only")
        self.assertTrue(chk["ok"])
        self.assertEqual(chk["new_candidates"], 3)
        self.assertEqual(fake.fetched_full_uids, [])

        with mock.patch.object(mail_sync, "_create_imap_client", return_value=fake):
            rep = mail_sync.sync_mailbox(mode="full")
        self.assertTrue(rep["ok"])
        self.assertEqual(rep["auto_imported"]["added"], 1)
        self.assertEqual(rep["pending_count"], 2)

        pend = mail_sync.get_pending_items()["items"]
        by_status = {p["status"]: p for p in pend}
        self.assertIn("need_password", by_status)
        self.assertIn("link_only", by_status)

        enc_item = by_status["need_password"]
        staged_file = mail_sync.mail_base_dir() / enc_item["staged_path"]
        self.assertTrue(staged_file.exists())

        fake2 = FakeIMAP({"1": m1, "2": m2, "3": m3, "4": m4})
        with mock.patch.object(mail_sync, "_create_imap_client", return_value=fake2):
            rep2 = mail_sync.sync_mailbox(mode="full")
        self.assertEqual(rep2["matched_emails"], 0)
        self.assertEqual(fake2.fetched_full_uids, [])

        with self.assertRaises(mail_sync.MailSyncError) as ctx_bad:
            mail_sync.unlock_pending(enc_item["id"], "000000")
        self.assertEqual(ctx_bad.exception.code, "wrong_password")
        self.assertTrue(staged_file.exists())

        un = mail_sync.unlock_pending(enc_item["id"], "888888")
        self.assertTrue(un["ok"])
        self.assertEqual(un["pending_count"], 1)
        self.assertFalse(staged_file.exists())

        dis = mail_sync.dismiss_pending(by_status["link_only"]["id"])
        self.assertEqual(dis["pending_count"], 0)

        mail_sync.clear_config()
        self.assertFalse(mail_sync.config_path().exists())
        self.assertFalse(mail_sync.state_path().exists())

    def test_multi_account_seen_isolation_and_remove_cleanup(self):
        acc_a = mail_sync.save_config({
            "provider": "qq",
            "email": "a@qq.com",
            "auth_code": "AUTHA",
        })["saved_account"]
        acc_b = mail_sync.save_config({
            "provider": "163",
            "email": "b@163.com",
            "auth_code": "AUTHB",
        })["saved_account"]

        shared_msg = _build_email_bytes(
            "bill@cmbchina.com", "招商银行12月电子账单", "<shared-bill@cmb.com>",
            body_text="请登录网银页面下载本期电子账单",
        )
        with mock.patch.object(mail_sync, "_create_imap_client", side_effect=lambda *a, **kw: FakeIMAP({"1": shared_msg})):
            rep_a = mail_sync.sync_mailbox(mode="full", account_id=acc_a["id"])
            rep_b = mail_sync.sync_mailbox(mode="full", account_id=acc_b["id"])

        self.assertEqual(rep_a["matched_emails"], 1)
        self.assertEqual(rep_b["matched_emails"], 1)
        pend = mail_sync.get_pending_items()
        self.assertEqual(pend["pending_count"], 2)
        self.assertIn(acc_a["id"], pend["account_sync_at"])
        self.assertIn(acc_b["id"], pend["account_sync_at"])

        # 忽略 A 邮箱的账单后移除 A，验证 B 的待处理与同步时间不受影响，且 A 的 seen_messages 已被清理
        item_a = next(x for x in pend["items"] if x["account_id"] == acc_a["id"])
        mail_sync.dismiss_pending(item_a["id"])
        mail_sync.remove_account(acc_a["id"])

        after_rm = mail_sync.get_pending_items()
        self.assertEqual(after_rm["pending_count"], 1)
        self.assertEqual(after_rm["items"][0]["account_id"], acc_b["id"])
        self.assertEqual(len(after_rm["dismissed"]), 0)
        self.assertNotIn(acc_a["id"], after_rm["account_sync_at"])
        self.assertIn(acc_b["id"], after_rm["account_sync_at"])

        # 重新绑定 A 邮箱，之前看过的邮件应能重新拉取，而 B 邮箱的同一封邮件仍被去重
        acc_a2 = mail_sync.save_config({
            "provider": "qq",
            "email": "a@qq.com",
            "auth_code": "AUTHA2",
        })["saved_account"]
        with mock.patch.object(mail_sync, "_create_imap_client", side_effect=lambda *a, **kw: FakeIMAP({"1": shared_msg})):
            rep_a2 = mail_sync.sync_mailbox(mode="full", account_id=acc_a2["id"])
            rep_b2 = mail_sync.sync_mailbox(mode="full", account_id=acc_b["id"])
        self.assertEqual(rep_a2["matched_emails"], 1)
        self.assertEqual(rep_b2["matched_emails"], 0)

    def test_dismissed_per_account_cap_and_legacy_count(self):
        acc_a = mail_sync.save_config({
            "provider": "qq",
            "email": "a@qq.com",
            "auth_code": "AUTHA",
        })["saved_account"]
        acc_b = mail_sync.save_config({
            "provider": "163",
            "email": "b@163.com",
            "auth_code": "AUTHB",
        })["saved_account"]

        st = mail_sync.load_state()
        for i in range(55):
            mid = f"<a-{i}@cmb.com>"
            st["dismissed"].append({
                "id": f"da_{i}",
                "message_id": mid,
                "account_id": acc_a["id"],
                "account_email": acc_a["email"],
                "subject": f"A账单{i}",
                "mail_date": f"2026-12-{(i % 28) + 1:02d}",
                "dismissed_at": f"2026-12-22T10:{i:02d}:00" if i < 60 else "2026-12-22T11:00:00",
                "status": "link_only",
            })
            st["seen_messages"][mail_sync._seen_key(acc_a["id"], mid)] = {
                "seen_at": "2026-12-22T10:00:00",
                "outcome": "dismissed",
                "account_id": acc_a["id"],
                "account_email": acc_a["email"],
                "has_summary": True,
            }
        # B 邮箱有 2 条更早日期的忽略记录，不应被 A 的 55 条挤掉
        for i in range(2):
            mid = f"<b-{i}@cmb.com>"
            st["dismissed"].append({
                "id": f"db_{i}",
                "message_id": mid,
                "account_id": acc_b["id"],
                "account_email": acc_b["email"],
                "subject": f"B账单{i}",
                "mail_date": "2026-11-01",
                "dismissed_at": "2026-11-01T10:00:00",
                "status": "link_only",
            })
            st["seen_messages"][mail_sync._seen_key(acc_b["id"], mid)] = {
                "seen_at": "2026-12-22T10:00:00",
                "outcome": "dismissed",
                "account_id": acc_b["id"],
                "account_email": acc_b["email"],
                "has_summary": True,
            }
        mail_sync.save_state(st)

        pend = mail_sync.get_pending_items()
        a_dis = [d for d in pend["dismissed"] if d["account_id"] == acc_a["id"]]
        b_dis = [d for d in pend["dismissed"] if d["account_id"] == acc_b["id"]]
        self.assertEqual(len(a_dis), 50)
        self.assertEqual(len(b_dis), 2)
        self.assertEqual(pend["legacy_dismissed_count"], 0)

        # 写入 1 条真正没有 has_summary 的旧版忽略记录，应被准确计入 legacy_dismissed_count
        st2 = mail_sync.load_state()
        st2["seen_messages"]["<legacy-old@cmb.com>"] = {
            "seen_at": "2026-12-20T10:00:00",
            "outcome": "dismissed",
        }
        mail_sync.save_state(st2)
        pend2 = mail_sync.get_pending_items()
        self.assertEqual(pend2["legacy_dismissed_count"], 1)

    def test_restore_dismissed_link_and_encrypted(self):
        mail_sync.save_config({
            "provider": "qq",
            "email": "bills@qq.com",
            "auth_code": "QQAUTH",
        })
        m_enc = _build_email_bytes(
            "wechatpay@tencent.com", "微信支付交易明细证明", "<enc1@tenpay.com>",
            attachments=[("招商银行202612.pdf", _make_encrypted_pdf_bytes("666666"))],
        )
        m_link = _build_email_bytes(
            "bill@cmbchina.com", "招商银行12月电子账单", "<link1@cmb.com>",
            body_text="请登录网银页面下载本期电子账单",
        )
        with mock.patch.object(mail_sync, "_create_imap_client", side_effect=lambda *a, **kw: FakeIMAP({"1": m_enc, "2": m_link})):
            mail_sync.sync_mailbox(mode="full")

        pend = mail_sync.get_pending_items()["items"]
        for it in pend:
            mail_sync.dismiss_pending(it["id"])
        after_dis = mail_sync.get_pending_items()
        self.assertEqual(after_dis["pending_count"], 0)
        self.assertEqual(len(after_dis["dismissed"]), 2)
        self.assertEqual(after_dis["legacy_dismissed_count"], 0)

        dis_link = next(d for d in after_dis["dismissed"] if d["status"] == "link_only")
        dis_enc = next(d for d in after_dis["dismissed"] if d["status"] == "need_password")

        r1 = mail_sync.restore_dismissed(dis_link["id"])
        self.assertEqual(r1["restored"], 1)
        self.assertFalse(r1["refetched"])

        with mock.patch.object(mail_sync, "_create_imap_client", side_effect=lambda *a, **kw: FakeIMAP({"1": m_enc, "2": m_link})):
            r2 = mail_sync.restore_dismissed(dis_enc["id"])
        self.assertEqual(r2["restored"], 1)
        self.assertTrue(r2["refetched"])
        self.assertEqual(mail_sync.get_pending_items()["pending_count"], 2)

    def test_edit_account_and_remember_sender_password_auto_unlock(self):
        saved = mail_sync.save_config({
            "provider": "qq",
            "email": "bills@qq.com",
            "auth_code": "QQAUTH",
            "lookback_days": 30,
            "check_on_startup": True,
        })
        acc_id = saved["accounts"][0]["id"]

        # 编辑已绑定邮箱：授权码留空时应保留原 DPAPI 密文，其余字段就地更新
        edited = mail_sync.save_config({
            "id": acc_id,
            "provider": "qq",
            "email": "bills@qq.com",
            "auth_code": "",
            "lookback_days": 60,
            "check_on_startup": False,
        })
        self.assertEqual(len(edited["accounts"]), 1)
        self.assertEqual(edited["accounts"][0]["id"], acc_id)
        self.assertEqual(edited["accounts"][0]["lookback_days"], 60)
        self.assertFalse(edited["accounts"][0]["check_on_startup"])
        raw_cfg = mail_sync.load_config(mask_secret=False)
        self.assertEqual(
            mail_sync.dpapi_decrypt(raw_cfg["accounts"][0]["secret_dpapi"]),
            "QQAUTH",
        )

        # 第一次收到加密账单 -> 待输入密码
        m_enc1 = _build_email_bytes(
            "招商银行 <bill@cmbchina.com>", "招商银行12月电子账单", "<cmb-enc-1@cmb.com>",
            attachments=[("招商银行202612.pdf", _make_encrypted_pdf_bytes("666666"))],
        )
        with mock.patch.object(mail_sync, "_create_imap_client", side_effect=lambda *a, **kw: FakeIMAP({"1": m_enc1})):
            mail_sync.sync_mailbox(mode="full")
        pend1 = mail_sync.get_pending_items()["items"]
        self.assertEqual(len(pend1), 1)
        self.assertEqual(pend1[0]["status"], "need_password")

        # 解锁并勾选记住发件人密码（DPAPI 加密保存，脱敏返回不含明文）
        un = mail_sync.unlock_pending(pend1[0]["id"], "666666", remember_password=True)
        self.assertTrue(un["ok"])
        self.assertTrue(un["password_saved"])
        masked_cfg = mail_sync.load_config(mask_secret=True)
        self.assertEqual(len(masked_cfg["saved_passwords"]), 1)
        self.assertEqual(masked_cfg["saved_passwords"][0]["sender"], "bill@cmbchina.com")
        self.assertNotIn("666666", json.dumps(masked_cfg, ensure_ascii=False))

        # 同一发件人再次发来同密码加密账单 -> 自动解密入库，不进入待处理
        m_enc2 = _build_email_bytes(
            "bill@cmbchina.com", "招商银行1月电子账单", "<cmb-enc-2@cmb.com>",
            attachments=[("招商银行202701.pdf", _make_encrypted_pdf_bytes("666666"))],
        )
        with mock.patch.object(mail_sync, "_create_imap_client", side_effect=lambda *a, **kw: FakeIMAP({"1": m_enc1, "2": m_enc2})):
            rep2 = mail_sync.sync_mailbox(mode="full")
        self.assertEqual(rep2["auto_imported"]["auto_unlocked"], 1)
        self.assertEqual(mail_sync.get_pending_items()["pending_count"], 0)

        # 若发件人更换了密码 -> 自动解密失败时安全回退到待输入密码
        m_enc3 = _build_email_bytes(
            "bill@cmbchina.com", "招商银行2月电子账单", "<cmb-enc-3@cmb.com>",
            attachments=[("招商银行202702.pdf", _make_encrypted_pdf_bytes("999999"))],
        )
        with mock.patch.object(mail_sync, "_create_imap_client", side_effect=lambda *a, **kw: FakeIMAP({"1": m_enc1, "2": m_enc2, "3": m_enc3})):
            rep3 = mail_sync.sync_mailbox(mode="full")
        self.assertEqual(rep3["auto_imported"]["auto_unlocked"], 0)
        self.assertEqual(mail_sync.get_pending_items()["pending_count"], 1)

        # 删除已记住的发件人密码
        rm = mail_sync.delete_saved_password("bill@cmbchina.com")
        self.assertTrue(rm["ok"])
        self.assertTrue(rm["removed"])
        self.assertEqual(rm["saved_passwords"], [])

    def test_unlock_pending_blocks_remember_password_for_wechat_and_alipay(self):
        mail_sync.save_config({
            "provider": "qq",
            "email": "bills@qq.com",
            "auth_code": "QQAUTH",
        })
        m_wx = _build_email_bytes(
            "微信支付 <wechatpay@tencent.com>", "微信支付交易明细证明", "<wx-rand@tenpay.com>",
            attachments=[("微信支付账单202612.pdf", _make_encrypted_pdf_bytes("123456"))],
        )
        m_ali = _build_email_bytes(
            "service@alipay.com", "支付宝交易流水证明", "<ali-rand@alipay.com>",
            attachments=[("支付宝账单202612.pdf", _make_encrypted_pdf_bytes("654321"))],
        )
        m_bank = _build_email_bytes(
            "招商银行 <bill@cmbchina.com>", "招商银行12月电子账单", "<cmb-fixed@cmb.com>",
            attachments=[("招商银行202612.pdf", _make_encrypted_pdf_bytes("888888"))],
        )
        with mock.patch.object(mail_sync, "_create_imap_client", side_effect=lambda *a, **kw: FakeIMAP({"1": m_wx, "2": m_ali, "3": m_bank})):
            mail_sync.sync_mailbox(mode="full")

        pend = mail_sync.get_pending_items()["items"]
        self.assertEqual(len(pend), 3)
        by_hint = {it["platform_hint"]: it for it in pend}

        # 微信支付 / 支付宝随机密码：即使传入 remember_password=True 也不落盘记住
        un_wx = mail_sync.unlock_pending(by_hint["微信支付"]["id"], "123456", remember_password=True)
        self.assertTrue(un_wx["ok"])
        self.assertFalse(un_wx["password_saved"])
        un_ali = mail_sync.unlock_pending(by_hint["支付宝"]["id"], "654321", remember_password=True)
        self.assertTrue(un_ali["ok"])
        self.assertFalse(un_ali["password_saved"])
        self.assertEqual(mail_sync.load_config(mask_secret=True)["saved_passwords"], [])

        # 银行固定密码：允许记住
        un_bank = mail_sync.unlock_pending(by_hint["招商银行"]["id"], "888888", remember_password=True)
        self.assertTrue(un_bank["ok"])
        self.assertTrue(un_bank["password_saved"])
        saved_pws = mail_sync.load_config(mask_secret=True)["saved_passwords"]
        self.assertEqual(len(saved_pws), 1)
        self.assertEqual(saved_pws[0]["sender"], "bill@cmbchina.com")

    def test_imap_ssl_enforces_cert_verification(self):
        import imaplib
        import ssl

        with mock.patch.object(imaplib, "IMAP4_SSL") as mock_ssl:
            mail_sync._create_imap_client("imap.qq.com", 993, use_ssl=True, timeout=10)
            self.assertEqual(mock_ssl.call_count, 1)
            _, kw = mock_ssl.call_args
            ctx = kw.get("ssl_context")
            self.assertIsNotNone(ctx)
            self.assertEqual(ctx.verify_mode, ssl.CERT_REQUIRED)
            self.assertTrue(ctx.check_hostname)

        with self.assertRaises(mail_sync.MailSyncError) as ctx_plain:
            mail_sync._create_imap_client("imap.qq.com", 143, use_ssl=False, timeout=10)
        self.assertEqual(ctx_plain.exception.code, "insecure_transport")

        with self.assertRaises(mail_sync.MailSyncError) as ctx_folder:
            mail_sync._connect_imap(
                {"imap_host": "imap.qq.com", "imap_port": 993, "email": "a@qq.com", "folder": "INBOX\r\nLOGOUT"},
                "SECRET",
            )
        self.assertEqual(ctx_folder.exception.code, "invalid_config")

    def test_remove_last_account_keeps_sender_passwords_and_restore_dismissed_rollback(self):
        saved = mail_sync.save_config({
            "provider": "qq",
            "email": "solo@qq.com",
            "auth_code": "QQAUTH",
        })
        acc_id = saved["accounts"][0]["id"]
        mail_sync.save_sender_password("bill@cmbchina.com", "888888", label="招行")
        mail_sync.remove_account(acc_id)
        self.assertTrue(mail_sync.config_path().exists())
        cfg_after = mail_sync.load_config(mask_secret=True)
        self.assertEqual(cfg_after["accounts"], [])
        self.assertEqual(len(cfg_after["saved_passwords"]), 1)

        with self.assertRaises(mail_sync.MailSyncError) as ctx_b64:
            _REAL_DPAPI_DECRYPT("!!!not-base64!!!")
        self.assertEqual(ctx_b64.exception.code, "dpapi_failed")

        # Staged path traversal blocked
        st = mail_sync.load_state()
        st["pending"].append({
            "id": "m_evil",
            "status": "need_password",
            "filename": "config.json",
            "staged_path": "../config.json",
        })
        st["dismissed"].append({
            "id": "d_enc",
            "message_id": "<enc-retry@cmb.com>",
            "account_id": acc_id,
            "account_email": "solo@qq.com",
            "status": "need_password",
            "mail_date": "2026-12-15",
        })
        mail_sync.save_state(st)
        with self.assertRaises(mail_sync.MailSyncError) as ctx_trav:
            mail_sync.unlock_pending("m_evil", "123456")
        self.assertEqual(ctx_trav.exception.code, "invalid_state")

        with mock.patch.object(mail_sync, "sync_mailbox", side_effect=mail_sync.MailSyncError("network_error", "offline")):
            with self.assertRaises(mail_sync.MailSyncError):
                mail_sync.restore_dismissed("d_enc")
        self.assertEqual(len(mail_sync.load_state()["dismissed"]), 1)

    def test_auto_imported_includes_rematched_count(self):
        mail_sync.save_config({"provider": "qq", "email": "rm@qq.com", "auth_code": "AUTH"})
        m_ali = _build_email_bytes(
            "service@alipay.com", "支付宝交易流水", "<rm-ali@alipay.com>",
            attachments=[("支付宝.csv", ALIPAY_SAMPLE_CSV.encode("utf-8-sig"))],
        )
        with mock.patch.object(mail_sync, "_create_imap_client", side_effect=lambda *a, **kw: FakeIMAP({"1": m_ali})):
            res = mail_sync.sync_mailbox(mode="full")
        self.assertIn("rematched", res["auto_imported"])

    def test_owner_pdf_probe_filename_sanitize_and_imap_crlf_quote(self):
        import io
        from pypdf import PdfWriter

        w = PdfWriter()
        w.add_blank_page(width=200, height=200)
        w.encrypt(user_password="", owner_password="owner_only")
        with tempfile.TemporaryDirectory() as td_pdf:
            p_pdf = Path(td_pdf) / "owner_only.pdf"
            buf = io.BytesIO()
            w.write(buf)
            p_pdf.write_bytes(buf.getvalue())
            self.assertFalse(mail_sync._probe_encryption(p_pdf))

        class _FakePart:
            def __init__(self, fn):
                self._fn = fn
            def get_filename(self):
                return self._fn

        self.assertTrue(mail_sync._decode_filename(_FakePart("CON.csv")).startswith("_"))
        self.assertLessEqual(len(mail_sync._decode_filename(_FakePart("a" * 180 + ".csv"))), 120)

        with self.assertRaises(mail_sync.MailSyncError) as ctx_em:
            mail_sync._normalize_config_patch({}, {"provider": "custom", "email": "a@b.com\r\nLOGOUT", "imap_host": "imap.example.com"})
        self.assertEqual(ctx_em.exception.code, "invalid_config")

        fake = FakeIMAP({})
        with mock.patch.object(mail_sync, "_create_imap_client", return_value=fake):
            mail_sync._connect_imap(
                {"imap_host": "imap.gmail.com", "imap_port": 993, "email": "u@gmail.com", "folder": "[Gmail]/All Mail"},
                "SECRET",
            )
        self.assertEqual(fake.selected, ('"[Gmail]/All Mail"', True))

    def test_outlook_icloud_presets_and_english_mail_keywords(self):
        for pid in ("outlook", "icloud"):
            self.assertIn(pid, mail_sync.PROVIDER_PRESETS)
            p = mail_sync.PROVIDER_PRESETS[pid]
            self.assertEqual(p["imap_port"], 993)
            self.assertTrue(p["use_ssl"])
        self.assertTrue(mail_sync._is_bill_candidate("statements@chase.com", "Monthly Statement"))
        self.assertFalse(mail_sync._is_bill_candidate("security@chase.com", "Your verification code"))


if __name__ == "__main__":
    unittest.main()
