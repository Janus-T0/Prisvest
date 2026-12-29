# -*- coding: utf-8 -*-
"""账单解析：微信支付 / 支付宝 / 通用银行卡流水（CSV / XLSX / PDF / ZIP）。

对外只暴露 parse_file(path) -> (platform, [raw_txn, ...])。
raw_txn 字段：platform, time, date, type, amount, merchant, desc,
             raw_cat, pay, status, trade_no, note
type 取值：expense / income / refund / investment / repayment / transfer / neutral
"""
import csv
import hashlib
import hmac
import io
import math
import re
import struct
import zipfile
import zlib
from datetime import datetime
from pathlib import Path

WEIGHT_RE = re.compile(
    r"(?:HK\$|NT\$|US\$|SG\$|AU\$|CA\$|S\$|A\$|C\$|[¥￥$€£円,\s])|(?<![A-Za-z])(?:RMB|CNY|CNH|USD|HKD|EUR|GBP|JPY|SGD|AUD|CAD|TWD)(?![A-Za-z])",
    re.IGNORECASE,
)

_CUR_ALIAS_MAP = {
    "CNY": "CNY", "RMB": "CNY", "CNH": "CNY", "人民币": "CNY",
    "USD": "USD", "US$": "USD", "美元": "USD", "美金": "USD",
    "HKD": "HKD", "HK$": "HKD", "港币": "HKD", "港元": "HKD",
    "EUR": "EUR", "€": "EUR", "欧元": "EUR",
    "GBP": "GBP", "£": "GBP", "英镑": "GBP",
    "JPY": "JPY", "日元": "JPY", "日圆": "JPY", "円": "JPY",
    "SGD": "SGD", "S$": "SGD", "SG$": "SGD", "新加坡元": "SGD", "新币": "SGD",
    "AUD": "AUD", "A$": "AUD", "AU$": "AUD", "澳元": "AUD", "澳大利亚元": "AUD",
    "CAD": "CAD", "C$": "CAD", "CA$": "CAD", "加元": "CAD", "加拿大元": "CAD",
    "TWD": "TWD", "NT$": "TWD", "新台币": "TWD", "台币": "TWD",
}

_CUR_PREFIX_SYM_MAP = {
    "HK$": "HKD", "NT$": "TWD", "US$": "USD",
    "SG$": "SGD", "S$": "SGD",
    "AU$": "AUD", "A$": "AUD",
    "CA$": "CAD", "C$": "CAD",
}
_CUR_PREFIX_SYM_RE = re.compile(r"(?<![A-Za-z])(HK\$|NT\$|US\$|SG\$|AU\$|CA\$|S\$|A\$|C\$)", re.IGNORECASE)
_CUR_ISO_RE = re.compile(r"(?<![A-Za-z])(CNY|RMB|CNH|USD|HKD|EUR|GBP|JPY|SGD|AUD|CAD|TWD)(?![A-Za-z])", re.IGNORECASE)
_CUR_CJK_NAMES = (
    ("新加坡元", "SGD"), ("澳大利亚元", "AUD"), ("加拿大元", "CAD"),
    ("人民币", "CNY"), ("新台币", "TWD"),
    ("美元", "USD"), ("美金", "USD"),
    ("港币", "HKD"), ("港元", "HKD"),
    ("欧元", "EUR"), ("英镑", "GBP"),
    ("日元", "JPY"), ("日圆", "JPY"),
    ("新币", "SGD"), ("澳元", "AUD"), ("加元", "CAD"), ("台币", "TWD"),
    ("円", "JPY"),
)
_PREAMBLE_CUR_KEY_RE = re.compile(r"(?:币种|货币|currency|ccy)", re.IGNORECASE)


def _detect_currency(raw, allow_yen_as_cny=True):
    s = str(raw or "").strip()
    if not s:
        return None
    up = s.upper()
    if up in _CUR_ALIAS_MAP:
        return _CUR_ALIAS_MAP[up]
    if s in _CUR_ALIAS_MAP:
        return _CUR_ALIAS_MAP[s]
    m_pre = _CUR_PREFIX_SYM_RE.search(s)
    if m_pre:
        return _CUR_PREFIX_SYM_MAP[m_pre.group(1).upper()]
    m_iso = _CUR_ISO_RE.search(s)
    if m_iso:
        return _CUR_ALIAS_MAP[m_iso.group(1).upper()]
    for k, v in _CUR_CJK_NAMES:
        if k in s:
            return v
    if "€" in s:
        return "EUR"
    if "£" in s:
        return "GBP"
    if "$" in s:
        return "USD"
    if allow_yen_as_cny and ("¥" in s or "￥" in s):
        return "CNY"
    return None


def _parse_currency(raw, default="CNY"):
    return _detect_currency(raw, allow_yen_as_cny=True) or default


def _detect_preamble_currency(lines):
    for line in lines:
        s = str(line or "").strip()
        if not s or not _PREAMBLE_CUR_KEY_RE.search(s):
            continue
        cur = _detect_currency(s, allow_yen_as_cny=True)
        if cur:
            return cur
    return None

PLATFORM_WECHAT = "微信支付"
PLATFORM_ALIPAY = "支付宝"
PLATFORM_BANK = "银行卡"
BANK_PLATFORMS = (PLATFORM_BANK, "建设银行")

BANK_NAMES = (
    "工商银行", "农业银行", "中国银行", "建设银行", "交通银行", "招商银行",
    "邮储银行", "平安银行", "兴业银行", "浦发银行", "中信银行", "光大银行",
    "民生银行", "广发银行", "华夏银行", "北京银行", "上海银行", "宁波银行",
)


def is_bank_platform(p):
    return p in BANK_PLATFORMS


def _detect_bank_name(text):
    head = (text or "")[:1200]
    for name in BANK_NAMES:
        if name in head:
            return f"{name}储蓄卡"
    return "银行卡"


_SELF_WALLET_MERCHANTS = (
    "支付宝小荷包", "余额宝", "余利宝", "蚂蚁星愿", "笔笔攒", "零钱通", "微信零钱通",
    "京东小金库", "朝朝宝", "活期+", "腾讯理财通", "理财通",
    "银证转账", "定期存款", "大额存单", "通知存款", "零存整取",
)
_SELF_WALLET_INCOME_HINTS = ("收益", "利息", "分红")


def _is_self_wallet_transfer(merchant, desc="", raw_cat="", io_=""):
    m = (merchant or "").strip()
    d = (desc or "").strip()
    c = (raw_cat or "").strip()
    # 收益/利息发放仍算收入，不算划转
    if io_ == "收入" and any(k in d or k in c for k in _SELF_WALLET_INCOME_HINTS):
        return False
    if any(k in m for k in _SELF_WALLET_MERCHANTS):
        return True
    if c == "账户存取":
        return True
    return False


