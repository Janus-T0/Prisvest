# -*- coding: utf-8 -*-
"""应用内更新：检测 GitHub Releases 新版、实时下载进度/取消、校验 SHA256 并无终端原地升级重启（纯标准库）。"""
import ctypes
import filecmp
import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
import threading
import time
import urllib.error
import urllib.request
import zipfile
from pathlib import Path
from urllib.parse import urlparse

APP_VERSION = "1.1.0"
GITHUB_REPO = "Janus-T0/Prisvest"
ASSET_NAME = "Prisvest-win64.zip"
SHA_ASSET_NAME = "Prisvest-win64.zip.sha256"
MAX_ZIP_BYTES = 300 * 1024 * 1024
MAX_UNCOMPRESSED_BYTES = 800 * 1024 * 1024
CACHE_TTL_SEC = 600

_ALLOWED_HOSTS = (
    "github.com",
    "objects.githubusercontent.com",
    "release-assets.githubusercontent.com",
    "github-releases.githubusercontent.com",
)
_SHA_RE = re.compile(r"\b([0-9a-fA-F]{64})\b")
_VER_RE = re.compile(r"^\s*[vV]?(\d+)(?:\.(\d+))?(?:\.(\d+))?")
_SAFE_VER_RE = re.compile(r"^\d+(?:\.\d+){1,2}(?:-[0-9A-Za-z.-]+)?$")

_PROTECTED_FILES = {
    "data.json",
    os.path.join("models", "config.json").lower(),
    os.path.join("记账", "rules.json").lower(),
}
_PROTECTED_DIRS = (
    os.path.join("记账", "data").lower(),
    "backups",
)

_APPLY_LOCK = threading.RLock()
_APPLY_ACTIVE = False
_CANCEL_EV = threading.Event()
_JOB = {
    "state": "idle",
    "version": "",
    "downloaded": 0,
    "total": 0,
    "speed": 0.0,
    "percent": 0,
    "message": "",
    "err": "",
}
_CACHE = {"ts": 0.0, "repo": None, "result": None}


class UpdateCanceledError(Exception):
    """用户主动取消更新。"""


def _set_job(**kw):
    with _APPLY_LOCK:
        _JOB.update(kw)


def get_update_status():
    """返回当前应用内更新任务状态与进度快照。"""
    with _APPLY_LOCK:
        snap = dict(_JOB)
        snap["active"] = _APPLY_ACTIVE
        return snap


def cancel_update():
    """请求取消正在进行的下载/校验/解压任务（进入 restarting 后不可取消）。"""
    with _APPLY_LOCK:
        if _APPLY_ACTIVE and _JOB["state"] not in ("restarting", "idle", "canceled", "error"):
            _CANCEL_EV.set()
            _JOB["message"] = "正在取消更新…"
            snap = dict(_JOB)
            snap["active"] = _APPLY_ACTIVE
            return {"ok": True, "canceling": True, **snap}
        snap = dict(_JOB)
        snap["active"] = _APPLY_ACTIVE
        return {"ok": True, "canceling": False, **snap}


def parse_version(v):
    """解析语义化版本号为 (major, minor, patch) 元组。"""
    m = _VER_RE.match(str(v or ""))
    if not m:
        return (0, 0, 0)
    return (int(m.group(1)), int(m.group(2) or 0), int(m.group(3) or 0))


def is_newer(latest, current=APP_VERSION):
    """判断 latest 是否严格高于 current。"""
    return parse_version(latest) > parse_version(current)


def _is_allowed_github_url(url):
    """仅允许 HTTPS 且来自 GitHub 官方域名的下载链接。"""
    if not url or not isinstance(url, str):
        return False
    u = urlparse(url.strip())
    if u.scheme.lower() != "https":
        return False
    host = (u.hostname or "").lower()
    if not host:
        return False
    return any(host == h or host.endswith("." + h) for h in _ALLOWED_HOSTS)


def _updates_dir():
    local = os.environ.get("LOCALAPPDATA") or str(Path.home() / "AppData" / "Local")
    return Path(local) / "FinanceModel" / "updates"


