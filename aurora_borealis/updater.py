"""Cross-platform application auto-update helpers using GitHub Releases."""

from __future__ import annotations

import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import urllib.error
import urllib.request
import zipfile
from dataclasses import dataclass
from pathlib import Path
from typing import Callable, Optional, Sequence

from . import __app_name__, __version__
from .paths import get_appimage_sandbox_dir
from .platform_utils import clean_subprocess_env, is_frozen_linux

DEFAULT_GITHUB_REPO = "LukasSchwei/aurora-borealis"
RELEASES_LATEST_URL = "https://api.github.com/repos/{repo}/releases/latest"
DEFAULT_TIMEOUT_SEC = 10.0

_SEMVER_RE = re.compile(r"^\s*v?(\d+)(?:\.(\d+))?(?:\.(\d+))?(?:[-+.]?(.*))?\s*$")


@dataclass(frozen=True)
class UpdateInfo:
    current_version: str
    latest_version: str
    tag_name: str
    release_url: str
    release_notes: str
    published_at: str
    asset_name: str = ""
    asset_url: str = ""
    asset_size: int = 0
    sha256_url: str = ""
    archive_url: str = ""
    install_mode: str = "manual"
    is_update_available: bool = False


def parse_version(version_str: str) -> tuple[int, int, int, int, str]:
    """Parse a semantic version string into a comparable tuple.

    Stable releases sort higher than pre-release versions with the same
    major/minor/patch numbers (``is_stable = 1`` vs ``0``).
    """
    text = (version_str or "").strip()
    match = _SEMVER_RE.match(text)
    if not match:
        return (0, 0, 0, 0, text.lower())
    major = int(match.group(1) or 0)
    minor = int(match.group(2) or 0)
    patch = int(match.group(3) or 0)
    suffix = (match.group(4) or "").strip()
    # Build metadata (+...) does not make a release pre-release; only hyphen/alpha suffixes do
    if suffix.startswith("+"):
        suffix = ""
    is_stable = 1 if not suffix else 0
    return (major, minor, patch, is_stable, suffix.lower())


def is_newer_version(latest: str, current: str) -> bool:
    """Return True if *latest* represents a strictly newer version than *current*."""
    return parse_version(latest) > parse_version(current)


def detect_install_mode(
    platform_name: Optional[str] = None,
    env: Optional[dict[str, str]] = None,
    repo_root: Optional[Path] = None,
) -> str:
    """Determine how updates should be applied on the current machine.

    Returns one of:
    ``'appimage'``, ``'windows_msi'``, ``'windows_shell'``, ``'git'``, ``'linux_shell'``, ``'manual'``.
    """
    plat = platform_name or sys.platform
    environ = env if env is not None else os.environ
    if plat.startswith("linux") and (
        str(environ.get("AURORA_BOREALIS_APPIMAGE_MODE") or "").strip() == "1"
        or str(environ.get("APPIMAGE") or "").strip()
        or str(environ.get("APPDIR") or "").strip()
    ):
        return "appimage"
    if plat.startswith("linux") and getattr(sys, "frozen", False) and env is None:
        return "appimage"
    if plat.startswith("win") and getattr(sys, "frozen", False):
        return "windows_msi"
    root = repo_root or Path(__file__).resolve().parent.parent
    if (root / ".git").exists():
        return "git"
    if plat.startswith("linux"):
        return "linux_shell"
    if plat.startswith("win"):
        if (root / "installer" / "install-windows.ps1").is_file() or (
            root / "aurora-borealis.bat"
        ).is_file():
            return "windows_shell"
        return "windows_msi"
    return "manual"


def select_platform_asset(
    assets: list[dict],
    platform_name: Optional[str] = None,
    install_mode: Optional[str] = None,
) -> tuple[dict, str]:
    """Choose the best downloadable asset and the ``SHA256SUMS.txt`` URL.

    Returns ``(selected_asset_dict, sha256_url)``; ``selected_asset_dict`` is
    empty if no matching binary asset exists for this platform/install mode.
    """
    plat = platform_name or sys.platform
    mode = install_mode or detect_install_mode(platform_name=plat)
    sha256_url = ""
    valid_assets: list[dict] = []
    for asset in assets or []:
        if not isinstance(asset, dict):
            continue
        name = str(asset.get("name") or "")
        url = str(asset.get("browser_download_url") or "")
        if not name or not url:
            continue
        if name.lower() == "sha256sums.txt":
            sha256_url = url
        else:
            valid_assets.append(asset)

    if mode in ("git", "linux_shell", "windows_shell"):
        return ({}, sha256_url)

    preferred_exts: tuple[str, ...]
    if mode == "appimage" or plat.startswith("linux"):
        preferred_exts = (".appimage",)
    elif mode == "windows_msi" or plat.startswith("win"):
        preferred_exts = (".msi", ".exe")
    else:
        preferred_exts = ()

    for ext in preferred_exts:
        for asset in valid_assets:
            if str(asset.get("name") or "").lower().endswith(ext):
                return (asset, sha256_url)
    return ({}, sha256_url)


