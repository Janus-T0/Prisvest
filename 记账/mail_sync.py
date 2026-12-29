# -*- coding: utf-8 -*-
"""本地只读 IMAP 邮箱账单同步模块。

设计原则：
- 纯本机直连邮箱（imaplib），零中转服务器；
- 授权码经 Windows DPAPI 加密后存放在 %LOCALAPPDATA%\\FinanceModel\\mail\\，不落明文、不进项目同步目录；
- 全程只读模式（readonly=True + BODY.PEEK），不删邮件、不改未读状态；
- 仅按日期拉取邮件头做本地过滤，未加密账单自动入库，加密账单暂存等待用户输入密码，纯链接邮件仅提示手动下载。
"""
import base64
import binascii
import ctypes
import email
import hashlib
import imaplib
import json
import os
import re
import shutil
import socket
import ssl
import tempfile
import threading
import time
import uuid
import zipfile
from datetime import date, datetime, timedelta
from email.header import decode_header
from email.utils import parseaddr, parsedate_to_datetime
from pathlib import Path

import importers
import ledger

MAX_ATTACHMENT_BYTES = 50 * 1024 * 1024  # 50MB，与 importers.py 上限一致
MAX_MAIL_BYTES = MAX_ATTACHMENT_BYTES + 10 * 1024 * 1024  # 60MB，含 MIME 编码开销
ALLOWED_EXTS = (".zip", ".pdf", ".xlsx", ".csv")
SEEN_RETENTION_DAYS = 180
DEFAULT_LOOKBACK_DAYS = 35
DEFAULT_TIMEOUT = 15

_MONTH_ABBR = ("Jan", "Feb", "Mar", "Apr", "May", "Jun",
               "Jul", "Aug", "Sep", "Oct", "Nov", "Dec")

PROVIDER_PRESETS = {
    "qq": {
        "id": "qq",
        "name": "QQ 邮箱",
        "email_suffix": "@qq.com",
        "imap_host": "imap.qq.com",
        "imap_port": 993,
        "use_ssl": True,
        "send_imap_id": False,
        "guide": [
            "登录网页版 QQ 邮箱，进入「设置 → 账号与安全 → 安全设置」。",
            "找到「POP3/IMAP/SMTP/Exchange/CardDAV 服务」，开启「IMAP/SMTP 服务」。",
            "按提示完成验证后，复制生成的 16 位授权码填入上方（不要填 QQ 登录密码）。",
        ],
    },
    "163": {
        "id": "163",
        "name": "网易 163 邮箱",
        "email_suffix": "@163.com",
        "imap_host": "imap.163.com",
        "imap_port": 993,
        "use_ssl": True,
        "send_imap_id": True,
        "guide": [
            "登录网页版 163 邮箱，进入「设置 → POP3/SMTP/IMAP」。",
            "开启「IMAP/SMTP 服务」并完成手机安全验证。",
            "点击「新增授权密码」，复制生成的授权码填入上方。",
        ],
    },
    "126": {
        "id": "126",
        "name": "网易 126 邮箱",
        "email_suffix": "@126.com",
        "imap_host": "imap.126.com",
        "imap_port": 993,
        "use_ssl": True,
        "send_imap_id": True,
        "guide": [
            "登录网页版 126 邮箱，进入「设置 → POP3/SMTP/IMAP」。",
            "开启「IMAP/SMTP 服务」并完成手机安全验证。",
            "点击「新增授权密码」，复制生成的授权码填入上方。",
        ],
    },
    "gmail": {
        "id": "gmail",
        "name": "Gmail",
        "email_suffix": "@gmail.com",
        "imap_host": "imap.gmail.com",
        "imap_port": 993,
        "use_ssl": True,
        "send_imap_id": False,
        "guide": [
            "打开 Google 账号安全设置，确认已开启「两步验证」。",
            "搜索并进入「应用专用密码（App passwords）」。",
            "新建一个名为 Prisvest 的应用专用密码，将 16 位密码填入上方。",
        ],
    },
    "outlook": {
        "id": "outlook",
        "name": "Outlook / Hotmail",
        "email_suffix": "@outlook.com",
        "imap_host": "outlook.office365.com",
        "imap_port": 993,
        "use_ssl": True,
        "send_imap_id": False,
        "guide": [
            "登录 Microsoft 账号安全设置，确认已开启双重验证。",
            "在「高级安全选项」中创建「应用密码（App password）」（若个人账号强制 OAuth2 禁用应用密码，请改用手动导入账单）。",
            "将生成的应用密码填入上方（IMAP 服务器：outlook.office365.com，端口 993）。",
        ],
    },
    "icloud": {
        "id": "icloud",
        "name": "iCloud Mail",
        "email_suffix": "@icloud.com",
        "imap_host": "imap.mail.me.com",
        "imap_port": 993,
        "use_ssl": True,
        "send_imap_id": False,
        "guide": [
            "登录 Apple ID 管理页面（account.apple.com），确认已开启「双重认证」。",
            "在「登录与安全性 → App 专用密码」中生成一个名为 Prisvest 的密码。",
            "填入完整的 @icloud.com 邮箱及该 App 专用密码（IMAP 服务器：imap.mail.me.com，端口 993）。",
        ],
    },
    "custom": {
        "id": "custom",
        "name": "自定义 IMAP",
        "email_suffix": "",
        "imap_host": "",
        "imap_port": 993,
        "use_ssl": True,
        "send_imap_id": False,
        "guide": [
            "在邮箱网页端设置中开启 IMAP 服务并获取客户端授权码。",
            "填写服务商提供的 IMAP 服务器域名与 SSL 端口（通常为 993）。",
            "建议优先使用专门接收账单的副邮箱。",
        ],
    },
}

_SUBJECT_KEYWORDS = (
    "微信支付", "支付宝", "交易流水", "交易明细", "对账单", "电子账单",
    "信用卡账单", "月结单", "账单明细", "账户明细", "流水明细", "收支明细",
    "账单", "statement", "bill",
    "e-statement", "account statement", "credit card statement",
    "bank statement", "monthly statement", "transaction history", "invoice",
)

_SENDER_KEYWORDS = (
    "wechatpay", "tenpay", "alipay", "cmbchina", "icbc", "ccb",
    "boc", "abchina", "bankcomm", "spdb", "cib", "citicbank",
    "pingan", "cebbank", "cmbc", "cgbchina", "hxb", "psbc",
    "chase", "bankofamerica", "citibank", "citi.com", "hsbc", "dbs.com",
    "amex", "americanexpress", "capitalone", "wellsfargo", "barclays",
    "wise.com", "revolut", "monzo", "paypal", "stripe",
    "standardchartered", "ocbc", "uob",
)

_NOISE_KEYWORDS = (
    "验证码", "登录提醒", "安全提醒", "密码重置", "动态密码",
    "verification code", "security alert", "sign-in", "password reset", "one-time", "otp",
)

_STATE_LOCK = threading.RLock()
_SYNC_LOCK = threading.Lock()


class MailSyncError(RuntimeError):
    def __init__(self, code, message):
        super().__init__(message)
        self.code = code
        self.message = message


# ---------------- 目录与原子存取 ----------------

def mail_base_dir():
    """纯本机目录：%LOCALAPPDATA%\\FinanceModel\\mail（支持 PRISVEST_MAIL_DIR 覆盖以便测试）。"""
    override = os.environ.get("PRISVEST_MAIL_DIR")
    if override:
        return Path(override)
    local = os.environ.get("LOCALAPPDATA") or str(Path.home() / "AppData" / "Local")
    return Path(local) / "FinanceModel" / "mail"


def config_path():
    return mail_base_dir() / "config.json"


def state_path():
    return mail_base_dir() / "state.json"


def staging_dir():
    return mail_base_dir() / "staging"


def _replace_with_retry(src, dst, retries=5, delay=0.05):
    for i in range(retries):
        try:
            os.replace(src, dst)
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


def _atomic_write_json(path, obj):
    try:
        import safeio
        safeio.atomic_write_json(path, obj, indent=2, ensure_ascii=False, backup=False)
        return
    except ImportError:
        pass
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    raw = json.dumps(obj, ensure_ascii=False, indent=2)
    with _file_lock_ctx(path):
        fd, tmp_name = tempfile.mkstemp(prefix=path.name + ".", suffix=".tmp", dir=str(path.parent))
        try:
            with os.fdopen(fd, "w", encoding="utf-8", newline="\n") as f:
                f.write(raw)
                f.flush()
                os.fsync(f.fileno())
            _replace_with_retry(tmp_name, path)
        except Exception:
            try:
                os.unlink(tmp_name)
            except OSError:
                pass
            raise


