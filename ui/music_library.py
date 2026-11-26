"""Central Music Library view with search, sorting, artwork thumbnails, and context actions."""

from __future__ import annotations

import os
import subprocess
from pathlib import Path
from typing import Any, Optional

from PyQt6.QtCore import (
    QAbstractTableModel,
    QModelIndex,
    QPoint,
    QRect,
    QRectF,
    Qt,
    QTimer,
    QUrl,
    pyqtSignal,
)
from PyQt6.QtGui import (
    QColor,
    QDesktopServices,
    QDragEnterEvent,
    QDropEvent,
    QFont,
    QKeyEvent,
    QMouseEvent,
    QPainter,
    QPainterPath,
    QPen,
    QPixmap,
)
from PyQt6.QtWidgets import (
    QAbstractItemView,
    QComboBox,
    QFrame,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QLineEdit,
    QMenu,
    QPushButton,
    QStackedWidget,
    QStyle,
    QStyledItemDelegate,
    QStyleOptionViewItem,
    QTableView,
    QVBoxLayout,
    QWidget,
)

from config import MONO_FONT_FAMILY, PALETTE, ThemePalette, UI_FONT_FAMILY
from core.database import PlaylistRecord, TrackRecord
from core.metadata import resolve_cached_artwork_path
from ui.animations import fade_in_widget, format_duration
from ui.icons import build_arc_fallback_artwork, draw_icon_pixmap, get_icon

COL_INDEX = 0
COL_TITLE = 1
COL_ARTIST = 2
COL_ALBUM = 3
COL_FAV = 4
COL_DURATION = 5
COLUMN_HEADERS = ("#", "TITLE", "ARTIST", "ALBUM", "", "TIME")


