/* typi3t web shell — no framework, no CDN. */
(function () {
  "use strict";

  const PAGE_META = {
    home: { title: "دیکته", sub: "دیکتهٔ فارسی آفلاین، در محل نشانگر" },
    studio: { title: "استودیو", sub: "صوت/ویدئو → متن، ترجمه و دوبله" },
    translate: { title: "ترجمه", sub: "متنی و شنیداری، با provider قابل انتخاب" },
    models: { title: "مدل‌ها", sub: "وضعیت فایل‌های محلی و مسیرها" },
    settings: { title: "تنظیمات", sub: "موتور، دیکته، صدا و دیکشنری" },
  };

  const ICONS = {
    mic: '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round"><rect x="9" y="3" width="6" height="11" rx="3"/><path d="M5 11a7 7 0 0 0 14 0"/><path d="M12 18v3"/></svg>',
    chip: '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round"><rect x="6" y="6" width="12" height="12" rx="2"/><path d="M9 3v3M15 3v3M9 18v3M15 18v3M3 9h3M3 15h3M18 9h3M18 15h3"/></svg>',
    speaker: '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round"><path d="M4 10v4h4l5 4V6L8 10H4Z"/><path d="M16 9a4 4 0 0 1 0 6"/><path d="M18.5 6.5a8 8 0 0 1 0 11"/></svg>',
    core: '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round"><path d="M12 3v3M12 18v3M3 12h3M18 12h3"/><circle cx="12" cy="12" r="5"/><circle cx="12" cy="12" r="1.4"/></svg>',
  };

  const BACKENDS = { shenava: "Shenava", tinyasr: "tinyasr", fake: "آزمایشی" };
  const SOURCES = { microphone: "میکروفن", system: "صدای سیستم" };
  const PROFILES = { normal: "عادی", classroom: "کلاس درس" };
  const MODES = { "push-to-talk": "نگه‌داشتن", toggle: "تغییر وضعیت" };

  const state = {
    page: "home",
    values: null,
    meta: null,
    devices: [],
    deviceDefault: null,
    deviceError: "",
    models: null,
    history: [],
    replacements: {},
    dirty: false,
    hotkeyCapture: false,
    pingFailures: 0,
    warnedOffline: false,
    studio: {
      job: null,
      running: false,
      uploading: false,
      pollTimer: null,
      history: [],
      plain: false,
      tab: "text",
      engines: [],
      voicesLoaded: false,
      settingsLoaded: false,
      languages: [],
      defaultEngine: "sapi",
      defaultVoice: "",
      defaultTarget: "fa",
      speakerVoices: {},
      stage: "",
      tools: null,
      toolsTimer: null,
      exportFolder: "",
      lastExport: null,
    },
    translate: {
      settings: null,
      languages: [],
      providers: [],
      engines: [],
      loaded: false,
      busy: false,
      voicesLoaded: false,
      modelCache: {},
      modelTimer: null,
      clearKeys: [],
    },
  };

  let busyCount = 0;
  let checkTimer = null;

  // ── tiny helpers ───────────────────────────────────────────
  const $ = (selector, root) => (root || document).querySelector(selector);
  const $$ = (selector, root) => Array.from((root || document).querySelectorAll(selector));

  function escapeHtml(value) {
    return String(value == null ? "" : value)
      .replace(/&/g, "&amp;")
      .replace(/</g, "&lt;")
      .replace(/>/g, "&gt;")
      .replace(/"/g, "&quot;")
      .replace(/'/g, "&#39;");
  }

  function escapeAttr(value) {
    return escapeHtml(value);
  }

  function prettyKey(part) {
    const key = String(part || "").toLowerCase();
    const names = {
      ctrl: "Ctrl", control: "Ctrl", alt: "Alt", shift: "Shift", win: "Win",
      meta: "Win", space: "Space", enter: "Enter", escape: "Esc", esc: "Esc",
      backspace: "Backspace", delete: "Delete", insert: "Insert", tab: "Tab",
      pageup: "PgUp", pagedown: "PgDn", home: "Home", end: "End",
      left: "←", right: "→", up: "↑", down: "↓",
    };
    if (names[key]) return names[key];
    if (/^f\d{1,2}$/.test(key)) return key.toUpperCase();
    return key.length === 1 ? key.toUpperCase() : key;
  }

  function prettyHotkey(spec) {
    const parts = String(spec || "").split("+").filter(Boolean);
    return parts.length ? parts.map(prettyKey).join(" + ") : "—";
  }

  function formatBytes(bytes) {
    const value = Number(bytes || 0);
    if (!value) return "۰";
    const units = ["بایت", "کیلوبایت", "مگابایت", "گیگابایت"];
    let index = 0;
    let size = value;
    while (size >= 1024 && index < units.length - 1) {
      size /= 1024;
      index += 1;
    }
    const text = new Intl.NumberFormat("fa-IR", {
      maximumFractionDigits: size < 10 ? 1 : 0,
    }).format(size);
    return text + " " + units[index];
  }

  function radioValue(name) {
    const input = document.querySelector('input[name="' + name + '"]:checked');
    return input ? input.value : "";
  }

  function setRadio(name, value) {
    $$('input[name="' + name + '"]').forEach((input) => {
      input.checked = input.value === value;
    });
  }

  function setStatus(selector, message, kind) {
    const node = $(selector);
    if (!node) return;
    node.textContent = message;
    node.className = "status-line" + (kind ? " " + kind : "");
  }

  function toast(message, kind, timeout) {
    const box = $("#toasts");
    const node = document.createElement("div");
    node.className = "toast " + (kind || "info");
    node.textContent = message;
    box.appendChild(node);
    const delay = timeout === undefined ? 4200 : timeout;
    if (delay > 0) {
      setTimeout(() => {
        node.classList.add("out");
        setTimeout(() => node.remove(), 220);
      }, delay);
    }
  }

  function setBusy(on) {
    busyCount = Math.max(0, busyCount + (on ? 1 : -1));
    $("#busy").classList.toggle("hidden", busyCount === 0);
  }

  async function api(path, options) {
    const opts = options || {};
    const init = { method: opts.method || "GET", headers: {}, cache: "no-store" };
    if (opts.body !== undefined) {
      init.method = opts.method || "POST";
      init.headers["Content-Type"] = "application/json";
      init.body = JSON.stringify(opts.body);
    }
    const response = await fetch(path, init);
    let data = {};
    try {
      data = await response.json();
    } catch (error) {
      data = {};
    }
    if (!response.ok) {
      throw new Error(data.error || "HTTP " + response.status);
    }
    return data;
  }

  // ── routing ────────────────────────────────────────────────
  function showPage(page, updateUrl) {
    if (!PAGE_META[page]) page = "home";
    state.page = page;
    $$(".nav-item").forEach((item) => {
      item.classList.toggle("active", item.dataset.page === page);
    });
    $$(".page").forEach((section) => {
      section.classList.toggle("active", section.id === "page-" + page);
    });
    $("#page-title").textContent = PAGE_META[page].title;
    $("#page-sub").textContent = PAGE_META[page].sub;
    document.title = "typi3t — " + PAGE_META[page].title;
    if (updateUrl !== false) {
      const url = new URL(location.href);
      if (page === "home") url.searchParams.delete("page");
      else url.searchParams.set("page", page);
      history.replaceState(null, "", url);
    }
    window.scrollTo(0, 0);
    if (page === "models") refreshModels();
    if (page === "home") loadHistory();
    if (page === "studio") {
      loadStudioHistory();
      loadStudioSettings();
      loadStudioVoices();
      loadStudioTools();
    }
    if (page === "translate") loadTranslate();
    if (page !== "studio") {
      const audio = $("#studio-audio");
      if (audio) audio.pause();
      const video = $("#studio-video");
      if (video && !video.paused) video.pause();
    }
    if (page !== "translate") {
      const audio = $("#translate-audio");
      if (audio) audio.pause();
    }
  }

  // ── config ─────────────────────────────────────────────────
  function markDirty(dirty) {
    state.dirty = !!dirty;
    $("#dirty-dot").classList.toggle("dirty", state.dirty);
    $("#save-state").textContent = state.dirty
      ? "تغییرات ذخیره نشده"
      : "تغییرات ذخیره شده است";
  }

  function applyConfig(payload) {
    state.values = payload.values || {};
    state.meta = payload.meta || {};
    state.replacements = Object.assign({}, state.values.replacements || {});
    const values = state.values;
    const meta = state.meta;

    $("#version").textContent = meta.version || "0.1.0";
    setRadio("backend", values.backend || "shenava");
    setRadio("hotkey_mode", values.hotkey_mode || "push-to-talk");
    setRadio("capture_source", values.capture_source || "microphone");

    const modelDir =
      values.model_dir || (meta.shenava && meta.shenava.ok ? meta.shenava.path : "");
    const tinyDir =
      values.tinyasr_dir || (meta.tinyasr && meta.tinyasr.ok ? meta.tinyasr.path : "");

    $("#model_dir").value = modelDir || "";
    $("#tinyasr_dir").value = tinyDir || "";
    $("#tinyasr_beam").value = values.tinyasr_beam == null ? 4 : values.tinyasr_beam;
    $("#tinyasr_langs").value = values.tinyasr_langs || "fa";
    $("#hotkey").value = values.hotkey || "";
    $("#language").value = values.language || "fa";
    $("#inject_method").value = values.inject_method || "sendinput";
    $("#overlay_style").value = values.overlay_style || "pill";
    $("#streaming").checked = !!values.streaming;
    $("#preview").checked = !!values.preview;
    $("#cancel_on_escape").checked = values.cancel_on_escape !== false;
    $("#save_history").checked = values.save_history !== false;
    $("#polish").checked = !!values.polish;
    $("#polish_prompt").value = values.polish_prompt || "";
    $("#prefer_wasapi").checked = !!values.prefer_wasapi;
    $("#profile").value = values.profile || "normal";
    $("#autostart").checked = !!meta.autostart;

    renderHotkeyChips(values.hotkey);
    updateEngineHint();
    updateSourceUi();
    renderDevices();
    renderRules();
    renderHomeStats();
    updateCoreState(meta.core_running);
    checkPaths();
    markDirty(false);
  }

  function renderHotkeyChips(spec) {
    const box = $("#hero-hotkey");
    const parts = String(spec || "").split("+").filter(Boolean);
    if (!parts.length) {
      box.innerHTML = "";
      return;
    }
    box.innerHTML = parts
      .map(
        (part, index) =>
          '<span class="key">' +
          escapeHtml(prettyKey(part)) +
          "</span>" +
          (index < parts.length - 1 ? '<span class="plus">+</span>' : "")
      )
      .join("");
  }

  // ── dictation history ──────────────────────────────────────
  function renderHistory() {
    const list = $("#history-list");
    if (!list) return;
    const entries = state.history || [];
    if (!entries.length) {
      list.innerHTML =
        '<p class="dictation-empty">هنوز دیکته‌ای ثبت نشده است. اولین بار که متن تایپ شد، اینجا می‌آید.</p>';
      return;
    }
    list.innerHTML = entries
      .map(
        (entry) =>
          '<article class="dictation-item">' +
          '<div class="dictation-meta">' +
          '<span class="dictation-when">' +
          escapeHtml(formatWhen(entry.ts)) +
          "</span>" +
          '<span class="dictation-actions">' +
          '<button type="button" class="link-btn" data-history-copy="' +
          escapeAttr(entry.id) +
          '">کپی</button>' +
          '<button type="button" class="link-btn danger" data-history-delete="' +
          escapeAttr(entry.id) +
          '">حذف</button>' +
          "</span>" +
          "</div>" +
          '<p class="dictation-text" dir="auto">' +
          escapeHtml(entry.text) +
          "</p>" +
          "</article>"
      )
      .join("");
  }

  async function loadHistory() {
    try {
      const data = await api("/api/history");
      state.history = data.entries || [];
    } catch (error) {
      state.history = [];
    }
    renderHistory();
  }

  async function copyHistoryEntry(id) {
    const entry = (state.history || []).find((item) => item.id === id);
    if (!entry) return;
    try {
      await navigator.clipboard.writeText(entry.text);
      toast("متن در کلیپ‌بورد کپی شد.", "success");
    } catch (error) {
      toast("کپی نشد: " + error.message, "error");
    }
  }

  async function deleteHistoryEntry(id) {
    try {
      await api("/api/history/delete", { body: { id: id } });
      state.history = (state.history || []).filter((item) => item.id !== id);
      renderHistory();
    } catch (error) {
      toast("حذف نشد: " + error.message, "error");
    }
  }

  async function clearHistory() {
    const entries = state.history || [];
    if (!entries.length) return;
    try {
      await api("/api/history/clear", { body: {} });
      state.history = [];
      renderHistory();
      toast("تاریخچه پاک شد.", "success");
    } catch (error) {
      toast("پاک نشد: " + error.message, "error");
    }
  }

  function renderHomeStats() {
    if (!state.values) return;
    const values = state.values;
    const meta = state.meta || {};
    const engineOk =
      values.backend === "shenava"
        ? !!(meta.shenava && meta.shenava.ok)
        : values.backend === "tinyasr"
        ? !!(meta.tinyasr && meta.tinyasr.ok)
        : true;

    const stats = [
      {
        icon: "mic",
        label: "هات‌کی",
        value: prettyHotkey(values.hotkey),
        note: MODES[values.hotkey_mode] || "نگه‌داشتن",
      },
      {
        icon: "chip",
        label: "موتور تشخیص",
        value: BACKENDS[values.backend] || values.backend,
        note: engineOk ? "مدل آماده است" : "مدل پیدا نشد",
        noteClass: engineOk ? "ok" : "warn",
      },
      {
        icon: "speaker",
        label: "منبع صدا",
        value: SOURCES[values.capture_source] || values.capture_source,
        note: PROFILES[values.profile] || values.profile,
      },
      {
        icon: "core",
        label: "هستهٔ محلی",
        value: meta.core_running ? "فعال" : "خاموش",
        note: meta.core_running ? "آمادهٔ دیکته" : "با اجرای typi3t روشن می‌شود",
        noteClass: meta.core_running ? "ok" : "warn",
      },
    ];

    $("#home-stats").innerHTML = stats
      .map(
        (stat) =>
          '<article class="card stat">' +
          '<div class="stat-top">' +
          ICONS[stat.icon] +
          "<span>" +
          escapeHtml(stat.label) +
          "</span></div>" +
          '<div class="stat-value" dir="auto">' +
          escapeHtml(stat.value) +
          "</div>" +
          '<div class="stat-note ' +
          (stat.noteClass || "") +
          '">' +
          escapeHtml(stat.note) +
          "</div></article>"
      )
      .join("");
  }

  function updateCoreState(running) {
    const box = $("#core-state");
    box.classList.toggle("ok", !!running);
    box.classList.toggle("off", !running);
    $("#core-state-text").textContent = running ? "هسته فعال است" : "هسته خاموش است";
  }

  function updateEngineHint() {
    const backend = radioValue("backend");
    const hints = {
      shenava:
        "Shenava موتور پیش‌فرض فارسی است؛ مدل ۴۳۸ مگابایتی همراه برنامه نصب می‌شود.",
      tinyasr:
        "tinyasr سبک‌تر و سریع‌تر است، اما مجوز GPL-3.0 دارد و در بستهٔ نصب نیست.",
      fake: "backend آزمایشی برای بررسی رابط؛ هیچ تشخیص واقعی انجام نمی‌شود.",
    };
    $("#engine-hint").textContent = hints[backend] || "";
  }

  function updateSourceUi() {
    const system = radioValue("capture_source") === "system";
    $("#device").disabled = system;
    $("#devices-refresh").disabled = system;
    $("#source-hint").textContent = system
      ? "صدای بلندگوها ضبط می‌شود (WASAPI loopback)؛ مناسب کلاس و جلسهٔ آنلاین."
      : "صدای میکروفن ضبط می‌شود؛ دستگاه را از فهرست زیر انتخاب کن.";
  }

  // ── devices ────────────────────────────────────────────────
  function renderDevices() {
    const select = $("#device");
    if (!select) return;
    const values = state.values || {};
    const wantedKey = values.device_key || "";
    const wantedIndex = values.device;

    const options = ['<option value="">خودکار (پیش‌فرض ویندوز)</option>'];
    if (state.deviceError) {
      options.push(
        '<option value="" disabled>(' +
          escapeHtml(state.deviceError) +
          ")</option>"
      );
    }
    state.devices.forEach((device) => {
      const marker =
        device.index === state.deviceDefault ? " — پیش‌فرض" : "";
      options.push(
        '<option value="' +
          device.index +
          '" data-key="' +
          escapeAttr(device.key) +
          '">[' +
          device.index +
          "] " +
          escapeHtml(device.name || "?") +
          marker +
          " (" +
          escapeHtml(device.host_api || "?") +
          ")</option>"
      );
    });
    select.innerHTML = options.join("");

    let selected = "";
    if (wantedKey) {
      const match = state.devices.find((device) => device.key === wantedKey);
      if (match) selected = String(match.index);
    }
    if (!selected && wantedIndex !== null && wantedIndex !== undefined && wantedIndex !== "") {
      selected = String(wantedIndex);
    }
    select.value = selected;
  }

  function selectedDeviceKey() {
    const select = $("#device");
    if (!select || !select.value) return "";
    const option = select.selectedOptions[0];
    return option ? option.dataset.key || "" : "";
  }

  async function loadDevices() {
    try {
      const data = await api("/api/devices");
      state.devices = data.devices || [];
      state.deviceDefault = data.default == null ? null : data.default;
      state.deviceError = data.ok ? "" : data.error || "دستگاه‌ها خوانده نشدند";
    } catch (error) {
      state.devices = [];
      state.deviceError = error.message;
    }
    renderDevices();
  }

  async function probeSource() {
    const source = radioValue("capture_source") || "microphone";
    const body = { source: source };
    if (source === "microphone") {
      const value = $("#device").value;
      body.device = value === "" ? null : Number(value);
    }
    const meter = $("#probe-meter");
    meter.className = "meter";
    meter.firstElementChild.style.width = "10%";
    setStatus(
      "#probe-status",
      source === "system"
        ? "در حال تست صدای سیستم… یک صدا پخش کن."
        : "در حال تست میکروفن… یک لحظه صحبت کن."
    );
    try {
      const result = await api("/api/probe", { body: body });
      const level = Number(result.level || 0);
      meter.firstElementChild.style.width =
        Math.max(4, Math.min(100, Math.round(level * 100))) + "%";
      meter.classList.add(result.good ? "good" : "bad");
      setStatus(
        "#probe-status",
        result.label +
          ": اوج صدا " +
          level.toFixed(3) +
          " — " +
          (result.good ? "خوب" : "کم بود؛ دستگاه یا پخش صدا را بررسی کن."),
        result.good ? "ok" : "warn"
      );
    } catch (error) {
      meter.classList.add("bad");
      setStatus("#probe-status", "تست نشد: " + error.message, "bad");
    }
  }

  // ── model checks ───────────────────────────────────────────
  function scheduleCheck() {
    clearTimeout(checkTimer);
    checkTimer = setTimeout(checkPaths, 450);
  }

  async function checkPaths() {
    const model = $("#model_dir").value.trim();
    const tiny = $("#tinyasr_dir").value.trim();
    try {
      const result = await api("/api/check", {
        body: { model_dir: model, tinyasr_dir: tiny },
      });
      setStatus(
        "#model-status",
        result.shenava_ok
          ? "مدل Shenava سالم است (model.onnx + tokens.txt)."
          : "model.onnx یا tokens.txt پیدا نشد.",
        result.shenava_ok ? "ok" : "bad"
      );
      setStatus(
        "#tinyasr-status",
        result.tinyasr_ok
          ? "فایل‌های tinyasr کامل هستند."
          : "tinyasr.dll، en-fa.tzf یا silero_vad.onnx پیدا نشد.",
        result.tinyasr_ok ? "ok" : "bad"
      );
    } catch (error) {
      setStatus("#model-status", "بررسی ممکن نشد: " + error.message, "bad");
    }
  }

  // ── models page ────────────────────────────────────────────
  let modelPollTimer = null;

  async function refreshModels(silent) {
    try {
      const data = await api("/api/models");
      const previous = (state.models && state.models.updates) || {};
      state.models = data;
      state.models.updates = previous;
      renderModels(data);
      if (!silent) maybePollModelJob(data.job);
    } catch (error) {
      $("#model-cards").innerHTML =
        '<div class="card"><p class="hint">مدل‌ها خوانده نشدند: ' +
        escapeHtml(error.message) +
        "</p></div>";
    }
  }

  function modelCardInfo(key) {
    const info = (state.models && state.models[key]) || {};
    const meta = (state.models && state.models.meta && state.models.meta[key]) || {};
    const update = (state.models && state.models.updates && state.models.updates[key]) || null;
    return { info: info, meta: meta, update: update };
  }

  function renderModels(data) {
    const cards = [
      {
        key: "shenava",
        title: "Shenava",
        role: "موتور پیش‌فرض فارسی",
        hint: "model.onnx + tokens.txt",
        info: data.shenava,
      },
      {
        key: "tinyasr",
        title: "tinyasr",
        role: "اختیاری · fa/en · GPL-3.0",
        hint: "tinyasr.dll + en-fa.tzf + silero_vad.onnx",
        info: data.tinyasr,
      },
      {
        key: "diarization",
        title: "دیاریزیشن",
        role: "pyannote + CAM++",
        hint: "segmentation.onnx + embedding.onnx",
        info: data.diarization,
      },
    ];
    const job = data.job || {};
    $("#model-cards").innerHTML = cards
      .map((card) => {
        const info = card.info || {};
        const update = (data.updates && data.updates[card.key]) || null;
        let badge = '<span class="badge idle">نصب نشده</span>';
        if (info.ok) badge = '<span class="badge ok">آماده</span>';
        else if (info.exists) badge = '<span class="badge bad">ناقص</span>';
        let updateLine = "";
        if (update) {
          if (update.error) {
            updateLine =
              '<div class="model-update bad">بررسی بروزرسانی نشد: ' +
              escapeHtml(update.error) +
              "</div>";
          } else if (update.update_available) {
            updateLine =
              '<div class="model-update warn">بروزرسانی موجود است' +
              (update.remote_bytes ? " · " + formatBytes(update.remote_bytes) : "") +
              "</div>";
          } else {
            updateLine = '<div class="model-update ok">به‌روز است</div>';
          }
        }
        const busy = job.state === "running" && job.kind === card.key;
        const label = info.ok ? "بروزرسانی" : "نصب/دانلود";
        const meta = (data.meta && data.meta[card.key]) || {};
        const license =
          meta.license && card.key !== "shenava"
            ? '<div class="model-license">' + escapeHtml(meta.license) + "</div>"
            : "";
        return (
          '<article class="card model-card">' +
          '<div class="model-head"><div>' +
          '<div class="model-name">' +
          escapeHtml(card.title) +
          "</div>" +
          '<div class="model-role">' +
          escapeHtml(card.role) +
          "</div></div>" +
          badge +
          "</div>" +
          '<div class="model-path">' +
          escapeHtml(info.path || "—") +
          "</div>" +
          '<div class="model-meta"><span>' +
          (info.bytes ? formatBytes(info.bytes) : "—") +
          "</span><span>" +
          escapeHtml(card.hint) +
          "</span></div>" +
          license +
          updateLine +
          '<div class="model-actions">' +
          '<button type="button" class="btn primary small" data-model-install="' +
          card.key +
          '"' +
          (busy ? " disabled" : "") +
          ">" +
          (busy ? "در حال دانلود…" : label) +
          "</button>" +
          '<button type="button" class="btn ghost small" data-open-folder="' +
          card.key +
          '">باز کردن پوشه</button>' +
          "</div></article>"
        );
      })
      .join("");
  }

  async function checkModelUpdates() {
    const button = $("#models-check");
    button.disabled = true;
    button.textContent = "در حال بررسی…";
    try {
      const data = await api("/api/models/check", { body: {} });
      if (state.models) {
        state.models.updates = data.updates || {};
        renderModels(state.models);
      }
      const updates = Object.values(data.updates || {}).filter(
        (item) => item && item.update_available
      );
      toast(
        updates.length
          ? faNumber(updates.length) + " مدل بروزرسانی دارد."
          : "همهٔ مدل‌ها به‌روز هستند.",
        updates.length ? "warn" : "success"
      );
    } catch (error) {
      toast("بررسی بروزرسانی ناموفق: " + error.message, "error", 9000);
    } finally {
      button.disabled = false;
      button.textContent = "بررسی بروزرسانی";
    }
  }

  async function installModel(kind) {
    if (kind === "tinyasr") {
      const ok = confirm(
        "tinyasr تحت مجوز GPL-3.0 است و در بستهٔ نصب نیست.\n" +
          "با دانلود، خودت مسئول رعایت شرایط مجوز و توزیع آن هستی. ادامه بدهم؟"
      );
      if (!ok) return;
    } else if (kind === "shenava") {
      const info = state.models && state.models.shenava;
      if (info && info.ok && !confirm("مدل Shenava دوباره دانلود و جایگزین شود؟")) return;
      if (info && !info.ok) {
        const ok = confirm(
          "مدل Shenava (حدود ۴۳۸ مگابایت) دانلود می‌شود. ادامه بدهم؟"
        );
        if (!ok) return;
      }
    }
    try {
      const data = await api("/api/models/install", { body: { kind: kind } });
      showModelProgress(data.job || {});
      startModelPolling();
      toast("دانلود شروع شد؛ صفحه را نبند.", "info", 6000);
    } catch (error) {
      toast("دانلود شروع نشد: " + error.message, "error", 9000);
    }
  }

  function showModelProgress(job) {
    const box = $("#model-progress");
    if (!box) return;
    const running = job.state === "running" || job.state === "starting";
    box.hidden = !running && job.state !== "error";
    const text = $("#model-progress-text");
    const fill = $("#model-progress-fill");
    if (job.state === "error") {
      text.textContent = "دانلود ناموفق: " + (job.error || "خطای نامشخص");
    } else if (running) {
      const name = job.file || job.kind || "";
      text.textContent =
        "در حال دریافت " +
        name +
        (job.files ? " (" + faNumber(job.index) + "/" + faNumber(job.files) + ")" : "") +
        " · " +
        faNumber(job.percent || 0) +
        "٪";
    } else if (job.state === "done") {
      text.textContent = job.message || "نصب کامل شد.";
    }
    fill.style.width = Math.max(0, Math.min(100, Number(job.percent) || 0)) + "%";
    fill.classList.toggle("bad", job.state === "error");
  }

  function maybePollModelJob(job) {
    if (job && (job.state === "running" || job.state === "starting")) {
      showModelProgress(job);
      startModelPolling();
    }
  }

  function startModelPolling() {
    if (modelPollTimer) return;
    modelPollTimer = setInterval(async () => {
      try {
        const data = await api("/api/models/job");
        const job = data.job || {};
        showModelProgress(job);
        if (job.state !== "running" && job.state !== "starting") {
          clearInterval(modelPollTimer);
          modelPollTimer = null;
          if (job.state === "done") {
            toast(job.message || "نصب مدل کامل شد.", "success");
          } else if (job.state === "error") {
            toast("دانلود ناموفق: " + (job.error || "خطا"), "error", 10000);
          }
          refreshModels(true);
        }
      } catch (error) {
        clearInterval(modelPollTimer);
        modelPollTimer = null;
      }
    }, 900);
  }

  async function openFolder(key) {
    try {
      await api("/api/open-folder", { body: { key: key } });
    } catch (error) {
      toast("پوشه باز نشد: " + error.message, "error");
    }
  }

  // ── rules ──────────────────────────────────────────────────
  function renderRules() {
    const entries = Object.entries(state.replacements || {});
    const box = $("#rules");
    if (!entries.length) {
      box.innerHTML =
        '<div class="empty">هنوز قاعده‌ای ثبت نشده است. اولین اسم یا اصطلاح را اضافه کن.</div>';
      return;
    }
    box.innerHTML = entries
      .map(
        ([heard, fixed]) =>
          '<div class="rule-row">' +
          '<span class="rule-heard" title="' +
          escapeAttr(heard) +
          '">' +
          escapeHtml(heard) +
          "</span>" +
          '<span class="rule-arrow">←</span>' +
          '<span class="rule-fixed" title="' +
          escapeAttr(fixed) +
          '">' +
          escapeHtml(fixed || "—") +
          "</span>" +
          '<button type="button" class="icon-btn" title="حذف" data-rule="' +
          encodeURIComponent(heard) +
          '">×</button></div>'
      )
      .join("");
  }

  function addRule() {
    const heard = $("#rule-heard").value.trim();
    const fixed = $("#rule-fixed").value.trim();
    if (!heard) {
      toast("عبارت شنیده‌شده خالی است.", "warn");
      $("#rule-heard").focus();
      return;
    }
    state.replacements[heard] = fixed;
    $("#rule-heard").value = "";
    $("#rule-fixed").value = "";
    $("#rule-heard").focus();
    renderRules();
    markDirty(true);
  }

  // ── hotkey capture ─────────────────────────────────────────
  function startHotkeyCapture() {
    state.hotkeyCapture = true;
    $("#hotkey").classList.add("capturing");
    const button = $("#hotkey-capture");
    button.textContent = "کلیدها را بزن…";
    button.classList.add("primary");
  }

  function stopHotkeyCapture() {
    state.hotkeyCapture = false;
    $("#hotkey").classList.remove("capturing");
    const button = $("#hotkey-capture");
    button.textContent = "ضبط کلید";
    button.classList.remove("primary");
  }

  function normalizeKey(raw) {
    const key = String(raw || "").toLowerCase();
    if (["control", "ctrl", "alt", "altgraph", "shift", "meta", "os", "win"].includes(key)) {
      return undefined; // modifier only: keep waiting
    }
    const names = {
      " ": "space",
      spacebar: "space",
      esc: "escape",
      escape: "escape",
      return: "enter",
      enter: "enter",
      tab: "tab",
      backspace: "backspace",
      insert: "insert",
      delete: "delete",
      del: "delete",
      home: "home",
      end: "end",
      pageup: "pageup",
      pagedown: "pagedown",
      arrowup: "up",
      arrowdown: "down",
      arrowleft: "left",
      arrowright: "right",
    };
    if (names[key]) return names[key];
    if (/^f([1-9]|1[0-9]|2[0-4])$/.test(key)) return key;
    if (/^[a-z]$/.test(key)) return key;
    if (/^[0-9]$/.test(key)) return key;
    return null; // unsupported by the backend parser
  }

  // ── save / close ───────────────────────────────────────────
  function readForm() {
    return {
      backend: radioValue("backend"),
      model_dir: $("#model_dir").value.trim(),
      tinyasr_dir: $("#tinyasr_dir").value.trim(),
      tinyasr_beam: Number($("#tinyasr_beam").value || 4),
      tinyasr_langs: $("#tinyasr_langs").value.trim() || "fa",
      hotkey: $("#hotkey").value.trim(),
      hotkey_mode: radioValue("hotkey_mode"),
      language: $("#language").value.trim() || "fa",
      inject_method: $("#inject_method").value,
      overlay_style: $("#overlay_style").value,
      streaming: $("#streaming").checked,
      preview: $("#preview").checked,
      cancel_on_escape: $("#cancel_on_escape").checked,
      save_history: $("#save_history").checked,
      polish: $("#polish").checked,
      polish_prompt: $("#polish_prompt").value.trim(),
      capture_source: radioValue("capture_source") || "microphone",
      device: $("#device").value === "" ? null : Number($("#device").value),
      device_key: selectedDeviceKey(),
      prefer_wasapi: $("#prefer_wasapi").checked,
      profile: $("#profile").value,
      replacements: Object.assign({}, state.replacements),
      autostart: $("#autostart").checked,
    };
  }

  async function saveSettings() {
    if (!state.values) return;
    const payload = readForm();
    setBusy(true);
    try {
      const result = await api("/api/config", { body: payload });
      applyConfig(result);
      if (result.meta) renderModelsFromMeta(result.meta);
      toast(result.message || "ذخیره شد.", "success");
      (result.warnings || []).forEach((warning) => toast(warning, "warn", 7000));
    } catch (error) {
      toast("ذخیره نشد: " + error.message, "error", 9000);
    } finally {
      setBusy(false);
    }
  }

  function renderModelsFromMeta(meta) {
    if (!state.models) return;
    state.models.shenava = meta.shenava;
    state.models.tinyasr = meta.tinyasr;
    renderModels(state.models);
  }

  async function browseField(name) {
    const input = document.querySelector('[name="' + name + '"]');
    if (!input) return;
    setBusy(true);
    try {
      toast("پنجرهٔ انتخاب پوشه باز شد؛ اگر دیده نشد Alt+Tab بزن.", "info", 3500);
      const result = await api("/api/browse", {
        body: { initial: input.value.trim() },
      });
      if (result.path) {
        input.value = result.path;
        markDirty(true);
        scheduleCheck();
      }
    } catch (error) {
      toast("انتخاب پوشه ممکن نشد: " + error.message, "error");
    } finally {
      setBusy(false);
    }
  }

  async function closeShell() {
    setBusy(true);
    $("#save-state").textContent = "در حال بستن…";
    try {
      await api("/api/quit", { body: {} });
    } catch (error) {
      /* the server may drop the socket while closing */
    }
    setTimeout(() => window.close(), 250);
  }

  // ── studio ─────────────────────────────────────────────────
  const STUDIO_EXTENSIONS = [
    "wav", "mp3", "m4a", "ogg", "flac", "aac", "wma", "opus",
    "mp4", "mkv", "mov", "webm", "avi", "m4v", "ts",
    "srt", "vtt",
  ];
  const STUDIO_STATUS = {
    uploaded: "آپلود شد",
    running: "در حال کار",
    done: "آماده",
    error: "خطا",
    cancelled: "لغو شد",
  };
  const STUDIO_STAGE_LABELS = {
    convert: "در حال تبدیل فایل…",
    transcribe: "در حال رونویسی…",
    translate: "در حال ترجمه…",
    tts: "در حال ساخت صدا…",
    mix: "در حال میکس صدا…",
    export: "در حال ساخت خروجی…",
  };

  function formatClock(seconds) {
    const total = Math.max(0, Math.round(Number(seconds) || 0));
    const hours = Math.floor(total / 3600);
    const minutes = Math.floor((total % 3600) / 60);
    const secs = total % 60;
    const mm = String(minutes).padStart(2, "0");
    const ss = String(secs).padStart(2, "0");
    return hours ? hours + ":" + mm + ":" + ss : mm + ":" + ss;
  }

  function formatWhen(timestamp) {
    try {
      return new Intl.DateTimeFormat("fa-IR", {
        dateStyle: "short",
        timeStyle: "short",
      }).format(new Date(Number(timestamp) * 1000));
    } catch (error) {
      return "";
    }
  }

  function faNumber(value) {
    return new Intl.NumberFormat("fa-IR").format(Number(value) || 0);
  }

  function autoGrow(textarea) {
    textarea.style.height = "auto";
    textarea.style.height = textarea.scrollHeight + 2 + "px";
  }

  function studioText() {
    return $$("#studio-segments .seg-text")
      .map((node) => node.value.trim())
      .filter(Boolean)
      .join("\n");
  }

  function studioTranslationText() {
    return $$("#studio-translations .seg-translation")
      .map((node) => node.value.trim())
      .filter(Boolean)
      .join("\n");
  }

  function updateStudioCount() {
    const text = $$("#studio-segments .seg-text")
      .map((node) => node.value.trim())
      .join(" ");
    const words = text.trim() ? text.trim().split(/\s+/).length : 0;
    const count = $("#studio-count");
    if (count) {
      count.textContent =
        faNumber($$("#studio-segments .segment").length) +
        " قطعه · " +
        faNumber(words) +
        " واژه";
    }
  }

  function studioTab(name) {
    state.studio.tab = name;
    $$(".studio-tab").forEach((node) => {
      node.classList.toggle("active", node.dataset.studioTab === name);
    });
    ["text", "translation", "dubbing", "outputs"].forEach((key) => {
      const pane = $("#studio-pane-" + key);
      if (pane) pane.hidden = key !== name;
    });
    if (name === "translation") ensureStudioTargets();
    if (name === "dubbing") {
      loadStudioVoices();
      renderStudioSpeakers(state.studio.job);
    }
  }

  function studioMedia() {
    const video = $("#studio-video");
    if (video && !video.hidden) return video;
    return $("#studio-audio");
  }

  function studioSeek(seconds) {
    const media = studioMedia();
    if (!media) return;
    const target = Math.max(0, Number(seconds) - 0.05 || 0);
    try {
      media.currentTime = target;
    } catch (error) {
      /* metadata may not be ready yet */
    }
    media.play().catch(() => {});
  }

  function studioStageIcon(stage) {
    return STUDIO_STAGE_LABELS[stage] || "در حال کار…";
  }

  function studioShowRun(running, job) {
    $("#studio-run").hidden = !running;
    if (running) $("#studio-options").hidden = true;
    const progress = $("#studio-run-progress");
    const bar = $("#studio-run-bar");
    if (!progress || !bar) return;
    if (running) {
      const percent = Math.max(0, Math.min(100, Number(job && job.progress) || 0));
      const label = studioStageIcon(job && job.stage);
      $("#studio-run-text").textContent =
        label + ((job && job.message) ? " " + job.message : "");
      progress.classList.toggle("indeterminate", percent <= 0);
      bar.style.width = percent > 0 ? percent + "%" : "38%";
    } else {
      progress.classList.remove("indeterminate");
      bar.style.width = "0";
    }
  }

  function studioUseJob(job) {
    const previous = state.studio.job;
    state.studio.job = job;
    $("#studio-drop").hidden = true;
    $("#studio-upload").hidden = false;
    $("#studio-file-name").textContent = job.name || "—";
    $("#studio-file-duration").textContent = job.duration
      ? formatClock(job.duration)
      : "";
    $("#studio-progress-bar").style.width = "100%";
    setStatus(
      "#studio-upload-status",
      job.duration
        ? "فایل آماده است · " + formatClock(job.duration) +
          (job.kind === "video" ? " · ویدئو" : job.kind === "subtitle" ? " · زیرنویس" : "")
        : "فایل آماده است.",
      "ok"
    );
    const glossaryBox = $("#studio-glossary");
    if (glossaryBox && (!previous || previous.id !== job.id) && document.activeElement !== glossaryBox) {
      glossaryBox.value = job.glossary || "";
    }

    const running = job.status === "running";
    const segments = job.segments || [];
    const hasSegments = segments.length > 0;
    studioShowRun(running, job);
    $("#studio-options").hidden = running || hasSegments;
    $("#studio-editor").hidden = !hasSegments;
    if (running) {
      state.studio.running = true;
      if (job.stage) state.studio.stage = job.stage;
      updateStudioStageProgress(job);
      setStatus("#studio-status", "", "");
      if (!previous || previous.id !== job.id || !hasSegments) {
        if (hasSegments) renderStudioEditor(job);
      } else {
        updateStudioHeader(job);
      }
    } else {
      state.studio.running = false;
      hideStudioStageProgress();
      if (hasSegments) renderStudioEditor(job);
      const stage = state.studio.stage;
      if (stage === "translate") {
        setStatus(
          "#studio-translate-status",
          job.status === "done"
            ? "ترجمه کامل شد."
            : job.error || (job.status === "cancelled" ? "لغو شد." : ""),
          job.status === "done" ? "ok" : job.status === "error" ? "bad" : "warn"
        );
      } else if (stage === "tts" || stage === "mix" || stage === "export") {
        setStatus(
          "#studio-dub-status",
          job.status === "done"
            ? "دوبله آماده است."
            : job.error || (job.status === "cancelled" ? "لغو شد." : ""),
          job.status === "done" ? "ok" : job.status === "error" ? "bad" : "warn"
        );
      }
      if (!hasSegments) {
        setStatus(
          "#studio-status",
          job.error ||
            (job.status === "cancelled" ? "لغو شد." : ""),
          job.status === "error" ? "bad" : job.status === "cancelled" ? "warn" : ""
        );
      } else {
        setStatus("#studio-status", "", "");
      }
    }
    renderStudioHistory();
  }

  function updateStudioStageProgress(job) {
    const stage = job.stage || "";
    const percent = Math.max(0, Math.min(100, Number(job.progress) || 0));
    const message = job.message || studioStageIcon(stage);
    const translate = $("#studio-translate-progress");
    const translateBar = $("#studio-translate-bar");
    const dub = $("#studio-dub-progress");
    const dubBar = $("#studio-dub-bar");
    if (stage === "translate") {
      if (translate) translate.hidden = false;
      if (translateBar) translateBar.style.width = percent + "%";
      setStatus("#studio-translate-status", message, "");
      if (dub) dub.hidden = true;
    } else if (stage === "tts" || stage === "mix" || stage === "export") {
      if (dub) dub.hidden = false;
      if (dubBar) dubBar.style.width = percent + "%";
      setStatus("#studio-dub-status", message, "");
      if (translate) translate.hidden = true;
    }
  }

  function hideStudioStageProgress() {
    const translate = $("#studio-translate-progress");
    const dub = $("#studio-dub-progress");
    if (translate) translate.hidden = true;
    if (dub) dub.hidden = true;
  }

  function updateStudioHeader(job) {
    const meta = [formatClock(job.duration)];
    const segments = job.segments || [];
    meta.push(faNumber(segments.length) + " قطعه");
    if (job.kind === "video") meta.push("ویدئو");
    if (job.diarize) meta.push("تفکیک گوینده");
    const translated = segments.filter(
      (segment) => String(segment.translation || "").trim()
    ).length;
    if (translated) meta.push("ترجمه " + faNumber(translated));
    if (job.dub && job.dub.ready) meta.push("دوبله آماده");
    $("#studio-editor-name").textContent = job.name || "—";
    $("#studio-editor-meta").textContent = meta.join(" · ");
  }

  function studioReset(keepHistory) {
    stopStudioPoll();
    state.studio.job = null;
    state.studio.running = false;
    state.studio.uploading = false;
    state.studio.plain = false;
    state.studio.stage = "";
    state.studio.speakerVoices = {};
    state.studio.lastExport = null;
    ["#studio-audio", "#studio-video", "#studio-dub-audio", "#studio-dub-video"].forEach(
      (selector) => {
        const media = $(selector);
        if (!media) return;
        media.pause();
        media.removeAttribute("src");
        try {
          media.load();
        } catch (error) {
          /* nothing to reset */
        }
      }
    );
    $("#studio-drop").hidden = false;
    $("#studio-upload").hidden = true;
    $("#studio-options").hidden = true;
    $("#studio-run").hidden = true;
    $("#studio-editor").hidden = true;
    $("#studio-file").value = "";
    $("#studio-progress").classList.remove("indeterminate");
    $("#studio-progress-bar").style.width = "0";
    $("#studio-editor-name").textContent = "—";
    $("#studio-editor-meta").textContent = "";
    const list = $("#studio-export-list");
    if (list) list.innerHTML = "";
    const open = $("#studio-export-open");
    if (open) open.hidden = true;
    setStatus("#studio-upload-status", "", "");
    setStatus("#studio-status", "", "");
    setStatus("#studio-save-status", "", "");
    setStatus("#studio-export-status", "", "");
    setStatus("#studio-translate-status", "", "");
    setStatus("#studio-dub-status", "", "");
    hideStudioStageProgress();
    studioTab("text");
    if (!keepHistory) renderStudioHistory();
  }

  function studioUpload(file) {
    if (!file) return;
    if (state.studio.uploading) return;
    const extension = (String(file.name).split(".").pop() || "").toLowerCase();
    if (STUDIO_EXTENSIONS.indexOf(extension) < 0) {
      toast("این پسوند پشتیبانی نمی‌شود؛ صوت، ویدئو یا زیرنویس (SRT/VTT) بده.", "warn");
      return;
    }
    if (file.size > 2 * 1024 * 1024 * 1024) {
      toast("حجم فایل بیشتر از ۲ گیگابایت است.", "warn");
      return;
    }
    studioReset(true);
    state.studio.uploading = true;
    $("#studio-drop").hidden = true;
    $("#studio-upload").hidden = false;
    $("#studio-file-name").textContent = file.name;
    $("#studio-file-duration").textContent = "";
    setStatus("#studio-upload-status", "در حال آپلود…", "");
    $("#studio-progress").classList.remove("indeterminate");
    $("#studio-progress-bar").style.width = "2%";

    const request = new XMLHttpRequest();
    request.open(
      "POST",
      "/api/studio/upload?name=" + encodeURIComponent(file.name)
    );
    request.setRequestHeader("Content-Type", "application/octet-stream");
    request.upload.onprogress = (event) => {
      if (!event.lengthComputable || !event.total) return;
      const percent = Math.max(2, Math.round((event.loaded / event.total) * 100));
      $("#studio-progress-bar").style.width = percent + "%";
      setStatus(
        "#studio-upload-status",
        "در حال آپلود… " + faNumber(percent) + "٪",
        ""
      );
    };
    request.onerror = () => {
      state.studio.uploading = false;
      setStatus("#studio-upload-status", "آپلود ناموفق بود؛ دوباره تلاش کن.", "bad");
      $("#studio-progress").classList.add("indeterminate");
    };
    request.onload = () => {
      state.studio.uploading = false;
      let data = {};
      try {
        data = JSON.parse(request.responseText || "{}");
      } catch (error) {
        data = {};
      }
      if (request.status !== 200 || !data.ok) {
        setStatus(
          "#studio-upload-status",
          "آپلود نشد: " + (data.error || "HTTP " + request.status),
          "bad"
        );
        $("#studio-progress").classList.add("indeterminate");
        return;
      }
      studioUseJob(data.job);
      loadStudioHistory();
      loadStudioTools();
      $("#studio-start").focus();
    };
    request.send(file);
  }

  async function startStudioJob() {
    const job = state.studio.job;
    if (!job) return;
    const diarize = $("#studio-diarize").checked;
    setBusy(true);
    try {
      const data = await api("/api/studio/transcribe", {
        body: {
          id: job.id,
          diarize: diarize,
          speakers: diarize ? Number($("#studio-speakers").value) : -1,
        },
      });
      state.studio.stage = "transcribe";
      studioUseJob(data.job);
      studioTab("text");
      studioPoll();
      loadStudioHistory();
    } catch (error) {
      setStatus("#studio-status", "شروع نشد: " + error.message, "bad");
    } finally {
      setBusy(false);
    }
  }

  function stopStudioPoll() {
    if (state.studio.pollTimer) {
      clearTimeout(state.studio.pollTimer);
      state.studio.pollTimer = null;
    }
  }

  function studioPoll() {
    stopStudioPoll();
    const job = state.studio.job;
    if (!job) return;
    const identifier = job.id;
    state.studio.running = true;

    const tick = async () => {
      if (!state.studio.job || state.studio.job.id !== identifier) return;
      let latest;
      try {
        latest = (await api("/api/studio/job?id=" + encodeURIComponent(identifier))).job;
      } catch (error) {
        state.studio.pollTimer = setTimeout(tick, 1800);
        return;
      }
      if (!state.studio.job || state.studio.job.id !== identifier) return;
      if (latest.status === "running" && latest.stage) {
        state.studio.stage = latest.stage;
      }
      const stage = state.studio.stage;
      studioUseJob(latest);
      if (latest.status === "running") {
        state.studio.pollTimer = setTimeout(tick, 900);
        return;
      }
      state.studio.running = false;
      loadStudioHistory();
      if (latest.status === "done") {
        if (stage === "translate") {
          studioTab("translation");
          toast("ترجمهٔ استودیو آماده شد؛ می‌توانی ویرایش کنی.", "success", 6000);
        } else if (stage === "tts" || stage === "mix" || stage === "export") {
          studioTab("dubbing");
          toast("دوبله آماده شد.", "success", 6000);
        } else {
          studioTab("text");
          toast("رونویسی آماده شد؛ متن را ویرایش و ذخیره کن.", "success", 6000);
        }
      } else if (latest.status === "cancelled") {
        toast("کار لغو شد.", "warn");
      } else {
        toast("ناموفق: " + (latest.error || "خطای نامشخص"), "error", 9000);
      }
    };
    state.studio.pollTimer = setTimeout(tick, 500);
  }

  async function cancelStudioJob() {
    const job = state.studio.job;
    if (!job || !state.studio.running) return;
    try {
      await api("/api/studio/cancel", { body: { id: job.id } });
      toast("درخواست لغو فرستاده شد…", "info");
    } catch (error) {
      toast("لغو نشد: " + error.message, "error");
    }
  }

  let studioQualityTimer = null;
  const STUDIO_QUALITY_LABELS = {
    too_long: "خط بلند",
    cps_high: "خوانش سریع",
    too_short: "کوتاه",
    too_long_duration: "زمان بلند",
    overlap: "هم‌پوشانی",
    bad_timing: "زمان نامعتبر",
  };

  function studioQualityLabel(report) {
    const counts = (report && report.counts) || {};
    const parts = Object.keys(STUDIO_QUALITY_LABELS)
      .filter((key) => Number(counts[key] || 0) > 0)
      .map((key) => STUDIO_QUALITY_LABELS[key] + " " + faNumber(counts[key]));
    return parts.length ? "کیفیت زیرنویس: " + parts.join("، ") : "کیفیت زیرنویس: خوب";
  }

  function refreshStudioQuality() {
    const box = $("#studio-quality");
    const job = state.studio.job;
    if (!box || !job) return;
    if (studioQualityTimer) clearTimeout(studioQualityTimer);
    const segments = collectStudioSegments();
    if (!segments.length) {
      box.textContent = "";
      return;
    }
    studioQualityTimer = setTimeout(async () => {
      if (!state.studio.job || state.studio.job.id !== job.id) return;
      try {
        const data = await api("/api/studio/quality", {
          body: { id: job.id, segments: segments },
        });
        if (!data || !data.report) return;
        if (!state.studio.job || state.studio.job.id !== job.id) return;
        box.textContent = studioQualityLabel(data.report);
        box.classList.toggle("warn", data.report.ok === false);
      } catch (error) {
        box.textContent = "";
      }
    }, 450);
  }

  function renderStudioEditor(job) {
    updateStudioHeader(job);
    const audio = $("#studio-audio");
    const video = $("#studio-video");
    const isVideo = job.kind === "video" && job.has_source;
    if (video) {
      video.hidden = !isVideo;
      if (isVideo) {
        const source = "/api/studio/source?id=" + encodeURIComponent(job.id);
        if (video.getAttribute("src") !== source) video.src = source;
      } else {
        video.pause();
        video.removeAttribute("src");
        video.load();
      }
      video.ontimeupdate = () => highlightStudioSegment(video.currentTime);
    }
    if (audio) {
      audio.hidden = isVideo;
      if (!isVideo) {
        const source = "/api/studio/audio?id=" + encodeURIComponent(job.id);
        if (audio.getAttribute("src") !== source) audio.src = source;
      } else {
        audio.pause();
        audio.removeAttribute("src");
        audio.load();
      }
      audio.ontimeupdate = () => highlightStudioSegment(audio.currentTime);
    }

    const box = $("#studio-segments");
    box.innerHTML = (job.segments || [])
      .map((segment, index) => {
        const speaker = segment.speaker
          ? '<span class="speaker-chip">گوینده ' + faNumber(segment.speaker) + "</span>"
          : '<span class="speaker-chip none">—</span>';
        return (
          '<div class="segment" data-index="' +
          index +
          '">' +
          '<button type="button" class="seg-time" data-seek="' +
          segment.start +
          '">' +
          formatClock(segment.start) +
          " → " +
          formatClock(segment.end) +
          "</button>" +
          speaker +
          '<textarea class="seg-text" rows="1" dir="rtl" spellcheck="false">' +
          escapeHtml(segment.text || "") +
          "</textarea></div>"
        );
      })
      .join("");

    $$("#studio-segments .seg-text").forEach((node) => {
      autoGrow(node);
      node.addEventListener("input", () => {
        autoGrow(node);
        updateStudioCount();
        refreshStudioQuality();
      });
    });
    $("#studio-plain").hidden = !state.studio.plain;
    $("#studio-plain-text").value = studioText();
    updateStudioCount();
    renderStudioTranslations(job);
    renderStudioEngines();
    renderStudioDub(job);
    renderStudioSpeakers(job);
    renderStudioExports(job);
    refreshStudioQuality();
  }

  function renderStudioTranslations(job) {
    const box = $("#studio-translations");
    if (!box) return;
    const segments = job.segments || [];
    if (!segments.length) {
      box.innerHTML = '<div class="empty">اول متن را رونویسی کن.</div>';
      return;
    }
    box.innerHTML = segments
      .map((segment, index) => {
        const speaker = segment.speaker
          ? '<span class="speaker-chip">گوینده ' + faNumber(segment.speaker) + "</span>"
          : '<span class="speaker-chip none">—</span>';
        return (
          '<div class="segment translation-row" data-index="' +
          index +
          '">' +
          '<button type="button" class="seg-time" data-seek="' +
          segment.start +
          '">' +
          formatClock(segment.start) +
          " → " +
          formatClock(segment.end) +
          "</button>" +
          speaker +
          '<div class="translation-body">' +
          '<div class="translation-source" dir="auto">' +
          escapeHtml(segment.text || "") +
          "</div>" +
          '<textarea class="seg-text seg-translation" rows="1" dir="auto" spellcheck="false" placeholder="ترجمه نشده…">' +
          escapeHtml(segment.translation || "") +
          "</textarea></div></div>"
        );
      })
      .join("");
    $$("#studio-translations .seg-translation").forEach((node) => {
      autoGrow(node);
      node.addEventListener("input", () => {
        autoGrow(node);
        refreshStudioQuality();
      });
    });
    if (job.target) {
      ensureStudioTargets();
      const select = $("#studio-target");
      if (select && Array.from(select.options).some((item) => item.value === job.target)) {
        select.value = job.target;
      }
    }
  }

  function renderStudioEngines() {
    const select = $("#studio-tts-engine");
    if (!select) return;
    const engines = state.studio.engines || [];
    if (!engines.length) {
      if (!select.options.length) {
        select.innerHTML = '<option value="sapi">صدای ویندوز (SAPI)</option>';
      }
      renderStudioVoices();
      return;
    }
    const current = select.value || state.studio.defaultEngine || "sapi";
    select.innerHTML = engines
      .map(
        (item) =>
          '<option value="' +
          escapeAttr(item.code) +
          '">' +
          escapeHtml(item.label) +
          (item.available ? "" : " (نصب نشده)") +
          "</option>"
      )
      .join("");
    select.value = engines.some((item) => item.code === current)
      ? current
      : (engines[0] && engines[0].code) || "sapi";
    renderStudioVoices();
  }

  function currentStudioEngine() {
    const code = ($("#studio-tts-engine") || {}).value || "sapi";
    return (
      (state.studio.engines || []).find((item) => item.code === code) || null
    );
  }

  function renderStudioVoices(preferred) {
    const select = $("#studio-tts-voice");
    if (!select) return;
    const engine = currentStudioEngine();
    const options = engine ? ttsVoiceOptions(engine) : [];
    const current =
      preferred !== undefined
        ? preferred
        : state.studio.defaultVoice || select.value;
    select.innerHTML =
      '<option value="">پیش‌فرض موتور</option>' +
      options
        .map(
          (item) =>
            '<option value="' +
            escapeAttr(item.code) +
            '">' +
            escapeHtml(item.label || item.code) +
            "</option>"
        )
        .join("");
    select.value = options.some((item) => item.code === current) ? current : "";
  }

  function renderStudioDub(job) {
    const dub = (job && job.dub) || {};
    const options = (job && job.options) || {};
    if (options.engine) {
      state.studio.defaultEngine = options.engine;
      const engineSelect = $("#studio-tts-engine");
      if (engineSelect && state.studio.engines && state.studio.engines.some((item) => item.code === options.engine)) {
        engineSelect.value = options.engine;
      }
      renderStudioEngines();
    }
    if (options.voice !== undefined) {
      state.studio.defaultVoice = options.voice || "";
    }
    renderStudioVoices(state.studio.defaultVoice || "");
    if (options.mode) $("#studio-dub-mode").value = options.mode;
    if (options.duck !== undefined) {
      $("#studio-duck").value = Math.round(Number(options.duck) * 100);
    }
    $("#studio-fit").checked = options.fit !== false;
    if ($("#studio-sidechain")) {
      $("#studio-sidechain").checked = options.sidechain !== false;
    }
    if ($("#studio-loudnorm")) {
      $("#studio-loudnorm").checked = options.loudnorm !== false;
    }
    if (options.voices && typeof options.voices === "object") {
      state.studio.speakerVoices = Object.assign({}, options.voices);
    }
    $("#studio-duck").disabled = $("#studio-dub-mode").value !== "duck";

    const result = $("#studio-dub-result");
    if (!result) return;
    const ready = !!(dub && dub.ready);
    result.hidden = !ready;
    if (!ready) {
      const audio = $("#studio-dub-audio");
      if (audio) {
        audio.pause();
        audio.removeAttribute("src");
      }
      $("#studio-dub-video-row").hidden = true;
      return;
    }
    const jobId = encodeURIComponent(job.id);
    const audio = $("#studio-dub-audio");
    const audioSource = "/api/studio/audio?id=" + jobId + "&track=dub";
    if (audio && audio.getAttribute("src") !== audioSource) audio.src = audioSource;
    const hasVideo = !!dub.video;
    $("#studio-dub-video-row").hidden = !hasVideo;
    if (hasVideo) {
      const video = $("#studio-dub-video");
      const videoSource = "/api/studio/audio?id=" + jobId + "&track=dub_video";
      if (video && video.getAttribute("src") !== videoSource) video.src = videoSource;
    } else {
      const video = $("#studio-dub-video");
      if (video) {
        video.pause();
        video.removeAttribute("src");
      }
    }
    const meta = [];
    if (dub.engine) meta.push(dub.engine);
    if (dub.mode === "duck") meta.push("میکس با صدای اصلی");
    else if (dub.mode) meta.push("جایگزینی کامل");
    if (dub.duration) meta.push(formatClock(dub.duration));
    if (dub.sidechain) meta.push("داکینگ هوشمند");
    if (dub.loudnorm) meta.push("بلندی نرمال");
    const timing = dub.timing || {};
    if (timing.overflow && timing.overflow.length) {
      meta.push("سرریز " + faNumber(timing.overflow.length));
    } else if (timing.speed_limited) {
      meta.push("محدودیت سرعت " + faNumber(timing.speed_limited));
    }
    if (dub.mp3) meta.push("MP3");
    $("#studio-dub-meta").textContent = meta.join(" · ");
  }

  function speakerList(job) {
    const seen = [];
    ((job && job.segments) || []).forEach((segment) => {
      if (segment.speaker === null || segment.speaker === undefined || segment.speaker === "") {
        return;
      }
      const key = String(segment.speaker);
      if (seen.indexOf(key) < 0) seen.push(key);
    });
    return seen;
  }

  function renderStudioSpeakers(job) {
    const box = $("#studio-speaker-voices");
    if (!box) return;
    const speakers = speakerList(job);
    if (!speakers.length) {
      box.hidden = true;
      box.innerHTML = "";
      return;
    }
    const engine = currentStudioEngine();
    const options = engine ? ttsVoiceOptions(engine) : [];
    box.hidden = false;
    box.innerHTML =
      '<div class="speaker-voices-title">صدای هر گوینده</div>' +
      speakers
        .map((key) => {
          const chosen = (state.studio.speakerVoices || {})[key] || "";
          const choices =
            '<option value="">پیش‌فرض</option>' +
            options
              .map(
                (item) =>
                  '<option value="' +
                  escapeAttr(item.code) +
                  '"' +
                  (item.code === chosen ? " selected" : "") +
                  ">" +
                  escapeHtml(item.label || item.code) +
                  "</option>"
              )
              .join("");
          return (
            '<div class="speaker-voice-row" data-speaker="' +
            escapeAttr(key) +
            '">' +
            '<span class="speaker-chip">گوینده ' +
            faNumber(key) +
            "</span>" +
            '<select class="compact" data-speaker-select>' +
            choices +
            "</select>" +
            '<button type="button" class="btn ghost small" data-speaker-preview>پیش‌نمایش</button>' +
            "</div>"
          );
        })
        .join("");
  }

  function renderStudioExports(job) {
    const summary = $("#studio-output-summary");
    if (!summary) return;
    const segments = (job && job.segments) || [];
    const hasTranslation = segments.some((segment) =>
      String(segment.translation || "").trim()
    );
    const dub = (job && job.dub) || {};
    const rows = [
      ["متن اصلی · TXT / MD / DOCX / SRT / VTT / JSON", true],
      ["ترجمه · TXT / MD / DOCX / SRT / VTT", hasTranslation],
      ["زیرنویس دو‌زبانه · SRT", hasTranslation],
      ["صدای دوبله · WAV", !!dub.ready],
      ["صدای دوبله · MP3", !!dub.mp3],
      ["ویدئوی دوبله‌شده · MP4", !!dub.video],
    ];
    summary.innerHTML = rows
      .map(
        (row) =>
          '<li class="' +
          (row[1] ? "ready" : "missing") +
          '"><span class="out-mark">' +
          (row[1] ? "✓" : "—") +
          "</span>" +
          escapeHtml(row[0]) +
          "</li>"
      )
      .join("");
  }

  async function startStudioTranslation() {
    const job = state.studio.job;
    if (!job) return;
    ensureStudioTargets();
    const target = $("#studio-target").value;
    if (!target) {
      toast("زبان مقصد را انتخاب کن.", "warn");
      return;
    }
    const segments = collectStudioSegments();
    setBusy(true);
    try {
      const data = await api("/api/studio/translate", {
        body: {
          id: job.id,
          target: target,
          segments: segments,
          force: $("#studio-retranslate").checked,
          glossary: ($("#studio-glossary") || {}).value || "",
        },
      });
      state.studio.stage = "translate";
      studioUseJob(data.job);
      studioTab("translation");
      studioPoll();
    } catch (error) {
      setStatus("#studio-translate-status", "ترجمه شروع نشد: " + error.message, "bad");
      toast("ترجمه شروع نشد: " + error.message, "error", 8000);
    } finally {
      setBusy(false);
    }
  }

  async function startStudioDubbing() {
    const job = state.studio.job;
    if (!job) return;
    const segments = collectStudioSegments();
    const voices = {};
    $$("#studio-speaker-voices .speaker-voice-row").forEach((row) => {
      const select = row.querySelector("[data-speaker-select]");
      if (select && select.value) voices[row.dataset.speaker] = select.value;
    });
    const options = {
      engine: $("#studio-tts-engine").value || "sapi",
      voice: $("#studio-tts-voice").value || "",
      mode: $("#studio-dub-mode").value || "replace",
      duck: Number($("#studio-duck").value || 15) / 100,
      fit: $("#studio-fit").checked,
      sidechain: !$("#studio-sidechain") || $("#studio-sidechain").checked,
      loudnorm: !$("#studio-loudnorm") || $("#studio-loudnorm").checked,
      voices: voices,
    };
    $("#studio-dub-result").hidden = true;
    setBusy(true);
    try {
      const data = await api("/api/studio/dub", {
        body: { id: job.id, options: options, segments: segments },
      });
      state.studio.stage = "tts";
      studioUseJob(data.job);
      studioTab("dubbing");
      studioPoll();
    } catch (error) {
      setStatus("#studio-dub-status", "دوبله شروع نشد: " + error.message, "bad");
      toast("دوبله شروع نشد: " + error.message, "error", 9000);
    } finally {
      setBusy(false);
    }
  }

  function renderStudioExportFiles(result) {
    const list = $("#studio-export-list");
    if (!list) return;
    const files = (result && result.files) || [];
    list.innerHTML = files
      .map(
        (file) =>
          '<li><span dir="ltr">' + escapeHtml(file) + "</span></li>"
      )
      .join("");
    const open = $("#studio-export-open");
    if (open) open.hidden = !result || !result.path;
  }

  async function exportStudio(pick) {
    const job = state.studio.job;
    if (!job) return;
    const segments = collectStudioSegments();
    if (!segments.length) {
      toast("متنی برای خروجی وجود ندارد.", "warn");
      return;
    }
    setBusy(true);
    setStatus("#studio-export-status", pick ? "پنجرهٔ انتخاب پوشه باز شد…" : "در حال ساخت خروجی‌ها…", "");
    try {
      const result = await api("/api/studio/export", {
        body: {
          id: job.id,
          folder: state.studio.exportFolder || "",
          segments: segments,
          pick: !!pick,
        },
      });
      if (result.cancelled) {
        setStatus("#studio-export-status", "ذخیره لغو شد.", "warn");
        return;
      }
      state.studio.lastExport = result;
      renderStudioExportFiles(result);
      setStatus(
        "#studio-export-status",
        "خروجی در " + result.path + " ذخیره شد (" + faNumber((result.files || []).length) + " فایل).",
        "ok"
      );
      toast("خروجی‌ها ذخیره شدند.", "success");
      loadStudioHistory();
    } catch (error) {
      setStatus("#studio-export-status", "خروجی ساخته نشد: " + error.message, "bad");
      toast("خروجی ساخته نشد: " + error.message, "error", 9000);
    } finally {
      setBusy(false);
    }
  }

  async function openStudioExportFolder() {
    const job = state.studio.job;
    if (!job) return;
    try {
      await api("/api/open-folder", { body: { key: "exports:" + job.id } });
    } catch (error) {
      toast("پوشه باز نشد: " + error.message, "error");
    }
  }

  async function loadStudioSettings() {
    if (state.studio.settingsLoaded) return;
    try {
      const data = await api("/api/translate/settings");
      state.studio.settingsLoaded = true;
      state.studio.languages = data.languages || [];
      const settings = data.settings || {};
      state.studio.defaultEngine = settings.tts_engine || state.studio.defaultEngine || "sapi";
      state.studio.defaultVoice = settings.voice || state.studio.defaultVoice || "";
      state.studio.defaultTarget = settings.target || "fa";
      ensureStudioTargets();
    } catch (error) {
      /* the translate page reports provider problems in detail */
    }
  }

  function ensureStudioTargets() {
    const select = $("#studio-target");
    if (!select) return;
    const languages = state.studio.languages || [];
    if (!languages.length) {
      if (!select.options.length) {
        select.innerHTML = '<option value="fa">فارسی</option><option value="en">English</option>';
      }
      return;
    }
    if (select.dataset.filled === "1") return;
    select.innerHTML = languages
      .map(
        (item) =>
          '<option value="' +
          escapeAttr(item.code) +
          '">' +
          escapeHtml(item.label) +
          "</option>"
      )
      .join("");
    select.dataset.filled = "1";
    const wanted =
      (state.studio.job && state.studio.job.target) ||
      state.studio.defaultTarget ||
      "fa";
    if (Array.from(select.options).some((item) => item.value === wanted)) {
      select.value = wanted;
    }
  }

  async function loadStudioVoices() {
    if (state.studio.voicesLoaded) return;
    try {
      const data = await api("/api/translate/voices", { body: {} });
      state.studio.voicesLoaded = true;
      state.studio.engines = data.engines || [];
      if (!state.studio.engines.length && data.voices) {
        state.studio.engines = [
          {
            code: "sapi",
            label: "صدای ویندوز (SAPI)",
            available: true,
            missing: [],
            hint: "",
            catalog: [],
            voices: data.voices.map((name) => ({ code: name, label: name })),
          },
        ];
      }
      renderStudioEngines();
      renderStudioSpeakers(state.studio.job);
    } catch (error) {
      state.studio.voicesLoaded = false;
    }
  }

  async function previewStudioVoice(voice) {
    const engine = $("#studio-tts-engine").value || "sapi";
    const text = String(voice || "").toLowerCase().indexOf("en") === 0
      ? "Hello, this is a voice preview."
      : "سلام؛ این یک آزمایش صداست.";
    setStatus("#studio-dub-status", "در حال ساخت پیش‌نمایش…", "");
    try {
      const data = await api("/api/translate/tts", {
        body: { text: text, engine: engine, voice: voice || "", speed: 1 },
      });
      const box = $("#studio-voice-preview");
      if (box) {
        box.hidden = false;
        box.innerHTML =
          '<audio controls autoplay src="/api/translate/audio?id=' +
          encodeURIComponent(data.id) +
          '"></audio>';
      }
      setStatus("#studio-dub-status", "پیش‌نمایش صدا آماده است.", "ok");
    } catch (error) {
      setStatus("#studio-dub-status", "پیش‌نمایش ساخته نشد: " + error.message, "bad");
    }
  }

  function applyStudioTools(data) {
    if (!data) return;
    state.studio.tools = data;
    const ffmpeg = data.ffmpeg || {};
    const download = data.download || {};
    const job = data.job || {};
    $("#studio-tools").hidden = false;
    const install = $("#studio-tools-install");
    if (ffmpeg.available) {
      setStatus(
        "#studio-tools-status",
        "ffmpeg آماده است · " + (ffmpeg.version || "") +
          (ffmpeg.source === "system" ? " (سیستمی)" : ""),
        "ok"
      );
      install.hidden = true;
      $("#studio-tools-hint").textContent = "ویدئو، MP3 و ساخت MP4 فعال است.";
      $("#studio-tools-progress").hidden = true;
    } else {
      setStatus(
        "#studio-tools-status",
        "ffmpeg نصب نیست؛ برای ویدئو و فرمت‌های فشرده لازم است.",
        "warn"
      );
      install.hidden = job.state === "running";
      $("#studio-tools-hint").textContent =
        "دانلود یک‌بارهٔ " + formatBytes(download.size || 0) +
        " · " + (download.license || "") ;
      if (job.state === "running") {
        pollStudioTools();
      } else {
        $("#studio-tools-progress").hidden = true;
        if (job.state === "error") {
          setStatus("#studio-tools-status", "نصب ffmpeg ناموفق بود: " + (job.error || ""), "bad");
        }
      }
    }
  }

  async function loadStudioTools() {
    try {
      const data = await api("/api/tools");
      applyStudioTools(data);
    } catch (error) {
      $("#studio-tools").hidden = false;
      setStatus("#studio-tools-status", "وضعیت ffmpeg خوانده نشد: " + error.message, "bad");
    }
  }

  function stopStudioToolsPoll() {
    if (state.studio.toolsTimer) {
      clearTimeout(state.studio.toolsTimer);
      state.studio.toolsTimer = null;
    }
  }

  function pollStudioTools() {
    stopStudioToolsPoll();
    const tick = async () => {
      let data;
      try {
        data = await api("/api/tools/job");
      } catch (error) {
        state.studio.toolsTimer = setTimeout(tick, 1500);
        return;
      }
      const job = data.job || {};
      const progress = $("#studio-tools-progress");
      const bar = $("#studio-tools-progress-bar");
      if (job.state === "running") {
        if (progress) progress.hidden = false;
        if (bar) bar.style.width = Math.max(2, Number(job.percent) || 0) + "%";
        setStatus(
          "#studio-tools-status",
          (job.message || "در حال نصب ffmpeg…") + " " + faNumber(job.percent || 0) + "٪",
          ""
        );
        state.studio.toolsTimer = setTimeout(tick, 800);
        return;
      }
      if (job.state === "done") {
        toast("ffmpeg نصب شد.", "success");
        loadStudioTools();
        return;
      }
      if (job.state === "error") {
        setStatus("#studio-tools-status", "نصب ناموفق بود: " + (job.error || ""), "bad");
        if (progress) progress.hidden = true;
        loadStudioTools();
        return;
      }
      loadStudioTools();
    };
    state.studio.toolsTimer = setTimeout(tick, 700);
  }

  async function installStudioTools() {
    const data = state.studio.tools || {};
    const download = data.download || {};
    const message =
      "ffmpeg برای خواندن ویدئو، MP3 و ساخت خروجی MP4 لازم است.\n\n" +
      (download.label || "FFmpeg") + "\n" +
      "حجم: " + formatBytes(download.size || 0) + "\n" +
      "مجوز: " + (download.license || "GPL") + "\n\n" +
      "فایل از GitHub دانلود و SHA-256 آن بررسی می‌شود. ادامه می‌دهی؟";
    if (!confirm(message)) return;
    setBusy(true);
    try {
      const result = await api("/api/tools/install", { body: {} });
      if (result.tools) applyStudioTools(result.tools);
      pollStudioTools();
    } catch (error) {
      setStatus("#studio-tools-status", "شروع نصب نشد: " + error.message, "bad");
      toast("نصب ffmpeg شروع نشد: " + error.message, "error", 9000);
    } finally {
      setBusy(false);
    }
  }

  function highlightStudioSegment(currentTime) {
    const rows = $$("#studio-segments .segment");
    if (!rows.length || !state.studio.job) return;
    const segments = state.studio.job.segments || [];
    let active = -1;
    for (let index = 0; index < segments.length; index += 1) {
      if (
        currentTime >= segments[index].start &&
        currentTime < segments[index].end
      ) {
        active = index;
        break;
      }
    }
    rows.forEach((row, index) => {
      row.classList.toggle("playing", index === active);
    });
  }

  function collectStudioSegments() {
    const job = state.studio.job;
    if (!job) return [];
    return (job.segments || []).map((origin, index) => {
      const textNode = $(
        '#studio-segments .segment[data-index="' + index + '"] .seg-text'
      );
      const trNode = $(
        '#studio-translations .segment[data-index="' + index + '"] .seg-translation'
      );
      return {
        start: Number(origin.start) || 0,
        end: Number(origin.end) || 0,
        speaker: origin.speaker === undefined ? null : origin.speaker,
        text: textNode ? textNode.value.trim() : String(origin.text || "").trim(),
        translation: trNode
          ? trNode.value.trim()
          : String(origin.translation || "").trim(),
      };
    });
  }

  async function saveStudio() {
    const job = state.studio.job;
    if (!job) return;
    const segments = collectStudioSegments();
    const text = studioText();
    if (!text) {
      toast("متنی برای ذخیره وجود ندارد.", "warn");
      return;
    }
    setBusy(true);
    try {
      const result = await api("/api/studio/save", {
        body: {
          id: job.id,
          format: $("#studio-format").value,
          lang: $("#studio-save-lang").value,
          segments: segments,
        },
      });
      if (result.cancelled) {
        toast("ذخیره لغو شد.", "info");
      } else {
        setStatus("#studio-save-status", "ذخیره شد: " + result.path, "ok");
        toast("فایل ذخیره شد.", "success");
      }
    } catch (error) {
      setStatus("#studio-save-status", "ذخیره نشد: " + error.message, "bad");
      toast("ذخیره نشد: " + error.message, "error", 8000);
    } finally {
      setBusy(false);
    }
  }

  async function copyStudioText() {
    const text =
      state.studio.tab === "translation" ? studioTranslationText() : studioText();
    if (!text) {
      toast("متنی برای کپی نیست.", "warn");
      return;
    }
    try {
      await navigator.clipboard.writeText(text);
      toast("متن کپی شد.", "success");
    } catch (error) {
      toast("کپی نشد؛ از نمای «متن یکجا» دستی انتخاب کن.", "warn", 6000);
    }
  }

  function toggleStudioPlain() {
    state.studio.plain = !state.studio.plain;
    const plain = $("#studio-plain");
    plain.hidden = !state.studio.plain;
    if (state.studio.plain) {
      $("#studio-plain-text").value = studioText();
    }
  }

  async function loadStudioHistory() {
    try {
      const data = await api("/api/studio/history");
      state.studio.history = data.jobs || [];
    } catch (error) {
      return;
    }
    renderStudioHistory();
  }

  function renderStudioHistory() {
    const box = $("#studio-history");
    if (!box) return;
    const jobs = state.studio.history || [];
    if (!jobs.length) {
      box.innerHTML = '<div class="empty">هنوز فایلی رونویسی نشده است.</div>';
      return;
    }
    const active = state.studio.job ? state.studio.job.id : "";
    box.innerHTML = jobs
      .map((job) => {
        const badge =
          job.status === "done"
            ? '<span class="badge ok">آماده</span>'
            : job.status === "running"
            ? '<span class="badge idle">در حال کار</span>'
            : job.status === "error"
            ? '<span class="badge bad">خطا</span>'
            : '<span class="badge idle">آپلود</span>';
        const marks = [];
        if (job.kind === "video") marks.push("ویدئو");
        if (job.has_translation) marks.push("ترجمه");
        if (job.has_dub) marks.push("دوبله");
        return (
          '<div class="history-item' +
          (job.id === active ? " active" : "") +
          '" data-studio-job="' +
          job.id +
          '" role="button" tabindex="0">' +
          '<div class="history-main"><div class="history-name">' +
          escapeHtml(job.name) +
          '</div><div class="history-meta">' +
          escapeHtml(formatWhen(job.created)) +
          " · " +
          formatClock(job.duration) +
          (marks.length ? " · " + marks.join(" / ") : "") +
          "</div></div>" +
          badge +
          '<button type="button" class="history-del" data-studio-delete="' +
          job.id +
          '" title="حذف">×</button></div>'
        );
      })
      .join("");
  }

  async function openStudioJob(identifier) {
    try {
      const data = await api("/api/studio/job?id=" + encodeURIComponent(identifier));
      studioUseJob(data.job);
      if (data.job.status === "running") {
        state.studio.stage = data.job.stage || state.studio.stage;
        studioPoll();
      }
    } catch (error) {
      toast("فایل باز نشد: " + error.message, "error");
    }
  }

  async function deleteStudioJob(identifier) {
    if (!confirm("این فایل، متن و خروجی‌های آن حذف شود؟")) return;
    try {
      await api("/api/studio/delete", { body: { id: identifier } });
      if (state.studio.job && state.studio.job.id === identifier) studioReset();
      await loadStudioHistory();
      toast("حذف شد.", "success");
    } catch (error) {
      toast("حذف نشد: " + error.message, "error");
    }
  }

  function bindStudio() {
    const drop = $("#studio-drop");
    const input = $("#studio-file");
    if (!drop || !input) return;

    drop.addEventListener("click", () => input.click());
    drop.addEventListener("keydown", (event) => {
      if (event.key === "Enter" || event.key === " ") {
        event.preventDefault();
        input.click();
      }
    });
    ["dragenter", "dragover"].forEach((name) => {
      drop.addEventListener(name, (event) => {
        event.preventDefault();
        drop.classList.add("drag");
      });
    });
    ["dragleave", "drop"].forEach((name) => {
      drop.addEventListener(name, (event) => {
        event.preventDefault();
        drop.classList.remove("drag");
      });
    });
    drop.addEventListener("drop", (event) => {
      const files = event.dataTransfer ? event.dataTransfer.files : null;
      if (files && files.length) studioUpload(files[0]);
    });
    input.addEventListener("change", () => {
      if (input.files && input.files.length) studioUpload(input.files[0]);
    });

    $("#studio-diarize").addEventListener("change", () => {
      $("#studio-speakers-field").classList.toggle(
        "disabled",
        !$("#studio-diarize").checked
      );
      $("#studio-speakers").disabled = !$("#studio-diarize").checked;
    });
    $("#studio-speakers").disabled = true;

    $("#studio-start").addEventListener("click", startStudioJob);
    $("#studio-cancel").addEventListener("click", cancelStudioJob);
    $("#studio-clear").addEventListener("click", () => studioReset());
    $("#studio-tools-install").addEventListener("click", installStudioTools);
    $("#studio-again").addEventListener("click", () => {
      $("#studio-editor").hidden = true;
      $("#studio-options").hidden = false;
      setStatus("#studio-status", "", "");
    });

    $$(".studio-tab").forEach((node) => {
      node.addEventListener("click", () => studioTab(node.dataset.studioTab));
    });
    $("#studio-translate-run").addEventListener("click", startStudioTranslation);
    $("#studio-dub-run").addEventListener("click", startStudioDubbing);
    $("#studio-tts-engine").addEventListener("change", () => {
      state.studio.defaultEngine = $("#studio-tts-engine").value;
      state.studio.defaultVoice = "";
      renderStudioVoices("");
      renderStudioSpeakers(state.studio.job);
    });
    $("#studio-tts-voice").addEventListener("change", () => {
      state.studio.defaultVoice = $("#studio-tts-voice").value;
    });
    $("#studio-dub-mode").addEventListener("change", () => {
      $("#studio-duck").disabled = $("#studio-dub-mode").value !== "duck";
    });
    $("#studio-export-default").addEventListener("click", () => exportStudio(false));
    $("#studio-export-pick").addEventListener("click", () => exportStudio(true));
    $("#studio-export-open").addEventListener("click", openStudioExportFolder);
    $("#studio-save").addEventListener("click", saveStudio);
    $("#studio-copy").addEventListener("click", copyStudioText);
    $("#studio-toggle-plain").addEventListener("click", toggleStudioPlain);
    $("#studio-history-refresh").addEventListener("click", loadStudioHistory);
    $("#studio-speaker-voices").addEventListener("click", (event) => {
      const button = event.target.closest("[data-speaker-preview]");
      if (!button) return;
      const row = button.closest("[data-speaker]");
      const select = row ? row.querySelector("[data-speaker-select]") : null;
      previewStudioVoice(select ? select.value : "");
    });
    $("#studio-speaker-voices").addEventListener("change", (event) => {
      const select = event.target.closest("[data-speaker-select]");
      if (!select) return;
      const row = select.closest("[data-speaker]");
      if (!row) return;
      if (!state.studio.speakerVoices) state.studio.speakerVoices = {};
      if (select.value) state.studio.speakerVoices[row.dataset.speaker] = select.value;
      else delete state.studio.speakerVoices[row.dataset.speaker];
    });

    $("#studio-history").addEventListener("click", (event) => {
      const remove = event.target.closest("[data-studio-delete]");
      if (remove) {
        event.stopPropagation();
        deleteStudioJob(remove.dataset.studioDelete);
        return;
      }
      const item = event.target.closest("[data-studio-job]");
      if (item) openStudioJob(item.dataset.studioJob);
    });
    $("#studio-history").addEventListener("keydown", (event) => {
      if (event.key !== "Enter") return;
      const item = event.target.closest("[data-studio-job]");
      if (item) openStudioJob(item.dataset.studioJob);
    });

    ["#studio-segments", "#studio-translations"].forEach((selector) => {
      $(selector).addEventListener("click", (event) => {
        const seek = event.target.closest("[data-seek]");
        if (!seek) return;
        studioSeek(Number(seek.dataset.seek) || 0);
      });
    });

    const pauseStudios = () => {
      ["#studio-audio", "#studio-video", "#studio-dub-audio", "#studio-dub-video"].forEach(
        (selector) => {
          const media = $(selector);
          if (media && !media.paused) media.pause();
        }
      );
    };
    document.addEventListener("keydown", (event) => {
      if (event.key !== "Escape" || state.hotkeyCapture) return;
      if (state.studio.running) {
        cancelStudioJob();
        return;
      }
      pauseStudios();
    });
  }

  // ── translate ──────────────────────────────────────────────
  function translateSettings() {
    return state.translate.settings || {};
  }

  function translateParams() {
    const settings = translateSettings();
    return {
      provider: ($("#translate-provider-select").value || settings.provider || "openai"),
      base_url: ($("#translate-base-url").value || settings.base_url || "").trim(),
      model: ($("#translate-model").value || settings.model || "").trim(),
      fallbacks: collectFallbacks(),
    };
  }

  const KEY_PROVIDERS = ["openai", "gemini"];
  const FALLBACK_MAX = 5;

  function providerPreset(code) {
    return (state.translate.providers || []).find((item) => item.code === code) || null;
  }

  function fallbacks() {
    return translateSettings().fallbacks || [];
  }

  function collectFallbacks() {
    return fallbacks().map((entry) => ({
      id: entry.id || "",
      provider: entry.provider,
      base_url: (entry.base_url || "").trim(),
      model: (entry.model || "").trim(),
    }));
  }

  function fallbackNode(identifier) {
    return (
      $$("#translate-fallbacks [data-fallback]").find(
        (node) => node.getAttribute("data-fallback") === identifier
      ) || null
    );
  }

  function renderFallbacks() {
    const box = $("#translate-fallbacks");
    if (!box) return;
    const list = fallbacks();
    const providers = state.translate.providers || [];
    if (!list.length) {
      box.innerHTML =
        '<p class="empty small">هنوز provider جایگزینی اضافه نشده است؛ provider اصلی تنها مسیر است.</p>';
      return;
    }
    box.innerHTML = list
      .map((entry, index) => {
        const options = providers
          .map(
            (item) =>
              '<option value="' +
              escapeAttr(item.code) +
              '"' +
              (item.code === entry.provider ? " selected" : "") +
              ">" +
              escapeHtml(item.label) +
              "</option>"
          )
          .join("");
        const keyLabel = entry.has_key
          ? '<small class="ok">ذخیره شده</small>'
          : '<small class="muted">ذخیره نشده</small>';
        return (
          '<div class="fallback-item" data-fallback="' +
          escapeAttr(entry.id || "") +
          '" data-index="' +
          index +
          '">' +
          '<div class="fallback-item-head">' +
          '<span class="fallback-index">' +
          faNumber(index + 1) +
          "</span>" +
          '<select data-field="provider" aria-label="provider جایگزین">' +
          options +
          "</select>" +
          '<div class="fallback-move">' +
          '<button type="button" class="icon-btn" data-fallback-up title="بالا" aria-label="بالا">↑</button>' +
          '<button type="button" class="icon-btn" data-fallback-down title="پایین" aria-label="پایین">↓</button>' +
          '<button type="button" class="icon-btn" data-fallback-remove title="حذف" aria-label="حذف">×</button>' +
          "</div></div>" +
          '<div class="field-row">' +
          '<label class="field"><span class="field-label">آدرس پایه</span>' +
          '<input dir="ltr" data-field="base_url" autocomplete="off" spellcheck="false" value="' +
          escapeAttr(entry.base_url || "") +
          '"></label>' +
          '<label class="field"><span class="field-label">مدل</span>' +
          '<input dir="ltr" data-field="model" list="translate-models" autocomplete="off" spellcheck="false" value="' +
          escapeAttr(entry.model || "") +
          '"></label>' +
          "</div>" +
          '<div class="field-row">' +
          '<label class="field"><span class="field-label">کلید API ' +
          keyLabel +
          "</span>" +
          '<input type="password" dir="ltr" data-field="api_key" autocomplete="new-password" spellcheck="false" placeholder="کلید جدید… (خالی = بدون تغییر)"></label>' +
          '<div class="field fallback-buttons">' +
          '<button type="button" class="btn ghost small" data-fallback-test>تست</button>' +
          '<button type="button" class="btn ghost small" data-fallback-models>مدل‌ها</button>' +
          '<button type="button" class="btn ghost small" data-fallback-clear>حذف کلید</button>' +
          "</div></div>" +
          '<p class="hint" data-role="status"></p>' +
          "</div>"
        );
      })
      .join("");
  }

  function addFallback() {
    if (!state.translate.settings) state.translate.settings = {};
    const list = fallbacks();
    if (list.length >= FALLBACK_MAX) {
      toast("حداکثر " + faNumber(FALLBACK_MAX) + " provider جایگزین مجاز است.", "warn");
      return;
    }
    const used = list.map((item) => item.provider);
    const preset =
      (state.translate.providers || []).find(
        (item) => item.code !== "custom" && used.indexOf(item.code) < 0
      ) || providerPreset("openai");
    list.push({
      id: "draft-" + Date.now().toString(36) + "-" + list.length,
      provider: preset ? preset.code : "openai",
      base_url: preset ? preset.base_url || "" : "",
      model: preset ? preset.model || "" : "",
      has_key: false,
    });
    translateSettings().fallbacks = list;
    renderFallbacks();
  }

  function removeFallback(identifier) {
    const list = fallbacks();
    const index = list.findIndex((item) => item.id === identifier);
    if (index < 0) return;
    const removed = list[index];
    if (removed.id && removed.has_key) {
      state.translate.clearKeys.push(removed.id);
    }
    list.splice(index, 1);
    translateSettings().fallbacks = list;
    renderFallbacks();
  }

  function moveFallback(identifier, delta) {
    const list = fallbacks();
    const index = list.findIndex((item) => item.id === identifier);
    const target = index + delta;
    if (index < 0 || target < 0 || target >= list.length) return;
    const [entry] = list.splice(index, 1);
    list.splice(target, 0, entry);
    translateSettings().fallbacks = list;
    renderFallbacks();
  }

  function syncFallback(identifier) {
    const node = fallbackNode(identifier);
    if (!node) return null;
    const entry = fallbacks().find((item) => item.id === identifier);
    if (!entry) return null;
    const read = (field) => {
      const input = node.querySelector('[data-field="' + field + '"]');
      return input ? input.value.trim() : "";
    };
    entry.provider = read("provider") || entry.provider;
    entry.base_url = read("base_url");
    entry.model = read("model");
    return entry;
  }

  function updateTranslateCount() {
    const text = $("#translate-input").value;
    const words = text.trim() ? text.trim().split(/\s+/).length : 0;
    $("#translate-count").textContent =
      faNumber(text.length) + " نویسه · " + faNumber(words) + " واژه";
  }

  function renderTranslateHeader() {
    const settings = translateSettings();
    const providers = state.translate.providers || [];
    const preset = providers.find((item) => item.code === settings.provider);
    const label = preset ? preset.label : "provider تنظیم نشده";
    const model = settings.model || "—";
    $("#translate-provider-label").textContent = label + " · " + model;
    const ready =
      KEY_PROVIDERS.indexOf(settings.provider) >= 0
        ? !!settings.has_key
        : !!settings.base_url && !!settings.model;
    const dot = $("#translate-dot");
    dot.classList.toggle("ok", ready);
    dot.classList.toggle("bad", !ready);
    $("#translate-provider-hint").textContent = preset ? preset.hint : "";
  }

  function renderTranslateLanguages() {
    const languages = state.translate.languages || [];
    const source = $("#translate-source");
    const target = $("#translate-target");
    const settings = translateSettings();
    source.innerHTML = languages
      .map(
        (item) =>
          '<option value="' +
          escapeAttr(item.code) +
          '">' +
          escapeHtml(item.label) +
          (item.code === "auto" ? "" : " (" + escapeHtml(item.code) + ")") +
          "</option>"
      )
      .join("");
    target.innerHTML = languages
      .filter((item) => item.code !== "auto")
      .map(
        (item) =>
          '<option value="' +
          escapeAttr(item.code) +
          '">' +
          escapeHtml(item.label) +
          " (" +
          escapeHtml(item.code) +
          ")</option>"
      )
      .join("");
    source.value = settings.source || "auto";
    target.value = settings.target || "fa";
  }

  function fillTranslateForm() {
    const settings = translateSettings();
    const providers = state.translate.providers || [];
    const select = $("#translate-provider-select");
    select.innerHTML = providers
      .map(
        (item) =>
          '<option value="' +
          escapeAttr(item.code) +
          '">' +
          escapeHtml(item.label) +
          "</option>"
      )
      .join("");
    select.value = settings.provider || "openai";
    $("#translate-base-url").value = settings.base_url || "";
    $("#translate-model").value = settings.model || "";
    $("#translate-key").value = "";
    $("#translate-timeout").value = settings.timeout || 60;
    state.translate.clearKeys = [];
    renderFallbacks();
    $("#translate-key-state").textContent = settings.has_key
      ? "کلید ذخیره شده است."
      : "کلید ذخیره نشده است.";
    $("#translate-key-state").classList.toggle("ok", !!settings.has_key);
    const speed = $("#translate-tts-speed");
    if (speed) speed.value = settings.tts_speed || 1;
    if (state.translate.engines.length) {
      renderTtsEngines();
    } else {
      const voice = $("#translate-voice");
      if (settings.voice && !$$("#translate-voice option").some((node) => node.value === settings.voice)) {
        const option = document.createElement("option");
        option.value = settings.voice;
        option.textContent = settings.voice;
        voice.appendChild(option);
      }
      voice.value = settings.voice || "";
    }
    renderTranslateHeader();
  }

  function applyStudioTranslateText() {
    let pending = "";
    try {
      pending = sessionStorage.getItem("typi3t.translate.text") || "";
      if (pending) sessionStorage.removeItem("typi3t.translate.text");
    } catch (error) {
      pending = "";
    }
    if (!pending) return;
    $("#translate-input").value = pending;
    $("#translate-output").value = "";
    updateTranslateCount();
    setStatus(
      "#translate-status",
      "متن استودیو بارگذاری شد؛ زبان مقصد را انتخاب و ترجمه کن.",
      "ok"
    );
  }

  async function loadTranslate(force) {
    if (state.translate.loaded && !force) {
      applyStudioTranslateText();
      return;
    }
    try {
      const data = await api("/api/translate/settings");
      state.translate.settings = data.settings || {};
      state.translate.languages = data.languages || [];
      state.translate.providers = data.providers || [];
      state.translate.loaded = true;
      renderTranslateLanguages();
      fillTranslateForm();
      loadTranslateVoices();
      applyStudioTranslateText();
      autoLoadTranslateModels();
    } catch (error) {
      setStatus("#translate-status", "تنظیمات ترجمه خوانده نشد: " + error.message, "bad");
    }
  }

  // ── provider model lists ───────────────────────────────────
  function modelCacheKey(provider, baseUrl) {
    return String(provider || "") + "|" + String(baseUrl || "");
  }

  function applyModelList(models) {
    const list = $("#translate-models");
    if (!list) return;
    list.innerHTML = (models || [])
      .map((item) => '<option value="' + escapeAttr(item) + '"></option>')
      .join("");
  }

  function setFallbackStatus(node, message, kind) {
    if (!node) return;
    node.textContent = message;
    node.className = "hint" + (kind ? " " + kind : "");
  }

  async function refreshTranslateModels(options) {
    const opts = options || {};
    const identifier = opts.identifier || "";
    if (identifier) syncFallback(identifier);
    const node = identifier ? fallbackNode(identifier) : null;
    const entry = identifier
      ? fallbacks().find((item) => item.id === identifier)
      : null;
    if (identifier && !entry) return [];
    const settings = translateSettings();
    const provider = entry
      ? entry.provider
      : $("#translate-provider-select").value || settings.provider || "";
    const baseUrl = entry
      ? (entry.base_url || "").trim()
      : ($("#translate-base-url").value || "").trim();
    const model = entry
      ? (entry.model || "").trim()
      : ($("#translate-model").value || "").trim();
    const keyInput = node
      ? node.querySelector('[data-field="api_key"]')
      : $("#translate-key");
    const apiKey = opts.apiKey || (keyInput ? keyInput.value.trim() : "");
    if (!provider || !baseUrl || !model) {
      if (!opts.silent) {
        toast("برای دریافت مدل‌ها، provider و آدرس پایه را پر کن.", "warn");
      }
      return [];
    }
    const key = modelCacheKey(provider, baseUrl);
    if (opts.cached && state.translate.modelCache[key]) {
      applyModelList(state.translate.modelCache[key]);
      return state.translate.modelCache[key];
    }
    const status = node ? node.querySelector('[data-role="status"]') : null;
    const stateLabel = $("#translate-models-state");
    if (!opts.silent) {
      if (status) setFallbackStatus(status, "در حال دریافت فهرست مدل‌ها…", "");
      if (stateLabel && !identifier) stateLabel.textContent = "در حال دریافت…";
      setStatus("#translate-models-hint", "در حال دریافت فهرست مدل‌ها از provider…", "");
    }
    const body = { provider: provider, base_url: baseUrl, model: model, api_key: apiKey };
    if (entry && entry.id && entry.id.indexOf("draft-") !== 0) body.id = entry.id;
    try {
      const data = await api("/api/translate/models", { body: body });
      const models = data.models || [];
      state.translate.modelCache[key] = models;
      applyModelList(models);
      const label = faNumber(models.length) + " مدل";
      if (stateLabel && !identifier) stateLabel.textContent = label;
      if (!identifier) {
        setStatus(
          "#translate-models-hint",
          "فهرست " + label + " دریافت شد؛ در فیلد مدل انتخاب یا تایپ کن.",
          "ok"
        );
      }
      if (status) setFallbackStatus(status, label + " روی این provider پیدا شد.", "ok");
      return models;
    } catch (error) {
      if (status) setFallbackStatus(status, "فهرست مدل‌ها نیامد: " + error.message, "bad");
      if (!identifier && !opts.silent) {
        setStatus("#translate-models-hint", "دریافت فهرست مدل‌ها نشد: " + error.message, "bad");
      }
      if (stateLabel && !identifier && !opts.silent) stateLabel.textContent = "";
      return [];
    }
  }

  function autoLoadTranslateModels() {
    const settings = translateSettings();
    if (!settings.base_url || !settings.model) return;
    clearTimeout(state.translate.modelTimer);
    state.translate.modelTimer = setTimeout(() => {
      refreshTranslateModels({ silent: true, cached: true });
    }, 700);
  }

  function ttsEngines() {
    return state.translate.engines || [];
  }

  function activeTtsEngine() {
    const code = $("#translate-tts-engine").value || "sapi";
    return ttsEngines().find((item) => item.code === code) || null;
  }

  function ttsVoiceOptions(engine) {
    const seen = new Map();
    (engine.catalog || []).forEach((item) => seen.set(item.code, item));
    (engine.voices || []).forEach((item) => seen.set(item.code, item));
    return Array.from(seen.values());
  }

  function renderTtsVoices(preferred) {
    const engine = activeTtsEngine();
    const select = $("#translate-voice");
    const options = engine ? ttsVoiceOptions(engine) : [];
    const current = preferred !== undefined ? preferred : select.value;
    select.innerHTML =
      '<option value="">پیش‌فرض موتور</option>' +
      options
        .map(
          (item) =>
            '<option value="' +
            escapeAttr(item.code) +
            '">' +
            escapeHtml(item.label || item.code) +
            "</option>"
        )
        .join("");
    select.value = options.some((item) => item.code === current) ? current : "";
    const install = $("#translate-tts-install");
    const canInstall = engine && (engine.code === "piper" || engine.code === "ava");
    install.hidden = !canInstall || !!(engine && engine.available);
    if (engine) {
      install.textContent = engine.code === "piper" ? "نصب Piper" : "نصب tiny-ava";
      const missing = (engine.missing || []).join("، ");
      $("#translate-tts-hint").textContent =
        (engine.hint || "") + (engine.available || !missing ? "" : " · ناقص: " + missing);
    } else {
      $("#translate-tts-hint").textContent = "";
    }
  }

  function renderTtsEngines() {
    const settings = translateSettings();
    const select = $("#translate-tts-engine");
    const engines = ttsEngines();
    select.innerHTML = engines
      .map(
        (item) =>
          '<option value="' +
          escapeAttr(item.code) +
          '">' +
          escapeHtml(item.label) +
          (item.available ? "" : " (نصب نشده)") +
          "</option>"
      )
      .join("");
    const wanted = settings.tts_engine || "sapi";
    select.value = engines.some((item) => item.code === wanted)
      ? wanted
      : (engines[0] && engines[0].code) || "sapi";
    renderTtsVoices(settings.voice || "");
  }

  async function loadTranslateVoices() {
    if (state.translate.voicesLoaded) return;
    state.translate.voicesLoaded = true;
    try {
      const data = await api("/api/translate/voices", { body: {} });
      state.translate.engines = data.engines || [];
      if (!state.translate.engines.length && data.voices) {
        state.translate.engines = [
          {
            code: "sapi",
            label: "صدای ویندوز (SAPI)",
            available: true,
            missing: [],
            hint: "",
            catalog: [],
            voices: data.voices.map((name) => ({ code: name, label: name })),
          },
        ];
      }
      renderTtsEngines();
    } catch (error) {
      state.translate.voicesLoaded = false;
      setStatus("#translate-settings-status", "فهرست صداها خوانده نشد: " + error.message, "bad");
    }
  }

  async function installTtsModel() {
    const engine = activeTtsEngine();
    if (!engine || (engine.code !== "piper" && engine.code !== "ava")) return;
    let voice = $("#translate-voice").value;
    if (engine.code === "piper" && !voice) {
      voice = (engine.catalog && engine.catalog[0] && engine.catalog[0].code) || "fa_IR-gyro-medium";
    }
    setBusy(true);
    setStatus(
      "#translate-settings-status",
      "در حال دانلود مدل… بسته به سرعت اتصال چند دقیقه طول می‌کشد.",
      ""
    );
    try {
      const data = await api("/api/translate/tts/install", {
        body: { engine: engine.code, voice: voice },
      });
      if (data.engines) state.translate.engines = data.engines;
      renderTtsEngines();
      if (voice) {
        state.translate.voicesLoaded = true;
        $("#translate-voice").value = voice;
      }
      setStatus("#translate-settings-status", "نصب کامل شد.", "ok");
      toast("مدل صدا نصب شد.", "success");
    } catch (error) {
      setStatus("#translate-settings-status", "نصب نشد: " + error.message, "bad");
      toast("نصب مدل ناموفق: " + error.message, "error", 9000);
    } finally {
      setBusy(false);
    }
  }

  async function saveTranslateSettings() {
    const params = translateParams();
    const voice = $("#translate-voice").value;
    const payload = {
      provider: params.provider,
      base_url: params.base_url,
      model: params.model,
      source: $("#translate-source").value,
      target: $("#translate-target").value,
      voice: voice,
      tts_engine: $("#translate-tts-engine").value || "sapi",
      tts_speed: Number($("#translate-tts-speed").value || 1),
      timeout: Number($("#translate-timeout").value || 60),
      fallbacks: params.fallbacks,
    };
    const fallbackKeys = {};
    $$("#translate-fallbacks [data-fallback]").forEach((node) => {
      const identifier = node.getAttribute("data-fallback");
      const input = node.querySelector('[data-field="api_key"]');
      const value = input ? input.value.trim() : "";
      if (identifier && value) fallbackKeys[identifier] = value;
    });
    if (Object.keys(fallbackKeys).length) payload.fallback_keys = fallbackKeys;
    if (state.translate.clearKeys.length) {
      payload.clear_fallback_keys = state.translate.clearKeys.slice();
    }
    const key = $("#translate-key").value.trim();
    if (key) payload.api_key = key;
    setBusy(true);
    try {
      const data = await api("/api/translate/settings", { body: payload });
      state.translate.settings = data.settings || {};
      fillTranslateForm();
      setStatus("#translate-settings-status", "تنظیمات ذخیره شد.", "ok");
      toast("تنظیمات ترجمه ذخیره شد.", "success");
      renderTranslateLanguages();
      autoLoadTranslateModels();
    } catch (error) {
      setStatus("#translate-settings-status", "ذخیره نشد: " + error.message, "bad");
    } finally {
      setBusy(false);
    }
  }

  async function clearTranslateKey() {
    if (!confirm("کلید API از Windows Credential Manager حذف شود؟")) return;
    const params = translateParams();
    setBusy(true);
    try {
      const data = await api("/api/translate/settings", {
        body: {
          provider: params.provider,
          base_url: params.base_url,
          model: params.model,
          source: $("#translate-source").value,
          target: $("#translate-target").value,
          voice: $("#translate-voice").value,
          clear_key: true,
        },
      });
      state.translate.settings = data.settings || {};
      fillTranslateForm();
      setStatus("#translate-settings-status", "کلید حذف شد.", "warn");
    } catch (error) {
      setStatus("#translate-settings-status", "حذف نشد: " + error.message, "bad");
    } finally {
      setBusy(false);
    }
  }

  async function testTranslate() {
    const params = translateParams();
    const payload = {
      provider: params.provider,
      base_url: params.base_url,
      model: params.model,
      api_key: $("#translate-key").value.trim(),
    };
    setBusy(true);
    setStatus("#translate-settings-status", "در حال تست اتصال…", "");
    try {
      const data = await api("/api/translate/test", { body: payload });
      setStatus(
        "#translate-settings-status",
        "اتصال برقرار است · " + faNumber(data.models) + " مدل روی سرور.",
        "ok"
      );
      if (data.model_ids && data.model_ids.length) {
        state.translate.modelCache[modelCacheKey(params.provider, params.base_url)] =
          data.model_ids;
        applyModelList(data.model_ids);
        $("#translate-models-state").textContent = faNumber(data.model_ids.length) + " مدل";
      }
      toast("اتصال به provider برقرار است.", "success");
    } catch (error) {
      setStatus("#translate-settings-status", "تست ناموفق: " + error.message, "bad");
    } finally {
      setBusy(false);
    }
  }

  async function testFallback(identifier) {
    const node = fallbackNode(identifier);
    const entry = syncFallback(identifier);
    if (!node || !entry) return;
    const status = node.querySelector('[data-role="status"]');
    const keyInput = node.querySelector('[data-field="api_key"]');
    if (!entry.base_url || !entry.model) {
      setFallbackStatus(status, "آدرس پایه و مدل را پر کن.", "bad");
      return;
    }
    setFallbackStatus(status, "در حال تست اتصال…", "");
    const body = {
      provider: entry.provider,
      base_url: entry.base_url,
      model: entry.model,
      api_key: keyInput ? keyInput.value.trim() : "",
    };
    if (entry.id && entry.id.indexOf("draft-") !== 0) body.id = entry.id;
    try {
      const data = await api("/api/translate/test", { body: body });
      setFallbackStatus(
        status,
        "اتصال برقرار است · " + faNumber(data.models || 0) + " مدل روی سرور.",
        "ok"
      );
      if (data.model_ids && data.model_ids.length) {
        state.translate.modelCache[modelCacheKey(entry.provider, entry.base_url)] =
          data.model_ids;
        applyModelList(data.model_ids);
      }
    } catch (error) {
      setFallbackStatus(status, "تست ناموفق: " + error.message, "bad");
    }
  }

  async function clearFallbackKey(identifier) {
    const node = fallbackNode(identifier);
    const entry = fallbacks().find((item) => item.id === identifier);
    if (!node || !entry) return;
    if (!confirm("کلید API این provider جایگزین حذف شود؟")) return;
    if (!entry.has_key || entry.id.indexOf("draft-") === 0) {
      const input = node.querySelector('[data-field="api_key"]');
      if (input) input.value = "";
      entry.has_key = false;
      renderFallbacks();
      return;
    }
    try {
      const data = await api("/api/translate/key", {
        body: { id: entry.id, clear: true },
      });
      state.translate.settings = data.settings || state.translate.settings;
      renderFallbacks();
      toast("کلید provider جایگزین حذف شد.", "success");
    } catch (error) {
      toast("حذف کلید ناموفق: " + error.message, "error", 8000);
    }
  }

  function syncFallbackProvider(identifier) {
    const node = fallbackNode(identifier);
    const entry = syncFallback(identifier);
    if (!node || !entry) return;
    const preset = providerPreset(entry.provider);
    if (!preset) return;
    const knownBase = (state.translate.providers || [])
      .map((item) => item.base_url)
      .filter(Boolean);
    const knownModel = (state.translate.providers || [])
      .map((item) => item.model)
      .filter(Boolean);
    const base = node.querySelector('[data-field="base_url"]');
    const model = node.querySelector('[data-field="model"]');
    if (base && (!base.value.trim() || knownBase.indexOf(base.value.trim()) >= 0)) {
      base.value = preset.base_url || "";
    }
    if (model && (!model.value.trim() || knownModel.indexOf(model.value.trim()) >= 0)) {
      model.value = preset.model || "";
    }
    syncFallback(identifier);
  }

  async function translateNow() {
    if (state.translate.busy) return;
    const text = $("#translate-input").value.trim();
    if (!text) {
      toast("متنی برای ترجمه نیست.", "warn");
      return;
    }
    if (text.length > 50000) {
      toast("متن بیش از ۵۰٬۰۰۰ نویسه است؛ کوتاه‌ترش کن.", "warn");
      return;
    }
    const params = translateParams();
    const source = $("#translate-source").value;
    const target = $("#translate-target").value;
    if (source === target) {
      $("#translate-output").value = text;
      $("#translate-meta").textContent = "همان زبان";
      return;
    }
    state.translate.busy = true;
    setBusy(true);
    setStatus("#translate-status", "در حال ترجمه…", "");
    const started = performance.now();
    try {
      const data = await api("/api/translate/run", {
        body: {
          text: text,
          source: source,
          target: target,
          provider: params.provider,
          base_url: params.base_url,
          model: params.model,
          timeout: Number($("#translate-timeout").value || 60),
        },
      });
      $("#translate-output").value = data.translation || "";
      const seconds = Math.max(0, Math.round((performance.now() - started) / 100) / 10);
      $("#translate-meta").textContent =
        (data.provider || params.provider) +
        " · " +
        (data.model || params.model) +
        (data.fallbacks_used ? " (جایگزین)" : "") +
        " · " +
        faNumber(data.chunks || 0) +
        " قطعه · " +
        faNumber(seconds) +
        " ثانیه";
      setStatus("#translate-status", "ترجمه آماده است.", "ok");
      state.translate.settings.source = source;
      state.translate.settings.target = target;
    } catch (error) {
      $("#translate-output").value = "";
      setStatus("#translate-status", "ترجمه نشد: " + error.message, "bad");
      toast("ترجمه ناموفق: " + error.message, "error", 9000);
    } finally {
      state.translate.busy = false;
      setBusy(false);
    }
  }

  async function speakTranslation() {
    const text = $("#translate-output").value.trim();
    const audio = $("#translate-audio");
    if (!text) {
      toast("اول ترجمه کن.", "warn");
      return;
    }
    if (!audio.paused) {
      audio.pause();
      setStatus("#translate-status", "پخش متوقف شد.", "");
      return;
    }
    setBusy(true);
    setStatus("#translate-status", "در حال ساخت صدا…", "");
    try {
      const data = await api("/api/translate/tts", {
        body: {
          text: text,
          engine: $("#translate-tts-engine").value || "sapi",
          voice: $("#translate-voice").value,
          speed: Number($("#translate-tts-speed").value || 1),
        },
      });
      audio.src = "/api/translate/audio?id=" + encodeURIComponent(data.id);
      await audio.play().catch(() => {});
      setStatus(
        "#translate-status",
        "پخش صدا · " + formatClock(data.duration || 0),
        "ok"
      );
    } catch (error) {
      setStatus("#translate-status", "صدا ساخته نشد: " + error.message, "bad");
      toast("TTS ناموفق: " + error.message, "error", 8000);
    } finally {
      setBusy(false);
    }
  }

  function swapTranslate() {
    const source = $("#translate-source");
    const target = $("#translate-target");
    if (source.value === "auto") {
      toast("برای جابه‌جایی، اول زبان مبدأ را انتخاب کن.", "warn");
      return;
    }
    const previousSource = source.value;
    source.value = target.value;
    target.value = previousSource;
    const input = $("#translate-input");
    const output = $("#translate-output");
    if (output.value.trim()) {
      const text = input.value;
      input.value = output.value;
      output.value = text;
      updateTranslateCount();
    }
  }

  function bindTranslate() {
    const toggle = $("#translate-settings-toggle");
    if (!toggle) return;
    toggle.addEventListener("click", () => {
      const panel = $("#translate-provider-panel");
      panel.hidden = !panel.hidden;
      if (!panel.hidden) loadTranslateVoices();
    });
    $("#translate-provider-select").addEventListener("change", () => {
      const providers = state.translate.providers || [];
      const preset = providers.find(
        (item) => item.code === $("#translate-provider-select").value
      );
      if (!preset) return;
      const base = $("#translate-base-url");
      const model = $("#translate-model");
      const knownBase = providers.map((item) => item.base_url).filter(Boolean);
      const knownModel = providers.map((item) => item.model).filter(Boolean);
      if (!base.value.trim() || knownBase.indexOf(base.value.trim()) >= 0) {
        base.value = preset.base_url || "";
      }
      if (!model.value.trim() || knownModel.indexOf(model.value.trim()) >= 0) {
        model.value = preset.model || "";
      }
      $("#translate-provider-hint").textContent = preset.hint || "";
      autoLoadTranslateModels();
    });

    const fallbackBox = $("#translate-fallbacks");
    fallbackBox.addEventListener("click", (event) => {
      const item = event.target.closest("[data-fallback]");
      if (!item) return;
      const identifier = item.getAttribute("data-fallback");
      if (event.target.closest("[data-fallback-up]")) {
        moveFallback(identifier, -1);
      } else if (event.target.closest("[data-fallback-down]")) {
        moveFallback(identifier, 1);
      } else if (event.target.closest("[data-fallback-remove]")) {
        removeFallback(identifier);
      } else if (event.target.closest("[data-fallback-test]")) {
        testFallback(identifier);
      } else if (event.target.closest("[data-fallback-models]")) {
        refreshTranslateModels({ identifier: identifier });
      } else if (event.target.closest("[data-fallback-clear]")) {
        clearFallbackKey(identifier);
      }
    });
    fallbackBox.addEventListener("input", (event) => {
      const item = event.target.closest("[data-fallback]");
      if (item && event.target.getAttribute("data-field")) {
        syncFallback(item.getAttribute("data-fallback"));
      }
    });
    fallbackBox.addEventListener("change", (event) => {
      const item = event.target.closest("[data-fallback]");
      if (!item) return;
      const identifier = item.getAttribute("data-fallback");
      if (event.target.getAttribute("data-field") === "provider") {
        syncFallbackProvider(identifier);
        refreshTranslateModels({ identifier: identifier });
      } else if (
        event.target.getAttribute("data-field") === "base_url" ||
        event.target.getAttribute("data-field") === "model"
      ) {
        syncFallback(identifier);
      }
    });
    $("#translate-add-fallback").addEventListener("click", addFallback);
    $("#translate-load-models").addEventListener("click", () => {
      refreshTranslateModels();
    });
    $("#translate-base-url").addEventListener("change", autoLoadTranslateModels);
    $("#translate-model").addEventListener("change", autoLoadTranslateModels);

    $("#translate-save-settings").addEventListener("click", saveTranslateSettings);
    $("#translate-clear-key").addEventListener("click", clearTranslateKey);
    $("#translate-test").addEventListener("click", testTranslate);
    $("#translate-tts-install").addEventListener("click", installTtsModel);
    $("#translate-tts-engine").addEventListener("change", () => renderTtsVoices(""));
    $("#translate-button").addEventListener("click", translateNow);
    $("#translate-tts").addEventListener("click", speakTranslation);
    $("#translate-swap").addEventListener("click", swapTranslate);
    $("#translate-clear").addEventListener("click", () => {
      $("#translate-input").value = "";
      $("#translate-output").value = "";
      $("#translate-meta").textContent = "";
      updateTranslateCount();
      setStatus("#translate-status", "", "");
      $("#translate-input").focus();
    });
    $("#translate-copy").addEventListener("click", async () => {
      const text = $("#translate-output").value.trim();
      if (!text) {
        toast("ترجمه‌ای برای کپی نیست.", "warn");
        return;
      }
      try {
        await navigator.clipboard.writeText(text);
        toast("ترجمه کپی شد.", "success");
      } catch (error) {
        $("#translate-output").select();
        toast("کپی نشد؛ متن انتخاب شد، Ctrl+C بزن.", "warn", 6000);
      }
    });
    $("#translate-input").addEventListener("input", updateTranslateCount);
    $("#translate-input").addEventListener("keydown", (event) => {
      if ((event.ctrlKey || event.metaKey) && event.key === "Enter") {
        event.preventDefault();
        translateNow();
      }
    });
    $("#translate-audio").addEventListener("ended", () => {
      setStatus("#translate-status", "پایان پخش.", "");
    });

    document.addEventListener("keydown", (event) => {
      if (event.key !== "Escape" || state.page !== "translate") return;
      const audio = $("#translate-audio");
      if (audio && !audio.paused) {
        audio.pause();
        setStatus("#translate-status", "پخش متوقف شد.", "");
      }
    });
  }

  // ── heartbeat ──────────────────────────────────────────────
  function startHeartbeat() {
    setInterval(async () => {
      try {
        await api("/api/ping");
        state.pingFailures = 0;
        state.warnedOffline = false;
        if (state.meta) updateCoreState(state.meta.core_running);
      } catch (error) {
        state.pingFailures += 1;
        updateCoreState(false);
        $("#core-state-text").textContent = "اتصال قطع شد";
        if (state.pingFailures >= 3 && !state.warnedOffline) {
          state.warnedOffline = true;
          toast("ارتباط با سرویس محلی قطع شد. پنجره را ببند و دوباره باز کن.", "error", 0);
        }
      }
    }, 5000);
  }

  // ── events ─────────────────────────────────────────────────
  function bindEvents() {
    document.addEventListener("click", (event) => {
      const pageButton = event.target.closest("[data-page]");
      if (pageButton) {
        showPage(pageButton.dataset.page);
        return;
      }
      const folderButton = event.target.closest("[data-open-folder]");
      if (folderButton) {
        openFolder(folderButton.dataset.openFolder);
        return;
      }
      const modelButton = event.target.closest("[data-model-install]");
      if (modelButton) {
        installModel(modelButton.dataset.modelInstall);
        return;
      }
      const browseButton = event.target.closest("[data-browse]");
      if (browseButton) {
        browseField(browseButton.dataset.browse);
        return;
      }
      const ruleButton = event.target.closest("[data-rule]");
      if (ruleButton) {
        delete state.replacements[decodeURIComponent(ruleButton.dataset.rule)];
        renderRules();
        markDirty(true);
      }
    });

    $("#settings-form").addEventListener("submit", (event) => {
      event.preventDefault();
      saveSettings();
    });
    $("#settings-form").addEventListener("input", onFormChanged);
    $("#settings-form").addEventListener("change", onFormChanged);

    $("#hotkey-capture").addEventListener("click", () => {
      if (state.hotkeyCapture) stopHotkeyCapture();
      else startHotkeyCapture();
    });

    $("#devices-refresh").addEventListener("click", loadDevices);
    $("#device-probe").addEventListener("click", probeSource);
    $("#rule-add-btn").addEventListener("click", addRule);
    $("#rule-heard").addEventListener("keydown", (event) => {
      if (event.key === "Enter") {
        event.preventDefault();
        addRule();
      }
    });
    $("#rule-fixed").addEventListener("keydown", (event) => {
      if (event.key === "Enter") {
        event.preventDefault();
        addRule();
      }
    });

    $("#models-refresh").addEventListener("click", () => refreshModels());
    $("#models-check").addEventListener("click", checkModelUpdates);
    $("#history-refresh").addEventListener("click", loadHistory);
    $("#history-clear").addEventListener("click", clearHistory);
    $("#history-list").addEventListener("click", (event) => {
      const copy = event.target.closest("[data-history-copy]");
      if (copy) {
        copyHistoryEntry(copy.getAttribute("data-history-copy"));
        return;
      }
      const remove = event.target.closest("[data-history-delete]");
      if (remove) deleteHistoryEntry(remove.getAttribute("data-history-delete"));
    });
    $("#settings-close").addEventListener("click", closeShell);
    $("#open-config-folder").addEventListener("click", () => openFolder("config"));
    $("#studio-drop").addEventListener("click", () => {
      toast("استودیو در فاز بعدی فعال می‌شود؛ زیرساخت رونویسی از قبل در هسته هست.", "info", 6000);
    });

    document.addEventListener("keydown", (event) => {
      if (!state.hotkeyCapture) return;
      event.preventDefault();
      event.stopPropagation();
      if (event.key === "Escape") {
        stopHotkeyCapture();
        return;
      }
      const modifiers = [];
      if (event.ctrlKey) modifiers.push("ctrl");
      if (event.altKey) modifiers.push("alt");
      if (event.shiftKey) modifiers.push("shift");
      if (event.metaKey) modifiers.push("win");

      const key = normalizeKey(event.key);
      if (key === undefined) return; // modifier only: keep waiting
      if (key === null) {
        toast("این کلید پشتیبانی نمی‌شود؛ حرف، رقم، F1–F24 یا کلیدهای نام‌دار را بزن.", "warn", 6000);
        return;
      }
      const isFunctionKey = /^f([1-9]|1[0-9]|2[0-4])$/.test(key);
      if (!modifiers.length && !isFunctionKey) {
        toast("هات‌کی باید حداقل یک Modifier داشته باشد (Ctrl / Alt / Shift / Win)، مگر کلید F1–F24 باشد.", "warn", 7000);
        return;
      }
      const value = modifiers.concat([key]).join("+");
      $("#hotkey").value = value;
      renderHotkeyChips(value);
      stopHotkeyCapture();
      markDirty(true);
    });

    bindStudio();
    bindTranslate();

    window.addEventListener("pagehide", () => {
      try {
        // Include the page epoch so a reload's late beacon cannot stop the
        // server under the freshly loaded document.
        const match = document.cookie.match(/(?:^|;\s*)typi3t_page=([^;]+)/);
        const payload = match ? { page: match[1] } : {};
        navigator.sendBeacon(
          "/api/close",
          new Blob([JSON.stringify(payload)], { type: "application/json" })
        );
      } catch (error) {
        /* best effort */
      }
    });
  }

  function onFormChanged(event) {
    markDirty(true);
    const target = event.target;
    if (!target) return;
    if (target.name === "backend") {
      updateEngineHint();
      scheduleCheck();
    }
    if (target.name === "capture_source") updateSourceUi();
    if (target.name === "model_dir" || target.name === "tinyasr_dir") scheduleCheck();
    if (target.name === "hotkey") renderHotkeyChips(target.value);
  }

  // ── boot ───────────────────────────────────────────────────
  async function boot() {
    const url = new URL(location.href);
    if (url.searchParams.has("t")) {
      url.searchParams.delete("t");
      history.replaceState(null, "", url);
    }

    bindEvents();
    showPage(url.searchParams.get("page") || "home", false);
    window.addEventListener("focus", () => {
      if (state.page === "home") loadHistory();
    });

    try {
      const [config, devices] = await Promise.all([
        api("/api/config"),
        api("/api/devices").catch((error) => ({
          ok: false,
          error: error.message,
          devices: [],
        })),
      ]);
      state.devices = devices.devices || [];
      state.deviceDefault = devices.default == null ? null : devices.default;
      state.deviceError = devices.ok ? "" : devices.error || "دستگاه‌ها خوانده نشدند";
      applyConfig(config);
      refreshModels();
    } catch (error) {
      toast("اتصال به سرویس محلی برقرار نشد: " + error.message, "error", 0);
      return;
    }
    startHeartbeat();
  }

  if (document.readyState === "loading") {
    document.addEventListener("DOMContentLoaded", boot);
  } else {
    boot();
  }
})();