class PasswordRequiredError(ValueError):
    """压缩包或 PDF 已加密，需要用户输入密码或密码错误。"""

    def __init__(self, message, wrong_password=False):
        super().__init__(message)
        self.wrong_password = wrong_password


def parse_amount(s):
    if s is None:
        return 0.0
    t = str(s).strip()
    # Remove currency symbols/codes/spaces before checking accounting parentheses like $(12.50)
    t = re.sub(
        r"(?:HK\$|NT\$|US\$|SG\$|AU\$|CA\$|S\$|A\$|C\$|[¥￥$€£円\s])|(?<![A-Za-z])(?:RMB|CNY|CNH|USD|HKD|EUR|GBP|JPY|SGD|AUD|CAD|TWD)(?![A-Za-z])",
        "",
        t,
        flags=re.IGNORECASE,
    ).strip()
    neg = False
    if len(t) >= 2 and t[0] == "(" and t[-1] == ")":
        neg = True
        t = t[1:-1].strip()
    if t.lower() in ("", "/", "nan", "inf", "+inf", "-inf", "infinity", "+infinity", "-infinity"):
        return 0.0
    # European decimal format: "1.234,56" or "12,50"
    if re.fullmatch(r"[+-]?\d{1,3}(?:\.\d{3})*,\d{1,2}", t) or re.fullmatch(r"[+-]?\d+,\d{1,2}", t):
        t = t.replace(".", "").replace(",", ".")
    else:
        t = t.replace(",", "")
    try:
        v = float(t)
    except ValueError:
        return 0.0
    if not math.isfinite(v):
        return 0.0
    return -abs(v) if neg else v


_ISO_TS_RE = re.compile(
    r"^(\d{4}-\d{2}-\d{2})T(\d{2}:\d{2}(?::\d{2})?)(?:\.\d+)?(?:Z|[+-]\d{2}:?\d{2})?$",
    re.IGNORECASE,
)
_SLASH_DATE_RE = re.compile(r"^(\d{1,2})[/.-](\d{1,2})[/.-](\d{4})\b")


def _infer_prefer_dmy(date_samples):
    for raw in date_samples:
        s = str(raw or "").strip().strip("\t").strip()
        m = _SLASH_DATE_RE.match(s)
        if not m:
            continue
        p1, p2 = int(m.group(1)), int(m.group(2))
        if p1 > 12 and p2 <= 12:
            return True
        if p2 > 12 and p1 <= 12:
            return False
    return False


def norm_time(s, prefer_dmy=False):
    s = str(s).strip().strip("\t").strip()
    m_iso = _ISO_TS_RE.match(s)
    if m_iso:
        s = f"{m_iso.group(1)} {m_iso.group(2)}"
    base_fmts = (
        "%Y-%m-%d %H:%M:%S", "%Y/%m/%d %H:%M:%S", "%Y.%m.%d %H:%M:%S",
        "%Y-%m-%d %H:%M", "%Y/%m/%d %H:%M", "%Y.%m.%d %H:%M",
        "%Y%m%d", "%Y-%m-%d", "%Y/%m/%d", "%Y.%m.%d",
    )
    dmy_fmts = (
        "%d/%m/%Y %H:%M:%S", "%d/%m/%Y %H:%M", "%d/%m/%Y", "%d-%m-%Y", "%d.%m.%Y",
    )
    mdy_fmts = (
        "%m/%d/%Y %H:%M:%S", "%m/%d/%Y %H:%M", "%m/%d/%Y", "%m-%d-%Y",
    )
    named_fmts = (
        "%d %b %Y", "%b %d, %Y", "%b %d %Y", "%d-%b-%Y", "%d %B %Y", "%B %d, %Y",
    )
    fmts = base_fmts + ((dmy_fmts + mdy_fmts) if prefer_dmy else (mdy_fmts + dmy_fmts)) + named_fmts
    for fmt in fmts:
        try:
            return datetime.strptime(s, fmt)
        except ValueError:
            pass
    return None


def _decode_head_bytes(raw):
    if not raw:
        return ""
    if len(raw) >= 4000 and b"\n" in raw:
        raw = raw.rsplit(b"\n", 1)[0]
    return decode_bytes(raw)


def decode_bytes(raw):
    for enc in ("utf-8-sig", "gb18030", "gbk"):
        try:
            return raw.decode(enc)
        except UnicodeDecodeError:
            continue
    return raw.decode("utf-8", errors="replace")


def find_header(rows, must_have):
    """rows: list[list[str]]，返回 (index, header_row)。"""
    for i, row in enumerate(rows):
        cells = [str(c).strip() for c in row if c is not None]
        if all(any(m == c or m in c for c in cells) for m in must_have):
            return i, [str(c).strip() for c in row]
    raise ValueError("找不到表头行：" + ", ".join(must_have))


# ---------------- 微信 ----------------

def _wechat_from_rows(rows):
    hi, header = find_header(rows, ["交易时间", "收/支", "金额(元)"])
    idx = {name: i for i, name in enumerate(header) if name}
    out = []
    for row in rows[hi + 1:]:
        if not row or not any(str(c or "").strip() for c in row):
            continue
        get = lambda key: (str(row[idx[key]]).strip() if key in idx and idx[key] < len(row) and row[idx[key]] is not None else "")
        t = norm_time(get("交易时间"))
        if not t:
            continue
        io_ = get("收/支")
        ttype = get("交易类型")
        merchant = get("交易对方")
        desc = get("商品")
        if io_ == "/":
            typ = "neutral"
        elif io_ == "收入":
            if "退款" in ttype:
                typ = "refund"
            elif _is_self_wallet_transfer(merchant, desc, ttype, io_):
                typ = "transfer"
            else:
                typ = "income"
        elif io_ == "支出":
            typ = "transfer" if _is_self_wallet_transfer(merchant, desc, ttype, io_) else "expense"
        else:
            typ = "neutral"
        out.append({
            "platform": PLATFORM_WECHAT,
            "time": t.strftime("%Y-%m-%d %H:%M:%S"),
            "date": t.strftime("%Y-%m-%d"),
            "type": typ,
            "amount": abs(parse_amount(get("金额(元)"))),
            "merchant": merchant,
            "desc": desc,
            "raw_cat": ttype,
            "pay": get("支付方式"),
            "status": get("当前状态"),
            "trade_no": get("交易单号"),
            "note": get("备注"),
        })
    return out


def parse_wechat_xlsx(path):
    import openpyxl
    _check_xlsx_zip_limits(path)
    wb = openpyxl.load_workbook(path, read_only=True, data_only=True)
    try:
        ws = wb[wb.sheetnames[0]]
        rows = [list(r) for r in ws.iter_rows(values_only=True)]
    finally:
        wb.close()   # read_only 模式必须显式关闭，否则 Windows 上文件句柄不释放
    return _wechat_from_rows(rows)


