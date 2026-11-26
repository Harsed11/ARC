"""Global configuration, color themes, typography, DSP constants, and paths for ARC."""

from __future__ import annotations

import os
import sys
from dataclasses import dataclass
from pathlib import Path

APP_NAME = "ARC"
APP_SUBTITLE = "ALL RESOURCES CONNECTED"
APP_VERSION = "1.1.0"

IS_FROZEN = bool(getattr(sys, "frozen", False))
_SOURCE_DIR = Path(__file__).resolve().parent
BASE_DIR = Path(getattr(sys, "_MEIPASS", _SOURCE_DIR)) if IS_FROZEN else _SOURCE_DIR
ASSETS_DIR = BASE_DIR / "assets"
ICONS_DIR = ASSETS_DIR / "icons"
FONTS_DIR = ASSETS_DIR / "fonts"
IMAGES_DIR = ASSETS_DIR / "images"


def _resolve_cache_dir() -> Path:
    """Return persistent writable cache directory across source and frozen runs."""
    override = os.environ.get("ARC_DATA_DIR")
    if override:
        return Path(override)
    if IS_FROZEN:
        portable_cache = Path(sys.executable).resolve().parent / "cache"
        if (portable_cache / "arc.db").exists():
            return portable_cache
        local_app = Path(os.environ.get("LOCALAPPDATA") or (Path.home() / "AppData" / "Local"))
        return local_app / APP_NAME / "cache"
    return _SOURCE_DIR / "cache"


CACHE_DIR = _resolve_cache_dir()
RUNTIME_ICONS_DIR = CACHE_DIR / "icons"
ARTWORK_CACHE_DIR = CACHE_DIR / "artwork"
WAVEFORM_CACHE_DIR = CACHE_DIR / "waveforms"
DB_PATH = CACHE_DIR / "arc.db"

SUPPORTED_AUDIO_EXTENSIONS: tuple[str, ...] = (
    ".mp3",
    ".wav",
    ".flac",
    ".ogg",
    ".m4a",
    ".aac",
    ".opus",
    ".wma",
    ".aiff",
    ".aif",
)

SUPPORTED_IMAGE_NAMES: tuple[str, ...] = (
    "cover.jpg",
    "cover.jpeg",
    "cover.png",
    "cover.webp",
    "folder.jpg",
    "folder.jpeg",
    "folder.png",
    "front.jpg",
    "front.png",
    "album.jpg",
    "album.png",
    "artwork.jpg",
    "artwork.png",
)


@dataclass(frozen=True)
class ThemePalette:
    """Cohesive color palette definition for ARC themes."""

    theme_id: str = "obsidian"
    name: str = "Obsidian Studio"
    description: str = "Deep charcoal & industrial orange"
    is_light: bool = False

    bg_primary: str = "#090A0C"
    bg_secondary: str = "#121417"
    bg_elevated: str = "#181B20"
    bg_hover: str = "#1F232A"
    bg_inset: str = "#0D0F12"
    bg_selected: str = "#1C1F26"
    bg_titlebar: str = "#0C0D10"

    border_hairline: str = "#1E2229"
    border_subtle: str = "#262B34"
    border_strong: str = "#333945"

    text_primary: str = "#F2F4F7"
    text_secondary: str = "#9CA4B2"
    text_muted: str = "#5D6575"
    text_dim: str = "#404654"
    text_on_accent: str = "#090A0C"

    accent_default: str = "#FF6B1A"
    accent_hover: str = "#FF813B"
    accent_pressed: str = "#E0550B"

    waveform_unplayed: str = "#2A303B"
    waveform_hover_tint: str = "#596375"

    meter_grid: str = "#1A1D24"
    meter_label: str = "#4E5665"
    peak_cap: str = "#F5F7FA"
    danger: str = "#E5484D"
    success: str = "#30A46C"


