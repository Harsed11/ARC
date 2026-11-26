"""Playlist & track URL importer supporting SoundCloud, Spotify, and Yandex Music."""

from __future__ import annotations

import json
import re
import time
from dataclasses import dataclass, field
from typing import Optional
from urllib.parse import urlparse

import httpx
from PyQt6.QtCore import QThread, pyqtSignal

import config
from core.database import DatabaseManager, PlaylistRecord, TrackRecord
from core.metadata import cache_artwork_bytes

_HTTP_HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
        "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/126.0.0.0 Safari/537.36"
    ),
    "Accept-Language": "ru-RU,ru;q=0.9,en-US;q=0.8,en;q=0.7",
}

_PAREN_RE = re.compile(r"\s*[\(\[].*?[\)\]]")
_NON_ALNUM_RE = re.compile(r"[^\w\s]+", re.UNICODE)
_SPACE_RE = re.compile(r"\s+")

_CACHED_SC_CLIENT_ID: Optional[str] = None


@dataclass
class ImportedTrackItem:
    """Single track parsed from an external streaming platform URL."""

    title: str
    artist: str
    album: str
    duration_ms: int
    platform: str  # 'spotify', 'soundcloud', 'yandex'
    external_id: str
    source_url: str
    stream_url: str = ""
    artwork_url: str = ""
    matched_local_id: Optional[int] = None
    matched_local_title: str = ""

    @property
    def is_playable_remote(self) -> bool:
        return bool(self.stream_url)


@dataclass
class ImportedPlaylistResult:
    """Complete parsed playlist payload ready for preview and import."""

    platform: str
    playlist_title: str
    playlist_url: str
    cover_url: str = ""
    tracks: list[ImportedTrackItem] = field(default_factory=list)


def detect_platform(raw_url: str) -> str:
    """Identify streaming platform ('spotify', 'soundcloud', 'yandex', or 'unknown')."""
    s = raw_url.strip().lower()
    if not s:
        return "unknown"
    if s.startswith("spotify:") or "open.spotify.com" in s or "spotify.link" in s:
        return "spotify"
    if "soundcloud.com" in s or "on.soundcloud.com" in s or "snd.sc" in s:
        return "soundcloud"
    if "music.yandex." in s:
        return "yandex"
    return "unknown"


def _normalize_match_key(text: str) -> str:
    clean = _PAREN_RE.sub("", text.replace("\xa0", " ").lower())
    clean = _NON_ALNUM_RE.sub(" ", clean)
    clean = _SPACE_RE.sub(" ", clean).strip()
    return clean


def match_tracks_to_local_library(
    items: list[ImportedTrackItem],
    local_tracks: list[TrackRecord],
) -> None:
    """Populate matched_local_id on imported items matching existing local tracks."""
    real_locals = [t for t in local_tracks if not t.is_remote]
    if not real_locals:
        return

    exact_map: dict[tuple[str, str], TrackRecord] = {}
    by_title: dict[str, list[TrackRecord]] = {}
    for tr in real_locals:
        na = _normalize_match_key(tr.artist)
        nt = _normalize_match_key(tr.title)
        if nt:
            exact_map[(na, nt)] = tr
            by_title.setdefault(nt, []).append(tr)

    for item in items:
        ia = _normalize_match_key(item.artist)
        it = _normalize_match_key(item.title)
        if not it:
            continue
        match = exact_map.get((ia, it))
        if match is None and it in by_title:
            for cand in by_title[it]:
                ca = _normalize_match_key(cand.artist)
                if not ia or not ca or ia in ca or ca in ia:
                    match = cand
                    break
        if match is not None:
            item.matched_local_id = match.id
            item.matched_local_title = f"{match.artist} — {match.title}"


def _upgrade_sc_art(url: Optional[str]) -> str:
    if not url:
        return ""
    return url.replace("-large.", "-t500x500.").replace("-t200x200.", "-t500x500.")