def _read_json(path, default):
    path = Path(path)
    if not path.exists():
        return default
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except Exception:
        return default


def _probe_encryption(path):
    """快速探测 ZIP / PDF 是否加密，不执行完整解析。"""
    p = Path(path)
    suffix = p.suffix.lower()
    if suffix == ".zip":
        try:
            with zipfile.ZipFile(p, "r") as z:
                return any(bool(i.flag_bits & 0x1) for i in z.infolist() if not i.is_dir())
        except Exception:
            return False
    if suffix == ".pdf":
        try:
            from pypdf import PdfReader
            reader = PdfReader(str(p))
            if not reader.is_encrypted:
                return False
            try:
                return not bool(reader.decrypt(""))
            except Exception:
                return True
        except Exception:
            return False
    return False


# ---------------- Windows DPAPI 凭据加密 ----------------

class _DATA_BLOB(ctypes.Structure):
    _fields_ = [("cbData", ctypes.c_uint32), ("pbData", ctypes.POINTER(ctypes.c_char))]


def _win_dpapi_funcs():
    crypt32 = ctypes.windll.crypt32
    kernel32 = ctypes.windll.kernel32
    blob_ptr = ctypes.POINTER(_DATA_BLOB)

    crypt32.CryptProtectData.argtypes = [
        blob_ptr, ctypes.c_wchar_p, blob_ptr, ctypes.c_void_p,
        ctypes.c_void_p, ctypes.c_uint32, blob_ptr,
    ]
    crypt32.CryptProtectData.restype = ctypes.c_int

    crypt32.CryptUnprotectData.argtypes = [
        blob_ptr, ctypes.POINTER(ctypes.c_wchar_p), blob_ptr, ctypes.c_void_p,
        ctypes.c_void_p, ctypes.c_uint32, blob_ptr,
    ]
    crypt32.CryptUnprotectData.restype = ctypes.c_int

    kernel32.LocalFree.argtypes = [ctypes.c_void_p]
    kernel32.LocalFree.restype = ctypes.c_void_p
    return crypt32, kernel32


def dpapi_encrypt(plaintext):
    """使用 Windows DPAPI（仅当前本机用户可解）加密授权码，返回 Base64 字符串。"""
    if plaintext is None or plaintext == "":
        return ""
    if os.name != "nt":
        raise MailSyncError("dpapi_unsupported", "当前系统不支持 Windows DPAPI 凭据加密")
    raw = str(plaintext).encode("utf-8")
    in_buf = ctypes.create_string_buffer(raw, len(raw))
    in_blob = _DATA_BLOB(len(raw), ctypes.cast(in_buf, ctypes.POINTER(ctypes.c_char)))
    out_blob = _DATA_BLOB()
    crypt32, kernel32 = _win_dpapi_funcs()
    CRYPTPROTECT_UI_FORBIDDEN = 0x1
    ok = crypt32.CryptProtectData(
        ctypes.byref(in_blob), "PrisvestMailAuth", None, None, None,
        CRYPTPROTECT_UI_FORBIDDEN, ctypes.byref(out_blob),
    )
    if not ok:
        raise MailSyncError("dpapi_failed", "Windows DPAPI 加密授权码失败")
    try:
        data = ctypes.string_at(out_blob.pbData, out_blob.cbData)
        return base64.b64encode(data).decode("ascii")
    finally:
        if out_blob.pbData:
            kernel32.LocalFree(ctypes.cast(out_blob.pbData, ctypes.c_void_p))


def dpapi_decrypt(b64_text):
    """使用 Windows DPAPI 解密授权码，仅在内存中短暂持有。"""
    if not b64_text:
        return ""
    if os.name != "nt":
        raise MailSyncError("dpapi_unsupported", "当前系统不支持 Windows DPAPI 凭据解密")
    try:
        raw = base64.b64decode(str(b64_text).encode("ascii"), validate=True)
    except (ValueError, binascii.Error, UnicodeEncodeError) as e:
        raise MailSyncError("dpapi_failed", "授权码密文格式损坏，请重新填写授权码") from e
    in_buf = ctypes.create_string_buffer(raw, len(raw))
    in_blob = _DATA_BLOB(len(raw), ctypes.cast(in_buf, ctypes.POINTER(ctypes.c_char)))
    out_blob = _DATA_BLOB()
    crypt32, kernel32 = _win_dpapi_funcs()
    CRYPTPROTECT_UI_FORBIDDEN = 0x1
    ok = crypt32.CryptUnprotectData(
        ctypes.byref(in_blob), None, None, None, None,
        CRYPTPROTECT_UI_FORBIDDEN, ctypes.byref(out_blob),
    )
    if not ok:
        raise MailSyncError("dpapi_failed", "授权码解密失败，请重新填写授权码")
    try:
        data = ctypes.string_at(out_blob.pbData, out_blob.cbData)
        return data.decode("utf-8")
    finally:
        if out_blob.pbData:
            kernel32.LocalFree(ctypes.cast(out_blob.pbData, ctypes.c_void_p))


# ---------------- 配置与状态管理 ----------------

def _default_account():
    p = PROVIDER_PRESETS["qq"]
    return {
        "id": "acc_" + uuid.uuid4().hex[:8],
        "enabled": True,
        "provider": "qq",
        "email": "",
        "imap_host": p["imap_host"],
        "imap_port": p["imap_port"],
        "use_ssl": True,
        "send_imap_id": p["send_imap_id"],
        "secret_dpapi": "",
        "lookback_days": DEFAULT_LOOKBACK_DAYS,
        "check_on_startup": False,
        "folder": "INBOX",
        "updated_at": "",
    }


def _default_config():
    return {
        "version": 2,
        "accounts": [],
        "sender_passwords": {},
        "updated_at": "",
    }


def _default_state():
    return {
        "version": 1,
        "last_sync_at": "",
        "account_sync_at": {},
        "last_error": None,
        "seen_messages": {},
        "pending": [],
        "dismissed": [],
    }


def _mask_account(acc):
    prov = acc.get("provider") or "qq"
    preset = PROVIDER_PRESETS.get(prov) or PROVIDER_PRESETS["custom"]
    return {
        "id": acc.get("id") or "",
        "enabled": bool(acc.get("enabled", True)),
        "provider": prov,
        "provider_name": preset["name"],
        "email": acc.get("email") or "",
        "imap_host": acc.get("imap_host") or "",
        "imap_port": int(acc.get("imap_port") or 993),
        "use_ssl": bool(acc.get("use_ssl", True)),
        "send_imap_id": bool(acc.get("send_imap_id", False)),
        "lookback_days": int(acc.get("lookback_days") or DEFAULT_LOOKBACK_DAYS),
        "check_on_startup": bool(acc.get("check_on_startup", False)),
        "folder": acc.get("folder") or "INBOX",
        "has_secret": bool(acc.get("secret_dpapi")),
        "updated_at": acc.get("updated_at") or "",
    }


def _extract_sender_addr(sender_str):
    raw = str(sender_str or "").strip()
    if not raw:
        return ""
    _, addr = parseaddr(raw)
    return (addr or raw).strip().lower()


def _mask_sender_passwords(sp_map):
    out = []
    for addr, meta in sorted((sp_map or {}).items()):
        if isinstance(meta, dict) and meta.get("secret_dpapi"):
            out.append({
                "sender": addr,
                "label": meta.get("label") or addr,
                "updated_at": meta.get("updated_at") or "",
            })
    return out


def _mask_config(cfg):
    accounts = cfg.get("accounts") or []
    masked_accounts = [_mask_account(a) for a in accounts]
    active = [a for a in accounts if a.get("enabled", True) and a.get("secret_dpapi")]
    first = masked_accounts[0] if masked_accounts else _mask_account(_default_account())
    return {
        "enabled": bool(active),
        "accounts": masked_accounts,
        "saved_passwords": _mask_sender_passwords(cfg.get("sender_passwords")),
        "provider": first["provider"],
        "email": first["email"],
        "imap_host": first["imap_host"],
        "imap_port": first["imap_port"],
        "use_ssl": first["use_ssl"],
        "send_imap_id": first["send_imap_id"],
        "lookback_days": first["lookback_days"],
        "check_on_startup": any(a.get("check_on_startup") for a in active),
        "folder": first["folder"],
        "has_secret": bool(active),
        "updated_at": cfg.get("updated_at") or first["updated_at"] or "",
        "presets": list(PROVIDER_PRESETS.values()),
    }


