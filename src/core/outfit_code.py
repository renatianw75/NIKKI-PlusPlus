"""NIKKI++ share-code extraction & warehouse persistence store.

Local share-code decoding, upstream OSS fetching, and OutfitCodeAnalyzer have been
removed and moved to the closed-source cloud API (see core/cloud_api.py).
"""

from __future__ import annotations

import datetime as dt
import json
import re
import threading
import urllib.parse
from pathlib import Path
from typing import Any

from .accounts import get_account_paths
from .i18n import get_active_ui_lang, get_item_locale_manager, normalize_lang_code, t_ui
from .paths import WAREHOUSE_JSON

SHARE_CODE_IN_TEXT_RE = re.compile(r"[A-Za-z0-9]{11}#")
SHARE_CODE_FULL_RE = re.compile(r"^[A-Za-z0-9]{11}#$")
SHARE_CODE_BARE_RE = re.compile(r"^[A-Za-z0-9]{11}$")
URL_IN_TEXT_RE = re.compile(r"https?://[^\s<>\"']+")


def extract_share_code(raw_text: str) -> str | None:
    """从用户输入、分享链接或完整分享文案中提取规范化搭配码。"""
    if not raw_text:
        return None
    text = str(raw_text).replace("＃", "#").strip()
    if not text:
        return None

    # 1. 优先解析分享链接中的 ?code= 参数
    for url_match in URL_IN_TEXT_RE.finditer(text):
        try:
            parsed = urllib.parse.urlparse(url_match.group(0))
            qs = urllib.parse.parse_qs(parsed.query)
            for cand in qs.get("code", []):
                c = cand.strip()
                if SHARE_CODE_FULL_RE.fullmatch(c):
                    return c
                if SHARE_CODE_BARE_RE.fullmatch(c):
                    return f"{c}#"
        except Exception:
            pass

    # 2. 匹配文本中的 11 位+# 搭配码（兼容带文案粘贴）
    m = SHARE_CODE_IN_TEXT_RE.search(text)
    if m:
        return m.group(0)

    # 3. 纯 11 位字母数字自动补 #
    compact = re.sub(r"\s+", "", text)
    if SHARE_CODE_BARE_RE.fullmatch(compact):
        return f"{compact}#"

    return None