def parse_sha256sums(content: str) -> dict[str, str]:
    """Parse ``sha256sum`` output lines into ``{filename: lowercase_hex_digest}``."""
    checksums: dict[str, str] = {}
    for line in (content or "").splitlines():
        line = line.strip()
        if not line or line.startswith("#"):
            continue
        parts = line.split(None, 1)
        if len(parts) != 2:
            continue
        digest, raw_name = parts
        digest = digest.strip().lower()
        if len(digest) != 64 or not all(c in "0123456789abcdef" for c in digest):
            continue
        filename = raw_name.strip().lstrip("*").strip()
        if "/" in filename or "\\" in filename:
            filename = filename.replace("\\", "/").rsplit("/", 1)[-1]
        if filename:
            checksums[filename] = digest
    return checksums


def _fetch_json(url: str, timeout: float = DEFAULT_TIMEOUT_SEC) -> dict:
    req = urllib.request.Request(
        url,
        headers={
            "Accept": "application/vnd.github+json",
            "User-Agent": f"{__app_name__}/{__version__}",
        },
    )
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        data = resp.read().decode("utf-8", errors="replace")
    parsed = json.loads(data)
    if not isinstance(parsed, dict):
        raise ValueError("Unexpected response format from GitHub Releases API.")
    return parsed


def _fetch_text(url: str, timeout: float = DEFAULT_TIMEOUT_SEC) -> str:
    req = urllib.request.Request(
        url,
        headers={"User-Agent": f"{__app_name__}/{__version__}"},
    )
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return resp.read().decode("utf-8", errors="replace")


def check_for_update(
    current_version: str = __version__,
    repo: str = DEFAULT_GITHUB_REPO,
    timeout: float = DEFAULT_TIMEOUT_SEC,
    platform_name: Optional[str] = None,
    install_mode: Optional[str] = None,
    fetcher: Optional[Callable[[str, float], dict]] = None,
) -> UpdateInfo:
    """Query GitHub Releases ``/latest`` and return an :class:`UpdateInfo`."""
    url = RELEASES_LATEST_URL.format(repo=repo.strip("/"))
    payload = (fetcher or _fetch_json)(url, timeout)
    if payload.get("draft") or payload.get("prerelease"):
        tag_name = str(payload.get("tag_name") or current_version)
        return UpdateInfo(
            current_version=current_version,
            latest_version=current_version,
            tag_name=tag_name,
            release_url=str(payload.get("html_url") or ""),
            release_notes="",
            published_at=str(payload.get("published_at") or ""),
            install_mode=install_mode or detect_install_mode(platform_name=platform_name),
            is_update_available=False,
        )

    tag_name = str(payload.get("tag_name") or "").strip()
    latest_version = tag_name.lstrip("vV").strip() or current_version
    mode = install_mode or detect_install_mode(platform_name=platform_name)
    assets = payload.get("assets") or []
    asset, sha256_url = select_platform_asset(
        assets if isinstance(assets, list) else [],
        platform_name=platform_name,
        install_mode=mode,
    )
    return UpdateInfo(
        current_version=current_version,
        latest_version=latest_version,
        tag_name=tag_name or f"v{latest_version}",
        release_url=str(payload.get("html_url") or f"https://github.com/{repo}/releases/latest"),
        release_notes=str(payload.get("body") or "").strip(),
        published_at=str(payload.get("published_at") or ""),
        asset_name=str(asset.get("name") or ""),
        asset_url=str(asset.get("browser_download_url") or ""),
        asset_size=int(asset.get("size") or 0),
        sha256_url=sha256_url,
        archive_url=str(payload.get("zipball_url") or payload.get("tarball_url") or ""),
        install_mode=mode,
        is_update_available=is_newer_version(latest_version, current_version),
    )


