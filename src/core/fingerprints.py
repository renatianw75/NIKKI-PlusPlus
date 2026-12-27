"""
NIKKI++ 个人数据图片指纹模块 (core/fingerprints.py)

职责：
1. 为每件自动录入或手动 assign 的个人服装/妆容保存紧凑图片指纹与部件 ID（形态 ID 全集）的对应关系；
2. assign / ignore 时按图像相似度连带清理同图重复未匹配副本（绝不按 best_guess 整批删）；
3. 新未匹配落盘前对照当前已拥有件的图片指纹抑制同图冒回（只做抑制，绝不凭指纹往衣柜加件）；
4. 为序列对齐提供手动 assign 最高置信锚点信息；
5. 提供无量化、全色域 CIE L*a*b* 色彩转换工具供动态原生分辨率精排复用。

安全保证：
- 全部本地计算，不收集、不上传任何用户数据；
- 指纹文件缺失或损坏时按空处理并记录日志，绝不崩溃。
"""
from __future__ import annotations

import base64
import datetime as dt
import json
import logging
import zlib
from pathlib import Path
from typing import Any

import numpy as np
from PIL import Image

from .io_utils import atomic_write_json

logger = logging.getLogger(__name__)

FINGERPRINTS_VERSION = 1
_FP_SZ = 32

# 32×32 无左上角 (i) 悬停角标与全角标屏蔽掩码（与 matcher._M_V6_NOINFO 完全对齐）
_FP_MASK = np.ones((_FP_SZ, _FP_SZ), dtype=bool)
_FP_MASK[:6, :] = False
_FP_MASK[-2:, :] = False
_FP_MASK[:, :1] = False
_FP_MASK[:, -1:] = False
_FP_MASK[10:, 24:] = False
_FP_MASK[15:, 23:] = False
_FP_MASK[21:, :9] = False
_FP_MASK[:12, :11] = False
_FP_MASK_3 = np.repeat(_FP_MASK[:, :, None], 3, axis=2)

_FP_X_LIN = np.linspace(0.0, 1.0, _FP_SZ, dtype=np.float32).reshape(1, _FP_SZ, 1)

# 经真库（含易混淆对、同族不同形态与蝶驻回归）标定的同图判定阈值
FP_RES_COS_MIN = 0.90
FP_EDGE_COS_MIN = 0.78
FP_LAB_MU_DE_MAX = 3.5
FP_LAB_MU_DC_MAX = 2.5
FP_LAB_SD_DE_MAX = 2.2


def _now_iso() -> str:
    return dt.datetime.now(dt.timezone.utc).isoformat(timespec="seconds")


def srgb_to_lab(rgb_f32: np.ndarray) -> np.ndarray:
    """
    向量化全色域 8-bit sRGB [0..255] -> CIE L*a*b* (D65)，不做色彩量化或压色。
    支持任意形状 (..., 3) float32 数组，返回同形状 float32 Lab 数组。
    """
    s = np.clip(rgb_f32 * (1.0 / 255.0), 0.0, 1.0)
    lin = np.where(s <= 0.04045, s * (1.0 / 12.92), np.power((s + 0.055) * (1.0 / 1.055), 2.4))
    r = lin[..., 0]
    g = lin[..., 1]
    b = lin[..., 2]
    # sRGB -> CIE XYZ (D65 normalized by white point [0.95047, 1.00000, 1.08883])
    x = (0.4124564 * r + 0.3575761 * g + 0.1804375 * b) * (1.0 / 0.95047)
    y = 0.2126729 * r + 0.7151522 * g + 0.0721750 * b
    z = (0.0193339 * r + 0.1191920 * g + 0.9503041 * b) * (1.0 / 1.08883)

    eps = 0.008856451679  # (6/29)^3
    kappa = 7.787037037   # (1/3) * (29/6)^2
    offset = 16.0 / 116.0
    fx = np.where(x > eps, np.cbrt(np.maximum(x, 0.0)), kappa * x + offset)
    fy = np.where(y > eps, np.cbrt(np.maximum(y, 0.0)), kappa * y + offset)
    fz = np.where(z > eps, np.cbrt(np.maximum(z, 0.0)), kappa * z + offset)

    L = 116.0 * fy - 16.0
    a = 500.0 * (fx - fy)
    b_ch = 200.0 * (fy - fz)
    return np.stack((L, a, b_ch), axis=-1).astype(np.float32)