def _stable_account_id(email_addr):
    em = (email_addr or "").strip().lower()
    if em:
        return "acc_" + hashlib.sha256(em.encode("utf-8")).hexdigest()[:8]
    return "acc_" + uuid.uuid4().hex[:8]


def load_config(mask_secret=True):
    with _STATE_LOCK:
        raw = _read_json(config_path(), {})
        cfg = _default_config()
        if isinstance(raw, dict):
            if isinstance(raw.get("sender_passwords"), dict):
                cfg["sender_passwords"] = {
                    str(k).strip().lower(): v
                    for k, v in raw["sender_passwords"].items()
                    if isinstance(v, dict) and v.get("secret_dpapi")
                }
            if isinstance(raw.get("accounts"), list):
                accs = []
                for a in raw["accounts"]:
                    if isinstance(a, dict) and (a.get("email") or a.get("secret_dpapi")):
                        base = _default_account()
                        base.update(a)
                        if not a.get("id"):
                            base["id"] = _stable_account_id(base.get("email"))
                        accs.append(base)
                cfg["accounts"] = accs
                cfg["updated_at"] = raw.get("updated_at") or ""
            elif raw.get("email") or raw.get("secret_dpapi"):
                # 自动兼容迁移 v1 单邮箱配置，使用基于邮箱的稳定 ID
                acc = _default_account()
                for k in acc:
                    if k in raw:
                        acc[k] = raw[k]
                if not raw.get("id"):
                    acc["id"] = _stable_account_id(acc.get("email"))
                cfg["accounts"] = [acc]
                cfg["updated_at"] = raw.get("updated_at") or ""
        return _mask_config(cfg) if mask_secret else cfg


def _normalize_config_patch(base, patch):
    cfg = dict(base)
    provider = str(patch.get("provider", cfg.get("provider", "qq"))).strip().lower()
    if provider not in PROVIDER_PRESETS:
        provider = "custom"
    cfg["provider"] = provider
    preset = PROVIDER_PRESETS[provider]

    if "enabled" in patch:
        cfg["enabled"] = bool(patch["enabled"])
    else:
        cfg["enabled"] = bool(cfg.get("enabled", True))
    if "email" in patch:
        em = str(patch["email"] or "").strip()
        if any(ch in em for ch in ("\r", "\n", "\x00")):
            raise MailSyncError("invalid_config", "邮箱地址包含非法字符")
        suf = preset.get("email_suffix") or ""
        if em and "@" not in em and suf:
            em = em + suf
        cfg["email"] = em

    if provider != "custom":
        cfg["imap_host"] = preset["imap_host"]
        cfg["imap_port"] = preset["imap_port"]
        cfg["use_ssl"] = preset["use_ssl"]
        cfg["send_imap_id"] = preset["send_imap_id"]
    else:
        if "imap_host" in patch:
            cfg["imap_host"] = str(patch["imap_host"] or "").strip()
        if "imap_port" in patch:
            try:
                port = int(patch["imap_port"])
                if not (1 <= port <= 65535):
                    raise ValueError
                cfg["imap_port"] = port
            except (TypeError, ValueError):
                raise MailSyncError("invalid_config", "IMAP 端口必须在 1-65535 之间")
        if "use_ssl" in patch:
            cfg["use_ssl"] = bool(patch["use_ssl"])
        if "send_imap_id" in patch:
            cfg["send_imap_id"] = bool(patch["send_imap_id"])

    if "lookback_days" in patch:
        try:
            days = int(patch["lookback_days"])
        except (TypeError, ValueError):
            days = DEFAULT_LOOKBACK_DAYS
        cfg["lookback_days"] = max(1, min(365, days))

    if "check_on_startup" in patch:
        cfg["check_on_startup"] = bool(patch["check_on_startup"])

    if "folder" in patch:
        folder = str(patch["folder"] or "INBOX").strip() or "INBOX"
        if any(ch in folder for ch in ("\r", "\n", "\x00")):
            raise MailSyncError("invalid_config", "邮箱文件夹名称非法")
        cfg["folder"] = folder

    if cfg.get("imap_host", "").lower().endswith(("163.com", "126.com", "yeah.net")):
        cfg["send_imap_id"] = True

    return cfg


def _find_account_index(accounts, account_id="", email_addr=""):
    if account_id:
        for i, a in enumerate(accounts):
            if a.get("id") == account_id:
                return i
    if email_addr:
        em_low = email_addr.strip().lower()
        for i, a in enumerate(accounts):
            if (a.get("email") or "").strip().lower() == em_low:
                return i
    return -1


def save_config(patch):
    if not isinstance(patch, dict):
        raise MailSyncError("invalid_config", "配置格式错误")
    with _STATE_LOCK:
        cfg = load_config(mask_secret=False)
        accounts = list(cfg.get("accounts") or [])
        # 先用默认模板标准化拿到完整邮箱地址，以便按邮箱地址查重
        probe = _normalize_config_patch(_default_account(), patch)
        idx = _find_account_index(accounts, patch.get("id") or "", probe.get("email") or "")
        base = accounts[idx] if idx >= 0 else _default_account()
        acc = _normalize_config_patch(base, patch)
        auth_code = patch.get("auth_code")
        if auth_code is not None and str(auth_code).strip() != "":
            acc["secret_dpapi"] = dpapi_encrypt(str(auth_code).strip())
        if acc.get("enabled", True):
            if not acc["email"] or "@" not in acc["email"]:
                raise MailSyncError("invalid_config", "请填写有效的邮箱地址")
            if not acc["imap_host"]:
                raise MailSyncError("invalid_config", "请填写 IMAP 服务器地址")
            if not acc["secret_dpapi"]:
                raise MailSyncError("invalid_config", "请填写邮箱授权码")
        now_iso = datetime.now().isoformat(timespec="seconds")
        acc["updated_at"] = now_iso
        if idx >= 0:
            accounts[idx] = acc
        else:
            accounts.append(acc)
        cfg["version"] = 2
        cfg["accounts"] = accounts
        cfg["updated_at"] = now_iso
        _atomic_write_json(config_path(), cfg)
        out = _mask_config(cfg)
        out["saved_account"] = _mask_account(acc)
        return out


_RANDOM_PASSWORD_SENDERS = ("wechatpay", "tenpay", "alipay")


def _is_random_password_sender(sender_str, platform_hint=""):
    hint = str(platform_hint or "").strip()
    if hint in ("微信支付", "支付宝"):
        return True
    addr = _extract_sender_addr(sender_str)
    return any(k in addr for k in _RANDOM_PASSWORD_SENDERS)


def save_sender_password(sender_str, password, label=""):
    """使用 Windows DPAPI 加密保存固定发件人账单密码（如银行月结单固定密码）。"""
    addr = _extract_sender_addr(sender_str)
    pwd = str(password or "").strip()
    if not addr or not pwd:
        return False
    with _STATE_LOCK:
        cfg = load_config(mask_secret=False)
        sp = dict(cfg.get("sender_passwords") or {})
        sp[addr] = {
            "secret_dpapi": dpapi_encrypt(pwd),
            "label": str(label or "").strip() or addr,
            "updated_at": datetime.now().isoformat(timespec="seconds"),
        }
        cfg["version"] = 2
        cfg["sender_passwords"] = sp
        _atomic_write_json(config_path(), cfg)
        return True


def delete_saved_password(sender_str):
    """删除已记住的某个发件人账单密码。"""
    addr = _extract_sender_addr(sender_str)
    with _STATE_LOCK:
        cfg = load_config(mask_secret=False)
        sp = dict(cfg.get("sender_passwords") or {})
        removed = sp.pop(addr, None) is not None
        if removed:
            cfg["version"] = 2
            cfg["sender_passwords"] = sp
            _atomic_write_json(config_path(), cfg)
        out = _mask_config(cfg)
        out["ok"] = True
        out["removed"] = removed
        return out


