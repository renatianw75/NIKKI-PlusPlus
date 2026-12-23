from __future__ import annotations

import concurrent.futures
import datetime as dt
import json
import math
import re
import threading
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path
from typing import Any

from .accounts import get_account_paths, get_active_account_region, region_to_cluster
from .gallery import TIER_RULES, format_rarity, format_tags, is_tier_unlocked
from .i18n import get_active_ui_lang, get_item_locale_manager, normalize_lang_code, t_ui, ui_text
from .image_pack import has_image
from .paths import (
    ICON_INDEX_JSON,
    IMAGES_CLOTHES_DIR,
    IMAGES_MAKEUPS_DIR,
    OUTFIT_CODE_CACHE_DIR,
    PALETTES_JSON,
    WAREHOUSE_JSON,
)

SHARE_CODE_ALPHABET = "qT9aL4sXhR7wKdN2gFjZP5zYm8bEv1W0xU3oIc6tOrJukGpSfViHnDlBQMeyCA"
UPSTREAM_ENDPOINTS: tuple[tuple[str, str], ...] = (
    ("cn", "https://x6cn-clothdiydata.nuanpaper.com/default/"),
    ("asia", "https://x6en-jp-clothdiydata.infoldgames.com/default/"),
    ("na", "https://x6en-vga-clothdiydata.infoldgames.com/default/"),
    ("eu", "https://x6en-ffm-clothdiydata.infoldgames.com/default/"),
)
UPSTREAM_BASE_URL = UPSTREAM_ENDPOINTS[0][1]
SHARE_CODE_IN_TEXT_RE = re.compile(r"[A-Za-z0-9]{11}#")
SHARE_CODE_FULL_RE = re.compile(r"^[A-Za-z0-9]{11}#$")
SHARE_CODE_BARE_RE = re.compile(r"^[A-Za-z0-9]{11}$")
URL_IN_TEXT_RE = re.compile(r"https?://[^\s<>\"']+")
_NATIVE_TOKEN_RE = re.compile(r'"(?:\\.|[^"\\])*"|\[:|[{}\[\]]|-?\d+\s*:')

# 服装大类标签映射
CLOTH_TYPE_LABELS: dict[int, str] = {
    10: "发型",
    90: "连衣裙",
    20: "外套",
    30: "上衣",
    41: "下装",
    50: "袜子",
    60: "鞋子",
    71: "发饰",
    72: "帽子",
    73: "耳饰",
    74: "颈饰",
    75: "腕饰",
    76: "项圈",
    77: "手套",
    78: "手持物",
    79: "肤绘",
    80: "全妆",
    81: "底妆",
    82: "眉妆",
    83: "睫毛",
    84: "美瞳",
    85: "唇妆",
    86: "肤色",
    89: "幻形饰物",
    92: "面饰",
    93: "胸饰",
    94: "挂饰",
    95: "背饰",
    96: "戒指",
    97: "臂饰",
}

ITEM_ID_CATEGORY_TYPES: dict[int, int] = {
    10: 10,
    20: 20,
    30: 30,
    41: 41,
    50: 50,
    60: 60,
    71: 71,
    72: 72,
    73: 73,
    74: 74,
    75: 75,
    76: 76,
    77: 77,
    78: 78,
    79: 79,
    80: 80,
    81: 81,
    82: 82,
    83: 83,
    84: 84,
    85: 85,
    86: 86,
    89: 89,
    90: 90,
    92: 92,
    93: 93,
    94: 94,
    95: 95,
    96: 96,
    97: 97,
    98: 76,
}

# 默认素体/素颜占位 ID（未入图鉴的纯默认底模）
DEFAULT_BODY_PLACEHOLDER_IDS: set[int] = {
    1020300042,
    1020410042,
    1020600042,
    1020810042,
    1020820042,
    1020830042,
    1020840042,
    1020850042,
}

CLOTH_DISPLAY_ORDER = [
    10, 90, 20, 30, 41, 50, 60,
    71, 72, 73, 74, 76, 75, 77,
    92, 93, 94, 95, 96, 97, 78, 79, 89,
]
CLOTH_ORDER_MAP = {ct: idx for idx, ct in enumerate(CLOTH_DISPLAY_ORDER)}
MAKEUP_DISPLAY_ORDER = [81, 82, 83, 84, 85, 80]
MAKEUP_ORDER_MAP = {ct: idx for idx, ct in enumerate(MAKEUP_DISPLAY_ORDER)}

PALETTE_NAMES_FALLBACK: dict[int, str] = {
    1: "围兜暖毛球",
    2: "星夜时光树",
    3: "星光果之梦",
    4: "眼影鱼碎闪",
    5: "春日满满星",
    6: "飞球果飘飘",
    7: "崖上的壁灯",
    8: "风铃子腹语",
    9: "风絮草飘飞时",
    10: "雨夜路灯花",
    11: "耳坠萤未眠",
    12: "碧波裙摆湖",
    13: "星荧草来信",
    14: "丝巾蛾魅影",
    15: "花伞藤萝之雨",
    16: "兔耳草嫩蕊",
    17: "裙撑萤之歌",
    18: "名流鸦盛宴",
    19: "绒绒衬衫毛团",
}

VARIANT_LABELS = {
    "base": "原色",
    "glow_up": "焕新",
    "evolution_1": "1进",
    "evolution_2": "2进",
    "evolution_3": "满进",
}

VARIANT_SHORT_STAMPS = {
    "base": "",
    "glow_up": "焕",
    "evolution_1": "1进",
    "evolution_2": "2进",
    "evolution_3": "满进",
}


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


def decode_share_code_id(code: str) -> str:
    """将搭配码通过自定义 Base62 字母表解码为 OSS 对象 ID。"""
    if not SHARE_CODE_FULL_RE.fullmatch(code):
        raise ValueError(t_ui("oc.err_invalid_format", code=code))

    obj_id = 0
    for ch in code[1:-1]:
        digit = SHARE_CODE_ALPHABET.find(ch)
        if digit < 0:
            raise ValueError(t_ui("oc.err_illegal_char", ch=ch))
        obj_id = obj_id * 62 + digit
    return str(obj_id)


def parse_native_outfit_payload(text: str) -> Any:
    """将官方 OSS 返回的非标准 [:key:value] 映射转换为标准 JSON 并解析。"""
    stack: list[str] = []

    def _replace(match: re.Match[str]) -> str:
        token = match.group(0)
        if token.startswith('"'):
            return token
        if token in ("[:", "[", "{"):
            stack.append(token)
            return "{" if token == "[:" else token
        if token in ("]", "}"):
            if not stack:
                raise ValueError(t_ui("oc.err_bracket_extra"))
            opening = stack.pop()
            if token == "]" and opening in ("[", "[:"):
                return "}" if opening == "[:" else "]"
            if token == "}" and opening == "{":
                return "}"
            raise ValueError(t_ui("oc.err_bracket_mismatch", opening=opening, token=token))
        if stack and stack[-1] == "[:":
            return f'"{token[:-1].strip()}":'
        return token

    converted = _NATIVE_TOKEN_RE.sub(_replace, text)
    if stack:
        raise ValueError(t_ui("oc.err_bracket_unclosed"))
    try:
        return json.loads(converted)
    except json.JSONDecodeError as exc:
        raise ValueError(t_ui("oc.err_json_parse", err=exc)) from exc


def _open_url_smart(req: urllib.request.Request, timeout: float = 8.0) -> bytes:
    """直连优先 + 系统代理兜底双路请求，避免开梯子拦截国内 OSS，同时兼容海外/代理环境。"""
    direct_opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
    proxy_opener = urllib.request.build_opener()
    last_exc: Exception | None = None
    for opener in (direct_opener, proxy_opener):
        try:
            with opener.open(req, timeout=timeout) as resp:
                return resp.read()
        except urllib.error.HTTPError as exc:
            if exc.code in (400, 404):
                raise
            last_exc = exc
        except (urllib.error.URLError, TimeoutError, OSError) as exc:
            last_exc = exc
    if last_exc is not None:
        raise last_exc
    raise RuntimeError(t_ui("oc.err_network"))


def _find_cached_outfit_file(cache_dir: Path | None, code: str) -> tuple[Path | None, str]:
    if cache_dir is None:
        return None, "cn"
    for srv, _ in UPSTREAM_ENDPOINTS:
        cand = cache_dir / f"{srv}_{code}.json"
        if cand.is_file():
            return cand, srv
    legacy = cache_dir / f"{code}.json"
    if legacy.is_file():
        return legacy, "cn"
    return None, "cn"