THEMES: dict[str, ThemePalette] = {
    "obsidian": ThemePalette(
        theme_id="obsidian",
        name="Obsidian Studio",
        description="Deep charcoal & industrial orange",
        is_light=False,
    ),
    "graphite": ThemePalette(
        theme_id="graphite",
        name="Graphite Slate",
        description="Cool anodized slate & precision blue",
        is_light=False,
        bg_primary="#0C0F14",
        bg_secondary="#141820",
        bg_elevated="#1B212C",
        bg_hover="#232A38",
        bg_inset="#0F131A",
        bg_selected="#1E2532",
        bg_titlebar="#0E1218",
        border_hairline="#212834",
        border_subtle="#2B3444",
        border_strong="#3B475C",
        accent_default="#3B9EFF",
        accent_hover="#60B2FF",
        accent_pressed="#1C7ED6",
        waveform_unplayed="#2B3444",
        meter_grid="#1A202B",
    ),
    "analog": ThemePalette(
        theme_id="analog",
        name="Warm Analog",
        description="Espresso console & amber gold",
        is_light=False,
        bg_primary="#0D0B09",
        bg_secondary="#161310",
        bg_elevated="#1E1A15",
        bg_hover="#27221C",
        bg_inset="#100E0B",
        bg_selected="#231E18",
        bg_titlebar="#110E0B",
        border_hairline="#25201A",
        border_subtle="#312A22",
        border_strong="#42392E",
        text_primary="#F4EFEA",
        text_secondary="#AEA498",
        text_muted="#736A60",
        text_dim="#504941",
        accent_default="#E59838",
        accent_hover="#F0AC54",
        accent_pressed="#C97D1E",
        waveform_unplayed="#332C24",
        meter_grid="#1E1A15",
        meter_label="#665E54",
    ),
    "emerald": ThemePalette(
        theme_id="emerald",
        name="Emerald Console",
        description="Broadcast dark & signal emerald",
        is_light=False,
        bg_primary="#080C0B",
        bg_secondary="#101715",
        bg_elevated="#16201D",
        bg_hover="#1D2A26",
        bg_inset="#0B100E",
        bg_selected="#182521",
        bg_titlebar="#0A0F0D",
        border_hairline="#1B2723",
        border_subtle="#24342F",
        border_strong="#324740",
        accent_default="#22C57E",
        accent_hover="#3CD993",
        accent_pressed="#169E63",
        waveform_unplayed="#253630",
        meter_grid="#16221E",
    ),
    "daylight": ThemePalette(
        theme_id="daylight",
        name="Minimal Daylight",
        description="Architectural matte light studio",
        is_light=True,
        bg_primary="#F3F4F6",
        bg_secondary="#FFFFFF",
        bg_elevated="#EAECEF",
        bg_hover="#E0E4E9",
        bg_inset="#E9ECEF",
        bg_selected="#E2E7EE",
        bg_titlebar="#FAFAFB",
        border_hairline="#DCE0E7",
        border_subtle="#C9D0DA",
        border_strong="#AEB7C4",
        text_primary="#111418",
        text_secondary="#4B5563",
        text_muted="#6B7280",
        text_dim="#9CA3AF",
        text_on_accent="#FFFFFF",
        accent_default="#E8590C",
        accent_hover="#F76707",
        accent_pressed="#D9480F",
        waveform_unplayed="#C6CDD8",
        waveform_hover_tint="#8D98A9",
        meter_grid="#DFE3EA",
        meter_label="#7B8494",
        peak_cap="#1A1E24",
    ),
}

PALETTE: ThemePalette = THEMES["obsidian"]


def get_theme(theme_id: str) -> ThemePalette:
    """Return ThemePalette by identifier, falling back to Obsidian Studio."""
    return THEMES.get(theme_id, THEMES["obsidian"])


def set_active_theme(theme_id: str) -> ThemePalette:
    """Update global PALETTE reference to the selected theme."""
    global PALETTE
    PALETTE = get_theme(theme_id)
    return PALETTE


# Audio & DSP Constants
AUDIO_SAMPLE_RATE = 44100
AUDIO_CHANNELS = 2
FFT_WINDOW_SAMPLES = 2048
FFT_SIZE = 4096
VISUALIZER_FPS = 60
VISUALIZER_TIMER_MS = 16
WAVEFORM_BAR_COUNT = 160
SPECTRUM_BAR_COUNT = 52
BASS_BAR_COUNT = 32
FULL_SPECTRUM_BAR_COUNT = 56

# Typography
UI_FONT_FAMILY = "Segoe UI Variable"
UI_FONT_FALLBACKS = ("Segoe UI Variable", "Segoe UI", "Bahnschrift", "Arial")
MONO_FONT_FAMILY = "Cascadia Mono"
MONO_FONT_FALLBACKS = ("Cascadia Mono", "Consolas", "Courier New")


def ensure_directories() -> None:
    """Create required writable cache directories and dev asset folders if missing."""
    writable_dirs = [
        CACHE_DIR,
        RUNTIME_ICONS_DIR,
        ARTWORK_CACHE_DIR,
        WAVEFORM_CACHE_DIR,
    ]
    if not IS_FROZEN:
        writable_dirs = [ASSETS_DIR, ICONS_DIR, FONTS_DIR, IMAGES_DIR, *writable_dirs]
    for directory in writable_dirs:
        directory.mkdir(parents=True, exist_ok=True)


def audio_file_dialog_filter() -> str:
    """Return QFileDialog filter string for supported audio formats."""
    exts = " ".join(f"*{ext}" for ext in SUPPORTED_AUDIO_EXTENSIONS)
    return f"Audio Files ({exts});;All Files (*.*)"


def configure_qt_environment() -> None:
    """Reduce noisy backend stderr logging before QApplication initializes."""
    os.environ.setdefault("QT_LOGGING_RULES", "qt.multimedia.ffmpeg*=false")
