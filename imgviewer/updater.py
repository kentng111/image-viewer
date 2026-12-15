"""GitHub のリリースから新しい版を取ってきて入れ替える(UI に依存しない部分)。k_pdf-viewer の updater を移植。

流れ: check() で最新リリースを調べる → download() で zip を取る → prepare() で展開
      → launch_swap() が、このアプリの終了を待って入れ替え・再起動する小さなスクリプトを起動する。
配布側は GitHub の Releases に `ImageViewer-版-win64.zip`(package.bat が作るもの)を添付する。
同じ名前に .sha256 を付けたファイルがあれば、ダウンロードの完全性を確かめる。
"""
from __future__ import annotations

import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import urllib.request
import zipfile

from . import APP_NAME, __version__

EXE_NAME = "ImageViewer.exe"
API = "https://api.github.com/repos/{repo}/releases/latest"
ASSET_RE = re.compile(r"^ImageViewer-.+-win64\.zip$", re.I)
REPO_RE = re.compile(r"^[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+$")
ALLOWED_HOSTS = ("github.com", "githubusercontent.com", "api.github.com")
TIMEOUT = 20


class UpdateError(Exception):
    pass


def parse_version(text: str) -> tuple:
    """'v0.17.0' → (0, 17, 0)。数字以外は無視する。"""
    nums = re.findall(r"\d+", text or "")
    return tuple(int(n) for n in nums[:4])


def is_newer(latest: str, current: str = __version__) -> bool:
    return parse_version(latest) > parse_version(current)


def normalize_repo(text: str) -> str:
    """'owner/repo' または GitHub の URL から 'owner/repo' を取り出す。不正なら空文字。"""
    t = (text or "").strip()
    t = re.sub(r"^https?://github\.com/", "", t, flags=re.I).strip("/")
    t = re.sub(r"\.git$", "", t)
    t = "/".join(t.split("/")[:2])
    return t if REPO_RE.match(t) else ""


def _check_url(url: str) -> None:
    from urllib.parse import urlparse
    u = urlparse(url)
    host = (u.hostname or "").lower()
    if u.scheme != "https" or not any(host == h or host.endswith("." + h) for h in ALLOWED_HOSTS):
        raise UpdateError("GitHub 以外のアドレスからはダウンロードしません")


def _open(url: str, accept: str | None = None):
    _check_url(url)
    req = urllib.request.Request(url, headers={"User-Agent": f"{APP_NAME}-updater",
                                               **({"Accept": accept} if accept else {})})
    try:
        return urllib.request.urlopen(req, timeout=TIMEOUT)
    except Exception as e:
        raise UpdateError(f"GitHub に接続できませんでした: {e}") from e


def parse_release(rel: dict) -> dict:
    """GitHub API の応答(latest release)から必要な情報を取り出す。"""
    tag = rel.get("tag_name") or ""
    assets = rel.get("assets") or []
    zips = [a for a in assets if ASSET_RE.match(a.get("name", ""))]
    if not zips:
        raise UpdateError("最新のリリースに ImageViewer-版-win64.zip が添付されていません")
    a = zips[0]
    sha = next((x for x in assets if x.get("name") == a["name"] + ".sha256"), None)
    return {"version": tag.lstrip("vV"), "tag": tag, "notes": rel.get("body") or "",
            "url": a["browser_download_url"], "size": int(a.get("size") or 0),
            "sha_url": sha["browser_download_url"] if sha else None,
            "newer": is_newer(tag)}


def check(repo: str) -> dict:
    """最新リリースを調べる。戻り値: {version, tag, notes, url, size, sha_url, newer}。"""
    repo = normalize_repo(repo)
    if not repo:
        raise UpdateError("GitHub のリポジトリを「ユーザー名/リポジトリ名」の形で指定してください")
    with _open(API.format(repo=repo), "application/vnd.github+json") as r:
        try:
            rel = json.loads(r.read().decode("utf-8"))
        except Exception as e:
            raise UpdateError("GitHub の応答を読めませんでした") from e
    return parse_release(rel)


