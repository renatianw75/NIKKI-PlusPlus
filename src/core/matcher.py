from __future__ import annotations

import concurrent.futures
import csv
import json
import logging
import os
import shutil
import threading
import time
from collections import Counter, OrderedDict
from pathlib import Path
from typing import Any, Callable

import numpy as np
from PIL import Image

from .accounts import get_account_paths
from .i18n import t_ui
from .image_pack import list_image_stems, open_pil_image
from .overrides import (
    load_manual_overrides,
    match_override_entry,
    release_override_on_accept,
)

logger = logging.getLogger(__name__)
from .paths import (
    CACHE_PATH,
    CAPTURES_DIR,
    CLOTHES_JSON,
    ICON_INDEX_JSON,
    IMAGES_CLOTHES_DIR,
    MY_WARDROBE_CSV,
    MY_WARDROBE_JSON,
    SUITS_JSON,
    UNMATCHED_DIR,
    UNMATCHED_JSON,
)

# 无限暖暖衣柜卡片的典型底色（深紫底、选中高亮金底）
BG_DARK_RGB = np.array([72.0, 74.0, 102.0], dtype=np.float32)
BG_GOLD_RGB = np.array([210.0, 184.0, 158.0], dtype=np.float32)

SZ = 32

# 初筛掩码（兼容缓存 v5，无需强制重建总库缓存）
_MASK = np.ones((SZ, SZ), dtype=bool)
_MASK[:5, :] = False
_MASK[-2:, :] = False
_MASK[:, :1] = False
_MASK[:, -1:] = False
_MASK[20:, 21:] = False
_MASK[22:, :8] = False
_MASK_3 = np.repeat(_MASK[:, :, None], 3, axis=2)

# V7 精排掩码：完整屏蔽顶部 5星/皇冠、右侧三联角标（星闪+套装包笔+调色盘）、左下奇迹/能力鹿角标
_M_V6 = np.ones((SZ, SZ), dtype=bool)
_M_V6[:6, :] = False
_M_V6[-2:, :] = False
_M_V6[:, :1] = False
_M_V6[:, -1:] = False
_M_V6[10:, 24:] = False
_M_V6[15:, 23:] = False
_M_V6[21:, :9] = False
_M_V6_3 = np.repeat(_M_V6[:, :, None], 3, axis=2)
_M_V6_F = _M_V6.astype(np.float32)

# 带左上角 (i) 悬停图标屏蔽的 V6 精排掩码
_M_V6_NOINFO = _M_V6.copy()
_M_V6_NOINFO[:12, :11] = False
_M_V6_NOINFO_3 = np.repeat(_M_V6_NOINFO[:, :, None], 3, axis=2)
_M_V6_NOINFO_F = _M_V6_NOINFO.astype(np.float32)

# 水平渐变插值权重 (1, 1, SZ, 1)
_X_LIN = np.linspace(0.0, 1.0, SZ, dtype=np.float32).reshape(1, 1, SZ, 1)

# 64×64 抗竖向星光/细链高精精排掩码（与 _M_V6 同比例放大 2 倍）
_SZ64 = 64
_M64 = np.ones((_SZ64, _SZ64), dtype=bool)
_M64[:12, :] = False
_M64[-4:, :] = False
_M64[:, :2] = False
_M64[:, -2:] = False
_M64[20:, 48:] = False
_M64[30:, 46:] = False
_M64[42:, :18] = False
_M64_3 = np.repeat(_M64[:, :, None], 3, axis=2)
_M64_F = _M64.astype(np.float32)

_M64_NOINFO = _M64.copy()
_M64_NOINFO[:24, :22] = False
_M64_NOINFO_3 = np.repeat(_M64_NOINFO[:, :, None], 3, axis=2)
_M64_NOINFO_F = _M64_NOINFO.astype(np.float32)

_RGBA64_LOCK = threading.Lock()
_RGBA64_CACHE: dict[str, tuple[np.ndarray, np.ndarray]] = {}
_RGBA64_MAX = 512

# ==================== 128×128 跨家族精排兜底（CAL 校准集拟合权重） ====================
_SZ128 = 128
_M128 = np.ones((_SZ128, _SZ128), dtype=bool)
_M128[:24, :] = False
_M128[-8:, :] = False
_M128[:, :4] = False
_M128[:, -4:] = False
_M128[40:, 96:] = False
_M128[60:, 92:] = False
_M128[84:, :36] = False
_M128_3 = np.repeat(_M128[:, :, None], 3, axis=2)
_M128_F = _M128.astype(np.float32)

_M128_NOINFO = _M128.copy()
_M128_NOINFO[:48, :44] = False
_M128_NOINFO_3 = np.repeat(_M128_NOINFO[:, :, None], 3, axis=2)
_M128_NOINFO_F = _M128_NOINFO.astype(np.float32)

# CAL 集 1,810 困难样本（含 169 易混淆对）五线索拟合权重：
# [res_ncc, fg_sim, edge_ncc, shape_dice, color_hist]
_W128 = np.array([0.4113, 0.1819, 0.1510, 0.1871, 0.0688], dtype=np.float32)

# 闸门与 128 触发默认阈值（经 CAL 校准，可作为显式参数覆盖）
TRIGGER_128_SCORE = 0.80
TRIGGER_128_GAP = 0.05
GAP_GATE_HI = 0.80
GAP_GATE_MIN = 0.035
ORPHAN_VARIANT_THRESHOLD = 0.85
MANUAL_OVERRIDE_THRESHOLD = 0.90

_RGBA128_LOCK = threading.Lock()
_RGBA128_CACHE: OrderedDict[str, tuple[np.ndarray, np.ndarray]] = OrderedDict()
_RGBA128_MAX = 256
_RGBA128_MISSING_LOGGED: set[str] = set()

_SHIFT_128_COARSE: tuple[tuple[int, int], ...] = (
    (-3, 0), (3, 0), (0, -3), (0, 3),
    (-2, -2), (2, -2), (-2, 2), (2, 2),
)


def _load_rgba_128(iid: str) -> tuple[np.ndarray, np.ndarray] | None:
    """按需加载 128×128 候选模板并 LRU 缓存（绝不常驻全库），缺图记日志并返回 None。"""
    with _RGBA128_LOCK:
        cached = _RGBA128_CACHE.get(iid)
        if cached is not None:
            _RGBA128_CACHE.move_to_end(iid)
            return cached
    im = open_pil_image("clothes", f"{iid}.webp")
    if im is None:
        if iid not in _RGBA128_MISSING_LOGGED:
            _RGBA128_MISSING_LOGGED.add(iid)
            logger.warning("128px template missing for icon_id=%s; falling back to 64px score", iid)
        return None
    try:
        with im:
            rgba = np.asarray(
                im.convert("RGBA").resize((_SZ128, _SZ128), Image.Resampling.BILINEAR),
                dtype=np.float32,
            )
        pair = (
            np.ascontiguousarray(rgba[:, :, :3], dtype=np.float32),
            np.ascontiguousarray(rgba[:, :, 3:4] / 255.0, dtype=np.float32),
        )
    except Exception as exc:
        logger.warning("128px template decode failed for icon_id=%s (%s); falling back", iid, exc)
        return None
    with _RGBA128_LOCK:
        _RGBA128_CACHE[iid] = pair
        _RGBA128_CACHE.move_to_end(iid)
        while len(_RGBA128_CACHE) > _RGBA128_MAX:
            _RGBA128_CACHE.popitem(last=False)
    return pair


def _estimate_col_bg_128(c128: np.ndarray) -> np.ndarray:
    band = c128[24:100, :, :]
    col_bg = np.percentile(band, 35, axis=0)
    pad = np.pad(col_bg, ((4, 4), (0, 0)), mode="edge")
    sm = (
        pad[0:-8] + pad[1:-7] + pad[2:-6] + pad[3:-5] + pad[4:-4]
        + pad[5:-3] + pad[6:-2] + pad[7:-1] + pad[8:]
    ) / 9.0
    return sm.reshape(1, _SZ128, 3).astype(np.float32)


def _scale_card_128(crop_img: Image.Image, scale: float) -> np.ndarray:
    rgb = crop_img.convert("RGB")
    if abs(scale - 1.0) < 1e-4:
        return np.asarray(rgb.resize((_SZ128, _SZ128), Image.Resampling.BILINEAR), dtype=np.float32)
    tw = max(16, int(round(_SZ128 * scale)))
    th = max(16, int(round(_SZ128 * scale)))
    arr = np.asarray(rgb.resize((tw, th), Image.Resampling.BILINEAR), dtype=np.float32)
    if scale > 1.0:
        x0 = (tw - _SZ128) // 2
        y0 = (th - _SZ128) // 2
        return np.ascontiguousarray(arr[y0 : y0 + _SZ128, x0 : x0 + _SZ128, :])
    out = np.empty((_SZ128, _SZ128, 3), dtype=np.float32)
    x0 = (_SZ128 - tw) // 2
    y0 = (_SZ128 - th) // 2
    bg_fill = (
        np.median(arr[20:-20, :4, :].reshape(-1, 3), axis=0)
        if th > 44
        else np.array([72.0, 74.0, 102.0], dtype=np.float32)
    )
    out[:, :, :] = bg_fill
    out[y0 : y0 + th, x0 : x0 + tw, :] = arr
    return out


def _fast_color_hist_sim(c128: np.ndarray, comp: np.ndarray, fg_mask: np.ndarray, fallback_sim: float) -> float:
    """前景内 48 维颜色分布直方图余弦相似度（仅在对齐后的最佳位置计算一次）。"""
    if int(fg_mask.sum()) < 24:
        return fallback_sim
    q_px = c128[fg_mask]
    t_px = comp[fg_mask]
    # 使用 bincount 代替 8 次 np.histogram，提速 ~10x
    scale = 12.0 / 256.0
    qb0 = np.bincount(np.clip((q_px[:, 0] * scale).astype(np.int32), 0, 11), minlength=12)
    qb1 = np.bincount(np.clip((q_px[:, 1] * scale).astype(np.int32), 0, 11), minlength=12)
    qb2 = np.bincount(np.clip((q_px[:, 2] * scale).astype(np.int32), 0, 11), minlength=12)
    qbs = np.bincount(np.clip(((q_px.max(axis=1) - q_px.min(axis=1)) * scale).astype(np.int32), 0, 11), minlength=12)
    tb0 = np.bincount(np.clip((t_px[:, 0] * scale).astype(np.int32), 0, 11), minlength=12)
    tb1 = np.bincount(np.clip((t_px[:, 1] * scale).astype(np.int32), 0, 11), minlength=12)
    tb2 = np.bincount(np.clip((t_px[:, 2] * scale).astype(np.int32), 0, 11), minlength=12)
    tbs = np.bincount(np.clip(((t_px.max(axis=1) - t_px.min(axis=1)) * scale).astype(np.int32), 0, 11), minlength=12)
    vq = np.concatenate((qb0, qb1, qb2, qbs)).astype(np.float32)
    vt = np.concatenate((tb0, tb1, tb2, tbs)).astype(np.float32)
    vqn = float(np.linalg.norm(vq))
    vtn = float(np.linalg.norm(vt))
    return float((vq @ vt) / (vqn * vtn)) if (vqn > 1e-5 and vtn > 1e-5) else 0.0


def _score_batch_128_4cue(
    c128: np.ndarray,
    bg_col: np.ndarray,
    q_res: np.ndarray,
    q_edge: np.ndarray,
    q_fg_soft: np.ndarray,
    rgbs: np.ndarray,
    alps: np.ndarray,
    m: np.ndarray,
    m3: np.ndarray,
    mf: np.ndarray,
) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    """向量化批量计算 N 个候选在 128×128 下的 4 线索得分（res_ncc, fg_sim, edge_ncc, shape_dice）。"""
    # rgbs: (N, 128, 128, 3), alps: (N, 128, 128, 1)
    comp = rgbs * alps + bg_col[None, :, :, :] * (1.0 - alps)
    c_res = comp - bg_col[None, :, :, :]

    qv = q_res[m3]
    qv = qv - qv.mean()
    qn = float(np.linalg.norm(qv))
    if qn > 1e-5:
        qv = qv / qn
    cv = c_res[:, m3]
    cv = cv - cv.mean(axis=1, keepdims=True)
    cn = np.linalg.norm(cv, axis=1)
    res_ncc = np.where(cn > 1e-5, (cv @ qv) / np.maximum(cn, 1e-5), 0.0)

    a2d = alps[:, :, :, 0]
    fg_w = a2d * mf[None, :, :]
    w_sum = fg_w.sum(axis=(1, 2))
    diff = np.abs(c128[None, :, :, :] - comp).mean(axis=3)
    fg_mae = np.where(w_sum > 20.0, (diff * fg_w).sum(axis=(1, 2)) / np.maximum(w_sum, 1e-5) / 255.0, 1.0)
    fg_sim = np.clip(1.0 - fg_mae * 2.4, 0.0, 1.0)

    qe = q_edge[m]
    qe = qe - qe.mean()
    qen = float(np.linalg.norm(qe))
    if qen > 1e-5:
        qe = qe / qen
    ce = _grad_mag(c_res.mean(axis=3))[:, m]
    ce = ce - ce.mean(axis=1, keepdims=True)
    cen = np.linalg.norm(ce, axis=1)
    edge_ncc = np.where(cen > 1e-5, (ce @ qe) / np.maximum(cen, 1e-5), 0.0)

    q_fg = q_fg_soft * mf
    q_fg_sum = float(q_fg.sum())
    inter = np.minimum(fg_w, q_fg[None, :, :]).sum(axis=(1, 2))
    denom = w_sum + q_fg_sum
    shape_dice = np.where(denom > 20.0, (2.0 * inter) / np.maximum(denom, 1e-5), 0.0)

    s4 = (
        _W128[0] * res_ncc
        + _W128[1] * fg_sim
        + _W128[2] * edge_ncc
        + _W128[3] * shape_dice
    ).astype(np.float32)
    return s4, fg_sim.astype(np.float32), comp


def _score_candidates_128_aligned(
    crop_img: Image.Image,
    cand_iids: list[str],
    has_info: bool,
    fallback_scores: dict[str, float] | None = None,
) -> dict[str, float]:
    """
    向量化 128×128 跨家族精排（含 ±4px 小范围移位 + 0.97/1.00/1.03 缩放对齐 + 前景颜色分布）：
    - 阶段 1：向量化评估全部有效候选无移位 + 8 方向粗移位（±3px / ±2px）
    - 阶段 2：对 Top-6 候选在最佳粗移位周围做 ±1px 微调（覆盖 ±4px）+ 0.97 / 1.03 缩放对齐
    - 阶段 3：在每个候选的最佳对齐位置叠加前景 48 维颜色分布相似度，输出完整五线索校准分
    - 缺失 128 模板的候选安全降级保留 fallback_scores[iid]，不崩溃。
    """
    m = _M128_NOINFO if has_info else _M128
    m3 = _M128_NOINFO_3 if has_info else _M128_3
    mf = _M128_NOINFO_F if has_info else _M128_F

    best_sc: dict[str, float] = {}
    valid_iids: list[str] = []
    rgb_list: list[np.ndarray] = []
    alp_list: list[np.ndarray] = []
    for iid in cand_iids:
        pair = _load_rgba_128(iid)
        if pair is None:
            if fallback_scores and iid in fallback_scores:
                best_sc[iid] = float(fallback_scores[iid])
            continue
        valid_iids.append(iid)
        rgb_list.append(pair[0])
        alp_list.append(pair[1])

    if not valid_iids:
        return best_sc

    rgbs = np.stack(rgb_list, axis=0)
    alps = np.stack(alp_list, axis=0)
    n_v = len(valid_iids)

    c128_0 = _scale_card_128(crop_img, 1.0)
    bg_0 = _estimate_col_bg_128(c128_0)

    def _prep(arr: np.ndarray, bg: np.ndarray) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
        qr = arr - bg
        qe = _grad_mag(qr.mean(axis=2))
        qfg = np.clip((np.abs(qr).mean(axis=2) - 12.0) / 36.0, 0.0, 1.0)
        return qr, qe, qfg

    qr0, qe0, qfg0 = _prep(c128_0, bg_0)
    s4_best, fg_best, _ = _score_batch_128_4cue(c128_0, bg_0, qr0, qe0, qfg0, rgbs, alps, m, m3, mf)
    best_sh: list[tuple[int, int]] = [(0, 0)] * n_v
    best_scale: list[float] = [1.0] * n_v

    # 阶段 1：向量化 8 方向粗移位（一次矩阵算完全部 N 候选）
    for dx, dy in _SHIFT_128_COARSE:
        sh_arr = _shift_card(c128_0, dx, dy)
        qrs, qes, qfgs = _prep(sh_arr, bg_0)
        s4_s, fg_s, _ = _score_batch_128_4cue(sh_arr, bg_0, qrs, qes, qfgs, rgbs, alps, m, m3, mf)
        imp = s4_s > s4_best
        if np.any(imp):
            for idx_i in np.flatnonzero(imp):
                ii = int(idx_i)
                s4_best[ii] = s4_s[ii]
                fg_best[ii] = fg_s[ii]
                best_sh[ii] = (dx, dy)

    # 阶段 2：Top-6 候选 ±1px 细调（覆盖至 ±4px）+ 0.97 / 1.03 缩放对齐
    top_idxs = [int(i) for i in np.argsort(s4_best)[::-1][: min(6, n_v)]]
    # 收集需要测试的细移位并批量跑
    fine_shifts_needed: dict[tuple[int, int], list[int]] = {}
    for ii in top_idxs:
        bdx, bdy = best_sh[ii]
        for ddx, ddy in ((-1, 0), (1, 0), (0, -1), (0, 1)):
            nx, ny = bdx + ddx, bdy + ddy
            if -4 <= nx <= 4 and -4 <= ny <= 4:
                fine_shifts_needed.setdefault((nx, ny), []).append(ii)
    for (nx, ny), sub_iis in fine_shifts_needed.items():
        sh_arr = _shift_card(c128_0, nx, ny)
        qrs, qes, qfgs = _prep(sh_arr, bg_0)
        sub_idx_arr = np.array(sub_iis, dtype=np.int32)
        s4_s, fg_s, _ = _score_batch_128_4cue(
            sh_arr, bg_0, qrs, qes, qfgs, rgbs[sub_idx_arr], alps[sub_idx_arr], m, m3, mf
        )
        for loc_k, ii in enumerate(sub_iis):
            if s4_s[loc_k] > s4_best[ii]:
                s4_best[ii] = s4_s[loc_k]
                fg_best[ii] = fg_s[loc_k]
                best_sh[ii] = (nx, ny)

    scaled_cards: dict[float, tuple[np.ndarray, np.ndarray]] = {1.0: (c128_0, bg_0)}
    for sc_fac in (0.97, 1.03):
        c128_s = _scale_card_128(crop_img, sc_fac)
        bg_s = _estimate_col_bg_128(c128_s)
        scaled_cards[sc_fac] = (c128_s, bg_s)
        by_sh: dict[tuple[int, int], list[int]] = {}
        for ii in top_idxs:
            by_sh.setdefault(best_sh[ii], []).append(ii)
        for sh, sub_iis in by_sh.items():
            sh_arr = _shift_card(c128_s, sh[0], sh[1])
            qrs, qes, qfgs = _prep(sh_arr, bg_s)
            sub_idx_arr = np.array(sub_iis, dtype=np.int32)
            s4_s, fg_s, _ = _score_batch_128_4cue(
                sh_arr, bg_s, qrs, qes, qfgs, rgbs[sub_idx_arr], alps[sub_idx_arr], m, m3, mf
            )
            for loc_k, ii in enumerate(sub_iis):
                if s4_s[loc_k] > s4_best[ii]:
                    s4_best[ii] = s4_s[loc_k]
                    fg_best[ii] = fg_s[loc_k]
                    best_scale[ii] = sc_fac

    # 阶段 3：在每个候选的最佳对齐位置叠加第 5 线索（前景颜色分布直方图）
    for ii, iid in enumerate(valid_iids):
        base_arr, bg_use = scaled_cards[best_scale[ii]]
        aligned = _shift_card(base_arr, best_sh[ii][0], best_sh[ii][1])
        comp_i = rgbs[ii] * alps[ii] + bg_use * (1.0 - alps[ii])
        fg_mask_i = (alps[ii, :, :, 0] > 0.20) & m
        chist = _fast_color_hist_sim(aligned, comp_i, fg_mask_i, float(fg_best[ii]))
        best_sc[iid] = float(s4_best[ii] + _W128[4] * chist)

    return best_sc


def evaluate_match_gates(
    best_score: float,
    other_best: float,
    threshold: float = 0.62,
    gap_hi: float = GAP_GATE_HI,
    gap_min: float = GAP_GATE_MIN,
) -> tuple[bool, str]:
    """
    统一准入闸门（差距闸优先于低分救回，所有录入与重匹路径共用）：
    1. 差距闸：best_score < gap_hi 且 (best_score - other_best) < gap_min -> 拒收，原因 'ambiguous'
    2. 分数线：best_score >= threshold 或 高优势救回 (best_score >= 0.56 且 gap >= 0.065) -> 通过
    3. 其余 -> 拒收，原因 'low_score'
    """
    gap = float(best_score) - float(other_best)
    if best_score < gap_hi and gap < gap_min:
        return False, "ambiguous"
    in_cat_rescue = (best_score >= 0.56 and gap >= 0.065)
    if best_score >= threshold or in_cat_rescue:
        return True, ""
    return False, "low_score"


def _load_rgba_64(iid: str) -> tuple[np.ndarray, np.ndarray] | None:
    with _RGBA64_LOCK:
        cached = _RGBA64_CACHE.get(iid)
        if cached is not None:
            return cached
    im = open_pil_image("clothes", f"{iid}.webp")
    if im is None:
        return None
    try:
        with im:
            rgba = np.asarray(im.convert("RGBA").resize((_SZ64, _SZ64), Image.Resampling.BILINEAR), dtype=np.float32)
        pair = (
            np.ascontiguousarray(rgba[:, :, :3], dtype=np.float32),
            np.ascontiguousarray(rgba[:, :, 3:4] / 255.0, dtype=np.float32),
        )
    except Exception:
        return None
    with _RGBA64_LOCK:
        if len(_RGBA64_CACHE) >= _RGBA64_MAX:
            _RGBA64_CACHE.clear()
        _RGBA64_CACHE[iid] = pair
    return pair


def _estimate_col_bg_64(c64: np.ndarray) -> np.ndarray:
    """逐列 35 分位底色估计并水平 5 点平滑，消除五星卡片竖向光柱/高光干扰。"""
    band = c64[12:50, :, :]
    col_bg = np.percentile(band, 35, axis=0)
    pad = np.pad(col_bg, ((2, 2), (0, 0)), mode="edge")
    sm = (pad[0:-4] + pad[1:-3] + pad[2:-2] + pad[3:-1] + pad[4:]) / 5.0
    return sm.reshape(1, _SZ64, 3).astype(np.float32)


