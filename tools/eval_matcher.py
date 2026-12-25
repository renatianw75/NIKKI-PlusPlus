#!/usr/bin/env python3
"""NIKKI++ Matcher Quantitative Benchmark, Confusable Pairs & Calibration Tool.

Reproducible evaluation harness for matcher upgrades (v1.3.0):
- Synthetic degradation dataset covering all 9,691 icon forms (>=4 samples/form, fixed seed)
- Family-grouped split (cal 50% / val 50% by base_id, zero family leakage)
- Fine-accessory focus slice (颈饰, 耳饰, 戒指, 腕饰, 胸饰)
- Offline same-category nearest-neighbor confusable pairs list (including 1022740093 <-> 1022740377)
- Real-capture single-category benchmark (timing, memory, unmatched count)
"""
from __future__ import annotations

import argparse
import concurrent.futures
import hashlib
import io
import json
import math
import os
import random
import sys
import time
import tracemalloc
from collections import defaultdict
from pathlib import Path
from typing import Any

import numpy as np
from PIL import Image, ImageDraw, ImageFilter

ROOT = Path(__file__).resolve().parent.parent
SRC = ROOT / "src"
if str(SRC) not in sys.path:
    sys.path.insert(0, str(SRC))

from core import matcher as M  # noqa: E402
from core.image_pack import open_pil_image  # noqa: E402
from core.paths import CLOTHES_JSON, ICON_INDEX_JSON  # noqa: E402

SEED = 20261225
SMALL_ACCESSORY_CATS = frozenset({
    "饰品/颈饰",
    "饰品/耳饰",
    "饰品/戒指",
    "饰品/腕饰",
    "饰品/胸饰",
})
DIEZHU_ID = "1022740093"      # 梦城花路·蝶驻 (glow_up of 1020740093)
MIWU_ID = "1022740377"        # 迷雾簇影·幽然 (glow_up of 1020740377)
CONFUSABLE_JSON = Path(__file__).resolve().parent / "confusable_pairs.json"


def family_split(base_id: str) -> str:
    """Deterministic 50/50 split strictly by base_id (zero family leakage)."""
    h = hashlib.md5(f"nikki_split_v1:{base_id}".encode("utf-8")).digest()
    return "cal" if (h[0] & 1) == 0 else "val"


