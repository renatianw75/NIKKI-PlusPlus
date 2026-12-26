#!/usr/bin/env python3
"""
NIKKI++ v1.3.1 综合验收与本地 captures 回放脚本 (tools/verify_v131.py)

用法：
  1. 标准回归与 VAL 集对照验证（无需私有 captures，使用总库真实 9691 服装 + 592 妆容图标）：
     python3 tools/verify_v131.py
  2. 在本机有 691 页真实 captures 目录时追加实盘回放：
     python3 tools/verify_v131.py --captures-dir "path/to/captures/session" --sort-mode quality
"""
from __future__ import annotations

import argparse
import hashlib
import json
import random
import shutil
import sys
import tempfile
import time
import types
import zipfile
from pathlib import Path
from typing import Any

import numpy as np
from PIL import Image, ImageDraw

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "src"))
sys.path.insert(0, str(ROOT / "tools"))

# Linux 无头环境下仅在缺少 windll 时桩化 win_style
if not hasattr(__import__("ctypes"), "windll"):
    _ws = types.ModuleType("core.win_style")
    _ws.apply_dark_titlebar = lambda *a, **k: None
    _ws.apply_integrated_titlebar = lambda *a, **k: None
    sys.modules["core.win_style"] = _ws

import eval_matcher as EM
from core import fingerprints as FP
from core import makeup_matcher as MM
from core import matcher as M
from core import outfit_code as OC
from core import overrides as OV
from core import sequence_align as SA
from core import updater as UP
from core.image_pack import open_pil_image


def _make_card_from_icon(pack: str, iid: str, seed: int, size: int = 188, rarity: int = 4, hard: bool = False) -> Image.Image:
    im = open_pil_image(pack, f"{iid}.webp")
    assert im is not None, f"missing icon {pack}/{iid}"
    with im:
        rgba = im.convert("RGBA")
    rng = random.Random(seed)
    card, _ = EM.synthesize_card(rgba, rng, size=size, rarity=rarity, force_hard=hard)
    return card


