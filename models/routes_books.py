# -*- coding: utf-8 -*-
"""记账 API 路由（从 serve_dashboard.py 拆分）。"""
import atexit
import base64
import contextlib
import copy
import io
import json
import os
import re
import shutil
import tempfile
import threading
import uuid
import zipfile
from datetime import datetime
from pathlib import Path
from urllib.parse import parse_qs

try:
    import safeio
except ImportError:
    safeio = None

_MONTH_ARCHIVE_RE = re.compile(r"^记账/data/\d{4}-\d{2}\.json$")
_MAX_BACKUP_MEMBERS = 200
_MAX_BACKUP_SINGLE_BYTES = 20 * 1024 * 1024
_MAX_BACKUP_TOTAL_BYTES = 50 * 1024 * 1024
_UPLOAD_ALLOWED_EXTS = {".csv", ".xlsx", ".pdf", ".zip"}
_UPLOAD_MAX_FILES = 20
_UPLOAD_MAX_TOTAL_BYTES = 50 * 1024 * 1024
_UPLOAD_STAGES = {}
_UPLOAD_LOCK = threading.Lock()


def _evict_upload_stage(token):
    with _UPLOAD_LOCK:
        stage_dir = _UPLOAD_STAGES.pop(token, None)
    if stage_dir:
        shutil.rmtree(stage_dir, ignore_errors=True)


def _cleanup_all_upload_stages():
    with _UPLOAD_LOCK:
        dirs = list(_UPLOAD_STAGES.values())
        _UPLOAD_STAGES.clear()
    for d in dirs:
        shutil.rmtree(d, ignore_errors=True)


atexit.register(_cleanup_all_upload_stages)


def _create_upload_stage():
    token = "up_" + uuid.uuid4().hex[:12]
    stage_dir = Path(tempfile.mkdtemp(prefix="prisvest_drop_")).resolve()
    evict_dirs = []
    with _UPLOAD_LOCK:
        while len(_UPLOAD_STAGES) >= 8:
            old_tok = next(iter(_UPLOAD_STAGES))
            evict_dirs.append(_UPLOAD_STAGES.pop(old_tok))
        _UPLOAD_STAGES[token] = stage_dir
    for d in evict_dirs:
        shutil.rmtree(d, ignore_errors=True)
    return token, stage_dir


def handle_import_upload(req, ledger, sync_cashflow_actual):
    """处理浏览器/WebView 拖拽上传的本地账单文件（base64 JSON），支持加密文件二次输入密码重试。"""
    if ledger is None:
        raise ValueError("记账模块未加载")
    passwords = req.get("passwords") or {}
    if not isinstance(passwords, dict):
        raise ValueError("密码参数格式无效")
    upload_token = str(req.get("upload_token") or "").strip()

    if upload_token:
        if req.get("cancel"):
            _evict_upload_stage(upload_token)
            return {"ok": True, "canceled": True}
        with _UPLOAD_LOCK:
            stage_dir = _UPLOAD_STAGES.get(upload_token)
        if not stage_dir or not stage_dir.exists():
            raise ValueError("上传会话已过期，请重新拖入账单文件")
        stage_resolved = stage_dir.resolve()
        req_paths = req.get("paths") or []
        if not isinstance(req_paths, list) or not req_paths:
            raise ValueError("未指定重试文件")
        staged_paths = []
        for p in req_paths:
            rp = Path(str(p)).resolve()
            if stage_resolved not in rp.parents or not rp.is_file():
                raise ValueError("文件路径未授权")
            staged_paths.append(str(rp))
        token = upload_token
    else:
        raw_files = req.get("files") or []
        if not isinstance(raw_files, list) or not raw_files:
            raise ValueError("未收到任何账单文件")
        if len(raw_files) > _UPLOAD_MAX_FILES:
            raise ValueError(f"单次最多导入 {_UPLOAD_MAX_FILES} 个文件")
        token, stage_dir = _create_upload_stage()
        staged_paths = []
        total_bytes = 0
        try:
            for idx, item in enumerate(raw_files):
                if not isinstance(item, dict):
                    raise ValueError("文件参数格式无效")
                raw_name = str(item.get("name") or "").strip()
                safe_name = Path(raw_name.replace("\\", "/")).name
                safe_name = re.sub(r'[<>:"/\\|?*\x00-\x1f]', "_", safe_name).strip(". ")
                if re.match(r"^(?:CON|PRN|AUX|NUL|COM[1-9]|LPT[1-9])(?:\.|$)", safe_name, re.IGNORECASE):
                    safe_name = "_" + safe_name
                ext = Path(safe_name).suffix.lower()
                if not safe_name or safe_name in (".", "..") or ext not in _UPLOAD_ALLOWED_EXTS:
                    raise ValueError(f"不支持的文件格式：{safe_name or raw_name}")
                b64 = str(item.get("data_b64") or "").strip()
                try:
                    data = base64.b64decode(b64, validate=True)
                except Exception:
                    raise ValueError(f"文件数据损坏：{safe_name}")
                total_bytes += len(data)
                if total_bytes > _UPLOAD_MAX_TOTAL_BYTES:
                    raise ValueError("拖拽上传文件总大小超过 50MB 上限")
                dest = stage_dir / safe_name
                if dest.exists():
                    dest = stage_dir / f"{dest.stem}_{idx}{dest.suffix}"
                dest.write_bytes(data)
                staged_paths.append(str(dest))
        except Exception:
            _evict_upload_stage(token)
            raise

    try:
        rep = ledger.import_files(staged_paths, passwords=passwords)
    except Exception:
        _evict_upload_stage(token)
        raise
    if rep.get("ok") and (rep.get("added") or rep.get("matched") or rep.get("rematched")):
        sync_cashflow_actual()
    if rep.get("need_password_files"):
        rep["upload_token"] = token
    else:
        _evict_upload_stage(token)
    return rep