def download_update_asset(
    info: UpdateInfo,
    dest_dir: Optional[Path] = None,
    progress_cb: Optional[Callable[[int, int], None]] = None,
    timeout: float = 60.0,
    text_fetcher: Optional[Callable[[str, float], str]] = None,
) -> Path:
    """Download the release asset (or archive fallback) and verify SHA-256 when available.

    Raises ``ValueError`` if *info* has no downloadable URL or if checksum
    verification fails (and deletes the corrupt temporary file).
    """
    download_url = info.asset_url or info.archive_url
    download_name = info.asset_name or f"Aurora-Borealis-{info.latest_version or 'update'}.zip"
    if not download_url:
        raise ValueError("No downloadable asset or archive URL available for this release.")

    target_dir = Path(dest_dir) if dest_dir else Path(tempfile.mkdtemp(prefix="aurora_update_"))
    target_dir.mkdir(parents=True, exist_ok=True)
    safe_name = Path(download_name).name
    dest_path = target_dir / safe_name

    expected_sha256 = ""
    if info.asset_url and info.sha256_url:
        sums_text = (text_fetcher or _fetch_text)(info.sha256_url, min(timeout, 15.0))
        checksums = parse_sha256sums(sums_text)
        expected_sha256 = checksums.get(safe_name, "")
        if checksums and not expected_sha256:
            raise ValueError(f"Checksum entry for '{safe_name}' missing in SHA256SUMS.txt.")

    hasher = hashlib.sha256()
    req = urllib.request.Request(
        download_url,
        headers={"User-Agent": f"{__app_name__}/{__version__}"},
    )
    tmp_path = target_dir / f".{safe_name}.part"
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            total = int(resp.headers.get("Content-Length") or (info.asset_size if info.asset_url else 0) or 0)
            downloaded = 0
            with open(tmp_path, "wb") as handle:
                while True:
                    chunk = resp.read(65536)
                    if not chunk:
                        break
                    handle.write(chunk)
                    hasher.update(chunk)
                    downloaded += len(chunk)
                    if progress_cb is not None:
                        progress_cb(downloaded, total)
        actual_sha256 = hasher.hexdigest().lower()
        if expected_sha256 and actual_sha256 != expected_sha256:
            raise ValueError(
                f"SHA-256 checksum mismatch for {safe_name}: "
                f"expected {expected_sha256}, got {actual_sha256}."
            )
        os.replace(tmp_path, dest_path)
    except Exception:
        tmp_path.unlink(missing_ok=True)
        dest_path.unlink(missing_ok=True)
        raise

    return dest_path


def _safe_extract_zip(zip_path: Path, dest_dir: Path) -> None:
    """Extract *zip_path* into *dest_dir* while blocking path-traversal entries."""
    dest_root = dest_dir.resolve()
    with zipfile.ZipFile(zip_path, "r") as zf:
        for member in zf.infolist():
            target = (dest_root / member.filename).resolve()
            if target != dest_root and dest_root not in target.parents:
                raise ValueError(f"Unsafe path in update archive: {member.filename}")
        zf.extractall(dest_root)


def _resolve_linux_install_dir(
    install_dir: Optional[Path] = None,
    repo_root: Optional[Path] = None,
    env: Optional[dict[str, str]] = None,
) -> Path:
    """Resolve the active Linux installation folder for shell-script updates."""
    if install_dir is not None:
        return Path(install_dir)
    root = repo_root or Path(__file__).resolve().parent.parent
    if (root / "installer" / "install-linux.sh").is_file() or (root / "aurora-borealis").is_file():
        return root
    environ = env if env is not None else os.environ
    data_home = Path(str(environ.get("XDG_DATA_HOME") or (Path.home() / ".local" / "share")))
    return data_home / "aurora-borealis" / "app"


def _resolve_windows_install_dir(
    install_dir: Optional[Path] = None,
    repo_root: Optional[Path] = None,
    env: Optional[dict[str, str]] = None,
) -> Path:
    """Resolve the active Windows installation folder for PowerShell updates."""
    if install_dir is not None:
        return Path(install_dir)
    root = repo_root or Path(__file__).resolve().parent.parent
    if (root / "installer" / "install-windows.ps1").is_file() or (
        root / "aurora-borealis.bat"
    ).is_file():
        return root
    environ = env if env is not None else os.environ
    local_app_data = str(
        environ.get("LOCALAPPDATA") or (Path.home() / "AppData" / "Local")
    )
    return Path(local_app_data) / "Aurora Borealis" / "app"


