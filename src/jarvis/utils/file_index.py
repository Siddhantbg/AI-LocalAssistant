"""Simplified file index without external-content FTS quirks."""

from __future__ import annotations

import os
import sqlite3
import threading
import time
from pathlib import Path
from typing import List, Optional, Sequence

from ..debug import debug_log
from .file_roots import looks_secret

_SKIP_DIRS = {
    ".git", "node_modules", ".venv", "venv", "__pycache__", ".mamba_env",
    "AppData", "Application Data", "Windows", "$Recycle.Bin", "System Volume Information",
}


class FileIndex:
    """Simple path+name index over configured roots."""

    def __init__(self, db_path: Path):
        self.db_path = Path(db_path)
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self._lock = threading.Lock()
        self._init_db()

    def _connect(self) -> sqlite3.Connection:
        conn = sqlite3.connect(str(self.db_path), timeout=30)
        conn.row_factory = sqlite3.Row
        return conn

    def _init_db(self) -> None:
        with self._lock:
            conn = self._connect()
            try:
                conn.execute(
                    """
                    CREATE TABLE IF NOT EXISTS files (
                        path TEXT PRIMARY KEY,
                        name TEXT NOT NULL,
                        ext TEXT,
                        size INTEGER,
                        mtime REAL,
                        root TEXT
                    )
                    """
                )
                conn.execute("CREATE INDEX IF NOT EXISTS idx_files_name ON files(name)")
                conn.execute("CREATE INDEX IF NOT EXISTS idx_files_mtime ON files(mtime)")
                conn.commit()
            finally:
                conn.close()

    def rebuild(self, roots: Sequence[Path], max_files: int = 200_000) -> int:
        count = 0
        with self._lock:
            conn = self._connect()
            try:
                conn.execute("DELETE FROM files")
                for root in roots:
                    root = Path(root)
                    if not root.exists():
                        continue
                    for dirpath, dirnames, filenames in os.walk(root, followlinks=False):
                        dirnames[:] = [
                            d for d in dirnames
                            if d not in _SKIP_DIRS and not d.startswith(".")
                        ]
                        for fn in filenames:
                            if count >= max_files:
                                break
                            p = Path(dirpath) / fn
                            if looks_secret(p):
                                continue
                            try:
                                st = p.stat()
                            except OSError:
                                continue
                            try:
                                conn.execute(
                                    "INSERT OR REPLACE INTO files(path, name, ext, size, mtime, root) "
                                    "VALUES (?,?,?,?,?,?)",
                                    (
                                        str(p), p.name, p.suffix.lower(),
                                        st.st_size, st.st_mtime, str(root),
                                    ),
                                )
                                count += 1
                            except sqlite3.Error:
                                continue
                        if count >= max_files:
                            break
                conn.commit()
            finally:
                conn.close()
        debug_log(f"file index rebuilt: {count} files", "files")
        return count

    def search(
        self,
        query: str,
        *,
        ext: Optional[str] = None,
        limit: int = 30,
        newer_than_days: Optional[float] = None,
    ) -> List[dict]:
        q = (query or "").strip()
        if not q:
            return []
        want_ext = None
        if ext:
            want_ext = ext if ext.startswith(".") else f".{ext}"
            want_ext = want_ext.lower()
        cutoff = time.time() - float(newer_than_days) * 86400 if newer_than_days is not None else None

        with self._lock:
            conn = self._connect()
            try:
                rows = conn.execute(
                    """
                    SELECT path, name, ext, size, mtime FROM files
                    WHERE name LIKE ? OR path LIKE ?
                    ORDER BY mtime DESC
                    LIMIT ?
                    """,
                    (f"%{q}%", f"%{q}%", limit * 5),
                ).fetchall()
                results = []
                for row in rows:
                    path, name, rext, size, mtime = (
                        row[0], row[1], row[2], row[3], row[4],
                    )
                    if want_ext and (rext or "").lower() != want_ext:
                        continue
                    if cutoff is not None and (mtime or 0) < cutoff:
                        continue
                    results.append({
                        "path": path,
                        "name": name,
                        "ext": rext,
                        "size": size,
                        "mtime": mtime,
                    })
                    if len(results) >= limit:
                        break
                return results
            finally:
                conn.close()


_index_instance: Optional[FileIndex] = None
_index_lock = threading.Lock()
_index_thread: Optional[threading.Thread] = None


def get_file_index(db_path: Optional[str] = None) -> FileIndex:
    global _index_instance
    with _index_lock:
        if _index_instance is None:
            if not db_path:
                base = Path.home() / ".local" / "share" / "jarvis"
                base.mkdir(parents=True, exist_ok=True)
                db_path = str(base / "file_index.db")
            _index_instance = FileIndex(Path(db_path))
        return _index_instance


def start_index_rebuild_async(roots: Sequence[Path], db_path: Optional[str] = None) -> None:
    global _index_thread

    def _run():
        try:
            idx = get_file_index(db_path)
            idx.rebuild(list(roots))
        except Exception as e:
            debug_log(f"file index rebuild failed: {e}", "files")

    if _index_thread and _index_thread.is_alive():
        return
    _index_thread = threading.Thread(target=_run, name="jarvis-file-index", daemon=True)
    _index_thread.start()
