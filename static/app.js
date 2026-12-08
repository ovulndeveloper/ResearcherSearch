/* Researcher panel — vanilla JS, no build step. */

const $ = (sel, root = document) => root.querySelector(sel);
const $$ = (sel, root = document) => [...root.querySelectorAll(sel)];

const escapeHtml = (value) => String(value ?? "").replace(/[&<>"']/g, (c) => ({
  "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;",
}[c]));

const state = {
  tab: "dashboard",
  page: 0,
  pageSize: 50,
  total: 0,
  dsPage: 0,
  dsPageSize: 50,
  dsTotal: 0,
  lastDork: null,
  settings: {},
  categories: [],
  languages: [],
  filters: { q: "", category: "all", language: "all", status: "all", viewed: "all", min_rank: 0, sort: "rank" },
  currentSite: null,
  pollTimer: null,
};

/* ------------------------------------------------------------------ helpers */
async function api(path, options = {}) {
  const res = await fetch(path, {
    headers: { "Content-Type": "application/json" },
    ...options,
  });
  const data = await res.json().catch(() => ({}));
  if (!res.ok) throw new Error(data.error || `HTTP ${res.status}`);
  return data;
}

function toast(message, kind = "") {
  const el = document.createElement("div");
  el.className = `toast ${kind}`;
  el.textContent = message;
  $("#toasts").appendChild(el);
  setTimeout(() => {
    el.style.opacity = "0";
    el.style.transition = "opacity .25s";
    setTimeout(() => el.remove(), 260);
  }, 4200);
}

const timeAgo = (iso) => {
  if (!iso) return "—";
  const then = new Date(iso).getTime();
  if (Number.isNaN(then)) return "—";
  const diff = Math.max(0, Date.now() - then) / 1000;
  if (diff < 60) return "just now";
  if (diff < 3600) return `${Math.floor(diff / 60)}m ago`;
  if (diff < 86400) return `${Math.floor(diff / 3600)}h ago`;
  if (diff < 604800) return `${Math.floor(diff / 86400)}d ago`;
  return new Date(iso).toLocaleDateString();
};

const hueFor = (text) => {
  let h = 0;
  for (const ch of String(text)) h = (h * 31 + ch.charCodeAt(0)) % 360;
  return h;
};

function categoryChip(name) {
  const hue = hueFor(name);
  return `<span class="chip" style="background:hsla(${hue},70%,60%,.10);border-color:hsla(${hue},70%,60%,.30);color:hsl(${hue},75%,72%)">${escapeHtml(name)}</span>`;
}

function rankPill(rank) {
  const value = Number(rank) || 0;
  const color = value >= 70 ? "var(--accent)" : value >= 40 ? "var(--accent-2)" : "var(--muted)";
  return `<span class="rank-pill"><span class="rank-bar"><i style="width:${value}%;background:${color}"></i></span>${value}</span>`;
}

const seenBox = (viewed) =>
  `<span class="seen-box ${viewed ? "seen" : "unseen"}" title="${viewed ? "viewed" : "not viewed yet"}"></span>`;

const reduceMotion = () => window.matchMedia("(prefers-reduced-motion: reduce)").matches;

function animateNumber(el, target) {
  if (!el) return;
  const to = Number(target) || 0;
  const from = Number(el.dataset.value ?? 0);
  el.dataset.value = to;
  if (from === to || reduceMotion()) {
    el.textContent = Number.isInteger(to) ? to : to.toFixed(1);
    return;
  }
  const started = performance.now();
  const duration = 550;
  const step = (now) => {
    const t = Math.min(1, (now - started) / duration);
    const eased = 1 - Math.pow(1 - t, 3);
    const value = from + (to - from) * eased;
    el.textContent = Number.isInteger(to) ? Math.round(value) : value.toFixed(1);
    if (t < 1) requestAnimationFrame(step);
  };
  requestAnimationFrame(step);
}

/* --------------------------------------------------------------------- tabs */
function switchTab(name) {
  state.tab = name;
  $$(".tab").forEach((t) => t.classList.toggle("active", t.dataset.tab === name));
  $$(".view").forEach((v) => v.classList.toggle("active", v.id === `view-${name}`));
  if (name === "sites") loadSites();
  if (name === "bookmarks") loadBookmarks();
  if (name === "dorksites") loadDorkSites();
  if (name === "settings") loadSettings();
  if (name === "categories") loadCategories();
  if (name === "discover") loadJobs();
  if (name === "engines") { loadEngines(); loadProxies(); }
  if (name === "dashboard") loadStats();
}

/* -------------------------------------------------------------------- stats */
async function loadStats() {
  try {
    const data = await api("/api/stats");
    state.languages = data.languages || [];
    animateNumber($('[data-stat="total"]'), data.total);
    animateNumber($('[data-stat="ready"]'), data.ready);
    animateNumber($('[data-stat="avg_rank"]'), data.avg_rank);
    animateNumber($('[data-stat="failed"]'), data.failed);

    const maxCat = Math.max(1, ...(data.categories || []).map((c) => c.n));
    const bars = (data.categories || []).slice(0, 12).map((c) => `
      <div class="bar-row">
        <span class="name" title="${escapeHtml(c.category)}">${escapeHtml(c.category)}</span>
        <span class="bar-track"><i class="bar-fill" style="width:${Math.round((c.n / maxCat) * 100)}%"></i></span>
        <span class="num">${c.n}</span>
      </div>`).join("");
    $("#cat-bars").innerHTML = bars || '<p class="empty">No data yet.</p>';

    $("#lang-chips").innerHTML = (data.languages || []).length
      ? data.languages.map((l) => `<span class="chip solid">${escapeHtml(l.language)} · ${l.n}</span>`).join("")
      : '<p class="empty">No languages yet.</p>';

    $("#source-chips").innerHTML = (data.sources || []).length
      ? data.sources.map((s) => `<span class="chip">${escapeHtml(s.source)} · ${s.n}</span>`).join("")
      : '<p class="empty">No sources yet.</p>';

    renderJobs($("#jobs-list"), data.recent_jobs || []);
    renderJobs($("#jobs-full"), data.recent_jobs || []);

    syncSelect($("#f-language"), "All languages", (data.languages || []).map((l) => l.language));
  } catch (err) {
    toast(err.message, "err");
  }
}

