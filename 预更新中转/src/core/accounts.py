from __future__ import annotations

import datetime as dt
import json
import re
import shutil
import threading
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from .io_utils import atomic_write_json, backup_corrupt_file, load_json_with_backup
from .i18n import t_ui, ui_text
from .paths import (
    ACCOUNTS_DIR,
    ACCOUNTS_JSON,
    ACCOUNT_PREFS_JSON,
    CAPTURES_DIR,
    CAPTURES_MAKEUP_DIR,
    CARD_FINGERPRINTS_JSON,
    CLOTHES_JSON,
    MAKEUP_META_JSON,
    MANUAL_OVERRIDES_JSON,
    META_JSON,
    MY_MAKEUPS_CSV,
    MY_MAKEUPS_JSON,
    MY_WARDROBE_CSV,
    MY_WARDROBE_JSON,
    RECORD_CHECKLIST_JSON,
    UNMATCHED_DIR,
    UNMATCHED_JSON,
    UNMATCHED_MAKEUPS_DIR,
    UNMATCHED_MAKEUPS_JSON,
    WAREHOUSE_JSON,
)

DEFAULT_ACCOUNT_ID = "acc_1"
DEFAULT_ACCOUNT_NAME = ui_text("账号 1", "帳號 1", "Account 1", "アカウント 1")
VALID_REGIONS: tuple[str, ...] = ("cn", "tw", "asia", "eu", "na")
_SAFE_ACC_RE = re.compile(r"^acc_[a-zA-Z0-9_]+$")


def region_to_cluster(region: str | None) -> str:
    return "cn" if str(region or "").strip().lower() == "cn" else "global"


@dataclass(frozen=True)
class AccountPaths:
    account_id: str
    my_wardrobe_json: Path
    my_wardrobe_csv: Path
    my_makeups_json: Path
    my_makeups_csv: Path
    warehouse_json: Path
    unmatched_json: Path
    unmatched_dir: Path
    unmatched_makeups_json: Path
    unmatched_makeups_dir: Path
    captures_dir: Path
    captures_makeup_dir: Path
    account_prefs_json: Path
    manual_overrides_json: Path
    record_checklist_json: Path
    card_fingerprints_json: Path


_LOCK = threading.Lock()
_LOADED = False
_MTIME = -1.0
_REGISTRY: dict[str, Any] = {
    "version": 2,
    "active_id": "",
    "next_id": 1,
    "accounts": [],
}


def _has_legacy_root_data() -> bool:
    for p in (
        MY_WARDROBE_JSON,
        MY_MAKEUPS_JSON,
        WAREHOUSE_JSON,
        UNMATCHED_JSON,
        UNMATCHED_MAKEUPS_JSON,
        ACCOUNT_PREFS_JSON,
        MANUAL_OVERRIDES_JSON,
        RECORD_CHECKLIST_JSON,
        CARD_FINGERPRINTS_JSON,
    ):
        if p.is_file():
            return True
    return False


def _default_registry() -> tuple[dict[str, Any], bool]:
    if _has_legacy_root_data():
        return (
            {
                "version": 2,
                "active_id": DEFAULT_ACCOUNT_ID,
                "next_id": 2,
                "accounts": [
                    {
                        "id": DEFAULT_ACCOUNT_ID,
                        "name": ui_text("账号 1", "帳號 1", "Account 1", "アカウント 1"),
                        "region": "cn",
                        "region_locked": True,
                    }
                ],
            },
            True,
        )
    return {"version": 2, "active_id": "", "next_id": 1, "accounts": []}, False


def _compute_next_id(raw_next: Any, accounts: list[dict[str, Any]]) -> int:
    max_num = 0
    for a in accounts:
        m = re.match(r"^acc_(\d+)$", str(a.get("id") or ""))
        if m:
            try:
                max_num = max(max_num, int(m.group(1)))
            except ValueError:
                pass
    try:
        cand = int(raw_next or 0)
    except (TypeError, ValueError):
        cand = 0
    return max(cand, max_num + 1, 1)


