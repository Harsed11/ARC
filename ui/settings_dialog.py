"""Preferences & Live Theme Switcher dialog for ARC."""

from __future__ import annotations

from pathlib import Path
from typing import Optional

from PyQt6.QtCore import QRectF, Qt, pyqtSignal
from PyQt6.QtGui import QColor, QFont, QPainter, QPen
from PyQt6.QtMultimedia import QMediaDevices
from PyQt6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QDialog,
    QFrame,
    QGridLayout,
    QHBoxLayout,
    QLabel,
    QListWidget,
    QListWidgetItem,
    QPushButton,
    QStackedWidget,
    QVBoxLayout,
    QWidget,
)

from config import (
    APP_VERSION,
    ARTWORK_CACHE_DIR,
    MONO_FONT_FAMILY,
    PALETTE,
    THEMES,
    ThemePalette,
    UI_FONT_FAMILY,
    WAVEFORM_CACHE_DIR,
)
from ui.icons import get_icon


def _dir_size_mb(path: Path) -> tuple[int, float]:
    if not path.exists():
        return 0, 0.0
    total = 0
    count = 0
    for f in path.iterdir():
        if f.is_file():
            count += 1
            try:
                total += f.stat().st_size
            except OSError:
                pass
    return count, total / (1024.0 * 1024.0)


class _ThemeSwatchCard(QPushButton):
    """Visual theme preview card displaying primary, secondary, and accent chips."""

    def __init__(self, theme: ThemePalette, parent: Optional[QWidget] = None) -> None:
        super().__init__(parent)
        self.theme_data = theme
        self._selected = False
        self._ui_theme = PALETTE
        self.setCheckable(True)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setFixedHeight(78)

    def set_card_selected(self, selected: bool, ui_theme: ThemePalette) -> None:
        self._selected = selected
        self._ui_theme = ui_theme
        self.setChecked(selected)
        self.update()

    def paintEvent(self, _event: object) -> None:
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing, True)

        rect = QRectF(self.rect()).adjusted(1.0, 1.0, -1.0, -1.0)
        t = self.theme_data
        ui_t = self._ui_theme

        p.setBrush(QColor(ui_t.bg_inset))
        border_col = QColor(t.accent_default if self._selected else ui_t.border_hairline)
        p.setPen(QPen(border_col, 1.6 if self._selected else 1.0))
        p.drawRoundedRect(rect, 7.0, 7.0)

        # Mini palette preview bar (primary, secondary, accent)
        chip_y = rect.top() + 12.0
        chip_x = rect.left() + 12.0
        chips = (t.bg_primary, t.bg_secondary, t.bg_elevated, t.accent_default)
        for idx, c_hex in enumerate(chips):
            cr = QRectF(chip_x + idx * 20.0, chip_y, 16.0, 16.0)
            p.setPen(QPen(QColor(ui_t.border_subtle), 0.8))
            p.setBrush(QColor(c_hex))
            p.drawRoundedRect(cr, 3.0, 3.0)

        # Theme title & subtitle
        p.setPen(QColor(ui_t.text_primary))
        p.setFont(QFont(UI_FONT_FAMILY, 10, QFont.Weight.DemiBold))
        p.drawText(
            QRectF(chip_x, chip_y + 22.0, rect.width() - 24.0, 18.0),
            Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter,
            t.name,
        )
        p.setPen(QColor(ui_t.text_muted))
        p.setFont(QFont(UI_FONT_FAMILY, 8))
        p.drawText(
            QRectF(chip_x, chip_y + 40.0, rect.width() - 24.0, 16.0),
            Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter,
            t.description,
        )

        # Active checkmark badge
        if self._selected:
            pm = get_icon("check", size=14, color=t.accent_default).pixmap(14, 14)
            p.drawPixmap(int(rect.right() - 24.0), int(chip_y), pm)