def _ps_single_quote(value: object) -> str:
    """Safely single-quote a value for inclusion in a PowerShell script."""
    return "'" + str(value).replace("'", "''") + "'"


def _write_windows_msi_installer_script(
    msi_path: Path,
    *,
    wait_pid: int,
    relaunch_exe: str = "",
    install_dir: str = "",
) -> Path:
    """Write a detached PowerShell script that waits for exit, installs the MSI, and relaunches."""
    clean_install_dir = str(install_dir or "").rstrip("\\/")
    script_path = msi_path.parent / "aurora_apply_update.ps1"
    ps_code = f"""$ErrorActionPreference = 'Stop'
$targetPid = {int(wait_pid)}
$msi = {_ps_single_quote(str(msi_path))}
$installDir = {_ps_single_quote(clean_install_dir)}
$relaunch = {_ps_single_quote(str(relaunch_exe or ""))}

try {{
    $proc = Get-Process -Id $targetPid -ErrorAction SilentlyContinue
    if ($proc) {{
        $null = $proc.WaitForExit(30000)
    }}
}} catch {{}}
Start-Sleep -Milliseconds 500

try {{
    $msiArgs = @('/i', ('"' + $msi + '"'), '/passive', '/norestart')
    if ($installDir) {{
        $msiArgs += ('INSTALLFOLDER="' + $installDir + '"')
    }}
    $p = Start-Process -FilePath 'msiexec.exe' -ArgumentList $msiArgs -Wait -PassThru
    if ($p.ExitCode -eq 0 -or $p.ExitCode -eq 3010) {{
        if ($relaunch -and (Test-Path -LiteralPath $relaunch)) {{
            Start-Process -FilePath $relaunch
        }} else {{
            $cand = Join-Path $env:ProgramFiles 'Aurora Borealis\\AuroraBorealis.exe'
            if (Test-Path -LiteralPath $cand) {{
                Start-Process -FilePath $cand
            }}
        }}
    }} elseif ($p.ExitCode -ne 1602) {{
        Start-Process -FilePath 'msiexec.exe' -ArgumentList @('/i', ('"' + $msi + '"'))
    }}
}} finally {{
    if ($MyInvocation.MyCommand.Path) {{
        Remove-Item -LiteralPath $MyInvocation.MyCommand.Path -Force -ErrorAction SilentlyContinue
    }}
}}
"""
    script_path.write_text(ps_code, encoding="utf-8-sig")
    return script_path


def _write_windows_exe_installer_script(
    exe_path: Path,
    *,
    wait_pid: int,
) -> Path:
    """Write a detached PowerShell script that waits for exit and runs an .exe installer."""
    script_path = exe_path.parent / "aurora_apply_update.ps1"
    ps_code = f"""$ErrorActionPreference = 'Stop'
$targetPid = {int(wait_pid)}
$exe = {_ps_single_quote(str(exe_path))}

try {{
    $proc = Get-Process -Id $targetPid -ErrorAction SilentlyContinue
    if ($proc) {{
        $null = $proc.WaitForExit(30000)
    }}
}} catch {{}}
Start-Sleep -Milliseconds 500

try {{
    $null = Start-Process -FilePath $exe -Wait
}} finally {{
    if ($MyInvocation.MyCommand.Path) {{
        Remove-Item -LiteralPath $MyInvocation.MyCommand.Path -Force -ErrorAction SilentlyContinue
    }}
}}
"""
    script_path.write_text(ps_code, encoding="utf-8-sig")
    return script_path