def _grad_mag_2d(gray: np.ndarray) -> np.ndarray:
    gx = np.abs(np.diff(gray, axis=-1, prepend=gray[..., :1]))
    gy = np.abs(np.diff(gray, axis=-2, prepend=gray[..., :1, :]))
    return gx + gy


def _estimate_bg_32(c32: np.ndarray) -> np.ndarray:
    left_s = c32[9:22, 1:4, :].reshape(-1, 3)
    right_s = c32[9:22, _FP_SZ - 4 : _FP_SZ - 1, :].reshape(-1, 3)
    bg_l = np.median(left_s, axis=0).reshape(1, 1, 3)
    bg_r = np.median(right_s, axis=0).reshape(1, 1, 3)
    return (bg_l * (1.0 - _FP_X_LIN) + bg_r * _FP_X_LIN).astype(np.float32)


def _shift_32(c32: np.ndarray, dx: int, dy: int) -> np.ndarray:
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


class DecodedFingerprint:
    """解码后的单卡指纹结构，支持零拷贝向量初筛与 ±1px 对齐精比。"""

    __slots__ = ("c32", "res_vec", "edge_vec", "raw_vec", "lab_mu", "lab_sd")

    def __init__(self, c32: np.ndarray) -> None:
        self.c32 = c32.astype(np.float32, copy=False)
        bg = _estimate_bg_32(self.c32)
        res = self.c32 - bg

        rv = res[_FP_MASK_3]
        rv = rv - rv.mean()
        rn = float(np.linalg.norm(rv))
        self.res_vec = (rv / rn).astype(np.float32) if rn > 1e-5 else np.zeros_like(rv, dtype=np.float32)

        ev = _grad_mag_2d(res.mean(axis=2))[_FP_MASK]
        ev = ev - ev.mean()
        en = float(np.linalg.norm(ev))
        self.edge_vec = (ev / en).astype(np.float32) if en > 1e-5 else np.zeros_like(ev, dtype=np.float32)

        rawv = self.c32[_FP_MASK_3]
        rawv = rawv - rawv.mean()
        rawn = float(np.linalg.norm(rawv))
        self.raw_vec = (rawv / rawn).astype(np.float32) if rawn > 1e-5 else np.zeros_like(rawv, dtype=np.float32)

        # 位移不变的显著前景全色域 CIE Lab 色彩矩（均值 + 标准差）
        lab_masked = srgb_to_lab(self.c32[_FP_MASK])
        sal = np.abs(res[_FP_MASK]).mean(axis=1)
        w = np.power(np.maximum(sal - 12.0, 0.0), 1.5)
        ws = float(w.sum())
        if ws > 1e-3:
            wn = w / ws
            mu = (lab_masked * wn[:, None]).sum(axis=0)
            sd = np.sqrt(((lab_masked - mu) ** 2 * wn[:, None]).sum(axis=0))
        else:
            mu = lab_masked.mean(axis=0)
            sd = lab_masked.std(axis=0)
        self.lab_mu = mu.astype(np.float32)
        self.lab_sd = sd.astype(np.float32)


def encode_card_fingerprint(crop: Image.Image | None) -> str | None:
    """将卡片裁剪图编码为紧凑 zlib+base64 的 32×32 RGB 指纹串。"""
    if crop is None:
        return None
    try:
        arr_u8 = np.asarray(
            crop.convert("RGB").resize((_FP_SZ, _FP_SZ), Image.Resampling.BILINEAR),
            dtype=np.uint8,
        )
        if arr_u8.shape != (_FP_SZ, _FP_SZ, 3):
            return None
        comp = zlib.compress(arr_u8.tobytes(), level=6)
        return base64.b64encode(comp).decode("ascii")
    except Exception as exc:
        logger.warning("Failed to encode card fingerprint: %s", exc)
        return None


