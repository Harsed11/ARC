"""Main application window orchestrating custom titlebar, themes, library, visualizer, and playback."""

from __future__ import annotations

import random
from pathlib import Path
from typing import Optional

from PyQt6.QtCore import QEvent, QObject, QPoint, Qt, QTimer
from PyQt6.QtGui import (
    QCloseEvent,
    QColor,
    QDragEnterEvent,
    QDropEvent,
    QFont,
    QIcon,
    QKeyEvent,
    QKeySequence,
    QMouseEvent,
    QShortcut,
)
from PyQt6.QtWidgets import (
    QApplication,
    QFileDialog,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QMainWindow,
    QMessageBox,
    QVBoxLayout,
    QWidget,
)

import config
from config import (
    APP_NAME,
    ARTWORK_CACHE_DIR,
    ICONS_DIR,
    MONO_FONT_FAMILY,
    RUNTIME_ICONS_DIR,
    ThemePalette,
    UI_FONT_FAMILY,
    WAVEFORM_CACHE_DIR,
    audio_file_dialog_filter,
    set_active_theme,
)
from core.audio_engine import AudioEngine
from core.database import DatabaseManager, PlaylistRecord, TrackRecord
from core.library_manager import LibraryManager
from core.metadata import extract_track_metadata
from core.playlist_importer import ResolveStreamWorker
from core.waveform_generator import WaveformGenerator
from ui.animations import AccentColorController
from ui.dialogs import PlaylistNameDialog, ShortcutsDialog
from ui.icons import draw_icon_pixmap
from ui.import_playlist_dialog import ImportPlaylistDialog
from ui.music_library import MusicLibraryWidget
from ui.now_playing import NowPlayingWidget
from ui.player_controls import PlayerControlsWidget
from ui.settings_dialog import SettingsDialog
from ui.sidebar import SidebarWidget
from ui.title_bar import CustomTitleBar
from visualizer.visualizer_widget import VisualizerWidget


def _ensure_theme_chevron(theme: ThemePalette) -> str:
    RUNTIME_ICONS_DIR.mkdir(parents=True, exist_ok=True)
    target = RUNTIME_ICONS_DIR / f"chevron_down_{theme.theme_id}.png"
    if not target.exists():
        pm = draw_icon_pixmap("chevron_down", size=12, color=theme.text_secondary, stroke_width=1.8)
        pm.save(str(target))
    return target.as_posix()


def build_global_stylesheet(theme: Optional[ThemePalette] = None) -> str:
    """Return cohesive QSS stylesheet parameterized by the active ThemePalette."""
    t = theme or config.PALETTE
    chevron_url = _ensure_theme_chevron(t)
    return f"""
    QMainWindow, QWidget#CentralRoot, QWidget#CenterWorkspace {{
        background-color: {t.bg_primary};
        color: {t.text_primary};
        font-family: "{UI_FONT_FAMILY}", "Segoe UI", sans-serif;
    }}
    QWidget#CentralRoot {{
        border: 1px solid {t.border_hairline};
    }}
    QWidget {{
        color: {t.text_primary};
        font-family: "{UI_FONT_FAMILY}", "Segoe UI", sans-serif;
    }}
    QLabel {{
        background-color: transparent;
    }}
    QFrame#SidebarPanel {{
        background-color: {t.bg_secondary};
        border-right: 1px solid {t.border_hairline};
    }}
    QFrame#NowPlayingPanel {{
        background-color: {t.bg_secondary};
        border-left: 1px solid {t.border_hairline};
    }}
    QFrame#TransportDeck {{
        background-color: {t.bg_secondary};
        border-top: 1px solid {t.border_hairline};
    }}
    QFrame#VisualizerModule {{
        background-color: {t.bg_secondary};
        border: 1px solid {t.border_hairline};
        border-radius: 8px;
    }}
    QFrame#VisualizerModeSwitch {{
        background-color: {t.bg_inset};
        border: 1px solid {t.border_hairline};
        border-radius: 6px;
    }}
    QPushButton#SidebarActionBtn {{
        background-color: {t.bg_elevated};
        color: {t.text_primary};
        border: 1px solid {t.border_subtle};
        border-radius: 6px;
        text-align: left;
        padding: 0 12px;
        font-weight: 500;
    }}
    QPushButton#SidebarActionBtn:hover {{
        background-color: {t.bg_hover};
        border-color: {t.border_strong};
    }}
    QPushButton#SidebarSecondaryBtn, QPushButton#SecondaryButton {{
        background-color: transparent;
        color: {t.text_secondary};
        border: 1px solid {t.border_hairline};
        border-radius: 6px;
        padding: 0 12px;
    }}
    QPushButton#SidebarSecondaryBtn {{
        text-align: left;
    }}
    QPushButton#SidebarSecondaryBtn:hover, QPushButton#SecondaryButton:hover {{
        background-color: {t.bg_elevated};
        color: {t.text_primary};
        border-color: {t.border_subtle};
    }}
    QPushButton#GhostIconButton {{
        background-color: {t.bg_inset};
        color: {t.text_secondary};
        border: 1px solid {t.border_hairline};
        border-radius: 4px;
    }}
    QPushButton#GhostIconButton:hover {{
        color: {t.text_primary};
        background-color: {t.bg_hover};
    }}
    QTableView {{
        background-color: {t.bg_primary};
        border: none;
        outline: 0;
    }}
    QHeaderView::section {{
        background-color: {t.bg_primary};
        color: {t.text_muted};
        border: none;
        border-bottom: 1px solid {t.border_hairline};
        padding: 6px 8px;
        font-family: "{MONO_FONT_FAMILY}", "Consolas", monospace;
        font-size: 10px;
        font-weight: 600;
        letter-spacing: 1px;
    }}
    QHeaderView::section:hover {{
        color: {t.text_primary};
    }}
    QComboBox {{
        background-color: {t.bg_inset};
        color: {t.text_secondary};
        border: 1px solid {t.border_hairline};
        border-radius: 6px;
        padding: 0 26px 0 10px;
        min-width: 132px;
    }}
    QComboBox:hover {{
        border-color: {t.border_subtle};
        color: {t.text_primary};
    }}
    QComboBox::drop-down {{
        subcontrol-origin: padding;
        subcontrol-position: top right;
        width: 24px;
        border-left: 1px solid {t.border_hairline};
        border-top-right-radius: 6px;
        border-bottom-right-radius: 6px;
    }}
    QComboBox::down-arrow {{
        image: url({chevron_url});
        width: 11px;
        height: 11px;
    }}
    QComboBox QAbstractItemView {{
        background-color: {t.bg_secondary};
        color: {t.text_primary};
        border: 1px solid {t.border_subtle};
        selection-background-color: {t.bg_hover};
        outline: 0;
    }}
    QMenu {{
        background-color: {t.bg_secondary};
        color: {t.text_primary};
        border: 1px solid {t.border_subtle};
        padding: 4px;
    }}
    QMenu::item {{
        padding: 6px 20px 6px 12px;
        border-radius: 4px;
    }}
    QMenu::item:selected {{
        background-color: {t.bg_hover};
    }}
    QMenu::separator {{
        height: 1px;
        background: {t.border_hairline};
        margin: 4px 8px;
    }}
    QScrollBar:vertical {{
        background: transparent;
        width: 7px;
        margin: 2px 0;
    }}
    QScrollBar::handle:vertical {{
        background: {t.border_subtle};
        border-radius: 3px;
        min-height: 28px;
    }}
    QScrollBar::handle:vertical:hover {{
        background: {t.border_strong};
    }}
    QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical,
    QScrollBar::add-page:vertical, QScrollBar::sub-page:vertical {{
        background: transparent;
        height: 0px;
    }}
    QToolTip {{
        background-color: {t.bg_elevated};
        color: {t.text_primary};
        border: 1px solid {t.border_subtle};
        padding: 4px 8px;
        font-size: 11px;
    }}
    """


