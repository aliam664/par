/* مرکز کنترل ایران‌پلاک — پنل استاتیک روی GitHub Pages + Supabase Auth/RLS */
(function () {
  "use strict";
  var cfg = window.PANEL_CONFIG || {};
  if (!cfg.supabaseUrl || cfg.supabaseUrl === "PATCH-ME") {
    document.getElementById("loginMsg").textContent =
      "پیکربندی انجام نشده — فایل config.js را با آدرس و کلید Supabase پر کنید.";
  }
  var sb = window.supabase.createClient(cfg.supabaseUrl, cfg.supabaseAnonKey);
  var $ = function (id) { return document.getElementById(id); };
  var FA_STATUS = { 0: "غیرمجاز", 1: "مجاز", 2: "ثبت‌نشده" };

  function msg(id, text, bad) {
    var el = $(id);
    el.textContent = text || "";
    el.style.color = bad ? "var(--bad)" : "var(--mut)";
  }
  function faTime(iso) {
    if (!iso) return "";
    try { return new Date(iso).toLocaleString("fa-IR"); } catch (e) { return iso; }
  }
  function normPlate(s) {
    var fa = "۰۱۲۳۴۵۶۷۸۹", ar = "٠١٢٣٤٥٦٧٨٩";
    return String(s || "").trim().replace(/[۰-۹]/g, function (c) { return String(fa.indexOf(c)); })
      .replace(/[٠-٩]/g, function (c) { return String(ar.indexOf(c)); })
      .replace(/\s+/g, "").toUpperCase();
  }

  /* ── احراز هویت ─────────────────────────────────────────────────────────── */
  function showApp(on) {
    $("login").style.display = on ? "none" : "block";
    $("app").style.display = on ? "block" : "none";
  }
  $("btnLogin").addEventListener("click", async function () {
    $("btnLogin").disabled = true;
    msg("loginMsg", "در حال ورود…");
    try {
      var res = await sb.auth.signInWithPassword({
        email: $("email").value.trim(), password: $("pass").value
      });
      if (res.error) { msg("loginMsg", res.error.message, true); return; }
      $("pass").value = "";
      await boot();
    } finally { $("btnLogin").disabled = false; }
  });
  $("btnLogout").addEventListener("click", function () { sb.auth.signOut(); showApp(false); });
  sb.auth.onAuthStateChange(function (evt) { if (evt === "SIGNED_OUT") showApp(false); });

  /* ── تب‌ها ──────────────────────────────────────────────────────────────── */
  document.querySelectorAll(".tabs button").forEach(function (b) {
    b.addEventListener("click", function () {
      document.querySelectorAll(".tabs button").forEach(function (x) { x.classList.remove("on"); });
      b.classList.add("on");
      ["devices", "global", "search"].forEach(function (t) {
        $("tab-" + t).style.display = (t === b.dataset.t) ? "block" : "none";
      });
    });
  });

  /* ── دستگاه‌ها ──────────────────────────────────────────────────────────── */
  var devicesCache = [];
  async function loadDevices() {
    msg("devMsg", "در حال خواندن…");
    var devs, pols;
    try {
      devs = (await sb.from("lpr_devices").select("*").order("last_seen", { ascending: false })).data || [];
      pols = (await sb.from("lpr_device_policy").select("*")).data || [];
    } catch (e) { msg("devMsg", "خطا در خواندن: " + e.message, true); return; }
    var polMap = {};
    (pols || []).forEach(function (p) { polMap[p.device_id] = p; });
    var tbody = $("devTable").querySelector("tbody");
    tbody.innerHTML = "";
    devicesCache = devs;
    (devs || []).forEach(function (d) {
      var p = polMap[d.device_id] || {};
      var online = d.last_seen && (Date.now() - new Date(d.last_seen).getTime() < 2 * 3600 * 1000);
      var tr = document.createElement("tr");
      tr.innerHTML =
        "<td>" + (d.hostname || "؟") + "</td>" +
        "<td><code>" + (d.app_version || "?") + "</code></td>" +
        "<td><code title='" + d.device_id + "'>" + String(d.device_id || "").slice(0, 8) + "…</code></td>" +
        "<td><span class='pill " + (online ? "on" : "off") + "'>" + (online ? "آنلاین" : "آفلاین") + "</span>" +
        "<div class='hint'>" + faTime(d.last_seen) + "</div></td>" +
        "<td><select class='p-status'>" +
        ["active", "locked", "suspended"].map(function (s) {
          return "<option value='" + s + "'" + (s === (p.status || "active") ? " selected" : "") + ">" + s + "</option>";
        }).join("") + "</select></td>" +
        "<td><input class='p-exp' type='date' value='" + (p.expires_at ? String(p.expires_at).slice(0, 10) : "") + "'></td>" +
        "<td><input class='p-note' value='" + (p.note || "").replace(/'/g, "&#39;") + "' placeholder='یادداشت'></td>" +
        "<td><button class='p-save'>ذخیره</button></td>";
      tr.querySelector(".p-save").addEventListener("click", async function () {
        var btn = tr.querySelector(".p-save");
        btn.disabled = true;
        try {
          var exp = tr.querySelector(".p-exp").value;
          var err;
          ({ err } = await sb.from("lpr_device_policy").upsert({
            device_id: d.device_id,
            status: tr.querySelector(".p-status").value,
            expires_at: exp ? exp + "T23:59:59Z" : null,
            note: tr.querySelector(".p-note").value,
            updated_at: new Date().toISOString()
          }));
          msg("devMsg", err ? ("خطا: " + err.message) : "ذخیره شد ✓ — دستگاه تا چند دقیقه دیگر وضعیت را می‌گیرد", !!err);
        } finally { btn.disabled = false; }
      });
      tbody.appendChild(tr);
    });
    msg("devMsg", (devs || []).length + " دستگاه");
    var sel = $("cmdDev");
    sel.innerHTML = (devs || []).map(function (d) {
      return "<option value='" + d.device_id + "'>" + (d.hostname || d.device_id.slice(0, 8)) + "</option>";
    }).join("");
  }

  $("btnUpdateNow").addEventListener("click", async function () {
    var dev = $("cmdDev").value;
    if (!dev) { msg("cmdMsg", "دستگاهی نیست", true); return; }
    var err = (await sb.from("lpr_device_commands")
      .insert({ device_id: dev, command: "UPDATE_NOW" })).error;
    msg("cmdMsg", err ? ("خطا: " + err.message) : "دستور ثبت شد ✓ — تا یک دقیقه اجرا می‌شود", !!err);
  });

  $("btnUpdateAll").addEventListener("click", async function () {
    var btn = $("btnUpdateAll");
    if (!devicesCache.length) { msg("cmdMsg", "دستگاهی نیست", true); return; }
    if (!confirm("به‌روزرسانی همهٔ " + devicesCache.length + " دستگاه؟ دوربین و راهبند هر دستگاه چند ثانیه خاموش می‌شود.")) return;
    btn.disabled = true;
    try {
      var rows = devicesCache.map(function (d) { return { device_id: d.device_id, command: "UPDATE_ALL" }; });
      var err = (await sb.from("lpr_device_commands").insert(rows)).error;
      msg("cmdMsg", err ? ("خطا: " + err.message) : ("دستور برای " + rows.length + " دستگاه ثبت شد ✓ — هر کدام تا یک دقیقه شروع می‌کنند"), !!err);
    } finally { btn.disabled = false; }
  });

  /* ── قفل سراسری ─────────────────────────────────────────────────────────── */
  async function loadGlobal() {
    var rows = (await sb.from("lpr_global_policy").select("*").eq("id", "global")).data || [];
    var row = rows[0] || {};
    $("gStatus").value = row.status || "active";
    $("gNote").value = row.note || "";
  }
  $("btnGlobalSave").addEventListener("click", async function () {
    var err = (await sb.from("lpr_global_policy").upsert({
      id: "global", status: $("gStatus").value,
      note: $("gNote").value, updated_at: new Date().toISOString()
    })).error;
    msg("gMsg", err ? ("خطا: " + err.message) : "ذخیره شد ✓ — همهٔ دستگاه‌ها تا چند دقیقه دیگر اعمال می‌کنند", !!err);
  });

  /* ── جست‌وجوی پلاک ──────────────────────────────────────────────────────── */
  $("btnSearch").addEventListener("click", async function () {
    var q = normPlate($("qPlate").value);
    if (!q) { msg("qMsg", "پلاک را بنویسید", true); return; }
    msg("qMsg", "در حال جست‌وجو…");
    var rows = (await sb.from("lpr_events")
      .select("*").ilike("plate_key", "%" + q + "%")
      .order("ts", { ascending: false }).limit(300)).data || [];
    var byKey = {};
    rows.forEach(function (r) {
      var k = r.plate_key;
      byKey[k] = byKey[k] || { count: 0, rows: [], plate: r.plate };
      byKey[k].count++;
      if (byKey[k].rows.length < 20) byKey[k].rows.push(r);
    });
    var keys = Object.keys(byKey);
    if (!keys.length) { $("qResult").innerHTML = "<p class='hint'>چیزی پیدا نشد.</p>"; msg("qMsg", ""); return; }
    var html = "";
    keys.forEach(function (k) {
      var g = byKey[k];
      html += "<h2 style='margin:10px 0 6px'>" + (g.plate || k) +
        " — <span class='pill on'>" + g.count + " رد</span></h2><table><thead><tr><th>زمان</th><th>وضعیت</th>" +
        "<th>جهت</th><th>دوربین</th><th>دستگاه</th><th>نسخه</th></tr></thead><tbody>" +
        g.rows.map(function (r) {
          return "<tr><td>" + faTime(r.ts) + "</td><td>" + (FA_STATUS[r.status] || r.status) + "</td><td>" +
            (r.direction || "-") + "</td><td>" + (r.camera || "-") + "</td><td>" +
            (r.hostname || "-") + "</td><td><code>" + (r.app_version || "?") + "</code></td></tr>";
        }).join("") + "</tbody></table>";
    });
    $("qResult").innerHTML = html;
    msg("qMsg", rows.length + " رخداد (سقف ۳۰۰)");
  });
  $("qPlate").addEventListener("keydown", function (e) { if (e.key === "Enter") $("btnSearch").click(); });

  async function loadEvents() {
    var rows = (await sb.from("lpr_events")
      .select("*").order("ts", { ascending: false }).limit(40)).data || [];
    $("evTable").querySelector("tbody").innerHTML = (rows || []).map(function (r) {
      return "<tr><td>" + faTime(r.ts) + "</td><td dir='ltr'>" + (r.plate_key || "") + "</td><td>" +
        (FA_STATUS[r.status] || r.status) + "</td><td>" + (r.direction || "-") + "</td><td>" +
        (r.camera || "-") + "</td><td>" + (r.hostname || "-") + "</td></tr>";
    }).join("") || "<tr><td colspan='6' class='hint'>هنوز رخدادی نرسیده است.</td></tr>";
  }
  $("btnRefreshEvents").addEventListener("click", loadEvents);

  /* ── شروع ──────────────────────────────────────────────────────────────── */
  async function boot() {
    var sess = (await sb.auth.getSession()).data.session;
    if (!sess) { showApp(false); return; }
    showApp(true);
    await Promise.all([loadDevices(), loadGlobal(), loadEvents()]);
    setInterval(loadDevices, 120000);
  }
  boot();
})();
