"""GUI entrypoint for Aurora Borealis."""

from __future__ import annotations

import shutil
import sys
from dataclasses import asdict
from pathlib import Path
from typing import Optional

from PySide6.QtWidgets import QApplication

from .config import load_config, save_config
from .extractor import extract_msi_assets
from .fivetools_importer import import_5etools_from_github
from .github_importer import install_official_aurora_content
from .loader import ContentRepository
from .paths import (
    ensure_appimage_sandbox_dirs,
    get_assets_dir,
    get_config_path,
    get_custom_dir,
    get_elements_dir,
    get_templates_dir,
)
from .platform_utils import configure_windows_app_id
from .ui.icons import build_app_icon, install_aurora_proxy_style
from .ui.main_window import MainWindow
from .ui.ui_helpers import install_global_wheel_filter

PROJECT_ROOT = Path(__file__).resolve().parent.parent
DEFAULT_MSI_PATH = PROJECT_ROOT / "Aurora Setup.msi"
BUNDLED_TEMPLATES_DIR = get_assets_dir() / "templates"


def ensure_bundled_templates(templates_dir: Path) -> int:
    """Copy bundled PDF templates into user templates_dir if not already present."""
    templates_dir = Path(templates_dir)
    bundled_dir = get_assets_dir() / "templates"
    if not bundled_dir.is_dir():
        return 0
    try:
        templates_dir.mkdir(parents=True, exist_ok=True)
    except OSError:
        return 0
    copied = 0
    for src in sorted(bundled_dir.glob("*.pdf")):
        dst = templates_dir / src.name
        if not dst.is_file():
            try:
                shutil.copy2(src, dst)
                copied += 1
            except OSError:
                continue
    return copied


def ensure_elements_extracted(
    elements_dir: Path,
    templates_dir: Path,
    msi_path: Path,
) -> int:
    ensure_bundled_templates(templates_dir)
    if elements_dir.is_dir() and (templates_dir / "dnd5e_sheet.pdf").is_file():
        if any(elements_dir.glob("*.xml")):
            return 1
    if msi_path.is_file():
        xml_count, _pdf_count = extract_msi_assets(msi_path, elements_dir, templates_dir)
        return xml_count
    return sum(1 for _ in elements_dir.glob("*.xml")) if elements_dir.is_dir() else 0


def sync_official_content_packs() -> int:
    """Download official Aurora Legacy GitHub indexes into custom_dir and update config."""
    custom_dir = get_custom_dir()
    config_path = get_config_path()
    cfg = load_config(config_path)
    records = install_official_aurora_content(custom_dir, progress_cb=print)
    by_slug = {r.get("slug", ""): r for r in cfg.installed_indexes}
    for rec in records:
        by_slug[rec.slug] = asdict(rec)
    cfg.installed_indexes = list(by_slug.values())
    cfg.auto_imported_official = True
    save_config(cfg, config_path)
    print(f"Synced {len(records)} official Aurora Legacy indexes into {custom_dir}")
    return len(records)


def sync_5etools_content_pack() -> int:
    """Download and convert 5e.tools JSON data from GitHub into custom_dir and update config."""
    custom_dir = get_custom_dir()
    config_path = get_config_path()
    cfg = load_config(config_path)
    rec = import_5etools_from_github(custom_dir, progress_cb=print)
    by_slug = {r.get("slug", ""): r for r in cfg.installed_indexes}
    by_slug[rec.slug] = asdict(rec)
    cfg.installed_indexes = list(by_slug.values())
    save_config(cfg, config_path)
    print(f"Imported 5e.tools data ({rec.file_count} XML files) into {custom_dir}")
    return rec.file_count


def _resolve_open_target(argv: Optional[list[str]] = None) -> Optional[Path]:
    """Extract an optional file path passed by OS file associations."""
    raw_args = list(sys.argv[1:] if argv is None else argv)
    for token in raw_args:
        cand = str(token or "").strip()
        if not cand or cand == "--open" or cand.startswith("-"):
            continue
        return Path(cand)
    return None


def main(argv: Optional[list[str]] = None) -> int:
    configure_windows_app_id()
    ensure_appimage_sandbox_dirs()
    open_target = _resolve_open_target(argv)

    elements_dir = get_elements_dir()
    custom_dir = get_custom_dir()
    templates_dir = get_templates_dir()
    config_path = get_config_path()
    cfg = load_config(config_path)

    ensure_elements_extracted(elements_dir, templates_dir, DEFAULT_MSI_PATH)

    repo = ContentRepository()
    load_dirs: list[Path] = [elements_dir]
    if custom_dir.is_dir():
        load_dirs.append(custom_dir)
    for cdir in cfg.custom_dirs:
        load_dirs.append(Path(cdir))
    repo.load_directories(load_dirs)

    app = QApplication.instance() or QApplication(sys.argv)
    app.setStyle("Fusion")
    install_aurora_proxy_style(app, cfg.theme)
    install_global_wheel_filter(app)
    app.setApplicationName("Aurora Borealis")
    assets_dir = get_assets_dir()
    app_icon = build_app_icon(assets_dir)
    if not app_icon.isNull():
        app.setWindowIcon(app_icon)

    win = MainWindow(
        repo=repo,
        data_dir=elements_dir,
        msi_path=DEFAULT_MSI_PATH if DEFAULT_MSI_PATH.is_file() else None,
        initial_file=open_target,
        custom_dir=custom_dir,
        templates_dir=templates_dir,
        config=cfg,
        config_path=config_path,
        auto_sync=True,
    )
    win.show()
    return app.exec()


if __name__ == "__main__":
    raise SystemExit(main())
