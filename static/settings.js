// ── Settings (v2) ───────────────────────────────────────────────────────────
// Registry-driven settings UI. Pages, sections and rows are DERIVED from one
// descriptor list instead of being hand-assembled per page.
//
// Why the rewrite: v1 had three structural bugs that all came from the same
// root cause — markup assembled in several unrelated places:
//   · a page that existed in the DOM but had no nav entry, so 18 of 35
//     settings were unreachable without searching for them,
//   · search that only walked the server form, so the appearance controls
//     (mode/accent/language/glass) were invisible to it,
//   · a shell that collapsed to a legacy layout whenever GET /config/settings
//     failed — even though the failure had nothing to do with appearance.
// Now: nav, pages, search and dirty-tracking all read the same descriptors.
//
// Contract kept from v1 (referenced by ui.js / applyLang / onboarding):
//   #settings-modal, #settings-search, #settings-nav, #settings-main,
//   #settings-save-btn, #settings-cancel-btn, #settings-dirty-note,
//   #settings-restart-notice, inputs id="si-<KEY>", #si-ps_api_key,
//   #si-username, #si-status, #admin-* boxes;
//   functions openSettings / closeSettings / saveSettings / filterSettings /
//   _collectSettingValues / _snapshotSettings / _markSettingsClean /
//   _buildSettingsNav / loadAdminPanel / _applyRoleLock.
//
// Loaded AFTER ui.js (uses its globals: t, esc, api, _NATIVE, mode, theme,
// lang, glass, minimal, fontMode, apply*, THEMES, SECTION_LABELS, _settingsData).

// ── Icons (14px stroke set, same visual weight as the rest of the app) ──────
const PS_ICONS = {
  palette: '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.9" stroke-linecap="round" stroke-linejoin="round"><circle cx="12" cy="12" r="9"/><circle cx="12" cy="12" r="3"/><path d="M12 3v3M12 18v3M3 12h3M18 12h3"/></svg>',
  spark:   '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.9" stroke-linecap="round" stroke-linejoin="round"><path d="M12 3v4M12 17v4M3 12h4M17 12h4M6 6l2.5 2.5M15.5 15.5L18 18M18 6l-2.5 2.5M8.5 15.5L6 18"/></svg>',
  mic:     '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.9" stroke-linecap="round" stroke-linejoin="round"><rect x="9" y="2" width="6" height="12" rx="3"/><path d="M5 11a7 7 0 0 0 14 0M12 18v4"/></svg>',
  plug:    '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.9" stroke-linecap="round" stroke-linejoin="round"><path d="M9 3v6M15 3v6M6 9h12v3a6 6 0 0 1-6 6 6 6 0 0 1-6-6V9zM12 18v3"/></svg>',
  sliders: '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.9" stroke-linecap="round" stroke-linejoin="round"><path d="M4 7h10M18 7h2M4 17h2M10 17h10"/><circle cx="16" cy="7" r="2"/><circle cx="8" cy="17" r="2"/></svg>',
  user:    '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.9" stroke-linecap="round" stroke-linejoin="round"><circle cx="12" cy="8" r="4"/><path d="M4 21c0-4 3.6-6 8-6s8 2 8 6"/></svg>',
  shield:  '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.9" stroke-linecap="round" stroke-linejoin="round"><path d="M12 3l8 3v6c0 5-3.4 8-8 9-4.6-1-8-4-8-9V6l8-3z"/><path d="M9 12l2 2 4-4"/></svg>',
};

// ── Pages: order is the rail order; `adminOnly` hides the tab for non-admins.
const PS_PAGES = [
  { id:'appearance', labelKey:'navAppearance', icon:'palette' },
  { id:'assistant',  labelKey:'navAssistant',  icon:'spark'   },
  { id:'voice',      labelKey:'navVoice',      icon:'mic'     },
  { id:'connection', labelKey:'navConnection', icon:'plug'    },
  { id:'account',    labelKey:'navAccount',    icon:'user'    },
  { id:'admin',      labelKey:'navAdmin',      icon:'shield', adminOnly:true },
];

// ── Server settings → (page, section). Every key the API exposes must land in
//    exactly one place; anything unmapped goes to Advanced ▸ Other, so a new
//    backend key can never become invisible again.
const PS_KEY_MAP = {
  LLM_BACKEND: ['assistant','Model'],
  LLM_MODEL: ['assistant','Model'],
  LLM_BACKEND_TYPE: ['assistant','Model'],
  LLM_MTP: ['assistant','Model'],
  MODEL_URL: ['assistant','Model'],
  LLM_HISTORY_LIMIT: ['assistant','Generation'],
  LLM_CONV_CACHE: ['assistant','Model'],
  LLM_TEMPERATURE: ['assistant','Generation'],
  LLM_NUM_CTX: ['assistant','Generation'],
  LLM_MAX_OUTPUT_TOKENS: ['assistant','Generation'],
  HISTORY_LIMIT: ['assistant','Chat'],
  MEMORY_LIMIT: ['assistant','Chat'],
  LLM_TITLE_ENRICHMENT: ['assistant','Chat'],
  ASSISTANT_USER: ['assistant','Personal'],
  MAIL_PROVIDER: ['assistant','Personal'],
  DEFAULT_CITY: ['assistant','Personal'],
  WEB_SEARCH_BACKEND: ['assistant','Chat'],
  WEB_SEARCH_MAX_RESULTS: ['assistant','Chat'],

  TTS_VOICE: ['voice','Voice'],
  TTS_ENGINE: ['voice','Voice'],
  STT_ENGINE: ['voice','Voice'],
  AUTO_SEND_ON_VOICE: ['voice','Voice'],
  AUTO_TTS_ON_VOICE: ['voice','Voice'],

  REGISTRATION_OPEN: ['connection','Server'],
  SYNC_MODE: ['connection','Server'],
  SYNC_ALWAYS: ['connection','Server'],
  SERVER_URL: ['connection','Server'],
  SERVER_USER: ['connection','Server'],
  SERVER_API_KEY: ['connection','Server'],

  LLM_TOP_P: ['advanced','Generation'],
  LLM_TOP_K: ['advanced','Generation'],
  LLM_KEEP_ALIVE: ['advanced','Model'],
  SUMMARY_BATCH_SIZE: ['advanced','Chat'],
  SUMMARY_EARLY_TRIGGER: ['advanced','Chat'],
  MEMORY_SIMILARITY_THRESHOLD: ['advanced','Chat'],
  INTENT_LLM_FALLBACK: ['advanced','Chat'],
  CONVERSATION_RETENTION_DAYS: ['advanced','Data'],
  MEMORY_RETENTION_DAYS: ['advanced','Data'],
  AUDIT_RETENTION_DAYS: ['advanced','Data'],
  AUDIT_ARCHIVE_RETENTION_DAYS: ['advanced','Data'],
  AUDIT_ERROR_RATE_ALERT: ['advanced','Data'],
  FEEDER_AUTO_INTERVAL_HOURS: ['advanced','Data'],
  WEB_SEARCH_TIMEOUT: ['advanced','Chat'],
  WEB_SEARCH_RPM: ['advanced','Chat'],
  WEB_SEARCH_FETCH_PAGES: ['advanced','Chat'],
  WEB_SEARCH_SEARXNG_URL: ['advanced','Chat'],
};

// F4: mirrors config.PERSONAL_KEYS. A native only-server client saves settings
// locally (PATCH is intercepted by _nativeApiRoute), so ONLY these keys may be
// pushed back to the server — system keys are admin-only and would 403.
const PS_PERSONAL_KEYS = new Set([
  'UI_LANGUAGE', 'ASSISTANT_USER', 'DEFAULT_CITY',
  'STT_ENGINE', 'TTS_ENGINE', 'TTS_VOICE',
  'AUTO_SEND_ON_VOICE', 'AUTO_TTS_ON_VOICE',
]);

// Owned elsewhere in the UI (language control in Appearance, thinking slider in
// the composer) — shown nowhere in settings to avoid two sources of truth.
// There is no global Nextcloud: every user connects their own account in
// the connection page's connected-accounts block (encrypted per-user store).
const PS_HIDDEN_KEYS = new Set(['UI_LANGUAGE', 'LLM_REASONING_EFFORT',
  'NEXTCLOUD_URL', 'NEXTCLOUD_USER', 'NEXTCLOUD_PASSWORD']);

// Values that must render as password inputs.
const PS_SECRET_KEYS = new Set(['NEXTCLOUD_PASSWORD', 'SERVER_API_KEY']);

// Section order inside a page; unknown sections are appended after these.
const PS_SECTION_ORDER = {
  appearance: ['Appearance','Effects'],
  assistant:  ['Model','Generation','Chat','Personal','Advanced'],
  voice:      ['Voice'],
  connection: ['Connection','Nextcloud','Server'],
  advanced:   ['Model','Generation','Chat','Data','Other'],
  account:    ['Identity'],
  admin:      ['Admin'],
};