def test_task1_fingerprints_and_unmatched(tables: dict[str, Any]) -> dict[str, Any]:
    icon_index = tables["icon_index"]
    clothes_by_id = tables["clothes_by_id"]
    # 1. Corrupt / missing card_fingerprints.json -> empty, no crash
    with tempfile.TemporaryDirectory() as td:
        tp = Path(td)
        fp_path = tp / "card_fingerprints.json"
        assert FP.load_fingerprints(fp_path) == {"version": 1, "cloth": [], "makeup": []}
        fp_path.write_text("{corrupt json!!!", encoding="utf-8")
        assert FP.load_fingerprints(fp_path) == {"version": 1, "cloth": [], "makeup": []}

        # Pick 2 distinct items and 1 item with glow_up
        bid_a = "1020000010"  # find a valid item with glow_up
        glow_a = ""
        for bid, c in clothes_by_id.items():
            gu = c.get("glow_up")
            if isinstance(gu, dict) and gu.get("id") and bid in icon_index and str(gu["id"]) in icon_index:
                bid_a = bid
                glow_a = str(gu["id"])
                break
        bid_b = next(b for b in clothes_by_id if b != bid_a and b in icon_index and clothes_by_id[b]["category_name"] == clothes_by_id[bid_a]["category_name"])

        def _jitter_same_card(src_im: Image.Image, dx: int = 2, dy: int = -1, delta: float = 3.0) -> Image.Image:
            arr = np.asarray(src_im.convert("RGB"), dtype=np.float32)
            arr = np.roll(arr, shift=(dy, dx), axis=(0, 1))
            arr = np.clip(arr + delta, 0, 255).astype(np.uint8)
            return Image.fromarray(arr)

        crop_a1 = _make_card_from_icon("clothes", bid_a, 101)
        crop_a2 = _jitter_same_card(crop_a1, dx=2, dy=-1, delta=3.0)
        crop_b1 = _make_card_from_icon("clothes", bid_b, 201)

        # Same-card match vs distinct-card reject
        dec_a1 = FP.decode_crop_image(crop_a1)
        dec_a2 = FP.decode_crop_image(crop_a2)
        dec_b1 = FP.decode_crop_image(crop_b1)
        assert FP.is_same_card_fingerprint(dec_a1, dec_a2), "Same card slight jitter must match"
        assert not FP.is_same_card_fingerprint(dec_a1, dec_b1), "Distinct cards must NOT match"

        # Upsert assign fingerprint
        fp_path.unlink(missing_ok=True)
        FP.upsert_fingerprints(
            fp_path,
            "cloth",
            [{"base_id": bid_a, "matched_form_id": bid_a, "form_ids": [bid_a], "crop": crop_a1, "source": "assign"}],
            form_ids_by_base={bid_a: [bid_a]},
        )
        assert bid_a in FP.get_assigned_base_ids(fp_path, "cloth")

        # OwnedFingerprintIndex suppresses crop_a2, NOT crop_b1
        fp_data = FP.load_fingerprints(fp_path)
        idx = FP.OwnedFingerprintIndex(fp_data["cloth"], owned_form_ids={bid_a}, owned_base_ids={bid_a})
        assert idx.find_matching_owned(crop_a2) is not None, "Owned fingerprint must suppress same-card duplicate"
        assert idx.find_matching_owned(crop_b1) is None, "Must NOT suppress unrelated card"

        # Prune on delete -> must NOT suppress or resurrect!
        FP.prune_fingerprints_for_item(fp_path, "cloth", bid_a, set())
        fp_after_del = FP.load_fingerprints(fp_path)
        idx_del = FP.OwnedFingerprintIndex(fp_after_del["cloth"], owned_form_ids=set(), owned_base_ids=set())
        assert idx_del.find_matching_owned(crop_a2) is None, "Deleted item must NOT be suppressed"

        # 2. Vector/record strict length alignment with missing crop file in middle!
        um_dir = tp / "unmatched"
        um_dir.mkdir()
        crop_a1.save(um_dir / "unmatched_0001.png")
        # unmatched_0002.png intentionally MISSING!
        crop_b1.save(um_dir / "unmatched_0003.png")
        um_json = tp / "unmatched.json"
        um_json.write_text(
            json.dumps(
                {
                    "capture_session": "test",
                    "count": 3,
                    "items": [
                        {"id": "UNMATCHED_0001", "file": "unmatched_0001.png", "best_guess_id": bid_a},
                        {"id": "UNMATCHED_0002", "file": "unmatched_0002.png", "best_guess_id": "9999999999"},
                        {"id": "UNMATCHED_0003", "file": "unmatched_0003.png", "best_guess_id": bid_b},
                    ],
                }
            ),
            encoding="utf-8",
        )
        recs, vecs = M._load_existing_unmatched_with_vecs(um_json, um_dir)
        assert len(recs) == 3 and len(vecs) == 3, "Records and vecs must have strictly equal length"
        assert vecs[0] is not None and vecs[1] is None and vecs[2] is not None
        # Check duplicate detection aligns to index 2 (bid_b), not index 1!
        assert M._is_duplicate_unmatched({"crop": crop_b1, "best_guess_id": bid_b}, recs, vecs)

        # 3. Task 1 item 4: ambiguous all-owned -> drop; ambiguous with unowned glow_up -> MUST keep!
        ap_mock = types.SimpleNamespace(
            unmatched_dir=tp / "um_gate",
            unmatched_json=tp / "um_gate.json",
            card_fingerprints_json=fp_path,
            manual_overrides_json=tp / "manual_overrides.json",
        )
        raw_um = [
            {
                "crop": crop_a1,
                "reason": "ambiguous",
                "best_guess_id": bid_a,
                "best_score": 0.75,
                "gap_candidate_ids": [bid_a, bid_b],  # both owned -> DROP
                "candidates": [{"id": bid_a, "score": 0.75}, {"id": bid_b, "score": 0.73}],
            },
            {
                "crop": crop_b1,
                "reason": "ambiguous",
                "best_guess_id": bid_a,
                "best_score": 0.75,
                "gap_candidate_ids": [bid_a, glow_a],  # glow_a NOT owned -> MUST KEEP!
                "candidates": [{"id": bid_a, "score": 0.75}, {"id": glow_a, "score": 0.74}],
            },
        ]
        written = M._write_unmatched_records(
            ap_mock, "s1", raw_um, matched_icon_ids={bid_a, bid_b}, icon_index=icon_index, preserve_existing=False
        )
        assert len(written) == 1, f"Expected 1 kept (unowned glow_up), got {len(written)}"

        # 4. Manually removed item must NOT be suppressed by fingerprint index!
        FP.upsert_fingerprints(
            fp_path,
            "cloth",
            [{"base_id": bid_a, "matched_form_id": bid_a, "form_ids": [bid_a], "crop": crop_a1, "source": "assign"}],
        )
        OV.save_manual_overrides(
            ap_mock.manual_overrides_json,
            {"version": 1, "entries": [{"base_id": bid_a, "scope": "item"}]},
        )
        fp_idx_blocked = M._build_cloth_owned_fp_index(
            ap_mock, {bid_a: {"id": bid_a}}, {bid_a}, clothes_by_id
        )
        assert fp_idx_blocked.find_matching_owned(crop_a1) is None, "Blocked override must be excluded from fp suppression"
        written_mr = M._write_unmatched_records(
            ap_mock,
            "s2",
            [{"crop": crop_a1, "reason": "manually_removed", "best_guess_id": bid_a, "best_score": 0.80, "candidates": []}],
            matched_icon_ids={bid_a},
            icon_index=icon_index,
            preserve_existing=False,
            owned_fp_index=idx,
        )
        assert len(written_mr) == 1 and written_mr[0]["reason"] == "manually_removed"

        # 5. Export/import whitelist includes card_fingerprints.json
        assert "data/card_fingerprints.json" in UP.PERSONAL_RELATIVE_FILES
        assert "card_fingerprints.json" in UP.ACCOUNT_PERSONAL_FILES
        assert UP._is_allowed_personal_member("data/accounts/acc1/card_fingerprints.json")

        # 6. Makeup fingerprint path
        mk_cat = json.loads(MM.MAKEUP_CATALOG_JSON.read_text(encoding="utf-8"))
        mid_a = str(mk_cat[0]["id"])
        mid_b = str(mk_cat[1]["id"])
        mk_c1 = _make_card_from_icon("makeups", mid_a, 301)
        mk_c2 = _jitter_same_card(mk_c1, dx=-2, dy=1, delta=-2.0)
        mk_cb = _make_card_from_icon("makeups", mid_b, 401)
        FP.upsert_fingerprints(
            fp_path, "makeup", [{"base_id": mid_a, "matched_form_id": mid_a, "form_ids": [mid_a], "crop": mk_c1, "source": "assign"}]
        )
        mk_idx = FP.OwnedFingerprintIndex(FP.load_fingerprints(fp_path)["makeup"], owned_form_ids={mid_a}, owned_base_ids={mid_a})
        assert mk_idx.find_matching_owned(mk_c2) is not None
        assert mk_idx.find_matching_owned(mk_cb) is None

    # 7. 蝶驻 (1022740093) regression: must NEVER auto-accept as 迷雾 (1020740093)
    diezhu_id = "1022740093"
    if diezhu_id in icon_index:
        cname = icon_index[diezhu_id]["category_name"]
        s_dark, s_gold, s_edge, s_rgb, s_alpha, s_gids = tables["cat_slices"][cname]
        fp_diezhu = 0
        for s_i in range(20):
            card = _make_card_from_icon("clothes", diezhu_id, 9000 + s_i, size=188, rarity=5, hard=(s_i % 2 == 1))
            c32 = M.card_to_32(card)
            qv = c32[M._MASK_3]; qv = qv - qv.mean(); qv = (qv / max(float(np.linalg.norm(qv)), 1e-5)).astype(np.float32)
            rd = M.match_single_card_detailed(
                c32, qv, s_dark, s_gold, s_edge, s_rgb, s_alpha, s_gids,
                tables["all_rgb"], tables["all_alpha"], tables["family_map"], tables["ids"], icon_index,
                crop_img=card, category=cname,
            )
            miid = tables["ids"][rd["best_global"]]
            ok, _ = M.evaluate_match_gates(rd["best_score"], rd["other_best"], category=cname)
            if ok and str(icon_index[miid]["base_id"]) != str(icon_index[diezhu_id]["base_id"]):
                fp_diezhu += 1
        assert fp_diezhu == 0, f"Diezhu regression FP={fp_diezhu}"

    return {"ok": True, "diezhu_20card_fp": 0}


