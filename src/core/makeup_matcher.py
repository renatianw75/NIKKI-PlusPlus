#!/usr/bin/env python3
"""
独立妆容高精度匹配引擎 (core/makeup_matcher.py)
专为高相似度妆容图标（底妆 / 眉妆 / 睫毛 / 美瞳 / 唇妆）设计，与服装数据完全分离：
1. 48×48 高分辨特征（相对服装 32×32 提供 2.25 倍像素细节，清晰分辨细微睫毛弧度、眉型与美瞳瞳环）；
2. 四线索融合精排：RGB NCC + 前景 L1 色彩 + 前景 Opponent 色度(R-G / B-Y) + 48×48 精细边缘梯度 NCC；
3. ±2px 亚像素微移对齐，防止极细眉妆/睫毛错位掉分；
4. 自动按部位投票（底妆/眉妆/睫毛/美瞳/唇妆）并在匹配时严格分部位比对，避免浅色底妆与唇妆互相串扰。
"""

from __future__ import annotations

import concurrent.futures
import csv
import json
import logging
import os
import shutil
import threading
import time
from pathlib import Path
from typing import Any, Callable

import numpy as np
from PIL import Image

from .fingerprints import (
    OwnedFingerprintIndex,
    get_assigned_base_ids,
    load_fingerprints,
    upsert_fingerprints,
)
from .matcher import (
    BG_DARK_RGB,
    BG_GOLD_RGB,
    _grad_mag,
    _has_hover_info_badge,
    _score_candidates_native_lab,
    _shift_card,
    detect_3_columns_from_image,
    get_tier_config,
    slice_cards_from_page,
)
from .accounts import get_account_paths
from .overrides import load_manual_overrides, match_override_entry, release_override_on_accept
from .i18n import t_ui
from .image_pack import list_image_stems, open_pil_image
from .paths import (
    CAPTURES_MAKEUP_DIR,
    IMAGES_MAKEUPS_DIR,
    MAKEUP_CACHE_PATH,
    MAKEUP_CATALOG_JSON,
    MY_MAKEUPS_CSV,
    MY_MAKEUPS_JSON,
    UNMATCHED_MAKEUPS_DIR,
    UNMATCHED_MAKEUPS_JSON,
)
from .sequence_align import MAKEUP_WARMUP_RUN_LEN, QualitySequenceAligner, make_makeup_sort_key

logger = logging.getLogger(__name__)

MAKEUP_CATS = ["底妆", "眉妆", "睫毛", "美瞳", "唇妆"]
MSZ = 48
MAKEUP_CACHE_VERSION = 1

# CAL 集 598 妆容困难样本拟合的动态原生分辨率全色域 Lab 五线索权重与统一仿射校准：
# [res_ncc, edge_ncc, shape_dice, lab_pix_sim, lab_chr_sim]
_W_NATIVE_MAKEUP = np.array([0.3447, 0.2320, 0.1720, 0.1429, 0.1084], dtype=np.float32)
_AFFINE_NATIVE_MAKEUP = (0.7476, 0.3180)

# 48×48 妆容精排掩码：完整屏蔽顶部星级、右侧角标、左下角标，聚焦妆容主体
_MM = np.ones((MSZ, MSZ), dtype=bool)
_MM[:8, :] = False
_MM[-3:, :] = False
_MM[:, :2] = False
_MM[:, -2:] = False
_MM[15:, 36:] = False
_MM[22:, 34:] = False
_MM[32:, :13] = False
_MM_3 = np.repeat(_MM[:, :, None], 3, axis=2)
_MM_F = _MM.astype(np.float32)

_MM_NOINFO = _MM.copy()
_MM_NOINFO[:18, :16] = False
_MM_NOINFO_3 = np.repeat(_MM_NOINFO[:, :, None], 3, axis=2)
_MM_NOINFO_F = _MM_NOINFO.astype(np.float32)

_MX_LIN = np.linspace(0.0, 1.0, MSZ, dtype=np.float32).reshape(1, 1, MSZ, 1)


def evaluate_makeup_gates(
    best_score: float,
    second_score: float,
    threshold: float | None = None,
) -> tuple[bool, str]:
    """妆容独立档位准入闸门（与服装大件/饰品分离，含近乎平局保护与差距闸）。"""
    tcfg = get_tier_config("makeup")
    eff_thr = max(float(threshold), tcfg["threshold"]) if threshold is not None else tcfg["threshold"]
    gap = float(best_score) - float(second_score)
    if gap < tcfg["tie_gap_min"]:
        return False, "ambiguous"
    if best_score < tcfg["gap_hi"] and gap < tcfg["gap_min"]:
        return False, "ambiguous"
    if best_score >= eff_thr or (best_score >= tcfg["rescue_score"] and gap >= tcfg["rescue_gap"]):
        return True, ""
    return False, "low_score"


def _read_makeup_session_sort_mode(session_dir: Path | None) -> str:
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


def _card_to_48(cell_rgb: Image.Image) -> np.ndarray:
    return np.asarray(cell_rgb.convert("RGB").resize((MSZ, MSZ), Image.Resampling.BILINEAR), dtype=np.float32)


def _has_info_48(c48: np.ndarray) -> bool:
    tl = c48[3:15, 3:15, :].mean()
    mid_side = c48[18:33, 2:6, :].mean()
    return bool(tl > 180.0 and (tl - mid_side) > 45.0)


def _estimate_bg_48(c48: np.ndarray) -> np.ndarray:
    left_s = c48[13:33, 2:6, :].reshape(-1, 3)
    right_s = c48[13:33, MSZ - 6 : MSZ - 2, :].reshape(-1, 3)
    bg_l = np.median(left_s, axis=0).reshape(1, 1, 1, 3)
    bg_r = np.median(right_s, axis=0).reshape(1, 1, 1, 3)
    return (bg_l * (1.0 - _MX_LIN) + bg_r * _MX_LIN).astype(np.float32)


def _comp_norm_48(rgba: np.ndarray, bg_rgb: np.ndarray) -> np.ndarray:
    a = rgba[:, :, 3:4] / 255.0
    comp = rgba[:, :, :3] * a + bg_rgb.reshape(1, 1, 3) * (1.0 - a)
    v = comp[_MM_3]
    v = v - v.mean()
    n = float(np.linalg.norm(v))
    return (v / n).astype(np.float32) if n > 1e-6 else np.zeros_like(v, dtype=np.float32)


def _edge_norm_48(rgba: np.ndarray, bg_rgb: np.ndarray) -> np.ndarray:
    a = rgba[:, :, 3:4] / 255.0
    comp = rgba[:, :, :3] * a + bg_rgb.reshape(1, 1, 3) * (1.0 - a)
    g = _grad_mag(comp.mean(axis=2))[_MM]
    g = g - g.mean()
    n = float(np.linalg.norm(g))
    return (g / n).astype(np.float32) if n > 1e-6 else np.zeros_like(g, dtype=np.float32)


def _rerank_makeup_4cue(
    c48: np.ndarray,
    cand_rgb: np.ndarray,
    cand_alpha: np.ndarray,
    has_info: bool,
) -> np.ndarray:
    """
    48×48 四线索妆容精排：
    1) RGB NCC (0.28)
    2) 前景 Alpha 加权 RGB 绝对色差相似度 (0.30)
    3) 前景 Opponent 色度差 (R-G, B-Y) 相似度 (0.20) —— 精准区分色相极其接近的唇妆/底妆/美瞳
    4) 48×48 精细边缘梯度 NCC (0.22) —— 精准区分睫毛/眉妆细节
    """
    m = _MM_NOINFO if has_info else _MM
    m3 = _MM_NOINFO_3 if has_info else _MM_3
    mf = _MM_NOINFO_F if has_info else _MM_F

    bg_2d = _estimate_bg_48(c48)
    comp = cand_rgb * cand_alpha + bg_2d * (1.0 - cand_alpha)

    # 1. RGB NCC
    q_rgb = c48[m3]
    q_rgb = q_rgb - q_rgb.mean()
    qn = float(np.linalg.norm(q_rgb))
    if qn > 1e-5:
        q_rgb = q_rgb / qn
    v2 = comp[:, m3]
    v2 = v2 - v2.mean(axis=1, keepdims=True)
    n2 = np.linalg.norm(v2, axis=1)
    ncc = np.where(n2 > 1e-5, (v2 @ q_rgb) / np.maximum(n2, 1e-5), 0.0)

    # 2. 前景 RGB L1 相似度（与 alpha 合成后的 comp 对比，避免半透明妆容边缘失真）
    fg_w = cand_alpha[:, :, :, 0] * mf[None, :, :]
    w_sum = fg_w.sum(axis=(1, 2))
    diff_rgb = np.abs(c48[None, :, :, :] - comp).mean(axis=3)
    fg_mae = np.where(w_sum > 3.0, (diff_rgb * fg_w).sum(axis=(1, 2)) / np.maximum(w_sum, 1e-5) / 255.0, 1.0)
    fg_sim = np.clip(1.0 - fg_mae * 2.25, 0.0, 1.0)

    # 3. 前景 Opponent 色度相似度（消除明暗波动，专注色相与饱和度）
    q_rg = c48[:, :, 0] - c48[:, :, 1]
    q_by = c48[:, :, 2] - 0.5 * (c48[:, :, 0] + c48[:, :, 1])
    c_rg = cand_rgb[:, :, :, 0] - cand_rgb[:, :, :, 1]
    c_by = cand_rgb[:, :, :, 2] - 0.5 * (cand_rgb[:, :, :, 0] + cand_rgb[:, :, :, 1])
    chr_diff = 0.5 * (np.abs(q_rg[None, :, :] - c_rg) + np.abs(q_by[None, :, :] - c_by))
    chr_mae = np.where(w_sum > 3.0, (chr_diff * fg_w).sum(axis=(1, 2)) / np.maximum(w_sum, 1e-5) / 255.0, 1.0)
    chr_sim = np.clip(1.0 - chr_mae * 2.6, 0.0, 1.0)

    # 4. 精细边缘梯度 NCC
    qg = _grad_mag(c48.mean(axis=2))[m]
    qg = qg - qg.mean()
    qgn = float(np.linalg.norm(qg))
    if qgn > 1e-5:
        qg = qg / qgn
    dg = _grad_mag(comp.mean(axis=3))[:, m]
    dg = dg - dg.mean(axis=1, keepdims=True)
    dgn = np.linalg.norm(dg, axis=1)
    edge_ncc = np.where(dgn > 1e-5, (dg @ qg) / np.maximum(dgn, 1e-5), 0.0)

    return (0.28 * ncc + 0.30 * fg_sim + 0.20 * chr_sim + 0.22 * edge_ncc).astype(np.float32)