def parse_wechat_csv(path):
    text = decode_bytes(Path(path).read_bytes())
    rows = list(csv.reader(io.StringIO(text)))
    return _wechat_from_rows(rows)


# ---------------- 支付宝 ----------------

def _alipay_from_text(text):
    lines = text.splitlines()
    hi = next((i for i, l in enumerate(lines) if l.startswith("交易时间,")), None)
    if hi is None:
        for i, l in enumerate(lines):
            if "交易时间" in l and "收/支" in l and "交易订单号" in l:
                hi = i
                break
    if hi is None:
        raise ValueError("支付宝账单找不到表头")
    reader = csv.reader(io.StringIO("\n".join(lines[hi:])))
    rows = list(reader)
    header = [c.strip() for c in rows[0]]
    idx = {name: i for i, name in enumerate(header)}

    out = []
    for row in rows[1:]:
        if not row or not any(str(c or "").strip() for c in row):
            continue
        get = lambda key: (str(row[idx[key]]).strip() if key in idx and idx[key] < len(row) and row[idx[key]] is not None else "")
        t = norm_time(get("交易时间"))
        if not t:
            continue
        io_ = get("收/支")
        cat = get("交易分类")
        status = get("交易状态")
        merchant = get("交易对方")
        desc = get("商品说明")
        if io_ == "支出":
            if status == "交易关闭":
                typ = "neutral"
            elif _is_self_wallet_transfer(merchant, desc, cat, io_):
                typ = "transfer"
            else:
                typ = "expense"
        elif io_ == "收入":
            if status == "交易关闭":
                typ = "neutral"
            elif "退款" in cat or "退款" in desc or "退款" in status:
                typ = "refund"
            elif _is_self_wallet_transfer(merchant, desc, cat, io_):
                typ = "transfer"
            else:
                typ = "income"
        else:  # 不计收支
            if cat == "投资理财":
                typ = "investment"
            elif cat == "信用借还":
                typ = "repayment"
            elif cat == "退款" or status == "退款成功":
                typ = "refund"
            else:
                typ = "neutral"
        trade_no = get("交易订单号").strip().replace("\t", "")
        out.append({
            "platform": PLATFORM_ALIPAY,
            "time": t.strftime("%Y-%m-%d %H:%M:%S"),
            "date": t.strftime("%Y-%m-%d"),
            "type": typ,
            "amount": abs(parse_amount(get("金额"))),
            "merchant": merchant,
            "desc": desc,
            "raw_cat": cat,
            "pay": get("收/付款方式"),
            "status": status,
            "trade_no": trade_no,
            "note": get("备注"),
        })
    return out


def parse_alipay_csv(path):
    return _alipay_from_text(decode_bytes(Path(path).read_bytes()))


MAX_ZIP_MEMBERS = 50
MAX_ZIP_UNCOMPRESSED_BYTES = 50 * 1024 * 1024
MAX_ZIP_NEST_DEPTH = 2


def _check_zip_limits(z):
    infos = [i for i in z.infolist() if not i.is_dir()]
    if len(infos) > MAX_ZIP_MEMBERS:
        raise ValueError(f"压缩包成员数量超过上限 ({MAX_ZIP_MEMBERS})")
    total = sum(int(i.file_size or 0) for i in infos)
    if total > MAX_ZIP_UNCOMPRESSED_BYTES:
        raise ValueError("压缩包解压后总大小超过 50MB 上限")
    return infos


def _decode_zip_name(info):
    if info.flag_bits & 0x800:
        return info.filename
    try:
        return info.filename.encode("cp437").decode("gb18030")
    except (UnicodeEncodeError, UnicodeDecodeError):
        return info.filename


def _parse_aes_extra(extra):
    pos = 0
    n = len(extra or b"")
    while pos + 4 <= n:
        tag, size = struct.unpack_from("<HH", extra, pos)
        pos += 4
        if pos + size > n:
            break
        if tag == 0x9901 and size >= 7:
            vendor_ver, _vendor_id, strength, actual_comp = struct.unpack_from("<H2sBH", extra, pos)
            return vendor_ver, strength, actual_comp
        pos += size
    return None


def _aes_ctr_xor_le(enc_key, data):
    from cryptography.hazmat.primitives.ciphers import Cipher, algorithms, modes
    cipher = Cipher(algorithms.AES(enc_key), modes.ECB()).encryptor()
    out = bytearray()
    n = len(data)
    counter = 1
    chunk_blocks = 4096
    pos = 0
    while pos < n:
        end = min(pos + chunk_blocks * 16, n)
        seg = data[pos:end]
        blocks = (len(seg) + 15) // 16
        ctr_buf = b"".join((counter + i).to_bytes(16, "little") for i in range(blocks))
        counter += blocks
        ks = cipher.update(ctr_buf)[:len(seg)]
        x = (int.from_bytes(seg, "big") ^ int.from_bytes(ks, "big")).to_bytes(len(seg), "big")
        out.extend(x)
        pos = end
    return bytes(out)


def _read_aes_zip_member(zip_path, info, remaining, password):
    if not password:
        raise PasswordRequiredError("该压缩包已加密，请输入解压密码", wrong_password=False)
    aes = _parse_aes_extra(info.extra)
    if not aes:
        raise ValueError("不支持的压缩包 AES 扩展格式")
    _vendor_ver, strength, actual_comp = aes
    key_len = {1: 16, 2: 24, 3: 32}.get(strength)
    if not key_len:
        raise ValueError(f"不支持的压缩包 AES 强度: {strength}")
    salt_len = key_len // 2
    if int(info.compress_size or 0) > MAX_ZIP_UNCOMPRESSED_BYTES + 1024:
        raise ValueError("压缩包解压后总大小超过 50MB 上限")
    with (io.BytesIO(zip_path) if isinstance(zip_path, (bytes, bytearray)) else open(zip_path, "rb")) as f:
        f.seek(info.header_offset)
        lh = f.read(30)
        if len(lh) < 30 or struct.unpack_from("<I", lh, 0)[0] != 0x04034B50:
            raise ValueError("压缩包文件头损坏")
        fname_len, extra_len = struct.unpack_from("<HH", lh, 26)
        f.seek(fname_len + extra_len, 1)
        payload = f.read(info.compress_size)
    min_len = salt_len + 2 + 10
    if len(payload) < min_len:
        raise ValueError("压缩包加密数据不完整")
    salt = payload[:salt_len]
    pw_verify = payload[salt_len:salt_len + 2]
    ciphertext = payload[salt_len + 2:-10]
    auth_code = payload[-10:]

    pwd_candidates = [password.encode("utf-8")]
    if not password.isascii():
        try:
            g = password.encode("gb18030")
            if g not in pwd_candidates:
                pwd_candidates.append(g)
        except UnicodeEncodeError:
            pass

    enc_key = None
    for pwd_bytes in pwd_candidates:
        dk = hashlib.pbkdf2_hmac("sha1", pwd_bytes, salt, 1000, 2 * key_len + 2)
        cand_enc = dk[:key_len]
        cand_auth = dk[key_len:2 * key_len]
        cand_verify = dk[2 * key_len:]
        if not hmac.compare_digest(pw_verify, cand_verify):
            continue
        mac = hmac.new(cand_auth, ciphertext, hashlib.sha1).digest()[:10]
        if hmac.compare_digest(mac, auth_code):
            enc_key = cand_enc
            break
    if enc_key is None:
        raise PasswordRequiredError("解压密码错误，请重新输入", wrong_password=True)

    try:
        plaintext = _aes_ctr_xor_le(enc_key, ciphertext)
    except ImportError as e:
        raise ValueError("缺少 AES 解密组件 cryptography，无法解压该加密账单") from e

    if actual_comp == 0:
        if len(plaintext) > remaining:
            raise ValueError("压缩包解压后总大小超过 50MB 上限")
        return plaintext, remaining - len(plaintext)
    if actual_comp == 8:
        dec = zlib.decompressobj(-15)
        out = dec.decompress(plaintext, remaining + 1)
        if len(out) > remaining or dec.unconsumed_tail:
            raise ValueError("压缩包解压后总大小超过 50MB 上限")
        tail = dec.flush()
        if len(out) + len(tail) > remaining:
            raise ValueError("压缩包解压后总大小超过 50MB 上限")
        data = out + tail
        return data, remaining - len(data)
    raise ValueError(f"不支持的压缩包内压缩方式: {actual_comp}")


