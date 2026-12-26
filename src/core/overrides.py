from __future__ import annotations

import datetime as dt
import json
import logging
from pathlib import Path
from typing import Any

from .io_utils import atomic_write_json

logger = logging.getLogger(__name__)

OVERRIDES_VERSION = 1
CHECKLIST_VERSION = 1

# 全部 28 个单区录入标准顺序（23 服装分区 + 5 妆容单品子区）
CLOTH_SECTIONS_ORDER: tuple[str, ...] = (
    "发型",
    "连衣裙",
    "外套",
    "上衣",
    "下装",
    "袜子",
    "鞋子",
    "饰品/发饰",
    "饰品/帽子",
    "饰品/耳饰",
    "饰品/颈饰",
    "饰品/腕饰",
    "饰品/项圈",
    "饰品/手套",
    "饰品/面饰",
    "饰品/胸饰",
    "饰品/挂饰",
    "饰品/背饰",
    "饰品/戒指",
    "饰品/臂饰",
    "饰品/手持物",
    "饰品/肤绘",
    "饰品/幻形饰物",
)

MAKEUP_SECTIONS_ORDER: tuple[str, ...] = (
    "妆容/底妆",
    "妆容/眉妆",
    "妆容/睫毛",
    "妆容/美瞳",
    "妆容/唇妆",
)

ALL_SECTIONS_ORDER: tuple[str, ...] = CLOTH_SECTIONS_ORDER + MAKEUP_SECTIONS_ORDER


def _now_iso() -> str:
    return dt.datetime.now(dt.timezone.utc).isoformat(timespec="seconds")


# ==================== 手动修正记忆（待确认名单，manual_overrides.json） ====================


def load_manual_overrides(path: Path) -> dict[str, Any]:
    """加载账号待确认名单；文件缺失或损坏时按空名单处理并记日志，绝不崩溃。"""
    empty = {"version": OVERRIDES_VERSION, "entries": []}
    if not path.is_file():
        return empty
    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
        if not isinstance(raw, dict):
            logger.warning("manual_overrides.json invalid root type at %s; treating as empty", path)
            return empty
        raw_entries = raw.get("entries")
        if not isinstance(raw_entries, list):
            logger.warning("manual_overrides.json invalid entries at %s; treating as empty", path)
            return empty
        cleaned: list[dict[str, Any]] = []
        for e in raw_entries:
            if not isinstance(e, dict):
                continue
            bid = str(e.get("base_id") or "").strip()
            scope = str(e.get("scope") or "").strip()
            if not bid or scope not in ("item", "glow", "evo"):
                continue
            fid_raw = e.get("form_id")
            fid = str(fid_raw).strip() if fid_raw not in (None, "") else None
            evo_st = int(e.get("evo_stage", 0) or 0) if scope == "evo" else 0
            try:
                sc_rem = round(float(e.get("score_at_removal", 0.0) or 0.0), 4)
            except (TypeError, ValueError):
                sc_rem = 0.0
            kind = "makeup" if str(e.get("kind") or "").strip() == "makeup" else "cloth"
            cleaned.append(
                {
                    "kind": kind,
                    "base_id": bid,
                    "form_id": fid,
                    "scope": scope,
                    "evo_stage": evo_st,
                    "removed_at": str(e.get("removed_at") or ""),
                    "score_at_removal": sc_rem,
                }
            )
        return {"version": OVERRIDES_VERSION, "entries": cleaned}
    except Exception as exc:
        logger.warning("Failed to load manual_overrides.json at %s (%s); treating as empty", path, exc)
        return empty


def save_manual_overrides(path: Path, data: dict[str, Any]) -> None:
    entries = data.get("entries") if isinstance(data, dict) else []
    payload = {
        "version": OVERRIDES_VERSION,
        "entries": entries if isinstance(entries, list) else [],
    }
    atomic_write_json(path, payload, make_backup=False)


