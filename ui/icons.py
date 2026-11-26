"""Precision vector icon renderer, ARC brand mark generator, and fallback cover loader."""

from __future__ import annotations

import math
from pathlib import Path
from typing import Optional

from PyQt6.QtCore import QPointF, QRectF, Qt
from PyQt6.QtGui import (
    QColor,
    QFont,
    QIcon,
    QImage,
    QLinearGradient,
    QPainter,
    QPainterPath,
    QPen,
    QPixmap,
    QPolygonF,
)

from config import ICONS_DIR, IMAGES_DIR, IS_FROZEN, MONO_FONT_FAMILY, PALETTE, RUNTIME_ICONS_DIR

_FALLBACK_ART_CACHE: dict[tuple[int, int], QPixmap] = {}
_WORDMARK_CACHE: dict[tuple[int, int], QPixmap] = {}
_COVER_TEMPLATE_CACHE: dict[int, tuple] = {}
_WORDMARK_TEMPLATE_CACHE: dict[int, tuple] = {}
_MAX_DYNAMIC_CACHE_ENTRIES = 64


def _quantize_accent(accent: str | QColor | None) -> tuple[QColor, int]:
    """Return quantized (QColor, key) at 8-unit step granularity for smooth cached recoloring."""
    col = QColor(accent) if not isinstance(accent, QColor) else QColor(accent)
    if not col.isValid():
        col = QColor(PALETTE.accent_default)
    r = min(255, (col.red() + 4) & ~7)
    g = min(255, (col.green() + 4) & ~7)
    b = min(255, (col.blue() + 4) & ~7)
    return QColor(r, g, b), (r << 16) | (g << 8) | b


def _prepare_recolor_template(image: QImage) -> tuple:
    """Precompute float32 metallic hue-preservation channels for fast NumPy tinting."""
    import numpy as np

    rgba = image.convertToFormat(QImage.Format.Format_RGBA8888)
    w, h = rgba.width(), rgba.height()
    ptr = rgba.bits()
    ptr.setsize(rgba.sizeInBytes())
    arr = np.frombuffer(ptr, dtype=np.uint8).reshape((h, w, 4)).copy()

    rgb = arr[:, :, :3].astype(np.float32) / 255.0
    alpha = arr[:, :, 3:4]
    cmax = rgb.max(axis=2)
    cmin = rgb.min(axis=2)
    sat = np.where(cmax > 1e-5, (cmax - cmin) / np.maximum(cmax, 1e-5), 0.0)
    color_weight = np.clip(sat * 1.35, 0.0, 1.0)[:, :, None]
    white_core = (np.clip((cmin - 0.35) / 0.65, 0.0, 1.0) * 0.75)[:, :, None]
    cmax_3d = cmax[:, :, None]
    return w, h, rgb, alpha, cmax_3d, color_weight, white_core


def _recolor_from_template(template: tuple, accent: QColor, dpr: float) -> QPixmap:
    """Recolor a prepared RGBA template to *accent* while keeping obsidian shadows and white specular highlights."""
    import numpy as np

    w, h, rgb, alpha, cmax_3d, color_weight, white_core = template
    accent_vec = np.array(
        [accent.redF(), accent.greenF(), accent.blueF()],
        dtype=np.float32,
    ).reshape((1, 1, 3))

    tinted = cmax_3d * accent_vec
    out_rgb = rgb * (1.0 - color_weight) + tinted * color_weight
    out_rgb = np.clip(out_rgb * (1.0 - white_core) + rgb * white_core, 0.0, 1.0)

    out_rgba = np.empty((h, w, 4), dtype=np.uint8)
    out_rgba[:, :, :3] = (out_rgb * 255.0 + 0.5).astype(np.uint8)
    out_rgba[:, :, 3:4] = alpha

    out_img = QImage(
        out_rgba.data,
        w,
        h,
        w * 4,
        QImage.Format.Format_RGBA8888,
    ).copy()
    pm = QPixmap.fromImage(out_img)
    pm.setDevicePixelRatio(dpr)
    return pm


def _cache_put(cache: dict, key: tuple[int, int], value: QPixmap) -> None:
    if len(cache) >= _MAX_DYNAMIC_CACHE_ENTRIES:
        cache.pop(next(iter(cache)))
    cache[key] = value


