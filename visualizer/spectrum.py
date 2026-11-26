"""Real-time FFT spectrum DSP for Mode 01 (Spectrum Analyzer) and Mode 03 (Full Spectrum)."""

from __future__ import annotations

from typing import Optional

import numpy as np

from config import (
    AUDIO_SAMPLE_RATE,
    FFT_SIZE,
    FFT_WINDOW_SAMPLES,
    FULL_SPECTRUM_BAR_COUNT,
    SPECTRUM_BAR_COUNT,
)


class SpectrumAnalyzerDSP:
    """Computes log-spaced frequency band magnitudes with perceptual weighting and smoothing."""

    def __init__(
        self,
        num_bars: int = SPECTRUM_BAR_COUNT,
        min_freq: float = 28.0,
        max_freq: float = 18000.0,
        sample_rate: int = AUDIO_SAMPLE_RATE,
        fft_size: int = FFT_SIZE,
    ) -> None:
        self.num_bars = num_bars
        self.min_freq = min_freq
        self.max_freq = max_freq
        self.sample_rate = sample_rate
        self.fft_size = fft_size

        self._window = np.hanning(FFT_WINDOW_SAMPLES).astype(np.float32)
        self._coherent_gain = float(np.sum(self._window)) / 2.0
        self._levels = np.zeros(num_bars, dtype=np.float32)
        self._rebuild_band_table(sample_rate)

    def _rebuild_band_table(self, sample_rate: int) -> None:
        self.sample_rate = sample_rate
        nyquist = sample_rate * 0.5
        hi = min(self.max_freq, nyquist * 0.96)
        lo = max(18.0, min(self.min_freq, hi * 0.5))

        edges = np.geomspace(lo, hi, self.num_bars + 1)
        self.band_centers = np.sqrt(edges[:-1] * edges[1:])
        self.band_edges = edges
        self.freqs = np.fft.rfftfreq(self.fft_size, d=1.0 / sample_rate)

        # +2.6 dB/octave pink-tilt compensation around 700 Hz for balanced musical response
        octaves = np.log2(np.maximum(self.band_centers, 20.0) / 700.0)
        self._tilt_db = octaves * 2.6

        # Precompute bin slices / interpolation indices per band
        self._band_bins: list[tuple[int, int, float]] = []
        df = sample_rate / float(self.fft_size)
        max_bin = len(self.freqs) - 1
        for i in range(self.num_bars):
            b0 = int(np.floor(edges[i] / df))
            b1 = int(np.ceil(edges[i + 1] / df))
            b0 = max(1, min(max_bin, b0))
            b1 = max(b0, min(max_bin, b1))
            center_bin = float(self.band_centers[i] / df)
            self._band_bins.append((b0, b1, center_bin))

    def process(self, samples: Optional[np.ndarray], sample_rate: int, dt: float) -> np.ndarray:
        """Analyze live PCM samples and return smoothed normalized bar levels in [0, 1]."""
        dt = max(0.001, min(0.1, float(dt)))

        if samples is None or len(samples) == 0:
            # Smooth exponential decay to rest when paused/stopped
            decay = float(np.exp(-dt / 0.11))
            self._levels *= decay
            self._levels[self._levels < 0.003] = 0.0
            return self._levels.copy()

        if sample_rate != self.sample_rate:
            self._rebuild_band_table(sample_rate)

        n = len(samples)
        if n != len(self._window):
            self._window = np.hanning(n).astype(np.float32)
            self._coherent_gain = max(1e-6, float(np.sum(self._window)) / 2.0)

        windowed = samples * self._window
        spectrum = np.abs(np.fft.rfft(windowed, n=self.fft_size)) / self._coherent_gain

        raw_mag = np.empty(self.num_bars, dtype=np.float32)
        for i, (b0, b1, center_bin) in enumerate(self._band_bins):
            if b1 > b0 + 1:
                # RMS energy over bins inside wide high-frequency band
                seg = spectrum[b0 : b1 + 1]
                raw_mag[i] = float(np.sqrt(np.mean(seg * seg)))
            else:
                # Linearly interpolate exact center frequency bin for crisp low-end separation
                lo_idx = max(1, min(len(spectrum) - 2, int(np.floor(center_bin))))
                frac = max(0.0, min(1.0, center_bin - lo_idx))
                raw_mag[i] = float(spectrum[lo_idx] * (1.0 - frac) + spectrum[lo_idx + 1] * frac)

        # Convert amplitude to dBFS with dynamic noise floor compression
        db = 20.0 * np.log10(np.maximum(raw_mag, 1e-6)) + self._tilt_db
        floor_db = -62.0
        ceil_db = -4.0
        target = np.clip((db - floor_db) / (ceil_db - floor_db), 0.0, 1.0)
        # Mild contrast shaping so quiet detail breathes without pinning loud sections
        target = np.power(target, 1.15).astype(np.float32)

        # Frame-rate-independent asymmetric ballistics (fast attack, smooth release)
        attack_alpha = 1.0 - float(np.exp(-dt / 0.018))
        release_alpha = 1.0 - float(np.exp(-dt / 0.125))
        rising = target > self._levels
        alpha = np.where(rising, attack_alpha, release_alpha)
        self._levels = self._levels + (target - self._levels) * alpha
        self._levels[self._levels < 0.002] = 0.0
        return self._levels.copy()

    def reset(self) -> None:
        self._levels.fill(0.0)


def create_full_spectrum_dsp() -> SpectrumAnalyzerDSP:
    """Factory for Mode 03 Full Spectrum analyzer (22 Hz – 20 kHz, 56 bands)."""
    return SpectrumAnalyzerDSP(
        num_bars=FULL_SPECTRUM_BAR_COUNT,
        min_freq=22.0,
        max_freq=20000.0,
    )
