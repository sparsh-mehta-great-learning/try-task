/* Sunvale Citizen Services Portal (DEMO) - browser code.
   All text coming from the server or from people is escaped with esc() before it is shown. */
"use strict";

const view = document.getElementById("view");
let meta = null;            // categories, areas, statuses ... from /api/meta
let adminFilters = { q: "", status: "", category: "", department: "", priority: "", service_area: "" };
let adminSelected = null;   // complaint ID being managed

// ------------------------------------------------------------------ helpers

function esc(value) {
  return String(value ?? "").replace(/[&<>"']/g, (c) =>
    ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
}

async function api(path, options = {}) {
  const opts = { credentials: "same-origin", ...options };
  if (opts.json !== undefined) {
    opts.method = opts.method || "POST";
    opts.headers = { "Content-Type": "application/json" };
    opts.body = JSON.stringify(opts.json);
    delete opts.json;
  }
  let resp;
  try {
    resp = await fetch(path, opts);
  } catch (e) {
    const err = new Error("Could not reach the portal server. Please check that it is running.");
    err.network = true;
    throw err;
  }
  let data = null;
  try { data = await resp.json(); } catch (e) { /* not JSON */ }
  if (!resp.ok || !data || data.ok === false) {
    const err = new Error((data && data.error) || "Something went wrong. Please try again.");
    err.status = resp.status;
    throw err;
  }
  return data;
}

function utc(s) { return s ? `${esc(s)} UTC` : ""; }
function tag(text, cls) { return `<span class="tag ${esc(cls || text)}">${esc(text)}</span>`; }
function options(list, selected, blank) {
  return (blank ? `<option value="">${esc(blank)}</option>` : "") +
    list.map((v) => `<option value="${esc(v)}"${v === selected ? " selected" : ""}>${esc(v)}</option>`).join("");
}
function setView(html, title) {
  view.innerHTML = html;
  document.title = (title ? title + " - " : "") + "Sunvale Citizen Services (Demo)";
  document.querySelectorAll(".bar-fill").forEach((el) => { el.style.width = el.dataset.w + "%"; });
}
function focusHeading() {
  const h = view.querySelector("h1");
  if (h) { h.setAttribute("tabindex", "-1"); h.focus({ preventScroll: false }); }
}
function loading(text) { return `<p class="loading" role="status">${esc(text)}</p>`; }
function notice(kind, html) { return `<div class="notice ${kind}" role="${kind === "error" ? "alert" : "status"}">${html}</div>`; }
function el(id) { return document.getElementById(id); }

function bars(title, obj, order) {
  const keys = (order || Object.keys(obj).sort((a, b) => obj[b] - obj[a]));
  const max = Math.max(1, ...keys.map((k) => obj[k] || 0));
  const rows = keys.map((k) => `<li><span>${esc(k)}</span>
      <span class="bar-track" aria-hidden="true"><span class="bar-fill" data-w="${((obj[k] || 0) / max) * 100}"></span></span>
      <span class="val">${obj[k] || 0}</span></li>`).join("");
  return `<section class="card"><h3>${esc(title)}</h3>${rows ? `<ul class="bar-chart">${rows}</ul>` : '<p class="empty">No data yet.</p>'}</section>`;
}

// ------------------------------------------------------------------ router

function route() {
  const parts = location.hash.replace(/^#\/?/, "").split("/");
  const page = parts[0] || "home";
  document.querySelectorAll("[data-nav]").forEach((a) => {
    a.classList.toggle("active", a.dataset.nav === page);
    if (a.dataset.nav === page) a.setAttribute("aria-current", "page"); else a.removeAttribute("aria-current");
  });
  el("mainNav").classList.remove("open");
  el("menuBtn").setAttribute("aria-expanded", "false");
  const pages = { home: renderHome, report: renderReport, track: () => renderTrack(parts[1]),
                  assistant: renderAssistant, admin: renderAdmin };
  (pages[page] || renderHome)();
  window.scrollTo(0, 0);
}

el("menuBtn").addEventListener("click", () => {
  const open = el("mainNav").classList.toggle("open");
  el("menuBtn").setAttribute("aria-expanded", String(open));
});
window.addEventListener("hashchange", route);

// ------------------------------------------------------------------ HOME

async function renderHome() {
  setView(loading("Loading the portal..."), "Home");
  try {
    const { stats } = await api("/api/stats");
    const cards = meta.categories.map((c) => `
      <button class="card service-card" data-cat="${esc(c.category)}">
        <h3>${esc(c.category)}</h3>
        <p class="muted small">${esc(c.description)}</p>
        <span class="small">Handled by: <strong>${esc(c.department)}</strong></span>
      </button>`).join("");
    setView(`
      <section class="hero">
        <h1>Report a city problem in a few easy steps</h1>
        <p>Tell us about road damage, broken streetlights, garbage, leaking water, blocked drains and other civic issues in
        <strong>Sunvale</strong> (a fictional city). Check your complaint's progress any time with its ID.</p>
        <div class="actions"><a class="btn secondary" href="#/report">Report a problem</a>
        <a class="btn secondary" href="#/track">Track a complaint</a></div>
      </section>
      ${notice("info", "<strong>This is demo data.</strong> The 30 sample complaints below were loaded from classroom CSV files. Nothing here is real.")}
      <h2>Complaint statistics</h2>
      <div class="grid cols-4">
        <div class="card kpi"><div class="num">${stats.total}</div><div class="lbl">Total complaints</div></div>
        <div class="card kpi"><div class="num">${stats.open}</div><div class="lbl">Still open</div></div>
        <div class="card kpi"><div class="num">${stats.by_status["In Progress"] || 0}</div><div class="lbl">In progress</div></div>
        <div class="card kpi"><div class="num">${stats.resolved}</div><div class="lbl">Resolved</div></div>
      </div>
      <div class="grid cols-2">${bars("Complaints by status", stats.by_status, meta.statuses)}${bars("Complaints by category", stats.by_category)}</div>
      <h2>What would you like to report?</h2>
      <div class="grid cols-3">${cards}</div>`, "Home");
    view.querySelectorAll(".service-card").forEach((b) => b.addEventListener("click", () => {
      draft.preset = b.dataset.cat; location.hash = "#/report";
    }));
    focusHeading();
  } catch (e) {
    setView(`<h1>Home</h1>${notice("error", esc(e.message))}`, "Home");
  }
}

// ------------------------------------------------------------------ REPORT FLOW

let draft = freshDraft();
let analysis = null;
let pendingFile = null;
let reportStep = 1;
let submitted = null;

function freshDraft() {
  return { citizen_name: "", contact_email: "", service_area: "", description: "", clarification: "",
           category: "", priority: "Medium", summary: "", image_filename: "", photo_name: "", preset: "" };
}

function stepper(n) {
  const labels = ["Describe", "Add details", "Review", "Done"];
  return `<ol class="steps" aria-label="Steps">${labels.map((l, i) =>
    `<li class="${i + 1 === n ? "current" : i + 1 < n ? "done" : ""}"${i + 1 === n ? ' aria-current="step"' : ""}>${i + 1}. ${l}</li>`).join("")}</ol>`;
}

function renderReport() {
  if (reportStep === 1) return reportStep1();
  if (reportStep === 2) return reportStep2();
  if (reportStep === 3) return reportStep3();
  return reportStep4();
}

function showErrors(list) {
  const box = el("formErrors");
  box.innerHTML = list.length ? notice("error", `<strong>Please fix this:</strong><ul>${list.map((x) => `<li>${esc(x)}</li>`).join("")}</ul>`) : "";
  if (list.length) box.scrollIntoView({ behavior: "smooth", block: "center" });
}

function reportStep1(message) {
  const L = meta.limits;
  const photoLine = draft.photo_name
    ? `<p class="small" id="photoLine">Photo ready: <strong>${esc(draft.photo_name)}</strong>
       <button type="button" class="secondary" id="removePhoto">Remove photo</button></p>` : "";
  setView(`
    <h1>Report a problem</h1>${stepper(1)}
    ${draft.preset ? notice("info", `You picked <strong>${esc(draft.preset)}</strong>. Describe the problem below; the system will suggest a category you can change.`) : ""}
    ${meta.ai_available ? "" : notice("warn", "The AI helper is not switched on, so suggestions will be simple keyword guesses. You can still finish your complaint by hand.")}
    ${message ? notice("error", esc(message)) : ""}
    <div id="formErrors"></div>
    <form id="step1" class="card" novalidate>
      <label for="name">Your name <span class="hint">Use a made-up demo name. Do not enter real personal details.</span></label>
      <input id="name" type="text" maxlength="60" autocomplete="off" value="${esc(draft.citizen_name)}">
      <label for="email">Demo contact email <span class="hint">For example name@example.com</span></label>
      <input id="email" type="email" maxlength="150" autocomplete="off" value="${esc(draft.contact_email)}">
      <label for="area">Service area</label>
      <select id="area">${options(meta.service_areas, draft.service_area, "Choose an area...")}</select>
      <label for="desc">What is the problem? <span class="hint">Say what is wrong, where (nearby landmark or lane) and since when. Do not include phone or ID numbers.</span></label>
      <textarea id="desc" maxlength="${L.description_max}">${esc(draft.description)}</textarea>
      <div class="counter" id="descCount" aria-live="off"></div>
      <label for="photo">Photo (optional) <span class="hint">${L.image_types.join(", ").toUpperCase()} up to ${L.image_mb} MB. Please avoid faces and number plates.</span></label>
      <input id="photo" type="file" accept="image/jpeg,image/png,image/webp">
      ${photoLine}
      <div class="actions"><button type="submit" id="go">Get suggestions</button></div>
    </form>`, "Report a problem");

  const desc = el("desc");
  const count = () => { el("descCount").textContent = `${desc.value.length} / ${L.description_max}`; };
  desc.addEventListener("input", count); count();
  el("photo").addEventListener("change", (e) => {
    const f = e.target.files[0];
    pendingFile = f || null; draft.image_filename = ""; draft.photo_name = f ? f.name : "";
  });
  const rm = el("removePhoto");
  if (rm) rm.addEventListener("click", () => { pendingFile = null; draft.image_filename = ""; draft.photo_name = ""; reportStep1(); });
  el("step1").addEventListener("submit", onStep1Submit);
  focusHeading();
}

async function onStep1Submit(ev) {
  ev.preventDefault();
  const L = meta.limits;
  draft.citizen_name = el("name").value.trim();
  draft.contact_email = el("email").value.trim();
  draft.service_area = el("area").value;
  draft.description = el("desc").value.trim();
  const errors = [];
  if (draft.citizen_name.length < 2) errors.push("Please enter a name (at least 2 characters).");
  if (!/^[^@\s]+@[^@\s]+\.[A-Za-z]{2,}$/.test(draft.contact_email)) errors.push("Please enter a valid demo email like name@example.com.");
  if (!draft.service_area) errors.push("Please choose your service area.");
  if (draft.description.length < L.description_min) errors.push(`Please describe the problem in at least ${L.description_min} characters.`);
  if (pendingFile) {
    if (!["image/jpeg", "image/png", "image/webp"].includes(pendingFile.type)) errors.push("The photo must be a JPG, PNG or WEBP file.");
    if (pendingFile.size > L.image_mb * 1024 * 1024) errors.push(`The photo is bigger than ${L.image_mb} MB.`);
  }
  if (errors.length) return showErrors(errors);
  showErrors([]);

  const btn = el("go");
  btn.disabled = true;
  el("step1").insertAdjacentHTML("beforeend", `<div id="wait">${loading("Checking your report with the AI helper... this can take a few seconds.")}</div>`);
  try {
    if (pendingFile && !draft.image_filename) {
      const fd = new FormData();
      fd.append("image", pendingFile);
      const up = await api("/api/upload", { method: "POST", body: fd });
      draft.image_filename = up.filename;
    }
    await runAnalysis();
    reportStep = (analysis.suggestion.questions || []).length ? 2 : 3;
    renderReport();
  } catch (e) {
    if (e.network) {   // server unreachable: continue fully by hand
      analysis = manualAnalysis("We could not reach the helper service, so please fill in the details yourself.");
      reportStep = 3; renderReport();
    } else {
      reportStep1(e.message);
    }
  }
}

function manualAnalysis(message) {
  const first = draft.description.split(/(?<=[.!?])\s/)[0].slice(0, 200);
  return { source: "manual", message, emergency_warning: false,
           suggestion: { category: "", priority: "Medium", summary: first, questions: [] } };
}

async function runAnalysis() {
  analysis = await api("/api/analyze", { json: {
    description: draft.description, service_area: draft.service_area, clarification: draft.clarification } });
  const s = analysis.suggestion;
  draft.category = s.category; draft.priority = s.priority; draft.summary = s.summary;
}

function reportStep2() {
  const qs = analysis.suggestion.questions;
  setView(`
    <h1>A few more details would help</h1>${stepper(2)}
    ${analysis.emergency_warning ? notice("error", "<strong>This may be an emergency.</strong> If anyone is in danger, call your local emergency services now. This portal cannot send help.") : ""}
    ${notice("info", esc(analysis.message))}
    <div id="formErrors"></div>
    <form id="step2" class="card" novalidate>
      <p>These questions came from the ${analysis.source === "groq" ? "AI helper" : "simple helper"}. Answer what you can, or skip.</p>
      <ul>${qs.map((q) => `<li>${esc(q)}</li>`).join("")}</ul>
      <label for="clar">Your extra details (optional) <span class="hint">Do not include phone, ID or card numbers.</span></label>
      <textarea id="clar" maxlength="${meta.limits.clarification_max}">${esc(draft.clarification)}</textarea>
      <div class="actions">
        <button type="submit" id="go2">Update suggestions</button>
        <button type="button" class="secondary" id="skip">Skip this step</button>
        <button type="button" class="secondary" id="back">Back</button>
      </div>
    </form>`, "Add details");
  el("skip").addEventListener("click", () => { reportStep = 3; renderReport(); });
  el("back").addEventListener("click", () => { reportStep = 1; renderReport(); });
  el("step2").addEventListener("submit", async (ev) => {
    ev.preventDefault();
    draft.clarification = el("clar").value.trim();
    el("go2").disabled = true;
    el("step2").insertAdjacentHTML("beforeend", loading("Updating the suggestions..."));
    const before = analysis;
    try {
      await runAnalysis();
    } catch (e) {
      analysis = before;
      analysis.message = "We could not refresh the suggestions (" + e.message + ") so we kept the earlier ones.";
    }
    reportStep = 3; renderReport();
  });
  focusHeading();
}

function reportStep3(message) {
  const s = analysis.suggestion;
  const catInfo = (name) => meta.categories.find((c) => c.category === name);
  const srcTag = analysis.source === "groq" ? '<span class="tag src">AI suggestion (Groq)</span>'
    : analysis.source === "fallback" ? '<span class="tag">Keyword guess - not AI</span>' : '<span class="tag">Manual entry</span>';
  setView(`
    <h1>Review before you submit</h1>${stepper(3)}
    ${analysis.emergency_warning ? notice("error", "<strong>This may be an emergency.</strong> If anyone is in danger, call your local emergency services now. This portal cannot send help.") : ""}
    ${notice(analysis.source === "groq" ? "info" : "warn", esc(analysis.message))}
    ${message ? notice("error", esc(message)) : ""}
    <div id="formErrors"></div>
    <div class="compare">
      <section class="card">
        <h2>What you wrote</h2>
        <p class="small muted">Your original words. The system never changes them.</p>
        <div class="original">${esc(draft.description)}</div>
        ${draft.clarification ? `<h3>Extra details you added</h3><div class="original">${esc(draft.clarification)}</div>` : ""}
        <dl class="kv" style="margin-top:1rem">
          <dt>Name</dt><dd>${esc(draft.citizen_name)}</dd>
          <dt>Demo email</dt><dd>${esc(draft.contact_email)}</dd>
          <dt>Service area</dt><dd>${esc(draft.service_area)}</dd>
          <dt>Photo</dt><dd>${draft.image_filename ? esc(draft.photo_name) : "None"}</dd>
        </dl>
      </section>
      <form class="card" id="step3" novalidate>
        <h2>Suggestions ${srcTag}</h2>
        <p class="small muted">Suggestions can be wrong. Please change anything that is not right.</p>
        <label for="cat">Category</label>
        <select id="cat">${options(meta.categories.map((c) => c.category), draft.category, "Choose a category...")}</select>
        <label for="dept">Department <span class="hint">Set automatically from the city's routing rules when you pick a category.</span></label>
        <input id="dept" type="text" readonly value="${esc(catInfo(draft.category) ? catInfo(draft.category).department : "")}">
        <label for="prio">Priority</label>
        <select id="prio">${options(meta.priorities, draft.priority)}</select>
        <label for="sum">Short summary <span class="hint">Neutral, one or two sentences.</span></label>
        <textarea id="sum" maxlength="300" style="min-height:90px">${esc(draft.summary)}</textarea>
        <label style="display:flex;gap:.6rem;align-items:flex-start;font-weight:600">
          <input type="checkbox" id="confirm" style="width:24px;height:24px;margin-top:.15rem">
          <span>I have checked everything above. I want to submit this demo complaint.</span></label>
        <div class="actions">
          <button type="submit" id="submit">Confirm and submit</button>
          <button type="button" class="secondary" id="back3">Back to edit my text</button>
        </div>
      </form>
    </div>`, "Review");
  el("cat").addEventListener("change", () => {
    draft.category = el("cat").value;
    const c = catInfo(draft.category);
    el("dept").value = c ? c.department : "";
  });
  el("back3").addEventListener("click", () => { reportStep = 1; renderReport(); });
  el("step3").addEventListener("submit", onConfirm);
  focusHeading();
}

async function onConfirm(ev) {
  ev.preventDefault();
  draft.category = el("cat").value;
  draft.priority = el("prio").value;
  draft.summary = el("sum").value.trim();
  const errors = [];
  if (!draft.category) errors.push("Please choose a category.");
  if (draft.summary.length < 5) errors.push("Please write a short summary (at least 5 characters).");
  if (!el("confirm").checked) errors.push("Please tick the box to confirm your review.");
  if (errors.length) return showErrors(errors);
  showErrors([]);
  el("submit").disabled = true;
  el("step3").insertAdjacentHTML("beforeend", loading("Submitting your complaint..."));
  try {
    const res = await api("/api/complaints", { json: { ...draft, ai_assisted: analysis.source === "groq", confirmed: true } });
    submitted = res.complaint;
    reportStep = 4; renderReport();
  } catch (e) {
    reportStep3(e.message);
  }
}

function receiptHtml(c) {
  return `<section class="receipt" id="receipt" aria-label="Complaint receipt">
    <h2>Complaint receipt</h2>
    <p><strong>${esc(c.demo_label)}</strong></p>
    <dl class="kv">
      <dt>Complaint ID</dt><dd><strong>${esc(c.complaint_id)}</strong></dd>
      <dt>Submitted</dt><dd>${utc(c.created_at)}</dd>
      <dt>Service area</dt><dd>${esc(c.service_area)}</dd>
      <dt>Category</dt><dd>${esc(c.category)}</dd>
      <dt>Department</dt><dd>${esc(c.department)}</dd>
      <dt>Priority</dt><dd>${esc(c.priority)}</dd>
      <dt>Status when printed</dt><dd>${esc(c.status)}</dd>
      <dt>Summary</dt><dd>${esc(c.summary || "-")}</dd>
      <dt>Description</dt><dd>${esc(c.description)}</dd>
    </dl>
    <p class="small">This receipt is a classroom demo. It is not an official document and does not promise any repair.</p>
  </section>`;
}

function reportStep4() {
  const c = submitted;
  setView(`
    <h1>Your complaint was submitted</h1>${stepper(4)}
    ${notice("ok", `Your complaint ID is <strong>${esc(c.complaint_id)}</strong>. Please keep it so you can track progress.`)}
    ${receiptHtml(c)}
    <div class="actions no-print">
      <button type="button" id="print">Print receipt</button>
      <a class="btn secondary" href="#/track/${esc(c.complaint_id)}">Track this complaint</a>
      <button type="button" class="secondary" id="another">Report another problem</button>
    </div>`, "Submitted");
  el("print").addEventListener("click", () => window.print());
  el("another").addEventListener("click", () => { draft = freshDraft(); analysis = null; pendingFile = null; submitted = null; reportStep = 1; renderReport(); });
  focusHeading();
}

// ------------------------------------------------------------------ TRACK

function renderTrack(id) {
  setView(`
    <h1>Track a complaint</h1>
    <form class="card" id="trackForm" novalidate>
      <label for="tid">Complaint ID <span class="hint">For example SC-1001 (the sample data uses SC-1001 to SC-1030)</span></label>
      <input id="tid" type="text" maxlength="20" autocomplete="off" value="${esc(id || "")}">
      <div class="actions"><button type="submit">Show status</button></div>
    </form>
    <div id="trackResult"></div>`, "Track a complaint");
  el("trackForm").addEventListener("submit", (ev) => {
    ev.preventDefault();
    const v = el("tid").value.trim().toUpperCase();
    if (!v) { el("trackResult").innerHTML = notice("error", "Please type a complaint ID."); return; }
    location.hash = "#/track/" + encodeURIComponent(v);
  });
  focusHeading();
  if (id) lookup(decodeURIComponent(id));
}

async function lookup(id) {
  const out = el("trackResult");
  out.innerHTML = loading("Looking up your complaint...");
  try {
    const { complaint: c } = await api("/api/track/" + encodeURIComponent(id));
    out.innerHTML = `
      <section class="card">
        <h2>${esc(c.complaint_id)} ${tag(c.status)} ${tag(c.priority)}</h2>
        <p class="small muted">${esc(c.demo_label)}. Statuses are simulated for the classroom.</p>
        <dl class="kv">
          <dt>Category</dt><dd>${esc(c.category)}</dd>
          <dt>Department</dt><dd>${esc(c.department)}</dd>
          <dt>Service area</dt><dd>${esc(c.service_area)}</dd>
          <dt>Assigned officer</dt><dd>${esc(c.assigned_officer || "Not assigned yet")}</dd>
          <dt>Photo attached</dt><dd>${c.has_photo ? "Yes" : "No"}</dd>
        </dl>
      </section>
      <section class="card"><h2>Update history</h2>
        <ol class="timeline" reversed>${[...c.history].reverse().map((h) => `
          <li><strong>${esc(h.status)}</strong> <span class="muted small">${utc(h.changed_at)} &middot; ${esc(h.updated_by)}</span>
          <div>${esc(h.note)}</div></li>`).join("")}</ol>
      </section>
      ${receiptHtml(c)}
      <div class="actions no-print"><button type="button" id="printTrack">Print receipt</button></div>`;
    el("printTrack").addEventListener("click", () => window.print());
  } catch (e) {
    out.innerHTML = notice("error", esc(e.message)) + (e.status === 404 ?
      '<p class="empty">Nothing to show yet. Check the ID or try one of the sample IDs, like SC-1001.</p>' : "");
  }
}

// ------------------------------------------------------------------ ASSISTANT

function renderAssistant() {
  const examples = ["How do I track my complaint?", "What does In Progress mean?", "What should I do in an emergency?",
                    "Can I upload a photo?", "How long will a repair take?"];
  setView(`
    <h1>Ask the citizen assistant</h1>
    ${notice("info", "The assistant only gives answers from the city's <strong>approved FAQ list</strong>. If the answer is not on that list, it will say so. It cannot see or change any complaint.")}
    <section class="card">
      <div class="chat-log" id="chat" role="log" aria-live="polite">
        <div class="msg bot">Hello! Ask me how this demo portal works.</div>
      </div>
      <div class="chips">${examples.map((x) => `<button type="button" class="chip">${esc(x)}</button>`).join("")}</div>
      <form id="askForm" novalidate>
        <label for="q">Your question</label>
        <input id="q" type="text" maxlength="300" autocomplete="off">
        <div class="actions"><button type="submit" id="ask">Ask</button></div>
      </form>
    </section>`, "Assistant");
  const chat = el("chat");
  function add(cls, html) {
    chat.insertAdjacentHTML("beforeend", `<div class="msg ${cls}">${html}</div>`);
    chat.scrollTop = chat.scrollHeight;
    return chat.lastElementChild;
  }
  async function ask(text) {
    text = text.trim();
    if (text.length < 3) { add("bot", "Please type a question (at least 3 characters)."); return; }
    add("user", esc(text));
    el("ask").disabled = true;
    const wait = add("bot", "Looking in the approved FAQ...");
    try {
      const r = await api("/api/assistant", { json: { question: text } });
      wait.innerHTML = `${esc(r.answer)}
        <div class="small muted" style="margin-top:.4rem">${r.available ? "Approved FAQ answer (" + esc(r.sources.join(", ")) + ")" : "Not in the approved FAQ"}${r.note ? " &middot; " + esc(r.note) : ""}</div>`;
    } catch (e) {
      wait.innerHTML = esc(e.message);
    } finally {
      el("ask").disabled = false;
    }
  }
  el("askForm").addEventListener("submit", (ev) => { ev.preventDefault(); const v = el("q").value; el("q").value = ""; ask(v); });
  view.querySelectorAll(".chip").forEach((b) => b.addEventListener("click", () => ask(b.textContent)));
  focusHeading();
}

// ------------------------------------------------------------------ ADMIN (simulation)

async function renderAdmin() {
  setView(loading("Checking sign-in..."), "Demo admin");
  try {
    const s = await api("/api/admin/session");
    if (!s.signed_in) return adminLogin();
    await adminDashboard();
  } catch (e) {
    setView(`<h1>Demo admin</h1>${notice("error", esc(e.message))}`, "Demo admin");
  }
}

function adminLogin(message) {
  setView(`
    <h1>Demo admin sign-in</h1>
    ${notice("warn", "<strong>Classroom simulation only.</strong> This PIN screen is NOT real security and must never be used to protect real data. The default demo PIN is written in the README.")}
    ${message ? notice("error", esc(message)) : ""}
    <form class="card" id="loginForm" novalidate>
      <label for="pin">Demo PIN</label>
      <input id="pin" type="password" autocomplete="off" maxlength="40">
      <div class="actions"><button type="submit">Sign in</button></div>
    </form>`, "Demo admin");
  el("loginForm").addEventListener("submit", async (ev) => {
    ev.preventDefault();
    try {
      await api("/api/admin/login", { json: { pin: el("pin").value } });
      renderAdmin();
    } catch (e) { adminLogin(e.message); }
  });
  focusHeading();
}

function adminQuery() {
  const p = new URLSearchParams();
  Object.entries(adminFilters).forEach(([k, v]) => { if (v) p.set(k, v); });
  return p.toString();
}

async function adminDashboard() {
  const [{ stats }, list] = await Promise.all([api("/api/stats"), api("/api/admin/complaints?" + adminQuery())]);
  const rows = list.complaints;
  const f = adminFilters;
  const depts = [...new Set(meta.categories.map((c) => c.department))];
  setView(`
    <h1>Municipal admin dashboard <span class="tag">DEMO</span></h1>
    ${notice("warn", "Simulated admin area. Changes here only update this classroom database. Nothing is dispatched and no real department is contacted.")}
    <div class="actions no-print" style="margin-top:0"><button type="button" class="secondary" id="logout">Sign out</button></div>
    <h2>Key numbers (all complaints)</h2>
    <div class="grid cols-4">
      <div class="card kpi"><div class="num">${stats.total}</div><div class="lbl">Total</div></div>
      <div class="card kpi"><div class="num">${stats.open}</div><div class="lbl">Open</div></div>
      <div class="card kpi"><div class="num">${stats.by_priority.Urgent || 0}</div><div class="lbl">Urgent priority</div></div>
      <div class="card kpi"><div class="num">${stats.total ? Math.round((stats.resolved / stats.total) * 100) : 0}%</div><div class="lbl">Resolved</div></div>
    </div>
    <div class="grid cols-2">
      ${bars("By status", stats.by_status, meta.statuses)}
      ${bars("By priority", stats.by_priority, meta.priorities)}
      ${bars("By category", stats.by_category)}
      ${bars("By department", stats.by_department)}
    </div>
    <h2>All complaints</h2>
    <form class="card toolbar" id="filters" novalidate>
      <div><label for="fq">Search</label><input id="fq" type="search" value="${esc(f.q)}" placeholder="ID or words"></div>
      <div><label for="fs">Status</label><select id="fs">${options(meta.statuses, f.status, "All")}</select></div>
      <div><label for="fc">Category</label><select id="fc">${options(meta.categories.map((c) => c.category), f.category, "All")}</select></div>
      <div><label for="fd">Department</label><select id="fd">${options(depts, f.department, "All")}</select></div>
      <div><label for="fp">Priority</label><select id="fp">${options(meta.priorities, f.priority, "All")}</select></div>
      <div><label for="fa">Area</label><select id="fa">${options(meta.service_areas, f.service_area, "All")}</select></div>
    </form>
    <p class="no-print"><span id="count">${rows.length} complaint(s) match.</span>
      ${rows.length ? `<a class="btn secondary" id="export" href="/api/admin/export.csv?${esc(adminQuery())}">Export these ${rows.length} to CSV</a>` : ""}
      <button type="button" class="secondary" id="clear">Clear filters</button></p>
    <div id="manage"></div>
    ${rows.length ? `<div class="table-wrap"><table>
      <caption class="small muted" style="text-align:left;padding:.4rem .7rem">DEMO DATA - newest first</caption>
      <thead><tr><th>ID</th><th>Created (UTC)</th><th>Area</th><th>Category</th><th>Department</th><th>Priority</th><th>Status</th><th>Officer</th><th>Action</th></tr></thead>
      <tbody>${rows.map((r) => `<tr>
        <td><strong>${esc(r.complaint_id)}</strong></td><td>${esc(r.created_at)}</td><td>${esc(r.service_area)}</td>
        <td>${esc(r.category)}</td><td>${esc(r.department)}</td><td>${tag(r.priority)}</td><td>${tag(r.status)}</td>
        <td>${esc(r.assigned_officer || "-")}</td>
        <td><button type="button" class="link" data-id="${esc(r.complaint_id)}">Manage</button></td></tr>`).join("")}</tbody>
    </table></div>` : `<div class="card empty">No complaints match these filters. Try clearing a filter.</div>`}`, "Demo admin");

  el("logout").addEventListener("click", async () => { await api("/api/admin/logout", { json: {} }); renderAdmin(); });
  const map = { fq: "q", fs: "status", fc: "category", fd: "department", fp: "priority", fa: "service_area" };
  let timer = null;
  Object.entries(map).forEach(([id, key]) => {
    el(id).addEventListener(id === "fq" ? "input" : "change", () => {
      adminFilters[key] = el(id).value.trim();
      clearTimeout(timer);
      timer = setTimeout(() => adminDashboard().then(() => { if (id === "fq") { const i = el("fq"); i.focus(); i.setSelectionRange(i.value.length, i.value.length); } }).catch(adminFail), id === "fq" ? 350 : 0);
    });
  });
  el("filters").addEventListener("submit", (ev) => ev.preventDefault());
  el("clear").addEventListener("click", () => {
    adminFilters = { q: "", status: "", category: "", department: "", priority: "", service_area: "" };
    adminDashboard().catch(adminFail);
  });
  view.querySelectorAll("button.link").forEach((b) => b.addEventListener("click", () => openManage(b.dataset.id)));
  if (adminSelected) await openManage(adminSelected, true);
}

function adminFail(e) {
  if (e.status === 401) return adminLogin("Your demo session ended. Please sign in again.");
  setView(`<h1>Demo admin</h1>${notice("error", esc(e.message))}`, "Demo admin");
}

async function openManage(id, quiet) {
  adminSelected = id;
  const box = el("manage");
  box.innerHTML = `<div class="card">${loading("Opening " + id + "...")}</div>`;
  try {
    const { complaint: c, history } = await api("/api/admin/complaints/" + encodeURIComponent(id));
    const officers = meta.officers[c.department] || [];
    box.innerHTML = `
      <section class="card" id="manageCard">
        <h2>Manage ${esc(c.complaint_id)} ${tag(c.status)} ${tag(c.priority)}</h2>
        <div class="grid cols-2">
          <div>
            <dl class="kv">
              <dt>Citizen (demo)</dt><dd>${esc(c.citizen_name)} &middot; ${esc(c.contact_email)}</dd>
              <dt>Created</dt><dd>${utc(c.created_at)}</dd>
              <dt>Area</dt><dd>${esc(c.service_area)}</dd>
              <dt>Category</dt><dd>${esc(c.category)}</dd>
              <dt>Department</dt><dd>${esc(c.department)}</dd>
              <dt>Description</dt><dd>${esc(c.description)}</dd>
              ${c.clarification ? `<dt>Extra details</dt><dd>${esc(c.clarification)}</dd>` : ""}
              ${c.ai_summary ? `<dt>Summary</dt><dd>${esc(c.ai_summary)}</dd>` : ""}
              <dt>Source</dt><dd>${c.is_seed ? "Sample CSV data" : c.ai_assisted ? "New complaint (AI-assisted)" : "New complaint (manual)"}</dd>
            </dl>
            ${c.image_filename ? `<p><img alt="Photo attached by the citizen" src="/api/admin/image/${esc(c.image_filename)}" style="max-width:100%;max-height:220px;border-radius:8px"></p>` : ""}
          </div>
          <div>
            <div id="manageMsg"></div>
            <form id="manageForm" novalidate>
              <label for="mo">Assign officer <span class="hint">Demo officers for ${esc(c.department)}</span></label>
              <select id="mo">${options(officers, c.assigned_officer, "Not assigned")}</select>
              <label for="ms">Status</label>
              <select id="ms">${options(meta.statuses, c.status)}</select>
              <label for="mn">Update note <span class="hint">Shown to the citizen in the history. Do not promise real repairs.</span></label>
              <textarea id="mn" maxlength="300" style="min-height:80px"></textarea>
              <div class="actions"><button type="submit" id="msave">Save update</button>
              <button type="button" class="secondary" id="mclose">Close</button></div>
            </form>
          </div>
        </div>
        <h3>Update history</h3>
        <ol class="timeline">${history.map((h) => `<li><strong>${esc(h.status)}</strong>
          <span class="muted small">${utc(h.changed_at)} &middot; ${esc(h.updated_by)}</span><div>${esc(h.note)}</div></li>`).join("")}</ol>
      </section>`;
    if (!quiet) el("manageCard").scrollIntoView({ behavior: "smooth", block: "start" });
    el("mclose").addEventListener("click", () => { adminSelected = null; box.innerHTML = ""; });
    el("manageForm").addEventListener("submit", async (ev) => {
      ev.preventDefault();
      const payload = { assigned_officer: el("mo").value, status: el("ms").value, note: el("mn").value.trim() };
      if (payload.assigned_officer === c.assigned_officer) delete payload.assigned_officer;
      if (payload.status === c.status) delete payload.status;
      if (!payload.note) delete payload.note;
      if (!Object.keys(payload).length) { el("manageMsg").innerHTML = notice("warn", "Nothing changed yet. Pick an officer, a new status, or write a note."); return; }
      el("msave").disabled = true;
      el("manageMsg").innerHTML = loading("Saving...");
      try {
        await api("/api/admin/complaints/" + encodeURIComponent(id), { method: "PATCH", json: payload });
        await adminDashboard();
        el("manageMsg") && (el("manageMsg").innerHTML = notice("ok", "Saved. The history below now shows this update."));
      } catch (e) {
        if (e.status === 401) return adminLogin("Your demo session ended. Please sign in again.");
        el("manageMsg").innerHTML = notice("error", esc(e.message));
        el("msave").disabled = false;
      }
    });
  } catch (e) {
    adminSelected = null;
    box.innerHTML = notice("error", esc(e.message));
  }
}

// ------------------------------------------------------------------ start

(async function start() {
  try {
    meta = (await api("/api/meta"));
  } catch (e) {
    setView(`<h1>Portal unavailable</h1>${notice("error", esc(e.message))}`, "Error");
    return;
  }
  route();
})();