def synthesize_card(
    rgba_im: Image.Image,
    rng: random.Random,
    *,
    size: int = 160,
    rarity: int = 5,
    force_hard: bool = False,
) -> tuple[Image.Image, dict[str, Any]]:
    """Synthesize a realistic Infinity Nikki wardrobe card from a transparent icon."""
    # 1. Background gradient: dark purple (~80%) or selected gold (~20%)
    is_gold = rng.random() < 0.20
    if is_gold:
        base_l = np.array([
            rng.uniform(192, 224),
            rng.uniform(168, 200),
            rng.uniform(140, 174),
        ], dtype=np.float32)
        base_r = base_l + np.array([rng.uniform(-16, 16), rng.uniform(-14, 14), rng.uniform(-14, 14)], dtype=np.float32)
    else:
        base_l = np.array([
            rng.uniform(58, 92),
            rng.uniform(60, 94),
            rng.uniform(86, 124),
        ], dtype=np.float32)
        base_r = base_l + np.array([rng.uniform(-18, 22), rng.uniform(-16, 20), rng.uniform(-18, 22)], dtype=np.float32)

    xs = np.linspace(0.0, 1.0, size, dtype=np.float32)[None, :, None]
    ys = np.linspace(0.0, 1.0, size, dtype=np.float32)[:, None, None]
    bg = base_l[None, None, :] * (1.0 - xs) + base_r[None, None, :] * xs
    # Vertical soft gradient + occasional 5-star vertical light pillar
    bg = bg + (ys - 0.5) * rng.uniform(-14.0, 14.0)
    if rarity >= 5 and rng.random() < 0.45:
        cx = size * rng.uniform(0.38, 0.62)
        pillar = np.exp(-((np.arange(size, dtype=np.float32) - cx) ** 2) / (2.0 * (size * 0.14) ** 2))
        bg = bg + pillar[None, :, None] * rng.uniform(10.0, 28.0)
    bg = np.clip(bg, 0, 255)

    # 2. Scale (0.97..1.03) and shift (+-3px at 160px card size)
    scale = rng.uniform(0.97, 1.03)
    dx = rng.uniform(-3.0, 3.0)
    dy = rng.uniform(-3.0, 3.0)
    fade = rng.uniform(0.55, 0.85) if force_hard else rng.uniform(0.55, 1.0)
    blur_r = rng.uniform(0.5, 1.5) if force_hard else (rng.uniform(0.0, 1.5) if rng.random() < 0.65 else 0.0)
    jpeg_q = rng.randint(58, 82) if force_hard else rng.randint(62, 95)
    has_info = rng.random() < 0.18
    has_palette = rng.random() < 0.65

    # Resize icon with scale and paste onto canvas with subpixel-rounded offset
    tw = max(16, int(round(size * scale)))
    th = max(16, int(round(size * scale)))
    scaled = rgba_im.resize((tw, th), Image.Resampling.BILINEAR)
    canvas = Image.new("RGBA", (size, size), (0, 0, 0, 0))
    px = int(round((size - tw) / 2.0 + dx))
    py = int(round((size - th) / 2.0 + dy))
    canvas.paste(scaled, (px, py))

    fg = np.asarray(canvas, dtype=np.float32)
    alpha = (fg[:, :, 3:4] / 255.0) * fade
    comp = fg[:, :, :3] * alpha + bg * (1.0 - alpha)
    card_img = Image.fromarray(np.clip(comp, 0, 255).astype(np.uint8), mode="RGB")

    # 3. Overlay realistic UI badges (top stars, bottom-right dye palette, optional top-left (i))
    draw = ImageDraw.Draw(card_img)
    n_stars = max(3, min(5, int(rarity or 4)))
    star_y = int(size * 0.05)
    for si in range(n_stars):
        sx = int(size * (0.90 - si * 0.095))
        r = max(2, int(size * 0.025))
        draw.ellipse((sx - r, star_y - r, sx + r, star_y + r), fill=(246, 234, 198))
    if has_palette:
        pr = max(4, int(size * 0.068))
        pcx, pcy = int(size * 0.89), int(size * 0.89)
        draw.ellipse((pcx - pr, pcy - pr, pcx + pr, pcy + pr), fill=(238, 236, 245))
    if has_info:
        ir = max(4, int(size * 0.075))
        icx, icy = int(size * 0.13), int(size * 0.13)
        draw.ellipse((icx - ir, icy - ir, icx + ir, icy + ir), fill=(236, 234, 242))

    # 4. Gaussian blur (0..1.5px)
    if blur_r > 0.05:
        card_img = card_img.filter(ImageFilter.GaussianBlur(radius=blur_r))

    # 5. JPEG compression noise
    if jpeg_q < 94:
        buf = io.BytesIO()
        card_img.save(buf, format="JPEG", quality=jpeg_q)
        buf.seek(0)
        card_img = Image.open(buf).convert("RGB")
        card_img.load()

    meta = {
        "is_gold": is_gold,
        "scale": round(scale, 4),
        "dx": round(dx, 2),
        "dy": round(dy, 2),
        "fade": round(fade, 3),
        "blur": round(blur_r, 3),
        "jpeg_q": jpeg_q,
        "has_info": has_info,
    }
    return card_img, meta


def load_matcher_tables():
    clothes_list = json.loads(CLOTHES_JSON.read_text(encoding="utf-8"))
    clothes_by_id = {str(c["id"]): c for c in clothes_list}
    icon_index = json.loads(ICON_INDEX_JSON.read_text(encoding="utf-8"))
    ids, f_dark, f_gold, f_edge, rgba_mat = M.build_or_load_cache(
        icon_index, rebuild=False, log_cb=lambda _s: None
    )
    all_rgb = np.ascontiguousarray(rgba_mat[:, :, :, :3], dtype=np.float32)
    all_alpha = np.ascontiguousarray(rgba_mat[:, :, :, 3:4].astype(np.float32) / 255.0)
    cat_masks: dict[str, list[int]] = defaultdict(list)
    family_map: dict[str, list[int]] = defaultdict(list)
    id_to_gid: dict[str, int] = {}
    for idx, iid in enumerate(ids):
        id_to_gid[iid] = idx
        info = icon_index[iid]
        cname = info["category_name"]
        cat_masks[cname].append(idx)
        family_map[str(info["base_id"])].append(idx)
    cat_slices: dict[str, tuple[Any, ...]] = {}
    for cname, idxs in cat_masks.items():
        arr = np.array(idxs, dtype=np.int64)
        cat_slices[cname] = (
            np.ascontiguousarray(f_dark[arr]),
            np.ascontiguousarray(f_gold[arr]),
            np.ascontiguousarray(f_edge[arr]),
            np.ascontiguousarray(all_rgb[arr]),
            np.ascontiguousarray(all_alpha[arr]),
            arr,
        )
    return {
        "clothes_by_id": clothes_by_id,
        "icon_index": icon_index,
        "ids": ids,
        "id_to_gid": id_to_gid,
        "f_dark": f_dark,
        "f_gold": f_gold,
        "f_edge": f_edge,
        "all_rgb": all_rgb,
        "all_alpha": all_alpha,
        "family_map": dict(family_map),
        "cat_slices": cat_slices,
    }


