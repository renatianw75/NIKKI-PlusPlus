"""
NIKKI++ 自动更新框架与个人数据导出/导入（本地迁移）工具

远程更新清单 JSON 约定格式（挂在私有/发布地址上即可启用）：
{
  "app_version": "1.0.1",
  "data_version": "3.0.3",
  "notes": "更新说明文本",
  "package_url": "https://github.com/renatianw75/NIKKI-PlusPlus/releases/download/v1.2.7/NIKKI++_v1.2.7_Windows.zip",
  "sha256": "可选的压缩包 sha256 校验值"
}
"""

from __future__ import annotations

import concurrent.futures
import datetime as dt
import hashlib
import io
import json
import os
import secrets
import shutil
import subprocess
import sys
import threading
import time
import urllib.request
import zipfile
from pathlib import Path
from typing import Any, Callable

from .i18n import t_ui
from .paths import ASSETS_DIR, META_JSON, ROOT_DIR

APP_VERSION = "1.3.1"

GITHUB_MANIFEST_URL = "https://raw.githubusercontent.com/renatianw75/NIKKI-PlusPlus/main/update/update_manifest.json"
R2_MANIFEST_URL = "https://dl.120655.xyz/update_manifest.json"
UPDATE_MANIFEST_URL = GITHUB_MANIFEST_URL
_LAST_MANIFEST_SOURCE = "github"


def _download_range_adaptive(
    url: str,
    ua: str,
    opener: urllib.request.OpenerDirector,
    timeout: float,
    progress_cb: Callable[[str, int, str], None],
) -> bytes | None:
    """支持 HTTP Range 时执行自适应多线程分片并发下载（起步保守，稳定后提速，异常降并发并单分片重试）。"""
    total = 0
    supports_range = False
    try:
        head_req = urllib.request.Request(url, method="HEAD", headers={"User-Agent": ua})
        with opener.open(head_req, timeout=min(timeout, 12.0)) as resp:
            accept = str(resp.headers.get("Accept-Ranges") or "").lower()
            cl = str(resp.headers.get("Content-Length") or "0").strip()
            total = int(cl) if cl.isdigit() else 0
            supports_range = "bytes" in accept
    except Exception:
        pass

    if not supports_range or total <= 0:
        try:
            probe_req = urllib.request.Request(
                url, headers={"User-Agent": ua, "Range": "bytes=0-0"}
            )
            with opener.open(probe_req, timeout=min(timeout, 12.0)) as resp:
                if getattr(resp, "status", 0) == 206:
                    cr = str(resp.headers.get("Content-Range") or "")
                    if "/" in cr:
                        tot_s = cr.rsplit("/", 1)[-1].strip()
                        if tot_s.isdigit():
                            total = int(tot_s)
                            supports_range = True
        except Exception:
            return None

    if not supports_range or total < 4 * 1024 * 1024:
        return None

    chunk_bytes = 1024 * 1024  # 1 MB / chunk
    ranges: list[tuple[int, int, int]] = []
    idx = 0
    offset = 0
    while offset < total:
        end = min(total - 1, offset + chunk_bytes - 1)
        ranges.append((idx, offset, end))
        offset = end + 1
        idx += 1

    parts: list[bytes] = [b""] * len(ranges)
    max_workers = min(12, max(4, (os.cpu_count() or 4) * 2))
    cur_workers = 4
    lock = threading.Lock()
    got_bytes = 0
    t0 = time.monotonic()
    last_emit = 0.0
    ok_streak = 0
    next_q = 0
    total_chunks = len(ranges)
    max_retries = 3

    def _fetch_chunk(c_idx: int, start: int, end: int) -> tuple[int, bytes, bool]:
        expected = end - start + 1
        had_error = False
        last_exc: Exception | None = None
        for attempt in range(max_retries):
            try:
                c_req = urllib.request.Request(
                    url,
                    headers={
                        "User-Agent": ua,
                        "Range": f"bytes={start}-{end}",
                    },
                )
                with opener.open(c_req, timeout=timeout) as resp:
                    status = getattr(resp, "status", 200)
                    data = resp.read()
                    if status == 206 and len(data) == expected:
                        return c_idx, data, had_error
                    if status == 200 and start == 0 and len(data) == total:
                        return c_idx, data, had_error
                    raise IOError(f"chunk {c_idx} incomplete: status={status} len={len(data)}/{expected}")
            except Exception as exc:
                had_error = True
                last_exc = exc
                time.sleep(0.25 * (attempt + 1))
        assert last_exc is not None
        raise last_exc

    total_mb = total / (1024 * 1024)
    pool = concurrent.futures.ThreadPoolExecutor(max_workers=max_workers)
    pending: set[concurrent.futures.Future] = set()
    aborted_early = False
    try:
        while next_q < total_chunks or pending:
            while next_q < total_chunks and len(pending) < cur_workers:
                ci, st, en = ranges[next_q]
                pending.add(pool.submit(_fetch_chunk, ci, st, en))
                next_q += 1
            done, pending = concurrent.futures.wait(
                pending, return_when=concurrent.futures.FIRST_COMPLETED
            )
            for fut in done:
                ci, data, had_error = fut.result()
                if len(data) == total and ci == 0 and total_chunks > 1:
                    # 服务端忽略 Range 返回整包：立即取消其余分片并快速返回
                    aborted_early = True
                    for pf in pending:
                        pf.cancel()
                    return data
                parts[ci] = data
                with lock:
                    got_bytes += len(data)
                    now = time.monotonic()
                    elapsed = max(0.05, now - t0)
                    speed_mb = (got_bytes / (1024 * 1024)) / elapsed
                    if had_error:
                        ok_streak = 0
                        cur_workers = max(2, cur_workers - 2)
                    else:
                        ok_streak += 1
                        if ok_streak >= 4 and speed_mb >= 0.5 and cur_workers < max_workers:
                            cur_workers = min(max_workers, cur_workers + 2)
                            ok_streak = 0
                    if now - last_emit >= 0.2 or got_bytes >= total:
                        last_emit = now
                        got_mb = got_bytes / (1024 * 1024)
                        pct = min(99, int(got_bytes * 100 / total))
                        progress_cb(
                            "downloading",
                            pct,
                            f"多线程下载 {pct}% ({got_mb:.1f}/{total_mb:.1f} MB · {speed_mb:.1f} MB/s)",
                        )
    finally:
        if aborted_early:
            for pf in pending:
                pf.cancel()
        pool.shutdown(wait=not aborted_early, cancel_futures=True)
    blob = b"".join(parts)
    if len(blob) != total:
        return None
    return blob


