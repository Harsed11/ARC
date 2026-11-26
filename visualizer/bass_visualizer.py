"""Real-time low-frequency & kick transient DSP for Mode 02 (Bass Visualizer)."""

from __future__ import annotations

from typing import Optional

import numpy as np

from config import AUDIO_SAMPLE_RATE, BASS_BAR_COUNT, FFT_SIZE, FFT_WINDOW_SAMPLES


class BassVisualizerDSP:
    """Sub-bass & kick-drum pulse analyzer covering 22 Hz – 240 Hz."""

    def __init__(
        self,
        num_bars: int = BASS_BAR_COUNT,
        min_freq: float = 22.0,
        max_freq: float = 240.0,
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
        self._kick_envelope = 0.0
        self._baseline_low = 0.0
        self._rebuild_bins(sample_rate)

    def _rebuild_bins(self, sample_rate: int) -> None:
        self.sample_rate = sample_rate
        self.band_centers = np.geomspace(self.min_freq, self.max_freq, self.num_bars)
        df = sample_rate / float(self.fft_size)
        self._center_bins = self.band_centers / df
        # Kick-drum core band indices (32 Hz – 105 Hz)
        self._kick_lo = max(1, int(np.floor(32.0 / df)))
        self._kick_hi = max(self._kick_lo + 1, int(np.ceil(105.0 / df)))

    @property
    def kick_intensity(self) -> float:
        """Current kick/sub-bass transient punch level in [0, 1]."""
        return float(self._kick_envelope)

    def process(self, samples: Optional[np.ndarray], sample_rate: int, dt: float) -> np.ndarray:
        dt = max(0.001, min(0.1, float(dt)))

        if samples is None or len(samples) == 0:
            decay = float(np.exp(-dt / 0.10))
            self._levels *= decay
            self._kick_envelope *= float(np.exp(-dt / 0.09))
            self._baseline_low *= decay
            self._levels[self._levels < 0.003] = 0.0
            return self._levels.copy()

        if sample_rate != self.sample_rate:
            self._rebuild_bins(sample_rate)

        n = len(samples)
        if n != len(self._window):
            self._window = np.hanning(n).astype(np.float32)
            self._coherent_gain = max(1e-6, float(np.sum(self._window)) / 2.0)

        windowed = samples * self._window
        spectrum = np.abs(np.fft.rfft(windowed, n=self.fft_size)) / self._coherent_gain

        # High-precision linear interpolation across low-frequency bins
        raw_low = np.empty(self.num_bars, dtype=np.float32)
        max_idx = len(spectrum) - 2
        for i, cbin in enumerate(self._center_bins):
            lo = max(1, min(max_idx, int(np.floor(cbin))))
            frac = max(0.0, min(1.0, float(cbin - lo)))
            raw_low[i] = float(spectrum[lo] * (1.0 - frac) + spectrum[lo + 1] * frac)

        # Kick/sub-bass transient detection from real low-band energy
        kick_energy = float(np.sqrt(np.mean(spectrum[self._kick_lo : self._kick_hi] ** 2) + 1e-12))
        self._baseline_low = self._baseline_low * 0.90 + kick_energy * 0.10
        transient_ratio = (kick_energy - self._baseline_low * 0.95) / max(self._baseline_low, 0.015)
        instant_punch = float(np.clip(transient_ratio * 0.75, 0.0, 1.0))

        # Energetic kick envelope: fast snap up, punchy release
        if instant_punch > self._kick_envelope:
            self._kick_envelope = self._kick_envelope + (instant_punch - self._kick_envelope) * (
                1.0 - float(np.exp(-dt / 0.012))
            )
        else:
            self._kick_envelope *= float(np.exp(-dt / 0.095))

        db = 20.0 * np.log10(np.maximum(raw_low, 1e-6))
        floor_db = -56.0
        ceil_db = -3.0
        norm = np.clip((db - floor_db) / (ceil_db - floor_db), 0.0, 1.0)

        # Emphasize sub/kick bands (28–110 Hz) gently when real bass transients fire
        sub_weight = np.exp(-0.5 * ((self.band_centers - 62.0) / 48.0) ** 2).astype(np.float32)
        boosted = np.clip(norm * (0.86 + 0.34 * self._kick_envelope * sub_weight), 0.0, 1.0)
        target = np.power(boosted, 1.08).astype(np.float32)

        # Energetic yet fluid response
        attack_alpha = 1.0 - float(np.exp(-dt / 0.014))
        release_alpha = 1.0 - float(np.exp(-dt / 0.115))
        rising = target > self._levels
        alpha = np.where(rising, attack_alpha, release_alpha)
        self._levels = self._levels + (target - self._levels) * alpha
        self._levels[self._levels < 0.002] = 0.0
        return self._levels.copy()

    def reset(self) -> None:
        self._levels.fill(0.0)
        self._kick_envelope = 0.0
        self._baseline_low = 0.0
