from __future__ import annotations

import datetime as dt
import json
import os
import secrets
import shutil
from pathlib import Path
from typing import Any

import numpy as np


class CorruptDataError(RuntimeError):
    """Raised when a critical personal data JSON file is corrupt and cannot be recovered from backup."""

    def __init__(self, path: Path, message: str = "") -> None:
        self.path = path
        super().__init__(message or f"Corrupt data file: {path.name}")


def safe_unlink_under(base_dir: Path, raw_name: str) -> bool:
    """Safely delete a file directly under base_dir using only its basename.

    Rejects path separators, '..' traversal, empty names, and symlinks resolving outside base_dir.
    """
    raw = str(raw_name or "").strip()
    if not raw:
        return False
    fname = Path(raw).name
    if not fname or fname in (".", "..") or "/" in fname or "\\" in fname or ":" in fname:
        return False
    try:
        root = base_dir.resolve()
        target = (root / fname).resolve()
        if not target.is_relative_to(root) or target == root:
            return False
        if target.is_file():
            target.unlink(missing_ok=True)
            return True
    except OSError:
        return False
    return False


def safe_child_file(base_dir: Path, raw_name: str) -> Path | None:
    """Return resolved Path strictly inside base_dir for a pure filename, else None."""
    raw = str(raw_name or "").strip()
    if not raw:
        return None
    if "/" in raw or "\\" in raw or ":" in raw or raw in (".", ".."):
        return None
    fname = Path(raw).name
    if fname != raw:
        return None
    try:
        root = base_dir.resolve()
        target = (root / fname).resolve()
        if target.is_relative_to(root) and target != root:
            return target
    except OSError:
        return None
    return None


def backup_corrupt_file(path: Path) -> Path | None:
    """Rename a corrupt file to `<name>.corrupt.<timestamp>` so it is never silently overwritten."""
    if not path.is_file():
        return None
    ts = dt.datetime.now().strftime("%Y%m%d_%H%M%S")
    dest = path.with_name(f"{path.name}.corrupt.{ts}")
    idx = 1
    while dest.exists():
        dest = path.with_name(f"{path.name}.corrupt.{ts}_{idx}")
        idx += 1
    try:
        os.replace(path, dest)
        return dest
    except OSError:
        try:
            shutil.copy2(path, dest)
            return dest
        except OSError:
            return None


def atomic_write_text(
    path: Path,
    text: str,
    make_backup: bool = False,
    validate_json_before_backup: bool = False,
) -> None:
    """Atomically write UTF-8 text via temp file + fsync + os.replace, with optional .bak copy.

    When validate_json_before_backup is True, a corrupt primary file will never overwrite .bak.
    """
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(f"{path.name}.tmp.{os.getpid()}.{secrets.token_hex(4)}")
    try:
        with open(tmp, "w", encoding="utf-8", newline="") as f:
            f.write(text)
            f.flush()
            try:
                os.fsync(f.fileno())
            except OSError:
                pass
        if make_backup and path.is_file():
            allow_bak = True
            if validate_json_before_backup:
                try:
                    json.loads(path.read_text(encoding="utf-8"))
                except Exception:
                    allow_bak = False
            if allow_bak:
                bak = path.with_name(f"{path.name}.bak")
                try:
                    shutil.copy2(path, bak)
                except OSError:
                    pass
        os.replace(tmp, path)
    except Exception:
        try:
            if tmp.exists():
                tmp.unlink(missing_ok=True)
        except OSError:
            pass
        raise


def atomic_write_json(path: Path, obj: Any, make_backup: bool = False, trailing_newline: bool = False) -> None:
    text = json.dumps(obj, ensure_ascii=False, indent=2)
    if trailing_newline:
        text += "\n"
    atomic_write_text(path, text, make_backup=make_backup, validate_json_before_backup=make_backup)


def atomic_savez_compressed(path: Path, **arrays: Any) -> None:
    """Atomically write a compressed numpy .npz archive via temp file + os.replace."""
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(f"{path.name}.tmp.{os.getpid()}.npz")
    try:
        with open(tmp, "wb") as f:
            np.savez_compressed(f, **arrays)
            f.flush()
            try:
                os.fsync(f.fileno())
            except OSError:
                pass
        os.replace(tmp, path)
    except Exception:
        try:
            if tmp.exists():
                tmp.unlink(missing_ok=True)
        except OSError:
            pass
        raise


def load_json_with_backup(path: Path) -> tuple[Any | None, str]:
    """Load JSON with .bak recovery.

    Returns (data, status) where status is one of:
    - "missing": file does not exist
    - "ok": primary file loaded cleanly
    - "recovered_bak": primary was corrupt/unreadable, recovered from .bak
    - "corrupt": primary exists and both primary and .bak failed to parse
    """
    if not path.is_file():
        bak = path.with_name(f"{path.name}.bak")
        if bak.is_file():
            try:
                return json.loads(bak.read_text(encoding="utf-8")), "recovered_bak"
            except Exception:
                return None, "corrupt"
        return None, "missing"
    try:
        return json.loads(path.read_text(encoding="utf-8")), "ok"
    except Exception:
        bak = path.with_name(f"{path.name}.bak")
        if bak.is_file():
            try:
                return json.loads(bak.read_text(encoding="utf-8")), "recovered_bak"
            except Exception:
                pass
        return None, "corrupt"
