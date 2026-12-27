"""发版闸门：全源码未定义名扫描（漏 import 必现 NameError 的那类）。

1.2.4 recorder.py 漏 import os、1.2.13 updater.py 漏 import t_ui，
两次都是批量改动引入、静态读逻辑没看出来、真跑才爆。
本脚本用 pyflakes 只报 undefined name，任何一处即退出码 1，
流水线与本地打包前必须先跑它，过了才许打包发版。
用法：python tools/check_undefined.py [目录，默认 src]
"""
import subprocess
import sys
try:
    sys.stdout.reconfigure(encoding='utf-8', errors='replace')
except Exception:
    pass
from pathlib import Path

root = Path(__file__).resolve().parent.parent
target = sys.argv[1] if len(sys.argv) > 1 else str(root / "src")
if not Path(target).exists():
    print(f"扫描目标不存在：{target}，禁止假通过。")
    sys.exit(2)
proc = subprocess.run(
    [sys.executable, "-m", "pyflakes", target],
    capture_output=True, text=True,
)
bad = [ln for ln in (proc.stdout + proc.stderr).splitlines() if "undefined name" in ln or "invalid syntax" in ln]
if bad:
    print("未定义名扫描失败，禁止打包发版：")
    print("\n".join(bad))
    sys.exit(1)
if proc.returncode not in (0, 1) or "No module named" in proc.stderr:
    print("pyflakes 未安装，先 pip install pyflakes 再跑本闸门。")
    print(proc.stderr.strip())
    sys.exit(2)
print(f"未定义名扫描通过：{target} 零未定义名。")