def _extract_sc_client_id(client: httpx.Client, html_text: str) -> Optional[str]:
    global _CACHED_SC_CLIENT_ID
    m = re.search(r"window\.__sc_hydration\s*=\s*(\[.*?\]);\s*</script>", html_text, re.S)
    if m:
        try:
            hyd = json.loads(m.group(1))
            for entry in hyd:
                if entry.get("hydratable") == "apiClient":
                    cid = entry.get("data", {}).get("id")
                    if cid:
                        _CACHED_SC_CLIENT_ID = str(cid)
                        return _CACHED_SC_CLIENT_ID
        except Exception:
            pass

    for js_url in re.findall(r'https://a-v2\.sndcdn\.com/assets/[^"]+\.js', html_text)[-5:]:
        try:
            r_js = client.get(js_url)
            cm = re.search(r'client_id:"([A-Za-z0-9]{20,40})"', r_js.text)
            if cm:
                _CACHED_SC_CLIENT_ID = cm.group(1)
                return _CACHED_SC_CLIENT_ID
        except Exception:
            continue
    return _CACHED_SC_CLIENT_ID


def _pick_sc_transcoding(transcodings: list[dict]) -> str:
    if not transcodings:
        return ""
    for proto in ("progressive", "hls"):
        for item in transcodings:
            fmt = item.get("format") or {}
            if fmt.get("protocol") == proto and item.get("url"):
                return str(item["url"])
    return str(transcodings[0].get("url") or "")


def resolve_soundcloud_stream(
    transcoding_or_page_url: str,
    permalink_url: str = "",
) -> Optional[str]:
    """Resolve a live playable SoundCloud audio stream URL on demand."""
    global _CACHED_SC_CLIENT_ID
    with httpx.Client(headers=_HTTP_HEADERS, follow_redirects=True, timeout=12.0) as client:
        cid = _CACHED_SC_CLIENT_ID
        if not cid:
            target = permalink_url or "https://soundcloud.com/discover"
            r = client.get(target)
            cid = _extract_sc_client_id(client, r.text)

        if not cid:
            return None

        if "api-v2.soundcloud.com/media/" in transcoding_or_page_url:
            sep = "&" if "?" in transcoding_or_page_url else "?"
            rs = client.get(f"{transcoding_or_page_url}{sep}client_id={cid}")
            if rs.status_code in (401, 403):
                r = client.get(permalink_url or "https://soundcloud.com/discover")
                cid = _extract_sc_client_id(client, r.text)
                if cid:
                    rs = client.get(f"{transcoding_or_page_url}{sep}client_id={cid}")
            if rs.status_code == 200:
                return rs.json().get("url")
        elif permalink_url or transcoding_or_page_url:
            page = permalink_url or transcoding_or_page_url
            r = client.get(page)
            cid = _extract_sc_client_id(client, r.text) or cid
            m = re.search(r"window\.__sc_hydration\s*=\s*(\[.*?\]);\s*</script>", r.text, re.S)
            if m and cid:
                hyd = json.loads(m.group(1))
                sound = next((h["data"] for h in hyd if h.get("hydratable") == "sound"), None)
                if sound:
                    picked = _pick_sc_transcoding(sound.get("media", {}).get("transcodings", []))
                    if picked:
                        rs = client.get(f"{picked}?client_id={cid}")
                        if rs.status_code == 200:
                            return rs.json().get("url")
    return None


def _parse_spotify_target(raw_url: str) -> tuple[str, str]:
    s = raw_url.strip()
    if s.startswith("spotify:"):
        parts = s.split(":")
        if len(parts) >= 3 and parts[1] in ("playlist", "album", "track"):
            return parts[1], parts[2]
    m = re.search(r"open\.spotify\.com/(?:intl-[^/]+/)?(playlist|album|track)/([A-Za-z0-9]+)", s)
    if m:
        return m.group(1), m.group(2)
    raise ValueError("Invalid Spotify playlist, album, or track URL.")


