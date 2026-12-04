"""Cross-platform OS helpers for Linux and Windows compatibility."""

from __future__ import annotations

import glob
import os
import shutil
import subprocess
import sys
from pathlib import Path
from typing import Any, Mapping, Optional


def is_windows() -> bool:
    """Return True when running on Windows."""
    return sys.platform == "win32"


def is_frozen_linux(env: Optional[Mapping[str, str]] = None) -> bool:
    """Return True when running from a frozen Linux bundle / AppImage."""
    if is_windows():
        return False
    environ = os.environ if env is None else env
    return bool(
        getattr(sys, "frozen", False)
        or str(environ.get("APPDIR") or "").strip()
        or str(environ.get("AURORA_BOREALIS_APPIMAGE_MODE") or "").strip() == "1"
        or "LD_LIBRARY_PATH_ORIG" in environ
    )


def clean_subprocess_env(
    env: Optional[Mapping[str, str]] = None,
    *,
    strip_appimage: bool = False,
) -> dict[str, str]:
    """Return an environment dict free of PyInstaller ``LD_LIBRARY_PATH`` leakage.

    When *strip_appimage* is True (e.g. launching an updated AppImage, web
    browser, or file manager), also removes stale AppImage mount variables and
    restores the user's original XDG directories saved by ``AppRun``.
    """
    cleaned = dict(os.environ if env is None else env)
    if is_windows():
        return cleaned

    meipass = str(getattr(sys, "_MEIPASS", "") or "").strip()
    appdir = str(cleaned.get("APPDIR") or "").strip()

    if "LD_LIBRARY_PATH_ORIG" in cleaned:
        orig_ld = cleaned.pop("LD_LIBRARY_PATH_ORIG", "")
        if orig_ld:
            cleaned["LD_LIBRARY_PATH"] = orig_ld
        else:
            cleaned.pop("LD_LIBRARY_PATH", None)
    elif "LD_LIBRARY_PATH" in cleaned and (meipass or appdir):
        prefixes = tuple(p for p in (meipass, appdir) if p)
        parts = [
            p
            for p in cleaned["LD_LIBRARY_PATH"].split(os.pathsep)
            if p and not any(p == pref or p.startswith(pref + os.sep) for pref in prefixes)
        ]
        if parts:
            cleaned["LD_LIBRARY_PATH"] = os.pathsep.join(parts)
        else:
            cleaned.pop("LD_LIBRARY_PATH", None)

    if strip_appimage:
        if appdir:
            if "PATH" in cleaned:
                path_parts = [
                    p
                    for p in cleaned["PATH"].split(os.pathsep)
                    if p and not (p == appdir or p.startswith(appdir + os.sep))
                ]
                if path_parts:
                    cleaned["PATH"] = os.pathsep.join(path_parts)
                else:
                    cleaned.pop("PATH", None)
            for var in (
                "SSL_CERT_FILE",
                "REQUESTS_CA_BUNDLE",
                "QT_PLUGIN_PATH",
                "QT_QPA_PLATFORM_PLUGIN_PATH",
                "QML2_IMPORT_PATH",
            ):
                val = cleaned.get(var, "")
                if val and (val == appdir or val.startswith(appdir + os.sep)):
                    cleaned.pop(var, None)

        for var in ("APPDIR", "APPIMAGE", "ARGV0", "OWD", "AURORA_BOREALIS_APPIMAGE_MODE"):
            cleaned.pop(var, None)

        if cleaned.pop("AURORA_ORIG_XDG_SAVED", None):
            for xdg_key, orig_key in (
                ("XDG_DATA_HOME", "AURORA_ORIG_XDG_DATA_HOME"),
                ("XDG_CONFIG_HOME", "AURORA_ORIG_XDG_CONFIG_HOME"),
                ("XDG_CACHE_HOME", "AURORA_ORIG_XDG_CACHE_HOME"),
            ):
                orig_val = cleaned.pop(orig_key, "")
                if orig_val:
                    cleaned[xdg_key] = orig_val
                else:
                    cleaned.pop(xdg_key, None)

    return cleaned


def subprocess_no_window_kwargs() -> dict[str, Any]:
    """Return subprocess keyword arguments suppressing console popups on Windows
    and sanitizing ``LD_LIBRARY_PATH`` inside Linux AppImage/PyInstaller bundles."""
    if is_windows() and hasattr(subprocess, "CREATE_NO_WINDOW"):
        return {"creationflags": subprocess.CREATE_NO_WINDOW}
    if is_frozen_linux():
        return {"env": clean_subprocess_env()}
    return {}


