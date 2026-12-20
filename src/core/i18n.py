from __future__ import annotations

import ctypes
import json
import locale
import threading
from pathlib import Path
from typing import Any

from .paths import LOCALES_DIR

SUPPORTED_LANGS: tuple[str, ...] = ("zh", "tw", "en", "ja")

LANG_LABELS: dict[str, str] = {
    "zh": "简体中文",
    "tw": "繁體中文",
    "en": "English",
    "ja": "日本語",
}


def normalize_lang_code(lang: str | None, default: str = "zh") -> str:
    raw = str(lang or "").strip().lower().replace("_", "-")
    if raw in SUPPORTED_LANGS:
        return raw
    if raw in ("zh-cn", "zh-sg", "zh-hans", "chs"):
        return "zh"
    if raw in ("zh-tw", "zh-hk", "zh-mo", "zh-hant", "cht"):
        return "tw"
    prefix = raw.split("-", 1)[0]
    if prefix in SUPPORTED_LANGS:
        return prefix
    return default


def detect_system_language() -> str:
    """检测操作系统首选界面语言并映射到 4 种受支持语言之一（简中/繁中/英语/日语）。"""
    try:
        lcid = int(ctypes.windll.kernel32.GetUserDefaultUILanguage())
        primary = lcid & 0x3FF
        sub = (lcid >> 10) & 0x3F
        if primary == 0x04:  # Chinese
            return "tw" if sub in (0x01, 0x03, 0x05) else "zh"
        if primary == 0x11:  # Japanese
            return "ja"
        if primary == 0x09:  # English
            return "en"
    except Exception:
        pass

    try:
        loc = locale.getlocale()[0] or ""
        low = loc.lower()
        if any(k in low for k in ("taiwan", "hongkong", "hong_kong", "macau", "zh_tw", "zh-tw", "zh_hk", "hant")):
            return "tw"
        if any(k in low for k in ("china", "chinese", "zh_cn", "zh-cn", "hans")):
            return "zh"
        if low.startswith("ja") or "japanese" in low:
            return "ja"
    except Exception:
        pass
    return "en"


_ACTIVE_UI_LANG: str | None = None


def set_active_ui_lang(lang: str | None) -> str:
    global _ACTIVE_UI_LANG
    _ACTIVE_UI_LANG = normalize_lang_code(lang, detect_system_language())
    return _ACTIVE_UI_LANG


def get_active_ui_lang() -> str:
    global _ACTIVE_UI_LANG
    if _ACTIVE_UI_LANG is None:
        _ACTIVE_UI_LANG = detect_system_language()
    return _ACTIVE_UI_LANG


def ui_text(zh: str, tw: str, en: str, ja: str, lang: str | None = None) -> str:
    norm = normalize_lang_code(lang, "en") if lang else get_active_ui_lang()
    return {"zh": zh, "tw": tw, "en": en, "ja": ja}.get(norm, en)


