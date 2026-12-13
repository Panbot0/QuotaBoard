"""GitHub Release 检查更新与自动下载安装（静默替换 exe 并重启）。"""
from __future__ import annotations

import hashlib
import os
import pathlib
import re
import shutil
import subprocess
import sys
import tempfile
import threading
import time
import urllib.parse
import zipfile
from contextlib import contextmanager

import requests

from . import config
from .privacy import cli_env, restrict
from .version import VERSION

REPO = "Panbot0/QuotaBoard"
REPO_URL = f"https://github.com/{REPO}"
API_LATEST = f"https://api.github.com/repos/{REPO}/releases/latest"
WEB_LATEST = f"https://github.com/{REPO}/releases/latest"

ON_BEFORE_UPDATE_EXIT = [None]
RELEASE_KEY = bytes.fromhex("fece5343ea87c9335c1e46c42addf5e1d7bd855f0c81b53e0a41873a266c4a7b")


def signature_name(name, version):
    return f"v{version}/{name}" if name.lower().endswith(".exe") else name


def signed_message(name, digest):
    return f"QuotaBoard-v1\n{name}\n{digest}".encode("ascii")


def verify_signature(name, digest, signature):
    from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PublicKey
    try:
        Ed25519PublicKey.from_public_bytes(RELEASE_KEY).verify(signature, signed_message(name, digest))
    except Exception as exc:
        raise RuntimeError("发行签名验证失败，已停止更新") from exc


MAX_ASSET_BYTES = 256 * 1024 * 1024


def _verified_asset(tag: str, assets: list[dict]) -> dict | None:
    if not re.fullmatch(r"v?\d+\.\d+\.\d+", tag):
        return None
    version = tag.removeprefix("v")
    base = f"QuotaBoard-release-{version}_windows_x64"
    for name in ("QuotaBoard.exe", base + ".exe", base + ".zip"):
        url = f"{REPO_URL}/releases/download/{tag}/{name}"
        for asset in assets:
            if (asset.get("name") == name and asset.get("browser_download_url") == url
                    and re.fullmatch(r"sha256:[0-9a-f]{64}", str(asset.get("digest")))
                    and type(asset.get("size")) is int and 0 < asset["size"] <= MAX_ASSET_BYTES):
                return asset
    return None


@contextmanager
def _asset_response(url: str):
    for _ in range(5):
        with requests.get(url, headers={"User-Agent": f"QuotaBoard/{VERSION}"},
                          stream=True, timeout=30, allow_redirects=False) as response:
            if not response.is_redirect:
                response.raise_for_status()
                yield response
                return
            url = urllib.parse.urljoin(url, response.headers["Location"])
            target = urllib.parse.urlsplit(url)
            if (target.scheme != "https" or target.hostname not in
                    {"objects.githubusercontent.com", "release-assets.githubusercontent.com"}
                    or target.username or target.password or target.port not in (None, 443)):
                raise RuntimeError("下载重定向地址不受信任")
    raise RuntimeError("下载重定向次数过多")


def parse_version(tag: str | None) -> tuple[int, ...]:
    s = str(tag or "").strip()
    if s.startswith(("v", "V")):
        s = s[1:]
    nums = [int(x) for x in re.findall(r"\d+", s.split("-", 1)[0])]
    while len(nums) < 3:
        nums.append(0)
    return tuple(nums[:4])


def is_newer(latest: str | None, current: str = VERSION) -> bool:
    if not latest:
        return False
    return parse_version(latest) > parse_version(current)


def _extract_executable(downloaded: pathlib.Path, stage_dir: pathlib.Path) -> pathlib.Path:
    out_exe = stage_dir / "QuotaBoard.new.exe"
    if downloaded.suffix.lower() == ".exe":
        downloaded.replace(out_exe)
    else:
        with zipfile.ZipFile(downloaded, "r") as zf:
            matches = [info for info in zf.infolist() if info.filename == "QuotaBoard.exe"]
            if len(matches) != 1 or not 0 < matches[0].file_size <= MAX_ASSET_BYTES:
                raise RuntimeError("更新包必须包含唯一的 QuotaBoard.exe")
            with zf.open(matches[0]) as src, out_exe.open("wb") as dst:
                shutil.copyfileobj(src, dst)

    size = out_exe.stat().st_size if out_exe.is_file() else 0
    with out_exe.open("rb") as executable:
        header = executable.read(2)
    if size < 1_000_000 or header != b"MZ":
        raise RuntimeError("下载的安装文件校验失败，请重试")
    return out_exe


