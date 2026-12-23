from __future__ import annotations

import concurrent.futures
import ctypes
import ctypes.wintypes as wintypes
import json
import math
import os
import threading
import time
import tkinter as tk
from pathlib import Path
from typing import Callable

import numpy as np
from PIL import Image, ImageGrab

from .accounts import get_account_paths
from .i18n import get_active_ui_lang, get_item_locale_manager, normalize_lang_code
from .paths import CAPTURES_DIR, CAPTURES_MAKEUP_DIR, CAT_ICONS_NPZ, CONFIG_PATH

user32 = ctypes.windll.user32

GWL_EXSTYLE = -20
WS_EX_TOPMOST = 0x00000008
WS_EX_TOOLWINDOW = 0x00000080
WS_EX_LAYERED = 0x00080000
WS_EX_NOACTIVATE = 0x08000000
LWA_COLORKEY = 0x00000001
HWND_TOPMOST = -1
SWP_NOMOVE = 0x0002
SWP_NOSIZE = 0x0001
SWP_NOACTIVATE = 0x0010
GA_ROOT = 2

OVERLAY_THEMES: dict[str, dict[str, str]] = {
    "atelier": {
        "bg": "#FFFBF6",
        "header_bg": "#F7ECE4",
        "border": "#C49347",
        "text": "#291A22",
        "muted": "#765866",
        "accent": "#B54468",
        "accent_hover": "#9C3556",
        "btn_sec_bg": "#F4EAE3",
        "btn_sec_fg": "#291A22",
        "btn_sec_hover": "#EBDCD2",
        "bar_bg": "#EFE3DA",
        "bar_fill": "#B54468",
        "bar_fill_2": "#C49347",
    },
    "starlight": {
        "bg": "#1A1729",
        "header_bg": "#24203A",
        "border": "#E4BC6E",
        "text": "#F4EFEA",
        "muted": "#A99FB8",
        "accent": "#E2759E",
        "accent_hover": "#EE88AE",
        "btn_sec_bg": "#2A2540",
        "btn_sec_fg": "#F4EFEA",
        "btn_sec_hover": "#383154",
        "bar_bg": "#2A2540",
        "bar_fill": "#E2759E",
        "bar_fill_2": "#E4BC6E",
    },
    "wishing": {
        "bg": "#FBFDFF",
        "header_bg": "#E9F2FA",
        "border": "#C59B50",
        "text": "#1C2736",
        "muted": "#586B82",
        "accent": "#386EA8",
        "accent_hover": "#2C5B8F",
        "btn_sec_bg": "#E5EFF9",
        "btn_sec_fg": "#1C2736",
        "btn_sec_hover": "#D7E6F5",
        "bar_bg": "#DCE8F4",
        "bar_fill": "#386EA8",
        "bar_fill_2": "#C59B50",
    },
    "velvet": {
        "bg": "#26141D",
        "header_bg": "#331B27",
        "border": "#DEB05F",
        "text": "#FAF0EC",
        "muted": "#C29FA9",
        "accent": "#E285A4",
        "accent_hover": "#ED98B5",
        "btn_sec_bg": "#3A1F2C",
        "btn_sec_fg": "#FAF0EC",
        "btn_sec_hover": "#4A2838",
        "bar_bg": "#3A1F2C",
        "bar_fill": "#E285A4",
        "bar_fill_2": "#DEB05F",
    },
}

_ACTIVE_OVERLAY_THEME: dict[str, str] = dict(OVERLAY_THEMES["atelier"])


def set_overlay_theme(theme_name: str) -> dict[str, str]:
    pal = OVERLAY_THEMES.get(theme_name, OVERLAY_THEMES["atelier"])
    _ACTIVE_OVERLAY_THEME.clear()
    _ACTIVE_OVERLAY_THEME.update(pal)
    return dict(_ACTIVE_OVERLAY_THEME)

INPUT_MOUSE = 0
MOUSEEVENTF_LEFTDOWN = 0x0002
MOUSEEVENTF_LEFTUP = 0x0004
MOUSEEVENTF_WHEEL = 0x0800

VK_F8 = 0x77
VK_F9 = 0x78


class MOUSEINPUT(ctypes.Structure):
    _fields_ = [
        ("dx", wintypes.LONG),
        ("dy", wintypes.LONG),
        ("mouseData", wintypes.DWORD),
        ("dwFlags", wintypes.DWORD),
        ("time", wintypes.DWORD),
        ("dwExtraInfo", ctypes.POINTER(wintypes.ULONG)),
    ]


class _INPUT_UNION(ctypes.Union):
    _fields_ = [("mi", MOUSEINPUT)]


class INPUT(ctypes.Structure):
    _fields_ = [("type", wintypes.DWORD), ("union", _INPUT_UNION)]


def is_admin() -> bool:
    try:
        return bool(ctypes.windll.shell32.IsUserAnAdmin())
    except Exception:
        return False


def _send_mouse_input(flags: int, mouse_data: int = 0) -> None:
    inp = INPUT(
        type=INPUT_MOUSE,
        union=_INPUT_UNION(
            mi=MOUSEINPUT(
                dx=0,
                dy=0,
                mouseData=ctypes.c_uint32(mouse_data).value,
                dwFlags=flags,
                time=0,
                dwExtraInfo=None,
            )
        ),
    )
    user32.SendInput(1, ctypes.byref(inp), ctypes.sizeof(INPUT))


def focus_window_at(x: int, y: int) -> None:
    """将输入焦点可靠归还给坐标 (x, y) 正下方的游戏主窗口。"""
    try:
        pt = wintypes.POINT(int(x), int(y))
        hwnd = user32.WindowFromPoint(pt)
        if not hwnd:
            return
        root_hwnd = user32.GetAncestor(hwnd, GA_ROOT) or hwnd
        fg_hwnd = user32.GetForegroundWindow()
        cur_tid = ctypes.windll.kernel32.GetCurrentThreadId()
        fg_tid = user32.GetWindowThreadProcessId(fg_hwnd, None) if fg_hwnd else 0
        target_tid = user32.GetWindowThreadProcessId(root_hwnd, None)
        if fg_tid and fg_tid != cur_tid:
            user32.AttachThreadInput(cur_tid, fg_tid, True)
        if target_tid and target_tid != cur_tid:
            user32.AttachThreadInput(cur_tid, target_tid, True)
        user32.BringWindowToTop(root_hwnd)
        user32.SetForegroundWindow(root_hwnd)
        if fg_tid and fg_tid != cur_tid:
            user32.AttachThreadInput(cur_tid, fg_tid, False)
        if target_tid and target_tid != cur_tid:
            user32.AttachThreadInput(cur_tid, target_tid, False)
    except Exception:
        pass


CONFIG_VERSION = 7

DEFAULT_CONFIG = {
    "config_version": CONFIG_VERSION,
    "scroll_area": [1650, 110, 2550, 1580],
    "grid": {"cols": 3, "rows": 5},
    "scroll_steps": 6,
    "scroll_delta_per_step": -120,
    "scroll_step_interval": 0.005,
    "scroll_delay": 0.10,
    "click_delay": 0.32,
    "probe_delay": 0.22,
    "max_scrolls_per_category": 96,
    "same_frame_stop_count": 2,
    "diff_threshold": 1.0,
    "categories_calibrated": False,
    "categories": [
        {"name": "发型", "click": [0, 0]},
        {"name": "连衣裙", "click": [0, 0]},
        {"name": "外套", "click": [0, 0]},
        {"name": "上衣", "click": [0, 0]},
        {"name": "下装", "click": [0, 0]},
        {"name": "袜子", "click": [0, 0]},
        {"name": "鞋子", "click": [0, 0]},
        {"name": "饰品", "click": [0, 0]},
    ],
}


def load_config() -> dict:
    from .io_utils import backup_corrupt_file

    if not CONFIG_PATH.exists():
        save_config(DEFAULT_CONFIG)
        return json.loads(json.dumps(DEFAULT_CONFIG))
    try:
        cfg = json.loads(CONFIG_PATH.read_text(encoding="utf-8"))
        if not isinstance(cfg, dict):
            raise ValueError("config root is not dict")
    except Exception:
        backup_corrupt_file(CONFIG_PATH)
        cfg = json.loads(json.dumps(DEFAULT_CONFIG))
        save_config(cfg)
        return cfg
    if int(cfg["config_version"] if cfg.get("config_version") is not None else 1) < CONFIG_VERSION:
        cfg["config_version"] = CONFIG_VERSION
        cfg["scroll_steps"] = DEFAULT_CONFIG["scroll_steps"]
        cfg["scroll_step_interval"] = DEFAULT_CONFIG["scroll_step_interval"]
        cfg["scroll_delay"] = DEFAULT_CONFIG["scroll_delay"]
        cfg["click_delay"] = DEFAULT_CONFIG["click_delay"]
        cfg["probe_delay"] = DEFAULT_CONFIG["probe_delay"]
        cfg["same_frame_stop_count"] = DEFAULT_CONFIG["same_frame_stop_count"]
        cfg["diff_threshold"] = DEFAULT_CONFIG["diff_threshold"]
        cfg["grid"] = DEFAULT_CONFIG["grid"]
        save_config(cfg)
    for k, v in DEFAULT_CONFIG.items():
        cfg.setdefault(k, v)
    return cfg


def save_config(cfg: dict) -> None:
    from .io_utils import atomic_write_json

    atomic_write_json(CONFIG_PATH, cfg, make_backup=False)


def get_cursor_pos() -> tuple[int, int]:
    pt = wintypes.POINT()
    user32.GetCursorPos(ctypes.byref(pt))
    return pt.x, pt.y


def is_key_pressed(vk: int) -> bool:
    return bool(user32.GetAsyncKeyState(vk) & 0x8000)


def frame_diff(img_a: Image.Image, img_b: Image.Image) -> float:
    a = np.asarray(img_a.resize((160, 120)), dtype=np.float32)
    b = np.asarray(img_b.resize((160, 120)), dtype=np.float32)
    return float(np.mean(np.abs(a - b)))


def max_cell_diff(img_a: Image.Image, img_b: Image.Image) -> tuple[float, float]:
    """
    同时计算全网格平均帧差与 3×5 分块最大帧差：
    精准捕捉 UE5 虚拟列表滚动后「个别卡片仍在交叉淡入/TAA 虚化重影」的瞬间，
    避免整页平均差被静止边框稀释而把双影废帧存盘。
    """
    a = np.asarray(img_a.resize((150, 200)), dtype=np.float32)
    b = np.asarray(img_b.resize((150, 200)), dtype=np.float32)
    diff = np.abs(a - b).mean(axis=2)  # (200, 150)
    overall = float(diff.mean())
    blocks = diff.reshape(5, 40, 3, 50).mean(axis=(1, 3))
    return overall, float(blocks.max())


def extract_title_mask(panel_img: Image.Image) -> np.ndarray:
    """提取衣柜顶部静态纯白标题文字二值化字形掩码（同子区 IoU=1.00，不同子区 <=0.28）。"""
    w, h = panel_img.size
    crop = panel_img.crop((int(w * 0.18), int(h * 0.010), int(w * 0.58), int(h * 0.056))).convert("RGB")
    arr = np.asarray(crop, dtype=np.float32)
    gray = arr.mean(axis=2)
    med = float(np.median(gray))
    mask = gray > max(202.0, med + 72.0)
    cols = np.where(mask.sum(axis=0) >= 2)[0]
    if len(cols) == 0:
        return np.zeros((24, 100), dtype=bool)
    x0 = max(0, int(cols[0]))
    sub = mask[:, x0 : min(mask.shape[1], x0 + int(w * 0.26))]
    pil_m = Image.fromarray((sub * 255).astype(np.uint8)).resize((100, 24), Image.Resampling.NEAREST)
    return np.asarray(pil_m) > 127


def extract_title_mask_norm(panel_img: Image.Image) -> np.ndarray:
    """
    跨会话平移/缩放完全不变的顶部白字标题掩码提取：
    同时裁剪垂直文字带 (r0..r1) 与左侧起始列 (c0)，并按实际字高 char_h*9.5 归一化水平跨度
    （不足则右侧补零），使 [0:24] 恒定对应前缀「妆容」、[32:58] 恒定对应子分区名「全妆/底妆/眉妆/睫毛/美瞳/唇妆」。
    """
    w, h = panel_img.size
    crop = panel_img.crop((int(w * 0.16), int(h * 0.005), int(w * 0.62), int(h * 0.075))).convert("RGB")
    arr = np.asarray(crop, dtype=np.float32)
    gray = arr.mean(axis=2)
    sat = arr.max(axis=2) - arr.min(axis=2)
    med = float(np.median(gray))
    mask = (gray > max(195.0, med + 62.0)) & (sat < 55.0)
    # 剔除标题正下方贯穿整行的水平细分隔线
    mask[mask.mean(axis=1) > 0.55, :] = False
    rows = np.where(mask.sum(axis=1) >= 3)[0]
    if len(rows) == 0:
        return np.zeros((24, 100), dtype=bool)
    r0 = int(rows[0])
    r1 = r0
    for r in rows[1:]:
        if int(r) - r1 <= 6:
            r1 = int(r)
        else:
            break
    band = mask[r0 : r1 + 1, :]
    cols = np.where(band.sum(axis=0) >= 2)[0]
    if len(cols) == 0:
        return np.zeros((24, 100), dtype=bool)
    c0 = int(cols[0])
    char_h = max(12, r1 - r0 + 1)
    span_w = max(40, int(round(char_h * 9.5)))
    raw_sub = band[:, c0 : min(band.shape[1], c0 + span_w)]
    if raw_sub.shape[1] < span_w:
        pad = np.zeros((raw_sub.shape[0], span_w - raw_sub.shape[1]), dtype=bool)
        sub = np.concatenate([raw_sub, pad], axis=1)
    else:
        sub = raw_sub
    pil_m = Image.fromarray((sub * 255).astype(np.uint8)).resize((100, 24), Image.Resampling.NEAREST)
    return np.asarray(pil_m) > 127


def _mask_slice_iou(m1: np.ndarray, m2: np.ndarray, s0: int, s1: int) -> float:
    a, b = m1[:, s0:s1], m2[:, s0:s1]
    u = int((a | b).sum())
    if u < 5:
        return 0.0
    return float((a & b).sum()) / float(u)


def title_iou(m1: np.ndarray, m2: np.ndarray) -> float:
    a, b = m1[:, 30:], m2[:, 30:]
    u = int((a | b).sum())
    if u < 5:
        a, b = m1, m2
        u = int((a | b).sum())
    if u == 0:
        return 0.0
    return float((a & b).sum()) / float(u)


def title_prefix_iou(m1: np.ndarray, m2: np.ndarray) -> float:
    """比较顶部标题前缀（如「饰品」）字形重合度，防止误点进入妆容分区。"""
    a, b = m1[:, :24], m2[:, :24]
    u = int((a | b).sum())
    if u < 5:
        return 1.0
    return float((a & b).sum()) / float(u)


def detect_makeup_divider_y(panel_img: Image.Image, bar_cx: int | None = None) -> int:
    """动态定位左侧栏饰品子区与下方「妆容」之间的金色水平分隔线 Y 坐标（按 bar_cx 自适应，跨分辨率可移植）。"""
    w, h = panel_img.size
    arr = np.asarray(panel_img.convert("RGB"), dtype=np.float32)
    if bar_cx is not None:
        half_w = max(24, int(w * 0.065))
        x0 = max(0, bar_cx - half_w)
        x1 = min(w, bar_cx + half_w)
    else:
        x0, x1 = int(w * 0.030), int(w * 0.175)
    y0, y1 = int(h * 0.620), int(h * 0.830)
    strip = arr[y0:y1, x0:x1, :]
    if strip.size == 0:
        return int(h * 0.724)
    p30 = np.percentile(strip.mean(axis=2), 30, axis=1)
    if float(p30.max()) > 130.0:
        return y0 + int(np.argmax(p30))
    return int(h * 0.724)


def detect_sub_highlight_y(panel_img: Image.Image, div_y: int) -> tuple[int, float]:
    """
    在左侧饰品子区栏 [0.27*h, div_y] 内精准定位当前选中高亮方框的中心 Y 坐标。
    """
    w, h = panel_img.size
    arr = np.asarray(panel_img.convert("RGB"), dtype=np.float32)
    x0, x1 = int(w * 0.035), int(w * 0.165)
    y0 = int(h * 0.270)
    y1 = min(div_y - 2, int(h * 0.740))
    box_h = max(24, int(round(h * 0.072)))
    if y1 - y0 <= box_h + 2:
        return int(h * 0.316), 0.0

    strip = arr[y0:y1, x0:x1, :]
    row_mean = strip.mean(axis=(1, 2))
    row_warm = (strip[:, :, 0] - strip[:, :, 2]).mean(axis=1)

    best_sc = -1e9
    best_yc = y0 + box_h // 2
    limit = len(row_mean) - box_h
    for yy in range(limit):
        top_e = float(row_mean[yy : yy + 3].max())
        bot_w = float(row_warm[yy + max(0, box_h - 14) : yy + box_h + 2].mean())
        bot_seg = strip[yy + max(0, box_h - 3) : yy + box_h + 1, :, :].mean(axis=(0, 2))
        bot_min = float(np.percentile(bot_seg, 20))
        sc = bot_min * 1.2 + top_e * 0.6 + bot_w * 2.0
        if sc > best_sc:
            best_sc = sc
            best_yc = y0 + yy + box_h // 2
    return best_yc, float(best_sc)


MAIN_CATEGORY_ORDER = ["发型", "连衣裙", "外套", "上衣", "下装", "袜子", "鞋子", "饰品"]
ACCESSORY_ORDER = [
    "发饰", "帽子", "耳饰", "颈饰", "腕饰", "项圈", "手套", "面饰",
    "胸饰", "挂饰", "背饰", "戒指", "臂饰", "手持物", "肤绘", "幻形饰物",
]
MAKEUP_SUB_ALL = ["全妆", "底妆", "眉妆", "睫毛", "美瞳", "唇妆", "肤色"]
MAKEUP_TARGET_ORDER = ["底妆", "眉妆", "睫毛", "美瞳", "唇妆"]