def _score_single_64(
    c64: np.ndarray,
    bg_col: np.ndarray,
    q_res: np.ndarray,
    q_edge: np.ndarray,
    iid: str,
    m: np.ndarray,
    m3: np.ndarray,
    mf: np.ndarray,
) -> tuple[float, float]:
    pair = _load_rgba_64(iid)
    if pair is None:
        return -1.0, 0.0
    rgb, alp = pair
    comp = rgb * alp + bg_col * (1.0 - alp)
    c_res = comp - bg_col

    qv = q_res[m3]
    qv = qv - qv.mean()
    cv = c_res[m3]
    cv = cv - cv.mean()
    qn = float(np.linalg.norm(qv))
    cn = float(np.linalg.norm(cv))
    res_ncc = float((qv @ cv) / (qn * cn)) if (qn > 1e-5 and cn > 1e-5) else 0.0

    fg_w = alp[:, :, 0] * mf
    w_sum = float(fg_w.sum())
    diff = np.abs(c64 - comp).mean(axis=2)
    fg_mae = float((diff * fg_w).sum() / max(w_sum, 1e-5) / 255.0) if w_sum > 6.0 else 1.0
    fg_sim = float(np.clip(1.0 - fg_mae * 2.4, 0.0, 1.0))

    qe = q_edge[m]
    qe = qe - qe.mean()
    ce = _grad_mag(c_res.mean(axis=2))[m]
    ce = ce - ce.mean()
    qen = float(np.linalg.norm(qe))
    cen = float(np.linalg.norm(ce))
    edge_ncc = float((qe @ ce) / (qen * cen)) if (qen > 1e-5 and cen > 1e-5) else 0.0

    return float(0.35 * res_ncc + 0.30 * fg_sim + 0.35 * edge_ncc), fg_sim


def _score_candidates_64(
    c64: np.ndarray,
    bg_col: np.ndarray,
    cand_iids: list[str],
    has_info: bool,
) -> tuple[np.ndarray, np.ndarray]:
    m = _M64_NOINFO if has_info else _M64
    m3 = _M64_NOINFO_3 if has_info else _M64_3
    mf = _M64_NOINFO_F if has_info else _M64_F
    q_res = c64 - bg_col
    q_edge = _grad_mag(q_res.mean(axis=2))
    scores = np.full(len(cand_iids), -1.0, dtype=np.float32)
    fg_sims = np.zeros(len(cand_iids), dtype=np.float32)
    for i, iid in enumerate(cand_iids):
        sc, fs = _score_single_64(c64, bg_col, q_res, q_edge, iid, m, m3, mf)
        scores[i] = sc
        fg_sims[i] = fs
    return scores, fg_sims

CACHE_VERSION = 5


def _grad_mag(gray: np.ndarray) -> np.ndarray:
    """计算 (..., H, W) 灰度图的简易梯度幅值（抗半透明背景亮度变化）。"""
    gx = np.abs(np.diff(gray, axis=-1, prepend=gray[..., :1]))
    gy = np.abs(np.diff(gray, axis=-2, prepend=gray[..., :1, :]))
    return gx + gy


def _composite_norm_vec(rgba_32: np.ndarray, bg_rgb: np.ndarray) -> np.ndarray:
    a = rgba_32[:, :, 3:4] / 255.0
    comp = rgba_32[:, :, :3] * a + bg_rgb.reshape(1, 1, 3) * (1.0 - a)
    v = comp[_MASK_3]
    v = v - v.mean()
    n = np.linalg.norm(v)
    return (v / n).astype(np.float32) if n > 1e-6 else np.zeros_like(v, dtype=np.float32)


def _edge_norm_vec(rgba_32: np.ndarray, bg_rgb: np.ndarray) -> np.ndarray:
    a = rgba_32[:, :, 3:4] / 255.0
    comp = rgba_32[:, :, :3] * a + bg_rgb.reshape(1, 1, 3) * (1.0 - a)
    gray = comp.mean(axis=2)
    g = _grad_mag(gray)[_MASK]
    g = g - g.mean()
    n = np.linalg.norm(g)
    return (g / n).astype(np.float32) if n > 1e-6 else np.zeros_like(g, dtype=np.float32)


def card_to_32(cell_rgb: Image.Image) -> np.ndarray:
    rgb = cell_rgb.convert("RGB")
    return np.asarray(rgb.resize((SZ, SZ), Image.Resampling.BILINEAR), dtype=np.float32)


def _has_hover_info_badge(c32: np.ndarray) -> bool:
    """检测卡片左上角是否被鼠标悬停弹出了白色圆形 (i) 图标。"""
    tl = c32[2:10, 2:10, :].mean()
    mid_side = c32[12:22, 1:4, :].mean()
    return bool(tl > 180.0 and (tl - mid_side) > 45.0)


def estimate_card_bg_2d(c32: np.ndarray) -> np.ndarray:
    """
    估计卡片左右线性渐变底色 (1, 1, SZ, 3)：
    消除半透明卡片背后蓝天/白色大理石柱造成的左右亮度差。
    """
    left_s = c32[9:22, 1:4, :].reshape(-1, 3)
    right_s = c32[9:22, SZ - 4 : SZ - 1, :].reshape(-1, 3)
    bg_l = np.median(left_s, axis=0).reshape(1, 1, 1, 3)
    bg_r = np.median(right_s, axis=0).reshape(1, 1, 1, 3)
    return (bg_l * (1.0 - _X_LIN) + bg_r * _X_LIN).astype(np.float32)


def _shift_card(c32: np.ndarray, dx: int, dy: int) -> np.ndarray:
    if dx == 0 and dy == 0:
        return c32
    out = np.roll(c32, shift=(dy, dx), axis=(0, 1))
    if dy > 0:
        out[:dy, :, :] = out[dy : dy + 1, :, :]
    elif dy < 0:
        out[dy:, :, :] = out[dy - 1 : dy, :, :]
    if dx > 0:
        out[:, :dx, :] = out[:, dx : dx + 1, :]
    elif dx < 0:
        out[:, dx:, :] = out[:, dx - 1 : dx, :]
    return out


def rerank_multicue(
    c32: np.ndarray,
    cand_rgb_f32: np.ndarray,
    cand_alpha_f32: np.ndarray,
    has_info: bool,
) -> np.ndarray:
    """
    V6 三线索融合精排（预转换 float32 零拷贝 + 全角标屏蔽 + 2D 渐变底色消除 + 边缘梯度 NCC）。
    """
    m = _M_V6_NOINFO if has_info else _M_V6
    m3 = _M_V6_NOINFO_3 if has_info else _M_V6_3
    mf = _M_V6_NOINFO_F if has_info else _M_V6_F

    bg_2d = estimate_card_bg_2d(c32)  # (1, 1, SZ, 3)
    comp = cand_rgb_f32 * cand_alpha_f32 + bg_2d * (1.0 - cand_alpha_f32)

    # 1. RGB 零均值 NCC
    q_rgb = c32[m3]
    q_rgb = q_rgb - q_rgb.mean()
    qn = np.linalg.norm(q_rgb)
    if qn > 1e-5:
        q_rgb = q_rgb / qn

    v2 = comp[:, m3]
    v2 = v2 - v2.mean(axis=1, keepdims=True)
    n2 = np.linalg.norm(v2, axis=1)
    ncc = np.where(n2 > 1e-5, (v2 @ q_rgb) / np.maximum(n2, 1e-5), 0.0)

    # 2. Alpha 前景 RGB 相似度（与 alpha 合成后的 comp 对比，避免半透明细链像素被生底色拉低）
    fg_w = cand_alpha_f32[:, :, :, 0] * mf[None, :, :]
    w_sum = fg_w.sum(axis=(1, 2))
    diff = np.abs(c32[None, :, :, :] - comp).mean(axis=3)
    fg_mae = np.where(w_sum > 2.5, (diff * fg_w).sum(axis=(1, 2)) / np.maximum(w_sum, 1e-5) / 255.0, 1.0)
    fg_sim = np.clip(1.0 - fg_mae * 2.1, 0.0, 1.0)

    # 3. 边缘梯度 NCC
    qg = _grad_mag(c32.mean(axis=2))[m]
    qg = qg - qg.mean()
    qgn = np.linalg.norm(qg)
    if qgn > 1e-5:
        qg = qg / qgn

    dg = _grad_mag(comp.mean(axis=3))[:, m]
    dg = dg - dg.mean(axis=1, keepdims=True)
    dgn = np.linalg.norm(dg, axis=1)
    edge_ncc = np.where(dgn > 1e-5, (dg @ qg) / np.maximum(dgn, 1e-5), 0.0)

    return (0.38 * ncc + 0.37 * fg_sim + 0.25 * edge_ncc).astype(np.float32)


def build_or_load_cache(
    icon_index: dict[str, dict[str, Any]],
    rebuild: bool = False,
    log_cb: Callable[[str], None] = print,
    progress_cb: Callable[[float, str], None] | None = None,
) -> tuple[list[str], np.ndarray, np.ndarray, np.ndarray, np.ndarray]:
    """加载或增量同步总库 32×32 多特征缓存（总库新增图标时自动增量编码，不到 1 秒完成）。"""
    webp_map = {s for s in list_image_stems("clothes") if s in icon_index}
    if not webp_map:
        raise RuntimeError(t_ui("match.err_images_empty", path=IMAGES_CLOTHES_DIR))

    if CACHE_PATH.exists() and not rebuild:
        try:
            data = np.load(CACHE_PATH, allow_pickle=False)
            ver = int(data["version"]) if "version" in data else 1
            if ver == CACHE_VERSION and len(data["ids"]) > 0:
                ids = data["ids"].tolist()
                f_dark = data["feats_dark"].astype(np.float32)
                f_gold = data["feats_gold"].astype(np.float32)
                f_edge = data["feats_edge"].astype(np.float32)
                rgba_mat = data["rgba_32"]

                # 检查是否需要与最新总库增量同步（新增或移除图标）
                keep_idx = [i for i, iid in enumerate(ids) if iid in webp_map]
                kept_set = {ids[i] for i in keep_idx}
                added_iids = sorted(iid for iid in webp_map if iid not in kept_set)

                if not added_iids and len(keep_idx) == len(ids):
                    log_cb(f"已加载总库多特征缓存 v{ver}（{len(ids)} 条）")
                    if progress_cb:
                        progress_cb(12.0, t_ui("match.cache_loaded", n=len(ids)))
                    return ids, f_dark, f_gold, f_edge, rgba_mat

                # 增量同步：仅编码新增图标，秒级刷新缓存
                log_cb(f"检测到总库更新，正在增量同步特征缓存（新增 {len(added_iids)} 张图标）...")
                if progress_cb:
                    progress_cb(8.0, t_ui("match.cache_syncing", n=len(added_iids)))
                if len(keep_idx) != len(ids):
                    k_arr = np.array(keep_idx, dtype=np.int64)
                    ids = [ids[i] for i in keep_idx]
                    f_dark = f_dark[k_arr]
                    f_gold = f_gold[k_arr]
                    f_edge = f_edge[k_arr]
                    rgba_mat = rgba_mat[k_arr]

                if added_iids:
                    n_ids, n_d, n_g, n_e, n_r = [], [], [], [], []
                    for iid in added_iids:
                        try:
                            im = open_pil_image("clothes", f"{iid}.webp")
                            if im is None:
                                continue
                            with im:
                                rgba_u8 = np.asarray(
                                    im.convert("RGBA").resize((SZ, SZ), Image.Resampling.BILINEAR),
                                    dtype=np.uint8,
                                )
                            rgba_f = rgba_u8.astype(np.float32)
                            n_ids.append(iid)
                            n_d.append(_composite_norm_vec(rgba_f, BG_DARK_RGB))
                            n_g.append(_composite_norm_vec(rgba_f, BG_GOLD_RGB))
                            n_e.append(_edge_norm_vec(rgba_f, BG_DARK_RGB))
                            n_r.append(rgba_u8)
                        except Exception:
                            continue
                    if n_ids:
                        ids = ids + n_ids
                        f_dark = np.vstack([f_dark, np.vstack(n_d).astype(np.float32)])
                        f_gold = np.vstack([f_gold, np.vstack(n_g).astype(np.float32)])
                        f_edge = np.vstack([f_edge, np.vstack(n_e).astype(np.float32)])
                        rgba_mat = np.concatenate([rgba_mat, np.stack(n_r, axis=0).astype(np.uint8)], axis=0)

                from .io_utils import atomic_savez_compressed
                atomic_savez_compressed(
                    CACHE_PATH,
                    version=np.array(CACHE_VERSION),
                    ids=np.array(ids),
                    feats_dark=f_dark.astype(np.float16),
                    feats_gold=f_gold.astype(np.float16),
                    feats_edge=f_edge.astype(np.float16),
                    rgba_32=rgba_mat,
                )
                log_cb(f"特征缓存增量同步完成：共 {len(ids)} 条")
                if progress_cb:
                    progress_cb(12.0, t_ui("match.cache_synced", n=len(ids)))
                return ids, f_dark, f_gold, f_edge, rgba_mat
        except Exception:
            pass

    ids = []
    f_dark_list: list[np.ndarray] = []
    f_gold_list: list[np.ndarray] = []
    f_edge_list: list[np.ndarray] = []
    rgba_list: list[np.ndarray] = []

    webp_files = sorted(webp_map)
    log_cb(f"正在为 {len(webp_files)} 张总库图标构建 32×32 多特征缓存 v{CACHE_VERSION}（首次约 15~25 秒）...")
    if progress_cb:
        progress_cb(2.0, t_ui("match.cache_building", cur=0, total=len(webp_files)))
    for idx, iid in enumerate(webp_files, start=1):
        try:
            im = open_pil_image("clothes", f"{iid}.webp")
            if im is None:
                continue
            with im:
                rgba_u8 = np.asarray(
                    im.convert("RGBA").resize((SZ, SZ), Image.Resampling.BILINEAR),
                    dtype=np.uint8,
                )
            rgba_f = rgba_u8.astype(np.float32)
            ids.append(iid)
            f_dark_list.append(_composite_norm_vec(rgba_f, BG_DARK_RGB))
            f_gold_list.append(_composite_norm_vec(rgba_f, BG_GOLD_RGB))
            f_edge_list.append(_edge_norm_vec(rgba_f, BG_DARK_RGB))
            rgba_list.append(rgba_u8)
        except Exception:
            continue
        if idx % 500 == 0 or idx == len(webp_files):
            log_cb(f"  建库进度 {idx}/{len(webp_files)} ({len(ids)} 有效)...")
            if progress_cb:
                pct = 2.0 + 18.0 * (idx / len(webp_files))
                progress_cb(pct, t_ui("match.cache_building", cur=idx, total=len(webp_files)))

    f_dark = np.vstack(f_dark_list).astype(np.float32)
    f_gold = np.vstack(f_gold_list).astype(np.float32)
    f_edge = np.vstack(f_edge_list).astype(np.float32)
    rgba_mat = np.stack(rgba_list, axis=0).astype(np.uint8)
    from .io_utils import atomic_savez_compressed
    atomic_savez_compressed(
        CACHE_PATH,
        version=np.array(CACHE_VERSION),
        ids=np.array(ids),
        feats_dark=f_dark.astype(np.float16),
        feats_gold=f_gold.astype(np.float16),
        feats_edge=f_edge.astype(np.float16),
        rgba_32=rgba_mat,
    )
    log_cb(f"特征缓存 v{CACHE_VERSION} 构建完成：{len(ids)} 条")
    return ids, f_dark, f_gold, f_edge, rgba_mat


def detect_3_columns_from_image(im_rgb: Image.Image) -> list[tuple[int, int]]:
    """
    全自动检测右侧 3 列服装卡片的精确像素 X 边界 [(x0, x1), ...]。
    """
    w, h = im_rgb.size
    arr = np.asarray(im_rgb, dtype=np.float32)
    body = arr[int(h * 0.10) : int(h * 0.85), :, :].mean(axis=2)
    col_bright = (body > 155.0).mean(axis=0)
    col_edge = np.abs(np.diff(body, axis=1, prepend=body[:, :1])).mean(axis=0)
    score = col_edge + col_bright * 25.0

    best: list[tuple[int, int]] | None = None
    best_sc = -1.0
    min_cw = max(40, int(w * 0.16))
    max_cw = max(min_cw + 4, int(w * 0.33))
    for cw in range(min_cw, max_cw, 2):
        min_gap = max(6, int(cw * 0.06))
        max_gap = max(min_gap + 2, int(cw * 0.24))
        for gap in range(min_gap, max_gap, 2):
            total_w = 3 * cw + 2 * gap
            if total_w >= w - 4:
                continue
            pitch = cw + gap
            xs = np.arange(0, w - total_w - 2)
            s = (
                score[xs]
                + score[xs + cw]
                + score[xs + pitch]
                + score[xs + pitch + cw]
                + score[xs + 2 * pitch]
                + score[xs + 2 * pitch + cw]
            )
            mi = int(np.argmax(s))
            val = float(s[mi])
            if val > best_sc:
                best_sc = val
                x0 = int(xs[mi])
                best = [
                    (x0, x0 + cw),
                    (x0 + pitch, x0 + pitch + cw),
                    (x0 + 2 * pitch, x0 + 2 * pitch + cw),
                ]

    if best is None:
        gx0, gx1 = int(w * 0.22), int(w * 0.95)
        cw = (gx1 - gx0) // 3
        return [(gx0, gx0 + cw), (gx0 + cw, gx0 + 2 * cw), (gx0 + 2 * cw, gx1)]
    return best


def detect_session_columns(cap_dir: Path) -> list[tuple[int, int]] | None:
    """综合抽样会话中多个分区的首屏，取中位数得出最稳健的 3 列精确边界。"""
    samples: list[list[tuple[int, int]]] = []
    for preferred in ["发型", "连衣裙", "上衣", "外套", "鞋子", "袜子"]:
        p = cap_dir / preferred / "page_001.png"
        if p.exists():
            with Image.open(p) as im:
                if im.size[1] > im.size[0] * 1.1:
                    samples.append(detect_3_columns_from_image(im.convert("RGB")))
        if len(samples) >= 4:
            break
    if not samples:
        for p in sorted(cap_dir.rglob("page_001.png"))[:4]:
            with Image.open(p) as im:
                if im.size[1] > im.size[0] * 1.1:
                    samples.append(detect_3_columns_from_image(im.convert("RGB")))
    if not samples:
        return None
    arr = np.array(samples, dtype=np.float32)
    med = np.median(arr, axis=0).astype(int)
    return [(int(med[c, 0]), int(med[c, 1])) for c in range(3)]


def _detect_header_line_y(arr: np.ndarray, col_spans: list[tuple[int, int]], h: int) -> int:
    """定位顶部标题下方的细白水平分割线 Y 坐标，用于精准剔除被滚出顶部渐变遮罩的半截卡片。"""
    gx0, gx1 = col_spans[0][0], col_spans[-1][1]
    hy0, hy1 = int(h * 0.04), int(h * 0.11)
    hline = arr[hy0:hy1, gx0:gx1, :].mean(axis=2)
    if hline.size == 0:
        return int(h * 0.070)
    h_p25 = np.percentile(hline, 25, axis=1)
    h_std = hline.std(axis=1)
    score = h_p25 - h_std * 0.5
    if float(score.max()) > 135.0:
        return hy0 + int(np.argmax(score))
    return int(h * 0.070)


def slice_cards_from_page(
    img: Image.Image,
    col_spans: list[tuple[int, int]] | None = None,
    cols: int = 3,
    is_only_page: bool = False,
) -> list[Image.Image]:
    """
    V6 全宽 15 分位均匀底条锚定切图 + 顶部分割线半截剔除：
    - 15 分位亮度要求整条底边从左到右全宽均匀高亮，彻底杜绝白色衣物/羽毛外套造成的跨行误切！
    - 自动定位顶部分割线，彻底剔除滚出顶部渐变区的半截卡片（它们已在上一屏完整录入）。
    """
    im_rgb = img.convert("RGB")
    w, h = im_rgb.size
    if col_spans is None or len(col_spans) != cols:
        col_spans = detect_3_columns_from_image(im_rgb)

    arr = np.asarray(im_rgb, dtype=np.float32)
    cw = col_spans[0][1] - col_spans[0][0]
    if cw < 30:
        return []

    header_y = _detect_header_line_y(arr, col_spans, h)
    inner_side = cw - 4
    bot_trim = int(round(cw * 0.055))
    # 实测游戏卡片内框比标准 256×256 图标外圈多出约 3.2% 留白（1.06× 缩放差），
    # 精确内缩 3.2% 后与总库原图 1:1 像素严丝合缝，细链/珍珠项链/漂浮蝴蝶匹配分跃升 +0.12~+0.26！
    inset = max(1, int(round(inner_side * 0.032)))
    min_top_y = header_y + (2 if is_only_page else 10)
    y_min = header_y + 10
    y_max = int(h * 0.895)
    k4 = np.ones(4, dtype=np.float32) / 4.0
    k8 = np.ones(8, dtype=np.float32) / 8.0

    cells: list[Image.Image] = []
    for cx0, cx1 in col_spans:
        if cx1 > w or cx0 < 0:
            continue
        # 水平隔 3 像素采样计算 15 分位与中位数，精度等价且切片耗时缩短 3 倍
        roi = arr[y_min:y_max, cx0 + 4 : cx1 - 4 : 3, :].mean(axis=2)
        if roi.shape[0] < inner_side + 10:
            continue

        p15 = np.percentile(roi, 15, axis=1)
        p50 = np.median(roi, axis=1)
        b_bar = np.convolve(p15, k4, mode="same")
        b_med = np.convolve(p50, k8, mode="same")

        sh = len(b_bar)
        below = np.zeros_like(b_med)
        below[:-9] = b_med[9:]
        above = np.zeros_like(b_med)
        above[14:] = b_med[:-14]

        drop_below = b_bar - below
        drop_above = b_bar - above
        valid = (
            (b_bar > 148.0)
            & (drop_below > 22.0)
            & ((drop_above > 8.0) | ((b_bar > 188.0) & (drop_below > 32.0)))
        )
        sc = np.where(valid, drop_below + np.maximum(0.0, b_bar - 140.0) * 0.5, 0.0)

        y = 0
        while y < sh - 4:
            if sc[y] > 0:
                j = min(sh - 3, y + 18)
                pk = y + int(np.argmax(sc[y:j]))
                yb_rel = pk
                while (
                    yb_rel + 1 < sh - 2
                    and p15[yb_rel + 1] > 140.0
                    and (p15[yb_rel + 1] - p50[min(sh - 1, yb_rel + 7)]) > 20.0
                ):
                    yb_rel += 1
                yb = y_min + yb_rel + 1
                iy1 = yb - bot_trim
                iy0 = iy1 - inner_side
                if iy0 >= min_top_y and iy1 <= h:
                    cells.append(
                        im_rgb.crop((cx0 + 2 + inset, iy0 + inset, cx1 - 2 - inset, iy1 - inset))
                    )
                y = yb_rel + int(cw * 0.90)
            else:
                y += 1
    return cells


