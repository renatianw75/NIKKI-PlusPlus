# NIKKI++ · Infinity Nikki Desktop Assistant

[简体中文](README.md) | [English](README_EN.md) | [日本語](README_JA.md)

> Local-First Storage · All 5 Servers & 4 Languages · Cross-Server Outfit Code Decoder & Substitutes · Vault Self-Editing

NIKKI++ is a lightweight Windows desktop companion for **Infinity Nikki**. All image matching, wardrobe/makeup tracking, outfit code substitute scoring, and personal data stay **100% local on your PC**—no game login required, and zero memory reading or game file modification.

---

## Key Features

- **All 5 Servers & 4 Languages**: Supports **CN, HK/TW/MO, Asia, EU, and NA** servers with **Simplified Chinese, Traditional Chinese, English, and Japanese** UI and item display. Switch UI language anytime on Home or Settings, customize item display language independently, and search items across all languages.
- **Cross-Server Outfit Code Decoding**: Even though the game blocks cross-server code imports, NIKKI++ decodes share codes from any server, tags the source server, and generates dye palette references plus ranked local wardrobe substitutes so you can recreate any look.
- **Floating Star Auto-Capture**: Supports **All Areas / Single Area** and **Full Scan / Incremental Update** modes for both Wardrobe and Makeup, plus **Manual Entry** and one-click **Edit Status** directly from Unowned lists.
- **Vault Self-Editing & Containers**: Save external or custom-substituted outfit codes with source server badges, swap slots (respecting in-game mutual exclusion), highlight dye palettes, log accessory offsets, save `(X)` part snapshots, and organize everything into Containers with built-in notepads.
- **Custom Themes & Safe Updates**: 4 built-in light/dark themes, adjustable frosted glass, custom backdrops/icons, and SHA-256 verified updates that preserve all personal account data.

---

## Repository Structure

```text
NIKKI-PlusPlus/
├── src/                        # Source code (Python + WebView2 UI)
│   ├── app.py                  # Entry point, local HTTP server, Win32 overlay & API bridge
│   ├── core/                   # Capture, matching, i18n, accounts, outfit codes & updater
│   ├── ui/                     # Frontend (HTML / CSS / JS / 4-language i18n bundles)
│   ├── assets/                 # Default icons, backdrops & floating star assets
│   └── service/                # Localized privacy notice, guide, changelog & contacts
├── update/                     # Update manifests (update_manifest.json / .jsonc compat file: version, URLs & SHA-256)
├── release/                    # Release manifest copy (zip archives are not tracked; distributed via GitHub Releases & website)
├── RELEASE_RULES.md            # Release rules (manifest compatibility, update package layout; read before releasing)
├── .gitignore
├── README.md
├── README_EN.md
└── README_JA.md
```

---

## Quick Start

1. Download the latest full package (named like `NIKKI++_vX.Y.Z_Windows.zip`) from the **Releases** page.
2. Extract it to a non-system folder (e.g., `D:\NIKKI++`).
3. Run `NIKKI++.exe`:
   - **Administrator privileges required**: Infinity Nikki runs elevated, so simulated clicks during auto-capture must run at the same privilege level or Windows UIPI will block them. The same applies to keeping the floating star above the game window.
   - **First-launch download mark removal**: On first launch, NIKKI++ removes the Windows "downloaded from the internet" mark (Zone.Identifier) from its own bundled DLLs, because .NET otherwise refuses to load them after extraction. This only touches files inside its own folder.
   - On first launch, NIKKI++ auto-detects your OS language and shows the privacy notice, quick guide, and release notes.
   - Create a local account on **Home** and select your game server (CN / HK-TW-MO / Asia / EU / NA) to start capturing or decoding outfit codes.
   - To completely uninstall, run `Uninstall_NIKKI++.exe` in the same folder.

---

## Build from Source (Developers)

- **Requirements**: Windows 10 / 11 (x64), Python 3.12+, Microsoft Edge WebView2 Runtime.
- **Run from source**: catalog data (item images & database) is too large for the repo; take `data/` from the full release package and place it in a local `client/NIKKI++/data/` folder (local build output, gitignored), then run:

```powershell
cd src
python app.py
```

- **Package with PyInstaller**:

```powershell
cd src
pyinstaller --noconfirm --clean --onedir --contents-directory _internal --noconsole --name "NIKKI++" --icon "assets/default_app_icon.ico" --distpath "../client" app.py
```

---

## Privacy & Disclaimer

- **Local-First**: NIKKI++ never uploads screenshots, wardrobe data, or personal settings. Network requests are strictly read-only for update checks or fetching public outfit share codes.
- **Non-Intrusive**: Uses standard desktop screenshots and human-paced input simulation only—never injects into the game process or modifies game files.
- Unofficial fan-made open-source tool; all game names and visual assets belong to Infold Games / Papergames.

---

## License & Data Sources

- The source code of this project is released under the [PolyForm Noncommercial License 1.0.0](LICENSE): **free for noncommercial use**. You may use, modify, and redistribute it, but not for any commercial purpose (including selling the software or paid services built on it). Redistribution must keep the `LICENSE` file and its Required Notice line. Making videos, streaming, and accepting voluntary donations are not commercial purposes under this notice.
- Wardrobe catalog and image-mapping data come from the open-source [Infinity Nikki Toolkit](https://github.com/sumopenny/Infinity-Nikki-Toolkit) (MIT License), whose catalog snapshot originates from the [gongeo.us tracker](https://github.com/dastrokes/gongeo.us-nikki-tracker). See [THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md) for full notices.
- Game names and artwork belong to Infold Games / Papergames and are not covered by this project's license.
