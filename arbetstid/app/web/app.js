"use strict";
/* Arbetstid – gränssnitt (ren JS, körs via Home Assistant Ingress) */

const $ = (id) => document.getElementById(id);
const WD = ["mån", "tis", "ons", "tor", "fre", "lör", "sön"];
const WD_LONG = ["Måndag", "Tisdag", "Onsdag", "Torsdag", "Fredag", "Lördag", "Söndag"];
const MONTHS = ["januari", "februari", "mars", "april", "maj", "juni", "juli", "augusti", "september", "oktober", "november", "december"];
const COLORS = ["#0a84ff", "#30d158", "#ff9f0a", "#ff375f", "#bf5af2", "#64d2ff", "#ffd60a", "#ac8e68", "#8e8e93"];

const S = {
  status: null, settings: null, absence: {}, ha: false,
  hist: { kind: "week", anchor: new Date() },
  rep: { kind: "week", anchor: null },
  page: "today",
};

// ------------------------------------------------------------ hjälp
const pad = (n) => String(n).padStart(2, "0");
const ymd = (d) => `${d.getFullYear()}-${pad(d.getMonth() + 1)}-${pad(d.getDate())}`;
const parseLocal = (s) => { const [d, t = "00:00"] = s.split("T"); const [y, m, dd] = d.split("-").map(Number); const [h, mi] = t.split(":").map(Number); return new Date(y, m - 1, dd, h, mi); };
const hhmm = (s) => s ? s.slice(11, 16) : "";
const localInput = (d) => `${ymd(d)}T${pad(d.getHours())}:${pad(d.getMinutes())}`;
function hm(min, sign = false) {
  const m = Math.round(min || 0);
  const pre = sign ? (m > 0 ? "+" : m < 0 ? "−" : "±") : (m < 0 ? "−" : "");
  const a = Math.abs(m);
  return `${pre}${Math.floor(a / 60)}:${pad(a % 60)}`;
}
const esc = (s) => String(s ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
function isoWeek(d) {
  const t = new Date(Date.UTC(d.getFullYear(), d.getMonth(), d.getDate()));
  const day = t.getUTCDay() || 7;
  t.setUTCDate(t.getUTCDate() + 4 - day);
  const y = t.getUTCFullYear();
  return [y, Math.ceil(((t - Date.UTC(y, 0, 1)) / 864e5 + 1) / 7)];
}
function periodKey(kind, d) {
  if (kind === "week") { const [y, w] = isoWeek(d); return `week:${y}-W${pad(w)}`; }
  return `month:${d.getFullYear()}-${pad(d.getMonth() + 1)}`;
}
function shift(kind, d, n) {
  const x = new Date(d);
  if (kind === "week") x.setDate(x.getDate() + 7 * n);
  else { x.setDate(1); x.setMonth(x.getMonth() + n); }
  return x;
}
const diffClass = (m) => (m > 0 ? "pos" : m < 0 ? "neg" : "");

async function api(path, opts = {}) {
  const init = { method: opts.method || (opts.body ? "POST" : "GET"), headers: {} };
  if (opts.body) { init.headers["Content-Type"] = "application/json"; init.body = JSON.stringify(opts.body); }
  const res = await fetch(path, init);
  let data = null;
  try { data = await res.json(); } catch (_) { /* tomt svar */ }
  if (!res.ok) throw new Error((data && data.error) || `Fel ${res.status}`);
  return data;
}
let toastTimer;
function toast(text, error = false) {
  const t = $("toast");
  t.textContent = text; t.className = "toast" + (error ? " error" : ""); t.hidden = false;
  clearTimeout(toastTimer); toastTimer = setTimeout(() => (t.hidden = true), error ? 4500 : 2500);
}
async function run(fn, ok) {
  try { const r = await fn(); if (ok) toast(typeof ok === "function" ? ok(r) : ok); return r; }
  catch (e) { toast(e.message, true); throw e; }
}

// ------------------------------------------------------------ ark (modal)
let sheetOk = null;
function openSheet(title, html, onOk, okLabel = "Spara") {
  $("sheetTitle").textContent = title;
  $("sheetBody").innerHTML = html;
  $("sheetOk").textContent = okLabel;
  $("sheetOk").hidden = !onOk;
  sheetOk = onOk;
  $("sheetBackdrop").hidden = false;
}
function closeSheet() { $("sheetBackdrop").hidden = true; sheetOk = null; }
$("sheetCancel").onclick = closeSheet;
$("sheetBackdrop").addEventListener("click", (e) => { if (e.target.id === "sheetBackdrop") closeSheet(); });
$("sheetOk").onclick = async () => {
  if (!sheetOk) return closeSheet();
  try { if ((await sheetOk()) !== false) closeSheet(); } catch (e) { toast(e.message, true); }
};

// ------------------------------------------------------------ flikar
document.querySelectorAll("#tabbar button").forEach((b) => (b.onclick = () => showPage(b.dataset.page)));
function showPage(p) {
  S.page = p;
  document.querySelectorAll("#tabbar button").forEach((b) => b.classList.toggle("active", b.dataset.page === p));
  document.querySelectorAll(".page").forEach((s) => s.classList.toggle("active", s.id === `page-${p}`));
  window.scrollTo(0, 0);
  if (p === "history") loadHistory();
  if (p === "report") loadReport();
  if (p === "settings") loadSettings();
}

// ------------------------------------------------------------ idag
async function refresh() {
  try { S.status = await api("api/status"); renderToday(); }
  catch (e) { console.warn(e); }
}
function jobById(id) { return (S.status?.jobs || []).find((j) => j.id === id); }

function renderToday() {
  const st = S.status; if (!st) return;
  const now = new Date();
  $("todayDate").textContent = `${WD_LONG[(now.getDay() + 6) % 7]} ${now.getDate()} ${MONTHS[now.getMonth()]}`;
  $("warning").hidden = !st.warning; $("warning").textContent = st.warning || "";
  $("holiday").hidden = !st.holiday; $("holiday").textContent = st.holiday ? `Helgdag: ${st.holiday}` : "";

  const run = st.running;
  const p = $("punch");
  p.className = "punch " + (run ? "out" : "in");
  $("punchLabel").textContent = run ? "Checka ut" : "Checka in";
  const cur = jobById(run ? run.job_id : st.current_job);
  $("breakRow").hidden = !run;
  $("punchSub").textContent = run ? `${cur ? cur.name + " · " : ""}sedan ${hhmm(run.start)}` : (cur ? cur.name : "");
  tick();

  // Jobbchips
  const chips = (st.jobs || []).filter((j) => !j.archived).map((j) => {
    const active = (run ? run.job_id : st.current_job) === j.id;
    return `<button class="chip${active ? " active" : ""}" style="--c:${esc(j.color)}" data-job="${j.id}"><span class="dot" style="background:${esc(j.color)}"></span>${esc(j.name)}</button>`;
  });
  chips.push(`<button class="chip add" data-job="new">+ Jobb</button>`);
  $("jobChips").innerHTML = chips.join("");

  const t = st.today_summary;
  $("sToday").textContent = hm(t.worked_min);
  $("sWeek").textContent = hm(st.week_min);
  $("sWeekN").textContent = st.week_normal_min ? `av ${hm(st.week_normal_min)}` : "";
  $("sFlex").textContent = st.flex_min == null ? "–" : hm(st.flex_min, true);
  $("sFlex").className = "stat-v " + diffClass(st.flex_min || 0);

  $("todayEntries").innerHTML = (t.entries || []).map(entryRow).join("")
    || `<div class="item muted">Inga pass än idag</div>`;
  bindEntryRows($("todayEntries"));

  const note = $("todayNote");
  if (document.activeElement !== note && !note.dataset.dirty) note.value = st.today_note || "";
  const abs = $("todayAbsence");
  if (!abs.options.length) fillAbsence(abs);
  abs.value = st.today_absence || "";
}

function entryRow(e) {
  const stop = e.running ? "pågår" : hhmm(e.stop) + (e.stop && e.stop.slice(0, 10) !== e.start.slice(0, 10) ? " (+1)" : "");
  const brk = e.break_min ? ` · rast ${e.break_min} min` : "";
  const ob = Object.entries(e.ob || {}).map(([k, v]) => `${k} ${hm(v)}`).join(", ");
  return `<div class="item" data-entry="${e.id}">
    <span class="dot" style="background:${esc(e.color)}"></span>
    <div class="item-main"><div class="item-title">${hhmm(e.start)}–${stop}</div>
      <div class="item-sub">${esc(e.job)}${brk}${ob ? " · " + esc(ob) : ""}</div></div>
    <span class="item-val">${hm(e.worked_min)}</span><span class="chev">›</span></div>`;
}
function bindEntryRows(root) {
  root.querySelectorAll("[data-entry]").forEach((el) => (el.onclick = (ev) => { ev.stopPropagation(); editEntry(Number(el.dataset.entry)); }));
}

function tick() {
  const st = S.status; if (!st) return;
  $("clockNow").textContent = new Date().toLocaleTimeString("sv-SE", { hour: "2-digit", minute: "2-digit" });
  if (st.running) {
    const mins = (Date.now() - parseLocal(st.running.start).getTime()) / 60000;
    const s = Math.max(0, Math.floor(mins * 60));
    $("punchTimer").textContent = `${Math.floor(s / 3600)}:${pad(Math.floor(s / 60) % 60)}:${pad(s % 60)}`;
  } else {
    $("punchTimer").textContent = `Idag ${hm(st.today_summary.worked_min)}`;
  }
}
setInterval(tick, 1000);

$("punch").onclick = async () => {
  const p = $("punch"); p.classList.add("busy");
  try {
    if (S.status.running) await run(() => api("api/checkout", { body: {} }), (r) => `Utcheckad ${hhmm(r.stop)}`);
    else await run(() => api("api/checkin", { body: {} }), "Incheckad");
    if (navigator.vibrate) navigator.vibrate(30);
  } catch (_) { /* visat */ }
  p.classList.remove("busy");
  refresh();
};

$("breakBtns").addEventListener("click", async (e) => {
  const b = e.target.closest("[data-brk]"); if (!b || b.disabled) return;
  b.disabled = true;
  try {
    await run(() => api("api/break", { body: { minutes: Number(b.dataset.brk) } }),
      (r) => `Rast ${hhmm(r.break_from)}–${hhmm(r.break_to)} registrerad` + (r.break_min !== r.added_min ? ` (totalt ${r.break_min} min)` : ""));
    if (navigator.vibrate) navigator.vibrate(30);
  } catch (_) { /* visat */ }
  b.disabled = false;
  refresh();
});

$("punchOther").onclick = () => {
  const running = !!S.status.running;
  const cur = jobById(running ? S.status.running.job_id : S.status.current_job);
  const defBreak = running && cur ? cur.break_min : 0;
  openSheet(running ? "Checka ut vid annan tid" : "Checka in vid annan tid", `
    <div class="form">
      <label>${running ? "Sluttid" : "Starttid"}<input type="datetime-local" id="otherAt" value="${localInput(new Date())}"></label>
      ${running ? `<label>Rast (minuter)<input type="number" min="0" id="otherBreak" value="${defBreak || 0}"></label>` : ""}
    </div>`, async () => {
    const at = $("otherAt").value;
    if (running) await run(() => api("api/checkout", { body: { at, break_min: Number($("otherBreak").value || 0) } }), "Utcheckad");
    else await run(() => api("api/checkin", { body: { at } }), "Incheckad");
    refresh();
  }, running ? "Checka ut" : "Checka in");
};

$("jobChips").addEventListener("click", async (e) => {
  const b = e.target.closest("[data-job]"); if (!b) return;
  if (b.dataset.job === "new") return editJob(null);
  const id = Number(b.dataset.job);
  const run_ = S.status.running;
  if (run_ && run_.job_id !== id) {
    const j = jobById(id);
    openSheet(`Byt till ${j.name}`, `
      <p class="muted">Du är incheckad på ${esc(jobById(run_.job_id)?.name || "inget jobb")}.</p>
      <button class="btn primary" id="swNow">Byt nu – checka ut och in på ${esc(j.name)}</button>
      <button class="btn" id="swFix">Ändra pågående pass till ${esc(j.name)}</button>`, null);
    $("swNow").onclick = async () => { await run(() => api("api/switch", { body: { job_id: id } }), `Bytt till ${j.name}`); closeSheet(); refresh(); };
    $("swFix").onclick = async () => { await run(() => api("api/select_job", { body: { job_id: id, update_running: true } }), "Ändrat"); closeSheet(); refresh(); };
    return;
  }
  await run(() => api("api/select_job", { body: { job_id: id } }));
  refresh();
});

function fillAbsence(sel) {
  sel.innerHTML = `<option value="">Ingen</option>` + Object.entries(S.absence).map(([k, v]) => `<option value="${k}">${esc(v)}</option>`).join("");
}
let noteTimer;
$("todayNote").addEventListener("input", () => {
  $("todayNote").dataset.dirty = "1"; $("noteSaved").textContent = "";
  clearTimeout(noteTimer); noteTimer = setTimeout(saveTodayNote, 1200);
});
$("todayNote").addEventListener("blur", () => { clearTimeout(noteTimer); saveTodayNote(); });
async function saveTodayNote() {
  const n = $("todayNote");
  if (!n.dataset.dirty) return;
  try {
    await api("api/day", { body: { day: S.status.today, note: n.value } });
    delete n.dataset.dirty; $("noteSaved").textContent = "Sparat ✓";
  } catch (e) { toast(e.message, true); }
}
$("todayAbsence").onchange = async (e) => {
  await run(() => api("api/day", { body: { day: S.status.today, absence: e.target.value } }), "Sparat");
  refresh();
};

// ------------------------------------------------------------ redigera pass
function jobOptions(selected, includeArchived = false) {
  return `<option value="">Inget jobb</option>` + (S.status?.jobs || [])
    .filter((j) => includeArchived || !j.archived || j.id === selected)
    .map((j) => `<option value="${j.id}"${j.id === selected ? " selected" : ""}>${esc(j.name)}${j.archived ? " (arkiverat)" : ""}</option>`).join("");
}
let entryCache = {};
const dayNotes = {};
function rememberEntries(days) {
  (days || []).forEach((d) => { dayNotes[d.date] = d.note || ""; d.entries.forEach((e) => (entryCache[e.id] = e)); });
}
const noteFor = (day) => (S.status && day === S.status.today ? S.status.today_note || "" : dayNotes[day] || "");

function editEntry(id, day) {
  const e = id ? entryCache[id] || (S.status.today_summary.entries || []).find((x) => x.id === id) : null;
  const base = day || ymd(new Date());
  const cur = jobById(S.status.current_job);
  const v = e ? { job: e.job_id, start: e.start.slice(0, 16), stop: e.stop ? e.stop.slice(0, 16) : "", brk: e.break_min }
    : { job: S.status.current_job, start: `${base}T07:00`, stop: `${base}T16:00`, brk: cur ? cur.break_min : 0 };
  openSheet(e ? "Ändra pass" : "Nytt pass", `
    <div class="form">
      <label>Jobb<select id="eJob">${jobOptions(v.job, true)}</select></label>
      <label>Start<input type="datetime-local" id="eStart" value="${v.start}"></label>
      <label>Slut ${e && e.running ? '<span class="muted">(tomt = pågår)</span>' : ""}<input type="datetime-local" id="eStop" value="${v.stop}"></label>
      <label>Rast (minuter)<input type="number" min="0" step="5" id="eBreak" value="${v.brk || 0}"></label>
      <div class="muted small" id="eCalc"></div>
      <label>Anteckning för dagen <span class="muted">(valfritt)</span><textarea id="eNote" rows="3" placeholder="Vad gjorde du?">${esc(noteFor(v.start.slice(0, 10)))}</textarea></label>
      ${e ? '<button class="btn danger" id="eDelete" type="button">Ta bort pass</button>' : ""}
    </div>`, async () => {
    const body = { id: e ? e.id : null, job_id: $("eJob").value || null, start: $("eStart").value,
      stop: $("eStop").value || null, break_min: Number($("eBreak").value || 0) };
    const note = $("eNote").value, day = body.start.slice(0, 10);
    await run(() => api("api/entry", { body }), "Sparat");
    if (note !== noteFor(day)) {
      await run(() => api("api/day", { body: { day, note } }));
      dayNotes[day] = note;
    }
    afterChange();
  });
  const calc = () => {
    const a = $("eStart").value, b = $("eStop").value;
    if (!a || !b) return ($("eCalc").textContent = "");
    const m = (parseLocal(b) - parseLocal(a)) / 60000 - Number($("eBreak").value || 0);
    $("eCalc").textContent = m >= 0 ? `Arbetad tid: ${hm(m)} h` : "Sluttiden är före starttiden";
  };
  ["eStart", "eStop", "eBreak"].forEach((x) => $(x).addEventListener("input", calc));
  $("eStart").addEventListener("change", () => {
    // Flytta sluttidens datum med när startdatumet ändras
    const a = $("eStart").value, b = $("eStop").value;
    if (a && b && b.slice(0, 10) < a.slice(0, 10)) $("eStop").value = a.slice(0, 10) + b.slice(10);
    calc();
  });
  calc();
  if (e) $("eDelete").onclick = async () => {
    if (!confirm("Ta bort passet?")) return;
    await run(() => api(`api/entry/${e.id}`, { method: "DELETE" }), "Borttaget");
    closeSheet(); afterChange();
  };
}
function afterChange() { refresh(); if (S.page === "history") loadHistory(); if (S.page === "report") loadReport(); }

function editDay(d) {
  const entries = d.entries.map(entryRow).join("");
  openSheet(`${d.weekday} ${Number(d.date.slice(8))} ${MONTHS[Number(d.date.slice(5, 7)) - 1]}`, `
    <div class="form">
      ${d.holiday ? `<div class="banner info">${esc(d.holiday)}</div>` : ""}
      <div class="list" id="dayEntries">${entries}</div>
      <button class="btn" id="dayAdd" type="button">+ Lägg till pass</button>
      <label style="margin-top:12px">Beskrivning<textarea id="dayNote" rows="4" placeholder="Vad gjorde du?">${esc(d.note)}</textarea></label>
      <label>Frånvaro<select id="dayAbs"></select></label>
    </div>`, async () => {
    await run(() => api("api/day", { body: { day: d.date, note: $("dayNote").value, absence: $("dayAbs").value } }), "Sparat");
    afterChange();
  });
  fillAbsence($("dayAbs")); $("dayAbs").value = d.absence || "";
  bindEntryRows($("dayEntries"));
  $("dayAdd").onclick = () => editEntry(null, d.date);
}

// ------------------------------------------------------------ historik
document.querySelectorAll("#histKind button").forEach((b) => (b.onclick = () => {
  S.hist.kind = b.dataset.kind;
  document.querySelectorAll("#histKind button").forEach((x) => x.classList.toggle("active", x === b));
  loadHistory();
}));
$("histPrev").onclick = () => { S.hist.anchor = shift(S.hist.kind, S.hist.anchor, -1); loadHistory(); };
$("histNext").onclick = () => { S.hist.anchor = shift(S.hist.kind, S.hist.anchor, 1); loadHistory(); };
$("addEntryBtn").onclick = () => editEntry(null);

function summaryCards(s) {
  const cards = [[`Arbetat`, hm(s.worked_min), `${s.workdays} arbetsdag${s.workdays === 1 ? "" : "ar"}`]];
  if (s.diff_min != null) cards.push([`Över-/undertid`, hm(s.diff_min, true), `normaltid ${hm(s.normal_min)}`, diffClass(s.diff_min)]);
  if (s.flex_min != null) cards.push([`Flexsaldo`, hm(s.flex_min, true), "totalt", diffClass(s.flex_min)]);
  Object.entries(s.ob || {}).forEach(([k, v]) => cards.push([k, hm(v), ""]));
  Object.entries(s.absence || {}).forEach(([k, v]) => cards.push([S.absence[k] || k, String(v), v === 1 ? "dag" : "dagar"]));
  if (Object.keys(s.per_job || {}).length > 1) Object.entries(s.per_job).forEach(([k, v]) => cards.push([k, hm(v), "jobb"]));
  return cards.map(([k, v, sub, cls]) => `<div class="stat"><span class="stat-k">${esc(k)}</span><span class="stat-v ${cls || ""}">${v}</span><span class="stat-s">${esc(sub)}</span></div>`).join("");
}
function periodTitle(data) {
  const a = data.from, b = data.to;
  return `${esc(data.title)}<small>${Number(a.slice(8))}/${Number(a.slice(5, 7))} – ${Number(b.slice(8))}/${Number(b.slice(5, 7))}</small>`;
}

async function loadHistory() {
  const key = periodKey(S.hist.kind, S.hist.anchor);
  let data;
  try { data = await api(`api/period?period=${encodeURIComponent(key)}`); } catch (e) { return toast(e.message, true); }
  rememberEntries(data.days);
  $("histTitle").innerHTML = periodTitle(data);
  $("histSummary").innerHTML = summaryCards(data);
  const today = ymd(new Date());
  const days = data.days.slice().reverse();
  $("histDays").innerHTML = days.map((d, i) => {
    const tags = [d.holiday ? `<span class="tag red">${esc(d.holiday)}</span>` : "", d.absence ? `<span class="tag">${esc(S.absence[d.absence] || d.absence)}</span>` : ""].join("");
    const diff = d.normal_min || d.worked_min ? `<small class="${diffClass(d.diff_min)}">${hm(d.diff_min, true)}</small>` : "";
    return `<div class="day${d.date === today ? " today" : ""}" data-day="${i}">
      <div class="day-head"><span class="day-name">${esc(d.weekday)} ${Number(d.date.slice(8))}/${Number(d.date.slice(5, 7))}${tags}</span>
        <span class="day-total">${hm(d.worked_min)}${diff}</span></div>
      ${d.entries.map(entryRow).join("")}
      ${d.note ? `<div class="day-note">${esc(d.note)}</div>` : (d.date <= today ? `<div class="day-note add">+ Lägg till anteckning</div>` : "")}
    </div>`;
  }).join("") || `<div class="empty">Inga pass i perioden</div>`;
  $("histDays").querySelectorAll(".day").forEach((el) => {
    const d = days[Number(el.dataset.day)];
    el.onclick = () => editDay(d);
    bindEntryRows(el);
  });
}

// ------------------------------------------------------------ rapport
document.querySelectorAll("#repKind button").forEach((b) => (b.onclick = () => {
  S.rep.kind = b.dataset.kind;
  document.querySelectorAll("#repKind button").forEach((x) => x.classList.toggle("active", x === b));
  S.rep.anchor = shift(S.rep.kind, new Date(), -1);
  loadReport();
}));
$("repPrev").onclick = () => { S.rep.anchor = shift(S.rep.kind, S.rep.anchor, -1); loadReport(); };
$("repNext").onclick = () => { S.rep.anchor = shift(S.rep.kind, S.rep.anchor, 1); loadReport(); };
$("repJob").onchange = loadReport;

async function loadReport() {
  if (!S.rep.anchor) S.rep.anchor = shift(S.rep.kind, new Date(), -1);
  if (!S.settings) await loadSettingsData();
  const sel = $("repJob"), keep = sel.value;
  sel.innerHTML = `<option value="">Alla jobb</option>` + (S.status?.jobs || []).map((j) => `<option value="${j.id}">${esc(j.name)}</option>`).join("");
  sel.value = keep;
  const key = periodKey(S.rep.kind, S.rep.anchor);
  const q = `period=${encodeURIComponent(key)}${sel.value ? `&job=${sel.value}` : ""}`;
  let data;
  try { data = await api(`api/period?${q}`); } catch (e) { return toast(e.message, true); }
  $("repTitle").innerHTML = periodTitle(data);
  $("repSummary").innerHTML = summaryCards(data);
  $("repView").href = `api/report.pdf?${q}`;
  $("repDownload").href = `api/report.pdf?${q}&download=1`;
  if (!$("repTo").value) $("repTo").value = S.settings.values.mail_to || "";
  const ready = !!S.settings.values.smtp_host;
  $("repSend").disabled = !ready;
  $("repMailHint").textContent = ready ? "" : "Ställ in e-post under Inställningar för att kunna skicka.";
  $("repSend").onclick = async () => {
    $("repSend").disabled = true;
    try { await run(() => api("api/mail", { body: { period: key, job: sel.value || null, to: $("repTo").value } }), (r) => `Skickat till ${r.to}`); }
    catch (_) { /* visat */ }
    $("repSend").disabled = false;
  };
}

// ------------------------------------------------------------ inställningar
async function loadSettingsData() {
  const d = await api("api/settings");
  S.settings = d; S.absence = d.absence_types; S.ha = d.ha;
}

async function loadSettings() {
  await loadSettingsData();
  const v = S.settings.values;
  renderJobs();
  $("normalHours").innerHTML = WD.map((w, i) => `<label>${w}<input type="number" min="0" max="24" step="0.25" data-wd="${i}" value="${v.normal_hours[i]}"></label>`).join("");
  $("setHolidays").checked = v.holidays;
  $("setFlexStart").value = v.flex_start || "";
  $("setFlexInitial").value = v.flex_initial_h;
  $("setLongWarn").value = v.long_shift_warn_h;
  $("setRound").value = String(v.round_min ?? 15);
  renderOb(v.ob_rules);
  $("setName").value = v.mail_name; $("setMailTo").value = v.mail_to; $("setHost").value = v.smtp_host;
  $("setPort").value = v.smtp_port; $("setSec").value = v.smtp_security; $("setUser").value = v.smtp_user;
  $("setPass").value = v.smtp_password; $("setFrom").value = v.mail_from;
  $("setAutoWeek").checked = v.auto_week; $("setAutoMonth").checked = v.auto_month; $("setAutoTime").value = v.auto_time;
  $("setAutoJob").innerHTML = `<option value="0">Alla jobb</option>` + (S.status?.jobs || []).map((j) => `<option value="${j.id}">${esc(j.name)}</option>`).join("");
  $("setAutoJob").value = String(v.auto_job || 0);
  $("setSensors").checked = v.ha_sensors;
  $("logList").innerHTML = (S.status?.log || []).slice().reverse().map((l) =>
    `<div class="item"><div class="item-main"><div class="item-sub">${esc(l.ts.slice(0, 16).replace("T", " "))}</div><div>${esc(l.text)}</div></div></div>`).join("");
}

function renderJobs() {
  const jobs = S.status?.jobs || [];
  $("jobList").innerHTML = jobs.map((j) => `<div class="item" data-jobedit="${j.id}">
    <span class="dot" style="background:${esc(j.color)}"></span>
    <div class="item-main"><div class="item-title">${esc(j.name)}${j.archived ? ' <span class="muted">(arkiverat)</span>' : ""}</div>
    <div class="item-sub">${j.break_min ? `Rast ${j.break_min} min` : "Ingen förvald rast"}${j.counts_normal ? "" : " · räknas inte mot normaltid"}</div></div>
    <span class="chev">›</span></div>`).join("") || "";
  $("jobList").querySelectorAll("[data-jobedit]").forEach((el) => (el.onclick = () => editJob(Number(el.dataset.jobedit))));
}
$("addJob").onclick = () => editJob(null);

function editJob(id) {
  const j = id ? jobById(id) : { name: "", color: COLORS[(S.status?.jobs || []).length % COLORS.length], break_min: 0, counts_normal: 1, archived: 0 };
  let color = j.color;
  openSheet(id ? "Ändra jobb" : "Nytt jobb", `
    <div class="form">
      <label>Namn<input id="jName" value="${esc(j.name)}" placeholder="t.ex. Elfirman" maxlength="60"></label>
      <label>Färg</label><div class="colors" id="jColors">${COLORS.map((c) => `<button type="button" data-c="${c}" style="background:${c}" class="${c === color ? "on" : ""}"></button>`).join("")}</div>
      <label>Förvald rast (minuter, dras av vid utcheckning)<input type="number" min="0" step="5" id="jBreak" value="${j.break_min}"></label>
      <label class="toggle-row">Räknas mot normaltid och flex<input type="checkbox" id="jCounts" ${j.counts_normal ? "checked" : ""}></label>
      ${id ? `<label class="toggle-row">Arkiverat (dölj)<input type="checkbox" id="jArch" ${j.archived ? "checked" : ""}></label>
      <button class="btn danger" id="jDel" type="button">Ta bort jobb</button>` : ""}
    </div>`, async () => {
    const body = { id, name: $("jName").value, color, break_min: Number($("jBreak").value || 0),
      counts_normal: $("jCounts").checked, archived: id ? $("jArch").checked : false };
    const saved = await run(() => api("api/job", { body }), "Sparat");
    if (!id) await api("api/select_job", { body: { job_id: saved.id } });
    await refresh(); if (S.page === "settings") renderJobs();
  });
  $("jColors").onclick = (e) => {
    const b = e.target.closest("[data-c]"); if (!b) return;
    color = b.dataset.c;
    $("jColors").querySelectorAll("button").forEach((x) => x.classList.toggle("on", x === b));
  };
  if (id) $("jDel").onclick = async () => {
    if (!confirm("Ta bort jobbet? Har det pass i historiken arkiveras det i stället.")) return;
    await run(() => api(`api/job/${id}`, { method: "DELETE" }), "Klart");
    closeSheet(); await refresh(); renderJobs();
  };
}

let obRules = [];
function renderOb(rules) {
  obRules = JSON.parse(JSON.stringify(rules || []));
  drawOb();
}
function drawOb() {
  const dayBtns = (r, i) => [...WD.map((w, d) => [d, w]), ["h", "helgdag"]].map(([d, w]) =>
    `<button type="button" data-r="${i}" data-d="${d}" class="${r.days.includes(d) ? "on" : ""}">${w}</button>`).join("");
  $("obRules").innerHTML = obRules.map((r, i) => `<div class="ob form">
    <div class="row-between" style="margin:0 0 8px"><input data-r="${i}" data-f="name" value="${esc(r.name)}" style="font-weight:600">
      <button class="link danger" data-del="${i}" type="button">Ta bort</button></div>
    <div class="daypick">${dayBtns(r, i)}</div>
    <div class="two"><label>Från<input type="time" data-r="${i}" data-f="start" value="${r.start}"></label>
      <label>Till<input type="time" data-r="${i}" data-f="end" value="${r.end === "24:00" ? "00:00" : r.end}"></label></div>
  </div>`).join("");
  $("obRules").querySelectorAll("input[data-f]").forEach((inp) => (inp.oninput = () => {
    let val = inp.value;
    if (inp.dataset.f === "end" && val === "00:00") val = "24:00";
    obRules[Number(inp.dataset.r)][inp.dataset.f] = val;
  }));
  $("obRules").querySelectorAll(".daypick button").forEach((b) => (b.onclick = () => {
    const r = obRules[Number(b.dataset.r)], d = b.dataset.d === "h" ? "h" : Number(b.dataset.d);
    r.days = r.days.includes(d) ? r.days.filter((x) => x !== d) : [...r.days, d];
    b.classList.toggle("on");
  }));
  $("obRules").querySelectorAll("[data-del]").forEach((b) => (b.onclick = () => { obRules.splice(Number(b.dataset.del), 1); drawOb(); }));
}
$("addOb").onclick = () => { obRules.push({ name: "OB", days: [0, 1, 2, 3, 4], start: "18:00", end: "24:00" }); drawOb(); };

function collectSettings() {
  return {
    normal_hours: [...document.querySelectorAll("#normalHours input")].map((i) => Number(i.value || 0)),
    holidays: $("setHolidays").checked, flex_start: $("setFlexStart").value, flex_initial_h: Number($("setFlexInitial").value || 0),
    long_shift_warn_h: Number($("setLongWarn").value || 0), round_min: Number($("setRound").value || 0), ob_rules: obRules,
    mail_name: $("setName").value, mail_to: $("setMailTo").value, smtp_host: $("setHost").value.trim(),
    smtp_port: Number($("setPort").value || 587), smtp_security: $("setSec").value, smtp_user: $("setUser").value.trim(),
    smtp_password: $("setPass").value, mail_from: $("setFrom").value.trim(),
    auto_week: $("setAutoWeek").checked, auto_month: $("setAutoMonth").checked, auto_time: $("setAutoTime").value || "07:00",
    auto_job: Number($("setAutoJob").value || 0), ha_sensors: $("setSensors").checked,
  };
}
$("setSec").onchange = () => { const p = { starttls: 587, ssl: 465, none: 25 }[$("setSec").value]; if (p) $("setPort").value = p; };
$("saveSettings").onclick = async () => {
  await run(() => api("api/settings", { body: collectSettings() }), "Inställningarna är sparade");
  await loadSettings(); refresh();
};
$("testMail").onclick = async () => {
  await run(() => api("api/settings", { body: collectSettings() }));
  await run(() => api("api/test_mail", { body: {} }), (r) => `Testmejl skickat till ${r.to}`);
};

// ------------------------------------------------------------ start
(async function init() {
  try { await loadSettingsData(); } catch (_) { /* visas vid nästa försök */ }
  await refresh();
  const start = location.hash.slice(1);
  if (["history", "report", "settings"].includes(start)) showPage(start);
  setInterval(() => { if (document.visibilityState === "visible" && $("sheetBackdrop").hidden) refresh(); }, 30000);
  document.addEventListener("visibilitychange", () => { if (document.visibilityState === "visible") refresh(); });
})();