_SHIFT_32_EXT = (
    (-1, 0), (1, 0), (0, -1), (0, 1),
    (0, -2), (0, 2),
    (-1, -1), (1, -1), (-1, 1), (1, 1),
)
_SHIFT_64_COARSE = (
    (-2, 0), (2, 0), (0, -2), (0, 2),
    (0, -4), (0, 4),
    (-2, -2), (2, -2), (-2, 2), (2, 2),
    (-2, -4), (2, -4),
)


def _score_candidates_64_shifted(
    c64: np.ndarray,
    bg_col: np.ndarray,
    cand_iids: list[str],
    has_info: bool,
    top_n: int = 10,
    preserve_front: int = 0,
) -> tuple[np.ndarray, np.ndarray, list[tuple[int, int]]]:
    """64×64 两阶段粗到细大偏移对齐（覆盖 dx∈[-3,3], dy∈[-5,5]）。"""
    scores, fg_sims = _score_candidates_64(c64, bg_col, cand_iids, has_info=has_info)
    n = len(cand_iids)
    best_shifts: list[tuple[int, int]] = [(0, 0)] * n
    if n == 0:
        return scores, fg_sims, best_shifts

    k = min(top_n, n)
    raw_order = np.argsort(scores)[::-1]
    if preserve_front > 0:
        chosen: list[int] = []
        seen_idx: set[int] = set()
        for ci in range(min(preserve_front, n, k)):
            chosen.append(ci)
            seen_idx.add(ci)
        for ci_np in raw_order:
            if len(chosen) >= k:
                break
            ci = int(ci_np)
            if ci not in seen_idx:
                chosen.append(ci)
                seen_idx.add(ci)
        top_idx = np.array(chosen, dtype=np.int32)
    else:
        top_idx = raw_order[:k]
    top_iids = [cand_iids[int(i)] for i in top_idx]

    # 阶段 1：粗偏移扫描
    for dx, dy in _SHIFT_64_COARSE:
        shifted = _shift_card(c64, dx, dy)
        sh_sc, sh_fg = _score_candidates_64(shifted, bg_col, top_iids, has_info=has_info)
        for k_i, ci in enumerate(top_idx):
            ci_int = int(ci)
            if sh_sc[k_i] > scores[ci_int]:
                scores[ci_int] = sh_sc[k_i]
                fg_sims[ci_int] = sh_fg[k_i]
                best_shifts[ci_int] = (dx, dy)

    # 阶段 2：在最佳粗偏移周围 ±1px 细调
    for ci in top_idx:
        ci_int = int(ci)
        bdx, bdy = best_shifts[ci_int]
        if bdx == 0 and bdy == 0:
            # 即使中心最优，仍检查 ±1px 微调
            offsets = ((-1, 0), (1, 0), (0, -1), (0, 1))
        else:
            offsets = (
                (bdx - 1, bdy), (bdx + 1, bdy),
                (bdx, bdy - 1), (bdx, bdy + 1),
            )
        iid = cand_iids[ci_int]
        for dx, dy in offsets:
            if dx < -3 or dx > 3 or dy < -5 or dy > 5:
                continue
            sh_sc, sh_fg = _score_candidates_64(_shift_card(c64, dx, dy), bg_col, [iid], has_info=has_info)
            if sh_sc[0] > scores[ci_int]:
                scores[ci_int] = sh_sc[0]
                fg_sims[ci_int] = sh_fg[0]
                best_shifts[ci_int] = (dx, dy)

    return scores, fg_sims, best_shifts


def _format_top_candidates(
    scored_pairs: list[tuple[str, float]],
    icon_index: dict[str, dict[str, Any]],
    max_n: int = 5,
) -> list[dict[str, Any]]:
    """整理 Top 3-5 候选（确保包含第一名及第二名非同家族，不存中文名）。"""
    best_by_iid: dict[str, float] = {}
    for iid, sc in scored_pairs:
        if iid not in icon_index:
            continue
        fv = float(sc)
        if iid not in best_by_iid or fv > best_by_iid[iid]:
            best_by_iid[iid] = fv
    ordered = sorted(best_by_iid.items(), key=lambda kv: kv[1], reverse=True)
    if not ordered:
        return []
    out: list[dict[str, Any]] = []
    seen_iids: set[str] = set()
    first_base = str(icon_index[ordered[0][0]]["base_id"])
    # 1. 第一名必入
    iid0, sc0 = ordered[0]
    inf0 = icon_index[iid0]
    out.append(
        {
            "id": iid0,
            "base_id": first_base,
            "score": round(sc0, 4),
            "category": str(inf0.get("category_name") or ""),
        }
    )
    seen_iids.add(iid0)
    # 2. 第二名非同家族必入（若存在），便于用户直观对照区分
    for iid, sc in ordered[1:]:
        inf = icon_index[iid]
        if str(inf["base_id"]) != first_base:
            out.append(
                {
                    "id": iid,
                    "base_id": str(inf["base_id"]),
                    "score": round(sc, 4),
                    "category": str(inf.get("category_name") or ""),
                }
            )
            seen_iids.add(iid)
            break
    # 3. 按分数补齐至 max_n（同家族最多占 2 席，留空间给其他家族）
    fam_counts: dict[str, int] = Counter(x["base_id"] for x in out)
    for iid, sc in ordered[1:]:
        if len(out) >= max_n:
            break
        if iid in seen_iids:
            continue
        inf = icon_index[iid]
        bid = str(inf["base_id"])
        if fam_counts[bid] >= 2:
            continue
        out.append(
            {
                "id": iid,
                "base_id": bid,
                "score": round(sc, 4),
                "category": str(inf.get("category_name") or ""),
            }
        )
        seen_iids.add(iid)
        fam_counts[bid] += 1
    out.sort(key=lambda x: x["score"], reverse=True)
    return out[:max_n]


def match_single_card_detailed(
    c32: np.ndarray,
    q_vec: np.ndarray,
    sub_dark: np.ndarray,
    sub_gold: np.ndarray,
    sub_edge: np.ndarray,
    sub_rgb: np.ndarray,
    sub_alpha: np.ndarray,
    sub_global_ids: np.ndarray | None,
    all_rgb: np.ndarray,
    all_alpha: np.ndarray,
    family_map: dict[str, list[int]],
    ids: list[str],
    icon_index: dict[str, dict[str, Any]],
    top_k: int = 64,
    crop_img: Image.Image | None = None,
    *,
    enable_128: bool = True,
    trigger_128_score: float = TRIGGER_128_SCORE,
    trigger_128_gap: float = TRIGGER_128_GAP,
) -> dict[str, Any]:
    """
    两档精排匹配：
    - 常规路径：32 粗排 + 32/64 精排（高分且领先足够直接定案，不触发 128）
    - 兜底路径：当 64/32 最佳分 < 0.80 或与非同家族第二名差距 < 0.05 时，
      对 Top 3 家族代表形态做 128×128 五线索（含移位/缩放对齐）跨家族联合精排，
      先定家族、再定形态，彻底消除先锁错家族导致假阳性的病根。
    """
    has_info = _has_hover_info_badge(c32)

    q_edge = _grad_mag(c32.mean(axis=2))[_MASK]
    q_edge = q_edge - q_edge.mean()
    qen = np.linalg.norm(q_edge)
    qe_vec = (q_edge / qen).astype(np.float32) if qen > 1e-5 else np.zeros_like(q_edge, dtype=np.float32)

    s_rgb = np.maximum(sub_dark @ q_vec, sub_gold @ q_vec)
    s_edg = sub_edge @ qe_vec
    s_rough = 0.68 * s_rgb + 0.32 * s_edg

    k_fast = min(16, len(s_rough))
    top_local = np.argpartition(s_rough, -k_fast)[-k_fast:]
    refined = rerank_multicue(c32, sub_rgb[top_local], sub_alpha[top_local], has_info=has_info)
    best_i = int(np.argmax(refined))
    best_local = int(top_local[best_i])
    best_score = float(refined[best_i])

    # 若高分未达 0.82（或领先不足 0.06），扩充到完整 top_k=64，确保 Top 3 竞争家族全部入池
    if best_score < 0.82 and len(s_rough) > k_fast:
        k = min(top_k, len(s_rough))
        top_local = np.argpartition(s_rough, -k)[-k:]
        refined = rerank_multicue(c32, sub_rgb[top_local], sub_alpha[top_local], has_info=has_info)
        best_i = int(np.argmax(refined))
        best_local = int(top_local[best_i])
        best_score = float(refined[best_i])

    if best_score < 0.72 and len(top_local) > 0:
        t_rgb = sub_rgb[top_local]
        t_alpha = sub_alpha[top_local]
        for dx, dy in _SHIFT_32_EXT:
            sc_s = rerank_multicue(_shift_card(c32, dx, dy), t_rgb, t_alpha, has_info=has_info)
            better = sc_s > refined
            if np.any(better):
                refined = np.maximum(refined, sc_s)
            mi = int(np.argmax(sc_s))
            if float(sc_s[mi]) > best_score:
                best_score = float(sc_s[mi])
                best_local = int(top_local[mi])

    # 汇总 32 精排每个全局候选分数
    cand_score_map: dict[int, float] = {}
    for loc_idx, sc_val in zip(top_local, refined):
        g_cand = int(sub_global_ids[int(loc_idx)]) if sub_global_ids is not None else int(loc_idx)
        fv = float(sc_val)
        if g_cand not in cand_score_map or fv > cand_score_map[g_cand]:
            cand_score_map[g_cand] = fv

    best_global = int(sub_global_ids[best_local]) if sub_global_ids is not None else best_local
    best_base_id = str(icon_index[ids[best_global]]["base_id"])

    other_best = 0.0
    for g_cand, fv in cand_score_map.items():
        if str(icon_index[ids[g_cand]]["base_id"]) != best_base_id and fv > other_best:
            other_best = fv

    base_score = best_score
    fam_second = 0.0
    c64_cache: np.ndarray | None = None
    bg_col_cache: np.ndarray | None = None
    hi_promoted = False

    # 64×64 抗光柱常规精排（仅低分 <0.70 时跑）
    if crop_img is not None and best_score < 0.70 and len(top_local) > 0:
        try:
            c64 = np.asarray(
                crop_img.convert("RGB").resize((_SZ64, _SZ64), Image.Resampling.BILINEAR),
                dtype=np.float32,
            )
            bg_col = _estimate_col_bg_64(c64)
            c64_cache = c64
            bg_col_cache = bg_col
            order_ref = np.argsort(refined)[::-1][: min(16, len(top_local))]
            cand_locals = top_local[order_ref]
            cand_gids = [
                int(sub_global_ids[int(li)]) if sub_global_ids is not None else int(li)
                for li in cand_locals
            ]
            cand_iids = [ids[g] for g in cand_gids]
            hi_scores, hi_fgs, best_shifts = _score_candidates_64_shifted(
                c64, bg_col, cand_iids, has_info=has_info, top_n=10
            )
            for g_c, sc_c in zip(cand_gids, hi_scores):
                fv = float(sc_c)
                if fv > cand_score_map.get(g_c, -1.0):
                    cand_score_map[g_c] = fv

            hi_best_i = int(np.argmax(hi_scores))
            hi_best_gid = cand_gids[hi_best_i]
            hi_best_sc = float(hi_scores[hi_best_i])
            hi_fg_sim = float(hi_fgs[hi_best_i])
            hi_best_shift = best_shifts[hi_best_i]
            hi_base_id = str(icon_index[ids[hi_best_gid]]["base_id"])
            hi_other_best = 0.0
            for g_c, sc_c in zip(cand_gids, hi_scores):
                if str(icon_index[ids[g_c]]["base_id"]) != hi_base_id:
                    fv = float(sc_c)
                    if fv > hi_other_best:
                        hi_other_best = fv

            margin_hi = hi_best_sc - hi_other_best
            if (
                (hi_best_sc >= 0.48 and margin_hi >= 0.14 and hi_fg_sim >= 0.62)
                or (hi_best_sc >= 0.65 and margin_hi >= 0.10 and hi_fg_sim >= 0.58)
            ):
                hi_promoted = True
                fam_gids = family_map.get(hi_base_id)
                if fam_gids and len(fam_gids) > 1:
                    fam_iids = [ids[g] for g in fam_gids]
                    bdx, bdy = hi_best_shift
                    probe_shifts = [(bdx, bdy)]
                    for dx, dy in ((bdx - 1, bdy), (bdx + 1, bdy), (bdx, bdy - 1), (bdx, bdy + 1)):
                        if -3 <= dx <= 3 and -5 <= dy <= 5:
                            probe_shifts.append((dx, dy))
                    fam_sc64 = np.full(len(fam_iids), -1.0, dtype=np.float32)
                    for dx, dy in probe_shifts:
                        sh_f, _ = _score_candidates_64(_shift_card(c64, dx, dy), bg_col, fam_iids, has_info=has_info)
                        fam_sc64 = np.maximum(fam_sc64, sh_f)
                    f_ord = np.argsort(fam_sc64)[::-1]
                    hi_best_gid = int(fam_gids[int(f_ord[0])])
                    hi_best_sc = float(fam_sc64[int(f_ord[0])])
                    hi_fam_sec = float(fam_sc64[int(f_ord[1])]) if len(f_ord) > 1 else 0.0
                    hi_base_sc = hi_best_sc
                    for idx_f, fgid in enumerate(fam_gids):
                        if ids[fgid] == hi_base_id:
                            hi_base_sc = float(fam_sc64[idx_f])
                            break
                    fam_second = hi_fam_sec
                    base_score = hi_base_sc
                best_global = hi_best_gid
                best_base_id = hi_base_id
                best_score = max(best_score, min(0.92, hi_best_sc + min(0.24, margin_hi * 0.65)))
                other_best = min(other_best, hi_other_best)
        except Exception:
            pass

    # ==================== 128×128 跨家族精排兜底（不先锁家族！） ====================
    used_128 = False
    need_128 = (
        enable_128
        and crop_img is not None
        and len(cand_score_map) > 0
        and (best_score < trigger_128_score or (best_score - other_best) < trigger_128_gap)
    )
    if need_128:
        try:
            # 1. 按家族分组，选出 32/64 得分最高的前 3 个不同家族
            fam_best_64: dict[str, float] = {}
            for g_c, fv in cand_score_map.items():
                bid = str(icon_index[ids[g_c]]["base_id"])
                if bid not in fam_best_64 or fv > fam_best_64[bid]:
                    fam_best_64[bid] = fv
            top3_fams = [
                bid for bid, _ in sorted(fam_best_64.items(), key=lambda kv: kv[1], reverse=True)[:3]
            ]

            # 2. 收集 Top 3 家族的全部代表形态（每家族原色+焕新+进化，按粗排靠前，最多 5 个/家族）
            id_to_gid_local: dict[str, int] = {}
            cand_iids_128: list[str] = []
            fallback_64: dict[str, float] = {}
            seen_128: set[str] = set()
            for bid in top3_fams:
                fgids = family_map.get(bid) or []
                # 家族内按 32 粗排/精排分数排序，同时保底纳入原色
                fgids_sorted = sorted(
                    fgids,
                    key=lambda g: (1 if ids[g] == bid else 0, cand_score_map.get(g, -1.0)),
                    reverse=True,
                )
                # 优先取粗排得分高的形态，再补原色
                fgids_by_sc = sorted(fgids, key=lambda g: cand_score_map.get(g, -1.0), reverse=True)
                picked_f: list[int] = []
                for g in fgids_by_sc[:5]:
                    picked_f.append(g)
                for g in fgids_sorted:
                    if ids[g] == bid and g not in picked_f:
                        picked_f.append(g)
                for g in picked_f:
                    iid_g = ids[g]
                    if iid_g not in seen_128:
                        seen_128.add(iid_g)
                        cand_iids_128.append(iid_g)
                        id_to_gid_local[iid_g] = g
                        fallback_64[iid_g] = cand_score_map.get(g, 0.0)

            sc128_map = _score_candidates_128_aligned(
                crop_img, cand_iids_128, has_info=has_info, fallback_scores=fallback_64
            )
            if sc128_map:
                used_128 = True
                # 3. 先由 128 分定家族（跨 3 个家族公平竞争）
                fam_top128: dict[str, tuple[str, float]] = {}
                for iid_c, sc_c in sc128_map.items():
                    bid_c = str(icon_index[iid_c]["base_id"])
                    if bid_c not in fam_top128 or sc_c > fam_top128[bid_c][1]:
                        fam_top128[bid_c] = (iid_c, float(sc_c))
                ranked_fams = sorted(fam_top128.items(), key=lambda kv: kv[1][1], reverse=True)
                win_bid, (win_iid, win_sc128) = ranked_fams[0]
                sec_fam_sc128 = ranked_fams[1][1][1] if len(ranked_fams) > 1 else 0.0

                # 4. 在获胜家族内定形态（计算 base_score 与 fam_second）
                win_fam_items = sorted(
                    [(iid_c, float(sc_c)) for iid_c, sc_c in sc128_map.items() if str(icon_index[iid_c]["base_id"]) == win_bid],
                    key=lambda kv: kv[1],
                    reverse=True,
                )
                best_iid_128 = win_fam_items[0][0]
                best_sc_128 = win_fam_items[0][1]
                fam_sec_128 = win_fam_items[1][1] if len(win_fam_items) > 1 else 0.0
                base_sc_128 = best_sc_128
                for iid_c, sc_c in win_fam_items:
                    if iid_c == win_bid:
                        base_sc_128 = sc_c
                        break

                best_global = id_to_gid_local[best_iid_128]
                best_base_id = win_bid
                # 与现有标尺对齐：128 五线索分直接作为裁决分（含真实非同家族 sec_fam_sc128 差距）
                best_score = best_sc_128
                other_best = sec_fam_sc128
                base_score = base_sc_128
                fam_second = fam_sec_128

                scored_pairs_out = [(iid_c, float(sc_c)) for iid_c, sc_c in sc128_map.items()]
                return {
                    "best_global": best_global,
                    "best_score": float(best_score),
                    "base_score": float(base_score),
                    "fam_second": float(fam_second),
                    "other_best": float(other_best),
                    "used_128": True,
                    "candidates": _format_top_candidates(scored_pairs_out, icon_index, max_n=5),
                }
        except Exception as exc:
            logger.warning("128px cross-family rerank error (%s); keeping 64px result", exc)

    # 常规高分路径：同家族全部形态精排（原色 + 焕新 + 进化 1~3）
    if not hi_promoted and best_score >= 0.54:
        fam_gids = family_map.get(best_base_id)
        if fam_gids and len(fam_gids) > 1:
            fam_arr = np.array(fam_gids, dtype=np.int64)
            fam_scores = rerank_multicue(c32, all_rgb[fam_arr], all_alpha[fam_arr], has_info=has_info)
            if float(fam_scores.max()) < 0.80:
                for dx, dy in ((-1, 0), (1, 0), (0, -1), (0, 1)):
                    fam_scores = np.maximum(
                        fam_scores,
                        rerank_multicue(_shift_card(c32, dx, dy), all_rgb[fam_arr], all_alpha[fam_arr], has_info=has_info),
                    )
            order = np.argsort(fam_scores)[::-1]
            fi = int(order[0])
            top_fam_sc = float(fam_scores[fi])
            fam_second = float(fam_scores[order[1]]) if len(order) > 1 else 0.0
            for idx_in_fam, gid in enumerate(fam_gids):
                if ids[gid] == best_base_id:
                    base_score = float(fam_scores[idx_in_fam])
                    break
            if crop_img is not None and ((top_fam_sc - fam_second) < 0.045 or top_fam_sc < 0.84):
                try:
                    c64_f = c64_cache
                    bg_f = bg_col_cache
                    if c64_f is None or bg_f is None:
                        c64_f = np.asarray(
                            crop_img.convert("RGB").resize((_SZ64, _SZ64), Image.Resampling.BILINEAR),
                            dtype=np.float32,
                        )
                        bg_f = _estimate_col_bg_64(c64_f)
                    fam_iids = [ids[g] for g in fam_gids]
                    f64, _ = _score_candidates_64(c64_f, bg_f, fam_iids, has_info=has_info)
                    if float(f64.max()) < 0.82:
                        for dx, dy in ((-2, 0), (2, 0), (0, -2), (0, 2), (-1, 0), (1, 0), (0, -1), (0, 1)):
                            sh_f64, _ = _score_candidates_64(_shift_card(c64_f, dx, dy), bg_f, fam_iids, has_info=has_info)
                            f64 = np.maximum(f64, sh_f64)
                    f64_ord = np.argsort(f64)[::-1]
                    f64_top = float(f64[int(f64_ord[0])])
                    f64_sec = float(f64[int(f64_ord[1])]) if len(f64_ord) > 1 else 0.0
                    f64_base = f64_top
                    for idx_in_fam, gid in enumerate(fam_gids):
                        if ids[gid] == best_base_id:
                            f64_base = float(f64[idx_in_fam])
                            break
                    if f64_top >= 0.56 and (f64_top - f64_sec) >= 0.015:
                        fi = int(f64_ord[0])
                        top_fam_sc = max(top_fam_sc, f64_top)
                        fam_second = f64_sec
                        base_score = f64_base
                except Exception:
                    pass
            if top_fam_sc >= best_score - 0.015:
                best_global = int(fam_arr[fi])
                best_score = max(best_score, top_fam_sc)
            for idx_in_fam, gid in enumerate(fam_gids):
                cand_score_map[gid] = max(cand_score_map.get(gid, -1.0), float(fam_scores[idx_in_fam]))

    cand_score_map[best_global] = max(cand_score_map.get(best_global, -1.0), float(best_score))
    scored_pairs_out = [(ids[g], sc) for g, sc in cand_score_map.items()]
    return {
        "best_global": best_global,
        "best_score": float(best_score),
        "base_score": float(base_score),
        "fam_second": float(fam_second),
        "other_best": float(other_best),
        "used_128": used_128,
        "candidates": _format_top_candidates(scored_pairs_out, icon_index, max_n=5),
    }