def build_or_load_makeup_cache(
    catalog: list[dict[str, Any]],
    rebuild: bool = False,
) -> tuple[list[str], np.ndarray, np.ndarray, np.ndarray, np.ndarray]:
    by_id = {str(x["id"]): x for x in catalog}
    webp_map = {s for s in list_image_stems("makeups") if s in by_id}
    if not webp_map:
        raise RuntimeError(t_ui("match.mk_err_images_empty", path=IMAGES_MAKEUPS_DIR))

    if MAKEUP_CACHE_PATH.exists() and not rebuild:
        try:
            d = np.load(MAKEUP_CACHE_PATH, allow_pickle=False)
            if int(d["version"]) == MAKEUP_CACHE_VERSION and len(d["ids"]) > 0:
                ids = d["ids"].tolist()
                if set(ids) == webp_map and len(ids) == len(webp_map):
                    return (
                        ids,
                        d["feats_dark"].astype(np.float32),
                        d["feats_gold"].astype(np.float32),
                        d["feats_edge"].astype(np.float32),
                        d["rgba_48"],
                    )
        except Exception:
            pass

    ids: list[str] = []
    f_dark_l, f_gold_l, f_edge_l, rgba_l = [], [], [], []
    for iid in sorted(webp_map):
        try:
            im = open_pil_image("makeups", f"{iid}.webp")
            if im is None:
                continue
            with im:
                rgba_u8 = np.asarray(im.convert("RGBA").resize((MSZ, MSZ), Image.Resampling.BILINEAR), dtype=np.uint8)
            rgba_f = rgba_u8.astype(np.float32)
            ids.append(iid)
            f_dark_l.append(_comp_norm_48(rgba_f, BG_DARK_RGB))
            f_gold_l.append(_comp_norm_48(rgba_f, BG_GOLD_RGB))
            f_edge_l.append(_edge_norm_48(rgba_f, BG_DARK_RGB))
            rgba_l.append(rgba_u8)
        except Exception:
            continue

    f_dark = np.vstack(f_dark_l).astype(np.float32)
    f_gold = np.vstack(f_gold_l).astype(np.float32)
    f_edge = np.vstack(f_edge_l).astype(np.float32)
    rgba_mat = np.stack(rgba_l, axis=0).astype(np.uint8)
    from .io_utils import atomic_savez_compressed
    atomic_savez_compressed(
        MAKEUP_CACHE_PATH,
        version=np.array(MAKEUP_CACHE_VERSION),
        ids=np.array(ids),
        feats_dark=f_dark.astype(np.float16),
        feats_gold=f_gold.astype(np.float16),
        feats_edge=f_edge.astype(np.float16),
        rgba_48=rgba_mat,
    )
    return ids, f_dark, f_gold, f_edge, rgba_mat


def _match_one_makeup_card_detailed(
    c48: np.ndarray,
    qv: np.ndarray,
    sub_dark: np.ndarray,
    sub_gold: np.ndarray,
    sub_edge: np.ndarray,
    sub_rgb: np.ndarray,
    sub_alpha: np.ndarray,
    sub_gids: np.ndarray | None,
    ids: list[str],
    by_id: dict[str, dict[str, Any]],
    *,
    crop_img: Image.Image | None = None,
    enable_native: bool = True,
) -> tuple[int, float, float, list[dict[str, Any]]]:
    has_info = _has_info_48(c48)
    qe = _grad_mag(c48.mean(axis=2))[_MM]
    qe = qe - qe.mean()
    qen = float(np.linalg.norm(qe))
    qe_vec = (qe / qen).astype(np.float32) if qen > 1e-5 else np.zeros_like(qe, dtype=np.float32)

    s_rough = 0.65 * np.maximum(sub_dark @ qv, sub_gold @ qv) + 0.35 * (sub_edge @ qe_vec)
    k = min(64, len(s_rough))
    top_loc = np.argpartition(s_rough, -k)[-k:]
    refined = _rerank_makeup_4cue(c48, sub_rgb[top_loc], sub_alpha[top_loc], has_info=has_info)

    order = np.argsort(refined)[::-1]
    score_by_loc = {int(top_loc[int(oi)]): float(refined[int(oi)]) for oi in order}
    best_local = int(top_loc[order[0]])
    best_score = float(refined[order[0]])
    second_score = float(refined[order[1]]) if len(order) > 1 else 0.0

    if best_score < 0.86 and len(top_loc) > 0:
        tk = min(6, len(order))
        cand_loc = top_loc[order[:tk]]
        c_rgb = sub_rgb[cand_loc]
        c_alp = sub_alpha[cand_loc]
        best_arr = refined[order[:tk]].copy()
        for dx, dy in ((-1, 0), (1, 0), (0, -1), (0, 1), (-2, 0), (2, 0), (0, -2), (0, 2)):
            sc_s = _rerank_makeup_4cue(_shift_card(c48, dx, dy), c_rgb, c_alp, has_info=has_info)
            best_arr = np.maximum(best_arr, sc_s)
        for li, sv in zip(cand_loc, best_arr):
            score_by_loc[int(li)] = max(score_by_loc.get(int(li), -1.0), float(sv))
        o2 = np.argsort(best_arr)[::-1]
        if float(best_arr[o2[0]]) > best_score:
            best_local = int(cand_loc[o2[0]])
            best_score = float(best_arr[o2[0]])
            second_score = float(best_arr[o2[1]]) if len(o2) > 1 else second_score

    ranked_locs = sorted(score_by_loc.items(), key=lambda kv: kv[1], reverse=True)
    tcfg = get_tier_config("makeup")

    # 低分或低分差妆容卡触发动态原生分辨率全色域 CIE Lab Top-5 精排（高分差卡直接快速过）
    if (
        enable_native
        and crop_img is not None
        and len(ranked_locs) > 0
        and (best_score < tcfg["trigger_native_score"] or (best_score - second_score) < tcfg["trigger_native_gap"])
    ):
        try:
            top5_locs = ranked_locs[:5]
            mid_to_gid: dict[str, int] = {}
            cand_mids: list[str] = []
            fb_scores: dict[str, float] = {}
            for loc_i, sc_i in top5_locs:
                gid_i = int(sub_gids[loc_i]) if sub_gids is not None else loc_i
                mid_i = ids[gid_i]
                if mid_i not in mid_to_gid:
                    mid_to_gid[mid_i] = gid_i
                    cand_mids.append(mid_i)
                    fb_scores[mid_i] = float(sc_i)
            nat_map = _score_candidates_native_lab(
                crop_img,
                cand_mids,
                has_info=has_info,
                pack="makeups",
                weights=_W_NATIVE_MAKEUP,
                affine=_AFFINE_NATIVE_MAKEUP,
                fallback_scores=fb_scores,
            )
            if nat_map:
                nat_ord = sorted(nat_map.items(), key=lambda kv: kv[1], reverse=True)
                best_mid_n, best_sc_n = nat_ord[0]
                sec_sc_n = nat_ord[1][1] if len(nat_ord) > 1 else 0.0
                cands_n: list[dict[str, Any]] = []
                for mid_i, sc_i in nat_ord[:5]:
                    inf_i = by_id.get(mid_i) or {}
                    cands_n.append(
                        {
                            "id": mid_i,
                            "base_id": mid_i,
                            "score": round(float(sc_i), 4),
                            "category": str(inf_i.get("category_name") or ""),
                        }
                    )
                return mid_to_gid[best_mid_n], float(best_sc_n), float(sec_sc_n), cands_n
        except Exception as exc:
            logger.warning("Makeup native Lab rerank error (%s); keeping 48px score", exc)

    cands: list[dict[str, Any]] = []
    for loc_i, sc_i in ranked_locs[:5]:
        gid_i = int(sub_gids[loc_i]) if sub_gids is not None else loc_i
        mid_i = ids[gid_i]
        inf_i = by_id.get(mid_i) or {}
        cands.append(
            {
                "id": mid_i,
                "base_id": mid_i,
                "score": round(float(sc_i), 4),
                "category": str(inf_i.get("category_name") or ""),
            }
        )
    best_global = int(sub_gids[best_local]) if sub_gids is not None else best_local
    return best_global, best_score, second_score, cands