def download(info: dict, dest_dir: str, progress=None, cancelled=None) -> str:
    """zip を dest_dir に保存して、そのパスを返す。progress(受信済み, 全体)。"""
    path = os.path.join(dest_dir, "update.zip")
    h = hashlib.sha256()
    with _open(info["url"]) as r, open(path, "wb") as f:
        total = int(r.headers.get("Content-Length") or info.get("size") or 0)
        got = 0
        while True:
            if cancelled and cancelled():
                raise UpdateError("中止しました")
            chunk = r.read(256 * 1024)
            if not chunk:
                break
            f.write(chunk)
            h.update(chunk)
            got += len(chunk)
            if progress:
                progress(got, total)
    if info.get("sha_url"):
        with _open(info["sha_url"]) as r:
            m = re.search(r"\b[0-9a-fA-F]{64}\b", r.read(4096).decode("utf-8", "ignore"))
        if not m or m.group(0).lower() != h.hexdigest():
            raise UpdateError("ダウンロードしたファイルが壊れています(チェックサムが一致しません)")
    return path


def prepare(zip_path: str, work_dir: str) -> str:
    """zip を展開して、ImageViewer.exe があるフォルダ(新しい版のアプリ本体)のパスを返す。"""
    out = os.path.join(work_dir, "new")
    root = os.path.realpath(out)
    os.makedirs(out, exist_ok=True)
    try:
        with zipfile.ZipFile(zip_path) as z:
            for n in z.namelist():
                if not os.path.realpath(os.path.join(out, n)).startswith(root + os.sep):
                    raise UpdateError("zip の中身が不正です")
            z.extractall(out)
    except zipfile.BadZipFile as e:
        raise UpdateError("zip を開けませんでした") from e
    for dirpath, _dirs, files in os.walk(out):
        if EXE_NAME in files:
            return dirpath
    raise UpdateError(f"zip の中に {EXE_NAME} が見つかりません")


def app_dir() -> str | None:
    """入れ替える対象(いま動いているアプリのフォルダ)。ソースから動かしているときは None。"""
    return os.path.dirname(os.path.abspath(sys.executable)) if getattr(sys, "frozen", False) else None


# ASCII だけで書く(PowerShell スクリプトの文字化け防止)
SWAP_PS1 = r"""param([int]$ProcId, [string]$New, [string]$Dest, [string]$Work)
$ErrorActionPreference = "Continue"
$log = Join-Path $Work "update.log"
"start $(Get-Date)" | Out-File $log
$p = Get-Process -Id $ProcId -ErrorAction SilentlyContinue
if ($p) { $p.WaitForExit(120000) | Out-Null }
$ok = $false
for ($i = 0; $i -lt 20 -and -not $ok; $i++) {
  robocopy $New $Dest /MIR /R:2 /W:1 /NFL /NDL /NJH /NJS /NP | Out-File $log -Append
  if ($LASTEXITCODE -lt 8) { $ok = $true } else { Start-Sleep 2 }
}
if ($ok) { "swapped" | Out-File $log -Append } else { "FAILED" | Out-File $log -Append }
Start-Process (Join-Path $Dest "ImageViewer.exe")
Start-Sleep 5
if ($ok) { Remove-Item (Join-Path $Work "new") -Recurse -Force -ErrorAction SilentlyContinue }
"""


def launch_swap(new_dir: str, work_dir: str) -> subprocess.Popen:
    """このアプリが終了したら新しい版に入れ替えて起動し直すスクリプトを起動する。"""
    dest = app_dir()
    if not dest:
        raise UpdateError("ソースから実行しているため自動では入れ替えられません(exe 版で使えます)")
    ps1 = os.path.join(work_dir, "swap.ps1")
    with open(ps1, "w", encoding="utf-8-sig") as f:      # BOM 付き(日本語パスの文字化け防止)
        f.write(SWAP_PS1)
    flags = getattr(subprocess, "CREATE_NO_WINDOW", 0)
    return subprocess.Popen(
        ["powershell", "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", ps1,
         "-ProcId", str(os.getpid()), "-New", new_dir, "-Dest", dest, "-Work", work_dir],
        creationflags=flags, close_fds=True)


def new_work_dir() -> str:
    return tempfile.mkdtemp(prefix="imageviewer-update-")


def cleanup(work_dir: str) -> None:
    shutil.rmtree(work_dir, ignore_errors=True)