def _read_zip_member(z, info, remaining, password=None, zip_path=None):
    if int(info.file_size or 0) > remaining:
        raise ValueError("压缩包解压后总大小超过 50MB 上限")
    is_enc = bool(info.flag_bits & 0x1)
    if is_enc and not password:
        raise PasswordRequiredError("该压缩包已加密，请输入解压密码", wrong_password=False)
    if info.compress_type == 99:
        if not zip_path:
            raise ValueError("缺少压缩包路径，无法解压 AES 加密文件")
        return _read_aes_zip_member(zip_path, info, remaining, password)

    pwd_candidates = [None]
    if is_enc:
        pwd_candidates = [password.encode("utf-8")]
        if not password.isascii():
            try:
                g = password.encode("gb18030")
                if g not in pwd_candidates:
                    pwd_candidates.append(g)
            except UnicodeEncodeError:
                pass

    last_err = None
    for pwd in pwd_candidates:
        chunks = []
        got = 0
        try:
            with z.open(info, "r", pwd=pwd) as f:
                while True:
                    buf = f.read(65536)
                    if not buf:
                        break
                    got += len(buf)
                    if got > remaining:
                        raise ValueError("压缩包解压后总大小超过 50MB 上限")
                    chunks.append(buf)
            return b"".join(chunks), remaining - got
        except (RuntimeError, zlib.error, zipfile.BadZipFile) as e:
            if not is_enc:
                raise
            last_err = e
    raise PasswordRequiredError("解压密码错误，请重新输入", wrong_password=True) from last_err


_WIN_BAD_CHARS_RE = re.compile(r'[<>:"/\\|?*\x00-\x1f]')
_WIN_RESERVED_RE = re.compile(r"^(?:CON|PRN|AUX|NUL|COM[1-9]|LPT[1-9])(?:\.|$)", re.IGNORECASE)


def _safe_archive_name(name, fallback="bill"):
    base = Path(str(name or "").replace("\\", "/")).name
    base = _WIN_BAD_CHARS_RE.sub("_", base).strip().strip(".")
    if not base:
        return fallback
    if _WIN_RESERVED_RE.match(base):
        base = "_" + base
    return base


def _check_xlsx_zip_limits(source, max_members=2000, max_bytes=MAX_ZIP_UNCOMPRESSED_BYTES):
    """在 openpyxl 打开前校验 XLSX 内部 ZIP 成员数与解压体积，防范 XML 压缩炸弹。"""
    z_in = io.BytesIO(source) if isinstance(source, (bytes, bytearray)) else source
    try:
        with zipfile.ZipFile(z_in, "r") as z:
            infos = z.infolist()
            if len(infos) > max_members:
                raise ValueError(f"XLSX 文件结构异常（成员数超过 {max_members}）")
            if sum(i.file_size for i in infos) > max_bytes:
                raise ValueError("XLSX 解压体积超过 50MB 上限")
    except zipfile.BadZipFile as e:
        raise ValueError("无效或损坏的 XLSX 文件") from e


def _write_decrypted_pdf_bytes(reader):
    try:
        from pypdf import PdfWriter
        writer = PdfWriter()
        for page in reader.pages:
            writer.add_page(page)
        buf = io.BytesIO()
        writer.write(buf)
        return buf.getvalue()
    except Exception:
        return None


