"""SQLite persistence layer for ARC music library, playlists, and settings."""

from __future__ import annotations

import sqlite3
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Optional

import config
from config import PALETTE


@dataclass
class TrackRecord:
    """Represents a single indexed audio track in the library."""

    id: int
    file_path: str
    title: str
    artist: str
    album: str
    duration_ms: int
    bitrate: int
    sample_rate: int
    channels: int
    codec: str
    artwork_hash: str
    accent_color: str
    file_size: int
    mtime_ns: int
    added_at: float
    play_count: int = 0
    last_played_at: float = 0.0
    is_favorite: bool = False
    source_platform: str = "local"
    source_url: str = ""
    stream_url: str = ""
    is_remote: bool = False


@dataclass
class PlaylistRecord:
    """Represents a user playlist with track count."""

    id: int
    name: str
    created_at: float
    track_count: int = 0


class DatabaseManager:
    """Thread-safe SQLite repository for library tracks, playlists, and settings."""

    def __init__(self, db_path: Optional[Path | str] = None) -> None:
        self.db_path = Path(db_path) if db_path is not None else Path(config.DB_PATH)
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self._conn = sqlite3.connect(
            str(self.db_path), check_same_thread=False, timeout=15.0
        )
        self._conn.row_factory = sqlite3.Row
        self._init_schema()

    def _init_schema(self) -> None:
        with self._conn:
            self._conn.execute("PRAGMA foreign_keys = ON;")
            self._conn.execute("PRAGMA journal_mode = WAL;")
            self._conn.execute("PRAGMA wal_autocheckpoint = 1;")
            self._conn.execute(
                """
                CREATE TABLE IF NOT EXISTS tracks (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    file_path TEXT NOT NULL UNIQUE COLLATE NOCASE,
                    title TEXT NOT NULL,
                    artist TEXT NOT NULL,
                    album TEXT NOT NULL,
                    duration_ms INTEGER NOT NULL DEFAULT 0,
                    bitrate INTEGER NOT NULL DEFAULT 0,
                    sample_rate INTEGER NOT NULL DEFAULT 44100,
                    channels INTEGER NOT NULL DEFAULT 2,
                    codec TEXT NOT NULL DEFAULT 'AUDIO',
                    artwork_hash TEXT NOT NULL DEFAULT '',
                    accent_color TEXT NOT NULL DEFAULT '#FF6B1A',
                    file_size INTEGER NOT NULL DEFAULT 0,
                    mtime_ns INTEGER NOT NULL DEFAULT 0,
                    added_at REAL NOT NULL,
                    play_count INTEGER NOT NULL DEFAULT 0,
                    last_played_at REAL NOT NULL DEFAULT 0,
                    is_favorite INTEGER NOT NULL DEFAULT 0
                );
                """
            )
            self._conn.execute(
                """
                CREATE TABLE IF NOT EXISTS playlists (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    name TEXT NOT NULL UNIQUE COLLATE NOCASE,
                    created_at REAL NOT NULL
                );
                """
            )
            self._conn.execute(
                """
                CREATE TABLE IF NOT EXISTS playlist_tracks (
                    playlist_id INTEGER NOT NULL,
                    track_id INTEGER NOT NULL,
                    position INTEGER NOT NULL DEFAULT 0,
                    added_at REAL NOT NULL,
                    PRIMARY KEY (playlist_id, track_id),
                    FOREIGN KEY (playlist_id) REFERENCES playlists(id) ON DELETE CASCADE,
                    FOREIGN KEY (track_id) REFERENCES tracks(id) ON DELETE CASCADE
                );
                """
            )
            self._conn.execute(
                """
                CREATE TABLE IF NOT EXISTS settings (
                    key TEXT PRIMARY KEY,
                    value TEXT NOT NULL
                );
                """
            )
            self._conn.execute(
                "CREATE INDEX IF NOT EXISTS idx_tracks_last_played ON tracks(last_played_at DESC);"
            )
            self._conn.execute(
                "CREATE INDEX IF NOT EXISTS idx_tracks_favorite ON tracks(is_favorite);"
            )
            self._migrate_schema()
            self._migrate_legacy_sonora_db()

    def _migrate_legacy_sonora_db(self) -> None:
        """One-time migration from legacy sonora.db into arc.db if arc.db has no library data yet."""
        if self.db_path.name.lower() != "arc.db":
            return
        legacy_path = self.db_path.parent / "sonora.db"
        if not legacy_path.exists():
            return

        done = self._conn.execute(
            "SELECT value FROM settings WHERE key = 'migrated_from_sonora'"
        ).fetchone()
        if done and str(done["value"]) == "1":
            return

        t_cnt = int(self._conn.execute("SELECT COUNT(*) FROM tracks").fetchone()[0])
        p_cnt = int(self._conn.execute("SELECT COUNT(*) FROM playlists").fetchone()[0])
        if t_cnt > 0 or p_cnt > 0:
            return

        try:
            src = sqlite3.connect(str(legacy_path), timeout=5.0)
            src.row_factory = sqlite3.Row
            src_tracks = src.execute("SELECT * FROM tracks").fetchall()
            src_playlists = src.execute("SELECT * FROM playlists").fetchall()
            src_pl_tracks = src.execute("SELECT * FROM playlist_tracks").fetchall()
            src_settings = src.execute("SELECT * FROM settings").fetchall()
            src.close()
        except Exception:
            return

        if not src_tracks and not src_playlists:
            return

        for r in src_tracks:
            keys = set(r.keys())
            self._conn.execute(
                """
                INSERT OR IGNORE INTO tracks (
                    id, file_path, title, artist, album, duration_ms, bitrate,
                    sample_rate, channels, codec, artwork_hash, accent_color,
                    file_size, mtime_ns, added_at, play_count, last_played_at,
                    is_favorite, source_platform, source_url, stream_url, is_remote
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    int(r["id"]),
                    str(r["file_path"]),
                    str(r["title"]),
                    str(r["artist"]),
                    str(r["album"]),
                    int(r["duration_ms"]),
                    int(r["bitrate"]),
                    int(r["sample_rate"]),
                    int(r["channels"]),
                    str(r["codec"]),
                    str(r["artwork_hash"]),
                    str(r["accent_color"]),
                    int(r["file_size"]),
                    int(r["mtime_ns"]),
                    float(r["added_at"]),
                    int(r["play_count"]),
                    float(r["last_played_at"]),
                    int(r["is_favorite"]),
                    str(r["source_platform"]) if "source_platform" in keys else "local",
                    str(r["source_url"]) if "source_url" in keys else "",
                    str(r["stream_url"]) if "stream_url" in keys else "",
                    int(r["is_remote"]) if "is_remote" in keys else 0,
                ),
            )

        for p in src_playlists:
            self._conn.execute(
                "INSERT OR IGNORE INTO playlists (id, name, created_at) VALUES (?, ?, ?)",
                (int(p["id"]), str(p["name"]), float(p["created_at"])),
            )

        for pt in src_pl_tracks:
            self._conn.execute(
                """
                INSERT OR IGNORE INTO playlist_tracks (playlist_id, track_id, position, added_at)
                VALUES (?, ?, ?, ?)
                """,
                (
                    int(pt["playlist_id"]),
                    int(pt["track_id"]),
                    int(pt["position"]),
                    float(pt["added_at"]),
                ),
            )

        for s in src_settings:
            self._conn.execute(
                """
                INSERT INTO settings (key, value) VALUES (?, ?)
                ON CONFLICT(key) DO UPDATE SET value = excluded.value
                """,
                (str(s["key"]), str(s["value"])),
            )

        self._conn.execute(
            """
            INSERT INTO settings (key, value) VALUES ('migrated_from_sonora', '1')
            ON CONFLICT(key) DO UPDATE SET value = '1'
            """
        )

    def _migrate_schema(self) -> None:
        cols = {
            str(r["name"])
            for r in self._conn.execute("PRAGMA table_info(tracks)").fetchall()
        }
        migrations = (
            ("source_platform", "TEXT NOT NULL DEFAULT 'local'"),
            ("source_url", "TEXT NOT NULL DEFAULT ''"),
            ("stream_url", "TEXT NOT NULL DEFAULT ''"),
            ("is_remote", "INTEGER NOT NULL DEFAULT 0"),
        )
        for col_name, col_def in migrations:
            if col_name not in cols:
                self._conn.execute(
                    f"ALTER TABLE tracks ADD COLUMN {col_name} {col_def};"
                )

    @staticmethod
    def _row_to_track(row: sqlite3.Row) -> TrackRecord:
        keys = set(row.keys())
        return TrackRecord(
            id=int(row["id"]),
            file_path=str(row["file_path"]),
            title=str(row["title"]),
            artist=str(row["artist"]),
            album=str(row["album"]),
            duration_ms=int(row["duration_ms"]),
            bitrate=int(row["bitrate"]),
            sample_rate=int(row["sample_rate"]),
            channels=int(row["channels"]),
            codec=str(row["codec"]),
            artwork_hash=str(row["artwork_hash"]),
            accent_color=str(row["accent_color"]) or PALETTE.accent_default,
            file_size=int(row["file_size"]),
            mtime_ns=int(row["mtime_ns"]),
            added_at=float(row["added_at"]),
            play_count=int(row["play_count"]),
            last_played_at=float(row["last_played_at"]),
            is_favorite=bool(row["is_favorite"]),
            source_platform=str(row["source_platform"]) if "source_platform" in keys else "local",
            source_url=str(row["source_url"]) if "source_url" in keys else "",
            stream_url=str(row["stream_url"]) if "stream_url" in keys else "",
            is_remote=bool(row["is_remote"]) if "is_remote" in keys else False,
        )

    def upsert_track(self, data: dict[str, Any]) -> TrackRecord:
        """Insert or update a track by file_path and return the resulting TrackRecord."""
        now = time.time()
        with self._conn:
            self._conn.execute(
                """
                INSERT INTO tracks (
                    file_path, title, artist, album, duration_ms, bitrate,
                    sample_rate, channels, codec, artwork_hash, accent_color,
                    file_size, mtime_ns, added_at,
                    source_platform, source_url, stream_url, is_remote
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(file_path) DO UPDATE SET
                    title = excluded.title,
                    artist = excluded.artist,
                    album = excluded.album,
                    duration_ms = excluded.duration_ms,
                    bitrate = excluded.bitrate,
                    sample_rate = excluded.sample_rate,
                    channels = excluded.channels,
                    codec = excluded.codec,
                    artwork_hash = excluded.artwork_hash,
                    accent_color = excluded.accent_color,
                    file_size = excluded.file_size,
                    mtime_ns = excluded.mtime_ns,
                    source_platform = excluded.source_platform,
                    source_url = excluded.source_url,
                    stream_url = excluded.stream_url,
                    is_remote = excluded.is_remote;
                """,
                (
                    data["file_path"],
                    data["title"],
                    data["artist"],
                    data["album"],
                    int(data.get("duration_ms", 0)),
                    int(data.get("bitrate", 0)),
                    int(data.get("sample_rate", 44100)),
                    int(data.get("channels", 2)),
                    data.get("codec", "AUDIO"),
                    data.get("artwork_hash", ""),
                    data.get("accent_color", PALETTE.accent_default),
                    int(data.get("file_size", 0)),
                    int(data.get("mtime_ns", 0)),
                    float(data.get("added_at", now)),
                    str(data.get("source_platform", "local")),
                    str(data.get("source_url", "")),
                    str(data.get("stream_url", "")),
                    1 if data.get("is_remote", False) else 0,
                ),
            )
        row = self._conn.execute(
            "SELECT * FROM tracks WHERE file_path = ?",
            (data["file_path"],),
        ).fetchone()
        assert row is not None
        return self._row_to_track(row)

    def upsert_tracks_batch(self, items: list[dict[str, Any]]) -> list[TrackRecord]:
        """Batch-insert or update multiple tracks inside one transaction."""
        if not items:
            return []
        now = time.time()
        with self._conn:
            self._conn.executemany(
                """
                INSERT INTO tracks (
                    file_path, title, artist, album, duration_ms, bitrate,
                    sample_rate, channels, codec, artwork_hash, accent_color,
                    file_size, mtime_ns, added_at,
                    source_platform, source_url, stream_url, is_remote
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(file_path) DO UPDATE SET
                    title = excluded.title,
                    artist = excluded.artist,
                    album = excluded.album,
                    duration_ms = excluded.duration_ms,
                    bitrate = excluded.bitrate,
                    sample_rate = excluded.sample_rate,
                    channels = excluded.channels,
                    codec = excluded.codec,
                    artwork_hash = excluded.artwork_hash,
                    accent_color = excluded.accent_color,
                    file_size = excluded.file_size,
                    mtime_ns = excluded.mtime_ns,
                    source_platform = excluded.source_platform,
                    source_url = excluded.source_url,
                    stream_url = excluded.stream_url,
                    is_remote = excluded.is_remote;
                """,
                [
                    (
                        d["file_path"],
                        d["title"],
                        d["artist"],
                        d["album"],
                        int(d.get("duration_ms", 0)),
                        int(d.get("bitrate", 0)),
                        int(d.get("sample_rate", 44100)),
                        int(d.get("channels", 2)),
                        d.get("codec", "AUDIO"),
                        d.get("artwork_hash", ""),
                        d.get("accent_color", PALETTE.accent_default),
                        int(d.get("file_size", 0)),
                        int(d.get("mtime_ns", 0)),
                        float(d.get("added_at", now)),
                        str(d.get("source_platform", "local")),
                        str(d.get("source_url", "")),
                        str(d.get("stream_url", "")),
                        1 if d.get("is_remote", False) else 0,
                    )
                    for d in items
                ],
            )
        paths = [d["file_path"] for d in items]
        placeholders = ",".join("?" for _ in paths)
        rows = self._conn.execute(
            f"SELECT * FROM tracks WHERE file_path IN ({placeholders})",
            paths,
        ).fetchall()
        return [self._row_to_track(r) for r in rows]

    def get_all_tracks(self) -> list[TrackRecord]:
        rows = self._conn.execute(
            "SELECT * FROM tracks ORDER BY added_at DESC, id DESC"
        ).fetchall()
        return [self._row_to_track(r) for r in rows]

    def get_local_tracks(self) -> list[TrackRecord]:
        rows = self._conn.execute(
            "SELECT * FROM tracks WHERE is_remote = 0 ORDER BY added_at DESC, id DESC"
        ).fetchall()
        return [self._row_to_track(r) for r in rows]

    def get_track(self, track_id: int) -> Optional[TrackRecord]:
        row = self._conn.execute(
            "SELECT * FROM tracks WHERE id = ?", (track_id,)
        ).fetchone()
        return self._row_to_track(row) if row else None

    def get_track_by_path(self, file_path: str) -> Optional[TrackRecord]:
        row = self._conn.execute(
            "SELECT * FROM tracks WHERE file_path = ?", (file_path,)
        ).fetchone()
        return self._row_to_track(row) if row else None

    def get_recently_played(self, limit: int = 100) -> list[TrackRecord]:
        rows = self._conn.execute(
            """
            SELECT * FROM tracks
            WHERE last_played_at > 0
            ORDER BY last_played_at DESC
            LIMIT ?
            """,
            (limit,),
        ).fetchall()
        return [self._row_to_track(r) for r in rows]

    def get_favorites(self) -> list[TrackRecord]:
        rows = self._conn.execute(
            "SELECT * FROM tracks WHERE is_favorite = 1 ORDER BY title COLLATE NOCASE ASC"
        ).fetchall()
        return [self._row_to_track(r) for r in rows]

    def set_favorite(self, track_id: int, is_favorite: bool) -> None:
        with self._conn:
            self._conn.execute(
                "UPDATE tracks SET is_favorite = ? WHERE id = ?",
                (1 if is_favorite else 0, track_id),
            )

    def record_play(self, track_id: int) -> None:
        now = time.time()
        with self._conn:
            self._conn.execute(
                """
                UPDATE tracks
                SET play_count = play_count + 1, last_played_at = ?
                WHERE id = ?
                """,
                (now, track_id),
            )

    def update_duration_if_missing(self, track_id: int, duration_ms: int) -> None:
        if duration_ms <= 0:
            return
        with self._conn:
            self._conn.execute(
                "UPDATE tracks SET duration_ms = ? WHERE id = ? AND duration_ms <= 0",
                (duration_ms, track_id),
            )

    def remove_track(self, track_id: int) -> None:
        with self._conn:
            self._conn.execute("DELETE FROM tracks WHERE id = ?", (track_id,))

    def link_track_to_local_file(self, placeholder_id: int, local_meta: dict[str, Any]) -> TrackRecord:
        """Link an imported remote/external track to a real local audio file."""
        existing = self.get_track_by_path(local_meta["file_path"])
        if existing is not None and existing.id != placeholder_id:
            with self._conn:
                self._conn.execute(
                    "UPDATE OR IGNORE playlist_tracks SET track_id = ? WHERE track_id = ?",
                    (existing.id, placeholder_id),
                )
                self._conn.execute("DELETE FROM tracks WHERE id = ?", (placeholder_id,))
            return existing

        with self._conn:
            self._conn.execute(
                """
                UPDATE tracks SET
                    file_path = ?,
                    title = COALESCE(NULLIF(?, ''), title),
                    artist = COALESCE(NULLIF(?, ''), artist),
                    album = COALESCE(NULLIF(?, ''), album),
                    duration_ms = ?,
                    bitrate = ?,
                    sample_rate = ?,
                    channels = ?,
                    codec = ?,
                    artwork_hash = CASE WHEN ? != '' THEN ? ELSE artwork_hash END,
                    accent_color = CASE WHEN ? != '' THEN ? ELSE accent_color END,
                    file_size = ?,
                    mtime_ns = ?,
                    source_platform = 'local',
                    stream_url = '',
                    is_remote = 0
                WHERE id = ?
                """,
                (
                    local_meta["file_path"],
                    local_meta.get("title", ""),
                    local_meta.get("artist", ""),
                    local_meta.get("album", ""),
                    int(local_meta.get("duration_ms", 0)),
                    int(local_meta.get("bitrate", 0)),
                    int(local_meta.get("sample_rate", 44100)),
                    int(local_meta.get("channels", 2)),
                    local_meta.get("codec", "AUDIO"),
                    local_meta.get("artwork_hash", ""),
                    local_meta.get("artwork_hash", ""),
                    local_meta.get("accent_color", ""),
                    local_meta.get("accent_color", ""),
                    int(local_meta.get("file_size", 0)),
                    int(local_meta.get("mtime_ns", 0)),
                    placeholder_id,
                ),
            )
        updated = self.get_track(placeholder_id)
        assert updated is not None
        return updated

    def get_track_count(self) -> int:
        row = self._conn.execute("SELECT COUNT(*) AS cnt FROM tracks").fetchone()
        return int(row["cnt"]) if row else 0

    def get_local_tracks(self) -> list[TrackRecord]:
        rows = self._conn.execute(
            "SELECT * FROM tracks WHERE is_remote = 0 ORDER BY added_at DESC, id DESC"
        ).fetchall()
        return [self._row_to_track(r) for r in rows]

    def update_track_stream_url(self, track_id: int, stream_url: str) -> None:
        with self._conn:
            self._conn.execute(
                "UPDATE tracks SET stream_url = ? WHERE id = ?",
                (stream_url, track_id),
            )

    def link_track_to_local(self, track_id: int, data: dict[str, Any]) -> Optional[TrackRecord]:
        """Convert a remote/external track entry to a local playable audio file."""
        with self._conn:
            self._conn.execute(
                """
                UPDATE tracks SET
                    file_path = ?,
                    duration_ms = CASE WHEN ? > 0 THEN ? ELSE duration_ms END,
                    bitrate = ?,
                    sample_rate = ?,
                    channels = ?,
                    codec = ?,
                    artwork_hash = CASE WHEN artwork_hash = '' THEN ? ELSE artwork_hash END,
                    accent_color = CASE WHEN artwork_hash = '' THEN ? ELSE accent_color END,
                    file_size = ?,
                    mtime_ns = ?,
                    source_platform = 'local',
                    stream_url = '',
                    is_remote = 0
                WHERE id = ?
                """,
                (
                    data["file_path"],
                    int(data.get("duration_ms", 0)),
                    int(data.get("duration_ms", 0)),
                    int(data.get("bitrate", 0)),
                    int(data.get("sample_rate", 44100)),
                    int(data.get("channels", 2)),
                    str(data.get("codec", "AUDIO")),
                    str(data.get("artwork_hash", "")),
                    str(data.get("accent_color", PALETTE.accent_default)),
                    int(data.get("file_size", 0)),
                    int(data.get("mtime_ns", 0)),
                    track_id,
                ),
            )
        return self.get_track(track_id)

    # --- Playlists ---

    def get_playlists(self) -> list[PlaylistRecord]:
        rows = self._conn.execute(
            """
            SELECT p.id, p.name, p.created_at, COUNT(pt.track_id) AS track_count
            FROM playlists p
            LEFT JOIN playlist_tracks pt ON p.id = pt.playlist_id
            GROUP BY p.id
            ORDER BY p.created_at ASC, p.id ASC
            """
        ).fetchall()
        return [
            PlaylistRecord(
                id=int(r["id"]),
                name=str(r["name"]),
                created_at=float(r["created_at"]),
                track_count=int(r["track_count"]),
            )
            for r in rows
        ]

    def create_playlist(self, name: str) -> PlaylistRecord:
        clean_name = name.strip()
        if not clean_name:
            raise ValueError("Playlist name cannot be empty.")
        now = time.time()
        with self._conn:
            cur = self._conn.execute(
                "INSERT INTO playlists (name, created_at) VALUES (?, ?)",
                (clean_name, now),
            )
            pid = int(cur.lastrowid)
        return PlaylistRecord(id=pid, name=clean_name, created_at=now, track_count=0)

    def rename_playlist(self, playlist_id: int, new_name: str) -> None:
        clean_name = new_name.strip()
        if not clean_name:
            raise ValueError("Playlist name cannot be empty.")
        with self._conn:
            self._conn.execute(
                "UPDATE playlists SET name = ? WHERE id = ?",
                (clean_name, playlist_id),
            )

    def delete_playlist(self, playlist_id: int) -> None:
        with self._conn:
            self._conn.execute("DELETE FROM playlists WHERE id = ?", (playlist_id,))

    def add_track_to_playlist(self, playlist_id: int, track_id: int) -> None:
        now = time.time()
        with self._conn:
            row = self._conn.execute(
                "SELECT COALESCE(MAX(position), -1) + 1 AS next_pos FROM playlist_tracks WHERE playlist_id = ?",
                (playlist_id,),
            ).fetchone()
            next_pos = int(row["next_pos"]) if row else 0
            self._conn.execute(
                """
                INSERT OR IGNORE INTO playlist_tracks (playlist_id, track_id, position, added_at)
                VALUES (?, ?, ?, ?)
                """,
                (playlist_id, track_id, next_pos, now),
            )

    def remove_track_from_playlist(self, playlist_id: int, track_id: int) -> None:
        with self._conn:
            self._conn.execute(
                "DELETE FROM playlist_tracks WHERE playlist_id = ? AND track_id = ?",
                (playlist_id, track_id),
            )

    def get_playlist_tracks(self, playlist_id: int) -> list[TrackRecord]:
        rows = self._conn.execute(
            """
            SELECT t.*
            FROM tracks t
            INNER JOIN playlist_tracks pt ON pt.track_id = t.id
            WHERE pt.playlist_id = ?
            ORDER BY pt.position ASC, pt.added_at ASC
            """,
            (playlist_id,),
        ).fetchall()
        return [self._row_to_track(r) for r in rows]

    # --- Settings ---

    def get_setting(self, key: str, default: str = "") -> str:
        row = self._conn.execute(
            "SELECT value FROM settings WHERE key = ?", (key,)
        ).fetchone()
        return str(row["value"]) if row else default

    def set_setting(self, key: str, value: Any) -> None:
        with self._conn:
            self._conn.execute(
                """
                INSERT INTO settings (key, value) VALUES (?, ?)
                ON CONFLICT(key) DO UPDATE SET value = excluded.value
                """,
                (key, str(value)),
            )

    def checkpoint(self) -> None:
        """Flush WAL frames directly into the primary SQLite database file."""
        try:
            self._conn.execute("PRAGMA wal_checkpoint(TRUNCATE);")
        except sqlite3.Error:
            pass

    def close(self) -> None:
        self.checkpoint()
        self._conn.close()