def fetch_outfit_payload(
    code: str,
    cache_dir: Path | None = OUTFIT_CODE_CACHE_DIR,
    force_refresh: bool = False,
    timeout: float = 10.0,
) -> tuple[str, str, Any, bool, str]:
    """根据搭配码并发竞速拉取官方 4 区服 OSS 数据（带本地缓存），返回 (obj_id, raw_text, parsed_data, from_cache, code_server)。"""
    obj_id = decode_share_code_id(code)

    if not force_refresh:
        cached_path, cached_srv = _find_cached_outfit_file(cache_dir, code)
        if cached_path is not None:
            try:
                raw_text = cached_path.read_text(encoding="utf-8")
                parsed = parse_native_outfit_payload(raw_text)
                return obj_id, raw_text, parsed, True, cached_srv
            except Exception:
                pass

    headers = {
        "User-Agent": (
            "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
            "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36"
        )
    }

    def _probe_endpoint(srv: str, base_url: str) -> tuple[str, str, Any]:
        url = f"{base_url}{obj_id}.json"
        req = urllib.request.Request(url, headers=headers, method="GET")
        raw_bytes = _open_url_smart(req, timeout=timeout)
        raw_text = raw_bytes.decode("utf-8")
        parsed = parse_native_outfit_payload(raw_text)
        return srv, raw_text, parsed

    winner: tuple[str, str, Any] | None = None
    errors: list[str] = []
    ex = concurrent.futures.ThreadPoolExecutor(max_workers=len(UPSTREAM_ENDPOINTS))
    try:
        fut_map = {
            ex.submit(_probe_endpoint, srv, base_url): srv
            for srv, base_url in UPSTREAM_ENDPOINTS
        }
        for fut in concurrent.futures.as_completed(fut_map):
            srv = fut_map[fut]
            try:
                winner = fut.result()
                break
            except urllib.error.HTTPError as exc:
                errors.append(f"{srv}:HTTP {exc.code}")
            except Exception as exc:
                errors.append(f"{srv}:{type(exc).__name__}")
    finally:
        ex.shutdown(wait=False, cancel_futures=True)

    if winner is None:
        detail = " / ".join(errors) if errors else "HTTP 404"
        raise RuntimeError(t_ui("oc.err_not_found_cloud", code=code, detail=detail))

    code_server, raw_text, parsed = winner

    if cache_dir is not None:
        target_cache = cache_dir / f"{code_server}_{code}.json"
        try:
            target_cache.parent.mkdir(parents=True, exist_ok=True)
            tmp = target_cache.with_suffix(".tmp")
            tmp.write_text(raw_text, encoding="utf-8")
            tmp.replace(target_cache)
            _enforce_cache_size_limit(target_cache.parent, keep_file=target_cache)
        except OSError:
            pass

    return obj_id, raw_text, parsed, False, code_server


def _enforce_cache_size_limit(
    cache_dir: Path,
    max_bytes: int = 16 * 1024 * 1024,
    keep_file: Path | None = None,
) -> int:
    """当搭配码缓存目录超过阈值（默认 16 MB）时，按修改时间从旧到新自动清理最古早的缓存文件。"""
    if not cache_dir.is_dir():
        return 0
    keep_resolved = keep_file.resolve() if keep_file is not None else None
    entries: list[tuple[float, int, Path]] = []
    total = 0
    for fp in cache_dir.glob("*.json"):
        try:
            st = fp.stat()
            entries.append((st.st_mtime, st.st_size, fp))
            total += st.st_size
        except OSError:
            continue
    if total <= max_bytes:
        return 0
    entries.sort(key=lambda x: x[0])
    removed = 0
    for _mt, sz, fp in entries:
        if total <= max_bytes:
            break
        if keep_resolved is not None:
            try:
                if fp.resolve() == keep_resolved:
                    continue
            except OSError:
                pass
        try:
            fp.unlink()
            total -= sz
            removed += 1
        except OSError:
            pass
    return removed


