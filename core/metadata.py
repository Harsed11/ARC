"""Audio metadata, technical stream info, and embedded/folder artwork extraction."""

from __future__ import annotations

import hashlib
import os
import re
from pathlib import Path
from typing import Any, Optional

import mutagen
from mutagen.asf import ASF
from mutagen.flac import FLAC
from mutagen.id3 import ID3
from mutagen.mp3 import MP3
from mutagen.mp4 import MP4
from mutagen.oggopus import OggOpus
from mutagen.oggvorbis import OggVorbis
from mutagen.wave import WAVE

from config import ARTWORK_CACHE_DIR, PALETTE, SUPPORTED_IMAGE_NAMES
from core.color_extractor import extract_dominant_color_from_bytes

_TRACK_NUM_PREFIX_RE = re.compile(r"^\s*\d{1,3}\s*[-._)]\s*")


def _first_str(value: Any) -> str:
    if value is None:
        return ""
    if isinstance(value, (list, tuple)):
        for item in value:
            s = _first_str(item)
            if s:
                return s
        return ""
    if hasattr(value, "text"):
        return _first_str(value.text)
    return str(value).strip()


def _parse_filename_fallback(path: Path) -> tuple[str, str]:
    """Infer (artist, title) cleanly from filename when ID3/Vorbis tags are absent."""
    stem = _TRACK_NUM_PREFIX_RE.sub("", path.stem).strip()
    if " - " in stem:
        parts = stem.split(" - ", 1)
        artist = parts[0].strip() or "Unknown Artist"
        title = parts[1].strip() or stem
        return artist, title
    return "Unknown Artist", stem or path.stem


def _detect_image_ext(raw: bytes) -> str:
    if raw.startswith(b"\x89PNG"):
        return ".png"
    if raw.startswith(b"RIFF") and b"WEBP" in raw[:16]:
        return ".webp"
    return ".jpg"


def _extract_embedded_artwork_bytes(audio: Any) -> Optional[bytes]:
    if audio is None:
        return None

    # MP3 / ID3 / WAVE with ID3
    tags = getattr(audio, "tags", None)
    if isinstance(tags, ID3) or (tags is not None and hasattr(tags, "getall")):
        try:
            apics = tags.getall("APIC")
            if apics:
                # Prefer Front Cover (type 3) if available
                for pic in apics:
                    if getattr(pic, "type", 0) == 3 and pic.data:
                        return bytes(pic.data)
                if apics[0].data:
                    return bytes(apics[0].data)
        except Exception:
            pass

    # FLAC
    if isinstance(audio, FLAC) and audio.pictures:
        for pic in audio.pictures:
            if pic.type == 3 and pic.data:
                return bytes(pic.data)
        if audio.pictures[0].data:
            return bytes(audio.pictures[0].data)

    # MP4 / M4A
    if isinstance(audio, MP4) and tags:
        covr = tags.get("covr")
        if covr:
            return bytes(covr[0])

    # OGG Vorbis / Opus (metadata_block_picture base64)
    if isinstance(audio, (OggVorbis, OggOpus)) and tags:
        import base64
        from mutagen.flac import Picture

        b64_list = tags.get("metadata_block_picture")
        if b64_list:
            try:
                raw_pic = base64.b64decode(b64_list[0])
                pic = Picture(raw_pic)
                if pic.data:
                    return bytes(pic.data)
            except Exception:
                pass

    # WMA / ASF
    if isinstance(audio, ASF) and tags:
        wm_pics = tags.get("WM/Picture")
        if wm_pics:
            raw = getattr(wm_pics[0], "value", None)
            if isinstance(raw, (bytes, bytearray)) and len(raw) > 16:
                # Find JPEG or PNG header inside ASF picture binary blob
                for sig in (b"\xff\xd8\xff", b"\x89PNG"):
                    idx = raw.find(sig)
                    if idx != -1:
                        return bytes(raw[idx:])

    return None


def _find_folder_cover(audio_path: Path) -> Optional[Path]:
    parent = audio_path.parent
    try:
        entries = {entry.name.lower(): entry for entry in parent.iterdir() if entry.is_file()}
    except OSError:
        return None
    for candidate in SUPPORTED_IMAGE_NAMES:
        if candidate in entries:
            return entries[candidate]
    return None