def build_confusable_pairs(tables: dict[str, Any], top_n: int = 250) -> dict[str, Any]:
    """Compute same-category non-same-family nearest neighbors across all 9,691 forms."""
    ids = tables["ids"]
    icon_index = tables["icon_index"]
    pairs: list[dict[str, Any]] = []
    seen_pair: set[tuple[str, str]] = set()
    diezhu_miwu_sim = None

    for cname, (s_dark, s_gold, s_edge, _s_rgb, _s_alpha, s_gids) in tables["cat_slices"].items():
        n = len(s_gids)
        if n < 2:
            continue
        # Cosine similarity in 32x32 rough space (0.68 max(dark, gold) + 0.32 edge)
        sim_d = s_dark @ s_dark.T
        sim_g = s_gold @ s_gold.T
        sim_e = s_edge @ s_edge.T
        sim = 0.68 * np.maximum(sim_d, sim_g) + 0.32 * sim_e
        base_ids = [str(icon_index[ids[int(g)]]["base_id"]) for g in s_gids]
        iids = [ids[int(g)] for g in s_gids]

        # Record exact similarity for 蝶驻 <-> 迷雾簇影·幽然 if present
        if DIEZHU_ID in iids and MIWU_ID in iids:
            ia = iids.index(DIEZHU_ID)
            ib = iids.index(MIWU_ID)
            diezhu_miwu_sim = float(sim[ia, ib])

        for i in range(n):
            bi = base_ids[i]
            row = sim[i]
            # Mask same family
            best_j = -1
            best_sc = -1.0
            # Fast argpartition top 12 to skip same family
            k = min(12, n)
            top_js = np.argpartition(row, -k)[-k:]
            for j in top_js:
                jj = int(j)
                if base_ids[jj] != bi and float(row[jj]) > best_sc:
                    best_sc = float(row[jj])
                    best_j = jj
            if best_j < 0:
                continue
            a, b = (iids[i], iids[best_j]) if iids[i] < iids[best_j] else (iids[best_j], iids[i])
            if (a, b) in seen_pair:
                continue
            seen_pair.add((a, b))
            pairs.append({
                "id_a": a,
                "name_a": icon_index[a]["variant_name"],
                "base_a": icon_index[a]["base_id"],
                "id_b": b,
                "name_b": icon_index[b]["variant_name"],
                "base_b": icon_index[b]["base_id"],
                "category": cname,
                "rough_sim": round(best_sc, 4),
            })

    pairs.sort(key=lambda x: x["rough_sim"], reverse=True)
    selected = pairs[:top_n]
    # Ensure 蝶驻 <-> 迷雾簇影·幽然 is always included in the regression list
    has_dm = any(
        {p["id_a"], p["id_b"]} == {DIEZHU_ID, MIWU_ID} for p in selected
    )
    if not has_dm and DIEZHU_ID in icon_index and MIWU_ID in icon_index:
        selected.append({
            "id_a": DIEZHU_ID,
            "name_a": icon_index[DIEZHU_ID]["variant_name"],
            "base_a": icon_index[DIEZHU_ID]["base_id"],
            "id_b": MIWU_ID,
            "name_b": icon_index[MIWU_ID]["variant_name"],
            "base_b": icon_index[MIWU_ID]["base_id"],
            "category": icon_index[DIEZHU_ID]["category_name"],
            "rough_sim": round(diezhu_miwu_sim or 0.0, 4),
            "pinned_regression": True,
        })

    out = {
        "seed": SEED,
        "total_forms": len(ids),
        "diezhu_miwu_rough_sim": round(diezhu_miwu_sim or 0.0, 4),
        "count": len(selected),
        "pairs": selected,
    }
    CONFUSABLE_JSON.write_text(json.dumps(out, ensure_ascii=False, indent=2), encoding="utf-8")
    return out


def _check_in_top64(
    c32: np.ndarray,
    qv: np.ndarray,
    true_gid: int,
    s_dark: np.ndarray,
    s_gold: np.ndarray,
    s_edge: np.ndarray,
    s_gids: np.ndarray,
) -> bool:
    q_edge = M._grad_mag(c32.mean(axis=2))[M._MASK]
    q_edge = q_edge - q_edge.mean()
    qen = float(np.linalg.norm(q_edge))
    qe_vec = (q_edge / qen).astype(np.float32) if qen > 1e-5 else np.zeros_like(q_edge, dtype=np.float32)
    s_rough = 0.68 * np.maximum(s_dark @ qv, s_gold @ qv) + 0.32 * (s_edge @ qe_vec)
    k = min(64, len(s_rough))
    top_loc = np.argpartition(s_rough, -k)[-k:]
    top_gids = s_gids[top_loc]
    return bool(np.any(top_gids == true_gid))


