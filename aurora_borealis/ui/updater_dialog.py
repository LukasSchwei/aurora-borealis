"""Qt worker threads, notification dialog, and MainWindow mixin for auto-updates."""

from __future__ import annotations

import webbrowser
from typing import Optional

from PySide6.QtCore import Qt, QThread, Signal
from PySide6.QtWidgets import (
    QApplication,
    QDialog,
    QFrame,
    QHBoxLayout,
    QLabel,
    QMessageBox,
    QProgressBar,
    QPushButton,
    QTextBrowser,
    QVBoxLayout,
)

from .. import __app_name__, __version__
from ..updater import (
    DEFAULT_GITHUB_REPO,
    UpdateApplyResult,
    UpdateInfo,
    apply_git_pull_update,
    check_for_update,
    download_update_asset,
    get_git_restart_command,
    launch_restart_command,
    stage_downloaded_update,
)
from .ui_helpers import ensure_widgets_fit, fit_button


class UpdateCheckWorker(QThread):
    """Background worker that queries GitHub Releases for a newer version."""

    finished_ok = Signal(object)
    failed = Signal(str)

    def __init__(
        self,
        current_version: str = __version__,
        repo: str = DEFAULT_GITHUB_REPO,
        parent=None,
    ) -> None:
        super().__init__(parent)
        self.current_version = current_version
        self.repo = repo

    def run(self) -> None:
        try:
            info = check_for_update(current_version=self.current_version, repo=self.repo)
            self.finished_ok.emit(info)
        except Exception as exc:
            self.failed.emit(str(exc))


class UpdateDownloadWorker(QThread):
    """Background worker that downloads, verifies, and stages an update."""

    progress = Signal(int, int)
    status_changed = Signal(str)
    finished_ok = Signal(object)
    failed = Signal(str)

    def __init__(self, info: UpdateInfo, parent=None) -> None:
        super().__init__(parent)
        self.info = info

    def run(self) -> None:
        try:
            path = download_update_asset(
                self.info,
                progress_cb=lambda done, total: self.progress.emit(done, total),
            )
            self.progress.emit(0, 0)
            if self.info.install_mode == "linux_shell":
                stage_msg = "Installing update via install-linux.sh…"
            elif self.info.install_mode in ("windows_msi", "windows_shell"):
                stage_msg = "Preparing automatic Windows update installation…"
            else:
                stage_msg = "Applying update…"
            self.status_changed.emit(stage_msg)
            result = stage_downloaded_update(
                path,
                install_mode=self.info.install_mode,
            )
            self.finished_ok.emit(result)
        except Exception as exc:
            self.failed.emit(str(exc))


