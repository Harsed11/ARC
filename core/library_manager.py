"""Background music file/folder scanning and library management."""

from __future__ import annotations

import os
from pathlib import Path
from typing import Iterable, Optional

from PyQt6.QtCore import QObject, QThread, pyqtSignal

from config import SUPPORTED_AUDIO_EXTENSIONS
from core.database import DatabaseManager, PlaylistRecord, TrackRecord
from core.metadata import extract_track_metadata


def collect_audio_paths(inputs: Iterable[str | Path]) -> list[Path]:
    """Recursively collect supported audio files from mixed file/folder inputs."""
    collected: list[Path] = []
    seen: set[str] = set()
    ext_set = set(SUPPORTED_AUDIO_EXTENSIONS)

    for raw in inputs:
        p = Path(raw)
        if not p.exists():
            continue
        if p.is_file():
            if p.suffix.lower() in ext_set:
                norm = os.path.normcase(os.path.abspath(str(p)))
                if norm not in seen:
                    seen.add(norm)
                    collected.append(Path(os.path.normpath(os.path.abspath(str(p)))))
        elif p.is_dir():
            for root, _dirs, files in os.walk(p):
                files.sort()
                for fname in files:
                    fpath = Path(root) / fname
                    if fpath.suffix.lower() in ext_set:
                        norm = os.path.normcase(os.path.abspath(str(fpath)))
                        if norm not in seen:
                            seen.add(norm)
                            collected.append(Path(os.path.normpath(os.path.abspath(str(fpath)))))
    return collected


class _ScanWorker(QThread):
    """Background metadata + artwork scanner emitting incremental batches to UI."""

    batch_ready = pyqtSignal(list, object)  # list[dict], Optional[int]
    progress_changed = pyqtSignal(int, int)  # done, total
    scan_completed = pyqtSignal(int)  # total processed

    def __init__(self, paths: list[Path], target_playlist_id: Optional[int] = None) -> None:
        super().__init__()
        self.paths = paths
        self.target_playlist_id = target_playlist_id

    def run(self) -> None:
        total = len(self.paths)
        batch: list[dict] = []
        processed = 0

        for idx, path in enumerate(self.paths, start=1):
            if self.isInterruptionRequested():
                break
            try:
                meta = extract_track_metadata(path)
                batch.append(meta)
                processed += 1
            except Exception:
                pass

            if len(batch) >= 12:
                self.batch_ready.emit(batch, self.target_playlist_id)
                batch = []
            if idx % 4 == 0 or idx == total:
                self.progress_changed.emit(idx, total)

        if batch and not self.isInterruptionRequested():
            self.batch_ready.emit(batch, self.target_playlist_id)
        self.scan_completed.emit(processed)


class LibraryManager(QObject):
    """High-level coordinator between background scanning, SQLite storage, and UI."""

    tracks_added = pyqtSignal(list)  # list[TrackRecord]
    library_updated = pyqtSignal()
    scan_progress = pyqtSignal(int, int)  # processed, total
    scan_finished = pyqtSignal(int)  # added count

    def __init__(self, db: DatabaseManager, parent: Optional[QObject] = None) -> None:
        super().__init__(parent)
        self.db = db
        self._workers: list[_ScanWorker] = []

    def import_paths(self, inputs: Iterable[str | Path], playlist_id: Optional[int] = None) -> int:
        """Scan files/folders asynchronously and persist tracks into the database."""
        audio_paths = collect_audio_paths(inputs)
        if not audio_paths:
            return 0

        worker = _ScanWorker(audio_paths, target_playlist_id=playlist_id)
        worker.batch_ready.connect(self._on_batch_ready)
        worker.progress_changed.connect(self._on_scan_progress)
        worker.scan_completed.connect(self._on_scan_completed)
        worker.finished.connect(self._cleanup_finished_worker)
        self._workers.append(worker)
        worker.start()
        return len(audio_paths)

    def _on_scan_progress(self, done: int, total: int) -> None:
        self.scan_progress.emit(done, total)

    def _on_scan_completed(self, count: int) -> None:
        self.scan_finished.emit(count)

    def _on_batch_ready(self, batch: list[dict], playlist_id: object) -> None:
        tracks = self.db.upsert_tracks_batch(batch)
        if isinstance(playlist_id, int):
            for tr in tracks:
                self.db.add_track_to_playlist(playlist_id, tr.id)
        self.tracks_added.emit(tracks)
        self.library_updated.emit()

    def _cleanup_finished_worker(self) -> None:
        worker = self.sender()
        if isinstance(worker, _ScanWorker):
            if worker in self._workers:
                self._workers.remove(worker)
            worker.deleteLater()

    # Convenience queries delegating cleanly to DatabaseManager
    def all_tracks(self) -> list[TrackRecord]:
        return self.db.get_all_tracks()

    def recently_played(self) -> list[TrackRecord]:
        return self.db.get_recently_played()

    def favorites(self) -> list[TrackRecord]:
        return self.db.get_favorites()

    def playlists(self) -> list[PlaylistRecord]:
        return self.db.get_playlists()

    def playlist_tracks(self, playlist_id: int) -> list[TrackRecord]:
        return self.db.get_playlist_tracks(playlist_id)

    def toggle_favorite(self, track_id: int) -> bool:
        tr = self.db.get_track(track_id)
        if not tr:
            return False
        new_state = not tr.is_favorite
        self.db.set_favorite(track_id, new_state)
        self.library_updated.emit()
        return new_state

    def record_play(self, track_id: int) -> None:
        self.db.record_play(track_id)
        self.library_updated.emit()

    def create_playlist(self, name: str) -> PlaylistRecord:
        pl = self.db.create_playlist(name)
        self.library_updated.emit()
        return pl

    def rename_playlist(self, playlist_id: int, new_name: str) -> None:
        self.db.rename_playlist(playlist_id, new_name)
        self.library_updated.emit()

    def delete_playlist(self, playlist_id: int) -> None:
        self.db.delete_playlist(playlist_id)
        self.library_updated.emit()

    def add_track_to_playlist(self, playlist_id: int, track_id: int) -> None:
        self.db.add_track_to_playlist(playlist_id, track_id)
        self.library_updated.emit()

    def remove_track_from_playlist(self, playlist_id: int, track_id: int) -> None:
        self.db.remove_track_from_playlist(playlist_id, track_id)
        self.library_updated.emit()

    def remove_track(self, track_id: int) -> None:
        self.db.remove_track(track_id)
        self.library_updated.emit()

    def total_count(self) -> int:
        return self.db.get_track_count()

    def shutdown(self) -> None:
        for w in list(self._workers):
            if w.isRunning():
                w.requestInterruption()
                w.wait(1200)