def _is_protected_rel(rel_path):
    norm = os.path.normpath(str(rel_path)).lower()
    if norm in _PROTECTED_FILES:
        return True
    for d in _PROTECTED_DIRS:
        if norm == d or norm.startswith(d + os.sep):
            return True
    return False


def _clean_pyinstaller_env(base_env=None):
    """清理 PyInstaller 运行期环境变量，避免子进程继承旧 _internal 路径。"""
    src = base_env if base_env is not None else os.environ
    cleaned = {}
    for k, v in src.items():
        ku = k.upper()
        if ku.startswith("_MEIPASS") or ku.startswith("_PYI_") or ku in ("PYTHONHOME", "PYTHONPATH"):
            continue
        cleaned[k] = v
    return cleaned


def check_update(repo=None, force=False, timeout=10):
    """查询 GitHub Releases latest 并返回结构化更新信息。"""
    target_repo = (repo or GITHUB_REPO or "").strip()
    if not target_repo or "/" not in target_repo:
        return {
            "ok": False,
            "has_update": False,
            "current": APP_VERSION,
            "latest": APP_VERSION,
            "status": "unconfigured",
            "repo": target_repo,
            "message": "尚未配置更新仓库地址",
        }
    now_mono = time.monotonic()
    if (not force and _CACHE["result"] is not None
            and _CACHE["repo"] == target_repo
            and (now_mono - _CACHE["ts"] < CACHE_TTL_SEC)):
        return dict(_CACHE["result"])

    api_url = f"https://api.github.com/repos/{target_repo}/releases/latest"
    release_list_url = f"https://github.com/{target_repo}/releases"
    req = urllib.request.Request(
        api_url,
        headers={
            "Accept": "application/vnd.github+json",
            "User-Agent": f"Prisvest/{APP_VERSION}",
        },
    )
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            payload = json.loads(resp.read().decode("utf-8"))
    except urllib.error.HTTPError as e:
        if e.code == 404:
            res = {
                "ok": True,
                "has_update": False,
                "current": APP_VERSION,
                "latest": APP_VERSION,
                "status": "no_release",
                "repo": target_repo,
                "release_url": release_list_url,
                "message": "暂无已发布版本",
            }
            _CACHE.update({"ts": now_mono, "repo": target_repo, "result": dict(res)})
            return res
        return {
            "ok": False,
            "has_update": False,
            "current": APP_VERSION,
            "latest": APP_VERSION,
            "status": "error",
            "repo": target_repo,
            "release_url": release_list_url,
            "err": f"GitHub API HTTP {e.code}",
        }
    except Exception as e:
        return {
            "ok": False,
            "has_update": False,
            "current": APP_VERSION,
            "latest": APP_VERSION,
            "status": "error",
            "repo": target_repo,
            "release_url": release_list_url,
            "err": str(e)[:200],
        }

    tag = str(payload.get("tag_name") or "").strip()
    latest = tag.lstrip("vV") or APP_VERSION
    has_upd = is_newer(tag, APP_VERSION)
    html_url = str(payload.get("html_url") or release_list_url)
    if not _is_allowed_github_url(html_url):
        html_url = release_list_url
    body = str(payload.get("body") or "")[:4000]
    published_at = str(payload.get("published_at") or "")

    dl_url = ""
    dl_size = 0
    sha_url = ""
    for asset in (payload.get("assets") or []):
        name = str(asset.get("name") or "")
        url = str(asset.get("browser_download_url") or "")
        if not _is_allowed_github_url(url):
            continue
        if name == ASSET_NAME:
            dl_url = url
            try:
                dl_size = max(0, int(asset.get("size") or 0))
            except (TypeError, ValueError):
                dl_size = 0
        elif name == SHA_ASSET_NAME:
            sha_url = url

    res = {
        "ok": True,
        "has_update": has_upd,
        "current": APP_VERSION,
        "latest": latest,
        "tag": tag or f"v{latest}",
        "status": "update_available" if has_upd else "up_to_date",
        "repo": target_repo,
        "release_url": html_url,
        "download_url": dl_url,
        "download_size": dl_size,
        "sha_url": sha_url,
        "published_at": published_at,
        "notes": body,
        "message": (f"发现新版本 v{latest}" if has_upd else "当前已是最新版本"),
    }
    _CACHE.update({"ts": now_mono, "repo": target_repo, "result": dict(res)})
    return res


