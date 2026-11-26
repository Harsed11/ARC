"""Bottom transport & audio control deck with custom vector buttons and volume slider."""

from __future__ import annotations

from typing import Optional

from PyQt6.QtCore import (
    QEasingCurve,
    QPointF,
    QRectF,
    Qt,
    QVariantAnimation,
    pyqtSignal,
)
from PyQt6.QtGui import QColor, QFont, QMouseEvent, QPainter, QPen, QWheelEvent
from PyQt6.QtWidgets import (
    QFrame,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QWidget,
)

from config import MONO_FONT_FAMILY, PALETTE, ThemePalette
from ui.icons import get_icon
from ui.waveform_widget import WaveformTimelineWidget


class VolumeSliderWidget(QWidget):
    """Custom precision QPainter volume slider with smooth thumb expansion on hover."""

    value_changed = pyqtSignal(float)  # 0.0..1.0

    def __init__(self, initial: float = 0.78, parent: Optional[QWidget] = None) -> None:
        super().__init__(parent)
        self.setFixedSize(102, 26)
        self.setMouseTracking(True)
        self.setCursor(Qt.CursorShape.PointingHandCursor)

        self._value = max(0.0, min(1.0, initial))
        self._muted = False
        self._theme: ThemePalette = PALETTE
        self._theme: ThemePalette = PALETTE
        self._accent = QColor(PALETTE.accent_default)
        self._dragging = False
        self._hovered = False
        self._thumb_radius = 4.5

        self._thumb_anim = QVariantAnimation(self)
        self._thumb_anim.setDuration(120)
        self._thumb_anim.setEasingCurve(QEasingCurve.Type.OutCubic)
        self._thumb_anim.valueChanged.connect(self._on_thumb_step)

    def _on_thumb_step(self, v: object) -> None:
        self._thumb_radius = float(v)
        self.update()

    def set_value(self, value: float) -> None:
        self._value = max(0.0, min(1.0, float(value)))
        self.update()

    def set_muted(self, muted: bool) -> None:
        self._muted = muted
        self.update()

    def set_accent_color(self, color: QColor) -> None:
        self._accent = QColor(color)
        self.update()

    def _val_from_x(self, x: float) -> float:
        pad = 7.0
        usable = max(1.0, float(self.width()) - 2.0 * pad)
        return max(0.0, min(1.0, (x - pad) / usable))

    def enterEvent(self, event: object) -> None:
        self._hovered = True
        self._thumb_anim.stop()
        self._thumb_anim.setStartValue(self._thumb_radius)
        self._thumb_anim.setEndValue(6.5)
        self._thumb_anim.start()
        super().enterEvent(event)

    def leaveEvent(self, event: object) -> None:
        self._hovered = False
        if not self._dragging:
            self._thumb_anim.stop()
            self._thumb_anim.setStartValue(self._thumb_radius)
            self._thumb_anim.setEndValue(4.5)
            self._thumb_anim.start()
        super().leaveEvent(event)

    def mousePressEvent(self, event: QMouseEvent) -> None:
        if event.button() == Qt.MouseButton.LeftButton:
            self._dragging = True
            self._value = self._val_from_x(event.position().x())
            self.value_changed.emit(self._value)
            self.update()
        super().mousePressEvent(event)

    def mouseMoveEvent(self, event: QMouseEvent) -> None:
        if self._dragging:
            self._value = self._val_from_x(event.position().x())
            self.value_changed.emit(self._value)
            self.update()
        super().mouseMoveEvent(event)

    def mouseReleaseEvent(self, event: QMouseEvent) -> None:
        if event.button() == Qt.MouseButton.LeftButton and self._dragging:
            self._dragging = False
            if not self._hovered:
                self._thumb_anim.stop()
                self._thumb_anim.setStartValue(self._thumb_radius)
                self._thumb_anim.setEndValue(4.5)
                self._thumb_anim.start()
        super().mouseReleaseEvent(event)

    def wheelEvent(self, event: QWheelEvent) -> None:
        delta = event.angleDelta().y()
        step = 0.05 if delta > 0 else -0.05
        self._value = max(0.0, min(1.0, self._value + step))
        self.value_changed.emit(self._value)
        self.update()
        event.accept()

    def paintEvent(self, _event: object) -> None:
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing, True)

        pad = 7.0
        track_w = max(10.0, float(self.width()) - 2.0 * pad)
        cy = float(self.height()) * 0.5
        track_h = 3.5

        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QColor(self._theme.border_subtle))
        p.drawRoundedRect(QRectF(pad, cy - track_h * 0.5, track_w, track_h), 1.8, 1.8)

        active_ratio = 0.0 if self._muted else self._value
        fill_w = active_ratio * track_w
        fill_col = QColor(self._theme.text_dim if self._muted else self._accent)
        if fill_w > 0.5:
            p.setBrush(fill_col)
            p.drawRoundedRect(QRectF(pad, cy - track_h * 0.5, fill_w, track_h), 1.8, 1.8)

        # Thumb
        tx = pad + fill_w
        p.setBrush(QColor(self._theme.text_primary if not self._muted else self._theme.text_muted))
        p.setPen(QPen(QColor(self._theme.bg_primary), 1.2))
        p.drawEllipse(QPointF(tx, cy), self._thumb_radius, self._thumb_radius)

    def apply_theme(self, theme: ThemePalette) -> None:
        self._theme = theme
        self.update()