class UpdateDialog(QDialog):
    """Prompt shown when a newer release is available."""

    def __init__(
        self,
        info: UpdateInfo,
        parent=None,
        *,
        auto_restart: bool = False,
    ) -> None:
        super().__init__(parent)
        self.info = info
        self.auto_restart = bool(auto_restart)
        self.skip_version = False
        self._pending_restart: Optional[UpdateApplyResult] = None
        self._download_worker: Optional[UpdateDownloadWorker] = None
        self.setWindowTitle(f"Update Available — {__app_name__}")
        self.resize(520, 400)
        self._build_ui()

    def _build_ui(self) -> None:
        root = QVBoxLayout(self)
        root.setContentsMargins(16, 16, 16, 16)
        root.setSpacing(10)

        self.lbl_title = QLabel(f"<b>{__app_name__} v{self.info.latest_version} is available</b>")
        self.lbl_title.setObjectName("TitleText")
        root.addWidget(self.lbl_title)

        sub = QLabel(
            f"Installed version: v{self.info.current_version}  ->  "
            f"Latest release: {self.info.tag_name or self.info.latest_version}"
        )
        sub.setObjectName("MutedText")
        root.addWidget(sub)

        notes_card = QFrame()
        notes_card.setObjectName("SidebarCard")
        nc_l = QVBoxLayout(notes_card)
        nc_l.setContentsMargins(10, 10, 10, 10)
        nc_l.setSpacing(6)
        nc_l.addWidget(QLabel("<b>Release Notes</b>"))

        self.txt_notes = QTextBrowser()
        self.txt_notes.setOpenExternalLinks(True)
        self.txt_notes.document().setDefaultStyleSheet(
            "body { font-size: 10.5pt; line-height: 1.4; } "
            "h1, h2, h3, h4 { margin-top: 8px; margin-bottom: 4px; } "
            "p, li { margin-bottom: 4px; }"
        )
        notes = self.info.release_notes.strip() or "No release notes provided for this release."
        self.txt_notes.setMarkdown(notes)
        parent_cfg = getattr(self.parent(), "config", None)
        app = QApplication.instance()
        theme_val = (
            getattr(parent_cfg, "theme", None)
            or (app.property("_aurora_theme") if app is not None else None)
            or "dark"
        )
        link_color = "#0f766e" if str(theme_val).lower() == "light" else "#7dd3fc"
        rendered_html = self.txt_notes.toHtml()
        if "color:#0000ff;" in rendered_html:
            self.txt_notes.setHtml(rendered_html.replace("color:#0000ff;", f"color:{link_color};"))
        nc_l.addWidget(self.txt_notes, 1)
        root.addWidget(notes_card, 1)

        self.lbl_status = QLabel("")
        self.lbl_status.setObjectName("MutedText")
        self.lbl_status.setWordWrap(True)
        self.lbl_status.setVisible(False)
        root.addWidget(self.lbl_status)

        self.progress = QProgressBar()
        self.progress.setRange(0, 100)
        self.progress.setVisible(False)
        root.addWidget(self.progress)

        btn_row = QHBoxLayout()
        btn_row.setSpacing(8)

        self.btn_skip = QPushButton("Skip This Version")
        self.btn_skip.clicked.connect(self._on_skip)
        btn_row.addWidget(self.btn_skip)

        btn_row.addStretch()

        self.btn_open_release = QPushButton("Open Release Page")
        self.btn_open_release.clicked.connect(self._on_open_release)
        btn_row.addWidget(self.btn_open_release)

        self.btn_later = QPushButton("Later")
        self.btn_later.clicked.connect(self.reject)
        btn_row.addWidget(self.btn_later)

        if self.info.asset_url or (
            self.info.install_mode in ("linux_shell", "windows_shell")
            and self.info.archive_url
        ):
            self.btn_install = QPushButton("Download and Install")
            self.btn_install.setObjectName("PrimaryBtn")
            self.btn_install.clicked.connect(self._on_download_install)
            btn_row.addWidget(self.btn_install)
        elif self.info.install_mode == "git":
            self.btn_install = QPushButton("Update via Git Pull")
            self.btn_install.setObjectName("PrimaryBtn")
            self.btn_install.clicked.connect(self._on_git_pull)
            btn_row.addWidget(self.btn_install)
        elif self.info.archive_url:
            self.btn_install = QPushButton("Download Update")
            self.btn_install.setObjectName("PrimaryBtn")
            self.btn_install.clicked.connect(self._on_download_install)
            btn_row.addWidget(self.btn_install)
            self.lbl_status.setText(
                "Installer binary is not attached to this release yet. "
                "You can download the release archive now or open the release page."
            )
            self.lbl_status.setVisible(True)
        else:
            self.btn_install = None

        self.btn_restart = QPushButton("Restart Now")
        self.btn_restart.setObjectName("PrimaryBtn")
        self.btn_restart.clicked.connect(self._on_restart_clicked)
        self.btn_restart.setVisible(False)
        btn_row.addWidget(self.btn_restart)

        for btn in (
            self.btn_skip,
            self.btn_open_release,
            self.btn_later,
            self.btn_install,
            self.btn_restart,
        ):
            if btn is not None:
                fit_button(btn)
        root.addLayout(btn_row)
        ensure_widgets_fit(self)

    def _set_busy(self, busy: bool, message: str = "") -> None:
        for btn in (self.btn_skip, self.btn_later, self.btn_install, self.btn_restart):
            if btn is not None:
                btn.setEnabled(not busy)
        if message:
            self.lbl_status.setText(message)
            self.lbl_status.setVisible(True)

    def _on_skip(self) -> None:
        self.skip_version = True
        self.reject()

    def _on_open_release(self) -> None:
        url = self.info.release_url or f"https://github.com/{DEFAULT_GITHUB_REPO}/releases"
        from ..platform_utils import open_external_target

        if not open_external_target(url):
            webbrowser.open(url)

    def _on_git_pull(self) -> None:
        ok, msg = apply_git_pull_update()
        if ok:
            cmd, cwd = get_git_restart_command()
            result = UpdateApplyResult(
                can_restart=True,
                message=msg,
                restart_command=cmd,
                restart_cwd=cwd,
            )
            self._handle_apply_result(result)
        else:
            self.lbl_status.setText(msg)
            self.lbl_status.setVisible(True)

    def _on_download_install(self) -> None:
        if self._download_worker is not None and self._download_worker.isRunning():
            return
        target_label = self.info.asset_name or f"Aurora-Borealis-{self.info.latest_version}.zip"
        self._set_busy(True, f"Downloading {target_label}…")
        self.progress.setValue(0)
        self.progress.setVisible(True)
        self._download_worker = UpdateDownloadWorker(self.info, parent=self)
        self._download_worker.progress.connect(self._on_download_progress)
        self._download_worker.status_changed.connect(self._on_download_status)
        self._download_worker.finished_ok.connect(self._on_download_finished)
        self._download_worker.failed.connect(self._on_download_failed)
        self._download_worker.start()

    def _on_download_status(self, message: str) -> None:
        self.lbl_status.setText(message)
        self.lbl_status.setVisible(True)

    def _on_download_progress(self, downloaded: int, total: int) -> None:
        if total > 0:
            self.progress.setRange(0, total)
            self.progress.setValue(min(downloaded, total))
        else:
            self.progress.setRange(0, 0)

    def _on_download_finished(self, result: UpdateApplyResult) -> None:
        self.progress.setVisible(False)
        self._handle_apply_result(result)

    def _handle_apply_result(self, result: UpdateApplyResult) -> None:
        if result.can_restart and result.restart_command:
            if (self.auto_restart or result.auto_launch) and self._perform_restart(result):
                return
            self._enter_restart_ready_state(result)
            return
        self._enter_completed_no_restart_state(result.message)

    def _enter_restart_ready_state(self, result: UpdateApplyResult) -> None:
        self._pending_restart = result
        self.setWindowTitle(f"Update Ready — {__app_name__}")
        self.lbl_title.setText(
            f"<b>{__app_name__} v{self.info.latest_version} "
            f"{'is ready to install' if result.is_installer else 'is installed'}</b>"
        )
        action_hint = (
            "Click 'Launch Installer' to close Aurora Borealis and run the installer."
            if result.is_installer
            else "Click 'Restart Now' to close Aurora Borealis and open the updated version."
        )
        base_msg = result.message.strip()
        self.lbl_status.setText(f"{base_msg}\n{action_hint}" if base_msg else action_hint)
        self.lbl_status.setVisible(True)
        self.btn_skip.setVisible(False)
        if self.btn_install is not None:
            self.btn_install.setVisible(False)
        self.btn_restart.setText("Launch Installer" if result.is_installer else "Restart Now")
        fit_button(self.btn_restart)
        self.btn_restart.setEnabled(True)
        self.btn_restart.setVisible(True)
        self.btn_restart.setDefault(True)
        self.btn_later.setText("Later")
        fit_button(self.btn_later)
        self.btn_later.setEnabled(True)
        ensure_widgets_fit(self)

    def _enter_completed_no_restart_state(self, message: str) -> None:
        self.setWindowTitle(f"Update Downloaded — {__app_name__}")
        self.lbl_status.setText(message)
        self.lbl_status.setVisible(True)
        self.btn_skip.setVisible(False)
        if self.btn_install is not None:
            self.btn_install.setVisible(False)
        self.btn_restart.setVisible(False)
        self.btn_later.setText("Close")
        fit_button(self.btn_later)
        self.btn_later.setEnabled(True)
        ensure_widgets_fit(self)

    def _on_restart_clicked(self) -> None:
        if self._pending_restart is not None:
            self._perform_restart(self._pending_restart)

    def _perform_restart(self, result: UpdateApplyResult) -> bool:
        if self._download_worker is not None and self._download_worker.isRunning():
            self._download_worker.wait(2000)
        parent_win = self.parent()
        if parent_win is not None and hasattr(parent_win, "close"):
            self.hide()
            if not parent_win.close():
                self.show()
                return False
            if hasattr(parent_win, "hide"):
                parent_win.hide()
        self.accept()
        app = QApplication.instance()
        if app is not None:
            app.processEvents()
        if result.restart_command:
            try:
                launch_restart_command(
                    result.restart_command,
                    cwd=result.restart_cwd or None,
                )
            except Exception as exc:
                QMessageBox.warning(
                    None,
                    "Restart Failed",
                    f"Could not start the updated {__app_name__}:\n{exc}",
                )
        if app is not None:
            app.quit()
        return True

    def _on_download_failed(self, err: str) -> None:
        self.progress.setVisible(False)
        self._set_busy(False, f"Update failed: {err}")