def _entry_kind(e: dict[str, Any]) -> str:
    """条目种类；旧记录无 kind 字段按服装（cloth）兼容。"""
    return "makeup" if str(e.get("kind") or "").strip() == "makeup" else "cloth"


def _upsert_entry(entries: list[dict[str, Any]], new_entry: dict[str, Any]) -> list[dict[str, Any]]:
    bid = new_entry["base_id"]
    scope = new_entry["scope"]
    evo_st = int(new_entry.get("evo_stage", 0) or 0)
    kind = _entry_kind(new_entry)
    out = [
        e
        for e in entries
        if not (
            _entry_kind(e) == kind
            and e["base_id"] == bid
            and e["scope"] == scope
            and int(e.get("evo_stage", 0) or 0) == evo_st
        )
    ]
    out.append(new_entry)
    return out


def sync_overrides_from_manual_edit(
    path: Path,
    base_cloth: dict[str, Any],
    prev_entry: dict[str, Any] | None,
    new_owned: bool,
    new_glow: bool,
    new_evo: int,
) -> dict[str, Any]:
    """对比手动保存前后的拥有状态，按实际删除粒度生成或解除待确认名单记录。"""
    bid = str(base_cloth.get("id") or "").strip()
    if not bid:
        return load_manual_overrides(path)

    data = load_manual_overrides(path)
    entries: list[dict[str, Any]] = list(data["entries"])
    prev_owned = prev_entry is not None
    prev_glow = bool(prev_entry.get("glowed_up")) if prev_entry else False
    prev_evo = int(prev_entry.get("evolution_stage", 0) or 0) if prev_entry else 0
    score_rem = round(float(prev_entry.get("max_score", 0.0) or 0.0), 4) if prev_entry else 0.0
    now_iso = _now_iso()

    glow_obj = base_cloth.get("glow_up") if isinstance(base_cloth.get("glow_up"), dict) else None
    glow_id = str(glow_obj.get("id") or "").strip() if glow_obj else None
    evo_id_by_stage: dict[int, str] = {}
    for ev in base_cloth.get("evolutions") or []:
        if isinstance(ev, dict):
            st = int(ev.get("stage", 0) or 0)
            eid = str(ev.get("id") or "").strip()
            if st > 0 and eid:
                evo_id_by_stage[st] = eid

    if prev_owned and not new_owned:
        # 删整件：记 scope=item，清除该件更细的冗余条目
        entries = [e for e in entries if not (e["base_id"] == bid and _entry_kind(e) == "cloth")]
        entries.append(
            {
                "kind": "cloth",
                "base_id": bid,
                "form_id": None,
                "scope": "item",
                "evo_stage": 0,
                "removed_at": now_iso,
                "score_at_removal": score_rem,
            }
        )
    elif new_owned:
        # 勾回拥有原件 -> 立即解除 scope=item
        entries = [e for e in entries if not (e["base_id"] == bid and _entry_kind(e) == "cloth" and e["scope"] == "item")]

        # 焕新粒度对比
        if prev_owned and prev_glow and not new_glow:
            entries = _upsert_entry(
                entries,
                {
                    "kind": "cloth",
                    "base_id": bid,
                    "form_id": glow_id or None,
                    "scope": "glow",
                    "evo_stage": 0,
                    "removed_at": now_iso,
                    "score_at_removal": score_rem,
                },
            )
        elif new_glow:
            entries = [e for e in entries if not (e["base_id"] == bid and _entry_kind(e) == "cloth" and e["scope"] == "glow")]

        # 进化阶数粒度对比（只记录被降阶删掉的特定进化阶）
        if prev_owned and new_evo < prev_evo:
            for st in range(new_evo + 1, prev_evo + 1):
                entries = _upsert_entry(
                    entries,
                    {
                        "kind": "cloth",
                        "base_id": bid,
                        "form_id": evo_id_by_stage.get(st) or None,
                        "scope": "evo",
                        "evo_stage": st,
                        "removed_at": now_iso,
                        "score_at_removal": score_rem,
                    },
                )
        if new_evo > 0:
            entries = [
                e
                for e in entries
                if not (
                    e["base_id"] == bid
                    and _entry_kind(e) == "cloth"
                    and e["scope"] == "evo"
                    and int(e.get("evo_stage", 0) or 0) <= new_evo
                )
            ]

    data["entries"] = entries
    save_manual_overrides(path, data)
    return data


