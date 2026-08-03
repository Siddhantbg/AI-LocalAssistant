"""Local files tool with configurable roots and move/copy/zip/confirm-delete."""

from __future__ import annotations

import json
import os
import shutil
import zipfile
from pathlib import Path
from typing import Any, Dict, Optional

from ..base import Tool, ToolContext
from ..types import ToolExecutionResult
from ...utils.file_roots import resolve_configured_roots, resolve_safe
from ...utils.spoken_confirm import require_spoken_confirm


class LocalFilesTool(Tool):
    """Safe local file operations within configured filesystem roots."""

    @property
    def name(self) -> str:
        return "localFiles"

    @property
    def description(self) -> str:
        return (
            "Safe local file operations within configured roots (home, Downloads, project dirs): "
            "list, read, write, append, delete (confirm required), move, copy, rename, zip."
        )

    @property
    def inputSchema(self) -> Dict[str, Any]:
        return {
            "type": "object",
            "properties": {
                "operation": {
                    "type": "string",
                    "description": "list | read | write | append | delete | move | copy | rename | zip",
                },
                "path": {"type": "string", "description": "Source path"},
                "dest": {"type": "string", "description": "Destination path for move/copy/rename/zip"},
                "content": {"type": "string", "description": "Content for write/append"},
                "glob": {"type": "string", "description": "Glob for list"},
                "recursive": {"type": "boolean"},
                "confirm": {
                    "type": "boolean",
                    "description": "Required true for delete",
                },
            },
            "required": ["operation", "path"],
        }

    def _roots(self, context: ToolContext):
        roots = getattr(context.cfg, "file_search_roots", None)
        return resolve_configured_roots(roots)

    def run(self, args: Optional[Dict[str, Any]], context: ToolContext) -> ToolExecutionResult:
        try:
            roots = self._roots(context)
            if not (args and isinstance(args, dict)):
                return ToolExecutionResult(
                    success=False,
                    reply_text="localFiles requires a JSON object with at least 'operation' and 'path'.",
                )

            operation = str(args.get("operation") or "").strip().lower()
            path_arg = args.get("path")
            if not operation or not path_arg:
                return ToolExecutionResult(success=False, reply_text="localFiles requires 'operation' and 'path'.")

            target = resolve_safe(str(path_arg), roots)

            if operation == "list":
                if not target.exists():
                    return ToolExecutionResult(success=False, reply_text=f"Path not found: {target}")
                if target.is_file():
                    return ToolExecutionResult(success=True, reply_text=f"File: {target}")

                glob_pattern = args.get("glob", "*")
                recursive = bool(args.get("recursive", False))
                try:
                    files = list(target.rglob(glob_pattern) if recursive else target.glob(glob_pattern))
                    if not files:
                        return ToolExecutionResult(
                            success=True,
                            reply_text=f"No files found matching '{glob_pattern}' in {target}",
                        )
                    file_list = []
                    for f in sorted(files)[:50]:
                        relative_path = f.relative_to(target)
                        file_type = "DIR" if f.is_dir() else "FILE"
                        file_list.append(f"  {file_type}: {relative_path}")
                    result = f"Contents of {target}:\n" + "\n".join(file_list)
                    if len(files) > 50:
                        result += f"\n... and {len(files) - 50} more files"
                    return ToolExecutionResult(success=True, reply_text=result)
                except Exception as e:
                    return ToolExecutionResult(success=False, reply_text=f"List failed: {e}")

            if operation == "read":
                if not target.exists() or not target.is_file():
                    return ToolExecutionResult(success=False, reply_text=f"File not found: {target}")
                try:
                    data = target.read_text(encoding="utf-8", errors="replace")
                    max_chars = 10000
                    if len(data) > max_chars:
                        data = data[:max_chars] + f"\n... (truncated, showing first {max_chars} chars)"
                    return ToolExecutionResult(success=True, reply_text=data)
                except Exception as e:
                    return ToolExecutionResult(success=False, reply_text=f"Read failed: {e}")

            if operation == "write":
                content = args.get("content")
                if not isinstance(content, str):
                    return ToolExecutionResult(success=False, reply_text="Write requires string 'content'.")
                try:
                    target.parent.mkdir(parents=True, exist_ok=True)
                    target.write_text(content, encoding="utf-8")
                    return ToolExecutionResult(success=True, reply_text=f"Wrote {len(content)} characters to {target}")
                except Exception as e:
                    return ToolExecutionResult(success=False, reply_text=f"Write failed: {e}")

            if operation == "append":
                content = args.get("content")
                if not isinstance(content, str):
                    return ToolExecutionResult(success=False, reply_text="Append requires string 'content'.")
                try:
                    target.parent.mkdir(parents=True, exist_ok=True)
                    with target.open("a", encoding="utf-8", errors="replace") as f:
                        f.write(content)
                    return ToolExecutionResult(success=True, reply_text=f"Appended {len(content)} characters to {target}")
                except Exception as e:
                    return ToolExecutionResult(success=False, reply_text=f"Append failed: {e}")

            if operation == "delete":
                refuse = require_spoken_confirm(
                    context.cfg,
                    tool_name=self.name,
                    tool_args={**args, "path": str(path_arg)},
                    action=f"delete the file {target}",
                    reason="File deletion is permanent for that file.",
                    risk="destructive",
                    kind="destructive",
                    confirm=bool(args.get("confirm")),
                )
                if refuse:
                    return ToolExecutionResult(
                        success=False,
                        reply_text=json.dumps(refuse, indent=2),
                    )
                try:
                    if target.exists() and target.is_file():
                        target.unlink()
                        return ToolExecutionResult(success=True, reply_text=f"Deleted file: {target}")
                    if target.exists() and target.is_dir():
                        return ToolExecutionResult(
                            success=False,
                            reply_text="Refusing to delete directories via localFiles (file delete only).",
                        )
                    return ToolExecutionResult(success=False, reply_text=f"File not found: {target}")
                except Exception as e:
                    return ToolExecutionResult(success=False, reply_text=f"Delete failed: {e}")

            if operation in ("move", "rename", "copy"):
                dest_arg = args.get("dest")
                if not dest_arg:
                    return ToolExecutionResult(success=False, reply_text=f"{operation} requires 'dest'")
                dest = resolve_safe(str(dest_arg), roots)
                if not target.exists():
                    return ToolExecutionResult(success=False, reply_text=f"Source not found: {target}")
                try:
                    dest.parent.mkdir(parents=True, exist_ok=True)
                    if operation == "copy":
                        if target.is_dir():
                            shutil.copytree(target, dest)
                        else:
                            shutil.copy2(target, dest)
                        return ToolExecutionResult(success=True, reply_text=f"Copied {target} -> {dest}")
                    shutil.move(str(target), str(dest))
                    return ToolExecutionResult(success=True, reply_text=f"Moved {target} -> {dest}")
                except Exception as e:
                    return ToolExecutionResult(success=False, reply_text=f"{operation} failed: {e}")

            if operation == "zip":
                dest_arg = args.get("dest")
                if dest_arg:
                    zip_path = resolve_safe(str(dest_arg), roots)
                else:
                    zip_path = target.with_suffix(target.suffix + ".zip") if target.is_file() else Path(str(target) + ".zip")
                    zip_path = resolve_safe(str(zip_path), roots)
                if not target.exists():
                    return ToolExecutionResult(success=False, reply_text=f"Path not found: {target}")
                try:
                    zip_path.parent.mkdir(parents=True, exist_ok=True)
                    with zipfile.ZipFile(zip_path, "w", zipfile.ZIP_DEFLATED) as zf:
                        if target.is_file():
                            zf.write(target, arcname=target.name)
                        else:
                            for f in target.rglob("*"):
                                if f.is_file():
                                    zf.write(f, arcname=str(f.relative_to(target)))
                    return ToolExecutionResult(success=True, reply_text=f"Created zip: {zip_path}")
                except Exception as e:
                    return ToolExecutionResult(success=False, reply_text=f"Zip failed: {e}")

            return ToolExecutionResult(success=False, reply_text=f"Unknown localFiles operation: {operation}")
        except PermissionError as pe:
            return ToolExecutionResult(success=False, reply_text=f"Permission error: {pe}")
        except Exception as e:
            return ToolExecutionResult(success=False, reply_text=f"localFiles error: {e}")