def decode_card_fingerprint(fp_b64: str) -> DecodedFingerprint | None:
    """将紧凑指纹串解码为 DecodedFingerprint；损坏返回 None 不崩溃。"""
    if not fp_b64 or not isinstance(fp_b64, str):
        return None
    try:
        raw = zlib.decompress(base64.b64decode(fp_b64.encode("ascii")))
        if len(raw) != _FP_SZ * _FP_SZ * 3:
            return None
        c32 = np.frombuffer(raw, dtype=np.uint8).reshape(_FP_SZ, _FP_SZ, 3).astype(np.float32)
        return DecodedFingerprint(c32)
    except Exception:
        return None


def decode_crop_image(crop: Image.Image | None) -> DecodedFingerprint | None:
    if crop is None:
        return None
    try:
        arr = np.asarray(
            crop.convert("RGB").resize((_FP_SZ, _FP_SZ), Image.Resampling.BILINEAR),
            dtype=np.float32,
        )
        if arr.shape != (_FP_SZ, _FP_SZ, 3):
            return None
        return DecodedFingerprint(arr)
    except Exception:
        return None


def decode_crop_file(path: Path | None) -> DecodedFingerprint | None:
    if path is None or not path.is_file():
        return None
    try:
        with Image.open(path) as im:
            return decode_crop_image(im.convert("RGB"))
    except Exception:
        return None


def compare_fingerprints(
    a: DecodedFingerprint,
    b: DecodedFingerprint,
    allow_shift: bool = True,
) -> dict[str, float]:
    """比较两张卡片指纹，返回最佳 (res_cos, edge_cos, raw_cos, lab_mu_de, lab_mu_dc, lab_sd_de)。"""
    mu_de = float(np.linalg.norm(a.lab_mu - b.lab_mu))
    mu_dc = float(np.linalg.norm(a.lab_mu[1:] - b.lab_mu[1:]))
    sd_de = float(np.linalg.norm(a.lab_sd - b.lab_sd))

    r0 = float(a.res_vec @ b.res_vec)
    e0 = float(a.edge_vec @ b.edge_vec)
    raw0 = float(a.raw_vec @ b.raw_vec)
    best_r, best_e, best_raw = r0, e0, raw0
    best_obj = 0.60 * r0 + 0.40 * e0

    if allow_shift and not (r0 >= 0.96 and e0 >= 0.90) and (max(r0, raw0) >= 0.72):
        for dx, dy in ((-1, 0), (1, 0), (0, -1), (0, 1)):
            sh = DecodedFingerprint(_shift_32(a.c32, dx, dy))
            rs = float(sh.res_vec @ b.res_vec)
            es = float(sh.edge_vec @ b.edge_vec)
            raws = float(sh.raw_vec @ b.raw_vec)
            obj = 0.60 * rs + 0.40 * es
            if obj > best_obj:
                best_obj = obj
                best_r, best_e, best_raw = rs, es, raws

    return {
        "res_cos": best_r,
        "edge_cos": best_e,
        "raw_cos": best_raw,
        "lab_mu_de": mu_de,
        "lab_mu_dc": mu_dc,
        "lab_sd_de": sd_de,
    }


def is_same_card_fingerprint(
    a: DecodedFingerprint | None,
    b: DecodedFingerprint | None,
    *,
    allow_shift: bool = True,
) -> bool:
    """
    严格同图判定（结构 + 边缘 + 显著前景全色域 Lab 色彩矩）：
    - 容忍同卡跨会话轻微位移、轻微底色亮度波动与悬停 (i) 图标；
    - 拒绝同族不同颜色形态（原色 vs 焕新/进化）与蝶驻等易混淆跨家族误认。
    """
    if a is None or b is None:
        return False
    m = compare_fingerprints(a, b, allow_shift=allow_shift)
    return bool(
        m["res_cos"] >= FP_RES_COS_MIN
        and m["edge_cos"] >= FP_EDGE_COS_MIN
        and m["lab_mu_de"] <= FP_LAB_MU_DE_MAX
        and m["lab_mu_dc"] <= FP_LAB_MU_DC_MAX
        and m["lab_sd_de"] <= FP_LAB_SD_DE_MAX
    )


