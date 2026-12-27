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
from .fingerprints import (
    OwnedFingerprintIndex,
    encode_card_fingerprint,
    get_assigned_base_ids,
    load_fingerprints,
    srgb_to_lab,
    upsert_fingerprints,
)
from .i18n import t_ui
from .image_pack import list_image_stems, open_pil_image
from .overrides import (
    load_manual_overrides,
    match_override_entry,
    release_override_on_accept,
)
from .sequence_align import QualitySequenceAligner, make_cloth_sort_key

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

# ==================== 动态原生分辨率全色域 CIE Lab 跨家族精排（v1.3.1 CAL 校准参数） ====================
# CAL 集（941 困难卡 + 169 易混淆对 + 袜子/发型/饰品）五线索拟合权重：
# [res_ncc, edge_ncc, shape_dice, lab_pix_sim, lab_chr_sim]
_W_NATIVE_CLOTH = np.array([0.4532, 0.2146, 0.1037, 0.1357, 0.0928], dtype=np.float32)
# 阶段 2 -> 阶段 1 统一标尺仿射校准（正样本 + 竞争次优家族均衡拟合，消除人工抬分并保持跨路径可比）
_AFFINE_NATIVE_CLOTH = (0.6115, 0.4401)
# 兼容旧符号（eval_matcher / 外部测试可能引用）
_SZ128 = 128
_W128 = _W_NATIVE_CLOTH

# 分品类档位参数（大件 vs 饰品 vs 妆容不共用同一条线，均由 CAL 集拟合标定）
CATEGORY_TIER_CONFIGS: dict[str, dict[str, float]] = {
    "large": {
        "threshold": 0.62,
        "gap_hi": 0.80,
        "gap_min": 0.035,
        "tie_gap_min": 0.008,
        "rescue_score": 0.56,
        "rescue_gap": 0.065,
        "trigger_native_score": 0.80,
        "trigger_native_gap": 0.050,
    },
    "accessory": {
        "threshold": 0.64,
        "gap_hi": 0.84,
        "gap_min": 0.040,
        "tie_gap_min": 0.008,
        "rescue_score": 0.58,
        "rescue_gap": 0.070,
        "trigger_native_score": 0.82,
        "trigger_native_gap": 0.055,
    },
    "makeup": {
        "threshold": 0.64,
        "gap_hi": 0.82,
        "gap_min": 0.030,
        "tie_gap_min": 0.008,
        "rescue_score": 0.58,
        "rescue_gap": 0.060,
        "trigger_native_score": 0.82,
        "trigger_native_gap": 0.045,
    },
}

# 默认阈值常数（保持与旧接口完全兼容）
TRIGGER_128_SCORE = CATEGORY_TIER_CONFIGS["large"]["trigger_native_score"]
TRIGGER_128_GAP = CATEGORY_TIER_CONFIGS["large"]["trigger_native_gap"]
GAP_GATE_HI = CATEGORY_TIER_CONFIGS["large"]["gap_hi"]
GAP_GATE_MIN = CATEGORY_TIER_CONFIGS["large"]["gap_min"]
TIE_GAP_MIN = 0.008
ORPHAN_VARIANT_THRESHOLD = 0.85
MANUAL_OVERRIDE_THRESHOLD = 0.90


def get_category_tier(category: str = "") -> str:
    cat = str(category or "").strip()
    if cat.startswith("饰品") or cat.lower() == "accessory":
        return "accessory"
    if cat in ("底妆", "眉妆", "睫毛", "美瞳", "唇妆") or cat.startswith("妆容") or cat.lower() == "makeup":
        return "makeup"
    return "large"


def get_tier_config(category: str = "") -> dict[str, float]:
    return CATEGORY_TIER_CONFIGS[get_category_tier(category)]


_NATIVE_MASK_LOCK = threading.Lock()
_NATIVE_MASK_CACHE: dict[int, tuple[tuple[np.ndarray, np.ndarray, np.ndarray], tuple[np.ndarray, np.ndarray, np.ndarray]]] = {}


def _get_native_masks(sz: int) -> tuple[tuple[np.ndarray, np.ndarray, np.ndarray], tuple[np.ndarray, np.ndarray, np.ndarray]]:
    """按动态分辨率生成并缓存角标屏蔽掩码（比例与 _M_V6 / _M_V6_NOINFO 完全一致）。"""
    with _NATIVE_MASK_LOCK:
        cached = _NATIVE_MASK_CACHE.get(sz)
        if cached is not None:
            return cached
    m = np.ones((sz, sz), dtype=bool)
    m[: max(1, int(round(sz * 6 / 32))), :] = False
    m[-max(1, int(round(sz * 2 / 32))) :, :] = False
    bdr = max(1, int(round(sz * 1 / 32)))
    m[:, :bdr] = False
    m[:, -bdr:] = False
    m[int(round(sz * 10 / 32)) :, int(round(sz * 24 / 32)) :] = False
    m[int(round(sz * 15 / 32)) :, int(round(sz * 23 / 32)) :] = False
    m[int(round(sz * 21 / 32)) :, : int(round(sz * 9 / 32))] = False
    m_ni = m.copy()
    m_ni[: int(round(sz * 12 / 32)), : int(round(sz * 11 / 32))] = False
    res = (
        (m, np.repeat(m[:, :, None], 3, axis=2), m.astype(np.float32)),
        (m_ni, np.repeat(m_ni[:, :, None], 3, axis=2), m_ni.astype(np.float32)),
    )
    with _NATIVE_MASK_LOCK:
        _NATIVE_MASK_CACHE[sz] = res
    return res


_RGBA_NATIVE_LOCK = threading.Lock()
_RGBA_NATIVE_CACHE: OrderedDict[tuple[str, str, int], tuple[np.ndarray, np.ndarray, np.ndarray, np.ndarray, int]] = OrderedDict()
# 64 条上限：256px RGBA 单条约 0.6MB（另含 Lab/掩码数组），64 条约数十 MB 量级，低内存机器更稳。
_RGBA_NATIVE_MAX = 64
_RGBA_NATIVE_MISSING_LOGGED: set[tuple[str, str]] = set()


def _load_rgba_native(
    iid: str,
    req_sz: int,
    pack: str = "clothes",
) -> tuple[np.ndarray, np.ndarray, np.ndarray, np.ndarray, int] | None:
    """
    按需以动态原生分辨率读取图库 RGBA 图标并 LRU 缓存：
    - 上限严格取 min(req_sz, icon_w, icon_h, 256)，绝不做无信息放大；
    - 单次解码同步输出原生视图与 64px 对齐视图，缺图记日志安全降级。
    """
    cap_sz = max(32, min(int(req_sz), 256))
    key = (pack, iid, cap_sz)
    with _RGBA_NATIVE_LOCK:
        cached = _RGBA_NATIVE_CACHE.get(key)
        if cached is not None:
            _RGBA_NATIVE_CACHE.move_to_end(key)
            return cached
    im = open_pil_image(pack, f"{iid}.webp")
    if im is None:
        mkey = (pack, iid)
        if mkey not in _RGBA_NATIVE_MISSING_LOGGED:
            _RGBA_NATIVE_MISSING_LOGGED.add(mkey)
            logger.warning("Native template missing for %s/%s; falling back to Stage 1 score", pack, iid)
        return None
    try:
        with im:
            rgba_im = im.convert("RGBA")
            iw, ih = rgba_im.size
            eff_sz = max(32, min(cap_sz, iw, ih, 256))
            if rgba_im.size != (eff_sz, eff_sz):
                rgba_im = rgba_im.resize((eff_sz, eff_sz), Image.Resampling.BILINEAR)
            arr = np.asarray(rgba_im, dtype=np.float32)
            aln_sz = min(eff_sz, 64)
            if eff_sz == aln_sz:
                arr_a = arr
            else:
                arr_a = np.asarray(
                    rgba_im.resize((aln_sz, aln_sz), Image.Resampling.BILINEAR),
                    dtype=np.float32,
                )
        res = (
            np.ascontiguousarray(arr[:, :, :3], dtype=np.float32),
            np.ascontiguousarray(arr[:, :, 3:4] * (1.0 / 255.0), dtype=np.float32),
            np.ascontiguousarray(arr_a[:, :, :3], dtype=np.float32),
            np.ascontiguousarray(arr_a[:, :, 3:4] * (1.0 / 255.0), dtype=np.float32),
            eff_sz,
        )
    except Exception as exc:
        logger.warning("Native template decode failed for %s/%s (%s); falling back", pack, iid, exc)
        return None
    with _RGBA_NATIVE_LOCK:
        _RGBA_NATIVE_CACHE[key] = res
        _RGBA_NATIVE_CACHE.move_to_end(key)
        while len(_RGBA_NATIVE_CACHE) > _RGBA_NATIVE_MAX:
            _RGBA_NATIVE_CACHE.popitem(last=False)
    return res