def evaluate_single_sample(
    tables: dict[str, Any],
    iid: str,
    card_img: Image.Image,
    *,
    mode: str = "current",
    threshold: float = 0.62,
    variant_threshold: float = 0.70,
    enable_128: bool = True,
    gap_hi: float = 0.80,
    gap_min: float = 0.03,
    orphan_thr: float = 0.85,
) -> dict[str, Any]:
    """Run matcher on one synthesized card and classify outcome."""
    ids = tables["ids"]
    icon_index = tables["icon_index"]
    info = icon_index[iid]
    cname = info["category_name"]
    true_base = str(info["base_id"])
    true_gid = tables["id_to_gid"][iid]
    s_dark, s_gold, s_edge, s_rgb, s_alpha, s_gids = tables["cat_slices"][cname]

    c32 = M.card_to_32(card_img)
    qv = c32[M._MASK_3]
    qv = qv - qv.mean()
    qvn = float(np.linalg.norm(qv))
    qv = (qv / qvn).astype(np.float32) if qvn > 1e-5 else np.zeros_like(qv, dtype=np.float32)

    in_top64 = _check_in_top64(c32, qv, true_gid, s_dark, s_gold, s_edge, s_gids)

    t0 = time.perf_counter()
    used_128 = False
    if mode == "current" or not hasattr(M, "match_single_card_detailed"):
        best_global, best_score, base_sc, fam_sec, other_best = M.match_single_card_presliced(
            c32, qv, s_dark, s_gold, s_edge, s_rgb, s_alpha, s_gids,
            tables["all_rgb"], tables["all_alpha"], tables["family_map"],
            ids, icon_index, top_k=64, crop_img=card_img,
        )
        in_cat_rescue = (best_score >= 0.56 and (best_score - other_best) >= 0.065)
        passed = (best_score >= threshold) or in_cat_rescue
        reason = "" if passed else "low_score"
        top_cands = []
    else:
        res = M.match_single_card_detailed(
            c32, qv, s_dark, s_gold, s_edge, s_rgb, s_alpha, s_gids,
            tables["all_rgb"], tables["all_alpha"], tables["family_map"],
            ids, icon_index, top_k=64, crop_img=card_img,
            enable_128=enable_128,
        )
        best_global = res["best_global"]
        best_score = res["best_score"]
        base_sc = res["base_score"]
        fam_sec = res["fam_second"]
        other_best = res["other_best"]
        used_128 = bool(res.get("used_128", False))
        top_cands = res.get("candidates", [])
        passed, reason = M.evaluate_match_gates(
            best_score=best_score,
            other_best=other_best,
            threshold=threshold,
            gap_hi=gap_hi,
            gap_min=gap_min,
        )
    dt_ms = (time.perf_counter() - t0) * 1000.0

    pred_iid = ids[best_global]
    pred_info = icon_index[pred_iid]
    pred_base = str(pred_info["base_id"])
    accept_variant = M._should_accept_variant(
        pred_iid, pred_base, best_score, base_sc, fam_sec, variant_threshold
    )
    chosen_iid = pred_iid if accept_variant else pred_base

    # Simulate orphan gate when enabled in upgraded mode (assuming base NOT already owned)
    orphan_blocked = False
    if mode != "current" and passed and chosen_iid != pred_base and best_score < orphan_thr:
        # In single-card isolation without paired base card:
        # Note: for true variant samples whose base isn't paired here, mark orphan separately too
        orphan_blocked = True

    exact_top1 = (chosen_iid == iid)
    raw_top1 = (pred_iid == iid)
    family_top1 = (pred_base == true_base)
    accepted = bool(passed)
    false_accept_any = accepted and (chosen_iid != iid)
    false_accept_family = accepted and (pred_base != true_base)
    false_accept_variant = accepted and (pred_base == true_base) and (chosen_iid != iid)

    return {
        "true_iid": iid,
        "true_base": true_base,
        "category": cname,
        "is_small_acc": cname in SMALL_ACCESSORY_CATS,
        "pred_iid": pred_iid,
        "chosen_iid": chosen_iid,
        "pred_base": pred_base,
        "best_score": float(best_score),
        "other_best": float(other_best),
        "gap": float(best_score - other_best),
        "in_top64": in_top64,
        "accepted": accepted,
        "reason": reason,
        "exact_top1": exact_top1,
        "raw_top1": raw_top1,
        "family_top1": family_top1,
        "false_accept_any": false_accept_any,
        "false_accept_family": false_accept_family,
        "false_accept_variant": false_accept_variant,
        "orphan_blocked": orphan_blocked,
        "used_128": used_128,
        "dt_ms": dt_ms,
        "candidates": top_cands[:5],
    }