def _ensure_loaded_locked(force: bool = False) -> dict[str, Any]:
    global _LOADED, _MTIME, _REGISTRY
    if not ACCOUNTS_JSON.is_file():
        bak = ACCOUNTS_JSON.with_name(f"{ACCOUNTS_JSON.name}.bak")
        if bak.is_file():
            try:
                raw_bak = json.loads(bak.read_text(encoding="utf-8"))
                if isinstance(raw_bak, dict) and isinstance(raw_bak.get("accounts"), list):
                    pass
            except Exception:
                raw_bak = None
        else:
            raw_bak = None
        if not raw_bak:
            reg, should_persist = _default_registry()
            _REGISTRY = reg
            _LOADED = True
            _MTIME = -1.0
            if should_persist:
                _save_locked()
            return _REGISTRY
    try:
        mt = ACCOUNTS_JSON.stat().st_mtime
    except OSError:
        mt = -1.0
    if _LOADED and not force and mt == _MTIME:
        return _REGISTRY
    raw, status = load_json_with_backup(ACCOUNTS_JSON)
    if status == "corrupt":
        backup_corrupt_file(ACCOUNTS_JSON)
        reg, _should_persist = _default_registry()
        _REGISTRY = reg
        _LOADED = True
        _MTIME = -1.0
        # Never silently overwrite the corrupt file; leave backup saved on disk.
        return _REGISTRY
    if isinstance(raw, dict) and isinstance(raw.get("accounts"), list):
        raw_ver = int(raw.get("version") or 1)
        migrated = raw_ver < 2 or status == "recovered_bak" or "next_id" not in raw
        clean_accs: list[dict[str, Any]] = []
        seen: set[str] = set()
        for item in raw["accounts"]:
            if not isinstance(item, dict):
                continue
            aid = str(item.get("id") or "").strip()
            if not aid or not _SAFE_ACC_RE.match(aid) or aid in seen:
                continue
            name = str(item.get("name") or aid).strip()[:24] or aid
            reg_code = str(item.get("region") or "").strip().lower()
            if reg_code not in VALID_REGIONS:
                reg_code = "cn"
                migrated = True
            if not item.get("region_locked"):
                migrated = True
            clean_accs.append(
                {
                    "id": aid,
                    "name": name,
                    "region": reg_code,
                    "region_locked": True,
                }
            )
            seen.add(aid)
        if not clean_accs and raw_ver < 2 and _has_legacy_root_data():
            clean_accs = [
                {
                    "id": DEFAULT_ACCOUNT_ID,
                    "name": ui_text("账号 1", "帳號 1", "Account 1", "アカウント 1"),
                    "region": "cn",
                    "region_locked": True,
                }
            ]
            seen = {DEFAULT_ACCOUNT_ID}
            migrated = True
        active_id = str(raw.get("active_id") or "").strip()
        if active_id not in seen:
            active_id = clean_accs[0]["id"] if clean_accs else ""
        next_id = _compute_next_id(raw.get("next_id"), clean_accs)
        _REGISTRY = {
            "version": 2,
            "active_id": active_id,
            "next_id": next_id,
            "accounts": clean_accs,
        }
        _LOADED = True
        _MTIME = mt
        if migrated:
            _save_locked()
        return _REGISTRY
    backup_corrupt_file(ACCOUNTS_JSON)
    reg, _should_persist = _default_registry()
    _REGISTRY = reg
    _LOADED = True
    _MTIME = -1.0
    return _REGISTRY


def _save_locked() -> None:
    global _MTIME
    atomic_write_json(ACCOUNTS_JSON, _REGISTRY, make_backup=True, trailing_newline=True)
    try:
        _MTIME = ACCOUNTS_JSON.stat().st_mtime
    except OSError:
        _MTIME = -1.0


def reload_accounts() -> None:
    with _LOCK:
        _ensure_loaded_locked(force=True)


def get_active_account_id() -> str:
    with _LOCK:
        reg = _ensure_loaded_locked()
        return str(reg["active_id"])


def has_active_account() -> bool:
    with _LOCK:
        reg = _ensure_loaded_locked()
        aid = str(reg.get("active_id") or "").strip()
        return bool(aid and any(a["id"] == aid for a in reg["accounts"]))


def get_active_account() -> dict[str, Any] | None:
    with _LOCK:
        reg = _ensure_loaded_locked()
        aid = str(reg.get("active_id") or "").strip()
        for a in reg["accounts"]:
            if a["id"] == aid:
                return dict(a)
        return None


def get_active_account_region() -> str:
    acc = get_active_account()
    if not acc:
        return "cn"
    r = str(acc.get("region") or "cn").strip().lower()
    return r if r in VALID_REGIONS else "cn"


