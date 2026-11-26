"""Interactive real-audio Waveform Timeline widget with hover preview and drag scrubbing."""

from __future__ import annotations

from typing import Optional

import numpy as np
from PyQt6.QtCore import QPointF, QRectF, Qt, QTimer, pyqtSignal
from PyQt6.QtGui import QColor, QFont, QMouseEvent, QPainter, QPen
from PyQt6.QtWidgets import QHBoxLayout, QLabel, QSizePolicy, QWidget

from config import MONO_FONT_FAMILY, PALETTE, ThemePalette, WAVEFORM_BAR_COUNT
from ui.animations import format_duration


class _WaveformCanvas(QWidget):
    """QPainter canvas drawing mirrored waveform bars, progress, and hover scrub marker."""

    seek_requested = pyqtSignal(int)  # position_ms
    scrub_preview = pyqtSignal(int, bool)  # preview_ms, active

    def __init__(self, parent: Optional[QWidget] = None) -> None:
        super().__init__(parent)
        self.setFixedHeight(44)
        self.setMouseTracking(True)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)

        self._bars = np.full(WAVEFORM_BAR_COUNT, 0.08, dtype=np.float32)
        self._has_real_waveform = False
        self._loading = False
        self._duration_ms = 0
        self._position_ms = 0
        self._theme: ThemePalette = PALETTE
        self._accent = QColor(PALETTE.accent_default)

        self._hover_ratio: Optional[float] = None
        self._dragging = False
        self._shimmer_phase = 0.0

        self._shimmer_timer = QTimer(self)
        self._shimmer_timer.setInterval(30)
        self._shimmer_timer.timeout.connect(self._advance_shimmer)

        self._mono_font = QFont(MONO_FONT_FAMILY, 8)

    def set_accent_color(self, color: QColor) -> None:
        self._accent = QColor(color)
        self.update()

    def apply_theme(self, theme: ThemePalette) -> None:
        self._theme = theme
        self.update()

    def set_loading(self, loading: bool) -> None:
        self._loading = loading
        if loading:
            self._has_real_waveform = False
            self._bars = np.full(WAVEFORM_BAR_COUNT, 0.12, dtype=np.float32)
            self._shimmer_timer.start()
        else:
            self._shimmer_timer.stop()
        self.update()

    def set_waveform(self, bars: Optional[np.ndarray]) -> None:
        self._loading = False
        self._shimmer_timer.stop()
        if bars is None or len(bars) == 0:
            self._bars = np.full(WAVEFORM_BAR_COUNT, 0.08, dtype=np.float32)
            self._has_real_waveform = False
        else:
            self._bars = np.clip(bars.astype(np.float32), 0.06, 1.0)
            self._has_real_waveform = True
        self.update()

    def set_position(self, pos_ms: int, dur_ms: int) -> None:
        self._position_ms = max(0, pos_ms)
        self._duration_ms = max(0, dur_ms)
        if not self._dragging:
            self.update()

    def _advance_shimmer(self) -> None:
        self._shimmer_phase = (self._shimmer_phase + 0.05) % 1.0
        self.update()

    def _ratio_for_x(self, x: float) -> float:
        pad = 6.0
        usable = max(1.0, float(self.width()) - 2.0 * pad)
        return max(0.0, min(1.0, (x - pad) / usable))

    def mousePressEvent(self, event: QMouseEvent) -> None:
        if event.button() == Qt.MouseButton.LeftButton and self._duration_ms > 0:
            self._dragging = True
            ratio = self._ratio_for_x(event.position().x())
            self._hover_ratio = ratio
            target_ms = int(round(ratio * self._duration_ms))
            self._position_ms = target_ms
            self.scrub_preview.emit(target_ms, True)
            self.seek_requested.emit(target_ms)
            self.update()
        super().mousePressEvent(event)

    def mouseMoveEvent(self, event: QMouseEvent) -> None:
        ratio = self._ratio_for_x(event.position().x())
        self._hover_ratio = ratio
        if self._dragging and self._duration_ms > 0:
            target_ms = int(round(ratio * self._duration_ms))
            self._position_ms = target_ms
            self.scrub_preview.emit(target_ms, True)
            self.seek_requested.emit(target_ms)
        elif self._duration_ms > 0:
            self.scrub_preview.emit(int(round(ratio * self._duration_ms)), False)
        self.update()
        super().mouseMoveEvent(event)

    def mouseReleaseEvent(self, event: QMouseEvent) -> None:
        if event.button() == Qt.MouseButton.LeftButton and self._dragging:
            self._dragging = False
            if self._duration_ms > 0:
                ratio = self._ratio_for_x(event.position().x())
                target_ms = int(round(ratio * self._duration_ms))
                self.seek_requested.emit(target_ms)
            self.scrub_preview.emit(self._position_ms, False)
            self.update()
        super().mouseReleaseEvent(event)

    def leaveEvent(self, event: object) -> None:
        self._hover_ratio = None
        if not self._dragging:
            self.scrub_preview.emit(self._position_ms, False)
        self.update()
        super().leaveEvent(event)

    def paintEvent(self, _event: object) -> None:
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)

        w = float(self.width())
        h = float(self.height())
        pad_x = 6.0
        usable_w = max(10.0, w - 2.0 * pad_x)
        mid_y = h * 0.5
        max_half_h = (h - 10.0) * 0.5

        n = len(self._bars)
        slot_w = usable_w / max(1, n)
        gap = max(1.0, min(2.2, slot_w * 0.34))
        bar_w = max(1.2, slot_w - gap)

        play_ratio = (
            min(1.0, max(0.0, self._position_ms / float(self._duration_ms)))
            if self._duration_ms > 0
            else 0.0
        )

        t = self._theme
        played_col = QColor(self._accent)
        unplayed_col = QColor(t.waveform_unplayed)
        hover_col = QColor(played_col)
        hover_col.setAlpha(120)

        painter.setPen(Qt.PenStyle.NoPen)
        for i in range(n):
            bar_pos = (i + 0.5) / n
            x = pad_x + i * slot_w + gap * 0.5
            amp = float(self._bars[i])

            if self._loading:
                dist = abs(((bar_pos - self._shimmer_phase + 0.5) % 1.0) - 0.5)
                pulse = max(0.0, 1.0 - dist * 5.0)
                amp = 0.14 + 0.22 * pulse

            half_h = max(1.5, amp * max_half_h)
            rect = QRectF(x, mid_y - half_h, bar_w, half_h * 2.0)

            if bar_pos <= play_ratio and self._duration_ms > 0:
                painter.setBrush(played_col)
            elif self._hover_ratio is not None and self._duration_ms > 0:
                if play_ratio < bar_pos <= self._hover_ratio:
                    painter.setBrush(hover_col)
                elif self._hover_ratio <= bar_pos <= play_ratio:
                    c = QColor(played_col)
                    c.setAlpha(195)
                    painter.setBrush(c)
                else:
                    painter.setBrush(unplayed_col)
            else:
                painter.setBrush(unplayed_col)

            painter.drawRoundedRect(rect, 0.8, 0.8)

        # Crisp vertical playhead cursor
        if self._duration_ms > 0:
            px = pad_x + play_ratio * usable_w
            painter.setPen(QPen(QColor(t.text_primary), 1.3))
            painter.drawLine(QPointF(px, 3.0), QPointF(px, h - 3.0))

        # Hover vertical hairline + floating preview timestamp tag
        if self._hover_ratio is not None and self._duration_ms > 0:
            hx = pad_x + self._hover_ratio * usable_w
            painter.setPen(QPen(QColor(t.text_secondary), 1.0, Qt.PenStyle.DotLine))
            painter.drawLine(QPointF(hx, 2.0), QPointF(hx, h - 2.0))

            hover_ms = int(round(self._hover_ratio * self._duration_ms))
            stamp = format_duration(hover_ms)
            painter.setFont(self._mono_font)
            tag_w = 42.0
            tag_h = 15.0
            tx = max(pad_x, min(w - pad_x - tag_w, hx - tag_w * 0.5))
            ty = 1.0
            painter.setPen(QPen(QColor(t.border_subtle), 1.0))
            painter.setBrush(QColor(t.bg_elevated))
            painter.drawRoundedRect(QRectF(tx, ty, tag_w, tag_h), 3.0, 3.0)
            painter.setPen(QColor(t.text_primary))
            painter.drawText(QRectF(tx, ty, tag_w, tag_h), Qt.AlignmentFlag.AlignCenter, stamp)


