# -*- coding: utf-8 -*-
"""应用内更新：检测 GitHub Releases 新版、校验 SHA256 并原地升级重启（纯标准库）。"""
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

APP_VERSION = "1.0.0"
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
_APPLY_LOCK = threading.Lock()
_APPLY_ACTIVE = False
_CACHE = {"ts": 0.0, "repo": None, "result": None}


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
    sha_url = ""
    for asset in (payload.get("assets") or []):
        name = str(asset.get("name") or "")
        url = str(asset.get("browser_download_url") or "")
        if not _is_allowed_github_url(url):
            continue
        if name == ASSET_NAME:
            dl_url = url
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
        "sha_url": sha_url,
        "published_at": published_at,
        "notes": body,
        "message": (f"发现新版本 v{latest}" if has_upd else "当前已是最新版本"),
    }
    _CACHE.update({"ts": now_mono, "repo": target_repo, "result": dict(res)})
    return res


def _sha256_file(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest().lower()


class _AllowedRedirectHandler(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        if not _is_allowed_github_url(newurl):
            raise ValueError(f"拒绝非 GitHub 官方 HTTPS 重定向地址: {newurl}")
        return super().redirect_request(req, fp, code, msg, headers, newurl)


def _download_to(url, dest, max_bytes=MAX_ZIP_BYTES, timeout=60):
    if not _is_allowed_github_url(url):
        raise ValueError("拒绝非 GitHub 官方 HTTPS 下载地址")
    dest = Path(dest)
    dest.parent.mkdir(parents=True, exist_ok=True)
    req = urllib.request.Request(url, headers={"User-Agent": f"Prisvest/{APP_VERSION}"})
    opener = urllib.request.build_opener(_AllowedRedirectHandler)
    got = 0
    with opener.open(req, timeout=timeout) as resp:
        final_url = resp.geturl()
        if not _is_allowed_github_url(final_url):
            raise ValueError("重定向目标非 GitHub 官方 HTTPS 地址")
        with open(dest, "wb") as f:
            while True:
                chunk = resp.read(131072)
                if not chunk:
                    break
                got += len(chunk)
                if got > max_bytes:
                    raise ValueError("下载文件超过大小上限")
                f.write(chunk)
    return dest


def stage_update_zip(zip_path, expected_sha256, stage_dir):
    """校验 SHA256 并安全解压更新包，返回包含 Prisvest.exe 的根目录 Path。"""
    zip_path = Path(zip_path)
    stage_dir = Path(stage_dir)
    exp = str(expected_sha256 or "").strip().lower()
    if not _SHA_RE.fullmatch(exp):
        raise ValueError("SHA256 校验值格式无效")
    actual = _sha256_file(zip_path)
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
        for info in infos:
            target = (stage_root_resolved / info.filename).resolve()
            if info.is_dir():
                target.mkdir(parents=True, exist_ok=True)
                continue
            target.parent.mkdir(parents=True, exist_ok=True)
            with z.open(info, "r") as src, open(target, "wb") as dst:
                while True:
                    chunk = src.read(131072)
                    if not chunk:
                        break
                    written_total += len(chunk)
                    if written_total > MAX_UNCOMPRESSED_BYTES:
                        raise ValueError("更新包实际解压体积超过上限")
                    dst.write(chunk)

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


def _write_apply_script(script_path):
    content = "\r\n".join([
        "@echo off",
        "chcp 65001 >nul",
        "setlocal",
        "set /a tries=0",
        ":wait_loop",
        'tasklist /FI "PID eq %PRISVEST_PID%" /NH 2>nul | find "%PRISVEST_PID%" >nul',
        "if errorlevel 1 goto do_copy",
        "set /a tries+=1",
        "if %tries% GEQ 20 goto do_copy",
        "ping 127.0.0.1 -n 2 >nul",
        "goto wait_loop",
        ":do_copy",
        'if exist "%PRISVEST_STAGE%\\_internal" (',
        '  robocopy "%PRISVEST_STAGE%\\_internal" "%PRISVEST_TARGET%\\_internal" /MIR /R:5 /W:1 /NFL /NDL /NJH /NJS >nul',
        "  if errorlevel 8 exit /b 1",
        ")",
        'robocopy "%PRISVEST_STAGE%" "%PRISVEST_TARGET%" /E /XD _internal /R:5 /W:1 /NFL /NDL /NJH /NJS >nul',
        "if errorlevel 8 exit /b 1",
        'start "" "%PRISVEST_TARGET%\\Prisvest.exe"',
        "endlocal",
        "",
    ])
    script_path = Path(script_path)
    script_path.parent.mkdir(parents=True, exist_ok=True)
    script_path.write_text(content, encoding="ascii")
    return script_path


def download_and_apply(app_dir, repo=None, pid=None):
    """下载最新版本、校验 SHA256 并拉起脱离更新脚本覆盖重启（仅限独立 exe 模式）。"""
    global _APPLY_ACTIVE
    if not getattr(sys, "frozen", False):
        raise ValueError("源码模式请使用 git pull 更新")
    with _APPLY_LOCK:
        if _APPLY_ACTIVE:
            raise ValueError("更新正在进行中，请勿重复操作")
        _APPLY_ACTIVE = True
    try:
        info = check_update(repo=repo, force=True)
        if not info.get("ok"):
            raise ValueError(info.get("err") or info.get("message") or "检查更新失败")
        if not info.get("has_update"):
            raise ValueError("当前已是最新版本，无需更新")
        dl_url = info.get("download_url") or ""
        sha_url = info.get("sha_url") or ""
        if not dl_url or not sha_url:
            raise ValueError("该版本缺少 Windows 安装包或 SHA256 校验文件，请前往 Release 页面手动下载")

        latest = str(info.get("latest") or "").strip()
        if not _SAFE_VER_RE.fullmatch(latest):
            raise ValueError(f"无效的版本号格式：{latest}")
        upd_base = _updates_dir().resolve()
        ver_dir = (upd_base / latest).resolve()
        if upd_base not in ver_dir.parents:
            raise ValueError(f"非法的更新目录：{latest}")
        zip_path = ver_dir / ASSET_NAME
        sha_path = ver_dir / SHA_ASSET_NAME
        stage_dir = ver_dir / "stage"

        _download_to(sha_url, sha_path, max_bytes=1024 * 64, timeout=20)
        sha_text = sha_path.read_text(encoding="ascii", errors="ignore")
        m = _SHA_RE.search(sha_text)
        if not m:
            raise ValueError("无法解析 SHA256 校验文件")
        expected_sha = m.group(1).lower()

        _download_to(dl_url, zip_path, max_bytes=MAX_ZIP_BYTES, timeout=120)
        stage_root = stage_update_zip(zip_path, expected_sha, stage_dir)

        script_path = _write_apply_script(upd_base / "apply_update.cmd")
        env = dict(os.environ)
        env["PRISVEST_STAGE"] = str(stage_root)
        env["PRISVEST_TARGET"] = str(Path(app_dir))
        env["PRISVEST_PID"] = str(pid if pid is not None else os.getpid())
        flags = (
            getattr(subprocess, "DETACHED_PROCESS", 0)
            | getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0)
            | getattr(subprocess, "CREATE_NO_WINDOW", 0)
        )
        subprocess.Popen(
            ["cmd.exe", "/c", str(script_path)],
            env=env,
            creationflags=flags,
            close_fds=True,
        )
        return {"ok": True, "restarting": True, "version": latest}
    except Exception:
        with _APPLY_LOCK:
            _APPLY_ACTIVE = False
        raise
