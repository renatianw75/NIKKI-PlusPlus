from __future__ import annotations

import io
import threading
import zipfile
from pathlib import Path

from PIL import Image

from .paths import DATA_DIR, IMAGES_PAK_PATH

_IMAGES_DIR = DATA_DIR / "images"


class _ImagePackStore:
    """线程安全的只读图片资源包管理器（优先读取散图目录，未命中时从 data/images.pak 读取）。"""

    def __init__(self, pak_path: Path = IMAGES_PAK_PATH) -> None:
        self.pak_path = pak_path
        self._lock = threading.Lock()
        self._zf: zipfile.ZipFile | None = None
        self._mtime: float = -1.0
        self._names: set[str] = set()
        self._stems_by_subdir: dict[str, set[str]] = {}

    def _close_locked(self) -> None:
        if self._zf is not None:
            try:
                self._zf.close()
            except Exception:
                pass
            self._zf = None
        self._names.clear()
        self._stems_by_subdir.clear()
        self._mtime = -1.0

    def reload(self) -> None:
        with self._lock:
            self._close_locked()
            self._ensure_open_locked()

    def _ensure_open_locked(self) -> None:
        if not self.pak_path.is_file():
            if self._zf is not None:
                self._close_locked()
            return
        try:
            mt = self.pak_path.stat().st_mtime
        except OSError:
            return
        if self._zf is not None and mt == self._mtime:
            return
        self._close_locked()
        try:
            zf = zipfile.ZipFile(self.pak_path, "r")
            names: set[str] = set()
            stems: dict[str, set[str]] = {}
            for info in zf.infolist():
                if info.is_dir():
                    continue
                norm = info.filename.replace("\\", "/").lstrip("/")
                names.add(norm)
                if "/" in norm:
                    sub, fname = norm.split("/", 1)
                    if "/" not in fname:
                        p = Path(fname)
                        stems.setdefault(sub, set()).add(p.stem)
            self._zf = zf
            self._names = names
            self._stems_by_subdir = stems
            self._mtime = mt
        except Exception:
            self._close_locked()

    @staticmethod
    def _is_safe_name(subdir: str, filename: str) -> bool:
        if not subdir or not filename:
            return False
        if "/" in subdir or "\\" in subdir or ".." in subdir:
            return False
        if "/" in filename or "\\" in filename or ".." in filename:
            return False
        return True

    def has_image(self, subdir: str, filename: str) -> bool:
        if not self._is_safe_name(subdir, filename):
            return False
        if (_IMAGES_DIR / subdir / filename).is_file():
            return True
        arc = f"{subdir}/{filename}"
        with self._lock:
            self._ensure_open_locked()
            return arc in self._names

    def read_image_bytes(self, subdir: str, filename: str) -> bytes | None:
        if not self._is_safe_name(subdir, filename):
            return None
        loose = _IMAGES_DIR / subdir / filename
        if loose.is_file():
            try:
                return loose.read_bytes()
            except OSError:
                pass
        arc = f"{subdir}/{filename}"
        with self._lock:
            self._ensure_open_locked()
            if self._zf is None or arc not in self._names:
                return None
            try:
                return self._zf.read(arc)
            except Exception:
                return None

    def open_pil_image(self, subdir: str, filename: str) -> Image.Image | None:
        raw = self.read_image_bytes(subdir, filename)
        if raw is None:
            return None
        try:
            im = Image.open(io.BytesIO(raw))
            im.load()
            return im
        except Exception:
            return None

    def list_image_stems(self, subdir: str, suffix: str = ".webp") -> set[str]:
        if not subdir or "/" in subdir or "\\" in subdir or ".." in subdir:
            return set()
        out: set[str] = set()
        suf = suffix.lower()
        loose_dir = _IMAGES_DIR / subdir
        if loose_dir.is_dir():
            for p in loose_dir.iterdir():
                if p.is_file() and p.suffix.lower() == suf:
                    out.add(p.stem)
        with self._lock:
            self._ensure_open_locked()
            if self._zf is not None:
                prefix = f"{subdir}/"
                for norm in self._names:
                    if norm.startswith(prefix):
                        fname = norm[len(prefix) :]
                        if "/" not in fname and fname.lower().endswith(suf):
                            out.add(Path(fname).stem)
        return out


_STORE = _ImagePackStore()


def reload_image_pack() -> None:
    _STORE.reload()


def has_image(subdir: str, filename: str) -> bool:
    return _STORE.has_image(subdir, filename)


def read_image_bytes(subdir: str, filename: str) -> bytes | None:
    return _STORE.read_image_bytes(subdir, filename)


def open_pil_image(subdir: str, filename: str) -> Image.Image | None:
    return _STORE.open_pil_image(subdir, filename)


def list_image_stems(subdir: str, suffix: str = ".webp") -> set[str]:
    return _STORE.list_image_stems(subdir, suffix=suffix)
