"""Allowed file roots for localFiles / fileSearch safety."""

from __future__ import annotations

import os
from pathlib import Path
from typing import Iterable, List, Optional, Sequence


def default_roots() -> List[Path]:
    home = Path.home().resolve()
    roots = [home]
    for name in ("Downloads", "Documents", "Desktop", "Pictures"):
        p = home / name
        if p.exists():
            roots.append(p.resolve())
    # Common project drives on Windows
    for drive in ("D:\\", "D:\\Projects", "D:\\Jarvis"):
        p = Path(drive)
        if p.exists():
            roots.append(p.resolve())
    # De-dupe preserving order
    seen = set()
    out = []
    for r in roots:
        key = str(r).lower()
        if key not in seen:
            seen.add(key)
            out.append(r)
    return out


def resolve_configured_roots(cfg_roots: Optional[Sequence[str]]) -> List[Path]:
    if not cfg_roots:
        return default_roots()
    out: List[Path] = []
    for r in cfg_roots:
        try:
            p = Path(os.path.expanduser(str(r))).resolve()
            if p.exists():
                out.append(p)
        except OSError:
            continue
    return out or default_roots()


def expand_user_path(p: str) -> Path:
    if p == "~":
        return Path.home()
    if p.startswith("~/") or p.startswith("~\\"):
        return Path.home() / p[2:]
    return Path(os.path.expanduser(p))


def is_under_roots(path: Path, roots: Sequence[Path]) -> bool:
    try:
        resolved = path.resolve()
    except OSError:
        return False
    for root in roots:
        try:
            r = root.resolve()
            if resolved == r or str(resolved).lower().startswith(str(r).lower() + os.sep):
                return True
            # Windows: also allow prefix without sep edge cases
            if os.name == "nt":
                rs = str(r).rstrip("\\/").lower()
                ps = str(resolved).lower()
                if ps == rs or ps.startswith(rs + "\\"):
                    return True
        except OSError:
            continue
    return False


def resolve_safe(path_str: str, roots: Sequence[Path]) -> Path:
    target = expand_user_path(path_str).resolve()
    if not is_under_roots(target, roots):
        raise PermissionError(f"Path not allowed (outside configured roots): {target}")
    return target


SECRET_NAME_FRAGMENTS = (
    ".env", "id_rsa", "id_ed25519", ".pem", "credentials", "secret",
    "password", "token.json", "service-account",
)


def looks_secret(path: Path) -> bool:
    name = path.name.lower()
    return any(frag in name for frag in SECRET_NAME_FRAGMENTS)