# ==================== 持久化存取（按账号隔离，缺失/损坏按空处理不崩溃） ====================


def load_fingerprints(path: Path) -> dict[str, Any]:
    """读取账号图片指纹库；缺失或损坏时记录日志并返回空结构，绝不崩溃。"""
    empty: dict[str, Any] = {"version": FINGERPRINTS_VERSION, "cloth": [], "makeup": []}
    if not path.is_file():
        return empty
    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
        if not isinstance(raw, dict):
            logger.warning("card_fingerprints.json invalid root at %s; treating as empty", path)
            return empty
        out: dict[str, Any] = {"version": FINGERPRINTS_VERSION, "cloth": [], "makeup": []}
        for kind in ("cloth", "makeup"):
            arr = raw.get(kind)
            if not isinstance(arr, list):
                if arr is not None:
                    logger.warning("card_fingerprints.json invalid %s list at %s; ignoring", kind, path)
                continue
            clean: list[dict[str, Any]] = []
            for e in arr:
                if not isinstance(e, dict):
                    continue
                bid = str(e.get("base_id") or "").strip()
                img32 = e.get("img32")
                if not bid or not isinstance(img32, str) or not img32:
                    continue
                fids_raw = e.get("form_ids")
                fids = sorted({str(x).strip() for x in (fids_raw or []) if str(x).strip()})
                if bid not in fids:
                    fids.insert(0, bid)
                mfid = str(e.get("matched_form_id") or bid).strip() or bid
                src = "assign" if str(e.get("source") or "") == "assign" else "auto"
                clean.append(
                    {
                        "base_id": bid,
                        "matched_form_id": mfid,
                        "form_ids": fids,
                        "img32": img32,
                        "source": src,
                        "updated_at": str(e.get("updated_at") or ""),
                    }
                )
            out[kind] = clean
        return out
    except Exception as exc:
        logger.warning("Failed to load card_fingerprints.json at %s (%s); treating as empty", path, exc)
        return empty


def save_fingerprints(path: Path, data: dict[str, Any]) -> None:
    payload = {
        "version": FINGERPRINTS_VERSION,
        "cloth": list(data.get("cloth") or []) if isinstance(data, dict) else [],
        "makeup": list(data.get("makeup") or []) if isinstance(data, dict) else [],
    }
    atomic_write_json(path, payload, make_backup=False)


