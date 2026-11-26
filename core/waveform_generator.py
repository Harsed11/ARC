"""Background real-audio waveform amplitude extraction and disk caching."""

from __future__ import annotations

import hashlib
import os
import wave
from pathlib import Path
from typing import Optional

import numpy as np
from PyQt6.QtCore import QEventLoop, QObject, QThread, QUrl, pyqtSignal
from PyQt6.QtMultimedia import QAudioDecoder, QAudioFormat

from config import WAVEFORM_BAR_COUNT, WAVEFORM_CACHE_DIR


def waveform_cache_path(file_path: str | Path, num_bars: int = WAVEFORM_BAR_COUNT) -> Path:
    """Compute deterministic cache file path keyed by path, size, and mtime."""
    p = Path(file_path)
    try:
        st = p.stat()
        key = f"{os.path.normcase(str(p.resolve()))}|{st.st_size}|{st.st_mtime_ns}|{num_bars}"
    except OSError:
        key = f"{file_path}|{num_bars}"
    digest = hashlib.sha1(key.encode("utf-8", errors="ignore")).hexdigest()
    return WAVEFORM_CACHE_DIR / f"{digest}.npy"


def load_cached_waveform(file_path: str | Path, num_bars: int = WAVEFORM_BAR_COUNT) -> Optional[np.ndarray]:
    """Load precomputed waveform bars from disk if present and valid."""
    cache_file = waveform_cache_path(file_path, num_bars=num_bars)
    if not cache_file.exists():
        return None
    try:
        arr = np.load(str(cache_file))
        if isinstance(arr, np.ndarray) and arr.shape == (num_bars,):
            return arr.astype(np.float32)
    except Exception:
        pass
    return None


def _downsample_to_bars(mono_samples: np.ndarray, num_bars: int) -> np.ndarray:
    """Split decoded mono PCM signal into intervals and compute perceptual amplitude bars."""
    n = len(mono_samples)
    if n == 0:
        return np.full(num_bars, 0.08, dtype=np.float32)

    if n < num_bars:
        pad = np.zeros(num_bars - n, dtype=np.float32)
        mono_samples = np.concatenate((mono_samples, pad))
        n = num_bars

    # Vectorized chunking via array_split or even strided slices
    step = n // num_bars
    usable = step * num_bars
    reshaped = mono_samples[:usable].reshape(num_bars, step)
    rms = np.sqrt(np.mean(reshaped * reshaped, axis=1) + 1e-12)
    peaks = np.max(np.abs(reshaped), axis=1)
    combined = 0.65 * rms + 0.35 * peaks

    ref = float(np.percentile(combined, 99.0))
    if ref < 1e-6:
        return np.full(num_bars, 0.08, dtype=np.float32)

    norm = np.clip(combined / ref, 0.0, 1.0)
    shaped = np.power(norm, 0.72)
    return np.clip(shaped * 0.94 + 0.06, 0.06, 1.0).astype(np.float32)