def _open_url_resilient(
    req: urllib.request.Request,
    timeout: float = 30.0,
    progress_cb: Callable[[str, int, str], None] | None = None,
) -> bytes:
    """依次尝试系统代理与直连两种方式访问远程更新地址，大文件优先自适应多线程分片下载并保留单线程兜底。"""
    last_exc: Exception | None = None
    openers = (
        urllib.request.build_opener(),
        urllib.request.build_opener(urllib.request.ProxyHandler({})),
    )
    chunk_size = 256 * 1024
    ua = req.get_header("User-agent") or f"NIKKI++/{APP_VERSION}"
    for opener in openers:
        if progress_cb is not None:
            try:
                mt_blob = _download_range_adaptive(req.full_url, ua, opener, timeout, progress_cb)
                if mt_blob is not None:
                    return mt_blob
            except Exception as exc:
                last_exc = exc
        try:
            with opener.open(req, timeout=timeout) as resp:
                total_raw = resp.headers.get("Content-Length") or "0"
                try:
                    total = max(0, int(total_raw))
                except ValueError:
                    total = 0
                if progress_cb is None:
                    return resp.read()
                buf = bytearray()
                got = 0
                last_emit = 0.0
                while True:
                    chunk = resp.read(chunk_size)
                    if not chunk:
                        break
                    buf.extend(chunk)
                    got += len(chunk)
                    now = time.monotonic()
                    if now - last_emit >= 0.2 or (total > 0 and got >= total):
                        last_emit = now
                        got_mb = got / (1024 * 1024)
                        if total > 0:
                            pct = min(99, int(got * 100 / total))
                            total_mb = total / (1024 * 1024)
                            progress_cb("downloading", pct, t_ui("upd.dl_pct", pct=pct, got=f"{got_mb:.1f}", total=f"{total_mb:.1f}"))
                        else:
                            progress_cb("downloading", 0, t_ui("upd.dl_mb", got=f"{got_mb:.1f}"))
                return bytes(buf)
        except Exception as exc:
            last_exc = exc
    assert last_exc is not None
    raise last_exc

# 远程更新清单地址（已在上方定义 GITHUB_MANIFEST_URL / R2_MANIFEST_URL）


OBSOLETE_UPDATE_FILES: tuple[str, ...] = (
    "卸载NIKKI++.exe",
    "service/contacts/contact_5.txt",
    "data/factor_cache_3.0.3.npz",
)


def cleanup_old_update_files(base_dir: Path | None = None) -> int:
    """清理上次热更新替换可执行文件/DLL 后遗留的 .old 临时文件及旧版废弃文件。"""
    root = (base_dir or ROOT_DIR).resolve()
    removed = 0
    for old_p in (root / "_internal").rglob("*.old") if (root / "_internal").is_dir() else ():
        try:
            if old_p.is_file():
                old_p.unlink(); removed += 1
        except Exception:
            pass
    # 只有确认主程序存在时才清理根目录遗留副本。
    exe = root / "NIKKI++.exe"
    if exe.is_file() and exe.stat().st_size > 1024:
        for old_p in root.glob("*.old"):
            try:
                old_p.unlink(); removed += 1
            except Exception: pass
    for rel_name in OBSOLETE_UPDATE_FILES:
        obs_p = (root / rel_name).resolve()
        if not obs_p.is_relative_to(root):
            continue
        try:
            if obs_p.is_file():
                obs_p.unlink()
                removed += 1
        except Exception:
            pass
    return removed

PERSONAL_RELATIVE_FILES: tuple[str, ...] = (
    "data/accounts.json",
    "data/my_wardrobe.json",
    "data/my_wardrobe.csv",
    "data/my_makeups.json",
    "data/my_makeups.csv",
    "data/warehouse.json",
    "data/unmatched.json",
    "data/unmatched_makeups.json",
    "data/account_prefs.json",
    "data/manual_overrides.json",
    "data/record_checklist.json",
    "data/card_fingerprints.json",
    "app_settings.json",
    "appearance_config.json",
    "recorder_config.json",
)