def _build_updater_ps1() -> str:
    return r"""
param([int]$OldPid, [string]$NewExe, [string]$TargetExe, [string]$StageDir, [string]$ErrorPath)
$ErrorActionPreference = "Stop"
$workingDir = Split-Path -Parent $TargetExe
$stage = Get-Item -LiteralPath $StageDir
if ($stage.Parent.FullName -ne $workingDir -or -not $stage.Name.StartsWith(".quotaboard-update-") -or
    ($stage.Attributes -band [IO.FileAttributes]::ReparsePoint)) { throw "Invalid staging directory." }
$backup = Join-Path $StageDir "QuotaBoard.previous.exe"
$ready = Join-Path $StageDir "ready"
$newProcess = $null
$replaced = $false
$clean = $false
$env:PYINSTALLER_RESET_ENVIRONMENT = "1"

function Swap-Executable($source, $destination, $backupPath) {
    for ($attempt = 0; $attempt -lt 50; $attempt++) {
        try {
            [IO.File]::Replace($source, $destination, $backupPath)
            return
        } catch [IO.IOException] {
            if ($attempt -eq 49) { throw }
            Start-Sleep -Milliseconds 200
        }
    }
}

try {
    if (-not (Test-Path -LiteralPath $NewExe -PathType Leaf) -or
        -not (Test-Path -LiteralPath $TargetExe -PathType Leaf)) { throw "Update files are missing." }
    New-Item -ItemType File -Path (Join-Path $StageDir "armed") | Out-Null
    $oldProcess = Get-Process -Id $OldPid -ErrorAction SilentlyContinue
    if ($oldProcess -and -not $oldProcess.WaitForExit(25000)) {
        throw "Running version did not exit."
    }
    Swap-Executable $NewExe $TargetExe $backup
    $replaced = $true
    $arguments = '--update-ready "' + $ready + '"'
    $newProcess = Start-Process -FilePath $TargetExe -WorkingDirectory $workingDir -ArgumentList $arguments -PassThru
    $timeout = (Get-Date).AddSeconds(45)
    while ((Get-Date) -lt $timeout -and -not $newProcess.HasExited -and -not (Test-Path -LiteralPath $ready)) {
        Start-Sleep -Milliseconds 150
    }
    if ($newProcess.HasExited -or -not (Test-Path -LiteralPath $ready)) {
        throw "Updated application did not become ready."
    }
    $clean = $true
} catch {
    $reason = $_.Exception.Message
    try {
        if ($replaced) {
            if ($newProcess -and -not $newProcess.HasExited) {
                & (Join-Path $env:SystemRoot 'System32\taskkill.exe') /PID $newProcess.Id /T /F | Out-Null
            }
            Swap-Executable $backup $TargetExe (Join-Path $StageDir "QuotaBoard.failed.exe")
        }
        Set-Content -LiteralPath $ErrorPath -Encoding UTF8 -Value $reason
        if (-not (Get-Process -Id $OldPid -ErrorAction SilentlyContinue)) {
            Start-Process -FilePath $TargetExe -WorkingDirectory $workingDir
        }
        $clean = $true
    } catch {
        Set-Content -LiteralPath $ErrorPath -Encoding UTF8 -Value "$reason Recovery failed: $_. Recovery directory: $StageDir"
    }
} finally {
    if ($clean) {
        Remove-Item -LiteralPath $StageDir -Recurse -Force -ErrorAction SilentlyContinue
    }
}
"""