/* --------------------------------------------------------------------- jobs */
const JOB_LABELS = { discovery: "discovery", rescan: "re-scan", reclassify: "re-classify", enginetest: "engine check", proxytest: "proxy test", proxyfetch: "proxy fetch" };

function renderJobs(container, jobs) {
  if (!container) return;
  if (!jobs.length) {
    container.innerHTML = '<p class="empty">No jobs yet.</p>';
    return;
  }
  container.innerHTML = jobs.map((job) => `
    <div class="job">
      <span class="jkind">${escapeHtml(JOB_LABELS[job.kind] || job.kind)}</span>
      <span class="jstate ${escapeHtml(job.status)}">${escapeHtml(job.status)}</span>
      <span class="jmsg" title="${escapeHtml(job.message || "")}">${escapeHtml(job.message || "—")}${job.total ? ` (${job.done}/${job.total})` : ""}</span>
      <span class="jtime">${escapeHtml(timeAgo(job.created_at))}</span>
    </div>`).join("");
}

async function loadJobs() {
  try {
    const jobs = await api("/api/jobs");
    renderJobs($("#jobs-list"), jobs);
    renderJobs($("#jobs-full"), jobs);
  } catch (err) {
    toast(err.message, "err");
  }
}

async function clearJobs() {
  if (!confirm("Delete the job history?\n\nRunning jobs are kept.")) return;
  try {
    const res = await api("/api/jobs", {
      method: "DELETE",
      body: JSON.stringify({ keep_running: true }),
    });
    toast(`${res.deleted} job(s) deleted`, "ok");
    loadJobs();
    loadStats();
  } catch (err) {
    toast(err.message, "err");
  }
}

/* ------------------------------------------------------------------ engines */
async function loadEngines() {
  try {
    const data = await api("/api/engines");
    const labels = window.ENGINE_LABELS || {};
    const byEngine = {};
    (data.engines || []).forEach((s) => { byEngine[s.engine] = s; });

    $("#engine-cards").innerHTML = Object.keys(labels).map((key) => {
      const s = byEngine[key];
      const status = s ? (s.last_status || "ok") : "idle";
      const last = s ? timeAgo(s.last_run) : "never checked";
      return `
        <div class="engine-card">
          <div class="ec-head">
            <span class="ec-dot ${status}"></span>
            <strong>${escapeHtml(labels[key])}</strong>
            <span class="ec-state">${s ? escapeHtml(status) : "idle"}</span>
          </div>
          <div class="ec-nums">
            <div><b>${s ? s.runs : 0}</b><small>checks</small></div>
            <div><b>${s ? s.results : 0}</b><small>found</small></div>
            <div><b>${s ? s.saved : 0}</b><small>saved</small></div>
            <div><b>${s ? s.errors : 0}</b><small>errors</small></div>
          </div>
          <div class="ec-last" title="${s && s.last_error ? escapeHtml(s.last_error) : ""}">${last}${s && s.last_error ? " · " + escapeHtml(String(s.last_error).slice(0, 46)) : ""}</div>
        </div>`;
    }).join("");

    const rows = data.runs || [];
    $("#engine-runs").innerHTML = rows.length ? rows.map((r) => {
      const cls = r.status === "ok" ? "ready" : (r.status === "empty" || r.status === "blocked") ? "blocked" : "failed";
      return `
      <tr title="${escapeHtml(r.error || "")}">
        <td><span class="chip">${escapeHtml(labels[r.engine] || r.engine)}</span></td>
        <td class="hint">${escapeHtml((r.query || "").slice(0, 90))}</td>
        <td>${r.results}</td>
        <td><strong style="color:var(--accent)">${r.new_sites}</strong></td>
        <td><span class="status ${cls}">${escapeHtml(r.status)}</span></td>
        <td class="hint">${escapeHtml(timeAgo(r.created_at))}</td>
      </tr>`;
    }).join("") : '<tr><td colspan="6" class="empty">No engine checks yet.</td></tr>';
  } catch (err) {
    toast(err.message, "err");
  }
}

/* ------------------------------------------------------------------- proxies */
async function loadProxies() {
  try {
    const data = await api("/api/proxies");
    const list = $("#proxy-list");
    $("#proxy-summary").textContent =
      `${data.total} configured · ${data.alive} healthy · ` +
      (data.proxy_only ? "proxy-only mode" : "direct first") + ` · ${data.attempts} retries`;

    if (!data.proxies.length) {
      list.innerHTML = `<p class="empty">No proxies yet. Add one above or fetch the free lists — blocked engines (Baidu, Mojeek, SearXNG…) will then be retried through them.</p>`;
      return;
    }
    list.innerHTML = data.proxies.map((p) => {
      const dead = p.enabled ? (p.failures > p.successes ? "dead" : "ok") : "off";
      const cooling = p.cooldown > 0 ? ` · cooldown ${p.cooldown}s` : "";
      return `
      <div class="proxy-row" data-url="${escapeHtml(p.url)}">
        <span class="ec-dot ${dead === "ok" ? "ok" : dead === "dead" ? "error" : "idle"}"></span>
        <code class="proxy-url">${escapeHtml(p.url)}</code>
        <span class="proxy-stat">${p.successes} ok / ${p.failures} fail${p.latency_ms ? " · " + p.latency_ms + " ms" : ""}${cooling}</span>
        <button class="btn tiny ghost proxy-toggle">${p.enabled ? "Disable" : "Enable"}</button>
        <button class="btn tiny ghost proxy-remove">Remove</button>
      </div>`;
    }).join("");
  } catch (err) {
    toast(err.message, "err");
  }
}