def _read_zip_member_capped(zf, info, max_bytes):
    with zf.open(info, "r") as fp:
        data = fp.read(max_bytes + 1)
    if len(data) > max_bytes:
        raise ValueError(f"备份文件过大：{info.filename}")
    return data


def _sanitize_mail_config(raw_cfg):
    """移除邮箱同步配置中的 DPAPI 授权码密文与发件人账单密码，避免备份包泄露凭据。"""
    cfg = copy.deepcopy(raw_cfg) if isinstance(raw_cfg, dict) else {}
    for k in ("sender_passwords", "secret_dpapi", "auth_code", "password"):
        cfg.pop(k, None)
    accounts = []
    for acc in (cfg.get("accounts") or []):
        if isinstance(acc, dict):
            item = {k: v for k, v in acc.items() if k not in ("secret_dpapi", "auth_code", "password")}
            accounts.append(item)
    if "accounts" in cfg:
        cfg["accounts"] = accounts
    return cfg


def build_sanitized_backup_zip(root_dir, ledger_mod=None, mail_cfg_path=None, data_lock=None):
    """打包本地核心数据为 ZIP 字节流，自动排除邮箱授权码和账单密码等敏感凭据。"""
    root = Path(root_dir)
    buf = io.BytesIO()
    included = []
    with contextlib.ExitStack() as stack:
        if data_lock is not None:
            stack.enter_context(data_lock)
        if ledger_mod is not None and getattr(ledger_mod, "_WRITE_LOCK", None) is not None:
            stack.enter_context(ledger_mod._WRITE_LOCK)
        with zipfile.ZipFile(buf, "w", compression=zipfile.ZIP_DEFLATED) as zf:
            candidates = [
                (root / "data.json", "data.json"),
                (root / "models" / "config.json", "models/config.json"),
            ]
            if ledger_mod is not None:
                rules_p = Path(ledger_mod.RULES_PATH)
                data_dir = Path(ledger_mod.DATA)
                base_dir = Path(ledger_mod.BASE)
            else:
                base_dir = root / "记账"
                rules_p = base_dir / "rules.json"
                data_dir = base_dir / "data"
            candidates.append((rules_p, "记账/rules.json"))

            for src, arc in candidates:
                if src.exists() and src.is_file():
                    zf.write(src, arc)
                    included.append(arc)

            if data_dir.exists():
                for p in sorted(data_dir.glob("*.json")):
                    if p.is_file() and p.stem[:4].isdigit():
                        arc = f"记账/data/{p.name}"
                        zf.write(p, arc)
                        included.append(arc)

            mail_cfg_p = None
            if mail_cfg_path is not None and Path(mail_cfg_path).is_file():
                mail_cfg_p = Path(mail_cfg_path)
            elif os.environ.get("PRISVEST_MAIL_DIR"):
                env_mc = Path(os.environ["PRISVEST_MAIL_DIR"]) / "config.json"
                if env_mc.is_file():
                    mail_cfg_p = env_mc
            if mail_cfg_p is None:
                mail_cfg_p = base_dir / "mail_sync_config.json"
            if mail_cfg_p.exists() and mail_cfg_p.is_file():
                try:
                    raw_mc = json.loads(mail_cfg_p.read_text(encoding="utf-8"))
                    sanitized = _sanitize_mail_config(raw_mc)
                    arc = "记账/mail_sync_config.sanitized.json"
                    zf.writestr(arc, json.dumps(sanitized, ensure_ascii=False, indent=2) + "\n")
                    included.append(arc)
                except Exception:
                    pass

            manifest = {
                "app": "Prisvest",
                "exported_at": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
                "files": included,
                "excluded_credentials": ["secret_dpapi", "sender_passwords", "auth_code"],
            }
            zf.writestr("manifest.json", json.dumps(manifest, ensure_ascii=False, indent=2) + "\n")
    return buf.getvalue()


