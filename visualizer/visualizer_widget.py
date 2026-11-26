"""Real-time 60 FPS hardware-inspired audio visualizer widget using QPainter."""

from __future__ import annotations

from enum import IntEnum
from typing import Callable, Optional

import numpy as np
from PyQt6.QtCore import (
    QEasingCurve,
    QElapsedTimer,
    QPointF,
    QRectF,
    Qt,
    QTimer,
    QVariantAnimation,
    pyqtSignal,
)
from PyQt6.QtGui import QColor, QFont, QLinearGradient, QPainter, QPainterPath, QPen
from PyQt6.QtWidgets import (
    QFrame,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QSizePolicy,
    QVBoxLayout,
    QWidget,
)

from config import (
    AUDIO_SAMPLE_RATE,
    BASS_BAR_COUNT,
    FFT_WINDOW_SAMPLES,
    FULL_SPECTRUM_BAR_COUNT,
    MONO_FONT_FAMILY,
    PALETTE,
    SPECTRUM_BAR_COUNT,
    ThemePalette,
    UI_FONT_FAMILY,
    VISUALIZER_TIMER_MS,
)
from core.audio_engine import PCMFrame
from visualizer.bass_visualizer import BassVisualizerDSP
from visualizer.peak_hold import PeakHoldSystem
from visualizer.spectrum import SpectrumAnalyzerDSP, create_full_spectrum_dsp


class VisualizerMode(IntEnum):
    SPECTRUM = 0
    BASS = 1
    FULL_SPECTRUM = 2