def _make_pixmap(size: int, dpr: float = 2.0) -> QPixmap:
    pm = QPixmap(int(size * dpr), int(size * dpr))
    pm.setDevicePixelRatio(dpr)
    pm.fill(Qt.GlobalColor.transparent)
    return pm


def draw_icon_pixmap(
    name: str,
    size: int = 18,
    color: str | QColor = PALETTE.text_primary,
    stroke_width: float = 1.7,
) -> QPixmap:
    """Render crisp HiDPI vector icons without relying on generic Qt system icons."""
    pm = _make_pixmap(size, dpr=2.0)
    p = QPainter(pm)
    p.setRenderHint(QPainter.RenderHint.Antialiasing, True)

    col = QColor(color)
    pen = QPen(col, stroke_width, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap, Qt.PenJoinStyle.RoundJoin)
    p.setPen(pen)
    p.setBrush(Qt.BrushStyle.NoBrush)

    s = float(size)
    u = s / 24.0  # normalized 24x24 viewbox

    if name == "arc":
        # Open circular arc + geometric lambda A + micro spectrum ticks
        arc_pen = QPen(col, 2.0 * u, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap)
        p.setPen(arc_pen)
        p.drawArc(QRectF(2.6 * u, 2.6 * u, 18.8 * u, 18.8 * u), -35 * 16, 250 * 16)
        p.drawLine(QPointF(8.2 * u, 15.8 * u), QPointF(12.0 * u, 7.6 * u))
        p.drawLine(QPointF(12.0 * u, 7.6 * u), QPointF(15.8 * u, 15.8 * u))
        p.setPen(QPen(col, 1.5 * u, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap))
        p.drawLine(QPointF(9.5 * u, 18.5 * u), QPointF(9.5 * u, 16.8 * u))
        p.drawLine(QPointF(12.0 * u, 18.8 * u), QPointF(12.0 * u, 15.6 * u))
        p.drawLine(QPointF(14.5 * u, 18.5 * u), QPointF(14.5 * u, 16.8 * u))

    elif name == "play":
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(col)
        poly = QPolygonF(
            [
                QPointF(7.2 * u, 5.2 * u),
                QPointF(19.2 * u, 12.0 * u),
                QPointF(7.2 * u, 18.8 * u),
            ]
        )
        p.drawPolygon(poly)

    elif name == "pause":
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(col)
        p.drawRoundedRect(QRectF(6.5 * u, 5.5 * u, 3.8 * u, 13.0 * u), 1.0 * u, 1.0 * u)
        p.drawRoundedRect(QRectF(13.7 * u, 5.5 * u, 3.8 * u, 13.0 * u), 1.0 * u, 1.0 * u)

    elif name == "stop":
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(col)
        p.drawRoundedRect(QRectF(6.5 * u, 6.5 * u, 11.0 * u, 11.0 * u), 1.5 * u, 1.5 * u)

    elif name == "next":
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(col)
        poly = QPolygonF(
            [
                QPointF(5.5 * u, 5.8 * u),
                QPointF(15.2 * u, 12.0 * u),
                QPointF(5.5 * u, 18.2 * u),
            ]
        )
        p.drawPolygon(poly)
        p.drawRoundedRect(QRectF(16.8 * u, 5.8 * u, 2.3 * u, 12.4 * u), 0.8 * u, 0.8 * u)

    elif name == "prev":
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(col)
        p.drawRoundedRect(QRectF(4.9 * u, 5.8 * u, 2.3 * u, 12.4 * u), 0.8 * u, 0.8 * u)
        poly = QPolygonF(
            [
                QPointF(18.5 * u, 5.8 * u),
                QPointF(8.8 * u, 12.0 * u),
                QPointF(18.5 * u, 18.2 * u),
            ]
        )
        p.drawPolygon(poly)

    elif name == "shuffle":
        path = QPainterPath()
        path.moveTo(3.5 * u, 7.0 * u)
        path.lineTo(8.5 * u, 7.0 * u)
        path.lineTo(15.5 * u, 17.0 * u)
        path.lineTo(20.0 * u, 17.0 * u)
        p.drawPath(path)

        path2 = QPainterPath()
        path2.moveTo(3.5 * u, 17.0 * u)
        path2.lineTo(8.5 * u, 17.0 * u)
        path2.lineTo(10.6 * u, 14.0 * u)
        p.drawPath(path2)

        path3 = QPainterPath()
        path3.moveTo(13.4 * u, 10.0 * u)
        path3.lineTo(15.5 * u, 7.0 * u)
        path3.lineTo(20.0 * u, 7.0 * u)
        p.drawPath(path3)

        # Arrowheads
        p.drawLine(QPointF(17.8 * u, 4.8 * u), QPointF(20.2 * u, 7.0 * u))
        p.drawLine(QPointF(17.8 * u, 9.2 * u), QPointF(20.2 * u, 7.0 * u))
        p.drawLine(QPointF(17.8 * u, 14.8 * u), QPointF(20.2 * u, 17.0 * u))
        p.drawLine(QPointF(17.8 * u, 19.2 * u), QPointF(20.2 * u, 17.0 * u))

    elif name in ("repeat", "repeat_one"):
        path = QPainterPath()
        path.moveTo(17.0 * u, 4.8 * u)
        path.lineTo(20.0 * u, 7.6 * u)
        path.lineTo(17.0 * u, 10.4 * u)
        p.drawPath(path)

        loop1 = QPainterPath()
        loop1.moveTo(4.0 * u, 11.5 * u)
        loop1.lineTo(4.0 * u, 9.2 * u)
        loop1.quadTo(4.0 * u, 7.6 * u, 6.0 * u, 7.6 * u)
        loop1.lineTo(19.6 * u, 7.6 * u)
        p.drawPath(loop1)

        path_b = QPainterPath()
        path_b.moveTo(7.0 * u, 19.2 * u)
        path_b.lineTo(4.0 * u, 16.4 * u)
        path_b.lineTo(7.0 * u, 13.6 * u)
        p.drawPath(path_b)

        loop2 = QPainterPath()
        loop2.moveTo(20.0 * u, 12.5 * u)
        loop2.lineTo(20.0 * u, 14.8 * u)
        loop2.quadTo(20.0 * u, 16.4 * u, 18.0 * u, 16.4 * u)
        loop2.lineTo(4.4 * u, 16.4 * u)
        p.drawPath(loop2)

        if name == "repeat_one":
            f = QFont(MONO_FONT_FAMILY, max(6, int(round(7.5 * u))), QFont.Weight.Bold)
            p.setFont(f)
            p.drawText(QRectF(8.0 * u, 8.0 * u, 8.0 * u, 8.0 * u), Qt.AlignmentFlag.AlignCenter, "1")

    elif name in ("volume_high", "volume_low", "volume_mute"):
        speaker = QPolygonF(
            [
                QPointF(4.0 * u, 9.5 * u),
                QPointF(7.8 * u, 9.5 * u),
                QPointF(12.2 * u, 5.6 * u),
                QPointF(12.2 * u, 18.4 * u),
                QPointF(7.8 * u, 14.5 * u),
                QPointF(4.0 * u, 14.5 * u),
            ]
        )
        p.drawPolygon(speaker)
        if name == "volume_high":
            p.drawArc(QRectF(12.5 * u, 8.5 * u, 4.8 * u, 7.0 * u), -55 * 16, 110 * 16)
            p.drawArc(QRectF(13.8 * u, 5.8 * u, 6.8 * u, 12.4 * u), -58 * 16, 116 * 16)
        elif name == "volume_low":
            p.drawArc(QRectF(12.5 * u, 8.5 * u, 4.8 * u, 7.0 * u), -55 * 16, 110 * 16)
        else:
            p.drawLine(QPointF(15.5 * u, 9.5 * u), QPointF(20.0 * u, 14.5 * u))
            p.drawLine(QPointF(20.0 * u, 9.5 * u), QPointF(15.5 * u, 14.5 * u))

    elif name in ("heart", "heart_filled"):
        path = QPainterPath()
        path.moveTo(12.0 * u, 19.6 * u)
        path.cubicTo(4.0 * u, 14.5 * u, 3.4 * u, 9.0 * u, 6.2 * u, 6.3 * u)
        path.cubicTo(8.3 * u, 4.4 * u, 10.9 * u, 5.2 * u, 12.0 * u, 7.2 * u)
        path.cubicTo(13.1 * u, 5.2 * u, 15.7 * u, 4.4 * u, 17.8 * u, 6.3 * u)
        path.cubicTo(20.6 * u, 9.0 * u, 20.0 * u, 14.5 * u, 12.0 * u, 19.6 * u)
        if name == "heart_filled":
            p.setBrush(col)
        p.drawPath(path)

    elif name == "library":
        p.drawLine(QPointF(5.0 * u, 6.5 * u), QPointF(19.0 * u, 6.5 * u))
        p.drawLine(QPointF(5.0 * u, 12.0 * u), QPointF(19.0 * u, 12.0 * u))
        p.drawLine(QPointF(5.0 * u, 17.5 * u), QPointF(14.0 * u, 17.5 * u))

    elif name == "history":
        p.drawEllipse(QRectF(4.5 * u, 4.5 * u, 15.0 * u, 15.0 * u))
        p.drawLine(QPointF(12.0 * u, 8.2 * u), QPointF(12.0 * u, 12.3 * u))
        p.drawLine(QPointF(12.0 * u, 12.3 * u), QPointF(15.2 * u, 14.2 * u))

    elif name == "playlist":
        p.drawLine(QPointF(4.5 * u, 7.0 * u), QPointF(15.5 * u, 7.0 * u))
        p.drawLine(QPointF(4.5 * u, 12.0 * u), QPointF(15.5 * u, 12.0 * u))
        p.drawLine(QPointF(4.5 * u, 17.0 * u), QPointF(11.5 * u, 17.0 * u))
        p.drawEllipse(QRectF(15.5 * u, 14.2 * u, 4.0 * u, 3.6 * u))
        p.drawLine(QPointF(19.5 * u, 16.0 * u), QPointF(19.5 * u, 9.5 * u))

    elif name == "plus":
        p.drawLine(QPointF(12.0 * u, 5.5 * u), QPointF(12.0 * u, 18.5 * u))
        p.drawLine(QPointF(5.5 * u, 12.0 * u), QPointF(18.5 * u, 12.0 * u))

    elif name == "file_add":
        path = QPainterPath()
        path.moveTo(6.0 * u, 4.0 * u)
        path.lineTo(14.0 * u, 4.0 * u)
        path.lineTo(18.0 * u, 8.0 * u)
        path.lineTo(18.0 * u, 20.0 * u)
        path.lineTo(6.0 * u, 20.0 * u)
        path.closeSubpath()
        p.drawPath(path)
        p.drawLine(QPointF(12.0 * u, 11.0 * u), QPointF(12.0 * u, 16.5 * u))
        p.drawLine(QPointF(9.2 * u, 13.8 * u), QPointF(14.8 * u, 13.8 * u))

    elif name == "folder_add":
        path = QPainterPath()
        path.moveTo(3.5 * u, 6.5 * u)
        path.lineTo(9.5 * u, 6.5 * u)
        path.lineTo(11.5 * u, 8.8 * u)
        path.lineTo(20.5 * u, 8.8 * u)
        path.lineTo(20.5 * u, 18.5 * u)
        path.lineTo(3.5 * u, 18.5 * u)
        path.closeSubpath()
        p.drawPath(path)
        p.drawLine(QPointF(12.0 * u, 11.5 * u), QPointF(12.0 * u, 16.0 * u))
        p.drawLine(QPointF(9.8 * u, 13.8 * u), QPointF(14.2 * u, 13.8 * u))

    elif name == "search":
        p.drawEllipse(QRectF(4.8 * u, 4.8 * u, 10.6 * u, 10.6 * u))
        p.drawLine(QPointF(14.0 * u, 14.0 * u), QPointF(19.2 * u, 19.2 * u))

    elif name == "note":
        p.drawEllipse(QRectF(5.5 * u, 14.5 * u, 4.5 * u, 4.0 * u))
        p.drawEllipse(QRectF(14.0 * u, 12.8 * u, 4.5 * u, 4.0 * u))
        p.drawLine(QPointF(10.0 * u, 16.5 * u), QPointF(10.0 * u, 6.2 * u))
        p.drawLine(QPointF(18.5 * u, 14.8 * u), QPointF(18.5 * u, 4.8 * u))
        p.drawLine(QPointF(10.0 * u, 6.2 * u), QPointF(18.5 * u, 4.8 * u))

    elif name == "chevron_down":
        p.drawLine(QPointF(6.0 * u, 9.5 * u), QPointF(12.0 * u, 15.5 * u))
        p.drawLine(QPointF(12.0 * u, 15.5 * u), QPointF(18.0 * u, 9.5 * u))

    elif name == "settings":
        p.drawEllipse(QPointF(12.0 * u, 12.0 * u), 3.3 * u, 3.3 * u)
        p.drawEllipse(QPointF(12.0 * u, 12.0 * u), 7.2 * u, 7.2 * u)
        for angle_idx in range(8):
            ang = angle_idx * (math.pi / 4.0)
            x1 = 12.0 + math.cos(ang) * 7.2
            y1 = 12.0 + math.sin(ang) * 7.2
            x2 = 12.0 + math.cos(ang) * 9.8
            y2 = 12.0 + math.sin(ang) * 9.8
            p.drawLine(QPointF(x1 * u, y1 * u), QPointF(x2 * u, y2 * u))

    elif name == "link":
        p1 = QPainterPath()
        p1.moveTo(10.0 * u, 13.5 * u)
        p1.lineTo(14.0 * u, 10.5 * u)
        p.drawPath(p1)
        p.drawArc(QRectF(4.0 * u, 9.0 * u, 8.0 * u, 8.0 * u), 45 * 16, 200 * 16)
        p.drawArc(QRectF(12.0 * u, 7.0 * u, 8.0 * u, 8.0 * u), 225 * 16, 200 * 16)

    elif name == "globe":
        p.drawEllipse(QPointF(12.0 * u, 12.0 * u), 8.2 * u, 8.2 * u)
        p.drawEllipse(QPointF(12.0 * u, 12.0 * u), 3.8 * u, 8.2 * u)
        p.drawLine(QPointF(3.8 * u, 12.0 * u), QPointF(20.2 * u, 12.0 * u))

    elif name == "win_min":
        p.drawLine(QPointF(6.5 * u, 12.5 * u), QPointF(17.5 * u, 12.5 * u))

    elif name == "win_max":
        p.drawRect(QRectF(6.5 * u, 6.5 * u, 11.0 * u, 11.0 * u))

    elif name == "win_restore":
        p.drawRect(QRectF(6.0 * u, 8.8 * u, 9.2 * u, 9.2 * u))
        path = QPainterPath()
        path.moveTo(8.8 * u, 8.8 * u)
        path.lineTo(8.8 * u, 6.0 * u)
        path.lineTo(18.0 * u, 6.0 * u)
        path.lineTo(18.0 * u, 15.2 * u)
        path.lineTo(15.2 * u, 15.2 * u)
        p.drawPath(path)

    elif name == "win_close":
        p.drawLine(QPointF(6.8 * u, 6.8 * u), QPointF(17.2 * u, 17.2 * u))
        p.drawLine(QPointF(17.2 * u, 6.8 * u), QPointF(6.8 * u, 17.2 * u))

    elif name == "check":
        p.drawLine(QPointF(5.5 * u, 12.5 * u), QPointF(10.0 * u, 17.0 * u))
        p.drawLine(QPointF(10.0 * u, 17.0 * u), QPointF(18.5 * u, 7.5 * u))

    p.end()
    return pm