def _match_one_makeup_card(
    c48: np.ndarray,
    qv: np.ndarray,
    sub_dark: np.ndarray,
    sub_gold: np.ndarray,
    sub_edge: np.ndarray,
    sub_rgb: np.ndarray,
    sub_alpha: np.ndarray,
    sub_gids: np.ndarray | None,
) -> tuple[int, float, float]:
    has_info = _has_info_48(c48)
    qe = _grad_mag(c48.mean(axis=2))[_MM]
    qe = qe - qe.mean()
    qen = float(np.linalg.norm(qe))
    qe_vec = (qe / qen).astype(np.float32) if qen > 1e-5 else np.zeros_like(qe, dtype=np.float32)

    s_rough = 0.65 * np.maximum(sub_dark @ qv, sub_gold @ qv) + 0.35 * (sub_edge @ qe_vec)
    k = min(32, len(s_rough))
    top_loc = np.argpartition(s_rough, -k)[-k:]
    refined = _rerank_makeup_4cue(c48, sub_rgb[top_loc], sub_alpha[top_loc], has_info=has_info)

    order = np.argsort(refined)[::-1]
    best_local = int(top_loc[order[0]])
    best_score = float(refined[order[0]])
    second_score = float(refined[order[1]]) if len(order) > 1 else 0.0

    # 妆容专用 ±2px 精细对齐（睫毛、眉妆与美瞳瞳环对 1~2px 偏移极为敏感）
    if best_score < 0.86 and len(top_loc) > 0:
        tk = min(6, len(order))
        cand_loc = top_loc[order[:tk]]
        c_rgb = sub_rgb[cand_loc]
        c_alp = sub_alpha[cand_loc]
        best_arr = refined[order[:tk]].copy()
        for dx, dy in ((-1, 0), (1, 0), (0, -1), (0, 1), (-2, 0), (2, 0), (0, -2), (0, 2)):
            sc_s = _rerank_makeup_4cue(_shift_card(c48, dx, dy), c_rgb, c_alp, has_info=has_info)
            best_arr = np.maximum(best_arr, sc_s)
        o2 = np.argsort(best_arr)[::-1]
        if float(best_arr[o2[0]]) > best_score:
            best_local = int(cand_loc[o2[0]])
            best_score = float(best_arr[o2[0]])
            second_score = float(best_arr[o2[1]]) if len(o2) > 1 else second_score

    best_global = int(sub_gids[best_local]) if sub_gids is not None else best_local
    return best_global, best_score, second_score


def detect_makeup_session_columns(cap_dir: Path) -> list[tuple[int, int]] | None:
    samples = []
    for p in sorted(cap_dir.rglob("page_001.png"))[:5]:
        try:
            with Image.open(p) as im:
                if im.size[1] > im.size[0] * 1.1:
                    samples.append(detect_3_columns_from_image(im.convert("RGB")))
        except Exception:
            pass
    if not samples:
        return None
    med = np.median(np.array(samples, dtype=np.float32), axis=0).astype(int)
    return [(int(med[c, 0]), int(med[c, 1])) for c in range(3)]


def find_latest_makeup_capture_dir() -> Path:
    cap_root = get_account_paths().captures_makeup_dir
    if not cap_root.exists():
        raise RuntimeError(t_ui("match.mk_err_no_cap_dir", path=cap_root))
    dirs = [d for d in cap_root.iterdir() if d.is_dir()]
    if not dirs:
        raise RuntimeError(t_ui("match.mk_err_no_session"))
    return sorted(dirs)[-1]


def _detect_makeup_folder_cat(
    imgs: list[Path],
    folder_name: str,
    col_spans: list[tuple[int, int]] | None,
    ids: list[str],
    by_id: dict[str, dict[str, Any]],
    f_dark: np.ndarray,
    f_gold: np.ndarray,
    f_edge: np.ndarray,
    all_rgb: np.ndarray,
    all_alpha: np.ndarray,
) -> str | None:
    for c in MAKEUP_CATS:
        if folder_name == c or folder_name.endswith(f"_{c}"):
            return c
    if not imgs:
        return None
    votes: dict[str, float] = {}
    with Image.open(imgs[0]) as im:
        crops = slice_cards_from_page(im, col_spans=col_spans, is_only_page=(len(imgs) == 1))
    for crop in crops[:9]:
        c48 = _card_to_48(crop)
        qv = c48[_MM_3]
        qv = qv - qv.mean()
        qvn = float(np.linalg.norm(qv))
        qv = (qv / qvn).astype(np.float32) if qvn > 1e-5 else np.zeros_like(qv, dtype=np.float32)
        gidx, sc, _ = _match_one_makeup_card(c48, qv, f_dark, f_gold, f_edge, all_rgb, all_alpha, None)
        if sc >= 0.60:
            cn = by_id[ids[gidx]]["category_name"]
            votes[cn] = votes.get(cn, 0.0) + sc * sc
    if votes:
        return max(votes.items(), key=lambda kv: kv[1])[0]
    return None