class _WarehouseStore:
    """仓库持久化存储（搭配码、自定义搭配码、随机搭配、部件自定义命名、收藏、集装箱分组）。"""

    def __init__(self, path: Path | None = None) -> None:
        self._explicit_path = path
        self._last_path: Path | None = None
        self._lock = threading.Lock()
        self._data: dict[str, Any] = self._empty_data()
        self._loaded = False

    @staticmethod
    def _empty_data() -> dict[str, Any]:
        return {
            "version": 5,
            "outfit_codes": [],
            "custom_outfit_codes": [],
            "random_outfits": [],
            "custom_names": {"cloth": {}, "makeup": {}},
            "favorites": {"cloth": [], "makeup": []},
            "part_states": [],
            "containers": [],
        }

    @staticmethod
    def _normalize_highlighted_palettes(raw: Any) -> list[int]:
        out: list[int] = []
        seen: set[int] = set()
        if isinstance(raw, list):
            for x in raw:
                try:
                    pid = int(x)
                except (TypeError, ValueError):
                    continue
                if pid not in seen:
                    seen.add(pid)
                    out.append(pid)
        out.sort()
        return out

    @staticmethod
    def _normalize_custom_params(raw: Any) -> dict[str, Any] | None:
        if not isinstance(raw, dict):
            return None

        def _f(val: Any, default: float = 0.0) -> float:
            try:
                return round(float(val), 2)
            except (TypeError, ValueError):
                return default

        def _vec3(obj: Any, default_val: float) -> dict[str, float]:
            src = obj if isinstance(obj, dict) else {}
            return {
                "x": _f(src.get("x"), default_val),
                "y": _f(src.get("y"), default_val),
                "z": _f(src.get("z"), default_val),
            }

        scale = _vec3(raw.get("scale"), 100.0)
        translation = _vec3(raw.get("translation"), 0.0)
        rotation = _vec3(raw.get("rotation"), 0.0)
        hidden = bool(raw.get("hidden", False))
        cm_raw = raw.get("cloth_match")
        cloth_match = bool(cm_raw) if isinstance(cm_raw, bool) else None
        note = str(raw.get("note") or "").strip()[:300]
        return {
            "scale": scale,
            "translation": translation,
            "rotation": rotation,
            "hidden": hidden,
            "cloth_match": cloth_match,
            "note": note,
        }

    @classmethod
    def _normalize_outfit_edits(cls, raw_edits: Any) -> dict[str, dict[str, Any]]:
        out: dict[str, dict[str, Any]] = {}
        if not isinstance(raw_edits, dict):
            return out
        for k, v in raw_edits.items():
            key = str(k or "").strip()
            if not key or not isinstance(v, dict):
                continue
            entry: dict[str, Any] = {}
            rep_id = str(v.get("replaced_cloth_id") or "").strip()
            if rep_id:
                entry["replaced_cloth_id"] = rep_id
                for meta_k in ("_replaced_name", "_replaced_cat", "_replaced_thumb"):
                    mv = str(v.get(meta_k) or "").strip()
                    if mv:
                        entry[meta_k] = mv
            hp = cls._normalize_highlighted_palettes(v.get("highlighted_palettes"))
            if hp:
                entry["highlighted_palettes"] = hp
            cp = cls._normalize_custom_params(v.get("custom_params"))
            if cp is not None:
                entry["custom_params"] = cp
            if entry:
                out[key] = entry
        return out

    @staticmethod
    def _normalize_added_slots(raw_slots: Any) -> list[dict[str, Any]]:
        out: list[dict[str, Any]] = []
        seen: set[str] = set()
        if not isinstance(raw_slots, list):
            return out
        for s in raw_slots:
            if not isinstance(s, dict):
                continue
            sid = str(s.get("slot_id") or "").strip()
            if not sid or sid in seen:
                continue
            seen.add(sid)
            item: dict[str, Any] = {"slot_id": sid}
            cid = str(s.get("cloth_id") or "").strip()
            if cid:
                item["cloth_id"] = cid
            out.append(item)
        return out

    @staticmethod
    def _normalize_removed_keys(raw_removed: Any) -> list[str]:
        if not isinstance(raw_removed, list):
            return []
        return list(dict.fromkeys(str(x).strip() for x in raw_removed if str(x).strip()))

    @staticmethod
    def _strip_legacy_title_suffixes(raw_title: str, existing_copy_index: int = 0) -> tuple[str, int]:
        """Strip language-specific suffixes stored by older versions into clean title + copy_index."""
        t = str(raw_title or "").strip()
        copy_idx = max(0, int(existing_copy_index or 0))
        if not t:
            return "", copy_idx
        while True:
            prev = t
            m_copy = re.search(r"[（(]\s*(?:副本|コピー|Copy)\s*(\d*)\s*[）)]$", t, flags=re.IGNORECASE)
            if m_copy:
                if copy_idx == 0:
                    copy_idx = int(m_copy.group(1)) if m_copy.group(1) else 1
                t = t[: m_copy.start()].strip()
                continue
            m_cust = re.search(r"[（(]\s*(?:自定义|自訂|カスタム|Custom)\s*[）)]$", t, flags=re.IGNORECASE)
            if m_cust:
                t = t[: m_cust.start()].strip()
                continue
            m_dot = re.search(r"\s*·\s*(?:搭配|Outfit|コーデ)$", t)
            if m_dot:
                t = t[: m_dot.start()].strip()
                continue
            if t == prev:
                break
        m_pref = re.match(r"^(?:搭配|Outfit|コーデ)\s+([A-Za-z0-9#]{6,16})$", t)
        if m_pref:
            t = m_pref.group(1)
        return t, copy_idx

    @classmethod
    def _normalize_code_record(cls, rec: dict[str, Any], is_custom: bool = False) -> dict[str, Any]:
        r = dict(rec)
        if not r.get("id"):
            r["id"] = str(r.get("code") or "")
        r["edits"] = cls._normalize_outfit_edits(r.get("edits"))
        r["added_slots"] = cls._normalize_added_slots(r.get("added_slots"))
        r["removed_keys"] = cls._normalize_removed_keys(r.get("removed_keys"))
        clean_title, copy_idx = cls._strip_legacy_title_suffixes(str(r.get("title") or ""), int(r.get("copy_index") or 0))
        r["title"] = clean_title
        r["copy_index"] = copy_idx
        if is_custom and not isinstance(r.get("replacements"), dict):
            r["replacements"] = {}
        if "cloud_items" in r and not isinstance(r.get("cloud_items"), list):
            r["cloud_items"] = []
        return r

    @staticmethod
    def _normalize_random_outfit_record(rec: dict[str, Any]) -> dict[str, Any]:
        r = dict(rec)
        r["id"] = str(r.get("id") or "")
        r["title"] = str(r.get("title") or "").strip()
        r["prompt_text"] = str(r.get("prompt_text") or "").strip()
        sc = str(r.get("scope") or "total").strip().lower()
        r["scope"] = "wardrobe" if sc == "wardrobe" else "total"
        r["note"] = str(r.get("note") or "").strip()
        r["items"] = [dict(x) for x in (r.get("items") or []) if isinstance(x, dict)]
        r["total_fillers"] = [dict(x) for x in (r.get("total_fillers") or []) if isinstance(x, dict)]
        r["missing_slots"] = [str(x) for x in (r.get("missing_slots") or []) if str(x).strip()]
        r["parse_info"] = dict(r.get("parse_info")) if isinstance(r.get("parse_info"), dict) else {}
        r["preview_items"] = [dict(x) for x in (r.get("preview_items") or []) if isinstance(x, dict)]
        r["created_at"] = str(r.get("created_at") or "")
        r["updated_at"] = str(r.get("updated_at") or r["created_at"] or "")
        return r

    @staticmethod
    def _match_code_record(rec: dict[str, Any], key: str) -> bool:
        k = str(key or "").strip()
        if not k:
            return False
        return str(rec.get("id") or "") == k or str(rec.get("code") or "") == k

    @staticmethod
    def _next_copy_index(stem_title: str, lst: list[dict[str, Any]]) -> int:
        used = {
            int(r.get("copy_index") or 0)
            for r in lst
            if str(r.get("title") or "").strip() == stem_title.strip()
        }
        idx = 1
        while idx in used:
            idx += 1
        return idx

    @property
    def path(self) -> Path:
        return self._explicit_path if self._explicit_path is not None else get_account_paths().warehouse_json

    def reload(self) -> None:
        with self._lock:
            self._load(force=True)

    def _load(self, force: bool = False) -> dict[str, Any]:
        cur_path = self.path
        if self._loaded and not force and self._last_path == cur_path:
            return self._data
        self._last_path = cur_path
        if cur_path.exists():
            try:
                loaded = json.loads(cur_path.read_text(encoding="utf-8"))
                if isinstance(loaded, dict):
                    codes = loaded.get("outfit_codes")
                    customs = loaded.get("custom_outfit_codes")
                    randoms = loaded.get("random_outfits")
                    raw_names = loaded.get("custom_names")
                    names_cloth = raw_names.get("cloth") if isinstance(raw_names, dict) and isinstance(raw_names.get("cloth"), dict) else {}
                    names_mk = raw_names.get("makeup") if isinstance(raw_names, dict) and isinstance(raw_names.get("makeup"), dict) else {}
                    raw_favs = loaded.get("favorites")
                    fav_cloth = raw_favs.get("cloth") if isinstance(raw_favs, dict) and isinstance(raw_favs.get("cloth"), list) else []
                    fav_mk = raw_favs.get("makeup") if isinstance(raw_favs, dict) and isinstance(raw_favs.get("makeup"), list) else []
                    raw_pstates = loaded.get("part_states")
                    containers = loaded.get("containers")
                    norm_containers: list[dict[str, Any]] = []
                    for c in (containers if isinstance(containers, list) else []):
                        if isinstance(c, dict) and c.get("id"):
                            nc = dict(c)
                            nc["note"] = str(c.get("note") or "")
                            norm_containers.append(nc)
                    norm_pstates: list[dict[str, Any]] = []
                    for ps in (raw_pstates if isinstance(raw_pstates, list) else []):
                        if isinstance(ps, dict) and ps.get("id") and ps.get("cloth_id"):
                            norm_pstates.append({
                                "id": str(ps["id"]),
                                "cloth_id": str(ps["cloth_id"]),
                                "display_name": str(ps.get("display_name") or ""),
                                "highlighted_palettes": self._normalize_highlighted_palettes(ps.get("highlighted_palettes")),
                                "custom_params": self._normalize_custom_params(ps.get("custom_params")),
                                "created_at": str(ps.get("created_at") or ""),
                                "updated_at": str(ps.get("updated_at") or ""),
                            })
                    norm_randoms = [
                        self._normalize_random_outfit_record(r)
                        for r in (randoms if isinstance(randoms, list) else [])
                        if isinstance(r, dict) and r.get("id")
                    ]
                    self._data = {
                        "version": 5,
                        "outfit_codes": [self._normalize_code_record(r, False) for r in (codes if isinstance(codes, list) else []) if isinstance(r, dict)],
                        "custom_outfit_codes": [self._normalize_code_record(r, True) for r in (customs if isinstance(customs, list) else []) if isinstance(r, dict)],
                        "random_outfits": norm_randoms,
                        "custom_names": {
                            "cloth": {str(k): str(v) for k, v in names_cloth.items() if str(v).strip()},
                            "makeup": {str(k): str(v) for k, v in names_mk.items() if str(v).strip()},
                        },
                        "favorites": {
                            "cloth": list(dict.fromkeys(str(x) for x in fav_cloth if str(x).strip())),
                            "makeup": list(dict.fromkeys(str(x) for x in fav_mk if str(x).strip())),
                        },
                        "part_states": norm_pstates,
                        "containers": norm_containers,
                    }
                    self._loaded = True
                    return self._data
            except Exception:
                pass
        self._data = self._empty_data()
        self._loaded = True
        return self._data

    def _save(self) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        tmp = self.path.with_suffix(".tmp")
        tmp.write_text(json.dumps(self._data, ensure_ascii=False, indent=2), encoding="utf-8")
        tmp.replace(self.path)

    def has_outfit_code(self, code: str) -> bool:
        norm = extract_share_code(code) or code
        with self._lock:
            data = self._load(force=False)
            return any(self._match_code_record(rec, norm) for rec in data["outfit_codes"])

    def get_outfit_code(self, code: str) -> dict[str, Any] | None:
        norm = extract_share_code(code) or code
        with self._lock:
            data = self._load(force=False)
            for rec in data["outfit_codes"]:
                if str(rec.get("id") or "") == str(code or "").strip():
                    return dict(rec)
            for rec in data["outfit_codes"]:
                if self._match_code_record(rec, norm):
                    return dict(rec)
        return None

    def save_outfit_code(
        self,
        code: str,
        analysis: dict[str, Any],
        title: str = "",
        note: str = "",
    ) -> dict[str, Any]:
        norm = extract_share_code(code) or str(code or "").strip()
        if not norm:
            raise ValueError(t_ui("oc.err_save_invalid"))

        now = dt.datetime.now().isoformat(timespec="seconds")
        summary = analysis.get("summary") if isinstance(analysis.get("summary"), dict) else {}
        cloud_items = analysis.get("items") if isinstance(analysis.get("items"), list) else (
            analysis.get("cloud_items") if isinstance(analysis.get("cloud_items"), list) else []
        )
        clothes_items = analysis.get("clothes_items") if isinstance(analysis.get("clothes_items"), list) else []
        makeup_items = analysis.get("makeup_items") if isinstance(analysis.get("makeup_items"), list) else []
        source_for_preview = cloud_items if cloud_items else (clothes_items + makeup_items)

        preview_items = []
        for it in source_for_preview[:8]:
            if not isinstance(it, dict):
                continue
            iid = str(it.get("id") or it.get("id_str") or "")
            preview_items.append(
                {
                    "id": iid,
                    "name": str(it.get("name") or iid),
                    "thumb_url": str(it.get("thumb_url") or (f"/images/clothes/{iid}.webp" if iid else "")),
                    "is_makeup": bool(it.get("is_makeup")),
                }
            )

        cloth_cnt = summary.get("total")
        if cloth_cnt is None:
            cloth_cnt = summary.get("clothes_count")
        if cloth_cnt is None:
            cloth_cnt = len(cloud_items) if cloud_items else len(clothes_items)

        scope_val = str(analysis.get("scope") or "").strip().lower()
        if scope_val not in ("wardrobe", "total"):
            scope_val = ""

        with self._lock:
            data = self._load(force=False)
            existing_idx = next(
                (i for i, rec in enumerate(data["outfit_codes"]) if rec.get("id") == norm or (rec.get("code") == norm and rec.get("id") == rec.get("code"))),
                None,
            )
            if existing_idx is not None:
                old = data["outfit_codes"][existing_idx]
                rec = {
                    "id": old.get("id") or norm,
                    "code": norm,
                    "code_server": str(analysis.get("code_server") or old.get("code_server") or ""),
                    "code_cluster": str(analysis.get("code_cluster") or old.get("code_cluster") or ""),
                    "scope": scope_val or str(old.get("scope") or ""),
                    "title": title.strip() if title.strip() else (old.get("title") or analysis.get("suggested_title") or norm),
                    "note": note.strip() if note else old.get("note", ""),
                    "created_at": old.get("created_at") or now,
                    "updated_at": now,
                    "cloth_count": int(cloth_cnt or 0),
                    "makeup_count": int(summary.get("makeup_count") if summary.get("makeup_count") is not None else len(makeup_items)),
                    "dyed_count": int(summary.get("dyed_count") or 0),
                    "customized_count": int(summary.get("customized_count") or 0),
                    "summary": dict(summary) if summary else (dict(old.get("summary")) if isinstance(old.get("summary"), dict) else {}),
                    "cloud_items": json.loads(json.dumps(cloud_items)) if cloud_items else (old.get("cloud_items") if isinstance(old.get("cloud_items"), list) else []),
                    "preview_items": preview_items or (old.get("preview_items") if isinstance(old.get("preview_items"), list) else []),
                    "edits": old.get("edits") if isinstance(old.get("edits"), dict) else {},
                    "added_slots": old.get("added_slots") if isinstance(old.get("added_slots"), list) else [],
                    "removed_keys": old.get("removed_keys") if isinstance(old.get("removed_keys"), list) else [],
                }
                data["outfit_codes"][existing_idx] = rec
                updated = True
            else:
                rec = {
                    "id": norm,
                    "code": norm,
                    "code_server": str(analysis.get("code_server") or ""),
                    "code_cluster": str(analysis.get("code_cluster") or ""),
                    "scope": scope_val,
                    "title": title.strip() or analysis.get("suggested_title") or norm,
                    "note": note.strip(),
                    "created_at": now,
                    "updated_at": now,
                    "cloth_count": int(cloth_cnt or 0),
                    "makeup_count": int(summary.get("makeup_count") if summary.get("makeup_count") is not None else len(makeup_items)),
                    "dyed_count": int(summary.get("dyed_count") or 0),
                    "customized_count": int(summary.get("customized_count") or 0),
                    "summary": dict(summary) if summary else {},
                    "cloud_items": json.loads(json.dumps(cloud_items)) if cloud_items else [],
                    "preview_items": preview_items,
                    "edits": {},
                    "added_slots": [],
                    "removed_keys": [],
                }
                data["outfit_codes"].append(rec)
                updated = False

            self._save()
            return {"ok": True, "updated": updated, "item": dict(rec), "count": len(data["outfit_codes"])}

    def update_outfit_code_meta(self, code: str, title: str, note: str) -> dict[str, Any]:
        raw_key = str(code or "").strip()
        norm = extract_share_code(raw_key) or raw_key
        with self._lock:
            data = self._load(force=False)
            for rec in data["outfit_codes"]:
                if str(rec.get("id") or "") == raw_key:
                    rec["title"] = title.strip() or str(rec.get("code") or norm)
                    rec["note"] = note.strip()
                    rec["updated_at"] = dt.datetime.now().isoformat(timespec="seconds")
                    self._save()
                    return {"ok": True, "item": dict(rec)}
            for rec in data["outfit_codes"]:
                if self._match_code_record(rec, norm):
                    rec["title"] = title.strip() or str(rec.get("code") or norm)
                    rec["note"] = note.strip()
                    rec["updated_at"] = dt.datetime.now().isoformat(timespec="seconds")
                    self._save()
                    return {"ok": True, "item": dict(rec)}
        return {"ok": False, "error": t_ui("oc.err_rec_not_found")}

    def delete_outfit_code(self, code: str) -> dict[str, Any]:
        raw_key = str(code or "").strip()
        norm = extract_share_code(raw_key) or raw_key
        with self._lock:
            data = self._load(force=False)
            lst = data["outfit_codes"]
            before = len(lst)
            target = next((r for r in lst if str(r.get("id") or "") == raw_key), None)
            if target is None:
                target = next((r for r in lst if self._match_code_record(r, norm)), None)
            if target is not None:
                target_id = str(target.get("id") or target.get("code") or raw_key)
                data["outfit_codes"] = [r for r in lst if r is not target]
                removed = before - len(data["outfit_codes"])
                self._prune_container_ref("code", target_id)
                self._save()
                return {"ok": True, "removed": removed, "count": len(data["outfit_codes"])}
        return {"ok": False, "error": t_ui("oc.err_rec_not_found"), "count": len(data["outfit_codes"])}

    def duplicate_outfit_code(self, kind: str, rec_id: str) -> dict[str, Any]:
        is_custom = str(kind or "").strip().lower() == "custom"
        key = str(rec_id or "").strip()
        list_key = "custom_outfit_codes" if is_custom else "outfit_codes"
        with self._lock:
            data = self._load(force=False)
            lst = data.setdefault(list_key, [])
            src = next((r for r in lst if str(r.get("id") or "") == key), None)
            if src is None and not is_custom:
                norm = extract_share_code(key) or key
                src = next((r for r in lst if self._match_code_record(r, norm)), None)
            if src is None:
                return {"ok": False, "error": t_ui("oc.err_dup_not_found")}
            now = dt.datetime.now().isoformat(timespec="seconds")
            ts = dt.datetime.now().strftime("%Y%m%d%H%M%S_%f")
            base_code = str(src.get("code") or "").rstrip("#")
            prefix = "custom" if is_custom else "ext"
            new_id = f"{prefix}_{base_code}_{ts}"
            stem_title = str(src.get("title") or src.get("code") or "").strip()
            new_copy_idx = self._next_copy_index(stem_title, lst)
            dup = json.loads(json.dumps(src))
            dup["id"] = new_id
            dup["title"] = stem_title
            dup["copy_index"] = new_copy_idx
            dup["created_at"] = now
            dup["updated_at"] = now
            lst.append(dup)
            self._save()
            return {"ok": True, "item": dict(dup), "count": len(lst)}

    def save_outfit_code_edits(
        self,
        kind: str,
        rec_id: str,
        edits: Any,
        added_slots: Any,
        removed_keys: Any,
    ) -> dict[str, Any]:
        is_custom = str(kind or "").strip().lower() == "custom"
        key = str(rec_id or "").strip()
        list_key = "custom_outfit_codes" if is_custom else "outfit_codes"
        norm_edits = self._normalize_outfit_edits(edits)
        norm_slots = self._normalize_added_slots(added_slots)
        norm_removed = self._normalize_removed_keys(removed_keys)
        with self._lock:
            data = self._load(force=False)
            lst = data.get(list_key, [])
            target = next((r for r in lst if str(r.get("id") or "") == key), None)
            if target is None and not is_custom:
                norm = extract_share_code(key) or key
                target = next((r for r in lst if self._match_code_record(r, norm)), None)
            if target is None:
                return {"ok": False, "error": t_ui("oc.err_rec_not_found")}
            target["edits"] = norm_edits
            target["added_slots"] = norm_slots
            target["removed_keys"] = norm_removed
            target["updated_at"] = dt.datetime.now().isoformat(timespec="seconds")
            self._save()
            return {"ok": True, "item": json.loads(json.dumps(target))}

    @staticmethod
    def _localize_item_name(loc: Any, pid: str, is_mk: bool, item_lang: str, fallback: str, cn_cloth: dict[str, str], cn_mk: dict[str, str]) -> str:
        if not pid:
            return fallback
        cname = (cn_mk if is_mk else cn_cloth).get(pid)
        if cname and str(cname).strip():
            return str(cname).strip()
        if is_mk:
            return loc.makeup_name(pid, item_lang, fallback or pid)
        return loc.item_name(pid, item_lang, fallback or pid)

    def _localize_record_items(self, rec: dict[str, Any], item_lang: str, custom_names: dict[str, dict[str, str]]) -> dict[str, Any]:
        loc = get_item_locale_manager()
        cn_cloth = custom_names.get("cloth") or {}
        cn_mk = custom_names.get("makeup") or {}
        out = dict(rec)
        if isinstance(out.get("preview_items"), list):
            new_prev = []
            for p in out["preview_items"]:
                if not isinstance(p, dict):
                    continue
                np_it = dict(p)
                pid = str(np_it.get("id") or "")
                is_mk = bool(np_it.get("is_makeup"))
                np_it["name"] = self._localize_item_name(loc, pid, is_mk, item_lang, str(np_it.get("name") or pid), cn_cloth, cn_mk)
                new_prev.append(np_it)
            out["preview_items"] = new_prev
        if isinstance(out.get("replacements"), dict):
            new_reps = {}
            for rk, rv in out["replacements"].items():
                if not isinstance(rv, dict):
                    continue
                nr = dict(rv)
                is_mk = str(rk).startswith("m_")
                tid = str(nr.get("target_id") or "")
                sbid = str(nr.get("sub_base_id") or nr.get("sub_id") or "")
                if tid:
                    nr["target_name"] = self._localize_item_name(loc, tid, is_mk, item_lang, str(nr.get("target_name") or tid), cn_cloth, cn_mk)
                if sbid:
                    nr["sub_name"] = self._localize_item_name(loc, sbid, is_mk, item_lang, str(nr.get("sub_name") or sbid), cn_cloth, cn_mk)
                new_reps[rk] = nr
            out["replacements"] = new_reps
        if isinstance(out.get("cloud_items"), list):
            new_ci = []
            for ci in out["cloud_items"]:
                if not isinstance(ci, dict):
                    continue
                nc = dict(ci)
                cid = str(nc.get("id") or "")
                if cid and nc.get("status") != "unknown":
                    nc["name"] = self._localize_item_name(loc, cid, False, item_lang, str(nc.get("name") or cid), cn_cloth, cn_mk)
                if isinstance(nc.get("alternatives"), list):
                    new_alts = []
                    for alt in nc["alternatives"]:
                        if not isinstance(alt, dict):
                            continue
                        na = dict(alt)
                        aid = str(na.get("id") or "")
                        if aid:
                            na["name"] = self._localize_item_name(loc, aid, False, item_lang, str(na.get("name") or aid), cn_cloth, cn_mk)
                        new_alts.append(na)
                    nc["alternatives"] = new_alts
                new_ci.append(nc)
            out["cloud_items"] = new_ci
        return out

    def list_outfit_codes(
        self,
        search: str = "",
        item_lang: str | None = None,
    ) -> dict[str, Any]:
        kw = (search or "").strip().lower()
        with self._lock:
            data = self._load(force=False)
            all_recs = [dict(r) for r in data["outfit_codes"]]
            cn = data.get("custom_names") or {}

        eff_item = normalize_lang_code(item_lang, get_active_ui_lang()) if item_lang else get_active_ui_lang()
        all_recs.sort(key=lambda r: r.get("updated_at") or r.get("created_at") or "", reverse=True)
        total_all = len(all_recs)

        filtered = []
        for rec in all_recs:
            rec = self._localize_record_items(rec, eff_item, cn)
            if kw:
                hay = " ".join(
                    [
                        str(rec.get("code", "")),
                        str(rec.get("title", "")),
                        str(rec.get("note", "")),
                        " ".join(str(p.get("name", "")) for p in rec.get("preview_items", [])),
                    ]
                ).lower()
                if kw not in hay:
                    continue
            filtered.append(rec)

        return {
            "ok": True,
            "total": total_all,
            "filtered_total": len(filtered),
            "items": filtered,
        }

    # -------------------- 自定义搭配码子分区（含手动采纳平替） --------------------
    def save_custom_outfit_code(
        self,
        source_code: str,
        analysis: dict[str, Any],
        replacements: dict[str, dict[str, Any]],
        custom_id: str = "",
        title: str = "",
        note: str = "",
    ) -> dict[str, Any]:
        norm = extract_share_code(source_code) or source_code.strip()
        if not norm:
            raise ValueError(t_ui("oc.err_custom_missing_code"))
        clean_rep: dict[str, dict[str, Any]] = {}
        if isinstance(replacements, dict):
            for k, v in replacements.items():
                if not isinstance(v, dict):
                    continue
                clean_rep[str(k)] = {
                    "target_key": str(k),
                    "target_id": str(v.get("target_id") or ""),
                    "target_name": str(v.get("target_name") or ""),
                    "sub_id": str(v.get("sub_id") or v.get("id_str") or ""),
                    "sub_base_id": str(v.get("sub_base_id") or v.get("base_id") or ""),
                    "sub_name": str(v.get("sub_name") or v.get("name") or ""),
                    "sub_variant_label": str(v.get("sub_variant_label") or v.get("variant_label") or ""),
                    "sub_variant_stamp": str(v.get("sub_variant_stamp") or v.get("variant_stamp") or ""),
                    "sub_thumb_url": str(v.get("sub_thumb_url") or v.get("thumb_url") or ""),
                    "sub_onbody_url": str(v.get("sub_onbody_url") or v.get("onbody_url") or ""),
                    "sub_dye_advice_text": str(v.get("sub_dye_advice_text") or v.get("dye_advice_text") or ""),
                    "match_pct": int(v.get("match_pct") or 0),
                }
        if not clean_rep:
            raise ValueError(t_ui("oc.err_custom_no_subs"))

        now = dt.datetime.now().isoformat(timespec="seconds")
        summary = analysis.get("summary") if isinstance(analysis.get("summary"), dict) else {}
        cloud_items = analysis.get("items") if isinstance(analysis.get("items"), list) else (
            analysis.get("cloud_items") if isinstance(analysis.get("cloud_items"), list) else []
        )
        clothes_items = analysis.get("clothes_items") if isinstance(analysis.get("clothes_items"), list) else []
        makeup_items = analysis.get("makeup_items") if isinstance(analysis.get("makeup_items"), list) else []
        src_items = cloud_items if cloud_items else (clothes_items + makeup_items)

        preview_items = []
        for it in src_items[:8]:
            if not isinstance(it, dict):
                continue
            iid = str(it.get("id") or it.get("id_str") or "")
            key = f"{'m' if it.get('is_makeup') else 'c'}_{iid}"
            rep = clean_rep.get(key) or clean_rep.get(iid)
            if rep:
                preview_items.append(
                    {
                        "id": rep["sub_id"],
                        "name": rep["sub_name"],
                        "thumb_url": rep["sub_thumb_url"],
                        "is_makeup": bool(it.get("is_makeup")),
                        "is_replaced": True,
                    }
                )
            else:
                preview_items.append(
                    {
                        "id": iid,
                        "name": str(it.get("name") or iid),
                        "thumb_url": str(it.get("thumb_url") or (f"/images/clothes/{iid}.webp" if iid else "")),
                        "is_makeup": bool(it.get("is_makeup")),
                        "is_replaced": False,
                    }
                )

        cloth_cnt = summary.get("total")
        if cloth_cnt is None:
            cloth_cnt = summary.get("clothes_count")
        if cloth_cnt is None:
            cloth_cnt = len(cloud_items) if cloud_items else len(clothes_items)

        scope_val = str(analysis.get("scope") or "").strip().lower()
        if scope_val not in ("wardrobe", "total"):
            scope_val = ""

        with self._lock:
            data = self._load(force=False)
            lst = data.setdefault("custom_outfit_codes", [])
            existing_idx = None
            if custom_id:
                existing_idx = next((i for i, r in enumerate(lst) if r.get("id") == custom_id), None)

            base_title, _ = self._strip_legacy_title_suffixes(str(analysis.get("suggested_title") or norm))
            default_title = base_title or norm
            clean_input_title, _ = self._strip_legacy_title_suffixes(title) if title.strip() else ("", 0)

            if existing_idx is not None:
                old = lst[existing_idx]
                rec = {
                    "id": old["id"],
                    "code": norm,
                    "code_server": str(analysis.get("code_server") or old.get("code_server") or ""),
                    "code_cluster": str(analysis.get("code_cluster") or old.get("code_cluster") or ""),
                    "scope": scope_val or str(old.get("scope") or ""),
                    "title": clean_input_title if clean_input_title else (old.get("title") or default_title),
                    "copy_index": int(old.get("copy_index") or 0),
                    "note": note.strip() if note else old.get("note", ""),
                    "created_at": old.get("created_at") or now,
                    "updated_at": now,
                    "cloth_count": int(cloth_cnt or 0),
                    "makeup_count": int(summary.get("makeup_count") if summary.get("makeup_count") is not None else len(makeup_items)),
                    "dyed_count": int(summary.get("dyed_count") or 0),
                    "customized_count": int(summary.get("customized_count") or 0),
                    "replaced_count": len(clean_rep),
                    "replacements": clean_rep,
                    "summary": dict(summary) if summary else (dict(old.get("summary")) if isinstance(old.get("summary"), dict) else {}),
                    "cloud_items": json.loads(json.dumps(cloud_items)) if cloud_items else (old.get("cloud_items") if isinstance(old.get("cloud_items"), list) else []),
                    "preview_items": preview_items or (old.get("preview_items") if isinstance(old.get("preview_items"), list) else []),
                    "edits": old.get("edits") if isinstance(old.get("edits"), dict) else {},
                    "added_slots": old.get("added_slots") if isinstance(old.get("added_slots"), list) else [],
                    "removed_keys": old.get("removed_keys") if isinstance(old.get("removed_keys"), list) else [],
                }
                lst[existing_idx] = rec
                updated = True
            else:
                new_id = f"custom_{norm.rstrip('#')}_{dt.datetime.now().strftime('%Y%m%d%H%M%S')}"
                rec = {
                    "id": new_id,
                    "code": norm,
                    "code_server": str(analysis.get("code_server") or ""),
                    "code_cluster": str(analysis.get("code_cluster") or ""),
                    "scope": scope_val,
                    "title": clean_input_title or default_title,
                    "copy_index": 0,
                    "note": note.strip(),
                    "created_at": now,
                    "updated_at": now,
                    "cloth_count": int(cloth_cnt or 0),
                    "makeup_count": int(summary.get("makeup_count") if summary.get("makeup_count") is not None else len(makeup_items)),
                    "dyed_count": int(summary.get("dyed_count") or 0),
                    "customized_count": int(summary.get("customized_count") or 0),
                    "replaced_count": len(clean_rep),
                    "replacements": clean_rep,
                    "summary": dict(summary) if summary else {},
                    "cloud_items": json.loads(json.dumps(cloud_items)) if cloud_items else [],
                    "preview_items": preview_items,
                    "edits": {},
                    "added_slots": [],
                    "removed_keys": [],
                }
                lst.append(rec)
                updated = False

            self._save()
            return {"ok": True, "updated": updated, "item": dict(rec), "count": len(lst)}

    def update_custom_outfit_code_meta(self, custom_id: str, title: str, note: str) -> dict[str, Any]:
        with self._lock:
            data = self._load(force=False)
            for rec in data.get("custom_outfit_codes", []):
                if rec.get("id") == custom_id:
                    clean_t, _ = self._strip_legacy_title_suffixes(title) if title.strip() else ("", 0)
                    rec["title"] = clean_t or rec.get("title") or str(rec.get("code") or "")
                    rec["note"] = note.strip()
                    rec["updated_at"] = dt.datetime.now().isoformat(timespec="seconds")
                    self._save()
                    return {"ok": True, "item": dict(rec)}
        return {"ok": False, "error": t_ui("oc.err_custom_not_found")}

    def delete_custom_outfit_code(self, custom_id: str) -> dict[str, Any]:
        with self._lock:
            data = self._load(force=False)
            lst = data.get("custom_outfit_codes", [])
            before = len(lst)
            data["custom_outfit_codes"] = [rec for rec in lst if rec.get("id") != custom_id]
            removed = before - len(data["custom_outfit_codes"])
            if removed > 0:
                self._prune_container_ref("custom_code", custom_id)
                self._save()
                return {"ok": True, "removed": removed, "count": len(data["custom_outfit_codes"])}
        return {"ok": False, "error": t_ui("oc.err_custom_not_found"), "count": len(data.get("custom_outfit_codes", []))}

    def list_custom_outfit_codes(
        self,
        search: str = "",
        item_lang: str | None = None,
    ) -> dict[str, Any]:
        kw = (search or "").strip().lower()
        with self._lock:
            data = self._load(force=False)
            all_recs = [dict(r) for r in data.get("custom_outfit_codes", [])]
            cn = data.get("custom_names") or {}

        eff_item = normalize_lang_code(item_lang, get_active_ui_lang()) if item_lang else get_active_ui_lang()
        all_recs.sort(key=lambda r: r.get("updated_at") or r.get("created_at") or "", reverse=True)
        total_all = len(all_recs)

        filtered = []
        for rec in all_recs:
            rec = self._localize_record_items(rec, eff_item, cn)
            if kw:
                rep_names = " ".join(
                    str(v.get("sub_name", "")) + " " + str(v.get("target_name", ""))
                    for v in (rec.get("replacements") or {}).values()
                    if isinstance(v, dict)
                )
                hay = " ".join(
                    [
                        str(rec.get("code", "")),
                        str(rec.get("title", "")),
                        str(rec.get("note", "")),
                        rep_names,
                        " ".join(str(p.get("name", "")) for p in rec.get("preview_items", [])),
                    ]
                ).lower()
                if kw not in hay:
                    continue
            filtered.append(rec)

        return {
            "ok": True,
            "total": total_all,
            "filtered_total": len(filtered),
            "items": filtered,
        }

    # -------------------- 随机搭配子分区 --------------------
    def save_random_outfit(
        self,
        title: str,
        prompt_text: str,
        scope: str,
        items: list[dict[str, Any]],
        parse_info: dict[str, Any] | None = None,
        missing_slots: list[str] | None = None,
        total_fillers: list[dict[str, Any]] | None = None,
        note: str = "",
        rec_id: str = "",
    ) -> dict[str, Any]:
        clean_items = [json.loads(json.dumps(x)) for x in (items or []) if isinstance(x, dict)]
        clean_fillers = [json.loads(json.dumps(x)) for x in (total_fillers or []) if isinstance(x, dict)]
        clean_missing = [str(x).strip() for x in (missing_slots or []) if str(x).strip()]
        clean_parse = json.loads(json.dumps(parse_info)) if isinstance(parse_info, dict) else {}
        if not clean_items and not clean_fillers:
            return {"ok": False, "error": t_ui("ro.err_empty_save")}

        eff_scope = "wardrobe" if str(scope or "").strip().lower() == "wardrobe" else "total"
        eff_prompt = str(prompt_text or "").strip()[:200]
        eff_title = str(title or "").strip()[:80] or eff_prompt[:24] or t_ui("ro.default_title")
        eff_note = str(note or "").strip()[:1000]
        now = dt.datetime.now().isoformat(timespec="seconds")

        preview_items = []
        for it in (clean_items + clean_fillers)[:8]:
            iid = str(it.get("id") or "")
            preview_items.append(
                {
                    "id": iid,
                    "name": str(it.get("name") or iid),
                    "thumb_url": str(it.get("thumb_url") or (f"/images/clothes/{iid}.webp" if iid else "")),
                    "is_filler": bool(it.get("filler")),
                }
            )

        with self._lock:
            data = self._load(force=False)
            lst = data.setdefault("random_outfits", [])
            existing_idx = next((i for i, r in enumerate(lst) if str(r.get("id") or "") == str(rec_id or "").strip()), None) if rec_id else None
            if existing_idx is not None:
                old = lst[existing_idx]
                rec = {
                    "id": old["id"],
                    "title": eff_title,
                    "prompt_text": eff_prompt,
                    "scope": eff_scope,
                    "note": eff_note or str(old.get("note") or ""),
                    "items": clean_items,
                    "total_fillers": clean_fillers,
                    "missing_slots": clean_missing,
                    "parse_info": clean_parse,
                    "preview_items": preview_items,
                    "created_at": old.get("created_at") or now,
                    "updated_at": now,
                }
                lst[existing_idx] = rec
                updated = True
            else:
                new_id = f"rand_{dt.datetime.now().strftime('%Y%m%d%H%M%S_%f')}"
                rec = {
                    "id": new_id,
                    "title": eff_title,
                    "prompt_text": eff_prompt,
                    "scope": eff_scope,
                    "note": eff_note,
                    "items": clean_items,
                    "total_fillers": clean_fillers,
                    "missing_slots": clean_missing,
                    "parse_info": clean_parse,
                    "preview_items": preview_items,
                    "created_at": now,
                    "updated_at": now,
                }
                lst.append(rec)
                updated = False
            self._save()
            return {"ok": True, "updated": updated, "item": json.loads(json.dumps(rec)), "count": len(lst)}

    def get_random_outfit(self, rec_id: str) -> dict[str, Any] | None:
        key = str(rec_id or "").strip()
        if not key:
            return None
        with self._lock:
            data = self._load(force=False)
            for r in data.get("random_outfits", []):
                if str(r.get("id") or "") == key:
                    return json.loads(json.dumps(r))
        return None

    def update_random_outfit_meta(self, rec_id: str, title: str, note: str) -> dict[str, Any]:
        key = str(rec_id or "").strip()
        with self._lock:
            data = self._load(force=False)
            for rec in data.get("random_outfits", []):
                if str(rec.get("id") or "") == key:
                    rec["title"] = str(title or "").strip()[:80] or str(rec.get("prompt_text") or "")[:24] or t_ui("ro.default_title")
                    rec["note"] = str(note or "").strip()[:1000]
                    rec["updated_at"] = dt.datetime.now().isoformat(timespec="seconds")
                    self._save()
                    return {"ok": True, "item": json.loads(json.dumps(rec))}
        return {"ok": False, "error": t_ui("ro.err_not_found")}

    def delete_random_outfit(self, rec_id: str) -> dict[str, Any]:
        key = str(rec_id or "").strip()
        with self._lock:
            data = self._load(force=False)
            lst = data.get("random_outfits", [])
            before = len(lst)
            data["random_outfits"] = [r for r in lst if str(r.get("id") or "") != key]
            removed = before - len(data["random_outfits"])
            if removed > 0:
                self._prune_container_ref("random_outfit", key)
                self._save()
                return {"ok": True, "removed": removed, "count": len(data["random_outfits"])}
        return {"ok": False, "error": t_ui("ro.err_not_found"), "count": len(data.get("random_outfits", []))}

    def list_random_outfits(
        self,
        search: str = "",
        item_lang: str | None = None,
    ) -> dict[str, Any]:
        kw = (search or "").strip().lower()
        with self._lock:
            data = self._load(force=False)
            all_recs = [json.loads(json.dumps(r)) for r in data.get("random_outfits", [])]
            cn = data.get("custom_names") or {}

        eff_item = normalize_lang_code(item_lang, get_active_ui_lang()) if item_lang else get_active_ui_lang()
        loc = get_item_locale_manager()
        cn_cloth = cn.get("cloth") or {}
        cn_mk = cn.get("makeup") or {}

        all_recs.sort(key=lambda r: r.get("updated_at") or r.get("created_at") or "", reverse=True)
        total_all = len(all_recs)
        filtered = []
        for rec in all_recs:
            for list_key in ("items", "total_fillers", "preview_items"):
                arr = rec.get(list_key)
                if isinstance(arr, list):
                    for it in arr:
                        if isinstance(it, dict) and it.get("id"):
                            iid = str(it["id"])
                            it["name"] = self._localize_item_name(loc, iid, False, eff_item, str(it.get("name") or iid), cn_cloth, cn_mk)
                            if list_key != "preview_items" and it.get("slot"):
                                it["slot_label"] = loc.category_name(str(it["slot"]), eff_item)
                            if list_key != "preview_items" and it.get("suit"):
                                it["suit"] = str(it.get("suit") or "")
            if kw:
                hay = " ".join(
                    [
                        str(rec.get("title", "")),
                        str(rec.get("prompt_text", "")),
                        str(rec.get("note", "")),
                        " ".join(str(x.get("name", "")) for x in (rec.get("items") or []) if isinstance(x, dict)),
                        " ".join(str(x.get("name", "")) for x in (rec.get("total_fillers") or []) if isinstance(x, dict)),
                    ]
                ).lower()
                if kw not in hay:
                    continue
            filtered.append(rec)

        return {
            "ok": True,
            "total": total_all,
            "filtered_total": len(filtered),
            "items": filtered,
        }

    # -------------------- 部件自定义命名 / 收藏 / 集装箱 --------------------
    def _prune_container_ref(self, kind: str, item_id: str) -> None:
        k = str(kind or "")
        iid = str(item_id or "")
        for con in self._data.get("containers", []):
            items = con.get("items")
            if isinstance(items, list):
                con["items"] = [it for it in items if not (str(it.get("kind", "")) == k and str(it.get("id", "")) == iid)]

    def get_user_meta(self) -> dict[str, Any]:
        with self._lock:
            data = self._load(force=False)
            cn = data.get("custom_names") or {}
            fv = data.get("favorites") or {}
            return {
                "custom_names": {
                    "cloth": dict(cn.get("cloth") or {}),
                    "makeup": dict(cn.get("makeup") or {}),
                },
                "favorites": {
                    "cloth": list(fv.get("cloth") or []),
                    "makeup": list(fv.get("makeup") or []),
                },
            }

    def set_item_custom_name(self, kind: str, item_id: str, name: str) -> dict[str, Any]:
        k = "makeup" if str(kind).strip().lower() == "makeup" else "cloth"
        iid = str(item_id or "").strip()
        if not iid:
            return {"ok": False, "error": t_ui("oc.err_invalid_item_id")}
        cleaned = str(name or "").strip()[:64]
        with self._lock:
            data = self._load(force=False)
            bucket = data.setdefault("custom_names", {"cloth": {}, "makeup": {}}).setdefault(k, {})
            if cleaned:
                bucket[iid] = cleaned
            else:
                bucket.pop(iid, None)
            self._save()
            return {"ok": True, "kind": k, "id": iid, "custom_name": cleaned}

    def toggle_item_favorite(self, kind: str, item_id: str) -> dict[str, Any]:
        k = "makeup" if str(kind).strip().lower() == "makeup" else "cloth"
        iid = str(item_id or "").strip()
        if not iid:
            return {"ok": False, "error": t_ui("oc.err_invalid_item_id")}
        with self._lock:
            data = self._load(force=False)
            lst = data.setdefault("favorites", {"cloth": [], "makeup": []}).setdefault(k, [])
            if iid in lst:
                lst.remove(iid)
                fav = False
            else:
                lst.append(iid)
                fav = True
            self._save()
            return {"ok": True, "kind": k, "id": iid, "favorited": fav}

    # -------------------- 仓库部件状态副本（自动复制，独立命名） --------------------
    def list_part_states(self) -> list[dict[str, Any]]:
        with self._lock:
            data = self._load(force=False)
            out = [json.loads(json.dumps(ps)) for ps in data.get("part_states", []) if isinstance(ps, dict)]
            out.sort(key=lambda r: r.get("updated_at") or r.get("created_at") or "", reverse=True)
            return out

    def get_part_state(self, state_id: str) -> dict[str, Any] | None:
        sid = str(state_id or "").strip()
        if not sid:
            return None
        with self._lock:
            data = self._load(force=False)
            for ps in data.get("part_states", []):
                if str(ps.get("id") or "") == sid:
                    return json.loads(json.dumps(ps))
        return None

    def create_part_state(
        self,
        cloth_id: str,
        base_display_name: str,
        highlighted_palettes: Any = None,
        custom_params: Any = None,
    ) -> dict[str, Any]:
        cid = str(cloth_id or "").strip()
        if not cid:
            return {"ok": False, "error": t_ui("oc.err_invalid_item_id")}
        raw_base = str(base_display_name or "").strip() or cid
        stem = re.sub(r"（\d+）$", "", raw_base).strip() or raw_base
        hp = self._normalize_highlighted_palettes(highlighted_palettes)
        cp = self._normalize_custom_params(custom_params)
        now = dt.datetime.now().isoformat(timespec="seconds")
        sid = f"pstate_{cid}_{dt.datetime.now().strftime('%Y%m%d%H%M%S_%f')}"
        with self._lock:
            data = self._load(force=False)
            lst = data.setdefault("part_states", [])
            used_names = {str(x.get("display_name") or "") for x in lst}
            n = 1
            while f"{stem}（{n}）" in used_names:
                n += 1
            display_name = f"{stem}（{n}）"
            rec = {
                "id": sid,
                "cloth_id": cid,
                "display_name": display_name,
                "highlighted_palettes": hp,
                "custom_params": cp,
                "created_at": now,
                "updated_at": now,
            }
            lst.append(rec)
            self._save()
            return {"ok": True, "item": json.loads(json.dumps(rec)), "count": len(lst)}

    def rename_part_state(self, state_id: str, name: str) -> dict[str, Any]:
        sid = str(state_id or "").strip()
        cleaned = str(name or "").strip()[:64]
        if not sid or not cleaned:
            return {"ok": False, "error": t_ui("oc.err_empty_name")}
        with self._lock:
            data = self._load(force=False)
            for ps in data.get("part_states", []):
                if str(ps.get("id") or "") == sid:
                    ps["display_name"] = cleaned
                    ps["updated_at"] = dt.datetime.now().isoformat(timespec="seconds")
                    self._save()
                    return {"ok": True, "item": json.loads(json.dumps(ps))}
        return {"ok": False, "error": t_ui("oc.err_pstate_not_found")}

    def delete_part_state(self, state_id: str) -> dict[str, Any]:
        sid = str(state_id or "").strip()
        with self._lock:
            data = self._load(force=False)
            lst = data.get("part_states", [])
            before = len(lst)
            data["part_states"] = [ps for ps in lst if str(ps.get("id") or "") != sid]
            if len(data["part_states"]) < before:
                self._prune_container_ref("part_state", sid)
                self._save()
                return {"ok": True, "removed": before - len(data["part_states"]), "count": len(data["part_states"])}
        return {"ok": False, "error": t_ui("oc.err_pstate_not_found")}

    def list_containers(self) -> list[dict[str, Any]]:
        with self._lock:
            data = self._load(force=False)
            out = []
            for con in data.get("containers", []):
                c = dict(con)
                c["note"] = str(con.get("note") or "")
                c["items"] = [dict(it) for it in (con.get("items") or []) if isinstance(it, dict)]
                out.append(c)
            out.sort(key=lambda r: r.get("updated_at") or r.get("created_at") or "", reverse=True)
            return out

    def update_container_note(self, container_id: str, note: str) -> dict[str, Any]:
        cid = str(container_id or "").strip()
        cleaned = str(note or "")[:5000]
        with self._lock:
            data = self._load(force=False)
            for con in data.get("containers", []):
                if str(con.get("id")) == cid:
                    con["note"] = cleaned
                    con["updated_at"] = dt.datetime.now().isoformat(timespec="seconds")
                    self._save()
                    return {"ok": True, "container": dict(con)}
        return {"ok": False, "error": t_ui("oc.err_box_not_found")}

    def create_container(self, name: str) -> dict[str, Any]:
        cleaned = str(name or "").strip()[:48]
        if not cleaned:
            return {"ok": False, "error": t_ui("oc.err_box_empty_name")}
        now = dt.datetime.now().isoformat(timespec="seconds")
        cid = f"box_{dt.datetime.now().strftime('%Y%m%d%H%M%S_%f')}"
        with self._lock:
            data = self._load(force=False)
            lst = data.setdefault("containers", [])
            rec = {
                "id": cid,
                "name": cleaned,
                "created_at": now,
                "updated_at": now,
                "items": [],
            }
            lst.append(rec)
            self._save()
            return {"ok": True, "container": dict(rec)}

    def rename_container(self, container_id: str, name: str) -> dict[str, Any]:
        cid = str(container_id or "").strip()
        cleaned = str(name or "").strip()[:48]
        if not cleaned:
            return {"ok": False, "error": t_ui("oc.err_box_empty_name")}
        with self._lock:
            data = self._load(force=False)
            for con in data.get("containers", []):
                if str(con.get("id")) == cid:
                    con["name"] = cleaned
                    con["updated_at"] = dt.datetime.now().isoformat(timespec="seconds")
                    self._save()
                    return {"ok": True, "container": dict(con)}
        return {"ok": False, "error": t_ui("oc.err_box_not_found")}

    def delete_container(self, container_id: str) -> dict[str, Any]:
        cid = str(container_id or "").strip()
        with self._lock:
            data = self._load(force=False)
            lst = data.get("containers", [])
            before = len(lst)
            data["containers"] = [c for c in lst if str(c.get("id")) != cid]
            if len(data["containers"]) < before:
                self._save()
                return {"ok": True}
        return {"ok": False, "error": t_ui("oc.err_box_not_found")}

    def add_to_container(self, container_id: str, kind: str, item_id: str) -> dict[str, Any]:
        cid = str(container_id or "").strip()
        k = str(kind or "").strip().lower()
        iid = str(item_id or "").strip()
        if k not in ("code", "custom_code", "random_outfit", "cloth", "makeup", "part_state") or not iid:
            return {"ok": False, "error": t_ui("oc.err_invalid_group_item")}
        with self._lock:
            data = self._load(force=False)
            for con in data.get("containers", []):
                if str(con.get("id")) == cid:
                    items = con.setdefault("items", [])
                    exists = any(str(it.get("kind")) == k and str(it.get("id")) == iid for it in items)
                    if not exists:
                        items.append({"kind": k, "id": iid})
                        con["updated_at"] = dt.datetime.now().isoformat(timespec="seconds")
                        self._save()
                    return {"ok": True, "added": not exists, "container": dict(con)}
        return {"ok": False, "error": t_ui("oc.err_box_not_found")}

    def remove_from_container(self, container_id: str, kind: str, item_id: str) -> dict[str, Any]:
        cid = str(container_id or "").strip()
        k = str(kind or "").strip().lower()
        iid = str(item_id or "").strip()
        with self._lock:
            data = self._load(force=False)
            for con in data.get("containers", []):
                if str(con.get("id")) == cid:
                    items = con.get("items") or []
                    before = len(items)
                    con["items"] = [it for it in items if not (str(it.get("kind")) == k and str(it.get("id")) == iid)]
                    if len(con["items"]) < before:
                        con["updated_at"] = dt.datetime.now().isoformat(timespec="seconds")
                        self._save()
                    return {"ok": True, "removed": before - len(con["items"]), "container": dict(con)}
        return {"ok": False, "error": t_ui("oc.err_box_not_found")}