def remove_account(account_id):
    """移除单个已配置邮箱及其对应的待处理暂存附件、忽略记录与已扫描状态。"""
    with _STATE_LOCK:
        cfg = load_config(mask_secret=False)
        accounts = list(cfg.get("accounts") or [])
        idx = _find_account_index(accounts, account_id or "", account_id or "")
        if idx < 0:
            out = _mask_config(cfg)
            out["ok"] = True
            return out
        is_first_removed = (idx == 0)
        removed = accounts.pop(idx)
        removed_id = removed.get("id") or ""
        removed_email = (removed.get("email") or "").strip().lower()

        # 清理该邮箱名下的待处理暂存附件、忽略记录与 seen_messages
        state = load_state()
        kept_pending = []
        for item in state.get("pending") or []:
            item_acc_id = item.get("account_id") or ""
            item_email = (item.get("account_email") or "").strip().lower()
            if (removed_id and item_acc_id == removed_id) or (removed_email and item_email == removed_email):
                if item.get("staged_path"):
                    try:
                        ap = (mail_base_dir() / item["staged_path"]).resolve()
                        if staging_dir().resolve() in ap.parents:
                            ap.unlink(missing_ok=True)
                    except OSError:
                        pass
            else:
                kept_pending.append(item)
        state["pending"] = kept_pending
        state["dismissed"] = [
            d for d in (state.get("dismissed") or [])
            if not ((removed_id and (d.get("account_id") or "") == removed_id)
                    or (removed_email and (d.get("account_email") or "").strip().lower() == removed_email))
        ]
        kept_seen = {}
        for skey, info in (state.get("seen_messages") or {}).items():
            info_acc_id = info.get("account_id") if isinstance(info, dict) else ""
            info_email = (info.get("account_email") or "").strip().lower() if isinstance(info, dict) else ""
            is_prefixed = bool(removed_id and skey.startswith(f"{removed_id}::"))
            is_meta_match = bool(
                (removed_id and info_acc_id == removed_id)
                or (removed_email and info_email == removed_email)
            )
            is_legacy_match = bool(is_first_removed and "::" not in skey and not info_acc_id and not info_email)
            if not (is_prefixed or is_meta_match or is_legacy_match):
                kept_seen[skey] = info
        state["seen_messages"] = kept_seen
        if isinstance(state.get("account_sync_at"), dict):
            state["account_sync_at"].pop(removed_id, None)
        save_state(state)

        if not accounts:
            if cfg.get("sender_passwords"):
                cfg["version"] = 2
                cfg["accounts"] = []
                cfg["updated_at"] = datetime.now().isoformat(timespec="seconds")
                _atomic_write_json(config_path(), cfg)
            else:
                try:
                    if config_path().exists():
                        config_path().unlink()
                except OSError:
                    pass
                cfg = _default_config()
        else:
            cfg["version"] = 2
            cfg["accounts"] = accounts
            cfg["updated_at"] = datetime.now().isoformat(timespec="seconds")
            _atomic_write_json(config_path(), cfg)
        out = _mask_config(cfg)
        out["ok"] = True
        out["removed_email"] = removed.get("email") or ""
        return out


def clear_config(account_id=None):
    if account_id:
        return remove_account(account_id)
    with _STATE_LOCK:
        for p in (config_path(), state_path()):
            try:
                if p.exists():
                    p.unlink()
            except OSError:
                pass
        sdir = staging_dir()
        if sdir.exists():
            shutil.rmtree(sdir, ignore_errors=True)
        return {"ok": True}


def load_state():
    with _STATE_LOCK:
        raw = _read_json(state_path(), {})
        st = _default_state()
        if isinstance(raw, dict):
            st.update(raw)
        if not isinstance(st.get("seen_messages"), dict):
            st["seen_messages"] = {}
        if not isinstance(st.get("pending"), list):
            st["pending"] = []
        if not isinstance(st.get("dismissed"), list):
            st["dismissed"] = []
        if not isinstance(st.get("account_sync_at"), dict):
            st["account_sync_at"] = {}
        return st


def _seen_key(account_id, message_id):
    mid = str(message_id or "")
    aid = str(account_id or "").strip()
    return f"{aid}::{mid}" if aid else mid


def _is_seen(seen_dict, account_id, message_id, is_first_account=False):
    if _seen_key(account_id, message_id) in seen_dict:
        return True
    if message_id in seen_dict:
        info = seen_dict[message_id]
        info_acc = info.get("account_id") if isinstance(info, dict) else ""
        if info_acc:
            return info_acc == (account_id or "")
        if is_first_account or not account_id:
            return True
    return False


def save_state(st):
    with _STATE_LOCK:
        cutoff = (datetime.now() - timedelta(days=SEEN_RETENTION_DAYS)).isoformat(timespec="seconds")
        pending_keys = set()
        for item in st.get("pending", []):
            mid = item.get("message_id")
            if mid:
                pending_keys.add(_seen_key(item.get("account_id"), mid))
                pending_keys.add(mid)
        seen = st.get("seen_messages") or {}
        st["seen_messages"] = {
            skey: info for skey, info in seen.items()
            if skey in pending_keys or (isinstance(info, dict) and str(info.get("seen_at", "")) >= cutoff)
        }
        dismissed = st.get("dismissed") or []
        by_acc = {}
        for d in dismissed:
            by_acc.setdefault(d.get("account_id") or "", []).append(d)
        capped = []
        for grp in by_acc.values():
            capped.extend(_sort_pending_desc(grp)[:50])
        st["dismissed"] = _sort_pending_desc(capped)
        _atomic_write_json(state_path(), st)


def _sort_pending_desc(items):
    return sorted(
        items,
        key=lambda x: (str(x.get("mail_date") or ""), str(x.get("created_at") or x.get("dismissed_at") or "")),
        reverse=True,
    )


def get_pending_items():
    st = load_state()
    items = _sort_pending_desc(st["pending"])
    dismissed = _sort_pending_desc(st.get("dismissed") or [])
    pending_keys = set()
    for x in items:
        mid = x.get("message_id")
        if mid:
            pending_keys.add(_seen_key(x.get("account_id"), mid))
            if not x.get("account_id"):
                pending_keys.add(mid)
    dismissed_keys = set()
    for x in dismissed:
        mid = x.get("message_id")
        if mid:
            dismissed_keys.add(_seen_key(x.get("account_id"), mid))
            if not x.get("account_id"):
                dismissed_keys.add(mid)
    legacy_dismissed_count = sum(
        1 for skey, info in (st.get("seen_messages") or {}).items()
        if skey not in pending_keys
        and skey not in dismissed_keys
        and isinstance(info, dict)
        and info.get("outcome") == "dismissed"
        and not info.get("has_summary")
    )
    return {
        "ok": True,
        "items": items,
        "pending_count": len(items),
        "dismissed": dismissed,
        "dismissed_count": len(dismissed) + legacy_dismissed_count,
        "legacy_dismissed_count": legacy_dismissed_count,
        "last_sync_at": st.get("last_sync_at") or "",
        "account_sync_at": st.get("account_sync_at") or {},
        "last_error": st.get("last_error"),
    }


def get_pending_count():
    try:
        return len(load_state().get("pending") or [])
    except Exception:
        return 0


# ---------------- 邮件头/附件名解码与过滤 ----------------

def _decode_mime_header(raw):
    if not raw:
        return ""
    parts = []
    for chunk, enc in decode_header(str(raw)):
        if isinstance(chunk, bytes):
            decoded = None
            for codec in (enc, "utf-8", "gb18030", "gbk", "latin1"):
                if not codec:
                    continue
                try:
                    decoded = chunk.decode(codec, errors="strict")
                    break
                except (LookupError, UnicodeDecodeError):
                    continue
            parts.append(decoded if decoded is not None else chunk.decode("utf-8", errors="replace"))
        else:
            parts.append(str(chunk))
    return "".join(parts).strip()


def _decode_filename(part):
    raw = part.get_filename()
    if not raw:
        return ""
    if isinstance(raw, tuple):
        charset, _, val = raw
        if isinstance(val, bytes):
            raw = val.decode(charset or "utf-8", errors="replace")
        else:
            raw = str(val)
    name = _decode_mime_header(raw)
    name = name.replace("\\", "/").split("/")[-1].strip()
    name = re.sub(r'[<>:"/\\|?*\x00-\x1f]', "_", name).strip(". ")
    if re.match(r"^(?:CON|PRN|AUX|NUL|COM[1-9]|LPT[1-9])(?:\.|$)", name, re.IGNORECASE):
        name = "_" + name
    if len(name) > 120:
        stem, ext = os.path.splitext(name)
        name = stem[:max(1, 100 - len(ext))] + ext
    return name


def _parse_mail_date(raw_date):
    if not raw_date:
        return date.today().strftime("%Y-%m-%d")
    try:
        dt = parsedate_to_datetime(raw_date)
        return dt.strftime("%Y-%m-%d")
    except Exception:
        return date.today().strftime("%Y-%m-%d")