// Hints for the knobs people actually get wrong. Kept out of the server schema
// because they are UX copy, not configuration.
const SETTING_HINTS = {
  LLM_TOP_P: {
    tr:'Çıktının çeşitliliğini ayarlayan olasılık eşiği. Tekrarlayan/karmaşık çıktı görürsen düşür (örn. 0.7). Yüksek = daha çeşitli. Varsayılan: 0.85',
    en:'Probability threshold for output diversity. Lower it (e.g. 0.7) if output repeats or garbles. Higher = more varied. Default: 0.85',
  },
  LLM_TOP_K: {
    tr:'Her adımda değerlendirilen en iyi token sayısı. Küçük = daha odaklı, büyük = daha çeşitli. Varsayılan: 40',
    en:'Number of best tokens considered at each step. Smaller = more focused, larger = more varied. Default: 40',
  },
  LLM_KEEP_ALIVE: {
    tr:'Modelin bellekte ne kadar süre yüklü tutulacağı. RAM azsa düşür (örn. 1h); hızlı yanıt istersen artır (örn. 12h). Varsayılan: 4h',
    en:'How long the model stays loaded in memory. Lower (e.g. 1h) if RAM is tight; raise (e.g. 12h) for faster replies. Default: 4h',
  },
  SUMMARY_BATCH_SIZE: {
    tr:'Sohbet özetinin kaç mesajda bir yenileneceği. Küçük = daha güncel ama daha çok işlem; büyük = daha az güncel. Varsayılan: 5',
    en:'How often (in messages) the conversation summary refreshes. Smaller = more up-to-date but more processing. Default: 5',
  },
  MEMORY_SIMILARITY_THRESHOLD: {
    tr:'Bir hafıza kartının konuşmaya ne kadar benzeşmesi gerektiği. Yüksek = daha az ama isabetli eşleşme; düşük = daha çok ama gürültülü. Varsayılan: 0.68',
    en:'How similar a memory card must be to be included. Higher = fewer, more relevant matches; lower = more, noisier. Default: 0.68',
  },
  CONVERSATION_RETENTION_DAYS: {
    tr:'Sohbetlerin otomatik silinmeden önce saklanacağı gün sayısı. 0 = silme yok. Yalnızca otomatik temizlik istiyorsan değiştir. Varsayılan: 0',
    en:'Days conversations are kept before auto-deletion. 0 = never delete. Only change for automatic cleanup. Default: 0',
  },
  MEMORY_RETENTION_DAYS: {
    tr:'Hafıza kartlarının otomatik silinmeden önce saklanacağı gün sayısı. 0 = silme yok. Varsayılan: 0',
    en:'Days memory cards are kept before auto-deletion. 0 = never delete. Default: 0',
  },
  INTENT_LLM_FALLBACK: {
    tr:'Niyet tespitinde emin olunamayınca LLM\'e de danışılır. Daha isabetli ama bazı yanıtlar +15 sn gecikebilir. Varsayılan: Kapalı',
    en:'Asks the LLM when intent detection is uncertain. More accurate but some replies may take +15s. Default: Off',
  },
};

// ── Local (client-only) descriptors: applied immediately, never "saved".
//    Including them here is what makes search cover the whole screen.
const PS_LOCAL = [
  { page:'connection', section:'Connection', id:'creds', control:'creds', labelKey:'credsTitle',
    keywords:'hesap account mail nextcloud e-posta kimlik credential şifre password' },

  { page:'connection', section:'Connection', id:'apps', control:'apps', labelKey:'appsTitle',
    keywords:'mcp gallery uygulama app anahtar key token api bağlantı connected' },

  { page:'connection', section:'Server', id:'serversync', control:'serversync', labelKey:'serverSyncTitle',
    nativeOnly:true, keywords:'senkron sync sunucu server yedek' },

  { page:'assistant', section:'Model', id:'modelbox', control:'modelbox', labelKey:'modelBoxTitle',
    nativeOnly:true, keywords:'model indir download litertlm gemma yerel model hızlandırıcı gpu' },

  { page:'appearance', section:'Appearance', id:'accent', control:'swatches', labelKey:'accentLabel',
    keywords:'renk color accent vurgu tema theme',
    get:()=>theme, set:v=>applyTheme(v) },                     // eslint-disable-line no-undef

  { page:'appearance', section:'Appearance', id:'lang', control:'select', labelKey:'langLabel',
    choices:[['tr','Türkçe'],['en','English']],
    keywords:'dil language türkçe english',
    get:()=>lang, set:v=>applyLang(v) },                       // eslint-disable-line no-undef

  { page:'appearance', section:'Appearance', id:'font', control:'select', labelKey:'fontLabel',
    choices:[['dmsans','DM Sans'],['system','__psFontSystem']],
    keywords:'yazı tipi font dmsans sistem system',
    get:()=>fontMode, set:v=>applyFont(v) },                   // eslint-disable-line no-undef

  { page:'appearance', section:'Effects', id:'glass', control:'switch', labelKey:'glassLabel',
    descKey:'psGlassDesc', keywords:'cam glass blur bulanık şeffaf efekti',
    get:()=>glass, set:v=>applyGlass(v) },                     // eslint-disable-line no-undef


  { page:'connection', section:'Connection', id:'server_origin', control:'readonly',
    labelKey:'psServerAddress', descKey:'psServerAddressDesc', keywords:'sunucu server adres origin url',
    valueText:()=>window.location.origin },

  { page:'account', section:'Identity', id:'identity', control:'identity',
    labelKey:'signedInAs', keywords:'hesap account kullanıcı user çıkış logout',
    },

  { page:'admin', section:'Admin', id:'adminpanel', control:'admin',
    labelKey:'navAdmin', keywords:'yönetici admin onay review audit kullanıcı', adminOnly:true },
];

// ── State ──────────────────────────────────────────────────────────────────
let psPage = 'appearance';
let psToken = 0;            // guards against out-of-order loads
let psFocus = null;         // element to restore focus to on close
let _psSnapshot = {};       // last saved server values (dirty baseline)
let _psWired = false;

// ── Helpers ────────────────────────────────────────────────────────────────
function psPageDefs(){
  return PS_PAGES.filter(p => !p.adminOnly || (window._isAdmin !== false));
}
function psPageIds(){ return psPageDefs().map(p => p.id); }
function psDescById(id){
  return PS_LOCAL.find(d => d.id === id) || null;
}
function psSectionLabel(s){
  return (SECTION_LABELS[lang] && SECTION_LABELS[lang][s]) || (SECTION_LABELS.en && SECTION_LABELS.en[s]) || s;
}
function psTxt(key){ return t(key); }
// (Advanced expander copy lives in ui.js STRINGS: psAdvanced.)
function psDescText(d){
  const custom = d.valueText ? d.valueText() : '';
  const base = psTxt(d.labelKey);
  return d.labelKey === 'obConnectedServer' ? base.replace('%s', custom) : base;
}

// ── Descriptor assembly ────────────────────────────────────────────────────
function psServerDescriptors(){
  const out = [];
  const data = (typeof _settingsData !== 'undefined' && _settingsData) || {};
  for (const key of Object.keys(data)) {
    if (PS_HIDDEN_KEYS.has(key)) continue;
    // Groq models bring their own context window from the provider (shown in
    // the model list); the local serving knob is ignored on that backend, so
    // showing it there would only mislead.
    if (key === 'LLM_NUM_CTX' && String((data.LLM_BACKEND || {}).value || '').toLowerCase() === 'groq') continue;
    const entry = data[key] || {};
    const mapped = PS_KEY_MAP[key];
    let page = mapped ? mapped[0] : 'advanced';
    let section = mapped ? mapped[1] : (psGroupOf(entry) || 'Other');
    // Rarely-touched knobs live behind one "Advanced" expander on the
    // assistant page instead of a seventh top-level page.
    const advanced = page === 'advanced';
    if (advanced) { page = 'assistant'; section = 'Advanced'; }
    out.push({ kind:'server', id:'srv_'+key, key, page, section, entry, advanced });
  }
  return out;
}
// Native builds group labels like "Telefon · Hava"; web sends none. Fold the
// prefix away so the section title reads like every other one.
function psGroupOf(entry){
  const g = (entry && entry.group) || '';
  return String(g).replace(/^(Telefon|Sunucu)\s*·\s*/, '').trim();
}
function psDescriptors(){
  const local = PS_LOCAL.filter(d => {
    if (d.adminOnly && window._isAdmin === false) return false;
    if (d.nativeOnly && !_NATIVE) return false;
    // Server-side credential / MCP-key panels talk to the server REST API;
    // the native app has its own local stores + direct sync instead.
    if (_NATIVE && (d.id === 'creds' || d.id === 'apps' || d.id === 'server_origin')) return false;
    return true;
  });
  return local.concat(psServerDescriptors());
}

// ── Row rendering ──────────────────────────────────────────────────────────
function psOpts(entry){
  let o = entry && entry.options;
  if (typeof o === 'string') o = o.split('|').filter(Boolean).map(v => ({ value:v, label:{ tr:v, en:v } }));
  else if (Array.isArray(o)) o = o.map(x => typeof x === 'string' ? { value:x, label:{ tr:x, en:x } } : x);
  else o = [];
  return o;
}
function psOptLabel(o){
  const l = o.label || {};
  return l[lang] || l.tr || l.en || o.value;
}
function psIsOnOff(opts){
  return opts.length === 2 && opts.some(o => o.value === 'on') && opts.some(o => o.value === 'off');
}

function psRowHtml(d){
  if (d.kind === 'server') return psServerRowHtml(d);
  return psLocalRowHtml(d);
}

function psRowShell(d, label, control, opts){
  const desc = opts && opts.desc ? `<div class="ps-desc">${esc(opts.desc)}</div>` : '';
  const hint = opts && opts.hint ? `<div class="ps-hint" hidden>${esc(opts.hint)}</div>` : '';
  const info = (opts && opts.hint)
    ? `<button type="button" class="ps-info" data-ps-info="${esc(d.id)}" aria-label="${esc(t('psMoreInfo'))}" aria-expanded="false">i</button>`
    : '';
  const badge = (opts && opts.badge) ? `<span class="ps-badge">${esc(opts.badge)}</span>` : '';
  return `<div class="ps-row" data-id="${esc(d.id)}"${d.key ? ` data-key="${esc(d.key)}"` : ''} data-search="${esc(opts && opts.search || '')}">
    <div class="ps-row-top">
      <div class="ps-row-label"><span>${esc(label)}</span>${badge}${info}</div>
      <div class="ps-row-side">${opts && opts.side || ''}</div>
    </div>
    ${control}
    ${desc}${hint}
  </div>`;
}