class UpdaterMixin:
    """Mixin for MainWindow/LibraryIOMixin wiring startup and manual update checks."""

    _update_worker: Optional[UpdateCheckWorker] = None
    _update_check_manual: bool = False

    def _trigger_startup_update_check(self) -> None:
        if not getattr(self.config, "auto_check_updates", True):
            return
        self._start_update_check(manual=False)

    def check_for_updates_manual(self) -> None:
        settings_view = getattr(self, "settings_view", None)
        if settings_view is not None and hasattr(settings_view, "set_update_status"):
            settings_view.set_update_status("Checking GitHub Releases for updates…")
        self._start_update_check(manual=True)

    def _start_update_check(self, manual: bool = False) -> None:
        worker = getattr(self, "_update_worker", None)
        if worker is not None and worker.isRunning():
            return
        self._update_check_manual = manual
        worker = UpdateCheckWorker(current_version=__version__, parent=self)
        worker.finished_ok.connect(self._on_update_check_finished)
        worker.failed.connect(self._on_update_check_failed)
        self._update_worker = worker
        worker.start()

    def _on_update_check_finished(self, info: UpdateInfo) -> None:
        settings_view = getattr(self, "settings_view", None)
        if not info.is_update_available:
            msg = f"Up to date (v{info.current_version})."
            if settings_view is not None and hasattr(settings_view, "set_update_status"):
                settings_view.set_update_status(msg)
            if self._update_check_manual:
                QMessageBox.information(
                    self,
                    "No Updates Available",
                    f"You are already running the latest version (v{info.current_version}).",
                )
            return

        if (
            not self._update_check_manual
            and info.latest_version
            and info.latest_version == getattr(self.config, "skipped_update_version", "")
        ):
            if settings_view is not None and hasattr(settings_view, "set_update_status"):
                settings_view.set_update_status(
                    f"Update v{info.latest_version} available (skipped)."
                )
            return

        if settings_view is not None and hasattr(settings_view, "set_update_status"):
            settings_view.set_update_status(f"Update available: v{info.latest_version}")
        dlg = UpdateDialog(
            info,
            parent=self,
            auto_restart=bool(getattr(self.config, "auto_restart_after_update", False)),
        )
        dlg.exec()
        if dlg.skip_version and info.latest_version:
            self.config.skipped_update_version = info.latest_version
            self._save_config()
            if settings_view is not None and hasattr(settings_view, "set_update_status"):
                settings_view.set_update_status(
                    f"Update v{info.latest_version} skipped."
                )

    def _on_update_check_failed(self, err: str) -> None:
        settings_view = getattr(self, "settings_view", None)
        if settings_view is not None and hasattr(settings_view, "set_update_status"):
            settings_view.set_update_status(
                f"Update check failed: {err}" if self._update_check_manual else ""
            )
        if self._update_check_manual:
            QMessageBox.warning(
                self,
                "Update Check Failed",
                f"Could not check for updates:\n{err}",
            )

    def _on_settings_auto_update_changed(self, enabled: bool) -> None:
        self.config.auto_check_updates = bool(enabled)
        self._save_config()

    def _on_settings_auto_restart_changed(self, enabled: bool) -> None:
        self.config.auto_restart_after_update = bool(enabled)
        self._save_config()