def summarize_results(rows: list[dict[str, Any]], label: str) -> dict[str, Any]:
    n = len(rows)
    if n == 0:
        return {"label": label, "n": 0}
    fa_any = sum(1 for r in rows if r["false_accept_any"])
    fa_fam = sum(1 for r in rows if r["false_accept_family"])
    fa_var = sum(1 for r in rows if r["false_accept_variant"])
    unmatched = sum(1 for r in rows if not r["accepted"])
    exact_top1 = sum(1 for r in rows if r["exact_top1"])
    raw_top1 = sum(1 for r in rows if r["raw_top1"])
    fam_top1 = sum(1 for r in rows if r["family_top1"])
    in_t64 = sum(1 for r in rows if r["in_top64"])
    u128 = sum(1 for r in rows if r["used_128"])
    total_ms = sum(r["dt_ms"] for r in rows)

    low_all = [r["gap"] for r in rows if r["best_score"] < 0.85]
    low_ok = [r["gap"] for r in rows if r["best_score"] < 0.85 and r["family_top1"]]
    low_err = [r["gap"] for r in rows if r["best_score"] < 0.85 and not r["family_top1"]]

    def _pcts(arr: list[float]) -> dict[str, Any]:
        if not arr:
            return {"n": 0}
        a = np.asarray(arr, dtype=np.float32)
        return {
            "n": int(len(a)),
            "p10": round(float(np.percentile(a, 10)), 4),
            "p25": round(float(np.percentile(a, 25)), 4),
            "p50": round(float(np.percentile(a, 50)), 4),
            "p75": round(float(np.percentile(a, 75)), 4),
            "p90": round(float(np.percentile(a, 90)), 4),
            "mean": round(float(a.mean()), 4),
        }

    reasons: dict[str, int] = defaultdict(int)
    for r in rows:
        if not r["accepted"]:
            reasons[r["reason"] or "low_score"] += 1

    return {
        "label": label,
        "n": n,
        "false_accept_rate_total": round(fa_any / n * 100.0, 3),
        "false_accept_rate_family": round(fa_fam / n * 100.0, 3),
        "false_accept_rate_variant": round(fa_var / n * 100.0, 3),
        "false_accept_counts": {"total": fa_any, "family": fa_fam, "variant": fa_var},
        "unmatched_rate": round(unmatched / n * 100.0, 3),
        "unmatched_count": unmatched,
        "unmatched_reasons": dict(reasons),
        "top1_exact_rate": round(exact_top1 / n * 100.0, 3),
        "top1_raw_rate": round(raw_top1 / n * 100.0, 3),
        "top1_family_rate": round(fam_top1 / n * 100.0, 3),
        "in_top64_rate": round(in_t64 / n * 100.0, 3),
        "trigger_128_rate": round(u128 / n * 100.0, 3),
        "avg_ms_per_card": round(total_ms / n, 3),
        "total_sec": round(total_ms / 1000.0, 2),
        "low_score_gap_dist_lt_085": {
            "all": _pcts(low_all),
            "family_correct": _pcts(low_ok),
            "family_wrong": _pcts(low_err),
        },
    }


_WORKER_TABLES: dict[str, Any] | None = None


def _init_worker() -> None:
    global _WORKER_TABLES
    _WORKER_TABLES = load_matcher_tables()


def _eval_chunk_worker(args: tuple[Any, ...]) -> tuple[list[dict[str, Any]], int]:
    (
        chunk_ids, samples_per_form, mode, enable_128, gap_hi, gap_min, orphan_thr
    ) = args
    tables = _WORKER_TABLES
    assert tables is not None
    icon_index = tables["icon_index"]
    clothes_by_id = tables["clothes_by_id"]
    rows: list[dict[str, Any]] = []
    missing_imgs = 0
    for iid in chunk_ids:
        im = open_pil_image("clothes", f"{iid}.webp")
        if im is None:
            missing_imgs += 1
            continue
        rgba = im.convert("RGBA")
        im.close()
        info = icon_index[iid]
        base_c = clothes_by_id.get(str(info["base_id"]), {})
        rarity = int(base_c.get("version") or 4)
        form_seed = int.from_bytes(hashlib.md5(f"{SEED}:{iid}".encode()).digest()[:4], "little")
        rng = random.Random(form_seed)
        for s_idx in range(samples_per_form):
            card_img, _meta = synthesize_card(
                rgba, rng, size=160, rarity=rarity, force_hard=(s_idx == samples_per_form - 1)
            )
            r = evaluate_single_sample(
                tables, iid, card_img, mode=mode, enable_128=enable_128,
                gap_hi=gap_hi, gap_min=gap_min, orphan_thr=orphan_thr,
            )
            rows.append(r)
    return rows, missing_imgs