function psLocalRowHtml(d){
  const label = psTxt(d.labelKey);
  const desc = d.descKey ? psTxt(d.descKey) : '';
  const search = [label, desc, d.keywords, psSectionLabel(d.section), psPageLabel(d.page)].join(' ').toLowerCase();

  if (d.control === 'seg') {
    const cur = d.get();
    const btns = d.choices.map(([v, k]) =>
      `<button type="button" class="ps-seg-btn${String(cur) === v ? ' active' : ''}" data-ps-seg="${esc(d.id)}" data-val="${esc(v)}" aria-pressed="${String(cur) === v}">${esc(psTxt(k))}</button>`
    ).join('');
    return psRowShell(d, label, `<div class="ps-seg" role="group">${btns}</div>`, { desc, search });
  }
  if (d.control === 'swatches') {
    const cur = d.get();
    const sw = THEMES.map(th =>  // eslint-disable-line no-undef
      `<button type="button" class="ps-swatch${cur === th.id ? ' active' : ''}" data-ps-swatch="${esc(d.id)}" data-val="${esc(th.id)}"
        style="--sw:${th.color}" title="${esc(th.label[lang] || th.id)}" aria-label="${esc(th.label[lang] || th.id)}" aria-pressed="${cur === th.id}"></button>`
    ).join('');
    return psRowShell(d, label, `<div class="ps-swatches">${sw}</div>`, { desc, search });
  }
  if (d.control === 'select') {
    const cur = d.get();
    const opts = d.choices.map(([v, k]) => {
      const text = k === '__psFontSystem' ? psTxt('psFontSystem') : psTxt(k);
      return `<option value="${esc(v)}"${String(cur) === v ? ' selected' : ''}>${esc(text)}</option>`;
    }).join('');
    return psRowShell(d, label, `<select class="setting-input ps-select" data-ps-select="${esc(d.id)}">${opts}</select>`, { desc, search });
  }
  if (d.control === 'switch') {
    const on = !!d.get();
    // Toggle sits on the label line (right-aligned): eight effect switches read
    // as a single compact list instead of eight stacked blocks.
    const sw = `<label class="switch ps-switch"><input type="checkbox" data-ps-switch="${esc(d.id)}"${on ? ' checked' : ''}><span class="track"></span></label>`;
    return psRowShell(d, label, '', { desc, search, side: sw });
  }
  if (d.control === 'readonly') {
    const val = d.valueText ? d.valueText() : '';
    return psRowShell(d, label, `<div class="ps-readonly" id="ps-ro-${esc(d.id)}">${esc(val)}</div>`, { desc, search });
  }
  if (d.control === 'apikey') {
    const key = (getApiKey() || '');
    return psRowShell(d, label,
      `<input type="password" class="setting-input ps-text" id="si-ps_api_key" maxlength="200" autocomplete="off"
        value="${esc(key)}" placeholder="${esc(t('setApiKeyPh'))}">`,
      { desc, search, hint: psTxt('psKeyLocalOnly') });
  }
  if (d.control === 'identity') {
    const name = (typeof getUsername === 'function' ? getUsername() : '') || '—';  // eslint-disable-line no-undef
    const body = `<div class="ps-identity">
        <div class="ps-identity-name" id="si-username">${esc(name)}</div>
        <div class="ps-identity-status" id="si-status"></div>
      </div>
      <button type="button" class="ps-btn ghost" data-ps-action="logout">${esc(t('logout'))}</button>`;
    return psRowShell(d, label, body, { search });
  }
  if (d.control === 'apps') {
    return `<div class="ps-row ps-row-plain" data-id="${esc(d.id)}" data-search="${esc(t('appsTitle') + ' ' + t('appsDesc') + ' ' + t('appsKeys') + ' mcp gallery key token api')}">
      <div class="ps-block">
        <div class="ps-block-title">${esc(t('appsTitle'))}</div>
        <div class="ps-desc">${esc(t('appsDesc'))}</div>
        <div class="cred-block">
          <div class="cred-head"><span>${esc(t('appsMcpUrl'))}</span></div>
          <div class="cred-fields">
            <input class="ps-text" id="apps-mcp-url" readonly value="${esc(window.location.origin + '/mcp')}" onclick="this.select()">
          </div>
          <div class="ps-muted">${esc(t('appsMcpHint'))}</div>
        </div>
        <div class="cred-block">
          <div class="cred-head"><span>${esc(t('appsKeys'))}</span></div>
          <div id="apps-keys" class="creds-box"><div class="ps-muted">${esc(t('loading'))}</div></div>
          <div class="cred-fields">
            <input class="ps-text" id="apps-key-name" maxlength="100" autocomplete="off" placeholder="${esc(t('appsKeyNamePh'))}">
          </div>
          <div class="cred-actions">
            <button type="button" class="ps-btn small" id="apps-create-btn" onclick="createAppKey()">${esc(t('appsCreateKey'))}</button>
          </div>
          <div id="apps-new-key" class="apps-new-key" hidden></div>
        </div>
      </div>
    </div>`;
  }
  if (d.control === 'modelbox') {
    return `<div class="ps-row ps-row-plain" data-id="${esc(d.id)}" data-search="${esc(t('modelBoxTitle') + ' ' + t('modelBoxDesc') + ' model gemma indir download')}">
      <div class="ps-block">
        <div class="ps-block-title">${esc(t('modelBoxTitle'))}</div>
        <div class="ps-desc">${esc(t('modelBoxDesc'))}</div>
        <div id="model-box-status" class="ps-muted">${esc(t('loading'))}</div>
        <div class="progress" id="model-box-progress" style="display:none;margin-top:8px"><div class="progress-bar" id="model-box-bar" style="width:0%"></div></div>
        <div class="ps-muted" id="model-box-pct" style="display:none;margin-top:4px"></div>
        <div class="cred-actions" style="margin-top:8px;display:flex;gap:8px">
          <button type="button" class="ps-btn small" id="model-box-dl" onclick="downloadModelFromSettings()">${esc(t('modelBoxDownload'))}</button>
          <button type="button" class="ps-btn ghost small" id="model-box-cancel" onclick="cancelModelFromSettings()" style="display:none">${esc(t('modelBoxCancel'))}</button>
        </div>
      </div>
    </div>`;
  }
  if (d.control === 'serversync') {
    return `<div class="ps-row ps-row-plain" data-id="${esc(d.id)}" data-search="${esc(t('serverSyncTitle') + ' ' + t('serverSyncDesc') + ' senkron sync sunucu server')}">
      <div class="ps-block">
        <div class="ps-block-title">${esc(t('serverSyncTitle'))}</div>
        <div class="ps-desc">${esc(t('serverSyncDesc'))}</div>
        <div id="server-sync-status" class="ps-muted">${esc(t('loading'))}</div>
        <div class="cred-actions" style="margin-top:8px">
          <button type="button" class="ps-btn small" id="server-sync-btn" onclick="nativeSyncNow()">${esc(t('syncNow'))}</button>
        </div>
      </div>
    </div>`;
  }
  if (d.control === 'creds') {
    return `<div class="ps-row ps-row-plain" data-id="${esc(d.id)}" data-search="${esc(t('credsTitle') + ' ' + t('credsDesc') + ' mail nextcloud')}">
      <div class="ps-block">
        <div class="ps-block-title">${esc(t('credsTitle'))}</div>
        <div class="ps-desc">${esc(t('credsDesc'))}</div>
        <div id="creds-box" class="creds-box"><div class="ps-muted">${esc(t('loading'))}</div></div>
      </div>
    </div>`;
  }
  if (d.control === 'admin') {
    return `<div class="ps-row ps-row-plain" data-id="${esc(d.id)}" data-search="${esc(psTxt('navAdmin') + ' ' + psTxt('adminReview') + ' ' + psTxt('adminAudit'))}">
      <div id="admin-review-box" hidden>
        <div class="ps-block">
          <div class="ps-block-title">${esc(t('adminUsers'))}</div>
          <div id="admin-users-list"></div>
        </div>
        <div class="ps-block">
          <div class="ps-block-title">${esc(t('adminReview'))}</div>
          <div class="ps-desc">${esc(t('adminReviewDesc'))}</div>
          <div id="admin-review-list"></div>
        </div>
        <div class="ps-block">
          <div class="ps-block-title">${esc(t('adminAudit'))}</div>
          <div class="ps-desc">${esc(t('adminAuditDesc'))}</div>
          <div id="admin-audit-alert"></div>
          <div id="admin-audit-list"></div>
        </div>
      </div>
    </div>`;
  }
  return '';
}

function psServerRowHtml(d){
  const entry = d.entry || {};
  const key = d.key;
  const label = (typeof entry.label === 'string' && entry.label)
    || (entry.label && (entry.label[lang] || entry.label.tr || entry.label.en)) || key;
  const descObj = entry.desc || {};
  const desc = (typeof entry.desc === 'string' && entry.desc)
    || (descObj && (descObj[lang] || descObj.tr || descObj.en)) || '';
  const hintObj = SETTING_HINTS[key];
  const hint = hintObj ? (hintObj[lang] || hintObj.tr || hintObj.en) : '';
  const type = entry.type;
  const val = entry.value;
  const opts = psOpts(entry);
  const search = [label, desc, hint, key, psSectionLabel(d.section), psPageLabel(d.page)].join(' ').toLowerCase();
  const badge = '';

  if (type === 'select' && psIsOnOff(opts)) {
    const on = String(val) === 'on';
    const sw = `<label class="switch ps-switch"><input type="checkbox" id="si-${esc(key)}" data-val="${on ? 'on' : 'off'}"${on ? ' checked' : ''}><span class="track"></span></label>`;
    return psRowShell(d, label, '', { desc, hint, search, badge, side: sw });
  }
  if (type === 'select' && opts.length) {
    const o = opts.map(x => `<option value="${esc(x.value)}"${String(x.value) === String(val) ? ' selected' : ''}>${esc(psOptLabel(x))}</option>`).join('');
    return psRowShell(d, label, `<select class="setting-input" id="si-${esc(key)}">${o}</select>`, { desc, hint, search, badge });
  }
  if (type === 'float' || type === 'int') {
    const min = entry.min != null ? entry.min : 0;
    const max = entry.max != null ? entry.max : 100;
    const step = entry.step != null ? entry.step : (type === 'int' ? 1 : 0.01);
    const side = `<span class="ps-val" id="sv-${esc(key)}">${esc(val)}</span>`;
    const input = `<input type="range" class="setting-input ps-range" id="si-${esc(key)}" min="${min}" max="${max}" step="${step}" value="${esc(val)}">`;
    return psRowShell(d, label, input, { desc, hint, search, badge, side });
  }
  const secret = PS_SECRET_KEYS.has(key);
  const input = `<input type="${secret ? 'password' : 'text'}" class="setting-input ps-text" id="si-${esc(key)}"
      value="${esc(val == null ? '' : val)}"${secret ? ' autocomplete="new-password"' : ''}>`;
  return psRowShell(d, label, input, { desc, hint, search, badge });
}

