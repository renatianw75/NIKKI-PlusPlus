from __future__ import annotations

import json
import tkinter as tk
from tkinter import ttk
from typing import Any

from PIL import Image, ImageTk

from .paths import (
    CLOTHES_JSON,
    IMAGES_CLOTHES_DIR,
    MY_WARDROBE_JSON,
    SUITS_JSON,
    TAGS_JSON,
    UNMATCHED_DIR,
    UNMATCHED_JSON,
)
from .win_style import apply_integrated_titlebar

THEME = {
    "bg": "#FFF5F8",
    "header": "#FFE4EE",
    "card": "#FFFFFF",
    "border": "#FBCFE8",
    "primary": "#F472B6",
    "primary_hover": "#EC4899",
    "secondary": "#FCE7F3",
    "text": "#4A1D33",
    "muted": "#835269",
    "accent": "#BE185D",
}

STYLE_LABELS = ["典雅", "清新", "甜美", "性感", "帅气"]
CAT_FILTER_OPTIONS = [
    "全部",
    "发型",
    "连衣裙",
    "外套",
    "上衣",
    "下装",
    "袜子",
    "鞋子",
    "饰品(全部)",
    "饰品/发饰",
    "饰品/帽子",
    "饰品/耳饰",
    "饰品/颈饰",
    "饰品/腕饰",
    "饰品/项圈",
    "饰品/手套",
    "饰品/面饰",
    "饰品/胸饰",
    "饰品/挂饰",
    "饰品/背饰",
    "饰品/戒指",
    "饰品/臂饰",
    "饰品/手持物",
    "饰品/肤绘",
    "饰品/幻形饰物",
]
RARITY_FILTER_OPTIONS = ["全部星级", "星冕", "5星", "4星", "3星", "2星"]
TAG_NAMES: dict[int, str] = {}


def load_tag_names() -> dict[int, str]:
    """从 data/tags.json 加载全部 38 个官方标签中文名。"""
    if TAGS_JSON.exists():
        try:
            rows = json.loads(TAGS_JSON.read_text(encoding="utf-8"))
            TAG_NAMES.clear()
            for r in rows:
                TAG_NAMES[int(r["id"])] = r.get("zh") or r.get("en") or f"#{r['id']}"
        except Exception:
            pass
    return TAG_NAMES


load_tag_names()

TIER_RULES: dict[str, tuple[str, str]] = {
    "tier_0": ("基础解锁", "需拥有原件"),
    "tier_1": ("集齐套装解锁", "需集齐所属套装"),
    "tier_2": ("焕新解锁", "需完成焕新"),
    "tier_3": ("1进解锁", "需进化至1进"),
    "tier_4": ("2进解锁", "需进化至2进"),
    "tier_5": ("满进解锁", "需进化至满进"),
}


def format_rarity(val: Any) -> str:
    if val == 8:
        return "星冕"
    if isinstance(val, int) and 1 <= val <= 5:
        return f"{val}星"
    return ""


def format_tags(tag_ids: list[int] | None) -> list[str]:
    if not tag_ids:
        return []
    return [TAG_NAMES.get(int(t), f"#{t}") for t in tag_ids]


def _mute_hex(hex_str: str) -> str:
    """将锁定色盘的 HEX 色块降饱和并变浅灰，直观区分未解锁状态。"""
    try:
        h = hex_str.lstrip("#")
        r, g, b = int(h[0:2], 16), int(h[2:4], 16), int(h[4:6], 16)
        gray = int(0.3 * r + 0.59 * g + 0.11 * b)
        r2 = int(r * 0.25 + gray * 0.45 + 230 * 0.30)
        g2 = int(g * 0.25 + gray * 0.45 + 230 * 0.30)
        b2 = int(b * 0.25 + gray * 0.45 + 230 * 0.30)
        return f"#{r2:02x}{g2:02x}{b2:02x}"
    except Exception:
        return "#E2E8F0"


def is_tier_unlocked(
    tier_key: str,
    owned: bool,
    suit_completed: bool,
    glowed_up: bool,
    evo_stage: int,
) -> bool:
    if not owned:
        return False
    if tier_key == "tier_0":
        return True
    if tier_key == "tier_1":
        return suit_completed
    if tier_key == "tier_2":
        return glowed_up
    if tier_key == "tier_3":
        return evo_stage >= 1
    if tier_key == "tier_4":
        return evo_stage >= 2
    if tier_key == "tier_5":
        return evo_stage >= 3
    return False
