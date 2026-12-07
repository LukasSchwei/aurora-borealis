"""GitHub & 5e.tools Content Manager view (.index / .xml / 5e.tools JSON)."""

from __future__ import annotations

from dataclasses import asdict
from pathlib import Path
from typing import Optional

from PySide6.QtCore import Qt, QThread, Signal
from PySide6.QtWidgets import (
    QCheckBox,
    QFileDialog,
    QFrame,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QLineEdit,
    QMessageBox,
    QPlainTextEdit,
    QPushButton,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)

from ..fivetools_importer import import_5etools_directory, import_5etools_from_github
from ..github_importer import (
    IndexRecord,
    install_from_url,
    install_official_aurora_content,
    remove_index,
    update_index,
)
from ..paths import get_os_downloads_dir
from .icons import apply_button_icon, refresh_themed_icons
from .ui_helpers import clear_table_cell_widgets, ensure_widgets_fit, fit_button


class GitHubWorker(QThread):
    """Runs GitHub .index / .xml and 5e.tools downloads off the UI thread."""

    log_line = Signal(str)
    finished_records = Signal(list)
    failed = Signal(str)

    def __init__(
        self,
        mode: str,
        custom_root: Path,
        url: str = "",
        local_dir: Optional[Path] = None,
        records: Optional[list[IndexRecord]] = None,
        exclude_third_party: bool = True,
        parent=None,
    ) -> None:
        super().__init__(parent)
        self.mode = mode  # "single", "official", "update_all", "5etools_github", "5etools_local"
        self.custom_root = Path(custom_root)
        self.url = url
        self.local_dir = local_dir
        self.records = records or []
        self.exclude_third_party = bool(exclude_third_party)

    def run(self) -> None:
        try:
            out: list[IndexRecord] = []
            if self.mode == "single":
                rec = install_from_url(
                    self.url,
                    self.custom_root,
                    progress_cb=self.log_line.emit,
                    exclude_third_party=self.exclude_third_party,
                )
                out.append(rec)
            elif self.mode == "official":
                out = install_official_aurora_content(
                    self.custom_root,
                    progress_cb=self.log_line.emit,
                )
            elif self.mode == "update_all":
                for r in self.records:
                    if r.slug == "5etools":
                        continue
                    updated = update_index(
                        r,
                        self.custom_root,
                        progress_cb=self.log_line.emit,
                        exclude_third_party=True,
                    )
                    out.append(updated)
            elif self.mode == "5etools_github":
                out.append(
                    import_5etools_from_github(
                        self.custom_root,
                        progress_cb=self.log_line.emit,
                    )
                )
            elif self.mode == "5etools_local" and self.local_dir is not None:
                out.append(
                    import_5etools_directory(
                        self.local_dir,
                        self.custom_root,
                        progress_cb=self.log_line.emit,
                    )
                )
            self.finished_records.emit(out)
        except Exception as exc:
            self.failed.emit(str(exc))