def _is_bill_candidate(sender, subject):
    s_low = (sender or "").lower()
    sub_low = (subject or "").lower()
    if any(noise in sub_low for noise in _NOISE_KEYWORDS):
        return False
    if any(k in sub_low for k in _SUBJECT_KEYWORDS):
        return True
    if any(k in s_low for k in _SENDER_KEYWORDS):
        return True
    return False


def _guess_platform_hint(sender, subject, filename=""):
    text = f"{sender} {subject} {filename}".lower()
    if "微信" in text or "wechat" in text or "tenpay" in text:
        return "微信支付"
    if "支付宝" in text or "alipay" in text:
        return "支付宝"
    for b in importers.BANK_NAMES:
        if b in text:
            return b
    return "银行卡"


def _format_imap_since(days):
    d = date.today() - timedelta(days=max(1, int(days)))
    return f"{d.day:02d}-{_MONTH_ABBR[d.month - 1]}-{d.year}"


def _make_message_key(message_id, sender, raw_date, subject):
    mid = (message_id or "").strip()
    if mid:
        return mid
    basis = f"{sender}|{raw_date}|{subject}".encode("utf-8", errors="ignore")
    return "synth:" + hashlib.sha256(basis).hexdigest()[:24]


# ---------------- IMAP 连接 ----------------

def _create_imap_client(host, port, use_ssl=True, timeout=DEFAULT_TIMEOUT):
    if not use_ssl:
        raise MailSyncError("insecure_transport", "为保护邮箱授权码，不支持明文 IMAP，请启用 SSL/TLS（端口 993）")
    ctx = ssl.create_default_context()
    return imaplib.IMAP4_SSL(host, int(port), ssl_context=ctx, timeout=timeout)


def _send_netease_id(imap):
    """网易 163/126 邮箱要求在 SELECT 前发送 IMAP ID，否则返回 Unsafe Login。"""
    if "ID" not in imaplib.Commands:
        imaplib.Commands["ID"] = ("AUTH", "SELECTED")
    try:
        imap._simple_command("ID", '("name" "Prisvest" "version" "1.0" "vendor" "Prisvest")')
    except Exception:
        pass


def _connect_imap(cfg, secret, timeout=DEFAULT_TIMEOUT):
    host = (cfg.get("imap_host") or "").strip()
    port = int(cfg.get("imap_port") or 993)
    user = (cfg.get("email") or "").strip()
    folder = (cfg.get("folder") or "INBOX").strip() or "INBOX"
    if any(ch in folder for ch in ("\r", "\n", "\x00")):
        raise MailSyncError("invalid_config", "邮箱文件夹名称非法")
    if any(ch in user for ch in ("\r", "\n", "\x00")) or any(ch in secret for ch in ("\r", "\n", "\x00")):
        raise MailSyncError("invalid_config", "邮箱地址或授权码包含非法字符")
    if not host or not user or not secret:
        raise MailSyncError("not_configured", "尚未完成邮箱配置或授权码为空")

    try:
        imap = _create_imap_client(host, port, use_ssl=bool(cfg.get("use_ssl", True)), timeout=timeout)
    except MailSyncError:
        raise
    except ssl.SSLError as e:
        raise MailSyncError("ssl_error", f"邮箱服务器 TLS 证书校验失败（{host}:{port}）：{e}") from e
    except (socket.timeout, TimeoutError) as e:
        raise MailSyncError("network_timeout", f"连接邮箱服务器超时（{host}:{port}）") from e
    except OSError as e:
        raise MailSyncError("network_error", f"无法连接邮箱服务器（{host}:{port}）：{e}") from e

    try:
        typ, data = imap.login(user, secret)
        if typ != "OK":
            raise MailSyncError("auth_failed", "邮箱登录失败，请检查邮箱地址与授权码")
    except MailSyncError:
        _close_imap(imap)
        raise
    except imaplib.IMAP4.error as e:
        _close_imap(imap)
        msg = str(e)
        if "unsafe login" in msg.lower():
            raise MailSyncError("unsafe_login", "邮箱拒绝登录（Unsafe Login），请确认已开启 IMAP 并使用授权码") from e
        raise MailSyncError("auth_failed", f"邮箱认证失败，请检查授权码是否正确：{msg[:120]}") from e
    except Exception:
        _close_imap(imap)
        raise

    if cfg.get("send_imap_id") or host.lower().endswith(("163.com", "126.com", "yeah.net")):
        _send_netease_id(imap)

    try:
        sel_folder = (
            '"' + folder.replace("\\", "\\\\").replace('"', '\\"') + '"'
            if any(c.isspace() or c in '(){"%*' for c in folder)
            else folder
        )
        typ, data = imap.select(sel_folder, readonly=True)
        if typ != "OK":
            msg = data[0].decode("utf-8", errors="replace") if data and isinstance(data[0], bytes) else str(data)
            if "unsafe login" in msg.lower():
                raise MailSyncError("unsafe_login", "网易邮箱拒绝读取收件箱（Unsafe Login），请确认已开启 IMAP 服务")
            raise MailSyncError("select_failed", f"无法以只读模式打开收件箱：{msg[:120]}")
    except MailSyncError:
        try:
            imap.logout()
        except Exception:
            pass
        raise
    except imaplib.IMAP4.error as e:
        try:
            imap.logout()
        except Exception:
            pass
        msg = str(e)
        if "unsafe login" in msg.lower():
            raise MailSyncError("unsafe_login", "网易邮箱拒绝读取收件箱（Unsafe Login）") from e
        raise MailSyncError("select_failed", f"打开收件箱失败：{msg[:120]}") from e

    inbox_count = 0
    if data and data[0]:
        try:
            inbox_count = int(data[0])
        except (TypeError, ValueError):
            inbox_count = 0
    return imap, inbox_count


def _close_imap(imap):
    try:
        imap.logout()
    except Exception:
        pass


# ---------------- 对外业务方法 ----------------

def test_connection(cfg_override=None):
    """测试当前配置（或未保存的临时表单配置）是否能以只读模式连通收件箱。"""
    cur = load_config(mask_secret=False)
    accounts = cur.get("accounts") or []
    if isinstance(cfg_override, dict) and cfg_override:
        probe = _normalize_config_patch(_default_account(), cfg_override)
        idx = _find_account_index(accounts, cfg_override.get("id") or "", probe.get("email") or "")
        base = accounts[idx] if idx >= 0 else _default_account()
        cfg = _normalize_config_patch(base, cfg_override)
        raw_code = str(cfg_override.get("auth_code") or "").strip()
        secret = raw_code if raw_code else dpapi_decrypt(cfg.get("secret_dpapi", ""))
    else:
        cfg = accounts[0] if accounts else _default_account()
        secret = dpapi_decrypt(cfg.get("secret_dpapi", ""))

    t0 = time.monotonic()
    imap, inbox_count = _connect_imap(cfg, secret, timeout=DEFAULT_TIMEOUT)
    _close_imap(imap)
    latency_ms = int((time.monotonic() - t0) * 1000)
    return {"ok": True, "inbox_count": inbox_count, "latency_ms": latency_ms}


def _uid_search_since(imap, days):
    since_str = _format_imap_since(days)
    typ, data = imap.uid("SEARCH", None, "SINCE", since_str)
    if typ != "OK" or not data or not data[0]:
        return []
    raw = data[0].decode("ascii", errors="ignore").strip()
    return [u for u in raw.split() if u.isdigit()]


def _fetch_headers_batch(imap, uids):
    """批量只读拉取邮件头（BODY.PEEK，绝不改动未读标记）。"""
    out = []
    for i in range(0, len(uids), 50):
        batch = ",".join(uids[i:i + 50])
        typ, data = imap.uid(
            "FETCH", batch, "(BODY.PEEK[HEADER.FIELDS (FROM SUBJECT DATE MESSAGE-ID)])"
        )
        if typ != "OK" or not data:
            continue
        for idx, item in enumerate(data):
            if not isinstance(item, tuple) or len(item) < 2:
                continue
            meta_bytes, hdr_bytes = item[0], item[1]
            m = re.search(rb"UID\s+(\d+)", meta_bytes or b"")
            if not m and idx + 1 < len(data) and isinstance(data[idx + 1], (bytes, bytearray)):
                m = re.search(rb"UID\s+(\d+)", bytes(data[idx + 1]))
            uid = m.group(1).decode("ascii") if m else ""
            if not uid or not isinstance(hdr_bytes, (bytes, bytearray)):
                continue
            msg = email.message_from_bytes(bytes(hdr_bytes))
            sender = _decode_mime_header(msg.get("From", ""))
            subject = _decode_mime_header(msg.get("Subject", ""))
            raw_date = msg.get("Date", "")
            mid = _make_message_key(msg.get("Message-ID", ""), sender, raw_date, subject)
            out.append({
                "uid": uid,
                "message_id": mid,
                "sender": sender,
                "subject": subject,
                "mail_date": _parse_mail_date(raw_date),
            })
    return out