class WaveformTimelineWidget(QWidget):
    """Reusable Waveform Timeline with elapsed time, interactive waveform, and total duration."""

    seek_requested = pyqtSignal(int)

    def __init__(self, parent: Optional[QWidget] = None) -> None:
        super().__init__(parent)
        self._duration_ms = 0
        self._position_ms = 0

        layout = QHBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(12)

        mono = QFont(MONO_FONT_FAMILY, 9)

        self._elapsed_lbl = QLabel("00:00")
        self._elapsed_lbl.setFont(mono)
        self._elapsed_lbl.setFixedWidth(48)
        self._elapsed_lbl.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
        self._elapsed_lbl.setStyleSheet(f"color: {PALETTE.text_secondary};")

        self._canvas = _WaveformCanvas(self)
        self._canvas.seek_requested.connect(self.seek_requested)
        self._canvas.scrub_preview.connect(self._on_scrub_preview)

        self._total_lbl = QLabel("00:00")
        self._total_lbl.setFont(mono)
        self._total_lbl.setFixedWidth(48)
        self._total_lbl.setAlignment(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter)
        self._total_lbl.setStyleSheet(f"color: {PALETTE.text_muted};")

        layout.addWidget(self._elapsed_lbl)
        layout.addWidget(self._canvas, 1)
        layout.addWidget(self._total_lbl)

    def _on_scrub_preview(self, preview_ms: int, dragging: bool) -> None:
        if dragging:
            self._elapsed_lbl.setText(format_duration(preview_ms))

    def set_accent_color(self, color: QColor) -> None:
        self._canvas.set_accent_color(color)

    def apply_theme(self, theme: ThemePalette) -> None:
        self._elapsed_lbl.setStyleSheet(f"color: {theme.text_secondary};")
        self._total_lbl.setStyleSheet(f"color: {theme.text_muted};")
        self._canvas.apply_theme(theme)

    def set_loading(self, loading: bool) -> None:
        self._canvas.set_loading(loading)

    def set_waveform(self, bars: Optional[np.ndarray]) -> None:
        self._canvas.set_waveform(bars)

    def set_position(self, pos_ms: int, dur_ms: int) -> None:
        self._position_ms = max(0, pos_ms)
        self._duration_ms = max(0, dur_ms)
        self._elapsed_lbl.setText(format_duration(self._position_ms))
        self._total_lbl.setText(format_duration(self._duration_ms))
        self._canvas.set_position(self._position_ms, self._duration_ms)

    def reset(self) -> None:
        self._position_ms = 0
        self._duration_ms = 0
        self._elapsed_lbl.setText("00:00")
        self._total_lbl.setText("00:00")
        self._canvas.set_waveform(None)
        self._canvas.set_position(0, 0)