def _parse_zip_with_meta(path, password=None):
    out = []
    archive_files = []
    skipped_invalid = 0
    skipped_zip = 0
    total_entries = 0
    remaining = MAX_ZIP_UNCOMPRESSED_BYTES
    detected_plats = []

    def _add_plat(p):
        if p and p not in detected_plats:
            detected_plats.append(p)

    def _walk_zip(source, stem, depth):
        nonlocal skipped_invalid, skipped_zip, total_entries, remaining
        z_in = io.BytesIO(source) if isinstance(source, (bytes, bytearray)) else source
        try:
            zf_ctx = zipfile.ZipFile(z_in)
        except zipfile.BadZipFile as e:
            raise ValueError(f"压缩包损坏或格式不支持：{Path(str(stem)).name}") from e
        with zf_ctx as z:
            infos = _check_zip_limits(z)
            total_entries += len(infos)
            if total_entries > MAX_ZIP_MEMBERS:
                raise ValueError(f"压缩包成员数量超过上限 ({MAX_ZIP_MEMBERS})")
            supported = []
            for info in infos:
                member_name = _decode_zip_name(info)
                if member_name.startswith("__MACOSX/") or "/__MACOSX/" in member_name:
                    skipped_zip += 1
                    continue
                low = member_name.lower()
                if low.endswith((".csv", ".xlsx", ".pdf")) or (low.endswith(".zip") and depth < MAX_ZIP_NEST_DEPTH):
                    supported.append((info, member_name))
                else:
                    skipped_zip += 1
            if not supported and depth == 0:
                raise ValueError("压缩包里没有 CSV / XLSX / PDF 账单文件")
            for info, member_name in supported:
                raw, remaining = _read_zip_member(z, info, remaining, password=password, zip_path=source)
                low = member_name.lower()
                if low.endswith(".zip"):
                    inner_name = Path(member_name.replace("\\", "/")).name
                    try:
                        _walk_zip(raw, inner_name, depth + 1)
                    except PasswordRequiredError as e:
                        msg = (
                            f"内层压缩包 {inner_name} 解压密码错误，请重新输入"
                            if e.wrong_password
                            else f"内层压缩包 {inner_name} 已加密，请输入解压密码"
                        )
                        raise PasswordRequiredError(msg, wrong_password=e.wrong_password) from e
                    continue
                suffix_m = Path(member_name).suffix
                safe_name = _safe_archive_name(member_name, fallback=f"bill{suffix_m}")
                if low.endswith(".csv"):
                    text = decode_bytes(raw)
                    head = text[:4000]
                    if "交易分类" in head and "收/支" in head:
                        out.extend(_alipay_from_text(text))
                        _add_plat(PLATFORM_ALIPAY)
                    elif "交易类型" in head and "收/支" in head:
                        rows = list(csv.reader(io.StringIO(text)))
                        out.extend(_wechat_from_rows(rows))
                        _add_plat(PLATFORM_WECHAT)
                    elif _is_bank_csv_head(head):
                        rows = list(csv.reader(io.StringIO(text)))
                        parsed_rows, sk = _bank_from_rows_with_meta(
                            rows, bank_hint=_detect_bank_name(stem + "\n" + member_name)
                        )
                        out.extend(parsed_rows)
                        skipped_invalid += sk
                        _add_plat(PLATFORM_BANK)
                    else:
                        raise ValueError(f"无法识别压缩包内的 CSV 格式：{member_name}")
                    archive_files.append((safe_name, raw))
                elif low.endswith(".xlsx"):
                    import openpyxl
                    _check_xlsx_zip_limits(raw)
                    plat_x = _detect_xlsx_platform(raw)
                    wb = openpyxl.load_workbook(io.BytesIO(raw), read_only=True, data_only=True)
                    try:
                        ws = wb[wb.sheetnames[0]]
                        rows = [list(r) for r in ws.iter_rows(values_only=True)]
                    finally:
                        wb.close()
                    if plat_x == PLATFORM_WECHAT:
                        out.extend(_wechat_from_rows(rows))
                        _add_plat(PLATFORM_WECHAT)
                    else:
                        parsed_rows, sk = _bank_from_rows_with_meta(
                            rows, bank_hint=_detect_bank_name(stem + "\n" + member_name)
                        )
                        out.extend(parsed_rows)
                        skipped_invalid += sk
                        _add_plat(PLATFORM_BANK)
                    archive_files.append((safe_name, raw))
                elif low.endswith(".pdf"):
                    try:
                        pdf_rows, plain_bytes = _parse_bank_pdf_bytes(raw, password=password, return_plain=True)
                    except PasswordRequiredError as e:
                        if password:
                            raise PasswordRequiredError(
                                "压缩包内 PDF 密码与压缩包密码不同，请先解压后再单独导入该 PDF",
                                wrong_password=True,
                            ) from e
                        raise
                    out.extend(pdf_rows)
                    _add_plat(PLATFORM_BANK)
                    archive_files.append((safe_name, plain_bytes if plain_bytes is not None else raw))

    _walk_zip(path, Path(path).name, 0)
    if not out:
        raise ValueError("未解析到账单明细行")
    return (" / ".join(detected_plats) if detected_plats else PLATFORM_ALIPAY), out, {
        "skipped_invalid": skipped_invalid,
        "skipped_zip_entries": skipped_zip,
        "archive_files": archive_files,
    }


def parse_alipay_zip(path, password=None):
    _, rows, _ = _parse_zip_with_meta(path, password=password)
    return rows


def _parse_alipay_zip_meta(path, password=None):
    _, rows, meta = _parse_zip_with_meta(path, password=password)
    return rows, meta["skipped_zip_entries"]


# ---------------- 通用银行卡（PDF / CSV / XLSX） ----------------

BANK_ROW_RE = re.compile(
    r"^\s*(\d+)\s+(\S+)\s+(\d{8})\s+(-?[\d,]+\.\d{2})\s+([\d,]+\.\d{2})\s*(.*)$"
)
CMB_ROW_RE = re.compile(
    r"^\s*(\d{4}-\d{2}-\d{2})\s+(CNY|RMB|USD|HKD|EUR|GBP|JPY|SGD|AUD|CAD|TWD)\s+([+-]?[\d,]+\.\d{2})\s+([\d,]+\.\d{2})\s+(\S+)\s*(.*)$",
    re.IGNORECASE,
)
GENERIC_BANK_ROW_RE = re.compile(
    r"^\s*(\d{4}[-/]\d{2}[-/]\d{2}|\d{8})\s+([+-][\d,]+\.\d{2})\s+([\d,]+\.\d{2})\s*(.*)$"
)


def _classify_bank_txn(summary, amount, counterparty):
    s = (summary or "").strip()
    cp = (counterparty or "").strip()
    if s == "银联入账" and any(k in cp for k in ("支付宝", "蚂蚁", "基金", "余额宝", "财付通", "微信")):
        return "transfer"
    if s in ("薪金报酬", "其他款项", "银联入账"):
        return "income"
    if s == "消费退货":
        return "refund"
    if s in ("基金申购", "基金赎回"):
        return "investment"
    if s == "还款":
        return "expense" if "白条" in cp else "repayment"
    if s in ("充值", "支付机构提现"):
        return "transfer"
    if s in ("消费", "有卡自助消费"):
        if amount < 0 and "***账户" in cp:
            return "repayment"
        return "expense" if amount < 0 else "refund"
    if s == "其他":
        return "neutral"
    if any(k in cp for k in ("小荷包", "余额宝", "余利宝", "零钱通")) and not any(k in s for k in ("利息", "收益", "分红")):
        return "transfer"
    # 通用银行摘要兜底
    s_low = s.lower()
    cp_low = cp.lower()
    if any(k in s for k in ("工资", "代发", "薪资", "奖金", "利息", "结息", "分红")) and amount > 0:
        return "income"
    if any(k in s for k in ("退款", "退货", "冲正", "退费")):
        return "refund"
    if any(k in s for k in ("理财", "申购", "赎回", "银证")):
        return "investment"
    if any(k in s for k in ("转账", "汇款", "跨行转", "行内转", "提现", "快捷转")):
        return "transfer"
    if any(k in s for k in ("快捷支付", "网上支付", "银联支付", "财付通", "支付宝", "微信", "美团")):
        return "expense" if amount < 0 else "refund"
    # English bank / credit-card statement fallbacks
    if any(k in s_low for k in ("refund", "return", "chargeback", "reversal")):
        return "refund"
    if any(k in s_low for k in ("payment thank you", "autopay", "credit card payment", "card payment", "online payment", "mobile payment", "ach payment", "bill payment")) and amount > 0:
        return "repayment"
    if s_low.startswith("payment ") and amount > 0:
        return "repayment"
    if any(k in s_low for k in ("topup", "top-up", "top up", "to vault", "from vault", "savings transfer", "internal transfer", "bank transfer", "transfer")):
        return "transfer"
    if any(k in s_low or k in cp_low for k in ("vanguard", "fidelity", "schwab", "brokerage", "etf purchase", "etf sale")):
        return "investment"
    if any(k in s_low for k in ("payroll", "salary", "direct deposit", "dividend", "interest")) and amount > 0:
        return "income"
    if amount < 0:
        return "expense"
    if amount > 0:
        return "income"
    return "neutral"


