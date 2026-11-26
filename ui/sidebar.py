"""Left navigation sidebar for ARC library views, playlists, and file importing."""

from __future__ import annotations

from typing import Optional

from PyQt6.QtCore import Qt, pyqtSignal
from PyQt6.QtGui import QColor, QDragEnterEvent, QDropEvent, QFont
from PyQt6.QtWidgets import (
    QFrame,
    QHBoxLayout,
    QLabel,
    QMenu,
    QPushButton,
    QScrollArea,
    QVBoxLayout,
    QWidget,
)

from config import MONO_FONT_FAMILY, PALETTE, ThemePalette, UI_FONT_FAMILY
from core.database import PlaylistRecord
from ui.animations import format_total_duration
from ui.icons import draw_icon_pixmap, get_icon, load_arc_wordmark_pixmap


class _NavButton(QPushButton):
    """Flat crisp navigation button with left active accent bar and right count badge."""

    files_dropped_on_playlist = pyqtSignal(int, list)  # playlist_id, paths

    def __init__(
        self,
        key: str,
        label: str,
        icon_name: str,
        playlist_id: Optional[int] = None,
        parent: Optional[QWidget] = None,
    ) -> None:
        super().__init__(parent)
        self.nav_key = key
        self.icon_name = icon_name
        self.playlist_id = playlist_id
        self._active = False
        self._theme: ThemePalette = PALETTE
        self._accent = QColor(PALETTE.accent_default)

        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setFixedHeight(34)
        self.setCheckable(True)
        if playlist_id is not None:
            self.setAcceptDrops(True)

        layout = QHBoxLayout(self)
        layout.setContentsMargins(10, 0, 10, 0)
        layout.setSpacing(9)

        self._indicator = QWidget()
        self._indicator.setFixedSize(3, 16)

        self._icon_lbl = QLabel()
        self._icon_lbl.setFixedSize(16, 16)

        self._text_lbl = QLabel(label)
        self._text_lbl.setFont(QFont(UI_FONT_FAMILY, 10, QFont.Weight.Medium))

        self._count_lbl = QLabel("")
        self._count_lbl.setFont(QFont(MONO_FONT_FAMILY, 8))

        layout.addWidget(self._indicator)
        layout.addWidget(self._icon_lbl)
        layout.addWidget(self._text_lbl, 1)
        layout.addWidget(self._count_lbl)

        self._refresh_style()

    def set_count(self, count: Optional[int]) -> None:
        self._count_lbl.setText("" if count is None else str(count))

    def set_active(self, active: bool) -> None:
        self._active = active
        self.setChecked(active)
        self._refresh_style()

    def set_accent_color(self, color: QColor) -> None:
        self._accent = QColor(color)
        self._refresh_style()

    def apply_theme(self, theme: ThemePalette) -> None:
        self._theme = theme
        self._refresh_style()

    def _refresh_style(self) -> None:
        accent_hex = self._accent.name()
        t = self._theme
        if self._active:
            self.setStyleSheet(
                f"QPushButton {{ background: {t.bg_selected}; border: none; border-radius: 5px; }}"
            )
            self._indicator.setStyleSheet(f"background: {accent_hex}; border-radius: 1px;")
            self._text_lbl.setStyleSheet(f"color: {t.text_primary}; background: transparent;")
            self._count_lbl.setStyleSheet(f"color: {accent_hex}; background: transparent;")
            self._icon_lbl.setPixmap(draw_icon_pixmap(self.icon_name, size=15, color=accent_hex))
        else:
            self.setStyleSheet(
                f"QPushButton {{ background: transparent; border: none; border-radius: 5px; }}"
                f"QPushButton:hover {{ background: {t.bg_elevated}; }}"
            )
            self._indicator.setStyleSheet("background: transparent;")
            self._text_lbl.setStyleSheet(f"color: {t.text_secondary}; background: transparent;")
            self._count_lbl.setStyleSheet(f"color: {t.text_muted}; background: transparent;")
            self._icon_lbl.setPixmap(
                draw_icon_pixmap(self.icon_name, size=15, color=t.text_secondary)
            )

    def dragEnterEvent(self, event: QDragEnterEvent) -> None:
        if self.playlist_id is not None and event.mimeData().hasUrls():
            event.acceptProposedAction()
            self.setStyleSheet(
                f"QPushButton {{ background: {PALETTE.bg_hover}; border: 1px dashed {self._accent.name()}; border-radius: 5px; }}"
            )
        else:
            super().dragEnterEvent(event)

    def dragLeaveEvent(self, event: object) -> None:
        self._refresh_style()
        super().dragLeaveEvent(event)

    def dropEvent(self, event: QDropEvent) -> None:
        self._refresh_style()
        if self.playlist_id is not None and event.mimeData().hasUrls():
            paths = [u.toLocalFile() for u in event.mimeData().urls() if u.isLocalFile()]
            if paths:
                self.files_dropped_on_playlist.emit(self.playlist_id, paths)
                event.acceptProposedAction()
                return
        super().dropEvent(event)


