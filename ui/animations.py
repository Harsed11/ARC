"""Smooth UI animation helpers, accent color interpolation, and formatting utilities."""

from __future__ import annotations

from typing import Optional

from PyQt6.QtCore import QEasingCurve, QObject, QPropertyAnimation, QVariantAnimation, pyqtSignal
from PyQt6.QtGui import QColor
from PyQt6.QtWidgets import QGraphicsOpacityEffect, QWidget

from config import PALETTE


def format_duration(ms: int) -> str:
    """Format milliseconds into crisp tabular MM:SS or H:MM:SS string."""
    total_sec = max(0, int(ms // 1000))
    hours, rem = divmod(total_sec, 3600)
    minutes, seconds = divmod(rem, 60)
    if hours > 0:
        return f"{hours}:{minutes:02d}:{seconds:02d}"
    return f"{minutes:02d}:{seconds:02d}"


def format_total_duration(ms: int) -> str:
    """Format library total duration concisely (e.g. '42m' or '3h 14m')."""
    total_sec = max(0, int(ms // 1000))
    hours, rem = divmod(total_sec, 3600)
    minutes = rem // 60
    if hours > 0:
        return f"{hours}h {minutes:02d}m"
    return f"{minutes}m {total_sec % 60:02d}s"


def lerp_color(c1: QColor, c2: QColor, t: float) -> QColor:
    """Linearly interpolate between two QColors in sRGB space."""
    t = max(0.0, min(1.0, t))
    return QColor(
        int(round(c1.red() + (c2.red() - c1.red()) * t)),
        int(round(c1.green() + (c2.green() - c1.green()) * t)),
        int(round(c1.blue() + (c2.blue() - c1.blue()) * t)),
        int(round(c1.alpha() + (c2.alpha() - c1.alpha()) * t)),
    )


class AccentColorController(QObject):
    """Smoothly animates interface accent color transitions across track switches."""

    color_changed = pyqtSignal(QColor)

    def __init__(self, initial_hex: str = PALETTE.accent_default, parent: Optional[QObject] = None) -> None:
        super().__init__(parent)
        self._current = QColor(initial_hex)
        self._start = QColor(self._current)
        self._target = QColor(self._current)

        self._anim = QVariantAnimation(self)
        self._anim.setDuration(520)
        self._anim.setEasingCurve(QEasingCurve.Type.InOutCubic)
        self._anim.valueChanged.connect(self._on_step)

    def current_color(self) -> QColor:
        return QColor(self._current)

    def transition_to(self, target_hex: str) -> None:
        target = QColor(target_hex)
        if not target.isValid():
            target = QColor(PALETTE.accent_default)
        if target == self._target:
            return
        self._start = QColor(self._current)
        self._target = target
        self._anim.stop()
        self._anim.setStartValue(0.0)
        self._anim.setEndValue(1.0)
        self._anim.start()

    def _on_step(self, value: object) -> None:
        self._current = lerp_color(self._start, self._target, float(value))
        self.color_changed.emit(QColor(self._current))


def fade_in_widget(widget: QWidget, duration_ms: int = 190) -> None:
    """Perform a clean opacity fade-in without leaving persistent QGraphicsEffect overhead."""
    effect = QGraphicsOpacityEffect(widget)
    effect.setOpacity(0.0)
    widget.setGraphicsEffect(effect)

    anim = QPropertyAnimation(effect, b"opacity", widget)
    anim.setDuration(duration_ms)
    anim.setStartValue(0.0)
    anim.setEndValue(1.0)
    anim.setEasingCurve(QEasingCurve.Type.OutCubic)

    def cleanup() -> None:
        if widget.graphicsEffect() is effect:
            widget.setGraphicsEffect(None)

    anim.finished.connect(cleanup)
    anim.start(QPropertyAnimation.DeletionPolicy.DeleteWhenStopped)