/* -------------------------------------------------------------------- sites */
function filterParams(extra = {}) {
  const p = new URLSearchParams();
  const f = state.filters;
  if (f.q) p.set("q", f.q);
  if (f.category !== "all") p.set("category", f.category);
  if (f.language !== "all") p.set("language", f.language);
  if (f.status !== "all") p.set("status", f.status);
  if (f.viewed !== "all") p.set("viewed", f.viewed === "viewed" ? 1 : 0);
  if (f.min_rank) p.set("min_rank", f.min_rank);
  p.set("sort", f.sort);
  Object.entries(extra).forEach(([k, v]) => p.set(k, v));
  return p;
}

async function loadSites() {
  try {
    // Bookmarked sites live only in the Bookmarks tab.
    const params = filterParams({ limit: state.pageSize, offset: state.page * state.pageSize, bookmarked: 0 });
    const data = await api(`/api/sites?${params}`);
    state.total = data.total;
    const body = $("#sites-body");

    if (!data.rows.length) {
      body.innerHTML = '<tr><td colspan="8" class="empty">No sites found — run Discover or clear the filters.</td></tr>';
    } else {
      body.innerHTML = data.rows.map((row, i) => `
        <tr data-id="${row.id}" style="--i:${i}">
          <td>
            <div class="domain">${escapeHtml(row.domain)}</div>
            <div class="tagline-line">${escapeHtml(row.tagline || row.title || "—")}</div>
          </td>
          <td>${seenBox(row.viewed)}</td>
          <td>${categoryChip(row.category)}</td>
          <td><span class="chip">${escapeHtml(row.language || "?")}</span></td>
          <td>${rankPill(row.rank)}</td>
          <td><span class="status ${escapeHtml(row.status)}">${escapeHtml(row.status)}</span></td>
          <td class="hint">${escapeHtml(timeAgo(row.last_checked))}</td>
          <td>
            <div class="row-actions">
              <button class="btn ghost small" data-act="open">Open</button>
              <button class="btn ghost small" data-act="bookmark" title="${row.bookmarked ? "Remove bookmark" : "Bookmark"}">${row.bookmarked ? "★" : "☆"}</button>
              <button class="btn ghost small" data-act="rescan" title="Re-scan">↻</button>
            </div>
          </td>
        </tr>`).join("");
    }

    const from = data.total ? state.page * state.pageSize + 1 : 0;
    const to = Math.min(data.total, (state.page + 1) * state.pageSize);
    $("#page-info").textContent = data.total ? `${from}–${to} of ${data.total}` : "0 results";
    $("#prev-page").disabled = state.page === 0;
    $("#next-page").disabled = (state.page + 1) * state.pageSize >= data.total;
  } catch (err) {
    toast(err.message, "err");
  }
}

/* -------------------------------------------------------------- dork sites */
async function loadDorkSites() {
  try {
    const params = new URLSearchParams({ limit: state.dsPageSize, offset: state.dsPage * state.dsPageSize });
    const q = $("#ds-q").value.trim();
    if (q) params.set("q", q);
    const data = await api(`/api/dork-sites?${params}`);
    state.dsTotal = data.total;
    $("#ds-count").textContent = `${data.total} saved URL(s)`;
    const body = $("#ds-body");
    if (!data.rows.length) {
      body.innerHTML = '<tr><td colspan="6" class="empty">No dork sites saved yet.</td></tr>';
    } else {
      body.innerHTML = data.rows.map((row, i) => `
        <tr data-id="${row.id}" style="--i:${i}">
          <td><a class="domain" href="${escapeHtml(row.url)}" target="_blank" rel="noopener noreferrer" title="${escapeHtml(row.url)}">${escapeHtml(row.url)}</a></td>
          <td class="hint">${escapeHtml(row.host)}</td>
          <td>${row.dork ? `<span class="chip">${escapeHtml(row.dork)}</span>` : '<span class="hint">—</span>'}</td>
          <td class="hint">${escapeHtml(row.engine || "—")}</td>
          <td class="hint">${escapeHtml(timeAgo(row.created_at))}</td>
          <td>
            <div class="row-actions">
              <button class="btn ghost small" data-act="copy">Copy</button>
              <button class="btn ghost small" data-act="delete">Delete</button>
            </div>
          </td>
        </tr>`).join("");
    }
    const from = data.total ? state.dsPage * state.dsPageSize + 1 : 0;
    const to = Math.min(data.total, (state.dsPage + 1) * state.dsPageSize);
    $("#ds-page-info").textContent = data.total ? `${from}–${to} of ${data.total}` : "0 results";
    $("#ds-prev").disabled = state.dsPage === 0;
    $("#ds-next").disabled = (state.dsPage + 1) * state.dsPageSize >= data.total;
  } catch (err) {
    toast(err.message, "err");
  }
}

/* --------------------------------------------------------------- settings */
async function loadSettings() {
  try {
    const data = await api("/api/settings");
    state.settings = data.settings || {};
    $$("[data-setting]").forEach((el) => {
      const value = state.settings[el.dataset.setting];
      if (value === undefined) return;
      if (el.type === "checkbox") el.checked = value === "1";
      else el.value = value;
    });
    const c = data.counts || {};
    $("#s-data-info").textContent =
      `${c.sites || 0} sites · ${c.jobs || 0} jobs · ${c.dork_sites || 0} dork sites · ${Math.round((data.db_size || 0) / 1024)} KB`;
    $("#s-db-path").textContent = `Database: ${data.db_path}`;
  } catch (err) {
    toast(err.message, "err");
  }
}

