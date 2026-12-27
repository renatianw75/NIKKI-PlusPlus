# NIKKI++ release rules

- `update/update_manifest.jsonc` is a permanent compatibility file for versions 1.0.0–1.1.3. Keep it synchronized with `update_manifest.json`; never delete or rename it.
- `package_url` and `fallback_urls` are the legacy full-package route for <=1.2.3.
- Starting with 1.2.5, `wincheng` is the program package and `winshu` is the data package. Keep names unchanged.
- Personal data paths must remain protected during updates.


## v1.2.4 结构性 Bug 与更新教训（务必遵守）

`1.2.4` 软件自带的“自动更新功能”存在两处缺陷：

1. **不能动 `_internal/` 里的系统库**：`1.2.4` 运行时会锁死 `_internal/base_library.zip`。如果更新包 `wincheng.zip` 包含 `_internal/`，`1.2.4` 更新到一半试图替换它时会直接报错退出。→ **以后打 `wincheng.zip` 不要放 `_internal/`**（平时改代码只变 `NIKKI++.exe`、`ui/`、`service/`、`assets/`），只有以后升级 Python 或新增第三方依赖库时才需要放回。
2. **更新完会把文件权限锁死**：`1.2.4` 更新时使用 `tempfile.mkdtemp()` 创建了受限权限的临时目录，在管理员权限下把新文件移回安装目录会剥离 NTFS 继承权限，导致普通双击打不开，并残留 `.old` 垃圾文件。→ **必须在 `src/app.py` 永久保留 `_repair_update_permissions_and_cleanup()` 启动自愈代码**，确保从 `1.2.4` / 早期 `1.2.5` 自动重启后立刻恢复继承权限并清理 `.old`。

**一句话规则**：只要 `wincheng.zip` 不带 `_internal/` 且 `src/app.py` 保留启动自愈代码，`1.2.4` 就能一路顺利升到 `1.2.6`、`1.2.7` 及后续版本并自动修好。

## 未定义名闸门（1.2.4 / 1.2.13 两次漏 import 教训，务必遵守）

批量改动引入新名字时漏写 import，Python 打包与启动都不报错，真跑到那一行才 NameError：
`1.2.4` recorder.py 漏 `import os`（录入保存必现报错），`1.2.13` updater.py 漏
`from .i18n import t_ui`（自动更新联网前就死，前端静默显示「已是最新」，
已装用户服务端救不回，只能手动覆盖）。两次静态审查读逻辑都没看出来。

**硬规则：任何发版打包前必须先跑 `python tools/check_undefined.py`，
未定义名不为零禁止打包。** 云端流水线已内置此步，本地打包同样先跑。
审查更新链时必须真执行 `check_for_updates`（可 mock 清单），只读逻辑不算查过；
前端更新检查失败必须显示「检查失败」，禁止静默吞错装作已是最新。

## 云端打包依赖钉版本（2026-12-27 运行时事故教训，务必遵守）
wincheng 不带 _internal，exe 嵌入的依赖代码必须与随包 _internal 运行时同代。
流水线 pip install 必须钉死版本：numpy==1.26.4、pillow==13.0.0（与 1.3.0 本地包 _internal 一致，pywebview 升级前先核对）。
禁止不钉版本装最新：1.3.1–1.3.3 因 numpy 2.x 与旧 _internal 不匹配，更新用户启动即崩。
审查云端包必须对比 exe 嵌入依赖版本（PYZ 内 PIL._version/numpy.version）与 _internal，不能只看源码和清单；真机冒烟前不许称稳定。
- pywebview 已钉 6.2.1（2026-12-27）。已知漏洞不许只汇报不修：审查发现的每一项要么当场修，要么写明阻塞原因和谁能解，不许以「剩余事项」反复出现。