// ── Page / nav rendering ───────────────────────────────────────────────────
function psPageLabel(id){
  const p = PS_PAGES.find(x => x.id === id);
  return p ? psTxt(p.labelKey) : id;
}

function psSectionsHtml(pageId, rows){
  if (!rows.length) return `<div class="ps-empty">${esc(t('psNothingHere'))}</div>`;
  const order = PS_SECTION_ORDER[pageId] || [];
  const adv = rows.filter(r => r.advanced);
  const groups = {};
  rows.filter(r => !r.advanced).forEach(r => { (groups[r.section] = groups[r.section] || []).push(r); });
  const names = order.filter(s => groups[s]).concat(Object.keys(groups).filter(s => order.indexOf(s) === -1));
  const html = names.map(sec => `
    <div class="ps-section" data-sec="${esc(sec)}">
      <div class="ps-sec-title">${esc(psSectionLabel(sec))}</div>
      <div class="ps-sec-body">${groups[sec].map(psRowHtml).join('')}</div>
    </div>`).join('');
  // Progressive disclosure: rarely-touched keys stay one tap away.
  return html + (adv.length ? `
    <details class="ps-adv">
      <summary>${esc(t('psAdvanced'))}<span class="ps-adv-n">${adv.length}</span></summary>
      <div class="ps-sec-body">${adv.map(psRowHtml).join('')}</div>
    </details>` : '');
}

function psRenderAll(){
  const main = document.getElementById('settings-main');
  if (!main) return;
  const all = psDescriptors();
  main.innerHTML = psPageDefs().map(p => {
    const rows = all.filter(d => d.page === p.id);
    return `<section class="ps-page" id="ps-page-${p.id}" role="tabpanel" aria-labelledby="ps-tab-${p.id}">
      <h3 class="ps-page-title">${esc(psTxt(p.labelKey))}</h3>
      ${psSectionsHtml(p.id, rows)}
    </section>`;
  }).join('') + `<div class="ps-empty ps-search-empty" id="ps-search-empty" hidden>${esc(t('settingsNoResult'))}</div>`;

  psBuildNav();
  psShowPage(psPage, false);
  if (typeof enhanceAllSelects === 'function') enhanceAllSelects(main);  // eslint-disable-line no-undef
  psSyncLocal();
  psSyncValueBadges();
  psWire();
  if (document.getElementById('creds-box')) loadCredsBox();
  if (document.getElementById('apps-keys')) loadAppsBox();
  if (document.getElementById('server-sync-status')) loadServerSyncBox();
  if (document.getElementById('model-box-status')) loadModelBox();
}

function psBuildNav(){
  const nav = document.getElementById('settings-nav');
  if (!nav) return;
  const head = document.querySelector('.ps-rail-head');
  if (head && !head.querySelector('.ps-index-close')) {
    const x = document.createElement('button');
    x.type = 'button'; x.className = 'ps-index-close'; x.setAttribute('aria-label', t('psClose'));
    x.onclick = () => { try { closeSettings(); } catch (e) {} };
    x.innerHTML = '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.2" stroke-linecap="round"><line x1="18" y1="6" x2="6" y2="18"/><line x1="6" y1="6" x2="18" y2="18"/></svg>';
    head.appendChild(x);
  }
  const cur = psPage;
  nav.innerHTML = psPageDefs().map(p => `
    <button type="button" class="ps-nav-btn" role="tab" id="ps-tab-${p.id}" data-page="${p.id}"
      aria-controls="ps-page-${p.id}" aria-selected="${p.id === cur}">
      <span class="ps-nav-ico" aria-hidden="true">${PS_ICONS[p.icon] || ''}</span>
      <span class="ps-nav-label">${esc(psTxt(p.labelKey))}</span>
      <span class="ps-nav-dot" aria-hidden="true"></span>
    </button>`).join('');
}
_buildSettingsNav = psBuildNav;   // compat: applyLang refreshes the rail through this

function psBack(){
  document.body.classList.remove('ps-drill');
}

function psShowPage(id, focusRail){
  const ids = psPageIds();
  if (ids.indexOf(id) === -1) id = ids[0];
  psPage = id;
  document.querySelectorAll('#settings-main .ps-page').forEach(p => {
    p.hidden = p.id !== 'ps-page-' + id;
  });
  document.querySelectorAll('#settings-nav .ps-nav-btn').forEach(b => {
    const on = b.dataset.page === id;
    b.classList.toggle('active', on);
    b.setAttribute('aria-selected', on ? 'true' : 'false');
    b.tabIndex = on ? 0 : -1;
    if (on && focusRail) b.focus();
  });
  const main = document.getElementById('settings-main');
  if (main) main.scrollTop = 0;
  if (document.body.classList.contains('searching')) {
    const q = document.getElementById('settings-search');
    filterSettings(q ? q.value : '');
  }
}

// ── Search: filters real rows, so it covers every page by construction ─────
function filterSettings(q){
  q = (q || '').trim().toLocaleLowerCase();
  const searching = !!q;
  document.body.classList.toggle('searching', searching);

  let count = 0;
  document.querySelectorAll('#settings-main .ps-row').forEach(row => {
    const hit = !searching || (row.dataset.search || '').indexOf(q) !== -1;
    row.hidden = !hit;
    if (hit) count++;
  });
  document.querySelectorAll('#settings-main .ps-section').forEach(sec => {
    sec.hidden = !Array.prototype.some.call(sec.querySelectorAll('.ps-row'), r => !r.hidden);
  });
  document.querySelectorAll('#settings-main .ps-adv').forEach(det => {
    if (searching) { if (det.querySelector('.ps-row:not([hidden])')) det.open = true; }
    else det.open = false;
  });
  document.querySelectorAll('#settings-main .ps-page').forEach(pg => {
    if (!searching) { pg.hidden = pg.id !== 'ps-page-' + psPage; return; }
    pg.hidden = !Array.prototype.some.call(pg.querySelectorAll('.ps-row'), r => !r.hidden);
  });

  const cnt = document.getElementById('ps-search-count');
  if (cnt) cnt.textContent = searching ? t('psResultCount').replace('%s', count) : '';
  const empty = document.getElementById('ps-search-empty');
  if (empty) empty.hidden = !(searching && count === 0);
  const nav = document.getElementById('settings-nav');
  if (nav) nav.hidden = searching;
}

// ── Local control sync (after any change, and after a language switch) ─────
function psSyncLocal(){
  PS_LOCAL.forEach(d => {
    if (!d.get) return;
    let cur;
    try { cur = d.get(); } catch (e) { return; }
    document.querySelectorAll(`[data-ps-seg="${d.id}"]`).forEach(b => {
      const on = String(cur) === b.dataset.val;
      b.classList.toggle('active', on);
      b.setAttribute('aria-pressed', on ? 'true' : 'false');
    });
    document.querySelectorAll(`[data-ps-swatch="${d.id}"]`).forEach(b => {
      const on = String(cur) === b.dataset.val;
      b.classList.toggle('active', on);
      b.setAttribute('aria-pressed', on ? 'true' : 'false');
    });
    document.querySelectorAll(`[data-ps-switch="${d.id}"]`).forEach(el => { el.checked = !!cur; });
    document.querySelectorAll(`[data-ps-select="${d.id}"]`).forEach(el => { el.value = String(cur); });
  });
}

function psSyncValueBadges(){
  document.querySelectorAll('#settings-main input[id^="si-"]').forEach(el => {
    const key = el.id.slice(3);
    const badge = document.getElementById('sv-' + key);
    if (el.type === 'range') {
      const min = parseFloat(el.min) || 0;
      const max = parseFloat(el.max) || 100;
      const pct = max > min ? Math.max(0, Math.min(100, ((parseFloat(el.value) - min) / (max - min)) * 100)) : 0;
      el.style.setProperty('--fill', pct + '%');
    }
    if (!badge) return;
    if (el.type === 'checkbox') badge.textContent = (el.dataset.val === 'on') ? t('psOn') : t('psOff');
    else badge.textContent = el.value;
  });
}

// ── Dirty tracking ─────────────────────────────────────────────────────────
function _collectSettingValues(){
  const values = {};
  const data = (typeof _settingsData !== 'undefined' && _settingsData) || {};
  for (const key of Object.keys(data)) {
    const el = document.getElementById('si-' + key);
    if (!el) continue;
    values[key] = el.type === 'checkbox' ? (el.dataset.val || (el.checked ? 'on' : 'off')) : el.value;
  }
  return values;
}

function psApiKeyDirty(){
  const el = document.getElementById('si-ps_api_key');
  if (!el) return false;
  return el.value.trim() !== (getApiKey() || '');
}

function _snapshotSettings(){
  _psSnapshot = _collectSettingValues();
  const el = document.getElementById('si-ps_api_key');
  if (el) el.dataset.saved = getApiKey() || '';
  _markSettingsClean();
}

function psIsDirty(){
  const cur = _collectSettingValues();
  const keys = new Set(Object.keys(cur).concat(Object.keys(_psSnapshot)));
  let dirty = false;
  keys.forEach(k => { if (String(cur[k]) !== String(_psSnapshot[k])) dirty = true; });
  return dirty || psApiKeyDirty();
}