def _make_bank_txn(ymd, summary, amount, amount_s, balance_s, counterparty, place="", pay="银行卡", occ_map=None, currency="CNY"):
    t = norm_time(ymd)
    if not t:
        return None
    summary = (summary or "").strip() or "交易"
    counterparty = (counterparty or "").strip()
    typ = _classify_bank_txn(summary, amount, counterparty)
    base_key = f"{summary}|{ymd}|{amount_s}|{balance_s}|{counterparty}"
    if occ_map is not None:
        occ = occ_map.get(base_key, 0)
        occ_map[base_key] = occ + 1
        # 同文件出现序号：保证同一份文件内容重复导入幂等，同时保留同日同额多笔真实消费
        fp_src = f"{base_key}#{occ}"
    else:
        fp_src = base_key
    key = hashlib.sha1(fp_src.encode("utf-8")).hexdigest()[:16]
    note = counterparty
    if "白条" in counterparty:
        note = "京东白条"
    elif "抖音月付" in counterparty:
        note = "抖音月付"
    elif "月付" in counterparty:
        note = "美团月付"
    out_row = {
        "platform": PLATFORM_BANK,
        "time": t.strftime("%Y-%m-%d %H:%M:%S"),
        "date": t.strftime("%Y-%m-%d"),
        "type": typ,
        "amount": abs(amount),
        "merchant": counterparty or place,
        "desc": summary,
        "raw_cat": summary,
        "pay": pay,
        "status": "",
        "trade_no": "B" + key,
        "note": note,
        "_signed": amount,
    }
    cur = _parse_currency(currency)
    if cur != "CNY":
        out_row["currency"] = cur
    return out_row


def _bank_from_text(text):
    bank_hint = _detect_bank_name(text)
    lines = text.splitlines()
    pdf_cur = _detect_preamble_currency(lines[:30]) or "CNY"
    out_ccb, out_cmb, out_gen = [], [], []
    occ_ccb, occ_cmb, occ_gen = {}, {}, {}
    for line in lines:
        m = BANK_ROW_RE.match(line)
        if m:
            _, summary, ymd, amount_s, balance_s, tail = m.groups()
            tail = tail.strip()
            place, counterparty = tail.split(" ", 1) if " " in tail else (tail, "")
            pay = bank_hint if bank_hint != "银行卡" else "建设银行储蓄卡"
            row = _make_bank_txn(ymd, summary, parse_amount(amount_s), amount_s, balance_s, counterparty, place, pay=pay, occ_map=occ_ccb, currency=pdf_cur)
            if row:
                out_ccb.append(row)
            continue
        m = CMB_ROW_RE.match(line)
        if m:
            ymd_s, cur_s, amount_s, balance_s, summary, counterparty = m.groups()
            pay = bank_hint if bank_hint != "银行卡" else "招商银行储蓄卡"
            row = _make_bank_txn(ymd_s.replace("-", ""), summary, parse_amount(amount_s), amount_s, balance_s, counterparty, pay=pay, occ_map=occ_cmb, currency=cur_s)
            if row:
                out_cmb.append(row)
            continue
        m = GENERIC_BANK_ROW_RE.match(line)
        if m:
            ymd_s, amount_s, balance_s, tail = m.groups()
            tail = tail.strip()
            summary, counterparty = tail.split(" ", 1) if " " in tail else (tail, "")
            row = _make_bank_txn(re.sub(r"[-/]", "", ymd_s), summary, parse_amount(amount_s), amount_s, balance_s, counterparty, pay=bank_hint, occ_map=occ_gen, currency=pdf_cur)
            if row:
                out_gen.append(row)
    out = out_ccb or out_cmb or out_gen
    if not out:
        raise ValueError("未识别到银行流水明细（PDF 可能是扫描件，或该银行 PDF 版式暂未适配；建议改导银行 CSV/XLSX 账单）")
    return out


_BANK_DATE_KEYS = (
    "交易日期", "记账日期", "交易时间", "发生日期", "日期",
    "transaction date", "trans date", "posting date", "post date", "value date", "date",
)
_BANK_AMT_KEYS = (
    "发生额", "交易金额", "金额", "收支金额", "记账金额",
    "transaction amount", "amount",
)
_BANK_DIR_KEYS = (
    "借贷标志", "借/贷", "收/支", "收支标志", "收支", "交易方向",
    "debit/credit", "credit/debit", "dr/cr", "d/c", "direction", "type",
)
_BANK_IN_KEYS = (
    "收入", "收入金额", "贷方发生额", "存入", "转入金额", "贷方金额", "贷方",
    "money in", "paid in", "credit amount", "deposits", "deposit", "credit",
)
_BANK_OUT_KEYS = (
    "支出", "支出金额", "借方发生额", "支取", "转出金额", "借方金额", "借方",
    "money out", "paid out", "debit amount", "withdrawals", "withdrawal", "debit",
)
_BANK_SUM_KEYS = (
    "摘要", "交易摘要", "业务摘要", "交易类型", "交易说明", "用途", "附言", "备注",
    "description", "details", "narrative", "particulars", "memo", "reference", "remarks", "note",
)
_BANK_CP_KEYS = (
    "对方户名", "交易对方", "对方账号名称", "对方名称", "对手信息", "对方单位", "商户名称", "对方",
    "merchant", "payee", "counterparty", "vendor", "name",
)
_BANK_BAL_KEYS = (
    "余额", "账户余额", "本次余额", "联机余额",
    "running balance", "account balance", "balance",
)
_BANK_CUR_KEYS = (
    "币种", "货币", "交易币种", "记账币种",
    "currency", "curr", "ccy",
)
_BANK_SPLIT_REJECT = ("card", "debit/credit", "credit/debit", "dr/cr", "借/贷")
_GENERIC_BANK_SUMMARIES = (
    "交易", "消费", "转账", "充值", "还款", "工资", "银联入账", "消费退货", "其他", "有卡自助消费",
)


def _find_col(header, candidates, reject=(), exclude=()):
    hdr_low = [str(h or "").strip().lower() for h in header]
    rej_low = tuple(r.lower() for r in reject)
    excl = set(exclude)
    for key in candidates:
        kl = key.lower()
        for i, hl in enumerate(hdr_low):
            if i in excl or (rej_low and any(r in hl for r in rej_low)):
                continue
            if hl == kl:
                return i
    for key in candidates:
        kl = key.lower()
        for i, hl in enumerate(hdr_low):
            if i in excl or (rej_low and any(r in hl for r in rej_low)):
                continue
            if kl in hl:
                return i
    return None