def test_task2_sequence_alignment_and_3fps(tables: dict[str, Any]) -> dict[str, Any]:
    icon_index = tables["icon_index"]
    clothes_by_id = tables["clothes_by_id"]
    ids = tables["ids"]

    # 1. Verify row-major slicing on synthetic 3x2 grid page
    page_w, page_h = 660, 720
    page = Image.new("RGB", (page_w, page_h), (48, 50, 72))
    draw = ImageDraw.Draw(page)
    # Header bright line at y=40
    draw.rectangle((10, 38, page_w - 10, 41), fill=(215, 215, 225))
    col_x = [(100, 270), (285, 455), (470, 640)]
    row_y = [60, 280]
    # Paint distinct RGB colors in row-major order (r0c0, r0c1, r0c2, r1c0, r1c1, r1c2)
    colors = [(220, 40, 40), (40, 220, 40), (40, 40, 220), (220, 220, 40), (220, 40, 220), (40, 220, 220)]
    k_c = 0
    for ry in row_y:
        for cx0, cx1 in col_x:
            cw = cx1 - cx0
            draw.rectangle((cx0, ry, cx1, ry + cw), fill=colors[k_c])
            # Bright bottom anchor strip
            draw.rectangle((cx0 + 2, ry + cw + 4, cx1 - 2, ry + cw + 11), fill=(235, 235, 240))
            k_c += 1
    sliced = M.slice_cards_from_page(page, col_spans=col_x, is_only_page=True)
    assert len(sliced) == 6, f"Expected 6 sliced cards, got {len(sliced)}"
    means = [np.asarray(im).mean(axis=(0, 1)) for im in sliced]
    # Verify exact row-major color order (R, G, B, Y, M, C)
    for idx_m, exp_rgb in enumerate(colors):
        dist = float(np.linalg.norm(means[idx_m] - np.array(exp_rgb)))
        assert dist < 25.0, f"Row-major order broken at index {idx_m}: got {means[idx_m]}, expected {exp_rgb}"

    # 2. Verify 3 known FPs are NOT auto-accepted!
    # 2a. 发光发亮 (1021720039 vs 1021720040): pixel-identical pair -> near-tie gate blocks BOTH!
    for fgl_id in ("1021720039", "1021720040"):
        cname = icon_index[fgl_id]["category_name"]
        s_dark, s_gold, s_edge, s_rgb, s_alpha, s_gids = tables["cat_slices"][cname]
        card = _make_card_from_icon("clothes", fgl_id, 777, size=188, rarity=4)
        c32 = M.card_to_32(card)
        qv = c32[M._MASK_3]; qv = qv - qv.mean(); qv = (qv / max(float(np.linalg.norm(qv)), 1e-5)).astype(np.float32)
        rd = M.match_single_card_detailed(
            c32, qv, s_dark, s_gold, s_edge, s_rgb, s_alpha, s_gids,
            tables["all_rgb"], tables["all_alpha"], tables["family_map"], ids, icon_index,
            crop_img=card, category=cname,
        )
        ok, rsn = M.evaluate_match_gates(rd["best_score"], rd["other_best"], category=cname)
        assert (not ok) and rsn == "ambiguous", f"发光发亮 ({fgl_id}) should be blocked by near-tie gate, got ok={ok} rsn={rsn} gap={rd['best_score']-rd['other_best']:.4f}"

    # 2b. 无定之舞·诗意 (2027200111, 5-star coat) appearing after 4-star coat anchor -> order_conflict rejects!
    # 2c. 雾中风景 (1020500175, 4-star sock) appearing after 3-star sock anchor -> order_conflict rejects!
    def _build_quality_sorted_bases(cat_name: str, limit: int = 45) -> list[str]:
        bases = [
            b for b, c in clothes_by_id.items()
            if c.get("category_name") == cat_name and b in icon_index and str(b).isdigit()
        ]
        bases.sort(key=lambda b: (-int(clothes_by_id[b].get("version") or 0), int(b)))
        return bases[:limit]

    # Test pinned 5 new items at top + quality stream + injected FP conflict
    coat_bases = _build_quality_sorted_bases("外套", 50)
    assert len(coat_bases) >= 30
    pinned_new = coat_bases[-5:]  # 5 lower-rarity/higher-ID items pinned at top!
    main_stream = coat_bases[:30]
    align_coat = SA.QualitySequenceAligner(
        section="外套",
        enabled=True,
        sort_key_fn=lambda i: SA.make_cloth_sort_key(i, icon_index, clothes_by_id),
        assigned_base_ids={main_stream[10]},
    )
    pinned_rejected = 0
    for idx_c, bid in enumerate(pinned_new + main_stream):
        res = align_coat.evaluate_match(bid, 0.88, 0.72, [{"id": bid, "score": 0.88}], page=f"p{idx_c}")
        if idx_c < 5 and res["reject"]:
            pinned_rejected += 1
        align_coat.observe_accepted(bid, 0.88, 0.72, advance_allowed=res["advance_allowed"])
    assert pinned_rejected == 0, "Pinned 5 new items at start must NOT cause cascading rejections"
    assert align_coat.active, "Aligner must activate after 16 consecutive compliant cards"

    # Now anchor is in 4-star/lower coats; simulate low-gap false positive predicting 5-star 无定之舞·诗意 (2027200111)
    # First advance anchor into 4-star coats
    coat_4star = [b for b in coat_bases if int(clothes_by_id[b].get("version") or 0) <= 4]
    if coat_4star:
        align_coat.observe_accepted(coat_4star[0], 0.90, 0.75)
    fp_wd_res = align_coat.evaluate_match(
        "2027200111", 0.76, 0.71,
        [{"id": "2027200111", "score": 0.76}, {"id": coat_4star[1] if len(coat_4star) > 1 else coat_bases[-1], "score": 0.71}],
        page="p_fp_wd",
    )
    assert fp_wd_res["conflict"] and fp_wd_res["reject"] and fp_wd_res["decision"] == "to_unmatched"
    assert fp_wd_res["log_entry"] and all(
        k in fp_wd_res["log_entry"] for k in ("section", "anchor_id", "candidate_id", "visual_score", "gap", "penalty", "decision")
    )
    # Reranked top should move the non-conflicting 4-star coat ahead of the penalized 5-star FP!
    assert fp_wd_res["candidates"][0]["id"] != "2027200111"

    # Same check for 雾中风景 (1020500175, 4-star sock) after 3-star sock anchor
    sock_bases = _build_quality_sorted_bases("袜子", 300)
    sock_3star = [b for b in sock_bases if int(clothes_by_id[b].get("version") or 0) == 3]
    align_sock = SA.QualitySequenceAligner(
        section="袜子", enabled=True, sort_key_fn=lambda i: SA.make_cloth_sort_key(i, icon_index, clothes_by_id)
    )
    for b in sock_bases[:16] + sock_3star[:3]:
        align_sock.observe_accepted(b, 0.88, 0.74)
    fp_wz_res = align_sock.evaluate_match(
        "1020500175", 0.75, 0.70,
        [{"id": "1020500175", "score": 0.75}, {"id": sock_3star[4], "score": 0.70}],
        page="p_fp_wz",
    )
    assert fp_wz_res["conflict"] and fp_wz_res["reject"] and fp_wz_res["candidates"][0]["id"] == sock_3star[4]

    # Obtained-time sort (shuffled order) -> enabled=False MUST disable; even if enabled=True on shuffled stream, never activates!
    align_time_off = SA.QualitySequenceAligner(
        section="连衣裙", enabled=False, sort_key_fn=lambda i: SA.make_cloth_sort_key(i, icon_index, clothes_by_id)
    )
    dress_bases = _build_quality_sorted_bases("连衣裙", 40)
    rng_sh = random.Random(42)
    shuffled = list(dress_bases); rng_sh.shuffle(shuffled)
    for b in shuffled:
        r = align_time_off.evaluate_match(b, 0.72, 0.68, [{"id": b, "score": 0.72}])
        assert not r["reject"]
        align_time_off.observe_accepted(b, 0.72, 0.68)
    assert not align_time_off.active

    # Safety net: even if accidentally enabled on time-sorted (shuffled) stream, 16-card consecutive warmup prevents activation
    align_time_guard = SA.QualitySequenceAligner(
        section="连衣裙", enabled=True, sort_key_fn=lambda i: SA.make_cloth_sort_key(i, icon_index, clothes_by_id)
    )
    for b in shuffled:
        align_time_guard.observe_accepted(b, 0.85, 0.70)
    assert not align_time_guard.active, "Random/time-sorted stream should not reach 16-card consecutive streak"

    return {
        "ok": True,
        "row_major_slicing": "PASS",
        "faguang_faliang_blocked": True,
        "wuding_zhiwu_shiyi_blocked": True,
        "wuzhong_fengjing_blocked": True,
        "pinned_5_new_items_rejected": pinned_rejected,
        "time_sort_disabled_safe": True,
        "conflict_log_sample": fp_wd_res["log_entry"],
    }