def sync_makeup_override_from_manual_edit(
    path: Path,
    makeup_id: str,
    prev_entry: dict[str, Any] | None,
    new_owned: bool,
) -> dict[str, Any]:
    """妆容手动删除/勾回时同步待确认名单（与服装 scope=item 同粒度，kind=makeup 区分）。"""
    bid = str(makeup_id or "").strip()
    if not bid:
        return load_manual_overrides(path)
    data = load_manual_overrides(path)
    entries: list[dict[str, Any]] = list(data["entries"])
    prev_owned = prev_entry is not None
    if prev_owned and not new_owned:
        entries = [
            e for e in entries
            if not (e["base_id"] == bid and str(e.get("kind") or "") == "makeup")
        ]
        entries.append(
            {
                "kind": "makeup",
                "base_id": bid,
                "form_id": None,
                "scope": "item",
                "evo_stage": 0,
                "removed_at": _now_iso(),
                "score_at_removal": round(float(prev_entry.get("max_score", 0.0) or 0.0), 4) if prev_entry else 0.0,
            }
        )
    elif new_owned:
        entries = [
            e for e in entries
            if not (e["base_id"] == bid and str(e.get("kind") or "") == "makeup" and e.get("scope") == "item")
        ]
    data["entries"] = entries
    save_manual_overrides(path, data)
    return data


def match_override_entry(
    entries: list[dict[str, Any]],
    base_id: str,
    is_glow: bool = False,
    evo_stage: int = 0,
    kind: str = "cloth",
) -> dict[str, Any] | None:
    """检查目标部件/形态是否命中待确认名单，返回命中的记录或 None。旧记录无 kind 字段按服装处理。"""
    bid = str(base_id or "").strip()
    if not bid or not entries:
        return None
    want_kind = "makeup" if kind == "makeup" else "cloth"
    for e in entries:
        if e.get("base_id") != bid:
            continue
        if ("makeup" if str(e.get("kind") or "") == "makeup" else "cloth") != want_kind:
            continue
        scope = e.get("scope")
        if scope == "item":
            return e
        if scope == "glow" and is_glow:
            return e
        if scope == "evo" and evo_stage > 0 and int(e.get("evo_stage", 0) or 0) == int(evo_stage):
            return e
    return None


def release_override_on_accept(
    path: Path,
    base_id: str,
    *,
    glowed_up: bool = False,
    evolution_stage: int = 0,
    kind: str = "cloth",
) -> bool:
    """高分自动接受 / 原件形态成对认到 / 未匹配手动指定候选时，解除对应待确认记录。"""
    bid = str(base_id or "").strip()
    if not bid or not path.is_file():
        return False
    data = load_manual_overrides(path)
    before = len(data["entries"])
    if before == 0:
        return False
    kept: list[dict[str, Any]] = []
    want_kind = "makeup" if kind == "makeup" else "cloth"
    for e in data["entries"]:
        if e.get("base_id") != bid:
            kept.append(e)
            continue
        if ("makeup" if str(e.get("kind") or "") == "makeup" else "cloth") != want_kind:
            kept.append(e)
            continue
        scope = e.get("scope")
        if scope == "item":
            continue
        if scope == "glow" and glowed_up:
            continue
        if scope == "evo" and evolution_stage > 0 and int(e.get("evo_stage", 0) or 0) <= int(evolution_stage):
            continue
        kept.append(e)
    if len(kept) != before:
        data["entries"] = kept
        save_manual_overrides(path, data)
        return True
    return False