def upsert_fingerprints(
    path: Path,
    kind: str,
    new_records: list[dict[str, Any]],
    *,
    form_ids_by_base: dict[str, list[str]] | None = None,
    max_per_form: int = 2,
) -> dict[str, Any]:
    """
    批量写入/更新某类（cloth / makeup）卡片图片指纹：
    - 每条新记录需含 base_id, matched_form_id, img32 (或 crop), source ('auto' | 'assign'), form_ids (可选)；
    - 同 (base_id, matched_form_id) 最多保留 max_per_form 个明显不同的指纹（例如暗底/选中金底），
      且保留 source='assign' 标记不降级；
    - 同步更新同 base_id 所有条目的 form_ids（全形态 ID 集合）。
    """
    eff_kind = "makeup" if kind == "makeup" else "cloth"
    data = load_fingerprints(path)
    entries: list[dict[str, Any]] = list(data.get(eff_kind) or [])
    now_iso = _now_iso()

    # 索引同 (base_id, matched_form_id) 已有条目
    by_key: dict[tuple[str, str], list[dict[str, Any]]] = {}
    for e in entries:
        by_key.setdefault((e["base_id"], e["matched_form_id"]), []).append(e)

    changed = False
    for rec in new_records:
        if not isinstance(rec, dict):
            continue
        bid = str(rec.get("base_id") or "").strip()
        if not bid:
            continue
        mfid = str(rec.get("matched_form_id") or bid).strip() or bid
        img32 = rec.get("img32")
        if not img32 and rec.get("crop") is not None:
            img32 = encode_card_fingerprint(rec["crop"])
        # 指纹已编码落盘，原生 crop 不再保留引用，避免大衣柜整批驻留内存
        rec.pop("crop", None)
        if not isinstance(img32, str) or not img32:
            continue
        src = "assign" if str(rec.get("source") or "") == "assign" else "auto"
        fids_in = rec.get("form_ids") or (form_ids_by_base.get(bid) if form_ids_by_base else None) or [bid, mfid]
        fids = sorted({str(x).strip() for x in fids_in if str(x).strip()} | {bid, mfid})

        bucket = by_key.setdefault((bid, mfid), [])
        new_dec = decode_card_fingerprint(img32)
        if new_dec is None:
            continue

        merged_existing = False
        for ex in bucket:
            if ex["img32"] == img32:
                ex["form_ids"] = sorted(set(ex["form_ids"]) | set(fids))
                if src == "assign":
                    ex["source"] = "assign"
                ex["updated_at"] = now_iso
                merged_existing = True
                changed = True
                break
            ex_dec = decode_card_fingerprint(ex["img32"])
            if ex_dec is not None and is_same_card_fingerprint(new_dec, ex_dec, allow_shift=False):
                ex["form_ids"] = sorted(set(ex["form_ids"]) | set(fids))
                if src == "assign":
                    ex["source"] = "assign"
                    ex["img32"] = img32
                ex["updated_at"] = now_iso
                merged_existing = True
                changed = True
                break

        if not merged_existing:
            entry_new = {
                "base_id": bid,
                "matched_form_id": mfid,
                "form_ids": fids,
                "img32": img32,
                "source": src,
                "updated_at": now_iso,
            }
            bucket.append(entry_new)
            if len(bucket) > max_per_form:
                # 优先保留手动 assign 的条目与最新条目
                bucket.sort(key=lambda x: (1 if x["source"] == "assign" else 0, x.get("updated_at") or ""), reverse=True)
                del bucket[max_per_form:]
            changed = True

    # 按 form_ids_by_base 同步更新各 base_id 的形态 ID 全集
    rebuilt: list[dict[str, Any]] = []
    for (bid, _mfid), bucket in by_key.items():
        sync_fids = form_ids_by_base.get(bid) if form_ids_by_base else None
        sync_set = sorted({str(x).strip() for x in sync_fids if str(x).strip()}) if sync_fids else None
        for ex in bucket:
            if sync_set:
                merged_fids = sorted(set(sync_set) | {bid})
                if ex["form_ids"] != merged_fids:
                    ex["form_ids"] = merged_fids
                    changed = True
            rebuilt.append(ex)

    if changed or (new_records and not path.is_file()):
        data[eff_kind] = rebuilt
        save_fingerprints(path, data)
    return data


def prune_fingerprints_for_item(
    path: Path,
    kind: str,
    base_id: str,
    remaining_owned_form_ids: set[str] | list[str] | None,
) -> dict[str, Any]:
    """
    用户手动删除整件或移除焕新/降阶进化时同步清理对应图片指纹：
    - remaining_owned_form_ids 为空/None：彻底移除该 base_id 全部指纹；
    - 否则仅保留仍拥有的 matched_form_id 指纹，并刷新 form_ids。
    """
    eff_kind = "makeup" if kind == "makeup" else "cloth"
    bid = str(base_id or "").strip()
    if not bid or not path.is_file():
        return load_fingerprints(path)
    data = load_fingerprints(path)
    entries: list[dict[str, Any]] = list(data.get(eff_kind) or [])
    rem_set = {str(x).strip() for x in (remaining_owned_form_ids or []) if str(x).strip()}
    kept: list[dict[str, Any]] = []
    changed = False
    for e in entries:
        if e.get("base_id") != bid:
            kept.append(e)
            continue
        if not rem_set:
            changed = True
            continue
        mfid = str(e.get("matched_form_id") or bid)
        if mfid not in rem_set:
            changed = True
            continue
        new_fids = sorted(rem_set)
        if e.get("form_ids") != new_fids:
            e = dict(e)
            e["form_ids"] = new_fids
            changed = True
        kept.append(e)
    if changed:
        data[eff_kind] = kept
        save_fingerprints(path, data)
    return data