PERSONAL_ALLOWLIST: frozenset[str] = frozenset(PERSONAL_RELATIVE_FILES)

# 更新覆盖时严禁触碰的个人数据/截图/设置/自定义主题路径，确保更新只替换程序与公开图鉴
PROTECTED_USER_PREFIXES: tuple[str, ...] = (
    "captures/",
    "captures_makeup/",
    "exports/",
    "data/accounts/",
    "data/accounts.json",
    "data/unmatched/",
    "data/unmatched_makeups/",
    "data/outfit_code_cache/",
    "assets/custom_",
)


def _is_protected_user_path(norm_rel: str) -> bool:
    low = norm_rel.replace("\\", "/").lstrip("/").lower()
    if low in {p.lower() for p in PERSONAL_RELATIVE_FILES}:
        return True
    return any(low.startswith(pref.lower()) for pref in PROTECTED_USER_PREFIXES)


def _parse_ver(v: str) -> tuple[int, ...]:
    parts: list[int] = []
    for seg in str(v or "").strip().lstrip("vV").split("."):
        digits = "".join(ch for ch in seg if ch.isdigit())
        if digits:
            parts.append(int(digits))
        else:
            break
    return tuple(parts) if parts else (0,)


def _read_local_data_version() -> str:
    if META_JSON.is_file():
        try:
            obj = json.loads(META_JSON.read_text(encoding="utf-8"))
            if isinstance(obj, dict):
                return str(obj.get("game_version") or "")
        except Exception:
            pass
    return ""


def get_local_version_info() -> dict[str, Any]:
    return {
        "app_version": APP_VERSION,
        "data_version": _read_local_data_version(),
        "configured": bool(UPDATE_MANIFEST_URL.strip()),
    }



def _fetch_manifest_bounded(url: str, timeout: float) -> dict[str, Any]:
    result: dict[str, Any] = {}
    done = threading.Event()
    def worker() -> None:
        try:
            req = urllib.request.Request(url, headers={"User-Agent": f"NIKKI++/{APP_VERSION}"})
            with urllib.request.build_opener().open(req, timeout=timeout) as resp:
                result["raw"] = resp.read()
        except Exception as exc:
            result["error"] = exc
        finally:
            done.set()
    threading.Thread(target=worker, name="nikki-manifest-check", daemon=True).start()
    if not done.wait(max(0.1, timeout)):
        raise TimeoutError("manifest request deadline exceeded")
    if "error" in result:
        raise result["error"]
    parsed = json.loads(result.get("raw", b"").decode("utf-8", errors="replace"))
    if not isinstance(parsed, dict):
        raise ValueError("invalid update manifest")
    return parsed


def check_for_updates(enabled: bool = True, timeout: float = 8.0, lang: str = "zh") -> dict[str, Any]:
    global _LAST_MANIFEST_SOURCE
    local_data_ver = _read_local_data_version()
    base: dict[str, Any] = {
        "ok": True,
        "enabled": bool(enabled),
        "configured": bool(GITHUB_MANIFEST_URL.strip() or R2_MANIFEST_URL.strip()),
        "has_update": False,
        "status": "up_to_date",
        "label": t_ui("upd.label_latest"),
        "app_version": APP_VERSION,
        "data_version": local_data_ver,
        "latest_version": APP_VERSION,
        "latest_data_version": local_data_ver,
        "package_url": "",
        "fallback_urls": [],
        "wincheng": {},
        "winshu": {},
        "update_plan": [],
        "sha256": "",
        "notes": "",
        "manifest_source": _LAST_MANIFEST_SOURCE,
        "message": "",
    }
    if not enabled:
        base["status"] = "disabled"
        base["message"] = "已关闭获取更新"
        return base

    remote: dict[str, Any] | None = None
    last_exc: Exception | None = None
    probes = (
        ("github", GITHUB_MANIFEST_URL.strip(), min(3.0, float(timeout))),
        ("r2", R2_MANIFEST_URL.strip(), float(timeout)),
    )
    for src_name, m_url, p_timeout in probes:
        if not m_url:
            continue
        try:
            remote = _fetch_manifest_bounded(m_url, p_timeout)
            _LAST_MANIFEST_SOURCE = src_name
            break
        except Exception as exc:
            last_exc = exc

    if remote is None:
        base["ok"] = False
        base["status"] = "check_failed"
        base["label"] = "检查失败"
        base["message"] = "检查更新失败，请稍后重试"
        return base

    try:
        latest_app = str(remote.get("app_version") or APP_VERSION).strip()
        latest_data = str(remote.get("data_version") or local_data_ver).strip()
        pkg_url = str(remote.get("package_url") or "").strip()
        wincheng = remote.get("wincheng") if isinstance(remote.get("wincheng"), dict) else {}
        winshu = remote.get("winshu") if isinstance(remote.get("winshu"), dict) else {}
        raw_fallbacks = remote.get("fallback_urls")
        fallback_urls: list[Any] = []
        if isinstance(raw_fallbacks, list):
            for entry in raw_fallbacks:
                if isinstance(entry, str) and entry.strip():
                    fallback_urls.append(entry.strip())
                elif isinstance(entry, dict) and str(entry.get("url") or "").strip():
                    fallback_urls.append(
                        {
                            "url": str(entry.get("url") or "").strip(),
                            "sha256": str(entry.get("sha256") or "").strip().lower(),
                        }
                    )
        sha = str(remote.get("sha256") or "").strip().lower()
        notes = str(remote.get("notes") or "").strip()
        notes_i18n = remote.get("notes_i18n")
        if isinstance(notes_i18n, dict):
            loc_notes = (
                notes_i18n.get(lang)
                or notes_i18n.get("en")
                or notes_i18n.get("zh")
                or ""
            )
            if str(loc_notes).strip():
                notes = str(loc_notes).strip()

        has_app_upd = _parse_ver(latest_app) > _parse_ver(APP_VERSION)
        has_data_upd = bool(latest_data) and _parse_ver(latest_data) > _parse_ver(local_data_ver)
        has_update = has_app_upd or has_data_upd
        # 1.2.4 是拆分逻辑的过渡版：旧版本仍走完整包；新版本优先按程序/数据包字段选择。
        update_plan: list[str] = []
        if _parse_ver(APP_VERSION) >= _parse_ver("1.2.4"):
            if has_app_upd and wincheng.get("url"):
                update_plan.append("wincheng")
            if has_data_upd and winshu.get("url"):
                update_plan.append("winshu")
        base.update(
            {
                "has_update": has_update,
                "status": "update_available" if has_update else "up_to_date",
                "label": t_ui("upd.label_available") if has_update else t_ui("upd.label_latest"),
                "latest_version": latest_app,
                "latest_data_version": latest_data,
                "package_url": pkg_url,
                "fallback_urls": fallback_urls,
                "wincheng": wincheng,
                "winshu": winshu,
                "update_plan": update_plan,
                "sha256": sha,
                "notes": notes,
                "manifest_source": _LAST_MANIFEST_SOURCE,
                "message": t_ui("upd.msg_available") if has_update else t_ui("upd.msg_latest"),
            }
        )
        return base
    except Exception as exc:
        base["ok"] = False
        base["status"] = "check_failed"
        base["label"] = "检查失败"
        base["message"] = "检查更新失败，请稍后重试"
        return base