def _write_windows_shell_updater_script(
    script_path: Path,
    target_dir: Path,
    extract_dir: Path,
    *,
    wait_pid: int,
) -> Path:
    """Write a detached PowerShell script that updates via install-windows.ps1 and relaunches."""
    runner_path = extract_dir.parent / f"aurora_apply_update_{extract_dir.name}.ps1"
    ps_code = f"""$ErrorActionPreference = 'Stop'
$targetPid = {int(wait_pid)}
$installerScript = {_ps_single_quote(str(script_path))}
$targetDir = {_ps_single_quote(str(target_dir))}
$extractDir = {_ps_single_quote(str(extract_dir))}

try {{
    $proc = Get-Process -Id $targetPid -ErrorAction SilentlyContinue
    if ($proc) {{
        $null = $proc.WaitForExit(30000)
    }}
}} catch {{}}
Start-Sleep -Milliseconds 500

try {{
    & $installerScript -InstallDir $targetDir -SkipWinget
    $launcher = Join-Path $targetDir 'aurora-borealis.bat'
    if (Test-Path -LiteralPath $launcher) {{
        Start-Process -FilePath $launcher -WorkingDirectory $targetDir
    }}
}} finally {{
    if (Test-Path -LiteralPath $extractDir) {{
        Remove-Item -LiteralPath $extractDir -Recurse -Force -ErrorAction SilentlyContinue
    }}
    if ($MyInvocation.MyCommand.Path) {{
        Remove-Item -LiteralPath $MyInvocation.MyCommand.Path -Force -ErrorAction SilentlyContinue
    }}
}}
"""
    runner_path.write_text(ps_code, encoding="utf-8-sig")
    return runner_path


@dataclass(frozen=True)
class UpdateApplyResult:
    can_restart: bool
    message: str
    restart_command: tuple[str, ...] = ()
    restart_cwd: str = ""
    is_installer: bool = False
    launch_message: str = ""
    auto_launch: bool = False


def launch_restart_command(
    command: Sequence[str],
    cwd: Optional[str] = None,
) -> None:
    """Spawn a detached process for the updated application or installer."""
    cmd = [str(part) for part in command if str(part)]
    if not cmd:
        return
    kwargs: dict[str, object] = {}
    if os.name == "nt":
        kwargs["close_fds"] = True
        kwargs["creationflags"] = getattr(
            subprocess, "CREATE_NEW_PROCESS_GROUP", 0
        ) | getattr(subprocess, "CREATE_NO_WINDOW", 0)
    else:
        kwargs["start_new_session"] = True
    if cwd:
        kwargs["cwd"] = str(cwd)

    if is_frozen_linux() and cmd[0] != sys.executable:
        kwargs["env"] = clean_subprocess_env(strip_appimage=True)
    else:
        appdir = str(os.environ.get("APPDIR") or "").strip()
        if appdir and cmd[0] != sys.executable:
            kwargs["env"] = clean_subprocess_env(strip_appimage=True)

    subprocess.Popen(cmd, **kwargs)  # type: ignore[arg-type]


def get_git_restart_command(
    repo_root: Optional[Path] = None,
) -> tuple[tuple[str, ...], str]:
    """Return ``(command, cwd)`` to relaunch Aurora Borealis from a git checkout."""
    root = repo_root or Path(__file__).resolve().parent.parent
    if getattr(sys, "frozen", False):
        return ((sys.executable,), str(root))
    return ((sys.executable, "-m", "aurora_borealis.main"), str(root))