def _export_makeup_results(
    session_name: str,
    folder_results: list[dict[str, Any]],
    by_id: dict[str, dict[str, Any]],
    elapsed: float,
    protect_empty: bool = False,
    incremental: bool = False,
    existing_items: dict[str, dict[str, Any]] | None = None,
    session_dir: Path | None = None,
) -> dict[str, Any] | None:
    ap = get_account_paths()
    # 只增不减合并：始终保留已有妆容（仅新账号为空基底）
    account_items: dict[str, dict[str, Any]] = {}
    if existing_items:
        account_items = {str(k): dict(v) for k, v in existing_items.items() if isinstance(v, dict)}
    elif ap.my_makeups_json.is_file():
        from .io_utils import CorruptDataError, load_json_with_backup
        prev_data, mstatus = load_json_with_backup(ap.my_makeups_json)
        if mstatus == "corrupt" or not isinstance(prev_data, dict):
            raise CorruptDataError(ap.my_makeups_json, f"Makeup file is corrupt and cannot be recovered: {ap.my_makeups_json.name}")
        for item in prev_data.get("makeups", []):
            if isinstance(item, dict) and item.get("id"):
                account_items[str(item["id"])] = dict(item)
    prev_cnt = len(account_items)
    mk_override_entries = load_manual_overrides(ap.manual_overrides_json).get("entries") or []
    mk_released: set[str] = set()
    raw_unmatched: list[dict[str, Any]] = []
    total_scanned = 0
    accepted_fp_records: list[dict[str, Any]] = []
    seq_logs: list[dict[str, Any]] = []

    for fres in folder_results:
        # 全量模式下自动过滤误录的非单品妆容文件夹；增量模式下仅录几张新图不设 6 张门槛
        if not incremental and fres["scanned"] >= 6 and len(fres["matches"]) < max(2, int(fres["scanned"] * 0.12)):
            continue
        if isinstance(fres.get("seq_align"), dict):
            seq_logs.append(fres["seq_align"])
        total_scanned += fres["scanned"]
        raw_unmatched.extend(fres["unmatched"])
        accepted_fp_records.extend(fres.get("owned_fp_records") or [])
        for m_item in fres["matches"]:
            if len(m_item) >= 3:
                mid, sc, m_crop = str(m_item[0]), float(m_item[1]), m_item[2]
            else:
                mid, sc, m_crop = str(m_item[0]), float(m_item[1]), None
            info = by_id.get(mid)
            if not info:
                continue
            prev = account_items.get(mid)
            # 手动修正记忆闸（与服装一致阈值 0.90）：手动删过的妆容低分重扫进未匹配待确认，不自动复活
            if prev is None and match_override_entry(mk_override_entries, mid, kind="makeup") is not None:
                if sc >= 0.90:
                    mk_released.add(mid)
                else:
                    raw_unmatched.append(
                        {
                            "crop": m_crop,
                            "q_vec": None,
                            "source_folder": str(fres.get("cat_label") or fres.get("detected_cat") or ""),
                            "detected_category": str(info.get("category_name") or ""),
                            "source_page": "",
                            "reason": "manually_removed",
                            "candidates": [{"id": mid, "base_id": mid, "score": round(sc, 4), "category": str(info.get("category_name") or "")}],
                            "best_guess_id": mid,
                            "best_guess_category": str(info.get("category_name") or ""),
                            "best_score": round(sc, 4),
                        }
                    ) if m_crop is not None else None
                    continue
            if prev is None:
                entry = dict(info)
                entry["owned"] = True
                entry["max_score"] = round(sc, 4)
                account_items[mid] = entry
            else:
                prev["max_score"] = max(prev["max_score"], round(sc, 4))
            if m_crop is not None:
                accepted_fp_records.append(
                    {
                        "base_id": mid,
                        "matched_form_id": mid,
                        "form_ids": [mid],
                        "crop": m_crop,
                        "source": "auto",
                    }
                )

    ap = get_account_paths()
    result_list = sorted(
        account_items.values(),
        key=lambda x: (int(x.get("category_index") or 0), -(int(x.get("rarity") or 0)), x["id"]),
    )
    if protect_empty and not result_list and ap.my_makeups_json.exists():
        return None

    matched_ids = set(account_items.keys())
    for _rel_mid in mk_released:
        release_override_on_accept(ap.manual_overrides_json, _rel_mid, kind="makeup")
    # v1.3.1: 保存自动录入的妆容卡片图片指纹，并构建已拥有件指纹抑制索引（只做抑制，绝不凭指纹加件）
    if accepted_fp_records:
        try:
            upsert_fingerprints(
                ap.card_fingerprints_json,
                "makeup",
                accepted_fp_records,
                form_ids_by_base={mid: [mid] for mid in matched_ids},
            )
        except Exception as exc:
            logger.warning("Failed to upsert makeup card fingerprints: %s", exc)
    fp_data = load_fingerprints(ap.card_fingerprints_json)
    owned_fp_index = OwnedFingerprintIndex(
        fp_data.get("makeup") or [],
        owned_form_ids=matched_ids,
        owned_base_ids=matched_ids,
    )

    unmatched_records: list[dict[str, Any]] = []
    # v1.3.1: 向量列表与记录列表严格等长对齐（缺失/损坏裁剪图补 None，杜绝索引错位）
    u_vecs: list[np.ndarray | None] = []
    ap.unmatched_makeups_dir.mkdir(parents=True, exist_ok=True)
    # 始终保留旧未匹配并加载旧裁剪图向量做跨会话去重，避免同区重录/更新录入叠重复条
    if ap.unmatched_makeups_json.is_file():
        from .io_utils import safe_child_file
        try:
            old_um = json.loads(ap.unmatched_makeups_json.read_text(encoding="utf-8"))
            for it in old_um.get("items", []):
                if not isinstance(it, dict):
                    continue
                unmatched_records.append(it)
                vec_item: np.ndarray | None = None
                fn_old = str(it.get("file") or "")
                fp_old = safe_child_file(ap.unmatched_makeups_dir, fn_old) if fn_old else None
                if fp_old and fp_old.is_file():
                    try:
                        with Image.open(fp_old) as im_old:
                            c48_o = _card_to_48(im_old.convert("RGB"))
                        v_o = c48_o[_MM_3]
                        v_o = v_o - v_o.mean()
                        vn_o = float(np.linalg.norm(v_o))
                        if vn_o > 1e-5:
                            vec_item = (v_o / vn_o).astype(np.float32)
                    except Exception:
                        vec_item = None
                u_vecs.append(vec_item)
        except Exception:
            pass

    import re as _re_uid
    max_uid = 0
    for it in unmatched_records:
        m = _re_uid.search(r"(\d+)$", str(it.get("id") or ""))
        if m:
            max_uid = max(max_uid, int(m.group(1)))
    if ap.unmatched_makeups_dir.is_dir():
        for fp in ap.unmatched_makeups_dir.iterdir():
            if fp.is_file():
                m = _re_uid.match(r"^makeup_unmatched_(\d+)\.", fp.name)
                if m:
                    max_uid = max(max_uid, int(m.group(1)))
    next_uid = max_uid + 1
    mk_gap_win = max(get_tier_config("makeup")["gap_min"], 0.035)
    for urec in raw_unmatched:
        reason_u = str(urec.get("reason") or "low_score")
        bg_id = str(urec.get("best_guess_id") or "")
        bg_sc = float(urec.get("best_score") or 0.0)
        if reason_u == "low_score" and bg_id in matched_ids and bg_sc >= 0.56:
            continue
        # 同会话先低分屏生成 manually_removed、后高分屏已接受解除：回收残条
        if reason_u == "manually_removed" and bg_id in matched_ids:
            continue
        # v1.3.1 任务一第 4 点：ambiguous 且分差内候选全部已拥有 -> 剔除
        if reason_u == "ambiguous":
            cands_chk = urec.get("candidates") or []
            gap_ids = [
                str(c["id"])
                for c in cands_chk
                if isinstance(c, dict) and c.get("id") and (bg_sc - float(c.get("score") or 0.0)) <= mk_gap_win + 1e-6
            ]
            if gap_ids and all(gid_c in matched_ids for gid_c in gap_ids):
                continue
        # v1.3.1 任务一第 3 点：新未匹配落盘前查个人图片指纹，与已拥有件高度相似直接抑制（绝不加件）
        _fp_hit_u = owned_fp_index.find_matching_owned(urec.get("crop")) if reason_u != "manually_removed" else None
        if _fp_hit_u is not None and (
            reason_u not in ("orphan_variant", "order_conflict", "ambiguous")
            or str(_fp_hit_u.get("matched_form_id") or _fp_hit_u.get("base_id") or "") == bg_id
        ):
            continue

        qv = urec.get("q_vec")
        valid_pairs = [(idx_v, v_v) for idx_v, v_v in enumerate(u_vecs) if v_v is not None]
        if qv is not None and valid_pairs:
            valid_idxs = [p[0] for p in valid_pairs]
            sims = np.asarray([p[1] for p in valid_pairs]) @ qv
            max_s = float(sims.max())
            if max_s >= 0.92:
                continue
            if max_s >= 0.86:
                bi_orig = valid_idxs[int(np.argmax(sims))]
                if str(unmatched_records[bi_orig].get("best_guess_id") or "") == bg_id:
                    continue
        u_vecs.append(qv if isinstance(qv, np.ndarray) else None)
        uid = next_uid
        next_uid += 1
        fname = f"makeup_unmatched_{uid:04d}.png"
        dst_crop = ap.unmatched_makeups_dir / fname
        tmp_crop = ap.unmatched_makeups_dir / f"{fname}.tmp"
        urec["crop"].save(tmp_crop, format="PNG", compress_level=1)
        import os as _os_c
        _os_c.replace(tmp_crop, dst_crop)
        cands_u = urec.get("candidates") or [
            {
                "id": bg_id,
                "base_id": bg_id,
                "score": round(bg_sc, 4),
                "category": str(urec["best_guess_category"]),
            }
        ]
        unmatched_records.append(
            {
                "id": f"MK_UNMATCHED_{uid:04d}",
                "file": fname,
                "source_folder": urec["source_folder"],
                "detected_category": urec["detected_category"],
                "source_page": urec["source_page"],
                "reason": reason_u,
                "candidates": cands_u[:5],
                "best_guess_id": bg_id,
                "best_guess_category": urec["best_guess_category"],
                "best_score": round(bg_sc, 4),
            }
        )

    if session_dir is not None and seq_logs:
        try:
            from .io_utils import atomic_write_json as _awj_seq
            _awj_seq(
                Path(session_dir) / "seq_align_log.json",
                {"session": session_name, "kind": "makeup", "sections": seq_logs},
                make_backup=False,
            )
        except Exception:
            pass

    by_cat: dict[str, int] = {}
    for x in result_list:
        cn = x["category_name"]
        by_cat[cn] = by_cat.get(cn, 0) + 1

    summary = {
        "capture_session": session_name,
        "incremental": incremental,
        "newly_added_count": max(0, len(result_list) - prev_cnt),
        "folders_scanned": len(folder_results),
        "matched_makeups_count": len(result_list),
        "by_category": by_cat,
        "unmatched_count": len(unmatched_records),
        "total_cards_scanned": total_scanned,
        "elapsed_seconds": round(elapsed, 1),
        "makeups": result_list,
    }
    from .io_utils import atomic_write_json
    atomic_write_json(ap.my_makeups_json, summary, make_backup=True)
    atomic_write_json(
        ap.unmatched_makeups_json,
        {"capture_session": session_name, "count": len(unmatched_records), "items": unmatched_records},
    )
    csv_tmp = ap.my_makeups_csv.with_name(f"{ap.my_makeups_csv.name}.tmp")
    with csv_tmp.open("w", encoding="utf-8-sig", newline="") as f:
        w = csv.writer(f)
        w.writerow(["id", "name", "category_name", "rarity", "style_zh", "set_name", "is_evolved", "max_score"])
        for it in result_list:
            w.writerow(
                [
                    it["id"], it["name"], it["category_name"], it.get("rarity", ""),
                    it.get("style_zh", ""), it.get("set_name", ""), it.get("is_evolved", False), it.get("max_score", 0),
                ]
            )
    import os as _os
    _os.replace(csv_tmp, ap.my_makeups_csv)
    if not incremental and ap.unmatched_makeups_dir.is_dir():
        keep_files = {str(r.get("file") or "") for r in unmatched_records if isinstance(r, dict)}
        for fp in list(ap.unmatched_makeups_dir.iterdir()):
            if fp.is_file() and fp.suffix.lower() in (".png", ".webp", ".jpg", ".jpeg") and fp.name not in keep_files:
                try:
                    fp.unlink(missing_ok=True)
                except OSError:
                    pass
    return summary