def _is_safe_rel_path(member_name: str) -> Path | None:
    norm = member_name.replace("\\", "/").lstrip("/")
    if not norm or norm.endswith("/"):
        return None
    if ":" in norm or norm.startswith("/"):
        return None
    parts = norm.split("/")
    if any(p in ("", ".", "..") for p in parts):
        return None
    return Path(*parts)


def select_update_packages(status: dict[str, Any]) -> list[dict[str, Any]]:
    plan = list(status.get("update_plan") or [])
    if _parse_ver(APP_VERSION) >= _parse_ver("1.2.4") and plan:
        out=[]
        for kind in plan:
            item = status.get(kind) if isinstance(status.get(kind), dict) else {}
            if item.get("url"):
                out.append({"kind":kind,"package_url":str(item.get("url") or ""),"sha256":str(item.get("sha256") or ""),"fallback_urls":item.get("fallback_urls") or []})
        if out: return out
    return [{"kind":"full","package_url":str(status.get("package_url") or ""),"sha256":str(status.get("sha256") or ""),"fallback_urls":status.get("fallback_urls") or []}]


def select_update_package(status: dict[str, Any]) -> dict[str, Any]:
    """选择当前版本应安装的包。<=1.2.3 永远使用完整包，避免旧数据缺失。"""
    plan = list(status.get("update_plan") or [])
    if _parse_ver(APP_VERSION) >= _parse_ver("1.2.4") and plan:
        kind = plan[0]
        item = status.get(kind) if isinstance(status.get(kind), dict) else {}
        return {"kind": kind, "package_url": str(item.get("url") or ""), "sha256": str(item.get("sha256") or ""), "fallback_urls": item.get("fallback_urls") or []}
    return {"kind": "full", "package_url": str(status.get("package_url") or ""), "sha256": str(status.get("sha256") or ""), "fallback_urls": status.get("fallback_urls") or []}