def match_single_card_presliced(
    c32: np.ndarray,
    q_vec: np.ndarray,
    sub_dark: np.ndarray,
    sub_gold: np.ndarray,
    sub_edge: np.ndarray,
    sub_rgb: np.ndarray,
    sub_alpha: np.ndarray,
    sub_global_ids: np.ndarray | None,
    all_rgb: np.ndarray,
    all_alpha: np.ndarray,
    family_map: dict[str, list[int]],
    ids: list[str],
    icon_index: dict[str, dict[str, Any]],
    top_k: int = 64,
    crop_img: Image.Image | None = None,
) -> tuple[int, float, float, float, float]:
    """兼容旧签名的包装函数，内部走两档精排 match_single_card_detailed。"""
    res = match_single_card_detailed(
        c32, q_vec, sub_dark, sub_gold, sub_edge, sub_rgb, sub_alpha, sub_global_ids,
        all_rgb, all_alpha, family_map, ids, icon_index, top_k=top_k, crop_img=crop_img,
    )
    return (
        res["best_global"],
        res["best_score"],
        res["base_score"],
        res["fam_second"],
        res["other_best"],
    )


def _visual_vote_category_from_crops(
    crops: list[Image.Image],
    ids: list[str],
    icon_index: dict[str, dict[str, Any]],
    f_dark: np.ndarray,
    f_gold: np.ndarray,
    f_edge: np.ndarray,
    all_rgb: np.ndarray,
    all_alpha: np.ndarray,
    family_map: dict[str, list[int]],
    sub_indices: np.ndarray | None = None,
    max_cards: int = 9,
) -> tuple[str | None, float, float]:
    """对卡片列表做全库/饰品库视觉置信度加权投票，返回 (最佳分类, 投票占比, 均分)。"""
    if not crops:
        return None, 0.0, 0.0
    if sub_indices is not None and len(sub_indices) > 0:
        s_dark = f_dark[sub_indices]
        s_gold = f_gold[sub_indices]
        s_edge = f_edge[sub_indices]
        s_rgb = all_rgb[sub_indices]
        s_alpha = all_alpha[sub_indices]
        s_gids = sub_indices
    else:
        s_dark, s_gold, s_edge, s_rgb, s_alpha, s_gids = f_dark, f_gold, f_edge, all_rgb, all_alpha, None

    votes: dict[str, list[float]] = {}
    total_voted = 0
    for crop in crops[:max_cards]:
        c32 = card_to_32(crop)
        qv = c32[_MASK_3]
        qv = qv - qv.mean()
        qvn = np.linalg.norm(qv)
        qv = (qv / qvn).astype(np.float32) if qvn > 1e-5 else np.zeros_like(qv, dtype=np.float32)
        gidx, sc, _, _, _ = match_single_card_presliced(
            c32, qv, s_dark, s_gold, s_edge, s_rgb, s_alpha, s_gids,
            all_rgb, all_alpha, family_map, ids, icon_index, top_k=120,
        )
        if sc >= 0.60:
            cname = icon_index[ids[gidx]]["category_name"]
            votes.setdefault(cname, []).append(float(sc))
            total_voted += 1
    if not votes or total_voted == 0:
        return None, 0.0, 0.0
    best_cat, best_scores = max(votes.items(), key=lambda kv: sum(s * s for s in kv[1]))
    ratio = len(best_scores) / float(max(1, min(len(crops), max_cards)))
    avg_sc = float(sum(best_scores) / len(best_scores))
    return best_cat, ratio, avg_sc