def get_account_paths(account_id: str | None = None) -> AccountPaths:
    aid = str(account_id or get_active_account_id()).strip()
    if not _SAFE_ACC_RE.match(aid):
        aid = DEFAULT_ACCOUNT_ID
    if aid == DEFAULT_ACCOUNT_ID:
        return AccountPaths(
            account_id=DEFAULT_ACCOUNT_ID,
            my_wardrobe_json=MY_WARDROBE_JSON,
            my_wardrobe_csv=MY_WARDROBE_CSV,
            my_makeups_json=MY_MAKEUPS_JSON,
            my_makeups_csv=MY_MAKEUPS_CSV,
            warehouse_json=WAREHOUSE_JSON,
            unmatched_json=UNMATCHED_JSON,
            unmatched_dir=UNMATCHED_DIR,
            unmatched_makeups_json=UNMATCHED_MAKEUPS_JSON,
            unmatched_makeups_dir=UNMATCHED_MAKEUPS_DIR,
            captures_dir=CAPTURES_DIR,
            captures_makeup_dir=CAPTURES_MAKEUP_DIR,
            account_prefs_json=ACCOUNT_PREFS_JSON,
            manual_overrides_json=MANUAL_OVERRIDES_JSON,
            record_checklist_json=RECORD_CHECKLIST_JSON,
            card_fingerprints_json=CARD_FINGERPRINTS_JSON,
        )
    base = ACCOUNTS_DIR / aid
    return AccountPaths(
        account_id=aid,
        my_wardrobe_json=base / "my_wardrobe.json",
        my_wardrobe_csv=base / "my_wardrobe.csv",
        my_makeups_json=base / "my_makeups.json",
        my_makeups_csv=base / "my_makeups.csv",
        warehouse_json=base / "warehouse.json",
        unmatched_json=base / "unmatched.json",
        unmatched_dir=base / "unmatched",
        unmatched_makeups_json=base / "unmatched_makeups.json",
        unmatched_makeups_dir=base / "unmatched_makeups",
        captures_dir=base / "captures",
        captures_makeup_dir=base / "captures_makeup",
        account_prefs_json=base / "account_prefs.json",
        manual_overrides_json=base / "manual_overrides.json",
        record_checklist_json=base / "record_checklist.json",
        card_fingerprints_json=base / "card_fingerprints.json",
    )


def _parse_session_ts(val: Any, fallback_path: Path, has_data: bool) -> dt.datetime | None:
    s = str(val or "").strip()
    m = re.search(r"(\d{8})_(\d{6})", s)
    if m:
        try:
            return dt.datetime.strptime(f"{m.group(1)}_{m.group(2)}", "%Y%m%d_%H%M%S")
        except Exception:
            pass
    if has_data and fallback_path.is_file():
        try:
            return dt.datetime.fromtimestamp(fallback_path.stat().st_mtime)
        except Exception:
            pass
    return None


