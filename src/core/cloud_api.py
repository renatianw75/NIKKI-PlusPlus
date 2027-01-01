"""NIKKI++ cloud API client (zero local algorithm, thin HTTPS client only).

Endpoints are fixed to the production domain. Never auto-switches to backup host.
No API keys are embedded. Errors returned by the server in Chinese prose are passed through verbatim.
"""

from __future__ import annotations

import json
import math
import re
import socket
import time
import urllib.error
import urllib.request
from collections import OrderedDict
from typing import Any

from .i18n import t_ui
from .updater import APP_VERSION

CLOUD_API_BASE = "https://api.120655.xyz"
CLOUD_ALTERNATIVE_URL = f"{CLOUD_API_BASE}/api/alternative"
CLOUD_OUTFIT_URL = f"{CLOUD_API_BASE}/api/outfit"
CLOUD_TIMEOUT_SEC = 15.0
CLOUD_IMG_TIMEOUT_SEC = 8.0
_SAFE_IMG_PATH_RE = re.compile(r"^/(icon|detail)/[A-Za-z0-9_.-]+\.webp$")
_IMG_CACHE: OrderedDict[str, bytes] = OrderedDict()
_IMG_CACHE_MAX = 128


def _parse_retry_after(value: Any, fallback: float | None = None) -> float | None:
    if value is None or value == "":
        return fallback
    try:
        num = float(str(value).strip())
        if math.isfinite(num) and num > 0:
            return round(min(120.0, num), 1)
    except (TypeError, ValueError):
        pass
    return fallback


def _error_result(
    error_kind: str,
    message: str,
    *,
    status_code: int = 0,
    retry_after: float | None = None,
) -> dict[str, Any]:
    out: dict[str, Any] = {
        "ok": False,
        "error_kind": error_kind,
        "error": str(message or "").strip() or t_ui("cloud.err_unknown"),
    }
    if status_code:
        out["status_code"] = int(status_code)
    if retry_after is not None and retry_after > 0:
        out["retry_after"] = float(retry_after)
        out["retry_after_sec"] = max(1, int(math.ceil(float(retry_after))))
    return out