function _markSettingsClean(){
  const cur = _collectSettingValues();
  const changed = {};
  const keys = new Set(Object.keys(cur).concat(Object.keys(_psSnapshot)));
  keys.forEach(k => { if (String(cur[k]) !== String(_psSnapshot[k])) changed[k] = true; });

  // Row-level markers: a changed row gets a quiet accent edge.
  document.querySelectorAll('#settings-main .ps-row[data-key]').forEach(row => {
    row.classList.toggle('dirty', !!changed[row.dataset.key]);
  });

  const total = Object.keys(changed).length + (psApiKeyDirty() ? 1 : 0);
  const btn = document.getElementById('settings-save-btn');
  if (btn) btn.disabled = total === 0;
  const note = document.getElementById('settings-dirty-note');
  if (note) {
    note.hidden = total === 0;
    if (total) note.textContent = t('psUnsavedN').replace('%s', total);
  }

  // Rail dots: point at the pages that still have unsaved work.
  document.querySelectorAll('#settings-nav .ps-nav-btn').forEach(b => {
    const page = b.dataset.page;
    const has = Object.keys(changed).some(k => {
      const row = document.querySelector(`#settings-main .ps-row[data-key="${CSS.escape(k)}"]`);
      return row && row.closest('.ps-page') && row.closest('.ps-page').id === 'ps-page-' + page;
    }) || (page === 'account' && psApiKeyDirty());
    b.classList.toggle('has-dirty', has);
  });
}

// ── Open / close / load ────────────────────────────────────────────────────
function psApplyStaticLabels(){
  const set = (id, txt) => { const el = document.getElementById(id); if (el) el.textContent = txt; };
  set('lbl-settings-title', t('settingsTitle'));
  set('settings-cancel-btn', t('settingsCancel'));
  set('settings-save-btn', t('settingsSave'));
  const inp = document.getElementById('settings-search');
  if (inp) inp.placeholder = t('settingsSearch');
  const closeBtn = document.querySelector('.ps-set-close');
  if (closeBtn) closeBtn.setAttribute('aria-label', t('psClose'));
  const modal = document.getElementById('settings-modal');
  if (modal) modal.setAttribute('aria-label', t('settingsTitle'));
}

function psSetBanner(text){
  const el = document.getElementById('ps-banner');
  if (!el) return;
  if (!text) { el.hidden = true; el.innerHTML = ''; return; }
  el.hidden = false;
  el.innerHTML = `<span class="ps-banner-msg">${esc(text)}</span>
    <button type="button" class="ps-btn ghost small" data-ps-action="retry">${esc(t('psRetry'))}</button>`;
}

async function openSettings(page){
  const modal = document.getElementById('settings-modal');
  if (!modal) return;
  const wasOpen = modal.classList.contains('open');
  if (!wasOpen) {
    psFocus = document.activeElement;
    modal.classList.add('open');
    document.body.classList.add('settings-open');
    document.body.classList.remove('ps-drill'); // phones start on the category list
  }
  if (page) psPage = page;
  psApplyStaticLabels();
  psRenderAll();
  if (!wasOpen) {
    const first = document.querySelector('#settings-nav .ps-nav-btn.active') || document.getElementById('settings-search');
    if (first) setTimeout(() => { try { first.focus({ preventScroll: true }); } catch (e) {} }, 30);
  }
  await psLoad();
}

async function psLoad(){
  const token = ++psToken;
  psSetBanner('');
  try {
    const d = await api('GET', '/config/settings');     // eslint-disable-line no-undef
    if (token !== psToken) return;
    _settingsData = d || {};                             // eslint-disable-line no-undef
    const pageEl = document.getElementById('ps-page-' + psPage);
    const keepScroll = document.getElementById('settings-main');
    const st = keepScroll ? keepScroll.scrollTop : 0;
    psRenderAll();
    if (keepScroll) keepScroll.scrollTop = st;
    if (pageEl) psShowPage(psPage, false);
    _snapshotSettings();
    loadAdminPanel();
  } catch (e) {
    if (token !== psToken) return;
    // Shell, appearance and account stay usable; only the server rows are
    // missing. Retry is one tap, and the layout never collapses to legacy.
    psSetBanner(t('psLoadFailed') + (e && e.status === 429 ? ' ' + t('psRateLimited') : (e && e.detail ? ' — ' + e.detail : '')));
    _snapshotSettings();
  }
}

function closeSettings(){
  const modal = document.getElementById('settings-modal');
  if (!modal || !modal.classList.contains('open')) return;
  if (psIsDirty() && !confirm(t('psLeaveDirty'))) return;
  modal.classList.remove('open');
  document.body.classList.remove('settings-open', 'searching');
  const s = document.getElementById('settings-search');
  if (s) s.value = '';
  const cnt = document.getElementById('ps-search-count');
  if (cnt) cnt.textContent = '';
  if (psFocus && typeof psFocus.focus === 'function') { try { psFocus.focus({ preventScroll: true }); } catch (e) {} }
  psFocus = null;
}

function psSettingsRefresh(){
  const cur = _collectSettingValues();
  psApplyStaticLabels();
  psRenderAll();
  // Restore unsaved edits across the re-render (language switch must not
  // silently discard typing).
  Object.keys(cur).forEach(k => {
    const el = document.getElementById('si-' + k);
    if (!el) return;
    if (el.type === 'checkbox') { el.dataset.val = cur[k]; el.checked = cur[k] === 'on'; }
    else el.value = cur[k];
  });
  const apiEl = document.getElementById('si-ps_api_key');
  if (apiEl) apiEl.value = getApiKey() || '';
  psSyncValueBadges();
  psSyncLocal();
  _markSettingsClean();
  const q = document.getElementById('settings-search');
  if (q && q.value) filterSettings(q.value);
}
window.psSettingsRefresh = psSettingsRefresh;

// ── Save (role-aware, partial: only what actually changed) ─────────────────
async function saveSettings(){
  const cur = _collectSettingValues();
  const values = {};
  Object.keys(cur).forEach(k => {
    if (String(cur[k]) !== String(_psSnapshot[k])) values[k] = cur[k];
  });

  const apiEl = document.getElementById('si-ps_api_key');
  const keyChanged = psApiKeyDirty();
  if (keyChanged && apiEl && !_NATIVE) setApiKey(apiEl.value.trim());  // eslint-disable-line no-undef

  if (!Object.keys(values).length) {
    if (keyChanged) { toast(t('settingsSaved')); _snapshotSettings(); _markSettingsClean(); }  // eslint-disable-line no-undef
    return;
  }

  try {
    const nonAdmin = (!_NATIVE && window._isAdmin === false);          // eslint-disable-line no-undef
    const result = nonAdmin
      ? await api('PUT', '/config/my-settings', { values })             // eslint-disable-line no-undef
      : await api('PATCH', '/config/settings', { values });             // eslint-disable-line no-undef

    toast(t('settingsSaved'));                                          // eslint-disable-line no-undef
    Object.keys(values).forEach(k => {
      if (_settingsData[k]) _settingsData[k].value = values[k];         // eslint-disable-line no-undef
    });
    _snapshotSettings();
    _markSettingsClean();
    if (result && result.restart_required && result.restart_required.length) {
      const notice = document.getElementById('settings-restart-notice');
      if (notice) { notice.textContent = t('settingsRestart'); notice.hidden = false; }
    }
  } catch (err) {
    // Daemon down on a backend switch: offer to start it, then retry.
    if (err && err.status === 409 && values.LLM_BACKEND) {
      if (confirm((err.detail || '') + '\n\n' + t('startBackendQ').replace('%s', values.LLM_BACKEND))) {
        try {
          const result = await api('PATCH', '/config/settings', { values, start_backend: true });  // eslint-disable-line no-undef
          toast(t('settingsSaved'));                                    // eslint-disable-line no-undef
          _snapshotSettings();
          if (result && result.restart_required && result.restart_required.length) {
            const notice = document.getElementById('settings-restart-notice');
            if (notice) { notice.hidden = false; }
          }
          await openSettings(psPage); // redraw with the new engine's model list
          return;
        } catch (e2) {
          toast(e2.detail || t('connErr'), true);                       // eslint-disable-line no-undef
          return;
        }
      }
      return;
    }
    toast((err && err.detail) ? err.detail : t('connErr'), true);       // eslint-disable-line no-undef
    return;
  }

  // Native only-server: the PATCH above was intercepted and wrote only the
  // phone's ConfigStore. Push personal keys to the server as well, otherwise
  // server-side prompt/city/voice never sees the change (one-way settings).
  if (_NATIVE && typeof _serverMode !== 'undefined' && _serverMode === 'only-server') {
    const personal = {};
    Object.keys(values).forEach(k => { if (PS_PERSONAL_KEYS.has(k)) personal[k] = values[k]; });
    if (Object.keys(personal).length) {
      try {
        await api('PUT', '/config/my-settings', { values: personal });  // eslint-disable-line no-undef
      } catch (e) {
        toast(e.detail || t('connErr'), true);                            // eslint-disable-line no-undef
      }
    }
  }

  // Native model/engine knobs need a model release + warm-up to take effect.
  if (_NATIVE) {
    const _reloadKeys = ['LLM_MODEL', 'LLM_BACKEND_TYPE', 'LLM_MTP', 'LLM_NUM_CTX',
      'LLM_MAX_OUTPUT_TOKENS', 'LLM_CONV_CACHE', 'LLM_CPU_THREADS'];
    if (Object.keys(values).some(k => _reloadKeys.includes(k))) {
      try { await _NATIVE.llmRelease(); } catch (e) {}
      _modelBoxWarmFile = '';
      try { _NATIVE.llmWarm({ system: _nativeSystem() }).catch(()=>{}); } catch (e) {}  // eslint-disable-line no-undef
      if (values.LLM_MODEL) setTimeout(() => { try { loadModelBox(); } catch (e) {} }, 300);
    }
  }

  // Refresh runtime config so TTS/STT/model changes take effect immediately.
  try {
    config = await api('GET', '/config');                               // eslint-disable-line no-undef
    const s = await api('GET', '/config/settings');                     // eslint-disable-line no-undef
    if (s) {
      Object.assign(_settingsData, s);                                   // eslint-disable-line no-undef
      _serverMode = (s.SYNC_MODE && s.SYNC_MODE.value) ? s.SYNC_MODE.value : _serverMode;  // eslint-disable-line no-undef
      if (typeof refreshServerStatus === 'function') refreshServerStatus();
      if (_serverMode === 'only-server' && typeof _nativeChatRestore === 'function') _nativeChatRestore();
    }
    if (typeof _autoSync === 'function') setTimeout(_autoSync, 800);
  } catch (e) {}

  if (values.LLM_BACKEND) { await openSettings(psPage); return; }
}