def apply_update(
    package_url: str,
    sha256: str = "",
    timeout: float = 30.0,
    progress_cb: Callable[[str, int, str], None] | None = None,
    fallback_urls: list[Any] | None = None,
) -> dict[str, Any]:
    url = str(package_url or "").strip()
    expected_primary_sha = str(sha256 or "").strip().lower()

    candidates: list[tuple[str, str]] = []
    seen_urls: set[str] = set()
    if url:
        candidates.append((url, expected_primary_sha))
        seen_urls.add(url)
    for entry in fallback_urls or []:
        if isinstance(entry, str):
            fb_url = entry.strip()
            fb_sha = expected_primary_sha
        elif isinstance(entry, dict):
            fb_url = str(entry.get("url") or "").strip()
            fb_sha = str(entry.get("sha256") or "").strip().lower()
        else:
            continue
        if fb_url and fb_url not in seen_urls:
            candidates.append((fb_url, fb_sha))
            seen_urls.add(fb_url)

    if not candidates:
        return {"ok": False, "error": t_ui("upd.err_no_repo")}
    # 若检测阶段已判定 GitHub 不可达并转由 R2 检出，则下载阶段直接优先 R2 线路，节省超时等待
    if _LAST_MANIFEST_SOURCE == "r2":
        r2_cands = [c for c in candidates if "dl.120655.xyz" in c[0].lower()]
        other_cands = [c for c in candidates if "dl.120655.xyz" not in c[0].lower()]
        if r2_cands:
            candidates = r2_cands + other_cands
    try:
        blob: bytes | None = None
        last_err: Exception | None = None
        for idx, (cand_url, cand_sha) in enumerate(candidates):
            try:
                if progress_cb:
                    if idx == 0:
                        progress_cb("connecting", 0, t_ui("upd.connecting"))
                    else:
                        progress_cb("connecting", 0, t_ui("upd.switching_mirror"))
                req = urllib.request.Request(cand_url, headers={"User-Agent": f"NIKKI++/{APP_VERSION}"})
                data = _open_url_resilient(req, timeout=timeout, progress_cb=progress_cb)
                if progress_cb:
                    progress_cb("verifying", 100, t_ui("upd.verifying"))
                if cand_sha:
                    actual = hashlib.sha256(data).hexdigest().lower()
                    if actual != cand_sha:
                        raise ValueError(t_ui("upd.err_sha"))
                blob = data
                break
            except Exception as exc:
                last_err = exc
                continue
        if blob is None:
            return {"ok": False, "error": t_ui("upd.err_all_mirrors")}

        updated_files = 0
        skipped_protected = 0
        replaced_locked = 0
        root_resolved = ROOT_DIR.resolve()
        stage_root = root_resolved / f".nikki-update-{os.getpid()}-{secrets.token_hex(4)}"
        stage_root.mkdir(parents=True, exist_ok=False)
        staged_dir = stage_root / "staged"
        backup_dir = stage_root / "backup"
        staged_dir.mkdir()
        backup_dir.mkdir()
        applied: list[tuple[Path, Path | None, Path | None]] = []

        def _files_identical(a: Path, b: Path) -> bool:
            try:
                if a.stat().st_size != b.stat().st_size:
                    return False
                ha, hb = hashlib.sha256(), hashlib.sha256()
                with a.open("rb") as fa, b.open("rb") as fb:
                    while True:
                        ca = fa.read(1024 * 1024)
                        cb = fb.read(1024 * 1024)
                        if not ca and not cb:
                            break
                        if ca != cb:
                            return False
                        ha.update(ca)
                        hb.update(cb)
                return ha.digest() == hb.digest()
            except OSError:
                return False
        try:
            with zipfile.ZipFile(io.BytesIO(blob), "r") as zf:
                corrupt_member = zf.testzip()
                if corrupt_member:
                    raise zipfile.BadZipFile("update archive CRC validation failed")
                members = [info for info in zf.infolist() if not info.is_dir()]
                top_segments = {
                    info.filename.replace("\\", "/").lstrip("/").split("/")[0]
                    for info in members
                    if "/" in info.filename.replace("\\", "/").lstrip("/")
                }
                strip_prefix = ""
                if len(top_segments) == 1:
                    only_top = next(iter(top_segments))
                    if all(info.filename.replace("\\", "/").lstrip("/").startswith(only_top + "/") for info in members):
                        strip_prefix = only_top + "/"

                safe_members: list[tuple[zipfile.ZipInfo, Path]] = []
                for info in members:
                    raw_name = info.filename.replace("\\", "/").lstrip("/")
                    if strip_prefix and raw_name.startswith(strip_prefix):
                        raw_name = raw_name[len(strip_prefix):]
                    rel = _is_safe_rel_path(raw_name)
                    if rel is None:
                        continue
                    if _is_protected_user_path(rel.as_posix()):
                        skipped_protected += 1
                        continue
                    target = (root_resolved / rel).resolve()
                    if not target.is_relative_to(root_resolved):
                        continue
                    safe_members.append((info, rel))

                total_members = max(1, len(safe_members))
                last_emit = 0.0
                for idx, (info, rel) in enumerate(safe_members, start=1):
                    staged = staged_dir / rel
                    staged.parent.mkdir(parents=True, exist_ok=True)
                    with zf.open(info, "r") as src, staged.open("wb") as dst:
                        shutil.copyfileobj(src, dst, length=1024 * 1024)
                    if progress_cb:
                        now = time.monotonic()
                        if now - last_emit >= 0.15 or idx == total_members:
                            last_emit = now
                            progress_cb("staging", int(idx * 40 / total_members), t_ui("upd.staging", cur=idx, total=total_members))

            # 所有文件已解压并通过 CRC 校验后才开始替换；跳过未变更文件，避免无意义触碰运行中资源。
            for idx, (_, rel) in enumerate(safe_members, start=1):
                staged = staged_dir / rel
                target = (root_resolved / rel).resolve()
                if not target.is_relative_to(root_resolved):
                    continue
                if target.is_file() and _files_identical(staged, target):
                    try:
                        staged.unlink(missing_ok=True)
                    except OSError:
                        pass
                    if progress_cb:
                        pct = 40 + int(idx * 60 / max(1, len(safe_members)))
                        progress_cb("extracting", pct, t_ui("upd.extracting", pct=pct))
                    continue
                target.parent.mkdir(parents=True, exist_ok=True)
                backup = None
                old_path_created: Path | None = None
                if target.is_file():
                    backup = backup_dir / rel
                    backup.parent.mkdir(parents=True, exist_ok=True)
                    shutil.copy2(target, backup)
                try:
                    os.replace(staged, target)
                except PermissionError:
                    if target.is_file():
                        old_path = target.with_name(target.name + ".old")
                        try:
                            old_path.unlink(missing_ok=True)
                        except PermissionError:
                            old_path = target.with_name(f"{target.name}.old.{os.getpid()}")
                        try:
                            os.replace(target, old_path)
                            old_path_created = old_path
                            try:
                                os.replace(staged, target)
                            except Exception:
                                if old_path.exists():
                                    os.replace(old_path, target)
                                    old_path_created = None
                                raise
                            replaced_locked += 1
                        except PermissionError:
                            # 某些只读共享打开的运行中文件（如 base_library.zip）禁止改名，回退原位覆盖写入。
                            shutil.copyfile(staged, target)
                            try:
                                staged.unlink(missing_ok=True)
                            except OSError:
                                pass
                            replaced_locked += 1
                    else:
                        raise
                applied.append((target, backup, old_path_created))
                updated_files += 1
                if progress_cb:
                    pct = 40 + int(idx * 60 / max(1, len(safe_members)))
                    progress_cb("extracting", pct, t_ui("upd.extracting", pct=pct))
        except Exception:
            # 发生磁盘错误或文件占用时，按相反顺序恢复已替换文件。
            for target, backup, old_path_created in reversed(applied):
                displaced = target.with_name(target.name + ".rollback-new")
                moved_current = False
                try:
                    if backup and backup.is_file():
                        try:
                            if target.exists():
                                os.replace(target, displaced)
                                moved_current = True
                            try:
                                os.replace(backup, target)
                            except Exception:
                                if moved_current and displaced.exists():
                                    os.replace(displaced, target)
                                raise
                            if displaced.exists():
                                displaced.unlink()
                        except PermissionError:
                            shutil.copyfile(backup, target)
                    elif target.exists():
                        target.unlink()
                except Exception:
                    # Keep the backup inside the transaction directory if Windows refuses a locked-file rollback.
                    pass
                if old_path_created and old_path_created.exists():
                    try:
                        old_path_created.unlink(missing_ok=True)
                    except OSError:
                        pass
            raise
        finally:
            shutil.rmtree(stage_root, ignore_errors=True)

        for rel_name in OBSOLETE_UPDATE_FILES:
            obs_p = (root_resolved / rel_name).resolve()
            if not obs_p.is_relative_to(root_resolved):
                continue
            try:
                if obs_p.is_file():
                    obs_p.unlink()
            except Exception:
                pass
        if progress_cb:
            progress_cb("done", 100, t_ui("upd.done"))
        msg = f"更新已完成（已更新 {updated_files} 个文件，已保留全部个人数据与设置）"
        if replaced_locked > 0:
            msg += t_ui("upd.done_restart")
        return {
            "ok": True,
            "updated_files": updated_files,
            "skipped_protected": skipped_protected,
            "requires_restart": replaced_locked > 0,
            "message": msg,
        }
    except Exception:
        return {"ok": False, "error": t_ui("upd.err_apply")}