def detect_folder_true_category(
    imgs: list[Path],
    folder_name: str,
    col_spans: list[tuple[int, int]] | None,
    ids: list[str],
    icon_index: dict[str, dict[str, Any]],
    f_dark: np.ndarray,
    f_gold: np.ndarray,
    f_edge: np.ndarray,
    all_rgb: np.ndarray,
    all_alpha: np.ndarray,
    family_map: dict[str, list[int]],
    cat_masks_np: dict[str, np.ndarray],
    force_visual: bool = False,
) -> str | None:
    """基于精确列对齐与 score^2 置信度加权投票，智能辨别饰品子区或错录文件夹的真实游戏部位。"""
    if not imgs:
        return None
    if not force_visual:
        # 若文件夹本身已经是带精确子区名的格式（如「饰品_胸饰」「饰品_幻形饰物」），0ms 直连无需投票！
        if folder_name.startswith("饰品_"):
            mapped = "饰品/" + folder_name.split("_", 1)[1]
            if mapped in cat_masks_np:
                return mapped
        is_acc = folder_name.startswith("饰品")
        if not is_acc and folder_name in cat_masks_np:
            return folder_name
    else:
        is_acc = folder_name.startswith("饰品")

    sample_pages = [imgs[0]]
    if len(imgs) >= 3:
        sample_pages.append(imgs[len(imgs) // 2])
    if len(imgs) >= 2:
        sample_pages.append(imgs[-1])

    acc_idx = cat_masks_np.get("饰品")
    if is_acc and acc_idx is not None:
        s_dark = f_dark[acc_idx]
        s_gold = f_gold[acc_idx]
        s_edge = f_edge[acc_idx]
        s_rgb = all_rgb[acc_idx]
        s_alpha = all_alpha[acc_idx]
        s_gids = acc_idx
    else:
        s_dark, s_gold, s_edge, s_rgb, s_alpha, s_gids = f_dark, f_gold, f_edge, all_rgb, all_alpha, None

    weighted_votes: dict[str, float] = {}
    for p in sample_pages:
        with Image.open(p) as im:
            cards = slice_cards_from_page(im, col_spans=col_spans, is_only_page=(len(imgs) == 1))
        for crop in cards[:9]:
            c32 = card_to_32(crop)
            qv = c32[_MASK_3]
            qv = qv - qv.mean()
            qvn = np.linalg.norm(qv)
            qv = (qv / qvn).astype(np.float32) if qvn > 1e-5 else np.zeros_like(qv, dtype=np.float32)
            gidx, sc, _, _, _ = match_single_card_presliced(
                c32, qv, s_dark, s_gold, s_edge, s_rgb, s_alpha, s_gids,
                all_rgb, all_alpha, family_map, ids, icon_index, top_k=120,
            )
            if sc >= 0.60:
                cname = icon_index[ids[gidx]]["category_name"]
                weighted_votes[cname] = weighted_votes.get(cname, 0.0) + (sc * sc)

    if weighted_votes:
        return max(weighted_votes.items(), key=lambda kv: kv[1])[0]
    return folder_name if folder_name in cat_masks_np else None


def _should_accept_variant(
    matched_iid: str,
    base_id: str,
    best_score: float,
    base_sc: float,
    fam_sec: float,
    variant_threshold: float,
) -> bool:
    """
    严格的同家族变体判定（防浅色半透明件误判进化，同时不误杀真焕新）：
    即使绝对分 >= 0.70，若与原色几乎打平（如 0.8369 vs 0.8320，差值 0.0049），也保守归为原色，
    必须对原色与家族次优项均有可信领先优势才采纳焕新/进化。
    """
    if matched_iid == base_id:
        return False
    margin_base = best_score - base_sc
    margin_sec = best_score - fam_sec
    return (
        (best_score >= variant_threshold and margin_base >= 0.015 and margin_sec >= 0.004)
        or (best_score >= 0.88 and margin_base >= 0.010 and margin_sec >= 0.003)
        or (margin_base >= 0.032 and margin_sec >= 0.012)
    )


def _reconcile_wardrobe_invariants(
    account_items: dict[str, dict[str, Any]],
    clothes_by_id: dict[str, dict[str, Any]],
    matched_icon_ids: set[str],
) -> None:
    """
    基于《无限暖暖》游戏固有规则的零硬编码后处理校验：
    1. 原件铁律：任何已拥有焕新/进化的部件，必定同时拥有原色（base_id 恒在 owned_icon_ids 中），
       彻底杜绝「已焕新/已进化 但 原色未拥有」的荒谬状态；
    2. 整套进化一致铁律：游戏中套装进化按整套解锁（不能未集齐就进化，也不会只进化 1~2 个小部件），
       对 >=3 件的套装按全套部件多数共识（>=55% 且至少 2 件）统一裁定真实进化阶段，
       同时消除淡色小饰品的误判进化与个别部件的漏判进化。
    """
    suits_by_id: dict[str, dict[str, Any]] = {}
    if SUITS_JSON.exists():
        try:
            for s in json.loads(SUITS_JSON.read_text(encoding="utf-8")):
                suits_by_id[str(s["id"])] = s
        except Exception:
            pass

    # 1. 套装级整套进化多数共识裁定
    by_suit: dict[str, list[dict[str, Any]]] = {}
    for entry in account_items.values():
        so = entry.get("suit")
        if so and so.get("id") is not None:
            by_suit.setdefault(str(so["id"]), []).append(entry)

    for sid, items in by_suit.items():
        sinfo = suits_by_id.get(sid)
        total_pieces = len(sinfo.get("piece_ids", [])) if sinfo else len(items)
        if total_pieces < 3:
            continue

        owned_cnt = len(items)
        evos = [int(x.get("evolution_stage", 0) or 0) for x in items]
        if max(evos) == 0:
            continue

        # 未集齐超过 70% 的套装在游戏规则下不可能触发整套进化（如 5/10、5/8）
        if owned_cnt < max(2, int(total_pieces * 0.70)):
            consensus_evo = 0
        else:
            consensus_evo = 0
            for stage in (3, 2, 1):
                hits = sum(1 for e in evos if e >= stage)
                if hits >= 2 and (hits / float(owned_cnt)) >= 0.55:
                    consensus_evo = stage
                    break

        for entry in items:
            base_cloth = clothes_by_id.get(entry["id"])
            if not base_cloth:
                continue
            max_st = max((int(ev.get("stage", 0) or 0) for ev in base_cloth.get("evolutions", [])), default=0)
            entry["evolution_stage"] = min(consensus_evo, max_st)

    # 2. 按裁定结果规范化每件服装的 owned_icon_ids 与 matched_variants（强制原色必存在）
    for base_id, entry in account_items.items():
        base_cloth = clothes_by_id.get(base_id)
        if not base_cloth:
            continue
        clean_ids: list[str] = [str(base_id)]
        clean_vars: list[str] = [base_cloth["name"]]
        matched_icon_ids.add(str(base_id))

        if entry.get("glowed_up") and base_cloth.get("glow_up"):
            gu = base_cloth["glow_up"]
            gid = str(gu.get("id", ""))
            if gid:
                clean_ids.append(gid)
                matched_icon_ids.add(gid)
            gname = gu.get("name", "")
            if gname and gname not in clean_vars:
                clean_vars.append(gname)

        evo_st = int(entry.get("evolution_stage", 0) or 0)
        if evo_st > 0:
            for ev in sorted(base_cloth.get("evolutions", []), key=lambda x: int(x.get("stage", 0) or 0)):
                st = int(ev.get("stage", 0) or 0)
                if 0 < st <= evo_st:
                    ev_id = str(ev.get("id", ""))
                    if ev_id and ev_id not in clean_ids:
                        clean_ids.append(ev_id)
                        matched_icon_ids.add(ev_id)
                    ev_name = ev.get("name", "")
                    if ev_name and ev_name not in clean_vars:
                        clean_vars.append(ev_name)

        entry["owned_icon_ids"] = clean_ids
        entry["matched_variants"] = clean_vars


def _load_existing_wardrobe(path: Path) -> tuple[dict[str, dict[str, Any]], set[str]]:
    """读取现有衣柜 JSON（只增不减合并基底），返回 (base_id -> item_copy, owned_icon_ids)。
    若主文件损坏则尝试从 .bak 恢复；仍失败则抛出 CorruptDataError 中止写入，绝不以空衣柜覆盖历史。
    """
    from .io_utils import CorruptDataError, load_json_with_backup

    items: dict[str, dict[str, Any]] = {}
    owned_icons: set[str] = set()
    prev_data, status = load_json_with_backup(path)
    if status == "missing":
        return items, owned_icons
    if status == "corrupt" or not isinstance(prev_data, dict):
        raise CorruptDataError(path, f"Wardrobe file is corrupt and cannot be recovered: {path.name}")
    for item in prev_data.get("wardrobe", []):
        if not isinstance(item, dict) or not item.get("id"):
            continue
        bid = str(item["id"])
        items[bid] = json.loads(json.dumps(item, ensure_ascii=False))
        owned_icons.add(bid)
        for oid in item.get("owned_icon_ids", []):
            owned_icons.add(str(oid))
    return items, owned_icons


def _augment_unmatched_candidates_cross_cat(
    base_candidates: list[dict[str, Any]],
    c32: np.ndarray,
    qv: np.ndarray,
    f_dark: np.ndarray,
    f_gold: np.ndarray,
    f_edge: np.ndarray,
    all_rgb: np.ndarray,
    all_alpha: np.ndarray,
    family_map: dict[str, list[int]],
    ids: list[str],
    icon_index: dict[str, dict[str, Any]],
    current_cat: str,
    crop_img: Image.Image | None = None,
    max_n: int = 5,
) -> list[dict[str, Any]]:
    """仅用于未匹配卡片的候选列表补充：允许出现跨区参考候选并明确标明 category，绝不自动进收集。"""
    out = list(base_candidates or [])
    if not current_cat:
        return out[:max_n]
    top_sc = float(out[0]["score"]) if out else 0.0
    if top_sc >= 0.72 and len(out) >= 3:
        return out[:max_n]
    try:
        fb = match_single_card_detailed(
            c32, qv, f_dark, f_gold, f_edge, all_rgb, all_alpha, None,
            all_rgb, all_alpha, family_map, ids, icon_index,
            top_k=48, crop_img=crop_img, enable_128=False,
        )
        seen_ids = {str(x["id"]) for x in out}
        added_cross = 0
        for cand in fb.get("candidates") or []:
            cid_c = str(cand["id"])
            cat_c = str(cand.get("category") or "")
            if cid_c in seen_ids or cat_c == current_cat:
                continue
            if float(cand.get("score") or 0.0) >= max(0.55, top_sc - 0.02):
                out.append(cand)
                seen_ids.add(cid_c)
                added_cross += 1
                if added_cross >= 2:
                    break
        out.sort(key=lambda x: float(x.get("score") or 0.0), reverse=True)
    except Exception:
        pass
    return out[:max_n]


def _load_existing_unmatched_with_vecs(
    unmatched_json: Path, unmatched_dir: Path
) -> tuple[list[dict[str, Any]], list[np.ndarray]]:
    """读取已有未匹配记录并提取历史裁剪图特征向量，确保单区重录/更新录入不重复叠加同一张卡。"""
    records: list[dict[str, Any]] = []
    vecs: list[np.ndarray] = []
    if not unmatched_json.is_file():
        return records, vecs
    try:
        old_um = json.loads(unmatched_json.read_text(encoding="utf-8"))
        raw_items = old_um.get("items", []) if isinstance(old_um, dict) else []
    except Exception:
        raw_items = []
    from .io_utils import safe_child_file

    for it in raw_items:
        if not isinstance(it, dict):
            continue
        records.append(it)
        fn = str(it.get("file") or "")
        if fn and unmatched_dir.is_dir():
            fp = safe_child_file(unmatched_dir, fn)
            if fp and fp.is_file():
                try:
                    with Image.open(fp) as im:
                        c32 = card_to_32(im.convert("RGB"))
                    v = c32[_MASK_3]
                    v = v - v.mean()
                    vn = float(np.linalg.norm(v))
                    if vn > 1e-5:
                        vecs.append((v / vn).astype(np.float32))
                except Exception:
                    pass
    return records, vecs


def _is_duplicate_unmatched(
    urec: dict[str, Any],
    existing_records: list[dict[str, Any]],
    existing_vecs: list[np.ndarray],
) -> bool:
    qv = urec.get("q_vec")
    if existing_vecs:
        exp_dim = int(existing_vecs[0].shape[0])
        if qv is None or getattr(qv, "shape", ()) != (exp_dim,):
            crop = urec.get("crop")
            if crop is not None:
                try:
                    c32 = card_to_32(crop.convert("RGB"))
                    v = c32[_MASK_3]
                    v = v - v.mean()
                    vn = float(np.linalg.norm(v))
                    qv = (v / vn).astype(np.float32) if vn > 1e-5 else None
                except Exception:
                    qv = None
            else:
                qv = None
    if qv is not None and existing_vecs:
        sims = np.asarray(existing_vecs) @ qv
        max_sim = float(sims.max())
        if max_sim >= 0.92:
            return True
        # 候选同 ID + 裁剪较高相似（>=0.86）亦视为同卡，防微弱帧抖动叠加重复条
        bg_id = str(urec.get("best_guess_id") or "")
        if bg_id and max_sim >= 0.86:
            best_idx = int(np.argmax(sims))
            if best_idx < len(existing_records) and str(existing_records[best_idx].get("best_guess_id") or "") == bg_id:
                return True
    return False


def _extract_match_tuple(item: Any) -> tuple[str, float, bool, dict[str, Any] | None]:
    if isinstance(item, dict):
        return (
            str(item["iid"]),
            float(item["score"]),
            bool(item["accept_variant"]),
            item,
        )
    if len(item) >= 4:
        return str(item[0]), float(item[1]), bool(item[2]), item[3]
    return str(item[0]), float(item[1]), bool(item[2]), None


def _apply_post_gates_and_merge(
    folder_results: list[dict[str, Any]],
    account_items: dict[str, dict[str, Any]],
    matched_icon_ids: set[str],
    clothes_by_id: dict[str, dict[str, Any]],
    icon_index: dict[str, dict[str, Any]],
    overrides_path: Path,
    existing_base_ids: frozenset[str] | set[str],
    *,
    orphan_threshold: float = ORPHAN_VARIANT_THRESHOLD,
    override_threshold: float = MANUAL_OVERRIDE_THRESHOLD,
) -> tuple[int, int, list[dict[str, Any]]]:
    """
    统一后置安全闸门（跨屏累计原件集合 + §4 孤儿闸 + §5 手动修正记忆闸）：
    返回 (total_cards_scanned, raw_matches_cnt, raw_unmatched_all)
    """
    override_data = load_manual_overrides(overrides_path)
    override_entries = list(override_data.get("entries") or [])

    # 第一遍：收集本次全部待审匹配，跨屏累计本次直接认到的原件集合 session_base_ids 与变体集合
    total_cards_scanned = 0
    raw_unmatched_all: list[dict[str, Any]] = []
    staged: list[tuple[str, float, bool, dict[str, Any] | None]] = []
    session_base_ids: set[str] = set()
    session_variant_bases: set[str] = set()

    for fres in folder_results:
        total_cards_scanned += int(fres.get("scanned") or 0)
        raw_unmatched_all.extend(fres.get("unmatched") or [])
        for m_item in fres.get("matches") or []:
            matched_iid, best_score, accept_variant, meta = _extract_match_tuple(m_item)
            inf = icon_index.get(matched_iid)
            if not inf:
                continue
            bid = str(inf["base_id"])
            chosen_iid = matched_iid if accept_variant else bid
            if chosen_iid == bid:
                session_base_ids.add(bid)
            else:
                session_variant_bases.add(bid)
            staged.append((matched_iid, best_score, accept_variant, meta))

    paired_base_ids = session_base_ids & session_variant_bases
    raw_matches_cnt = 0

    def _demote_to_unmatched(
        matched_iid: str, best_score: float, reason: str, meta: dict[str, Any] | None
    ) -> None:
        if not meta or meta.get("crop") is None:
            return
        inf = icon_index[matched_iid]
        cands = list(meta.get("candidates") or [])
        if not cands:
            cands = [
                {
                    "id": matched_iid,
                    "base_id": str(inf["base_id"]),
                    "score": round(best_score, 4),
                    "category": str(inf.get("category_name") or ""),
                }
            ]
        raw_unmatched_all.append(
            {
                "crop": meta["crop"],
                "q_vec": meta.get("q_vec"),
                "source_folder": meta.get("source_folder", ""),
                "detected_category": meta.get("detected_category", str(inf.get("category_name") or "")),
                "source_page": meta.get("source_page", ""),
                "reason": reason,
                "candidates": cands[:5],
                "best_guess_id": matched_iid,
                "best_guess_category": str(inf.get("category_name") or ""),
                "best_score": round(best_score, 4),
            }
        )

    # 第二遍：逐条过孤儿闸与手动修正记忆闸
    released_bases: set[tuple[str, bool, int]] = set()
    for matched_iid, best_score, accept_variant, meta in staged:
        info = icon_index[matched_iid]
        base_id = str(info["base_id"])
        base_cloth = clothes_by_id.get(base_id)
        if not base_cloth:
            continue
        chosen_iid = matched_iid if accept_variant else base_id
        is_variant = chosen_iid != base_id
        is_glow = bool(accept_variant and info.get("glow_up"))
        evo_stage = int(info.get("evolution_stage", 0) or 0) if accept_variant else 0

        # §4 孤儿闸（焕新与进化同等，原件既不在已有衣柜、本次跨屏也未认到原件卡）
        if is_variant and base_id not in existing_base_ids and base_id not in session_base_ids:
            if best_score < orphan_threshold:
                logger.info(
                    "orphan_variant blocked: base=%s form=%s score=%.4f (<%.2f)",
                    base_id, chosen_iid, best_score, orphan_threshold,
                )
                _demote_to_unmatched(matched_iid, best_score, "orphan_variant", meta)
                continue
            logger.info(
                "orphan_variant_high_score_accepted: base=%s form=%s score=%.4f (>=%.2f)",
                base_id, chosen_iid, best_score, orphan_threshold,
            )

        # §5 手动修正记忆闸（待确认名单，绝非死黑名单）
        hit_ov = match_override_entry(override_entries, base_id, is_glow=is_glow, evo_stage=evo_stage)
        if hit_ov is not None:
            is_paired = base_id in paired_base_ids
            if best_score >= override_threshold or is_paired:
                logger.info(
                    "manual_override released on accept: base=%s form=%s score=%.4f paired=%s",
                    base_id, chosen_iid, best_score, is_paired,
                )
                released_bases.add((base_id, is_glow, evo_stage))
            else:
                logger.info(
                    "manual_override held to unmatched: base=%s form=%s scope=%s score=%.4f",
                    base_id, chosen_iid, hit_ov.get("scope"), best_score,
                )
                _demote_to_unmatched(matched_iid, best_score, "manually_removed", meta)
                continue

        raw_matches_cnt += 1
        matched_icon_ids.add(chosen_iid)
        entry = account_items.setdefault(
            base_id,
            {
                "id": base_id,
                "name": base_cloth["name"],
                "category_id": base_cloth["category_id"],
                "category_name": base_cloth["category_name"],
                "rarity": base_cloth.get("version"),
                "suit": base_cloth.get("suit"),
                "tag_ids": base_cloth.get("tag_ids", []),
                "owned": True,
                "glowed_up": False,
                "evolution_stage": 0,
                "owned_icon_ids": [],
                "matched_variants": [],
                "max_score": 0.0,
                "dyeable": base_cloth.get("dyeable", False),
                "dye_palettes": base_cloth.get("dye_palettes"),
            },
        )
        entry["max_score"] = max(float(entry.get("max_score") or 0.0), round(best_score, 4))
        if chosen_iid not in entry["owned_icon_ids"]:
            entry["owned_icon_ids"].append(chosen_iid)
        if accept_variant:
            if is_glow:
                entry["glowed_up"] = True
            if evo_stage > int(entry.get("evolution_stage", 0) or 0):
                entry["evolution_stage"] = evo_stage
            if info["variant_name"] not in entry["matched_variants"]:
                entry["matched_variants"].append(info["variant_name"])
        else:
            if base_cloth["name"] not in entry["matched_variants"]:
                entry["matched_variants"].append(base_cloth["name"])

    for r_bid, r_glow, r_evo in released_bases:
        release_override_on_accept(overrides_path, r_bid, glowed_up=r_glow, evolution_stage=r_evo)

    return total_cards_scanned, raw_matches_cnt, raw_unmatched_all


def _write_unmatched_records(
    ap: Any,
    session_name: str,
    raw_unmatched_all: list[dict[str, Any]],
    matched_icon_ids: set[str],
    icon_index: dict[str, dict[str, Any]],
    *,
    preserve_existing: bool = True,
) -> list[dict[str, Any]]:
    """去重落盘未匹配记录（跨会话加载旧裁剪图特征向量去重；带 reason 与 candidates，不存中文名）。"""
    import re as _re_uid

    ap.unmatched_dir.mkdir(parents=True, exist_ok=True)
    if preserve_existing:
        unmatched_records, unmatched_vecs = _load_existing_unmatched_with_vecs(ap.unmatched_json, ap.unmatched_dir)
    else:
        unmatched_records, unmatched_vecs = [], []

    max_uid = 0
    for it in unmatched_records:
        m = _re_uid.search(r"(\d+)$", str(it.get("id") or ""))
        if m:
            max_uid = max(max_uid, int(m.group(1)))
    if ap.unmatched_dir.is_dir():
        for fp in ap.unmatched_dir.iterdir():
            if fp.is_file():
                m = _re_uid.match(r"^unmatched_(\d+)\.", fp.name)
                if m:
                    max_uid = max(max_uid, int(m.group(1)))
    next_uid = max_uid + 1

    for urec in raw_unmatched_all:
        reason = str(urec.get("reason") or "low_score")
        bg_id = str(urec.get("best_guess_id") or "")
        bg_sc = float(urec.get("best_score") or 0.0)
        # 仅当低分淡入残影且该形态已清晰入库时剔除；被闸门明确拦截（ambiguous/orphan_variant/manually_removed）必须保留！
        if reason == "low_score" and bg_id in matched_icon_ids and bg_sc >= 0.56:
            continue
        if _is_duplicate_unmatched(urec, unmatched_records, unmatched_vecs):
            continue
        qv = urec.get("q_vec")
        if qv is not None:
            unmatched_vecs.append(qv)
        uid = next_uid
        next_uid += 1
        fname = f"unmatched_{uid:04d}.png"
        urec["crop"].save(ap.unmatched_dir / fname, format="PNG", compress_level=1)
        cands_clean: list[dict[str, Any]] = []
        for c in (urec.get("candidates") or [])[:5]:
            if isinstance(c, dict) and c.get("id"):
                cid_c = str(c["id"])
                inf_c = icon_index.get(cid_c) or {}
                cands_clean.append(
                    {
                        "id": cid_c,
                        "base_id": str(c.get("base_id") or inf_c.get("base_id") or cid_c),
                        "score": round(float(c.get("score") or 0.0), 4),
                        "category": str(c.get("category") or inf_c.get("category_name") or ""),
                    }
                )
        if not cands_clean and bg_id:
            inf_b = icon_index.get(bg_id) or {}
            cands_clean.append(
                {
                    "id": bg_id,
                    "base_id": str(inf_b.get("base_id") or bg_id),
                    "score": round(bg_sc, 4),
                    "category": str(urec.get("best_guess_category") or inf_b.get("category_name") or ""),
                }
            )
        unmatched_records.append(
            {
                "id": f"UNMATCHED_{uid:04d}",
                "file": fname,
                "source_folder": str(urec.get("source_folder") or ""),
                "detected_category": str(urec.get("detected_category") or ""),
                "source_page": str(urec.get("source_page") or ""),
                "reason": reason,
                "candidates": cands_clean,
                "best_guess_id": bg_id,
                "best_guess_category": str(urec.get("best_guess_category") or ""),
                "best_score": round(bg_sc, 4),
            }
        )

    from .io_utils import atomic_write_json

    atomic_write_json(
        ap.unmatched_json,
        {
            "capture_session": session_name,
            "count": len(unmatched_records),
            "items": unmatched_records,
        },
    )
    if not preserve_existing and ap.unmatched_dir.is_dir():
        keep_files = {str(r.get("file") or "") for r in unmatched_records if isinstance(r, dict)}
        for fp in list(ap.unmatched_dir.iterdir()):
            if fp.is_file() and fp.suffix.lower() in (".png", ".webp", ".jpg", ".jpeg") and fp.name not in keep_files:
                try:
                    fp.unlink(missing_ok=True)
                except OSError:
                    pass
    return unmatched_records


def find_latest_capture_dir() -> Path:
    cap_root = get_account_paths().captures_dir
    if not cap_root.exists():
        raise RuntimeError(t_ui("match.err_no_cap_dir", path=cap_root))
    dirs = [d for d in cap_root.iterdir() if d.is_dir()]
    if not dirs:
        raise RuntimeError(t_ui("match.err_no_session"))
    return sorted(dirs)[-1]


def _review_and_repair_folder_result(
    fres: dict[str, Any],
    ids: list[str],
    icon_index: dict[str, dict[str, Any]],
    family_map: dict[str, list[int]],
    f_dark: np.ndarray,
    f_gold: np.ndarray,
    f_edge: np.ndarray,
    cat_masks_np: dict[str, np.ndarray],
    existing_base_ids: frozenset[str] | set[str] = frozenset(),
    existing_owned_icon_ids: frozenset[str] | set[str] = frozenset(),
    variant_threshold: float = 0.70,
    all_rgb: np.ndarray | None = None,
    all_alpha: np.ndarray | None = None,
) -> tuple[dict[str, Any], dict[str, int]]:
    """
    第三环节「审查修复」：
    对刚刚匹配完的分区结果做专项复核，重点解决：
      - 场景 A：同款已命中焕新/进化，但原件因大偏移/细线条未匹配 → 确认后自动忽略（避免黑盒错觉）
      - 场景 B：同款已命中原件，但焕新/进化形态未匹配 → 64×64 大偏移复核达标后自动升格修复
      - 场景 C：其他因大偏移导致的漏匹 → 64×64 大偏移高优势达标后自动救回
    """
    unmatched = fres.get("unmatched") or []
    stats = {"checked": len(unmatched), "rescued": 0, "repaired_variant": 0, "ignored_base": 0}
    if not unmatched:
        return fres, stats

    matches: list[tuple[str, float, bool]] = list(fres.get("matches") or [])
    det_cat = str(fres.get("detected_cat") or fres.get("cat_label") or "")

    # 收集当前分区 + 已有衣柜已命中的 base_id 及哪些 base_id 已拥有非原色形态（焕新/进化）
    folder_base_ids: set[str] = set()
    variant_owned_base_ids: set[str] = set()
    for iid_e in existing_owned_icon_ids:
        inf = icon_index.get(str(iid_e))
        if inf and str(iid_e) != str(inf["base_id"]):
            variant_owned_base_ids.add(str(inf["base_id"]))
    for m_item in matches:
        m_iid, _m_sc, m_acc, _m_meta = _extract_match_tuple(m_item)
        inf = icon_index.get(str(m_iid))
        if not inf:
            continue
        bid = str(inf["base_id"])
        folder_base_ids.add(bid)
        if m_acc and str(m_iid) != bid:
            variant_owned_base_ids.add(bid)

    known_base_ids = folder_base_ids | set(str(x) for x in existing_base_ids)
    # 预先收集当前分区已命中家族（限制数量防过大，优先当前分区）
    folder_fam_iids: list[str] = []
    seen_ff: set[str] = set()
    for bid in sorted(folder_base_ids):
        for g in family_map.get(bid, []):
            giid = ids[g]
            if giid not in seen_ff:
                seen_ff.add(giid)
                folder_fam_iids.append(giid)

    sub_idx = cat_masks_np.get(det_cat)
    sub_dark = f_dark[sub_idx] if sub_idx is not None and len(sub_idx) > 0 else f_dark
    sub_gold = f_gold[sub_idx] if sub_idx is not None and len(sub_idx) > 0 else f_gold
    sub_edge = f_edge[sub_idx] if sub_idx is not None and len(sub_idx) > 0 else f_edge
    sub_gids = sub_idx if sub_idx is not None and len(sub_idx) > 0 else None

    new_unmatched: list[dict[str, Any]] = []
    for urec in unmatched:
        # 已被差距闸/孤儿闸/手动修正记忆闸明确拦截的记录，绝不在此绕过闸门强行救回
        if str(urec.get("reason") or "low_score") in ("ambiguous", "orphan_variant", "manually_removed"):
            new_unmatched.append(urec)
            continue
        crop = urec.get("crop")
        if crop is None:
            new_unmatched.append(urec)
            continue
        try:
            c32 = card_to_32(crop)
            has_info = _has_hover_info_badge(c32)
            qv = urec.get("q_vec")
            if qv is None:
                v = c32[_MASK_3]
                v = v - v.mean()
                vn = float(np.linalg.norm(v))
                qv = (v / vn).astype(np.float32) if vn > 1e-5 else np.zeros_like(v, dtype=np.float32)
            qe = _grad_mag(c32.mean(axis=2))[_MASK]
            qe = qe - qe.mean()
            qen = float(np.linalg.norm(qe))
            qe_vec = (qe / qen).astype(np.float32) if qen > 1e-5 else np.zeros_like(qe, dtype=np.float32)

            # 组装专项候选池：原 best_guess 家族 ∪ 粗搜 Top-16 ∪ 当前分区已命中家族中粗搜 Top-20
            cand_iids: list[str] = []
            seen_c: set[str] = set()

            def _add_fam(bid_key: str) -> None:
                for g_i in family_map.get(bid_key, []):
                    siid = ids[g_i]
                    if siid not in seen_c:
                        seen_c.add(siid)
                        cand_iids.append(siid)

            bg_iid = str(urec.get("best_guess_id") or "")
            if bg_iid in icon_index:
                _add_fam(str(icon_index[bg_iid]["base_id"]))

            s_rough = 0.68 * np.maximum(sub_dark @ qv, sub_gold @ qv) + 0.32 * (sub_edge @ qe_vec)
            k_top = min(96, len(s_rough))
            if k_top > 0:
                t_loc = np.argpartition(s_rough, -k_top)[-k_top:]
                # 仅对未匹配疑难卡做一次 32×32 多线索初筛 + 保留已命中家族，避免大偏移 64×64 漏掉排在 50~96 名的细线条部件
                top_order = t_loc[np.argsort(s_rough[t_loc])[::-1]]
                for li in top_order:
                    gid = int(sub_gids[int(li)]) if sub_gids is not None else int(li)
                    tiid = ids[gid]
                    if tiid not in seen_c:
                        seen_c.add(tiid)
                        cand_iids.append(tiid)
                    if tiid in icon_index:
                        tbid = str(icon_index[tiid]["base_id"])
                        if tbid in known_base_ids:
                            _add_fam(tbid)

            # 再补充当前分区已命中但尚未进池的家族
            if folder_fam_iids and len(cand_iids) < 128:
                for fiid in folder_fam_iids:
                    if fiid not in seen_c:
                        seen_c.add(fiid)
                        cand_iids.append(fiid)
                    if len(cand_iids) >= 128:
                        break

            if not cand_iids:
                new_unmatched.append(urec)
                continue

            # 若提供 32×32 图库缓存，先对候选池做移位 32×32 预排，防止偏移卡片因无偏移低分被刷出 Top-32
            preserve_front = 0
            if all_rgb is not None and all_alpha is not None and len(cand_iids) > 1:
                id_to_gi = {iid_v: gi_v for gi_v, iid_v in enumerate(ids)}
                c_gis = [id_to_gi[ci] for ci in cand_iids if ci in id_to_gi]
                if len(c_gis) == len(cand_iids):
                    c_arr = np.array(c_gis, dtype=np.int32)
                    c_rgb = all_rgb[c_arr]
                    c_alpha = all_alpha[c_arr]
                    pre_sc = rerank_multicue(c32, c_rgb, c_alpha, has_info=has_info)
                    for dx, dy in _SHIFT_32_EXT:
                        pre_sc = np.maximum(
                            pre_sc,
                            rerank_multicue(_shift_card(c32, dx, dy), c_rgb, c_alpha, has_info=has_info),
                        )
                    pre_ord = np.argsort(pre_sc)[::-1]
                    cand_iids = [cand_iids[int(oi)] for oi in pre_ord]
                    preserve_front = min(16, len(cand_iids))

            c64 = np.asarray(
                crop.convert("RGB").resize((_SZ64, _SZ64), Image.Resampling.BILINEAR),
                dtype=np.float32,
            )
            bg_col = _estimate_col_bg_64(c64)
            # 先无偏移全量 64×64 筛出前 32，并强制保留移位 32×32 预排前 16，再做两阶段粗到细大偏移对齐
            hi_sc, hi_fg, best_shifts = _score_candidates_64_shifted(
                c64, bg_col, cand_iids, has_info=has_info,
                top_n=min(32, len(cand_iids)), preserve_front=preserve_front,
            )
            best_i = int(np.argmax(hi_sc))
            r_iid = cand_iids[best_i]
            r_sc = float(hi_sc[best_i])
            r_fg = float(hi_fg[best_i])
            r_inf = icon_index[r_iid]
            r_base_id = str(r_inf["base_id"])

            # 同族最优 / 次优 / 原色 / 非同族最优
            r_other = 0.0
            r_base_sc = r_sc if r_iid == r_base_id else -1.0
            r_fam_sec = 0.0
            for c_iid, c_s in zip(cand_iids, hi_sc):
                cv = float(c_s)
                c_bid = str(icon_index[c_iid]["base_id"])
                if c_bid != r_base_id:
                    if cv > r_other:
                        r_other = cv
                else:
                    if c_iid == r_base_id:
                        r_base_sc = cv
                    if c_iid != r_iid and cv > r_fam_sec:
                        r_fam_sec = cv

            # 场景 A：该部件已命中焕新/进化，而这张未匹配图复核为它的原件 → 自动忽略
            if (
                r_iid == r_base_id
                and r_base_id in variant_owned_base_ids
                and r_sc >= 0.46
                and ((r_sc - r_other) >= 0.08 or r_sc >= 0.56)
            ):
                stats["ignored_base"] += 1
                continue

            # 场景 B：该部件已命中原件，而这张未匹配图复核为它的焕新/进化形态 → 自动升格修复
            if (
                r_iid != r_base_id
                and r_base_id in known_base_ids
                and r_sc >= 0.54
                and r_fg >= 0.60
                and (r_sc - r_other) >= GAP_GATE_MIN
                and (r_base_sc < 0 or (r_sc - r_base_sc) >= 0.015)
                and (r_sc - r_fam_sec) >= 0.008
            ):
                matches.append((r_iid, max(r_sc, variant_threshold), True, {
                    "crop": crop, "q_vec": qv,
                    "source_folder": urec.get("source_folder", ""),
                    "detected_category": urec.get("detected_category", det_cat),
                    "source_page": urec.get("source_page", ""),
                    "candidates": urec.get("candidates") or [],
                }))
                variant_owned_base_ids.add(r_base_id)
                stats["repaired_variant"] += 1
                continue

            # 场景 C：通用大偏移漏匹救回（必须满足差距闸，防止低分误救假阳性）
            margin_r = r_sc - r_other
            if (r_sc >= 0.60 and margin_r >= 0.12 and r_fg >= 0.60) or (r_sc >= 0.68 and margin_r >= GAP_GATE_MIN and r_fg >= 0.58):
                acc_v = _should_accept_variant(r_iid, r_base_id, max(r_sc, 0.66), max(r_base_sc, 0.0), r_fam_sec, variant_threshold)
                promoted_sc = max(r_sc, min(0.92, r_sc + min(0.20, max(0.0, margin_r) * 0.5)))
                matches.append((r_iid, promoted_sc, acc_v, {
                    "crop": crop, "q_vec": qv,
                    "source_folder": urec.get("source_folder", ""),
                    "detected_category": urec.get("detected_category", det_cat),
                    "source_page": urec.get("source_page", ""),
                    "candidates": urec.get("candidates") or [],
                }))
                folder_base_ids.add(r_base_id)
                known_base_ids.add(r_base_id)
                if acc_v and r_iid != r_base_id:
                    variant_owned_base_ids.add(r_base_id)
                stats["rescued"] += 1
                continue

            # 更新更准确的 best_guess 后保留（保留原 candidates 并融合高分新候选）
            if r_sc > float(urec.get("best_score") or 0.0) and r_sc >= 0.45:
                urec = dict(urec)
                urec["best_guess_id"] = r_iid
                urec["best_guess_category"] = r_inf["category_name"]
                urec["best_score"] = round(r_sc, 4)
                old_cands = list(urec.get("candidates") or [])
                pairs_rev = [(str(c["id"]), float(c.get("score") or 0.0)) for c in old_cands if isinstance(c, dict) and c.get("id")]
                pairs_rev.append((r_iid, r_sc))
                urec["candidates"] = _format_top_candidates(pairs_rev, icon_index, max_n=5)
        except Exception:
            pass
        new_unmatched.append(urec)

    out_fres = dict(fres)
    out_fres["matches"] = matches
    out_fres["unmatched"] = new_unmatched
    out_fres["review_stats"] = stats
    return out_fres, stats


def run_match(
    capture_dir: str | Path | None = None,
    threshold: float = 0.62,
    variant_threshold: float = 0.70,
    no_grid: bool = False,
    global_search: bool = False,
    rebuild_cache: bool = False,
    log_cb: Callable[[str], None] = print,
    progress_cb: Callable[[float, str], None] | None = None,
) -> dict[str, Any]:
    t0 = time.time()
    if not CLOTHES_JSON.exists() or not ICON_INDEX_JSON.exists():
        raise RuntimeError(t_ui("match.err_missing_catalog"))

    log_cb("正在读取总库元数据...")
    if progress_cb:
        progress_cb(2.0, t_ui("match.loading_meta"))
    clothes_list = json.loads(CLOTHES_JSON.read_text(encoding="utf-8"))
    clothes_by_id = {c["id"]: c for c in clothes_list}
    icon_index = json.loads(ICON_INDEX_JSON.read_text(encoding="utf-8"))

    ids, f_dark, f_gold, f_edge, rgba_mat = build_or_load_cache(
        icon_index, rebuild=rebuild_cache, log_cb=log_cb, progress_cb=progress_cb
    )
    # 一次性预转 float32 供多线程零拷贝并发读取，速度提升 3~5 倍
    all_rgb = np.ascontiguousarray(rgba_mat[:, :, :, :3], dtype=np.float32)
    all_alpha = np.ascontiguousarray(rgba_mat[:, :, :, 3:4].astype(np.float32) / 255.0)

    cat_masks: dict[str, list[int]] = {}
    family_map: dict[str, list[int]] = {}
    for idx, iid in enumerate(ids):
        info_i = icon_index[iid]
        cname = info_i["category_name"]
        cat_masks.setdefault(cname, []).append(idx)
        family_map.setdefault(info_i["base_id"], []).append(idx)
        if "/" in cname:
            prefix, sub = cname.split("/", 1)
            cat_masks.setdefault(prefix, []).append(idx)
            cat_masks.setdefault(f"{prefix}_{sub}", []).append(idx)
    cat_masks_np = {k: np.array(v, dtype=np.int64) for k, v in cat_masks.items()}

    ap = get_account_paths()
    cap_dir = Path(capture_dir) if capture_dir else find_latest_capture_dir()
    col_spans = None if no_grid else detect_session_columns(cap_dir)
    if col_spans:
        cw = col_spans[0][1] - col_spans[0][0]
        log_cb(f"自动校准 3 列卡片精确像素边界：{col_spans}（卡宽 {cw}px）")

    ap.unmatched_dir.mkdir(parents=True, exist_ok=True)

    subdirs = sorted([d for d in cap_dir.iterdir() if d.is_dir()])
    folder_tasks: list[tuple[Path, list[Path]]] = []
    for sub in subdirs:
        imgs = sorted(list(sub.glob("*.png")) + list(sub.glob("*.webp")) + list(sub.glob("*.jpg")))
        if imgs:
            folder_tasks.append((sub, imgs))

    total_pages_all = max(sum(len(imgs) for _, imgs in folder_tasks), 1)
    workers = min(8, max(2, os.cpu_count() or 4))
    log_cb(
        f"开始多线程并发匹配（{workers} 线程 · {len(folder_tasks)} 个分区 / {total_pages_all} 屏 · V6 全宽底条对齐 + 同家族精排）"
    )
    if progress_cb:
        progress_cb(15.0, t_ui("match.starting_threads", w=workers, cats=len(folder_tasks), pages=total_pages_all))

    prog_lock = threading.Lock()
    pages_done = 0

    # 预切饰品全集兜底矩阵（只读共享）
    acc_indices = cat_masks_np.get("饰品")
    if acc_indices is not None:
        acc_dark = np.ascontiguousarray(f_dark[acc_indices])
        acc_gold = np.ascontiguousarray(f_gold[acc_indices])
        acc_edge = np.ascontiguousarray(f_edge[acc_indices])
        acc_rgb = np.ascontiguousarray(all_rgb[acc_indices])
        acc_alpha = np.ascontiguousarray(all_alpha[acc_indices])
    else:
        acc_dark = f_dark
        acc_gold = f_gold
        acc_edge = f_edge
        acc_rgb = all_rgb
        acc_alpha = all_alpha

    def _process_one_folder(task: tuple[Path, list[Path]]) -> dict[str, Any]:
        nonlocal pages_done
        sub, imgs = task
        cat_label = sub.name
        is_only_page = len(imgs) == 1

        detected_cat = None
        if not global_search and not no_grid:
            detected_cat = detect_folder_true_category(
                imgs, cat_label, col_spans, ids, icon_index,
                f_dark, f_gold, f_edge, all_rgb, all_alpha, family_map, cat_masks_np,
            )

        sub_indices = None
        if not global_search:
            if detected_cat and detected_cat in cat_masks_np:
                sub_indices = cat_masks_np[detected_cat]
            elif cat_label in cat_masks_np:
                sub_indices = cat_masks_np[cat_label]
            elif cat_label.startswith("饰品"):
                sub_indices = cat_masks_np.get("饰品")

        if sub_indices is not None and len(sub_indices) > 0:
            s_dark = np.ascontiguousarray(f_dark[sub_indices])
            s_gold = np.ascontiguousarray(f_gold[sub_indices])
            s_edge = np.ascontiguousarray(f_edge[sub_indices])
            s_rgb = np.ascontiguousarray(all_rgb[sub_indices])
            s_alpha = np.ascontiguousarray(all_alpha[sub_indices])
            s_gids = sub_indices
        else:
            s_dark, s_gold, s_edge, s_rgb, s_alpha, s_gids = f_dark, f_gold, f_edge, all_rgb, all_alpha, None

        if cat_label.startswith("饰品") and acc_indices is not None:
            fb_dark, fb_gold, fb_edge, fb_rgb, fb_alpha, fb_gids = (
                acc_dark, acc_gold, acc_edge, acc_rgb, acc_alpha, acc_indices
            )
        else:
            fb_dark, fb_gold, fb_edge, fb_rgb, fb_alpha, fb_gids = (
                f_dark, f_gold, f_edge, all_rgb, all_alpha, None
            )

        folder_matches: list[tuple[str, float, bool]] = []
        folder_unmatched: list[dict[str, Any]] = []
        prev_page_vecs: list[np.ndarray] = []
        scanned = 0

        for p in imgs:
            try:
                with Image.open(p) as im:
                    crops = (
                        [im.copy()]
                        if no_grid
                        else slice_cards_from_page(im, col_spans=col_spans, is_only_page=is_only_page)
                    )
            except Exception as exc:
                log_cb(f"跳过损坏截图 {p.name}: {exc}")
                continue

            cur_page_vecs: list[np.ndarray] = []
            prev_mat = np.vstack(prev_page_vecs) if prev_page_vecs else None

            for crop in crops:
                scanned += 1
                c32 = card_to_32(crop)
                qv = c32[_MASK_3]
                qv = qv - qv.mean()
                qvn = np.linalg.norm(qv)
                qv = (qv / qvn).astype(np.float32) if qvn > 1e-5 else np.zeros_like(qv, dtype=np.float32)
                cur_page_vecs.append(qv)

                if prev_mat is not None and float((prev_mat @ qv).max()) >= 0.985:
                    continue

                res_d = match_single_card_detailed(
                    c32, qv, s_dark, s_gold, s_edge, s_rgb, s_alpha, s_gids,
                    all_rgb, all_alpha, family_map, ids, icon_index, top_k=64, crop_img=crop,
                )
                best_global = res_d["best_global"]
                best_score = res_d["best_score"]
                base_sc = res_d["base_score"]
                fam_sec = res_d["fam_second"]
                other_best = res_d["other_best"]
                top_cands = res_d["candidates"]

                matched_iid = ids[best_global]
                info = icon_index[matched_iid]
                # 严格单区候选池 + 统一差距闸（不跨区兜底进收集；跨区候选仅出现在未匹配列表）
                passed, reject_reason = evaluate_match_gates(
                    best_score=best_score, other_best=other_best, threshold=threshold
                )

                if not passed:
                    cands_um = _augment_unmatched_candidates_cross_cat(
                        top_cands, c32, qv, f_dark, f_gold, f_edge, all_rgb, all_alpha,
                        family_map, ids, icon_index, detected_cat or cat_label, crop_img=crop,
                    )
                    folder_unmatched.append(
                        {
                            "crop": crop,
                            "q_vec": qv,
                            "source_folder": cat_label,
                            "detected_category": detected_cat or cat_label,
                            "source_page": p.name,
                            "reason": reject_reason,
                            "candidates": cands_um,
                            "best_guess_id": matched_iid,
                            "best_guess_category": info["category_name"],
                            "best_score": round(best_score, 4),
                        }
                    )
                    continue

                accept_variant = _should_accept_variant(
                    matched_iid, info["base_id"], best_score, base_sc, fam_sec, variant_threshold
                )
                folder_matches.append(
                    (
                        matched_iid,
                        best_score,
                        accept_variant,
                        {
                            "crop": crop,
                            "q_vec": qv,
                            "source_folder": cat_label,
                            "detected_category": detected_cat or cat_label,
                            "source_page": p.name,
                            "candidates": top_cands,
                        },
                    )
                )

            prev_page_vecs = cur_page_vecs
            with prog_lock:
                pages_done += 1
                if progress_cb and (pages_done % 4 == 0 or pages_done == total_pages_all):
                    pct = 15.0 + 81.0 * (pages_done / total_pages_all)
                    progress_cb(
                        pct,
                        f"并发匹配中 [{detected_cat or cat_label}] · {pages_done}/{total_pages_all} 屏 ({int(pct)}%)",
                    )

        fres = {
            "cat_label": cat_label,
            "detected_cat": detected_cat,
            "pages": len(imgs),
            "scanned": scanned,
            "matches": folder_matches,
            "unmatched": folder_unmatched,
        }
        fres, _rst = _review_and_repair_folder_result(
            fres,
            ids,
            icon_index,
            family_map,
            f_dark,
            f_gold,
            f_edge,
            cat_masks_np,
            variant_threshold=variant_threshold,
            all_rgb=all_rgb,
            all_alpha=all_alpha,
        )
        return fres

    # 按文件夹并发执行，合并时仍保持确定性顺序
    with concurrent.futures.ThreadPoolExecutor(max_workers=workers) as ex:
        folder_results = list(ex.map(_process_one_folder, folder_tasks))

    # 只增不减合并：始终保留已有衣柜部件与已解锁的焕新/进化阶段（仅新账号为空基底）
    account_items, matched_icon_ids = _load_existing_wardrobe(ap.my_wardrobe_json)
    existing_base_ids_run = frozenset(account_items.keys())
    prev_evo_by_id = {bid: int(it.get("evolution_stage", 0) or 0) for bid, it in account_items.items()}
    prev_glow_by_id = {bid: bool(it.get("glowed_up")) for bid, it in account_items.items()}
    for fres in folder_results:
        cat_label = fres["cat_label"]
        det_cat = fres["detected_cat"]
        tag = f"{cat_label} → 【{det_cat}】" if det_cat and det_cat != cat_label else cat_label
        log_cb(f"  完成 [{tag}]（{fres['pages']} 屏）")

    total_cards_scanned, raw_matches_cnt, raw_unmatched_all = _apply_post_gates_and_merge(
        folder_results,
        account_items,
        matched_icon_ids,
        clothes_by_id,
        icon_index,
        ap.manual_overrides_json,
        existing_base_ids_run,
    )

    _reconcile_wardrobe_invariants(account_items, clothes_by_id, matched_icon_ids)
    if prev_evo_by_id or prev_glow_by_id:
        for bid, entry in account_items.items():
            if bid in prev_evo_by_id and int(entry.get("evolution_stage", 0) or 0) < prev_evo_by_id[bid]:
                entry["evolution_stage"] = prev_evo_by_id[bid]
            if bid in prev_glow_by_id and prev_glow_by_id[bid]:
                entry["glowed_up"] = True
        _reconcile_wardrobe_invariants(account_items, clothes_by_id, matched_icon_ids)

    # 未匹配去重汇总（跨会话去重 + 带 reason 与 candidates）
    unmatched_records = _write_unmatched_records(
        ap,
        cap_dir.name,
        raw_unmatched_all,
        matched_icon_ids,
        icon_index,
        preserve_existing=True,
    )

    result_list = sorted(account_items.values(), key=lambda x: (int(x["category_id"]), x["id"]))
    glowed_up_cnt = sum(1 for x in result_list if x["glowed_up"])
    base_plus_glow_cnt = len(result_list) + glowed_up_cnt
    elapsed = time.time() - t0

    summary = {
        "capture_session": cap_dir.name,
        "folders_scanned": len(folder_tasks),
        "matched_clothes_count": len(result_list),
        "glowed_up_count": glowed_up_cnt,
        "base_plus_glow_count": base_plus_glow_cnt,
        "matched_variants_total_count": len(matched_icon_ids),
        "unmatched_count": len(unmatched_records),
        "total_cards_scanned": total_cards_scanned,
        "raw_crop_matches_count": raw_matches_cnt,
        "elapsed_seconds": round(elapsed, 1),
        "wardrobe": result_list,
    }
    from .io_utils import atomic_write_json
    atomic_write_json(ap.my_wardrobe_json, summary, make_backup=True)
    if ap.unmatched_dir.is_dir():
        keep_files = {str(r.get("file") or "") for r in unmatched_records if isinstance(r, dict)}
        for fp in list(ap.unmatched_dir.iterdir()):
            if fp.is_file() and fp.suffix.lower() in (".png", ".webp", ".jpg", ".jpeg") and fp.name not in keep_files:
                try:
                    fp.unlink(missing_ok=True)
                except OSError:
                    pass

    with ap.my_wardrobe_csv.open("w", encoding="utf-8-sig", newline="") as f:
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
            if item["dye_palettes"]:
                for tier_pals in item["dye_palettes"].values():
                    for p in tier_pals:
                        if p["name"] not in pal_names:
                            pal_names.append(p["name"])
            writer.writerow(
                [
                    item["id"], item["name"], item["category_name"],
                    item.get("rarity", ""),
                    item["suit"]["name"] if item["suit"] else "",
                    item["glowed_up"], item["evolution_stage"],
                    " | ".join(item["matched_variants"]),
                    ",".join(str(t) for t in item["tag_ids"]),
                    item["dyeable"], " | ".join(pal_names), item["max_score"],
                ]
            )

    log_cb(
        f"匹配完成（耗时 {elapsed:.1f}s，扫描 {len(folder_tasks)} 个分区）！"
        f"原件 {len(result_list)} 件 + 焕新 {glowed_up_cnt} 件 = 共 {base_plus_glow_cnt} 件（进化不单独计数）；"
        f"未匹配去重汇总 {len(unmatched_records)} 张。"
    )
    if progress_cb:
        progress_cb(
            100.0,
            f"匹配完成（{elapsed:.1f}s · {len(folder_tasks)}区）：原件 {len(result_list)} + 焕新 {glowed_up_cnt} = 共 {base_plus_glow_cnt} 件（未匹配 {len(unmatched_records)} 张）",
        )
    return summary


class StreamingMatcher:
    """
    边录边匹配流水线引擎：
    - 录入启动时后台异步预热总库特征缓存（不卡游戏、不阻塞前台）；
    - 每当一个分区录入落盘，立刻提交后台线程池并发匹配；
    - 全部录入结束（或中途中断）时，绝大多数分区早已匹配完毕，仅需收尾最后 1~2 个区并在 2~3 秒内导出完整衣柜！
    """

    def __init__(
        self,
        session_dir: Path,
        on_folder_matched: Callable[[int, int, str], None] | None = None,
        on_folder_reviewed: Callable[[int, int, str, dict[str, int]], None] | None = None,
        threshold: float = 0.62,
        variant_threshold: float = 0.70,
        max_workers: int = 4,
        incremental: bool = False,
    ) -> None:
        self.session_dir = Path(session_dir)
        self.on_folder_matched = on_folder_matched
        self.on_folder_reviewed = on_folder_reviewed
        self.threshold = threshold
        self.variant_threshold = variant_threshold
        self.max_workers = max(2, min(max_workers, os.cpu_count() or 4))
        self.incremental = bool(incremental)

        self._ready_event = threading.Event()
        self._load_error: Exception | None = None
        self._lock = threading.Lock()
        self._col_spans: list[tuple[int, int]] | None = None

        # 三线并发流水线：线 1 录屏 / 线 2 匹配池 / 线 3 审查修复池
        self._pool: concurrent.futures.ThreadPoolExecutor | None = None
        self._review_pool: concurrent.futures.ThreadPoolExecutor | None = None
        self._futures: list[tuple[str, concurrent.futures.Future]] = []
        self._review_futures: list[tuple[str, concurrent.futures.Future]] = []
        self.submitted_count = 0
        self.matched_count = 0
        self.reviewed_count = 0
        self._review_stats_total = {"checked": 0, "rescued": 0, "repaired_variant": 0, "ignored_base": 0}
        self._t0 = time.time()
        self._existing_wardrobe_items: dict[str, dict[str, Any]] = {}
        self._existing_owned_icon_ids: frozenset[str] = frozenset()
        self._existing_base_ids: frozenset[str] = frozenset()
        self._inc_page_results: list[dict[str, Any]] = []
        self._inc_prev_vecs: dict[str, list[np.ndarray]] = {}

        # 预热加载的资源
        self._clothes_by_id: dict[str, Any] = {}
        self._icon_index: dict[str, dict[str, Any]] = {}
        self._ids: list[str] = []
        self._f_dark: np.ndarray | None = None
        self._f_gold: np.ndarray | None = None
        self._f_edge: np.ndarray | None = None
        self._all_rgb: np.ndarray | None = None
        self._all_alpha: np.ndarray | None = None
        self._cat_masks_np: dict[str, np.ndarray] = {}
        self._family_map: dict[str, list[int]] = {}
        self._acc_slices: tuple[Any, ...] | None = None

    def start(self) -> None:
        """后台预加载总库与增量同步缓存，立即返回不阻塞录入。"""
        self._t0 = time.time()
        self._pool = concurrent.futures.ThreadPoolExecutor(max_workers=self.max_workers)
        self._review_pool = concurrent.futures.ThreadPoolExecutor(max_workers=2)

        def _preload() -> None:
            try:
                clothes_list = json.loads(CLOTHES_JSON.read_text(encoding="utf-8"))
                self._clothes_by_id = {c["id"]: c for c in clothes_list}
                self._icon_index = json.loads(ICON_INDEX_JSON.read_text(encoding="utf-8"))
                ids, f_dark, f_gold, f_edge, rgba_mat = build_or_load_cache(
                    self._icon_index, rebuild=False, log_cb=lambda _s: None
                )
                self._ids = ids
                self._f_dark = f_dark
                self._f_gold = f_gold
                self._f_edge = f_edge
                self._all_rgb = np.ascontiguousarray(rgba_mat[:, :, :, :3], dtype=np.float32)
                self._all_alpha = np.ascontiguousarray(rgba_mat[:, :, :, 3:4].astype(np.float32) / 255.0)

                cat_masks: dict[str, list[int]] = {}
                family_map: dict[str, list[int]] = {}
                for idx, iid in enumerate(ids):
                    info_i = self._icon_index[iid]
                    cname = info_i["category_name"]
                    cat_masks.setdefault(cname, []).append(idx)
                    family_map.setdefault(info_i["base_id"], []).append(idx)
                    if "/" in cname:
                        prefix, sub = cname.split("/", 1)
                        cat_masks.setdefault(prefix, []).append(idx)
                        cat_masks.setdefault(f"{prefix}_{sub}", []).append(idx)
                self._cat_masks_np = {k: np.array(v, dtype=np.int64) for k, v in cat_masks.items()}
                self._family_map = family_map

                acc_indices = self._cat_masks_np.get("饰品")
                if acc_indices is not None:
                    self._acc_slices = (
                        np.ascontiguousarray(f_dark[acc_indices]),
                        np.ascontiguousarray(f_gold[acc_indices]),
                        np.ascontiguousarray(f_edge[acc_indices]),
                        np.ascontiguousarray(self._all_rgb[acc_indices]),
                        np.ascontiguousarray(self._all_alpha[acc_indices]),
                        acc_indices,
                    )
                else:
                    self._acc_slices = (f_dark, f_gold, f_edge, self._all_rgb, self._all_alpha, None)

                ap_init = get_account_paths()
                if ap_init.my_wardrobe_json.is_file():
                    loaded_items, loaded_icons = _load_existing_wardrobe(ap_init.my_wardrobe_json)
                    self._existing_wardrobe_items = loaded_items
                    self._existing_owned_icon_ids = frozenset(loaded_icons)
                    self._existing_base_ids = frozenset(loaded_items.keys())
            except Exception as e:
                self._load_error = e
            finally:
                self._ready_event.set()

        threading.Thread(target=_preload, daemon=True).start()

    def wait_ready(self, timeout: float = 180.0) -> None:
        if not self._ready_event.wait(timeout=timeout):
            raise TimeoutError("matcher initialization timed out")
        if self._load_error is not None:
            raise self._load_error

    def has_existing_data(self) -> bool:
        return bool(self._existing_owned_icon_ids)

    def submit_folder(self, folder_path: Path, known_category: str | None = None) -> None:
        """某分区录入落盘后立即提交后台并发匹配，匹配完自动转入第三线「审查修复」。"""
        if not self._pool:
            return
        with self._lock:
            self.submitted_count += 1
        fut = self._pool.submit(self._match_one_folder, Path(folder_path), known_category)
        with self._lock:
            self._futures.append((folder_path.name, fut))
            if self._review_pool is not None:
                rfut = self._review_pool.submit(self._review_one_folder_future, folder_path.name, fut)
                self._review_futures.append((folder_path.name, rfut))

    def _review_one_folder_future(self, folder_name: str, match_fut: concurrent.futures.Future) -> dict[str, Any]:
        fres = match_fut.result()
        if not self._ready_event.wait(timeout=180):
            raise TimeoutError("matcher initialization timed out")
        if self._load_error is not None:
            raise self._load_error
        out_fres, rstats = _review_and_repair_folder_result(
            fres,
            self._ids,
            self._icon_index,
            self._family_map,
            self._f_dark,
            self._f_gold,
            self._f_edge,
            self._cat_masks_np,
            existing_base_ids=self._existing_base_ids,
            existing_owned_icon_ids=self._existing_owned_icon_ids,
            variant_threshold=self.variant_threshold,
            all_rgb=self._all_rgb,
            all_alpha=self._all_alpha,
        )
        with self._lock:
            self.reviewed_count += 1
            for k in self._review_stats_total:
                self._review_stats_total[k] += int(rstats.get(k) or 0)
            rc, sc = self.reviewed_count, self.submitted_count
        if self.on_folder_reviewed:
            self.on_folder_reviewed(rc, sc, str(out_fres.get("detected_cat") or folder_name), dict(rstats))
        return out_fres

    def _ensure_col_spans(self, imgs: list[Path]) -> list[tuple[int, int]] | None:
        with self._lock:
            if self._col_spans is not None:
                return self._col_spans
        if not imgs:
            return None
        samples: list[list[tuple[int, int]]] = []
        for p in imgs[:2]:
            try:
                with Image.open(p) as im:
                    w, h = im.size
                    if h > w * 1.1:
                        spans = detect_3_columns_from_image(im.convert("RGB"))
                        # 校验 3 列宽度与区域合理性（避免空页/遮挡页产生畸变列宽）
                        cws = [x1 - x0 for x0, x1 in spans]
                        if (
                            len(spans) == 3
                            and min(cws) >= int(w * 0.16)
                            and max(cws) <= int(w * 0.34)
                            and spans[0][0] >= int(w * 0.14)
                        ):
                            samples.append(spans)
            except Exception:
                pass
        if not samples:
            return None
        arr = np.array(samples, dtype=np.float32)
        med = np.median(arr, axis=0).astype(int)
        resolved = [(int(med[c, 0]), int(med[c, 1])) for c in range(3)]
        with self._lock:
            if self._col_spans is None:
                self._col_spans = resolved
            return self._col_spans

    def _match_one_folder(self, folder_path: Path, known_category: str | None) -> dict[str, Any]:
        if not self._ready_event.wait(timeout=180):
            raise TimeoutError("matcher initialization timed out")
        if self._load_error is not None:
            raise self._load_error

        imgs = sorted(list(folder_path.glob("*.png")) + list(folder_path.glob("*.webp")))
        cat_label = folder_path.name
        if not imgs:
            with self._lock:
                self.matched_count += 1
                mc, sc = self.matched_count, self.submitted_count
            if self.on_folder_matched:
                self.on_folder_matched(mc, sc, known_category or cat_label)
            return {
                "cat_label": cat_label, "detected_cat": known_category or cat_label,
                "pages": 0, "scanned": 0, "matches": [], "unmatched": [],
            }

        col_spans = self._ensure_col_spans(imgs)
        is_only_page = len(imgs) == 1

        f_dark, f_gold, f_edge = self._f_dark, self._f_gold, self._f_edge
        all_rgb, all_alpha = self._all_rgb, self._all_alpha
        ids, icon_index = self._ids, self._icon_index
        cat_masks_np, family_map = self._cat_masks_np, self._family_map

        detected_cat = known_category if (known_category and known_category in cat_masks_np) else None
        if detected_cat is None:
            detected_cat = detect_folder_true_category(
                imgs, cat_label, col_spans, ids, icon_index,
                f_dark, f_gold, f_edge, all_rgb, all_alpha, family_map, cat_masks_np,
            )

        sub_indices = None
        if detected_cat and detected_cat in cat_masks_np:
            sub_indices = cat_masks_np[detected_cat]
        elif cat_label in cat_masks_np:
            sub_indices = cat_masks_np[cat_label]
        elif cat_label.startswith("饰品"):
            sub_indices = cat_masks_np.get("饰品")

        if sub_indices is not None and len(sub_indices) > 0:
            s_dark = np.ascontiguousarray(f_dark[sub_indices])
            s_gold = np.ascontiguousarray(f_gold[sub_indices])
            s_edge = np.ascontiguousarray(f_edge[sub_indices])
            s_rgb = np.ascontiguousarray(all_rgb[sub_indices])
            s_alpha = np.ascontiguousarray(all_alpha[sub_indices])
            s_gids = sub_indices
        else:
            s_dark, s_gold, s_edge, s_rgb, s_alpha, s_gids = f_dark, f_gold, f_edge, all_rgb, all_alpha, None

        if (cat_label.startswith("饰品") or (detected_cat and detected_cat.startswith("饰品"))) and self._acc_slices:
            fb_dark, fb_gold, fb_edge, fb_rgb, fb_alpha, fb_gids = self._acc_slices
        else:
            fb_dark, fb_gold, fb_edge, fb_rgb, fb_alpha, fb_gids = f_dark, f_gold, f_edge, all_rgb, all_alpha, None

        folder_matches: list[tuple[str, float, bool]] = []
        folder_unmatched: list[dict[str, Any]] = []
        prev_page_vecs: list[np.ndarray] = []
        scanned = 0
        page1_checked_cat = False

        for p_idx, p in enumerate(imgs):
            with Image.open(p) as im:
                crops = slice_cards_from_page(im, col_spans=col_spans, is_only_page=is_only_page)
            cur_page_vecs: list[np.ndarray] = []
            prev_mat = np.vstack(prev_page_vecs) if prev_page_vecs else None
            page_scores: list[float] = []
            page_high_hits = 0

            for crop in crops:
                scanned += 1
                c32 = card_to_32(crop)
                qv = c32[_MASK_3]
                qv = qv - qv.mean()
                qvn = np.linalg.norm(qv)
                qv = (qv / qvn).astype(np.float32) if qvn > 1e-5 else np.zeros_like(qv, dtype=np.float32)
                cur_page_vecs.append(qv)

                if prev_mat is not None and float((prev_mat @ qv).max()) >= 0.985:
                    continue

                res_d = match_single_card_detailed(
                    c32, qv, s_dark, s_gold, s_edge, s_rgb, s_alpha, s_gids,
                    all_rgb, all_alpha, family_map, ids, icon_index, top_k=64, crop_img=crop,
                )
                best_global = res_d["best_global"]
                best_score = res_d["best_score"]
                base_sc = res_d["base_score"]
                fam_sec = res_d["fam_second"]
                other_best = res_d["other_best"]
                top_cands = res_d["candidates"]

                page_scores.append(float(best_score))
                if best_score >= 0.72:
                    page_high_hits += 1

                matched_iid = ids[best_global]
                info = icon_index[matched_iid]
                # 严格本区候选池 + 统一差距闸（不跨区兜底进收集；跨区候选仅进未匹配候选列表）
                passed, reject_reason = evaluate_match_gates(
                    best_score=best_score, other_best=other_best, threshold=self.threshold
                )

                if not passed:
                    cands_um = _augment_unmatched_candidates_cross_cat(
                        top_cands, c32, qv, f_dark, f_gold, f_edge, all_rgb, all_alpha,
                        family_map, ids, icon_index, detected_cat or cat_label, crop_img=crop,
                    )
                    folder_unmatched.append(
                        {
                            "crop": crop,
                            "q_vec": qv,
                            "source_folder": cat_label,
                            "detected_category": detected_cat or cat_label,
                            "source_page": p.name,
                            "reason": reject_reason,
                            "candidates": cands_um,
                            "best_guess_id": matched_iid,
                            "best_guess_category": info["category_name"],
                            "best_score": round(best_score, 4),
                        }
                    )
                    continue

                accept_variant = _should_accept_variant(
                    matched_iid, info["base_id"], best_score, base_sc, fam_sec, self.variant_threshold
                )
                folder_matches.append(
                    (
                        matched_iid,
                        best_score,
                        accept_variant,
                        {
                            "crop": crop,
                            "q_vec": qv,
                            "source_folder": cat_label,
                            "detected_category": detected_cat or cat_label,
                            "source_page": p.name,
                            "candidates": top_cands,
                        },
                    )
                )

            # 仅在未预先指定 known_category 时才允许首屏视觉自检纠偏；已知单区严格锁定候选池
            if not known_category and p_idx == 0 and not page1_checked_cat and len(page_scores) >= 2:
                page1_checked_cat = True
                p1_avg = sum(page_scores) / len(page_scores)
                p1_hi_ratio = page_high_hits / len(page_scores)
                if p1_hi_ratio < 0.45 or p1_avg < 0.65:
                    v_cat, v_ratio, v_avg = _visual_vote_category_from_crops(
                        crops, ids, icon_index, f_dark, f_gold, f_edge, all_rgb, all_alpha, family_map,
                        sub_indices=None, max_cards=9,
                    )
                    if (
                        v_cat
                        and v_cat != detected_cat
                        and v_cat in cat_masks_np
                        and v_ratio >= 0.55
                        and v_avg >= p1_avg + 0.08
                    ):
                        detected_cat = v_cat
                        sub_indices = cat_masks_np[v_cat]
                        s_dark = np.ascontiguousarray(f_dark[sub_indices])
                        s_gold = np.ascontiguousarray(f_gold[sub_indices])
                        s_edge = np.ascontiguousarray(f_edge[sub_indices])
                        s_rgb = np.ascontiguousarray(all_rgb[sub_indices])
                        s_alpha = np.ascontiguousarray(all_alpha[sub_indices])
                        s_gids = sub_indices
                        folder_matches.clear()
                        folder_unmatched.clear()
                        for crop in crops:
                            c32 = card_to_32(crop)
                            qv = c32[_MASK_3]
                            qv = qv - qv.mean()
                            qvn = np.linalg.norm(qv)
                            qv = (qv / qvn).astype(np.float32) if qvn > 1e-5 else np.zeros_like(qv, dtype=np.float32)
                            rd2 = match_single_card_detailed(
                                c32, qv, s_dark, s_gold, s_edge, s_rgb, s_alpha, s_gids,
                                all_rgb, all_alpha, family_map, ids, icon_index, top_k=64, crop_img=crop,
                            )
                            miid = ids[rd2["best_global"]]
                            inf = icon_index[miid]
                            p_ok, p_rsn = evaluate_match_gates(
                                best_score=rd2["best_score"], other_best=rd2["other_best"], threshold=self.threshold
                            )
                            if p_ok:
                                acc_v = _should_accept_variant(
                                    miid, inf["base_id"], rd2["best_score"], rd2["base_score"], rd2["fam_second"], self.variant_threshold
                                )
                                folder_matches.append(
                                    (
                                        miid,
                                        rd2["best_score"],
                                        acc_v,
                                        {
                                            "crop": crop, "q_vec": qv, "source_folder": cat_label,
                                            "detected_category": detected_cat, "source_page": p.name,
                                            "candidates": rd2["candidates"],
                                        },
                                    )
                                )
                            else:
                                cands_um = _augment_unmatched_candidates_cross_cat(
                                    rd2["candidates"], c32, qv, f_dark, f_gold, f_edge, all_rgb, all_alpha,
                                    family_map, ids, icon_index, detected_cat, crop_img=crop,
                                )
                                folder_unmatched.append(
                                    {
                                        "crop": crop, "q_vec": qv, "source_folder": cat_label,
                                        "detected_category": detected_cat, "source_page": p.name,
                                        "reason": p_rsn, "candidates": cands_um,
                                        "best_guess_id": miid,
                                        "best_guess_category": inf["category_name"], "best_score": round(rd2["best_score"], 4),
                                    }
                                )

            prev_page_vecs = cur_page_vecs

        # 严格单区模式：known_category 已在开录前锁定，不再静默跨区重匹污染候选池

        with self._lock:
            self.matched_count += 1
            mc, sc = self.matched_count, self.submitted_count
        if self.on_folder_matched:
            self.on_folder_matched(mc, sc, detected_cat or cat_label)

        return {
            "cat_label": cat_label,
            "detected_cat": detected_cat or cat_label,
            "pages": len(imgs),
            "scanned": scanned,
            "matches": folder_matches,
            "unmatched": folder_unmatched,
        }

    def match_page_incremental(
        self,
        img: Image.Image,
        cat_name: str,
        page_path: Path,
    ) -> bool:
        """
        更新录入专用：每截一屏即刻后台匹配当前截图中的所有卡片。
        若检测到任意卡片命中现有衣柜中已拥有的部件（含形态），返回 True 以指示立即停下并切换下一分区。
        """
        if not self._ready_event.wait(timeout=180):
            raise TimeoutError("matcher initialization timed out")
        if self._load_error is not None:
            raise self._load_error

        with self._lock:
            spans = self._col_spans
        if spans is None:
            w, h = img.size
            if h > w * 1.1:
                cand = detect_3_columns_from_image(img.convert("RGB"))
                cws = [x1 - x0 for x0, x1 in cand]
                if (
                    len(cand) == 3
                    and min(cws) >= int(w * 0.16)
                    and max(cws) <= int(w * 0.34)
                    and cand[0][0] >= int(w * 0.14)
                ):
                    with self._lock:
                        if self._col_spans is None:
                            self._col_spans = cand
                        spans = self._col_spans

        f_dark, f_gold, f_edge = self._f_dark, self._f_gold, self._f_edge
        all_rgb, all_alpha = self._all_rgb, self._all_alpha
        ids, icon_index = self._ids, self._icon_index
        cat_masks_np, family_map = self._cat_masks_np, self._family_map

        sub_indices = cat_masks_np.get(cat_name)
        if sub_indices is None and cat_name.startswith("饰品"):
            sub_indices = cat_masks_np.get("饰品")
        if sub_indices is not None and len(sub_indices) > 0:
            s_dark = np.ascontiguousarray(f_dark[sub_indices])
            s_gold = np.ascontiguousarray(f_gold[sub_indices])
            s_edge = np.ascontiguousarray(f_edge[sub_indices])
            s_rgb = np.ascontiguousarray(all_rgb[sub_indices])
            s_alpha = np.ascontiguousarray(all_alpha[sub_indices])
            s_gids = sub_indices
        else:
            s_dark, s_gold, s_edge, s_rgb, s_alpha, s_gids = f_dark, f_gold, f_edge, all_rgb, all_alpha, None

        if cat_name.startswith("饰品") and self._acc_slices:
            fb_dark, fb_gold, fb_edge, fb_rgb, fb_alpha, fb_gids = self._acc_slices
        else:
            fb_dark, fb_gold, fb_edge, fb_rgb, fb_alpha, fb_gids = f_dark, f_gold, f_edge, all_rgb, all_alpha, None

        crops = slice_cards_from_page(img, col_spans=spans, is_only_page=True)
        prev_vecs = self._inc_prev_vecs.get(cat_name, [])
        prev_mat = np.vstack(prev_vecs) if prev_vecs else None
        cur_vecs: list[np.ndarray] = []

        page_matches: list[tuple[str, float, bool]] = []
        page_unmatched: list[dict[str, Any]] = []
        strong_owned_hits: set[str] = set()
        mid_owned_hits: set[str] = set()
        card_owned_flags: list[bool] = []
        scanned = 0

        # 更新录入首屏跨区自检：若当前屏在预期分区内高置信命中极低，尝试视觉投票切换真实分区
        eff_cat = cat_name
        if not prev_vecs and len(crops) >= 2 and s_gids is not None:
            hi_probe = 0
            probe_scores: list[float] = []
            for pcrop in crops[:6]:
                c32p = card_to_32(pcrop)
                qvp = c32p[_MASK_3]
                qvp = qvp - qvp.mean()
                qvpn = np.linalg.norm(qvp)
                qvp = (qvp / qvpn).astype(np.float32) if qvpn > 1e-5 else np.zeros_like(qvp, dtype=np.float32)
                _, psc, _, _, _ = match_single_card_presliced(
                    c32p, qvp, s_dark, s_gold, s_edge, s_rgb, s_alpha, s_gids,
                    all_rgb, all_alpha, family_map, ids, icon_index, top_k=48, crop_img=pcrop,
                )
                probe_scores.append(float(psc))
                if psc >= 0.72:
                    hi_probe += 1
            if hi_probe / len(probe_scores) < 0.40:
                p_avg = sum(probe_scores) / len(probe_scores)
                v_cat, v_ratio, v_avg = _visual_vote_category_from_crops(
                    crops, ids, icon_index, f_dark, f_gold, f_edge, all_rgb, all_alpha, family_map,
                    sub_indices=None, max_cards=6,
                )
                if v_cat and v_cat != eff_cat and v_cat in cat_masks_np and v_ratio >= 0.55 and v_avg >= p_avg + 0.08:
                    eff_cat = v_cat
                    sub_indices = cat_masks_np[v_cat]
                    s_dark = np.ascontiguousarray(f_dark[sub_indices])
                    s_gold = np.ascontiguousarray(f_gold[sub_indices])
                    s_edge = np.ascontiguousarray(f_edge[sub_indices])
                    s_rgb = np.ascontiguousarray(all_rgb[sub_indices])
                    s_alpha = np.ascontiguousarray(all_alpha[sub_indices])
                    s_gids = sub_indices

        for crop in crops:
            scanned += 1
            c32 = card_to_32(crop)
            qv = c32[_MASK_3]
            qv = qv - qv.mean()
            qvn = np.linalg.norm(qv)
            qv = (qv / qvn).astype(np.float32) if qvn > 1e-5 else np.zeros_like(qv, dtype=np.float32)
            cur_vecs.append(qv)

            if prev_mat is not None and float((prev_mat @ qv).max()) >= 0.985:
                continue

            res_d = match_single_card_detailed(
                c32, qv, s_dark, s_gold, s_edge, s_rgb, s_alpha, s_gids,
                all_rgb, all_alpha, family_map, ids, icon_index, top_k=64, crop_img=crop,
            )
            best_global = res_d["best_global"]
            best_score = res_d["best_score"]
            base_sc = res_d["base_score"]
            fam_sec = res_d["fam_second"]
            other_best = res_d["other_best"]
            top_cands = res_d["candidates"]

            matched_iid = ids[best_global]
            info = icon_index[matched_iid]
            passed, reject_reason = evaluate_match_gates(
                best_score=best_score, other_best=other_best, threshold=self.threshold
            )
            if not passed:
                card_owned_flags.append(False)
                cands_um = _augment_unmatched_candidates_cross_cat(
                    top_cands, c32, qv, f_dark, f_gold, f_edge, all_rgb, all_alpha,
                    family_map, ids, icon_index, eff_cat, crop_img=crop,
                )
                page_unmatched.append(
                    {
                        "crop": crop,
                        "q_vec": qv,
                        "source_folder": page_path.parent.name,
                        "detected_category": eff_cat,
                        "source_page": page_path.name,
                        "reason": reject_reason,
                        "candidates": cands_um,
                        "best_guess_id": matched_iid,
                        "best_guess_category": info["category_name"],
                        "best_score": round(best_score, 4),
                    }
                )
                continue

            base_id = str(info["base_id"])
            accept_variant = _should_accept_variant(
                matched_iid, base_id, best_score, base_sc, fam_sec, self.variant_threshold
            )
            # 若原件已在旧衣柜中，且本张图以可靠优势指向未拥有的焕新/进化形态，必须采纳为新形态！
            if (
                not accept_variant
                and matched_iid != base_id
                and matched_iid not in self._existing_owned_icon_ids
                and base_id in self._existing_base_ids
                and best_score >= 0.68
                and (best_score - base_sc) >= 0.012
                and (best_score - fam_sec) >= 0.004
            ):
                accept_variant = True

            chosen_iid = matched_iid if accept_variant else base_id
            # 严格按精确形态 ID 查重：冻结自启动前旧衣柜（新衣服两屏出现绝不误判已有；未拥有焕新/进化绝不误判原件）
            exact_owned = chosen_iid in self._existing_owned_icon_ids
            if exact_owned:
                # 保护：若视觉首选其实是未拥有变体且略微领先原色，仅作保守跳过而不作为换区停机信号
                ambiguous_new_variant = (
                    chosen_iid == base_id
                    and matched_iid != base_id
                    and matched_iid not in self._existing_owned_icon_ids
                    and (best_score - base_sc) >= 0.006
                )
                if not ambiguous_new_variant:
                    card_owned_flags.append(True)
                    if best_score >= 0.72:
                        strong_owned_hits.add(chosen_iid)
                    elif best_score >= 0.64:
                        mid_owned_hits.add(chosen_iid)
                else:
                    card_owned_flags.append(False)
                continue

            card_owned_flags.append(False)
            page_matches.append(
                (
                    matched_iid,
                    best_score,
                    accept_variant,
                    {
                        "crop": crop,
                        "q_vec": qv,
                        "source_folder": page_path.parent.name,
                        "detected_category": eff_cat,
                        "source_page": page_path.name,
                        "candidates": top_cands,
                    },
                )
            )

        total_owned_hits = len(strong_owned_hits | mid_owned_hits)
        tail_both_owned = len(card_owned_flags) >= 2 and card_owned_flags[-1] and card_owned_flags[-2]
        hit_existing = (
            (len(strong_owned_hits) >= 2 and (len(strong_owned_hits) >= 3 or tail_both_owned))
            or (total_owned_hits >= 3 and tail_both_owned)
            or (scanned == 1 and len(strong_owned_hits) >= 1)
        )

        self._inc_prev_vecs[cat_name] = cur_vecs
        with self._lock:
            self._inc_page_results.append(
                {
                    "cat_label": page_path.parent.name,
                    "detected_cat": eff_cat,
                    "pages": 1,
                    "scanned": scanned,
                    "matches": page_matches,
                    "unmatched": page_unmatched,
                }
            )
        return hit_existing

    def cancel(self) -> None:
        """Abort in-flight matching without writing any wardrobe or unmatched files."""
        with self._lock:
            self._futures.clear()
            self._review_futures.clear()
            self._inc_page_results.clear()
        if self._pool:
            try:
                self._pool.shutdown(wait=False, cancel_futures=True)
            except Exception:
                pass
            self._pool = None
        if self._review_pool:
            try:
                self._review_pool.shutdown(wait=False, cancel_futures=True)
            except Exception:
                pass
            self._review_pool = None

    def finalize(self) -> dict[str, Any] | None:
        """等待最后几个在途分区匹配完成，并汇总导出我的衣柜 JSON/CSV 与未匹配汇总。"""
        with self._lock:
            futs = list(self._futures)
            rfuts = list(self._review_futures)
            inc_results = list(self._inc_page_results)
        if not futs and not rfuts and not inc_results:
            if self._pool:
                self._pool.shutdown(wait=False)
            if self._review_pool:
                self._review_pool.shutdown(wait=False)
            return None

        if not self._ready_event.wait(timeout=180):
            raise TimeoutError("matcher initialization timed out")
        if self._load_error is not None:
            if self._pool:
                self._pool.shutdown(wait=False)
            if self._review_pool:
                self._review_pool.shutdown(wait=False)
            raise self._load_error

        folder_results: list[dict[str, Any]] = []
        # 增量模式先按分区聚合再统一做第三环节审查修复，恢复跨页同家族互救能力并修正 folders_scanned 统计
        if inc_results:
            grouped_inc: dict[str, dict[str, Any]] = {}
            for pg_res in inc_results:
                key_cat = str(pg_res.get("detected_cat") or pg_res.get("cat_label") or "")
                grp = grouped_inc.get(key_cat)
                if grp is None:
                    grouped_inc[key_cat] = {
                        "cat_label": pg_res.get("cat_label", key_cat),
                        "detected_cat": key_cat,
                        "pages": int(pg_res.get("pages") or 1),
                        "scanned": int(pg_res.get("scanned") or 0),
                        "matches": list(pg_res.get("matches") or []),
                        "unmatched": list(pg_res.get("unmatched") or []),
                    }
                else:
                    grp["pages"] += int(pg_res.get("pages") or 1)
                    grp["scanned"] += int(pg_res.get("scanned") or 0)
                    grp["matches"].extend(pg_res.get("matches") or [])
                    grp["unmatched"].extend(pg_res.get("unmatched") or [])
            for grp_fres in grouped_inc.values():
                out_inc, rstats = _review_and_repair_folder_result(
                    grp_fres,
                    self._ids,
                    self._icon_index,
                    self._family_map,
                    self._f_dark,
                    self._f_gold,
                    self._f_edge,
                    self._cat_masks_np,
                    existing_base_ids=self._existing_base_ids,
                    existing_owned_icon_ids=self._existing_owned_icon_ids,
                    variant_threshold=self.variant_threshold,
                    all_rgb=self._all_rgb,
                    all_alpha=self._all_alpha,
                )
                folder_results.append(out_inc)
                for k in self._review_stats_total:
                    self._review_stats_total[k] += int(rstats.get(k) or 0)
        deadline = time.monotonic() + 300.0
        if rfuts:
            for _name, rfut in rfuts:
                rem = max(0.5, deadline - time.monotonic())
                try:
                    folder_results.append(rfut.result(timeout=rem))
                except Exception:
                    continue
        else:
            for _name, fut in futs:
                rem = max(0.5, deadline - time.monotonic())
                try:
                    folder_results.append(fut.result(timeout=rem))
                except Exception:
                    continue

        if self._pool:
            self._pool.shutdown(wait=False, cancel_futures=True)
        if self._review_pool:
            self._review_pool.shutdown(wait=False, cancel_futures=True)

        ap = get_account_paths()
        # 无论单区全新录入还是更新录入，始终以现有衣柜为基底（只增不减）
        account_items: dict[str, dict[str, Any]] = json.loads(
            json.dumps(self._existing_wardrobe_items, ensure_ascii=False)
        )
        matched_icon_ids: set[str] = set(self._existing_owned_icon_ids)
        prev_base_cnt = len(account_items)
        prev_variant_cnt = len(matched_icon_ids)
        prev_evo_by_id = {bid: int(it.get("evolution_stage", 0) or 0) for bid, it in account_items.items()}
        prev_glow_by_id = {bid: bool(it.get("glowed_up")) for bid, it in account_items.items()}

        total_cards_scanned, raw_matches_cnt, raw_unmatched_all = _apply_post_gates_and_merge(
            folder_results,
            account_items,
            matched_icon_ids,
            self._clothes_by_id,
            self._icon_index,
            ap.manual_overrides_json,
            self._existing_base_ids,
        )

        _reconcile_wardrobe_invariants(account_items, self._clothes_by_id, matched_icon_ids)
        if prev_evo_by_id or prev_glow_by_id:
            # 防止任何局部/中断/重录扫描导致已有套装进化/焕新状态被意外降级
            for bid, entry in account_items.items():
                if bid in prev_evo_by_id and int(entry.get("evolution_stage", 0) or 0) < prev_evo_by_id[bid]:
                    entry["evolution_stage"] = prev_evo_by_id[bid]
                if bid in prev_glow_by_id and prev_glow_by_id[bid]:
                    entry["glowed_up"] = True
            _reconcile_wardrobe_invariants(account_items, self._clothes_by_id, matched_icon_ids)

        # 单区与更新录入统一保留旧未匹配并按图向量跨会话去重（同卡不重复叠加）
        unmatched_records = _write_unmatched_records(
            ap,
            self.session_dir.name,
            raw_unmatched_all,
            matched_icon_ids,
            self._icon_index,
            preserve_existing=True,
        )

        result_list = sorted(account_items.values(), key=lambda x: (int(x["category_id"]), x["id"]))
        # 若本次因误触瞬间中断导致 0 件匹配且无新增未匹配，且历史已有有效衣柜档案，则不覆盖清空旧档案
        if not result_list and not raw_unmatched_all and ap.my_wardrobe_json.exists():
            return None
        glowed_up_cnt = sum(1 for x in result_list if x["glowed_up"])
        base_plus_glow_cnt = len(result_list) + glowed_up_cnt
        elapsed = time.time() - self._t0

        detected_cats = sorted({
            str(f.get("detected_cat") or "") for f in folder_results if f.get("detected_cat")
        })
        summary = {
            "capture_session": self.session_dir.name,
            "incremental": self.incremental,
            "detected_categories": detected_cats,
            "newly_added_base_count": max(0, len(result_list) - prev_base_cnt),
            "newly_added_variants_count": max(0, len(matched_icon_ids) - prev_variant_cnt),
            "folders_scanned": len(folder_results),
            "matched_clothes_count": len(result_list),
            "glowed_up_count": glowed_up_cnt,
            "base_plus_glow_count": base_plus_glow_cnt,
            "matched_variants_total_count": len(matched_icon_ids),
            "unmatched_count": len(unmatched_records),
            "review_repaired_count": self._review_stats_total["rescued"] + self._review_stats_total["repaired_variant"],
            "review_ignored_count": self._review_stats_total["ignored_base"],
            "total_cards_scanned": total_cards_scanned,
            "raw_crop_matches_count": raw_matches_cnt,
            "elapsed_seconds": round(elapsed, 1),
            "wardrobe": result_list,
        }
        from .io_utils import atomic_write_json
        atomic_write_json(ap.my_wardrobe_json, summary, make_backup=True)
        with ap.my_wardrobe_csv.open("w", encoding="utf-8-sig", newline="") as f:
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
                if item["dye_palettes"]:
                    for tier_pals in item["dye_palettes"].values():
                        for p in tier_pals:
                            if p["name"] not in pal_names:
                                pal_names.append(p["name"])
                writer.writerow(
                    [
                        item["id"], item["name"], item["category_name"],
                        item.get("rarity", ""),
                        item["suit"]["name"] if item["suit"] else "",
                        item["glowed_up"], item["evolution_stage"],
                        " | ".join(item["matched_variants"]),
                        ",".join(str(t) for t in item["tag_ids"]),
                        item["dyeable"], " | ".join(pal_names), item["max_score"],
                    ]
                )
        return summary


def rematch_unmatched(
    threshold: float = 0.62,
    variant_threshold: float = 0.70,
    log_cb: Callable[[str], None] = print,
) -> dict[str, Any]:
    """仅针对当前账号未匹配区域的截图重新执行一次匹配，命中项自动并入我的衣柜并从未匹配区移除。"""
    t0 = time.time()
    ap = get_account_paths()
    if not ap.unmatched_json.is_file():
        return {"ok": True, "total": 0, "matched": 0, "remaining": 0, "message": t_ui("match.no_unmatched")}

    try:
        udata = json.loads(ap.unmatched_json.read_text(encoding="utf-8"))
    except Exception as exc:
        return {"ok": False, "error": t_ui("match.err_read_unmatched", err=exc)}

    prev_session = str(udata.get("capture_session") or "") if isinstance(udata, dict) else ""
    unmatched_items: list[dict[str, Any]] = (
        list(udata.get("items", [])) if isinstance(udata, dict) else (list(udata) if isinstance(udata, list) else [])
    )
    if not unmatched_items:
        return {"ok": True, "total": 0, "matched": 0, "remaining": 0, "message": t_ui("match.no_unmatched")}

    clothes_list = json.loads(CLOTHES_JSON.read_text(encoding="utf-8"))
    clothes_by_id = {str(c["id"]): c for c in clothes_list}
    icon_index = json.loads(ICON_INDEX_JSON.read_text(encoding="utf-8"))
    ids, dark_vecs, gold_vecs, edge_vecs, rgba_mat = build_or_load_cache(
        icon_index, rebuild=False, log_cb=log_cb
    )
    all_rgb = np.ascontiguousarray(rgba_mat[:, :, :, :3], dtype=np.float32)
    all_alpha = np.ascontiguousarray(rgba_mat[:, :, :, 3:4].astype(np.float32) / 255.0)
    cat_masks_tmp: dict[str, list[int]] = {}
    family_map: dict[str, list[int]] = {}
    for idx, iid in enumerate(ids):
        info_i = icon_index[iid]
        cname = info_i["category_name"]
        cat_masks_tmp.setdefault(cname, []).append(idx)
        family_map.setdefault(info_i["base_id"], []).append(idx)
        if "/" in cname:
            prefix, sub = cname.split("/", 1)
            cat_masks_tmp.setdefault(prefix, []).append(idx)
            cat_masks_tmp.setdefault(f"{prefix}_{sub}", []).append(idx)
    cat_to_indices = {k: np.array(v, dtype=np.int64) for k, v in cat_masks_tmp.items()}

    account_items, matched_icon_ids = _load_existing_wardrobe(ap.my_wardrobe_json)
    prev_evo_by_id = {bid: int(it.get("evolution_stage", 0) or 0) for bid, it in account_items.items()}
    prev_glow_by_id = {bid: bool(it.get("glowed_up")) for bid, it in account_items.items()}

    remaining_items: list[dict[str, Any]] = []
    newly_matched = 0

    for u in unmatched_items:
        if not isinstance(u, dict):
            continue
        fname = str(u.get("file") or "")
        from .io_utils import safe_child_file
        crop_path = safe_child_file(ap.unmatched_dir, fname) if fname else None
        if not crop_path or not crop_path.is_file():
            remaining_items.append(u)
            continue

        try:
            with Image.open(crop_path) as im:
                crop = im.convert("RGB")
        except Exception:
            remaining_items.append(u)
            continue

        c32 = card_to_32(crop)
        v = c32[_MASK_3]
        v = v - v.mean()
        n = float(np.linalg.norm(v))
        q_vec = (v / n).astype(np.float32) if n > 1e-5 else np.zeros_like(v, dtype=np.float32)

        det_cat = str(u.get("detected_category") or "").strip()
        sub_gids = cat_to_indices.get(det_cat) if det_cat else None
        if sub_gids is not None and len(sub_gids) > 0:
            res_d = match_single_card_detailed(
                c32,
                q_vec,
                dark_vecs[sub_gids],
                gold_vecs[sub_gids],
                edge_vecs[sub_gids],
                all_rgb[sub_gids],
                all_alpha[sub_gids],
                sub_gids,
                all_rgb,
                all_alpha,
                family_map,
                ids,
                icon_index,
                crop_img=crop,
            )
        else:
            res_d = match_single_card_detailed(
                c32,
                q_vec,
                dark_vecs,
                gold_vecs,
                edge_vecs,
                all_rgb,
                all_alpha,
                None,
                all_rgb,
                all_alpha,
                family_map,
                ids,
                icon_index,
                crop_img=crop,
            )

        best_global = res_d["best_global"]
        best_score = res_d["best_score"]
        base_score = res_d["base_score"]
        fam_second_score = res_d["fam_second"]
        other_best_score = res_d["other_best"]
        top_cands = res_d["candidates"]

        matched_iid = ids[best_global]
        info = icon_index[matched_iid]
        base_id = str(info["base_id"])
        base_cloth = clothes_by_id.get(base_id)

        passed, reject_reason = evaluate_match_gates(
            best_score=best_score, other_best=other_best_score, threshold=threshold
        )
        accept_variant = (
            _should_accept_variant(
                matched_iid, base_id, best_score, base_score, fam_second_score, variant_threshold
            )
            if passed and base_cloth
            else False
        )
        chosen_iid = matched_iid if accept_variant else base_id
        is_glow = bool(accept_variant and info.get("glow_up"))
        evo_stage = int(info.get("evolution_stage", 0) or 0) if accept_variant else 0

        # 孤儿闸（焕新/进化同等）
        if passed and base_cloth and chosen_iid != base_id and base_id not in account_items:
            if best_score < ORPHAN_VARIANT_THRESHOLD:
                passed = False
                reject_reason = "orphan_variant"

        # 手动修正记忆闸
        if passed and base_cloth:
            ov_entries = load_manual_overrides(ap.manual_overrides_json).get("entries") or []
            hit_ov = match_override_entry(ov_entries, base_id, is_glow=is_glow, evo_stage=evo_stage)
            if hit_ov is not None:
                if best_score >= MANUAL_OVERRIDE_THRESHOLD:
                    release_override_on_accept(
                        ap.manual_overrides_json, base_id, glowed_up=is_glow, evolution_stage=evo_stage
                    )
                else:
                    passed = False
                    reject_reason = "manually_removed"

        if passed and base_cloth:
            matched_icon_ids.add(chosen_iid)
            entry = account_items.setdefault(
                base_id,
                {
                    "id": base_id,
                    "name": base_cloth["name"],
                    "category_id": base_cloth["category_id"],
                    "category_name": base_cloth["category_name"],
                    "rarity": base_cloth.get("version"),
                    "suit": base_cloth.get("suit"),
                    "tag_ids": base_cloth.get("tag_ids", []),
                    "owned": True,
                    "glowed_up": False,
                    "evolution_stage": 0,
                    "owned_icon_ids": [],
                    "matched_variants": [],
                    "max_score": 0.0,
                    "dyeable": base_cloth.get("dyeable", False),
                    "dye_palettes": base_cloth.get("dye_palettes"),
                },
            )
            entry["max_score"] = max(float(entry.get("max_score") or 0.0), round(best_score, 4))
            if chosen_iid not in entry["owned_icon_ids"]:
                entry["owned_icon_ids"].append(chosen_iid)
            if accept_variant:
                if is_glow:
                    entry["glowed_up"] = True
                if evo_stage > int(entry.get("evolution_stage", 0) or 0):
                    entry["evolution_stage"] = evo_stage
                if info["variant_name"] not in entry["matched_variants"]:
                    entry["matched_variants"].append(info["variant_name"])
            else:
                if base_cloth["name"] not in entry["matched_variants"]:
                    entry["matched_variants"].append(base_cloth["name"])
            newly_matched += 1
            try:
                crop_path.unlink(missing_ok=True)
            except Exception:
                pass
        else:
            cands_um = _augment_unmatched_candidates_cross_cat(
                top_cands, c32, q_vec, dark_vecs, gold_vecs, edge_vecs, all_rgb, all_alpha,
                family_map, ids, icon_index, det_cat, crop_img=crop,
            )
            updated_u = dict(u)
            updated_u["reason"] = reject_reason or "low_score"
            updated_u["candidates"] = cands_um
            updated_u["best_guess_id"] = matched_iid
            updated_u.pop("best_guess_name", None)
            updated_u["best_guess_category"] = info.get("category_name") or ""
            updated_u["best_score"] = round(best_score, 4)
            remaining_items.append(updated_u)

    newly_ignored = 0
    if remaining_items:
        # 对未通过项追加一次第三环节「审查修复」（利用已有衣柜状态做大偏移救回/原件残影忽略）
        review_in: list[dict[str, Any]] = []
        for idx_r, ru in enumerate(remaining_items):
            fname_r = str(ru.get("file") or "")
            cp_r = safe_child_file(ap.unmatched_dir, fname_r) if fname_r else None
            if cp_r and cp_r.is_file():
                try:
                    with Image.open(cp_r) as im_r:
                        cr_r = im_r.convert("RGB")
                    review_in.append({**ru, "crop": cr_r, "_orig_idx": idx_r, "_crop_path": cp_r})
                    continue
                except Exception:
                    pass
            review_in.append({**ru, "crop": None, "_orig_idx": idx_r, "_crop_path": cp_r})

        out_rev, rstats = _review_and_repair_folder_result(
            {"cat_label": "rematch", "detected_cat": "", "matches": [], "unmatched": review_in},
            ids,
            icon_index,
            family_map,
            dark_vecs,
            gold_vecs,
            edge_vecs,
            cat_to_indices,
            existing_base_ids=set(account_items.keys()),
            existing_owned_icon_ids=set(matched_icon_ids),
            variant_threshold=variant_threshold,
            all_rgb=all_rgb,
            all_alpha=all_alpha,
        )
        kept_indices = {int(x["_orig_idx"]) for x in out_rev.get("unmatched", [])}
        updated_by_idx = {int(x["_orig_idx"]): x for x in out_rev.get("unmatched", [])}

        # 救回的匹配写入衣柜（同样受孤儿闸与手动修正记忆闸约束）
        ov_entries_rev = load_manual_overrides(ap.manual_overrides_json).get("entries") or []
        for m_item in out_rev.get("matches", []):
            m_iid, m_sc, m_acc, _m_meta = _extract_match_tuple(m_item)
            info_m = icon_index.get(m_iid)
            if not info_m:
                continue
            bid_m = str(info_m["base_id"])
            bc_m = clothes_by_id.get(bid_m)
            if not bc_m:
                continue
            chosen_iid = m_iid if m_acc else bid_m
            is_glow_m = bool(m_acc and info_m.get("glow_up"))
            evo_m = int(info_m.get("evolution_stage", 0) or 0) if m_acc else 0
            if chosen_iid != bid_m and bid_m not in account_items and m_sc < ORPHAN_VARIANT_THRESHOLD:
                continue
            if match_override_entry(ov_entries_rev, bid_m, is_glow=is_glow_m, evo_stage=evo_m) is not None:
                if m_sc >= MANUAL_OVERRIDE_THRESHOLD:
                    release_override_on_accept(
                        ap.manual_overrides_json, bid_m, glowed_up=is_glow_m, evolution_stage=evo_m
                    )
                else:
                    continue
            matched_icon_ids.add(chosen_iid)
            entry = account_items.setdefault(
                bid_m,
                {
                    "id": bid_m,
                    "name": bc_m["name"],
                    "category_id": bc_m["category_id"],
                    "category_name": bc_m["category_name"],
                    "rarity": bc_m.get("version"),
                    "suit": bc_m.get("suit"),
                    "tag_ids": bc_m.get("tag_ids", []),
                    "owned": True,
                    "glowed_up": False,
                    "evolution_stage": 0,
                    "owned_icon_ids": [],
                    "matched_variants": [],
                    "max_score": 0.0,
                    "dyeable": bc_m.get("dyeable", False),
                    "dye_palettes": bc_m.get("dye_palettes"),
                },
            )
            entry["max_score"] = max(float(entry.get("max_score") or 0.0), round(m_sc, 4))
            if chosen_iid not in entry["owned_icon_ids"]:
                entry["owned_icon_ids"].append(chosen_iid)
            if m_acc:
                if info_m["glow_up"]:
                    entry["glowed_up"] = True
                if info_m["evolution_stage"] > int(entry.get("evolution_stage", 0) or 0):
                    entry["evolution_stage"] = info_m["evolution_stage"]
                if info_m["variant_name"] not in entry["matched_variants"]:
                    entry["matched_variants"].append(info_m["variant_name"])
            else:
                if bc_m["name"] not in entry["matched_variants"]:
                    entry["matched_variants"].append(bc_m["name"])
            newly_matched += 1

        new_rem: list[dict[str, Any]] = []
        for idx_r, ru in enumerate(remaining_items):
            if idx_r in kept_indices:
                ux = updated_by_idx[idx_r]
                clean_u = {k: v for k, v in ux.items() if k not in ("crop", "q_vec", "_orig_idx", "_crop_path")}
                new_rem.append(clean_u)
            else:
                fname_r = str(ru.get("file") or "")
                cp_r = safe_child_file(ap.unmatched_dir, fname_r) if fname_r else None
                if cp_r and cp_r.is_file():
                    try:
                        cp_r.unlink(missing_ok=True)
                    except Exception:
                        pass
        newly_ignored = int(rstats.get("ignored_base") or 0)
        remaining_items = new_rem

    if newly_matched > 0:
        _reconcile_wardrobe_invariants(account_items, clothes_by_id, matched_icon_ids)
        if prev_evo_by_id or prev_glow_by_id:
            for bid, entry in account_items.items():
                if bid in prev_evo_by_id and int(entry.get("evolution_stage", 0) or 0) < prev_evo_by_id[bid]:
                    entry["evolution_stage"] = prev_evo_by_id[bid]
                if bid in prev_glow_by_id and prev_glow_by_id[bid]:
                    entry["glowed_up"] = True
            _reconcile_wardrobe_invariants(account_items, clothes_by_id, matched_icon_ids)

        result_list = sorted(account_items.values(), key=lambda x: (int(x["category_id"]), x["id"]))
        glowed_up_cnt = sum(1 for x in result_list if x["glowed_up"])
        base_plus_glow_cnt = len(result_list) + glowed_up_cnt

        prev_summary: dict[str, Any] = {}
        if ap.my_wardrobe_json.is_file():
            try:
                prev_summary = json.loads(ap.my_wardrobe_json.read_text(encoding="utf-8"))
            except Exception:
                prev_summary = {}

        summary = {
            **prev_summary,
            "capture_session": prev_summary.get("capture_session") or prev_session,
            "matched_clothes_count": len(result_list),
            "glowed_up_count": glowed_up_cnt,
            "base_plus_glow_count": base_plus_glow_cnt,
            "matched_variants_total_count": len(matched_icon_ids),
            "unmatched_count": len(remaining_items),
            "wardrobe": result_list,
        }
        from .io_utils import atomic_write_json
        atomic_write_json(ap.my_wardrobe_json, summary, make_backup=True)

        csv_tmp = ap.my_wardrobe_csv.with_name(f"{ap.my_wardrobe_csv.name}.tmp")
        with csv_tmp.open("w", encoding="utf-8-sig", newline="") as f:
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
                        item["suit"]["name"] if item.get("suit") else "",
                        item.get("glowed_up", False), item.get("evolution_stage", 0),
                        " | ".join(item.get("matched_variants") or []),
                        ",".join(str(t) for t in (item.get("tag_ids") or [])),
                        item.get("dyeable", False), " | ".join(pal_names), item.get("max_score", 0),
                    ]
                )
        os.replace(csv_tmp, ap.my_wardrobe_csv)

    from .io_utils import atomic_write_json
    atomic_write_json(
        ap.unmatched_json,
        {
            "capture_session": prev_session,
            "count": len(remaining_items),
            "items": remaining_items,
        },
    )

    elapsed = round(time.time() - t0, 1)
    msg = t_ui(
        "match.rematch_done",
        secs=f"{elapsed:.1f}",
        total=len(unmatched_items),
        matched=newly_matched,
        remaining=len(remaining_items),
    )
    log_cb(msg)
    return {
        "ok": True,
        "total": len(unmatched_items),
        "matched": newly_matched,
        "remaining": len(remaining_items),
        "elapsed_seconds": elapsed,
        "message": msg,
    }