def _bank_header_from_rows(rows):
    for i, row in enumerate(rows[:40]):
        header = [str(c).strip() if c is not None else "" for c in row]
        if not any(header):
            continue
        c_date = _find_col(header, _BANK_DATE_KEYS)
        c_amt = _find_col(header, _BANK_AMT_KEYS)
        c_in = _find_col(header, _BANK_IN_KEYS, reject=_BANK_SPLIT_REJECT)
        c_out = _find_col(header, _BANK_OUT_KEYS, reject=_BANK_SPLIT_REJECT)
        if c_in is not None and c_out is not None and c_in == c_out:
            c_in = c_out = None
        if c_date is not None and (c_amt is not None or (c_in is not None and c_out is not None)):
            return i, header, c_date, c_amt, c_in, c_out
    return None


def _bank_from_rows_with_meta(rows, bank_hint="银行卡"):
    hit = _bank_header_from_rows(rows)
    if not hit:
        raise ValueError("未识别到银行账单表头（需包含日期列与金额/收入/支出列）")
    hi, header, c_date, c_amt, c_in, c_out = hit
    if c_in is not None and c_out is not None and c_in == c_out:
        c_in = c_out = None
    if bank_hint == "银行卡" and hi > 0:
        head_text = "\n".join(" ".join(str(c) for c in r if c is not None) for r in rows[:hi])
        bank_hint = _detect_bank_name(head_text)
    c_dir = _find_col(header, _BANK_DIR_KEYS)
    c_sum = _find_col(header, _BANK_SUM_KEYS)
    c_cp = _find_col(header, _BANK_CP_KEYS)
    c_bal = _find_col(header, _BANK_BAL_KEYS)
    c_cur = _find_col(header, _BANK_CUR_KEYS)
    cell = lambda row, idx: (str(row[idx]).strip() if idx is not None and idx < len(row) and row[idx] is not None else "")
    prefer_dmy = _infer_prefer_dmy(cell(r, c_date) for r in rows[hi + 1:])
    header_cur = None
    for ci in (c_amt, c_in, c_out):
        if ci is not None and ci < len(header):
            header_cur = _detect_currency(header[ci], allow_yen_as_cny=True)
            if header_cur:
                break
    if not header_cur and hi > 0:
        header_cur = _detect_preamble_currency(
            [" ".join(str(c) for c in r if c is not None) for r in rows[:hi]]
        )
    out = []
    occ_map = {}
    skipped_invalid = 0
    for row in rows[hi + 1:]:
        if not row or not any(str(c).strip() for c in row if c is not None):
            continue
        dt = norm_time(cell(row, c_date), prefer_dmy=prefer_dmy)
        if not dt:
            skipped_invalid += 1
            continue
        if c_in is not None and c_out is not None:
            raw_in = cell(row, c_in)
            raw_out = cell(row, c_out)
            in_val = abs(parse_amount(raw_in))
            out_val = abs(parse_amount(raw_out))
            if in_val == 0 and out_val == 0:
                skipped_invalid += 1
                continue
            if in_val > 0 and out_val == 0:
                amount = in_val
                amt_raw = raw_in
            elif out_val > 0:
                amount = -out_val
                amt_raw = raw_out
            else:
                amount = in_val
                amt_raw = raw_in
            amount_s = f"{amount:.2f}"
        else:
            raw_amt = cell(row, c_amt)
            amt_raw = raw_amt
            val = parse_amount(raw_amt)
            if val == 0:
                skipped_invalid += 1
                continue
            d_flag = cell(row, c_dir).strip().upper()
            if d_flag in ("借", "借方", "支", "支出", "转出", "扣款", "付", "付款", "D", "DR", "DEBIT", "DEBITED", "WITHDRAWAL", "OUT", "EXPENSE", "SALE", "PURCHASE", "CARD_PAYMENT", "FEE", "CHARGE") or any(k in d_flag for k in ("借方", "支出", "转出")):
                amount = -abs(val)
            elif d_flag == "PAYMENT":
                amount = val if val < 0 else abs(val)
            elif d_flag in ("贷", "贷方", "收", "收入", "转入", "入账", "C", "CR", "CREDIT", "CREDITED", "DEPOSIT", "IN", "INCOME", "REFUND", "RETURN", "REVERSAL", "TOPUP", "TOP-UP", "CARD_REFUND") or any(k in d_flag for k in ("贷方", "收入", "转入")):
                amount = abs(val)
            else:
                amount = val
            amount_s = f"{amount:.2f}"
        summary = cell(row, c_sum) or "交易"
        if c_dir is not None:
            d_raw = cell(row, c_dir).strip()
            if d_raw.upper() in ("REFUND", "RETURN", "REVERSAL", "PAYMENT", "TOPUP", "TOP-UP", "CARD_PAYMENT", "TRANSFER", "CARD_REFUND") and d_raw.upper() not in summary.upper():
                summary = f"{d_raw} {summary}".strip()
        counterparty = cell(row, c_cp)
        if c_cp is None and summary not in _GENERIC_BANK_SUMMARIES:
            counterparty = summary
        balance_s = cell(row, c_bal)
        col_cur = _detect_currency(cell(row, c_cur), allow_yen_as_cny=True) if c_cur is not None else None
        amt_cur = _detect_currency(amt_raw, allow_yen_as_cny=False)
        bal_cur = _detect_currency(balance_s, allow_yen_as_cny=False)
        cur_code = col_cur or amt_cur or header_cur or bal_cur or "CNY"
        rec = _make_bank_txn(dt.strftime("%Y%m%d"), summary, amount, amount_s, balance_s, counterparty, pay=bank_hint, occ_map=occ_map, currency=cur_code)
        if rec:
            out.append(rec)
    if not out:
        raise ValueError("未解析到银行流水明细行")
    return out, skipped_invalid


def _bank_from_rows(rows, bank_hint="银行卡"):
    out, _ = _bank_from_rows_with_meta(rows, bank_hint=bank_hint)
    return out


def parse_bank_csv(path):
    text = decode_bytes(Path(path).read_bytes())
    rows = list(csv.reader(io.StringIO(text)))
    return _bank_from_rows(rows, bank_hint=_detect_bank_name(Path(path).name))


def parse_bank_xlsx(path):
    import openpyxl
    _check_xlsx_zip_limits(path)
    wb = openpyxl.load_workbook(path, read_only=True, data_only=True)
    try:
        ws = wb[wb.sheetnames[0]]
        rows = [list(r) for r in ws.iter_rows(values_only=True)]
    finally:
        wb.close()
    return _bank_from_rows(rows, bank_hint=_detect_bank_name(Path(path).name))