function applyDiscoverDefaults() {
  const s = state.settings || {};
  const engines = String(s.RESEARCHER_DEFAULT_ENGINES || "").split(",").map((e) => e.trim()).filter(Boolean);
  if (engines.length) $$(".engine").forEach((box) => { box.checked = engines.includes(box.value); });
  if (s.RESEARCHER_DEFAULT_PER_QUERY) $("#d-limit").value = s.RESEARCHER_DEFAULT_PER_QUERY;
  if (s.RESEARCHER_DEFAULT_MAX_SITES) $("#d-max").value = s.RESEARCHER_DEFAULT_MAX_SITES;
  if (s.RESEARCHER_DEFAULT_PAGES) $("#d-pages").value = s.RESEARCHER_DEFAULT_PAGES;
  if (s.RESEARCHER_DEFAULT_REGION) $("#d-region").value = s.RESEARCHER_DEFAULT_REGION;
  if (s.RESEARCHER_SKIP_LIST_PAGES !== undefined) $("#d-skip-lists").checked = s.RESEARCHER_SKIP_LIST_PAGES === "1";
}

/* --------------------------------------------------------------- bookmarks */
async function loadBookmarks() {
  try {
    const data = await api("/api/sites?bookmarked=1&sort=new&limit=300");
    if ($("#bm-count")) $("#bm-count").textContent = `${data.total} bookmarked`;
    const body = $("#bm-body");
    if (!body) return;
    if (!data.rows.length) {
      body.innerHTML = '<tr><td colspan="6" class="empty">No bookmarks yet. Add one above.</td></tr>';
      return;
    }
    body.innerHTML = data.rows.map((row, i) => `
      <tr data-id="${row.id}" style="--i:${i}">
        <td>
          <div class="domain">${escapeHtml(row.domain)}</div>
          <div class="tagline-line">${escapeHtml(row.tagline || row.title || "—")}</div>
        </td>
        <td>${categoryChip(row.category)}</td>
        <td>${rankPill(row.rank)}</td>
        <td>${seenBox(row.viewed)}</td>
        <td class="hint">${escapeHtml(timeAgo(row.last_checked))}</td>
        <td>
          <div class="row-actions">
            <button class="btn ghost small" data-act="open">Open</button>
            <button class="btn ghost small" data-act="unbookmark" title="Remove bookmark">★</button>
          </div>
        </td>
      </tr>`).join("");
  } catch (err) {
    toast(err.message, "err");
  }
}

/* --------------------------------------------------------------- categories */
async function loadCategories() {
  try {
    state.categories = await api("/api/categories");
    syncSelect($("#f-category"), "All categories", state.categories.map((c) => c.name));
    syncSelect($("#d-category"), null, state.categories.map((c) => c.name));

    $("#cat-list").innerHTML = state.categories.map((c) => `
      <div class="cat-item">
        <span class="name">${escapeHtml(c.name)}</span>
        <span class="desc">${c.auto ? "auto-added" : escapeHtml(c.description || "")}</span>
        <span class="count">${c.count}</span>
        ${c.auto ? `<button class="icon-btn" data-del-cat="${escapeHtml(c.name)}" title="Remove category">✕</button>` : ""}
      </div>`).join("") || '<p class="empty">No categories.</p>';

    if (state.currentSite) fillDrawer(state.currentSite);
  } catch (err) {
    toast(err.message, "err");
  }
}

function syncSelect(select, allLabel, values) {
  if (!select) return;
  const current = select.value;
  const options = [];
  if (allLabel !== null) options.push(`<option value="all">${escapeHtml(allLabel)}</option>`);
  values.forEach((v) => options.push(`<option value="${escapeHtml(v)}">${escapeHtml(v)}</option>`));
  select.innerHTML = options.join("");
  if ([...select.options].some((o) => o.value === current)) select.value = current;
}

/* ------------------------------------------------------------------- drawer */
async function openSite(id) {
  try {
    const site = await api(`/api/sites/${id}`);
    state.currentSite = site;
    fillDrawer(site);
    $("#drawer").hidden = false;
    $("#drawer-backdrop").hidden = false;
    if (!site.viewed) {
      const updated = await api(`/api/sites/${id}/viewed`, { method: "POST" });
      state.currentSite = updated;
      document.querySelectorAll(`tr[data-id="${id}"] .seen-box`).forEach((box) => {
        box.classList.remove("unseen");
        box.classList.add("seen");
        box.title = "viewed";
      });
    }
  } catch (err) {
    toast(err.message, "err");
  }
}

function fillDrawer(site) {
  $("#d-domain").textContent = site.domain;
  $("#d-link").textContent = site.url || `https://${site.domain}`;
  $("#d-link").href = site.url || `https://${site.domain}`;
  $("#d-tagline").textContent = site.tagline || site.title || "No tagline found.";
  $("#d-desc").textContent = site.description || "";

  const signals = site.signals || {};
  const tech = (signals.tech || []).slice(0, 8);
  const terms = (signals.cyber_terms || []).slice(0, 8);
  $("#d-badges").innerHTML = [
    categoryChip(site.category),
    `<span class="chip">${escapeHtml(site.language || "?")}</span>`,
    site.country ? `<span class="chip">${escapeHtml(site.country)}</span>` : "",
    `<span class="chip">${escapeHtml(site.status)}</span>`,
    site.http_status ? `<span class="chip">HTTP ${site.http_status}</span>` : "",
    ...tech.map((t) => `<span class="chip">${escapeHtml(t)}</span>`),
    ...terms.map((t) => `<span class="chip solid">${escapeHtml(t)}</span>`),
  ].filter(Boolean).join("");

  $("#d-category").value = site.category;
  $("#d-rank").value = site.rank;
  $("#d-tags").value = site.tags || "";
  $("#d-notes").value = site.notes || "";
  $("#d-signals").textContent = JSON.stringify(signals, null, 2);
  const seen = site.first_seen ? new Date(site.first_seen).toLocaleString() : "—";
  const checked = site.last_checked ? new Date(site.last_checked).toLocaleString() : "—";
  $("#d-meta").textContent = `source: ${site.source || "—"} · query: ${site.query || "—"} · first seen: ${seen} · last checked: ${checked}`;
  const bookmarkBtn = $("#btn-bookmark-site");
  if (bookmarkBtn) bookmarkBtn.textContent = site.bookmarked ? "★ Bookmarked" : "☆ Bookmark";
}