def _read_account_stats(
    ap: AccountPaths,
    makeup_lib_total: int,
    clothes_lib_base: int = 0,
) -> dict[str, Any]:
    corrupt_files: list[str] = []
    clothes_full = 0
    clothes_base = 0
    latest_dt: dt.datetime | None = None
    if ap.my_wardrobe_json.is_file():
        mj, st = load_json_with_backup(ap.my_wardrobe_json)
        if st == "corrupt" or not isinstance(mj, dict):
            corrupt_files.append("my_wardrobe.json")
        else:
            try:
                w_list = mj.get("wardrobe", mj.get("clothes", []))
                if isinstance(w_list, list) and w_list:
                    my_base = len(w_list)
                    my_glow = sum(1 for x in w_list if isinstance(x, dict) and x.get("glowed_up"))
                    my_evo = sum(int(x.get("evolution_stage", 0) or 0) for x in w_list if isinstance(x, dict))
                    clothes_base = my_base
                    clothes_full = my_base + my_glow + my_evo
                else:
                    clothes_base = int(mj.get("matched_clothes_count", 0) or 0)
                    clothes_full = int(mj.get("total_variants", mj.get("matched_clothes_count", 0)) or 0)
                w_dt = _parse_session_ts(mj.get("capture_session"), ap.my_wardrobe_json, clothes_base > 0)
                if w_dt is not None and (latest_dt is None or w_dt > latest_dt):
                    latest_dt = w_dt
            except Exception:
                corrupt_files.append("my_wardrobe.json")

    makeup_count = 0
    if ap.my_makeups_json.is_file():
        mmj, st = load_json_with_backup(ap.my_makeups_json)
        if st == "corrupt" or not isinstance(mmj, dict):
            corrupt_files.append("my_makeups.json")
        else:
            try:
                mk_list = mmj.get("makeups", [])
                makeup_count = len(mk_list) if isinstance(mk_list, list) else int(mmj.get("matched_makeups_count", 0) or 0)
                m_dt = _parse_session_ts(mmj.get("capture_session"), ap.my_makeups_json, makeup_count > 0)
                if m_dt is not None and (latest_dt is None or m_dt > latest_dt):
                    latest_dt = m_dt
            except Exception:
                corrupt_files.append("my_makeups.json")

    warehouse_count = 0
    if ap.warehouse_json.is_file():
        wj, st = load_json_with_backup(ap.warehouse_json)
        if st == "corrupt" or not isinstance(wj, dict):
            corrupt_files.append("warehouse.json")
        else:
            try:
                codes = wj.get("outfit_codes")
                customs = wj.get("custom_outfit_codes")
                warehouse_count = (
                    (len(codes) if isinstance(codes, list) else 0)
                    + (len(customs) if isinstance(customs, list) else 0)
                )
            except Exception:
                corrupt_files.append("warehouse.json")

    collection_rate = (
        round(min(100.0, clothes_base / clothes_lib_base * 100.0), 1)
        if clothes_lib_base > 0
        else 0.0
    )
    icon_count = clothes_base + makeup_count

    return {
        "clothes_full": clothes_full,
        "clothes_base": clothes_base,
        "clothes_lib_base": clothes_lib_base,
        "collection_rate": collection_rate,
        "icon_count": icon_count,
        "makeup_count": makeup_count,
        "makeup_total": makeup_lib_total,
        "warehouse_count": warehouse_count,
        "latest_recorded_at": latest_dt.strftime("%Y-%m-%d %H:%M") if latest_dt is not None else "",
        "corrupt": bool(corrupt_files),
        "corrupt_files": corrupt_files,
    }


def _read_clothes_lib_base() -> int:
    if META_JSON.is_file():
        try:
            meta = json.loads(META_JSON.read_text(encoding="utf-8"))
            val = int(meta.get("counts", {}).get("clothes", 0) or 0)
            if val > 0:
                return val
        except Exception:
            pass
    if CLOTHES_JSON.is_file():
        try:
            items = json.loads(CLOTHES_JSON.read_text(encoding="utf-8"))
            if isinstance(items, list):
                return len(items)
        except Exception:
            pass
    return 0


def _read_makeup_lib_total() -> int:
    if MAKEUP_META_JSON.is_file():
        try:
            mm = json.loads(MAKEUP_META_JSON.read_text(encoding="utf-8"))
            return int(mm.get("counts", {}).get("makeups", 0) or 0)
        except Exception:
            pass
    return 0


def list_accounts_with_stats() -> dict[str, Any]:
    with _LOCK:
        reg = _ensure_loaded_locked()
        active_id = str(reg["active_id"])
        raw_accs = [dict(a) for a in reg["accounts"]]
    mk_total = _read_makeup_lib_total()
    clothes_lib_base = _read_clothes_lib_base()
    items = []
    for a in raw_accs:
        aid = a["id"]
        reg_code = str(a.get("region") or "cn").strip().lower()
        if reg_code not in VALID_REGIONS:
            reg_code = "cn"
        st = _read_account_stats(get_account_paths(aid), mk_total, clothes_lib_base)
        items.append(
            {
                "id": aid,
                "name": a["name"],
                "region": reg_code,
                "region_locked": True,
                "cluster": region_to_cluster(reg_code),
                "active": aid == active_id,
                **st,
            }
        )
    return {
        "ok": True,
        "active_id": active_id,
        "has_accounts": len(items) > 0,
        "accounts": items,
    }