def stage_downloaded_update(
    downloaded_path: Path,
    install_mode: str,
    env: Optional[dict[str, str]] = None,
    downloads_dir: Optional[Path] = None,
    platform_name: Optional[str] = None,
    install_dir: Optional[Path] = None,
    wait_pid: Optional[int] = None,
) -> UpdateApplyResult:
    """Stage or install the downloaded update package without launching it yet."""
    path = Path(downloaded_path)
    environ = env if env is not None else os.environ
    plat = platform_name or sys.platform
    lname = path.name.lower()
    is_archive = lname.endswith((".zip", ".tar.gz"))
    pid = int(wait_pid) if wait_pid is not None else os.getpid()

    if install_mode == "appimage" and not is_archive:
        current_appimage = str(environ.get("APPIMAGE") or "").strip()
        path.chmod(0o755)
        if current_appimage:
            target = Path(current_appimage)
            try:
                staged = target.with_name(f".{target.name}.new")
                staged.write_bytes(path.read_bytes())
                staged.chmod(0o755)
                os.replace(staged, target)
                return UpdateApplyResult(
                    can_restart=True,
                    message=f"Updated AppImage at {target}.",
                    restart_command=(str(target),),
                    launch_message=f"Updated AppImage at {target}. Restarting…",
                )
            except OSError:
                pass

        sandbox = get_appimage_sandbox_dir(environ)
        if sandbox is not None:
            updates_dir = sandbox / "updates"
        elif downloads_dir is not None:
            updates_dir = Path(downloads_dir)
        else:
            updates_dir = path.parent
        updates_dir.mkdir(parents=True, exist_ok=True)
        sandbox_target = updates_dir / path.name
        if sandbox_target.resolve() != path.resolve():
            staged = updates_dir / f".{path.name}.new"
            staged.write_bytes(path.read_bytes())
            staged.chmod(0o755)
            os.replace(staged, sandbox_target)
        else:
            sandbox_target.chmod(0o755)
        return UpdateApplyResult(
            can_restart=True,
            message=f"Installed updated AppImage into sandbox at {sandbox_target}.",
            restart_command=(str(sandbox_target),),
            launch_message=(
                f"Installed updated AppImage into sandbox at {sandbox_target}. Restarting…"
            ),
        )

    if install_mode == "windows_msi" and not is_archive:
        if lname.endswith(".exe"):
            helper_ps1 = _write_windows_exe_installer_script(path, wait_pid=pid)
        else:
            is_frozen_win = bool(getattr(sys, "frozen", False))
            relaunch_exe = sys.executable if is_frozen_win else ""
            target_install_dir = (
                str(install_dir)
                if install_dir is not None
                else (str(Path(sys.executable).parent) if is_frozen_win else "")
            )
            helper_ps1 = _write_windows_msi_installer_script(
                path,
                wait_pid=pid,
                relaunch_exe=relaunch_exe,
                install_dir=target_install_dir,
            )
        return UpdateApplyResult(
            can_restart=True,
            message=f"Ready to install Windows update ({path.name}).",
            restart_command=(
                "powershell.exe",
                "-NoProfile",
                "-ExecutionPolicy",
                "Bypass",
                "-WindowStyle",
                "Hidden",
                "-File",
                str(helper_ps1),
            ),
            is_installer=True,
            auto_launch=True,
            launch_message=f"Installing {path.name} automatically. Closing Aurora Borealis…",
        )

    if install_mode == "windows_shell":
        extract_dir = Path(tempfile.mkdtemp(prefix="aurora_win_update_"))
        try:
            _safe_extract_zip(path, extract_dir)
            script_path = extract_dir / "installer" / "install-windows.ps1"
            if not script_path.is_file():
                script_path = next(extract_dir.glob("*/installer/install-windows.ps1"), Path())
            if not script_path or not script_path.is_file():
                raise RuntimeError("installer/install-windows.ps1 not found in release archive.")
            target_dir = _resolve_windows_install_dir(install_dir=install_dir, env=environ)
            helper_ps1 = _write_windows_shell_updater_script(
                script_path,
                target_dir,
                extract_dir,
                wait_pid=pid,
            )
        except Exception:
            shutil.rmtree(extract_dir, ignore_errors=True)
            raise
        return UpdateApplyResult(
            can_restart=True,
            message=f"Ready to install update into {target_dir} via install-windows.ps1.",
            restart_command=(
                "powershell.exe",
                "-NoProfile",
                "-ExecutionPolicy",
                "Bypass",
                "-WindowStyle",
                "Hidden",
                "-File",
                str(helper_ps1),
            ),
            is_installer=True,
            auto_launch=True,
            launch_message="Installing update via install-windows.ps1. Closing Aurora Borealis…",
        )

    if install_mode == "linux_shell":
        extract_dir = Path(tempfile.mkdtemp(prefix="aurora_shell_update_"))
        try:
            _safe_extract_zip(path, extract_dir)
            script_path = extract_dir / "installer" / "install-linux.sh"
            if not script_path.is_file():
                script_path = next(extract_dir.glob("*/installer/install-linux.sh"), Path())
            if not script_path or not script_path.is_file():
                raise RuntimeError("installer/install-linux.sh not found in release archive.")

            target_dir = _resolve_linux_install_dir(install_dir=install_dir, env=environ)
            proc = subprocess.run(
                [
                    "bash",
                    str(script_path),
                    "--prefix",
                    str(target_dir),
                    "--no-system-deps",
                    "--yes",
                ],
                capture_output=True,
                text=True,
                check=False,
            )
            if proc.returncode != 0:
                detail = (proc.stderr or proc.stdout or f"exit code {proc.returncode}").strip()
                raise RuntimeError(f"install-linux.sh failed: {detail[-400:]}")
        finally:
            shutil.rmtree(extract_dir, ignore_errors=True)

        launcher = target_dir / "aurora-borealis"
        if launcher.exists():
            return UpdateApplyResult(
                can_restart=True,
                message=f"Updated Aurora Borealis at {target_dir} via install-linux.sh.",
                restart_command=(str(launcher),),
                launch_message=f"Updated Aurora Borealis at {target_dir} via install-linux.sh. Restarting…",
            )
        return UpdateApplyResult(
            can_restart=False,
            message=(
                f"Updated Aurora Borealis at {target_dir} via install-linux.sh. "
                "Please restart the application."
            ),
        )

    dl_dir = Path(downloads_dir) if downloads_dir is not None else (Path.home() / "Downloads")
    try:
        dl_dir.mkdir(parents=True, exist_ok=True)
    except OSError:
        dl_dir = path.parent
    final_path = dl_dir / path.name
    if final_path.resolve() != path.resolve():
        staged = dl_dir / f".{path.name}.new"
        staged.write_bytes(path.read_bytes())
        os.replace(staged, final_path)

    if lname.endswith(".appimage") and plat.startswith("linux"):
        final_path.chmod(0o755)
        return UpdateApplyResult(
            can_restart=True,
            message=f"Saved {final_path.name} to {final_path.parent}.",
            restart_command=(str(final_path),),
            launch_message=f"Saved {final_path.name} to {final_path.parent} and launched it.",
        )
    if lname.endswith(".msi") and plat.startswith("win"):
        helper_ps1 = _write_windows_msi_installer_script(final_path, wait_pid=pid)
        return UpdateApplyResult(
            can_restart=True,
            message=f"Saved Windows installer ({final_path.name}) to {final_path.parent}.",
            restart_command=(
                "powershell.exe",
                "-NoProfile",
                "-ExecutionPolicy",
                "Bypass",
                "-WindowStyle",
                "Hidden",
                "-File",
                str(helper_ps1),
            ),
            is_installer=True,
            auto_launch=True,
            launch_message=f"Installing {final_path.name} automatically. Closing Aurora Borealis…",
        )
    if lname.endswith(".exe") and plat.startswith("win"):
        helper_ps1 = _write_windows_exe_installer_script(final_path, wait_pid=pid)
        return UpdateApplyResult(
            can_restart=True,
            message=f"Saved installer ({final_path.name}) to {final_path.parent}.",
            restart_command=(
                "powershell.exe",
                "-NoProfile",
                "-ExecutionPolicy",
                "Bypass",
                "-WindowStyle",
                "Hidden",
                "-File",
                str(helper_ps1),
            ),
            is_installer=True,
            auto_launch=True,
            launch_message=f"Installing {final_path.name} automatically. Closing Aurora Borealis…",
        )

    return UpdateApplyResult(
        can_restart=False,
        message=f"Downloaded update to {final_path}",
    )


