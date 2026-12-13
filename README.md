# NIKKI++ · 无限暖暖智能辅助工具

> 本地离线运行 · 自动识图录衣 · 套装图鉴管理 · 搭配码解析与平替推荐

NIKKI++ 是一款面向《无限暖暖》（Infinity Nikki）玩家的轻量级 Windows 桌面辅助工具。所有识图、匹配、搭配码分析与个人衣柜/妆容数据均在 **本地离线处理与保存**，无需游戏账号登录，不读取或修改任何游戏内存数据。

---

## 核心功能

- **悬浮球自动录衣 / 录妆容**：在游戏内呼出悬浮球一键框选区域，支持自动翻页连录与手动补录，全量与增量两种模式可选。
- **高精度本地识图匹配**：基于多尺度视觉特征与局部色彩特征离线匹配服装（含焕新与进化档位）与妆容，未确定卡片支持人工Top候选一键确认。
- **服装与妆容图鉴总览**：按分类、星级、标签、染色可染性、齐套状态及持有状态检索全部图鉴，支持高清原图/详情预览与已拥有统计。
- **搭配码智能解析与平替推荐**：粘贴游戏内分享码或预设搭配文本，自动识别整套穿搭与染色方案，针对未拥有部件从你的本地衣柜/妆容库中按轮廓、材质、色板智能推荐平替，并可保存为自定义搭配仓库。
- **多套外观主题与自定义背景**：内置多套亮/暗主题、磨砂通透度调节、自定义背景图与程序图标，可导出/导入个人数据压缩包方便换机迁移。
- **本地一键检查更新**：内置 `update/update_manifest.json` 校验与增量热更新机制，更新时自动保护用户本地个人数据与配置文件不被覆盖。

---

## 仓库目录结构

```text
nikki5/
├── src/                        # 客户端源码（Python + 原生 WebView2 前端）
│   ├── app.py                  # 主程序入口、HTTP 静态服务、Win32 悬浮窗控制与 API 桥接
│   ├── core/                   # 核心识别、匹配、搭配码解析、平替推荐与更新模块
│   ├── ui/                     # 前端界面（HTML / CSS / JS）
│   ├── assets/                 # 默认图标、背景图与悬浮星素材
│   └── service/                # 隐私声明、使用教程图文、更新日志与联系方式
├── client/
│   └── NIKKI++/                # 预打包后的绿色客户端运行目录（含主程序与默认总库）
├── update/
│   └── update_manifest.json    # 远程自动更新清单（记录版本号、下载地址与 SHA256）
├── release/                    # 面向用户的整合压缩包输出目录（*.zip 由 GitHub Releases 分发）
├── .gitignore
└── README.md
```

---

## 快速使用（面向普通用户）

1. 前往本仓库 **Releases** 页面下载最新版整合压缩包：`NIKKI++_v1.0.0_Windows.zip`。
2. 将压缩包解压到任意非系统保护目录（例如 `D:\NIKKI++`）。
3. 双击运行目录内的 `NIKKI++.exe` 即可启动：
   - 首次运行会自动展示使用教程与隐私说明；
   - 默认不含有任何个人数据，录衣前可根据页面指引框选游戏衣柜区域；
   - 如需彻底卸载，直接运行同目录下的 `卸载NIKKI++.exe` 即可一键清理全部程序文件与快捷方式。

---

## 从源码运行与构建（面向开发者）

### 环境要求

- Windows 10 / 11 (x64)
- Python 3.12+
- Microsoft Edge WebView2 Runtime（Windows 11 默认自带）

### 源码启动

确保 `client/NIKKI++/data/` 目录下存在总库数据文件后，在 `src/` 目录执行：

```powershell
cd src
python app.py
```

源码模式会自动探测并加载同仓库 `client/NIKKI++/data/` 下的总库数据。

### 打包 Windows 可执行文件

在 `src/` 目录下使用 PyInstaller 打包到 `client/NIKKI++/`：

```powershell
cd src
pyinstaller --noconfirm --clean --onedir --contents-directory _internal --noconsole --name "NIKKI++" --icon "assets/default_app_icon.ico" --distpath "../client" app.py
```

---

## 自动更新机制

客户端内置自动更新检查（默认指向本仓库 `update/update_manifest.json`）：

- 清单地址：`https://raw.githubusercontent.com/renatianw75/NIKKI-PlusPlus/main/update/update_manifest.json`
- 更新过程会先验证压缩包 `sha256`，解压时自动跳过个人数据与配置文件（如 `my_wardrobe.json`、`my_makeups.json`、`warehouse.json`、`captures/`、`captures_makeup/`、`app_settings.json`、`appearance_config.json`、`recorder_config.json`、`assets/custom_*` 等），确保玩家记录完整保留。

---

## 隐私与安全声明

- **纯本地离线工作**：除用户主动点击「检查更新」或拉取静态详情图预览外，不向第三方服务器上传任何截图、识别结果或个人配置。
- **非侵入式交互**：所有录衣流程均基于屏幕截图识别与常规桌面辅助操作，不注入游戏进程、不读写游戏内存、不修改游戏客户端文件。

---

## 免责声明

本项目为玩家交流与辅助整理个人衣柜的开源工具，仅供学习与个人便利使用。游戏中相关角色、服装图鉴名称及美术资源版权均归《无限暖暖》官方所有。
