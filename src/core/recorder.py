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
from typing import Any, Callable

import numpy as np
from PIL import Image, ImageGrab

from .accounts import get_account_paths
from .i18n import SUPPORTED_LANGS, get_active_ui_lang, get_item_locale_manager, normalize_lang_code, t_ui
from .overrides import CLOTH_SECTIONS_ORDER, MAKEUP_SECTIONS_ORDER
from .paths import CONFIG_PATH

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


CONFIG_VERSION = 8

DEFAULT_CONFIG = {
    "config_version": CONFIG_VERSION,
    "scroll_area": [1650, 110, 2550, 1580],
    "grid": {"cols": 3, "rows": 5},
    "scroll_steps": 6,
    "scroll_delta_per_step": -120,
    "scroll_step_interval": 0.005,
    "scroll_delay": 0.10,
    "max_scrolls_per_category": 96,
    "same_frame_stop_count": 2,
    "diff_threshold": 1.0,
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
        for k in ("scroll_steps", "scroll_step_interval", "scroll_delay", "same_frame_stop_count", "diff_threshold", "grid"):
            cfg[k] = DEFAULT_CONFIG[k]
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
    """同时计算全网格平均帧差与 3×5 分块最大帧差，防止 UE5 淡入/重影废帧落盘。"""
    a = np.asarray(img_a.resize((150, 200)), dtype=np.float32)
    b = np.asarray(img_b.resize((150, 200)), dtype=np.float32)
    diff = np.abs(a - b).mean(axis=2)
    overall = float(diff.mean())
    blocks = diff.reshape(5, 40, 3, 50).mean(axis=(1, 3))
    return overall, float(blocks.max())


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


def _ball_tr(lang: str, key: str, **params: object) -> str:
    """Single source of truth lookup in src/ui/i18n/*.json under ball_cap.*."""
    return t_ui(f"ball_cap.{key}", lang=normalize_lang_code(lang, "en"), **params)


def translate_category_display(cat_name: str, lang: str | None = None) -> str:
    """仅用于 UI 显示层的分区名四语映射，绝不改变内部目录名/匹配键。"""
    norm_lang = normalize_lang_code(lang or get_active_ui_lang(), "en")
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
    return get_item_locale_manager().category_name(lookup_key, norm_lang)


def short_section_display(section_key: str, lang: str | None = None) -> str:
    """单区分区简短显示名（如「饰品/颈饰」->「颈饰」/「頸飾」/「Neckwear」/「首飾り」）。"""
    norm_lang = normalize_lang_code(lang or get_active_ui_lang(), "en")
    raw = str(section_key or "").strip()
    if not raw:
        return ""
    if norm_lang == "zh":
        if raw.startswith("饰品/"):
            return raw.split("/", 1)[1]
        if raw.startswith("妆容/"):
            return raw.split("/", 1)[1]
        return raw
    lookup = raw.split("/", 1)[1] if raw.startswith("妆容/") else raw
    return get_item_locale_manager().category_name(lookup, norm_lang)


class _ModeConfirmDialog(tk.Toplevel):
    """模式切换确认弹窗：直接提供「取消」与「我已知晓，不再提示」按钮。"""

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


class CaptureConfirmDialog(tk.Toplevel):
    """开录前分区确认弹窗：展示自动识别出的分区，支持下拉框切换 28 个单区，点确认才开始滚动。"""

    def __init__(
        self,
        master: tk.Tk,
        on_confirm: Callable[..., None],
        on_cancel: Callable[[], None],
        detected_section: str = "",
        detected_ok: bool = False,
        guess_section: str = "",
        lang: str = "zh",
        incremental: bool = False,
    ) -> None:
        super().__init__(master)
        pal = _ACTIVE_OVERLAY_THEME
        self._pal = pal
        self.lang = normalize_lang_code(lang, "en")
        self.on_confirm = on_confirm
        self.on_cancel = on_cancel
        self._detected_ok = bool(detected_ok and detected_section)
        self._detected_key = str(detected_section or "").strip() if self._detected_ok else ""
        self._guess_key = str(guess_section or "").strip()
        self._selected_key = self._detected_key
        # 默认绝不猜「品质」：更新录入默认获取时间，全新录入默认其他/不确定，必须用户明确点选「品质」才启用序列对齐
        self._sort_mode = "time" if incremental else "other"
        self._sort_btns: dict[str, tk.Button] = {}
        self._dropdown_win: tk.Toplevel | None = None

        self.overrideredirect(True)
        self.attributes("-topmost", True)
        self.configure(bg=pal["bg"], highlightbackground=pal["border"], highlightthickness=2)

        hdr = tk.Frame(self, bg=pal["header_bg"])
        hdr.pack(fill="x")
        hdr_lbl = tk.Label(
            hdr,
            text=_ball_tr(self.lang, "confirm_section_title"),
            font=("Microsoft YaHei UI", 10, "bold"),
            fg=pal["accent"],
            bg=pal["header_bg"],
            anchor="w",
            padx=16,
            pady=9,
        )
        hdr_lbl.pack(side="left", fill="x", expand=True)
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

        body = tk.Frame(self, bg=pal["bg"])
        body.pack(fill="x", padx=22, pady=(16, 12))

        self._prompt_lbl = tk.Label(
            body,
            text="",
            font=("Microsoft YaHei UI", 10, "bold"),
            fg=pal["text"],
            bg=pal["bg"],
            justify="center",
            wraplength=370,
        )
        self._prompt_lbl.pack(fill="x", pady=(0, 12))

        sel_row = tk.Frame(body, bg=pal["bg"])
        sel_row.pack(fill="x", pady=(0, 10))
        sel_cap = tk.Label(
            sel_row,
            text=_ball_tr(self.lang, "confirm_section_label"),
            font=("Microsoft YaHei UI", 9),
            fg=pal["muted"],
            bg=pal["bg"],
            anchor="w",
        )
        sel_cap.pack(side="left", padx=(0, 10))

        self._dd_box = tk.Frame(
            sel_row,
            bg=pal["btn_sec_bg"],
            highlightbackground=pal["accent"],
            highlightthickness=1,
            cursor="hand2",
        )
        self._dd_box.pack(side="left", fill="x", expand=True)

        self._dd_val_lbl = tk.Label(
            self._dd_box,
            text="",
            font=("Microsoft YaHei UI", 9, "bold"),
            fg=pal["text"],
            bg=pal["btn_sec_bg"],
            anchor="w",
            padx=10,
            pady=6,
            cursor="hand2",
        )
        self._dd_val_lbl.pack(side="left", fill="x", expand=True)

        self._dd_arrow_lbl = tk.Label(
            self._dd_box,
            text="▾",
            font=("Microsoft YaHei UI", 10, "bold"),
            fg=pal["accent"],
            bg=pal["btn_sec_bg"],
            padx=10,
            pady=6,
            cursor="hand2",
        )
        self._dd_arrow_lbl.pack(side="right")

        for w in (self._dd_box, self._dd_val_lbl, self._dd_arrow_lbl):
            w.bind("<Button-1>", self._toggle_dropdown)

        # 游戏排序方式确认行（v1.3.1：仅明确选「品质」时启用序列对齐，不猜）
        sort_row = tk.Frame(body, bg=pal["bg"])
        sort_row.pack(fill="x", pady=(0, 6))
        sort_cap = tk.Label(
            sort_row,
            text=_ball_tr(self.lang, "confirm_sort_label"),
            font=("Microsoft YaHei UI", 9),
            fg=pal["muted"],
            bg=pal["bg"],
            anchor="w",
        )
        sort_cap.pack(side="left", padx=(0, 10))
        sort_btn_box = tk.Frame(sort_row, bg=pal["bg"])
        sort_btn_box.pack(side="left", fill="x", expand=True)
        for idx_s, (s_val, s_key) in enumerate(
            (("quality", "sort_quality"), ("time", "sort_time"), ("other", "sort_other"))
        ):
            sb = tk.Button(
                sort_btn_box,
                text=_ball_tr(self.lang, s_key),
                font=("Microsoft YaHei UI", 8),
                relief="flat",
                cursor="hand2",
                padx=8,
                pady=4,
                command=lambda _v=s_val: self._select_sort_mode(_v),
            )
            sb.pack(side="left", expand=True, fill="x", padx=(0 if idx_s == 0 else 4, 0))
            self._sort_btns[s_val] = sb

        sort_hint_lbl = tk.Label(
            body,
            text=_ball_tr(self.lang, "confirm_sort_hint"),
            font=("Microsoft YaHei UI", 8),
            fg=pal["muted"],
            bg=pal["bg"],
            justify="center",
            wraplength=370,
        )
        sort_hint_lbl.pack(fill="x", pady=(0, 6))

        hint_lbl = tk.Label(
            body,
            text=_ball_tr(self.lang, "confirm_section_hint"),
            font=("Microsoft YaHei UI", 8),
            fg=pal["muted"],
            bg=pal["bg"],
            justify="center",
            wraplength=370,
        )
        hint_lbl.pack(fill="x")

        for bg_w in (hdr, hdr_lbl, body, self._prompt_lbl, sel_row, sel_cap, sort_row, sort_cap, sort_hint_lbl, hint_lbl):
            bg_w.bind("<Button-1>", lambda _e: self._close_dropdown())

        btn_row = tk.Frame(self, bg=pal["bg"])
        btn_row.pack(fill="x", padx=22, pady=(2, 18))

        self._ok_btn = tk.Button(
            btn_row,
            text=_ball_tr(self.lang, "confirm_start_ok"),
            font=("Microsoft YaHei UI", 10, "bold"),
            bg=pal["accent"],
            fg="#FFFFFF",
            activebackground=pal["accent_hover"],
            activeforeground="#FFFFFF",
            disabledforeground=pal["muted"],
            relief="flat",
            cursor="hand2",
            padx=20,
            pady=7,
            command=self._do_confirm,
        )
        self._ok_btn.pack(side="left", expand=True, fill="x", padx=(0, 8))

        tk.Button(
            btn_row,
            text=_ball_tr(self.lang, "confirm_cancel"),
            font=("Microsoft YaHei UI", 10),
            bg=pal["btn_sec_bg"],
            fg=pal["btn_sec_fg"],
            activebackground=pal["btn_sec_hover"],
            activeforeground=pal["btn_sec_fg"],
            relief="flat",
            cursor="hand2",
            padx=20,
            pady=7,
            command=self._do_cancel,
        ).pack(side="right", expand=True, fill="x", padx=(8, 0))

        self._refresh_view()

        self.update_idletasks()
        req_w = max(self.winfo_reqwidth(), 420)
        req_h = self.winfo_reqheight()
        sw = master.winfo_screenwidth()
        sh = master.winfo_screenheight()
        self.geometry(f"{req_w}x{req_h}+{(sw - req_w) // 2}+{(sh - req_h) // 2}")

        self.bind("<Return>", self._on_return_key)
        self.bind("<Escape>", self._on_escape_key)
        self.lift()
        self.focus_force()

    def _select_sort_mode(self, mode: str) -> None:
        self._sort_mode = mode if mode in ("quality", "time", "other") else "other"
        self._close_dropdown()
        self._refresh_sort_buttons()

    def _refresh_sort_buttons(self) -> None:
        pal = self._pal
        for s_val, sb in self._sort_btns.items():
            is_sel = s_val == self._sort_mode
            sb.configure(
                bg=pal["accent"] if is_sel else pal["btn_sec_bg"],
                fg="#FFFFFF" if is_sel else pal["btn_sec_fg"],
                activebackground=pal["accent_hover"] if is_sel else pal["btn_sec_hover"],
                activeforeground="#FFFFFF" if is_sel else pal["btn_sec_fg"],
                font=("Microsoft YaHei UI", 8, "bold" if is_sel else "normal"),
            )

    def _refresh_view(self) -> None:
        pal = self._pal
        self._refresh_sort_buttons()
        if self._selected_key:
            disp = short_section_display(self._selected_key, self.lang)
            if self._detected_ok and self._selected_key == self._detected_key:
                prompt = _ball_tr(self.lang, "confirm_detected_prompt", cat=disp)
            else:
                prompt = _ball_tr(self.lang, "confirm_override_prompt", cat=disp)
            self._prompt_lbl.configure(text=prompt, fg=pal["text"])
            self._dd_val_lbl.configure(text=disp, fg=pal["text"])
            self._ok_btn.configure(state="normal", bg=pal["accent"], fg="#FFFFFF", cursor="hand2")
        else:
            if self._guess_key:
                g_disp = short_section_display(self._guess_key, self.lang)
                prompt = _ball_tr(self.lang, "confirm_guess_prompt", cat=g_disp)
            else:
                prompt = _ball_tr(self.lang, "confirm_undetected_prompt")
            self._prompt_lbl.configure(text=prompt, fg=pal["accent"])
            self._dd_val_lbl.configure(text=_ball_tr(self.lang, "confirm_pick_placeholder"), fg=pal["muted"])
            self._ok_btn.configure(state="disabled", bg=pal["btn_sec_bg"], fg=pal["muted"], cursor="arrow")

    def _toggle_dropdown(self, _e=None) -> str:
        if self._dropdown_win is not None and self._dropdown_win.winfo_exists():
            self._close_dropdown()
        else:
            self._open_dropdown()
        return "break"

    def _close_dropdown(self) -> None:
        if self._dropdown_win is not None:
            try:
                if self._dropdown_win.winfo_exists():
                    self._dropdown_win.destroy()
            except Exception:
                pass
            self._dropdown_win = None
        try:
            if self._dd_arrow_lbl.winfo_exists():
                self._dd_arrow_lbl.configure(text="▾")
        except Exception:
            pass

    def _select_section(self, key: str) -> None:
        self._selected_key = str(key or "").strip()
        self._close_dropdown()
        self._refresh_view()

    def _open_dropdown(self) -> None:
        self._close_dropdown()
        pal = self._pal
        pop = tk.Toplevel(self)
        pop.overrideredirect(True)
        pop.attributes("-topmost", True)
        pop.configure(bg=pal["bg"], highlightbackground=pal["border"], highlightthickness=2)
        self._dropdown_win = pop
        self._dd_arrow_lbl.configure(text="▴")

        wrap = tk.Frame(pop, bg=pal["bg"])
        wrap.pack(fill="both", expand=True, padx=10, pady=8)

        cloth_cols = 3 if self.lang == "en" else 4
        mk_cols = 3 if self.lang == "en" else 5

        def _make_group(title_key: str, keys: tuple[str, ...], cols: int, top_pad: int = 0) -> None:
            tk.Label(
                wrap,
                text=_ball_tr(self.lang, title_key),
                font=("Microsoft YaHei UI", 8, "bold"),
                fg=pal["accent"],
                bg=pal["bg"],
                anchor="w",
            ).pack(fill="x", pady=(top_pad, 4))
            grid_f = tk.Frame(wrap, bg=pal["bg"])
            grid_f.pack(fill="x")
            for c_idx in range(cols):
                grid_f.grid_columnconfigure(c_idx, weight=1, uniform=f"grp_{title_key}")
            for i, sec_key in enumerate(keys):
                r, c = divmod(i, cols)
                is_cur = sec_key == self._selected_key
                bg0 = pal["accent"] if is_cur else pal["btn_sec_bg"]
                fg0 = "#FFFFFF" if is_cur else pal["btn_sec_fg"]
                btn = tk.Button(
                    grid_f,
                    text=short_section_display(sec_key, self.lang),
                    font=("Microsoft YaHei UI", 8, "bold" if is_cur else "normal"),
                    bg=bg0,
                    fg=fg0,
                    activebackground=pal["accent_hover"] if is_cur else pal["btn_sec_hover"],
                    activeforeground="#FFFFFF" if is_cur else pal["btn_sec_fg"],
                    relief="flat",
                    cursor="hand2",
                    padx=6,
                    pady=4,
                    command=lambda _k=sec_key: self._select_section(_k),
                )
                btn.grid(row=r, column=c, sticky="ew", padx=2, pady=2)

        _make_group("group_clothes", CLOTH_SECTIONS_ORDER, cloth_cols, top_pad=0)
        tk.Frame(wrap, height=1, bg=pal["border"]).pack(fill="x", pady=(6, 4))
        _make_group("group_makeups", MAKEUP_SECTIONS_ORDER, mk_cols, top_pad=2)

        pop.bind("<Escape>", lambda _e: self._close_dropdown())
        pop.update_idletasks()
        pw = max(pop.winfo_reqwidth(), self._dd_box.winfo_width(), 340)
        ph = pop.winfo_reqheight()
        sw = self.winfo_screenwidth()
        sh = self.winfo_screenheight()
        bx = self._dd_box.winfo_rootx()
        by = self._dd_box.winfo_rooty()
        bh = self._dd_box.winfo_height()
        px = max(8, min(sw - pw - 8, bx))
        py = by + bh + 3
        if py + ph > sh - 8:
            py = max(8, by - ph - 3)
        pop.geometry(f"{pw}x{ph}+{px}+{py}")
        pop.lift()
        try:
            hwnd = pop.winfo_id()
            if hwnd:
                user32.SetWindowPos(hwnd, HWND_TOPMOST, 0, 0, 0, 0, SWP_NOMOVE | SWP_NOSIZE)
        except Exception:
            pass

    def _on_return_key(self, _e=None) -> None:
        if self._dropdown_win is not None and self._dropdown_win.winfo_exists():
            return
        if self._selected_key:
            self._do_confirm()

    def _on_escape_key(self, _e=None) -> None:
        if self._dropdown_win is not None and self._dropdown_win.winfo_exists():
            self._close_dropdown()
            return
        self._do_cancel()

    def _do_confirm(self) -> None:
        if not self._selected_key:
            return
        chosen = self._selected_key
        chosen_sort = self._sort_mode
        self._close_dropdown()
        self.destroy()
        self.update_idletasks()
        try:
            self.on_confirm(chosen, chosen_sort)
        except TypeError:
            self.on_confirm(chosen)

    def _do_cancel(self) -> None:
        self._close_dropdown()
        self.destroy()
        self.update_idletasks()
        self.on_cancel()


class RegionSelectorOverlay:
    """全屏半透明鼠标拖拽框选层：仅需框选右侧卡片列表区域（无需包含左侧栏）。"""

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
        self.win.update_idletasks()
        if self.on_cancel:
            self.on_cancel()


class FloatingBallWindow:
    """
    极简置顶悬浮星（v1.3.0 强制单区统一版）：
    - 面板仅保留 1 个「单区录入」按键（自动识别当前是服装哪一区还是妆容哪一子区）
    - 1 个「打开主页面」按键
    - 下方 1 个「全新录入 ↔ 更新录入」圆球滑块
    """

    BALL_SIZE = 102

    def __init__(
        self,
        master: tk.Tk,
        on_start_record: Callable[[], None],
        on_show_main: Callable[[], None],
        initial_record_mode: str = "full",
        get_skip_inc_tip: Callable[[], bool] | None = None,
        on_record_mode_change: Callable[[str, bool | None], None] | None = None,
        language: str = "zh",
    ) -> None:
        self.master = master
        self.language = language if language in SUPPORTED_LANGS else "en"
        self.on_start_record = on_start_record
        self.on_show_main = on_show_main
        self.get_skip_inc_tip = get_skip_inc_tip or (lambda: False)
        self.on_record_mode_change = on_record_mode_change
        self.record_mode = "incremental" if initial_record_mode == "incremental" else "full"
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

        self.ring = self.canvas.create_oval(3, 3, s - 3, s - 3, fill="#FBCFE8", outline="")
        self.ball = self.canvas.create_oval(
            9, 9, s - 9, s - 9, fill="#F472B6", outline="#FFFFFF", width=2.5
        )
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
            wraplength=192,
            justify="left",
        )
        self._panel_status.pack(padx=12, pady=(7, 5), anchor="w")

        # 唯一合并通栏录入按键：单区录入（自动识别服装/妆容分区）
        self._panel_btn_start = tk.Button(
            self.panel,
            text=_ball_tr(self.language, "single_inc" if self.record_mode == "incremental" else "single_full"),
            font=("Microsoft YaHei UI", 10, "bold"),
            bg=pal["accent"],
            fg="#FFFFFF",
            activebackground=pal["accent_hover"],
            activeforeground="#FFFFFF",
            relief="flat",
            cursor="hand2",
            width=20,
            pady=7,
            command=self.on_start_record,
        )
        self._panel_btn_start.pack(fill="x", padx=12, pady=(2, 5))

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
            width=20,
            pady=6,
            command=self.on_show_main,
        )
        self._panel_btn_main.pack(fill="x", padx=12, pady=(2, 8))

        # 悬浮球底部唯一滑块：全新录入 <-> 更新录入
        self._panel_mode_sep = tk.Frame(self.panel, height=1, bg=pal["border"])
        self._panel_mode_sep.pack(fill="x", padx=12, pady=(0, 7))

        self._panel_mode_lbl = tk.Label(
            self.panel,
            text=_ball_tr(self.language, "mode_only"),
            fg=pal["muted"],
            bg=pal["bg"],
            font=("Microsoft YaHei UI", 8),
            anchor="w",
        )
        self._panel_mode_lbl.pack(fill="x", padx=12, pady=(0, 4))

        self._mode_w = 204
        self._mode_h = 26
        self._mode_canvas = tk.Canvas(
            self.panel,
            width=self._mode_w,
            height=self._mode_h,
            bg=pal["bg"],
            highlightthickness=0,
            cursor="hand2",
        )
        self._mode_canvas.pack(padx=12, pady=(0, 10))
        self._mode_canvas.bind("<Button-1>", self._on_mode_slider_click)
        self._draw_mode_slider()
        self._sync_mode_button_labels()

        # 跟随悬浮星的边录边匹配进度条窗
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
            wraplength=max(140, int(round(192 * sc))),
        )
        self._panel_btn_start.configure(
            bg=pal["accent"], activebackground=pal["accent_hover"],
            font=("Microsoft YaHei UI", f_hdr, "bold"),
            width=max(18, int(round(20 * sc))),
            pady=max(5, int(round(7 * sc))),
        )
        self._panel_btn_main.configure(
            bg=pal["btn_sec_bg"], fg=pal["btn_sec_fg"],
            activebackground=pal["btn_sec_hover"], activeforeground=pal["btn_sec_fg"],
            font=("Microsoft YaHei UI", f_hdr, "bold"),
            width=max(18, int(round(20 * sc))),
            pady=max(4, int(round(6 * sc))),
        )
        self._panel_mode_sep.configure(bg=pal["border"])
        self._panel_mode_lbl.configure(
            fg=pal["muted"], bg=pal["bg"], font=("Microsoft YaHei UI", max(7, int(round(8 * sc))))
        )
        self._mode_w = max(180, int(round(216 * sc)))
        self._mode_h = max(22, int(round(26 * sc)))
        self._mode_canvas.configure(width=self._mode_w, height=self._mode_h, bg=pal["bg"])
        self._draw_mode_slider()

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
                u32 = ctypes.windll.user32
                for w in (self.win, self.panel if self.panel_open else None, self.prog_win if self.prog_visible else None):
                    if w is None:
                        continue
                    hwnd = w.winfo_id()
                    if hwnd:
                        u32.SetWindowPos(hwnd, HWND_TOPMOST, 0, 0, 0, 0, SWP_NOMOVE | SWP_NOSIZE | SWP_NOACTIVATE)
            except Exception:
                pass
        self.win.after(3000, self._keep_topmost)

    def _position_attached(self, win: tk.Toplevel, bx: int, by: int, center_y: bool = False) -> None:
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
        canvas.create_oval(tx0, ty0, tx0 + track_h, ty1, fill=track_fill, outline=track_outline, width=1)
        canvas.create_oval(tx1 - track_h, ty0, tx1, ty1, fill=track_fill, outline=track_outline, width=1)
        canvas.create_rectangle(tx0 + r, ty0, tx1 - r, ty1, fill=track_fill, outline="")
        canvas.create_line(tx0 + r, ty0, tx1 - r, ty0, fill=track_outline)
        canvas.create_line(tx0 + r, ty1, tx1 - r, ty1, fill=track_outline)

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
        self._draw_pill_switch(
            self._mode_canvas,
            _ball_tr(self.language, "full"),
            _ball_tr(self.language, "inc"),
            self.record_mode == "incremental",
        )

    def _sync_mode_button_labels(self) -> None:
        is_inc = self.record_mode == "incremental"
        self._panel_btn_start.configure(
            text=_ball_tr(self.language, "single_inc" if is_inc else "single_full")
        )

    def set_language(self, lang: str) -> None:
        self.language = lang if lang in SUPPORTED_LANGS else "en"
        self.status_var.set(_ball_tr(self.language, "ready"))
        self._panel_btn_main.configure(text=_ball_tr(self.language, "open_main"))
        self._panel_mode_lbl.configure(text=_ball_tr(self.language, "mode_only"))
        if not self.prog_visible:
            self._prog_title_var.set(_ball_tr(self.language, "prep"))
            self._prog_sub_var.set(_ball_tr(self.language, "prog_ready"))
        self._sync_mode_button_labels()
        self._draw_mode_slider()

    def set_record_mode(self, mode: str) -> None:
        self.record_mode = "incremental" if mode == "incremental" else "full"
        self._sync_mode_button_labels()
        self._draw_mode_slider()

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

    def begin_mini_progress(self, gen: int) -> None:
        self._prog_gen = int(gen)
        self._prog_active = True

    def update_mini_progress(
        self, pct: float, title: str, sub: str = "", gen: int | None = None
    ) -> None:
        if gen is not None and (not self._prog_active or int(gen) != self._prog_gen):
            return
        pct_c = max(0.0, min(100.0, float(pct)))
        self._last_prog_pct = pct_c
        self._prog_title_var.set(title)
        self._prog_pct_var.set(f"{int(round(pct_c))}%")
        if sub:
            self._prog_sub_var.set(sub)
        fill_w = int(round(self._bar_w * (pct_c / 100.0)))
        self._bar_canvas.coords(self._bar_fill, 0, 0, fill_w, self._bar_h)
        if not self.prog_visible:
            self.close_panel()
            self._position_prog(self.win.winfo_x(), self.win.winfo_y())
            self.prog_win.deiconify()
            apply_noactivate_topmost(self.prog_win)
            self.prog_visible = True

    def hide_mini_progress(self, gen: int | None = None) -> None:
        if gen is not None and int(gen) != self._prog_gen:
            return
        self._prog_active = False
        self.prog_win.withdraw()
        self.prog_visible = False

    def schedule_hide_mini_progress(self, delay_ms: int = 5000, gen: int | None = None) -> None:
        target_gen = self._prog_gen if gen is None else int(gen)
        self.win.after(delay_ms, lambda: self.hide_mini_progress(gen=target_gen))

    def set_recording_state(self, recording: bool) -> None:
        if recording:
            self.canvas.itemconfig(self.ring, fill="#FECACA")
            self.canvas.itemconfig(self.ball, fill="#F43F5E")
            self.canvas.itemconfig(self.label_top, text=_ball_tr(self.language, "rec_ing"), font=("Microsoft YaHei UI", 12, "bold"))
            self.canvas.itemconfig(self.label_sub, text=_ball_tr(self.language, "rec_stop"), font=("Microsoft YaHei UI", 9, "bold"))
            self._panel_btn_start.configure(state="disabled")
            self._mode_canvas.unbind("<Button-1>")
            self.close_panel()
        else:
            self.canvas.itemconfig(self.ring, fill="#FBCFE8")
            self.canvas.itemconfig(self.ball, fill="#F472B6")
            self.canvas.itemconfig(self.label_top, text="NIKKI", font=("Segoe UI", 13, "bold"))
            self.canvas.itemconfig(self.label_sub, text="++", font=("Segoe UI", 12, "bold"))
            self._panel_btn_start.configure(state="normal")
            self._mode_canvas.bind("<Button-1>", self._on_mode_slider_click)
            self._sync_mode_button_labels()

    def set_probing_state(self, probing: bool) -> None:
        self._panel_btn_start.configure(state="disabled" if probing else "normal")

    def set_status(self, text: str) -> None:
        self.status_var.set(text)

    def show(self) -> None:
        self.win.deiconify()
        apply_noactivate_topmost(self.win, colorkey_rgb=(1, 2, 3))
        self.visible = True

    def hide(self) -> None:
        self.close_panel()
        self.hide_mini_progress()
        self.win.withdraw()
        self.visible = False