class _ThumbnailCache:
    """In-memory HiDPI 36x36 rounded thumbnail cache avoiding repeated disk decoding."""

    def __init__(self) -> None:
        self._cache: dict[str, QPixmap] = {}
        self._fallback: Optional[QPixmap] = None
        self._theme: ThemePalette = PALETTE
        self._accent: QColor = QColor(PALETTE.accent_default)

    def apply_theme(self, theme: ThemePalette) -> None:
        self._theme = theme
        self._accent = QColor(theme.accent_default)
        self._fallback = None

    def set_accent_color(self, color: QColor) -> None:
        self._accent = QColor(color)
        self._fallback = None

    def get(self, artwork_hash: str) -> QPixmap:
        if not artwork_hash:
            if self._fallback is None:
                if self._theme.is_light:
                    self._fallback = build_arc_fallback_artwork(
                        size=36,
                        accent=self._accent,
                        base_bg="#EBEEF3",
                        ring_bg="#CFD6E0",
                        axis_bg="#D8DEE8",
                        bar_muted="#7E8898",
                    )
                else:
                    self._fallback = build_arc_fallback_artwork(
                        size=36, accent=self._accent
                    )
            return self._fallback

        cached = self._cache.get(artwork_hash)
        if cached is not None:
            return cached

        path = resolve_cached_artwork_path(artwork_hash)
        if path is not None:
            src = QPixmap(str(path))
            if not src.isNull():
                dpr = 2.0
                px = int(36 * dpr)
                scaled = src.scaled(
                    px,
                    px,
                    Qt.AspectRatioMode.KeepAspectRatioByExpanding,
                    Qt.TransformationMode.SmoothTransformation,
                )
                x = max(0, (scaled.width() - px) // 2)
                y = max(0, (scaled.height() - px) // 2)
                cropped = scaled.copy(x, y, px, px)
                cropped.setDevicePixelRatio(dpr)
                self._cache[artwork_hash] = cropped
                return cropped

        return self.get("")


class TrackTableModel(QAbstractTableModel):
    """Efficient table model supporting search filtering and multi-column sorting."""

    def __init__(self, parent: Optional[QWidget] = None) -> None:
        super().__init__(parent)
        self._all_tracks: list[TrackRecord] = []
        self._visible_tracks: list[TrackRecord] = []
        self._search_query = ""
        self._sort_key = "added"
        self._sort_desc = True
        self._playing_track_id: Optional[int] = None

    def set_tracks(self, tracks: list[TrackRecord], preserve_order: bool = False) -> None:
        self._all_tracks = list(tracks)
        self._rebuild_visible(preserve_order=preserve_order)

    def set_search_query(self, query: str) -> None:
        clean = query.strip().lower()
        if clean == self._search_query:
            return
        self._search_query = clean
        self._rebuild_visible()

    def set_sort(self, key: str, descending: Optional[bool] = None) -> None:
        if descending is None:
            if self._sort_key == key:
                self._sort_desc = not self._sort_desc
            else:
                self._sort_key = key
                self._sort_desc = key == "added"
        else:
            self._sort_key = key
            self._sort_desc = descending
        self._rebuild_visible()

    def sort_state(self) -> tuple[str, bool]:
        return self._sort_key, self._sort_desc

    def set_playing_track_id(self, track_id: Optional[int]) -> None:
        old = self._playing_track_id
        self._playing_track_id = track_id
        for tid in (old, track_id):
            if tid is not None:
                row = self.row_for_track_id(tid)
                if row >= 0:
                    self.dataChanged.emit(
                        self.index(row, 0),
                        self.index(row, len(COLUMN_HEADERS) - 1),
                    )

    def update_favorite(self, track_id: int, is_fav: bool) -> None:
        for tr in self._all_tracks:
            if tr.id == track_id:
                tr.is_favorite = is_fav
        for r, tr in enumerate(self._visible_tracks):
            if tr.id == track_id:
                tr.is_favorite = is_fav
                self.dataChanged.emit(self.index(r, COL_FAV), self.index(r, COL_FAV))

    def _rebuild_visible(self, preserve_order: bool = False) -> None:
        self.beginResetModel()
        if self._search_query:
            q = self._search_query
            items = [
                t
                for t in self._all_tracks
                if q in t.title.lower() or q in t.artist.lower() or q in t.album.lower()
            ]
        else:
            items = list(self._all_tracks)

        if not preserve_order:
            key_fn = {
                "title": lambda t: (t.title.lower(), t.artist.lower()),
                "artist": lambda t: (t.artist.lower(), t.album.lower(), t.title.lower()),
                "album": lambda t: (t.album.lower(), t.title.lower()),
                "duration": lambda t: (t.duration_ms, t.title.lower()),
                "added": lambda t: (t.added_at, t.id),
            }.get(self._sort_key, lambda t: (t.added_at, t.id))
            items.sort(key=key_fn, reverse=self._sort_desc)

        self._visible_tracks = items
        self.endResetModel()

    def visible_tracks(self) -> list[TrackRecord]:
        return list(self._visible_tracks)

    def track_at(self, row: int) -> Optional[TrackRecord]:
        if 0 <= row < len(self._visible_tracks):
            return self._visible_tracks[row]
        return None

    def row_for_track_id(self, track_id: int) -> int:
        for idx, t in enumerate(self._visible_tracks):
            if t.id == track_id:
                return idx
        return -1

    def rowCount(self, parent: QModelIndex = QModelIndex()) -> int:
        return 0 if parent.isValid() else len(self._visible_tracks)

    def columnCount(self, parent: QModelIndex = QModelIndex()) -> int:
        return 0 if parent.isValid() else len(COLUMN_HEADERS)

    def headerData(
        self, section: int, orientation: Qt.Orientation, role: int = Qt.ItemDataRole.DisplayRole
    ) -> Any:
        if orientation == Qt.Orientation.Horizontal:
            if role == Qt.ItemDataRole.DisplayRole and 0 <= section < len(COLUMN_HEADERS):
                return COLUMN_HEADERS[section]
            if role == Qt.ItemDataRole.TextAlignmentRole:
                if section == COL_DURATION:
                    return int(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
                if section == COL_INDEX:
                    return int(Qt.AlignmentFlag.AlignCenter)
                return int(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter)
        return None

    def data(self, index: QModelIndex, role: int = Qt.ItemDataRole.DisplayRole) -> Any:
        if not index.isValid():
            return None
        row = index.row()
        if row < 0 or row >= len(self._visible_tracks):
            return None
        track = self._visible_tracks[row]
        col = index.column()

        if role == Qt.ItemDataRole.UserRole:
            return track
        if role == Qt.ItemDataRole.DisplayRole:
            if col == COL_INDEX:
                return str(row + 1)
            if col == COL_TITLE:
                return track.title
            if col == COL_ARTIST:
                return track.artist
            if col == COL_ALBUM:
                return track.album
            if col == COL_DURATION:
                return format_duration(track.duration_ms)
        return None


class TrackRowDelegate(QStyledItemDelegate):
    """Custom precision QPainter row renderer with cover thumbnails, active equalizer, and hearts."""

    def __init__(self, thumbs: _ThumbnailCache, parent: Optional[QWidget] = None) -> None:
        super().__init__(parent)
        self._thumbs = thumbs
        self._theme: ThemePalette = PALETTE
        self._accent = QColor(PALETTE.accent_default)
        self._playing_track_id: Optional[int] = None
        self._is_playing = False
        self._hovered_row = -1
        self._eq_phase = 0

        self._ui_font = QFont(UI_FONT_FAMILY, 10)
        self._title_font = QFont(UI_FONT_FAMILY, 10, QFont.Weight.DemiBold)
        self._mono_font = QFont(MONO_FONT_FAMILY, 8)
        self._badge_font = QFont(MONO_FONT_FAMILY, 7, QFont.Weight.DemiBold)

    def set_accent_color(self, color: QColor) -> None:
        self._accent = QColor(color)

    def apply_theme(self, theme: ThemePalette) -> None:
        self._theme = theme

    def set_playing_state(self, track_id: Optional[int], is_playing: bool) -> None:
        self._playing_track_id = track_id
        self._is_playing = is_playing

    def set_hovered_row(self, row: int) -> None:
        self._hovered_row = row

    def step_eq_phase(self) -> None:
        self._eq_phase = (self._eq_phase + 1) % 12

    def paint(
        self,
        painter: QPainter,
        option: QStyleOptionViewItem,
        index: QModelIndex,
    ) -> None:
        track: Optional[TrackRecord] = index.data(Qt.ItemDataRole.UserRole)
        if track is None:
            return

        painter.save()
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        painter.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform, True)

        rect = option.rect
        row = index.row()
        col = index.column()
        is_selected = bool(option.state & QStyle.StateFlag.State_Selected)
        is_hovered = row == self._hovered_row
        is_active = track.id == self._playing_track_id

        t = self._theme
        # Row background
        if is_selected:
            bg = QColor(t.bg_selected)
        elif is_hovered:
            bg = QColor(t.bg_elevated)
        else:
            bg = QColor(t.bg_primary)
        painter.fillRect(rect, bg)

        # Subtle bottom hairline divider
        painter.setPen(QPen(QColor(t.border_hairline), 1.0))
        painter.drawLine(rect.left(), rect.bottom(), rect.right(), rect.bottom())

        # Active row left vertical accent indicator in column 0
        if is_active and col == COL_INDEX:
            painter.fillRect(QRect(rect.left(), rect.top() + 8, 3, rect.height() - 16), self._accent)

        if col == COL_INDEX:
            if is_active and self._is_playing:
                # 3 crisp animated mini equalizer bars
                heights = (
                    0.35 + 0.55 * abs(((self._eq_phase + 0) % 6) - 3) / 3.0,
                    0.40 + 0.58 * abs(((self._eq_phase + 2) % 6) - 3) / 3.0,
                    0.30 + 0.62 * abs(((self._eq_phase + 4) % 6) - 3) / 3.0,
                )
                cx = rect.center().x()
                cy = rect.center().y() + 6
                painter.setPen(Qt.PenStyle.NoPen)
                painter.setBrush(self._accent)
                for b_idx, h_frac in enumerate(heights):
                    bx = cx - 6 + b_idx * 5
                    bh = int(round(h_frac * 13))
                    painter.drawRoundedRect(QRectF(bx, cy - bh, 3.0, bh), 1.0, 1.0)
            else:
                painter.setFont(self._mono_font)
                painter.setPen(self._accent if is_active else QColor(t.text_muted))
                painter.drawText(
                    rect.adjusted(4, 0, -4, 0),
                    Qt.AlignmentFlag.AlignCenter,
                    f"{row + 1:02d}",
                )

        elif col == COL_TITLE:
            # Cover thumbnail (36x36)
            thumb_rect = QRectF(rect.left() + 6.0, rect.top() + (rect.height() - 36.0) * 0.5, 36.0, 36.0)
            clip = QPainterPath()
            clip.addRoundedRect(thumb_rect, 4.0, 4.0)
            painter.save()
            painter.setClipPath(clip)
            painter.drawPixmap(thumb_rect.toRect(), self._thumbs.get(track.artwork_hash))
            painter.restore()
            painter.setPen(QPen(QColor(t.border_subtle), 0.8))
            painter.setBrush(Qt.BrushStyle.NoBrush)
            painter.drawRoundedRect(thumb_rect, 4.0, 4.0)

            # Codec tag right side of Title cell
            badge_text = track.codec[:5]
            painter.setFont(self._badge_font)
            fm_b = painter.fontMetrics()
            bw = fm_b.horizontalAdvance(badge_text) + 12
            bh = 17
            bx = rect.right() - bw - 10
            by = rect.top() + (rect.height() - bh) // 2

            text_left = int(thumb_rect.right()) + 12
            text_right = bx - 8

            painter.setFont(self._title_font)
            painter.setPen(self._accent if is_active else QColor(t.text_primary))
            title_rect = QRect(text_left, rect.top(), max(20, text_right - text_left), rect.height())
            elided_title = painter.fontMetrics().elidedText(
                track.title, Qt.TextElideMode.ElideRight, title_rect.width()
            )
            painter.drawText(title_rect, Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft, elided_title)

            # Codec pill
            painter.setFont(self._badge_font)
            painter.setPen(QPen(QColor(t.border_hairline), 1.0))
            painter.setBrush(QColor(t.bg_inset))
            painter.drawRoundedRect(QRectF(bx, by, bw, bh), 3.0, 3.0)
            painter.setPen(QColor(t.text_muted))
            painter.drawText(QRectF(bx, by, bw, bh), Qt.AlignmentFlag.AlignCenter, badge_text)

        elif col == COL_ARTIST:
            painter.setFont(self._ui_font)
            painter.setPen(QColor(t.text_secondary))
            txt_rect = rect.adjusted(8, 0, -8, 0)
            elided = painter.fontMetrics().elidedText(
                track.artist, Qt.TextElideMode.ElideRight, txt_rect.width()
            )
            painter.drawText(txt_rect, Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft, elided)

        elif col == COL_ALBUM:
            painter.setFont(self._ui_font)
            painter.setPen(QColor(t.text_muted))
            txt_rect = rect.adjusted(8, 0, -8, 0)
            elided = painter.fontMetrics().elidedText(
                track.album, Qt.TextElideMode.ElideRight, txt_rect.width()
            )
            painter.drawText(txt_rect, Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft, elided)

        elif col == COL_FAV:
            if track.is_favorite or is_hovered or is_selected:
                icon_name = "heart_filled" if track.is_favorite else "heart"
                col_hex = self._accent.name() if track.is_favorite else t.text_muted
                pm = draw_icon_pixmap(icon_name, size=14, color=col_hex)
                px = rect.left() + (rect.width() - 14) // 2
                py = rect.top() + (rect.height() - 14) // 2
                painter.drawPixmap(px, py, pm)

        elif col == COL_DURATION:
            painter.setFont(self._mono_font)
            painter.setPen(QColor(t.text_secondary if is_active else t.text_muted))
            painter.drawText(
                rect.adjusted(4, 0, -12, 0),
                Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignRight,
                format_duration(track.duration_ms),
            )

        painter.restore()


class _TrackTableView(QTableView):
    """Custom QTableView handling hover rows, inline favorite clicks, and Enter-to-play."""

    favorite_clicked = pyqtSignal(int)  # track_id
    play_requested = pyqtSignal(int)  # track_id

    def __init__(self, delegate: TrackRowDelegate, parent: Optional[QWidget] = None) -> None:
        super().__init__(parent)
        self._delegate = delegate
        self.setMouseTracking(True)

    def mouseMoveEvent(self, event: QMouseEvent) -> None:
        idx = self.indexAt(event.position().toPoint())
        row = idx.row() if idx.isValid() else -1
        if row != self._delegate._hovered_row:
            old = self._delegate._hovered_row
            self._delegate.set_hovered_row(row)
            self._repaint_row(old)
            self._repaint_row(row)
        super().mouseMoveEvent(event)

    def leaveEvent(self, event: object) -> None:
        old = self._delegate._hovered_row
        self._delegate.set_hovered_row(-1)
        self._repaint_row(old)
        super().leaveEvent(event)

    def mousePressEvent(self, event: QMouseEvent) -> None:
        if event.button() == Qt.MouseButton.LeftButton:
            idx = self.indexAt(event.position().toPoint())
            if idx.isValid() and idx.column() == COL_FAV:
                tr: Optional[TrackRecord] = idx.data(Qt.ItemDataRole.UserRole)
                if tr is not None:
                    self.favorite_clicked.emit(tr.id)
                    event.accept()
                    return
        super().mousePressEvent(event)

    def keyPressEvent(self, event: QKeyEvent) -> None:
        if event.key() in (Qt.Key.Key_Return, Qt.Key.Key_Enter):
            sel = self.selectionModel().currentIndex()
            if sel.isValid():
                tr: Optional[TrackRecord] = sel.data(Qt.ItemDataRole.UserRole)
                if tr is not None:
                    self.play_requested.emit(tr.id)
                    return
        super().keyPressEvent(event)

    def _repaint_row(self, row: int) -> None:
        if row < 0 or self.model() is None:
            return
        if row >= self.model().rowCount():
            return
        left = self.model().index(row, 0)
        right = self.model().index(row, self.model().columnCount() - 1)
        rect = self.visualRect(left) | self.visualRect(right)
        self.viewport().update(rect)


class MusicLibraryWidget(QWidget):
    """Central Music Library view with header, search, sort, track table, and drag-drop."""

    track_activated = pyqtSignal(int, list)  # track_id, current_visible_queue
    toggle_favorite_requested = pyqtSignal(int)
    add_to_playlist_requested = pyqtSignal(int, int)  # playlist_id, track_id
    create_playlist_with_track_requested = pyqtSignal(int)  # track_id
    remove_from_playlist_requested = pyqtSignal(int, int)  # playlist_id, track_id
    remove_from_library_requested = pyqtSignal(int)  # track_id
    add_files_clicked = pyqtSignal()
    add_folder_clicked = pyqtSignal()
    files_dropped = pyqtSignal(list)
    link_local_file_requested = pyqtSignal(int)  # track_id

    def __init__(self, parent: Optional[QWidget] = None) -> None:
        super().__init__(parent)
        self.setAcceptDrops(True)
        self._theme: ThemePalette = PALETTE
        self._accent = QColor(PALETTE.accent_default)
        self._view_key = "all"
        self._current_playlist_id: Optional[int] = None
        self._playlists: list[PlaylistRecord] = []
        self._playing_track_id: Optional[int] = None
        self._is_playing = False

        self._thumbs = _ThumbnailCache()
        self._model = TrackTableModel(self)
        self._delegate = TrackRowDelegate(self._thumbs, self)

        self._eq_timer = QTimer(self)
        self._eq_timer.setInterval(95)
        self._eq_timer.timeout.connect(self._on_eq_tick)

        self._build_ui()

    def _build_ui(self) -> None:
        root = QVBoxLayout(self)
        root.setContentsMargins(16, 14, 16, 10)
        root.setSpacing(10)

        # Header & Search Toolbar
        top_row = QHBoxLayout()
        top_row.setSpacing(10)

        title_col = QVBoxLayout()
        title_col.setSpacing(1)
        self._view_title_lbl = QLabel("All Tracks")
        self._view_title_lbl.setFont(QFont(UI_FONT_FAMILY, 16, QFont.Weight.DemiBold))
        self._view_title_lbl.setStyleSheet(f"color: {PALETTE.text_primary};")

        self._view_sub_lbl = QLabel("0 tracks")
        self._view_sub_lbl.setFont(QFont(MONO_FONT_FAMILY, 8))
        self._view_sub_lbl.setStyleSheet(f"color: {PALETTE.text_muted};")
        title_col.addWidget(self._view_title_lbl)
        title_col.addWidget(self._view_sub_lbl)

        # Search Input
        self._search_wrap = QFrame()
        self._search_wrap.setFixedHeight(34)
        self._search_wrap.setFixedWidth(260)
        self._search_wrap.setStyleSheet(
            f"QFrame {{ background: {PALETTE.bg_inset}; border: 1px solid {PALETTE.border_hairline}; "
            f"border-radius: 6px; }}"
        )
        sw_layout = QHBoxLayout(self._search_wrap)
        sw_layout.setContentsMargins(10, 0, 6, 0)
        sw_layout.setSpacing(6)

        self._s_icon = QLabel()
        self._s_icon.setFixedSize(14, 14)
        self._s_icon.setPixmap(draw_icon_pixmap("search", size=14, color=PALETTE.text_muted))
        self._s_icon.setStyleSheet("border: none; background: transparent;")

        self._search_input = QLineEdit()
        self._search_input.setPlaceholderText("Search tracks, artists, albums… (Ctrl+F)")
        self._search_input.setFont(QFont(UI_FONT_FAMILY, 9))
        self._search_input.setClearButtonEnabled(True)
        self._search_input.setStyleSheet(
            f"QLineEdit {{ background: transparent; border: none; color: {PALETTE.text_primary}; }}"
        )
        self._search_input.textChanged.connect(self._on_search_changed)

        sw_layout.addWidget(self._s_icon)
        sw_layout.addWidget(self._search_input, 1)

        # Sort Dropdown
        self._sort_combo = QComboBox()
        self._sort_combo.setFixedHeight(34)
        self._sort_combo.setCursor(Qt.CursorShape.PointingHandCursor)
        self._sort_combo.setFont(QFont(UI_FONT_FAMILY, 9))
        self._sort_combo.addItem("Sort: Recent", ("added", True))
        self._sort_combo.addItem("Sort: Title A–Z", ("title", False))
        self._sort_combo.addItem("Sort: Artist A–Z", ("artist", False))
        self._sort_combo.addItem("Sort: Album A–Z", ("album", False))
        self._sort_combo.addItem("Sort: Duration", ("duration", True))
        self._sort_combo.currentIndexChanged.connect(self._on_sort_combo_changed)

        top_row.addLayout(title_col, 1)
        top_row.addWidget(self._search_wrap)
        top_row.addWidget(self._sort_combo)
        root.addLayout(top_row)

        # Stacked View: Table vs Clean Empty State
        self._stack = QStackedWidget()

        self._table = _TrackTableView(self._delegate, self)
        self._table.setModel(self._model)
        self._table.setItemDelegate(self._delegate)
        self._table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self._table.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        self._table.setShowGrid(False)
        self._table.setAlternatingRowColors(False)
        self._table.verticalHeader().setVisible(False)
        self._table.verticalHeader().setDefaultSectionSize(50)
        self._table.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self._table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self._table.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)

        hdr = self._table.horizontalHeader()
        hdr.setHighlightSections(False)
        hdr.setDefaultAlignment(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter)
        hdr.setSectionResizeMode(COL_INDEX, QHeaderView.ResizeMode.Fixed)
        hdr.setSectionResizeMode(COL_TITLE, QHeaderView.ResizeMode.Stretch)
        hdr.setSectionResizeMode(COL_ARTIST, QHeaderView.ResizeMode.Interactive)
        hdr.setSectionResizeMode(COL_ALBUM, QHeaderView.ResizeMode.Interactive)
        hdr.setSectionResizeMode(COL_FAV, QHeaderView.ResizeMode.Fixed)
        hdr.setSectionResizeMode(COL_DURATION, QHeaderView.ResizeMode.Fixed)
        self._table.setColumnWidth(COL_INDEX, 42)
        self._table.setColumnWidth(COL_ARTIST, 170)
        self._table.setColumnWidth(COL_ALBUM, 170)
        self._table.setColumnWidth(COL_FAV, 36)
        self._table.setColumnWidth(COL_DURATION, 68)
        hdr.sectionClicked.connect(self._on_header_clicked)

        self._table.doubleClicked.connect(self._on_double_clicked)
        self._table.favorite_clicked.connect(self.toggle_favorite_requested)
        self._table.play_requested.connect(self._emit_play_track_id)
        self._table.customContextMenuRequested.connect(self._open_context_menu)

        # Empty State Panel
        self._empty_panel = QFrame()
        self._empty_panel.setStyleSheet(
            f"QFrame {{ background: {PALETTE.bg_inset}; border: 1px dashed {PALETTE.border_subtle}; "
            f"border-radius: 8px; }}"
        )
        ep_layout = QVBoxLayout(self._empty_panel)
        ep_layout.setAlignment(Qt.AlignmentFlag.AlignCenter)
        ep_layout.setSpacing(10)

        self._ep_icon = QLabel()
        self._ep_icon.setFixedSize(40, 40)
        self._ep_icon.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self._ep_icon.setPixmap(draw_icon_pixmap("note", size=34, color=PALETTE.text_muted))
        self._ep_icon.setStyleSheet("border: none; background: transparent;")

        self._empty_title = QLabel("Your Library Is Empty")
        self._empty_title.setFont(QFont(UI_FONT_FAMILY, 13, QFont.Weight.DemiBold))
        self._empty_title.setStyleSheet(f"color: {PALETTE.text_primary}; border: none;")
        self._empty_title.setAlignment(Qt.AlignmentFlag.AlignCenter)

        self._empty_sub = QLabel(
            "Drag and drop MP3, WAV, FLAC, OGG, or M4A files here — or import a folder."
        )
        self._empty_sub.setFont(QFont(UI_FONT_FAMILY, 9))
        self._empty_sub.setStyleSheet(f"color: {PALETTE.text_muted}; border: none;")
        self._empty_sub.setAlignment(Qt.AlignmentFlag.AlignCenter)

        btn_row = QHBoxLayout()
        btn_row.setSpacing(10)
        btn_row.setAlignment(Qt.AlignmentFlag.AlignCenter)

        self._empty_add_files = QPushButton("  Add Files")
        self._empty_add_files.setIcon(get_icon("file_add", size=15, color="#090A0C"))
        self._empty_add_files.setCursor(Qt.CursorShape.PointingHandCursor)
        self._empty_add_files.setFixedHeight(34)
        self._empty_add_files.clicked.connect(self.add_files_clicked)

        self._empty_add_folder = QPushButton("  Add Folder")
        self._empty_add_folder.setIcon(get_icon("folder_add", size=15, color=PALETTE.text_primary))
        self._empty_add_folder.setCursor(Qt.CursorShape.PointingHandCursor)
        self._empty_add_folder.setFixedHeight(34)
        self._empty_add_folder.setObjectName("SecondaryButton")
        self._empty_add_folder.clicked.connect(self.add_folder_clicked)

        btn_row.addWidget(self._empty_add_files)
        btn_row.addWidget(self._empty_add_folder)

        ep_layout.addWidget(self._ep_icon)
        ep_layout.addWidget(self._empty_title)
        ep_layout.addWidget(self._empty_sub)
        ep_layout.addLayout(btn_row)

        self._stack.addWidget(self._table)
        self._stack.addWidget(self._empty_panel)
        root.addWidget(self._stack, 1)

        # Drag-drop highlight overlay label
        self._drop_banner = QLabel("DROP AUDIO FILES OR FOLDERS TO IMPORT INTO ARC", self)
        self._drop_banner.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self._drop_banner.setFont(QFont(MONO_FONT_FAMILY, 10, QFont.Weight.DemiBold))
        self._drop_banner.setVisible(False)

        self._refresh_accent_styles()

    def resizeEvent(self, event: object) -> None:
        super().resizeEvent(event)
        self._drop_banner.setGeometry(16, 62, max(100, self.width() - 32), max(80, self.height() - 74))

    def focus_search(self) -> None:
        self._search_input.setFocus()
        self._search_input.selectAll()

    def search_has_focus(self) -> bool:
        return self._search_input.hasFocus()

    def set_playlists(self, playlists: list[PlaylistRecord]) -> None:
        self._playlists = list(playlists)

    def set_view(
        self,
        view_key: str,
        title: str,
        tracks: list[TrackRecord],
        playlist_id: Optional[int] = None,
        animate: bool = True,
    ) -> None:
        changed_view = view_key != self._view_key
        self._view_key = view_key
        self._current_playlist_id = playlist_id
        self._view_title_lbl.setText(title)

        preserve = view_key == "recent" or playlist_id is not None
        self._model.set_tracks(tracks, preserve_order=preserve)
        self._update_stack_and_count()

        if animate and changed_view:
            fade_in_widget(self._stack, duration_ms=145)

    def update_favorite_state(self, track_id: int, is_favorite: bool) -> None:
        self._model.update_favorite(track_id, is_favorite)

    def set_playing_track(self, track_id: Optional[int], is_playing: bool) -> None:
        self._playing_track_id = track_id
        self._is_playing = is_playing
        self._model.set_playing_track_id(track_id)
        self._delegate.set_playing_state(track_id, is_playing)
        if track_id is not None and is_playing:
            if not self._eq_timer.isActive():
                self._eq_timer.start()
        else:
            self._eq_timer.stop()
        self._table.viewport().update()

    def visible_tracks(self) -> list[TrackRecord]:
        return self._model.visible_tracks()

    def set_accent_color(self, color: QColor) -> None:
        self._accent = QColor(color)
        self._thumbs.set_accent_color(self._accent)
        self._delegate.set_accent_color(self._accent)
        self._refresh_accent_styles()
        self._table.viewport().update()

    def _refresh_accent_styles(self) -> None:
        accent_hex = self._accent.name()
        t = self._theme
        self._empty_add_files.setStyleSheet(
            f"QPushButton {{ background: {accent_hex}; color: {t.text_on_accent}; border: none; "
            f"border-radius: 6px; padding: 0 16px; font-weight: 600; }}"
        )
        self._empty_add_files.setIcon(get_icon("file_add", size=15, color=t.text_on_accent))
        bg_rgba = "rgba(243, 244, 246, 235)" if t.is_light else "rgba(9, 10, 12, 225)"
        self._drop_banner.setStyleSheet(
            f"background-color: {bg_rgba}; color: {accent_hex}; "
            f"border: 2px dashed {accent_hex}; border-radius: 8px; letter-spacing: 1.4px;"
        )

    def apply_theme(self, theme: ThemePalette) -> None:
        self._theme = theme
        self._thumbs.apply_theme(theme)
        self._delegate.apply_theme(theme)
        self._view_title_lbl.setStyleSheet(f"color: {theme.text_primary};")
        self._view_sub_lbl.setStyleSheet(f"color: {theme.text_muted};")
        self._search_wrap.setStyleSheet(
            f"QFrame {{ background: {theme.bg_inset}; border: 1px solid {theme.border_hairline}; "
            f"border-radius: 6px; }}"
        )
        self._s_icon.setPixmap(draw_icon_pixmap("search", size=14, color=theme.text_muted))
        self._search_input.setStyleSheet(
            f"QLineEdit {{ background: transparent; border: none; color: {theme.text_primary}; }}"
        )
        self._empty_panel.setStyleSheet(
            f"QFrame {{ background: {theme.bg_inset}; border: 1px dashed {theme.border_subtle}; "
            f"border-radius: 8px; }}"
        )
        self._ep_icon.setPixmap(draw_icon_pixmap("note", size=34, color=theme.text_muted))
        self._empty_title.setStyleSheet(f"color: {theme.text_primary}; border: none;")
        self._empty_sub.setStyleSheet(f"color: {theme.text_muted}; border: none;")
        self._empty_add_folder.setIcon(get_icon("folder_add", size=15, color=theme.text_primary))
        self._refresh_accent_styles()
        self._table.viewport().update()

    def _on_eq_tick(self) -> None:
        self._delegate.step_eq_phase()
        if self._playing_track_id is not None:
            row = self._model.row_for_track_id(self._playing_track_id)
            if row >= 0:
                idx = self._model.index(row, COL_INDEX)
                self._table.viewport().update(self._table.visualRect(idx))

    def _on_search_changed(self, text: str) -> None:
        self._model.set_search_query(text)
        self._update_stack_and_count()

    def _on_sort_combo_changed(self, _index: int) -> None:
        data = self._sort_combo.currentData()
        if data:
            key, desc = data
            self._model.set_sort(key, descending=desc)
            self._update_stack_and_count()

    def _on_header_clicked(self, section: int) -> None:
        key_map = {
            COL_INDEX: "added",
            COL_TITLE: "title",
            COL_ARTIST: "artist",
            COL_ALBUM: "album",
            COL_DURATION: "duration",
        }
        key = key_map.get(section)
        if key:
            self._model.set_sort(key)
            self._update_stack_and_count()

    def _update_stack_and_count(self) -> None:
        count = self._model.rowCount()
        noun = "track" if count == 1 else "tracks"
        query = self._search_input.text().strip()
        if query:
            self._view_sub_lbl.setText(f"{count} {noun} matching \"{query}\"")
        else:
            self._view_sub_lbl.setText(f"{count} {noun}")

        if count == 0:
            if query:
                self._empty_title.setText("No Matching Tracks")
                self._empty_sub.setText(f"Nothing matched \"{query}\". Try clearing the search filter.")
                self._empty_add_files.setVisible(False)
                self._empty_add_folder.setVisible(False)
            elif self._view_key == "favorites":
                self._empty_title.setText("No Favorite Tracks Yet")
                self._empty_sub.setText("Click the heart icon on any track or in Now Playing to bookmark it.")
                self._empty_add_files.setVisible(False)
                self._empty_add_folder.setVisible(False)
            elif self._view_key == "recent":
                self._empty_title.setText("No Listening History Yet")
                self._empty_sub.setText("Play any track from your library and it will appear here.")
                self._empty_add_files.setVisible(False)
                self._empty_add_folder.setVisible(False)
            elif self._current_playlist_id is not None:
                self._empty_title.setText("Playlist Is Empty")
                self._empty_sub.setText("Right-click any track to add it here, or drop audio files directly.")
                self._empty_add_files.setVisible(True)
                self._empty_add_folder.setVisible(True)
            else:
                self._empty_title.setText("Your Library Is Empty")
                self._empty_sub.setText(
                    "Drag and drop MP3, WAV, FLAC, OGG, or M4A files here — or import a folder."
                )
                self._empty_add_files.setVisible(True)
                self._empty_add_folder.setVisible(True)
            self._stack.setCurrentIndex(1)
        else:
            self._stack.setCurrentIndex(0)

    def _on_double_clicked(self, index: QModelIndex) -> None:
        if not index.isValid() or index.column() == COL_FAV:
            return
        track = self._model.track_at(index.row())
        if track is not None:
            self._emit_play_track_id(track.id)

    def _emit_play_track_id(self, track_id: int) -> None:
        self.track_activated.emit(track_id, self._model.visible_tracks())

    def _open_context_menu(self, pos: QPoint) -> None:
        idx = self._table.indexAt(pos)
        if not idx.isValid():
            return
        track = self._model.track_at(idx.row())
        if track is None:
            return

        menu = QMenu(self)
        play_act = menu.addAction("Play Now")
        fav_label = "Remove from Favorites" if track.is_favorite else "Add to Favorites"
        fav_act = menu.addAction(fav_label)
        menu.addSeparator()

        pl_menu = menu.addMenu("Add to Playlist")
        pl_actions: dict[object, int] = {}
        for pl in self._playlists:
            act = pl_menu.addAction(pl.name)
            pl_actions[act] = pl.id
        if self._playlists:
            pl_menu.addSeparator()
        new_pl_act = pl_menu.addAction("+ New Playlist...")

        remove_pl_act = None
        if self._current_playlist_id is not None:
            remove_pl_act = menu.addAction("Remove from This Playlist")

        menu.addSeparator()
        link_act = None
        open_url_act = None
        reveal_act = None
        if track.is_remote:
            link_act = menu.addAction("Link Local Audio File...")
            if track.source_url:
                open_url_act = menu.addAction("Open Track Link in Browser")
        else:
            reveal_act = menu.addAction("Show File in Explorer")
        remove_lib_act = menu.addAction("Remove from Library")

        chosen = menu.exec(self._table.viewport().mapToGlobal(pos))
        if chosen is None:
            return
        if chosen == play_act:
            self._emit_play_track_id(track.id)
        elif chosen == fav_act:
            self.toggle_favorite_requested.emit(track.id)
        elif chosen in pl_actions:
            self.add_to_playlist_requested.emit(pl_actions[chosen], track.id)
        elif chosen == new_pl_act:
            self.create_playlist_with_track_requested.emit(track.id)
        elif remove_pl_act is not None and chosen == remove_pl_act and self._current_playlist_id is not None:
            self.remove_from_playlist_requested.emit(self._current_playlist_id, track.id)
        elif link_act is not None and chosen == link_act:
            self.link_local_file_requested.emit(track.id)
        elif open_url_act is not None and chosen == open_url_act:
            QDesktopServices.openUrl(QUrl(track.source_url))
        elif reveal_act is not None and chosen == reveal_act:
            self._reveal_in_explorer(track.file_path)
        elif chosen == remove_lib_act:
            self.remove_from_library_requested.emit(track.id)

    @staticmethod
    def _reveal_in_explorer(file_path: str) -> None:
        path = Path(file_path)
        if os.name == "nt" and path.exists():
            subprocess.Popen(["explorer", "/select,", str(path)])

    def dragEnterEvent(self, event: QDragEnterEvent) -> None:
        if event.mimeData().hasUrls():
            event.acceptProposedAction()
            self._drop_banner.setVisible(True)
            self._drop_banner.raise_()
        else:
            super().dragEnterEvent(event)

    def dragLeaveEvent(self, event: object) -> None:
        self._drop_banner.setVisible(False)
        super().dragLeaveEvent(event)

    def dropEvent(self, event: QDropEvent) -> None:
        self._drop_banner.setVisible(False)
        if event.mimeData().hasUrls():
            paths = [u.toLocalFile() for u in event.mimeData().urls() if u.isLocalFile()]
            if paths:
                self.files_dropped.emit(paths)
                event.acceptProposedAction()
                return
        super().dropEvent(event)
