#!/usr/bin/env python3
"""Calibrate 128x128 multi-cue weights, 128 trigger thresholds, and gap/orphan gates on CAL split ONLY.

Strictly uses base_id-grouped CAL split (zero leakage from VAL split).
Fits logistic regression (L2-regularized via Newton/BFGS in pure numpy) on
(res_ncc, fg_sim, edge_ncc, shape_iou, color_hist) to separate true-match candidates
from competing-family/competing-variant hard negatives, then normalizes non-negative
weights to sum to 1.0 and sweeps trigger/gap thresholds on CAL.
"""
from __future__ import annotations

import hashlib
import json
import random
import sys
import time
from collections import OrderedDict
from pathlib import Path
from typing import Any

import numpy as np
from PIL import Image

ROOT = Path(__file__).resolve().parent.parent
SRC = ROOT / "src"
TOOLS = Path(__file__).resolve().parent
if str(SRC) not in sys.path:
    sys.path.insert(0, str(SRC))
if str(TOOLS) not in sys.path:
    sys.path.insert(0, str(TOOLS))

import eval_matcher as EM  # noqa: E402
from core import matcher as M  # noqa: E402
from core.image_pack import open_pil_image  # noqa: E402

SZ128 = 128
_M128 = np.ones((SZ128, SZ128), dtype=bool)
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

_LRU: OrderedDict[str, tuple[np.ndarray, np.ndarray]] = OrderedDict()


def load_rgba_128(iid: str) -> tuple[np.ndarray, np.ndarray] | None:
    if iid in _LRU:
        _LRU.move_to_end(iid)
        return _LRU[iid]
    im = open_pil_image("clothes", f"{iid}.webp")
    if im is None:
        return None
    with im:
        rgba = np.asarray(im.convert("RGBA").resize((SZ128, SZ128), Image.Resampling.BILINEAR), dtype=np.float32)
    pair = (
        np.ascontiguousarray(rgba[:, :, :3], dtype=np.float32),
        np.ascontiguousarray(rgba[:, :, 3:4] / 255.0, dtype=np.float32),
    )
    _LRU[iid] = pair
    if len(_LRU) > 512:
        _LRU.popitem(last=False)
    return pair


def estimate_col_bg_128(c128: np.ndarray) -> np.ndarray:
    band = c128[24:100, :, :]
    col_bg = np.percentile(band, 35, axis=0)
    pad = np.pad(col_bg, ((4, 4), (0, 0)), mode="edge")
    sm = sum(pad[i : i + SZ128] for i in range(9)) / 9.0
    return sm.reshape(1, SZ128, 3).astype(np.float32)


def scale_card_128(crop_img: Image.Image, scale: float) -> np.ndarray:
    if abs(scale - 1.0) < 1e-4:
        return np.asarray(crop_img.convert("RGB").resize((SZ128, SZ128), Image.Resampling.BILINEAR), dtype=np.float32)
    rgb = crop_img.convert("RGB")
    tw = max(16, int(round(SZ128 * scale)))
    th = max(16, int(round(SZ128 * scale)))
    rs = rgb.resize((tw, th), Image.Resampling.BILINEAR)
    arr = np.asarray(rs, dtype=np.float32)
    if scale > 1.0:
        x0 = (tw - SZ128) // 2
        y0 = (th - SZ128) // 2
        return np.ascontiguousarray(arr[y0 : y0 + SZ128, x0 : x0 + SZ128, :])
    out = np.empty((SZ128, SZ128, 3), dtype=np.float32)
    x0 = (SZ128 - tw) // 2
    y0 = (SZ128 - th) // 2
    # Fill border with edge median
    bg_fill = np.median(arr[20:-20, :4, :].reshape(-1, 3), axis=0) if th > 44 else np.array([72.0, 74.0, 102.0], dtype=np.float32)
    out[:, :, :] = bg_fill
    out[y0 : y0 + th, x0 : x0 + tw, :] = arr
    return out