class CaptureController:
    """
    强制单区自动识区录入控制器（v1.3.0）：
    - 彻底取消全局录入与侧边栏自动导航，绝不触碰/滑动游戏左侧栏；
    - 开录前自动截取首屏，通过服装 + 妆容双库视觉投票锁定当前具体分区（若指定了预期分区则一次性核对）；
    - 更新录入在开启鼠标接管监听前先完成预热，异常绝不静默吞掉，过冲回滚命中已有件立即跳出全部循环；
    - 滚动结束立即解除鼠标接管监听，收尾阶段动鼠标绝不误判中断。
    """

    def __init__(
        self,
        progress_cb: Callable[[float, str], None],
        status_cb: Callable[[str], None],
        state_cb: Callable[[bool], None],
        notify_cb: Callable[[str, str], None] | None = None,
        finish_cb: Callable[[bool, str, str, int, str], None] | None = None,
        session_start_cb: Callable[[Path, str, str, bool], None] | None = None,
        category_done_cb: Callable[[Path, str, str], None] | None = None,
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
        w_box = max(240, bbox[2] - bbox[0])
        h_box = max(320, bbox[3] - bbox[1])
        cw_est = w_box * 0.24
        row_pitch_est = max(40.0, cw_est * 1.15)
        grid_h = h_box * 0.79
        visible_rows = max(2.2, grid_h / row_pitch_est)
        target_advance_rows = max(1.0, visible_rows * 0.50)
        target_advance_px = min(grid_h * 0.58, target_advance_rows * row_pitch_est)
        initial_steps = max(2, min(8, int(round(min(base_steps, 7) * (target_advance_rows / 3.2)))))
        return initial_steps, float(target_advance_px), float(grid_h)

    @staticmethod
    def _extract_page_card_vecs(img: Image.Image) -> list[np.ndarray]:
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
        end = time.time() + seconds
        while time.time() < end:
            if self.stop_event.is_set():
                return True
            time.sleep(0.02)
        return self.stop_event.is_set()

    def _finish_capture_phase(self) -> bool:
        """原子结束录入监听阶段：锁内关闭 _monitor_active 并快照是否被中断，此后动鼠标绝不判中断。"""
        with self._cursor_lock:
            self._monitor_active = False
            return bool(self.user_interrupted or self.stop_event.is_set())

    def _mouse_takeover_watcher(self) -> None:
        """监听用户主动移动鼠标接管屏幕（偏移超过 48px 或按 F8 立即中断录入）。"""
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

    def _grab_crisp_page(
        self,
        bbox: tuple[int, int, int, int],
        grid_rel: tuple[int, int, int, int],
        min_wait: float = 0.10,
        max_wait: float = 0.62,
    ) -> Image.Image:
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
            prev, prev_g = cur, cur_g
        return prev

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
    ) -> tuple[int, Exception | None]:
        """单区滚动截屏循环：返回 (总截屏页数, 增量匹配器致命异常或 None)。"""
        cat_dir.mkdir(parents=True, exist_ok=True)
        self._set_cursor(sx, sy)
        prev_grid = None
        unchanged = 0
        page = 0
        fatal_cb_err: Exception | None = None
        w_box = bbox[2] - bbox[0]
        h_box = bbox[3] - bbox[1]
        grid_rel = (int(w_box * 0.08), int(h_box * 0.08), int(w_box * 0.94), int(h_box * 0.87))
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
            nonlocal page, fatal_cb_err
            page += 1
            save_path = cat_dir / f"{file_prefix}_{page:03d}.png"
            if page_check_cb is not None:
                _save_png_fast(frame_img, save_path)
                self.status_cb(self._tr("cap_inc_match_page", cat=cat_disp, page=page))
                pct_est = min(88.0, 15.0 + page * 6.0)
                self.progress_cb(pct_est, self._tr("cap_inc_match_page", cat=cat_disp, page=page))
                try:
                    hit_owned = bool(page_check_cb(frame_img, cat_key, page, save_path))
                except Exception as exc:
                    # 匹配器异常绝不静默吞掉：立即中止录屏并向上报错
                    fatal_cb_err = exc
                    self.stop_event.set()
                    return True
                if hit_owned:
                    self.status_cb(self._tr("cap_inc_hit_owned", cat=cat_disp))
                    return True
            else:
                futures.append(io_pool.submit(_save_png_fast, frame_img, save_path))
                pct_est = min(88.0, 15.0 + page * 2.5)
                self.progress_cb(pct_est, self._tr("cap_capturing_page", cat=cat_disp, page=page))
            return False

        for step_idx in range(max_scrolls):
            if self.stop_event.is_set():
                break
            if step_idx == 0 and first_img is not None:
                img = first_img
            else:
                img = self._grab_crisp_page(bbox, grid_rel, min_wait=scroll_delay, max_wait=0.62)
                if self.stop_event.is_set():
                    break
            cur_grid = img.crop(grid_rel)
            is_new_page = False
            hit_existing_stop = False

            if prev_grid is not None:
                if frame_diff(prev_grid, cur_grid) < diff_thr:
                    unchanged += 1
                    if unchanged >= same_stop:
                        break
                else:
                    unchanged = 0
                    is_new_page = True
                    dy_px = self._measure_vertical_scroll_px(prev_grid, cur_grid)
                    if self._session_scroll_steps is None and dy_px is not None and dy_px >= grid_h * 0.12:
                        px_per_step = dy_px / max(1, cur_steps)
                        cal_steps = max(2, min(max_safe_steps, int(round(target_advance_px / max(1.0, px_per_step)))))
                        self._session_scroll_steps = cal_steps
                        cur_steps = cal_steps
                    overshot = (dy_px is not None and dy_px > grid_h * 0.78) or (
                        dy_px is None and frame_diff(prev_grid, cur_grid) >= diff_thr * 2.5 and cur_steps >= 3
                    )
                    if overshot:
                        back_steps = max(1, cur_steps // 2)
                        max_backs = 2 if dy_px is None else 1
                        for _b in range(max_backs):
                            self._scroll_smooth(sx, sy, steps=back_steps, delta_per_step=abs(scroll_delta), interval=step_interval)
                            mid_img = self._grab_crisp_page(bbox, grid_rel, min_wait=scroll_delay, max_wait=0.62)
                            if not self.stop_event.is_set():
                                if _record_and_check(mid_img):
                                    hit_existing_stop = True
                                    break
                            mid_dy = self._measure_vertical_scroll_px(prev_grid, mid_img.crop(grid_rel))
                            if mid_dy is not None and mid_dy <= grid_h * 0.72:
                                break
                        if hit_existing_stop:
                            # 修复过冲回滚命中已有件时只 break 内层循环的 Bug：直接跳出外层翻页循环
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

        return page, fatal_cb_err

    @staticmethod
    def _create_fresh_session_dir(root_dir: Path) -> Path:
        """每次单区/更新录入使用独立时间戳目录，避免覆盖旧日志或让重新匹配混跑旧会话图片。"""
        ts_now = time.strftime("%Y%m%d_%H%M%S")
        session_dir = root_dir / ts_now
        session_dir.mkdir(parents=True, exist_ok=True)
        return session_dir

    @staticmethod
    def _cleanup_old_sessions(root_dir: Path, keep_count: int = 2) -> None:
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

    def start_single_capture(
        self,
        area: list[int] | None = None,
        incremental: bool = False,
        expected_section: str = "",
        confirmed_section: str = "",
        sort_mode: str = "other",
        detect_region_cb: Callable[[Image.Image], dict[str, Any]] | None = None,
        page_check_cb: Callable[[Image.Image, str, int, Path], bool] | None = None,
        wait_ready_cb: Callable[[], None] | None = None,
        has_existing_cb: Callable[[], bool] | None = None,
    ) -> None:
        """统一强制单区自动识区录入（自动识别当前是服装哪一区还是妆容哪一子区，不做侧栏滑动导航）。"""
        if self.is_running():
            return
        self.stop_event.clear()
        self.user_interrupted = False
        self._expected_pos = None
        self._session_scroll_steps = None
        eff_sort_mode = str(sort_mode or "other").strip().lower()
        if eff_sort_mode not in ("quality", "time", "other"):
            eff_sort_mode = "other"
        self.state_cb(True)

        def job() -> None:
            t_start = time.time()
            total_saved = 0
            detected_kind = "cloth"
            detected_cat = ""
            interrupted: bool | None = None
            io_pool = concurrent.futures.ThreadPoolExecutor(max_workers=4)
            futures: list[concurrent.futures.Future] = []
            session_dir: Path | None = None
            debug_lines: list[str] = []

            def _dbg(msg: str) -> None:
                debug_lines.append(f"[{time.time() - t_start:5.2f}s] {msg}")

            def _flush_dbg() -> None:
                if session_dir is not None:
                    try:
                        (session_dir / "capture_debug.log").write_text("\n".join(debug_lines) + "\n", encoding="utf-8")
                    except Exception:
                        pass

            try:
                cfg = load_config()
                if area is not None:
                    cfg["scroll_area"] = area
                    save_config(cfg)
                x1, y1, x2, y2 = cfg["scroll_area"]
                bbox = (x1, y1, x2, y2)
                w_box = x2 - x1
                h_box = y2 - y1

                sx = x1 + int(w_box * 0.66)
                sy = y1 + int(h_box * 0.50)

                scroll_steps = int(cfg["scroll_steps"] if cfg.get("scroll_steps") is not None else 6)
                scroll_delta = int(cfg["scroll_delta_per_step"] if cfg.get("scroll_delta_per_step") is not None else -120)
                step_interval = float(cfg["scroll_step_interval"] if cfg.get("scroll_step_interval") is not None else 0.005)
                scroll_delay = float(cfg["scroll_delay"] if cfg.get("scroll_delay") is not None else 0.10)
                max_scrolls = int(cfg["max_scrolls_per_category"] if cfg.get("max_scrolls_per_category") is not None else 96)
                same_stop = int(cfg["same_frame_stop_count"] if cfg.get("same_frame_stop_count") is not None else 2)
                diff_thr = float(cfg["diff_threshold"] if cfg.get("diff_threshold") is not None else 1.0)

                if not is_admin():
                    if self.notify_cb:
                        self.notify_cb(self._tr("admin_title"), self._tr("admin_body"))
                    self.progress_cb(0.0, self._tr("admin_body"))
                    if self.finish_cb:
                        self.finish_cb(True, "", "", 0, self._tr("admin_body"))
                    return

                sw = int(user32.GetSystemMetrics(0) or 0)
                sh = int(user32.GetSystemMetrics(1) or 0)
                if not (0 <= x1 < x2 <= sw and 0 <= y1 < y2 <= sh):
                    if self.notify_cb:
                        self.notify_cb(self._tr("reselect_title"), self._tr("reselect_body"))
                    self.progress_cb(0.0, self._tr("reselect_body"))
                    if self.finish_cb:
                        self.finish_cb(True, "", "", 0, self._tr("reselect_body"))
                    return

                self.progress_cb(3.0, self._tr("cap_detect_region"))
                self.status_cb(self._tr("cap_detect_region"))
                time.sleep(0.18)
                focus_window_at(sx, sy)
                self._click_at(x1 + int(w_box * 0.55), y1 + int(h_box * 0.03))
                time.sleep(0.15)

                # 1. 截取首屏并锁定具体分区（优先使用开录前用户确认/手动指定的分区，否则自动识别）
                first_panel = ImageGrab.grab(bbox=bbox, all_screens=True)
                conf_clean = str(confirmed_section or "").strip()
                if conf_clean:
                    if conf_clean.startswith("妆容/"):
                        detected_kind = "makeup"
                        detected_cat = conf_clean.split("/", 1)[1]
                        detected_section_key = conf_clean
                    else:
                        detected_kind = "cloth"
                        detected_cat = conf_clean
                        detected_section_key = conf_clean
                    _dbg(
                        f"bbox={bbox} inc={incremental} sort={eff_sort_mode} confirmed={conf_clean!r} "
                        f"kind={detected_kind} cat={detected_cat}"
                    )
                else:
                    probe = detect_region_cb(first_panel) if detect_region_cb else {"ok": False, "reason": "no_detector"}
                    _dbg(f"bbox={bbox} inc={incremental} sort={eff_sort_mode} expected={expected_section!r} probe={probe}")

                    if not probe or not probe.get("ok"):
                        fail_msg = self._tr("cap_detect_fail_body")
                        self.progress_cb(0.0, fail_msg)
                        if self.notify_cb:
                            self.notify_cb(self._tr("cap_detect_fail_title"), fail_msg)
                        if self.finish_cb:
                            self.finish_cb(True, "", "", 0, fail_msg)
                        return

                    detected_kind = str(probe.get("kind") or "cloth")
                    detected_cat = str(probe.get("category") or "")
                    detected_section_key = str(probe.get("section_key") or detected_cat)

                    # 2. 若指定了预期分区，开录前一次性严格核对（不一致则停下提示、不开始录）
                    exp_clean = str(expected_section or "").strip()
                    if exp_clean and detected_section_key != exp_clean:
                        mismatch_msg = self._tr(
                            "cap_section_mismatch_body",
                            detected=self._cat_disp(detected_section_key),
                            expected=self._cat_disp(exp_clean),
                        )
                        self.progress_cb(0.0, mismatch_msg)
                        if self.notify_cb:
                            self.notify_cb(self._tr("cap_section_mismatch_title"), mismatch_msg)
                        if self.finish_cb:
                            self.finish_cb(True, detected_kind, detected_cat, 0, mismatch_msg)
                        return

                # 3. 路由至对应账号目录并启动对应匹配引擎
                ap = get_account_paths()
                root_cap_dir = ap.captures_makeup_dir if detected_kind == "makeup" else ap.captures_dir
                session_dir = self._create_fresh_session_dir(root_cap_dir)
                try:
                    from .io_utils import atomic_write_json
                    atomic_write_json(
                        session_dir / "session_meta.json",
                        {
                            "sort_mode": eff_sort_mode,
                            "incremental": bool(incremental),
                            "kind": detected_kind,
                            "category": detected_cat,
                            "section_key": detected_section_key,
                        },
                        make_backup=False,
                    )
                except Exception:
                    pass
                if self.session_start_cb:
                    try:
                        self.session_start_cb(session_dir, detected_kind, detected_cat, bool(incremental), eff_sort_mode)
                    except TypeError:
                        self.session_start_cb(session_dir, detected_kind, detected_cat, bool(incremental))

                # 4. 更新录入预热同步：在开启鼠标接管监听之前等待匹配引擎就绪，杜绝预热期间误判中断
                eff_page_cb = page_check_cb if incremental else None
                if incremental:
                    self.progress_cb(8.0, self._tr("cap_inc_warming"))
                    self.status_cb(self._tr("cap_inc_warming"))
                    if wait_ready_cb is not None:
                        wait_ready_cb()
                    if has_existing_cb is not None and not has_existing_cb():
                        # 空账号首次录入无需逐页阻塞早停检查，自动走高速首录通道
                        eff_page_cb = None
                        self.status_cb(self._tr("cap_inc_empty_fast"))

                # 5. 开启鼠标接管监听并滚动截取本单区
                cat_disp = self._cat_disp(detected_section_key)
                self.progress_cb(14.0, self._tr("cap_single_locked", cat=cat_disp))
                self.status_cb(self._tr("cap_single_locked", cat=cat_disp))
                self._monitor_active = True
                watcher = threading.Thread(target=self._mouse_takeover_watcher, daemon=True)
                watcher.start()

                safe_folder = detected_cat.replace("/", "_")
                cat_dir = session_dir / safe_folder
                file_prefix = f"inc_{time.strftime('%H%M%S')}" if incremental else "page"
                cat_futs: list[concurrent.futures.Future] = []
                pages_single, fatal_cb_err = self._capture_one_category(
                    io_pool, cat_futs, cat_dir, detected_section_key,
                    bbox, sx, sy, scroll_steps, scroll_delta, step_interval,
                    scroll_delay, max_scrolls, same_stop, diff_thr,
                    first_img=first_panel, page_check_cb=eff_page_cb,
                    file_prefix=file_prefix, canonical_cat=detected_cat,
                )
                # 滚动一结束立刻关闭鼠标接管监听，收尾阶段动鼠标绝不判中断！
                interrupted = self._finish_capture_phase()
                futures.extend(cat_futs)
                total_saved += pages_single
                _dbg(f"SINGLE_CAPTURED kind={detected_kind} cat={detected_cat} pages={pages_single} interrupted={interrupted} err={fatal_cb_err}")

                for f in cat_futs:
                    f.result()

                if fatal_cb_err is not None:
                    raise fatal_cb_err

                if not interrupted and eff_page_cb is None and self.category_done_cb and any(cat_dir.glob("*.png")):
                    self.category_done_cb(cat_dir, detected_kind, detected_cat)

                _flush_dbg()
                if not interrupted and total_saved > 0:
                    self._cleanup_old_sessions(root_cap_dir, keep_count=2)

                elapsed = time.time() - t_start
                msg = (
                    self._tr("cap_interrupted_msg", cats=1, pages=total_saved, secs=f"{elapsed:.0f}")
                    if interrupted
                    else self._tr("cap_single_done_msg", cat=cat_disp, pages=total_saved, secs=f"{elapsed:.0f}")
                )
                self.progress_cb(94.0 if not interrupted else 0.0, msg)
                if self.finish_cb:
                    self.finish_cb(bool(interrupted), detected_kind, detected_cat, total_saved, msg)
            except Exception as exc:
                self._monitor_active = False
                err_msg = self._tr("cap_error_msg", err=exc)
                self.progress_cb(0.0, err_msg)
                if self.finish_cb:
                    self.finish_cb(True, detected_kind, detected_cat, total_saved, err_msg)
            finally:
                self._monitor_active = False
                _flush_dbg()
                io_pool.shutdown(wait=False)
                self.state_cb(False)

        self.thread = threading.Thread(target=job, daemon=True)
        self.thread.start()