def _collect_personal_files(base_dir: Path) -> list[tuple[str, Path]]:
    found: list[tuple[str, Path]] = []
    for rel in PERSONAL_RELATIVE_FILES:
        p = base_dir / rel
        if p.is_file():
            found.append((rel, p))
    accounts_dir = base_dir / "data" / "accounts"
    acc_personal_names = {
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
    }
    if accounts_dir.is_dir():
        for acc_p in sorted(accounts_dir.iterdir()):
            if not acc_p.is_dir():
                continue
            for fn in sorted(acc_personal_names):
                fp = acc_p / fn
                if fp.is_file():
                    found.append((f"data/accounts/{acc_p.name}/{fn}", fp))
    assets_dir = base_dir / "assets"
    if assets_dir.is_dir():
        for p in sorted(assets_dir.iterdir()):
            if p.is_file() and p.name.startswith("custom_"):
                found.append((f"assets/{p.name}", p))
    return found


ACCOUNT_PERSONAL_FILES: tuple[str, ...] = (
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
_ACCOUNT_PERSONAL_SET: frozenset[str] = frozenset(ACCOUNT_PERSONAL_FILES)


def _safe_filename_part(raw: str) -> str:
    cleaned = "".join(ch for ch in str(raw or "") if ch not in '\\/:*?"<>|\r\n\t').strip()
    return cleaned[:24] or "account"


def _collect_account_files(account_id: str | None = None) -> tuple[dict[str, Any] | None, list[tuple[str, Path]]]:
    """Collect ONLY the selected (active) account's personal files."""
    from . import accounts as _acc

    if account_id:
        lst = _acc.list_accounts_with_stats().get("accounts") or []
        acc = next((a for a in lst if a.get("id") == account_id), None)
        if not acc:
            return None, []
        aid = str(account_id)
    else:
        acc = _acc.get_active_account()
        if not acc:
            return None, []
        aid = str(acc.get("id") or "")
    ap = _acc.get_account_paths(aid)
    mapping: list[tuple[str, Path]] = [
        ("my_wardrobe.json", ap.my_wardrobe_json),
        ("my_wardrobe.csv", ap.my_wardrobe_csv),
        ("my_makeups.json", ap.my_makeups_json),
        ("my_makeups.csv", ap.my_makeups_csv),
        ("warehouse.json", ap.warehouse_json),
        ("unmatched.json", ap.unmatched_json),
        ("unmatched_makeups.json", ap.unmatched_makeups_json),
        ("account_prefs.json", ap.account_prefs_json),
        ("manual_overrides.json", ap.manual_overrides_json),
        ("record_checklist.json", ap.record_checklist_json),
        ("card_fingerprints.json", ap.card_fingerprints_json),
    ]
    found = [(fn, p) for fn, p in mapping if p.is_file()]
    return acc, found


def export_personal_data(
    base_dir: Path | None = None,
    out_dir: Path | None = None,
    reveal_in_explorer: bool = True,
    account_id: str | None = None,
) -> dict[str, Any]:
    """Export ONLY the currently selected (active) account's personal data into a portable ZIP."""
    root = (base_dir or ROOT_DIR).resolve()
    export_dir = (out_dir or (root / "exports")).resolve()
    export_dir.mkdir(parents=True, exist_ok=True)

    acc, files = _collect_account_files(account_id=account_id)
    if not acc:
        from .i18n import t_ui, ui_text
        return {
            "ok": False,
            "error": ui_text(
                "当前没有可导出的选中账号",
                "目前沒有可匯出的選取帳號",
                "No active account selected to export",
                "エクスポートするアカウントが選択されていません",
            ),
        }

    acc_name = str(acc.get("name") or acc.get("id") or "account")
    acc_region = str(acc.get("region") or "cn").strip().lower()
    safe_name = _safe_filename_part(acc_name)
    ts = dt.datetime.now().strftime("%Y%m%d_%H%M%S")
    zip_path = export_dir / f"NIKKI++_{safe_name}_{ts}.zip"

    manifest = {
        "format": "account_v2",
        "app_version": APP_VERSION,
        "data_version": _read_local_data_version(),
        "exported_at": dt.datetime.now(dt.timezone.utc).isoformat(),
        "account": {
            "name": acc_name,
            "region": acc_region,
        },
        "files": [f"account/{fn}" for fn, _ in files],
    }

    with zipfile.ZipFile(zip_path, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        zf.writestr("manifest.json", json.dumps(manifest, ensure_ascii=False, indent=2))
        for fn, full_p in files:
            zf.write(full_p, arcname=f"account/{fn}")

    if reveal_in_explorer and sys.platform == "win32":
        try:
            subprocess.Popen(["explorer", "/select,", str(zip_path)])
        except Exception:
            pass

    return {
        "ok": True,
        "path": str(zip_path),
        "dir": str(export_dir),
        "file_count": len(files),
        "account_name": acc_name,
        "account_id": str(acc.get("id") or ""),
        "region": acc_region,
    }


def _is_allowed_personal_member(norm_rel: str) -> bool:
    if norm_rel in PERSONAL_ALLOWLIST:
        return True
    if norm_rel.startswith("data/accounts/"):
        parts = norm_rel.split("/")
        if len(parts) == 4 and parts[3] in {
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
        }:
            return True
    if norm_rel.startswith("assets/custom_") and "/" not in norm_rel[len("assets/"):]:
        return True
    return False


def _sanitize_unmatched_file(path: Path) -> int:
    """Validate unmatched*.json structure and strip entries with unsafe file names."""
    from .io_utils import atomic_write_json, safe_child_file

    if not path.is_file():
        return 0
    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
    except Exception:
        return 0
    if not isinstance(raw, dict):
        atomic_write_json(path, {"capture_session": "", "count": 0, "items": []})
        return 1
    items = raw.get("items")
    if not isinstance(items, list):
        raw["items"] = []
        raw["count"] = 0
        atomic_write_json(path, raw)
        return 1
    clean_items: list[dict[str, Any]] = []
    dropped = 0
    for it in items:
        if not isinstance(it, dict):
            dropped += 1
            continue
        fval = it.get("file")
        if fval is not None and str(fval) != "":
            if safe_child_file(path.parent / "unmatched", str(fval)) is None:
                dropped += 1
                continue
        clean_items.append(it)
    if dropped > 0 or raw.get("count") != len(clean_items):
        raw["items"] = clean_items
        raw["count"] = len(clean_items)
        atomic_write_json(path, raw)
    return dropped


def import_personal_data(zip_path: Path, base_dir: Path | None = None) -> dict[str, Any]:
    """Import an account backup ZIP into a BRAND-NEW account without touching any existing accounts."""
    from . import accounts as _acc
    from .i18n import ui_text

    zp = Path(zip_path)
    if not zp.is_file():
        return {"ok": False, "error": ui_text("所选备份文件不存在", "所選備份檔案不存在", "Selected backup file not found", "選択したバックアップファイルが見つかりません")}

    # Extract account files into memory first so we never create an empty account on failure
    manifest_info: dict[str, Any] = {}
    extracted: dict[str, bytes] = {}
    try:
        with zipfile.ZipFile(zp, "r") as zf:
            names = [i.filename for i in zf.infolist() if not i.is_dir()]
            if "manifest.json" in names:
                try:
                    parsed_m = json.loads(zf.read("manifest.json").decode("utf-8", errors="replace"))
                    if isinstance(parsed_m, dict):
                        manifest_info = parsed_m
                except Exception:
                    manifest_info = {}

            # 1) Preferred format: account_v2 -> account/<filename>
            for raw_name in names:
                rel = _is_safe_rel_path(raw_name)
                if rel is None:
                    continue
                norm = rel.as_posix()
                if norm.startswith("account/"):
                    fn = norm.split("/", 1)[1]
                    if "/" not in fn and fn in _ACCOUNT_PERSONAL_SET:
                        extracted[fn] = zf.read(raw_name)

            # 2) Legacy single-account fallback: data/<filename>
            if not extracted:
                for raw_name in names:
                    rel = _is_safe_rel_path(raw_name)
                    if rel is None:
                        continue
                    norm = rel.as_posix()
                    if norm.startswith("data/"):
                        rest = norm[len("data/"):]
                        if "/" not in rest and rest in _ACCOUNT_PERSONAL_SET:
                            extracted[rest] = zf.read(raw_name)

            # 3) Legacy multi-account fallback: pick first data/accounts/acc_X/<filename>
            if not extracted:
                first_acc_dir = ""
                for raw_name in sorted(names):
                    rel = _is_safe_rel_path(raw_name)
                    if rel is None:
                        continue
                    parts = rel.as_posix().split("/")
                    if len(parts) == 4 and parts[0] == "data" and parts[1] == "accounts" and parts[3] in _ACCOUNT_PERSONAL_SET:
                        if not first_acc_dir:
                            first_acc_dir = parts[2]
                        if parts[2] == first_acc_dir:
                            extracted[parts[3]] = zf.read(raw_name)
    except zipfile.BadZipFile:
        return {"ok": False, "error": ui_text("文件不是有效的 ZIP 备份包", "檔案不是有效的 ZIP 備份包", "Invalid ZIP backup file", "有効な ZIP バックアップではありません")}
    except Exception as exc:
        return {
            "ok": False,
            "error": ui_text(
                f"导入失败：{exc}",
                f"匯入失敗：{exc}",
                f"Import failed: {exc}",
                f"インポートに失敗しました：{exc}",
            ),
        }

    if not extracted:
        return {"ok": False, "error": ui_text("备份包中未找到可恢复的账号数据文件", "備份包中未找到可恢復的帳號資料檔案", "No valid account data files found in backup", "バックアップ内に有効なアカウントデータが見つかりません")}

    acc_meta = manifest_info.get("account") if isinstance(manifest_info.get("account"), dict) else {}
    raw_name = str(acc_meta.get("name") or "").strip()
    if not raw_name:
        raw_name = ui_text("导入账号", "匯入帳號", "Imported Account", "インポートアカウント")
    raw_region = str(acc_meta.get("region") or "cn").strip().lower()
    if raw_region not in _acc.VALID_REGIONS:
        raw_region = "cn"

    created_res = _acc.create_account(name=raw_name, region=raw_region)
    if not created_res.get("ok") or not created_res.get("created_id"):
        return {"ok": False, "error": created_res.get("error") or t_ui("err.create_account_failed")}

    new_id = str(created_res["created_id"])
    ap = _acc.get_account_paths(new_id)
    dest_map: dict[str, Path] = {
        "my_wardrobe.json": ap.my_wardrobe_json,
        "my_wardrobe.csv": ap.my_wardrobe_csv,
        "my_makeups.json": ap.my_makeups_json,
        "my_makeups.csv": ap.my_makeups_csv,
        "warehouse.json": ap.warehouse_json,
        "unmatched.json": ap.unmatched_json,
        "unmatched_makeups.json": ap.unmatched_makeups_json,
        "account_prefs.json": ap.account_prefs_json,
        "manual_overrides.json": ap.manual_overrides_json,
        "record_checklist.json": ap.record_checklist_json,
        "card_fingerprints.json": ap.card_fingerprints_json,
    }

    restored: list[str] = []
    sanitized_dropped = 0
    for fn, data_bytes in extracted.items():
        target = dest_map.get(fn)
        if target is None:
            continue
        target.parent.mkdir(parents=True, exist_ok=True)
        tmp = target.with_name(f"{target.name}.tmp.{os.getpid()}")
        tmp.write_bytes(data_bytes)
        os.replace(tmp, target)
        restored.append(fn)
        if target.name in ("unmatched.json", "unmatched_makeups.json"):
            sanitized_dropped += _sanitize_unmatched_file(target)

    _acc.switch_account(new_id)
    created_acc = next((a for a in (created_res.get("accounts") or []) if a.get("id") == new_id), {})
    created_name = str(created_acc.get("name") or raw_name)

    return {
        "ok": True,
        "restored_files": restored,
        "count": len(restored),
        "account_id": new_id,
        "account_name": created_name,
        "region": raw_region,
        "sanitized_dropped": sanitized_dropped,
    }