def compute_5_cues_128(
    c128: np.ndarray,
    bg_col: np.ndarray,
    q_res: np.ndarray,
    q_edge: np.ndarray,
    q_fg_soft: np.ndarray,
    iid: str,
    m: np.ndarray,
    m3: np.ndarray,
    mf: np.ndarray,
) -> np.ndarray | None:
    pair = load_rgba_128(iid)
    if pair is None:
        return None
    rgb, alp = pair
    comp = rgb * alp + bg_col * (1.0 - alp)
    c_res = comp - bg_col

    # 1. Residual RGB NCC
    qv = q_res[m3]
    qv = qv - qv.mean()
    cv = c_res[m3]
    cv = cv - cv.mean()
    qn = float(np.linalg.norm(qv))
    cn = float(np.linalg.norm(cv))
    res_ncc = float((qv @ cv) / (qn * cn)) if (qn > 1e-5 and cn > 1e-5) else 0.0

    # 2. Foreground RGB similarity
    a2d = alp[:, :, 0]
    fg_w = a2d * mf
    w_sum = float(fg_w.sum())
    diff = np.abs(c128 - comp).mean(axis=2)
    fg_mae = float((diff * fg_w).sum() / max(w_sum, 1e-5) / 255.0) if w_sum > 20.0 else 1.0
    fg_sim = float(np.clip(1.0 - fg_mae * 2.4, 0.0, 1.0))

    # 3. Edge gradient NCC
    qe = q_edge[m]
    qe = qe - qe.mean()
    ce = M._grad_mag(c_res.mean(axis=2))[m]
    ce = ce - ce.mean()
    qen = float(np.linalg.norm(qe))
    cen = float(np.linalg.norm(ce))
    edge_ncc = float((qe @ ce) / (qen * cen)) if (qen > 1e-5 and cen > 1e-5) else 0.0

    # 4. Alpha shape soft Dice (coverage + silhouette overlap against query residual magnitude)
    t_fg = a2d * mf
    q_fg = q_fg_soft * mf
    inter = float(np.minimum(t_fg, q_fg).sum())
    denom = float(t_fg.sum() + q_fg.sum())
    shape_dice = float((2.0 * inter) / max(denom, 1e-5)) if denom > 20.0 else 0.0

    # 5. Foreground color distribution cosine (per-channel 12-bin + chroma 12-bin = 48-dim)
    fg_mask = (a2d > 0.20) & m
    if int(fg_mask.sum()) >= 24:
        q_px = c128[fg_mask]
        t_px = comp[fg_mask]
        h_q = []
        h_t = []
        for ch in range(3):
            hq, _ = np.histogram(q_px[:, ch], bins=12, range=(0.0, 256.0))
            ht, _ = np.histogram(t_px[:, ch], bins=12, range=(0.0, 256.0))
            h_q.append(hq.astype(np.float32))
            h_t.append(ht.astype(np.float32))
        q_sat = q_px.max(axis=1) - q_px.min(axis=1)
        t_sat = t_px.max(axis=1) - t_px.min(axis=1)
        hqs, _ = np.histogram(q_sat, bins=12, range=(0.0, 256.0))
        hts, _ = np.histogram(t_sat, bins=12, range=(0.0, 256.0))
        h_q.append(hqs.astype(np.float32))
        h_t.append(hts.astype(np.float32))
        vq = np.concatenate(h_q)
        vt = np.concatenate(h_t)
        vqn = float(np.linalg.norm(vq))
        vtn = float(np.linalg.norm(vt))
        color_hist = float((vq @ vt) / (vqn * vtn)) if (vqn > 1e-5 and vtn > 1e-5) else 0.0
    else:
        color_hist = fg_sim

    return np.array([res_ncc, fg_sim, edge_ncc, shape_dice, color_hist], dtype=np.float32)


def fit_logistic_nonneg(X: np.ndarray, y: np.ndarray, l2: float = 1.0) -> np.ndarray:
    """Fit L2-regularized logistic regression on standardized features, return normalized non-negative weights."""
    mu = X.mean(axis=0)
    sd = np.maximum(X.std(axis=0), 1e-5)
    Xs = (X - mu) / sd
    d = Xs.shape[1]
    w = np.zeros(d, dtype=np.float64)
    b = 0.0
    lr = 0.15
    n = float(len(y))
    for _ in range(400):
        z = np.clip(Xs @ w + b, -30.0, 30.0)
        p = 1.0 / (1.0 + np.exp(-z))
        err = p - y
        gw = (Xs.T @ err) / n + (l2 / n) * w
        gb = float(err.mean())
        w -= lr * gw
        b -= lr * gb
    # Convert standardized coefficients to positive raw-scale weights
    raw_w = np.maximum(w / sd, 0.0)
    if raw_w.sum() <= 1e-9:
        raw_w = np.array([0.30, 0.25, 0.25, 0.10, 0.10], dtype=np.float64)
    raw_w = raw_w / raw_w.sum()
    return raw_w


