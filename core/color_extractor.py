"""Dominant vibrant accent color extraction from album artwork using NumPy."""

from __future__ import annotations

import colorsys
from pathlib import Path
from typing import Optional

import numpy as np
from PyQt6.QtCore import Qt
from PyQt6.QtGui import QColor, QImage

from config import PALETTE


def _qimage_to_rgb_array(image: QImage) -> Optional[np.ndarray]:
    if image.isNull():
        return None
    scaled = image.scaled(
        64,
        64,
        Qt.AspectRatioMode.IgnoreAspectRatio,
        Qt.TransformationMode.FastTransformation,
    ).convertToFormat(QImage.Format.Format_RGBA8888)
    ptr = scaled.bits()
    ptr.setsize(scaled.sizeInBytes())
    arr = np.frombuffer(ptr, dtype=np.uint8).reshape((scaled.height(), scaled.width(), 4))
    # Ignore transparent pixels if PNG has alpha mask
    alpha = arr[:, :, 3]
    rgb = arr[:, :, :3].astype(np.float32) / 255.0
    mask = alpha > 128
    if not np.any(mask):
        return None
    return rgb[mask]


def extract_dominant_color_from_bytes(
    image_bytes: bytes,
    fallback: str = PALETTE.accent_default,
) -> str:
    """Extract a readable, refined accent color from raw album art bytes."""
    if not image_bytes:
        return fallback
    img = QImage.fromData(image_bytes)
    return extract_dominant_color_from_qimage(img, fallback=fallback)


def extract_dominant_color_from_file(
    path: Path | str,
    fallback: str = PALETTE.accent_default,
) -> str:
    """Extract a readable, refined accent color from an artwork image file."""
    img = QImage(str(path))
    return extract_dominant_color_from_qimage(img, fallback=fallback)


def extract_dominant_color_from_qimage(
    image: QImage,
    fallback: str = PALETTE.accent_default,
) -> str:
    """Vectorized HSV histogram clustering + dark-UI legibility clamping."""
    pixels = _qimage_to_rgb_array(image)
    if pixels is None or len(pixels) == 0:
        return fallback

    r, g, b = pixels[:, 0], pixels[:, 1], pixels[:, 2]
    cmax = np.max(pixels, axis=1)
    cmin = np.min(pixels, axis=1)
    delta = cmax - cmin

    sat = np.where(cmax > 1e-6, delta / np.maximum(cmax, 1e-6), 0.0)
    val = cmax

    # Filter out pure dark shadow, washed-out highlights, and neutral grays
    vibrant_mask = (sat >= 0.22) & (val >= 0.20) & (val <= 0.96)
    if np.count_nonzero(vibrant_mask) < 16:
        # Relax slightly if artwork is mostly desaturated
        vibrant_mask = (sat >= 0.12) & (val >= 0.18)
    if np.count_nonzero(vibrant_mask) < 8:
        return fallback

    vr = r[vibrant_mask]
    vg = g[vibrant_mask]
    vb = b[vibrant_mask]
    vs = sat[vibrant_mask]
    vv = val[vibrant_mask]
    vdelta = delta[vibrant_mask]
    vcmax = cmax[vibrant_mask]

    # Compute Hue in [0, 1)
    hue = np.zeros_like(vcmax)
    nonzero = vdelta > 1e-6
    r_dom = (vcmax == vr) & nonzero
    g_dom = (vcmax == vg) & nonzero
    b_dom = (vcmax == vb) & nonzero
    hue[r_dom] = ((vg[r_dom] - vb[r_dom]) / vdelta[r_dom]) % 6.0
    hue[g_dom] = ((vb[g_dom] - vr[g_dom]) / vdelta[g_dom]) + 2.0
    hue[b_dom] = ((vr[b_dom] - vg[b_dom]) / vdelta[b_dom]) + 4.0
    hue = (hue / 6.0) % 1.0

    # Quantize hue into 24 bins weighted by saturation * perceptual brightness
    weights = (vs ** 1.4) * (0.4 + 0.6 * vv)
    bin_idx = np.clip((hue * 24.0).astype(np.int32), 0, 23)
    bin_scores = np.bincount(bin_idx, weights=weights, minlength=24)

    # Smooth adjacent circular bins so near-boundary hues merge cleanly
    smoothed = (
        np.roll(bin_scores, 1) * 0.25
        + bin_scores * 0.50
        + np.roll(bin_scores, -1) * 0.25
    )
    best_bin = int(np.argmax(smoothed))

    # Select pixels belonging to best bin +/- 1 circularly
    dist = np.abs(bin_idx - best_bin)
    dist = np.minimum(dist, 24 - dist)
    cluster_mask = dist <= 1
    if not np.any(cluster_mask):
        return fallback

    cw = weights[cluster_mask]
    mean_r = float(np.average(vr[cluster_mask], weights=cw))
    mean_g = float(np.average(vg[cluster_mask], weights=cw))
    mean_b = float(np.average(vb[cluster_mask], weights=cw))

    return refine_accent_for_dark_ui(mean_r, mean_g, mean_b)


def refine_accent_for_dark_ui(r: float, g: float, b: float) -> str:
    """Normalize saturation and luminance so accent stays crisp on #090A0C / #121417."""
    h, l, s = colorsys.rgb_to_hls(
        max(0.0, min(1.0, r)),
        max(0.0, min(1.0, g)),
        max(0.0, min(1.0, b)),
    )
    # Keep vividness disciplined (never neon pastel or muddy brown)
    s = max(0.56, min(0.92, s))
    # Guarantee high readability on dark obsidian backgrounds
    # Yellow/amber/cyan hues have higher perceived brightness than deep blue/violet
    rr, gg, bb = colorsys.hls_to_rgb(h, 0.55, s)
    luma = 0.2126 * rr + 0.7152 * gg + 0.0722 * bb
    if luma < 0.34:
        l_target = max(0.58, min(0.70, l + 0.16))
    elif luma > 0.70:
        l_target = max(0.46, min(0.56, l))
    else:
        l_target = max(0.50, min(0.62, l))

    fr, fg, fb = colorsys.hls_to_rgb(h, l_target, s)
    color = QColor.fromRgbF(fr, fg, fb)
    return color.name().upper()