class SidebarIconFinder:
    """
    基于内置 24 枚侧边栏标准白底矢量图标模板（8 大类 + 16 饰品子区），
    直接在游戏截图左侧栏精准识别当前可见的所有图标名称与精确像素 Y 坐标：
    - 彻底告别盲猜坐标、跳过胸饰/挂饰/背饰/戒指、重复录区等问题；
    - 自动过滤橙色对勾 ✔ 与选中金色底光，任何分辨率/框选边距均稳定命中（真值 0.85~1.00，串扰 <0.59）。
    """

    def __init__(self) -> None:
        self.acc_names: list[str] = list(ACCESSORY_ORDER)
        self.acc_vecs: np.ndarray | None = None
        self.main_names: list[str] = list(MAIN_CATEGORY_ORDER)
        self.main_vecs: np.ndarray | None = None
        self.makeup_main_vec: np.ndarray | None = None
        self.makeup_full_title: np.ndarray | None = None
        self.makeup_skin_title: np.ndarray | None = None
        self.makeup_sub_names: list[str] = list(MAKEUP_SUB_ALL)
        self.makeup_sub_vecs: np.ndarray | None = None
        if CAT_ICONS_NPZ.exists():
            try:
                d = np.load(CAT_ICONS_NPZ, allow_pickle=False)
                self.acc_names = d["acc_names"].tolist()
                self.acc_vecs = d["acc_vecs"].astype(np.float32)
                self.main_names = d["main_names"].tolist()
                self.main_vecs = d["main_vecs"].astype(np.float32)
                if "makeup_main_vec" in d:
                    self.makeup_main_vec = d["makeup_main_vec"].astype(np.float32)
                if "makeup_full_title" in d:
                    self.makeup_full_title = d["makeup_full_title"].astype(bool)
                if "makeup_skin_title" in d:
                    self.makeup_skin_title = d["makeup_skin_title"].astype(bool)
                if "makeup_sub_names" in d and "makeup_sub_vecs" in d:
                    self.makeup_sub_names = d["makeup_sub_names"].tolist()
                    self.makeup_sub_vecs = d["makeup_sub_vecs"].astype(np.float32)
            except Exception:
                pass

    def available(self) -> bool:
        return self.acc_vecs is not None and self.main_vecs is not None

    @staticmethod
    def find_bar_cx(im: Image.Image) -> int:
        """动态定位左侧分区图标列的精确水平中心 X（对框选左右偏差完全免疫）。"""
        arr = np.asarray(im.convert("RGB"), dtype=np.float32)
        h, w, _ = arr.shape
        x0, x1 = int(w * 0.02), int(w * 0.20)
        roi = arr[int(h * 0.15) : int(h * 0.85), x0:x1, :]
        if roi.size == 0:
            return int(w * 0.095)
        bright = roi.mean(axis=2)
        sat = roi.max(axis=2) - roi.min(axis=2)
        white = ((bright > 195.0) & (sat < 45.0)).astype(np.float32)
        col_prof = white.mean(axis=0)
        kw = max(9, int(w * 0.045) | 1)
        sm = np.convolve(col_prof, np.ones(kw, dtype=np.float32) / kw, mode="same")
        return x0 + int(np.argmax(sm))

    @staticmethod
    def _extract_icon_vec(im_rgb: Image.Image, bar_cx: int, yc: int, side: int) -> np.ndarray:
        w, h = im_rgb.size
        half = side // 2
        x0 = max(0, bar_cx - half)
        y0 = max(0, yc - half)
        x1 = min(w, x0 + side)
        y1 = min(h, y0 + side)
        if x1 - x0 < 12 or y1 - y0 < 12:
            return np.zeros(1024, dtype=np.float32)
        crop = im_rgb.crop((x0, y0, x1, y1)).resize((32, 32), Image.Resampling.BILINEAR)
        arr = np.asarray(crop, dtype=np.float32)
        gray = arr.mean(axis=2)
        sat = arr.max(axis=2) - arr.min(axis=2)
        border = np.concatenate([gray[1, :], gray[-2, :], gray[:, 1], gray[:, -2]])
        bg = float(np.percentile(border, 45))
        fg = np.clip(gray - bg - 12.0, 0.0, 255.0)
        fg *= np.clip(1.0 - np.maximum(0.0, sat - 28.0) / 38.0, 0.0, 1.0)
        fg[:9, :9] = 0.0
        fg[:2, :] = 0.0
        fg[-2:, :] = 0.0
        fg[:, :2] = 0.0
        fg[:, -2:] = 0.0
        v = fg.reshape(-1)
        v = v - v.mean()
        n = float(np.linalg.norm(v))
        return (v / n).astype(np.float32) if n > 1e-5 else np.zeros(1024, dtype=np.float32)

    def _scan_pool(
        self,
        im: Image.Image,
        bar_cx: int,
        y_start: int,
        y_end: int,
        side: int,
        vecs: np.ndarray,
        names: list[str],
        min_score: float = 0.62,
        min_dist_ratio: float = 0.055,
    ) -> list[tuple[int, str, int, float]]:
        im_rgb = im.convert("RGB")
        h = im_rgb.size[1]
        y_start = max(side // 2, y_start)
        y_end = min(h - side // 2, y_end)
        if y_end <= y_start:
            return []
        ys = list(range(y_start, y_end + 1, 6))
        if not ys:
            return []
        qmat = np.stack([self._extract_icon_vec(im_rgb, bar_cx, y, side) for y in ys], axis=0)
        scores = qmat @ vecs.T  # (N, K)

        cand: list[tuple[float, int, str, int]] = []
        for k in range(len(names)):
            bi = int(np.argmax(scores[:, k]))
            sc = float(scores[bi, k])
            if sc >= min_score:
                by = ys[bi]
                for dy in (-4, -2, 2, 4):
                    yy = by + dy
                    if y_start <= yy <= y_end:
                        s2 = float(self._extract_icon_vec(im_rgb, bar_cx, yy, side) @ vecs[k])
                        if s2 > sc:
                            sc, by = s2, yy
                cand.append((sc, k, names[k], by))

        cand.sort(reverse=True)
        kept: list[tuple[int, str, int, float]] = []
        min_dist = max(20, int(h * min_dist_ratio))
        for sc, k, name, by in cand:
            if all(abs(by - ky) >= min_dist for _, _, ky, _ in kept):
                kept.append((k, name, by, sc))
        kept.sort(key=lambda x: x[2])
        return kept

    def _scan_pool_multi(
        self,
        im: Image.Image,
        bar_cx: int,
        y_start: int,
        y_end: int,
        base_ratio: float,
        vecs: np.ndarray,
        names: list[str],
        min_score: float = 0.58,
        min_dist_ratio: float = 0.055,
        dxs: tuple[int, ...] = (-6, 0, 6),
        scales: tuple[float, ...] = (0.86, 1.0, 1.14),
    ) -> list[tuple[int, str, int, float]]:
        h = im.size[1]
        best_by_k: dict[int, tuple[int, str, int, float]] = {}
        for sc_mul in scales:
            side = max(22, int(round(h * base_ratio * sc_mul)))
            for dx in dxs:
                hits = self._scan_pool(
                    im, bar_cx + dx, y_start, y_end, side,
                    vecs, names, min_score=min_score, min_dist_ratio=min_dist_ratio,
                )
                for k, name, by, sc in hits:
                    if k not in best_by_k or sc > best_by_k[k][3]:
                        best_by_k[k] = (k, name, by, sc)
        cand = sorted(best_by_k.values(), key=lambda x: x[3], reverse=True)
        kept: list[tuple[int, str, int, float]] = []
        min_dist = max(20, int(h * min_dist_ratio))
        for item in cand:
            if all(abs(item[2] - k[2]) >= min_dist for k in kept):
                kept.append(item)
        kept.sort(key=lambda x: x[2])
        return kept

    def scan_main_icons(self, im: Image.Image, bar_cx: int) -> dict[str, tuple[int, float]]:
        if self.main_vecs is None:
            return {}
        h = im.size[1]
        hits = self._scan_pool_multi(
            im, bar_cx, int(h * 0.16), int(h * 0.93), 0.082,
            self.main_vecs, self.main_names, min_score=0.58, min_dist_ratio=0.075,
        )
        return {name: (by, sc) for _, name, by, sc in hits}

    def scan_acc_icons(
        self, im: Image.Image, bar_cx: int, y_start: int, y_end: int
    ) -> list[tuple[int, str, int, float]]:
        if self.acc_vecs is None:
            return []
        return self._scan_pool_multi(
            im, bar_cx, y_start, y_end, 0.068,
            self.acc_vecs, self.acc_names, min_score=0.58, min_dist_ratio=0.055,
        )

    def scan_makeup_sub_icons(
        self, im: Image.Image, bar_cx: int, y_start: int, y_end: int
    ) -> list[tuple[int, str, int, float]]:
        """用 7 枚真实提取的妆容子区模板精准识别子栏可见图标（多尺度 + ±6px 水平微调）。"""
        if self.makeup_sub_vecs is None:
            return []
        return self._scan_pool_multi(
            im, bar_cx, y_start, y_end, 0.068,
            self.makeup_sub_vecs, self.makeup_sub_names, min_score=0.56, min_dist_ratio=0.055,
        )

    def is_makeup_sidebar_visible(self, im: Image.Image, bar_cx: int) -> bool:
        """纯视觉判定当前左侧栏是否处于妆容分区（不依赖任何语言文字掩码）。"""
        h = im.size[1]
        main_hits = self.scan_main_icons(im, bar_cx)
        cloth_mid = sum(
            1 for nm in ("上衣", "下装", "袜子", "鞋子")
            if nm in main_hits and main_hits[nm][1] >= 0.72 and int(h * 0.14) <= main_hits[nm][0] <= int(h * 0.72)
        )
        if cloth_mid >= 2:
            return False
        mk_x, mk_y, mk_sc = self.find_makeup_main_icon(im, bar_cx)
        if mk_sc >= 0.66 and mk_y < int(h * 0.56):
            return True
        sub_vis = self.scan_makeup_sub_icons(im, bar_cx, int(h * 0.18), int(h * 0.88))
        strong_subs = sum(1 for _, _, _, sc in sub_vis if sc >= 0.60)
        return strong_subs >= 2

    def detect_selected_makeup_sub(
        self,
        im: Image.Image,
        bar_cx: int,
        vis: list[tuple[int, str, int, float]] | None = None,
    ) -> str | None:
        """纯视觉检测当前高亮选中的妆容子图标名称（通过槽位四角底色+外框金边亮度对比，跨语言通用）。"""
        h, w = im.size[1], im.size[0]
        if vis is None:
            vis = self.scan_makeup_sub_icons(im, bar_cx, int(h * 0.18), int(h * 0.90))
        if len(vis) < 2:
            return None

        # 推算相邻槽位步长，并在未直接命中时补全顶部「全妆」与底部「肤色」候选槽位
        cands: dict[str, int] = {name: by for _, name, by, sc in vis if sc >= 0.54}
        pts = sorted((idx, by) for idx, _name, by, sc in vis if sc >= 0.56)
        steps = [
            (pts[i + 1][1] - pts[i][1]) / (pts[i + 1][0] - pts[i][0])
            for i in range(len(pts) - 1)
            if pts[i + 1][0] > pts[i][0]
        ]
        step = float(np.median(steps)) if steps else h * 0.072
        if "全妆" not in cands and "底妆" in cands:
            est_y = int(round(cands["底妆"] - step))
            if int(h * 0.16) <= est_y <= int(h * 0.85):
                cands["全妆"] = est_y
        if "肤色" not in cands and "唇妆" in cands:
            est_y = int(round(cands["唇妆"] + step))
            if int(h * 0.16) <= est_y <= int(h * 0.92):
                cands["肤色"] = est_y

        arr = np.asarray(im.convert("RGB"), dtype=np.float32)
        half = max(16, int(round(h * 0.040)))
        rim = max(2, int(round(half * 0.16)))
        corner = max(4, int(round(half * 0.28)))
        scores: list[tuple[float, str]] = []
        for name, by in cands.items():
            x0 = max(0, bar_cx - half)
            x1 = min(w, bar_cx + half)
            y0 = max(0, by - half)
            y1 = min(h, by + half)
            if x1 - x0 < 12 or y1 - y0 < 12:
                continue
            box = arr[y0:y1, x0:x1]
            # 槽位外框 + 四角背景（避开中心白色图标）
            parts = [
                box[:rim, :, :].reshape(-1, 3),
                box[-rim:, :, :].reshape(-1, 3),
                box[:, :rim, :].reshape(-1, 3),
                box[:, -rim:, :].reshape(-1, 3),
                box[:corner, :corner, :].reshape(-1, 3),
                box[:corner, -corner:, :].reshape(-1, 3),
                box[-corner:, :corner, :].reshape(-1, 3),
                box[-corner:, -corner:, :].reshape(-1, 3),
            ]
            sample = np.concatenate(parts, axis=0)
            lum = float(sample.mean())
            bright_frac = float((sample.mean(axis=1) > 155.0).mean())
            scores.append((lum + bright_frac * 80.0, name))
        if len(scores) < 2:
            return None
        scores.sort(key=lambda x: x[0], reverse=True)
        if scores[0][0] - scores[1][0] >= 12.0:
            return scores[0][1]
        return None

    def is_makeup_skin_title(self, panel_img: Image.Image) -> bool:
        """纯视觉检测当前页是否为「妆容 · 肤色」（不依赖中文标题字形）。"""
        bcx = self.find_bar_cx(panel_img)
        return self.detect_selected_makeup_sub(panel_img, bcx) == "肤色"

    def find_makeup_main_icon(self, im: Image.Image, bar_cx: int) -> tuple[int, int, float]:
        """用真实提取的「妆容（粉饼+口红）」模板精准定位妆容主图标中心 (x, y, score)（多尺度 + ±6px）。"""
        if self.makeup_main_vec is None:
            return bar_cx, int(im.size[1] * 0.77), 0.0
        im_rgb = im.convert("RGB")
        h = im_rgb.size[1]
        best_sc = -1.0
        best_x = bar_cx
        best_y = int(h * 0.77)
        best_side = max(28, int(round(h * 0.082)))
        for sc_mul in (0.88, 1.0, 1.12):
            side = max(26, int(round(h * 0.082 * sc_mul)))
            for dx in (-6, 0, 6):
                cx = bar_cx + dx
                for yy in range(int(h * 0.14), int(h * 0.90), 6):
                    sc = float(self._extract_icon_vec(im_rgb, cx, yy, side) @ self.makeup_main_vec)
                    if sc > best_sc:
                        best_sc, best_x, best_y, best_side = sc, cx, yy, side
        for dy in (-4, -2, 2, 4):
            yy = best_y + dy
            if int(h * 0.12) <= yy <= int(h * 0.92):
                sc = float(self._extract_icon_vec(im_rgb, best_x, yy, best_side) @ self.makeup_main_vec)
                if sc > best_sc:
                    best_sc, best_y = sc, yy
        return best_x, best_y, best_sc

    def makeup_title_scores(self, panel_img: Image.Image) -> tuple[float, float, np.ndarray]:
        """返回 (前缀「妆容」IoU, 子标题「全妆」IoU, 归一化标题掩码)，对框选上下/左右偏移完全免疫。"""
        tmask = extract_title_mask_norm(panel_img)
        if self.makeup_full_title is None:
            return 1.0, 0.0, tmask
        pref_iou = _mask_slice_iou(self.makeup_full_title, tmask, 0, 24)
        full_iou = _mask_slice_iou(self.makeup_full_title, tmask, 32, 58) if pref_iou >= 0.45 else 0.0
        return pref_iou, full_iou, tmask

    def is_makeup_title(self, panel_img: Image.Image) -> bool:
        """通过纯视觉侧栏图标验证当前页面确实在妆容分区（跨所有游戏语言通用）。"""
        bcx = self.find_bar_cx(panel_img)
        return self.is_makeup_sidebar_visible(panel_img, bcx)

    def is_makeup_fullset_title(self, panel_img: Image.Image) -> bool:
        """纯视觉检测当前页是否为「妆容 · 全妆」（不依赖中文标题字形）。"""
        bcx = self.find_bar_cx(panel_img)
        return self.detect_selected_makeup_sub(panel_img, bcx) == "全妆"


def _save_png_fast(img: Image.Image, path: Path) -> None:
    tmp = path.with_name(f"{path.name}.tmp")
    img.save(tmp, format="PNG", compress_level=1)
    os.replace(tmp, path)


def apply_noactivate_topmost(win: tk.Misc, colorkey_rgb: tuple[int, int, int] | None = None) -> None:
    try:
        hwnd = user32.GetParent(win.winfo_id()) or win.winfo_id()
        ex_style = user32.GetWindowLongW(hwnd, GWL_EXSTYLE)
        new_style = ex_style | WS_EX_TOPMOST | WS_EX_TOOLWINDOW | WS_EX_NOACTIVATE
        if colorkey_rgb is not None:
            new_style |= WS_EX_LAYERED
        user32.SetWindowLongW(hwnd, GWL_EXSTYLE, new_style)
        if colorkey_rgb is not None:
            r, g, b = colorkey_rgb
            colorref = (r & 0xFF) | ((g & 0xFF) << 8) | ((b & 0xFF) << 16)
            user32.SetLayeredWindowAttributes(hwnd, colorref, 255, LWA_COLORKEY)
        user32.SetWindowPos(
            hwnd, HWND_TOPMOST, 0, 0, 0, 0, SWP_NOMOVE | SWP_NOSIZE | SWP_NOACTIVATE
        )
    except Exception:
        pass


def show_toast(master: tk.Tk, title: str, message: str, duration_ms: int = 5000) -> None:
    pal = _ACTIVE_OVERLAY_THEME
    toast = tk.Toplevel(master)
    toast.overrideredirect(True)
    toast.attributes("-topmost", True)
    toast.configure(bg=pal["bg"], highlightbackground=pal["border"], highlightthickness=2)

    tk.Label(
        toast,
        text=title,
        font=("Microsoft YaHei UI", 10, "bold"),
        fg=pal["accent"],
        bg=pal["header_bg"],
        anchor="w",
        padx=14,
        pady=6,
    ).pack(fill="x")

    tk.Label(
        toast,
        text=message,
        font=("Microsoft YaHei UI", 9),
        fg=pal["text"],
        bg=pal["bg"],
        anchor="w",
        justify="left",
        wraplength=340,
        padx=14,
        pady=9,
    ).pack(fill="both", expand=True)

    toast.update_idletasks()
    tw = max(toast.winfo_reqwidth(), 310)
    th = toast.winfo_reqheight()
    sw = master.winfo_screenwidth()
    toast.geometry(f"{tw}x{th}+{sw - tw - 28}+36")

    toast.bind("<Button-1>", lambda _e: toast.destroy())
    toast.after(80, lambda: apply_noactivate_topmost(toast))
    toast.after(duration_ms, lambda: toast.destroy() if toast.winfo_exists() else None)


_BALL_I18N: dict[str, dict[str, str]] = {
    "zh": {
        "ready": "就绪 · 动鼠标可随时中断",
        "open_main": "打开主页面",
        "mode_scope": "录入模式与范围",
        "full": "全新录入",
        "inc": "更新录入",
        "all": "全区域",
        "single": "单独区域",
        "c_full": "全新服装录入",
        "m_full": "全新妆容录入",
        "c_inc": "更新服装录入",
        "m_inc": "更新妆容录入",
        "c_s_full": "单区服装录入",
        "m_s_full": "单区妆容录入",
        "c_s_inc": "单区服装更新",
        "m_s_inc": "单区妆容更新",
        "recording": "录入中",
        "prep": "准备录入...",
        "prog_ready": "后台并发匹配就绪",
        "inc_status": "更新录入模式 · 遇到已有部件自动换区",
        "full_status": "全新录入模式 · 就绪 · 动鼠标可随时中断",
        "single_status": "单独区域模式 · 只录取当前所在分区",
        "all_status": "全区域模式 · 自动遍历全部游戏分区",
        "cancel": "取消",
        "ack": "我已知晓，不再提示",
        "inc_title": "✦  更新录入模式 · 排序确认",
        "inc_body": "请确认游戏内衣柜 / 妆容排序已设为：\n【按获取时间】且【最新获取在前】\n\n更新录入将逐屏后台匹配，遇到已有部件即自动停下换区，\n并在原录入数据中增量插入新服饰（不会覆盖旧数据）。",
        "single_title": "✦  单独区域模式 · 确认提示",
        "single_body": "请确认已经选好单独区域，本模式只录取当前区域。\n\n本模式不会自动切换左侧分区，\n匹配完成后自动合并到现有数据中（不会覆盖其他区域）。",
    },
    "tw": {
        "ready": "就緒 · 移動滑鼠可隨時中斷",
        "open_main": "開啟主頁面",
        "mode_scope": "錄入模式與範圍",
        "full": "全新錄入",
        "inc": "更新錄入",
        "all": "全區域",
        "single": "單獨區域",
        "c_full": "全新服裝錄入",
        "m_full": "全新妝容錄入",
        "c_inc": "更新服裝錄入",
        "m_inc": "更新妝容錄入",
        "c_s_full": "單區服裝錄入",
        "m_s_full": "單區妝容錄入",
        "c_s_inc": "單區服裝更新",
        "m_s_inc": "單區妝容更新",
        "recording": "錄入中",
        "prep": "準備錄入...",
        "prog_ready": "背景並發匹配就緒",
        "inc_status": "更新錄入模式 · 遇到已有部件自動換區",
        "full_status": "全新錄入模式 · 就緒 · 移動滑鼠可隨時中斷",
        "single_status": "單獨區域模式 · 僅錄取目前所在分區",
        "all_status": "全區域模式 · 自動遍歷全部遊戲分區",
        "cancel": "取消",
        "ack": "我已知曉，不再提示",
        "inc_title": "✦  更新錄入模式 · 排序確認",
        "inc_body": "請確認遊戲內衣櫃 / 妝容排序已設為：\n【按獲取時間】且【最新獲取在前】\n\n更新錄入將逐屏背景匹配，遇到已有部件即自動停下換區，\n並在原錄入資料中增量插入新服飾（不會覆蓋舊資料）。",
        "single_title": "✦  單獨區域模式 · 確認提示",
        "single_body": "請確認已經選好單獨區域，本模式僅錄取目前區域。\n\n本模式不會自動切換左側分區，\n匹配完成後自動合併到現有資料中（不會覆蓋其他區域）。",
    },
    "en": {
        "ready": "Ready · Move mouse to stop",
        "open_main": "Open Main Window",
        "mode_scope": "Capture Mode & Scope",
        "full": "Full Scan",
        "inc": "Incremental",
        "all": "All Areas",
        "single": "Single Area",
        "c_full": "Full Clothes",
        "m_full": "Full Makeup",
        "c_inc": "Update Clothes",
        "m_inc": "Update Makeup",
        "c_s_full": "Area Clothes",
        "m_s_full": "Area Makeup",
        "c_s_inc": "Update Area C",
        "m_s_inc": "Update Area M",
        "recording": "Capturing",
        "prep": "Preparing...",
        "prog_ready": "Background matcher ready",
        "inc_status": "Incremental · Stops on owned items",
        "full_status": "Full Scan · Move mouse to stop",
        "single_status": "Single Area · Current category only",
        "all_status": "All Areas · Auto-traverse all tabs",
        "cancel": "Cancel",
        "ack": "Got it, don't show again",
        "inc_title": "✦  Incremental Mode · Sort Check",
        "inc_body": "Ensure in-game Wardrobe / Makeup sort is:\n[By Obtain Time] with [Newest First]\n\nIncremental scan stops when owned items are reached\nand merges new items without overwriting.",
        "single_title": "✦  Single Area Mode · Notice",
        "single_body": "Ensure you have selected the target category.\n\nThis mode only captures the current category\nand merges into existing data without switching tabs.",
    },
    "ja": {
        "ready": "待機中 · マウス移動で中断",
        "open_main": "メイン画面を開く",
        "mode_scope": "取込モードと範囲",
        "full": "全件取込",
        "inc": "差分更新",
        "all": "全エリア",
        "single": "単一エリア",
        "c_full": "衣装 全件取込",
        "m_full": "メイク 全件取込",
        "c_inc": "衣装 差分更新",
        "m_inc": "メイク 差分更新",
        "c_s_full": "単区 衣装取込",
        "m_s_full": "単区 メイク取込",
        "c_s_inc": "単区 衣装更新",
        "m_s_inc": "単区 メイク更新",
        "recording": "取込中",
        "prep": "準備中...",
        "prog_ready": "バックグラウンド照合待機",
        "inc_status": "差分更新 · 所持済みアイテムで自動停止",
        "full_status": "全件取込 · マウス移動でいつでも中断",
        "single_status": "単一エリア · 現在のカテゴリのみ取込",
        "all_status": "全エリア · 全カテゴリを自動巡回",
        "cancel": "キャンセル",
        "ack": "確認しました（今後表示しない）",
        "inc_title": "✦  差分更新モード · 並び順の確認",
        "inc_body": "ゲーム内の並び順が【入手順（新しい順）】に\n設定されていることを確認してください。\n\n所持済みアイテムに到達すると自動で次の区分へ進み、\n既存データに新しいアイテムのみを追加します。",
        "single_title": "✦  単一エリアモード · 確認",
        "single_body": "対象のカテゴリを選択済みであることを確認してください。\n\n左側のタブを切り替えず現在の画面のみを取り込み、\n既存データへ安全に統合します。",
    },
}

# Extend _BALL_I18N with capture flow, overlay, confirm dialog & status messages (4 languages)
_BALL_I18N["zh"].update({
    "move_to_stop": "动鼠标停",
    "region_tip": "按住左键框选整个衣柜面板，松开确认  |  右键或 ESC 取消",
    "confirm_title": "✦  准备开始自动录入",
    "confirm_body": "录入途中接管屏幕将导致中断。\n数据会残留至中断处（移动鼠标即可中断）。",
    "confirm_ok": "确定",
    "confirm_cancel": "取消录入",
    "cat_makeup": "妆容",
    "current_area": "当前区域",
    "current_makeup_area": "当前妆容区域",
    "cap_stopped": "录入已中断...",
    "cap_mouse_stop": "检测到手动移动鼠标，已中断录入",
    "cap_f8_stop": "已按 F8 中断录入",
    "cap_inc_match_page": "更新匹配 [{cat}] 第 {page} 屏...",
    "cap_inc_hit_owned": "[{cat}] 命中已有部件，切换下一区",
    "cap_scroll_adjust": "[{cat}] 滚动略慢，温和回调步数至 {steps}",
    "cap_capturing_page": "录入中 [{cat}] 第 {page} 屏",
    "admin_title": "缺少管理员权限",
    "admin_body": "需要管理员权限才能模拟点击并置顶悬浮球；请重新启动并在 UAC 中选择「是」。",
    "mk_admin_body": "需要管理员权限才能录入。请重新启动并在 UAC 中选择「是」。",
    "reselect_title": "需要重新框选",
    "reselect_body": "默认框选区域超出当前屏幕，请重新框选。",
    "cap_prep_single": "正在激活游戏窗口并准备录入...",
    "cap_prep_all": "正在激活游戏窗口并识别左侧分区图标...",
    "cap_single_running": "单独区域录入中（仅当前分区）...",
    "cap_single_status": "单区录入：当前区域",
    "cap_cat_prog": "录入 [{cat}] ({cur}/{total})",
    "cap_switch_cat": "切换分区：{cat}",
    "cap_locate_icon": "定位图标：{cat}",
    "game_no_resp_title": "游戏未响应模拟操作",
    "game_no_resp_body": "请确认游戏为无边框窗口模式且未被弹窗遮挡。",
    "cap_acc_retry": "检测到饰品未展开，正在自动校准重试 ({n}/3)...",
    "cap_acc_enter_prog": "展开饰品并录入 [{cat}] ({cur}/{total})",
    "cap_acc_return": "检测到偏离饰品区，正在自动返回定位 [{cat}]...",
    "acc_fail_title": "饰品分区定位失败",
    "acc_fail_body": "未能检测到饰品子分区图标，已保留前 7 大区数据并收尾匹配。",
    "cap_saving": "正在保存截图...",
    "cap_interrupted_msg": "录入已中断（数据残留至中断处）：已保存 {cats} 个分区 / {pages} 屏（{secs}s）",
    "cap_interrupted_status": "已中断（正在收尾匹配）",
    "cap_done_msg": "录入完成（{secs}s · {cats}区/{pages}屏），正在收尾并发匹配...",
    "cap_done_skipped": "（未进入：{skipped}，可切换单独区域补录）",
    "cap_done_status": "录入完成 ({cats}区/{pages}屏)",
    "cap_error_msg": "录入出错：{err}",
    "cap_error_title": "录入出错",
    "mk_prep_single": "正在准备单独区域妆容录入...",
    "mk_prep_all": "正在识别左侧「妆容」分区状态...",
    "mk_single_running": "单独区域妆容录入中（仅当前分区）...",
    "mk_single_status": "单区妆容录入：当前区域",
    "mk_find_icon": "下滑左侧栏寻找「妆容」图标...",
    "mk_expand_try": "点击展开「妆容」分区 ({n}/4)...",
    "mk_fail_title": "未检测到妆容子栏",
    "mk_fail_body": "未能展开游戏左侧「妆容」子菜单，请先在游戏内点开妆容后重试。",
    "mk_interrupted_msg": "妆容录入已中断：已保存 {cats} 个子区 / {pages} 屏（{secs}s）",
    "mk_done_msg": "妆容录入完成（{secs}s · {cats}区/{pages}屏），正在高精匹配...",
    "mk_error_msg": "妆容录入出错：{err}",
})

_BALL_I18N["tw"].update({
    "move_to_stop": "動滑鼠停",
    "region_tip": "按住左鍵框選整個衣櫃面板，放開確認  |  右鍵或 ESC 取消",
    "confirm_title": "✦  準備開始自動錄入",
    "confirm_body": "錄入途中接管螢幕將導致中斷。\n資料會殘留至中斷處（移動滑鼠即可中斷）。",
    "confirm_ok": "確定",
    "confirm_cancel": "取消錄入",
    "cat_makeup": "妝容",
    "current_area": "目前區域",
    "current_makeup_area": "目前妝容區域",
    "cap_stopped": "錄入已中斷...",
    "cap_mouse_stop": "偵測到手動移動滑鼠，已中斷錄入",
    "cap_f8_stop": "已按 F8 中斷錄入",
    "cap_inc_match_page": "更新匹配 [{cat}] 第 {page} 屏...",
    "cap_inc_hit_owned": "[{cat}] 命中已有部件，切換下一區",
    "cap_scroll_adjust": "[{cat}] 捲動略慢，溫和回調步數至 {steps}",
    "cap_capturing_page": "錄入中 [{cat}] 第 {page} 屏",
    "admin_title": "缺少管理員權限",
    "admin_body": "需要管理員權限才能模擬點擊並置頂懸浮球；請重新啟動並在 UAC 中選擇「是」。",
    "mk_admin_body": "需要管理員權限才能錄入。請重新啟動並在 UAC 中選擇「是」。",
    "reselect_title": "需要重新框選",
    "reselect_body": "預設框選區域超出目前螢幕，請重新框選。",
    "cap_prep_single": "正在啟用遊戲視窗並準備錄入...",
    "cap_prep_all": "正在啟用遊戲視窗並辨識左側分區圖示...",
    "cap_single_running": "單獨區域錄入中（僅目前分區）...",
    "cap_single_status": "單區錄入：目前區域",
    "cap_cat_prog": "錄入 [{cat}] ({cur}/{total})",
    "cap_switch_cat": "切換分區：{cat}",
    "cap_locate_icon": "定位圖示：{cat}",
    "game_no_resp_title": "遊戲未回應模擬操作",
    "game_no_resp_body": "請確認遊戲為無邊框視窗模式且未被彈窗遮擋。",
    "cap_acc_retry": "偵測到飾品未展開，正在自動校準重試 ({n}/3)...",
    "cap_acc_enter_prog": "展開飾品並錄入 [{cat}] ({cur}/{total})",
    "cap_acc_return": "偵測到偏離飾品區，正在自動返回定位 [{cat}]...",
    "acc_fail_title": "飾品分區定位失敗",
    "acc_fail_body": "未能偵測到飾品子分區圖示，已保留前 7 大區資料並收尾匹配。",
    "cap_saving": "正在儲存截圖...",
    "cap_interrupted_msg": "錄入已中斷（資料殘留至中斷處）：已儲存 {cats} 個分區 / {pages} 屏（{secs}s）",
    "cap_interrupted_status": "已中斷（正在收尾匹配）",
    "cap_done_msg": "錄入完成（{secs}s · {cats}區/{pages}屏），正在收尾並發匹配...",
    "cap_done_skipped": "（未進入：{skipped}，可切換單獨區域補錄）",
    "cap_done_status": "錄入完成 ({cats}區/{pages}屏)",
    "cap_error_msg": "錄入出錯：{err}",
    "cap_error_title": "錄入出錯",
    "mk_prep_single": "正在準備單獨區域妝容錄入...",
    "mk_prep_all": "正在辨識左側「妝容」分區狀態...",
    "mk_single_running": "單獨區域妝容錄入中（僅目前分區）...",
    "mk_single_status": "單區妝容錄入：目前區域",
    "mk_find_icon": "下滑左側欄尋找「妝容」圖示...",
    "mk_expand_try": "點擊展開「妝容」分區 ({n}/4)...",
    "mk_fail_title": "未偵測到妝容子欄",
    "mk_fail_body": "未能展開遊戲左側「妝容」子選單，請先在遊戲內點開妝容後重試。",
    "mk_interrupted_msg": "妝容錄入已中斷：已儲存 {cats} 個子區 / {pages} 屏（{secs}s）",
    "mk_done_msg": "妝容錄入完成（{secs}s · {cats}區/{pages}屏），正在高精匹配...",
    "mk_error_msg": "妝容錄入出錯：{err}",
})

_BALL_I18N["en"].update({
    "move_to_stop": "Move=Stop",
    "region_tip": "Drag left mouse to select the wardrobe panel, release to confirm  |  Right-click or ESC to cancel",
    "confirm_title": "✦  Ready to Start Auto-Capture",
    "confirm_body": "Taking over the screen will interrupt capture.\nMove the mouse anytime to stop.",
    "confirm_ok": "Start",
    "confirm_cancel": "Cancel",
    "cat_makeup": "Makeup",
    "current_area": "Current Area",
    "current_makeup_area": "Current Makeup Area",
    "cap_stopped": "Capture stopped...",
    "cap_mouse_stop": "Mouse movement detected, capture stopped",
    "cap_f8_stop": "Stopped capture (F8)",
    "cap_inc_match_page": "Matching [{cat}] page {page}...",
    "cap_inc_hit_owned": "[{cat}] hit owned item, switching tab",
    "cap_scroll_adjust": "[{cat}] scroll slow, adjusting steps to {steps}",
    "cap_capturing_page": "Capturing [{cat}] page {page}",
    "admin_title": "Administrator Permission Required",
    "admin_body": "Administrator permission is required for simulated clicks and the always-on-top overlay. Please restart and select 'Yes' in UAC.",
    "mk_admin_body": "Administrator permission is required to capture. Please restart and select 'Yes' in UAC.",
    "reselect_title": "Reselect Capture Area",
    "reselect_body": "The default capture area is outside the current screen. Please reselect.",
    "cap_prep_single": "Focusing game window and preparing capture...",
    "cap_prep_all": "Focusing game window and detecting sidebar icons...",
    "cap_single_running": "Single area capture (current tab only)...",
    "cap_single_status": "Single Area: Current Tab",
    "cap_cat_prog": "Capturing [{cat}] ({cur}/{total})",
    "cap_switch_cat": "Switching tab: {cat}",
    "cap_locate_icon": "Locating icon: {cat}",
    "game_no_resp_title": "Game Not Responding",
    "game_no_resp_body": "Please ensure the game is in Borderless Window mode and not blocked by popups.",
    "cap_acc_retry": "Accessories not expanded, recalibrating ({n}/3)...",
    "cap_acc_enter_prog": "Opening Accessories [{cat}] ({cur}/{total})",
    "cap_acc_return": "Left Accessories panel, returning to [{cat}]...",
    "acc_fail_title": "Accessories Detection Failed",
    "acc_fail_body": "Could not detect accessory sub-icons. Keeping the first 7 categories and finishing match.",
    "cap_saving": "Saving screenshots...",
    "cap_interrupted_msg": "Capture interrupted: saved {cats} tabs / {pages} screens ({secs}s)",
    "cap_interrupted_status": "Interrupted (finishing match)",
    "cap_done_msg": "Capture done ({secs}s · {cats} tabs/{pages} screens), finalizing match...",
    "cap_done_skipped": " (Skipped: {skipped}; use Single Area to add)",
    "cap_done_status": "Done ({cats} tabs/{pages} screens)",
    "cap_error_msg": "Capture error: {err}",
    "cap_error_title": "Capture Error",
    "mk_prep_single": "Preparing single-area makeup capture...",
    "mk_prep_all": "Detecting Makeup sidebar state...",
    "mk_single_running": "Single area makeup capture (current tab only)...",
    "mk_single_status": "Single Makeup Area: Current Tab",
    "mk_find_icon": "Scrolling sidebar for Makeup icon...",
    "mk_expand_try": "Expanding Makeup tab ({n}/4)...",
    "mk_fail_title": "Makeup Sub-menu Not Found",
    "mk_fail_body": "Could not expand the Makeup sub-menu. Please open Makeup in-game and retry.",
    "mk_interrupted_msg": "Makeup capture interrupted: saved {cats} tabs / {pages} screens ({secs}s)",
    "mk_done_msg": "Makeup capture done ({secs}s · {cats} tabs/{pages} screens), matching...",
    "mk_error_msg": "Makeup capture error: {err}",
})

_BALL_I18N["ja"].update({
    "move_to_stop": "移動で停止",
    "region_tip": "左ドラッグでワードローブ全体を選択し離して確定  |  右クリックまたは ESC でキャンセル",
    "confirm_title": "✦  自動取込を開始します",
    "confirm_body": "取込中に画面を操作すると中断されます。\nマウスを動かすとすぐ中断できます。",
    "confirm_ok": "開始",
    "confirm_cancel": "キャンセル",
    "cat_makeup": "メイク",
    "current_area": "現在のエリア",
    "current_makeup_area": "現在のメイクエリア",
    "cap_stopped": "取込を中断しました...",
    "cap_mouse_stop": "マウス操作を検知したため中断しました",
    "cap_f8_stop": "F8 キーで取込を中断しました",
    "cap_inc_match_page": "差分照合中 [{cat}] {page} 画面目...",
    "cap_inc_hit_owned": "[{cat}] 所持済みを検知、次の区分へ切替",
    "cap_scroll_adjust": "[{cat}] スクロール速度を調整（{steps} ステップ）",
    "cap_capturing_page": "取込中 [{cat}] {page} 画面目",
    "admin_title": "管理者権限が必要です",
    "admin_body": "自動操作と最前面オーバーレイには管理者権限が必要です。再起動して UAC で「はい」を選択してください。",
    "mk_admin_body": "取り込みには管理者権限が必要です。再起動して UAC で「はい」を選択してください。",
    "reselect_title": "範囲を再選択してください",
    "reselect_body": "既定の選択範囲が画面外です。もう一度範囲を選択してください。",
    "cap_prep_single": "ゲーム画面をアクティブにして準備中...",
    "cap_prep_all": "ゲーム画面をアクティブにして左アイコンを認識中...",
    "cap_single_running": "単一エリア取込中（現在の区分のみ）...",
    "cap_single_status": "単区取込：現在のエリア",
    "cap_cat_prog": "取込中 [{cat}] ({cur}/{total})",
    "cap_switch_cat": "区分切替：{cat}",
    "cap_locate_icon": "アイコン検出：{cat}",
    "game_no_resp_title": "ゲームが操作に応答しません",
    "game_no_resp_body": "ゲームがボーダレスウィンドウモードで、ポップアップに隠れていないか確認してください。",
    "cap_acc_retry": "アクセサリー未展開、自動再調整中 ({n}/3)...",
    "cap_acc_enter_prog": "アクセサリー展開・取込 [{cat}] ({cur}/{total})",
    "cap_acc_return": "アクセサリー外を検知、[{cat}] へ復帰中...",
    "acc_fail_title": "アクセサリー区分の検出に失敗",
    "acc_fail_body": "アクセサリーのサブアイコンを検出できませんでした。最初の7区分を保持して照合します。",
    "cap_saving": "スクリーンショットを保存中...",
    "cap_interrupted_msg": "取込中断：{cats} 区分 / {pages} 画面を保存（{secs}s）",
    "cap_interrupted_status": "中断済み（照合を完了中）",
    "cap_done_msg": "取込完了（{secs}s · {cats}区分/{pages}画面）、並列照合を完了中...",
    "cap_done_skipped": "（未進入：{skipped}、単一エリアで追加取込可能）",
    "cap_done_status": "取込完了 ({cats}区分/{pages}画面)",
    "cap_error_msg": "取込エラー：{err}",
    "cap_error_title": "取込エラー",
    "mk_prep_single": "単一エリアのメイク取込を準備中...",
    "mk_prep_all": "左側の「メイク」区分を認識中...",
    "mk_single_running": "単一エリアのメイク取込中（現在の区分のみ）...",
    "mk_single_status": "単区メイク取込：現在のエリア",
    "mk_find_icon": "左バーをスクロールして「メイク」を検索中...",
    "mk_expand_try": "「メイク」区分を展開中 ({n}/4)...",
    "mk_fail_title": "メイクサブメニューが見つかりません",
    "mk_fail_body": "左側の「メイク」を展開できませんでした。ゲーム内でメイクを開いて再試行してください。",
    "mk_interrupted_msg": "メイク取込中断：{cats} サブ区分 / {pages} 画面を保存（{secs}s）",
    "mk_done_msg": "メイク取込完了（{secs}s · {cats}区分/{pages}画面）、照合中...",
    "mk_error_msg": "メイク取込エラー：{err}",
})

_CAT_DISPLAY_FALLBACK: dict[str, dict[str, str]] = {
    "tw": {
        "发型": "髮型", "连衣裙": "連身裙", "外套": "外套", "上衣": "上衣",
        "下装": "下裝", "袜子": "襪子", "鞋子": "鞋子", "饰品": "飾品",
        "饰品/发饰": "飾品/髮飾", "饰品/帽子": "飾品/帽子", "饰品/耳饰": "飾品/耳飾",
        "饰品/颈饰": "飾品/頸飾", "饰品/腕饰": "飾品/腕飾", "饰品/项圈": "飾品/頸鍊",
        "饰品/手套": "飾品/手套", "饰品/面饰": "飾品/面飾", "饰品/胸饰": "飾品/胸飾",
        "饰品/挂饰": "飾品/掛飾", "饰品/背饰": "飾品/背飾", "饰品/戒指": "飾品/戒指",
        "饰品/臂饰": "飾品/臂飾", "饰品/手持物": "飾品/手持物", "饰品/肤绘": "飾品/膚繪",
        "饰品/幻形饰物": "飾品/幻形飾物",
        "底妆": "底妝", "眉妆": "眉妝", "睫毛": "睫毛", "美瞳": "美瞳", "唇妆": "唇妝",
    },
    "en": {
        "发型": "Hair", "连衣裙": "Dresses", "外套": "Outerwear", "上衣": "Tops",
        "下装": "Bottoms", "袜子": "Socks", "鞋子": "Shoes", "饰品": "Accessories",
        "饰品/发饰": "Hair Accessories", "饰品/帽子": "Headwear", "饰品/耳饰": "Earrings",
        "饰品/颈饰": "Neckwear", "饰品/腕饰": "Bracelets", "饰品/项圈": "Chokers",
        "饰品/手套": "Gloves", "饰品/面饰": "Face Decorations", "饰品/胸饰": "Chest Accessories",
        "饰品/挂饰": "Pendants", "饰品/背饰": "Backpieces", "饰品/戒指": "Rings",
        "饰品/臂饰": "Arm Decorations", "饰品/手持物": "Handhelds", "饰品/肤绘": "Body Paint",
        "饰品/幻形饰物": "Shapeshifting Accessories",
        "底妆": "Base Makeup", "眉妆": "Eyebrows", "睫毛": "Eyelashes", "美瞳": "Contact Lenses", "唇妆": "Lips",
    },
    "ja": {
        "发型": "ヘアスタイル", "连衣裙": "ドレス", "外套": "コート", "上衣": "トップス",
        "下装": "ボトムス", "袜子": "ソックス", "鞋子": "シューズ", "饰品": "アクセサリー",
        "饰品/发饰": "髪飾り", "饰品/帽子": "帽子", "饰品/耳饰": "耳飾り",
        "饰品/颈饰": "首飾り", "饰品/腕饰": "手飾り", "饰品/项圈": "チョーカー",
        "饰品/手套": "手袋", "饰品/面饰": "顔飾り", "饰品/胸饰": "胸飾り",
        "饰品/挂饰": "掛け装飾", "饰品/背饰": "背飾り", "饰品/戒指": "指輪",
        "饰品/臂饰": "腕飾り", "饰品/手持物": "手持品", "饰品/肤绘": "シール",
        "饰品/幻形饰物": "変幻装飾",
        "底妆": "ベース", "眉妆": "アイブロウ", "睫毛": "アイラッシュ", "美瞳": "カラコン", "唇妆": "リップ",
    },
}


def translate_category_display(cat_name: str, lang: str | None = None) -> str:
    """仅用于 UI 显示层的分区名四语映射，绝不改变内部目录名/匹配键。"""
    norm_lang = normalize_lang_code(lang or get_active_ui_lang(), "zh")
    raw = str(cat_name or "").strip()
    if not raw or norm_lang == "zh":
        return raw
    if raw == "当前区域" or raw.startswith("单区_"):
        return _ball_tr(norm_lang, "current_area")
    if raw == "当前妆容区域" or raw.startswith("单区妆容_"):
        return _ball_tr(norm_lang, "current_makeup_area")
    if raw.startswith("妆容/"):
        sub = raw.split("/", 1)[1]
        sub_disp = translate_category_display(sub, norm_lang)
        return f"{_ball_tr(norm_lang, 'cat_makeup')}/{sub_disp}"
    lookup_key = raw.replace("饰品_", "饰品/", 1) if raw.startswith("饰品_") else raw
    try:
        loc_val = get_item_locale_manager().category_name(lookup_key, norm_lang)
        if loc_val and loc_val != lookup_key:
            return loc_val
    except Exception:
        pass
    fb_map = _CAT_DISPLAY_FALLBACK.get(norm_lang) or {}
    if lookup_key in fb_map:
        return fb_map[lookup_key]
    if "/" in lookup_key:
        sub = lookup_key.split("/", 1)[1]
        if sub in fb_map:
            return fb_map[sub]
    return raw


def _ball_tr(lang: str, key: str) -> str:
    pack = _BALL_I18N.get(lang) or _BALL_I18N["zh"]
    return pack.get(key) or _BALL_I18N["zh"].get(key, key)


class _ModeConfirmDialog(tk.Toplevel):
    """模式切换确认弹窗：无复选框，直接提供「取消」与「我已知晓，不再提示」按钮。"""

    def __init__(
        self,
        master: tk.Tk,
        title_text: str,
        body_text: str,
        on_confirm: Callable[[bool], None],
        on_cancel: Callable[[], None] | None = None,
        lang: str = "zh",
    ) -> None:
        super().__init__(master)
        pal = _ACTIVE_OVERLAY_THEME
        self.on_confirm = on_confirm
        self.on_cancel = on_cancel
        self.overrideredirect(True)
        self.attributes("-topmost", True)
        self.configure(bg=pal["bg"], highlightbackground=pal["border"], highlightthickness=2)

        hdr = tk.Frame(self, bg=pal["header_bg"])
        hdr.pack(fill="x")
        tk.Label(
            hdr,
            text=title_text,
            font=("Microsoft YaHei UI", 10, "bold"),
            fg=pal["accent"],
            bg=pal["header_bg"],
            anchor="w",
            padx=16,
            pady=9,
        ).pack(side="left", fill="x", expand=True)
        tk.Button(
            hdr,
            text="×",
            font=("Microsoft YaHei UI", 11, "bold"),
            fg=pal["muted"],
            bg=pal["header_bg"],
            activebackground=pal["btn_sec_hover"],
            activeforeground=pal["text"],
            relief="flat",
            cursor="hand2",
            padx=10,
            command=self._do_cancel,
        ).pack(side="right")

        tk.Label(
            self,
            text=body_text,
            font=("Microsoft YaHei UI", 9),
            fg=pal["text"],
            bg=pal["bg"],
            justify="center",
            padx=24,
            pady=14,
        ).pack(fill="x")

        btn_row = tk.Frame(self, bg=pal["bg"])
        btn_row.pack(fill="x", padx=24, pady=(2, 16))
        tk.Button(
            btn_row,
            text=_ball_tr(lang, "cancel"),
            font=("Microsoft YaHei UI", 9),
            bg=pal["btn_sec_bg"],
            fg=pal["btn_sec_fg"],
            activebackground=pal["btn_sec_hover"],
            activeforeground=pal["btn_sec_fg"],
            relief="flat",
            cursor="hand2",
            padx=16,
            pady=7,
            command=self._do_cancel,
        ).pack(side="left", padx=(0, 8))
        tk.Button(
            btn_row,
            text=_ball_tr(lang, "ack"),
            font=("Microsoft YaHei UI", 10, "bold"),
            bg=pal["accent"],
            fg="#FFFFFF",
            activebackground=pal["accent_hover"],
            activeforeground="#FFFFFF",
            relief="flat",
            cursor="hand2",
            padx=18,
            pady=7,
            command=self._do_confirm,
        ).pack(side="right", expand=True, fill="x")

        self.update_idletasks()
        req_w = max(self.winfo_reqwidth(), 390)
        req_h = self.winfo_reqheight()
        sw = master.winfo_screenwidth()
        sh = master.winfo_screenheight()
        self.geometry(f"{req_w}x{req_h}+{(sw - req_w) // 2}+{(sh - req_h) // 2}")

        self.bind("<Return>", lambda _e: self._do_confirm())
        self.bind("<Escape>", lambda _e: self._do_cancel())
        self.lift()
        self.focus_force()

    def _do_confirm(self) -> None:
        self.destroy()
        self.update_idletasks()
        self.on_confirm(True)

    def _do_cancel(self) -> None:
        self.destroy()
        self.update_idletasks()
        if self.on_cancel:
            self.on_cancel()


class IncrementalSortConfirmDialog(_ModeConfirmDialog):
    """切换至「更新录入」时弹出的排序确认弹窗。"""

    def __init__(
        self,
        master: tk.Tk,
        on_confirm: Callable[[bool], None],
        on_cancel: Callable[[], None] | None = None,
        lang: str = "zh",
    ) -> None:
        super().__init__(
            master,
            title_text=_ball_tr(lang, "inc_title"),
            body_text=_ball_tr(lang, "inc_body"),
            on_confirm=on_confirm,
            on_cancel=on_cancel,
            lang=lang,
        )


class SingleRegionConfirmDialog(_ModeConfirmDialog):
    """切换至「单独区域」时弹出的确认弹窗（跟随程序）。"""

    def __init__(
        self,
        master: tk.Tk,
        on_confirm: Callable[[bool], None],
        on_cancel: Callable[[], None] | None = None,
        lang: str = "zh",
    ) -> None:
        super().__init__(
            master,
            title_text=_ball_tr(lang, "single_title"),
            body_text=_ball_tr(lang, "single_body"),
            on_confirm=on_confirm,
            on_cancel=on_cancel,
            lang=lang,
        )


class CaptureConfirmDialog(tk.Toplevel):
    """框选完成后弹出的高 DPI 自适应确认窗（自动同步主界面主题，确保按钮永不被裁切）。"""

    def __init__(
        self,
        master: tk.Tk,
        on_confirm: Callable[[], None],
        on_cancel: Callable[[], None],
        lang: str = "zh",
    ) -> None:
        super().__init__(master)
        pal = _ACTIVE_OVERLAY_THEME
        self.on_confirm = on_confirm
        self.on_cancel = on_cancel
        self.overrideredirect(True)
        self.attributes("-topmost", True)
        self.configure(bg=pal["bg"], highlightbackground=pal["border"], highlightthickness=2)

        hdr = tk.Frame(self, bg=pal["header_bg"])
        hdr.pack(fill="x")
        tk.Label(
            hdr,
            text=_ball_tr(lang, "confirm_title"),
            font=("Microsoft YaHei UI", 10, "bold"),
            fg=pal["accent"],
            bg=pal["header_bg"],
            anchor="w",
            padx=16,
            pady=9,
        ).pack(side="left", fill="x", expand=True)
        tk.Button(
            hdr,
            text="×",
            font=("Microsoft YaHei UI", 11, "bold"),
            fg=pal["muted"],
            bg=pal["header_bg"],
            activebackground=pal["btn_sec_hover"],
            activeforeground=pal["text"],
            relief="flat",
            cursor="hand2",
            padx=10,
            command=self._do_cancel,
        ).pack(side="right")

        tk.Label(
            self,
            text=_ball_tr(lang, "confirm_body"),
            font=("Microsoft YaHei UI", 10),
            fg=pal["text"],
            bg=pal["bg"],
            justify="center",
            padx=26,
            pady=18,
        ).pack(fill="x")

        btn_row = tk.Frame(self, bg=pal["bg"])
        btn_row.pack(fill="x", padx=24, pady=(0, 18))

        tk.Button(
            btn_row,
            text=_ball_tr(lang, "confirm_ok"),
            font=("Microsoft YaHei UI", 10, "bold"),
            bg=pal["accent"],
            fg="#FFFFFF",
            activebackground=pal["accent_hover"],
            activeforeground="#FFFFFF",
            relief="flat",
            cursor="hand2",
            padx=24,
            pady=7,
            command=self._do_confirm,
        ).pack(side="left", expand=True, fill="x", padx=(0, 8))

        tk.Button(
            btn_row,
            text=_ball_tr(lang, "confirm_cancel"),
            font=("Microsoft YaHei UI", 10),
            bg=pal["btn_sec_bg"],
            fg=pal["btn_sec_fg"],
            activebackground=pal["btn_sec_hover"],
            activeforeground=pal["btn_sec_fg"],
            relief="flat",
            cursor="hand2",
            padx=24,
            pady=7,
            command=self._do_cancel,
        ).pack(side="right", expand=True, fill="x", padx=(8, 0))

        # 按当前 DPI 实际渲染尺寸自适应居中，彻底避免高分屏按钮被挤出窗口
        self.update_idletasks()
        req_w = max(self.winfo_reqwidth(), 360)
        req_h = self.winfo_reqheight()
        sw = master.winfo_screenwidth()
        sh = master.winfo_screenheight()
        self.geometry(f"{req_w}x{req_h}+{(sw - req_w) // 2}+{(sh - req_h) // 2}")

        self.bind("<Return>", lambda _e: self._do_confirm())
        self.bind("<Escape>", lambda _e: self._do_cancel())
        self.lift()
        self.focus_force()

    def _do_confirm(self) -> None:
        self.destroy()
        self.update_idletasks()
        self.on_confirm()

    def _do_cancel(self) -> None:
        self.destroy()
        self.update_idletasks()
        self.on_cancel()


class RegionSelectorOverlay:
    """全屏半透明鼠标拖拽框选层：提示条按实际文本 bbox 自适应居中，不裁字、不错位。"""

    def __init__(
        self,
        master: tk.Tk,
        on_selected: Callable[[list[int]], None],
        on_cancel: Callable[[], None] | None = None,
        lang: str = "zh",
    ) -> None:
        self.on_selected = on_selected
        self.on_cancel = on_cancel
        self._x0 = 0
        self._y0 = 0
        self._rect_id = None
        self._size_id = None

        sw = master.winfo_screenwidth()
        sh = master.winfo_screenheight()

        self.win = tk.Toplevel(master)
        self.win.overrideredirect(True)
        self.win.attributes("-topmost", True)
        self.win.attributes("-alpha", 0.30)
        self.win.geometry(f"{sw}x{sh}+0+0")
        self.win.configure(bg="#1F111A")
        self.win.lift()
        self.win.focus_force()

        self.canvas = tk.Canvas(
            self.win, width=sw, height=sh, bg="#1F111A", highlightthickness=0, cursor="crosshair"
        )
        self.canvas.pack(fill="both", expand=True)

        pal = _ACTIVE_OVERLAY_THEME
        # 先画文字，再按文字实际 bbox 动态绘制背后的背景框，全面同步当前主题配色
        tip_id = self.canvas.create_text(
            sw // 2,
            48,
            text=_ball_tr(lang, "region_tip"),
            fill=pal["accent"],
            font=("Microsoft YaHei UI", 11, "bold"),
            anchor="center",
        )
        bx0, by0, bx1, by1 = self.canvas.bbox(tip_id)
        bg_id = self.canvas.create_rectangle(
            bx0 - 24, by0 - 12, bx1 + 24, by1 + 12,
            fill=pal["bg"], outline=pal["border"], width=2
        )
        self.canvas.tag_lower(bg_id, tip_id)

        self.canvas.bind("<ButtonPress-1>", self._on_down)
        self.canvas.bind("<B1-Motion>", self._on_move)
        self.canvas.bind("<ButtonRelease-1>", self._on_up)
        self.canvas.bind("<Button-3>", self._cancel)
        self.win.bind("<Escape>", self._cancel)

    def _on_down(self, e) -> None:
        self._x0, self._y0 = e.x_root, e.y_root
        if self._rect_id:
            self.canvas.delete(self._rect_id)
        if self._size_id:
            self.canvas.delete(self._size_id)
        pal = _ACTIVE_OVERLAY_THEME
        self._rect_id = self.canvas.create_rectangle(
            e.x, e.y, e.x, e.y, outline=pal["accent"], width=3, fill=pal["border"], stipple="gray25"
        )
        self._size_id = self.canvas.create_text(
            e.x + 8, e.y - 12, text="", fill="#FFFFFF", anchor="sw", font=("Consolas", 10, "bold")
        )

    def _on_move(self, e) -> None:
        if not self._rect_id:
            return
        self.canvas.coords(self._rect_id, self._x0, self._y0, e.x_root, e.y_root)
        w = abs(e.x_root - self._x0)
        h = abs(e.y_root - self._y0)
        self.canvas.coords(self._size_id, min(self._x0, e.x_root) + 6, min(self._y0, e.y_root) - 6)
        self.canvas.itemconfig(self._size_id, text=f"{w} x {h}")

    def _on_up(self, e) -> None:
        x1, y1 = min(self._x0, e.x_root), min(self._y0, e.y_root)
        x2, y2 = max(self._x0, e.x_root), max(self._y0, e.y_root)
        self.win.destroy()
        self.win.update_idletasks()
        if x2 - x1 < 40 or y2 - y1 < 40:
            if self.on_cancel:
                self.on_cancel()
            return
        self.on_selected([int(x1), int(y1), int(x2), int(y2)])

    def _cancel(self, _e=None) -> None:
        self.win.destroy()
        if self.on_cancel:
            self.on_cancel()


class FloatingBallWindow:
    """极简粉色暖暖风置顶悬浮球：102px 直径（原 150%）、支持自由拖动、球内文字居中规整排版。"""

    BALL_SIZE = 102

    def __init__(
        self,
        master: tk.Tk,
        on_start_record: Callable[[], None],
        on_show_main: Callable[[], None],
        on_start_makeup_record: Callable[[], None] | None = None,
        initial_record_mode: str = "full",
        get_skip_inc_tip: Callable[[], bool] | None = None,
        on_record_mode_change: Callable[[str, bool | None], None] | None = None,
        initial_record_scope: str = "all",
        get_skip_single_tip: Callable[[], bool] | None = None,
        on_record_scope_change: Callable[[str, bool | None], None] | None = None,
        language: str = "zh",
    ) -> None:
        self.master = master
        self.language = language if language in _BALL_I18N else "zh"
        self.on_start_record = on_start_record
        self.on_start_makeup_record = on_start_makeup_record or on_start_record
        self.on_show_main = on_show_main
        self.get_skip_inc_tip = get_skip_inc_tip or (lambda: False)
        self.on_record_mode_change = on_record_mode_change
        self.record_mode = "incremental" if initial_record_mode == "incremental" else "full"
        self.get_skip_single_tip = get_skip_single_tip or (lambda: False)
        self.on_record_scope_change = on_record_scope_change
        self.record_scope = "single" if initial_record_scope == "single" else "all"
        self.panel_open = False
        self.visible = True

        s = self.BALL_SIZE
        cx = s // 2

        self.win = tk.Toplevel(master)
        self.win.overrideredirect(True)
        self.win.attributes("-topmost", True)
        self.win.geometry(f"{s}x{s}+48+180")
        self.win.configure(bg="#010203")
        try:
            self.win.wm_attributes("-transparentcolor", "#010203")
        except Exception:
            pass

        self.canvas = tk.Canvas(
            self.win,
            width=s,
            height=s,
            bg="#010203",
            highlightthickness=0,
            cursor="hand2",
        )
        self.canvas.pack()

        # 外圈柔和粉光环 + 内圈主球体（居中对称）
        self.ring = self.canvas.create_oval(3, 3, s - 3, s - 3, fill="#FBCFE8", outline="")
        self.ball = self.canvas.create_oval(
            9, 9, s - 9, s - 9, fill="#F472B6", outline="#FFFFFF", width=2.5
        )
        # 球内双行居中排版（主标题 + 副标识，留足圆形内边距不裁切）
        self.label_top = self.canvas.create_text(
            cx,
            cx - 10,
            text="NIKKI",
            fill="#FFFFFF",
            font=("Segoe UI", 13, "bold"),
            anchor="center",
            justify="center",
        )
        self.label_sub = self.canvas.create_text(
            cx,
            cx + 12,
            text="++",
            fill="#FFE4EE",
            font=("Segoe UI", 12, "bold"),
            anchor="center",
            justify="center",
        )

        self._press_rx = 0
        self._press_ry = 0
        self._win_x0 = 0
        self._win_y0 = 0
        self._moved = False
        self.canvas.bind("<ButtonPress-1>", self._on_press)
        self.canvas.bind("<B1-Motion>", self._on_drag)
        self.canvas.bind("<ButtonRelease-1>", self._on_release)

        # 极简快捷菜单：与主风格实时同步，随悬浮星整体缩放联动
        pal = _ACTIVE_OVERLAY_THEME
        self._scale = 1.0
        self._last_prog_pct = 0.0
        self.panel = tk.Toplevel(master)
        self.panel.overrideredirect(True)
        self.panel.attributes("-topmost", True)
        self.panel.configure(bg=pal["bg"], highlightbackground=pal["border"], highlightthickness=1)
        self.panel.withdraw()

        self.status_var = tk.StringVar(value=_ball_tr(self.language, "ready"))
        self._panel_hdr = tk.Label(
            self.panel,
            text="✦  NIKKI++",
            fg=pal["accent"],
            bg=pal["header_bg"],
            font=("Microsoft YaHei UI", 10, "bold"),
            padx=12,
            pady=7,
            anchor="w",
        )
        self._panel_hdr.pack(fill="x")

        self._panel_status = tk.Label(
            self.panel,
            textvariable=self.status_var,
            fg=pal["muted"],
            bg=pal["bg"],
            font=("Microsoft YaHei UI", 9),
            wraplength=184,
            justify="left",
        )
        self._panel_status.pack(padx=12, pady=(7, 5), anchor="w")

        # 两行极简按钮：第一行「服装录入」「妆容录入」并排，第二行「打开主页面」通栏
        self._panel_row1 = tk.Frame(self.panel, bg=pal["bg"])
        self._panel_row1.pack(fill="x", padx=12, pady=(2, 5))

        self._panel_btn_start = tk.Button(
            self._panel_row1,
            text=_ball_tr(self.language, "c_inc" if self.record_mode == "incremental" else "c_full"),
            font=("Microsoft YaHei UI", 10, "bold"),
            bg=pal["accent"],
            fg="#FFFFFF",
            activebackground=pal["accent_hover"],
            activeforeground="#FFFFFF",
            relief="flat",
            cursor="hand2",
            width=11,
            pady=6,
            command=self.on_start_record,
        )
        self._panel_btn_start.pack(side="left", expand=True, fill="x", padx=(0, 4))

        self._panel_btn_makeup = tk.Button(
            self._panel_row1,
            text=_ball_tr(self.language, "m_inc" if self.record_mode == "incremental" else "m_full"),
            font=("Microsoft YaHei UI", 10, "bold"),
            bg=pal["accent"],
            fg="#FFFFFF",
            activebackground=pal["accent_hover"],
            activeforeground="#FFFFFF",
            relief="flat",
            cursor="hand2",
            width=11,
            pady=6,
            command=self.on_start_makeup_record,
        )
        self._panel_btn_makeup.pack(side="right", expand=True, fill="x", padx=(4, 0))

        self._panel_btn_main = tk.Button(
            self.panel,
            text=_ball_tr(self.language, "open_main"),
            font=("Microsoft YaHei UI", 10, "bold"),
            bg=pal["btn_sec_bg"],
            fg=pal["btn_sec_fg"],
            activebackground=pal["btn_sec_hover"],
            activeforeground=pal["btn_sec_fg"],
            relief="flat",
            cursor="hand2",
            width=18,
            pady=6,
            command=self.on_show_main,
        )
        self._panel_btn_main.pack(fill="x", padx=12, pady=(2, 8))

        # 悬浮球菜单底部圆球滑块板块：全新录入<->更新录入 + 全区域<->单独区域
        self._panel_mode_sep = tk.Frame(self.panel, height=1, bg=pal["border"])
        self._panel_mode_sep.pack(fill="x", padx=12, pady=(0, 7))

        self._panel_mode_lbl = tk.Label(
            self.panel,
            text=_ball_tr(self.language, "mode_scope"),
            fg=pal["muted"],
            bg=pal["bg"],
            font=("Microsoft YaHei UI", 8),
            anchor="w",
        )
        self._panel_mode_lbl.pack(fill="x", padx=12, pady=(0, 4))

        self._mode_w = 196
        self._mode_h = 26
        self._mode_canvas = tk.Canvas(
            self.panel,
            width=self._mode_w,
            height=self._mode_h,
            bg=pal["bg"],
            highlightthickness=0,
            cursor="hand2",
        )
        self._mode_canvas.pack(padx=12, pady=(0, 4))
        self._mode_canvas.bind("<Button-1>", self._on_mode_slider_click)

        self._scope_canvas = tk.Canvas(
            self.panel,
            width=self._mode_w,
            height=self._mode_h,
            bg=pal["bg"],
            highlightthickness=0,
            cursor="hand2",
        )
        self._scope_canvas.pack(padx=12, pady=(0, 10))
        self._scope_canvas.bind("<Button-1>", self._on_scope_slider_click)
        self._draw_mode_slider()
        self._draw_scope_slider()
        self._sync_mode_button_labels()

        # 跟随悬浮星的边录边匹配进度条窗（基础尺寸放大至原 120%，实时同步主界面明暗主题并绑定悬浮星缩放）
        self.prog_visible = False
        self._prog_gen = 0
        self._prog_active = False
        self.prog_win = tk.Toplevel(master)
        self.prog_win.overrideredirect(True)
        self.prog_win.attributes("-topmost", True)
        self.prog_win.configure(bg=pal["bg"], highlightbackground=pal["border"], highlightthickness=2, cursor="hand2")
        self.prog_win.withdraw()

        self._prog_title_var = tk.StringVar(value=_ball_tr(self.language, "prep"))
        self._prog_pct_var = tk.StringVar(value="0%")
        self._prog_sub_var = tk.StringVar(value=_ball_tr(self.language, "prog_ready"))

        self._prog_top = tk.Frame(self.prog_win, bg=pal["bg"], cursor="hand2")
        self._prog_top.pack(fill="x", padx=13, pady=(10, 6))
        self._prog_title_lbl = tk.Label(
            self._prog_top,
            textvariable=self._prog_title_var,
            font=("Microsoft YaHei UI", 10, "bold"),
            fg=pal["text"],
            bg=pal["bg"],
            anchor="w",
            width=26,
            cursor="hand2",
        )
        self._prog_title_lbl.pack(side="left", fill="x", expand=True)
        self._prog_pct_lbl = tk.Label(
            self._prog_top,
            textvariable=self._prog_pct_var,
            font=("Consolas", 10, "bold"),
            fg=pal["accent"],
            bg=pal["bg"],
            anchor="e",
            width=5,
            cursor="hand2",
        )
        self._prog_pct_lbl.pack(side="right")

        self._bar_w = 276
        self._bar_h = 10
        self._bar_canvas = tk.Canvas(
            self.prog_win,
            width=self._bar_w,
            height=self._bar_h,
            bg=pal["bar_bg"],
            highlightthickness=0,
            cursor="hand2",
        )
        self._bar_canvas.pack(padx=13, pady=(0, 6))
        self._bar_fill = self._bar_canvas.create_rectangle(
            0, 0, 0, self._bar_h, fill=pal["bar_fill"], outline=""
        )

        self._prog_sub_lbl = tk.Label(
            self.prog_win,
            textvariable=self._prog_sub_var,
            font=("Microsoft YaHei UI", 9),
            fg=pal["muted"],
            bg=pal["bg"],
            anchor="w",
            cursor="hand2",
        )
        self._prog_sub_lbl.pack(fill="x", padx=13, pady=(0, 10))

        # 点击进度窗任意区域立即隐藏兜底
        for _w in (
            self.prog_win,
            self._prog_top,
            self._prog_title_lbl,
            self._prog_pct_lbl,
            self._bar_canvas,
            self._prog_sub_lbl,
        ):
            _w.bind("<Button-1>", lambda _e: self.hide_mini_progress())

        self.win.after(150, self._init_win32)
        self.win.after(1000, self._keep_topmost)

    def apply_visual_settings(self, theme_name: str, scale: float = 1.0) -> None:
        """同步主界面主题配色，并按悬浮星缩放比例联动缩放快捷菜单与 120% 进度条。"""
        pal = set_overlay_theme(theme_name)
        sc = max(0.70, min(1.60, float(scale)))
        self._scale = sc

        f_hdr = max(8, int(round(10 * sc)))
        f_body = max(7, int(round(9 * sc)))
        f_title = max(8, int(round(10 * sc)))
        f_sub = max(7, int(round(9 * sc)))
        pad_x = max(8, int(round(13 * sc)))
        pad_y = max(6, int(round(10 * sc)))

        self.panel.configure(bg=pal["bg"], highlightbackground=pal["border"])
        self._panel_hdr.configure(
            fg=pal["accent"], bg=pal["header_bg"], font=("Microsoft YaHei UI", f_hdr, "bold")
        )
        self._panel_status.configure(
            fg=pal["muted"], bg=pal["bg"], font=("Microsoft YaHei UI", f_body),
            wraplength=max(140, int(round(184 * sc))),
        )
        self._panel_row1.configure(bg=pal["bg"])
        self._panel_btn_start.configure(
            bg=pal["accent"], activebackground=pal["accent_hover"],
            font=("Microsoft YaHei UI", f_hdr, "bold"),
            width=max(10, int(round(11 * sc))),
            pady=max(4, int(round(6 * sc))),
        )
        self._panel_btn_makeup.configure(
            bg=pal["accent"], activebackground=pal["accent_hover"],
            font=("Microsoft YaHei UI", f_hdr, "bold"),
            width=max(10, int(round(11 * sc))),
            pady=max(4, int(round(6 * sc))),
        )
        self._panel_btn_main.configure(
            bg=pal["btn_sec_bg"], fg=pal["btn_sec_fg"],
            activebackground=pal["btn_sec_hover"], activeforeground=pal["btn_sec_fg"],
            font=("Microsoft YaHei UI", f_hdr, "bold"),
            width=max(18, int(round(22 * sc))),
            pady=max(4, int(round(6 * sc))),
        )
        self._panel_mode_sep.configure(bg=pal["border"])
        self._panel_mode_lbl.configure(
            fg=pal["muted"], bg=pal["bg"], font=("Microsoft YaHei UI", max(7, int(round(8 * sc))))
        )
        self._mode_w = max(180, int(round(216 * sc)))
        self._mode_h = max(22, int(round(26 * sc)))
        self._mode_canvas.configure(width=self._mode_w, height=self._mode_h, bg=pal["bg"])
        self._scope_canvas.configure(width=self._mode_w, height=self._mode_h, bg=pal["bg"])
        self._draw_mode_slider()
        self._draw_scope_slider()

        # 进度条（基础尺寸即为旧版 120%，随悬浮星 scale 同步缩放）
        self.prog_win.configure(bg=pal["bg"], highlightbackground=pal["border"])
        self._prog_top.configure(bg=pal["bg"])
        self._prog_top.pack_configure(padx=pad_x, pady=(pad_y, max(4, int(round(6 * sc)))))
        self._prog_title_lbl.configure(
            fg=pal["text"], bg=pal["bg"], font=("Microsoft YaHei UI", f_title, "bold"),
            width=max(20, int(round(26 * sc))),
        )
        self._prog_pct_lbl.configure(
            fg=pal["accent"], bg=pal["bg"], font=("Consolas", f_title, "bold"),
        )
        self._bar_w = max(190, int(round(276 * sc)))
        self._bar_h = max(7, int(round(10 * sc)))
        self._bar_canvas.configure(width=self._bar_w, height=self._bar_h, bg=pal["bar_bg"])
        self._bar_canvas.pack_configure(padx=pad_x, pady=(0, max(4, int(round(6 * sc)))))
        self._bar_canvas.itemconfigure(self._bar_fill, fill=pal["bar_fill"])
        fill_w = int(round(self._bar_w * (self._last_prog_pct / 100.0)))
        self._bar_canvas.coords(self._bar_fill, 0, 0, fill_w, self._bar_h)
        self._prog_sub_lbl.configure(
            fg=pal["muted"], bg=pal["bg"], font=("Microsoft YaHei UI", f_sub),
        )
        self._prog_sub_lbl.pack_configure(padx=pad_x, pady=(0, pad_y))

        if self.panel_open:
            self._position_panel(self.win.winfo_x(), self.win.winfo_y())
        if self.prog_visible:
            self._position_prog(self.win.winfo_x(), self.win.winfo_y())

    def _init_win32(self) -> None:
        apply_noactivate_topmost(self.win, colorkey_rgb=(1, 2, 3))
        apply_noactivate_topmost(self.panel)
        apply_noactivate_topmost(self.prog_win)

    def _keep_topmost(self) -> None:
        if self.visible:
            try:
                user32 = ctypes.windll.user32
                for w in (self.win, self.panel if self.panel_open else None, self.prog_win if self.prog_visible else None):
                    if w is None:
                        continue
                    hwnd = w.winfo_id()
                    if hwnd:
                        user32.SetWindowPos(hwnd, HWND_TOPMOST, 0, 0, 0, 0, SWP_NOMOVE | SWP_NOSIZE | SWP_NOACTIVATE)
            except Exception:
                pass
        self.win.after(3000, self._keep_topmost)

    def _position_attached(self, win: tk.Toplevel, bx: int, by: int, center_y: bool = False) -> None:
        """通用防出屏定位：默认贴在悬浮球右侧；靠近屏幕右边缘时自动翻转到左侧，并纵向限位在屏内。"""
        win.update_idletasks()
        pw = win.winfo_reqwidth() or 220
        ph = win.winfo_reqheight() or 80
        sw = self.win.winfo_screenwidth()
        sh = self.win.winfo_screenheight()
        px = bx + self.BALL_SIZE + 8
        if px + pw > sw - 10:
            px = max(8, bx - pw - 8)
        py = (by + (self.BALL_SIZE - ph) // 2) if center_y else by
        py = max(8, min(sh - ph - 8, py))
        win.geometry(f"+{px}+{py}")

    def _position_panel(self, bx: int, by: int) -> None:
        self._position_attached(self.panel, bx, by, center_y=False)

    def _position_prog(self, bx: int, by: int) -> None:
        self._position_attached(self.prog_win, bx, by, center_y=True)

    def _on_press(self, e) -> None:
        self._press_rx = e.x_root
        self._press_ry = e.y_root
        self._win_x0 = self.win.winfo_x()
        self._win_y0 = self.win.winfo_y()
        self._moved = False

    def _on_drag(self, e) -> None:
        dx = e.x_root - self._press_rx
        dy = e.y_root - self._press_ry
        if math.hypot(dx, dy) >= 5.0:
            self._moved = True
        if not self._moved:
            return
        sw = self.win.winfo_screenwidth()
        sh = self.win.winfo_screenheight()
        nx = max(0, min(sw - self.BALL_SIZE, self._win_x0 + dx))
        ny = max(0, min(sh - self.BALL_SIZE, self._win_y0 + dy))
        self.win.geometry(f"+{nx}+{ny}")
        if self.panel_open:
            self._position_panel(nx, ny)
        if self.prog_visible:
            self._position_prog(nx, ny)

    def _on_release(self, _e) -> None:
        if not self._moved:
            self.toggle_panel()

    def _draw_pill_switch(
        self, canvas: tk.Canvas, left_txt: str, right_txt: str, is_right: bool
    ) -> None:
        """绘制与设置页一致的「左标签 [●──] 右标签」圆球拨动开关。"""
        pal = _ACTIVE_OVERLAY_THEME
        w = self._mode_w
        h = self._mode_h
        sc = getattr(self, "_scale", 1.0)
        canvas.delete("all")

        f_sz = max(7, int(round(8.5 * sc)))
        cy = h // 2
        cx = w // 2
        track_w = max(30, int(round(36 * sc)))
        track_h = max(14, int(round(16 * sc)))
        r = track_h // 2
        tx0 = cx - track_w // 2
        tx1 = cx + track_w // 2
        ty0 = cy - r
        ty1 = cy + r

        track_fill = pal["accent"] if is_right else pal["btn_sec_bg"]
        track_outline = pal["accent"] if is_right else pal["border"]
        # 圆角胶囊轨道
        canvas.create_oval(tx0, ty0, tx0 + track_h, ty1, fill=track_fill, outline=track_outline, width=1)
        canvas.create_oval(tx1 - track_h, ty0, tx1, ty1, fill=track_fill, outline=track_outline, width=1)
        canvas.create_rectangle(tx0 + r, ty0, tx1 - r, ty1, fill=track_fill, outline="")
        canvas.create_line(tx0 + r, ty0, tx1 - r, ty0, fill=track_outline)
        canvas.create_line(tx0 + r, ty1, tx1 - r, ty1, fill=track_outline)

        # 白色圆球滑钮
        pad = 2
        kr = max(4, r - pad)
        kx = (tx1 - r) if is_right else (tx0 + r)
        canvas.create_oval(kx - kr, cy - kr, kx + kr, cy + kr, fill="#FFFFFF", outline="")

        left_x = max(4, tx0 - 7)
        right_x = min(w - 4, tx1 + 7)
        canvas.create_text(
            left_x, cy, text=left_txt, anchor="e",
            fill=pal["muted"] if is_right else pal["accent"],
            font=("Microsoft YaHei UI", f_sz, "normal" if is_right else "bold"),
        )
        canvas.create_text(
            right_x, cy, text=right_txt, anchor="w",
            fill=pal["accent"] if is_right else pal["muted"],
            font=("Microsoft YaHei UI", f_sz, "bold" if is_right else "normal"),
        )

    def _draw_mode_slider(self) -> None:
        self._draw_pill_switch(self._mode_canvas, _ball_tr(self.language, "full"), _ball_tr(self.language, "inc"), self.record_mode == "incremental")

    def _draw_scope_slider(self) -> None:
        self._draw_pill_switch(self._scope_canvas, _ball_tr(self.language, "all"), _ball_tr(self.language, "single"), self.record_scope == "single")

    def _sync_mode_button_labels(self) -> None:
        is_inc = self.record_mode == "incremental"
        is_single = self.record_scope == "single"
        if is_single:
            self._panel_btn_start.configure(text=_ball_tr(self.language, "c_s_inc" if is_inc else "c_s_full"))
            self._panel_btn_makeup.configure(text=_ball_tr(self.language, "m_s_inc" if is_inc else "m_s_full"))
        else:
            self._panel_btn_start.configure(text=_ball_tr(self.language, "c_inc" if is_inc else "c_full"))
            self._panel_btn_makeup.configure(text=_ball_tr(self.language, "m_inc" if is_inc else "m_full"))

    def set_language(self, lang: str) -> None:
        self.language = lang if lang in _BALL_I18N else "zh"
        self.status_var.set(_ball_tr(self.language, "ready"))
        self._panel_btn_main.configure(text=_ball_tr(self.language, "open_main"))
        self._panel_mode_lbl.configure(text=_ball_tr(self.language, "mode_scope"))
        if not self.prog_visible:
            self._prog_title_var.set(_ball_tr(self.language, "prep"))
            self._prog_sub_var.set(_ball_tr(self.language, "prog_ready"))
        self._sync_mode_button_labels()
        self._draw_mode_slider()
        self._draw_scope_slider()

    def set_record_mode(self, mode: str) -> None:
        self.record_mode = "incremental" if mode == "incremental" else "full"
        self._sync_mode_button_labels()
        self._draw_mode_slider()

    def set_record_scope(self, scope: str) -> None:
        self.record_scope = "single" if scope == "single" else "all"
        self._sync_mode_button_labels()
        self._draw_scope_slider()

    def _on_mode_slider_click(self, e) -> None:
        target = "incremental" if e.x >= (self._mode_w // 2) else "full"
        if target == self.record_mode:
            target = "incremental" if self.record_mode == "full" else "full"
        if target == "incremental":
            if not self.get_skip_inc_tip():
                self.close_panel()

                def _confirmed(dont_show: bool) -> None:
                    self.set_record_mode("incremental")
                    if self.on_record_mode_change:
                        self.on_record_mode_change("incremental", True if dont_show else None)
                    self.set_status(_ball_tr(self.language, "inc_status"))

                def _cancelled() -> None:
                    self.set_record_mode("full")
                    if self.on_record_mode_change:
                        self.on_record_mode_change("full", None)

                IncrementalSortConfirmDialog(self.master, on_confirm=_confirmed, on_cancel=_cancelled, lang=self.language)
                return
            self.set_record_mode("incremental")
            if self.on_record_mode_change:
                self.on_record_mode_change("incremental", None)
            self.set_status(_ball_tr(self.language, "inc_status"))
        else:
            self.set_record_mode("full")
            if self.on_record_mode_change:
                self.on_record_mode_change("full", None)
            self.set_status(_ball_tr(self.language, "full_status"))

    def _on_scope_slider_click(self, e) -> None:
        target = "single" if e.x >= (self._mode_w // 2) else "all"
        if target == self.record_scope:
            target = "single" if self.record_scope == "all" else "all"
        if target == "single":
            if not self.get_skip_single_tip():
                self.close_panel()

                def _confirmed(dont_show: bool) -> None:
                    self.set_record_scope("single")
                    if self.on_record_scope_change:
                        self.on_record_scope_change("single", True if dont_show else None)
                    self.set_status(_ball_tr(self.language, "single_status"))

                def _cancelled() -> None:
                    self.set_record_scope("all")
                    if self.on_record_scope_change:
                        self.on_record_scope_change("all", None)

                SingleRegionConfirmDialog(self.master, on_confirm=_confirmed, on_cancel=_cancelled, lang=self.language)
                return
            self.set_record_scope("single")
            if self.on_record_scope_change:
                self.on_record_scope_change("single", None)
            self.set_status(_ball_tr(self.language, "single_status"))
        else:
            self.set_record_scope("all")
            if self.on_record_scope_change:
                self.on_record_scope_change("all", None)
            self.set_status(_ball_tr(self.language, "all_status"))

    def toggle_panel(self) -> None:
        if self.panel_open:
            self.close_panel()
        else:
            x, y = self.win.winfo_x(), self.win.winfo_y()
            self._position_panel(x, y)
            self.panel.deiconify()
            apply_noactivate_topmost(self.panel)
            self.panel_open = True

    def close_panel(self) -> None:
        self.panel.withdraw()
        self.panel_open = False

    def begin_mini_progress(self, gen: int | None = None) -> int:
        if gen is not None:
            self._prog_gen = int(gen)
        else:
            self._prog_gen += 1
        self._prog_active = True
        return self._prog_gen

    def update_mini_progress(self, pct: float, title_text: str, sub_text: str = "", gen: int | None = None) -> None:
        if gen is not None and (not self._prog_active or int(gen) != self._prog_gen):
            return
        pct_c = max(0.0, min(100.0, float(pct)))
        self._last_prog_pct = pct_c
        self._prog_title_var.set(title_text)
        self._prog_pct_var.set(f"{int(round(pct_c))}%")
        if sub_text:
            self._prog_sub_var.set(sub_text)
        fill_w = int(round(self._bar_w * (pct_c / 100.0)))
        self._bar_canvas.coords(self._bar_fill, 0, 0, fill_w, self._bar_h)
        if not self.prog_visible and self.visible:
            self.prog_visible = True
            self.close_panel()
            self._position_prog(self.win.winfo_x(), self.win.winfo_y())
            self.prog_win.deiconify()
            apply_noactivate_topmost(self.prog_win)
        elif self.prog_visible:
            self._position_prog(self.win.winfo_x(), self.win.winfo_y())

    def hide_mini_progress(self, gen: int | None = None) -> None:
        if gen is not None and int(gen) != self._prog_gen:
            return
        self._prog_active = False
        self.prog_visible = False
        self.prog_win.withdraw()

    def schedule_hide_mini_progress(self, delay_ms: int = 5000, gen: int | None = None) -> None:
        try:
            self.win.after(int(delay_ms), lambda _g=gen: self.hide_mini_progress(gen=_g))
        except Exception:
            pass

    def set_recording_state(self, recording: bool) -> None:
        cx = self.BALL_SIZE // 2
        if recording:
            self.canvas.itemconfig(self.ball, fill="#FB7185")
            top_sz = 10 if self.language == "en" else 12
            self.canvas.itemconfig(
                self.label_top,
                text=_ball_tr(self.language, "recording"),
                font=("Microsoft YaHei UI", top_sz, "bold"),
            )
            self.canvas.coords(self.label_top, cx, cx - 9)
            self.canvas.itemconfig(
                self.label_sub,
                text=_ball_tr(self.language, "move_to_stop"),
                font=("Microsoft YaHei UI", 8, "bold"),
            )
            self.canvas.coords(self.label_sub, cx, cx + 13)
        else:
            self.canvas.itemconfig(self.ball, fill="#F472B6")
            self.canvas.itemconfig(
                self.label_top,
                text="NIKKI",
                font=("Segoe UI", 13, "bold"),
            )
            self.canvas.coords(self.label_top, cx, cx - 10)
            self.canvas.itemconfig(
                self.label_sub,
                text="++",
                font=("Segoe UI", 12, "bold"),
            )
            self.canvas.coords(self.label_sub, cx, cx + 12)

    def set_status(self, msg: str) -> None:
        self.status_var.set(msg)

    def show(self) -> None:
        self.visible = True
        self.win.deiconify()
        apply_noactivate_topmost(self.win, colorkey_rgb=(1, 2, 3))

    def hide(self) -> None:
        self.visible = False
        self.close_panel()
        self.hide_mini_progress()
        self.win.withdraw()


class CaptureController:
    """
    图标模板精准导航 + 边录边匹配高速自动录入控制器：
    - 内置 24 枚侧边栏标准白底图标模板（8 大类 + 16 饰品子区），按固定 1→23 顺序精准识别并点选每个分区，
      彻底杜绝跳过「胸饰/挂饰/背饰/戒指」、重复录入或漫无目的来回乱滑；
    - 每个分区录入完成落盘瞬间立即触发 category_done_cb，交给后台 StreamingMatcher 并发匹配；
    - 移动鼠标接管屏幕随时中断，已录完的分区照常收尾匹配。
    """

    def __init__(
        self,
        progress_cb: Callable[[float, str], None],
        status_cb: Callable[[str], None],
        state_cb: Callable[[bool], None],
        notify_cb: Callable[[str, str], None] | None = None,
        finish_cb: Callable[[bool, int, int, str], None] | None = None,
        session_start_cb: Callable[..., None] | None = None,
        category_done_cb: Callable[[Path, str, int, int], None] | None = None,
        get_lang: Callable[[], str] | None = None,
    ) -> None:
        self.progress_cb = progress_cb
        self.status_cb = status_cb
        self.state_cb = state_cb
        self.notify_cb = notify_cb
        self.finish_cb = finish_cb
        self.session_start_cb = session_start_cb
        self.category_done_cb = category_done_cb
        self.get_lang = get_lang
        self.stop_event = threading.Event()
        self.user_interrupted = False
        self.thread: threading.Thread | None = None
        self._cursor_lock = threading.Lock()
        self._expected_pos: tuple[int, int] | None = None
        self._monitor_active = False
        self.icon_finder = SidebarIconFinder()
        self._session_scroll_steps: int | None = None

    def _lang(self) -> str:
        if self.get_lang is not None:
            try:
                return normalize_lang_code(self.get_lang(), "zh")
            except Exception:
                pass
        return get_active_ui_lang()

    def _tr(self, key: str, **kw) -> str:
        txt = _ball_tr(self._lang(), key)
        if kw:
            try:
                return txt.format(**kw)
            except Exception:
                return txt
        return txt

    def _cat_disp(self, cat_name: str) -> str:
        return translate_category_display(cat_name, self._lang())

    @staticmethod
    def _measure_vertical_scroll_px(prev_grid: Image.Image, cur_grid: Image.Image) -> float | None:
        """
        通过灰度互相关实测本次向下滚动在右侧卡片区产生的真实屏幕像素位移 dy_px。
        用于自适应小屏/大屏/竖屏平板的不同可视高度，确保每件物品恰好出现 1~2 次。
        """
        ws, hs = 96, 240
        p_arr = np.asarray(prev_grid.convert("L").resize((ws, hs), Image.Resampling.BILINEAR), dtype=np.float32)
        c_arr = np.asarray(cur_grid.convert("L").resize((ws, hs), Image.Resampling.BILINEAR), dtype=np.float32)
        t0, t1 = int(hs * 0.08), int(hs * 0.46)
        tpl = c_arr[t0:t1, :]
        th = t1 - t0
        tpl_z = tpl - float(tpl.mean())
        tpl_n = float(np.linalg.norm(tpl_z))
        if tpl_n < 1e-3:
            return None

        best_corr = -1.0
        best_dy = 0
        min_dy = max(4, int(hs * 0.06))
        max_dy = min(hs - t1 - 2, int(hs * 0.92))
        for dy in range(min_dy, max_dy + 1):
            y0 = t0 + dy
            y1 = y0 + th
            if y1 > hs:
                break
            patch = p_arr[y0:y1, :]
            pz = patch - float(patch.mean())
            pn = float(np.linalg.norm(pz))
            if pn < 1e-3:
                continue
            corr = float(np.sum(tpl_z * pz)) / (tpl_n * pn)
            if corr > best_corr:
                best_corr = corr
                best_dy = dy
        if best_corr < 0.72 or best_dy <= 0:
            return None
        return best_dy * (float(prev_grid.height) / float(hs))

    @staticmethod
    def _compute_grid_scroll_plan(bbox: tuple[int, int, int, int], base_steps: int) -> tuple[int, float, float]:
        """
        保守的卡片区单次滚动规划（避免框选大小误判导致滑过头漏件）：
        - 目标每次前进约半屏（~0.52 * 可视行数，保留约 48% 重叠防漏）；
        - 初始步数保守封顶在 2~8 之间。
        """
        w_box = max(240, bbox[2] - bbox[0])
        h_box = max(320, bbox[3] - bbox[1])
        cw_est = w_box * 0.228
        row_pitch_est = max(40.0, cw_est * 1.15)
        grid_h = h_box * 0.79
        visible_rows = max(2.2, grid_h / row_pitch_est)
        target_advance_rows = max(1.0, visible_rows * 0.50)
        target_advance_px = min(grid_h * 0.58, target_advance_rows * row_pitch_est)
        initial_steps = max(2, min(8, int(round(min(base_steps, 7) * (target_advance_rows / 3.2)))))
        return initial_steps, float(target_advance_px), float(grid_h)

    @staticmethod
    def _extract_page_card_vecs(img: Image.Image) -> list[np.ndarray]:
        """提取当前页每张卡片的 24×24 零均值单位向量，用于检测同一件是否被连续录入 ≥3 次。"""
        try:
            from .matcher import slice_cards_from_page

            cards = slice_cards_from_page(img)
            vecs: list[np.ndarray] = []
            for card in cards:
                arr = np.asarray(card.convert("RGB").resize((24, 24), Image.Resampling.BILINEAR), dtype=np.float32)
                v = arr.reshape(-1)
                v = v - float(v.mean())
                n = float(np.linalg.norm(v))
                if n > 1e-4:
                    vecs.append((v / n).astype(np.float32))
            return vecs
        except Exception:
            return []

    @staticmethod
    def _update_card_streaks(
        prev_vecs: list[np.ndarray],
        prev_streaks: list[int],
        cur_vecs: list[np.ndarray],
        sim_thr: float = 0.965,
    ) -> list[int]:
        """逐卡匹配上一页卡片向量，更新每张卡片的连续出现次数。"""
        if not cur_vecs:
            return []
        if not prev_vecs:
            return [1] * len(cur_vecs)
        pmat = np.vstack(prev_vecs)
        new_streaks: list[int] = []
        for v in cur_vecs:
            sims = pmat @ v
            best_j = int(np.argmax(sims))
            if float(sims[best_j]) >= sim_thr:
                new_streaks.append(prev_streaks[best_j] + 1)
            else:
                new_streaks.append(1)
        return new_streaks

    def is_running(self) -> bool:
        return bool(self.thread and self.thread.is_alive())

    def stop(self, by_user: bool = True) -> None:
        with self._cursor_lock:
            if by_user:
                self.user_interrupted = True
            self.stop_event.set()
        self.status_cb(self._tr("cap_stopped"))

    def _set_cursor(self, x: int, y: int) -> None:
        with self._cursor_lock:
            self._expected_pos = (int(x), int(y))
            user32.SetCursorPos(int(x), int(y))

    def _click_at(self, x: int, y: int) -> None:
        if self.stop_event.is_set():
            return
        self._set_cursor(x, y)
        time.sleep(0.02)
        if self.stop_event.is_set():
            return
        _send_mouse_input(MOUSEEVENTF_LEFTDOWN)
        time.sleep(0.02)
        _send_mouse_input(MOUSEEVENTF_LEFTUP)

    def _scroll_smooth(
        self, x: int, y: int, steps: int = 12, delta_per_step: int = -120, interval: float = 0.006
    ) -> None:
        if self.stop_event.is_set():
            return
        self._set_cursor(x, y)
        time.sleep(0.01)
        for _ in range(steps):
            if self.stop_event.is_set():
                return
            _send_mouse_input(MOUSEEVENTF_WHEEL, delta_per_step)
            if interval > 0:
                time.sleep(interval)

    def _sleep_interruptible(self, seconds: float) -> bool:
        """可中断等待，返回 True 表示被中断。"""
        end = time.time() + seconds
        while time.time() < end:
            if self.stop_event.is_set():
                return True
            time.sleep(0.02)
        return self.stop_event.is_set()

    def _finish_capture_phase(self) -> bool:
        """原子结束录入监听阶段：在锁内关闭 _monitor_active 并快照录入阶段是否被中断，后续操作不得翻案。"""
        with self._cursor_lock:
            self._monitor_active = False
            return bool(self.user_interrupted or self.stop_event.is_set())

    def _mouse_takeover_watcher(self) -> None:
        """监听用户主动移动鼠标接管屏幕（偏移超过 48px 立即中断录入）。"""
        while not self.stop_event.is_set():
            with self._cursor_lock:
                if not self._monitor_active:
                    return
                exp = self._expected_pos
                cur = get_cursor_pos()
            if exp is not None:
                dist = math.hypot(cur[0] - exp[0], cur[1] - exp[1])
                if dist > 48.0:
                    with self._cursor_lock:
                        if not self._monitor_active:
                            return
                        self.user_interrupted = True
                        self.stop_event.set()
                    self.status_cb(self._tr("cap_mouse_stop"))
                    return
            if is_key_pressed(VK_F8):
                with self._cursor_lock:
                    if not self._monitor_active:
                        return
                    self.user_interrupted = True
                    self.stop_event.set()
                self.status_cb(self._tr("cap_f8_stop"))
                return
            time.sleep(0.035)

    def _wait_region_settled(
        self,
        bbox: tuple[int, int, int, int],
        rel_box: tuple[int, int, int, int],
        min_wait: float = 0.11,
        max_wait: float = 0.36,
        thr: float = 0.75,
    ) -> Image.Image:
        """通用局部稳定等待（用于侧栏快速滑动后立刻确认停稳，告别盲等双 sleep）。"""
        t0 = time.time()
        if min_wait > 0:
            self._sleep_interruptible(min_wait)
        prev = ImageGrab.grab(bbox=bbox, all_screens=True)
        prev_r = prev.crop(rel_box)
        while not self.stop_event.is_set() and (time.time() - t0) < max_wait:
            if self._sleep_interruptible(0.05):
                break
            cur = ImageGrab.grab(bbox=bbox, all_screens=True)
            cur_r = cur.crop(rel_box)
            if frame_diff(prev_r, cur_r) < thr:
                return cur
            prev, prev_r = cur, cur_r
        return prev

    def _grab_crisp_page(
        self,
        bbox: tuple[int, int, int, int],
        grid_rel: tuple[int, int, int, int],
        min_wait: float = 0.10,
        max_wait: float = 0.62,
    ) -> Image.Image:
        """
        防虚化/防双影自适应抓屏规则：
        滚动后若检测到画面或任意单个卡片格子仍在 UE5 交叉淡入/运动虚化（全图差 >=0.65 或单格最大差 >=1.85），
        自动作废废帧并原地重截（绝不滑走），直到全部卡片彻底静止清晰才放行！
        """
        t0 = time.time()
        if min_wait > 0:
            self._sleep_interruptible(min_wait)
        prev = ImageGrab.grab(bbox=bbox, all_screens=True)
        prev_g = prev.crop(grid_rel)
        while not self.stop_event.is_set() and (time.time() - t0) < max_wait:
            if self._sleep_interruptible(0.045):
                break
            cur = ImageGrab.grab(bbox=bbox, all_screens=True)
            cur_g = cur.crop(grid_rel)
            overall, worst_cell = max_cell_diff(prev_g, cur_g)
            if overall < 0.65 and worst_cell < 1.85:
                return cur
            # 仍在淡入/虚化中：作废 prev，原地继续等待清晰帧
            prev, prev_g = cur, cur_g
        return prev

    def _wait_page_settled(
        self,
        bbox: tuple[int, int, int, int],
        min_wait: float = 0.34,
        max_wait: float = 0.90,
    ) -> Image.Image:
        """等待新分区的卡片淡入/滑入动画完全静止，避免首屏截到半透明残影。"""
        w_box = bbox[2] - bbox[0]
        h_box = bbox[3] - bbox[1]
        grid_rel = (int(w_box * 0.22), int(h_box * 0.09), int(w_box * 0.94), int(h_box * 0.87))
        return self._grab_crisp_page(bbox, grid_rel, min_wait=min_wait, max_wait=max_wait)

    def _capture_one_category(
        self,
        io_pool: concurrent.futures.ThreadPoolExecutor,
        futures: list[concurrent.futures.Future],
        cat_dir: Path,
        cname: str,
        bbox: tuple[int, int, int, int],
        sx: int,
        sy: int,
        scroll_steps: int,
        scroll_delta: int,
        step_interval: float,
        scroll_delay: float,
        max_scrolls: int,
        same_stop: int,
        diff_thr: float,
        first_img: Image.Image | None = None,
        page_check_cb: Callable[[Image.Image, str, int, Path], bool] | None = None,
        file_prefix: str = "page",
        canonical_cat: str = "",
    ) -> int:
        cat_dir.mkdir(parents=True, exist_ok=True)
        self._set_cursor(sx, sy)
        prev_grid = None
        unchanged = 0
        page = 0
        w_box = bbox[2] - bbox[0]
        h_box = bbox[3] - bbox[1]
        grid_rel = (int(w_box * 0.22), int(h_box * 0.08), int(w_box * 0.94), int(h_box * 0.87))
        cat_key = canonical_cat or cname
        initial_steps, target_advance_px, grid_h = self._compute_grid_scroll_plan(bbox, scroll_steps)
        max_safe_steps = max(initial_steps + 4, min(16, int(round(initial_steps * 2.2))))
        raw_steps = self._session_scroll_steps if self._session_scroll_steps is not None else initial_steps
        cur_steps = max(2, min(max_safe_steps, int(raw_steps)))
        prev_card_vecs: list[np.ndarray] = []
        prev_card_streaks: list[int] = []
        speedup_cooldown = 0

        cat_disp = self._cat_disp(cname)

        def _record_and_check(frame_img: Image.Image) -> bool:
            nonlocal page
            page += 1
            save_path = cat_dir / f"{file_prefix}_{page:03d}.png"
            if page_check_cb is not None:
                _save_png_fast(frame_img, save_path)
                self.status_cb(self._tr("cap_inc_match_page", cat=cat_disp, page=page))
                try:
                    hit_owned = bool(page_check_cb(frame_img, cat_key, page, save_path))
                except Exception:
                    hit_owned = False
                if hit_owned:
                    self.status_cb(self._tr("cap_inc_hit_owned", cat=cat_disp))
                    return True
            else:
                futures.append(io_pool.submit(_save_png_fast, frame_img, save_path))
            return False

        for step_idx in range(max_scrolls):
            if self.stop_event.is_set():
                break
            if step_idx == 0 and first_img is not None:
                img = first_img
            else:
                # 滚完后自动检测虚化/淡入重影：虚化则作废重截直到全部卡片清晰静止再存盘、再滑下一页
                img = self._grab_crisp_page(bbox, grid_rel, min_wait=scroll_delay, max_wait=0.62)
                if self.stop_event.is_set():
                    break
            cur_grid = img.crop(grid_rel)
            is_new_page = False
            if prev_grid is not None:
                if frame_diff(prev_grid, cur_grid) < diff_thr:
                    unchanged += 1
                    if unchanged >= same_stop:
                        break
                else:
                    unchanged = 0
                    is_new_page = True
                    dy_px = self._measure_vertical_scroll_px(prev_grid, cur_grid)
                    # 首次有效滚动后保守校准会话步数
                    if self._session_scroll_steps is None and dy_px is not None and dy_px >= grid_h * 0.12:
                        px_per_step = dy_px / max(1, cur_steps)
                        cal_steps = max(2, min(max_safe_steps, int(round(target_advance_px / max(1.0, px_per_step)))))
                        self._session_scroll_steps = cal_steps
                        cur_steps = cal_steps
                    # 每次滚动后持续做过冲保护（防止任何一次滚过头漏件）
                    overshot = (dy_px is not None and dy_px > grid_h * 0.78) or (
                        dy_px is None and frame_diff(prev_grid, cur_grid) >= diff_thr * 2.5 and cur_steps >= 3
                    )
                    if overshot:
                        back_steps = max(1, cur_steps // 2)
                        # 大幅过冲（无重叠）时最多连续回滚 2 次找回漏掉的中间行
                        max_backs = 2 if dy_px is None else 1
                        for _b in range(max_backs):
                            self._scroll_smooth(sx, sy, steps=back_steps, delta_per_step=abs(scroll_delta), interval=step_interval)
                            mid_img = self._grab_crisp_page(bbox, grid_rel, min_wait=scroll_delay, max_wait=0.62)
                            if not self.stop_event.is_set():
                                if _record_and_check(mid_img):
                                    break
                            mid_dy = self._measure_vertical_scroll_px(prev_grid, mid_img.crop(grid_rel))
                            if mid_dy is not None and mid_dy <= grid_h * 0.72:
                                break
                        self._scroll_smooth(sx, sy, steps=back_steps, delta_per_step=scroll_delta, interval=step_interval)
                        self._sleep_interruptible(scroll_delay)
                        cur_steps = max(2, int(round(cur_steps * 0.65)))
                        self._session_scroll_steps = cur_steps
                        speedup_cooldown = 6
                        prev_card_vecs = []
                        prev_card_streaks = []
            else:
                is_new_page = True

            if is_new_page:
                if _record_and_check(img):
                    break
                cur_card_vecs = self._extract_page_card_vecs(img)
                cur_streaks = self._update_card_streaks(prev_card_vecs, prev_card_streaks, cur_card_vecs)
                if speedup_cooldown > 0:
                    speedup_cooldown -= 1
                # 收敛自动提速：仅在步数低于初始规划时允许温和 +1，杜绝高灵敏滚轮越拉越快漏行
                if max(cur_streaks, default=0) >= 4 and speedup_cooldown == 0 and cur_steps < initial_steps:
                    cur_steps = min(initial_steps, cur_steps + 1)
                    self._session_scroll_steps = cur_steps
                    speedup_cooldown = 4
                    cur_streaks = [1] * len(cur_streaks)
                    self.status_cb(self._tr("cap_scroll_adjust", cat=cat_disp, steps=cur_steps))
                prev_card_vecs = cur_card_vecs
                prev_card_streaks = cur_streaks

            prev_grid = cur_grid
            self.status_cb(self._tr("cap_capturing_page", cat=cat_disp, page=page))
            self._scroll_smooth(sx, sy, steps=cur_steps, delta_per_step=scroll_delta, interval=step_interval)

        return page

    @staticmethod
    def _resolve_session_dir(root_dir: Path, incremental: bool) -> tuple[Path, str]:
        """更新录入复用最新录入会话文件夹（增量插入）；全新录入新建时间戳文件夹，旧会话延迟到收尾后再清理（至少保留上一份）。"""
        ts_now = time.strftime("%Y%m%d_%H%M%S")
        existing = (
            sorted(
                [d for d in root_dir.iterdir() if d.is_dir() and not d.name.startswith(".")],
                key=lambda d: d.name,
            )
            if root_dir.is_dir()
            else []
        )
        if incremental and existing:
            return existing[-1], f"inc_{ts_now}"
        session_dir = root_dir / ts_now
        session_dir.mkdir(parents=True, exist_ok=True)
        return session_dir, "page"

    @staticmethod
    def _cleanup_old_sessions(root_dir: Path, keep_count: int = 2) -> None:
        """新会话成功收尾后再清理更早的旧会话，至少保留上一份以防中途中断丢数据。"""
        import shutil

        if not root_dir.is_dir():
            return
        keep = max(2, int(keep_count))
        existing = sorted(
            [d for d in root_dir.iterdir() if d.is_dir() and not d.name.startswith(".")],
            key=lambda d: d.name,
        )
        for old_d in existing[:-keep]:
            shutil.rmtree(old_d, ignore_errors=True)

    @staticmethod
    def _estimate_missing_sub_y(
        vis: list[tuple[int, str, int, float]],
        target_idx: int,
        min_y: int,
        max_y: int,
        h_box: int,
        allow_extrap: bool = False,
    ) -> int | None:
        """
        当某个细线子区图标因分辨率/遮挡漏检时，利用两侧已高分识别的邻居做等距插值（绝不来回横跳）；
        仅当单向反复翻转时允许用中位数步长做一次保守外推。
        """
        strong = sorted([(k, y, sc) for k, _n, y, sc in vis if sc >= 0.60], key=lambda x: x[0])
        if not strong:
            return None
        lo = [item for item in strong if item[0] < target_idx]
        hi = [item for item in strong if item[0] > target_idx]
        min_step = h_box * 0.045
        max_step = h_box * 0.145
        if lo and hi:
            k_lo, y_lo, _ = lo[-1]
            k_hi, y_hi, _ = hi[0]
            if k_hi > k_lo and y_hi > y_lo:
                step = (y_hi - y_lo) / float(k_hi - k_lo)
                if min_step <= step <= max_step:
                    est_y = int(round(y_lo + step * (target_idx - k_lo)))
                    if min_y <= est_y <= max_y:
                        return est_y
        if allow_extrap and len(strong) >= 2:
            slopes: list[float] = []
            for i in range(len(strong)):
                for j in range(i + 1, len(strong)):
                    dk = strong[j][0] - strong[i][0]
                    dy = strong[j][1] - strong[i][1]
                    if dk > 0 and dy > 0:
                        st = dy / float(dk)
                        if min_step <= st <= max_step:
                            slopes.append(st)
            if slopes:
                step_med = float(np.median(slopes))
                k_near, y_near, _ = min(strong, key=lambda x: abs(x[0] - target_idx))
                est_y = int(round(y_near + (target_idx - k_near) * step_med))
                if min_y <= est_y <= max_y:
                    return est_y
        return None

    def start_capture(
        self,
        area: list[int] | None = None,
        incremental: bool = False,
        page_check_cb: Callable[[Image.Image, str, int, Path], bool] | None = None,
        single_region: bool = False,
    ) -> None:
        if self.is_running():
            return
        self.stop_event.clear()
        self.user_interrupted = False
        self._expected_pos = None
        self._session_scroll_steps = None
        self.state_cb(True)

        def job() -> None:
            t_start = time.time()
            total_saved = 0
            cat_count = 0
            expected_total_cats = 23
            skipped_cats: list[str] = []
            interrupted: bool | None = None
            io_pool = concurrent.futures.ThreadPoolExecutor(max_workers=4)
            futures: list[concurrent.futures.Future] = []
            watcher: threading.Thread | None = None
            session_name = ""
            try:
                cfg = load_config()
                if area is not None:
                    cfg["scroll_area"] = area
                    save_config(cfg)
                x1, y1, x2, y2 = cfg["scroll_area"]
                bbox = (x1, y1, x2, y2)
                w_box = x2 - x1
                h_box = y2 - y1

                # 将右侧滚轮落点放在第 2 列与第 3 列之间的缝隙（确保 100% 在可滚动视口内且不触发卡片悬停 (i)）
                sx = x1 + int(w_box * 0.685)
                sy = y1 + int(h_box * 0.50)

                scroll_steps = int(cfg["scroll_steps"] if cfg.get("scroll_steps") is not None else 12)
                scroll_delta = int(cfg["scroll_delta_per_step"] if cfg.get("scroll_delta_per_step") is not None else -120)
                step_interval = float(cfg["scroll_step_interval"] if cfg.get("scroll_step_interval") is not None else 0.006)
                scroll_delay = float(cfg["scroll_delay"] if cfg.get("scroll_delay") is not None else 0.10)
                click_delay = float(cfg["click_delay"] if cfg.get("click_delay") is not None else 0.32)
                probe_delay = float(cfg["probe_delay"] if cfg.get("probe_delay") is not None else 0.22)
                max_scrolls = int(cfg["max_scrolls_per_category"] if cfg.get("max_scrolls_per_category") is not None else 80)
                same_stop = int(cfg["same_frame_stop_count"] if cfg.get("same_frame_stop_count") is not None else 2)
                diff_thr = float(cfg["diff_threshold"] if cfg.get("diff_threshold") is not None else 1.0)
                use_calibrated = bool(cfg.get("categories_calibrated", False))

                if not is_admin():
                    if self.notify_cb:
                        self.notify_cb(self._tr("admin_title"), self._tr("admin_body"))
                    self.state_cb(False)
                    return

                sw = int(user32.GetSystemMetrics(0) or 0); sh = int(user32.GetSystemMetrics(1) or 0)
                if not (0 <= x1 < x2 <= sw and 0 <= y1 < y2 <= sh):
                    if self.notify_cb:
                        self.notify_cb(self._tr("reselect_title"), self._tr("reselect_body"))
                    self.state_cb(False)
                    return

                merge_mode = bool(incremental or single_region)
                session_dir, file_prefix = self._resolve_session_dir(get_account_paths().captures_dir, merge_mode)
                session_name = session_dir.name
                if self.session_start_cb:
                    try:
                        self.session_start_cb(session_dir, merge_mode)
                    except TypeError:
                        self.session_start_cb(session_dir)

                debug_lines: list[str] = []

                def _dbg(msg: str) -> None:
                    debug_lines.append(f"[{time.time() - t_start:5.2f}s] {msg}")

                def _flush_dbg() -> None:
                    try:
                        (session_dir / "capture_debug.log").write_text("\n".join(debug_lines) + "\n", encoding="utf-8")
                    except Exception:
                        pass

                _dbg(f"bbox={bbox} size={w_box}x{h_box} inc={incremental} single={single_region}")
                self.progress_cb(1.0, self._tr("cap_prep_single" if single_region else "cap_prep_all"))

                time.sleep(0.18)
                focus_window_at(sx, sy)
                self._click_at(x1 + int(w_box * 0.55), y1 + int(h_box * 0.03))
                time.sleep(0.15)

                # 开启鼠标接管监听线程（一旦程序归位后用户主动动鼠标立即中断）
                self._monitor_active = True
                watcher = threading.Thread(target=self._mouse_takeover_watcher, daemon=True)
                watcher.start()

                finder = self.icon_finder

                if single_region:
                    expected_total_cats = 1
                    first_panel = ImageGrab.grab(bbox=bbox, all_screens=True)
                    bar_cx = finder.find_bar_cx(first_panel) if finder.available() else int(w_box * 0.095)
                    sx = x1 + min(w_box - 24, int(bar_cx + (w_box - bar_cx) * 0.65))
                    cat_dir = session_dir / f"单区_{time.strftime('%H%M%S')}"
                    cat_futs_single: list[concurrent.futures.Future] = []
                    self.progress_cb(12.0, self._tr("cap_single_running"))
                    self.status_cb(self._tr("cap_single_status"))
                    pages_single = self._capture_one_category(
                        io_pool, cat_futs_single, cat_dir, "当前区域",
                        bbox, sx, sy, scroll_steps, scroll_delta, step_interval,
                        scroll_delay, max_scrolls, same_stop, diff_thr,
                        first_img=first_panel, page_check_cb=page_check_cb,
                        file_prefix=file_prefix, canonical_cat="",
                    )
                    interrupted = self._finish_capture_phase()
                    futures.extend(cat_futs_single)
                    total_saved += pages_single
                    cat_count = 1
                    _dbg(f"SINGLE_REGION pages={pages_single} dir={cat_dir.name}")
                    for f in cat_futs_single:
                        f.result()
                    if not interrupted and page_check_cb is None and self.category_done_cb and any(cat_dir.glob("*.png")):
                        self.category_done_cb(cat_dir, "", 1, 1)
                else:
                    # 先将左侧主分区栏滚回最顶部，并动态定位图标中心 X
                    approx_bar_x = x1 + int(w_box * 0.095)
                    self._scroll_smooth(approx_bar_x, y1 + int(h_box * 0.50), steps=12, delta_per_step=120, interval=0.006)
                    self._sleep_interruptible(0.28)

                    if not self.stop_event.is_set():
                        init_panel = ImageGrab.grab(bbox=bbox, all_screens=True)
                        bar_cx = finder.find_bar_cx(init_panel) if finder.available() else int(w_box * 0.095)
                        bar_x = x1 + bar_cx
                        # 根据实际定位到的侧栏位置动态计算右侧卡片区滚轮 X（不写死框选左边距，跨设备完全通用）
                        sx = x1 + min(w_box - 24, int(bar_cx + (w_box - bar_cx) * 0.65))
                        detected_main = finder.scan_main_icons(init_panel, bar_cx) if finder.available() else {}
                    else:
                        bar_cx = int(w_box * 0.095)
                        bar_x = x1 + bar_cx
                        detected_main = {}
                    _dbg(f"init bar_cx={bar_cx} main={[(k, v[0], round(v[1], 2)) for k, v in detected_main.items()]}")

                    # 默认比例坐标兜底（仅当所有模板均未命中时启用）
                    fallback_y_start = int(h_box * 0.210)
                    fallback_step = h_box * 0.095

                    def _fit_main_layout(
                        main_hits: dict[str, tuple[int, float]],
                    ) -> tuple[dict[str, tuple[int, float]], float, float]:
                        """
                        根据单调顺序与等距步长校验主分区命中，自动剔除误匹配到「妆容」等的离群点，
                        并精确推算任意未命中/半遮挡大类的真实像素 Y 坐标。
                        """
                        indexed = [
                            (MAIN_CATEGORY_ORDER.index(name), name, y, sc)
                            for name, (y, sc) in main_hits.items()
                            if name in MAIN_CATEGORY_ORDER
                        ]
                        indexed.sort(key=lambda x: x[0])

                        # 用所有合理配对的中位数斜率估计相邻主图标的精确像素间距 step_y
                        slopes: list[float] = []
                        min_step = h_box * 0.055
                        max_step = h_box * 0.135
                        for a in range(len(indexed)):
                            ia, _, ya, sca = indexed[a]
                            for b in range(a + 1, len(indexed)):
                                ib, _, yb, scb = indexed[b]
                                if ib > ia and yb > ya:
                                    st = (yb - ya) / float(ib - ia)
                                    if min_step <= st <= max_step:
                                        w_rep = 2 if (sca >= 0.72 and scb >= 0.72) else 1
                                        slopes.extend([st] * w_rep)
                        step_y = float(np.median(slopes)) if slopes else fallback_step

                        # 用中位数截距估计第 0 项「发型」的基准 Y0，彻底免疫单个错配图标
                        y0_cands = [
                            y - idx * step_y
                            for idx, _, y, sc in indexed
                            if sc >= 0.64 or len(indexed) <= 2
                        ]
                        y0 = float(np.median(y0_cands)) if y0_cands else float(fallback_y_start)

                        # 仅保留与等距网格吻合度在 ±0.46*step_y 内的合法命中，剔除误判到妆容/其他图标的假阳性
                        clean: dict[str, tuple[int, float]] = {}
                        for idx, name, y, sc in indexed:
                            pred = y0 + idx * step_y
                            if abs(y - pred) <= step_y * 0.46:
                                clean[name] = (y, sc)
                        return clean, y0, step_y

                    def _predict_main_y(
                        clean_hits: dict[str, tuple[int, float]],
                        y0: float,
                        step_y: float,
                        cname: str,
                    ) -> int:
                        if cname in clean_hits:
                            return clean_hits[cname][0]
                        idx = MAIN_CATEGORY_ORDER.index(cname)
                        # 优先从最近已验证的邻居推算（例如「饰品」优先由「鞋子」+ step_y 推算，绝不盲点 0.91*h 踩进妆容）
                        nearest = None
                        best_d = 999
                        for oname, (oy, _osc) in clean_hits.items():
                            oidx = MAIN_CATEGORY_ORDER.index(oname)
                            d = abs(idx - oidx)
                            if d < best_d:
                                best_d = d
                                nearest = (oidx, oy)
                        if nearest is not None:
                            return int(round(nearest[1] + (idx - nearest[0]) * step_y))
                        return int(round(y0 + idx * step_y))

                    clean_main, main_y0, main_step = _fit_main_layout(detected_main)

                    def _flush_and_notify(cat_futs: list[concurrent.futures.Future], cdir: Path, canonical_cat: str) -> None:
                        for f in cat_futs:
                            f.result()
                        if page_check_cb is None and self.category_done_cb and any(cdir.glob("*.png")):
                            self.category_done_cb(cdir, canonical_cat, cat_count, expected_total_cats)

                    no_move_cats = 0
                    prev_cat_first = None
                    prev_main_title: np.ndarray | None = None

                    # ===== 第一阶段：按固定顺序 1→7 精准录入七大主分区（发型 → 鞋子），每次切区前轻量重扫防漂移 =====
                    for m_idx, cname in enumerate(MAIN_CATEGORY_ORDER[:7]):
                        if self.stop_event.is_set():
                            break
                        if m_idx > 0 and finder.available():
                            try:
                                cur_side = ImageGrab.grab(bbox=bbox, all_screens=True)
                                raw_live = finder.scan_main_icons(cur_side, bar_cx)
                                if raw_live:
                                    cm_live, y0_live, st_live = _fit_main_layout(raw_live)
                                    if cm_live:
                                        clean_main, main_y0, main_step = cm_live, y0_live, st_live
                            except Exception:
                                pass
                        rel_y = _predict_main_y(clean_main, main_y0, main_step, cname)
                        # 若目标过于贴近底边（极少数超矮屏），先轻滚左侧栏并重扫确认坐标
                        if rel_y > int(h_box * 0.89):
                            self._scroll_smooth(bar_x, y1 + int(h_box * 0.50), steps=2, delta_per_step=-120, interval=0.012)
                            if not self._sleep_interruptible(0.24):
                                p_re = ImageGrab.grab(bbox=bbox, all_screens=True)
                                raw_re = finder.scan_main_icons(p_re, bar_cx) if finder.available() else {}
                                clean_main, main_y0, main_step = _fit_main_layout(raw_re)
                                rel_y = _predict_main_y(clean_main, main_y0, main_step, cname)
                        rel_y = max(int(h_box * 0.12), min(int(h_box * 0.90), rel_y))

                        pct = min(92.0, (cat_count / expected_total_cats) * 92.0)
                        cname_disp = self._cat_disp(cname)
                        self.progress_cb(pct, self._tr("cap_cat_prog", cat=cname_disp, cur=cat_count + 1, total=expected_total_cats))
                        self.status_cb(self._tr("cap_switch_cat", cat=cname_disp))
                        self._click_at(bar_x, y1 + rel_y)
                        first_panel = self._wait_page_settled(bbox, min_wait=click_delay, max_wait=0.85)
                        if self.stop_event.is_set():
                            break

                        # 点击后标题/网格均未切换（非首区）：最多重试 2 次重扫精校
                        cur_tmask = extract_title_mask(first_panel)
                        for _mtry in range(2):
                            if (
                                prev_main_title is None
                                or prev_cat_first is None
                                or title_iou(prev_main_title, cur_tmask) < 0.86
                                or frame_diff(prev_cat_first, first_panel) >= 2.2
                            ):
                                break
                            raw_retry = finder.scan_main_icons(first_panel, bar_cx) if finder.available() else {}
                            if raw_retry:
                                clean_main, main_y0, main_step = _fit_main_layout(raw_retry)
                            rel_y2 = max(int(h_box * 0.12), min(int(h_box * 0.90), _predict_main_y(clean_main, main_y0, main_step, cname)))
                            self._click_at(bar_x, y1 + rel_y2)
                            first_panel = self._wait_page_settled(bbox, min_wait=click_delay + 0.05 * (_mtry + 1), max_wait=0.90)
                            cur_tmask = extract_title_mask(first_panel)

                        if self.stop_event.is_set():
                            break

                        cat_dir = session_dir / cname
                        cat_futs: list[concurrent.futures.Future] = []
                        pages = self._capture_one_category(
                            io_pool, cat_futs, cat_dir, cname, bbox, sx, sy,
                            scroll_steps, scroll_delta, step_interval, scroll_delay,
                            max_scrolls, same_stop, diff_thr, first_img=first_panel,
                            page_check_cb=page_check_cb, file_prefix=file_prefix, canonical_cat=cname,
                        )
                        futures.extend(cat_futs)
                        total_saved += pages
                        cat_count += 1
                        _flush_and_notify(cat_futs, cat_dir, cname)

                        if prev_cat_first is not None and pages <= 1 and frame_diff(prev_cat_first, first_panel) < 1.5:
                            no_move_cats += 1
                            if no_move_cats >= 2:
                                if self.notify_cb:
                                    self.notify_cb(self._tr("game_no_resp_title"), self._tr("game_no_resp_body"))
                                self.stop_event.set()
                                break
                        else:
                            no_move_cats = 0
                        prev_cat_first = first_panel
                        prev_main_title = cur_tmask

                    # ===== 第二阶段：智能校验进入「饰品」大类（点偏到妆容可自动回拉自愈）并按 1→16 录入全部饰品子区 =====
                    def _is_in_accessories(panel_img: Image.Image) -> tuple[bool, int, int, list[tuple[int, str, int, float]]]:
                        """通过饰品子图标群组单调性实时验证是否真正展开了「饰品」，彻底杜绝把「妆容」误当「发饰」。"""
                        bcx = finder.find_bar_cx(panel_img) if finder.available() else bar_cx
                        d_y = detect_makeup_divider_y(panel_img, bar_cx=bcx)
                        s_top = int(h_box * 0.19)
                        vis = finder.scan_acc_icons(panel_img, bcx, s_top, d_y + 14) if finder.available() else []
                        strong = [(k, n, y, sc) for k, n, y, sc in vis if sc >= 0.60]
                        monotonic_pairs = sum(
                            1 for i in range(len(strong) - 1) if strong[i][0] < strong[i + 1][0]
                        )
                        has_top_acc = any(k <= 3 and sc >= 0.68 for k, _, _, sc in strong)
                        ok = (len(strong) >= 2 and monotonic_pairs >= 1) or (len(strong) >= 1 and has_top_acc)
                        _dbg(f"is_in_acc={ok} d_y={d_y} vis={[(n, y, round(sc, 2)) for _, n, y, sc in vis]}")
                        return ok, d_y, bcx, vis

                    def _enter_accessories_verified() -> tuple[Image.Image | None, int, int]:
                        """
                        精准定位并展开「饰品」大类，带点偏与误入妆容自愈：
                        1. 若当前误点进了「妆容」，先折叠/退出妆容并上滑回主栏，绝不拿着过期坐标盲点；
                        2. 根据「鞋子」等主图标等距推算「饰品」精确位置，贴底时渐进微滚居中，再点击展开；
                        3. 点击后校验左侧栏是否真正展开了饰品子图标。
                        """
                        nonlocal clean_main, main_y0, main_step
                        offsets = (0.0, 0.14, -0.14, 0.26)
                        for rec_try in range(4):
                            if self.stop_event.is_set():
                                return None, int(h_box * 0.724), bar_cx

                            cur_p = ImageGrab.grab(bbox=bbox, all_screens=True)
                            already_ok, d_y0, bcx0, _ = _is_in_accessories(cur_p)
                            if already_ok:
                                return cur_p, d_y0, bcx0

                            cur_bcx = finder.find_bar_cx(cur_p) if finder.available() else bar_cx
                            cur_bx = x1 + cur_bcx

                            # 若误入「妆容」分区：先折叠妆容，再上滑主栏回到服装大类区域
                            if finder.available() and finder.is_makeup_title(cur_p):
                                mk_x, mk_y, mk_sc = finder.find_makeup_main_icon(cur_p, cur_bcx)
                                _dbg(f"drifted_to_makeup mk=({mk_x},{mk_y},sc={mk_sc:.2f})")
                                if mk_sc >= 0.64 and mk_y < int(h_box * 0.56):
                                    self._click_at(x1 + mk_x, y1 + mk_y)
                                    self._wait_page_settled(bbox, min_wait=click_delay, max_wait=0.75)
                                self._scroll_smooth(cur_bx, y1 + int(h_box * 0.45), steps=4, delta_per_step=120, interval=0.010)
                                if self._sleep_interruptible(0.24):
                                    return None, int(h_box * 0.724), cur_bcx
                                cur_p = ImageGrab.grab(bbox=bbox, all_screens=True)
                            elif rec_try > 0:
                                raw_chk = finder.scan_main_icons(cur_p, cur_bcx) if finder.available() else {}
                                if not raw_chk:
                                    self.status_cb(self._tr("cap_acc_retry", n=rec_try))
                                    self._scroll_smooth(cur_bx, y1 + int(h_box * 0.45), steps=4, delta_per_step=120, interval=0.010)
                                    if self._sleep_interruptible(0.24):
                                        return None, int(h_box * 0.724), cur_bcx
                                    cur_p = ImageGrab.grab(bbox=bbox, all_screens=True)

                            raw_m = finder.scan_main_icons(cur_p, cur_bcx) if finder.available() else {}
                            cm, m_y0, m_step = _fit_main_layout(raw_m)
                            if cm:
                                clean_main, main_y0, main_step = cm, m_y0, m_step

                            pred_acc_y = _predict_main_y(clean_main, main_y0, main_step, "饰品")
                            need_scroll = ("饰品" not in clean_main) or (pred_acc_y > int(h_box * 0.870))
                            if need_scroll:
                                s_cnt = 3 if rec_try == 0 else 4
                                self._scroll_smooth(cur_bx, y1 + int(h_box * 0.50), steps=s_cnt, delta_per_step=-120, interval=0.014)
                                if self._sleep_interruptible(0.26):
                                    return None, int(h_box * 0.724), cur_bcx
                                cur_p2 = ImageGrab.grab(bbox=bbox, all_screens=True)
                                ok2, d_y2, bcx2, _ = _is_in_accessories(cur_p2)
                                if ok2:
                                    return cur_p2, d_y2, bcx2
                                raw_m2 = finder.scan_main_icons(cur_p2, cur_bcx) if finder.available() else {}
                                cm2, m_y0_2, m_step_2 = _fit_main_layout(raw_m2)
                                if cm2:
                                    clean_main, main_y0, main_step = cm2, m_y0_2, m_step_2
                                pred_acc_y = _predict_main_y(clean_main, main_y0, main_step, "饰品")

                            if "鞋子" in clean_main:
                                shoes_y = clean_main["鞋子"][0]
                                lo_y = int(round(shoes_y + main_step * 0.58))
                                hi_y = int(round(shoes_y + main_step * 1.38))
                                pred_acc_y = max(lo_y, min(hi_y, pred_acc_y))
                            acc_click_y = int(round(pred_acc_y + offsets[rec_try] * main_step))
                            acc_click_y = max(int(h_box * 0.18), min(int(h_box * 0.895), acc_click_y))
                            _dbg(f"enter_acc try={rec_try + 1} click_y={acc_click_y} main={[(k, v[0]) for k, v in clean_main.items()]}")

                            self._click_at(cur_bx, y1 + acc_click_y)
                            cand_panel = self._wait_page_settled(bbox, min_wait=click_delay + 0.08, max_wait=0.95)
                            if self.stop_event.is_set():
                                return None, int(h_box * 0.724), cur_bcx

                            ok_acc, d_y, bcx_acc, _ = _is_in_accessories(cand_panel)
                            if ok_acc:
                                return cand_panel, d_y, bcx_acc

                        return None, int(h_box * 0.724), bar_cx

                    if not self.stop_event.is_set():
                        hp_disp = self._cat_disp("饰品/发饰")
                        self.progress_cb(
                            min(92.0, (cat_count / expected_total_cats) * 92.0),
                            self._tr("cap_acc_enter_prog", cat=hp_disp, cur=cat_count + 1, total=expected_total_cats),
                        )
                        self.status_cb(self._tr("cap_switch_cat", cat=hp_disp))
                        first_acc_panel, div_y, bar_cx_acc = _enter_accessories_verified()

                        if first_acc_panel is not None and not self.stop_event.is_set():
                            bar_x_acc = x1 + bar_cx_acc
                            sub_top = int(h_box * 0.255)
                            sub_mid_y = y1 + (sub_top + div_y) // 2
                            sub_half_w = max(28, int(w_box * 0.075))
                            sub_bar_rel = (
                                max(0, bar_cx_acc - sub_half_w), sub_top,
                                min(w_box, bar_cx_acc + sub_half_w), max(sub_top + 20, div_y - 6),
                            )
                            safe_bot_y = div_y - int(h_box * 0.030)
                            hard_bot_y = div_y - int(h_box * 0.015)

                            # 确认「发饰」(index 0) 在顶部并处于选中状态（防止上次停在别的饰品子区导致首区错位）
                            vis_init = finder.scan_acc_icons(first_acc_panel, bar_cx_acc, sub_top, div_y + 10)
                            hit0 = next(((y, sc) for k, _n, y, sc in vis_init if k == 0 and sc >= 0.65), None)
                            if hit0 is None:
                                self._scroll_smooth(bar_x_acc, sub_mid_y, steps=8, delta_per_step=120, interval=0.010)
                                if not self._sleep_interruptible(0.28):
                                    p_top = ImageGrab.grab(bbox=bbox, all_screens=True)
                                    vis_top = finder.scan_acc_icons(p_top, bar_cx_acc, sub_top, div_y + 10)
                                    hit0 = next(((y, sc) for k, _n, y, sc in vis_top if k == 0), None)
                                    if hit0 is not None:
                                        self._click_at(bar_x_acc, y1 + min(hit0[0], safe_bot_y))
                                        first_acc_panel = self._wait_page_settled(bbox, min_wait=click_delay, max_wait=0.85)

                            if not self.stop_event.is_set():
                                # 录入第 1 个饰品子区：发饰
                                dir_hairpin = session_dir / "饰品_发饰"
                                futs_0: list[concurrent.futures.Future] = []
                                pages_0 = self._capture_one_category(
                                    io_pool, futs_0, dir_hairpin, "饰品/发饰", bbox, sx, sy,
                                    scroll_steps, scroll_delta, step_interval, scroll_delay,
                                    max_scrolls, same_stop, diff_thr, first_img=first_acc_panel,
                                    page_check_cb=page_check_cb, file_prefix=file_prefix, canonical_cat="饰品/发饰",
                                )
                                futures.extend(futs_0)
                                total_saved += pages_0
                                cat_count += 1
                                _flush_and_notify(futs_0, dir_hairpin, "饰品/发饰")

                                prev_title_mask = extract_title_mask(first_acc_panel)
                                acc_prefix_mask = prev_title_mask
                                at_bottom = False
                                acc_recoveries = 0

                                def _refresh_acc_geometry(panel_img: Image.Image) -> None:
                                    nonlocal div_y, bar_cx_acc, bar_x_acc, sub_mid_y, sub_bar_rel, safe_bot_y, hard_bot_y
                                    bar_cx_acc = finder.find_bar_cx(panel_img) if finder.available() else bar_cx_acc
                                    div_y = detect_makeup_divider_y(panel_img, bar_cx=bar_cx_acc)
                                    bar_x_acc = x1 + bar_cx_acc
                                    sub_mid_y = y1 + (sub_top + div_y) // 2
                                    shw = max(28, int(w_box * 0.075))
                                    sub_bar_rel = (
                                        max(0, bar_cx_acc - shw), sub_top,
                                        min(w_box, bar_cx_acc + shw), max(sub_top + 20, div_y - 6),
                                    )
                                    safe_bot_y = div_y - int(h_box * 0.030)
                                    hard_bot_y = div_y - int(h_box * 0.015)

                                def _find_and_click_acc(
                                    target_idx: int, target_name: str, allow_heal: bool = True
                                ) -> Image.Image | None:
                                    """
                                    智能饰品子区导航（防震荡 + 邻近插值兜底 + 脱轨自愈）：
                                    - 若目标细线图标未直接命中但上下邻居已识别，直接等距插值定位，绝不来回横跳；
                                    - 若发生方向反转震荡，触发保守外推兜底并跳出循环；
                                    - 若发现左侧栏已意外脱出「饰品」（误点妆容等）-> 立刻自愈重进「饰品」再继续。
                                    """
                                    nonlocal at_bottom, acc_recoveries
                                    target_y: int | None = None
                                    empty_vis_streak = 0
                                    last_dir = 0
                                    reversals = 0
                                    cur_img = ImageGrab.grab(bbox=bbox, all_screens=True)

                                    for _attempt in range(14):
                                        if self.stop_event.is_set():
                                            return None
                                        vis = finder.scan_acc_icons(cur_img, bar_cx_acc, sub_top, div_y + 10)
                                        hit = next(((y, sc) for k, _n, y, sc in vis if k == target_idx), None)

                                        if not vis:
                                            empty_vis_streak += 1
                                            if empty_vis_streak >= 2:
                                                if allow_heal and acc_recoveries < 3:
                                                    acc_recoveries += 1
                                                    healed, _, _ = _enter_accessories_verified()
                                                    if healed is not None:
                                                        _refresh_acc_geometry(healed)
                                                        at_bottom = False
                                                        return _find_and_click_acc(target_idx, target_name, allow_heal=False)
                                                return None
                                            if self._sleep_interruptible(0.12):
                                                return None
                                            cur_img = ImageGrab.grab(bbox=bbox, all_screens=True)
                                            continue
                                        else:
                                            empty_vis_streak = 0

                                        if hit is not None:
                                            ty, _sc = hit
                                            if ty <= safe_bot_y or (at_bottom and ty <= hard_bot_y):
                                                target_y = ty
                                                break
                                            if not at_bottom:
                                                before_b = cur_img.crop(sub_bar_rel)
                                                self._scroll_smooth(bar_x_acc, sub_mid_y, steps=3, delta_per_step=-120, interval=0.006)
                                                cur_img = self._wait_region_settled(bbox, sub_bar_rel, min_wait=0.11, max_wait=0.34)
                                                if frame_diff(before_b, cur_img.crop(sub_bar_rel)) < 0.8:
                                                    at_bottom = True
                                                continue
                                            target_y = min(ty, hard_bot_y)
                                            break

                                        est_y = self._estimate_missing_sub_y(vis, target_idx, sub_top + 4, hard_bot_y, h_box, allow_extrap=False)
                                        if est_y is not None:
                                            _dbg(f"acc_interp[{target_name}] target_y={est_y}")
                                            target_y = est_y
                                            break

                                        strong_idxs = [k for k, _n, _y, sc in vis if sc >= 0.62]
                                        if strong_idxs and min(strong_idxs) > target_idx:
                                            want_dir = 1
                                        elif strong_idxs and max(strong_idxs) < target_idx:
                                            want_dir = -1
                                        else:
                                            want_dir = -1 if not at_bottom else 1

                                        if last_dir != 0 and want_dir != last_dir:
                                            reversals += 1
                                            if reversals >= 2:
                                                est_ex = self._estimate_missing_sub_y(vis, target_idx, sub_top + 4, hard_bot_y, h_box, allow_extrap=True)
                                                _dbg(f"acc_osc_stop[{target_name}] est_y={est_ex}")
                                                if est_ex is not None:
                                                    target_y = est_ex
                                                break
                                        last_dir = want_dir

                                        if want_dir > 0:
                                            at_bottom = False
                                            self._scroll_smooth(bar_x_acc, sub_mid_y, steps=3, delta_per_step=120, interval=0.006)
                                            cur_img = self._wait_region_settled(bbox, sub_bar_rel, min_wait=0.11, max_wait=0.34)
                                        else:
                                            if at_bottom:
                                                break
                                            gap = (target_idx - max(strong_idxs)) if strong_idxs else 1
                                            s_steps = 5 if gap >= 2 else 3
                                            before_b = cur_img.crop(sub_bar_rel)
                                            self._scroll_smooth(bar_x_acc, sub_mid_y, steps=s_steps, delta_per_step=-120, interval=0.006)
                                            cur_img = self._wait_region_settled(bbox, sub_bar_rel, min_wait=0.11, max_wait=0.34)
                                            if frame_diff(before_b, cur_img.crop(sub_bar_rel)) < 0.8:
                                                self._scroll_smooth(bar_x_acc, sub_mid_y, steps=3, delta_per_step=-120, interval=0.006)
                                                cur_img2 = self._wait_region_settled(bbox, sub_bar_rel, min_wait=0.10, max_wait=0.30)
                                                if frame_diff(cur_img.crop(sub_bar_rel), cur_img2.crop(sub_bar_rel)) < 0.8:
                                                    at_bottom = True
                                                cur_img = cur_img2

                                    if target_y is None or self.stop_event.is_set():
                                        return None

                                    self._click_at(bar_x_acc, y1 + target_y)
                                    if self._sleep_interruptible(probe_delay):
                                        return None
                                    probe_img = ImageGrab.grab(bbox=bbox, all_screens=True)
                                    tmask = extract_title_mask(probe_img)

                                    # 跨语言校验：改用侧栏饰品子图标群组判断是否仍在饰品区（不依赖中文标题前缀）
                                    in_acc_now, _, _, _ = _is_in_accessories(probe_img)
                                    if not in_acc_now:
                                        if allow_heal and acc_recoveries < 3:
                                            acc_recoveries += 1
                                            self.status_cb(self._tr("cap_acc_return", cat=self._cat_disp(f"饰品/{target_name}")))
                                            healed, _, _ = _enter_accessories_verified()
                                            if healed is not None:
                                                _refresh_acc_geometry(healed)
                                                at_bottom = False
                                                return _find_and_click_acc(target_idx, target_name, allow_heal=False)
                                        return None

                                    # 若点击被惯性吞掉导致标题停在上一分区，原地复测坐标再稳稳重试 1 次
                                    if title_iou(prev_title_mask, tmask) >= 0.82:
                                        if self._sleep_interruptible(0.18):
                                            return None
                                        re_bar = ImageGrab.grab(bbox=bbox, all_screens=True)
                                        vis_r = finder.scan_acc_icons(re_bar, bar_cx_acc, sub_top, div_y + 10)
                                        hit_r = next(((y, sc) for k, _n, y, sc in vis_r if k == target_idx), None)
                                        ry = min(hit_r[0], hard_bot_y) if hit_r is not None else target_y
                                        self._click_at(bar_x_acc, y1 + ry)
                                        if self._sleep_interruptible(probe_delay + 0.08):
                                            return None
                                        probe_img = ImageGrab.grab(bbox=bbox, all_screens=True)
                                        tmask = extract_title_mask(probe_img)

                                    in_acc_after, _, _, _ = _is_in_accessories(probe_img)
                                    if not in_acc_after:
                                        return None
                                    if title_iou(prev_title_mask, tmask) >= 0.85:
                                        return None

                                    return self._wait_page_settled(
                                        bbox, min_wait=max(0.16, click_delay - probe_delay), max_wait=0.75
                                    )

                                # 严格按 2→16 顺序逐个匹配图标并录入
                                for target_idx in range(1, len(ACCESSORY_ORDER)):
                                    if self.stop_event.is_set():
                                        break
                                    tname = ACCESSORY_ORDER[target_idx]
                                    tdisp = self._cat_disp(f"饰品/{tname}")
                                    pct_s = min(96.0, (cat_count / expected_total_cats) * 95.0)
                                    self.progress_cb(
                                        pct_s,
                                        self._tr("cap_cat_prog", cat=tdisp, cur=cat_count + 1, total=expected_total_cats),
                                    )
                                    self.status_cb(self._tr("cap_locate_icon", cat=tdisp))

                                    settled_img = _find_and_click_acc(target_idx, tname)
                                    if settled_img is None or self.stop_event.is_set():
                                        if not self.stop_event.is_set():
                                            skipped_cats.append(f"饰品/{tname}")
                                        continue

                                    prev_title_mask = extract_title_mask(settled_img)
                                    folder_name = f"饰品_{tname}"
                                    cdir = session_dir / folder_name
                                    cat_futs_s: list[concurrent.futures.Future] = []
                                    p_sub = self._capture_one_category(
                                        io_pool, cat_futs_s, cdir, f"饰品/{tname}",
                                        bbox, sx, sy, scroll_steps, scroll_delta, step_interval,
                                        scroll_delay, max_scrolls, same_stop, diff_thr,
                                        first_img=settled_img,
                                        page_check_cb=page_check_cb, file_prefix=file_prefix, canonical_cat=f"饰品/{tname}",
                                    )
                                    futures.extend(cat_futs_s)
                                    total_saved += p_sub
                                    cat_count += 1
                                    if target_idx == len(ACCESSORY_ORDER) - 1:
                                        interrupted = self._finish_capture_phase()
                                    _flush_and_notify(cat_futs_s, cdir, f"饰品/{tname}")
                        elif not self.stop_event.is_set():
                            if self.notify_cb:
                                self.notify_cb(self._tr("acc_fail_title"), self._tr("acc_fail_body"))

                if interrupted is None:
                    interrupted = self._finish_capture_phase()
                _flush_dbg()
                self.status_cb(self._tr("cap_saving"))
                for fut in futures:
                    fut.result()

                actual_dirs = [d for d in session_dir.iterdir() if d.is_dir() and any(d.glob("*.png"))]
                cat_count = len(actual_dirs)
                elapsed = time.time() - t_start
                (session_dir / "capture_meta.json").write_text(
                    json.dumps(
                        {
                            "scroll_area": [x1, y1, x2, y2],
                            "grid": cfg.get("grid", {"cols": 3, "rows": 5}),
                            "categories_captured": cat_count,
                            "total_pages": total_saved,
                            "elapsed_seconds": round(elapsed, 1),
                            "interrupted": interrupted,
                        },
                        ensure_ascii=False,
                        indent=2,
                    ),
                    encoding="utf-8",
                )
                if interrupted:
                    msg = self._tr("cap_interrupted_msg", cats=cat_count, pages=total_saved, secs=f"{elapsed:.0f}")
                    self.progress_cb(min(95.0, (cat_count / expected_total_cats) * 95.0), msg)
                    self.status_cb(self._tr("cap_interrupted_status"))
                else:
                    msg = self._tr("cap_done_msg", secs=f"{elapsed:.0f}", cats=cat_count, pages=total_saved)
                    if skipped_cats:
                        skipped_disp = ", ".join(self._cat_disp(s) for s in skipped_cats)
                        msg += self._tr("cap_done_skipped", skipped=skipped_disp)
                    self.progress_cb(96.0, msg)
                    self.status_cb(self._tr("cap_done_status", cats=cat_count, pages=total_saved))
                    if total_saved > 0:
                        self._cleanup_old_sessions(get_account_paths().captures_dir, keep_count=2)
                if self.finish_cb:
                    self.finish_cb(interrupted, cat_count, total_saved, msg)
            except Exception as e:
                self._monitor_active = False
                err_msg = self._tr("cap_error_msg", err=e)
                self.progress_cb(0.0, err_msg)
                self.status_cb(err_msg)
                if self.finish_cb:
                    self.finish_cb(True, cat_count, total_saved, err_msg)
                elif self.notify_cb:
                    self.notify_cb(self._tr("cap_error_title"), str(e))
            finally:
                self._monitor_active = False
                io_pool.shutdown(wait=False)
                self.state_cb(False)

        self.thread = threading.Thread(target=job, daemon=True)
        self.thread.start()

    @staticmethod
    def _detect_sidebar_icon_ys(panel_img: Image.Image, bar_cx: int, y_start: int, y_end: int) -> list[int]:
        """通用左侧栏白色图标垂直中心检测（自适应任意分辨率/框选，用于精准定位妆容 5~6 个子分区图标）。"""
        arr = np.asarray(panel_img.convert("RGB"), dtype=np.float32)
        h, w, _ = arr.shape
        x0 = max(0, bar_cx - max(14, int(w * 0.032)))
        x1 = min(w, bar_cx + max(14, int(w * 0.032)))
        y0 = max(0, y_start)
        y1 = min(h, y_end)
        if y1 <= y0 + 20 or x1 <= x0 + 6:
            return []
        roi = arr[y0:y1, x0:x1, :]
        bright = roi.mean(axis=2)
        sat = roi.max(axis=2) - roi.min(axis=2)
        # 白色/浅金色图标像素占比曲线
        fg = ((bright > 188.0) & (sat < 62.0)).mean(axis=1).astype(np.float32)
        k = max(9, int(h * 0.022) | 1)
        sm = np.convolve(fg, np.ones(k, dtype=np.float32) / k, mode="same")
        min_gap = max(24, int(h * 0.062))
        thr = max(0.045, float(sm.max()) * 0.28)
        peaks: list[tuple[float, int]] = []
        for i in range(2, len(sm) - 2):
            if sm[i] >= thr and sm[i] >= sm[i - 1] and sm[i] >= sm[i + 1]:
                peaks.append((float(sm[i]), y0 + i))
        peaks.sort(reverse=True)
        kept: list[int] = []
        for _val, py in peaks:
            if all(abs(py - ky) >= min_gap for ky in kept):
                kept.append(py)
        kept.sort()
        return kept

    def start_makeup_capture(
        self,
        area: list[int] | None = None,
        incremental: bool = False,
        page_check_cb: Callable[[Image.Image, str, int, Path], bool] | None = None,
        single_region: bool = False,
    ) -> None:
        """
        独立妆容自动录入（底妆 / 眉妆 / 睫毛 / 美瞳 / 唇妆）—— 模板校验 + 防误点服装 + 防重复折叠：
        1. 优先检测当前画面是否已展开「妆容」（若玩家已手动点开底妆等界面，绝不把妆容折回或点到衣服）；
        2. 若尚未展开，用真实「妆容（粉饼+口红）」图标模板精准定位并展开（兼容 1 次选中 / 2 次展开）；
        3. 仅在「妆容主图标下方 ~ 底部金色分隔线上方」的安全子栏内逐项点击，每击均校验顶部标题前缀为「妆容」；
        4. 自动跳过「妆容 · 全妆」套装盒页，并自动下滑子栏补录底部「唇妆」，数据独立保存至 captures_makeup/。
        """
        if self.is_running():
            return
        self.stop_event.clear()
        self.user_interrupted = False
        self._expected_pos = None
        self._session_scroll_steps = None
        self.state_cb(True)

        def job() -> None:
            t_start = time.time()
            total_saved = 0
            cat_count = 0
            pct = 2.0
            interrupted: bool | None = None
            io_pool = concurrent.futures.ThreadPoolExecutor(max_workers=4)
            futures: list[concurrent.futures.Future] = []
            try:
                cfg = load_config()
                if area is not None:
                    cfg["scroll_area"] = area
                    save_config(cfg)
                x1, y1, x2, y2 = cfg["scroll_area"]
                bbox = (x1, y1, x2, y2)
                w_box = x2 - x1
                h_box = y2 - y1

                sx = x1 + int(w_box * 0.685)
                sy = y1 + int(h_box * 0.50)
                scroll_steps = int(cfg["scroll_steps"] if cfg.get("scroll_steps") is not None else 12)
                scroll_delta = int(cfg["scroll_delta_per_step"] if cfg.get("scroll_delta_per_step") is not None else -120)
                step_interval = float(cfg["scroll_step_interval"] if cfg.get("scroll_step_interval") is not None else 0.006)
                scroll_delay = float(cfg["scroll_delay"] if cfg.get("scroll_delay") is not None else 0.18)
                click_delay = float(cfg["click_delay"] if cfg.get("click_delay") is not None else 0.42)
                max_scrolls = int(cfg["max_scrolls_per_category"] if cfg.get("max_scrolls_per_category") is not None else 40)
                same_stop = int(cfg["same_frame_stop_count"] if cfg.get("same_frame_stop_count") is not None else 2)
                diff_thr = float(cfg["diff_threshold"] if cfg.get("diff_threshold") is not None else 1.0)

                if not is_admin():
                    if self.notify_cb:
                        self.notify_cb(self._tr("admin_title"), self._tr("mk_admin_body"))
                    self.state_cb(False)
                    return
                sw = int(user32.GetSystemMetrics(0) or 0); sh = int(user32.GetSystemMetrics(1) or 0)
                if not (0 <= x1 < x2 <= sw and 0 <= y1 < y2 <= sh):
                    if self.notify_cb:
                        self.notify_cb(self._tr("reselect_title"), self._tr("reselect_body"))
                    self.state_cb(False)
                    return

                merge_mode = bool(incremental or single_region)
                session_dir, mk_file_prefix = self._resolve_session_dir(get_account_paths().captures_makeup_dir, merge_mode)
                session_name = session_dir.name
                if self.session_start_cb:
                    try:
                        self.session_start_cb(session_dir, merge_mode)
                    except TypeError:
                        self.session_start_cb(session_dir)
                self.progress_cb(2.0, self._tr("mk_prep_single" if single_region else "mk_prep_all"))

                time.sleep(0.18)
                focus_window_at(sx, sy)
                self._click_at(x1 + int(w_box * 0.55), y1 + int(h_box * 0.03))
                time.sleep(0.15)

                self._monitor_active = True
                watcher = threading.Thread(target=self._mouse_takeover_watcher, daemon=True)
                watcher.start()

                finder = self.icon_finder
                debug_lines: list[str] = []

                def _dbg(msg: str) -> None:
                    debug_lines.append(f"[{time.time() - t_start:5.2f}s] {msg}")

                def _flush_dbg() -> None:
                    try:
                        (session_dir / "makeup_debug.log").write_text("\n".join(debug_lines) + "\n", encoding="utf-8")
                    except Exception:
                        pass

                _dbg(f"bbox={bbox} size={w_box}x{h_box} inc={incremental} single={single_region}")

                if single_region:
                    first_panel = ImageGrab.grab(bbox=bbox, all_screens=True)
                    bcx_s = finder.find_bar_cx(first_panel) if finder.available() else int(w_box * 0.105)
                    sx = x1 + min(w_box - 24, int(bcx_s + (w_box - bcx_s) * 0.65))
                    sub_dir = session_dir / f"单区妆容_{time.strftime('%H%M%S')}"
                    futs_single: list[concurrent.futures.Future] = []
                    self.progress_cb(15.0, self._tr("mk_single_running"))
                    self.status_cb(self._tr("mk_single_status"))
                    pages_s = self._capture_one_category(
                        io_pool, futs_single, sub_dir, "当前妆容区域", bbox, sx, sy,
                        scroll_steps, scroll_delta, step_interval, scroll_delay,
                        max_scrolls, same_stop, diff_thr, first_img=first_panel,
                        page_check_cb=page_check_cb, file_prefix=mk_file_prefix, canonical_cat="",
                    )
                    interrupted = self._finish_capture_phase()
                    futures.extend(futs_single)
                    total_saved += pages_s
                    cat_count = 1
                    _dbg(f"SINGLE_MK pages={pages_s} dir={sub_dir.name}")
                    for f in futs_single:
                        f.result()
                    if not interrupted and page_check_cb is None and self.category_done_cb and any(sub_dir.glob("*.png")):
                        self.category_done_cb(sub_dir, "", 1, 1)
                else:

                    def _detect_bottom_divider_for_makeup(panel_img: Image.Image, bar_cx: int, parent_y: int) -> int:
                        """在妆容父图标下方定位妆容子栏与底部肤色/能力图标之间的水平金色分隔线。"""
                        w_i, h_i = panel_img.size
                        arr = np.asarray(panel_img.convert("RGB"), dtype=np.float32)
                        half_w = max(24, int(w_i * 0.065))
                        xa = max(0, bar_cx - half_w)
                        xb = min(w_i, bar_cx + half_w)
                        ya = max(parent_y + int(h_i * 0.16), int(h_i * 0.580))
                        yb = int(h_i * 0.870)
                        if yb > ya + 10 and xb > xa + 6:
                            strip = arr[ya:yb, xa:xb, :]
                            p30 = np.percentile(strip.mean(axis=2), 30, axis=1)
                            if float(p30.max()) > 130.0:
                                return ya + int(np.argmax(p30))
                        return int(h_i * 0.815)

                    def _check_makeup_expanded(panel_img: Image.Image) -> tuple[bool, int, int]:
                        """
                        严格校验当前左侧栏是否真正处于「妆容已展开」状态（杜绝把衣服主栏误认为妆容子栏）：
                        返回 (is_expanded, bar_cx, parent_y)
                        """
                        bcx = finder.find_bar_cx(panel_img) if finder.available() else int(w_box * 0.105)
                        main_hits = finder.scan_main_icons(panel_img, bcx) if finder.available() else {}
                        cloth_mid = sum(
                            1 for nm in ("上衣", "下装", "袜子", "鞋子")
                            if nm in main_hits and main_hits[nm][1] >= 0.72 and int(h_box * 0.14) <= main_hits[nm][0] <= int(h_box * 0.72)
                        )
                        acc_vis = finder.scan_acc_icons(panel_img, bcx, int(h_box * 0.24), int(h_box * 0.76)) if finder.available() else []
                        acc_strong = sum(1 for _, _, _, sc in acc_vis if sc >= 0.68)
                        mk_x, mk_y, mk_sc = finder.find_makeup_main_icon(panel_img, bcx)
                        sub_vis = finder.scan_makeup_sub_icons(panel_img, bcx, int(h_box * 0.18), int(h_box * 0.88)) if finder.available() else []
                        sub_strong = sum(1 for _, _, _, sc in sub_vis if sc >= 0.60)
                        _dbg(
                            f"check_exp: bcx={bcx} cloth_mid={cloth_mid} acc_strong={acc_strong} "
                            f"mk=({mk_x},{mk_y},sc={mk_sc:.3f}) sub_strong={sub_strong}"
                        )

                        if cloth_mid >= 2 or acc_strong >= 2:
                            return False, bcx, mk_y
                        if mk_sc >= 0.68 and mk_y < int(h_box * 0.56):
                            return True, mk_x, mk_y
                        if sub_strong >= 2:
                            parent_y_est = mk_y if (mk_sc >= 0.65 and mk_y < int(h_box * 0.56)) else int(h_box * 0.22)
                            return True, mk_x if mk_sc >= 0.65 else bcx, parent_y_est
                        return False, bcx, mk_y

                    def _ensure_makeup_expanded() -> tuple[Image.Image | None, int, int]:
                        """确保进入并展开「妆容」子栏（已展开则直接复用，未展开则精准定位粉饼+口红图标展开）。"""
                        cur_p = ImageGrab.grab(bbox=bbox, all_screens=True)
                        ok, bcx0, py0 = _check_makeup_expanded(cur_p)
                        if ok:
                            return cur_p, bcx0, py0

                        for attempt in range(4):
                            if self.stop_event.is_set():
                                return None, bcx0, int(h_box * 0.22)
                            cur_p = ImageGrab.grab(bbox=bbox, all_screens=True)
                            ok, bcx_c, py_c = _check_makeup_expanded(cur_p)
                            if ok:
                                return cur_p, bcx_c, py_c

                            mk_x, mk_y, mk_sc = finder.find_makeup_main_icon(cur_p, bcx_c)
                            if mk_sc < 0.70:
                                self.status_cb(self._tr("mk_find_icon"))
                                self._scroll_smooth(x1 + bcx_c, y1 + int(h_box * 0.50), steps=8, delta_per_step=-120, interval=0.010)
                                if self._sleep_interruptible(0.28):
                                    return None, bcx_c, int(h_box * 0.22)
                                cur_p = ImageGrab.grab(bbox=bbox, all_screens=True)
                                bcx_c = finder.find_bar_cx(cur_p) if finder.available() else bcx_c
                                mk_x, mk_y, mk_sc = finder.find_makeup_main_icon(cur_p, bcx_c)

                            click_x = x1 + (mk_x if mk_sc >= 0.66 else bcx_c)
                            click_y = y1 + (mk_y if mk_sc >= 0.66 else int(h_box * 0.772))
                            # 若已选中妆容但仍折叠在底部（出现 v 箭头），交替尝试点正下方 v 箭头展开
                            if attempt in (1, 3) and mk_y > int(h_box * 0.56):
                                click_y = y1 + min(int(h_box * 0.84), mk_y + int(h_box * 0.044))

                            _dbg(f"expand_attempt={attempt + 1} click=({click_x - x1},{click_y - y1}) mk_sc={mk_sc:.3f}")
                            self.status_cb(self._tr("mk_expand_try", n=attempt + 1))
                            self._click_at(click_x, click_y)
                            settled_p = self._wait_page_settled(bbox, min_wait=click_delay + 0.12, max_wait=0.95)
                            if self.stop_event.is_set():
                                return None, bcx_c, int(h_box * 0.22)
                            ok2, bcx2, py2 = _check_makeup_expanded(settled_p)
                            if ok2:
                                return settled_p, bcx2, py2
                        return None, bcx0, int(h_box * 0.22)

                    mk_panel, bar_cx_mk, parent_y = _ensure_makeup_expanded()
                    if mk_panel is None and not self.stop_event.is_set():
                        _dbg("ensure_expanded FAILED")
                        if self.notify_cb:
                            self.notify_cb(self._tr("mk_fail_title"), self._tr("mk_fail_body"))
                    elif mk_panel is not None and not self.stop_event.is_set():
                        def _compute_bounds(p_img: Image.Image, bcx_val: int, py_val: int) -> tuple[int, int, int, int, tuple[int, int, int, int]]:
                            nonlocal sx
                            sx = x1 + min(w_box - 24, int(bcx_val + (w_box - bcx_val) * 0.65))
                            dv = _detect_bottom_divider_for_makeup(p_img, bcx_val, py_val)
                            st = max(int(h_box * 0.22), py_val + int(h_box * 0.060))
                            sb = max(st + int(h_box * 0.22), dv - int(h_box * 0.016))
                            sm = y1 + (st + sb) // 2
                            shw = max(28, int(w_box * 0.075))
                            srel = (
                                max(0, bcx_val - shw), st,
                                min(w_box, bcx_val + shw), max(st + 20, sb),
                            )
                            _dbg(f"bounds: bcx={bcx_val} parent_y={py_val} div_y={dv} sub=[{st},{sb}] sx_rel={sx - x1}")
                            return dv, st, sb, sm, srel

                        bar_x_mk = x1 + bar_cx_mk
                        div_y, sub_top, sub_bot, sub_mid_y, sub_bar_rel = _compute_bounds(mk_panel, bar_cx_mk, parent_y)
                        safe_top_y = sub_top + int(h_box * 0.012)
                        safe_bot_y = div_y - int(h_box * 0.028)
                        hard_bot_y = div_y - int(h_box * 0.014)

                        def _refresh_mk_bounds(p_img: Image.Image, bcx_val: int, py_val: int) -> None:
                            nonlocal bar_cx_mk, bar_x_mk, parent_y, div_y, sub_top, sub_bot, sub_mid_y, sub_bar_rel, safe_top_y, safe_bot_y, hard_bot_y
                            bar_cx_mk = bcx_val
                            bar_x_mk = x1 + bcx_val
                            parent_y = py_val
                            div_y, sub_top, sub_bot, sub_mid_y, sub_bar_rel = _compute_bounds(p_img, bcx_val, py_val)
                            safe_top_y = sub_top + int(h_box * 0.012)
                            safe_bot_y = div_y - int(h_box * 0.028)
                            hard_bot_y = div_y - int(h_box * 0.014)

                        def _find_and_click_makeup_sub(
                            target_idx: int, target_name: str, allow_heal: bool = True
                        ) -> Image.Image | None:
                            """
                            与饰品 16 子区完全同源的模板精准导航（多尺度 + 防横跳 + 邻近插值兜底）：
                            严格锁定并点击目标妆容子图标（底妆/眉妆/睫毛/美瞳/唇妆），自动跳过全妆与肤色，绝不漏录底妆！
                            """
                            at_top = False
                            at_bottom = False
                            target_y: int | None = None
                            last_dir = 0
                            reversals = 0
                            cur_img = ImageGrab.grab(bbox=bbox, all_screens=True)

                            for attempt in range(10):
                                if self.stop_event.is_set():
                                    return None
                                vis = finder.scan_makeup_sub_icons(cur_img, bar_cx_mk, sub_top - 8, div_y + 10)
                                _dbg(
                                    f"find[{target_name}] a={attempt} vis="
                                    + str([(n, y, round(sc, 2)) for _, n, y, sc in vis])
                                )
                                if not vis:
                                    if allow_heal:
                                        healed_p, bcx_h, py_h = _ensure_makeup_expanded()
                                        if healed_p is not None:
                                            _refresh_mk_bounds(healed_p, bcx_h, py_h)
                                            return _find_and_click_makeup_sub(target_idx, target_name, allow_heal=False)
                                    return None

                                hit = next(((y, sc) for k, _n, y, sc in vis if k == target_idx), None)
                                if hit is not None:
                                    ty, _sc = hit
                                    if ty < safe_top_y and not at_top:
                                        before_b = cur_img.crop(sub_bar_rel)
                                        self._scroll_smooth(bar_x_mk, sub_mid_y, steps=3, delta_per_step=120, interval=0.008)
                                        cur_img = self._wait_region_settled(bbox, sub_bar_rel, min_wait=0.12, max_wait=0.36)
                                        if frame_diff(before_b, cur_img.crop(sub_bar_rel)) < 0.7:
                                            at_top = True
                                        continue
                                    if ty > safe_bot_y and not at_bottom:
                                        before_b = cur_img.crop(sub_bar_rel)
                                        self._scroll_smooth(bar_x_mk, sub_mid_y, steps=3, delta_per_step=-120, interval=0.008)
                                        cur_img = self._wait_region_settled(bbox, sub_bar_rel, min_wait=0.12, max_wait=0.36)
                                        if frame_diff(before_b, cur_img.crop(sub_bar_rel)) < 0.7:
                                            at_bottom = True
                                        continue
                                    target_y = max(sub_top + 6, min(ty, hard_bot_y))
                                    break

                                est_y = self._estimate_missing_sub_y(vis, target_idx, sub_top + 4, hard_bot_y, h_box, allow_extrap=False)
                                if est_y is not None:
                                    _dbg(f"mk_interp[{target_name}] target_y={est_y}")
                                    target_y = est_y
                                    break

                                strong_idxs = [k for k, _n, _y, sc in vis if sc >= 0.62]
                                if strong_idxs and min(strong_idxs) > target_idx:
                                    want_dir = 1
                                elif strong_idxs and max(strong_idxs) < target_idx:
                                    want_dir = -1
                                else:
                                    want_dir = -1 if not at_bottom else 1

                                if last_dir != 0 and want_dir != last_dir:
                                    reversals += 1
                                    if reversals >= 2:
                                        est_ex = self._estimate_missing_sub_y(vis, target_idx, sub_top + 4, hard_bot_y, h_box, allow_extrap=True)
                                        _dbg(f"mk_osc_stop[{target_name}] est_y={est_ex}")
                                        if est_ex is not None:
                                            target_y = est_ex
                                        break
                                last_dir = want_dir

                                if want_dir > 0:
                                    if at_top:
                                        break
                                    at_bottom = False
                                    before_b = cur_img.crop(sub_bar_rel)
                                    self._scroll_smooth(bar_x_mk, sub_mid_y, steps=3, delta_per_step=120, interval=0.008)
                                    cur_img = self._wait_region_settled(bbox, sub_bar_rel, min_wait=0.12, max_wait=0.36)
                                    if frame_diff(before_b, cur_img.crop(sub_bar_rel)) < 0.7:
                                        at_top = True
                                else:
                                    if at_bottom:
                                        break
                                    at_top = False
                                    before_b = cur_img.crop(sub_bar_rel)
                                    self._scroll_smooth(bar_x_mk, sub_mid_y, steps=3, delta_per_step=-120, interval=0.008)
                                    cur_img = self._wait_region_settled(bbox, sub_bar_rel, min_wait=0.12, max_wait=0.36)
                                    if frame_diff(before_b, cur_img.crop(sub_bar_rel)) < 0.7:
                                        at_bottom = True

                            if target_y is None or self.stop_event.is_set():
                                _dbg(f"find[{target_name}] FAILED target_y=None")
                                return None

                            _dbg(f"click[{target_name}] at ({bar_cx_mk}, {target_y})")
                            self._click_at(bar_x_mk, y1 + target_y)
                            settled = self._wait_page_settled(bbox, min_wait=click_delay, max_wait=0.85)
                            if self.stop_event.is_set():
                                return None

                            in_makeup = finder.is_makeup_sidebar_visible(settled, bar_cx_mk)
                            if not in_makeup:
                                _dbg(f"click[{target_name}] drifted out of makeup sidebar")
                                if allow_heal:
                                    healed_p, bcx_h, py_h = _ensure_makeup_expanded()
                                    if healed_p is not None:
                                        _refresh_mk_bounds(healed_p, bcx_h, py_h)
                                        return _find_and_click_makeup_sub(target_idx, target_name, allow_heal=False)
                                return None

                            sel_sub = finder.detect_selected_makeup_sub(settled, bar_cx_mk)
                            if sel_sub in ("全妆", "肤色"):
                                _dbg(f"click[{target_name}] landed on {sel_sub}, retrying once")
                                if allow_heal:
                                    return _find_and_click_makeup_sub(target_idx, target_name, allow_heal=False)
                                return None

                            return settled

                        # 严格按「底妆 → 眉妆 → 睫毛 → 美瞳 → 唇妆」5 大单品顺序精准模板定位并录入
                        mk_skipped_cats: list[str] = []
                        for target_name in MAKEUP_TARGET_ORDER:
                            if self.stop_event.is_set():
                                break
                            if target_name not in finder.makeup_sub_names:
                                continue
                            target_idx = finder.makeup_sub_names.index(target_name)
                            mk_disp = self._cat_disp(f"妆容/{target_name}")
                            pct = min(92.0, 10.0 + (cat_count / 5.0) * 82.0)
                            self.progress_cb(pct, self._tr("cap_cat_prog", cat=mk_disp, cur=cat_count + 1, total=5))
                            self.status_cb(self._tr("cap_locate_icon", cat=mk_disp))

                            settled_img = _find_and_click_makeup_sub(target_idx, target_name)
                            if settled_img is None or self.stop_event.is_set():
                                if not self.stop_event.is_set():
                                    mk_skipped_cats.append(f"妆容/{target_name}")
                                continue

                            sub_dir = session_dir / target_name
                            futs_s: list[concurrent.futures.Future] = []
                            pages = self._capture_one_category(
                                io_pool, futs_s, sub_dir, f"妆容/{target_name}", bbox, sx, sy,
                                scroll_steps, scroll_delta, step_interval, scroll_delay,
                                max_scrolls, same_stop, diff_thr, first_img=settled_img,
                                page_check_cb=page_check_cb, file_prefix=mk_file_prefix, canonical_cat=target_name,
                            )
                            futures.extend(futs_s)
                            total_saved += pages
                            cat_count += 1
                            _dbg(f"CAPTURED [{target_name}] pages={pages}")
                            if target_name == MAKEUP_TARGET_ORDER[-1]:
                                interrupted = self._finish_capture_phase()
                            for f in futs_s:
                                f.result()
                            if page_check_cb is None and self.category_done_cb and any(sub_dir.glob("*.png")):
                                self.category_done_cb(sub_dir, target_name, cat_count, 5)

                if interrupted is None:
                    interrupted = self._finish_capture_phase()
                _flush_dbg()
                for fut in futures:
                    fut.result()

                actual_dirs = [d for d in session_dir.iterdir() if d.is_dir() and any(d.glob("*.png"))]
                cat_count = len(actual_dirs)
                elapsed = time.time() - t_start
                msg = (
                    self._tr("mk_interrupted_msg", cats=cat_count, pages=total_saved, secs=f"{elapsed:.0f}")
                    if interrupted
                    else self._tr("mk_done_msg", secs=f"{elapsed:.0f}", cats=cat_count, pages=total_saved)
                )
                if not interrupted and total_saved > 0:
                    self._cleanup_old_sessions(get_account_paths().captures_makeup_dir, keep_count=2)
                self.progress_cb(96.0 if not interrupted else min(90.0, pct), msg)
                if self.finish_cb:
                    self.finish_cb(interrupted, cat_count, total_saved, msg)
            except Exception as e:
                self._monitor_active = False
                mk_err = self._tr("mk_error_msg", err=e)
                self.progress_cb(0.0, mk_err)
                if self.finish_cb:
                    self.finish_cb(True, cat_count, total_saved, mk_err)
            finally:
                self._monitor_active = False
                try:
                    _flush_dbg()
                except Exception:
                    pass
                io_pool.shutdown(wait=False)
                self.state_cb(False)

        self.thread = threading.Thread(target=job, daemon=True)
        self.thread.start()