def open_external_target(target: str) -> bool:
    """Open a URL or local folder/file using a clean host environment on Linux AppImage."""
    if is_frozen_linux():
        xdg_open = shutil.which("xdg-open")
        if xdg_open:
            try:
                subprocess.Popen(
                    [xdg_open, str(target)],
                    env=clean_subprocess_env(strip_appimage=True),
                    start_new_session=True,
                    stdout=subprocess.DEVNULL,
                    stderr=subprocess.DEVNULL,
                )
                return True
            except OSError:
                pass
    return False


def find_executable(name: str) -> Optional[str]:
    """Locate an external CLI executable across PATH, AppImage/PyInstaller bundles, and Windows install dirs."""
    found = shutil.which(name)
    if found:
        return found

    if not is_windows():
        bundled_candidates: list[Path] = []
        appdir = os.environ.get("APPDIR", "").strip()
        if appdir:
            bundled_candidates.append(Path(appdir) / "usr" / "bin" / name)
        meipass = getattr(sys, "_MEIPASS", None)
        if meipass:
            mp_path = Path(meipass)
            bundled_candidates.extend(
                [
                    mp_path / "bin" / name,
                    mp_path.parent / "bin" / name,
                ]
            )
        for cand in bundled_candidates:
            if cand.is_file() and os.access(cand, os.X_OK):
                return str(cand)
        return None

    project_root = Path(__file__).resolve().parent.parent
    exe_name = name if name.lower().endswith(".exe") else f"{name}.exe"
    candidates: list[Path] = [project_root / "bin" / exe_name]

    pf = os.environ.get("ProgramFiles", r"C:\Program Files")
    pf86 = os.environ.get("ProgramFiles(x86)", r"C:\Program Files (x86)")
    local_app = os.environ.get("LOCALAPPDATA", "")

    low = name.lower().removesuffix(".exe")
    if low == "qpdf":
        patterns = [
            f"{pf}\\qpdf*\\bin\\qpdf.exe",
            f"{pf86}\\qpdf*\\bin\\qpdf.exe",
        ]
        if local_app:
            patterns.append(f"{local_app}\\Programs\\qpdf*\\bin\\qpdf.exe")
        for pat in patterns:
            for match in sorted(glob.glob(pat), reverse=True):
                candidates.append(Path(match))
    elif low == "7z":
        candidates.extend(
            [
                Path(pf) / "7-Zip" / "7z.exe",
                Path(pf86) / "7-Zip" / "7z.exe",
            ]
        )

    for cand in candidates:
        if cand.is_file():
            return str(cand)
    return None


def _get_windows_known_folder(
    data1: int, data2: int, data3: int, data4: tuple[int, ...]
) -> Optional[Path]:
    """Query a Windows Known Folder GUID via SHGetKnownFolderPath."""
    if not is_windows():
        return None
    try:
        import ctypes
        from ctypes import wintypes

        class _GUID(ctypes.Structure):
            _fields_ = [
                ("Data1", wintypes.DWORD),
                ("Data2", wintypes.WORD),
                ("Data3", wintypes.WORD),
                ("Data4", ctypes.c_ubyte * 8),
            ]

        folder_guid = _GUID(data1, data2, data3, (ctypes.c_ubyte * 8)(*data4))
        ptr = ctypes.c_wchar_p()
        shell32 = ctypes.windll.shell32  # type: ignore[attr-defined]
        ole32 = ctypes.windll.ole32  # type: ignore[attr-defined]
        hr = shell32.SHGetKnownFolderPath(ctypes.byref(folder_guid), 0, None, ctypes.byref(ptr))
        try:
            if hr == 0 and ptr.value:
                cand = Path(ptr.value)
                if cand.is_dir():
                    return cand
        finally:
            if ptr:
                ole32.CoTaskMemFree(ptr)
    except Exception:
        return None
    return None


def get_windows_documents_dir() -> Optional[Path]:
    """Query Windows Known Folder FOLDERID_Documents via SHGetKnownFolderPath."""
    # {FDD39AD0-238F-46AF-ADB4-6C85480369C7}
    return _get_windows_known_folder(
        0xFDD39AD0, 0x238F, 0x46AF, (0xAD, 0xB4, 0x6C, 0x85, 0x48, 0x03, 0x69, 0xC7)
    )