class _VisualizerCanvas(QWidget):
    """High-DPI QPainter surface rendering bars, Peak Hold caps, and studio gridlines."""

    def __init__(self, parent: Optional[QWidget] = None) -> None:
        super().__init__(parent)
        self.setMinimumHeight(138)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding)

        self._mode = VisualizerMode.SPECTRUM
        self._theme: ThemePalette = PALETTE
        self._accent = QColor(PALETTE.accent_default)
        self._is_playing = False

        self._bars = np.zeros(SPECTRUM_BAR_COUNT, dtype=np.float32)
        self._peaks = np.zeros(SPECTRUM_BAR_COUNT, dtype=np.float32)
        self._kick_pulse = 0.0

        # Smooth transition blend between modes
        self._prev_bars: Optional[np.ndarray] = None
        self._transition_progress = 1.0
        self._trans_anim = QVariantAnimation(self)
        self._trans_anim.setDuration(240)
        self._trans_anim.setEasingCurve(QEasingCurve.Type.OutCubic)
        self._trans_anim.valueChanged.connect(self._on_transition_step)

        self._mono_font = QFont(MONO_FONT_FAMILY, 8)
        self._mono_font.setStyleHint(QFont.StyleHint.Monospace)

    def set_accent_color(self, color: QColor) -> None:
        self._accent = QColor(color)
        self.update()

    def apply_theme(self, theme: ThemePalette) -> None:
        self._theme = theme
        self.update()

    def set_playing(self, playing: bool) -> None:
        self._is_playing = playing

    def start_mode_transition(self, new_mode: VisualizerMode) -> None:
        if new_mode == self._mode:
            return
        self._prev_bars = self._bars.copy()
        self._mode = new_mode
        self._trans_anim.stop()
        self._trans_anim.setStartValue(0.0)
        self._trans_anim.setEndValue(1.0)
        self._transition_progress = 0.0
        self._trans_anim.start()

    def _on_transition_step(self, value: object) -> None:
        self._transition_progress = float(value)
        if self._transition_progress >= 0.999:
            self._prev_bars = None
        self.update()

    def set_frame_data(
        self,
        bars: np.ndarray,
        peaks: np.ndarray,
        kick_pulse: float = 0.0,
    ) -> None:
        self._bars = bars
        self._peaks = peaks
        self._kick_pulse = kick_pulse
        self.update()

    def paintEvent(self, _event: object) -> None:
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)

        w = float(self.width())
        h = float(self.height())
        if w < 40 or h < 40:
            return

        pad_l = 32.0
        pad_r = 12.0
        pad_t = 10.0
        pad_b = 20.0
        plot = QRectF(pad_l, pad_t, max(10.0, w - pad_l - pad_r), max(10.0, h - pad_t - pad_b))

        # Subtle hardware chamber background
        t = self._theme
        painter.fillRect(self.rect(), QColor(t.bg_inset))

        # Draw dB reference gridlines & labels
        painter.setFont(self._mono_font)
        grid_pen = QPen(QColor(t.meter_grid), 1.0)
        label_pen = QPen(QColor(t.meter_label))

        db_marks = [(0.0, "0"), (0.25, "-12"), (0.50, "-24"), (0.75, "-48")]
        for frac, text in db_marks:
            y = plot.top() + plot.height() * frac
            painter.setPen(grid_pen)
            painter.drawLine(QPointF(plot.left(), y), QPointF(plot.right(), y))
            painter.setPen(label_pen)
            painter.drawText(
                QRectF(2.0, y - 7.0, pad_l - 6.0, 14.0),
                Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter,
                text,
            )

        # Baseline 0-level hairline
        painter.setPen(QPen(QColor(t.border_subtle), 1.0))
        painter.drawLine(QPointF(plot.left(), plot.bottom()), QPointF(plot.right(), plot.bottom()))

        # Frequency scale markers along bottom
        if self._mode == VisualizerMode.BASS:
            freq_labels = [(0.02, "22Hz"), (0.26, "45Hz"), (0.52, "80Hz"), (0.76, "140Hz"), (0.97, "240Hz")]
        else:
            freq_labels = [(0.02, "32Hz"), (0.22, "125Hz"), (0.44, "500Hz"), (0.65, "2k"), (0.83, "8k"), (0.97, "18k")]

        painter.setPen(label_pen)
        for frac, lbl in freq_labels:
            x = plot.left() + plot.width() * frac
            painter.drawText(
                QRectF(x - 22.0, plot.bottom() + 3.0, 44.0, 14.0),
                Qt.AlignmentFlag.AlignCenter,
                lbl,
            )

        # Interpolate bars during mode transition if active
        bars = self._bars
        if self._prev_bars is not None and self._transition_progress < 1.0:
            t = self._transition_progress
            prev_resampled = np.interp(
                np.linspace(0.0, 1.0, len(bars)),
                np.linspace(0.0, 1.0, len(self._prev_bars)),
                self._prev_bars,
            )
            bars = prev_resampled * (1.0 - t) + bars * t

        n_bars = len(bars)
        if n_bars == 0:
            return

        # Dispatch crisp mode-specific rendering
        if self._mode == VisualizerMode.SPECTRUM:
            self._paint_spectrum_bars(painter, plot, bars, self._peaks)
        elif self._mode == VisualizerMode.BASS:
            self._paint_bass_bars(painter, plot, bars, self._peaks)
        else:
            self._paint_full_spectrum(painter, plot, bars, self._peaks)

        # Subtle standby label when completely quiet
        if not self._is_playing and float(np.max(bars)) < 0.015 and float(np.max(self._peaks)) < 0.015:
            painter.setPen(QColor(self._theme.text_dim))
            painter.drawText(plot, Qt.AlignmentFlag.AlignCenter, "IDLE  ·  PRESS PLAY TO ANALYZE SIGNAL")

    def _paint_spectrum_bars(
        self,
        painter: QPainter,
        plot: QRectF,
        bars: np.ndarray,
        peaks: np.ndarray,
    ) -> None:
        n = len(bars)
        slot_w = plot.width() / n
        gap = max(2.0, min(4.0, slot_w * 0.28))
        bar_w = max(2.5, slot_w - gap)

        base_color = QColor(self._accent)
        dim_color = QColor(base_color)
        dim_color.setAlpha(155)
        bright_color = base_color.lighter(126)

        grad = QLinearGradient(0.0, plot.bottom(), 0.0, plot.top())
        grad.setColorAt(0.0, dim_color)
        grad.setColorAt(0.68, base_color)
        grad.setColorAt(1.0, bright_color)

        peak_color = QColor(self._theme.peak_cap)
        peak_color.setAlpha(215)

        painter.setPen(Qt.PenStyle.NoPen)
        for i in range(n):
            x = plot.left() + i * slot_w + gap * 0.5
            val = float(bars[i])
            bh = max(1.5, val * plot.height())
            y = plot.bottom() - bh

            if val > 0.008:
                painter.setBrush(grad)
                painter.drawRoundedRect(QRectF(x, y, bar_w, bh), 1.5, 1.5)
                # Razor-thin 1.5px bright top lip on active bar
                lip = QColor(bright_color)
                lip.setAlpha(230)
                painter.setBrush(lip)
                painter.drawRect(QRectF(x, y, bar_w, min(2.0, bh)))
            else:
                painter.setBrush(QColor(self._theme.border_hairline))
                painter.drawRect(QRectF(x, plot.bottom() - 1.5, bar_w, 1.5))

            # Independent Peak Hold cap
            if i < len(peaks):
                pv = float(peaks[i])
                if pv > 0.014:
                    py = plot.bottom() - pv * plot.height()
                    cap_col = QColor(peak_color)
                    cap_col.setAlpha(int(max(70, min(230, pv * 240 + 60))))
                    painter.setBrush(cap_col)
                    painter.drawRect(QRectF(x, py - 2.0, bar_w, 2.0))

    def _paint_bass_bars(
        self,
        painter: QPainter,
        plot: QRectF,
        bars: np.ndarray,
        peaks: np.ndarray,
    ) -> None:
        n = len(bars)
        slot_w = plot.width() / n
        gap = max(3.0, min(7.0, slot_w * 0.26))
        bar_w = max(4.0, slot_w - gap)

        # Subtle sub-bass floor energy hairline responding to kick transients
        if self._kick_pulse > 0.02:
            pulse_col = QColor(self._accent)
            pulse_col.setAlpha(int(min(180, 45 + self._kick_pulse * 135)))
            painter.setPen(QPen(pulse_col, 1.0 + self._kick_pulse * 1.4))
            painter.drawLine(QPointF(plot.left(), plot.bottom()), QPointF(plot.right(), plot.bottom()))

        base_color = QColor(self._accent)
        hot_color = base_color.lighter(132)
        deep_color = QColor(base_color).darker(140)
        deep_color.setAlpha(185)

        grad = QLinearGradient(0.0, plot.bottom(), 0.0, plot.top())
        grad.setColorAt(0.0, deep_color)
        grad.setColorAt(0.55, base_color)
        grad.setColorAt(1.0, hot_color)

        painter.setPen(Qt.PenStyle.NoPen)
        for i in range(n):
            x = plot.left() + i * slot_w + gap * 0.5
            val = float(bars[i])
            bh = max(2.0, val * plot.height())
            y = plot.bottom() - bh

            if val > 0.008:
                painter.setBrush(grad)
                painter.drawRoundedRect(QRectF(x, y, bar_w, bh), 2.0, 2.0)

                # Subtle horizontal precision notch lines for hardware sub-meter feel
                if bh > 18.0:
                    painter.setBrush(QColor(9, 10, 12, 95))
                    step = 8.0
                    ny = plot.bottom() - step
                    while ny > y + 4.0:
                        painter.drawRect(QRectF(x, ny, bar_w, 1.5))
                        ny -= step
            else:
                painter.setBrush(QColor(self._theme.border_hairline))
                painter.drawRect(QRectF(x, plot.bottom() - 2.0, bar_w, 2.0))

            # Peak hold bar in crisp warm accent
            if i < len(peaks):
                pv = float(peaks[i])
                if pv > 0.015:
                    py = plot.bottom() - pv * plot.height()
                    cap = QColor(hot_color)
                    cap.setAlpha(int(max(90, min(245, pv * 220 + 60))))
                    painter.setBrush(cap)
                    painter.drawRect(QRectF(x, py - 2.5, bar_w, 2.5))

    def _paint_full_spectrum(
        self,
        painter: QPainter,
        plot: QRectF,
        bars: np.ndarray,
        peaks: np.ndarray,
    ) -> None:
        n = len(bars)
        slot_w = plot.width() / n
        gap = max(2.0, min(3.5, slot_w * 0.34))
        bar_w = max(2.0, slot_w - gap)

        # Subtle zone dividers (Low < ~240 Hz, Mid ~240-4k, High > 4k)
        low_split_x = plot.left() + plot.width() * 0.33
        high_split_x = plot.left() + plot.width() * 0.72
        painter.setPen(QPen(QColor(self._theme.border_hairline), 1.0, Qt.PenStyle.DashLine))
        painter.drawLine(QPointF(low_split_x, plot.top()), QPointF(low_split_x, plot.bottom()))
        painter.drawLine(QPointF(high_split_x, plot.top()), QPointF(high_split_x, plot.bottom()))

        painter.setPen(QColor(self._theme.text_dim))
        painter.setFont(self._mono_font)
        painter.drawText(QRectF(plot.left() + 4, plot.top() + 2, 60, 12), Qt.AlignmentFlag.AlignLeft, "LOW")
        painter.drawText(QRectF(low_split_x + 6, plot.top() + 2, 60, 12), Qt.AlignmentFlag.AlignLeft, "MID")
        painter.drawText(QRectF(high_split_x + 6, plot.top() + 2, 60, 12), Qt.AlignmentFlag.AlignLeft, "HIGH")

        base_accent = QColor(self._accent)
        # Distinct restrained tonal characteristics per frequency region
        low_col = QColor(base_accent)
        mid_col = QColor(base_accent).lighter(118)
        mid_col.setAlpha(225)
        high_col = QColor("#3E4756" if self._theme.is_light else "#CFD6E3")
        high_col.setAlpha(205)

        crest_path = QPainterPath()
        painter.setPen(Qt.PenStyle.NoPen)

        for i in range(n):
            frac = i / max(1, n - 1)
            x = plot.left() + i * slot_w + gap * 0.5
            cx = x + bar_w * 0.5
            val = float(bars[i])
            bh = max(1.2, val * plot.height())
            y = plot.bottom() - bh

            if frac < 0.33:
                col = QColor(low_col)
                col.setAlpha(int(120 + val * 135))
            elif frac < 0.72:
                col = QColor(mid_col)
                col.setAlpha(int(105 + val * 145))
            else:
                # Subtle blend between accent and crisp silver-white for air/harmonics
                col = QColor(
                    int(base_accent.red() * 0.35 + high_col.red() * 0.65),
                    int(base_accent.green() * 0.35 + high_col.green() * 0.65),
                    int(base_accent.blue() * 0.35 + high_col.blue() * 0.65),
                    int(100 + val * 140),
                )

            if val > 0.008:
                painter.setBrush(col)
                painter.drawRect(QRectF(x, y, bar_w, bh))
            else:
                painter.setBrush(QColor(self._theme.border_hairline))
                painter.drawRect(QRectF(x, plot.bottom() - 1.2, bar_w, 1.2))

            if i == 0:
                crest_path.moveTo(cx, y)
            else:
                crest_path.lineTo(cx, y)

            # Minimalist floating Peak Hold ticks
            if i < len(peaks):
                pv = float(peaks[i])
                if pv > 0.014:
                    py = plot.bottom() - pv * plot.height()
                    cap = QColor(self._theme.peak_cap) if frac >= 0.72 else QColor(base_accent.lighter(135))
                    cap.setAlpha(int(max(70, min(220, pv * 210 + 60))))
                    painter.setBrush(cap)
                    painter.drawRect(QRectF(x, py - 1.5, bar_w, 1.5))

        # Crisp crest outline above active Full Spectrum bars
        if float(np.max(bars)) > 0.015:
            crest_c = QColor(self._theme.peak_cap)
            crest_c.setAlpha(120)
            crest_pen = QPen(crest_c, 1.1)
            painter.setPen(crest_pen)
            painter.setBrush(Qt.BrushStyle.NoBrush)
            painter.drawPath(crest_path)