def apply_downloaded_update(
    downloaded_path: Path,
    install_mode: str,
    env: Optional[dict[str, str]] = None,
    downloads_dir: Optional[Path] = None,
    platform_name: Optional[str] = None,
    install_dir: Optional[Path] = None,
    launch: bool = True,
) -> tuple[bool, str]:
    """Apply, launch, or save the downloaded update package.

    Returns ``(should_quit_app, status_message)``.
    """
    result = stage_downloaded_update(
        downloaded_path,
        install_mode=install_mode,
        env=env,
        downloads_dir=downloads_dir,
        platform_name=platform_name,
        install_dir=install_dir,
    )
    if launch and result.can_restart and result.restart_command:
        launch_restart_command(result.restart_command, cwd=result.restart_cwd or None)
        return (True, result.launch_message or result.message)
    return (False, result.message)


def apply_git_pull_update(repo_root: Optional[Path] = None) -> tuple[bool, str]:
    """Fast-forward a clean git working tree via ``git pull --ff-only``."""
    root = repo_root or Path(__file__).resolve().parent.parent
    if not (root / ".git").exists():
        return (False, "Not a git repository.")

    status = subprocess.run(
        ["git", "-C", str(root), "status", "--porcelain"],
        capture_output=True,
        text=True,
        check=False,
    )
    if status.returncode != 0:
        return (False, (status.stderr or status.stdout or "git status failed").strip())
    if status.stdout.strip():
        return (
            False,
            "Local git working tree has uncommitted changes; please pull manually.",
        )

    pull = subprocess.run(
        ["git", "-C", str(root), "pull", "--ff-only"],
        capture_output=True,
        text=True,
        check=False,
    )
    if pull.returncode != 0:
        return (False, (pull.stderr or pull.stdout or "git pull failed").strip())
    output = (pull.stdout or "").strip() or "Updated via git pull --ff-only."
    return (True, f"{output}\nPlease restart Aurora Borealis to load the updated version.")
