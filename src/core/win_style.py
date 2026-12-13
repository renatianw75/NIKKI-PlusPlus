from __future__ import annotations

import ctypes
import ctypes.wintypes as wt
from pathlib import Path
import tkinter as tk

from .paths import APP_ICON_ICO, APP_ICON_PNG

dwmapi = ctypes.windll.dwmapi
user32 = ctypes.windll.user32
uxtheme = ctypes.windll.uxtheme
shell32 = ctypes.windll.shell32

DWMWA_BORDER_COLOR = 34
DWMWA_CAPTION_COLOR = 35
DWMWA_TEXT_COLOR = 36

WTA_NONCLIENT = 1
WTNCA_NODRAWICON = 0x00000002
WTNCA_NOSYSMENU = 0x00000004

SWP_NOSIZE = 0x0001
SWP_NOMOVE = 0x0002
SWP_NOZORDER = 0x0004
SWP_FRAMECHANGED = 0x0020


class _WTA_OPTIONS(ctypes.Structure):
    _fields_ = [("dwFlags", wt.DWORD), ("dwMask", wt.DWORD)]


def _hex_to_colorref(hex_color: str) -> int:
    h = hex_color.lstrip("#")
    r, g, b = int(h[0:2], 16), int(h[2:4], 16), int(h[4:6], 16)
    return (b << 16) | (g << 8) | r


def apply_integrated_titlebar(
    win: tk.Misc,
    bg_hex: str = "#FFF5F8",
    text_hex: str = "#BE185D",
    border_hex: str = "#F9C6DA",
) -> None:
    """
    Windows 11 原生一体化同色标题栏，并通过 uxtheme WTNCA_NODRAWICON
    彻底隐藏左上角默认图标，仅保留最左侧干净的标题文字。
    """
    try:
        win.update_idletasks()
        hwnd = user32.GetParent(win.winfo_id()) or win.winfo_id()

        c_bg = ctypes.c_int(_hex_to_colorref(bg_hex))
        c_txt = ctypes.c_int(_hex_to_colorref(text_hex))
        c_bd = ctypes.c_int(_hex_to_colorref(border_hex))
        dwmapi.DwmSetWindowAttribute(hwnd, DWMWA_CAPTION_COLOR, ctypes.byref(c_bg), 4)
        dwmapi.DwmSetWindowAttribute(hwnd, DWMWA_TEXT_COLOR, ctypes.byref(c_txt), 4)
        dwmapi.DwmSetWindowAttribute(hwnd, DWMWA_BORDER_COLOR, ctypes.byref(c_bd), 4)

        # 官方 Win32 主题接口：不绘制标题栏左上角图标（不留空位、不退回默认方框图标）
        opts = _WTA_OPTIONS(
            WTNCA_NODRAWICON | WTNCA_NOSYSMENU,
            WTNCA_NODRAWICON | WTNCA_NOSYSMENU,
        )
        uxtheme.SetWindowThemeAttribute(hwnd, WTA_NONCLIENT, ctypes.byref(opts), ctypes.sizeof(opts))
        user32.SetWindowPos(
            hwnd, 0, 0, 0, 0, 0,
            SWP_NOMOVE | SWP_NOSIZE | SWP_NOZORDER | SWP_FRAMECHANGED,
        )
    except Exception:
        pass


def apply_app_icon(root: tk.Tk) -> None:
    """设置 Windows 任务栏 AppUserModelID 与自定义粉色软件图标（替代默认 Tk 叶子图标）。"""
    try:
        shell32.SetCurrentProcessExplicitAppUserModelID("NIKKI.PlusPlus.WardrobeAssistant")
    except Exception:
        pass
    try:
        if APP_ICON_ICO.exists():
            root.iconbitmap(default=str(APP_ICON_ICO))
            return
    except Exception:
        pass
    try:
        if APP_ICON_PNG.exists():
            photo = tk.PhotoImage(file=str(APP_ICON_PNG))
            root._app_icon_ref = photo  # type: ignore[attr-defined]
            root.iconphoto(True, photo)
    except Exception:
        pass