def benchmark_task3_val_and_speed(tables: dict[str, Any]) -> dict[str, Any]:
    """VAL-split before (Stage 1 only) vs after (v1.3.1 Dynamic Native-Res Lab) accuracy, low-gap rate & speed cost."""
    ids = tables["ids"]
    icon_index = tables["icon_index"]
    clothes_by_id = tables["clothes_by_id"]

    val_ids = [iid for iid in ids if EM.family_split(str(icon_index[iid]["base_id"])) == "val"]
    rng = random.Random(2026131)
    slices = {
        "袜子": [i for i in val_ids if icon_index[i]["category_name"] == "袜子"],
        "发型": [i for i in val_ids if icon_index[i]["category_name"] == "发型"],
        "连衣裙": [i for i in val_ids if icon_index[i]["category_name"] == "连衣裙"],
        "饰品": [i for i in val_ids if icon_index[i]["category_name"].startswith("饰品/")],
    }
    report: dict[str, Any] = {}
    for sname, pool in slices.items():
        rng.shuffle(pool)
        sample = pool[:45]  # 45 forms x 2 (std+hard) = 90 188px cards per slice
        s1_ok = s1_fp = s1_lowgap = 0
        s2_ok = s2_fp = s2_lowgap = s2_trig = 0
        t_s1 = 0.0
        t_s2 = 0.0
        n_cards = 0
        for iid in sample:
            info = icon_index[iid]; cname = info["category_name"]; tbid = str(info["base_id"])
            rarity = int(clothes_by_id.get(tbid, {}).get("version") or 4)
            s_dark, s_gold, s_edge, s_rgb, s_alpha, s_gids = tables["cat_slices"][cname]
            for hard in (False, True):
                seed = int.from_bytes(hashlib.md5(f"val131:{iid}:{hard}".encode()).digest()[:4], "little")
                card = _make_card_from_icon("clothes", iid, seed, size=188, rarity=rarity, hard=hard)
                c32 = M.card_to_32(card)
                qv = c32[M._MASK_3]; qv = qv - qv.mean()
                qv = (qv / max(float(np.linalg.norm(qv)), 1e-5)).astype(np.float32)

                # Baseline (Stage 1 only, no native-res)
                t0 = time.perf_counter()
                r1 = M.match_single_card_detailed(
                    c32, qv, s_dark, s_gold, s_edge, s_rgb, s_alpha, s_gids,
                    tables["all_rgb"], tables["all_alpha"], tables["family_map"], ids, icon_index,
                    crop_img=card, category=cname, enable_128=False,
                )
                t_s1 += time.perf_counter() - t0
                b1 = str(icon_index[ids[r1["best_global"]]]["base_id"])
                g1 = r1["best_score"] - r1["other_best"]
                ok1, _ = M.evaluate_match_gates(r1["best_score"], r1["other_best"], category=cname)
                if b1 == tbid: s1_ok += 1
                if ok1 and b1 != tbid: s1_fp += 1
                if g1 < 0.05: s1_lowgap += 1

                # v1.3.1 (Dynamic Native-Res Lab + Top-5 families + tiered trigger)
                t0 = time.perf_counter()
                r2 = M.match_single_card_detailed(
                    c32, qv, s_dark, s_gold, s_edge, s_rgb, s_alpha, s_gids,
                    tables["all_rgb"], tables["all_alpha"], tables["family_map"], ids, icon_index,
                    crop_img=card, category=cname, enable_128=True,
                )
                t_s2 += time.perf_counter() - t0
                b2 = str(icon_index[ids[r2["best_global"]]]["base_id"])
                g2 = r2["best_score"] - r2["other_best"]
                ok2, _ = M.evaluate_match_gates(r2["best_score"], r2["other_best"], category=cname)
                if b2 == tbid: s2_ok += 1
                if ok2 and b2 != tbid: s2_fp += 1
                if g2 < 0.05: s2_lowgap += 1
                if r2.get("used_native"): s2_trig += 1
                n_cards += 1

        report[sname] = {
            "cards": n_cards,
            "s1_top1_pct": round(s1_ok / max(n_cards, 1) * 100, 2),
            "v131_top1_pct": round(s2_ok / max(n_cards, 1) * 100, 2),
            "s1_fp": s1_fp,
            "v131_fp": s2_fp,
            "s1_lowgap_pct": round(s1_lowgap / max(n_cards, 1) * 100, 2),
            "v131_lowgap_pct": round(s2_lowgap / max(n_cards, 1) * 100, 2),
            "native_trigger_pct": round(s2_trig / max(n_cards, 1) * 100, 1),
            "s1_ms_per_card": round(t_s1 / max(n_cards, 1) * 1000, 2),
            "v131_ms_per_card": round(t_s2 / max(n_cards, 1) * 1000, 2),
        }

    # Makeup VAL slice
    mk_cat = json.loads(MM.MAKEUP_CATALOG_JSON.read_text(encoding="utf-8"))
    mk_by_id = {str(x["id"]): x for x in mk_cat}
    mk_ids, mk_fd, mk_fg, mk_fe, mk_rgba = MM.build_or_load_makeup_cache(mk_cat, rebuild=False)
    mk_rgb = np.ascontiguousarray(mk_rgba[:, :, :, :3], dtype=np.float32)
    mk_alp = np.ascontiguousarray(mk_rgba[:, :, :, 3:4].astype(np.float32) / 255.0)
    mk_cat_idx: dict[str, list[int]] = {}
    for i, mid in enumerate(mk_ids):
        mk_cat_idx.setdefault(mk_by_id[mid]["category_name"], []).append(i)
    mk_cat_np = {k: np.array(v, dtype=np.int64) for k, v in mk_cat_idx.items()}
    mk_val = [m for m in mk_ids if EM.family_split(str(mk_by_id[m].get("root_id") or m)) == "val"]
    rng.shuffle(mk_val)
    mk_sample = mk_val[:50]
    m1_ok = m1_fp = m2_ok = m2_fp = m_cards = 0
    tm1 = tm2 = 0.0
    for mid in mk_sample:
        inf = mk_by_id[mid]; sub = mk_cat_np[inf["category_name"]]
        for hard in (False, True):
            seed = int.from_bytes(hashlib.md5(f"mkval:{mid}:{hard}".encode()).digest()[:4], "little")
            card = _make_card_from_icon("makeups", mid, seed, size=188, rarity=int(inf.get("rarity") or 4), hard=hard)
            c48 = MM._card_to_48(card)
            qv = c48[MM._MM_3]; qv = qv - qv.mean()
            qv = (qv / max(float(np.linalg.norm(qv)), 1e-5)).astype(np.float32)
            t0 = time.perf_counter()
            g1, s1, sec1, _ = MM._match_one_makeup_card_detailed(
                c48, qv, mk_fd[sub], mk_fg[sub], mk_fe[sub], mk_rgb[sub], mk_alp[sub], sub, mk_ids, mk_by_id,
                crop_img=card, enable_native=False,
            )
            tm1 += time.perf_counter() - t0
            ok1, _ = MM.evaluate_makeup_gates(s1, sec1)
            if mk_ids[g1] == mid: m1_ok += 1
            if ok1 and mk_ids[g1] != mid: m1_fp += 1

            t0 = time.perf_counter()
            g2, s2, sec2, _ = MM._match_one_makeup_card_detailed(
                c48, qv, mk_fd[sub], mk_fg[sub], mk_fe[sub], mk_rgb[sub], mk_alp[sub], sub, mk_ids, mk_by_id,
                crop_img=card, enable_native=True,
            )
            tm2 += time.perf_counter() - t0
            ok2, _ = MM.evaluate_makeup_gates(s2, sec2)
            if mk_ids[g2] == mid: m2_ok += 1
            if ok2 and mk_ids[g2] != mid: m2_fp += 1
            m_cards += 1
    report["妆容"] = {
        "cards": m_cards,
        "s1_top1_pct": round(m1_ok / max(m_cards, 1) * 100, 2),
        "v131_top1_pct": round(m2_ok / max(m_cards, 1) * 100, 2),
        "s1_fp": m1_fp,
        "v131_fp": m2_fp,
        "s1_ms_per_card": round(tm1 / max(m_cards, 1) * 1000, 2),
        "v131_ms_per_card": round(tm2 / max(m_cards, 1) * 1000, 2),
    }
    return report