function closeDrawer() {
  $("#drawer").hidden = true;
  $("#drawer-backdrop").hidden = true;
  state.currentSite = null;
}

/* ------------------------------------------------------------------- jobs */
function showProgress(job, prefix = "progress") {
  const box = $(`#${prefix}-box`);
  if (!box) return;
  box.hidden = false;
  const pct = job.total ? Math.round((job.done / job.total) * 100) : (job.status === "running" ? 8 : 100);
  $(`#${prefix}-bar`).style.width = `${Math.min(100, pct)}%`;
  $(`#${prefix}-pct`).textContent = `${Math.min(100, pct)}%`;
  $(`#${prefix}-title`).textContent =
    job.status === "done" ? "Job finished" : job.status === "error" ? "Job failed" : "Job running…";
  $(`#${prefix}-msg`).textContent = job.message || "";
  $(`#${prefix}-log`).textContent = (job.log || []).join("\n") || "(no log yet)";
}

function pollJob(jobId, prefix = "progress") {
  clearInterval(state.pollTimer);
  const tick = async () => {
    try {
      const job = await api(`/api/jobs/${jobId}`);
      showProgress(job, prefix);
      if (job.status !== "running") {
        clearInterval(state.pollTimer);
        state.pollTimer = null;
        loadStats();
        loadSites();
        loadBookmarks();
        loadEngines();
        loadProxies();
        if (job.status === "done") toast(job.message || "Job finished", "ok");
        else toast(job.message || "Job failed", "err");
      }
    } catch (err) {
      clearInterval(state.pollTimer);
      toast(err.message, "err");
    }
  };
  tick();
  state.pollTimer = setInterval(tick, 1300);
}

async function startJob(url, payload, prefix = "progress", tab = "discover") {
  try {
    const data = await api(url, { method: "POST", body: JSON.stringify(payload) });
    if (data.job_id) {
      if (tab) switchTab(tab);
      const box = $(`#${prefix}-box`);
      if (box) box.hidden = false;
      $(`#${prefix}-bar`).style.width = "4%";
      $(`#${prefix}-msg`).textContent = "Starting…";
      pollJob(data.job_id, prefix);
    }
    return data;
  } catch (err) {
    toast(err.message, "err");
    return null;
  }
}