def run_makeup_match(
    capture_dir: str | Path | None = None,
    threshold: float = 0.64,
    rebuild_cache: bool = False,
    progress_cb: Callable[[float, str], None] | None = None,
    sort_mode: str | None = None,
) -> dict[str, Any]:
    t0 = time.time()
    if not MAKEUP_CATALOG_JSON.exists():
        raise RuntimeError(t_ui("match.mk_err_missing_catalog"))
    if progress_cb:
        progress_cb(5.0, t_ui("match.mk_loading_cache"))

    catalog = json.loads(MAKEUP_CATALOG_JSON.read_text(encoding="utf-8"))
    by_id = {str(x["id"]): x for x in catalog}
    ids, f_dark, f_gold, f_edge, rgba_mat = build_or_load_makeup_cache(catalog, rebuild=rebuild_cache)
    all_rgb = np.ascontiguousarray(rgba_mat[:, :, :, :3], dtype=np.float32)
    all_alpha = np.ascontiguousarray(rgba_mat[:, :, :, 3:4].astype(np.float32) / 255.0)

    cat_masks: dict[str, list[int]] = {}
    for idx, iid in enumerate(ids):
        cat_masks.setdefault(by_id[iid]["category_name"], []).append(idx)
    cat_masks_np = {k: np.array(v, dtype=np.int64) for k, v in cat_masks.items()}

    ap = get_account_paths()
    cap_dir = Path(capture_dir) if capture_dir else find_latest_makeup_capture_dir()
    eff_sort = str(sort_mode).strip().lower() if sort_mode is not None else _read_makeup_session_sort_mode(cap_dir)
    seq_enabled = eff_sort == "quality"
    assigned_mk_ids = get_assigned_base_ids(ap.card_fingerprints_json, "makeup")
    col_spans = detect_makeup_session_columns(cap_dir)
    subdirs = sorted([d for d in cap_dir.iterdir() if d.is_dir()])
    tasks = []
    for sub in subdirs:
        imgs = sorted(list(sub.glob("*.png")) + list(sub.glob("*.webp")))
        if imgs:
            tasks.append((sub, imgs))
    if not tasks:
        raise RuntimeError(t_ui("match.mk_err_no_shots"))

    total_pages = max(sum(len(im) for _, im in tasks), 1)
    done_pages = 0
    lock = threading.Lock()

    def _run_folder(task: tuple[Path, list[Path]]) -> dict[str, Any]:
        nonlocal done_pages
        sub, imgs = task
        cat_label = sub.name
        is_only = len(imgs) == 1
        det_cat = _detect_makeup_folder_cat(imgs, cat_label, col_spans, ids, by_id, f_dark, f_gold, f_edge, all_rgb, all_alpha)
        sub_idx = cat_masks_np.get(det_cat) if det_cat else None
        if sub_idx is not None and len(sub_idx) > 0:
            s_dark = np.ascontiguousarray(f_dark[sub_idx])
            s_gold = np.ascontiguousarray(f_gold[sub_idx])
            s_edge = np.ascontiguousarray(f_edge[sub_idx])
            s_rgb = np.ascontiguousarray(all_rgb[sub_idx])
            s_alpha = np.ascontiguousarray(all_alpha[sub_idx])
            s_gids = sub_idx
        else:
            s_dark, s_gold, s_edge, s_rgb, s_alpha, s_gids = f_dark, f_gold, f_edge, all_rgb, all_alpha, None

        aligner = QualitySequenceAligner(
            section=det_cat or cat_label,
            enabled=seq_enabled,
            sort_key_fn=lambda mid_k: make_makeup_sort_key(mid_k, by_id),
            assigned_base_ids=assigned_mk_ids,
            warmup_run_len=MAKEUP_WARMUP_RUN_LEN,
        )
        matches: list[tuple[str, float, Image.Image]] = []
        unmatched: list[dict[str, Any]] = []
        prev_vecs: list[np.ndarray] = []
        scanned = 0

        for p in imgs:
            with Image.open(p) as im:
                crops = slice_cards_from_page(im, col_spans=col_spans, is_only_page=is_only)
            cur_vecs: list[np.ndarray] = []
            prev_mat = np.vstack(prev_vecs) if prev_vecs else None
            for crop in crops:
                scanned += 1
                c48 = _card_to_48(crop)
                qv = c48[_MM_3]
                qv = qv - qv.mean()
                qvn = float(np.linalg.norm(qv))
                qv = (qv / qvn).astype(np.float32) if qvn > 1e-5 else np.zeros_like(qv, dtype=np.float32)
                cur_vecs.append(qv)
                if prev_mat is not None and float((prev_mat @ qv).max()) >= 0.985:
                    continue
                bg, bs, sec, cands = _match_one_makeup_card_detailed(
                    c48, qv, s_dark, s_gold, s_edge, s_rgb, s_alpha, s_gids, ids, by_id, crop_img=crop
                )
                passed, reason = evaluate_makeup_gates(bs, sec, threshold=threshold)
                mid = ids[bg]
                inf = by_id[mid]
                if passed:
                    seq_res = aligner.evaluate_match(mid, bs, sec, cands, page=p.name)
                    if seq_res["reject"]:
                        unmatched.append(
                            {
                                "crop": crop, "q_vec": qv, "source_folder": cat_label,
                                "detected_category": det_cat or cat_label, "source_page": p.name,
                                "reason": "order_conflict",
                                "candidates": seq_res["candidates"][:5],
                                "best_guess_id": mid, "best_guess_name": inf["name"],
                                "best_guess_category": inf["category_name"], "best_score": round(bs, 4),
                            }
                        )
                    else:
                        matches.append((mid, bs, crop))
                        aligner.observe_accepted(mid, bs, sec, advance_allowed=seq_res["advance_allowed"])
                else:
                    # 严格单区：跨区仅作未匹配候选提示，绝不写入收藏
                    if s_gids is not None and bs < threshold:
                        fbg, fbs, _fsec, fcands = _match_one_makeup_card_detailed(
                            c48, qv, f_dark, f_gold, f_edge, all_rgb, all_alpha, None, ids, by_id, enable_native=False
                        )
                        if fbs > bs + 0.03 and fcands:
                            top_x = dict(fcands[0])
                            if top_x.get("category") != (det_cat or ""):
                                top_x["is_cross_category"] = True
                                existing_cids = {str(c.get("id")) for c in cands}
                                if str(top_x.get("id")) not in existing_cids:
                                    cands = (cands[:4] + [top_x])[:5]
                    if aligner.active:
                        cands = aligner.rerank_candidates(cands)
                    unmatched.append(
                        {
                            "crop": crop, "q_vec": qv, "source_folder": cat_label,
                            "detected_category": det_cat or cat_label, "source_page": p.name,
                            "reason": reason,
                            "candidates": cands[:5],
                            "best_guess_id": mid, "best_guess_name": inf["name"],
                            "best_guess_category": inf["category_name"], "best_score": round(bs, 4),
                        }
                    )
            prev_vecs = cur_vecs
            with lock:
                done_pages += 1
                if progress_cb:
                    pct = 15.0 + 80.0 * (done_pages / total_pages)
                    progress_cb(pct, t_ui("match.mk_matching_cat", cat=det_cat or cat_label, cur=done_pages, total=total_pages))

        return {
            "scanned": scanned,
            "matches": matches,
            "unmatched": unmatched,
            "seq_align": aligner.finalize_summary(),
        }

    with concurrent.futures.ThreadPoolExecutor(max_workers=min(4, max(2, os.cpu_count() or 2))) as ex:
        fres = list(ex.map(_run_folder, tasks))

    summary = _export_makeup_results(
        cap_dir.name, fres, by_id, time.time() - t0, protect_empty=False, session_dir=cap_dir
    )
    if progress_cb and summary:
        progress_cb(100.0, t_ui("match.mk_done", cnt=summary["matched_makeups_count"], um=summary["unmatched_count"]))
    return summary or {}