class VisualizerWidget(QFrame):
    """Complete flagship audio visualizer module with mode tabs, telemetry, and 60 FPS loop."""

    mode_changed = pyqtSignal(int)

    def __init__(
        self,
        frame_provider: Callable[[int], Optional[PCMFrame]],
        parent: Optional[QWidget] = None,
    ) -> None:
        super().__init__(parent)
        self.setObjectName("VisualizerModule")
        self._frame_provider = frame_provider
        self._mode = VisualizerMode.SPECTRUM
        self._theme: ThemePalette = PALETTE
        self._is_playing = False
        self._collapsed = False
        self._accent = QColor(PALETTE.accent_default)

        # Real-time DSP engines
        self._spectrum_dsp = SpectrumAnalyzerDSP(
            num_bars=SPECTRUM_BAR_COUNT, min_freq=28.0, max_freq=18000.0
        )
        self._bass_dsp = BassVisualizerDSP(num_bars=BASS_BAR_COUNT)
        self._full_dsp = create_full_spectrum_dsp()
        self._peak_hold = PeakHoldSystem(num_bars=SPECTRUM_BAR_COUNT)

        self._build_ui()

        self._clock = QElapsedTimer()
        self._clock.start()
        self._timer = QTimer(self)
        self._timer.setTimerType(Qt.TimerType.PreciseTimer)
        self._timer.timeout.connect(self._tick)
        self._timer.start(VISUALIZER_TIMER_MS)

    def _build_ui(self) -> None:
        layout = QVBoxLayout(self)
        layout.setContentsMargins(14, 10, 14, 12)
        layout.setSpacing(8)

        # Header row
        header = QHBoxLayout()
        header.setContentsMargins(0, 0, 0, 0)
        header.setSpacing(10)

        self._led = QWidget()
        self._led.setFixedSize(7, 7)
        self._led_color = QColor(PALETTE.text_dim)

        self._title_lbl = QLabel("ANALYZER")
        self._title_lbl.setFont(QFont(MONO_FONT_FAMILY, 9, QFont.Weight.DemiBold))
        self._title_lbl.setStyleSheet(f"color: {PALETTE.text_secondary}; letter-spacing: 1.4px;")

        self._telemetry_lbl = QLabel("44.1 kHz · STANDBY · PEAK HOLD")
        self._telemetry_lbl.setFont(QFont(MONO_FONT_FAMILY, 8))
        self._telemetry_lbl.setStyleSheet(f"color: {PALETTE.text_muted};")

        header.addWidget(self._led)
        header.addWidget(self._title_lbl)
        header.addWidget(self._telemetry_lbl)
        header.addStretch(1)

        # Mode switcher segmented bar
        self._mode_btns: dict[VisualizerMode, QPushButton] = {}
        mode_wrap = QFrame()
        mode_wrap.setObjectName("VisualizerModeSwitch")
        mode_layout = QHBoxLayout(mode_wrap)
        mode_layout.setContentsMargins(2, 2, 2, 2)
        mode_layout.setSpacing(2)

        for m, label in (
            (VisualizerMode.SPECTRUM, "01 SPECTRUM"),
            (VisualizerMode.BASS, "02 BASS"),
            (VisualizerMode.FULL_SPECTRUM, "03 FULL"),
        ):
            btn = QPushButton(label)
            btn.setCheckable(True)
            btn.setCursor(Qt.CursorShape.PointingHandCursor)
            btn.setFont(QFont(MONO_FONT_FAMILY, 8, QFont.Weight.Medium))
            btn.setFixedHeight(24)
            btn.clicked.connect(lambda _chk=False, mode=m: self.set_mode(mode))
            mode_layout.addWidget(btn)
            self._mode_btns[m] = btn

        self._collapse_btn = QPushButton("−")
        self._collapse_btn.setToolTip("Toggle visualizer height")
        self._collapse_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self._collapse_btn.setFixedSize(24, 24)
        self._collapse_btn.setFont(QFont(UI_FONT_FAMILY, 11))
        self._collapse_btn.setObjectName("GhostIconButton")
        self._collapse_btn.clicked.connect(self._toggle_collapsed)

        header.addWidget(mode_wrap)
        header.addWidget(self._collapse_btn)
        layout.addLayout(header)

        self._canvas = _VisualizerCanvas(self)
        self._canvas.setFixedHeight(168)
        layout.addWidget(self._canvas)

        self._update_mode_buttons()
        self._update_led_style(active=False)

    def _toggle_collapsed(self) -> None:
        self._collapsed = not self._collapsed
        self._canvas.setVisible(not self._collapsed)
        self._collapse_btn.setText("+" if self._collapsed else "−")

    def set_mode(self, mode: VisualizerMode | int) -> None:
        m = VisualizerMode(int(mode))
        if m == self._mode:
            self._update_mode_buttons()
            return
        self._mode = m
        target_count = {
            VisualizerMode.SPECTRUM: SPECTRUM_BAR_COUNT,
            VisualizerMode.BASS: BASS_BAR_COUNT,
            VisualizerMode.FULL_SPECTRUM: FULL_SPECTRUM_BAR_COUNT,
        }[m]
        self._peak_hold.resize(target_count)
        self._canvas.start_mode_transition(m)
        self._update_mode_buttons()
        self.mode_changed.emit(int(m))

    def mode(self) -> VisualizerMode:
        return self._mode

    def _update_mode_buttons(self) -> None:
        accent_hex = self._accent.name()
        t = self._theme
        for m, btn in self._mode_btns.items():
            active = m == self._mode
            btn.setChecked(active)
            if active:
                btn.setStyleSheet(
                    f"QPushButton {{ background: {accent_hex}; color: {t.text_on_accent}; border: none; "
                    f"border-radius: 4px; padding: 0 9px; font-weight: 600; }}"
                )
            else:
                btn.setStyleSheet(
                    f"QPushButton {{ background: transparent; color: {t.text_secondary}; "
                    f"border: none; border-radius: 4px; padding: 0 9px; }}"
                    f"QPushButton:hover {{ color: {t.text_primary}; background: {t.bg_hover}; }}"
                )

    def _update_led_style(self, active: bool) -> None:
        col = self._accent.name() if active else self._theme.text_dim
        self._led.setStyleSheet(f"background-color: {col}; border-radius: 3px;")

    def apply_theme(self, theme: ThemePalette) -> None:
        self._theme = theme
        self._canvas.apply_theme(theme)
        self._title_lbl.setStyleSheet(f"color: {theme.text_secondary}; letter-spacing: 1.4px;")
        self._telemetry_lbl.setStyleSheet(f"color: {theme.text_muted};")
        self._update_mode_buttons()
        self._update_led_style(self._is_playing)

    def set_fps(self, fps: int) -> None:
        interval = 16 if fps >= 50 else 33
        self._timer.setInterval(interval)

    def set_peak_hold_seconds(self, seconds: float) -> None:
        self._peak_hold.hold_seconds = max(0.1, min(1.5, float(seconds)))

    def set_accent_color(self, color: QColor) -> None:
        self._accent = QColor(color)
        self._canvas.set_accent_color(self._accent)
        self._update_mode_buttons()
        self._update_led_style(self._is_playing)

    def set_playing(self, playing: bool) -> None:
        self._is_playing = playing
        self._canvas.set_playing(playing)
        self._update_led_style(playing)
        if not playing:
            self._telemetry_lbl.setText("44.1 kHz · STANDBY · PEAK HOLD")

    def _tick(self) -> None:
        dt_ms = self._clock.restart()
        dt = max(0.004, min(0.08, dt_ms / 1000.0))

        pcm = self._frame_provider(FFT_WINDOW_SAMPLES) if self._is_playing else None
        samples = pcm.samples if pcm is not None else None
        sr = pcm.sample_rate if pcm is not None else AUDIO_SAMPLE_RATE

        if self._mode == VisualizerMode.SPECTRUM:
            bars = self._spectrum_dsp.process(samples, sr, dt)
            kick = 0.0
        elif self._mode == VisualizerMode.BASS:
            bars = self._bass_dsp.process(samples, sr, dt)
            kick = self._bass_dsp.kick_intensity
        else:
            bars = self._full_dsp.process(samples, sr, dt)
            kick = 0.0

        peaks = self._peak_hold.update(bars, dt)

        if pcm is not None and self._is_playing:
            self._telemetry_lbl.setText(
                f"{sr / 1000.0:.1f} kHz · {pcm.rms_db:+.1f} dBFS · PEAK {pcm.peak_db:+.1f} dB"
            )

        if not self._collapsed:
            self._canvas.set_frame_data(bars, peaks, kick_pulse=kick)

    def stop_timer(self) -> None:
        self._timer.stop()
