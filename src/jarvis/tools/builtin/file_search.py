"""Fast local file search via index or live walk."""

from __future__ import annotations

import json
import os
import time
from pathlib import Path
from typing import Any, Dict, List, Optional

from ..base import Tool, ToolContext
from ..types import ToolExecutionResult
from ...utils.file_roots import resolve_configured_roots, looks_secret
from ...utils.file_index import get_file_index, start_index_rebuild_async
from ...debug import debug_log


class FileSearchTool(Tool):
    @property
    def name(self) -> str:
        return "fileSearch"

    @property
    def description(self) -> str:
        return (
            "Search the filesystem for files by name or pattern (resume, PDF, screenshots). "
            "Uses a local index when available, otherwise walks configured roots. "
            "Good for: find my resume, PDFs from last week, newest download."
        )

    @property
    def inputSchema(self) -> Dict[str, Any]:
        return {
            "type": "object",
            "properties": {
                "query": {"type": "string", "description": "Name or keywords to find"},
                "glob": {"type": "string", "description": "Optional glob like *.pdf"},
                "ext": {"type": "string", "description": "Extension filter e.g. pdf, png"},
                "newer_than_days": {"type": "number", "description": "Only files modified in last N days"},
                "newest": {"type": "boolean", "description": "If true, return newest matching first"},
                "limit": {"type": "integer", "description": "Max results (default 20)"},
                "rebuild_index": {"type": "boolean", "description": "Trigger async index rebuild"},
            },
            "required": ["query"],
        }

    def run(self, args: Optional[Dict[str, Any]], context: ToolContext) -> ToolExecutionResult:
        if not args or not args.get("query"):
            return ToolExecutionResult(success=False, reply_text="fileSearch requires 'query'")
        query = str(args["query"])
        limit = int(args.get("limit") or 20)
        ext = args.get("ext")
        newer = args.get("newer_than_days")
        roots = resolve_configured_roots(getattr(context.cfg, "file_search_roots", None))
        context.user_print(f"🔎 Searching for '{query}'…")

        if args.get("rebuild_index") or getattr(context.cfg, "file_index_enabled", True):
            # Kick rebuild in background on first use if enabled
            db_path = None
            try:
                base = Path(getattr(context.cfg, "db_path", "")).parent
                db_path = str(base / "file_index.db")
            except Exception:
                pass
            if args.get("rebuild_index"):
                start_index_rebuild_async(roots, db_path=db_path)

        results: List[dict] = []
        if getattr(context.cfg, "file_index_enabled", True):
            try:
                idx = get_file_index(
                    str(Path(getattr(context.cfg, "db_path", Path.home() / ".local/share/jarvis/jarvis.db")).parent / "file_index.db")
                )
                results = idx.search(
                    query,
                    ext=str(ext) if ext else None,
                    limit=limit,
                    newer_than_days=float(newer) if newer is not None else None,
                )
            except Exception as e:
                debug_log(f"index search failed: {e}", "files")

        if not results:
            results = _live_search(
                roots,
                query=query,
                glob_pat=args.get("glob"),
                ext=str(ext) if ext else None,
                newer_than_days=float(newer) if newer is not None else None,
                limit=max(limit, 50),
            )

        if args.get("newest") and results:
            results.sort(key=lambda r: r.get("mtime") or 0, reverse=True)

        results = results[:limit]
        if not results:
            return ToolExecutionResult(
                success=True,
                reply_text=f"No files matching '{query}' under configured roots: {[str(r) for r in roots]}",
            )
        return ToolExecutionResult(
            success=True,
            reply_text=json.dumps(results, indent=2, default=str),
        )


def _live_search(
    roots,
    *,
    query: str,
    glob_pat: Optional[str],
    ext: Optional[str],
    newer_than_days: Optional[float],
    limit: int,
) -> List[dict]:
    q = query.lower()
    cutoff = time.time() - newer_than_days * 86400 if newer_than_days is not None else None
    want_ext = None
    if ext:
        want_ext = ext if ext.startswith(".") else f".{ext}"
        want_ext = want_ext.lower()
    found: List[dict] = []
    skip = {".git", "node_modules", ".venv", "venv", "__pycache__", "AppData", "Windows"}
    for root in roots:
        if not root.exists():
            continue
        try:
            if glob_pat:
                iterator = root.rglob(glob_pat)
            else:
                iterator = root.rglob("*")
            for p in iterator:
                if not p.is_file():
                    continue
                try:
                    rel = p.relative_to(root)
                    dir_parts = rel.parts[:-1]
                except ValueError:
                    dir_parts = p.parts
                if any(part in skip for part in dir_parts):
                    continue
                if looks_secret(p):
                    continue
                name = p.name.lower()
                if q not in name and q not in str(p).lower():
                    continue
                if want_ext and p.suffix.lower() != want_ext:
                    continue
                try:
                    st = p.stat()
                except OSError:
                    continue
                if cutoff is not None and st.st_mtime < cutoff:
                    continue
                found.append({
                    "path": str(p),
                    "name": p.name,
                    "ext": p.suffix,
                    "size": st.st_size,
                    "mtime": st.st_mtime,
                })
                if len(found) >= limit:
                    return found
        except OSError:
            continue
    return found