def _post_cloud_json(
    url: str,
    payload: dict[str, Any],
    timeout: float = CLOUD_TIMEOUT_SEC,
) -> dict[str, Any]:
    budget = max(1.0, float(timeout))
    deadline = time.monotonic() + budget
    body_bytes = json.dumps(payload, ensure_ascii=False).encode("utf-8")
    headers = {
        "Content-Type": "application/json; charset=utf-8",
        "X-Nikki-Version": APP_VERSION,
        "User-Agent": f"NIKKI++/{APP_VERSION}",
    }

    openers = (
        urllib.request.build_opener(),
        urllib.request.build_opener(urllib.request.ProxyHandler({})),
    )

    raw_bytes: bytes | None = None
    last_net_exc: Exception | None = None

    for idx, opener in enumerate(openers):
        remaining = deadline - time.monotonic()
        if remaining <= 0.15:
            return _error_result("timeout", t_ui("cloud.err_timeout"))
        req_t0 = time.monotonic()
        req = urllib.request.Request(url, data=body_bytes, headers=headers, method="POST")
        try:
            with opener.open(req, timeout=remaining) as resp:
                raw_bytes = resp.read()
            break
        except urllib.error.HTTPError as exc:
            status = int(getattr(exc, "code", 0) or 0)
            err_body = ""
            try:
                err_body = exc.read().decode("utf-8", errors="replace").strip()
            except Exception:
                err_body = ""
            hdr_ra = None
            try:
                if exc.headers is not None:
                    hdr_ra = exc.headers.get("Retry-After")
            except Exception:
                hdr_ra = None

            parsed_err: dict[str, Any] | None = None
            if err_body:
                try:
                    tmp = json.loads(err_body)
                    if isinstance(tmp, dict):
                        parsed_err = tmp
                except Exception:
                    parsed_err = None

            if status == 429:
                kind = "rate_limit"
                default_ra: float | None = 3.1
            elif status in (502, 503, 504):
                kind = "service_unavailable"
                default_ra = 5.0
            elif 400 <= status < 500:
                kind = "bad_request"
                default_ra = None
            else:
                kind = "server_error"
                default_ra = None

            ra = _parse_retry_after(
                parsed_err.get("retry_after") if parsed_err else None,
                _parse_retry_after(hdr_ra, default_ra),
            )
            server_msg = ""
            if parsed_err and isinstance(parsed_err.get("error"), str):
                server_msg = parsed_err["error"].strip()
            if server_msg:
                return _error_result(kind, server_msg, status_code=status, retry_after=ra)
            if not err_body:
                return _error_result(
                    kind,
                    t_ui("cloud.err_server_empty", code=status),
                    status_code=status,
                    retry_after=ra,
                )
            return _error_result(
                kind,
                t_ui("cloud.err_server_invalid", code=status),
                status_code=status,
                retry_after=ra,
            )
        except (TimeoutError, socket.timeout):
            return _error_result("timeout", t_ui("cloud.err_timeout"))
        except (urllib.error.URLError, OSError) as exc:
            last_net_exc = exc
            reason = getattr(exc, "reason", None)
            if isinstance(reason, (TimeoutError, socket.timeout)):
                return _error_result("timeout", t_ui("cloud.err_timeout"))
            elapsed = time.monotonic() - req_t0
            if idx == 0 and elapsed < 2.0 and (deadline - time.monotonic()) > 1.5:
                continue
            break
        except Exception:
            return _error_result("server_error", t_ui("cloud.err_unknown"))

    if raw_bytes is None:
        if last_net_exc is not None:
            return _error_result("network", t_ui("cloud.err_offline"))
        return _error_result("timeout", t_ui("cloud.err_timeout"))

    text = raw_bytes.decode("utf-8", errors="replace").strip()
    if not text:
        return _error_result("invalid_response", t_ui("cloud.err_empty_response"), status_code=200)

    try:
        parsed = json.loads(text)
    except Exception:
        return _error_result("invalid_response", t_ui("cloud.err_invalid_response"), status_code=200)

    if not isinstance(parsed, dict):
        return _error_result("invalid_response", t_ui("cloud.err_invalid_response"), status_code=200)

    ok_val = parsed.get("ok")
    if ok_val is False:
        msg = parsed.get("error")
        msg_str = msg.strip() if isinstance(msg, str) and msg.strip() else t_ui("cloud.err_unknown")
        ra = _parse_retry_after(parsed.get("retry_after"), None)
        kind = "rate_limit" if ra is not None else "api_error"
        return _error_result(kind, msg_str, status_code=200, retry_after=ra)
    if ok_val is not True:
        return _error_result("invalid_response", t_ui("cloud.err_invalid_response"), status_code=200)

    return parsed


_ALT_WEIGHT_KEYS = ("tag", "coord", "official_tags", "rarity")
_MAKEUP_WEIGHT_KEYS = ("color", "shape", "texture", "meta")


def _normalize_ratio_weights(raw: Any, keys: tuple[str, ...]) -> dict[str, float] | None:
    if not isinstance(raw, dict):
        return None
    vals: dict[str, float] = {}
    total = 0.0
    for k in keys:
        v_raw = raw.get(k)
        if v_raw is None or v_raw == "":
            vals[k] = 0.0
            continue
        try:
            num = float(v_raw)
        except (TypeError, ValueError):
            vals[k] = 0.0
            continue
        if not math.isfinite(num) or num < 0:
            vals[k] = 0.0
            continue
        vals[k] = num
        total += num
    if total <= 0.0:
        return None
    return {k: round(vals[k] / total, 4) for k in keys}


def _normalize_outfit_weights(raw: Any) -> dict[str, float] | None:
    if not isinstance(raw, dict):
        return None
    out: dict[str, float] = {}
    has_pos = False
    for k in ("tag", "coord"):
        v_raw = raw.get(k)
        if v_raw is None or v_raw == "":
            out[k] = 0.0
            continue
        try:
            num = float(v_raw)
        except (TypeError, ValueError):
            out[k] = 0.0
            continue
        if not math.isfinite(num) or num < 0:
            out[k] = 0.0
            continue
        clamped = round(min(3.0, num), 3)
        out[k] = clamped
        if clamped > 0.0:
            has_pos = True
    return out if has_pos else None