def _extract_attachments_and_has_link(raw_email_bytes):
    msg = email.message_from_bytes(raw_email_bytes)
    attachments = []
    has_link = False
    for part in msg.walk():
        if part.is_multipart():
            continue
        fname = _decode_filename(part)
        ctype = (part.get_content_type() or "").lower()
        disp = (part.get("Content-Disposition") or "").lower()
        if fname and Path(fname).suffix.lower() in ALLOWED_EXTS:
            payload = part.get_payload(decode=True)
            if payload and len(payload) <= MAX_ATTACHMENT_BYTES:
                attachments.append((fname, payload))
            continue
        if "attachment" not in disp and ctype in ("text/plain", "text/html") and not has_link:
            payload = part.get_payload(decode=True) or b""
            text = importers.decode_bytes(payload[:32768])
            if re.search(r"https?://", text, re.I) or "下载" in text:
                has_link = True
    return attachments, has_link


def _stage_attachment(payload, filename, meta, reason, account=None):
    sdir = staging_dir()
    sdir.mkdir(parents=True, exist_ok=True)
    item_id = "m_" + uuid.uuid4().hex[:10]
    ext = Path(filename).suffix.lower() or ".bin"
    rel_path = f"staging/{item_id}{ext}"
    abs_path = mail_base_dir() / rel_path
    abs_path.write_bytes(payload)
    return {
        "id": item_id,
        "account_id": (account or {}).get("id") or "",
        "account_email": (account or {}).get("email") or "",
        "message_id": meta["message_id"],
        "subject": meta["subject"],
        "sender": meta["sender"],
        "mail_date": meta["mail_date"],
        "filename": filename,
        "sha256": hashlib.sha256(payload).hexdigest(),
        "staged_path": rel_path,
        "platform_hint": _guess_platform_hint(meta["sender"], meta["subject"], filename),
        "status": "need_password",
        "reason": reason,
        "created_at": datetime.now().isoformat(timespec="seconds"),
    }


