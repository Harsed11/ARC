"""Independent Peak Hold ballistics engine for spectrum and bass meters."""

from __future__ import annotations

import numpy as np


class PeakHoldSystem:
    """Tracks per-band peak indicators with instant rise, hold phase, and gravity fall."""

    def __init__(
        self,
        num_bars: int,
        hold_seconds: float = 0.42,
        gravity: float = 2.1,
    ) -> None:
        self.num_bars = max(1, num_bars)
        self.hold_seconds = hold_seconds
        self.gravity = gravity
        self.peaks = np.zeros(self.num_bars, dtype=np.float32)
        self.hold_timers = np.zeros(self.num_bars, dtype=np.float32)
        self.velocities = np.zeros(self.num_bars, dtype=np.float32)

    def resize(self, num_bars: int) -> None:
        if num_bars == self.num_bars:
            return
        self.num_bars = max(1, num_bars)
        self.peaks = np.zeros(self.num_bars, dtype=np.float32)
        self.hold_timers = np.zeros(self.num_bars, dtype=np.float32)
        self.velocities = np.zeros(self.num_bars, dtype=np.float32)

    def reset(self) -> None:
        self.peaks.fill(0.0)
        self.hold_timers.fill(0.0)
        self.velocities.fill(0.0)

    def update(self, values: np.ndarray, dt: float) -> np.ndarray:
        """Advance peak hold state given current bar levels in [0, 1] and frame delta dt."""
        if len(values) != self.num_bars:
            self.resize(len(values))

        dt = max(0.001, min(0.1, float(dt)))
        vals = np.clip(values, 0.0, 1.0)

        # Instant upward jump on new maximum
        risen = vals >= self.peaks
        self.peaks[risen] = vals[risen]
        self.hold_timers[risen] = self.hold_seconds
        self.velocities[risen] = 0.0

        # Falling / holding bands
        below = ~risen
        still_holding = below & (self.hold_timers > 0.0)
        self.hold_timers[still_holding] = np.maximum(
            0.0, self.hold_timers[still_holding] - dt
        )

        dropping = below & (self.hold_timers <= 0.0)
        if np.any(dropping):
            self.velocities[dropping] += self.gravity * dt
            new_peaks = self.peaks[dropping] - self.velocities[dropping] * dt
            self.peaks[dropping] = np.maximum(vals[dropping], np.maximum(0.0, new_peaks))

        return self.peaks.copy()
