"""OS-standard data, config, Documents, and Downloads folder resolution."""

from __future__ import annotations

import os
import re
import subprocess
import sys
import tempfile
from pathlib import Path
from typing import Callable, Mapping, Optional

from .platform_utils import (
    clean_subprocess_env,
    get_windows_documents_dir,
    get_windows_downloads_dir,
    is_frozen_linux,
    is_windows,
)


def is_appimage(env: Optional[Mapping[str, str]] = None) -> bool:
    """Return True when running inside a Linux AppImage runtime."""
    if is_windows():
        return False
    environ = env if env is not None else os.environ
    return bool(
        str(environ.get("AURORA_BOREALIS_APPIMAGE_MODE") or "").strip() == "1"
        or str(environ.get("APPIMAGE") or "").strip()
        or str(environ.get("APPDIR") or "").strip()
    )


def _is_dir_writable(path: Path) -> bool:
    """Return True if *path* can be created and written to."""
    try:
        path.mkdir(parents=True, exist_ok=True)
        probe = path / f".aurora_write_probe.{os.getpid()}"
        probe.write_bytes(b"ok")
        probe.unlink(missing_ok=True)
        return True
    except OSError:
        return False


def get_appimage_sandbox_dir(env: Optional[Mapping[str, str]] = None) -> Optional[Path]:
    """Return the writable sandbox directory used by the Linux AppImage runtime."""
    environ = env if env is not None else os.environ
    override = str(environ.get("AURORA_BOREALIS_SANDBOX_DIR") or "").strip()
    if override:
        return Path(override)
    if not is_appimage(environ):
        return None

    appimage_raw = str(environ.get("APPIMAGE") or "").strip()
    if appimage_raw:
        portable_home = Path(f"{appimage_raw}.home")
        if portable_home.is_dir() and _is_dir_writable(portable_home):
            return portable_home

    candidates: list[Path] = []
    xdg_data_raw = str(environ.get("XDG_DATA_HOME") or "").strip()
    xdg_data = Path(xdg_data_raw) if xdg_data_raw else (Path.home() / ".local" / "share")
    candidates.append(xdg_data / "aurora-borealis" / "appimage-sandbox")

    if appimage_raw:
        appimage_path = Path(appimage_raw)
        candidates.append(appimage_path.parent / f".{appimage_path.stem}-sandbox")

    runtime_raw = str(environ.get("XDG_RUNTIME_DIR") or "").strip()
    runtime_base = Path(runtime_raw) if runtime_raw else Path(tempfile.gettempdir())
    uid = os.getuid() if hasattr(os, "getuid") else "user"
    fallback = runtime_base / f"aurora-borealis-sandbox-{uid}"
    candidates.append(fallback)

    for cand in candidates:
        if _is_dir_writable(cand):
            return cand
    return fallback


def ensure_appimage_sandbox_dirs(env: Optional[Mapping[str, str]] = None) -> Optional[Path]:
    """Create the internal AppImage sandbox directory hierarchy if in AppImage mode."""
    sandbox = get_appimage_sandbox_dir(env)
    if sandbox is None:
        return None
    for sub in (
        "data/elements",
        "data/custom",
        "data/templates",
        "config",
        "cache",
        "characters",
        "tmp",
        "updates",
    ):
        try:
            (sandbox / sub).mkdir(parents=True, exist_ok=True)
        except OSError:
            pass
    return sandbox


def get_assets_dir() -> Path:
    """Return the bundled assets directory, supporting both source checkouts and PyInstaller bundles."""
    meipass = getattr(sys, "_MEIPASS", None)
    if meipass:
        mp_root = Path(meipass)
        for cand in (mp_root / "aurora_borealis" / "assets", mp_root / "assets"):
            if cand.is_dir():
                return cand
    return Path(__file__).resolve().parent / "assets"


def get_cache_dir() -> Path:
    """Return the user-writable cache directory for derived index/thumbnail caches."""
    override = os.environ.get("AURORA_BOREALIS_CACHE_DIR")
    if override:
        return Path(override)
    sandbox = get_appimage_sandbox_dir()
    if sandbox is not None:
        return sandbox / "cache"
    if is_windows():
        return get_app_data_dir() / "cache"
    xdg_cache = Path(os.environ.get("XDG_CACHE_HOME", Path.home() / ".cache"))
    return xdg_cache / "aurora-borealis"


