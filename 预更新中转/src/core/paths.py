from __future__ import annotations

import sys
from pathlib import Path

if getattr(sys, "frozen", False):
    # PyInstaller 打包后的 exe 运行模式：数据目录始终位于 exe 同级目录
    ROOT_DIR = Path(sys.executable).resolve().parent
else:
    _SRC_DIR = Path(__file__).resolve().parent.parent
    _CLIENT_DIR = _SRC_DIR.parent / "client" / "NIKKI++"
    ROOT_DIR = (
        _CLIENT_DIR
        if (not (_SRC_DIR / "data").is_dir() and (_CLIENT_DIR / "data").is_dir())
        else _SRC_DIR
    )

DATA_DIR = ROOT_DIR / "data"
UI_DIR = ROOT_DIR / "ui"
ASSETS_DIR = ROOT_DIR / "assets"
APP_ICON_ICO = ASSETS_DIR / "app_icon.ico"
APP_ICON_PNG = ASSETS_DIR / "app_icon.png"
DEFAULT_APP_ICON_ICO = ASSETS_DIR / "default_app_icon.ico"
DEFAULT_APP_ICON_PNG = ASSETS_DIR / "default_app_icon.png"
CUSTOM_APP_ICON_ICO = ASSETS_DIR / "custom_app_icon.ico"
CUSTOM_APP_ICON_PNG = ASSETS_DIR / "custom_app_icon.png"
IMAGES_CLOTHES_DIR = DATA_DIR / "images" / "clothes"
IMAGES_DETAILS_DIR = DATA_DIR / "images" / "details"
IMAGES_SUITS_DIR = DATA_DIR / "images" / "suits"
IMAGES_OUTFITS_DIR = DATA_DIR / "images" / "outfits"
CAPTURES_DIR = ROOT_DIR / "captures"
CONFIG_PATH = ROOT_DIR / "recorder_config.json"
CACHE_PATH = DATA_DIR / "feature_cache.npz"

CLOTHES_JSON = DATA_DIR / "clothes.json"
SUITS_JSON = DATA_DIR / "suits.json"
PALETTES_JSON = DATA_DIR / "palettes.json"
ICON_INDEX_JSON = DATA_DIR / "icon_index.json"
TAGS_JSON = DATA_DIR / "tags.json"
META_JSON = DATA_DIR / "meta.json"
LOCALES_DIR = DATA_DIR / "locales"
MY_WARDROBE_JSON = DATA_DIR / "my_wardrobe.json"
MY_WARDROBE_CSV = DATA_DIR / "my_wardrobe.csv"
UNMATCHED_DIR = DATA_DIR / "unmatched"
UNMATCHED_JSON = DATA_DIR / "unmatched.json"

# 独立妆容库路径（严格与服装数据分离）
IMAGES_MAKEUPS_DIR = DATA_DIR / "images" / "makeups"
IMAGES_MAKEUP_DETAILS_DIR = DATA_DIR / "images" / "makeup_details"
IMAGES_PAK_PATH = DATA_DIR / "images.pak"
MAKEUP_ONBODY_CACHE_PATH = DATA_DIR / "makeup_onbody_cache.npz"
CAPTURES_MAKEUP_DIR = ROOT_DIR / "captures_makeup"
MAKEUP_CATALOG_JSON = DATA_DIR / "makeup_catalog.json"
MAKEUP_SETS_JSON = DATA_DIR / "makeup_sets.json"
MAKEUP_META_JSON = DATA_DIR / "makeup_meta.json"
MAKEUP_CACHE_PATH = DATA_DIR / "makeup_feature_cache.npz"
MY_MAKEUPS_JSON = DATA_DIR / "my_makeups.json"
MY_MAKEUPS_CSV = DATA_DIR / "my_makeups.csv"
UNMATCHED_MAKEUPS_DIR = DATA_DIR / "unmatched_makeups"
UNMATCHED_MAKEUPS_JSON = DATA_DIR / "unmatched_makeups.json"

# 搭配码解析缓存与个人仓库持久化
OUTFIT_CODE_CACHE_DIR = DATA_DIR / "outfit_code_cache"
WAREHOUSE_JSON = DATA_DIR / "warehouse.json"

# 平替推荐视觉特征缓存与程序设置
SUB_VISUAL_CACHE_PATH = DATA_DIR / "sub_visual_cache.npz"
ONBODY_VISUAL_CACHE_PATH = DATA_DIR / "onbody_visual_cache.npz"
APP_SETTINGS_JSON = ROOT_DIR / "app_settings.json"

# 多本地账号注册表与隔离数据目录
ACCOUNTS_JSON = DATA_DIR / "accounts.json"
ACCOUNTS_DIR = DATA_DIR / "accounts"
ACCOUNT_PREFS_JSON = DATA_DIR / "account_prefs.json"
MANUAL_OVERRIDES_JSON = DATA_DIR / "manual_overrides.json"
RECORD_CHECKLIST_JSON = DATA_DIR / "record_checklist.json"
CARD_FINGERPRINTS_JSON = DATA_DIR / "card_fingerprints.json"

# 服务页面本地可编辑内容目录（教程图片、隐私政策、注意事项、联系方式）
SERVICE_DIR = ROOT_DIR / "service"
SERVICE_TUTORIAL_DIR = SERVICE_DIR / "tutorial"
SERVICE_PRIVACY_TXT = SERVICE_DIR / "privacy.txt"
SERVICE_NOTICE_TXT = SERVICE_DIR / "notice.txt"
SERVICE_CHANGELOG_TXT = SERVICE_DIR / "changelog.txt"
SERVICE_CHANGELOG_HISTORY_TXT = SERVICE_DIR / "changelog_history.txt"
SERVICE_CONTACTS_DIR = SERVICE_DIR / "contacts"
LICENSE_FILE = ROOT_DIR / "LICENSE"
THIRD_PARTY_NOTICES_FILE = ROOT_DIR / "THIRD_PARTY_NOTICES.md"