def test_task4_dye_display() -> dict[str, Any]:
    from core.i18n import set_active_ui_lang

    raw_issue2 = {
        "wearingDIYInfos": [
            {"TargetClothID": 2020900367, "FeatureTag": 1, "TargetGroupID": 3, "CoreData": {"ColorGridID": 8}},
            {"TargetClothID": 2020900367, "FeatureTag": 3, "TargetGroupID": 3, "CoreData": {"ColorGridID": 8}},
            {"TargetClothID": 2020900367, "FeatureTag": 1, "TargetGroupID": 5, "CoreData": {"ColorGridID": 8}},
            {"TargetClothID": 2020900367, "FeatureTag": 3, "TargetGroupID": 2, "CoreData": {"ColorGridID": 1}},
        ]
    }
    raw_dyes_map, _, _ = OC._extract_raw_dyes(raw_issue2, raw_issue2)
    dyes = raw_dyes_map[2020900367]
    assert sorted(d["area_num"] for d in dyes) == [2, 3, 3, 5]
    assert len({d["area_num"] for d in dyes}) == 3

    # 兼容历史 clothes[].diy 格式：FeatureTag==3 同样不加偏移
    legacy_raw = {
        "clothes": [
            {
                "id": 2020900367,
                "diy": {
                    "outfit_dye": [
                        {"target_group_id": 2, "feature_tag": 3, "color": {"color_grid": 1}},
                        {"target_group_id": 3, "feature_tag": 1, "color": {"color_grid": 8}},
                    ]
                },
            }
        ]
    }
    legacy_map, _, _ = OC._extract_raw_dyes(legacy_raw, legacy_raw)
    assert sorted(d["area_num"] for d in legacy_map[2020900367]) == [2, 3]

    analyzer = OC.OutfitCodeAnalyzer(None, None)
    set_active_ui_lang("zh")
    groups, _, _ = analyzer._aggregate_dyes(dyes, {}, True, False, False, 0, 0)
    by_slot = {sw["slot"]: sw for g in groups for sw in g["swatches"]}
    assert by_slot[8]["areas"] == [3, 5] and by_slot[8]["area_text"] == "区域 3/5", by_slot[8]
    assert by_slot[1]["areas"] == [2] and by_slot[1]["area_text"] == "区域 2", by_slot[1]

    # 16 区不截断 + 同一区域双层不同色各自保留 + 英文无中文残留
    dyes_16 = [{"area_num": i, "palette_id": 1, "slot": 8, "hex": "#112233", "role": ""} for i in range(1, 17)]
    dyes_16.append({"area_num": 3, "palette_id": 1, "slot": 2, "hex": "#aabbcc", "role": ""})
    groups_16_zh, _, _ = analyzer._aggregate_dyes(dyes_16, {}, True, False, False, 0, 0)
    sw_zh = {sw["slot"]: sw for g in groups_16_zh for sw in g["swatches"]}
    assert sw_zh[8]["area_text"] == "区域 " + "/".join(str(i) for i in range(1, 17))
    assert sw_zh[2]["areas"] == [3]

    set_active_ui_lang("en")
    groups_16_en, _, _ = analyzer._aggregate_dyes(dyes_16, {}, True, False, False, 0, 0)
    sw_en = {sw["slot"]: sw for g in groups_16_en for sw in g["swatches"]}
    assert sw_en[8]["area_text"] == "Area " + "/".join(str(i) for i in range(1, 17))
    assert all(ord(ch) < 128 for ch in sw_en[8]["area_text"])
    set_active_ui_lang("zh")
    return {
        "ok": True,
        "issue2_slot8": by_slot[8]["area_text"],
        "issue2_slot1": by_slot[1]["area_text"],
        "areas16_en": sw_en[8]["area_text"],
    }