def request_alternative(
    scope: str,
    code: str = "",
    outfit_ids: list[str] | None = None,
    wardrobe_ids: list[str] | None = None,
    top_n: int = 10,
    makeup_top_n: int | None = None,
    weights: dict[str, float] | None = None,
    makeup_weights: dict[str, float] | None = None,
    timeout: float = CLOUD_TIMEOUT_SEC,
) -> dict[str, Any]:
    eff_scope = str(scope or "").strip().lower()
    if eff_scope not in ("wardrobe", "total"):
        return _error_result("bad_request", t_ui("cloud.err_invalid_scope"))

    try:
        eff_top_n = max(1, min(36, int(top_n)))
    except (TypeError, ValueError):
        eff_top_n = 10

    clean_code = str(code or "").strip()
    clean_ids = [str(x).strip() for x in (outfit_ids or []) if str(x).strip()]
    if not clean_code and not clean_ids:
        return _error_result("bad_request", t_ui("cloud.err_need_code"))

    payload: dict[str, Any] = {
        "scope": eff_scope,
        "top_n": eff_top_n,
    }
    if makeup_top_n is not None:
        try:
            payload["makeup_top_n"] = max(1, min(7, int(makeup_top_n)))
        except (TypeError, ValueError):
            payload["makeup_top_n"] = 3
    norm_w = _normalize_ratio_weights(weights, _ALT_WEIGHT_KEYS)
    if norm_w is not None:
        payload["weights"] = norm_w
    norm_mw = _normalize_ratio_weights(makeup_weights, _MAKEUP_WEIGHT_KEYS)
    if norm_mw is not None:
        payload["makeup_weights"] = norm_mw
    if clean_code:
        payload["code"] = clean_code
    else:
        payload["outfit_ids"] = clean_ids

    if eff_scope == "wardrobe":
        clean_w = [str(x).strip() for x in (wardrobe_ids or []) if str(x).strip()]
        if not clean_w:
            return _error_result("missing_wardrobe", t_ui("cloud.err_need_wardrobe"))
        payload["wardrobe_ids"] = clean_w

    res = _post_cloud_json(CLOUD_ALTERNATIVE_URL, payload, timeout=timeout)
    if not res.get("ok"):
        return res

    items = res.get("items")
    if not isinstance(items, list):
        return _error_result("invalid_response", t_ui("cloud.err_invalid_response"), status_code=200)

    summary = res.get("summary") if isinstance(res.get("summary"), dict) else {}
    warnings = [str(w) for w in (res.get("warnings") if isinstance(res.get("warnings"), list) else []) if str(w).strip()]
    source_str = str(res.get("source") or ("code" if clean_code else "outfit_ids"))
    code_server = str(res.get("code_server") or "").strip().lower()
    if not code_server and source_str.startswith("code:"):
        cand_srv = source_str.split(":", 1)[1].strip().lower()
        if cand_srv in ("cn", "asia", "na", "eu"):
            code_server = cand_srv
    return {
        "ok": True,
        "kind": "alternative",
        "scope": eff_scope,
        "ms": int(res.get("ms") or 0),
        "catalog_version": str(res.get("catalog_version") or ""),
        "source": source_str,
        "code_server": code_server,
        "summary": summary,
        "items": [it for it in items if isinstance(it, dict)],
        "warnings": warnings,
        "note": str(res.get("note") or ""),
    }