def _fetch_spotify(raw_url: str, client: httpx.Client) -> ImportedPlaylistResult:
    url = raw_url.strip()
    if "spotify.link" in url.lower():
        resp = client.get(url)
        url = str(resp.url)

    kind, entity_id = _parse_spotify_target(url)
    embed_url = f"https://open.spotify.com/embed/{kind}/{entity_id}"
    resp = client.get(embed_url)
    if resp.status_code != 200:
        raise RuntimeError(f"Spotify returned HTTP {resp.status_code}")

    m = re.search(r'<script id="__NEXT_DATA__"[^>]*>(.*?)</script>', resp.text, re.S)
    if not m:
        raise RuntimeError("Could not parse Spotify playlist payload.")

    data = json.loads(m.group(1))
    ent = (
        data.get("props", {})
        .get("pageProps", {})
        .get("state", {})
        .get("data", {})
        .get("entity", {})
    )
    if not ent:
        raise RuntimeError("Spotify playlist is unavailable or private.")

    pl_title = str(ent.get("name") or ent.get("title") or "Spotify Playlist").replace("\xa0", " ").strip()

    cover_url = ""
    sources = (ent.get("coverArt") or {}).get("sources") or (ent.get("visualIdentity") or {}).get("image") or []
    if sources:
        best = max(sources, key=lambda s: int(s.get("maxWidth") or s.get("width") or 0))
        cover_url = str(best.get("url") or "")

    raw_tracks = ent.get("trackList") or ([] if kind != "track" else [ent])
    tracks: list[ImportedTrackItem] = []

    for idx, t in enumerate(raw_tracks):
        title = str(t.get("title") or t.get("name") or "").replace("\xa0", " ").strip()
        if not title:
            continue
        artist = str(t.get("subtitle") or "").replace("\xa0", " ").strip()
        if not artist and t.get("artists"):
            artist = ", ".join(str(a.get("name", "")) for a in t["artists"] if a.get("name"))
        artist = artist or "Unknown Artist"

        uri = str(t.get("uri") or "")
        tid = uri.split(":")[-1] if ":" in uri else f"{entity_id}_{idx}"
        duration_ms = int(t.get("duration") or 0)
        preview = str((t.get("audioPreview") or {}).get("url") or "")

        tracks.append(
            ImportedTrackItem(
                title=title,
                artist=artist,
                album=pl_title if kind == "album" else "Spotify Import",
                duration_ms=duration_ms,
                platform="spotify",
                external_id=f"spotify:{tid}",
                source_url=f"https://open.spotify.com/track/{tid}",
                stream_url=preview,
                artwork_url=cover_url,
            )
        )

    return ImportedPlaylistResult(
        platform="spotify",
        playlist_title=pl_title,
        playlist_url=f"https://open.spotify.com/{kind}/{entity_id}",
        cover_url=cover_url,
        tracks=tracks,
    )