def _parse_bank_pdf_bytes(raw_bytes, password=None, return_plain=False):
    from pypdf import PdfReader
    reader = PdfReader(io.BytesIO(raw_bytes))
    was_encrypted = bool(reader.is_encrypted)
    if was_encrypted:
        if not password:
            try:
                unlocked_empty = bool(reader.decrypt(""))
            except Exception:
                unlocked_empty = False
            if not unlocked_empty:
                raise PasswordRequiredError("银行账单 PDF 已加密，请输入打开密码", wrong_password=False)
        else:
            try:
                res = reader.decrypt(password)
            except Exception as e:
                raise ValueError(f"无法解密 PDF（可能缺少解密依赖）: {e}") from e
            if not res:
                raise PasswordRequiredError("PDF 密码错误，请重新输入", wrong_password=True)
    text = "\n".join((p.extract_text() or "") for p in reader.pages)
    rows = _bank_from_text(text)
    if return_plain:
        plain = _write_decrypted_pdf_bytes(reader) if was_encrypted else raw_bytes
        return rows, plain
    return rows


def parse_bank_pdf(path, password=None):
    return _parse_bank_pdf_bytes(Path(path).read_bytes(), password=password)


def parse_bank_zip(path, password=None):
    _, rows, _ = _parse_zip_with_meta(path, password=password)
    return rows


def _parse_bank_zip_meta(path, password=None):
    _, rows, meta = _parse_zip_with_meta(path, password=password)
    return rows, meta


# ---------------- 入口 ----------------

def _is_bank_csv_head(head):
    try:
        rows = list(csv.reader(io.StringIO(head)))
        return _bank_header_from_rows(rows) is not None
    except Exception:
        return False


def _detect_xlsx_platform(path_or_bytes):
    import openpyxl
    _check_xlsx_zip_limits(path_or_bytes)
    src = io.BytesIO(path_or_bytes) if isinstance(path_or_bytes, (bytes, bytearray)) else path_or_bytes
    wb = openpyxl.load_workbook(src, read_only=True, data_only=True)
    try:
        ws = wb[wb.sheetnames[0]]
        rows = []
        for i, r in enumerate(ws.iter_rows(values_only=True)):
            rows.append(list(r))
            if i >= 30:
                break
    finally:
        wb.close()
    for row in rows:
        cells = [str(c).strip() for c in row if c is not None]
        if all(any(m == c or m in c for c in cells) for m in ("交易时间", "收/支", "金额(元)")):
            return PLATFORM_WECHAT
    if _bank_header_from_rows(rows) is not None:
        return PLATFORM_BANK
    return PLATFORM_WECHAT


def detect_platform(path):
    p = Path(path)
    suffix = p.suffix.lower()
    if suffix == ".pdf":
        return PLATFORM_BANK
    if suffix == ".xlsx":
        if p.exists():
            try:
                return _detect_xlsx_platform(p)
            except Exception:
                pass
        return PLATFORM_WECHAT
    if suffix == ".zip":
        if p.exists():
            try:
                with zipfile.ZipFile(p) as z:
                    infos = _check_zip_limits(z)
                    raw_names = [i.filename for i in infos]
                    names = [n.lower() for n in raw_names]
                    has_pdf = any(n.endswith(".pdf") for n in names)
                    csv_names = [n for n in raw_names if n.lower().endswith(".csv")]
                    xlsx_names = [n for n in raw_names if n.lower().endswith(".xlsx")]
                    if has_pdf and not csv_names and not xlsx_names:
                        return PLATFORM_BANK
                    if csv_names:
                        with z.open(csv_names[0]) as fp:
                            head = _decode_head_bytes(fp.read(4000))
                        if "交易分类" in head and "收/支" in head:
                            return PLATFORM_ALIPAY
                        if "交易类型" in head and "收/支" in head:
                            return PLATFORM_WECHAT
                        if _is_bank_csv_head(head):
                            return PLATFORM_BANK
                    if xlsx_names:
                        xinfo = z.getinfo(xlsx_names[0])
                        with z.open(xinfo) as xfp:
                            chunks = []
                            got = 0
                            while True:
                                buf = xfp.read(65536)
                                if not buf:
                                    break
                                got += len(buf)
                                if got > MAX_ZIP_UNCOMPRESSED_BYTES:
                                    raise ValueError("压缩包内 XLSX 解压体积超过 50MB 上限")
                                chunks.append(buf)
                        return _detect_xlsx_platform(b"".join(chunks))
            except Exception:
                pass
        return PLATFORM_ALIPAY
    if suffix == ".csv":
        with open(p, "rb") as fp:
            head = _decode_head_bytes(fp.read(4000))
        if "交易分类" in head and "收/支" in head:
            return PLATFORM_ALIPAY
        if "交易类型" in head and "收/支" in head:
            return PLATFORM_WECHAT
        if _is_bank_csv_head(head):
            return PLATFORM_BANK
    return None


def parse_file_with_meta(path, password=None):
    suffix = Path(path).suffix.lower()
    meta = {"skipped_invalid": 0, "skipped_zip_entries": 0}
    if suffix == ".zip":
        platform, rows, zm = _parse_zip_with_meta(path, password=password)
        meta.update(zm)
    else:
        platform = detect_platform(path)
        if platform == PLATFORM_WECHAT:
            rows = parse_wechat_xlsx(path) if suffix == ".xlsx" else parse_wechat_csv(path)
        elif platform == PLATFORM_ALIPAY:
            rows = parse_alipay_csv(path)
        elif platform == PLATFORM_BANK:
            if suffix == ".csv":
                text = decode_bytes(Path(path).read_bytes())
                raw_rows = list(csv.reader(io.StringIO(text)))
                rows, meta["skipped_invalid"] = _bank_from_rows_with_meta(
                    raw_rows, bank_hint=_detect_bank_name(Path(path).name)
                )
            elif suffix == ".xlsx":
                import openpyxl
                wb = openpyxl.load_workbook(path, read_only=True, data_only=True)
                try:
                    ws = wb[wb.sheetnames[0]]
                    raw_rows = [list(r) for r in ws.iter_rows(values_only=True)]
                finally:
                    wb.close()
                rows, meta["skipped_invalid"] = _bank_from_rows_with_meta(
                    raw_rows, bank_hint=_detect_bank_name(Path(path).name)
                )
            else:
                raw_pdf = Path(path).read_bytes()
                rows, plain_pdf = _parse_bank_pdf_bytes(raw_pdf, password=password, return_plain=True)
                if plain_pdf is not None and plain_pdf is not raw_pdf:
                    meta["archive_files"] = [(_safe_archive_name(Path(path).name, fallback="bill.pdf"), plain_pdf)]
        else:
            raise ValueError("无法识别的账单格式：" + Path(path).name)
    for r in rows:
        r["source_file"] = Path(path).name
    return platform, rows, meta


def parse_file(path, password=None):
    platform, rows, _ = parse_file_with_meta(path, password=password)
    return platform, rows