def sync_mailbox(mode="full", days=None, account_id=None, include_dismissed=False, target_message_id=None):
    """拉取已配置邮箱的账单（支持指定单个 account_id、单封 target_message_id 或重新拉取已忽略邮件）。

    mode:
      - "check_only": 只扫描邮件头，统计未处理的新账单候选数，不下载正文/附件（适合启动静默检查红点）。
      - "full": 下载命中的账单附件，未加密自动入库，加密落盘暂存，纯链接记入待处理提示。
    """
    if not _SYNC_LOCK.acquire(blocking=False):
        raise MailSyncError("sync_in_progress", "邮箱同步正在进行中，请稍候")
    try:
        cfg = load_config(mask_secret=False)
        all_active = [a for a in (cfg.get("accounts") or []) if a.get("enabled", True) and a.get("secret_dpapi")]
        if not all_active:
            raise MailSyncError("not_configured", "尚未配置同步邮箱")
        first_acc_id = all_active[0].get("id") or ""
        accounts = list(all_active)
        if account_id:
            target = str(account_id).strip()
            accounts = [
                a for a in accounts
                if a.get("id") == target or (a.get("email") or "").strip().lower() == target.lower()
            ]
            if not accounts:
                raise MailSyncError("not_found", "未找到指定的同步邮箱")

        state = load_state()
        pending_keys = set()
        for p in state["pending"]:
            mid = p.get("message_id")
            if mid:
                pending_keys.add(_seen_key(p.get("account_id"), mid))
                if not p.get("account_id"):
                    pending_keys.add(mid)
        if include_dismissed:
            seen = {
                skey: info for skey, info in state["seen_messages"].items()
                if skey in pending_keys or not (isinstance(info, dict) and info.get("outcome") == "dismissed")
            }
        else:
            seen = dict(state["seen_messages"])
        existing_hashes = {(p.get("account_id") or "", p.get("sha256")) for p in state["pending"] if p.get("sha256")}

        total_scanned = 0
        total_matched = 0
        total_new_candidates = 0
        auto_added = 0
        auto_matched = 0
        auto_rematched = 0
        auto_dup = 0
        auto_unlocked = 0
        auto_files = []
        auto_touched_months = set()
        parse_errors = []
        saved_pw_map = cfg.get("sender_passwords") or {}
        new_pending = []
        new_seen = {}
        state_persisted = False
        synced_accounts = []
        synced_account_ids = []
        account_errors = []
        last_err = None

        for acc in accounts:
            acc_id = acc.get("id") or ""
            acc_email = acc.get("email") or ""
            is_first_acc = (acc_id == first_acc_id)
            try:
                secret = dpapi_decrypt(acc["secret_dpapi"])
                lookback = int(days) if days is not None else int(acc.get("lookback_days") or DEFAULT_LOOKBACK_DAYS)
                lookback = max(1, min(365, lookback))
                imap, _ = _connect_imap(acc, secret, timeout=DEFAULT_TIMEOUT)
            except MailSyncError as e:
                last_err = e
                account_errors.append({"email": acc_email, "error": e.message})
                continue
            try:
                uids = _uid_search_since(imap, lookback)
                headers = _fetch_headers_batch(imap, uids)
                total_scanned += len(headers)
                if target_message_id:
                    candidates = [h for h in headers if h["message_id"] == target_message_id]
                else:
                    candidates = sorted(
                        [
                            h for h in headers
                            if not _is_seen(seen, acc_id, h["message_id"], is_first_acc)
                            and _seen_key(acc_id, h["message_id"]) not in new_seen
                            and _is_bill_candidate(h["sender"], h["subject"])
                        ],
                        key=lambda h: (str(h.get("mail_date") or ""), int(h["uid"]) if str(h.get("uid", "")).isdigit() else 0),
                        reverse=True,
                    )
                synced_accounts.append(acc.get("email") or "")
                if acc.get("id"):
                    synced_account_ids.append(acc["id"])
                if mode == "check_only":
                    total_new_candidates += len(candidates)
                    continue

                total_matched += len(candidates)
                for h in candidates:
                    try:
                        s_typ, s_data = imap.uid("FETCH", h["uid"], "(RFC822.SIZE)")
                    except Exception:
                        s_typ, s_data = None, None
                    if s_typ == "OK" and s_data:
                        size_hit = None
                        for s_item in s_data:
                            raw_meta = s_item[0] if isinstance(s_item, tuple) else s_item
                            if isinstance(raw_meta, (bytes, bytearray)):
                                sm = re.search(rb"RFC822\.SIZE\s+(\d+)", bytes(raw_meta))
                                if sm:
                                    size_hit = int(sm.group(1))
                                    break
                        if size_hit is not None and size_hit > MAX_MAIL_BYTES:
                            now_iso = datetime.now().isoformat(timespec="seconds")
                            new_pending.append({
                                "id": "m_" + uuid.uuid4().hex[:10],
                                "account_id": acc.get("id") or "",
                                "account_email": acc.get("email") or "",
                                "message_id": h["message_id"],
                                "subject": h["subject"],
                                "sender": h["sender"],
                                "mail_date": h["mail_date"],
                                "filename": "",
                                "sha256": "",
                                "staged_path": None,
                                "platform_hint": _guess_platform_hint(h["sender"], h["subject"]),
                                "status": "link_only",
                                "reason": "邮件体积超过 60MB 上限，请前往邮箱手动下载账单后导入",
                                "created_at": now_iso,
                            })
                            new_seen[_seen_key(acc_id, h["message_id"])] = {
                                "seen_at": now_iso,
                                "outcome": "oversize",
                                "account_id": acc_id,
                                "account_email": acc_email,
                            }
                            continue
                    typ, data = imap.uid("FETCH", h["uid"], "(BODY.PEEK[])")
                    if typ != "OK" or not data:
                        continue
                    raw_bytes = None
                    for item in data:
                        if isinstance(item, tuple) and len(item) >= 2 and isinstance(item[1], (bytes, bytearray)):
                            raw_bytes = bytes(item[1])
                            break
                    if not raw_bytes:
                        continue

                    attachments, _has_link = _extract_attachments_and_has_link(raw_bytes)
                    now_iso = datetime.now().isoformat(timespec="seconds")

                    if not attachments:
                        item = {
                            "id": "m_" + uuid.uuid4().hex[:10],
                            "account_id": acc.get("id") or "",
                            "account_email": acc.get("email") or "",
                            "message_id": h["message_id"],
                            "subject": h["subject"],
                            "sender": h["sender"],
                            "mail_date": h["mail_date"],
                            "filename": "",
                            "sha256": "",
                            "staged_path": None,
                            "platform_hint": _guess_platform_hint(h["sender"], h["subject"]),
                            "status": "link_only",
                            "reason": "此账单邮件不含直接附件（可能为限时下载链接或正文账单），请前往邮箱手动下载后导入",
                            "created_at": now_iso,
                        }
                        new_pending.append(item)
                        new_seen[_seen_key(acc_id, h["message_id"])] = {
                            "seen_at": now_iso,
                            "outcome": "link_only",
                            "account_id": acc_id,
                            "account_email": acc_email,
                        }
                        continue

                    mail_outcome = "imported"
                    sender_addr = _extract_sender_addr(h["sender"])
                    saved_pw = ""
                    if sender_addr and sender_addr in saved_pw_map:
                        try:
                            saved_pw = dpapi_decrypt(saved_pw_map[sender_addr].get("secret_dpapi", ""))
                        except Exception:
                            saved_pw = ""
                    for fname, payload in attachments:
                        digest = hashlib.sha256(payload).hexdigest()
                        if (acc_id, digest) in existing_hashes:
                            continue
                        with tempfile.TemporaryDirectory(prefix="prisvest_mail_") as tmpdir:
                            tmp_file = Path(tmpdir) / fname
                            try:
                                tmp_file.write_bytes(payload)
                            except OSError as e:
                                parse_errors.append({"filename": fname, "subject": h["subject"], "error": f"暂存附件失败：{e}"})
                                if mail_outcome == "imported":
                                    mail_outcome = "parse_error"
                                continue
                            is_enc = _probe_encryption(tmp_file)
                            if is_enc and not saved_pw:
                                item = _stage_attachment(payload, fname, h, "附件已加密，请输入解压或打开密码", account=acc)
                                new_pending.append(item)
                                existing_hashes.add((acc_id, digest))
                                mail_outcome = "pending"
                                continue

                            pw_arg = {str(tmp_file): saved_pw} if saved_pw else None
                            rep = ledger.import_files([str(tmp_file)], passwords=pw_arg) if pw_arg else ledger.import_files([str(tmp_file)])
                            need_pw = rep.get("need_password_files") or []
                            if need_pw:
                                reason = "已记住的密码解压失败，请重新输入新密码" if saved_pw else (need_pw[0].get("error") or "附件已加密，请输入密码")
                                item = _stage_attachment(payload, fname, h, reason, account=acc)
                                new_pending.append(item)
                                existing_hashes.add((acc_id, digest))
                                mail_outcome = "pending"
                            else:
                                files_rep = rep.get("files") or []
                                errs = [f.get("error") for f in files_rep if f.get("error")]
                                if errs:
                                    parse_errors.append({"filename": fname, "subject": h["subject"], "error": errs[0]})
                                    if mail_outcome == "imported":
                                        mail_outcome = "parse_error"
                                elif is_enc and saved_pw:
                                    auto_unlocked += 1
                                auto_added += int(rep.get("added", 0))
                                auto_matched += int(rep.get("matched", 0))
                                auto_rematched += int(rep.get("rematched", 0))
                                auto_dup += int(rep.get("dup", 0))
                                auto_touched_months.update(m for m in (rep.get("touched_months") or []) if m)
                                auto_files.extend(files_rep)

                    if mail_outcome != "parse_error":
                        new_seen[_seen_key(acc_id, h["message_id"])] = {
                            "seen_at": now_iso,
                            "outcome": mail_outcome,
                            "account_id": acc_id,
                            "account_email": acc_email,
                        }
            finally:
                _close_imap(imap)

        if not synced_accounts and last_err is not None:
            raise last_err

        if mode == "check_only":
            return {
                "ok": True,
                "mode": "check_only",
                "scanned": total_scanned,
                "new_candidates": total_new_candidates,
                "pending_count": len(state["pending"]),
                "badge_count": len(state["pending"]) + total_new_candidates,
                "synced_accounts": synced_accounts,
                "account_errors": account_errors,
            }

        sync_ts = datetime.now().isoformat(timespec="seconds")
        with _STATE_LOCK:
            if not config_path().exists():
                staging_root = staging_dir().resolve()
                for p in new_pending:
                    if p.get("staged_path"):
                        try:
                            ap = (mail_base_dir() / p["staged_path"]).resolve()
                            if staging_root in ap.parents:
                                ap.unlink(missing_ok=True)
                        except OSError:
                            pass
                pending_cnt = 0
            else:
                cur_cfg = load_config(mask_secret=False)
                active_ids = {a.get("id") for a in (cur_cfg.get("accounts") or []) if a.get("id")}
                staging_root = staging_dir().resolve()
                latest = load_state()
                latest_hashes = {(p.get("account_id") or "", p.get("sha256")) for p in latest["pending"] if p.get("sha256")}
                for p in new_pending:
                    paid = p.get("account_id") or ""
                    if active_ids and paid and paid not in active_ids:
                        if p.get("staged_path"):
                            try:
                                ap = (mail_base_dir() / p["staged_path"]).resolve()
                                if staging_root in ap.parents:
                                    ap.unlink(missing_ok=True)
                            except OSError:
                                pass
                        continue
                    hkey = (paid, p.get("sha256"))
                    if p.get("sha256") and hkey in latest_hashes:
                        continue
                    latest["pending"].append(p)
                    if p.get("sha256"):
                        latest_hashes.add(hkey)
                latest["pending"] = _sort_pending_desc(latest["pending"])
                for skey, sinfo in new_seen.items():
                    said = (sinfo.get("account_id") if isinstance(sinfo, dict) else "") or ""
                    if active_ids and said and said not in active_ids:
                        continue
                    latest["seen_messages"][skey] = sinfo
                latest["last_sync_at"] = sync_ts
                acc_sync = latest.get("account_sync_at") or {}
                for aid in synced_account_ids:
                    if not active_ids or aid in active_ids:
                        acc_sync[aid] = sync_ts
                latest["account_sync_at"] = acc_sync
                latest["last_error"] = account_errors[0]["error"] if account_errors else None
                save_state(latest)
                state_persisted = True
                pending_cnt = len(latest["pending"])

        return {
            "ok": True,
            "mode": "full",
            "scanned": total_scanned,
            "matched_emails": total_matched,
            "synced_accounts": synced_accounts,
            "account_errors": account_errors,
            "auto_imported": {
                "added": auto_added,
                "matched": auto_matched,
                "rematched": auto_rematched,
                "dup": auto_dup,
                "auto_unlocked": auto_unlocked,
                "touched_months": sorted(auto_touched_months),
                "files": auto_files,
            },
            "parse_errors": parse_errors,
            "new_pending": new_pending,
            "pending_count": pending_cnt,
            "last_sync_at": sync_ts,
        }
    except MailSyncError as e:
        if not locals().get("state_persisted"):
            staging_root = staging_dir().resolve()
            for p in locals().get("new_pending") or []:
                sp = p.get("staged_path")
                if sp:
                    try:
                        ap = (mail_base_dir() / sp).resolve()
                        if staging_root in ap.parents:
                            ap.unlink(missing_ok=True)
                    except OSError:
                        pass
        with _STATE_LOCK:
            if config_path().exists():
                st = load_state()
                st["last_error"] = e.message
                save_state(st)
        raise
    except Exception:
        if not locals().get("state_persisted"):
            staging_root = staging_dir().resolve()
            for p in locals().get("new_pending") or []:
                sp = p.get("staged_path")
                if sp:
                    try:
                        ap = (mail_base_dir() / sp).resolve()
                        if staging_root in ap.parents:
                            ap.unlink(missing_ok=True)
                    except OSError:
                        pass
        raise
    finally:
        _SYNC_LOCK.release()