class PlayerControlsWidget(QFrame):
    """Full-width bottom transport bar combining playback controls, waveform, and volume."""

    play_pause_clicked = pyqtSignal()
    stop_clicked = pyqtSignal()
    prev_clicked = pyqtSignal()
    next_clicked = pyqtSignal()
    shuffle_toggled = pyqtSignal()
    repeat_cycled = pyqtSignal()
    seek_requested = pyqtSignal(int)
    volume_changed = pyqtSignal(float)
    mute_toggled = pyqtSignal()
    shortcuts_clicked = pyqtSignal()

    def __init__(self, parent: Optional[QWidget] = None) -> None:
        super().__init__(parent)
        self.setObjectName("TransportDeck")
        self.setFixedHeight(88)

        self._theme: ThemePalette = PALETTE
        self._accent = QColor(PALETTE.accent_default)
        self._is_playing = False
        self._shuffle = False
        self._repeat_mode = "off"  # 'off', 'all', 'one'
        self._volume = 0.78
        self._muted = False

        self._build_ui()

    def _build_ui(self) -> None:
        root = QHBoxLayout(self)
        root.setContentsMargins(18, 10, 18, 10)
        root.setSpacing(18)

        # Left Cluster: Transport Controls
        left_box = QHBoxLayout()
        left_box.setSpacing(6)

        self._shuffle_btn = self._make_icon_btn("Shuffle", 30)
        self._shuffle_btn.clicked.connect(self.shuffle_toggled)

        self._prev_btn = self._make_icon_btn("Previous Track (Ctrl+Left)", 32)
        self._prev_btn.clicked.connect(self.prev_clicked)

        self._play_btn = QPushButton()
        self._play_btn.setFixedSize(42, 42)
        self._play_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self._play_btn.setToolTip("Play / Pause (Space)")
        self._play_btn.clicked.connect(self.play_pause_clicked)

        self._stop_btn = self._make_icon_btn("Stop", 30)
        self._stop_btn.clicked.connect(self.stop_clicked)

        self._next_btn = self._make_icon_btn("Next Track (Ctrl+Right)", 32)
        self._next_btn.clicked.connect(self.next_clicked)

        self._repeat_btn = self._make_icon_btn("Repeat Mode", 30)
        self._repeat_btn.clicked.connect(self.repeat_cycled)

        left_box.addWidget(self._shuffle_btn)
        left_box.addWidget(self._prev_btn)
        left_box.addSpacing(2)
        left_box.addWidget(self._play_btn)
        left_box.addSpacing(2)
        left_box.addWidget(self._next_btn)
        left_box.addWidget(self._stop_btn)
        left_box.addWidget(self._repeat_btn)

        # Center Cluster: Waveform Timeline
        self.waveform = WaveformTimelineWidget(self)
        self.waveform.seek_requested.connect(self.seek_requested)

        # Right Cluster: Volume, Mute, Shortcuts
        right_box = QHBoxLayout()
        right_box.setSpacing(6)

        self._mute_btn = self._make_icon_btn("Mute / Unmute (M)", 30)
        self._mute_btn.clicked.connect(self.mute_toggled)

        self._vol_slider = VolumeSliderWidget(self._volume, self)
        self._vol_slider.value_changed.connect(self.volume_changed)

        self._vol_lbl = QLabel("78%")
        self._vol_lbl.setFont(QFont(MONO_FONT_FAMILY, 8))
        self._vol_lbl.setFixedWidth(34)
        self._vol_lbl.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
        self._vol_lbl.setStyleSheet(f"color: {PALETTE.text_secondary};")

        self._help_btn = QPushButton("?")
        self._help_btn.setFixedSize(26, 26)
        self._help_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self._help_btn.setToolTip("Keyboard Shortcuts")
        self._help_btn.setFont(QFont(MONO_FONT_FAMILY, 9, QFont.Weight.DemiBold))
        self._help_btn.setStyleSheet(
            f"QPushButton {{ background: {PALETTE.bg_inset}; color: {PALETTE.text_muted}; "
            f"border: 1px solid {PALETTE.border_hairline}; border-radius: 5px; }}"
            f"QPushButton:hover {{ color: {PALETTE.text_primary}; border-color: {PALETTE.border_subtle}; }}"
        )
        self._help_btn.clicked.connect(self.shortcuts_clicked)

        right_box.addWidget(self._mute_btn)
        right_box.addWidget(self._vol_slider)
        right_box.addWidget(self._vol_lbl)
        right_box.addSpacing(6)
        right_box.addWidget(self._help_btn)

        root.addLayout(left_box)
        root.addWidget(self.waveform, 1)
        root.addLayout(right_box)

        self._refresh_icons()

    @staticmethod
    def _make_icon_btn(tooltip: str, size: int) -> QPushButton:
        btn = QPushButton()
        btn.setFixedSize(size, size)
        btn.setCursor(Qt.CursorShape.PointingHandCursor)
        btn.setToolTip(tooltip)
        btn.setStyleSheet(
            f"QPushButton {{ background: transparent; border: 1px solid transparent; border-radius: 6px; }}"
            f"QPushButton:hover {{ background: {PALETTE.bg_elevated}; border-color: {PALETTE.border_hairline}; }}"
            f"QPushButton:pressed {{ background: {PALETTE.bg_hover}; }}"
        )
        return btn

    def set_playing(self, playing: bool) -> None:
        self._is_playing = playing
        self._refresh_play_button()

    def set_shuffle(self, enabled: bool) -> None:
        self._shuffle = enabled
        self._refresh_icons()

    def set_repeat_mode(self, mode: str) -> None:
        self._repeat_mode = mode
        self._refresh_icons()

    def set_volume(self, volume: float, muted: bool) -> None:
        self._volume = max(0.0, min(1.0, volume))
        self._muted = muted
        self._vol_slider.set_value(self._volume)
        self._vol_slider.set_muted(muted)
        self._vol_lbl.setText("MUTE" if muted else f"{int(round(self._volume * 100))}%")
        self._refresh_volume_icon()

    def set_accent_color(self, color: QColor) -> None:
        self._accent = QColor(color)
        self.waveform.set_accent_color(self._accent)
        self._vol_slider.set_accent_color(self._accent)
        self._refresh_icons()

    def _refresh_play_button(self) -> None:
        accent_hex = self._accent.name()
        hover_hex = self._accent.lighter(112).name()
        self._play_btn.setStyleSheet(
            f"QPushButton {{ background: {accent_hex}; border: none; border-radius: 21px; }}"
            f"QPushButton:hover {{ background: {hover_hex}; }}"
            f"QPushButton:pressed {{ background: {self._accent.darker(115).name()}; }}"
        )
        icon_name = "pause" if self._is_playing else "play"
        self._play_btn.setIcon(get_icon(icon_name, size=18, color=self._theme.text_on_accent))

    def _refresh_volume_icon(self) -> None:
        t = self._theme
        if self._muted or self._volume <= 0.01:
            name = "volume_mute"
            col = self._accent.name() if self._muted else t.text_muted
        elif self._volume < 0.45:
            name = "volume_low"
            col = t.text_secondary
        else:
            name = "volume_high"
            col = t.text_primary
        self._mute_btn.setIcon(get_icon(name, size=16, color=col))

    def _refresh_icons(self) -> None:
        t = self._theme
        accent_hex = self._accent.name()
        self._refresh_play_button()
        self._prev_btn.setIcon(get_icon("prev", size=16, color=t.text_primary))
        self._next_btn.setIcon(get_icon("next", size=16, color=t.text_primary))
        self._stop_btn.setIcon(get_icon("stop", size=14, color=t.text_secondary))

        shuf_col = accent_hex if self._shuffle else t.text_muted
        self._shuffle_btn.setIcon(get_icon("shuffle", size=15, color=shuf_col))

        rep_icon = "repeat_one" if self._repeat_mode == "one" else "repeat"
        rep_col = accent_hex if self._repeat_mode != "off" else t.text_muted
        self._repeat_btn.setIcon(get_icon(rep_icon, size=15, color=rep_col))
        self._repeat_btn.setToolTip(f"Repeat: {self._repeat_mode.upper()}")

        self._refresh_volume_icon()

    def apply_theme(self, theme: ThemePalette) -> None:
        self._theme = theme
        self.waveform.apply_theme(theme)
        self._vol_slider.apply_theme(theme)
        self._vol_lbl.setStyleSheet(f"color: {theme.text_secondary};")
        self._help_btn.setStyleSheet(
            f"QPushButton {{ background: {theme.bg_inset}; color: {theme.text_muted}; "
            f"border: 1px solid {theme.border_hairline}; border-radius: 5px; }}"
            f"QPushButton:hover {{ color: {theme.text_primary}; border-color: {theme.border_subtle}; }}"
        )
        icon_btn_css = (
            f"QPushButton {{ background: transparent; border: 1px solid transparent; border-radius: 6px; }}"
            f"QPushButton:hover {{ background: {theme.bg_elevated}; border-color: {theme.border_hairline}; }}"
            f"QPushButton:pressed {{ background: {theme.bg_hover}; }}"
        )
        for btn in (
            self._shuffle_btn,
            self._prev_btn,
            self._stop_btn,
            self._next_btn,
            self._repeat_btn,
            self._mute_btn,
        ):
            btn.setStyleSheet(icon_btn_css)
        self._refresh_icons()
