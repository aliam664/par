/* مرکز کنترل ایران‌پلاک — پنل استاتیک روی GitHub Pages + Supabase Auth/RLS */
(function () {
  "use strict";

  var cfg = window.PANEL_CONFIG || {};
  var $ = function (id) { return document.getElementById(id); };
  var FA_STATUS = { 0: "غیرمجاز", 1: "مجاز", 2: "ثبت‌نشده" };
  var DIRECTION = { entry: "ورود", exit: "خروج", in: "ورود", out: "خروج" };
  var devicesCache = [];
  var policyCache = {};
  var globalCache = { status: "active", note: "", updated_at: null };
  var refreshTimer = null;
  var booting = false;
  var searchTimer = null;
  var searchSequence = 0;

  function esc(value) {
    return String(value == null ? "" : value).replace(/[&<>"']/g, function (c) {
      return { "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c];
    });
  }
  function errorText(e) { return e && e.message ? e.message : String(e || "خطای ناشناخته"); }
  function setText(id, text) { var el = $(id); if (el) el.textContent = text == null ? "" : text; }
  function msg(id, text, kind) {
    var el = $(id);
    if (!el) return;
    el.textContent = text || "";
    el.classList.remove("error", "success");
    if (kind) el.classList.add(kind);
  }
  function faTime(iso) {
    if (!iso) return "—";
    try { return new Date(iso).toLocaleString("fa-IR"); } catch (e) { return iso; }
  }
  function normPlate(s) {
    var fa = "۰۱۲۳۴۵۶۷۸۹", ar = "٠١٢٣٤٥٦٧٨٩";
    return String(s || "").trim()
      .replace(/[۰-۹]/g, function (c) { return String(fa.indexOf(c)); })
      .replace(/[٠-٩]/g, function (c) { return String(ar.indexOf(c)); })
      .replace(/[يىئ]/g, "ی").replace(/ك/g, "ک")
      .replace(/[ةۀہھ]/g, "ه").replace(/[أإآ]/g, "ا")
      .replace(/[ـ\u200c\u200d\u200f\u200e]/g, "")
      .replace(/\s+/g, "").toUpperCase();
  }
  var PLATE_LETTERS = "ابپتثجچحخدذرزژسشصضطظعغفقکگلمنوهی";
  var LATIN_PLATE = {
    A: "ا", B: "ب", P: "پ", T: "ت", J: "ج", D: "د", S: "س", C: "چ",
    H: "ه", K: "ک", G: "گ", L: "ل", M: "م", N: "ن", V: "و", Y: "ی",
    E: "ع", F: "ق", R: "ر", Z: "ز", X: "ص", I: "ی", U: "ع", O: "و",
    W: "و", Q: "ق"
  };
  function canonicalPlate(s) {
    /* Keep the same loose-input rules as lpr_core.parse_canonical: digits and
       one plate letter are enough, with separators and the word Iran ignored.
       Five to seven digits are accepted so a partial key remains searchable. */
    var v = normPlate(s).replace(/ایران|iran/gi, "").replace(/[ _\-./\\]/g, "");
    var digits = v.match(/[0-9]/g) || [];
    var letters = [];
    for (var i = 0; i < v.length; i += 1) {
      var ch = v.charAt(i);
      if (/[0-9]/.test(ch)) continue;
      var upper = ch.toUpperCase();
      if (LATIN_PLATE[upper]) letters.push(LATIN_PLATE[upper]);
      else if (PLATE_LETTERS.indexOf(ch) !== -1) letters.push(ch);
    }
    if (letters.length !== 1 || digits.length < 5) return "";
    var a = digits.slice(0, 2).join("");
    var c = digits.slice(2, 5).join("");
    var code = digits.slice(5, 7).join("");
    return a + "-" + letters[0] + "-" + c + (code ? "-" + code : "");
  }
  function searchPatterns(raw) {
    var normalized = normPlate(raw);
    var withoutIran = normalized.replace(/ایران|iran/gi, "");
    var canonical = canonicalPlate(withoutIran);
    var values = [String(raw || "").trim(), normalized, withoutIran, canonical];
    var seen = {};
    var patterns = [];
    values.forEach(function (value) {
      var v = String(value || "").replace(/[",()\\%_]/g, "").trim();
      if (!v || seen[v]) return;
      seen[v] = true;
      patterns.push("plate_key.ilike.%" + v + "%", "plate.ilike.%" + v + "%");
    });
    return patterns;
  }
  function directionLabel(value) { return DIRECTION[value] || value || "—"; }
  function plateStatus(status) {
    var label = FA_STATUS[status] || status || "—";
    var cls = status === 1 ? "pill-success" : status === 0 ? "pill-danger" : "pill-warning";
    return '<span class="pill ' + cls + '">' + esc(label) + "</span>";
  }
  function isOnline(device) {
    if (!device.last_seen) return false;
    var t = new Date(device.last_seen).getTime();
    return !isNaN(t) && Date.now() - t < 2 * 3600 * 1000;
  }
  function isDeviceLocked(policy) {
    var p = policy || {};
    if ((p.status || "active") !== "active") return true;
    if (p.expires_at) {
      var t = new Date(p.expires_at).getTime();
      if (!isNaN(t) && Date.now() > t) return true;
    }
    return false;
  }

  function showApp(on) {
    $("login").hidden = on;
    $("app").hidden = !on;
    document.body.classList.toggle("is-app", on);
  }
  function stopRefresh() {
    if (refreshTimer) { clearInterval(refreshTimer); refreshTimer = null; }
  }

  if (!window.supabase) {
    msg("loginMsg", "کتابخانهٔ Supabase بارگذاری نشد؛ اتصال اینترنت را بررسی کنید.", "error");
    return;
  }
  if (!cfg.supabaseUrl || cfg.supabaseUrl === "PATCH-ME" || !cfg.supabaseAnonKey) {
    msg("loginMsg", "پیکربندی انجام نشده — فایل config.js را با آدرس و کلید Supabase پر کنید.", "error");
    return;
  }
  var sb = window.supabase.createClient(cfg.supabaseUrl, cfg.supabaseAnonKey);

  /* ── احراز هویت ─────────────────────────────────────────────────────── */
  async function boot() {
    if (booting) return;
    booting = true;
    try {
      var res = await sb.auth.getSession();
      if (res.error) throw res.error;
      var sess = res.data.session;
      if (!sess) { showApp(false); return; }
      showApp(true);
      setText("sessionBadge", "مدیر وارد شده");
      await Promise.all([loadDevices(), loadGlobal(), loadEvents()]);
      stopRefresh();
      refreshTimer = setInterval(loadDevices, 120000);
    } catch (e) {
      msg("devMsg", "خطا در بارگذاری: " + errorText(e), "error");
    } finally { booting = false; }
  }

  $("loginForm").addEventListener("submit", async function (e) {
    e.preventDefault();
    var btn = $("btnLogin");
    btn.disabled = true;
    msg("loginMsg", "در حال ورود…", "");
    try {
      var res = await sb.auth.signInWithPassword({
        email: $("email").value.trim(), password: $("pass").value
      });
      if (res.error) { msg("loginMsg", res.error.message || "ورود ناموفق بود", "error"); return; }
      $("pass").value = "";
      msg("loginMsg", "", "");
      await boot();
    } catch (e) {
      msg("loginMsg", "خطا در ورود: " + errorText(e), "error");
    } finally { btn.disabled = false; }
  });
  $("btnTogglePass").addEventListener("click", function () {
    var input = $("pass");
    var show = input.type === "password";
    input.type = show ? "text" : "password";
    this.textContent = show ? "پنهان" : "نمایش";
  });
  $("btnLogout").addEventListener("click", async function () {
    stopRefresh();
    await sb.auth.signOut();
    showApp(false);
  });
  sb.auth.onAuthStateChange(function (evt) {
    if (evt === "SIGNED_OUT") { stopRefresh(); showApp(false); }
  });

  /* ── تب‌ها ──────────────────────────────────────────────────────────── */
  function activateTab(name) {
    document.querySelectorAll(".tabs button").forEach(function (b) {
      b.classList.toggle("on", b.dataset.t === name);
    });
    ["devices", "global", "search"].forEach(function (t) {
      $("tab-" + t).hidden = t !== name;
    });
    if (name === "search") setTimeout(function () { $("qPlate").focus(); }, 0);
  }
  document.querySelectorAll(".tabs button").forEach(function (b) {
    b.addEventListener("click", function () { activateTab(b.dataset.t); });
  });

  /* ── خلاصه و دستگاه‌ها ─────────────────────────────────────────────── */
  function updateStats() {
    var online = devicesCache.filter(isOnline).length;
    var locked = devicesCache.filter(function (d) { return isDeviceLocked(policyCache[d.device_id]); }).length;
    var globalLocked = globalCache.status === "locked";
    setText("statDevices", devicesCache.length);
    setText("statOnline", online);
    setText("statLocked", locked);
    setText("statGlobal", globalLocked ? "قفل" : "فعال");
    setText("globalHeroText", globalLocked ? "قفل سراسری فعال است" : "قفل سراسری غیرفعال است");
    setText("globalHeroNote", globalCache.note || (globalLocked ? "سامانه از مرکز کنترل بسته شده است" : "وضعیت سراسری سامانه"));
    var hero = $("globalHero");
    if (hero) hero.classList.toggle("locked", globalLocked);
  }

  function renderDevices() {
    var tbody = $("devTable").querySelector("tbody");
    tbody.innerHTML = "";
    if (!devicesCache.length) {
      tbody.innerHTML = '<tr><td colspan="7" class="empty-cell">هنوز دستگاهی از heartbeat نرسیده است.</td></tr>';
    }
    devicesCache.forEach(function (d) {
      var p = policyCache[d.device_id] || {};
      var status = p.status || "active";
      var online = isOnline(d);
      var labels = { active: "فعال", locked: "قفل", suspended: "معلق" };
      var tr = document.createElement("tr");
      tr.innerHTML =
        "<td><strong>" + esc(d.hostname || "بدون نام") + "</strong><div class='hint' dir='ltr'>" + esc(d.device_id || "—") + "</div></td>" +
        "<td><code>" + esc(d.app_version || "?") + "</code></td>" +
        "<td><span class='pill " + (online ? "pill-success" : "pill-neutral") + "'>" + (online ? "آنلاین" : "آفلاین") + "</span><div class='hint'>" + esc(faTime(d.last_seen)) + "</div></td>" +
        "<td><select class='p-status' aria-label='وضعیت " + esc(d.hostname || d.device_id || "دستگاه") + "'>" +
          ["active", "locked", "suspended"].map(function (s) {
            return "<option value='" + s + "'" + (s === status ? " selected" : "") + ">" + labels[s] + "</option>";
          }).join("") + "</select></td>" +
        "<td><input class='p-exp' type='date' aria-label='مهلت استفاده' value='" + esc(p.expires_at ? String(p.expires_at).slice(0, 10) : "") + "'></td>" +
        "<td><input class='p-note' type='text' aria-label='یادداشت دستگاه' placeholder='یادداشت' value='" + esc(p.note || "") + "'></td>" +
        "<td><button class='btn btn-ghost btn-small p-save' type='button'>ذخیره</button></td>";
      tr.querySelector(".p-save").addEventListener("click", async function () {
        var btn = tr.querySelector(".p-save");
        btn.disabled = true;
        msg("devMsg", "در حال ذخیره…", "");
        try {
          var exp = tr.querySelector(".p-exp").value;
          var payload = {
            device_id: d.device_id,
            status: tr.querySelector(".p-status").value,
            expires_at: exp ? exp + "T23:59:59Z" : null,
            note: tr.querySelector(".p-note").value,
            updated_at: new Date().toISOString()
          };
          var res = await sb.from("lpr_device_policy").upsert(payload);
          if (res.error) throw res.error;
          policyCache[d.device_id] = payload;
          updateStats();
          msg("devMsg", "ذخیره شد ✓ — دستگاه تا چند دقیقه دیگر وضعیت را می‌گیرد", "success");
        } catch (e) {
          msg("devMsg", "خطا در ذخیره: " + errorText(e), "error");
        } finally { btn.disabled = false; }
      });
      tbody.appendChild(tr);
    });
    var sel = $("cmdDev");
    var previous = sel.value;
    sel.innerHTML = devicesCache.length ? devicesCache.map(function (d) {
      var id = String(d.device_id || "");
      return "<option value='" + esc(id) + "'>" + esc(d.hostname || id.slice(0, 8)) + "</option>";
    }).join("") : '<option value="">دستگاهی ثبت نشده</option>';
    if (previous && devicesCache.some(function (d) { return d.device_id === previous; })) sel.value = previous;
  }

  async function loadDevices() {
    msg("devMsg", "در حال به‌روزرسانی…", "");
    try {
      var devRes = await sb.from("lpr_devices").select("*").order("last_seen", { ascending: false });
      var polRes = await sb.from("lpr_device_policy").select("*");
      if (devRes.error) throw devRes.error;
      if (polRes.error) throw polRes.error;
      devicesCache = devRes.data || [];
      policyCache = {};
      (polRes.data || []).forEach(function (p) { policyCache[p.device_id] = p; });
      renderDevices();
      updateStats();
      msg("devMsg", devicesCache.length ? devicesCache.length + " دستگاه · آخرین به‌روزرسانی " + faTime(new Date().toISOString()) : "هنوز دستگاهی ثبت نشده است", "success");
    } catch (e) {
      msg("devMsg", "خطا در خواندن دستگاه‌ها: " + errorText(e), "error");
    }
  }
  $("btnRefreshDevices").addEventListener("click", loadDevices);

  $("btnUpdateNow").addEventListener("click", async function () {
    var dev = $("cmdDev").value;
    if (!dev) { msg("cmdMsg", "ابتدا یک دستگاه را انتخاب کنید", "error"); return; }
    var btn = $("btnUpdateNow");
    btn.disabled = true;
    msg("cmdMsg", "در حال ثبت دستور…", "");
    try {
      var res = await sb.from("lpr_device_commands").insert({ device_id: dev, command: "UPDATE_NOW" });
      if (res.error) throw res.error;
      msg("cmdMsg", "دستور ثبت شد ✓ — دستگاه تا یک دقیقه بررسی و اعمال می‌کند", "success");
    } catch (e) { msg("cmdMsg", "خطا: " + errorText(e), "error"); }
    finally { btn.disabled = false; }
  });

  $("btnUpdateAll").addEventListener("click", async function () {
    if (!devicesCache.length) { msg("cmdMsg", "دستگاهی برای به‌روزرسانی نیست", "error"); return; }
    if (!confirm("به‌روزرسانی همهٔ " + devicesCache.length + " دستگاه؟ دوربین و راهبند هر دستگاه چند ثانیه خاموش می‌شود.")) return;
    var btn = $("btnUpdateAll");
    btn.disabled = true;
    msg("cmdMsg", "در حال ثبت دستور برای همهٔ دستگاه‌ها…", "");
    try {
      var rows = devicesCache.map(function (d) { return { device_id: d.device_id, command: "UPDATE_ALL" }; });
      var res = await sb.from("lpr_device_commands").insert(rows);
      if (res.error) throw res.error;
      msg("cmdMsg", "دستور برای " + rows.length + " دستگاه ثبت شد ✓", "success");
    } catch (e) { msg("cmdMsg", "خطا: " + errorText(e), "error"); }
    finally { btn.disabled = false; }
  });

  /* ── قفل سراسری: دو گزینهٔ مستقیم، بدون منوی انتخاب ────────────────── */
  function renderGlobal() {
    var locked = globalCache.status === "locked";
    $("gStatus").value = globalCache.status || "active";
    $("gNote").value = globalCache.note || "";
    setText("gStatusBadge", locked ? "قفل سراسری" : "فعال");
    $("gStatusBadge").className = "pill " + (locked ? "pill-danger" : "pill-success");
    setText("gStateTitle", locked ? "قفل سراسری فعال است" : "قفل سراسری غیرفعال است");
    setText("gStateDescription", globalCache.note || (locked ? "همهٔ نصب‌ها صفحهٔ قفل را می‌بینند و راهبند غیرفعال است." : "سامانه بدون قفل سراسری کار می‌کند."));
    setText("gStatusIcon", locked ? "⛔" : "✓");
    setText("gUpdatedAt", globalCache.updated_at ? faTime(globalCache.updated_at) : "—");
    $("globalStatusCard").classList.toggle("locked", locked);
    updateStats();
  }

  async function loadGlobal() {
    try {
      var res = await sb.from("lpr_global_policy").select("*").eq("id", "global");
      if (res.error) throw res.error;
      var row = (res.data || [])[0];
      globalCache = row || { status: "active", note: "", updated_at: null };
      renderGlobal();
    } catch (e) { msg("gMsg", "خطا در خواندن قفل سراسری: " + errorText(e), "error"); }
  }

  async function saveGlobal(status) {
    if (status === "locked" && !confirm("همهٔ دستگاه‌ها قفل شوند؟ صفحهٔ قفل نمایش داده می‌شود و راهبند غیرفعال می‌شود.")) return;
    var buttons = [$("btnGlobalLocked"), $("btnGlobalSave")];
    buttons.forEach(function (b) { b.disabled = true; });
    msg("gMsg", "در حال اعمال روی همهٔ دستگاه‌ها…", "");
    try {
      var payload = { id: "global", status: status, note: $("gNote").value.trim(), updated_at: new Date().toISOString() };
      var res = await sb.from("lpr_global_policy").upsert(payload);
      if (res.error) throw res.error;
      globalCache = payload;
      renderGlobal();
      msg("gMsg", status === "locked" ? "قفل سراسری ثبت شد ✓ — دستگاه‌ها تا چند دقیقه دیگر اعمال می‌کنند" : "همهٔ دستگاه‌ها باز شدند ✓", "success");
    } catch (e) { msg("gMsg", "خطا: " + errorText(e), "error"); }
    finally { buttons.forEach(function (b) { b.disabled = false; }); }
  }
  $("btnGlobalLocked").addEventListener("click", function () { saveGlobal("locked"); });
  $("btnGlobalSave").addEventListener("click", function () { saveGlobal("active"); });

  /* ── جست‌وجوی پلاک: normalization + جست‌وجوی خودکار ─────────────────── */
  function renderSearch(rows) {
    if (!rows.length) {
      $("qResult").innerHTML = '<div class="empty-state"><span aria-hidden="true">⌕</span><strong>چیزی پیدا نشد</strong><small>پلاک دیگری را امتحان کنید یا رخدادهای جدید را ببینید.</small></div>';
      msg("qMsg", "نتیجه‌ای برای این پلاک پیدا نشد", "");
      return;
    }
    var byKey = {};
    rows.forEach(function (r) {
      var k = canonicalPlate(r.plate_key) || normPlate(r.plate_key) || r.plate_key || r.plate || "";
      if (!byKey[k]) byKey[k] = { count: 0, rows: [], plate: r.plate };
      byKey[k].count += 1;
      if (byKey[k].rows.length < 20) byKey[k].rows.push(r);
    });
    var keys = Object.keys(byKey);
    $("qResult").innerHTML = keys.map(function (k) {
      var g = byKey[k];
      var latest = g.rows[0];
      var details = g.rows.map(function (r) {
        return "<tr><td>" + esc(faTime(r.ts)) + "</td><td>" + plateStatus(r.status) + "</td><td>" + esc(directionLabel(r.direction)) + "</td><td>" + esc(r.camera || "—") + "</td><td>" + esc(r.hostname || "—") + "</td><td><code>" + esc(r.app_version || "?") + "</code></td></tr>";
      }).join("");
      return '<article class="result-card">' +
        '<div class="result-head"><div><div class="plate-title">' + esc(g.plate || k) + '</div><div class="hint" dir="ltr">' + esc(k) + '</div></div><span class="result-count">' + g.count + ' رد</span></div>' +
        '<div class="result-summary"><span>آخرین تردد: ' + esc(faTime(latest.ts)) + '</span><span>دستگاه: ' + esc(latest.hostname || "—") + '</span><span>دوربین: ' + esc(latest.camera || "—") + '</span></div>' +
        '<details><summary>دیدن رکوردها</summary><div class="table-wrap"><table><thead><tr><th>زمان</th><th>وضعیت</th><th>جهت</th><th>دوربین</th><th>دستگاه</th><th>نسخه</th></tr></thead><tbody>' + details + '</tbody></table></div></details></article>';
    }).join("");
    msg("qMsg", rows.length + " رخداد در " + keys.length + " پلاک (سقف ۳۰۰)", "success");
  }

  async function runSearch() {
    var raw = $("qPlate").value;
    var q = normPlate(raw);
    var sequence = ++searchSequence;
    if (!q) {
      $("qResult").innerHTML = "";
      msg("qMsg", "پلاک را بنویسید یا بچسبانید", "error");
      return;
    }
    if (q.length < 2) {
      msg("qMsg", "برای جست‌وجو حداقل ۲ کاراکتر وارد کنید", "error");
      return;
    }
    msg("qMsg", "در حال جست‌وجو…", "");
    try {
      /* Supabase OR syntax: field.ilike.%value%. Two columns and canonical
         forms are covered; searching both stored fields also tolerates older
         events created before the canonical lookup field was populated. */
      var patterns = searchPatterns(raw);
      if (!patterns.length) patterns = ["plate_key.ilike.%" + q + "%", "plate.ilike.%" + q + "%"];
      var res = await sb.from("lpr_events").select("*").or(patterns.join(","))
        .order("ts", { ascending: false }).limit(300);
      if (sequence !== searchSequence) return;
      if (res.error) throw res.error;
      renderSearch(res.data || []);
    } catch (e) {
      if (sequence === searchSequence) msg("qMsg", "خطا در جست‌وجو: " + errorText(e), "error");
    }
  }
  $("searchForm").addEventListener("submit", function (e) {
    e.preventDefault();
    clearTimeout(searchTimer);
    runSearch();
  });
  $("qPlate").addEventListener("input", function () {
    $("btnClearSearch").hidden = !$("qPlate").value;
    clearTimeout(searchTimer);
    /* Invalidate an in-flight request as soon as the input changes, not only
       when the next debounced request starts. */
    searchSequence += 1;
    if (canonicalPlate($("qPlate").value) || normPlate($("qPlate").value).length >= 2) {
      searchTimer = setTimeout(runSearch, 450);
    } else {
      $("qResult").innerHTML = "";
      msg("qMsg", "", "");
    }
  });
  $("btnClearSearch").addEventListener("click", function () {
    clearTimeout(searchTimer);
    searchSequence += 1;
    $("qPlate").value = "";
    $("btnClearSearch").hidden = true;
    $("qResult").innerHTML = '<div class="empty-state"><span aria-hidden="true">⌕</span><strong>پلاک را اینجا جست‌وجو کنید</strong><small>تعداد رد شدن، دستگاه و زمان را یکجا ببینید.</small></div>';
    msg("qMsg", "", "");
    $("qPlate").focus();
  });

  async function loadEvents() {
    try {
      var res = await sb.from("lpr_events").select("*").order("ts", { ascending: false }).limit(40);
      if (res.error) throw res.error;
      var rows = res.data || [];
      $("evTable").querySelector("tbody").innerHTML = rows.map(function (r) {
        return "<tr><td>" + esc(faTime(r.ts)) + "</td><td dir='ltr'><strong>" + esc(r.plate || r.plate_key || "—") + "</strong></td><td>" + plateStatus(r.status) + "</td><td>" + esc(directionLabel(r.direction)) + "</td><td>" + esc(r.camera || "—") + "</td><td>" + esc(r.hostname || "—") + "</td></tr>";
      }).join("") || '<tr><td colspan="6" class="empty-cell">هنوز رخدادی نرسیده است.</td></tr>';
      msg("evMsg", rows.length ? rows.length + " رخداد اخیر" : "", "success");
    } catch (e) {
      msg("evMsg", "خطا در خواندن رخدادها: " + errorText(e), "error");
    }
  }
  $("btnRefreshEvents").addEventListener("click", loadEvents);

  boot();
})();