# ==================== 单区双库自动识区缓存（服装 23 区 + 妆容 5 单品子区） ====================
_PROBE_CACHE_LOCK = threading.Lock()
_PROBE_CLOTH_CACHE: dict[str, Any] | None = None


def _get_probe_cloth_cache() -> dict[str, Any]:
    global _PROBE_CLOTH_CACHE
    with _PROBE_CACHE_LOCK:
        if _PROBE_CLOTH_CACHE is not None:
            return _PROBE_CLOTH_CACHE
        icon_index = json.loads(ICON_INDEX_JSON.read_text(encoding="utf-8"))
        ids, f_dark, f_gold, f_edge, rgba_mat = build_or_load_cache(
            icon_index, rebuild=False, log_cb=lambda _s: None
        )
        all_rgb = np.ascontiguousarray(rgba_mat[:, :, :, :3], dtype=np.float32)
        all_alpha = np.ascontiguousarray(rgba_mat[:, :, :, 3:4].astype(np.float32) / 255.0)
        family_map: dict[str, list[int]] = {}
        for idx, iid in enumerate(ids):
            family_map.setdefault(icon_index[iid]["base_id"], []).append(idx)
        _PROBE_CLOTH_CACHE = {
            "icon_index": icon_index,
            "ids": ids,
            "f_dark": f_dark,
            "f_gold": f_gold,
            "f_edge": f_edge,
            "all_rgb": all_rgb,
            "all_alpha": all_alpha,
            "family_map": family_map,
        }
        return _PROBE_CLOTH_CACHE