def _decode_wav_fast(file_path: Path, num_bars: int) -> Optional[np.ndarray]:
    """Ultra-fast pure Python+NumPy path for uncompressed PCM WAV files."""
    if file_path.suffix.lower() != ".wav":
        return None
    try:
        with wave.open(str(file_path), "rb") as w:
            if w.getcomptype() != "NONE":
                return None
            sampwidth = w.getsampwidth()
            channels = max(1, w.getnchannels())
            nframes = w.getnframes()
            if nframes <= 0 or sampwidth not in (1, 2, 4):
                return None
            raw = w.readframes(nframes)
    except Exception:
        return None

    if sampwidth == 1:
        arr = (np.frombuffer(raw, dtype=np.uint8).astype(np.float32) - 128.0) / 128.0
    elif sampwidth == 2:
        arr = np.frombuffer(raw, dtype=np.int16).astype(np.float32) / 32768.0
    else:
        arr = np.frombuffer(raw, dtype=np.int32).astype(np.float32) / 2147483648.0

    usable = (len(arr) // channels) * channels
    if usable <= 0:
        return None
    arr = arr[:usable].reshape(-1, channels)
    mono = arr.mean(axis=1) if channels > 1 else arr[:, 0]
    return _downsample_to_bars(mono, num_bars)


def _decode_via_qt_decoder(file_path: Path, num_bars: int) -> Optional[np.ndarray]:
    """Universal FFmpeg-backed QAudioDecoder path for MP3, FLAC, OGG, M4A, OPUS, etc."""
    fmt = QAudioFormat()
    fmt.setSampleRate(11025)  # Low target rate speeds up envelope calculation 4x cleanly
    fmt.setChannelCount(1)
    fmt.setSampleFormat(QAudioFormat.SampleFormat.Float)

    decoder = QAudioDecoder()
    decoder.setAudioFormat(fmt)
    decoder.setSource(QUrl.fromLocalFile(str(file_path)))

    loop = QEventLoop()
    chunks: list[np.ndarray] = []
    state = {"done": False, "failed": False}

    def on_ready() -> None:
        while decoder.bufferAvailable():
            buf = decoder.read()
            if not buf.isValid() or buf.frameCount() <= 0:
                continue
            bfmt = buf.format()
            sf = bfmt.sampleFormat()
            ch = max(1, bfmt.channelCount())
            raw = bytes(buf.data())
            if not raw:
                continue
            if sf == QAudioFormat.SampleFormat.Float:
                arr = np.frombuffer(raw, dtype=np.float32)
            elif sf == QAudioFormat.SampleFormat.Int16:
                arr = np.frombuffer(raw, dtype=np.int16).astype(np.float32) / 32768.0
            elif sf == QAudioFormat.SampleFormat.Int32:
                arr = np.frombuffer(raw, dtype=np.int32).astype(np.float32) / 2147483648.0
            else:
                arr = (np.frombuffer(raw, dtype=np.uint8).astype(np.float32) - 128.0) / 128.0
            usable = (len(arr) // ch) * ch
            if usable > 0:
                arr = arr[:usable].reshape(-1, ch)
                chunks.append(arr.mean(axis=1) if ch > 1 else arr[:, 0].copy())

    def on_finished() -> None:
        if state["done"]:
            return
        state["done"] = True
        on_ready()
        loop.quit()

    def on_error(_err: QAudioDecoder.Error) -> None:
        if state["done"]:
            return
        state["done"] = True
        state["failed"] = True
        loop.quit()

    decoder.bufferReady.connect(on_ready)
    decoder.finished.connect(on_finished)
    decoder.error.connect(on_error)
    decoder.start()

    if not state["done"]:
        loop.exec()

    decoder.stop()
    decoder.setSource(QUrl())
    decoder.deleteLater()

    if state["failed"] and not chunks:
        return None
    if not chunks:
        return None
    mono = np.concatenate(chunks)
    return _downsample_to_bars(mono, num_bars)


def compute_and_cache_waveform(file_path: str | Path, num_bars: int = WAVEFORM_BAR_COUNT) -> Optional[np.ndarray]:
    """Compute real waveform bars from audio file and cache to cache/waveforms/."""
    cached = load_cached_waveform(file_path, num_bars=num_bars)
    if cached is not None:
        return cached

    path = Path(file_path)
    if not path.exists():
        return None

    bars = _decode_wav_fast(path, num_bars)
    if bars is None:
        bars = _decode_via_qt_decoder(path, num_bars)
    if bars is None:
        return None

    WAVEFORM_CACHE_DIR.mkdir(parents=True, exist_ok=True)
    cache_file = waveform_cache_path(path, num_bars=num_bars)
    try:
        np.save(str(cache_file), bars)
    except OSError:
        pass
    return bars


class _WaveformWorker(QThread):
    """Background worker thread decoding one track's waveform without blocking UI."""

    ready = pyqtSignal(str, object)  # file_path, np.ndarray

    def __init__(self, file_path: str, num_bars: int = WAVEFORM_BAR_COUNT) -> None:
        super().__init__()
        self.file_path = file_path
        self.num_bars = num_bars

    def run(self) -> None:
        bars = compute_and_cache_waveform(self.file_path, num_bars=self.num_bars)
        if bars is not None and not self.isInterruptionRequested():
            self.ready.emit(self.file_path, bars)


class WaveformGenerator(QObject):
    """Coordinates cached and asynchronous real-audio waveform generation."""

    waveform_ready = pyqtSignal(str, object)  # file_path, np.ndarray

    def __init__(self, parent: Optional[QObject] = None) -> None:
        super().__init__(parent)
        self._active_worker: Optional[_WaveformWorker] = None
        self._retired_workers: list[_WaveformWorker] = []
        self._active_path: Optional[str] = None

    def request_waveform(self, file_path: str, num_bars: int = WAVEFORM_BAR_COUNT) -> None:
        cached = load_cached_waveform(file_path, num_bars=num_bars)
        if cached is not None:
            self.waveform_ready.emit(file_path, cached)
            return

        if self._active_path == file_path and self._active_worker and self._active_worker.isRunning():
            return

        if self._active_worker and self._active_worker.isRunning():
            self._active_worker.requestInterruption()
            self._retired_workers.append(self._active_worker)

        self._active_path = file_path
        worker = _WaveformWorker(file_path, num_bars=num_bars)
        worker.ready.connect(self._on_worker_ready)
        worker.finished.connect(self._cleanup_finished_worker)
        self._active_worker = worker
        worker.start()

    def _on_worker_ready(self, file_path: str, bars: object) -> None:
        if file_path == self._active_path:
            self.waveform_ready.emit(file_path, bars)

    def _cleanup_finished_worker(self) -> None:
        worker = self.sender()
        if isinstance(worker, _WaveformWorker):
            if worker in self._retired_workers:
                self._retired_workers.remove(worker)
            if worker is self._active_worker:
                self._active_worker = None
            worker.deleteLater()

    def shutdown(self) -> None:
        workers = list(self._retired_workers)
        if self._active_worker:
            workers.append(self._active_worker)
        for w in workers:
            if w.isRunning():
                w.requestInterruption()
                w.quit()
                w.wait(1200)