class ItemLocaleManager:
    """管理 4 种官方部件/套装/妆容/标签/色盘多语言词典与多语种互搜索引。"""

    def __init__(self, locales_dir: Path | None = None) -> None:
        self.locales_dir = locales_dir or LOCALES_DIR
        self._lock = threading.Lock()
        self._loaded = False
        self._packs: dict[str, dict[str, Any]] = {}
        self._item_search: dict[str, str] = {}
        self._suit_search: dict[str, str] = {}
        self._makeup_search: dict[str, str] = {}

    def reload(self) -> None:
        with self._lock:
            self._loaded = False
            self._ensure_loaded_locked()

    def _ensure_loaded_locked(self) -> None:
        if self._loaded:
            return
        self._packs.clear()
        item_acc: dict[str, list[str]] = {}
        suit_acc: dict[str, list[str]] = {}
        mk_acc: dict[str, list[str]] = {}

        if self.locales_dir.is_dir():
            for lang in SUPPORTED_LANGS:
                fp = self.locales_dir / f"{lang}.json"
                if not fp.is_file():
                    continue
                try:
                    data = json.loads(fp.read_text(encoding="utf-8"))
                    if not isinstance(data, dict):
                        continue
                    self._packs[lang] = data
                    for k, v in (data.get("items") or {}).items():
                        if v:
                            item_acc.setdefault(str(k), []).append(str(v).lower())
                    for k, v in (data.get("outfits") or {}).items():
                        if v:
                            suit_acc.setdefault(str(k), []).append(str(v).lower())
                    for k, v in (data.get("makeups") or {}).items():
                        if v:
                            mk_acc.setdefault(str(k), []).append(str(v).lower())
                except Exception:
                    continue

        self._item_search = {k: "\n".join(vs) for k, vs in item_acc.items()}
        self._suit_search = {k: "\n".join(vs) for k, vs in suit_acc.items()}
        self._makeup_search = {k: "\n".join(vs) for k, vs in mk_acc.items()}
        self._loaded = True

    def _ensure_loaded(self) -> None:
        if not self._loaded:
            with self._lock:
                self._ensure_loaded_locked()

    def _lookup(self, section: str, key: str, lang: str, fallback: str = "") -> str:
        self._ensure_loaded()
        norm = normalize_lang_code(lang, "zh")
        skey = str(key)
        if norm == "zh":
            order = ("zh", "en")
        elif norm == "tw":
            order = ("tw", "zh", "en")
        else:
            order = (norm, "en", "zh")
        for cand_lang in order:
            pack = self._packs.get(cand_lang)
            if pack:
                val = (pack.get(section) or {}).get(skey)
                if val:
                    return str(val)
        return fallback

    def item_name(self, item_id: str | int, lang: str, fallback: str = "") -> str:
        return self._lookup("items", str(item_id), lang, fallback or str(item_id))

    def suit_name(self, suit_id: str | int, lang: str, fallback: str = "") -> str:
        return self._lookup("outfits", str(suit_id), lang, fallback)

    def makeup_name(self, makeup_id: str | int, lang: str, fallback: str = "") -> str:
        return self._lookup("makeups", str(makeup_id), lang, fallback or str(makeup_id))

    def tag_name(self, tag_id: str | int, lang: str, fallback: str = "") -> str:
        return self._lookup("tags", str(tag_id), lang, fallback or f"#{tag_id}")

    def palette_name(self, palette_id: str | int, lang: str, fallback: str = "") -> str:
        return self._lookup("palettes", str(palette_id), lang, fallback or f"#{palette_id}")

    def category_name(self, zh_cat: str, lang: str) -> str:
        if not zh_cat:
            return ""
        self._ensure_loaded()
        norm = normalize_lang_code(lang, "zh")
        if norm == "zh":
            return zh_cat
        val = self._lookup("categories", zh_cat, norm, "")
        if val:
            return val
        if "/" in zh_cat:
            sub = zh_cat.split("/", 1)[-1]
            sub_val = self._lookup("categories", sub, norm, "")
            if sub_val:
                return sub_val
        return zh_cat

    def style_name(self, zh_style: str, lang: str) -> str:
        if not zh_style:
            return ""
        norm = normalize_lang_code(lang, "zh")
        if norm == "zh":
            return zh_style
        return self._lookup("styles", zh_style, norm, zh_style)

    def rarity_label(self, val: Any, lang: str) -> str:
        self._ensure_loaded()
        norm = normalize_lang_code(lang, "zh")
        if val == 8:
            pack = self._packs.get(norm) or self._packs.get("zh") or {}
            q8 = pack.get("quality8")
            if q8:
                return str(q8)
            return "星冕"
        if isinstance(val, int) and 1 <= val <= 5:
            if norm in ("zh", "tw"):
                return f"{val}星"
            return f"★{val}"
        return ""

    def get_ui_meta(self, lang: str) -> dict[str, Any]:
        self._ensure_loaded()
        norm = normalize_lang_code(lang, "zh")
        pack = self._packs.get(norm) or {}
        en_pack = self._packs.get("en") or {}
        zh_pack = self._packs.get("zh") or {}
        zh_tags = zh_pack.get("tags") or {}
        loc_tags = pack.get("tags") or {}
        en_tags = en_pack.get("tags") or {}
        tags_by_zh: dict[str, str] = {}
        for tid, zname in zh_tags.items():
            if zname:
                if norm in ("zh", "tw"):
                    tags_by_zh[str(zname)] = str(loc_tags.get(tid) or zname)
                else:
                    tags_by_zh[str(zname)] = str(loc_tags.get(tid) or en_tags.get(tid) or zname)
        q8 = pack.get("quality8") or (zh_pack.get("quality8") if norm in ("zh", "tw") else (en_pack.get("quality8") or "Miracle"))
        return {
            "categories": dict(pack.get("categories") or {}),
            "styles": dict(pack.get("styles") or {}),
            "quality8": str(q8 or ("星冕" if norm in ("zh", "tw") else "Miracle")),
            "tags_by_zh": tags_by_zh,
        }

    def item_matches_query(self, item_id: str | int, q_low: str) -> bool:
        self._ensure_loaded()
        blob = self._item_search.get(str(item_id), "")
        return bool(blob and q_low in blob)

    def suit_matches_query(self, suit_id: str | int, q_low: str) -> bool:
        self._ensure_loaded()
        blob = self._suit_search.get(str(suit_id), "")
        return bool(blob and q_low in blob)

    def makeup_matches_query(self, makeup_id: str | int, q_low: str) -> bool:
        self._ensure_loaded()
        blob = self._makeup_search.get(str(makeup_id), "")
        return bool(blob and q_low in blob)


_MANAGER: ItemLocaleManager | None = None
_MANAGER_LOCK = threading.Lock()


def get_item_locale_manager() -> ItemLocaleManager:
    global _MANAGER
    if _MANAGER is None:
        with _MANAGER_LOCK:
            if _MANAGER is None:
                _MANAGER = ItemLocaleManager()
    return _MANAGER
