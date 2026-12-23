#!/usr/bin/env python3
"""Anti-regression i18n audit script for NIKKI++.

Checks:
1. 100% key parity across src/ui/i18n/{zh,tw,en,ja}.json
2. Zero CJK characters in src/ui/i18n/en.json
3. Zero non-data-i18n visible CJK in src/ui/index.html (language labels whitelisted)
4. Zero unexpected non-internal CJK in src/ui/app.js (internal category/key IDs whitelisted)
5. Zero leftover _BALL_I18N or legacy hardcoded user-facing error/title suffixes in Python sources
"""
from __future__ import annotations

import json
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SRC = ROOT / "src"
I18N_DIR = SRC / "ui" / "i18n"
CJK_RE = re.compile(r"[\u4e00-\u9fff]")

JS_INTERNAL_TOKENS = (
    "全部", "发型", "连衣裙", "外套", "上衣", "下装", "袜子", "鞋子",
    "饰品/", "妆容/", "原色", "焕新", "进化", "已拥有", "未拥有", "已焕新",
    "可染色", "进化满进妆", "未知", "匹配度", "星冕", "奇迹(8)", "全部星级",
    "全部标签", "全部风格", "进$", "'星'", "'1进'", "'2进'", "'满进'", "'常规妆'", "'满进妆'",
)

PY_FORBIDDEN_SUBSTRINGS = (
    "_BALL_I18N",
    'default_title = f"{base_title}（自定义）"',
    'return f"{suit} · 搭配"',
    'return f"搭配 {code}"',
    'return {"ok": False, "error": "参数格式无效"}',
    'return {"ok": False, "error": "未识别到有效搭配码"}',
    'return {"ok": False, "error": "账号不存在"}',
    'return {"ok": False, "error": "未找到该搭配码记录"}',
    'return {"ok": False, "error": "未找到该自定义搭配记录"}',
    'return {"ok": False, "error": "妆容图鉴库中未收录该妆容，暂无法计算平替。"',
)


def main() -> int:
    errors: list[str] = []

    # 1. JSON parity
    packs: dict[str, dict[str, str]] = {}
    for lang in ("zh", "tw", "en", "ja"):
        fp = I18N_DIR / f"{lang}.json"
        if not fp.is_file():
            errors.append(f"Missing i18n file: {fp}")
            continue
        packs[lang] = json.loads(fp.read_text(encoding="utf-8"))

    if len(packs) == 4:
        all_keys = set().union(*[set(p.keys()) for p in packs.values()])
        for lang in ("zh", "tw", "en", "ja"):
            miss = sorted(all_keys - set(packs[lang].keys()))
            if miss:
                errors.append(f"{lang}.json missing {len(miss)} keys: {miss[:10]}")

        # 2. Zero CJK in en.json
        en_cjk = [(k, v) for k, v in packs["en"].items() if CJK_RE.search(str(v))]
        if en_cjk:
            errors.append(f"en.json contains {len(en_cjk)} CJK values: {en_cjk[:5]}")

    # 3. index.html visible CJK without data-i18n
    html = (SRC / "ui" / "index.html").read_text(encoding="utf-8")
    html_nc = re.sub(r"<!--.*?-->", "", html, flags=re.S)
    for idx, line in enumerate(html_nc.splitlines(), 1):
        if CJK_RE.search(line) and "data-i18n" not in line:
            if not any(lbl in line for lbl in ("简体中文", "繁體中文", "日本語")):
                errors.append(f"index.html:L{idx} unlocalized CJK: {line.strip()[:100]}")

    # 4. app.js non-whitelisted CJK code lines
    js = (SRC / "ui" / "app.js").read_text(encoding="utf-8")
    for idx, line in enumerate(js.splitlines(), 1):
        s = line.strip()
        if s.startswith("//") or s.startswith("*") or s.startswith("/*"):
            continue
        code = re.sub(r"//.*$", "", line)
        if CJK_RE.search(code):
            if not any(tok in code for tok in JS_INTERNAL_TOKENS):
                errors.append(f"app.js:L{idx} unexpected CJK: {code.strip()[:100]}")

    # 5. Forbidden legacy patterns in Python sources
    for py in sorted(SRC.rglob("*.py")):
        rel = py.relative_to(ROOT).as_posix()
        txt = py.read_text(encoding="utf-8")
        for pat in PY_FORBIDDEN_SUBSTRINGS:
            if pat in txt:
                errors.append(f"{rel}: forbidden legacy pattern: {pat}")

    # 6. Zero raw CJK in return {"ok": False, "error": ...} across app.py and core/*.py
    err_ret_re = re.compile(r'return\s*\{\s*"ok"\s*:\s*False\s*,\s*"error"\s*:\s*f?"[^"]*[一-鿿]')
    for py in [SRC / "app.py", *sorted((SRC / "core").glob("*.py"))]:
        rel = py.relative_to(ROOT).as_posix()
        for idx, line in enumerate(py.read_text(encoding="utf-8").splitlines(), 1):
            if err_ret_re.search(line) and "t_ui(" not in line and "ui_text(" not in line:
                errors.append(f"{rel}:L{idx} raw CJK error return: {line.strip()[:100]}")

    # Summary
    key_cnt = len(packs.get("zh", {}))
    if errors:
        print(f"I18N AUDIT FAILED ({len(errors)} issues):")
        for e in errors[:50]:
            print(f"  - {e}")
        return 1

    print(f"I18N AUDIT PASSED (4 packs x {key_cnt} keys, 0 CJK in en.json, 0 HTML leaks, 0 JS leaks, 0 legacy Python patterns)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