def request_outfit(
    text: str,
    scope: str,
    uid: str,
    wardrobe_ids: list[str] | None = None,
    seed: int | None = None,
    exclude_ids: list[str] | None = None,
    weights: dict[str, float] | None = None,
    timeout: float = CLOUD_TIMEOUT_SEC,
) -> dict[str, Any]:
    eff_text = str(text or "").strip()
    if not eff_text:
        return _error_result("bad_request", t_ui("cloud.err_need_prompt"))
    if len(eff_text) > 200:
        return _error_result("bad_request", t_ui("cloud.err_prompt_too_long"))

    eff_scope = str(scope or "").strip().lower()
    if eff_scope not in ("wardrobe", "total"):
        return _error_result("bad_request", t_ui("cloud.err_invalid_scope"))

    eff_uid = str(uid or "").strip()
    if not eff_uid:
        return _error_result("bad_request", t_ui("cloud.err_missing_uid"))

    payload: dict[str, Any] = {
        "text": eff_text,
        "scope": eff_scope,
        "uid": eff_uid,
    }
    norm_ow = _normalize_outfit_weights(weights)
    if norm_ow is not None:
        payload["weights"] = norm_ow
    if seed is not None:
        try:
            payload["seed"] = int(seed)
        except (TypeError, ValueError):
            pass
    if exclude_ids:
        clean_ex = [str(x).strip() for x in exclude_ids if str(x).strip()]
        if clean_ex:
            payload["exclude_ids"] = clean_ex

    if eff_scope == "wardrobe":
        clean_w = [str(x).strip() for x in (wardrobe_ids or []) if str(x).strip()]
        if not clean_w:
            return _error_result("missing_wardrobe", t_ui("cloud.err_need_wardrobe"))
        payload["wardrobe_ids"] = clean_w

    res = _post_cloud_json(CLOUD_OUTFIT_URL, payload, timeout=timeout)
    if not res.get("ok"):
        return res

    outfit = res.get("outfit")
    if not isinstance(outfit, list):
        return _error_result("invalid_response", t_ui("cloud.err_invalid_response"), status_code=200)

    raw_pools = res.get("pools")
    pools: dict[str, list[dict[str, Any]]] = {}
    if isinstance(raw_pools, dict):
        for slot_k, slot_v in raw_pools.items():
            if isinstance(slot_v, list):
                pools[str(slot_k)] = [x for x in slot_v if isinstance(x, dict)]

    raw_missing = res.get("missing_slots")
    missing_slots = [str(s) for s in (raw_missing if isinstance(raw_missing, list) else []) if str(s).strip()]

    raw_fillers = res.get("total_fillers")
    total_fillers = [x for x in (raw_fillers if isinstance(raw_fillers, list) else []) if isinstance(x, dict)]

    parse_info = res.get("parse") if isinstance(res.get("parse"), dict) else {}
    warnings = [str(w) for w in (res.get("warnings") if isinstance(res.get("warnings"), list) else []) if str(w).strip()]

    return {
        "ok": True,
        "kind": "outfit",
        "scope": eff_scope,
        "ms": int(res.get("ms") or 0),
        "catalog_version": str(res.get("catalog_version") or ""),
        "seed": res.get("seed"),
        "parse": parse_info,
        "outfit": [x for x in outfit if isinstance(x, dict)],
        "missing_slots": missing_slots,
        "total_fillers": total_fillers,
        "pools": pools,
        "warnings": warnings,
    }


def fetch_cloud_fallback_image(rel_path: str, timeout: float = CLOUD_IMG_TIMEOUT_SEC) -> tuple[bytes, str] | None:
    """Fetch fallback icon/detail image from cloud API when missing in local images.pak."""
    p = str(rel_path or "").strip()
    if not p.startswith("/"):
        p = "/" + p
    if ".." in p or "\\" in p or not _SAFE_IMG_PATH_RE.fullmatch(p):
        return None
    cached = _IMG_CACHE.get(p)
    if cached is not None:
        _IMG_CACHE.move_to_end(p)
        return cached, "image/webp"

    url = f"{CLOUD_API_BASE}{p}"
    req = urllib.request.Request(
        url,
        headers={
            "User-Agent": f"NIKKI++/{APP_VERSION}",
            "X-Nikki-Version": APP_VERSION,
        },
        method="GET",
    )
    openers = (
        urllib.request.build_opener(),
        urllib.request.build_opener(urllib.request.ProxyHandler({})),
    )
    for opener in openers:
        try:
            with opener.open(req, timeout=timeout) as resp:
                data = resp.read()
                if data and len(data) <= 4 * 1024 * 1024:
                    _IMG_CACHE[p] = data
                    while len(_IMG_CACHE) > _IMG_CACHE_MAX:
                        _IMG_CACHE.popitem(last=False)
                    return data, "image/webp"
        except Exception:
            continue
    return None