class ArcMainWindow(QMainWindow):
    """Top-level ARC frameless desktop application window."""

    _EDGE_MARGIN = 5

    def __init__(self) -> None:
        super().__init__()
        self.setWindowTitle(f"{APP_NAME} — Audio Workstation")
        self.setWindowFlags(Qt.WindowType.Window | Qt.WindowType.FramelessWindowHint)
        self.resize(1360, 860)
        self.setMinimumSize(1060, 680)
        self.setAcceptDrops(True)
        self.setMouseTracking(True)

        icon_file = ICONS_DIR / "arc_icon.png"
        if icon_file.exists():
            self.setWindowIcon(QIcon(str(icon_file)))

        # Core Subsystems
        self.db = DatabaseManager()
        self.library = LibraryManager(self.db, self)
        self.audio = AudioEngine(self)
        self.waveform_gen = WaveformGenerator(self)

        # Theme & Settings state
        self._theme: ThemePalette = config.PALETTE
        self._dynamic_color_enabled: bool = True
        self._visualizer_fps: int = 60
        self._peak_hold_seconds: float = 0.42
        self._edge_cursor_overridden: bool = False
        self._stream_workers: list[ResolveStreamWorker] = []
        self._last_pos_persisted_ms: int = 0

        self._vol_persist_timer = QTimer(self)
        self._vol_persist_timer.setSingleShot(True)
        self._vol_persist_timer.setInterval(250)
        self._vol_persist_timer.timeout.connect(self._persist_volume_setting)

        self.accent_ctrl = AccentColorController(self._theme.accent_default, self)

        # Playback state
        self._queue: list[TrackRecord] = []
        self._queue_index: int = -1
        self._current_track: Optional[TrackRecord] = None
        self._play_history: list[int] = []
        self._shuffle = False
        self._repeat_mode = "off"
        self._active_nav = "all"

        self._build_ui()
        self._connect_signals()
        self._setup_shortcuts()
        self._restore_state()

    def _build_ui(self) -> None:
        central = QWidget(self)
        central.setObjectName("CentralRoot")
        self.setCentralWidget(central)

        main_vbox = QVBoxLayout(central)
        main_vbox.setContentsMargins(1, 1, 1, 1)
        main_vbox.setSpacing(0)

        # Custom Frameless Title Bar
        self.title_bar = CustomTitleBar(self)
        main_vbox.addWidget(self.title_bar)

        # Upper 3-Column Workspace
        columns = QHBoxLayout()
        columns.setContentsMargins(0, 0, 0, 0)
        columns.setSpacing(0)

        self.sidebar = SidebarWidget(self)

        # Center Zone: Visualizer + Music Library
        center_panel = QWidget(self)
        center_panel.setObjectName("CenterWorkspace")
        center_vbox = QVBoxLayout(center_panel)
        center_vbox.setContentsMargins(0, 0, 0, 0)
        center_vbox.setSpacing(0)

        vis_wrap = QWidget(center_panel)
        vis_wrap_layout = QVBoxLayout(vis_wrap)
        vis_wrap_layout.setContentsMargins(16, 14, 16, 0)
        vis_wrap_layout.setSpacing(0)

        self.visualizer = VisualizerWidget(self.audio.get_realtime_pcm_frame, self)
        vis_wrap_layout.addWidget(self.visualizer)

        self.music_library = MusicLibraryWidget(center_panel)

        center_vbox.addWidget(vis_wrap)
        center_vbox.addWidget(self.music_library, 1)

        self.now_playing = NowPlayingWidget(self)

        columns.addWidget(self.sidebar)
        columns.addWidget(center_panel, 1)
        columns.addWidget(self.now_playing)

        # Bottom Transport Deck
        self.controls = PlayerControlsWidget(self)

        main_vbox.addLayout(columns, 1)
        main_vbox.addWidget(self.controls)

        # Subtle floating status pill
        self._toast = QLabel("", self)
        self._toast.setFont(QFont(MONO_FONT_FAMILY, 8))
        self._toast.setVisible(False)
        self._update_toast_style()
        self._toast_timer = QTimer(self)
        self._toast_timer.setSingleShot(True)
        self._toast_timer.timeout.connect(self._hide_toast)

    def _update_toast_style(self) -> None:
        t = self._theme
        self._toast.setStyleSheet(
            f"background-color: {t.bg_elevated}; color: {t.text_primary}; "
            f"border: 1px solid {t.border_subtle}; border-radius: 5px; padding: 6px 12px;"
        )

    def _hide_toast(self) -> None:
        self._toast.setVisible(False)

    def resizeEvent(self, event: object) -> None:
        super().resizeEvent(event)
        if self._toast.isVisible():
            self._position_toast()

    def changeEvent(self, event: QEvent) -> None:
        super().changeEvent(event)
        if event.type() == QEvent.Type.WindowStateChange and hasattr(self, "title_bar"):
            self.title_bar.set_maximized_state(self.isMaximized())

    def _position_toast(self) -> None:
        self._toast.adjustSize()
        x = (self.width() - self._toast.width()) // 2
        y = self.height() - self.controls.height() - self._toast.height() - 12
        self._toast.move(max(12, x), max(12, y))

    def show_toast(self, message: str, duration_ms: int = 3200) -> None:
        self._toast.setText(message)
        self._toast.setVisible(True)
        self._toast.raise_()
        self._position_toast()
        if duration_ms > 0:
            self._toast_timer.start(duration_ms)
        else:
            self._toast_timer.stop()

    def _on_scan_progress(self, done: int, total: int) -> None:
        self.show_toast(f"SCANNING LIBRARY  {done} / {total}", duration_ms=0)

    def _on_scan_finished(self, count: int) -> None:
        noun = "TRACK" if count == 1 else "TRACKS"
        self.show_toast(f"IMPORT COMPLETE · {count} {noun} INDEXED", duration_ms=2600)

    def _on_audio_error(self, err: str) -> None:
        self.show_toast(f"AUDIO ERROR · {err}", 4200)

    def _on_visualizer_mode_changed(self, mode: int) -> None:
        self.db.set_setting("visualizer_mode", mode)

    def _on_volume_slider_changed(self, value: float) -> None:
        self.audio.set_volume(value, animate=False)
        self._vol_persist_timer.start()

    def _persist_volume_setting(self) -> None:
        self.db.set_setting("volume", f"{self.audio.volume():.4f}")
        self.db.set_setting("muted", "1" if self.audio.is_muted() else "0")

    def _on_mute_toggled(self) -> None:
        self.audio.toggle_mute()
        self._persist_volume_setting()

    def _persist_runtime_state(self) -> None:
        self.db.set_setting("volume", f"{self.audio.volume():.4f}")
        self.db.set_setting("muted", "1" if self.audio.is_muted() else "0")
        self.db.set_setting("visualizer_mode", int(self.visualizer.mode()))
        self.db.set_setting("theme_id", self._theme.theme_id)
        if self._current_track is not None:
            self.db.set_setting("last_track_id", self._current_track.id)
            self.db.set_setting("last_position_ms", self.audio.position_ms())
        self.db.checkpoint()

    def _connect_signals(self) -> None:
        # Custom Title Bar
        self.title_bar.import_url_clicked.connect(self._open_import_url_dialog)
        self.title_bar.settings_clicked.connect(self._open_settings_dialog)
        self.title_bar.minimize_clicked.connect(self.showMinimized)
        self.title_bar.maximize_restore_clicked.connect(self._toggle_maximize_restore)
        self.title_bar.close_clicked.connect(self.close)

        # Sidebar navigation & playlist actions
        self.sidebar.nav_selected.connect(self._on_nav_selected)
        self.sidebar.add_files_clicked.connect(self._open_files_dialog)
        self.sidebar.add_folder_clicked.connect(self._open_folder_dialog)
        self.sidebar.import_url_clicked.connect(self._open_import_url_dialog)
        self.sidebar.create_playlist_clicked.connect(self._create_playlist_dialog)
        self.sidebar.rename_playlist_clicked.connect(self._rename_playlist_dialog)
        self.sidebar.delete_playlist_clicked.connect(self._delete_playlist_dialog)
        self.sidebar.files_dropped_on_playlist.connect(self._import_to_playlist)

        # Library interactions
        self.music_library.track_activated.connect(self._on_track_activated)
        self.music_library.toggle_favorite_requested.connect(self._toggle_favorite)
        self.music_library.add_to_playlist_requested.connect(self._add_track_to_playlist)
        self.music_library.create_playlist_with_track_requested.connect(
            self._create_playlist_with_track
        )
        self.music_library.remove_from_playlist_requested.connect(self._remove_track_from_playlist)
        self.music_library.remove_from_library_requested.connect(self._remove_track_from_library)
        self.music_library.link_local_file_requested.connect(self._link_local_file)
        self.music_library.add_files_clicked.connect(self._open_files_dialog)
        self.music_library.add_folder_clicked.connect(self._open_folder_dialog)
        self.music_library.files_dropped.connect(self._on_files_dropped_in_library)

        # Library manager background scan signals
        self.library.library_updated.connect(self._refresh_library_views)
        self.library.scan_progress.connect(self._on_scan_progress)
        self.library.scan_finished.connect(self._on_scan_finished)

        # Now playing & transport controls
        self.now_playing.favorite_toggled.connect(self._toggle_favorite)
        self.now_playing.queue_track_clicked.connect(self._play_track_by_id_in_queue)

        self.controls.play_pause_clicked.connect(self._on_play_pause)
        self.controls.stop_clicked.connect(self._on_stop)
        self.controls.prev_clicked.connect(self.play_previous)
        self.controls.next_clicked.connect(self.play_next)
        self.controls.shuffle_toggled.connect(self._toggle_shuffle)
        self.controls.repeat_cycled.connect(self._cycle_repeat)
        self.controls.seek_requested.connect(self.audio.seek)
        self.controls.volume_changed.connect(self._on_volume_slider_changed)
        self.controls.mute_toggled.connect(self._on_mute_toggled)
        self.controls.shortcuts_clicked.connect(self._show_shortcuts_dialog)

        # Audio engine feedback
        self.audio.playback_state_changed.connect(self._on_playback_state_changed)
        self.audio.position_changed.connect(self._on_position_changed)
        self.audio.duration_changed.connect(self._on_duration_changed)
        self.audio.track_finished.connect(self._on_track_finished)
        self.audio.volume_changed.connect(self.controls.set_volume)
        self.audio.error_occurred.connect(self._on_audio_error)

        # Waveform background ready
        self.waveform_gen.waveform_ready.connect(self._on_waveform_ready)

        # Dynamic accent color propagation
        self.accent_ctrl.color_changed.connect(self._apply_accent_color)

        # Visualizer mode persistence
        self.visualizer.mode_changed.connect(self._on_visualizer_mode_changed)

    def _setup_shortcuts(self) -> None:
        QShortcut(QKeySequence("Ctrl+Right"), self).activated.connect(self.play_next)
        QShortcut(QKeySequence("Ctrl+Left"), self).activated.connect(self.play_previous)
        QShortcut(QKeySequence("Ctrl+O"), self).activated.connect(self._open_files_dialog)
        QShortcut(QKeySequence("Ctrl+Shift+O"), self).activated.connect(self._open_folder_dialog)
        QShortcut(QKeySequence("Ctrl+I"), self).activated.connect(self._open_import_url_dialog)
        QShortcut(QKeySequence("Ctrl+F"), self).activated.connect(self.music_library.focus_search)
        QShortcut(QKeySequence("Ctrl+,"), self).activated.connect(self._open_settings_dialog)

        app = QApplication.instance()
        if app is not None:
            app.installEventFilter(self)
            app.aboutToQuit.connect(self._persist_runtime_state)

    def _toggle_maximize_restore(self) -> None:
        if self.isMaximized():
            self.showNormal()
        else:
            self.showMaximized()

    def _edges_for_global_pos(self, gpos: QPoint) -> Qt.Edge:
        if self.isMaximized() or not self.isVisible():
            return Qt.Edge(0)
        fg = self.frameGeometry()
        if not fg.contains(gpos):
            return Qt.Edge(0)
        m = self._EDGE_MARGIN
        edges = Qt.Edge(0)
        if gpos.x() - fg.left() <= m:
            edges |= Qt.Edge.LeftEdge
        elif fg.right() - gpos.x() <= m:
            edges |= Qt.Edge.RightEdge
        if gpos.y() - fg.top() <= m:
            edges |= Qt.Edge.TopEdge
        elif fg.bottom() - gpos.y() <= m:
            edges |= Qt.Edge.BottomEdge
        return edges

    @staticmethod
    def _cursor_for_edges(edges: Qt.Edge) -> Qt.CursorShape:
        if (edges == (Qt.Edge.LeftEdge | Qt.Edge.TopEdge)) or (
            edges == (Qt.Edge.RightEdge | Qt.Edge.BottomEdge)
        ):
            return Qt.CursorShape.SizeFDiagCursor
        if (edges == (Qt.Edge.RightEdge | Qt.Edge.TopEdge)) or (
            edges == (Qt.Edge.LeftEdge | Qt.Edge.BottomEdge)
        ):
            return Qt.CursorShape.SizeBDiagCursor
        if edges & (Qt.Edge.LeftEdge | Qt.Edge.RightEdge):
            return Qt.CursorShape.SizeHorCursor
        if edges & (Qt.Edge.TopEdge | Qt.Edge.BottomEdge):
            return Qt.CursorShape.SizeVerCursor
        return Qt.CursorShape.ArrowCursor

    def _clear_edge_cursor(self) -> None:
        if self._edge_cursor_overridden:
            QApplication.restoreOverrideCursor()
            self._edge_cursor_overridden = False

    def eventFilter(self, watched: QObject, event: QEvent) -> bool:
        etype = event.type()

        # Frameless native edge resize handling across window border
        if isinstance(watched, QWidget) and watched.window() is self and QApplication.activeModalWidget() is None:
            if etype == QEvent.Type.MouseMove and isinstance(event, QMouseEvent):
                if event.buttons() == Qt.MouseButton.NoButton:
                    edges = self._edges_for_global_pos(event.globalPosition().toPoint())
                    if edges != Qt.Edge(0):
                        shape = self._cursor_for_edges(edges)
                        if not self._edge_cursor_overridden:
                            QApplication.setOverrideCursor(shape)
                            self._edge_cursor_overridden = True
                        else:
                            QApplication.changeOverrideCursor(shape)
                    else:
                        self._clear_edge_cursor()
            elif etype == QEvent.Type.MouseButtonPress and isinstance(event, QMouseEvent):
                if event.button() == Qt.MouseButton.LeftButton:
                    edges = self._edges_for_global_pos(event.globalPosition().toPoint())
                    if edges != Qt.Edge(0) and self.windowHandle() is not None:
                        self._clear_edge_cursor()
                        if self.windowHandle().startSystemResize(edges):
                            return True
            elif etype == QEvent.Type.Leave and watched is self:
                self._clear_edge_cursor()

        if etype == QEvent.Type.KeyPress and isinstance(event, QKeyEvent):
            focus = QApplication.focusWidget()
            typing = isinstance(focus, QLineEdit)
            if not typing and event.modifiers() == Qt.KeyboardModifier.NoModifier:
                key = event.key()
                if key == Qt.Key.Key_Space:
                    self._on_play_pause()
                    return True
                if key == Qt.Key.Key_M:
                    self.audio.toggle_mute()
                    return True
                if key == Qt.Key.Key_1:
                    self.visualizer.set_mode(0)
                    return True
                if key == Qt.Key.Key_2:
                    self.visualizer.set_mode(1)
                    return True
                if key == Qt.Key.Key_3:
                    self.visualizer.set_mode(2)
                    return True
        return super().eventFilter(watched, event)

    def _restore_state(self) -> None:
        # Restore theme & visualizer settings
        theme_id = self.db.get_setting("theme_id", "obsidian")
        self._dynamic_color_enabled = self.db.get_setting("dynamic_color", "1") == "1"
        try:
            self._visualizer_fps = int(self.db.get_setting("visualizer_fps", "60"))
        except ValueError:
            self._visualizer_fps = 60
        try:
            self._peak_hold_seconds = float(self.db.get_setting("peak_hold_seconds", "0.42"))
        except ValueError:
            self._peak_hold_seconds = 0.42

        self.apply_theme(theme_id, persist=False)
        self.visualizer.set_fps(self._visualizer_fps)
        self.visualizer.set_peak_hold_seconds(self._peak_hold_seconds)

        # Restore audio settings
        try:
            vol = float(self.db.get_setting("volume", "0.78"))
        except ValueError:
            vol = 0.78
        muted = self.db.get_setting("muted", "0") == "1"
        self.audio.set_volume(vol, animate=False)
        if muted:
            self.audio.set_muted(True, animate=False)
        self.controls.set_volume(vol, muted)

        # Shuffle & Repeat
        self._shuffle = self.db.get_setting("shuffle", "0") == "1"
        self.controls.set_shuffle(self._shuffle)

        rep = self.db.get_setting("repeat_mode", "off")
        if rep not in ("off", "all", "one"):
            rep = "off"
        self._repeat_mode = rep
        self.controls.set_repeat_mode(rep)

        # Visualizer mode
        try:
            v_mode = int(self.db.get_setting("visualizer_mode", "0"))
        except ValueError:
            v_mode = 0
        self.visualizer.set_mode(max(0, min(2, v_mode)))

        # Active navigation view & library contents
        saved_nav = self.db.get_setting("active_nav", "all")
        self._active_nav = saved_nav
        self._refresh_library_views(animate=False)
        self.sidebar.select_nav(self._active_nav, emit_signal=False)

        # Restore last played track without auto-blasting sound on startup
        last_tid_raw = self.db.get_setting("last_track_id", "")
        last_pos_raw = self.db.get_setting("last_position_ms", "0")
        if last_tid_raw.isdigit():
            tr = self.db.get_track(int(last_tid_raw))
            if tr is not None and (tr.is_remote or Path(tr.file_path).exists()):
                try:
                    pos_ms = max(0, int(last_pos_raw))
                except ValueError:
                    pos_ms = 0
                self._queue = self.music_library.visible_tracks() or self.library.all_tracks()
                self._queue_index = next(
                    (i for i, item in enumerate(self._queue) if item.id == tr.id), -1
                )
                self._load_track(tr, start_ms=pos_ms, autoplay=False)

    def apply_theme(self, theme_id: str, persist: bool = True) -> None:
        """Apply application theme live across stylesheet and every custom QPainter widget."""
        theme = set_active_theme(theme_id)
        self._theme = theme
        if persist:
            self.db.set_setting("theme_id", theme.theme_id)

        app = QApplication.instance()
        if isinstance(app, QApplication):
            app.setStyleSheet(build_global_stylesheet(theme))

        accent_now = self._resolve_target_accent(self._current_track)
        self.accent_ctrl.transition_to(accent_now)

        self.title_bar.apply_theme(theme, QColor(accent_now))
        self.sidebar.apply_theme(theme)
        self.visualizer.apply_theme(theme)
        self.music_library.apply_theme(theme)
        self.now_playing.apply_theme(theme)
        self.controls.apply_theme(theme)
        self._update_toast_style()

    def _resolve_target_accent(self, track: Optional[TrackRecord]) -> str:
        if self._dynamic_color_enabled and track is not None and track.artwork_hash:
            return track.accent_color or self._theme.accent_default
        return self._theme.accent_default

    def _apply_accent_color(self, color: QColor) -> None:
        self.title_bar.set_accent_color(color)
        self.visualizer.set_accent_color(color)
        self.now_playing.set_accent_color(color)
        self.controls.set_accent_color(color)
        self.music_library.set_accent_color(color)
        self.sidebar.set_accent_color(color)

    def _refresh_library_views(self, animate: bool = False) -> None:
        all_tracks = self.library.all_tracks()
        recent = self.library.recently_played()
        favs = self.library.favorites()
        playlists = self.library.playlists()

        total_dur = sum(t.duration_ms for t in all_tracks)
        self.sidebar.set_playlists(playlists)
        self.sidebar.update_counts(len(all_tracks), len(recent), len(favs), total_dur)
        self.music_library.set_playlists(playlists)

        if self._active_nav == "recent":
            self.music_library.set_view("recent", "Recently Played", recent, animate=animate)
        elif self._active_nav == "favorites":
            self.music_library.set_view("favorites", "Favorites", favs, animate=animate)
        elif self._active_nav.startswith("playlist:"):
            pid_str = self._active_nav.split(":", 1)[1]
            pid = int(pid_str) if pid_str.isdigit() else -1
            pl = next((p for p in playlists if p.id == pid), None)
            if pl is not None:
                tracks = self.library.playlist_tracks(pl.id)
                self.music_library.set_view(
                    self._active_nav, pl.name, tracks, playlist_id=pl.id, animate=animate
                )
            else:
                self._active_nav = "all"
                self.sidebar.select_nav("all", emit_signal=False)
                self.music_library.set_view("all", "All Tracks", all_tracks, animate=animate)
        else:
            self.music_library.set_view("all", "All Tracks", all_tracks, animate=animate)

        if self._current_track is not None:
            fresh = self.db.get_track(self._current_track.id)
            if fresh is not None:
                self._current_track = fresh
                self.now_playing.update_favorite_state(fresh.id, fresh.is_favorite)

    def _on_nav_selected(self, nav_key: str) -> None:
        self._active_nav = nav_key
        self.db.set_setting("active_nav", nav_key)
        self._refresh_library_views(animate=True)

    # --- Settings & URL Importer ---

    def _open_settings_dialog(self) -> None:
        dlg = SettingsDialog(
            current_theme_id=self._theme.theme_id,
            dynamic_color_enabled=self._dynamic_color_enabled,
            visualizer_fps=self._visualizer_fps,
            peak_hold_seconds=self._peak_hold_seconds,
            visualizer_mode=int(self.visualizer.mode()),
            current_device_id=self.audio.current_device_id(),
            track_count=self.library.total_count(),
            playlist_count=len(self.library.playlists()),
            parent=self,
        )
        dlg.theme_selected.connect(self._on_settings_theme_selected)
        dlg.dynamic_color_toggled.connect(self._on_dynamic_color_toggled)
        dlg.visualizer_fps_changed.connect(self._on_visualizer_fps_changed)
        dlg.peak_hold_preset_changed.connect(self._on_peak_hold_preset_changed)
        dlg.visualizer_default_mode_changed.connect(self.visualizer.set_mode)
        dlg.audio_device_changed.connect(self.audio.set_audio_device)
        dlg.clear_cache_requested.connect(self._clear_media_cache)
        dlg.import_url_requested.connect(self._open_import_url_dialog)
        dlg.exec()

    def _on_settings_theme_selected(self, theme_id: str) -> None:
        self.apply_theme(theme_id, persist=True)

    def _on_dynamic_color_toggled(self, enabled: bool) -> None:
        self._dynamic_color_enabled = enabled
        self.db.set_setting("dynamic_color", "1" if enabled else "0")
        self.accent_ctrl.transition_to(self._resolve_target_accent(self._current_track))

    def _on_visualizer_fps_changed(self, fps: int) -> None:
        self._visualizer_fps = fps
        self.db.set_setting("visualizer_fps", fps)
        self.visualizer.set_fps(fps)

    def _on_peak_hold_preset_changed(self, seconds: float) -> None:
        self._peak_hold_seconds = seconds
        self.db.set_setting("peak_hold_seconds", seconds)
        self.visualizer.set_peak_hold_seconds(seconds)

    def _clear_media_cache(self) -> None:
        removed = 0
        for folder in (ARTWORK_CACHE_DIR, WAVEFORM_CACHE_DIR):
            if folder.exists():
                for f in folder.iterdir():
                    if f.is_file():
                        try:
                            f.unlink()
                            removed += 1
                        except OSError:
                            pass
        self.show_toast(f"CACHE CLEARED · {removed} FILES REMOVED", 2600)

    def _open_import_url_dialog(self) -> None:
        dlg = ImportPlaylistDialog(
            db=self.db,
            theme=self._theme,
            accent=self.accent_ctrl.current_color(),
            parent=self,
        )
        dlg.playlist_imported.connect(self._on_external_playlist_imported)
        dlg.exec()

    def _on_external_playlist_imported(
        self, pl_obj: object, added_count: int, matched_count: int
    ) -> None:
        pl: PlaylistRecord = pl_obj  # type: ignore[assignment]
        self._active_nav = f"playlist:{pl.id}"
        self.db.set_setting("active_nav", self._active_nav)
        self.sidebar.select_nav(self._active_nav, emit_signal=False)
        self._refresh_library_views(animate=True)
        self.db.checkpoint()
        self.show_toast(
            f"IMPORTED \"{pl.name}\" · {added_count} TRACKS ({matched_count} LOCAL)",
            3600,
        )

    # --- Importing Local Files ---

    def _open_files_dialog(self) -> None:
        files, _ = QFileDialog.getOpenFileNames(
            self,
            "Import Music Files — ARC",
            "",
            audio_file_dialog_filter(),
        )
        if files:
            target_pl = self._current_playlist_id()
            count = self.library.import_paths(files, playlist_id=target_pl)
            if count == 0:
                self.show_toast("NO SUPPORTED AUDIO FILES SELECTED")

    def _open_folder_dialog(self) -> None:
        folder = QFileDialog.getExistingDirectory(self, "Import Music Folder — ARC")
        if folder:
            target_pl = self._current_playlist_id()
            count = self.library.import_paths([folder], playlist_id=target_pl)
            if count == 0:
                self.show_toast("NO SUPPORTED AUDIO FILES FOUND IN FOLDER")

    def _current_playlist_id(self) -> Optional[int]:
        if self._active_nav.startswith("playlist:"):
            raw = self._active_nav.split(":", 1)[1]
            return int(raw) if raw.isdigit() else None
        return None

    def _on_files_dropped_in_library(self, paths: list[str]) -> None:
        count = self.library.import_paths(paths, playlist_id=self._current_playlist_id())
        if count == 0:
            self.show_toast("NO SUPPORTED AUDIO FILES FOUND IN DROP")

    def _import_to_playlist(self, playlist_id: int, paths: list[str]) -> None:
        count = self.library.import_paths(paths, playlist_id=playlist_id)
        if count == 0:
            self.show_toast("NO SUPPORTED AUDIO FILES FOUND IN DROP")

    def _link_local_file(self, track_id: int) -> None:
        chosen, _ = QFileDialog.getOpenFileName(
            self,
            "Link Local Audio File — ARC",
            "",
            audio_file_dialog_filter(),
        )
        if not chosen:
            return
        try:
            meta = extract_track_metadata(chosen)
            updated = self.db.link_track_to_local_file(track_id, meta)
            self._refresh_library_views(animate=False)
            self.show_toast(f"LINKED TO {Path(updated.file_path).name}", 2600)
        except Exception as exc:
            self.show_toast(f"LINK FAILED · {exc}", 3400)

    # --- Playlists ---

    def _create_playlist_dialog(self) -> Optional[int]:
        dlg = PlaylistNameDialog(
            title="New Playlist",
            accent_hex=self.accent_ctrl.current_color().name(),
            parent=self,
        )
        if dlg.exec():
            name = dlg.playlist_name()
            try:
                pl = self.library.create_playlist(name)
                self._active_nav = f"playlist:{pl.id}"
                self.sidebar.select_nav(self._active_nav, emit_signal=False)
                self._refresh_library_views(animate=True)
                return pl.id
            except Exception:
                self.show_toast(f"PLAYLIST \"{name}\" ALREADY EXISTS")
        return None

    def _rename_playlist_dialog(self, playlist_id: int, current_name: str) -> None:
        dlg = PlaylistNameDialog(
            title="Rename Playlist",
            initial_name=current_name,
            accent_hex=self.accent_ctrl.current_color().name(),
            parent=self,
        )
        if dlg.exec():
            new_name = dlg.playlist_name()
            try:
                self.library.rename_playlist(playlist_id, new_name)
            except Exception:
                self.show_toast(f"CANNOT RENAME TO \"{new_name}\"")

    def _delete_playlist_dialog(self, playlist_id: int, name: str) -> None:
        res = QMessageBox.question(
            self,
            "Delete Playlist",
            f"Delete playlist \"{name}\"? Tracks remain in your library.",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
        )
        if res == QMessageBox.StandardButton.Yes:
            self.library.delete_playlist(playlist_id)

    def _add_track_to_playlist(self, playlist_id: int, track_id: int) -> None:
        self.library.add_track_to_playlist(playlist_id, track_id)
        self.show_toast("ADDED TO PLAYLIST", 1800)

    def _create_playlist_with_track(self, track_id: int) -> None:
        pid = self._create_playlist_dialog()
        if pid is not None:
            self.library.add_track_to_playlist(pid, track_id)

    def _remove_track_from_playlist(self, playlist_id: int, track_id: int) -> None:
        self.library.remove_track_from_playlist(playlist_id, track_id)

    def _remove_track_from_library(self, track_id: int) -> None:
        if self._current_track and self._current_track.id == track_id:
            self._on_stop()
        self.library.remove_track(track_id)

    def _toggle_favorite(self, track_id: int) -> None:
        new_state = self.library.toggle_favorite(track_id)
        self.music_library.update_favorite_state(track_id, new_state)
        self.now_playing.update_favorite_state(track_id, new_state)

    # --- Playback & Queue ---

    def _on_track_activated(self, track_id: int, visible_queue: list[TrackRecord]) -> None:
        self._queue = list(visible_queue) if visible_queue else self.library.all_tracks()
        self._queue_index = next(
            (i for i, t in enumerate(self._queue) if t.id == track_id), -1
        )
        target = self._queue[self._queue_index] if self._queue_index >= 0 else self.db.get_track(track_id)
        if target is not None:
            if self._current_track and self._current_track.id != target.id:
                self._play_history.append(self._current_track.id)
            self._load_track(target, start_ms=0, autoplay=True)

    def _play_track_by_id_in_queue(self, track_id: int) -> None:
        idx = next((i for i, t in enumerate(self._queue) if t.id == track_id), -1)
        if idx >= 0:
            if self._current_track:
                self._play_history.append(self._current_track.id)
            self._queue_index = idx
            self._load_track(self._queue[idx], start_ms=0, autoplay=True)

    def _load_track(self, track: TrackRecord, start_ms: int = 0, autoplay: bool = True) -> None:
        self._current_track = track
        self.db.set_setting("last_track_id", track.id)
        self.db.set_setting("last_position_ms", start_ms)

        self.title_bar.set_now_playing_summary(f"{track.artist} — {track.title}")
        self.now_playing.set_track(
            track,
            queue_index=self._queue_index,
            queue_total=len(self._queue),
            animate=True,
        )
        self._update_up_next()
        self.music_library.set_playing_track(track.id, autoplay)
        self.controls.waveform.set_position(start_ms, track.duration_ms)

        self.accent_ctrl.transition_to(self._resolve_target_accent(track))

        if not track.is_remote:
            self.controls.waveform.set_loading(True)
            self.waveform_gen.request_waveform(track.file_path)
            if autoplay:
                self.library.record_play(track.id)
            self.audio.load_and_play(track.file_path, start_ms=start_ms, autoplay=autoplay)
            return

        # Remote / imported track handling
        self.controls.waveform.set_loading(False)
        self.controls.waveform.set_waveform(None)
        if track.source_platform == "soundcloud" and (track.stream_url or track.source_url):
            if autoplay:
                self.library.record_play(track.id)
                self.show_toast("RESOLVING SOUNDCLOUD STREAM...", 2500)
                worker = ResolveStreamWorker(track.id, track.stream_url, track.source_url)
                worker.resolved.connect(self._on_sc_stream_resolved)
                worker.failed.connect(self._on_sc_stream_failed)
                worker.finished.connect(self._cleanup_stream_worker)
                self._stream_workers.append(worker)
                worker.start()
        elif track.stream_url.startswith(("http://", "https://")):
            if autoplay:
                self.library.record_play(track.id)
                self.show_toast("PLAYING 30s PREVIEW · LINK LOCAL FILE FOR FULL TRACK", 2800)
            self.audio.load_and_play(track.stream_url, start_ms=start_ms, autoplay=autoplay)
        else:
            self.audio.stop()
            if autoplay:
                self.show_toast(
                    "NO PLAYABLE STREAM — RIGHT-CLICK TRACK TO LINK LOCAL AUDIO FILE",
                    3600,
                )

    def _on_sc_stream_resolved(self, track_id: int, playable_url: str) -> None:
        if self._current_track is not None and self._current_track.id == track_id:
            self.audio.load_and_play(playable_url, start_ms=0, autoplay=True)

    def _on_sc_stream_failed(self, track_id: int, msg: str) -> None:
        if self._current_track is not None and self._current_track.id == track_id:
            self.show_toast(f"STREAM ERROR · {msg}", 3800)

    def _cleanup_stream_worker(self) -> None:
        w = self.sender()
        if isinstance(w, ResolveStreamWorker):
            if w in self._stream_workers:
                self._stream_workers.remove(w)
            w.deleteLater()

    def _update_up_next(self) -> None:
        if not self._queue or self._queue_index < 0:
            self.now_playing.set_up_next([])
            return
        upcoming = self._queue[self._queue_index + 1 : self._queue_index + 4]
        if len(upcoming) < 3 and self._repeat_mode == "all" and len(self._queue) > 1:
            needed = 3 - len(upcoming)
            upcoming.extend(self._queue[: min(needed, self._queue_index)])
        self.now_playing.set_up_next(upcoming)

    def _on_play_pause(self) -> None:
        if self._current_track is None:
            vis = self.music_library.visible_tracks()
            if vis:
                self._on_track_activated(vis[0].id, vis)
            return
        if self.audio.current_file() is None:
            self._load_track(self._current_track, start_ms=0, autoplay=True)
            return
        self.audio.toggle_play_pause()

    def _on_stop(self) -> None:
        self.audio.stop()
        self.visualizer.set_playing(False)
        self.controls.set_playing(False)
        self.music_library.set_playing_track(
            self._current_track.id if self._current_track else None, False
        )
        self.now_playing.set_playback_status(False, self._queue_index, len(self._queue))
        if self._current_track:
            self.controls.waveform.set_position(0, self._current_track.duration_ms)

    def play_next(self) -> None:
        if not self._queue:
            self._queue = self.music_library.visible_tracks()
        if not self._queue:
            return

        if self._current_track:
            self._play_history.append(self._current_track.id)

        if self._shuffle and len(self._queue) > 1:
            candidates = [i for i in range(len(self._queue)) if i != self._queue_index]
            next_idx = random.choice(candidates)
        else:
            next_idx = self._queue_index + 1
            if next_idx >= len(self._queue):
                if self._repeat_mode == "all":
                    next_idx = 0
                else:
                    return

        self._queue_index = next_idx
        self._load_track(self._queue[next_idx], start_ms=0, autoplay=True)

    def play_previous(self) -> None:
        if not self._queue:
            self._queue = self.music_library.visible_tracks()
        if not self._queue:
            return

        if self.audio.position_ms() > 3000 and self._current_track is not None:
            self.audio.seek(0)
            return

        if self._shuffle and self._play_history:
            prev_id = self._play_history.pop()
            idx = next((i for i, t in enumerate(self._queue) if t.id == prev_id), -1)
            if idx >= 0:
                self._queue_index = idx
                self._load_track(self._queue[idx], start_ms=0, autoplay=True)
                return

        prev_idx = self._queue_index - 1
        if prev_idx < 0:
            prev_idx = len(self._queue) - 1 if self._repeat_mode == "all" else 0
        self._queue_index = prev_idx
        self._load_track(self._queue[prev_idx], start_ms=0, autoplay=True)

    def _on_track_finished(self) -> None:
        if self._current_track is None:
            return
        if self._repeat_mode == "one":
            self._load_track(self._current_track, start_ms=0, autoplay=True)
            return

        if not self._queue:
            self._on_stop()
            return

        if self._shuffle and len(self._queue) > 1:
            self.play_next()
            return

        next_idx = self._queue_index + 1
        if next_idx < len(self._queue):
            self._queue_index = next_idx
            self._load_track(self._queue[next_idx], start_ms=0, autoplay=True)
        elif self._repeat_mode == "all":
            self._queue_index = 0
            self._load_track(self._queue[0], start_ms=0, autoplay=True)
        else:
            self._on_stop()

    def _toggle_shuffle(self) -> None:
        self._shuffle = not self._shuffle
        self.controls.set_shuffle(self._shuffle)
        self.db.set_setting("shuffle", "1" if self._shuffle else "0")

    def _cycle_repeat(self) -> None:
        order = ("off", "all", "one")
        nxt = order[(order.index(self._repeat_mode) + 1) % len(order)]
        self._repeat_mode = nxt
        self.controls.set_repeat_mode(nxt)
        self.db.set_setting("repeat_mode", nxt)
        self._update_up_next()

    def _on_playback_state_changed(self, playing: bool) -> None:
        self.visualizer.set_playing(playing)
        self.controls.set_playing(playing)
        self.music_library.set_playing_track(
            self._current_track.id if self._current_track else None, playing
        )
        self.now_playing.set_playback_status(playing, self._queue_index, len(self._queue))

    def _on_position_changed(self, pos_ms: int) -> None:
        dur = self.audio.duration_ms()
        if dur <= 0 and self._current_track is not None:
            dur = self._current_track.duration_ms
        self.controls.waveform.set_position(pos_ms, dur)
        if abs(pos_ms - self._last_pos_persisted_ms) >= 3000:
            self._last_pos_persisted_ms = pos_ms
            if self._current_track is not None:
                self.db.set_setting("last_position_ms", pos_ms)

    def _on_duration_changed(self, dur_ms: int) -> None:
        if dur_ms > 0 and self._current_track is not None:
            if self._current_track.duration_ms <= 0:
                self._current_track.duration_ms = dur_ms
                self.db.update_duration_if_missing(self._current_track.id, dur_ms)
            self.controls.waveform.set_position(self.audio.position_ms(), dur_ms)

    def _on_waveform_ready(self, file_path: str, bars: object) -> None:
        if self._current_track and self._current_track.file_path == file_path:
            self.controls.waveform.set_waveform(bars)  # type: ignore[arg-type]

    def _show_shortcuts_dialog(self) -> None:
        dlg = ShortcutsDialog(
            accent_hex=self.accent_ctrl.current_color().name(),
            parent=self,
        )
        dlg.exec()

    # Window-wide drag & drop
    def dragEnterEvent(self, event: QDragEnterEvent) -> None:
        if event.mimeData().hasUrls():
            event.acceptProposedAction()
        else:
            super().dragEnterEvent(event)

    def dropEvent(self, event: QDropEvent) -> None:
        if event.mimeData().hasUrls():
            paths = [u.toLocalFile() for u in event.mimeData().urls() if u.isLocalFile()]
            if paths:
                self._on_files_dropped_in_library(paths)
                event.acceptProposedAction()
                return
        super().dropEvent(event)

    def closeEvent(self, event: QCloseEvent) -> None:
        self._clear_edge_cursor()
        self._persist_runtime_state()

        for w in list(self._stream_workers):
            if w.isRunning():
                w.requestInterruption()
                w.wait(800)

        self.visualizer.stop_timer()
        self.audio.unload()
        self.waveform_gen.shutdown()
        self.library.shutdown()
        self.db.close()
        super().closeEvent(event)