def get_icon(
    name: str,
    size: int = 18,
    color: str | QColor = PALETTE.text_primary,
    stroke_width: float = 1.7,
) -> QIcon:
    return QIcon(draw_icon_pixmap(name, size=size, color=color, stroke_width=stroke_width))


def load_arc_wordmark_pixmap(
    target_width: int = 186,
    dpr: float = 2.0,
    accent: str | QColor | None = None,
) -> Optional[QPixmap]:
    """Load and tightly crop assets/icons/arc_logo.png, optionally tinted to *accent*."""
    qcol, col_key = _quantize_accent(accent) if accent is not None else (None, -1)
    cache_key = (target_width, col_key)
    cached = _WORDMARK_CACHE.get(cache_key)
    if cached is not None:
        return cached

    template = _WORDMARK_TEMPLATE_CACHE.get(target_width)
    if template is None:
        logo_path = ICONS_DIR / "arc_logo.png"
        if not logo_path.exists():
            return None

        img = QImage(str(logo_path))
        if img.isNull():
            return None

        rgba = img.convertToFormat(QImage.Format.Format_RGBA8888)
        w, h = rgba.width(), rgba.height()
        ptr = rgba.bits()
        ptr.setsize(rgba.sizeInBytes())
        import numpy as np

        arr = np.frombuffer(ptr, dtype=np.uint8).reshape((h, w, 4))
        nz = np.argwhere(arr[:, :, 3] > 12)
        if len(nz) > 0:
            y0, x0 = nz.min(axis=0)
            y1, x1 = nz.max(axis=0)
            pad = 8
            cx0 = max(0, int(x0) - pad)
            cy0 = max(0, int(y0) - pad)
            cx1 = min(w - 1, int(x1) + pad)
            cy1 = min(h - 1, int(y1) + pad)
            rgba = rgba.copy(cx0, cy0, cx1 - cx0 + 1, cy1 - cy0 + 1)

        scaled_img = rgba.scaledToWidth(
            int(target_width * dpr),
            Qt.TransformationMode.SmoothTransformation,
        )
        if qcol is None:
            pm = QPixmap.fromImage(scaled_img)
            pm.setDevicePixelRatio(dpr)
            _cache_put(_WORDMARK_CACHE, cache_key, pm)
            return pm

        template = _prepare_recolor_template(scaled_img)
        _WORDMARK_TEMPLATE_CACHE[target_width] = template

    assert qcol is not None
    pm = _recolor_from_template(template, qcol, dpr)
    _cache_put(_WORDMARK_CACHE, cache_key, pm)
    return pm


