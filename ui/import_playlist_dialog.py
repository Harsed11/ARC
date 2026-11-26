"""Dialog for importing playlists by URL from SoundCloud, Spotify, and Yandex Music."""

from __future__ import annotations

from typing import Optional

from PyQt6.QtCore import Qt, pyqtSignal
from PyQt6.QtGui import QColor, QFont
from PyQt6.QtWidgets import (
    QCheckBox,
    QDialog,
    QFrame,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QLineEdit,
    QPushButton,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)

from config import MONO_FONT_FAMILY, PALETTE, ThemePalette, UI_FONT_FAMILY
from core.database import DatabaseManager, PlaylistRecord
from core.playlist_importer import (
    FetchPlaylistWorker,
    ImportCommitWorker,
    ImportedPlaylistResult,
    detect_platform,
)
from ui.animations import format_duration
from ui.icons import get_icon

_PLATFORM_META = {
    "spotify": ("SPOTIFY", "#1DB954"),
    "soundcloud": ("SOUNDCLOUD", "#FF5500"),
    "yandex": ("YANDEX MUSIC", "#FFCC00"),
}


class ImportPlaylistDialog(QDialog):
    """Interactive URL playlist importer supporting Spotify, SoundCloud, and Yandex Music."""

    playlist_imported = pyqtSignal(object, int, int)  # PlaylistRecord, total_added, matched_local

    def __init__(
        self,
        db: DatabaseManager,
        theme: ThemePalette = PALETTE,
        accent: Optional[QColor] = None,
        parent: Optional[QWidget] = None,
    ) -> None:
        super().__init__(parent)
        self.db = db
        self._theme = theme
        self._accent = QColor(accent or theme.accent_default)
        self._payload: Optional[ImportedPlaylistResult] = None
        self._fetch_worker: Optional[FetchPlaylistWorker] = None
        self._commit_worker: Optional[ImportCommitWorker] = None

        self.setWindowTitle("Import Playlist from URL — ARC")
        self.resize(700, 560)
        self.setMinimumSize(600, 480)
        self.setModal(True)

        self._build_ui()
        self._apply_theme_styles()

    def _build_ui(self) -> None:
        root = QVBoxLayout(self)
        root.setContentsMargins(22, 18, 22, 18)
        root.setSpacing(12)

        # Header
        hdr_row = QHBoxLayout()
        title_col = QVBoxLayout()
        title_col.setSpacing(2)

        hdr = QLabel("IMPORT PLAYLIST FROM URL")
        hdr.setFont(QFont(MONO_FONT_FAMILY, 9, QFont.Weight.DemiBold))
        hdr.setStyleSheet(f"color: {self._accent.name()}; letter-spacing: 1.4px;")

        sub = QLabel("Paste a public playlist, album, or track link from SoundCloud, Spotify, or Yandex Music.")
        sub.setFont(QFont(UI_FONT_FAMILY, 9))
        sub.setStyleSheet(f"color: {self._theme.text_secondary};")

        title_col.addWidget(hdr)
        title_col.addWidget(sub)

        self._platform_pill = QLabel("AUTO-DETECT")
        self._platform_pill.setFont(QFont(MONO_FONT_FAMILY, 8, QFont.Weight.DemiBold))
        self._platform_pill.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self._platform_pill.setFixedHeight(24)

        hdr_row.addLayout(title_col, 1)
        hdr_row.addWidget(self._platform_pill, 0, Qt.AlignmentFlag.AlignTop)
        root.addLayout(hdr_row)

        # URL Input Row
        url_row = QHBoxLayout()
        url_row.setSpacing(8)

        self._url_input = QLineEdit()
        self._url_input.setPlaceholderText(
            "https://open.spotify.com/playlist/...  |  https://soundcloud.com/.../sets/...  |  https://music.yandex.ru/..."
        )
        self._url_input.setFixedHeight(36)
        self._url_input.setFont(QFont(UI_FONT_FAMILY, 9))
        self._url_input.setClearButtonEnabled(True)
        self._url_input.textChanged.connect(self._on_url_changed)
        self._url_input.returnPressed.connect(self._start_fetch)

        self._fetch_btn = QPushButton("Fetch Playlist")
        self._fetch_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self._fetch_btn.setFixedHeight(36)
        self._fetch_btn.setMinimumWidth(124)
        self._fetch_btn.clicked.connect(self._start_fetch)

        url_row.addWidget(self._url_input, 1)
        url_row.addWidget(self._fetch_btn)
        root.addLayout(url_row)

        # Status / Error Banner
        self._status_lbl = QLabel("Ready — SoundCloud plays full streams directly; local library tracks match automatically.")
        self._status_lbl.setFont(QFont(MONO_FONT_FAMILY, 8))
        self._status_lbl.setStyleSheet(f"color: {self._theme.text_muted};")
        root.addWidget(self._status_lbl)

        # Playlist Name & Summary Card
        self._meta_card = QFrame()
        self._meta_card.setObjectName("ImportMetaCard")
        meta_layout = QHBoxLayout(self._meta_card)
        meta_layout.setContentsMargins(12, 10, 12, 10)
        meta_layout.setSpacing(12)

        name_lbl = QLabel("PLAYLIST NAME")
        name_lbl.setFont(QFont(MONO_FONT_FAMILY, 8))
        name_lbl.setStyleSheet(f"color: {self._theme.text_muted}; border: none; background: transparent;")

        self._name_input = QLineEdit()
        self._name_input.setPlaceholderText("Playlist name after import...")
        self._name_input.setFixedHeight(30)
        self._name_input.setEnabled(False)

        self._summary_lbl = QLabel("0 tracks")
        self._summary_lbl.setFont(QFont(MONO_FONT_FAMILY, 8))
        self._summary_lbl.setStyleSheet(f"color: {self._theme.text_secondary}; border: none; background: transparent;")

        meta_layout.addWidget(name_lbl)
        meta_layout.addWidget(self._name_input, 1)
        meta_layout.addWidget(self._summary_lbl)
        root.addWidget(self._meta_card)

        # Preview Table
        self._table = QTableWidget(0, 5)
        self._table.setHorizontalHeaderLabels(["#", "TITLE", "ARTIST", "TIME", "SOURCE"])
        self._table.verticalHeader().setVisible(False)
        self._table.setSelectionBehavior(QTableWidget.SelectionBehavior.SelectRows)
        self._table.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
        self._table.setShowGrid(False)
        self._table.setWordWrap(False)
        self._table.setTextElideMode(Qt.TextElideMode.ElideRight)
        self._table.verticalHeader().setDefaultSectionSize(32)

        hdr_view = self._table.horizontalHeader()
        hdr_view.setSectionResizeMode(0, QHeaderView.ResizeMode.Fixed)
        hdr_view.setSectionResizeMode(1, QHeaderView.ResizeMode.Stretch)
        hdr_view.setSectionResizeMode(2, QHeaderView.ResizeMode.Interactive)
        hdr_view.setSectionResizeMode(3, QHeaderView.ResizeMode.Fixed)
        hdr_view.setSectionResizeMode(4, QHeaderView.ResizeMode.Fixed)
        self._table.setColumnWidth(0, 38)
        self._table.setColumnWidth(2, 175)
        self._table.setColumnWidth(3, 64)
        self._table.setColumnWidth(4, 118)
        root.addWidget(self._table, 1)

        # Options Row
        opt_row = QHBoxLayout()
        opt_row.setSpacing(16)
        self._chk_unmatched = QCheckBox("Import non-local tracks (stream / preview / metadata)")
        self._chk_unmatched.setChecked(True)
        self._chk_covers = QCheckBox("Download album artwork && adapt accent color")
        self._chk_covers.setChecked(True)
        opt_row.addWidget(self._chk_unmatched)
        opt_row.addWidget(self._chk_covers)
        opt_row.addStretch(1)
        root.addLayout(opt_row)

        # Footer Buttons
        foot = QHBoxLayout()
        foot.addStretch(1)
        self._cancel_btn = QPushButton("Cancel")
        self._cancel_btn.setFixedHeight(34)
        self._cancel_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self._cancel_btn.clicked.connect(self.reject)

        self._import_btn = QPushButton("  Import Playlist")
        self._import_btn.setIcon(get_icon("plus", size=14, color=self._theme.text_on_accent))
        self._import_btn.setFixedHeight(34)
        self._import_btn.setEnabled(False)
        self._import_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self._import_btn.clicked.connect(self._commit_import)

        foot.addWidget(self._cancel_btn)
        foot.addWidget(self._import_btn)
        root.addLayout(foot)

        self._update_platform_badge("unknown")

    def _apply_theme_styles(self) -> None:
        t = self._theme
        accent_hex = self._accent.name()
        self.setStyleSheet(
            f"""
            QDialog {{
                background-color: {t.bg_secondary};
                color: {t.text_primary};
            }}
            QFrame#ImportMetaCard {{
                background-color: {t.bg_inset};
                border: 1px solid {t.border_hairline};
                border-radius: 6px;
            }}
            QLineEdit {{
                background-color: {t.bg_inset};
                color: {t.text_primary};
                border: 1px solid {t.border_subtle};
                border-radius: 5px;
                padding: 0 10px;
            }}
            QLineEdit:focus {{
                border-color: {accent_hex};
            }}
            QTableWidget {{
                background-color: {t.bg_primary};
                color: {t.text_primary};
                border: 1px solid {t.border_hairline};
                border-radius: 6px;
            }}
            QCheckBox {{
                color: {t.text_secondary};
                spacing: 6px;
            }}
            """
        )
        self._fetch_btn.setStyleSheet(
            f"QPushButton {{ background: {t.bg_elevated}; color: {t.text_primary}; "
            f"border: 1px solid {t.border_subtle}; border-radius: 5px; padding: 0 14px; font-weight: 600; }}"
            f"QPushButton:hover {{ background: {t.bg_hover}; border-color: {accent_hex}; }}"
        )
        self._cancel_btn.setStyleSheet(
            f"QPushButton {{ background: {t.bg_elevated}; color: {t.text_secondary}; "
            f"border: 1px solid {t.border_hairline}; border-radius: 5px; padding: 0 16px; }}"
            f"QPushButton:hover {{ color: {t.text_primary}; background: {t.bg_hover}; }}"
        )
        self._import_btn.setStyleSheet(
            f"QPushButton {{ background: {accent_hex}; color: {t.text_on_accent}; "
            f"border: none; border-radius: 5px; padding: 0 18px; font-weight: 600; }}"
            f"QPushButton:disabled {{ background: {t.bg_elevated}; color: {t.text_dim}; }}"
        )

    def _on_url_changed(self, text: str) -> None:
        self._update_platform_badge(detect_platform(text))

    def _update_platform_badge(self, platform: str) -> None:
        if platform in _PLATFORM_META:
            label, col = _PLATFORM_META[platform]
            self._platform_pill.setText(f"  {label}  ")
            self._platform_pill.setStyleSheet(
                f"color: {col}; background: {self._theme.bg_inset}; "
                f"border: 1px solid {col}; border-radius: 4px; padding: 0 8px;"
            )
        else:
            self._platform_pill.setText("  AUTO-DETECT  ")
            self._platform_pill.setStyleSheet(
                f"color: {self._theme.text_muted}; background: {self._theme.bg_inset}; "
                f"border: 1px solid {self._theme.border_hairline}; border-radius: 4px; padding: 0 8px;"
            )

    def _start_fetch(self) -> None:
        url = self._url_input.text().strip()
        if not url:
            return
        if self._fetch_worker and self._fetch_worker.isRunning():
            return

        self._fetch_btn.setEnabled(False)
        self._fetch_btn.setText("Fetching...")
        self._import_btn.setEnabled(False)
        self._status_lbl.setStyleSheet(f"color: {self._accent.name()};")
        self._status_lbl.setText("CONNECTING TO PLATFORM & MATCHING LOCAL LIBRARY...")

        local_tracks = self.db.get_all_tracks()
        worker = FetchPlaylistWorker(url, local_tracks)
        worker.fetched.connect(self._on_fetch_done)
        worker.failed.connect(self._on_fetch_error)
        worker.finished.connect(self._cleanup_fetch_worker)
        self._fetch_worker = worker
        worker.start()

    def _cleanup_fetch_worker(self) -> None:
        if self._fetch_worker is not None:
            self._fetch_worker.deleteLater()
            self._fetch_worker = None

    def _on_fetch_done(self, payload_obj: object) -> None:
        payload: ImportedPlaylistResult = payload_obj  # type: ignore[assignment]
        self._payload = payload
        self._fetch_btn.setEnabled(True)
        self._fetch_btn.setText("Fetch Playlist")

        self._name_input.setEnabled(True)
        self._name_input.setText(payload.playlist_title)

        tracks = payload.tracks
        matched = sum(1 for t in tracks if t.matched_local_id is not None)
        streamable = sum(1 for t in tracks if t.matched_local_id is None and t.is_playable_remote)
        self._summary_lbl.setText(
            f"{len(tracks)} tracks · {matched} local · {streamable} stream"
        )

        self._table.setRowCount(len(tracks))
        for r, item in enumerate(tracks):
            idx_it = QTableWidgetItem(f"{r + 1:02d}")
            idx_it.setTextAlignment(Qt.AlignmentFlag.AlignCenter)
            title_it = QTableWidgetItem(item.title)
            art_it = QTableWidgetItem(item.artist)
            dur_it = QTableWidgetItem(format_duration(item.duration_ms))
            dur_it.setTextAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)

            if item.matched_local_id is not None:
                src_txt, src_col = "LOCAL MATCH", self._theme.success
            elif item.platform == "soundcloud" and item.stream_url:
                src_txt, src_col = "STREAM (AAC)", self._accent.name()
            elif item.platform == "spotify" and item.stream_url:
                src_txt, src_col = "30s PREVIEW", self._accent.name()
            else:
                src_txt, src_col = "METADATA", self._theme.text_muted

            src_it = QTableWidgetItem(src_txt)
            src_it.setForeground(QColor(src_col))
            src_it.setTextAlignment(Qt.AlignmentFlag.AlignCenter)

            self._table.setItem(r, 0, idx_it)
            self._table.setItem(r, 1, title_it)
            self._table.setItem(r, 2, art_it)
            self._table.setItem(r, 3, dur_it)
            self._table.setItem(r, 4, src_it)

        self._import_btn.setEnabled(len(tracks) > 0)
        self._status_lbl.setStyleSheet(f"color: {self._theme.success};")
        self._status_lbl.setText(
            f"LOADED \"{payload.playlist_title}\" ({len(tracks)} TRACKS FOUND)"
        )

    def _on_fetch_error(self, message: str) -> None:
        self._fetch_btn.setEnabled(True)
        self._fetch_btn.setText("Fetch Playlist")
        self._status_lbl.setStyleSheet(f"color: {self._theme.danger};")
        self._status_lbl.setText(f"FETCH ERROR: {message}")

    def _commit_import(self) -> None:
        if self._payload is None:
            return
        if self._commit_worker and self._commit_worker.isRunning():
            return

        self._import_btn.setEnabled(False)
        self._import_btn.setText("Importing...")
        self._fetch_btn.setEnabled(False)
        self._status_lbl.setStyleSheet(f"color: {self._accent.name()};")
        self._status_lbl.setText("CACHING COVER ARTWORK & SAVING PLAYLIST...")

        worker = ImportCommitWorker(
            db_path=str(self.db.db_path),
            payload=self._payload,
            playlist_name=self._name_input.text().strip() or self._payload.playlist_title,
            include_unmatched=self._chk_unmatched.isChecked(),
            download_covers=self._chk_covers.isChecked(),
        )
        worker.completed.connect(self._on_commit_done)
        worker.failed.connect(self._on_commit_error)
        worker.finished.connect(self._cleanup_commit_worker)
        self._commit_worker = worker
        worker.start()

    def _cleanup_commit_worker(self) -> None:
        if self._commit_worker is not None:
            self._commit_worker.deleteLater()
            self._commit_worker = None

    def _on_commit_done(self, pl_obj: object, added: int, matched: int) -> None:
        pl: PlaylistRecord = pl_obj  # type: ignore[assignment]
        self.playlist_imported.emit(pl, added, matched)
        self.accept()

    def _on_commit_error(self, msg: str) -> None:
        self._import_btn.setEnabled(True)
        self._import_btn.setText("  Import Playlist")
        self._fetch_btn.setEnabled(True)
        self._status_lbl.setStyleSheet(f"color: {self._theme.danger};")
        self._status_lbl.setText(f"IMPORT FAILED: {msg}")

    def closeEvent(self, event: object) -> None:
        for w in (self._fetch_worker, self._commit_worker):
            if w and w.isRunning():
                w.requestInterruption()
                w.wait(1000)
        super().closeEvent(event)