def _fetch_soundcloud(raw_url: str, client: httpx.Client) -> ImportedPlaylistResult:
    resp = client.get(raw_url.strip())
    if resp.status_code != 200:
        raise RuntimeError(f"SoundCloud returned HTTP {resp.status_code}")

    final_url = str(resp.url)
    m = re.search(r"window\.__sc_hydration\s*=\s*(\[.*?\]);\s*</script>", resp.text, re.S)
    if not m:
        raise RuntimeError("Could not parse SoundCloud playlist data.")

    hyd = json.loads(m.group(1))
    client_id = _extract_sc_client_id(client, resp.text)

    playlist_data = None
    sound_data = None
    for item in hyd:
        h_type = item.get("hydratable")
        if h_type in ("playlist", "systemPlaylist"):
            playlist_data = item.get("data")
            break
        if h_type == "sound":
            sound_data = item.get("data")

    if playlist_data is None and sound_data is not None:
        playlist_data = {
            "title": sound_data.get("title") or "SoundCloud Track",
            "artwork_url": sound_data.get("artwork_url"),
            "tracks": [sound_data],
        }
    if not playlist_data:
        raise RuntimeError("SoundCloud link does not point to a public playlist or track.")

    pl_title = str(playlist_data.get("title") or "SoundCloud Playlist").strip()
    raw_tracks: list[dict] = list(playlist_data.get("tracks") or [])[:200]

    missing_ids = [str(t["id"]) for t in raw_tracks if "title" not in t and "id" in t]
    hydrated_by_id: dict[int, dict] = {}
    if missing_ids and client_id:
        for start in range(0, len(missing_ids), 45):
            batch_ids = ",".join(missing_ids[start : start + 45])
            try:
                r_batch = client.get(
                    f"https://api-v2.soundcloud.com/tracks?ids={batch_ids}&client_id={client_id}"
                )
                if r_batch.status_code == 200:
                    for full_t in r_batch.json():
                        if "id" in full_t:
                            hydrated_by_id[int(full_t["id"])] = full_t
            except Exception:
                continue

    cover_url = _upgrade_sc_art(playlist_data.get("artwork_url"))
    tracks: list[ImportedTrackItem] = []

    for raw_t in raw_tracks:
        t = hydrated_by_id.get(int(raw_t["id"]), raw_t) if "id" in raw_t else raw_t
        raw_title = str(t.get("title") or "").strip()
        if not raw_title:
            continue
        user = t.get("user") or {}
        artist = str(user.get("username") or "SoundCloud Artist").strip()
        title = raw_title
        if " - " in raw_title:
            parts = raw_title.split(" - ", 1)
            if parts[0].strip() and parts[1].strip():
                artist = parts[0].strip()
                title = parts[1].strip()

        art_url = _upgrade_sc_art(t.get("artwork_url")) or cover_url
        if not cover_url and art_url:
            cover_url = art_url

        tid = str(t.get("id") or len(tracks))
        permalink = str(t.get("permalink_url") or final_url)
        dur = int(t.get("duration") or t.get("full_duration") or 0)
        trans = (t.get("media") or {}).get("transcodings") or []
        trans_url = _pick_sc_transcoding(trans)

        tracks.append(
            ImportedTrackItem(
                title=title,
                artist=artist,
                album=pl_title,
                duration_ms=dur,
                platform="soundcloud",
                external_id=f"soundcloud:{tid}",
                source_url=permalink,
                stream_url=trans_url,
                artwork_url=art_url,
            )
        )

    return ImportedPlaylistResult(
        platform="soundcloud",
        playlist_title=pl_title,
        playlist_url=final_url,
        cover_url=cover_url,
        tracks=tracks,
    )


def _ym_cover_url(uri: Optional[str]) -> str:
    if not uri:
        return ""
    u = uri.replace("%%", "400x400")
    if u.startswith("http"):
        return u
    return f"https://{u}"


def _fetch_yandex(raw_url: str, client: httpx.Client) -> ImportedPlaylistResult:
    parsed = urlparse(raw_url.strip())
    path = parsed.path.rstrip("/")

    api_url = ""
    mode = "playlist"

    m_user_pl = re.search(r"/users/([^/]+)/playlists/(\d+)", path)
    m_uuid_pl = re.search(r"/playlists/([A-Za-z0-9._-]+)", path)
    m_album = re.search(r"/album/(\d+)(?:/track/(\d+))?", path)

    if m_user_pl:
        owner, kinds = m_user_pl.group(1), m_user_pl.group(2)
        api_url = f"https://api.music.yandex.net/users/{owner}/playlists/{kinds}"
    elif m_uuid_pl:
        uuid = m_uuid_pl.group(1)
        api_url = f"https://api.music.yandex.net/playlist/{uuid}"
    elif m_album:
        alb_id, trk_id = m_album.group(1), m_album.group(2)
        if trk_id:
            mode = "track"
            api_url = f"https://api.music.yandex.net/tracks/{trk_id}"
        else:
            mode = "album"
            api_url = f"https://api.music.yandex.net/albums/{alb_id}/with-tracks"
    else:
        raise ValueError("Unsupported Yandex Music URL format.")

    resp = client.get(api_url)
    if resp.status_code != 200:
        raise RuntimeError(f"Yandex Music API returned HTTP {resp.status_code}")

    result = resp.json().get("result")
    if not result:
        raise RuntimeError("Yandex Music playlist or track is unavailable.")

    if mode == "track":
        tr_list = result if isinstance(result, list) else [result]
        pl_title = tr_list[0].get("title", "Yandex Music Track") if tr_list else "Yandex Track"
        cover_url = _ym_cover_url(tr_list[0].get("coverUri") if tr_list else "")
        raw_items = tr_list
    elif mode == "album":
        pl_title = str(result.get("title") or "Yandex Music Album")
        cover_url = _ym_cover_url(result.get("coverUri") or result.get("ogImage"))
        raw_items = []
        for vol in result.get("volumes") or []:
            raw_items.extend(vol)
    else:
        pl_title = str(result.get("title") or "Yandex Music Playlist")
        cover_url = _ym_cover_url(
            result.get("ogImage")
            or ((result.get("cover") or {}).get("uri"))
            or (((result.get("cover") or {}).get("itemsUri") or [""])[0])
        )
        raw_items = result.get("tracks") or []

    tracks: list[ImportedTrackItem] = []
    for entry in raw_items:
        tr = entry.get("track", entry) if isinstance(entry, dict) else None
        if not tr:
            continue
        title = str(tr.get("title") or "").strip()
        if not title:
            continue
        ver = str(tr.get("version") or "").strip()
        if ver:
            title = f"{title} ({ver})"

        artists = tr.get("artists") or []
        artist = ", ".join(str(a.get("name", "")) for a in artists if a.get("name")) or "Unknown Artist"
        albums = tr.get("albums") or []
        album = str(albums[0].get("title") or pl_title) if albums else pl_title
        alb_id = str(albums[0].get("id") or "") if albums else ""
        tid = str(tr.get("id") or len(tracks))
        dur = int(tr.get("durationMs") or 0)
        art_url = _ym_cover_url(tr.get("coverUri") or tr.get("ogImage")) or cover_url
        if not cover_url and art_url:
            cover_url = art_url

        src_url = (
            f"https://music.yandex.ru/album/{alb_id}/track/{tid}"
            if alb_id
            else f"https://music.yandex.ru/track/{tid}"
        )
        tracks.append(
            ImportedTrackItem(
                title=title,
                artist=artist,
                album=album,
                duration_ms=dur,
                platform="yandex",
                external_id=f"yandex:{tid}",
                source_url=src_url,
                stream_url="",
                artwork_url=art_url,
            )
        )

    return ImportedPlaylistResult(
        platform="yandex",
        playlist_title=pl_title,
        playlist_url=raw_url.strip(),
        cover_url=cover_url,
        tracks=tracks,
    )


