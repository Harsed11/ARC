"""Right-hand Now Playing panel with Dynamic Album Artwork, metadata, and technical info."""

from __future__ import annotations

from typing import Optional

from PyQt6.QtCore import (
    QEasingCurve,
    QPointF,
    QRectF,
    Qt,
    QVariantAnimation,
    pyqtSignal,
)
from PyQt6.QtGui import (
    QColor,
    QFont,
    QPainter,
    QPainterPath,
    QPen,
    QPixmap,
)
from PyQt6.QtWidgets import (
    QFrame,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QSizePolicy,
    QVBoxLayout,
    QWidget,
)

from config import MONO_FONT_FAMILY, PALETTE, ThemePalette, UI_FONT_FAMILY
from core.database import TrackRecord
from core.metadata import resolve_cached_artwork_path
from ui.animations import format_duration
from ui.icons import build_arc_fallback_artwork, get_icon


def _center_crop_pixmap(src: QPixmap, target_size: int, dpr: float = 2.0) -> QPixmap:
    """Scale preserving aspect ratio and center-crop cleanly for crisp HiDPI rendering."""
    px = int(target_size * dpr)
    scaled = src.scaled(
        px,
        px,
        Qt.AspectRatioMode.KeepAspectRatioByExpanding,
        Qt.TransformationMode.SmoothTransformation,
    )
    x = max(0, (scaled.width() - px) // 2)
    y = max(0, (scaled.height() - px) // 2)
    cropped = scaled.copy(x, y, px, px)
    cropped.setDevicePixelRatio(dpr)
    return cropped


class DynamicArtworkWidget(QWidget):
    """Animated album cover centerpiece with crossfade, subtle settle scale, and depth frame."""

    def __init__(self, size: int = 268, parent: Optional[QWidget] = None) -> None:
        super().__init__(parent)
        self._art_size = size
        self.setFixedSize(size + 12, size + 12)

        self._theme: ThemePalette = PALETTE
        self._accent = QColor(PALETTE.accent_default)
        self._current_pm = self._make_fallback()
        self._prev_pm: Optional[QPixmap] = None
        self._is_fallback = True
        self._anim_progress = 1.0

        self._anim = QVariantAnimation(self)
        self._anim.setDuration(360)
        self._anim.setEasingCurve(QEasingCurve.Type.OutCubic)
        self._anim.valueChanged.connect(self._on_anim_step)

    def _make_fallback(self) -> QPixmap:
        if self._theme.is_light:
            return build_arc_fallback_artwork(
                size=self._art_size,
                accent=self._accent,
                base_bg="#EBEEF3",
                ring_bg="#CFD6E0",
                axis_bg="#D8DEE8",
                bar_muted="#7E8898",
                label_color=self._theme.text_muted,
            )
        return build_arc_fallback_artwork(
            size=self._art_size,
            accent=self._accent,
            label_color=self._theme.text_muted,
        )

    def apply_theme(self, theme: ThemePalette) -> None:
        self._theme = theme
        if self._is_fallback:
            self._current_pm = self._make_fallback()
        self.update()

    def set_accent_color(self, color: QColor) -> None:
        self._accent = QColor(color)
        if self._is_fallback:
            self._current_pm = self._make_fallback()
        self.update()

    def set_artwork(self, artwork_hash: str, animate: bool = True) -> None:
        new_pm: Optional[QPixmap] = None
        is_fallback = True

        if artwork_hash:
            path = resolve_cached_artwork_path(artwork_hash)
            if path is not None:
                loaded = QPixmap(str(path))
                if not loaded.isNull():
                    new_pm = _center_crop_pixmap(loaded, self._art_size, dpr=2.0)
                    is_fallback = False

        if new_pm is None:
            new_pm = self._make_fallback()
            is_fallback = True

        self._is_fallback = is_fallback
        if animate:
            self._prev_pm = self._current_pm
            self._current_pm = new_pm
            self._anim_progress = 0.0
            self._anim.stop()
            self._anim.setStartValue(0.0)
            self._anim.setEndValue(1.0)
            self._anim.start()
        else:
            self._prev_pm = None
            self._current_pm = new_pm
            self._anim_progress = 1.0
            self.update()

    def _on_anim_step(self, val: object) -> None:
        self._anim_progress = float(val)
        if self._anim_progress >= 0.999:
            self._prev_pm = None
        self.update()

    def paintEvent(self, _event: object) -> None:
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        painter.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform, True)

        outer_pad = 6.0
        box = QRectF(outer_pad, outer_pad, float(self._art_size), float(self._art_size))

        # Subtle hardware depth plate behind cover (restrained, no heavy drop shadow)
        depth_rect = box.translated(0.0, 2.0)
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(QColor(0, 0, 0, 28 if self._theme.is_light else 105))
        painter.drawRoundedRect(depth_rect, 9.0, 9.0)

        clip = QPainterPath()
        clip.addRoundedRect(box, 8.0, 8.0)
        painter.save()
        painter.setClipPath(clip)

        # Background fill inside rounded frame
        painter.fillRect(box, QColor(self._theme.bg_inset))

        t = self._anim_progress
        if self._prev_pm is not None and t < 1.0:
            # Outgoing artwork gently recedes
            painter.setOpacity(1.0 - t)
            painter.drawPixmap(box.toRect(), self._prev_pm)

            # Incoming artwork fades in with subtle 0.96 -> 1.00 settle
            scale = 0.96 + 0.04 * t
            cx, cy = box.center().x(), box.center().y()
            painter.save()
            painter.translate(cx, cy)
            painter.scale(scale, scale)
            painter.translate(-cx, -cy)
            painter.setOpacity(t)
            painter.drawPixmap(box.toRect(), self._current_pm)
            painter.restore()
        else:
            painter.setOpacity(1.0)
            painter.drawPixmap(box.toRect(), self._current_pm)

        # Subtle inner edge bevel highlight for realistic glass/chassis depth
        painter.setOpacity(1.0)
        bevel_col = QColor(255, 255, 255, 18)
        painter.setPen(QPen(bevel_col, 1.0))
        painter.setBrush(Qt.BrushStyle.NoBrush)
        painter.drawRoundedRect(box.adjusted(0.5, 0.5, -0.5, -0.5), 7.5, 7.5)
        painter.restore()

        # Subtle adapted accent border around the cover frame
        rim = QColor(self._accent)
        rim.setAlpha(110 if not self._is_fallback else 65)
        painter.setPen(QPen(rim, 1.1))
        painter.setBrush(Qt.BrushStyle.NoBrush)
        painter.drawRoundedRect(box, 8.0, 8.0)


class NowPlayingWidget(QFrame):
    """Right-hand Now Playing inspector showing cover centerpiece, info, favorite, and queue."""

    favorite_toggled = pyqtSignal(int)  # track_id
    queue_track_clicked = pyqtSignal(int)  # track_id

    def __init__(self, parent: Optional[QWidget] = None) -> None:
        super().__init__(parent)
        self.setObjectName("NowPlayingPanel")
        self.setFixedWidth(320)
        self._theme: ThemePalette = PALETTE
        self._current_track: Optional[TrackRecord] = None
        self._accent = QColor(PALETTE.accent_default)
        self._queue_buttons: list[QPushButton] = []

        self._build_ui()

    def _build_ui(self) -> None:
        root = QVBoxLayout(self)
        root.setContentsMargins(18, 16, 18, 14)
        root.setSpacing(12)

        # Top Section Header
        hdr_row = QHBoxLayout()
        self._hdr_lbl = QLabel("NOW PLAYING")
        self._hdr_lbl.setFont(QFont(MONO_FONT_FAMILY, 8, QFont.Weight.DemiBold))
        self._hdr_lbl.setStyleSheet(f"color: {PALETTE.text_muted}; letter-spacing: 1.5px;")

        self._codec_pill = QLabel("STANDBY")
        self._codec_pill.setFont(QFont(MONO_FONT_FAMILY, 8))
        self._codec_pill.setStyleSheet(
            f"color: {PALETTE.text_secondary}; background: {PALETTE.bg_inset}; "
            f"border: 1px solid {PALETTE.border_hairline}; border-radius: 4px; padding: 2px 7px;"
        )

        hdr_row.addWidget(self._hdr_lbl)
        hdr_row.addStretch(1)
        hdr_row.addWidget(self._codec_pill)
        root.addLayout(hdr_row)

        # Visual Centerpiece: Dynamic Album Artwork
        art_wrap = QHBoxLayout()
        art_wrap.setContentsMargins(0, 2, 0, 2)
        self._artwork = DynamicArtworkWidget(size=272, parent=self)
        art_wrap.addStretch(1)
        art_wrap.addWidget(self._artwork)
        art_wrap.addStretch(1)
        root.addLayout(art_wrap)

        # Track Identity + Favorite Button
        title_row = QHBoxLayout()
        title_row.setContentsMargins(0, 2, 0, 0)
        title_row.setSpacing(8)

        text_col = QVBoxLayout()
        text_col.setSpacing(3)

        self._title_lbl = QLabel("No Track Loaded")
        self._title_lbl.setFont(QFont(UI_FONT_FAMILY, 13, QFont.Weight.DemiBold))
        self._title_lbl.setStyleSheet(f"color: {PALETTE.text_primary};")
        self._title_lbl.setWordWrap(False)
        self._title_lbl.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Fixed)

        self._artist_lbl = QLabel("Select a track to start playback")
        self._artist_lbl.setFont(QFont(UI_FONT_FAMILY, 10))
        self._artist_lbl.setStyleSheet(f"color: {PALETTE.text_secondary};")
        self._artist_lbl.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Fixed)

        self._album_lbl = QLabel("—")
        self._album_lbl.setFont(QFont(UI_FONT_FAMILY, 9))
        self._album_lbl.setStyleSheet(f"color: {PALETTE.text_muted};")
        self._album_lbl.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Fixed)

        text_col.addWidget(self._title_lbl)
        text_col.addWidget(self._artist_lbl)
        text_col.addWidget(self._album_lbl)

        self._fav_btn = QPushButton()
        self._fav_btn.setFixedSize(34, 34)
        self._fav_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self._fav_btn.setToolTip("Toggle Favorite")
        self._fav_btn.setEnabled(False)
        self._fav_btn.setStyleSheet(
            f"QPushButton {{ background: {PALETTE.bg_elevated}; border: 1px solid {PALETTE.border_hairline}; "
            f"border-radius: 6px; }}"
            f"QPushButton:hover {{ background: {PALETTE.bg_hover}; border-color: {PALETTE.border_subtle}; }}"
        )
        self._fav_btn.clicked.connect(self._on_fav_clicked)

        title_row.addLayout(text_col, 1)
        title_row.addWidget(self._fav_btn, 0, Qt.AlignmentFlag.AlignTop)
        root.addLayout(title_row)

        # Adaptive Accent Indicator Strip
        accent_row = QHBoxLayout()
        accent_row.setSpacing(8)
        self._accent_bar = QFrame()
        self._accent_bar.setFixedHeight(2)
        self._accent_hex_lbl = QLabel(self._accent.name().upper())
        self._accent_hex_lbl.setFont(QFont(MONO_FONT_FAMILY, 7))
        self._accent_hex_lbl.setStyleSheet(f"color: {PALETTE.text_muted};")
        accent_row.addWidget(self._accent_bar, 1)
        accent_row.addWidget(self._accent_hex_lbl)
        root.addLayout(accent_row)

        # Playback Technical Readout Card
        self._tech_card = QFrame()
        self._tech_card.setStyleSheet(
            f"QFrame {{ background: {PALETTE.bg_inset}; border: 1px solid {PALETTE.border_hairline}; "
            f"border-radius: 6px; }}"
        )
        tech_layout = QVBoxLayout(self._tech_card)
        tech_layout.setContentsMargins(12, 10, 12, 10)
        tech_layout.setSpacing(6)

        self._spec_keys: list[QLabel] = []
        self._spec_rows: dict[str, QLabel] = {}
        for label_key, title in (
            ("sample_rate", "SAMPLE RATE"),
            ("bitrate", "BITRATE"),
            ("channels", "CHANNELS"),
            ("queue_pos", "STATUS"),
        ):
            r = QHBoxLayout()
            k = QLabel(title)
            k.setFont(QFont(MONO_FONT_FAMILY, 8))
            k.setStyleSheet(f"color: {PALETTE.text_muted}; border: none; background: transparent;")
            v = QLabel("—")
            v.setFont(QFont(MONO_FONT_FAMILY, 8, QFont.Weight.Medium))
            v.setStyleSheet(f"color: {PALETTE.text_secondary}; border: none; background: transparent;")
            r.addWidget(k)
            r.addStretch(1)
            r.addWidget(v)
            tech_layout.addLayout(r)
            self._spec_keys.append(k)
            self._spec_rows[label_key] = v

        root.addWidget(self._tech_card)

        # Up Next Mini Queue
        self._up_hdr = QLabel("UP NEXT")
        self._up_hdr.setFont(QFont(MONO_FONT_FAMILY, 8, QFont.Weight.DemiBold))
        self._up_hdr.setStyleSheet(f"color: {PALETTE.text_muted}; letter-spacing: 1.4px; margin-top: 2px;")
        root.addWidget(self._up_hdr)

        self._queue_box = QVBoxLayout()
        self._queue_box.setSpacing(4)
        self._empty_queue_lbl = QLabel("Queue is empty")
        self._empty_queue_lbl.setFont(QFont(UI_FONT_FAMILY, 9))
        self._empty_queue_lbl.setStyleSheet(f"color: {PALETTE.text_dim};")
        self._queue_box.addWidget(self._empty_queue_lbl)
        root.addLayout(self._queue_box)
        root.addStretch(1)

        self._refresh_favorite_icon()
        self._refresh_accent_strip()

    def _on_fav_clicked(self) -> None:
        if self._current_track is not None:
            self.favorite_toggled.emit(self._current_track.id)

    def set_track(
        self,
        track: Optional[TrackRecord],
        queue_index: int = -1,
        queue_total: int = 0,
        animate: bool = True,
    ) -> None:
        self._current_track = track
        if track is None:
            self._title_lbl.setText("No Track Loaded")
            self._title_lbl.setToolTip("")
            self._artist_lbl.setText("Select a track to start playback")
            self._album_lbl.setText("—")
            self._codec_pill.setText("STANDBY")
            self._fav_btn.setEnabled(False)
            self._artwork.set_artwork("", animate=animate)
            for lbl in self._spec_rows.values():
                lbl.setText("—")
            self._refresh_favorite_icon()
            return

        fm_title = self._title_lbl.fontMetrics()
        self._title_lbl.setText(
            fm_title.elidedText(track.title, Qt.TextElideMode.ElideRight, 232)
        )
        self._title_lbl.setToolTip(track.title)

        fm_art = self._artist_lbl.fontMetrics()
        self._artist_lbl.setText(
            fm_art.elidedText(track.artist, Qt.TextElideMode.ElideRight, 232)
        )
        self._artist_lbl.setToolTip(track.artist)

        fm_alb = self._album_lbl.fontMetrics()
        self._album_lbl.setText(
            fm_alb.elidedText(track.album, Qt.TextElideMode.ElideRight, 232)
        )
        self._album_lbl.setToolTip(track.album)

        br_txt = f" · {track.bitrate} kbps" if track.bitrate > 0 else ""
        self._codec_pill.setText(f"{track.codec}{br_txt}")

        self._fav_btn.setEnabled(True)
        self._artwork.set_artwork(track.artwork_hash, animate=animate)

        self._spec_rows["sample_rate"].setText(f"{track.sample_rate / 1000.0:.1f} kHz")
        self._spec_rows["bitrate"].setText(f"{track.bitrate} kbps" if track.bitrate > 0 else "Lossless PCM")
        ch_label = "Stereo (2.0)" if track.channels == 2 else ("Mono (1.0)" if track.channels == 1 else f"{track.channels} ch")
        self._spec_rows["channels"].setText(ch_label)
        if queue_index >= 0 and queue_total > 0:
            self._spec_rows["queue_pos"].setText(f"Track {queue_index + 1:02d} / {queue_total:02d}")
        else:
            self._spec_rows["queue_pos"].setText("Ready")

        self._refresh_favorite_icon()

    def update_favorite_state(self, track_id: int, is_favorite: bool) -> None:
        if self._current_track and self._current_track.id == track_id:
            self._current_track.is_favorite = is_favorite
            self._refresh_favorite_icon()

    def set_playback_status(self, is_playing: bool, queue_index: int = -1, queue_total: int = 0) -> None:
        if self._current_track is None:
            return
        state_str = "Playing" if is_playing else "Paused"
        if queue_index >= 0 and queue_total > 0:
            self._spec_rows["queue_pos"].setText(f"{state_str} · {queue_index + 1}/{queue_total}")
        else:
            self._spec_rows["queue_pos"].setText(state_str)

    def set_up_next(self, upcoming: list[TrackRecord]) -> None:
        for btn in self._queue_buttons:
            self._queue_box.removeWidget(btn)
            btn.deleteLater()
        self._queue_buttons.clear()

        self._empty_queue_lbl.setVisible(len(upcoming) == 0)
        for tr in upcoming[:3]:
            btn = QPushButton()
            btn.setCursor(Qt.CursorShape.PointingHandCursor)
            btn.setFixedHeight(34)
            btn.setStyleSheet(
                f"QPushButton {{ background: transparent; border: 1px solid transparent; border-radius: 5px; "
                f"text-align: left; padding: 0 8px; }}"
                f"QPushButton:hover {{ background: {PALETTE.bg_elevated}; border-color: {PALETTE.border_hairline}; }}"
            )
            row = QHBoxLayout(btn)
            row.setContentsMargins(8, 0, 8, 0)
            row.setSpacing(8)

            t_lbl = QLabel(f"{tr.title} — {tr.artist}")
            t_lbl.setFont(QFont(UI_FONT_FAMILY, 9))
            t_lbl.setStyleSheet(f"color: {PALETTE.text_secondary}; background: transparent;")
            t_lbl.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Fixed)

            d_lbl = QLabel(format_duration(tr.duration_ms))
            d_lbl.setFont(QFont(MONO_FONT_FAMILY, 8))
            d_lbl.setStyleSheet(f"color: {PALETTE.text_muted}; background: transparent;")

            row.addWidget(t_lbl, 1)
            row.addWidget(d_lbl)
            btn.clicked.connect(lambda _c=False, tid=tr.id: self.queue_track_clicked.emit(tid))
            self._queue_box.addWidget(btn)
            self._queue_buttons.append(btn)

    def set_accent_color(self, color: QColor) -> None:
        self._accent = QColor(color)
        self._artwork.set_accent_color(self._accent)
        self._refresh_accent_strip()
        self._refresh_favorite_icon()

    def _refresh_accent_strip(self) -> None:
        hex_c = self._accent.name().upper()
        self._accent_bar.setStyleSheet(f"background: {hex_c}; border: none; border-radius: 1px;")
        self._accent_hex_lbl.setText(hex_c)

    def _refresh_favorite_icon(self) -> None:
        is_fav = bool(self._current_track and self._current_track.is_favorite)
        icon_name = "heart_filled" if is_fav else "heart"
        col = self._accent.name() if is_fav else self._theme.text_secondary
        self._fav_btn.setIcon(get_icon(icon_name, size=17, color=col))

    def apply_theme(self, theme: ThemePalette) -> None:
        self._theme = theme
        self._artwork.apply_theme(theme)
        self._hdr_lbl.setStyleSheet(f"color: {theme.text_muted}; letter-spacing: 1.5px;")
        self._codec_pill.setStyleSheet(
            f"color: {theme.text_secondary}; background: {theme.bg_inset}; "
            f"border: 1px solid {theme.border_hairline}; border-radius: 4px; padding: 2px 7px;"
        )
        self._title_lbl.setStyleSheet(f"color: {theme.text_primary};")
        self._artist_lbl.setStyleSheet(f"color: {theme.text_secondary};")
        self._album_lbl.setStyleSheet(f"color: {theme.text_muted};")
        self._fav_btn.setStyleSheet(
            f"QPushButton {{ background: {theme.bg_elevated}; border: 1px solid {theme.border_hairline}; "
            f"border-radius: 6px; }}"
            f"QPushButton:hover {{ background: {theme.bg_hover}; border-color: {theme.border_subtle}; }}"
        )
        self._accent_hex_lbl.setStyleSheet(f"color: {theme.text_muted};")
        self._tech_card.setStyleSheet(
            f"QFrame {{ background: {theme.bg_inset}; border: 1px solid {theme.border_hairline}; "
            f"border-radius: 6px; }}"
        )
        for k in self._spec_keys:
            k.setStyleSheet(f"color: {theme.text_muted}; border: none; background: transparent;")
        for v in self._spec_rows.values():
            v.setStyleSheet(f"color: {theme.text_secondary}; border: none; background: transparent;")
        self._up_hdr.setStyleSheet(
            f"color: {theme.text_muted}; letter-spacing: 1.4px; margin-top: 2px;"
        )
        self._empty_queue_lbl.setStyleSheet(f"color: {theme.text_dim};")
        self._refresh_favorite_icon()