def main() -> int:
    t0 = time.perf_counter()
    tables = EM.load_matcher_tables()
    ids = tables["ids"]
    icon_index = tables["icon_index"]
    clothes_by_id = tables["clothes_by_id"]

    # Build CAL calibration pool:
    # 1) All confusable-pair forms in CAL split + 2) Stratified 800 CAL forms (heavy on small accessories)
    cal_ids = [iid for iid in ids if EM.family_split(str(icon_index[iid]["base_id"])) == "cal"]
    conf_cal: list[str] = []
    if EM.CONFUSABLE_JSON.is_file():
        cdata = json.loads(EM.CONFUSABLE_JSON.read_text(encoding="utf-8"))
        cset = set()
        for p in cdata.get("pairs", []):
            cset.add(p["id_a"])
            cset.add(p["id_b"])
        conf_cal = sorted(i for i in cset if i in icon_index and EM.family_split(str(icon_index[i]["base_id"])) == "cal")

    rng_pick = random.Random(EM.SEED + 777)
    small_cal = [i for i in cal_ids if icon_index[i]["category_name"] in EM.SMALL_ACCESSORY_CATS]
    other_cal = [i for i in cal_ids if icon_index[i]["category_name"] not in EM.SMALL_ACCESSORY_CATS]
    rng_pick.shuffle(small_cal)
    rng_pick.shuffle(other_cal)
    sample_forms = list(dict.fromkeys(conf_cal + small_cal[:350] + other_cal[:450]))
    print(f"CAL calibration forms: {len(sample_forms)} (confusable_cal={len(conf_cal)})", flush=True)

    X_list: list[np.ndarray] = []
    y_list: list[float] = []
    # Also store per-sample candidate cue bundles for pairwise ranking evaluation
    bundles: list[tuple[str, str, list[tuple[str, str, np.ndarray]]]] = []

    for iid in sample_forms:
        im = open_pil_image("clothes", f"{iid}.webp")
        if im is None:
            continue
        rgba = im.convert("RGBA")
        im.close()
        info = icon_index[iid]
        cname = info["category_name"]
        true_base = str(info["base_id"])
        rarity = int(clothes_by_id.get(true_base, {}).get("version") or 4)
        s_dark, s_gold, s_edge, s_rgb, s_alpha, s_gids = tables["cat_slices"][cname]
        form_seed = int.from_bytes(hashlib.md5(f"{EM.SEED}:cal:{iid}".encode()).digest()[:4], "little")
        rng = random.Random(form_seed)

        # Generate 2 hard/mixed samples per form
        for s_idx in range(2):
            card_img, _ = EM.synthesize_card(rgba, rng, size=160, rarity=rarity, force_hard=(s_idx == 1))
            c32 = M.card_to_32(card_img)
            has_info = M._has_hover_info_badge(c32)
            qv = c32[M._MASK_3]
            qv = qv - qv.mean()
            qvn = float(np.linalg.norm(qv))
            qv = (qv / qvn).astype(np.float32) if qvn > 1e-5 else np.zeros_like(qv, dtype=np.float32)

            # Rough + 32 rerank to get top 3 families
            q_edge = M._grad_mag(c32.mean(axis=2))[M._MASK]
            q_edge = q_edge - q_edge.mean()
            qen = float(np.linalg.norm(q_edge))
            qe_vec = (q_edge / qen).astype(np.float32) if qen > 1e-5 else np.zeros_like(q_edge, dtype=np.float32)
            s_rough = 0.68 * np.maximum(s_dark @ qv, s_gold @ qv) + 0.32 * (s_edge @ qe_vec)
            k = min(64, len(s_rough))
            top_loc = np.argpartition(s_rough, -k)[-k:]
            ref = M.rerank_multicue(c32, s_rgb[top_loc], s_alpha[top_loc], has_info=has_info)
            ord_r = np.argsort(ref)[::-1]

            # Collect top 3 distinct families + ensure true iid included if in top 64
            fams_seen: list[str] = []
            cand_iids: list[str] = []
            seen_i: set[str] = set()
            for oi in ord_r:
                g = int(s_gids[int(top_loc[int(oi)])])
                ciid = ids[g]
                cbid = str(icon_index[ciid]["base_id"])
                if cbid not in fams_seen:
                    if len(fams_seen) >= 3:
                        continue
                    fams_seen.append(cbid)
                if ciid not in seen_i and len(cand_iids) < 10:
                    seen_i.add(ciid)
                    cand_iids.append(ciid)
            if iid not in seen_i:
                continue

            # Extract 128 cues (best over small shifts)
            c128_0 = scale_card_128(card_img, 1.0)
            bg_col = estimate_col_bg_128(c128_0)
            m = _M128_NOINFO if has_info else _M128
            m3 = _M128_NOINFO_3 if has_info else _M128_3
            mf = _M128_NOINFO_F if has_info else _M128_F

            q_res = c128_0 - bg_col
            q_edg = M._grad_mag(q_res.mean(axis=2))
            q_mag = np.abs(q_res).mean(axis=2)
            q_fg_soft = np.clip((q_mag - 12.0) / 36.0, 0.0, 1.0)

            b_items: list[tuple[str, str, np.ndarray]] = []
            for ciid in cand_iids:
                cues = compute_5_cues_128(c128_0, bg_col, q_res, q_edg, q_fg_soft, ciid, m, m3, mf)
                if cues is None:
                    continue
                cbid = str(icon_index[ciid]["base_id"])
                X_list.append(cues)
                y_list.append(1.0 if ciid == iid else 0.0)
                b_items.append((ciid, cbid, cues))
            if b_items:
                bundles.append((iid, true_base, b_items))

    X = np.asarray(X_list, dtype=np.float64)
    y = np.asarray(y_list, dtype=np.float64)
    w_logreg = fit_logistic_nonneg(X, y, l2=10.0)

    # Also fit family-only logistic regression (distinguish true family vs wrong family)
    Xf_list, yf_list = [], []
    for _tiid, tbid, b_items in bundles:
        for _ciid, cbid, cues in b_items:
            Xf_list.append(cues)
            yf_list.append(1.0 if cbid == tbid else 0.0)
    w_fam = fit_logistic_nonneg(np.asarray(Xf_list, dtype=np.float64), np.asarray(yf_list, dtype=np.float64), l2=10.0)

    # Blend exact-form & family weights and compare ranking accuracy on CAL bundles
    cue_names = ["res_ncc", "fg_sim", "edge_ncc", "shape_dice", "color_hist"]
    candidates_w = {
        "old_3cue_64": np.array([0.35, 0.30, 0.35, 0.0, 0.0]),
        "logreg_exact": w_logreg,
        "logreg_family": w_fam,
        "logreg_blend": (0.5 * w_logreg + 0.5 * w_fam),
    }

    # Fine Dirichlet/grid search around blend maximizing (family_top1 + exact_top1)
    best_grid_w = candidates_w["logreg_blend"].copy()
    best_grid_obj = -1.0
    rng_g = random.Random(42)
    for _ in range(300):
        cand = np.array([
            rng_g.uniform(0.15, 0.40),
            rng_g.uniform(0.15, 0.38),
            rng_g.uniform(0.12, 0.35),
            rng_g.uniform(0.05, 0.25),
            rng_g.uniform(0.05, 0.25),
        ])
        cand /= cand.sum()
        fam_ok = 0
        ex_ok = 0
        for tiid, tbid, b_items in bundles:
            best_c = max(b_items, key=lambda x: float(x[2] @ cand))
            if best_c[1] == tbid:
                fam_ok += 1
            if best_c[0] == tiid:
                ex_ok += 1
        obj = 0.65 * (fam_ok / len(bundles)) + 0.35 * (ex_ok / len(bundles))
        if obj > best_grid_obj:
            best_grid_obj = obj
            best_grid_w = cand
    candidates_w["grid_opt"] = best_grid_w

    report: dict[str, Any] = {
        "cal_bundles": len(bundles),
        "cal_pairs_n": len(X),
        "cue_names": cue_names,
        "elapsed_sec": round(time.perf_counter() - t0, 2),
        "weights_comparison": {},
    }
    for name, w in candidates_w.items():
        fam_ok = 0
        ex_ok = 0
        for tiid, tbid, b_items in bundles:
            best_c = max(b_items, key=lambda x: float(x[2] @ w))
            if best_c[1] == tbid:
                fam_ok += 1
            if best_c[0] == tiid:
                ex_ok += 1
        report["weights_comparison"][name] = {
            "weights": {k: round(float(v), 4) for k, v in zip(cue_names, w)},
            "family_top1_pct": round(fam_ok / max(1, len(bundles)) * 100.0, 3),
            "exact_top1_pct": round(ex_ok / max(1, len(bundles)) * 100.0, 3),
        }

    print(json.dumps(report, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