class GitHubContentView(QWidget):
    """Content hub tab: GitHub .index / .xml & 5e.tools manager + installed sources table."""

    back_requested = Signal()
    import_local_folder_requested = Signal()
    show_duplicates_requested = Signal()
    open_homebrew_requested = Signal()
    content_changed = Signal(list)  # list[dict] installed_indexes

    def __init__(self, custom_root: Path, parent=None) -> None:
        super().__init__(parent)
        self.custom_root = Path(custom_root)
        self._records: list[IndexRecord] = []
        self._worker: Optional[GitHubWorker] = None
        self._theme: str = "dark"
        self._build_ui()

    def set_theme(self, theme: str) -> None:
        self._theme = "light" if str(theme).lower() == "light" else "dark"
        refresh_themed_icons(self, self._theme)

    def _build_ui(self) -> None:
        root = QVBoxLayout(self)
        root.setContentsMargins(18, 14, 18, 16)
        root.setSpacing(12)

        # Compact Header Row inside Content page (hub tab bar handles top-level navigation)
        hdr_row = QHBoxLayout()
        hdr_row.setSpacing(10)
        title_col = QVBoxLayout()
        title_col.setSpacing(2)
        lbl_t = QLabel("Content Sources")
        lbl_t.setObjectName("TitleText")
        lbl_sub = QLabel(
            "Official Aurora Legacy indexes, 5e.tools JSON datasets, and local XML packs."
        )
        lbl_sub.setObjectName("MutedText")
        title_col.addWidget(lbl_t)
        title_col.addWidget(lbl_sub)

        self.btn_dups = QPushButton("Duplicates (0)")
        self.btn_dups.clicked.connect(self.show_duplicates_requested.emit)

        self.btn_update_all = QPushButton("Update All")
        self.btn_update_all.setObjectName("PrimaryBtn")
        apply_button_icon(self.btn_update_all, "refresh", theme=self._theme, size=15)
        self.btn_update_all.clicked.connect(self.start_update_all)

        hdr_row.addLayout(title_col, 1)
        hdr_row.addWidget(self.btn_dups)
        hdr_row.addWidget(self.btn_update_all)
        root.addLayout(hdr_row)

        # 2-Column Quick Import Cards
        cards_row = QHBoxLayout()
        cards_row.setSpacing(12)

        # Left Card: Quick Sources
        quick_card = QFrame()
        quick_card.setObjectName("SidebarCard")
        ql = QVBoxLayout(quick_card)
        ql.setContentsMargins(14, 12, 14, 12)
        ql.setSpacing(10)
        ql.addWidget(QLabel("<b>Quick Import Sources</b>"))

        # Row 1: Aurora Legacy Official
        r_leg = QHBoxLayout()
        leg_col = QVBoxLayout()
        leg_col.setSpacing(1)
        leg_col.addWidget(QLabel("Aurora Legacy (Official)"))
        leg_sub = QLabel("Core + supplement .index bundles (excluding 3rd-party).")
        leg_sub.setObjectName("MutedText")
        leg_col.addWidget(leg_sub)
        self.btn_official = QPushButton("Sync Official")
        self.btn_official.clicked.connect(self.start_official_sync)
        r_leg.addLayout(leg_col, 1)
        r_leg.addWidget(self.btn_official)
        ql.addLayout(r_leg)

        # Row 2: 5e.tools Dataset
        r_5t = QHBoxLayout()
        ft_col = QVBoxLayout()
        ft_col.setSpacing(1)
        ft_col.addWidget(QLabel("5e.tools Dataset"))
        ft_sub = QLabel("Converts races, backgrounds, feats, spells, classes & items.")
        ft_sub.setObjectName("MutedText")
        ft_col.addWidget(ft_sub)
        self.btn_5etools_gh = QPushButton("Sync GitHub")
        self.btn_5etools_gh.setObjectName("PrimaryBtn")
        self.btn_5etools_gh.clicked.connect(self.start_5etools_github)
        self.btn_5etools_local = QPushButton("Local Folder")
        self.btn_5etools_local.clicked.connect(self.start_5etools_local)
        r_5t.addLayout(ft_col, 1)
        r_5t.addWidget(self.btn_5etools_gh)
        r_5t.addWidget(self.btn_5etools_local)
        ql.addLayout(r_5t)

        # Row 3: Local XML Folder
        r_loc = QHBoxLayout()
        loc_col = QVBoxLayout()
        loc_col.setSpacing(1)
        loc_col.addWidget(QLabel("Local XML Folder"))
        loc_sub = QLabel("Add an external directory containing Aurora .xml files.")
        loc_sub.setObjectName("MutedText")
        loc_col.addWidget(loc_sub)
        self.btn_local = QPushButton("Import Folder")
        self.btn_local.clicked.connect(self.import_local_folder_requested.emit)
        r_loc.addLayout(loc_col, 1)
        r_loc.addWidget(self.btn_local)
        ql.addLayout(r_loc)
        ql.addStretch()

        # Right Card: Custom GitHub URL + Activity Log
        fetch_card = QFrame()
        fetch_card.setObjectName("SidebarCard")
        fc_layout = QVBoxLayout(fetch_card)
        fc_layout.setContentsMargins(14, 12, 14, 12)
        fc_layout.setSpacing(8)

        url_hdr = QHBoxLayout()
        url_hdr.addWidget(QLabel("<b>Install from GitHub URL (.index / .xml)</b>"))
        url_hdr.addStretch()
        hint = QLabel("Auto-converts github.com/.../blob/... → raw")
        hint.setObjectName("MutedText")
        url_hdr.addWidget(hint)
        fc_layout.addLayout(url_hdr)

        url_row = QHBoxLayout()
        self.txt_url = QLineEdit(
            "https://raw.githubusercontent.com/AuroraLegacy/elements/master/core.index"
        )
        self.btn_download = QPushButton("Install")
        self.btn_download.setObjectName("PrimaryBtn")
        self.btn_download.clicked.connect(self._on_download_clicked)
        url_row.addWidget(self.txt_url, 1)
        url_row.addWidget(self.btn_download)
        fc_layout.addLayout(url_row)

        self.chk_exclude_3rd_party = QCheckBox("Exclude 3rd-party bundles")
        self.chk_exclude_3rd_party.setChecked(False)
        self.chk_exclude_3rd_party.setToolTip(
            "When checked, skips third-party index bundles included inside master .index files."
        )
        fc_layout.addWidget(self.chk_exclude_3rd_party)

        self.txt_log = QPlainTextEdit()
        self.txt_log.setReadOnly(True)
        self.txt_log.setMaximumHeight(78)
        self.txt_log.setPlainText(
            "Ready. Sync Official Aurora Legacy, import 5e.tools JSON, or paste a GitHub .index/.xml URL."
        )
        fc_layout.addWidget(self.txt_log, 1)

        cards_row.addWidget(quick_card, 1)
        cards_row.addWidget(fetch_card, 1)
        root.addLayout(cards_row)

        # Installed Sources Table Header & Live Search
        tbl_hdr = QHBoxLayout()
        tbl_hdr.setSpacing(8)
        tbl_hdr.addWidget(QLabel("<b>Installed Sources</b>"))
        self.lbl_source_count = QLabel("0")
        self.lbl_source_count.setObjectName("RulesetPill")
        tbl_hdr.addWidget(self.lbl_source_count)
        lbl_loc = QLabel(f"Stored in {self.custom_root}")
        lbl_loc.setObjectName("MutedText")
        tbl_hdr.addWidget(lbl_loc, 1)

        self.txt_source_search = QLineEdit()
        self.txt_source_search.setPlaceholderText("Filter installed sources…")
        self.txt_source_search.setMaximumWidth(260)
        self.txt_source_search.textChanged.connect(self._refresh_table)
        tbl_hdr.addWidget(self.txt_source_search)
        root.addLayout(tbl_hdr)

        self.tbl_indexes = QTableWidget(0, 5)
        self.tbl_indexes.setHorizontalHeaderLabels(
            ["Source Name", "URL / Path", "Version", "XML Files", "Actions"]
        )
        hdr = self.tbl_indexes.horizontalHeader()
        hdr.setSectionResizeMode(0, QHeaderView.ResizeMode.ResizeToContents)
        hdr.setSectionResizeMode(1, QHeaderView.ResizeMode.Stretch)
        hdr.setSectionResizeMode(2, QHeaderView.ResizeMode.ResizeToContents)
        hdr.setSectionResizeMode(3, QHeaderView.ResizeMode.ResizeToContents)
        hdr.setSectionResizeMode(4, QHeaderView.ResizeMode.Fixed)
        self.tbl_indexes.verticalHeader().setVisible(False)
        self.tbl_indexes.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
        root.addWidget(self.tbl_indexes, 1)
        ensure_widgets_fit(self)

    def set_duplicate_count(self, count: int) -> None:
        self.btn_dups.setText(f"Duplicates ({count})")
        fit_button(self.btn_dups)

    def set_installed_indexes(self, raw_list: list[dict]) -> None:
        self._records = []
        for item in raw_list:
            try:
                self._records.append(
                    IndexRecord(
                        slug=str(item.get("slug", "")),
                        name=str(item.get("name", "")),
                        url=str(item.get("url", "")),
                        version=str(item.get("version", "1.0")),
                        author=str(item.get("author", "")),
                        description=str(item.get("description", "")),
                        local_dir=str(item.get("local_dir", "")),
                        file_count=int(item.get("file_count", 0)),
                        updated_at=str(item.get("updated_at", "")),
                    )
                )
            except Exception:
                continue
        self._refresh_table()

    def _refresh_table(self) -> None:
        q = self.txt_source_search.text().strip().lower() if hasattr(self, "txt_source_search") else ""
        visible_rows: list[tuple[int, IndexRecord]] = [
            (idx, rec)
            for idx, rec in enumerate(self._records)
            if not q or q in f"{rec.name} {rec.url} {rec.version} {rec.slug}".lower()
        ]
        if hasattr(self, "lbl_source_count"):
            if q:
                self.lbl_source_count.setText(f"{len(visible_rows)} / {len(self._records)}")
            else:
                self.lbl_source_count.setText(str(len(self._records)))

        clear_table_cell_widgets(self.tbl_indexes, (4,))
        self.tbl_indexes.setRowCount(0)
        self.tbl_indexes.setRowCount(len(visible_rows))
        max_action_w = 92
        for row_idx, (rec_idx, rec) in enumerate(visible_rows):
            self.tbl_indexes.setItem(row_idx, 0, QTableWidgetItem(rec.name))
            self.tbl_indexes.setItem(row_idx, 1, QTableWidgetItem(rec.url))
            self.tbl_indexes.setItem(row_idx, 2, QTableWidgetItem(rec.version))
            self.tbl_indexes.setItem(row_idx, 3, QTableWidgetItem(f"{rec.file_count} files"))

            actions = QWidget()
            al = QHBoxLayout(actions)
            al.setContentsMargins(6, 4, 6, 4)
            al.setSpacing(6)
            al.setAlignment(Qt.AlignmentFlag.AlignCenter)

            btn_upd = QPushButton("")
            btn_upd.setObjectName("IconActionBtn")
            btn_upd.setToolTip(f"Update {rec.name}")
            btn_upd.setAccessibleName("Update")
            apply_button_icon(btn_upd, "refresh", theme=self._theme, size=15)
            btn_upd.clicked.connect(lambda _=False, idx=rec_idx: self._update_single(idx))

            btn_rem = QPushButton("")
            btn_rem.setObjectName("TrashBtn")
            btn_rem.setToolTip(f"Remove {rec.name}")
            btn_rem.setAccessibleName("Remove")
            apply_button_icon(btn_rem, "trash", theme=self._theme, size=15)
            btn_rem.clicked.connect(lambda _=False, idx=rec_idx: self._remove_single(idx))

            al.addWidget(btn_upd)
            al.addWidget(btn_rem)
            self.tbl_indexes.setCellWidget(row_idx, 4, actions)
            actions.ensurePolished()
            actions.adjustSize()
            hint = actions.sizeHint()
            max_action_w = max(max_action_w, hint.width() + 12)
            self.tbl_indexes.setRowHeight(row_idx, max(42, hint.height() + 6))
        self.tbl_indexes.setColumnWidth(4, max_action_w)

    def _set_busy(self, busy: bool) -> None:
        for btn in (
            self.btn_download,
            self.btn_official,
            self.btn_update_all,
            self.btn_5etools_gh,
            self.btn_5etools_local,
            self.btn_local,
        ):
            btn.setEnabled(not busy)
        for r in range(self.tbl_indexes.rowCount()):
            cell = self.tbl_indexes.cellWidget(r, 4)
            if cell is not None:
                for row_btn in cell.findChildren(QPushButton):
                    row_btn.setEnabled(not busy)

    def append_log(self, msg: str) -> None:
        self.txt_log.appendPlainText(msg)

    def _on_download_clicked(self) -> None:
        url = self.txt_url.text().strip()
        if url:
            self._run_worker(
                "single",
                url=url,
                exclude_third_party=self.chk_exclude_3rd_party.isChecked(),
            )

    def start_official_sync(self) -> None:
        self._run_worker("official")

    def start_update_all(self) -> None:
        if not self._records:
            self.append_log("No installed GitHub indexes to update.")
            return
        self._run_worker("update_all", records=list(self._records))

    def start_5etools_github(self) -> None:
        self._run_worker("5etools_github")

    def start_5etools_local(self) -> None:
        folder = QFileDialog.getExistingDirectory(
            self, "Select 5e.tools data/ Folder", str(get_os_downloads_dir())
        )
        if folder:
            self._run_worker("5etools_local", local_dir=Path(folder))

    def _update_single(self, row: int) -> None:
        if 0 <= row < len(self._records):
            rec = self._records[row]
            if rec.slug == "5etools":
                if Path(rec.url).is_dir():
                    self._run_worker("5etools_local", local_dir=Path(rec.url))
                else:
                    self._run_worker("5etools_github")
            else:
                self._run_worker("single", url=rec.url)

    def _remove_single(self, row: int) -> None:
        if 0 <= row < len(self._records):
            rec = self._records.pop(row)
            remove_index(rec)
            self._refresh_table()
            self.append_log(f"Removed '{rec.name}'")
            self.content_changed.emit([asdict(r) for r in self._records])

    def _run_worker(
        self,
        mode: str,
        url: str = "",
        local_dir: Optional[Path] = None,
        records: Optional[list[IndexRecord]] = None,
        exclude_third_party: bool = True,
    ) -> None:
        if self._worker is not None and self._worker.isRunning():
            return
        self._set_busy(True)
        self.txt_log.clear()
        self._worker = GitHubWorker(
            mode=mode,
            custom_root=self.custom_root,
            url=url,
            local_dir=local_dir,
            records=records,
            exclude_third_party=exclude_third_party,
            parent=self,
        )
        self._worker.log_line.connect(self.append_log)
        self._worker.finished_records.connect(self._on_worker_finished)
        self._worker.failed.connect(self._on_worker_failed)
        self._worker.start()

    def _on_worker_finished(self, new_records: list) -> None:
        self._set_busy(False)
        by_key = {r.slug or r.url: r for r in self._records}
        for rec in new_records:
            by_key[rec.slug or rec.url] = rec
        self._records = list(by_key.values())
        self._refresh_table()
        self.content_changed.emit([asdict(r) for r in self._records])

    def _on_worker_failed(self, err: str) -> None:
        self._set_busy(False)
        self.append_log(f"ERROR: {err}")
        QMessageBox.warning(self, "Content Sync Failed", f"Could not fetch content:\n{err}")
