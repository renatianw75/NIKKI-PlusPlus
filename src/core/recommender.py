from __future__ import annotations

import json
import math
import re
import threading
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Callable

import numpy as np
from PIL import Image

from .gallery import format_rarity, format_tags
from .i18n import get_active_ui_lang, get_item_locale_manager, normalize_lang_code, t_ui, ui_text


def _loc_cloth_name(
    base_id: str,
    fallback: str,
    item_lang: str,
    custom_names: dict[str, dict[str, str]] | None = None,
) -> str:
    cn = (custom_names or {}).get("cloth") or {}
    custom = cn.get(str(base_id))
    if custom and str(custom).strip():
        return str(custom).strip()
    return get_item_locale_manager().item_name(str(base_id), item_lang, fallback or str(base_id))


def _loc_makeup_name(
    mid: str,
    fallback: str,
    item_lang: str,
    custom_names: dict[str, dict[str, str]] | None = None,
) -> str:
    cn = (custom_names or {}).get("makeup") or {}
    custom = cn.get(str(mid))
    if custom and str(custom).strip():
        return str(custom).strip()
    return get_item_locale_manager().makeup_name(str(mid), item_lang, fallback or str(mid))
from .image_pack import has_image, list_image_stems, open_pil_image
from .paths import (
    CLOTHES_JSON,
    DATA_DIR,
    IMAGES_CLOTHES_DIR,
    IMAGES_DETAILS_DIR,
    IMAGES_MAKEUP_DETAILS_DIR,
    IMAGES_MAKEUPS_DIR,
    MAKEUP_CATALOG_JSON,
    MAKEUP_ONBODY_CACHE_PATH,
    META_JSON,
    ONBODY_VISUAL_CACHE_PATH,
    SUB_VISUAL_CACHE_PATH,
)

CACHE_VERSION = 3
ONBODY_CACHE_VERSION = 1
MAKEUP_ONBODY_CACHE_VERSION = 1

# ---------------------------------------------------------------------------
# 1. CIELAB 感知色彩工具（精确 D65 转换 + 全局 HEX 查找缓存）
# ---------------------------------------------------------------------------

_RGB_TO_XYZ = np.array(
    [
        [0.4124564, 0.3575761, 0.1804375],
        [0.2126729, 0.7151522, 0.0721750],
        [0.0193339, 0.1191920, 0.9503041],
    ],
    dtype=np.float32,
)
_D65_WHITE = np.array([0.95047, 1.00000, 1.08883], dtype=np.float32)
_HEX_LAB_LUT: dict[str, np.ndarray] = {}


def rgb_uint8_to_lab(rgb: np.ndarray) -> np.ndarray:
    """将 (..., 3) sRGB [0..255] 向量化转换为 CIELAB (L∈[0,100], a, b)。"""
    arr = np.asarray(rgb, dtype=np.float32) / 255.0
    lin = np.where(arr <= 0.04045, arr / 12.92, np.power(np.clip((arr + 0.055) / 1.055, 0.0, 1.0), 2.4))
    xyz = lin @ _RGB_TO_XYZ.T
    xyz_n = xyz / _D65_WHITE
    eps = 216.0 / 24389.0
    kappa = 24389.0 / 27.0
    f = np.where(xyz_n > eps, np.cbrt(np.maximum(xyz_n, 0.0)), (kappa * xyz_n + 16.0) / 116.0)
    L = 116.0 * f[..., 1] - 16.0
    a = 500.0 * (f[..., 0] - f[..., 1])
    b = 200.0 * (f[..., 1] - f[..., 2])
    return np.stack([L, a, b], axis=-1).astype(np.float32)


def hex_to_lab(hex_str: str) -> np.ndarray | None:
    if not hex_str:
        return None
    h = hex_str.strip().lstrip("#").lower()
    if len(h) != 6:
        return None
    cached = _HEX_LAB_LUT.get(h)
    if cached is not None:
        return cached
    try:
        rgb = np.array([int(h[0:2], 16), int(h[2:4], 16), int(h[4:6], 16)], dtype=np.float32)
        lab = rgb_uint8_to_lab(rgb)
        _HEX_LAB_LUT[h] = lab
        return lab
    except Exception:
        return None


def fashion_delta_e(lab1: np.ndarray, lab2: np.ndarray) -> np.ndarray:
    """服装视觉感知色差：适度宽容光影明度偏移，更敏感于色相与饱和度。"""
    d = lab1 - lab2
    return np.sqrt((0.80 * d[..., 0]) ** 2 + d[..., 1] ** 2 + d[..., 2] ** 2)


def delta_e_to_sim(de: float | np.ndarray, scale: float = 23.0) -> float | np.ndarray:
    return np.exp(-np.power(np.maximum(de, 0.0) / scale, 1.55))


# ---------------------------------------------------------------------------
# 2. 64×64 高精多尺度视觉观感特征提取（版型几何 + 剪影/外轮廓 + 金字塔HOG + 去色光影结构 + CIELAB色盘）
# ---------------------------------------------------------------------------