def cache_artwork_bytes(raw_bytes: bytes) -> tuple[str, str]:
    """Store artwork in cache/artwork/<sha1>.<ext> and return (hash, dominant_hex)."""
    ARTWORK_CACHE_DIR.mkdir(parents=True, exist_ok=True)
    digest = hashlib.sha1(raw_bytes).hexdigest()
    ext = _detect_image_ext(raw_bytes)
    target = ARTWORK_CACHE_DIR / f"{digest}{ext}"
    if not target.exists():
        target.write_bytes(raw_bytes)
    accent = extract_dominant_color_from_bytes(raw_bytes, fallback=PALETTE.accent_default)
    return digest, accent


def resolve_cached_artwork_path(artwork_hash: str) -> Optional[Path]:
    """Find cached artwork file path by hash."""
    if not artwork_hash:
        return None
    for ext in (".jpg", ".png", ".webp"):
        candidate = ARTWORK_CACHE_DIR / f"{artwork_hash}{ext}"
        if candidate.exists():
            return candidate
    return None


def extract_track_metadata(file_path: str | Path) -> dict[str, Any]:
    """Extract full audio tags, stream details, cached cover hash, and dominant color."""
    path = Path(os.path.normpath(os.path.abspath(str(file_path))))
    stat = path.stat()

    fallback_artist, fallback_title = _parse_filename_fallback(path)
    title = fallback_title
    artist = fallback_artist
    album = "Unknown Album"
    duration_ms = 0
    bitrate = 0
    sample_rate = 44100
    channels = 2
    codec = path.suffix.lstrip(".").upper() or "AUDIO"
    artwork_hash = ""
    accent_color = PALETTE.accent_default

    audio = None
    try:
        audio = mutagen.File(str(path), easy=False)
    except Exception:
        audio = None

    if audio is not None:
        info = getattr(audio, "info", None)
        if info is not None:
            length = float(getattr(info, "length", 0.0) or 0.0)
            if length > 0:
                duration_ms = int(round(length * 1000))
            bitrate = int((getattr(info, "bitrate", 0) or 0) // 1000)
            sample_rate = int(getattr(info, "sample_rate", 44100) or 44100)
            channels = int(getattr(info, "channels", 2) or 2)

        if isinstance(audio, MP3):
            codec = "MP3"
        elif isinstance(audio, FLAC):
            codec = "FLAC"
        elif isinstance(audio, WAVE):
            codec = "WAV"
        elif isinstance(audio, MP4):
            codec = "M4A"
        elif isinstance(audio, OggOpus):
            codec = "OPUS"
        elif isinstance(audio, OggVorbis):
            codec = "OGG"

        # Easy tags lookup + raw tag fallback (handles WAVE/AIFF with ID3 tags too)
        found_title = ""
        found_artist = ""
        found_album = ""

        easy = None
        try:
            easy = mutagen.File(str(path), easy=True)
        except Exception:
            easy = None

        if easy is not None and getattr(easy, "tags", None):
            found_title = _first_str(easy.tags.get("title"))
            found_artist = _first_str(easy.tags.get("artist")) or _first_str(
                easy.tags.get("albumartist")
            )
            found_album = _first_str(easy.tags.get("album"))

        if getattr(audio, "tags", None):
            tags = audio.tags
            if not found_title:
                for key in ("TIT2", "\xa9nam", "Title", "INAM"):
                    val = _first_str(tags.get(key))
                    if val:
                        found_title = val
                        break
            if not found_artist:
                for key in ("TPE1", "TPE2", "\xa9ART", "Author", "IART"):
                    val = _first_str(tags.get(key))
                    if val:
                        found_artist = val
                        break
            if not found_album:
                for key in ("TALB", "\xa9alb", "WM/AlbumTitle", "IPRD"):
                    val = _first_str(tags.get(key))
                    if val:
                        found_album = val
                        break

        if found_title:
            title = found_title
        if found_artist:
            artist = found_artist
        if found_album:
            album = found_album

        art_bytes = _extract_embedded_artwork_bytes(audio)
        if art_bytes:
            artwork_hash, accent_color = cache_artwork_bytes(art_bytes)

    if not artwork_hash:
        folder_cover = _find_folder_cover(path)
        if folder_cover is not None:
            try:
                raw = folder_cover.read_bytes()
                if raw:
                    artwork_hash, accent_color = cache_artwork_bytes(raw)
            except OSError:
                pass

    return {
        "file_path": str(path),
        "title": title or fallback_title,
        "artist": artist or "Unknown Artist",
        "album": album or "Unknown Album",
        "duration_ms": duration_ms,
        "bitrate": bitrate,
        "sample_rate": sample_rate,
        "channels": channels,
        "codec": codec,
        "artwork_hash": artwork_hash,
        "accent_color": accent_color,
        "file_size": int(stat.st_size),
        "mtime_ns": int(stat.st_mtime_ns),
    }