def run_synthetic_eval(
    tables: dict[str, Any],
    *,
    split: str = "val",
    samples_per_form: int = 4,
    max_forms: int = 0,
    only_small_acc: bool = False,
    only_confusable: bool = False,
    mode: str = "current",
    enable_128: bool = True,
    gap_hi: float = 0.80,
    gap_min: float = 0.03,
    orphan_thr: float = 0.85,
    workers: int = 0,
) -> dict[str, Any]:
    ids = tables["ids"]
    icon_index = tables["icon_index"]
    clothes_by_id = tables["clothes_by_id"]

    conf_ids: set[str] = set()
    if only_confusable and CONFUSABLE_JSON.is_file():
        cdata = json.loads(CONFUSABLE_JSON.read_text(encoding="utf-8"))
        for p in cdata.get("pairs", []):
            conf_ids.add(p["id_a"])
            conf_ids.add(p["id_b"])

    selected_ids: list[str] = []
    for iid in ids:
        info = icon_index[iid]
        bid = str(info["base_id"])
        if split != "all" and family_split(bid) != split:
            continue
        if only_small_acc and info["category_name"] not in SMALL_ACCESSORY_CATS:
            continue
        if only_confusable and iid not in conf_ids:
            continue
        selected_ids.append(iid)

    if max_forms > 0 and len(selected_ids) > max_forms:
        rng_sub = random.Random(SEED + 99)
        rng_sub.shuffle(selected_ids)
        selected_ids = sorted(selected_ids[:max_forms])

    tracemalloc.start()
    t_start = time.perf_counter()
    rows: list[dict[str, Any]] = []
    missing_imgs = 0

    eff_workers = workers if workers > 0 else min(8, max(1, (os.cpu_count() or 4)))
    if eff_workers > 1 and len(selected_ids) >= 64:
        chunk_sz = max(16, (len(selected_ids) + eff_workers * 4 - 1) // (eff_workers * 4))
        chunks = [selected_ids[i : i + chunk_sz] for i in range(0, len(selected_ids), chunk_sz)]
        tasks = [
            (ch, samples_per_form, mode, enable_128, gap_hi, gap_min, orphan_thr)
            for ch in chunks
        ]
        done_forms = 0
        with concurrent.futures.ProcessPoolExecutor(max_workers=eff_workers, initializer=_init_worker) as ex:
            for ch_rows, ch_miss in ex.map(_eval_chunk_worker, tasks):
                rows.extend(ch_rows)
                missing_imgs += ch_miss
                done_forms += len(ch_rows) // max(1, samples_per_form)
                print(f"[progress] {done_forms}/{len(selected_ids)} forms ({time.perf_counter()-t_start:.1f}s)", file=sys.stderr, flush=True)
    else:
        for iid in selected_ids:
            im = open_pil_image("clothes", f"{iid}.webp")
            if im is None:
                missing_imgs += 1
                continue
            rgba = im.convert("RGBA")
            im.close()
            info = icon_index[iid]
            base_c = clothes_by_id.get(str(info["base_id"]), {})
            rarity = int(base_c.get("version") or 4)
            form_seed = int.from_bytes(hashlib.md5(f"{SEED}:{iid}".encode()).digest()[:4], "little")
            rng = random.Random(form_seed)
            for s_idx in range(samples_per_form):
                card_img, _meta = synthesize_card(
                    rgba, rng, size=160, rarity=rarity, force_hard=(s_idx == samples_per_form - 1)
                )
                r = evaluate_single_sample(
                    tables, iid, card_img, mode=mode, enable_128=enable_128,
                    gap_hi=gap_hi, gap_min=gap_min, orphan_thr=orphan_thr,
                )
                rows.append(r)

    wall_sec = time.perf_counter() - t_start
    _, peak_bytes = tracemalloc.get_traced_memory()
    tracemalloc.stop()

    # Dedicated 蝶驻 (1022740093) stress test (20 degraded cards)
    diezhu_rows: list[dict[str, Any]] = []
    dz_im = open_pil_image("clothes", f"{DIEZHU_ID}.webp")
    if dz_im is not None:
        dz_rgba = dz_im.convert("RGBA")
        dz_im.close()
        rng_dz = random.Random(SEED + 1022740093)
        for s_idx in range(20):
            cimg, _ = synthesize_card(dz_rgba, rng_dz, size=160, rarity=4, force_hard=(s_idx >= 10))
            diezhu_rows.append(
                evaluate_single_sample(
                    tables, DIEZHU_ID, cimg, mode=mode, enable_128=enable_128,
                    gap_hi=gap_hi, gap_min=gap_min, orphan_thr=orphan_thr,
                )
            )

    small_rows = [r for r in rows if r["is_small_acc"]]
    return {
        "config": {
            "seed": SEED,
            "split": split,
            "forms": len(selected_ids),
            "samples_per_form": samples_per_form,
            "missing_imgs": missing_imgs,
            "mode": mode,
            "enable_128": enable_128,
            "gap_hi": gap_hi,
            "gap_min": gap_min,
            "orphan_thr": orphan_thr,
            "wall_sec": round(wall_sec, 2),
            "peak_mem_mb": round(peak_bytes / (1024 * 1024), 2),
        },
        "overall": summarize_results(rows, f"{split}_all"),
        "small_accessories": summarize_results(small_rows, f"{split}_small_acc"),
        "diezhu_20": {
            "summary": summarize_results(diezhu_rows, "diezhu_20"),
            "miwu_false_accepts": sum(
                1 for r in diezhu_rows if r["accepted"] and r["pred_base"] == "1020740377"
            ),
            "other_family_false_accepts": sum(
                1 for r in diezhu_rows if r["false_accept_family"]
            ),
            "accepted_correct_family": sum(
                1 for r in diezhu_rows if r["accepted"] and r["family_top1"]
            ),
            "sent_to_unmatched": sum(1 for r in diezhu_rows if not r["accepted"]),
        },
    }


def run_real_category_eval(
    tables: dict[str, Any],
    folder: Path,
    cat_name: str,
    *,
    mode: str = "current",
    enable_128: bool = True,
    gap_hi: float = 0.80,
    gap_min: float = 0.03,
) -> dict[str, Any]:
    """Run matcher on a real single-category capture directory."""
    imgs = sorted(list(folder.glob("*.png")) + list(folder.glob("*.webp")))
    if not imgs:
        return {"error": f"No images in {folder}"}
    ids = tables["ids"]
    icon_index = tables["icon_index"]
    s_dark, s_gold, s_edge, s_rgb, s_alpha, s_gids = tables["cat_slices"][cat_name]

    col_spans = M.detect_session_columns(folder)
    tracemalloc.start()
    t0 = time.perf_counter()

    prev_vecs: list[np.ndarray] = []
    scanned = 0
    dedup_skipped = 0
    matched = 0
    unmatched = 0
    used_128_cnt = 0
    reasons: dict[str, int] = defaultdict(int)
    matched_bases: set[str] = set()
    matched_iids: set[str] = set()
    miwu_hits: list[dict[str, Any]] = []
    diezhu_hits: list[dict[str, Any]] = []
    unmatched_details: list[dict[str, Any]] = []

    for p in imgs:
        with Image.open(p) as im:
            crops = M.slice_cards_from_page(im, col_spans=col_spans, is_only_page=(len(imgs) == 1))
        prev_mat = np.vstack(prev_vecs) if prev_vecs else None
        cur_vecs: list[np.ndarray] = []
        for crop in crops:
            scanned += 1
            c32 = M.card_to_32(crop)
            qv = c32[M._MASK_3]
            qv = qv - qv.mean()
            qvn = float(np.linalg.norm(qv))
            qv = (qv / qvn).astype(np.float32) if qvn > 1e-5 else np.zeros_like(qv, dtype=np.float32)
            cur_vecs.append(qv)
            if prev_mat is not None and float((prev_mat @ qv).max()) >= 0.985:
                dedup_skipped += 1
                continue

            if mode == "current" or not hasattr(M, "match_single_card_detailed"):
                bg, bs, bsc, fsec, ob = M.match_single_card_presliced(
                    c32, qv, s_dark, s_gold, s_edge, s_rgb, s_alpha, s_gids,
                    tables["all_rgb"], tables["all_alpha"], tables["family_map"],
                    ids, icon_index, top_k=64, crop_img=crop,
                )
                in_cat_rescue = (bs >= 0.56 and (bs - ob) >= 0.065)
                passed = (bs >= 0.62) or in_cat_rescue
                reason = "" if passed else "low_score"
            else:
                res = M.match_single_card_detailed(
                    c32, qv, s_dark, s_gold, s_edge, s_rgb, s_alpha, s_gids,
                    tables["all_rgb"], tables["all_alpha"], tables["family_map"],
                    ids, icon_index, top_k=64, crop_img=crop, enable_128=enable_128,
                )
                bg = res["best_global"]
                bs = res["best_score"]
                bsc = res["base_score"]
                fsec = res["fam_second"]
                ob = res["other_best"]
                if res.get("used_128"):
                    used_128_cnt += 1
                passed, reason = M.evaluate_match_gates(
                    best_score=bs, other_best=ob, threshold=0.62, gap_hi=gap_hi, gap_min=gap_min
                )

            pred_iid = ids[bg]
            pred_info = icon_index[pred_iid]
            pred_base = str(pred_info["base_id"])
            acc_v = M._should_accept_variant(pred_iid, pred_base, bs, bsc, fsec, 0.70)
            chosen_iid = pred_iid if acc_v else pred_base

            if passed:
                matched += 1
                matched_bases.add(pred_base)
                matched_iids.add(chosen_iid)
                if pred_base == "1020740377":
                    miwu_hits.append({"page": p.name, "iid": chosen_iid, "score": round(bs, 4), "other_best": round(ob, 4)})
                if pred_base == "1020740093":
                    diezhu_hits.append({"page": p.name, "iid": chosen_iid, "score": round(bs, 4), "other_best": round(ob, 4)})
            else:
                unmatched += 1
                reasons[reason or "low_score"] += 1
                unmatched_details.append({
                    "page": p.name, "best_iid": pred_iid, "best_name": pred_info["variant_name"],
                    "score": round(bs, 4), "other_best": round(ob, 4), "reason": reason,
                })
        prev_vecs = cur_vecs

    elapsed = time.perf_counter() - t0
    _, peak_bytes = tracemalloc.get_traced_memory()
    tracemalloc.stop()

    unique_eval = scanned - dedup_skipped
    return {
        "folder": str(folder),
        "category": cat_name,
        "pages": len(imgs),
        "scanned": scanned,
        "evaluated": unique_eval,
        "matched_crops": matched,
        "unique_bases": len(matched_bases),
        "unique_forms": len(matched_iids),
        "unmatched_crops": unmatched,
        "unmatched_reasons": dict(reasons),
        "used_128_count": used_128_cnt,
        "trigger_128_rate": round(used_128_cnt / max(1, unique_eval) * 100.0, 2),
        "elapsed_sec": round(elapsed, 2),
        "peak_mem_mb": round(peak_bytes / (1024 * 1024), 2),
        "miwu_hits": miwu_hits,
        "diezhu_hits": diezhu_hits,
        "unmatched_sample": unmatched_details[:15],
    }


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--mode", choices=["confusable", "current", "upgraded", "real"], default="current")
    ap.add_argument("--split", choices=["cal", "val", "all"], default="val")
    ap.add_argument("--samples-per-form", type=int, default=4)
    ap.add_argument("--max-forms", type=int, default=0)
    ap.add_argument("--only-small-acc", action="store_true")
    ap.add_argument("--only-confusable", action="store_true")
    ap.add_argument("--no-128", action="store_true")
    ap.add_argument("--gap-hi", type=float, default=0.80)
    ap.add_argument("--gap-min", type=float, default=0.03)
    ap.add_argument("--orphan-thr", type=float, default=0.85)
    ap.add_argument("--real-dir", type=str, default="")
    ap.add_argument("--real-cat", type=str, default="饰品/颈饰")
    ap.add_argument("--workers", type=int, default=0)
    ap.add_argument("--out", type=str, default="")
    args = ap.parse_args()

    tables = load_matcher_tables()
    if args.mode == "confusable":
        res = build_confusable_pairs(tables)
        print(json.dumps({k: v for k, v in res.items() if k != "pairs"}, ensure_ascii=False, indent=2))
        print("Top 15 confusable pairs:")
        for p in res["pairs"][:15]:
            print(f"  {p['rough_sim']:.4f} | {p['category']} | {p['id_a']} {p['name_a']} <-> {p['id_b']} {p['name_b']}")
        return 0

    if args.mode == "real":
        res = run_real_category_eval(
            tables, Path(args.real_dir), args.real_cat,
            mode="upgraded" if not args.no_128 and hasattr(M, "match_single_card_detailed") else "current",
            enable_128=not args.no_128, gap_hi=args.gap_hi, gap_min=args.gap_min,
        )
    else:
        res = run_synthetic_eval(
            tables,
            split=args.split,
            samples_per_form=args.samples_per_form,
            max_forms=args.max_forms,
            only_small_acc=args.only_small_acc,
            only_confusable=args.only_confusable,
            mode=args.mode,
            enable_128=not args.no_128,
            gap_hi=args.gap_hi,
            gap_min=args.gap_min,
            orphan_thr=args.orphan_thr,
            workers=args.workers,
        )

    txt = json.dumps(res, ensure_ascii=False, indent=2)
    if args.out:
        Path(args.out).write_text(txt, encoding="utf-8")
    print(txt)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