/* ------------------------------------------------------------------- events */
function bind() {
  $$(".tab").forEach((tab) => tab.addEventListener("click", () => switchTab(tab.dataset.tab)));

  /* filters */
  let debounce;
  $("#f-q").addEventListener("input", (e) => {
    clearTimeout(debounce);
    debounce = setTimeout(() => {
      state.filters.q = e.target.value.trim();
      state.page = 0;
      loadSites();
    }, 300);
  });
  $("#f-category").addEventListener("change", (e) => { state.filters.category = e.target.value; state.page = 0; loadSites(); });
  $("#f-language").addEventListener("change", (e) => { state.filters.language = e.target.value; state.page = 0; loadSites(); });
  $("#f-status").addEventListener("change", (e) => { state.filters.status = e.target.value; state.page = 0; loadSites(); });
  $("#f-viewed").addEventListener("change", (e) => { state.filters.viewed = e.target.value; state.page = 0; loadSites(); });
  $("#f-sort").addEventListener("change", (e) => { state.filters.sort = e.target.value; state.page = 0; loadSites(); });
  $("#f-rank").addEventListener("input", (e) => {
    state.filters.min_rank = Number(e.target.value);
    $("#f-rank-out").textContent = e.target.value;
  });
  $("#f-rank").addEventListener("change", () => { state.page = 0; loadSites(); });

  $("#btn-refresh").addEventListener("click", () => { loadSites(); loadStats(); });
  $("#btn-jobs-refresh").addEventListener("click", () => { loadJobs(); loadStats(); });
  $("#btn-jobs-clear").addEventListener("click", clearJobs);
  $("#btn-jobs-clear-full").addEventListener("click", clearJobs);
  $("#btn-reclassify").addEventListener("click", () => { startJob("/api/reclassify", {}, "progress", null); });
  $("#btn-clear-sites").addEventListener("click", async () => {
    if (!confirm("Delete all sites from the database?\n\nBookmarked sites will be kept.")) return;
    const btn = $("#btn-clear-sites");
    btn.disabled = true;
    try {
      const res = await api("/api/sites/clear", {
        method: "POST",
        body: JSON.stringify({ keep_bookmarks: true }),
      });
      toast(`${res.deleted} site(s) deleted — bookmarks kept`, "ok");
      state.page = 0;
      loadSites();
      loadStats();
      loadBookmarks();
    } catch (err) {
      toast(err.message, "err");
    } finally {
      btn.disabled = false;
    }
  });
  $("#prev-page").addEventListener("click", () => { if (state.page > 0) { state.page--; loadSites(); } });
  $("#next-page").addEventListener("click", () => { state.page++; loadSites(); });

  $("#btn-export").addEventListener("click", () => {
    const params = filterParams();
    window.location.href = `/api/export.csv?${params}`;
  });

  /* site table delegation */
  $("#sites-body").addEventListener("click", async (e) => {
    const row = e.target.closest("tr[data-id]");
    if (!row) return;
    const id = Number(row.dataset.id);
    const action = e.target.dataset.act;
    if (action === "rescan") {
      e.stopPropagation();
      await startJob("/api/scan", { ids: [id] });
    } else if (action === "bookmark") {
      e.stopPropagation();
      const on = e.target.textContent.trim() !== "★";
      try {
        await api(`/api/sites/${id}/bookmark`, {
          method: "POST",
          body: JSON.stringify({ bookmarked: on }),
        });
        toast(on ? "Bookmarked" : "Bookmark removed", "ok");
        loadSites();
        loadBookmarks();
      } catch (err) {
        toast(err.message, "err");
      }
    } else {
      openSite(id);
    }
  });

  /* bookmarks */
  $("#btn-bookmark-add").addEventListener("click", async () => {
    const text = $("#bm-url").value.trim();
    if (!text) return toast("Enter a URL or domain.", "err");
    const scan = $("#bm-scan").checked;
    const data = await startJob("/api/sites", { text, scan, bookmark: true }, "bm", "bookmarks");
    if (data) {
      $("#bm-url").value = "";
      if (!data.job_id) {
        toast(`${data.added} site(s) added · ${data.bookmarked || 0} bookmark(s)`, "ok");
        loadBookmarks();
        loadSites();
      }
    }
  });

  $("#bm-body").addEventListener("click", async (e) => {
    const row = e.target.closest("tr[data-id]");
    if (!row) return;
    const id = Number(row.dataset.id);
    const action = e.target.dataset.act;
    if (action === "unbookmark") {
      e.stopPropagation();
      try {
        await api(`/api/sites/${id}/bookmark`, {
          method: "POST",
          body: JSON.stringify({ bookmarked: false }),
        });
        toast("Bookmark removed", "ok");
        loadBookmarks();
        loadSites();
      } catch (err) {
        toast(err.message, "err");
      }
    } else {
      openSite(id);
    }
  });

  /* discovery */
  $("#btn-discover").addEventListener("click", async () => {
    const queries = $("#d-queries").value.trim();
    if (!queries) return toast("Write at least one search query.", "err");
    const engines = $$(".engine:checked").map((c) => c.value);
    if (!engines.length) return toast("Select at least one search engine.", "err");
    const btn = $("#btn-discover");
    btn.disabled = true;
    await startJob("/api/discover", {
      queries,
      engines,
      per_query: Number($("#d-limit").value) || 15,
      max_sites: Number($("#d-max").value) || 300,
      region: $("#d-region").value,
      domain_filter: $("#d-domain").value.trim(),
      fetch: $("#d-fetch").checked,
      expand: $("#d-expand").checked,
      skip_list_pages: $("#d-skip-lists").checked,
      pages: $("#d-deep").checked ? Number($("#d-pages").value) || 10 : 1,
    });
    btn.disabled = false;
  });

  $("#d-deep").addEventListener("change", () => {
    $("#d-pages").disabled = !$("#d-deep").checked;
  });

  $("#btn-manual-save").addEventListener("click", async () => {
    const text = $("#m-text").value.trim();
    if (!text) return toast("Paste at least one domain.", "err");
    const data = await startJob("/api/sites", { text, scan: $("#m-scan").checked });
    if (data) {
      toast(`${data.added} domain(s) added`, "ok");
      $("#m-text").value = "";
    }
  });

  $("#btn-add-manual").addEventListener("click", () => {
    $("#m-text").focus();
    $("#m-text").scrollIntoView({ behavior: "smooth", block: "center" });
  });

  /* dork / parameter search */
  const DORK_PRESETS = [
    ["parameter URLs", "inurl:php?id="],
    ["admin pages", "inurl:admin.php"],
    ["open directories", 'intitle:"index of"'],
    ["git config", "inurl:.git/config"],
    ["wp-config", "inurl:wp-config.php"],
    ["env files", 'inurl:/.env "DB_PASSWORD"'],
    ["phpinfo", 'intitle:"phpinfo()"'],
    ["sql dumps", 'filetype:sql "INSERT INTO"'],
  ];
  $("#dk-presets").innerHTML = DORK_PRESETS
    .map(([label, dork]) => `<button class="chip" data-dork="${escapeHtml(dork)}" title="${escapeHtml(dork)}">${escapeHtml(label)}</button>`)
    .join("");
  $("#dk-presets").addEventListener("click", (e) => {
    const dork = e.target.dataset.dork;
    if (!dork) return;
    $("#dk-query").value = dork;
    $("#btn-dork").click();
  });

  $("#btn-dork").addEventListener("click", async () => {
    const query = $("#dk-query").value.trim();
    if (!query) return toast("Write a dork query.", "err");
    const engines = $$(".dk-engine:checked").map((c) => c.value);
    if (!engines.length) return toast("Select at least one engine.", "err");
    const btn = $("#btn-dork");
    const box = $("#dk-box");
    const out = $("#dk-results");
    btn.disabled = true;
    box.hidden = false;
    out.hidden = true;
    $("#dk-title").textContent = "Searching…";
    $("#dk-msg").textContent = `${engines.length} engine(s) in parallel`;
    try {
      const data = await api("/api/dorks", {
        method: "POST",
        body: JSON.stringify({
          query,
          engines,
          limit: Number($("#dk-limit").value) || 20,
          pages: Number($("#dk-pages").value) || 1,
          target: Number($("#dk-target").value) || 0,
          region: $("#dk-region").value,
        }),
      });
      const lines = data.urls || [];
      const errs = (data.errors || []).map((e) => `${e.engine}: ${e.error}`);
      $("#dk-title").textContent = `${data.count} URL(s)`;
      const parts = [];
      if (data.target) parts.push(`requested ${data.target}`);
      parts.push(`collected ${data.collected}`);
      if (errs.length) parts.push(`blocked/failed: ${errs.join(" · ")}`);
      $("#dk-msg").textContent = parts.join(" · ");
      out.textContent = lines.length ? lines.join("\n") : "No results.";
      out.hidden = false;
      $("#btn-dork-copy").disabled = !lines.length;
      state.lastDork = lines.length ? { urls: lines, query } : null;
      $("#btn-dork-save").disabled = !lines.length;
      if (lines.length) toast(`${data.count} URL(s) found`, "ok");
      else toast("No results — try another engine or dork.", "err");
    } catch (err) {
      toast(err.message, "err");
      box.hidden = true;
    } finally {
      btn.disabled = false;
    }
  });

  $("#btn-dork-copy").addEventListener("click", async () => {
    const text = $("#dk-results").textContent || "";
    if (!text) return;
    try {
      await navigator.clipboard.writeText(text);
      toast("Results copied", "ok");
    } catch {
      toast("Copy failed — select the text manually.", "err");
    }
  });

  $("#btn-dork-save").addEventListener("click", async () => {
    if (!state.lastDork) return;
    try {
      const res = await api("/api/dork-sites", {
        method: "POST",
        body: JSON.stringify({ text: state.lastDork.urls.join("\n"), dork: state.lastDork.query }),
      });
      toast(`${res.added} URL(s) saved to Dork sites`, res.added ? "ok" : "err");
      loadDorkSites();
    } catch (err) {
      toast(err.message, "err");
    }
  });

  /* dork sites page */
  $("#btn-ds-add").addEventListener("click", async () => {
    const text = $("#ds-text").value.trim();
    if (!text) return toast("Paste at least one URL.", "err");
    try {
      const res = await api("/api/dork-sites", {
        method: "POST",
        body: JSON.stringify({ text, dork: $("#ds-dork").value.trim() }),
      });
      toast(`${res.added} URL(s) added`, res.added ? "ok" : "err");
      $("#ds-text").value = "";
      loadDorkSites();
    } catch (err) {
      toast(err.message, "err");
    }
  });

  $("#btn-ds-clear").addEventListener("click", async () => {
    if (!confirm("Delete every saved dork site?")) return;
    try {
      const res = await api("/api/dork-sites/clear", { method: "POST" });
      toast(`${res.deleted} URL(s) deleted`, "ok");
      state.dsPage = 0;
      loadDorkSites();
    } catch (err) {
      toast(err.message, "err");
    }
  });

  $("#btn-ds-refresh").addEventListener("click", loadDorkSites);
  let dsDebounce;
  $("#ds-q").addEventListener("input", () => {
    clearTimeout(dsDebounce);
    dsDebounce = setTimeout(() => { state.dsPage = 0; loadDorkSites(); }, 300);
  });
  $("#ds-prev").addEventListener("click", () => { if (state.dsPage > 0) { state.dsPage--; loadDorkSites(); } });
  $("#ds-next").addEventListener("click", () => { state.dsPage++; loadDorkSites(); });

  $("#ds-body").addEventListener("click", async (e) => {
    const row = e.target.closest("tr[data-id]");
    if (!row) return;
    const id = Number(row.dataset.id);
    const act = e.target.dataset.act;
    if (act === "delete") {
      if (!confirm("Delete this URL?")) return;
      try {
        await api(`/api/dork-sites/${id}`, { method: "DELETE" });
        toast("Deleted", "ok");
        loadDorkSites();
      } catch (err) {
        toast(err.message, "err");
      }
    } else if (act === "copy") {
      const link = row.querySelector("a.domain");
      try {
        await navigator.clipboard.writeText(link.href);
        toast("URL copied", "ok");
      } catch {
        toast("Copy failed.", "err");
      }
    }
  });

  /* settings page */
  $("#btn-settings-save").addEventListener("click", async () => {
    const payload = {};
    $$("[data-setting]").forEach((el) => {
      payload[el.dataset.setting] = el.type === "checkbox" ? (el.checked ? "1" : "0") : el.value.trim();
    });
    try {
      await api("/api/settings", { method: "POST", body: JSON.stringify(payload) });
      toast("Settings saved", "ok");
      await loadSettings();
      applyDiscoverDefaults();
    } catch (err) {
      toast(err.message, "err");
    }
  });

  $("#btn-backup-db").addEventListener("click", () => {
    window.location.href = "/api/settings/backup";
  });

  $("#btn-settings-clear-jobs").addEventListener("click", async () => {
    if (!confirm("Delete the job history?\n\nRunning jobs are kept.")) return;
    try {
      const res = await api("/api/jobs", { method: "DELETE", body: JSON.stringify({ keep_running: true }) });
      toast(`${res.deleted} job(s) deleted`, "ok");
      loadJobs();
      loadStats();
      loadSettings();
    } catch (err) {
      toast(err.message, "err");
    }
  });

  $("#btn-settings-clear-dorks").addEventListener("click", async () => {
    if (!confirm("Delete every saved dork site?")) return;
    try {
      const res = await api("/api/dork-sites/clear", { method: "POST" });
      toast(`${res.deleted} URL(s) deleted`, "ok");
      loadDorkSites();
      loadSettings();
    } catch (err) {
      toast(err.message, "err");
    }
  });

  $("#btn-settings-clear-sites").addEventListener("click", async () => {
    if (!confirm("Delete all sites from the database?\n\nBookmarked sites will be kept.")) return;
    try {
      const res = await api("/api/sites/clear", { method: "POST", body: JSON.stringify({ keep_bookmarks: true }) });
      toast(`${res.deleted} site(s) deleted — bookmarks kept`, "ok");
      state.page = 0;
      loadSites();
      loadStats();
      loadBookmarks();
      loadSettings();
    } catch (err) {
      toast(err.message, "err");
    }
  });

  /* engine check */
  $("#btn-engine-check").addEventListener("click", async () => {
    const query = $("#e-query").value.trim();
    if (!query) return toast("Write a test query.", "err");
    const btn = $("#btn-engine-check");
    btn.disabled = true;
    await startJob(
      "/api/engines/test",
      {
        query,
        limit: Number($("#e-limit").value) || 5,
        region: $("#e-region").value,
      },
      "ep",
      null,
    );
    btn.disabled = false;
  });
  $("#btn-engine-refresh").addEventListener("click", () => {
    loadEngines();
    loadProxies();
  });

  /* proxies */
  $("#btn-proxy-add").addEventListener("click", async () => {
    const url = $("#p-url").value.trim();
    if (!url) return toast("Enter a proxy address.", "err");
    try {
      const res = await api("/api/proxies", { method: "POST", body: JSON.stringify({ url }) });
      toast(res.message || "Proxy added", res.added ? "ok" : "err");
      if (res.added) $("#p-url").value = "";
      loadProxies();
    } catch (err) {
      toast(err.message, "err");
    }
  });

  $("#btn-proxy-test").addEventListener("click", async () => {
    const btn = $("#btn-proxy-test");
    btn.disabled = true;
    await startJob("/api/proxies/test", {}, "px", null);
    btn.disabled = false;
  });

  $("#btn-proxy-fetch").addEventListener("click", async () => {
    const btn = $("#btn-proxy-fetch");
    btn.disabled = true;
    const limit = Number($("#p-limit").value) || 500;
    await startJob("/api/proxies/fetch", { limit }, "px", null);
    btn.disabled = false;
  });

  $("#proxy-list").addEventListener("click", async (e) => {
    const row = e.target.closest(".proxy-row");
    if (!row) return;
    const url = row.dataset.url;
    if (e.target.classList.contains("proxy-remove")) {
      if (!confirm(`Remove ${url}?`)) return;
      try {
        await api("/api/proxies/remove", { method: "POST", body: JSON.stringify({ url }) });
        toast("Proxy removed", "ok");
        loadProxies();
      } catch (err) {
        toast(err.message, "err");
      }
    } else if (e.target.classList.contains("proxy-toggle")) {
      const enable = e.target.textContent.trim() === "Enable";
      try {
        await api("/api/proxies/toggle", { method: "POST", body: JSON.stringify({ url, enabled: enable }) });
        loadProxies();
      } catch (err) {
        toast(err.message, "err");
      }
    }
  });

  /* categories */
  $("#btn-cat-add").addEventListener("click", async () => {
    const name = $("#c-name").value.trim();
    if (!name) return toast("Category name is required.", "err");
    try {
      await api("/api/categories", {
        method: "POST",
        body: JSON.stringify({ name, description: $("#c-desc").value, weight: Number($("#c-weight").value) || 5 }),
      });
      $("#c-name").value = "";
      $("#c-desc").value = "";
      toast("Category added", "ok");
      loadCategories();
      loadStats();
    } catch (err) {
      toast(err.message, "err");
    }
  });

  $("#cat-list").addEventListener("click", async (e) => {
    const name = e.target.dataset.delCat;
    if (!name) return;
    if (!confirm(`Remove category "${name}"? Sites will be marked unclassified.`)) return;
    try {
      await api(`/api/categories/${encodeURIComponent(name)}`, { method: "DELETE" });
      loadCategories();
      loadStats();
      toast("Category removed", "ok");
    } catch (err) {
      toast(err.message, "err");
    }
  });

  /* drawer */
  $("#drawer-close").addEventListener("click", closeDrawer);
  $("#drawer-backdrop").addEventListener("click", closeDrawer);
  document.addEventListener("keydown", (e) => { if (e.key === "Escape") closeDrawer(); });

  $("#btn-save-site").addEventListener("click", async () => {
    if (!state.currentSite) return;
    try {
      await api(`/api/sites/${state.currentSite.id}`, {
        method: "PATCH",
        body: JSON.stringify({
          category: $("#d-category").value,
          rank: Number($("#d-rank").value) || 0,
          tags: $("#d-tags").value,
          notes: $("#d-notes").value,
        }),
      });
      toast("Saved", "ok");
      closeDrawer();
      loadSites();
      loadStats();
    } catch (err) {
      toast(err.message, "err");
    }
  });

  $("#btn-bookmark-site").addEventListener("click", async () => {
    if (!state.currentSite) return;
    const on = !state.currentSite.bookmarked;
    try {
      const updated = await api(`/api/sites/${state.currentSite.id}/bookmark`, {
        method: "POST",
        body: JSON.stringify({ bookmarked: on }),
      });
      state.currentSite = updated;
      $("#btn-bookmark-site").textContent = on ? "★ Bookmarked" : "☆ Bookmark";
      toast(on ? "Bookmarked" : "Bookmark removed", "ok");
      loadBookmarks();
      loadSites();
    } catch (err) {
      toast(err.message, "err");
    }
  });

  $("#btn-rescan-site").addEventListener("click", async () => {
    if (!state.currentSite) return;
    const id = state.currentSite.id;
    closeDrawer();
    await startJob("/api/scan", { ids: [id] });
  });

  $("#btn-delete-site").addEventListener("click", async () => {
    if (!state.currentSite) return;
    if (!confirm(`Delete ${state.currentSite.domain} from the database?`)) return;
    try {
      await api(`/api/sites/${state.currentSite.id}`, { method: "DELETE" });
      toast("Deleted", "ok");
      closeDrawer();
      loadSites();
      loadStats();
    } catch (err) {
      toast(err.message, "err");
    }
  });
}

/* --------------------------------------------------------------------- init */
async function init() {
  bind();
  try {
    await api("/api/health");
    $("#health-dot").classList.add("ok");
    $("#health-text").textContent = "online";
  } catch {
    $("#health-dot").classList.add("bad");
    $("#health-text").textContent = "offline";
  }
  await loadCategories();
  await loadStats();
  await loadSites();
  await loadBookmarks();
  await loadJobs();
  await loadEngines();
  await loadProxies();
  await loadSettings();
  applyDiscoverDefaults();
  setInterval(() => {
    if (state.pollTimer) return;
    if (state.tab === "dashboard") loadStats();
    if (state.tab === "engines") { loadEngines(); loadProxies(); }
    if (state.tab === "bookmarks") loadBookmarks();
    if (state.tab === "dorksites") loadDorkSites();
  }, 20000);
}

document.addEventListener("DOMContentLoaded", init);