def _detect_os_known_dir(
    win_getter: Callable[[], Optional[Path]],
    xdg_name: str,
    xdg_env_key: str,
    qt_loc_name: str,
    fallback_names: tuple[str, ...],
) -> Path:
    """Detect an OS standard user directory (Documents / Downloads) without fabricating it."""
    home = Path.home()

    def _valid(cand: Optional[Path]) -> Optional[Path]:
        if cand is not None and cand.is_dir() and cand.resolve() != home.resolve():
            return cand
        return None

    if is_windows():
        hit = _valid(win_getter())
        if hit is not None:
            return hit

        try:
            from PySide6.QtCore import QStandardPaths

            loc_enum = getattr(QStandardPaths.StandardLocation, qt_loc_name)
            loc = QStandardPaths.writableLocation(loc_enum)
            if loc:
                hit = _valid(Path(loc))
                if hit is not None:
                    return hit
        except Exception:
            pass

        for folder_name in fallback_names:
            cand = home / folder_name
            if cand.is_dir():
                return cand
        return home

    # 1. xdg-user-dir <TYPE>
    try:
        xdg_run_kwargs: dict = {
            "capture_output": True,
            "text": True,
            "timeout": 2,
            "check": False,
        }
        if is_frozen_linux():
            xdg_run_kwargs["env"] = clean_subprocess_env(strip_appimage=True)
        proc = subprocess.run(
            ["xdg-user-dir", xdg_name],
            **xdg_run_kwargs,
        )
        if proc.returncode == 0 and proc.stdout.strip():
            hit = _valid(Path(proc.stdout.strip()))
            if hit is not None:
                return hit
    except Exception:
        pass

    # 2. ~/.config/user-dirs.dirs (prefer original user XDG_CONFIG_HOME when inside AppImage sandbox)
    if os.environ.get("AURORA_ORIG_XDG_SAVED") == "1":
        orig_cfg = os.environ.get("AURORA_ORIG_XDG_CONFIG_HOME", "").strip()
        cfg_base = Path(orig_cfg) if orig_cfg else (home / ".config")
    else:
        cfg_base = Path(os.environ.get("XDG_CONFIG_HOME", home / ".config"))
    user_dirs = cfg_base / "user-dirs.dirs"
    if user_dirs.is_file():
        try:
            text = user_dirs.read_text(encoding="utf-8", errors="ignore")
            m = re.search(rf'^{xdg_env_key}="([^"]+)"', text, re.MULTILINE)
            if m:
                raw = m.group(1).replace("$HOME", str(home))
                hit = _valid(Path(os.path.expandvars(raw)).expanduser())
                if hit is not None:
                    return hit
        except Exception:
            pass

    # 3. Qt QStandardPaths
    try:
        from PySide6.QtCore import QStandardPaths

        loc_enum = getattr(QStandardPaths.StandardLocation, qt_loc_name)
        loc = QStandardPaths.writableLocation(loc_enum)
        if loc:
            hit = _valid(Path(loc))
            if hit is not None:
                return hit
    except Exception:
        pass

    # 4. Existing localized directories
    for folder_name in fallback_names:
        cand = home / folder_name
        if cand.is_dir():
            return cand

    # 5. Fallback to home directory
    return home


def get_os_documents_dir() -> Path:
    """Detect the OS standard Documents folder without creating ~/Documents blindly."""
    return _detect_os_known_dir(
        get_windows_documents_dir,
        xdg_name="DOCUMENTS",
        xdg_env_key="XDG_DOCUMENTS_DIR",
        qt_loc_name="DocumentsLocation",
        fallback_names=("Documents", "Dokumente"),
    )


def get_os_downloads_dir() -> Path:
    """Detect the OS standard Downloads folder without creating ~/Downloads blindly."""
    detected = _detect_os_known_dir(
        get_windows_downloads_dir,
        xdg_name="DOWNLOAD",
        xdg_env_key="XDG_DOWNLOAD_DIR",
        qt_loc_name="DownloadLocation",
        fallback_names=("Downloads",),
    )
    if is_appimage():
        sandbox = get_appimage_sandbox_dir()
        if sandbox is not None and (
            not detected.is_dir()
            or not _is_dir_writable(detected)
            or not os.access(detected, os.W_OK)
        ):
            exports_dir = sandbox / "exports"
            try:
                exports_dir.mkdir(parents=True, exist_ok=True)
            except OSError:
                pass
            return exports_dir
    return detected


def get_default_characters_dir() -> Path:
    override = os.environ.get("AURORA_BOREALIS_CHARACTERS_DIR")
    if override:
        return Path(override)
    sandbox = get_appimage_sandbox_dir()
    if sandbox is not None:
        return sandbox / "characters"
    return get_os_documents_dir() / "Aurora Borealis" / "Characters"


def get_app_data_dir() -> Path:
    override = os.environ.get("AURORA_BOREALIS_DATA_DIR")
    if override:
        return Path(override)
    sandbox = get_appimage_sandbox_dir()
    if sandbox is not None:
        return sandbox / "data"
    if is_windows():
        local_app = Path(os.environ.get("LOCALAPPDATA") or (Path.home() / "AppData" / "Local"))
        return local_app / "Aurora Borealis"
    xdg_data = Path(os.environ.get("XDG_DATA_HOME", Path.home() / ".local" / "share"))
    return xdg_data / "aurora-borealis"


def get_elements_dir() -> Path:
    return get_app_data_dir() / "elements"


def get_custom_dir() -> Path:
    return get_app_data_dir() / "custom"


def get_templates_dir() -> Path:
    return get_app_data_dir() / "templates"


def get_config_path() -> Path:
    override = os.environ.get("AURORA_BOREALIS_CONFIG_PATH")
    if override:
        return Path(override)
    sandbox = get_appimage_sandbox_dir()
    if sandbox is not None:
        return sandbox / "config" / "config.json"
    if is_windows():
        roaming_app = Path(os.environ.get("APPDATA") or (Path.home() / "AppData" / "Roaming"))
        return roaming_app / "Aurora Borealis" / "config.json"
    xdg_cfg = Path(os.environ.get("XDG_CONFIG_HOME", Path.home() / ".config"))
    return xdg_cfg / "aurora-borealis" / "config.json"
