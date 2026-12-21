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
from .i18n import get_active_ui_lang, get_item_locale_manager, ui_text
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

DUAL_FACTOR_DEFAULT_BLEND: tuple[float, float, float] = (0.75, 0.15, 0.10)  # (old, attr, sem)
DUAL_FACTOR_POOL_SIZE = 80
_SEM_CAL_FALLBACK: tuple[float, float] = (0.55, 0.12)
_ATTR_CAL_FALLBACK: tuple[float, float] = (0.0, 0.15)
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


class _DualFactorCache:
    """
    外层双因子预计算缓存（DINOv2 气质向量 + SigLIP 零样本属性表）。
    懒加载：仅在首次 recommend() 时读取；缺失、损坏或版本不匹配时静默降级为纯旧算法。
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
        cal_table: dict[str, tuple[float, float, float, float]],
        weight_attr: float,
        weight_sem: float,
    ) -> None:
        self.blend_old = float(blend_old)
        self._sem_icon = sem_icon
        self._sem_icon_gray = sem_icon_gray
        self._sem_icon_idx = sem_icon_idx
        self._sem_detail = sem_detail
        self._sem_detail_idx = sem_detail_idx
        self._attr_norm = attr_norm
        self._cal_table = cal_table
        self.outer_factors: tuple[OuterFactor, ...] = (
            OuterFactor(name="attr", weight=float(weight_attr), score_fn=self.score_attr),
            OuterFactor(name="sem", weight=float(weight_sem), score_fn=self.score_sem),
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
                    or (local_ver == "3.0.3" and cache_ver == "3.0.2")
                )
                if not ver_ok:
                    return None

                if "blend" in z.files:
                    b_arr = np.asarray(z["blend"], dtype=np.float32).reshape(-1)
                    if b_arr.size >= 3:
                        blend_old, w_attr, w_sem = float(b_arr[0]), float(b_arr[1]), float(b_arr[2])
                    else:
                        blend_old, w_attr, w_sem = DUAL_FACTOR_DEFAULT_BLEND
                else:
                    blend_old, w_attr, w_sem = DUAL_FACTOR_DEFAULT_BLEND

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

                gu = item.get("glow_up")
                if isinstance(gu, dict) and gu.get("id"):
                    gid = str(gu["id"])
                    grow = _fuse_attr_row(gid, base_id)
                    if grow is not None:
                        all_vids_by_cat.setdefault(cat_id, []).append((gid, grow))

                for ev in item.get("evolutions") or []:
                    if isinstance(ev, dict) and ev.get("id"):
                        eid = str(ev["id"])
                        erow = _fuse_attr_row(eid, base_id)
                        if erow is not None:
                            all_vids_by_cat.setdefault(cat_id, []).append((eid, erow))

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

            return cls(
                blend_old=blend_old,
                sem_icon=sem_icon,
                sem_icon_gray=sem_icon_gray,
                sem_icon_idx=sem_icon_idx,
                sem_detail=sem_detail,
                sem_detail_idx=sem_detail_idx,
                attr_norm=attr_norm,
                cal_table=cal_table,
                weight_attr=w_attr,
                weight_sem=w_sem,
            )
        except Exception:
            return None

    def score_sem(
        self,
        target_vid: str,
        target_base_id: str,
        cand_vid: str,
        cand_base_id: str,
        cat_id: str,
    ) -> float:
        score_sum = 0.0
        w_sum = 0.0
        ti = self._sem_icon_idx.get(target_vid)
        ci = self._sem_icon_idx.get(cand_vid)
        if ti is not None and ci is not None:
            score_sum += 0.5 * float(np.dot(self._sem_icon[ti], self._sem_icon[ci]))
            score_sum += 0.3 * float(np.dot(self._sem_icon_gray[ti], self._sem_icon_gray[ci]))
            w_sum += 0.8
        td = self._sem_detail_idx.get(target_base_id)
        cd = self._sem_detail_idx.get(cand_base_id)
        if td is not None and cd is not None:
            score_sum += 0.2 * float(np.dot(self._sem_detail[td], self._sem_detail[cd]))
            w_sum += 0.2
        if w_sum <= 0.0:
            return 0.5
        raw_sem = score_sum / w_sum
        cal = self._cal_table.get(cat_id)
        mu, sd = (cal[0], cal[1]) if cal is not None else _SEM_CAL_FALLBACK
        return _calibrate_score(raw_sem, mu, sd)

    def score_attr(
        self,
        target_vid: str,
        target_base_id: str,
        cand_vid: str,
        cand_base_id: str,
        cat_id: str,
    ) -> float:
        t_vec = self._attr_norm.get((cat_id, target_vid))
        if t_vec is None:
            t_vec = self._attr_norm.get((cat_id, target_base_id))
        c_vec = self._attr_norm.get((cat_id, cand_vid))
        if c_vec is None:
            c_vec = self._attr_norm.get((cat_id, cand_base_id))
        if t_vec is None or c_vec is None:
            return 0.5
        raw_attr = float(np.dot(t_vec, c_vec))
        cal = self._cal_table.get(cat_id)
        mu, sd = (cal[2], cal[3]) if cal is not None else _ATTR_CAL_FALLBACK
        return _calibrate_score(raw_attr, mu, sd)

    def rerank_score(
        self,
        raw_total: float,
        target_vid: str,
        target_base_id: str,
        cand_vid: str,
        cand_base_id: str,
        cat_id: str,
    ) -> float:
        total = self.blend_old * float(raw_total)
        for factor in self.outer_factors:
            total += factor.weight * factor.score_fn(
                target_vid, target_base_id, cand_vid, cand_base_id, cat_id
            )
        return total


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

    def _shape_similarity(self, v1: dict[str, np.ndarray], v2: dict[str, np.ndarray]) -> float:
        """版型轮廓核心匹配：融合 62 维多向几何剖面 + 20×20 实心剪影与外轮廓边界 + 长宽比/尺幅硬约束。"""
        diff = (v1["geo"] - v2["geo"]) / self._geo_scale
        geo_dist = float(np.sqrt(np.mean(diff * diff)))
        s_geo = math.exp(-0.56 * geo_dist * geo_dist)

        s_sil = float(np.clip(np.dot(v1["sil"], v2["sil"]), 0.0, 1.0))

        # 长宽比 & 占空尺幅双重软门控（严防长短/大小悬殊的误推）
        ar_diff = abs(float(v1["geo"][0] - v2["geo"][0])) / 1.55
        sc_diff = abs(float(v1["geo"][2] - v2["geo"][2])) / 1.40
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

    def recommend(
        self,
        target_item: dict[str, Any],
        top_k: int = 10,
        weights: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        """为红框/黄框服装部件从个人衣柜推荐 Top-K 双视角平替（支持玩家自定义各因子权重）。"""
        self._ensure_ready()
        top_k = max(1, min(36, int(10 if top_k is None else top_k)))

        if target_item.get("is_makeup"):
            return {"ok": False, "items": []}

        target_vid = str(target_item.get("id_str") or target_item.get("id") or "")
        target_base_id = str(target_item.get("base_id") or target_vid)
        target_full = self.wardrobe_store.all_by_id.get(target_base_id) or self.wardrobe_store.all_by_id.get(target_vid)
        if not target_full:
            return {
                "ok": False,
                "error": "总图鉴库中未收录该部件，暂无法计算平替。",
                "items": [],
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

        # 权重分配：支持玩家在「设置」中自由调节，默认保持视觉观感主导（版型 > 色盘 > 星级，属性标签=0）
        use_custom_w = False
        if isinstance(weights, dict):
            u_shape = max(0.0, min(100.0, float(weights.get("shape", DEFAULT_MATCH_WEIGHTS["shape"]))))
            u_struct = max(0.0, min(100.0, float(weights.get("struct", DEFAULT_MATCH_WEIGHTS["struct"]))))
            u_color = max(0.0, min(100.0, float(weights.get("color", DEFAULT_MATCH_WEIGHTS["color"]))))
            u_rarity = max(0.0, min(100.0, float(weights.get("rarity", DEFAULT_MATCH_WEIGHTS["rarity"]))))
            u_st = max(0.0, min(100.0, float(weights.get("style_tag", DEFAULT_MATCH_WEIGHTS["style_tag"]))))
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

            # 形制互斥保护（仅防裙/裤、伞/玩偶、眼镜/面具等明显形制冲突）
            cand_gset = self._guard_sets.get(cand_base_id, set())
            subtype_gate = 1.0
            for a_sub, b_sub in excl_pairs:
                if (a_sub in target_gset and b_sub in cand_gset and b_sub not in target_gset) or (
                    b_sub in target_gset and a_sub in cand_gset and a_sub not in target_gset
                ):
                    subtype_gate = 0.66
                    break

            # 弱属性：星级精细度参考
            cand_rarity = _rarity_num(cand_full.get("version") or cand_full.get("rarity"))
            r_diff = abs(target_rarity - cand_rarity)
            s_rarity = 1.0 if r_diff == 0 else (0.78 if r_diff == 1 else (0.48 if r_diff == 2 else 0.25))

            # 可选属性/标签相似度（默认权重为 0，仅在玩家主动调高时参与排序）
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

            # 已解锁色盘可达性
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
                # 按可染区数量轻微加权，优先推荐大面积可染部件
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

            # 上身实拍双视角版型与剪裁结构相似度（同基础件全形态共享同一 3D 上身版型）
            cand_ob = self._get_onbody(cand_base_id)
            has_ob_pair = target_ob is not None and cand_ob is not None
            s_ob_shape = self._onbody_shape_similarity(target_ob, cand_ob) if has_ob_pair else 0.0
            s_ob_struct = self._onbody_structure_similarity(target_ob, cand_ob) if has_ob_pair else 0.0

            # 在该部件所有已拥有形态中择优
            best_v_entry: dict[str, Any] | None = None
            best_v_score = -1.0

            for vinfo in owned_variants:
                cvis = self._get_vis(vinfo["vid"], is_hair=is_hair) or self._get_vis(cand_base_id, is_hair=is_hair)
                if target_vis is not None and cvis is not None:
                    s_ic_shape = self._shape_similarity(target_vis, cvis)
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

                # 版型-色彩协同门控：防止版型差距大但恰好解锁了同一个常见色盘的部件强行冲到前排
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
                        "vinfo": vinfo,
                        "cvis": cvis,
                        "raw_total": raw_total,
                        "s_shape": s_shape,
                        "s_struct": s_struct,
                        "s_color": s_color,
                        "s_color_nat": s_color_nat,
                        "s_rarity": s_rarity,
                        "s_style_tag": s_style_tag,
                        "use_dye_advice": use_dye_advice,
                        "dye_advice_text": dye_hint_text if use_dye_advice else "",
                        "dye_pal_names": dye_pal_names if use_dye_advice else [],
                    }

            if best_v_entry is None:
                continue

            best_v_entry["cand_base_id"] = cand_base_id
            best_v_entry["cand_full"] = cand_full
            best_v_entry["cand_style"] = cand_style
            best_v_entry["cand_tags"] = cand_tags
            best_v_entry["cand_suit_id"] = str(cand_suit_obj.get("id", "")) if isinstance(cand_suit_obj, dict) else ""
            best_v_entry["cand_suit_name"] = str(cand_suit_obj.get("name", "")) if isinstance(cand_suit_obj, dict) else ""
            scored.append(best_v_entry)

        if not scored:
            return {
                "ok": True,
                "target": {
                    "id_str": target_vid,
                    "base_id": target_base_id,
                    "name": target_item.get("name") or target_full.get("name") or "",
                    "category_name": target_cat_name,
                    "style_zh": target_style,
                    "tags_zh": target_tags,
                    "match_status": match_status,
                    "is_dyed": is_dyed,
                    "thumb_url": target_item.get("thumb_url") or "",
                },
                "self_dye_hint": self_dye_hint,
                "items": [],
                "total_candidates": 0,
                "message": f"衣柜中暂无其他「{target_cat_name}」部件可作平替。",
            }

        # 懒加载外层双因子缓存（缺失/损坏/版本不符时静默返回 None，退回纯旧算法）
        dual_cache = self._ensure_dual_factors()
        mmr_k = max(DUAL_FACTOR_POOL_SIZE, top_k) if dual_cache is not None else top_k

        # 软 MMR 去重（前 10 名兼顾视觉多样，第 11 名起紧贴真实相似度排序）
        scored.sort(key=lambda x: -x["raw_total"])
        pool = scored[: max(mmr_k * 3, 60)]
        selected: list[dict[str, Any]] = []
        used_idx: set[int] = set()

        for rank_i in range(min(mmr_k, len(pool))):
            if rank_i == 0:
                selected.append(pool[0])
                used_idx.add(0)
                continue
            best_j = -1
            best_mmr = -1e9
            alpha = 0.94 if rank_i < 10 else 0.98
            beta = 1.0 - alpha
            for j, cand in enumerate(pool):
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
                selected.append(pool[best_j])
                used_idx.add(best_j)

        if dual_cache is not None:
            for entry in selected:
                entry["final_score"] = dual_cache.rerank_score(
                    entry["raw_total"],
                    target_vid,
                    target_base_id,
                    entry["vinfo"]["vid"],
                    entry["cand_base_id"],
                    target_cat_id,
                )
            selected.sort(key=lambda x: -x["final_score"])
            selected = selected[:top_k]
        else:
            for entry in selected:
                entry["final_score"] = entry["raw_total"]
            selected.sort(key=lambda x: -x["final_score"])

        results: list[dict[str, Any]] = []
        for idx_rank, entry in enumerate(selected, start=1):
            vinfo = entry["vinfo"]
            cfull = entry["cand_full"]
            vid = vinfo["vid"]
            cid = entry["cand_base_id"]

            if has_image("clothes", f"{vid}.webp"):
                thumb_url = f"/images/clothes/{vid}.webp"
            elif has_image("clothes", f"{cid}.webp"):
                thumb_url = f"/images/clothes/{cid}.webp"
            else:
                thumb_url = ""

            raw_s = entry["final_score"]
            match_pct = int(round(np.clip(18.0 + raw_s * 94.0, 32.0, 98.0)))

            # 纯观感与色盘推荐理由（不出现游戏属性/标签废话）
            reasons: list[str] = []
            if entry["s_shape"] >= 0.78:
                reasons.append(ui_text("版型轮廓高度相似", "版型輪廓高度相似", "Very similar silhouette", "シルエットが非常に近い"))
            elif entry["s_shape"] >= 0.64:
                reasons.append(ui_text("版型轮廓接近", "版型輪廓接近", "Similar silhouette", "シルエットが近い"))

            if entry["s_struct"] >= 0.66:
                reasons.append(ui_text("剪裁与光影层次相近", "剪裁與光影層次相近", "Similar cut & shading", "カッティング・質感が近い"))
            elif entry["s_struct"] >= 0.54 and len(reasons) < 2:
                reasons.append(ui_text("结构细节接近", "結構細節接近", "Similar details", "ディテールが近い"))

            if entry["use_dye_advice"] and entry["dye_pal_names"]:
                p0 = entry["dye_pal_names"][0]
                if p0 in ("自由调色盘", "自由調色盤", "Free Palette", "自由パレット"):
                    reasons.append(ui_text("满进可自由调色", "滿進可自由調色", "Free dye available", "完凸・自由調色可"))
                else:
                    reasons.append(ui_text(f"可染「{p0}」", f"可染「{p0}」", f"Dyeable: {p0}", f"染色可「{p0}」"))
            elif entry["s_color_nat"] >= 0.72:
                vl = vinfo["variant_label"]
                reasons.append(ui_text(f"{vl}配色相近", f"{vl}配色相近", "Close natural color", "元の色味が近い"))

            if len(reasons) < 2 and entry["s_rarity"] >= 0.99:
                r_str = get_item_locale_manager().rarity_label(cfull.get("version") or cfull.get("rarity"), get_active_ui_lang()) if (cfull.get("version") or cfull.get("rarity")) else ""
                if r_str:
                    reasons.append(ui_text(f"同{r_str}精细度", f"同{r_str}精細度", "Same rarity tier", "同レアリティ帯"))

            results.append(
                {
                    "rank": idx_rank,
                    "id_str": vid,
                    "base_id": cid,
                    "name": vinfo["name"],
                    "base_name": str(cfull.get("name") or ""),
                    "variant_type": vinfo["variant_type"],
                    "variant_label": vinfo["variant_label"],
                    "variant_stamp": vinfo["variant_stamp"],
                    "category_name": str(cfull.get("category_name") or target_cat_name),
                    "rarity_str": get_item_locale_manager().rarity_label(cfull.get("version") or cfull.get("rarity"), get_active_ui_lang()) if (cfull.get("version") or cfull.get("rarity")) else "",
                    "style_zh": entry["cand_style"],
                    "tags_zh": entry["cand_tags"],
                    "suit_name": entry["cand_suit_name"],
                    "thumb_url": thumb_url,
                    "onbody_url": f"/images/details/{cid}.webp",
                    "match_pct": match_pct,
                    "dye_advice_text": entry["dye_advice_text"],
                    "reasons": reasons[:3],
                    "scores": {
                        "shape": int(round(entry["s_shape"] * 100)),
                        "struct": int(round(entry["s_struct"] * 100)),
                        "color": int(round(entry["s_color"] * 100)),
                    },
                }
            )

        return {
            "ok": True,
            "target": {
                "id_str": target_vid,
                "base_id": target_base_id,
                "name": target_item.get("name") or target_full.get("name") or "",
                "base_name": target_item.get("base_name") or target_full.get("name") or "",
                "variant_label": target_item.get("variant_label") or "原色",
                "category_name": target_cat_name,
                "rarity_str": get_item_locale_manager().rarity_label(target_full.get("version") or target_full.get("rarity"), get_active_ui_lang()) if (target_full.get("version") or target_full.get("rarity")) else "",
                "style_zh": target_style,
                "tags_zh": target_tags,
                "suit_name": target_item.get("suit_name") or "",
                "match_status": match_status,
                "match_label": target_item.get("match_label") or "",
                "is_dyed": is_dyed,
                "thumb_url": target_item.get("thumb_url") or "",
                "onbody_url": f"/images/details/{target_base_id}.webp",
            },
            "self_dye_hint": self_dye_hint,
            "items": results,
            "total_candidates": total_candidates,
            "top_k": top_k,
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
    ) -> dict[str, Any]:
        self._ensure_ready()
        top_k = max(1, min(7, int(3 if top_k is None else top_k)))

        target_id = str(target_item.get("id_str") or target_item.get("id") or "")
        target_full = self.makeup_store.all_by_id.get(target_id)
        if not target_full:
            return {"ok": False, "error": "妆容图鉴库中未收录该妆容，暂无法计算平替。", "items": []}

        cat_idx = int(target_full.get("category_index", 0) or 0)
        cat_name = str(target_full.get("category_name") or target_item.get("category_short") or "妆容")
        target_style = str(target_full.get("style_zh") or "")
        target_rarity = _rarity_num(target_full.get("rarity"))
        target_feat = self._get_feat(target_id)
        if target_feat is None:
            return {"ok": False, "error": "该妆容暂无上脸效果图特征，暂无法计算平替。", "items": []}

        # 权重：支持玩家自定义 4 因子；默认按 5 个妆容部位自适应微调
        use_custom = False
        if isinstance(weights, dict):
            u_c = max(0.0, min(100.0, float(weights.get("color", DEFAULT_MAKEUP_WEIGHTS["color"]))))
            u_s = max(0.0, min(100.0, float(weights.get("shape", DEFAULT_MAKEUP_WEIGHTS["shape"]))))
            u_t = max(0.0, min(100.0, float(weights.get("texture", DEFAULT_MAKEUP_WEIGHTS["texture"]))))
            u_m = max(0.0, min(100.0, float(weights.get("meta", DEFAULT_MAKEUP_WEIGHTS["meta"]))))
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
            return {
                "ok": True,
                "is_makeup": True,
                "target": {
                    "id_str": target_id,
                    "base_id": target_id,
                    "is_makeup": True,
                    "name": str(target_full.get("name") or target_id),
                    "category_name": f"妆容/{cat_name}",
                    "rarity_str": get_item_locale_manager().rarity_label(target_full.get("rarity"), get_active_ui_lang()) if target_full.get("rarity") else "",
                    "style_zh": target_style,
                    "suit_name": str(target_full.get("set_name") or ""),
                    "match_status": "red",
                    "match_label": "未拥有",
                    "thumb_url": f"/images/makeups/{target_id}.webp",
                    "onbody_url": f"/images/makeup_details/{target_id}.webp",
                },
                "items": [],
                "total_candidates": 0,
                "top_k": top_k,
                "message": f"妆容室中暂无已拥有的「{cat_name}」可作平替。",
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
            results.append(
                {
                    "rank": rank_i,
                    "id_str": cid,
                    "base_id": cid,
                    "is_makeup": True,
                    "name": str(cfull.get("name") or cid),
                    "base_name": str(cfull.get("name") or cid),
                    "variant_type": "base",
                    "variant_label": "已拥有",
                    "variant_stamp": "",
                    "category_name": f"妆容/{cat_name}",
                    "rarity_str": get_item_locale_manager().rarity_label(cfull.get("rarity"), get_active_ui_lang()) if cfull.get("rarity") else "",
                    "style_zh": str(cfull.get("style_zh") or ""),
                    "tags_zh": [],
                    "suit_name": str(cfull.get("set_name") or ""),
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

        return {
            "ok": True,
            "is_makeup": True,
            "target": {
                "id_str": target_id,
                "base_id": target_id,
                "is_makeup": True,
                "name": str(target_full.get("name") or target_id),
                "category_name": f"妆容/{cat_name}",
                "rarity_str": get_item_locale_manager().rarity_label(target_full.get("rarity"), get_active_ui_lang()) if target_full.get("rarity") else "",
                "style_zh": target_style,
                "suit_name": str(target_full.get("set_name") or ""),
                "match_status": "red",
                "match_label": "未拥有",
                "thumb_url": f"/images/makeups/{target_id}.webp",
                "onbody_url": f"/images/makeup_details/{target_id}.webp",
            },
            "self_dye_hint": "",
            "items": results,
            "total_candidates": total_candidates,
            "top_k": top_k,
        }