def fetch_playlist_from_url(raw_url: str) -> ImportedPlaylistResult:
    """Fetch playlist metadata and tracks from SoundCloud, Spotify, or Yandex Music."""
    platform = detect_platform(raw_url)
    if platform == "unknown":
        raise ValueError(
            "Unsupported link. Paste a SoundCloud, Spotify, or Yandex Music playlist/track URL."
        )
    with httpx.Client(headers=_HTTP_HEADERS, follow_redirects=True, timeout=15.0) as client:
        if platform == "spotify":
            return _fetch_spotify(raw_url, client)
        if platform == "soundcloud":
            return _fetch_soundcloud(raw_url, client)
        return _fetch_yandex(raw_url, client)


def persist_imported_playlist(
    db: DatabaseManager,
    payload: ImportedPlaylistResult,
    playlist_name: str,
    include_unmatched: bool = True,
    download_covers: bool = True,
) -> tuple[PlaylistRecord, int, int]:
    """Save fetched playlist into SQLite, caching cover artwork and matching local files."""
    existing = {p.name.lower(): p for p in db.get_playlists()}
    clean_name = playlist_name.strip() or payload.playlist_title or "Imported Playlist"
    final_name = clean_name
    suffix = 2
    while final_name.lower() in existing:
        final_name = f"{clean_name} ({suffix})"
        suffix += 1

    playlist = db.create_playlist(final_name)

    art_cache: dict[str, tuple[str, str]] = {}
    if download_covers:
        unique_urls = {t.artwork_url for t in payload.tracks if t.artwork_url}
        if payload.cover_url:
            unique_urls.add(payload.cover_url)
        with httpx.Client(headers=_HTTP_HEADERS, follow_redirects=True, timeout=8.0) as client:
            for url in list(unique_urls)[:40]:
                try:
                    r = client.get(url)
                    if r.status_code == 200 and r.content:
                        art_cache[url] = cache_artwork_bytes(r.content)
                except Exception:
                    pass

    added_count = 0
    matched_count = 0
    remote_batch: list[dict] = []
    ordered_track_refs: list[tuple[str, object]] = []

    for item in payload.tracks:
        if item.matched_local_id is not None:
            matched_count += 1
            ordered_track_refs.append(("local", item.matched_local_id))
            continue

        if not include_unmatched:
            continue

        art_hash, accent = art_cache.get(
            item.artwork_url or payload.cover_url,
            ("", config.PALETTE.accent_default),
        )
        virtual_path = f"remote://{item.external_id}"
        codec_map = {
            "soundcloud": "SC",
            "spotify": "SPOT" if item.stream_url else "META",
            "yandex": "YM",
        }
        remote_batch.append(
            {
                "file_path": virtual_path,
                "title": item.title,
                "artist": item.artist,
                "album": item.album,
                "duration_ms": item.duration_ms,
                "bitrate": 160 if item.platform == "soundcloud" else (96 if item.stream_url else 0),
                "sample_rate": 44100,
                "channels": 2,
                "codec": codec_map.get(item.platform, "EXT"),
                "artwork_hash": art_hash,
                "accent_color": accent,
                "file_size": 0,
                "mtime_ns": 0,
                "added_at": time.time(),
                "source_platform": item.platform,
                "source_url": item.source_url,
                "stream_url": item.stream_url,
                "is_remote": True,
            }
        )
        ordered_track_refs.append(("remote", virtual_path))

    by_virtual: dict[str, int] = {}
    if remote_batch:
        inserted = db.upsert_tracks_batch(remote_batch)
        for tr in inserted:
            by_virtual[tr.file_path] = tr.id

    for kind, ref in ordered_track_refs:
        tid = int(ref) if kind == "local" else by_virtual.get(str(ref))
        if tid is not None:
            db.add_track_to_playlist(playlist.id, tid)
            added_count += 1

    return playlist, added_count, matched_count