class SettingsDialog(QDialog):
    """ARC Preferences & Theme Customization Dialog."""

    theme_selected = pyqtSignal(str)  # theme_id
    dynamic_color_toggled = pyqtSignal(bool)
    visualizer_fps_changed = pyqtSignal(int)
    peak_hold_preset_changed = pyqtSignal(float)  # hold_seconds
    visualizer_default_mode_changed = pyqtSignal(int)
    audio_device_changed = pyqtSignal(object)  # QAudioDevice
    clear_cache_requested = pyqtSignal()
    import_url_requested = pyqtSignal()

    def __init__(
        self,
        current_theme_id: str,
        dynamic_color_enabled: bool,
        visualizer_fps: int,
        peak_hold_seconds: float,
        visualizer_mode: int,
        current_device_id: bytes,
        track_count: int,
        playlist_count: int,
        parent: Optional[QWidget] = None,
    ) -> None:
        super().__init__(parent)
        self._theme = THEMES.get(current_theme_id, PALETTE)
        self._current_theme_id = self._theme.theme_id
        self._dynamic_color = dynamic_color_enabled
        self._vis_fps = visualizer_fps
        self._peak_hold_sec = peak_hold_seconds
        self._vis_mode = visualizer_mode
        self._current_device_id = current_device_id
        self._track_count = track_count
        self._playlist_count = playlist_count
        self._theme_cards: dict[str, _ThemeSwatchCard] = {}

        self.setWindowTitle("Settings — ARC")
        self.resize(670, 500)
        self.setMinimumSize(600, 450)
        self.setModal(True)

        self._build_ui()
        self.apply_theme(self._theme)

    def _build_ui(self) -> None:
        root = QHBoxLayout(self)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(0)

        # Left Category Rail
        self._rail = QFrame()
        self._rail.setFixedWidth(182)
        rail_layout = QVBoxLayout(self._rail)
        rail_layout.setContentsMargins(14, 18, 14, 16)
        rail_layout.setSpacing(8)

        rail_hdr = QLabel("SETTINGS")
        rail_hdr.setFont(QFont(MONO_FONT_FAMILY, 9, QFont.Weight.DemiBold))
        rail_hdr.setStyleSheet(f"color: {self._theme.text_muted}; letter-spacing: 1.4px;")
        rail_layout.addWidget(rail_hdr)

        self._nav_list = QListWidget()
        self._nav_list.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        for label in ("Appearance", "Audio & Visualizer", "Library & Cache", "Shortcuts"):
            item = QListWidgetItem(label)
            item.setSizeHint(item.sizeHint().expandedTo(QWidget().sizeHint()))
            self._nav_list.addItem(item)
        self._nav_list.setCurrentRow(0)
        self._nav_list.currentRowChanged.connect(self._on_tab_changed)
        rail_layout.addWidget(self._nav_list, 1)

        ver_lbl = QLabel(f"ARC v{APP_VERSION}")
        ver_lbl.setFont(QFont(MONO_FONT_FAMILY, 8))
        ver_lbl.setStyleSheet(f"color: {self._theme.text_muted};")
        rail_layout.addWidget(ver_lbl)

        # Right Content Stack
        right_col = QVBoxLayout()
        right_col.setContentsMargins(22, 18, 22, 16)
        right_col.setSpacing(14)

        self._stack = QStackedWidget()
        self._stack.addWidget(self._build_appearance_page())
        self._stack.addWidget(self._build_audio_page())
        self._stack.addWidget(self._build_library_page())
        self._stack.addWidget(self._build_shortcuts_page())

        foot = QHBoxLayout()
        foot.addStretch(1)
        self._done_btn = QPushButton("Done")
        self._done_btn.setFixedHeight(32)
        self._done_btn.setMinimumWidth(90)
        self._done_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self._done_btn.clicked.connect(self.accept)
        foot.addWidget(self._done_btn)

        right_col.addWidget(self._stack, 1)
        right_col.addLayout(foot)

        root.addWidget(self._rail)
        root.addLayout(right_col, 1)

    def _section_label(self, text: str) -> QLabel:
        lbl = QLabel(text)
        lbl.setFont(QFont(MONO_FONT_FAMILY, 8, QFont.Weight.DemiBold))
        lbl.setObjectName("SettingsSectionLbl")
        return lbl

    def _build_appearance_page(self) -> QWidget:
        page = QWidget()
        lay = QVBoxLayout(page)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(12)

        lay.addWidget(self._section_label("APPLICATION THEME"))

        grid = QGridLayout()
        grid.setSpacing(10)
        for idx, (tid, t_obj) in enumerate(THEMES.items()):
            card = _ThemeSwatchCard(t_obj, page)
            card.clicked.connect(lambda _c=False, theme_id=tid: self._on_theme_clicked(theme_id))
            grid.addWidget(card, idx // 2, idx % 2)
            self._theme_cards[tid] = card
        lay.addLayout(grid)

        lay.addSpacing(4)
        lay.addWidget(self._section_label("DYNAMIC COLOR ADAPTATION"))

        self._chk_dyn_color = QCheckBox(
            "Adapt interface accent && visualizer tint to dominant album cover color"
        )
        self._chk_dyn_color.setChecked(self._dynamic_color)
        self._chk_dyn_color.toggled.connect(self.dynamic_color_toggled)
        lay.addWidget(self._chk_dyn_color)
        lay.addStretch(1)
        return page

    def _build_audio_page(self) -> QWidget:
        page = QWidget()
        lay = QVBoxLayout(page)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(14)

        lay.addWidget(self._section_label("AUDIO OUTPUT DEVICE"))
        self._device_combo = QComboBox()
        self._device_combo.setFixedHeight(34)
        devices = QMediaDevices.audioOutputs()
        self._devices = devices
        selected_idx = 0
        for i, dev in enumerate(devices):
            self._device_combo.addItem(dev.description(), i)
            if bytes(dev.id()) == self._current_device_id:
                selected_idx = i
        if devices:
            self._device_combo.setCurrentIndex(selected_idx)
        self._device_combo.currentIndexChanged.connect(self._on_device_changed)
        lay.addWidget(self._device_combo)

        lay.addWidget(self._section_label("VISUALIZER MODE"))
        self._vis_mode_combo = QComboBox()
        self._vis_mode_combo.setFixedHeight(34)
        self._vis_mode_combo.addItem("01 — Spectrum Analyzer (52 Bands)", 0)
        self._vis_mode_combo.addItem("02 — Bass & Kick Visualizer (22–240 Hz)", 1)
        self._vis_mode_combo.addItem("03 — Full Spectrum (22 Hz–20 kHz)", 2)
        self._vis_mode_combo.setCurrentIndex(max(0, min(2, self._vis_mode)))
        self._vis_mode_combo.currentIndexChanged.connect(
            lambda idx: self.visualizer_default_mode_changed.emit(
                int(self._vis_mode_combo.itemData(idx))
            )
        )
        lay.addWidget(self._vis_mode_combo)

        row2 = QHBoxLayout()
        row2.setSpacing(12)

        ph_col = QVBoxLayout()
        ph_col.addWidget(self._section_label("PEAK HOLD RESPONSE"))
        self._peak_combo = QComboBox()
        self._peak_combo.setFixedHeight(34)
        self._peak_combo.addItem("Snappy (0.25s)", 0.25)
        self._peak_combo.addItem("Standard (0.42s)", 0.42)
        self._peak_combo.addItem("Studio Hold (0.75s)", 0.75)
        best_ph = min(range(3), key=lambda i: abs(float(self._peak_combo.itemData(i)) - self._peak_hold_sec))
        self._peak_combo.setCurrentIndex(best_ph)
        self._peak_combo.currentIndexChanged.connect(
            lambda idx: self.peak_hold_preset_changed.emit(float(self._peak_combo.itemData(idx)))
        )
        ph_col.addWidget(self._peak_combo)

        fps_col = QVBoxLayout()
        fps_col.addWidget(self._section_label("REFRESH RATE"))
        self._fps_combo = QComboBox()
        self._fps_combo.setFixedHeight(34)
        self._fps_combo.addItem("60 FPS (Smooth)", 60)
        self._fps_combo.addItem("30 FPS (Eco)", 30)
        self._fps_combo.setCurrentIndex(0 if self._vis_fps >= 45 else 1)
        self._fps_combo.currentIndexChanged.connect(
            lambda idx: self.visualizer_fps_changed.emit(int(self._fps_combo.itemData(idx)))
        )
        fps_col.addWidget(self._fps_combo)

        row2.addLayout(ph_col, 1)
        row2.addLayout(fps_col, 1)
        lay.addLayout(row2)
        lay.addStretch(1)
        return page

    def _build_library_page(self) -> QWidget:
        page = QWidget()
        lay = QVBoxLayout(page)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(12)

        lay.addWidget(self._section_label("LIBRARY & CACHE STORAGE"))

        self._stats_card = QFrame()
        self._stats_card.setObjectName("SettingsStatsCard")
        sc_lay = QVBoxLayout(self._stats_card)
        sc_lay.setContentsMargins(14, 12, 14, 12)
        sc_lay.setSpacing(6)

        self._cache_info_lbl = QLabel()
        self._cache_info_lbl.setFont(QFont(MONO_FONT_FAMILY, 9))
        sc_lay.addWidget(self._cache_info_lbl)
        lay.addWidget(self._stats_card)

        btn_row = QHBoxLayout()
        btn_row.setSpacing(10)

        self._clear_cache_btn = QPushButton("Clear Artwork & Waveform Cache")
        self._clear_cache_btn.setFixedHeight(34)
        self._clear_cache_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self._clear_cache_btn.clicked.connect(self._on_clear_cache)

        self._open_import_btn = QPushButton("Import Playlist by URL...")
        self._open_import_btn.setFixedHeight(34)
        self._open_import_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self._open_import_btn.clicked.connect(self._on_import_clicked)

        btn_row.addWidget(self._clear_cache_btn)
        btn_row.addWidget(self._open_import_btn)
        btn_row.addStretch(1)
        lay.addLayout(btn_row)

        lay.addStretch(1)
        self._refresh_cache_stats()
        return page

    def _build_shortcuts_page(self) -> QWidget:
        page = QWidget()
        lay = QVBoxLayout(page)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(8)

        lay.addWidget(self._section_label("KEYBOARD SHORTCUTS"))
        items = [
            ("Space", "Play / Pause"),
            ("Ctrl + Right / Left", "Next / Previous Track"),
            ("Ctrl + O", "Add Audio Files"),
            ("Ctrl + Shift + O", "Add Music Folder"),
            ("Ctrl + I", "Import Playlist by URL (Spotify / SoundCloud / Yandex)"),
            ("Ctrl + F", "Search Library"),
            ("Ctrl + ,", "Open Settings"),
            ("M", "Mute / Unmute"),
            ("1 / 2 / 3", "Switch Visualizer Mode"),
        ]
        for key, desc in items:
            row = QHBoxLayout()
            d_lbl = QLabel(desc)
            d_lbl.setFont(QFont(UI_FONT_FAMILY, 9))
            k_lbl = QLabel(key)
            k_lbl.setFont(QFont(MONO_FONT_FAMILY, 8))
            k_lbl.setObjectName("ShortcutKeyBadge")
            row.addWidget(d_lbl)
            row.addStretch(1)
            row.addWidget(k_lbl)
            lay.addLayout(row)
        lay.addStretch(1)
        return page

    def _refresh_cache_stats(self) -> None:
        art_n, art_mb = _dir_size_mb(ARTWORK_CACHE_DIR)
        wf_n, wf_mb = _dir_size_mb(WAVEFORM_CACHE_DIR)
        self._cache_info_lbl.setText(
            f"Indexed Tracks:    {self._track_count}\n"
            f"Playlists:         {self._playlist_count}\n"
            f"Cached Artworks:   {art_n} files ({art_mb:.2f} MB)\n"
            f"Cached Waveforms:  {wf_n} files ({wf_mb:.2f} MB)"
        )

    def _on_tab_changed(self, row: int) -> None:
        self._stack.setCurrentIndex(row)
        if row == 2:
            self._refresh_cache_stats()

    def _on_theme_clicked(self, theme_id: str) -> None:
        self._current_theme_id = theme_id
        self.theme_selected.emit(theme_id)
        self.apply_theme(THEMES[theme_id])

    def _on_device_changed(self, idx: int) -> None:
        if 0 <= idx < len(self._devices):
            self.audio_device_changed.emit(self._devices[idx])

    def _on_clear_cache(self) -> None:
        self.clear_cache_requested.emit()
        self._refresh_cache_stats()

    def _on_import_clicked(self) -> None:
        self.accept()
        self.import_url_requested.emit()

    def apply_theme(self, theme: ThemePalette) -> None:
        self._theme = theme
        accent = theme.accent_default

        self.setStyleSheet(
            f"""
            QDialog {{
                background-color: {theme.bg_secondary};
                color: {theme.text_primary};
            }}
            QLabel {{
                background-color: transparent;
                color: {theme.text_primary};
            }}
            QLabel#SettingsSectionLbl {{
                color: {theme.text_muted};
                letter-spacing: 1.2px;
            }}
            QLabel#ShortcutKeyBadge {{
                background-color: {theme.bg_inset};
                color: {theme.text_primary};
                border: 1px solid {theme.border_subtle};
                border-radius: 4px;
                padding: 3px 8px;
            }}
            QFrame#SettingsStatsCard {{
                background-color: {theme.bg_inset};
                border: 1px solid {theme.border_hairline};
                border-radius: 6px;
            }}
            QListWidget {{
                background: transparent;
                border: none;
                outline: 0;
            }}
            QListWidget::item {{
                color: {theme.text_secondary};
                padding: 9px 10px;
                border-radius: 5px;
                margin-bottom: 2px;
            }}
            QListWidget::item:hover {{
                background-color: {theme.bg_elevated};
                color: {theme.text_primary};
            }}
            QListWidget::item:selected {{
                background-color: {theme.bg_selected};
                color: {accent};
                font-weight: 600;
            }}
            QCheckBox {{
                color: {theme.text_secondary};
                spacing: 8px;
            }}
            """
        )
        self._rail.setStyleSheet(
            f"QFrame {{ background-color: {theme.bg_primary}; "
            f"border-right: 1px solid {theme.border_hairline}; }}"
        )
        self._done_btn.setStyleSheet(
            f"QPushButton {{ background: {accent}; color: {theme.text_on_accent}; "
            f"border: none; border-radius: 5px; font-weight: 600; padding: 0 18px; }}"
        )
        sec_btn_css = (
            f"QPushButton {{ background: {theme.bg_elevated}; color: {theme.text_primary}; "
            f"border: 1px solid {theme.border_subtle}; border-radius: 5px; padding: 0 14px; }}"
            f"QPushButton:hover {{ background: {theme.bg_hover}; border-color: {accent}; }}"
        )
        self._clear_cache_btn.setStyleSheet(sec_btn_css)
        self._open_import_btn.setStyleSheet(sec_btn_css)

        for tid, card in self._theme_cards.items():
            card.set_card_selected(tid == self._current_theme_id, theme)
