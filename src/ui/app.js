(function () {
  'use strict';

  const WARDROBE_PAGE_SIZE_OPTIONS = [20, 36, 60, 100, 200];
  const MAKEUP_PAGE_SIZE_OPTIONS = [20, 36, 60, 100, 200];
  const WAREHOUSE_PAGE_SIZE_OPTIONS = [6, 12, 24, 48];

  function readStoredPageSize(key, allowed, fallback) {
    try {
      const v = Number(window.localStorage.getItem(key));
      if (allowed.includes(v)) return v;
    } catch (_e) { /* ignore storage errors */ }
    return fallback;
  }

  function writeStoredPageSize(key, val) {
    try {
      window.localStorage.setItem(key, String(val));
    } catch (_e) { /* ignore storage errors */ }
  }

  function parseJumpPage(inputEl, totalPages) {
    if (!inputEl || totalPages <= 0) return null;
    const raw = String(inputEl.value || '').trim();
    if (!raw || !/^\d+$/.test(raw)) {
      inputEl.value = '';
      return null;
    }
    const target = Math.min(Math.max(1, parseInt(raw, 10)), totalPages);
    inputEl.value = '';
    return target - 1;
  }

  function updateJumpControls(inputEl, btnEl, totalCount, totalPages) {
    const disabled = !totalCount || totalPages <= 1;
    if (inputEl) {
      inputEl.disabled = disabled;
      if (disabled) inputEl.value = '';
    }
    if (btnEl) btnEl.disabled = disabled;
  }

  const state = {
    nav: 'home',
    hasAccounts: true,
    i18n: {
      lang: 'zh',
      itemLang: 'follow',
      strings: {},
      supportedLanguages: [],
    },
    source: 'my',
    cat: '全部',
    rarities: [],
    tags: [],
    tagMode: 'any',
    search: '',
    sourceGroups: [],
    page: 0,
    pageSize: readStoredPageSize('nikki_ps_wardrobe', WARDROBE_PAGE_SIZE_OPTIONS, 36),
    totalPages: 1,
    mkSource: 'my',
    mkCat: '全部',
    mkRarities: [],
    mkStyles: [],
    mkSourceGroups: [],
    mkSearch: '',
    mkPage: 0,
    mkPageSize: readStoredPageSize('nikki_ps_makeup', MAKEUP_PAGE_SIZE_OPTIONS, 36),
    mkTotalPages: 1,
    recordMode: 'full',
    detailBackSuitId: null,
    detailOpenItem: null,
    detailOpenSuitId: null,
    compendium: {
      rarity: 'all',
      ownedFilter: 'all',
      sourceGroup: 'all',
      hasMakeupOnly: false,
      search: '',
      page: 1,
      totalPages: 1,
    },
    filterOptions: {
      rarities: [],
      tags: [],
      sourceGroups: [],
      mkRarities: [],
      mkStyles: [],
      mkSourceGroups: [],
    },
    filterModal: {
      scope: 'wardrobe', // 'wardrobe' | 'makeup' | 'wh-item'
      draftSec1: [],
      draftSec2: [],
      draftSec3: [],
      draftTagMode: 'any',
    },
    appearance: {
      preset: 'atelier',
      surface_mode: 'light',
      custom_image: '',
      bg_opacity: 48,
      bg_blur: 2,
      card_alpha: 84,
      fit_mode: 'cover',
      pet_scale: 100,
      anim_intensity: 100,
      anim_fps: 20,
    },
    codeHelper: {
      scope: 'wardrobe',
      rawInput: '',
      currentCode: '',
      analysis: null,
      itemMap: {},
      adoptions: {},
      loading: false,
      seq: 0,
      hoveredTile: null,
    },
    randomOutfit: {
      scope: 'wardrobe',
      prompt: '',
      seed: 1,
      loading: false,
      seq: 0,
      data: null,
      selectedIndices: {},
    },
    cloudCooldownUntil: 0,
    cloudCooldownTimer: null,
    cloudCooldownFromError: false,
    wardrobeBaseCount: 0,
    warehouse: {
      tab: 'codes', // 'codes' | 'items' | 'containers'
      codeTab: 'ext', // 'ext' | 'custom' | 'random'
      itemTab: 'all', // 'all' | 'cloth' | 'makeup'
      itemCat: '全部',
      itemRarities: [],
      itemTags: [],
      itemTagMode: 'any',
      search: '',
      items: [],
      total: 0,
      customItems: [],
      customTotal: 0,
      randomItems: [],
      randomTotal: 0,
      customPartItems: [],
      customPartCounts: { all: 0, cloth: 0, makeup: 0 },
      customPartTotal: 0,
      containers: [],
      expandedContainers: {},
      page: 0,
      pageSize: readStoredPageSize('nikki_ps_warehouse', WAREHOUSE_PAGE_SIZE_OPTIONS, 12),
      totalPages: 1,
      editingCode: '',
      editingKind: 'codes',
      searchTimer: null,
      viewCode: '',
      viewCustomId: '',
      viewRecId: '',
      viewKind: 'codes',
      viewEditMode: false,
      viewEdits: {},
      viewAddedSlots: [],
      viewRemovedKeys: [],
      noteBoxId: '',
      viewAnalysis: null,
      viewSeq: 0,
      viewItemMap: {},
      viewAdoptions: {},
    },
    detailCtx: null,
    settings: {
      substitute_count: 10,
      display_image_mode: 'onbody',
      icon_size: 'small',
      font_size: 'small',
      match_weights: {
        tag: 55,
        coord: 30,
        official_tags: 10,
        rarity: 5,
      },
      makeup_substitute_count: 3,
      makeup_display_image_mode: 'onbody',
      makeup_match_weights: {
        color: 46,
        shape: 28,
        texture: 20,
        meta: 6,
      },
      cloud_wardrobe_consent_accepted: false,
      cloud_wardrobe_upload_enabled: true,
    },
    service: {
      tutorials: [],
      tutorialGuideImg: '',
      tutorialIndex: 0,
      privacy: '',
      privacyExpanded: false,
      notice: '',
      noticeExpanded: false,
      license: '',
      licenseExpanded: false,
      thirdPartyNotices: '',
      thirdPartyExpanded: false,
      contacts: [],
    },
    subModal: {
      seq: 0,
      scope: 'helper',
      targetKey: '',
      targetItem: null,
      partnerItem: null,
      lastRes: null,
      refreshSeed: 0,
      expandedSlots: { overall: true },
    },
    codeSectionTab: {
      helper: 'main',
      wh: 'main',
    },
    fullPlan: {
      helper: { seq: 0, seedAggressive: 0, seedConservative: 0, hasConservative: false, plans: [], selectedIdx: 0, appliedPlanKey: '', appliedKeys: [], loading: false },
      wh: { seq: 0, seedAggressive: 0, seedConservative: 0, hasConservative: false, plans: [], selectedIdx: 0, appliedPlanKey: '', appliedKeys: [], loading: false },
    },
    toastTimer: null,
  };

  const $ = (id) => document.getElementById(id);

  function api() {
    return window.pywebview && window.pywebview.api ? window.pywebview.api : null;
  }

  function showToast(msg) {
    const box = $('toast-box');
    box.textContent = msg;
    box.classList.remove('hidden');
    clearTimeout(state.toastTimer);
    state.toastTimer = setTimeout(() => box.classList.add('hidden'), 3200);
  }

  function t(key, params) {
    const strings = state.i18n && state.i18n.strings;
    let txt = (strings && Object.prototype.hasOwnProperty.call(strings, key)) ? String(strings[key]) : key;
    if (params && typeof params === 'object') {
      Object.keys(params).forEach((k) => {
        txt = txt.replace(new RegExp(`\\{${k}\\}`, 'g'), String(params[k] ?? ''));
      });
    }
    return txt;
  }

  function tCat(zhCat) {
    if (!zhCat || zhCat === '全部') return t('common.all');
    const meta = (state.i18n && state.i18n.meta && state.i18n.meta.categories) || {};
    if (meta[zhCat]) return meta[zhCat];
    if (zhCat.includes('/')) {
      const sub = zhCat.split('/').pop();
      if (meta[sub]) return meta[sub];
    }
    return zhCat;
  }

  function tTag(zhTag) {
    const meta = (state.i18n && state.i18n.meta && state.i18n.meta.tags_by_zh) || {};
    return meta[zhTag] || zhTag;
  }

  function tStyle(zhStyle) {
    const meta = (state.i18n && state.i18n.meta && state.i18n.meta.styles) || {};
    return meta[zhStyle] || zhStyle;
  }

  function tRarity(raw) {
    if (raw === '星冕' || raw === '奇迹(8)') {
      return (state.i18n && state.i18n.meta && state.i18n.meta.quality8) || raw;
    }
    const lang = (state.i18n && state.i18n.lang) || 'zh';
    if (lang !== 'zh' && lang !== 'tw' && typeof raw === 'string' && raw.endsWith('星')) {
      return '★' + raw.slice(0, -1);
    }
    return raw;
  }

  function tVariantTag(tag) {
    const s = String(tag || '');
    if (s === '原色') return t('variant.base');
    if (s === '焕新') return t('variant.glow');
    if (s === '1进') return t('variant.evo1');
    if (s === '2进') return t('variant.evo2');
    if (s === '满进') return t('variant.evo3');
    if (s === '已拥有') return t('variant.owned');
    if (s === '常规妆') return t('variant.regular_makeup');
    if (s === '满进妆') return t('variant.evolved_makeup');
    if (s.startsWith('进化')) return t(`variant.evo${s.replace('进化', '')}`) || s;
    return s;
  }

  function tBadge(b) {
    const s = String(b || '').trim();
    const lang = (state.i18n && state.i18n.lang) || 'zh';
    if (s === '已拥有') return t('common.owned');
    if (s === '未拥有') return t('common.unowned');
    if (s === '已焕新') return t('cloth.stamp_glow');
    if (s === '可染色') return t('badge.dyeable');
    if (s === '进化满进妆') return t('badge.evolved_makeup');
    if (s === '未知') return t('badge.unknown');
    const evoM = s.match(/^(\d+)进$/);
    if (evoM) return t('cloth.stamp_evo', { n: evoM[1] });
    const scoreM = s.match(/^匹配度\s+(.+)$/);
    if (scoreM) return t('badge.match_score', { score: scoreM[1] });
    return s;
  }

  function tSourceGroup(sg) {
    const k = `src.${sg}`;
    const v = t(k);
    return v !== k ? v : sg;
  }

  function regionLabel(code) {
    const k = String(code || 'cn').toLowerCase();
    const v = t(`region.${k}`);
    return v && v !== `region.${k}` ? v : k.toUpperCase();
  }

  function formatWarehouseCodeTitle(rec, isCustom) {
    let base = String((rec && (rec.title || rec.code)) || '').trim();
    if (isCustom) base += t('wh.title_custom_suffix');
    const cidx = Number((rec && rec.copy_index) || 0);
    if (cidx === 1) base += t('wh.title_copy_suffix');
    else if (cidx > 1) base += t('wh.title_copy_suffix_n', { n: cidx });
    return base;
  }

  function renderFilterCategorySelects() {
    const rawC = (state.filterOptions && state.filterOptions.rawCategories) || [];
    const rawM = (state.filterOptions && state.filterOptions.rawMkCategories) || [];
    if (rawC.length && $('filter-cat')) {
      const prev = $('filter-cat').value;
      $('filter-cat').innerHTML = rawC.map((c) => `<option value="${escapeHtml(c)}">${escapeHtml(tCat(c))}</option>`).join('');
      if (prev) $('filter-cat').value = prev;
    }
    if (rawC.length && $('wh-item-filter-cat')) {
      const prev = $('wh-item-filter-cat').value;
      $('wh-item-filter-cat').innerHTML = rawC.map((c) => `<option value="${escapeHtml(c)}">${escapeHtml(tCat(c))}</option>`).join('');
      if (prev) $('wh-item-filter-cat').value = prev;
    }
    if (rawM.length && $('mk-filter-cat')) {
      const prev = $('mk-filter-cat').value;
      $('mk-filter-cat').innerHTML = rawM.map((c) => `<option value="${escapeHtml(c)}">${escapeHtml(tCat(c))}</option>`).join('');
      if (prev) $('mk-filter-cat').value = prev;
    }
  }

  function applyI18n() {
    const langCode = (state.i18n && state.i18n.lang) || 'zh';
    const htmlLangMap = { zh: 'zh-CN', tw: 'zh-TW', en: 'en', ja: 'ja' };
    document.documentElement.lang = htmlLangMap[langCode] || langCode;
    const strings = (state.i18n && state.i18n.strings) || {};
    const hasKey = (k) => k && Object.prototype.hasOwnProperty.call(strings, k);
    document.querySelectorAll('[data-i18n]').forEach((el) => {
      const k = el.getAttribute('data-i18n');
      if (hasKey(k)) el.textContent = t(k);
    });
    document.querySelectorAll('[data-i18n-placeholder]').forEach((el) => {
      const k = el.getAttribute('data-i18n-placeholder');
      if (hasKey(k)) el.setAttribute('placeholder', t(k));
    });
    document.querySelectorAll('[data-i18n-title]').forEach((el) => {
      const k = el.getAttribute('data-i18n-title');
      if (hasKey(k)) el.setAttribute('title', t(k));
    });
    document.querySelectorAll('[data-i18n-aria]').forEach((el) => {
      const k = el.getAttribute('data-i18n-aria');
      if (hasKey(k)) el.setAttribute('aria-label', t(k));
    });
    renderFilterCategorySelects();
    if (typeof renderUpdateStatus === 'function' && state.updateStatus) {
      renderUpdateStatus(state.updateStatus);
    }
    const ballDot = $('ball-status-dot');
    const ballTxt = $('ball-toggle-text');
    if (ballTxt) {
      const isOn = ballDot ? ballDot.classList.contains('on') : true;
      ballTxt.textContent = t(isOn ? 'ball.hide' : 'ball.show');
    }
  }

  function populateLanguageSelectors() {
    const langs = (state.i18n && state.i18n.supportedLanguages) || [];
    const curUi = (state.i18n && state.i18n.lang) || 'zh';
    const curItem = (state.i18n && state.i18n.itemLang) || 'follow';
    if (!langs.length) return;
    const optsHtml = langs.map((l) => `<option value="${escapeHtml(l.code)}">${escapeHtml(l.label)}</option>`).join('');
    const homeSel = $('home-ui-lang-sel');
    if (homeSel) {
      homeSel.innerHTML = optsHtml;
      homeSel.value = curUi;
    }
    const uiSel = $('sel-ui-language');
    if (uiSel) {
      uiSel.innerHTML = optsHtml;
      uiSel.value = curUi;
    }
    const itemSel = $('sel-item-language');
    if (itemSel) {
      itemSel.innerHTML = `<option value="follow">${escapeHtml(t('settings.item_lang_follow'))}</option>` + optsHtml;
      itemSel.value = curItem;
    }
  }

  async function changeUiLanguage(nextLang) {
    const a = api();
    if (!a || typeof a.set_ui_language !== 'function') return;
    const res = await a.set_ui_language(nextLang);
    if (res && res.ok) {
      if (res.bundle && res.bundle.strings) {
        state.i18n.lang = res.bundle.lang || nextLang;
        state.i18n.strings = res.bundle.strings;
        state.i18n.meta = res.bundle.item_meta || state.i18n.meta || {};
      }
      if (res.settings && res.settings.supported_languages) {
        state.i18n.supportedLanguages = res.settings.supported_languages;
      }
      _manualMetaCache = null;
      populateLanguageSelectors();
      applyI18n();
      if (_refreshOpenManualPicker) await _refreshOpenManualPicker();
      loadAccounts();
      loadStats();
      loadServiceContent();
      if (typeof loadGallery === 'function' && state.nav === 'wardrobe') loadGallery(false);
      if (typeof loadMakeupGallery === 'function' && state.nav === 'makeup') loadMakeupGallery(false);
      if (typeof loadCompendium === 'function' && state.nav === 'compendium') loadCompendium();
      if (typeof loadManualOverrides === 'function' && state.nav === 'settings') loadManualOverrides();
      if (typeof renderCompendiumSourceSelect === 'function') renderCompendiumSourceSelect();
      if (typeof loadWarehouse === 'function' && state.nav === 'warehouse') loadWarehouse();
      if (typeof syncCodeGateUi === 'function') syncCodeGateUi();
      if (typeof syncRoGateUi === 'function') syncRoGateUi();
      if (state.codeHelper && state.codeHelper.analysis && typeof renderCodeHelperResult === 'function') {
        renderCodeHelperResult(state.codeHelper.analysis);
      }
      if (state.randomOutfit && state.randomOutfit.data && typeof renderRandomOutfitResult === 'function') {
        renderRandomOutfitResult(state.randomOutfit.data);
      }
    }
  }

  async function changeItemLanguage(nextLang) {
    const a = api();
    if (!a || typeof a.set_item_language !== 'function') return;
    const res = await a.set_item_language(nextLang);
    if (res && res.ok) {
      state.i18n.itemLang = (res.settings && res.settings.item_language) || nextLang;
      if (typeof loadGallery === 'function') loadGallery(false);
      if (typeof loadMakeupGallery === 'function') loadMakeupGallery(false);
      if (typeof loadCompendium === 'function' && state.nav === 'compendium') loadCompendium();
      if (typeof loadManualOverrides === 'function') loadManualOverrides();
      if (typeof loadWarehouse === 'function') loadWarehouse();
      if (state.codeHelper && state.codeHelper.analysis && typeof renderCodeHelperResult === 'function') {
        renderCodeHelperResult(state.codeHelper.analysis);
      }
      if (state.randomOutfit && state.randomOutfit.data && typeof renderRandomOutfitResult === 'function') {
        renderRandomOutfitResult(state.randomOutfit.data);
      }
    }
  }

  // ==================== 导航切换 ====================
  const ACCOUNT_REQUIRED_NAVS = new Set(['wardrobe', 'makeup', 'compendium', 'warehouse']);

  function switchNav(nav) {
    if (nav === 'manage') nav = 'home';
    if (!state.hasAccounts && ACCOUNT_REQUIRED_NAVS.has(nav)) {
      showToast(t('home.need_account_toast'));
      nav = 'home';
    }
    state.nav = nav;
    document.querySelectorAll('.nav-item').forEach((btn) => {
      btn.classList.toggle('active', btn.dataset.nav === nav);
    });
    document.querySelectorAll('.page').forEach((sec) => {
      sec.classList.toggle('active', sec.id === `page-${nav}`);
    });

    if (nav !== 'code-helper' && nav !== 'warehouse') {
      hideOutfitHoverCard();
      closeSubstituteModal();
    }
    if (nav !== 'warehouse') {
      closeWarehouseViewModal();
      closeRandomOutfitViewModal();
    }
    if (nav !== 'service') {
      closeTutorialViewer();
    }

    if (nav === 'home') {
      loadAccounts();
    } else if (nav === 'wardrobe') {
      loadGallery(false);
    } else if (nav === 'makeup') {
      loadMakeupGallery(false);
    } else if (nav === 'compendium') {
      if (typeof loadCompendium === 'function') loadCompendium();
    } else if (nav === 'code-helper') {
      syncCodeGateUi();
    } else if (nav === 'random-outfit') {
      syncRoGateUi();
    } else if (nav === 'settings') {
      if (typeof loadManualOverrides === 'function') loadManualOverrides();
    } else if (nav === 'warehouse') {
      loadWarehouse();
    } else if (nav === 'service') {
      loadServiceContent();
    }
  }

  // ==================== 外观（4 套差异化明暗主题 + 自定义半透明底面） ====================
  function applyAppearance(cfg) {
    state.appearance = Object.assign({}, state.appearance, cfg || {});
    const a = state.appearance;
    // 兼容旧配置中的 default/ivory/blush/linen
    if (a.preset === 'default' || a.preset === 'ivory' || a.preset === 'blush' || a.preset === 'linen') {
      a.preset = 'atelier';
    }

    const root = document.documentElement;
    // 确定主题色盘
    let themeName = a.preset;
    if (a.preset === 'custom') {
      themeName = a.surface_mode === 'dark' ? 'starlight' : 'atelier';
    } else if (a.preset === 'starlight' || a.preset === 'velvet') {
      a.surface_mode = 'dark';
    } else {
      a.surface_mode = 'light';
    }
    root.setAttribute('data-theme', themeName);

    root.style.setProperty('--bg-opacity', (a.bg_opacity / 100).toFixed(2));
    root.style.setProperty('--bg-blur', `${a.bg_blur}px`);
    root.style.setProperty('--card-alpha', (a.card_alpha / 100).toFixed(2));
    root.style.setProperty('--sidebar-alpha', Math.min(0.96, (a.card_alpha + 4) / 100).toFixed(2));

    const bgEl = $('backdrop-image');
    const miniBg = $('mini-preview-bg');
    let bgStyle = 'none';
    if (a.preset === 'custom' && a.custom_image_url) {
      const cu = safeCssUrl(a.custom_image_url);
      bgStyle = cu ? `url("${cu}")` : 'none';
    } else if (a.preset === 'atelier') {
      bgStyle = `url("${safeCssUrl('/assets/default_backdrop.png')}")`;
    } else if (a.preset === 'starlight') {
      bgStyle = 'radial-gradient(circle at 22% 18%, #36295A 0%, #171429 52%, #0E0C1A 100%)';
    } else if (a.preset === 'wishing') {
      bgStyle = 'linear-gradient(140deg, #E8F2FC 0%, #C6DDF3 58%, #F4DCE6 100%)';
    } else if (a.preset === 'velvet') {
      bgStyle = 'radial-gradient(circle at 78% 24%, #572038 0%, #24111B 58%, #150A10 100%)';
    }

    const fitSize = a.fit_mode === 'contain' ? 'contain' : (a.fit_mode === 'center' ? 'auto' : 'cover');
    const isGrad = bgStyle.startsWith('linear-gradient') || bgStyle.startsWith('radial-gradient');
    [bgEl, miniBg].forEach((el) => {
      if (!el) return;
      el.style.backgroundImage = bgStyle;
      el.style.backgroundSize = isGrad ? '100% 100%' : fitSize;
    });

    $('slider-bg-opacity').value = a.bg_opacity;
    $('val-bg-opacity').textContent = `${a.bg_opacity}%`;
    $('slider-bg-blur').value = a.bg_blur;
    $('val-bg-blur').textContent = `${a.bg_blur}px`;
    $('slider-card-alpha').value = a.card_alpha;
    $('val-card-alpha').textContent = `${a.card_alpha}%`;

    const petScale = Number(a.pet_scale || 100);
    if ($('slider-pet-scale')) $('slider-pet-scale').value = petScale;
    if ($('val-pet-scale')) $('val-pet-scale').textContent = `${petScale}%`;

    document.querySelectorAll('.preset-chip').forEach((chip) => {
      chip.classList.toggle('active', chip.dataset.preset === a.preset);
    });
    document.querySelectorAll('.surface-seg .seg-btn').forEach((btn) => {
      btn.classList.toggle('active', btn.dataset.surface === a.surface_mode);
    });
    document.querySelectorAll('.fit-seg .seg-btn').forEach((btn) => {
      btn.classList.toggle('active', btn.dataset.fit === a.fit_mode);
    });

    const activeIconUrl = a.active_icon_url || '/assets/app_icon.png';
    const brandIcon = $('brand-icon-img');
    if (brandIcon) brandIcon.src = activeIconUrl;
    const prevIcon = $('icon-preview-img');
    if (prevIcon) prevIcon.src = activeIconUrl;
    const modePill = $('icon-mode-pill');
    if (modePill) modePill.textContent = a.is_custom_icon ? t('app.icon_mode_custom') : t('app.icon_mode_default');
  }

  let saveTimer = null;
  function saveAppearanceDebounced() {
    clearTimeout(saveTimer);
    saveTimer = setTimeout(async () => {
      const a = api();
      if (!a) return;
      try {
        await a.save_appearance({
          preset: state.appearance.preset,
          surface_mode: state.appearance.surface_mode || 'light',
          custom_image: state.appearance.custom_image || '',
          bg_opacity: state.appearance.bg_opacity,
          bg_blur: state.appearance.bg_blur,
          card_alpha: state.appearance.card_alpha,
          fit_mode: state.appearance.fit_mode,
          pet_scale: state.appearance.pet_scale ?? 100,
          anim_intensity: state.appearance.anim_intensity ?? 100,
          anim_fps: state.appearance.anim_fps ?? 20,
        });
      } catch (e) {
        console.error(e);
      }
    }, 150);
  }

  // ==================== 页面 1：统计与匹配 ====================
  async function loadStats() {
    const a = api();
    if (!a) return;
    try {
      const s = await a.get_stats();
      renderStats(s);
    } catch (e) {
      console.error(e);
    }
  }

  function renderStats(s) {
    if (!s) return;
    const libTotal = s.clothes_total_lib || s.clothes_cnt || 0;
    const myTotal = s.my_variants || s.my_total_bg || 0;
    state.wardrobeBaseCount = Number(s.my_base || 0);
    if (typeof syncCodeGateUi === 'function') syncCodeGateUi();
    if (typeof syncRoGateUi === 'function') syncRoGateUi();
    if ($('stat-lib-clothes')) $('stat-lib-clothes').textContent = t('home.stat_clothes_unit', { n: libTotal });
    if ($('stat-lib-meta')) $('stat-lib-meta').textContent = t('home.stat_lib_meta', { b: s.clothes_cnt, g: s.clothes_glow_lib || 0, e: s.clothes_evo_lib || 0, s: s.suits_cnt });
    if ($('stat-lib-makeups')) $('stat-lib-makeups').textContent = t('home.stat_clothes_unit', { n: s.mk_lib_total || 0 });
    if ($('stat-lib-makeup-meta')) $('stat-lib-makeup-meta').textContent = t('home.stat_mk_sets', { n: s.mk_sets_cnt || 0 });
    if ($('stat-my-total')) $('stat-my-total').textContent = t('home.stat_clothes_unit', { n: myTotal });
    if ($('stat-my-meta')) $('stat-my-meta').textContent = t('home.stat_my_meta', { b: s.my_base, g: s.my_glow, e: s.my_evo || 0, u: s.my_unmatched });
    if ($('stat-makeup-total')) $('stat-makeup-total').textContent = `${s.mk_my_total || 0} / ${s.mk_lib_total || 0}`;
    if ($('stat-makeup-meta')) $('stat-makeup-meta').textContent = t('home.stat_mk_meta', { s: s.mk_sets_cnt || 0, u: s.mk_unmatched || 0 });
    if ($('stat-grand-pill')) $('stat-grand-pill').textContent = t('home.stat_grand_total', { my: s.game_grand_total || myTotal, lib: s.game_lib_grand_total || libTotal });
    const noDataTxt = t('manage.no_data');
    const latestTxt = (s.latest_cap && s.latest_cap !== t('common.none')) ? s.latest_cap : noDataTxt;
    const mkLatestTxt = (s.mk_latest_cap && s.mk_latest_cap !== t('common.none')) ? s.mk_latest_cap : noDataTxt;
    if ($('stat-latest-pill')) $('stat-latest-pill').textContent = `${t('manage.latest_prefix')}${latestTxt}`;
    if ($('stat-mk-latest-pill')) $('stat-mk-latest-pill').textContent = `${t('manage.latest_prefix')}${mkLatestTxt}`;
    loadAccounts();
  }

  // ==================== 首页：多本地账号管理 ====================
  async function loadAccounts() {
    const a = api();
    const grid = $('accounts-grid');
    if (!a || !grid || typeof a.get_accounts !== 'function') return;
    try {
      const payload = await a.get_accounts();
      if (payload && payload.ok) {
        renderAccounts(payload);
      }
    } catch (e) {
      console.error('Load accounts failed:', e);
    }
  }

  function openCreateAccountModal() {
    const ov = $('create-account-overlay');
    if (!ov) return;
    const inp = $('create-acc-name-input');
    if (inp) inp.value = '';
    const radios = document.querySelectorAll('input[name="create-acc-region"]');
    radios.forEach((r) => {
      r.checked = r.value === 'cn';
      const card = r.closest('.region-radio-card');
      if (card) card.classList.toggle('is-selected', r.checked);
    });
    ov.classList.remove('hidden');
    if (inp) setTimeout(() => inp.focus(), 40);
  }

  function closeCreateAccountModal() {
    const ov = $('create-account-overlay');
    if (ov) ov.classList.add('hidden');
  }

  function renderAccounts(payload) {
    const grid = $('accounts-grid');
    if (!grid) return;
    const accs = (payload && payload.accounts) || [];
    state.hasAccounts = accs.length > 0;
    const activeAcc = accs.find((x) => x && x.active) || accs[0] || null;
    if (activeAcc) {
      state.wardrobeBaseCount = Number(activeAcc.clothes_base || activeAcc.clothes_full || 0);
      state.activeRegion = String(activeAcc.region || 'cn').toLowerCase();
    } else {
      state.wardrobeBaseCount = 0;
      state.activeRegion = 'cn';
    }
    if (typeof syncCodeGateUi === 'function') syncCodeGateUi();
    if (typeof syncRoGateUi === 'function') syncRoGateUi();

    if (!accs.length) {
      grid.innerHTML = `
        <div class="atelier-card account-empty-card">
          <div class="account-empty-icon">✦</div>
          <h2 class="account-empty-title">${escapeHtml(t('home.empty_title'))}</h2>
          <p class="account-empty-desc">${escapeHtml(t('home.empty_desc'))}</p>
          <button class="btn btn-primary" id="btn-empty-create-account" type="button">${escapeHtml(t('home.empty_cta'))}</button>
        </div>
      `;
      const ctaBtn = $('btn-empty-create-account');
      if (ctaBtn) ctaBtn.addEventListener('click', openCreateAccountModal);
      return;
    }

    const cardsHtml = accs.map((acc) => {
      const activeCls = acc.active ? ' is-active' : '';
      const regCode = String(acc.region || 'cn').toLowerCase();
      const regLabel = t(`region.${regCode}`);
      const delBtn = `<button class="account-icon-btn is-danger" type="button" data-acc-del="${escapeHtml(acc.id)}" title="${escapeHtml(t('home.delete'))}">${escapeHtml(t('home.delete'))}</button>`;
      const cBase = Number(acc.clothes_base || 0);
      const cLib = Number(acc.clothes_lib_base || 0);
      const rateRaw = Number.isFinite(Number(acc.collection_rate))
        ? Number(acc.collection_rate)
        : (cLib > 0 ? Math.min(100, cBase / cLib * 100) : 0);
      const rateClamped = Math.max(0, Math.min(100, rateRaw));
      const rateLabel = rateClamped === 0 ? '0%' : `${rateClamped.toFixed(1)}%`;
      const iconCount = Number.isFinite(Number(acc.icon_count))
        ? Number(acc.icon_count)
        : (cBase + Number(acc.makeup_count || 0));
      const ringR = 26;
      const ringC = 2 * Math.PI * ringR;
      const ringOffset = ringC * (1 - rateClamped / 100);
      const baseText = cLib > 0 ? `${cBase} / ${cLib}` : `${cBase}`;
      const latestTxt = acc.latest_recorded_at ? String(acc.latest_recorded_at) : t('manage.no_data');
      return `
        <div class="account-card${activeCls}" data-acc-id="${escapeHtml(acc.id)}" role="button" tabindex="0">
          <div class="account-card-head">
            <div class="account-card-title-wrap">
              <span class="account-card-name is-renamable" data-acc-inline-ren="${escapeHtml(acc.id)}" data-acc-name="${escapeHtml(acc.name)}" title="${escapeHtml(t('home.acc_rename_title'))}">${escapeHtml(acc.name)}</span>
              <span class="account-region-badge" data-region="${escapeHtml(regCode)}">${escapeHtml(regLabel)}</span>
              ${acc.active ? `<span class="account-active-badge">${escapeHtml(t('home.current_account'))}</span>` : ''}
            </div>
            <div class="account-card-actions">
              <button class="account-icon-btn" type="button" data-acc-exp="${escapeHtml(acc.id)}" data-acc-name="${escapeHtml(acc.name)}" title="${escapeHtml(t('home.export'))}">${escapeHtml(t('home.export'))}</button>
              <button class="account-icon-btn" type="button" data-acc-ren="${escapeHtml(acc.id)}" data-acc-name="${escapeHtml(acc.name)}" title="${escapeHtml(t('home.rename'))}">${escapeHtml(t('home.rename'))}</button>
              ${delBtn}
            </div>
          </div>
          <div class="account-stats-ring-row">
            <div class="account-ring-box" title="${escapeHtml(t('home.collection_rate'))}: ${escapeHtml(baseText)}">
              <svg class="account-ring-svg" viewBox="0 0 64 64" aria-hidden="true">
                <circle class="account-ring-track" cx="32" cy="32" r="${ringR}"></circle>
                <circle class="account-ring-fill" cx="32" cy="32" r="${ringR}" stroke-dasharray="${ringC.toFixed(2)}" stroke-dashoffset="${ringOffset.toFixed(2)}"></circle>
              </svg>
              <span class="account-ring-pct mono">${escapeHtml(rateLabel)}</span>
            </div>
            <div class="account-mini-stats">
              <div class="account-mini-item">
                <span class="account-stat-label">${escapeHtml(t('home.collection_rate'))}</span>
                <span class="account-mini-val mono accent">${escapeHtml(baseText)}</span>
              </div>
              <div class="account-mini-item" title="${escapeHtml(t('home.icon_count_title'))}">
                <span class="account-stat-label">${escapeHtml(t('home.icon_count'))}</span>
                <span class="account-mini-val mono">${iconCount}</span>
              </div>
              <div class="account-mini-item">
                <span class="account-stat-label">${escapeHtml(t('home.makeup_count'))}</span>
                <span class="account-mini-val mono">${Number(acc.makeup_count || 0)}</span>
              </div>
              <div class="account-mini-item">
                <span class="account-stat-label">${escapeHtml(t('home.warehouse_count'))}</span>
                <span class="account-mini-val mono">${Number(acc.warehouse_count || 0)}</span>
              </div>
            </div>
          </div>
          <div class="account-card-meta">
            <span>${escapeHtml(t('home.latest_recorded'))}<span class="mono">${escapeHtml(latestTxt)}</span></span>
          </div>
        </div>
      `;
    }).join('');

    const addCardHtml = `
      <div class="account-card is-add-card" id="btn-create-account-card" role="button" tabindex="0" title="${escapeHtml(t('home.create_account'))}">
        <span class="account-add-plus">+</span>
        <span class="account-add-hint">${escapeHtml(t('home.create_account'))}</span>
      </div>
    `;
    grid.innerHTML = cardsHtml + addCardHtml;

    grid.querySelectorAll('.account-card[data-acc-id]').forEach((card) => {
      card.addEventListener('click', async (e) => {
        if (e.target.closest('button') || e.target.closest('.is-renamable') || e.target.closest('.inline-rename-input')) return;
        const aid = card.dataset.accId;
        if (!aid) return;
        const cur = accs.find((x) => x.id === aid);
        if (cur && cur.active) return;
        await switchToAccount(aid);
      });
    });

    grid.querySelectorAll('[data-acc-inline-ren]').forEach((nameEl) => {
      nameEl.addEventListener('click', (e) => {
        e.stopPropagation();
        const aid = nameEl.dataset.accInlineRen;
        const oldName = nameEl.dataset.accName || nameEl.textContent || '';
        startInlineRename(nameEl, oldName, {
          onSave: async (trimmed) => {
            if (!trimmed || trimmed === oldName) return;
            const a = api();
            if (!a || typeof a.rename_account !== 'function') return;
            const res = await a.rename_account(aid, trimmed);
            if (res && res.ok) {
              renderAccounts(res);
              showToast(t('home.acc_rename_ok'));
            } else {
              showToast((res && res.error) || t('home.acc_rename_fail'));
            }
          },
        });
      });
    });

    grid.querySelectorAll('[data-acc-exp]').forEach((btn) => {
      btn.addEventListener('click', async (e) => {
        e.stopPropagation();
        const aid = btn.dataset.accExp;
        if (!aid) return;
        const a = api();
        if (!a || typeof a.export_personal_data !== 'function') return;
        const res = await a.export_personal_data(aid);
        if (res && res.ok) {
          showToast(t('manage.export_ok_acc', { name: res.account_name || btn.dataset.accName || '', n: res.file_count || 0 }));
        } else {
          showToast((res && res.error) || t('manage.export_fail'));
        }
      });
    });

    grid.querySelectorAll('[data-acc-ren]').forEach((btn) => {
      btn.addEventListener('click', async (e) => {
        e.stopPropagation();
        const aid = btn.dataset.accRen;
        const oldName = btn.dataset.accName || '';
        const newName = window.prompt(t('home.rename_prompt'), oldName);
        if (newName === null) return;
        const trimmed = newName.trim();
        if (!trimmed) {
          showToast(t('home.acc_name_empty'));
          return;
        }
        const a = api();
        if (!a || typeof a.rename_account !== 'function') return;
        const res = await a.rename_account(aid, trimmed);
        if (res && res.ok) {
          renderAccounts(res);
          showToast(t('home.acc_rename_ok'));
        } else {
          showToast((res && res.error) || t('home.acc_rename_fail'));
        }
      });
    });

    grid.querySelectorAll('[data-acc-del]').forEach((btn) => {
      btn.addEventListener('click', async (e) => {
        e.stopPropagation();
        const aid = btn.dataset.accDel;
        const target = accs.find((x) => x.id === aid);
        const ok = await window.__nikki_confirm(
          t('home.delete_confirm_title'),
          escapeHtml(t('home.delete_confirm_body', { name: (target && target.name) || aid })),
          t('home.delete_confirm_btn')
        );
        if (!ok) return;
        const a = api();
        if (!a || typeof a.delete_account !== 'function') return;
        const res = await a.delete_account(aid);
        if (res && res.ok) {
          renderAccounts(res);
          await loadStats();
          if (typeof loadGallery === 'function') loadGallery(true);
          if (typeof loadMakeupGallery === 'function') loadMakeupGallery(true);
          if (typeof loadWarehouse === 'function') loadWarehouse();
          showToast(t('home.acc_delete_ok'));
        } else {
          showToast((res && res.error) || t('home.acc_delete_fail'));
        }
      });
    });

    const addCard = $('btn-create-account-card');
    if (addCard) {
      addCard.addEventListener('click', openCreateAccountModal);
    }
  }

  async function switchToAccount(accountId) {
    const a = api();
    if (!a || typeof a.switch_account !== 'function') return;
    const res = await a.switch_account(accountId);
    if (res && res.ok) {
      renderAccounts(res);
      await loadStats();
      if (typeof loadGallery === 'function') loadGallery(true);
      if (typeof loadMakeupGallery === 'function') loadMakeupGallery(true);
      if (typeof loadCompendium === 'function' && state.nav === 'compendium') loadCompendium();
      if (typeof loadManualOverrides === 'function') loadManualOverrides();
      if (typeof loadWarehouse === 'function') loadWarehouse();
      if ($('outfit-result-wrap')) $('outfit-result-wrap').classList.add('hidden');
      const cur = (res.accounts || []).find((x) => x.id === accountId);
      showToast(t('home.acc_switch_ok', { name: (cur && cur.name) || accountId }));
    } else {
      showToast((res && res.error) || t('home.acc_switch_fail'));
    }
  }

  function renderProgress(pct, text, busy) {
    const p = Math.max(0, Math.min(100, Number(pct) || 0));
    if ($('progress-pct')) $('progress-pct').textContent = `${Math.round(p)}%`;
    if ($('progress-bar')) $('progress-bar').style.width = `${p}%`;
    if (text !== undefined && text !== null && $('progress-text')) {
      $('progress-text').textContent = text;
    }
    if (typeof busy === 'boolean' && $('btn-start-match')) {
      const btn = $('btn-start-match');
      btn.disabled = busy;
      btn.textContent = busy ? t('home.matching_clothes') : t('manage.start_match');
    }
  }

  function renderMakeupProgress(pct, text, busy) {
    const p = Math.max(0, Math.min(100, Number(pct) || 0));
    if ($('mk-progress-pct')) $('mk-progress-pct').textContent = `${Math.round(p)}%`;
    if ($('mk-progress-bar')) $('mk-progress-bar').style.width = `${p}%`;
    if (text !== undefined && text !== null && $('mk-progress-text')) {
      $('mk-progress-text').textContent = text;
    }
    if (typeof busy === 'boolean' && $('btn-start-mk-match')) {
      const btn = $('btn-start-mk-match');
      btn.disabled = busy;
      btn.textContent = busy ? t('home.matching_makeup') : t('manage.start_mk_match');
    }
  }

  // ==================== 页面 2：衣柜管理 ====================
  async function initFilterOptions() {
    const a = api();
    if (!a) return;
    const [opts, mkOpts] = await Promise.all([
      a.get_filter_options(),
      a.get_makeup_filter_options(),
    ]);
    state.filterOptions.rawCategories = opts.categories || ['全部'];
    state.filterOptions.rarities = (opts.rarities || []).filter((r) => r !== '全部星级');
    state.filterOptions.tags = (opts.tags || []).filter((t) => t !== '全部标签');
    state.filterOptions.sourceGroups = opts.source_groups || [];
    if (mkOpts) {
      state.filterOptions.rawMkCategories = mkOpts.categories || ['全部'];
      state.filterOptions.mkRarities = (mkOpts.rarities || []).filter((r) => r !== '全部星级');
      state.filterOptions.mkStyles = (mkOpts.styles || []).filter((s) => s !== '全部风格');
      state.filterOptions.mkSourceGroups = mkOpts.source_groups || state.filterOptions.sourceGroups;
    }
    renderFilterCategorySelects();
    if (typeof renderCompendiumSourceSelect === 'function') renderCompendiumSourceSelect();
    renderActiveFilterBar('wardrobe');
    renderActiveFilterBar('makeup');
  }

  function startInlineRename(targetEl, currentValue, opts = {}) {
    if (!targetEl || targetEl.querySelector('.inline-rename-input')) return;
    const origText = targetEl.textContent;
    const input = document.createElement('input');
    input.type = 'text';
    input.className = 'inline-rename-input';
    input.value = currentValue || '';
    input.placeholder = opts.placeholder || t('rename.inline_ph');
    input.maxLength = opts.maxLength || 64;
    let done = false;
    const finish = async (save) => {
      if (done) return;
      done = true;
      const val = input.value.trim();
      targetEl.textContent = origText;
      if (save && typeof opts.onSave === 'function') {
        await opts.onSave(val);
      }
    };
    input.addEventListener('click', (e) => e.stopPropagation());
    input.addEventListener('mousedown', (e) => e.stopPropagation());
    input.addEventListener('keydown', (e) => {
      e.stopPropagation();
      if (e.key === 'Enter') {
        e.preventDefault();
        finish(true);
      } else if (e.key === 'Escape') {
        e.preventDefault();
        finish(false);
      }
    });
    input.addEventListener('blur', () => finish(true));
    targetEl.textContent = '';
    targetEl.appendChild(input);
    input.focus();
    input.select();
  }

  function buildFavCornerBtn(kind, id, favorited) {
    const isFav = !!favorited;
    return `<button class="fav-corner-btn${isFav ? ' is-fav' : ''}" type="button" data-fav-kind="${escapeHtml(kind)}" data-fav-id="${escapeHtml(id)}" title="${escapeHtml(t(isFav ? 'fav.removed_toast' : 'fav.saved_toast'))}">${isFav ? '★' : '☆'}</button>`;
  }

  function buildContainerSelect(kind, id) {
    const cons = state.warehouse.containers || [];
    if (!cons.length) {
      return `<select class="wh-container-select" disabled title="${escapeHtml(t('wh.box_need_first'))}"><option value="">${escapeHtml(t('wh.no_container_opt'))}</option></select>`;
    }
    const opts = cons.map((c) => `<option value="${escapeHtml(c.id)}">${escapeHtml(c.name)}</option>`).join('');
    return `<select class="wh-container-select" data-add-box-kind="${escapeHtml(kind)}" data-add-box-id="${escapeHtml(id)}" title="${escapeHtml(t('wh.join_container_title'))}"><option value="">${escapeHtml(t('wh.join_container_short'))}</option>${opts}</select>`;
  }

  function renderActiveFilterBar(scope) {
    const isMk = scope === 'makeup';
    const isMan = scope === 'manual';
    const sec1 = isMk ? state.mkRarities : (isMan ? _manualState.rarities : state.rarities);
    const sec2 = isMk ? state.mkStyles : (isMan ? _manualState.tags : state.tags);
    const sec3 = isMk ? (state.mkSourceGroups || []) : (isMan ? [] : (state.sourceGroups || []));
    const btn = $(isMk ? 'btn-open-makeup-filter' : (isMan ? 'btn-open-manual-filter' : 'btn-open-wardrobe-filter'));
    const badge = $(isMk ? 'makeup-filter-badge' : (isMan ? 'manual-filter-badge' : 'wardrobe-filter-badge'));
    const chipsBox = $(isMk ? 'makeup-active-chips' : (isMan ? 'manual-active-chips' : 'wardrobe-active-chips'));
    const total = sec1.length + sec2.length + sec3.length;

    if (btn) btn.classList.toggle('has-active', total > 0);
    if (badge) {
      badge.textContent = String(total);
      badge.classList.toggle('hidden', total === 0);
    }
    if (!chipsBox) return;

    const isMkScope = scope === 'makeup';
    const chips = [];
    sec1.forEach((r) => {
      chips.push(
        `<button class="active-chip is-rarity" type="button" data-rm-scope="${escapeAttr(scope)}" data-rm-sec="1" data-rm-val="${escapeAttr(r)}" title="${escapeAttr(t('common.click_remove'))}">${escapeHtml(tRarity(r))}<span class="active-chip-x">×</span></button>`
      );
    });
    sec2.forEach((tg) => {
      chips.push(
        `<button class="active-chip" type="button" data-rm-scope="${escapeAttr(scope)}" data-rm-sec="2" data-rm-val="${escapeAttr(tg)}" title="${escapeAttr(t('common.click_remove'))}">${escapeHtml(isMkScope ? tStyle(tg) : tTag(tg))}<span class="active-chip-x">×</span></button>`
      );
    });
    sec3.forEach((g) => {
      chips.push(
        `<button class="active-chip" type="button" data-rm-scope="${escapeAttr(scope)}" data-rm-sec="3" data-rm-val="${escapeAttr(g)}" title="${escapeAttr(t('common.click_remove'))}">${escapeHtml(t('common.source_chip', { val: tSourceGroup(g) }))}<span class="active-chip-x">×</span></button>`
      );
    });
    chipsBox.innerHTML = chips.join('');
  }

  function renderFilterModalBody() {
    const fm = state.filterModal;
    const isMk = fm.scope === 'makeup';
    const isWhItem = fm.scope === 'wh-item';
    const isMan = fm.scope === 'manual';
    const opts1 = isMk ? state.filterOptions.mkRarities : state.filterOptions.rarities;
    const opts2 = isMk ? state.filterOptions.mkStyles : state.filterOptions.tags;
    const opts3 = isMk ? (state.filterOptions.mkSourceGroups || []) : (state.filterOptions.sourceGroups || []);
    const showSec3 = !isWhItem && !isMan && ((isMk && state.mkSource === 'unowned') || (!isMk && state.source === 'unowned'));

    $('filter-modal-title').textContent = t(isMk ? 'filter.modal_mk_title' : 'modal.filter_title');
    $('filter-sec2-title').textContent = t(isMk ? 'filter.style_label' : 'modal.filter_tag');

    $('filter-sec1-meta').textContent = fm.draftSec1.length ? t('common.selected_n', { n: fm.draftSec1.length }) : t('modal.filter_multi_hint');
    $('btn-clear-sec1').classList.toggle('hidden', fm.draftSec1.length === 0);

    $('filter-sec2-meta').textContent = fm.draftSec2.length ? t('common.selected_n', { n: fm.draftSec2.length }) : t('modal.filter_multi_hint');
    $('btn-clear-sec2').classList.toggle('hidden', fm.draftSec2.length === 0);

    const modeWrap = $('filter-tag-mode-wrap');
    modeWrap.classList.toggle('hidden', isMk || fm.draftSec2.length < 2);
    modeWrap.querySelectorAll('.mini-mode-btn').forEach((b) => {
      b.classList.toggle('active', b.dataset.tagMode === fm.draftTagMode);
    });

    $('filter-sec1-grid').innerHTML = opts1.map((val) => {
      const sel = fm.draftSec1.includes(val);
      return `<button class="filter-chip rarity-chip ${sel ? 'selected' : ''}" type="button" data-chip-sec="1" data-chip-val="${escapeAttr(val)}">${sel ? '<span class="filter-chip-check">✓</span>' : ''}${escapeHtml(tRarity(val))}</button>`;
    }).join('');

    $('filter-sec2-grid').innerHTML = opts2.map((val) => {
      const sel = fm.draftSec2.includes(val);
      return `<button class="filter-chip ${sel ? 'selected' : ''}" type="button" data-chip-sec="2" data-chip-val="${escapeAttr(val)}">${sel ? '<span class="filter-chip-check">✓</span>' : ''}${escapeHtml(isMk ? tStyle(val) : tTag(val))}</button>`;
    }).join('');

    const sec3Wrap = $('filter-sec3-wrap');
    if (sec3Wrap) {
      sec3Wrap.classList.toggle('hidden', !showSec3);
      if (showSec3) {
        const d3 = fm.draftSec3 || [];
        $('filter-sec3-meta').textContent = d3.length ? t('common.selected_n', { n: d3.length }) : t('modal.filter_multi_hint');
        $('btn-clear-sec3').classList.toggle('hidden', d3.length === 0);
        $('filter-sec3-grid').innerHTML = opts3.map((val) => {
          const sel = d3.includes(val);
          return `<button class="filter-chip ${sel ? 'selected' : ''}" type="button" data-chip-sec="3" data-chip-val="${escapeAttr(val)}">${sel ? '<span class="filter-chip-check">✓</span>' : ''}${escapeHtml(tSourceGroup(val))}</button>`;
        }).join('');
      }
    }

    const cnt = fm.draftSec1.length + fm.draftSec2.length + (showSec3 ? (fm.draftSec3 || []).length : 0);
    $('btn-modal-apply-filter').textContent = cnt > 0 ? t('common.apply_n', { n: cnt }) : t('common.show_all');
  }

  function openFilterModal(scope) {
    state.filterModal.scope = scope;
    if (scope === 'makeup') {
      state.filterModal.draftSec1 = state.mkRarities.slice();
      state.filterModal.draftSec2 = state.mkStyles.slice();
      state.filterModal.draftSec3 = (state.mkSourceGroups || []).slice();
      state.filterModal.draftTagMode = 'any';
    } else if (scope === 'wh-item') {
      state.filterModal.draftSec1 = (state.warehouse.itemRarities || []).slice();
      state.filterModal.draftSec2 = (state.warehouse.itemTags || []).slice();
      state.filterModal.draftSec3 = [];
      state.filterModal.draftTagMode = state.warehouse.itemTagMode || 'any';
    } else if (scope === 'manual') {
      state.filterModal.draftSec1 = (_manualState.rarities || []).slice();
      state.filterModal.draftSec2 = (_manualState.tags || []).slice();
      state.filterModal.draftSec3 = [];
      state.filterModal.draftTagMode = _manualState.tagMode || 'any';
    } else {
      state.filterModal.draftSec1 = state.rarities.slice();
      state.filterModal.draftSec2 = state.tags.slice();
      state.filterModal.draftSec3 = (state.sourceGroups || []).slice();
      state.filterModal.draftTagMode = state.tagMode || 'any';
    }
    renderFilterModalBody();
    $('filter-overlay').classList.remove('hidden');
  }

  function closeFilterModal() {
    $('filter-overlay').classList.add('hidden');
  }

  function applyIconSize(sz) {
    const valid = (sz === 'medium' || sz === 'large') ? sz : 'small';
    document.documentElement.dataset.iconSize = valid;
    document.querySelectorAll('#seg-icon-size [data-icon-size-opt]').forEach((b) => {
      b.classList.toggle('active', b.dataset.iconSizeOpt === valid);
    });
  }

  function applyFontSize(sz) {
    const valid = (sz === 'medium' || sz === 'large') ? sz : 'small';
    document.documentElement.dataset.fontSize = valid;
    document.querySelectorAll('#seg-font-size [data-font-size-opt]').forEach((b) => {
      b.classList.toggle('active', b.dataset.fontSizeOpt === valid);
    });
  }

  async function loadGallery(forceReload) {
    const a = api();
    if (!a) return;
    if (state.source === 'suits') {
      const catWrap = $('filter-cat')?.closest('.select-wrap');
      if (catWrap) catWrap.classList.add('hidden');
      const res = await a.search_suits_catalog({
        search: state.search,
        rarities: state.rarities,
        owned_filter: 'all',
        display_mode: state.settings.display_image_mode || 'onbody',
        page: state.page + 1,
        page_size: state.pageSize,
      });
      if ($('cnt-suits') && res && res.ok) $('cnt-suits').textContent = res.total;
      const umBar = $('wardrobe-unmatched-bar');
      if (umBar) umBar.classList.add('hidden');
      const total = (res && res.total) || 0;
      $('filter-summary').textContent = t('suits.summary_total', { n: total });
      state.page = Math.max(0, ((res && res.page) || 1) - 1);
      state.totalPages = Math.max(1, (res && res.total_pages) || 1);
      $('pager-info').textContent = t('pager.info_suits', { cur: total ? state.page + 1 : 0, total: total ? state.totalPages : 0, count: total });
      $('btn-prev-page').disabled = state.page <= 0;
      $('btn-next-page').disabled = !total || state.page >= state.totalPages - 1;
      updateJumpControls($('wardrobe-page-jump'), $('btn-wardrobe-page-jump'), total, state.totalPages);
      renderGalleryGrid((res && res.items) || [], 'suits');
      return;
    }
    const catWrap = $('filter-cat')?.closest('.select-wrap');
    if (catWrap) catWrap.classList.remove('hidden');
    const res = await a.query_gallery({
      source: state.source,
      cat: state.cat,
      rarities: state.rarities,
      tags: state.tags,
      tag_mode: state.tagMode,
      source_groups: state.source === 'unowned' ? (state.sourceGroups || []) : [],
      search: state.search,
      page: state.page,
      page_size: state.pageSize,
      force: !!forceReload,
    });
    $('cnt-my').textContent = res.counts.my;
    $('cnt-all').textContent = res.counts.all;
    $('cnt-unmatched').textContent = res.counts.unmatched;
    if ($('cnt-unowned')) $('cnt-unowned').textContent = res.counts.unowned !== undefined ? res.counts.unowned : 0;
    if ($('cnt-suits') && res.counts && res.counts.suits !== undefined) $('cnt-suits').textContent = res.counts.suits;
    const umBar = $('wardrobe-unmatched-bar');
    const umBtn = $('btn-rematch-unmatched-clothes');
    if (umBar) umBar.classList.toggle('hidden', res.source !== 'unmatched');
    if (umBtn && !umBtn.dataset.running) {
      umBtn.disabled = !res.counts.unmatched;
    }
    const varTotal = res.total_variants !== undefined ? res.total_variants : res.total;
    $('filter-summary').textContent = res.source === 'unmatched'
      ? t('common.total_pages', { n: res.total })
      : (res.source === 'unowned' ? t('common.total_unowned', { n: res.total }) : t('filter.summary_clothes', { vars: varTotal, base: res.total }));

    state.page = res.page;
    state.totalPages = Math.max(1, res.total_pages);
    $('pager-info').textContent = res.source === 'unmatched'
      ? t('common.pager_captures', { cur: res.total ? state.page + 1 : 0, total: res.total ? state.totalPages : 0, count: res.total })
      : (res.source === 'unowned'
        ? t('pager.info_clothes', { cur: res.total ? state.page + 1 : 0, total: res.total ? state.totalPages : 0, count: res.total })
        : t('common.pager_vars', { cur: res.total ? state.page + 1 : 0, total: res.total ? state.totalPages : 0, vars: varTotal, base: res.total }));
    $('btn-prev-page').disabled = state.page <= 0;
    $('btn-next-page').disabled = !res.total || state.page >= state.totalPages - 1;
    updateJumpControls($('wardrobe-page-jump'), $('btn-wardrobe-page-jump'), res.total, state.totalPages);

    renderGalleryGrid(res.items, res.source);
  }

  function resolveDisplayImg(id, fallbackThumb, isMakeup) {
    const useOnbody = isMakeup
      ? (state.settings.makeup_display_image_mode !== 'icon')
      : (state.settings.display_image_mode === 'onbody');
    if (useOnbody && id) {
      const src = isMakeup ? `/images/makeup_details/${id}.webp` : `/images/details/${id}.webp`;
      return { src, fb: fallbackThumb || '', isOnbody: true };
    }
    return { src: fallbackThumb || '', fb: '', isOnbody: false };
  }

  function buildImgAttrs(imgInfo, baseCls) {
    const cls = imgInfo.isOnbody ? `${baseCls} is-onbody-thumb` : baseCls;
    const fbAttr = imgInfo.isOnbody && imgInfo.fb
      ? ` data-fb="${escapeAttr(safeUrl(imgInfo.fb))}" data-fb-mode="gallery"`
      : '';
    return `class="${cls}" src="${escapeAttr(safeUrl(imgInfo.src))}"${fbAttr}`;
  }

  // ==================== 页面 2.5：妆容室（独立库） ====================
  async function loadMakeupGallery(forceReload) {
    const a = api();
    if (!a) return;
    const res = await a.query_makeup_gallery({
      source: state.mkSource,
      cat: state.mkCat,
      rarities: state.mkRarities,
      styles: state.mkStyles,
      source_groups: state.mkSource === 'unowned' ? (state.mkSourceGroups || []) : [],
      search: state.mkSearch,
      page: state.mkPage,
      page_size: state.mkPageSize,
      force: !!forceReload,
    });
    $('mk-cnt-my').textContent = res.counts.my;
    $('mk-cnt-all').textContent = res.counts.all;
    $('mk-cnt-unmatched').textContent = res.counts.unmatched;
    if ($('mk-cnt-unowned')) $('mk-cnt-unowned').textContent = res.counts.unowned !== undefined ? res.counts.unowned : 0;
    const mkUmBar = $('makeup-unmatched-bar');
    const mkUmBtn = $('btn-rematch-unmatched-makeups');
    if (mkUmBar) mkUmBar.classList.toggle('hidden', res.source !== 'unmatched');
    if (mkUmBtn && !mkUmBtn.dataset.running) {
      mkUmBtn.disabled = !res.counts.unmatched;
    }
    $('mk-filter-summary').textContent = res.source === 'unmatched'
      ? t('common.total_pages', { n: res.total })
      : (res.source === 'unowned' ? t('common.total_mk_unowned', { n: res.total }) : t('filter.summary_makeups', { n: res.total }));

    state.mkPage = res.page;
    state.mkTotalPages = Math.max(1, res.total_pages);
    $('mk-pager-info').textContent = t('pager.info_items', { cur: res.total ? state.mkPage + 1 : 0, total: res.total ? state.mkTotalPages : 0, count: res.total });
    $('btn-mk-prev-page').disabled = state.mkPage <= 0;
    $('btn-mk-next-page').disabled = !res.total || state.mkPage >= state.mkTotalPages - 1;
    updateJumpControls($('makeup-page-jump'), $('btn-mk-page-jump'), res.total, state.mkTotalPages);

    const grid = $('makeup-grid');
    const empty = $('makeup-empty');
    if (!res.items || !res.items.length) {
      grid.className = 'wardrobe-grid';
      grid.innerHTML = '';
      empty.classList.remove('hidden');
      $('mk-empty-text').textContent = res.source === 'unmatched'
        ? t('empty.makeup_unmatched')
        : (res.source === 'unowned'
          ? t('makeup.empty_unowned')
          : (res.source === 'my' ? t('makeup.empty_my_hint') : t('empty.makeup_all')));
      return;
    }
    empty.classList.add('hidden');
    if (res.source === 'unowned') {
      grid.className = 'unowned-list';
      grid.innerHTML = res.items.map((it) => {
        const dispName = it.display_name || it.name;
        const srcList = Array.isArray(it.sources) ? it.sources : [];
        const srcStr = srcList.length ? srcList.join(' / ') : t('unowned.no_source');
        const isLong = srcStr.length > 26;
        const imgInfo = resolveDisplayImg(it.id, it.thumb_url, true);
        return `
          <div class="unowned-row" data-makeup-id="${escapeHtml(it.id)}">
            <button class="btn btn-secondary btn-sm unowned-edit-btn" type="button" data-quick-edit-kind="makeup" data-quick-edit-id="${escapeHtml(it.id)}">${escapeHtml(t('unowned.edit_status'))}</button>
            <div class="unowned-thumb-wrap">
              ${buildFavCornerBtn('makeup', it.id, it.favorited)}
              <img ${buildImgAttrs(imgInfo, '')} loading="lazy" alt="">
            </div>
            <div class="unowned-main">
              <div class="unowned-name is-renamable" data-rename-kind="makeup" data-rename-id="${escapeHtml(it.id)}" data-rename-val="${escapeHtml(it.custom_name || '')}" title="${escapeHtml(t('rename.title_hint', { name: it.name }))}">${escapeHtml(dispName)}</div>
              <div class="unowned-meta">${escapeHtml(it.rarity_str)} · ${escapeHtml(it.category_label || tCat(it.category_name))}${it.set_name ? ' · ' + escapeHtml(it.set_name) : ''}</div>
            </div>
            <div class="unowned-source-col">
              <div class="unowned-source-text${srcList.length ? '' : ' is-empty'}">${escapeHtml(srcStr)}</div>
              ${isLong ? `<button class="unowned-expand-btn" type="button" data-expand-source="1">${escapeHtml(t('common.expand'))}</button>` : ''}
            </div>
          </div>
        `;
      }).join('');
      return;
    }
    grid.className = 'wardrobe-grid';
    grid.innerHTML = res.items.map((it) => {
      if (res.source === 'unmatched') {
        const rCode = String(it.reason || 'low_score');
        const catDisp = it.detected_category_label || (it.detected_category ? tCat(it.detected_category) : it.id);
        return `
          <div class="cloth-card" data-mk-unmatched-id="${escapeHtml(it.id)}">
            <img class="cloth-thumb" src="${escapeAttr(safeUrl(it.thumb_url))}" loading="lazy" alt="">
            <div class="cloth-name">${escapeHtml(catDisp)}</div>
            <div class="cloth-meta mono">${escapeHtml(t('unmatched.best_score', { score: (it.best_score || 0).toFixed(2) }))}</div>
            <span class="um-reason-pill reason-${escapeAttr(rCode)}">${escapeHtml(tUnmatchedReasonShort(rCode))}</span>
          </div>
        `;
      }
      const cls = ['cloth-card'];
      let stamp = '';
      if (!it.owned) cls.push('unowned');
      if (it.is_evolved) {
        cls.push('tier-evo');
        stamp = `<span class="card-stamp evo">${escapeHtml(t('makeup.stamp_evo'))}</span>`;
      }
      const dispName = it.display_name || it.name;
      const imgInfo = resolveDisplayImg(it.id, it.thumb_url, true);
      return `
        <div class="${cls.join(' ')}" data-makeup-id="${escapeHtml(it.id)}">
          ${buildFavCornerBtn('makeup', it.id, it.favorited)}
          ${stamp}
          <img ${buildImgAttrs(imgInfo, 'cloth-thumb')} loading="lazy" alt="">
          <div class="cloth-name is-renamable" data-rename-kind="makeup" data-rename-id="${escapeHtml(it.id)}" data-rename-val="${escapeHtml(it.custom_name || '')}" title="${escapeHtml(t('rename.title_hint', { name: it.name }))}">${escapeHtml(dispName)}</div>
          <div class="cloth-meta">${escapeHtml(it.rarity_str)} · ${escapeHtml(it.category_label || tCat(it.category_name))}</div>
        </div>
      `;
    }).join('');
  }

  function renderDetailSourcesSection(sources) {
    const list = Array.isArray(sources) ? sources.map((s) => String(s || '').trim()).filter(Boolean) : [];
    const body = list.length
      ? `<div class="source-pill-list">${list.map((s) => `<span class="source-pill">${escapeHtml(s)}</span>`).join('')}</div>`
      : `<div class="source-empty">${escapeHtml(t('unowned.no_source'))}</div>`;
    return `
      <div class="detail-section">
        <div class="detail-sec-head">
          <h3 class="detail-sec-title">${escapeHtml(t('detail.source_info'))}</h3>
        </div>
        ${body}
      </div>
    `;
  }

  function buildCompendiumBackBtnHtml() {
    if (!state.detailBackSuitId) return '';
    return `<button type="button" id="btn-detail-back-suit" class="btn btn-secondary btn-xs comp-back-btn">${escapeHtml(t('compendium.back_to_suit'))}</button>`;
  }

  function bindCompendiumBackBtn() {
    const backBtn = $('btn-detail-back-suit');
    if (backBtn && state.detailBackSuitId) {
      const sid = state.detailBackSuitId;
      backBtn.addEventListener('click', () => openCompendiumSuitDetail(sid));
    }
  }

  async function openMakeupDetail(mid, ctx) {
    const a = api();
    if (!a) return;
    if (ctx && ctx.fromCompendium && ctx.suitId) {
      state.detailBackSuitId = String(ctx.suitId);
    } else if (!(ctx && ctx.preserveBack)) {
      state.detailBackSuitId = null;
    }
    state.detailOpenSuitId = null;
    const d = await a.get_makeup_detail(mid);
    if (!d) return;
    state.detailOpenItem = { kind: 'makeup', id: String(d.id) };
    const badgesHtml = d.badges.map((b, i) => `<span class="tag-pill ${i === 0 && d.owned ? 'accent' : ''}">${escapeHtml(tBadge(b))}</span>`).join('');
    const heroImg = resolveDisplayImg(d.id, d.img_url, true);
    const setHtml = (d.set_pieces || []).map((p) => {
      const pImg = resolveDisplayImg(p.id, p.img_url, true);
      return `
        <div class="variant-card ${p.owned ? 'owned' : 'unowned'} ${p.id === d.id ? 'selected' : ''}" data-jump-makeup="${escapeAttr(p.id)}">
          <img ${buildImgAttrs(pImg, '')} alt="">
          <div class="variant-tag">${escapeHtml(p.category_label || tCat(p.category_name))}</div>
          <div class="variant-name" title="${escapeHtml(p.name)}">${escapeHtml(p.name)}</div>
          <span class="variant-state ${p.owned ? 'yes' : 'no'}">${p.owned ? t('common.owned') : t('common.unowned')}</span>
        </div>
      `;
    }).join('');

    const quickActionHtml = `
      <div class="detail-quick-actions">
        <button id="btn-detail-quick-toggle" class="btn ${d.owned ? 'btn-danger-soft' : 'btn-primary'} btn-sm detail-quick-btn" type="button">
          ${escapeHtml(d.owned ? t('detail.quick_remove') : t('detail.quick_add'))}
        </button>
      </div>
    `;

    $('detail-body').innerHTML = `
      ${buildCompendiumBackBtnHtml()}
      <div class="detail-hero">
        <div class="detail-preview-box ${d.is_evolved ? 'owned-evo' : (d.owned ? 'owned-glow' : '')}">
          ${buildFavCornerBtn('makeup', d.id, d.favorited)}
          <img ${buildImgAttrs(heroImg, '')} alt="">
        </div>
        <div class="detail-meta">
          <div class="detail-kicker">
            <span>${escapeHtml(d.rarity_str)}</span>
            <span>·</span>
            <span>${escapeHtml(t('makeup.cat_prefix', { cat: d.category_label || tCat(d.category_name) }))}</span>
            <span>·</span>
            <span class="mono">ID ${escapeHtml(d.id)}</span>
          </div>
          <h2 class="detail-title is-renamable" data-detail-ren-kind="makeup" data-detail-ren-id="${escapeHtml(d.id)}" data-detail-ren-val="${escapeHtml(d.custom_name || '')}" title="${escapeHtml(t('rename.title_hint', { name: d.name }))}">${escapeHtml(d.display_name || d.name)}</h2>
          <div class="detail-suit">${escapeHtml(t('detail.makeup_set_label', { name: d.set_name }))}</div>
          <div class="detail-tags">${badgesHtml}</div>
        </div>
        ${quickActionHtml}
      </div>
      ${setHtml ? `
        <div class="detail-section">
          <div class="detail-sec-head">
            <h3 class="detail-sec-title">${escapeHtml(t('detail.same_set_makeup'))}</h3>
            <span class="detail-sec-sub">${escapeHtml(t('detail.click_piece_hint'))}</span>
          </div>
          <div class="variant-strip">${setHtml}</div>
        </div>
      ` : ''}
      ${renderDetailSourcesSection(d.sources)}
    `;
    bindCompendiumBackBtn();
    bindDetailMetaActions();
    const quickBtn = $('btn-detail-quick-toggle');
    if (quickBtn) {
      quickBtn.addEventListener('click', async (e) => {
        e.stopPropagation();
        quickBtn.disabled = true;
        try {
          const sr = await a.save_manual_makeup_ownership({ makeup_id: d.id, owned: !d.owned });
          if (sr && sr.ok) {
            showToast(sr.message || t('common.saved'));
            await openMakeupDetail(d.id, { preserveBack: true });
            loadStats();
            if (typeof loadCompendium === 'function' && state.nav === 'compendium') loadCompendium();
            if (typeof loadMakeupGallery === 'function' && state.nav === 'makeup') loadMakeupGallery(false);
          } else {
            showToast((sr && sr.error) || t('common.save_failed'));
            quickBtn.disabled = false;
          }
        } catch (_err) {
          showToast(t('common.save_failed'));
          quickBtn.disabled = false;
        }
      });
    }
    $('detail-body').querySelectorAll('[data-jump-makeup]').forEach((el) => {
      el.addEventListener('click', () => openMakeupDetail(el.dataset.jumpMakeup, { preserveBack: true }));
    });
    $('detail-overlay').classList.remove('hidden');
  }

  function bindDetailMetaActions() {
    const body = $('detail-body');
    if (!body) return;
    body.querySelectorAll('[data-fav-kind]').forEach((btn) => {
      btn.addEventListener('click', async (e) => {
        e.stopPropagation();
        const kind = btn.dataset.favKind;
        const id = btn.dataset.favId;
        const res = await api()?.toggle_item_favorite(kind, id);
        if (res && res.ok) {
          btn.classList.toggle('is-fav', !!res.favorited);
          btn.textContent = res.favorited ? '★' : '☆';
          btn.title = res.favorited ? t('fav.remove') : t('fav.add');
          showToast(t(res.favorited ? 'fav.saved_toast' : 'fav.removed_toast'));
          if (state.nav === 'wardrobe') loadGallery(false);
          else if (state.nav === 'makeup') loadMakeupGallery(false);
          else if (state.nav === 'warehouse') loadWarehouse();
        }
      });
    });
    body.querySelectorAll('[data-detail-ren-kind]').forEach((titleEl) => {
      titleEl.addEventListener('click', (e) => {
        e.stopPropagation();
        const kind = titleEl.dataset.detailRenKind;
        const id = titleEl.dataset.detailRenId;
        const curCustom = titleEl.dataset.detailRenVal || '';
        startInlineRename(titleEl, curCustom || titleEl.textContent || '', {
          placeholder: t('rename.custom_ph'),
          onSave: async (val) => {
            const res = await api()?.set_item_custom_name(kind, id, val);
            if (res && res.ok) {
              showToast(t(res.custom_name ? 'rename.saved' : 'rename.restored'));
              if (kind === 'makeup') openMakeupDetail(id, { preserveBack: true });
              else openClothDetail(id, { preserveBack: true });
              if (state.nav === 'wardrobe') loadGallery(false);
              else if (state.nav === 'makeup') loadMakeupGallery(false);
              else if (state.nav === 'warehouse') loadWarehouse();
            }
          },
        });
      });
    });
  }

  // ==================== 账户级首次确认弹窗 ====================
  function confirmWithAccountPref(prefKey, title, message) {
    return new Promise(async (resolve) => {
      const a = api();
      if (a && typeof a.get_account_prefs === 'function') {
        try {
          const res = await a.get_account_prefs();
          if (res && res.ok && res.prefs && res.prefs[prefKey]) {
            resolve(true);
            return;
          }
        } catch (_e) {
          // ignore
        }
      }
      const overlay = $('account-confirm-overlay');
      const chk = $('account-confirm-dont-show');
      if (!overlay) {
        resolve(window.confirm(message || title || t('modal.account_confirm_msg_default')));
        return;
      }
      $('account-confirm-title').textContent = title || t('modal.confirm_op');
      $('account-confirm-msg').textContent = message || t('modal.account_confirm_msg_default');
      if (chk) chk.checked = false;
      overlay.classList.remove('hidden');

      const cleanup = (ok) => {
        overlay.classList.add('hidden');
        $('btn-account-confirm-ok').onclick = null;
        $('btn-account-confirm-cancel').onclick = null;
        resolve(ok);
      };
      $('btn-account-confirm-cancel').onclick = () => cleanup(false);
      $('btn-account-confirm-ok').onclick = async () => {
        if (chk && chk.checked && a && typeof a.set_account_pref === 'function') {
          try {
            await a.set_account_pref(prefKey, true);
          } catch (_e) {
            // ignore
          }
        }
        cleanup(true);
      };
    });
  }

  let _manualMetaCache = null;
  let _refreshOpenManualPicker = null;
  async function getManualMeta() {
    if (_manualMetaCache) return _manualMetaCache;
    const a = api();
    if (!a || typeof a.get_manual_catalog_meta !== 'function') {
      return { cloth_categories: [], makeup_categories: [], tags: [] };
    }
    try {
      const res = await a.get_manual_catalog_meta();
      if (res && res.ok) {
        _manualMetaCache = res;
        return res;
      }
      if (res && res.error) console.error('get_manual_catalog_meta error:', res.error);
    } catch (e) {
      console.error('get_manual_catalog_meta failed:', e);
    }
    return { cloth_categories: [], makeup_categories: [], tags: [] };
  }

  function _bindClothVariantChecks(rootEl, onChange) {
    const baseChk = rootEl.querySelector('[data-var-chk="base"]');
    const glowChk = rootEl.querySelector('[data-var-chk="glow"]');
    const evoChks = Array.from(rootEl.querySelectorAll('[data-var-chk^="evo_"]'))
      .sort((x, y) => Number(x.dataset.stage || 0) - Number(y.dataset.stage || 0));

    const getValues = () => {
      const owned = baseChk ? baseChk.checked : false;
      const glowed_up = owned && glowChk ? glowChk.checked : false;
      let evolution_stage = 0;
      if (owned) {
        for (const el of evoChks) {
          if (el.checked) evolution_stage = Math.max(evolution_stage, Number(el.dataset.stage || 0));
        }
      }
      return { owned, glowed_up, evolution_stage };
    };

    if (baseChk) {
      baseChk.addEventListener('change', () => {
        if (!baseChk.checked) {
          if (glowChk) glowChk.checked = false;
          evoChks.forEach((el) => { el.checked = false; });
        }
        if (onChange) onChange(getValues());
      });
    }
    if (glowChk) {
      glowChk.addEventListener('change', () => {
        if (glowChk.checked && baseChk) baseChk.checked = true;
        if (onChange) onChange(getValues());
      });
    }
    evoChks.forEach((el) => {
      el.addEventListener('change', () => {
        const st = Number(el.dataset.stage || 0);
        if (el.checked) {
          if (baseChk) baseChk.checked = true;
          evoChks.forEach((o) => { if (Number(o.dataset.stage || 0) <= st) o.checked = true; });
        } else {
          evoChks.forEach((o) => { if (Number(o.dataset.stage || 0) >= st) o.checked = false; });
        }
        if (onChange) onChange(getValues());
      });
    });
    return getValues;
  }

  function tUnmatchedReasonShort(reason) {
    const r = String(reason || 'low_score');
    if (r === 'ambiguous') return t('unmatched.reason_short_ambiguous');
    if (r === 'orphan_variant') return t('unmatched.reason_short_orphan');
    if (r === 'manually_removed') return t('unmatched.reason_short_override');
    if (r === 'order_conflict') return t('unmatched.reason_short_order');
    return t('unmatched.reason_short_low');
  }

  function tUnmatchedReasonDesc(reason) {
    const r = String(reason || 'low_score');
    if (r === 'ambiguous') return t('unmatched.reason_desc_ambiguous');
    if (r === 'orphan_variant') return t('unmatched.reason_desc_orphan');
    if (r === 'manually_removed') return t('unmatched.reason_desc_override');
    if (r === 'order_conflict') return t('unmatched.reason_desc_order');
    return t('unmatched.reason_desc_low');
  }

  async function openMakeupUnmatchedDetail(uid) {
    const a = api();
    if (!a) return;
    const u = await a.get_makeup_unmatched_detail(uid);
    if (!u) return;
    const reason = String(u.reason || 'low_score');
    const cands = Array.isArray(u.candidates) && u.candidates.length
      ? u.candidates
      : (u.best_guess_id ? [{
        id: u.best_guess_id,
        name: u.best_guess_name || u.best_guess_id,
        category: u.best_guess_category || '',
        score: u.best_score || 0,
        thumb_url: u.guess_url || '',
        is_cross_category: false,
      }] : []);

    const detCatDisp = u.detected_category_label || (u.detected_category ? tCat(u.detected_category) : t('common.unknown'));
    const candCardsHtml = cands.length
      ? cands.map((c, idx) => {
        const cImg = c.img_url || c.thumb_url || '';
        const cCatDisp = c.category_label || (c.category ? tCat(c.category) : '');
        return `
          <div class="um-cand-card ${idx === 0 ? 'is-top' : ''}">
            <div class="um-cand-head">
              <span class="um-cand-rank mono">#${idx + 1}</span>
              <span class="mono">${Number(c.score || 0).toFixed(3)}</span>
            </div>
            ${cImg ? `<img src="${escapeAttr(safeUrl(cImg))}" alt="">` : ''}
            <div class="um-cand-name" title="${escapeAttr(c.name || '')}">${escapeHtml(c.name || c.id || '')}</div>
            <div class="um-cand-meta">
              ${cCatDisp ? `<span>${escapeHtml(cCatDisp)}</span>` : ''}
              ${c.is_cross_category ? `<span class="um-cand-cross-badge">${escapeHtml(t('unmatched.cross_cat_badge'))}</span>` : ''}
            </div>
            <button class="btn btn-primary btn-xs um-cand-pick-btn" type="button" data-mk-cand-idx="${idx}">${escapeHtml(t('unmatched.pick_this'))}</button>
          </div>
        `;
      }).join('')
      : `<div class="um-empty">${escapeHtml(t('unmatched.no_guess'))}</div>`;

    $('detail-body').innerHTML = `
      <div class="detail-hero">
        <div class="detail-meta">
          <div class="detail-kicker">${escapeHtml(t('detail.unmatched_mk_kicker', { id: u.id }))}</div>
          <h2 class="detail-title">${escapeHtml(t('detail.source_cat_label', { cat: detCatDisp }))}</h2>
          <div class="detail-suit">${escapeHtml(u.source_folder || '')} / ${escapeHtml(u.source_page || '')}</div>
        </div>
      </div>
      <div class="um-reason-banner reason-${escapeAttr(reason)}">${escapeHtml(tUnmatchedReasonDesc(reason))}</div>
      <div class="unmatched-compare">
        <div class="unmatched-box">
          <div class="detail-sec-title">${escapeHtml(t('detail.unmatched_orig'))}</div>
          <img src="${escapeAttr(safeUrl(u.crop_url))}" alt="">
        </div>
        <div class="unmatched-box">
          <div class="detail-sec-title">${escapeHtml(t('detail.unmatched_mk_guess'))}</div>
          ${u.guess_url ? `<img src="${escapeAttr(safeUrl(u.guess_url))}" alt="">` : ''}
          <div class="cloth-name">${escapeHtml(u.best_guess_name || t('unmatched.no_guess'))}</div>
          <div class="cloth-meta mono">${escapeHtml(t('unmatched.best_score', { score: (u.best_score || 0).toFixed(3) }))}</div>
        </div>
      </div>
      <div class="um-candidates-section">
        <div class="detail-sec-title">${escapeHtml(t('unmatched.candidates_title'))}</div>
        <div class="um-candidates-grid">${candCardsHtml}</div>
      </div>
      <div class="unmatched-repair-actions">
        <button id="btn-um-mk-toggle-pick" class="btn btn-secondary btn-sm" type="button">${escapeHtml(t('detail.manual_assign'))}</button>
        <button id="btn-um-mk-ignore" class="btn btn-danger-soft btn-sm" type="button">${escapeHtml(t('detail.ignore_remove'))}</button>
      </div>
      <div id="um-mk-picker-panel" class="unmatched-picker-panel hidden">
        <div class="um-picker-filters">
          <select id="um-mk-cat-sel" class="um-select"></select>
          <input id="um-mk-search" class="um-input" type="text" placeholder="${escapeHtml(t('unmatched.search_mk_ph'))}">
          <button id="btn-um-mk-search" class="btn btn-secondary btn-xs" type="button">${escapeHtml(t('common.search'))}</button>
        </div>
        <div id="um-mk-results" class="um-picker-grid"></div>
        <div id="um-mk-selected-bar" class="um-selected-bar hidden"></div>
      </div>
    `;
    $('detail-overlay').classList.remove('hidden');

    const finishRefresh = async (msg) => {
      showToast(msg || t('common.op_done'));
      $('detail-overlay').classList.add('hidden');
      await loadStats();
      if (typeof loadMakeupGallery === 'function') loadMakeupGallery();
    };

    $('detail-body').querySelectorAll('[data-mk-cand-idx]').forEach((btn) => {
      btn.addEventListener('click', async () => {
        const cand = cands[Number(btn.dataset.mkCandIdx)];
        if (!cand || !cand.id) return;
        const ok = await confirmWithAccountPref(
          'unmatched_remove_ack',
          t('unmatched.rm_title'),
          t('unmatched.rm_mk_assign', { name: cand.name || cand.id })
        );
        if (!ok) return;
        const res = await a.resolve_unmatched_makeup({ uid: u.id, action: 'assign', makeup_id: cand.id });
        if (res && res.ok) await finishRefresh(res.message);
        else showToast((res && res.error) || t('common.op_fail'));
      });
    });

    $('btn-um-mk-ignore').addEventListener('click', async () => {
      const ok = await confirmWithAccountPref(
        'unmatched_remove_ack',
        t('unmatched.rm_title'),
        t('unmatched.rm_mk_ignore')
      );
      if (!ok) return;
      const res = await a.resolve_unmatched_makeup({ uid: u.id, action: 'ignore' });
      if (res && res.ok) await finishRefresh(res.message);
      else showToast((res && res.error) || t('common.op_fail'));
    });

    $('btn-um-mk-toggle-pick').addEventListener('click', async () => {
      const panel = $('um-mk-picker-panel');
      panel.classList.toggle('hidden');
      if (!panel.classList.contains('hidden')) {
        const meta = await getManualMeta();
        const sel = $('um-mk-cat-sel');
        if (!sel.options.length) {
          sel.innerHTML = `<option value="">${escapeHtml(t('unmatched.all_cats'))}</option>` +
            (meta.makeup_categories || []).map((c) => `<option value="妆容/${escapeHtml(c)}">${escapeHtml(tCat(c))}</option>`).join('');
          if (u.detected_category) sel.value = `妆容/${u.detected_category}`;
        }
        runMkSearch();
      }
    });

    let pickedMk = null;
    const runMkSearch = async () => {
      const cat = $('um-mk-cat-sel').value;
      const kw = $('um-mk-search').value.trim();
      const res = await a.search_manual_catalog({
        scope: 'makeups',
        categories: cat ? [cat] : [],
        search: kw,
        page: 1,
        page_size: 24,
      });
      const box = $('um-mk-results');
      if (!res || !res.ok || !res.items.length) {
        box.innerHTML = `<div class="um-empty">${escapeHtml(t('unmatched.not_found_mk'))}</div>`;
        return;
      }
      box.innerHTML = res.items.map((it) => `
        <button type="button" class="um-pick-card ${pickedMk && pickedMk.id === it.id ? 'is-selected' : ''}" data-mk-id="${escapeHtml(it.id)}" data-mk-name="${escapeHtml(it.name)}">
          <img src="${escapeAttr(safeUrl(it.thumb_url))}" alt="">
          <span class="um-pick-name">${escapeHtml(it.name)}</span>
          <span class="um-pick-cat">${escapeHtml(tCat(it.category_name))}</span>
        </button>
      `).join('');
      box.querySelectorAll('.um-pick-card').forEach((btn) => {
        btn.addEventListener('click', () => {
          pickedMk = { id: btn.dataset.mkId, name: btn.dataset.mkName };
          box.querySelectorAll('.um-pick-card').forEach((b) => b.classList.toggle('is-selected', b === btn));
          const bar = $('um-mk-selected-bar');
          bar.classList.remove('hidden');
          bar.innerHTML = `
            <span>${escapeHtml(t('common.selected_prefix'))}<b>${escapeHtml(pickedMk.name)}</b></span>
            <button id="btn-um-mk-confirm-pick" class="btn btn-primary btn-xs" type="button">${escapeHtml(t('detail.confirm_manual_assign'))}</button>
          `;
          $('btn-um-mk-confirm-pick').addEventListener('click', async () => {
            const ok = await confirmWithAccountPref(
              'unmatched_remove_ack',
              t('unmatched.rm_title'),
              t('unmatched.rm_mk_assign', { name: pickedMk.name })
            );
            if (!ok) return;
            const sr = await a.resolve_unmatched_makeup({ uid: u.id, action: 'assign', makeup_id: pickedMk.id });
            if (sr && sr.ok) await finishRefresh(sr.message);
            else showToast((sr && sr.error) || t('common.op_fail'));
          });
        });
      });
    };
    $('btn-um-mk-search').addEventListener('click', runMkSearch);
    $('um-mk-cat-sel').addEventListener('change', runMkSearch);
    $('um-mk-search').addEventListener('keydown', (e) => { if (e.key === 'Enter') runMkSearch(); });
  }

  function renderGalleryGrid(items, source) {
    const grid = $('wardrobe-grid');
    const empty = $('wardrobe-empty');
    if (!items || !items.length) {
      grid.className = 'wardrobe-grid';
      grid.innerHTML = '';
      empty.classList.remove('hidden');
      $('empty-text').textContent = source === 'unmatched'
        ? t('cloth.empty_unmatched_great')
        : (source === 'unowned' ? t('empty.clothes_unowned') : t('empty.clothes_all'));
      return;
    }
    empty.classList.add('hidden');
    if (source === 'suits') {
      grid.className = 'wardrobe-grid';
      grid.innerHTML = items.map((s) => {
        const cls = ['suit-card'];
        if (s.completed) cls.push('is-complete');
        else if (s.owned_pieces > 0) cls.push('is-partial');
        const badgeTxt = s.completed ? t('suits.completed_badge') : `${s.owned_pieces}/${s.total_pieces}`;
        const srcStr = Array.isArray(s.sources) && s.sources.length ? s.sources[0] : '';
        return `
          <div class="${cls.join(' ')}" data-suit-id="${escapeHtml(s.id)}">
            <span class="suit-progress-pill mono">${escapeHtml(badgeTxt)}</span>
            <img class="cloth-thumb" src="${escapeAttr(safeUrl(s.thumb_url))}" loading="lazy" alt="">
            <div class="cloth-name">${escapeHtml(s.name)}</div>
            <div class="cloth-meta">${escapeHtml(s.rarity ? `${s.rarity}★` : '')}${srcStr ? ' · ' + escapeHtml(srcStr) : ''}</div>
          </div>
        `;
      }).join('');
      return;
    }
    if (source === 'unowned') {
      grid.className = 'unowned-list';
      grid.innerHTML = items.map((it) => {
        const dispName = it.display_name || it.name;
        const srcList = Array.isArray(it.sources) ? it.sources : [];
        const srcStr = srcList.length ? srcList.join(' / ') : t('unowned.no_source');
        const isLong = srcStr.length > 26;
        const imgInfo = resolveDisplayImg(it.id, it.thumb_url, false);
        return `
          <div class="unowned-row" data-cloth-id="${escapeHtml(it.id)}">
            <button class="btn btn-secondary btn-sm unowned-edit-btn" type="button" data-quick-edit-kind="cloth" data-quick-edit-id="${escapeHtml(it.id)}">${escapeHtml(t('unowned.edit_status'))}</button>
            <div class="unowned-thumb-wrap">
              ${buildFavCornerBtn('cloth', it.id, it.favorited)}
              <img ${buildImgAttrs(imgInfo, '')} loading="lazy" alt="">
            </div>
            <div class="unowned-main">
              <div class="unowned-name is-renamable" data-rename-kind="cloth" data-rename-id="${escapeHtml(it.id)}" data-rename-val="${escapeHtml(it.custom_name || '')}" title="${escapeHtml(t('rename.title_hint', { name: it.name }))}">${escapeHtml(dispName)}</div>
              <div class="unowned-meta">${escapeHtml(it.rarity_str)} · ${escapeHtml(tCat(it.category_short))}${it.suit_name ? ' · ' + escapeHtml(it.suit_name) : ''}</div>
              ${it.matched_variant_name ? `<div class="variant-match-pill" title="${escapeAttr(it.matched_variant_name)}">${escapeHtml(t('search.matched_variant', { name: it.matched_variant_name }))}</div>` : ''}
            </div>
            <div class="unowned-source-col">
              <div class="unowned-source-text${srcList.length ? '' : ' is-empty'}">${escapeHtml(srcStr)}</div>
              ${isLong ? `<button class="unowned-expand-btn" type="button" data-expand-source="1">${escapeHtml(t('common.expand'))}</button>` : ''}
            </div>
          </div>
        `;
      }).join('');
      return;
    }
    grid.className = 'wardrobe-grid';
    grid.innerHTML = items.map((it) => {
      if (source === 'unmatched') {
        const rCode = String(it.reason || 'low_score');
        const catDisp = it.detected_category_label || (it.detected_category ? tCat(it.detected_category) : it.id);
        return `
          <div class="cloth-card" data-unmatched-id="${escapeHtml(it.id)}">
            <img class="cloth-thumb" src="${escapeAttr(safeUrl(it.thumb_url))}" loading="lazy" alt="">
            <div class="cloth-name">${escapeHtml(catDisp)}</div>
            <div class="cloth-meta mono">${escapeHtml(t('unmatched.best_score', { score: (it.best_score || 0).toFixed(2) }))}</div>
            <span class="um-reason-pill reason-${escapeAttr(rCode)}">${escapeHtml(tUnmatchedReasonShort(rCode))}</span>
          </div>
        `;
      }
      const cls = ['cloth-card'];
      let stamp = '';
      if (!it.owned) {
        cls.push('unowned');
      } else if (it.evolution_stage > 0) {
        cls.push('tier-evo');
        stamp = `<span class="card-stamp evo">${escapeHtml(t('cloth.stamp_evo', { n: it.evolution_stage }))}</span>`;
      } else if (it.glowed_up) {
        cls.push('tier-glow');
        stamp = `<span class="card-stamp glow">${escapeHtml(t('cloth.stamp_glow'))}</span>`;
      }
      const dispName = it.display_name || it.name;
      const imgInfo = resolveDisplayImg(it.id, it.thumb_url, false);
      return `
        <div class="${cls.join(' ')}" data-cloth-id="${escapeHtml(it.id)}">
          ${buildFavCornerBtn('cloth', it.id, it.favorited)}
          ${stamp}
          <img ${buildImgAttrs(imgInfo, 'cloth-thumb')} loading="lazy" alt="">
          <div class="cloth-name is-renamable" data-rename-kind="cloth" data-rename-id="${escapeHtml(it.id)}" data-rename-val="${escapeHtml(it.custom_name || '')}" title="${escapeHtml(t('rename.title_hint', { name: it.name }))}">${escapeHtml(dispName)}</div>
          <div class="cloth-meta">${escapeHtml(it.rarity_str)} · ${escapeHtml(tCat(it.category_short))}</div>
          ${it.matched_variant_name ? `<div class="variant-match-pill" title="${escapeAttr(it.matched_variant_name)}">${escapeHtml(t('search.matched_variant', { name: it.matched_variant_name }))}</div>` : ''}
        </div>
      `;
    }).join('');
  }

  // ==================== 服装详情弹窗（含仓库铅笔编辑 / 部件状态副本） ====================
  const PENCIL_SVG = '<svg width="14" height="14" viewBox="0 0 20 20" fill="none"><path d="M13.8 3.2L16.8 6.2L6.8 16.2L3 17L3.8 13.2L13.8 3.2Z" stroke="currentColor" stroke-width="1.6" stroke-linejoin="round"/><path d="M11.6 5.4L14.6 8.4" stroke="currentColor" stroke-width="1.5" stroke-linecap="round"/></svg>';

  const PICKER_CATEGORIES = [
    '全部', '发型', '连衣裙', '外套', '上衣', '下装', '袜子', '鞋子',
    '饰品/发饰', '饰品/帽子', '饰品/耳饰', '饰品/颈饰', '饰品/项圈',
    '饰品/胸饰', '饰品/手持物', '饰品/手套', '饰品/面饰', '饰品/背饰',
    '饰品/腕饰', '饰品/臂饰', '饰品/挂饰', '饰品/肤绘', '饰品/戒指', '饰品/幻形饰物',
  ];

  function defaultCustomParams(src) {
    const s = (src && typeof src === 'object') ? src : {};
    const v3 = (o, defVal) => ({
      x: Number.isFinite(Number(o && o.x)) ? Number(o.x) : defVal,
      y: Number.isFinite(Number(o && o.y)) ? Number(o.y) : defVal,
      z: Number.isFinite(Number(o && o.z)) ? Number(o.z) : defVal,
    });
    return {
      scale: v3(s.scale, 100),
      translation: v3(s.translation, 0),
      rotation: v3(s.rotation, 0),
      hidden: !!s.hidden,
      cloth_match: typeof s.cloth_match === 'boolean' ? s.cloth_match : false,
      note: String(s.note || ''),
    };
  }

  function formatCustomParamsSummary(cp) {
    if (!cp || typeof cp !== 'object') return null;
    const sc = cp.scale || { x: 100, y: 100, z: 100 };
    const tr = cp.translation || { x: 0, y: 0, z: 0 };
    const rt = cp.rotation || { x: 0, y: 0, z: 0 };
    const scaleText = (sc.x === sc.y && sc.y === sc.z)
      ? `${Math.round(sc.x)}%`
      : `X ${Math.round(sc.x)}% · Y ${Math.round(sc.y)}% · Z ${Math.round(sc.z)}%`;
    const transText = (tr.x || tr.y || tr.z)
      ? `X ${Number(tr.x) >= 0 ? '+' : ''}${tr.x} · Y ${Number(tr.y) >= 0 ? '+' : ''}${tr.y} · Z ${Number(tr.z) >= 0 ? '+' : ''}${tr.z}`
      : t('wh.default_zero');
    const rotText = (rt.x || rt.y || rt.z)
      ? `X ${Number(rt.x) >= 0 ? '+' : ''}${rt.x}° · Y ${Number(rt.y) >= 0 ? '+' : ''}${rt.y}° · Z ${Number(rt.z) >= 0 ? '+' : ''}${rt.z}°`
      : t('wh.default_deg');
    return {
      pattern_variant: null,
      effect_hidden: false,
      regions: [{
        label: cp.note ? `${escapeHtml(t('wh.param_note_lbl', { note: cp.note }))}` : t('code_helper.custom_params'),
        hidden: !!cp.hidden,
        cloth_match: typeof cp.cloth_match === 'boolean' ? cp.cloth_match : null,
        scale_text: scaleText,
        translation_text: transText,
        rotation_text: rotText,
      }],
    };
  }

  function computeExcludedCatsForSlot(excludeSlotKey) {
    const occupied = new Set();
    const res = state.warehouse.viewAnalysis;
    const edits = state.warehouse.viewEdits || {};
    const removed = new Set(state.warehouse.viewRemovedKeys || []);
    if (res && Array.isArray(res.clothes_items)) {
      res.clothes_items.forEach((it) => {
        const key = `c_${it.id_str}`;
        if (key === excludeSlotKey || removed.has(key)) return;
        const ed = edits[key];
        const cat = (ed && ed._replaced_cat) || it.category_name || '';
        if (cat) occupied.add(cat);
      });
    }
    (state.warehouse.viewAddedSlots || []).forEach((s) => {
      const key = `slot_${s.slot_id}`;
      if (key === excludeSlotKey) return;
      const ed = edits[key];
      const cat = (ed && ed._replaced_cat) || s._cat || '';
      if (cat) occupied.add(cat);
    });
    const reasons = {};
    if (occupied.has('连衣裙')) {
      reasons['上衣'] = t('wh.conflict_dress');
      reasons['下装'] = t('wh.conflict_dress');
    }
    if (occupied.has('上衣') || occupied.has('下装')) {
      reasons['连衣裙'] = t('wh.conflict_top_bottom');
    }
    occupied.forEach((c) => {
      if (!reasons[c]) reasons[c] = t('wh.picker_cat_conflict');
    });
    return { excluded: Object.keys(reasons), reasons };
  }

  function buildCustomParamsEditorHtml(cp) {
    const p = defaultCustomParams(cp);
    return `
      <div class="detail-edit-title">${escapeHtml(t('detail.param_editor_title'))}</div>
      <div class="param-editor-grid">
        <div class="param-group-label">${escapeHtml(t('detail.param_scale_pct'))}</div>
        <label class="param-field"><span>X</span><input type="number" step="1" data-p-vec="scale" data-p-axis="x" value="${p.scale.x}"></label>
        <label class="param-field"><span>Y</span><input type="number" step="1" data-p-vec="scale" data-p-axis="y" value="${p.scale.y}"></label>
        <label class="param-field"><span>Z</span><input type="number" step="1" data-p-vec="scale" data-p-axis="z" value="${p.scale.z}"></label>
        <div class="param-group-label">${escapeHtml(t('detail.param_translation_xyz'))}</div>
        <label class="param-field"><span>X</span><input type="number" step="0.1" data-p-vec="translation" data-p-axis="x" value="${p.translation.x}"></label>
        <label class="param-field"><span>Y</span><input type="number" step="0.1" data-p-vec="translation" data-p-axis="y" value="${p.translation.y}"></label>
        <label class="param-field"><span>Z</span><input type="number" step="0.1" data-p-vec="translation" data-p-axis="z" value="${p.translation.z}"></label>
        <div class="param-group-label">${escapeHtml(t('detail.param_rotation_deg'))}</div>
        <label class="param-field"><span>X</span><input type="number" step="0.5" data-p-vec="rotation" data-p-axis="x" value="${p.rotation.x}"></label>
        <label class="param-field"><span>Y</span><input type="number" step="0.5" data-p-vec="rotation" data-p-axis="y" value="${p.rotation.y}"></label>
        <label class="param-field"><span>Z</span><input type="number" step="0.5" data-p-vec="rotation" data-p-axis="z" value="${p.rotation.z}"></label>
      </div>
      <div class="param-flags-row">
        <label class="picker-owned-chk"><input type="checkbox" data-p-flag="hidden"${p.hidden ? ' checked' : ''}> ${escapeHtml(t('detail.param_hidden'))}</label>
        <label class="picker-owned-chk"><input type="checkbox" data-p-flag="cloth_match"${p.cloth_match ? ' checked' : ''}> ${escapeHtml(t('detail.param_auto_fit'))}</label>
      </div>
      <input type="text" class="param-note-input" data-p-note maxlength="120" value="${escapeHtml(p.note)}" placeholder="${escapeHtml(t('wh.param_note_ph'))}">
    `;
  }

  function readCustomParamsFromContainer(rootEl) {
    if (!rootEl) return null;
    const scale = { x: 100, y: 100, z: 100 };
    const translation = { x: 0, y: 0, z: 0 };
    const rotation = { x: 0, y: 0, z: 0 };
    const map = { scale, translation, rotation };
    rootEl.querySelectorAll('[data-p-vec]').forEach((inp) => {
      const vec = map[inp.dataset.pVec];
      const axis = inp.dataset.pAxis;
      if (vec && axis) {
        const v = Number(inp.value);
        vec[axis] = Number.isFinite(v) ? v : vec[axis];
      }
    });
    const hidEl = rootEl.querySelector('[data-p-flag="hidden"]');
    const cmEl = rootEl.querySelector('[data-p-flag="cloth_match"]');
    const noteEl = rootEl.querySelector('[data-p-note]');
    return {
      scale,
      translation,
      rotation,
      hidden: !!(hidEl && hidEl.checked),
      cloth_match: !!(cmEl && cmEl.checked),
      note: noteEl ? noteEl.value.trim() : '',
    };
  }

  async function openClothDetail(clothId, ctx) {
    const a = api();
    if (!a) return;
    if (ctx && ctx.fromCompendium && ctx.suitId) {
      state.detailBackSuitId = String(ctx.suitId);
    } else if (!(ctx && ctx.preserveBack)) {
      state.detailBackSuitId = null;
    }
    state.detailOpenSuitId = null;
    const isPartState = ctx && ctx.mode === 'part_state' && ctx.stateId;
    const d = isPartState
      ? await a.get_warehouse_part_state_detail(ctx.stateId)
      : (clothId ? await a.get_cloth_detail(clothId) : null);

    // 搭配码新增空槽位尚未选择部件
    if (!d && ctx && ctx.mode === 'wh_code') {
      state.detailOpenItem = null;
      state.detailCtx = Object.assign({ editing: true, selectedClothId: '', highlightedPalettes: [], customParams: null, isAccessory: false }, ctx);
      renderEmptySlotDetailModal();
      return;
    }
    if (!d) return;

    state.detailOpenItem = isPartState ? null : { kind: 'cloth', id: String(d.id) };
    const editableCtx = ctx && (ctx.mode === 'wh_code' || ctx.mode === 'wh_item' || ctx.mode === 'part_state');
    const initHl = editableCtx
      ? Array.isArray(ctx.highlightedPalettes) ? ctx.highlightedPalettes.map((x) => Number(x))
        : (Array.isArray(d.highlighted_palettes) ? d.highlighted_palettes.map((x) => Number(x)) : [])
      : [];
    const initCp = editableCtx
      ? (ctx.customParams !== undefined ? ctx.customParams : (d.custom_params || null))
      : null;

    state.detailCtx = editableCtx ? Object.assign({}, ctx, {
      editing: !!ctx.startEditing,
      selectedClothId: String(d.id),
      baseDisplayName: String(d.display_name || d.name || ''),
      highlightedPalettes: initHl,
      customParams: initCp,
      isAccessory: !!d.is_accessory,
      clothDetail: d,
    }) : null;

    renderClothDetailSheet(d);
    $('detail-overlay').classList.remove('hidden');
  }

  function renderEmptySlotDetailModal() {
    const c = state.detailCtx;
    if (!c) return;
    const { excluded, reasons } = computeExcludedCatsForSlot(c.slotKey);
    const catOpts = PICKER_CATEGORIES.map((cat) => {
      const dis = cat !== '全部' && reasons[cat];
      return `<option value="${escapeHtml(cat)}"${dis ? ' disabled' : ''}>${escapeHtml(cat)}${dis ? `（${escapeHtml(reasons[cat])}）` : ''}</option>`;
    }).join('');
    $('detail-body').innerHTML = `
      <div class="detail-hero">
        <div class="detail-meta">
          <div class="detail-kicker"><span>${escapeHtml(t('warehouse.title'))} · ${escapeHtml(t('wh.tab_codes'))}</span><span>·</span><span>${escapeHtml(t('detail.picker_empty_kicker'))}</span></div>
          <div class="detail-title-row">
            <h2 class="detail-title">${escapeHtml(t('detail.picker_empty_title'))}</h2>
          </div>
          <div class="detail-suit">${escapeHtml(t('detail.picker_mutex_note'))}</div>
        </div>
      </div>
      <div class="detail-edit-panel">
        <div class="picker-source-tabs">
          <button class="picker-source-tab active" type="button" data-picker-tab="catalog">${escapeHtml(t('detail.picker_tab_catalog'))}</button>
          <button class="picker-source-tab" type="button" data-picker-tab="snapshots">${escapeHtml(t('detail.picker_tab_snapshots'))}</button>
        </div>
        <div class="picker-controls">
          <input id="detail-picker-search" type="text" placeholder="${escapeHtml(t('wh.picker_search_ph'))}">
          <select id="detail-picker-cat">${catOpts}</select>
          <label id="detail-picker-owned-wrap" class="picker-owned-chk"><input id="detail-picker-owned" type="checkbox"> ${escapeHtml(t('detail.picker_owned_only'))}</label>
        </div>
        <div id="detail-picker-grid" class="picker-grid"></div>
        <div class="detail-edit-actions">
          <button id="btn-detail-edit-cancel" class="btn btn-secondary btn-sm" type="button">${escapeHtml(t('common.close'))}</button>
        </div>
      </div>
    `;
    bindDetailPickerEvents(excluded);
    $('detail-overlay').classList.remove('hidden');
  }

  function bindDetailPickerEvents(excludedCats) {
    const c = state.detailCtx;
    const gridEl = $('detail-picker-grid');
    const searchEl = $('detail-picker-search');
    const catEl = $('detail-picker-cat');
    const ownedEl = $('detail-picker-owned');
    const ownedWrap = $('detail-picker-owned-wrap');
    const tabBtns = Array.from($('detail-body').querySelectorAll('[data-picker-tab]'));
    const cancelBtn = $('btn-detail-edit-cancel');
    if (cancelBtn) cancelBtn.addEventListener('click', () => $('detail-overlay').classList.add('hidden'));
    if (!gridEl) return;

    if (c && !c.pickerTab) c.pickerTab = 'catalog';
    let snapshotCache = {};
    let timer = null;

    const syncTabUI = () => {
      const curTab = (c && c.pickerTab) || 'catalog';
      tabBtns.forEach((b) => b.classList.toggle('active', b.dataset.pickerTab === curTab));
      if (ownedWrap) ownedWrap.classList.toggle('hidden', curTab === 'snapshots');
    };

    const runSearch = async () => {
      syncTabUI();
      const curTab = (c && c.pickerTab) || 'catalog';
      const search = searchEl ? searchEl.value.trim() : '';
      const cat = catEl ? catEl.value : '全部';

      if (curTab === 'snapshots') {
        const res = await api()?.search_part_states_for_picker({
          search,
          cat,
          excluded_cats: excludedCats || [],
          limit: 80,
        });
        const items = (res && res.ok && res.items) ? res.items : [];
        snapshotCache = {};
        if (!items.length) {
          gridEl.innerHTML = `<div class="source-empty" style="grid-column:1/-1;">${escapeHtml(t('wh.picker_empty_snap'))}</div>`;
          return;
        }
        items.forEach((it) => { snapshotCache[String(it.state_id)] = it; });
        gridEl.innerHTML = items.map((it) => {
          const palCnt = Array.isArray(it.highlighted_palettes) ? it.highlighted_palettes.length : 0;
          const badges = [];
          if (palCnt > 0) badges.push(`<span class="picker-mini-badge dye">${escapeHtml(t('code.badge_dye'))}${palCnt}</span>`);
          if (it.custom_params) badges.push(`<span class="picker-mini-badge custom">${escapeHtml(t('code.badge_custom'))}</span>`);
          return `
            <div class="picker-item" data-pick-snapshot-id="${escapeHtml(it.state_id)}" data-pick-cloth-id="${escapeHtml(it.cloth_id)}" data-pick-cloth-cat="${escapeHtml(it.category_name)}" title="${escapeHtml(it.display_name)} (${escapeHtml(it.category_name)})">
              <img src="${escapeAttr(safeUrl(it.thumb_url))}" loading="lazy" alt="">
              <div class="picker-item-name">${escapeHtml(it.display_name)}</div>
              <div class="picker-item-cat">${escapeHtml(tCat(it.category_short))}</div>
              ${badges.length ? `<div class="picker-item-badges">${badges.join('')}</div>` : ''}
            </div>
          `;
        }).join('');
        return;
      }

      const res = await api()?.search_clothes_for_picker({
        search,
        cat,
        owned_only: !!(ownedEl && ownedEl.checked),
        excluded_cats: excludedCats || [],
        limit: 80,
      });
      const items = (res && res.ok && res.items) ? res.items : [];
      if (!items.length) {
        gridEl.innerHTML = `<div class="source-empty" style="grid-column:1/-1;">${escapeHtml(t('wh.picker_empty'))}</div>`;
        return;
      }
      gridEl.innerHTML = items.map((it) => `
        <div class="picker-item${String(it.id) === String(c.selectedClothId) ? ' is-selected' : ''}" data-pick-cloth-id="${escapeHtml(it.id)}" data-pick-cloth-cat="${escapeHtml(it.category_name)}" title="${escapeHtml(it.display_name)} (${escapeHtml(it.category_name)})">
          <img src="${escapeAttr(safeUrl(it.thumb_url))}" loading="lazy" alt="">
          <div class="picker-item-name">${escapeHtml(it.display_name)}</div>
          <div class="picker-item-cat">${escapeHtml(tCat(it.category_short))}</div>
        </div>
      `).join('');
    };

    tabBtns.forEach((btn) => {
      btn.addEventListener('click', () => {
        if (c) c.pickerTab = btn.dataset.pickerTab || 'catalog';
        runSearch();
      });
    });
    if (searchEl) searchEl.addEventListener('input', () => { clearTimeout(timer); timer = setTimeout(runSearch, 180); });
    if (catEl) catEl.addEventListener('change', runSearch);
    if (ownedEl) ownedEl.addEventListener('change', runSearch);
    gridEl.addEventListener('click', async (e) => {
      const card = e.target.closest('[data-pick-cloth-id]');
      if (!card || !c) return;
      const newId = card.dataset.pickClothId;
      const newCat = card.dataset.pickClothCat || '';
      const snapId = card.dataset.pickSnapshotId || '';
      const snap = snapId ? snapshotCache[snapId] : null;
      const nd = await api()?.get_cloth_detail(newId);
      if (!nd) return;
      c.selectedClothId = String(newId);
      c.selectedClothCat = newCat;
      c.isAccessory = !!nd.is_accessory;
      c.clothDetail = nd;
      if (snap) {
        c.highlightedPalettes = Array.isArray(snap.highlighted_palettes)
          ? snap.highlighted_palettes.map((x) => Number(x))
          : [];
        c.customParams = (nd.is_accessory && snap.custom_params)
          ? JSON.parse(JSON.stringify(snap.custom_params))
          : null;
      } else if (!nd.is_accessory) {
        c.customParams = null;
      }
      if (c.isEmptySlot) {
        // 空槽位选中后直接保存并刷新详情
        const slotObj = (state.warehouse.viewAddedSlots || []).find((s) => `slot_${s.slot_id}` === c.slotKey);
        if (slotObj) {
          slotObj.cloth_id = String(newId);
          slotObj._cat = newCat;
        }
        state.warehouse.viewEdits[c.slotKey] = Object.assign({}, state.warehouse.viewEdits[c.slotKey] || {}, {
          replaced_cloth_id: String(newId),
          _replaced_cat: newCat,
          _replaced_name: nd.name,
          _replaced_thumb: nd.img_url,
          highlighted_palettes: Array.isArray(c.highlightedPalettes) ? c.highlightedPalettes.slice() : [],
          custom_params: c.customParams || null,
        });
        c.isEmptySlot = false;
        c.editing = true;
        await persistWarehouseOutfitEdits();
      }
      renderClothDetailSheet(nd);
    });
    runSearch();
  }

  function renderClothDetailSheet(d) {
    const c = state.detailCtx;
    const isEditable = !!c;
    const isEditing = !!(c && c.editing);
    const hlSet = new Set((c && c.highlightedPalettes) || []);
    const isWhCode = !!(c && c.mode === 'wh_code');
    const isPartState = !!(c && c.mode === 'part_state');

    const previewBoxClass = d.evolution_stage > 0 ? 'owned-evo' : (d.glowed_up ? 'owned-glow' : '');
    const badgesHtml = d.badges.map((b, idx) =>
      `<span class="tag-pill ${idx === 0 && d.owned ? 'accent' : ''}">${escapeHtml(tBadge(b))}</span>`
    ).join('');
    const tagsHtml = (d.tags || []).map((t) => `<span class="tag-pill">${escapeHtml(t)}</span>`).join('');

    const variantsHtml = (d.variants || []).map((v, idx) => `
      <div class="variant-card ${v.owned ? 'owned' : 'unowned'} ${idx === 0 ? 'selected' : ''}"
           data-variant-img="${escapeAttr(safeUrl(v.img_url))}" data-variant-label="${escapeHtml(tVariantTag(v.tag))}">
        <img src="${escapeAttr(safeUrl(v.img_url))}" alt="">
        <div class="variant-tag">${escapeHtml(tVariantTag(v.tag))}</div>
        <div class="variant-name" title="${escapeHtml(v.name)}">${escapeHtml(v.name)}</div>
        <span class="variant-state ${v.owned ? 'yes' : 'no'}">${v.owned ? t('common.owned') : t('common.unowned')}</span>
      </div>
    `).join('');

    const buildPalRow = (p, locked) => {
      const pid = Number(p.id);
      const isHl = isEditable && hlSet.has(pid);
      const cls = ['palette-row'];
      if (locked) cls.push('locked');
      if (isEditing) cls.push('is-pickable');
      if (isHl) cls.push('is-highlighted');
      return `
        <div class="${cls.join(' ')}" data-pal-id="${escapeHtml(p.id)}">
          <span class="palette-name" title="${escapeHtml(p.name)}">${locked ? '🔒 ' : ''}${escapeHtml(p.name)}${isHl ? `<span class="palette-hl-tag">${escapeHtml(t('wh.pal_selected'))}</span>` : ''}</span>
          <span class="palette-tier ${locked ? 'locked' : 'unlocked'}">${escapeHtml(p.tier_label)}</span>
          <div class="swatch-strip">
            ${p.colors.map((hex) => { const sh = safeHexColor(hex); return `<span class="swatch-chip" style="background:${sh};" title="${escapeAttr(sh)}"></span>`; }).join('')}
          </div>
        </div>
      `;
    };
    const unlockedHtml = (d.unlocked_palettes || []).map((p) => buildPalRow(p, false)).join('');
    const lockedHtml = (d.locked_palettes || []).map((p) => buildPalRow(p, true)).join('');
    const hasPalettes = (d.unlocked_palettes && d.unlocked_palettes.length) || (d.locked_palettes && d.locked_palettes.length);

    const pencilBtnHtml = isEditable
      ? `<button id="btn-detail-pencil" class="icon-pencil-btn sm${isEditing ? ' active' : ''}" type="button" title="${escapeHtml(isEditing ? t('detail.pencil_done') : (isWhCode ? t('detail.pencil_edit_code') : t('detail.pencil_edit_copy')))}">${PENCIL_SVG}</button>`
      : '';
    const subBtnHtml = (isWhCode && c.canSub && c.subItem)
      ? `<button id="btn-detail-open-sub" class="btn btn-secondary btn-sm" type="button">${escapeHtml(t(c.adoptedInfo ? 'wh.detail_change_sub' : 'wh.detail_open_sub'))}</button>`
      : '';
    const adoptedBannerHtml = (isWhCode && c.adoptedInfo)
      ? `<div class="detail-adopted-banner">
          <div><strong>${escapeHtml(t('detail.adopted_sub_banner'))}</strong> · ${escapeHtml(t('detail.orig_part_label', { name: c.origName || c.adoptedInfo.target_name || '' }))}</div>
          ${c.adoptedInfo.sub_dye_advice_text ? `<div class="detail-adopted-dye">${escapeHtml(t('wh.detail_dye_advice', { text: c.adoptedInfo.sub_dye_advice_text }))}</div>` : ''}
        </div>`
      : '';

    let editPanelHtml = '';
    let excludedCats = [];
    if (isEditing) {
      let pickerBlock = '';
      if (isWhCode) {
        const exInfo = computeExcludedCatsForSlot(c.slotKey);
        excludedCats = exInfo.excluded;
        const catOpts = PICKER_CATEGORIES.map((cat) => {
          const dis = cat !== '全部' && exInfo.reasons[cat];
          return `<option value="${escapeAttr(cat)}"${dis ? ' disabled' : ''}>${escapeHtml(tCat(cat))}${dis ? ` (${escapeHtml(exInfo.reasons[cat])})` : ''}</option>`;
        }).join('');
        pickerBlock = `
          <div class="detail-edit-title">${escapeHtml(t('detail.picker_replace_title'))}</div>
          <div class="picker-source-tabs">
            <button class="picker-source-tab active" type="button" data-picker-tab="catalog">${escapeHtml(t('detail.picker_tab_catalog'))}</button>
            <button class="picker-source-tab" type="button" data-picker-tab="snapshots">${escapeHtml(t('detail.picker_tab_snapshots'))}</button>
          </div>
          <div class="picker-controls">
            <input id="detail-picker-search" type="text" placeholder="${escapeHtml(t('wh.picker_search_ph'))}">
            <select id="detail-picker-cat">${catOpts}</select>
            <label id="detail-picker-owned-wrap" class="picker-owned-chk"><input id="detail-picker-owned" type="checkbox"> ${escapeHtml(t('detail.picker_owned_only'))}</label>
          </div>
          <div id="detail-picker-grid" class="picker-grid"></div>
        `;
      }
      const accBlock = d.is_accessory
        ? buildCustomParamsEditorHtml(c.customParams)
        : `<div class="source-empty">${escapeHtml(t('wh.non_acc_no_param'))}</div>`;
      const saveLabel = isWhCode ? t('wh.view_save_edits') : t('wh.save_as_copy');
      editPanelHtml = `
        <div id="detail-edit-panel" class="detail-edit-panel">
          ${pickerBlock}
          ${accBlock}
          <div class="detail-edit-actions">
            <button id="btn-detail-edit-cancel" class="btn btn-secondary btn-sm" type="button">${escapeHtml(t('common.cancel'))}</button>
            <button id="btn-detail-edit-save" class="btn btn-primary btn-sm" type="button">${saveLabel}</button>
          </div>
        </div>
      `;
    } else if (isEditable && c.customParams && d.is_accessory) {
      const sum = formatCustomParamsSummary(c.customParams);
      const rg = sum && sum.regions && sum.regions[0];
      if (rg) {
        editPanelHtml = `
          <div class="detail-section">
            <div class="detail-sec-head"><h3 class="detail-sec-title">${escapeHtml(t('detail.recorded_params'))}</h3></div>
            <div class="hover-param-card">
              <div class="hover-param-title"><span>${escapeHtml(rg.label)}</span><span>${rg.hidden ? t('common.hidden') : t('common.shown')}</span></div>
              <div class="hover-param-kv"><span>${escapeHtml(t('detail.param_scale_short'))}</span><span class="mono">${escapeHtml(rg.scale_text)}</span></div>
              <div class="hover-param-kv"><span>${escapeHtml(t('detail.param_translation_short'))}</span><span class="mono">${escapeHtml(rg.translation_text)}</span></div>
              <div class="hover-param-kv"><span>${escapeHtml(t('detail.param_rotation_short'))}</span><span class="mono">${escapeHtml(rg.rotation_text)}</span></div>
              ${rg.cloth_match === null ? '' : `<div class="hover-param-kv"><span>${escapeHtml(t('code_helper.auto_fit'))}</span><span>${escapeHtml(t(rg.cloth_match ? 'common.on' : 'common.off'))}</span></div>`}
            </div>
          </div>
        `;
      }
    }

    const titleDisplay = isPartState ? (d.display_name || d.name) : (d.display_name || d.name);
    const renAttr = isPartState
      ? `data-pstate-ren-id="${escapeHtml(c.stateId)}" data-pstate-ren-val="${escapeHtml(titleDisplay)}"`
      : `data-detail-ren-kind="cloth" data-detail-ren-id="${escapeHtml(d.id)}" data-detail-ren-val="${escapeHtml(d.custom_name || '')}"`;

    const hasMultiVariants = Array.isArray(d.variants) && d.variants.length > 1;
    const quickActionHtml = !isEditable
      ? `<div class="detail-quick-actions">
          <button id="btn-detail-quick-toggle" class="btn ${d.owned ? 'btn-danger-soft' : 'btn-primary'} btn-sm detail-quick-btn" type="button">
            ${escapeHtml(d.owned ? t('detail.quick_remove') : t('detail.quick_add'))}
          </button>
          ${hasMultiVariants ? `<button id="btn-detail-quick-forms" class="btn btn-secondary btn-xs detail-quick-forms-btn" type="button">${escapeHtml(t('detail.quick_edit_forms'))}</button>` : ''}
        </div>`
      : '';

    $('detail-body').innerHTML = `
      ${buildCompendiumBackBtnHtml()}
      <div class="detail-hero">
        <div id="detail-preview-box" class="detail-preview-box ${previewBoxClass}">
          ${isPartState ? '' : buildFavCornerBtn('cloth', d.id, d.favorited)}
          <img id="detail-preview-img" src="${escapeAttr(safeUrl(d.img_url))}" alt="">
        </div>
        <div class="detail-meta">
          <div class="detail-kicker">
            <span>${escapeHtml(d.rarity_str)}</span>
            <span>·</span>
            <span>${escapeHtml(d.category_label || tCat(d.category_name))}</span>
            <span>·</span>
            <span class="mono">ID ${escapeHtml(d.id)}</span>
          </div>
          <div class="detail-title-row">
            <h2 class="detail-title is-renamable" ${renAttr} title="${escapeHtml(t('rename.title_hint', { name: d.name }))}">${escapeHtml(titleDisplay)}</h2>
            ${pencilBtnHtml}
            ${subBtnHtml}
          </div>
          <div class="detail-suit">${escapeHtml(t('detail.suit_label', { name: d.suit_display }))}</div>
          <div class="detail-tags">${badgesHtml}${tagsHtml}</div>
        </div>
        ${quickActionHtml}
      </div>

      ${adoptedBannerHtml}
      ${editPanelHtml}

      ${d.variants && d.variants.length ? `
        <div class="detail-section">
          <div class="detail-sec-head">
            <h3 class="detail-sec-title">${escapeHtml(t('detail.variants_title'))}</h3>
            <span class="detail-sec-sub">${escapeHtml(t('detail.click_variant_hint'))}</span>
          </div>
          <div class="variant-strip">${variantsHtml}</div>
        </div>
      ` : ''}

      ${hasPalettes ? `
        <div class="detail-section">
          <div class="detail-sec-head">
            <h3 class="detail-sec-title">${escapeHtml(t('detail.palettes_title'))}</h3>
            <span class="detail-sec-sub mono">${isEditing ? escapeHtml(t('wh.click_pal_hint')) + ' ' : ''}${escapeHtml(t('common.unlocked_n', { u: d.unlocked_palettes.length, l: d.locked_palettes.length }))}</span>
          </div>
          <div class="palette-list">
            ${unlockedHtml}
            ${unlockedHtml && lockedHtml ? '<div class="palette-divider"></div>' : ''}
            ${lockedHtml}
          </div>
        </div>
      ` : ''}
      ${renderDetailSourcesSection(d.sources)}
    `;

    bindCompendiumBackBtn();
    bindDetailMetaActions();
    const quickToggleBtn = $('btn-detail-quick-toggle');
    if (quickToggleBtn && !isEditable) {
      quickToggleBtn.addEventListener('click', async (e) => {
        e.stopPropagation();
        quickToggleBtn.disabled = true;
        try {
          const sr = await api()?.save_manual_cloth_ownership({
            cloth_id: d.id,
            owned: !d.owned,
            glowed_up: false,
            evolution_stage: 0,
          });
          if (sr && sr.ok) {
            showToast(sr.message || t('common.saved'));
            if (sr.detail) {
              renderClothDetailSheet(sr.detail);
            } else {
              await openClothDetail(d.id, { preserveBack: true });
            }
            loadStats();
            if (typeof loadManualOverrides === 'function') loadManualOverrides();
            if (typeof loadCompendium === 'function' && state.nav === 'compendium') loadCompendium();
            if (typeof loadGallery === 'function' && state.nav === 'wardrobe') loadGallery(false);
          } else {
            showToast((sr && sr.error) || t('common.save_failed'));
            quickToggleBtn.disabled = false;
          }
        } catch (_err) {
          showToast(t('common.save_failed'));
          quickToggleBtn.disabled = false;
        }
      });
    }
    const quickFormsBtn = $('btn-detail-quick-forms');
    if (quickFormsBtn && !isEditable) {
      quickFormsBtn.addEventListener('click', (e) => {
        e.stopPropagation();
        openManualItemEditor('cloth', d.id);
      });
    }
    $('detail-body').querySelectorAll('[data-pstate-ren-id]').forEach((el) => {
      el.addEventListener('click', (e) => {
        e.stopPropagation();
        const sid = el.dataset.pstateRenId;
        const oldVal = el.dataset.pstateRenVal || el.textContent || '';
        startInlineRename(el, oldVal, {
          placeholder: t('wh.pstate_rename_prompt'),
          onSave: async (val) => {
            if (!val || val === oldVal) return;
            const res = await api()?.rename_warehouse_part_state(sid, val);
            if (res && res.ok) {
              showToast(t('wh.pstate_rename_ok'));
              openClothDetail(d.id, Object.assign({}, c, { startEditing: false }));
              loadWarehouse();
            }
          },
        });
      });
    });

    $('detail-body').querySelectorAll('.variant-card').forEach((card) => {
      card.addEventListener('click', () => {
        $('detail-body').querySelectorAll('.variant-card').forEach((x) => x.classList.remove('selected'));
        card.classList.add('selected');
        $('detail-preview-img').src = card.dataset.variantImg;
      });
    });

    const pencilBtn = $('btn-detail-pencil');
    if (pencilBtn && c) {
      pencilBtn.addEventListener('click', () => {
        c.editing = !c.editing;
        renderClothDetailSheet(c.clothDetail || d);
      });
    }
    const subBtn = $('btn-detail-open-sub');
    if (subBtn && c && c.subItem) {
      subBtn.addEventListener('click', () => {
        $('detail-overlay').classList.add('hidden');
        openSubstituteModal(c.subItem, 'wh');
      });
    }

    if (isEditing && c) {
      if (isWhCode) bindDetailPickerEvents(excludedCats);
      $('detail-body').querySelectorAll('.palette-row[data-pal-id]').forEach((row) => {
        row.addEventListener('click', () => {
          const pid = Number(row.dataset.palId);
          if (!Number.isFinite(pid)) return;
          const idx = c.highlightedPalettes.indexOf(pid);
          if (idx >= 0) c.highlightedPalettes.splice(idx, 1);
          else c.highlightedPalettes.push(pid);
          const selected = c.highlightedPalettes.includes(pid);
          row.classList.toggle('is-highlighted', selected);
          const nameEl = row.querySelector('.palette-name');
          const oldTag = nameEl && nameEl.querySelector('.palette-hl-tag');
          if (selected && nameEl && !oldTag) {
            nameEl.insertAdjacentHTML('beforeend', `<span class="palette-hl-tag">${escapeHtml(t('wh.pal_selected'))}</span>`);
          } else if (!selected && oldTag) {
            oldTag.remove();
          }
        });
      });
      const cancelBtn = $('btn-detail-edit-cancel');
      if (cancelBtn) {
        cancelBtn.addEventListener('click', () => {
          c.editing = false;
          renderClothDetailSheet(c.clothDetail || d);
        });
      }
      const saveBtn = $('btn-detail-edit-save');
      if (saveBtn) {
        saveBtn.addEventListener('click', async () => {
          const panel = $('detail-edit-panel');
          const cp = d.is_accessory ? readCustomParamsFromContainer(panel) : null;
          c.customParams = cp;
          if (isWhCode) {
            const ed = {
              highlighted_palettes: c.highlightedPalettes.slice(),
            };
            if (cp) ed.custom_params = cp;
            if (c.selectedClothId && (String(c.selectedClothId) !== String(c.origClothId || ''))) {
              ed.replaced_cloth_id = String(c.selectedClothId);
              ed._replaced_cat = c.selectedClothCat || d.category_name || '';
              ed._replaced_name = d.name || '';
              ed._replaced_thumb = d.img_url || '';
            }
            if (Object.keys(ed).length || (c.highlightedPalettes && c.highlightedPalettes.length)) {
              state.warehouse.viewEdits[c.slotKey] = ed;
            }
            const ok = await persistWarehouseOutfitEdits();
            if (ok) {
              showToast(t('wh.code_part_saved'));
              c.editing = false;
              refreshOutfitGridByScope('wh');
              renderClothDetailSheet(c.clothDetail || d);
            }
          } else {
            const res = await api()?.create_warehouse_part_state({
              cloth_id: String(d.id),
              base_display_name: c.baseDisplayName || d.display_name || d.name,
              highlighted_palettes: c.highlightedPalettes.slice(),
              custom_params: cp,
            });
            if (res && res.ok && res.item) {
              showToast(t('wh.pstate_saved', { name: res.item.display_name }));
              $('detail-overlay').classList.add('hidden');
              loadWarehouse();
            } else {
              showToast((res && res.error) || t('common.save_failed'));
            }
          }
        });
      }
    }
  }

  async function openUnmatchedDetail(uid) {
    const a = api();
    if (!a) return;
    const u = await a.get_unmatched_detail(uid);
    if (!u) return;
    const reason = String(u.reason || 'low_score');
    const cands = Array.isArray(u.candidates) && u.candidates.length
      ? u.candidates
      : (u.best_guess_base_id ? [{
        id: u.best_guess_id || u.best_guess_base_id,
        base_id: u.best_guess_base_id,
        name: u.best_guess_name || u.best_guess_base_id,
        category: u.best_guess_category || '',
        score: u.best_score || 0,
        thumb_url: u.guess_url || '',
        variant_tag: u.best_guess_is_glow_up ? '焕新' : (u.best_guess_evo_stage > 0 ? ('进化' + u.best_guess_evo_stage) : '原色'),
        is_glow_up: Boolean(u.best_guess_is_glow_up),
        evo_stage: Number(u.best_guess_evo_stage || 0),
        is_cross_category: false,
      }] : []);

    const detCatDisp = u.detected_category_label || (u.detected_category ? tCat(u.detected_category) : t('common.unknown'));
    const candCardsHtml = cands.length
      ? cands.map((c, idx) => {
        const cImg = c.img_url || c.thumb_url || '';
        const evoSt = Number(c.evolution_stage ?? c.evo_stage ?? 0);
        const vTag = c.variant_tag || (c.is_glow_up ? '焕新' : (evoSt > 0 ? ('进化' + evoSt) : '原色'));
        const cCatDisp = c.category_label || (c.category ? tCat(c.category) : '');
        return `
          <div class="um-cand-card ${idx === 0 ? 'is-top' : ''}">
            <div class="um-cand-head">
              <span class="um-cand-rank mono">#${idx + 1}</span>
              <span class="mono">${Number(c.score || 0).toFixed(3)}</span>
            </div>
            ${cImg ? `<img src="${escapeAttr(safeUrl(cImg))}" alt="">` : ''}
            <div class="um-cand-name" title="${escapeAttr(c.name || '')}">${escapeHtml(c.name || c.base_id || '')}</div>
            <div class="um-cand-meta">
              ${vTag ? `<span>${escapeHtml(tVariantTag(vTag))}</span>` : ''}
              ${cCatDisp ? `<span>${escapeHtml(cCatDisp)}</span>` : ''}
              ${c.is_cross_category ? `<span class="um-cand-cross-badge">${escapeHtml(t('unmatched.cross_cat_badge'))}</span>` : ''}
            </div>
            <button class="btn btn-primary btn-xs um-cand-pick-btn" type="button" data-cloth-cand-idx="${idx}">${escapeHtml(t('unmatched.pick_this'))}</button>
          </div>
        `;
      }).join('')
      : `<div class="um-empty">${escapeHtml(t('unmatched.no_guess'))}</div>`;

    $('detail-body').innerHTML = `
      <div class="detail-hero">
        <div class="detail-meta">
          <div class="detail-kicker">${escapeHtml(t('detail.unmatched_cloth_kicker', { id: u.id }))}</div>
          <h2 class="detail-title">${escapeHtml(t('detail.source_cat_label', { cat: detCatDisp }))}</h2>
          <div class="detail-suit">${escapeHtml(u.source_folder || '')} / ${escapeHtml(u.source_page || '')}</div>
        </div>
      </div>
      <div class="um-reason-banner reason-${escapeAttr(reason)}">${escapeHtml(tUnmatchedReasonDesc(reason))}</div>
      <div class="unmatched-compare">
        <div class="unmatched-box">
          <div class="detail-sec-title">${escapeHtml(t('detail.unmatched_orig'))}</div>
          <img src="${escapeAttr(safeUrl(u.crop_url))}" alt="">
        </div>
        <div class="unmatched-box">
          <div class="detail-sec-title">${escapeHtml(t('detail.unmatched_guess'))}</div>
          ${u.guess_url ? `<img src="${escapeAttr(safeUrl(u.guess_url))}" alt="">` : ''}
          <div class="cloth-name">${escapeHtml(u.best_guess_name || t('unmatched.no_guess'))}</div>
          <div class="cloth-meta mono">${escapeHtml(t('unmatched.best_score', { score: (u.best_score || 0).toFixed(3) }))}</div>
        </div>
      </div>
      <div class="um-candidates-section">
        <div class="detail-sec-title">${escapeHtml(t('unmatched.candidates_title'))}</div>
        <div class="um-candidates-grid">${candCardsHtml}</div>
      </div>
      <div class="unmatched-repair-actions">
        <button id="btn-um-toggle-pick" class="btn btn-secondary btn-sm" type="button">${escapeHtml(t('detail.manual_assign'))}</button>
        <button id="btn-um-ignore" class="btn btn-danger-soft btn-sm" type="button">${escapeHtml(t('detail.ignore_remove'))}</button>
      </div>
      <div id="um-picker-panel" class="unmatched-picker-panel hidden">
        <div class="um-picker-filters">
          <select id="um-cat-sel" class="um-select"></select>
          <input id="um-search" class="um-input" type="text" placeholder="${escapeHtml(t('unmatched.search_cloth_ph'))}">
          <button id="btn-um-search" class="btn btn-secondary btn-xs" type="button">${escapeHtml(t('common.search'))}</button>
        </div>
        <div id="um-tag-chips" class="manual-chips-wrap manual-chips-scroll um-tag-row"></div>
        <div id="um-results" class="um-picker-grid"></div>
        <div id="um-selected-bar" class="um-selected-bar hidden"></div>
      </div>
    `;
    $('detail-overlay').classList.remove('hidden');

    const finishRefresh = async (msg) => {
      showToast(msg || t('common.op_done'));
      $('detail-overlay').classList.add('hidden');
      await loadStats();
      if (typeof loadManualOverrides === 'function') loadManualOverrides();
      loadGallery();
    };

    $('detail-body').querySelectorAll('[data-cloth-cand-idx]').forEach((btn) => {
      btn.addEventListener('click', async () => {
        const cand = cands[Number(btn.dataset.clothCandIdx)];
        if (!cand || !cand.base_id) return;
        const ok = await confirmWithAccountPref(
          'unmatched_remove_ack',
          t('unmatched.rm_title'),
          t('unmatched.rm_cloth_assign', { name: cand.name || cand.base_id })
        );
        if (!ok) return;
        const res = await a.resolve_unmatched_cloth({
          uid: u.id,
          action: 'assign',
          cloth_id: cand.base_id,
          glowed_up: Boolean(cand.is_glow_up),
          evolution_stage: Number(cand.evolution_stage ?? cand.evo_stage ?? 0),
        });
        if (res && res.ok) await finishRefresh(res.message);
        else showToast((res && res.error) || t('common.op_fail'));
      });
    });

    $('btn-um-ignore').addEventListener('click', async () => {
      const ok = await confirmWithAccountPref(
        'unmatched_remove_ack',
        t('unmatched.rm_title'),
        t('unmatched.rm_cloth_ignore')
      );
      if (!ok) return;
      const res = await a.resolve_unmatched_cloth({ uid: u.id, action: 'ignore' });
      if (res && res.ok) await finishRefresh(res.message);
      else showToast((res && res.error) || t('common.op_fail'));
    });

    const selectedTags = new Set();
    let pickedItem = null;

    const runSearch = async () => {
      const cat = $('um-cat-sel').value;
      const kw = $('um-search').value.trim();
      const res = await a.search_manual_catalog({
        scope: 'clothes',
        categories: cat ? [cat] : [],
        tag_ids: Array.from(selectedTags),
        search: kw,
        page: 1,
        page_size: 24,
      });
      const box = $('um-results');
      if (!res || !res.ok || !res.items.length) {
        box.innerHTML = `<div class="um-empty">${escapeHtml(t('unmatched.not_found_cloth'))}</div>`;
        return;
      }
      box.innerHTML = res.items.map((it) => `
        <button type="button" class="um-pick-card ${pickedItem && pickedItem.id === it.id ? 'is-selected' : ''}" data-cid="${escapeHtml(it.id)}">
          <img src="${escapeAttr(safeUrl(it.thumb_url))}" alt="">
          <span class="um-pick-name">${escapeHtml(it.name)}</span>
          <span class="um-pick-cat">${escapeHtml(tCat(it.category_name))}</span>
        </button>
      `).join('');
      const byId = Object.fromEntries(res.items.map((x) => [x.id, x]));
      box.querySelectorAll('.um-pick-card').forEach((btn) => {
        btn.addEventListener('click', () => {
          pickedItem = byId[btn.dataset.cid];
          box.querySelectorAll('.um-pick-card').forEach((b) => b.classList.toggle('is-selected', b === btn));
          const bar = $('um-selected-bar');
          bar.classList.remove('hidden');
          const evoChecks = [];
          for (let st = 1; st <= (pickedItem.max_evo || 0); st += 1) {
            evoChecks.push(`<label class="um-var-chk"><input type="checkbox" data-var-chk="evo_${st}" data-stage="${st}"><span>${escapeHtml(tVariantTag('进化' + st))}</span></label>`);
          }
          bar.innerHTML = `
            <div class="um-sel-info">
              <span>${escapeHtml(t('common.selected_prefix'))}<b>${escapeHtml(pickedItem.name)}</b></span>
              <div class="um-var-row">
                <label class="um-var-chk"><input type="checkbox" data-var-chk="base" checked><span>${escapeHtml(t('variant.base'))}</span></label>
                ${pickedItem.has_glow_up ? `<label class="um-var-chk"><input type="checkbox" data-var-chk="glow"><span>${escapeHtml(t('variant.glow'))}</span></label>` : ''}
                ${evoChecks.join('')}
              </div>
            </div>
            <button id="btn-um-confirm-pick" class="btn btn-primary btn-xs" type="button">${escapeHtml(t('detail.confirm_manual_assign'))}</button>
          `;
          const getVals = _bindClothVariantChecks(bar);
          $('btn-um-confirm-pick').addEventListener('click', async () => {
            const v = getVals();
            if (!v.owned) {
              showToast(t('unmatched.need_base'));
              return;
            }
            const ok = await confirmWithAccountPref(
              'unmatched_remove_ack',
              t('unmatched.rm_title'),
              t('unmatched.rm_cloth_assign', { name: pickedItem.name })
            );
            if (!ok) return;
            const sr = await a.resolve_unmatched_cloth({
              uid: u.id,
              action: 'assign',
              cloth_id: pickedItem.id,
              glowed_up: v.glowed_up,
              evolution_stage: v.evolution_stage,
            });
            if (sr && sr.ok) await finishRefresh(sr.message);
            else showToast((sr && sr.error) || t('common.op_fail'));
          });
        });
      });
    };

    const renderManualTagChips = (meta) => {
      const tagWrap = $('um-tag-chips');
      if (!tagWrap) return;
      tagWrap.innerHTML = (meta.tags || []).map((tag) =>
        `<button type="button" class="manual-chip ${selectedTags.has(Number(tag.id)) ? 'active' : ''}" data-tid="${escapeAttr(tag.id)}">${escapeHtml(tag.name)}</button>`
      ).join('');
      tagWrap.querySelectorAll('.manual-chip').forEach((ch) => {
        ch.addEventListener('click', () => {
          const tid = Number(ch.dataset.tid);
          if (selectedTags.has(tid)) selectedTags.delete(tid); else selectedTags.add(tid);
          renderManualTagChips(meta);
          runSearch();
        });
      });
    };
    _refreshOpenManualPicker = async () => {
      const panel = $('um-picker-panel');
      if (!panel || panel.classList.contains('hidden')) return;
      const meta = await getManualMeta();
      renderManualTagChips(meta);
      await runSearch();
    };

    $('btn-um-toggle-pick').addEventListener('click', async () => {
      const panel = $('um-picker-panel');
      panel.classList.toggle('hidden');
      if (!panel.classList.contains('hidden')) {
        const meta = await getManualMeta();
        const sel = $('um-cat-sel');
        const prevCat = sel.value;
        sel.innerHTML = `<option value="">${escapeHtml(t('unmatched.all_cloth_cats'))}</option>` +
          (meta.cloth_categories || []).map((c) => `<option value="${escapeAttr(c)}">${escapeHtml(tCat(c))}</option>`).join('');
        if (prevCat && (meta.cloth_categories || []).includes(prevCat)) {
          sel.value = prevCat;
        } else if (u.detected_category && (meta.cloth_categories || []).includes(u.detected_category)) {
          sel.value = u.detected_category;
        }
        renderManualTagChips(meta);
        runSearch();
      }
    });
    $('btn-um-search').addEventListener('click', runSearch);
    $('um-cat-sel').addEventListener('change', runSearch);
    $('um-search').addEventListener('keydown', (e) => { if (e.key === 'Enter') runSearch(); });
  }

  const ASSET_TOKEN = (() => {
    try { return new URLSearchParams(window.location.search).get('token') || ''; } catch (_e) { return ''; }
  })();

  function escapeHtml(s) {
    return String(s == null ? '' : s)
      .replace(/&/g, '&amp;')
      .replace(/</g, '&lt;')
      .replace(/>/g, '&gt;')
      .replace(/"/g, '&quot;');
  }

  function escapeAttr(s) {
    return escapeHtml(s).replace(/'/g, '&#39;');
  }

  function safeHexColor(c, fallback = '#d8c8d4') {
    const v = String(c == null ? '' : c).trim();
    return /^#[0-9a-fA-F]{6}$/.test(v) ? v : fallback;
  }

  function safeUrl(u) {
    const raw = String(u == null ? '' : u).trim();
    if (!raw) return '';
    if (/[\x00-\x1f\x7f"'<>\\]/.test(raw)) return '';
    const low = raw.toLowerCase();
    if (low.startsWith('javascript:') || low.startsWith('vbscript:') || low.startsWith('data:text/html')) return '';
    if (raw.startsWith('//')) return '';
    if (raw.startsWith('/')) {
      if (ASSET_TOKEN && !/[?&]token=/.test(raw)) {
        return raw + (raw.includes('?') ? '&' : '?') + 'token=' + encodeURIComponent(ASSET_TOKEN);
      }
      return raw;
    }
    if (low.startsWith('data:image/') || low.startsWith('blob:')) return raw;
    if (low.startsWith('https://') || low.startsWith('http://')) return raw;
    return '';
  }

  function safeCssUrl(u) {
    const s = safeUrl(u);
    if (!s) return '';
    return s.replace(/["'()\\]/g, (ch) => ({ '"': '%22', "'": '%27', '(': '%28', ')': '%29', '\\': '%5C' }[ch] || ''));
  }

  document.addEventListener('error', (e) => {
    const img = e.target;
    if (!img || img.tagName !== 'IMG' || !img.dataset || !img.dataset.fb) return;
    const fb = safeUrl(img.dataset.fb);
    img.dataset.fb = '';
    if (img.dataset.fbMode === 'gallery') {
      img.classList.remove('is-onbody-thumb');
    } else if (img.dataset.fbMode === 'contain') {
      img.style.objectFit = 'contain';
    }
    if (fb) img.src = fb;
  }, true);

  async function copyText(text, okMsg) {
    const val = String(text || '');
    if (!val) return;
    let copied = false;
    if (navigator.clipboard && navigator.clipboard.writeText) {
      try {
        await navigator.clipboard.writeText(val);
        copied = true;
      } catch (_e) {
        copied = false;
      }
    }
    if (!copied) {
      const ta = document.createElement('textarea');
      ta.value = val;
      ta.style.position = 'fixed';
      ta.style.left = '-9999px';
      document.body.appendChild(ta);
      ta.select();
      try {
        copied = document.execCommand('copy');
      } catch (_e) {
        copied = false;
      }
      document.body.removeChild(ta);
    }
    showToast(copied ? (okMsg || t('ctx.copied_val', { val })) : t('ctx.copy_fail_manual', { val }));
  }

  // ==================== 页面 2.7：搭配码辅助 ====================
  function extractShareCodeLocal(rawText) {
    const text = String(rawText || '').replace(/\uFF03/g, '#').trim();
    if (!text) return '';
    const urlMatches = text.match(/https?:\/\/[^\s<>"]+/g) || [];
    for (const u of urlMatches) {
      try {
        const parsed = new URL(u);
        const qc = (parsed.searchParams.get('code') || '').trim();
        if (/^[A-Za-z0-9]{11}#$/.test(qc)) return qc;
        if (/^[A-Za-z0-9]{11}$/.test(qc)) return `${qc}#`;
      } catch (_e) {
        // ignore invalid url
      }
    }
    const m = text.match(/[A-Za-z0-9]{11}#/);
    if (m) return m[0];
    const compact = text.replace(/\s+/g, '');
    if (/^[A-Za-z0-9]{11}$/.test(compact)) return `${compact}#`;
    return '';
  }

  function syncSaveCodeButton() {
    const btn = $('btn-save-code');
    if (!btn) return;
    const ch = state.codeHelper;
    const inputCode = extractShareCodeLocal($('code-helper-input')?.value || '');
    const ready = !!(
      ch.analysis &&
      ch.analysis.ok &&
      !ch.loading &&
      ch.currentCode &&
      inputCode === ch.currentCode
    );
    btn.disabled = !ready;
    if (!ready) {
      btn.textContent = t('code_helper.save_to_wh');
    } else if (ch.analysis.saved_in_warehouse) {
      btn.textContent = t('code_helper.saved_update');
    } else {
      btn.textContent = t('code_helper.save_to_wh');
    }
  }

  function setCodeStatus(html, isError) {
    const el = $('code-helper-status');
    if (!el) return;
    el.classList.toggle('is-error', !!isError);
    el.classList.toggle('hidden', !html);
    el.innerHTML = html || '';
  }

  function setCodeLoading(isLoading) {
    const bar = $('code-loading-bar');
    if (bar) bar.classList.toggle('hidden', !isLoading);
    syncCodeGateUi();
  }

  function setRoLoading(isLoading) {
    const bar = $('ro-loading-bar');
    if (bar) bar.classList.toggle('hidden', !isLoading);
    syncRoGateUi();
  }

  function setRoStatus(html, isError) {
    const el = $('ro-status');
    if (!el) return;
    el.classList.toggle('is-error', !!isError);
    el.classList.toggle('hidden', !html);
    el.innerHTML = html || '';
  }

  const CLOUD_COOLDOWN_SEC = 3.1;

  function _remainingCloudCooldownSec() {
    const until = Number(state.cloudCooldownUntil || 0);
    if (!until) return 0;
    const diff = until - Date.now();
    return diff > 0 ? Math.max(1, Math.ceil((diff - 100) / 1000)) : 0;
  }

  function _startCloudCooldown(seconds, fromServerError) {
    const baseSec = Number(seconds);
    const lockSec = Number.isFinite(baseSec) && baseSec > 0
      ? Math.max(CLOUD_COOLDOWN_SEC, baseSec > CLOUD_COOLDOWN_SEC ? baseSec + 0.1 : CLOUD_COOLDOWN_SEC)
      : CLOUD_COOLDOWN_SEC;
    const nextUntil = Date.now() + Math.round(lockSec * 1000);
    state.cloudCooldownUntil = Math.max(Number(state.cloudCooldownUntil || 0), nextUntil);
    state.cloudCooldownFromError = !!(fromServerError || (state.cloudCooldownFromError && _remainingCloudCooldownSec() > 0));
    if (state.cloudCooldownTimer) {
      clearInterval(state.cloudCooldownTimer);
      state.cloudCooldownTimer = null;
    }
    syncCodeGateUi();
    syncRoGateUi();
    state.cloudCooldownTimer = setInterval(() => {
      if (_remainingCloudCooldownSec() <= 0) {
        clearInterval(state.cloudCooldownTimer);
        state.cloudCooldownTimer = null;
        state.cloudCooldownUntil = 0;
        state.cloudCooldownFromError = false;
      }
      syncCodeGateUi();
      syncRoGateUi();
    }, 200);
  }

  async function ensureWardrobeCloudConsent() {
    if (state.settings.cloud_wardrobe_consent_accepted) return true;
    if (typeof window.__nikki_confirm !== 'function') return false;
    const ok = await window.__nikki_confirm(
      t('cloud.consent_title'),
      `<div class="cloud-consent-body">${escapeHtml(t('cloud.consent_body'))}</div>`,
      t('cloud.consent_accept')
    );
    if (!ok) return false;
    const a = api();
    if (a && typeof a.save_app_settings === 'function') {
      try {
        const cfg = await a.save_app_settings({ cloud_wardrobe_consent_accepted: true });
        if (cfg) applyAppSettings(cfg);
      } catch (_e) {
        state.settings.cloud_wardrobe_consent_accepted = true;
      }
    } else {
      state.settings.cloud_wardrobe_consent_accepted = true;
    }
    return true;
  }

  function syncCodeGateUi() {
    const ch = state.codeHelper;
    const btn = $('btn-parse-code');
    const hint = $('code-gate-hint');
    const hintText = $('code-gate-hint-text');
    const gotoBtn = $('btn-code-goto-settings');
    const descEl = $('code-scope-desc');
    document.querySelectorAll('#code-scope-seg [data-code-scope]').forEach((b) => {
      b.classList.toggle('active', b.dataset.codeScope === ch.scope);
    });
    if (descEl) {
      descEl.textContent = ch.scope === 'wardrobe' ? t('cloud.alt_wardrobe_desc') : t('cloud.alt_total_desc');
    }
    if (!btn) return;
    const raw = String($('code-helper-input')?.value || '').trim();
    const hasCode = !!extractShareCodeLocal(raw);
    const cd = _remainingCloudCooldownSec();
    const cdErr = cd > 0 && !!state.cloudCooldownFromError;
    const uploadOff = ch.scope === 'wardrobe' && !state.settings.cloud_wardrobe_upload_enabled;
    const noWardrobe = ch.scope === 'wardrobe' && (!state.hasAccounts || Number(state.wardrobeBaseCount || 0) <= 0);

    let msg = '';
    let showGoto = false;
    let disabled = false;

    if (ch.loading) {
      disabled = true;
      btn.textContent = t('cloud.alt_loading_btn');
    } else if (cd > 0) {
      disabled = true;
      btn.textContent = t('cloud.retry_countdown', { s: cd });
      if (cdErr) msg = t('cloud.wait_retry_hint', { s: cd });
    } else {
      btn.textContent = t('cloud.alt_find_btn');
      if (uploadOff) {
        disabled = true;
        msg = t('cloud.err_upload_disabled');
        showGoto = true;
      } else if (ch.scope === 'wardrobe') {
        if (!hasCode && noWardrobe) {
          disabled = true;
          msg = t('cloud.alt_need_both');
        } else if (!hasCode) {
          disabled = true;
          msg = t('cloud.alt_need_code');
        } else if (noWardrobe) {
          disabled = true;
          msg = t('cloud.alt_need_wardrobe');
        }
      } else if (!hasCode) {
        disabled = true;
        msg = t('cloud.alt_need_code');
      }
    }
    btn.disabled = disabled;
    btn.classList.toggle('is-cooldown', !ch.loading && cd > 0);
    if (hint && hintText) {
      hint.classList.toggle('hidden', !msg);
      hint.classList.toggle('is-warn', uploadOff || noWardrobe || cdErr);
      hintText.textContent = msg;
    }
    if (gotoBtn) gotoBtn.classList.toggle('hidden', !showGoto);
    syncSaveCodeButton();
  }

  function syncRoGateUi() {
    const ro = state.randomOutfit;
    const genBtn = $('btn-ro-generate');
    const rerollBtn = $('btn-ro-reroll');
    const saveBtn = $('btn-ro-save');
    const hint = $('ro-gate-hint');
    const hintText = $('ro-gate-hint-text');
    const gotoBtn = $('btn-ro-goto-settings');
    const descEl = $('ro-scope-desc');
    document.querySelectorAll('#ro-scope-seg [data-ro-scope]').forEach((b) => {
      b.classList.toggle('active', b.dataset.roScope === ro.scope);
    });
    if (descEl) {
      descEl.textContent = ro.scope === 'wardrobe' ? t('ro.wardrobe_desc') : t('ro.total_desc');
    }
    const promptVal = String($('ro-prompt-input')?.value || '').trim();
    const charEl = $('ro-char-count');
    if (charEl) charEl.textContent = `${String($('ro-prompt-input')?.value || '').length} / 200`;

    const cd = _remainingCloudCooldownSec();
    const cdErr = cd > 0 && !!state.cloudCooldownFromError;
    const uploadOff = ro.scope === 'wardrobe' && !state.settings.cloud_wardrobe_upload_enabled;
    const noWardrobe = ro.scope === 'wardrobe' && (!state.hasAccounts || Number(state.wardrobeBaseCount || 0) <= 0);
    const hasPrompt = promptVal.length > 0 && promptVal.length <= 200;

    let msg = '';
    let showGoto = false;
    let disabled = false;

    if (ro.loading) {
      disabled = true;
      if (genBtn) genBtn.textContent = t('ro.loading_btn');
      if (rerollBtn) rerollBtn.textContent = t('ro.reroll_btn');
    } else if (cd > 0) {
      disabled = true;
      const cdLabel = t('cloud.retry_countdown', { s: cd });
      if (genBtn) genBtn.textContent = cdLabel;
      if (rerollBtn) rerollBtn.textContent = (ro.data && ro.data.ok) ? cdLabel : t('ro.reroll_btn');
      if (cdErr) msg = t('cloud.wait_retry_hint', { s: cd });
    } else {
      if (genBtn) genBtn.textContent = t('ro.generate_btn');
      if (rerollBtn) rerollBtn.textContent = t('ro.reroll_btn');
      if (uploadOff) {
        disabled = true;
        msg = t('cloud.err_upload_disabled');
        showGoto = true;
      } else if (ro.scope === 'wardrobe') {
        if (!hasPrompt && noWardrobe) {
          disabled = true;
          msg = t('ro.need_both');
        } else if (!hasPrompt) {
          disabled = true;
          msg = t('ro.need_prompt');
        } else if (noWardrobe) {
          disabled = true;
          msg = t('ro.need_wardrobe');
        }
      } else if (!hasPrompt) {
        disabled = true;
        msg = t('ro.need_prompt');
      }
    }
    if (genBtn) {
      genBtn.disabled = disabled;
      genBtn.classList.toggle('is-cooldown', !ro.loading && cd > 0);
    }
    if (rerollBtn) {
      rerollBtn.disabled = disabled || !ro.data || !ro.data.ok;
      rerollBtn.classList.toggle('is-cooldown', !ro.loading && cd > 0);
    }
    if (saveBtn) {
      const hasItems = !!(ro.data && ro.data.ok && ((ro.data.outfit || []).length || (ro.data.total_fillers || []).length));
      saveBtn.disabled = ro.loading || !hasItems;
    }
    if (hint && hintText) {
      hint.classList.toggle('hidden', !msg);
      hint.classList.toggle('is-warn', uploadOff || noWardrobe || cdErr);
      hintText.textContent = msg;
    }
    if (gotoBtn) gotoBtn.classList.toggle('hidden', !showGoto);
  }

  function renderCodeHelperEmpty(msg) {
    const body = $('code-result-body');
    if (body) {
      body.innerHTML = `
        <div class="code-empty-hint">
          <span class="title-star">✦</span>
          <p>${escapeHtml(msg || t('cloud.alt_empty_state'))}</p>
        </div>
      `;
    }
    if ($('match-cnt-owned')) $('match-cnt-owned').textContent = '0';
    if ($('match-cnt-red')) $('match-cnt-red').textContent = '0';
    if ($('match-cnt-unknown')) $('match-cnt-unknown').textContent = '0';
    const warnBox = $('code-warnings-box');
    if (warnBox) {
      warnBox.innerHTML = '';
      warnBox.classList.add('hidden');
    }
  }

  function _resolveCloudCardImg(it) {
    const iid = String((it && it.id) || '').trim();
    const fallback = String((it && it.thumb_url) || '');
    return resolveDisplayImg(iid, fallback, false);
  }

  function _formatCloudPartsBadges(parts) {
    if (!parts || typeof parts !== 'object') return '';
    const map = [
      ['tag', 'cloud.part_tag'],
      ['coord', 'cloud.part_coord'],
      ['official_tags', 'cloud.part_official'],
      ['rarity', 'cloud.part_rarity'],
    ];
    const chips = [];
    map.forEach(([k, i18nKey]) => {
      if (parts[k] === undefined || parts[k] === null) return;
      const pct = Math.round(Number(parts[k]) * 100);
      if (Number.isFinite(pct)) {
        chips.push(`<span class="cloud-part-chip mono">${escapeHtml(t(i18nKey))} ${pct}%</span>`);
      }
    });
    return chips.join('');
  }

  function buildCloudAltItemsHtml(res, adoptions, scope) {
    const items = (res && Array.isArray(res.items)) ? res.items : [];
    if (!items.length) return '';
    let crossBannerHtml = '';
    if (res && res.is_cross_region) {
      const cSrv = String(res.code_server || 'cn').toLowerCase();
      const aReg = String(res.account_region || 'cn').toLowerCase();
      const msg = t('code.cross_region_banner', {
        codeRegion: t(`region.${cSrv}`),
        accRegion: t(`region.${aReg}`),
      });
      crossBannerHtml = `<div class="cross-region-banner"><span class="title-star">✦</span><span>${escapeHtml(msg)}</span></div>`;
    }
    const adoptMap = adoptions || {};
    return crossBannerHtml + `<div class="cloud-alt-list">${items.map((it) => {
      const iid = String(it.id || '');
      const status = String(it.status || 'unknown');
      const isUnknown = status === 'unknown';
      const isOwned = status === 'owned';
      const isMissing = status === 'missing';
      const isTotal = status === 'total';
      const badgeKey = isOwned ? 'cloud.status_owned' : (isMissing ? 'cloud.status_missing' : (isTotal ? 'cloud.status_total' : 'cloud.status_unknown'));
      const cardCls = isMissing ? 'is-missing' : (isOwned ? 'is-owned' : (isUnknown ? 'is-unknown' : 'is-total'));
      const imgInfo = !isUnknown ? _resolveCloudCardImg(it) : { src: '' };
      const thumbHtml = !isUnknown && imgInfo.src
        ? `<img ${buildImgAttrs(imgInfo, 'cloud-item-thumb')} loading="lazy" alt="">`
        : '<div class="cloud-item-thumb tile-thumb-fallback">?</div>';
      const nameTxt = isUnknown ? (it.name || iid || t('common.unknown')) : (it.name || iid);
      const metaParts = [];
      if (it.cat_label || it.cat) metaParts.push(escapeHtml(it.cat_label || it.cat));
      if (it.rarity_label || it.rarity) metaParts.push(escapeHtml(it.rarity_label || String(it.rarity)));
      if (it.style_label || it.style) metaParts.push(escapeHtml(it.style_label || it.style));
      if (it.suit_label || it.suit) metaParts.push(escapeHtml(it.suit_label || it.suit));

      const alts = Array.isArray(it.alternatives) ? it.alternatives : [];
      const adopted = adoptMap[`c_${iid}`] || adoptMap[iid] || null;
      let altsHtml = '';
      if (isUnknown) {
        altsHtml = `<div class="cloud-alt-note">${escapeHtml(it.note || t('cloud.unknown_note'))}</div>`;
      } else if (isOwned) {
        altsHtml = '';
      } else if (alts.length) {
        altsHtml = `<div class="cloud-alt-subgrid">${alts.map((alt) => {
          const aid = String(alt.id || '');
          const aImg = _resolveCloudCardImg(alt);
          const aThumb = aImg.src
            ? `<img ${buildImgAttrs(aImg, 'cloud-sub-thumb')} loading="lazy" alt="">`
            : '<div class="cloud-sub-thumb tile-thumb-fallback">?</div>';
          const scorePct = Math.round(Number(alt.score || 0) * 100);
          const aMeta = [];
          if (alt.rarity_label || alt.rarity) aMeta.push(escapeHtml(alt.rarity_label || String(alt.rarity)));
          if (alt.style_label || alt.style) aMeta.push(escapeHtml(alt.style_label || alt.style));
          if (alt.suit_label || alt.suit) aMeta.push(escapeHtml(alt.suit_label || alt.suit));
          const isAd = !!(adopted && String(adopted.sub_base_id || adopted.sub_id) === aid);
          const adoptBtn = scope === 'helper'
            ? `<button class="sub-adopt-btn${isAd ? ' is-adopted' : ''}" type="button" data-cloud-adopt-target="${escapeAttr(iid)}" data-cloud-adopt-sub="${escapeAttr(aid)}" data-cloud-adopt-name="${escapeAttr(alt.name || aid)}" data-cloud-adopt-target-name="${escapeAttr(nameTxt)}" data-cloud-adopt-thumb="${escapeAttr(alt.thumb_url || '')}" data-cloud-adopt-score="${scorePct}">${escapeHtml(isAd ? t('sub.adopted') : t('sub.adopt'))}</button>`
            : '';
          return `
            <div class="cloud-sub-card${isAd ? ' is-adopted' : ''}" data-open-cloth-id="${escapeAttr(aid)}">
              ${aThumb}
              <div class="cloud-sub-info">
                <div class="cloud-sub-name-row">
                  <span class="cloud-sub-name">${escapeHtml(alt.name || aid)}</span>
                  <span class="cloud-sub-score mono">${scorePct}%</span>
                </div>
                ${aMeta.length ? `<div class="cloud-sub-meta">${aMeta.join(' · ')}</div>` : ''}
                <div class="cloud-part-row">${_formatCloudPartsBadges(alt.parts)}</div>
              </div>
              <div class="cloud-sub-actions">${adoptBtn}</div>
            </div>
          `;
        }).join('')}</div>`;
      } else {
        altsHtml = `<div class="cloud-alt-note">${escapeHtml(it.note || t('cloud.no_alt_in_wardrobe'))}</div>`;
      }

      return `
        <article class="cloud-item-card ${cardCls}">
          <div class="cloud-item-head">
            <div class="cloud-item-main" ${!isUnknown && iid ? `data-open-cloth-id="${escapeAttr(iid)}"` : ''}>
              ${thumbHtml}
              <div class="cloud-item-meta-wrap">
                <div class="cloud-item-name-row">
                  <span class="cloud-item-name">${escapeHtml(nameTxt)}</span>
                  <span class="cloud-status-badge ${cardCls}">${escapeHtml(t(badgeKey))}</span>
                  ${adopted ? `<span class="cloud-status-badge is-adopted-pill">${escapeHtml(t('code.adopted_tag'))}</span>` : ''}
                </div>
                ${metaParts.length ? `<div class="cloud-item-meta">${metaParts.join(' · ')}</div>` : ''}
              </div>
            </div>
          </div>
          ${altsHtml}
        </article>
      `;
    }).join('')}</div>`;
  }

  function renderCodeHelperResult(res) {
    const body = $('code-result-body');
    if (!body) return;
    const sum = (res && res.summary) || {};
    const items = (res && Array.isArray(res.items)) ? res.items : [];
    const ownedCnt = sum.owned !== undefined ? sum.owned : items.filter((x) => x.status === 'owned').length;
    const missCnt = sum.missing !== undefined ? sum.missing : items.filter((x) => x.status === 'missing').length;
    const unkCnt = sum.unknown !== undefined ? sum.unknown : items.filter((x) => x.status === 'unknown').length;
    if ($('match-cnt-owned')) $('match-cnt-owned').textContent = String(ownedCnt || 0);
    if ($('match-cnt-red')) $('match-cnt-red').textContent = String(missCnt || 0);
    if ($('match-cnt-unknown')) $('match-cnt-unknown').textContent = String(unkCnt || 0);

    const warnBox = $('code-warnings-box');
    const warnings = (res && Array.isArray(res.warnings)) ? res.warnings : [];
    if (warnBox) {
      if (warnings.length) {
        warnBox.innerHTML = warnings.map((w) => `<div class="cloud-warning-line">• ${escapeHtml(w)}</div>`).join('');
        warnBox.classList.remove('hidden');
      } else {
        warnBox.innerHTML = '';
        warnBox.classList.add('hidden');
      }
    }

    if (!items.length) {
      renderCodeHelperEmpty(t('code_helper.no_parts'));
      return;
    }
    body.innerHTML = buildCloudAltItemsHtml(res, state.codeHelper.adoptions || {}, 'helper');
    syncCustomSaveButtons();
  }

  async function requestCloudAlternatives(rawText) {
    const a = api();
    const ch = state.codeHelper;
    if (!a || typeof a.cloud_find_alternatives !== 'function') {
      setCodeStatus(escapeHtml(t('code_helper.api_not_ready')), true);
      return;
    }
    const code = extractShareCodeLocal(rawText);
    if (!code) {
      setCodeStatus(escapeHtml(t('code_helper.no_valid_code')), true);
      syncCodeGateUi();
      return;
    }
    if (ch.scope === 'wardrobe') {
      if (!state.settings.cloud_wardrobe_upload_enabled) {
        syncCodeGateUi();
        return;
      }
      const agreed = await ensureWardrobeCloudConsent();
      if (!agreed) return;
    }

    const seq = ++ch.seq;
    ch.loading = true;
    ch.currentCode = code;
    ch.adoptions = {};
    syncCustomSaveButtons();
    setCodeStatus(escapeHtml(t('cloud.waiting_status')), false);
    setCodeLoading(true);

    try {
      const res = await a.cloud_find_alternatives({
        scope: ch.scope,
        raw_text: rawText,
        top_n: Math.max(1, Math.min(36, Number(state.settings.substitute_count) || 10)),
      });
      if (seq !== ch.seq) return;
      ch.loading = false;
      setCodeLoading(false);

      if (!res || !res.ok) {
        ch.analysis = null;
        const errMsg = (res && res.error) || t('cloud.err_unknown');
        setCodeStatus(escapeHtml(errMsg), true);
        renderCodeHelperEmpty(errMsg);
        _startCloudCooldown(res && res.retry_after ? res.retry_after : CLOUD_COOLDOWN_SEC, !!(res && res.retry_after));
        return;
      }

      ch.analysis = res;
      ch.currentCode = res.code || code;
      const sum = res.summary || {};
      const scopeBadge = `<span class="cloud-scope-badge ${escapeHtml(res.scope)}">${escapeHtml(t(res.scope === 'wardrobe' ? 'cloud.scope_wardrobe' : 'cloud.scope_total'))}</span>`;
      const parts = [];
      if (res.scope === 'wardrobe') {
        parts.push(t('cloud.alt_sum_wardrobe', { t: sum.total || 0, o: sum.owned || 0, m: sum.missing || 0 }));
      } else {
        parts.push(t('cloud.alt_sum_total', { t: sum.total || 0, p: sum.pool_size || 0 }));
      }
      if (res.ms) parts.push(`${res.ms}ms`);
      setCodeStatus(
        `<button class="code-chip-copy" type="button" data-copy-code="${escapeHtml(ch.currentCode)}" title="${escapeHtml(t('wh.copy_code_title'))}">${escapeHtml(ch.currentCode)}</button>` +
        scopeBadge +
        `<span class="mono">${escapeHtml(parts.join(' · '))}</span>`,
        false
      );
      renderCodeHelperResult(res);
      _startCloudCooldown(CLOUD_COOLDOWN_SEC, false);
    } catch (err) {
      if (seq !== ch.seq) return;
      ch.loading = false;
      setCodeLoading(false);
      ch.analysis = null;
      const msg = t('code_helper.parse_err', { err: err && err.message ? err.message : err });
      setCodeStatus(escapeHtml(msg), true);
      renderCodeHelperEmpty(msg);
      _startCloudCooldown(CLOUD_COOLDOWN_SEC, false);
    }
  }

  function _getCurrentOutfitItemsFromState(ro) {
    const data = ro.data;
    if (!data || !Array.isArray(data.outfit)) return [];
    const pools = data.pools || {};
    const sel = ro.selectedIndices || {};
    return data.outfit.map((orig) => {
      const slot = String(orig.slot || '');
      const pool = Array.isArray(pools[slot]) ? pools[slot] : [];
      const idx = Math.max(0, Math.min(pool.length ? pool.length - 1 : 0, Number(sel[slot] || 0)));
      if (pool.length && sel[slot] !== undefined && sel[slot] > 0) {
        return Object.assign({}, pool[idx], { slot, slot_label: orig.slot_label || pool[idx].slot_label || slot });
      }
      return orig;
    });
  }

  function _renderRoCardGrid(items, opts) {
    const o = opts || {};
    const pools = o.pools || {};
    const sel = o.selectedIndices || {};
    const isFiller = !!o.isFiller;
    const allowSwap = !!o.allowSwap;
    return `<div class="ro-grid">${items.map((it) => {
      const iid = String(it.id || '');
      const slot = String(it.slot || it.cat || '');
      const slotLabel = it.slot_label || slot;
      const pool = allowSwap && Array.isArray(pools[slot]) ? pools[slot] : [];
      const curIdx = pool.length ? Math.max(0, Math.min(pool.length - 1, Number(sel[slot] || 0))) : 0;
      const imgInfo = _resolveCloudCardImg(it);
      const thumbHtml = imgInfo.src
        ? `<img ${buildImgAttrs(imgInfo, 'ro-card-thumb')} loading="lazy" alt="">`
        : '<div class="ro-card-thumb tile-thumb-fallback">?</div>';
      const hits = Array.isArray(it.hits) ? it.hits.slice(0, 4) : [];
      const hitsHtml = hits.length
        ? `<div class="ro-hits-row">${hits.map((h) => `<span class="ro-hit-chip">${escapeHtml(h)}</span>`).join('')}</div>`
        : '';
      const meta = [];
      if (it.rarity_label || it.rarity) meta.push(escapeHtml(it.rarity_label || String(it.rarity)));
      if (it.style_label || it.style) meta.push(escapeHtml(it.style_label || it.style));
      if (it.suit_label || it.suit) meta.push(escapeHtml(it.suit_label || it.suit));
      const swapBtn = allowSwap && pool.length > 1
        ? `<button class="btn btn-secondary btn-xs ro-swap-btn" type="button" data-ro-swap-slot="${escapeAttr(slot)}">${escapeHtml(t('ro.swap_one_btn', { cur: curIdx + 1, total: pool.length }))}</button>`
        : '';
      return `
        <article class="ro-item-card${isFiller ? ' is-filler' : ''}">
          <div class="ro-item-slot-row">
            <span class="ro-slot-badge">${escapeHtml(slotLabel)}</span>
            ${isFiller ? `<span class="ro-filler-badge">${escapeHtml(t('ro.not_owned_badge'))}</span>` : ''}
          </div>
          <div class="ro-card-click" data-open-cloth-id="${escapeAttr(iid)}">
            ${thumbHtml}
            <div class="ro-card-name">${escapeHtml(it.name || iid)}</div>
            ${meta.length ? `<div class="ro-card-meta">${meta.join(' · ')}</div>` : ''}
          </div>
          ${hitsHtml}
          <div class="ro-card-foot">
            ${it.score !== undefined ? `<span class="ro-score mono">${Number(it.score).toFixed(2)}</span>` : '<span></span>'}
            ${swapBtn}
          </div>
        </article>
      `;
    }).join('')}</div>`;
  }

  function renderRandomOutfitResult(res) {
    const ro = state.randomOutfit;
    const body = $('ro-outfit-body');
    const parseBox = $('ro-parse-box');
    const missingBox = $('ro-missing-box');
    const fillersBox = $('ro-fillers-box');
    const warnBox = $('ro-warnings-box');
    const metaBadge = $('ro-meta-badge');
    if (!body) return;

    if (metaBadge) {
      if (res && res.ok) {
        const scTxt = t(res.scope === 'wardrobe' ? 'ro.scope_wardrobe' : 'ro.scope_total');
        metaBadge.textContent = res.ms ? `${scTxt} · ${res.ms}ms` : scTxt;
        metaBadge.classList.remove('hidden');
      } else {
        metaBadge.classList.add('hidden');
      }
    }

    if (warnBox) {
      const ws = (res && Array.isArray(res.warnings)) ? res.warnings : [];
      if (ws.length) {
        warnBox.innerHTML = ws.map((w) => `<div class="cloud-warning-line">• ${escapeHtml(w)}</div>`).join('');
        warnBox.classList.remove('hidden');
      } else {
        warnBox.innerHTML = '';
        warnBox.classList.add('hidden');
      }
    }

    if (!res || !res.ok) {
      if (parseBox) { parseBox.innerHTML = ''; parseBox.classList.add('hidden'); }
      if (missingBox) { missingBox.innerHTML = ''; missingBox.classList.add('hidden'); }
      if (fillersBox) { fillersBox.innerHTML = ''; fillersBox.classList.add('hidden'); }
      body.innerHTML = `<div class="code-empty-hint"><span class="title-star">✦</span><p>${escapeHtml((res && res.error) || t('ro.empty_state'))}</p></div>`;
      return;
    }

    const parse = res.parse || {};
    const inc = Array.isArray(parse.include) ? parse.include : [];
    const exc = Array.isArray(parse.exclude) ? parse.exclude : [];
    const slots = Array.isArray(parse.slots) ? parse.slots : [];
    if (parseBox) {
      if (inc.length || exc.length || slots.length) {
        const incHtml = inc.map((x) => `<span class="ro-parse-chip is-inc">${escapeHtml(x.tag || x)}${x.weight ? ` ×${x.weight}` : ''}</span>`).join('');
        const excHtml = exc.map((x) => `<span class="ro-parse-chip is-exc">${escapeHtml(t('ro.exclude_prefix'))}${escapeHtml(x.tag || x)}</span>`).join('');
        const slotHtml = slots.map((s) => `<span class="ro-parse-chip is-slot">${escapeHtml(s)}</span>`).join('');
        parseBox.innerHTML = `<span class="ro-parse-title">${escapeHtml(t('ro.parse_label'))}</span>${slotHtml}${incHtml}${excHtml}`;
        parseBox.classList.remove('hidden');
      } else {
        parseBox.innerHTML = '';
        parseBox.classList.add('hidden');
      }
    }

    const missLabels = Array.isArray(res.missing_slots_labels) && res.missing_slots_labels.length
      ? res.missing_slots_labels
      : (Array.isArray(res.missing_slots) ? res.missing_slots.map((s) => ({ slot: s, label: s })) : []);
    if (missingBox) {
      if (res.scope === 'wardrobe' && missLabels.length) {
        missingBox.innerHTML = `
          <div class="ro-missing-title">${escapeHtml(t('ro.missing_slots_title'))}</div>
          <div class="ro-missing-chips">${missLabels.map((m) => `<span class="ro-missing-chip">${escapeHtml(m.label || m.slot)}</span>`).join('')}</div>
        `;
        missingBox.classList.remove('hidden');
      } else {
        missingBox.innerHTML = '';
        missingBox.classList.add('hidden');
      }
    }

    const currentItems = _getCurrentOutfitItemsFromState(ro);
    if (currentItems.length) {
      body.innerHTML = _renderRoCardGrid(currentItems, {
        pools: res.pools || {},
        selectedIndices: ro.selectedIndices || {},
        isFiller: false,
        allowSwap: true,
      });
    } else {
      body.innerHTML = `<div class="code-empty-hint"><p>${escapeHtml(t('ro.no_outfit_items'))}</p></div>`;
    }

    const fillers = res.scope === 'wardrobe' && Array.isArray(res.total_fillers) ? res.total_fillers : [];
    if (fillersBox) {
      if (fillers.length) {
        fillersBox.innerHTML = `
          <div class="ro-fillers-head">
            <span class="ro-fillers-title">${escapeHtml(t('ro.fillers_title'))}</span>
            <span class="ro-fillers-desc">${escapeHtml(t('ro.fillers_desc'))}</span>
          </div>
          ${_renderRoCardGrid(fillers, { isFiller: true, allowSwap: false })}
        `;
        fillersBox.classList.remove('hidden');
      } else {
        fillersBox.innerHTML = '';
        fillersBox.classList.add('hidden');
      }
    }
  }

  async function generateRandomOutfit(isReroll) {
    const a = api();
    const ro = state.randomOutfit;
    if (!a || typeof a.cloud_random_outfit !== 'function') {
      setRoStatus(escapeHtml(t('code_helper.api_not_ready')), true);
      return;
    }
    const promptText = String($('ro-prompt-input')?.value || '').trim();
    if (!promptText) {
      syncRoGateUi();
      return;
    }
    if (ro.scope === 'wardrobe') {
      if (!state.settings.cloud_wardrobe_upload_enabled) {
        syncRoGateUi();
        return;
      }
      const agreed = await ensureWardrobeCloudConsent();
      if (!agreed) return;
    }

    const nextSeed = isReroll ? (Number(ro.seed || 1) + Math.floor(Math.random() * 997) + 1) : (Math.floor(Math.random() * 99999) + 1);
    const excludeIds = isReroll && ro.data && Array.isArray(ro.data.outfit)
      ? _getCurrentOutfitItemsFromState(ro).map((x) => String(x.id || '')).filter(Boolean)
      : [];

    const seq = ++ro.seq;
    ro.loading = true;
    ro.seed = nextSeed;
    setRoStatus(escapeHtml(t('cloud.waiting_status')), false);
    setRoLoading(true);

    try {
      const res = await a.cloud_random_outfit({
        text: promptText,
        scope: ro.scope,
        seed: nextSeed,
        exclude_ids: excludeIds,
      });
      if (seq !== ro.seq) return;
      ro.loading = false;
      setRoLoading(false);

      if (!res || !res.ok) {
        const errMsg = (res && res.error) || t('cloud.err_unknown');
        setRoStatus(escapeHtml(errMsg), true);
        if (!isReroll) {
          ro.data = null;
          renderRandomOutfitResult(res || { ok: false, error: errMsg });
        }
        _startCloudCooldown(res && res.retry_after ? res.retry_after : CLOUD_COOLDOWN_SEC, !!(res && res.retry_after));
        return;
      }

      ro.data = res;
      ro.selectedIndices = {};
      (res.outfit || []).forEach((it) => {
        const slot = String(it.slot || '');
        const pool = (res.pools && Array.isArray(res.pools[slot])) ? res.pools[slot] : [];
        const matchIdx = pool.findIndex((p) => String(p.id) === String(it.id));
        ro.selectedIndices[slot] = matchIdx >= 0 ? matchIdx : 0;
      });
      setRoStatus(escapeHtml(t('ro.done_status', { n: (res.outfit || []).length })), false);
      renderRandomOutfitResult(res);
      _startCloudCooldown(CLOUD_COOLDOWN_SEC, false);
    } catch (err) {
      if (seq !== ro.seq) return;
      ro.loading = false;
      setRoLoading(false);
      const msg = t('ro.gen_err', { err: err && err.message ? err.message : err });
      setRoStatus(escapeHtml(msg), true);
      _startCloudCooldown(CLOUD_COOLDOWN_SEC, false);
    }
  }

  function openRandomOutfitViewModal(rec) {
    const ov = $('wh-random-view-overlay');
    const titleEl = $('wh-random-view-title');
    const scopeEl = $('wh-random-view-scope');
    const promptEl = $('wh-random-view-prompt');
    const bodyEl = $('wh-random-view-body');
    if (!ov || !bodyEl || !rec) return;
    if (titleEl) titleEl.textContent = rec.title || t('ro.default_title');
    if (scopeEl) {
      scopeEl.textContent = t(rec.scope === 'wardrobe' ? 'ro.scope_wardrobe' : 'ro.scope_total');
    }
    if (promptEl) {
      promptEl.textContent = rec.prompt_text ? t('ro.saved_prompt_line', { text: rec.prompt_text }) : '';
      promptEl.classList.toggle('hidden', !rec.prompt_text);
    }
    const items = Array.isArray(rec.items) ? rec.items : [];
    const fillers = Array.isArray(rec.total_fillers) ? rec.total_fillers : [];
    let html = items.length
      ? _renderRoCardGrid(items, { isFiller: false, allowSwap: false })
      : `<div class="code-empty-hint"><p>${escapeHtml(t('ro.no_outfit_items'))}</p></div>`;
    if (fillers.length) {
      html += `
        <div class="ro-fillers-box">
          <div class="ro-fillers-head">
            <span class="ro-fillers-title">${escapeHtml(t('ro.fillers_title'))}</span>
          </div>
          ${_renderRoCardGrid(fillers, { isFiller: true, allowSwap: false })}
        </div>
      `;
    }
    bodyEl.innerHTML = html;
    ov.classList.remove('hidden');
  }

  function closeRandomOutfitViewModal() {
    const ov = $('wh-random-view-overlay');
    if (ov) ov.classList.add('hidden');
  }

  function syncCustomSaveButtons() {
    const chCnt = Object.keys(state.codeHelper.adoptions || {}).length;
    const btnMain = $('btn-custom-save-code');
    if (btnMain) {
      btnMain.classList.toggle('hidden', chCnt === 0 || !state.codeHelper.analysis);
      btnMain.textContent = chCnt > 0 ? t('code_helper.custom_save_cnt', { n: chCnt }) : t('code_helper.custom_save');
    }
    const whCnt = Object.keys(state.warehouse.viewAdoptions || {}).length;
    const btnWh = $('btn-wh-custom-save');
    if (btnWh) {
      btnWh.classList.toggle('hidden', whCnt === 0 || !state.warehouse.viewAnalysis);
      btnWh.textContent = whCnt > 0 ? t('code_helper.custom_save_cnt', { n: whCnt }) : t('code_helper.custom_save');
    }
  }

  async function persistWarehouseOutfitEdits() {
    const a = api();
    if (!a || !state.warehouse.viewRecId) return false;
    const cleanEdits = {};
    Object.entries(state.warehouse.viewEdits || {}).forEach(([k, v]) => {
      if (!v || typeof v !== 'object') return;
      const entry = {};
      if (v.replaced_cloth_id) {
        entry.replaced_cloth_id = String(v.replaced_cloth_id);
        if (v._replaced_name) entry._replaced_name = String(v._replaced_name);
        if (v._replaced_cat) entry._replaced_cat = String(v._replaced_cat);
        if (v._replaced_thumb) entry._replaced_thumb = String(v._replaced_thumb);
      }
      if (Array.isArray(v.highlighted_palettes) && v.highlighted_palettes.length) {
        entry.highlighted_palettes = v.highlighted_palettes;
      }
      if (v.custom_params && typeof v.custom_params === 'object') {
        entry.custom_params = v.custom_params;
      }
      if (Object.keys(entry).length) cleanEdits[k] = entry;
    });
    const cleanSlots = (state.warehouse.viewAddedSlots || []).map((s) => {
      const o = { slot_id: String(s.slot_id) };
      if (s.cloth_id) o.cloth_id = String(s.cloth_id);
      return o;
    });
    const res = await a.save_warehouse_outfit_code_edits({
      kind: state.warehouse.viewKind || 'codes',
      rec_id: state.warehouse.viewRecId,
      edits: cleanEdits,
      added_slots: cleanSlots,
      removed_keys: state.warehouse.viewRemovedKeys || [],
    });
    if (res && res.ok) {
      loadWarehouse();
      return true;
    }
    showToast((res && res.error) || t('common.save_failed'));
    return false;
  }

  function buildOutfitTileHtml(it, scope) {
    const key = it._slot_key || `${it.is_makeup ? 'm' : 'c'}_${it.id_str}`;
    const isEmpty = !!it._is_empty_slot;
    const isWhEdit = scope === 'wh' && state.warehouse.viewEditMode && !it.is_makeup;
    const adoptions = scope === 'wh' ? (state.warehouse.viewAdoptions || {}) : (state.codeHelper.adoptions || {});
    const adopted = !isEmpty ? adoptions[key] : null;
    const isHiddenOutfit = !!it.is_hidden_in_outfit || it.match_status === 'hidden';
    const canSub = !isEmpty && !isHiddenOutfit && !!it.found && (it.is_makeup ? it.match_status === 'red' : (it.match_status === 'red' || it.match_status === 'yellow'));
    const cls = ['outfit-tile'];
    if (isEmpty) {
      cls.push('is-empty-slot', 'status-ok');
    } else if (isHiddenOutfit) {
      cls.push('status-hidden', 'is-outfit-hidden');
    } else {
      cls.push(`status-${it.match_status || 'ok'}`);
      if (adopted) cls.push('is-adopted');
    }
    if (canSub) cls.push('can-sub');
    const stampCls = it.variant_type === 'glow_up' ? 'glow' : 'evo';
    const stampHtml = it.variant_stamp
      ? `<span class="tile-variant-stamp ${stampCls}">${escapeHtml(it.variant_stamp)}</span>`
      : '';
    const cornerDye = it.is_dyed
      ? `<span class="tile-badge-dye" title="${escapeHtml(t('code_helper.badge_dye_title'))}">${escapeHtml(t('code.badge_dye'))}</span>`
      : '';
    const cornerCustom = it.is_customized
      ? `<span class="tile-badge-custom" title="${escapeHtml(t('code_helper.badge_custom_title'))}">${escapeHtml(t('code.badge_custom'))}</span>`
      : '';
    const cornerHidden = isHiddenOutfit
      ? `<span class="tile-badge-hidden" title="${escapeHtml(t('code.hidden_in_outfit'))}">${escapeHtml(t('code.hidden_short'))}</span>`
      : '';
    const cornerAdopted = adopted
      ? `<span class="tile-badge-adopted" title="${escapeHtml(t('code_helper.badge_adopted_title', { name: adopted.sub_name || '' }))}">${escapeHtml(t('code_helper.badge_adopted_char'))}</span>`
      : '';
    const delBtnHtml = isWhEdit
      ? `<button class="tile-del-btn" type="button" data-wh-del-slot="${escapeHtml(key)}" title="${escapeHtml(t('code_helper.del_slot_title'))}">×</button>`
      : '';
    const imgInfo = isEmpty
      ? { src: '' }
      : resolveDisplayImg(it.is_makeup ? it.id_str : it.base_id, it.thumb_url, !!it.is_makeup);
    const thumbHtml = isEmpty
      ? '<div class="tile-thumb-fallback">+</div>'
      : (imgInfo.src
        ? `<img ${buildImgAttrs(imgInfo, 'tile-thumb')} loading="lazy" alt="">`
        : `<div class="tile-thumb-fallback">${escapeHtml(it.category_short ? tCat(it.category_short) : '?')}</div>`);

    return `
      <div class="${cls.join(' ')}"
           data-item-key="${escapeHtml(key)}"
           data-item-id="${escapeHtml(it.id_str || '')}"
           data-base-id="${escapeHtml(it.base_id || '')}"
           data-is-makeup="${it.is_makeup ? '1' : '0'}"
           data-found="${it.found ? '1' : '0'}"
           data-empty-slot="${isEmpty ? '1' : '0'}"
           data-can-sub="${canSub ? '1' : '0'}"
           data-hover-scope="${escapeHtml(scope || 'helper')}">
        ${cornerDye}
        ${cornerCustom}
        ${cornerHidden}
        ${cornerAdopted}
        ${delBtnHtml}
        <div class="tile-thumb-wrap">
          ${thumbHtml}
          ${stampHtml}
        </div>
        <div class="tile-name">${escapeHtml(it.name || t('code_helper.empty_slot'))}</div>
        <div class="tile-cat">${escapeHtml(it.category_short ? tCat(it.category_short) : t('code_helper.click_pick'))}</div>
      </div>
    `;
  }

  function buildOutfitSectionsHtml(res, scope) {
    const rawClothes = (res && res.clothes_items) || [];
    const rawMakeups = (res && res.makeup_items) || [];
    const itemMap = {};
    const clothes = [];
    const makeups = [];

    if (scope === 'wh') {
      const edits = state.warehouse.viewEdits || {};
      const adoptions = state.warehouse.viewAdoptions || {};
      const removed = new Set(state.warehouse.viewRemovedKeys || []);
      rawClothes.forEach((orig) => {
        const key = `c_${orig.id_str}`;
        if (removed.has(key)) return;
        const ed = edits[key];
        const adopted = adoptions[key];
        let it = Object.assign({ _slot_key: key, _orig_cloth_id: String(orig.base_id || orig.id_str) }, orig);
        if (adopted && !(ed && ed.replaced_cloth_id)) {
          it._orig_for_sub = Object.assign({}, orig);
          it._adopted = adopted;
          it._orig_name = orig.name || '';
          it._can_resub = true;
          it._dye_advice_text = adopted.sub_dye_advice_text || '';
          it.base_id = String(adopted.sub_base_id || adopted.sub_id || it.base_id);
          it.id_str = String(adopted.sub_id || adopted.sub_base_id || it.id_str);
          it.name = adopted.sub_name || it.name;
          it.thumb_url = adopted.sub_thumb_url || `/images/clothes/${it.base_id}.webp`;
          it.variant_label = adopted.sub_variant_label || '原色';
          it.variant_stamp = adopted.sub_variant_stamp || '';
          it.match_status = 'ok';
          it.match_label = t('code.adopted_tag');
          it.found = true;
        }
        if (ed) {
          if (ed.replaced_cloth_id) {
            it.base_id = String(ed.replaced_cloth_id);
            it.id_str = String(ed.replaced_cloth_id);
            it.found = true;
            if (ed._replaced_name) it.name = ed._replaced_name;
            if (ed._replaced_cat) {
              it.category_name = ed._replaced_cat;
              it.category_short = tCat(ed._replaced_cat);
            }
            it.thumb_url = ed._replaced_thumb || `/images/clothes/${ed.replaced_cloth_id}.webp`;
            it.match_status = 'ok';
            it.match_label = t('code_helper.manual_replaced');
          }
          if (Array.isArray(ed.highlighted_palettes) && ed.highlighted_palettes.length) {
            it.is_dyed = true;
            it._highlighted_palettes = ed.highlighted_palettes;
          }
          if (ed.custom_params) {
            it.is_customized = true;
            it.custom_summary = formatCustomParamsSummary(ed.custom_params);
            it._custom_params = ed.custom_params;
          }
        }
        clothes.push(it);
        itemMap[key] = it;
      });
      (state.warehouse.viewAddedSlots || []).forEach((s) => {
        const key = `slot_${s.slot_id}`;
        const ed = edits[key] || {};
        const cid = String(ed.replaced_cloth_id || s.cloth_id || '');
        if (!cid) {
          const emptyIt = {
            _slot_key: key,
            _is_empty_slot: true,
            _orig_cloth_id: '',
            id_str: '',
            base_id: '',
            name: t('code_helper.empty_slot'),
            category_name: '',
            category_short: t('code_helper.click_pick'),
            is_makeup: false,
            found: false,
            match_status: 'ok',
          };
          clothes.push(emptyIt);
          itemMap[key] = emptyIt;
        } else {
          const cat = ed._replaced_cat || s._cat || '';
          const addedIt = {
            _slot_key: key,
            _is_empty_slot: false,
            _orig_cloth_id: cid,
            id_str: cid,
            base_id: cid,
            name: ed._replaced_name || cid,
            category_name: cat,
            category_short: cat ? tCat(cat) : t('common.cloth'),
            thumb_url: ed._replaced_thumb || `/images/clothes/${cid}.webp`,
            is_makeup: false,
            found: true,
            match_status: 'ok',
            match_label: t('code_helper.manual_added'),
            is_dyed: Array.isArray(ed.highlighted_palettes) && ed.highlighted_palettes.length > 0,
            _highlighted_palettes: ed.highlighted_palettes || [],
            is_customized: !!ed.custom_params,
            custom_summary: ed.custom_params ? formatCustomParamsSummary(ed.custom_params) : null,
            _custom_params: ed.custom_params || null,
          };
          clothes.push(addedIt);
          itemMap[key] = addedIt;
        }
      });
      rawMakeups.forEach((orig) => {
        const key = `m_${orig.id_str}`;
        const adopted = adoptions[key];
        const it = Object.assign({ _slot_key: key }, orig);
        if (adopted) {
          it._orig_for_sub = Object.assign({}, orig);
          it._adopted = adopted;
          it._orig_name = orig.name || '';
          it._can_resub = true;
          it.id_str = String(adopted.sub_id || adopted.sub_base_id || it.id_str);
          it.base_id = String(adopted.sub_base_id || adopted.sub_id || it.base_id);
          it.name = adopted.sub_name || it.name;
          it.thumb_url = adopted.sub_thumb_url || `/images/makeup/${it.id_str}.webp`;
          it.match_status = 'ok';
          it.match_label = t('code.adopted_tag');
          it.found = true;
        }
        makeups.push(it);
        itemMap[key] = it;
      });
    } else {
      rawClothes.forEach((it) => {
        clothes.push(it);
        itemMap[`c_${it.id_str}`] = it;
      });
      rawMakeups.forEach((it) => {
        makeups.push(it);
        itemMap[`m_${it.id_str}`] = it;
      });
    }

    if (!clothes.length && !makeups.length) {
      return { html: '', itemMap };
    }

    const MAIN_GARMENT_TYPES = new Set([10, 90, 20, 30, 41, 50, 60]);
    const mainClothes = clothes.filter((it) => !it._is_empty_slot && MAIN_GARMENT_TYPES.has(Number(it.cloth_type)));
    const accClothes = clothes.filter((it) => it._is_empty_slot || !MAIN_GARMENT_TYPES.has(Number(it.cloth_type)));
    const countMissing = (arr) => arr.filter((it) => !it._is_empty_slot && !it.is_hidden_in_outfit && it.match_status !== 'hidden' && (it.match_status === 'red' || it.match_status === 'yellow')).length;
    const countTotal = (arr) => arr.filter((it) => !it._is_empty_slot && !it.is_hidden_in_outfit && it.match_status !== 'hidden').length;

    const totalMissingClothes = countMissing(clothes);
    const totalClothesCount = countTotal(clothes);
    const mainMiss = countMissing(mainClothes);
    const mainTot = countTotal(mainClothes);
    const accMiss = countMissing(accClothes);
    const accTot = countTotal(accClothes);
    const mkMiss = countMissing(makeups);
    const mkTot = countTotal(makeups);

    if (!state.codeSectionTab) state.codeSectionTab = { helper: 'main', wh: 'main' };
    let activeTab = state.codeSectionTab[scope] || 'main';
    if (!['full', 'main', 'acc', 'makeup'].includes(activeTab)) activeTab = 'main';
    state.codeSectionTab[scope] = activeTab;

    const _mkTabBadge = (miss, tot) => {
      if (miss > 0) return `<span class="code-sec-tab-badge is-miss mono">${escapeHtml(t('code.tab_miss_badge', { n: miss }))}</span>`;
      if (tot > 0) return `<span class="code-sec-tab-badge is-ok">${escapeHtml(t('code.tab_all_ok'))}</span>`;
      return `<span class="code-sec-tab-badge mono">0</span>`;
    };

    const tabIcons = {
      full: '<svg width="20" height="20" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round"><path d="M12 2l2.4 5.2L20 8l-4 3.9.9 5.6L12 14.8 7.1 17.5 8 11.9 4 8l5.6-.8L12 2z"/><path d="M5 21h14"/></svg>',
      main: '<svg width="20" height="20" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round"><path d="M8.5 3L12 6l3.5-3 3.5 2.5L21 9l-3 1.5V21H6V10.5L3 9l2-3.5L8.5 3z"/></svg>',
      acc: '<svg width="20" height="20" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round"><path d="M6 3h12l4 6-10 12L2 9l4-6z"/><path d="M2 9h20"/></svg>',
      makeup: '<svg width="20" height="20" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round"><circle cx="12" cy="12" r="8"/><path d="M9 10h.01M15 10h.01"/><path d="M9 15c1 .9 2 1.3 3 1.3s2-.4 3-1.3"/></svg>',
    };

    const tabDefs = [
      { key: 'full', label: t('code.sec_full_set'), miss: totalMissingClothes + mkMiss, tot: totalClothesCount + mkTot },
      { key: 'main', label: t('code.sec_main_garments'), miss: mainMiss, tot: mainTot },
      { key: 'acc', label: t('code.sec_accessories'), miss: accMiss, tot: accTot },
      { key: 'makeup', label: t('code.sec_makeup'), miss: mkMiss, tot: mkTot },
    ];

    const tabsHtml = `
      <div class="code-sec-tabs" role="tablist" data-sec-tabs-scope="${escapeHtml(scope)}">
        ${tabDefs.map((td) => `
          <button class="code-sec-tab${activeTab === td.key ? ' is-active' : ''}" type="button" role="tab" aria-selected="${activeTab === td.key ? 'true' : 'false'}" data-code-sec-tab="${escapeHtml(td.key)}" data-sec-scope="${escapeHtml(scope)}">
            ${_mkTabBadge(td.miss, td.tot)}
            <span class="code-sec-tab-icon">${tabIcons[td.key]}</span>
            <span class="code-sec-tab-label">${escapeHtml(td.label)}</span>
          </button>
        `).join('')}
      </div>
    `;

    let panelHtml = '';
    if (activeTab === 'full') {
      if (totalClothesCount + mkTot > 0) {
        const fpState = state.fullPlan[scope] || { plans: [], selectedIdx: 0, appliedPlanKey: '', appliedKeys: [], loading: false };
        panelHtml = `<div class="code-sec-panel" data-section-scope="${escapeHtml(scope)}"><div class="full-plan-slot" data-full-plan-slot="${escapeHtml(scope)}">${buildFullPlanCardHtml(fpState, scope, totalMissingClothes + mkMiss)}</div></div>`;
      } else {
        panelHtml = `<div class="code-sec-panel"><div class="full-plan-card is-empty"><span>${escapeHtml(t('full_plan.empty'))}</span></div></div>`;
      }
    } else if (activeTab === 'main') {
      panelHtml = mainClothes.length
        ? `<div class="code-sec-panel"><div class="code-tile-grid">${mainClothes.map((it) => buildOutfitTileHtml(it, scope)).join('')}</div></div>`
        : `<div class="code-sec-panel"><div class="code-empty-hint"><p>${escapeHtml(t('code.sec_empty_main'))}</p></div></div>`;
    } else if (activeTab === 'acc') {
      panelHtml = accClothes.length
        ? `<div class="code-sec-panel"><div class="code-tile-grid">${accClothes.map((it) => buildOutfitTileHtml(it, scope)).join('')}</div></div>`
        : `<div class="code-sec-panel"><div class="code-empty-hint"><p>${escapeHtml(t('code.sec_empty_acc'))}</p></div></div>`;
    } else if (activeTab === 'makeup') {
      panelHtml = makeups.length
        ? `<div class="code-sec-panel"><div class="code-tile-grid">${makeups.map((it) => buildOutfitTileHtml(it, scope)).join('')}</div></div>`
        : `<div class="code-sec-panel"><div class="code-empty-hint"><p>${escapeHtml(t('code.sec_empty_makeup'))}</p></div></div>`;
    }

    let crossBannerHtml = '';
    if (res && res.is_cross_region) {
      const cSrv = String(res.code_server || 'cn').toLowerCase();
      const aReg = String(res.account_region || 'cn').toLowerCase();
      const msg = t('code.cross_region_banner', {
        codeRegion: t(`region.${cSrv}`),
        accRegion: t(`region.${aReg}`),
      });
      crossBannerHtml = `<div class="cross-region-banner"><span class="title-star">✦</span><span>${escapeHtml(msg)}</span></div>`;
    }
    return { html: crossBannerHtml + tabsHtml + panelHtml, itemMap };
  }

  function _fullPlanSignature(plan) {
    if (!plan || !Array.isArray(plan.plan_items)) return '';
    const m = plan.mode || 'aggressive';
    return m + '::' + plan.plan_items
      .map((p) => `${p.target_base_id || p.target_id_str || ''}=>${p.base_id || p.id_str || ''}:${p.kind || ''}`)
      .sort()
      .join('|');
  }

  function _resetFullPlanScope(scope) {
    const prev = state.fullPlan[scope];
    state.fullPlan[scope] = {
      seq: prev ? (prev.seq || 0) + 1 : 1,
      seedAggressive: 0,
      seedConservative: 0,
      hasConservative: false,
      plans: [],
      selectedIdx: 0,
      appliedPlanKey: '',
      appliedKeys: [],
      loading: false,
    };
  }

  function _ensureFullPlanScope(scope) {
    if (!state.fullPlan[scope] || !Array.isArray(state.fullPlan[scope].plans)) {
      _resetFullPlanScope(scope);
    }
    return state.fullPlan[scope];
  }

  function buildFullPlanCardHtml(fpState, scope, missingCnt) {
    const fp = fpState || { plans: [], selectedIdx: 0, appliedPlanKey: '', loading: false };
    const plans = Array.isArray(fp.plans) ? fp.plans : [];
    if (fp.loading && !plans.length) {
      return `<div class="full-plan-card is-loading"><span class="title-star">✦</span><span>${escapeHtml(t('full_plan.loading'))}</span></div>`;
    }
    if (!plans.length) {
      return `<div class="full-plan-card is-empty"><span>${escapeHtml(t('full_plan.empty'))}</span><div class="full-plan-head-btns"><button class="btn btn-secondary btn-sm" type="button" data-fp-refresh="${escapeHtml(scope)}" data-fp-mode="conservative">${escapeHtml(t('full_plan.gen_conservative'))}</button><button class="btn btn-primary btn-sm" type="button" data-fp-refresh="${escapeHtml(scope)}" data-fp-mode="aggressive">${escapeHtml(t('full_plan.gen_aggressive'))}</button></div></div>`;
    }
    const selIdx = Math.max(0, Math.min(plans.length - 1, Number(fp.selectedIdx) || 0));
    const itemMap = scope === 'wh' ? (state.warehouse.viewItemMap || {}) : (state.codeHelper.itemMap || {});

    const cardsHtml = plans.map((data, idx) => {
      const isSelected = idx === selIdx;
      const sig = _fullPlanSignature(data);
      const isApplied = !!(sig && fp.appliedPlanKey && fp.appliedPlanKey === sig);
      const thumbsHtml = (data.plan_items || []).map((p) => {
        const img = p.thumb_url ? `<img src="${escapeAttr(safeUrl(p.thumb_url))}" alt="" loading="lazy">` : '<div class="fp-thumb-fb">?</div>';
        const badge = p.kind === 'one_for_two' ? '1→2' : (p.kind === 'two_for_one' ? '2→1' : (p.kind === 'combo' ? '+' : (p.kind === 'cross' ? '⇄' : '')));
        return `<div class="fp-mini-thumb" title="${escapeAttr((p.target_name || '') + ' → ' + (p.name || ''))}">${img}${badge ? `<span class="fp-mini-badge">${badge}</span>` : ''}</div>`;
      }).join('');

      const missCnt = Number(data.missing_replaced_count || (data.plan_items || []).filter((x) => x.change_type !== 'optimize').length || 0);
      const optCnt = Number(data.owned_optimized_count || (data.plan_items || []).filter((x) => x.change_type === 'optimize').length || 0);
      const totItems = (data.plan_items || []).length;

      const detailsHtml = isSelected ? `
        <div class="full-plan-details">
          ${(data.plan_items || []).map((p) => {
            const origKey = `${p.is_makeup ? 'm' : 'c'}_${p.target_id_str || ''}`;
            const origIt = itemMap[origKey] || null;
            const origThumb = origIt && origIt.thumb_url ? `<img class="fp-detail-thumb" src="${escapeAttr(safeUrl(origIt.thumb_url))}" alt="" loading="lazy">` : '';
            const subImgUrl = (p.pair_items && p.pair_items[0] && p.pair_items[0].thumb_url) || p.thumb_url || '';
            const subThumb = subImgUrl ? `<img class="fp-detail-thumb" src="${escapeAttr(safeUrl(subImgUrl))}" alt="" loading="lazy">` : '';
            const subDispName = ((p.kind === 'two_for_one' || p.kind === 'combo') && Array.isArray(p.pair_items) && p.pair_items.length >= 2)
              ? `${p.pair_items[0].name} + ${p.pair_items[1].name}`
              : (p.name || '');
            const isOpt = p.change_type === 'optimize';
            const changeBadgeHtml = `<span class="fp-change-badge ${isOpt ? 'is-optimize' : 'is-missing'}">${escapeHtml(isOpt ? t('full_plan.badge_optimize') : t('full_plan.badge_missing'))}</span>`;
            const kindLbl = p.kind === 'one_for_two' ? t('sub.badge_1for2') : (p.kind === 'two_for_one' ? t('sub.badge_2for1') : (p.kind === 'combo' ? t('sub.badge_combo') : (p.kind === 'cross' ? t('sub.badge_cross') : '')));
            const jumpSec = p.section || (p.is_makeup ? 'makeup' : 'main');
            return `<div class="fp-detail-row" data-fp-jump-id="${escapeAttr(p.target_id_str || '')}" data-fp-jump-sec="${escapeAttr(jumpSec)}" data-fp-scope="${escapeHtml(scope)}">
              ${changeBadgeHtml}
              ${origThumb}
              <span class="fp-detail-tgt">${escapeHtml(tCat(p.target_category_short || ''))} · ${escapeHtml(p.target_name || '')}</span>
              <span class="fp-detail-arrow">→</span>
              ${subThumb}
              <span class="fp-detail-sub">${escapeHtml(subDispName)}</span>
              ${kindLbl ? `<span class="sub-kind-badge">${escapeHtml(kindLbl)}</span>` : ''}
            </div>`;
          }).join('')}
          <div class="fp-detail-actions">
            ${isApplied ? `<button class="btn btn-secondary btn-sm" type="button" data-fp-unapply="${escapeHtml(scope)}">${escapeHtml(t('full_plan.unapply'))}</button>` : ''}
            <button class="btn btn-primary btn-sm" type="button" data-fp-apply="${escapeHtml(scope)}" data-fp-plan-idx="${idx}">${escapeHtml(isApplied ? t('full_plan.applied') : t('full_plan.apply'))}</button>
          </div>
        </div>` : '';

      const isCons = data.mode === 'conservative';
      const modePillHtml = `<span class="fp-mode-pill ${isCons ? 'is-conservative' : 'is-aggressive'}">${escapeHtml(isCons ? t('full_plan.mode_conservative') : t('full_plan.mode_aggressive'))}</span>`;
      return `
        <div class="full-plan-card is-selectable${isSelected ? ' is-selected' : ''}" data-fp-select="${idx}" data-fp-scope="${escapeHtml(scope)}">
          <div class="fp-plan-title-row">
            <span class="fp-plan-name">${escapeHtml(t('full_plan.plan_label', { n: idx + 1 }))}</span>
            ${modePillHtml}
            <span class="fp-plan-check">${escapeHtml(isSelected ? t('full_plan.selected') : t('full_plan.click_select'))}</span>
            <span class="fp-counts-pill mono">${escapeHtml(t('full_plan.counts_summary', { t: totItems, m: missCnt, o: optCnt }))}</span>
            ${isApplied ? `<span class="fp-plan-applied-pill">${escapeHtml(t('full_plan.applied'))}</span>` : ''}
          </div>
          <div class="full-plan-top">
            <div class="full-plan-thumbs">${thumbsHtml}</div>
            <div class="full-plan-stats">
              <span class="fp-score-pill mono">${escapeHtml(t('full_plan.total'))} <strong>${data.total_pct || 0}%</strong></span>
              <span class="fp-coord-pill mono">${escapeHtml(t('full_plan.coord'))} <strong>${data.coord_pct || 0}%</strong></span>
            </div>
          </div>
          ${detailsHtml}
        </div>
      `;
    }).join('');

    return `
      <div class="full-plan-head-bar">
        <span class="full-plan-list-title">${escapeHtml(t('full_plan.list_title'))}</span>
        <div class="full-plan-head-btns">
          <button class="btn btn-secondary btn-sm" type="button" data-fp-refresh="${escapeHtml(scope)}" data-fp-mode="conservative" ${fp.loading ? 'disabled' : ''}>${escapeHtml(fp.loading ? t('full_plan.loading') : t('full_plan.gen_conservative'))}</button>
          <button class="btn btn-primary btn-sm" type="button" data-fp-refresh="${escapeHtml(scope)}" data-fp-mode="aggressive" ${fp.loading ? 'disabled' : ''}>${escapeHtml(fp.loading ? t('full_plan.loading') : t('full_plan.gen_aggressive'))}</button>
        </div>
      </div>
      <div class="full-plan-list">${cardsHtml}</div>
    `;
  }

  function applyFullPlanByScope(scope, planIdx) {
    const fp = _ensureFullPlanScope(scope);
    const plan = fp.plans[planIdx];
    if (!plan || !Array.isArray(plan.plan_items) || !plan.plan_items.length) return;
    const analysis = scope === 'wh' ? state.warehouse.viewAnalysis : state.codeHelper.analysis;
    const adoptions = scope === 'wh' ? state.warehouse.viewAdoptions : state.codeHelper.adoptions;
    const allClothes = (analysis && Array.isArray(analysis.clothes_items)) ? analysis.clothes_items : [];

    // Remove previous plan's keys before applying the newly selected plan
    if (Array.isArray(fp.appliedKeys) && fp.appliedKeys.length) {
      fp.appliedKeys.forEach((k) => { delete adoptions[k]; });
    }
    const newKeys = [];

    plan.plan_items.forEach((p) => {
      const subName = ((p.kind === 'two_for_one' || p.kind === 'combo') && Array.isArray(p.pair_items) && p.pair_items.length >= 2)
        ? `${p.pair_items[0].name} + ${p.pair_items[1].name}`
        : String(p.name || '');
      const subThumb = String((p.pair_items && p.pair_items[0] && p.pair_items[0].thumb_url) || p.thumb_url || '');
      if (p.is_makeup) {
        const tKey = `m_${p.target_id_str || ''}`;
        if (p.target_id_str) {
          adoptions[tKey] = {
            target_key: tKey,
            target_id: String(p.target_id_str || ''),
            target_name: String(p.target_name || ''),
            sub_id: String(p.id_str || p.base_id || ''),
            sub_base_id: String(p.base_id || p.id_str || ''),
            sub_name: subName,
            sub_variant_label: String(p.variant_label || ''),
            sub_variant_stamp: String(p.variant_stamp || ''),
            sub_thumb_url: subThumb,
            sub_onbody_url: String(p.onbody_url || ''),
            sub_dye_advice_text: '',
            match_pct: Number(p.match_pct || 0),
            plan_kind: 'makeup',
          };
          newKeys.push(tKey);
        }
        return;
      }
      let targets = [];
      if (p.kind === 'one_for_two' && Array.isArray(p.covers) && p.covers.length >= 2) {
        const covSet = new Set(p.covers.map((cv) => String(cv)));
        targets = allClothes.filter((x) => !x.is_makeup && !x.is_hidden_in_outfit && x.match_status !== 'hidden' && (covSet.has(String(x.base_id || '')) || covSet.has(String(x.id_str || ''))));
      }
      if (!targets.length) {
        const foundTgt = allClothes.find((x) => String(x.id_str || '') === String(p.target_id_str || ''));
        if (foundTgt) {
          targets = [foundTgt];
        } else if (p.target_id_str) {
          targets = [{ id_str: p.target_id_str, base_id: p.target_base_id || p.target_id_str, name: p.target_name || '' }];
        }
      }
      targets.forEach((tgt) => {
        const tKey = `c_${tgt.id_str}`;
        adoptions[tKey] = {
          target_key: tKey,
          target_id: String(tgt.id_str || ''),
          target_name: String(tgt.name || p.target_name || ''),
          sub_id: String(p.id_str || p.base_id || ''),
          sub_base_id: String(p.base_id || p.id_str || ''),
          sub_name: subName,
          sub_variant_label: String(p.variant_label || ''),
          sub_variant_stamp: String(p.variant_stamp || ''),
          sub_thumb_url: subThumb,
          sub_onbody_url: String(p.onbody_url || ''),
          sub_dye_advice_text: String(p.dye_advice_text || ''),
          match_pct: Number(p.match_pct || 0),
          plan_kind: String(p.kind || ''),
        };
        newKeys.push(tKey);
      });
    });

    fp.selectedIdx = planIdx;
    fp.appliedPlanKey = _fullPlanSignature(plan);
    fp.appliedKeys = newKeys;
    refreshOutfitGridByScope(scope);
    showToast(t('full_plan.applied_toast', { n: planIdx + 1, c: newKeys.length }));
  }

  function unapplyFullPlanByScope(scope) {
    const fp = _ensureFullPlanScope(scope);
    const adoptions = scope === 'wh' ? state.warehouse.viewAdoptions : state.codeHelper.adoptions;
    if (Array.isArray(fp.appliedKeys)) {
      fp.appliedKeys.forEach((k) => { delete adoptions[k]; });
    }
    fp.appliedPlanKey = '';
    fp.appliedKeys = [];
    refreshOutfitGridByScope(scope);
    showToast(t('full_plan.unapplied_toast'));
  }

  async function loadFullOutfitPlan(scope, incrementSeed, mode) {
    const a = api();
    if (!a || typeof a.recommend_full_outfit !== 'function') return;
    const analysis = scope === 'wh' ? state.warehouse.viewAnalysis : state.codeHelper.analysis;
    if (!analysis || !Array.isArray(analysis.clothes_items)) return;
    const fp = _ensureFullPlanScope(scope);
    const useMode = mode === 'conservative' ? 'conservative' : 'aggressive';
    let useSeed = 0;
    if (useMode === 'conservative') {
      if (fp.hasConservative && incrementSeed) fp.seedConservative = (fp.seedConservative || 0) + 1;
      fp.hasConservative = true;
      useSeed = fp.seedConservative || 0;
    } else {
      if (incrementSeed) fp.seedAggressive = (fp.seedAggressive || 0) + 1;
      useSeed = fp.seedAggressive || 0;
    }
    const seq = ++fp.seq;
    fp.loading = true;
    const slotEl = document.querySelector(`[data-full-plan-slot="${scope}"]`);
    if (slotEl) slotEl.innerHTML = buildFullPlanCardHtml(fp, scope, 0);
    try {
      const res = await a.recommend_full_outfit(analysis.clothes_items || [], useSeed, analysis.makeup_items || [], useMode);
      if (seq !== fp.seq) return;
      fp.loading = false;
      if (res && res.ok && Array.isArray(res.plan_items) && res.plan_items.length) {
        const sig = _fullPlanSignature(res);
        const existIdx = fp.plans.findIndex((pl) => _fullPlanSignature(pl) === sig);
        if (existIdx >= 0) {
          fp.selectedIdx = existIdx;
          if (incrementSeed) showToast(t('full_plan.swap_cycled'));
        } else {
          if (fp.plans.length >= 5) fp.plans.shift();
          fp.plans.push(res);
          fp.selectedIdx = fp.plans.length - 1;
        }
      }
      const s2 = document.querySelector(`[data-full-plan-slot="${scope}"]`);
      if (s2) s2.innerHTML = buildFullPlanCardHtml(fp, scope, 0);
    } catch (e) {
      if (seq !== fp.seq) return;
      fp.loading = false;
      const s2 = document.querySelector(`[data-full-plan-slot="${scope}"]`);
      if (s2) s2.innerHTML = buildFullPlanCardHtml(fp, scope, 0);
    }
  }

  function updateWarehouseMatchCounters(itemMap) {
    let red = 0;
    let yellow = 0;
    let green = 0;
    Object.values(itemMap || {}).forEach((it) => {
      if (!it || it._is_empty_slot || !it.found) return;
      if (it.match_status === 'red') red++;
      else if (it.match_status === 'yellow') yellow++;
      else if (it.match_status === 'green') green++;
    });
    if ($('wh-match-cnt-red')) $('wh-match-cnt-red').textContent = String(red);
    if ($('wh-match-cnt-yellow')) $('wh-match-cnt-yellow').textContent = String(yellow);
    if ($('wh-match-cnt-green')) $('wh-match-cnt-green').textContent = String(green);
  }

  function refreshOutfitGridByScope(scope) {
    if (scope === 'wh') {
      if (state.warehouse.viewAnalysis) {
        if (Array.isArray(state.warehouse.viewAnalysis.items)) {
          $('wh-view-body').innerHTML = buildCloudAltItemsHtml(state.warehouse.viewAnalysis, state.warehouse.viewAdoptions || {}, 'wh');
        } else {
          const { html, itemMap } = buildOutfitSectionsHtml(state.warehouse.viewAnalysis, 'wh');
          state.warehouse.viewItemMap = itemMap;
          updateWarehouseMatchCounters(itemMap);
          $('wh-view-body').innerHTML = html || `<div class="code-empty-hint"><p>${escapeHtml(t('code_helper.no_parts'))}</p></div>`;
        }
      }
    } else if (state.codeHelper.analysis) {
      renderCodeHelperResult(state.codeHelper.analysis);
    }
    syncCustomSaveButtons();
  }

  async function parseOutfitCode(rawText, _forceRefresh) {
    return requestCloudAlternatives(rawText);
  }

  function renderHoverCardHtml(it, scope) {
    const key = `${it.is_makeup ? 'm' : 'c'}_${it.id_str}`;
    const adoptions = scope === 'wh' ? (state.warehouse.viewAdoptions || {}) : (state.codeHelper.adoptions || {});
    const adopted = adoptions[key];
    const imgInfo = resolveDisplayImg(it.is_makeup ? it.id_str : it.base_id, it.thumb_url, !!it.is_makeup);
    const thumb = imgInfo.src
      ? `<img ${buildImgAttrs(imgInfo, 'hover-thumb')} alt="">`
      : `<div class="hover-thumb tile-thumb-fallback">${escapeHtml(it.category_short ? tCat(it.category_short) : '?')}</div>`;
    const metaParts = [];
    if (it.rarity_str) metaParts.push(escapeHtml(it.rarity_str));
    metaParts.push(escapeHtml(it.category_name));
    if (it.variant_label && !it.is_makeup) metaParts.push(escapeHtml(tVariantTag(it.variant_label)));
    if (it.suit_name) metaParts.push(`《${escapeHtml(it.suit_name)}》`);

    const reasonsHtml = (it.missing_reasons && it.missing_reasons.length)
      ? `<ul class="hover-reasons">${it.missing_reasons.map((r) => `<li>${escapeHtml(r)}</li>`).join('')}</ul>`
      : '';
    const matchHtml = `
      <div class="hover-match-box ${escapeHtml(it.match_status || 'ok')}">
        <div class="hover-match-title">${escapeHtml(t('code.match_result_label', { label: it.match_label || t('common.owned') }))}</div>
        ${reasonsHtml}
      </div>
    `;

    let dyeHtml = '';
    if (it.is_dyed) {
      const palTxt = it.palette_count
        ? `${escapeHtml(t('code_helper.palette_stats', { p: it.palette_count, a: it.dye_area_count || 0 }))}`
        : t('code_helper.has_dye_fx');
      const groupsHtml = (it.dye_groups || []).map((g) => {
        const tierBadge = g.tier_label
          ? `<span class="hover-dye-tier ${g.unlocked === true ? 'is-ok' : (g.unlocked === false ? 'is-lock' : '')}">${escapeHtml(g.tier_label)}</span>`
          : '';
        const swatchesHtml = (g.swatches || []).map((sw) => {
          const slotTxt = sw.slot !== null && sw.slot !== undefined ? String(t('code_helper.slot_num', { n: sw.slot })) : t('code_helper.customized');
          const rolePrefix = sw.role ? `${sw.role} ` : '';
          const areasArr = Array.isArray(sw.areas) ? sw.areas : [];
          const areaTxt = areasArr.length
            ? t('code_helper.dye_areas', { areas: areasArr.join('/') })
            : String(sw.area_text || '');
          const swatchLabel = areaTxt
            ? t('code_helper.dye_swatch_parens', { label: `${rolePrefix}${slotTxt}`, area: areaTxt })
            : `${rolePrefix}${slotTxt}`;
          return `
            <span class="hover-swatch-item">
              <i class="hover-swatch-dot" style="background:${safeHexColor(sw.hex)};"></i>
              <span class="hover-swatch-text">${escapeHtml(swatchLabel)}</span>
            </span>
          `;
        }).join('');
        return `
          <div class="hover-dye-group">
            <div class="hover-dye-pal">
              <span class="hover-dye-pal-name">${escapeHtml(g.palette_name)}</span>
              ${tierBadge}
            </div>
            ${swatchesHtml ? `<div class="hover-swatch-row">${swatchesHtml}</div>` : ''}
          </div>
        `;
      }).join('');
      const notesHtml = (it.dye_notes || []).map((n) => `<div class="hover-note-line">• ${escapeHtml(n)}</div>`).join('');
      dyeHtml = `
        <div class="hover-sec">
          <div class="hover-sec-head">
            <span>${escapeHtml(t('code_helper.dye_and_pal'))}</span>
            <span class="hover-sec-sub">${escapeHtml(palTxt)}</span>
          </div>
          ${groupsHtml}
          ${notesHtml}
        </div>
      `;
    }

    let customHtml = '';
    if (it.is_customized && it.custom_summary) {
      const cs = it.custom_summary;
      const flags = [];
      if (cs.pattern_variant !== null && cs.pattern_variant !== undefined) {
        flags.push(`${escapeHtml(t('code_helper.pattern_var', { v: cs.pattern_variant }))}`);
      }
      if (cs.effect_hidden) {
        flags.push(t('code_helper.fx_hidden'));
      }
      const regionsHtml = (cs.regions || []).map((rg) => {
        const clothMatchTxt = rg.cloth_match === null || rg.cloth_match === undefined
          ? ''
          : `<div class="hover-param-kv"><span>${escapeHtml(t('code_helper.auto_fit'))}</span><span>${escapeHtml(t(rg.cloth_match ? 'common.on' : 'common.off'))}</span></div>`;
        return `
          <div class="hover-param-card">
            <div class="hover-param-title">
              <span>${escapeHtml(rg.label)}</span>
              <span>${rg.hidden ? t('common.hidden') : t('common.shown')}</span>
            </div>
            <div class="hover-param-kv"><span>${escapeHtml(t('detail.param_scale_short'))}</span><span class="mono">${escapeHtml(rg.scale_text)}</span></div>
            <div class="hover-param-kv"><span>${escapeHtml(t('detail.param_translation_short'))}</span><span class="mono">${escapeHtml(rg.translation_text)}</span></div>
            <div class="hover-param-kv"><span>${escapeHtml(t('detail.param_rotation_short'))}</span><span class="mono">${escapeHtml(rg.rotation_text)}</span></div>
            ${clothMatchTxt}
          </div>
        `;
      }).join('');
      customHtml = `
        <div class="hover-sec">
          <div class="hover-sec-head">
            <span>${escapeHtml(t('code_helper.custom_adj'))}</span>
            <span class="hover-sec-sub">${cs.regions && cs.regions.length ? `${escapeHtml(t('code_helper.regions_cnt', { n: cs.regions.length }))}` : t('code_helper.custom_adj')}</span>
          </div>
          ${flags.map((f) => `<div class="hover-note-line">• ${escapeHtml(f)}</div>`).join('')}
          ${regionsHtml ? `<div class="hover-param-grid">${regionsHtml}</div>` : ''}
        </div>
      `;
    }

    const tagPills = [];
    if (it.style_zh) {
      tagPills.push(`<span class="hover-tag-pill is-style">${escapeHtml(it.style_zh)}</span>`);
    }
    if (it.tags_zh && it.tags_zh.length) {
      it.tags_zh.forEach((tg) => {
        tagPills.push(`<span class="hover-tag-pill">${escapeHtml(tg)}</span>`);
      });
    }
    const tagsRowHtml = tagPills.length
      ? `<div class="hover-tags-row">${tagPills.join('')}</div>`
      : '';

    const baseInfoNote = !it.is_makeup && !it.is_dyed && !it.is_customized
      ? `<div class="hover-note-line">${escapeHtml(t('variant.base'))}</div>`
      : '';

    const adoptedHtml = it._adopted
      ? `<div class="hover-adopted-box">${escapeHtml(t('code_helper.sub_from', { name: it._orig_name || it._adopted.target_name || '', v: tVariantTag(it._adopted.sub_variant_label || '原色') }))}${it._dye_advice_text ? `<br>${escapeHtml(t('wh.detail_dye_advice', { text: it._dye_advice_text }))}` : ''}</div>`
      : (adopted
        ? `<div class="hover-adopted-box">${escapeHtml(t('code_helper.adopted_box', { name: adopted.sub_name || '', v: tVariantTag(adopted.sub_variant_label || '原色') }))}</div>`
        : '');

    const canSub = !!it.found && (it.is_makeup ? it.match_status === 'red' : (it.match_status === 'red' || it.match_status === 'yellow'));
    const subCtaHtml = canSub
      ? `<div class="hover-sub-cta"><span>${escapeHtml(t(adopted ? 'code_helper.cta_change_sub' : (it.is_makeup ? 'code_helper.cta_mk_sub' : 'code_helper.cta_cloth_sub')))}</span><span>→</span></div>`
      : '';

    return `
      <div class="hover-head">
        ${thumb}
        <div class="hover-head-meta">
          <div class="hover-title">${escapeHtml(it.name)}</div>
          <div class="hover-sub">${metaParts.join(' · ')}</div>
        </div>
      </div>
      ${tagsRowHtml}
      ${adoptedHtml}
      ${matchHtml}
      ${dyeHtml}
      ${customHtml}
      ${baseInfoNote}
      ${subCtaHtml}
    `;
  }

  function showOutfitHoverCard(tileEl) {
    const key = tileEl.dataset.itemKey;
    const scope = tileEl.dataset.hoverScope || 'helper';
    const itemMap = scope === 'wh' ? state.warehouse.viewItemMap : state.codeHelper.itemMap;
    const it = itemMap[key];
    if (!it) return;

    state.codeHelper.hoveredTile = tileEl;

    const card = $('outfit-hover-card');
    card.innerHTML = renderHoverCardHtml(it, scope);
    card.classList.remove('hidden');

    const tileRect = tileEl.getBoundingClientRect();
    const cardRect = card.getBoundingClientRect();
    const vw = window.innerWidth;
    const vh = window.innerHeight;

    let left = tileRect.right + 12;
    if (left + cardRect.width > vw - 10) {
      left = tileRect.left - cardRect.width - 12;
    }
    left = Math.max(10, Math.min(left, vw - cardRect.width - 10));

    let top = tileRect.top - 6;
    if (top + cardRect.height > vh - 10) {
      top = vh - cardRect.height - 10;
    }
    top = Math.max(10, top);

    card.style.left = `${Math.round(left)}px`;
    card.style.top = `${Math.round(top)}px`;
  }

  function hideOutfitHoverCard() {
    const card = $('outfit-hover-card');
    if (card) card.classList.add('hidden');
    state.codeHelper.hoveredTile = null;
  }

  // ==================== 页面 2.8：仓库（搭配码 / 部件自定义&收藏 / 集装箱） ====================
  async function loadWarehouse() {
    const a = api();
    if (!a) return;
    try {
      const q = state.warehouse.search || '';
      const [resCodes, resCustom, resRandom, resItems, resCons] = await Promise.all([
        a.list_warehouse_outfit_codes(q),
        typeof a.list_custom_warehouse_outfit_codes === 'function'
          ? a.list_custom_warehouse_outfit_codes(q)
          : Promise.resolve({ ok: true, items: [], total: 0 }),
        typeof a.list_warehouse_random_outfits === 'function'
          ? a.list_warehouse_random_outfits(q)
          : Promise.resolve({ ok: true, items: [], total: 0 }),
        typeof a.query_warehouse_custom_items === 'function'
          ? a.query_warehouse_custom_items({
              sub_tab: state.warehouse.itemTab || 'all',
              cat: state.warehouse.itemCat || '全部',
              rarities: state.warehouse.itemRarities || [],
              tags: state.warehouse.itemTags || [],
              tag_mode: state.warehouse.itemTagMode || 'any',
              search: q,
              page: state.warehouse.page || 0,
              page_size: state.warehouse.pageSize || 12,
            })
          : Promise.resolve({ ok: true, counts: { all: 0, cloth: 0, makeup: 0 }, total: 0, items: [] }),
        typeof a.list_warehouse_containers === 'function'
          ? a.list_warehouse_containers()
          : Promise.resolve({ ok: true, containers: [], total: 0 }),
      ]);
      if (resCodes && resCodes.ok) {
        state.warehouse.items = resCodes.items || [];
        state.warehouse.total = Number(resCodes.total || 0);
        if ($('wh-cnt-codes')) $('wh-cnt-codes').textContent = String(state.warehouse.total);
      }
      if (resCustom && resCustom.ok) {
        state.warehouse.customItems = resCustom.items || [];
        state.warehouse.customTotal = Number(resCustom.total || 0);
        if ($('wh-cnt-custom')) $('wh-cnt-custom').textContent = String(state.warehouse.customTotal);
      }
      if (resRandom && resRandom.ok) {
        state.warehouse.randomItems = resRandom.items || [];
        state.warehouse.randomTotal = Number(resRandom.total || 0);
        if ($('wh-cnt-random')) $('wh-cnt-random').textContent = String(state.warehouse.randomTotal);
      }
      if ($('wh-cnt-codes-all')) {
        $('wh-cnt-codes-all').textContent = String(
          (state.warehouse.total || 0) + (state.warehouse.customTotal || 0) + (state.warehouse.randomTotal || 0)
        );
      }
      if (resItems && resItems.ok) {
        state.warehouse.customPartItems = resItems.items || [];
        state.warehouse.customPartCounts = resItems.counts || { all: 0, cloth: 0, makeup: 0 };
        state.warehouse.customPartTotal = Number(resItems.total || 0);
        if ($('wh-cnt-items')) $('wh-cnt-items').textContent = String(state.warehouse.customPartCounts.all || 0);
        if ($('wh-cnt-item-all')) $('wh-cnt-item-all').textContent = String(state.warehouse.customPartCounts.all || 0);
        if ($('wh-cnt-item-cloth')) $('wh-cnt-item-cloth').textContent = String(state.warehouse.customPartCounts.cloth || 0);
        if ($('wh-cnt-item-makeup')) $('wh-cnt-item-makeup').textContent = String(state.warehouse.customPartCounts.makeup || 0);
      }
      if (resCons && resCons.ok) {
        state.warehouse.containers = resCons.containers || [];
        if ($('wh-cnt-containers')) $('wh-cnt-containers').textContent = String(resCons.total || 0);
      }
      renderWarehouseList();
    } catch (e) {
      console.error('Load warehouse failed:', e);
    }
  }

  function renderWarehouseItemFilterBadge() {
    const cnt = (state.warehouse.itemRarities || []).length + (state.warehouse.itemTags || []).length;
    const badge = $('wh-item-filter-badge');
    const btn = $('btn-open-wh-item-filter');
    if (btn) btn.classList.toggle('has-active', cnt > 0);
    if (badge) {
      badge.textContent = String(cnt);
      badge.classList.toggle('hidden', cnt === 0);
    }
  }

  function renderWarehouseList() {
    const listEl = $('warehouse-code-list');
    const emptyEl = $('warehouse-empty');
    const tab = state.warehouse.tab || 'codes';

    if ($('wh-sub-codes-bar')) $('wh-sub-codes-bar').classList.toggle('hidden', tab !== 'codes');
    if ($('wh-sub-items-bar')) $('wh-sub-items-bar').classList.toggle('hidden', tab !== 'items');
    if ($('btn-wh-new-container')) $('btn-wh-new-container').classList.toggle('hidden', tab !== 'containers');
    renderWarehouseItemFilterBadge();

    if (tab === 'containers') {
      const q = (state.warehouse.search || '').toLowerCase();
      const cons = (state.warehouse.containers || []).filter((c) => !q || String(c.name || '').toLowerCase().includes(q));
      const infoEl = $('wh-pager-info');
      if (infoEl) infoEl.textContent = t('pager.info_boxes', { count: cons.length });
      if ($('btn-wh-prev-page')) $('btn-wh-prev-page').disabled = true;
      if ($('btn-wh-next-page')) $('btn-wh-next-page').disabled = true;
      if (!cons.length) {
        listEl.className = 'wh-container-grid';
        listEl.innerHTML = '';
        emptyEl.classList.remove('hidden');
        $('wh-empty-text').textContent = t('wh.empty_boxes');
        return;
      }
      emptyEl.classList.add('hidden');
      listEl.className = 'wh-container-grid';
      listEl.innerHTML = cons.map((con) => {
        const expanded = !!state.warehouse.expandedContainers[con.id];
        const prevs = (con.items || []).slice(0, 6).map((it) =>
          it.thumb_url
            ? `<img class="wh-preview-thumb" src="${escapeAttr(safeUrl(it.thumb_url))}" title="${escapeAttr(it.display_name)}" alt="">`
            : `<div class="wh-preview-thumb tile-thumb-fallback" title="${escapeHtml(it.display_name)}">?</div>`
        ).join('');
        const extra = Math.max(0, (con.items || []).length - 6);
        const rowsHtml = expanded
          ? `<div class="wh-container-items">
              ${(con.items || []).length ? con.items.map((it) => `
                <div class="wh-container-item-row" data-box-open-kind="${escapeHtml(it.kind)}" data-box-open-id="${escapeHtml(it.id)}" data-box-open-code="${escapeHtml(it.code || '')}">
                  ${it.thumb_url ? `<img class="wh-container-item-thumb" src="${escapeAttr(safeUrl(it.thumb_url))}" alt="">` : '<div class="wh-container-item-thumb tile-thumb-fallback">?</div>'}
                  <div class="wh-container-item-info">
                    <div class="wh-container-item-name">${escapeHtml(it.display_name)}</div>
                    <div class="wh-container-item-sub">${escapeHtml(it.sub_label || '')}</div>
                  </div>
                  <button class="btn btn-danger-ghost btn-sm" type="button" data-box-rm-cid="${escapeHtml(con.id)}" data-box-rm-kind="${escapeHtml(it.kind)}" data-box-rm-id="${escapeHtml(it.id)}">${escapeHtml(t('wh.box_remove_item'))}</button>
                </div>
              `).join('') : `<div class="source-empty">${escapeHtml(t('wh.box_empty_rows'))}</div>`}
            </div>`
          : '';
        return `
          <article class="atelier-card wh-container-card" data-container-id="${escapeHtml(con.id)}">
            <div class="wh-container-head">
              <div class="wh-container-name is-renamable" data-box-ren-id="${escapeHtml(con.id)}" data-box-ren-name="${escapeHtml(con.name)}" title="${escapeHtml(t('wh.rename_container_prompt'))}">${escapeHtml(con.name)}</div>
              <div class="wh-container-head-right">
                <button class="icon-pencil-btn sm${con.note ? ' has-note' : ''}" type="button" data-box-note-id="${escapeHtml(con.id)}" data-box-note-name="${escapeHtml(con.name)}" title="${escapeHtml(t('wh.box_notepad_title'))}">${PENCIL_SVG}</button>
                <span class="wh-pill adopted mono">${escapeHtml(t('wh.box_item_count', { n: con.item_count || 0 }))}</span>
              </div>
            </div>
            <div class="wh-preview-strip">${prevs}${extra > 0 ? `<span class="wh-preview-more mono">+${extra}</span>` : ''}</div>
            <div class="wh-card-actions">
              <button class="btn btn-primary btn-sm" type="button" data-box-toggle="${escapeHtml(con.id)}">${escapeHtml(t(expanded ? 'wh.box_collapse' : 'wh.box_view'))}</button>
              <button class="btn btn-danger-ghost btn-sm" type="button" data-box-del="${escapeHtml(con.id)}" data-box-name="${escapeHtml(con.name)}">${escapeHtml(t('wh.box_delete'))}</button>
            </div>
            ${rowsHtml}
          </article>
        `;
      }).join('');
      return;
    }

    if (tab === 'items') {
      const items = state.warehouse.customPartItems || [];
      const total = Number(state.warehouse.customPartTotal || 0);
      const pageSize = state.warehouse.pageSize || 12;
      const totalPages = total ? Math.max(1, Math.ceil(total / pageSize)) : 0;
      state.warehouse.totalPages = Math.max(1, totalPages);
      state.warehouse.page = totalPages ? Math.min(Math.max(0, state.warehouse.page), totalPages - 1) : 0;
      const infoEl = $('wh-pager-info');
      if (infoEl) infoEl.textContent = t('pager.info_items', { cur: total ? state.warehouse.page + 1 : 0, total: totalPages, count: total });
      if ($('btn-wh-prev-page')) $('btn-wh-prev-page').disabled = !total || state.warehouse.page <= 0;
      if ($('btn-wh-next-page')) $('btn-wh-next-page').disabled = !total || state.warehouse.page >= totalPages - 1;
      updateJumpControls($('warehouse-page-jump'), $('btn-wh-page-jump'), total, totalPages);

      if (!items.length) {
        listEl.className = 'wardrobe-grid';
        listEl.innerHTML = '';
        emptyEl.classList.remove('hidden');
        $('wh-empty-text').textContent = t('wh.empty_items');
        return;
      }
      emptyEl.classList.add('hidden');
      listEl.className = 'wardrobe-grid';
      listEl.innerHTML = items.map((it) => {
        const isPs = it.kind === 'part_state';
        const isMk = it.kind === 'makeup';
        const imgId = isPs ? (it.cloth_id || it.id) : it.id;
        const imgInfo = resolveDisplayImg(imgId, it.thumb_url, isMk);
        const cls = ['cloth-card'];
        if (!it.owned) cls.push('unowned');
        if (it.is_evolved || it.evolution_stage > 0) cls.push('tier-evo');
        else if (it.glowed_up) cls.push('tier-glow');
        const dispName = it.display_name || it.name;
        const stateBadges = isPs && (it.has_dye_highlight || it.has_custom_params)
          ? `<div class="card-state-badges">${it.has_dye_highlight ? `<span class="mini-corner-dot dye" title="${escapeHtml(t('wh.pstate_dye_title'))}">${escapeHtml(t('code.badge_dye'))}</span>` : ''}${it.has_custom_params ? `<span class="mini-corner-dot custom" title="${escapeHtml(t('wh.pstate_param_title'))}">${escapeHtml(t('code.badge_custom'))}</span>` : ''}</div>`
          : '';
        const cornerBtn = isPs
          ? `<button class="pstate-del-btn" type="button" data-pstate-del-id="${escapeHtml(it.state_id || it.id)}" data-pstate-del-name="${escapeHtml(dispName)}" title="${escapeHtml(t('wh.pstate_del_title'))}">×</button>`
          : buildFavCornerBtn(it.kind, it.id, it.favorited);
        const nameAttr = isPs
          ? `data-pstate-ren-id="${escapeHtml(it.state_id || it.id)}" data-pstate-ren-val="${escapeHtml(dispName)}" title="${escapeHtml(t('wh.pstate_rename_title', { name: it.name }))}"`
          : `data-rename-kind="${escapeHtml(it.kind)}" data-rename-id="${escapeHtml(it.id)}" data-rename-val="${escapeHtml(it.custom_name || '')}" title="${escapeHtml(t('rename.title_hint', { name: it.name }))}"`;
        return `
          <div class="${cls.join(' ')}" data-wh-item-kind="${escapeHtml(it.kind)}" data-wh-item-id="${escapeHtml(it.id)}" data-wh-cloth-id="${escapeHtml(it.cloth_id || it.id)}">
            ${stateBadges}
            ${cornerBtn}
            <img ${buildImgAttrs(imgInfo, 'cloth-thumb')} loading="lazy" alt="">
            <div class="cloth-name is-renamable" ${nameAttr}>${escapeHtml(dispName)}</div>
            <div class="cloth-meta">${escapeHtml(it.rarity_str)} · ${escapeHtml(tCat(it.category_short))}${isPs ? escapeHtml(t('wh.copy_suffix')) : ''}</div>
            <div class="wh-item-card-foot">${buildContainerSelect(it.kind, it.id)}</div>
          </div>
        `;
      }).join('');
      return;
    }

    const isRandom = state.warehouse.codeTab === 'random';
    if (isRandom) {
      const items = state.warehouse.randomItems || [];
      const total = items.length;
      const pageSize = state.warehouse.pageSize || 12;
      const totalPages = total ? Math.max(1, Math.ceil(total / pageSize)) : 0;
      state.warehouse.totalPages = Math.max(1, totalPages);
      state.warehouse.page = totalPages ? Math.min(Math.max(0, state.warehouse.page), totalPages - 1) : 0;

      const infoEl = $('wh-pager-info');
      if (infoEl) infoEl.textContent = t('pager.info_records', { cur: total ? state.warehouse.page + 1 : 0, total: totalPages, count: total });
      if ($('btn-wh-prev-page')) $('btn-wh-prev-page').disabled = !total || state.warehouse.page <= 0;
      if ($('btn-wh-next-page')) $('btn-wh-next-page').disabled = !total || state.warehouse.page >= totalPages - 1;
      updateJumpControls($('warehouse-page-jump'), $('btn-wh-page-jump'), total, totalPages);

      if (!total) {
        listEl.className = 'wh-code-grid';
        listEl.innerHTML = '';
        emptyEl.classList.remove('hidden');
        $('wh-empty-text').textContent = state.warehouse.search ? t('ro.wh_empty_search') : t('ro.wh_empty');
        return;
      }
      const start = state.warehouse.page * pageSize;
      const pageItems = items.slice(start, start + pageSize);
      emptyEl.classList.add('hidden');
      listEl.className = 'wh-code-grid';
      listEl.innerHTML = pageItems.map((rec) => {
        const previews = (rec.preview_items || []).slice(0, 7);
        const totalParts = (rec.items || []).length + (rec.total_fillers || []).length;
        const extraCnt = Math.max(0, totalParts - previews.length);
        const previewHtml = previews.map((p) => {
          const fillCls = p.is_filler ? ' is-filler-thumb' : '';
          return p.thumb_url
            ? `<img class="wh-preview-thumb${fillCls}" src="${escapeAttr(safeUrl(p.thumb_url))}" title="${escapeAttr(p.name)}" alt="">`
            : `<div class="wh-preview-thumb tile-thumb-fallback${fillCls}" title="${escapeHtml(p.name)}">?</div>`;
        }).join('') + (extraCnt > 0 ? `<span class="wh-preview-more mono">+${extraCnt}</span>` : '');
        const timeStr = String(rec.updated_at || rec.created_at || '').replace('T', ' ').slice(0, 16);
        const noteHtml = rec.note ? `<div class="wh-card-note">${escapeHtml(rec.note)}</div>` : '';
        const scopeTxt = t(rec.scope === 'wardrobe' ? 'ro.scope_wardrobe' : 'ro.scope_total');
        return `
          <article class="atelier-card wh-code-card" data-wh-id="${escapeHtml(rec.id)}" data-wh-code="" data-wh-kind="random">
            <div class="wh-card-top">
              <div style="min-width:0;flex:1;">
                <div class="wh-card-title is-renamable" data-code-ren-kind="random" data-code-ren-id="${escapeHtml(rec.id)}" data-code-ren-note="${escapeHtml(rec.note || '')}" title="${escapeHtml(t('wh.code_rename_title'))}">${escapeHtml(rec.title || t('ro.default_title'))}</div>
                ${rec.prompt_text ? `<div class="wh-card-note">${escapeHtml(rec.prompt_text)}</div>` : ''}
                ${noteHtml}
              </div>
              <div class="wh-card-top-actions">
                <span class="subtle-pill">${escapeHtml(scopeTxt)}</span>
              </div>
            </div>
            <div class="wh-preview-strip">${previewHtml}</div>
            <div class="wh-card-meta">
              <span class="mono">${escapeHtml(t('ro.wh_meta', { c: (rec.items || []).length, f: (rec.total_fillers || []).length }))}</span>
              <span class="mono">${escapeHtml(t('wh.saved_at', { t: timeStr }))}</span>
            </div>
            <div class="wh-card-actions">
              <button class="btn btn-primary btn-sm" type="button" data-wh-action="view">${escapeHtml(t('common.view'))}</button>
              <button class="btn btn-secondary btn-sm" type="button" data-wh-action="edit">${escapeHtml(t('wh.note_btn'))}</button>
              ${buildContainerSelect('random_outfit', rec.id)}
              <button class="btn btn-danger-ghost btn-sm" type="button" data-wh-action="delete">${escapeHtml(t('common.delete'))}</button>
            </div>
          </article>
        `;
      }).join('');
      return;
    }

    const isCustom = state.warehouse.codeTab === 'custom';
    const items = isCustom ? (state.warehouse.customItems || []) : (state.warehouse.items || []);
    const total = items.length;
    const pageSize = state.warehouse.pageSize || 12;
    const totalPages = total ? Math.max(1, Math.ceil(total / pageSize)) : 0;
    state.warehouse.totalPages = Math.max(1, totalPages);
    state.warehouse.page = totalPages ? Math.min(Math.max(0, state.warehouse.page), totalPages - 1) : 0;

    const infoEl = $('wh-pager-info');
    if (infoEl) {
      infoEl.textContent = t('pager.info_records', { cur: total ? state.warehouse.page + 1 : 0, total: totalPages, count: total });
    }
    const prevBtn = $('btn-wh-prev-page');
    const nextBtn = $('btn-wh-next-page');
    if (prevBtn) prevBtn.disabled = !total || state.warehouse.page <= 0;
    if (nextBtn) nextBtn.disabled = !total || state.warehouse.page >= totalPages - 1;
    updateJumpControls($('warehouse-page-jump'), $('btn-wh-page-jump'), total, totalPages);

    if (!total) {
      listEl.className = 'wh-code-grid';
      listEl.innerHTML = '';
      emptyEl.classList.remove('hidden');
      if (state.warehouse.search) {
        $('wh-empty-text').textContent = isCustom
          ? t('wh.empty_custom_search')
          : t('wh.empty_codes_search');
      } else {
        $('wh-empty-text').textContent = isCustom
          ? t('wh.empty_custom')
          : t('wh.empty_codes');
      }
      return;
    }

    const start = state.warehouse.page * pageSize;
    const pageItems = items.slice(start, start + pageSize);

    emptyEl.classList.add('hidden');
    listEl.className = 'wh-code-grid';
    listEl.innerHTML = pageItems.map((rec) => {
      const previews = (rec.preview_items || []).slice(0, 7);
      const extraCnt = Math.max(0, (rec.cloth_count || 0) + (rec.makeup_count || 0) - previews.length);
      const previewHtml = previews.map((p) => {
        const repCls = p.is_replaced ? ' is-replaced' : '';
        return p.thumb_url
          ? `<img class="wh-preview-thumb${repCls}" src="${escapeAttr(safeUrl(p.thumb_url))}" title="${escapeAttr(p.name)}" alt="">`
          : `<div class="wh-preview-thumb tile-thumb-fallback${repCls}" title="${escapeHtml(p.name)}">?</div>`;
      }).join('') + (extraCnt > 0 ? `<span class="wh-preview-more mono">+${extraCnt}</span>` : '');

      const live = rec.live_summary;
      let matchPills = '';
      if (isCustom) {
        matchPills = `<div class="wh-match-pills"><span class="wh-pill adopted">${escapeHtml(t('wh.replaced_pill', { n: rec.replaced_count || 0 }))}</span></div>`;
      } else if (live) {
        const pills = [];
        if (live.red_count) pills.push(`<span class="wh-pill red">${escapeHtml(t('common.unowned'))} ${live.red_count}</span>`);
        if (live.yellow_count) pills.push(`<span class="wh-pill yellow">${escapeHtml(t('code_helper.missing_dye'))} ${live.yellow_count}</span>`);
        if (live.green_count) pills.push(`<span class="wh-pill green">${escapeHtml(t('code_helper.missing_tier'))} ${live.green_count}</span>`);
        if (!pills.length) pills.push(`<span class="wh-pill ok">${escapeHtml(t('code.all_owned'))}</span>`);
        matchPills = `<div class="wh-match-pills">${pills.join('')}</div>`;
      }

      const timeStr = String(rec.updated_at || rec.created_at || '').replace('T', ' ').slice(0, 16);
      const noteHtml = rec.note ? `<div class="wh-card-note">${escapeHtml(rec.note)}</div>` : '';
      const recKey = isCustom ? rec.id : (rec.id || rec.code);
      const boxKind = isCustom ? 'custom_code' : 'code';

      return `
        <article class="atelier-card wh-code-card" data-wh-id="${escapeHtml(recKey)}" data-wh-code="${escapeHtml(rec.code)}" data-wh-kind="${isCustom ? 'custom' : 'codes'}">
          <div class="wh-card-top">
            <div style="min-width:0;flex:1;">
              <div class="wh-card-title is-renamable" data-code-ren-kind="${isCustom ? 'custom' : 'codes'}" data-code-ren-id="${escapeHtml(recKey)}" data-code-ren-note="${escapeHtml(rec.note || '')}" title="${escapeHtml(t('wh.code_rename_title'))}">${escapeHtml(formatWarehouseCodeTitle(rec, isCustom))}</div>
              ${noteHtml}
            </div>
            <div class="wh-card-top-actions">
              <span class="code-server-badge wh-srv-badge">${escapeHtml(regionLabel(rec.code_server || 'cn'))}</span>
              <button class="icon-pencil-btn sm" type="button" data-wh-action="editview" title="${escapeHtml(t('wh.edit_code_btn_title'))}">${PENCIL_SVG}</button>
              <button class="code-chip-copy" type="button" data-wh-action="copy" title="${escapeHtml(t('wh.copy_code_title'))}">${escapeHtml(rec.code)}</button>
            </div>
          </div>
          <div class="wh-preview-strip">${previewHtml}</div>
          <div class="wh-card-meta">
            <span>${escapeHtml(t('wh.card_meta', { c: rec.cloth_count || 0, m: rec.makeup_count || 0, d: rec.dyed_count || 0, cu: rec.customized_count || 0 }))}</span>
            ${matchPills}
          </div>
          <div class="wh-card-meta">
            <span class="mono">${escapeHtml(t('wh.saved_at', { t: timeStr }))}</span>
          </div>
          <div class="wh-card-actions">
            <button class="btn btn-primary btn-sm" type="button" data-wh-action="view">${escapeHtml(t('common.view'))}</button>
            <button class="btn btn-secondary btn-sm" type="button" data-wh-action="edit">${escapeHtml(t('wh.note_btn'))}</button>
            ${buildContainerSelect(boxKind, recKey)}
            <button class="btn btn-danger-ghost btn-sm" type="button" data-wh-action="delete">${escapeHtml(t('common.delete'))}</button>
          </div>
        </article>
      `;
    }).join('');
  }

  function openWarehouseEditModal(rec, kind) {
    state.warehouse.editingKind = kind || 'codes';
    state.warehouse.editingCode = kind === 'custom' ? rec.id : rec.code;
    $('wh-edit-title').value = rec.title || '';
    $('wh-edit-note').value = rec.note || '';
    $('wh-edit-overlay').classList.remove('hidden');
    $('wh-edit-title').focus();
  }

  function closeWarehouseEditModal() {
    state.warehouse.editingCode = '';
    state.warehouse.editingKind = 'codes';
    $('wh-edit-overlay').classList.add('hidden');
  }

  function syncWarehouseEditBar() {
    const on = !!state.warehouse.viewEditMode;
    const bar = $('wh-view-edit-bar');
    const btn = $('btn-wh-view-edit-toggle');
    if (bar) bar.classList.toggle('hidden', !on);
    if (btn) btn.classList.toggle('active', on);
  }

  async function openWarehouseViewModal(rec, isCustom, startEdit) {
    const overlay = $('wh-view-overlay');
    const bodyEl = $('wh-view-body');
    const loadingBar = $('wh-view-loading-bar');
    if (!overlay || !bodyEl) return;

    const seq = ++state.warehouse.viewSeq;
    state.warehouse.viewCode = rec.code;
    state.warehouse.viewCustomId = isCustom ? rec.id : '';
    state.warehouse.viewRecId = isCustom ? rec.id : (rec.id || rec.code);
    state.warehouse.viewKind = isCustom ? 'custom' : 'codes';
    state.warehouse.viewEditMode = !!startEdit;
    state.warehouse.viewEdits = rec.edits ? JSON.parse(JSON.stringify(rec.edits)) : {};
    state.warehouse.viewAddedSlots = Array.isArray(rec.added_slots) ? JSON.parse(JSON.stringify(rec.added_slots)) : [];
    state.warehouse.viewRemovedKeys = Array.isArray(rec.removed_keys) ? rec.removed_keys.slice() : [];
    state.warehouse.viewAnalysis = null;
    state.warehouse.viewItemMap = {};
    state.warehouse.viewAdoptions = isCustom && rec.replacements ? Object.assign({}, rec.replacements) : {};
    state.codeSectionTab.wh = 'main';
    _resetFullPlanScope('wh');
    hideOutfitHoverCard();
    syncCustomSaveButtons();
    syncWarehouseEditBar();

    $('wh-view-title').textContent = formatWarehouseCodeTitle(rec, isCustom);
    const srvBadge = $('wh-view-server-badge');
    if (srvBadge) {
      const initSrv = String(rec.code_server || 'cn').toLowerCase();
      srvBadge.textContent = regionLabel(initSrv);
      srvBadge.classList.remove('hidden');
    }
    const codeBtn = $('wh-view-code-btn');
    codeBtn.textContent = rec.code;
    codeBtn.dataset.copyCode = rec.code;
    $('wh-match-cnt-red').textContent = '0';
    $('wh-match-cnt-yellow').textContent = '0';
    $('wh-match-cnt-green').textContent = '0';
    bodyEl.innerHTML = '';
    if (loadingBar) loadingBar.classList.remove('hidden');
    overlay.classList.remove('hidden');

    const a = api();
    if (Array.isArray(rec.cloud_items) && rec.cloud_items.length) {
      if (loadingBar) loadingBar.classList.add('hidden');
      const snapCodeSrv = String(rec.code_server || '').toLowerCase();
      const snapAccReg = String(state.activeRegion || 'cn').toLowerCase();
      const snap = {
        ok: true,
        scope: rec.scope || 'total',
        code: rec.code,
        code_server: snapCodeSrv,
        account_region: snapAccReg,
        is_cross_region: !!(snapCodeSrv && ['cn', 'asia', 'na', 'eu'].includes(snapCodeSrv) && snapCodeSrv !== snapAccReg),
        summary: rec.summary || {},
        items: rec.cloud_items,
        warnings: [],
      };
      state.warehouse.viewAnalysis = snap;
      bodyEl.innerHTML = buildCloudAltItemsHtml(snap, state.warehouse.viewAdoptions || {}, 'wh');
      syncCustomSaveButtons();
      return;
    }
    if (!a || typeof a.cloud_find_alternatives !== 'function') {
      if (loadingBar) loadingBar.classList.add('hidden');
      bodyEl.innerHTML = `<div class="code-empty-hint"><p>${escapeHtml(t('code_helper.api_not_ready'))}</p></div>`;
      return;
    }

    try {
      const useScope = (state.settings.cloud_wardrobe_upload_enabled && state.settings.cloud_wardrobe_consent_accepted && state.wardrobeBaseCount > 0)
        ? 'wardrobe'
        : 'total';
      const res = await a.cloud_find_alternatives({
        scope: useScope,
        raw_text: rec.code,
        top_n: Math.max(1, Math.min(36, Number(state.settings.substitute_count) || 10)),
      });
      if (seq !== state.warehouse.viewSeq) return;
      if (loadingBar) loadingBar.classList.add('hidden');

      if (!res || !res.ok) {
        bodyEl.innerHTML = `<div class="code-empty-hint"><p>${escapeHtml((res && res.error) || t('code_helper.parse_fail'))}</p></div>`;
        return;
      }

      state.warehouse.viewAnalysis = res;
      bodyEl.innerHTML = buildCloudAltItemsHtml(res, state.warehouse.viewAdoptions || {}, 'wh');
      syncCustomSaveButtons();
    } catch (err) {
      if (seq !== state.warehouse.viewSeq) return;
      if (loadingBar) loadingBar.classList.add('hidden');
      bodyEl.innerHTML = `<div class="code-empty-hint"><p>${escapeHtml(t('code_helper.parse_err', { err: err && err.message ? err.message : err }))}</p></div>`;
    }
  }

  function closeWarehouseViewModal() {
    state.warehouse.viewSeq++;
    state.warehouse.viewCode = '';
    state.warehouse.viewCustomId = '';
    state.warehouse.viewRecId = '';
    state.warehouse.viewEditMode = false;
    state.warehouse.viewEdits = {};
    state.warehouse.viewAddedSlots = [];
    state.warehouse.viewRemovedKeys = [];
    state.warehouse.viewAnalysis = null;
    state.warehouse.viewItemMap = {};
    state.warehouse.viewAdoptions = {};
    syncWarehouseEditBar();
    hideOutfitHoverCard();
    syncCustomSaveButtons();
    const overlay = $('wh-view-overlay');
    if (overlay) overlay.classList.add('hidden');
    const loadingBar = $('wh-view-loading-bar');
    if (loadingBar) loadingBar.classList.add('hidden');
  }

  // ==================== 程序设置 ====================
  const DEFAULT_WEIGHTS = { tag: 55, coord: 30, official_tags: 10, rarity: 5 };
  const DEFAULT_MAKEUP_WEIGHTS = { color: 46, shape: 28, texture: 20, meta: 6 };

  function applyAppSettings(cfg) {
    const val = Math.max(1, Math.min(36, Number((cfg && cfg.substitute_count) || state.settings.substitute_count || 10)));
    const mode = (cfg && (cfg.display_image_mode === 'onbody' || cfg.display_image_mode === 'icon'))
      ? cfg.display_image_mode
      : (state.settings.display_image_mode || 'onbody');
    const rawW = (cfg && cfg.match_weights) || state.settings.match_weights || DEFAULT_WEIGHTS;
    const weights = {
      tag: Math.max(0, Math.min(100, Math.round(Number(rawW.tag ?? DEFAULT_WEIGHTS.tag)))),
      coord: Math.max(0, Math.min(100, Math.round(Number(rawW.coord ?? DEFAULT_WEIGHTS.coord)))),
      official_tags: Math.max(0, Math.min(100, Math.round(Number(rawW.official_tags ?? DEFAULT_WEIGHTS.official_tags)))),
      rarity: Math.max(0, Math.min(100, Math.round(Number(rawW.rarity ?? DEFAULT_WEIGHTS.rarity)))),
    };
    const mkVal = Math.max(1, Math.min(7, Number((cfg && cfg.makeup_substitute_count) || state.settings.makeup_substitute_count || 3)));
    const mkMode = (cfg && (cfg.makeup_display_image_mode === 'onbody' || cfg.makeup_display_image_mode === 'icon'))
      ? cfg.makeup_display_image_mode
      : (state.settings.makeup_display_image_mode || 'onbody');
    const rawMW = (cfg && cfg.makeup_match_weights) || state.settings.makeup_match_weights || DEFAULT_MAKEUP_WEIGHTS;
    const mkWeights = {
      color: Math.max(0, Math.min(100, Math.round(Number(rawMW.color ?? DEFAULT_MAKEUP_WEIGHTS.color)))),
      shape: Math.max(0, Math.min(100, Math.round(Number(rawMW.shape ?? DEFAULT_MAKEUP_WEIGHTS.shape)))),
      texture: Math.max(0, Math.min(100, Math.round(Number(rawMW.texture ?? DEFAULT_MAKEUP_WEIGHTS.texture)))),
      meta: Math.max(0, Math.min(100, Math.round(Number(rawMW.meta ?? DEFAULT_MAKEUP_WEIGHTS.meta)))),
    };
    const iconSz = (cfg && (cfg.icon_size === 'medium' || cfg.icon_size === 'large' || cfg.icon_size === 'small'))
      ? cfg.icon_size
      : (state.settings.icon_size || 'small');
    const fontSz = (cfg && (cfg.font_size === 'medium' || cfg.font_size === 'large' || cfg.font_size === 'small'))
      ? cfg.font_size
      : (state.settings.font_size || 'small');
    const consent = (cfg && typeof cfg.cloud_wardrobe_consent_accepted === 'boolean')
      ? cfg.cloud_wardrobe_consent_accepted
      : !!state.settings.cloud_wardrobe_consent_accepted;
    const uploadEnabled = (cfg && typeof cfg.cloud_wardrobe_upload_enabled === 'boolean')
      ? cfg.cloud_wardrobe_upload_enabled
      : (state.settings.cloud_wardrobe_upload_enabled !== false);

    state.settings.substitute_count = val;
    state.settings.display_image_mode = mode;
    state.settings.icon_size = iconSz;
    if (cfg && (cfg.record_mode === 'incremental' || cfg.record_mode === 'full')) {
      syncRecordModeUi(cfg.record_mode);
    }
    state.settings.font_size = fontSz;
    state.settings.match_weights = weights;
    state.settings.makeup_substitute_count = mkVal;
    state.settings.makeup_display_image_mode = mkMode;
    state.settings.makeup_match_weights = mkWeights;
    state.settings.cloud_wardrobe_consent_accepted = consent;
    state.settings.cloud_wardrobe_upload_enabled = uploadEnabled;
    const autoUpd = (cfg && typeof cfg.auto_update_enabled === 'boolean')
      ? cfg.auto_update_enabled
      : (state.settings.auto_update_enabled !== false);
    state.settings.auto_update_enabled = autoUpd;

    const updToggle = $('toggle-auto-update');
    if (updToggle) updToggle.checked = autoUpd;
    const cloudToggle = $('toggle-cloud-wardrobe-upload');
    if (cloudToggle) cloudToggle.checked = uploadEnabled;

    const valEl = $('val-sub-count');
    const slider = $('slider-sub-count');
    const decBtn = $('btn-sub-count-dec');
    const incBtn = $('btn-sub-count-inc');
    if (valEl) valEl.textContent = String(val);
    if (slider) slider.value = String(val);
    if (decBtn) decBtn.disabled = val <= 1;
    if (incBtn) incBtn.disabled = val >= 36;
    document.querySelectorAll('.setting-slider-scale [data-tick]').forEach((btn) => {
      btn.classList.toggle('active', Number(btn.dataset.tick) === val);
    });

    const modeSlider = $('slider-display-mode');
    if (modeSlider) modeSlider.value = mode === 'onbody' ? '1' : '0';
    document.querySelectorAll('[data-display-mode]').forEach((btn) => {
      btn.classList.toggle('active', btn.dataset.displayMode === mode);
    });

    const mkValEl = $('val-mk-sub-count');
    const mkSlider = $('slider-mk-sub-count');
    const mkDec = $('btn-mk-sub-dec');
    const mkInc = $('btn-mk-sub-inc');
    if (mkValEl) mkValEl.textContent = String(mkVal);
    if (mkSlider) mkSlider.value = String(mkVal);
    if (mkDec) mkDec.disabled = mkVal <= 1;
    if (mkInc) mkInc.disabled = mkVal >= 7;
    document.querySelectorAll('[data-mk-tick]').forEach((btn) => {
      btn.classList.toggle('active', Number(btn.dataset.mkTick) === mkVal);
    });

    const mkModeSlider = $('slider-mk-display-mode');
    if (mkModeSlider) mkModeSlider.value = mkMode === 'onbody' ? '1' : '0';
    document.querySelectorAll('[data-mk-display-mode]').forEach((btn) => {
      btn.classList.toggle('active', btn.dataset.mkDisplayMode === mkMode);
    });

    const wSum = weights.tag + weights.coord + weights.official_tags + weights.rarity;
    [
      ['tag', 'slider-w-tag', 'val-w-tag'],
      ['coord', 'slider-w-coord', 'val-w-coord'],
      ['official_tags', 'slider-w-official-tags', 'val-w-official-tags'],
      ['rarity', 'slider-w-rarity', 'val-w-rarity'],
    ].forEach(([k, sId, vId]) => {
      const n = weights[k];
      const pct = wSum > 0 ? Math.round((n / wSum) * 100) : 0;
      const sEl = $(sId);
      const vEl = $(vId);
      if (sEl) sEl.value = String(n);
      if (vEl) vEl.textContent = `${n}（${pct}%）`;
    });

    const mwSum = mkWeights.color + mkWeights.shape + mkWeights.texture + mkWeights.meta;
    [
      ['color', 'slider-mw-color', 'val-mw-color'],
      ['shape', 'slider-mw-shape', 'val-mw-shape'],
      ['texture', 'slider-mw-texture', 'val-mw-texture'],
      ['meta', 'slider-mw-meta', 'val-mw-meta'],
    ].forEach(([k, sId, vId]) => {
      const n = mkWeights[k];
      const pct = mwSum > 0 ? Math.round((n / mwSum) * 100) : 0;
      const sEl = $(sId);
      const vEl = $(vId);
      if (sEl) sEl.value = String(n);
      if (vEl) vEl.textContent = `${n}（${pct}%）`;
    });

    applyIconSize(iconSz);
    applyFontSize(fontSz);
    if (typeof syncCodeGateUi === 'function') syncCodeGateUi();
    if (typeof syncRoGateUi === 'function') syncRoGateUi();
  }

  let _saveSettingsTimer = null;
  function commitAppSettings(patch, immediate) {
    const prevClothMode = state.settings.display_image_mode;
    const prevMkMode = state.settings.makeup_display_image_mode;
    const next = Object.assign({}, state.settings, patch || {});
    if (patch && patch.match_weights) {
      next.match_weights = Object.assign({}, state.settings.match_weights, patch.match_weights);
    }
    if (patch && patch.makeup_match_weights) {
      next.makeup_match_weights = Object.assign({}, state.settings.makeup_match_weights, patch.makeup_match_weights);
    }
    applyAppSettings(next);
    if (state.settings.display_image_mode !== prevClothMode || state.settings.makeup_display_image_mode !== prevMkMode) {
      if (state.codeHelper.analysis) refreshOutfitGridByScope('helper');
      if (state.warehouse.viewAnalysis) refreshOutfitGridByScope('wh');
      if (state.randomOutfit && state.randomOutfit.data) renderRandomOutfitResult(state.randomOutfit.data);
      if (state.settings.display_image_mode !== prevClothMode && $('wardrobe-grid') && $('wardrobe-grid').children.length) {
        loadGallery(false);
      }
      if (state.settings.makeup_display_image_mode !== prevMkMode && $('makeup-grid') && $('makeup-grid').children.length) {
        loadMakeupGallery(false);
      }
    }
    clearTimeout(_saveSettingsTimer);
    const run = async () => {
      const a = api();
      if (!a || typeof a.save_app_settings !== 'function') return;
      try {
        await a.save_app_settings({
          substitute_count: state.settings.substitute_count,
          display_image_mode: state.settings.display_image_mode,
          icon_size: state.settings.icon_size,
          font_size: state.settings.font_size,
          match_weights: state.settings.match_weights,
          makeup_substitute_count: state.settings.makeup_substitute_count,
          makeup_display_image_mode: state.settings.makeup_display_image_mode,
          makeup_match_weights: state.settings.makeup_match_weights,
          cloud_wardrobe_consent_accepted: state.settings.cloud_wardrobe_consent_accepted,
          cloud_wardrobe_upload_enabled: state.settings.cloud_wardrobe_upload_enabled,
        });
      } catch (e) {
        console.error('Save settings failed:', e);
      }
    };
    if (immediate) {
      run();
    } else {
      _saveSettingsTimer = setTimeout(run, 160);
    }
  }

  function commitSubstituteCount(nextVal, immediate) {
    const val = Math.max(1, Math.min(36, Number(nextVal) || 10));
    commitAppSettings({ substitute_count: val }, immediate);
  }

  function renderSubTargetBar(it) {
    const bar = $('sub-target-bar');
    if (!bar) return;
    const isMk = !!it.is_makeup;
    const statusCls = it.match_status === 'yellow' ? 'yellow' : 'red';
    const useOnbody = isMk
      ? (state.settings.makeup_display_image_mode !== 'icon')
      : (state.settings.display_image_mode === 'onbody');
    const onbodyUrl = it.onbody_url || (isMk ? `/images/makeup_details/${it.id_str}.webp` : (it.base_id ? `/images/details/${it.base_id}.webp` : ''));
    const fallbackThumb = it.thumb_url || '';

    let visualHtml = '';
    if (useOnbody && onbodyUrl) {
      const mainImg = `<img class="onbody-img" src="${escapeAttr(safeUrl(onbodyUrl))}" data-fb="${escapeAttr(safeUrl(fallbackThumb))}" data-fb-mode="contain" alt="">`;
      const insetIcon = !isMk && fallbackThumb ? `<img class="sub-inset-icon" src="${escapeAttr(safeUrl(fallbackThumb))}" alt="">` : '';
      visualHtml = `<div class="sub-target-onbody status-${statusCls}">${mainImg}${insetIcon}</div>`;
    } else {
      const thumbImg = fallbackThumb
        ? `<img src="${escapeAttr(safeUrl(fallbackThumb))}" alt="">`
        : `<div class="tile-thumb-fallback">${escapeHtml(it.category_short ? tCat(it.category_short) : '?')}</div>`;
      visualHtml = `<div class="sub-target-thumb-wrap status-${statusCls}">${thumbImg}</div>`;
    }
    const metaParts = [];
    if (it.rarity_str) metaParts.push(escapeHtml(it.rarity_str));
    metaParts.push(escapeHtml(it.category_name || ''));
    if (it.variant_label) metaParts.push(escapeHtml(tVariantTag(it.variant_label)));
    if (it.suit_name) metaParts.push(`《${escapeHtml(it.suit_name)}》`);

    const tagPills = [];
    if (it.style_zh) tagPills.push(`<span class="hover-tag-pill is-style">${escapeHtml(it.style_zh)}</span>`);
    (it.tags_zh || []).forEach((tg) => {
      tagPills.push(`<span class="hover-tag-pill">${escapeHtml(tg)}</span>`);
    });

    const targetDots = [];
    if (it.is_dyed && it.dye_groups) {
      const seen = new Set();
      it.dye_groups.forEach((g) => {
        (g.swatches || []).forEach((sw) => {
          if (sw.hex && !seen.has(sw.hex) && targetDots.length < 6) {
            seen.add(sw.hex);
            targetDots.push(`<i class="hover-swatch-dot" style="background:${safeHexColor(sw.hex)};" title="${escapeAttr(g.palette_name || '')}"></i>`);
          }
        });
      });
    }
    const swatchesHtml = targetDots.length
      ? `<div class="sub-target-swatches"><span>${escapeHtml(t('sub.target_dye'))}</span>${targetDots.join('')}</div>`
      : '';

    bar.innerHTML = `
      ${visualHtml}
      <div class="sub-target-info">
        <div class="sub-target-top">
          <span class="sub-target-name">${escapeHtml(it.name || '')}</span>
          <span class="sub-status-pill ${statusCls}">${escapeHtml(it.match_label || (statusCls === 'yellow' ? t('code_helper.missing_dye') : t('common.unowned')))}</span>
        </div>
        <div class="sub-target-meta">${metaParts.filter(Boolean).join(' · ')}</div>
        ${tagPills.length ? `<div class="hover-tags-row" style="margin-top:1px;">${tagPills.join('')}</div>` : ''}
        ${swatchesHtml}
      </div>
      <button class="btn btn-secondary btn-sm" type="button" data-sub-open-detail="${escapeHtml(it.base_id || it.id_str || '')}" data-sub-is-makeup="${isMk ? '1' : '0'}">${escapeHtml(t('common.show_more_detail'))}</button>
    `;
  }

  function renderSubstituteResults(res) {
    const bodyEl = $('sub-body');
    const poolMeta = $('sub-pool-meta');
    if (!bodyEl) return;

    if (!res || !res.ok) {
      if (poolMeta) poolMeta.textContent = '';
      bodyEl.innerHTML = `<div class="code-empty-hint"><p>${escapeHtml((res && res.error) || t('sub.fail'))}</p></div>`;
      return;
    }

    const isMk = !!(res.is_makeup || (state.subModal.targetItem && state.subModal.targetItem.is_makeup));
    const rawItems = res.items || [];
    const totalCand = Number(res.total_candidates || 0);
    if (poolMeta) {
      poolMeta.textContent = totalCand > 0
        ? `${escapeHtml(t('sub.pool_meta', { pool: t(isMk ? 'sub.pool_mk' : 'sub.pool_cloth'), total: totalCand, top: rawItems.length }))}`
        : (isMk ? t('sub.empty_mk') : t('sub.empty_cloth'));
    }

    const scope = state.subModal.scope || 'helper';
    const adoptions = scope === 'wh' ? (state.warehouse.viewAdoptions || {}) : (state.codeHelper.adoptions || {});
    const adoptedRec = adoptions[state.subModal.targetKey] || null;
    const adoptedBaseId = adoptedRec ? adoptedRec.sub_base_id : '';

    let items = rawItems.slice();
    if (adoptedBaseId) {
      const idx = items.findIndex((x) => x.base_id === adoptedBaseId);
      if (idx > 0) {
        const [picked] = items.splice(idx, 1);
        items.unshift(picked);
      } else if (idx === -1 && adoptedRec) {
        items.unshift({
          rank: 0,
          id_str: adoptedRec.sub_id,
          base_id: adoptedRec.sub_base_id,
          name: adoptedRec.sub_name,
          variant_type: 'base',
          variant_label: adoptedRec.sub_variant_label || '原色',
          variant_stamp: adoptedRec.sub_variant_stamp || '',
          rarity_str: '',
          style_zh: '',
          tags_zh: [],
          thumb_url: adoptedRec.sub_thumb_url || '',
          onbody_url: adoptedRec.sub_onbody_url || (adoptedRec.sub_base_id ? `/images/details/${adoptedRec.sub_base_id}.webp` : ''),
          match_pct: adoptedRec.match_pct || 0,
          dye_advice_text: adoptedRec.sub_dye_advice_text || '',
          reasons: [],
        });
      }
    }

    const blocks = [];
    if (res.self_dye_hint) {
      blocks.push(`<div class="sub-self-fallback">${escapeHtml(res.self_dye_hint)}</div>`);
    }

    if (!items.length) {
      blocks.push(`
        <div class="code-empty-hint">
          <span class="title-star">✦</span>
          <p>${escapeHtml(res.message || t('sub.empty_cloth'))}</p>
        </div>
      `);
      bodyEl.innerHTML = blocks.join('');
      return;
    }

    const useOnbody = isMk
      ? (state.settings.makeup_display_image_mode !== 'icon')
      : (state.settings.display_image_mode === 'onbody');

    const slotLabelMap = {
      overall: t('sub.slot_overall'),
      shape: t('sub.slot_shape'),
      color: t('sub.slot_color'),
      attr: t('sub.slot_attr'),
      sem: t('sub.slot_sem'),
      geo: t('sub.slot_geo'),
      dye: t('sub.slot_dye'),
    };
    const slotDescMap = {
      overall: t('sub.slot_overall_desc'),
      shape: t('sub.slot_shape_desc'),
      color: t('sub.slot_color_desc'),
      attr: t('sub.slot_attr_desc'),
      sem: t('sub.slot_sem_desc'),
      geo: t('sub.slot_geo_desc'),
      dye: t('sub.slot_dye_desc'),
    };
    const slotShortMap = {
      overall: t('sub.slot_overall_s'),
      shape: t('sub.slot_shape_s'),
      color: t('sub.slot_color_s'),
      attr: t('sub.slot_attr_s'),
      sem: t('sub.slot_sem_s'),
      geo: t('sub.slot_geo_s'),
      dye: t('sub.slot_dye_s'),
    };

    function _renderSubCard(sub, listIdx) {
      const isAdopted = !!(adoptedBaseId && sub.base_id === adoptedBaseId);
      const rankCls = isAdopted || sub.rank === 1 ? 'sub-rank top1' : 'sub-rank';
      const scoreCls = sub.match_pct >= 84 ? 'sub-score-badge high' : (sub.match_pct >= 74 ? 'sub-score-badge mid' : 'sub-score-badge');
      const stampCls = sub.variant_type === 'glow_up' ? 'glow' : 'evo';
      const stampHtml = sub.variant_stamp
        ? `<span class="tile-variant-stamp ${stampCls}">${escapeHtml(sub.variant_stamp)}</span>`
        : '';
      const obUrl = sub.onbody_url || (isMk ? `/images/makeup_details/${sub.id_str}.webp` : (sub.base_id ? `/images/details/${sub.base_id}.webp` : ''));
      const fbUrl = sub.thumb_url || '';

      let thumbBoxHtml = '';
      if (sub.kind === 'two_for_one' && Array.isArray(sub.pair_items) && sub.pair_items.length >= 2) {
        const pImgs = sub.pair_items.slice(0, 2).map((pi) => pi.thumb_url
          ? `<img class="sub-pair-img" src="${escapeAttr(safeUrl(pi.thumb_url))}" loading="lazy" alt="" title="${escapeAttr(pi.name || '')}">`
          : '<div class="tile-thumb-fallback">?</div>'
        ).join('');
        thumbBoxHtml = `<div class="sub-pair-wrap">${pImgs}</div>`;
      } else if (sub.kind === 'combo' && Array.isArray(sub.pair_items) && sub.pair_items.length >= 2) {
        const mImg = sub.pair_items[0].thumb_url ? `<img src="${escapeAttr(safeUrl(sub.pair_items[0].thumb_url))}" loading="lazy" alt="">` : '<div class="tile-thumb-fallback">?</div>';
        const sImg = sub.pair_items[1].thumb_url ? `<img class="sub-combo-inset" src="${escapeAttr(safeUrl(sub.pair_items[1].thumb_url))}" loading="lazy" alt="" title="${escapeAttr(sub.pair_items[1].name || '')}">` : '';
        thumbBoxHtml = `<div class="sub-thumb-wrap sub-combo-wrap">${mImg}${sImg}${stampHtml}</div>`;
      } else if (useOnbody && obUrl) {
        const mainImg = `<img class="onbody-img" src="${escapeAttr(safeUrl(obUrl))}" loading="lazy" data-fb="${escapeAttr(safeUrl(fbUrl))}" data-fb-mode="contain" alt="">`;
        const insetIcon = !isMk && fbUrl ? `<img class="sub-inset-icon" src="${escapeAttr(safeUrl(fbUrl))}" loading="lazy" alt="">` : '';
        thumbBoxHtml = `<div class="sub-onbody-wrap">${mainImg}${insetIcon}${stampHtml}</div>`;
      } else {
        const iconImg = fbUrl ? `<img src="${escapeAttr(safeUrl(fbUrl))}" loading="lazy" alt="">` : '<div class="tile-thumb-fallback">?</div>';
        thumbBoxHtml = `<div class="sub-thumb-wrap">${iconImg}${stampHtml}</div>`;
      }

      const kindBadgeHtml = sub.kind === 'cross'
        ? `<span class="sub-kind-badge is-cross">${escapeHtml(t('sub.badge_cross'))}</span>`
        : (sub.kind === 'one_for_two'
          ? `<span class="sub-kind-badge is-1for2">${escapeHtml(t('sub.badge_1for2'))}</span>`
          : (sub.kind === 'two_for_one'
            ? `<span class="sub-kind-badge is-2for1">${escapeHtml(t('sub.badge_2for1'))}</span>`
            : (sub.kind === 'combo'
              ? `<span class="sub-kind-badge is-combo">${escapeHtml(t('sub.badge_combo'))}</span>`
              : '')));

      const inSlotsHtml = (!isMk && Array.isArray(sub.in_slots) && sub.in_slots.length > 1)
        ? `<span class="sub-cross-slots-badge">${escapeHtml(sub.in_slots.map((sk) => slotShortMap[sk] || sk).join('·'))}</span>`
        : '';

      const metaItems = [];
      if (sub.rarity_str) metaItems.push(escapeHtml(sub.rarity_str));
      if (sub.style_zh) metaItems.push(`<span class="hover-tag-pill is-style">${escapeHtml(sub.style_zh)}</span>`);
      (sub.tags_zh || []).slice(0, 4).forEach((tg) => {
        metaItems.push(`<span class="hover-tag-pill">${escapeHtml(tg)}</span>`);
      });

      const dyeBoxHtml = sub.dye_advice_text
        ? `<div class="sub-dye-text">${escapeHtml(sub.dye_advice_text)}</div>`
        : '';
      const reasonsHtml = (sub.reasons || []).map((r) => `<span class="sub-reason-chip">${escapeHtml(r)}</span>`).join('');
      const adoptedTagHtml = isAdopted ? `<span class="sub-adopted-tag">${escapeHtml(t('sub.adopted'))}</span>` : '';
      const displayName = (sub.kind === 'two_for_one' && Array.isArray(sub.pair_items) && sub.pair_items.length >= 2)
        ? `${sub.pair_items[0].name} + ${sub.pair_items[1].name}`
        : (sub.kind === 'combo' && Array.isArray(sub.pair_items) && sub.pair_items.length >= 2)
          ? `${sub.pair_items[0].name} + ${sub.pair_items[1].name}`
          : sub.name;

      return `
        <div class="sub-card${isAdopted ? ' is-adopted' : ''}" data-sub-base-id="${escapeHtml(sub.base_id)}" data-sub-is-makeup="${isMk ? '1' : '0'}" data-sub-idx="${listIdx}">
          <div class="${rankCls}">${isAdopted ? '★' : `#${sub.rank || listIdx + 1}`}</div>
          ${thumbBoxHtml}
          <div class="sub-info">
            <div class="sub-name-row">
              <span class="sub-name">${escapeHtml(displayName)}</span>
              ${kindBadgeHtml}
              ${inSlotsHtml}
              <span class="sub-form-pill">${escapeHtml(t('common.available_variant', { label: tVariantTag(sub.variant_label) }))}</span>
              ${adoptedTagHtml}
            </div>
            <div class="sub-meta-line">${metaItems.join(' ')}</div>
            ${dyeBoxHtml}
            ${reasonsHtml ? `<div class="sub-reasons-row">${reasonsHtml}</div>` : ''}
          </div>
          <div class="sub-score-col">
            ${sub.match_pct ? `<span class="${scoreCls}">${sub.match_pct}%</span>` : ''}
            <button class="sub-adopt-btn${isAdopted ? ' is-adopted' : ''}" type="button" data-sub-adopt="${escapeHtml(sub.base_id)}">${isAdopted ? t('sub.adopted') : t('sub.adopt')}</button>
          </div>
        </div>
      `;
    }

    if (Array.isArray(res.custom_hints) && res.custom_hints.length) {
      blocks.push(`<div class="sub-custom-hints">${res.custom_hints.map((h) => `<span class="sub-custom-hint-chip">✦ ${escapeHtml(h)}</span>`).join('')}</div>`);
    }

    const slots = !isMk && Array.isArray(res.slots) && res.slots.length ? res.slots : null;
    const comboItems = !isMk && Array.isArray(res.combo_items) ? res.combo_items : [];

    if (slots) {
      const expandedMap = state.subModal.expandedSlots || { overall: true };
      const allRendered = [];
      slots.forEach((slot) => {
        const sItems = slot.items || [];
        if (!sItems.length) return;
        const isExp = !!expandedMap[slot.key];
        const cards = sItems.map((sub, idx) => {
          const globalIdx = allRendered.length;
          allRendered.push(sub);
          return _renderSubCard(sub, globalIdx);
        }).join('');
        let comboSectionHtml = '';
        if (slot.key === 'overall' && comboItems.length) {
          const cCards = comboItems.map((sub) => {
            const globalIdx = allRendered.length;
            allRendered.push(sub);
            return _renderSubCard(sub, globalIdx);
          }).join('');
          comboSectionHtml = `
            <div class="sub-combo-section">
              <div class="sub-combo-head">${escapeHtml(t('sub.combo_fallback_title'))}</div>
              <div class="sub-list">${cCards}</div>
            </div>
          `;
        }
        blocks.push(`
          <div class="sub-slot-group${isExp ? ' is-open' : ''}" data-slot-key="${escapeHtml(slot.key)}">
            <button class="sub-slot-header" type="button" data-slot-toggle="${escapeHtml(slot.key)}">
              <span class="sub-slot-title">${escapeHtml(slotLabelMap[slot.key] || slot.key)}</span>
              <span class="sub-slot-desc">${escapeHtml(slotDescMap[slot.key] || '')}</span>
              <span class="sub-slot-cnt mono">${sItems.length}</span>
              <span class="sub-slot-caret">${isExp ? '▾' : '▸'}</span>
            </button>
            <div class="sub-slot-body${isExp ? '' : ' hidden'}">
              <div class="sub-list">${cards}</div>
              ${comboSectionHtml}
            </div>
          </div>
        `);
      });
      bodyEl.innerHTML = blocks.join('');
      state.subModal.renderedItems = allRendered;
    } else {
      const cardsHtml = items.map((sub, listIdx) => _renderSubCard(sub, listIdx)).join('');
      blocks.push(`<div class="sub-list">${cardsHtml}</div>`);
      bodyEl.innerHTML = blocks.join('');
      state.subModal.renderedItems = items;
    }
  }

  async function _fetchSubstituteResults(seq, targetItem, isMk, partnerItem, refreshSeed) {
    const bodyEl = $('sub-body');
    const loadingBar = $('sub-loading-bar');
    const a = api();
    if (!a || typeof a.recommend_substitutes !== 'function') {
      if (loadingBar) loadingBar.classList.add('hidden');
      if (bodyEl) bodyEl.innerHTML = `<div class="code-empty-hint"><p>${escapeHtml(t('sub.api_err'))}</p></div>`;
      return;
    }
    try {
      const reqCount = isMk ? state.settings.makeup_substitute_count : state.settings.substitute_count;
      const res = await a.recommend_substitutes(targetItem, reqCount, refreshSeed || 0, partnerItem || null);
      if (seq !== state.subModal.seq) return;
      if (loadingBar) loadingBar.classList.add('hidden');
      state.subModal.lastRes = res;
      if (res && res.refresh_cycled) {
        showToast(t('sub.refresh_cycled'));
      }
      renderSubstituteResults(res);
    } catch (err) {
      if (seq !== state.subModal.seq) return;
      if (loadingBar) loadingBar.classList.add('hidden');
      if (bodyEl) bodyEl.innerHTML = `<div class="code-empty-hint"><p>${escapeHtml(t('sub.calc_err', { err: err && err.message ? err.message : err }))}</p></div>`;
    }
  }

  async function openSubstituteModal(targetItem, scope) {
    const overlay = $('sub-overlay');
    const bodyEl = $('sub-body');
    const loadingBar = $('sub-loading-bar');
    const poolMeta = $('sub-pool-meta');
    const refreshBtn = $('btn-sub-refresh');
    if (!overlay || !bodyEl) return;

    const seq = ++state.subModal.seq;
    state.subModal.scope = scope || 'helper';
    state.subModal.targetKey = `${targetItem.is_makeup ? 'm' : 'c'}_${targetItem.id_str}`;
    state.subModal.targetItem = targetItem;
    state.subModal.lastRes = null;
    state.subModal.renderedItems = [];
    state.subModal.refreshSeed = 0;
    state.subModal.expandedSlots = { overall: true };

    // Detect partner Top/Bottom if both are missing for C2 one_for_two
    let partnerItem = null;
    const isMk = !!targetItem.is_makeup;
    if (!isMk && (Number(targetItem.cloth_type) === 30 || Number(targetItem.cloth_type) === 41)) {
      const analysis = scope === 'wh' ? state.warehouse.viewAnalysis : state.codeHelper.analysis;
      const otherCt = Number(targetItem.cloth_type) === 30 ? 41 : 30;
      const cand = ((analysis && analysis.clothes_items) || []).find(
        (x) => Number(x.cloth_type) === otherCt && !x.is_hidden_in_outfit && (x.match_status === 'red' || x.match_status === 'yellow')
      );
      if (cand) partnerItem = cand;
    }
    state.subModal.partnerItem = partnerItem;
    hideOutfitHoverCard();

    const titleEl = $('sub-modal-title');
    if (titleEl) titleEl.textContent = isMk ? t('sub.mk_title') : t('sub.title');
    if (refreshBtn) refreshBtn.classList.toggle('hidden', isMk);
    if (poolMeta) poolMeta.textContent = '';
    renderSubTargetBar(targetItem);
    bodyEl.innerHTML = '';
    if (loadingBar) loadingBar.classList.remove('hidden');
    overlay.classList.remove('hidden');

    await _fetchSubstituteResults(seq, targetItem, isMk, partnerItem, 0);
  }

  function closeSubstituteModal() {
    state.subModal.seq++;
    state.subModal.targetItem = null;
    state.subModal.partnerItem = null;
    state.subModal.lastRes = null;
    state.subModal.renderedItems = [];
    state.subModal.refreshSeed = 0;
    state.subModal.expandedSlots = { overall: true };
    const overlay = $('sub-overlay');
    if (overlay) overlay.classList.add('hidden');
    const loadingBar = $('sub-loading-bar');
    if (loadingBar) loadingBar.classList.add('hidden');
  }

  async function saveCustomOutfitFromScope(scope) {
    const a = api();
    if (!a || typeof a.save_custom_warehouse_outfit_code !== 'function') {
      showToast(t('wh.custom_api_err'));
      return;
    }
    const isWh = scope === 'wh';
    const analysis = isWh ? state.warehouse.viewAnalysis : state.codeHelper.analysis;
    const code = isWh ? state.warehouse.viewCode : state.codeHelper.currentCode;
    const adoptions = isWh ? state.warehouse.viewAdoptions : state.codeHelper.adoptions;
    const customId = isWh ? (state.warehouse.viewCustomId || '') : '';
    const repCnt = Object.keys(adoptions || {}).length;
    if (!analysis || !code || repCnt === 0) return;

    const res = await a.save_custom_warehouse_outfit_code({
      code,
      analysis,
      replacements: adoptions,
      custom_id: customId,
    });
    if (res && res.ok) {
      if (isWh && res.item && res.item.id) {
        state.warehouse.viewCustomId = res.item.id;
      }
      showToast(res.updated ? t('wh.custom_saved_cnt', { n: repCnt }) : t('wh.custom_saved_new', { n: repCnt }));
      loadWarehouse();
    } else {
      showToast((res && res.error) || t('wh.custom_save_fail'));
    }
  }

  // ==================== Python 推送事件入口 ====================
  window.__nikki_on_progress = (pct, text, busy) => renderProgress(pct, text, busy);
  window.__nikki_on_makeup_progress = (pct, text, busy) => renderMakeupProgress(pct, text, busy);
  window.__nikki_on_stats = (s) => renderStats(s);
  window.__nikki_on_toast = (msg) => showToast(msg);
  window.__nikki_on_nav = (nav) => switchNav(nav);
  window.__nikki_on_ball_state = (visible) => {
    $('ball-status-dot').classList.toggle('on', !!visible);
    $('ball-toggle-text').textContent = visible ? t('ball.hide') : t('ball.show');
  };
  window.__nikki_reload_gallery = (source) => {
    if (source) {
      state.source = source;
      document.querySelectorAll('#page-wardrobe .seg-btn').forEach((b) => {
        b.classList.toggle('active', b.dataset.source === source);
      });
    }
    state.page = 0;
    loadGallery(true);
  };
  window.__nikki_reload_makeup = (source) => {
    if (source) {
      state.mkSource = source;
      document.querySelectorAll('#page-makeup .seg-btn').forEach((b) => {
        b.classList.toggle('active', b.dataset.mkSource === source);
      });
    }
    state.mkPage = 0;
    loadMakeupGallery(true);
  };
  window.__nikki_on_record_mode_change = (mode) => {
    state.recordMode = mode === 'incremental' ? 'incremental' : 'full';
  };
  window.__nikki_reload_compendium = () => {
    if (state.nav === 'compendium') loadCompendium();
  };

  // ==================== 事件绑定 ====================
  function bindEvents() {
    document.querySelectorAll('.nav-item').forEach((btn) => {
      btn.addEventListener('click', () => switchNav(btn.dataset.nav));
    });

    $('btn-toggle-ball').addEventListener('click', async () => {
      const a = api();
      if (!a) return;
      const visible = await a.toggle_ball();
      window.__nikki_on_ball_state(visible);
    });

    let confirmResolve = null;
    function openConfirmModal(title, htmlBody, okText) {
      $('confirm-title').textContent = title;
      $('confirm-body').innerHTML = htmlBody;
      $('btn-confirm-ok').textContent = okText || t('common.confirm_ok');
      $('confirm-overlay').classList.remove('hidden');
      return new Promise((resolve) => {
        confirmResolve = resolve;
      });
    }
    window.__nikki_confirm = openConfirmModal;
    function closeConfirmModal(val) {
      $('confirm-overlay').classList.add('hidden');
      if (confirmResolve) {
        const fn = confirmResolve;
        confirmResolve = null;
        fn(val);
      }
    }
    $('btn-confirm-cancel').addEventListener('click', () => closeConfirmModal(false));
    $('btn-confirm-ok').addEventListener('click', () => closeConfirmModal(true));
    $('confirm-overlay').addEventListener('click', (e) => {
      if (e.target === $('confirm-overlay')) closeConfirmModal(false);
    });

    const manualBtn = $('btn-open-manual-entry');
    if (manualBtn) manualBtn.addEventListener('click', () => openManualEntryModal(''));
    const mkManualBtn = $('btn-open-makeup-manual-entry');
    if (mkManualBtn) mkManualBtn.addEventListener('click', () => openManualEntryModal('__ALL_MAKEUPS__'));

    // 妆容室筛选与分页
    document.querySelectorAll('#page-makeup .seg-btn').forEach((btn) => {
      btn.addEventListener('click', () => {
        state.mkSource = btn.dataset.mkSource;
        state.mkPage = 0;
        document.querySelectorAll('#page-makeup .seg-btn').forEach((b) => {
          b.classList.toggle('active', b.dataset.mkSource === state.mkSource);
        });
        loadMakeupGallery(false);
      });
    });
    $('mk-filter-cat').addEventListener('change', (e) => {
      state.mkCat = e.target.value;
      state.mkPage = 0;
      loadMakeupGallery(false);
    });
    $('btn-open-makeup-filter').addEventListener('click', () => openFilterModal('makeup'));
    let mkSearchTimer = null;
    $('mk-filter-search').addEventListener('input', (e) => {
      state.mkSearch = e.target.value.trim();
      state.mkPage = 0;
      clearTimeout(mkSearchTimer);
      mkSearchTimer = setTimeout(() => loadMakeupGallery(false), 160);
    });
    $('btn-reset-mk-filter').addEventListener('click', () => {
      state.mkCat = '全部';
      state.mkRarities = [];
      state.mkStyles = [];
      state.mkSourceGroups = [];
      state.mkSearch = '';
      state.mkPage = 0;
      $('mk-filter-cat').value = '全部';
      $('mk-filter-search').value = '';
      renderActiveFilterBar('makeup');
      loadMakeupGallery(false);
    });
    $('btn-refresh-makeup').addEventListener('click', () => loadMakeupGallery(true));
    if ($('btn-rematch-unmatched-makeups')) {
      $('btn-rematch-unmatched-makeups').addEventListener('click', async () => {
        const a = api();
        const btn = $('btn-rematch-unmatched-makeups');
        if (!a || !btn || btn.disabled || typeof a.rematch_unmatched_makeups !== 'function') return;
        btn.disabled = true;
        btn.dataset.running = '1';
        const oldText = btn.textContent;
        btn.textContent = t('unmatched.rematching');
        showToast(t('unmatched.rematch_mk_run'));
        try {
          const res = await a.rematch_unmatched_makeups();
          if (res && res.ok) {
            showToast(res.message || t('unmatched.rematch_mk_done'));
            await loadMakeupGallery(true);
            loadStats();
            if (typeof loadAccounts === 'function') loadAccounts();
          } else {
            showToast((res && res.error) || t('unmatched.rematch_mk_fail'));
          }
        } catch (err) {
          showToast(t('unmatched.rematch_mk_err', { err }));
        } finally {
          delete btn.dataset.running;
          btn.textContent = oldText;
          btn.disabled = Number($('mk-cnt-unmatched')?.textContent || '0') <= 0;
        }
      });
    }
    $('btn-mk-prev-page').addEventListener('click', () => {
      if (state.mkPage > 0) {
        state.mkPage--;
        $('makeup-grid-wrap').scrollTop = 0;
        loadMakeupGallery(false);
      }
    });
    $('btn-mk-next-page').addEventListener('click', () => {
      if (state.mkPage < state.mkTotalPages - 1) {
        state.mkPage++;
        $('makeup-grid-wrap').scrollTop = 0;
        loadMakeupGallery(false);
      }
    });
    const mkPageSizeSel = $('makeup-page-size');
    if (mkPageSizeSel) {
      mkPageSizeSel.value = String(state.mkPageSize);
      mkPageSizeSel.addEventListener('change', () => {
        const nextSize = Number(mkPageSizeSel.value);
        if (!MAKEUP_PAGE_SIZE_OPTIONS.includes(nextSize)) return;
        state.mkPageSize = nextSize;
        writeStoredPageSize('nikki_ps_makeup', nextSize);
        state.mkPage = 0;
        $('makeup-grid-wrap').scrollTop = 0;
        loadMakeupGallery(false);
      });
    }
    const doMkJump = () => {
      const target = parseJumpPage($('makeup-page-jump'), state.mkTotalPages);
      if (target === null || target === state.mkPage) return;
      state.mkPage = target;
      $('makeup-grid-wrap').scrollTop = 0;
      loadMakeupGallery(false);
    };
    if ($('btn-mk-page-jump')) $('btn-mk-page-jump').addEventListener('click', doMkJump);
    if ($('makeup-page-jump')) {
      $('makeup-page-jump').addEventListener('keydown', (e) => {
        if (e.key === 'Enter') doMkJump();
      });
    }
    const handleSharedCardInteraction = async (e, reloadFn) => {
      const qEditBtn = e.target.closest('[data-quick-edit-id]');
      if (qEditBtn) {
        e.stopPropagation();
        openManualItemEditor(qEditBtn.dataset.quickEditKind || 'cloth', qEditBtn.dataset.quickEditId);
        return true;
      }
      const favBtn = e.target.closest('[data-fav-kind]');
      if (favBtn) {
        e.stopPropagation();
        const res = await api()?.toggle_item_favorite(favBtn.dataset.favKind, favBtn.dataset.favId);
        if (res && res.ok) {
          favBtn.classList.toggle('is-fav', !!res.favorited);
          favBtn.textContent = res.favorited ? '★' : '☆';
          favBtn.title = t(res.favorited ? 'fav.remove' : 'fav.add');
          showToast(t(res.favorited ? 'fav.saved_toast' : 'fav.removed_toast'));
        }
        return true;
      }
      const expBtn = e.target.closest('[data-expand-source]');
      if (expBtn) {
        e.stopPropagation();
        const txtEl = expBtn.parentElement && expBtn.parentElement.querySelector('.unowned-source-text');
        if (txtEl) {
          const isExp = txtEl.classList.toggle('is-expanded');
          expBtn.textContent = t(isExp ? 'common.collapse' : 'common.expand');
        }
        return true;
      }
      const renEl = e.target.closest('[data-rename-kind]');
      if (renEl) {
        e.stopPropagation();
        const kind = renEl.dataset.renameKind;
        const id = renEl.dataset.renameId;
        const curCustom = renEl.dataset.renameVal || '';
        startInlineRename(renEl, curCustom || renEl.textContent || '', {
          placeholder: t('rename.custom_ph'),
          onSave: async (val) => {
            const res = await api()?.set_item_custom_name(kind, id, val);
            if (res && res.ok) {
              showToast(t(res.custom_name ? 'rename.saved' : 'rename.restored'));
              if (typeof reloadFn === 'function') reloadFn();
            }
          },
        });
        return true;
      }
      return false;
    };

    $('makeup-grid').addEventListener('click', async (e) => {
      if (await handleSharedCardInteraction(e, () => loadMakeupGallery(false))) return;
      const card = e.target.closest('.cloth-card, .unowned-row');
      if (!card) return;
      if (card.dataset.mkUnmatchedId) {
        openMakeupUnmatchedDetail(card.dataset.mkUnmatchedId);
      } else if (card.dataset.makeupId) {
        openMakeupDetail(card.dataset.makeupId);
      }
    });

    // 衣柜筛选
    document.querySelectorAll('#page-wardrobe .seg-btn').forEach((btn) => {
      btn.addEventListener('click', () => {
        const nextSrc = btn.dataset.source;
        if (nextSrc === 'unmatched' && state.source !== 'unmatched') {
          state.cat = '全部';
          state.rarities = [];
          state.tags = [];
          state.tagMode = 'any';
          state.search = '';
          $('filter-cat').value = '全部';
          $('filter-search').value = '';
          renderActiveFilterBar('wardrobe');
        }
        state.source = nextSrc;
        state.page = 0;
        document.querySelectorAll('#page-wardrobe .seg-btn').forEach((b) => {
          b.classList.toggle('active', b.dataset.source === nextSrc);
        });
        loadGallery(false);
      });
    });

    $('filter-cat').addEventListener('change', (e) => {
      state.cat = e.target.value;
      state.page = 0;
      loadGallery(false);
    });
    $('btn-open-wardrobe-filter').addEventListener('click', () => openFilterModal('wardrobe'));

    // 点击已选筛选快捷标签直接单项移除
    ['wardrobe-active-chips', 'makeup-active-chips', 'manual-active-chips'].forEach((boxId) => {
      const boxEl = $(boxId);
      if (!boxEl) return;
      boxEl.addEventListener('click', (e) => {
        const chip = e.target.closest('.active-chip');
        if (!chip) return;
        const sc = chip.dataset.rmScope;
        const sec = chip.dataset.rmSec;
        const val = chip.dataset.rmVal;
        if (sc === 'makeup') {
          if (sec === '1') state.mkRarities = state.mkRarities.filter((x) => x !== val);
          else if (sec === '3') state.mkSourceGroups = (state.mkSourceGroups || []).filter((x) => x !== val);
          else state.mkStyles = state.mkStyles.filter((x) => x !== val);
          state.mkPage = 0;
          renderActiveFilterBar('makeup');
          loadMakeupGallery(false);
        } else if (sc === 'manual') {
          if (sec === '1') _manualState.rarities = _manualState.rarities.filter((x) => x !== val);
          else _manualState.tags = _manualState.tags.filter((x) => x !== val);
          _manualState.page = 1;
          renderActiveFilterBar('manual');
          loadManualCatalog();
        } else {
          if (sec === '1') state.rarities = state.rarities.filter((x) => x !== val);
          else if (sec === '3') state.sourceGroups = (state.sourceGroups || []).filter((x) => x !== val);
          else state.tags = state.tags.filter((x) => x !== val);
          state.page = 0;
          renderActiveFilterBar('wardrobe');
          loadGallery(false);
        }
      });
    });

    // 合并多选筛选弹窗交互
    const toggleModalChip = (e) => {
      const chip = e.target.closest('.filter-chip');
      if (!chip) return;
      const sec = chip.dataset.chipSec;
      const val = chip.dataset.chipVal;
      const arr = sec === '1'
        ? state.filterModal.draftSec1
        : (sec === '3' ? state.filterModal.draftSec3 : state.filterModal.draftSec2);
      const idx = arr.indexOf(val);
      if (idx >= 0) arr.splice(idx, 1);
      else arr.push(val);
      renderFilterModalBody();
    };
    $('filter-sec1-grid').addEventListener('click', toggleModalChip);
    $('filter-sec2-grid').addEventListener('click', toggleModalChip);
    if ($('filter-sec3-grid')) $('filter-sec3-grid').addEventListener('click', toggleModalChip);
    $('btn-clear-sec1').addEventListener('click', () => {
      state.filterModal.draftSec1 = [];
      renderFilterModalBody();
    });
    $('btn-clear-sec2').addEventListener('click', () => {
      state.filterModal.draftSec2 = [];
      renderFilterModalBody();
    });
    if ($('btn-clear-sec3')) {
      $('btn-clear-sec3').addEventListener('click', () => {
        state.filterModal.draftSec3 = [];
        renderFilterModalBody();
      });
    }
    $('filter-tag-mode-wrap').addEventListener('click', (e) => {
      const btn = e.target.closest('.mini-mode-btn');
      if (!btn) return;
      state.filterModal.draftTagMode = btn.dataset.tagMode;
      renderFilterModalBody();
    });
    $('btn-modal-reset-filter').addEventListener('click', () => {
      state.filterModal.draftSec1 = [];
      state.filterModal.draftSec2 = [];
      state.filterModal.draftSec3 = [];
      state.filterModal.draftTagMode = 'any';
      renderFilterModalBody();
    });
    $('btn-modal-cancel-filter').addEventListener('click', closeFilterModal);
    $('btn-close-filter-modal').addEventListener('click', closeFilterModal);
    $('filter-overlay').addEventListener('click', (e) => {
      if (e.target === $('filter-overlay')) closeFilterModal();
    });
    $('btn-modal-apply-filter').addEventListener('click', () => {
      const fm = state.filterModal;
      if (fm.scope === 'makeup') {
        state.mkRarities = fm.draftSec1.slice();
        state.mkStyles = fm.draftSec2.slice();
        state.mkSourceGroups = (fm.draftSec3 || []).slice();
        state.mkPage = 0;
        renderActiveFilterBar('makeup');
        closeFilterModal();
        loadMakeupGallery(false);
      } else if (fm.scope === 'wh-item') {
        state.warehouse.itemRarities = fm.draftSec1.slice();
        state.warehouse.itemTags = fm.draftSec2.slice();
        state.warehouse.itemTagMode = fm.draftTagMode || 'any';
        state.warehouse.page = 0;
        closeFilterModal();
        loadWarehouse();
      } else if (fm.scope === 'manual') {
        _manualState.rarities = fm.draftSec1.slice();
        _manualState.tags = fm.draftSec2.slice();
        _manualState.tagMode = fm.draftTagMode || 'any';
        _manualState.page = 1;
        renderActiveFilterBar('manual');
        closeFilterModal();
        loadManualCatalog();
      } else {
        state.rarities = fm.draftSec1.slice();
        state.tags = fm.draftSec2.slice();
        state.sourceGroups = (fm.draftSec3 || []).slice();
        state.tagMode = fm.draftTagMode || 'any';
        state.page = 0;
        renderActiveFilterBar('wardrobe');
        closeFilterModal();
        loadGallery(false);
      }
    });

    let searchTimer = null;
    $('filter-search').addEventListener('input', (e) => {
      state.search = e.target.value.trim();
      state.page = 0;
      clearTimeout(searchTimer);
      searchTimer = setTimeout(() => loadGallery(false), 160);
    });

    $('btn-reset-filter').addEventListener('click', () => {
      state.cat = '全部';
      state.rarities = [];
      state.tags = [];
      state.sourceGroups = [];
      state.tagMode = 'any';
      state.search = '';
      state.page = 0;
      $('filter-cat').value = '全部';
      $('filter-search').value = '';
      renderActiveFilterBar('wardrobe');
      loadGallery(false);
    });
    $('btn-refresh-gallery').addEventListener('click', () => loadGallery(true));
    if ($('btn-rematch-unmatched-clothes')) {
      $('btn-rematch-unmatched-clothes').addEventListener('click', async () => {
        const a = api();
        const btn = $('btn-rematch-unmatched-clothes');
        if (!a || !btn || btn.disabled || typeof a.rematch_unmatched_clothes !== 'function') return;
        btn.disabled = true;
        btn.dataset.running = '1';
        const oldText = btn.textContent;
        btn.textContent = t('unmatched.rematching');
        showToast(t('unmatched.rematch_cloth_run'));
        try {
          const res = await a.rematch_unmatched_clothes();
          if (res && res.ok) {
            showToast(res.message || t('unmatched.rematch_cloth_done'));
            await loadGallery(true);
            loadStats();
            if (typeof loadAccounts === 'function') loadAccounts();
          } else {
            showToast((res && res.error) || t('unmatched.rematch_cloth_fail'));
          }
        } catch (err) {
          showToast(t('unmatched.rematch_cloth_err', { err }));
        } finally {
          delete btn.dataset.running;
          btn.textContent = oldText;
          btn.disabled = Number($('cnt-unmatched')?.textContent || '0') <= 0;
        }
      });
    }
    $('btn-prev-page').addEventListener('click', () => {
      if (state.page > 0) {
        state.page--;
        $('wardrobe-grid-wrap').scrollTop = 0;
        loadGallery(false);
      }
    });
    $('btn-next-page').addEventListener('click', () => {
      if (state.page < state.totalPages - 1) {
        state.page++;
        $('wardrobe-grid-wrap').scrollTop = 0;
        loadGallery(false);
      }
    });
    const wardrobePageSizeSel = $('wardrobe-page-size');
    if (wardrobePageSizeSel) {
      wardrobePageSizeSel.value = String(state.pageSize);
      wardrobePageSizeSel.addEventListener('change', () => {
        const nextSize = Number(wardrobePageSizeSel.value);
        if (!WARDROBE_PAGE_SIZE_OPTIONS.includes(nextSize)) return;
        state.pageSize = nextSize;
        writeStoredPageSize('nikki_ps_wardrobe', nextSize);
        state.page = 0;
        $('wardrobe-grid-wrap').scrollTop = 0;
        loadGallery(false);
      });
    }
    const doWardrobeJump = () => {
      const target = parseJumpPage($('wardrobe-page-jump'), state.totalPages);
      if (target === null || target === state.page) return;
      state.page = target;
      $('wardrobe-grid-wrap').scrollTop = 0;
      loadGallery(false);
    };
    if ($('btn-wardrobe-page-jump')) $('btn-wardrobe-page-jump').addEventListener('click', doWardrobeJump);
    if ($('wardrobe-page-jump')) {
      $('wardrobe-page-jump').addEventListener('keydown', (e) => {
        if (e.key === 'Enter') doWardrobeJump();
      });
    }

    $('wardrobe-grid').addEventListener('click', async (e) => {
      if (await handleSharedCardInteraction(e, () => loadGallery(false))) return;
      const card = e.target.closest('.cloth-card, .unowned-row, .suit-card');
      if (!card) return;
      if (card.dataset.suitId) {
        openManualSuitEditor(card.dataset.suitId);
      } else if (card.dataset.unmatchedId) {
        openUnmatchedDetail(card.dataset.unmatchedId);
      } else if (card.dataset.clothId) {
        openClothDetail(card.dataset.clothId);
      }
    });

    const closeDetailOverlay = () => {
      $('detail-overlay').classList.add('hidden');
      state.detailBackSuitId = null;
      state.detailOpenItem = null;
      state.detailOpenSuitId = null;
    };
    $('btn-close-detail').addEventListener('click', closeDetailOverlay);
    $('detail-overlay').addEventListener('click', (e) => {
      if (e.target === $('detail-overlay')) closeDetailOverlay();
    });
    document.addEventListener('keydown', (e) => {
      if (e.key === 'Escape') {
        if ($('tutorial-overlay') && !$('tutorial-overlay').classList.contains('hidden')) {
          return;
        }
        if ($('manual-item-overlay') && !$('manual-item-overlay').classList.contains('hidden')) {
          return;
        }
        hideOutfitHoverCard();
        if (!$('detail-overlay').classList.contains('hidden')) {
          closeDetailOverlay();
          return;
        }
        if ($('sub-overlay') && !$('sub-overlay').classList.contains('hidden')) {
          closeSubstituteModal();
          return;
        }
        closeWarehouseViewModal();
        closeFilterModal();
        closeConfirmModal(false);
        closeWarehouseEditModal();
      }
    });

    // ==================== 搭配码辅助（云端平替）交互 ====================
    document.querySelectorAll('#code-scope-seg [data-code-scope]').forEach((btn) => {
      btn.addEventListener('click', () => {
        const nextScope = btn.dataset.codeScope === 'total' ? 'total' : 'wardrobe';
        if (state.codeHelper.scope === nextScope) return;
        state.codeHelper.scope = nextScope;
        state.codeHelper.analysis = null;
        state.codeHelper.adoptions = {};
        setCodeStatus('', false);
        renderCodeHelperEmpty();
        syncCustomSaveButtons();
        syncCodeGateUi();
      });
    });
    if ($('btn-code-goto-settings')) {
      $('btn-code-goto-settings').addEventListener('click', () => switchNav('settings'));
    }

    const codeInput = $('code-helper-input');
    codeInput.addEventListener('input', () => {
      const raw = codeInput.value;
      $('btn-clear-code').classList.toggle('hidden', !raw.trim());
      if (!raw.trim()) {
        state.codeHelper.seq++;
        state.codeHelper.loading = false;
        state.codeHelper.currentCode = '';
        state.codeHelper.analysis = null;
        state.codeHelper.itemMap = {};
        state.codeHelper.adoptions = {};
        setCodeLoading(false);
        hideOutfitHoverCard();
        setCodeStatus('', false);
        renderCodeHelperEmpty();
        syncCustomSaveButtons();
      }
      syncCodeGateUi();
    });
    codeInput.addEventListener('keydown', (e) => {
      if (e.key === 'Enter') {
        e.preventDefault();
        if (!$('btn-parse-code').disabled) {
          requestCloudAlternatives(codeInput.value);
        }
      }
    });

    $('btn-clear-code').addEventListener('click', () => {
      codeInput.value = '';
      $('btn-clear-code').classList.add('hidden');
      state.codeHelper.seq++;
      state.codeHelper.loading = false;
      state.codeHelper.currentCode = '';
      state.codeHelper.analysis = null;
      state.codeHelper.itemMap = {};
      state.codeHelper.adoptions = {};
      setCodeLoading(false);
      hideOutfitHoverCard();
      renderCodeHelperEmpty();
      setCodeStatus('', false);
      syncCodeGateUi();
      syncCustomSaveButtons();
      codeInput.focus();
    });

    $('btn-parse-code').addEventListener('click', () => {
      requestCloudAlternatives(codeInput.value);
    });

    const codeResultBody = $('code-result-body');
    if (codeResultBody) {
      codeResultBody.addEventListener('click', (e) => {
        const adoptBtn = e.target.closest('[data-cloud-adopt-sub]');
        if (adoptBtn) {
          e.stopPropagation();
          const tid = String(adoptBtn.dataset.cloudAdoptTarget || '');
          const aid = String(adoptBtn.dataset.cloudAdoptSub || '');
          const tKey = `c_${tid}`;
          const cur = state.codeHelper.adoptions[tKey];
          if (cur && String(cur.sub_base_id || cur.sub_id) === aid) {
            delete state.codeHelper.adoptions[tKey];
          } else {
            state.codeHelper.adoptions[tKey] = {
              target_key: tKey,
              target_id: tid,
              target_name: String(adoptBtn.dataset.cloudAdoptTargetName || tid),
              sub_id: aid,
              sub_base_id: aid,
              sub_name: String(adoptBtn.dataset.cloudAdoptName || aid),
              sub_variant_label: '',
              sub_variant_stamp: '',
              sub_thumb_url: String(adoptBtn.dataset.cloudAdoptThumb || ''),
              sub_onbody_url: '',
              sub_dye_advice_text: '',
              match_pct: Number(adoptBtn.dataset.cloudAdoptScore || 0),
            };
          }
          if (state.codeHelper.analysis) renderCodeHelperResult(state.codeHelper.analysis);
          syncCustomSaveButtons();
          return;
        }
        const openEl = e.target.closest('[data-open-cloth-id]');
        if (openEl) {
          const cid = String(openEl.dataset.openClothId || '').trim();
          if (cid && state.hasAccounts) openClothDetail(cid);
        }
      });
    }

    // ==================== 随机搭配（云端自然语言）交互 ====================
    document.querySelectorAll('#ro-scope-seg [data-ro-scope]').forEach((btn) => {
      btn.addEventListener('click', () => {
        const nextScope = btn.dataset.roScope === 'total' ? 'total' : 'wardrobe';
        if (state.randomOutfit.scope === nextScope) return;
        state.randomOutfit.scope = nextScope;
        state.randomOutfit.data = null;
        state.randomOutfit.selectedIndices = {};
        setRoStatus('', false);
        renderRandomOutfitResult(null);
        syncRoGateUi();
      });
    });
    if ($('btn-ro-goto-settings')) {
      $('btn-ro-goto-settings').addEventListener('click', () => switchNav('settings'));
    }
    const roInput = $('ro-prompt-input');
    if (roInput) {
      roInput.addEventListener('input', () => syncRoGateUi());
      roInput.addEventListener('keydown', (e) => {
        if (e.key === 'Enter' && !e.shiftKey) {
          e.preventDefault();
          if ($('btn-ro-generate') && !$('btn-ro-generate').disabled) {
            generateRandomOutfit(false);
          }
        }
      });
    }
    if ($('ro-samples')) {
      $('ro-samples').addEventListener('click', (e) => {
        const chip = e.target.closest('[data-ro-sample-key]');
        if (!chip || !roInput) return;
        roInput.value = t(chip.dataset.roSampleKey);
        syncRoGateUi();
        roInput.focus();
      });
    }
    if ($('btn-ro-generate')) {
      $('btn-ro-generate').addEventListener('click', () => generateRandomOutfit(false));
    }
    if ($('btn-ro-reroll')) {
      $('btn-ro-reroll').addEventListener('click', () => generateRandomOutfit(true));
    }
    if ($('btn-ro-save')) {
      $('btn-ro-save').addEventListener('click', async () => {
        const a = api();
        const ro = state.randomOutfit;
        if (!a || typeof a.save_warehouse_random_outfit !== 'function' || !ro.data || !ro.data.ok) return;
        const curItems = _getCurrentOutfitItemsFromState(ro);
        const res = await a.save_warehouse_random_outfit({
          title: '',
          prompt_text: ro.data.prompt_text || String($('ro-prompt-input')?.value || '').trim(),
          scope: ro.data.scope || ro.scope,
          items: curItems,
          parse_info: ro.data.parse || {},
          missing_slots: ro.data.missing_slots || [],
          total_fillers: ro.data.scope === 'wardrobe' ? (ro.data.total_fillers || []) : [],
        });
        if (res && res.ok) {
          showToast(t('ro.saved_toast'));
          loadWarehouse();
        } else {
          showToast((res && res.error) || t('common.save_failed'));
        }
      });
    }
    const roBody = $('ro-outfit-body');
    if (roBody) {
      roBody.addEventListener('click', (e) => {
        const swapBtn = e.target.closest('[data-ro-swap-slot]');
        if (swapBtn) {
          e.stopPropagation();
          const slot = String(swapBtn.dataset.roSwapSlot || '');
          const ro = state.randomOutfit;
          const pool = ro.data && ro.data.pools && Array.isArray(ro.data.pools[slot]) ? ro.data.pools[slot] : [];
          if (pool.length <= 1) return;
          const curIdx = Number(ro.selectedIndices[slot] || 0);
          ro.selectedIndices[slot] = (curIdx + 1) % pool.length;
          renderRandomOutfitResult(ro.data);
          return;
        }
        const openEl = e.target.closest('[data-open-cloth-id]');
        if (openEl) {
          const cid = String(openEl.dataset.openClothId || '').trim();
          if (cid && state.hasAccounts) openClothDetail(cid);
        }
      });
    }
    const roFillersBox = $('ro-fillers-box');
    if (roFillersBox) {
      roFillersBox.addEventListener('click', (e) => {
        const openEl = e.target.closest('[data-open-cloth-id]');
        if (openEl) {
          const cid = String(openEl.dataset.openClothId || '').trim();
          if (cid && state.hasAccounts) openClothDetail(cid);
        }
      });
    }
    if ($('btn-close-wh-random-view')) {
      $('btn-close-wh-random-view').addEventListener('click', closeRandomOutfitViewModal);
    }
    if ($('wh-random-view-overlay')) {
      $('wh-random-view-overlay').addEventListener('click', (e) => {
        if (e.target === $('wh-random-view-overlay')) closeRandomOutfitViewModal();
      });
    }
    if ($('wh-random-view-body')) {
      $('wh-random-view-body').addEventListener('click', (e) => {
        const openEl = e.target.closest('[data-open-cloth-id]');
        if (openEl) {
          const cid = String(openEl.dataset.openClothId || '').trim();
          if (cid && state.hasAccounts) openClothDetail(cid);
        }
      });
    }

    $('btn-save-code').addEventListener('click', async () => {
      const a = api();
      const ch = state.codeHelper;
      if (!a || !ch.analysis || !ch.analysis.ok || !ch.currentCode) return;
      const res = await a.save_warehouse_outfit_code({
        code: ch.currentCode,
        analysis: ch.analysis,
      });
      if (res && res.ok) {
        ch.analysis.saved_in_warehouse = true;
        ch.analysis.saved_record = res.item;
        syncSaveCodeButton();
        showToast(res.updated ? t('wh.code_updated_toast', { code: ch.currentCode }) : t('code.saved_ok'));
      } else {
        showToast((res && res.error) || t('wh.save_retry'));
      }
    });

    $('code-helper-status').addEventListener('click', (e) => {
      const copyBtn = e.target.closest('[data-copy-code]');
      if (copyBtn) copyText(copyBtn.dataset.copyCode, t('wh.copy_code_toast', { code: copyBtn.dataset.copyCode }));
    });

    ['code-result-body', 'wh-view-body'].forEach((bodyId) => {
      const bodyEl = $(bodyId);
      if (!bodyEl) return;
      bodyEl.addEventListener('pointerover', (e) => {
        const tile = e.target.closest('.outfit-tile');
        if (!tile) return;
        if (tile !== state.codeHelper.hoveredTile) {
          showOutfitHoverCard(tile);
        }
      });
      bodyEl.addEventListener('pointerleave', () => {
        hideOutfitHoverCard();
      });
      bodyEl.addEventListener('scroll', () => {
        hideOutfitHoverCard();
      });
      bodyEl.addEventListener('click', async (e) => {
        const secTabBtn = e.target.closest('[data-code-sec-tab]');
        if (secTabBtn) {
          const nextTab = secTabBtn.dataset.codeSecTab || 'main';
          const sc = secTabBtn.dataset.secScope || (bodyId === 'wh-view-body' ? 'wh' : 'helper');
          state.codeSectionTab[sc] = nextTab;
          hideOutfitHoverCard();
          refreshOutfitGridByScope(sc);
          if (nextTab === 'full') {
            const fp = _ensureFullPlanScope(sc);
            const analysis = sc === 'wh' ? state.warehouse.viewAnalysis : state.codeHelper.analysis;
            const hasEligible = ((analysis && analysis.clothes_items) || []).some((x) => !x.is_hidden_in_outfit && x.match_status !== 'hidden' && x.found);
            if (hasEligible && !fp.loading && !fp.plans.length) {
              loadFullOutfitPlan(sc, false);
            }
          }
          return;
        }
        const fpApply = e.target.closest('[data-fp-apply]');
        if (fpApply) {
          e.stopPropagation();
          const sc = fpApply.dataset.fpApply;
          const idx = Number(fpApply.dataset.fpPlanIdx) || 0;
          applyFullPlanByScope(sc, idx);
          return;
        }
        const fpUnapply = e.target.closest('[data-fp-unapply]');
        if (fpUnapply) {
          e.stopPropagation();
          unapplyFullPlanByScope(fpUnapply.dataset.fpUnapply);
          return;
        }
        const fpRefresh = e.target.closest('[data-fp-refresh]');
        if (fpRefresh) {
          e.stopPropagation();
          loadFullOutfitPlan(fpRefresh.dataset.fpRefresh, true, fpRefresh.dataset.fpMode || 'aggressive');
          return;
        }
        const fpJump = e.target.closest('[data-fp-jump-id]');
        if (fpJump) {
          e.stopPropagation();
          const tid = fpJump.dataset.fpJumpId;
          const sc = fpJump.dataset.fpScope;
          const itemMap = sc === 'wh' ? state.warehouse.viewItemMap : state.codeHelper.itemMap;
          const MAIN_TYPES = new Set([10, 90, 20, 30, 41, 50, 60]);
          const tgtIt = itemMap[`c_${tid}`];
          const targetSec = fpJump.dataset.fpJumpSec || ((tgtIt && MAIN_TYPES.has(Number(tgtIt.cloth_type))) ? 'main' : 'acc');
          state.codeSectionTab[sc] = targetSec;
          refreshOutfitGridByScope(sc);
          const targetTile = bodyEl.querySelector(`.outfit-tile[data-item-id="${tid}"][data-hover-scope="${sc}"]`);
          if (targetTile) {
            targetTile.scrollIntoView({ behavior: 'smooth', block: 'center' });
            targetTile.classList.add('is-pulse-highlight');
            setTimeout(() => targetTile.classList.remove('is-pulse-highlight'), 1200);
          }
          return;
        }
        const fpSelect = e.target.closest('[data-fp-select]');
        if (fpSelect) {
          const sc = fpSelect.dataset.fpScope;
          const idx = Number(fpSelect.dataset.fpSelect) || 0;
          const fp = _ensureFullPlanScope(sc);
          if (fp.selectedIdx !== idx) {
            fp.selectedIdx = idx;
            const slotEl = document.querySelector(`[data-full-plan-slot="${sc}"]`);
            if (slotEl) slotEl.innerHTML = buildFullPlanCardHtml(fp, sc, 0);
          }
          return;
        }
        const delBtn = e.target.closest('[data-wh-del-slot]');
        if (delBtn && bodyId === 'wh-view-body') {
          e.stopPropagation();
          const sk = delBtn.dataset.whDelSlot;
          if (sk.startsWith('slot_')) {
            const sid = sk.slice(5);
            state.warehouse.viewAddedSlots = (state.warehouse.viewAddedSlots || []).filter((s) => String(s.slot_id) !== sid);
          } else {
            if (!state.warehouse.viewRemovedKeys.includes(sk)) state.warehouse.viewRemovedKeys.push(sk);
          }
          delete state.warehouse.viewEdits[sk];
          refreshOutfitGridByScope('wh');
          await persistWarehouseOutfitEdits();
          showToast(t('wh.slot_removed_toast'));
          return;
        }
        const tile = e.target.closest('.outfit-tile');
        if (!tile) return;
        const scope = tile.dataset.hoverScope || 'helper';
        if (scope === 'wh' && tile.dataset.isMakeup !== '1') {
          hideOutfitHoverCard();
          const sk = tile.dataset.itemKey;
          const it = state.warehouse.viewItemMap[sk];
          if (!it) return;
          const ed = (state.warehouse.viewEdits && state.warehouse.viewEdits[sk]) || {};
          if (tile.dataset.emptySlot === '1') {
            openClothDetail('', {
              mode: 'wh_code',
              slotKey: sk,
              origClothId: '',
              isEmptySlot: true,
              startEditing: true,
            });
            return;
          }
          openClothDetail(it.base_id || tile.dataset.baseId, {
            mode: 'wh_code',
            slotKey: sk,
            origClothId: it._orig_cloth_id || tile.dataset.baseId,
            highlightedPalettes: Array.isArray(ed.highlighted_palettes) ? ed.highlighted_palettes : (it._highlighted_palettes || []),
            customParams: ed.custom_params || it._custom_params || null,
            canSub: (tile.dataset.canSub === '1') || !!it._can_resub,
            subItem: it._orig_for_sub || it,
            adoptedInfo: it._adopted || null,
            origName: it._orig_name || '',
            startEditing: false,
          });
          return;
        }
        if (tile.dataset.found !== '1') return;
        hideOutfitHoverCard();
        if (tile.dataset.canSub === '1') {
          const itemMap = scope === 'wh' ? state.warehouse.viewItemMap : state.codeHelper.itemMap;
          const it = itemMap[tile.dataset.itemKey];
          if (it) {
            openSubstituteModal(it._orig_for_sub || it, scope);
            return;
          }
        }
        if (tile.dataset.isMakeup === '1') {
          openMakeupDetail(tile.dataset.itemId);
        } else {
          openClothDetail(tile.dataset.baseId);
        }
      });
    });

    // ==================== 仓库页面交互 ====================
    document.querySelectorAll('#page-warehouse [data-wh-tab]').forEach((tabBtn) => {
      tabBtn.addEventListener('click', () => {
        state.warehouse.tab = tabBtn.dataset.whTab || 'codes';
        state.warehouse.page = 0;
        document.querySelectorAll('#page-warehouse [data-wh-tab]').forEach((b) => {
          b.classList.toggle('active', b.dataset.whTab === state.warehouse.tab);
        });
        $('warehouse-list-wrap').scrollTop = 0;
        if (state.warehouse.tab === 'items') loadWarehouse();
        else renderWarehouseList();
      });
    });

    document.querySelectorAll('#page-warehouse [data-wh-code-tab]').forEach((btn) => {
      btn.addEventListener('click', () => {
        state.warehouse.codeTab = btn.dataset.whCodeTab || 'ext';
        state.warehouse.page = 0;
        document.querySelectorAll('#page-warehouse [data-wh-code-tab]').forEach((b) => {
          b.classList.toggle('active', b.dataset.whCodeTab === state.warehouse.codeTab);
        });
        $('warehouse-list-wrap').scrollTop = 0;
        renderWarehouseList();
      });
    });

    document.querySelectorAll('#page-warehouse [data-wh-item-tab]').forEach((btn) => {
      btn.addEventListener('click', () => {
        state.warehouse.itemTab = btn.dataset.whItemTab || 'all';
        state.warehouse.page = 0;
        document.querySelectorAll('#page-warehouse [data-wh-item-tab]').forEach((b) => {
          b.classList.toggle('active', b.dataset.whItemTab === state.warehouse.itemTab);
        });
        $('warehouse-list-wrap').scrollTop = 0;
        loadWarehouse();
      });
    });

    if ($('wh-item-filter-cat')) {
      $('wh-item-filter-cat').addEventListener('change', (e) => {
        state.warehouse.itemCat = e.target.value;
        state.warehouse.page = 0;
        loadWarehouse();
      });
    }
    if ($('btn-open-wh-item-filter')) {
      $('btn-open-wh-item-filter').addEventListener('click', () => openFilterModal('wh-item'));
    }
    if ($('btn-reset-wh-item-filter')) {
      $('btn-reset-wh-item-filter').addEventListener('click', () => {
        state.warehouse.itemCat = '全部';
        state.warehouse.itemRarities = [];
        state.warehouse.itemTags = [];
        state.warehouse.itemTagMode = 'any';
        state.warehouse.search = '';
        state.warehouse.page = 0;
        if ($('wh-item-filter-cat')) $('wh-item-filter-cat').value = '全部';
        if ($('wh-search-input')) $('wh-search-input').value = '';
        loadWarehouse();
      });
    }
    if ($('btn-wh-new-container')) {
      $('btn-wh-new-container').addEventListener('click', async () => {
        const name = window.prompt(t('wh.new_container_prompt'), '');
        if (name === null) return;
        const trimmed = name.trim();
        if (!trimmed) {
          showToast(t('wh.box_name_empty'));
          return;
        }
        const res = await api()?.create_warehouse_container(trimmed);
        if (res && res.ok) {
          showToast(t('wh.box_created_toast', { name: trimmed }));
          loadWarehouse();
        } else {
          showToast((res && res.error) || t('common.create_fail'));
        }
      });
    }

    $('wh-search-input').addEventListener('input', (e) => {
      state.warehouse.search = e.target.value.trim();
      state.warehouse.page = 0;
      clearTimeout(state.warehouse.searchTimer);
      state.warehouse.searchTimer = setTimeout(() => loadWarehouse(), 160);
    });

    $('btn-refresh-warehouse').addEventListener('click', () => loadWarehouse());

    if ($('btn-wh-prev-page')) {
      $('btn-wh-prev-page').addEventListener('click', () => {
        if (state.warehouse.page > 0) {
          state.warehouse.page--;
          $('warehouse-list-wrap').scrollTop = 0;
          if (state.warehouse.tab === 'items') loadWarehouse();
          else renderWarehouseList();
        }
      });
    }
    if ($('btn-wh-next-page')) {
      $('btn-wh-next-page').addEventListener('click', () => {
        if (state.warehouse.page < state.warehouse.totalPages - 1) {
          state.warehouse.page++;
          $('warehouse-list-wrap').scrollTop = 0;
          if (state.warehouse.tab === 'items') loadWarehouse();
          else renderWarehouseList();
        }
      });
    }
    const whPageSizeSel = $('warehouse-page-size');
    if (whPageSizeSel) {
      whPageSizeSel.value = String(state.warehouse.pageSize);
      whPageSizeSel.addEventListener('change', () => {
        const nextSize = Number(whPageSizeSel.value);
        if (!WAREHOUSE_PAGE_SIZE_OPTIONS.includes(nextSize)) return;
        state.warehouse.pageSize = nextSize;
        writeStoredPageSize('nikki_ps_warehouse', nextSize);
        state.warehouse.page = 0;
        $('warehouse-list-wrap').scrollTop = 0;
        if (state.warehouse.tab === 'items') loadWarehouse();
        else renderWarehouseList();
      });
    }
    const doWhJump = () => {
      const target = parseJumpPage($('warehouse-page-jump'), state.warehouse.totalPages);
      if (target === null || target === state.warehouse.page) return;
      state.warehouse.page = target;
      $('warehouse-list-wrap').scrollTop = 0;
      if (state.warehouse.tab === 'items') loadWarehouse();
      else renderWarehouseList();
    };
    if ($('btn-wh-page-jump')) $('btn-wh-page-jump').addEventListener('click', doWhJump);
    if ($('warehouse-page-jump')) {
      $('warehouse-page-jump').addEventListener('keydown', (e) => {
        if (e.key === 'Enter') doWhJump();
      });
    }

    $('warehouse-code-list').addEventListener('change', async (e) => {
      const sel = e.target.closest('[data-add-box-kind]');
      if (!sel) return;
      const boxId = sel.value;
      if (!boxId) return;
      const kind = sel.dataset.addBoxKind;
      const itemId = sel.dataset.addBoxId;
      sel.value = '';
      const res = await api()?.add_to_warehouse_container(boxId, kind, itemId);
      if (res && res.ok) {
        const box = (state.warehouse.containers || []).find((c) => c.id === boxId);
        showToast(res.added ? t('wh.box_added_toast', { name: (box && box.name) || '' }) : t('wh.box_already_in'));
        loadWarehouse();
      } else {
        showToast((res && res.error) || t('wh.box_add_fail'));
      }
    });

    $('warehouse-code-list').addEventListener('click', async (e) => {
      if (e.target.closest('.wh-container-select')) return;
      if (await handleSharedCardInteraction(e, () => loadWarehouse())) return;

      // 搭配码标题就地改名
      const codeRen = e.target.closest('[data-code-ren-id]');
      if (codeRen) {
        e.stopPropagation();
        const kind = codeRen.dataset.codeRenKind;
        const id = codeRen.dataset.codeRenId;
        const note = codeRen.dataset.codeRenNote || '';
        const oldTitle = codeRen.textContent || '';
        startInlineRename(codeRen, oldTitle, {
          onSave: async (val) => {
            if (!val || val === oldTitle) return;
            const res = kind === 'custom'
              ? await api()?.update_custom_warehouse_outfit_code(id, val, note)
              : (kind === 'random'
                ? await api()?.update_warehouse_random_outfit(id, val, note)
                : await api()?.update_warehouse_outfit_code(id, val, note));
            if (res && res.ok) {
              showToast(t('wh.code_rename_ok'));
              loadWarehouse();
            }
          },
        });
        return;
      }

      // 集装箱操作
      const boxRen = e.target.closest('[data-box-ren-id]');
      if (boxRen) {
        e.stopPropagation();
        const cid = boxRen.dataset.boxRenId;
        const oldName = boxRen.dataset.boxRenName || '';
        startInlineRename(boxRen, oldName, {
          onSave: async (val) => {
            if (!val || val === oldName) return;
            const res = await api()?.rename_warehouse_container(cid, val);
            if (res && res.ok) {
              showToast(t('wh.box_renamed_toast'));
              loadWarehouse();
            }
          },
        });
        return;
      }
      const boxToggle = e.target.closest('[data-box-toggle]');
      if (boxToggle) {
        const cid = boxToggle.dataset.boxToggle;
        state.warehouse.expandedContainers[cid] = !state.warehouse.expandedContainers[cid];
        renderWarehouseList();
        return;
      }
      const boxDel = e.target.closest('[data-box-del]');
      if (boxDel) {
        const cid = boxDel.dataset.boxDel;
        const name = boxDel.dataset.boxName || cid;
        const ok = await openConfirmModal(t('wh.del_container_title'), escapeHtml(t('wh.del_container_body', { name })), t('home.delete_confirm_btn'));
        if (!ok) return;
        const res = await api()?.delete_warehouse_container(cid);
        if (res && res.ok) {
          showToast(t('wh.box_deleted_toast'));
          loadWarehouse();
        }
        return;
      }
      const boxRm = e.target.closest('[data-box-rm-cid]');
      if (boxRm) {
        e.stopPropagation();
        const res = await api()?.remove_from_warehouse_container(boxRm.dataset.boxRmCid, boxRm.dataset.boxRmKind, boxRm.dataset.boxRmId);
        if (res && res.ok) {
          showToast(t('wh.box_removed_toast'));
          loadWarehouse();
        }
        return;
      }
      const boxNoteBtn = e.target.closest('[data-box-note-id]');
      if (boxNoteBtn) {
        e.stopPropagation();
        const cid = boxNoteBtn.dataset.boxNoteId;
        const con = (state.warehouse.containers || []).find((c) => c.id === cid);
        state.warehouse.noteBoxId = cid;
        $('wh-box-note-title').textContent = t('wh.box_notepad_named', { name: (con && con.name) || boxNoteBtn.dataset.boxNoteName || t('wh.box_default_name') });
        $('wh-box-note-text').value = (con && con.note) || '';
        $('wh-box-note-overlay').classList.remove('hidden');
        $('wh-box-note-text').focus();
        return;
      }
      const pstateDel = e.target.closest('[data-pstate-del-id]');
      if (pstateDel) {
        e.stopPropagation();
        const sid = pstateDel.dataset.pstateDelId;
        const nm = pstateDel.dataset.pstateDelName || sid;
        const ok = await openConfirmModal(t('wh.del_pstate_title'), escapeHtml(t('wh.del_pstate_body', { name: nm })), t('home.delete_confirm_btn'));
        if (!ok) return;
        const res = await api()?.delete_warehouse_part_state(sid);
        if (res && res.ok) {
          showToast(t('wh.pstate_del_ok'));
          loadWarehouse();
        }
        return;
      }
      const pstateRen = e.target.closest('[data-pstate-ren-id]');
      if (pstateRen) {
        e.stopPropagation();
        const sid = pstateRen.dataset.pstateRenId;
        const oldVal = pstateRen.dataset.pstateRenVal || pstateRen.textContent || '';
        startInlineRename(pstateRen, oldVal, {
          placeholder: t('wh.pstate_rename_prompt'),
          onSave: async (val) => {
            if (!val || val === oldVal) return;
            const res = await api()?.rename_warehouse_part_state(sid, val);
            if (res && res.ok) {
              showToast(t('wh.pstate_rename_ok'));
              loadWarehouse();
            }
          },
        });
        return;
      }
      const boxOpen = e.target.closest('[data-box-open-kind]');
      if (boxOpen) {
        const k = boxOpen.dataset.boxOpenKind;
        const id = boxOpen.dataset.boxOpenId;
        if (k === 'cloth') openClothDetail(id, { mode: 'wh_item' });
        else if (k === 'part_state') openClothDetail('', { mode: 'part_state', stateId: id });
        else if (k === 'makeup') openMakeupDetail(id);
        else if (k === 'code') {
          const rec = (state.warehouse.items || []).find((x) => (x.id || x.code) === id || x.code === id);
          if (rec) openWarehouseViewModal(rec, false);
        } else if (k === 'custom_code') {
          const rec = (state.warehouse.customItems || []).find((x) => x.id === id);
          if (rec) openWarehouseViewModal(rec, true);
        } else if (k === 'random_outfit') {
          const rec = (state.warehouse.randomItems || []).find((x) => x.id === id);
          if (rec) openRandomOutfitViewModal(rec);
        }
        return;
      }

      // 仓库「部件自定义&收藏」卡片点击查看详情
      const whItemCard = e.target.closest('[data-wh-item-kind]');
      if (whItemCard) {
        const k = whItemCard.dataset.whItemKind;
        const id = whItemCard.dataset.whItemId;
        if (k === 'makeup') openMakeupDetail(id);
        else if (k === 'part_state') openClothDetail('', { mode: 'part_state', stateId: id });
        else openClothDetail(id, { mode: 'wh_item' });
        return;
      }

      const btn = e.target.closest('[data-wh-action]');
      if (!btn) return;
      const card = btn.closest('.wh-code-card');
      const recId = card ? card.dataset.whId : '';
      const code = card ? card.dataset.whCode : '';
      const kind = card ? (card.dataset.whKind || 'codes') : 'codes';
      const isCustom = kind === 'custom';
      const isRandom = kind === 'random';
      if (!recId) return;
      const action = btn.dataset.whAction;

      if (action === 'copy') {
        copyText(code, t('wh.copy_code_toast', { code }));
        return;
      }
      const list = isRandom ? state.warehouse.randomItems : (isCustom ? state.warehouse.customItems : state.warehouse.items);
      const rec = list.find((x) => (isCustom || isRandom ? x.id === recId : ((x.id || x.code) === recId || x.code === code)));
      if (action === 'view') {
        if (isRandom) {
          if (rec) openRandomOutfitViewModal(rec);
        } else if (rec) {
          openWarehouseViewModal(rec, isCustom, false);
        }
        return;
      }
      if (action === 'editview') {
        if (rec) openWarehouseViewModal(rec, isCustom, true);
        return;
      }
      if (action === 'edit') {
        if (rec) openWarehouseEditModal(rec, kind);
        return;
      }
      if (action === 'delete') {
        const label = (isCustom || isRandom) ? (rec ? rec.title : recId) : (rec ? (rec.title || code) : code);
        const ok = await openConfirmModal(
          isRandom ? t('ro.rm_title') : (isCustom ? t('wh.rm_custom_title') : t('wh.rm_ext_title')),
          escapeHtml(t('wh.rm_custom_body', { name: label })),
          t('wh.rm_custom_btn')
        );
        if (!ok) return;
        const res = isRandom
          ? await api()?.delete_warehouse_random_outfit(recId)
          : (isCustom
            ? await api()?.delete_custom_warehouse_outfit_code(recId)
            : await api()?.delete_warehouse_outfit_code(recId));
        if (res && res.ok) {
          showToast(isRandom ? t('ro.rm_ok') : (isCustom ? t('wh.rm_custom_ok') : t('wh.rm_ext_ok', { code })));
          if (!isCustom && !isRandom && state.codeHelper.currentCode === code && state.codeHelper.analysis) {
            state.codeHelper.analysis.saved_in_warehouse = false;
            syncSaveCodeButton();
          }
          loadWarehouse();
        }
      }
    });

    $('btn-close-wh-view').addEventListener('click', closeWarehouseViewModal);
    $('wh-view-overlay').addEventListener('click', (e) => {
      if (e.target === $('wh-view-overlay')) closeWarehouseViewModal();
    });
    if ($('btn-wh-view-edit-toggle')) {
      $('btn-wh-view-edit-toggle').addEventListener('click', () => {
        state.warehouse.viewEditMode = !state.warehouse.viewEditMode;
        syncWarehouseEditBar();
        refreshOutfitGridByScope('wh');
      });
    }
    if ($('btn-wh-add-slot')) {
      $('btn-wh-add-slot').addEventListener('click', async () => {
        const sid = `${Date.now()}_${Math.floor(Math.random() * 1000)}`;
        state.warehouse.viewAddedSlots.push({ slot_id: sid });
        refreshOutfitGridByScope('wh');
        await persistWarehouseOutfitEdits();
        showToast(t('wh.slot_added_toast'));
      });
    }
    if ($('btn-wh-dup-code')) {
      $('btn-wh-dup-code').addEventListener('click', async () => {
        if (!state.warehouse.viewRecId) return;
        const res = await api()?.duplicate_warehouse_outfit_code(state.warehouse.viewKind || 'codes', state.warehouse.viewRecId);
        if (res && res.ok && res.item) {
          showToast(t('wh.dup_ok_toast', { title: res.item.title }));
          loadWarehouse();
        } else {
          showToast((res && res.error) || t('wh.dup_fail'));
        }
      });
    }
    const closeBoxNote = () => {
      state.warehouse.noteBoxId = '';
      if ($('wh-box-note-overlay')) $('wh-box-note-overlay').classList.add('hidden');
    };
    if ($('btn-wh-box-note-close')) $('btn-wh-box-note-close').addEventListener('click', closeBoxNote);
    if ($('btn-wh-box-note-cancel')) $('btn-wh-box-note-cancel').addEventListener('click', closeBoxNote);
    if ($('wh-box-note-overlay')) {
      $('wh-box-note-overlay').addEventListener('click', (e) => {
        if (e.target === $('wh-box-note-overlay')) closeBoxNote();
      });
    }
    if ($('btn-wh-box-note-save')) {
      $('btn-wh-box-note-save').addEventListener('click', async () => {
        const cid = state.warehouse.noteBoxId;
        if (!cid) return;
        const note = $('wh-box-note-text') ? $('wh-box-note-text').value : '';
        const res = await api()?.update_warehouse_container_note(cid, note);
        if (res && res.ok) {
          showToast(t('wh.box_note_saved'));
          closeBoxNote();
          loadWarehouse();
        } else {
          showToast((res && res.error) || t('common.save_failed'));
        }
      });
    }
    $('wh-view-code-btn').addEventListener('click', () => {
      const code = $('wh-view-code-btn').dataset.copyCode;
      if (code) copyText(code, t('wh.copy_code_toast', { code }));
    });
    $('btn-custom-save-code').addEventListener('click', () => saveCustomOutfitFromScope('helper'));
    $('btn-wh-custom-save').addEventListener('click', () => saveCustomOutfitFromScope('wh'));

    // ==================== 平替推荐弹窗交互 ====================
    $('btn-close-sub').addEventListener('click', closeSubstituteModal);
    const btnSubRefresh = $('btn-sub-refresh');
    if (btnSubRefresh) {
      btnSubRefresh.addEventListener('click', async () => {
        if (!state.subModal.targetItem || state.subModal.targetItem.is_makeup) return;
        state.subModal.refreshSeed = (state.subModal.refreshSeed || 0) + 1;
        const seq = ++state.subModal.seq;
        const loadingBar = $('sub-loading-bar');
        if (loadingBar) loadingBar.classList.remove('hidden');
        await _fetchSubstituteResults(
          seq,
          state.subModal.targetItem,
          false,
          state.subModal.partnerItem,
          state.subModal.refreshSeed
        );
      });
    }
    $('sub-overlay').addEventListener('click', (e) => {
      if (e.target === $('sub-overlay')) closeSubstituteModal();
    });
    $('sub-target-bar').addEventListener('click', (e) => {
      const btn = e.target.closest('[data-sub-open-detail]');
      if (!btn) return;
      const cid = btn.dataset.subOpenDetail;
      if (!cid) return;
      if (btn.dataset.subIsMakeup === '1') openMakeupDetail(cid);
      else openClothDetail(cid);
    });
    $('sub-body').addEventListener('click', (e) => {
      const slotToggle = e.target.closest('[data-slot-toggle]');
      if (slotToggle) {
        e.stopPropagation();
        const sk = slotToggle.dataset.slotToggle;
        const grp = slotToggle.closest('.sub-slot-group');
        const b = grp && grp.querySelector('.sub-slot-body');
        const c = slotToggle.querySelector('.sub-slot-caret');
        const open = !(state.subModal.expandedSlots && state.subModal.expandedSlots[sk]);
        state.subModal.expandedSlots = Object.assign({}, state.subModal.expandedSlots, { [sk]: open });
        if (grp) grp.classList.toggle('is-open', open);
        if (b) b.classList.toggle('hidden', !open);
        if (c) c.textContent = open ? '▾' : '▸';
        if (open && grp) grp.scrollIntoView({ behavior: 'smooth', block: 'nearest' });
        return;
      }
      const adoptBtn = e.target.closest('[data-sub-adopt]');
      if (adoptBtn) {
        e.stopPropagation();
        const subBaseId = adoptBtn.dataset.subAdopt;
        const scope = state.subModal.scope || 'helper';
        const targetKey = state.subModal.targetKey;
        const targetItem = state.subModal.targetItem;
        if (!targetKey || !targetItem) return;
        const adoptions = scope === 'wh' ? state.warehouse.viewAdoptions : state.codeHelper.adoptions;
        const cur = adoptions[targetKey];
        if (cur && cur.sub_base_id === subBaseId) {
          delete adoptions[targetKey];
          showToast(t('sub.unadopted_toast'));
        } else {
          const picked = (state.subModal.renderedItems || []).find((x) => x.base_id === subBaseId);
          if (!picked) return;
          adoptions[targetKey] = {
            target_key: targetKey,
            target_id: String(targetItem.id_str || targetItem.id || ''),
            target_name: String(targetItem.name || ''),
            sub_id: String(picked.id_str || picked.base_id),
            sub_base_id: String(picked.base_id),
            sub_name: String(picked.name || ''),
            sub_variant_label: String(picked.variant_label || '原色'),
            sub_variant_stamp: String(picked.variant_stamp || ''),
            sub_thumb_url: String(picked.thumb_url || ''),
            sub_onbody_url: String(picked.onbody_url || ''),
            sub_dye_advice_text: String(picked.dye_advice_text || ''),
            match_pct: Number(picked.match_pct || 0),
          };
          showToast(t('sub.adopted_toast', { name: picked.name }));
        }
        if (state.subModal.lastRes) {
          renderSubstituteResults(state.subModal.lastRes);
        }
        refreshOutfitGridByScope(scope);
        return;
      }
      const card = e.target.closest('.sub-card');
      if (!card) return;
      const baseId = card.dataset.subBaseId;
      if (!baseId) return;
      if (card.dataset.subIsMakeup === '1') openMakeupDetail(baseId);
      else openClothDetail(baseId);
    });

    // ==================== 设置页面交互 ====================
    $('btn-sub-count-dec').addEventListener('click', () => {
      commitSubstituteCount(state.settings.substitute_count - 1, true);
    });
    $('btn-sub-count-inc').addEventListener('click', () => {
      commitSubstituteCount(state.settings.substitute_count + 1, true);
    });
    $('slider-sub-count').addEventListener('input', (e) => {
      commitSubstituteCount(Number(e.target.value), false);
    });
    document.querySelectorAll('.setting-slider-scale .slider-tick').forEach((btn) => {
      btn.addEventListener('click', () => {
        commitSubstituteCount(Number(btn.dataset.tick), true);
      });
    });
    $('btn-reset-settings').addEventListener('click', async () => {
      const a = api();
      if (!a || typeof a.reset_app_settings !== 'function') {
        applyAppSettings({ substitute_count: 10, display_image_mode: 'onbody' });
        return;
      }
      const cfg = await a.reset_app_settings();
      applyAppSettings(cfg);
      showToast(t('settings.reset_ok'));
    });

    if ($('btn-mk-sub-dec')) {
      $('btn-mk-sub-dec').addEventListener('click', () => {
        commitAppSettings({ makeup_substitute_count: Math.max(1, state.settings.makeup_substitute_count - 1) }, true);
      });
    }
    if ($('btn-mk-sub-inc')) {
      $('btn-mk-sub-inc').addEventListener('click', () => {
        commitAppSettings({ makeup_substitute_count: Math.min(7, state.settings.makeup_substitute_count + 1) }, true);
      });
    }
    if ($('slider-mk-sub-count')) {
      $('slider-mk-sub-count').addEventListener('input', (e) => {
        commitAppSettings({ makeup_substitute_count: Math.max(1, Math.min(7, Number(e.target.value) || 3)) }, false);
      });
    }
    document.querySelectorAll('[data-mk-tick]').forEach((btn) => {
      btn.addEventListener('click', () => {
        commitAppSettings({ makeup_substitute_count: Math.max(1, Math.min(7, Number(btn.dataset.mkTick) || 3)) }, true);
      });
    });
    if ($('btn-reset-mk-settings')) {
      $('btn-reset-mk-settings').addEventListener('click', async () => {
        const a = api();
        if (!a || typeof a.reset_makeup_settings !== 'function') {
          applyAppSettings({ makeup_substitute_count: 3, makeup_display_image_mode: 'onbody' });
          return;
        }
        const cfg = await a.reset_makeup_settings();
        applyAppSettings(cfg);
        showToast(t('settings.reset_mk_ok'));
      });
    }

    document.querySelectorAll('.weight-slider').forEach((slider) => {
      slider.addEventListener('input', (e) => {
        const key = slider.dataset.weightKey;
        const val = Math.max(0, Math.min(100, Math.round(Number(e.target.value) || 0)));
        commitAppSettings({ match_weights: { [key]: val } }, false);
      });
    });
    const resetWeightsBtn = $('btn-reset-weights');
    if (resetWeightsBtn) {
      resetWeightsBtn.addEventListener('click', async () => {
        const a = api();
        if (!a || typeof a.reset_match_weights !== 'function') {
          applyAppSettings({ match_weights: DEFAULT_WEIGHTS });
          return;
        }
        const cfg = await a.reset_match_weights();
        applyAppSettings(cfg);
        showToast(t('settings.reset_w_ok'));
      });
    }
    document.querySelectorAll('.mk-weight-slider').forEach((slider) => {
      slider.addEventListener('input', (e) => {
        const key = slider.dataset.mkWeightKey;
        const val = Math.max(0, Math.min(100, Math.round(Number(e.target.value) || 0)));
        commitAppSettings({ makeup_match_weights: { [key]: val } }, false);
      });
    });
    const resetMkWeightsBtn = $('btn-reset-mk-weights');
    if (resetMkWeightsBtn) {
      resetMkWeightsBtn.addEventListener('click', async () => {
        const a = api();
        if (!a || typeof a.reset_makeup_match_weights !== 'function') {
          applyAppSettings({ makeup_match_weights: DEFAULT_MAKEUP_WEIGHTS });
          return;
        }
        const cfg = await a.reset_makeup_match_weights();
        applyAppSettings(cfg);
        showToast(t('settings.reset_mk_w_ok'));
      });
    }

    $('slider-display-mode').addEventListener('input', (e) => {
      const mode = Number(e.target.value) === 1 ? 'onbody' : 'icon';
      commitAppSettings({ display_image_mode: mode }, true);
    });
    document.querySelectorAll('[data-display-mode]').forEach((btn) => {
      btn.addEventListener('click', () => {
        commitAppSettings({ display_image_mode: btn.dataset.displayMode }, true);
      });
    });
    $('slider-mk-display-mode').addEventListener('input', (e) => {
      const mode = Number(e.target.value) === 1 ? 'onbody' : 'icon';
      commitAppSettings({ makeup_display_image_mode: mode }, true);
    });
    document.querySelectorAll('[data-mk-display-mode]').forEach((btn) => {
      btn.addEventListener('click', () => {
        commitAppSettings({ makeup_display_image_mode: btn.dataset.mkDisplayMode }, true);
      });
    });
    document.querySelectorAll('#seg-icon-size [data-icon-size-opt]').forEach((btn) => {
      btn.addEventListener('click', () => {
        const sz = btn.dataset.iconSizeOpt || 'small';
        applyIconSize(sz);
        commitAppSettings({ icon_size: sz }, true);
      });
    });
    document.querySelectorAll('#seg-font-size [data-font-size-opt]').forEach((btn) => {
      btn.addEventListener('click', () => {
        const raw = btn.dataset.fontSizeOpt;
        const sz = (raw === 'medium' || raw === 'large') ? raw : 'small';
        applyFontSize(sz);
        commitAppSettings({ font_size: sz }, true);
      });
    });
    const cloudUploadToggle = $('toggle-cloud-wardrobe-upload');
    if (cloudUploadToggle) {
      cloudUploadToggle.addEventListener('change', (e) => {
        commitAppSettings({ cloud_wardrobe_upload_enabled: !!e.target.checked }, true);
      });
    }

    $('btn-wh-edit-cancel').addEventListener('click', closeWarehouseEditModal);
    $('wh-edit-overlay').addEventListener('click', (e) => {
      if (e.target === $('wh-edit-overlay')) closeWarehouseEditModal();
    });
    $('btn-wh-edit-save').addEventListener('click', async () => {
      const key = state.warehouse.editingCode;
      if (!key) return;
      const title = $('wh-edit-title').value.trim();
      const note = $('wh-edit-note').value.trim();
      const res = state.warehouse.editingKind === 'custom'
        ? await api()?.update_custom_warehouse_outfit_code(key, title, note)
        : (state.warehouse.editingKind === 'random'
          ? await api()?.update_warehouse_random_outfit(key, title, note)
          : await api()?.update_warehouse_outfit_code(key, title, note));
      if (res && res.ok) {
        closeWarehouseEditModal();
        showToast(t('wh.note_updated'));
        loadWarehouse();
      } else {
        showToast((res && res.error) || t('common.update_fail'));
      }
    });

    // 自定义圆角图标与快捷方式图标
    $('btn-pick-custom-icon').addEventListener('click', async () => {
      const a = api();
      if (!a || typeof a.pick_custom_icon !== 'function') return;
      const res = await a.pick_custom_icon();
      if (res && res.ok) {
        applyAppearance(res.appearance);
        showToast(res.synced_desktop ? t('app.icon_applied') : t('app.icon_applied'));
      } else if (res && res.error) {
        showToast(res.error);
      }
    });
    const btnCreateDesk = $('btn-create-desktop-shortcut');
    if (btnCreateDesk) {
      btnCreateDesk.addEventListener('click', async () => {
        const a = api();
        if (!a) return;
        const fn = typeof a.create_desktop_shortcut === 'function'
          ? () => a.create_desktop_shortcut()
          : (typeof a.apply_icon_to_shortcut === 'function' ? () => a.apply_icon_to_shortcut('desktop') : null);
        if (!fn) return;
        const res = await fn();
        if (res && res.ok) {
          showToast(t(res.created ? 'app.shortcut_created' : 'app.shortcut_updated'));
        } else {
          showToast((res && res.error) || t('app.shortcut_fail'));
        }
      });
    }
    $('btn-reset-custom-icon').addEventListener('click', async () => {
      const a = api();
      if (!a || typeof a.reset_custom_icon !== 'function') return;
      const res = await a.reset_custom_icon();
      if (res && res.ok) {
        applyAppearance(res.appearance);
        showToast(res.synced_desktop ? t('app.icon_reset') : t('app.icon_reset'));
      }
    });

    // 外观设置事件
    $('btn-pick-backdrop').addEventListener('click', async () => {
      const a = api();
      if (!a) return;
      const res = await a.pick_backdrop_image();
      if (res && res.ok) {
        applyAppearance(res.appearance);
        showToast(t('app.bg_applied'));
      }
    });

    $('btn-reset-backdrop').addEventListener('click', async () => {
      const a = api();
      if (!a) return;
      const res = await a.reset_appearance();
      if (res) {
        applyAppearance(res);
        showToast(t('app.bg_reset'));
      }
    });

    document.querySelectorAll('.preset-chip').forEach((chip) => {
      chip.addEventListener('click', () => {
        state.appearance.preset = chip.dataset.preset;
        applyAppearance(state.appearance);
        saveAppearanceDebounced();
      });
    });

    document.querySelectorAll('.surface-seg .seg-btn').forEach((btn) => {
      btn.addEventListener('click', () => {
        state.appearance.surface_mode = btn.dataset.surface;
        if (state.appearance.preset !== 'custom') {
          state.appearance.preset = btn.dataset.surface === 'dark' ? 'starlight' : 'atelier';
        }
        applyAppearance(state.appearance);
        saveAppearanceDebounced();
      });
    });

    document.querySelectorAll('.fit-seg .seg-btn').forEach((btn) => {
      btn.addEventListener('click', () => {
        state.appearance.fit_mode = btn.dataset.fit;
        applyAppearance(state.appearance);
        saveAppearanceDebounced();
      });
    });

    $('slider-bg-opacity').addEventListener('input', (e) => {
      state.appearance.bg_opacity = Number(e.target.value);
      applyAppearance(state.appearance);
      saveAppearanceDebounced();
    });
    $('slider-bg-blur').addEventListener('input', (e) => {
      state.appearance.bg_blur = Number(e.target.value);
      applyAppearance(state.appearance);
      saveAppearanceDebounced();
    });
    $('slider-card-alpha').addEventListener('input', (e) => {
      state.appearance.card_alpha = Number(e.target.value);
      applyAppearance(state.appearance);
      saveAppearanceDebounced();
    });

    // 奇想星悬浮件：仅保留大小调整（已改为纯静态）
    if ($('slider-pet-scale')) {
      $('slider-pet-scale').addEventListener('input', (e) => {
        state.appearance.pet_scale = Number(e.target.value);
        applyAppearance(state.appearance);
        saveAppearanceDebounced();
      });
    }

    // ==================== 服务页面交互 ====================
    const openChangelogHistory = () => {
      const ov = $('changelog-history-overlay');
      const bodyEl = $('changelog-history-body');
      if (!ov || !bodyEl) return;
      const txt = (state.service && state.service.changelogHistory) || '';
      bodyEl.textContent = txt || t('service.no_history');
      ov.classList.remove('hidden');
    };
    const closeChangelogHistory = () => {
      const ov = $('changelog-history-overlay');
      if (ov) ov.classList.add('hidden');
    };
    if ($('btn-open-changelog-history')) {
      $('btn-open-changelog-history').addEventListener('click', openChangelogHistory);
    }
    if ($('btn-close-changelog-history')) {
      $('btn-close-changelog-history').addEventListener('click', closeChangelogHistory);
    }
    if ($('btn-changelog-history-ok')) {
      $('btn-changelog-history-ok').addEventListener('click', closeChangelogHistory);
    }
    if ($('changelog-history-overlay')) {
      $('changelog-history-overlay').addEventListener('click', (e) => {
        if (e.target === $('changelog-history-overlay')) closeChangelogHistory();
      });
    }
    if ($('btn-open-tutorial')) {
      $('btn-open-tutorial').addEventListener('click', () => openTutorialViewer());
    }
    if ($('btn-close-tutorial')) {
      $('btn-close-tutorial').addEventListener('click', () => closeTutorialViewer());
    }
    if ($('tutorial-overlay')) {
      $('tutorial-overlay').addEventListener('click', (e) => {
        if (e.target === $('tutorial-overlay')) closeTutorialViewer();
      });
    }
    document.addEventListener('keydown', (e) => {
      const overlay = $('tutorial-overlay');
      if (!overlay || overlay.classList.contains('hidden')) return;
      if (e.key === 'Escape') {
        closeTutorialViewer();
      }
    });

    if ($('btn-toggle-privacy')) {
      $('btn-toggle-privacy').addEventListener('click', () => {
        state.service.privacyExpanded = !state.service.privacyExpanded;
        renderServiceDoc('privacy');
      });
    }
    if ($('btn-toggle-notice')) {
      $('btn-toggle-notice').addEventListener('click', () => {
        state.service.noticeExpanded = !state.service.noticeExpanded;
        renderServiceDoc('notice');
      });
    }
    if ($('btn-toggle-license')) {
      $('btn-toggle-license').addEventListener('click', () => {
        state.service.licenseExpanded = !state.service.licenseExpanded;
        renderServiceDoc('license');
      });
    }
    if ($('btn-toggle-notices')) {
      $('btn-toggle-notices').addEventListener('click', () => {
        state.service.thirdPartyExpanded = !state.service.thirdPartyExpanded;
        renderServiceDoc('third_party');
      });
    }
    if ($('service-contacts-grid')) {
      $('service-contacts-grid').addEventListener('click', (e) => {
        const btn = e.target.closest('[data-contact-idx]');
        if (!btn) return;
        const idx = Number(btn.dataset.contactIdx);
        const target = (state.service.contacts || []).find((c) => c.index === idx);
        if (target && target.body) {
          copyText(target.body, t('service.copied_contact', { title: target.title }));
        }
      });
    }

    // 首页：导入衣柜（点击选择或拖拽 .zip 文件进来，自动新建账号，不影响已有账号）
    const finishImportRes = async (res) => {
      if (res && res.cancelled) return;
      if (res && res.ok) {
        if (typeof loadAccounts === 'function') await loadAccounts();
        await loadStats();
        if (typeof loadWarehouse === 'function') loadWarehouse();
        showToast(t('manage.import_ok_acc', { name: res.account_name || '', n: res.count || 0 }));
      } else {
        showToast((res && res.error) || t('manage.import_fail'));
      }
    };
    if ($('btn-import-personal')) {
      $('btn-import-personal').addEventListener('click', async () => {
        const a = api();
        if (!a || typeof a.import_personal_data !== 'function') return;
        const res = await a.import_personal_data();
        await finishImportRes(res);
      });
    }
    const importDropzone = $('home-import-dropzone');
    if (importDropzone) {
      let dragDepth = 0;
      const setDragState = (on) => {
        importDropzone.classList.toggle('is-dragover', on);
        const hintEl = $('home-import-hint');
        if (hintEl) hintEl.textContent = on ? t('home.import_drop_active') : t('home.import_drop_hint');
      };
      window.addEventListener('dragover', (e) => { e.preventDefault(); });
      window.addEventListener('drop', (e) => {
        if (!importDropzone.contains(e.target)) e.preventDefault();
      });
      importDropzone.addEventListener('dragenter', (e) => {
        e.preventDefault();
        e.stopPropagation();
        dragDepth += 1;
        setDragState(true);
      });
      importDropzone.addEventListener('dragover', (e) => {
        e.preventDefault();
        e.stopPropagation();
        if (e.dataTransfer) e.dataTransfer.dropEffect = 'copy';
      });
      importDropzone.addEventListener('dragleave', (e) => {
        e.preventDefault();
        e.stopPropagation();
        dragDepth = Math.max(0, dragDepth - 1);
        if (dragDepth === 0) setDragState(false);
      });
      importDropzone.addEventListener('drop', (e) => {
        e.preventDefault();
        e.stopPropagation();
        dragDepth = 0;
        setDragState(false);
        const files = e.dataTransfer && e.dataTransfer.files;
        if (!files || !files.length) return;
        const file = files[0];
        if (!file.name || !file.name.toLowerCase().endsWith('.zip')) {
          showToast(t('home.import_only_zip'));
          return;
        }
        const a = api();
        if (!a || typeof a.import_personal_data_bytes !== 'function') return;
        const reader = new FileReader();
        reader.onload = async () => {
          try {
            const dataUrl = String(reader.result || '');
            const b64 = dataUrl.includes(',') ? dataUrl.split(',', 2)[1] : dataUrl;
            const res = await a.import_personal_data_bytes(file.name, b64);
            await finishImportRes(res);
          } catch (err) {
            showToast(t('manage.import_fail'));
          }
        };
        reader.onerror = () => showToast(t('manage.import_fail'));
        reader.readAsDataURL(file);
      });
    }

    // 手动主动查看更新按钮
    if ($('btn-check-update-manual')) {
      $('btn-check-update-manual').addEventListener('click', async () => {
        const btn = $('btn-check-update-manual');
        if (btn.disabled) return;
        btn.disabled = true;
        btn.textContent = t('update.checking_btn');
        try {
          await loadUpdateStatus(true, true);
        } finally {
          btn.textContent = t('home.check_update');
          btn.disabled = false;
        }
      });
    }

    // 版本号 / 更新状态点击
    window.__nikki_update_progress = (p) => {
      const btn = $('btn-update-status');
      if (!btn || !p) return;
      btn.classList.remove('is-latest', 'is-available');
      btn.classList.add('is-checking');
      btn.textContent = p.text || t('update.updating_btn');
    };

    if ($('btn-update-status')) {
      $('btn-update-status').addEventListener('click', async () => {
        const a = api();
        if (!a) return;
        const btn = $('btn-update-status');
        if (btn.disabled) return;
        const cur = state.updateStatus;
        if (cur && cur.has_update && typeof a.perform_update === 'function') {
          let restarting = false;
          btn.disabled = true;
          btn.classList.remove('is-latest', 'is-available');
          btn.classList.add('is-checking');
          btn.textContent = t('update.preparing');
          showToast(t('update.connecting'));
          try {
            const res = await a.perform_update();
            if (res && res.ok) {
              restarting = true;
              btn.classList.remove('is-checking', 'is-available');
              btn.classList.add('is-latest');
              btn.textContent = t('update.restarting');
              showToast(t('update.restarting_toast'));
              if (typeof a.restart_app === 'function') {
                await new Promise((r) => setTimeout(r, 700));
                const rres = await a.restart_app();
                if (!rres || !rres.ok) {
                  restarting = false;
                  showToast((rres && rres.error) || t('update.manual_restart_toast'));
                  btn.textContent = t('update.manual_restart_btn');
                }
              } else {
                restarting = false;
                showToast(res.message || t('update.manual_restart_toast'));
                btn.textContent = t('update.manual_restart_btn');
              }
            } else {
              showToast((res && res.error) || t('update.net_fail'));
              renderUpdateStatus(cur);
            }
          } catch (err) {
            showToast(t('update.err', { err }));
            renderUpdateStatus(cur);
          } finally {
            if (!restarting) {
              btn.disabled = false;
            }
          }
          return;
        }
        btn.disabled = true;
        btn.classList.remove('is-latest', 'is-available');
        btn.classList.add('is-checking');
        btn.textContent = t('update.checking_btn');
        try {
          await loadUpdateStatus(true, true);
        } finally {
          btn.disabled = false;
        }
      });
    }

    // 服务页：获取更新滑块开关
    if ($('toggle-auto-update')) {
      $('toggle-auto-update').addEventListener('change', async (e) => {
        const enabled = !!e.target.checked;
        state.settings.auto_update_enabled = enabled;
        const a = api();
        if (a && typeof a.save_app_settings === 'function') {
          const cfg = await a.save_app_settings({ auto_update_enabled: enabled });
          if (cfg) applyAppSettings(cfg);
        }
        await loadUpdateStatus(true, false);
        showToast(enabled ? t('service.auto_on_toast') : t('service.auto_off_toast'));
      });
    }
  }

  // ==================== 页面 5：服务（教程、隐私政策、注意事项、联系方式） ====================
  function getFirstLine(text, fallback) {
    const raw = String(text || '').trim();
    if (!raw) return fallback;
    const first = raw.split(/\r?\n/).find((line) => line.trim().length > 0);
    return first ? first.trim() : fallback;
  }

  function renderServiceDoc(kind) {
    const map = {
      privacy: {
        textId: 'service-privacy-text',
        btnId: 'btn-toggle-privacy',
        raw: state.service.privacy,
        expanded: state.service.privacyExpanded,
        fallback: t('service.no_privacy'),
      },
      notice: {
        textId: 'service-notice-text',
        btnId: 'btn-toggle-notice',
        raw: state.service.notice,
        expanded: state.service.noticeExpanded,
        fallback: t('service.no_notice'),
      },
      license: {
        textId: 'service-license-text',
        btnId: 'btn-toggle-license',
        raw: state.service.license,
        expanded: state.service.licenseExpanded,
        fallback: t('service.no_license'),
      },
      third_party: {
        textId: 'service-notices-text',
        btnId: 'btn-toggle-notices',
        raw: state.service.thirdPartyNotices,
        expanded: state.service.thirdPartyExpanded,
        fallback: t('service.no_third_party'),
      },
    };
    const cfg = map[kind];
    if (!cfg) return;
    const textEl = $(cfg.textId);
    const btnEl = $(cfg.btnId);
    if (!textEl || !btnEl) return;

    const fullText = String(cfg.raw || '').replace(/\u200b/g, '').trim();
    const expanded = !!cfg.expanded;

    textEl.classList.toggle('collapsed', !expanded);
    textEl.textContent = expanded ? (fullText || cfg.fallback) : getFirstLine(fullText, cfg.fallback);

    btnEl.setAttribute('aria-expanded', expanded ? 'true' : 'false');
    const labelEl = btnEl.querySelector('.service-toggle-label');
    if (labelEl) labelEl.textContent = t(expanded ? 'service.collapse' : 'service.expand');
  }

  function renderServicePage() {
    const tutorials = state.service.tutorials || [];
    const metaEl = $('service-tutorial-meta');
    if (metaEl) {
      metaEl.textContent = t('service.tutorial_meta');
    }

    renderServiceDoc('privacy');
    renderServiceDoc('notice');
    renderServiceDoc('license');
    renderServiceDoc('third_party');

    const gridEl = $('service-contacts-grid');
    if (gridEl) {
      const contacts = state.service.contacts || [];
      gridEl.innerHTML = contacts.map((item) => {
        const title = escapeHtml(item.title || t('service.contact_fallback', { n: item.index }));
        const bodyRaw = item.body || '';
        const bodyHtml = bodyRaw
          ? escapeHtml(bodyRaw)
          : `<span style="opacity:0.6;">${escapeHtml(t('service.contact_empty'))}</span>`;
        const copyBtn = bodyRaw
          ? `<button class="btn btn-secondary btn-sm service-contact-copy" type="button" data-contact-idx="${escapeAttr(item.index)}">${escapeHtml(t('common.copy'))}</button>`
          : '';
        return `
          <div class="service-contact-card">
            <div class="service-contact-head">
              <div class="service-contact-title">${title}</div>
              ${copyBtn}
            </div>
            <div class="service-contact-body">${bodyHtml}</div>
          </div>
        `;
      }).join('');
    }
  }

  async function fetchLocalServiceText(url) {
    try {
      const resp = await fetch(url, { cache: 'no-store' });
      if (!resp.ok) return '';
      return await resp.text();
    } catch (_) {
      return '';
    }
  }

  async function loadServiceContent() {
    const a = api();
    let loaded = false;
    if (a && typeof a.get_service_content === 'function') {
      try {
        const res = await a.get_service_content();
        if (res && (res.privacy || res.notice || (res.contacts && res.contacts.length) || (res.tutorials && res.tutorials.length) || res.tutorial_guide_img)) {
          state.service.tutorials = Array.isArray(res.tutorials) ? res.tutorials : [];
          state.service.tutorialGuideImg = String(res.tutorial_guide_img || '');
          state.service.privacy = String(res.privacy || '');
          state.service.notice = String(res.notice || '');
          state.service.changelog = String(res.changelog || '');
          state.service.changelogHistory = String(res.changelog_history || '');
          state.service.license = String(res.license || '');
          state.service.thirdPartyNotices = String(res.third_party_notices || '');
          state.service.appVersion = String(res.app_version || '');
          state.service.contacts = Array.isArray(res.contacts) ? res.contacts : [];
          loaded = true;
        }
      } catch (e) {
        console.error('Load service content via API failed:', e);
      }
    }
    if (!loaded) {
      // 兜底：直接经由本地静态服务读取 service/*.txt，兼容旧版 exe 或接口不可用场景
      const [priv, notc, chg, chgHist, ...cTexts] = await Promise.all([
        fetchLocalServiceText('/service/privacy.txt'),
        fetchLocalServiceText('/service/notice.txt'),
        fetchLocalServiceText('/service/changelog.txt'),
        fetchLocalServiceText('/service/changelog_history.txt'),
        fetchLocalServiceText('/service/contacts/contact_1.txt'),
        fetchLocalServiceText('/service/contacts/contact_2.txt'),
        fetchLocalServiceText('/service/contacts/contact_3.txt'),
        fetchLocalServiceText('/service/contacts/contact_4.txt'),
        fetchLocalServiceText('/service/contacts/contact_5.txt'),
      ]);
      state.service.privacy = String(priv || '').trim();
      state.service.notice = String(notc || '').trim();
      state.service.changelog = String(chg || '').trim();
      state.service.changelogHistory = String(chgHist || '').trim();
      state.service.appVersion = state.service.appVersion || '1.1.2';
      state.service.contacts = cTexts.map((raw, i) => {
        const lines = String(raw || '').split(/\r?\n/);
        const title = (lines[0] || '').trim() || t('service.contact_fallback', { n: i + 1 });
        const body = lines.slice(1).join('\n').trim();
        return { index: i + 1, title, body, file: `service/contacts/contact_${i + 1}.txt` };
      });
    }
    renderServicePage();
  }

  function renderTutorialDocHtml() {
    const imgUrl = state.service.tutorialGuideImg || '/service/tutorial/box_guide.png';
    const imgBlock = imgUrl
      ? `<div class="tutorial-doc-img-wrap"><img class="tutorial-doc-img" src="${escapeAttr(safeUrl(imgUrl))}" alt=""><div class="tutorial-doc-caption">${escapeHtml(t('tut.s1_caption'))}</div></div>`
      : '';
    const sections = [
      { title: t('tut.s1_title'), body: t('tut.s1_body'), extra: imgBlock },
      { title: t('tut.s2_title'), body: t('tut.s2_body'), extra: '' },
      { title: t('tut.s3_title'), body: t('tut.s3_body'), extra: '' },
      { title: t('tut.s4_title'), body: t('tut.s4_body'), extra: '' },
      { title: t('tut.s5_title'), body: t('tut.s5_body'), extra: '' },
    ];
    return sections.map((s) => `
      <div class="tutorial-doc-sec">
        <h4 class="tutorial-doc-sec-title">${escapeHtml(s.title)}</h4>
        <div class="tutorial-doc-sec-text">${escapeHtml(s.body)}</div>
        ${s.extra}
      </div>
    `).join('');
  }

  async function openTutorialViewer() {
    await loadServiceContent();
    const docBody = $('tutorial-doc-body');
    if (docBody) {
      docBody.innerHTML = renderTutorialDocHtml();
      docBody.scrollTop = 0;
    }
    const overlay = $('tutorial-overlay');
    if (overlay) overlay.classList.remove('hidden');
  }

  function closeTutorialViewer() {
    const overlay = $('tutorial-overlay');
    if (overlay) overlay.classList.add('hidden');
  }

  // ==================== 全局输入框右键菜单（粘贴 / 复制 / 剪切 / 全选 / 清空） ====================
  function isEditableTextTarget(el) {
    if (!el || el.disabled || el.readOnly) return false;
    const tag = String(el.tagName || '').toLowerCase();
    if (tag === 'textarea') return true;
    if (tag !== 'input') return false;
    const type = String(el.getAttribute('type') || 'text').toLowerCase();
    return ['text', 'search', 'url', 'tel', 'email', 'password', 'number', ''].includes(type);
  }

  function initInputContextMenu() {
    let menuEl = null;
    let activeInput = null;
    let savedStart = 0;
    let savedEnd = 0;

    function closeMenu() {
      if (menuEl && menuEl.parentNode) {
        menuEl.parentNode.removeChild(menuEl);
      }
      menuEl = null;
      activeInput = null;
    }

    function dispatchValueChanged(el) {
      el.dispatchEvent(new Event('input', { bubbles: true }));
      el.dispatchEvent(new Event('change', { bubbles: true }));
    }

    function replaceSelection(el, text) {
      const val = String(el.value || '');
      const s = Math.max(0, Math.min(savedStart, val.length));
      const end = Math.max(s, Math.min(savedEnd, val.length));
      let insert = String(text || '');
      const maxLen = el.maxLength;
      if (typeof maxLen === 'number' && maxLen > 0) {
        const remain = Math.max(0, maxLen - (val.length - (end - s)));
        insert = insert.slice(0, remain);
      }
      try {
        el.setRangeText(insert, s, end, 'end');
      } catch (_) {
        el.value = val.slice(0, s) + insert + val.slice(end);
        const caret = s + insert.length;
        try { el.setSelectionRange(caret, caret); } catch (__) {}
      }
      el.focus();
      dispatchValueChanged(el);
    }

    async function readClipboard() {
      const a = api();
      if (a && typeof a.get_clipboard_text === 'function') {
        try {
          const res = await a.get_clipboard_text();
          if (res && res.ok) return String(res.text || '');
        } catch (_) {}
      }
      if (navigator.clipboard && navigator.clipboard.readText) {
        try {
          return String(await navigator.clipboard.readText() || '');
        } catch (_) {}
      }
      return '';
    }

    async function writeClipboard(text) {
      const a = api();
      if (a && typeof a.set_clipboard_text === 'function') {
        try {
          const res = await a.set_clipboard_text(String(text || ''));
          if (res && res.ok) return true;
        } catch (_) {}
      }
      if (navigator.clipboard && navigator.clipboard.writeText) {
        try {
          await navigator.clipboard.writeText(String(text || ''));
          return true;
        } catch (_) {}
      }
      return false;
    }

    document.addEventListener('contextmenu', (e) => {
      const target = e.target && e.target.closest ? e.target.closest('input, textarea') : null;
      if (!isEditableTextTarget(target)) {
        closeMenu();
        return;
      }
      e.preventDefault();
      closeMenu();

      activeInput = target;
      const val = String(target.value || '');
      let s = val.length;
      let end = val.length;
      try {
        if (typeof target.selectionStart === 'number') s = target.selectionStart;
        if (typeof target.selectionEnd === 'number') end = target.selectionEnd;
      } catch (_) {}
      savedStart = s;
      savedEnd = end;
      const hasSel = end > s;
      const hasVal = val.length > 0;
      const selectedText = hasSel ? val.slice(s, end) : '';

      const menu = document.createElement('div');
      menu.className = 'input-ctx-menu';

      const makeItem = (label, shortcut, disabled, onClick) => {
        const btn = document.createElement('button');
        btn.type = 'button';
        btn.className = 'input-ctx-item';
        btn.disabled = !!disabled;
        const left = document.createElement('span');
        left.textContent = label;
        btn.appendChild(left);
        if (shortcut) {
          const right = document.createElement('span');
          right.className = 'input-ctx-shortcut';
          right.textContent = shortcut;
          btn.appendChild(right);
        }
        btn.addEventListener('mousedown', (ev) => {
          ev.preventDefault();
          ev.stopPropagation();
          if (btn.disabled) return;
          const el = activeInput;
          closeMenu();
          if (el) onClick(el);
        });
        return btn;
      };

      menu.appendChild(makeItem(t('ctx.paste'), 'Ctrl+V', false, async (el) => {
        const txt = await readClipboard();
        if (txt) {
          replaceSelection(el, txt);
        } else {
          showToast(t('ctx.clip_empty'));
        }
      }));
      menu.appendChild(makeItem(t('ctx.copy'), 'Ctrl+C', !hasSel, async () => {
        if (selectedText) await writeClipboard(selectedText);
      }));
      menu.appendChild(makeItem(t('ctx.cut'), 'Ctrl+X', !hasSel, async (el) => {
        if (!selectedText) return;
        await writeClipboard(selectedText);
        replaceSelection(el, '');
      }));

      const sep = document.createElement('div');
      sep.className = 'input-ctx-sep';
      menu.appendChild(sep);

      menu.appendChild(makeItem(t('ctx.select_all'), 'Ctrl+A', !hasVal, (el) => {
        el.focus();
        try { el.select(); } catch (_) {}
      }));
      menu.appendChild(makeItem(t('ctx.clear'), '', !hasVal, (el) => {
        savedStart = 0;
        savedEnd = String(el.value || '').length;
        replaceSelection(el, '');
      }));

      document.body.appendChild(menu);
      menuEl = menu;

      const rect = menu.getBoundingClientRect();
      const pad = 6;
      let left = e.clientX;
      let top = e.clientY;
      if (left + rect.width + pad > window.innerWidth) {
        left = Math.max(pad, window.innerWidth - rect.width - pad);
      }
      if (top + rect.height + pad > window.innerHeight) {
        top = Math.max(pad, window.innerHeight - rect.height - pad);
      }
      menu.style.left = `${left}px`;
      menu.style.top = `${top}px`;
    });

    document.addEventListener('mousedown', (e) => {
      if (menuEl && !menuEl.contains(e.target)) closeMenu();
    });
    document.addEventListener('keydown', (e) => {
      if (e.key === 'Escape') closeMenu();
    });
    window.addEventListener('resize', closeMenu);
    window.addEventListener('blur', closeMenu);
    window.addEventListener('scroll', closeMenu, true);
  }

  function renderUpdateStatus(info) {
    state.updateStatus = info || null;
    const badgeEl = $('app-version-badge');
    const btnEl = $('btn-update-status');
    const descEl = $('service-update-desc');
    if (badgeEl && info && info.app_version) {
      badgeEl.textContent = `v${info.app_version}`;
    }
    if (btnEl) {
      btnEl.classList.remove('is-latest', 'is-available', 'is-checking');
      if (info && info.has_update) {
        btnEl.classList.add('is-available');
        btnEl.textContent = t('home.update_available');
        const verTip = t('update.latest_tip', { v: info.latest_version || info.app_version || '' });
        const dataTip = info.latest_data_version ? t('update.data_tip', { v: info.latest_data_version }) : '';
        btnEl.title = verTip + dataTip;
      } else if (info && (info.ok === false || info.status === 'check_failed')) {
        btnEl.textContent = t('home.update_check_failed');
        btnEl.title = (info && info.message) || t('update.click_check');
      } else {
        btnEl.classList.add('is-latest');
        btnEl.textContent = t('home.up_to_date');
        btnEl.title = (info && info.message) || t('update.click_check');
      }
    }
    if (descEl && info) {
      if (info.enabled === false) {
        descEl.textContent = t('service.auto_off_desc');
      } else if (info.has_update) {
        descEl.textContent = t('service.auto_found_desc', { v: info.latest_version || info.app_version || '' });
      } else if (info.configured === false) {
        descEl.textContent = t('service.auto_ready_desc');
      } else {
        descEl.textContent = t('service.auto_update_desc');
      }
    }
  }

  async function loadUpdateStatus(forceCheck = false, notify = false) {
    const a = api();
    if (!a || typeof a.get_update_status !== 'function') return;
    try {
      const info = await a.get_update_status(!!forceCheck);
      if (info) {
        renderUpdateStatus(info);
        if (notify) {
          showToast(info.has_update ? t('update.found_home_toast') : (info.message || t('home.up_to_date')));
        }
      }
    } catch (e) {
      console.error('Check update status failed:', e);
      renderUpdateStatus({ ok: false, status: 'check_failed', has_update: false,
        app_version: (state.updateStatus && state.updateStatus.app_version) || '',
        message: t('upd.msg_check_failed') });
      if (notify) showToast(t('upd.msg_check_failed'));
    }
  }

  function stripServiceLeadLine(raw) {
    const lines = String(raw || '').replace(/\u200b/g, '').trim().split(/\r?\n/);
    if (lines.length > 1 && lines[0].trim() === t('service.privacy_lead')) {
      lines.shift();
    }
    return lines.join('\n').trim();
  }

  function initStartupNoticeModal(currentVersion, pendingSteps) {
    const overlay = $('startup-notice-overlay');
    const titleEl = $('startup-notice-title');
    const stepEl = $('startup-notice-step');
    const bodyEl = $('startup-notice-body');
    const ackBtn = $('btn-startup-notice-ack');
    if (!overlay || !titleEl || !stepEl || !bodyEl || !ackBtn) return;
    if (!Array.isArray(pendingSteps) || !pendingSteps.length) return;

    let stepIdx = 0;
    let tutIdx = 0;
    const tutorials = state.service.tutorials || [];

    function renderStep() {
      const stepKind = pendingSteps[stepIdx];
      stepEl.textContent = `${stepIdx + 1} / ${pendingSteps.length}`;
      if (stepKind === 'privacy_notice') {
        titleEl.textContent = t('startup.privacy_notice');
        ackBtn.textContent = t('startup.ack_forever');
        const priv = stripServiceLeadLine(state.service.privacy) || t('service.no_privacy');
        const notc = stripServiceLeadLine(state.service.notice) || t('service.no_notice');
        bodyEl.innerHTML = `
          <div class="startup-section-label">${escapeHtml(t('startup.privacy_sec'))}</div>
          <div class="startup-text">${escapeHtml(priv)}</div>
          <hr class="startup-divider">
          <div class="startup-section-label">${escapeHtml(t('startup.notice_sec'))}</div>
          <div class="startup-text">${escapeHtml(notc)}</div>
        `;
      } else if (stepKind === 'tutorial') {
        titleEl.textContent = t('tut.title');
        ackBtn.textContent = t('startup.ack_forever');
        bodyEl.innerHTML = renderTutorialDocHtml();
      } else {
        titleEl.textContent = t('startup.changelog_title');
        ackBtn.textContent = t('startup.ack_version');
        const chg = String(state.service.changelog || '').trim() || t('startup.current_ver', { v: currentVersion });
        bodyEl.innerHTML = `
          <div class="startup-section-label">${escapeHtml(t('startup.current_ver', { v: currentVersion }))}</div>
          <div class="startup-text">${escapeHtml(chg)}</div>
        `;
      }
      bodyEl.scrollTop = 0;
    }

    ackBtn.onclick = async () => {
      const stepKind = pendingSteps[stepIdx];
      const a = api();
      if (stepKind === 'privacy_notice') {
        state.settings.ack_privacy_notice_forever = true;
        if (a && typeof a.save_app_settings === 'function') {
          try { await a.save_app_settings({ ack_privacy_notice_forever: true }); } catch (_) {}
        }
      } else if (stepKind === 'tutorial') {
        state.settings.ack_tutorial_forever = true;
        if (a && typeof a.save_app_settings === 'function') {
          try { await a.save_app_settings({ ack_tutorial_forever: true }); } catch (_) {}
        }
      } else {
        state.settings.startup_notice_ack_version = currentVersion;
        if (a && typeof a.save_app_settings === 'function') {
          try { await a.save_app_settings({ startup_notice_ack_version: currentVersion }); } catch (_) {}
        }
      }
      if (stepIdx < pendingSteps.length - 1) {
        stepIdx += 1;
        renderStep();
        return;
      }
      overlay.classList.add('hidden');
    };

    renderStep();
    overlay.classList.remove('hidden');
  }

  async function bootstrap() {
    bindEvents();
    bindManualEntryEvents();
    initInputContextMenu();

    // 绑定首页 & 设置语言切换与新建账号弹窗
    const homeLangSel = $('home-ui-lang-sel');
    if (homeLangSel) {
      homeLangSel.addEventListener('change', (e) => changeUiLanguage(e.target.value));
    }
    const uiLangSel = $('sel-ui-language');
    if (uiLangSel) {
      uiLangSel.addEventListener('change', (e) => changeUiLanguage(e.target.value));
    }
    const itemLangSel = $('sel-item-language');
    if (itemLangSel) {
      itemLangSel.addEventListener('change', (e) => changeItemLanguage(e.target.value));
    }
    const caOverlay = $('create-account-overlay');
    if (caOverlay) {
      caOverlay.addEventListener('click', (e) => { if (e.target === caOverlay) closeCreateAccountModal(); });
      if ($('btn-create-acc-close')) $('btn-create-acc-close').addEventListener('click', closeCreateAccountModal);
      if ($('btn-create-acc-cancel')) $('btn-create-acc-cancel').addEventListener('click', closeCreateAccountModal);
      document.querySelectorAll('input[name="create-acc-region"]').forEach((r) => {
        r.addEventListener('change', () => {
          document.querySelectorAll('.region-radio-card').forEach((c) => c.classList.remove('is-selected'));
          const card = r.closest('.region-radio-card');
          if (card) card.classList.add('is-selected');
        });
      });
      if ($('btn-create-acc-ok')) {
        $('btn-create-acc-ok').addEventListener('click', async () => {
          const a = api();
          if (!a || typeof a.create_account !== 'function') return;
          const name = ($('create-acc-name-input') && $('create-acc-name-input').value.trim()) || '';
          const checked = document.querySelector('input[name="create-acc-region"]:checked');
          const region = checked ? checked.value : 'cn';
          const res = await a.create_account(name, region);
          if (res && res.ok) {
            closeCreateAccountModal();
            renderAccounts(res);
            await loadStats();
            if (typeof loadGallery === 'function') loadGallery(true);
            if (typeof loadMakeupGallery === 'function') loadMakeupGallery(true);
            if (typeof loadWarehouse === 'function') loadWarehouse();
            showToast(t('home.create_account'));
          } else {
            showToast((res && res.error) || t('common.create_fail'));
          }
        });
      }
    }

    const a = api();
    if (!a) return;
    try {
      // 必须先拿到 i18n 词典与外观设置，再渲染账号/筛选/统计/服务页，杜绝动态内容显示原始键名
      const [appearance, appSettings, i18nBundle] = await Promise.all([
        a.get_appearance(),
        typeof a.get_app_settings === 'function' ? a.get_app_settings() : Promise.resolve({ substitute_count: 5 }),
        typeof a.get_i18n_bundle === 'function' ? a.get_i18n_bundle('') : Promise.resolve(null),
      ]);
      if (i18nBundle && i18nBundle.strings) {
        state.i18n.lang = i18nBundle.lang || (appSettings && appSettings.ui_language) || 'zh';
        state.i18n.strings = i18nBundle.strings;
        state.i18n.meta = i18nBundle.item_meta || {};
      }
      if (appSettings) {
        state.i18n.itemLang = appSettings.item_language || 'follow';
        if (Array.isArray(appSettings.supported_languages)) {
          state.i18n.supportedLanguages = appSettings.supported_languages;
        }
      }
      populateLanguageSelectors();
      applyI18n();
      applyAppearance(appearance);
      applyAppSettings(appSettings);
      await Promise.all([
        initFilterOptions(),
        loadStats(),
        loadAccounts(),
        loadServiceContent(),
      ]);
      if (typeof bindV130Events === 'function') bindV130Events();
      if (typeof loadManualOverrides === 'function') loadManualOverrides();
      if (!state.hasAccounts) {
        switchNav('home');
      }
      await loadUpdateStatus(false, false);
      const curVer = (state.updateStatus && state.updateStatus.app_version) || state.service.appVersion || '';
      const pendingSteps = [];
      if (!(appSettings && appSettings.ack_privacy_notice_forever)) {
        pendingSteps.push('privacy_notice');
      }
      if (!(appSettings && appSettings.ack_tutorial_forever)) {
        pendingSteps.push('tutorial');
      }
      if (String((appSettings && appSettings.startup_notice_ack_version) || '') !== curVer) {
        pendingSteps.push('changelog');
      }
      if (pendingSteps.length) {
        initStartupNoticeModal(curVer, pendingSteps);
      }
    } catch (e) {
      console.error('Bootstrap failed:', e);
    }
  }

  // ==================== 手动录入（衣柜 + 妆容总和）弹窗 ====================
  const _manualState = {
    mode: 'items',
    cat: '',
    rarities: [],
    tags: [],
    tagMode: 'any',
    ownedFilter: 'all',
    search: '',
    page: 1,
    totalPages: 1,
    bound: false,
  };

  function bindManualEntryEvents() {
    if (_manualState.bound) return;
    _manualState.bound = true;
    const overlay = $('manual-entry-overlay');
    if (!overlay) return;

    const closeMain = () => overlay.classList.add('hidden');
    const closeItem = () => {
      const io = $('manual-item-overlay');
      if (io) io.classList.add('hidden');
    };

    if ($('btn-manual-entry-close')) $('btn-manual-entry-close').addEventListener('click', closeMain);
    overlay.addEventListener('click', (e) => { if (e.target === overlay) closeMain(); });
    if ($('btn-manual-item-close')) $('btn-manual-item-close').addEventListener('click', closeItem);
    if ($('btn-manual-item-cancel')) $('btn-manual-item-cancel').addEventListener('click', closeItem);
    const itemOv = $('manual-item-overlay');
    if (itemOv) itemOv.addEventListener('click', (e) => { if (e.target === itemOv) closeItem(); });

    document.addEventListener('keydown', (e) => {
      if (e.key !== 'Escape') return;
      if ($('account-confirm-overlay') && !$('account-confirm-overlay').classList.contains('hidden')) return;
      if ($('manual-item-overlay') && !$('manual-item-overlay').classList.contains('hidden')) {
        closeItem();
        return;
      }
      if ($('filter-overlay') && !$('filter-overlay').classList.contains('hidden')) return;
      if (!overlay.classList.contains('hidden')) closeMain();
    });

    let sTimer = null;
    if ($('manual-search-input')) {
      $('manual-search-input').addEventListener('input', (e) => {
        _manualState.search = e.target.value.trim();
        _manualState.page = 1;
        clearTimeout(sTimer);
        sTimer = setTimeout(loadManualCatalog, 200);
      });
    }
    if ($('manual-cat-sel')) {
      $('manual-cat-sel').addEventListener('change', (e) => {
        _manualState.cat = e.target.value || '';
        _manualState.page = 1;
        loadManualCatalog();
      });
    }
    if ($('btn-open-manual-filter')) {
      $('btn-open-manual-filter').addEventListener('click', () => openFilterModal('manual'));
    }
    overlay.querySelectorAll('.manual-mode-seg .seg-btn').forEach((btn) => {
      btn.addEventListener('click', () => {
        overlay.querySelectorAll('.manual-mode-seg .seg-btn').forEach((b) => b.classList.toggle('active', b === btn));
        _manualState.mode = btn.dataset.manualMode || 'items';
        _manualState.page = 1;
        const catWrap = $('manual-cat-sel')?.closest('.select-wrap');
        if (catWrap) catWrap.classList.toggle('hidden', _manualState.mode === 'suits');
        loadManualCatalog();
      });
    });
    overlay.querySelectorAll('.manual-owned-seg .seg-btn').forEach((btn) => {
      btn.addEventListener('click', () => {
        overlay.querySelectorAll('.manual-owned-seg .seg-btn').forEach((b) => b.classList.toggle('active', b === btn));
        _manualState.ownedFilter = btn.dataset.owned || 'all';
        _manualState.page = 1;
        loadManualCatalog();
      });
    });
    if ($('btn-manual-clear-filters')) {
      $('btn-manual-clear-filters').addEventListener('click', () => {
        _manualState.cat = '';
        _manualState.rarities = [];
        _manualState.tags = [];
        _manualState.tagMode = 'any';
        _manualState.search = '';
        _manualState.ownedFilter = 'all';
        _manualState.page = 1;
        if ($('manual-search-input')) $('manual-search-input').value = '';
        if ($('manual-cat-sel')) $('manual-cat-sel').value = '';
        overlay.querySelectorAll('.manual-owned-seg .seg-btn').forEach((b) => b.classList.toggle('active', b.dataset.owned === 'all'));
        renderActiveFilterBar('manual');
        loadManualCatalog();
      });
    }
    if ($('btn-manual-prev')) {
      $('btn-manual-prev').addEventListener('click', () => {
        if (_manualState.page > 1) { _manualState.page -= 1; loadManualCatalog(); }
      });
    }
    if ($('btn-manual-next')) {
      $('btn-manual-next').addEventListener('click', () => {
        if (_manualState.page < _manualState.totalPages) { _manualState.page += 1; loadManualCatalog(); }
      });
    }
  }

  async function openManualEntryModal(presetCat) {
    const overlay = $('manual-entry-overlay');
    if (!overlay) return;
    // 必须最先同步绑定全部事件监听，绝不阻塞在异步接口之后
    bindManualEntryEvents();
    if (presetCat === '__ALL_MAKEUPS__') {
      _manualState.mode = 'items';
      _manualState.cat = '__ALL_MAKEUPS__';
      _manualState.tags = [];
      _manualState.page = 1;
      overlay.querySelectorAll('.manual-mode-seg .seg-btn').forEach((b) => {
        b.classList.toggle('active', b.dataset.manualMode === 'items');
      });
      const catWrap = $('manual-cat-sel')?.closest('.select-wrap');
      if (catWrap) catWrap.classList.remove('hidden');
    } else if (presetCat === '' && _manualState.cat === '__ALL_MAKEUPS__') {
      _manualState.cat = '';
      _manualState.page = 1;
    }
    overlay.classList.remove('hidden');
    renderActiveFilterBar('manual');

    try {
      const meta = await getManualMeta();
      const sel = $('manual-cat-sel');
      if (sel && (!sel.options.length || sel.dataset.lang !== state.i18n.lang)) {
        const clothOpts = (meta.cloth_categories || []).map((c) =>
          `<option value="${escapeHtml(c)}">${escapeHtml(tCat(c))}</option>`
        ).join('');
        const mkOpts = (meta.makeup_categories || []).map((c) =>
          `<option value="妆容/${escapeHtml(c)}">${escapeHtml(tCat(c))}</option>`
        ).join('');
        sel.innerHTML =
          `<option value="">${escapeHtml(t('manual.cat_all_both'))}</option>` +
          `<option value="__ALL_CLOTHES__">${escapeHtml(t('manual.cat_all_clothes'))}</option>` +
          `<option value="__ALL_MAKEUPS__">${escapeHtml(t('manual.cat_all_makeups'))}</option>` +
          (clothOpts ? `<optgroup label="${escapeHtml(t('manual.group_clothes'))}">${clothOpts}</optgroup>` : '') +
          (mkOpts ? `<optgroup label="${escapeHtml(t('manual.group_makeups'))}">${mkOpts}</optgroup>` : '');
        sel.dataset.lang = state.i18n.lang;
      }
      if (sel) sel.value = _manualState.cat || '';
    } catch (e) {
      console.error('openManualEntryModal meta error:', e);
    }

    await loadManualCatalog();
  }

  async function loadManualCatalog() {
    const a = api();
    if (!a) return;
    const grid = $('manual-catalog-grid');
    const empty = $('manual-catalog-empty');
    let res = null;
    if (_manualState.mode === 'suits') {
      try {
        res = await a.search_suits_catalog({
          search: _manualState.search,
          rarities: _manualState.rarities,
          owned_filter: _manualState.ownedFilter,
          display_mode: (state.settings && state.settings.display_image_mode) || 'onbody',
          page: _manualState.page,
          page_size: 36,
        });
      } catch (e) {
        console.error('search_suits_catalog failed:', e);
        showToast(t('common.load_fail') + (e && e.message ? e.message : e));
      }
      if (!res || !res.ok || !res.items || !res.items.length) {
        if (grid) grid.innerHTML = '';
        if (empty) empty.classList.remove('hidden');
        if ($('manual-result-count')) $('manual-result-count').textContent = t('suits.summary_total', { n: 0 });
        if ($('manual-page-info')) $('manual-page-info').textContent = '1 / 1';
        if ($('btn-manual-prev')) $('btn-manual-prev').disabled = true;
        if ($('btn-manual-next')) $('btn-manual-next').disabled = true;
        _manualState.totalPages = 1;
        return;
      }
      empty.classList.add('hidden');
      _manualState.page = res.page;
      _manualState.totalPages = res.total_pages;
      $('manual-result-count').textContent = t('suits.summary_total', { n: res.total });
      $('manual-page-info').textContent = `${res.page} / ${res.total_pages}`;
      $('btn-manual-prev').disabled = res.page <= 1;
      $('btn-manual-next').disabled = res.page >= res.total_pages;
      grid.innerHTML = res.items.map((s) => {
        const cls = ['manual-card'];
        if (s.completed) cls.push('is-owned');
        const bCls = s.completed ? 'is-glow' : (s.owned_pieces > 0 ? 'is-owned' : 'is-unowned');
        const bTxt = s.completed ? t('suits.completed_badge') : `${s.owned_pieces}/${s.total_pieces}`;
        return `
          <button type="button" class="${cls.join(' ')}" data-suit-id="${escapeHtml(s.id)}">
            <div class="manual-card-img-wrap">
              <img src="${escapeAttr(safeUrl(s.thumb_url))}" loading="lazy" alt="">
            </div>
            <div class="manual-card-name">${escapeHtml(s.name)}</div>
            <div class="manual-card-cat">${escapeHtml(s.rarity ? `${s.rarity}★` : '')}${s.sources && s.sources[0] ? ' · ' + escapeHtml(s.sources[0]) : ''}</div>
            <div class="manual-card-badges"><span class="manual-badge ${bCls}">${escapeHtml(bTxt)}</span></div>
          </button>
        `;
      }).join('');
      grid.querySelectorAll('.manual-card[data-suit-id]').forEach((btn) => {
        btn.addEventListener('click', () => openManualSuitEditor(btn.dataset.suitId));
      });
      return;
    }
    try {
      res = await a.search_manual_catalog({
        scope: 'all',
        cat_filter: _manualState.cat,
        rarities: _manualState.rarities,
        tags: _manualState.tags,
        tag_mode: _manualState.tagMode,
        owned_filter: _manualState.ownedFilter,
        search: _manualState.search,
        page: _manualState.page,
        page_size: 48,
      });
    } catch (e) {
      console.error('search_manual_catalog failed:', e);
      showToast(t('common.load_fail') + (e && e.message ? e.message : e));
    }
    if (!res || !res.ok || !res.items || !res.items.length) {
      if (grid) grid.innerHTML = '';
      if (empty) empty.classList.remove('hidden');
      if ($('manual-result-count')) $('manual-result-count').textContent = t('filter.summary_makeups', { n: 0 });
      if ($('manual-page-info')) $('manual-page-info').textContent = '1 / 1';
      if ($('btn-manual-prev')) $('btn-manual-prev').disabled = true;
      if ($('btn-manual-next')) $('btn-manual-next').disabled = true;
      _manualState.totalPages = 1;
      return;
    }
    empty.classList.add('hidden');
    _manualState.page = res.page;
    _manualState.totalPages = res.total_pages;
    $('manual-result-count').textContent = t('filter.summary_makeups', { n: res.total });
    $('manual-page-info').textContent = `${res.page} / ${res.total_pages}`;
    $('btn-manual-prev').disabled = res.page <= 1;
    $('btn-manual-next').disabled = res.page >= res.total_pages;

    grid.innerHTML = res.items.map((it) => {
      const statusBadges = [];
      if (it.owned) {
        statusBadges.push(`<span class="manual-badge is-owned">${escapeHtml(t('common.owned'))}</span>`);
        if (it.glowed_up) statusBadges.push(`<span class="manual-badge is-glow">${escapeHtml(t('cloth.stamp_glow'))}</span>`);
        if (it.evolution_stage > 0) statusBadges.push(`<span class="manual-badge is-evo">${escapeHtml(t('cloth.stamp_evo', { n: it.evolution_stage }))}</span>`);
      } else {
        statusBadges.push(`<span class="manual-badge is-unowned">${escapeHtml(t('common.unowned'))}</span>`);
      }
      return `
        <button type="button" class="manual-card ${it.owned ? 'is-owned' : ''}" data-kind="${escapeAttr(it.kind)}" data-id="${escapeAttr(it.id)}">
          <div class="manual-card-img-wrap">
            <img src="${escapeAttr(safeUrl(it.thumb_url))}" loading="lazy" alt="">
            <span class="manual-kind-tag">${escapeHtml(t(it.kind === 'makeup' ? 'common.kind_makeup_short' : 'common.kind_cloth_short'))}</span>
          </div>
          <div class="manual-card-name">${escapeHtml(it.name)}</div>
          <div class="manual-card-cat">${escapeHtml(it.category_label || tCat(it.category_name))}</div>
          ${it.matched_variant_name ? `<div class="variant-match-pill" title="${escapeAttr(it.matched_variant_name)}">${escapeHtml(t('search.matched_variant', { name: it.matched_variant_name }))}</div>` : ''}
          <div class="manual-card-badges">${statusBadges.join('')}</div>
        </button>
      `;
    }).join('');
    grid.querySelectorAll('.manual-card').forEach((btn) => {
      btn.addEventListener('click', () => openManualItemEditor(btn.dataset.kind, btn.dataset.id));
    });
  }

  async function openManualSuitEditor(suitId) {
    const a = api();
    if (!a) return;
    bindManualEntryEvents();
    const overlay = $('manual-item-overlay');
    const body = $('manual-item-body');
    const saveBtn = $('btn-manual-item-save');
    if (!overlay || !body || !saveBtn) return;

    try {
      const res = await a.get_suit_detail_for_manual(suitId);
      if (!res || !res.ok || !res.suit) {
        showToast((res && res.error) || t('common.op_fail'));
        return;
      }
      const s = res.suit;
      const pieces = res.pieces || [];
      $('manual-item-title').textContent = t('suits.edit_title', { name: s.name });
      const rowsHtml = pieces.map((p) => {
        const evoOpts = [];
        for (let i = 0; i <= (p.max_evo || 0); i++) {
          evoOpts.push(`<option value="${i}"${p.evolution_stage === i ? ' selected' : ''}>${i === 0 ? escapeHtml(t('suits.evo_none')) : escapeHtml(t('cloth.stamp_evo', { n: i }))}</option>`);
        }
        return `
          <div class="manual-suit-row" data-cloth-id="${escapeAttr(p.id)}" data-has-glow="${p.has_glow_up ? '1' : '0'}" data-max-evo="${escapeAttr(p.max_evo || 0)}">
            <img src="${escapeAttr(safeUrl(p.thumb_url))}" alt="">
            <div class="manual-suit-row-info">
              <div class="manual-suit-row-name">${escapeHtml(p.name)}</div>
              <div class="manual-suit-row-cat">${escapeHtml(p.category_label || p.category_name)}</div>
            </div>
            <div class="manual-suit-row-ctrls">
              <label><input type="checkbox" class="ms-owned" ${p.owned ? 'checked' : ''}>${escapeHtml(t('common.owned'))}</label>
              ${p.has_glow_up ? `<label><input type="checkbox" class="ms-glow" ${p.glowed_up ? 'checked' : ''}>${escapeHtml(t('cloth.stamp_glow'))}</label>` : ''}
              ${p.max_evo > 0 ? `<select class="ms-evo">${evoOpts.join('')}</select>` : ''}
            </div>
          </div>
        `;
      }).join('');
      body.innerHTML = `
        <div class="manual-item-hero">
          <img src="${escapeAttr(safeUrl(s.thumb_url))}" alt="">
          <div class="manual-item-meta">
            <div class="manual-item-name">${escapeHtml(s.name)}</div>
            <div class="manual-card-cat">${escapeHtml(s.owned_pieces + ' / ' + s.total_pieces)}${s.sources && s.sources[0] ? ' · ' + escapeHtml(s.sources[0]) : ''}</div>
          </div>
        </div>
        <div class="suit-batch-bar">
          <button type="button" class="btn btn-secondary btn-sm" data-suit-batch="base">${escapeHtml(t('suits.batch_base'))}</button>
          <button type="button" class="btn btn-secondary btn-sm" data-suit-batch="glow">${escapeHtml(t('suits.batch_glow'))}</button>
          <button type="button" class="btn btn-secondary btn-sm" data-suit-batch="evo_max">${escapeHtml(t('suits.batch_evo_max'))}</button>
          <button type="button" class="btn btn-secondary btn-sm" data-suit-batch="clear">${escapeHtml(t('suits.batch_clear'))}</button>
        </div>
        <div class="manual-suit-list">${rowsHtml}</div>
      `;
      body.querySelectorAll('.manual-suit-row').forEach((row) => {
        const ownEl = row.querySelector('.ms-owned');
        const glowEl = row.querySelector('.ms-glow');
        const evoEl = row.querySelector('.ms-evo');
        if (ownEl) {
          ownEl.addEventListener('change', () => {
            if (!ownEl.checked) {
              if (glowEl) glowEl.checked = false;
              if (evoEl) evoEl.value = '0';
            }
          });
        }
        if (glowEl) {
          glowEl.addEventListener('change', () => {
            if (glowEl.checked && ownEl) ownEl.checked = true;
          });
        }
        if (evoEl) {
          evoEl.addEventListener('change', () => {
            if (Number(evoEl.value || 0) > 0 && ownEl) ownEl.checked = true;
          });
        }
      });
      body.querySelectorAll('[data-suit-batch]').forEach((btn) => {
        btn.addEventListener('click', () => {
          const act = btn.dataset.suitBatch;
          body.querySelectorAll('.manual-suit-row').forEach((row) => {
            const ownEl = row.querySelector('.ms-owned');
            const glowEl = row.querySelector('.ms-glow');
            const evoEl = row.querySelector('.ms-evo');
            if (act === 'clear') {
              if (ownEl) ownEl.checked = false;
              if (glowEl) glowEl.checked = false;
              if (evoEl) evoEl.value = '0';
            } else if (act === 'base') {
              if (ownEl) ownEl.checked = true;
            } else if (act === 'glow') {
              if (ownEl) ownEl.checked = true;
              if (glowEl) glowEl.checked = true;
            } else if (act === 'evo_max') {
              if (ownEl) ownEl.checked = true;
              if (evoEl) evoEl.value = String(row.dataset.maxEvo || '0');
            }
          });
        });
      });
      saveBtn.onclick = async () => {
        const list = [];
        body.querySelectorAll('.manual-suit-row').forEach((row) => {
          const ownEl = row.querySelector('.ms-owned');
          const glowEl = row.querySelector('.ms-glow');
          const evoEl = row.querySelector('.ms-evo');
          list.push({
            cloth_id: row.dataset.clothId,
            owned: !!(ownEl && ownEl.checked),
            glowed_up: !!(glowEl && glowEl.checked),
            evolution_stage: evoEl ? Number(evoEl.value || 0) : 0,
          });
        });
        const sv = await a.save_manual_suit_ownership({ suit_id: suitId, pieces: list });
        if (sv && sv.ok) {
          showToast(sv.message || t('common.saved'));
          overlay.classList.add('hidden');
          if ($('manual-entry-overlay') && !$('manual-entry-overlay').classList.contains('hidden')) {
            await loadManualCatalog();
          }
          if (typeof loadManualOverrides === 'function') loadManualOverrides();
          if (typeof loadCompendium === 'function' && state.nav === 'compendium') loadCompendium();
          if (state.detailOpenSuitId === String(suitId) && $('detail-overlay') && !$('detail-overlay').classList.contains('hidden')) {
            openCompendiumSuitDetail(suitId);
          }
          await loadGallery(true);
        } else {
          showToast((sv && sv.error) || t('common.op_fail'));
        }
      };
      overlay.classList.remove('hidden');
    } catch (e) {
      console.error('openManualSuitEditor failed:', e);
      showToast(t('common.op_fail'));
    }
  }

  async function openManualItemEditor(kind, id) {
    const a = api();
    if (!a) return;
    bindManualEntryEvents();
    const overlay = $('manual-item-overlay');
    const body = $('manual-item-body');
    const saveBtn = $('btn-manual-item-save');

    try {
      if (kind === 'makeup') {
        const d = await a.get_makeup_detail(id);
        if (!d) {
          showToast(t('common.op_fail'));
          return;
        }
        $('manual-item-title').textContent = t('modal.manual_item_cloth', { name: d.name });
        body.innerHTML = `
          <div class="manual-item-hero">
            <img src="${escapeAttr(safeUrl(d.img_url))}" alt="">
            <div class="manual-item-meta">
              <div class="manual-item-name">${escapeHtml(d.name)}</div>
              <div class="manual-item-sub">${escapeHtml(d.category_label || tCat(d.category_name))} · ${escapeHtml(d.set_name || t('common.standalone_makeup'))} · ID ${escapeHtml(d.id)}</div>
              <div class="manual-item-sub">${d.owned ? escapeHtml(t('common.owned')) : escapeHtml(t('common.unowned'))}</div>
            </div>
          </div>
          <label class="manual-mk-toggle">
            <input id="manual-mk-owned-chk" type="checkbox" ${d.owned ? 'checked' : ''}>
            <span>${escapeHtml(t('modal.manual_mk_toggle'))}</span>
          </label>
        `;
        saveBtn.onclick = async () => {
          const owned = Boolean($('manual-mk-owned-chk').checked);
          const ok = await confirmWithAccountPref(
            'manual_entry_save_ack',
            t('modal.manual_confirm_title'),
            t('modal.manual_confirm_mk')
          );
          if (!ok) return;
          const sr = await a.save_manual_makeup_ownership({ makeup_id: d.id, owned });
          if (sr && sr.ok) {
            showToast(sr.message || t('common.save'));
            overlay.classList.add('hidden');
            await loadStats();
            if ($('manual-entry-overlay') && !$('manual-entry-overlay').classList.contains('hidden')) {
              loadManualCatalog();
            }
            if (state.detailOpenItem && state.detailOpenItem.kind === 'makeup' && state.detailOpenItem.id === String(d.id) && $('detail-overlay') && !$('detail-overlay').classList.contains('hidden')) {
              openMakeupDetail(d.id, { preserveBack: true });
            }
            if (typeof loadCompendium === 'function' && state.nav === 'compendium') loadCompendium();
            if (typeof loadMakeupGallery === 'function') loadMakeupGallery(true);
          } else {
            showToast((sr && sr.error) || t('common.save_failed'));
          }
        };
        overlay.classList.remove('hidden');
        return;
      }

      const d = await a.get_cloth_detail(id);
      if (!d) {
        showToast(t('common.op_fail'));
        return;
      }
      $('manual-item-title').textContent = t('modal.manual_item_cloth', { name: d.name });
      const variants = d.variants || [];
      const varCards = variants.map((v) => {
        let key = 'base';
        let stageAttr = '';
        if (v.tag === '焕新') key = 'glow';
        else if (String(v.tag).startsWith('进化')) {
          const st = Number(String(v.tag).replace('进化', '')) || 1;
          key = `evo_${st}`;
          stageAttr = `data-stage="${st}"`;
        }
        return `
          <label class="manual-var-card">
            <input type="checkbox" data-var-chk="${key}" ${stageAttr} ${v.owned ? 'checked' : ''}>
            <img src="${escapeAttr(safeUrl(v.img_url))}" alt="">
            <span class="manual-var-tag">${escapeHtml(tVariantTag(v.tag))}</span>
            <span class="manual-var-name">${escapeHtml(v.name || '')}</span>
          </label>
        `;
      }).join('');
      body.innerHTML = `
        <div class="manual-item-hero">
          <img src="${escapeAttr(safeUrl(d.img_url))}" alt="">
          <div class="manual-item-meta">
            <div class="manual-item-name">${escapeHtml(d.name)}</div>
            <div class="manual-item-sub">${escapeHtml(d.category_label || tCat(d.category_name))} · ${escapeHtml(d.suit_display || t('common.single_item'))} · ID ${escapeHtml(d.id)}</div>
            <div class="manual-item-sub">${escapeHtml(t('modal.manual_cloth_tip'))}</div>
          </div>
        </div>
        <div class="manual-var-grid">${varCards}</div>
      `;
      const getVals = _bindClothVariantChecks(body);
      saveBtn.onclick = async () => {
        const vals = getVals();
        const ok = await confirmWithAccountPref(
          'manual_entry_save_ack',
          t('modal.manual_confirm_title'),
          t('modal.manual_confirm_cloth')
        );
        if (!ok) return;
        const sr = await a.save_manual_cloth_ownership({
          cloth_id: d.id,
          owned: vals.owned,
          glowed_up: vals.glowed_up,
          evolution_stage: vals.evolution_stage,
        });
        if (sr && sr.ok) {
          showToast(sr.message || t('common.save'));
          overlay.classList.add('hidden');
          await loadStats();
          if ($('manual-entry-overlay') && !$('manual-entry-overlay').classList.contains('hidden')) {
            loadManualCatalog();
          }
          if (state.detailOpenItem && state.detailOpenItem.kind === 'cloth' && state.detailOpenItem.id === String(d.id) && $('detail-overlay') && !$('detail-overlay').classList.contains('hidden')) {
            if (sr.detail) renderClothDetailSheet(sr.detail);
            else openClothDetail(d.id, { preserveBack: true });
          }
          if (typeof loadManualOverrides === 'function') loadManualOverrides();
          if (typeof loadCompendium === 'function' && state.nav === 'compendium') loadCompendium();
          if (typeof loadGallery === 'function') loadGallery(false);
        } else {
          showToast((sr && sr.error) || t('common.save_failed'));
        }
      };
      overlay.classList.remove('hidden');
    } catch (e) {
      console.error('openManualItemEditor error:', e);
      showToast(t('common.op_fail'));
    }
  }

  // ==================== v1.3.0: 手动修正待确认名单 / 套装图鉴 ====================
  function syncRecordModeUi(mode) {
    const norm = mode === 'incremental' ? 'incremental' : 'full';
    state.recordMode = norm;
  }

  function tOverrideScope(entry) {
    const sc = String((entry && entry.scope) || 'item');
    if (sc === 'glow') return t('overrides.scope_glow');
    if (sc === 'evo') return t('overrides.scope_evo', { n: Number(entry.evo_stage || 1) });
    return t('overrides.scope_item');
  }

  async function loadManualOverrides() {
    const a = api();
    if (!a || typeof a.get_manual_overrides !== 'function') return;
    const res = await a.get_manual_overrides();
    if (!res || !res.ok) return;
    const entries = Array.isArray(res.entries) ? res.entries : [];
    const cnt = entries.length;
    if ($('overrides-count-pill')) $('overrides-count-pill').textContent = String(cnt);
    if ($('manual-overrides-cnt')) $('manual-overrides-cnt').textContent = String(cnt);
    if ($('btn-manual-open-overrides')) $('btn-manual-open-overrides').classList.toggle('hidden', cnt === 0);
    if ($('btn-clear-overrides')) $('btn-clear-overrides').disabled = cnt === 0;
    const listEl = $('overrides-list');
    if (!listEl) return;
    if (!cnt) {
      listEl.innerHTML = `<div class="overrides-empty">${escapeHtml(t('overrides.empty'))}</div>`;
      return;
    }
    listEl.innerHTML = entries.map((e, idx) => {
      const baseNm = e.item_name || e.name || e.base_id;
      const dispNm = (e.form_name && e.form_name !== baseNm) ? `${baseNm} · ${e.form_name}` : baseNm;
      const tsStr = e.removed_at || e.updated_at || '';
      return `
      <div class="override-row">
        <img src="${escapeAttr(safeUrl(e.thumb_url))}" loading="lazy" alt="">
        <div class="override-info">
          <div class="override-name" title="${escapeAttr(dispNm)}">${escapeHtml(dispNm)}</div>
          <div class="override-meta">
            <span class="override-scope-pill">${escapeHtml(tOverrideScope(e))}</span>
            ${e.category_label ? `<span>${escapeHtml(e.category_label)}</span>` : ''}
            ${tsStr ? `<span class="mono">${escapeHtml(String(tsStr).replace('T', ' ').slice(0, 16))}</span>` : ''}
          </div>
        </div>
        <button class="btn btn-secondary btn-xs" type="button" data-rm-ov-idx="${idx}">${escapeHtml(t('overrides.remove_one'))}</button>
      </div>
    `;
    }).join('');
    listEl.querySelectorAll('[data-rm-ov-idx]').forEach((btn) => {
      btn.addEventListener('click', async () => {
        const entry = entries[Number(btn.dataset.rmOvIdx)];
        if (!entry) return;
        const r = await a.remove_manual_override({
          base_id: entry.base_id,
          scope: entry.scope,
          evo_stage: Number(entry.evo_stage || 0),
          kind: entry.kind || 'cloth',
        });
        if (r && r.ok) {
          showToast(t('overrides.removed_toast'));
          loadManualOverrides();
        } else {
          showToast((r && r.error) || t('common.op_fail'));
        }
      });
    });
  }

  function renderCompendiumSourceSelect() {
    const sel = $('comp-source-sel');
    if (!sel) return;
    const cur = state.compendium.sourceGroup || 'all';
    const groups = state.filterOptions.sourceGroups || [];
    sel.innerHTML = `<option value="all">${escapeHtml(t('common.all'))}</option>` +
      groups.map((g) => `<option value="${escapeAttr(g)}">${escapeHtml(tSourceGroup(g))}</option>`).join('');
    sel.value = cur;
  }

  function formatCompBadgeText(s) {
    const bt = String((s && s.badge_type) || 'unowned');
    if (bt === 'evo3') return t('compendium.badge_evo', { n: 3 });
    if (bt === 'evo2') return t('compendium.badge_evo', { n: 2 });
    if (bt === 'evo1') return t('compendium.badge_evo', { n: 1 });
    if (bt === 'glow') return t('compendium.badge_glow');
    if (bt === 'base') return t('compendium.badge_base');
    return `${s.owned_pieces || 0} / ${s.total_pieces || 0}`;
  }

  function formatCompFormTabLabel(f) {
    if (!f) return '';
    if (f.variant_type === 'base') return t('compendium.badge_base');
    if (f.glow_up) return t('compendium.badge_glow');
    if (Number(f.evolution_stage || 0) > 0) return t('compendium.badge_evo', { n: Number(f.evolution_stage) });
    return f.name || '';
  }

  async function loadCompendium() {
    const a = api();
    if (!a || typeof a.query_compendium_suits !== 'function') return;
    const c = state.compendium;
    const res = await a.query_compendium_suits({
      rarity: c.rarity,
      owned_filter: c.ownedFilter,
      source_group: c.sourceGroup,
      has_makeup_only: c.hasMakeupOnly,
      search: c.search,
      page: c.page,
      page_size: 40,
    });
    if (!res || !res.ok) return;
    const st = res.stats || {};
    if ($('comp-stat-total')) $('comp-stat-total').textContent = `${st.completed || 0} / ${st.total || 0}`;
    if ($('comp-stat-5')) $('comp-stat-5').textContent = `${st.star5_completed || 0} / ${st.star5_total || 0}`;
    if ($('comp-stat-4')) $('comp-stat-4').textContent = `${st.star4_completed || 0} / ${st.star4_total || 0}`;
    if ($('comp-filter-summary')) $('comp-filter-summary').textContent = t('suits.summary_total', { n: res.total || 0 });
    c.page = res.page || 1;
    c.totalPages = Math.max(1, res.total_pages || 1);
    if ($('comp-pager-info')) $('comp-pager-info').textContent = `${c.page} / ${c.totalPages}`;
    if ($('btn-comp-prev')) $('btn-comp-prev').disabled = c.page <= 1;
    if ($('btn-comp-next')) $('btn-comp-next').disabled = c.page >= c.totalPages;

    const grid = $('compendium-grid');
    const empty = $('compendium-empty');
    if (!grid) return;
    const items = res.items || [];
    if (!items.length) {
      grid.innerHTML = '';
      if (empty) empty.classList.remove('hidden');
      return;
    }
    if (empty) empty.classList.add('hidden');
    grid.innerHTML = items.map((s) => {
      const bt = String(s.badge_type || 'unowned');
      const rarLbl = s.rarity ? `${s.rarity}★` : '';
      const mkPill = s.has_makeup
        ? `<span class="comp-corner-mk mono">${escapeHtml(t('compendium.mk_corner', { own: s.makeup_owned || 0, tot: s.makeup_total || 0 }))}</span>`
        : '';
      const imgCls = s.has_outfit_image ? 'comp-portrait-img' : 'comp-portrait-img is-fallback-icon';
      const subParts = [];
      if (s.style_label) subParts.push(s.style_label);
      subParts.push(`${s.owned_pieces || 0}/${s.total_pieces || 0}`);
      return `
        <div class="comp-card badge-${escapeAttr(bt)}" data-comp-suit-id="${escapeAttr(s.id)}">
          <div class="comp-portrait-wrap">
            ${rarLbl ? `<span class="comp-corner-rarity mono">${escapeHtml(rarLbl)}</span>` : ''}
            ${mkPill}
            <img class="${imgCls}" src="${escapeAttr(safeUrl(s.img_url))}" loading="lazy" alt="">
            <span class="comp-status-pill badge-${escapeAttr(bt)}">${escapeHtml(formatCompBadgeText(s))}</span>
          </div>
          <div class="comp-card-foot">
            <div class="comp-card-name" title="${escapeAttr(s.name)}">${escapeHtml(s.name)}</div>
            <div class="comp-card-sub">${escapeHtml(subParts.join(' · '))}</div>
          </div>
        </div>
      `;
    }).join('');
    grid.querySelectorAll('.comp-card[data-comp-suit-id]').forEach((el) => {
      el.addEventListener('click', () => openCompendiumSuitDetail(el.dataset.compSuitId));
    });
  }

  async function openCompendiumSuitDetail(suitId) {
    const a = api();
    if (!a || typeof a.get_compendium_suit_detail !== 'function') return;
    state.detailBackSuitId = null;
    state.detailOpenItem = null;
    state.detailOpenSuitId = String(suitId);
    const res = await a.get_compendium_suit_detail(suitId);
    if (!res || !res.ok || !res.suit) {
      showToast((res && res.error) || t('common.op_fail'));
      return;
    }
    const s = res.suit;
    const forms = Array.isArray(res.forms) ? res.forms : [];
    const clothesPieces = Array.isArray(res.clothes_pieces) ? res.clothes_pieces : [];
    const makeupGroups = Array.isArray(res.makeup_groups) ? res.makeup_groups : [];

    let activeFormIdx = 0;
    const prefIdx = forms.findIndex((f) => String(f.id) === String(s.display_oid));
    if (prefIdx >= 0) activeFormIdx = prefIdx;

    const renderDetail = () => {
      const curForm = forms[activeFormIdx] || forms[0] || {};
      const formTabsHtml = forms.map((f, idx) => `
        <button type="button" class="comp-form-tab ${idx === activeFormIdx ? 'active' : ''}" data-comp-form-idx="${idx}">${escapeHtml(formatCompFormTabLabel(f))}</button>
      `).join('');

      const tagsHtml = (s.tags || []).map((tg) => `<span class="tag-pill">${escapeHtml(tg)}</span>`).join('');
      const srcHtml = (s.sources || []).map((sc) => `<span class="source-pill">${escapeHtml(sc)}</span>`).join('');

      const clothesHtml = clothesPieces.map((p) => {
        const badges = [];
        if (p.owned) {
          badges.push(`<span class="manual-badge is-owned">${escapeHtml(t('common.owned'))}</span>`);
          if (p.glowed_up) badges.push(`<span class="manual-badge is-glow">${escapeHtml(t('cloth.stamp_glow'))}</span>`);
          if (p.evolution_stage > 0) badges.push(`<span class="manual-badge is-evo">${escapeHtml(t('cloth.stamp_evo', { n: p.evolution_stage }))}</span>`);
        } else {
          badges.push(`<span class="manual-badge">${escapeHtml(t('common.unowned'))}</span>`);
        }
        return `
          <button type="button" class="comp-piece-card ${p.owned ? '' : 'is-unowned'}" data-comp-open-cloth="${escapeAttr(p.id)}">
            <img src="${escapeAttr(safeUrl(p.thumb_url))}" loading="lazy" alt="">
            <div class="comp-piece-name" title="${escapeAttr(p.name)}">${escapeHtml(p.name)}</div>
            <div class="comp-piece-cat">${escapeHtml(p.category_label || tCat(p.category_name))}</div>
            <div class="manual-card-badges">${badges.join('')}</div>
          </button>
        `;
      }).join('');

      const mkHtml = makeupGroups.length
        ? makeupGroups.map((g) => `
            <div class="comp-mk-group">
              <div class="comp-mk-group-head">
                <span>${escapeHtml(g.set_name)}</span>
                <span class="mono">${g.owned_count || 0} / ${g.total_count || 0}</span>
              </div>
              <div class="comp-piece-grid">
                ${(g.pieces || []).map((mp) => `
                  <button type="button" class="comp-piece-card ${mp.owned ? '' : 'is-unowned'}" data-comp-open-mk="${escapeAttr(mp.id)}">
                    <img src="${escapeAttr(safeUrl(mp.thumb_url))}" loading="lazy" alt="">
                    <div class="comp-piece-name" title="${escapeAttr(mp.name)}">${escapeHtml(mp.name)}</div>
                    <div class="comp-piece-cat">${escapeHtml(mp.category_label || tCat(mp.category_name))}</div>
                    <div class="manual-card-badges"><span class="manual-badge ${mp.owned ? 'is-owned' : ''}">${escapeHtml(mp.owned ? t('common.owned') : t('common.unowned'))}</span></div>
                  </button>
                `).join('')}
              </div>
            </div>
          `).join('')
        : `<div class="comp-empty-note">${escapeHtml(t('compendium.no_makeup'))}</div>`;

      $('detail-body').innerHTML = `
        <div class="comp-detail-hero">
          <div class="comp-detail-portrait-box">
            <img src="${escapeAttr(safeUrl(curForm.img_url || s.img_url))}" alt="">
          </div>
          <div class="comp-detail-info">
            <div class="detail-kicker">
              ${s.rarity ? `<span>${escapeHtml(s.rarity + '★')}</span><span>·</span>` : ''}
              ${s.style_label ? `<span>${escapeHtml(s.style_label)}</span><span>·</span>` : ''}
              ${s.version ? `<span class="mono">v${escapeHtml(s.version)}</span><span>·</span>` : ''}
              <span class="mono">${s.owned_pieces || 0} / ${s.total_pieces || 0}</span>
            </div>
            <h2 class="detail-title">${escapeHtml(curForm.name || s.name)}</h2>
            ${forms.length > 1 ? `<div class="comp-form-tabs">${formTabsHtml}</div>` : ''}
            ${curForm.description ? `<div class="comp-form-desc">${escapeHtml(curForm.description)}</div>` : ''}
            ${tagsHtml ? `<div class="detail-tags">${tagsHtml}</div>` : ''}
            ${srcHtml ? `<div class="source-pill-list">${srcHtml}</div>` : ''}
            <div>
              <button id="btn-comp-edit-suit" class="btn btn-secondary btn-xs" type="button">${escapeHtml(t('compendium.edit_suit_btn'))}</button>
            </div>
          </div>
        </div>

        <div class="comp-section-box">
          <div class="detail-sec-head">
            <h3 class="detail-sec-title">${escapeHtml(t('compendium.sec_clothes'))}</h3>
            <span class="detail-sec-sub mono">${s.owned_pieces || 0} / ${s.total_pieces || 0}</span>
          </div>
          <div class="comp-piece-grid">${clothesHtml}</div>
        </div>

        <div class="comp-section-box">
          <div class="detail-sec-head">
            <h3 class="detail-sec-title">${escapeHtml(t('compendium.sec_makeup'))}</h3>
            <span class="detail-sec-sub mono">${s.makeup_owned || 0} / ${s.makeup_total || 0}</span>
          </div>
          ${mkHtml}
        </div>
      `;

      $('detail-body').querySelectorAll('[data-comp-form-idx]').forEach((btn) => {
        btn.addEventListener('click', () => {
          activeFormIdx = Number(btn.dataset.compFormIdx) || 0;
          renderDetail();
        });
      });
      const editBtn = $('btn-comp-edit-suit');
      if (editBtn) {
        editBtn.addEventListener('click', () => openManualSuitEditor(s.id));
      }
      $('detail-body').querySelectorAll('[data-comp-open-cloth]').forEach((btn) => {
        btn.addEventListener('click', async () => {
          await openClothDetail(btn.dataset.compOpenCloth, { fromCompendium: true, suitId: s.id });
        });
      });
      $('detail-body').querySelectorAll('[data-comp-open-mk]').forEach((btn) => {
        btn.addEventListener('click', async () => {
          await openMakeupDetail(btn.dataset.compOpenMk, { fromCompendium: true, suitId: s.id });
        });
      });
    };

    renderDetail();
    $('detail-overlay').classList.remove('hidden');
  }

  let _v130Bound = false;
  function bindV130Events() {
    if (_v130Bound) return;
    _v130Bound = true;

    // 1. 待确认名单（手动修正记忆）事件
    if ($('btn-refresh-overrides')) {
      $('btn-refresh-overrides').addEventListener('click', () => loadManualOverrides());
    }
    if ($('btn-clear-overrides')) {
      $('btn-clear-overrides').addEventListener('click', async () => {
        const ok = await window.__nikki_confirm(
          t('overrides.clear_title'),
          `<p>${escapeHtml(t('overrides.clear_confirm'))}</p>`,
          t('overrides.clear_all')
        );
        if (!ok) return;
        const r = await api()?.clear_manual_overrides();
        if (r && r.ok) {
          showToast(t('overrides.cleared_toast'));
          loadManualOverrides();
        }
      });
    }
    if ($('btn-manual-open-overrides')) {
      $('btn-manual-open-overrides').addEventListener('click', () => {
        const ov = $('manual-entry-overlay');
        if (ov) ov.classList.add('hidden');
        switchNav('settings');
        setTimeout(() => {
          const card = $('settings-overrides-card');
          if (card) card.scrollIntoView({ behavior: 'smooth', block: 'center' });
        }, 120);
      });
    }

    // 3. 套装图鉴筛选与分页事件
    document.querySelectorAll('#comp-rarity-seg [data-comp-rarity]').forEach((btn) => {
      btn.addEventListener('click', () => {
        state.compendium.rarity = btn.dataset.compRarity || 'all';
        state.compendium.page = 1;
        document.querySelectorAll('#comp-rarity-seg [data-comp-rarity]').forEach((b) => {
          b.classList.toggle('active', b === btn);
        });
        loadCompendium();
      });
    });
    document.querySelectorAll('#comp-owned-seg [data-comp-owned]').forEach((btn) => {
      btn.addEventListener('click', () => {
        state.compendium.ownedFilter = btn.dataset.compOwned || 'all';
        state.compendium.page = 1;
        document.querySelectorAll('#comp-owned-seg [data-comp-owned]').forEach((b) => {
          b.classList.toggle('active', b === btn);
        });
        loadCompendium();
      });
    });
    if ($('comp-source-sel')) {
      $('comp-source-sel').addEventListener('change', (e) => {
        state.compendium.sourceGroup = e.target.value || 'all';
        state.compendium.page = 1;
        loadCompendium();
      });
    }
    if ($('btn-comp-has-makeup')) {
      $('btn-comp-has-makeup').addEventListener('click', () => {
        state.compendium.hasMakeupOnly = !state.compendium.hasMakeupOnly;
        state.compendium.page = 1;
        $('btn-comp-has-makeup').classList.toggle('active', state.compendium.hasMakeupOnly);
        loadCompendium();
      });
    }
    let compTimer = null;
    if ($('comp-search-input')) {
      $('comp-search-input').addEventListener('input', (e) => {
        state.compendium.search = e.target.value.trim();
        state.compendium.page = 1;
        clearTimeout(compTimer);
        compTimer = setTimeout(() => loadCompendium(), 180);
      });
    }
    if ($('btn-refresh-compendium')) {
      $('btn-refresh-compendium').addEventListener('click', () => loadCompendium());
    }
    if ($('btn-reset-comp-filter')) {
      $('btn-reset-comp-filter').addEventListener('click', () => {
        state.compendium = {
          rarity: 'all',
          ownedFilter: 'all',
          sourceGroup: 'all',
          hasMakeupOnly: false,
          search: '',
          page: 1,
          totalPages: 1,
        };
        document.querySelectorAll('#comp-rarity-seg [data-comp-rarity]').forEach((b) => b.classList.toggle('active', b.dataset.compRarity === 'all'));
        document.querySelectorAll('#comp-owned-seg [data-comp-owned]').forEach((b) => b.classList.toggle('active', b.dataset.compOwned === 'all'));
        if ($('comp-source-sel')) $('comp-source-sel').value = 'all';
        if ($('comp-search-input')) $('comp-search-input').value = '';
        if ($('btn-comp-has-makeup')) $('btn-comp-has-makeup').classList.remove('active');
        loadCompendium();
      });
    }
    if ($('btn-comp-prev')) {
      $('btn-comp-prev').addEventListener('click', () => {
        if (state.compendium.page > 1) {
          state.compendium.page -= 1;
          loadCompendium();
        }
      });
    }
    if ($('btn-comp-next')) {
      $('btn-comp-next').addEventListener('click', () => {
        if (state.compendium.page < state.compendium.totalPages) {
          state.compendium.page += 1;
          loadCompendium();
        }
      });
    }
  }

  let _bootstrapped = false;
  function _runBootstrapOnce() {
    if (_bootstrapped) return;
    _bootstrapped = true;
    bootstrap();
  }

  if (window.pywebview && window.pywebview.api) {
    _runBootstrapOnce();
  } else {
    window.addEventListener('pywebviewready', _runBootstrapOnce);
  }
})();