def infer_cloth_type_from_item_id(item_id: int) -> int | None:
    """按官方部件 ID 规则反推部位枚举。"""
    if item_id <= 0:
        return None
    series = item_id // 10_000_000
    if series not in (102, 202):
        return None
    if item_id == 1020790033:
        return 96
    cat = (item_id // 10_000) % 100
    return ITEM_ID_CATEGORY_TYPES.get(cat)


def _infer_variant_from_id(item_id: int) -> tuple[str, int, str]:
    """当 icon_index 未收录时，按第 4 位数字推导形态与基准 ID。"""
    s = str(item_id)
    base_id = str((item_id // 10_000_000) * 10_000_000 + (item_id % 1_000_000))
    if len(s) != 10 or s[:3] not in ("102", "202"):
        return "base", 0, str(item_id)
    d = s[3]
    if d in ("2", "6", "7", "8"):
        return "glow_up", 0, base_id
    if d == "3":
        return "evolution_1", 1, base_id
    if d == "4":
        return "evolution_2", 2, base_id
    if d == "5":
        return "evolution_3", 3, base_id
    return "base", 0, str(item_id)


def linear_rgb_to_hex(val: Any) -> str | None:
    """将常见 Linear/sRGB 浮点或 0~255 字典/列表转换为 #rrggbb。"""
    nums: list[float] | None = None
    if isinstance(val, (list, tuple)) and len(val) >= 3:
        if all(isinstance(x, (int, float)) for x in val[:3]):
            nums = [float(x) for x in val[:3]]
    elif isinstance(val, dict):
        lower = {str(k).lower(): v for k, v in val.items()}
        if all(k in lower for k in ("r", "g", "b")):
            try:
                nums = [float(lower["r"]), float(lower["g"]), float(lower["b"])]
            except (TypeError, ValueError):
                nums = None

    if not nums:
        return None

    if max(nums) > 1.0:
        rgb = [max(0, min(255, round(c))) for c in nums]
    else:
        rgb = []
        for c in nums:
            clamped = max(0.0, min(1.0, c))
            srgb = 12.92 * clamped if clamped <= 0.0031308 else 1.055 * (clamped ** (1.0 / 2.4)) - 0.055
            rgb.append(max(0, min(255, round(srgb * 255))))
    return f"#{rgb[0]:02x}{rgb[1]:02x}{rgb[2]:02x}"


def grid_id_to_palette(grid_id: int) -> tuple[int, int | None]:
    """将官方 ColorGridID（1..152 或负数拉条）映射为 (palette_id, slot 1..8)。"""
    if grid_id > 0:
        return (grid_id - 1) // 8 + 1, (grid_id - 1) % 8 + 1
    return -1, None


def _extract_content_root(data: Any) -> dict[str, Any]:
    if not isinstance(data, dict):
        return {}
    content = data.get("Content")
    if isinstance(content, dict) and isinstance(content.get("Content"), dict):
        return content["Content"]
    if isinstance(content, dict):
        return content
    return data


def _extract_wearing_ids(data: Any, root: dict[str, Any]) -> list[int]:
    for cand in (root.get("wearingClothes"), data.get("wearingClothes") if isinstance(data, dict) else None):
        if isinstance(cand, list):
            ids = [int(x) for x in cand if isinstance(x, (int, str)) and str(x).isdigit()]
            if ids:
                return ids

    clothes = root.get("clothes") or (data.get("clothes") if isinstance(data, dict) else None)
    if isinstance(clothes, list):
        ids = []
        for entry in clothes:
            if isinstance(entry, dict):
                cloth_obj = entry.get("cloth") if isinstance(entry.get("cloth"), dict) else entry
                cid = cloth_obj.get("id") or cloth_obj.get("itemId")
                if isinstance(cid, (int, str)) and str(cid).isdigit():
                    ids.append(int(cid))
        return ids
    return []


def _extract_raw_dyes(data: Any, root: dict[str, Any]) -> tuple[dict[int, list[dict[str, Any]]], dict[int, bool], dict[int, list[str]]]:
    """
    从官方原生 wearingDIYInfos 或历史 clothes[].diy 中提取每个部件的原始染色列表、
    特效染标记与补充参数说明。
    """
    dyes_by_item: dict[int, list[dict[str, Any]]] = {}
    special_by_item: dict[int, bool] = {}
    notes_by_item: dict[int, list[str]] = {}

    def _add_note(iid: int, note: str) -> None:
        arr = notes_by_item.setdefault(iid, [])
        if note and note not in arr:
            arr.append(note)

    # 1. 原生结构：wearingDIYInfos
    diy_infos = root.get("wearingDIYInfos")
    if isinstance(diy_infos, list):
        by_item_raw: dict[int, list[dict[str, Any]]] = {}
        for rec in diy_infos:
            if not isinstance(rec, dict):
                continue
            cid = rec.get("TargetClothID")
            if isinstance(cid, (int, str)) and str(cid).isdigit():
                by_item_raw.setdefault(int(cid), []).append(rec)

        for item_id, recs in by_item_raw.items():
            max_primary = max(
                (int(r.get("TargetGroupID", 0) or 0) for r in recs if int(r.get("FeatureTag", 0) or 0) == 1),
                default=0,
            )
            for rec in recs:
                ftag = int(rec.get("FeatureTag", 0) or 0)
                tgroup = int(rec.get("TargetGroupID", 1) or 1)
                core = rec.get("CoreData") if isinstance(rec.get("CoreData"), dict) else {}

                if ftag == 1:
                    area_num = tgroup
                    _append_core_color_entry(dyes_by_item, item_id, area_num, ftag, core, "")
                elif ftag == 3:
                    area_num = max_primary + tgroup
                    _append_core_color_entry(dyes_by_item, item_id, area_num, ftag, core, "")
                elif ftag == 6:
                    # 发型染色：区分主发色与真实双色渐变
                    grid0 = core.get("ColorGridID0")
                    tc0 = core.get("TargetColor0")
                    if (isinstance(grid0, int) and grid0 != 0) or isinstance(tc0, dict):
                        pid, slot = grid_id_to_palette(int(grid0)) if isinstance(grid0, int) and grid0 != 0 else (-1, None)
                        hex_c = linear_rgb_to_hex(tc0) or ""
                        dyes_by_item.setdefault(item_id, []).append(
                            {
                                "area_num": tgroup,
                                "feature_tag": ftag,
                                "palette_id": pid,
                                "slot": slot,
                                "hex": hex_c,
                                "role": "主发色",
                            }
                        )
                    grid1 = core.get("ColorGridID1")
                    tc1 = core.get("TargetColor1")
                    hair_mode = core.get("HairColorMode")
                    has_second_color = (
                        (isinstance(grid1, int) and grid1 > 0)
                        or (isinstance(tc1, dict) and linear_rgb_to_hex(tc1) is not None)
                        or (isinstance(hair_mode, int) and hair_mode in (2, 3))
                    )
                    if has_second_color:
                        pid1, slot1 = grid_id_to_palette(int(grid1)) if isinstance(grid1, int) and grid1 != 0 else (-1, None)
                        hex_c1 = linear_rgb_to_hex(tc1) or ""
                        dyes_by_item.setdefault(item_id, []).append(
                            {
                                "area_num": tgroup,
                                "feature_tag": ftag,
                                "palette_id": pid1,
                                "slot": slot1,
                                "hex": hex_c1,
                                "role": "渐变副色",
                            }
                        )
                    if isinstance(hair_mode, int) and hair_mode > 1:
                        _add_note(item_id, "双色渐变/挑染模式")
                    rough = core.get("RoughnessOffset")
                    if isinstance(rough, (int, float)) and abs(float(rough)) > 1e-4:
                        _add_note(item_id, f"发丝光泽偏移 {float(rough):+.2f}")
                elif ftag == 7:
                    special_by_item[item_id] = True
                    added = _append_core_color_entry(dyes_by_item, item_id, tgroup, ftag, core, "特效调色")
                    if not added:
                        _add_note(item_id, t_ui("oc.dye_special_effect"))
                else:
                    _append_core_color_entry(dyes_by_item, item_id, tgroup, ftag, core, f"扩展区{ftag}")
                    tex_id = core.get("TextureID") or core.get("texture_id")
                    if tex_id is not None and str(tex_id) != "0":
                        _add_note(item_id, f"织纹图案 #{tex_id}")
                    tiling = core.get("Tiling") or core.get("tiling")
                    if isinstance(tiling, (int, float)) and abs(float(tiling) - 1.0) > 1e-3:
                        _add_note(item_id, f"图案缩放 {float(tiling):.2f}")
                    rough = core.get("RoughnessOffset")
                    if isinstance(rough, (int, float)) and abs(float(rough)) > 1e-4:
                        _add_note(item_id, f"光泽偏移 {float(rough):+.2f}")

    # 2. 兼容历史 clothes[].diy 格式
    clothes_list = root.get("clothes") or (data.get("clothes") if isinstance(data, dict) else None)
    if isinstance(clothes_list, list):
        for entry in clothes_list:
            if not isinstance(entry, dict):
                continue
            cloth_obj = entry.get("cloth") if isinstance(entry.get("cloth"), dict) else entry
            cid = cloth_obj.get("id") or cloth_obj.get("itemId")
            if not (isinstance(cid, (int, str)) and str(cid).isdigit()):
                continue
            item_id = int(cid)
            diy = entry.get("diy")
            if not isinstance(diy, dict):
                continue
            if diy.get("special_effect") or diy.get("specialEffect"):
                special_by_item[item_id] = True
                _add_note(item_id, t_ui("oc.dye_special_effect"))
            raw_od = diy.get("outfit_dye") or diy.get("outfitDye")
            if isinstance(raw_od, list):
                parsed_od: list[tuple[int, int, int, str]] = []
                for idx_e, sub in enumerate(raw_od, start=1):
                    if not isinstance(sub, dict):
                        continue
                    inner = next(iter(sub.values())) if len(sub) == 1 and isinstance(next(iter(sub.values())), dict) else sub
                    tg = int(inner.get("target_group_id") or inner.get("targetGroupId") or idx_e)
                    ft = int(inner.get("feature_tag") or inner.get("featureTag") or 1)
                    cobj = inner.get("color") or inner.get("color_0") or inner
                    if isinstance(cobj, dict):
                        cg = cobj.get("color_grid") if cobj.get("color_grid") is not None else cobj.get("colorGrid")
                        hx = linear_rgb_to_hex(cobj.get("rgba") or cobj) or ""
                        if isinstance(cg, int) and cg != 0:
                            parsed_od.append((tg, ft, cg, hx))
                max_p = max((tg for tg, ft, _, _ in parsed_od if ft == 1), default=0)
                for tg, ft, cg, hx in parsed_od:
                    pid, slot = grid_id_to_palette(cg)
                    dyes_by_item.setdefault(item_id, []).append(
                        {
                            "area_num": (max_p + tg) if ft == 3 else tg,
                            "feature_tag": ft,
                            "palette_id": pid,
                            "slot": slot,
                            "hex": hx,
                            "role": "",
                        }
                    )

    return dyes_by_item, special_by_item, notes_by_item


def _append_core_color_entry(
    dyes_by_item: dict[int, list[dict[str, Any]]],
    item_id: int,
    area_num: int,
    ftag: int,
    core: dict[str, Any],
    role: str,
) -> bool:
    grid = core.get("ColorGridID")
    if grid is None:
        grid = core.get("ColorGridID0")
    hex_c = linear_rgb_to_hex(core.get("TargetColor0")) or linear_rgb_to_hex(core)
    has_grid = isinstance(grid, int) and grid != 0
    if not has_grid and not hex_c:
        return False
    pid, slot = grid_id_to_palette(int(grid)) if has_grid else (-1, None)
    dyes_by_item.setdefault(item_id, []).append(
        {
            "area_num": area_num,
            "feature_tag": ftag,
            "palette_id": pid,
            "slot": slot,
            "hex": hex_c or "",
            "role": role,
        }
    )
    return True


def _quat_to_euler_deg(rot: dict[str, Any]) -> tuple[float, float, float]:
    """将 UE 四元数 (X, Y, Z, W) 转为欧拉角（度）。"""
    x = float(rot.get("X", 0.0) or 0.0)
    y = float(rot.get("Y", 0.0) or 0.0)
    z = float(rot.get("Z", 0.0) or 0.0)
    w = float(rot.get("W", 1.0) if rot.get("W") is not None else 1.0)
    norm = math.sqrt(x * x + y * y + z * z + w * w)
    if norm > 1e-8:
        x, y, z, w = x / norm, y / norm, z / norm, w / norm

    sinr_cosp = 2.0 * (w * x + y * z)
    cosr_cosp = 1.0 - 2.0 * (x * x + y * y)
    roll = math.degrees(math.atan2(sinr_cosp, cosr_cosp))

    sinp = max(-1.0, min(1.0, 2.0 * (w * y - z * x)))
    pitch = math.degrees(math.asin(sinp))

    siny_cosp = 2.0 * (w * z + x * y)
    cosy_cosp = 1.0 - 2.0 * (y * y + z * z)
    yaw = math.degrees(math.atan2(siny_cosp, cosy_cosp))
    return roll, pitch, yaw


def _extract_customizations(data: Any, root: dict[str, Any]) -> dict[int, dict[str, Any]]:
    """提取饰品微调（缩放/位移/旋转/隐藏/自动贴合）、版型切换与特效隐藏信息。"""
    custom_by_item: dict[int, dict[str, Any]] = {}

    def _ensure(iid: int) -> dict[str, Any]:
        return custom_by_item.setdefault(
            iid,
            {"regions": [], "pattern_variant": None, "effect_hidden": False},
        )

    def _parse_bone_entry(region_label: str, entry: dict[str, Any], target: dict[str, Any]) -> None:
        if not isinstance(entry, dict):
            return
        hidden = bool(entry.get("bHidden"))
        cloth_match = entry.get("bEnableClothMatch")
        offset = entry.get("Offset") if isinstance(entry.get("Offset"), dict) else {}

        scale_obj = offset.get("Scale3D") if isinstance(offset.get("Scale3D"), dict) else {}
        sx = float(scale_obj.get("X", 1.0) if scale_obj.get("X") is not None else 1.0)
        sy = float(scale_obj.get("Y", 1.0) if scale_obj.get("Y") is not None else 1.0)
        sz = float(scale_obj.get("Z", 1.0) if scale_obj.get("Z") is not None else 1.0)
        if abs(sx - sy) < 1e-3 and abs(sy - sz) < 1e-3:
            scale_text = f"{round(sx * 100)}%"
        else:
            scale_text = f"X {round(sx * 100)}% · Y {round(sy * 100)}% · Z {round(sz * 100)}%"

        trans_obj = offset.get("Translation") if isinstance(offset.get("Translation"), dict) else {}
        tx = float(trans_obj.get("X", 0.0) or 0.0)
        ty = float(trans_obj.get("Y", 0.0) or 0.0)
        tz = float(trans_obj.get("Z", 0.0) or 0.0)
        if abs(tx) > 1e-3 or abs(ty) > 1e-3 or abs(tz) > 1e-3:
            trans_text = f"X {tx:+.2f} · Y {ty:+.2f} · Z {tz:+.2f}"
        else:
            trans_text = "默认 (0)"

        rot_obj = offset.get("Rotation") if isinstance(offset.get("Rotation"), dict) else {}
        rx = ry = rz = 0.0
        if rot_obj:
            rx, ry, rz = _quat_to_euler_deg(rot_obj)
            if abs(rx) > 0.05 or abs(ry) > 0.05 or abs(rz) > 0.05:
                rot_text = f"X {rx:+.1f}° · Y {ry:+.1f}° · Z {rz:+.1f}°"
            else:
                rot_text = "默认 (0°)"
        else:
            rot_text = "默认 (0°)"

        target["regions"].append(
            {
                "label": region_label,
                "hidden": hidden,
                "cloth_match": cloth_match if isinstance(cloth_match, bool) else None,
                "scale_text": scale_text,
                "translation_text": trans_text,
                "rotation_text": rot_text,
                "scale": [round(sx, 4), round(sy, 4), round(sz, 4)],
                "translation": [round(tx, 4), round(ty, 4), round(tz, 4)],
                "rotation": [round(rx, 2), round(ry, 2), round(rz, 2)],
            }
        )

    att_map = root.get("attachmentData")
    if isinstance(att_map, dict):
        for k, val in att_map.items():
            if not str(k).isdigit() or not val:
                continue
            iid = int(k)
            target = _ensure(iid)
            if isinstance(val, dict):
                for p_idx, (pk, pv) in enumerate(val.items(), start=1):
                    if not pv:
                        continue
                    if isinstance(pv, dict) and ("Offset" in pv or "BoneName" in pv or "bHidden" in pv):
                        _parse_bone_entry(f"区域 {p_idx}", pv, target)
                    elif isinstance(pv, dict):
                        for b_idx, (_bk, bv) in enumerate(pv.items(), start=1):
                            if isinstance(bv, dict):
                                rlabel = f"版型{pk} · 区域{b_idx}" if len(val) > 1 else f"区域 {b_idx}"
                                _parse_bone_entry(rlabel, bv, target)
            elif isinstance(val, list):
                for b_idx, bv in enumerate(val, start=1):
                    if isinstance(bv, dict):
                        _parse_bone_entry(f"区域 {b_idx}", bv, target)

    # 兼容 clothes[].attachment_data
    clothes_list = root.get("clothes") or (data.get("clothes") if isinstance(data, dict) else None)
    if isinstance(clothes_list, list):
        for entry in clothes_list:
            if not isinstance(entry, dict):
                continue
            cloth_obj = entry.get("cloth") if isinstance(entry.get("cloth"), dict) else entry
            cid = cloth_obj.get("id") or cloth_obj.get("itemId")
            att = entry.get("attachment_data") or entry.get("attachmentData")
            if isinstance(cid, (int, str)) and str(cid).isdigit() and isinstance(att, list) and att:
                target = _ensure(int(cid))
                for b_idx, bv in enumerate(att, start=1):
                    if isinstance(bv, dict):
                        _parse_bone_entry(f"区域 {b_idx}", bv, target)

    # 版型切换 patternData
    pat_map = root.get("patternData")
    if isinstance(pat_map, dict):
        for k, v in pat_map.items():
            if str(k).isdigit() and isinstance(v, int) and v != 0:
                _ensure(int(k))["pattern_variant"] = v

    # 特效隐藏 nsHiddenData
    ns_map = root.get("nsHiddenData")
    if isinstance(ns_map, dict):
        for k, v in ns_map.items():
            if str(k).isdigit() and isinstance(v, int) and v != 0:
                _ensure(int(k))["effect_hidden"] = True

    return {
        iid: info
        for iid, info in custom_by_item.items()
        if info["regions"] or info["pattern_variant"] is not None or info["effect_hidden"]
    }


class OutfitCodeAnalyzer:
    """搭配码解析与个人衣柜/妆容匹配分析器。"""

    def __init__(
        self,
        wardrobe_store: Any,
        makeup_store: Any,
        cache_dir: Path | None = OUTFIT_CODE_CACHE_DIR,
        lang_getter: Any = None,
        ui_lang_getter: Any = None,
        custom_names_getter: Any = None,
    ) -> None:
        self.wardrobe_store = wardrobe_store
        self.makeup_store = makeup_store
        self.cache_dir = cache_dir
        self._lang_getter = lang_getter
        self._ui_lang_getter = ui_lang_getter
        self._custom_names_getter = custom_names_getter
        self._icon_index: dict[str, dict[str, Any]] = {}
        self._palettes_by_id: dict[int, dict[str, Any]] = {}
        self._static_loaded = False
        self._lock = threading.Lock()

    def _cur_lang(self) -> str:
        if callable(self._lang_getter):
            try:
                return normalize_lang_code(self._lang_getter(), "en")
            except Exception:
                pass
        return get_active_ui_lang()

    def _cur_ui_lang(self) -> str:
        if callable(self._ui_lang_getter):
            try:
                return normalize_lang_code(self._ui_lang_getter(), "en")
            except Exception:
                pass
        return get_active_ui_lang()

    def _cur_custom_names(self) -> dict[str, dict[str, str]]:
        if callable(self._custom_names_getter):
            try:
                cn = self._custom_names_getter()
                if isinstance(cn, dict):
                    return cn
            except Exception:
                pass
        return {}

    def reload_static(self) -> None:
        with self._lock:
            self._static_loaded = False
            self._icon_index = {}
            self._palettes_by_id = {}
        self._ensure_static()

    def _ensure_static(self) -> None:
        with self._lock:
            if self._static_loaded:
                return
            if ICON_INDEX_JSON.exists():
                try:
                    self._icon_index = json.loads(ICON_INDEX_JSON.read_text(encoding="utf-8"))
                except Exception:
                    self._icon_index = {}
            if PALETTES_JSON.exists():
                try:
                    pdata = json.loads(PALETTES_JSON.read_text(encoding="utf-8"))
                    for p in pdata.get("palettes", []):
                        pid = int(p["id"])
                        colors = [
                            f"#{c['hex'][0]}"
                            for c in p.get("colors", [])
                            if isinstance(c.get("hex"), list) and c["hex"]
                        ]
                        self._palettes_by_id[pid] = {
                            "id": pid,
                            "name": p.get("name") or PALETTE_NAMES_FALLBACK.get(pid, f"色盘 {pid}"),
                            "colors": colors,
                        }
                except Exception:
                    self._palettes_by_id = {}
            self._static_loaded = True

    def _palette_name(self, pid: int) -> str:
        if pid < 0:
            return "自由拉条"
        p = self._palettes_by_id.get(pid)
        if p:
            return p["name"]
        return PALETTE_NAMES_FALLBACK.get(pid, f"色盘 {pid}")

    def _palette_slot_hex(self, pid: int, slot: int | None) -> str:
        if pid <= 0 or slot is None:
            return ""
        p = self._palettes_by_id.get(pid)
        if not p:
            return ""
        cols = p.get("colors", [])
        if 1 <= slot <= len(cols):
            return cols[slot - 1]
        return ""

    def analyze_code(self, raw_text: str, force_refresh: bool = False) -> dict[str, Any]:
        """解析搭配码并返回 Box1（搭配码自身详情）与 Box2（个人衣柜/妆容匹配）结构化结果。"""
        code = extract_share_code(raw_text)
        if not code:
            raise ValueError(t_ui("err.invalid_code"))

        obj_id, _raw, parsed, from_cache, code_server = fetch_outfit_payload(
            code, cache_dir=self.cache_dir, force_refresh=force_refresh
        )
        return self.analyze_payload(
            code=code,
            obj_id=obj_id,
            data=parsed,
            from_cache=from_cache,
            code_server=code_server,
        )

    def analyze_from_cache_only(self, code: str) -> dict[str, Any] | None:
        """仅从本地缓存分析（供仓库列表展示实时匹配摘要，不发起网络请求）。"""
        norm = extract_share_code(code)
        if not norm or self.cache_dir is None:
            return None
        cp, srv = _find_cached_outfit_file(self.cache_dir, norm)
        if cp is not None and cp.is_file():
            try:
                raw = cp.read_text(encoding="utf-8")
                parsed = parse_native_outfit_payload(raw)
                obj_id = decode_share_code_id(norm)
                return self.analyze_payload(
                    code=norm,
                    obj_id=obj_id,
                    data=parsed,
                    from_cache=True,
                    code_server=srv,
                )
            except Exception:
                pass
        return None

    def analyze_payload(
        self,
        code: str,
        obj_id: str,
        data: Any,
        from_cache: bool = True,
        code_server: str = "cn",
    ) -> dict[str, Any]:
        self._ensure_static()
        self.wardrobe_store.reload(force=False)
        self.makeup_store.reload(force=False)

        root = _extract_content_root(data)
        wearing_ids = _extract_wearing_ids(data, root)
        dyes_by_item, special_by_item, notes_by_item = _extract_raw_dyes(data, root)
        custom_by_item = _extract_customizations(data, root)

        clothes_items: list[dict[str, Any]] = []
        makeup_items: list[dict[str, Any]] = []
        seen_ids: set[int] = set()

        for item_id in wearing_ids:
            if item_id in seen_ids:
                continue
            seen_ids.add(item_id)

            sid = str(item_id)
            cloth_type = infer_cloth_type_from_item_id(item_id)
            if cloth_type == 86:
                continue

            idx_entry = self._icon_index.get(sid)
            mk_entry = self.makeup_store.all_by_id.get(sid)
            in_cloth_catalog = idx_entry is not None or sid in self.wardrobe_store.all_by_id

            if not in_cloth_catalog and mk_entry is None and item_id in DEFAULT_BODY_PLACEHOLDER_IDS:
                continue

            is_makeup = (mk_entry is not None) or (cloth_type in (80, 81, 82, 83, 84, 85))
            if is_makeup:
                item_obj = self._build_makeup_item(item_id, cloth_type, mk_entry)
                makeup_items.append(item_obj)
            else:
                item_obj = self._build_cloth_item(
                    item_id=item_id,
                    cloth_type=cloth_type,
                    idx_entry=idx_entry,
                    raw_dyes=dyes_by_item.get(item_id, []),
                    has_special_effect=special_by_item.get(item_id, False),
                    dye_notes=notes_by_item.get(item_id, []),
                    custom_info=custom_by_item.get(item_id),
                )
                clothes_items.append(item_obj)

        clothes_items.sort(
            key=lambda x: (
                CLOTH_ORDER_MAP.get(x["cloth_type"] if x["cloth_type"] is not None else 999, 900),
                x["id"],
            )
        )
        makeup_items.sort(
            key=lambda x: (
                MAKEUP_ORDER_MAP.get(x["cloth_type"] if x["cloth_type"] is not None else 999, 900),
                x["id"],
            )
        )

        all_items = clothes_items + makeup_items
        summary = {
            "total": len(all_items),
            "clothes_count": len(clothes_items),
            "makeup_count": len(makeup_items),
            "dyed_count": sum(1 for x in clothes_items if x["is_dyed"]),
            "customized_count": sum(1 for x in clothes_items if x["is_customized"]),
            "ok_count": sum(1 for x in all_items if x["match_status"] == "ok"),
            "red_count": sum(1 for x in all_items if x["match_status"] == "red"),
            "yellow_count": sum(1 for x in all_items if x["match_status"] == "yellow"),
            "green_count": sum(1 for x in all_items if x["match_status"] == "green"),
            "hidden_count": sum(1 for x in all_items if x["match_status"] == "hidden"),
        }

        suggested_title = self._suggest_title(code, clothes_items)
        srv_norm = str(code_server or "cn").strip().lower()
        code_cluster = "cn" if srv_norm == "cn" else "global"
        acc_region = get_active_account_region()
        acc_cluster = region_to_cluster(acc_region)
        is_cross_region = code_cluster != acc_cluster

        return {
            "ok": True,
            "code": code,
            "object_id": obj_id,
            "from_cache": from_cache,
            "code_server": srv_norm,
            "code_cluster": code_cluster,
            "account_region": acc_region,
            "account_cluster": acc_cluster,
            "is_cross_region": is_cross_region,
            "suggested_title": suggested_title,
            "clothes_items": clothes_items,
            "makeup_items": makeup_items,
            "summary": summary,
        }

    def _suggest_title(self, code: str, clothes_items: list[dict[str, Any]]) -> str:
        # 优先取连衣裙、上衣或发型的名称/套装名作为干净默认标题（不拼接语言后缀）
        for pref_ct in (90, 30, 10):
            for it in clothes_items:
                if it.get("cloth_type") == pref_ct and it.get("found"):
                    suit = it.get("suit_name")
                    return str(suit) if suit else str(it["name"])
        return code

    def _build_makeup_item(
        self,
        item_id: int,
        cloth_type: int | None,
        mk_entry: dict[str, Any] | None,
    ) -> dict[str, Any]:
        sid = str(item_id)
        owned = sid in self.makeup_store.my_by_id
        loc = get_item_locale_manager()
        lang = self._cur_lang()
        ui_lang = self._cur_ui_lang()
        cn_mk = (self._cur_custom_names().get("makeup") or {})
        if mk_entry:
            custom_n = cn_mk.get(sid)
            name = str(custom_n).strip() if (custom_n and str(custom_n).strip()) else loc.makeup_name(sid, lang, mk_entry.get("name", sid))
            cat_name = mk_entry.get("category_name") or CLOTH_TYPE_LABELS.get(cloth_type or 0, "妆容")
            rarity_str = loc.rarity_label(mk_entry.get("rarity"), ui_lang) or ""
            style_zh = str(mk_entry.get("style_zh") or "")
            set_id_m = mk_entry.get("set_id") or ""
            set_name = loc.makeup_name(set_id_m, lang, mk_entry.get("set_name") or "") if set_id_m else (mk_entry.get("set_name") or "")
            if has_image("makeups", f"{sid}.webp"):
                thumb_url = f"/images/makeups/{sid}.webp"
            else:
                thumb_url = ""
            found = True
        else:
            name = f"#{sid}"
            cat_name = CLOTH_TYPE_LABELS.get(cloth_type or 0, "妆容")
            rarity_str = ""
            style_zh = ""
            set_name = ""
            thumb_url = ""
            found = False

        cat_short_loc = loc.category_name(cat_name, ui_lang)

        status = "ok" if owned else "red"
        status_label = ui_text("已拥有", "已擁有", "Owned", "所持済み") if owned else ui_text("未拥有", "未擁有", "Unowned", "未所持")
        if owned:
            missing_reasons = []
        else:
            mk_hint = ui_text(
                f"未拥有该妆容（{cat_name}）",
                f"未擁有該妝容（{cat_name}）",
                f"Missing makeup ({cat_short_loc})",
                f"未所持メイク（{cat_short_loc}）",
            )
            if set_name:
                mk_hint += ui_text(
                    f"，所属《{set_name}》",
                    f"，所屬《{set_name}》",
                    f", set: {set_name}",
                    f"・セット「{set_name}」",
                )
            missing_reasons = [mk_hint]

        return {
            "id": item_id,
            "id_str": sid,
            "base_id": sid,
            "is_makeup": True,
            "cloth_type": cloth_type,
            "name": name,
            "base_name": name,
            "category_name": f"妆容/{cat_name}" if not cat_name.startswith("妆容") else cat_name,
            "category_short": cat_short_loc,
            "rarity_str": rarity_str,
            "style_zh": style_zh,
            "tags_zh": [],
            "suit_name": set_name,
            "variant_type": "base",
            "variant_label": t_ui("variant.regular_makeup", ui_lang) if not (mk_entry and mk_entry.get("is_evolved")) else t_ui("variant.evolved_makeup", ui_lang),
            "variant_stamp": "",
            "thumb_url": thumb_url,
            "onbody_url": f"/images/makeup_details/{sid}.webp" if found else "",
            "found": found,
            "is_dyed": False,
            "has_special_effect": False,
            "has_slider_dye": False,
            "palette_count": 0,
            "dye_area_count": 0,
            "dye_groups": [],
            "dye_notes": [],
            "is_customized": False,
            "custom_summary": None,
            "match_status": status,
            "match_label": status_label,
            "owns_base": owned,
            "owns_exact_variant": owned,
            "dye_satisfied": True,
            "missing_reasons": missing_reasons,
        }

    def _build_cloth_item(
        self,
        item_id: int,
        cloth_type: int | None,
        idx_entry: dict[str, Any] | None,
        raw_dyes: list[dict[str, Any]],
        has_special_effect: bool,
        dye_notes: list[str],
        custom_info: dict[str, Any] | None,
    ) -> dict[str, Any]:
        sid = str(item_id)
        if idx_entry:
            base_id = str(idx_entry.get("base_id") or sid)
            variant_type = str(idx_entry.get("variant_type") or "base")
            req_evo = int(idx_entry.get("evolution_stage", 0) or 0)
            variant_name = idx_entry.get("variant_name") or ""
            cat_name = idx_entry.get("category_name") or CLOTH_TYPE_LABELS.get(cloth_type or 0, "未知部位")
        else:
            variant_type, req_evo, base_id = _infer_variant_from_id(item_id)
            variant_name = ""
            cat_name = CLOTH_TYPE_LABELS.get(cloth_type or 0, "未知部位")

        full = self.wardrobe_store.all_by_id.get(base_id) or self.wardrobe_store.all_by_id.get(sid)
        if full:
            base_id = str(full["id"])
            cat_name = full.get("category_name") or cat_name
        found = full is not None or idx_entry is not None

        loc = get_item_locale_manager()
        lang = self._cur_lang()
        base_name_zh = (full.get("name") if full else "") or (idx_entry.get("base_name") if idx_entry else "") or f"未知部件 #{sid}"
        base_name = loc.item_name(base_id, lang, base_name_zh)
        loc_variant = loc.item_name(sid, lang, variant_name or base_name_zh) if (variant_name or sid != base_id) else base_name
        display_name = loc_variant or base_name
        rarity_str = loc.rarity_label(full.get("version") or full.get("rarity"), lang) if full else ""
        style_zh = str(full.get("style_zh") or "") if full else ""
        if full and full.get("tag_ids") and lang != "zh":
            tags_zh = [loc.tag_name(tid, lang) for tid in full["tag_ids"]]
        else:
            tags_zh = list(full.get("tags_zh") or format_tags(full.get("tag_ids"))) if full else []
        suit_obj = full.get("suit") if full else None
        suit_name = (
            loc.suit_name(suit_obj.get("id", ""), lang, suit_obj.get("name", ""))
            if isinstance(suit_obj, dict)
            else ""
        )
        suit_completed = bool(isinstance(suit_obj, dict) and str(suit_obj.get("id", "")) in self.wardrobe_store.completed_suit_ids)

        # 确认本地衣柜拥有状态
        my_rec = self.wardrobe_store.my_by_id.get(base_id)
        owns_base = my_rec is not None
        my_glowed = bool(my_rec.get("glowed_up")) if my_rec else False
        my_evo = int(my_rec.get("evolution_stage", 0) or 0) if my_rec else 0

        if not owns_base:
            owns_exact_variant = False
        elif variant_type == "base":
            owns_exact_variant = True
        else:
            owned_ids = set(str(x) for x in my_rec.get("owned_icon_ids", []))
            known_vids: set[str] = {base_id}
            if full:
                if full.get("glow_up") and full["glow_up"].get("id"):
                    known_vids.add(str(full["glow_up"]["id"]))
                for ev in full.get("evolutions", []):
                    if ev.get("id"):
                        known_vids.add(str(ev["id"]))
            if owned_ids & known_vids:
                owns_exact_variant = sid in owned_ids
            elif variant_type == "glow_up":
                owns_exact_variant = my_glowed
            else:
                owns_exact_variant = my_evo >= req_evo and req_evo > 0

        # 染色色盘与解锁条件分析
        palette_tier_map: dict[int, str] = {}
        if full and isinstance(full.get("dye_palettes"), dict):
            for tk, plist in full["dye_palettes"].items():
                if not isinstance(plist, list):
                    continue
                for p in plist:
                    if isinstance(p, dict) and p.get("id") is not None:
                        palette_tier_map[int(p["id"])] = tk

        max_evo_stage = max((int(e.get("stage", 0) or 0) for e in ((full or {}).get("evolutions") or [])), default=3)
        dye_groups, palette_ids, has_slider_dye = self._aggregate_dyes(
            raw_dyes=raw_dyes,
            palette_tier_map=palette_tier_map,
            owns_base=owns_base,
            suit_completed=suit_completed,
            my_glowed=my_glowed,
            my_evo=my_evo,
            max_evo_stage=max_evo_stage,
        )

        is_dyed = bool(dye_groups or has_special_effect or dye_notes)
        cur_evo_txt = (
            ui_text(f"当前仅{my_evo}进", f"目前僅{my_evo}進", f"currently Evo {my_evo}", f"現在{my_evo}段階進化")
            if my_evo > 0
            else ui_text("当前未进化", "目前未進化", "not evolved yet", "未進化")
        )

        suit_prog_txt = ""
        if isinstance(suit_obj, dict) and suit_obj.get("id"):
            sid_suit = str(suit_obj["id"])
            suit_rec = next((s for s in self.wardrobe_store.suits_list if str(s.get("id", "")) == sid_suit), None)
            if suit_rec:
                parts = [str(p) for p in suit_rec.get("piece_ids", suit_rec.get("cloth_ids", []))]
                if parts:
                    have_cnt = sum(1 for p in parts if p in self.wardrobe_store.my_by_id)
                    suit_prog_txt = ui_text(
                        f"（当前 {have_cnt}/{len(parts)} 件）",
                        f"（目前 {have_cnt}/{len(parts)} 件）",
                        f" ({have_cnt}/{len(parts)} owned)",
                        f"（現在 {have_cnt}/{len(parts)} 件）",
                    )

        owned_forms: list[str] = []
        if owns_base:
            owned_forms.append(ui_text("原色", "原色", "Base", "原色"))
            if my_glowed:
                owned_forms.append(ui_text("焕新", "煥新", "Glow-up", "煥新"))
            for st_i in range(1, my_evo + 1):
                if st_i == max_evo_stage and max_evo_stage >= 3:
                    owned_forms.append(ui_text("满进", "滿進", "Max Evo", "完凸"))
                else:
                    owned_forms.append(ui_text(f"{st_i}进", f"{st_i}進", f"Evo {st_i}", f"{st_i}進化"))
        owned_forms_txt = ui_text("、", "、", ", ", "・").join(owned_forms) if owned_forms else ui_text("无", "無", "None", "なし")

        missing_dye_reasons: list[str] = []
        if is_dyed and owns_base:
            if has_special_effect and my_evo < max_evo_stage:
                missing_dye_reasons.append(
                    ui_text(
                        f"特效染色需满进（{max_evo_stage}进，{cur_evo_txt}）",
                        f"特效染色需滿進（{max_evo_stage}進，{cur_evo_txt}）",
                        f"Special dye requires Max Evo ({max_evo_stage}, {cur_evo_txt})",
                        f"特殊染色は完凸が必要（{max_evo_stage}段階、{cur_evo_txt}）",
                    )
                )
            if has_slider_dye and my_evo < max_evo_stage:
                missing_dye_reasons.append(
                    ui_text(
                        f"自由拉条色盘需满进（{max_evo_stage}进，{cur_evo_txt}）",
                        f"自由拉條色盤需滿進（{max_evo_stage}進，{cur_evo_txt}）",
                        f"Free dye slider requires Max Evo ({max_evo_stage}, {cur_evo_txt})",
                        f"自由調色スライダーは完凸が必要（{max_evo_stage}段階、{cur_evo_txt}）",
                    )
                )
            for dg in dye_groups:
                if dg["palette_id"] > 0 and dg["unlocked"] is False:
                    tk = dg["tier_key"]
                    if tk == "tier_1" and suit_name:
                        reason = ui_text(
                            f"需集齐套装《{suit_name}》{suit_prog_txt}",
                            f"需集齊套裝《{suit_name}》{suit_prog_txt}",
                            f"requires full set {suit_name}{suit_prog_txt}",
                            f"セット「{suit_name}」コンプリート必要{suit_prog_txt}",
                        )
                    elif tk == "tier_2":
                        reason = ui_text(
                            "需完成焕新（当前未焕新）",
                            "需完成煥新（目前未煥新）",
                            "requires Glow-up",
                            "煥新が必要（現在未煥新）",
                        )
                    elif tk == "tier_3":
                        reason = ui_text(
                            f"需进化至1进（{cur_evo_txt}）",
                            f"需進化至1進（{cur_evo_txt}）",
                            f"requires Evo 1 ({cur_evo_txt})",
                            f"1段階進化が必要（{cur_evo_txt}）",
                        )
                    elif tk == "tier_4":
                        reason = ui_text(
                            f"需进化至2进（{cur_evo_txt}）",
                            f"需進化至2進（{cur_evo_txt}）",
                            f"requires Evo 2 ({cur_evo_txt})",
                            f"2段階進化が必要（{cur_evo_txt}）",
                        )
                    elif tk == "tier_5":
                        reason = ui_text(
                            f"需满进解锁（{cur_evo_txt}）",
                            f"需滿進解鎖（{cur_evo_txt}）",
                            f"requires Max Evo ({cur_evo_txt})",
                            f"完凸で解放（{cur_evo_txt}）",
                        )
                    else:
                        reason = dg["unlock_hint"]
                    missing_dye_reasons.append(
                        ui_text(
                            f"色盘「{dg['palette_name']}」{reason}",
                            f"色盤「{dg['palette_name']}」{reason}",
                            f"Palette \"{dg['palette_name']}\": {reason}",
                            f"パレット「{dg['palette_name']}」{reason}",
                        )
                    )

        # 去重保持顺序
        missing_dye_reasons = list(dict.fromkeys(missing_dye_reasons))
        dye_satisfied = len(missing_dye_reasons) == 0

        v_raw = VARIANT_LABELS.get(variant_type, "原色")
        v_txt = (
            ui_text("原色", "原色", "Base", "原色")
            if variant_type == "base"
            else ui_text("焕新", "煥新", "Glow-up", "煥新")
            if variant_type == "glow_up"
            else v_raw
        )
        regions = (custom_info.get("regions") or []) if isinstance(custom_info, dict) else []
        is_hidden_in_outfit = bool(regions) and all(bool(r.get("hidden")) for r in regions)
        custom_raw: dict[str, Any] | None = None
        if regions:
            pick_reg = next((r for r in regions if not r.get("hidden")), regions[0])
            custom_raw = {
                "hidden": is_hidden_in_outfit,
                "scale": list(pick_reg.get("scale") or [1.0, 1.0, 1.0]),
                "translation": list(pick_reg.get("translation") or [0.0, 0.0, 0.0]),
                "rotation": list(pick_reg.get("rotation") or [0.0, 0.0, 0.0]),
            }

        missing_reasons: list[str] = []
        if is_hidden_in_outfit:
            match_status = "hidden"
            match_label = ui_text("原搭配已隐藏", "原搭配已隱藏", "Hidden in outfit", "元コーデで非表示")
        elif not owns_base:
            match_status = "red"
            match_label = (
                ui_text(f"未拥有（{v_txt}）", f"未擁有（{v_txt}）", f"Unowned ({v_txt})", f"未所持（{v_txt}）")
                if variant_type != "base"
                else ui_text("未拥有", "未擁有", "Unowned", "未所持")
            )
            if variant_type == "base":
                msg = ui_text("未拥有该部件（原色）", "未擁有該部件（原色）", "Item not owned (Base)", "未所持パーツ（原色）")
            else:
                msg = ui_text(
                    f"未拥有该部件，搭配码使用「{v_txt}」形态（原件：{base_name}）",
                    f"未擁有該部件，搭配碼使用「{v_txt}」形態（原件：{base_name}）",
                    f"Item not owned; code uses \"{v_txt}\" (base: {base_name})",
                    f"未所持パーツ（コーデは「{v_txt}」形態、原件：{base_name}）",
                )
            if suit_name:
                msg += ui_text(f" · 套装《{suit_name}》", f" · 套裝《{suit_name}》", f" · Set: {suit_name}", f" · セット「{suit_name}」")
            missing_reasons.append(msg)
        elif is_dyed and not dye_satisfied:
            match_status = "yellow"
            match_label = ui_text("缺染色条件", "缺染色條件", "Dye Locked", "染色未解放")
            missing_reasons.extend(missing_dye_reasons)
            if not owns_exact_variant:
                missing_reasons.append(
                    ui_text(
                        f"同时缺少「{v_txt}」形态：{display_name}（当前已有：{owned_forms_txt}）",
                        f"同時缺少「{v_txt}」形態：{display_name}（目前已有：{owned_forms_txt}）",
                        f"Also missing \"{v_txt}\": {display_name} (owned: {owned_forms_txt})",
                        f"「{v_txt}」形態も不足：{display_name}（所持済み：{owned_forms_txt}）",
                    )
                )
        elif not owns_exact_variant:
            match_status = "green"
            match_label = ui_text(f"缺少{v_txt}", f"缺少{v_txt}", f"Missing {v_txt}", f"{v_txt}不足")
            missing_reasons.append(
                ui_text(
                    f"缺少「{v_txt}」形态：{display_name}（当前已有：{owned_forms_txt}）",
                    f"缺少「{v_txt}」形態：{display_name}（目前已有：{owned_forms_txt}）",
                    f"Missing \"{v_txt}\": {display_name} (owned: {owned_forms_txt})",
                    f"「{v_txt}」形態が不足：{display_name}（所持済み：{owned_forms_txt}）",
                )
            )
        else:
            match_status = "ok"
            match_label = ui_text("已拥有", "已擁有", "Owned", "所持済み")

        cshort = get_item_locale_manager().category_name(cat_name, self._cur_ui_lang())
        cn_cloth = (self._cur_custom_names().get("cloth") or {})
        custom_c = cn_cloth.get(base_id)
        if custom_c and str(custom_c).strip():
            display_name = str(custom_c).strip()
            base_name = display_name
        if has_image("clothes", f"{sid}.webp"):
            thumb_url = f"/images/clothes/{sid}.webp"
        elif has_image("clothes", f"{base_id}.webp"):
            thumb_url = f"/images/clothes/{base_id}.webp"
        else:
            thumb_url = ""

        return {
            "id": item_id,
            "id_str": sid,
            "base_id": base_id,
            "is_makeup": False,
            "cloth_type": cloth_type,
            "name": display_name,
            "base_name": base_name,
            "category_name": cat_name,
            "category_short": cshort,
            "rarity_str": rarity_str,
            "style_zh": style_zh,
            "tags_zh": tags_zh,
            "suit_name": suit_name,
            "variant_type": variant_type,
            "variant_label": VARIANT_LABELS.get(variant_type, "原色"),
            "variant_stamp": VARIANT_SHORT_STAMPS.get(variant_type, ""),
            "thumb_url": thumb_url,
            "onbody_url": f"/images/details/{base_id}.webp" if full else "",
            "found": found,
            "is_dyed": is_dyed,
            "has_special_effect": has_special_effect,
            "has_slider_dye": has_slider_dye,
            "palette_count": len(palette_ids),
            "dye_area_count": len({(d["feature_tag"], d["area_num"]) for d in raw_dyes}),
            "dye_groups": dye_groups,
            "dye_notes": dye_notes,
            "is_customized": custom_info is not None,
            "is_hidden_in_outfit": is_hidden_in_outfit,
            "custom_raw": custom_raw,
            "custom_summary": custom_info,
            "match_status": match_status,
            "match_label": match_label,
            "owns_base": owns_base,
            "owns_exact_variant": owns_exact_variant,
            "dye_satisfied": dye_satisfied,
            "missing_reasons": missing_reasons,
        }

    def _aggregate_dyes(
        self,
        raw_dyes: list[dict[str, Any]],
        palette_tier_map: dict[int, str],
        owns_base: bool,
        suit_completed: bool,
        my_glowed: bool,
        my_evo: int,
        max_evo_stage: int,
    ) -> tuple[list[dict[str, Any]], list[int], bool]:
        if not raw_dyes:
            return [], [], False

        grouped: dict[int, dict[str, Any]] = {}
        has_slider = False

        for d in raw_dyes:
            pid = int(d["palette_id"]) if d.get("palette_id") is not None else -1
            slot = d.get("slot")
            hex_c = d.get("hex") or self._palette_slot_hex(pid, slot) or "#cccccc"
            area_num = int(d.get("area_num", 1) or 1)
            role = d.get("role") or ""
            if pid < 0:
                has_slider = True

            if pid not in grouped:
                if pid < 0:
                    tier_key = "slider"
                    tier_label = ui_text("满进解锁", "滿進解鎖", "Max Evo Unlock", "完凸解放")
                    unlock_hint = ui_text(
                        f"需进化至{max_evo_stage}进/满进",
                        f"需進化至{max_evo_stage}進/滿進",
                        f"Requires Evo {max_evo_stage} / Max",
                        f"{max_evo_stage}段階/完凸が必要",
                    )
                    unlocked = owns_base and (my_evo >= max_evo_stage)
                else:
                    tier_key = palette_tier_map.get(pid, "")
                    if tier_key:
                        raw_tl, raw_uh = TIER_RULES.get(
                            tier_key,
                            (tier_key, ui_text("需满足解锁条件", "需滿足解鎖條件", "Requires unlock condition", "解放条件が必要です")),
                        )
                        tier_map = {
                            "tier_0": (ui_text("基础色盘", "基礎色盤", "Base Palette", "基本パレット"), ui_text("获得原件即可解锁", "獲得原件即可解鎖", "Unlocked with base item", "原件入手で解放")),
                            "tier_1": (ui_text("套装解锁", "套裝解鎖", "Set Unlock", "セット解放"), ui_text("集齐对应套装解锁", "集齊對應套裝解鎖", "Complete the outfit set", "セットコンプリートで解放")),
                            "tier_2": (ui_text("焕新解锁", "煥新解鎖", "Glow-up Unlock", "煥新解放"), ui_text("完成焕新后解锁", "完成煥新後解鎖", "Unlock after Glow-up", "煥新後に解放")),
                            "tier_3": (ui_text("1进解锁", "1進解鎖", "Evo 1 Unlock", "1段階解放"), ui_text("进化至1进后解锁", "進化至1進後解鎖", "Unlock at Evo 1", "1段階進化で解放")),
                            "tier_4": (ui_text("2进解锁", "2進解鎖", "Evo 2 Unlock", "2段階解放"), ui_text("进化至2进后解锁", "進化至2進後解鎖", "Unlock at Evo 2", "2段階進化で解放")),
                            "tier_5": (ui_text("满进解锁", "滿進解鎖", "Max Evo Unlock", "完凸解放"), ui_text("满进后解锁", "滿進後解鎖", "Unlock at Max Evo", "完凸後に解放")),
                        }
                        tier_label, unlock_hint = tier_map.get(tier_key, (raw_tl, raw_uh))
                        unlocked = is_tier_unlocked(tier_key, owns_base, suit_completed, my_glowed, my_evo)
                    else:
                        tier_label, unlock_hint = "", ""
                        unlocked = None

                grouped[pid] = {
                    "palette_id": pid,
                    "palette_name": self._palette_name(pid),
                    "tier_key": tier_key,
                    "tier_label": tier_label,
                    "unlock_hint": unlock_hint,
                    "unlocked": unlocked,
                    "_swatch_map": {},
                }

            skey = (slot, hex_c, role)
            sw_map = grouped[pid]["_swatch_map"]
            if skey not in sw_map:
                sw_map[skey] = {
                    "slot": slot,
                    "hex": hex_c,
                    "role": role,
                    "areas": [],
                }
            if area_num not in sw_map[skey]["areas"]:
                sw_map[skey]["areas"].append(area_num)

        out_groups: list[dict[str, Any]] = []
        for pid, g in grouped.items():
            swatches = []
            for sw in g["_swatch_map"].values():
                areas = sorted(sw["areas"])
                if len(areas) == 1:
                    area_text = f"区域{areas[0]:02d}"
                elif len(areas) <= 3:
                    area_text = "区域" + "/".join(f"{a:02d}" for a in areas)
                else:
                    area_text = f"共{len(areas)}个区域"
                swatches.append(
                    {
                        "slot": sw["slot"],
                        "hex": sw["hex"],
                        "role": sw["role"],
                        "areas": areas,
                        "area_text": area_text,
                    }
                )
            out_groups.append(
                {
                    "palette_id": pid,
                    "palette_name": g["palette_name"],
                    "tier_key": g["tier_key"],
                    "tier_label": g["tier_label"],
                    "unlock_hint": g["unlock_hint"],
                    "unlocked": g["unlocked"],
                    "swatches": swatches,
                }
            )

        return out_groups, list(grouped.keys()), has_slider


class _WarehouseStore:
    """仓库持久化存储（搭配码、自定义搭配码、部件自定义命名、收藏、集装箱分组）。"""

    def __init__(self, path: Path | None = None) -> None:
        self._explicit_path = path
        self._last_path: Path | None = None
        self._lock = threading.Lock()
        self._data: dict[str, Any] = self._empty_data()
        self._loaded = False

    @staticmethod
    def _empty_data() -> dict[str, Any]:
        return {
            "version": 4,
            "outfit_codes": [],
            "custom_outfit_codes": [],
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
                    self._data = {
                        "version": 4,
                        "outfit_codes": [self._normalize_code_record(r, False) for r in (codes if isinstance(codes, list) else []) if isinstance(r, dict)],
                        "custom_outfit_codes": [self._normalize_code_record(r, True) for r in (customs if isinstance(customs, list) else []) if isinstance(r, dict)],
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
        norm = extract_share_code(code)
        if not norm:
            raise ValueError(t_ui("oc.err_save_invalid"))

        now = dt.datetime.now().isoformat(timespec="seconds")
        summary = analysis.get("summary") or {}
        clothes_items = analysis.get("clothes_items") or []
        makeup_items = analysis.get("makeup_items") or []

        preview_items = []
        for it in (clothes_items + makeup_items)[:8]:
            preview_items.append(
                {
                    "id": str(it.get("id", "")),
                    "name": it.get("name", ""),
                    "thumb_url": it.get("thumb_url", ""),
                    "is_makeup": bool(it.get("is_makeup")),
                }
            )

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
                    "code_server": str(analysis.get("code_server") or old.get("code_server") or "cn"),
                    "code_cluster": str(analysis.get("code_cluster") or old.get("code_cluster") or "cn"),
                    "title": title.strip() if title.strip() else (old.get("title") or analysis.get("suggested_title") or norm),
                    "note": note.strip() if note else old.get("note", ""),
                    "created_at": old.get("created_at") or now,
                    "updated_at": now,
                    "cloth_count": int(summary["clothes_count"] if summary.get("clothes_count") is not None else len(clothes_items)),
                    "makeup_count": int(summary["makeup_count"] if summary.get("makeup_count") is not None else len(makeup_items)),
                    "dyed_count": int(summary.get("dyed_count") or 0),
                    "customized_count": int(summary.get("customized_count") or 0),
                    "preview_items": preview_items,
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
                    "code_server": str(analysis.get("code_server") or "cn"),
                    "code_cluster": str(analysis.get("code_cluster") or "cn"),
                    "title": title.strip() or analysis.get("suggested_title") or norm,
                    "note": note.strip(),
                    "created_at": now,
                    "updated_at": now,
                    "cloth_count": int(summary["clothes_count"] if summary.get("clothes_count") is not None else len(clothes_items)),
                    "makeup_count": int(summary["makeup_count"] if summary.get("makeup_count") is not None else len(makeup_items)),
                    "dyed_count": int(summary.get("dyed_count") or 0),
                    "customized_count": int(summary.get("customized_count") or 0),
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
                if pid:
                    cname = (cn_mk if is_mk else cn_cloth).get(pid)
                    if cname and str(cname).strip():
                        np_it["name"] = str(cname).strip()
                    else:
                        np_it["name"] = (
                            loc.makeup_name(pid, item_lang, str(np_it.get("name") or pid))
                            if is_mk
                            else loc.item_name(pid, item_lang, str(np_it.get("name") or pid))
                        )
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
                    tc = (cn_mk if is_mk else cn_cloth).get(tid)
                    nr["target_name"] = str(tc).strip() if (tc and str(tc).strip()) else (
                        loc.makeup_name(tid, item_lang, str(nr.get("target_name") or tid))
                        if is_mk else loc.item_name(tid, item_lang, str(nr.get("target_name") or tid))
                    )
                if sbid:
                    sc = (cn_mk if is_mk else cn_cloth).get(sbid)
                    nr["sub_name"] = str(sc).strip() if (sc and str(sc).strip()) else (
                        loc.makeup_name(sbid, item_lang, str(nr.get("sub_name") or sbid))
                        if is_mk else loc.item_name(sbid, item_lang, str(nr.get("sub_name") or sbid))
                    )
                new_reps[rk] = nr
            out["replacements"] = new_reps
        return out

    def list_outfit_codes(
        self,
        search: str = "",
        analyzer: OutfitCodeAnalyzer | None = None,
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
            if analyzer is not None:
                cached = analyzer.analyze_from_cache_only(rec.get("code", ""))
                if cached and cached.get("ok"):
                    rec["live_summary"] = cached["summary"]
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
                    "sub_variant_label": str(v.get("sub_variant_label") or v.get("variant_label") or "原色"),
                    "sub_variant_stamp": str(v.get("sub_variant_stamp") or v.get("variant_stamp") or ""),
                    "sub_thumb_url": str(v.get("sub_thumb_url") or v.get("thumb_url") or ""),
                    "sub_onbody_url": str(v.get("sub_onbody_url") or v.get("onbody_url") or ""),
                    "sub_dye_advice_text": str(v.get("sub_dye_advice_text") or v.get("dye_advice_text") or ""),
                    "match_pct": int(v.get("match_pct") or 0),
                }
        if not clean_rep:
            raise ValueError(t_ui("oc.err_custom_no_subs"))

        now = dt.datetime.now().isoformat(timespec="seconds")
        summary = analysis.get("summary") or {}
        clothes_items = analysis.get("clothes_items") or []
        makeup_items = analysis.get("makeup_items") or []

        preview_items = []
        for it in (clothes_items + makeup_items)[:8]:
            key = f"{'m' if it.get('is_makeup') else 'c'}_{it.get('id_str', it.get('id', ''))}"
            rep = clean_rep.get(key)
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
                        "id": str(it.get("id", "")),
                        "name": it.get("name", ""),
                        "thumb_url": it.get("thumb_url", ""),
                        "is_makeup": bool(it.get("is_makeup")),
                        "is_replaced": False,
                    }
                )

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
                    "code_server": str(analysis.get("code_server") or old.get("code_server") or "cn"),
                    "code_cluster": str(analysis.get("code_cluster") or old.get("code_cluster") or "cn"),
                    "title": clean_input_title if clean_input_title else (old.get("title") or default_title),
                    "copy_index": int(old.get("copy_index") or 0),
                    "note": note.strip() if note else old.get("note", ""),
                    "created_at": old.get("created_at") or now,
                    "updated_at": now,
                    "cloth_count": int(summary["clothes_count"] if summary.get("clothes_count") is not None else len(clothes_items)),
                    "makeup_count": int(summary["makeup_count"] if summary.get("makeup_count") is not None else len(makeup_items)),
                    "dyed_count": int(summary.get("dyed_count") or 0),
                    "customized_count": int(summary.get("customized_count") or 0),
                    "replaced_count": len(clean_rep),
                    "replacements": clean_rep,
                    "preview_items": preview_items,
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
                    "code_server": str(analysis.get("code_server") or "cn"),
                    "code_cluster": str(analysis.get("code_cluster") or "cn"),
                    "title": clean_input_title or default_title,
                    "copy_index": 0,
                    "note": note.strip(),
                    "created_at": now,
                    "updated_at": now,
                    "cloth_count": int(summary["clothes_count"] if summary.get("clothes_count") is not None else len(clothes_items)),
                    "makeup_count": int(summary["makeup_count"] if summary.get("makeup_count") is not None else len(makeup_items)),
                    "dyed_count": int(summary.get("dyed_count") or 0),
                    "customized_count": int(summary.get("customized_count") or 0),
                    "replaced_count": len(clean_rep),
                    "replacements": clean_rep,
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
        analyzer: OutfitCodeAnalyzer | None = None,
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
            if analyzer is not None:
                cached = analyzer.analyze_from_cache_only(rec.get("code", ""))
                if cached and cached.get("ok"):
                    rec["live_summary"] = cached["summary"]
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
        if k not in ("code", "custom_code", "cloth", "makeup", "part_state") or not iid:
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