def replay_local_captures(captures_dir: Path, sort_mode: str) -> dict[str, Any]:
    """在本地 Windows 有真实 captures 目录时执行端到端回放，统计耗时、命中与顺序冲突。"""
    t0 = time.perf_counter()
    res = M.run_match(capture_dir=captures_dir, sort_mode=sort_mode, log_cb=lambda s: print("[replay]", s))
    dt = round(time.perf_counter() - t0, 2)
    seq_log_p = captures_dir / "seq_align_log.json"
    seq_info = json.loads(seq_log_p.read_text(encoding="utf-8")) if seq_log_p.is_file() else None
    return {
        "captures_dir": str(captures_dir),
        "sort_mode": sort_mode,
        "elapsed_sec": dt,
        "matched_clothes_count": res.get("matched_clothes_count"),
        "unmatched_count": res.get("unmatched_count"),
        "total_cards_scanned": res.get("total_cards_scanned"),
        "seq_align_sections": len((seq_info or {}).get("sections", [])),
    }


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--captures-dir", type=str, default="", help="Optional local captures session dir for real replay")
    ap.add_argument("--sort-mode", type=str, default="quality", choices=("quality", "time", "other"))
    args = ap.parse_args()

    if args.captures_dir:
        out = replay_local_captures(Path(args.captures_dir), args.sort_mode)
        print(json.dumps(out, ensure_ascii=False, indent=2))
        return

    t0 = time.perf_counter()
    tables = EM.load_matcher_tables()
    res = {
        "task1_fingerprints": test_task1_fingerprints_and_unmatched(tables),
        "task2_sequence_align": test_task2_sequence_alignment_and_3fps(tables),
        "task3_val_benchmark": benchmark_task3_val_and_speed(tables),
        "task4_dye_display": test_task4_dye_display(),
        "total_verify_sec": round(time.perf_counter() - t0, 1),
    }
    print(json.dumps(res, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
