"""Audio playback engine with real-time synchronized PCM tap for FFT visualization."""

from __future__ import annotations

import threading
from collections import deque
from dataclasses import dataclass
from pathlib import Path
from typing import Optional

import numpy as np
from PyQt6.QtCore import (
    QEasingCurve,
    QElapsedTimer,
    QObject,
    QPropertyAnimation,
    QUrl,
    pyqtProperty,
    pyqtSignal,
)
from PyQt6.QtMultimedia import (
    QAudioBuffer,
    QAudioBufferOutput,
    QAudioDevice,
    QAudioFormat,
    QAudioOutput,
    QMediaPlayer,
)

from config import AUDIO_CHANNELS, AUDIO_SAMPLE_RATE, FFT_WINDOW_SAMPLES


@dataclass
class PCMFrame:
    """Snapshot of real-time audio samples and telemetry for the visualizer."""

    samples: np.ndarray
    sample_rate: int
    rms_db: float
    peak_db: float


class PCMRingBuffer:
    """Thread-safe timestamped ring buffer storing live decoded PCM blocks."""

    def __init__(self, max_duration_ms: float = 4000.0) -> None:
        self._lock = threading.Lock()
        self._chunks: deque[tuple[float, float, np.ndarray, int]] = deque()
        self._max_duration_ms = max_duration_ms
        self._last_sample_rate = AUDIO_SAMPLE_RATE
        self._last_arrival_timer = QElapsedTimer()
        self._has_arrival = False

    def clear(self) -> None:
        with self._lock:
            self._chunks.clear()
            self._has_arrival = False

    def push_buffer(self, audio_buffer: QAudioBuffer) -> None:
        if not audio_buffer.isValid() or audio_buffer.frameCount() <= 0:
            return

        fmt = audio_buffer.format()
        sr = fmt.sampleRate() or AUDIO_SAMPLE_RATE
        channels = max(1, fmt.channelCount())
        sample_fmt = fmt.sampleFormat()

        raw_bytes = bytes(audio_buffer.data())
        if not raw_bytes:
            return

        if sample_fmt == QAudioFormat.SampleFormat.Float:
            arr = np.frombuffer(raw_bytes, dtype=np.float32)
        elif sample_fmt == QAudioFormat.SampleFormat.Int16:
            arr = np.frombuffer(raw_bytes, dtype=np.int16).astype(np.float32) / 32768.0
        elif sample_fmt == QAudioFormat.SampleFormat.Int32:
            arr = np.frombuffer(raw_bytes, dtype=np.int32).astype(np.float32) / 2147483648.0
        elif sample_fmt == QAudioFormat.SampleFormat.UInt8:
            arr = (np.frombuffer(raw_bytes, dtype=np.uint8).astype(np.float32) - 128.0) / 128.0
        else:
            return

        usable = (len(arr) // channels) * channels
        if usable <= 0:
            return
        arr = arr[:usable].reshape(-1, channels)
        mono = arr.mean(axis=1) if channels > 1 else arr[:, 0].copy()

        start_us = audio_buffer.startTime()
        dur_ms = (len(mono) / float(sr)) * 1000.0
        with self._lock:
            if start_us >= 0:
                start_ms = start_us / 1000.0
            elif self._chunks:
                start_ms = self._chunks[-1][1]
            else:
                start_ms = 0.0
            end_ms = start_ms + dur_ms

            # Handle backwards timestamp jumps cleanly (e.g., seek or loop)
            if self._chunks and start_ms < self._chunks[-1][0] - 250.0:
                self._chunks.clear()

            self._chunks.append((start_ms, end_ms, mono, sr))
            self._last_sample_rate = sr
            self._last_arrival_timer.restart()
            self._has_arrival = True

            cutoff = end_ms - self._max_duration_ms
            while len(self._chunks) > 1 and self._chunks[0][1] < cutoff:
                self._chunks.popleft()

    def read_window(self, target_pos_ms: float, num_samples: int = FFT_WINDOW_SAMPLES) -> Optional[PCMFrame]:
        with self._lock:
            if not self._chunks:
                return None

            sr = self._last_sample_rate
            all_chunks = list(self._chunks)

        # Concatenate recent PCM stream into contiguous timeline
        first_start = all_chunks[0][0]
        last_end = all_chunks[-1][1]
        concat = np.concatenate([c[2] for c in all_chunks])
        total_len = len(concat)
        if total_len == 0:
            return None

        # Check whether target playback position maps cleanly into buffered timeline
        if (first_start - 300.0) <= target_pos_ms <= (last_end + 300.0):
            # Estimate sample index directly from proportional/elapsed offset from buffer tail
            ms_from_end = max(0.0, last_end - target_pos_ms)
            end_idx = total_len - int(round((ms_from_end / 1000.0) * sr))
            end_idx = max(1, min(total_len, end_idx))
        else:
            # Fallback for codecs with non-zero stream timestamp offset: track latest tail smoothly
            end_idx = total_len

        start_idx = end_idx - num_samples
        if start_idx >= 0:
            window = concat[start_idx:end_idx]
        else:
            # Zero-pad left edge during very first 46ms of playback
            pad = np.zeros(-start_idx, dtype=np.float32)
            window = np.concatenate((pad, concat[:end_idx]))

        if len(window) < num_samples:
            pad = np.zeros(num_samples - len(window), dtype=np.float32)
            window = np.concatenate((pad, window))

        rms = float(np.sqrt(np.mean(window * window) + 1e-12))
        peak = float(np.max(np.abs(window)) + 1e-12)
        rms_db = max(-90.0, 20.0 * float(np.log10(rms)))
        peak_db = max(-90.0, 20.0 * float(np.log10(peak)))
        return PCMFrame(samples=window, sample_rate=sr, rms_db=rms_db, peak_db=peak_db)


class AudioEngine(QObject):
    """Unified audio playback engine exposing live PCM frames for real-time FFT analysis."""

    playback_state_changed = pyqtSignal(bool)  # True = playing
    position_changed = pyqtSignal(int)  # ms
    duration_changed = pyqtSignal(int)  # ms
    track_finished = pyqtSignal()
    volume_changed = pyqtSignal(float, bool)  # user_volume (0..1), muted
    error_occurred = pyqtSignal(str)

    def __init__(self, parent: Optional[QObject] = None) -> None:
        super().__init__(parent)
        self._player = QMediaPlayer(self)
        self._audio_output = QAudioOutput(self)
        self._player.setAudioOutput(self._audio_output)

        # Request Float32 44.1kHz stereo PCM tap simultaneously with speaker playback
        tap_fmt = QAudioFormat()
        tap_fmt.setSampleRate(AUDIO_SAMPLE_RATE)
        tap_fmt.setChannelCount(AUDIO_CHANNELS)
        tap_fmt.setSampleFormat(QAudioFormat.SampleFormat.Float)

        self._buffer_output = QAudioBufferOutput(tap_fmt, self)
        self._player.setAudioBufferOutput(self._buffer_output)
        self._pcm_buffer = PCMRingBuffer()

        self._target_volume = 0.78
        self._effective_volume = 0.78
        self._muted = False
        self._is_playing = False
        self._current_path: Optional[str] = None
        self._pending_seek_ms: Optional[int] = None

        self._pos_timer = QElapsedTimer()
        self._last_reported_pos_ms = 0

        self._vol_anim = QPropertyAnimation(self, b"effectiveVolume", self)
        self._vol_anim.setEasingCurve(QEasingCurve.Type.OutCubic)
        self._vol_anim.setDuration(150)
        self._vol_anim.finished.connect(self._on_volume_anim_finished)

        self._apply_hardware_volume(self._target_volume)

        # Connect Qt multimedia signals
        self._buffer_output.audioBufferReceived.connect(self._pcm_buffer.push_buffer)
        self._player.playbackStateChanged.connect(self._on_playback_state_changed)
        self._player.positionChanged.connect(self._on_position_changed)
        self._player.durationChanged.connect(self._on_duration_changed)
        self._player.mediaStatusChanged.connect(self._on_media_status_changed)
        self._player.errorOccurred.connect(self._on_error_occurred)

    @pyqtProperty(float)
    def effectiveVolume(self) -> float:
        return self._effective_volume

    @effectiveVolume.setter
    def effectiveVolume(self, value: float) -> None:
        self._effective_volume = max(0.0, min(1.0, float(value)))
        self._apply_hardware_volume(self._effective_volume)

    def _apply_hardware_volume(self, linear_ui_vol: float) -> None:
        # Perceptual loudness curve so low volume steps remain natural
        perceptual = max(0.0, min(1.0, linear_ui_vol)) ** 1.65
        self._audio_output.setVolume(perceptual)

    def _on_volume_anim_finished(self) -> None:
        if self._muted:
            self._audio_output.setMuted(True)

    def set_volume(self, volume: float, animate: bool = False) -> None:
        clamped = max(0.0, min(1.0, float(volume)))
        self._target_volume = clamped
        if self._muted and clamped > 0.0:
            self._muted = False
            self._audio_output.setMuted(False)

        self._vol_anim.stop()
        if animate:
            self._vol_anim.setDuration(140)
            self._vol_anim.setStartValue(self._effective_volume)
            self._vol_anim.setEndValue(0.0 if self._muted else clamped)
            self._vol_anim.start()
        else:
            self.effectiveVolume = 0.0 if self._muted else clamped

        self.volume_changed.emit(self._target_volume, self._muted)

    def set_muted(self, muted: bool, animate: bool = True) -> None:
        if self._muted == muted:
            return
        self._muted = muted
        self._vol_anim.stop()
        if muted:
            if animate:
                self._vol_anim.setDuration(140)
                self._vol_anim.setStartValue(self._effective_volume)
                self._vol_anim.setEndValue(0.0)
                self._vol_anim.start()
            else:
                self.effectiveVolume = 0.0
                self._audio_output.setMuted(True)
        else:
            self._audio_output.setMuted(False)
            if animate:
                self._vol_anim.setDuration(160)
                self._vol_anim.setStartValue(self._effective_volume)
                self._vol_anim.setEndValue(self._target_volume)
                self._vol_anim.start()
            else:
                self.effectiveVolume = self._target_volume

        self.volume_changed.emit(self._target_volume, self._muted)

    def toggle_mute(self) -> bool:
        self.set_muted(not self._muted, animate=True)
        return self._muted

    def volume(self) -> float:
        return self._target_volume

    def is_muted(self) -> bool:
        return self._muted

    def is_playing(self) -> bool:
        return self._is_playing

    def current_file(self) -> Optional[str]:
        return self._current_path

    def position_ms(self) -> int:
        return int(self._player.position())

    def duration_ms(self) -> int:
        return int(self._player.duration())

    def current_device_id(self) -> bytes:
        return bytes(self._audio_output.device().id())

    def set_audio_device(self, device: QAudioDevice) -> None:
        if not device.isNull():
            self._audio_output.setDevice(device)

    def load_and_play(self, file_path: str | Path, start_ms: int = 0, autoplay: bool = True) -> None:
        raw = str(file_path).strip()
        is_http = raw.startswith(("http://", "https://"))

        if not is_http:
            path = Path(raw)
            if not path.exists():
                self.error_occurred.emit(f"Audio file not found: {path.name}")
                return
            url = QUrl.fromLocalFile(str(path))
            self._current_path = str(path)
        else:
            url = QUrl(raw)
            self._current_path = raw

        self._pcm_buffer.clear()
        self._last_reported_pos_ms = max(0, start_ms)
        self._pending_seek_ms = max(0, start_ms) if start_ms > 0 else None
        self._pos_timer.restart()

        self._player.stop()
        self._player.setSource(url)
        if autoplay:
            self._player.play()

    def play(self) -> None:
        if self._current_path:
            self._pos_timer.restart()
            self._player.play()

    def pause(self) -> None:
        self._player.pause()

    def toggle_play_pause(self) -> None:
        if self._is_playing:
            self.pause()
        else:
            self.play()

    def stop(self) -> None:
        self._player.stop()
        self._pcm_buffer.clear()
        self._last_reported_pos_ms = 0
        self.position_changed.emit(0)

    def unload(self) -> None:
        """Stop playback and release file handles cleanly before exit."""
        self._player.stop()
        self._player.setSource(QUrl())
        self._pcm_buffer.clear()
        self._current_path = None

    def seek(self, position_ms: int) -> None:
        target = max(0, int(position_ms))
        dur = self._player.duration()
        if dur > 0:
            target = min(target, dur)
        self._pcm_buffer.clear()
        self._last_reported_pos_ms = target
        self._pos_timer.restart()
        self._player.setPosition(target)
        self.position_changed.emit(target)

    def get_realtime_pcm_frame(self, num_samples: int = FFT_WINDOW_SAMPLES) -> Optional[PCMFrame]:
        """Return exact time-aligned live PCM audio frame for FFT & bass analysis."""
        if not self._is_playing:
            return None
        elapsed = self._pos_timer.elapsed() if self._pos_timer.isValid() else 0
        interpolated_pos = self._last_reported_pos_ms + min(max(0, elapsed), 250)
        return self._pcm_buffer.read_window(float(interpolated_pos), num_samples=num_samples)

    def _on_playback_state_changed(self, state: QMediaPlayer.PlaybackState) -> None:
        playing = state == QMediaPlayer.PlaybackState.PlayingState
        self._is_playing = playing
        if playing:
            self._last_reported_pos_ms = int(self._player.position())
            self._pos_timer.restart()
        self.playback_state_changed.emit(playing)

    def _on_position_changed(self, pos_ms: int) -> None:
        self._last_reported_pos_ms = int(pos_ms)
        self._pos_timer.restart()
        self.position_changed.emit(int(pos_ms))

    def _on_duration_changed(self, dur_ms: int) -> None:
        self.duration_changed.emit(int(dur_ms))

    def _on_media_status_changed(self, status: QMediaPlayer.MediaStatus) -> None:
        if status in (
            QMediaPlayer.MediaStatus.LoadedMedia,
            QMediaPlayer.MediaStatus.BufferedMedia,
        ):
            if self._pending_seek_ms is not None and self._pending_seek_ms > 0:
                seek_to = self._pending_seek_ms
                self._pending_seek_ms = None
                self._player.setPosition(seek_to)
                self._last_reported_pos_ms = seek_to
                self._pos_timer.restart()
        elif status == QMediaPlayer.MediaStatus.EndOfMedia:
            self._pcm_buffer.clear()
            self.track_finished.emit()

    def _on_error_occurred(self, _error: QMediaPlayer.Error, error_string: str) -> None:
        msg = error_string.strip() or "Failed to play audio track."
        self.error_occurred.emit(msg)
