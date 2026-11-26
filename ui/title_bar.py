"""Custom frameless window title bar for ARC with quick Import URL, Settings, and window chrome."""

from __future__ import annotations

from typing import Optional

from PyQt6.QtCore import QPointF, Qt, pyqtSignal
from PyQt6.QtGui import QColor, QFont, QMouseEvent
from PyQt6.QtWidgets import (
    QFrame,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QSizePolicy,
    QWidget,
)

from config import MONO_FONT_FAMILY, PALETTE, ThemePalette, UI_FONT_FAMILY
from ui.icons import draw_icon_pixmap, get_icon


class CustomTitleBar(QFrame):
    """Precision custom window header replacing native OS title chrome."""

    import_url_clicked = pyqtSignal()
    settings_clicked = pyqtSignal()
    minimize_clicked = pyqtSignal()
    maximize_restore_clicked = pyqtSignal()
    close_clicked = pyqtSignal()

    def __init__(self, parent: Optional[QWidget] = None) -> None:
        super().__init__(parent)
        self.setObjectName("CustomTitleBar")
        self.setFixedHeight(40)

        self._theme: ThemePalette = PALETTE
        self._accent = QColor(PALETTE.accent_default)
        self._is_maximized = False
        self._drag_offset: Optional[QPointF] = None

        self._build_ui()
        self.apply_theme(self._theme, self._accent)

    def _build_ui(self) -> None:
        layout = QHBoxLayout(self)
        layout.setContentsMargins(12, 0, 0, 0)
        layout.setSpacing(8)

        # Left Brand & Status Breadcrumb
        self._logo_lbl = QLabel()
        self._logo_lbl.setFixedSize(20, 20)

        self._brand_lbl = QLabel("ARC")
        self._brand_lbl.setFont(QFont(UI_FONT_FAMILY, 10, QFont.Weight.Bold))

        self._sep_dot = QLabel("//")
        self._sep_dot.setFont(QFont(MONO_FONT_FAMILY, 8))

        self._status_lbl = QLabel("ALL RESOURCES CONNECTED")
        self._status_lbl.setFont(QFont(MONO_FONT_FAMILY, 8))
        self._status_lbl.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Fixed)

        layout.addWidget(self._logo_lbl)
        layout.addWidget(self._brand_lbl)
        layout.addWidget(self._sep_dot)
        layout.addWidget(self._status_lbl, 1)

        # Utility Actions
        self._import_btn = QPushButton("  Import URL")
        self._import_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self._import_btn.setFixedHeight(26)
        self._import_btn.setToolTip("Import Playlist from Spotify / SoundCloud / Yandex Music (Ctrl+I)")
        self._import_btn.setFont(QFont(UI_FONT_FAMILY, 9, QFont.Weight.Medium))
        self._import_btn.clicked.connect(self.import_url_clicked)

        self._settings_btn = QPushButton("  Settings")
        self._settings_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self._settings_btn.setFixedHeight(26)
        self._settings_btn.setToolTip("Preferences & Themes (Ctrl+,)")
        self._settings_btn.setFont(QFont(UI_FONT_FAMILY, 9, QFont.Weight.Medium))
        self._settings_btn.clicked.connect(self.settings_clicked)

        self._v_sep = QFrame()
        self._v_sep.setFixedSize(1, 18)

        # Window Control Buttons
        self._min_btn = QPushButton()
        self._min_btn.setFixedSize(44, 39)
        self._min_btn.setCursor(Qt.CursorShape.ArrowCursor)
        self._min_btn.setToolTip("Minimize")
        self._min_btn.clicked.connect(self.minimize_clicked)

        self._max_btn = QPushButton()
        self._max_btn.setFixedSize(44, 39)
        self._max_btn.setCursor(Qt.CursorShape.ArrowCursor)
        self._max_btn.setToolTip("Maximize")
        self._max_btn.clicked.connect(self.maximize_restore_clicked)

        self._close_btn = QPushButton()
        self._close_btn.setFixedSize(46, 39)
        self._close_btn.setCursor(Qt.CursorShape.ArrowCursor)
        self._close_btn.setToolTip("Close")
        self._close_btn.clicked.connect(self.close_clicked)

        layout.addWidget(self._import_btn)
        layout.addWidget(self._settings_btn)
        layout.addSpacing(4)
        layout.addWidget(self._v_sep)
        layout.addSpacing(2)
        layout.addWidget(self._min_btn)
        layout.addWidget(self._max_btn)
        layout.addWidget(self._close_btn)

    def set_now_playing_summary(self, text: str) -> None:
        clean = text.strip() or "ALL RESOURCES CONNECTED"
        fm = self._status_lbl.fontMetrics()
        max_w = max(120, self._status_lbl.width())
        self._status_lbl.setText(fm.elidedText(clean, Qt.TextElideMode.ElideRight, max_w))
        self._status_lbl.setToolTip(clean)

    def set_maximized_state(self, maximized: bool) -> None:
        self._is_maximized = maximized
        self._max_btn.setToolTip("Restore" if maximized else "Maximize")
        self._refresh_window_icons()

    def set_accent_color(self, color: QColor) -> None:
        self._accent = QColor(color)
        self.apply_theme(self._theme, self._accent)

    def apply_theme(self, theme: ThemePalette, accent: Optional[QColor] = None) -> None:
        self._theme = theme
        if accent is not None:
            self._accent = QColor(accent)

        accent_hex = self._accent.name()
        self.setStyleSheet(
            f"QFrame#CustomTitleBar {{ background-color: {theme.bg_titlebar}; "
            f"border-bottom: 1px solid {theme.border_hairline}; }}"
        )
        self._logo_lbl.setPixmap(
            draw_icon_pixmap("arc", size=19, color=accent_hex, stroke_width=2.0)
        )
        self._brand_lbl.setStyleSheet(
            f"color: {theme.text_primary}; letter-spacing: 2.0px; background: transparent;"
        )
        self._sep_dot.setStyleSheet(f"color: {theme.text_dim}; background: transparent;")
        self._status_lbl.setStyleSheet(f"color: {theme.text_muted}; background: transparent;")
        self._v_sep.setStyleSheet(f"background: {theme.border_hairline}; border: none;")

        pill_css = (
            f"QPushButton {{ background: {theme.bg_elevated}; color: {theme.text_secondary}; "
            f"border: 1px solid {theme.border_hairline}; border-radius: 5px; padding: 0 10px; }}"
            f"QPushButton:hover {{ background: {theme.bg_hover}; color: {theme.text_primary}; "
            f"border-color: {theme.border_subtle}; }}"
        )
        self._import_btn.setStyleSheet(pill_css)
        self._settings_btn.setStyleSheet(pill_css)
        self._import_btn.setIcon(get_icon("link", size=13, color=accent_hex))
        self._settings_btn.setIcon(get_icon("settings", size=13, color=theme.text_secondary))

        win_btn_css = (
            f"QPushButton {{ background: transparent; border: none; border-radius: 0px; }}"
            f"QPushButton:hover {{ background: {theme.bg_hover}; }}"
        )
        self._min_btn.setStyleSheet(win_btn_css)
        self._max_btn.setStyleSheet(win_btn_css)
        self._close_btn.setStyleSheet(
            f"QPushButton {{ background: transparent; border: none; border-radius: 0px; }}"
            f"QPushButton:hover {{ background: {theme.danger}; }}"
        )
        self._refresh_window_icons()

    def _refresh_window_icons(self) -> None:
        col = self._theme.text_secondary
        self._min_btn.setIcon(get_icon("win_min", size=14, color=col))
        self._max_btn.setIcon(
            get_icon("win_restore" if self._is_maximized else "win_max", size=13, color=col)
        )
        self._close_btn.setIcon(get_icon("win_close", size=14, color=col))

    def _is_interactive_child(self, pos: QPointF) -> bool:
        child = self.childAt(pos.toPoint())
        return isinstance(child, QPushButton)

    def mousePressEvent(self, event: QMouseEvent) -> None:
        if event.button() == Qt.MouseButton.LeftButton and not self._is_interactive_child(
            event.position()
        ):
            win = self.window()
            if win is not None and win.windowHandle() is not None:
                if win.windowHandle().startSystemMove():
                    event.accept()
                    return
            self._drag_offset = event.globalPosition() - QPointF(win.frameGeometry().topLeft())
            event.accept()
            return
        super().mousePressEvent(event)

    def mouseMoveEvent(self, event: QMouseEvent) -> None:
        if self._drag_offset is not None and (event.buttons() & Qt.MouseButton.LeftButton):
            win = self.window()
            if win is not None and not win.isMaximized():
                pos = (event.globalPosition() - self._drag_offset).toPoint()
                win.move(pos)
                event.accept()
                return
        super().mouseMoveEvent(event)

    def mouseReleaseEvent(self, event: QMouseEvent) -> None:
        self._drag_offset = None
        super().mouseReleaseEvent(event)

    def mouseDoubleClickEvent(self, event: QMouseEvent) -> None:
        if event.button() == Qt.MouseButton.LeftButton and not self._is_interactive_child(
            event.position()
        ):
            self.maximize_restore_clicked.emit()
            event.accept()
            return
        super().mouseDoubleClickEvent(event)