class StreamingMakeupMatcher:
    """妆容边录边匹配并发引擎（完全独立于服装 StreamingMatcher）。"""

    def __init__(
        self,
        session_dir: Path,
        on_folder_matched: Callable[[int, int, str], None] | None = None,
        threshold: float = 0.64,
        max_workers: int = 3,
        incremental: bool = False,
        sort_mode: str = "other",
    ) -> None:
        self.session_dir = Path(session_dir)
        self.on_folder_matched = on_folder_matched
        self.threshold = threshold
        self.max_workers = max_workers
        self.incremental = bool(incremental)
        self.sort_mode = str(sort_mode or "other").strip().lower()
        self._ready = threading.Event()
        self._err: Exception | None = None
        self._lock = threading.Lock()
        self._pool: concurrent.futures.ThreadPoolExecutor | None = None
        self._futs: list[concurrent.futures.Future] = []
        self._col_spans: list[tuple[int, int]] | None = None
        self.submitted = 0
        self.matched = 0
        self._t0 = time.time()
        self._by_id: dict[str, dict[str, Any]] = {}
        self._ids: list[str] = []
        self._f_dark = self._f_gold = self._f_edge = self._all_rgb = self._all_alpha = None
        self._cat_masks_np: dict[str, np.ndarray] = {}
        self._existing_makeups: dict[str, dict[str, Any]] = {}
        self._existing_ids: frozenset[str] = frozenset()
        self._assigned_mk_ids: frozenset[str] = frozenset()
        self._inc_page_results: list[dict[str, Any]] = []
        self._inc_prev_vecs: dict[str, list[np.ndarray]] = {}
        self._owned_fp_seen_session: set[str] = set()  # 增量补指纹会话级去重

    def start(self) -> None:
        self._pool = concurrent.futures.ThreadPoolExecutor(max_workers=self.max_workers)

        def _preload() -> None:
            try:
                catalog = json.loads(MAKEUP_CATALOG_JSON.read_text(encoding="utf-8"))
                self._by_id = {str(x["id"]): x for x in catalog}
                ids, fd, fg, fe, rgba = build_or_load_makeup_cache(catalog, rebuild=False)
                self._ids = ids
                self._f_dark, self._f_gold, self._f_edge = fd, fg, fe
                self._all_rgb = np.ascontiguousarray(rgba[:, :, :, :3], dtype=np.float32)
                self._all_alpha = np.ascontiguousarray(rgba[:, :, :, 3:4].astype(np.float32) / 255.0)
                cm: dict[str, list[int]] = {}
                for i, iid in enumerate(ids):
                    cm.setdefault(self._by_id[iid]["category_name"], []).append(i)
                self._cat_masks_np = {k: np.array(v, dtype=np.int64) for k, v in cm.items()}
                ap_init = get_account_paths()
                self._assigned_mk_ids = frozenset(get_assigned_base_ids(ap_init.card_fingerprints_json, "makeup"))
                if ap_init.my_makeups_json.is_file():
                    try:
                        prev_data = json.loads(ap_init.my_makeups_json.read_text(encoding="utf-8"))
                        ids_tmp: set[str] = set()
                        for item in prev_data.get("makeups", []):
                            if isinstance(item, dict) and item.get("id"):
                                mid = str(item["id"])
                                self._existing_makeups[mid] = dict(item)
                                ids_tmp.add(mid)
                        self._existing_ids = frozenset(ids_tmp)
                    except Exception:
                        pass
            except Exception as e:
                self._err = e
            finally:
                self._ready.set()

        threading.Thread(target=_preload, daemon=True).start()

    def wait_ready(self, timeout: float = 180.0) -> None:
        if not self._ready.wait(timeout=timeout):
            raise TimeoutError("makeup matcher initialization timed out")
        if self._err is not None:
            raise self._err

    def has_existing_data(self) -> bool:
        return bool(self._existing_ids)

    def submit_folder(self, folder_path: Path, known_cat: str | None = None) -> None:
        if not self._pool:
            return
        with self._lock:
            self.submitted += 1
        fut = self._pool.submit(self._match_one, Path(folder_path), known_cat)
        with self._lock:
            self._futs.append(fut)

    def _match_one(self, folder: Path, known_cat: str | None) -> dict[str, Any]:
        self._ready.wait()
        if self._err is not None:
            raise self._err
        imgs = sorted(list(folder.glob("*.png")) + list(folder.glob("*.webp")))
        if not imgs:
            return {"scanned": 0, "matches": [], "unmatched": []}
        with self._lock:
            spans = self._col_spans
        if spans is None:
            try:
                with Image.open(imgs[0]) as im:
                    if im.size[1] > im.size[0] * 1.1:
                        spans = detect_3_columns_from_image(im.convert("RGB"))
                        with self._lock:
                            self._col_spans = spans
            except Exception:
                pass

        det = known_cat if (known_cat and known_cat in self._cat_masks_np) else _detect_makeup_folder_cat(
            imgs, folder.name, spans, self._ids, self._by_id,
            self._f_dark, self._f_gold, self._f_edge, self._all_rgb, self._all_alpha,
        )
        sub_idx = self._cat_masks_np.get(det) if det else None
        if sub_idx is not None and len(sub_idx) > 0:
            s_dark = np.ascontiguousarray(self._f_dark[sub_idx])
            s_gold = np.ascontiguousarray(self._f_gold[sub_idx])
            s_edge = np.ascontiguousarray(self._f_edge[sub_idx])
            s_rgb = np.ascontiguousarray(self._all_rgb[sub_idx])
            s_alpha = np.ascontiguousarray(self._all_alpha[sub_idx])
            s_gids = sub_idx
        else:
            s_dark, s_gold, s_edge, s_rgb, s_alpha, s_gids = (
                self._f_dark, self._f_gold, self._f_edge, self._all_rgb, self._all_alpha, None
            )

        seq_enabled = (not self.incremental) and (self.sort_mode == "quality")
        aligner = QualitySequenceAligner(
            section=det or folder.name,
            enabled=seq_enabled,
            sort_key_fn=lambda mid_k: make_makeup_sort_key(mid_k, self._by_id),
            assigned_base_ids=self._assigned_mk_ids,
            warmup_run_len=MAKEUP_WARMUP_RUN_LEN,
        )
        matches: list[tuple[str, float, Image.Image]] = []
        unmatched: list[dict[str, Any]] = []
        prev_vecs: list[np.ndarray] = []
        scanned = 0
        is_only = len(imgs) == 1

        for p_idx, p in enumerate(imgs):
            with Image.open(p) as im:
                crops = slice_cards_from_page(im, col_spans=spans, is_only_page=is_only)
            cur_vecs: list[np.ndarray] = []
            prev_mat = np.vstack(prev_vecs) if prev_vecs else None
            p1_scores: list[float] = []
            p1_hi = 0
            for crop in crops:
                scanned += 1
                c48 = _card_to_48(crop)
                qv = c48[_MM_3]
                qv = qv - qv.mean()
                qvn = float(np.linalg.norm(qv))
                qv = (qv / qvn).astype(np.float32) if qvn > 1e-5 else np.zeros_like(qv, dtype=np.float32)
                cur_vecs.append(qv)
                if prev_mat is not None and float((prev_mat @ qv).max()) >= 0.985:
                    continue
                bg, bs, sec, cands_m = _match_one_makeup_card_detailed(
                    c48, qv, s_dark, s_gold, s_edge, s_rgb, s_alpha, s_gids, self._ids, self._by_id, crop_img=crop
                )
                p1_scores.append(float(bs))
                if bs >= 0.72:
                    p1_hi += 1
                mid = self._ids[bg]
                inf = self._by_id[mid]
                mk_passed, mk_reason = evaluate_makeup_gates(bs, sec, threshold=self.threshold)
                if mk_passed:
                    seq_res = aligner.evaluate_match(mid, bs, sec, cands_m, page=p.name)
                    if seq_res["reject"]:
                        unmatched.append(
                            {
                                "crop": crop, "q_vec": qv, "source_folder": folder.name,
                                "detected_category": det or folder.name, "source_page": p.name,
                                "reason": "order_conflict", "candidates": seq_res["candidates"][:5],
                                "best_guess_id": mid,
                                "best_guess_category": inf["category_name"], "best_score": round(bs, 4),
                            }
                        )
                    else:
                        matches.append((mid, bs, crop))
                        aligner.observe_accepted(mid, bs, sec, advance_allowed=seq_res["advance_allowed"])
                else:
                    if aligner.active:
                        cands_m = aligner.rerank_candidates(cands_m)
                    unmatched.append(
                        {
                            "crop": crop, "q_vec": qv, "source_folder": folder.name,
                            "detected_category": det or folder.name, "source_page": p.name,
                            "reason": mk_reason, "candidates": cands_m[:5],
                            "best_guess_id": mid,
                            "best_guess_category": inf["category_name"], "best_score": round(bs, 4),
                        }
                    )
            if p_idx == 0 and len(p1_scores) >= 2 and (p1_hi / len(p1_scores) < 0.45):
                re_cat = _detect_makeup_folder_cat(
                    [p], f"probe_{folder.name}", spans, self._ids, self._by_id,
                    self._f_dark, self._f_gold, self._f_edge, self._all_rgb, self._all_alpha,
                )
                if re_cat and re_cat != det and re_cat in self._cat_masks_np:
                    det = re_cat
                    sub_idx = self._cat_masks_np[re_cat]
                    s_dark = np.ascontiguousarray(self._f_dark[sub_idx])
                    s_gold = np.ascontiguousarray(self._f_gold[sub_idx])
                    s_edge = np.ascontiguousarray(self._f_edge[sub_idx])
                    s_rgb = np.ascontiguousarray(self._all_rgb[sub_idx])
                    s_alpha = np.ascontiguousarray(self._all_alpha[sub_idx])
                    s_gids = sub_idx
                    matches.clear()
                    unmatched.clear()
                    aligner = QualitySequenceAligner(
                        section=det,
                        enabled=seq_enabled,
                        sort_key_fn=lambda mid_k: make_makeup_sort_key(mid_k, self._by_id),
                        assigned_base_ids=self._assigned_mk_ids,
                        warmup_run_len=MAKEUP_WARMUP_RUN_LEN,
                    )
                    for crop in crops:
                        c48 = _card_to_48(crop)
                        qv = c48[_MM_3]
                        qv = qv - qv.mean()
                        qvn = float(np.linalg.norm(qv))
                        qv = (qv / qvn).astype(np.float32) if qvn > 1e-5 else np.zeros_like(qv, dtype=np.float32)
                        bg, bs, sec, cands_r = _match_one_makeup_card_detailed(
                            c48, qv, s_dark, s_gold, s_edge, s_rgb, s_alpha, s_gids, self._ids, self._by_id, crop_img=crop
                        )
                        mid = self._ids[bg]
                        inf = self._by_id[mid]
                        rp_ok, rp_rsn = evaluate_makeup_gates(bs, sec, threshold=self.threshold)
                        if rp_ok:
                            seq_res = aligner.evaluate_match(mid, bs, sec, cands_r, page=p.name)
                            if seq_res["reject"]:
                                unmatched.append(
                                    {
                                        "crop": crop, "q_vec": qv, "source_folder": folder.name,
                                        "detected_category": det, "source_page": p.name,
                                        "reason": "order_conflict", "candidates": seq_res["candidates"][:5],
                                        "best_guess_id": mid,
                                        "best_guess_category": inf["category_name"], "best_score": round(bs, 4),
                                    }
                                )
                            else:
                                matches.append((mid, bs, crop))
                                aligner.observe_accepted(mid, bs, sec, advance_allowed=seq_res["advance_allowed"])
                        else:
                            if aligner.active:
                                cands_r = aligner.rerank_candidates(cands_r)
                            unmatched.append(
                                {
                                    "crop": crop, "q_vec": qv, "source_folder": folder.name,
                                    "detected_category": det, "source_page": p.name,
                                    "reason": rp_rsn, "candidates": cands_r[:5],
                                    "best_guess_id": mid,
                                    "best_guess_category": inf["category_name"], "best_score": round(bs, 4),
                                }
                            )
            prev_vecs = cur_vecs

        with self._lock:
            self.matched += 1
            mc, sc = self.matched, self.submitted
        if self.on_folder_matched:
            self.on_folder_matched(mc, sc, det or folder.name)
        return {
            "scanned": scanned,
            "matches": matches,
            "unmatched": unmatched,
            "seq_align": aligner.finalize_summary(),
        }

    def match_page_incremental(self, img: Image.Image, cat_name: str, page_path: Path) -> bool:
        """更新录入专用：每截一屏立即匹配，若命中已有妆容则返回 True 指示切换下一区。"""
        self._ready.wait()
        if self._err is not None:
            raise self._err
        with self._lock:
            spans = self._col_spans
        if spans is None:
            if img.size[1] > img.size[0] * 1.1:
                cand = detect_3_columns_from_image(img.convert("RGB"))
                with self._lock:
                    if self._col_spans is None:
                        self._col_spans = cand
                    spans = self._col_spans

        sub_idx = self._cat_masks_np.get(cat_name)
        if sub_idx is not None and len(sub_idx) > 0:
            s_dark = np.ascontiguousarray(self._f_dark[sub_idx])
            s_gold = np.ascontiguousarray(self._f_gold[sub_idx])
            s_edge = np.ascontiguousarray(self._f_edge[sub_idx])
            s_rgb = np.ascontiguousarray(self._all_rgb[sub_idx])
            s_alpha = np.ascontiguousarray(self._all_alpha[sub_idx])
            s_gids = sub_idx
        else:
            s_dark, s_gold, s_edge, s_rgb, s_alpha, s_gids = (
                self._f_dark, self._f_gold, self._f_edge, self._all_rgb, self._all_alpha, None
            )

        crops = slice_cards_from_page(img, col_spans=spans, is_only_page=True)
        prev_vecs = self._inc_prev_vecs.get(cat_name, [])
        prev_mat = np.vstack(prev_vecs) if prev_vecs else None
        cur_vecs: list[np.ndarray] = []

        matches: list[tuple[str, float, Image.Image]] = []
        unmatched: list[dict[str, Any]] = []
        owned_fp_records: list[dict[str, Any]] = []
        _owned_fp_seen = self._owned_fp_seen_session  # 会话级：同妆容整个增量会话只收一条
        strong_owned_hits: set[str] = set()
        mid_owned_hits: set[str] = set()
        card_owned_flags: list[bool] = []
        scanned = 0

        # 更新录入首屏跨区自检：若当前屏在预期妆容分区内高置信命中极低，尝试视觉投票切换真实分区
        eff_cat = cat_name
        if not prev_vecs and len(crops) >= 2 and s_gids is not None:
            hi_probe = 0
            probe_scores: list[float] = []
            for pcrop in crops[:6]:
                c48p = _card_to_48(pcrop)
                qvp = c48p[_MM_3]
                qvp = qvp - qvp.mean()
                qvpn = float(np.linalg.norm(qvp))
                qvp = (qvp / qvpn).astype(np.float32) if qvpn > 1e-5 else np.zeros_like(qvp, dtype=np.float32)
                _, psc, _ = _match_one_makeup_card(c48p, qvp, s_dark, s_gold, s_edge, s_rgb, s_alpha, s_gids)
                probe_scores.append(float(psc))
                if psc >= 0.72:
                    hi_probe += 1
            if probe_scores and (hi_probe / len(probe_scores) < 0.45):
                re_cat = _detect_makeup_folder_cat(
                    [page_path], f"probe_{cat_name}", spans, self._ids, self._by_id,
                    self._f_dark, self._f_gold, self._f_edge, self._all_rgb, self._all_alpha,
                )
                if re_cat and re_cat != cat_name and re_cat in self._cat_masks_np:
                    eff_cat = re_cat
                    sub_idx = self._cat_masks_np[re_cat]
                    s_dark = np.ascontiguousarray(self._f_dark[sub_idx])
                    s_gold = np.ascontiguousarray(self._f_gold[sub_idx])
                    s_edge = np.ascontiguousarray(self._f_edge[sub_idx])
                    s_rgb = np.ascontiguousarray(self._all_rgb[sub_idx])
                    s_alpha = np.ascontiguousarray(self._all_alpha[sub_idx])
                    s_gids = sub_idx

        for crop in crops:
            scanned += 1
            c48 = _card_to_48(crop)
            qv = c48[_MM_3]
            qv = qv - qv.mean()
            qvn = float(np.linalg.norm(qv))
            qv = (qv / qvn).astype(np.float32) if qvn > 1e-5 else np.zeros_like(qv, dtype=np.float32)
            cur_vecs.append(qv)
            if prev_mat is not None and float((prev_mat @ qv).max()) >= 0.985:
                continue
            bg, bs, sec, cands_m = _match_one_makeup_card_detailed(
                c48, qv, s_dark, s_gold, s_edge, s_rgb, s_alpha, s_gids, self._ids, self._by_id, crop_img=crop
            )
            mid = self._ids[bg]
            inf = self._by_id[mid]
            mk_passed, mk_reason = evaluate_makeup_gates(bs, sec, threshold=self.threshold)
            if mk_passed:
                if mid in self._existing_ids:
                    card_owned_flags.append(True)
                    if mid not in _owned_fp_seen:
                        _owned_fp_seen.add(mid)
                        owned_fp_records.append(
                            {"base_id": mid, "matched_form_id": mid, "form_ids": [mid], "crop": crop, "source": "auto"}
                        )
                    if bs >= 0.72:
                        strong_owned_hits.add(mid)
                    elif bs >= 0.64:
                        mid_owned_hits.add(mid)
                    continue
                card_owned_flags.append(False)
                matches.append((mid, bs, crop))
            else:
                card_owned_flags.append(False)
                unmatched.append(
                    {
                        "crop": crop, "q_vec": qv, "source_folder": page_path.parent.name,
                        "detected_category": eff_cat, "source_page": page_path.name,
                        "reason": mk_reason, "candidates": cands_m,
                        "best_guess_id": mid,
                        "best_guess_category": inf["category_name"], "best_score": round(bs, 4),
                    }
                )

        tail_both_owned = len(card_owned_flags) >= 2 and all(card_owned_flags[-2:])
        hit_existing = (
            (len(strong_owned_hits) >= 3)
            or (len(strong_owned_hits) >= 2 and tail_both_owned)
            or ((len(strong_owned_hits) + len(mid_owned_hits)) >= 3 and tail_both_owned)
            or (scanned == 1 and len(strong_owned_hits) >= 1)
        )

        self._inc_prev_vecs[cat_name] = cur_vecs
        with self._lock:
            self._inc_page_results.append(
                {"scanned": scanned, "matches": matches, "unmatched": unmatched, "owned_fp_records": owned_fp_records}
            )
        return hit_existing

    def cancel(self) -> None:
        """Abort in-flight makeup matching without writing any makeup or unmatched files."""
        with self._lock:
            self._futs.clear()
            self._inc_page_results.clear()
        if self._pool:
            try:
                self._pool.shutdown(wait=False, cancel_futures=True)
            except Exception:
                pass
            self._pool = None

    def finalize(self) -> dict[str, Any] | None:
        with self._lock:
            futs = list(self._futs)
            inc_results = list(self._inc_page_results)
        if not futs and not inc_results:
            if self._pool:
                self._pool.shutdown(wait=False)
            return None
        self._ready.wait(timeout=180.0)
        if self._err is not None:
            if self._pool:
                self._pool.shutdown(wait=False, cancel_futures=True)
            raise self._err
        fres = list(inc_results)
        deadline = time.monotonic() + 180.0
        for f in futs:
            rem = max(0.5, deadline - time.monotonic())
            try:
                fres.append(f.result(timeout=rem))
            except Exception:
                continue
        if self._pool:
            self._pool.shutdown(wait=False, cancel_futures=True)
        return _export_makeup_results(
            self.session_dir.name,
            fres,
            self._by_id,
            time.time() - self._t0,
            protect_empty=True,
            incremental=self.incremental,
            existing_items=self._existing_makeups,
            session_dir=self.session_dir,
        )