# 预计算 64×64 空间金字塔 HOG cell 映射表（零 Python 循环）
_CELL_4X4 = ((np.arange(64)[:, None] // 16) * 4 + (np.arange(64)[None, :] // 16)).astype(np.int32)
_CELL_2X2 = ((np.arange(64)[:, None] // 32) * 2 + (np.arange(64)[None, :] // 32)).astype(np.int32)
# 预计算上身图 (88×64) 空间 6×4 HOG cell 映射表
_OB_CELL_6X4 = ((np.minimum(np.arange(88) * 6 // 88, 5))[:, None] * 4 + (np.minimum(np.arange(64) * 4 // 64, 3))[None, :]).astype(np.int32)


def _load_hair_variant_ids() -> set[str]:
    """识别所有发型变体 ID，用于剥离共享人台脸/颈区域，让发丝版型与发色更纯粹。"""
    hair_ids: set[str] = set()
    if not CLOTHES_JSON.exists():
        return hair_ids
    try:
        items = json.loads(CLOTHES_JSON.read_text(encoding="utf-8"))
        for c in items:
            if str(c.get("category_id") or "") != "1":
                continue
            hair_ids.add(str(c["id"]))
            gu = c.get("glow_up")
            if isinstance(gu, dict) and gu.get("id"):
                hair_ids.add(str(gu["id"]))
            for ev in c.get("evolutions") or []:
                if isinstance(ev, dict) and ev.get("id"):
                    hair_ids.add(str(ev["id"]))
    except Exception:
        pass
    return hair_ids


def _mask_hair_mannequin(arr: np.ndarray) -> np.ndarray:
    """剔除发型图标中央共享的浅色人台脸/颈像素，避免所有发型被相同人台拉高虚假相似度。"""
    h, w = arr.shape[:2]
    alpha = arr[:, :, 3]
    r = arr[:, :, 0].astype(np.int16)
    g = arr[:, :, 1].astype(np.int16)
    b = arr[:, :, 2].astype(np.int16)

    yy = np.linspace(0.0, 1.0, h, dtype=np.float32)[:, None]
    xx = np.linspace(0.0, 1.0, w, dtype=np.float32)[None, :]
    in_face_box = (xx >= 0.24) & (xx <= 0.76) & (yy >= 0.18) & (yy <= 0.84)
    cmax = np.maximum(np.maximum(r, g), b)
    cmin = np.minimum(np.minimum(r, g), b)
    is_skin = (
        in_face_box
        & (alpha > 24)
        & (r >= 210)
        & (g >= 182)
        & (b >= 170)
        & ((r - b) >= 4)
        & ((r - b) <= 56)
        & ((cmax - cmin) <= 62)
        & (r >= g - 4)
    )
    fg_cnt = int((alpha > 24).sum())
    skin_cnt = int(is_skin.sum())
    if fg_cnt > 0 and skin_cnt > 0 and (skin_cnt / fg_cnt) < 0.58:
        out = arr.copy()
        out[is_skin, 3] = 0
        if (out[:, :, 3] > 24).sum() >= max(24, int(fg_cnt * 0.22)):
            return out
    return arr


def _canonical_canvas(arr: np.ndarray, out_size: int) -> np.ndarray:
    """保持真实长宽比将紧裁切前景居中贴入 out_size×out_size 规范画布。"""
    h, w = arr.shape[:2]
    margin = 2 if out_size <= 24 else 4
    scale = (out_size - margin) / max(h, w, 1)
    nh = max(1, min(out_size, int(round(h * scale))))
    nw = max(1, min(out_size, int(round(w * scale))))
    if arr.ndim == 2:
        pil = Image.fromarray(arr.astype(np.uint8), mode="L").resize((nw, nh), Image.Resampling.BILINEAR)
        canvas = np.zeros((out_size, out_size), dtype=np.float32)
    else:
        pil = Image.fromarray(arr.astype(np.uint8), mode="RGBA").resize((nw, nh), Image.Resampling.BILINEAR)
        canvas = np.zeros((out_size, out_size, 4), dtype=np.float32)
    y0 = (out_size - nh) // 2
    x0 = (out_size - nw) // 2
    canvas[y0 : y0 + nh, x0 : x0 + nw] = np.asarray(pil, dtype=np.float32)
    return canvas


def _dominant_lab_clusters(labs: np.ndarray, k: int = 4) -> tuple[np.ndarray, np.ndarray]:
    """确定性迷你 k-means++，提取前景 Top-K CIELAB 主色与权重。"""
    n = labs.shape[0]
    if n == 0:
        return np.zeros((k, 3), dtype=np.float32), np.zeros((k,), dtype=np.float32)
    if n > 280:
        step = max(1, n // 280)
        pts = labs[::step]
    else:
        pts = labs

    m = pts.shape[0]
    if m <= k:
        centers = np.zeros((k, 3), dtype=np.float32)
        weights = np.zeros((k,), dtype=np.float32)
        centers[:m] = pts
        weights[:m] = 1.0 / m
        return centers, weights

    mean_pt = pts.mean(axis=0)
    c_idx = [int(np.argmin(np.sum((pts - mean_pt) ** 2, axis=1)))]
    min_d = np.sum((pts - pts[c_idx[0]]) ** 2, axis=1)
    for _ in range(1, k):
        nxt = int(np.argmax(min_d))
        c_idx.append(nxt)
        nd = np.sum((pts - pts[nxt]) ** 2, axis=1)
        min_d = np.minimum(min_d, nd)

    centers = pts[c_idx].copy()
    labels = np.zeros(m, dtype=np.int32)
    for _ in range(6):
        dists = np.sum((pts[:, None, :] - centers[None, :, :]) ** 2, axis=2)
        labels = np.argmin(dists, axis=1)
        for ci in range(k):
            sel = pts[labels == ci]
            if sel.shape[0] > 0:
                centers[ci] = sel.mean(axis=0)

    counts = np.bincount(labels, minlength=k).astype(np.float32)
    weights = counts / max(counts.sum(), 1.0)
    order = np.argsort(-weights)
    return centers[order].astype(np.float32), weights[order].astype(np.float32)


def extract_visual_features_from_rgba(arr: np.ndarray, is_hair: bool = False) -> dict[str, np.ndarray] | None:
    """
    从 64×64 RGBA 图标提取高精视觉观感特征：
    - geo (61d): 长宽比/尺幅/对称/上中下三分量分布/16段宽密剖面/10段中空分叉剖面/8段水平高度剖面
    - sil (800d): 20×20 规范化实心剪影 + 20×20 外轮廓边界图
    - hog (166d): 64×64 空间金字塔 HOG (4×4×8 + 2×2×8) + 6 维繁复度与材质感统计
    - luma (256d): 16×16 颜色无关的零均值明暗剪裁结构图（捕获领口/腰线/褶皱/分层光影）
    - lab_hist (64d) + dom_lab (4,3) + dom_w (4,) + color_stats (4d): CIELAB 感知色彩画像
    """
    if arr is None or arr.ndim != 3 or arr.shape[2] != 4:
        return None
    if is_hair:
        arr = _mask_hair_mannequin(arr)

    h_img, w_img = arr.shape[:2]
    alpha = arr[:, :, 3]
    mask = alpha > 24
    if not np.any(mask):
        mask = alpha > 5
    if not np.any(mask):
        return None

    ys, xs = np.where(mask)
    y0, y1 = int(ys.min()), int(ys.max()) + 1
    x0, x1 = int(xs.min()), int(xs.max()) + 1
    bh = max(1, y1 - y0)
    bw = max(1, x1 - x0)

    crop_rgba = arr[y0:y1, x0:x1]
    crop_alpha = alpha[y0:y1, x0:x1]
    crop_mask = mask[y0:y1, x0:x1]

    # --- 1) 版型几何与多向剖面特征 (61 dims) ---
    area = float(crop_mask.sum())
    log_ar = float(math.log((bh + 1e-3) / (bw + 1e-3)))
    fill_ratio = float(area / (bh * bw))
    scale_ratio = float(area / float(h_img * w_img))

    flip_m = crop_mask[:, ::-1]
    inter = float(np.logical_and(crop_mask, flip_m).sum())
    union = float(np.logical_or(crop_mask, flip_m).sum())
    sym_lr = inter / max(union, 1.0)

    cy_coords, cx_coords = np.where(crop_mask)
    cy_rel = float(cy_coords.mean() / max(bh - 1, 1))
    cx_rel = float(cx_coords.mean() / max(bw - 1, 1))
    std_y = float(cy_coords.std() / max(bh, 1))
    std_x = float(cx_coords.std() / max(bw, 1))

    # 上/中/下三段体量占比（区分大裙摆、高腰、短款、露肩、过膝靴/袜）
    t1 = max(1, bh // 3)
    t2 = max(t1 + 1, (2 * bh) // 3)
    top_ratio = float(crop_mask[:t1, :].sum() / max(area, 1.0))
    mid_ratio = float(crop_mask[t1:t2, :].sum() / max(area, 1.0))
    bot_ratio = float(crop_mask[t2:, :].sum() / max(area, 1.0))

    padded = np.pad(crop_mask, 1, mode="constant", constant_values=False)
    eroded = padded[1:-1, 1:-1] & padded[:-2, 1:-1] & padded[2:, 1:-1] & padded[1:-1, :-2] & padded[1:-1, 2:]
    perim = float(np.logical_xor(crop_mask, eroded).sum())
    compactness = float(min(perim / (math.sqrt(area) + 1e-3) / 10.0, 2.0))

    # 16 段垂直宽度与密度剖面 + 10 段中空分叉剖面
    width_prof = np.zeros(16, dtype=np.float32)
    mass_prof = np.zeros(16, dtype=np.float32)
    hollow_prof = np.zeros(10, dtype=np.float32)
    edges_y = np.linspace(0, bh, 17)
    for si in range(16):
        sy0 = int(edges_y[si])
        sy1 = max(sy0 + 1, int(edges_y[si + 1]))
        sl = crop_mask[sy0:sy1, :]
        if sl.size == 0 or not sl.any():
            continue
        mass_prof[si] = float(sl.mean())
        c_idx = np.where(sl.any(axis=0))[0]
        span = float(c_idx[-1] - c_idx[0] + 1)
        width_prof[si] = span / bw
        if si >= 3 and si < 13 and span >= 3:
            sub_span = sl[:, c_idx[0] : c_idx[-1] + 1]
            hollow_prof[si - 3] = float(1.0 - sub_span.mean())

    # 8 段水平高度剖面（捕获斜摆、不对称设计、倾斜手持物）
    height_prof = np.zeros(8, dtype=np.float32)
    edges_x = np.linspace(0, bw, 9)
    for hi in range(8):
        sx0 = int(edges_x[hi])
        sx1 = max(sx0 + 1, int(edges_x[hi + 1]))
        sl = crop_mask[:, sx0:sx1]
        if sl.size == 0 or not sl.any():
            continue
        r_idx = np.where(sl.any(axis=1))[0]
        height_prof[hi] = float(r_idx[-1] - r_idx[0] + 1) / bh

    geo = np.concatenate(
        [
            np.array(
                [
                    log_ar * 1.55,
                    fill_ratio * 1.25,
                    scale_ratio * 1.40,
                    sym_lr * 1.10,
                    cy_rel * 1.05,
                    cx_rel * 0.85,
                    std_y * 1.05,
                    std_x * 1.05,
                    top_ratio * 1.25,
                    mid_ratio * 1.15,
                    bot_ratio * 1.25,
                ],
                dtype=np.float32,
            ),
            width_prof * 1.20,
            mass_prof * 0.95,
            hollow_prof * 1.35,
            height_prof * 1.05,
        ]
    )
    # 末尾拼入轮廓复杂度
    geo = np.concatenate([geo, np.array([compactness * 1.05], dtype=np.float32)])

    # --- 2) 20×20 等比规范化剪影 + 外轮廓边缘图 (800 dims) ---
    can20_a = _canonical_canvas(crop_alpha, 20) / 255.0
    sil_flat = can20_a.reshape(-1)
    agx = np.zeros_like(can20_a)
    agy = np.zeros_like(can20_a)
    agx[:, 1:-1] = can20_a[:, 2:] - can20_a[:, :-2]
    agy[1:-1, :] = can20_a[2:, :] - can20_a[:-2, :]
    a_edge = np.hypot(agx, agy).reshape(-1)
    sn = float(np.linalg.norm(sil_flat))
    if sn > 1e-6:
        sil_flat /= sn
    en = float(np.linalg.norm(a_edge))
    if en > 1e-6:
        a_edge /= en
    sil_vec = np.concatenate([sil_flat * 0.68, a_edge * 0.73]).astype(np.float32)
    sv_n = float(np.linalg.norm(sil_vec))
    if sv_n > 1e-6:
        sil_vec /= sv_n

    # --- 3) 64×64 空间金字塔 HOG (4×4×8 + 2×2×8) + 纹理繁复度 (166 dims) ---
    can64 = _canonical_canvas(crop_rgba, 64)
    a64 = can64[:, :, 3] / 255.0
    gray64 = (0.299 * can64[:, :, 0] + 0.587 * can64[:, :, 1] + 0.114 * can64[:, :, 2]) / 255.0
    comp64 = gray64 * a64 + 0.5 * (1.0 - a64)
    gx = np.zeros_like(comp64)
    gy = np.zeros_like(comp64)
    gx[:, 1:-1] = comp64[:, 2:] - comp64[:, :-2]
    gy[1:-1, :] = comp64[2:, :] - comp64[:-2, :]
    mag = np.hypot(gx, gy) * np.sqrt(np.clip(a64, 0.0, 1.0))
    ang = (np.arctan2(gy, gx) % math.pi) / math.pi * 8.0
    b0 = np.floor(ang).astype(np.int32) % 8
    b1 = (b0 + 1) % 8
    w1 = ang - np.floor(ang)
    w0 = 1.0 - w1

    m0 = (mag * w0).ravel()
    m1 = (mag * w1).ravel()
    hog4 = np.zeros(128, dtype=np.float32)
    np.add.at(hog4, (_CELL_4X4 * 8 + b0).ravel(), m0)
    np.add.at(hog4, (_CELL_4X4 * 8 + b1).ravel(), m1)
    h4n = float(np.linalg.norm(hog4))
    if h4n > 1e-6:
        hog4 /= h4n

    hog2 = np.zeros(32, dtype=np.float32)
    np.add.at(hog2, (_CELL_2X2 * 8 + b0).ravel(), m0)
    np.add.at(hog2, (_CELL_2X2 * 8 + b1).ravel(), m1)
    h2n = float(np.linalg.norm(hog2))
    if h2n > 1e-6:
        hog2 /= h2n

    fg64 = a64 > 0.45
    if fg64.any():
        fg_mag = mag[fg64]
        fg_gray = gray64[fg64]
        tex_mean = float(fg_mag.mean())
        tex_high = float((fg_mag > 0.14).mean())
        lum_std = float(fg_gray.std())
        lum_rng = float(np.percentile(fg_gray, 93) - np.percentile(fg_gray, 7))
        spec_hi = float((fg_gray > 0.86).mean())
        # 内部纹理 vs 整体复杂度
        inner_fg = (a64 > 0.85)
        inner_tex = float(mag[inner_fg].mean()) if inner_fg.any() else tex_mean
    else:
        tex_mean = tex_high = lum_std = lum_rng = spec_hi = inner_tex = 0.0
    tex_stats = np.array([tex_mean, tex_high, lum_std, lum_rng, spec_hi, inner_tex], dtype=np.float32)
    hog_vec = np.concatenate([hog4 * 0.72, hog2 * 0.56, tex_stats * 0.24]).astype(np.float32)
    hn = float(np.linalg.norm(hog_vec))
    if hn > 1e-6:
        hog_vec /= hn

    # --- 4) 16×16 颜色无关的零均值明暗剪裁结构图 (256 dims) ---
    # 捕获领口、腰线、多层裙摆、褶皱光影、镂空与鞋口结构，不受衣服染色/色相影响
    can16 = can64.reshape(16, 4, 16, 4, 4).mean(axis=(1, 3))
    a16 = can16[:, :, 3] / 255.0
    g16 = (0.299 * can16[:, :, 0] + 0.587 * can16[:, :, 1] + 0.114 * can16[:, :, 2]) / 255.0
    m16 = a16 > 0.20
    if m16.any():
        mean_g = float(g16[m16].mean())
        luma_map = np.where(m16, (g16 - mean_g) * np.sqrt(np.clip(a16, 0.0, 1.0)), 0.0).reshape(-1).astype(np.float32)
        ln = float(np.linalg.norm(luma_map))
        if ln > 1e-6:
            luma_map /= ln
    else:
        luma_map = np.zeros(256, dtype=np.float32)

    # --- 5) CIELAB 感知色彩分布 + Top-4 权重主色 ---
    strong_fg = crop_alpha > 110
    if strong_fg.sum() < 16:
        strong_fg = crop_mask
    fg_rgb = crop_rgba[:, :, :3][strong_fg]
    labs = rgb_uint8_to_lab(fg_rgb)

    dom_lab, dom_w = _dominant_lab_clusters(labs, k=4)

    l_bin = np.clip((labs[:, 0] / 100.0 * 4.0).astype(np.int32), 0, 3)
    a_bin = np.clip(((labs[:, 1] + 65.0) / 130.0 * 4.0).astype(np.int32), 0, 3)
    b_bin = np.clip(((labs[:, 2] + 65.0) / 130.0 * 4.0).astype(np.int32), 0, 3)
    flat_idx = l_bin * 16 + a_bin * 4 + b_bin
    lab_hist = np.bincount(flat_idx, minlength=64).astype(np.float32)
    lab_hist = np.sqrt(lab_hist)
    lh_norm = float(np.linalg.norm(lab_hist))
    if lh_norm > 1e-6:
        lab_hist /= lh_norm

    chroma = np.hypot(labs[:, 1], labs[:, 2])
    color_stats = np.array(
        [
            float(labs[:, 0].mean() / 100.0),
            float(min(chroma.mean() / 65.0, 1.5)),
            float(min(np.percentile(chroma, 90) / 80.0, 1.5)),
            float((chroma < 10.0).mean()),
        ],
        dtype=np.float32,
    )

    return {
        "geo": geo.astype(np.float16),
        "sil": sil_vec.astype(np.float16),
        "hog": hog_vec.astype(np.float16),
        "luma": luma_map.astype(np.float16),
        "lab_hist": lab_hist.astype(np.float16),
        "dom_lab": dom_lab.astype(np.float16),
        "dom_w": dom_w.astype(np.float16),
        "color_stats": color_stats.astype(np.float16),
    }


def extract_visual_features_from_path(img_path: Path, is_hair: bool = False) -> dict[str, np.ndarray] | None:
    try:
        with Image.open(img_path) as im:
            im64 = im.convert("RGBA").resize((64, 64), Image.Resampling.BILINEAR)
            arr = np.asarray(im64, dtype=np.uint8)
    except Exception:
        return None
    return extract_visual_features_from_rgba(arr, is_hair=is_hair)


def build_or_load_visual_cache(
    cache_path: Path = SUB_VISUAL_CACHE_PATH,
    images_dir: Path = IMAGES_CLOTHES_DIR,
    force_rebuild: bool = False,
) -> dict[str, Any]:
    """加载或构建全部服装变体的 64×64 高精视觉观感缓存（缓存加载 <0.25s）。"""
    webp_files = sorted(images_dir.glob("*.webp")) if images_dir.exists() else []
    expected_count = len(list_image_stems("clothes")) if images_dir == IMAGES_CLOTHES_DIR else len(webp_files)

    if not force_rebuild and cache_path.exists():
        try:
            z = np.load(cache_path, allow_pickle=False)
            ver = int(z["version"]) if "version" in z.files else 0
            ids_arr = z["ids"]
            if ver == CACHE_VERSION and (expected_count == 0 or abs(len(ids_arr) - expected_count) <= 80):
                id_to_idx = {str(x): i for i, x in enumerate(ids_arr)}
                return {
                    "ids": ids_arr,
                    "id_to_idx": id_to_idx,
                    "geo": z["geo"].astype(np.float32),
                    "sil": z["sil"].astype(np.float32),
                    "hog": z["hog"].astype(np.float32),
                    "luma": z["luma"].astype(np.float32),
                    "lab_hist": z["lab_hist"].astype(np.float32),
                    "dom_lab": z["dom_lab"].astype(np.float32),
                    "dom_w": z["dom_w"].astype(np.float32),
                    "color_stats": z["color_stats"].astype(np.float32),
                }
        except Exception:
            pass

    hair_ids = _load_hair_variant_ids()
    ids_list: list[str] = []
    geo_list: list[np.ndarray] = []
    sil_list: list[np.ndarray] = []
    hog_list: list[np.ndarray] = []
    luma_list: list[np.ndarray] = []
    hist_list: list[np.ndarray] = []
    dlab_list: list[np.ndarray] = []
    dw_list: list[np.ndarray] = []
    cstat_list: list[np.ndarray] = []

    def _work(p: Path) -> tuple[str, dict[str, np.ndarray] | None]:
        vid = p.stem
        return vid, extract_visual_features_from_path(p, is_hair=(vid in hair_ids))

    with ThreadPoolExecutor(max_workers=8) as pool:
        for vid, feat in pool.map(_work, webp_files):
            if feat is None:
                continue
            ids_list.append(vid)
            geo_list.append(feat["geo"])
            sil_list.append(feat["sil"])
            hog_list.append(feat["hog"])
            luma_list.append(feat["luma"])
            hist_list.append(feat["lab_hist"])
            dlab_list.append(feat["dom_lab"])
            dw_list.append(feat["dom_w"])
            cstat_list.append(feat["color_stats"])

    if not ids_list:
        return {
            "ids": np.array([], dtype="<U12"),
            "id_to_idx": {},
            "geo": np.zeros((0, 62), dtype=np.float32),
            "sil": np.zeros((0, 800), dtype=np.float32),
            "hog": np.zeros((0, 166), dtype=np.float32),
            "luma": np.zeros((0, 256), dtype=np.float32),
            "lab_hist": np.zeros((0, 64), dtype=np.float32),
            "dom_lab": np.zeros((0, 4, 3), dtype=np.float32),
            "dom_w": np.zeros((0, 4), dtype=np.float32),
            "color_stats": np.zeros((0, 4), dtype=np.float32),
        }

    ids_np = np.array(ids_list, dtype="<U12")
    geo_np = np.stack(geo_list, axis=0)
    sil_np = np.stack(sil_list, axis=0)
    hog_np = np.stack(hog_list, axis=0)
    luma_np = np.stack(luma_list, axis=0)
    hist_np = np.stack(hist_list, axis=0)
    dlab_np = np.stack(dlab_list, axis=0)
    dw_np = np.stack(dw_list, axis=0)
    cstat_np = np.stack(cstat_list, axis=0)

    try:
        cache_path.parent.mkdir(parents=True, exist_ok=True)
        np.savez_compressed(
            cache_path,
            version=np.int32(CACHE_VERSION),
            ids=ids_np,
            geo=geo_np,
            sil=sil_np,
            hog=hog_np,
            luma=luma_np,
            lab_hist=hist_np,
            dom_lab=dlab_np,
            dom_w=dw_np,
            color_stats=cstat_np,
        )
    except Exception:
        pass

    return {
        "ids": ids_np,
        "id_to_idx": {str(x): i for i, x in enumerate(ids_np)},
        "geo": geo_np.astype(np.float32),
        "sil": sil_np.astype(np.float32),
        "hog": hog_np.astype(np.float32),
        "luma": luma_np.astype(np.float32),
        "lab_hist": hist_np.astype(np.float32),
        "dom_lab": dlab_np.astype(np.float32),
        "dom_w": dw_np.astype(np.float32),
        "color_stats": cstat_np.astype(np.float32),
    }


# ---------------------------------------------------------------------------
# 2.5 上身实拍图（本地 details）按部位中值抠图 + 人体坐标系版型特征提取
# ---------------------------------------------------------------------------

def _extract_onbody_features_from_rgb(
    rgb_88x64: np.ndarray,
    med_lab_88x64: np.ndarray,
) -> dict[str, np.ndarray] | None:
    """
    利用同部位所有上身图共享的摄影棚背景与默认素体（中值参考图 med_lab_88x64），
    在 CIELAB 空间差分自动分割出真实穿在暖暖身上的服装区域，提取人体坐标系下的版型/长度/垂感/结构特征。
    """
    img_lab = rgb_uint8_to_lab(rgb_88x64)
    diff_de = fashion_delta_e(img_lab, med_lab_88x64)

    # 自适应软前景掩码：大件衣服阈值 11..33，精致小饰品若面积过小则适度放宽阈值
    fg_prob = np.clip((diff_de - 11.0) / 22.0, 0.0, 1.0).astype(np.float32)
    if float(fg_prob.mean()) < 0.014:
        fg_prob = np.clip((diff_de - 6.5) / 16.0, 0.0, 1.0).astype(np.float32)

    mask = fg_prob > 0.25
    if int(mask.sum()) < 16:
        mask = diff_de > float(np.percentile(diff_de, 92))
        fg_prob = np.where(mask, 1.0, 0.0).astype(np.float32)

    H, W = mask.shape  # 88, 64
    ys, xs = np.where(mask)
    if ys.size == 0:
        return None
    y0, y1 = int(ys.min()), int(ys.max()) + 1
    x0, x1 = int(xs.min()), int(xs.max()) + 1
    bh = max(1, y1 - y0)
    bw = max(1, x1 - x0)

    area = float(mask.sum())
    area_rel = area / float(H * W)
    y_min_rel = y0 / float(H)
    y_max_rel = y1 / float(H)
    worn_h_rel = bh / float(H)
    x_min_rel = x0 / float(W)
    x_max_rel = x1 / float(W)
    worn_w_rel = bw / float(W)
    log_ar = float(math.log((bh + 1e-3) / (bw + 1e-3)))

    # 左右对称度（人体中轴）
    flip_p = fg_prob[:, ::-1]
    sym_lr = float(np.minimum(fg_prob, flip_p).sum() / max(float(np.maximum(fg_prob, flip_p).sum()), 1e-4))
    cy_rel = float(ys.mean() / float(H))

    # 人体固定四段（上胸肩 / 腰腹 / 大腿 / 小腿脚踝）体量占比
    q = H // 4
    tot_p = max(float(fg_prob.sum()), 1e-4)
    q_ratios = np.array(
        [
            float(fg_prob[:q, :].sum() / tot_p),
            float(fg_prob[q : 2 * q, :].sum() / tot_p),
            float(fg_prob[2 * q : 3 * q, :].sum() / tot_p),
            float(fg_prob[3 * q :, :].sum() / tot_p),
        ],
        dtype=np.float32,
    )

    # 服装垂直跨度内 16 段上身宽度剖面（精准刻画紧身旗袍 vs A字裙 vs 大蓬裙摆）
    width_prof = np.zeros(16, dtype=np.float32)
    edges_y = np.linspace(y0, y1, 17)
    for si in range(16):
        sy0 = int(edges_y[si])
        sy1 = max(sy0 + 1, int(edges_y[si + 1]))
        sl = mask[sy0:sy1, :]
        if sl.size > 0 and sl.any():
            c_idx = np.where(sl.any(axis=0))[0]
            width_prof[si] = float(c_idx[-1] - c_idx[0] + 1) / float(W)

    # 固定人体高度 12 段分布（直接编码衣长/裙长/靴筒高度）
    mass_prof = np.zeros(12, dtype=np.float32)
    body_edges = np.linspace(0, H, 13)
    for si in range(12):
        sy0 = int(body_edges[si])
        sy1 = max(sy0 + 1, int(body_edges[si + 1]))
        mass_prof[si] = float(fg_prob[sy0:sy1, :].mean())

    # 8 段中空分叉剖面（精准区分裤腿/双靴/双袖披肩 vs 整体连衣裙）
    hollow_prof = np.zeros(8, dtype=np.float32)
    h_edges = np.linspace(y0, y1, 9)
    for si in range(8):
        sy0 = int(h_edges[si])
        sy1 = max(sy0 + 1, int(h_edges[si + 1]))
        sl = mask[sy0:sy1, :]
        if sl.size > 0 and sl.any():
            c_idx = np.where(sl.any(axis=0))[0]
            span = int(c_idx[-1] - c_idx[0] + 1)
            if span >= 3:
                hollow_prof[si] = float(1.0 - sl[:, c_idx[0] : c_idx[-1] + 1].mean())

    ob_geo = np.concatenate(
        [
            np.array(
                [
                    y_min_rel * 1.5,
                    y_max_rel * 1.8,
                    worn_h_rel * 1.7,
                    x_min_rel * 1.1,
                    x_max_rel * 1.1,
                    worn_w_rel * 1.5,
                    area_rel * 1.5,
                    log_ar * 1.3,
                    sym_lr * 1.0,
                    cy_rel * 1.4,
                ],
                dtype=np.float32,
            ),
            q_ratios * 1.4,
            width_prof * 1.25,
            mass_prof * 1.20,
            hollow_prof * 1.25,
        ]
    )

    # --- 人体坐标系 22×16 空间剪影（22行×16列 = 352d） + 外轮廓边缘（352d） = 704d ---
    sil_22x16 = fg_prob.reshape(22, 4, 16, 4).mean(axis=(1, 3))
    s_flat = sil_22x16.reshape(-1)
    egx = np.zeros_like(sil_22x16)
    egy = np.zeros_like(sil_22x16)
    egx[:, 1:-1] = sil_22x16[:, 2:] - sil_22x16[:, :-2]
    egy[1:-1, :] = sil_22x16[2:, :] - sil_22x16[:-2, :]
    e_flat = np.hypot(egx, egy).reshape(-1)
    sn = float(np.linalg.norm(s_flat))
    if sn > 1e-6:
        s_flat = s_flat / sn
    en = float(np.linalg.norm(e_flat))
    if en > 1e-6:
        e_flat = e_flat / en
    ob_sil = np.concatenate([s_flat * 0.72, e_flat * 0.69]).astype(np.float32)
    ovn = float(np.linalg.norm(ob_sil))
    if ovn > 1e-6:
        ob_sil /= ovn

    # --- 前景加权空间 HOG（6×4×8 = 192d，只提取穿在身上衣服本身的纹理与垂坠线条） ---
    gray = (0.299 * rgb_88x64[:, :, 0] + 0.587 * rgb_88x64[:, :, 1] + 0.114 * rgb_88x64[:, :, 2]) / 255.0
    gx = np.zeros_like(gray)
    gy = np.zeros_like(gray)
    gx[:, 1:-1] = gray[:, 2:] - gray[:, :-2]
    gy[1:-1, :] = gray[2:, :] - gray[:-2, :]
    mag = np.hypot(gx, gy) * fg_prob
    ang = (np.arctan2(gy, gx) % math.pi) / math.pi * 8.0
    b0 = np.floor(ang).astype(np.int32) % 8
    b1 = (b0 + 1) % 8
    w1 = ang - np.floor(ang)
    w0 = 1.0 - w1
    ob_hog = np.zeros(192, dtype=np.float32)
    np.add.at(ob_hog, (_OB_CELL_6X4 * 8 + b0).ravel(), (mag * w0).ravel())
    np.add.at(ob_hog, (_OB_CELL_6X4 * 8 + b1).ravel(), (mag * w1).ravel())
    hn = float(np.linalg.norm(ob_hog))
    if hn > 1e-6:
        ob_hog /= hn

    # --- 人体坐标系 22×16 前景去色明暗剪裁结构（352d） ---
    g_22x16 = gray.reshape(22, 4, 16, 4).mean(axis=(1, 3))
    m_22x16 = sil_22x16 > 0.22
    if m_22x16.any():
        mg = float(g_22x16[m_22x16].mean())
        ob_luma = np.where(m_22x16, (g_22x16 - mg) * np.sqrt(np.clip(sil_22x16, 0.0, 1.0)), 0.0).reshape(-1).astype(np.float32)
        ln = float(np.linalg.norm(ob_luma))
        if ln > 1e-6:
            ob_luma /= ln
    else:
        ob_luma = np.zeros(352, dtype=np.float32)

    return {
        "ob_geo": ob_geo.astype(np.float16),
        "ob_sil": ob_sil.astype(np.float16),
        "ob_hog": ob_hog.astype(np.float16),
        "ob_luma": ob_luma.astype(np.float16),
    }


def build_or_load_onbody_cache(
    cache_path: Path = ONBODY_VISUAL_CACHE_PATH,
    details_dir: Path = IMAGES_DETAILS_DIR,
    force_rebuild: bool = False,
) -> dict[str, Any]:
    """加载或构建全部基础服装的上身实拍图视觉特征缓存（按部位中值背景差分提取）。"""
    empty_out = {
        "ids": np.array([], dtype="<U12"),
        "id_to_idx": {},
        "ob_geo": np.zeros((0, 50), dtype=np.float32),
        "ob_sil": np.zeros((0, 704), dtype=np.float32),
        "ob_hog": np.zeros((0, 192), dtype=np.float32),
        "ob_luma": np.zeros((0, 352), dtype=np.float32),
    }
    webp_files = sorted(details_dir.glob("*.webp")) if details_dir.exists() else []
    expected_count = len(list_image_stems("details")) if details_dir == IMAGES_DETAILS_DIR else len(webp_files)

    if not force_rebuild and cache_path.exists():
        try:
            z = np.load(cache_path, allow_pickle=False)
            ver = int(z["version"]) if "version" in z.files else 0
            ids_arr = z["ids"]
            if ver == ONBODY_CACHE_VERSION and (expected_count == 0 or abs(len(ids_arr) - expected_count) <= 120):
                return {
                    "ids": ids_arr,
                    "id_to_idx": {str(x): i for i, x in enumerate(ids_arr)},
                    "ob_geo": z["ob_geo"].astype(np.float32),
                    "ob_sil": z["ob_sil"].astype(np.float32),
                    "ob_hog": z["ob_hog"].astype(np.float32),
                    "ob_luma": z["ob_luma"].astype(np.float32),
                }
        except Exception:
            pass

    if expected_count == 0 or not CLOTHES_JSON.exists():
        return empty_out

    # 映射 base_id -> category_id
    id_to_cat: dict[str, str] = {}
    try:
        for c in json.loads(CLOTHES_JSON.read_text(encoding="utf-8")):
            id_to_cat[str(c["id"])] = str(c.get("category_id") or "")
    except Exception:
        return empty_out

    by_cat: dict[str, list[Path]] = {}
    for p in webp_files:
        cat = id_to_cat.get(p.stem)
        if cat:
            by_cat.setdefault(cat, []).append(p)

    def _load_rgb(p: Path) -> tuple[str, np.ndarray | None]:
        try:
            with Image.open(p) as im:
                im_s = im.convert("RGB").resize((64, 88), Image.Resampling.BILINEAR)
                return p.stem, np.asarray(im_s, dtype=np.float32)
        except Exception:
            return p.stem, None

    ids_list: list[str] = []
    geo_list: list[np.ndarray] = []
    sil_list: list[np.ndarray] = []
    hog_list: list[np.ndarray] = []
    luma_list: list[np.ndarray] = []

    with ThreadPoolExecutor(max_workers=8) as pool:
        for cat, paths in by_cat.items():
            loaded: list[tuple[str, np.ndarray]] = []
            for cid, arr in pool.map(_load_rgb, paths):
                if arr is not None:
                    loaded.append((cid, arr))
            if not loaded:
                continue
            # 采样最多 64 张计算该部位的摄影棚+素体中值背景（CIELAB）
            step = max(1, len(loaded) // 64)
            sample_rgb = np.stack([x[1] for x in loaded[::step][:64]], axis=0)
            med_rgb = np.median(sample_rgb, axis=0).astype(np.float32)
            med_lab = rgb_uint8_to_lab(med_rgb)

            for cid, arr in loaded:
                feat = _extract_onbody_features_from_rgb(arr, med_lab)
                if feat is None:
                    continue
                ids_list.append(cid)
                geo_list.append(feat["ob_geo"])
                sil_list.append(feat["ob_sil"])
                hog_list.append(feat["ob_hog"])
                luma_list.append(feat["ob_luma"])

    if not ids_list:
        return empty_out

    ids_np = np.array(ids_list, dtype="<U12")
    geo_np = np.stack(geo_list, axis=0)
    sil_np = np.stack(sil_list, axis=0)
    hog_np = np.stack(hog_list, axis=0)
    luma_np = np.stack(luma_list, axis=0)

    try:
        cache_path.parent.mkdir(parents=True, exist_ok=True)
        np.savez_compressed(
            cache_path,
            version=np.int32(ONBODY_CACHE_VERSION),
            ids=ids_np,
            ob_geo=geo_np,
            ob_sil=sil_np,
            ob_hog=hog_np,
            ob_luma=luma_np,
        )
    except Exception:
        pass

    return {
        "ids": ids_np,
        "id_to_idx": {str(x): i for i, x in enumerate(ids_np)},
        "ob_geo": geo_np.astype(np.float32),
        "ob_sil": sil_np.astype(np.float32),
        "ob_hog": hog_np.astype(np.float32),
        "ob_luma": luma_np.astype(np.float32),
    }


# ---------------------------------------------------------------------------
# 3. 混合部位防错位子类保护（仅防裙/裤、伞/玩偶、眼镜/面具等明显形制冲突）
# ---------------------------------------------------------------------------

_GUARD_CONCEPTS: list[tuple[str, tuple[str, ...]]] = [
    ("hair_twintail", ("双马尾", "双辫", "双股", "twintail", "pigtail", "twin braid")),
    ("hair_ponytail", ("马尾", "单辫", "麻花辫", "高马尾", "低马尾", "ponytail", "braid")),
    ("hair_bun", ("丸子", "盘发", "发髻", "包头", "bun", "updo", "chignon")),
    ("hair_short", ("短发", "齐耳", "波波", "bob", "short hair", "pixie")),
    ("coat_cape", ("披肩", "斗篷", "披风", "cape", "cloak", "shawl", "mantle")),
    ("coat_jacket", ("夹克", "西装", "风衣", "大衣", "开衫", "外套", "jacket", "blazer", "trench", "cardigan", "coat")),
    ("top_sleeveless", ("吊带", "抹胸", "背心", "无袖", "camisole", "tank", "sleeveless", "tube top")),
    ("top_longsleeve", ("长袖", "衬衫", "毛衣", "卫衣", "针织衫", "shirt", "sweater", "hoodie", "long sleeve")),
    ("sub_skirt", ("裙", "百褶", "纱裙", "蓬蓬", "skirt", "pleated", "tutu")),
    ("sub_pants", ("长裤", "西裤", "牛仔裤", "阔腿裤", "喇叭裤", "背带裤", "工装裤", "裤", "pants", "trousers", "jeans", "slacks")),
    ("sub_shorts", ("短裤", "热裤", "灯笼裤", "五分裤", "shorts", "bloomers")),
    ("shoe_boot", ("长靴", "过膝靴", "中筒靴", "马丁靴", "短靴", "靴", "boot", "boots")),
    ("shoe_sandal", ("凉鞋", "拖鞋", "sandal", "slipper")),
    ("shoe_heel", ("高跟", "玛丽珍", "单鞋", "heel", "mary jane", "pump")),
    ("shoe_sneaker", ("运动鞋", "帆布鞋", "板鞋", "sneaker", "trainer")),
    ("hairacc_crown", ("皇冠", "王冠", "发冠", "冠冕", "crown", "tiara", "diadem")),
    ("hairacc_bow", ("蝴蝶结", "丝带", "发带", "bow", "ribbon", "headband")),
    ("hairacc_flower", ("花环", "发花", "wreath", "garland")),
    ("hairacc_clip", ("发卡", "发夹", "发簪", "hairpin", "clip", "barrette")),
    ("hat_beret", ("贝雷帽", "beret")),
    ("hat_wide", ("礼帽", "宽檐帽", "草帽", "遮阳帽", "女巫帽", "top hat", "sun hat", "witch hat", "wide brim")),
    ("hat_veil", ("头纱", "面纱", "veil")),
    ("hand_umbrella", ("伞", "阳伞", "油纸伞", "umbrella", "parasol")),
    ("hand_wand", ("权杖", "法杖", "魔杖", "手杖", "杖", "wand", "staff", "scepter", "cane")),
    ("hand_lantern", ("提灯", "花灯", "灯笼", "烛台", "lantern", "lamp")),
    ("hand_fan", ("折扇", "团扇", "羽扇", "fan")),
    ("hand_bag", ("提篮", "花篮", "手提包", "小包", "bag", "basket", "purse", "satchel", "handbag")),
    ("hand_plush", ("玩偶", "小熊", "兔偶", "布偶", "娃娃", "plush", "doll", "teddy", "bear")),
    ("hand_instrument", ("琴", "笛", "琵琶", "提琴", "竖琴", "乐器", "violin", "harp", "flute", "lute", "guitar")),
    ("face_glasses", ("眼镜", "墨镜", "镜片", "单片镜", "glasses", "spectacles", "monocle", "sunglasses")),
    ("face_mask", ("面具", "眼罩", "半面", "mask", "eyepatch")),
    ("back_wing", ("羽翼", "翅膀", "蝶翼", "翼", "翅", "wing", "wings")),
    ("back_cape", ("披风", "斗篷", "披肩", "cape", "cloak", "shawl", "mantle")),
    ("back_bow", ("蝴蝶结", "大蝴蝶结", "bow")),
]

_COMPILED_GUARDS: list[tuple[str, re.Pattern[str] | None, tuple[str, ...]]] = []
for _cname, _kws in _GUARD_CONCEPTS:
    _en_kws = [k for k in _kws if k.isascii()]
    _zh_kws = tuple(k for k in _kws if not k.isascii())
    _en_re = re.compile(r"\b(?:" + "|".join(re.escape(k) for k in _en_kws) + r")") if _en_kws else None
    _COMPILED_GUARDS.append((_cname, _en_re, _zh_kws))

MUTUALLY_EXCLUSIVE_SUBTYPES: dict[str, list[tuple[str, str]]] = {
    "1": [
        ("hair_short", "hair_twintail"),
        ("hair_short", "hair_ponytail"),
        ("hair_bun", "hair_twintail"),
    ],
    "3": [("coat_cape", "coat_jacket")],
    "4": [("top_sleeveless", "top_longsleeve")],
    "5": [("sub_skirt", "sub_pants"), ("sub_skirt", "sub_shorts")],
    "7": [
        ("shoe_boot", "shoe_sandal"),
        ("shoe_boot", "shoe_heel"),
        ("shoe_boot", "shoe_sneaker"),
        ("shoe_sandal", "shoe_sneaker"),
    ],
    "101": [
        ("hairacc_crown", "hairacc_bow"),
        ("hairacc_crown", "hairacc_clip"),
        ("hairacc_flower", "hairacc_clip"),
    ],
    "102": [
        ("hat_beret", "hat_wide"),
        ("hat_beret", "hat_veil"),
        ("hat_wide", "hat_veil"),
    ],
    "114": [
        ("hand_umbrella", "hand_wand"),
        ("hand_umbrella", "hand_bag"),
        ("hand_umbrella", "hand_plush"),
        ("hand_umbrella", "hand_fan"),
        ("hand_umbrella", "hand_instrument"),
        ("hand_wand", "hand_bag"),
        ("hand_wand", "hand_plush"),
        ("hand_lantern", "hand_plush"),
        ("hand_instrument", "hand_plush"),
        ("hand_instrument", "hand_bag"),
    ],
    "108": [("face_glasses", "face_mask")],
    "111": [("back_wing", "back_cape"), ("back_bow", "back_wing")],
}

# 纯视觉观感主导的分部位权重：(shape_版型轮廓, struct_剪裁光影结构, color_色盘色彩, rarity_星级精细度)
# 注意：完全不引入游戏打分用的属性/标签因子，避免数值标签干扰真实穿搭观感！
CATEGORY_VISUAL_WEIGHTS: dict[str, tuple[float, float, float, float]] = {
    # 发型：发丝轮廓与刘海/卷度结构占绝对主导，发色/可染性次之
    "1": (0.43, 0.25, 0.27, 0.05),
    # 连衣裙 / 外套 / 上衣 / 下装：整体版型 + 剪裁层次光影 + 色盘
    "2": (0.41, 0.26, 0.28, 0.05),
    "3": (0.42, 0.26, 0.27, 0.05),
    "4": (0.41, 0.26, 0.28, 0.05),
    "5": (0.44, 0.25, 0.26, 0.05),
    # 袜子 / 鞋子 / 手套：长度比例与鞋型轮廓极关键
    "6": (0.43, 0.24, 0.29, 0.04),
    "7": (0.43, 0.25, 0.27, 0.05),
    "107": (0.42, 0.24, 0.29, 0.05),
    # 造型大饰品：帽子/面饰/背饰/手持物
    "102": (0.44, 0.26, 0.25, 0.05),
    "108": (0.45, 0.26, 0.24, 0.05),
    "111": (0.44, 0.26, 0.25, 0.05),
    "114": (0.45, 0.27, 0.23, 0.05),
}
DEFAULT_ACCESSORY_WEIGHTS = (0.38, 0.24, 0.32, 0.06)


DEFAULT_MATCH_WEIGHTS: dict[str, int] = {
    "shape": 42,
    "struct": 26,
    "color": 27,
    "rarity": 5,
    "style_tag": 0,
}

DEFAULT_MAKEUP_WEIGHTS: dict[str, int] = {
    "color": 46,
    "shape": 28,
    "texture": 20,
    "meta": 6,
}

# 妆容 5 部位默认自适应权重：(color_妆色, shape_妆形落位, texture_浓淡光影质感, meta_星级风格弱参考)
MAKEUP_CAT_WEIGHTS: dict[int, tuple[float, float, float, float]] = {
    1: (0.42, 0.32, 0.20, 0.06),  # 底妆：眼影腮红面纹色系 + 落位范围 + 浓淡均衡
    2: (0.34, 0.40, 0.20, 0.06),  # 眉妆：眉形弧度与粗细落位最强
    3: (0.28, 0.38, 0.28, 0.06),  # 睫毛：卷翘分布与浓密质感最强
    4: (0.52, 0.22, 0.20, 0.06),  # 美瞳：瞳色色系与高光花纹最强
    5: (0.54, 0.18, 0.22, 0.06),  # 唇妆：唇色色系与水光/哑光质感最强
}


def _rarity_num(raw: Any) -> int:
    if raw == 8:
        return 6
    if isinstance(raw, int) and 1 <= raw <= 5:
        return raw
    return 3


# ---------------------------------------------------------------------------
# 4. 视觉观感主导的智能平替推荐引擎（v3）+ 可插拔外层双因子重排
# ---------------------------------------------------------------------------

DUAL_FACTOR_DEFAULT_BLEND: tuple[float, float, float, float] = (0.60, 0.18, 0.12, 0.10)  # (old, attr, sem, geo)
DEFAULT_OUTER_WEIGHTS: dict[str, int] = {"old": 60, "dual": 30, "geo": 10}
DUAL_FACTOR_POOL_SIZE = 80
CROSS_PREFILTER_K = 40
CROSS_PENALTY_ACCESSORY = 0.92
CROSS_PENALTY_GARMENT = 0.88
ONE_FOR_TWO_PENALTY = 0.90
TWO_FOR_ONE_PENALTY = 0.90
COMBO_TRIGGER_SCORE = 0.55
COMBO_PENALTY = 0.85
ACCESSORY_CAT_IDS: frozenset[str] = frozenset(str(i) for i in range(101, 118))
GARMENT_CROSS_CAT_IDS: frozenset[str] = frozenset(("2", "4", "5"))
_SEM_CAL_FALLBACK: tuple[float, float] = (0.55, 0.12)
_ATTR_CAL_FALLBACK: tuple[float, float] = (0.0, 0.15)
_GEO_CAL_FALLBACK: tuple[float, float] = (0.76, 0.09)
_REFRESH_BAND_DELTA = 0.03
SLOT_ORDER: tuple[str, ...] = ("overall", "shape", "color", "attr", "sem", "geo", "dye")
_REQUIRED_FACTOR_KEYS: tuple[str, ...] = (
    "data_version",
    "sem_icon_ids",
    "sem_icon_q",
    "sem_icon_scale",
    "sem_icon_gray_q",
    "sem_icon_gray_scale",
    "sem_detail_ids",
    "sem_detail_q",
    "sem_detail_scale",
    "attr_icon_ids",
    "attr_icon_q",
    "attr_icon_lo",
    "attr_icon_scale",
    "attr_detail_ids",
    "attr_detail_q",
    "attr_detail_lo",
    "attr_detail_scale",
    "attr_tag_scope",
    "cal_categories",
    "sem_cal_mu",
    "sem_cal_sd",
    "attr_cal_mu",
    "attr_cal_sd",
)


@dataclass(frozen=True)
class OuterFactor:
    """可插拔外层重排因子（名称、权重、算分函数）。"""

    name: str
    weight: float
    score_fn: Callable[[str, str, str, str, str], float]


def _l2_normalize_rows(mat: np.ndarray) -> np.ndarray:
    norms = np.linalg.norm(mat, axis=1, keepdims=True)
    return (mat / np.maximum(norms, 1e-8)).astype(np.float32, copy=False)


def _calibrate_score(raw_s: float, mu: float, sd: float) -> float:
    safe_sd = sd if sd > 1e-6 else 1e-6
    z = (raw_s - mu) / safe_sd - 1.6
    expo = max(-50.0, min(50.0, -1.1 * z))
    return 1.0 / (1.0 + math.exp(expo))


def _read_local_game_version(meta_path: Path = META_JSON) -> str:
    if not meta_path.is_file():
        return ""
    try:
        obj = json.loads(meta_path.read_text(encoding="utf-8"))
        if isinstance(obj, dict):
            return str(obj.get("game_version") or "").strip()
    except Exception:
        pass
    return ""


def _resample_curve(vec: np.ndarray, out_len: int) -> np.ndarray:
    """Linearly resample a 1D geometry width curve to out_len."""
    src_len = int(vec.shape[0])
    if src_len == out_len:
        return vec.astype(np.float32, copy=False)
    if src_len <= 1:
        return np.full(out_len, float(vec[0]) if src_len == 1 else 0.0, dtype=np.float32)
    x_old = np.linspace(0.0, 1.0, src_len, dtype=np.float32)
    x_new = np.linspace(0.0, 1.0, out_len, dtype=np.float32)
    return np.interp(x_new, x_old, vec.astype(np.float32, copy=False)).astype(np.float32)


def _hue_coord_sim(lab_a: np.ndarray | None, lab_b: np.ndarray | None) -> float:
    """CIELAB hue coordination score in [0, 1] for C2/C4."""
    if lab_a is None or lab_b is None:
        return 0.5
    ca = float(math.hypot(float(lab_a[1]), float(lab_a[2])))
    cb = float(math.hypot(float(lab_b[1]), float(lab_b[2])))
    if ca < 12.0 or cb < 12.0:
        # Neutral colors (black/white/grey) pair well with everything
        return 0.85
    ha = math.atan2(float(lab_a[2]), float(lab_a[1]))
    hb = math.atan2(float(lab_b[2]), float(lab_b[1]))
    dh = abs(ha - hb)
    if dh > math.pi:
        dh = 2.0 * math.pi - dh
    deg = math.degrees(dh)
    if deg <= 30.0:
        return 0.95  # Monochromatic / same family
    if deg <= 60.0:
        return 0.85  # Analogous
    if deg <= 110.0:
        return 0.65 - (deg - 60.0) / 50.0 * 0.25
    # Clashing region (>110 deg) softened near complementary (180 deg)
    if deg >= 165.0:
        return 0.55
    return max(0.20, 0.40 - (deg - 110.0) / 55.0 * 0.20)


def _normalize_outer_weights(
    outer_weights: dict[str, Any] | None,
    default_blend: tuple[float, float, float, float] = DUAL_FACTOR_DEFAULT_BLEND,
) -> tuple[float, float, float, float]:
    """Return (w_old, w_attr, w_sem, w_geo) summing to 1.0."""
    if isinstance(outer_weights, dict):
        try:
            o = max(0.0, float(outer_weights["old"] if outer_weights.get("old") is not None else DEFAULT_OUTER_WEIGHTS["old"]))
            d = max(0.0, float(outer_weights["dual"] if outer_weights.get("dual") is not None else DEFAULT_OUTER_WEIGHTS["dual"]))
            g = max(0.0, float(outer_weights["geo"] if outer_weights.get("geo") is not None else DEFAULT_OUTER_WEIGHTS["geo"]))
            tot = o + d + g
            if tot > 1e-6:
                return (o / tot, (d / tot) * 0.6, (d / tot) * 0.4, g / tot)
        except Exception:
            pass
    tot = sum(default_blend)
    if tot > 1e-6:
        return (
            default_blend[0] / tot,
            default_blend[1] / tot,
            default_blend[2] / tot,
            default_blend[3] / tot,
        )
    return DUAL_FACTOR_DEFAULT_BLEND


def _build_custom_hints(target_item: dict[str, Any]) -> list[str]:
    """Build 4-language customization hints (A4) from custom_raw; empty if all defaults."""
    raw = target_item.get("custom_raw")
    if not isinstance(raw, dict):
        return []
    hints: list[str] = []
    scale = raw.get("scale")
    if isinstance(scale, (list, tuple)) and len(scale) >= 3:
        sx, sy, sz = float(scale[0]), float(scale[1]), float(scale[2])
        if abs(sx - 1.0) > 0.02 or abs(sy - 1.0) > 0.02 or abs(sz - 1.0) > 0.02:
            if abs(sx - sy) < 0.02 and abs(sy - sz) < 0.02:
                pct = int(round(sx * 100))
                if pct > 100:
                    hints.append(ui_text(f"需放大到 {pct}%", f"需放大到 {pct}%", f"Scale up to {pct}%", f"{pct}%に拡大"))
                else:
                    hints.append(ui_text(f"需缩小到 {pct}%", f"需縮小到 {pct}%", f"Scale down to {pct}%", f"{pct}%に縮小"))
            else:
                hints.append(ui_text(
                    f"原搭配已缩放 X {int(round(sx*100))}% / Y {int(round(sy*100))}% / Z {int(round(sz*100))}%",
                    f"原搭配已縮放 X {int(round(sx*100))}% / Y {int(round(sy*100))}% / Z {int(round(sz*100))}%",
                    f"Original scaled X {int(round(sx*100))}% / Y {int(round(sy*100))}% / Z {int(round(sz*100))}%",
                    f"元コーデ拡大縮小 X {int(round(sx*100))}% / Y {int(round(sy*100))}% / Z {int(round(sz*100))}%",
                ))
    trans = raw.get("translation")
    if isinstance(trans, (list, tuple)) and len(trans) >= 3:
        tx, ty, tz = float(trans[0]), float(trans[1]), float(trans[2])
        if abs(tx) > 0.01 or abs(ty) > 0.01 or abs(tz) > 0.01:
            hints.append(ui_text(
                f"原搭配位移 X {tx:+.1f} / Y {ty:+.1f} / Z {tz:+.1f}，穿上后自行调整",
                f"原搭配位移 X {tx:+.1f} / Y {ty:+.1f} / Z {tz:+.1f}，穿上後自行調整",
                f"Original offset X {tx:+.1f} / Y {ty:+.1f} / Z {tz:+.1f}; adjust after wearing",
                f"元コーデ位置調整 X {tx:+.1f} / Y {ty:+.1f} / Z {tz:+.1f}（着用後に調整）",
            ))
    rot = raw.get("rotation")
    if isinstance(rot, (list, tuple)) and len(rot) >= 3:
        rx, ry, rz = float(rot[0]), float(rot[1]), float(rot[2])
        mags = [(abs(rx), rx, "X"), (abs(ry), ry, "Y"), (abs(rz), rz, "Z")]
        max_m, max_v, max_ax = max(mags, key=lambda t: t[0])
        if max_m > 0.5:
            deg = int(round(max_v))
            hints.append(ui_text(
                f"原搭配已旋转 {deg:+d}°（{max_ax}轴），穿上后自行调整",
                f"原搭配已旋轉 {deg:+d}°（{max_ax}軸），穿上後自行調整",
                f"Original rotated {deg:+d}° ({max_ax}); adjust after wearing",
                f"元コーデ回転 {deg:+d}°（{max_ax}軸・着用後に調整）",
            ))
    return hints


class _DualFactorCache:
    """
    外层多因子预计算缓存（DINOv2 气质向量 + SigLIP 零样本属性表 + 几何轮廓曲线）。
    懒加载：仅在首次 recommend() 时读取；缺失、损坏或版本不匹配时静默降级为纯旧算法。
    兼容读取无 geo 字段的 3.0.3 旧缓存（此时几何分取中性 0.5 且不报错）。
    """

    def __init__(
        self,
        *,
        blend_old: float,
        sem_icon: np.ndarray,
        sem_icon_gray: np.ndarray,
        sem_icon_idx: dict[str, int],
        sem_detail: np.ndarray,
        sem_detail_idx: dict[str, int],
        attr_norm: dict[tuple[str, str], np.ndarray],
        attr_univ_raw: dict[str, np.ndarray],
        attr_univ_norm: dict[str, np.ndarray],
        attr_tag_zh: list[str],
        attr_tag_en: list[str],
        attr_univ_cols: np.ndarray,
        cal_table: dict[str, tuple[float, float, float, float]],
        geo_cal_table: dict[str, tuple[float, float]],
        weight_attr: float,
        weight_sem: float,
        weight_geo: float,
        has_geo: bool = False,
        geo_idx: dict[str, int] | None = None,
        geo_curve_raw: np.ndarray | None = None,
        geo_curve_n: np.ndarray | None = None,
        geo_scalars_n: np.ndarray | None = None,
    ) -> None:
        self.blend_old = float(blend_old)
        self.weight_attr = float(weight_attr)
        self.weight_sem = float(weight_sem)
        self.weight_geo = float(weight_geo)
        self.has_geo = bool(has_geo)
        self._sem_icon = sem_icon
        self._sem_icon_gray = sem_icon_gray
        self._sem_icon_idx = sem_icon_idx
        self._sem_detail = sem_detail
        self._sem_detail_idx = sem_detail_idx
        self._attr_norm = attr_norm
        self._attr_univ_raw = attr_univ_raw
        self._attr_univ_norm = attr_univ_norm
        self._attr_tag_zh = attr_tag_zh
        self._attr_tag_en = attr_tag_en
        self._attr_univ_cols = attr_univ_cols
        self._cal_table = cal_table
        self._geo_cal_table = geo_cal_table
        self._geo_idx = geo_idx or {}
        self._geo_curve_raw = geo_curve_raw
        self._geo_curve_n = geo_curve_n
        self._geo_scalars_n = geo_scalars_n
        self.outer_factors: tuple[OuterFactor, ...] = (
            OuterFactor(name="attr", weight=float(weight_attr), score_fn=self.score_attr),
            OuterFactor(name="sem", weight=float(weight_sem), score_fn=self.score_sem),
            OuterFactor(name="geo", weight=float(weight_geo), score_fn=self.score_geo),
        )

    @classmethod
    def try_load(
        cls,
        all_clothes: list[dict[str, Any]],
        data_dir: Path = DATA_DIR,
        meta_path: Path = META_JSON,
    ) -> "_DualFactorCache | None":
        try:
            local_ver = _read_local_game_version(meta_path)
            cache_path: Path | None = None
            if local_ver:
                exact = data_dir / f"factor_cache_{local_ver}.npz"
                if exact.is_file():
                    cache_path = exact
            if cache_path is None:
                cands = sorted(data_dir.glob("factor_cache_*.npz"))
                if cands:
                    cache_path = cands[-1]
            if cache_path is None or not cache_path.is_file():
                return None

            with np.load(cache_path, allow_pickle=True) as z:
                missing = [k for k in _REQUIRED_FACTOR_KEYS if k not in z.files]
                if missing:
                    return None
                cache_ver = str(z["data_version"].item()).strip()
                ver_ok = (
                    (not local_ver)
                    or (cache_ver == local_ver)
                    or (local_ver in ("3.0.3", "3.0.4") and cache_ver in ("3.0.2", "3.0.3", "3.0.4"))
                )
                if not ver_ok:
                    return None

                if "blend" in z.files:
                    b_arr = np.asarray(z["blend"], dtype=np.float32).reshape(-1)
                    if b_arr.size >= 4:
                        blend_old, w_attr, w_sem, w_geo = float(b_arr[0]), float(b_arr[1]), float(b_arr[2]), float(b_arr[3])
                    elif b_arr.size >= 3:
                        # Legacy 3.0.3 cache: keep Section 0 A-plan default proportions
                        blend_old, w_attr, w_sem, w_geo = DUAL_FACTOR_DEFAULT_BLEND
                    else:
                        blend_old, w_attr, w_sem, w_geo = DUAL_FACTOR_DEFAULT_BLEND
                else:
                    blend_old, w_attr, w_sem, w_geo = DUAL_FACTOR_DEFAULT_BLEND

                # --- 气质向量反量化 + L2 归一化 ---
                sem_icon_ids = [str(x) for x in z["sem_icon_ids"]]
                sem_icon_idx = {vid: i for i, vid in enumerate(sem_icon_ids)}
                sem_icon = _l2_normalize_rows(
                    z["sem_icon_q"].astype(np.float32) * z["sem_icon_scale"].astype(np.float32)
                )
                sem_icon_gray = _l2_normalize_rows(
                    z["sem_icon_gray_q"].astype(np.float32) * z["sem_icon_gray_scale"].astype(np.float32)
                )
                sem_detail_ids = [str(x) for x in z["sem_detail_ids"]]
                sem_detail_idx = {bid: i for i, bid in enumerate(sem_detail_ids)}
                sem_detail = _l2_normalize_rows(
                    z["sem_detail_q"].astype(np.float32) * z["sem_detail_scale"].astype(np.float32)
                )

                # --- 属性表反量化 + 启动期一次性融合与同部位 z 标准化 ---
                attr_icon_ids = [str(x) for x in z["attr_icon_ids"]]
                attr_icon_idx = {vid: i for i, vid in enumerate(attr_icon_ids)}
                attr_icon = (
                    z["attr_icon_q"].astype(np.float32) * z["attr_icon_scale"].astype(np.float32)
                    + z["attr_icon_lo"].astype(np.float32)
                )
                attr_detail_ids = [str(x) for x in z["attr_detail_ids"]]
                attr_detail_idx = {bid: i for i, bid in enumerate(attr_detail_ids)}
                attr_detail = (
                    z["attr_detail_q"].astype(np.float32) * z["attr_detail_scale"].astype(np.float32)
                    + z["attr_detail_lo"].astype(np.float32)
                )
                attr_scopes = [str(x) for x in z["attr_tag_scope"]]
                attr_tag_zh = [str(x) for x in z["attr_tag_zh"]] if "attr_tag_zh" in z.files else [""] * len(attr_scopes)
                attr_tag_en = [str(x) for x in z["attr_tag_en"]] if "attr_tag_en" in z.files else [""] * len(attr_scopes)

                # --- 按部位校准表 ---
                cal_cats = [str(x) for x in z["cal_categories"]]
                sem_mu_arr = z["sem_cal_mu"].astype(np.float32)
                sem_sd_arr = z["sem_cal_sd"].astype(np.float32)
                attr_mu_arr = z["attr_cal_mu"].astype(np.float32)
                attr_sd_arr = z["attr_cal_sd"].astype(np.float32)
                cal_table: dict[str, tuple[float, float, float, float]] = {}
                for i, cid in enumerate(cal_cats):
                    cal_table[cid] = (
                        float(sem_mu_arr[i]),
                        float(sem_sd_arr[i]),
                        float(attr_mu_arr[i]),
                        float(attr_sd_arr[i]),
                    )

                # --- 可选几何曲线特征（兼容无 geo 的旧版 3.0.3 缓存）---
                has_geo = False
                geo_idx: dict[str, int] = {}
                geo_curve_raw: np.ndarray | None = None
                geo_curve_n: np.ndarray | None = None
                geo_scalars_n: np.ndarray | None = None
                geo_cal_table: dict[str, tuple[float, float]] = {}
                if all(k in z.files for k in ("geo_ids", "geo_curve", "geo_scalars")):
                    g_ids = [str(x) for x in z["geo_ids"]]
                    geo_idx = {vid: i for i, vid in enumerate(g_ids)}
                    geo_curve_raw = z["geo_curve"].astype(np.float32)
                    geo_curve_n = _l2_normalize_rows(geo_curve_raw)
                    g_sc = z["geo_scalars"].astype(np.float32)
                    g_std = g_sc.std(axis=0)
                    g_std = np.where(g_std > 1e-6, g_std, 1.0).astype(np.float32)
                    geo_scalars_n = (g_sc / g_std).astype(np.float32)
                    if "geo_cal_mu" in z.files and "geo_cal_sd" in z.files:
                        g_mu = z["geo_cal_mu"].astype(np.float32)
                        g_sd = z["geo_cal_sd"].astype(np.float32)
                        for i, cid in enumerate(cal_cats):
                            if i < g_mu.size and i < g_sd.size:
                                geo_cal_table[cid] = (float(g_mu[i]), float(g_sd[i]))
                    has_geo = True

            # 按部位预计算融合属性画像并做 z 标准化 + [-3, 3] 截断 + L2 归一
            def _fuse_attr_row(vid: str, base_id: str) -> np.ndarray | None:
                ii = attr_icon_idx.get(vid)
                di = attr_detail_idx.get(base_id)
                if ii is not None and di is not None:
                    return 0.6 * attr_icon[ii] + 0.4 * attr_detail[di]
                if ii is not None:
                    return attr_icon[ii]
                if di is not None:
                    return attr_detail[di]
                return None

            base_rows_by_cat: dict[str, list[np.ndarray]] = {}
            all_vids_by_cat: dict[str, list[tuple[str, np.ndarray]]] = {}
            cat_names: dict[str, str] = {}
            attr_univ_raw: dict[str, np.ndarray] = {}
            univ_cols = np.array(
                [ci for ci, sc in enumerate(attr_scopes) if sc.startswith("universal")],
                dtype=np.int32,
            )

            for item in all_clothes:
                cat_id = str(item.get("category_id") or "")
                cat_name = str(item.get("category_name") or "")
                if not cat_id:
                    continue
                if cat_name and cat_id not in cat_names:
                    cat_names[cat_id] = cat_name
                base_id = str(item.get("id") or "")
                if not base_id:
                    continue

                base_row = _fuse_attr_row(base_id, base_id)
                if base_row is not None:
                    base_rows_by_cat.setdefault(cat_id, []).append(base_row)
                    all_vids_by_cat.setdefault(cat_id, []).append((base_id, base_row))
                    if univ_cols.size > 0:
                        attr_univ_raw[base_id] = base_row[univ_cols]

                gu = item.get("glow_up")
                if isinstance(gu, dict) and gu.get("id"):
                    gid = str(gu["id"])
                    grow = _fuse_attr_row(gid, base_id)
                    if grow is not None:
                        all_vids_by_cat.setdefault(cat_id, []).append((gid, grow))
                        if univ_cols.size > 0:
                            attr_univ_raw[gid] = grow[univ_cols]

                for ev in item.get("evolutions") or []:
                    if isinstance(ev, dict) and ev.get("id"):
                        eid = str(ev["id"])
                        erow = _fuse_attr_row(eid, base_id)
                        if erow is not None:
                            all_vids_by_cat.setdefault(cat_id, []).append((eid, erow))
                            if univ_cols.size > 0:
                                attr_univ_raw[eid] = erow[univ_cols]

            attr_norm: dict[tuple[str, str], np.ndarray] = {}
            for cat_id, vid_rows in all_vids_by_cat.items():
                base_rows = base_rows_by_cat.get(cat_id)
                if not base_rows:
                    continue
                cname = cat_names.get(cat_id, "")
                cols = np.array(
                    [
                        ci
                        for ci, sc in enumerate(attr_scopes)
                        if sc.startswith("universal") or (cname and sc == cname)
                    ],
                    dtype=np.int32,
                )
                if cols.size == 0:
                    continue
                base_mat = np.stack([r[cols] for r in base_rows], axis=0).astype(np.float32)
                mean = base_mat.mean(axis=0)
                std = base_mat.std(axis=0)
                std = np.where(std > 1e-6, std, 1.0).astype(np.float32)

                v_mat = np.stack([r[cols] for _, r in vid_rows], axis=0).astype(np.float32)
                z_mat = np.clip((v_mat - mean) / std, -3.0, 3.0)
                z_norm = _l2_normalize_rows(z_mat)
                for row_i, (vid, _) in enumerate(vid_rows):
                    attr_norm[(cat_id, vid)] = z_norm[row_i]

            attr_univ_norm: dict[str, np.ndarray] = {}
            if attr_univ_raw and univ_cols.size > 0:
                u_keys = list(attr_univ_raw.keys())
                u_mat = np.stack([attr_univ_raw[k] for k in u_keys], axis=0).astype(np.float32)
                u_mean = u_mat.mean(axis=0)
                u_std = u_mat.std(axis=0)
                u_std = np.where(u_std > 1e-6, u_std, 1.0).astype(np.float32)
                u_zn = _l2_normalize_rows(np.clip((u_mat - u_mean) / u_std, -3.0, 3.0))
                for idx_k, k in enumerate(u_keys):
                    attr_univ_norm[k] = u_zn[idx_k]

            return cls(
                blend_old=blend_old,
                sem_icon=sem_icon,
                sem_icon_gray=sem_icon_gray,
                sem_icon_idx=sem_icon_idx,
                sem_detail=sem_detail,
                sem_detail_idx=sem_detail_idx,
                attr_norm=attr_norm,
                attr_univ_raw=attr_univ_raw,
                attr_univ_norm=attr_univ_norm,
                attr_tag_zh=attr_tag_zh,
                attr_tag_en=attr_tag_en,
                attr_univ_cols=univ_cols,
                cal_table=cal_table,
                geo_cal_table=geo_cal_table,
                weight_attr=w_attr,
                weight_sem=w_sem,
                weight_geo=w_geo,
                has_geo=has_geo,
                geo_idx=geo_idx,
                geo_curve_raw=geo_curve_raw,
                geo_curve_n=geo_curve_n,
                geo_scalars_n=geo_scalars_n,
            )
        except Exception:
            return None

    def get_sem_vec(self, vid: str, base_id: str) -> tuple[np.ndarray | None, np.ndarray | None, np.ndarray | None]:
        ii = self._sem_icon_idx.get(vid)
        if ii is None:
            ii = self._sem_icon_idx.get(base_id)
        si = self._sem_icon[ii] if ii is not None else None
        sg = self._sem_icon_gray[ii] if ii is not None else None
        di = self._sem_detail_idx.get(base_id)
        sd = self._sem_detail[di] if di is not None else None
        return si, sg, sd

    def get_attr_vec(self, vid: str, base_id: str, cat_id: str = "") -> np.ndarray | None:
        if cat_id:
            v = self._attr_norm.get((cat_id, vid))
            if v is None:
                v = self._attr_norm.get((cat_id, base_id))
            if v is not None:
                return v
        v = self._attr_univ_norm.get(vid)
        if v is None:
            v = self._attr_univ_norm.get(base_id)
        return v

    def get_geo_raw(self, vid: str, base_id: str) -> tuple[np.ndarray | None, np.ndarray | None]:
        if not self.has_geo or self._geo_curve_raw is None or self._geo_scalars_n is None:
            return None, None
        gi = self._geo_idx.get(vid)
        if gi is None:
            gi = self._geo_idx.get(base_id)
        if gi is None:
            return None, None
        return self._geo_curve_raw[gi], self._geo_scalars_n[gi]

    def score_sem_vecs(
        self,
        t_si: np.ndarray | None,
        t_sg: np.ndarray | None,
        t_sd: np.ndarray | None,
        c_si: np.ndarray | None,
        c_sg: np.ndarray | None,
        c_sd: np.ndarray | None,
        cat_id: str,
    ) -> float:
        score_sum = 0.0
        w_sum = 0.0
        if t_si is not None and c_si is not None:
            score_sum += 0.5 * float(np.dot(t_si, c_si))
            if t_sg is not None and c_sg is not None:
                score_sum += 0.3 * float(np.dot(t_sg, c_sg))
            w_sum += 0.8
        if t_sd is not None and c_sd is not None:
            score_sum += 0.2 * float(np.dot(t_sd, c_sd))
            w_sum += 0.2
        if w_sum <= 0.0:
            return 0.5
        raw_sem = score_sum / w_sum
        cal = self._cal_table.get(cat_id)
        mu, sd = (cal[0], cal[1]) if cal is not None else _SEM_CAL_FALLBACK
        return _calibrate_score(raw_sem, mu, sd)

    def score_sem(
        self,
        target_vid: str,
        target_base_id: str,
        cand_vid: str,
        cand_base_id: str,
        cat_id: str,
    ) -> float:
        t_si, t_sg, t_sd = self.get_sem_vec(target_vid, target_base_id)
        c_si, c_sg, c_sd = self.get_sem_vec(cand_vid, cand_base_id)
        return self.score_sem_vecs(t_si, t_sg, t_sd, c_si, c_sg, c_sd, cat_id)

    def score_attr(
        self,
        target_vid: str,
        target_base_id: str,
        cand_vid: str,
        cand_base_id: str,
        cat_id: str,
        cross_category: bool = False,
    ) -> float:
        if cross_category:
            t_vec = self._attr_univ_norm.get(target_vid)
            if t_vec is None:
                t_vec = self._attr_univ_norm.get(target_base_id)
            c_vec = self._attr_univ_norm.get(cand_vid)
            if c_vec is None:
                c_vec = self._attr_univ_norm.get(cand_base_id)
        else:
            t_vec = self.get_attr_vec(target_vid, target_base_id, cat_id)
            c_vec = self.get_attr_vec(cand_vid, cand_base_id, cat_id)
        if t_vec is None or c_vec is None or t_vec.shape != c_vec.shape:
            return 0.5
        raw_attr = float(np.dot(t_vec, c_vec))
        cal = self._cal_table.get(cat_id)
        mu, sd = (cal[2], cal[3]) if cal is not None else _ATTR_CAL_FALLBACK
        return _calibrate_score(raw_attr, mu, sd)

    def score_geo_vecs(
        self,
        t_curve_n: np.ndarray | None,
        t_sc_n: np.ndarray | None,
        c_curve_n: np.ndarray | None,
        c_sc_n: np.ndarray | None,
        cat_id: str,
    ) -> float:
        if t_curve_n is None or c_curve_n is None:
            return 0.5
        curve_sim = float(np.dot(t_curve_n, c_curve_n))
        if t_sc_n is not None and c_sc_n is not None:
            l1 = float(np.mean(np.abs(t_sc_n - c_sc_n)))
            raw_geo = 0.7 * curve_sim + 0.3 * math.exp(-l1)
        else:
            raw_geo = curve_sim
        mu, sd = self._geo_cal_table.get(cat_id, _GEO_CAL_FALLBACK)
        return _calibrate_score(raw_geo, mu, sd)

    def score_geo(
        self,
        target_vid: str,
        target_base_id: str,
        cand_vid: str,
        cand_base_id: str,
        cat_id: str,
    ) -> float:
        if not self.has_geo or self._geo_curve_n is None or self._geo_scalars_n is None:
            return 0.5
        ti = self._geo_idx.get(target_vid)
        if ti is None:
            ti = self._geo_idx.get(target_base_id)
        ci = self._geo_idx.get(cand_vid)
        if ci is None:
            ci = self._geo_idx.get(cand_base_id)
        if ti is None or ci is None:
            return 0.5
        return self.score_geo_vecs(
            self._geo_curve_n[ti],
            self._geo_scalars_n[ti],
            self._geo_curve_n[ci],
            self._geo_scalars_n[ci],
            cat_id,
        )

    def score_components(
        self,
        raw_total: float,
        target_vid: str,
        target_base_id: str,
        cand_vid: str,
        cand_base_id: str,
        cat_id: str,
        outer_weights: dict[str, Any] | None = None,
        cross_category: bool = False,
    ) -> dict[str, float]:
        s_attr = self.score_attr(target_vid, target_base_id, cand_vid, cand_base_id, cat_id, cross_category=cross_category)
        s_sem = self.score_sem(target_vid, target_base_id, cand_vid, cand_base_id, cat_id)
        s_geo = self.score_geo(target_vid, target_base_id, cand_vid, cand_base_id, cat_id)
        w_old, w_attr, w_sem, w_geo = _normalize_outer_weights(
            outer_weights,
            (self.blend_old, self.weight_attr, self.weight_sem, self.weight_geo),
        )
        final = w_old * float(raw_total) + w_attr * s_attr + w_sem * s_sem + w_geo * s_geo
        return {
            "final": float(final),
            "attr": float(s_attr),
            "sem": float(s_sem),
            "geo": float(s_geo),
        }

    def attr_cosine_univ(self, vid_a: str, base_a: str, vid_b: str, base_b: str) -> float:
        va = self._attr_univ_norm.get(vid_a)
        if va is None:
            va = self._attr_univ_norm.get(base_a)
        vb = self._attr_univ_norm.get(vid_b)
        if vb is None:
            vb = self._attr_univ_norm.get(base_b)
        if va is None or vb is None:
            return 0.5
        return float(np.clip((float(np.dot(va, vb)) + 1.0) * 0.5, 0.0, 1.0))

    def tag_label_for_univ_idx(self, univ_pos: int) -> str:
        if 0 <= univ_pos < self._attr_univ_cols.size:
            orig_ci = int(self._attr_univ_cols[univ_pos])
            lang = get_active_ui_lang()
            if lang == "en" and orig_ci < len(self._attr_tag_en) and self._attr_tag_en[orig_ci]:
                return self._attr_tag_en[orig_ci]
            if orig_ci < len(self._attr_tag_zh) and self._attr_tag_zh[orig_ci]:
                return self._attr_tag_zh[orig_ci]
        return ui_text("轮廓细节", "輪廓細節", "silhouette", "シルエット")

    def rerank_score(
        self,
        raw_total: float,
        target_vid: str,
        target_base_id: str,
        cand_vid: str,
        cand_base_id: str,
        cat_id: str,
        outer_weights: dict[str, Any] | None = None,
    ) -> float:
        return self.score_components(
            raw_total, target_vid, target_base_id, cand_vid, cand_base_id, cat_id, outer_weights=outer_weights
        )["final"]


class SubstituteRecommender:
    """
    纯本地视觉观感优先平替引擎（零外部 API）：
    核心优先级：版型轮廓与剪裁光影观感（第一） > 色盘色彩与已解锁染色可达性（第二） > 星级精细度（弱属性）；
    完全去除与肉眼观感弱相关的游戏打分属性/标签因子。
    """

    def __init__(self, wardrobe_store: Any) -> None:
        self.wardrobe_store = wardrobe_store
        self._lock = threading.Lock()
        self._ready = False
        self._visual: dict[str, Any] = {}
        self._onbody: dict[str, Any] = {}
        self._extra_vis: dict[str, dict[str, np.ndarray]] = {}
        self._catalog_sig: int = -1
        self._guard_sets: dict[str, set[str]] = {}
        self._palette_lab_cache: dict[str, dict[str, tuple[list[dict[str, Any]], np.ndarray]]] = {}
        self._geo_scale: np.ndarray = np.ones(62, dtype=np.float32)
        self._ob_geo_scale: np.ndarray = np.ones(50, dtype=np.float32)
        self._dual_factors_loaded = False
        self._dual_factors: _DualFactorCache | None = None

    def warm_up(self) -> None:
        self._ensure_ready()

    def invalidate_cache(self) -> None:
        with self._lock:
            self._ready = False
            self._catalog_sig = -1
            self._extra_vis.clear()
            self._palette_lab_cache.clear()
            self._dual_factors_loaded = False
            self._dual_factors = None

    def _ensure_dual_factors(self) -> _DualFactorCache | None:
        with self._lock:
            if not self._dual_factors_loaded:
                self._dual_factors = _DualFactorCache.try_load(self.wardrobe_store.all_clothes)
                self._dual_factors_loaded = True
            return self._dual_factors

    def _ensure_ready(self) -> None:
        self.wardrobe_store.reload()
        cat_sig = len(self.wardrobe_store.all_clothes)
        with self._lock:
            if not self._ready:
                self._visual = build_or_load_visual_cache()
                if self._visual["geo"].shape[0] > 10:
                    std = self._visual["geo"].std(axis=0)
                    self._geo_scale = np.where(std > 1e-4, std, 1.0).astype(np.float32)
                self._onbody = build_or_load_onbody_cache()
                if self._onbody["ob_geo"].shape[0] > 10:
                    ob_std = self._onbody["ob_geo"].std(axis=0)
                    self._ob_geo_scale = np.where(ob_std > 1e-4, ob_std, 1.0).astype(np.float32)
                self._ready = True
            if self._catalog_sig != cat_sig and cat_sig > 0:
                self._build_guard_index()
                self._catalog_sig = cat_sig

    def _build_guard_index(self) -> None:
        self._guard_sets.clear()
        for c in self.wardrobe_store.all_clothes:
            cid = str(c["id"])
            zh = str(c.get("name") or "")
            en = str(c.get("name_en") or "").lower()
            cset: set[str] = set()
            for cname, en_re, zh_kws in _COMPILED_GUARDS:
                hit = False
                for kw in zh_kws:
                    if kw in zh:
                        hit = True
                        break
                if not hit and en_re is not None and en_re.search(en):
                    hit = True
                if hit:
                    cset.add(cname)
            if cset:
                self._guard_sets[cid] = cset
        self._palette_lab_cache.clear()

    def _get_vis(self, vid: str, is_hair: bool = False) -> dict[str, np.ndarray] | None:
        idx = self._visual["id_to_idx"].get(vid)
        if idx is not None:
            return {
                "geo": self._visual["geo"][idx],
                "sil": self._visual["sil"][idx],
                "hog": self._visual["hog"][idx],
                "luma": self._visual["luma"][idx],
                "lab_hist": self._visual["lab_hist"][idx],
                "dom_lab": self._visual["dom_lab"][idx],
                "dom_w": self._visual["dom_w"][idx],
                "color_stats": self._visual["color_stats"][idx],
            }
        if vid in self._extra_vis:
            return self._extra_vis[vid]
        im = open_pil_image("clothes", f"{vid}.webp")
        if im is not None:
            try:
                with im:
                    im64 = im.convert("RGBA").resize((64, 64), Image.Resampling.BILINEAR)
                    arr = np.asarray(im64, dtype=np.uint8)
                raw = extract_visual_features_from_rgba(arr, is_hair=is_hair)
            except Exception:
                raw = None
            if raw is not None:
                parsed = {k: v.astype(np.float32) for k, v in raw.items()}
                self._extra_vis[vid] = parsed
                return parsed
        return None

    def _get_onbody(self, base_id: str) -> dict[str, np.ndarray] | None:
        idx = self._onbody.get("id_to_idx", {}).get(base_id)
        if idx is None:
            return None
        return {
            "ob_geo": self._onbody["ob_geo"][idx],
            "ob_sil": self._onbody["ob_sil"][idx],
            "ob_hog": self._onbody["ob_hog"][idx],
            "ob_luma": self._onbody["ob_luma"][idx],
        }

    def _onbody_shape_similarity(self, o1: dict[str, np.ndarray], o2: dict[str, np.ndarray]) -> float:
        """人体坐标系上身版型相似度：直接比较穿在身上的衣长/裙长、垂坠廓形、宽窄曲线。"""
        diff = (o1["ob_geo"] - o2["ob_geo"]) / self._ob_geo_scale
        geo_dist = float(np.sqrt(np.mean(diff * diff)))
        s_geo = math.exp(-0.52 * geo_dist * geo_dist)
        s_sil = float(np.clip(np.dot(o1["ob_sil"], o2["ob_sil"]), 0.0, 1.0))
        # 衣长/裙长（y_max_rel 与 worn_h_rel）强约束，防止短裙匹配长拖尾、短靴匹配过膝靴
        len_diff = abs(float(o1["ob_geo"][1] - o2["ob_geo"][1])) / 1.8
        h_diff = abs(float(o1["ob_geo"][2] - o2["ob_geo"][2])) / 1.7
        len_gate = math.exp(-3.2 * len_diff * len_diff - 2.4 * h_diff * h_diff)
        return float(np.clip((0.56 * s_sil + 0.44 * s_geo) * (0.62 + 0.38 * len_gate), 0.0, 1.0))

    def _onbody_structure_similarity(self, o1: dict[str, np.ndarray], o2: dict[str, np.ndarray]) -> float:
        s_hog = float(np.clip(np.dot(o1["ob_hog"], o2["ob_hog"]), 0.0, 1.0))
        luma_dot = float(np.dot(o1["ob_luma"], o2["ob_luma"]))
        s_luma = float(np.clip((luma_dot + 0.25) / 1.25, 0.0, 1.0))
        return float(np.clip(0.56 * s_hog + 0.44 * s_luma, 0.0, 1.0))

    def _get_item_palette_by_tier(self, full: dict[str, Any]) -> dict[str, tuple[list[dict[str, Any]], np.ndarray]]:
        cid = str(full["id"])
        cached = self._palette_lab_cache.get(cid)
        if cached is not None:
            return cached
        by_tier: dict[str, tuple[list[dict[str, Any]], np.ndarray]] = {}
        dp = full.get("dye_palettes")
        if isinstance(dp, dict):
            for tk, plist in dp.items():
                if not isinstance(plist, list):
                    continue
                metas: list[dict[str, Any]] = []
                labs: list[np.ndarray] = []
                for p in plist:
                    if not isinstance(p, dict):
                        continue
                    pid = int(p.get("id", 0) or 0)
                    pname = str(p.get("name") or f"色盘{pid}")
                    for c_obj in p.get("colors") or []:
                        slot = int(c_obj.get("id", 0) or 0)
                        hex_arr = c_obj.get("hex")
                        if not isinstance(hex_arr, list) or not hex_arr:
                            continue
                        hx = "#" + str(hex_arr[0]).lstrip("#").lower()
                        lab = hex_to_lab(hx)
                        if lab is None:
                            continue
                        metas.append(
                            {
                                "tier": tk,
                                "palette_id": pid,
                                "palette_name": pname,
                                "slot": slot,
                                "hex": hx,
                            }
                        )
                        labs.append(lab)
                if metas:
                    by_tier[tk] = (metas, np.stack(labs, axis=0).astype(np.float32))
        self._palette_lab_cache[cid] = by_tier
        return by_tier

    def _is_tier_unlocked(
        self,
        tier: str,
        suit_completed: bool,
        my_glowed: bool,
        my_evo: int,
        max_evo: int,
    ) -> bool:
        if tier == "tier_0":
            return True
        if tier == "tier_1":
            return suit_completed
        if tier == "tier_2":
            return my_glowed
        if tier == "tier_3":
            return my_evo >= 1
        if tier == "tier_4":
            return my_evo >= 2
        if tier == "tier_5":
            return my_evo >= max_evo and max_evo > 0
        return False

    def _collect_unlocked_swatches(
        self,
        full: dict[str, Any],
        suit_completed: bool,
        my_glowed: bool,
        my_evo: int,
        max_evo: int,
    ) -> tuple[list[dict[str, Any]], np.ndarray | None]:
        by_tier = self._get_item_palette_by_tier(full)
        metas: list[dict[str, Any]] = []
        lab_blocks: list[np.ndarray] = []
        for tk, (m_list, l_arr) in by_tier.items():
            if self._is_tier_unlocked(tk, suit_completed, my_glowed, my_evo, max_evo):
                metas.extend(m_list)
                lab_blocks.append(l_arr)
        if not lab_blocks:
            return [], None
        if len(lab_blocks) == 1:
            return metas, lab_blocks[0]
        return metas, np.concatenate(lab_blocks, axis=0)

    def _owned_variants_for(self, full: dict[str, Any], my_rec: dict[str, Any]) -> list[dict[str, Any]]:
        base_id = str(full["id"])
        base_name = str(full.get("name") or "")
        owned_ids = set(str(x) for x in (my_rec.get("owned_icon_ids") or []))
        my_glowed = bool(my_rec.get("glowed_up"))
        my_evo = int(my_rec.get("evolution_stage", 0) or 0)

        known_vids: set[str] = {base_id}
        if isinstance(full.get("glow_up"), dict) and full["glow_up"].get("id"):
            known_vids.add(str(full["glow_up"]["id"]))
        for ev in full.get("evolutions") or []:
            if isinstance(ev, dict) and ev.get("id"):
                known_vids.add(str(ev["id"]))
        use_exact = bool(owned_ids & known_vids)

        variants: list[dict[str, Any]] = [
            {
                "vid": base_id,
                "variant_type": "base",
                "variant_label": "原色",
                "variant_stamp": "",
                "name": base_name,
            }
        ]
        gu = full.get("glow_up")
        if isinstance(gu, dict) and gu.get("id"):
            gid = str(gu["id"])
            if (gid in owned_ids) if use_exact else my_glowed:
                variants.append(
                    {
                        "vid": gid,
                        "variant_type": "glow_up",
                        "variant_label": "焕新",
                        "variant_stamp": "焕",
                        "name": str(gu.get("name") or base_name),
                    }
                )
        evs = full.get("evolutions") or []
        max_evo = max((int(e.get("stage", 0) or 0) for e in evs if isinstance(e, dict)), default=0)
        for ev in evs:
            if not isinstance(ev, dict) or not ev.get("id"):
                continue
            st = int(ev.get("stage", 0) or 0)
            eid = str(ev["id"])
            has_ev = (eid in owned_ids) if use_exact else (my_evo >= st and st > 0)
            if has_ev:
                vtype = f"evo_{st}"
                vlabel = "满进" if (st == max_evo and max_evo >= 3) else f"{st}进"
                variants.append(
                    {
                        "vid": eid,
                        "variant_type": vtype,
                        "variant_label": vlabel,
                        "variant_stamp": vlabel,
                        "name": str(ev.get("name") or base_name),
                    }
                )
        return variants

    def _shape_similarity(
        self,
        v1: dict[str, np.ndarray],
        v2: dict[str, np.ndarray],
        ar_scale_ratio: float = 1.0,
    ) -> float:
        """版型轮廓核心匹配：融合 62 维多向几何剖面 + 20×20 实心剪影与外轮廓边界 + 长宽比/尺幅硬约束。"""
        if abs(ar_scale_ratio - 1.0) > 1e-3 and ar_scale_ratio > 0.05:
            g1 = v1["geo"].copy()
            # geo[0] = log(bh/bw) * 1.55; scaling width/height by sx/sy scales bh/bw by 1/(sx/sy)
            g1[0] = g1[0] + 1.55 * math.log(1.0 / ar_scale_ratio)
        else:
            g1 = v1["geo"]
        diff = (g1 - v2["geo"]) / self._geo_scale
        geo_dist = float(np.sqrt(np.mean(diff * diff)))
        s_geo = math.exp(-0.56 * geo_dist * geo_dist)

        s_sil = float(np.clip(np.dot(v1["sil"], v2["sil"]), 0.0, 1.0))

        # 长宽比 & 占空尺幅双重软门控（严防长短/大小悬殊的误推）
        ar_diff = abs(float(g1[0] - v2["geo"][0])) / 1.55
        sc_diff = abs(float(g1[2] - v2["geo"][2])) / 1.40
        prop_gate = math.exp(-0.68 * ar_diff * ar_diff - 1.4 * sc_diff * sc_diff)

        return float(np.clip((0.54 * s_sil + 0.46 * s_geo) * (0.68 + 0.32 * prop_gate), 0.0, 1.0))

    def _structure_similarity(self, v1: dict[str, np.ndarray], v2: dict[str, np.ndarray]) -> float:
        """剪裁结构与光影层次匹配：融合 64×64 金字塔 HOG + 颜色无关的 16×16 零均值明暗结构图。"""
        s_hog = float(np.clip(np.dot(v1["hog"], v2["hog"]), 0.0, 1.0))
        # 零均值亮度结构点积范围 [-1, 1]，映射到 [0, 1]（强正相关代表领口/腰线/褶皱光影几乎一致）
        luma_dot = float(np.dot(v1["luma"], v2["luma"]))
        s_luma = float(np.clip((luma_dot + 0.25) / 1.25, 0.0, 1.0))
        return float(np.clip(0.58 * s_hog + 0.42 * s_luma, 0.0, 1.0))

    @staticmethod
    def _chroma_hue_gate(lab_a: np.ndarray, lab_b: np.ndarray) -> float:
        """有彩色 vs 黑白灰隔离门控 + 高饱和色相大偏离软惩罚。"""
        ca = float(math.hypot(float(lab_a[1]), float(lab_a[2])))
        cb = float(math.hypot(float(lab_b[1]), float(lab_b[2])))
        if (ca >= 24.0 and cb <= 9.0) or (cb >= 24.0 and ca <= 9.0):
            return 0.76
        if ca >= 18.0 and cb >= 18.0:
            ha = math.atan2(float(lab_a[2]), float(lab_a[1]))
            hb = math.atan2(float(lab_b[2]), float(lab_b[1]))
            dh = abs(ha - hb)
            if dh > math.pi:
                dh = 2.0 * math.pi - dh
            deg = math.degrees(dh)
            if deg > 55.0:
                t = min(1.0, (deg - 55.0) / 100.0)
                return 1.0 - 0.22 * t
        return 1.0

    @staticmethod
    def _category_geometry_gate(
        cat_id: str,
        v1: dict[str, np.ndarray] | None,
        v2: dict[str, np.ndarray] | None,
        o1: dict[str, np.ndarray] | None,
        o2: dict[str, np.ndarray] | None,
    ) -> float:
        """
        分部位几何硬特征门控（利用已缓存的 ob_geo 50d 与 geo 62d 向量，零额外磁盘缓存）：
        返回 [0.58, 1.0] 的精细倍率，强化长短、蓬度、分叉、厚重感等肉眼关键差异。
        """
        terms: list[tuple[float, float]] = []  # (abs_diff_norm, weight)
        has_ob = o1 is not None and o2 is not None
        has_ic = v1 is not None and v2 is not None
        if has_ob:
            og1, og2 = o1["ob_geo"], o2["ob_geo"]
        if has_ic:
            g1, g2 = v1["geo"], v2["geo"]

        if cat_id == "1":  # 发型：发长 + 双马尾分叉 + 下部发量 + 对称度
            if has_ob:
                terms.append((abs(float(og1[1] - og2[1])) / 0.55, 1.5))
                terms.append((abs(float(og1[2] - og2[2])) / 0.55, 1.4))
                terms.append((float(np.mean(np.abs(og1[42:50] - og2[42:50]))) / 0.35, 1.3))
                terms.append((abs(float(np.mean(og1[22:30]) - np.mean(og2[22:30]))) / 0.35, 1.1))
                terms.append((abs(float(og1[8] - og2[8])) / 0.45, 0.7))
        elif cat_id == "2":  # 连衣裙：裙长 + 下摆蓬度/宽度 + 领口/上身宽度
            if has_ob:
                terms.append((abs(float(og1[1] - og2[1])) / 0.50, 1.6))
                terms.append((abs(float(np.mean(og1[24:30]) - np.mean(og2[24:30]))) / 0.30, 1.8))
                terms.append((abs(float(np.max(og1[24:30]) - np.max(og2[24:30]))) / 0.32, 1.4))
                terms.append((abs(float(og1[5] - og2[5])) / 0.48, 1.2))
                terms.append((abs(float(og1[0] - og2[0])) / 0.42, 0.9))
                terms.append((abs(float(np.mean(og1[14:19]) - np.mean(og2[14:19]))) / 0.30, 0.9))
        elif cat_id == "3":  # 外套：衣长 + 敞开/斗篷中空度 + 肩宽/整体宽
            if has_ob:
                terms.append((abs(float(og1[1] - og2[1])) / 0.52, 1.4))
                terms.append((abs(float(og1[2] - og2[2])) / 0.52, 1.3))
                terms.append((float(np.mean(np.abs(og1[42:50] - og2[42:50]))) / 0.35, 1.3))
                terms.append((abs(float(og1[5] - og2[5])) / 0.48, 1.1))
                terms.append((abs(float(np.mean(og1[14:20]) - np.mean(og2[14:20]))) / 0.30, 1.0))
        elif cat_id == "4":  # 上衣：短款露脐 vs 长款 + 袖宽/肩跨度
            if has_ob:
                terms.append((abs(float(og1[1] - og2[1])) / 0.48, 1.5))
                terms.append((abs(float(og1[2] - og2[2])) / 0.48, 1.3))
                terms.append((abs(float(og1[5] - og2[5])) / 0.45, 1.2))
                terms.append((abs(float(np.mean(og1[14:20]) - np.mean(og2[14:20]))) / 0.30, 1.1))
        elif cat_id == "5":  # 下装：裙 vs 裤中空分叉 + 裙/裤长 + 下摆宽
            if has_ob:
                terms.append((float(np.mean(np.abs(og1[42:50] - og2[42:50]))) / 0.30, 1.8))
                terms.append((abs(float(og1[1] - og2[1])) / 0.48, 1.4))
                terms.append((abs(float(np.mean(og1[24:30]) - np.mean(og2[24:30]))) / 0.32, 1.4))
        elif cat_id == "6":  # 袜子：严格腿部覆盖高度（短袜/中筒/过膝/连裤）
            if has_ob:
                terms.append((abs(float(og1[0] - og2[0])) / 0.40, 1.7))
                terms.append((abs(float(og1[2] - og2[2])) / 0.45, 1.6))
                terms.append((float(np.mean(np.abs(og1[30:42] - og2[30:42]))) / 0.30, 1.4))
        elif cat_id == "7":  # 鞋子：靴筒高度 + 图标长宽比 + 镂空/厚重度
            if has_ob:
                terms.append((abs(float(og1[0] - og2[0])) / 0.42, 1.5))
                terms.append((abs(float(og1[2] - og2[2])) / 0.45, 1.5))
            if has_ic:
                terms.append((abs(float(g1[0] - g2[0])) / 0.65, 1.2))
                terms.append((float(np.mean(np.abs(g1[43:53] - g2[43:53]))) / 0.40, 0.9))
                terms.append((abs(float(g1[61] - g2[61])) / 0.45, 0.8))
        elif cat_id == "107":  # 手套：袖长 + 蕾丝/露指填充与繁复度
            if has_ob:
                terms.append((abs(float(og1[2] - og2[2])) / 0.48, 1.4))
            if has_ic:
                terms.append((abs(float(g1[0] - g2[0])) / 0.65, 1.3))
                terms.append((abs(float(g1[1] - g2[1])) / 0.35, 1.0))
                terms.append((abs(float(g1[61] - g2[61])) / 0.45, 0.9))
        elif cat_id == "103":  # 耳饰：耳钉 vs 长流苏/耳坠
            if has_ic:
                terms.append((abs(float(g1[0] - g2[0])) / 0.60, 1.6))
                terms.append((abs(float(g1[2] - g2[2])) / 0.38, 1.4))
                terms.append((float(np.mean(np.abs(g1[11:27] - g2[11:27]))) / 0.35, 1.1))
        elif cat_id in ("104", "106"):  # 颈饰/项圈：贴颈项圈 vs 长吊坠
            if has_ic:
                terms.append((abs(float(g1[0] - g2[0])) / 0.60, 1.5))
                terms.append((float(np.mean(np.abs(g1[8:11] - g2[8:11]))) / 0.32, 1.2))
                terms.append((float(np.mean(np.abs(g1[43:53] - g2[43:53]))) / 0.38, 1.2))
        elif cat_id in ("101", "102"):  # 发饰/帽子：体积尺幅 + 长宽比 + 对称
            if has_ic:
                terms.append((abs(float(g1[2] - g2[2])) / 0.42, 1.4))
                terms.append((abs(float(g1[0] - g2[0])) / 0.65, 1.2))
                terms.append((abs(float(g1[3] - g2[3])) / 0.45, 0.9))
            if has_ob:
                terms.append((abs(float(og1[6] - og2[6])) / 0.45, 1.2))
        elif cat_id in ("105", "112", "113"):  # 腕饰/戒指/臂饰：精致 vs 厚重
            if has_ic:
                terms.append((abs(float(g1[1] - g2[1])) / 0.35, 1.2))
                terms.append((abs(float(g1[2] - g2[2])) / 0.40, 1.2))
                terms.append((abs(float(g1[61] - g2[61])) / 0.45, 1.0))
        else:  # 面/胸/挂/背/手持/肤绘/幻形等
            if has_ic:
                terms.append((abs(float(g1[0] - g2[0])) / 0.68, 1.2))
                terms.append((abs(float(g1[2] - g2[2])) / 0.45, 1.2))
                terms.append((abs(float(g1[3] - g2[3])) / 0.45, 0.9))
                terms.append((abs(float(g1[61] - g2[61])) / 0.45, 0.9))

        if not terms:
            return 1.0
        wsum = sum(w for _, w in terms)
        d2 = sum(w * min(d, 2.2) ** 2 for d, w in terms) / max(wsum, 1e-6)
        return float(np.clip(math.exp(-0.28 * d2), 0.58, 1.0))

    def _lab_distribution_sim(self, v1: dict[str, np.ndarray], v2: dict[str, np.ndarray]) -> float:
        c1, w1 = v1["dom_lab"], v1["dom_w"]
        c2, w2 = v2["dom_lab"], v2["dom_w"]
        de_mat = fashion_delta_e(c1[:, None, :], c2[None, :, :])
        sim_mat = delta_e_to_sim(de_mat, scale=24.0)
        cov_12 = float(np.sum(w1 * np.max(sim_mat, axis=1)))
        cov_21 = float(np.sum(w2 * np.max(sim_mat, axis=0)))
        s_chamfer = 0.55 * cov_12 + 0.45 * cov_21
        s_hist = float(np.clip(np.dot(v1["lab_hist"], v2["lab_hist"]), 0.0, 1.0))
        cs_diff = np.abs(v1["color_stats"] - v2["color_stats"])
        s_tone = float(math.exp(-1.6 * float(np.mean(cs_diff))))
        ch_gate = self._chroma_hue_gate(c1[0], c2[0])
        return float(np.clip((0.56 * s_chamfer + 0.28 * s_hist + 0.16 * s_tone) * ch_gate, 0.0, 1.0))

    def _target_colors_vs_variant(
        self,
        target_colors: list[dict[str, Any]],
        cand_vis: dict[str, np.ndarray],
    ) -> float:
        if not target_colors:
            return 0.5
        c_labs = cand_vis["dom_lab"]
        c_ws = cand_vis["dom_w"]
        total_w = 0.0
        score_sum = 0.0
        for tc in target_colors:
            w = float(tc["weight"])
            de = fashion_delta_e(tc["lab"][None, :], c_labs)
            sims = delta_e_to_sim(de, scale=23.0)
            gates = np.array([self._chroma_hue_gate(tc["lab"], cl) for cl in c_labs], dtype=np.float32)
            weighted_best = float(np.max(sims * gates * (0.72 + 0.28 * np.clip(c_ws * 2.5, 0.0, 1.0))))
            score_sum += w * weighted_best
            total_w += w
        return score_sum / max(total_w, 1e-6)

    def _match_unlocked_palettes(
        self,
        target_colors: list[dict[str, Any]],
        unlocked_metas: list[dict[str, Any]],
        unlocked_labs: np.ndarray | None,
        has_free_slider: bool,
        slider_score: float = 0.94,
    ) -> tuple[float, str, list[str]]:
        """
        返回 (染色可达得分, 简洁文字染色建议, 匹配的已解锁色盘名列表)。
        不输出分区号，仅提供干净准确的色盘级文字描述。
        """
        if not target_colors:
            return 0.0, "", []
        if has_free_slider:
            free_lbl = ui_text("自由调色盘", "自由調色盤", "Free Palette", "自由パレット")
            return (
                slider_score,
                ui_text(
                    "已满进，支持自由调色盘调出相近色",
                    "已滿進，支援自由調色盤調出相近色",
                    "Max Evo unlocked: use Free Palette for a close match",
                    "完凸済み：自由パレットで近い色を作れます",
                ),
                [free_lbl],
            )
        if not unlocked_metas or unlocked_labs is None or unlocked_labs.shape[0] == 0:
            return 0.0, "", []

        total_w = 0.0
        score_sum = 0.0
        matched_palettes: list[str] = []

        for tc in target_colors:
            w = float(tc["weight"])
            de_arr = fashion_delta_e(tc["lab"][None, :], unlocked_labs)
            best_i = int(np.argmin(de_arr))
            best_de = float(de_arr[best_i])
            sim = float(delta_e_to_sim(best_de, scale=22.0))
            score_sum += w * sim
            total_w += w
            pname = unlocked_metas[best_i]["palette_name"]
            if best_de <= 26.0 and pname not in matched_palettes:
                matched_palettes.append(pname)

        score = score_sum / max(total_w, 1e-6)
        if not matched_palettes:
            return score, "", []
        if len(matched_palettes) == 1:
            text = ui_text(
                f"可用已解锁色盘「{matched_palettes[0]}」染出相近色",
                f"可用已解鎖色盤「{matched_palettes[0]}」染出相近色",
                f"Can dye close using unlocked palette \"{matched_palettes[0]}\"",
                f"解放済みパレット「{matched_palettes[0]}」で近い色に染色可",
            )
        else:
            p_join_zh = "」「".join(matched_palettes[:2])
            p_join_en = "\", \"".join(matched_palettes[:2])
            text = ui_text(
                f"可用已解锁色盘「{p_join_zh}」染出相近色",
                f"可用已解鎖色盤「{p_join_zh}」染出相近色",
                f"Can dye close using unlocked palettes \"{p_join_en}\"",
                f"解放済みパレット「{p_join_zh}」で近い色に染色可",
            )
        return score, text, matched_palettes[:2]

    def _extract_target_dye_colors(self, target_item: dict[str, Any]) -> list[dict[str, Any]]:
        raw: list[dict[str, Any]] = []
        for g in target_item.get("dye_groups") or []:
            is_locked = g.get("unlocked") is False
            for sw in g.get("swatches") or []:
                hx = str(sw.get("hex") or "").strip()
                lab = hex_to_lab(hx)
                if lab is None:
                    continue
                areas = sw.get("areas") or []
                cnt = max(1, len(areas))
                w = float(cnt) * (1.25 if is_locked else 1.0)
                raw.append({"hex": hx.lower(), "lab": lab, "weight": w, "locked": is_locked})

        if not raw:
            return []

        raw.sort(key=lambda x: -x["weight"])
        merged: list[dict[str, Any]] = []
        for entry in raw:
            placed = False
            for m in merged:
                if float(fashion_delta_e(entry["lab"], m["lab"])) < 8.0:
                    m["weight"] += entry["weight"]
                    m["locked"] = m["locked"] or entry["locked"]
                    placed = True
                    break
            if not placed:
                merged.append(dict(entry))
            if len(merged) >= 3:
                break

        merged.sort(key=lambda x: -x["weight"])
        tot = sum(x["weight"] for x in merged) or 1.0
        for m in merged:
            m["weight"] /= tot
        return merged

    def _compute_self_dye_fallback_text(
        self,
        full: dict[str, Any],
        my_rec: dict[str, Any],
        target_item: dict[str, Any],
    ) -> str:
        """针对黄框缺染色件，生成简洁文字版「原件不换件」色盘替代提示（不涉及分区）。"""
        if not full.get("dyeable"):
            return ""
        suit_obj = full.get("suit")
        suit_completed = bool(
            isinstance(suit_obj, dict) and str(suit_obj.get("id", "")) in self.wardrobe_store.completed_suit_ids
        )
        my_glowed = bool(my_rec.get("glowed_up"))
        my_evo = int(my_rec.get("evolution_stage", 0) or 0)
        evs = full.get("evolutions") or []
        max_evo = max((int(e.get("stage", 0) or 0) for e in evs if isinstance(e, dict)), default=0)

        unlocked_metas, sw_labs = self._collect_unlocked_swatches(
            full, suit_completed, my_glowed, my_evo, max_evo
        )
        if not unlocked_metas or sw_labs is None:
            return ""

        rec_palettes: list[str] = []
        seen_hex: set[str] = set()
        for g in target_item.get("dye_groups") or []:
            if g.get("unlocked") is not False:
                continue
            for sw in g.get("swatches") or []:
                hx = str(sw.get("hex") or "").strip().lower()
                if not hx or hx in seen_hex:
                    continue
                lab = hex_to_lab(hx)
                if lab is None:
                    continue
                seen_hex.add(hx)
                de_arr = fashion_delta_e(lab[None, :], sw_labs)
                best_i = int(np.argmin(de_arr))
                if float(de_arr[best_i]) <= 28.0:
                    pname = unlocked_metas[best_i]["palette_name"]
                    if pname not in rec_palettes:
                        rec_palettes.append(pname)
        if not rec_palettes:
            return ""
        if len(rec_palettes) == 1:
            return ui_text(
                f"若保留原件不换件，可尝试用已解锁色盘「{rec_palettes[0]}」中的相近色过渡。",
                f"若保留原件不換件，可嘗試用已解鎖色盤「{rec_palettes[0]}」中的相近色過渡。",
                f"If keeping the original item, try a close shade from unlocked palette \"{rec_palettes[0]}\".",
                f"原件をそのまま使う場合は、解放済みパレット「{rec_palettes[0]}」の近い色を試せます。",
            )
        p_join_zh = "」「".join(rec_palettes[:2])
        p_join_en = "\", \"".join(rec_palettes[:2])
        return ui_text(
            f"若保留原件不换件，可尝试用已解锁色盘「{p_join_zh}」中的相近色过渡。",
            f"若保留原件不換件，可嘗試用已解鎖色盤「{p_join_zh}」中的相近色過渡。",
            f"If keeping the original item, try close shades from unlocked palettes \"{p_join_en}\".",
            f"原件をそのまま使う場合は、解放済みパレット「{p_join_zh}」の近い色を試せます。",
        )

    def _score_to_pct(self, raw_s: float) -> int:
        return int(round(np.clip(18.0 + float(raw_s) * 94.0, 32.0, 98.0)))

    def _thumb_for(self, vid: str, cid: str) -> str:
        if has_image("clothes", f"{vid}.webp"):
            return f"/images/clothes/{vid}.webp"
        if has_image("clothes", f"{cid}.webp"):
            return f"/images/clothes/{cid}.webp"
        return ""

    def _dominant_lab_for(self, vid: str, base_id: str, is_hair: bool = False) -> np.ndarray | None:
        v = self._get_vis(vid, is_hair=is_hair) or self._get_vis(base_id, is_hair=is_hair)
        if v is not None and v["dom_lab"].shape[0] > 0:
            return v["dom_lab"][0]
        return None

    def _pair_coordination(
        self,
        vid_a: str,
        base_a: str,
        vid_b: str,
        base_b: str,
        dual_cache: _DualFactorCache | None,
    ) -> float:
        """C2/C4 pairwise coordination: 0.5*CIELAB hue coord + 0.5*attr cosine."""
        lab_a = self._dominant_lab_for(vid_a, base_a)
        lab_b = self._dominant_lab_for(vid_b, base_b)
        c_score = _hue_coord_sim(lab_a, lab_b)
        a_score = dual_cache.attr_cosine_univ(vid_a, base_a, vid_b, base_b) if dual_cache is not None else 0.5
        return 0.5 * c_score + 0.5 * a_score

    def _build_entry_dye_and_rarity(
        self,
        cand_full: dict[str, Any],
        my_rec: dict[str, Any],
        target_rarity: int,
        desired_colors: list[dict[str, Any]],
        use_dye_target: bool,
    ) -> tuple[float, float, str, list[str]]:
        cand_rarity = _rarity_num(cand_full.get("version") or cand_full.get("rarity"))
        r_diff = abs(target_rarity - cand_rarity)
        s_rarity = 1.0 if r_diff == 0 else (0.78 if r_diff == 1 else (0.48 if r_diff == 2 else 0.25))

        cand_suit_obj = cand_full.get("suit")
        cand_suit_completed = bool(
            isinstance(cand_suit_obj, dict)
            and str(cand_suit_obj.get("id", "")) in self.wardrobe_store.completed_suit_ids
        )
        my_glowed = bool(my_rec.get("glowed_up"))
        my_evo = int(my_rec.get("evolution_stage", 0) or 0)
        cand_evs = cand_full.get("evolutions") or []
        cand_max_evo = max((int(e.get("stage", 0) or 0) for e in cand_evs if isinstance(e, dict)), default=0)
        cand_dyeable = bool(cand_full.get("dyeable"))
        has_free_slider = bool(cand_dyeable and cand_max_evo >= 3 and my_evo >= cand_max_evo)

        unlocked_metas: list[dict[str, Any]] = []
        unlocked_labs: np.ndarray | None = None
        if cand_dyeable and not has_free_slider:
            unlocked_metas, unlocked_labs = self._collect_unlocked_swatches(
                cand_full, cand_suit_completed, my_glowed, my_evo, cand_max_evo
            )

        if cand_dyeable:
            s_dye_reach, dye_hint_text, dye_pal_names = self._match_unlocked_palettes(
                desired_colors,
                unlocked_metas,
                unlocked_labs,
                has_free_slider,
                slider_score=0.95 if use_dye_target else 0.85,
            )
            cand_dye_areas = int(cand_full.get("dye_area_count") or 0)
            if cand_dye_areas >= 5:
                dye_area_mult = 1.00
            elif cand_dye_areas >= 3:
                dye_area_mult = 0.97
            elif cand_dye_areas == 2:
                dye_area_mult = 0.92
            else:
                dye_area_mult = 0.86
            s_dye_reach *= dye_area_mult
        else:
            s_dye_reach, dye_hint_text, dye_pal_names = 0.0, "", []

        return s_rarity, s_dye_reach, dye_hint_text, dye_pal_names

    def _prefilter_by_dual_geo(
        self,
        target_vid: str,
        target_base_id: str,
        target_cat_id: str,
        cand_cat_ids: set[str],
        exclude_ids: set[str],
        dual_cache: _DualFactorCache | None,
        top_n: int = CROSS_PREFILTER_K,
        t_curve_override: np.ndarray | None = None,
        t_attr_override: np.ndarray | None = None,
        t_sem_override: tuple[np.ndarray | None, np.ndarray | None, np.ndarray | None] | None = None,
    ) -> list[tuple[float, str, dict[str, Any], dict[str, Any], dict[str, Any]]]:
        """Pre-filter owned items in cand_cat_ids by dual + geo score, returning top_n."""
        scored_pre: list[tuple[float, str, dict[str, Any], dict[str, Any], dict[str, Any]]] = []
        t_si, t_sg, t_sd = t_sem_override if t_sem_override is not None else (
            dual_cache.get_sem_vec(target_vid, target_base_id) if dual_cache else (None, None, None)
        )
        t_attr = t_attr_override if t_attr_override is not None else (
            dual_cache.get_attr_vec(target_vid, target_base_id, "") if dual_cache else None
        )
        t_curve_n: np.ndarray | None = None
        t_sc_n: np.ndarray | None = None
        if t_curve_override is not None:
            norm = float(np.linalg.norm(t_curve_override))
            t_curve_n = (t_curve_override / max(norm, 1e-8)).astype(np.float32)
        elif dual_cache is not None and dual_cache.has_geo:
            raw_c, sc_n = dual_cache.get_geo_raw(target_vid, target_base_id)
            if raw_c is not None:
                norm = float(np.linalg.norm(raw_c))
                t_curve_n = (raw_c / max(norm, 1e-8)).astype(np.float32)
                t_sc_n = sc_n

        for cand_base_id, my_rec in self.wardrobe_store.my_by_id.items():
            if cand_base_id in exclude_ids:
                continue
            cand_full = self.wardrobe_store.all_by_id.get(cand_base_id)
            if not cand_full:
                continue
            if str(cand_full.get("category_id") or "") not in cand_cat_ids:
                continue
            owned_variants = self._owned_variants_for(cand_full, my_rec)
            if not owned_variants:
                continue
            vinfo = owned_variants[0]
            vid = vinfo["vid"]
            if dual_cache is not None:
                c_attr = dual_cache.get_attr_vec(vid, cand_base_id, "")
                if t_attr is not None and c_attr is not None and t_attr.shape == c_attr.shape:
                    cal = dual_cache._cal_table.get(target_cat_id)
                    mu, sd = (cal[2], cal[3]) if cal is not None else _ATTR_CAL_FALLBACK
                    s_attr = _calibrate_score(float(np.dot(t_attr, c_attr)), mu, sd)
                else:
                    s_attr = 0.5
                c_si, c_sg, c_sd = dual_cache.get_sem_vec(vid, cand_base_id)
                s_sem = dual_cache.score_sem_vecs(t_si, t_sg, t_sd, c_si, c_sg, c_sd, target_cat_id)
                if dual_cache.has_geo and t_curve_n is not None:
                    c_raw, c_sc = dual_cache.get_geo_raw(vid, cand_base_id)
                    if c_raw is not None:
                        cn = float(np.linalg.norm(c_raw))
                        c_curve_n = (c_raw / max(cn, 1e-8)).astype(np.float32)
                        s_geo = dual_cache.score_geo_vecs(t_curve_n, t_sc_n, c_curve_n, c_sc, target_cat_id)
                    else:
                        s_geo = 0.5
                else:
                    s_geo = 0.5
                pre_s = 0.45 * s_attr + 0.30 * s_sem + 0.25 * s_geo
            else:
                pre_s = 0.5
            scored_pre.append((pre_s, cand_base_id, cand_full, my_rec, vinfo))
        scored_pre.sort(key=lambda x: -x[0])
        return scored_pre[:top_n]

    def _serialize_item(
        self,
        idx_rank: int,
        entry: dict[str, Any],
        target_cat_name: str,
        dual_cache: _DualFactorCache | None,
        use_dye_target: bool,
        custom_hints: list[str],
        item_lang: str | None = None,
        ui_lang: str | None = None,
        custom_names: dict[str, dict[str, str]] | None = None,
    ) -> dict[str, Any]:
        eff_ui = normalize_lang_code(ui_lang, get_active_ui_lang()) if ui_lang else get_active_ui_lang()
        eff_item = normalize_lang_code(item_lang, eff_ui) if item_lang else eff_ui
        loc = get_item_locale_manager()
        vinfo = entry["vinfo"]
        cfull = entry["cand_full"]
        vid = vinfo["vid"]
        cid = entry["cand_base_id"]
        thumb_url = self._thumb_for(vid, cid)
        raw_s = float(entry["final_score"])
        match_pct = self._score_to_pct(raw_s)
        kind = str(entry.get("kind") or "same")
        penalty = float(entry["penalty"] if entry.get("penalty") is not None else 1.0)

        reasons: list[str] = []
        if kind == "same":
            if entry["s_shape"] >= 0.78:
                reasons.append(ui_text("版型轮廓高度相似", "版型輪廓高度相似", "Very similar silhouette", "シルエットが非常に近い"))
            elif entry["s_shape"] >= 0.64:
                reasons.append(ui_text("版型轮廓接近", "版型輪廓接近", "Similar silhouette", "シルエットが近い"))
            if entry["s_struct"] >= 0.66:
                reasons.append(ui_text("剪裁与光影层次相近", "剪裁與光影層次相近", "Similar cut & shading", "カッティング・質感が近い"))
            elif entry["s_struct"] >= 0.54 and len(reasons) < 2:
                reasons.append(ui_text("结构细节接近", "結構細節接近", "Similar details", "ディテールが近い"))
        elif kind == "cross":
            reasons.append(ui_text("跨部位替代参考", "跨部位替代參考", "Cross-slot substitute", "別部位からの代替候補"))
        elif kind == "one_for_two":
            reasons.append(ui_text("一件连衣裙可覆盖上装+下装", "一件連身裙可覆蓋上裝+下裝", "Single dress covers Top+Bottom", "ワンピース1着で上下をカバー"))
        elif kind == "two_for_one":
            reasons.append(ui_text("上装+下装组合替代连衣裙", "上裝+下裝組合替代連身裙", "Top+Bottom combo replaces Dress", "上下セットでワンピースを代替"))
        elif kind == "combo":
            cr = entry.get("combo_reason") or ""
            if cr:
                reasons.append(cr)

        if entry.get("use_dye_advice") and entry.get("dye_pal_names"):
            p0 = entry["dye_pal_names"][0]
            if p0 in ("自由调色盘", "自由調色盤", "Free Palette", "自由パレット"):
                reasons.append(ui_text("满进可自由调色", "滿進可自由調色", "Free dye available", "完凸・自由調色可"))
            else:
                reasons.append(ui_text(f"可染「{p0}」", f"可染「{p0}」", f"Dyeable: {p0}", f"染色可「{p0}」"))
        elif entry.get("s_color_nat", 0.0) >= 0.72:
            vl = vinfo["variant_label"]
            reasons.append(ui_text(f"{vl}配色相近", f"{vl}配色相近", "Close natural color", "元の色味が近い"))

        if len(reasons) < 2 and entry.get("s_rarity", 0.0) >= 0.99:
            r_str = get_item_locale_manager().rarity_label(cfull.get("version") or cfull.get("rarity"), get_active_ui_lang()) if (cfull.get("version") or cfull.get("rarity")) else ""
            if r_str:
                reasons.append(ui_text(f"同{r_str}精细度", f"同{r_str}精細度", "Same rarity tier", "同レアリティ帯"))

        has_cache = dual_cache is not None
        raw_cat = str(cfull.get("category_name") or target_cat_name)
        suit_obj = cfull.get("suit")
        suit_id = str(suit_obj.get("id") or "") if isinstance(suit_obj, dict) else ""
        loc_suit = loc.suit_name(suit_id, eff_item, entry.get("cand_suit_name", "")) if suit_id else entry.get("cand_suit_name", "")
        loc_name = _loc_cloth_name(cid, str(vinfo.get("name") or cfull.get("name") or cid), eff_item, custom_names)
        loc_base_name = _loc_cloth_name(cid, str(cfull.get("name") or cid), eff_item, custom_names)
        out: dict[str, Any] = {
            "rank": idx_rank,
            "kind": kind,
            "covers": list(entry.get("covers") or []),
            "items": list(entry.get("items") or [vid]),
            "penalty": round(penalty, 4),
            "id_str": vid,
            "base_id": cid,
            "name": loc_name,
            "base_name": loc_base_name,
            "variant_type": vinfo["variant_type"],
            "variant_label": vinfo["variant_label"],
            "variant_stamp": vinfo["variant_stamp"],
            "category_name": raw_cat,
            "category_label": loc.category_name(raw_cat, eff_ui),
            "category_id": str(cfull.get("category_id") or ""),
            "rarity_str": loc.rarity_label(cfull.get("version") or cfull.get("rarity"), eff_ui) if (cfull.get("version") or cfull.get("rarity")) else "",
            "style_zh": entry.get("cand_style", ""),
            "tags_zh": entry.get("cand_tags", []),
            "suit_name": loc_suit,
            "thumb_url": thumb_url,
            "onbody_url": f"/images/details/{cid}.webp",
            "final_score": round(raw_s, 6),
            "match_pct": match_pct,
            "dye_advice_text": entry.get("dye_advice_text", ""),
            "reasons": reasons[:3],
            "custom_hints": list(custom_hints) if custom_hints else [],
            "in_slots": list(entry.get("in_slots") or []),
            "scores": {
                "shape": round(float(entry.get("s_shape") or 0.0), 4),
                "struct": round(float(entry.get("s_struct") or 0.0), 4),
                "color": round(float(entry.get("s_color") or 0.0), 4),
                "attr": round(float(entry["s_attr"]), 4) if (has_cache and entry.get("s_attr") is not None) else None,
                "sem": round(float(entry["s_sem"]), 4) if (has_cache and entry.get("s_sem") is not None) else None,
                "geo": round(float(entry["s_geo"]), 4) if (has_cache and entry.get("s_geo") is not None) else None,
                "dye": round(float(entry["s_dye"]), 4) if (use_dye_target and entry.get("s_dye") is not None) else None,
            },
        }
        if entry.get("pair_items"):
            loc_pairs = []
            for pi in entry["pair_items"]:
                p_bid = str(pi.get("base_id") or pi.get("id_str") or "")
                p_cat = str(pi.get("category_name") or "")
                loc_pairs.append({
                    **pi,
                    "name": _loc_cloth_name(p_bid, str(pi.get("name") or p_bid), eff_item, custom_names),
                    "category_label": loc.category_name(p_cat, eff_ui),
                })
            out["pair_items"] = loc_pairs
        if entry.get("combo_reason"):
            out["combo_reason"] = entry["combo_reason"]
        return out

    def _build_slots(
        self,
        pool_entries: list[dict[str, Any]],
        top_k: int,
        refresh_seed: int,
        dual_cache: _DualFactorCache | None,
        use_dye_target: bool,
    ) -> tuple[list[dict[str, Any]], list[dict[str, Any]], bool]:
        """Build fixed-order slots (A1) with deterministic refresh band rotation (A2)."""
        overall_sorted = sorted(pool_entries, key=lambda x: -float(x["final_score"]))
        refresh_cycled = False
        if not overall_sorted:
            return [], [], False

        cutoff_idx = min(top_k, len(overall_sorted)) - 1
        cutoff_score = float(overall_sorted[cutoff_idx]["final_score"])
        band = [e for e in overall_sorted if float(e["final_score"]) >= cutoff_score - _REFRESH_BAND_DELTA]

        if refresh_seed > 0 and len(band) > 1:
            if len(band) > top_k:
                cycle_len = len(band) - top_k + 1
                shift = refresh_seed % cycle_len
                if shift == 0:
                    refresh_cycled = True
                overall_top = band[shift : shift + top_k]
            else:
                cycle_len = len(band)
                shift = refresh_seed % cycle_len
                if shift == 0:
                    refresh_cycled = True
                overall_top = (band[shift:] + band[:shift])[:top_k]
        else:
            overall_top = overall_sorted[:top_k]

        slot_defs: list[tuple[str, list[dict[str, Any]]]] = [
            ("overall", overall_top),
            ("shape", sorted(pool_entries, key=lambda x: (-float(x.get("s_shape") or 0.0), -float(x["final_score"])))[:top_k]),
            ("color", sorted(pool_entries, key=lambda x: (-float(x.get("s_color") or 0.0), -float(x["final_score"])))[:top_k]),
        ]
        if dual_cache is not None:
            slot_defs.append(("attr", sorted(pool_entries, key=lambda x: (-(float(x["s_attr"]) if x.get("s_attr") is not None else 0.5), -float(x["final_score"])))[:top_k]))
            slot_defs.append(("sem", sorted(pool_entries, key=lambda x: (-(float(x["s_sem"]) if x.get("s_sem") is not None else 0.5), -float(x["final_score"])))[:top_k]))
            if dual_cache.has_geo:
                slot_defs.append(("geo", sorted(pool_entries, key=lambda x: (-(float(x["s_geo"]) if x.get("s_geo") is not None else 0.5), -float(x["final_score"])))[:top_k]))
        if use_dye_target:
            dye_qual = [e for e in pool_entries if float(e.get("s_dye") or 0.0) >= 0.50 or e.get("use_dye_advice")]
            if dye_qual:
                slot_defs.append(("dye", sorted(dye_qual, key=lambda x: (-float(x.get("s_dye") or 0.0), -float(x["final_score"])))[:top_k]))

        # Populate cross-slot badges
        def _entry_key(e: dict[str, Any]) -> str:
            return f"{e.get('kind', 'same')}:{'+'.join(e.get('items') or [e['vinfo']['vid']])}"

        key_slots: dict[str, list[str]] = {}
        for skey, s_list in slot_defs:
            for e in s_list:
                ek = _entry_key(e)
                arr = key_slots.setdefault(ek, [])
                if skey not in arr:
                    arr.append(skey)
        for e in pool_entries:
            e["in_slots"] = list(key_slots.get(_entry_key(e), []))

        return slot_defs, overall_top, refresh_cycled

    def recommend(
        self,
        target_item: dict[str, Any],
        top_k: int = 10,
        weights: dict[str, Any] | None = None,
        outer_weights: dict[str, Any] | None = None,
        refresh_seed: int = 0,
        allow_cross: bool = True,
        partner_item: dict[str, Any] | None = None,
        item_lang: str | None = None,
        ui_lang: str | None = None,
        custom_names: dict[str, dict[str, str]] | None = None,
    ) -> dict[str, Any]:
        """为红框/黄框服装部件从个人衣柜推荐 Top-K 双视角平替（支持外层多因子权重、分槽、刷新轮换、饰品自定义、三档跨部位）。"""
        self._ensure_ready()
        eff_ui = normalize_lang_code(ui_lang, get_active_ui_lang()) if ui_lang else get_active_ui_lang()
        eff_item = normalize_lang_code(item_lang, eff_ui) if item_lang else eff_ui
        loc = get_item_locale_manager()
        top_k = max(1, min(36, int(10 if top_k is None else top_k)))
        refresh_seed = max(0, int(refresh_seed or 0))
        allow_cross = bool(allow_cross)

        if target_item.get("is_makeup"):
            return {"ok": False, "items": [], "slots": []}

        if target_item.get("is_hidden_in_outfit"):
            return {
                "ok": True,
                "hidden": True,
                "target": {
                    "id_str": str(target_item.get("id_str") or target_item.get("id") or ""),
                    "base_id": str(target_item.get("base_id") or ""),
                    "name": target_item.get("name") or "",
                    "category_name": target_item.get("category_name") or "",
                    "match_status": "hidden",
                    "match_label": ui_text("原搭配已隐藏", "原搭配已隱藏", "Hidden in outfit", "元コーデで非表示"),
                    "thumb_url": target_item.get("thumb_url") or "",
                },
                "items": [],
                "slots": [],
                "combo_items": [],
                "total_candidates": 0,
                "message": ui_text("原搭配已隐藏该部件，无需平替。", "原搭配已隱藏該部件，無需平替。", "Hidden in original outfit; no substitute needed.", "元コーデで非表示のため代替不要です。"),
            }

        target_vid = str(target_item.get("id_str") or target_item.get("id") or "")
        target_base_id = str(target_item.get("base_id") or target_vid)
        target_full = self.wardrobe_store.all_by_id.get(target_base_id) or self.wardrobe_store.all_by_id.get(target_vid)
        if not target_full:
            return {
                "ok": False,
                "error": t_ui("rec.cloth_not_in_catalog", lang=eff_ui),
                "items": [],
                "slots": [],
            }

        target_base_id = str(target_full["id"])
        target_cat_id = str(target_full.get("category_id") or "")
        target_cat_name = str(target_full.get("category_name") or target_item.get("category_name") or "")
        is_hair = target_cat_id == "1"
        target_style = str(target_full.get("style_zh") or "")
        target_tags = list(target_full.get("tags_zh") or format_tags(target_full.get("tag_ids")))
        target_tag_set = set(target_tags)
        target_rarity = _rarity_num(target_full.get("version") or target_full.get("rarity"))
        match_status = str(target_item.get("match_status") or "red")

        # A4: accessory scale aspect-ratio adjustment & hints
        ar_scale_ratio = 1.0
        raw_cust = target_item.get("custom_raw")
        if isinstance(raw_cust, dict):
            sc_arr = raw_cust.get("scale")
            if isinstance(sc_arr, (list, tuple)) and len(sc_arr) >= 2:
                sx, sy = float(sc_arr[0]), float(sc_arr[1])
                if sx > 0.05 and sy > 0.05 and abs(sx - sy) > 1e-3:
                    ar_scale_ratio = sx / sy
        custom_hints = _build_custom_hints(target_item)

        target_vis = self._get_vis(target_vid, is_hair=is_hair) or self._get_vis(target_base_id, is_hair=is_hair)
        target_ob = self._get_onbody(target_base_id)
        target_gset = self._guard_sets.get(target_base_id, set())

        # 目标色盘期望色彩
        is_dyed = bool(target_item.get("is_dyed"))
        target_dye_colors = self._extract_target_dye_colors(target_item) if is_dyed else []
        use_dye_target = len(target_dye_colors) > 0

        if use_dye_target:
            total_areas = int(target_full.get("dye_area_count") or 0)
            dyed_areas = int(target_item.get("dye_area_count") or 1)
            if match_status == "yellow" or total_areas <= 0:
                dye_dominance = 0.88
            else:
                dye_dominance = float(np.clip(dyed_areas / max(total_areas, 1) * 1.15, 0.45, 0.95))
            desired_colors = target_dye_colors
        else:
            dye_dominance = 0.0
            desired_colors = []
            if target_vis is not None:
                for ci in range(min(2, target_vis["dom_lab"].shape[0])):
                    w = float(target_vis["dom_w"][ci])
                    if w < 0.08:
                        continue
                    desired_colors.append({"hex": "", "lab": target_vis["dom_lab"][ci], "weight": w, "locked": False})
                tot_w = sum(x["weight"] for x in desired_colors) or 1.0
                for x in desired_colors:
                    x["weight"] /= tot_w

        # 黄框本件文字染法建议
        self_dye_hint = ""
        if match_status == "yellow":
            my_self_rec = self.wardrobe_store.my_by_id.get(target_base_id)
            if my_self_rec:
                self_dye_hint = self._compute_self_dye_fallback_text(target_full, my_self_rec, target_item)

        # 权重分配
        use_custom_w = False
        if isinstance(weights, dict):
            u_shape = max(0.0, min(100.0, float(weights["shape"] if weights.get("shape") is not None else DEFAULT_MATCH_WEIGHTS["shape"])))
            u_struct = max(0.0, min(100.0, float(weights["struct"] if weights.get("struct") is not None else DEFAULT_MATCH_WEIGHTS["struct"])))
            u_color = max(0.0, min(100.0, float(weights["color"] if weights.get("color") is not None else DEFAULT_MATCH_WEIGHTS["color"])))
            u_rarity = max(0.0, min(100.0, float(weights["rarity"] if weights.get("rarity") is not None else DEFAULT_MATCH_WEIGHTS["rarity"])))
            u_st = max(0.0, min(100.0, float(weights["style_tag"] if weights.get("style_tag") is not None else DEFAULT_MATCH_WEIGHTS["style_tag"])))
            u_sum = u_shape + u_struct + u_color + u_rarity + u_st
            if u_sum > 1e-6:
                is_default = (
                    int(round(u_shape)) == DEFAULT_MATCH_WEIGHTS["shape"]
                    and int(round(u_struct)) == DEFAULT_MATCH_WEIGHTS["struct"]
                    and int(round(u_color)) == DEFAULT_MATCH_WEIGHTS["color"]
                    and int(round(u_rarity)) == DEFAULT_MATCH_WEIGHTS["rarity"]
                    and int(round(u_st)) == DEFAULT_MATCH_WEIGHTS["style_tag"]
                )
                if not is_default:
                    use_custom_w = True
                    w_shape, w_struct, w_color, w_rarity, w_st = (
                        u_shape / u_sum,
                        u_struct / u_sum,
                        u_color / u_sum,
                        u_rarity / u_sum,
                        u_st / u_sum,
                    )

        if not use_custom_w:
            w_shape, w_struct, w_color, w_rarity = CATEGORY_VISUAL_WEIGHTS.get(
                target_cat_id, DEFAULT_ACCESSORY_WEIGHTS
            )
            w_st = 0.0
            if use_dye_target:
                boost = 0.07 if match_status == "yellow" else 0.04
                w_color += boost
                s_tot = w_shape + w_struct + w_color + w_rarity
                w_shape, w_struct, w_color, w_rarity = (
                    w_shape / s_tot,
                    w_struct / s_tot,
                    w_color / s_tot,
                    w_rarity / s_tot,
                )

        excl_pairs = MUTUALLY_EXCLUSIVE_SUBTYPES.get(target_cat_id, [])
        scored: list[dict[str, Any]] = []
        total_candidates = 0

        for cand_base_id, my_rec in self.wardrobe_store.my_by_id.items():
            if cand_base_id == target_base_id:
                continue
            cand_full = self.wardrobe_store.all_by_id.get(cand_base_id)
            if not cand_full:
                continue
            if str(cand_full.get("category_id") or "") != target_cat_id:
                continue

            total_candidates += 1
            owned_variants = self._owned_variants_for(cand_full, my_rec)
            if not owned_variants:
                continue

            cand_gset = self._guard_sets.get(cand_base_id, set())
            subtype_gate = 1.0
            for a_sub, b_sub in excl_pairs:
                if (a_sub in target_gset and b_sub in cand_gset and b_sub not in target_gset) or (
                    b_sub in target_gset and a_sub in cand_gset and a_sub not in target_gset
                ):
                    subtype_gate = 0.66
                    break

            s_rarity, s_dye_reach, dye_hint_text, dye_pal_names = self._build_entry_dye_and_rarity(
                cand_full, my_rec, target_rarity, desired_colors, use_dye_target
            )

            cand_style = str(cand_full.get("style_zh") or "")
            cand_tags = list(cand_full.get("tags_zh") or format_tags(cand_full.get("tag_ids")))
            if w_st > 0.0:
                s_sty = 1.0 if (target_style and cand_style == target_style) else 0.2
                cand_tag_set = set(cand_tags)
                if target_tag_set and cand_tag_set:
                    inter_t = len(target_tag_set & cand_tag_set)
                    union_t = len(target_tag_set | cand_tag_set)
                    s_tg = inter_t / max(union_t, 1)
                else:
                    s_tg = 0.0
                s_style_tag = 0.45 * s_sty + 0.55 * s_tg
            else:
                s_style_tag = 0.0

            cand_ob = self._get_onbody(cand_base_id)
            has_ob_pair = target_ob is not None and cand_ob is not None
            s_ob_shape = self._onbody_shape_similarity(target_ob, cand_ob) if has_ob_pair else 0.0
            s_ob_struct = self._onbody_structure_similarity(target_ob, cand_ob) if has_ob_pair else 0.0

            best_v_entry: dict[str, Any] | None = None
            best_v_score = -1.0

            for vinfo in owned_variants:
                cvis = self._get_vis(vinfo["vid"], is_hair=is_hair) or self._get_vis(cand_base_id, is_hair=is_hair)
                if target_vis is not None and cvis is not None:
                    s_ic_shape = self._shape_similarity(target_vis, cvis, ar_scale_ratio=ar_scale_ratio)
                    s_ic_struct = self._structure_similarity(target_vis, cvis)
                    if has_ob_pair:
                        s_shape = 0.56 * s_ob_shape + 0.44 * s_ic_shape
                        s_struct = 0.54 * s_ob_struct + 0.46 * s_ic_struct
                    else:
                        s_shape = s_ic_shape
                        s_struct = s_ic_struct
                    if use_dye_target:
                        s_nat_dye = self._target_colors_vs_variant(target_dye_colors, cvis)
                        s_nat_img = self._lab_distribution_sim(target_vis, cvis)
                        s_color_nat = dye_dominance * s_nat_dye + (1.0 - dye_dominance) * s_nat_img
                    else:
                        s_color_nat = self._lab_distribution_sim(target_vis, cvis)
                elif has_ob_pair:
                    s_shape = s_ob_shape
                    s_struct = s_ob_struct
                    s_color_nat = 0.40
                else:
                    s_shape = 0.40
                    s_struct = 0.40
                    s_color_nat = 0.40

                cat_geo_gate = self._category_geometry_gate(target_cat_id, target_vis, cvis, target_ob, cand_ob)
                s_shape = float(np.clip(s_shape * (0.68 + 0.32 * cat_geo_gate), 0.0, 1.0))

                if use_dye_target:
                    dye_eff = s_dye_reach * 0.96
                    use_dye_advice = bool(dye_hint_text and dye_eff > s_color_nat + 0.03)
                    s_color = max(s_color_nat, dye_eff)
                else:
                    dye_eff = s_dye_reach * 0.80
                    use_dye_advice = bool(dye_hint_text and s_color_nat < 0.62 and dye_eff > s_color_nat + 0.10)
                    s_color = max(s_color_nat, dye_eff)

                if use_dye_target and w_shape > 0.15:
                    s_color_eff = s_color * (0.62 + 0.38 * s_shape)
                else:
                    s_color_eff = s_color

                raw_total = (
                    w_shape * s_shape
                    + w_struct * s_struct
                    + w_color * s_color_eff
                    + w_rarity * s_rarity
                    + w_st * s_style_tag
                ) * subtype_gate

                if raw_total > best_v_score:
                    best_v_score = raw_total
                    best_v_entry = {
                        "kind": "same",
                        "covers": [target_base_id],
                        "items": [vinfo["vid"]],
                        "penalty": 1.0,
                        "vinfo": vinfo,
                        "cvis": cvis,
                        "raw_total": raw_total,
                        "s_shape": s_shape,
                        "s_struct": s_struct,
                        "s_color": s_color,
                        "s_color_nat": s_color_nat,
                        "s_rarity": s_rarity,
                        "s_style_tag": s_style_tag,
                        "s_dye": s_dye_reach if use_dye_target else None,
                        "use_dye_advice": use_dye_advice,
                        "dye_advice_text": dye_hint_text if use_dye_advice else "",
                        "dye_pal_names": dye_pal_names if use_dye_advice else [],
                    }

            if best_v_entry is None:
                continue

            cand_suit_obj = cand_full.get("suit")
            best_v_entry["cand_base_id"] = cand_base_id
            best_v_entry["cand_full"] = cand_full
            best_v_entry["cand_style"] = cand_style
            best_v_entry["cand_tags"] = cand_tags
            best_v_entry["cand_suit_id"] = str(cand_suit_obj.get("id", "")) if isinstance(cand_suit_obj, dict) else ""
            best_v_entry["cand_suit_name"] = str(cand_suit_obj.get("name", "")) if isinstance(cand_suit_obj, dict) else ""
            scored.append(best_v_entry)

        dual_cache = self._ensure_dual_factors()
        mmr_k = max(DUAL_FACTOR_POOL_SIZE, top_k) if dual_cache is not None else top_k

        # 软 MMR 去重（前 10 名兼顾视觉多样，第 11 名起紧贴真实相似度排序）
        scored.sort(key=lambda x: -x["raw_total"])
        pool_pre = scored[: max(mmr_k * 3, 60)]
        selected: list[dict[str, Any]] = []
        used_idx: set[int] = set()

        for rank_i in range(min(mmr_k, len(pool_pre))):
            if rank_i == 0:
                selected.append(pool_pre[0])
                used_idx.add(0)
                continue
            best_j = -1
            best_mmr = -1e9
            alpha = 0.94 if rank_i < 10 else 0.98
            beta = 1.0 - alpha
            for j, cand in enumerate(pool_pre):
                if j in used_idx:
                    continue
                max_red = 0.0
                for picked in selected:
                    red = 0.0
                    if cand["cvis"] is not None and picked["cvis"] is not None:
                        sil_ov = float(np.clip(np.dot(cand["cvis"]["sil"], picked["cvis"]["sil"]), 0.0, 1.0))
                        col_ov = float(np.clip(np.dot(cand["cvis"]["lab_hist"], picked["cvis"]["lab_hist"]), 0.0, 1.0))
                        red = 0.65 * sil_ov + 0.35 * col_ov
                    if cand["cand_suit_id"] and cand["cand_suit_id"] == picked["cand_suit_id"]:
                        red = max(red, 0.82)
                    if red > max_red:
                        max_red = red
                mmr = alpha * cand["raw_total"] - beta * max_red
                if mmr > best_mmr:
                    best_mmr = mmr
                    best_j = j
            if best_j >= 0:
                selected.append(pool_pre[best_j])
                used_idx.add(best_j)

        if dual_cache is not None:
            for entry in selected:
                comps = dual_cache.score_components(
                    entry["raw_total"],
                    target_vid,
                    target_base_id,
                    entry["vinfo"]["vid"],
                    entry["cand_base_id"],
                    target_cat_id,
                    outer_weights=outer_weights,
                )
                entry["final_score"] = comps["final"]
                entry["s_attr"] = comps["attr"]
                entry["s_sem"] = comps["sem"]
                entry["s_geo"] = comps["geo"]
        else:
            for entry in selected:
                entry["final_score"] = entry["raw_total"]
                entry["s_attr"] = None
                entry["s_sem"] = None
                entry["s_geo"] = None

        # ---- C1: 同大类跨小类 (配饰 101-117 互换 penalty 0.92; 上装/下装/连衣裙 互换 penalty 0.88) ----
        cross_entries: list[dict[str, Any]] = []
        if allow_cross and (target_cat_id in ACCESSORY_CAT_IDS or target_cat_id in GARMENT_CROSS_CAT_IDS):
            if target_cat_id in ACCESSORY_CAT_IDS:
                sib_cats = set(ACCESSORY_CAT_IDS) - {target_cat_id}
                c1_penalty = CROSS_PENALTY_ACCESSORY
            else:
                sib_cats = set(GARMENT_CROSS_CAT_IDS) - {target_cat_id}
                c1_penalty = CROSS_PENALTY_GARMENT

            pre_c1 = self._prefilter_by_dual_geo(
                target_vid, target_base_id, target_cat_id, sib_cats, {target_base_id}, dual_cache, top_n=CROSS_PREFILTER_K
            )
            for _pre_s, cand_base_id, cand_full, my_rec, vinfo in pre_c1:
                cvis = self._get_vis(vinfo["vid"]) or self._get_vis(cand_base_id)
                s_rarity, s_dye_reach, dye_hint_text, dye_pal_names = self._build_entry_dye_and_rarity(
                    cand_full, my_rec, target_rarity, desired_colors, use_dye_target
                )
                if target_vis is not None and cvis is not None:
                    s_color_nat = (
                        dye_dominance * self._target_colors_vs_variant(target_dye_colors, cvis)
                        + (1.0 - dye_dominance) * self._lab_distribution_sim(target_vis, cvis)
                        if use_dye_target
                        else self._lab_distribution_sim(target_vis, cvis)
                    )
                    s_shape = self._shape_similarity(target_vis, cvis, ar_scale_ratio=ar_scale_ratio)
                    s_struct = self._structure_similarity(target_vis, cvis)
                else:
                    s_color_nat = s_shape = s_struct = 0.40
                dye_eff = s_dye_reach * (0.96 if use_dye_target else 0.80)
                use_dye_advice = bool(dye_hint_text and dye_eff > s_color_nat + (0.03 if use_dye_target else 0.10))
                s_color = max(s_color_nat, dye_eff)
                old_cross = (16.2 * s_color + 3.0 * s_rarity) / 19.2
                if dual_cache is not None:
                    comps = dual_cache.score_components(
                        old_cross,
                        target_vid,
                        target_base_id,
                        vinfo["vid"],
                        cand_base_id,
                        target_cat_id,
                        outer_weights=outer_weights,
                        cross_category=True,
                    )
                    final_s = comps["final"] * c1_penalty
                    s_attr, s_sem, s_geo = comps["attr"], comps["sem"], comps["geo"]
                else:
                    final_s = old_cross * c1_penalty
                    s_attr = s_sem = s_geo = None
                cand_suit_obj = cand_full.get("suit")
                cross_entries.append({
                    "kind": "cross",
                    "covers": [target_base_id],
                    "items": [vinfo["vid"]],
                    "penalty": c1_penalty,
                    "vinfo": vinfo,
                    "cvis": cvis,
                    "raw_total": old_cross,
                    "final_score": final_s,
                    "s_shape": s_shape,
                    "s_struct": s_struct,
                    "s_color": s_color,
                    "s_color_nat": s_color_nat,
                    "s_rarity": s_rarity,
                    "s_attr": s_attr,
                    "s_sem": s_sem,
                    "s_geo": s_geo,
                    "s_dye": s_dye_reach if use_dye_target else None,
                    "use_dye_advice": use_dye_advice,
                    "dye_advice_text": dye_hint_text if use_dye_advice else "",
                    "dye_pal_names": dye_pal_names if use_dye_advice else [],
                    "cand_base_id": cand_base_id,
                    "cand_full": cand_full,
                    "cand_style": str(cand_full.get("style_zh") or ""),
                    "cand_tags": list(cand_full.get("tags_zh") or format_tags(cand_full.get("tag_ids"))),
                    "cand_suit_id": str(cand_suit_obj.get("id", "")) if isinstance(cand_suit_obj, dict) else "",
                    "cand_suit_name": str(cand_suit_obj.get("name", "")) if isinstance(cand_suit_obj, dict) else "",
                })

        # ---- C2a: 一替二 (上装+下装 -> 连衣裙, penalty 0.90) ----
        if allow_cross and partner_item and target_cat_id in ("4", "5"):
            p_vid = str(partner_item.get("id_str") or partner_item.get("id") or "")
            p_bid = str(partner_item.get("base_id") or p_vid)
            p_full = self.wardrobe_store.all_by_id.get(p_bid) or self.wardrobe_store.all_by_id.get(p_vid)
            if p_full and str(p_full.get("category_id") or "") in ("4", "5") and p_bid != target_base_id:
                top_bid, bot_bid = (target_base_id, p_bid) if target_cat_id == "4" else (p_bid, target_base_id)
                top_vid, bot_vid = (target_vid, p_vid) if target_cat_id == "4" else (p_vid, target_vid)
                w_top, w_bot = 0.45, 0.55
                t_attr_syn = None
                t_sem_syn = None
                t_curve_syn = None
                if dual_cache is not None:
                    ta = dual_cache.get_attr_vec(top_vid, top_bid, "")
                    ba = dual_cache.get_attr_vec(bot_vid, bot_bid, "")
                    if ta is not None and ba is not None:
                        t_attr_syn = w_top * ta + w_bot * ba
                        n_a = float(np.linalg.norm(t_attr_syn))
                        if n_a > 1e-8:
                            t_attr_syn = (t_attr_syn / n_a).astype(np.float32)
                    tsi, tsg, tsd = dual_cache.get_sem_vec(top_vid, top_bid)
                    bsi, bsg, bsd = dual_cache.get_sem_vec(bot_vid, bot_bid)
                    syn_si = _l2_normalize_rows((w_top * tsi + w_bot * bsi)[None, :])[0] if (tsi is not None and bsi is not None) else (tsi if tsi is not None else bsi)
                    syn_sg = _l2_normalize_rows((w_top * tsg + w_bot * bsg)[None, :])[0] if (tsg is not None and bsg is not None) else (tsg if tsg is not None else bsg)
                    syn_sd = _l2_normalize_rows((w_top * tsd + w_bot * bsd)[None, :])[0] if (tsd is not None and bsd is not None) else (tsd if tsd is not None else bsd)
                    t_sem_syn = (syn_si, syn_sg, syn_sd)
                    if dual_cache.has_geo:
                        tc_raw, _ = dual_cache.get_geo_raw(top_vid, top_bid)
                        bc_raw, _ = dual_cache.get_geo_raw(bot_vid, bot_bid)
                        if tc_raw is not None and bc_raw is not None:
                            t_curve_syn = np.concatenate([_resample_curve(tc_raw, 14), _resample_curve(bc_raw, 18)], axis=0)
                pre_12 = self._prefilter_by_dual_geo(
                    top_vid, top_bid, "2", {"2"}, {top_bid, bot_bid}, dual_cache,
                    top_n=CROSS_PREFILTER_K,
                    t_curve_override=t_curve_syn,
                    t_attr_override=t_attr_syn,
                    t_sem_override=t_sem_syn,
                )
                for _pre_s, cand_base_id, cand_full, my_rec, vinfo in pre_12[:15]:
                    cvis = self._get_vis(vinfo["vid"]) or self._get_vis(cand_base_id)
                    s_rarity, s_dye_reach, dye_hint_text, dye_pal_names = self._build_entry_dye_and_rarity(
                        cand_full, my_rec, target_rarity, desired_colors, use_dye_target
                    )
                    s_color = self._lab_distribution_sim(target_vis, cvis) if (target_vis is not None and cvis is not None) else 0.40
                    old_12 = (16.2 * s_color + 3.0 * s_rarity) / 19.2
                    if dual_cache is not None:
                        c_attr = dual_cache.get_attr_vec(vinfo["vid"], cand_base_id, "")
                        if t_attr_syn is not None and c_attr is not None:
                            mu, sd = dual_cache._cal_table.get("2", (0.0, 0.15, 0.0, 0.15))[2:4]
                            s_attr = _calibrate_score(float(np.dot(t_attr_syn, c_attr)), mu, sd)
                        else:
                            s_attr = 0.5
                        c_si, c_sg, c_sd = dual_cache.get_sem_vec(vinfo["vid"], cand_base_id)
                        s_sem = dual_cache.score_sem_vecs(
                            t_sem_syn[0], t_sem_syn[1], t_sem_syn[2], c_si, c_sg, c_sd, "2"
                        ) if t_sem_syn else 0.5
                        if dual_cache.has_geo and t_curve_syn is not None:
                            c_raw, _ = dual_cache.get_geo_raw(vinfo["vid"], cand_base_id)
                            if c_raw is not None:
                                tcn = t_curve_syn / max(float(np.linalg.norm(t_curve_syn)), 1e-8)
                                ccn = c_raw / max(float(np.linalg.norm(c_raw)), 1e-8)
                                s_geo = _calibrate_score(float(np.dot(tcn, ccn)), *dual_cache._geo_cal_table.get("2", _GEO_CAL_FALLBACK))
                            else:
                                s_geo = 0.5
                        else:
                            s_geo = 0.5
                        w_old, w_attr, w_sem, w_geo = _normalize_outer_weights(
                            outer_weights, (dual_cache.blend_old, dual_cache.weight_attr, dual_cache.weight_sem, dual_cache.weight_geo)
                        )
                        final_s = (w_old * old_12 + w_attr * s_attr + w_sem * s_sem + w_geo * s_geo) * ONE_FOR_TWO_PENALTY
                    else:
                        final_s = old_12 * ONE_FOR_TWO_PENALTY
                        s_attr = s_sem = s_geo = None
                    cand_suit_obj = cand_full.get("suit")
                    cross_entries.append({
                        "kind": "one_for_two",
                        "covers": [top_bid, bot_bid],
                        "items": [vinfo["vid"]],
                        "penalty": ONE_FOR_TWO_PENALTY,
                        "vinfo": vinfo,
                        "cvis": cvis,
                        "raw_total": old_12,
                        "final_score": final_s,
                        "s_shape": s_geo if s_geo is not None else 0.5,
                        "s_struct": 0.5,
                        "s_color": s_color,
                        "s_color_nat": s_color,
                        "s_rarity": s_rarity,
                        "s_attr": s_attr,
                        "s_sem": s_sem,
                        "s_geo": s_geo,
                        "s_dye": s_dye_reach if use_dye_target else None,
                        "use_dye_advice": False,
                        "dye_advice_text": "",
                        "dye_pal_names": [],
                        "cand_base_id": cand_base_id,
                        "cand_full": cand_full,
                        "cand_style": str(cand_full.get("style_zh") or ""),
                        "cand_tags": list(cand_full.get("tags_zh") or format_tags(cand_full.get("tag_ids"))),
                        "cand_suit_id": str(cand_suit_obj.get("id", "")) if isinstance(cand_suit_obj, dict) else "",
                        "cand_suit_name": str(cand_suit_obj.get("name", "")) if isinstance(cand_suit_obj, dict) else "",
                    })

        # ---- C2b: 二替一 (连衣裙 -> 上装 top 15 × 下装 top 15 = 225 对, penalty 0.90) ----
        if allow_cross and target_cat_id == "2":
            top_curve_tgt = bot_curve_tgt = None
            if dual_cache is not None and dual_cache.has_geo:
                d_raw, _ = dual_cache.get_geo_raw(target_vid, target_base_id)
                if d_raw is not None:
                    top_curve_tgt = _resample_curve(d_raw[:14], 32)
                    bot_curve_tgt = _resample_curve(d_raw[14:], 32)
            top_15 = self._prefilter_by_dual_geo(
                target_vid, target_base_id, "4", {"4"}, {target_base_id}, dual_cache,
                top_n=15, t_curve_override=top_curve_tgt
            )
            bot_15 = self._prefilter_by_dual_geo(
                target_vid, target_base_id, "5", {"5"}, {target_base_id}, dual_cache,
                top_n=15, t_curve_override=bot_curve_tgt
            )
            pair_scored: list[tuple[float, dict[str, Any]]] = []
            for t_pre, t_bid, t_full, t_rec, t_vi in top_15:
                t_cvis = self._get_vis(t_vi["vid"]) or self._get_vis(t_bid)
                t_col = self._lab_distribution_sim(target_vis, t_cvis) if (target_vis is not None and t_cvis is not None) else 0.45
                t_s = 0.55 * t_pre + 0.45 * t_col
                for b_pre, b_bid, b_full, b_rec, b_vi in bot_15:
                    b_cvis = self._get_vis(b_vi["vid"]) or self._get_vis(b_bid)
                    b_col = self._lab_distribution_sim(target_vis, b_cvis) if (target_vis is not None and b_cvis is not None) else 0.45
                    b_s = 0.55 * b_pre + 0.45 * b_col
                    coord = self._pair_coordination(t_vi["vid"], t_bid, b_vi["vid"], b_bid, dual_cache)
                    pair_final = ((0.5 * t_s + 0.5 * b_s + 0.1 * coord) / 1.1) * TWO_FOR_ONE_PENALTY
                    pair_scored.append((pair_final, {
                        "kind": "two_for_one",
                        "covers": [target_base_id],
                        "items": [t_vi["vid"], b_vi["vid"]],
                        "penalty": TWO_FOR_ONE_PENALTY,
                        "vinfo": t_vi,
                        "cvis": t_cvis,
                        "raw_total": 0.5 * t_col + 0.5 * b_col,
                        "final_score": pair_final,
                        "s_shape": 0.5 * t_pre + 0.5 * b_pre,
                        "s_struct": coord,
                        "s_color": 0.5 * t_col + 0.5 * b_col,
                        "s_color_nat": 0.5 * t_col + 0.5 * b_col,
                        "s_rarity": 0.75,
                        "s_attr": 0.5 * t_pre + 0.5 * b_pre if dual_cache else None,
                        "s_sem": 0.5 * t_pre + 0.5 * b_pre if dual_cache else None,
                        "s_geo": 0.5 * t_pre + 0.5 * b_pre if (dual_cache and dual_cache.has_geo) else None,
                        "s_dye": None,
                        "use_dye_advice": False,
                        "dye_advice_text": "",
                        "dye_pal_names": [],
                        "cand_base_id": t_bid,
                        "cand_full": t_full,
                        "cand_style": str(t_full.get("style_zh") or ""),
                        "cand_tags": [],
                        "cand_suit_id": "",
                        "cand_suit_name": "",
                        "pair_items": [
                            {
                                "id_str": t_vi["vid"],
                                "base_id": t_bid,
                                "name": t_vi["name"],
                                "category_name": str(t_full.get("category_name") or ""),
                                "thumb_url": self._thumb_for(t_vi["vid"], t_bid),
                                "score": round(float(t_s), 4),
                            },
                            {
                                "id_str": b_vi["vid"],
                                "base_id": b_bid,
                                "name": b_vi["name"],
                                "category_name": str(b_full.get("category_name") or ""),
                                "thumb_url": self._thumb_for(b_vi["vid"], b_bid),
                                "score": round(float(b_s), 4),
                            },
                        ],
                    }))
            pair_scored.sort(key=lambda x: -x[0])
            for _, pe in pair_scored[:5]:
                cross_entries.append(pe)

        pool_all = selected + cross_entries
        best_overall_score = max((float(e["final_score"]) for e in pool_all), default=0.0)

        # ---- C3: 档3 组合平替 (仅当最佳 final < COMBO_TRIGGER_SCORE 0.55 时触发) ----
        combo_entries: list[dict[str, Any]] = []
        if allow_cross and dual_cache is not None and best_overall_score < COMBO_TRIGGER_SCORE:
            t_attr_u = dual_cache.get_attr_vec(target_vid, target_base_id, "")
            main_cat_set = set(ACCESSORY_CAT_IDS) if target_cat_id in ACCESSORY_CAT_IDS else {target_cat_id}
            main_10 = self._prefilter_by_dual_geo(
                target_vid, target_base_id, target_cat_id, main_cat_set, {target_base_id}, dual_cache, top_n=10
            )
            acc_owned: list[tuple[str, dict[str, Any], dict[str, Any], np.ndarray]] = []
            for abid, arec in self.wardrobe_store.my_by_id.items():
                if abid == target_base_id:
                    continue
                afull = self.wardrobe_store.all_by_id.get(abid)
                if not afull or str(afull.get("category_id") or "") not in ACCESSORY_CAT_IDS:
                    continue
                avars = self._owned_variants_for(afull, arec)
                if not avars:
                    continue
                avec = dual_cache.get_attr_vec(avars[0]["vid"], abid, "")
                if avec is not None:
                    acc_owned.append((abid, afull, avars[0], avec))

            t_si, t_sg, t_sd = dual_cache.get_sem_vec(target_vid, target_base_id)
            t_raw_c, t_sc_n = dual_cache.get_geo_raw(target_vid, target_base_id)
            t_cn = (t_raw_c / max(float(np.linalg.norm(t_raw_c)), 1e-8)).astype(np.float32) if t_raw_c is not None else None
            w_old, w_attr, w_sem, w_geo = _normalize_outer_weights(
                outer_weights, (dual_cache.blend_old, dual_cache.weight_attr, dual_cache.weight_sem, dual_cache.weight_geo)
            )
            c3_cands: list[tuple[float, dict[str, Any]]] = []
            for _mp, mbid, mfull, mrec, mvi in main_10:
                m_attr = dual_cache.get_attr_vec(mvi["vid"], mbid, "")
                if t_attr_u is None or m_attr is None:
                    continue
                diff_pos = np.maximum(t_attr_u - m_attr, 0.0)
                if float(diff_pos.max()) <= 1e-6:
                    continue
                # Top 10 accessories by dot product with positive diff vector
                acc_ranked = sorted(
                    ((float(np.dot(diff_pos, av)), ab, af, avi, av) for ab, af, avi, av in acc_owned if ab != mbid),
                    key=lambda x: -x[0],
                )[:10]
                m_si, m_sg, m_sd = dual_cache.get_sem_vec(mvi["vid"], mbid)
                m_cvis = self._get_vis(mvi["vid"]) or self._get_vis(mbid)
                m_col = self._lab_distribution_sim(target_vis, m_cvis) if (target_vis is not None and m_cvis is not None) else 0.40
                m_raw_c, m_sc_n = dual_cache.get_geo_raw(mvi["vid"], mbid)
                m_cn = (m_raw_c / max(float(np.linalg.norm(m_raw_c)), 1e-8)).astype(np.float32) if m_raw_c is not None else None
                s_geo_m = dual_cache.score_geo_vecs(t_cn, t_sc_n, m_cn, m_sc_n, target_cat_id) if (dual_cache.has_geo and t_cn is not None and m_cn is not None) else 0.5
                for _dp, abid, afull, avi, a_attr in acc_ranked:
                    comb_attr = np.maximum(m_attr, a_attr)
                    ca_n = float(np.linalg.norm(comb_attr))
                    if ca_n > 1e-8:
                        comb_attr = comb_attr / ca_n
                    cal = dual_cache._cal_table.get(target_cat_id)
                    mu_a, sd_a = (cal[2], cal[3]) if cal is not None else _ATTR_CAL_FALLBACK
                    s_attr_c = _calibrate_score(float(np.dot(t_attr_u, comb_attr)), mu_a, sd_a)

                    a_si, a_sg, a_sd = dual_cache.get_sem_vec(avi["vid"], abid)
                    c_si = (0.75 * m_si + 0.25 * a_si) if (m_si is not None and a_si is not None) else m_si
                    c_sg = (0.75 * m_sg + 0.25 * a_sg) if (m_sg is not None and a_sg is not None) else m_sg
                    c_sd = (0.75 * m_sd + 0.25 * a_sd) if (m_sd is not None and a_sd is not None) else m_sd
                    s_sem_c = dual_cache.score_sem_vecs(t_si, t_sg, t_sd, c_si, c_sg, c_sd, target_cat_id)

                    a_cvis = self._get_vis(avi["vid"]) or self._get_vis(abid)
                    a_col = self._lab_distribution_sim(target_vis, a_cvis) if (target_vis is not None and a_cvis is not None) else 0.40
                    comb_col = 0.8 * m_col + 0.2 * a_col
                    old_c = comb_col
                    final_c = (w_old * old_c + w_attr * s_attr_c + w_sem * s_sem_c + w_geo * s_geo_m) * COMBO_PENALTY

                    top1_idx = int(np.argmax(diff_pos * np.maximum(a_attr, 0.0)))
                    tag_lbl = dual_cache.tag_label_for_univ_idx(top1_idx)
                    a_cat_short = str(afull.get("category_name") or "").split("/")[-1]
                    reason_c = ui_text(
                        f"靠{a_cat_short}补「{tag_lbl}」",
                        f"靠{a_cat_short}補「{tag_lbl}」",
                        f"Add {a_cat_short} for \"{tag_lbl}\"",
                        f"{a_cat_short}で「{tag_lbl}」を補完",
                    )
                    c3_cands.append((final_c, {
                        "kind": "combo",
                        "covers": [target_base_id],
                        "items": [mvi["vid"], avi["vid"]],
                        "penalty": COMBO_PENALTY,
                        "vinfo": mvi,
                        "cvis": m_cvis,
                        "raw_total": old_c,
                        "final_score": final_c,
                        "s_shape": s_geo_m,
                        "s_struct": 0.5,
                        "s_color": comb_col,
                        "s_color_nat": comb_col,
                        "s_rarity": 0.7,
                        "s_attr": s_attr_c,
                        "s_sem": s_sem_c,
                        "s_geo": s_geo_m,
                        "s_dye": None,
                        "use_dye_advice": False,
                        "dye_advice_text": "",
                        "dye_pal_names": [],
                        "cand_base_id": mbid,
                        "cand_full": mfull,
                        "cand_style": str(mfull.get("style_zh") or ""),
                        "cand_tags": [],
                        "cand_suit_id": "",
                        "cand_suit_name": "",
                        "combo_reason": reason_c,
                        "pair_items": [
                            {
                                "id_str": mvi["vid"],
                                "base_id": mbid,
                                "name": mvi["name"],
                                "category_name": str(mfull.get("category_name") or ""),
                                "thumb_url": self._thumb_for(mvi["vid"], mbid),
                            },
                            {
                                "id_str": avi["vid"],
                                "base_id": abid,
                                "name": avi["name"],
                                "category_name": str(afull.get("category_name") or ""),
                                "thumb_url": self._thumb_for(avi["vid"], abid),
                            },
                        ],
                    }))
            c3_cands.sort(key=lambda x: -x[0])
            seen_main: set[str] = set()
            for _, ce in c3_cands:
                mb = ce["cand_base_id"]
                if mb in seen_main:
                    continue
                seen_main.add(mb)
                combo_entries.append(ce)
                if len(combo_entries) >= 3:
                    break

        if not pool_all and not combo_entries:
            t_cat_disp = loc.category_name(target_cat_name, eff_ui)
            return {
                "ok": True,
                "target": {
                    "id_str": target_vid,
                    "base_id": target_base_id,
                    "name": _loc_cloth_name(target_base_id, str(target_item.get("name") or target_full.get("name") or ""), eff_item, custom_names),
                    "category_name": target_cat_name,
                    "category_label": t_cat_disp,
                    "style_zh": target_style,
                    "tags_zh": target_tags,
                    "match_status": match_status,
                    "is_dyed": is_dyed,
                    "thumb_url": target_item.get("thumb_url") or "",
                    "custom_hints": custom_hints,
                },
                "self_dye_hint": self_dye_hint,
                "items": [],
                "slots": [],
                "combo_items": [],
                "total_candidates": 0,
                "refresh_seed": refresh_seed,
                "refresh_cycled": False,
                "degraded": dual_cache is None,
                "message": t_ui("rec.empty_same_cat", lang=eff_ui, cat=t_cat_disp),
            }

        slot_defs, overall_top, refresh_cycled = self._build_slots(
            pool_all, top_k, refresh_seed, dual_cache, use_dye_target
        )

        results = [
            self._serialize_item(i, e, target_cat_name, dual_cache, use_dye_target, custom_hints, eff_item, eff_ui, custom_names)
            for i, e in enumerate(overall_top, start=1)
        ]
        slots_out = [
            {
                "key": skey,
                "items": [
                    self._serialize_item(i, e, target_cat_name, dual_cache, use_dye_target, custom_hints, eff_item, eff_ui, custom_names)
                    for i, e in enumerate(s_list, start=1)
                ],
            }
            for skey, s_list in slot_defs
        ]
        combo_out = [
            self._serialize_item(i, e, target_cat_name, dual_cache, use_dye_target, custom_hints, eff_item, eff_ui, custom_names)
            for i, e in enumerate(combo_entries, start=1)
        ]

        return {
            "ok": True,
            "target": {
                "id_str": target_vid,
                "base_id": target_base_id,
                "name": _loc_cloth_name(target_base_id, str(target_item.get("name") or target_full.get("name") or ""), eff_item, custom_names),
                "base_name": _loc_cloth_name(target_base_id, str(target_full.get("name") or ""), eff_item, custom_names),
                "variant_label": target_item.get("variant_label") or "原色",
                "category_name": target_cat_name,
                "category_label": loc.category_name(target_cat_name, eff_ui),
                "rarity_str": loc.rarity_label(target_full.get("version") or target_full.get("rarity"), eff_ui) if (target_full.get("version") or target_full.get("rarity")) else "",
                "style_zh": target_style,
                "tags_zh": target_tags,
                "suit_name": target_item.get("suit_name") or "",
                "match_status": match_status,
                "match_label": target_item.get("match_label") or "",
                "is_dyed": is_dyed,
                "thumb_url": target_item.get("thumb_url") or "",
                "onbody_url": f"/images/details/{target_base_id}.webp",
                "custom_hints": custom_hints,
            },
            "self_dye_hint": self_dye_hint,
            "custom_hints": custom_hints,
            "items": results,
            "slots": slots_out,
            "combo_items": combo_out,
            "total_candidates": total_candidates,
            "top_k": top_k,
            "refresh_seed": refresh_seed,
            "refresh_cycled": refresh_cycled,
            "degraded": dual_cache is None,
            "has_geo": bool(dual_cache is not None and dual_cache.has_geo),
        }

    def recommend_full_outfit(
        self,
        clothes_items: list[dict[str, Any]],
        weights: dict[str, Any] | None = None,
        outer_weights: dict[str, Any] | None = None,
        allow_cross: bool = True,
        refresh_seed: int = 0,
        makeup_items: list[dict[str, Any]] | None = None,
        makeup_recommender: Any = None,
        mode: str = "aggressive",
        item_lang: str | None = None,
        ui_lang: str | None = None,
        custom_names: dict[str, dict[str, str]] | None = None,
    ) -> dict[str, Any]:
        """全套综合平替引擎（大件 + 配饰 + 妆容）：
        支持 aggressive（激进：缺件与已有件尽量全套平替）与 conservative（保守：缺件必换，
        约一半已有件保留原件或仅换同件染色变体，另一半替换为强相似平替）。
        使用快速双因子/几何预筛 + 主色距离构建候选池，按整套四维指标做组合优化。时间预算 <= 5s。"""
        import time as _time
        t0 = _time.monotonic()
        self._ensure_ready()
        eff_ui = normalize_lang_code(ui_lang, get_active_ui_lang()) if ui_lang else get_active_ui_lang()
        eff_item = normalize_lang_code(item_lang, eff_ui) if item_lang else eff_ui
        loc = get_item_locale_manager()
        dual_cache = self._ensure_dual_factors()
        mode_norm = "conservative" if str(mode or "").strip().lower() == "conservative" else "aggressive"

        MAIN_TYPES = (10, 90, 20, 30, 41, 50, 60)
        SLOT_WEIGHTS: dict[int, float] = {
            90: 3.5,  # 连衣裙
            30: 2.2,  # 上装
            41: 2.2,  # 下装
            20: 2.0,  # 外套
            10: 1.8,  # 发型
            60: 1.0,  # 鞋
            50: 0.8,  # 袜
        }

        def _slot_w(ct: int | None) -> float:
            if ct is None:
                return 0.45
            return SLOT_WEIGHTS.get(int(ct), 0.45)

        def _item_zone(ct: int | None) -> str:
            if ct == 10:
                return "hair"
            if ct in (90, 30, 41, 20):
                return "body"
            return "other"

        def _item_section(ct: int | None) -> str:
            return "main" if (ct is not None and int(ct) in MAIN_TYPES) else "acc"

        def _is_missing(it: dict[str, Any]) -> bool:
            return it.get("match_status") in ("red", "yellow")

        def _extract_item_feat(vid: str, bid: str, ct: int | None, override_colors: list[dict[str, Any]] | None = None) -> dict[str, Any]:
            is_hair = (ct == 10)
            vis = self._get_vis(vid, is_hair=is_hair) or self._get_vis(bid, is_hair=is_hair)
            if override_colors:
                labs_list = []
                ws_list = []
                for c in override_colors:
                    lab = c.get("lab")
                    if lab is not None:
                        labs_list.append(np.asarray(lab, dtype=np.float32)[:3])
                        ws_list.append(float(c.get("weight", 1.0) or 1.0))
                if labs_list:
                    dom_lab = np.stack(labs_list, axis=0)
                    dom_w = np.asarray(ws_list, dtype=np.float32)
                    s_w = float(np.sum(dom_w))
                    dom_w = dom_w / s_w if s_w > 1e-6 else np.full((len(labs_list),), 1.0 / len(labs_list), dtype=np.float32)
                elif vis is not None:
                    dom_lab = np.asarray(vis["dom_lab"], dtype=np.float32)
                    dom_w = np.asarray(vis["dom_w"], dtype=np.float32)
                else:
                    dom_lab = np.zeros((0, 3), dtype=np.float32)
                    dom_w = np.zeros((0,), dtype=np.float32)
            elif vis is not None:
                dom_lab = np.asarray(vis["dom_lab"], dtype=np.float32)
                dom_w = np.asarray(vis["dom_w"], dtype=np.float32)
            else:
                dom_lab = np.zeros((0, 3), dtype=np.float32)
                dom_w = np.zeros((0,), dtype=np.float32)

            if dom_lab.shape[0] > 0:
                valid = dom_w > 1e-4
                dom_lab = dom_lab[valid]
                dom_w = dom_w[valid]
                sw = float(np.sum(dom_w))
                if sw > 1e-6:
                    dom_w = dom_w / sw

            primary_lab = dom_lab[0] if dom_lab.shape[0] > 0 else None

            attr_v = None
            sem_v = None
            geo_c = None
            geo_s = None
            if dual_cache is not None:
                av = dual_cache._attr_univ_norm.get(vid)
                if av is None:
                    av = dual_cache._attr_univ_norm.get(bid)
                if av is not None:
                    attr_v = np.asarray(av, dtype=np.float32)
                si, _sg, _sd = dual_cache.get_sem_vec(vid, bid)
                if si is not None:
                    sem_v = np.asarray(si, dtype=np.float32)
                if dual_cache.has_geo and dual_cache._geo_curve_n is not None and dual_cache._geo_scalars_n is not None:
                    gi = dual_cache._geo_idx.get(vid)
                    if gi is None:
                        gi = dual_cache._geo_idx.get(bid)
                    if gi is not None:
                        geo_c = np.asarray(dual_cache._geo_curve_n[gi], dtype=np.float32)
                        geo_s = np.asarray(dual_cache._geo_scalars_n[gi], dtype=np.float32)

            vis_geo = np.asarray(vis["geo"], dtype=np.float32) if (vis is not None and "geo" in vis) else None
            full_rec = self.wardrobe_store.all_by_id.get(bid) or {}
            tags = []
            st_zh = str(full_rec.get("style_zh") or full_rec.get("style") or "")
            if st_zh:
                tags.append(st_zh)
            for tg in (full_rec.get("tags_zh") or full_rec.get("tags") or []):
                if isinstance(tg, str) and tg:
                    tags.append(tg)

            return {
                "dom_lab": dom_lab,
                "dom_w": dom_w,
                "primary_lab": primary_lab,
                "attr_v": attr_v,
                "sem_v": sem_v,
                "geo_c": geo_c,
                "geo_s": geo_s,
                "vis_geo": vis_geo,
                "tags": set(tags),
                "w": _slot_w(ct),
                "zone": _item_zone(ct),
                "vid": vid,
                "bid": bid,
            }

        def _dom_color_sim(feat_a: dict[str, Any], feat_b: dict[str, Any]) -> float:
            la, wa = feat_a["dom_lab"], feat_a["dom_w"]
            lb, wb = feat_b["dom_lab"], feat_b["dom_w"]
            if la.shape[0] == 0 or lb.shape[0] == 0:
                return 0.5
            diff = la[:, None, :] - lb[None, :, :]
            de = np.sqrt(np.sum(diff * diff, axis=2))
            sm = np.exp(-de / 30.0)
            a2b = float(np.sum(np.max(sm, axis=1) * wa))
            b2a = float(np.sum(np.max(sm, axis=0) * wb))
            return 0.5 * (a2b + b2a)

        def _make_original_cand(it: dict[str, Any], feat: dict[str, Any]) -> dict[str, Any]:
            vid = str(it.get("id_str") or it.get("base_id") or "")
            bid = str(it.get("base_id") or vid)
            ct = int(it["cloth_type"]) if it.get("cloth_type") is not None else None
            return {
                "id_str": vid,
                "base_id": bid,
                "name": str(it.get("name") or ""),
                "thumb_url": str(it.get("thumb_url") or self._thumb_for(vid, bid)),
                "onbody_url": str(it.get("onbody_url") or ""),
                "variant_label": str(it.get("variant_label") or ""),
                "variant_stamp": str(it.get("variant_stamp") or ""),
                "dye_advice_text": "",
                "match_pct": 100,
                "pre_score": 1.0,
                "kind": "keep",
                "section": _item_section(ct),
                "is_makeup": False,
                "covers": [bid],
                "pair_items": [],
                "is_original": True,
                "change_type": "keep",
                "_feat": feat,
            }

        def _fast_outfit_pool(it: dict[str, Any], tgt_feat: dict[str, Any], is_miss: bool, want_k: int = 8) -> list[dict[str, Any]]:
            vid = str(it.get("id_str") or it.get("base_id") or "")
            bid = str(it.get("base_id") or vid)
            ct = int(it["cloth_type"]) if it.get("cloth_type") is not None else None
            tgt_full = self.wardrobe_store.all_by_id.get(bid) or self.wardrobe_store.all_by_id.get(vid) or {}
            tgt_cat_id = str(tgt_full.get("category_id") or it.get("category_id") or "")
            if not tgt_cat_id:
                return []

            exclude_ids = {bid}
            same_pre = self._prefilter_by_dual_geo(
                vid, bid, tgt_cat_id, {tgt_cat_id}, exclude_ids, dual_cache, top_n=28
            )
            scored_rows: list[tuple[float, str, dict[str, Any], dict[str, Any], dict[str, Any], str]] = []
            for pre_s, c_bid, c_full, _my_rec, vinfo in same_pre:
                c_feat = _extract_item_feat(str(vinfo.get("vid") or c_bid), c_bid, ct)
                c_col = _dom_color_sim(tgt_feat, c_feat)
                combo_pre = 0.65 * float(pre_s) + 0.35 * c_col
                scored_rows.append((combo_pre, c_bid, c_full, vinfo, c_feat, "same"))

            if allow_cross and (tgt_cat_id in ACCESSORY_CAT_IDS or tgt_cat_id in GARMENT_CROSS_CAT_IDS):
                sib_cats = (
                    (set(ACCESSORY_CAT_IDS) - {tgt_cat_id})
                    if tgt_cat_id in ACCESSORY_CAT_IDS
                    else (set(GARMENT_CROSS_CAT_IDS) - {tgt_cat_id})
                )
                cross_pre = self._prefilter_by_dual_geo(
                    vid, bid, tgt_cat_id, sib_cats, exclude_ids, dual_cache, top_n=12
                )
                pen = CROSS_PENALTY_ACCESSORY if tgt_cat_id in ACCESSORY_CAT_IDS else CROSS_PENALTY_GARMENT
                for pre_s, c_bid, c_full, _my_rec, vinfo in cross_pre:
                    c_feat = _extract_item_feat(str(vinfo.get("vid") or c_bid), c_bid, ct)
                    c_col = _dom_color_sim(tgt_feat, c_feat)
                    combo_pre = (0.65 * float(pre_s) + 0.35 * c_col) * pen
                    scored_rows.append((combo_pre, c_bid, c_full, vinfo, c_feat, "cross"))

            scored_rows.sort(key=lambda x: x[0], reverse=True)
            out: list[dict[str, Any]] = []
            seen: set[str] = set()
            for combo_pre, c_bid, c_full, vinfo, c_feat, kind in scored_rows:
                if c_bid in seen:
                    continue
                seen.add(c_bid)
                c_vid = str(vinfo.get("vid") or c_bid)
                out.append({
                    "id_str": c_vid,
                    "base_id": c_bid,
                    "name": _loc_cloth_name(c_bid, str(c_full.get("name") or c_bid), eff_item, custom_names),
                    "thumb_url": self._thumb_for(c_vid, c_bid),
                    "onbody_url": f"/images/details/{c_bid}.webp" if has_image("details", f"{c_bid}.webp") else "",
                    "variant_label": str(vinfo.get("label") or ""),
                    "variant_stamp": str(vinfo.get("stamp") or ""),
                    "dye_advice_text": "",
                    "match_pct": self._score_to_pct(combo_pre),
                    "pre_score": float(combo_pre),
                    "kind": kind,
                    "section": _item_section(ct),
                    "is_makeup": False,
                    "covers": [bid],
                    "pair_items": [],
                    "is_original": False,
                    "change_type": "missing" if is_miss else "optimize",
                    "_feat": c_feat,
                })
                if len(out) >= want_k:
                    break
            return out

        # 1. Collect all non-hidden, found clothing items (missing AND owned)
        eligible = [
            it for it in (clothes_items or [])
            if isinstance(it, dict)
            and not it.get("is_makeup")
            and not it.get("is_hidden_in_outfit")
            and it.get("found")
            and it.get("match_status") != "hidden"
        ]
        # Prioritize: missing items first -> main garments -> owned accessories
        def _priority_key(it: dict[str, Any]) -> tuple[int, int]:
            ct = int(it["cloth_type"]) if it.get("cloth_type") is not None else 999
            is_miss = 0 if _is_missing(it) else 1
            is_main = 0 if ct in MAIN_TYPES else 1
            return (is_miss, is_main)

        eligible.sort(key=_priority_key)

        target_feats: list[dict[str, Any]] = []
        for it in eligible:
            vid = str(it.get("id_str") or it.get("base_id") or "")
            bid = str(it.get("base_id") or vid)
            ct = int(it["cloth_type"]) if it.get("cloth_type") is not None else None
            override_colors = None
            if it.get("is_dyed") and isinstance(it.get("dye_colors"), list):
                override_colors = it.get("dye_colors")
            target_feats.append(_extract_item_feat(vid, bid, ct, override_colors=override_colors))

        def _aggregate_outfit_profile(feats: list[dict[str, Any]]) -> dict[str, Any]:
            lab_chunks = []
            w_chunks = []
            for f in feats:
                if f["dom_lab"].shape[0] > 0:
                    lab_chunks.append(f["dom_lab"])
                    w_chunks.append(f["dom_w"] * f["w"])
            if lab_chunks:
                all_labs = np.concatenate(lab_chunks, axis=0)
                all_ws = np.concatenate(w_chunks, axis=0)
                sw = float(np.sum(all_ws))
                if sw > 1e-6:
                    all_ws = all_ws / sw
                mean_L = float(np.sum(all_labs[:, 0] * all_ws))
                mean_a = float(np.sum(all_labs[:, 1] * all_ws))
                mean_b = float(np.sum(all_labs[:, 2] * all_ws))
                warmth = mean_b + 0.5 * mean_a
                chromas = np.sqrt(all_labs[:, 1] ** 2 + all_labs[:, 2] ** 2)
                mean_c = float(np.sum(chromas * all_ws))
            else:
                all_labs = np.zeros((0, 3), dtype=np.float32)
                all_ws = np.zeros((0,), dtype=np.float32)
                mean_L, warmth, mean_c = 50.0, 0.0, 0.0

            attr_sum = None
            sem_sum = None
            tag_counts: dict[str, float] = {}
            for f in feats:
                if f["attr_v"] is not None:
                    if attr_sum is None:
                        attr_sum = f["attr_v"] * f["w"]
                    elif attr_sum.shape == f["attr_v"].shape:
                        attr_sum = attr_sum + f["attr_v"] * f["w"]
                if f["sem_v"] is not None:
                    if sem_sum is None:
                        sem_sum = f["sem_v"] * f["w"]
                    elif sem_sum.shape == f["sem_v"].shape:
                        sem_sum = sem_sum + f["sem_v"] * f["w"]
                for tg in f["tags"]:
                    tag_counts[tg] = tag_counts.get(tg, 0.0) + f["w"]

            if attr_sum is not None:
                n = float(np.linalg.norm(attr_sum))
                attr_sum = attr_sum / n if n > 1e-6 else None
            if sem_sum is not None:
                n = float(np.linalg.norm(sem_sum))
                sem_sum = sem_sum / n if n > 1e-6 else None

            zones: dict[str, dict[str, Any]] = {}
            for zname in ("body", "hair", "other"):
                gc_sum = None
                gs_sum = None
                gs_w = 0.0
                vg_sum = None
                for f in feats:
                    if f["zone"] != zname:
                        continue
                    if f["geo_c"] is not None:
                        if gc_sum is None:
                            gc_sum = f["geo_c"] * f["w"]
                        elif gc_sum.shape == f["geo_c"].shape:
                            gc_sum = gc_sum + f["geo_c"] * f["w"]
                    if f["geo_s"] is not None:
                        if gs_sum is None:
                            gs_sum = f["geo_s"] * f["w"]
                        elif gs_sum.shape == f["geo_s"].shape:
                            gs_sum = gs_sum + f["geo_s"] * f["w"]
                        gs_w += f["w"]
                    if f["vis_geo"] is not None:
                        if vg_sum is None:
                            vg_sum = f["vis_geo"] * f["w"]
                        elif vg_sum.shape == f["vis_geo"].shape:
                            vg_sum = vg_sum + f["vis_geo"] * f["w"]
                if gc_sum is not None:
                    n = float(np.linalg.norm(gc_sum))
                    gc_sum = gc_sum / n if n > 1e-6 else None
                if gs_sum is not None and gs_w > 1e-6:
                    gs_sum = gs_sum / gs_w
                if vg_sum is not None:
                    n = float(np.linalg.norm(vg_sum))
                    vg_sum = vg_sum / n if n > 1e-6 else None
                zones[zname] = {"gc": gc_sum, "gs": gs_sum, "vg": vg_sum}

            return {
                "labs": all_labs,
                "ws": all_ws,
                "mean_L": mean_L,
                "warmth": warmth,
                "mean_c": mean_c,
                "attr": attr_sum,
                "sem": sem_sum,
                "tags": tag_counts,
                "zones": zones,
            }

        target_prof = _aggregate_outfit_profile(target_feats)

        # 2. Fast candidate pool building (real lookalike substitutes; conservative keeps ~half owned or recolors)
        slot_entries: list[tuple[dict[str, Any], bool, list[dict[str, Any]]]] = []
        raw_pools: list[list[dict[str, Any]]] = []
        for idx_it, it in enumerate(eligible):
            is_miss = _is_missing(it)
            t_feat = target_feats[idx_it]
            pool: list[dict[str, Any]] = []
            if (_time.monotonic() - t0) < 3.5:
                pool = _fast_outfit_pool(it, t_feat, is_miss, want_k=8)
            raw_pools.append(pool)

        keep_owned_set: set[int] = set()
        if mode_norm == "conservative":
            owned_indices = [i for i, it in enumerate(eligible) if not _is_missing(it)]
            if len(owned_indices) >= 2:
                keep_n = len(owned_indices) // 2
                # Sort by weakest lookalike pre_score first so most distinctive owned items are kept
                ranked_owned = sorted(
                    owned_indices,
                    key=lambda i: float(raw_pools[i][0].get("pre_score") or 0.0) if raw_pools[i] else -1.0,
                )
                rot = int(refresh_seed or 0) % len(ranked_owned)
                rotated = ranked_owned[rot:] + ranked_owned[:rot]
                keep_owned_set = set(rotated[:keep_n])
            elif len(owned_indices) == 1:
                keep_owned_set = set(owned_indices)

        for idx_it, it in enumerate(eligible):
            is_miss = _is_missing(it)
            t_feat = target_feats[idx_it]
            pool = list(raw_pools[idx_it])
            if not is_miss:
                if mode_norm == "conservative" and idx_it in keep_owned_set:
                    kept_pool: list[dict[str, Any]] = [_make_original_cand(it, t_feat)]
                    vid = str(it.get("id_str") or it.get("base_id") or "")
                    bid = str(it.get("base_id") or vid)
                    ct = int(it["cloth_type"]) if it.get("cloth_type") is not None else None
                    c_full = self.wardrobe_store.all_by_id.get(bid)
                    my_rec = self.wardrobe_store.my_by_id.get(bid)
                    if c_full and my_rec:
                        for vinfo in self._owned_variants_for(c_full, my_rec):
                            c_vid = str(vinfo.get("vid") or "")
                            if c_vid and c_vid != vid:
                                r_feat = _extract_item_feat(c_vid, bid, ct)
                                kept_pool.append({
                                    "id_str": c_vid,
                                    "base_id": bid,
                                    "name": str(c_full.get("name") or bid),
                                    "thumb_url": self._thumb_for(c_vid, bid),
                                    "onbody_url": f"/images/details/{bid}.webp" if has_image("details", f"{bid}.webp") else "",
                                    "variant_label": str(vinfo.get("label") or ""),
                                    "variant_stamp": str(vinfo.get("stamp") or ""),
                                    "dye_advice_text": "",
                                    "match_pct": 92,
                                    "pre_score": 0.92,
                                    "kind": "recolor",
                                    "section": _item_section(ct),
                                    "is_makeup": False,
                                    "covers": [bid],
                                    "pair_items": [],
                                    "is_original": False,
                                    "change_type": "optimize",
                                    "_feat": r_feat,
                                })
                                break
                    pool = kept_pool
                else:
                    min_pre = 0.50 if mode_norm == "conservative" else 0.45
                    if not pool or pool[0].get("pre_score", 0.0) < min_pre:
                        pool.append(_make_original_cand(it, t_feat))
            elif not pool:
                pool.append(_make_original_cand(it, t_feat))
            slot_entries.append((it, is_miss, pool))

        # 3. Outfit-level 4-factor scoring (ZERO single-item score in final score)
        def _eval_plan(picks: list[int]) -> tuple[float, float, float, float, float, list[int]]:
            active_idx: list[int] = []
            covered: set[str] = set()
            active_feats: list[dict[str, Any]] = []
            for idx_m, pick_i in enumerate(picks):
                tgt, _is_m, pool = slot_entries[idx_m]
                tgt_bid = str(tgt.get("base_id") or tgt.get("id_str") or "")
                if tgt_bid in covered:
                    continue
                cand = pool[pick_i]
                for cv in (cand.get("covers") or [tgt_bid]):
                    covered.add(str(cv))
                active_idx.append(idx_m)
                active_feats.append(cand["_feat"])
            if not active_feats:
                return 0.0, 0.0, 0.0, 0.0, 0.0, []

            cand_prof = _aggregate_outfit_profile(active_feats)

            t_labs, t_ws = target_prof["labs"], target_prof["ws"]
            c_labs, c_ws = cand_prof["labs"], cand_prof["ws"]
            if t_labs.shape[0] > 0 and c_labs.shape[0] > 0:
                diff = t_labs[:, None, :] - c_labs[None, :, :]
                de = np.sqrt(np.sum(diff * diff, axis=2))
                sim_mat = np.exp(-de / 28.0)
                t_to_c = float(np.sum(np.max(sim_mat, axis=1) * t_ws))
                c_to_t = float(np.sum(np.max(sim_mat, axis=0) * c_ws))
                pal_sim = 0.5 * (t_to_c + c_to_t)
                l_sim = math.exp(-abs(target_prof["mean_L"] - cand_prof["mean_L"]) / 30.0)
                w_sim = math.exp(-abs(target_prof["warmth"] - cand_prof["warmth"]) / 35.0)
                c_sim = math.exp(-abs(target_prof["mean_c"] - cand_prof["mean_c"]) / 28.0)
                bal_sim = (l_sim + w_sim + c_sim) / 3.0
                color_sim = 0.65 * pal_sim + 0.35 * bal_sim
            else:
                color_sim = 0.5

            style_parts = []
            if target_prof["attr"] is not None and cand_prof["attr"] is not None and target_prof["attr"].shape == cand_prof["attr"].shape:
                style_parts.append(float(np.clip((float(np.dot(target_prof["attr"], cand_prof["attr"])) + 1.0) * 0.5, 0.0, 1.0)))
            if target_prof["sem"] is not None and cand_prof["sem"] is not None and target_prof["sem"].shape == cand_prof["sem"].shape:
                style_parts.append(float(np.clip((float(np.dot(target_prof["sem"], cand_prof["sem"])) + 1.0) * 0.5, 0.0, 1.0)))
            if style_parts:
                style_sim = sum(style_parts) / len(style_parts)
            else:
                t_tags, c_tags = target_prof["tags"], cand_prof["tags"]
                keys = set(t_tags.keys()) | set(c_tags.keys())
                if keys:
                    dot = sum(t_tags.get(k, 0.0) * c_tags.get(k, 0.0) for k in keys)
                    nt = math.sqrt(sum(v * v for v in t_tags.values()))
                    nc = math.sqrt(sum(v * v for v in c_tags.values()))
                    style_sim = dot / (nt * nc) if (nt > 1e-6 and nc > 1e-6) else 0.5
                else:
                    style_sim = 0.5

            zone_weights = {"body": 0.55, "hair": 0.30, "other": 0.15}
            z_num = 0.0
            z_den = 0.0
            for zname, zw in zone_weights.items():
                tz = target_prof["zones"][zname]
                cz = cand_prof["zones"][zname]
                if tz["gc"] is not None and cz["gc"] is not None and tz["gc"].shape == cz["gc"].shape:
                    cs = float(np.clip((float(np.dot(tz["gc"], cz["gc"])) + 1.0) * 0.5, 0.0, 1.0))
                    if tz["gs"] is not None and cz["gs"] is not None and tz["gs"].shape == cz["gs"].shape:
                        ss = math.exp(-float(np.mean(np.abs(tz["gs"] - cz["gs"]))))
                        zs = 0.70 * cs + 0.30 * ss
                    else:
                        zs = cs
                    z_num += zw * zs
                    z_den += zw
                elif tz["vg"] is not None and cz["vg"] is not None and tz["vg"].shape == cz["vg"].shape:
                    zs = float(np.clip((float(np.dot(tz["vg"], cz["vg"])) + 1.0) * 0.5, 0.0, 1.0))
                    z_num += zw * zs
                    z_den += zw
            silhouette_sim = (z_num / z_den) if z_den > 1e-6 else 0.5

            if len(active_feats) <= 1:
                coord_sim = 1.0
            else:
                pw_num = 0.0
                pw_den = 0.0
                for ai in range(len(active_feats)):
                    fa = active_feats[ai]
                    for bi in range(ai + 1, len(active_feats)):
                        fb = active_feats[bi]
                        pair_w = math.sqrt(fa["w"] * fb["w"])
                        hc = _hue_coord_sim(fa["primary_lab"], fb["primary_lab"])
                        if fa["attr_v"] is not None and fb["attr_v"] is not None and fa["attr_v"].shape == fb["attr_v"].shape:
                            ac = float(np.clip((float(np.dot(fa["attr_v"], fb["attr_v"])) + 1.0) * 0.5, 0.0, 1.0))
                        else:
                            ac = 0.5
                        pw_num += pair_w * (0.5 * hc + 0.5 * ac)
                        pw_den += pair_w
                coord_sim = (pw_num / pw_den) if pw_den > 1e-6 else 1.0

            outfit_sim = 0.36 * color_sim + 0.36 * style_sim + 0.28 * silhouette_sim
            total = 0.80 * outfit_sim + 0.20 * coord_sim
            return total, coord_sim, color_sim, style_sim, silhouette_sim, active_idx

        def _run_local_search(init_picks: list[int], lock_slot: int | None = None) -> tuple[list[int], float, float, float, float, float, list[int]]:
            cur_picks = list(init_picks)
            b_tot, b_co, b_cl, b_st, b_si, b_act = _eval_plan(cur_picks)
            for _round in range(8):
                if _time.monotonic() - t0 > 4.6:
                    break
                improved = False
                for idx_m in range(len(slot_entries)):
                    if _time.monotonic() - t0 > 4.6:
                        break
                    if lock_slot is not None and idx_m == lock_slot:
                        continue
                    cur_p = cur_picks[idx_m]
                    pool = slot_entries[idx_m][2]
                    for alt_p in range(len(pool)):
                        if alt_p == cur_p:
                            continue
                        cur_picks[idx_m] = alt_p
                        tot, co, cl, st, si, act = _eval_plan(cur_picks)
                        if tot > b_tot + 1e-5:
                            b_tot, b_co, b_cl, b_st, b_si, b_act = tot, co, cl, st, si, act
                            cur_p = alt_p
                            improved = True
                        else:
                            cur_picks[idx_m] = cur_p
                    cur_picks[idx_m] = cur_p
                if not improved:
                    break
            return cur_picks, b_tot, b_co, b_cl, b_st, b_si, b_act

        alt_slots = [
            i for i, (_it, _m, pool) in enumerate(slot_entries)
            if len(pool) > 1
        ]
        # Cycle anchor across main garments first, then accessories
        alt_slots.sort(key=lambda i: (0 if slot_entries[i][0].get("cloth_type") in MAIN_TYPES else 1, i))

        picks: list[int] = []
        best_total, best_coord, best_color, best_style, best_sil, best_active = 0.0, 0.0, 0.0, 0.0, 0.0, []
        if slot_entries:
            base_picks, best_total, best_coord, best_color, best_style, best_sil, best_active = _run_local_search([0] * len(slot_entries))
            picks = base_picks
            if refresh_seed > 0 and alt_slots:
                diff_options: list[tuple[int, int]] = []
                for s_idx in alt_slots:
                    pool = slot_entries[s_idx][2]
                    for c_idx in range(len(pool)):
                        if c_idx != base_picks[s_idx] and not pool[c_idx].get("is_original"):
                            diff_options.append((s_idx, c_idx))
                if diff_options:
                    s_idx, c_idx = diff_options[(refresh_seed - 1) % len(diff_options)]
                    seed_init = list(base_picks)
                    seed_init[s_idx] = c_idx
                    picks, best_total, best_coord, best_color, best_style, best_sil, best_active = _run_local_search(seed_init, lock_slot=s_idx)

        # 4. Collect changed clothes items ordered by section: main -> acc
        main_out: list[dict[str, Any]] = []
        acc_out: list[dict[str, Any]] = []
        missing_replaced = 0
        owned_optimized = 0
        for idx_m in best_active:
            tgt, is_miss, pool = slot_entries[idx_m]
            chosen_raw = pool[picks[idx_m]]
            if chosen_raw.get("is_original"):
                continue
            chosen = {k: v for k, v in chosen_raw.items() if k != "_feat"}
            chosen["change_type"] = "missing" if is_miss else "optimize"
            if is_miss:
                missing_replaced += 1
            else:
                owned_optimized += 1
            chosen["target_id_str"] = str(tgt.get("id_str") or "")
            t_bid = str(tgt.get("base_id") or tgt.get("id_str") or "")
            chosen["target_base_id"] = t_bid
            chosen["target_name"] = _loc_cloth_name(t_bid, str(tgt.get("name") or ""), eff_item, custom_names)
            t_cat_raw = str(tgt.get("category_name") or tgt.get("category_short") or "")
            chosen["target_category_short"] = loc.category_name(t_cat_raw, eff_ui)
            if chosen.get("section") == "main":
                main_out.append(chosen)
            else:
                acc_out.append(chosen)

        # 5. Include Makeup (妆容) as the 3rd section
        mk_out: list[dict[str, Any]] = []
        if makeup_recommender is not None and isinstance(makeup_items, list):
            owned_mk_pos = 0
            for mk in makeup_items:
                if not isinstance(mk, dict) or mk.get("is_hidden_in_outfit") or not mk.get("found"):
                    continue
                if (_time.monotonic() - t0) > 4.7:
                    break
                is_mk_miss = mk.get("match_status") == "red"
                if mode_norm == "conservative" and not is_mk_miss:
                    keep_this_mk = ((owned_mk_pos + int(refresh_seed or 0)) % 2 == 0)
                    owned_mk_pos += 1
                    if keep_this_mk:
                        continue
                try:
                    mres = makeup_recommender.recommend(
                        mk, top_k=5, item_lang=eff_item, ui_lang=eff_ui, custom_names=custom_names
                    )
                except Exception:
                    continue
                mcands = list((mres or {}).get("items") or [])
                if not mcands:
                    continue
                pick_mk = mcands[int(refresh_seed or 0) % min(3, len(mcands))]
                if is_mk_miss:
                    missing_replaced += 1
                else:
                    owned_optimized += 1
                mk_bid = str(mk.get("base_id") or mk.get("id_str") or "")
                mk_cat_raw = str(mk.get("category_name") or mk.get("category_short") or "")
                mk_out.append({
                    "id_str": str(pick_mk.get("id_str") or pick_mk.get("base_id") or ""),
                    "base_id": str(pick_mk.get("base_id") or pick_mk.get("id_str") or ""),
                    "name": str(pick_mk.get("name") or ""),
                    "thumb_url": str(pick_mk.get("thumb_url") or ""),
                    "onbody_url": str(pick_mk.get("onbody_url") or ""),
                    "variant_label": str(pick_mk.get("variant_label") or ""),
                    "variant_stamp": str(pick_mk.get("variant_stamp") or ""),
                    "dye_advice_text": "",
                    "match_pct": int(pick_mk.get("match_pct") or 0),
                    "kind": "makeup",
                    "section": "makeup",
                    "is_makeup": True,
                    "covers": [],
                    "pair_items": [],
                    "change_type": "missing" if is_mk_miss else "optimize",
                    "target_id_str": str(mk.get("id_str") or ""),
                    "target_base_id": mk_bid,
                    "target_name": _loc_makeup_name(mk_bid, str(mk.get("name") or ""), eff_item, custom_names),
                    "target_category_short": loc.category_name(mk_cat_raw, eff_ui),
                })

        plan_items = main_out + acc_out + mk_out

        return {
            "ok": True,
            "mode": mode_norm,
            "plan_items": plan_items,
            "total_score": round(best_total, 4),
            "total_pct": int(round(max(0.0, min(1.0, best_total)) * 100)),
            "coord_score": round(best_coord, 4),
            "coord_pct": int(round(max(0.0, min(1.0, best_coord)) * 100)),
            "color_pct": int(round(max(0.0, min(1.0, best_color)) * 100)),
            "style_pct": int(round(max(0.0, min(1.0, best_style)) * 100)),
            "silhouette_pct": int(round(max(0.0, min(1.0, best_sil)) * 100)),
            "missing_replaced_count": missing_replaced,
            "owned_optimized_count": owned_optimized,
            "refresh_seed": refresh_seed,
            "elapsed_ms": int((_time.monotonic() - t0) * 1000),
        }


# ---------------------------------------------------------------------------
# 5. 专属妆容上脸实妆图平替推荐引擎（仅基于上脸效果图，绝不照搬服装逻辑）
# ---------------------------------------------------------------------------

_MK_CELL_4X4 = ((np.arange(80)[:, None] // 20) * 4 + (np.arange(80)[None, :] // 20)).astype(np.int32)


def _crop_face_80(img: Image.Image) -> np.ndarray:
    """将 192×267 妆容特写图精准裁切至暖暖面部核心区并缩放为 80×80 RGB。"""
    rgb = img.convert("RGB")
    w, h = rgb.size
    box = (int(w * 0.10), int(h * 0.12), int(w * 0.90), int(h * 0.84))
    return np.asarray(rgb.crop(box).resize((80, 80), Image.Resampling.BILINEAR), dtype=np.float32)


def _extract_makeup_face_features(
    face_rgb: np.ndarray,
    med_lab: np.ndarray,
    cat_roi: np.ndarray,
) -> dict[str, np.ndarray]:
    """
    基于同部位上脸实妆图的中值脸部参考（med_lab）与自动学到的五官活性掩码（cat_roi），
    提取专属于妆容的 3 组上脸观感特征：
    - 妆色与色系 (mk_dom_lab, mk_dom_w, mk_lab_hist, mk_col_stats)
    - 妆形与落位范围 (mk_map 20×20=400d, mk_geo 12d)
    - 浓淡与光影质感 (mk_hog 128d, mk_tex 6d)
    """
    img_lab = rgb_uint8_to_lab(face_rgb)
    diff_de = fashion_delta_e(img_lab, med_lab)
    # 乘以该部位自动学到的五官 ROI 先验，彻底消除背景或发丝微小噪声
    roi_de = diff_de * (0.25 + 0.75 * cat_roi)

    # 自适应提取实际着妆区域概率（高差分像素 = 实际涂抹的唇色/瞳孔/眉/睫毛/眼影腮红）
    p85 = float(np.percentile(roi_de, 85))
    p96 = float(np.percentile(roi_de, 96))
    lo = max(2.2, p85 * 0.65)
    hi = max(lo + 4.0, p96 * 1.15)
    fg_prob = np.clip((roi_de - lo) / (hi - lo), 0.0, 1.0).astype(np.float32)

    active_mask = fg_prob > 0.25
    if int(active_mask.sum()) < 12:
        thr = float(np.percentile(roi_de, 93))
        active_mask = roi_de >= thr
        fg_prob = np.where(active_mask, np.clip(roi_de / max(thr * 2.0, 1.0), 0.2, 1.0), 0.0).astype(np.float32)

    # --- 1) 妆色与色系特征（只统计实际着妆像素的真实 CIELAB 色彩！） ---
    fg_labs = img_lab[active_mask]
    dom_lab, dom_w = _dominant_lab_clusters(fg_labs, k=3)

    # 32 维精细 CIELAB 色彩直方图（2 L × 4 a × 4 b，敏感区分粉/橘/红/紫/棕/蓝/金）
    l_bin = np.clip((fg_labs[:, 0] / 100.0 * 2.0).astype(np.int32), 0, 1)
    a_bin = np.clip(((fg_labs[:, 1] + 55.0) / 110.0 * 4.0).astype(np.int32), 0, 3)
    b_bin = np.clip(((fg_labs[:, 2] + 55.0) / 110.0 * 4.0).astype(np.int32), 0, 3)
    h_idx = l_bin * 16 + a_bin * 4 + b_bin
    lab_hist = np.sqrt(np.bincount(h_idx, minlength=32).astype(np.float32))
    lhn = float(np.linalg.norm(lab_hist))
    if lhn > 1e-6:
        lab_hist /= lhn

    chroma = np.hypot(fg_labs[:, 1], fg_labs[:, 2])
    col_stats = np.array(
        [
            float(fg_labs[:, 0].mean() / 100.0),
            float(fg_labs[:, 1].mean() / 60.0),
            float(fg_labs[:, 2].mean() / 60.0),
            float(min(chroma.mean() / 55.0, 1.5)),
            float(min(np.percentile(chroma, 90) / 70.0, 1.5)),
            float(fg_labs[:, 0].std() / 40.0),
        ],
        dtype=np.float32,
    )

    # --- 2) 妆形与落位范围（20×20 脸部固定坐标系分布 + 12 维几何/浓淡范围统计） ---
    mk_map_20 = fg_prob.reshape(20, 4, 20, 4).mean(axis=(1, 3)).reshape(-1).astype(np.float32)
    mn = float(np.linalg.norm(mk_map_20))
    if mn > 1e-6:
        mk_map_20 /= mn

    ys, xs = np.where(active_mask)
    if ys.size > 0:
        y0, y1 = float(ys.min()) / 80.0, float(ys.max() + 1) / 80.0
        x0, x1 = float(xs.min()) / 80.0, float(xs.max() + 1) / 80.0
        cy_m = float(ys.mean()) / 80.0
        std_y = float(ys.std()) / 80.0
        std_x = float(xs.std()) / 80.0
    else:
        y0 = y1 = x0 = x1 = cy_m = std_y = std_x = 0.0

    cov_ratio = float(active_mask.mean())
    mean_de = float(min(roi_de[active_mask].mean() / 45.0, 2.0)) if active_mask.any() else 0.0
    peak_de = float(min(p96 / 60.0, 2.0))
    flip_p = fg_prob[:, ::-1]
    sym_lr = float(np.minimum(fg_prob, flip_p).sum() / max(float(np.maximum(fg_prob, flip_p).sum()), 1e-4))
    up_half = float(fg_prob[:40, :].sum() / max(float(fg_prob.sum()), 1e-4))

    mk_geo = np.array(
        [
            cov_ratio * 2.2,
            mean_de * 1.4,
            peak_de * 1.3,
            y0 * 1.2,
            y1 * 1.2,
            (y1 - y0) * 1.5,
            (x1 - x0) * 1.4,
            cy_m * 1.3,
            std_y * 1.3,
            std_x * 1.3,
            sym_lr * 1.0,
            up_half * 1.3,
        ],
        dtype=np.float32,
    )

    # --- 3) 浓淡与光影质感（着妆区 HOG + 水光/珠光高光/哑光雾面/深邃度统计） ---
    gray = (0.299 * face_rgb[:, :, 0] + 0.587 * face_rgb[:, :, 1] + 0.114 * face_rgb[:, :, 2]) / 255.0
    gx = np.zeros_like(gray)
    gy = np.zeros_like(gray)
    gx[:, 1:-1] = gray[:, 2:] - gray[:, :-2]
    gy[1:-1, :] = gray[2:, :] - gray[:-2, :]
    mag = np.hypot(gx, gy) * fg_prob
    ang = (np.arctan2(gy, gx) % math.pi) / math.pi * 8.0
    b0 = np.floor(ang).astype(np.int32) % 8
    b1 = (b0 + 1) % 8
    w1 = ang - np.floor(ang)
    w0 = 1.0 - w1
    mk_hog = np.zeros(128, dtype=np.float32)
    np.add.at(mk_hog, (_MK_CELL_4X4 * 8 + b0).ravel(), (mag * w0).ravel())
    np.add.at(mk_hog, (_MK_CELL_4X4 * 8 + b1).ravel(), (mag * w1).ravel())
    hn = float(np.linalg.norm(mk_hog))
    if hn > 1e-6:
        mk_hog /= hn

    fg_g = gray[active_mask]
    fg_mag = np.hypot(gx, gy)[active_mask]
    if fg_g.size > 0:
        spec_hi = float((fg_g > 0.84).mean())       # 水光/珠光高光点占比
        dark_lo = float((fg_g < 0.28).mean())       # 深邃烟熏/浓黑占比
        g_contrast = float(np.percentile(fg_g, 92) - np.percentile(fg_g, 8))
        edge_sharp = float(fg_mag.mean())           # 线条清晰度（根根分明睫毛/清晰唇线 vs 柔雾）
        edge_p90 = float(np.percentile(fg_mag, 90))
        l_mean = float(fg_g.mean())
    else:
        spec_hi = dark_lo = g_contrast = edge_sharp = edge_p90 = l_mean = 0.0

    mk_tex = np.array([spec_hi * 2.5, dark_lo * 2.0, g_contrast * 1.8, edge_sharp * 2.5, edge_p90 * 1.6, l_mean * 1.2], dtype=np.float32)

    return {
        "mk_dom_lab": dom_lab.astype(np.float16),
        "mk_dom_w": dom_w.astype(np.float16),
        "mk_lab_hist": lab_hist.astype(np.float16),
        "mk_col_stats": col_stats.astype(np.float16),
        "mk_map": mk_map_20.astype(np.float16),
        "mk_geo": mk_geo.astype(np.float16),
        "mk_hog": mk_hog.astype(np.float16),
        "mk_tex": mk_tex.astype(np.float16),
    }


def build_or_load_makeup_onbody_cache(
    cache_path: Path = MAKEUP_ONBODY_CACHE_PATH,
    details_dir: Path = IMAGES_MAKEUP_DETAILS_DIR,
    force_rebuild: bool = False,
) -> dict[str, Any]:
    """加载或构建全部 592 件妆容的上脸实妆特征缓存（构建约 3 秒，加载 <15ms）。"""
    empty_out = {
        "ids": np.array([], dtype="<U12"),
        "id_to_idx": {},
        "mk_dom_lab": np.zeros((0, 3, 3), dtype=np.float32),
        "mk_dom_w": np.zeros((0, 3), dtype=np.float32),
        "mk_lab_hist": np.zeros((0, 32), dtype=np.float32),
        "mk_col_stats": np.zeros((0, 6), dtype=np.float32),
        "mk_map": np.zeros((0, 400), dtype=np.float32),
        "mk_geo": np.zeros((0, 12), dtype=np.float32),
        "mk_hog": np.zeros((0, 128), dtype=np.float32),
        "mk_tex": np.zeros((0, 6), dtype=np.float32),
    }
    webp_files = sorted(details_dir.glob("*.webp")) if details_dir.exists() else []
    expected_count = len(list_image_stems("makeup_details")) if details_dir == IMAGES_MAKEUP_DETAILS_DIR else len(webp_files)

    if not force_rebuild and cache_path.exists():
        try:
            z = np.load(cache_path, allow_pickle=False)
            ver = int(z["version"]) if "version" in z.files else 0
            ids_arr = z["ids"]
            if ver == MAKEUP_ONBODY_CACHE_VERSION and (expected_count == 0 or abs(len(ids_arr) - expected_count) <= 20):
                return {
                    "ids": ids_arr,
                    "id_to_idx": {str(x): i for i, x in enumerate(ids_arr)},
                    "mk_dom_lab": z["mk_dom_lab"].astype(np.float32),
                    "mk_dom_w": z["mk_dom_w"].astype(np.float32),
                    "mk_lab_hist": z["mk_lab_hist"].astype(np.float32),
                    "mk_col_stats": z["mk_col_stats"].astype(np.float32),
                    "mk_map": z["mk_map"].astype(np.float32),
                    "mk_geo": z["mk_geo"].astype(np.float32),
                    "mk_hog": z["mk_hog"].astype(np.float32),
                    "mk_tex": z["mk_tex"].astype(np.float32),
                }
        except Exception:
            pass

    if expected_count == 0 or not MAKEUP_CATALOG_JSON.exists():
        return empty_out

    id_to_cat: dict[str, int] = {}
    try:
        for m in json.loads(MAKEUP_CATALOG_JSON.read_text(encoding="utf-8")):
            id_to_cat[str(m["id"])] = int(m.get("category_index", 0) or 0)
    except Exception:
        return empty_out

    by_cat: dict[int, list[Path]] = {}
    for p in webp_files:
        ci = id_to_cat.get(p.stem, 0)
        if ci > 0:
            by_cat.setdefault(ci, []).append(p)

    def _load_face(p: Path) -> tuple[str, np.ndarray | None]:
        try:
            with Image.open(p) as im:
                return p.stem, _crop_face_80(im)
        except Exception:
            return p.stem, None

    ids_list: list[str] = []
    buckets: dict[str, list[np.ndarray]] = {
        k: [] for k in ("mk_dom_lab", "mk_dom_w", "mk_lab_hist", "mk_col_stats", "mk_map", "mk_geo", "mk_hog", "mk_tex")
    }

    with ThreadPoolExecutor(max_workers=8) as pool:
        for ci, paths in by_cat.items():
            loaded: list[tuple[str, np.ndarray]] = []
            for mid, arr in pool.map(_load_face, paths):
                if arr is not None:
                    loaded.append((mid, arr))
            if len(loaded) < 2:
                continue
            stack_rgb = np.stack([x[1] for x in loaded], axis=0)
            med_rgb = np.median(stack_rgb, axis=0).astype(np.float32)
            med_lab = rgb_uint8_to_lab(med_rgb)

            # 自动学习该妆容部位的五官活性 ROI 掩码（例如唇妆自动聚焦嘴唇、美瞳自动聚焦双瞳）
            all_labs = rgb_uint8_to_lab(stack_rgb)
            all_de = fashion_delta_e(all_labs, med_lab[None, :, :, :])
            mean_de_map = np.mean(np.clip(all_de - 2.5, 0.0, 35.0), axis=0)
            roi_p98 = float(np.percentile(mean_de_map, 98))
            cat_roi = np.clip(mean_de_map / max(roi_p98, 1e-3), 0.0, 1.0).astype(np.float32)

            for mid, arr in loaded:
                feat = _extract_makeup_face_features(arr, med_lab, cat_roi)
                ids_list.append(mid)
                for k in buckets:
                    buckets[k].append(feat[k])

    if not ids_list:
        return empty_out

    ids_np = np.array(ids_list, dtype="<U12")
    packed = {k: np.stack(v, axis=0) for k, v in buckets.items()}

    try:
        cache_path.parent.mkdir(parents=True, exist_ok=True)
        np.savez_compressed(cache_path, version=np.int32(MAKEUP_ONBODY_CACHE_VERSION), ids=ids_np, **packed)
    except Exception:
        pass

    out = {"ids": ids_np, "id_to_idx": {str(x): i for i, x in enumerate(ids_np)}}
    for k, v in packed.items():
        out[k] = v.astype(np.float32)
    return out


class MakeupSubstituteRecommender:
    """
    专属妆容上脸平替推荐引擎（纯基于上脸实妆效果图）：
    从用户已拥有的同部位妆容中，按 妆色色系 / 妆形落位 / 浓淡光影质感 / 星级风格（弱参考）
    给出精准的 Top-K（默认 3，最高 7）上脸妆效平替。
    """

    def __init__(self, makeup_store: Any) -> None:
        self.makeup_store = makeup_store
        self._lock = threading.Lock()
        self._ready = False
        self._data: dict[str, Any] = {}
        self._geo_scale = np.ones(12, dtype=np.float32)
        self._tex_scale = np.ones(6, dtype=np.float32)

    def warm_up(self) -> None:
        self._ensure_ready()

    def invalidate_cache(self) -> None:
        with self._lock:
            self._ready = False

    def _ensure_ready(self) -> None:
        self.makeup_store.reload()
        with self._lock:
            if not self._ready:
                self._data = build_or_load_makeup_onbody_cache()
                if self._data["mk_geo"].shape[0] > 5:
                    gs = self._data["mk_geo"].std(axis=0)
                    self._geo_scale = np.where(gs > 1e-4, gs, 1.0).astype(np.float32)
                    ts = self._data["mk_tex"].std(axis=0)
                    self._tex_scale = np.where(ts > 1e-4, ts, 1.0).astype(np.float32)
                self._ready = True

    def _get_feat(self, mid: str) -> dict[str, np.ndarray] | None:
        idx = self._data.get("id_to_idx", {}).get(mid)
        if idx is None:
            return None
        return {
            "dom_lab": self._data["mk_dom_lab"][idx],
            "dom_w": self._data["mk_dom_w"][idx],
            "lab_hist": self._data["mk_lab_hist"][idx],
            "col_stats": self._data["mk_col_stats"][idx],
            "map": self._data["mk_map"][idx],
            "geo": self._data["mk_geo"][idx],
            "hog": self._data["mk_hog"][idx],
            "tex": self._data["mk_tex"][idx],
        }

    def _color_sim(self, f1: dict[str, np.ndarray], f2: dict[str, np.ndarray]) -> float:
        c1, w1 = f1["dom_lab"], f1["dom_w"]
        c2, w2 = f2["dom_lab"], f2["dom_w"]
        de_mat = fashion_delta_e(c1[:, None, :], c2[None, :, :])
        sim_mat = delta_e_to_sim(de_mat, scale=18.0)  # 妆容对色相偏移更敏感
        cov12 = float(np.sum(w1 * np.max(sim_mat, axis=1)))
        cov21 = float(np.sum(w2 * np.max(sim_mat, axis=0)))
        s_ch = 0.55 * cov12 + 0.45 * cov21
        s_hist = float(np.clip(np.dot(f1["lab_hist"], f2["lab_hist"]), 0.0, 1.0))
        s_stat = float(math.exp(-1.8 * float(np.mean(np.abs(f1["col_stats"] - f2["col_stats"])))))
        return float(np.clip(0.54 * s_ch + 0.26 * s_hist + 0.20 * s_stat, 0.0, 1.0))

    def _shape_sim(self, f1: dict[str, np.ndarray], f2: dict[str, np.ndarray]) -> float:
        s_map = float(np.clip(np.dot(f1["map"], f2["map"]), 0.0, 1.0))
        diff = (f1["geo"] - f2["geo"]) / self._geo_scale
        s_geo = float(math.exp(-0.52 * float(np.mean(diff * diff))))
        return float(np.clip(0.58 * s_map + 0.42 * s_geo, 0.0, 1.0))

    def _texture_sim(self, f1: dict[str, np.ndarray], f2: dict[str, np.ndarray]) -> float:
        s_hog = float(np.clip(np.dot(f1["hog"], f2["hog"]), 0.0, 1.0))
        diff = (f1["tex"] - f2["tex"]) / self._tex_scale
        s_tex = float(math.exp(-0.55 * float(np.mean(diff * diff))))
        return float(np.clip(0.54 * s_hog + 0.46 * s_tex, 0.0, 1.0))

    def recommend(
        self,
        target_item: dict[str, Any],
        top_k: int = 3,
        weights: dict[str, Any] | None = None,
        item_lang: str | None = None,
        ui_lang: str | None = None,
        custom_names: dict[str, dict[str, str]] | None = None,
    ) -> dict[str, Any]:
        self._ensure_ready()
        eff_ui = normalize_lang_code(ui_lang, get_active_ui_lang()) if ui_lang else get_active_ui_lang()
        eff_item = normalize_lang_code(item_lang, eff_ui) if item_lang else eff_ui
        loc = get_item_locale_manager()
        top_k = max(1, min(7, int(3 if top_k is None else top_k)))

        target_id = str(target_item.get("id_str") or target_item.get("id") or "")
        target_full = self.makeup_store.all_by_id.get(target_id)
        if not target_full:
            return {"ok": False, "error": t_ui("rec.mk_not_in_catalog", lang=eff_ui), "items": []}

        cat_idx = int(target_full.get("category_index", 0) or 0)
        cat_name = str(target_full.get("category_name") or target_item.get("category_short") or "妆容")
        cat_disp = loc.category_name(f"妆容/{cat_name}", eff_ui)
        target_style = str(target_full.get("style_zh") or "")
        target_rarity = _rarity_num(target_full.get("rarity"))
        target_feat = self._get_feat(target_id)
        if target_feat is None:
            return {"ok": False, "error": t_ui("rec.mk_no_feature", lang=eff_ui), "items": []}

        # 权重：支持玩家自定义 4 因子；默认按 5 个妆容部位自适应微调
        use_custom = False
        if isinstance(weights, dict):
            u_c = max(0.0, min(100.0, float(weights["color"] if weights.get("color") is not None else DEFAULT_MAKEUP_WEIGHTS["color"])))
            u_s = max(0.0, min(100.0, float(weights["shape"] if weights.get("shape") is not None else DEFAULT_MAKEUP_WEIGHTS["shape"])))
            u_t = max(0.0, min(100.0, float(weights["texture"] if weights.get("texture") is not None else DEFAULT_MAKEUP_WEIGHTS["texture"])))
            u_m = max(0.0, min(100.0, float(weights["meta"] if weights.get("meta") is not None else DEFAULT_MAKEUP_WEIGHTS["meta"])))
            u_sum = u_c + u_s + u_t + u_m
            if u_sum > 1e-6:
                is_def = (
                    int(round(u_c)) == DEFAULT_MAKEUP_WEIGHTS["color"]
                    and int(round(u_s)) == DEFAULT_MAKEUP_WEIGHTS["shape"]
                    and int(round(u_t)) == DEFAULT_MAKEUP_WEIGHTS["texture"]
                    and int(round(u_m)) == DEFAULT_MAKEUP_WEIGHTS["meta"]
                )
                if not is_def:
                    use_custom = True
                    w_c, w_s, w_t, w_m = u_c / u_sum, u_s / u_sum, u_t / u_sum, u_m / u_sum

        if not use_custom:
            w_c, w_s, w_t, w_m = MAKEUP_CAT_WEIGHTS.get(cat_idx, (0.46, 0.28, 0.20, 0.06))

        scored: list[dict[str, Any]] = []
        total_candidates = 0

        for cand_id in self.makeup_store.my_by_id:
            if cand_id == target_id:
                continue
            cfull = self.makeup_store.all_by_id.get(cand_id)
            if not cfull or int(cfull.get("category_index", 0) or 0) != cat_idx:
                continue
            total_candidates += 1
            cfeat = self._get_feat(cand_id)
            if cfeat is None:
                continue

            s_color = self._color_sim(target_feat, cfeat)
            s_shape = self._shape_sim(target_feat, cfeat)
            s_tex = self._texture_sim(target_feat, cfeat)

            c_rarity = _rarity_num(cfull.get("rarity"))
            r_diff = abs(target_rarity - c_rarity)
            s_rar = 1.0 if r_diff == 0 else (0.75 if r_diff == 1 else 0.45)
            c_style = str(cfull.get("style_zh") or "")
            s_sty = 1.0 if (target_style and c_style == target_style) else 0.25
            s_meta = 0.55 * s_rar + 0.45 * s_sty

            raw_total = w_c * s_color + w_s * s_shape + w_t * s_tex + w_m * s_meta
            scored.append(
                {
                    "cand_id": cand_id,
                    "cfull": cfull,
                    "cfeat": cfeat,
                    "raw_total": raw_total,
                    "s_color": s_color,
                    "s_shape": s_shape,
                    "s_tex": s_tex,
                    "s_meta": s_meta,
                }
            )

        if not scored:
            t_set_id = str(target_full.get("set_id") or "")
            t_suit = loc.suit_name(t_set_id, eff_item, str(target_full.get("set_name") or "")) if t_set_id else str(target_full.get("set_name") or "")
            return {
                "ok": True,
                "is_makeup": True,
                "target": {
                    "id_str": target_id,
                    "base_id": target_id,
                    "is_makeup": True,
                    "name": _loc_makeup_name(target_id, str(target_full.get("name") or target_id), eff_item, custom_names),
                    "category_name": f"妆容/{cat_name}",
                    "category_label": cat_disp,
                    "rarity_str": loc.rarity_label(target_full.get("rarity"), eff_ui) if target_full.get("rarity") else "",
                    "style_zh": target_style,
                    "suit_name": t_suit,
                    "match_status": "red",
                    "match_label": t_ui("common.unowned", lang=eff_ui),
                    "thumb_url": f"/images/makeups/{target_id}.webp",
                    "onbody_url": f"/images/makeup_details/{target_id}.webp",
                },
                "items": [],
                "total_candidates": 0,
                "top_k": top_k,
                "message": t_ui("rec.mk_empty_same_cat", lang=eff_ui, cat=cat_disp),
            }

        scored.sort(key=lambda x: -x["raw_total"])
        picked = scored[:top_k]

        results: list[dict[str, Any]] = []
        for rank_i, e in enumerate(picked, start=1):
            cid = e["cand_id"]
            cfull = e["cfull"]
            # 妆容在统一脸部底图下原始分整体偏高，线性拉伸 [0.40..0.98] -> [42%..97%] 以便直观分辨梯度
            match_pct = int(round(np.clip(42.0 + (e["raw_total"] - 0.40) * 94.0, 35.0, 97.0)))

            reasons: list[str] = []
            if e["s_color"] >= 0.76:
                reasons.append(ui_text("上脸妆色高度相近", "上臉妝色高度相近", "Very close makeup shade", "メイクの色味が非常に近い"))
            elif e["s_color"] >= 0.62:
                reasons.append(ui_text("妆色色系接近", "妝色色系接近", "Similar shade family", "色系が近い"))
            if e["s_shape"] >= 0.74:
                reasons.append(ui_text("妆形与落位贴合", "妝形與落位貼合", "Close shape & placement", "形と配置が近い"))
            elif e["s_shape"] >= 0.60:
                reasons.append(ui_text("落位范围接近", "落位範圍接近", "Similar placement area", "配置範囲が近い"))
            if e["s_tex"] >= 0.68:
                reasons.append(ui_text("浓淡与光影质感相近", "濃淡與光影質感相近", "Similar intensity & finish", "濃淡・質感が近い"))

            thumb_url = f"/images/makeups/{cid}.webp" if has_image("makeups", f"{cid}.webp") else ""
            c_set_id = str(cfull.get("set_id") or "")
            c_suit = loc.suit_name(c_set_id, eff_item, str(cfull.get("set_name") or "")) if c_set_id else str(cfull.get("set_name") or "")
            c_loc_name = _loc_makeup_name(cid, str(cfull.get("name") or cid), eff_item, custom_names)
            results.append(
                {
                    "rank": rank_i,
                    "id_str": cid,
                    "base_id": cid,
                    "is_makeup": True,
                    "name": c_loc_name,
                    "base_name": c_loc_name,
                    "variant_type": "base",
                    "variant_label": t_ui("variant.owned", lang=eff_ui),
                    "variant_stamp": "",
                    "category_name": f"妆容/{cat_name}",
                    "category_label": cat_disp,
                    "rarity_str": loc.rarity_label(cfull.get("rarity"), eff_ui) if cfull.get("rarity") else "",
                    "style_zh": str(cfull.get("style_zh") or ""),
                    "tags_zh": [],
                    "suit_name": c_suit,
                    "thumb_url": thumb_url,
                    "onbody_url": f"/images/makeup_details/{cid}.webp",
                    "match_pct": match_pct,
                    "dye_advice_text": "",
                    "reasons": reasons[:3],
                    "scores": {
                        "color": int(round(e["s_color"] * 100)),
                        "shape": int(round(e["s_shape"] * 100)),
                        "texture": int(round(e["s_tex"] * 100)),
                    },
                }
            )

        t_set_id = str(target_full.get("set_id") or "")
        t_suit = loc.suit_name(t_set_id, eff_item, str(target_full.get("set_name") or "")) if t_set_id else str(target_full.get("set_name") or "")
        return {
            "ok": True,
            "is_makeup": True,
            "target": {
                "id_str": target_id,
                "base_id": target_id,
                "is_makeup": True,
                "name": _loc_makeup_name(target_id, str(target_full.get("name") or target_id), eff_item, custom_names),
                "category_name": f"妆容/{cat_name}",
                "category_label": cat_disp,
                "rarity_str": loc.rarity_label(target_full.get("rarity"), eff_ui) if target_full.get("rarity") else "",
                "style_zh": target_style,
                "suit_name": t_suit,
                "match_status": "red",
                "match_label": t_ui("common.unowned", lang=eff_ui),
                "thumb_url": f"/images/makeups/{target_id}.webp",
                "onbody_url": f"/images/makeup_details/{target_id}.webp",
            },
            "self_dye_hint": "",
            "items": results,
            "total_candidates": total_candidates,
            "top_k": top_k,
        }