def _estimate_col_bg_dyn(arr: np.ndarray) -> np.ndarray:
    """动态分辨率逐列 35 分位底色估计并水平平滑，消除竖向星光/背景渐变。"""
    sz = arr.shape[0]
    y0 = max(1, int(round(sz * 6 / 32)))
    y1 = max(y0 + 2, int(round(sz * 25 / 32)))
    stride = 2 if (y1 - y0) >= 64 else 1
    band = arr[y0:y1:stride, :, :]
    col_bg = np.percentile(band, 35, axis=0)
    rad = max(2, int(round(sz * 4 / 128)))
    pad = np.pad(col_bg, ((rad, rad), (0, 0)), mode="edge")
    win = 2 * rad + 1
    sm = np.zeros_like(col_bg)
    for i in range(win):
        sm += pad[i : i + sz]
    sm *= 1.0 / win
    return sm.reshape(1, sz, 3).astype(np.float32)


def _scale_card_dyn(crop_img: Image.Image, sz: int, scale: float) -> np.ndarray:
    rgb = crop_img.convert("RGB")
    if abs(scale - 1.0) < 1e-4:
        if rgb.size == (sz, sz):
            return np.asarray(rgb, dtype=np.float32)
        return np.asarray(rgb.resize((sz, sz), Image.Resampling.BILINEAR), dtype=np.float32)
    tw = max(16, int(round(sz * scale)))
    th = max(16, int(round(sz * scale)))
    arr = np.asarray(rgb.resize((tw, th), Image.Resampling.BILINEAR), dtype=np.float32)
    if scale > 1.0:
        x0 = (tw - sz) // 2
        y0 = (th - sz) // 2
        return np.ascontiguousarray(arr[y0 : y0 + sz, x0 : x0 + sz, :])
    out = np.empty((sz, sz, 3), dtype=np.float32)
    x0 = (sz - tw) // 2
    y0 = (sz - th) // 2
    bg_fill = (
        np.median(arr[max(1, th // 6) : -max(1, th // 6), : max(2, tw // 24), :].reshape(-1, 3), axis=0)
        if th > 16
        else np.array([72.0, 74.0, 102.0], dtype=np.float32)
    )
    out[:, :, :] = bg_fill
    out[y0 : y0 + th, x0 : x0 + tw, :] = arr
    return out


def _score_candidates_native_lab(
    crop_img: Image.Image,
    cand_iids: list[str],
    has_info: bool,
    *,
    pack: str = "clothes",
    weights: np.ndarray = _W_NATIVE_CLOTH,
    affine: tuple[float, float] = _AFFINE_NATIVE_CLOTH,
    fallback_scores: dict[str, float] | None = None,
) -> dict[str, float]:
    """
    动态原生分辨率全色域 CIE L*a*b* 跨家族精排（v1.3.1）：
    - 分辨率动态适配用户实际截图单卡像素与图库 256px 中较小者，不做无信息放大；
    - 阶段 1：64px 快速移位（8 方向）+ Top-6 缩放（0.97 / 1.00 / 1.03）对齐；
    - 阶段 2：原生分辨率逐像素 5 线索融合：
      [res_ncc, edge_ncc, shape_dice, 全色域 Alpha 加权 Lab ΔE 相似度, 全色域 Alpha 加权 Lab ΔC 色度相似度]
      全部前景像素原生 8-bit 进 D65 CIE Lab 比色，不做色彩量化或压色；
    - 阶段 3：套用 CAL 均衡仿射校准映射到阶段 1 统一标尺，保证分数跨路径直接可比。
    """
    cw, ch = crop_img.size
    req_sz = max(32, min(cw, ch, 256))
    best_sc: dict[str, float] = {}
    valid_iids: list[str] = []
    rgb_n_l: list[np.ndarray] = []
    alp_n_l: list[np.ndarray] = []
    rgb_a_l: list[np.ndarray] = []
    alp_a_l: list[np.ndarray] = []
    nat_sz = req_sz

    for iid in cand_iids:
        item = _load_rgba_native(iid, req_sz, pack=pack)
        if item is None:
            if fallback_scores and iid in fallback_scores:
                best_sc[iid] = float(fallback_scores[iid])
            continue
        rn, an, ra, aa, esz = item
        if esz < nat_sz:
            nat_sz = esz
        valid_iids.append(iid)
        rgb_n_l.append(rn)
        alp_n_l.append(an)
        rgb_a_l.append(ra)
        alp_a_l.append(aa)

    if not valid_iids:
        return best_sc

    aln_sz = rgb_a_l[0].shape[0]
    (m_a, m3_a, _mf_a) = _get_native_masks(aln_sz)[1 if has_info else 0]
    (m_n, m3_n, mf_n) = _get_native_masks(nat_sz)[1 if has_info else 0]

    rgbs_a = np.stack(rgb_a_l, axis=0)
    alps_a = np.stack(alp_a_l, axis=0)
    n_v = len(valid_iids)

    c_a0 = _scale_card_dyn(crop_img, aln_sz, 1.0)
    bg_a0 = _estimate_col_bg_dyn(c_a0)

    def _quick_align(c_arr: np.ndarray, bg_c: np.ndarray, r_sub: np.ndarray, a_sub: np.ndarray) -> np.ndarray:
        comp = r_sub * a_sub + bg_c[None, :, :, :] * (1.0 - a_sub)
        c_res = comp - bg_c[None, :, :, :]
        q_res = c_arr - bg_c
        qv = q_res[m3_a]
        qv = qv - qv.mean()
        qn = float(np.linalg.norm(qv))
        if qn > 1e-5:
            qv = qv / qn
        cv = c_res[:, m3_a]
        cv = cv - cv.mean(axis=1, keepdims=True)
        cn = np.linalg.norm(cv, axis=1)
        rncc = np.where(cn > 1e-5, (cv @ qv) / np.maximum(cn, 1e-5), 0.0)
        qe = _grad_mag(q_res.mean(axis=2))[m_a]
        qe = qe - qe.mean()
        qen = float(np.linalg.norm(qe))
        if qen > 1e-5:
            qe = qe / qen
        ce = _grad_mag(c_res.mean(axis=3))[:, m_a]
        ce = ce - ce.mean(axis=1, keepdims=True)
        cen = np.linalg.norm(ce, axis=1)
        encc = np.where(cen > 1e-5, (ce @ qe) / np.maximum(cen, 1e-5), 0.0)
        return (0.65 * rncc + 0.35 * encc).astype(np.float32)

    best_s = _quick_align(c_a0, bg_a0, rgbs_a, alps_a)
    best_sh: list[tuple[int, int]] = [(0, 0)] * n_v
    best_sc_fac: list[float] = [1.0] * n_v

    for dx, dy in ((-2, 0), (2, 0), (0, -2), (0, 2), (-1, -1), (1, -1), (-1, 1), (1, 1)):
        ss = _quick_align(_shift_card(c_a0, dx, dy), bg_a0, rgbs_a, alps_a)
        imp = ss > best_s
        if np.any(imp):
            for idx_i in np.flatnonzero(imp):
                ii = int(idx_i)
                best_s[ii] = ss[ii]
                best_sh[ii] = (dx, dy)

    top_idxs = [int(i) for i in np.argsort(best_s)[::-1][: min(6, n_v)]]
    for sc_f in (0.97, 1.03):
        c_as = _scale_card_dyn(crop_img, aln_sz, sc_f)
        bg_as = _estimate_col_bg_dyn(c_as)
        by_sh: dict[tuple[int, int], list[int]] = {}
        for ii in top_idxs:
            by_sh.setdefault(best_sh[ii], []).append(ii)
        for (dx, dy), sub_iis in by_sh.items():
            sub_arr = np.array(sub_iis, dtype=np.int32)
            ss = _quick_align(_shift_card(c_as, dx, dy), bg_as, rgbs_a[sub_arr], alps_a[sub_arr])
            for lk, ii in enumerate(sub_iis):
                if ss[lk] > best_s[ii]:
                    best_s[ii] = ss[lk]
                    best_sc_fac[ii] = sc_f

    ratio = nat_sz / float(max(aln_sz, 1))
    base_nat: dict[float, tuple[np.ndarray, np.ndarray]] = {}
    aligned_nat: dict[tuple[float, int, int], tuple[np.ndarray, np.ndarray, np.ndarray, np.ndarray, float, np.ndarray]] = {}
    aff_a, aff_b = float(affine[0]), float(affine[1])
    w0, w1, w2, w3, w4 = (float(weights[0]), float(weights[1]), float(weights[2]), float(weights[3]), float(weights[4]))

    for ii, iid in enumerate(valid_iids):
        rgb_n = rgb_n_l[ii]
        alp_n = alp_n_l[ii]
        if rgb_n.shape[0] != nat_sz:
            # 极罕见混尺图标：降采样至统一 nat_sz
            im_r = Image.fromarray(np.clip(rgb_n, 0, 255).astype(np.uint8)).resize((nat_sz, nat_sz), Image.Resampling.BILINEAR)
            im_a = Image.fromarray(np.clip(alp_n[:, :, 0] * 255.0, 0, 255).astype(np.uint8)).resize((nat_sz, nat_sz), Image.Resampling.BILINEAR)
            rgb_n = np.asarray(im_r, dtype=np.float32)
            alp_n = np.asarray(im_a, dtype=np.float32)[:, :, None] * (1.0 / 255.0)

        sc_f = best_sc_fac[ii]
        dx_n = int(round(best_sh[ii][0] * ratio))
        dy_n = int(round(best_sh[ii][1] * ratio))
        if sc_f not in base_nat:
            cn0 = _scale_card_dyn(crop_img, nat_sz, sc_f)
            bgn0 = _estimate_col_bg_dyn(cn0)
            base_nat[sc_f] = (cn0, bgn0)
        akey = (sc_f, dx_n, dy_n)
        if akey not in aligned_nat:
            cn0, bgn0 = base_nat[sc_f]
            c_al = _shift_card(cn0, dx_n, dy_n)
            q_res = c_al - bgn0
            qv = q_res[m3_n]
            qv = qv - qv.mean()
            qn = float(np.linalg.norm(qv))
            if qn > 1e-5:
                qv = qv / qn
            qe = _grad_mag(q_res.mean(axis=2))[m_n]
            qe = qe - qe.mean()
            qen = float(np.linalg.norm(qe))
            if qen > 1e-5:
                qe = qe / qen
            q_fg = np.clip((np.abs(q_res).mean(axis=2) - 12.0) / 36.0, 0.0, 1.0) * mf_n
            q_fg_sum = float(q_fg.sum())
            q_lab_m = srgb_to_lab(c_al[m_n])
            aligned_nat[akey] = (bgn0, qv, qe, q_fg, q_fg_sum, q_lab_m)

        bgn0, qv, qe, q_fg, q_fg_sum, q_lab_m = aligned_nat[akey]
        comp = rgb_n * alp_n + bgn0 * (1.0 - alp_n)
        c_res = comp - bgn0

        cv = c_res[m3_n]
        cv = cv - cv.mean()
        cn = float(np.linalg.norm(cv))
        res_ncc = float((cv @ qv) / cn) if cn > 1e-5 else 0.0

        ce = _grad_mag(c_res.mean(axis=2))[m_n]
        ce = ce - ce.mean()
        cen = float(np.linalg.norm(ce))
        edge_ncc = float((ce @ qe) / cen) if cen > 1e-5 else 0.0

        a2d = alp_n[:, :, 0]
        fg_w = a2d * mf_n
        w_sum = float(fg_w.sum())
        inter = float(np.minimum(fg_w, q_fg).sum())
        denom = w_sum + q_fg_sum
        shape_dice = float((2.0 * inter) / max(denom, 1e-5)) if denom > 20.0 else 0.0

        # 全色域原生 8-bit Alpha 加权 CIE L*a*b* 比色（仅算 fg_m > 0 像素，数学等价且更快）
        fg_m = fg_w[m_n]
        nz = fg_m > 1e-3
        if w_sum > 20.0 and np.any(nz):
            c_lab_nz = srgb_to_lab(comp[m_n][nz])
            d_lab = q_lab_m[nz] - c_lab_nz
            de = np.sqrt((d_lab * d_lab).sum(axis=1))
            dc = np.sqrt(d_lab[:, 1] * d_lab[:, 1] + d_lab[:, 2] * d_lab[:, 2])
            w_nz = fg_m[nz]
            w_nz_sum = float(w_nz.sum())
            mean_de = float((de * w_nz).sum() / max(w_nz_sum, 1e-5))
            mean_dc = float((dc * w_nz).sum() / max(w_nz_sum, 1e-5))
            lab_pix_sim = float(np.clip(1.0 - mean_de / 48.0, 0.0, 1.0))
            lab_chr_sim = float(np.clip(1.0 - mean_dc / 36.0, 0.0, 1.0))
        else:
            lab_pix_sim = 0.0
            lab_chr_sim = 0.0

        raw_s = w0 * res_ncc + w1 * edge_ncc + w2 * shape_dice + w3 * lab_pix_sim + w4 * lab_chr_sim
        best_sc[iid] = float(np.clip(aff_a * raw_s + aff_b, 0.0, 1.0))

    return best_sc


def _score_candidates_128_aligned(
    crop_img: Image.Image,
    cand_iids: list[str],
    has_info: bool,
    fallback_scores: dict[str, float] | None = None,
) -> dict[str, float]:
    """兼容旧函数名：统一路由至动态原生分辨率全色域 CIE Lab 跨家族精排。"""
    return _score_candidates_native_lab(
        crop_img,
        cand_iids,
        has_info=has_info,
        pack="clothes",
        weights=_W_NATIVE_CLOTH,
        affine=_AFFINE_NATIVE_CLOTH,
        fallback_scores=fallback_scores,
    )


def evaluate_match_gates(
    best_score: float,
    other_best: float,
    threshold: float | None = None,
    gap_hi: float | None = None,
    gap_min: float | None = None,
    *,
    category: str = "",
    tie_gap_min: float | None = None,
) -> tuple[bool, str]:
    """
    统一分品类准入闸门（差距闸 + 近乎平局闸优先于低分救回，所有录入与重匹路径共用）：
    0. 近乎平局保护：若 gap < tie_gap_min（如像素完全一致的跨家族件），无论高分与否一律拒收 'ambiguous'；
    1. 差距闸：best_score < gap_hi 且 gap < gap_min -> 拒收 'ambiguous'；
    2. 分数线：best_score >= eff_thr 或 高优势救回 (best_score >= rescue_score 且 gap >= rescue_gap) -> 通过；
    3. 其余 -> 拒收 'low_score'。
    """
    tcfg = get_tier_config(category)
    # 不降分数线换召回：外部传入默认 0.62 时，饰品/妆容档位仍按不低于本档门槛执行
    eff_thr = max(float(threshold), tcfg["threshold"]) if threshold is not None else tcfg["threshold"]
    eff_gap_hi = float(gap_hi) if gap_hi is not None else tcfg["gap_hi"]
    eff_gap_min = float(gap_min) if gap_min is not None else tcfg["gap_min"]
    eff_tie = float(tie_gap_min) if tie_gap_min is not None else tcfg["tie_gap_min"]
    rescue_sc = tcfg["rescue_score"]
    rescue_gp = tcfg["rescue_gap"]

    gap = float(best_score) - float(other_best)
    if gap < eff_tie:
        return False, "ambiguous"
    if best_score < eff_gap_hi and gap < eff_gap_min:
        return False, "ambiguous"
    in_cat_rescue = best_score >= rescue_sc and gap >= rescue_gp
    if best_score >= eff_thr or in_cat_rescue:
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

    detected_cells: list[tuple[int, int, Image.Image]] = []
    for col_idx, (cx0, cx1) in enumerate(col_spans):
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
                    detected_cells.append(
                        (
                            int(iy0),
                            col_idx,
                            im_rgb.crop((cx0 + 2 + inset, iy0 + inset, cx1 - 2 - inset, iy1 - inset)),
                        )
                    )
                y = yb_rel + int(cw * 0.90)
            else:
                y += 1

    # 按游戏真实网格阅读顺序（从上到下逐行、行内从左到右）聚类排序，确保序列对齐与尾卡判断顺序正确
    detected_cells.sort(key=lambda item: (item[0], item[1]))
    row_tol = max(12.0, inner_side * 0.45)
    rows: list[list[tuple[int, int, Image.Image]]] = []
    for item in detected_cells:
        if rows and abs(item[0] - rows[-1][0][0]) <= row_tol:
            rows[-1].append(item)
        else:
            rows.append([item])
    cells: list[Image.Image] = []
    for row in rows:
        row.sort(key=lambda item: item[1])
        for _, _, cell_img in row:
            cells.append(cell_img)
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
    category: str = "",
    enable_128: bool = True,
    trigger_128_score: float | None = None,
    trigger_128_gap: float | None = None,
) -> dict[str, Any]:
    """
    两段式动态原生分辨率精排匹配（v1.3.1）：
    - 粗排阶段：恒定 64 候选入池（不再按分数缩到 16），32×32 多线索初筛；高分且领先足够直接定案；
    - 精排阶段：当低分或低分差触发时，对 Top 5 家族代表形态做动态原生分辨率全色域 CIE Lab 五线索联合精排，
      先跨家族公平竞争定家族、再在获胜家族补全形态；去掉人工抬分，改用统一仿射校准标尺保证分数跨路径可比。
    """
    has_info = _has_hover_info_badge(c32)
    tcfg = get_tier_config(category)
    eff_trig_sc = float(trigger_128_score) if trigger_128_score is not None else tcfg["trigger_native_score"]
    eff_trig_gap = float(trigger_128_gap) if trigger_128_gap is not None else tcfg["trigger_native_gap"]
    gap_window = max(tcfg["gap_min"], 0.035)

    def _collect_gap_ids(pairs: list[tuple[str, float]], top_sc: float) -> list[str]:
        out_ids: list[str] = []
        seen_g: set[str] = set()
        for iid_p, sc_p in sorted(pairs, key=lambda kv: kv[1], reverse=True):
            if iid_p in seen_g:
                continue
            if (top_sc - float(sc_p)) <= gap_window + 1e-6:
                seen_g.add(iid_p)
                out_ids.append(iid_p)
            else:
                break
        return out_ids

    q_edge = _grad_mag(c32.mean(axis=2))[_MASK]
    q_edge = q_edge - q_edge.mean()
    qen = np.linalg.norm(q_edge)
    qe_vec = (q_edge / qen).astype(np.float32) if qen > 1e-5 else np.zeros_like(q_edge, dtype=np.float32)

    s_rgb = np.maximum(sub_dark @ q_vec, sub_gold @ q_vec)
    s_edg = sub_edge @ qe_vec
    s_rough = 0.68 * s_rgb + 0.32 * s_edg

    # 粗排候选池恒定 >= 64（不按分数缩到 16），确保 Top 5 竞争家族稳定入池
    k = min(max(int(top_k), 64), len(s_rough))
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

    # 64×64 抗光柱补检（仅低分 <0.70 时协助拉起可能被粗排漏掉的细线条候选；严禁人工抬分！）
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
            hi_scores, _hi_fgs, _best_shifts = _score_candidates_64_shifted(
                c64, bg_col, cand_iids, has_info=has_info, top_n=10
            )
            for g_c, sc_c in zip(cand_gids, hi_scores):
                fv = float(sc_c)
                if fv > cand_score_map.get(g_c, -1.0):
                    cand_score_map[g_c] = fv
            # 仅在未开启原生精排时采用 64px 真实原始分（绝不叠加人工 bonus）
            if not enable_128 and len(hi_scores) > 0:
                hi_best_i = int(np.argmax(hi_scores))
                hi_best_gid = cand_gids[hi_best_i]
                hi_best_sc = float(hi_scores[hi_best_i])
                if hi_best_sc > best_score:
                    best_global = hi_best_gid
                    best_base_id = str(icon_index[ids[best_global]]["base_id"])
                    best_score = hi_best_sc
                    other_best = max(
                        (float(sc_c) for g_c, sc_c in zip(cand_gids, hi_scores) if str(icon_index[ids[g_c]]["base_id"]) != best_base_id),
                        default=0.0,
                    )
        except Exception:
            pass

    # ==================== 动态原生分辨率全色域 CIE Lab 跨家族精排（Top 5 家族！） ====================
    used_native = False
    need_native = (
        enable_128
        and crop_img is not None
        and len(cand_score_map) > 0
        and (best_score < eff_trig_sc or (best_score - other_best) < eff_trig_gap)
    )
    if need_native:
        try:
            # 1. 按家族分组，选出阶段 1 得分最高的前 5 个不同家族
            fam_best_s1: dict[str, float] = {}
            for g_c, fv in cand_score_map.items():
                bid = str(icon_index[ids[g_c]]["base_id"])
                if bid not in fam_best_s1 or fv > fam_best_s1[bid]:
                    fam_best_s1[bid] = fv
            top5_fams = [
                bid for bid, _ in sorted(fam_best_s1.items(), key=lambda kv: kv[1], reverse=True)[:5]
            ]

            # 2. 收集 Top 5 家族代表形态（每家族原色保底 + 粗排最高变体，最多 5 个/家族，共 <=25 个）
            id_to_gid_local: dict[str, int] = {}
            cand_iids_nat: list[str] = []
            fallback_s1: dict[str, float] = {}
            seen_nat: set[str] = set()
            for bid in top5_fams:
                fgids = family_map.get(bid) or []
                fgids_by_sc = sorted(fgids, key=lambda g: cand_score_map.get(g, -1.0), reverse=True)
                picked_f: list[int] = list(fgids_by_sc[:5])
                for g in fgids:
                    if ids[g] == bid and g not in picked_f:
                        if len(picked_f) >= 5:
                            picked_f[-1] = g
                        else:
                            picked_f.append(g)
                        break
                for g in picked_f:
                    iid_g = ids[g]
                    if iid_g not in seen_nat:
                        seen_nat.add(iid_g)
                        cand_iids_nat.append(iid_g)
                        id_to_gid_local[iid_g] = g
                        fallback_s1[iid_g] = cand_score_map.get(g, 0.0)

            sc_nat_map = _score_candidates_native_lab(
                crop_img,
                cand_iids_nat,
                has_info=has_info,
                pack="clothes",
                weights=_W_NATIVE_CLOTH,
                affine=_AFFINE_NATIVE_CLOTH,
                fallback_scores=fallback_s1,
            )
            if sc_nat_map:
                used_native = True
                # 3. 先由原生 Lab 校准分跨 5 个家族公平竞争定家族
                fam_top_nat: dict[str, tuple[str, float]] = {}
                for iid_c, sc_c in sc_nat_map.items():
                    bid_c = str(icon_index[iid_c]["base_id"])
                    if bid_c not in fam_top_nat or sc_c > fam_top_nat[bid_c][1]:
                        fam_top_nat[bid_c] = (iid_c, float(sc_c))
                ranked_fams = sorted(fam_top_nat.items(), key=lambda kv: kv[1][1], reverse=True)
                win_bid, (_win_iid, _win_sc_nat) = ranked_fams[0]
                sec_fam_sc_nat = ranked_fams[1][1][1] if len(ranked_fams) > 1 else 0.0

                # 若获胜家族还有未入初选的其余形态（如 5 形态五星套），在原生分辨率补齐评分确保不漏新形态
                win_fgids = family_map.get(win_bid) or []
                extra_iids: list[str] = []
                extra_fb: dict[str, float] = {}
                for g in win_fgids:
                    iid_g = ids[g]
                    if iid_g not in sc_nat_map:
                        extra_iids.append(iid_g)
                        id_to_gid_local[iid_g] = g
                        extra_fb[iid_g] = cand_score_map.get(g, 0.0)
                if extra_iids:
                    extra_scores = _score_candidates_native_lab(
                        crop_img,
                        extra_iids,
                        has_info=has_info,
                        pack="clothes",
                        weights=_W_NATIVE_CLOTH,
                        affine=_AFFINE_NATIVE_CLOTH,
                        fallback_scores=extra_fb,
                    )
                    sc_nat_map.update(extra_scores)

                # 4. 在获胜家族内定形态（计算 base_score 与 fam_second）
                win_fam_items = sorted(
                    [(iid_c, float(sc_c)) for iid_c, sc_c in sc_nat_map.items() if str(icon_index[iid_c]["base_id"]) == win_bid],
                    key=lambda kv: kv[1],
                    reverse=True,
                )
                best_iid_nat = win_fam_items[0][0]
                best_sc_nat = win_fam_items[0][1]
                fam_sec_nat = win_fam_items[1][1] if len(win_fam_items) > 1 else 0.0
                base_sc_nat = best_sc_nat
                for iid_c, sc_c in win_fam_items:
                    if iid_c == win_bid:
                        base_sc_nat = sc_c
                        break

                best_global = id_to_gid_local[best_iid_nat]
                best_base_id = win_bid
                best_score = best_sc_nat
                other_best = sec_fam_sc_nat
                base_score = base_sc_nat
                fam_second = fam_sec_nat

                scored_pairs_out = [(iid_c, float(sc_c)) for iid_c, sc_c in sc_nat_map.items()]
                return {
                    "best_global": best_global,
                    "best_score": float(best_score),
                    "base_score": float(base_score),
                    "fam_second": float(fam_second),
                    "other_best": float(other_best),
                    "used_128": True,
                    "used_native": True,
                    "gap_candidate_ids": _collect_gap_ids(scored_pairs_out, float(best_score)),
                    "candidates": _format_top_candidates(scored_pairs_out, icon_index, max_n=5),
                }
        except Exception as exc:
            logger.warning("Native Lab cross-family rerank error (%s); keeping Stage 1 result", exc)

    # 常规高分高分差快速路径：同家族全部形态精排（原色 + 焕新 + 进化 1~3）
    if best_score >= 0.54:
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
            # 若同家族不同形态（如原色 vs 焕新/进化）分差接近，使用动态原生分辨率 Lab 精分形态！
            if crop_img is not None and enable_128 and ((top_fam_sc - fam_second) < 0.045 or top_fam_sc < 0.84):
                try:
                    fam_iids = [ids[g] for g in fam_gids]
                    fam_fb = {ids[g]: float(fam_scores[i_f]) for i_f, g in enumerate(fam_gids)}
                    fnat = _score_candidates_native_lab(
                        crop_img,
                        fam_iids,
                        has_info=has_info,
                        pack="clothes",
                        weights=_W_NATIVE_CLOTH,
                        affine=_AFFINE_NATIVE_CLOTH,
                        fallback_scores=fam_fb,
                    )
                    if fnat:
                        fnat_ord = sorted(fnat.items(), key=lambda kv: kv[1], reverse=True)
                        fn_top_iid, fn_top_sc = fnat_ord[0]
                        fn_sec_sc = fnat_ord[1][1] if len(fnat_ord) > 1 else 0.0
                        fn_base_sc = fnat.get(best_base_id, fn_top_sc)
                        if fn_top_sc >= 0.56 and (fn_top_sc - fn_sec_sc) >= 0.012:
                            for idx_in_fam, gid in enumerate(fam_gids):
                                if ids[gid] == fn_top_iid:
                                    fi = idx_in_fam
                                    break
                            top_fam_sc = fn_top_sc
                            fam_second = fn_sec_sc
                            base_score = fn_base_sc
                            used_native = True
                except Exception:
                    pass
            if top_fam_sc >= best_score - 0.015:
                best_global = int(fam_arr[fi])
                best_score = top_fam_sc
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
        "used_128": used_native,
        "used_native": used_native,
        "gap_candidate_ids": _collect_gap_ids(scored_pairs_out, float(best_score)),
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


def _read_session_sort_mode(session_dir: Path | None) -> str:
    """读取录屏会话记录的游戏排序方式；未明确标明 'quality' 一律关闭序列对齐，绝不猜测。"""
    if session_dir is None:
        return "other"
    meta_p = Path(session_dir) / "session_meta.json"
    if not meta_p.is_file():
        return "other"
    try:
        meta = json.loads(meta_p.read_text(encoding="utf-8"))
        if isinstance(meta, dict):
            if meta.get("incremental"):
                return "other"
            sm = str(meta.get("sort_mode") or "other").strip().lower()
            return sm if sm in ("quality", "time", "other") else "other"
    except Exception:
        pass
    return "other"


def _build_cloth_owned_fp_index(
    ap: Any,
    account_items: dict[str, dict[str, Any]],
    matched_icon_ids: set[str],
    clothes_by_id: dict[str, dict[str, Any]],
) -> OwnedFingerprintIndex:
    """构建当前已拥有服装图片指纹索引（严格排除待确认删除项，仅做未匹配抑制，绝不往衣柜加件）。"""
    fp_data = load_fingerprints(ap.card_fingerprints_json)
    ov_entries = load_manual_overrides(ap.manual_overrides_json).get("entries") or []
    blocked_bases: set[str] = set()
    blocked_forms: set[str] = set()
    for ov in ov_entries:
        if not isinstance(ov, dict):
            continue
        bid = str(ov.get("base_id") or "").strip()
        if not bid:
            continue
        scope = str(ov.get("scope") or "item")
        if scope == "item":
            blocked_bases.add(bid)
        else:
            if ov.get("form_id"):
                blocked_forms.add(str(ov["form_id"]))
            bc = clothes_by_id.get(bid) or {}
            if scope == "glow":
                gu = bc.get("glow_up")
                if isinstance(gu, dict) and gu.get("id"):
                    blocked_forms.add(str(gu["id"]))
            elif scope == "evo":
                min_st = int(ov.get("evo_stage", 1) or 1)
                for ev in bc.get("evolutions") or []:
                    if isinstance(ev, dict) and int(ev.get("stage", 0) or 0) >= min_st and ev.get("id"):
                        blocked_forms.add(str(ev["id"]))
    return OwnedFingerprintIndex(
        fp_data.get("cloth") or [],
        owned_form_ids=matched_icon_ids,
        owned_base_ids=set(account_items.keys()),
        blocked_base_ids=blocked_bases,
        blocked_form_ids=blocked_forms,
    )


def _load_existing_unmatched_with_vecs(
    unmatched_json: Path, unmatched_dir: Path
) -> tuple[list[dict[str, Any]], list[np.ndarray | None]]:
    """读取已有未匹配记录并提取历史裁剪图特征向量（与记录列表严格等长对齐，缺图/损坏补 None）。"""
    records: list[dict[str, Any]] = []
    vecs: list[np.ndarray | None] = []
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
        vec_item: np.ndarray | None = None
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
                        vec_item = (v / vn).astype(np.float32)
                except Exception:
                    vec_item = None
        vecs.append(vec_item)
    return records, vecs


def _is_duplicate_unmatched(
    urec: dict[str, Any],
    existing_records: list[dict[str, Any]],
    existing_vecs: list[np.ndarray | None],
) -> bool:
    valid_pairs = [(idx_v, v_v) for idx_v, v_v in enumerate(existing_vecs) if v_v is not None]
    if not valid_pairs:
        return False
    qv = urec.get("q_vec")
    exp_dim = int(valid_pairs[0][1].shape[0])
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
    if qv is not None:
        valid_idxs = [p[0] for p in valid_pairs]
        sims = np.asarray([p[1] for p in valid_pairs]) @ qv
        max_sim = float(sims.max())
        if max_sim >= 0.92:
            return True
        # 候选同 ID + 裁剪较高相似（>=0.86）亦视为同卡，防微弱帧抖动叠加重复条（通过原始索引精确对齐记录）
        bg_id = str(urec.get("best_guess_id") or "")
        if bg_id and max_sim >= 0.86:
            best_orig_idx = valid_idxs[int(np.argmax(sims))]
            if best_orig_idx < len(existing_records) and str(existing_records[best_orig_idx].get("best_guess_id") or "") == bg_id:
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
    fp_records_out: list[dict[str, Any]] | None = None,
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
        if fp_records_out is not None and meta is not None and meta.get("crop") is not None:
            fp_records_out.append(
                {
                    "base_id": base_id,
                    "matched_form_id": chosen_iid,
                    "crop": meta["crop"],
                    "source": "auto",
                }
            )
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
    owned_fp_index: OwnedFingerprintIndex | None = None,
) -> list[dict[str, Any]]:
    """去重落盘未匹配记录（跨会话等长向量去重 + 已拥有件图片指纹抑制 + ambiguous 全拥有剔除）。"""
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
        # 仅当低分淡入残影且该形态已清晰入库时剔除；被闸门明确拦截（orphan_variant/manually_removed/order_conflict）保留
        if reason == "low_score" and bg_id in matched_icon_ids and bg_sc >= 0.56:
            continue
        # v1.3.1 任务一第 4 点：ambiguous 且分差内所有候选形态全部已拥有 -> 剔除；若分差内存在未拥有进化/焕新形态 -> 必须保留
        if reason == "ambiguous":
            gap_ids = [str(x) for x in (urec.get("gap_candidate_ids") or []) if str(x)]
            if not gap_ids:
                det_c = str(urec.get("detected_category") or "")
                g_win = max(get_tier_config(det_c)["gap_min"], 0.035)
                gap_ids = [
                    str(c["id"])
                    for c in (urec.get("candidates") or [])
                    if isinstance(c, dict) and c.get("id") and (bg_sc - float(c.get("score") or 0.0)) <= g_win + 1e-6
                ]
            if gap_ids and all(gid_c in matched_icon_ids for gid_c in gap_ids):
                continue
        # v1.3.1 任务一第 3 点：新未匹配落盘前查个人图片指纹，与当前已拥有件高度相似直接抑制（绝不凭指纹加件，且不绕过手动删除确认流）
        if reason != "manually_removed" and owned_fp_index is not None:
            _fp_hit = owned_fp_index.find_matching_owned(urec.get("crop"))
            # 闸门拦截件（orphan/order_conflict/ambiguous）只有指纹精确对应已拥有形态才抑制，
            # 否则可能是近色新焕新/进化，保留未匹配供 assign，绝不静默吞件
            if _fp_hit is not None and (
                reason not in ("orphan_variant", "order_conflict", "ambiguous")
                or str(_fp_hit.get("matched_form_id") or _fp_hit.get("base_id") or "") == bg_id
            ):
                continue

        if _is_duplicate_unmatched(urec, unmatched_records, unmatched_vecs):
            continue
        qv = urec.get("q_vec")
        unmatched_vecs.append(qv if isinstance(qv, np.ndarray) else None)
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
      - 场景 C：其他因大偏移导致的漏匹 → 64×64 大偏移高优势达标后自动救回（严禁人工抬分）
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
        # 已被差距闸/孤儿闸/手动修正记忆闸/品质顺序冲突明确拦截的记录，绝不在此绕过闸门强行救回
        if str(urec.get("reason") or "low_score") in ("ambiguous", "orphan_variant", "manually_removed", "order_conflict"):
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
                matches.append((r_iid, r_sc, True, {
                    "crop": crop, "q_vec": qv,
                    "source_folder": urec.get("source_folder", ""),
                    "detected_category": urec.get("detected_category", det_cat),
                    "source_page": urec.get("source_page", ""),
                    "candidates": urec.get("candidates") or [],
                }))
                variant_owned_base_ids.add(r_base_id)
                stats["repaired_variant"] += 1
                continue

            # 场景 C：通用大偏移漏匹救回（去掉人工抬分，使用真实分数过闸防假阳性）
            margin_r = r_sc - r_other
            if (r_sc >= 0.60 and margin_r >= 0.12 and r_fg >= 0.60) or (r_sc >= 0.68 and margin_r >= GAP_GATE_MIN and r_fg >= 0.58):
                acc_v = _should_accept_variant(r_iid, r_base_id, r_sc, max(r_base_sc, 0.0), r_fam_sec, variant_threshold)
                matches.append((r_iid, r_sc, acc_v, {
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
    sort_mode: str | None = None,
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
    eff_sort = str(sort_mode).strip().lower() if sort_mode is not None else _read_session_sort_mode(cap_dir)
    seq_enabled = (not no_grid) and (eff_sort == "quality")
    assigned_base_ids = get_assigned_base_ids(ap.card_fingerprints_json, "cloth")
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
        f"开始多线程并发匹配（{workers} 线程 · {len(folder_tasks)} 个分区 / {total_pages_all} 屏 · 动态原生分辨率全色域精排）"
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

        eff_cat_label = detected_cat or cat_label
        aligner = QualitySequenceAligner(
            section=eff_cat_label,
            enabled=seq_enabled,
            sort_key_fn=lambda iid_k: make_cloth_sort_key(iid_k, icon_index, clothes_by_id),
            assigned_base_ids=assigned_base_ids,
        )

        folder_matches: list[tuple[str, float, bool, dict[str, Any]]] = []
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
                    category=eff_cat_label,
                )
                best_global = res_d["best_global"]
                best_score = res_d["best_score"]
                base_sc = res_d["base_score"]
                fam_sec = res_d["fam_second"]
                other_best = res_d["other_best"]
                top_cands = res_d["candidates"]
                gap_cand_ids = res_d.get("gap_candidate_ids") or []

                matched_iid = ids[best_global]
                info = icon_index[matched_iid]
                # 严格单区候选池 + 分品类差距闸（不跨区兜底进收集；跨区候选仅出现在未匹配列表）
                passed, reject_reason = evaluate_match_gates(
                    best_score=best_score, other_best=other_best, threshold=threshold, category=eff_cat_label
                )

                if not passed:
                    cands_um = _augment_unmatched_candidates_cross_cat(
                        top_cands, c32, qv, f_dark, f_gold, f_edge, all_rgb, all_alpha,
                        family_map, ids, icon_index, eff_cat_label, crop_img=crop,
                    )
                    if aligner.active:
                        cands_um = aligner.rerank_candidates(cands_um)
                    folder_unmatched.append(
                        {
                            "crop": crop,
                            "q_vec": qv,
                            "source_folder": cat_label,
                            "detected_category": eff_cat_label,
                            "source_page": p.name,
                            "reason": reject_reason,
                            "candidates": cands_um,
                            "gap_candidate_ids": gap_cand_ids,
                            "best_guess_id": matched_iid,
                            "best_guess_category": info["category_name"],
                            "best_score": round(best_score, 4),
                        }
                    )
                    continue

                # 品质排序软序列约束判定（仅明确确认品质排序且连续 16 张预热后生效）
                seq_res = aligner.evaluate_match(matched_iid, best_score, other_best, top_cands, page=p.name)
                if seq_res["reject"]:
                    folder_unmatched.append(
                        {
                            "crop": crop,
                            "q_vec": qv,
                            "source_folder": cat_label,
                            "detected_category": eff_cat_label,
                            "source_page": p.name,
                            "reason": "order_conflict",
                            "candidates": seq_res["candidates"][:5],
                            "gap_candidate_ids": gap_cand_ids,
                            "best_guess_id": matched_iid,
                            "best_guess_category": info["category_name"],
                            "best_score": round(best_score, 4),
                        }
                    )
                    continue

                accept_variant = _should_accept_variant(
                    matched_iid, info["base_id"], best_score, base_sc, fam_sec, variant_threshold
                )
                chosen_iid_seq = matched_iid if accept_variant else str(info["base_id"])
                aligner.observe_accepted(
                    chosen_iid_seq, best_score, other_best, advance_allowed=seq_res["advance_allowed"]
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
                            "detected_category": eff_cat_label,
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
                        f"并发匹配中 [{eff_cat_label}] · {pages_done}/{total_pages_all} 屏 ({int(pct)}%)",
                    )

        fres = {
            "cat_label": cat_label,
            "detected_cat": detected_cat,
            "pages": len(imgs),
            "scanned": scanned,
            "matches": folder_matches,
            "unmatched": folder_unmatched,
            "seq_align": aligner.finalize_summary(),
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

    accepted_fp_records: list[dict[str, Any]] = []
    total_cards_scanned, raw_matches_cnt, raw_unmatched_all = _apply_post_gates_and_merge(
        folder_results,
        account_items,
        matched_icon_ids,
        clothes_by_id,
        icon_index,
        ap.manual_overrides_json,
        existing_base_ids_run,
        fp_records_out=accepted_fp_records,
    )

    _reconcile_wardrobe_invariants(account_items, clothes_by_id, matched_icon_ids)
    if prev_evo_by_id or prev_glow_by_id:
        for bid, entry in account_items.items():
            if bid in prev_evo_by_id and int(entry.get("evolution_stage", 0) or 0) < prev_evo_by_id[bid]:
                entry["evolution_stage"] = prev_evo_by_id[bid]
            if bid in prev_glow_by_id and prev_glow_by_id[bid]:
                entry["glowed_up"] = True
        _reconcile_wardrobe_invariants(account_items, clothes_by_id, matched_icon_ids)

    # v1.3.1: 保存自动录入部件图片指纹，并构建已拥有件指纹抑制索引
    if accepted_fp_records:
        try:
            form_map = {bid: list(it.get("owned_icon_ids") or [bid]) for bid, it in account_items.items()}
            upsert_fingerprints(ap.card_fingerprints_json, "cloth", accepted_fp_records, form_ids_by_base=form_map)
        except Exception as exc:
            logger.warning("Failed to upsert cloth fingerprints: %s", exc)
    owned_fp_index = _build_cloth_owned_fp_index(ap, account_items, matched_icon_ids, clothes_by_id)

    # 写本地序列对齐复盘日志（仅本地保存，不上传）
    seq_logs = [f["seq_align"] for f in folder_results if isinstance(f.get("seq_align"), dict)]
    if seq_enabled and seq_logs:
        try:
            from .io_utils import atomic_write_json as _awj_seq
            _awj_seq(
                cap_dir / "seq_align_log.json",
                {"session": cap_dir.name, "kind": "cloth", "sections": seq_logs},
                make_backup=False,
            )
        except Exception:
            pass

    # 未匹配去重汇总（跨会话等长向量去重 + 已拥有件指纹抑制 + ambiguous 全拥有剔除）
    unmatched_records = _write_unmatched_records(
        ap,
        cap_dir.name,
        raw_unmatched_all,
        matched_icon_ids,
        icon_index,
        preserve_existing=True,
        owned_fp_index=owned_fp_index,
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
        sort_mode: str = "other",
    ) -> None:
        self.session_dir = Path(session_dir)
        self.on_folder_matched = on_folder_matched
        self.on_folder_reviewed = on_folder_reviewed
        self.threshold = threshold
        self.variant_threshold = variant_threshold
        self.max_workers = max(2, min(max_workers, os.cpu_count() or 4))
        self.incremental = bool(incremental)
        self.sort_mode = str(sort_mode or "other").strip().lower()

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
        self._assigned_base_ids: frozenset[str] = frozenset()
        self._inc_page_results: list[dict[str, Any]] = []
        self._inc_prev_vecs: dict[str, list[np.ndarray]] = {}
        self._owned_fp_seen_session: set[str] = set()  # 增量补指纹会话级去重，避免跨页重复收集/crop 驻留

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
                self._assigned_base_ids = frozenset(get_assigned_base_ids(ap_init.card_fingerprints_json, "cloth"))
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

        seq_enabled = (not self.incremental) and (self.sort_mode == "quality")
        eff_cat_label = detected_cat or cat_label
        aligner = QualitySequenceAligner(
            section=eff_cat_label,
            enabled=seq_enabled,
            sort_key_fn=lambda iid_k: make_cloth_sort_key(iid_k, icon_index, self._clothes_by_id),
            assigned_base_ids=self._assigned_base_ids,
        )

        folder_matches: list[tuple[str, float, bool, dict[str, Any]]] = []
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
                    category=eff_cat_label,
                )
                best_global = res_d["best_global"]
                best_score = res_d["best_score"]
                base_sc = res_d["base_score"]
                fam_sec = res_d["fam_second"]
                other_best = res_d["other_best"]
                top_cands = res_d["candidates"]
                gap_cand_ids = res_d.get("gap_candidate_ids") or []

                page_scores.append(float(best_score))
                if best_score >= 0.72:
                    page_high_hits += 1

                matched_iid = ids[best_global]
                info = icon_index[matched_iid]
                # 严格本区候选池 + 分品类差距闸（不跨区兜底进收集；跨区候选仅进未匹配候选列表）
                passed, reject_reason = evaluate_match_gates(
                    best_score=best_score, other_best=other_best, threshold=self.threshold, category=eff_cat_label
                )

                if not passed:
                    cands_um = _augment_unmatched_candidates_cross_cat(
                        top_cands, c32, qv, f_dark, f_gold, f_edge, all_rgb, all_alpha,
                        family_map, ids, icon_index, eff_cat_label, crop_img=crop,
                    )
                    if aligner.active:
                        cands_um = aligner.rerank_candidates(cands_um)
                    folder_unmatched.append(
                        {
                            "crop": crop,
                            "q_vec": qv,
                            "source_folder": cat_label,
                            "detected_category": eff_cat_label,
                            "source_page": p.name,
                            "reason": reject_reason,
                            "candidates": cands_um,
                            "gap_candidate_ids": gap_cand_ids,
                            "best_guess_id": matched_iid,
                            "best_guess_category": info["category_name"],
                            "best_score": round(best_score, 4),
                        }
                    )
                    continue

                seq_res = aligner.evaluate_match(matched_iid, best_score, other_best, top_cands, page=p.name)
                if seq_res["reject"]:
                    folder_unmatched.append(
                        {
                            "crop": crop,
                            "q_vec": qv,
                            "source_folder": cat_label,
                            "detected_category": eff_cat_label,
                            "source_page": p.name,
                            "reason": "order_conflict",
                            "candidates": seq_res["candidates"][:5],
                            "gap_candidate_ids": gap_cand_ids,
                            "best_guess_id": matched_iid,
                            "best_guess_category": info["category_name"],
                            "best_score": round(best_score, 4),
                        }
                    )
                    continue

                accept_variant = _should_accept_variant(
                    matched_iid, info["base_id"], best_score, base_sc, fam_sec, self.variant_threshold
                )
                chosen_iid_seq = matched_iid if accept_variant else str(info["base_id"])
                aligner.observe_accepted(
                    chosen_iid_seq, best_score, other_best, advance_allowed=seq_res["advance_allowed"]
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
                            "detected_category": eff_cat_label,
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
                        eff_cat_label = detected_cat
                        sub_indices = cat_masks_np[v_cat]
                        s_dark = np.ascontiguousarray(f_dark[sub_indices])
                        s_gold = np.ascontiguousarray(f_gold[sub_indices])
                        s_edge = np.ascontiguousarray(f_edge[sub_indices])
                        s_rgb = np.ascontiguousarray(all_rgb[sub_indices])
                        s_alpha = np.ascontiguousarray(all_alpha[sub_indices])
                        s_gids = sub_indices
                        folder_matches.clear()
                        folder_unmatched.clear()
                        aligner = QualitySequenceAligner(
                            section=eff_cat_label,
                            enabled=seq_enabled,
                            sort_key_fn=lambda iid_k: make_cloth_sort_key(iid_k, icon_index, self._clothes_by_id),
                            assigned_base_ids=self._assigned_base_ids,
                        )
                        for crop in crops:
                            c32 = card_to_32(crop)
                            qv = c32[_MASK_3]
                            qv = qv - qv.mean()
                            qvn = np.linalg.norm(qv)
                            qv = (qv / qvn).astype(np.float32) if qvn > 1e-5 else np.zeros_like(qv, dtype=np.float32)
                            rd2 = match_single_card_detailed(
                                c32, qv, s_dark, s_gold, s_edge, s_rgb, s_alpha, s_gids,
                                all_rgb, all_alpha, family_map, ids, icon_index, top_k=64, crop_img=crop,
                                category=eff_cat_label,
                            )
                            miid = ids[rd2["best_global"]]
                            inf = icon_index[miid]
                            p_ok, p_rsn = evaluate_match_gates(
                                best_score=rd2["best_score"], other_best=rd2["other_best"], threshold=self.threshold,
                                category=eff_cat_label,
                            )
                            if p_ok:
                                seq_r2 = aligner.evaluate_match(miid, rd2["best_score"], rd2["other_best"], rd2["candidates"], page=p.name)
                                if seq_r2["reject"]:
                                    folder_unmatched.append(
                                        {
                                            "crop": crop, "q_vec": qv, "source_folder": cat_label,
                                            "detected_category": detected_cat, "source_page": p.name,
                                            "reason": "order_conflict", "candidates": seq_r2["candidates"][:5],
                                            "gap_candidate_ids": rd2.get("gap_candidate_ids") or [],
                                            "best_guess_id": miid,
                                            "best_guess_category": inf["category_name"], "best_score": round(rd2["best_score"], 4),
                                        }
                                    )
                                else:
                                    acc_v = _should_accept_variant(
                                        miid, inf["base_id"], rd2["best_score"], rd2["base_score"], rd2["fam_second"], self.variant_threshold
                                    )
                                    chosen_r2 = miid if acc_v else str(inf["base_id"])
                                    aligner.observe_accepted(
                                        chosen_r2, rd2["best_score"], rd2["other_best"], advance_allowed=seq_r2["advance_allowed"]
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
                                if aligner.active:
                                    cands_um = aligner.rerank_candidates(cands_um)
                                folder_unmatched.append(
                                    {
                                        "crop": crop, "q_vec": qv, "source_folder": cat_label,
                                        "detected_category": detected_cat, "source_page": p.name,
                                        "reason": p_rsn, "candidates": cands_um,
                                        "gap_candidate_ids": rd2.get("gap_candidate_ids") or [],
                                        "best_guess_id": miid,
                                        "best_guess_category": inf["category_name"], "best_score": round(rd2["best_score"], 4),
                                    }
                                )

            prev_page_vecs = cur_page_vecs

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
            "seq_align": aligner.finalize_summary(),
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

        crops = slice_cards_from_page(img, col_spans=spans, is_only_page=True)
        prev_vecs = self._inc_prev_vecs.get(cat_name, [])
        prev_mat = np.vstack(prev_vecs) if prev_vecs else None
        cur_vecs: list[np.ndarray] = []

        page_matches: list[tuple[str, float, bool, dict[str, Any]]] = []
        page_unmatched: list[dict[str, Any]] = []
        page_owned_fp: list[dict[str, Any]] = []
        _owned_fp_seen = self._owned_fp_seen_session  # 会话级：同形态整个增量会话只收一条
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
                    all_rgb, all_alpha, family_map, ids, icon_index, top_k=64, crop_img=pcrop,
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
                category=eff_cat,
            )
            best_global = res_d["best_global"]
            best_score = res_d["best_score"]
            base_sc = res_d["base_score"]
            fam_sec = res_d["fam_second"]
            other_best = res_d["other_best"]
            top_cands = res_d["candidates"]
            gap_cand_ids = res_d.get("gap_candidate_ids") or []

            matched_iid = ids[best_global]
            info = icon_index[matched_iid]
            passed, reject_reason = evaluate_match_gates(
                best_score=best_score, other_best=other_best, threshold=self.threshold, category=eff_cat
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
                        "gap_candidate_ids": gap_cand_ids,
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
            exact_owned = chosen_iid in self._existing_owned_icon_ids
            if exact_owned:
                ambiguous_new_variant = (
                    chosen_iid == base_id
                    and matched_iid != base_id
                    and matched_iid not in self._existing_owned_icon_ids
                    and (best_score - base_sc) >= 0.006
                )
                if not ambiguous_new_variant:
                    card_owned_flags.append(True)
                    # 增量补指纹：已拥有件顺手存图片指纹（每形态每页至多一条，upsert 去重）
                    if chosen_iid not in _owned_fp_seen:
                        _owned_fp_seen.add(chosen_iid)
                        page_owned_fp.append(
                            {"base_id": base_id, "matched_form_id": chosen_iid, "crop": crop, "source": "auto"}
                        )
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
                    "owned_fp_records": page_owned_fp,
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
                        "owned_fp_records": list(pg_res.get("owned_fp_records") or []),
                    }
                else:
                    grp["pages"] += int(pg_res.get("pages") or 1)
                    grp["scanned"] += int(pg_res.get("scanned") or 0)
                    grp["matches"].extend(pg_res.get("matches") or [])
                    grp["unmatched"].extend(pg_res.get("unmatched") or [])
                    grp.setdefault("owned_fp_records", []).extend(pg_res.get("owned_fp_records") or [])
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
        account_items: dict[str, dict[str, Any]] = json.loads(
            json.dumps(self._existing_wardrobe_items, ensure_ascii=False)
        )
        matched_icon_ids: set[str] = set(self._existing_owned_icon_ids)
        prev_base_cnt = len(account_items)
        prev_variant_cnt = len(matched_icon_ids)
        prev_evo_by_id = {bid: int(it.get("evolution_stage", 0) or 0) for bid, it in account_items.items()}
        prev_glow_by_id = {bid: bool(it.get("glowed_up")) for bid, it in account_items.items()}

        accepted_fp_records: list[dict[str, Any]] = []
        total_cards_scanned, raw_matches_cnt, raw_unmatched_all = _apply_post_gates_and_merge(
            folder_results,
            account_items,
            matched_icon_ids,
            self._clothes_by_id,
            self._icon_index,
            ap.manual_overrides_json,
            self._existing_base_ids,
            fp_records_out=accepted_fp_records,
        )

        for _grp in folder_results:
            accepted_fp_records.extend(_grp.get("owned_fp_records") or [])
        _reconcile_wardrobe_invariants(account_items, self._clothes_by_id, matched_icon_ids)
        if prev_evo_by_id or prev_glow_by_id:
            for bid, entry in account_items.items():
                if bid in prev_evo_by_id and int(entry.get("evolution_stage", 0) or 0) < prev_evo_by_id[bid]:
                    entry["evolution_stage"] = prev_evo_by_id[bid]
                if bid in prev_glow_by_id and prev_glow_by_id[bid]:
                    entry["glowed_up"] = True
            _reconcile_wardrobe_invariants(account_items, self._clothes_by_id, matched_icon_ids)

        # v1.3.1: 保存自动录入部件图片指纹，并构建已拥有件指纹抑制索引
        if accepted_fp_records:
            try:
                form_map = {bid: list(it.get("owned_icon_ids") or [bid]) for bid, it in account_items.items()}
                upsert_fingerprints(ap.card_fingerprints_json, "cloth", accepted_fp_records, form_ids_by_base=form_map)
            except Exception as exc:
                logger.warning("Failed to upsert cloth fingerprints: %s", exc)
        owned_fp_index = _build_cloth_owned_fp_index(ap, account_items, matched_icon_ids, self._clothes_by_id)

        seq_logs = [f["seq_align"] for f in folder_results if isinstance(f.get("seq_align"), dict)]
        if (not self.incremental) and self.sort_mode == "quality" and seq_logs:
            try:
                from .io_utils import atomic_write_json as _awj_seq
                _awj_seq(
                    self.session_dir / "seq_align_log.json",
                    {"session": self.session_dir.name, "kind": "cloth", "sections": seq_logs},
                    make_backup=False,
                )
            except Exception:
                pass

        unmatched_records = _write_unmatched_records(
            ap,
            self.session_dir.name,
            raw_unmatched_all,
            matched_icon_ids,
            self._icon_index,
            preserve_existing=True,
            owned_fp_index=owned_fp_index,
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
    matched_fp_records: list[dict[str, Any]] = []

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
                category=det_cat,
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
                category=det_cat,
            )

        best_global = res_d["best_global"]
        best_score = res_d["best_score"]
        base_score = res_d["base_score"]
        fam_second_score = res_d["fam_second"]
        other_best_score = res_d["other_best"]
        top_cands = res_d["candidates"]
        gap_cand_ids = res_d.get("gap_candidate_ids") or []

        matched_iid = ids[best_global]
        info = icon_index[matched_iid]
        base_id = str(info["base_id"])
        base_cloth = clothes_by_id.get(base_id)

        passed, reject_reason = evaluate_match_gates(
            best_score=best_score, other_best=other_best_score, threshold=threshold, category=det_cat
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
            matched_fp_records.append(
                {"base_id": base_id, "matched_form_id": chosen_iid, "crop": crop, "source": "auto"}
            )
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
            updated_u["_gap_candidate_ids"] = gap_cand_ids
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
            if isinstance(_m_meta, dict) and _m_meta.get("crop") is not None:
                matched_fp_records.append(
                    {"base_id": bid_m, "matched_form_id": chosen_iid, "crop": _m_meta["crop"], "source": "auto"}
                )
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

        # 刷新指纹并执行任务一第 3 & 4 点剔除（已拥有件同图抑制 + ambiguous 全拥有剔除）
        if matched_fp_records:
            try:
                _reconcile_wardrobe_invariants(account_items, clothes_by_id, matched_icon_ids)
                fmap_r = {bid: list(it.get("owned_icon_ids") or [bid]) for bid, it in account_items.items()}
                upsert_fingerprints(ap.card_fingerprints_json, "cloth", matched_fp_records, form_ids_by_base=fmap_r)
            except Exception:
                pass
        owned_fp_idx_r = _build_cloth_owned_fp_index(ap, account_items, matched_icon_ids, clothes_by_id)

        new_rem: list[dict[str, Any]] = []
        for idx_r, ru in enumerate(remaining_items):
            if idx_r in kept_indices:
                ux = updated_by_idx[idx_r]
                rsn_u = str(ux.get("reason") or "low_score")
                drop_u = False
                if rsn_u == "ambiguous":
                    gids_u = [str(x) for x in (ux.get("_gap_candidate_ids") or []) if str(x)]
                    if gids_u and all(g in matched_icon_ids for g in gids_u):
                        drop_u = True
                if not drop_u and rsn_u != "manually_removed" and ux.get("crop") is not None:
                    _fp_hit_r = owned_fp_idx_r.find_matching_owned(ux["crop"])
                    if _fp_hit_r is not None and (
                        rsn_u not in ("orphan_variant", "order_conflict", "ambiguous")
                        or str(_fp_hit_r.get("matched_form_id") or _fp_hit_r.get("base_id") or "")
                        == str(ux.get("best_guess_id") or "")
                    ):
                        drop_u = True
                if drop_u:
                    cp_d = ux.get("_crop_path")
                    if cp_d is not None:
                        try:
                            cp_d.unlink(missing_ok=True)
                        except Exception:
                            pass
                    continue
                clean_u = {
                    k: v
                    for k, v in ux.items()
                    if k not in ("crop", "q_vec", "_orig_idx", "_crop_path", "_gap_candidate_ids")
                }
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
    elif matched_fp_records:
        try:
            _reconcile_wardrobe_invariants(account_items, clothes_by_id, matched_icon_ids)
            fmap_r = {bid: list(it.get("owned_icon_ids") or [bid]) for bid, it in account_items.items()}
            upsert_fingerprints(ap.card_fingerprints_json, "cloth", matched_fp_records, form_ids_by_base=fmap_r)
        except Exception:
            pass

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
    # 数据文件变更（数据更新）即失效重建，避免进程级永驻旧库
    try:
        _st = ICON_INDEX_JSON.stat()
        _stamp = (_st.st_mtime_ns, _st.st_size)
    except OSError:
        _stamp = None
    with _PROBE_CACHE_LOCK:
        if _PROBE_CLOTH_CACHE is not None and _PROBE_CLOTH_CACHE.get("_stamp") == _stamp:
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
            "_stamp": _stamp,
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