def _sha256_file(path, progress_cb=None, cancel_event=None):
    h = hashlib.sha256()
    total = 0
    try:
        total = int(Path(path).stat().st_size)
    except OSError:
        total = 0
    done = 0
    last_cb = 0.0
    with open(path, "rb") as f:
        while True:
            if cancel_event is not None and cancel_event.is_set():
                raise UpdateCanceledError("已取消更新")
            chunk = f.read(1 << 20)
            if not chunk:
                break
            h.update(chunk)
            done += len(chunk)
            if progress_cb:
                now = time.monotonic()
                if now - last_cb >= 0.15 or (total and done >= total):
                    progress_cb("verifying", done, total)
                    last_cb = now
    if progress_cb and total == 0:
        progress_cb("verifying", done, done)
    return h.hexdigest().lower()


class _AllowedRedirectHandler(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        if not _is_allowed_github_url(newurl):
            raise ValueError(f"拒绝非 GitHub 官方 HTTPS 重定向地址: {newurl}")
        return super().redirect_request(req, fp, code, msg, headers, newurl)


def _download_to(url, dest, max_bytes=MAX_ZIP_BYTES, timeout=60, expected_size=0, progress_cb=None, cancel_event=None):
    if not _is_allowed_github_url(url):
        raise ValueError("拒绝非 GitHub 官方 HTTPS 下载地址")
    dest = Path(dest)
    dest.parent.mkdir(parents=True, exist_ok=True)
    part = dest.with_name(dest.name + ".part")
    if cancel_event is not None and cancel_event.is_set():
        raise UpdateCanceledError("已取消更新")

    req = urllib.request.Request(url, headers={"User-Agent": f"Prisvest/{APP_VERSION}"})
    opener = urllib.request.build_opener(_AllowedRedirectHandler)
    got = 0
    t_start = time.monotonic()
    last_cb = 0.0
    try:
        with opener.open(req, timeout=timeout) as resp:
            final_url = resp.geturl()
            if not _is_allowed_github_url(final_url):
                raise ValueError("重定向目标非 GitHub 官方 HTTPS 地址")
            cl = resp.headers.get("Content-Length") if hasattr(resp, "headers") and resp.headers else None
            total = 0
            if cl:
                try:
                    total = max(0, int(cl))
                except (TypeError, ValueError):
                    total = 0
            if total <= 0 and expected_size:
                total = max(0, int(expected_size))
            if progress_cb:
                progress_cb(0, total, 0.0)
            with open(part, "wb") as f:
                while True:
                    if cancel_event is not None and cancel_event.is_set():
                        raise UpdateCanceledError("已取消更新")
                    chunk = resp.read(65536)
                    if cancel_event is not None and cancel_event.is_set():
                        raise UpdateCanceledError("已取消更新")
                    if not chunk:
                        break
                    got += len(chunk)
                    if got > max_bytes:
                        raise ValueError("下载文件超过大小上限")
                    f.write(chunk)
                    if progress_cb:
                        now = time.monotonic()
                        if now - last_cb >= 0.15 or (total and got >= total):
                            elapsed = max(0.05, now - t_start)
                            progress_cb(got, total, got / elapsed)
                            last_cb = now
        if progress_cb:
            elapsed = max(0.05, time.monotonic() - t_start)
            progress_cb(got, total or got, got / elapsed)
        os.replace(part, dest)
        return dest
    except Exception:
        try:
            if part.exists():
                part.unlink()
        except OSError:
            pass
        raise


def stage_update_zip(zip_path, expected_sha256, stage_dir, progress_cb=None, cancel_event=None):
    """校验 SHA256 并安全解压更新包，返回包含 Prisvest.exe 的根目录 Path。"""
    zip_path = Path(zip_path)
    stage_dir = Path(stage_dir)
    exp = str(expected_sha256 or "").strip().lower()
    if not _SHA_RE.fullmatch(exp):
        raise ValueError("SHA256 校验值格式无效")
    try:
        actual = _sha256_file(zip_path, progress_cb=progress_cb, cancel_event=cancel_event)
        if actual != exp:
            raise ValueError("安装包 SHA256 校验失败，已中止更新")

        if stage_dir.exists():
            shutil.rmtree(stage_dir, ignore_errors=True)
        stage_dir.mkdir(parents=True, exist_ok=True)
        stage_root_resolved = stage_dir.resolve()

        total_bytes = 0
        with zipfile.ZipFile(zip_path, "r") as z:
            infos = z.infolist()
            for info in infos:
                target = (stage_root_resolved / info.filename).resolve()
                if target != stage_root_resolved and stage_root_resolved not in target.parents:
                    raise ValueError(f"压缩包包含非法路径: {info.filename}")
                if not info.is_dir():
                    total_bytes += int(info.file_size or 0)
                    if total_bytes > MAX_UNCOMPRESSED_BYTES:
                        raise ValueError("更新包解压体积超过上限")
            written_total = 0
            last_cb = 0.0
            for info in infos:
                if cancel_event is not None and cancel_event.is_set():
                    raise UpdateCanceledError("已取消更新")
                target = (stage_root_resolved / info.filename).resolve()
                if info.is_dir():
                    target.mkdir(parents=True, exist_ok=True)
                    continue
                target.parent.mkdir(parents=True, exist_ok=True)
                with z.open(info, "r") as src, open(target, "wb") as dst:
                    while True:
                        if cancel_event is not None and cancel_event.is_set():
                            raise UpdateCanceledError("已取消更新")
                        chunk = src.read(131072)
                        if not chunk:
                            break
                        written_total += len(chunk)
                        if written_total > MAX_UNCOMPRESSED_BYTES:
                            raise ValueError("更新包实际解压体积超过上限")
                        dst.write(chunk)
                        if progress_cb:
                            now = time.monotonic()
                            if now - last_cb >= 0.15 or (total_bytes and written_total >= total_bytes):
                                progress_cb("extracting", written_total, total_bytes)
                                last_cb = now
            if progress_cb:
                progress_cb("extracting", written_total, total_bytes or written_total)
    except UpdateCanceledError:
        shutil.rmtree(stage_dir, ignore_errors=True)
        try:
            if zip_path.exists():
                zip_path.unlink()
        except OSError:
            pass
        raise

    if (stage_dir / "Prisvest.exe").exists():
        app_root = stage_dir
    elif (stage_dir / "Prisvest" / "Prisvest.exe").exists():
        app_root = stage_dir / "Prisvest"
    else:
        raise ValueError("更新包中未找到 Prisvest.exe")

    # 防御性剔除任何可能覆盖用户数据的运行期文件
    for rel in ("data.json", os.path.join("models", "config.json"), os.path.join("记账", "rules.json")):
        p = app_root / rel
        if p.exists():
            try:
                p.unlink()
            except OSError:
                pass
    return app_root


def _wait_pid_exit(pid, timeout_sec=25.0):
    """等待旧实例进程彻底退出，释放 exe / DLL 句柄。"""
    try:
        pid_i = int(pid or 0)
    except (TypeError, ValueError):
        return
    if pid_i <= 0 or pid_i == os.getpid():
        return
    if os.name == "nt":
        SYNCHRONIZE = 0x00100000
        try:
            k32 = ctypes.windll.kernel32
            k32.OpenProcess.argtypes = [ctypes.c_uint32, ctypes.c_bool, ctypes.c_uint32]
            k32.OpenProcess.restype = ctypes.c_void_p
            k32.WaitForSingleObject.argtypes = [ctypes.c_void_p, ctypes.c_uint32]
            k32.WaitForSingleObject.restype = ctypes.c_uint32
            k32.CloseHandle.argtypes = [ctypes.c_void_p]
            k32.CloseHandle.restype = ctypes.c_bool
            h = k32.OpenProcess(SYNCHRONIZE, False, pid_i)
            if h:
                try:
                    k32.WaitForSingleObject(h, int(max(1.0, float(timeout_sec)) * 1000))
                finally:
                    k32.CloseHandle(h)
        except Exception:
            pass
    time.sleep(0.35)


def _copy_file_retry(src, dst, retries=20, delay=0.4):
    """字节级跳过未变更文件；仅复制新增/变化文件并带重试。"""
    src = Path(src)
    dst = Path(dst)
    dst.parent.mkdir(parents=True, exist_ok=True)
    if dst.exists():
        try:
            if dst.stat().st_size == src.stat().st_size and filecmp.cmp(str(src), str(dst), shallow=False):
                return False
        except OSError:
            pass

    last_err = None
    is_exe = dst.name.lower() == "prisvest.exe"
    for attempt in range(max(1, int(retries))):
        try:
            shutil.copy2(str(src), str(dst))
            return True
        except (PermissionError, OSError) as e:
            last_err = e
            if is_exe and attempt == 0 and dst.exists():
                old = dst.with_name(dst.name + ".old")
                try:
                    if old.exists():
                        old.unlink()
                except OSError:
                    pass
                try:
                    os.replace(str(dst), str(old))
                    shutil.copy2(str(src), str(dst))
                    try:
                        old.unlink()
                    except OSError:
                        pass
                    return True
                except OSError as e2:
                    last_err = e2
            time.sleep(delay)
    raise OSError(f"无法更新文件 {dst.name}: {last_err}")


def apply_staged_update(stage_dir, target_dir, wait_pid=None, launch=True):
    """在无终端 GUI 子进程中增量镜像覆盖目标目录并重新启动应用。"""
    stage_root = Path(stage_dir).resolve()
    target_root = Path(target_dir).resolve()
    if stage_root == target_root:
        raise ValueError("更新源目录与目标目录不能相同")
    if not (stage_root / "Prisvest.exe").exists():
        raise ValueError("暂存目录缺少 Prisvest.exe")
    target_root.mkdir(parents=True, exist_ok=True)

    _wait_pid_exit(wait_pid)

    # 1. 增量镜像 _internal（跳过完全一致文件，清理废弃文件与空目录）
    stage_internal = stage_root / "_internal"
    target_internal = target_root / "_internal"
    if stage_internal.exists():
        valid_rel = set()
        for dirpath, _dirnames, filenames in os.walk(stage_internal):
            rel_dir = os.path.relpath(dirpath, stage_internal)
            for fname in filenames:
                rel = fname if rel_dir == "." else os.path.join(rel_dir, fname)
                valid_rel.add(os.path.normpath(rel).lower())
                _copy_file_retry(Path(dirpath) / fname, target_internal / rel)
        if target_internal.exists():
            for dirpath, dirnames, filenames in os.walk(target_internal, topdown=False):
                rel_dir = os.path.relpath(dirpath, target_internal)
                for fname in filenames:
                    rel = fname if rel_dir == "." else os.path.join(rel_dir, fname)
                    if os.path.normpath(rel).lower() not in valid_rel:
                        try:
                            (Path(dirpath) / fname).unlink()
                        except OSError:
                            pass
                for dname in dirnames:
                    dp = Path(dirpath) / dname
                    try:
                        if not any(dp.iterdir()):
                            dp.rmdir()
                    except OSError:
                        pass

    # 2. 复制顶层及其他非 _internal 文件（严防覆盖用户数据）
    for dirpath, dirnames, filenames in os.walk(stage_root):
        rel_dir = os.path.relpath(dirpath, stage_root)
        if rel_dir == ".":
            dirnames[:] = [d for d in dirnames if d.lower() != "_internal" and not _is_protected_rel(d)]
        else:
            dirnames[:] = [d for d in dirnames if not _is_protected_rel(os.path.join(rel_dir, d))]
        for fname in filenames:
            rel = fname if rel_dir == "." else os.path.join(rel_dir, fname)
            if _is_protected_rel(rel):
                continue
            _copy_file_retry(Path(dirpath) / fname, target_root / rel)

    # 3. 启动新版 Prisvest.exe（无控制台窗口）
    if launch:
        exe_path = target_root / "Prisvest.exe"
        if not exe_path.exists():
            raise ValueError("更新后未找到 Prisvest.exe")
        subprocess.Popen(
            [str(exe_path)],
            cwd=str(target_root),
            env=_clean_pyinstaller_env(),
            creationflags=getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0),
            stdin=subprocess.DEVNULL,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            close_fds=True,
        )


