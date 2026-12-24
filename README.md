# NIKKI++ · 无限暖暖本地智能录衣、管理和平替推荐工具 | Infinity Nikki Wardrobe Assistant

[简体中文](README.md) | [English](README_EN.md) | [日本語](README_JA.md)

> 本地运行 · 全区服 & 4 语言支持 · 跨服搭配码解析与平替推荐 · 仓库自修正

NIKKI++ 是一款面向《无限暖暖》（Infinity Nikki）玩家的轻量级 Windows 桌面辅助工具。所有识图、匹配、个人衣柜/妆容管理与平替计算均在 **本地处理与保存**，无需游戏账号登录，不读取或修改任何游戏内存数据。

---

## 核心亮点

- **全区服支持与 4 语言界面**：支持 **国服、港澳台、亚服、欧服、美服** 5 大区服与 **简体中文、繁體中文、English、日本語** 4 套官方语言；支持首页与设置一键切换界面语言、单独指定部件显示语言，且图鉴检索支持跨语言互搜。
- **跨区搭配码解析互通**：游戏内无法跨服导入的搭配码，在 NIKKI++ 中可一键解析全服分享码（自动标注来源区服），结合本地衣柜生成染色参考与平替推荐，轻松跨服复刻穿搭。
- **悬浮球自动录衣 / 录妆容**：支持 **全区域 / 单独区域** 与 **全新录入 / 更新录入** 切换，自动翻页识图并三线并发匹配（含焕新、进化档位与审查修复）；同时提供「手动录入」与「查看获取 → 修改获取」快捷编辑。
- **仓库自修正与集装箱打包**：支持外部/自定义搭配码保存（带来源区服标签）、槽位增删与互斥换件、多选色盘高亮、可自定义配饰参数记录、部件状态副本收藏及集装箱记事本分类管理。
- **多套外观主题与智能更新**：内置 4 套明暗主题、磨砂通透度、自定义背景与图标，以及受保护的增量热更新机制（自动保留本地账号与个人数据）。

---

## 仓库目录结构

```text
NIKKI-PlusPlus/
├── src/                        # 客户端源码（Python + 原生 WebView2 前端）
│   ├── app.py                  # 主程序入口、HTTP 静态服务、Win32 悬浮窗控制与 API 桥接
│   ├── core/                   # 核心识别、匹配、多语言、区服账号、搭配码解析与更新模块
│   ├── ui/                     # 前端界面（HTML / CSS / JS / i18n 四语言包）
│   ├── assets/                 # 默认图标、背景图与悬浮星素材
│   └── service/                # 多语言隐私声明、注意事项、使用指南、更新日志与联系方式
├── update/                     # 自动更新清单（update_manifest.json / .jsonc 兼容文件，记录版本号、下载地址与 SHA256）
├── release/                    # 发版清单副本（整合压缩包 *.zip 不入库，经 GitHub Releases 与官网分发）
├── RELEASE_RULES.md            # 发版规则（清单兼容、更新包组成等，改版前必读）
├── LICENSE                     # PolyForm Noncommercial 1.0.0（免费非商用）
├── THIRD_PARTY_NOTICES.md      # 第三方数据来源声明（暖立方 / gongeo / 游戏素材）
├── .gitignore
├── README.md
├── README_EN.md
└── README_JA.md
```

---

## 快速使用（面向普通用户）

1. 前往本仓库 **Releases** 页面下载最新版整合压缩包（文件名形如 `NIKKI++_vX.Y.Z_Windows.zip`）。
2. 将压缩包解压到任意非系统保护目录（例如 `D:\NIKKI++`）。
3. 双击运行目录内的 `NIKKI++.exe` 即可启动：
   - **需以管理员身份运行**：因为《无限暖暖》游戏以管理员权限运行，自动录入时的模拟点击必须处于同权限级别，否则会被 Windows UIPI 拦截；悬浮球置顶显示同理。
   - **首次启动下载标记清理**：首次启动时，NIKKI++ 会清除自身目录 `_internal` 内随附 DLL 文件的 Windows“来自互联网”下载标记（`Zone.Identifier`），否则解压后 .NET 会拒绝加载。此操作仅限程序自身文件夹内。
   - 首次运行会自动匹配系统语言并展示隐私政策、图文指南与更新说明；
   - 在「首页」创建本地账号并选择所属区服（国服 / 港澳台 / 亚服 / 欧服 / 美服）后即可开始录衣或解析搭配码；
   - 如需彻底卸载，直接运行同目录下的 `Uninstall_NIKKI++.exe` 即可一键清理全部程序文件与快捷方式。

---

## 从源码运行与构建（面向开发者）

### 环境要求

- Windows 10 / 11 (x64)
- Python 3.12+
- Microsoft Edge WebView2 Runtime（Windows 11 默认自带）

### 源码启动

总库数据（服装图片与图鉴数据）体积较大，不随仓库分发；请先从完整包中取得 `data/` 并放到本地 `client/NIKKI++/data/`（该目录为本地打包产物，已被 .gitignore 排除），再在 `src/` 目录执行：

```powershell
cd src
python app.py
```

### 打包 Windows 可执行文件

在 `src/` 目录下使用 PyInstaller 打包到 `client/NIKKI++/`：

```powershell
cd src
pyinstaller --noconfirm --clean --onedir --contents-directory _internal --noconsole --name "NIKKI++" --icon "assets/default_app_icon.ico" --distpath "../client" app.py
```

---

## 隐私与免责声明

- **本地工作**：除用户主动检查更新或解析官方分享码/拉取公开静态资源外，不向第三方服务器上传任何截图、识别结果或个人配置。
- **非侵入式交互**：所有录衣流程均基于桌面截图识别与常规桌面辅助操作，不注入游戏进程、不读写游戏内存、不修改游戏客户端文件。
- 本项目为玩家开源辅助工具，与《无限暖暖》官方及叠纸游戏无任何关联；游戏相关美术与名称版权均归原权利人所有。

---

## 许可证与数据来源

- 本项目源代码以 [PolyForm Noncommercial License 1.0.0](LICENSE) 发布：**免费、非商用**。可以自由使用、修改与再分发，但不得用于任何商业目的（包括售卖软件本体、收费代肝/代录服务等）；再分发时须保留 `LICENSE` 文件与其中的 Required Notice 署名行。制作视频、直播演示、接受自愿打赏不属于本条所指的商业目的。
- 部件目录与图片映射等数据来自开源项目[暖立方 Infinity Nikki Toolkit](https://github.com/sumopenny/Infinity-Nikki-Toolkit)（MIT 许可证），其目录快照源自 [gongeo.us 共鸣录](https://github.com/dastrokes/gongeo.us-nikki-tracker)。完整声明见 [THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md)。
- 游戏相关名称与美术素材版权归叠纸游戏 / Infold Games 所有，不在本项目许可证覆盖范围内。