def build_arc_fallback_artwork(
    size: int = 300,
    accent: str | QColor = PALETTE.accent_default,
    title: str = "",
    base_bg: str = "#090A0C",
    ring_bg: str = "#1E222B",
    axis_bg: str = "#1A1D25",
    bar_muted: str = "#4A5160",
    label_color: str | None = None,
) -> QPixmap:
    """Return ARC fallback cover art using assets/images/arc_cover_fallback.png dynamically adapted to *accent*."""
    dpr = 2.0
    qcol, col_key = _quantize_accent(accent)
    cache_key = (size, col_key)
    cached = _FALLBACK_ART_CACHE.get(cache_key)
    if cached is not None:
        return cached

    cover_file = IMAGES_DIR / "arc_cover_fallback.png"
    if cover_file.exists():
        px = int(size * dpr)
        template = _COVER_TEMPLATE_CACHE.get(px)
        if template is None:
            raw = QImage(str(cover_file))
            if not raw.isNull():
                scaled = raw.scaled(
                    px,
                    px,
                    Qt.AspectRatioMode.KeepAspectRatioByExpanding,
                    Qt.TransformationMode.SmoothTransformation,
                )
                x = max(0, (scaled.width() - px) // 2)
                y = max(0, (scaled.height() - px) // 2)
                cropped = scaled.copy(x, y, px, px)
                template = _prepare_recolor_template(cropped)
                _COVER_TEMPLATE_CACHE[px] = template

        if template is not None:
            pm = _recolor_from_template(template, qcol, dpr)
            _cache_put(_FALLBACK_ART_CACHE, cache_key, pm)
            return pm

    # Programmatic ARC fallback if image file is absent
    pm = _make_pixmap(size, dpr=dpr)
    p = QPainter(pm)
    p.setRenderHint(QPainter.RenderHint.Antialiasing, True)

    s = float(size)
    accent_col = QColor(accent)

    p.fillRect(QRectF(0, 0, s, s), QColor(base_bg))

    cx, cy = s * 0.5, s * 0.48
    r = s * 0.36
    p.setPen(QPen(accent_col, max(1.2, s * 0.008)))
    p.setBrush(Qt.BrushStyle.NoBrush)
    p.drawEllipse(QPointF(cx, cy), r, r)

    # Geometric Lambda-A + bars
    p.setPen(QPen(QColor(ring_bg), 1.0))
    p.drawLine(QPointF(s * 0.1, cy), QPointF(s * 0.9, cy))

    scale = s / 260.0
    p.setPen(QPen(accent_col, 2.8 * scale, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap))
    p.drawLine(QPointF(cx - 18 * scale, cy + 8 * scale), QPointF(cx, cy - 22 * scale))
    p.drawLine(QPointF(cx, cy - 22 * scale), QPointF(cx + 18 * scale, cy + 8 * scale))

    if size >= 120:
        p.setPen(QColor(label_color or PALETTE.text_muted))
        f = QFont(MONO_FONT_FAMILY, max(7, int(round(8.5 * scale))), QFont.Weight.Medium)
        p.setFont(f)
        p.drawText(
            QRectF(16 * scale, s - 32 * scale, s - 32 * scale, 18 * scale),
            Qt.AlignmentFlag.AlignCenter,
            "ARC // ALL RESOURCES CONNECTED",
        )

    p.end()
    return pm


def _build_arc_app_icon_pixmap(size: int = 256) -> QPixmap:
    """Render high-resolution glossy dark-orange ARC circular application icon."""
    pm = QPixmap(size, size)
    pm.fill(Qt.GlobalColor.transparent)
    p = QPainter(pm)
    p.setRenderHint(QPainter.RenderHint.Antialiasing, True)

    s = float(size)
    pad = s * 0.04
    box = QRectF(pad, pad, s - 2 * pad, s - 2 * pad)

    # Obsidian rounded badge
    p.setPen(QPen(QColor("#242830"), s * 0.015))
    p.setBrush(QColor("#090A0C"))
    p.drawRoundedRect(box, s * 0.20, s * 0.20)

    # Metallic orange gradient matching arc_cover_fallback.png
    grad = QLinearGradient(box.topLeft(), box.bottomRight())
    grad.setColorAt(0.0, QColor("#FFB066"))
    grad.setColorAt(0.5, QColor("#FF6B1A"))
    grad.setColorAt(1.0, QColor("#D9480F"))

    # Glowing outer circular arc
    ring_rect = QRectF(s * 0.16, s * 0.16, s * 0.68, s * 0.68)
    p.setPen(QPen(grad, s * 0.032, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap))
    p.setBrush(Qt.BrushStyle.NoBrush)
    p.drawArc(ring_rect, -32 * 16, 244 * 16)

    # Stylized Lambda 'A' centerpiece
    p.setPen(QPen(grad, s * 0.045, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap, Qt.PenJoinStyle.RoundJoin))
    p.drawLine(QPointF(s * 0.35, s * 0.56), QPointF(s * 0.50, s * 0.29))
    p.drawLine(QPointF(s * 0.50, s * 0.29), QPointF(s * 0.65, s * 0.56))

    # Mini spectrum equalizer bars below Lambda
    p.setPen(Qt.PenStyle.NoPen)
    p.setBrush(grad)
    bar_w = s * 0.034
    bars = [(-2.0, 0.07), (-1.0, 0.12), (0.0, 0.16), (1.0, 0.11), (2.0, 0.06)]
    base_y = s * 0.77
    for offset, h_frac in bars:
        bx = s * 0.5 + offset * (s * 0.068) - bar_w * 0.5
        bh = s * h_frac
        p.drawRoundedRect(QRectF(bx, base_y - bh, bar_w, bh), bar_w * 0.4, bar_w * 0.4)

    p.end()
    return pm


def ensure_brand_assets() -> None:
    """Persist crisp SVG/PNG ARC icon assets and writable runtime chevrons."""
    RUNTIME_ICONS_DIR.mkdir(parents=True, exist_ok=True)
    chevron_png = RUNTIME_ICONS_DIR / "chevron_down.png"
    if not chevron_png.exists():
        chev = draw_icon_pixmap("chevron_down", size=12, color=PALETTE.text_secondary, stroke_width=1.8)
        chev.save(str(chevron_png))

    if IS_FROZEN:
        return

    ICONS_DIR.mkdir(parents=True, exist_ok=True)
    IMAGES_DIR.mkdir(parents=True, exist_ok=True)

    brand_svg = (
        '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 64 64" fill="none">\n'
        '  <rect width="64" height="64" rx="14" fill="#090A0C"/>\n'
        '  <path d="M51 39 A21 21 0 1 1 48 19" stroke="#FF6B1A" stroke-width="2.6" stroke-linecap="round"/>\n'
        '  <path d="M23 36 L32 19 L41 36" stroke="#FF813B" stroke-width="3" stroke-linecap="round" stroke-linejoin="round"/>\n'
        '  <rect x="22" y="44" width="2.8" height="6" rx="1.2" fill="#FF6B1A"/>\n'
        '  <rect x="27.2" y="41" width="2.8" height="9" rx="1.2" fill="#FF813B"/>\n'
        '  <rect x="32.4" y="39" width="2.8" height="11" rx="1.2" fill="#FFB066"/>\n'
        '  <rect x="37.6" y="42" width="2.8" height="8" rx="1.2" fill="#FF6B1A"/>\n'
        '</svg>\n'
    )
    svg_path = ICONS_DIR / "arc_logo.svg"
    if not svg_path.exists():
        svg_path.write_text(brand_svg, encoding="utf-8")

    app_icon_png = ICONS_DIR / "arc_icon.png"
    if not app_icon_png.exists():
        pm = _build_arc_app_icon_pixmap(size=256)
        pm.save(str(app_icon_png))
