#!/usr/bin/env python3
"""
NIKKI++
手账工坊风半透明 WebView2 主界面 + 可自定义半透明内置底面 + 原生 Win32 置顶悬浮球（内核零改动）
"""

from __future__ import annotations

import base64
import ctypes
import hmac
import json
import mimetypes
import os
import secrets
import shutil
import subprocess
import sys
import tempfile
import threading
import time
def _set_process_dpi_awareness() -> bool:
    if sys.platform != "win32":
        return True
    try:
        hr = int(ctypes.windll.shcore.SetProcessDpiAwareness(2))
        return hr == 0 or hr & 0xFFFFFFFF == 0x80070005
    except Exception:
        try:
            return bool(ctypes.windll.user32.SetProcessDPIAware())
        except Exception:
            return False


_set_process_dpi_awareness()

import tkinter as tk
from http.cookies import SimpleCookie
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any
from urllib.parse import parse_qs, quote, unquote, urlparse

def _unblock_motw_streams() -> None:
    """清除浏览器下载解压后附带的 Zone.Identifier 标记，防止 .NET Framework 拦截 Python.Runtime.dll。"""
    if sys.platform != "win32" or not getattr(sys, "frozen", False):
        return
    try:
        app_root = Path(sys.executable).resolve().parent
        internal_dir = app_root / "_internal"
        scan_dirs = [internal_dir]
        exts = {".dll"}
        delete_file_w = ctypes.windll.kernel32.DeleteFileW
        for d in scan_dirs:
            if not d.is_dir():
                continue
            for p in d.rglob("*"):
                if p.is_file() and p.suffix.lower() in exts:
                    try:
                        delete_file_w(f"{p}:Zone.Identifier")
                    except Exception:
                        pass
    except Exception:
        pass


_unblock_motw_streams()

import numpy as np
from PIL import Image, ImageChops, ImageDraw, ImageEnhance, ImageTk
Image.MAX_IMAGE_PIXELS = 40_000_000
import webview

from core.accounts import (
    VALID_REGIONS,
    create_account as _acc_create,
    delete_account as _acc_delete,
    get_account_paths,
    get_active_account_region,
    has_active_account,
    list_accounts_with_stats as _acc_list_with_stats,
    reload_accounts,
    rename_account as _acc_rename,
    switch_account as _acc_switch,
)
from core.i18n import (
    LANG_LABELS,
    SUPPORTED_LANGS,
    detect_system_language,
    get_active_ui_lang,
    get_item_locale_manager,
    get_ui_bundle_strings,
    normalize_lang_code,
    t_ui,
    set_active_ui_lang,
    ui_text as _core_ui_text,
)
from core.io_utils import safe_child_file, safe_unlink_under
import csv
from core.gallery import (
    CAT_FILTER_OPTIONS,
    RARITY_FILTER_OPTIONS,
    TAG_NAMES,
    TIER_RULES,
    _mute_hex,
    format_rarity,
    format_tags,
    is_tier_unlocked,
    load_tag_names,
)
from core.image_pack import (
    has_image,
    list_image_stems,
    read_image_bytes,
    reload_image_pack,
)
from core.makeup_matcher import MAKEUP_CATS, StreamingMakeupMatcher, rematch_unmatched_makeups, run_makeup_match
from core.matcher import (
    StreamingMatcher,
    detect_single_region_from_image,
    rematch_unmatched,
    run_match,
)
from core.fingerprints import (
    decode_crop_file,
    encode_card_fingerprint,
    is_same_card_fingerprint,
    prune_fingerprints_for_item,
    upsert_fingerprints,
)
from core.overrides import (
    clear_all_overrides,
    load_manual_overrides,
    release_override_on_accept,
    remove_override_entry,
    sync_makeup_override_from_manual_edit,
    sync_overrides_from_manual_edit,
)
from core.outfit_code import _WarehouseStore, extract_share_code
from core.updater import (
    APP_VERSION,
    apply_update,
    select_update_packages,
    check_for_updates,
    cleanup_old_update_files,
    export_personal_data,
    get_local_version_info,
    import_personal_data,
)
from core.paths import (
    APP_ICON_ICO,
    APP_ICON_PNG,
    APP_SETTINGS_JSON,
    ASSETS_DIR,
    CAPTURES_DIR,
    CAPTURES_MAKEUP_DIR,
    CLOTHES_JSON,
    CUSTOM_APP_ICON_ICO,
    CUSTOM_APP_ICON_PNG,
    DEFAULT_APP_ICON_ICO,
    DEFAULT_APP_ICON_PNG,
    IMAGES_CLOTHES_DIR,
    IMAGES_DETAILS_DIR,
    IMAGES_MAKEUP_DETAILS_DIR,
    IMAGES_MAKEUPS_DIR,
    IMAGES_OUTFITS_DIR,
    MAKEUP_CATALOG_JSON,
    MAKEUP_META_JSON,
    MAKEUP_SETS_JSON,
    META_JSON,
    MY_MAKEUPS_JSON,
    MY_WARDROBE_JSON,
    ROOT_DIR,
    SERVICE_CHANGELOG_TXT,
    SERVICE_CHANGELOG_HISTORY_TXT,
    SERVICE_CONTACTS_DIR,
    SERVICE_DIR,
    SERVICE_NOTICE_TXT,
    SERVICE_PRIVACY_TXT,
    SERVICE_TUTORIAL_DIR,
    SUITS_JSON,
    UNMATCHED_DIR,
    UNMATCHED_JSON,
    UNMATCHED_MAKEUPS_DIR,
    UNMATCHED_MAKEUPS_JSON,
)
from core.recorder import (
    OVERLAY_THEMES,
    CaptureConfirmDialog,
    CaptureController,
    FloatingBallWindow,
    RegionSelectorOverlay,
    apply_noactivate_topmost,
    show_toast,
    translate_category_display,
)
from core.cloud_api import (
    fetch_cloud_fallback_image,
    request_alternative,
    request_outfit,
)
from core.win_style import _hex_to_colorref, apply_app_icon

UI_DIR = ROOT_DIR / "ui"
APPEARANCE_CONFIG_PATH = ROOT_DIR / "appearance_config.json"

SOURCE_GROUP_MAP: dict[str, str] = {
    "限定卡池": "抽阁/卡池",
    "常驻卡池": "抽阁/卡池",
    "惊喜滚滚机好运之礼": "抽阁/卡池",
    "美鸭梨商城精品": "商城/商店",
    "服装商店": "商城/商店",
    "星光小铺": "商城/商店",
    "奇珍纪行": "商城/商店",
    "活动": "活动/限时",
    "散落各处的宝箱": "探索/收集",
    "唱诗蓝龙的赠礼": "探索/收集",
    "无限之心的感悟": "探索/收集",
    "奇迹之冠": "探索/收集",
    "奇迹套装": "探索/收集",
    "任务": "任务/剧情",
    "世界逸事": "任务/剧情",
    "家园": "任务/剧情",
}

SOURCE_GROUP_OPTIONS: list[str] = [
    "抽阁/卡池",
    "商城/商店",
    "活动/限时",
    "探索/收集",
    "任务/剧情",
    "暂未收录",
]


SOURCE_NAME_I18N: dict[str, tuple[str, str, str]] = {
    "限定卡池": ("限定卡池", "Limited Banner", "限定共鳴"),
    "常驻卡池": ("常駐卡池", "Permanent Banner", "常設共鳴"),
    "惊喜滚滚机好运之礼": ("驚喜滾滾機好運之禮", "Surprise-O-Matic", "サプライズマシーン"),
    "美鸭梨商城精品": ("美鴨梨商城精品", "Pear-Pal Store", "ピアパルショップ"),
    "服装商店": ("服裝商店", "Clothing Shop", "衣装ショップ"),
    "星光小铺": ("星光小鋪", "Starlight Shop", "スターライトショップ"),
    "奇珍纪行": ("奇珍紀行", "Mira Journey", "奇跡の旅"),
    "活动": ("活動", "Event", "イベント"),
    "散落各处的宝箱": ("散落各處的寶箱", "World Chests", "フィールド宝箱"),
    "唱诗蓝龙的赠礼": ("唱詩藍龍的贈禮", "Kilo's Gift", "キロの贈り物"),
    "无限之心的感悟": ("無限之心的感悟", "Heart of Infinity", "インフィニティハート"),
    "奇迹之冠": ("奇蹟之冠", "Mira Crown", "ミラクラウン"),
    "奇迹套装": ("奇蹟套裝", "Miracle Outfit", "ミラクルセット"),
    "任务": ("任務", "Quest", "クエスト"),
    "世界逸事": ("世界逸事", "World Quest", "ワールドクエスト"),
    "家园": ("家園", "Home", "ホーム"),
}


def _localize_sources(sources: list[str], lang: str | None = None) -> list[str]:
    cur = normalize_lang_code(lang, get_active_ui_lang()) if lang else get_active_ui_lang()
    clean = [str(s).strip() for s in (sources or []) if str(s).strip()]
    if cur == "zh":
        return clean
    out: list[str] = []
    for s in clean:
        tup = SOURCE_NAME_I18N.get(s)
        if tup:
            idx = 0 if cur == "tw" else (1 if cur == "en" else 2)
            out.append(tup[idx])
        else:
            out.append(s)
    return out


def _classify_source_groups(sources: list[str]) -> list[str]:
    clean = [str(s).strip() for s in (sources or []) if str(s).strip()]
    if not clean:
        return ["暂未收录"]
    groups: list[str] = []
    for s in clean:
        g = SOURCE_GROUP_MAP.get(s, "其他来源")
        if g not in groups:
            groups.append(g)
    return groups

DEFAULT_MATCH_WEIGHTS: dict[str, int] = {
    "tag": 55,
    "coord": 30,
    "official_tags": 10,
    "rarity": 5,
}

DEFAULT_MAKEUP_MATCH_WEIGHTS: dict[str, int] = {
    "color": 46,
    "shape": 28,
    "texture": 20,
    "meta": 6,
}

DEFAULT_APP_SETTINGS: dict[str, Any] = {
    "substitute_count": 10,
    "display_image_mode": "onbody",
    "icon_size": "small",
    "font_size": "small",
    "match_weights": dict(DEFAULT_MATCH_WEIGHTS),
    "makeup_substitute_count": 3,
    "makeup_display_image_mode": "onbody",
    "makeup_match_weights": dict(DEFAULT_MAKEUP_MATCH_WEIGHTS),
    "auto_update_enabled": True,
    "record_mode": "full",
    "skip_incremental_sort_tip": False,
    "ack_privacy_notice_forever": False,
    "ack_tutorial_forever": False,
    "startup_notice_ack_version": "",
    "ui_language": "",
    "item_language": "follow",
    "cloud_uid": "",
    "cloud_wardrobe_consent_accepted": False,
    "cloud_wardrobe_upload_enabled": True,
}

DEFAULT_APPEARANCE: dict[str, Any] = {
    "preset": "atelier",
    "surface_mode": "light",
    "custom_image": "",
    "custom_icon": "",
    "bg_opacity": 48,
    "bg_blur": 2,
    "card_alpha": 84,
    "fit_mode": "cover",
    "pet_scale": 100,
    "anim_intensity": 100,
    "anim_fps": 20,
}