def _atomic_write_json_file(target_path, obj):
    target_path = Path(target_path)
    target_path.parent.mkdir(parents=True, exist_ok=True)
    if safeio is not None:
        safeio.atomic_write_json(target_path, obj)
        return
    payload = json.dumps(obj, ensure_ascii=False, indent=2) + "\n"
    fd, tmp_name = tempfile.mkstemp(prefix=target_path.name + ".", suffix=".tmp", dir=str(target_path.parent))
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            f.write(payload)
        os.replace(tmp_name, target_path)
    except Exception:
        try:
            os.unlink(tmp_name)
        except OSError:
            pass
        raise


def restore_sanitized_backup_zip(zip_bytes, root_dir, ledger_mod=None, backup_base_dir=None, data_lock=None, mail_cfg_path=None):
    """从 Prisvest 备份 ZIP 原子恢复核心 JSON 数据，自动备份被覆盖文件并保留本机邮箱凭据。"""
    if not zip_bytes:
        raise ValueError("请上传备份 ZIP 文件")
    root = Path(root_dir)
    if ledger_mod is not None:
        rules_p = Path(ledger_mod.RULES_PATH)
        data_dir = Path(ledger_mod.DATA)
    else:
        rules_p = root / "记账" / "rules.json"
        data_dir = root / "记账" / "data"

    try:
        zf_ctx = zipfile.ZipFile(io.BytesIO(zip_bytes), "r")
    except zipfile.BadZipFile:
        raise ValueError("无效的 ZIP 备份文件")

    pending = []
    skipped = []
    sanitized_mail_cfg = None
    with zf_ctx as zf:
        infos = [i for i in zf.infolist() if not i.is_dir()]
        if len(infos) > _MAX_BACKUP_MEMBERS:
            raise ValueError(f"备份包文件数量过多（上限 {_MAX_BACKUP_MEMBERS} 个）")
        names = {i.filename for i in infos}
        if "manifest.json" not in names:
            raise ValueError("不是有效的 Prisvest 备份包（缺少 manifest.json）")
        try:
            manifest_raw = _read_zip_member_capped(zf, zf.getinfo("manifest.json"), 1024 * 1024)
            manifest = json.loads(manifest_raw.decode("utf-8"))
        except ValueError:
            raise
        except Exception:
            raise ValueError("备份包 manifest.json 损坏")
        if not isinstance(manifest, dict) or manifest.get("app") != "Prisvest":
            raise ValueError("不是有效的 Prisvest 备份包（应用标识不匹配）")

        total_bytes = 0
        for info in infos:
            arc = info.filename.replace("\\", "/")
            if arc == "manifest.json":
                continue
            if arc == "记账/mail_sync_config.sanitized.json":
                try:
                    mc_raw = _read_zip_member_capped(zf, info, 1024 * 1024)
                    mc_obj = json.loads(mc_raw.decode("utf-8"))
                    if isinstance(mc_obj, dict):
                        sanitized_mail_cfg = mc_obj
                except Exception:
                    sanitized_mail_cfg = None
                continue
            target = None
            if arc == "data.json":
                target = root / "data.json"
            elif arc == "models/config.json":
                target = root / "models" / "config.json"
            elif arc == "记账/rules.json":
                target = rules_p
            elif _MONTH_ARCHIVE_RE.match(arc):
                target = data_dir / Path(arc).name
            else:
                skipped.append(arc)
                continue

            if info.file_size > _MAX_BACKUP_SINGLE_BYTES:
                raise ValueError(f"备份文件过大：{arc}")
            remaining = _MAX_BACKUP_TOTAL_BYTES - total_bytes
            if remaining <= 0:
                raise ValueError("备份包解压后总大小超过 50MB 上限")
            raw = _read_zip_member_capped(zf, info, min(_MAX_BACKUP_SINGLE_BYTES, remaining))
            total_bytes += len(raw)
            try:
                parsed = json.loads(raw.decode("utf-8"))
            except Exception:
                raise ValueError(f"备份文件 JSON 损坏：{arc}")
            if not isinstance(parsed, dict):
                raise ValueError(f"备份文件格式无效：{arc}")
            pending.append((arc, target, parsed))

    if not pending:
        raise ValueError("备份包中没有可恢复的数据文件")

    ts = datetime.now().strftime("%Y%m%d_%H%M%S")
    if backup_base_dir is not None:
        bdir = Path(backup_base_dir)
    elif safeio is not None and (not safeio._is_temp_path(root) or safeio._is_temp_path(safeio._backup_dir())):
        bdir = safeio._backup_dir()
    else:
        bdir = root / "backups"
    backup_root = bdir / f"pre_restore_{ts}"
    backed_up = False
    restored = []
    restore_month_names = {Path(arc).name for arc, _, _ in pending if _MONTH_ARCHIVE_RE.match(arc)}
    should_prune_months = bool(restore_month_names) or any(arc == "记账/rules.json" for arc, _, _ in pending)
    with contextlib.ExitStack() as stack:
        if data_lock is not None:
            stack.enter_context(data_lock)
        if ledger_mod is not None and getattr(ledger_mod, "_WRITE_LOCK", None) is not None:
            stack.enter_context(ledger_mod._WRITE_LOCK)
        written_targets = []
        removed_extra_months = []
        try:
            for arc, target, parsed in pending:
                bak_dest = None
                if target.exists() and target.is_file():
                    bak_dest = backup_root / arc
                    bak_dest.parent.mkdir(parents=True, exist_ok=True)
                    shutil.copy2(target, bak_dest)
                    backed_up = True
                written_targets.append((target, bak_dest))
                _atomic_write_json_file(target, parsed)
                restored.append(arc)
            if should_prune_months and data_dir.exists():
                for p in sorted(data_dir.glob("*.json")):
                    if p.is_file() and re.fullmatch(r"\d{4}-\d{2}", p.stem) and p.name not in restore_month_names:
                        bak_dest = backup_root / "记账" / "data" / p.name
                        bak_dest.parent.mkdir(parents=True, exist_ok=True)
                        shutil.copy2(p, bak_dest)
                        backed_up = True
                        p.unlink()
                        removed_extra_months.append((p, bak_dest))
        except Exception:
            for orig_p, bak_p in reversed(removed_extra_months):
                try:
                    if bak_p.exists():
                        orig_p.parent.mkdir(parents=True, exist_ok=True)
                        shutil.copy2(bak_p, orig_p)
                except OSError:
                    pass
            for target, bak_p in reversed(written_targets):
                try:
                    if bak_p is not None and bak_p.exists():
                        shutil.copy2(bak_p, target)
                    else:
                        target.unlink(missing_ok=True)
                except OSError:
                    pass
            raise
        finally:
            if ledger_mod is not None:
                clock = getattr(ledger_mod, "_CACHE_LOCK", None)
                with (clock if clock is not None else contextlib.nullcontext()):
                    mc = getattr(ledger_mod, "_MONTH_CACHE", None)
                    if isinstance(mc, dict):
                        mc.clear()
                    for cache_name in ("_RULES_CACHE", "_TREND_CACHE", "_FX_CFG_CACHE"):
                        c = getattr(ledger_mod, cache_name, None)
                        if isinstance(c, dict):
                            c["key"] = None
                            c["value"] = None

    mail_shells_restored = 0
    target_mail_cfg = None
    if mail_cfg_path is not None:
        target_mail_cfg = Path(mail_cfg_path)
    elif os.environ.get("PRISVEST_MAIL_DIR"):
        target_mail_cfg = Path(os.environ["PRISVEST_MAIL_DIR"]) / "config.json"
    if target_mail_cfg is not None and isinstance(sanitized_mail_cfg, dict):
        src_accounts = sanitized_mail_cfg.get("accounts") or []
        if isinstance(src_accounts, list) and src_accounts:
            has_local_accounts = False
            skip_mail_restore = False
            existing_sender_passwords = {}
            if target_mail_cfg.exists() and target_mail_cfg.is_file():
                try:
                    cur_mc = json.loads(target_mail_cfg.read_text(encoding="utf-8"))
                    if isinstance(cur_mc, dict):
                        has_local_accounts = bool((cur_mc.get("accounts") or []) or cur_mc.get("email") or cur_mc.get("secret_dpapi"))
                        if isinstance(cur_mc.get("sender_passwords"), dict):
                            existing_sender_passwords = cur_mc["sender_passwords"]
                except Exception:
                    skip_mail_restore = True
            if not has_local_accounts and not skip_mail_restore:
                shells = []
                for acc in src_accounts:
                    if isinstance(acc, dict) and acc.get("email"):
                        item = {k: v for k, v in acc.items() if k not in ("secret_dpapi", "auth_code", "password")}
                        item["secret_dpapi"] = ""
                        shells.append(item)
                if shells:
                    shell_cfg = {
                        "version": 2,
                        "accounts": shells,
                        "sender_passwords": existing_sender_passwords,
                        "updated_at": datetime.now().isoformat(timespec="seconds"),
                    }
                    _atomic_write_json_file(target_mail_cfg, shell_cfg)
                    mail_shells_restored = len(shells)

    return {
        "ok": True,
        "restored": restored,
        "skipped": skipped,
        "credentials_preserved": True,
        "mail_shells_restored": mail_shells_restored,
        "backup_dir": str(backup_root) if backed_up else "",
    }