class SidebarWidget(QFrame):
    """Left navigation rail with ARC brand identity, views, playlists, and library stats."""

    nav_selected = pyqtSignal(str)  # 'all', 'recent', 'favorites', or 'playlist:<id>'
    add_files_clicked = pyqtSignal()
    add_folder_clicked = pyqtSignal()
    import_url_clicked = pyqtSignal()
    create_playlist_clicked = pyqtSignal()
    rename_playlist_clicked = pyqtSignal(int, str)
    delete_playlist_clicked = pyqtSignal(int, str)
    files_dropped_on_playlist = pyqtSignal(int, list)

    def __init__(self, parent: Optional[QWidget] = None) -> None:
        super().__init__(parent)
        self.setObjectName("SidebarPanel")
        self.setFixedWidth(234)
        self._theme: ThemePalette = PALETTE
        self._accent = QColor(PALETTE.accent_default)
        self._active_key = "all"
        self._nav_buttons: dict[str, _NavButton] = {}
        self._playlist_buttons: dict[int, _NavButton] = {}

        self._build_ui()

    def _build_ui(self) -> None:
        root = QVBoxLayout(self)
        root.setContentsMargins(14, 16, 14, 14)
        root.setSpacing(14)

        # ARC Brand Header (uses user's arc_logo.png when present)
        self._brand_plate = QFrame()
        self._brand_plate.setStyleSheet("background: transparent; border: none;")
        brand_plate_lay = QHBoxLayout(self._brand_plate)
        brand_plate_lay.setContentsMargins(6, 6, 6, 6)
        brand_plate_lay.setSpacing(10)

        wordmark = load_arc_wordmark_pixmap(target_width=176, dpr=2.0, accent=self._accent)
        self._has_wordmark = wordmark is not None
        self._logo_lbl = QLabel()
        self._name_lbl = QLabel("ARC")
        self._sub_lbl = QLabel("ALL RESOURCES CONNECTED")

        if wordmark is not None:
            self._logo_lbl.setPixmap(wordmark)
            self._logo_lbl.setAlignment(Qt.AlignmentFlag.AlignCenter)
            self._name_lbl.setVisible(False)
            self._sub_lbl.setVisible(False)
            brand_plate_lay.addWidget(self._logo_lbl, 1)
        else:
            self._logo_lbl.setFixedSize(28, 28)
            self._logo_lbl.setPixmap(
                draw_icon_pixmap("arc", size=26, color=self._accent.name(), stroke_width=2.0)
            )
            brand_text = QVBoxLayout()
            brand_text.setContentsMargins(0, 0, 0, 0)
            brand_text.setSpacing(0)
            self._name_lbl.setFont(QFont(UI_FONT_FAMILY, 13, QFont.Weight.Bold))
            self._name_lbl.setStyleSheet(f"color: {PALETTE.text_primary}; letter-spacing: 2.2px;")
            self._sub_lbl.setFont(QFont(MONO_FONT_FAMILY, 7))
            self._sub_lbl.setStyleSheet(f"color: {PALETTE.text_muted}; letter-spacing: 0.8px;")
            brand_text.addWidget(self._name_lbl)
            brand_text.addWidget(self._sub_lbl)
            brand_plate_lay.addWidget(self._logo_lbl)
            brand_plate_lay.addLayout(brand_text, 1)

        root.addWidget(self._brand_plate)

        # Thin hairline divider
        self._div1 = QFrame()
        self._div1.setFrameShape(QFrame.Shape.HLine)
        self._div1.setStyleSheet(f"background: {PALETTE.border_hairline}; max-height: 1px; border: none;")
        root.addWidget(self._div1)

        # LIBRARY Section
        self._lib_hdr = QLabel("LIBRARY")
        self._lib_hdr.setFont(QFont(MONO_FONT_FAMILY, 8, QFont.Weight.DemiBold))
        self._lib_hdr.setStyleSheet(f"color: {PALETTE.text_muted}; letter-spacing: 1.4px; padding-left: 6px;")
        root.addWidget(self._lib_hdr)

        lib_group = QVBoxLayout()
        lib_group.setSpacing(3)
        for key, title, icon in (
            ("all", "All Tracks", "library"),
            ("recent", "Recently Played", "history"),
            ("favorites", "Favorites", "heart"),
        ):
            btn = _NavButton(key, title, icon, parent=self)
            btn.clicked.connect(lambda _c=False, k=key: self.select_nav(k))
            lib_group.addWidget(btn)
            self._nav_buttons[key] = btn
        root.addLayout(lib_group)

        # PLAYLISTS Section Header
        pl_hdr_row = QHBoxLayout()
        pl_hdr_row.setContentsMargins(6, 6, 2, 0)
        self._pl_hdr = QLabel("PLAYLISTS")
        self._pl_hdr.setFont(QFont(MONO_FONT_FAMILY, 8, QFont.Weight.DemiBold))
        self._pl_hdr.setStyleSheet(f"color: {PALETTE.text_muted}; letter-spacing: 1.4px;")

        self._new_pl_btn = QPushButton()
        self._new_pl_btn.setToolTip("Create New Playlist")
        self._new_pl_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self._new_pl_btn.setFixedSize(22, 22)
        self._new_pl_btn.setIcon(get_icon("plus", size=14, color=PALETTE.text_secondary))
        self._new_pl_btn.setStyleSheet(
            f"QPushButton {{ background: transparent; border-radius: 4px; border: none; }}"
            f"QPushButton:hover {{ background: {PALETTE.bg_hover}; }}"
        )
        self._new_pl_btn.clicked.connect(self.create_playlist_clicked)

        pl_hdr_row.addWidget(self._pl_hdr)
        pl_hdr_row.addStretch(1)
        pl_hdr_row.addWidget(self._new_pl_btn)
        root.addLayout(pl_hdr_row)

        # Scrollable Playlist List
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.Shape.NoFrame)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        scroll.setStyleSheet("QScrollArea { background: transparent; }")

        self._pl_container = QWidget()
        self._pl_container.setStyleSheet("background: transparent;")
        self._pl_layout = QVBoxLayout(self._pl_container)
        self._pl_layout.setContentsMargins(0, 0, 0, 0)
        self._pl_layout.setSpacing(3)
        self._pl_layout.addStretch(1)

        scroll.setWidget(self._pl_container)
        root.addWidget(scroll, 1)

        # Import Actions
        self._div2 = QFrame()
        self._div2.setFrameShape(QFrame.Shape.HLine)
        self._div2.setStyleSheet(f"background: {PALETTE.border_hairline}; max-height: 1px; border: none;")
        root.addWidget(self._div2)

        actions_col = QVBoxLayout()
        actions_col.setSpacing(6)

        self._add_files_btn = QPushButton("  Add Music Files")
        self._add_files_btn.setIcon(get_icon("file_add", size=15, color=PALETTE.text_primary))
        self._add_files_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self._add_files_btn.setFixedHeight(33)
        self._add_files_btn.setObjectName("SidebarActionBtn")
        self._add_files_btn.clicked.connect(self.add_files_clicked)

        self._add_folder_btn = QPushButton("  Add Music Folder")
        self._add_folder_btn.setIcon(get_icon("folder_add", size=15, color=PALETTE.text_secondary))
        self._add_folder_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self._add_folder_btn.setFixedHeight(33)
        self._add_folder_btn.setObjectName("SidebarSecondaryBtn")
        self._add_folder_btn.clicked.connect(self.add_folder_clicked)

        self._import_url_btn = QPushButton("  Import Playlist URL")
        self._import_url_btn.setIcon(get_icon("link", size=15, color=self._accent.name()))
        self._import_url_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self._import_url_btn.setFixedHeight(33)
        self._import_url_btn.setObjectName("SidebarSecondaryBtn")
        self._import_url_btn.clicked.connect(self.import_url_clicked)

        actions_col.addWidget(self._add_files_btn)
        actions_col.addWidget(self._add_folder_btn)
        actions_col.addWidget(self._import_url_btn)
        root.addLayout(actions_col)

        # Library Footer Count
        self._stats_lbl = QLabel("0 TRACKS · 0m 00s")
        self._stats_lbl.setFont(QFont(MONO_FONT_FAMILY, 8))
        self._stats_lbl.setStyleSheet(f"color: {PALETTE.text_muted}; padding: 2px 4px;")
        root.addWidget(self._stats_lbl)

        self._nav_buttons["all"].set_active(True)

    def select_nav(self, key: str, emit_signal: bool = True) -> None:
        self._active_key = key
        for k, btn in self._nav_buttons.items():
            btn.set_active(k == key)
        if emit_signal:
            self.nav_selected.emit(key)

    def active_nav(self) -> str:
        return self._active_key

    def set_playlists(self, playlists: list[PlaylistRecord]) -> None:
        # Remove old playlist buttons
        for pid, btn in list(self._playlist_buttons.items()):
            nav_key = f"playlist:{pid}"
            self._nav_buttons.pop(nav_key, None)
            self._pl_layout.removeWidget(btn)
            btn.deleteLater()
        self._playlist_buttons.clear()

        # Insert before trailing stretch
        for pl in playlists:
            key = f"playlist:{pl.id}"
            btn = _NavButton(key, pl.name, "playlist", playlist_id=pl.id, parent=self._pl_container)
            btn.set_count(pl.track_count)
            btn.apply_theme(self._theme)
            btn.set_accent_color(self._accent)
            btn.set_active(key == self._active_key)
            btn.clicked.connect(lambda _c=False, k=key: self.select_nav(k))
            btn.files_dropped_on_playlist.connect(self.files_dropped_on_playlist)
            btn.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
            btn.customContextMenuRequested.connect(
                lambda pos, b=btn, p=pl: self._open_playlist_menu(b, p, pos)
            )
            self._pl_layout.insertWidget(self._pl_layout.count() - 1, btn)
            self._playlist_buttons[pl.id] = btn
            self._nav_buttons[key] = btn

    def _open_playlist_menu(self, btn: _NavButton, pl: PlaylistRecord, pos: object) -> None:
        menu = QMenu(self)
        rename_act = menu.addAction("Rename Playlist")
        delete_act = menu.addAction("Delete Playlist")
        chosen = menu.exec(btn.mapToGlobal(pos))
        if chosen == rename_act:
            self.rename_playlist_clicked.emit(pl.id, pl.name)
        elif chosen == delete_act:
            self.delete_playlist_clicked.emit(pl.id, pl.name)

    def update_counts(
        self,
        all_count: int,
        recent_count: int,
        fav_count: int,
        total_duration_ms: int,
    ) -> None:
        self._nav_buttons["all"].set_count(all_count)
        self._nav_buttons["recent"].set_count(recent_count)
        self._nav_buttons["favorites"].set_count(fav_count)
        noun = "TRACK" if all_count == 1 else "TRACKS"
        self._stats_lbl.setText(f"{all_count} {noun} · {format_total_duration(total_duration_ms)}")

    def set_accent_color(self, color: QColor) -> None:
        self._accent = QColor(color)
        if self._has_wordmark:
            wordmark = load_arc_wordmark_pixmap(target_width=176, dpr=2.0, accent=self._accent)
            if wordmark is not None:
                self._logo_lbl.setPixmap(wordmark)
        else:
            self._logo_lbl.setPixmap(
                draw_icon_pixmap("arc", size=26, color=self._accent.name(), stroke_width=2.0)
            )
        self._import_url_btn.setIcon(get_icon("link", size=15, color=self._accent.name()))
        for btn in self._nav_buttons.values():
            btn.set_accent_color(self._accent)

    def apply_theme(self, theme: ThemePalette) -> None:
        self._theme = theme
        if self._has_wordmark and theme.is_light:
            # Matte dark chassis plate so metallic orange ARC wordmark stays razor-crisp on light theme
            self._brand_plate.setStyleSheet(
                f"background: #121417; border: 1px solid {theme.border_hairline}; border-radius: 7px;"
            )
        else:
            self._brand_plate.setStyleSheet("background: transparent; border: none;")
        self._name_lbl.setStyleSheet(f"color: {theme.text_primary}; letter-spacing: 2.2px;")
        self._sub_lbl.setStyleSheet(f"color: {theme.text_muted}; letter-spacing: 0.8px;")
        self._div1.setStyleSheet(f"background: {theme.border_hairline}; max-height: 1px; border: none;")
        self._div2.setStyleSheet(f"background: {theme.border_hairline}; max-height: 1px; border: none;")
        self._lib_hdr.setStyleSheet(
            f"color: {theme.text_muted}; letter-spacing: 1.4px; padding-left: 6px;"
        )
        self._pl_hdr.setStyleSheet(f"color: {theme.text_muted}; letter-spacing: 1.4px;")
        self._stats_lbl.setStyleSheet(f"color: {theme.text_muted}; padding: 2px 4px;")
        self._new_pl_btn.setIcon(get_icon("plus", size=14, color=theme.text_secondary))
        self._new_pl_btn.setStyleSheet(
            f"QPushButton {{ background: transparent; border-radius: 4px; border: none; }}"
            f"QPushButton:hover {{ background: {theme.bg_hover}; }}"
        )
        self._add_files_btn.setIcon(get_icon("file_add", size=15, color=theme.text_primary))
        self._add_folder_btn.setIcon(get_icon("folder_add", size=15, color=theme.text_secondary))
        self._import_url_btn.setIcon(get_icon("link", size=15, color=self._accent.name()))
        for btn in self._nav_buttons.values():
            btn.apply_theme(theme)