def get_assigned_base_ids(path: Path, kind: str = "cloth") -> set[str]:
    """返回该账号通过手动 assign 确认过的 base_id 集合（作为序列对齐最高置信锚点）。"""
    eff_kind = "makeup" if kind == "makeup" else "cloth"
    data = load_fingerprints(path)
    return {
        str(e["base_id"])
        for e in (data.get(eff_kind) or [])
        if isinstance(e, dict) and e.get("source") == "assign" and e.get("base_id")
    }


class OwnedFingerprintIndex:
    """
    当前已拥有件图片指纹快速索引：
    - 仅加载当前仍然拥有且未被待确认名单拦截的指纹条目；
    - 只用于新未匹配落盘前的同图抑制（绝不用于往衣柜自动加件）与手动 assign 锚点核验。
    """

    def __init__(
        self,
        entries: list[dict[str, Any]],
        owned_form_ids: set[str] | frozenset[str],
        *,
        owned_base_ids: set[str] | frozenset[str] | None = None,
        blocked_base_ids: set[str] | frozenset[str] = frozenset(),
        blocked_form_ids: set[str] | frozenset[str] = frozenset(),
    ) -> None:
        self._meta: list[dict[str, Any]] = []
        self._decoded: list[DecodedFingerprint] = []
        self._res_mat: np.ndarray | None = None
        self._raw_mat: np.ndarray | None = None

        res_rows: list[np.ndarray] = []
        raw_rows: list[np.ndarray] = []
        for e in entries:
            if not isinstance(e, dict):
                continue
            bid = str(e.get("base_id") or "").strip()
            mfid = str(e.get("matched_form_id") or bid).strip() or bid
            if not bid:
                continue
            # 严格校验当前仍拥有：删除后绝不抑制或复活
            if owned_base_ids is not None and bid not in owned_base_ids:
                continue
            if mfid not in owned_form_ids:
                continue
            if bid in blocked_base_ids or mfid in blocked_form_ids:
                continue
            dec = decode_card_fingerprint(str(e.get("img32") or ""))
            if dec is None:
                continue
            self._meta.append(e)
            self._decoded.append(dec)
            res_rows.append(dec.res_vec)
            raw_rows.append(dec.raw_vec)

        if res_rows:
            self._res_mat = np.vstack(res_rows).astype(np.float32)
            self._raw_mat = np.vstack(raw_rows).astype(np.float32)

    def __len__(self) -> int:
        return len(self._meta)

    def find_matching_owned(self, crop: Image.Image | DecodedFingerprint | None) -> dict[str, Any] | None:
        """若 crop 与某件当前已拥有件的图片指纹高度相似，返回该条目；否则返回 None。"""
        if not self._meta or self._res_mat is None or self._raw_mat is None:
            return None
        q = crop if isinstance(crop, DecodedFingerprint) else decode_crop_image(crop)
        if q is None:
            return None
        r_sims = self._res_mat @ q.res_vec
        raw_sims = self._raw_mat @ q.raw_vec
        comb = np.maximum(r_sims, raw_sims)
        # 快速过滤：只对初筛 >= 0.72 的前 8 条执行完整移位+Lab 色差核验
        cand_idxs = np.flatnonzero(comb >= 0.72)
        if cand_idxs.size == 0:
            return None
        if cand_idxs.size > 8:
            order = np.argsort(comb[cand_idxs])[::-1][:8]
            cand_idxs = cand_idxs[order]
        else:
            cand_idxs = cand_idxs[np.argsort(comb[cand_idxs])[::-1]]

        for ci in cand_idxs:
            idx = int(ci)
            if is_same_card_fingerprint(q, self._decoded[idx], allow_shift=True):
                return self._meta[idx]
        return None