def remove_override_entry(
    path: Path,
    base_id: str,
    scope: str,
    evo_stage: int = 0,
    kind: str | None = None,
) -> dict[str, Any]:
    """按 base_id+scope+evo_stage 删除一条；kind 给定时只删该种类（旧调用不传则兼容全删匹配项）。"""
    data = load_manual_overrides(path)
    bid = str(base_id or "").strip()
    sc = str(scope or "").strip()
    st = int(evo_stage or 0)
    want_kind = ("makeup" if kind == "makeup" else "cloth") if kind is not None else None
    data["entries"] = [
        e
        for e in data["entries"]
        if not (
            e.get("base_id") == bid
            and e.get("scope") == sc
            and int(e.get("evo_stage", 0) or 0) == st
            and (want_kind is None or _entry_kind(e) == want_kind)
        )
    ]
    save_manual_overrides(path, data)
    return data


def clear_all_overrides(path: Path, kind: str | None = None) -> dict[str, Any]:
    """清空待确认名单；kind 给定时只清该种类，另一类保留。"""
    if kind is not None:
        want_kind = "makeup" if kind == "makeup" else "cloth"
        data = load_manual_overrides(path)
        data["entries"] = [e for e in data["entries"] if _entry_kind(e) != want_kind]
        save_manual_overrides(path, data)
        return data
    data = {"version": OVERRIDES_VERSION, "entries": []}
    save_manual_overrides(path, data)
    return data


# ==================== 单区分区录入清单（record_checklist.json） ====================


def load_record_checklist(path: Path) -> dict[str, Any]:
    empty = {"version": CHECKLIST_VERSION, "sections": {}}
    if not path.is_file():
        return empty
    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
        if not isinstance(raw, dict):
            return empty
        secs = raw.get("sections")
        if not isinstance(secs, dict):
            return empty
        return {"version": CHECKLIST_VERSION, "sections": dict(secs)}
    except Exception as exc:
        logger.warning("Failed to load record_checklist.json at %s (%s); treating as empty", path, exc)
        return empty


def update_checklist_section(
    path: Path,
    section_key: str,
    *,
    count: int = 0,
    mode: str = "full",
    kind: str = "cloth",
) -> dict[str, Any]:
    key = str(section_key or "").strip()
    if not key:
        return load_record_checklist(path)
    if kind == "makeup" and not key.startswith("妆容/"):
        key = f"妆容/{key}"
    data = load_record_checklist(path)
    data["sections"][key] = {
        "done": True,
        "last_recorded_at": _now_iso(),
        "last_count": max(0, int(count or 0)),
        "mode": "incremental" if mode == "incremental" else "full",
        "kind": "makeup" if kind == "makeup" else "cloth",
    }
    atomic_write_json(path, data, make_backup=False)
    return data


def get_checklist_snapshot(path: Path, scope: str = "all") -> dict[str, Any]:
    """返回完整分区清单快照与推荐的下一待录分区（仅作引导提示，不限制重录）。"""
    data = load_record_checklist(path)
    secs = data.get("sections") or {}
    if scope == "cloth":
        order = CLOTH_SECTIONS_ORDER
    elif scope == "makeup":
        order = MAKEUP_SECTIONS_ORDER
    else:
        order = ALL_SECTIONS_ORDER
    items: list[dict[str, Any]] = []
    done_cnt = 0
    next_sec: str | None = None
    for key in order:
        rec = secs.get(key) if isinstance(secs.get(key), dict) else None
        is_done = bool(rec and rec.get("done"))
        if is_done:
            done_cnt += 1
        elif next_sec is None:
            next_sec = key
        items.append(
            {
                "key": key,
                "kind": "makeup" if key.startswith("妆容/") else "cloth",
                "done": is_done,
                "last_recorded_at": str(rec.get("last_recorded_at") or "") if rec else "",
                "last_count": int(rec.get("last_count", 0) or 0) if rec else 0,
                "mode": str(rec.get("mode") or "") if rec else "",
            }
        )
    return {
        "version": CHECKLIST_VERSION,
        "total": len(order),
        "done": done_cnt,
        "next_section": next_sec,
        "items": items,
    }
