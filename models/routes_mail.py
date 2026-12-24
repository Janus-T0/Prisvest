# -*- coding: utf-8 -*-
"""邮箱账单同步 API 路由（从 serve_dashboard.py 拆分）。"""
import json


def handle_get(handler, path, parsed, mail_sync):
    if path == "/api/books/mail/config":
        if mail_sync is None:
            handler._json({"ok": False, "err": "邮箱同步模块未加载"}, 500)
            return True
        try:
            res = mail_sync.load_config(mask_secret=True)
            res["ok"] = True
            handler._json(res)
        except Exception as e:
            handler._json({"ok": False, "err": str(e)[:300]}, 500)
        return True

    if path == "/api/books/mail/pending":
        if mail_sync is None:
            handler._json({"ok": False, "err": "邮箱同步模块未加载"}, 500)
            return True
        try:
            handler._json(mail_sync.get_pending_items())
        except Exception as e:
            handler._json({"ok": False, "err": str(e)[:300]}, 500)
        return True

    return False


def handle_post(handler, path, body, mail_sync, sync_cashflow_actual):
    if path == "/api/books/mail/config":
        if mail_sync is None:
            handler._json({"ok": False, "err": "邮箱同步模块未加载"}, 500)
            return True
        try:
            req = json.loads(body.decode("utf-8")) if body else {}
            res = mail_sync.save_config(req)
            res["ok"] = True
            handler._json(res)
        except mail_sync.MailSyncError as e:
            handler._json({"ok": False, "code": e.code, "err": e.message}, 400)
        except Exception as e:
            handler._json({"ok": False, "err": str(e)[:300]}, 500)
        return True

    if path == "/api/books/mail/clear":
        if mail_sync is None:
            handler._json({"ok": False, "err": "邮箱同步模块未加载"}, 500)
            return True
        try:
            req = json.loads(body.decode("utf-8")) if body else {}
            handler._json(mail_sync.clear_config(account_id=req.get("account_id")))
        except Exception as e:
            handler._json({"ok": False, "err": str(e)[:300]}, 500)
        return True

    if path == "/api/books/mail/test":
        if mail_sync is None:
            handler._json({"ok": False, "err": "邮箱同步模块未加载"}, 500)
            return True
        try:
            req = json.loads(body.decode("utf-8")) if body else {}
            handler._json(mail_sync.test_connection(req or None))
        except mail_sync.MailSyncError as e:
            handler._json({"ok": False, "code": e.code, "err": e.message}, 400)
        except Exception as e:
            handler._json({"ok": False, "err": str(e)[:300]}, 500)
        return True

    if path == "/api/books/mail/sync":
        if mail_sync is None:
            handler._json({"ok": False, "err": "邮箱同步模块未加载"}, 500)
            return True
        try:
            req = json.loads(body.decode("utf-8")) if body else {}
            mode = str(req.get("mode") or "full")
            days = req.get("days")
            account_id = req.get("account_id")
            include_dismissed = bool(req.get("include_dismissed"))
            res = mail_sync.sync_mailbox(
                mode=mode,
                days=days,
                account_id=account_id,
                include_dismissed=include_dismissed,
            )
            _imp = res.get("auto_imported") or {}
            if mode == "full" and (_imp.get("added", 0) > 0 or _imp.get("matched", 0) > 0 or _imp.get("rematched", 0) > 0):
                try:
                    sync_cashflow_actual()
                except Exception:
                    pass
            handler._json(res)
        except mail_sync.MailSyncError as e:
            status = 409 if e.code == "sync_in_progress" else 400
            handler._json({"ok": False, "code": e.code, "err": e.message}, status)
        except Exception as e:
            handler._json({"ok": False, "err": str(e)[:300]}, 500)
        return True

    if path == "/api/books/mail/unlock":
        if mail_sync is None:
            handler._json({"ok": False, "err": "邮箱同步模块未加载"}, 500)
            return True
        try:
            req = json.loads(body.decode("utf-8")) if body else {}
            res = mail_sync.unlock_pending(
                req.get("id"),
                req.get("password"),
                remember_password=bool(req.get("remember_password")),
            )
            try:
                sync_cashflow_actual()
            except Exception:
                pass
            handler._json(res)
        except mail_sync.MailSyncError as e:
            handler._json({"ok": False, "code": e.code, "err": e.message}, 400)
        except Exception as e:
            handler._json({"ok": False, "err": str(e)[:300]}, 500)
        return True

    if path == "/api/books/mail/forget_password":
        if mail_sync is None:
            handler._json({"ok": False, "err": "邮箱同步模块未加载"}, 500)
            return True
        try:
            req = json.loads(body.decode("utf-8")) if body else {}
            handler._json(mail_sync.delete_saved_password(req.get("sender")))
        except Exception as e:
            handler._json({"ok": False, "err": str(e)[:300]}, 500)
        return True

    if path == "/api/books/mail/dismiss":
        if mail_sync is None:
            handler._json({"ok": False, "err": "邮箱同步模块未加载"}, 500)
            return True
        try:
            req = json.loads(body.decode("utf-8")) if body else {}
            handler._json(mail_sync.dismiss_pending(req.get("id")))
        except Exception as e:
            handler._json({"ok": False, "err": str(e)[:300]}, 500)
        return True

    if path == "/api/books/mail/restore":
        if mail_sync is None:
            handler._json({"ok": False, "err": "邮箱同步模块未加载"}, 500)
            return True
        try:
            req = json.loads(body.decode("utf-8")) if body else {}
            res = mail_sync.restore_dismissed(req.get("id"))
            _imp = res.get("auto_imported") or {}
            if _imp.get("added", 0) > 0 or _imp.get("matched", 0) > 0 or _imp.get("rematched", 0) > 0:
                try:
                    sync_cashflow_actual()
                except Exception:
                    pass
            handler._json(res)
        except mail_sync.MailSyncError as e:
            status = 409 if e.code == "sync_in_progress" else 400
            handler._json({"ok": False, "code": e.code, "err": e.message}, status)
        except Exception as e:
            handler._json({"ok": False, "err": str(e)[:300]}, 500)
        return True

    return False