class FetchPlaylistWorker(QThread):
    """Background thread fetching external playlist metadata and matching local tracks."""

    fetched = pyqtSignal(object)
    failed = pyqtSignal(str)

    def __init__(self, url: str, local_tracks: list[TrackRecord]) -> None:
        super().__init__()
        self.url = url
        self.local_tracks = local_tracks

    def run(self) -> None:
        try:
            res = fetch_playlist_from_url(self.url)
            match_tracks_to_local_library(res.tracks, self.local_tracks)
            if not self.isInterruptionRequested():
                self.fetched.emit(res)
        except Exception as exc:
            if not self.isInterruptionRequested():
                self.failed.emit(str(exc))


class ImportCommitWorker(QThread):
    """Background thread downloading cover art and committing imported playlist to SQLite."""

    completed = pyqtSignal(object, int, int)
    failed = pyqtSignal(str)

    def __init__(
        self,
        db_path: str,
        payload: ImportedPlaylistResult,
        playlist_name: str,
        include_unmatched: bool,
        download_covers: bool,
    ) -> None:
        super().__init__()
        self.db_path = db_path
        self.payload = payload
        self.playlist_name = playlist_name
        self.include_unmatched = include_unmatched
        self.download_covers = download_covers

    def run(self) -> None:
        try:
            db = DatabaseManager(self.db_path)
            try:
                pl, added, matched = persist_imported_playlist(
                    db,
                    self.payload,
                    self.playlist_name,
                    include_unmatched=self.include_unmatched,
                    download_covers=self.download_covers,
                )
            finally:
                db.close()
            if not self.isInterruptionRequested():
                self.completed.emit(pl, added, matched)
        except Exception as exc:
            if not self.isInterruptionRequested():
                self.failed.emit(str(exc))


class ResolveStreamWorker(QThread):
    """Background thread resolving fresh SoundCloud stream URLs without freezing UI."""

    resolved = pyqtSignal(int, str)
    failed = pyqtSignal(int, str)

    def __init__(self, track_id: int, stream_url: str, source_url: str) -> None:
        super().__init__()
        self.track_id = track_id
        self.stream_url = stream_url
        self.source_url = source_url

    def run(self) -> None:
        try:
            url = resolve_soundcloud_stream(self.stream_url, self.source_url)
            if url:
                self.resolved.emit(self.track_id, url)
            else:
                self.failed.emit(self.track_id, "Could not resolve SoundCloud audio stream.")
        except Exception as exc:
            self.failed.emit(self.track_id, str(exc))