def cleanup_old_updates(keep_version=None):
    """启动后静默清理遗留的 .old 文件与超过 1 小时的旧更新缓存目录。"""
    try:
        if getattr(sys, "frozen", False):
            old_exe = Path(sys.executable).resolve().with_name("Prisvest.exe.old")
            if old_exe.exists():
                try:
                    old_exe.unlink()
                except OSError:
                    pass
    except Exception:
        pass
    try:
        upd_base = _updates_dir()
        if not upd_base.exists():
            return
        now = time.time()
        keep = str(keep_version or "").strip()
        for entry in list(upd_base.iterdir()):
            if keep and entry.name == keep:
                continue
            try:
                if now - entry.stat().st_mtime > 3600:
                    if entry.is_dir():
                        shutil.rmtree(entry, ignore_errors=True)
                    else:
                        entry.unlink()
            except OSError:
                pass
    except Exception:
        pass


def download_and_apply(app_dir, repo=None, pid=None, _already_locked=False):
    """下载最新版本、校验 SHA256 并通过无终端 GUI 子进程原地升级重启（仅限独立 exe 模式）。"""
    global _APPLY_ACTIVE
    if not getattr(sys, "frozen", False):
        raise ValueError("源码模式请使用 git pull 更新")
    if not _already_locked:
        with _APPLY_LOCK:
            if _APPLY_ACTIVE:
                raise ValueError("更新正在进行中，请勿重复操作")
            _APPLY_ACTIVE = True
            _CANCEL_EV.clear()
            _JOB.update({
                "state": "checking",
                "version": "",
                "downloaded": 0,
                "total": 0,
                "speed": 0.0,
                "percent": 2,
                "message": "正在获取版本与校验信息…",
                "err": "",
            })
    try:
        if _CANCEL_EV.is_set():
            raise UpdateCanceledError("已取消更新")
        info = check_update(repo=repo, force=True)
        if not info.get("ok"):
            raise ValueError(info.get("err") or info.get("message") or "检查更新失败")
        if not info.get("has_update"):
            raise ValueError("当前已是最新版本，无需更新")
        dl_url = info.get("download_url") or ""
        sha_url = info.get("sha_url") or ""
        dl_size = int(info.get("download_size") or 0)
        if not dl_url or not sha_url:
            raise ValueError("该版本缺少 Windows 安装包或 SHA256 校验文件，请前往 Release 页面手动下载")

        latest = str(info.get("latest") or "").strip()
        if not _SAFE_VER_RE.fullmatch(latest):
            raise ValueError(f"无效的版本号格式：{latest}")
        _set_job(version=latest, total=dl_size, percent=4, message="正在获取版本与校验信息…")

        upd_base = _updates_dir().resolve()
        ver_dir = (upd_base / latest).resolve()
        if upd_base not in ver_dir.parents:
            raise ValueError(f"非法的更新目录：{latest}")
        zip_path = ver_dir / ASSET_NAME
        sha_path = ver_dir / SHA_ASSET_NAME
        stage_dir = ver_dir / "stage"

        _download_to(sha_url, sha_path, max_bytes=1024 * 64, timeout=20, cancel_event=_CANCEL_EV)
        sha_text = sha_path.read_text(encoding="ascii", errors="ignore")
        m = _SHA_RE.search(sha_text)
        if not m:
            raise ValueError("无法解析 SHA256 校验文件")
        expected_sha = m.group(1).lower()

        _set_job(state="downloading", downloaded=0, total=dl_size, speed=0.0, percent=5, message="正在下载安装包…")

        def _on_dl_progress(got, total, speed):
            eff_total = total or dl_size
            pct = 5 + int(75 * min(1.0, got / eff_total)) if eff_total > 0 else 40
            _set_job(
                state="downloading",
                downloaded=int(got),
                total=int(eff_total),
                speed=float(speed),
                percent=max(5, min(80, pct)),
                message="正在下载安装包…",
            )

        _download_to(
            dl_url,
            zip_path,
            max_bytes=MAX_ZIP_BYTES,
            timeout=120,
            expected_size=dl_size,
            progress_cb=_on_dl_progress,
            cancel_event=_CANCEL_EV,
        )

        def _on_stage_progress(phase, done, total):
            if phase == "verifying":
                pct = 80 + int(8 * min(1.0, done / total)) if total > 0 else 84
                _set_job(state="verifying", speed=0.0, percent=max(80, min(88, pct)), message="正在校验安装包完整性 (SHA256)…")
            elif phase == "extracting":
                pct = 88 + int(10 * min(1.0, done / total)) if total > 0 else 93
                _set_job(state="extracting", speed=0.0, percent=max(88, min(98, pct)), message="正在解压更新包…")

        _set_job(state="verifying", speed=0.0, percent=80, message="正在校验安装包完整性 (SHA256)…")
        stage_root = stage_update_zip(
            zip_path,
            expected_sha,
            stage_dir,
            progress_cb=_on_stage_progress,
            cancel_event=_CANCEL_EV,
        )

        if _CANCEL_EV.is_set():
            raise UpdateCanceledError("已取消更新")

        target_pid = int(pid if pid is not None else os.getpid())
        target_dir = Path(app_dir).resolve()
        stage_exe = stage_root / "Prisvest.exe"
        _set_job(state="restarting", speed=0.0, percent=100, message="更新已就绪，正在自动重启应用…")
        subprocess.Popen(
            [
                str(stage_exe),
                "--apply-update",
                "--pid", str(target_pid),
                "--stage", str(stage_root),
                "--target", str(target_dir),
            ],
            cwd=str(stage_root),
            env=_clean_pyinstaller_env(),
            creationflags=getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0),
            stdin=subprocess.DEVNULL,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            close_fds=True,
        )
        return {"ok": True, "restarting": True, "version": latest}
    except UpdateCanceledError:
        with _APPLY_LOCK:
            _APPLY_ACTIVE = False
            _CANCEL_EV.clear()
            _JOB.update({
                "state": "canceled",
                "speed": 0.0,
                "percent": 0,
                "message": "已取消更新",
                "err": "",
            })
        return {"ok": False, "canceled": True}
    except Exception as e:
        with _APPLY_LOCK:
            _APPLY_ACTIVE = False
            _CANCEL_EV.clear()
            _JOB.update({
                "state": "error",
                "speed": 0.0,
                "message": "",
                "err": str(e)[:300],
            })
        raise