class _WardrobeStore:
    """只读衣柜数据缓存，直接复用 core/paths.py 与 core/gallery.py 规则，不改动内核。"""

    def __init__(self) -> None:
        self.all_clothes: list[dict[str, Any]] = []
        self.all_by_id: dict[str, dict[str, Any]] = {}
        self.suits_list: list[dict[str, Any]] = []
        self.completed_suit_ids: set[str] = set()
        self.my_clothes: list[dict[str, Any]] = []
        self.my_by_id: dict[str, dict[str, Any]] = {}
        self.unmatched_items: list[dict[str, Any]] = []
        self.unmatched_by_id: dict[str, dict[str, Any]] = {}
        self._static_loaded = False
        self._last_my_path: Path | None = None
        self._last_un_path: Path | None = None
        self._my_mtime = -1.0
        self._unmatched_mtime = -1.0
        self._lock = threading.Lock()

    def reload(self, force: bool = False) -> None:
        ap = get_account_paths()
        my_path = ap.my_wardrobe_json
        un_path = ap.unmatched_json
        with self._lock:
            static_reloaded = False
            if force or not self._static_loaded:
                if CLOTHES_JSON.exists():
                    try:
                        self.all_clothes = json.loads(CLOTHES_JSON.read_text(encoding="utf-8"))
                        self.all_by_id = {str(c["id"]): c for c in self.all_clothes}
                    except Exception:
                        self.all_clothes = []
                        self.all_by_id = {}
                if SUITS_JSON.exists():
                    try:
                        self.suits_list = json.loads(SUITS_JSON.read_text(encoding="utf-8"))
                    except Exception:
                        self.suits_list = []
                self._static_loaded = True
                static_reloaded = True

            my_path_changed = self._last_my_path != my_path
            self._last_my_path = my_path
            if my_path.exists():
                mt = my_path.stat().st_mtime
                if force or my_path_changed or mt != self._my_mtime:
                    try:
                        data = json.loads(my_path.read_text(encoding="utf-8"))
                        self.my_clothes = data.get("wardrobe", data.get("clothes", []))
                        self.my_by_id = {str(c["id"]): c for c in self.my_clothes}
                    except Exception:
                        self.my_clothes = []
                        self.my_by_id = {}
                    self._my_mtime = mt
                    self._recompute_completed_suits()
                elif static_reloaded:
                    self._recompute_completed_suits()
            elif self.my_clothes or my_path_changed:
                self.my_clothes = []
                self.my_by_id = {}
                self.completed_suit_ids = set()
                self._my_mtime = -1.0

            un_path_changed = self._last_un_path != un_path
            self._last_un_path = un_path
            if un_path.exists():
                umt = un_path.stat().st_mtime
                if force or un_path_changed or umt != self._unmatched_mtime:
                    try:
                        udata = json.loads(un_path.read_text(encoding="utf-8"))
                        self.unmatched_items = udata.get("items", []) if isinstance(udata, dict) else udata
                        self.unmatched_by_id = {str(u["id"]): u for u in self.unmatched_items}
                    except Exception:
                        self.unmatched_items = []
                        self.unmatched_by_id = {}
                    self._unmatched_mtime = umt
            elif self.unmatched_items or un_path_changed:
                self.unmatched_items = []
                self.unmatched_by_id = {}
                self._unmatched_mtime = -1.0

    def _recompute_completed_suits(self) -> None:
        owned_ids = set(self.my_by_id.keys())
        done: set[str] = set()
        for s in self.suits_list:
            sid = str(s.get("id", ""))
            parts = [str(p) for p in s.get("piece_ids", s.get("cloth_ids", []))]
            if sid and parts and all(pid in owned_ids for pid in parts):
                done.add(sid)
        self.completed_suit_ids = done

    @staticmethod
    def _count_item_variants(item: dict[str, Any], full: dict[str, Any], is_my: bool) -> int:
        if is_my:
            oids = item.get("owned_icon_ids")
            if isinstance(oids, list) and len(oids) > 0:
                return len(oids)
            return 1 + (1 if item.get("glowed_up") else 0) + int(item.get("evolution_stage", 0) or 0)
        return 1 + (1 if full.get("glow_up") else 0) + len(full.get("evolutions") or [])

    def query(
        self,
        source: str,
        cat: str,
        rarity: str,
        tag: str,
        search: str,
        page: int,
        page_size: int,
        force: bool = False,
        rarities: list[str] | None = None,
        tags: list[str] | None = None,
        tag_mode: str = "any",
        user_meta: dict[str, Any] | None = None,
        source_groups: list[str] | None = None,
        item_lang: str = "zh",
    ) -> dict[str, Any]:
        self.reload(force=force)
        loc = get_item_locale_manager()
        lang = normalize_lang_code(item_lang, "zh")
        kw = (search or "").strip().lower()
        custom_names = ((user_meta or {}).get("custom_names") or {}).get("cloth") or {}
        fav_set = set(((user_meta or {}).get("favorites") or {}).get("cloth") or [])
        my_var_total = sum(self._count_item_variants(x, self.all_by_id.get(str(x["id"]), x), True) for x in self.my_clothes)
        all_var_total = sum(self._count_item_variants(x, x, False) for x in self.all_clothes)
        unowned_clothes = [x for x in self.all_clothes if str(x["id"]) not in self.my_by_id]
        counts = {
            "my": my_var_total,
            "my_base": len(self.my_clothes),
            "all": all_var_total,
            "all_base": len(self.all_clothes),
            "unmatched": len(self.unmatched_items),
            "unowned": len(unowned_clothes),
            "suits": len(self.suits_list),
        }

        if source == "unmatched":
            filtered = []
            for rec in self.unmatched_items:
                cname = rec.get("detected_category", "")
                if cat != "全部":
                    if cat == "饰品(全部)":
                        if not cname.startswith("饰品"):
                            continue
                    elif cname != cat:
                        continue
                if kw:
                    hit = (
                        kw in rec.get("best_guess_name", "").lower()
                        or kw in cname.lower()
                        or kw in rec.get("source_folder", "").lower()
                    )
                    if not hit:
                        continue
                filtered.append(rec)

            total = len(filtered)
            total_pages = max(1, (total + page_size - 1) // page_size) if total else 0
            page = max(0, min(page, max(0, total_pages - 1)))
            chunk = filtered[page * page_size : (page + 1) * page_size]
            items = [
                {
                    "id": str(u["id"]),
                    "detected_category": u.get("detected_category", ""),
                    "detected_category_label": loc.category_name(u.get("detected_category", ""), lang) if u.get("detected_category") else "",
                    "reason": str(u.get("reason") or "low_score"),
                    "best_score": float(u.get("best_score", 0.0) or 0.0),
                    "thumb_url": f"/images/unmatched/{u['file']}",
                }
                for u in chunk
            ]
            return {
                "source": source,
                "counts": counts,
                "total": total,
                "total_variants": total,
                "page": page,
                "total_pages": total_pages,
                "items": items,
            }

        if source == "unowned":
            src = unowned_clothes
        elif source == "my":
            src = self.my_clothes
        else:
            src = self.all_clothes
        rar_map = {"星冕": 8, "奇迹(8)": 8, "5星": 5, "4星": 4, "3星": 3, "2星": 2}
        target_rars: set[int] = set()
        if isinstance(rarities, list) and rarities:
            for r in rarities:
                rv = rar_map.get(str(r).strip())
                if rv is not None:
                    target_rars.add(rv)
        else:
            rv = rar_map.get(rarity)
            if rv is not None:
                target_rars.add(rv)

        target_tags: list[str] = []
        if isinstance(tags, list) and tags:
            target_tags = [str(t).strip() for t in tags if str(t).strip() and str(t).strip() != "全部标签"]
        else:
            t_single = (tag or "全部标签").strip()
            if t_single and t_single != "全部标签":
                target_tags = [t_single]
        match_all_tags = str(tag_mode or "any").lower() == "all"
        target_sgroups = {str(g).strip() for g in (source_groups or []) if str(g).strip()}

        filtered = []
        filtered_variants = 0
        is_my = source == "my"
        for item in src:
            cid = str(item["id"])
            full = self.all_by_id.get(cid, item)
            cname = item.get("category_name", "")
            if cat != "全部":
                if cat == "饰品(全部)":
                    if not cname.startswith("饰品"):
                        continue
                elif cname != cat:
                    continue
            if target_rars:
                item_rar = item.get("rarity") or full.get("rarity") or full.get("version")
                if item_rar not in target_rars:
                    continue
            if target_tags:
                item_tags = set(format_tags(full.get("tag_ids") or item.get("tag_ids")))
                if match_all_tags:
                    if not all(t in item_tags for t in target_tags):
                        continue
                else:
                    if not any(t in item_tags for t in target_tags):
                        continue
            source_names_zh = [str(x).strip() for x in (full.get("sources_zh") or []) if str(x).strip()]
            item_sources = _localize_sources(source_names_zh)
            item_sgroups = _classify_source_groups(source_names_zh)
            if target_sgroups and not any(g in target_sgroups for g in item_sgroups):
                continue
            cname_custom = str(custom_names.get(cid) or "")
            matched_var_name = ""
            if kw:
                name_hit = (
                    kw in item.get("name", "").lower()
                    or (cname_custom and kw in cname_custom.lower())
                    or loc.item_matches_query(cid, kw)
                )
                suit_obj_q = full.get("suit") or item.get("suit")
                suit_hit = bool(
                    isinstance(suit_obj_q, dict)
                    and (
                        kw in str(suit_obj_q.get("name", "")).lower()
                        or (suit_obj_q.get("id") and loc.suit_matches_query(suit_obj_q["id"], kw))
                    )
                )
                if not (name_hit or suit_hit):
                    matched_var_name = loc.find_matching_variant_name(full, kw, lang)
                    if not matched_var_name:
                        continue
            filtered.append((item, matched_var_name))
            filtered_variants += self._count_item_variants(item, full, is_my)

        total = len(filtered)
        total_pages = max(1, (total + page_size - 1) // page_size) if total else 0
        page = max(0, min(page, max(0, total_pages - 1)))
        chunk = filtered[page * page_size : (page + 1) * page_size]

        out_items = []
        for item, matched_var_name in chunk:
            cid = str(item["id"])
            full = self.all_by_id.get(cid, item)
            my_rec = self.my_by_id.get(cid)
            owned = bool(my_rec) or bool(item.get("owned"))
            glowed = bool(my_rec.get("glowed_up")) if my_rec else bool(item.get("glowed_up"))
            evo = int(my_rec.get("evolution_stage", 0) or 0) if my_rec else int(item.get("evolution_stage", 0) or 0)
            rarity_val = item.get("rarity") or full.get("rarity") or full.get("version")
            cname = item.get("category_name", "")
            cshort = loc.category_name(cname, lang) if lang != "zh" else (cname.split("/")[-1] if "/" in cname else cname)
            source_names_zh = [str(x).strip() for x in (full.get("sources_zh") or []) if str(x).strip()]
            item_sources = _localize_sources(source_names_zh)
            cname_custom = str(custom_names.get(cid) or "")
            suit_obj = full.get("suit") or item.get("suit")
            loc_name = loc.item_name(cid, lang, item.get("name", ""))
            loc_suit = (
                loc.suit_name(suit_obj.get("id", ""), lang, suit_obj.get("name", ""))
                if isinstance(suit_obj, dict)
                else ""
            )
            out_items.append(
                {
                    "id": cid,
                    "name": loc_name,
                    "custom_name": cname_custom,
                    "display_name": cname_custom or loc_name,
                    "matched_variant_name": matched_var_name,
                    "favorited": cid in fav_set,
                    "suit_name": loc_suit,
                    "rarity_str": loc.rarity_label(rarity_val, lang) or "未知",
                    "category_short": cshort,
                    "owned": owned,
                    "glowed_up": glowed,
                    "evolution_stage": evo,
                    "sources": item_sources,
                    "source_groups": _classify_source_groups(source_names_zh),
                    "thumb_url": f"/images/clothes/{cid}.webp",
                }
            )

        return {
            "source": source,
            "counts": counts,
            "total": total,
            "total_variants": filtered_variants,
            "page": page,
            "total_pages": total_pages,
            "items": out_items,
        }

    def get_cloth_detail(self, cloth_id: str, item_lang: str = "zh") -> dict[str, Any] | None:
        self.reload(force=False)
        cid = str(cloth_id)
        full = self.all_by_id.get(cid)
        my_rec = self.my_by_id.get(cid)
        item = my_rec or full
        if not item:
            return None
        info = full or item
        loc = get_item_locale_manager()
        lang = normalize_lang_code(item_lang, "zh")

        is_owned = bool(my_rec) or bool(item.get("owned"))
        is_glowed = bool(my_rec.get("glowed_up")) if my_rec else bool(item.get("glowed_up"))
        evo_stage = int(my_rec.get("evolution_stage", 0) or 0) if my_rec else int(item.get("evolution_stage", 0) or 0)

        suit_obj = info.get("suit")
        suit_completed = bool(suit_obj and str(suit_obj.get("id", "")) in self.completed_suit_ids)
        loc_suit = (
            loc.suit_name(suit_obj.get("id", ""), lang, suit_obj.get("name", ""))
            if isinstance(suit_obj, dict)
            else ""
        )
        suit_display = loc_suit if loc_suit else ""

        rarity_val = info.get("rarity") or info.get("version")
        badges = []
        if is_owned:
            badges.append("已拥有")
        else:
            badges.append("未拥有")
        if is_glowed:
            badges.append("已焕新")
        if evo_stage > 0:
            badges.append(f"{evo_stage}进")
        if info.get("dyeable"):
            badges.append("可染色")
        if my_rec and my_rec.get("max_score"):
            badges.append(f"匹配度 {my_rec['max_score']:.2f}")

        # 形态列表（精确复刻 core/gallery.py 规则）
        owned_ids: set[str] = set(str(x) for x in (my_rec or item).get("owned_icon_ids", []))
        known_vids: set[str] = {str(info["id"])}
        if info.get("glow_up") and info["glow_up"].get("id"):
            known_vids.add(str(info["glow_up"]["id"]))
        for ev in info.get("evolutions", []):
            if ev.get("id"):
                known_vids.add(str(ev["id"]))
        has_exact_ids = bool(owned_ids & known_vids)

        variants = [
            {
                "tag": "原色",
                "id": str(info["id"]),
                "name": loc.item_name(str(info["id"]), lang, info.get("name", "")),
                "owned": (str(info["id"]) in owned_ids) if has_exact_ids else is_owned,
                "img_url": f"/images/clothes/{info['id']}.webp",
            }
        ]
        if info.get("glow_up"):
            gu = info["glow_up"]
            gid = str(gu.get("id", ""))
            variants.append(
                {
                    "tag": "焕新",
                    "id": gid,
                    "name": loc.item_name(gid, lang, gu.get("name", "")),
                    "owned": (gid in owned_ids) if has_exact_ids else is_glowed,
                    "img_url": f"/images/clothes/{gid}.webp",
                }
            )
        for ev in info.get("evolutions", []):
            ev_id = str(ev.get("id", ""))
            ev_st = int(ev.get("stage", 0) or 0)
            variants.append(
                {
                    "tag": f"进化{ev_st}",
                    "id": ev_id,
                    "name": loc.item_name(ev_id, lang, ev.get("name", "")),
                    "owned": (ev_id in owned_ids) if has_exact_ids else (evo_stage >= ev_st and ev_st > 0),
                    "img_url": f"/images/clothes/{ev_id}.webp",
                }
            )

        # 染色色盘（精确复刻 core/gallery.py 解锁与上锁规则）
        unlocked_palettes = []
        locked_palettes = []
        dye_pals = info.get("dye_palettes") or {}
        shown_pids: set[int] = set()
        for tier_key, pals in dye_pals.items():
            if not pals:
                continue
            ok = is_tier_unlocked(tier_key, is_owned, suit_completed, is_glowed, evo_stage)
            ok_txt, lock_txt = TIER_RULES.get(tier_key, (tier_key, "未解锁"))
            for pal in pals:
                pid = pal.get("id")
                if pid in shown_pids:
                    continue
                shown_pids.add(pid)
                colors = []
                for col in pal.get("colors", []):
                    hlist = col.get("hex", [])
                    raw_hex = f"#{hlist[0]}" if hlist else "#CCCCCC"
                    colors.append(raw_hex if ok else _mute_hex(raw_hex))
                entry = {
                    "id": int(pid) if str(pid).isdigit() else pid,
                    "name": loc.palette_name(pid, lang, pal.get("name", "")),
                    "tier_label": ok_txt if ok else lock_txt,
                    "colors": colors,
                }
                if ok:
                    unlocked_palettes.append(entry)
                else:
                    locked_palettes.append(entry)

        raw_cname = info.get("category_name", "")
        raw_tids = info.get("tag_ids") or []
        raw_tags = format_tags(raw_tids)
        loc_tags = [
            loc.tag_name(tid, lang, raw_tags[idx] if idx < len(raw_tags) else "")
            for idx, tid in enumerate(raw_tids)
        ] or raw_tags
        return {
            "id": cid,
            "name": loc.item_name(cid, lang, info.get("name", "")),
            "category_name": raw_cname,
            "category_label": loc.category_name(raw_cname, lang),
            "rarity_str": loc.rarity_label(rarity_val, lang) or "未知",
            "suit_display": suit_display,
            "suit_completed": suit_completed,
            "owned": is_owned,
            "glowed_up": is_glowed,
            "evolution_stage": evo_stage,
            "badges": badges,
            "tags": loc_tags,
            "img_url": f"/images/clothes/{cid}.webp",
            "variants": variants,
            "unlocked_palettes": unlocked_palettes,
            "locked_palettes": locked_palettes,
            "sources": _localize_sources(info.get("sources_zh") or [], lang),
            "is_accessory": bool(str(raw_cname).startswith("饰品/")),
        }

    def _resolve_icon_form(self, form_id: str) -> tuple[str, bool, int, str]:
        fid = str(form_id or "").strip()
        if not fid:
            return "", False, 0, ""
        if fid in self.all_by_id:
            c = self.all_by_id[fid]
            return fid, False, 0, str(c.get("category_name") or "")
        for c in self.all_clothes:
            cid_c = str(c.get("id") or "")
            cat_c = str(c.get("category_name") or "")
            gu = c.get("glow_up")
            if isinstance(gu, dict) and str(gu.get("id") or "") == fid:
                return cid_c, True, 0, cat_c
            for ev in c.get("evolutions") or []:
                if str(ev.get("id") or "") == fid:
                    return cid_c, False, int(ev.get("stage", 0) or 0), cat_c
        return "", False, 0, ""

    def get_unmatched_detail(self, uid: str, item_lang: str = "zh") -> dict[str, Any] | None:
        self.reload(force=False)
        u = self.unmatched_by_id.get(str(uid))
        if not u:
            return None
        loc = get_item_locale_manager()
        lang = normalize_lang_code(item_lang, "zh")
        det_cat = str(u.get("detected_category") or "")
        gid = str(u.get("best_guess_id") or "")
        bg_base_id, bg_is_glow, bg_evo_stage, bg_cat_resolved = self._resolve_icon_form(gid)
        bg_cat = str(u.get("best_guess_category") or bg_cat_resolved or "")
        bg_name = loc.item_name(gid, lang, str(u.get("best_guess_name") or gid)) if gid else ""

        # 多候选组装（兼容老记录无 candidates 字段）
        raw_cands = u.get("candidates")
        cands_out: list[dict[str, Any]] = []
        if isinstance(raw_cands, list) and raw_cands:
            for c in raw_cands[:5]:
                if not isinstance(c, dict) or not c.get("id"):
                    continue
                fid = str(c["id"])
                fbid, fglow, fevo, fcat_res = self._resolve_icon_form(fid)
                fbid = str(c.get("base_id") or fbid or fid)
                fcat = str(c.get("category") or fcat_res or "")
                v_tag = "焕新" if fglow else (f"进化{fevo}" if fevo > 0 else "原色")
                img_u = f"/images/clothes/{fid}.webp"
                cands_out.append(
                    {
                        "id": fid,
                        "base_id": fbid,
                        "name": loc.item_name(fid, lang, fid),
                        "variant_tag": v_tag,
                        "is_glow_up": fglow,
                        "evolution_stage": fevo,
                        "category": fcat,
                        "category_label": loc.category_name(fcat, lang) if fcat else "",
                        "is_cross_category": bool(det_cat and fcat and fcat != det_cat),
                        "score": round(float(c.get("score") or 0.0), 4),
                        "img_url": img_u,
                        "thumb_url": img_u,
                    }
                )
        elif gid:
            bg_vtag = "焕新" if bg_is_glow else (f"进化{bg_evo_stage}" if bg_evo_stage > 0 else "原色")
            bg_img = f"/images/clothes/{gid}.webp"
            cands_out.append(
                {
                    "id": gid,
                    "base_id": bg_base_id or gid,
                    "name": bg_name,
                    "variant_tag": bg_vtag,
                    "is_glow_up": bg_is_glow,
                    "evolution_stage": bg_evo_stage,
                    "category": bg_cat,
                    "category_label": loc.category_name(bg_cat, lang) if bg_cat else "",
                    "is_cross_category": bool(det_cat and bg_cat and bg_cat != det_cat),
                    "score": round(float(u.get("best_score", 0.0) or 0.0), 4),
                    "img_url": bg_img,
                    "thumb_url": bg_img,
                }
            )

        return {
            "id": str(u["id"]),
            "detected_category": det_cat,
            "detected_category_label": loc.category_name(det_cat, lang) if det_cat else "",
            "source_folder": u.get("source_folder", ""),
            "source_page": u.get("source_page", ""),
            "reason": str(u.get("reason") or "low_score"),
            "candidates": cands_out,
            "best_guess_id": gid,
            "best_guess_base_id": bg_base_id,
            "best_guess_category": bg_cat,
            "best_guess_is_glow_up": bg_is_glow,
            "best_guess_evo_stage": bg_evo_stage,
            "best_guess_name": bg_name,
            "best_score": float(u.get("best_score", 0.0) or 0.0),
            "crop_url": f"/images/unmatched/{u['file']}",
            "guess_url": f"/images/clothes/{gid}.webp" if gid else "",
        }


class _MakeupStore:
    """独立妆容室只读数据缓存（严格与服装数据分离）。"""

    def __init__(self) -> None:
        self.all_makeups: list[dict[str, Any]] = []
        self.all_by_id: dict[str, dict[str, Any]] = {}
        self.sets_by_id: dict[str, dict[str, Any]] = {}
        self.my_makeups: list[dict[str, Any]] = []
        self.my_by_id: dict[str, dict[str, Any]] = {}
        self.unmatched_items: list[dict[str, Any]] = []
        self.unmatched_by_id: dict[str, dict[str, Any]] = {}
        self._static_loaded = False
        self._last_my_path: Path | None = None
        self._last_un_path: Path | None = None
        self._my_mtime = -1.0
        self._un_mtime = -1.0
        self._lock = threading.Lock()

    def reload(self, force: bool = False) -> None:
        ap = get_account_paths()
        my_path = ap.my_makeups_json
        un_path = ap.unmatched_makeups_json
        with self._lock:
            if not self._static_loaded or force:
                if MAKEUP_CATALOG_JSON.exists():
                    try:
                        self.all_makeups = json.loads(MAKEUP_CATALOG_JSON.read_text(encoding="utf-8"))
                        self.all_by_id = {str(m["id"]): m for m in self.all_makeups}
                    except Exception:
                        self.all_makeups = []
                        self.all_by_id = {}
                if MAKEUP_SETS_JSON.exists():
                    try:
                        slist = json.loads(MAKEUP_SETS_JSON.read_text(encoding="utf-8"))
                        self.sets_by_id = {str(s["id"]): s for s in slist}
                    except Exception:
                        self.sets_by_id = {}
                self._static_loaded = True

            my_path_changed = self._last_my_path != my_path
            self._last_my_path = my_path
            if my_path.exists():
                mt = my_path.stat().st_mtime
                if force or my_path_changed or mt != self._my_mtime:
                    try:
                        d = json.loads(my_path.read_text(encoding="utf-8"))
                        self.my_makeups = d.get("makeups", [])
                        self.my_by_id = {str(m["id"]): m for m in self.my_makeups}
                    except Exception:
                        self.my_makeups = []
                        self.my_by_id = {}
                    self._my_mtime = mt
            elif self.my_makeups or my_path_changed:
                self.my_makeups = []
                self.my_by_id = {}
                self._my_mtime = -1.0

            un_path_changed = self._last_un_path != un_path
            self._last_un_path = un_path
            if un_path.exists():
                umt = un_path.stat().st_mtime
                if force or un_path_changed or umt != self._un_mtime:
                    try:
                        ud = json.loads(un_path.read_text(encoding="utf-8"))
                        self.unmatched_items = ud.get("items", []) if isinstance(ud, dict) else ud
                        self.unmatched_by_id = {str(u["id"]): u for u in self.unmatched_items}
                    except Exception:
                        self.unmatched_items = []
                        self.unmatched_by_id = {}
                    self._un_mtime = umt
            elif self.unmatched_items or un_path_changed:
                self.unmatched_items = []
                self.unmatched_by_id = {}
                self._un_mtime = -1.0

    def query(
        self,
        source: str,
        cat: str,
        rarity: str,
        style: str,
        search: str,
        page: int,
        page_size: int,
        force: bool = False,
        rarities: list[str] | None = None,
        styles: list[str] | None = None,
        user_meta: dict[str, Any] | None = None,
        source_groups: list[str] | None = None,
        item_lang: str = "zh",
    ) -> dict[str, Any]:
        self.reload(force=force)
        loc = get_item_locale_manager()
        lang = normalize_lang_code(item_lang, "zh")
        kw = (search or "").strip().lower()
        custom_names = ((user_meta or {}).get("custom_names") or {}).get("makeup") or {}
        fav_set = set(((user_meta or {}).get("favorites") or {}).get("makeup") or [])
        unowned_makeups = [x for x in self.all_makeups if str(x["id"]) not in self.my_by_id]
        counts = {
            "my": len(self.my_makeups),
            "all": len(self.all_makeups),
            "unmatched": len(self.unmatched_items),
            "unowned": len(unowned_makeups),
        }

        if source == "unmatched":
            filtered = []
            for rec in self.unmatched_items:
                cname = rec.get("detected_category", "")
                if cat != "全部" and cname != cat:
                    continue
                if kw and kw not in rec.get("best_guess_name", "").lower() and kw not in cname.lower():
                    continue
                filtered.append(rec)
            total = len(filtered)
            total_pages = max(1, (total + page_size - 1) // page_size) if total else 0
            page = max(0, min(page, max(0, total_pages - 1)))
            chunk = filtered[page * page_size : (page + 1) * page_size]
            return {
                "source": source,
                "counts": counts,
                "total": total,
                "page": page,
                "total_pages": total_pages,
                "items": [
                    {
                        "id": str(u["id"]),
                        "detected_category": u.get("detected_category", ""),
                        "detected_category_label": loc.category_name(u.get("detected_category", ""), lang) if u.get("detected_category") else "",
                        "reason": str(u.get("reason") or "low_score"),
                        "best_score": float(u.get("best_score", 0.0) or 0.0),
                        "thumb_url": f"/images/unmatched_makeups/{u['file']}",
                    }
                    for u in chunk
                ],
            }

        if source == "unowned":
            src = unowned_makeups
        elif source == "my":
            src = self.my_makeups
        else:
            src = self.all_makeups
        rar_map = {"星冕": 8, "5星": 5, "4星": 4, "3星": 3, "2星": 2}
        target_rars: set[int] = set()
        if isinstance(rarities, list) and rarities:
            for r in rarities:
                rv = rar_map.get(str(r).strip())
                if rv is not None:
                    target_rars.add(rv)
        else:
            rv = rar_map.get(rarity)
            if rv is not None:
                target_rars.add(rv)

        target_styles: set[str] = set()
        if isinstance(styles, list) and styles:
            for s in styles:
                ss = str(s).strip()
                if ss and ss != "全部风格":
                    target_styles.add(ss)
        else:
            ts = (style or "全部风格").strip()
            if ts and ts != "全部风格":
                target_styles.add(ts)
        target_sgroups = {str(g).strip() for g in (source_groups or []) if str(g).strip()}

        filtered = []
        for item in src:
            mid = str(item["id"])
            full = self.all_by_id.get(mid, item)
            if cat != "全部" and full.get("category_name") != cat:
                continue
            if target_rars and full.get("rarity") not in target_rars:
                continue
            if target_styles and full.get("style_zh") not in target_styles:
                continue
            source_names_zh = [str(x).strip() for x in (full.get("sources_zh") or []) if str(x).strip()]
            item_sources = _localize_sources(source_names_zh)
            item_sgroups = _classify_source_groups(source_names_zh)
            if target_sgroups and not any(g in target_sgroups for g in item_sgroups):
                continue
            mname_custom = str(custom_names.get(mid) or "")
            if kw:
                mk_hit = (
                    kw in full.get("name", "").lower()
                    or kw in full.get("set_name", "").lower()
                    or (mname_custom and kw in mname_custom.lower())
                    or loc.makeup_matches_query(mid, kw)
                    or (full.get("set_id") and loc.makeup_matches_query(full["set_id"], kw))
                )
                if not mk_hit:
                    continue
            filtered.append(full)

        total = len(filtered)
        total_pages = max(1, (total + page_size - 1) // page_size) if total else 0
        page = max(0, min(page, max(0, total_pages - 1)))
        chunk = filtered[page * page_size : (page + 1) * page_size]
        items_out = []
        for m in chunk:
            mid_s = str(m["id"])
            loc_mname = loc.makeup_name(mid_s, lang, m.get("name", ""))
            loc_sname = loc.makeup_name(m.get("set_id", ""), lang, m.get("set_name", "")) if m.get("set_id") else m.get("set_name", "")
            cname_m = m.get("category_name", "")
            items_out.append(
                {
                    "id": mid_s,
                    "name": loc_mname,
                    "custom_name": str(custom_names.get(mid_s) or ""),
                    "display_name": str(custom_names.get(mid_s) or "") or loc_mname,
                    "favorited": mid_s in fav_set,
                    "set_name": loc_sname,
                    "category_name": cname_m,
                    "category_label": loc.category_name(cname_m, lang),
                    "rarity_str": loc.rarity_label(m.get("rarity"), lang) or "未知",
                    "style_zh": m.get("style_zh", ""),
                    "style_label": loc.style_name(m.get("style_zh", ""), lang),
                    "is_evolved": bool(m.get("is_evolved")),
                    "owned": mid_s in self.my_by_id,
                    "sources": _localize_sources(m.get("sources_zh") or [], lang),
                    "source_groups": _classify_source_groups([str(s).strip() for s in (m.get("sources_zh") or []) if str(s).strip()]),
                    "thumb_url": f"/images/makeups/{m['id']}.webp",
                }
            )
        return {
            "source": source,
            "counts": counts,
            "total": total,
            "page": page,
            "total_pages": total_pages,
            "items": items_out,
        }

    def get_detail(self, mid: str, item_lang: str = "zh") -> dict[str, Any] | None:
        self.reload(force=False)
        m = self.all_by_id.get(str(mid)) or self.my_by_id.get(str(mid))
        if not m:
            return None
        loc = get_item_locale_manager()
        lang = normalize_lang_code(item_lang, "zh")
        owned = str(mid) in self.my_by_id
        my_rec = self.my_by_id.get(str(mid))
        set_obj = self.sets_by_id.get(str(m.get("set_id", "")))
        set_pieces = []
        if set_obj:
            for pid in set_obj.get("piece_ids", []):
                pm = self.all_by_id.get(str(pid))
                if pm:
                    pm_cat = pm.get("category_name", "")
                    set_pieces.append(
                        {
                            "id": str(pm["id"]),
                            "name": loc.makeup_name(str(pm["id"]), lang, pm.get("name", "")),
                            "category_name": pm_cat,
                            "category_label": loc.category_name(pm_cat, lang),
                            "owned": str(pm["id"]) in self.my_by_id,
                            "img_url": f"/images/makeups/{pm['id']}.webp",
                        }
                    )
        badges = ["已拥有" if owned else "未拥有"]
        if m.get("is_evolved"):
            badges.append("进化满进妆")
        if m.get("style_zh"):
            badges.append(loc.style_name(m["style_zh"], lang))
        if m.get("version"):
            badges.append(f"v{m['version']}")
        if my_rec and my_rec.get("max_score"):
            badges.append(f"匹配度 {my_rec['max_score']:.2f}")

        raw_cat = m.get("category_name", "")
        loc_set = loc.makeup_name(m.get("set_id", ""), lang, m.get("set_name", "")) if m.get("set_id") else m.get("set_name", "")
        return {
            "id": str(m["id"]),
            "name": loc.makeup_name(str(m["id"]), lang, m.get("name", "")),
            "category_name": raw_cat,
            "category_label": loc.category_name(raw_cat, lang),
            "rarity_str": loc.rarity_label(m.get("rarity"), lang) or "未知",
            "set_name": loc_set or "",
            "owned": owned,
            "is_evolved": bool(m.get("is_evolved")),
            "badges": badges,
            "img_url": f"/images/makeups/{m['id']}.webp",
            "set_pieces": set_pieces,
            "sources": _localize_sources(m.get("sources_zh") or [], lang),
        }

    def get_unmatched_detail(self, uid: str, item_lang: str = "zh") -> dict[str, Any] | None:
        self.reload(force=False)
        u = self.unmatched_by_id.get(str(uid))
        if not u:
            return None
        loc = get_item_locale_manager()
        lang = normalize_lang_code(item_lang, "zh")
        det_cat = str(u.get("detected_category") or "")
        gid = str(u.get("best_guess_id") or "")
        bg_name = loc.makeup_name(gid, lang, str(u.get("best_guess_name") or gid)) if gid else ""
        bg_cat = str(u.get("best_guess_category") or "")

        raw_cands = u.get("candidates")
        cands_out: list[dict[str, Any]] = []
        if isinstance(raw_cands, list) and raw_cands:
            for c in raw_cands[:5]:
                if not isinstance(c, dict) or not c.get("id"):
                    continue
                mid_c = str(c["id"])
                inf_c = self.all_by_id.get(mid_c) or {}
                mcat = str(c.get("category") or inf_c.get("category_name") or "")
                m_img = f"/images/makeups/{mid_c}.webp"
                cands_out.append(
                    {
                        "id": mid_c,
                        "base_id": mid_c,
                        "name": loc.makeup_name(mid_c, lang, str(inf_c.get("name") or mid_c)),
                        "category": mcat,
                        "category_label": loc.category_name(mcat, lang) if mcat else "",
                        "is_cross_category": bool(det_cat and mcat and mcat != det_cat),
                        "score": round(float(c.get("score") or 0.0), 4),
                        "img_url": m_img,
                        "thumb_url": m_img,
                    }
                )
        elif gid:
            g_img = f"/images/makeups/{gid}.webp"
            cands_out.append(
                {
                    "id": gid,
                    "base_id": gid,
                    "name": bg_name,
                    "category": bg_cat,
                    "category_label": loc.category_name(bg_cat, lang) if bg_cat else "",
                    "is_cross_category": bool(det_cat and bg_cat and bg_cat != det_cat),
                    "score": round(float(u.get("best_score", 0.0) or 0.0), 4),
                    "img_url": g_img,
                    "thumb_url": g_img,
                }
            )
        return {
            "id": str(u["id"]),
            "detected_category": det_cat,
            "detected_category_label": loc.category_name(det_cat, lang) if det_cat else "",
            "source_folder": u.get("source_folder", ""),
            "source_page": u.get("source_page", ""),
            "reason": str(u.get("reason") or "low_score"),
            "candidates": cands_out,
            "best_guess_id": gid,
            "best_guess_category": bg_cat,
            "best_guess_name": bg_name,
            "best_score": float(u.get("best_score", 0.0) or 0.0),
            "crop_url": f"/images/unmatched_makeups/{u['file']}",
            "guess_url": f"/images/makeups/{gid}.webp" if gid else "",
        }


class _AssetHTTPServer:
    """本地只读静态资源服务，负责托管 ui/、assets/、游戏服装图标、上身实拍图与用户自定义底面/图标。"""

    def __init__(
        self,
        get_custom_backdrop: callable,
        get_active_icon_png: callable,
        ensure_detail_image: callable,
        ensure_makeup_detail_image: callable,
    ) -> None:
        self._get_custom_backdrop = get_custom_backdrop
        self._get_active_icon_png = get_active_icon_png
        self._ensure_detail_image = ensure_detail_image
        self._ensure_makeup_detail_image = ensure_makeup_detail_image
        self.token = secrets.token_urlsafe(24)
        outer = self

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, format: str, *args: Any) -> None:
                return

            @staticmethod
            def _safe_under(base_dir: Path, rel: str) -> Path | None:
                clean_rel = str(rel or "").lstrip("/\\")
                if not clean_rel:
                    return None
                try:
                    root_resolved = base_dir.resolve()
                    cand = (root_resolved / clean_rel).resolve()
                    return cand if cand.is_relative_to(root_resolved) else None
                except Exception:
                    return None

            def _check_request_auth(self, parsed: Any) -> bool:
                expected_host = f"127.0.0.1:{outer.port}"
                host_hdr = (self.headers.get("Host") or "").strip().lower()
                if host_hdr != expected_host.lower():
                    return False
                origin_hdr = (self.headers.get("Origin") or "").strip()
                if origin_hdr and origin_hdr != f"http://{expected_host}":
                    return False
                provided = ""
                q_tokens = parse_qs(parsed.query).get("token")
                if q_tokens:
                    provided = str(q_tokens[0] or "")
                if not provided:
                    raw_cookie = self.headers.get("Cookie") or ""
                    if raw_cookie:
                        try:
                            c = SimpleCookie()
                            c.load(raw_cookie)
                            if "nikki_token" in c:
                                provided = str(c["nikki_token"].value or "")
                        except Exception:
                            provided = ""
                return bool(provided and hmac.compare_digest(provided, outer.token))

            def do_GET(self) -> None:
                parsed = urlparse(self.path)
                req_path = unquote(parsed.path)
                if not self._check_request_auth(parsed):
                    self.send_error(403)
                    return

                target: Path | None = None
                raw_bytes: bytes | None = None
                raw_ctype: str | None = None
                no_cache = False
                set_token_cookie = False
                if req_path in ("/", "/index.html"):
                    target = UI_DIR / "index.html"
                    set_token_cookie = True
                elif req_path == "/custom-backdrop":
                    cp = outer._get_custom_backdrop()
                    target = Path(cp) if cp else None
                    no_cache = True
                elif req_path == "/active-app-icon":
                    ip = outer._get_active_icon_png()
                    target = Path(ip) if ip else None
                    no_cache = True
                elif req_path.startswith("/assets/"):
                    target = self._safe_under(ASSETS_DIR, req_path[len("/assets/") :])
                elif req_path.startswith("/service/"):
                    target = self._safe_under(SERVICE_DIR, req_path[len("/service/") :])
                    no_cache = True
                elif req_path.startswith("/images/clothes/"):
                    fname = req_path[len("/images/clothes/") :].lstrip("/\\")
                    if "/" not in fname and "\\" not in fname and ".." not in fname and fname:
                        cand = self._safe_under(IMAGES_CLOTHES_DIR, fname)
                        if cand is not None and cand.is_file():
                            target = cand
                        else:
                            raw_bytes = read_image_bytes("clothes", fname)
                            raw_ctype = "image/webp" if fname.lower().endswith(".webp") else None
                elif req_path.startswith("/images/details/"):
                    fname = req_path[len("/images/details/") :].lstrip("/\\")
                    if "/" not in fname and "\\" not in fname and ".." not in fname and fname:
                        cand = self._safe_under(IMAGES_DETAILS_DIR, fname)
                        if cand is not None and cand.is_file():
                            target = cand
                        else:
                            raw_bytes = read_image_bytes("details", fname)
                            raw_ctype = "image/webp" if fname.lower().endswith(".webp") else None
                            if raw_bytes is None and fname.endswith(".webp"):
                                fetched = outer._ensure_detail_image(fname[:-5])
                                if fetched and fetched.is_file():
                                    target = fetched
                elif req_path.startswith("/images/makeup_details/"):
                    fname = req_path[len("/images/makeup_details/") :].lstrip("/\\")
                    if "/" not in fname and "\\" not in fname and ".." not in fname and fname:
                        cand = self._safe_under(IMAGES_MAKEUP_DETAILS_DIR, fname)
                        if cand is not None and cand.is_file():
                            target = cand
                        else:
                            raw_bytes = read_image_bytes("makeup_details", fname)
                            raw_ctype = "image/webp" if fname.lower().endswith(".webp") else None
                            if raw_bytes is None and fname.endswith(".webp"):
                                fetched = outer._ensure_makeup_detail_image(fname[:-5])
                                if fetched and fetched.is_file():
                                    target = fetched
                elif req_path.startswith("/images/makeups/"):
                    fname = req_path[len("/images/makeups/") :].lstrip("/\\")
                    if "/" not in fname and "\\" not in fname and ".." not in fname and fname:
                        cand = self._safe_under(IMAGES_MAKEUPS_DIR, fname)
                        if cand is not None and cand.is_file():
                            target = cand
                        else:
                            raw_bytes = read_image_bytes("makeups", fname)
                            raw_ctype = "image/webp" if fname.lower().endswith(".webp") else None
                elif req_path.startswith("/images/outfits/"):
                    fname = req_path[len("/images/outfits/") :].lstrip("/\\")
                    if "/" not in fname and "\\" not in fname and ".." not in fname and fname:
                        cand = self._safe_under(IMAGES_OUTFITS_DIR, fname)
                        if cand is not None and cand.is_file():
                            target = cand
                        else:
                            raw_bytes = read_image_bytes("outfits", fname)
                            raw_ctype = "image/webp" if fname.lower().endswith(".webp") else None
                elif req_path.startswith("/images/unmatched/"):
                    target = self._safe_under(get_account_paths().unmatched_dir, req_path[len("/images/unmatched/") :])
                elif req_path.startswith("/images/unmatched_makeups/"):
                    target = self._safe_under(get_account_paths().unmatched_makeups_dir, req_path[len("/images/unmatched_makeups/") :])
                elif req_path.startswith("/cloud-img/"):
                    rel_cloud = req_path[len("/cloud-img"):]
                    fetched = fetch_cloud_fallback_image(rel_cloud)
                    if fetched is not None:
                        raw_bytes, raw_ctype = fetched
                else:
                    target = self._safe_under(UI_DIR, req_path)

                if raw_bytes is not None:
                    self.send_response(200)
                    self.send_header("Content-Type", raw_ctype or "application/octet-stream")
                    self.send_header("Content-Length", str(len(raw_bytes)))
                    self.send_header("Cache-Control", "no-cache" if no_cache else "max-age=3600")
                    self.end_headers()
                    self.wfile.write(raw_bytes)
                    return

                if not target or not target.exists() or not target.is_file():
                    self.send_error(404)
                    return

                ctype, _ = mimetypes.guess_type(str(target))
                if target.suffix.lower() == ".webp":
                    ctype = "image/webp"
                data = target.read_bytes()
                self.send_response(200)
                self.send_header("Content-Type", ctype or "application/octet-stream")
                self.send_header("Content-Length", str(len(data)))
                self.send_header("Cache-Control", "no-cache" if no_cache else "max-age=3600")
                if set_token_cookie:
                    self.send_header(
                        "Set-Cookie",
                        f"nikki_token={outer.token}; HttpOnly; SameSite=Strict; Path=/",
                    )
                self.end_headers()
                self.wfile.write(data)

        self.server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.port = self.server.server_address[1]
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        self.thread.start()

    @property
    def base_url(self) -> str:
        return f"http://127.0.0.1:{self.port}"

    def stop(self) -> None:
        try:
            self.server.shutdown()
            self.server.server_close()
        except Exception:
            pass


def _clean_colorkey_rgba(img: Image.Image) -> Image.Image:
    """
    将半透明边缘像素预合成到柔和粉紫光晕色上并二值化 Alpha（仅 0 或 255），
    彻底根除 Tkinter -transparentcolor 窗口下的黑边/黑框伪影！
    """
    arr = np.asarray(img.convert("RGBA"), dtype=np.float32).copy()
    a = arr[:, :, 3:4] / 255.0
    halo_rgb = np.array([232.0, 186.0, 214.0], dtype=np.float32).reshape(1, 1, 3)
    comp = arr[:, :, :3] * a + halo_rgb * (1.0 - a)
    keep = arr[:, :, 3] >= 112.0
    out = np.zeros_like(arr, dtype=np.uint8)
    out[keep, :3] = np.clip(comp[keep], 0, 255).astype(np.uint8)
    out[keep, 3] = 255
    return Image.fromarray(out, mode="RGBA")


class _WhimstarPetAnimator:
    """
    《无限暖暖》奇想星小桌宠引擎：
    - 彻底消除黑框（严格二值化边缘 + 屏蔽原圆形文字重绘 + 强保持 LWA_COLORKEY）；
    - 支持在「外观」栏实时调节：整体大小 (70%~160%)、动效完整度 (0%~200%)、帧率 (10/20/30/60fps)；
    - 150%~200% 满格桌宠档解锁：偶发 360° 轻快转圈、双连 Q 弹跳、6 颗环绕星芒微光。
    """

    def __init__(self, ball: FloatingBallWindow, sprite_path: Path) -> None:
        self.ball = ball
        self.canvas = ball.canvas
        self.root = ball.master
        self._sprite_path = sprite_path
        self._base_raw = Image.open(sprite_path).convert("RGBA")

        self.pet_scale = 1.0
        self.anim_intensity = 1.0  # 0.0 ~ 2.0
        self.anim_fps = 20

        self.w = 112
        self.h = 112
        self.cx = 56.0
        self.cy = 56.0

        # 彻底移除原圆形图元与黑字，避免录制态重绘文字造成杂影
        for item_id in (ball.ring, ball.ball, ball.label_top, ball.label_sub):
            try:
                self.canvas.delete(item_id)
            except Exception:
                pass
        ball.ring = self.canvas.create_rectangle(-20, -20, -19, -19, outline="")
        ball.ball = self.canvas.create_rectangle(-20, -20, -19, -19, outline="")
        ball.label_top = self.canvas.create_text(-50, -50, text="", fill="")
        ball.label_sub = self.canvas.create_text(-50, -50, text="", fill="")

        # 预烘焙静态帧（已取消动效，仅保留待机/录制两帧静态图以消除游戏帧率损耗）
        self._static_frame: ImageTk.PhotoImage | None = None
        self._static_rec_frame: ImageTk.PhotoImage | None = None

        self._img_id = self.canvas.create_image(self.cx, self.cy, anchor="center")

        self._recording = False
        self._alive = True

        self._rebuild_scaled_geometry(1.0)

        # 接管录制态切换（仅切换静态图，不启动任何定时重绘循环）
        def _pet_set_rec(recording: bool) -> None:
            self._recording = bool(recording)
            try:
                frame = self._static_rec_frame if self._recording else self._static_frame
                if frame is not None:
                    self.canvas.itemconfigure(self._img_id, image=frame)
                apply_noactivate_topmost(self.ball.win, colorkey_rgb=(1, 2, 3))
            except Exception:
                pass

        ball.set_recording_state = _pet_set_rec  # type: ignore[method-assign]

    def _rebuild_scaled_geometry(self, scale: float) -> None:
        sc = max(0.70, min(1.60, float(scale)))
        self.pet_scale = sc
        self.w = max(78, int(round(112 * sc)))
        self.h = self.w
        self.cx = self.w / 2.0
        self.cy = self.h / 2.0
        self.ball.BALL_SIZE = self.w

        x = self.ball.win.winfo_x()
        y = self.ball.win.winfo_y()
        if x <= 0 and y <= 0:
            x, y = 48, 180
        self.ball.win.geometry(f"{self.w}x{self.h}+{x}+{y}")
        self.canvas.configure(width=self.w, height=self.h)
        apply_noactivate_topmost(self.ball.win, colorkey_rgb=(1, 2, 3))

        sprite_px = max(64, int(round(96 * sc)))
        base = self._base_raw.resize((sprite_px, sprite_px), Image.Resampling.LANCZOS)
        rec_base = ImageEnhance.Color(ImageEnhance.Brightness(base).enhance(1.12)).enhance(1.20)

        self._static_frame = ImageTk.PhotoImage(_clean_colorkey_rgba(base))
        self._static_rec_frame = ImageTk.PhotoImage(_clean_colorkey_rgba(rec_base))

        frame = self._static_rec_frame if self._recording else self._static_frame
        self.canvas.itemconfigure(self._img_id, image=frame)
        self.canvas.coords(self._img_id, self.cx, self.cy)

    def apply_settings(self, pet_scale_pct: int, anim_intensity_pct: int = 0, anim_fps: int = 0) -> None:
        new_scale = max(0.70, min(1.60, float(pet_scale_pct) / 100.0))
        if abs(new_scale - self.pet_scale) > 0.015:
            self._rebuild_scaled_geometry(new_scale)
        self.anim_intensity = 0.0
        self.anim_fps = 0


class _OverlayHost:
    """独立 Tk 线程宿主：承载原生 Win32 置顶悬浮星、框选遮罩、确认窗与 120% 同步主题进度条。"""

    def __init__(
        self,
        on_start_record,
        on_show_main,
        init_theme: str,
        init_cfg: dict[str, Any],
        initial_record_mode: str = "full",
        get_skip_inc_tip=None,
        on_record_mode_change=None,
        initial_language: str = "zh",
    ) -> None:
        self._on_start_record = on_start_record
        self._on_show_main = on_show_main
        self._init_theme = init_theme
        self._init_cfg = dict(init_cfg)
        self._initial_record_mode = initial_record_mode
        self._get_skip_inc_tip = get_skip_inc_tip
        self._on_record_mode_change = on_record_mode_change
        self._initial_language = initial_language
        self.root: tk.Tk | None = None
        self.ball: FloatingBallWindow | None = None
        self.animator: _WhimstarPetAnimator | None = None
        self._ready = threading.Event()
        self._thread = threading.Thread(target=self._run, daemon=True)
        self._thread.start()
        self._ready.wait(timeout=5.0)

    def _run(self) -> None:
        root = tk.Tk()
        apply_app_icon(root)
        root.withdraw()
        self.root = root
        self.ball = FloatingBallWindow(
            master=root,
            on_start_record=self._on_start_record,
            on_show_main=self._on_show_main,
            initial_record_mode=self._initial_record_mode,
            get_skip_inc_tip=self._get_skip_inc_tip,
            on_record_mode_change=self._on_record_mode_change,
            language=self._initial_language,
        )
        pet_sprite = ASSETS_DIR / "whimstar_pet.png"
        if pet_sprite.exists():
            try:
                self.animator = _WhimstarPetAnimator(self.ball, pet_sprite)
            except Exception:
                self.animator = None
        self._apply_visual_now(self._init_theme, self._init_cfg)
        self._ready.set()
        root.mainloop()

    def _apply_visual_now(self, theme_name: str, cfg: dict[str, Any]) -> None:
        pet_scale_pct = int(cfg.get("pet_scale", 100) or 100)
        anim_intensity = int(cfg.get("anim_intensity", 100) if cfg.get("anim_intensity") is not None else 100)
        anim_fps = int(cfg.get("anim_fps", 20) or 20)
        if self.animator is not None:
            self.animator.apply_settings(pet_scale_pct, anim_intensity, anim_fps)
        if self.ball is not None:
            self.ball.apply_visual_settings(theme_name, scale=pet_scale_pct / 100.0)

    def apply_visual(self, theme_name: str, cfg: dict[str, Any]) -> None:
        self.post(lambda: self._apply_visual_now(theme_name, dict(cfg)))

    def post(self, fn) -> None:
        if self.root is not None:
            try:
                self.root.after(0, fn)
            except Exception:
                pass

    def shutdown(self) -> None:
        if self.root is not None:
            try:
                self.root.after(0, self.root.quit)
            except Exception:
                pass


def _win_get_clipboard_text() -> str:
    """安全读取 Windows 剪贴板 Unicode 文本（供输入框右键菜单粘贴使用）。"""
    if sys.platform != "win32":
        return ""
    CF_UNICODETEXT = 13
    user32 = ctypes.windll.user32
    kernel32 = ctypes.windll.kernel32
    user32.OpenClipboard.argtypes = [ctypes.c_void_p]
    user32.OpenClipboard.restype = ctypes.c_int
    user32.GetClipboardData.argtypes = [ctypes.c_uint]
    user32.GetClipboardData.restype = ctypes.c_void_p
    user32.CloseClipboard.argtypes = []
    user32.CloseClipboard.restype = ctypes.c_int
    kernel32.GlobalLock.argtypes = [ctypes.c_void_p]
    kernel32.GlobalLock.restype = ctypes.c_void_p
    kernel32.GlobalUnlock.argtypes = [ctypes.c_void_p]
    kernel32.GlobalUnlock.restype = ctypes.c_int
    if not user32.OpenClipboard(None):
        return ""
    try:
        handle = user32.GetClipboardData(CF_UNICODETEXT)
        if not handle:
            return ""
        ptr = kernel32.GlobalLock(handle)
        if not ptr:
            return ""
        try:
            return ctypes.wstring_at(ptr) or ""
        finally:
            kernel32.GlobalUnlock(handle)
    except Exception:
        return ""
    finally:
        user32.CloseClipboard()


def _win_set_clipboard_text(text: str) -> bool:
    """安全写入 Windows 剪贴板 Unicode 文本（供输入框右键菜单复制/剪切使用）。"""
    if sys.platform != "win32":
        return False
    CF_UNICODETEXT = 13
    GMEM_MOVEABLE = 0x0002
    user32 = ctypes.windll.user32
    kernel32 = ctypes.windll.kernel32
    user32.OpenClipboard.argtypes = [ctypes.c_void_p]
    user32.OpenClipboard.restype = ctypes.c_int
    user32.EmptyClipboard.argtypes = []
    user32.EmptyClipboard.restype = ctypes.c_int
    user32.SetClipboardData.argtypes = [ctypes.c_uint, ctypes.c_void_p]
    user32.SetClipboardData.restype = ctypes.c_void_p
    user32.CloseClipboard.argtypes = []
    user32.CloseClipboard.restype = ctypes.c_int
    kernel32.GlobalAlloc.argtypes = [ctypes.c_uint, ctypes.c_size_t]
    kernel32.GlobalAlloc.restype = ctypes.c_void_p
    kernel32.GlobalLock.argtypes = [ctypes.c_void_p]
    kernel32.GlobalLock.restype = ctypes.c_void_p
    kernel32.GlobalUnlock.argtypes = [ctypes.c_void_p]
    kernel32.GlobalUnlock.restype = ctypes.c_int
    kernel32.GlobalFree.argtypes = [ctypes.c_void_p]
    kernel32.GlobalFree.restype = ctypes.c_void_p
    data = (str(text) + "\0").encode("utf-16-le")
    if not user32.OpenClipboard(None):
        return False
    try:
        user32.EmptyClipboard()
        h_mem = kernel32.GlobalAlloc(GMEM_MOVEABLE, len(data))
        if not h_mem:
            return False
        ptr = kernel32.GlobalLock(h_mem)
        if not ptr:
            kernel32.GlobalFree(h_mem)
            return False
        ctypes.memmove(ptr, data, len(data))
        kernel32.GlobalUnlock(h_mem)
        if not user32.SetClipboardData(CF_UNICODETEXT, h_mem):
            kernel32.GlobalFree(h_mem)
            return False
        return True
    except Exception:
        return False
    finally:
        user32.CloseClipboard()


class _WebApi:
    """仅暴露给前端 JS 的纯方法白名单，避免 pywebview 递归扫描 self.window 等原生对象。"""

    def __init__(self, app: "Nikki5App") -> None:
        self._app = app

    def get_appearance(self) -> dict[str, Any]:
        return self._app.get_appearance()

    def save_appearance(self, cfg: dict[str, Any]) -> dict[str, Any]:
        return self._app.save_appearance(cfg)

    def reset_appearance(self) -> dict[str, Any]:
        return self._app.reset_appearance()

    def pick_backdrop_image(self) -> dict[str, Any]:
        return self._app.pick_backdrop_image()

    def pick_custom_icon(self) -> dict[str, Any]:
        return self._app.pick_custom_icon()

    def reset_custom_icon(self) -> dict[str, Any]:
        return self._app.reset_custom_icon()

    def apply_icon_to_shortcut(self, mode: str = "desktop") -> dict[str, Any]:
        return self._app.apply_icon_to_shortcut(mode=mode)

    def create_desktop_shortcut(self) -> dict[str, Any]:
        return self._app.create_desktop_shortcut()

    def get_stats(self) -> dict[str, Any]:
        return self._app.get_stats()

    def get_filter_options(self) -> dict[str, Any]:
        return self._app.get_filter_options()

    def query_gallery(self, params: dict[str, Any]) -> dict[str, Any]:
        return self._app.query_gallery(params)

    def get_cloth_detail(self, cloth_id: str) -> dict[str, Any] | None:
        return self._app.get_cloth_detail(cloth_id)

    def get_unmatched_detail(self, uid: str) -> dict[str, Any] | None:
        return self._app.get_unmatched_detail(uid)

    def toggle_ball(self) -> bool:
        return self._app.toggle_ball()

    def open_captures_dir(self) -> None:
        self._app.open_captures_dir()

    def preview_cleanup_old_captures(self) -> dict[str, Any]:
        return self._app.preview_cleanup_old_captures()

    def execute_cleanup_old_captures(self) -> dict[str, Any]:
        return self._app.execute_cleanup_old_captures()

    def start_match(self) -> None:
        self._app.start_match()

    # 独立妆容 API（数据与服装完全隔离）
    def get_makeup_filter_options(self) -> dict[str, Any]:
        return self._app.get_makeup_filter_options()

    def query_makeup_gallery(self, params: dict[str, Any]) -> dict[str, Any]:
        return self._app.query_makeup_gallery(params)

    def get_makeup_detail(self, mid: str) -> dict[str, Any] | None:
        return self._app.get_makeup_detail(mid)

    def get_makeup_unmatched_detail(self, uid: str) -> dict[str, Any] | None:
        return self._app.get_makeup_unmatched_detail(uid)

    def open_makeup_captures_dir(self) -> None:
        self._app.open_makeup_captures_dir()

    def preview_cleanup_old_makeup_captures(self) -> dict[str, Any]:
        return self._app.preview_cleanup_old_makeup_captures()

    def execute_cleanup_old_makeup_captures(self) -> dict[str, Any]:
        return self._app.execute_cleanup_old_makeup_captures()

    def start_makeup_match(self) -> None:
        self._app.start_makeup_match()

    # 云端平替、随机搭配与仓库 API
    def cloud_find_alternatives(self, payload: dict[str, Any]) -> dict[str, Any]:
        return self._app.cloud_find_alternatives(payload or {})

    def cloud_random_outfit(self, payload: dict[str, Any]) -> dict[str, Any]:
        return self._app.cloud_random_outfit(payload or {})

    def save_warehouse_outfit_code(self, payload: dict[str, Any]) -> dict[str, Any]:
        return self._app.save_warehouse_outfit_code(payload)

    def list_warehouse_outfit_codes(self, search: str = "") -> dict[str, Any]:
        return self._app.list_warehouse_outfit_codes(search=search)

    def update_warehouse_outfit_code(self, code: str, title: str, note: str) -> dict[str, Any]:
        return self._app.update_warehouse_outfit_code(code=code, title=title, note=note)

    def delete_warehouse_outfit_code(self, code: str) -> dict[str, Any]:
        return self._app.delete_warehouse_outfit_code(code=code)

    def save_custom_warehouse_outfit_code(self, payload: dict[str, Any]) -> dict[str, Any]:
        return self._app.save_custom_warehouse_outfit_code(payload)

    def list_custom_warehouse_outfit_codes(self, search: str = "") -> dict[str, Any]:
        return self._app.list_custom_warehouse_outfit_codes(search=search)

    def update_custom_warehouse_outfit_code(self, custom_id: str, title: str, note: str) -> dict[str, Any]:
        return self._app.update_custom_warehouse_outfit_code(custom_id=custom_id, title=title, note=note)

    def delete_custom_warehouse_outfit_code(self, custom_id: str) -> dict[str, Any]:
        return self._app.delete_custom_warehouse_outfit_code(custom_id=custom_id)

    def save_warehouse_random_outfit(self, payload: dict[str, Any]) -> dict[str, Any]:
        return self._app.save_warehouse_random_outfit(payload or {})

    def list_warehouse_random_outfits(self, search: str = "") -> dict[str, Any]:
        return self._app.list_warehouse_random_outfits(search=search)

    def update_warehouse_random_outfit(self, rec_id: str, title: str, note: str) -> dict[str, Any]:
        return self._app.update_warehouse_random_outfit(rec_id=rec_id, title=title, note=note)

    def delete_warehouse_random_outfit(self, rec_id: str) -> dict[str, Any]:
        return self._app.delete_warehouse_random_outfit(rec_id=rec_id)

    def set_item_custom_name(self, kind: str, item_id: str, name: str) -> dict[str, Any]:
        return self._app.set_item_custom_name(kind=kind, item_id=item_id, name=name)

    def toggle_item_favorite(self, kind: str, item_id: str) -> dict[str, Any]:
        return self._app.toggle_item_favorite(kind=kind, item_id=item_id)

    def query_warehouse_custom_items(self, params: dict[str, Any]) -> dict[str, Any]:
        return self._app.query_warehouse_custom_items(params or {})

    def list_warehouse_containers(self) -> dict[str, Any]:
        return self._app.list_warehouse_containers()

    def create_warehouse_container(self, name: str) -> dict[str, Any]:
        return self._app.create_warehouse_container(name=name)

    def rename_warehouse_container(self, container_id: str, name: str) -> dict[str, Any]:
        return self._app.rename_warehouse_container(container_id=container_id, name=name)

    def delete_warehouse_container(self, container_id: str) -> dict[str, Any]:
        return self._app.delete_warehouse_container(container_id=container_id)

    def add_to_warehouse_container(self, container_id: str, kind: str, item_id: str) -> dict[str, Any]:
        return self._app.add_to_warehouse_container(container_id=container_id, kind=kind, item_id=item_id)

    def remove_from_warehouse_container(self, container_id: str, kind: str, item_id: str) -> dict[str, Any]:
        return self._app.remove_from_warehouse_container(container_id=container_id, kind=kind, item_id=item_id)

    def update_warehouse_container_note(self, container_id: str, note: str) -> dict[str, Any]:
        return self._app.update_warehouse_container_note(container_id=container_id, note=note)

    def duplicate_warehouse_outfit_code(self, kind: str, rec_id: str) -> dict[str, Any]:
        return self._app.duplicate_warehouse_outfit_code(kind=kind, rec_id=rec_id)

    def save_warehouse_outfit_code_edits(self, payload: dict[str, Any]) -> dict[str, Any]:
        return self._app.save_warehouse_outfit_code_edits(payload or {})

    def create_warehouse_part_state(self, payload: dict[str, Any]) -> dict[str, Any]:
        return self._app.create_warehouse_part_state(payload or {})

    def rename_warehouse_part_state(self, state_id: str, name: str) -> dict[str, Any]:
        return self._app.rename_warehouse_part_state(state_id=state_id, name=name)

    def delete_warehouse_part_state(self, state_id: str) -> dict[str, Any]:
        return self._app.delete_warehouse_part_state(state_id=state_id)

    def get_warehouse_part_state_detail(self, state_id: str) -> dict[str, Any] | None:
        return self._app.get_warehouse_part_state_detail(state_id=state_id)

    def search_clothes_for_picker(self, params: dict[str, Any]) -> dict[str, Any]:
        return self._app.search_clothes_for_picker(params or {})

    def search_part_states_for_picker(self, params: dict[str, Any]) -> dict[str, Any]:
        return self._app.search_part_states_for_picker(params or {})

    # 程序设置 API
    def get_app_settings(self) -> dict[str, Any]:
        return self._app.get_app_settings()

    def save_app_settings(self, cfg: dict[str, Any]) -> dict[str, Any]:
        return self._app.save_app_settings(cfg)

    def get_i18n_bundle(self, lang: str = "") -> dict[str, Any]:
        return self._app.get_i18n_bundle(lang=lang)

    def set_ui_language(self, lang: str) -> dict[str, Any]:
        return self._app.set_ui_language(lang=lang)

    def set_item_language(self, lang: str) -> dict[str, Any]:
        return self._app.set_item_language(lang=lang)

    def reset_app_settings(self) -> dict[str, Any]:
        return self._app.reset_app_settings()

    def reset_makeup_settings(self) -> dict[str, Any]:
        return self._app.reset_makeup_settings()

    def reset_match_weights(self) -> dict[str, Any]:
        return self._app.reset_match_weights()

    def reset_makeup_match_weights(self) -> dict[str, Any]:
        return self._app.reset_makeup_match_weights()

    def get_clipboard_text(self) -> dict[str, Any]:
        return {"ok": True, "text": _win_get_clipboard_text()}

    def set_clipboard_text(self, text: str) -> dict[str, Any]:
        return {"ok": _win_set_clipboard_text(text)}

    def export_personal_data(self, account_id: str | None = None) -> dict[str, Any]:
        return self._app.export_personal_data(account_id=account_id)

    def import_personal_data(self) -> dict[str, Any]:
        return self._app.import_personal_data()

    def import_personal_data_bytes(self, filename: str, data_b64: str) -> dict[str, Any]:
        return self._app.import_personal_data_bytes(filename=filename, data_b64=data_b64)

    def get_update_status(self, force_check: bool = False) -> dict[str, Any]:
        return self._app.get_update_status(force_check=force_check)

    def perform_update(self) -> dict[str, Any]:
        return self._app.perform_update()

    def restart_app(self) -> dict[str, Any]:
        return self._app.restart_app()

    def get_service_content(self) -> dict[str, Any]:
        return self._app.get_service_content()

    def get_accounts(self) -> dict[str, Any]:
        return self._app.get_accounts()

    def create_account(self, name: str = "", region: str = "cn") -> dict[str, Any]:
        return self._app.create_account(name=name, region=region)

    def switch_account(self, account_id: str) -> dict[str, Any]:
        return self._app.switch_account(account_id)

    def rename_account(self, account_id: str, name: str) -> dict[str, Any]:
        return self._app.rename_account(account_id, name)

    def delete_account(self, account_id: str) -> dict[str, Any]:
        return self._app.delete_account(account_id)

    def rematch_unmatched_clothes(self) -> dict[str, Any]:
        return self._app.rematch_unmatched_clothes()

    def rematch_unmatched_makeups(self) -> dict[str, Any]:
        return self._app.rematch_unmatched_makeups()

    # 账户级偏好与未匹配/手动录入 API
    def get_account_prefs(self) -> dict[str, Any]:
        return self._app.get_account_prefs()

    def set_account_pref(self, key: str, value: bool) -> dict[str, Any]:
        return self._app.set_account_pref(key=key, value=value)

    def resolve_unmatched_cloth(self, payload: dict[str, Any]) -> dict[str, Any]:
        return self._app.resolve_unmatched_cloth(payload or {})

    def resolve_unmatched_makeup(self, payload: dict[str, Any]) -> dict[str, Any]:
        return self._app.resolve_unmatched_makeup(payload or {})

    def get_manual_catalog_meta(self) -> dict[str, Any]:
        return self._app.get_manual_catalog_meta()

    def search_manual_catalog(self, params: dict[str, Any]) -> dict[str, Any]:
        return self._app.search_manual_catalog(params or {})

    def save_manual_cloth_ownership(self, payload: dict[str, Any]) -> dict[str, Any]:
        return self._app.save_manual_cloth_ownership(payload or {})

    def save_manual_makeup_ownership(self, payload: dict[str, Any]) -> dict[str, Any]:
        return self._app.save_manual_makeup_ownership(payload or {})

    def search_suits_catalog(self, params: dict[str, Any]) -> dict[str, Any]:
        return self._app.search_suits_catalog(params or {})

    def get_suit_detail_for_manual(self, suit_id: str) -> dict[str, Any]:
        return self._app.get_suit_detail_for_manual(suit_id)

    def save_manual_suit_ownership(self, payload: dict[str, Any]) -> dict[str, Any]:
        return self._app.save_manual_suit_ownership(payload or {})

    # 手动修正记忆（待确认名单）、单区分区清单、套装图鉴 API (v1.3.0)
    def get_manual_overrides(self) -> dict[str, Any]:
        return self._app.get_manual_overrides()

    def remove_manual_override(self, payload: dict[str, Any]) -> dict[str, Any]:
        return self._app.remove_manual_override(payload or {})

    def clear_manual_overrides(self) -> dict[str, Any]:
        return self._app.clear_manual_overrides()

    def set_record_mode(self, mode: str) -> dict[str, Any]:
        return self._app.set_record_mode_from_ui(mode)

    def query_compendium_suits(self, params: dict[str, Any]) -> dict[str, Any]:
        return self._app.query_compendium_suits(params or {})

    def get_compendium_suit_detail(self, suit_id: str) -> dict[str, Any]:
        return self._app.get_compendium_suit_detail(suit_id)


def _prune_old_capture_dirs(cap_dir: Path, keep: int = 1) -> int:
    """自动清理旧的录入会话目录，默认仅保留最新 1 份。"""
    if not cap_dir.is_dir():
        return 0
    dirs = sorted(
        [d for d in cap_dir.iterdir() if d.is_dir() and not d.name.startswith(".")],
        key=lambda d: d.name,
        reverse=True,
    )
    removed = 0
    for old_d in dirs[max(0, int(keep)):]:
        try:
            shutil.rmtree(old_d, ignore_errors=True)
            removed += 1
        except Exception:
            pass
    return removed


class Nikki5App:
    def __init__(self) -> None:
        cleanup_old_update_files()
        try:
            _init_ap = get_account_paths()
            _prune_old_capture_dirs(_init_ap.captures_dir, keep=1)
            _prune_old_capture_dirs(_init_ap.captures_makeup_dir, keep=1)
        except Exception:
            pass
        self.busy = False
        self.makeup_busy = False
        self._probing_region = False
        self._updating = False
        self._stream_matcher: StreamingMatcher | None = None
        self._stream_matched_done = 0
        self._stream_reviewed_done = 0
        self._stream_submitted = 0
        self._last_prog_pct = 0.0
        self._last_prog_title = "准备录入..."
        self._mini_prog_gen = 0
        self._mini_prog_active = False

        self._stream_makeup_matcher: StreamingMakeupMatcher | None = None
        self._mk_stream_done = 0
        self._mk_stream_sub = 0
        self._last_mk_pct = 0.0
        self._last_mk_title = "就绪"
        self._active_capture_kind = "cloth"
        self._active_capture_cat = ""
        self._active_capture_incremental = False
        self.window: webview.Window | None = None

        self.store = _WardrobeStore()
        self.makeup_store = _MakeupStore()
        self.warehouse_store = _WarehouseStore()
        self.appearance = self._load_appearance()
        self.app_settings = self._load_app_settings()
        set_active_ui_lang(self.app_settings.get("ui_language"))
        self._update_status: dict[str, Any] | None = None

        self.server = _AssetHTTPServer(
            self._get_custom_backdrop_path,
            self._get_active_icon_png_path,
            self._ensure_detail_image,
            self._ensure_makeup_detail_image,
        )
        self.overlay = _OverlayHost(
            on_start_record=self.start_record_flow,
            on_show_main=self.show_main,
            init_theme=self._resolve_overlay_theme(),
            init_cfg=self.appearance,
            initial_record_mode=str(self.app_settings.get("record_mode", "full")),
            get_skip_inc_tip=lambda: bool(self.app_settings.get("skip_incremental_sort_tip", False)),
            on_record_mode_change=self._on_overlay_record_mode_change,
            initial_language=str(self.app_settings.get("ui_language") or "zh"),
        )

        self.capture = CaptureController(
            progress_cb=self._on_unified_progress,
            status_cb=self._on_capture_status,
            state_cb=self._on_recording_state,
            notify_cb=self._on_notify,
            finish_cb=self._on_capture_finished,
            session_start_cb=self._on_session_start,
            category_done_cb=self._on_category_done,
            get_lang=self._get_ui_lang,
        )

    @staticmethod
    def _normalize_weight_dict(raw: Any, defaults: dict[str, int]) -> dict[str, int]:
        out: dict[str, int] = dict(defaults)
        if not isinstance(raw, dict):
            return out
        for k, def_val in defaults.items():
            if k not in raw:
                continue
            try:
                v = int(round(float(raw[k])))
                out[k] = max(0, min(100, v))
            except (TypeError, ValueError):
                out[k] = def_val
        return out

    # ==================== 程序设置持久化 ====================
    def _load_app_settings(self) -> dict[str, Any]:
        cfg = {
            "substitute_count": DEFAULT_APP_SETTINGS["substitute_count"],
            "display_image_mode": DEFAULT_APP_SETTINGS["display_image_mode"],
            "icon_size": DEFAULT_APP_SETTINGS["icon_size"],
            "font_size": DEFAULT_APP_SETTINGS["font_size"],
            "match_weights": dict(DEFAULT_MATCH_WEIGHTS),
            "makeup_substitute_count": DEFAULT_APP_SETTINGS["makeup_substitute_count"],
            "makeup_display_image_mode": DEFAULT_APP_SETTINGS["makeup_display_image_mode"],
            "makeup_match_weights": dict(DEFAULT_MAKEUP_MATCH_WEIGHTS),
            "auto_update_enabled": DEFAULT_APP_SETTINGS["auto_update_enabled"],
            "record_mode": DEFAULT_APP_SETTINGS["record_mode"],
            "skip_incremental_sort_tip": DEFAULT_APP_SETTINGS["skip_incremental_sort_tip"],
            "ack_privacy_notice_forever": DEFAULT_APP_SETTINGS["ack_privacy_notice_forever"],
            "ack_tutorial_forever": DEFAULT_APP_SETTINGS["ack_tutorial_forever"],
            "startup_notice_ack_version": DEFAULT_APP_SETTINGS["startup_notice_ack_version"],
            "ui_language": "",
            "item_language": "follow",
            "cloud_uid": "",
            "cloud_wardrobe_consent_accepted": False,
            "cloud_wardrobe_upload_enabled": True,
        }
        needs_persist = False
        if APP_SETTINGS_JSON.exists():
            try:
                loaded = json.loads(APP_SETTINGS_JSON.read_text(encoding="utf-8"))
                if isinstance(loaded, dict):
                    if "substitute_count" in loaded:
                        cfg["substitute_count"] = max(1, min(36, int(loaded["substitute_count"])))
                    if loaded.get("display_image_mode") in ("icon", "onbody"):
                        cfg["display_image_mode"] = loaded["display_image_mode"]
                    if loaded.get("icon_size") in ("small", "medium", "large"):
                        cfg["icon_size"] = str(loaded["icon_size"])
                    if loaded.get("font_size") in ("small", "medium", "large"):
                        cfg["font_size"] = str(loaded["font_size"])
                    if isinstance(loaded.get("match_weights"), dict):
                        cfg["match_weights"] = self._normalize_weight_dict(loaded["match_weights"], DEFAULT_MATCH_WEIGHTS)
                    if "makeup_substitute_count" in loaded:
                        cfg["makeup_substitute_count"] = max(1, min(7, int(loaded["makeup_substitute_count"])))
                    if loaded.get("makeup_display_image_mode") in ("icon", "onbody"):
                        cfg["makeup_display_image_mode"] = loaded["makeup_display_image_mode"]
                    if isinstance(loaded.get("makeup_match_weights"), dict):
                        cfg["makeup_match_weights"] = self._normalize_weight_dict(loaded["makeup_match_weights"], DEFAULT_MAKEUP_MATCH_WEIGHTS)
                    if "auto_update_enabled" in loaded:
                        cfg["auto_update_enabled"] = bool(loaded["auto_update_enabled"])
                    if loaded.get("record_mode") in ("full", "incremental"):
                        cfg["record_mode"] = loaded["record_mode"]
                    if "skip_incremental_sort_tip" in loaded:
                        cfg["skip_incremental_sort_tip"] = bool(loaded["skip_incremental_sort_tip"])
                    if "ack_privacy_notice_forever" in loaded:
                        cfg["ack_privacy_notice_forever"] = bool(loaded["ack_privacy_notice_forever"])
                    if "ack_tutorial_forever" in loaded:
                        cfg["ack_tutorial_forever"] = bool(loaded["ack_tutorial_forever"])
                    if "startup_notice_ack_version" in loaded:
                        cfg["startup_notice_ack_version"] = str(loaded["startup_notice_ack_version"] or "")
                    if loaded.get("ui_language") in SUPPORTED_LANGS:
                        cfg["ui_language"] = str(loaded["ui_language"])
                    if loaded.get("item_language") == "follow" or loaded.get("item_language") in SUPPORTED_LANGS:
                        cfg["item_language"] = str(loaded["item_language"])
                    if isinstance(loaded.get("cloud_uid"), str) and loaded["cloud_uid"].strip():
                        cfg["cloud_uid"] = loaded["cloud_uid"].strip()[:64]
                    if "cloud_wardrobe_consent_accepted" in loaded:
                        cfg["cloud_wardrobe_consent_accepted"] = bool(loaded["cloud_wardrobe_consent_accepted"])
                    if "cloud_wardrobe_upload_enabled" in loaded:
                        cfg["cloud_wardrobe_upload_enabled"] = bool(loaded["cloud_wardrobe_upload_enabled"])
            except Exception:
                pass
        if not cfg["ui_language"]:
            cfg["ui_language"] = detect_system_language()
            needs_persist = True
        if not cfg["cloud_uid"]:
            cfg["cloud_uid"] = f"nk_{secrets.token_hex(12)}"
            needs_persist = True
        if needs_persist:
            try:
                APP_SETTINGS_JSON.write_text(
                    json.dumps(cfg, ensure_ascii=False, indent=2),
                    encoding="utf-8",
                )
            except Exception:
                pass
        return cfg

    def _save_app_settings_file(self) -> None:
        try:
            APP_SETTINGS_JSON.write_text(
                json.dumps(self.app_settings, ensure_ascii=False, indent=2),
                encoding="utf-8",
            )
        except Exception:
            pass

    def effective_item_lang(self) -> str:
        ui_l = normalize_lang_code(self.app_settings.get("ui_language"), "zh")
        item_l = str(self.app_settings.get("item_language") or "follow").strip().lower()
        if item_l == "follow" or item_l not in SUPPORTED_LANGS:
            return ui_l
        return item_l

    def get_app_settings(self) -> dict[str, Any]:
        ui_l = normalize_lang_code(self.app_settings.get("ui_language"), "zh")
        item_l = str(self.app_settings.get("item_language") or "follow").strip().lower()
        if item_l != "follow" and item_l not in SUPPORTED_LANGS:
            item_l = "follow"
        return {
            "substitute_count": max(1, min(36, int(self.app_settings["substitute_count"] if self.app_settings.get("substitute_count") is not None else 10))),
            "display_image_mode": str(self.app_settings.get("display_image_mode", "onbody")),
            "icon_size": str(self.app_settings.get("icon_size", "small")) if self.app_settings.get("icon_size") in ("small", "medium", "large") else "small",
            "font_size": str(self.app_settings.get("font_size", "small")) if self.app_settings.get("font_size") in ("small", "medium", "large") else "small",
            "match_weights": self._normalize_weight_dict(self.app_settings.get("match_weights"), DEFAULT_MATCH_WEIGHTS),
            "makeup_substitute_count": max(1, min(7, int(self.app_settings["makeup_substitute_count"] if self.app_settings.get("makeup_substitute_count") is not None else 3))),
            "makeup_display_image_mode": str(self.app_settings.get("makeup_display_image_mode", "onbody")),
            "makeup_match_weights": self._normalize_weight_dict(self.app_settings.get("makeup_match_weights"), DEFAULT_MAKEUP_MATCH_WEIGHTS),
            "auto_update_enabled": bool(self.app_settings.get("auto_update_enabled", True)),
            "record_mode": str(self.app_settings.get("record_mode", "full")),
            "skip_incremental_sort_tip": bool(self.app_settings.get("skip_incremental_sort_tip", False)),
            "ack_privacy_notice_forever": bool(self.app_settings.get("ack_privacy_notice_forever", False)),
            "ack_tutorial_forever": bool(self.app_settings.get("ack_tutorial_forever", False)),
            "startup_notice_ack_version": str(self.app_settings.get("startup_notice_ack_version", "")),
            "ui_language": ui_l,
            "item_language": item_l,
            "effective_item_language": self.effective_item_lang(),
            "supported_languages": [{"code": c, "label": LANG_LABELS[c]} for c in SUPPORTED_LANGS],
            "cloud_wardrobe_consent_accepted": bool(self.app_settings.get("cloud_wardrobe_consent_accepted", False)),
            "cloud_wardrobe_upload_enabled": bool(self.app_settings.get("cloud_wardrobe_upload_enabled", True)),
            "has_cloud_uid": bool(self.app_settings.get("cloud_uid")),
        }

    def get_i18n_bundle(self, lang: str = "") -> dict[str, Any]:
        target = normalize_lang_code(lang or self.app_settings.get("ui_language"), "zh")
        bundle: dict[str, Any] = get_ui_bundle_strings(target)
        loc_m = get_item_locale_manager()
        return {
            "ok": True,
            "lang": target,
            "label": LANG_LABELS.get(target, target),
            "strings": bundle,
            "item_meta": loc_m.get_ui_meta(target),
        }

    def set_ui_language(self, lang: str) -> dict[str, Any]:
        norm = normalize_lang_code(lang, "zh")
        self.app_settings["ui_language"] = norm
        set_active_ui_lang(norm)
        self._save_app_settings_file()
        if self.overlay.ball:
            self.overlay.post(lambda: self.overlay.ball.set_language(norm))
        return {
            "ok": True,
            "settings": self.get_app_settings(),
            "bundle": self.get_i18n_bundle(norm),
        }

    def set_item_language(self, lang: str) -> dict[str, Any]:
        raw = str(lang or "follow").strip().lower()
        val = "follow" if raw == "follow" else normalize_lang_code(raw, "zh")
        self.app_settings["item_language"] = val
        self._save_app_settings_file()
        return {"ok": True, "settings": self.get_app_settings()}

    def save_app_settings(self, cfg: dict[str, Any]) -> dict[str, Any]:
        if isinstance(cfg, dict):
            changed = False
            if "substitute_count" in cfg:
                try:
                    self.app_settings["substitute_count"] = max(1, min(36, int(cfg["substitute_count"])))
                    changed = True
                except Exception:
                    pass
            if cfg.get("display_image_mode") in ("icon", "onbody"):
                self.app_settings["display_image_mode"] = cfg["display_image_mode"]
                changed = True
            if cfg.get("icon_size") in ("small", "medium", "large"):
                self.app_settings["icon_size"] = str(cfg["icon_size"])
                changed = True
            if cfg.get("font_size") in ("small", "medium", "large"):
                self.app_settings["font_size"] = str(cfg["font_size"])
                changed = True
            if "makeup_substitute_count" in cfg:
                try:
                    self.app_settings["makeup_substitute_count"] = max(1, min(7, int(cfg["makeup_substitute_count"])))
                    changed = True
                except Exception:
                    pass
            if cfg.get("makeup_display_image_mode") in ("icon", "onbody"):
                self.app_settings["makeup_display_image_mode"] = cfg["makeup_display_image_mode"]
                changed = True
            if isinstance(cfg.get("match_weights"), dict):
                merged_w = self._normalize_weight_dict(self.app_settings.get("match_weights"), DEFAULT_MATCH_WEIGHTS)
                for k, v in cfg["match_weights"].items():
                    if k in DEFAULT_MATCH_WEIGHTS:
                        try:
                            merged_w[k] = max(0, min(100, int(round(float(v)))))
                        except (TypeError, ValueError):
                            pass
                self.app_settings["match_weights"] = merged_w
                changed = True
            if isinstance(cfg.get("makeup_match_weights"), dict):
                merged_mw = self._normalize_weight_dict(self.app_settings.get("makeup_match_weights"), DEFAULT_MAKEUP_MATCH_WEIGHTS)
                for k, v in cfg["makeup_match_weights"].items():
                    if k in DEFAULT_MAKEUP_MATCH_WEIGHTS:
                        try:
                            merged_mw[k] = max(0, min(100, int(round(float(v)))))
                        except (TypeError, ValueError):
                            pass
                self.app_settings["makeup_match_weights"] = merged_mw
                changed = True
            if "cloud_wardrobe_consent_accepted" in cfg:
                self.app_settings["cloud_wardrobe_consent_accepted"] = bool(cfg["cloud_wardrobe_consent_accepted"])
                changed = True
            if "cloud_wardrobe_upload_enabled" in cfg:
                self.app_settings["cloud_wardrobe_upload_enabled"] = bool(cfg["cloud_wardrobe_upload_enabled"])
                changed = True
            if "auto_update_enabled" in cfg:
                self.app_settings["auto_update_enabled"] = bool(cfg["auto_update_enabled"])
                changed = True
            if cfg.get("record_mode") in ("full", "incremental"):
                self.app_settings["record_mode"] = cfg["record_mode"]
                if self.overlay.ball:
                    m = cfg["record_mode"]
                    self.overlay.post(lambda: self.overlay.ball.set_record_mode(m))
                changed = True
            if "skip_incremental_sort_tip" in cfg:
                self.app_settings["skip_incremental_sort_tip"] = bool(cfg["skip_incremental_sort_tip"])
                changed = True
            if "ack_privacy_notice_forever" in cfg:
                self.app_settings["ack_privacy_notice_forever"] = bool(cfg["ack_privacy_notice_forever"])
                changed = True
            if "ack_tutorial_forever" in cfg:
                self.app_settings["ack_tutorial_forever"] = bool(cfg["ack_tutorial_forever"])
                changed = True
            if "startup_notice_ack_version" in cfg:
                self.app_settings["startup_notice_ack_version"] = str(cfg["startup_notice_ack_version"] or "")
                changed = True
            if cfg.get("ui_language") in SUPPORTED_LANGS:
                ui_l = str(cfg["ui_language"])
                self.app_settings["ui_language"] = ui_l
                if self.overlay.ball:
                    self.overlay.post(lambda: self.overlay.ball.set_language(ui_l))
                changed = True
            if cfg.get("item_language") == "follow" or cfg.get("item_language") in SUPPORTED_LANGS:
                self.app_settings["item_language"] = str(cfg["item_language"])
                changed = True
            if changed:
                self._save_app_settings_file()
        return self.get_app_settings()

    def _on_overlay_record_mode_change(self, mode: str, skip_tip: bool | None) -> None:
        patch: dict[str, Any] = {"record_mode": mode}
        if skip_tip is True:
            patch["skip_incremental_sort_tip"] = True
        self.save_app_settings(patch)
        self._eval_js(
            f"window.__nikki_on_record_mode_change && window.__nikki_on_record_mode_change({json.dumps(mode)});"
        )

    # ==================== 个人数据导出/导入与自动更新 ====================
    def export_personal_data(self, account_id: str | None = None) -> dict[str, Any]:
        try:
            return export_personal_data(reveal_in_explorer=True, account_id=account_id)
        except Exception as exc:
            return {
                "ok": False,
                "error": self._ui_text(
                    f"导出失败：{exc}",
                    f"匯出失敗：{exc}",
                    f"Export failed: {exc}",
                    f"エクスポートに失敗しました：{exc}",
                ),
            }

    def _finish_import_personal(self, src_path: Path) -> dict[str, Any]:
        res = import_personal_data(src_path)
        if not res.get("ok"):
            return res
        reload_accounts()
        self.store.reload(force=True)
        self.makeup_store.reload(force=True)
        self.warehouse_store.reload()
        self._push_stats()
        return res

    def import_personal_data(self) -> dict[str, Any]:
        if not self.window:
            return {
                "ok": False,
                "error": self._ui_text("窗口未就绪", "視窗未就緒", "Window is not ready", "ウィンドウの準備ができていません"),
            }
        dialog_type = getattr(webview, "FileDialog", None)
        open_mode = dialog_type.OPEN if dialog_type is not None else webview.OPEN_DIALOG
        picked = self.window.create_file_dialog(
            open_mode,
            allow_multiple=False,
            file_types=(
                self._ui_text("个人数据备份 (*.zip)", "個人資料備份 (*.zip)", "Personal Data Backup (*.zip)", "個人データバックアップ (*.zip)"),
                self._ui_text("所有文件 (*.*)", "所有檔案 (*.*)", "All Files (*.*)", "すべてのファイル (*.*)"),
            ),
        )
        if not picked:
            return {"ok": False, "cancelled": True}
        return self._finish_import_personal(Path(picked[0]))

    def import_personal_data_bytes(self, filename: str, data_b64: str) -> dict[str, Any]:
        fn = Path(str(filename or "")).name
        if not fn.lower().endswith(".zip"):
            return {
                "ok": False,
                "error": self._ui_text(
                    "仅支持导入 .zip 格式的衣柜备份文件",
                    "僅支援匯入 .zip 格式的衣櫃備份檔案",
                    "Only .zip backup files are supported",
                    ".zip 形式のバックアップファイルのみ対応しています",
                ),
            }
        raw_b64 = str(data_b64 or "").strip()
        if not raw_b64:
            return {
                "ok": False,
                "error": self._ui_text("备份文件内容为空", "備份檔案內容為空", "Backup file is empty", "バックアップファイルが空です"),
            }
        if "," in raw_b64 and raw_b64.startswith("data:"):
            raw_b64 = raw_b64.split(",", 1)[1]
        # 50 MB decoded cap (~68 MB base64)
        if len(raw_b64) > 70 * 1024 * 1024:
            return {
                "ok": False,
                "error": self._ui_text(
                    "备份文件过大（上限 50 MB）",
                    "備份檔案過大（上限 50 MB）",
                    "Backup file is too large (max 50 MB)",
                    "バックアップファイルが大きすぎます（上限 50 MB）",
                ),
            }
        try:
            payload = base64.b64decode(raw_b64, validate=True)
        except Exception:
            return {
                "ok": False,
                "error": self._ui_text("备份文件解码失败", "備份檔案解碼失敗", "Failed to decode backup file", "バックアップファイルのデコードに失敗しました"),
            }
        if len(payload) > 50 * 1024 * 1024:
            return {
                "ok": False,
                "error": self._ui_text(
                    "备份文件过大（上限 50 MB）",
                    "備份檔案過大（上限 50 MB）",
                    "Backup file is too large (max 50 MB)",
                    "バックアップファイルが大きすぎます（上限 50 MB）",
                ),
            }
        try:
            with tempfile.TemporaryDirectory() as td:
                tmp_zip = Path(td) / fn
                tmp_zip.write_bytes(payload)
                return self._finish_import_personal(tmp_zip)
        except Exception as exc:
            return {
                "ok": False,
                "error": self._ui_text(
                    f"导入失败：{exc}",
                    f"匯入失敗：{exc}",
                    f"Import failed: {exc}",
                    f"インポートに失敗しました：{exc}",
                ),
            }

    def get_update_status(self, force_check: bool = False) -> dict[str, Any]:
        enabled = bool(self.app_settings.get("auto_update_enabled", True))
        ui_lang = normalize_lang_code(self.app_settings.get("ui_language"), "zh")
        if (
            not force_check
            and self._update_status is not None
            and self._update_status.get("enabled") == enabled
            and self._update_status.get("_lang") == ui_lang
        ):
            return dict(self._update_status)
        status = check_for_updates(enabled=enabled, lang=ui_lang)
        status["_lang"] = ui_lang
        self._update_status = status
        return dict(status)

    def perform_update(self) -> dict[str, Any]:
        if self._updating:
            return {"ok": False, "error": self._ui_text("正在更新中，请稍候...", "正在更新中，請稍候...", "Updating, please wait...", "更新中です。しばらくお待ちください...")}
        if self.busy or self.makeup_busy or self.capture.is_running():
            return {"ok": False, "error": self._ui_text("录入或匹配正在进行，请完成后再更新。", "錄入或匹配正在進行，請完成後再更新。", "Recording or matching is running. Update after it finishes.", "取り込みまたは照合中です。完了後に更新してください。")}
        self._updating = True
        try:
            status = self.get_update_status(force_check=True)
            if not status.get("enabled", True):
                return {"ok": False, "error": self._ui_text("已关闭获取更新，请先在「服务」页开启", "已關閉取得更新，請先在「服務」頁開啟", "Updates are disabled. Enable them in Services.", "更新が無効です。サービスページで有効にしてください。")}
            if not status.get("configured"):
                return {"ok": False, "error": self._ui_text("暂未配置远程更新库地址，框架已就绪", "暫未設定遠端更新庫位址，框架已就緒", "Update repository URL is not configured.", "更新リポジトリ URL が未設定です。")}
            if not status.get("has_update"):
                return {"ok": False, "error": self._ui_text("当前已是最新版本", "目前已是最新版本", "Already up to date", "すでに最新バージョンです")}

            def _emit_progress(stage: str, pct: int, text: str) -> None:
                payload = {"stage": stage, "percent": pct, "text": text}
                self._eval_js(
                    f"window.__nikki_update_progress && window.__nikki_update_progress({json.dumps(payload, ensure_ascii=False)});"
                )

            selected_packages = select_update_packages(status)
            res = {"ok": True, "updated_files": 0}
            for selected in selected_packages:
                one = apply_update(selected["package_url"], selected["sha256"], progress_cb=_emit_progress, fallback_urls=selected["fallback_urls"])
                if not one.get("ok"):
                    res = one
                    break
                res["updated_files"] += int(one.get("updated_files", 0) or 0)
            if res.get("ok"):
                # 新文件只在重启后的新进程中加载，避免旧代码读取新数据格式。
                new_ver = str(status.get("latest_version") or APP_VERSION)
                new_data_ver = str(status.get("latest_data_version") or status.get("data_version") or "")
                self._update_status = {
                    **status,
                    "has_update": False,
                    "status": "up_to_date",
                    "label": self._ui_text("重启中...", "重啟中...", "Restarting...", "再起動中..."),
                    "app_version": new_ver,
                    "data_version": new_data_ver,
                    "message": self._ui_text("更新已完成，正在重启软件", "更新已完成，正在重啟軟體", "Update complete, restarting...", "更新完了、再起動しています..."),
                }
                self._push_stats()
                res["update_status"] = dict(self._update_status)
            return res
        finally:
            self._updating = False

    def restart_app(self) -> dict[str, Any]:
        """更新完成后延迟启动新进程并优雅退出当前窗口。"""
        import subprocess

        exe_path = Path(sys.executable).resolve()
        env = dict(os.environ)
        if getattr(sys, "frozen", False):
            work_dir = str(exe_path.parent)
            env["NIKKI_RESTART_EXE"] = str(exe_path)
            env["NIKKI_RESTART_DIR"] = work_dir
            cmd_line = 'cmd.exe /c ping -n 3 127.0.0.1 >nul & start "" /D "%NIKKI_RESTART_DIR%" "%NIKKI_RESTART_EXE%"'
        else:
            script_path = Path(__file__).resolve()
            work_dir = str(script_path.parent)
            env["NIKKI_RESTART_EXE"] = str(exe_path)
            env["NIKKI_RESTART_DIR"] = work_dir
            env["NIKKI_RESTART_SCRIPT"] = str(script_path)
            cmd_line = 'cmd.exe /c ping -n 3 127.0.0.1 >nul & start "" /D "%NIKKI_RESTART_DIR%" "%NIKKI_RESTART_EXE%" "%NIKKI_RESTART_SCRIPT%"'

        try:
            flags = getattr(subprocess, "CREATE_NO_WINDOW", 0) | getattr(subprocess, "DETACHED_PROCESS", 0)
            subprocess.Popen(
                cmd_line,
                cwd=work_dir,
                env=env,
                creationflags=flags,
                close_fds=True,
            )
        except Exception as exc:
            return {"ok": False, "error": t_ui("err.restart_failed", err=exc)}

        def _close_later() -> None:
            time.sleep(0.35)
            try:
                if self.window:
                    self.window.destroy()
            except Exception:
                pass

        threading.Thread(target=_close_later, daemon=True).start()
        return {"ok": True}

    def rematch_unmatched_clothes(self) -> dict[str, Any]:
        if self.busy or self.makeup_busy or self.capture.is_running():
            return {"ok": False, "error": self._ui_text("当前正在进行录入或匹配任务，请稍后再试", "目前正在進行錄入或匹配任務，請稍後再試", "A capture or match task is currently running. Please try again later.", "スキャンまたは照合タスクが実行中です。しばらくしてから再試行してください。")}
        self.busy = True
        try:
            res = rematch_unmatched()
            if res.get("ok"):
                self.store.reload(force=True)
                self._push_stats()
            return res
        except Exception as exc:
            return {"ok": False, "error": t_ui("err.rematch_failed", err=exc)}
        finally:
            self.busy = False

    def rematch_unmatched_makeups(self) -> dict[str, Any]:
        if self.busy or self.makeup_busy or self.capture.is_running():
            return {"ok": False, "error": t_ui("err.busy_task")}
        self.makeup_busy = True
        try:
            res = rematch_unmatched_makeups()
            if res.get("ok"):
                self.makeup_store.reload(force=True)
                self._push_stats()
            return res
        except Exception as exc:
            return {"ok": False, "error": t_ui("err.mk_rematch_failed", err=exc)}
        finally:
            self.makeup_busy = False

    def reset_app_settings(self) -> dict[str, Any]:
        self.app_settings["substitute_count"] = DEFAULT_APP_SETTINGS["substitute_count"]
        self.app_settings["display_image_mode"] = DEFAULT_APP_SETTINGS["display_image_mode"]
        self.app_settings["icon_size"] = DEFAULT_APP_SETTINGS["icon_size"]
        self._save_app_settings_file()
        return self.get_app_settings()

    def reset_makeup_settings(self) -> dict[str, Any]:
        self.app_settings["makeup_substitute_count"] = DEFAULT_APP_SETTINGS["makeup_substitute_count"]
        self.app_settings["makeup_display_image_mode"] = DEFAULT_APP_SETTINGS["makeup_display_image_mode"]
        self._save_app_settings_file()
        return self.get_app_settings()

    def reset_match_weights(self) -> dict[str, Any]:
        self.app_settings["match_weights"] = dict(DEFAULT_MATCH_WEIGHTS)
        self._save_app_settings_file()
        return self.get_app_settings()

    def reset_makeup_match_weights(self) -> dict[str, Any]:
        self.app_settings["makeup_match_weights"] = dict(DEFAULT_MAKEUP_MATCH_WEIGHTS)
        self._save_app_settings_file()
        return self.get_app_settings()

    # ==================== 外观配置持久化 ====================
    def _load_appearance(self) -> dict[str, Any]:
        cfg = dict(DEFAULT_APPEARANCE)
        if APPEARANCE_CONFIG_PATH.exists():
            try:
                loaded = json.loads(APPEARANCE_CONFIG_PATH.read_text(encoding="utf-8"))
                if isinstance(loaded, dict):
                    cfg.update(loaded)
            except Exception:
                pass
        return cfg

    def _save_appearance_file(self) -> None:
        try:
            APPEARANCE_CONFIG_PATH.write_text(
                json.dumps(self.appearance, ensure_ascii=False, indent=2),
                encoding="utf-8",
            )
        except Exception:
            pass

    _CUSTOM_IMG_EXTS = {".png", ".jpg", ".jpeg", ".webp", ".gif", ".bmp"}

    @classmethod
    def _validate_custom_image_path(cls, raw: str) -> str:
        val = str(raw or "").strip()
        if not val:
            return ""
        try:
            root = ASSETS_DIR.resolve()
            cand = Path(val).resolve()
            if not cand.is_relative_to(root):
                return ""
            if cand.suffix.lower() not in cls._CUSTOM_IMG_EXTS:
                return ""
            if not cand.is_file():
                return ""
            return str(cand)
        except Exception:
            return ""

    def _get_custom_backdrop_path(self) -> str:
        return self._validate_custom_image_path(self.appearance.get("custom_image", ""))

    def _get_active_icon_ico_path(self) -> Path:
        raw_ci = str(self.appearance.get("custom_icon") or "").strip()
        if raw_ci:
            ci_p = Path(raw_ci)
            if ci_p.is_file():
                return ci_p
            if CUSTOM_APP_ICON_ICO.is_file():
                return CUSTOM_APP_ICON_ICO
        if DEFAULT_APP_ICON_ICO.is_file():
            return DEFAULT_APP_ICON_ICO
        return APP_ICON_ICO

    def _get_active_icon_png_path(self) -> str:
        if self.appearance.get("custom_icon") and CUSTOM_APP_ICON_PNG.exists():
            return str(CUSTOM_APP_ICON_PNG)
        if DEFAULT_APP_ICON_PNG.exists():
            return str(DEFAULT_APP_ICON_PNG)
        return str(APP_ICON_PNG) if APP_ICON_PNG.exists() else ""

    def _ensure_detail_image(self, item_id: str) -> Path | None:
        """仅返回本地已缓存的上身实拍图（不访问任何外部图床）。"""
        if not item_id or not item_id.isdigit():
            return None
        dst = IMAGES_DETAILS_DIR / f"{item_id}.webp"
        return dst if dst.is_file() else None

    def _ensure_makeup_detail_image(self, item_id: str) -> Path | None:
        """仅返回本地已缓存的妆容实拍图（不访问任何外部图床）。"""
        if not item_id or not item_id.isdigit():
            return None
        dst = IMAGES_MAKEUP_DETAILS_DIR / f"{item_id}.webp"
        return dst if dst.is_file() else None

    def _appearance_payload(self) -> dict[str, Any]:
        out = dict(self.appearance)
        cp = self._get_custom_backdrop_path()
        ts = int(time.time() * 1000)
        out["custom_image_url"] = f"/custom-backdrop?v={ts}" if cp else ""
        if out.get("preset") == "custom" and not cp:
            out["preset"] = "default"
        has_custom_icon = bool(self.appearance.get("custom_icon") and CUSTOM_APP_ICON_PNG.exists())
        out["is_custom_icon"] = has_custom_icon
        out["active_icon_url"] = f"/active-app-icon?v={ts}"
        return out

    # ==================== 前端 JS 推送辅助 ====================
    def _eval_js(self, code: str) -> None:
        w = self.window
        if w is None:
            return
        try:
            w.evaluate_js(code)
        except Exception:
            pass

    def _push_progress(self, pct: float, text: str, busy: bool | None = None) -> None:
        busy_arg = "undefined" if busy is None else ("true" if busy else "false")
        self._eval_js(f"window.__nikki_on_progress && window.__nikki_on_progress({pct:.2f}, {json.dumps(text)}, {busy_arg});")

    def _push_makeup_progress(self, pct: float, text: str, busy: bool | None = None) -> None:
        busy_arg = "undefined" if busy is None else ("true" if busy else "false")
        self._eval_js(f"window.__nikki_on_makeup_progress && window.__nikki_on_makeup_progress({pct:.2f}, {json.dumps(text)}, {busy_arg});")

    def _push_stats(self) -> None:
        s = self.get_stats()
        self._eval_js(f"window.__nikki_on_stats && window.__nikki_on_stats({json.dumps(s, ensure_ascii=False)});")

    def _push_toast(self, msg: str) -> None:
        self._eval_js(f"window.__nikki_on_toast && window.__nikki_on_toast({json.dumps(msg, ensure_ascii=False)});")

    # ==================== 暴露给 WebView 的 API ====================
    def get_appearance(self) -> dict[str, Any]:
        return self._appearance_payload()

    @staticmethod
    def _read_service_text(path: Path) -> str:
        if not path.is_file():
            return ""
        raw = path.read_bytes()
        for enc in ("utf-8-sig", "utf-8", "gbk"):
            try:
                return raw.decode(enc)
            except UnicodeDecodeError:
                continue
        return raw.decode("utf-8", errors="replace")

    def get_service_content(self) -> dict[str, Any]:
        """读取「服务」页面的教程图片列表、隐私政策、注意事项与 5 个联系方式框。"""
        import re as _re

        def _nat_key(p: Path) -> list[Any]:
            return [int(tok) if tok.isdigit() else tok.lower() for tok in _re.split(r"(\d+)", p.name)]

        img_exts = {".png", ".jpg", ".jpeg", ".webp", ".gif", ".bmp"}
        tutorials: list[dict[str, str]] = []
        if SERVICE_TUTORIAL_DIR.is_dir():
            files = [
                f for f in SERVICE_TUTORIAL_DIR.iterdir()
                if f.is_file() and f.suffix.lower() in img_exts
            ]
            files.sort(key=_nat_key)
            for f in files:
                try:
                    mtime = int(f.stat().st_mtime)
                except OSError:
                    mtime = 0
                tutorials.append({
                    "name": f.name,
                    "url": f"/service/tutorial/{quote(f.name)}?t={mtime}",
                })

        ui_lang = normalize_lang_code(self.app_settings.get("ui_language"), "zh")

        def _pick_service_path(base_path: Path) -> Path:
            if ui_lang != "zh":
                cand = base_path.with_name(f"{base_path.stem}_{ui_lang}{base_path.suffix}")
                if cand.is_file():
                    return cand
                cand_en = base_path.with_name(f"{base_path.stem}_en{base_path.suffix}")
                if cand_en.is_file():
                    return cand_en
            return base_path

        privacy_text = self._read_service_text(_pick_service_path(SERVICE_PRIVACY_TXT)).strip()
        notice_text = self._read_service_text(_pick_service_path(SERVICE_NOTICE_TXT)).strip()
        changelog_text = self._read_service_text(_pick_service_path(SERVICE_CHANGELOG_TXT)).strip()
        changelog_history_text = self._read_service_text(_pick_service_path(SERVICE_CHANGELOG_HISTORY_TXT)).strip()

        _contact_title_map: dict[str, dict[str, str]] = {
            "tw": {"小红书": "小紅書", "邮箱": "信箱", "github": "GitHub", "x": "X"},
            "en": {"小红书": "Xiaohongshu (RedNote)", "邮箱": "Email", "github": "GitHub", "x": "X"},
            "ja": {"小红书": "Xiaohongshu", "邮箱": "メール", "github": "GitHub", "x": "X"},
        }
        title_map = _contact_title_map.get(ui_lang, {})
        _fallback_title = {"zh": "联系方式", "tw": "聯絡方式", "en": "Contact", "ja": "連絡先"}.get(ui_lang, "Contact")

        contacts: list[dict[str, Any]] = []
        for idx in range(1, 5):
            cpath = SERVICE_CONTACTS_DIR / f"contact_{idx}.txt"
            if not cpath.is_file():
                continue
            raw_txt = self._read_service_text(cpath)
            if not raw_txt.strip():
                continue
            lines = raw_txt.splitlines()
            raw_title = lines[0].strip() if lines and lines[0].strip() else ""
            title = title_map.get(raw_title.lower(), title_map.get(raw_title, raw_title)) if raw_title else f"{_fallback_title} {idx}"
            body = "\n".join(lines[1:]).strip() if len(lines) > 1 else ""
            if not title and not body:
                continue
            contacts.append({
                "index": idx,
                "title": title,
                "body": body,
                "file": f"service/contacts/contact_{idx}.txt",
            })

        guide_img_url = ""
        guide_path = SERVICE_TUTORIAL_DIR / "box_guide.png"
        if guide_path.is_file():
            try:
                gmtime = int(guide_path.stat().st_mtime)
            except OSError:
                gmtime = 0
            guide_img_url = f"/service/tutorial/box_guide.png?t={gmtime}"

        def _read_root_doc(filename: str) -> str:
            for base in (ROOT_DIR, ROOT_DIR.parent, ROOT_DIR.parent.parent):
                cand = base / filename
                if cand.is_file():
                    return self._read_service_text(cand).strip()
            return ""

        license_text = _read_root_doc("LICENSE")
        third_party_text = _read_root_doc("THIRD_PARTY_NOTICES.md")

        return {
            "app_version": APP_VERSION,
            "tutorials": tutorials,
            "tutorial_guide_img": guide_img_url,
            "privacy": privacy_text,
            "notice": notice_text,
            "changelog": changelog_text,
            "changelog_history": changelog_history_text,
            "license": license_text,
            "third_party_notices": third_party_text,
            "contacts": contacts,
        }

    def _resolve_overlay_theme(self) -> str:
        preset = str(self.appearance.get("preset", "atelier"))
        if preset in ("atelier", "starlight", "wishing", "velvet"):
            return preset
        return "starlight" if self.appearance.get("surface_mode") == "dark" else "atelier"

    def _apply_main_window_chrome(self) -> None:
        """同步 Windows 11 主窗口原生标题栏配色与自定义图标，彻底告别默认白栏/叶子图标。"""
        try:
            pal = OVERLAY_THEMES.get(self._resolve_overlay_theme(), OVERLAY_THEMES["atelier"])
            user32 = ctypes.windll.user32
            dwmapi = ctypes.windll.dwmapi
            hwnd = user32.FindWindowW(None, "NIKKI++")
            if not hwnd:
                return
            c_bg = ctypes.c_int(_hex_to_colorref(pal["bg"]))
            c_txt = ctypes.c_int(_hex_to_colorref(pal["text"]))
            c_bd = ctypes.c_int(_hex_to_colorref(pal["border"]))
            dwmapi.DwmSetWindowAttribute(hwnd, 35, ctypes.byref(c_bg), 4)
            dwmapi.DwmSetWindowAttribute(hwnd, 36, ctypes.byref(c_txt), 4)
            dwmapi.DwmSetWindowAttribute(hwnd, 34, ctypes.byref(c_bd), 4)
            active_ico = self._get_active_icon_ico_path()
            if active_ico.exists():
                hicon = user32.LoadImageW(0, str(active_ico), 1, 0, 0, 0x00000010 | 0x00000040)
                if hicon:
                    user32.SendMessageW(hwnd, 0x0080, 0, hicon)  # ICON_SMALL
                    user32.SendMessageW(hwnd, 0x0080, 1, hicon)  # ICON_BIG
        except Exception:
            pass

    def save_appearance(self, cfg: dict[str, Any]) -> dict[str, Any]:
        if isinstance(cfg, dict):
            for k in (
                "preset", "surface_mode", "custom_image", "bg_opacity", "bg_blur",
                "card_alpha", "fit_mode", "pet_scale", "anim_intensity", "anim_fps",
            ):
                if k in cfg:
                    if k == "custom_image":
                        raw_ci = str(cfg[k] or "").strip()
                        validated = self._validate_custom_image_path(raw_ci)
                        if raw_ci and not validated:
                            continue
                        self.appearance[k] = validated
                    else:
                        self.appearance[k] = cfg[k]
            self._save_appearance_file()
            self.overlay.apply_visual(self._resolve_overlay_theme(), self.appearance)
            self._apply_main_window_chrome()
        return self._appearance_payload()

    def reset_appearance(self) -> dict[str, Any]:
        self.appearance = dict(DEFAULT_APPEARANCE)
        self._save_appearance_file()
        self.overlay.apply_visual(self._resolve_overlay_theme(), self.appearance)
        self._apply_main_window_chrome()
        return self._appearance_payload()

    def pick_backdrop_image(self) -> dict[str, Any]:
        if self.window is None:
            return {"ok": False}
        dialog_type = getattr(webview, "FileDialog", None)
        open_mode = dialog_type.OPEN if dialog_type is not None else webview.OPEN_DIALOG
        files = self.window.create_file_dialog(
            open_mode,
            allow_multiple=False,
            file_types=(
                self._ui_text("图片文件 (*.png;*.jpg;*.jpeg;*.webp;*.bmp)", "圖片檔案 (*.png;*.jpg;*.jpeg;*.webp;*.bmp)", "Image Files (*.png;*.jpg;*.jpeg;*.webp;*.bmp)", "画像ファイル (*.png;*.jpg;*.jpeg;*.webp;*.bmp)"),
                self._ui_text("所有文件 (*.*)", "所有檔案 (*.*)", "All Files (*.*)", "すべてのファイル (*.*)"),
            ),
        )
        if not files:
            return {"ok": False}
        src = Path(files[0])
        if not src.exists():
            return {"ok": False}
        ext = src.suffix.lower() or ".png"
        if ext not in self._CUSTOM_IMG_EXTS:
            return {"ok": False, "error": "Unsupported image format"}
        ASSETS_DIR.mkdir(parents=True, exist_ok=True)
        dst = ASSETS_DIR / f"custom_backdrop{ext}"
        try:
            shutil.copy2(src, dst)
        except Exception:
            return {"ok": False, "error": "Failed to copy backdrop image"}
        validated = self._validate_custom_image_path(str(dst))
        if not validated:
            return {"ok": False, "error": "Invalid backdrop image path"}
        self.appearance["custom_image"] = validated
        self.appearance["preset"] = "custom"
        self._save_appearance_file()
        return {"ok": True, "appearance": self._appearance_payload()}

    @staticmethod
    def _build_rounded_icon_pair(src_path: Path, dst_png: Path, dst_ico: Path) -> None:
        """将任意本地图片居中裁方并应用平滑圆角，同时输出 256px PNG 与多尺寸 Windows ICO。"""
        with Image.open(src_path) as raw_im:
            if raw_im.width * raw_im.height > 40_000_000:
                raise ValueError("Image resolution exceeds limit")
            im = raw_im.convert("RGBA")
        w, h = im.size
        s = min(w, h)
        im = im.crop(((w - s) // 2, (h - s) // 2, (w + s) // 2, (h + s) // 2)).resize(
            (512, 512), Image.Resampling.LANCZOS
        )
        mask = Image.new("L", (2048, 2048), 0)
        draw = ImageDraw.Draw(mask)
        draw.rounded_rectangle([0, 0, 2047, 2047], radius=450, fill=255)
        mask = mask.resize((512, 512), Image.Resampling.LANCZOS)
        a_final = ImageChops.darker(im.getchannel("A"), mask)
        im.putalpha(a_final)
        im256 = im.resize((256, 256), Image.Resampling.LANCZOS)
        dst_png.parent.mkdir(parents=True, exist_ok=True)
        im256.save(dst_png, format="PNG")
        im256.save(
            dst_ico,
            format="ICO",
            sizes=[(16, 16), (24, 24), (32, 32), (48, 48), (64, 64), (128, 128), (256, 256)],
        )

    @staticmethod
    def _refresh_shell_icon_cache(lnk_path: Path | None = None) -> None:
        try:
            shell32 = ctypes.windll.shell32
            if lnk_path is not None:
                shell32.SHChangeNotify(0x00002000, 0x0005, str(lnk_path), None)  # SHCNE_UPDATEITEM | SHCNF_PATHW
            shell32.SHChangeNotify(0x08000000, 0x0000, None, None)  # SHCNE_ASSOCCHANGED
        except Exception:
            pass

    @staticmethod
    def _get_real_desktop_dir() -> Path:
        try:
            buf = ctypes.create_unicode_buffer(260)
            # CSIDL_DESKTOPDIRECTORY = 0x0010 (handles OneDrive / redirected Desktop)
            hr = ctypes.windll.shell32.SHGetFolderPathW(0, 0x0010, 0, 0, buf)
            if hr == 0 and buf.value:
                p = Path(buf.value)
                if p.is_dir():
                    return p
        except Exception:
            pass
        return Path.home() / "Desktop"

    def _update_lnk_icon(self, lnk_path: Path, ico_path: Path, create_if_missing: bool = False) -> tuple[bool, str]:
        import base64
        if not lnk_path.exists() and not create_if_missing:
            return False, self._ui_text("未找到目标快捷方式", "未找到目標捷徑", "Shortcut not found", "ショートカットが見つかりません")
        exe_target = ROOT_DIR / "NIKKI++.exe"
        if not exe_target.is_file():
            exe_target = Path(sys.executable).resolve()
        lnk_esc = str(lnk_path).replace("'", "''")
        ico_esc = str(ico_path).replace("'", "''")
        exe_esc = str(exe_target).replace("'", "''")
        wd_esc = str(ROOT_DIR).replace("'", "''")
        ps_lines = [
            "$ErrorActionPreference = 'Stop'",
            "$ws = New-Object -ComObject WScript.Shell",
            f"$sc = $ws.CreateShortcut('{lnk_esc}')",
        ]
        if create_if_missing:
            ps_lines.append(f"if (-not $sc.TargetPath) {{ $sc.TargetPath = '{exe_esc}'; $sc.WorkingDirectory = '{wd_esc}'; $sc.Description = 'NIKKI++' }}")
        ps_lines.append(f"$sc.IconLocation = '{ico_esc},0'")
        ps_lines.append("$sc.Save()")
        ps_script = "; ".join(ps_lines)
        encoded = base64.b64encode(ps_script.encode("utf-16-le")).decode("ascii")
        try:
            res = subprocess.run(
                ["powershell", "-NoProfile", "-ExecutionPolicy", "Bypass", "-EncodedCommand", encoded],
                capture_output=True,
                text=True,
                timeout=15,
                creationflags=0x08000000,  # CREATE_NO_WINDOW
            )
            if res.returncode != 0:
                err_msg = (res.stderr or res.stdout or "修改快捷方式失败").strip()
                return False, err_msg
            if not lnk_path.is_file():
                return False, self._ui_text("快捷方式文件未能生成", "捷徑檔案未能建立", "Shortcut file was not created", "ショートカットを作成できませんでした")
            self._refresh_shell_icon_cache(lnk_path)
            return True, str(lnk_path)
        except Exception as exc:
            return False, str(exc)

    def _find_desktop_shortcut(self) -> Path:
        desktop = self._get_real_desktop_dir()
        for name in ("NIKKI++.lnk", "NIKKI++ - 快捷方式.lnk"):
            p = desktop / name
            if p.exists():
                return p
        return desktop / "NIKKI++.lnk"

    def pick_custom_icon(self) -> dict[str, Any]:
        if self.window is None:
            return {"ok": False}
        dialog_type = getattr(webview, "FileDialog", None)
        open_mode = dialog_type.OPEN if dialog_type is not None else webview.OPEN_DIALOG
        files = self.window.create_file_dialog(
            open_mode,
            allow_multiple=False,
            file_types=(
                self._ui_text("图标/图片 (*.png;*.jpg;*.jpeg;*.webp;*.bmp;*.ico)", "圖示/圖片 (*.png;*.jpg;*.jpeg;*.webp;*.bmp;*.ico)", "Icon / Image (*.png;*.jpg;*.jpeg;*.webp;*.bmp;*.ico)", "アイコン/画像 (*.png;*.jpg;*.jpeg;*.webp;*.bmp;*.ico)"),
                self._ui_text("所有文件 (*.*)", "所有檔案 (*.*)", "All Files (*.*)", "すべてのファイル (*.*)"),
            ),
        )
        if not files:
            return {"ok": False}
        src = Path(files[0])
        if not src.exists():
            return {"ok": False, "error": self._ui_text("所选文件不存在", "所選檔案不存在", "Selected file does not exist", "選択したファイルが存在しません")}
        try:
            ts_ms = int(time.time() * 1000)
            versioned_ico = ASSETS_DIR / f"custom_app_icon_{ts_ms}.ico"
            self._build_rounded_icon_pair(src, CUSTOM_APP_ICON_PNG, versioned_ico)
            try:
                shutil.copy2(versioned_ico, CUSTOM_APP_ICON_ICO)
            except Exception:
                pass
            # Clean up older versioned custom icons
            for old_ico in ASSETS_DIR.glob("custom_app_icon_*.ico"):
                if old_ico != versioned_ico:
                    try:
                        old_ico.unlink(missing_ok=True)
                    except OSError:
                        pass
            self.appearance["custom_icon"] = str(versioned_ico)
            self._save_appearance_file()
            self._apply_main_window_chrome()
            desk_lnk = self._find_desktop_shortcut()
            synced_desk = False
            if desk_lnk.exists():
                synced_desk, _ = self._update_lnk_icon(desk_lnk, versioned_ico, create_if_missing=False)
            return {
                "ok": True,
                "synced_desktop": synced_desk,
                "appearance": self._appearance_payload(),
            }
        except Exception:
            return {"ok": False, "error": self._ui_text("生成圆角图标失败", "產生圓角圖示失敗", "Failed to create rounded icon", "アイコン生成に失敗しました")}

    def _get_ui_lang(self) -> str:
        raw_lang = (getattr(self, "app_settings", None) or {}).get("ui_language") or get_active_ui_lang()
        return normalize_lang_code(raw_lang, "zh")

    def _ui_text(self, zh: str, tw: str, en: str, ja: str) -> str:
        return _core_ui_text(zh, tw, en, ja, lang=self._get_ui_lang())

    def reset_custom_icon(self) -> dict[str, Any]:
        self.appearance["custom_icon"] = ""
        self._save_appearance_file()
        self._apply_main_window_chrome()
        desk_lnk = self._find_desktop_shortcut()
        synced_desk = False
        if desk_lnk.exists():
            synced_desk, _ = self._update_lnk_icon(desk_lnk, self._get_active_icon_ico_path(), create_if_missing=False)
        return {
            "ok": True,
            "synced_desktop": synced_desk,
            "appearance": self._appearance_payload(),
        }

    def create_desktop_shortcut(self) -> dict[str, Any]:
        ico = self._get_active_icon_ico_path()
        if not ico.exists():
            return {"ok": False, "error": self._ui_text("当前图标文件不存在", "目前圖示檔案不存在", "Active icon file not found", "アイコンファイルが見つかりません")}
        desk_lnk = self._find_desktop_shortcut()
        existed = desk_lnk.exists()
        ok, info = self._update_lnk_icon(desk_lnk, ico, create_if_missing=True)
        return {
            "ok": ok,
            "created": not existed,
            "path": info if ok else "",
            "error": "" if ok else info,
        }

    def apply_icon_to_shortcut(self, mode: str = "desktop") -> dict[str, Any]:
        return self.create_desktop_shortcut()

    def get_stats(self) -> dict[str, Any]:
        clothes_cnt = clothes_glow_lib = clothes_evo_lib = clothes_total_lib = suits_cnt = palettes_cnt = 0
        if META_JSON.exists():
            try:
                c = json.loads(META_JSON.read_text(encoding="utf-8")).get("counts", {})
                clothes_cnt = c.get("clothes", 0)
                clothes_glow_lib = c.get("glow_up_variants", 0)
                clothes_evo_lib = c.get("evolution_variants", 0)
                clothes_total_lib = c.get("icon_index_entries", clothes_cnt + clothes_glow_lib + clothes_evo_lib)
                suits_cnt = c.get("suits", 0)
                palettes_cnt = c.get("palettes", 0)
            except Exception:
                pass
        icon_cnt = len(list_image_stems("clothes"))

        ap = get_account_paths()
        my_base = my_glow = my_evo = my_total_bg = my_variants = my_unmatched = 0
        latest_cap = self._ui_text("暂无", "暫無", "None", "なし")
        captures_count = 0
        if ap.captures_dir.exists():
            cdirs = sorted([d for d in ap.captures_dir.iterdir() if d.is_dir()])
            captures_count = len(cdirs)
            if cdirs:
                latest_cap = cdirs[-1].name

        if ap.my_wardrobe_json.exists():
            try:
                mj = json.loads(ap.my_wardrobe_json.read_text(encoding="utf-8"))
                w_list = mj.get("wardrobe", [])
                my_base = len(w_list) if w_list else mj.get("matched_clothes_count", 0)
                my_glow = mj.get("glowed_up_count", 0)
                my_total_bg = mj.get("base_plus_glow_count", my_base + my_glow)
                if w_list:
                    my_variants = sum(
                        len(x.get("owned_icon_ids", []))
                        if isinstance(x.get("owned_icon_ids"), list) and len(x.get("owned_icon_ids")) > 0
                        else (1 + (1 if x.get("glowed_up") else 0) + int(x.get("evolution_stage", 0) or 0))
                        for x in w_list
                    )
                else:
                    my_variants = mj.get("matched_variants_total_count", my_total_bg)
                my_evo = max(0, my_variants - my_base - my_glow)
                my_unmatched = mj.get("unmatched_count", 0)
            except Exception:
                pass

        # 独立妆容统计（绝不杂糅到服装中）
        mk_lib_total = mk_sets_cnt = 0
        if MAKEUP_META_JSON.exists():
            try:
                mc = json.loads(MAKEUP_META_JSON.read_text(encoding="utf-8")).get("counts", {})
                mk_lib_total = mc.get("total_pieces", 0)
                mk_sets_cnt = mc.get("sets", 0)
            except Exception:
                pass
        mk_my_total = mk_unmatched = 0
        mk_latest_cap = self._ui_text("暂无", "暫無", "None", "なし")
        mk_captures_count = 0
        if ap.captures_makeup_dir.exists():
            mdirs = sorted([d for d in ap.captures_makeup_dir.iterdir() if d.is_dir()])
            mk_captures_count = len(mdirs)
            if mdirs:
                mk_latest_cap = mdirs[-1].name
        if ap.my_makeups_json.exists():
            try:
                mmj = json.loads(ap.my_makeups_json.read_text(encoding="utf-8"))
                mk_my_total = mmj.get("matched_makeups_count", 0)
                mk_unmatched = mmj.get("unmatched_count", 0)
            except Exception:
                pass

        return {
            "clothes_cnt": clothes_cnt,
            "clothes_glow_lib": clothes_glow_lib,
            "clothes_evo_lib": clothes_evo_lib,
            "clothes_total_lib": clothes_total_lib,
            "suits_cnt": suits_cnt,
            "palettes_cnt": palettes_cnt,
            "icon_cnt": icon_cnt,
            "my_base": my_base,
            "my_glow": my_glow,
            "my_evo": my_evo,
            "my_total_bg": my_total_bg,
            "my_variants": my_variants,
            "my_unmatched": my_unmatched,
            "latest_cap": latest_cap,
            "captures_count": captures_count,
            "mk_lib_total": mk_lib_total,
            "mk_sets_cnt": mk_sets_cnt,
            "mk_my_total": mk_my_total,
            "mk_unmatched": mk_unmatched,
            "mk_latest_cap": mk_latest_cap,
            "mk_captures_count": mk_captures_count,
            "game_grand_total": my_variants + mk_my_total,
            "game_lib_grand_total": clothes_total_lib + mk_lib_total,
        }

    def get_makeup_filter_options(self) -> dict[str, Any]:
        return {
            "categories": ["全部"] + list(MAKEUP_CATS),
            "rarities": ["全部星级", "星冕", "5星", "4星", "3星"],
            "styles": ["全部风格", "典雅", "清新", "甜美", "性感", "帅气"],
            "source_groups": list(SOURCE_GROUP_OPTIONS),
        }

    @staticmethod
    def _clamp_paging(params: dict[str, Any], default_size: int = 36) -> tuple[int, int]:
        try:
            page = int(params.get("page", 0) or 0)
        except (TypeError, ValueError):
            page = 0
        try:
            page_size = int(params.get("page_size", default_size) or default_size)
        except (TypeError, ValueError):
            page_size = default_size
        return max(0, page), max(1, min(120, page_size))

    def query_makeup_gallery(self, params: dict[str, Any]) -> dict[str, Any]:
        page, page_size = self._clamp_paging(params or {})
        return self.makeup_store.query(
            source=params.get("source", "my"),
            cat=params.get("cat", "全部"),
            rarity=params.get("rarity", "全部星级"),
            style=params.get("style", "全部风格"),
            search=params.get("search", ""),
            page=page,
            page_size=page_size,
            force=bool(params.get("force", False)),
            rarities=params.get("rarities"),
            styles=params.get("styles"),
            user_meta=self.warehouse_store.get_user_meta(),
            source_groups=params.get("source_groups"),
            item_lang=self.effective_item_lang(),
        )

    def get_makeup_detail(self, mid: str) -> dict[str, Any] | None:
        d = self.makeup_store.get_detail(mid, item_lang=self.effective_item_lang())
        if not d:
            return None
        loc = get_item_locale_manager()
        lang = self.effective_item_lang()
        loc_name = loc.makeup_name(mid, lang, d.get("name", ""))
        d["name"] = loc_name
        if d.get("set_id"):
            d["set_name"] = loc.makeup_name(d["set_id"], lang, d.get("set_name", ""))
        if d.get("category_name"):
            d["category_label"] = loc.category_name(d["category_name"], lang)
        if d.get("style_zh"):
            d["style_label"] = loc.style_name(d["style_zh"], lang)
        meta = self.warehouse_store.get_user_meta()
        cname = str(((meta.get("custom_names") or {}).get("makeup") or {}).get(str(mid)) or "")
        favs = set((meta.get("favorites") or {}).get("makeup") or [])
        d["custom_name"] = cname
        d["display_name"] = cname or loc_name
        d["favorited"] = str(mid) in favs
        return d

    def get_makeup_unmatched_detail(self, uid: str) -> dict[str, Any] | None:
        return self.makeup_store.get_unmatched_detail(uid, item_lang=self.effective_item_lang())

    # ==================== 云端平替、随机搭配与仓库 API ====================
    def _resolve_cloud_item_images(self, item_id: str, icon_rel: str = "", detail_rel: str = "") -> tuple[str, str]:
        iid = str(item_id or "").strip()
        thumb_url = ""
        detail_url = ""
        if iid:
            fname = f"{iid}.webp"
            if (IMAGES_CLOTHES_DIR / fname).is_file() or has_image("clothes", fname):
                thumb_url = f"/images/clothes/{fname}"
            if (IMAGES_DETAILS_DIR / fname).is_file() or has_image("details", fname):
                detail_url = f"/images/details/{fname}"
        if not thumb_url and icon_rel:
            ir = str(icon_rel).strip()
            if ir.startswith("/icon/") and ".." not in ir:
                thumb_url = f"/cloud-img{ir}"
        if not detail_url and detail_rel:
            dr = str(detail_rel).strip()
            if dr.startswith("/detail/") and ".." not in dr:
                detail_url = f"/cloud-img{dr}"
        return thumb_url, detail_url

    def _enrich_cloud_part(
        self,
        raw: dict[str, Any],
        loc: Any,
        lang: str,
        cn_cloth: dict[str, str],
        owned_ids: set[str],
    ) -> dict[str, Any]:
        item = dict(raw)
        iid = str(item.get("id") or "").strip()
        orig_name = str(item.get("name") or "") if item.get("name") is not None else ""
        if iid and item.get("status") != "unknown":
            custom_n = str(cn_cloth.get(iid) or "").strip()
            if custom_n:
                item["name"] = custom_n
            else:
                item["name"] = loc.item_name(iid, lang, orig_name or iid)
            item["owned"] = iid in owned_ids
        cat_raw = str(item.get("cat") or "") if item.get("cat") is not None else ""
        if cat_raw:
            item["cat_label"] = loc.category_name(cat_raw, lang)
        slot_raw = str(item.get("slot") or "") if item.get("slot") is not None else ""
        if slot_raw:
            item["slot_label"] = loc.category_name(slot_raw, lang)
        suit_raw = str(item.get("suit") or "") if item.get("suit") is not None else ""
        if suit_raw and iid:
            full = self.store.all_by_id.get(iid)
            suit_obj = full.get("suit") if isinstance(full, dict) else None
            if isinstance(suit_obj, dict) and suit_obj.get("id"):
                item["suit_label"] = loc.suit_name(suit_obj["id"], lang, suit_raw)
            else:
                item["suit_label"] = suit_raw
        elif suit_raw:
            item["suit_label"] = suit_raw
        style_raw = str(item.get("style") or "") if item.get("style") is not None else ""
        if style_raw:
            item["style_label"] = loc.style_name(style_raw, lang)
        rarity_val = item.get("rarity")
        if rarity_val is not None:
            item["rarity_label"] = loc.rarity_label(rarity_val, lang) or str(rarity_val)
        thumb_url, detail_url = self._resolve_cloud_item_images(
            iid,
            str(item.get("icon") or ""),
            str(item.get("detail") or ""),
        )
        item["thumb_url"] = thumb_url
        item["detail_url"] = detail_url
        if isinstance(item.get("alternatives"), list):
            new_alts = []
            for alt in item["alternatives"]:
                if isinstance(alt, dict):
                    new_alts.append(self._enrich_cloud_part(alt, loc, lang, cn_cloth, owned_ids))
                elif isinstance(alt, str):
                    new_alts.append(alt)
            item["alternatives"] = new_alts
        return item

    def _ensure_cloud_uid(self) -> str:
        uid = str(self.app_settings.get("cloud_uid") or "").strip()
        if not uid:
            uid = f"nk_{secrets.token_hex(12)}"
            self.app_settings["cloud_uid"] = uid
            self._save_app_settings_file()
        return uid

    def _check_wardrobe_cloud_gate(self) -> dict[str, Any] | None:
        if not bool(self.app_settings.get("cloud_wardrobe_upload_enabled", True)):
            return {
                "ok": False,
                "error_kind": "upload_disabled",
                "error": t_ui("cloud.err_upload_disabled"),
            }
        if not bool(self.app_settings.get("cloud_wardrobe_consent_accepted", False)):
            return {
                "ok": False,
                "error_kind": "consent_required",
                "error": t_ui("cloud.consent_required"),
            }
        return None

    def cloud_find_alternatives(self, payload: dict[str, Any]) -> dict[str, Any]:
        try:
            if not isinstance(payload, dict):
                return {"ok": False, "error_kind": "bad_request", "error": t_ui("err.invalid_params")}
            scope = str(payload.get("scope") or "total").strip().lower()
            if scope not in ("wardrobe", "total"):
                return {"ok": False, "error_kind": "bad_request", "error": t_ui("cloud.err_invalid_scope")}

            raw_text = str(payload.get("raw_text") or payload.get("code") or "").strip()
            extracted_code = extract_share_code(raw_text) or ""
            raw_ids = payload.get("outfit_ids")
            outfit_ids = [str(x).strip() for x in raw_ids if str(x).strip()] if isinstance(raw_ids, list) else []

            try:
                default_top_n = max(1, min(36, int(self.app_settings.get("substitute_count") or 10)))
                top_n = max(1, min(36, int(payload.get("top_n") or default_top_n)))
            except (TypeError, ValueError):
                top_n = 10
            try:
                default_mk_top_n = max(1, min(7, int(self.app_settings.get("makeup_substitute_count") or 3)))
                makeup_top_n = max(1, min(7, int(payload.get("makeup_top_n") or default_mk_top_n)))
            except (TypeError, ValueError):
                makeup_top_n = 3

            self.store.reload(force=False)
            owned_ids = set(self.store.my_by_id.keys())
            wardrobe_ids: list[str] | None = None
            if scope == "wardrobe":
                gate_err = self._check_wardrobe_cloud_gate()
                if gate_err is not None:
                    return gate_err
                wardrobe_ids = sorted(owned_ids)
                if not wardrobe_ids:
                    return {
                        "ok": False,
                        "error_kind": "missing_wardrobe",
                        "error": t_ui("cloud.err_need_wardrobe"),
                    }

            if not extracted_code and not outfit_ids:
                return {
                    "ok": False,
                    "error_kind": "bad_request",
                    "error": t_ui("cloud.err_need_code"),
                }

            mw = self._normalize_weight_dict(self.app_settings.get("match_weights"), DEFAULT_MATCH_WEIGHTS)
            mkw = self._normalize_weight_dict(self.app_settings.get("makeup_match_weights"), DEFAULT_MAKEUP_MATCH_WEIGHTS)
            res = request_alternative(
                scope=scope,
                code=raw_text if extracted_code else "",
                outfit_ids=outfit_ids if not extracted_code else None,
                wardrobe_ids=wardrobe_ids,
                top_n=top_n,
                makeup_top_n=makeup_top_n,
                weights=mw,
                makeup_weights=mkw,
            )
            if not res.get("ok"):
                return res

            loc = get_item_locale_manager()
            lang = self.effective_item_lang()
            cn_cloth = (self.warehouse_store.get_user_meta().get("custom_names") or {}).get("cloth") or {}
            enriched_items = [
                self._enrich_cloud_part(it, loc, lang, cn_cloth, owned_ids)
                for it in (res.get("items") or [])
                if isinstance(it, dict)
            ]
            suggested_title = extracted_code
            for it in enriched_items:
                if it.get("status") != "unknown" and it.get("suit_label"):
                    suggested_title = str(it["suit_label"])
                    break
            if not suggested_title or suggested_title == extracted_code:
                for it in enriched_items:
                    if it.get("status") != "unknown" and it.get("name"):
                        suggested_title = str(it["name"])
                        break
            saved_rec = self.warehouse_store.get_outfit_code(extracted_code) if extracted_code else None
            raw_code_server = str(res.get("code_server") or "").strip().lower()
            code_server = raw_code_server if raw_code_server in VALID_REGIONS else ""
            account_region = str(get_active_account_region() or "cn").strip().lower()
            if account_region not in VALID_REGIONS:
                account_region = "cn"
            is_cross_region = bool(code_server and code_server != account_region)
            return {
                **res,
                "code": extracted_code,
                "code_server": code_server,
                "account_region": account_region,
                "is_cross_region": is_cross_region,
                "suggested_title": suggested_title or extracted_code,
                "items": enriched_items,
                "saved_in_warehouse": saved_rec is not None,
                "saved_record": saved_rec,
            }
        except Exception as exc:
            return {"ok": False, "error_kind": "server_error", "error": str(exc)}

    def cloud_random_outfit(self, payload: dict[str, Any]) -> dict[str, Any]:
        try:
            if not isinstance(payload, dict):
                return {"ok": False, "error_kind": "bad_request", "error": t_ui("err.invalid_params")}
            scope = str(payload.get("scope") or "total").strip().lower()
            if scope not in ("wardrobe", "total"):
                return {"ok": False, "error_kind": "bad_request", "error": t_ui("cloud.err_invalid_scope")}
            prompt_text = str(payload.get("text") or "").strip()
            seed = payload.get("seed")
            raw_ex = payload.get("exclude_ids")
            exclude_ids = [str(x).strip() for x in raw_ex if str(x).strip()] if isinstance(raw_ex, list) else []

            self.store.reload(force=False)
            owned_ids = set(self.store.my_by_id.keys())
            wardrobe_ids: list[str] | None = None
            if scope == "wardrobe":
                gate_err = self._check_wardrobe_cloud_gate()
                if gate_err is not None:
                    return gate_err
                wardrobe_ids = sorted(owned_ids)
                if not wardrobe_ids:
                    return {
                        "ok": False,
                        "error_kind": "missing_wardrobe",
                        "error": t_ui("cloud.err_need_wardrobe"),
                    }

            uid = self._ensure_cloud_uid()
            mw = self._normalize_weight_dict(self.app_settings.get("match_weights"), DEFAULT_MATCH_WEIGHTS)
            outfit_weights: dict[str, float] | None = None
            if mw["tag"] > 0 or mw["coord"] > 0:
                outfit_weights = {
                    "tag": round(min(3.0, mw["tag"] / 55.0), 3),
                    "coord": round(min(3.0, mw["coord"] / 30.0), 3),
                }
            res = request_outfit(
                text=prompt_text,
                scope=scope,
                uid=uid,
                wardrobe_ids=wardrobe_ids,
                seed=int(seed) if seed is not None else None,
                exclude_ids=exclude_ids or None,
                weights=outfit_weights,
            )
            if not res.get("ok"):
                return res

            loc = get_item_locale_manager()
            lang = self.effective_item_lang()
            cn_cloth = (self.warehouse_store.get_user_meta().get("custom_names") or {}).get("cloth") or {}

            enriched_outfit = [
                self._enrich_cloud_part(it, loc, lang, cn_cloth, owned_ids)
                for it in (res.get("outfit") or [])
                if isinstance(it, dict)
            ]
            enriched_fillers = [
                self._enrich_cloud_part({**it, "filler": True}, loc, lang, cn_cloth, owned_ids)
                for it in (res.get("total_fillers") or [])
                if isinstance(it, dict)
            ]
            enriched_pools: dict[str, list[dict[str, Any]]] = {}
            for slot_k, pool_arr in (res.get("pools") or {}).items():
                if isinstance(pool_arr, list):
                    enriched_pools[str(slot_k)] = [
                        self._enrich_cloud_part(it, loc, lang, cn_cloth, owned_ids)
                        for it in pool_arr
                        if isinstance(it, dict)
                    ]
            missing_labels = [
                {"slot": s, "label": loc.category_name(s, lang)}
                for s in (res.get("missing_slots") or [])
            ]
            return {
                **res,
                "prompt_text": prompt_text,
                "outfit": enriched_outfit,
                "total_fillers": enriched_fillers,
                "pools": enriched_pools,
                "missing_slots_labels": missing_labels,
            }
        except Exception as exc:
            return {"ok": False, "error_kind": "server_error", "error": str(exc)}

    def save_warehouse_outfit_code(self, payload: dict[str, Any]) -> dict[str, Any]:
        try:
            if not isinstance(payload, dict):
                return {"ok": False, "error": t_ui("err.invalid_params")}
            raw_code = str(payload.get("code") or "")
            code = extract_share_code(raw_code)
            if not code:
                return {"ok": False, "error": t_ui("err.invalid_code")}
            analysis = payload.get("analysis")
            if not isinstance(analysis, dict):
                return {"ok": False, "error": t_ui("err.invalid_params")}
            title = str(payload.get("title") or "")
            note = str(payload.get("note") or "")
            return self.warehouse_store.save_outfit_code(code=code, analysis=analysis, title=title, note=note)
        except Exception as exc:
            return {"ok": False, "error": str(exc)}

    def list_warehouse_outfit_codes(self, search: str = "") -> dict[str, Any]:
        try:
            return self.warehouse_store.list_outfit_codes(search=search, item_lang=self.effective_item_lang())
        except Exception as exc:
            return {"ok": False, "error": str(exc), "total": 0, "filtered_total": 0, "items": []}

    def update_warehouse_outfit_code(self, code: str, title: str, note: str) -> dict[str, Any]:
        try:
            return self.warehouse_store.update_outfit_code_meta(code=code, title=title, note=note)
        except Exception as exc:
            return {"ok": False, "error": str(exc)}

    def delete_warehouse_outfit_code(self, code: str) -> dict[str, Any]:
        try:
            return self.warehouse_store.delete_outfit_code(code=code)
        except Exception as exc:
            return {"ok": False, "error": str(exc)}

    def save_custom_warehouse_outfit_code(self, payload: dict[str, Any]) -> dict[str, Any]:
        try:
            if not isinstance(payload, dict):
                return {"ok": False, "error": t_ui("err.invalid_params")}
            source_code = str(payload.get("code") or payload.get("source_code") or "")
            code = extract_share_code(source_code) or source_code.strip()
            if not code:
                return {"ok": False, "error": t_ui("err.missing_source_code")}
            analysis = payload.get("analysis")
            if not isinstance(analysis, dict):
                return {"ok": False, "error": t_ui("err.invalid_params")}
            replacements = payload.get("replacements") or {}
            custom_id = str(payload.get("custom_id") or "")
            title = str(payload.get("title") or "")
            note = str(payload.get("note") or "")
            return self.warehouse_store.save_custom_outfit_code(
                source_code=code,
                analysis=analysis,
                replacements=replacements,
                custom_id=custom_id,
                title=title,
                note=note,
            )
        except Exception as exc:
            return {"ok": False, "error": str(exc)}

    def list_custom_warehouse_outfit_codes(self, search: str = "") -> dict[str, Any]:
        try:
            return self.warehouse_store.list_custom_outfit_codes(search=search, item_lang=self.effective_item_lang())
        except Exception as exc:
            return {"ok": False, "error": str(exc), "total": 0, "filtered_total": 0, "items": []}

    def update_custom_warehouse_outfit_code(self, custom_id: str, title: str, note: str) -> dict[str, Any]:
        try:
            return self.warehouse_store.update_custom_outfit_code_meta(custom_id=custom_id, title=title, note=note)
        except Exception as exc:
            return {"ok": False, "error": str(exc)}

    def delete_custom_warehouse_outfit_code(self, custom_id: str) -> dict[str, Any]:
        try:
            return self.warehouse_store.delete_custom_outfit_code(custom_id=custom_id)
        except Exception as exc:
            return {"ok": False, "error": str(exc)}

    def save_warehouse_random_outfit(self, payload: dict[str, Any]) -> dict[str, Any]:
        try:
            if not isinstance(payload, dict):
                return {"ok": False, "error": t_ui("err.invalid_params")}
            return self.warehouse_store.save_random_outfit(
                title=str(payload.get("title") or ""),
                prompt_text=str(payload.get("prompt_text") or ""),
                scope=str(payload.get("scope") or "total"),
                items=payload.get("items") if isinstance(payload.get("items"), list) else [],
                parse_info=payload.get("parse_info") if isinstance(payload.get("parse_info"), dict) else {},
                missing_slots=payload.get("missing_slots") if isinstance(payload.get("missing_slots"), list) else [],
                total_fillers=payload.get("total_fillers") if isinstance(payload.get("total_fillers"), list) else [],
                note=str(payload.get("note") or ""),
                rec_id=str(payload.get("id") or ""),
            )
        except Exception as exc:
            return {"ok": False, "error": str(exc)}

    def list_warehouse_random_outfits(self, search: str = "") -> dict[str, Any]:
        try:
            return self.warehouse_store.list_random_outfits(search=search, item_lang=self.effective_item_lang())
        except Exception as exc:
            return {"ok": False, "error": str(exc), "total": 0, "filtered_total": 0, "items": []}

    def update_warehouse_random_outfit(self, rec_id: str, title: str, note: str) -> dict[str, Any]:
        try:
            return self.warehouse_store.update_random_outfit_meta(rec_id=rec_id, title=title, note=note)
        except Exception as exc:
            return {"ok": False, "error": str(exc)}

    def delete_warehouse_random_outfit(self, rec_id: str) -> dict[str, Any]:
        try:
            return self.warehouse_store.delete_random_outfit(rec_id=rec_id)
        except Exception as exc:
            return {"ok": False, "error": str(exc)}

    def set_item_custom_name(self, kind: str, item_id: str, name: str) -> dict[str, Any]:
        try:
            return self.warehouse_store.set_item_custom_name(kind=kind, item_id=item_id, name=name)
        except Exception as exc:
            return {"ok": False, "error": str(exc)}

    def toggle_item_favorite(self, kind: str, item_id: str) -> dict[str, Any]:
        try:
            return self.warehouse_store.toggle_item_favorite(kind=kind, item_id=item_id)
        except Exception as exc:
            return {"ok": False, "error": str(exc)}

    def query_warehouse_custom_items(self, params: dict[str, Any]) -> dict[str, Any]:
        try:
            self.store.reload(force=False)
            self.makeup_store.reload(force=False)
            meta = self.warehouse_store.get_user_meta()
            cn_cloth = (meta.get("custom_names") or {}).get("cloth") or {}
            cn_mk = (meta.get("custom_names") or {}).get("makeup") or {}
            fv_cloth = set((meta.get("favorites") or {}).get("cloth") or [])
            fv_mk = set((meta.get("favorites") or {}).get("makeup") or [])

            cloth_ids = list(dict.fromkeys([*cn_cloth.keys(), *fv_cloth]))
            mk_ids = list(dict.fromkeys([*cn_mk.keys(), *fv_mk]))

            sub_tab = str(params.get("sub_tab") or "all").strip().lower()
            cat = str(params.get("cat") or "全部").strip()
            rar_map = {"星冕": 8, "奇迹(8)": 8, "5星": 5, "4星": 4, "3星": 3, "2星": 2}
            raw_rars = params.get("rarities") or []
            target_rars = {rar_map[str(r).strip()] for r in raw_rars if str(r).strip() in rar_map}
            target_tags = [str(t).strip() for t in (params.get("tags") or []) if str(t).strip() and str(t).strip() != "全部标签"]
            match_all_tags = str(params.get("tag_mode") or "any").lower() == "all"
            kw = str(params.get("search") or "").strip().lower()
            page = int(params.get("page", 0) or 0)
            page_size = max(1, int(params.get("page_size", 36) or 36))

            loc = get_item_locale_manager()
            lang = self.effective_item_lang()
            combined: list[dict[str, Any]] = []
            for cid in cloth_ids:
                full = self.store.all_by_id.get(str(cid))
                if not full:
                    continue
                cname = full.get("category_name", "")
                cshort = loc.category_name(cname, lang) if lang != "zh" else (cname.split("/")[-1] if "/" in cname else cname)
                my_rec = self.store.my_by_id.get(str(cid))
                rarity_val = full.get("rarity") or full.get("version")
                custom_n = str(cn_cloth.get(str(cid)) or "")
                suit_obj = full.get("suit")
                loc_name = loc.item_name(str(cid), lang, full.get("name", ""))
                loc_suit = (
                    loc.suit_name(suit_obj.get("id", ""), lang, suit_obj.get("name", ""))
                    if isinstance(suit_obj, dict)
                    else ""
                )
                combined.append({
                    "kind": "cloth",
                    "id": str(cid),
                    "name": loc_name,
                    "custom_name": custom_n,
                    "display_name": custom_n or loc_name,
                    "favorited": str(cid) in fv_cloth,
                    "category_name": cname,
                    "category_short": cshort,
                    "rarity_val": rarity_val,
                    "rarity_str": loc.rarity_label(rarity_val, lang) or "未知",
                    "tags": [
                        loc.tag_name(tid, lang, (format_tags([tid]) or [""])[0])
                        for tid in (full.get("tag_ids") or [])
                    ],
                    "style_zh": full.get("style_zh", ""),
                    "suit_name": loc_suit,
                    "owned": my_rec is not None,
                    "glowed_up": bool(my_rec.get("glowed_up")) if my_rec else False,
                    "evolution_stage": int(my_rec.get("evolution_stage", 0) or 0) if my_rec else 0,
                    "is_evolved": False,
                    "thumb_url": f"/images/clothes/{cid}.webp",
                })
            for mid in mk_ids:
                full = self.makeup_store.all_by_id.get(str(mid))
                if not full:
                    continue
                cname = full.get("category_name", "")
                cshort = loc.category_name(cname, lang) if cname else loc.category_name("妆容", lang)
                custom_n = str(cn_mk.get(str(mid)) or "")
                rarity_val = full.get("rarity")
                loc_mname = loc.makeup_name(str(mid), lang, full.get("name", ""))
                loc_sname = loc.makeup_name(full.get("set_id", ""), lang, full.get("set_name", "")) if full.get("set_id") else full.get("set_name", "")
                combined.append({
                    "kind": "makeup",
                    "id": str(mid),
                    "name": loc_mname,
                    "custom_name": custom_n,
                    "display_name": custom_n or loc_mname,
                    "favorited": str(mid) in fv_mk,
                    "category_name": f"妆容/{cname}" if cname else "妆容",
                    "category_short": cshort,
                    "rarity_val": rarity_val,
                    "rarity_str": loc.rarity_label(rarity_val, lang) or "未知",
                    "tags": [loc.style_name(full["style_zh"], lang)] if full.get("style_zh") else [],
                    "style_zh": full.get("style_zh", ""),
                    "suit_name": loc_sname,
                    "owned": str(mid) in self.makeup_store.my_by_id,
                    "glowed_up": False,
                    "evolution_stage": 0,
                    "is_evolved": bool(full.get("is_evolved")),
                    "thumb_url": f"/images/makeups/{mid}.webp",
                })

            for ps in self.warehouse_store.list_part_states():
                cid = str(ps.get("cloth_id") or "")
                full = self.store.all_by_id.get(cid)
                if not full:
                    continue
                cname = full.get("category_name", "")
                cshort = loc.category_name(cname, lang) if lang != "zh" else (cname.split("/")[-1] if "/" in cname else cname)
                my_rec = self.store.my_by_id.get(cid)
                rarity_val = full.get("rarity") or full.get("version")
                hp = ps.get("highlighted_palettes") or []
                cp = ps.get("custom_params")
                suit_obj = full.get("suit")
                loc_name = loc.item_name(cid, lang, full.get("name", ""))
                loc_suit = (
                    loc.suit_name(suit_obj.get("id", ""), lang, suit_obj.get("name", ""))
                    if isinstance(suit_obj, dict)
                    else ""
                )
                combined.append({
                    "kind": "part_state",
                    "id": str(ps.get("id") or ""),
                    "state_id": str(ps.get("id") or ""),
                    "cloth_id": cid,
                    "name": loc_name,
                    "custom_name": str(ps.get("display_name") or ""),
                    "display_name": str(ps.get("display_name") or loc_name),
                    "favorited": False,
                    "category_name": cname,
                    "category_short": cshort,
                    "rarity_val": rarity_val,
                    "rarity_str": loc.rarity_label(rarity_val, lang) or "未知",
                    "tags": [
                        loc.tag_name(tid, lang, (format_tags([tid]) or [""])[0])
                        for tid in (full.get("tag_ids") or [])
                    ],
                    "style_zh": full.get("style_zh", ""),
                    "suit_name": loc_suit,
                    "owned": my_rec is not None,
                    "glowed_up": bool(my_rec.get("glowed_up")) if my_rec else False,
                    "evolution_stage": int(my_rec.get("evolution_stage", 0) or 0) if my_rec else 0,
                    "is_evolved": False,
                    "is_accessory": bool(str(cname).startswith("饰品/")),
                    "highlighted_palettes": hp,
                    "custom_params": cp,
                    "has_dye_highlight": bool(hp),
                    "has_custom_params": cp is not None,
                    "thumb_url": f"/images/clothes/{cid}.webp",
                })

            counts = {
                "all": len(combined),
                "cloth": sum(1 for x in combined if x["kind"] in ("cloth", "part_state")),
                "makeup": sum(1 for x in combined if x["kind"] == "makeup"),
            }

            filtered = []
            for it in combined:
                if sub_tab == "cloth" and it["kind"] not in ("cloth", "part_state"):
                    continue
                if sub_tab == "makeup" and it["kind"] != "makeup":
                    continue
                if cat != "全部":
                    if cat == "饰品(全部)":
                        if it["kind"] not in ("cloth", "part_state") or not it["category_name"].startswith("饰品"):
                            continue
                    elif it["category_name"] != cat and it["category_short"] != cat:
                        continue
                if target_rars and it["rarity_val"] not in target_rars:
                    continue
                if target_tags:
                    it_tags = set(it["tags"])
                    if match_all_tags:
                        if not all(t in it_tags for t in target_tags):
                            continue
                    else:
                        if not any(t in it_tags for t in target_tags):
                            continue
                if kw:
                    hay = f"{it['name']} {it['custom_name']} {it['suit_name']} {it['category_short']}".lower()
                    if kw not in hay:
                        continue
                filtered.append(it)

            total = len(filtered)
            total_pages = max(1, (total + page_size - 1) // page_size) if total else 0
            page = max(0, min(page, max(0, total_pages - 1)))
            chunk = filtered[page * page_size : (page + 1) * page_size]
            return {
                "ok": True,
                "counts": counts,
                "total": total,
                "page": page,
                "total_pages": total_pages,
                "items": chunk,
            }
        except Exception as exc:
            return {"ok": False, "error": str(exc), "counts": {"all": 0, "cloth": 0, "makeup": 0}, "total": 0, "page": 0, "total_pages": 0, "items": []}

    def list_warehouse_containers(self) -> dict[str, Any]:
        try:
            self.store.reload(force=False)
            self.makeup_store.reload(force=False)
            meta = self.warehouse_store.get_user_meta()
            cn_cloth = (meta.get("custom_names") or {}).get("cloth") or {}
            cn_mk = (meta.get("custom_names") or {}).get("makeup") or {}
            codes_by_id: dict[str, dict[str, Any]] = {}
            for r in self.warehouse_store.list_outfit_codes().get("items", []):
                if r.get("id"):
                    codes_by_id[str(r.get("id"))] = r
                if r.get("code") and str(r.get("code")) not in codes_by_id:
                    codes_by_id[str(r.get("code"))] = r
            customs_by_id = {str(r.get("id")): r for r in self.warehouse_store.list_custom_outfit_codes().get("items", [])}
            randoms_by_id = {str(r.get("id")): r for r in self.warehouse_store.list_random_outfits(item_lang=self.effective_item_lang()).get("items", [])}
            pstates_by_id = {str(ps.get("id")): ps for ps in self.warehouse_store.list_part_states()}

            out = []
            for con in self.warehouse_store.list_containers():
                resolved_items = []
                for ref in con.get("items", []):
                    k = str(ref.get("kind") or "")
                    iid = str(ref.get("id") or "")
                    if k == "code":
                        rec = codes_by_id.get(iid)
                        if not rec:
                            continue
                        prevs = rec.get("preview_items") or []
                        resolved_items.append({
                            "kind": "code",
                            "id": iid,
                            "code": iid,
                            "display_name": rec.get("title") or iid,
                            "sub_label": self._ui_text("外部搭配码", "外部搭配碼", "External Code", "外部コーデ"),
                            "thumb_url": prevs[0].get("thumb_url", "") if prevs else "",
                        })
                    elif k == "custom_code":
                        rec = customs_by_id.get(iid)
                        if not rec:
                            continue
                        prevs = rec.get("preview_items") or []
                        resolved_items.append({
                            "kind": "custom_code",
                            "id": iid,
                            "code": str(rec.get("code") or ""),
                            "display_name": rec.get("title") or str(rec.get("code") or iid),
                            "sub_label": self._ui_text("自定义搭配码", "自訂搭配碼", "Custom Code", "カスタムコーデ"),
                            "thumb_url": prevs[0].get("thumb_url", "") if prevs else "",
                        })
                    elif k == "random_outfit":
                        rec = randoms_by_id.get(iid)
                        if not rec:
                            continue
                        prevs = rec.get("preview_items") or []
                        resolved_items.append({
                            "kind": "random_outfit",
                            "id": iid,
                            "code": "",
                            "display_name": rec.get("title") or t_ui("ro.default_title"),
                            "sub_label": t_ui("ro.box_sub_label"),
                            "thumb_url": prevs[0].get("thumb_url", "") if prevs else "",
                        })
                    elif k == "cloth":
                        full = self.store.all_by_id.get(iid)
                        if not full:
                            continue
                        cn = str(cn_cloth.get(iid) or "")
                        resolved_items.append({
                            "kind": "cloth",
                            "id": iid,
                            "code": "",
                            "display_name": cn or full.get("name", ""),
                            "sub_label": full.get("category_name", "服装"),
                            "thumb_url": f"/images/clothes/{iid}.webp",
                        })
                    elif k == "makeup":
                        full = self.makeup_store.all_by_id.get(iid)
                        if not full:
                            continue
                        cn = str(cn_mk.get(iid) or "")
                        resolved_items.append({
                            "kind": "makeup",
                            "id": iid,
                            "code": "",
                            "display_name": cn or full.get("name", ""),
                            "sub_label": f"妆容/{full.get('category_name', '')}",
                            "thumb_url": f"/images/makeups/{iid}.webp",
                        })
                    elif k == "part_state":
                        ps = pstates_by_id.get(iid)
                        if not ps:
                            continue
                        cid = str(ps.get("cloth_id") or "")
                        full = self.store.all_by_id.get(cid)
                        if not full:
                            continue
                        tags_txt = []
                        if ps.get("highlighted_palettes"):
                            tags_txt.append(self._ui_text(
                                f"染×{len(ps['highlighted_palettes'])}",
                                f"染×{len(ps['highlighted_palettes'])}",
                                f"Dye×{len(ps['highlighted_palettes'])}",
                                f"染×{len(ps['highlighted_palettes'])}",
                            ))
                        if ps.get("custom_params"):
                            tags_txt.append(self._ui_text("含参数", "含參數", "Custom Params", "カスタム値"))
                        raw_cat = full.get("category_name", "服装")
                        loc = get_item_locale_manager()
                        lang = self.effective_item_lang()
                        sub_lbl = loc.category_name(raw_cat, lang) if raw_cat else self._ui_text("服装", "服裝", "Outfit", "衣装")
                        if tags_txt:
                            sub_lbl += " · " + " / ".join(tags_txt)
                        resolved_items.append({
                            "kind": "part_state",
                            "id": iid,
                            "cloth_id": cid,
                            "code": "",
                            "display_name": str(ps.get("display_name") or full.get("name", "")),
                            "sub_label": sub_lbl,
                            "thumb_url": f"/images/clothes/{cid}.webp",
                        })
                out.append({
                    "id": str(con.get("id")),
                    "name": str(con.get("name") or ""),
                    "note": str(con.get("note") or ""),
                    "created_at": str(con.get("created_at") or ""),
                    "updated_at": str(con.get("updated_at") or ""),
                    "item_count": len(resolved_items),
                    "items": resolved_items,
                })
            return {"ok": True, "containers": out, "total": len(out)}
        except Exception as exc:
            return {"ok": False, "error": str(exc), "containers": [], "total": 0}

    def create_warehouse_container(self, name: str) -> dict[str, Any]:
        return self.warehouse_store.create_container(name)

    def rename_warehouse_container(self, container_id: str, name: str) -> dict[str, Any]:
        return self.warehouse_store.rename_container(container_id, name)

    def delete_warehouse_container(self, container_id: str) -> dict[str, Any]:
        return self.warehouse_store.delete_container(container_id)

    def add_to_warehouse_container(self, container_id: str, kind: str, item_id: str) -> dict[str, Any]:
        return self.warehouse_store.add_to_container(container_id, kind, item_id)

    def remove_from_warehouse_container(self, container_id: str, kind: str, item_id: str) -> dict[str, Any]:
        return self.warehouse_store.remove_from_container(container_id, kind, item_id)

    def update_warehouse_container_note(self, container_id: str, note: str) -> dict[str, Any]:
        try:
            return self.warehouse_store.update_container_note(container_id, note)
        except Exception as exc:
            return {"ok": False, "error": str(exc)}

    def duplicate_warehouse_outfit_code(self, kind: str, rec_id: str) -> dict[str, Any]:
        try:
            return self.warehouse_store.duplicate_outfit_code(kind, rec_id)
        except Exception as exc:
            return {"ok": False, "error": str(exc)}

    def save_warehouse_outfit_code_edits(self, payload: dict[str, Any]) -> dict[str, Any]:
        try:
            if not isinstance(payload, dict):
                return {"ok": False, "error": t_ui("err.invalid_params")}
            return self.warehouse_store.save_outfit_code_edits(
                kind=str(payload.get("kind") or "codes"),
                rec_id=str(payload.get("rec_id") or payload.get("id") or ""),
                edits=payload.get("edits") or {},
                added_slots=payload.get("added_slots") or [],
                removed_keys=payload.get("removed_keys") or [],
            )
        except Exception as exc:
            return {"ok": False, "error": str(exc)}

    def create_warehouse_part_state(self, payload: dict[str, Any]) -> dict[str, Any]:
        try:
            if not isinstance(payload, dict):
                return {"ok": False, "error": t_ui("err.invalid_params")}
            cid = str(payload.get("cloth_id") or "").strip()
            if not cid:
                return {"ok": False, "error": t_ui("err.missing_part_id")}
            self.store.reload(force=False)
            full = self.store.all_by_id.get(cid)
            if not full:
                return {"ok": False, "error": t_ui("err.part_not_found")}
            meta = self.warehouse_store.get_user_meta()
            cn_cloth = (meta.get("custom_names") or {}).get("cloth") or {}
            base_name = str(payload.get("base_display_name") or "").strip() or str(cn_cloth.get(cid) or full.get("name") or cid)
            is_acc = bool(str(full.get("category_name") or "").startswith("饰品/"))
            custom_params = payload.get("custom_params") if is_acc else None
            return self.warehouse_store.create_part_state(
                cloth_id=cid,
                base_display_name=base_name,
                highlighted_palettes=payload.get("highlighted_palettes") or [],
                custom_params=custom_params,
            )
        except Exception as exc:
            return {"ok": False, "error": str(exc)}

    def rename_warehouse_part_state(self, state_id: str, name: str) -> dict[str, Any]:
        try:
            return self.warehouse_store.rename_part_state(state_id, name)
        except Exception as exc:
            return {"ok": False, "error": str(exc)}

    def delete_warehouse_part_state(self, state_id: str) -> dict[str, Any]:
        try:
            return self.warehouse_store.delete_part_state(state_id)
        except Exception as exc:
            return {"ok": False, "error": str(exc)}

    def get_warehouse_part_state_detail(self, state_id: str) -> dict[str, Any] | None:
        ps = self.warehouse_store.get_part_state(state_id)
        if not ps:
            return None
        d = self.get_cloth_detail(str(ps.get("cloth_id") or ""))
        if not d:
            return None
        d["state_id"] = str(ps.get("id") or "")
        d["display_name"] = str(ps.get("display_name") or d.get("name", ""))
        d["custom_name"] = str(ps.get("display_name") or "")
        d["highlighted_palettes"] = ps.get("highlighted_palettes") or []
        d["custom_params"] = ps.get("custom_params")
        d["is_part_state"] = True
        return d

    def search_clothes_for_picker(self, params: dict[str, Any]) -> dict[str, Any]:
        try:
            self.store.reload(force=False)
            kw = str(params.get("search") or "").strip().lower()
            cat = str(params.get("cat") or "全部").strip()
            owned_only = bool(params.get("owned_only", False))
            excluded = {str(x).strip() for x in (params.get("excluded_cats") or []) if str(x).strip()}
            limit = max(1, min(120, int(params.get("limit", 80) or 80)))
            meta = self.warehouse_store.get_user_meta()
            cn_cloth = (meta.get("custom_names") or {}).get("cloth") or {}
            loc = get_item_locale_manager()
            lang = self.effective_item_lang()

            out: list[dict[str, Any]] = []
            for item in self.store.all_clothes:
                cid = str(item.get("id") or "")
                cname = str(item.get("category_name") or "")
                if cname in excluded:
                    continue
                if cat != "全部":
                    if cat == "饰品(全部)":
                        if not cname.startswith("饰品/"):
                            continue
                    elif cname != cat:
                        continue
                my_rec = self.store.my_by_id.get(cid)
                is_owned = my_rec is not None
                if owned_only and not is_owned:
                    continue
                nm = loc.item_name(cid, lang, str(item.get("name") or ""))
                cn = str(cn_cloth.get(cid) or "")
                suit_obj = item.get("suit")
                suit_nm = (
                    loc.suit_name(suit_obj.get("id", ""), lang, suit_obj.get("name", ""))
                    if isinstance(suit_obj, dict)
                    else ""
                )
                if kw:
                    hay = f"{nm} {item.get('name', '')} {cn} {suit_nm} {cname} {cid}".lower()
                    if kw not in hay and not loc.item_matches_query(cid, kw) and not (isinstance(suit_obj, dict) and suit_obj.get("id") and loc.suit_matches_query(suit_obj["id"], kw)):
                        continue
                rarity_val = item.get("rarity") or item.get("version")
                cshort = loc.category_name(cname, lang) if lang != "zh" else (cname.split("/")[-1] if "/" in cname else cname)
                out.append({
                    "id": cid,
                    "name": nm,
                    "display_name": cn or nm,
                    "category_name": cname,
                    "category_short": cshort,
                    "rarity_str": loc.rarity_label(rarity_val, lang) or "未知",
                    "owned": is_owned,
                    "dyeable": bool(item.get("dyeable")),
                    "is_accessory": bool(cname.startswith("饰品/")),
                    "thumb_url": f"/images/clothes/{cid}.webp",
                })
                if len(out) >= limit:
                    break
            return {"ok": True, "items": out, "count": len(out)}
        except Exception as exc:
            return {"ok": False, "error": str(exc), "items": [], "count": 0}

    def search_part_states_for_picker(self, params: dict[str, Any]) -> dict[str, Any]:
        """检索仓库「部件自定义&收藏」中保存的状态快照，供搭配码编辑弹窗直接挑选并带入色盘/配饰参数。"""
        try:
            self.store.reload(force=False)
            kw = str(params.get("search") or "").strip().lower()
            cat = str(params.get("cat") or "全部").strip()
            excluded = {str(x).strip() for x in (params.get("excluded_cats") or []) if str(x).strip()}
            limit = max(1, min(120, int(params.get("limit", 80) or 80)))
            by_id = {str(it.get("id") or ""): it for it in self.store.all_clothes}

            out: list[dict[str, Any]] = []
            for ps in self.warehouse_store.list_part_states():
                cid = str(ps.get("cloth_id") or "")
                item = by_id.get(cid)
                if not item:
                    continue
                cname = str(item.get("category_name") or "")
                if cname in excluded:
                    continue
                if cat != "全部":
                    if cat == "饰品(全部)":
                        if not cname.startswith("饰品/"):
                            continue
                    elif cname != cat:
                        continue
                disp_name = str(ps.get("display_name") or item.get("name") or cid)
                orig_name = str(item.get("name") or "")
                suit_obj = item.get("suit")
                suit_nm = suit_obj.get("name", "") if isinstance(suit_obj, dict) else ""
                loc = get_item_locale_manager()
                lang = self.effective_item_lang()
                loc_orig = loc.item_name(cid, lang, orig_name)
                if not ps.get("display_name"):
                    disp_name = loc_orig
                if kw:
                    hay = f"{disp_name} {orig_name} {loc_orig} {suit_nm} {cname} {cid}".lower()
                    if kw not in hay and not loc.item_matches_query(cid, kw) and not (isinstance(suit_obj, dict) and suit_obj.get("id") and loc.suit_matches_query(suit_obj["id"], kw)):
                        continue
                cshort = loc.category_name(cname, lang) if lang != "zh" else (cname.split("/")[-1] if "/" in cname else cname)
                hl_pals = ps.get("highlighted_palettes") or []
                c_params = ps.get("custom_params")
                out.append({
                    "state_id": str(ps.get("id") or ""),
                    "id": cid,
                    "cloth_id": cid,
                    "name": orig_name,
                    "display_name": disp_name,
                    "category_name": cname,
                    "category_short": cshort,
                    "is_accessory": bool(cname.startswith("饰品/")),
                    "thumb_url": f"/images/clothes/{cid}.webp",
                    "highlighted_palettes": [int(x) for x in hl_pals if x is not None] if isinstance(hl_pals, list) else [],
                    "custom_params": c_params if isinstance(c_params, dict) else None,
                })
                if len(out) >= limit:
                    break
            return {"ok": True, "items": out, "count": len(out)}
        except Exception as exc:
            return {"ok": False, "error": str(exc), "items": [], "count": 0}

    # ---------- 账户级弹窗已读偏好 ----------
    _ALLOWED_PREF_KEYS = ("unmatched_remove_ack", "manual_entry_save_ack")

    def get_account_prefs(self) -> dict[str, Any]:
        defaults = {k: False for k in self._ALLOWED_PREF_KEYS}
        ap = get_account_paths()
        if ap.account_prefs_json.is_file():
            try:
                raw = json.loads(ap.account_prefs_json.read_text(encoding="utf-8"))
                if isinstance(raw, dict):
                    for k in self._ALLOWED_PREF_KEYS:
                        if k in raw:
                            defaults[k] = bool(raw[k])
            except Exception:
                pass
        return {"ok": True, "prefs": defaults}

    def set_account_pref(self, key: str, value: bool) -> dict[str, Any]:
        k = str(key or "").strip()
        if k not in self._ALLOWED_PREF_KEYS:
            return {"ok": False, "error": t_ui("err.unsupported_pref")}
        cur = self.get_account_prefs()["prefs"]
        cur[k] = bool(value)
        ap = get_account_paths()
        ap.account_prefs_json.parent.mkdir(parents=True, exist_ok=True)
        tmp = ap.account_prefs_json.with_suffix(".tmp")
        tmp.write_text(json.dumps(cur, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        tmp.replace(ap.account_prefs_json)
        return {"ok": True, "prefs": cur}

    # ---------- 衣柜 / 妆容原子写盘辅助 ----------
    def _write_wardrobe_files(
        self,
        ap: Any,
        account_items: dict[str, dict[str, Any]],
        unmatched_count: int | None = None,
    ) -> dict[str, Any]:
        result_list = sorted(
            account_items.values(),
            key=lambda x: (int(x.get("category_id") or 0), str(x.get("id") or "")),
        )
        matched_icon_ids: set[str] = set()
        for it in result_list:
            for iid in it.get("owned_icon_ids") or []:
                matched_icon_ids.add(str(iid))
        glowed_up_cnt = sum(1 for x in result_list if x.get("glowed_up"))
        base_plus_glow_cnt = len(result_list) + glowed_up_cnt

        prev_summary: dict[str, Any] = {}
        if ap.my_wardrobe_json.is_file():
            try:
                prev_summary = json.loads(ap.my_wardrobe_json.read_text(encoding="utf-8"))
            except Exception:
                prev_summary = {}
        um_cnt = int(prev_summary.get("unmatched_count", 0) or 0) if unmatched_count is None else int(unmatched_count)
        summary = {
            **prev_summary,
            "matched_clothes_count": len(result_list),
            "glowed_up_count": glowed_up_cnt,
            "base_plus_glow_count": base_plus_glow_cnt,
            "matched_variants_total_count": len(matched_icon_ids),
            "unmatched_count": um_cnt,
            "wardrobe": result_list,
        }
        ap.my_wardrobe_json.parent.mkdir(parents=True, exist_ok=True)
        tmp_j = ap.my_wardrobe_json.with_suffix(".tmp")
        tmp_j.write_text(json.dumps(summary, ensure_ascii=False, indent=2), encoding="utf-8")
        tmp_j.replace(ap.my_wardrobe_json)

        tmp_c = ap.my_wardrobe_csv.with_suffix(".tmp")
        with tmp_c.open("w", encoding="utf-8-sig", newline="") as f:
            writer = csv.writer(f)
            writer.writerow(
                [
                    "id", "name", "category_name", "rarity", "suit_name", "glowed_up",
                    "evolution_stage", "matched_variants", "tag_ids",
                    "dyeable", "palette_names", "max_score",
                ]
            )
            for item in result_list:
                pal_names: list[str] = []
                if item.get("dye_palettes"):
                    for tier_pals in item["dye_palettes"].values():
                        for p in tier_pals:
                            if p["name"] not in pal_names:
                                pal_names.append(p["name"])
                writer.writerow(
                    [
                        item["id"], item["name"], item["category_name"],
                        item.get("rarity", ""),
                        item["suit"]["name"] if isinstance(item.get("suit"), dict) else "",
                        item.get("glowed_up", False), item.get("evolution_stage", 0),
                        " | ".join(item.get("matched_variants") or []),
                        ",".join(str(t) for t in (item.get("tag_ids") or [])),
                        item.get("dyeable", False), " | ".join(pal_names), item.get("max_score", 0),
                    ]
                )
        tmp_c.replace(ap.my_wardrobe_csv)
        return summary

    def _write_makeups_files(
        self,
        ap: Any,
        account_items: dict[str, dict[str, Any]],
        unmatched_count: int | None = None,
    ) -> dict[str, Any]:
        result_list = sorted(
            account_items.values(),
            key=lambda x: (int(x.get("category_index", 0) or 0), -(int(x.get("rarity") or 0)), str(x.get("id") or "")),
        )
        by_cat: dict[str, int] = {}
        for x in result_list:
            cn = str(x.get("category_name") or "")
            by_cat[cn] = by_cat.get(cn, 0) + 1
        prev_summary: dict[str, Any] = {}
        if ap.my_makeups_json.is_file():
            try:
                prev_summary = json.loads(ap.my_makeups_json.read_text(encoding="utf-8"))
            except Exception:
                prev_summary = {}
        um_cnt = int(prev_summary.get("unmatched_count", 0) or 0) if unmatched_count is None else int(unmatched_count)
        summary = {
            **prev_summary,
            "matched_makeups_count": len(result_list),
            "by_category": by_cat,
            "unmatched_count": um_cnt,
            "makeups": result_list,
        }
        ap.my_makeups_json.parent.mkdir(parents=True, exist_ok=True)
        tmp_j = ap.my_makeups_json.with_suffix(".tmp")
        tmp_j.write_text(json.dumps(summary, ensure_ascii=False, indent=2), encoding="utf-8")
        tmp_j.replace(ap.my_makeups_json)

        tmp_c = ap.my_makeups_csv.with_suffix(".tmp")
        with tmp_c.open("w", encoding="utf-8-sig", newline="") as f:
            w = csv.writer(f)
            w.writerow(["id", "name", "category_name", "rarity", "style_zh", "set_name", "is_evolved", "max_score"])
            for it in result_list:
                w.writerow(
                    [
                        it["id"], it["name"], it["category_name"], it.get("rarity", ""),
                        it.get("style_zh", ""), it.get("set_name", ""), it.get("is_evolved", False), it.get("max_score", 0),
                    ]
                )
        tmp_c.replace(ap.my_makeups_csv)
        return summary

    def _normalize_cloth_entry(
        self,
        base_cloth: dict[str, Any],
        prev_entry: dict[str, Any] | None,
        glowed_up: bool,
        evolution_stage: int,
    ) -> dict[str, Any]:
        base_id = str(base_cloth["id"])
        has_glow = bool(isinstance(base_cloth.get("glow_up"), dict) and base_cloth["glow_up"].get("id"))
        max_evo = max((int(ev.get("stage", 0) or 0) for ev in (base_cloth.get("evolutions") or [])), default=0)
        clean_glow = bool(glowed_up) and has_glow
        clean_evo = max(0, min(int(evolution_stage or 0), max_evo))

        clean_ids: list[str] = [base_id]
        clean_vars: list[str] = [str(base_cloth.get("name") or "")]
        if clean_glow:
            gu = base_cloth["glow_up"]
            gid = str(gu.get("id") or "")
            if gid and gid not in clean_ids:
                clean_ids.append(gid)
            gnm = str(gu.get("name") or "")
            if gnm and gnm not in clean_vars:
                clean_vars.append(gnm)
        if clean_evo > 0:
            for ev in sorted(base_cloth.get("evolutions") or [], key=lambda x: int(x.get("stage", 0) or 0)):
                st = int(ev.get("stage", 0) or 0)
                if 0 < st <= clean_evo:
                    ev_id = str(ev.get("id") or "")
                    if ev_id and ev_id not in clean_ids:
                        clean_ids.append(ev_id)
                    ev_nm = str(ev.get("name") or "")
                    if ev_nm and ev_nm not in clean_vars:
                        clean_vars.append(ev_nm)

        base_entry = dict(prev_entry) if isinstance(prev_entry, dict) else {}
        base_entry.update(
            {
                "id": base_id,
                "name": base_cloth.get("name", ""),
                "category_id": base_cloth.get("category_id", ""),
                "category_name": base_cloth.get("category_name", ""),
                "rarity": base_cloth.get("version"),
                "suit": base_cloth.get("suit"),
                "tag_ids": base_cloth.get("tag_ids", []),
                "owned": True,
                "glowed_up": clean_glow,
                "evolution_stage": clean_evo,
                "owned_icon_ids": clean_ids,
                "matched_variants": clean_vars,
                "max_score": float(base_entry.get("max_score", 0.0) or 0.0),
                "dyeable": bool(base_cloth.get("dyeable", False)),
                "dye_palettes": base_cloth.get("dye_palettes"),
            }
        )
        return base_entry

    def _load_wardrobe_dict(self, ap: Any) -> dict[str, dict[str, Any]]:
        items: dict[str, dict[str, Any]] = {}
        if ap.my_wardrobe_json.is_file():
            try:
                raw = json.loads(ap.my_wardrobe_json.read_text(encoding="utf-8"))
                wlist = raw.get("wardrobe", []) if isinstance(raw, dict) else []
                for it in wlist:
                    if isinstance(it, dict) and it.get("id"):
                        items[str(it["id"])] = dict(it)
            except Exception:
                pass
        return items

    def _load_makeups_dict(self, ap: Any) -> dict[str, dict[str, Any]]:
        items: dict[str, dict[str, Any]] = {}
        if ap.my_makeups_json.is_file():
            try:
                raw = json.loads(ap.my_makeups_json.read_text(encoding="utf-8"))
                mlist = raw.get("makeups", []) if isinstance(raw, dict) else []
                for it in mlist:
                    if isinstance(it, dict) and it.get("id"):
                        items[str(it["id"])] = dict(it)
            except Exception:
                pass
        return items

    # ---------- 未匹配区域手动解决（服装 + 妆容） ----------
    def resolve_unmatched_cloth(self, payload: dict[str, Any]) -> dict[str, Any]:
        try:
            uid = str(payload.get("uid") or "").strip()
            action = str(payload.get("action") or "").strip()
            if not uid or action not in ("ignore", "assign"):
                return {"ok": False, "error": t_ui("err.invalid_params")}
            ap = get_account_paths()
            if not ap.unmatched_json.is_file():
                return {"ok": False, "error": t_ui("err.unmatched_not_found")}
            udata = json.loads(ap.unmatched_json.read_text(encoding="utf-8"))
            prev_session = str(udata.get("capture_session") or "") if isinstance(udata, dict) else ""
            u_items = list(udata.get("items", [])) if isinstance(udata, dict) else []
            target = next((x for x in u_items if isinstance(x, dict) and str(x.get("id")) == uid), None)
            if not target:
                return {"ok": False, "error": t_ui("err.unmatched_missing")}

            fname = str(target.get("file") or "")
            target_path = safe_child_file(ap.unmatched_dir, fname) if fname else None
            target_dec = decode_crop_file(target_path)
            target_fp_b64: str | None = None
            if action == "assign" and target_path is not None and target_path.is_file():
                try:
                    with Image.open(target_path) as im_fp:
                        target_fp_b64 = encode_card_fingerprint(im_fp.convert("RGB"))
                except Exception:
                    target_fp_b64 = None

            self.store.reload(force=True)
            account_items = self._load_wardrobe_dict(ap)
            loc = get_item_locale_manager()
            lang = self.effective_item_lang()
            msg = t_ui("unmatched.msg_ignored")
            if action == "assign":
                cid = str(payload.get("cloth_id") or "").strip()
                base_cloth = self.store.all_by_id.get(cid)
                if not base_cloth:
                    return {"ok": False, "error": t_ui("err.cloth_not_in_catalog")}
                prev_it = account_items.get(cid)
                req_glow = bool(payload.get("glowed_up", False))
                req_evo = int(payload.get("evolution_stage", 0) or 0)
                glow = req_glow or (bool(prev_it.get("glowed_up")) if prev_it else False)
                evo = max(
                    req_evo,
                    int(prev_it.get("evolution_stage", 0) or 0) if prev_it else 0,
                )
                account_items[cid] = self._normalize_cloth_entry(base_cloth, prev_it, glow, evo)
                # §6 指定候选后若该件在待确认名单内，自动解除对应条目（点忽略不进名单）
                release_override_on_accept(
                    ap.manual_overrides_json, cid, glowed_up=glow, evolution_stage=evo
                )
                # v1.3.1: 保存手动 assign 图片指纹与部件形态 ID 全集的对应
                if target_fp_b64:
                    assigned_form_id = cid
                    if req_glow and isinstance(base_cloth.get("glow_up"), dict) and base_cloth["glow_up"].get("id"):
                        assigned_form_id = str(base_cloth["glow_up"]["id"])
                    elif req_evo > 0:
                        for ev in base_cloth.get("evolutions") or []:
                            if isinstance(ev, dict) and int(ev.get("stage", 0) or 0) == req_evo and ev.get("id"):
                                assigned_form_id = str(ev["id"])
                                break
                    try:
                        upsert_fingerprints(
                            ap.card_fingerprints_json,
                            "cloth",
                            [
                                {
                                    "base_id": cid,
                                    "matched_form_id": assigned_form_id,
                                    "form_ids": list(account_items[cid].get("owned_icon_ids") or [cid]),
                                    "img32": target_fp_b64,
                                    "source": "assign",
                                }
                            ],
                            form_ids_by_base={cid: list(account_items[cid].get("owned_icon_ids") or [cid])},
                        )
                    except Exception:
                        pass
                disp_nm = loc.item_name(cid, lang, str(base_cloth.get("name") or cid))
                msg = t_ui("unmatched.msg_assigned", name=disp_nm)

            # 按图片指纹连带清同图重复副本（只按图像相似删，绝不按 best_guess 相同整批删）
            rem_items: list[dict[str, Any]] = []
            files_to_unlink: list[str] = []
            for x in u_items:
                if not isinstance(x, dict):
                    continue
                x_uid = str(x.get("id") or "")
                x_fname = str(x.get("file") or "")
                if x_uid == uid:
                    if x_fname:
                        files_to_unlink.append(x_fname)
                    continue
                if target_dec is not None and x_fname:
                    x_path = safe_child_file(ap.unmatched_dir, x_fname)
                    x_dec = decode_crop_file(x_path)
                    if x_dec is not None and is_same_card_fingerprint(target_dec, x_dec, allow_shift=True):
                        files_to_unlink.append(x_fname)
                        continue
                rem_items.append(x)

            for rf in files_to_unlink:
                safe_unlink_under(ap.unmatched_dir, rf)
            tmp_u = ap.unmatched_json.with_suffix(".tmp")
            tmp_u.write_text(
                json.dumps({"capture_session": prev_session, "count": len(rem_items), "items": rem_items}, ensure_ascii=False, indent=2),
                encoding="utf-8",
            )
            tmp_u.replace(ap.unmatched_json)
            self._write_wardrobe_files(ap, account_items, unmatched_count=len(rem_items))
            self.store.reload(force=True)
            self._push_stats()
            return {"ok": True, "remaining": len(rem_items), "message": msg}
        except Exception:
            return {"ok": False, "error": self._ui_text("操作失败", "操作失敗", "Operation failed", "操作に失敗しました")}

    def resolve_unmatched_makeup(self, payload: dict[str, Any]) -> dict[str, Any]:
        try:
            uid = str(payload.get("uid") or "").strip()
            action = str(payload.get("action") or "").strip()
            if not uid or action not in ("ignore", "assign"):
                return {"ok": False, "error": t_ui("err.invalid_params")}
            ap = get_account_paths()
            if not ap.unmatched_makeups_json.is_file():
                return {"ok": False, "error": t_ui("err.mk_unmatched_not_found")}
            udata = json.loads(ap.unmatched_makeups_json.read_text(encoding="utf-8"))
            prev_session = str(udata.get("capture_session") or "") if isinstance(udata, dict) else ""
            u_items = list(udata.get("items", [])) if isinstance(udata, dict) else []
            target = next((x for x in u_items if isinstance(x, dict) and str(x.get("id")) == uid), None)
            if not target:
                return {"ok": False, "error": t_ui("err.unmatched_missing")}

            fname = str(target.get("file") or "")
            target_path = safe_child_file(ap.unmatched_makeups_dir, fname) if fname else None
            target_dec = decode_crop_file(target_path)
            target_fp_b64: str | None = None
            if action == "assign" and target_path is not None and target_path.is_file():
                try:
                    with Image.open(target_path) as im_fp:
                        target_fp_b64 = encode_card_fingerprint(im_fp.convert("RGB"))
                except Exception:
                    target_fp_b64 = None

            self.makeup_store.reload(force=True)
            account_items = self._load_makeups_dict(ap)
            loc = get_item_locale_manager()
            lang = self.effective_item_lang()
            msg = t_ui("unmatched.msg_mk_ignored")
            if action == "assign":
                mid = str(payload.get("makeup_id") or "").strip()
                mk_info = self.makeup_store.all_by_id.get(mid)
                if not mk_info:
                    return {"ok": False, "error": t_ui("err.mk_not_in_catalog")}
                entry = dict(account_items.get(mid) or mk_info)
                entry["owned"] = True
                entry["max_score"] = float(entry.get("max_score", 0.0) or 0.0)
                account_items[mid] = entry
                sync_makeup_override_from_manual_edit(ap.manual_overrides_json, mid, None, True)
                if target_fp_b64:
                    try:
                        upsert_fingerprints(
                            ap.card_fingerprints_json,
                            "makeup",
                            [
                                {
                                    "base_id": mid,
                                    "matched_form_id": mid,
                                    "form_ids": [mid],
                                    "img32": target_fp_b64,
                                    "source": "assign",
                                }
                            ],
                        )
                    except Exception:
                        pass
                disp_nm = loc.makeup_name(mid, lang, str(mk_info.get("name") or mid))
                msg = t_ui("unmatched.msg_assigned", name=disp_nm)

            rem_items: list[dict[str, Any]] = []
            files_to_unlink: list[str] = []
            for x in u_items:
                if not isinstance(x, dict):
                    continue
                x_uid = str(x.get("id") or "")
                x_fname = str(x.get("file") or "")
                if x_uid == uid:
                    if x_fname:
                        files_to_unlink.append(x_fname)
                    continue
                if target_dec is not None and x_fname:
                    x_path = safe_child_file(ap.unmatched_makeups_dir, x_fname)
                    x_dec = decode_crop_file(x_path)
                    if x_dec is not None and is_same_card_fingerprint(target_dec, x_dec, allow_shift=True):
                        files_to_unlink.append(x_fname)
                        continue
                rem_items.append(x)

            for rf in files_to_unlink:
                safe_unlink_under(ap.unmatched_makeups_dir, rf)
            tmp_u = ap.unmatched_makeups_json.with_suffix(".tmp")
            tmp_u.write_text(
                json.dumps({"capture_session": prev_session, "count": len(rem_items), "items": rem_items}, ensure_ascii=False, indent=2),
                encoding="utf-8",
            )
            tmp_u.replace(ap.unmatched_makeups_json)
            self._write_makeups_files(ap, account_items, unmatched_count=len(rem_items))
            self.makeup_store.reload(force=True)
            self._push_stats()
            return {"ok": True, "remaining": len(rem_items), "message": msg}
        except Exception:
            return {"ok": False, "error": self._ui_text("操作失败", "操作失敗", "Operation failed", "操作に失敗しました")}

    # ---------- 手动录入（衣柜 + 妆容总和） ----------
    def get_manual_catalog_meta(self) -> dict[str, Any]:
        try:
            self.store.reload(force=False)
            self.makeup_store.reload(force=False)
            cloth_cats_set: set[str] = set()
            for c in self.store.all_clothes:
                cn = str(c.get("category_name") or "").strip()
                if cn:
                    cloth_cats_set.add(cn)
            cloth_cats: list[str] = [c for c in CAT_FILTER_OPTIONS if c != "全部" and c in cloth_cats_set]
            for cn in sorted(cloth_cats_set):
                if cn not in cloth_cats:
                    cloth_cats.append(cn)

            mk_cats_set: set[str] = set()
            for m in self.makeup_store.all_makeups:
                mn = str(m.get("category_name") or "").strip()
                if mn:
                    mk_cats_set.add(mn)
            makeup_cats: list[str] = [c for c in MAKEUP_CATS if c in mk_cats_set]
            for mn in sorted(mk_cats_set):
                if mn not in makeup_cats:
                    makeup_cats.append(mn)

            tag_map = load_tag_names() or TAG_NAMES or {}
            tags = [
                {"id": int(k), "name": str(v)}
                for k, v in sorted(tag_map.items(), key=lambda kv: int(kv[0]))
            ]
            return {
                "ok": True,
                "cloth_categories": cloth_cats,
                "makeup_categories": makeup_cats,
                "tags": tags,
            }
        except Exception as exc:
            return {
                "ok": False,
                "error": str(exc),
                "cloth_categories": [],
                "makeup_categories": [],
                "tags": [],
            }

    def search_manual_catalog(self, params: dict[str, Any]) -> dict[str, Any]:
        try:
            self.store.reload(force=False)
            self.makeup_store.reload(force=False)
            scope = str(params.get("scope") or "all").strip()
            kw = str(params.get("search") or "").strip().lower()
            owned_filter = str(params.get("owned_filter") or "all").strip()

            cat_filter = str(params.get("cat_filter") or "").strip()
            cats = [str(x).strip() for x in (params.get("categories") or []) if str(x).strip()]
            if cat_filter == "__ALL_CLOTHES__":
                scope = "clothes"
                cats = []
            elif cat_filter == "__ALL_MAKEUPS__":
                scope = "makeups"
                cats = []
            elif cat_filter and cat_filter != "全部":
                cats = [cat_filter]

            cloth_cat_set = {c for c in cats if not c.startswith("妆容/")}
            makeup_cat_set = {c.split("妆容/", 1)[1] for c in cats if c.startswith("妆容/")}

            rarity_set: set[int] = set()
            for rv in (params.get("rarities") or []):
                s = str(rv or "").strip()
                if s and s[0].isdigit():
                    rarity_set.add(int(s[0]))

            tag_ids: set[int] = {int(t) for t in (params.get("tag_ids") or []) if str(t).isdigit()}
            tag_names_req = [str(x).strip() for x in (params.get("tags") or []) if str(x).strip()]
            if tag_names_req:
                tmap = load_tag_names() or TAG_NAMES or {}
                rev_map = {str(v).strip(): int(k) for k, v in tmap.items()}
                for tn in tag_names_req:
                    if tn in rev_map:
                        tag_ids.add(rev_map[tn])
            tag_mode = str(params.get("tag_mode") or "any").strip().lower()

            page = max(1, int(params.get("page", 1) or 1))
            page_size = max(12, min(120, int(params.get("page_size", 48) or 48)))
            loc = get_item_locale_manager()
            lang = self.effective_item_lang()

            results: list[dict[str, Any]] = []
            if scope in ("all", "clothes"):
                for item in self.store.all_clothes:
                    cid = str(item.get("id") or "")
                    cname = str(item.get("category_name") or "")
                    if cats and cname not in cloth_cat_set:
                        continue
                    my_rec = self.store.my_by_id.get(cid)
                    is_owned = my_rec is not None
                    if owned_filter == "owned" and not is_owned:
                        continue
                    if owned_filter == "unowned" and is_owned:
                        continue
                    rar = int(item.get("version") or item.get("rarity") or 0)
                    if rarity_set and rar not in rarity_set:
                        continue
                    if tag_ids:
                        item_tags = {int(t) for t in (item.get("tag_ids") or []) if str(t).isdigit()}
                        if tag_mode == "all":
                            if not tag_ids.issubset(item_tags):
                                continue
                        else:
                            if not (tag_ids & item_tags):
                                continue
                    orig_nm = str(item.get("name") or "")
                    nm = loc.item_name(cid, lang, orig_nm)
                    suit_obj = item.get("suit")
                    suit_nm = (
                        loc.suit_name(suit_obj.get("id", ""), lang, suit_obj.get("name", ""))
                        if isinstance(suit_obj, dict)
                        else ""
                    )
                    matched_var_nm = ""
                    if kw:
                        direct_hit = (
                            kw in f"{nm} {orig_nm} {suit_nm} {cname} {cid}".lower()
                            or loc.item_matches_query(cid, kw)
                            or (isinstance(suit_obj, dict) and suit_obj.get("id") and loc.suit_matches_query(suit_obj["id"], kw))
                        )
                        if not direct_hit:
                            matched_var_nm = loc.find_matching_variant_name(item, kw, lang)
                            if not matched_var_nm:
                                continue
                    glowed = bool(my_rec.get("glowed_up")) if my_rec else False
                    evo = int(my_rec.get("evolution_stage", 0) or 0) if my_rec else 0
                    results.append({
                        "kind": "cloth",
                        "id": cid,
                        "name": nm,
                        "matched_variant_name": matched_var_nm,
                        "category_name": cname,
                        "category_label": loc.category_name(cname, lang),
                        "suit_name": suit_nm,
                        "rarity": rar,
                        "owned": is_owned,
                        "glowed_up": glowed,
                        "evolution_stage": evo,
                        "has_glow_up": bool(isinstance(item.get("glow_up"), dict) and item["glow_up"].get("id")),
                        "max_evo": max((int(ev.get("stage", 0) or 0) for ev in (item.get("evolutions") or [])), default=0),
                        "thumb_url": f"/images/clothes/{cid}.webp",
                    })
            if scope in ("all", "makeups") and not tag_ids:
                for m in self.makeup_store.all_makeups:
                    mid = str(m.get("id") or "")
                    mcat = str(m.get("category_name") or "")
                    if cats and mcat not in makeup_cat_set:
                        continue
                    is_owned = mid in self.makeup_store.my_by_id
                    if owned_filter == "owned" and not is_owned:
                        continue
                    if owned_filter == "unowned" and is_owned:
                        continue
                    mrar = int(m.get("rarity") or 0)
                    if rarity_set and mrar not in rarity_set:
                        continue
                    orig_nm = str(m.get("name") or "")
                    nm = loc.makeup_name(mid, lang, orig_nm)
                    snm = loc.makeup_name(m.get("set_id", ""), lang, str(m.get("set_name") or "")) if m.get("set_id") else str(m.get("set_name") or "")
                    if kw and kw not in f"{nm} {orig_nm} {snm} {mcat} {mid}".lower() and not loc.makeup_matches_query(mid, kw) and not (m.get("set_id") and loc.makeup_matches_query(m["set_id"], kw)):
                        continue
                    results.append({
                        "kind": "makeup",
                        "id": mid,
                        "name": nm,
                        "category_name": f"妆容/{mcat}",
                        "category_label": loc.category_name(mcat, lang),
                        "suit_name": snm,
                        "rarity": mrar,
                        "owned": is_owned,
                        "glowed_up": False,
                        "evolution_stage": 0,
                        "has_glow_up": False,
                        "max_evo": 0,
                        "thumb_url": f"/images/makeups/{mid}.webp",
                    })

            total = len(results)
            total_pages = max(1, (total + page_size - 1) // page_size)
            page = min(page, total_pages)
            start = (page - 1) * page_size
            return {
                "ok": True,
                "items": results[start : start + page_size],
                "total": total,
                "page": page,
                "page_size": page_size,
                "total_pages": total_pages,
            }
        except Exception as exc:
            return {"ok": False, "error": str(exc), "items": [], "total": 0, "page": 1, "total_pages": 1}

    def _pick_suit_thumb(self, suit: dict[str, Any], display_mode: str = "icon") -> str:
        piece_ids = [str(p) for p in (suit.get("piece_ids") or suit.get("cloth_ids") or []) if p]
        if not piece_ids:
            return ""
        priority = {"连衣裙": 0, "上衣": 1, "外套": 2, "发型": 3}
        best_pid = piece_ids[0]
        best_rank = 99
        for pid in piece_ids:
            info = self.store.all_by_id.get(pid)
            if not info:
                continue
            rk = priority.get(str(info.get("category_name") or ""), 50)
            if rk < best_rank:
                best_rank = rk
                best_pid = pid
        if display_mode == "onbody" and has_image("details", f"{best_pid}.webp"):
            return f"/images/details/{best_pid}.webp"
        return f"/images/clothes/{best_pid}.webp"

    def search_suits_catalog(self, params: dict[str, Any]) -> dict[str, Any]:
        try:
            self.store.reload(force=False)
            kw = str(params.get("search") or "").strip().lower()
            owned_filter = str(params.get("owned_filter") or "all").strip().lower()
            display_mode = str(params.get("display_mode") or self.app_settings.get("display_image_mode", "onbody"))
            rarity_set: set[int] = set()
            for rv in (params.get("rarities") or []):
                s = str(rv or "").strip()
                if s and s[0].isdigit():
                    rarity_set.add(int(s[0]))
            style_set = {str(x).strip() for x in (params.get("styles") or []) if str(x).strip()}
            source_set = {str(x).strip() for x in (params.get("sources") or []) if str(x).strip()}
            page = max(1, int(params.get("page", 1) or 1))
            page_size = max(12, min(120, int(params.get("page_size", 36) or 36)))
            loc = get_item_locale_manager()
            lang = self.effective_item_lang()

            results: list[dict[str, Any]] = []
            for s in self.store.suits_list:
                sid = str(s.get("id") or "")
                parts = [str(p) for p in (s.get("piece_ids") or s.get("cloth_ids") or []) if p]
                if not sid or not parts:
                    continue
                owned_cnt = sum(1 for pid in parts if pid in self.store.my_by_id)
                total_cnt = len(parts)
                completed = owned_cnt >= total_cnt
                if owned_filter in ("complete", "owned") and not completed:
                    continue
                if owned_filter == "partial" and not (0 < owned_cnt < total_cnt):
                    continue
                if owned_filter == "my" and owned_cnt == 0:
                    continue
                if owned_filter == "unowned" and owned_cnt > 0:
                    continue
                q_val = int(s.get("quality") or 0)
                first_piece = self.store.all_by_id.get(parts[0]) or {}
                rar = int(first_piece.get("version") or first_piece.get("rarity") or (5 if q_val >= 8 else (4 if q_val >= 5 else 3)))
                if rarity_set and rar not in rarity_set:
                    continue
                style_zh = str(s.get("style_zh") or "")
                if style_set and style_zh not in style_set:
                    continue
                sources_zh = [str(x) for x in (s.get("sources_zh") or []) if x]
                if source_set and not (source_set & set(sources_zh)):
                    continue
                orig_nm = str(s.get("name") or "")
                nm = loc.suit_name(sid, lang, orig_nm)
                if kw:
                    hit = kw in f"{nm} {orig_nm} {s.get('name_en', '')} {sid}".lower() or loc.suit_matches_query(sid, kw)
                    if not hit:
                        hit = any(
                            kw in str((self.store.all_by_id.get(pid) or {}).get("name", "")).lower()
                            or loc.item_matches_query(pid, kw)
                            for pid in parts
                        )
                    if not hit:
                        continue
                results.append({
                    "id": sid,
                    "name": nm,
                    "rarity": rar,
                    "style": style_zh,
                    "sources": _localize_sources(sources_zh, lang),
                    "total_pieces": total_cnt,
                    "owned_pieces": owned_cnt,
                    "completed": completed,
                    "thumb_url": self._pick_suit_thumb(s, display_mode),
                })

            results.sort(key=lambda x: (-int(x["completed"]), -x["rarity"], -x["owned_pieces"], x["name"]))
            total = len(results)
            total_pages = max(1, (total + page_size - 1) // page_size)
            page = min(page, total_pages)
            start = (page - 1) * page_size
            return {
                "ok": True,
                "items": results[start : start + page_size],
                "total": total,
                "page": page,
                "page_size": page_size,
                "total_pages": total_pages,
            }
        except Exception as exc:
            return {"ok": False, "error": str(exc), "items": [], "total": 0, "page": 1, "total_pages": 1}

    def get_suit_detail_for_manual(self, suit_id: str) -> dict[str, Any]:
        try:
            self.store.reload(force=False)
            sid = str(suit_id or "").strip()
            suit = next((s for s in self.store.suits_list if str(s.get("id") or "") == sid), None)
            if not suit:
                return {"ok": False, "error": t_ui("err.suit_not_found")}
            loc = get_item_locale_manager()
            lang = self.effective_item_lang()
            parts = [str(p) for p in (suit.get("piece_ids") or suit.get("cloth_ids") or []) if p]
            pieces_out: list[dict[str, Any]] = []
            owned_cnt = 0
            for pid in parts:
                info = self.store.all_by_id.get(pid)
                if not info:
                    continue
                my_rec = self.store.my_by_id.get(pid)
                is_owned = my_rec is not None
                if is_owned:
                    owned_cnt += 1
                cname = str(info.get("category_name") or "")
                pieces_out.append({
                    "id": pid,
                    "name": loc.item_name(pid, lang, str(info.get("name") or pid)),
                    "category_name": cname,
                    "category_label": loc.category_name(cname, lang),
                    "thumb_url": f"/images/clothes/{pid}.webp",
                    "owned": is_owned,
                    "glowed_up": bool(my_rec.get("glowed_up")) if my_rec else False,
                    "evolution_stage": int(my_rec.get("evolution_stage", 0) or 0) if my_rec else 0,
                    "has_glow_up": bool(isinstance(info.get("glow_up"), dict) and info["glow_up"].get("id")),
                    "max_evo": max((int(ev.get("stage", 0) or 0) for ev in (info.get("evolutions") or [])), default=0),
                })
            return {
                "ok": True,
                "suit": {
                    "id": sid,
                    "name": loc.suit_name(sid, lang, str(suit.get("name") or sid)),
                    "style": str(suit.get("style_zh") or ""),
                    "sources": _localize_sources(suit.get("sources_zh") or [], lang),
                    "total_pieces": len(pieces_out),
                    "owned_pieces": owned_cnt,
                    "completed": bool(pieces_out) and owned_cnt >= len(pieces_out),
                    "thumb_url": self._pick_suit_thumb(suit, str(self.app_settings.get("display_image_mode", "onbody"))),
                },
                "pieces": pieces_out,
            }
        except Exception as exc:
            return {"ok": False, "error": str(exc)}

    def save_manual_suit_ownership(self, payload: dict[str, Any]) -> dict[str, Any]:
        try:
            sid = str(payload.get("suit_id") or "").strip()
            pieces_in = payload.get("pieces") or []
            if not isinstance(pieces_in, list):
                return {"ok": False, "error": t_ui("err.invalid_params")}
            self.store.reload(force=True)
            ap = get_account_paths()
            account_items = self._load_wardrobe_dict(ap)
            changed = 0
            for p in pieces_in:
                if not isinstance(p, dict):
                    continue
                cid = str(p.get("cloth_id") or "").strip()
                base_cloth = self.store.all_by_id.get(cid)
                if not base_cloth:
                    continue
                owned = bool(p.get("owned", False))
                prev_it = account_items.get(cid)
                if not owned:
                    if cid in account_items:
                        account_items.pop(cid, None)
                        sync_overrides_from_manual_edit(
                            ap.manual_overrides_json, base_cloth, prev_it, False, False, 0
                        )
                        prune_fingerprints_for_item(ap.card_fingerprints_json, "cloth", cid, None)
                        changed += 1
                else:
                    glow = bool(p.get("glowed_up", False)) and bool(
                        isinstance(base_cloth.get("glow_up"), dict) and base_cloth["glow_up"].get("id")
                    )
                    max_evo = max((int(ev.get("stage", 0) or 0) for ev in (base_cloth.get("evolutions") or [])), default=0)
                    evo = max(0, min(max_evo, int(p.get("evolution_stage", 0) or 0)))
                    account_items[cid] = self._normalize_cloth_entry(
                        base_cloth, prev_it, glow, evo
                    )
                    sync_overrides_from_manual_edit(
                        ap.manual_overrides_json, base_cloth, prev_it, True, glow, evo
                    )
                    prune_fingerprints_for_item(
                        ap.card_fingerprints_json,
                        "cloth",
                        cid,
                        account_items[cid].get("owned_icon_ids") or [cid],
                    )
                    changed += 1
            self._write_wardrobe_files(ap, account_items)
            self.store.reload(force=True)
            self._push_stats()
            detail = self.get_suit_detail_for_manual(sid) if sid else {"ok": True}
            return {
                "ok": True,
                "changed": changed,
                "detail": detail,
                "message": t_ui("err.suit_batch_updated", n=changed),
            }
        except Exception as exc:
            return {"ok": False, "error": str(exc)}

    def save_manual_cloth_ownership(self, payload: dict[str, Any]) -> dict[str, Any]:
        try:
            cid = str(payload.get("cloth_id") or "").strip()
            owned = bool(payload.get("owned", False))
            glowed_up = bool(payload.get("glowed_up", False))
            evo_stage = int(payload.get("evolution_stage", 0) or 0)
            self.store.reload(force=True)
            base_cloth = self.store.all_by_id.get(cid)
            if not base_cloth:
                return {"ok": False, "error": t_ui("err.cloth_not_in_catalog")}
            ap = get_account_paths()
            account_items = self._load_wardrobe_dict(ap)
            prev_entry = account_items.get(cid)
            loc = get_item_locale_manager()
            lang = self.effective_item_lang()
            disp_nm = loc.item_name(cid, lang, str(base_cloth.get("name") or cid))
            if not owned:
                account_items.pop(cid, None)
                sync_overrides_from_manual_edit(
                    ap.manual_overrides_json, base_cloth, prev_entry, False, False, 0
                )
                prune_fingerprints_for_item(ap.card_fingerprints_json, "cloth", cid, None)
                msg = t_ui("manual.msg_set_unowned", name=disp_nm)
            else:
                account_items[cid] = self._normalize_cloth_entry(
                    base_cloth, prev_entry, glowed_up, evo_stage
                )
                sync_overrides_from_manual_edit(
                    ap.manual_overrides_json, base_cloth, prev_entry, True, glowed_up, evo_stage
                )
                prune_fingerprints_for_item(
                    ap.card_fingerprints_json,
                    "cloth",
                    cid,
                    account_items[cid].get("owned_icon_ids") or [cid],
                )
                msg = t_ui("manual.msg_saved_status", name=disp_nm)
            self._write_wardrobe_files(ap, account_items)
            self.store.reload(force=True)
            self._push_stats()
            detail = self.store.get_cloth_detail(cid, item_lang=self.effective_item_lang())
            return {"ok": True, "message": msg, "detail": detail}
        except Exception as exc:
            return {"ok": False, "error": str(exc)}

    # ---------- §5 手动修正记忆（待确认名单）管理 API ----------
    def get_manual_overrides(self) -> dict[str, Any]:
        try:
            self.store.reload(force=False)
            ap = get_account_paths()
            data = load_manual_overrides(ap.manual_overrides_json)
            loc = get_item_locale_manager()
            lang = self.effective_item_lang()
            out_entries: list[dict[str, Any]] = []
            for e in data.get("entries") or []:
                bid = str(e.get("base_id") or "")
                fid = e.get("form_id")
                scope = str(e.get("scope") or "item")
                evo_st = int(e.get("evo_stage", 0) or 0)
                kind = "makeup" if str(e.get("kind") or "").strip() == "makeup" else "cloth"
                if kind == "makeup":
                    # 妆容条目查妆容库：名字/分类/缩略图走妆容规则，避免按服装渲染裂图
                    mk = self.makeup_store.all_by_id.get(bid) or {}
                    item_name = loc.item_name(bid, lang, str(mk.get("name") or bid))
                    form_name = ""
                    cname = str(mk.get("category_name") or "")
                    thumb_url = f"/images/makeups/{bid}.webp"
                else:
                    base_c = self.store.all_by_id.get(bid) or {}
                    item_name = loc.item_name(bid, lang, str(base_c.get("name") or bid))
                    form_name = loc.item_name(fid, lang, str(fid)) if fid else ""
                    cname = str(base_c.get("category_name") or "")
                    thumb_id = str(fid) if fid else bid
                    thumb_url = f"/images/clothes/{thumb_id}.webp"
                out_entries.append(
                    {
                        "kind": kind,
                        "base_id": bid,
                        "form_id": fid,
                        "scope": scope,
                        "evo_stage": evo_st,
                        "removed_at": str(e.get("removed_at") or ""),
                        "score_at_removal": float(e.get("score_at_removal", 0.0) or 0.0),
                        "item_name": item_name,
                        "form_name": form_name,
                        "category_label": loc.category_name(cname, lang) if cname else "",
                        "thumb_url": thumb_url,
                    }
                )
            out_entries.sort(key=lambda x: x.get("removed_at") or "", reverse=True)
            return {"ok": True, "count": len(out_entries), "entries": out_entries}
        except Exception as exc:
            return {"ok": False, "error": str(exc), "count": 0, "entries": []}

    def remove_manual_override(self, payload: dict[str, Any]) -> dict[str, Any]:
        try:
            ap = get_account_paths()
            bid = str(payload.get("base_id") or "").strip()
            scope = str(payload.get("scope") or "").strip()
            evo_st = int(payload.get("evo_stage", 0) or 0)
            if not bid or scope not in ("item", "glow", "evo"):
                return {"ok": False, "error": t_ui("err.invalid_params")}
            kind_raw = payload.get("kind")
            kind = ("makeup" if str(kind_raw).strip() == "makeup" else "cloth") if kind_raw is not None else None
            remove_override_entry(ap.manual_overrides_json, bid, scope, evo_st, kind=kind)
            return self.get_manual_overrides()
        except Exception as exc:
            return {"ok": False, "error": str(exc)}

    def clear_manual_overrides(self, payload: dict[str, Any] | None = None) -> dict[str, Any]:
        try:
            ap = get_account_paths()
            kind_raw = (payload or {}).get("kind")
            if kind_raw is None:
                clear_all_overrides(ap.manual_overrides_json)
                return {"ok": True, "count": 0, "entries": []}
            kind = "makeup" if str(kind_raw).strip() == "makeup" else "cloth"
            clear_all_overrides(ap.manual_overrides_json, kind=kind)
            return self.get_manual_overrides()
        except Exception as exc:
            return {"ok": False, "error": str(exc)}

    # ---------- §8 录入模式同步 API ----------
    def set_record_mode_from_ui(self, mode: str) -> dict[str, Any]:
        norm = "incremental" if str(mode or "").strip() == "incremental" else "full"
        self.app_settings["record_mode"] = norm
        self._save_app_settings_file()
        if self.overlay.ball:
            self.overlay.post(lambda _m=norm: self.overlay.ball.set_record_mode(_m))
        self._eval_js(
            f"window.__nikki_on_record_mode_change && window.__nikki_on_record_mode_change({json.dumps(norm)});"
        )
        return {"ok": True, "record_mode": norm}

    # ---------- 套装图鉴（Compendium，基于 3.0.5 suits.json + outfits 立绘 + 配套妆容） ----------
    def _outfit_img_url(self, oid: str, fallback_suit: dict[str, Any]) -> str:
        soid = str(oid or "").strip()
        if soid and has_image("outfits", f"{soid}.webp"):
            return f"/images/outfits/{soid}.webp"
        return self._pick_suit_thumb(fallback_suit, "icon")

    def _compute_suit_progress(self, suit: dict[str, Any]) -> dict[str, Any]:
        parts = [str(p) for p in (suit.get("piece_ids") or suit.get("cloth_ids") or []) if p]
        total_cnt = len(parts)
        owned_cnt = 0
        glow_cnt = 0
        evo_stages: list[int] = []
        max_possible_evo = 0
        has_glow_suit = False
        for pid in parts:
            info = self.store.all_by_id.get(pid)
            if info:
                if isinstance(info.get("glow_up"), dict) and info["glow_up"].get("id"):
                    has_glow_suit = True
                me = max((int(ev.get("stage", 0) or 0) for ev in (info.get("evolutions") or [])), default=0)
                if me > max_possible_evo:
                    max_possible_evo = me
            my_rec = self.store.my_by_id.get(pid)
            if my_rec:
                owned_cnt += 1
                if my_rec.get("glowed_up"):
                    glow_cnt += 1
                evo_stages.append(int(my_rec.get("evolution_stage", 0) or 0))
            else:
                evo_stages.append(0)
        completed = total_cnt > 0 and owned_cnt >= total_cnt
        glowed_all = completed and has_glow_suit and glow_cnt >= total_cnt
        achieved_evo = 0
        if completed and evo_stages:
            for st in (3, 2, 1):
                if sum(1 for e in evo_stages if e >= st) >= max(1, int(total_cnt * 0.7)):
                    achieved_evo = st
                    break

        # 配套妆容统计（关联 3.0.5 makeup_set_ids / all_makeup_set_ids）
        mk_set_ids = [str(x) for x in (suit.get("all_makeup_set_ids") or suit.get("makeup_set_ids") or []) if x]
        mk_total = 0
        mk_owned = 0
        seen_mids: set[str] = set()
        for msid in mk_set_ids:
            mset = self.makeup_store.sets_by_id.get(msid)
            if not mset:
                continue
            for mid in mset.get("piece_ids") or []:
                smid = str(mid)
                if smid in seen_mids:
                    continue
                seen_mids.add(smid)
                mk_total += 1
                if smid in self.makeup_store.my_by_id:
                    mk_owned += 1

        # 确定图鉴卡片展示的最高已解锁立绘与徽章类型
        sid = str(suit.get("id") or "")
        variants = suit.get("variants") if isinstance(suit.get("variants"), list) else []
        display_oid = sid
        if achieved_evo > 0:
            v_match = next((v for v in variants if isinstance(v, dict) and int(v.get("evolution_stage", 0) or 0) == achieved_evo), None)
            if v_match and v_match.get("id"):
                display_oid = str(v_match["id"])
            badge_type = f"evo{achieved_evo}"
        elif glowed_all:
            v_glow = next((v for v in variants if isinstance(v, dict) and v.get("glow_up")), None)
            if v_glow and v_glow.get("id"):
                display_oid = str(v_glow["id"])
            badge_type = "glow"
        elif completed:
            badge_type = "base"
        elif owned_cnt > 0:
            badge_type = "partial"
        else:
            badge_type = "unowned"

        return {
            "total_pieces": total_cnt,
            "owned_pieces": owned_cnt,
            "completed": completed,
            "glowed_all": glowed_all,
            "achieved_evo": achieved_evo,
            "max_possible_evo": max_possible_evo,
            "makeup_total": mk_total,
            "makeup_owned": mk_owned,
            "has_makeup": mk_total > 0,
            "badge_type": badge_type,
            "display_oid": display_oid,
        }

    def query_compendium_suits(self, params: dict[str, Any]) -> dict[str, Any]:
        try:
            self.store.reload(force=False)
            self.makeup_store.reload(force=False)
            kw = str(params.get("search") or "").strip().lower()
            owned_filter = str(params.get("owned_filter") or "all").strip().lower()
            rarity_filter = str(params.get("rarity") or "all").strip().lower()
            source_group = str(params.get("source_group") or "all").strip()
            has_mk_only = bool(params.get("has_makeup_only", False))
            page = max(1, int(params.get("page", 1) or 1))
            page_size = max(15, min(120, int(params.get("page_size", 40) or 40)))
            loc = get_item_locale_manager()
            lang = self.effective_item_lang()

            all_stats = {"total": 0, "completed": 0, "star5_total": 0, "star5_completed": 0, "star4_total": 0, "star4_completed": 0}
            results: list[dict[str, Any]] = []

            for s in self.store.suits_list:
                sid = str(s.get("id") or "")
                parts = [str(p) for p in (s.get("piece_ids") or s.get("cloth_ids") or []) if p]
                if not sid or not parts:
                    continue
                q_val = int(s.get("quality") or 0)
                first_piece = self.store.all_by_id.get(parts[0]) or {}
                rar = int(first_piece.get("version") or first_piece.get("rarity") or (5 if q_val >= 8 else (4 if q_val >= 5 else 3)))
                is_miracle = (q_val == 8 or rar == 8)
                prog = self._compute_suit_progress(s)

                all_stats["total"] += 1
                if prog["completed"]:
                    all_stats["completed"] += 1
                if rar == 5 or is_miracle:
                    all_stats["star5_total"] += 1
                    if prog["completed"]:
                        all_stats["star5_completed"] += 1
                elif rar == 4:
                    all_stats["star4_total"] += 1
                    if prog["completed"]:
                        all_stats["star4_completed"] += 1

                if rarity_filter == "5" and not (rar == 5 or is_miracle):
                    continue
                elif rarity_filter == "4" and rar != 4:
                    continue
                elif rarity_filter == "3" and rar != 3:
                    continue
                elif rarity_filter == "8" and not is_miracle:
                    continue

                if owned_filter == "complete" and not prog["completed"]:
                    continue
                elif owned_filter == "partial" and not (0 < prog["owned_pieces"] < prog["total_pieces"]):
                    continue
                elif owned_filter == "unowned" and prog["owned_pieces"] > 0:
                    continue
                elif owned_filter == "owned_any" and prog["owned_pieces"] == 0:
                    continue

                if has_mk_only and not prog["has_makeup"]:
                    continue

                sources_zh = [str(x) for x in (s.get("sources_zh") or []) if x]
                sgroups = _classify_source_groups(sources_zh)
                if source_group and source_group != "all" and source_group not in sgroups:
                    continue

                orig_nm = str(s.get("name") or "")
                nm = loc.suit_name(sid, lang, orig_nm)
                if kw:
                    hit = kw in f"{nm} {orig_nm} {s.get('name_en', '')} {sid}".lower() or loc.suit_matches_query(sid, kw)
                    if not hit:
                        # 匹配套装各变体名（四语）
                        for v in s.get("variants") or []:
                            if isinstance(v, dict) and v.get("id"):
                                vid = str(v["id"])
                                if kw in str(v.get("name", "")).lower() or loc.suit_matches_query(vid, kw):
                                    hit = True
                                    break
                    if not hit:
                        # 匹配套装内部件原名/形态名（四语）
                        for pid in parts:
                            p_obj = self.store.all_by_id.get(pid) or {}
                            if (
                                kw in str(p_obj.get("name", "")).lower()
                                or loc.item_matches_query(pid, kw)
                                or bool(loc.find_matching_variant_name(p_obj, kw, lang))
                            ):
                                hit = True
                                break
                    if not hit:
                        continue

                results.append(
                    {
                        "id": sid,
                        "name": nm,
                        "rarity": rar,
                        "quality": q_val,
                        "version": str(s.get("version") or ""),
                        "style_zh": str(s.get("style_zh") or ""),
                        "style_label": loc.style_name(str(s.get("style_zh") or ""), lang),
                        "sources": _localize_sources(sources_zh, lang),
                        "source_groups": sgroups,
                        "img_url": self._outfit_img_url(prog["display_oid"], s),
                        "base_img_url": self._outfit_img_url(sid, s),
                        "has_outfit_image": has_image("outfits", f"{prog['display_oid']}.webp") or has_image("outfits", f"{sid}.webp"),
                        "variant_count": len(s.get("variants") or []),
                        **prog,
                    }
                )

            results.sort(
                key=lambda x: (
                    -int(x["completed"]),
                    -int(x["achieved_evo"]),
                    -int(x["glowed_all"]),
                    -int(x["rarity"]),
                    -int(x["owned_pieces"]),
                    x["name"],
                )
            )
            total = len(results)
            total_pages = max(1, (total + page_size - 1) // page_size)
            page = min(page, total_pages)
            start = (page - 1) * page_size
            return {
                "ok": True,
                "stats": all_stats,
                "items": results[start : start + page_size],
                "total": total,
                "page": page,
                "page_size": page_size,
                "total_pages": total_pages,
            }
        except Exception as exc:
            return {"ok": False, "error": str(exc), "items": [], "total": 0, "page": 1, "total_pages": 1}

    def get_compendium_suit_detail(self, suit_id: str) -> dict[str, Any]:
        try:
            self.store.reload(force=False)
            self.makeup_store.reload(force=False)
            sid = str(suit_id or "").strip()
            suit = next((s for s in self.store.suits_list if str(s.get("id") or "") == sid), None)
            if not suit:
                return {"ok": False, "error": t_ui("err.suit_not_found")}
            loc = get_item_locale_manager()
            lang = self.effective_item_lang()
            prog = self._compute_suit_progress(suit)
            parts = [str(p) for p in (suit.get("piece_ids") or suit.get("cloth_ids") or []) if p]
            first_piece = self.store.all_by_id.get(parts[0]) if parts else {}
            q_val = int(suit.get("quality") or 0)
            rar = int((first_piece or {}).get("version") or (first_piece or {}).get("rarity") or (5 if q_val >= 8 else (4 if q_val >= 5 else 3)))

            # 1. 套装形态列表（原色 + 焕新 + 进化 1~3，带独立立绘与四语文案）
            desc_fallback = str(suit.get("description_en") or "") if lang == "en" else str(suit.get("description_zh") or suit.get("description_en") or "")
            forms_out: list[dict[str, Any]] = [
                {
                    "id": sid,
                    "name": loc.suit_name(sid, lang, str(suit.get("name") or sid)),
                    "variant_type": "base",
                    "glow_up": False,
                    "evolution_stage": 0,
                    "description": loc.suit_description(sid, lang, desc_fallback),
                    "img_url": self._outfit_img_url(sid, suit),
                    "unlocked": prog["completed"],
                }
            ]
            for v in suit.get("variants") or []:
                if not isinstance(v, dict) or not v.get("id"):
                    continue
                vid = str(v["id"])
                is_g = bool(v.get("glow_up"))
                ev_st = int(v.get("evolution_stage", 0) or 0)
                v_desc_fb = str(v.get("description_en") or "") if lang == "en" else str(v.get("description_zh") or v.get("description_en") or "")
                unlocked_v = prog["glowed_all"] if is_g else (ev_st > 0 and prog["achieved_evo"] >= ev_st)
                forms_out.append(
                    {
                        "id": vid,
                        "name": loc.suit_name(vid, lang, str(v.get("name") or vid)),
                        "variant_type": str(v.get("variant_type") or ("glow_up" if is_g else f"evolution_{ev_st}")),
                        "glow_up": is_g,
                        "evolution_stage": ev_st,
                        "description": loc.suit_description(vid, lang, v_desc_fb),
                        "img_url": self._outfit_img_url(vid, suit),
                        "unlocked": unlocked_v,
                    }
                )

            # 2. 分区一：服装部件列表
            clothes_out: list[dict[str, Any]] = []
            for pid in parts:
                info = self.store.all_by_id.get(pid)
                if not info:
                    continue
                my_rec = self.store.my_by_id.get(pid)
                cname = str(info.get("category_name") or "")
                clothes_out.append(
                    {
                        "id": pid,
                        "name": loc.item_name(pid, lang, str(info.get("name") or pid)),
                        "category_name": cname,
                        "category_label": loc.category_name(cname, lang),
                        "owned": my_rec is not None,
                        "glowed_up": bool(my_rec.get("glowed_up")) if my_rec else False,
                        "evolution_stage": int(my_rec.get("evolution_stage", 0) or 0) if my_rec else 0,
                        "has_glow_up": bool(isinstance(info.get("glow_up"), dict) and info["glow_up"].get("id")),
                        "max_evo": max((int(ev.get("stage", 0) or 0) for ev in (info.get("evolutions") or [])), default=0),
                        "thumb_url": f"/images/clothes/{pid}.webp",
                    }
                )

            # 3. 分区二：配套妆容列表（按妆容套装分组，每组展示 5 部位单品及拥有状态）
            mk_groups: list[dict[str, Any]] = []
            mk_set_ids = [str(x) for x in (suit.get("all_makeup_set_ids") or suit.get("makeup_set_ids") or []) if x]
            for msid in mk_set_ids:
                mset = self.makeup_store.sets_by_id.get(msid)
                if not mset:
                    continue
                mk_pieces: list[dict[str, Any]] = []
                g_owned = 0
                for mid in mset.get("piece_ids") or []:
                    smid = str(mid)
                    minf = self.makeup_store.all_by_id.get(smid)
                    if not minf:
                        continue
                    is_m_own = smid in self.makeup_store.my_by_id
                    if is_m_own:
                        g_owned += 1
                    mcat = str(minf.get("category_name") or "")
                    mk_pieces.append(
                        {
                            "id": smid,
                            "name": loc.makeup_name(smid, lang, str(minf.get("name") or smid)),
                            "category_name": mcat,
                            "category_label": loc.category_name(mcat, lang),
                            "owned": is_m_own,
                            "is_evolved": bool(minf.get("is_evolved")),
                            "thumb_url": f"/images/makeups/{smid}.webp",
                        }
                    )
                if mk_pieces:
                    mk_groups.append(
                        {
                            "set_id": msid,
                            "set_name": loc.makeup_name(msid, lang, str(mset.get("name") or msid)),
                            "owned_count": g_owned,
                            "total_count": len(mk_pieces),
                            "pieces": mk_pieces,
                        }
                    )

            tag_labels = [loc.tag_name(t, lang) for t in (suit.get("tag_ids") or [])]
            return {
                "ok": True,
                "suit": {
                    "id": sid,
                    "name": loc.suit_name(sid, lang, str(suit.get("name") or sid)),
                    "rarity": rar,
                    "quality": q_val,
                    "version": str(suit.get("version") or ""),
                    "style_label": loc.style_name(str(suit.get("style_zh") or ""), lang),
                    "tags": tag_labels,
                    "sources": _localize_sources(suit.get("sources_zh") or [], lang),
                    **prog,
                },
                "forms": forms_out,
                "clothes_pieces": clothes_out,
                "makeup_groups": mk_groups,
            }
        except Exception as exc:
            return {"ok": False, "error": str(exc)}

    def save_manual_makeup_ownership(self, payload: dict[str, Any]) -> dict[str, Any]:
        try:
            mid = str(payload.get("makeup_id") or "").strip()
            owned = bool(payload.get("owned", False))
            self.makeup_store.reload(force=True)
            mk_info = self.makeup_store.all_by_id.get(mid)
            if not mk_info:
                return {"ok": False, "error": t_ui("err.mk_not_in_catalog")}
            ap = get_account_paths()
            account_items = self._load_makeups_dict(ap)
            prev_mk_entry = account_items.get(mid)
            if not owned:
                account_items.pop(mid, None)
                sync_makeup_override_from_manual_edit(ap.manual_overrides_json, mid, prev_mk_entry, False)
                prune_fingerprints_for_item(ap.card_fingerprints_json, "makeup", mid, None)
                loc = get_item_locale_manager()
                disp_nm = loc.makeup_name(mid, self.effective_item_lang(), str(mk_info.get("name") or mid))
                msg = t_ui("manual.msg_set_unowned", name=disp_nm)
            else:
                entry = dict(account_items.get(mid) or mk_info)
                entry["owned"] = True
                entry["max_score"] = float(entry.get("max_score", 0.0) or 0.0)
                account_items[mid] = entry
                sync_makeup_override_from_manual_edit(ap.manual_overrides_json, mid, prev_mk_entry, True)
                loc = get_item_locale_manager()
                disp_nm = loc.makeup_name(mid, self.effective_item_lang(), str(mk_info.get("name") or mid))
                msg = t_ui("manual.msg_saved_status", name=disp_nm)
            self._write_makeups_files(ap, account_items)
            self.makeup_store.reload(force=True)
            self._push_stats()
            detail = self.makeup_store.get_detail(mid, item_lang=self.effective_item_lang())
            return {"ok": True, "message": msg, "detail": detail}
        except Exception as exc:
            return {"ok": False, "error": str(exc)}

    def get_accounts(self) -> dict[str, Any]:
        return _acc_list_with_stats()

    def create_account(self, name: str = "", region: str = "cn") -> dict[str, Any]:
        return _acc_create(name=name, region=region)

    def switch_account(self, account_id: str) -> dict[str, Any]:
        if self.busy or self.makeup_busy or self._updating or self.capture.is_running():
            return {"ok": False, "error": t_ui("err.busy_switch_account")}
        res = _acc_switch(account_id)
        if not res.get("ok"):
            return res
        self.store.reload(force=True)
        self.makeup_store.reload(force=True)
        self.warehouse_store.reload()
        try:
            _sw_ap = get_account_paths()
            _prune_old_capture_dirs(_sw_ap.captures_dir, keep=1)
            _prune_old_capture_dirs(_sw_ap.captures_makeup_dir, keep=1)
        except Exception:
            pass
        self._push_stats()
        return res

    def rename_account(self, account_id: str, name: str) -> dict[str, Any]:
        return _acc_rename(account_id, name)

    def delete_account(self, account_id: str) -> dict[str, Any]:
        if self.busy or self.makeup_busy or self._updating or self.capture.is_running():
            return {"ok": False, "error": t_ui("err.busy_delete_account")}
        res = _acc_delete(account_id)
        if not res.get("ok"):
            return res
        self.store.reload(force=True)
        self.makeup_store.reload(force=True)
        self.warehouse_store.reload()
        self._push_stats()
        return res

    def open_makeup_captures_dir(self) -> None:
        d = get_account_paths().captures_makeup_dir
        d.mkdir(parents=True, exist_ok=True)
        os.startfile(str(d))

    def preview_cleanup_old_makeup_captures(self) -> dict[str, Any]:
        if self.capture.is_running() or self.makeup_busy:
            return {"can_clean": False, "message": self._ui_text("当前有妆容录入或匹配任务正在进行，请完成后再清理。", "目前有妝容錄入或匹配任務正在進行，請完成後再清理。", "Makeup capture or matching is running. Please wait until it finishes.", "メイクのスキャン/照合が実行中です。完了後に整理してください。")}
        cap_dir = get_account_paths().captures_makeup_dir
        if not cap_dir.exists():
            return {"can_clean": False, "message": self._ui_text("暂无任何妆容录入数据。", "暫無任何妝容錄入資料。", "No makeup capture data found.", "メイクのスキャンデータがありません。")}
        dirs = sorted([d for d in cap_dir.iterdir() if d.is_dir()])
        if len(dirs) <= 1:
            return {"can_clean": False, "message": self._ui_text("当前仅有一份最新妆容录入，无需清理。", "目前僅有一份最新妝容錄入，無需清理。", "Only the latest makeup capture exists; nothing to clean.", "最新のスキャン1件のみのため、整理は不要です。")}
        return {"can_clean": True, "latest": dirs[-1].name, "old_count": len(dirs) - 1}

    def execute_cleanup_old_makeup_captures(self) -> dict[str, Any]:
        if self.capture.is_running() or self.makeup_busy:
            return {"ok": False, "message": t_ui("err.clean_mk_busy")}
        cap_dir = get_account_paths().captures_makeup_dir
        if not cap_dir.exists():
            return {"ok": False, "message": t_ui("err.clean_mk_none")}
        dirs = sorted([d for d in cap_dir.iterdir() if d.is_dir()])
        if len(dirs) <= 1:
            return {"ok": False, "message": t_ui("err.clean_mk_only_one")}
        latest = dirs[-1]
        removed = 0
        for d in dirs[:-1]:
            try:
                shutil.rmtree(d)
                removed += 1
            except Exception:
                pass
        msg = f"已清理 {removed} 份旧妆容录入，仅保留最新 {latest.name}"
        self.update_makeup_progress(100.0, msg)
        return {"ok": True, "message": msg}

    def get_filter_options(self) -> dict[str, Any]:
        if not TAG_NAMES:
            load_tag_names()
        tags = ["全部标签"] + [TAG_NAMES[k] for k in sorted(TAG_NAMES.keys())]
        return {
            "categories": list(CAT_FILTER_OPTIONS),
            "rarities": list(RARITY_FILTER_OPTIONS),
            "tags": tags,
            "source_groups": list(SOURCE_GROUP_OPTIONS),
        }

    def query_gallery(self, params: dict[str, Any]) -> dict[str, Any]:
        page, page_size = self._clamp_paging(params or {})
        return self.store.query(
            source=params.get("source", "my"),
            cat=params.get("cat", "全部"),
            rarity=params.get("rarity", "全部星级"),
            tag=params.get("tag", "全部标签"),
            search=params.get("search", ""),
            page=page,
            page_size=page_size,
            force=bool(params.get("force", False)),
            rarities=params.get("rarities"),
            tags=params.get("tags"),
            tag_mode=params.get("tag_mode", "any"),
            user_meta=self.warehouse_store.get_user_meta(),
            source_groups=params.get("source_groups"),
            item_lang=self.effective_item_lang(),
        )

    def get_cloth_detail(self, cloth_id: str) -> dict[str, Any] | None:
        d = self.store.get_cloth_detail(cloth_id, item_lang=self.effective_item_lang())
        if not d:
            return None
        loc = get_item_locale_manager()
        lang = self.effective_item_lang()
        loc_name = loc.item_name(cloth_id, lang, d.get("name", ""))
        d["name"] = loc_name
        if d.get("category_name"):
            d["category_label"] = loc.category_name(d["category_name"], lang)
        if d.get("style_zh"):
            d["style_label"] = loc.style_name(d["style_zh"], lang)
        if d.get("tag_ids") and lang != "zh":
            d["tags_zh"] = [loc.tag_name(tid, lang) for tid in d["tag_ids"]]
        if isinstance(d.get("dye_palettes"), dict) and lang != "zh":
            for _tk, plist in d["dye_palettes"].items():
                if isinstance(plist, list):
                    for p in plist:
                        if isinstance(p, dict) and p.get("id") is not None:
                            p["name"] = loc.palette_name(p["id"], lang, p.get("name", ""))
        meta = self.warehouse_store.get_user_meta()
        cname = str(((meta.get("custom_names") or {}).get("cloth") or {}).get(str(cloth_id)) or "")
        favs = set((meta.get("favorites") or {}).get("cloth") or [])
        d["custom_name"] = cname
        d["display_name"] = cname or loc_name
        d["favorited"] = str(cloth_id) in favs
        return d

    def get_unmatched_detail(self, uid: str) -> dict[str, Any] | None:
        return self.store.get_unmatched_detail(uid, item_lang=self.effective_item_lang())

    def toggle_ball(self) -> bool:
        ball = self.overlay.ball
        if not ball:
            return False
        next_visible = not ball.visible
        if next_visible:
            self.overlay.post(ball.show)
        else:
            self.overlay.post(ball.hide)
        return next_visible

    def open_captures_dir(self) -> None:
        d = get_account_paths().captures_dir
        d.mkdir(parents=True, exist_ok=True)
        os.startfile(str(d))

    def preview_cleanup_old_captures(self) -> dict[str, Any]:
        if self.capture.is_running() or self.busy:
            return {"can_clean": False, "message": t_ui("err.clean_busy")}
        cap_dir = get_account_paths().captures_dir
        if not cap_dir.exists():
            return {"can_clean": False, "message": t_ui("err.clean_none")}
        dirs = sorted([d for d in cap_dir.iterdir() if d.is_dir()])
        if len(dirs) <= 1:
            return {"can_clean": False, "message": t_ui("err.clean_only_one")}
        return {
            "can_clean": True,
            "latest": dirs[-1].name,
            "old_count": len(dirs) - 1,
        }

    def execute_cleanup_old_captures(self) -> dict[str, Any]:
        if self.capture.is_running() or self.busy:
            return {"ok": False, "message": t_ui("err.clean_busy")}
        cap_dir = get_account_paths().captures_dir
        if not cap_dir.exists():
            return {"ok": False, "message": t_ui("err.clean_none")}
        dirs = sorted([d for d in cap_dir.iterdir() if d.is_dir()])
        if len(dirs) <= 1:
            return {"ok": False, "message": t_ui("err.clean_only_one")}
        latest = dirs[-1]
        old_dirs = dirs[:-1]
        removed = 0
        for d in old_dirs:
            try:
                shutil.rmtree(d)
                removed += 1
            except Exception:
                pass
        msg = f"已清理 {removed} 份旧录入，仅保留最新录入 {latest.name}"
        self.update_progress(100.0, msg)
        return {"ok": True, "message": msg}

    # ==================== 录入与匹配核心回调（直接复用 core/） ====================
    def show_main(self) -> None:
        w = self.window
        if w is not None:
            try:
                w.show()
                w.restore()
            except Exception:
                pass

    def _format_stream_sub(self) -> str:
        if self._active_capture_kind == "makeup":
            if self._stream_makeup_matcher is None:
                return ""
            if self._active_capture_incremental:
                return self._ui_text(
                    "单区更新录入 · 妆容逐页比对中...",
                    "單區更新錄入 · 妝容逐頁比對中...",
                    "Single update · Comparing makeup pages...",
                    "単区差分更新 · メイク逐次照合中...",
                )
            if self._mk_stream_sub == 0:
                return self._ui_text("单区录入 · 预热妆容库...", "單區錄入 · 預熱妝容庫...", "Single capture · Warming up makeup...", "単区スキャン · メイク準備中...")
            return self._ui_text(
                f"妆容匹配中 · 已完成 {self._mk_stream_done}/{self._mk_stream_sub}",
                f"妝容匹配中 · 已完成 {self._mk_stream_done}/{self._mk_stream_sub}",
                f"Makeup match · {self._mk_stream_done}/{self._mk_stream_sub} done",
                f"メイク照合 · {self._mk_stream_done}/{self._mk_stream_sub} 完了",
            )
        if self._stream_matcher is None:
            return ""
        if self._active_capture_incremental:
            return self._ui_text(
                "单区更新录入 · 服装逐页比对中...",
                "單區更新錄入 · 服裝逐頁比對中...",
                "Single update · Comparing wardrobe pages...",
                "単区差分更新 · 衣装逐次照合中...",
            )
        if self._stream_submitted == 0:
            return self._ui_text(
                "单区录入 · 后台预热服装总库...",
                "單區錄入 · 背景預熱服裝總庫...",
                "Single capture · Warming up catalog...",
                "単区スキャン · 図鑑キャッシュ準備中...",
            )
        return self._ui_text(
            f"并发匹配 {self._stream_matched_done}/{self._stream_submitted} · 复核 {self._stream_reviewed_done}",
            f"並發匹配 {self._stream_matched_done}/{self._stream_submitted} · 複核 {self._stream_reviewed_done}",
            f"Matched {self._stream_matched_done}/{self._stream_submitted} · Reviewed {self._stream_reviewed_done}",
            f"照合 {self._stream_matched_done}/{self._stream_submitted} · 確認 {self._stream_reviewed_done}",
        )

    def _on_unified_progress(self, pct: float, text: str) -> None:
        if self._active_capture_kind == "makeup":
            self.update_makeup_progress(pct, text)
        else:
            self.update_progress(pct, text)

    def update_progress(self, pct: float, text: str) -> None:
        pct_clamped = max(0.0, min(100.0, float(pct)))
        self._last_prog_pct = pct_clamped
        self._last_prog_title = text
        self._push_progress(pct_clamped, text)

        if self.overlay.ball and self._mini_prog_active and (self.capture.is_running() or self._stream_matcher is not None):
            gen = self._mini_prog_gen
            short_title = text if len(text) <= 24 else (text[:23] + "…")
            sub = self._format_stream_sub()
            self.overlay.post(
                lambda _g=gen, _p=pct_clamped, _t=short_title, _s=sub: self.overlay.ball.update_mini_progress(_p, _t, _s, gen=_g)
            )

    def update_makeup_progress(self, pct: float, text: str) -> None:
        pct_c = max(0.0, min(100.0, float(pct)))
        self._last_mk_pct = pct_c
        self._last_mk_title = text
        self._push_makeup_progress(pct_c, text)
        if self.overlay.ball and self._mini_prog_active and (self.capture.is_running() or self._stream_makeup_matcher is not None):
            gen = self._mini_prog_gen
            short_t = text if len(text) <= 24 else (text[:23] + "…")
            sub = self._format_stream_sub()
            self.overlay.post(
                lambda _g=gen, _p=pct_c, _t=short_t, _s=sub: self.overlay.ball.update_mini_progress(_p, _t, _s, gen=_g)
            )

    def _on_session_start(
        self,
        session_dir: Path,
        kind: str,
        category: str,
        incremental: bool = False,
    ) -> None:
        gen = self._mini_prog_gen
        self._mini_prog_active = True
        self._active_capture_kind = "makeup" if kind == "makeup" else "cloth"
        self._active_capture_cat = str(category or "")
        self._active_capture_incremental = bool(incremental)
        cat_disp = translate_category_display(
            f"妆容/{category}" if (kind == "makeup" and category and not category.startswith("妆容/")) else category,
            self._get_ui_lang(),
        )
        if kind == "makeup":
            self._mk_stream_done = 0
            self._mk_stream_sub = 0
            sm_mk = StreamingMakeupMatcher(
                session_dir=session_dir,
                on_folder_matched=lambda d, s, cn, _g=gen: self._on_makeup_folder_matched(d, s, cn, gen=_g),
                max_workers=3,
                incremental=incremental,
            )
            sm_mk.start()
            self._stream_makeup_matcher = sm_mk
            self.makeup_busy = True
            mode_tag = (
                self._ui_text("单区更新录入 · 预热妆容库...", "單區更新錄入 · 預熱妝容庫...", "Single update · Warming up makeup...", "単区差分更新 · メイク準備中...")
                if incremental
                else self._ui_text("单区全新录入 · 预热妆容库...", "單區全新錄入 · 預熱妝容庫...", "Single capture · Warming up makeup...", "単区新規スキャン · メイク準備中...")
            )
            init_title = self._ui_text(
                f"已锁定妆容分区：{cat_disp}",
                f"已鎖定妝容分區：{cat_disp}",
                f"Locked makeup section: {cat_disp}",
                f"メイク区分を確定：{cat_disp}",
            )
            self._last_mk_pct = 6.0
            self._last_mk_title = init_title
            self._push_makeup_progress(6.0, init_title, True)
        else:
            self._stream_matched_done = 0
            self._stream_reviewed_done = 0
            self._stream_submitted = 0
            sm = StreamingMatcher(
                session_dir=session_dir,
                on_folder_matched=lambda md, sub, cn, _g=gen: self._on_stream_folder_matched(md, sub, cn, gen=_g),
                on_folder_reviewed=lambda rd, sub, cn, st, _g=gen: self._on_stream_folder_reviewed(rd, sub, cn, st, gen=_g),
                max_workers=4,
                incremental=incremental,
            )
            sm.start()
            self._stream_matcher = sm
            self.busy = True
            mode_tag = (
                self._ui_text("单区更新录入 · 预热服装总库...", "單區更新錄入 · 預熱服裝總庫...", "Single update · Warming up catalog...", "単区差分更新 · 図鑑準備中...")
                if incremental
                else self._ui_text("单区全新录入 · 预热服装总库...", "單區全新錄入 · 預熱服裝總庫...", "Single capture · Warming up catalog...", "単区新規スキャン · 図鑑準備中...")
            )
            init_title = self._ui_text(
                f"已锁定服装分区：{cat_disp}",
                f"已鎖定服裝分區：{cat_disp}",
                f"Locked wardrobe section: {cat_disp}",
                f"衣装区分を確定：{cat_disp}",
            )
            self._last_prog_pct = 6.0
            self._last_prog_title = init_title
            self._push_progress(6.0, init_title, True)
        if self.overlay.ball:
            short_t = init_title if len(init_title) <= 24 else (init_title[:23] + "…")
            self.overlay.post(
                lambda _g=gen, _t=short_t, _m=mode_tag: self.overlay.ball.update_mini_progress(6.0, _t, _m, gen=_g)
            )

    def _wait_active_stream_ready(self) -> None:
        if self._active_capture_kind == "makeup":
            sm = self._stream_makeup_matcher
            if sm is not None:
                sm.wait_ready()
        else:
            sm = self._stream_matcher
            if sm is not None:
                sm.wait_ready()

    def _active_stream_has_existing(self) -> bool:
        if self._active_capture_kind == "makeup":
            sm = self._stream_makeup_matcher
            return bool(sm.has_existing_data()) if sm is not None else False
        sm = self._stream_matcher
        return bool(sm.has_existing_data()) if sm is not None else False

    def _on_incremental_page(self, img, cat_name: str, _page: int, page_path: Path) -> bool:
        if self._active_capture_kind == "makeup":
            sm = self._stream_makeup_matcher
            return sm.match_page_incremental(img, cat_name, page_path) if sm is not None else False
        sm = self._stream_matcher
        return sm.match_page_incremental(img, cat_name, page_path) if sm is not None else False

    def _on_category_done(self, cat_dir: Path, kind: str, canonical_cat: str) -> None:
        if kind == "makeup":
            sm = self._stream_makeup_matcher
            if sm is not None:
                self._mk_stream_sub += 1
                sm.submit_folder(cat_dir, known_cat=canonical_cat or None)
        else:
            sm = self._stream_matcher
            if sm is not None:
                self._stream_submitted += 1
                sm.submit_folder(cat_dir, known_category=canonical_cat or None)
        if self.overlay.ball and self._mini_prog_active:
            gen = self._mini_prog_gen
            sub_txt = self._format_stream_sub()
            raw_t = self._last_mk_title if kind == "makeup" else self._last_prog_title
            raw_p = self._last_mk_pct if kind == "makeup" else self._last_prog_pct
            short_t = raw_t if len(raw_t) <= 24 else (raw_t[:23] + "…")
            self.overlay.post(
                lambda _g=gen, _p=raw_p, _t=short_t, _s=sub_txt: self.overlay.ball.update_mini_progress(_p, _t, _s, gen=_g)
            )

    def _on_stream_folder_matched(self, matched_done: int, submitted: int, cat_name: str, gen: int | None = None) -> None:
        if gen is not None and (not self._mini_prog_active or gen != self._mini_prog_gen):
            return
        self._stream_matched_done = matched_done
        self._stream_submitted = max(self._stream_submitted, submitted)
        cat_disp = translate_category_display(cat_name, self._get_ui_lang())
        sub_txt = self._ui_text(
            f"匹配 {matched_done}/{submitted} · 复核 {self._stream_reviewed_done}（{cat_disp}）",
            f"匹配 {matched_done}/{submitted} · 複核 {self._stream_reviewed_done}（{cat_disp}）",
            f"Match {matched_done}/{submitted} · Review {self._stream_reviewed_done} ({cat_disp})",
            f"照合 {matched_done}/{submitted} · 確認 {self._stream_reviewed_done}（{cat_disp}）",
        )
        if self.overlay.ball and self._mini_prog_active:
            eff_gen = self._mini_prog_gen if gen is None else gen
            short_t = self._last_prog_title if len(self._last_prog_title) <= 24 else (self._last_prog_title[:23] + "…")
            self.overlay.post(
                lambda _g=eff_gen, _p=self._last_prog_pct, _t=short_t, _s=sub_txt: self.overlay.ball.update_mini_progress(_p, _t, _s, gen=_g)
            )

    def _on_stream_folder_reviewed(
        self, reviewed_done: int, submitted: int, cat_name: str, stats: dict[str, int], gen: int | None = None
    ) -> None:
        if gen is not None and (not self._mini_prog_active or gen != self._mini_prog_gen):
            return
        self._stream_reviewed_done = reviewed_done
        self._stream_submitted = max(self._stream_submitted, submitted)
        rep = int(stats.get("rescued") or 0) + int(stats.get("repaired_variant") or 0)
        ign = int(stats.get("ignored_base") or 0)
        tail = (
            self._ui_text(f"修复{rep}/忽略{ign}", f"修復{rep}/忽略{ign}", f"fix {rep}/skip {ign}", f"修復{rep}/除外{ign}")
            if (rep or ign)
            else self._ui_text("已复核", "已複核", "verified", "確認済")
        )
        cat_disp = translate_category_display(cat_name, self._get_ui_lang())
        sub_txt = self._ui_text(
            f"匹配 {self._stream_matched_done}/{submitted} · 复核 {reviewed_done}（{cat_disp} {tail}）",
            f"匹配 {self._stream_matched_done}/{submitted} · 複核 {reviewed_done}（{cat_disp} {tail}）",
            f"Match {self._stream_matched_done}/{submitted} · Review {reviewed_done} ({cat_disp} {tail})",
            f"照合 {self._stream_matched_done}/{submitted} · 確認 {reviewed_done}（{cat_disp} {tail}）",
        )
        if self.overlay.ball and self._mini_prog_active:
            eff_gen = self._mini_prog_gen if gen is None else gen
            short_t = self._last_prog_title if len(self._last_prog_title) <= 24 else (self._last_prog_title[:23] + "…")
            self.overlay.post(
                lambda _g=eff_gen, _p=self._last_prog_pct, _t=short_t, _s=sub_txt: self.overlay.ball.update_mini_progress(_p, _t, _s, gen=_g)
            )

    def _on_makeup_folder_matched(self, done: int, sub: int, cname: str, gen: int | None = None) -> None:
        if gen is not None and (not self._mini_prog_active or gen != self._mini_prog_gen):
            return
        self._mk_stream_done = done
        self._mk_stream_sub = max(self._mk_stream_sub, sub)
        cat_disp = translate_category_display(cname, self._get_ui_lang())
        sub_txt = self._ui_text(
            f"妆容匹配 {done}/{sub}（{cat_disp}）",
            f"妝容匹配 {done}/{sub}（{cat_disp}）",
            f"Makeup match {done}/{sub} ({cat_disp})",
            f"メイク照合 {done}/{sub}（{cat_disp}）",
        )
        if self.overlay.ball and self._mini_prog_active:
            eff_gen = self._mini_prog_gen if gen is None else gen
            short_t = self._last_mk_title if len(self._last_mk_title) <= 24 else (self._last_mk_title[:23] + "…")
            self.overlay.post(
                lambda _g=eff_gen, _p=self._last_mk_pct, _t=short_t, _s=sub_txt: self.overlay.ball.update_mini_progress(_p, _t, _s, gen=_g)
            )

    def _on_capture_status(self, msg: str) -> None:
        if self.overlay.ball:
            self.overlay.post(lambda: self.overlay.ball.set_status(msg))

    def _on_recording_state(self, recording: bool) -> None:
        if self.overlay.ball:
            self.overlay.post(lambda: self.overlay.ball.set_recording_state(recording))

    def _on_notify(self, title: str, msg: str) -> None:
        if self.overlay.root is not None:
            self.overlay.post(lambda: show_toast(self.overlay.root, title, msg))
        self._push_toast(f"{title}：{msg}")

    def _on_capture_finished(self, interrupted: bool, kind: str, category: str, total_saved: int, msg: str) -> None:
        eff_kind = "makeup" if (kind == "makeup" or (not kind and self._active_capture_kind == "makeup")) else "cloth"
        sm_cloth = self._stream_matcher
        sm_mk = self._stream_makeup_matcher
        active_sm = sm_mk if eff_kind == "makeup" else sm_cloth
        had_session = active_sm is not None
        is_inc_session = bool(self._active_capture_incremental)
        gen = self._mini_prog_gen
        if interrupted:
            self._mini_prog_active = False

        def _finalize_job() -> None:
            set_active_ui_lang((self.app_settings or {}).get("ui_language"))
            res = None
            err_txt = None
            try:
                if active_sm is not None:
                    if interrupted:
                        active_sm.cancel()
                    else:
                        if eff_kind == "makeup":
                            self.update_makeup_progress(
                                96.0,
                                self._ui_text("正在汇总导出我的妆容...", "正在彙總匯出我的妝容...", "Finalizing and exporting makeup...", "メイクデータを集計・出力中..."),
                            )
                        else:
                            self.update_progress(
                                96.0,
                                self._ui_text("正在汇总导出我的衣柜...", "正在彙總匯出我的衣櫃...", "Finalizing and exporting wardrobe...", "ワードローブを集計・出力中..."),
                            )
                        try:
                            res = active_sm.finalize()
                        except Exception as e:
                            err_txt = str(e)
            finally:
                self._stream_matcher = None
                self._stream_makeup_matcher = None
                self.busy = False
                self.makeup_busy = False
                if self._mini_prog_gen == gen:
                    self._mini_prog_active = False
                if self.overlay.ball:
                    self.overlay.post(lambda _g=gen: self.overlay.ball.hide_mini_progress(gen=_g))
                    self.overlay.post(lambda _g=gen: self.overlay.ball.schedule_hide_mini_progress(5000, gen=_g))

            # 首屏识区失败或预期分区不匹配（未进入会话）：CaptureController 已弹窗提示，这里只做收尾展示
            if not had_session:
                self._push_progress(0.0, msg, False)
                self._push_stats()
                self.show_main()
                return

            cat_disp = translate_category_display(
                f"妆容/{category}" if (eff_kind == "makeup" and category and not category.startswith("妆容/")) else category,
                self._get_ui_lang(),
            )
            low_match = False

            if res is not None:
                if eff_kind == "makeup":
                    tot = res.get("matched_makeups_count", 0)
                    um = res.get("unmatched_count", 0)
                    if res.get("incremental"):
                        na = res.get("newly_added_count", 0)
                        final_msg = self._ui_text(
                            f"单区妆容更新完成（{cat_disp}）！新增 {na} 件 → 当前共 {tot} 件（未匹配 {um} 张）",
                            f"單區妝容更新完成（{cat_disp}）！新增 {na} 件 → 目前共 {tot} 件（未匹配 {um} 張）",
                            f"Makeup update complete ({cat_disp}): +{na} → {tot} total ({um} unmatched)",
                            f"メイク差分スキャン完了（{cat_disp}）：+{na}件 → 合計{tot}件（未照合{um}枚）",
                        )
                    else:
                        final_msg = self._ui_text(
                            f"单区妆容录入完成（{cat_disp}，{total_saved} 屏）！当前共 {tot} 件妆容（未匹配 {um} 张）",
                            f"單區妝容錄入完成（{cat_disp}，{total_saved} 屏）！目前共 {tot} 件妝容（未匹配 {um} 張）",
                            f"Makeup capture complete ({cat_disp}, {total_saved} screens): {tot} items ({um} unmatched)",
                            f"メイクスキャン完了（{cat_disp}・{total_saved}画面）：合計{tot}件（未照合{um}枚）",
                        )
                    self._push_makeup_progress(100.0, final_msg, False)
                    self.makeup_store.reload(force=True)
                    self._eval_js('window.__nikki_reload_makeup && window.__nikki_reload_makeup("my");')
                    title = self._ui_text("单区妆容录入完成！", "單區妝容錄入完成！", "Makeup Capture Complete!", "メイクスキャン完了！")
                    toast_msg = final_msg
                else:
                    if res.get("incremental"):
                        nb = res.get("newly_added_base_count", 0)
                        nv = res.get("newly_added_variants_count", 0)
                        tot = res["base_plus_glow_count"]
                        um = res["unmatched_count"]
                        final_msg = self._ui_text(
                            f"单区更新录入完成（{cat_disp}）！新增原件 {nb} 件（含形态 +{nv}） → 当前共 {tot} 件（未匹配 {um} 张）",
                            f"單區更新錄入完成（{cat_disp}）！新增原件 {nb} 件（含形態 +{nv}） → 目前共 {tot} 件（未匹配 {um} 張）",
                            f"Single update complete ({cat_disp}): +{nb} items (+{nv} variants) → {tot} total ({um} unmatched)",
                            f"単区差分更新完了（{cat_disp}）：+{nb}件（形態+{nv}）→ 合計{tot}件（未照合{um}枚）",
                        )
                    else:
                        mc = res["matched_clothes_count"]
                        gc = res["glowed_up_count"]
                        tot = res["base_plus_glow_count"]
                        um = res["unmatched_count"]
                        final_msg = self._ui_text(
                            f"单区录入与匹配完成（{cat_disp}，{total_saved} 屏）！原件 {mc} + 焕新 {gc} = 共 {tot} 件（未匹配 {um} 张）",
                            f"單區錄入與匹配完成（{cat_disp}，{total_saved} 屏）！原件 {mc} + 煥新 {gc} = 共 {tot} 件（未匹配 {um} 張）",
                            f"Capture & match complete ({cat_disp}, {total_saved} screens): {mc} base + {gc} glow = {tot} ({um} unmatched)",
                            f"単区スキャン完了（{cat_disp}・{total_saved}画面）：原件{mc}+煥新{gc}={tot}件（未照合{um}枚）",
                        )
                        scanned = int(res.get("total_cards_scanned", 0) or 0)
                        raw_hits = int(res.get("raw_crop_matches_count", 0) or 0)
                        low_match = scanned == 0 or (scanned >= 10 and raw_hits * 100 < scanned * 10)
                        if low_match:
                            final_msg = self._ui_text(
                                f"录入已结束，但识别结果过少（扫描 {scanned} 张，命中 {raw_hits} 张）。请检查游戏页面、框选区域、窗口遮挡、HDR/亮度和管理员权限后再重试。",
                                f"錄入已結束，但辨識結果過少（掃描 {scanned} 張，命中 {raw_hits} 張）。請檢查遊戲頁面、框選區域、視窗遮擋、HDR/亮度與管理員權限後重試。",
                                f"Capture finished, but too few items were recognized ({raw_hits}/{scanned}). Check the wardrobe page, capture area, occlusion, HDR/brightness, and administrator permission before retrying.",
                                f"取り込みは終了しましたが、認識結果が少なすぎます（{raw_hits}/{scanned}）。衣装画面、範囲選択、遮蔽、HDR/明るさ、管理者権限を確認して再試行してください。",
                            )
                    self._push_progress(100.0, final_msg, False)
                    self.store.reload(force=True)
                    self._eval_js('window.__nikki_reload_gallery && window.__nikki_reload_gallery("my");')
                    title = (
                        self._ui_text("识别结果过少，请检查后重试", "辨識結果過少，請檢查後重試", "Too few results; check and retry", "認識結果が少なすぎます。確認して再試行してください")
                        if low_match
                        else self._ui_text("单区录入与匹配完成！", "單區錄入與匹配完成！", "Capture & Match Complete!", "単区スキャン・照合完了！")
                    )
                    toast_msg = final_msg
                self._eval_js('window.__nikki_reload_compendium && window.__nikki_reload_compendium();')
            else:
                if interrupted:
                    if eff_kind == "makeup":
                        title = self._ui_text("录入已中断（妆容未改动）", "錄入已中斷（妝容未改動）", "Capture Interrupted (Unchanged)", "スキャン中断（変更なし）")
                        toast_msg = self._ui_text(
                            "录入已中断，本次结果未写入，现有妆容保持原样。",
                            "錄入已中斷，本次結果未寫入，現有妝容保持原樣。",
                            "Capture interrupted. No changes were written; your makeup collection remains unchanged.",
                            "スキャンを中断しました。結果は保存されず、既存のメイクは変更されていません。",
                        )
                    else:
                        title = self._ui_text("录入已中断（衣柜未改动）", "錄入已中斷（衣櫃未改動）", "Capture Interrupted (Unchanged)", "スキャン中断（変更なし）")
                        toast_msg = self._ui_text(
                            "录入已中断，本次结果未写入，衣柜保持原样。",
                            "錄入已中斷，本次結果未寫入，衣櫃保持原樣。",
                            "Capture interrupted. No changes were written; your wardrobe remains unchanged.",
                            "スキャンを中断しました。結果は保存されず、ワードローブは変更されていません。",
                        )
                else:
                    toast_msg = (
                        self._ui_text(
                            f"{msg}\n（后台匹配失败：{err_txt}，原有记录保持原样）",
                            f"{msg}\n（背景匹配失敗：{err_txt}，原有記錄保持原樣）",
                            f"{msg}\n(Matching failed: {err_txt}. Existing collection remains unchanged.)",
                            f"{msg}\n（照合に失敗：{err_txt}。既存データは変更されていません）",
                        )
                        if err_txt
                        else msg
                    )
                    title = self._ui_text("录入结束", "錄入結束", "Capture Finished", "スキャン終了")
                if eff_kind == "makeup":
                    self._push_makeup_progress(0.0 if interrupted else self._last_mk_pct, toast_msg, False)
                else:
                    self._push_progress(0.0 if interrupted else self._last_prog_pct, toast_msg, False)

            self._push_stats()
            target_nav = ("makeup" if eff_kind == "makeup" else "wardrobe") if res is not None else "home"
            self._eval_js(f'window.__nikki_on_nav && window.__nikki_on_nav("{target_nav}");')
            self.show_main()
            self._on_notify(title, toast_msg)

        threading.Thread(target=_finalize_job, daemon=True).start()

    def start_record_flow(self, expected_section: str = "") -> None:
        if not has_active_account():
            self.show_main()
            self._eval_js('window.__nikki_on_nav && window.__nikki_on_nav("home");')
            self._on_notify(
                self._ui_text("请先创建账号", "請先建立帳號", "Account Required", "アカウントが必要です"),
                self._ui_text(
                    "请先在「首页」创建一个账号并选择所属区服后再开始录入。",
                    "請先在「首頁」建立一個帳號並選擇所屬區服後再開始錄入。",
                    "Please create an account and select a server on Home before starting capture.",
                    "ホームでアカウントを作成し、サーバーを選択してから取込を開始してください。",
                ),
            )
            return
        if self.capture.is_running() or self.busy or self.makeup_busy or self._probing_region:
            self._on_notify(
                self._ui_text("提示", "提示", "Notice", "お知らせ"),
                self._ui_text(
                    "当前已有录入或匹配任务在运行，请稍候。",
                    "目前已有錄入或匹配任務在執行，請稍候。",
                    "A capture or match task is already running. Please wait.",
                    "現在スキャンまたは照合タスクが実行中です。しばらくお待ちください。",
                ),
            )
            return
        exp_clean = str(expected_section or "").strip()
        was_ball_visible = bool(self.overlay.ball and self.overlay.ball.visible)
        if self.overlay.ball:
            def _prep_ball() -> None:
                self.overlay.ball.close_panel()
                # 框选全屏半透明遮罩期间暂隐悬浮星，避免 Windows DWM 叠层产生黑框且不挡框选
                if was_ball_visible:
                    self.overlay.ball.win.withdraw()
            self.overlay.post(_prep_ball)

        def _restore_ball() -> None:
            if was_ball_visible and self.overlay.ball:
                self.overlay.ball.win.deiconify()
                apply_noactivate_topmost(self.overlay.ball.win, colorkey_rgb=(1, 2, 3))

        def _after_box(area: list[int]) -> None:
            self._probing_region = True

            def _confirm(selected_section: str) -> None:
                self._probing_region = False
                if self.overlay.ball:
                    self.overlay.ball.set_probing_state(False)
                sec_clean = str(selected_section or "").strip()
                if not sec_clean:
                    return
                if self.window is not None:
                    try:
                        self.window.hide()
                    except Exception:
                        pass
                is_inc = self.app_settings.get("record_mode") == "incremental"
                is_mk = sec_clean.startswith("妆容/")
                self._active_capture_kind = "makeup" if is_mk else "cloth"
                self._active_capture_cat = sec_clean.split("/", 1)[1] if is_mk else sec_clean
                self._active_capture_incremental = bool(is_inc)
                self._mini_prog_gen += 1
                gen = self._mini_prog_gen
                self._mini_prog_active = True
                cat_disp = translate_category_display(sec_clean, self._get_ui_lang())
                lock_txt = t_ui("ball_cap.cap_single_locked", lang=self._get_ui_lang(), cat=cat_disp)
                mode_lbl = (
                    self._ui_text("单区更新录入", "單區更新錄入", "Single Incremental", "単区差分更新")
                    if is_inc
                    else self._ui_text("单区全新录入", "單區全新錄入", "Single Full Capture", "単区新規スキャン")
                )
                if self.overlay.ball:
                    self.overlay.post(
                        lambda _g=gen, _t=lock_txt, _m=mode_lbl: (
                            self.overlay.ball.begin_mini_progress(_g),
                            self.overlay.ball.update_mini_progress(4.0, _t, _m, gen=_g),
                        )
                    )
                self.capture.start_single_capture(
                    area=area,
                    incremental=is_inc,
                    expected_section=exp_clean,
                    confirmed_section=sec_clean,
                    detect_region_cb=detect_single_region_from_image,
                    page_check_cb=self._on_incremental_page if is_inc else None,
                    wait_ready_cb=self._wait_active_stream_ready,
                    has_existing_cb=self._active_stream_has_existing,
                )

            def _cancel() -> None:
                self._probing_region = False
                if self.overlay.ball:
                    self.overlay.ball.set_probing_state(False)
                    self.overlay.ball.set_status(t_ui("ball_cap.ready", lang=self._get_ui_lang()))
                self.update_progress(0.0, self._ui_text("已取消录入。", "已取消錄入。", "Capture cancelled.", "取込をキャンセルしました。"))

            def _grab_and_probe() -> None:
                # 趁框选遮罩刚关闭且悬浮星暂隐，立即截取干净首屏做识区，绝不被遮挡
                probe_img = None
                try:
                    from PIL import ImageGrab as _IG
                    probe_img = _IG.grab(bbox=tuple(area), all_screens=True)
                except Exception:
                    probe_img = None
                _restore_ball()
                if self.overlay.ball:
                    self.overlay.ball.set_probing_state(True)
                    self.overlay.ball.set_status(t_ui("ball_cap.cap_detect_region", lang=self._get_ui_lang()))

                def _probe_worker() -> None:
                    probe: dict[str, Any] = {"ok": False, "reason": "grab_failed"}
                    if probe_img is not None:
                        try:
                            probe = detect_single_region_from_image(probe_img)
                        except Exception as exc:
                            probe = {"ok": False, "reason": "error", "error": str(exc)}
                    det_ok = bool(probe and probe.get("ok"))
                    det_sec = str(probe.get("section_key") or "") if det_ok else ""
                    guess_sec = ""
                    if not det_ok and probe and probe.get("best_guess_category"):
                        g_cat = str(probe.get("best_guess_category") or "")
                        guess_sec = f"妆容/{g_cat}" if probe.get("best_guess_kind") == "makeup" else g_cat

                    def _show_dlg() -> None:
                        if self.overlay.root is None:
                            _cancel()
                            return
                        CaptureConfirmDialog(
                            self.overlay.root,
                            on_confirm=_confirm,
                            on_cancel=_cancel,
                            detected_section=det_sec,
                            detected_ok=det_ok,
                            guess_section=guess_sec,
                            lang=self._get_ui_lang(),
                            incremental=(self.app_settings.get("record_mode") == "incremental"),
                        )

                    self.overlay.post(_show_dlg)

                threading.Thread(target=_probe_worker, daemon=True).start()

            if self.overlay.root is not None:
                # 等待 120ms 让 Windows DWM 彻底清除框选半透明层后再抓图识区
                self.overlay.root.after(120, _grab_and_probe)
            else:
                _restore_ball()
                _cancel()

        def _on_sel_cancel() -> None:
            _restore_ball()
            self.update_progress(0.0, self._ui_text("已取消框选。", "已取消框選。", "Selection cancelled.", "範囲選択をキャンセルしました。"))

        def _launch_selector() -> None:
            if self.overlay.root is not None:
                RegionSelectorOverlay(
                    master=self.overlay.root,
                    on_selected=_after_box,
                    on_cancel=_on_sel_cancel,
                    lang=self._get_ui_lang(),
                )

        self.overlay.post(_launch_selector)

    def start_match(self) -> None:
        if self.busy or self.makeup_busy or self.capture.is_running():
            self._on_notify(self._ui_text("提示", "提示", "Notice", "お知らせ"), self._ui_text("当前已有录入或匹配任务在运行，请稍候...", "目前已有錄入或匹配任務在執行，請稍候...", "A capture or match task is already running...", "スキャンまたは照合タスクが実行中です..."))
            return
        self.busy = True
        self._push_progress(1.0, self._ui_text("正在准备匹配最新录入数据...", "正在準備匹配最新錄入資料...", "Preparing to match latest capture...", "最新データの照合を準備中..."), True)

        def job() -> None:
            set_active_ui_lang((self.app_settings or {}).get("ui_language"))
            try:
                res = run_match(
                    rebuild_cache=False,
                    log_cb=lambda _s: None,
                    progress_cb=self.update_progress,
                )
                self._on_notify(
                    self._ui_text("总库匹配完成！", "總庫匹配完成！", "Catalog Match Complete!", "図鑑照合が完了！"),
                    self._ui_text(
                        f"原件 {res['matched_clothes_count']} + 焕新 {res['glowed_up_count']} = 共 {res['base_plus_glow_count']} 件（未匹配 {res['unmatched_count']} 张）",
                        f"原件 {res['matched_clothes_count']} + 煥新 {res['glowed_up_count']} = 共 {res['base_plus_glow_count']} 件（未匹配 {res['unmatched_count']} 張）",
                        f"{res['matched_clothes_count']} base + {res['glowed_up_count']} glow = {res['base_plus_glow_count']} items ({res['unmatched_count']} unmatched)",
                        f"原件{res['matched_clothes_count']}+煥新{res['glowed_up_count']}={res['base_plus_glow_count']}件（未照合{res['unmatched_count']}枚）",
                    ),
                )
                self.store.reload(force=True)
                self._push_stats()
                self._eval_js('window.__nikki_reload_gallery && window.__nikki_reload_gallery("my");')
            except Exception as e:
                self._push_progress(0.0, self._ui_text(f"匹配失败：{e}", f"匹配失敗：{e}", f"Match failed: {e}", f"照合失敗：{e}"), False)
                self._on_notify(self._ui_text("匹配失败", "匹配失敗", "Match Failed", "照合失敗"), str(e))
            finally:
                self.busy = False
                self._push_progress(self._last_prog_pct, self._last_prog_title, False)
                self._push_stats()

        threading.Thread(target=job, daemon=True).start()

    def start_makeup_match(self) -> None:
        if self.busy or self.makeup_busy or self.capture.is_running():
            self._on_notify(self._ui_text("提示", "提示", "Notice", "お知らせ"), self._ui_text("当前已有录入或匹配任务在运行，请稍候...", "目前已有錄入或匹配任務在執行，請稍候...", "A capture or match task is already running...", "スキャンまたは照合タスクが実行中です..."))
            return
        self.makeup_busy = True
        self._push_makeup_progress(2.0, self._ui_text("正在准备高精匹配最新妆容录入...", "正在準備高精匹配最新妝容錄入...", "Preparing to match latest makeup capture...", "最新メイクデータの照合を準備中..."), True)

        def job() -> None:
            set_active_ui_lang((self.app_settings or {}).get("ui_language"))
            try:
                res = run_makeup_match(rebuild_cache=False, progress_cb=self.update_makeup_progress)
                self._on_notify(
                    self._ui_text("妆容总库匹配完成！", "妝容總庫匹配完成！", "Makeup Match Complete!", "メイク照合が完了！"),
                    self._ui_text(
                        f"共匹配 {res.get('matched_makeups_count', 0)} 件妆容（未匹配 {res.get('unmatched_count', 0)} 张）",
                        f"共匹配 {res.get('matched_makeups_count', 0)} 件妝容（未匹配 {res.get('unmatched_count', 0)} 張）",
                        f"Matched {res.get('matched_makeups_count', 0)} makeup items ({res.get('unmatched_count', 0)} unmatched)",
                        f"メイク{res.get('matched_makeups_count', 0)}件を照合（未照合{res.get('unmatched_count', 0)}枚）",
                    ),
                )
                self.makeup_store.reload(force=True)
                self._push_stats()
                self._eval_js('window.__nikki_reload_makeup && window.__nikki_reload_makeup("my");')
            except Exception as e:
                self._push_makeup_progress(0.0, self._ui_text(f"妆容匹配失败：{e}", f"妝容匹配失敗：{e}", f"Makeup match failed: {e}", f"メイク照合失敗：{e}"), False)
                self._on_notify(self._ui_text("妆容匹配失败", "妝容匹配失敗", "Makeup Match Failed", "メイク照合失敗"), str(e))
            finally:
                self.makeup_busy = False
                self._push_makeup_progress(self._last_mk_pct, self._last_mk_title, False)
                self._push_stats()

        threading.Thread(target=job, daemon=True).start()

    @staticmethod
    def _check_webview2_runtime() -> bool:
        """检测系统是否已安装 Microsoft Edge WebView2 运行时（主要针对精简版/老版 Win10）。"""
        if sys.platform != "win32":
            return True
        import winreg

        guid = "{F3017226-FE2A-4295-8BDF-00C3A9A7E4C5}"
        targets = (
            (winreg.HKEY_LOCAL_MACHINE, rf"SOFTWARE\WOW6432Node\Microsoft\EdgeUpdate\Clients\{guid}"),
            (winreg.HKEY_LOCAL_MACHINE, rf"SOFTWARE\Microsoft\EdgeUpdate\Clients\{guid}"),
            (winreg.HKEY_CURRENT_USER, rf"Software\Microsoft\EdgeUpdate\Clients\{guid}"),
        )
        for root, subkey in targets:
            try:
                with winreg.OpenKey(root, subkey) as key:
                    val, _ = winreg.QueryValueEx(key, "pv")
                    if str(val or "").strip() not in ("", "0.0.0.0"):
                        return True
            except OSError:
                continue
        return False

    def run(self) -> None:
        smoke = "--smoke-test" in sys.argv
        if not self._check_webview2_runtime():
            sys_lang = detect_system_language()
            title_map = {
                "zh": "NIKKI++ · 缺少运行环境",
                "tw": "NIKKI++ · 缺少執行環境",
                "en": "NIKKI++ · Missing Runtime",
                "ja": "NIKKI++ · ランタイム不足",
            }
            msg_map = {
                "zh": (
                    "检测到当前电脑缺少 Microsoft Edge WebView2 运行环境，暂时无法显示主界面。\n\n"
                    "【3 步安装指南】\n"
                    "1. 点击下方「确定」，自动打开微软官方下载页；\n"
                    "2. 找到「Evergreen Bootstrapper」点击下载（约 2 MB）；\n"
                    "3. 安装完成后重新打开 NIKKI++.exe 即可！"
                ),
                "tw": (
                    "偵測到目前電腦缺少 Microsoft Edge WebView2 執行環境，暫時無法顯示主介面。\n\n"
                    "【3 步安裝指南】\n"
                    "1. 點擊下方「確定」，自動開啟微軟官方下載頁；\n"
                    "2. 找到「Evergreen Bootstrapper」點擊下載（約 2 MB）；\n"
                    "3. 安裝完成後重新開啟 NIKKI++.exe 即可！"
                ),
                "en": (
                    "Microsoft Edge WebView2 Runtime is missing on this PC.\n\n"
                    "How to install:\n"
                    "1. Click OK to open the official Microsoft download page.\n"
                    "2. Download the 'Evergreen Bootstrapper' (~2 MB).\n"
                    "3. Run it, then relaunch NIKKI++.exe."
                ),
                "ja": (
                    "この PC に Microsoft Edge WebView2 ランタイムが見つかりません。\n\n"
                    "【インストール手順】\n"
                    "1.「OK」を押して Microsoft 公式ダウンロードページを開きます。\n"
                    "2.「Evergreen Bootstrapper」（約 2 MB）をダウンロードして実行します。\n"
                    "3. 完了後、NIKKI++.exe を再起動してください。"
                ),
            }
            ret = ctypes.windll.user32.MessageBoxW(
                0,
                msg_map.get(sys_lang, msg_map["en"]),
                title_map.get(sys_lang, title_map["en"]),
                0x00000041,
            )
            if ret == 1:
                import webbrowser

                webbrowser.open("https://developer.microsoft.com/microsoft-edge/webview2/#download-section")
            self.overlay.shutdown()
            self.server.stop()
            return
        self.window = webview.create_window(
            title="NIKKI++",
            url=f"{self.server.base_url}/?token={self.server.token}",
            js_api=_WebApi(self),
            width=1024,
            height=680,
            min_size=(900, 600),
            background_color="#FAF5F0",
        )

        def _on_loaded() -> None:
            self._apply_main_window_chrome()
            if smoke:
                def _auto_close() -> None:
                    time.sleep(1.5)
                    try:
                        if self.window:
                            self.window.destroy()
                    except Exception:
                        pass

                threading.Thread(target=_auto_close, daemon=True).start()

        self.window.events.loaded += _on_loaded
        try:
            webview.start(gui="edgechromium", debug=False)
        finally:
            self.overlay.shutdown()
            self.server.stop()


def _ensure_admin_or_relaunch() -> None:
    """Windows 下启动时请求 UAC 管理员权限，确保可正常捕获/操控管理员权限运行的游戏窗口。"""
    if sys.platform != "win32":
        return
    if "--smoke-test" in sys.argv or "--no-uac" in sys.argv:
        return
    try:
        if ctypes.windll.shell32.IsUserAnAdmin():
            return
    except Exception:
        return

    import subprocess

    if getattr(sys, "frozen", False):
        params = subprocess.list2cmdline(sys.argv[1:])
    else:
        params = subprocess.list2cmdline([str(Path(__file__).resolve()), *sys.argv[1:]])

    try:
        ret = ctypes.windll.shell32.ShellExecuteW(None, "runas", sys.executable, params, str(Path(sys.executable).resolve().parent), 1)
        if ret > 32:
            sys.exit(0)
        # 用户拒绝 UAC 时不允许以非管理员继续运行，避免录入静默失效。
        ctypes.windll.user32.MessageBoxW(None, "NIKKI++ 需要管理员权限才能模拟点击并保持悬浮球置顶。权限被拒，程序将退出；请重新启动并选择允许。\n\nNIKKI++ requires administrator permission for simulated clicks and the always-on-top overlay. The program will exit; restart it and choose Allow.\n\nNIKKI++ 需要管理員權限；程式將退出，請重新啟動並選擇允許。\nNIKKI++ には管理者権限が必要です。再起動して許可してください。", "NIKKI++", 0x10)
        sys.exit(1)
    except Exception:
        sys.exit(1)


# ==============================================================================
# 【严禁删除 / DO NOT REMOVE】
# 历史版本自愈补丁（针对 v1.2.4 与早期 v1.2.5）：
# 旧版 updater.py 使用 tempfile.mkdtemp() 在管理员权限下暂存更新文件，
# 在 Python 3.12 + Windows 下会剥离 NTFS 继承权限，导致覆盖后的 NIKKI++.exe
# 出现普通用户 Access is denied 及残留 *.old 文件。
# 此函数在管理员权限启动时自动检测并执行 icacls /reset 恢复继承权限并清理 *.old，
# 确保从 v1.2.4 / 早期 v1.2.5 在线升级后可立即彻底自愈。请永久保留，切勿删除。
# ==============================================================================
def _repair_update_permissions_and_cleanup() -> None:
    if sys.platform != "win32" or not getattr(sys, "frozen", False):
        return
    try:
        if not ctypes.windll.shell32.IsUserAnAdmin():
            return
    except Exception:
        return
    try:
        exe_path = Path(sys.executable).resolve()
        app_root = exe_path.parent
        stale_files: list[Path] = []
        scan_dirs = [app_root, app_root / "_internal"]
        for d in scan_dirs:
            if not d.is_dir():
                continue
            for p in d.iterdir():
                if not p.is_file():
                    continue
                name_l = p.name.lower()
                if name_l.endswith(".old") or ".old." in name_l or name_l.endswith(".rollback-new"):
                    stale_files.append(p)

        needs_acl_reset = bool(stale_files)
        if not needs_acl_reset:
            try:
                flags = getattr(subprocess, "CREATE_NO_WINDOW", 0)
                out = subprocess.check_output(
                    ["icacls", str(exe_path)],
                    stderr=subprocess.DEVNULL,
                    creationflags=flags,
                    timeout=5,
                ).decode(errors="replace")
                if "(I)" not in out:
                    needs_acl_reset = True
            except Exception:
                pass

        if needs_acl_reset:
            try:
                flags = getattr(subprocess, "CREATE_NO_WINDOW", 0)
                subprocess.run(
                    ["icacls", str(app_root), "/reset", "/T", "/C", "/Q"],
                    stdout=subprocess.DEVNULL,
                    stderr=subprocess.DEVNULL,
                    creationflags=flags,
                    timeout=20,
                    check=False,
                )
            except Exception:
                pass

        if stale_files:
            for attempt in range(3):
                remaining: list[Path] = []
                for p in stale_files:
                    try:
                        if p.exists():
                            p.unlink(missing_ok=True)
                    except OSError:
                        remaining.append(p)
                if not remaining:
                    break
                stale_files = remaining
                if attempt < 2:
                    time.sleep(0.5)
    except Exception:
        pass


if __name__ == "__main__":
    _ensure_admin_or_relaunch()
    _repair_update_permissions_and_cleanup()
    Nikki5App().run()