class Updater:
    def __init__(self) -> None:
        self._check_after = 0.0
        self._release_until = 0.0
        self._lock = threading.Lock()
        self._state: dict = {
            "current": VERSION,
            "repo": REPO,
            "checking": False,
            "available": False,
            "latest": "",
            "notes": "",
            "asset_name": "",
            "asset_url": "",
            "asset_size": 0,
            "asset_digest": "",
            "checked_at": 0.0,
            "stage": "idle",
            "progress": 0,
            "downloaded": 0,
            "total": 0,
            "error": "",
            "can_auto_install": bool(getattr(sys, "frozen", False) and os.name == "nt"),
        }

    def status(self) -> dict:
        with self._lock:
            state = dict(self._state)
        try:
            state["install_error"] = (config.DATA / "updates" / "last-error.txt").read_text(
                encoding="utf-8-sig").strip()[:300]
        except (OSError, UnicodeError):
            state["install_error"] = ""
        return state

    def _fetch_latest_via_web(self, timeout: float) -> dict | None:
        """只读取 Release 页面跳转后的版本号，较新版本的详情由 API 提供。"""
        headers = {
            "User-Agent": f"Mozilla/5.0 QuotaBoard/{VERSION}",
            "Accept": "text/html,application/xhtml+xml",
        }
        resp = requests.get(WEB_LATEST, headers=headers, timeout=timeout, allow_redirects=True)
        if resp.status_code == 404:
            return {"no_release": True}
        resp.raise_for_status()
        final_url = resp.url or ""
        m = re.search(r"/releases/tag/([^/?#]+)", final_url)
        if not m:
            if final_url.rstrip("/").endswith("/releases"):
                return {"no_release": True}
            return None
        raw_tag = m.group(1)
        tag = urllib.parse.unquote(raw_tag).strip()
        return {"tag_name": tag}

    def _fetch_latest_via_api(self, timeout: float) -> dict:
        resp = requests.get(
            API_LATEST,
            headers={
                "Accept": "application/vnd.github+json",
                "User-Agent": f"QuotaBoard/{VERSION}",
            },
            timeout=timeout,
            allow_redirects=False,
        )
        if 300 <= resp.status_code < 400:
            raise RuntimeError("GitHub 发布元数据地址发生重定向")
        if resp.status_code == 404:
            return {"no_release": True}
        if resp.status_code in (403, 429):
            headers = resp.headers
            retry = headers.get("Retry-After", "")
            reset = headers.get("X-RateLimit-Reset", "")
            delay = int(retry) if retry.isdecimal() else 60
            if headers.get("X-RateLimit-Remaining") == "0" and reset.isdecimal():
                delay = max(delay, int(reset) - time.time() + 1)
            with self._lock:
                self._check_after = time.monotonic() + min(7200, max(60, delay))
            raise RuntimeError("GitHub API 请求频率受限，请稍后再试")
        resp.raise_for_status()
        return resp.json() or {}

    def check(self, *, timeout: float = 12.0) -> dict:
        with self._lock:
            if self._state["stage"] in ("checking", "downloading", "extracting", "installing"):
                return dict(self._state)
            if time.monotonic() < self._check_after:
                return dict(self._state)
            self._check_after = time.monotonic() + 30
            self._state["checking"] = True
            self._state["stage"] = "checking"
            self._state["error"] = ""

        try:
            data = None
            web_err: Exception | None = None
            try:
                data = self._fetch_latest_via_web(timeout)
            except Exception as exc:
                web_err = exc
            web_tag = str((data or {}).get("tag_name", ""))
            # Reuse the verified asset metadata only while the release tag still matches.
            with self._lock:
                if (web_tag.removeprefix("v") == self._state["latest"]
                        and self._state["asset_url"] and time.monotonic() < self._release_until):
                    self._state.update(checking=False, stage="idle", checked_at=time.time())
                    return dict(self._state)
            if data is None or data.get("no_release") or is_newer(web_tag, VERSION):
                try:
                    data = self._fetch_latest_via_api(timeout)
                except Exception as exc:
                    if web_err is not None and not isinstance(exc, RuntimeError):
                        raise web_err
                    raise

            if data.get("no_release"):
                with self._lock:
                    self._state.update(
                        checking=False,
                        stage="idle",
                        available=False,
                        latest=VERSION,
                        asset_name="",
                        asset_url="",
                        asset_size=0,
                        asset_digest="",
                        checked_at=time.time(),
                        error="",
                    )
                    return dict(self._state)

            tag = str(data.get("tag_name") or "").strip()
            clean_ver = tag[1:] if tag.startswith(("v", "V")) else tag
            asset = _verified_asset(tag, data.get("assets") or [])
            avail = is_newer(clean_ver, VERSION)
            with self._lock:
                self._release_until = time.monotonic() + 600 if asset else 0.0
                self._state.update(
                    checking=False,
                    stage="idle",
                    available=avail,
                    latest=clean_ver or VERSION,
                    notes=str(data.get("body") or "")[:4000],
                    asset_name=str((asset or {}).get("name") or ""),
                    asset_url=str((asset or {}).get("browser_download_url") or ""),
                    asset_size=int((asset or {}).get("size") or 0),
                    asset_digest=str((asset or {}).get("digest") or ""),
                    checked_at=time.time(),
                    error="",
                )
                return dict(self._state)
        except Exception as exc:
            msg = str(exc) if isinstance(exc, RuntimeError) else "检查更新失败，请检查网络连接"
            with self._lock:
                self._state.update(
                    checking=False,
                    stage="error",
                    available=False,
                    latest="",
                    asset_name="",
                    asset_url="",
                    asset_size=0,
                    asset_digest="",
                    checked_at=time.time(),
                    error=msg,
                )
                return dict(self._state)

    def start_install(self) -> dict:
        with self._lock:
            if self._state["stage"] == "checking":
                raise RuntimeError("正在检查更新，请稍后再试")
            if self._state["stage"] in ("downloading", "extracting", "installing"):
                return dict(self._state)
            if not self._state["available"]:
                raise RuntimeError("当前已是最新版本")
            url = self._state["asset_url"]
            name = self._state["asset_name"]
            digest = self._state["asset_digest"]
            size = self._state["asset_size"]
            if not url or not digest:
                raise RuntimeError("该版本未提供可自动下载的 Windows 安装包")
            if not self._state["can_auto_install"]:
                raise RuntimeError("源码开发模式不支持自动覆盖安装，请前往 GitHub Release 下载")
            self._state.update(
                stage="downloading",
                progress=0,
                downloaded=0,
                total=self._state["asset_size"],
                error="",
            )

        threading.Thread(target=self._run_install, args=(url, name, digest, size), daemon=True).start()
        return self.status()

    def _run_install(self, url: str, asset_name: str, digest: str, size: int) -> None:
        stage_dir = None
        helper = None
        try:
            target_exe = pathlib.Path(sys.executable).resolve()
            stage_dir = pathlib.Path(tempfile.mkdtemp(prefix=".quotaboard-update-", dir=target_exe.parent))
            restrict(stage_dir)
            download_path = stage_dir / asset_name
            checksum = hashlib.sha256()
            with _asset_response(url) as resp:
                done = 0
                with open(download_path, "wb") as f:
                    for chunk in resp.iter_content(chunk_size=65536):
                        if not chunk:
                            continue
                        done += len(chunk)
                        if done > size:
                            raise RuntimeError("下载文件超出发行包大小")
                        f.write(chunk)
                        checksum.update(chunk)
                        pct = int(min(99, round(done * 100 / size)))
                        with self._lock:
                            self._state["downloaded"] = done
                            self._state["total"] = size
                            self._state["progress"] = pct
            if done != size or "sha256:" + checksum.hexdigest() != digest:
                raise RuntimeError("发行包 SHA-256 或大小校验失败")

            with self._lock:
                self._state["stage"] = "extracting"
                self._state["progress"] = 100

            with _asset_response(url + ".sig") as response:
                signature = response.raw.read(65)
                version = url.rsplit("/", 2)[-2].removeprefix("v")
                verify_signature(signature_name(asset_name, version), digest, signature)
            new_exe = _extract_executable(download_path, stage_dir)
            pid = os.getpid()

            ps1_path = stage_dir / "replace.ps1"
            ps1_path.write_text(_build_updater_ps1(), encoding="utf-8-sig", newline="")
            error_path = config.DATA / "updates" / "last-error.txt"
            error_path.parent.mkdir(parents=True, exist_ok=True)
            error_path.unlink(missing_ok=True)

            with self._lock:
                self._state["stage"] = "installing"

            # DETACHED_PROCESS can make Windows PowerShell exit before running -File.
            powershell = pathlib.Path(os.environ["SystemRoot"]) / "System32/WindowsPowerShell/v1.0/powershell.exe"
            helper = subprocess.Popen(
                [
                    str(powershell),
                    "-NoProfile",
                    "-NonInteractive",
                    "-WindowStyle", "Hidden",
                    "-ExecutionPolicy", "Bypass",
                    "-File", str(ps1_path),
                    "-OldPid", str(pid),
                    "-NewExe", str(new_exe),
                    "-TargetExe", str(target_exe),
                    "-StageDir", str(stage_dir),
                    "-ErrorPath", str(error_path),
                ],
                env=cli_env(), close_fds=True,
                creationflags=subprocess.CREATE_NO_WINDOW,
                stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
            )

            armed = stage_dir / "armed"
            deadline = time.monotonic() + 8
            while not armed.is_file() and helper.poll() is None and time.monotonic() < deadline:
                time.sleep(0.05)
            if not armed.is_file() or helper.poll() is not None:
                code = helper.poll()
                reason = "启动超时" if code is None else f"脚本提前退出，退出码 {code}"
                raise RuntimeError(f"更新助手未就绪（{reason}），应用将保持运行")
            if callable(ON_BEFORE_UPDATE_EXIT[0]):
                try:
                    ON_BEFORE_UPDATE_EXIT[0]()
                except Exception:
                    pass
            os._exit(0)
        except Exception as exc:
            if helper is not None and helper.poll() is None:
                helper.terminate()
                try:
                    helper.wait(timeout=3)
                except subprocess.TimeoutExpired:
                    helper.kill()
            try:
                if stage_dir is not None:
                    shutil.rmtree(stage_dir, ignore_errors=True)
            except Exception:
                pass
            msg = str(exc) if isinstance(exc, RuntimeError) else f"下载安装失败：{exc}"
            with self._lock:
                self._state.update(stage="error", error=msg)


updater = Updater()