def rematch_unmatched_makeups(
    threshold: float = 0.64,
    log_cb: Callable[[str], None] = print,
) -> dict[str, Any]:
    """仅针对当前账号未匹配妆容区域的截图重新执行一次匹配，命中项自动并入我的妆容并从未匹配区移除。"""
    t0 = time.time()
    ap = get_account_paths()
    if not ap.unmatched_makeups_json.is_file():
        return {"ok": True, "total": 0, "matched": 0, "remaining": 0, "message": t_ui("match.mk_no_unmatched")}

    try:
        udata = json.loads(ap.unmatched_makeups_json.read_text(encoding="utf-8"))
    except Exception as exc:
        return {"ok": False, "error": t_ui("match.mk_err_read_unmatched", err=exc)}

    prev_session = str(udata.get("capture_session") or "") if isinstance(udata, dict) else ""
    unmatched_items: list[dict[str, Any]] = (
        list(udata.get("items", [])) if isinstance(udata, dict) else (list(udata) if isinstance(udata, list) else [])
    )
    if not unmatched_items:
        return {"ok": True, "total": 0, "matched": 0, "remaining": 0, "message": t_ui("match.mk_no_unmatched")}

    catalog = json.loads(MAKEUP_CATALOG_JSON.read_text(encoding="utf-8"))
    by_id = {str(x["id"]): x for x in catalog}
    ids, dark_vecs, gold_vecs, edge_vecs, rgba_mat = build_or_load_makeup_cache(catalog)
    all_rgb = np.ascontiguousarray(rgba_mat[:, :, :, :3], dtype=np.float32)
    all_alpha = np.ascontiguousarray(rgba_mat[:, :, :, 3:4].astype(np.float32) / 255.0)
    cat_masks_tmp: dict[str, list[int]] = {}
    for idx, mid_i in enumerate(ids):
        info_i = by_id.get(mid_i)
        if info_i:
            cat_masks_tmp.setdefault(str(info_i.get("category_name") or ""), []).append(idx)
    cat_to_indices = {k: np.array(v, dtype=np.int64) for k, v in cat_masks_tmp.items()}

    account_items: dict[str, dict[str, Any]] = {}
    prev_summary: dict[str, Any] = {}
    if ap.my_makeups_json.is_file():
        from .io_utils import CorruptDataError, load_json_with_backup
        prev_summary, mstatus = load_json_with_backup(ap.my_makeups_json)
        if mstatus == "corrupt" or not isinstance(prev_summary, dict):
            raise CorruptDataError(ap.my_makeups_json, f"Makeup file is corrupt and cannot be recovered: {ap.my_makeups_json.name}")
        for item in prev_summary.get("makeups", []):
            if isinstance(item, dict) and item.get("id"):
                account_items[str(item["id"])] = dict(item)

    remaining_items: list[dict[str, Any]] = []
    newly_matched = 0
    matched_fp_records: list[dict[str, Any]] = []
    rem_crops_by_idx: list[tuple[dict[str, Any], Image.Image | None, Path | None]] = []
    mk_override_entries = load_manual_overrides(ap.manual_overrides_json).get("entries") or []
    mk_released: set[str] = set()

    for u in unmatched_items:
        if not isinstance(u, dict):
            continue
        fname = str(u.get("file") or "")
        from .io_utils import safe_child_file
        crop_path = safe_child_file(ap.unmatched_makeups_dir, fname) if fname else None
        if not crop_path or not crop_path.is_file():
            rem_crops_by_idx.append((u, None, crop_path))
            continue

        try:
            with Image.open(crop_path) as im:
                crop = im.convert("RGB")
        except Exception:
            rem_crops_by_idx.append((u, None, crop_path))
            continue

        c48 = _card_to_48(crop)
        v = c48[_MM_3]
        v = v - v.mean()
        n = float(np.linalg.norm(v))
        qv = (v / n).astype(np.float32) if n > 1e-5 else np.zeros_like(v, dtype=np.float32)

        det_cat = str(u.get("detected_category") or "").strip()
        sub_gids = cat_to_indices.get(det_cat) if det_cat else None
        if sub_gids is not None and len(sub_gids) > 0:
            best_global, best_score, sec_sc, cands_m = _match_one_makeup_card_detailed(
                c48,
                qv,
                dark_vecs[sub_gids],
                gold_vecs[sub_gids],
                edge_vecs[sub_gids],
                all_rgb[sub_gids],
                all_alpha[sub_gids],
                sub_gids,
                ids,
                by_id,
                crop_img=crop,
            )
        else:
            best_global, best_score, sec_sc, cands_m = _match_one_makeup_card_detailed(
                c48,
                qv,
                dark_vecs,
                gold_vecs,
                edge_vecs,
                all_rgb,
                all_alpha,
                None,
                ids,
                by_id,
                crop_img=crop,
            )

        mid = ids[best_global]
        info = by_id.get(mid)
        mk_passed, mk_reason = evaluate_makeup_gates(best_score, sec_sc, threshold=threshold)
        # 手动修正记忆闸（与导出侧一致 0.90）：手动删过的妆容 rematch 低分不复活，保留未匹配不删图
        if mk_passed and info and mid not in account_items and match_override_entry(mk_override_entries, mid, kind="makeup") is not None:
            if best_score >= 0.90:
                mk_released.add(mid)
            else:
                mk_passed, mk_reason = False, "manually_removed"
        if mk_passed and info:
            prev = account_items.get(mid)
            if prev is None:
                entry = dict(info)
                entry["owned"] = True
                entry["max_score"] = round(best_score, 4)
                account_items[mid] = entry
            else:
                prev["max_score"] = max(float(prev.get("max_score") or 0.0), round(best_score, 4))
            matched_fp_records.append(
                {"base_id": mid, "matched_form_id": mid, "form_ids": [mid], "crop": crop, "source": "auto"}
            )
            newly_matched += 1
            try:
                crop_path.unlink(missing_ok=True)
            except Exception:
                pass
        else:
            if sub_gids is not None and best_score < threshold:
                _fbg, fbs, _fsec, fcands = _match_one_makeup_card_detailed(
                    c48, qv, dark_vecs, gold_vecs, edge_vecs, all_rgb, all_alpha, None, ids, by_id, enable_native=False
                )
                if fbs > best_score + 0.03 and fcands:
                    top_x = dict(fcands[0])
                    if top_x.get("category") != det_cat:
                        top_x["is_cross_category"] = True
                        ex_ids = {str(c.get("id")) for c in cands_m}
                        if str(top_x.get("id")) not in ex_ids:
                            cands_m = (cands_m[:4] + [top_x])[:5]
            updated_u = dict(u)
            updated_u["reason"] = mk_reason or "low_score"
            updated_u["candidates"] = cands_m
            updated_u["best_guess_id"] = mid
            updated_u.pop("best_guess_name", None)
            updated_u["best_guess_category"] = info.get("category_name", "") if info else ""
            updated_u["best_score"] = round(best_score, 4)
            rem_crops_by_idx.append((updated_u, crop, crop_path))

    owned_mk_ids = set(account_items.keys())
    for _rel_mid in mk_released:
        release_override_on_accept(ap.manual_overrides_json, _rel_mid, kind="makeup")
    if matched_fp_records:
        try:
            upsert_fingerprints(
                ap.card_fingerprints_json,
                "makeup",
                matched_fp_records,
                form_ids_by_base={m: [m] for m in owned_mk_ids},
            )
        except Exception:
            pass

    fp_data = load_fingerprints(ap.card_fingerprints_json)
    owned_fp_idx = OwnedFingerprintIndex(
        fp_data.get("makeup") or [],
        owned_form_ids=owned_mk_ids,
        owned_base_ids=owned_mk_ids,
    )
    mk_gap_win = max(get_tier_config("makeup")["gap_min"], 0.035)
    for ru, rc, rpath in rem_crops_by_idx:
        rsn = str(ru.get("reason") or "low_score")
        bsc = float(ru.get("best_score") or 0.0)
        drop_it = False
        if rsn == "manually_removed" and str(ru.get("best_guess_id") or "") in owned_mk_ids:
            drop_it = True
        if rsn == "ambiguous":
            gids = [
                str(c["id"])
                for c in (ru.get("candidates") or [])
                if isinstance(c, dict) and c.get("id") and (bsc - float(c.get("score") or 0.0)) <= mk_gap_win + 1e-6
            ]
            if gids and all(g in owned_mk_ids for g in gids):
                drop_it = True
        if not drop_it and rsn != "manually_removed" and rc is not None:
            _fp_hit_m = owned_fp_idx.find_matching_owned(rc)
            if _fp_hit_m is not None and (
                rsn not in ("orphan_variant", "order_conflict", "ambiguous")
                or str(_fp_hit_m.get("matched_form_id") or _fp_hit_m.get("base_id") or "")
                == str(ru.get("best_guess_id") or "")
            ):
                drop_it = True
        if drop_it:
            if rpath is not None:
                try:
                    rpath.unlink(missing_ok=True)
                except Exception:
                    pass
            continue
        remaining_items.append(ru)

    if newly_matched > 0:
        result_list = sorted(
            account_items.values(),
            key=lambda x: (int(x.get("category_index") or 0), -(int(x.get("rarity") or 0)), x["id"]),
        )
        by_cat: dict[str, int] = {}
        for x in result_list:
            cn = x["category_name"]
            by_cat[cn] = by_cat.get(cn, 0) + 1

        summary = {
            **prev_summary,
            "capture_session": prev_summary.get("capture_session") or prev_session,
            "matched_makeups_count": len(result_list),
            "by_category": by_cat,
            "unmatched_count": len(remaining_items),
            "makeups": result_list,
        }
        from .io_utils import atomic_write_json
        atomic_write_json(ap.my_makeups_json, summary, make_backup=True)
        csv_tmp = ap.my_makeups_csv.with_name(f"{ap.my_makeups_csv.name}.tmp")
        with csv_tmp.open("w", encoding="utf-8-sig", newline="") as f:
            w = csv.writer(f)
            w.writerow(["id", "name", "category_name", "rarity", "style_zh", "set_name", "is_evolved", "max_score"])
            for it in result_list:
                w.writerow(
                    [
                        it["id"], it["name"], it["category_name"], it.get("rarity", ""),
                        it.get("style_zh", ""), it.get("set_name", ""), it.get("is_evolved", False), it.get("max_score", 0),
                    ]
                )
        import os as _os
        _os.replace(csv_tmp, ap.my_makeups_csv)

    from .io_utils import atomic_write_json
    atomic_write_json(
        ap.unmatched_makeups_json,
        {"capture_session": prev_session, "count": len(remaining_items), "items": remaining_items},
    )

    elapsed = round(time.time() - t0, 1)
    msg = t_ui(
        "match.mk_rematch_done",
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


_MK_PROBE_LOCK = threading.Lock()
_MK_PROBE_CACHE: dict[str, Any] | None = None


def vote_makeup_category_from_crops(crops: list[Image.Image]) -> dict[str, list[float]]:
    """供统一单区录入开录前双库自动识区使用：对卡片列表做妆容 5 单品子区置信度投票。"""
    global _MK_PROBE_CACHE
    if not crops or not MAKEUP_CATALOG_JSON.is_file():
        return {}
    try:
        _st = MAKEUP_CATALOG_JSON.stat()
        _stamp = (_st.st_mtime_ns, _st.st_size)
    except OSError:
        _stamp = None
    with _MK_PROBE_LOCK:
        if _MK_PROBE_CACHE is None or _MK_PROBE_CACHE.get("_stamp") != _stamp:
            catalog = json.loads(MAKEUP_CATALOG_JSON.read_text(encoding="utf-8"))
            by_id = {str(x["id"]): x for x in catalog}
            ids, fd, fg, fe, rgba = build_or_load_makeup_cache(catalog, rebuild=False)
            _MK_PROBE_CACHE = {
                "by_id": by_id,
                "ids": ids,
                "f_dark": fd,
                "f_gold": fg,
                "f_edge": fe,
                "all_rgb": np.ascontiguousarray(rgba[:, :, :, :3], dtype=np.float32),
                "all_alpha": np.ascontiguousarray(rgba[:, :, :, 3:4].astype(np.float32) / 255.0),
                "_stamp": _stamp,
            }
        mc = _MK_PROBE_CACHE

    votes: dict[str, list[float]] = {}
    for crop in crops:
        c48 = _card_to_48(crop)
        qv = c48[_MM_3]
        qv = qv - qv.mean()
        qvn = float(np.linalg.norm(qv))
        qv = (qv / qvn).astype(np.float32) if qvn > 1e-5 else np.zeros_like(qv, dtype=np.float32)
        bg, bs, _ = _match_one_makeup_card(
            c48, qv, mc["f_dark"], mc["f_gold"], mc["f_edge"], mc["all_rgb"], mc["all_alpha"], None
        )
        if bs >= 0.64:
            mcat = str(mc["by_id"][mc["ids"][bg]]["category_name"])
            votes.setdefault(mcat, []).append(float(bs))
    return votes