// ── Admin panel (moved here with the rest of the settings surface) ─────────
function _applyRoleLock(isAdmin){
  const main = document.getElementById('settings-main');
  if (!main) return;
  let note = document.getElementById('settings-readonly-note');
  if (!isAdmin && !_NATIVE){                                            // eslint-disable-line no-undef
    if (!note) {
      note = document.createElement('div');
      note.id = 'settings-readonly-note';
      note.className = 'ps-readonly-note';
      main.insertBefore(note, main.firstChild);
    }
    note.hidden = false;
    note.textContent = t('readonlyNote');
  } else if (note) {
    note.hidden = true;
  }
}

async function loadAdminPanel(){
  const box = document.getElementById('admin-review-box');
  if (!box) return;
  let me = null;
  try { const d = await api('GET', '/users/me'); me = d && d.user; }   // eslint-disable-line no-undef
  catch (e) { return; }

  if (me && me.name) {
    if (typeof setUsername === 'function') setUsername(me.name);        // eslint-disable-line no-undef
    const un = document.getElementById('si-username');
    if (un) un.textContent = me.name;
  }
  if (me && me.is_admin) window._isAdmin = true;
  if (me) {
    const st = document.getElementById('si-status');
    if (st) st.textContent = me.is_admin ? t('adminRole') : (me.is_approved ? t('adminApproved') : t('adminPending'));
  }
  if (!me || !me.is_admin) { _applyRoleLock(false); return; }

  _applyRoleLock(true);
  box.hidden = false;
  try {
    const u = await api('GET', '/users');                               // eslint-disable-line no-undef
    window._adminUsers = u.users || [];
    const list = document.getElementById('admin-users-list');
    if (list) {
      list.innerHTML = window._adminUsers.map((usr, i) => {
        const badge = usr.is_admin ? t('adminRole') : (usr.is_approved ? t('adminApproved') : t('adminPending'));
        let btn = '';
        if (!usr.is_admin) {
          btn = usr.is_approved
            ? `<button class="ps-btn ghost small" data-ps-user="unapprove" data-i="${i}">${esc(t('adminReject'))}</button>`
            : `<button class="ps-btn ghost small" data-ps-user="approve" data-i="${i}">${esc(t('adminApprove'))}</button>`;
          btn += ` <button class="ps-btn ghost small danger" data-ps-user="delete" data-i="${i}">${esc(t('adminDelete'))}</button>`;
        }
        return `<div class="ps-user-row"><span class="ps-user-name">${esc(usr.name || usr.user_id || usr.id)}
          <span class="ps-user-badge">${badge}</span></span>${btn}</div>`;
      }).join('');
    }
  } catch (e) { /* admins without user-list access keep the rest working */ }
  await refreshReviewList();
  loadAuditPanel();
}

async function refreshReviewList(){
  const el = document.getElementById('admin-review-list');
  if (!el) return;
  let patterns = [];
  try { const d = await api('GET', '/admin/patterns/review'); patterns = d.patterns || []; }  // eslint-disable-line no-undef
  catch (e) { el.innerHTML = `<div class="ps-err">${esc(t('connErr'))}</div>`; return; }
  window._reviewItems = patterns;
  el.innerHTML = patterns.length ? patterns.map((p, i) => {
    const groups = (p.groups || []).map(g => `${esc(g.group)} (${g.supports})`).join(' vs ');
    return `<div class="ps-list-row">
      <span class="ps-list-main"><code>${esc(p.signature)}</code><br><span class="ps-muted">${groups}</span></span>
      <button class="ps-btn ghost small" data-ps-pattern="1" data-i="${i}">${esc(t('adminApprove'))}</button>
      <button class="ps-btn ghost small" data-ps-pattern="0" data-i="${i}">${esc(t('adminReject'))}</button>
    </div>`;
  }).join('') : `<div class="ps-muted">${esc(t('adminReviewEmpty'))}</div>`;
}

// Per-user connected accounts: mail and the optional Nextcloud remote.
// Secrets go to the encrypted store and are never rendered back.
async function loadCredsBox(){
  const box = document.getElementById('creds-box'); if (!box) return;
  let creds = [];
  try { creds = (await api('GET', '/users/me/credentials')).credentials || []; } catch (e) {}
  let sync = { accounts: [], conflicts: 0 };
  try { sync = await api('GET', '/stores/sync/status') || sync; } catch (e) {}
  let dav = { enabled: false, url: '', running: false };
  try { dav = await api('GET', '/stores/caldav') || dav; } catch (e) {}
  const by = {}; creds.forEach(c => { by[c.provider] = c; });
  const mail = by.gmail || by.proton;
  const nc = by.nextcloud;
  const syncAcc = (sync.accounts || [])[0];
  const syncLine = syncAcc
    ? (syncAcc.last_error ? t('syncError').replace('{e}', syncAcc.last_error)
       : (syncAcc.last_sync_at ? t('syncOk').replace('{t}', syncAcc.last_sync_at) : t('syncNever')))
    : t('syncNever');
  box.innerHTML = `
    <div class="cred-block">
      <div class="cred-head"><span>${esc(t('credMail'))}</span>
        <span class="cred-state${mail ? ' on' : ''}">${mail ? esc(mail.account || '') : esc(t('credNone'))}</span></div>
      <div class="cred-fields">
        <select class="ps-select" id="cred-mail-provider">
          <option value="gmail">Gmail</option><option value="proton">ProtonMail</option></select>
        <input class="ps-text" id="cred-mail-account" maxlength="200" autocomplete="email" placeholder="${esc(t('mailAddress'))}">
        <input class="ps-text" id="cred-mail-secret" type="password" maxlength="500" autocomplete="off" placeholder="${esc(t('mailSecret'))}">
      </div>
      <div class="cred-actions">
        <button type="button" class="ps-btn small" onclick="saveCred('mail')">${esc(t('save'))}</button>
        ${mail ? `<button type="button" class="ps-btn ghost small" onclick="delCred('${esc(mail.provider)}')">${esc(t('del'))}</button>` : ''}
      </div>
    </div>
    <div class="cred-block">
      <div class="cred-head"><span>${esc(t('credNc'))}</span>
        <span class="cred-state${nc ? ' on' : ''}">${nc ? esc(nc.account || '') : esc(t('credNone'))}</span></div>
      <div class="cred-fields">
        <input class="ps-text" id="cred-nc-url" maxlength="500" placeholder="${esc(t('ncUrl'))}">
        <input class="ps-text" id="cred-nc-user" maxlength="200" autocomplete="username" placeholder="${esc(t('ncUser'))}">
        <input class="ps-text" id="cred-nc-pass" type="password" maxlength="500" autocomplete="off" placeholder="${esc(t('ncPass'))}">
      </div>
      <div class="cred-actions">
        <button type="button" class="ps-btn small" onclick="saveCred('nc')">${esc(t('save'))}</button>
        ${nc ? `<button type="button" class="ps-btn ghost small" onclick="delCred('nextcloud')">${esc(t('del'))}</button>` : ''}
      </div>
      <div class="cred-sync">
        <div class="cred-head"><span>${esc(t('syncTitle'))}</span>
          <span class="cred-state${syncAcc && !syncAcc.last_error ? ' on' : ''}">${esc(syncLine)}</span></div>
        <div class="cred-actions">
          <button type="button" class="ps-btn ghost small" id="sync-now" onclick="syncNow()">${esc(t('syncNow'))}</button>
        </div>
        ${sync.conflicts ? `<div class="ps-muted">${esc(t('syncConflicts').replace('{n}', sync.conflicts))}</div>` : ''}
      </div>
    </div>
    <div class="cred-block">
      <div class="cred-head"><span>${esc(t('caldavTitle'))}</span>
        <span class="cred-state${dav.running ? ' on' : ''}">${esc(dav.running ? t('caldavRunning') : t('caldavOff'))}</span></div>
      ${dav.enabled ? `<div class="cred-fields">
        <input class="ps-text" id="cred-dav-url" readonly value="${esc(dav.url)}" onclick="this.select()">
      </div>` : ''}
      <div class="ps-muted">${esc(t('caldavHowTo'))}</div>
    </div>`;
  if (mail) { const sel = document.getElementById('cred-mail-provider'); if (sel) sel.value = mail.provider; }
}
let _modelBoxDl = false;
let _modelBoxLh = null;
let _modelBoxWarmFile = '';

async function loadModelBox(){
  const el = document.getElementById('model-box-status'); if (!el || !_NATIVE) return;
  try {
    const st = await _NATIVE.modelStatus();
    const cur = (typeof _settingsData !== 'undefined' && _settingsData.LLM_MODEL && _settingsData.LLM_MODEL.value)
      ? _settingsData.LLM_MODEL.value : ((st && (st.configured || st.model_file)) || '-');
    const parts = [t('modelBoxSelected').replace('%s', String(cur))];
    if (st && st.available) parts.push(t('modelBoxFileOk'));
    else parts.push(t('modelBoxFileMissing'));
    if (st && st.loaded) {
      parts.push(t('modelBoxLoaded') + (st.backend ? ' · ' + t('modelBoxBackend').replace('%s', String(st.backend)) : ''));
    } else if (st && st.available) {
      parts.push(t('modelBoxLoading'));
      const file = String(st.model_file || '');
      if (file && file !== _modelBoxWarmFile) {
        _modelBoxWarmFile = file;
        try { _NATIVE.llmWarm({ system: _nativeSystem() }).catch(()=>{}); } catch (e) {}  // eslint-disable-line no-undef
      }
    }
    if (st && st.last_error) parts.push(t('modelBoxError').replace('%s', st.last_error));
    el.textContent = parts.join(' · ');
    const dlBtn = document.getElementById('model-box-dl');
    if (dlBtn) dlBtn.disabled = _modelBoxDl;
  } catch (e) { el.textContent = t('connErr'); }
}