def unlock_pending(item_id, password, remember_password=False):
    """使用用户输入的密码解密暂存账单并入库。密码错误时保留暂存以便重试；可选按发件人 DPAPI 加密记住固定密码。"""
    if not password or str(password).strip() == "":
        raise MailSyncError("wrong_password", "请输入解密密码")
    with _STATE_LOCK:
        state = load_state()
        idx = next((i for i, x in enumerate(state["pending"]) if x.get("id") == item_id), -1)
        if idx < 0:
            raise MailSyncError("not_found", "未找到该待处理账单")
        item = state["pending"][idx]
        if item.get("status") != "need_password" or not item.get("staged_path"):
            raise MailSyncError("invalid_state", "该条目不是待解密附件")
        staging_root = staging_dir().resolve()
        abs_path = (mail_base_dir() / item["staged_path"]).resolve()
        if staging_root not in abs_path.parents:
            raise MailSyncError("invalid_state", "暂存附件路径非法")
        if not abs_path.exists():
            raise MailSyncError("not_found", "暂存附件文件已不存在，请重新拉取或忽略此项")

        orig_name = importers._safe_archive_name(item.get("filename") or abs_path.name, fallback=abs_path.name)
        with tempfile.TemporaryDirectory(prefix="prisvest_unlock_") as tmpdir:
            work_file = Path(tmpdir) / orig_name
            shutil.copy2(abs_path, work_file)
            rep = ledger.import_files([str(work_file)], passwords={str(work_file): str(password).strip()})

        need_pw = rep.get("need_password_files") or []
        if need_pw:
            err = need_pw[0].get("error") or "密码错误，请核对后重试"
            raise MailSyncError("wrong_password", err)

        file_errs = [f.get("error") for f in (rep.get("files") or []) if f.get("error")]
        if file_errs:
            raise MailSyncError("parse_failed", file_errs[0])

        try:
            abs_path.unlink()
        except OSError:
            pass
        state["pending"].pop(idx)
        mid = item.get("message_id")
        acc_id = item.get("account_id") or ""
        acc_email = item.get("account_email") or ""
        if mid:
            skey = _seen_key(acc_id, mid)
            state["seen_messages"][skey] = {
                "seen_at": datetime.now().isoformat(timespec="seconds"),
                "outcome": "imported",
                "account_id": acc_id,
                "account_email": acc_email,
            }
            if skey != mid and mid in state["seen_messages"]:
                old = state["seen_messages"].get(mid)
                if isinstance(old, dict) and not old.get("account_id"):
                    state["seen_messages"].pop(mid, None)
        save_state(state)
        saved_pw_ok = False
        if remember_password and not _is_random_password_sender(item.get("sender") or "", item.get("platform_hint") or ""):
            saved_pw_ok = save_sender_password(
                item.get("sender") or "",
                str(password).strip(),
                label=item.get("platform_hint") or "",
            )
        return {
            "ok": True,
            "import_report": rep,
            "pending_count": len(state["pending"]),
            "password_saved": saved_pw_ok,
        }


def dismiss_pending(item_id):
    """忽略某条待处理账单，清理暂存文件并保留轻量摘要以便单条恢复。"""
    with _STATE_LOCK:
        state = load_state()
        idx = next((i for i, x in enumerate(state["pending"]) if x.get("id") == item_id), -1)
        if idx < 0:
            return {"ok": True, "pending_count": len(state["pending"])}
        item = state["pending"].pop(idx)
        if item.get("staged_path"):
            try:
                p = (mail_base_dir() / item["staged_path"]).resolve()
                if staging_dir().resolve() in p.parents and p.exists():
                    p.unlink()
            except OSError:
                pass
        now_iso = datetime.now().isoformat(timespec="seconds")
        mid = item.get("message_id") or ""
        acc_id = item.get("account_id") or ""
        acc_email = item.get("account_email") or ""
        if mid:
            skey = _seen_key(acc_id, mid)
            state["seen_messages"][skey] = {
                "seen_at": now_iso,
                "outcome": "dismissed",
                "account_id": acc_id,
                "account_email": acc_email,
                "has_summary": True,
            }
            if skey != mid and mid in state["seen_messages"]:
                old = state["seen_messages"].get(mid)
                if isinstance(old, dict) and not old.get("account_id"):
                    state["seen_messages"].pop(mid, None)
        dismissed = [
            d for d in (state.get("dismissed") or [])
            if not (mid and d.get("message_id") == mid and (d.get("account_id") or "") == acc_id)
        ]
        dismissed.append({
            "id": item.get("id") or ("d_" + uuid.uuid4().hex[:8]),
            "message_id": mid,
            "account_id": acc_id,
            "account_email": acc_email,
            "subject": item.get("subject") or "",
            "sender": item.get("sender") or "",
            "filename": item.get("filename") or "",
            "mail_date": item.get("mail_date") or "",
            "platform_hint": item.get("platform_hint") or "",
            "status": item.get("status") or "",
            "reason": item.get("reason") or "",
            "dismissed_at": now_iso,
        })
        state["dismissed"] = dismissed
        save_state(state)
        return {"ok": True, "pending_count": len(state["pending"])}


def restore_dismissed(item_id):
    """从已忽略列表单条恢复某封账单邮件到待处理列表。"""
    old_seen_val = None
    old_legacy_seen = None
    skey = ""
    mid = ""
    with _STATE_LOCK:
        state = load_state()
        dismissed = state.get("dismissed") or []
        idx = next((i for i, x in enumerate(dismissed) if x.get("id") == item_id), -1)
        if idx < 0:
            raise MailSyncError("not_found", "未找到该已忽略记录")
        item = dict(dismissed[idx])
        mid = item.get("message_id") or ""
        if item.get("status") == "link_only" or not mid:
            dismissed.pop(idx)
            state["dismissed"] = dismissed
            now_iso = datetime.now().isoformat(timespec="seconds")
            restored_item = {
                "id": "m_" + uuid.uuid4().hex[:10],
                "account_id": item.get("account_id") or "",
                "account_email": item.get("account_email") or "",
                "message_id": mid,
                "subject": item.get("subject") or "",
                "sender": item.get("sender") or "",
                "mail_date": item.get("mail_date") or "",
                "filename": item.get("filename") or "",
                "sha256": "",
                "staged_path": None,
                "platform_hint": item.get("platform_hint") or "",
                "status": "link_only",
                "reason": item.get("reason") or "此账单邮件不含直接附件，请前往邮箱手动下载后导入",
                "created_at": now_iso,
            }
            state["pending"].append(restored_item)
            state["pending"] = _sort_pending_desc(state["pending"])
            acc_id = item.get("account_id") or ""
            acc_email = item.get("account_email") or ""
            if mid:
                skey = _seen_key(acc_id, mid)
                state["seen_messages"][skey] = {
                    "seen_at": now_iso,
                    "outcome": "link_only",
                    "account_id": acc_id,
                    "account_email": acc_email,
                }
            save_state(state)
            return {"ok": True, "restored": 1, "refetched": False, "pending_count": len(state["pending"])}

        # 加密附件已被清理：先仅临时移除 seen 标记，重拉成功后再删 dismissed，避免断网丢记录
        acc_id = item.get("account_id") or ""
        skey = _seen_key(acc_id, mid)
        old_seen_val = state["seen_messages"].pop(skey, None)
        if skey != mid and mid in state["seen_messages"]:
            old = state["seen_messages"].get(mid)
            if isinstance(old, dict) and not old.get("account_id"):
                old_legacy_seen = state["seen_messages"].pop(mid, None)
        save_state(state)

    days = None
    if item.get("mail_date"):
        try:
            d = datetime.strptime(item["mail_date"][:10], "%Y-%m-%d").date()
            days = max(DEFAULT_LOOKBACK_DAYS, (date.today() - d).days + 3)
            days = min(365, days)
        except Exception:
            days = None
    try:
        res = sync_mailbox(
            mode="full",
            days=days,
            account_id=item.get("account_id") or item.get("account_email") or None,
            target_message_id=mid,
        )
    except Exception:
        with _STATE_LOCK:
            st = load_state()
            if old_seen_val is not None:
                st["seen_messages"][skey] = old_seen_val
            if old_legacy_seen is not None and mid:
                st["seen_messages"][mid] = old_legacy_seen
            save_state(st)
        raise

    with _STATE_LOCK:
        st = load_state()
        st["dismissed"] = [x for x in (st.get("dismissed") or []) if x.get("id") != item_id]
        save_state(st)
    res["restored"] = len(res.get("new_pending") or []) + int((res.get("auto_imported") or {}).get("added", 0))
    res["refetched"] = True
    return res