def handle_get(handler, path, parsed, ledger, data_path, get_sidebar_badges, mail_sync=None, data_lock=None):
    if path == "/api/books/summary":
        if ledger is None:
            handler._json({"ok": False, "err": "记账模块未加载"}, 500)
            return True
        try:
            q = parse_qs(parsed.query)
            month = (q.get("month") or [None])[0]
            months = ledger.all_months()
            if not month:
                month = months[-1] if months else datetime.now().strftime("%Y-%m")
            include_dups = (q.get("dups") or ["0"])[0] == "1"
            res = ledger.summary(month, include_dups=include_dups)
            res["sidebar_badges"] = get_sidebar_badges()
            if data_path.exists() and hasattr(ledger, "investment_reconcile"):
                try:
                    d_obj = json.loads(data_path.read_text(encoding="utf-8"))
                    rec = ledger.investment_reconcile(d_obj.get("dca"), month=month)
                    dismissed = str(d_obj.get("reconcile_dismissed_month") or "")
                    if rec and rec.get("alert") and dismissed and rec.get("month") and str(rec["month"]) <= dismissed:
                        rec["alert"] = False
                        rec["dismissed"] = True
                    res["reconcile_alert"] = rec
                except Exception:
                    pass
            handler._json(res)
        except ValueError as e:
            handler._json({"ok": False, "err": str(e)[:300]}, 400)
        except Exception as e:
            handler._json({"ok": False, "err": str(e)[:300]}, 500)
        return True

    if path == "/api/books/range":
        if ledger is None:
            handler._json({"ok": False, "err": "记账模块未加载"}, 500)
            return True
        try:
            q = parse_qs(parsed.query)
            start_m = (q.get("start") or [None])[0]
            end_m = (q.get("end") or [None])[0]
            include_dups = (q.get("dups") or ["0"])[0] == "1"
            res = ledger.range_summary(start_m, end_m, include_dups=include_dups)
            res["sidebar_badges"] = get_sidebar_badges()
            if data_path.exists() and hasattr(ledger, "investment_reconcile"):
                try:
                    d_obj = json.loads(data_path.read_text(encoding="utf-8"))
                    rec = ledger.investment_reconcile(d_obj.get("dca"), month=res.get("month"))
                    dismissed = str(d_obj.get("reconcile_dismissed_month") or "")
                    if rec and rec.get("alert") and dismissed and rec.get("month") and str(rec["month"]) <= dismissed:
                        rec["alert"] = False
                        rec["dismissed"] = True
                    res["reconcile_alert"] = rec
                except Exception:
                    pass
            handler._json(res)
        except ValueError as e:
            handler._json({"ok": False, "err": str(e)[:300]}, 400)
        except Exception as e:
            handler._json({"ok": False, "err": str(e)[:300]}, 500)
        return True

    if path == "/api/books/insights":
        if ledger is None:
            handler._json({"ok": False, "err": "记账模块未加载"}, 500)
            return True
        try:
            handler._json({
                "ok": True,
                "coverage": ledger.coverage(12),
                "recurring": ledger.detect_recurring(12),
                "budgets": ledger._budgets_for_base(ledger._load_rules_cached(), *ledger._fx_context()),
            })
        except Exception as e:
            handler._json({"ok": False, "err": str(e)[:300]}, 500)
        return True

    if path == "/api/books/rules":
        if ledger is None:
            handler._json({"ok": False, "err": "记账模块未加载"}, 500)
            return True
        try:
            handler._json(ledger.list_merchant_rules())
        except Exception as e:
            handler._json({"ok": False, "err": str(e)[:300]}, 500)
        return True

    if path == "/api/backup/export":
        try:
            mail_cfg_p = mail_sync.config_path() if mail_sync is not None and hasattr(mail_sync, "config_path") else None
            zip_bytes = build_sanitized_backup_zip(data_path.parent, ledger, mail_cfg_path=mail_cfg_p, data_lock=data_lock)
            fname = f"prisvest_backup_{datetime.now().strftime('%Y%m%d_%H%M%S')}.zip"
            handler.send_response(200)
            handler.send_header("Content-Type", "application/zip")
            handler.send_header("Content-Disposition", f'attachment; filename="{fname}"')
            handler.send_header("Content-Length", str(len(zip_bytes)))
            handler.send_header("Cache-Control", "no-store")
            handler.send_header("X-Content-Type-Options", "nosniff")
            handler.send_header("X-Frame-Options", "DENY")
            handler.send_header("Connection", "close")
            handler.end_headers()
            handler.wfile.write(zip_bytes)
        except Exception as e:
            handler._json({"ok": False, "err": str(e)[:300]}, 500)
        return True

    return False