function finishModelDownload(ok){
  _modelBoxDl = false;
  const dlBtn = document.getElementById('model-box-dl');
  const cancelBtn = document.getElementById('model-box-cancel');
  if (dlBtn) dlBtn.disabled = false;
  if (cancelBtn) cancelBtn.style.display = 'none';
  if (_modelBoxLh && _modelBoxLh.remove) { try { _modelBoxLh.remove(); } catch (e) {} _modelBoxLh = null; }
  if (ok) {
    _modelBoxWarmFile = '';
    (async () => {
      try {
        _settingsData = await api('GET', '/config/settings');  // eslint-disable-line no-undef
        psRenderAll();
      } catch (e) {}
      try { await _NATIVE.llmWarm({ system: _nativeSystem() }); } catch (e) {}  // eslint-disable-line no-undef
      loadModelBox();
      try { toast(t('obModelDownDone')); } catch (e) {}  // eslint-disable-line no-undef
    })();
  } else {
    loadModelBox();
  }
}

async function downloadModelFromSettings(){
  if (_modelBoxDl) return;
  try {
    const info = await _NATIVE.modelDownloadStatus();
    const targets = (info && info.targets) || [];
    const cur = (typeof _settingsData !== 'undefined' && _settingsData.LLM_MODEL && _settingsData.LLM_MODEL.value) || '';
    let target = targets.find(x => x.model && x.model === cur)
      || targets.find(x => String(x.id || '').startsWith('hf-')) || targets[0];
    if (!target) { toast(t('modelBoxError').replace('%s', 'target yok'), true); return; }  // eslint-disable-line no-undef
    _modelBoxDl = true;
    _modelBoxWarmFile = '';
    const prog = document.getElementById('model-box-progress');
    const pct = document.getElementById('model-box-pct');
    const dlBtn = document.getElementById('model-box-dl');
    const cancelBtn = document.getElementById('model-box-cancel');
    if (prog) prog.style.display = 'block';
    if (pct) { pct.style.display = 'block'; pct.textContent = t('obModelDownStart'); }
    if (dlBtn) dlBtn.disabled = true;
    if (cancelBtn) cancelBtn.style.display = '';
    if (_modelBoxLh && _modelBoxLh.remove) { try { await _modelBoxLh.remove(); } catch (e) {} }
    _modelBoxLh = await _NATIVE.addListener('modelProgress', (d) => {
      if (!d || d.kind === 'embedding') return;
      if (d.state === 'done') {
        const bar = document.getElementById('model-box-bar');
        if (bar) bar.style.width = '100%';
        if (pct) pct.textContent = t('obModelDownDone');
        finishModelDownload(true);
      } else if (d.state === 'failed' || d.state === 'cancelled') {
        if (pct) pct.textContent = d.state === 'cancelled' ? t('obModelCancel') : t('obModelDownFail');
        finishModelDownload(false);
      } else {
        const p = Math.max(0, Math.min(100, Math.round(d.percentage || 0)));
        const bar = document.getElementById('model-box-bar');
        if (bar) bar.style.width = p + '%';
        if (pct) pct.textContent = t('obModelPct').replace('%s', d.total > 0 ? formatBytes(d.bytes) + ' / ' + formatBytes(d.total) : formatBytes(d.bytes));  // eslint-disable-line no-undef
      }
    });
    await _NATIVE.startModelDownload({ target: target.id });
  } catch (e) {
    finishModelDownload(false);
  }
}

async function cancelModelFromSettings(){
  try { await _NATIVE.cancelModelDownload(); } catch (e) {}
}

async function loadServerSyncBox(){
  const el = document.getElementById('server-sync-status'); if (!el || !_NATIVE) return;
  try {
    const st = await _NATIVE.serverStatus();
    if (!st || !st.configured) {
      el.textContent = t('serverSyncNotConfigured');
      return;
    }
    let ds = null;
    try { ds = await _NATIVE.storesStatus(); } catch (e) {}
    const parts = [];
    if (ds) {
      const dirty = ds.dirty | 0;
      parts.push(dirty ? t('serverSyncPending').replace('{n}', String(dirty)) : t('serverSyncIdle'));
      if (ds.last_sync_ms) parts.push(t('serverSyncLast').replace('{t}', new Date(ds.last_sync_ms).toLocaleString()));
      parts.push(t('serverSyncCounts')
        .replace('{n}', String(ds.notes | 0))
        .replace('{t}', String(ds.tasks | 0))
        .replace('{e}', String(ds.events | 0)));
    }
    el.textContent = parts.join(' · ');
  } catch (e) { el.textContent = t('connErr'); }  // eslint-disable-line no-undef
}

async function nativeSyncNow(){
  const btn = document.getElementById('server-sync-btn'); if (btn) btn.disabled = true;
  try {
    const r = await _NATIVE.syncNow();
    if (r && r.ok === false) throw new Error(r.error || 'sync');
    toast(t('syncDone'));  // eslint-disable-line no-undef
    await loadServerSyncBox();
    if (typeof storeView !== 'undefined' && storeView) loadStoreView();
  } catch (e) {
    toast(t('syncError').replace('{e}', (e && e.message) || ''), true);  // eslint-disable-line no-undef
  }
  if (btn) btn.disabled = false;
}

async function loadAppsBox(){
  const box = document.getElementById('apps-keys'); if (!box) return;
  let keys = [];
  try { keys = (await api('GET', '/users/me/keys')).keys || []; }  // eslint-disable-line no-undef
  catch (e) { box.innerHTML = `<div class="ps-err">${esc(t('connErr'))}</div>`; return; }
  if (!keys.length) { box.innerHTML = `<div class="ps-muted">${esc(t('appsNoKeys'))}</div>`; return; }
  box.innerHTML = keys.map(k => `<div class="apps-key-row">
      <span class="apps-key-name">${esc(k.name || 'device')}</span>
      <button type="button" class="ps-btn ghost small" data-ps-revoke="${esc(k.id)}">${esc(t('appsRevoke'))}</button>
    </div>`).join('');
}

async function createAppKey(){
  const input = document.getElementById('apps-key-name');
  const btn = document.getElementById('apps-create-btn');
  const name = (input ? input.value : '').trim() || 'MCP client';
  if (btn) btn.disabled = true;
  try {
    const r = await api('POST', '/users/me/keys', { name });  // eslint-disable-line no-undef
    showNewAppKey(r);
    if (input) input.value = '';
    toast(t('appsKeyCreated'));  // eslint-disable-line no-undef
    loadAppsBox();
  } catch (e) { toast(t('connErr'), true); }  // eslint-disable-line no-undef
  if (btn) btn.disabled = false;
}

// The raw key exists only in this response: render it as a DOM value (never
// as HTML) with a copy button, until the settings view is re-rendered.
function showNewAppKey(r){
  const box = document.getElementById('apps-new-key'); if (!box) return;
  box.hidden = false;
  box.textContent = '';
  const title = document.createElement('div');
  title.className = 'ps-muted';
  title.textContent = t('appsNewKeyTitle');
  const row = document.createElement('div');
  row.className = 'cred-fields apps-new-key-row';
  const inp = document.createElement('input');
  inp.type = 'text'; inp.className = 'ps-text'; inp.id = 'apps-new-key-value';
  inp.readOnly = true; inp.value = r.api_key || '';
  inp.onclick = () => inp.select();
  const copy = document.createElement('button');
  copy.type = 'button'; copy.className = 'ps-btn ghost small'; copy.textContent = t('copy');
  copy.onclick = async () => {
    try { await navigator.clipboard.writeText(inp.value); toast(t('copied')); }
    catch (e) { inp.select(); try { document.execCommand('copy'); } catch (e2) {} toast(t('copied')); }
  };
  row.append(inp, copy);
  box.append(title, row);
}

async function revokeAppKey(id){
  try {
    await api('DELETE', '/users/me/keys/' + encodeURIComponent(id));  // eslint-disable-line no-undef
    toast(t('settingsSaved'));  // eslint-disable-line no-undef
    loadAppsBox();
  } catch (e) { toast(t('connErr'), true); }  // eslint-disable-line no-undef
}

async function syncNow(){
  const btn = document.getElementById('sync-now');
  if (btn) btn.disabled = true;
  try {
    const r = await api('POST', '/stores/sync');
    const failed = (r.results || []).find(x => x && x.ok === false);
    toast(failed ? t('syncError').replace('{e}', failed.error || '') : t('syncDone'), !!failed);
  } catch (e) { toast(t('connErr'), true); }
  if (btn) btn.disabled = false;
  loadCredsBox();
}
async function saveCred(kind){
  try {
    if (kind === 'mail') {
      const provider = document.getElementById('cred-mail-provider').value;
      const account = document.getElementById('cred-mail-account').value.trim();
      const secret = document.getElementById('cred-mail-secret').value;
      if (!account || !secret) { toast(t('needFields'), true); return; }
      await api('POST', '/users/me/credentials', { provider, account, secret });
    } else {
      const url = document.getElementById('cred-nc-url').value.trim();
      const user = document.getElementById('cred-nc-user').value.trim();
      const pass = document.getElementById('cred-nc-pass').value;
      if (!url || !user || !pass) { toast(t('needFields'), true); return; }
      await api('POST', '/users/me/credentials', { provider: 'nextcloud', account: user, secret: pass, url });
    }
    toast(t('settingsSaved'));
    loadCredsBox();
  } catch (e) { toast(t('connErr'), true); }
}
async function delCred(provider){
  try {
    await api('DELETE', '/users/me/credentials/' + encodeURIComponent(provider));
    toast(t('settingsSaved'));
    loadCredsBox();
  } catch (e) { toast(t('connErr'), true); }
}