def detect_single_region_from_image(
    first_panel: Image.Image,
    max_cards: int = 9,
) -> dict[str, Any]:
    """
    强制单区录入开录前自动识区（服装 23 区 + 妆容 5 单品子区联合视觉投票）：
    - 绝不滑动或点击侧边栏，只看首屏卡片网格；
    - 同时对服装总库与妆容总库做前 max_cards 张卡片投票；
    - 仅当某个具体分区得票占比与平均置信度均达标且明显领先竞争分区时返回 ok=True，否则返回 ok=False 绝不瞎猜。
    """
    try:
        rgb_im = first_panel.convert("RGB")
        w, h = rgb_im.size
        col_spans = detect_3_columns_from_image(rgb_im) if h > w * 1.1 else None
        crops = slice_cards_from_page(rgb_im, col_spans=col_spans, is_only_page=True)
        if not crops:
            return {"ok": False, "reason": "no_cards", "cards": 0}

        sample_crops = crops[:max_cards]
        n_sample = len(sample_crops)

        # 1. 服装库视觉投票
        cc = _get_probe_cloth_cache()
        cloth_votes: dict[str, list[float]] = {}
        for crop in sample_crops:
            c32 = card_to_32(crop)
            qv = c32[_MASK_3]
            qv = qv - qv.mean()
            qvn = float(np.linalg.norm(qv))
            qv = (qv / qvn).astype(np.float32) if qvn > 1e-5 else np.zeros_like(qv, dtype=np.float32)
            rd = match_single_card_detailed(
                c32, qv,
                cc["f_dark"], cc["f_gold"], cc["f_edge"],
                cc["all_rgb"], cc["all_alpha"], None,
                cc["all_rgb"], cc["all_alpha"],
                cc["family_map"], cc["ids"], cc["icon_index"],
                top_k=96, crop_img=None, enable_128=False,
            )
            sc = float(rd["best_score"])
            if sc >= 0.62:
                cname = str(cc["icon_index"][cc["ids"][rd["best_global"]]]["category_name"])
                cloth_votes.setdefault(cname, []).append(sc)

        # 2. 妆容库视觉投票
        from . import makeup_matcher as _mm

        mk_votes = _mm.vote_makeup_category_from_crops(sample_crops)

        # 3. 联合排名（按 sum(score^2) 竞争，服装与妆容同台比拼）
        ranked: list[tuple[float, str, str, list[float]]] = []
        for cname, scs in cloth_votes.items():
            ranked.append((sum(s * s for s in scs), "cloth", cname, scs))
        for mcat, scs in mk_votes.items():
            ranked.append((sum(s * s for s in scs), "makeup", mcat, scs))

        if not ranked:
            return {"ok": False, "reason": "low_confidence", "cards": n_sample}

        ranked.sort(key=lambda x: x[0], reverse=True)
        win_w, win_kind, win_cat, win_scs = ranked[0]
        sec_w = ranked[1][0] if len(ranked) > 1 else 0.0
        avg_sc = float(sum(win_scs) / len(win_scs))
        ratio = float(len(win_scs) / max(1, n_sample))

        # 核对闸门：单卡需高置信 >=0.74；多卡需占比 >=0.50 且均分 >=0.68 且显著领先第二分区
        min_ok = (
            (n_sample == 1 and avg_sc >= 0.74 and (sec_w == 0.0 or win_w >= sec_w * 1.15))
            or (
                n_sample >= 2
                and len(win_scs) >= max(2, int(np.ceil(n_sample * 0.50)))
                and avg_sc >= 0.68
                and (sec_w == 0.0 or win_w >= sec_w * 1.35)
            )
        )
        if not min_ok:
            return {
                "ok": False,
                "reason": "ambiguous_section",
                "cards": n_sample,
                "best_guess_kind": win_kind,
                "best_guess_category": win_cat,
                "confidence": round(avg_sc, 4),
                "ratio": round(ratio, 3),
            }

        section_key = f"妆容/{win_cat}" if win_kind == "makeup" else win_cat
        return {
            "ok": True,
            "kind": win_kind,
            "category": win_cat,
            "section_key": section_key,
            "cards": n_sample,
            "votes": len(win_scs),
            "ratio": round(ratio, 3),
            "confidence": round(avg_sc, 4),
        }
    except Exception as exc:
        logger.warning("detect_single_region_from_image failed: %s", exc)
        return {"ok": False, "reason": "error", "error": str(exc)}