def get_windows_downloads_dir() -> Optional[Path]:
    """Query Windows Known Folder FOLDERID_Downloads via SHGetKnownFolderPath."""
    # {374DE290-123F-4565-9164-39C4925E467B}
    return _get_windows_known_folder(
        0x374DE290, 0x123F, 0x4565, (0x91, 0x64, 0x39, 0xC4, 0x92, 0x5E, 0x46, 0x7B)
    )


def configure_windows_app_id(app_id: str = "AuroraBorealis.CharacterBuilder") -> None:
    """Set explicit AppUserModelID so Windows taskbar pins and groups the app icon properly."""
    if not is_windows():
        return
    try:
        import ctypes

        ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID(app_id)  # type: ignore[attr-defined]
    except Exception:
        pass


def apply_windows_taskbar_icon(hwnd: int, ico_path: Path) -> tuple[int, int]:
    """Explicitly bind native Windows HICONs and WS_EX_APPWINDOW to a frameless top-level window."""
    if not is_windows() or not hwnd:
        return (0, 0)
    ico_path = Path(ico_path)
    if not ico_path.is_file():
        return (0, 0)
    try:
        import ctypes
        from ctypes import wintypes

        user32 = ctypes.windll.user32  # type: ignore[attr-defined]

        gwl_exstyle = -20
        ws_ex_appwindow = 0x00040000
        ws_ex_toolwindow = 0x00000080

        get_long = getattr(user32, "GetWindowLongPtrW", None) or user32.GetWindowLongW
        set_long = getattr(user32, "SetWindowLongPtrW", None) or user32.SetWindowLongW
        ex_style = int(get_long(wintypes.HWND(hwnd), gwl_exstyle))
        new_ex_style = (ex_style | ws_ex_appwindow) & ~ws_ex_toolwindow
        if new_ex_style != ex_style:
            set_long(wintypes.HWND(hwnd), gwl_exstyle, new_ex_style)

        cx_sm = int(user32.GetSystemMetrics(49)) or 16
        cy_sm = int(user32.GetSystemMetrics(50)) or 16
        cx_lg = int(user32.GetSystemMetrics(11)) or 32
        cy_lg = int(user32.GetSystemMetrics(12)) or 32

        image_icon = 1
        lr_loadfromfile = 0x0010
        lr_defaultsize = 0x0040
        ico_str = str(ico_path)

        h_small = int(user32.LoadImageW(None, ico_str, image_icon, cx_sm, cy_sm, lr_loadfromfile) or 0)
        if not h_small:
            h_small = int(
                user32.LoadImageW(None, ico_str, image_icon, cx_sm, cy_sm, lr_loadfromfile | lr_defaultsize) or 0
            )
        h_big = int(user32.LoadImageW(None, ico_str, image_icon, cx_lg, cy_lg, lr_loadfromfile) or 0)
        if not h_big:
            h_big = int(
                user32.LoadImageW(None, ico_str, image_icon, cx_lg, cy_lg, lr_loadfromfile | lr_defaultsize) or 0
            )

        wm_seticon = 0x0080
        icon_small = 0
        icon_big = 1
        if h_small:
            user32.SendMessageW(wintypes.HWND(hwnd), wm_seticon, icon_small, wintypes.HANDLE(h_small))
        if h_big:
            user32.SendMessageW(wintypes.HWND(hwnd), wm_seticon, icon_big, wintypes.HANDLE(h_big))

        set_cls_long = getattr(user32, "SetClassLongPtrW", None) or user32.SetClassLongW
        if h_big:
            set_cls_long(wintypes.HWND(hwnd), -14, h_big)  # GCLP_HICON
        if h_small:
            set_cls_long(wintypes.HWND(hwnd), -34, h_small)  # GCLP_HICONSM

        return (h_small, h_big)
    except Exception:
        return (0, 0)


def destroy_windows_icons(handles: tuple[int, int]) -> None:
    """Safely destroy native Windows HICON handles returned by apply_windows_taskbar_icon."""
    if not is_windows() or not handles:
        return
    try:
        import ctypes
        from ctypes import wintypes

        user32 = ctypes.windll.user32  # type: ignore[attr-defined]
        for h in handles:
            if h:
                user32.DestroyIcon(wintypes.HICON(h))
    except Exception:
        pass
