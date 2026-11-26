"""Clean dark modal dialogs for playlists and keyboard shortcuts."""

from __future__ import annotations

from typing import Optional

from PyQt6.QtCore import Qt
from PyQt6.QtGui import QFont
from PyQt6.QtWidgets import (
    QDialog,
    QFrame,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

import config
from config import MONO_FONT_FAMILY, UI_FONT_FAMILY


class PlaylistNameDialog(QDialog):
    """Minimalist dark dialog to create or rename a playlist."""

    def __init__(
        self,
        title: str = "New Playlist",
        initial_name: str = "",
        accent_hex: str | None = None,
        parent: Optional[QWidget] = None,
    ) -> None:
        super().__init__(parent)
        p = config.PALETTE
        accent = accent_hex or p.accent_default
        self.setWindowTitle(title)
        self.setFixedWidth(360)
        self.setModal(True)

        self.setStyleSheet(
            f"""
            QDialog {{
                background-color: {p.bg_secondary};
                color: {p.text_primary};
                border: 1px solid {p.border_subtle};
            }}
            QLineEdit {{
                background-color: {p.bg_inset};
                color: {p.text_primary};
                border: 1px solid {p.border_subtle};
                border-radius: 5px;
                padding: 8px 10px;
                font-size: 13px;
            }}
            QLineEdit:focus {{
                border: 1px solid {accent};
            }}
            """
        )

        layout = QVBoxLayout(self)
        layout.setContentsMargins(20, 18, 20, 18)
        layout.setSpacing(12)

        hdr = QLabel(title.upper())
        hdr.setFont(QFont(MONO_FONT_FAMILY, 9, QFont.Weight.DemiBold))
        hdr.setStyleSheet(f"color: {p.text_secondary}; letter-spacing: 1.2px;")

        self._input = QLineEdit(initial_name)
        self._input.setPlaceholderText("Enter playlist name...")
        self._input.selectAll()
        self._input.returnPressed.connect(self._on_accept)

        btns = QHBoxLayout()
        btns.setSpacing(8)
        btns.addStretch(1)

        cancel_btn = QPushButton("Cancel")
        cancel_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        cancel_btn.setFixedHeight(32)
        cancel_btn.setStyleSheet(
            f"""
            QPushButton {{
                background: {p.bg_elevated};
                color: {p.text_secondary};
                border: 1px solid {p.border_hairline};
                border-radius: 5px;
                padding: 0 14px;
            }}
            QPushButton:hover {{
                color: {p.text_primary};
                background: {p.bg_hover};
            }}
            """
        )
        cancel_btn.clicked.connect(self.reject)

        ok_btn = QPushButton("Save")
        ok_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        ok_btn.setFixedHeight(32)
        ok_btn.setStyleSheet(
            f"""
            QPushButton {{
                background: {accent};
                color: {p.text_on_accent};
                border: none;
                border-radius: 5px;
                padding: 0 16px;
                font-weight: 600;
            }}
            """
        )
        ok_btn.clicked.connect(self._on_accept)

        btns.addWidget(cancel_btn)
        btns.addWidget(ok_btn)

        layout.addWidget(hdr)
        layout.addWidget(self._input)
        layout.addLayout(btns)
        self._input.setFocus()

    def _on_accept(self) -> None:
        if self._input.text().strip():
            self.accept()

    def playlist_name(self) -> str:
        return self._input.text().strip()


class ShortcutsDialog(QDialog):
    """Precision reference sheet of ARC keyboard shortcuts."""

    def __init__(self, accent_hex: str | None = None, parent: Optional[QWidget] = None) -> None:
        super().__init__(parent)
        p = config.PALETTE
        accent = accent_hex or p.accent_default
        self.setWindowTitle("ARC — Shortcuts")
        self.setFixedWidth(400)
        self.setModal(True)

        self.setStyleSheet(
            f"QDialog {{ background-color: {p.bg_secondary}; color: {p.text_primary}; }}"
        )

        layout = QVBoxLayout(self)
        layout.setContentsMargins(20, 18, 20, 18)
        layout.setSpacing(10)

        title = QLabel("KEYBOARD CONTROLS")
        title.setFont(QFont(MONO_FONT_FAMILY, 9, QFont.Weight.DemiBold))
        title.setStyleSheet(f"color: {accent}; letter-spacing: 1.4px;")
        layout.addWidget(title)

        sep = QFrame()
        sep.setFrameShape(QFrame.Shape.HLine)
        sep.setStyleSheet(f"color: {p.border_hairline};")
        layout.addWidget(sep)

        shortcuts = [
            ("Space", "Play / Pause"),
            ("Ctrl + Right / Left", "Next / Previous Track"),
            ("Ctrl + O / Shift+O", "Open Files / Folder"),
            ("Ctrl + I", "Import Playlist by URL"),
            ("Ctrl + F", "Search Library"),
            ("Ctrl + ,", "Open Settings & Themes"),
            ("M", "Mute / Unmute"),
            ("1 / 2 / 3", "Switch Visualizer Mode"),
        ]

        ui_font = QFont(UI_FONT_FAMILY, 10)
        mono_font = QFont(MONO_FONT_FAMILY, 9)

        for key, desc in shortcuts:
            row = QHBoxLayout()
            row.setContentsMargins(0, 2, 0, 2)
            k_lbl = QLabel(key)
            k_lbl.setFont(mono_font)
            k_lbl.setStyleSheet(
                f"color: {p.text_primary}; background: {p.bg_inset}; "
                f"border: 1px solid {p.border_subtle}; border-radius: 4px; padding: 3px 8px;"
            )
            d_lbl = QLabel(desc)
            d_lbl.setFont(ui_font)
            d_lbl.setStyleSheet(f"color: {p.text_secondary};")
            row.addWidget(d_lbl)
            row.addStretch(1)
            row.addWidget(k_lbl)
            layout.addLayout(row)

        close_btn = QPushButton("Close")
        close_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        close_btn.setFixedHeight(32)
        close_btn.setStyleSheet(
            f"""
            QPushButton {{
                background: {p.bg_elevated};
                color: {p.text_primary};
                border: 1px solid {p.border_subtle};
                border-radius: 5px;
                margin-top: 6px;
            }}
            QPushButton:hover {{ background: {p.bg_hover}; }}
            """
        )
        close_btn.clicked.connect(self.accept)
        layout.addWidget(close_btn)