def create_account(name: str = "", region: str = "cn") -> dict[str, Any]:
    reg_code = str(region or "").strip().lower()
    if reg_code not in VALID_REGIONS:
        return {"ok": False, "error": "INVALID_REGION"}
    with _LOCK:
        reg = _ensure_loaded_locked()
        existing_ids = {a["id"] for a in reg["accounts"]}
        idx = _compute_next_id(reg.get("next_id"), reg["accounts"])
        while f"acc_{idx}" in existing_ids:
            idx += 1
        new_id = f"acc_{idx}"
        reg["next_id"] = idx + 1
        clean_name = str(name or "").strip()[:24] or f"Account {idx}"
        reg["accounts"].append(
            {
                "id": new_id,
                "name": clean_name,
                "region": reg_code,
                "region_locked": True,
            }
        )
        if not reg.get("active_id") or reg["active_id"] not in (existing_ids | {new_id}):
            reg["active_id"] = new_id
        _save_locked()
    if new_id != DEFAULT_ACCOUNT_ID:
        (ACCOUNTS_DIR / new_id).mkdir(parents=True, exist_ok=True)
    res = list_accounts_with_stats()
    res["created_id"] = new_id
    return res


def switch_account(account_id: str) -> dict[str, Any]:
    target = str(account_id or "").strip()
    with _LOCK:
        reg = _ensure_loaded_locked()
        if not any(a["id"] == target for a in reg["accounts"]):
            return {"ok": False, "error": ui_text("账号不存在", "帳號不存在", "Account not found", "アカウントが見つかりません")}
        reg["active_id"] = target
        _save_locked()
    return list_accounts_with_stats()


def rename_account(account_id: str, name: str) -> dict[str, Any]:
    target = str(account_id or "").strip()
    clean_name = str(name or "").strip()[:24]
    if not clean_name:
        return {"ok": False, "error": ui_text("账号名称不能为空", "帳號名稱不能為空", "Account name cannot be empty", "アカウント名は空にできません")}
    with _LOCK:
        reg = _ensure_loaded_locked()
        found = False
        for a in reg["accounts"]:
            if a["id"] == target:
                a["name"] = clean_name
                found = True
                break
        if not found:
            return {"ok": False, "error": t_ui("err.account_not_found")}
        _save_locked()
    return list_accounts_with_stats()


def delete_account(account_id: str) -> dict[str, Any]:
    target = str(account_id or "").strip()
    with _LOCK:
        reg = _ensure_loaded_locked()
        new_list = [a for a in reg["accounts"] if a["id"] != target]
        if len(new_list) == len(reg["accounts"]):
            return {"ok": False, "error": ui_text("账号不存在", "帳號不存在", "Account not found", "アカウントが見つかりません")}
        reg["accounts"] = new_list
        if not new_list:
            reg["active_id"] = ""
        elif reg["active_id"] == target:
            reg["active_id"] = new_list[0]["id"]
        _save_locked()
    if target == DEFAULT_ACCOUNT_ID:
        # 仅清理默认账号的个人文件与个人子目录，严禁触碰 data/ 公共图鉴、locales 或 images
        for fp in (
            MY_WARDROBE_JSON,
            MY_WARDROBE_CSV,
            MY_MAKEUPS_JSON,
            MY_MAKEUPS_CSV,
            WAREHOUSE_JSON,
            UNMATCHED_JSON,
            UNMATCHED_MAKEUPS_JSON,
            ACCOUNT_PREFS_JSON,
            MANUAL_OVERRIDES_JSON,
            RECORD_CHECKLIST_JSON,
            CARD_FINGERPRINTS_JSON,
        ):
            try:
                if fp.is_file():
                    fp.unlink()
            except OSError:
                pass
            bak_fp = fp.with_name(f"{fp.name}.bak")
            try:
                if bak_fp.is_file():
                    bak_fp.unlink()
            except OSError:
                pass
            try:
                for cf in fp.parent.glob(f"{fp.name}.corrupt.*"):
                    if cf.is_file():
                        cf.unlink(missing_ok=True)
            except OSError:
                pass
        for dp in (UNMATCHED_DIR, UNMATCHED_MAKEUPS_DIR, CAPTURES_DIR, CAPTURES_MAKEUP_DIR):
            if dp.is_dir():
                shutil.rmtree(dp, ignore_errors=True)
    else:
        acc_dir = ACCOUNTS_DIR / target
        if acc_dir.is_dir():
            shutil.rmtree(acc_dir, ignore_errors=True)
    return list_accounts_with_stats()


def get_account_personal_file_names() -> tuple[str, ...]:
    return (
        "my_wardrobe.json",
        "my_wardrobe.csv",
        "my_makeups.json",
        "my_makeups.csv",
        "warehouse.json",
        "unmatched.json",
        "unmatched_makeups.json",
        "account_prefs.json",
        "manual_overrides.json",
        "record_checklist.json",
        "card_fingerprints.json",
    )