async function loadAuditPanel(){
  const el = document.getElementById('admin-audit-list');
  const al = document.getElementById('admin-audit-alert');
  if (!el) return;
  let d = null;
  try { d = await api('GET', '/admin/audit/overview'); }                // eslint-disable-line no-undef
  catch (e) { el.innerHTML = `<div class="ps-err">${esc(t('connErr'))}</div>`; return; }

  const a = d.alert || {};
  if (al) {
    al.innerHTML = a.breached
      ? `<div class="ps-err">${esc(t('adminAuditAlert')
          .replace('{rate}', Math.round((a.error_rate || 0) * 100))
          .replace('{th}', Math.round((a.threshold || 0) * 100))
          .replace('{err}', a.errors || 0)
          .replace('{total}', a.total || 0))}</div>`
      : '';
  }
  const days = d.days || [];
  if (!days.length) { el.innerHTML = `<div class="ps-muted">${esc(t('adminAuditEmpty'))}</div>`; return; }

  const nf = n => (n == null ? '—' : String(Math.round(n)));
  const row = dd => {
    const dur = dd.dur_ms || {};
    const lat = dur.n ? `${nf(dur.avg)} / ${nf(dur.p95)} ms` : '—';
    const src = dd.source === 'summary' ? t('adminAuditSrcSummary') : t('adminAuditSrcDetail');
    const csv = dd.source === 'summary'
      ? ` · <a href="/admin/audit/export/${encodeURIComponent(dd.day)}">${esc(t('adminAuditExport'))}</a>` : '';
    const day = (() => { try { return new Date(dd.day + 'T12:00:00').toLocaleDateString(lang === 'tr' ? 'tr-TR' : 'en-GB', { day:'numeric', month:'short' }); } catch (e) { return dd.day; } })();
    return `<div class="ps-audit-row">
      <span class="ps-audit-day" title="${esc(dd.day)}">${esc(day)}</span>
      <span class="ps-audit-num">${dd.total}</span>
      <span class="ps-audit-num${dd.errors > 0 ? ' err' : ''}">${dd.errors}</span>
      <span class="ps-audit-lat">${lat}</span>
      <span class="ps-audit-src">${esc(src)}${csv}</span>
    </div>`;
  };
  el.innerHTML = `<div class="ps-audit-row ps-audit-head">
      <span class="ps-audit-day">${esc(t('adminAuditDay'))}</span>
      <span class="ps-audit-num">${esc(t('adminAuditCalls'))}</span>
      <span class="ps-audit-num">${esc(t('adminAuditErr'))}</span>
      <span class="ps-audit-lat">${esc(t('adminAuditLat'))}</span>
      <span class="ps-audit-src">${esc(t('adminAuditSrc'))}</span>
    </div>` + days.map(row).join('');
}

async function approveUser(i){
  const u = (window._adminUsers || [])[i]; if (!u) return;
  await api('POST', `/users/${encodeURIComponent(u.id)}/approve`, {});   // eslint-disable-line no-undef
  toast(t('settingsSaved')); loadAdminPanel();                           // eslint-disable-line no-undef
}
async function unapproveUser(i){
  const u = (window._adminUsers || [])[i]; if (!u) return;
  await api('POST', `/users/${encodeURIComponent(u.id)}/unapprove`, {}); // eslint-disable-line no-undef
  toast(t('settingsSaved')); loadAdminPanel();                           // eslint-disable-line no-undef
}
async function deleteUser(i){
  const u = (window._adminUsers || [])[i]; if (!u) return;
  if (!confirm(t('adminDeleteConfirm'))) return;
  try { await api('DELETE', `/users/${encodeURIComponent(u.id)}`); }     // eslint-disable-line no-undef
  catch (e) { toast(t('connErr'), true); return; }                       // eslint-disable-line no-undef
  toast(t('settingsSaved')); loadAdminPanel();                           // eslint-disable-line no-undef
}
async function decidePattern(i, approve){
  const p = (window._reviewItems || [])[i]; if (!p) return;
  const top = (p.groups || []).slice().sort((a, b) => b.supports - a.supports)[0] || {};
  await api('POST', `/admin/patterns/${approve ? 'approve' : 'reject'}`, { signature: p.signature, group: top.group || '' });  // eslint-disable-line no-undef
  toast(t('settingsSaved')); refreshReviewList();                        // eslint-disable-line no-undef
}
window.approveUser = approveUser;
window.unapproveUser = unapproveUser;
window.deleteUser = deleteUser;
window.decidePattern = decidePattern;

// ── Event wiring (once, delegated — no inline handlers in the new markup) ──
function psWire(){
  if (_psWired) return;
  _psWired = true;

  // Search: live filter over every row (local + server). Wired once on the
  // static input, so re-renders never lose the listener.
  const search = document.getElementById('settings-search');
  if (search) search.addEventListener('input', () => filterSettings(search.value));

  document.addEventListener('click', e => {
    const nav = e.target.closest && e.target.closest('.ps-nav-btn');
    if (nav) { psShowPage(nav.dataset.page, false); if (window.innerWidth <= 680) document.body.classList.add('ps-drill'); return; }

    const seg = e.target.closest && e.target.closest('[data-ps-seg]');
    if (seg) { const d = psDescById(seg.dataset.psSeg); if (d && d.set) { d.set(seg.dataset.val); psSyncLocal(); } return; }

    const sw = e.target.closest && e.target.closest('[data-ps-swatch]');
    if (sw) { const d = psDescById(sw.dataset.psSwatch); if (d && d.set) { d.set(sw.dataset.val); psSyncLocal(); } return; }

    const info = e.target.closest && e.target.closest('[data-ps-info]');
    if (info) {
      const row = info.closest('.ps-row');
      const hint = row && row.querySelector('.ps-hint');
      if (hint) {
        hint.hidden = !hint.hidden;
        info.setAttribute('aria-expanded', hint.hidden ? 'false' : 'true');
        info.classList.toggle('on', !hint.hidden);
      }
      return;
    }

    const rvk = e.target.closest && e.target.closest('[data-ps-revoke]');
    if (rvk) { revokeAppKey(rvk.dataset.psRevoke); return; }

    const act = e.target.closest && e.target.closest('[data-ps-action]');
    if (act) {
      const a = act.dataset.psAction;
      if (a === 'retry') { psLoad(); return; }
      if (a === 'dismiss') { closeSettings(); return; }
      if (a === 'save') { saveSettings(); return; }
      if (a === 'logout' && typeof logoutUser === 'function') { logoutUser(); return; }  // eslint-disable-line no-undef
      return;
    }

    const usr = e.target.closest && e.target.closest('[data-ps-user]');
    if (usr) {
      const i = parseInt(usr.dataset.i, 10) || 0;
      if (usr.dataset.psUser === 'approve') approveUser(i);
      else if (usr.dataset.psUser === 'unapprove') unapproveUser(i);
      else if (usr.dataset.psUser === 'delete') deleteUser(i);
      return;
    }

    const pat = e.target.closest && e.target.closest('[data-ps-pattern]');
    if (pat) { decidePattern(parseInt(pat.dataset.i, 10) || 0, pat.dataset.psPattern === '1'); return; }
  });

  document.addEventListener('change', e => {
    const el = e.target;
    if (!el || !el.matches) return;
    if (el.matches('input[data-ps-switch]')) {
      const d = psDescById(el.dataset.psSwitch);
      if (d && d.set) { d.set(el.checked); psSyncLocal(); }
      return;
    }
    if (el.matches('[data-ps-select]')) {
      const d = psDescById(el.dataset.psSelect);
      if (d && d.set) { d.set(el.value); psSyncLocal(); }
      return;
    }
    if (el.id && el.id.indexOf('si-') === 0) {
      if (el.type === 'checkbox') el.dataset.val = el.checked ? 'on' : 'off';
      psSyncValueBadges();
      _markSettingsClean();
    }
  });

  document.addEventListener('input', e => {
    const el = e.target;
    if (el && el.id && el.id.indexOf('si-') === 0) {
      psSyncValueBadges();
      _markSettingsClean();
    }
  });

  // Keyboard: Escape closes, Tab stays inside the dialog, arrow keys move the rail.
  document.addEventListener('keydown', e => {
    const modal = document.getElementById('settings-modal');
    if (!modal || !modal.classList.contains('open')) return;
    if (e.key === 'Escape') {
      const openMenu = document.querySelector('.sel-wrap.open');
      if (openMenu) return; // let the dropdown swallow its own Escape
      e.preventDefault();
      closeSettings();
      return;
    }
    if (e.key === 'Tab') { psTrapFocus(e); return; }
    const nav = document.activeElement;
    if (nav && nav.classList && nav.classList.contains('ps-nav-btn') &&
        (e.key === 'ArrowDown' || e.key === 'ArrowUp' || e.key === 'ArrowRight' || e.key === 'ArrowLeft')) {
      const tabs = Array.prototype.slice.call(document.querySelectorAll('#settings-nav .ps-nav-btn'));
      const i = tabs.indexOf(nav);
      const step = (e.key === 'ArrowDown' || e.key === 'ArrowRight') ? 1 : -1;
      const next = tabs[(i + step + tabs.length) % tabs.length];
      if (next) { e.preventDefault(); psShowPage(next.dataset.page, true); }
    }
  });
}

function psTrapFocus(e){
  const box = document.querySelector('.ps-set-box');
  if (!box) return;
  const nodes = Array.prototype.filter.call(
    box.querySelectorAll('button, [href], input, select, textarea, [tabindex]:not([tabindex="-1"])'),
    el => !el.disabled && !el.hidden && el.offsetParent !== null
  );
  if (!nodes.length) return;
  const first = nodes[0], last = nodes[nodes.length - 1];
  if (e.shiftKey && document.activeElement === first) { e.preventDefault(); last.focus(); }
  else if (!e.shiftKey && document.activeElement === last) { e.preventDefault(); first.focus(); }
}

// Expose the pieces other modules/inline HTML call by name.
window.openSettings = openSettings;
window.closeSettings = closeSettings;
window.saveSettings = saveSettings;
window.filterSettings = filterSettings;
window.loadAdminPanel = loadAdminPanel;
window.refreshReviewList = refreshReviewList;
window.loadAuditPanel = loadAuditPanel;