def start_update_job(app_dir, repo=None, pid=None, on_ready_quit=None):
    """在后台线程启动应用内更新任务并立即返回，供前端轮询实时进度。"""
    global _APPLY_ACTIVE
    if not getattr(sys, "frozen", False):
        raise ValueError("源码模式请使用 git pull 更新")
    with _APPLY_LOCK:
        if _APPLY_ACTIVE:
            return {"ok": True, "already_running": True, "status": get_update_status()}
        _APPLY_ACTIVE = True
        _CANCEL_EV.clear()
        _JOB.update({
            "state": "checking",
            "version": "",
            "downloaded": 0,
            "total": 0,
            "speed": 0.0,
            "percent": 2,
            "message": "正在获取版本与校验信息…",
            "err": "",
        })

    def _worker():
        try:
            out = download_and_apply(app_dir, repo=repo, pid=pid, _already_locked=True)
            if out and out.get("ok") and out.get("restarting") and callable(on_ready_quit):
                t = threading.Timer(0.6, on_ready_quit)
                t.daemon = True
                t.start()
        except Exception:
            # 错误状态已写入 _JOB，由前端轮询展示
            pass

    threading.Thread(target=_worker, daemon=True, name="prisvest-updater").start()
    return {"ok": True, "started": True, "status": get_update_status()}