def handle_post(handler, path, body, ledger, sync_cashflow_actual, data_lock=None, mail_sync=None, ensure_initialized=None, data_path=None):
    if path == "/api/books/txn":
        if ledger is None:
            handler._json({"ok": False, "err": "记账模块未加载"}, 500)
            return True
        try:
            req = json.loads(body.decode("utf-8"))
            out = ledger.update_txn(
                req.get("month"),
                req.get("id"),
                cat=req.get("cat"),
                note=req.get("note"),
                remember=bool(req.get("remember")),
                apply_same_merchant=bool(req.get("apply_same_merchant")),
            )
            if out.get("ok"):
                sync_cashflow_actual()
            handler._json(out)
        except ValueError as e:
            handler._json({"ok": False, "err": str(e)[:300]}, 400)
        except Exception as e:
            handler._json({"ok": False, "err": str(e)[:300]}, 500)
        return True

    if path == "/api/books/manual":
        if ledger is None:
            handler._json({"ok": False, "err": "记账模块未加载"}, 500)
            return True
        try:
            req = json.loads(body.decode("utf-8"))
            out = ledger.add_manual_txn(
                req.get("date"),
                req.get("type"),
                req.get("cat"),
                req.get("amount"),
                req.get("merchant"),
                desc=req.get("desc", ""),
                note=req.get("note", ""),
                pay=req.get("pay", "手动记账"),
                currency=req.get("currency"),
            )
            if out.get("ok"):
                sync_cashflow_actual()
            handler._json(out)
        except ValueError as e:
            handler._json({"ok": False, "err": str(e)[:300]}, 400)
        except Exception as e:
            handler._json({"ok": False, "err": str(e)[:300]}, 500)
        return True

    if path == "/api/books/bulk":
        if ledger is None:
            handler._json({"ok": False, "err": "记账模块未加载"}, 500)
            return True
        try:
            req = json.loads(body.decode("utf-8"))
            out = ledger.bulk_update_txns(
                req.get("items") or [],
                cat=req.get("cat"),
                note=req.get("note"),
            )
            if out.get("ok"):
                sync_cashflow_actual()
            handler._json(out)
        except ValueError as e:
            handler._json({"ok": False, "err": str(e)[:300]}, 400)
        except Exception as e:
            handler._json({"ok": False, "err": str(e)[:300]}, 500)
        return True

    if path == "/api/books/delete_manual":
        if ledger is None:
            handler._json({"ok": False, "err": "记账模块未加载"}, 500)
            return True
        try:
            req = json.loads(body.decode("utf-8"))
            out = ledger.delete_manual_txn(req.get("month"), req.get("id"))
            if out.get("ok"):
                sync_cashflow_actual()
            handler._json(out)
        except ValueError as e:
            handler._json({"ok": False, "err": str(e)[:300]}, 400)
        except Exception as e:
            handler._json({"ok": False, "err": str(e)[:300]}, 500)
        return True

    if path == "/api/books/unlink_dup":
        if ledger is None:
            handler._json({"ok": False, "err": "记账模块未加载"}, 500)
            return True
        try:
            req = json.loads(body.decode("utf-8"))
            out = ledger.unlink_dup(req.get("month"), req.get("id"))
            if out.get("ok"):
                sync_cashflow_actual()
            handler._json(out)
        except ValueError as e:
            handler._json({"ok": False, "err": str(e)[:300]}, 400)
        except Exception as e:
            handler._json({"ok": False, "err": str(e)[:300]}, 500)
        return True

    if path == "/api/books/budgets":
        if ledger is None:
            handler._json({"ok": False, "err": "记账模块未加载"}, 500)
            return True
        try:
            req = json.loads(body.decode("utf-8"))
            handler._json(ledger.save_budgets(req.get("budgets") or {}))
        except ValueError as e:
            handler._json({"ok": False, "err": str(e)[:300]}, 400)
        except Exception as e:
            handler._json({"ok": False, "err": str(e)[:300]}, 500)
        return True

    if path == "/api/books/recurring_dismiss":
        if ledger is None:
            handler._json({"ok": False, "err": "记账模块未加载"}, 500)
            return True
        try:
            req = json.loads(body.decode("utf-8"))
            if req.get("restore"):
                handler._json(ledger.restore_recurring())
            else:
                handler._json(ledger.dismiss_recurring(req.get("key")))
        except ValueError as e:
            handler._json({"ok": False, "err": str(e)[:300]}, 400)
        except Exception as e:
            handler._json({"ok": False, "err": str(e)[:300]}, 500)
        return True

    if path == "/api/books/rules":
        if ledger is None:
            handler._json({"ok": False, "err": "记账模块未加载"}, 500)
            return True
        try:
            req = json.loads(body.decode("utf-8"))
            out = ledger.save_merchant_rule(
                req.get("merchant"),
                req.get("cat"),
                apply_existing=bool(req.get("apply_existing")),
                match=req.get("match") or "exact",
            )
            if out.get("ok") and out.get("updated_txns"):
                sync_cashflow_actual()
            handler._json(out)
        except ValueError as e:
            handler._json({"ok": False, "err": str(e)[:300]}, 400)
        except Exception as e:
            handler._json({"ok": False, "err": str(e)[:300]}, 500)
        return True

    if path == "/api/books/rules/delete":
        if ledger is None:
            handler._json({"ok": False, "err": "记账模块未加载"}, 500)
            return True
        try:
            req = json.loads(body.decode("utf-8"))
            handler._json(ledger.delete_merchant_rule(req.get("merchant"), match=req.get("match") or "exact"))
        except ValueError as e:
            handler._json({"ok": False, "err": str(e)[:300]}, 400)
        except Exception as e:
            handler._json({"ok": False, "err": str(e)[:300]}, 500)
        return True

    if path == "/api/books/self_wallet":
        if ledger is None:
            handler._json({"ok": False, "err": "记账模块未加载"}, 500)
            return True
        try:
            req = json.loads(body.decode("utf-8"))
            out = ledger.save_self_wallet_keywords(
                req.get("keywords") or [],
                apply_existing=bool(req.get("apply_existing")),
            )
            if out.get("ok") and out.get("updated_txns"):
                sync_cashflow_actual()
            handler._json(out)
        except ValueError as e:
            handler._json({"ok": False, "err": str(e)[:300]}, 400)
        except Exception as e:
            handler._json({"ok": False, "err": str(e)[:300]}, 500)
        return True

    if path == "/api/books/categories":
        if ledger is None:
            handler._json({"ok": False, "err": "记账模块未加载"}, 500)
            return True
        try:
            req = json.loads(body.decode("utf-8"))
            act = str(req.get("action") or "").strip().lower()
            if act == "add":
                out = ledger.add_spend_category(req.get("name"), req.get("keywords"))
            elif act == "delete":
                out = ledger.delete_spend_category(req.get("name"))
            else:
                raise ValueError("无效操作")
            handler._json(out)
        except ValueError as e:
            handler._json({"ok": False, "err": str(e)[:300]}, 400)
        except Exception as e:
            handler._json({"ok": False, "err": str(e)[:300]}, 500)
        return True

    if path == "/api/books/import_upload":
        try:
            req = json.loads(body.decode("utf-8"))
            handler._json(handle_import_upload(req, ledger, sync_cashflow_actual))
        except ValueError as e:
            handler._json({"ok": False, "err": str(e)[:300]}, 400)
        except Exception as e:
            handler._json({"ok": False, "err": str(e)[:300]}, 500)
        return True

    if path == "/api/books/undo_import":
        if ledger is None:
            handler._json({"ok": False, "err": "记账模块未加载"}, 500)
            return True
        try:
            req = json.loads(body.decode("utf-8")) if body else {}
            out = ledger.undo_import(req.get("batch_id"))
            if out.get("ok"):
                sync_cashflow_actual()
            handler._json(out)
        except ValueError as e:
            handler._json({"ok": False, "err": str(e)[:300]}, 400)
        except Exception as e:
            handler._json({"ok": False, "err": str(e)[:300]}, 500)
        return True

    if path == "/api/backup/restore":
        try:
            root_dir = Path(ledger.BASE).parent if ledger is not None else (Path(data_path).parent if data_path else Path(__file__).resolve().parent.parent)
            mail_cfg_p = mail_sync.config_path() if mail_sync is not None and hasattr(mail_sync, "config_path") else None
            out = restore_sanitized_backup_zip(body, root_dir, ledger_mod=ledger, data_lock=data_lock, mail_cfg_path=mail_cfg_p)
            if any(a.startswith("记账/") for a in (out.get("restored") or [])):
                sync_cashflow_actual()
            if callable(ensure_initialized):
                ensure_initialized()
            handler._json(out)
        except ValueError as e:
            handler._json({"ok": False, "err": str(e)[:300]}, 400)
        except Exception as e:
            handler._json({"ok": False, "err": str(e)[:300]}, 500)
        return True

    return False
