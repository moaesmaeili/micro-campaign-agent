// Coral demo. Model output arrives as HTML rendered server-side with raw HTML
// disabled; everything else is inserted as escaped text.

const $ = (s) => document.querySelector(s);
const esc = (s) => String(s ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
const money = (n) => "$" + Math.round(n).toLocaleString("en-US");
const nice = (s) => String(s).replace(/_/g, " ").replace(/^./, (c) => c.toUpperCase());

// The API can live on another site (GitHub Pages page + Render server), so sign-in
// is a bearer token kept in this browser, not a cookie.
const API = (window.CORAL_API || "").replace(/\/$/, "");
let token = localStorage.getItem("coral_token");
const auth = () => (token ? { Authorization: "Bearer " + token } : {});
const api = async (path, opts = {}) => {
  const res = await fetch(API + path, { ...opts, headers: { "Content-Type": "application/json", ...auth() } });
  const data = await res.json().catch(() => ({}));
  if (!res.ok) throw Object.assign(new Error(data.detail || "Something went wrong."), { status: res.status });
  return data;
};
// Free hosting sleeps when idle. If a request is slow, show a calm status line with a
// one-minute countdown, and quietly retry while the server starts.
const wakeEl = $("#wake");
const WAIT_S = 60;
function waking(make, text) {
  const start = Date.now();
  let tick;
  const render = () => {
    const gone = (Date.now() - start) / 1000, left = Math.max(0, Math.ceil(WAIT_S - gone));
    wakeEl.innerHTML = `<span class="spin" aria-hidden="true"></span>
      <span class="wtext">${text}</span>
      <b class="count">${left ? `0:${String(left).padStart(2, "0")}` : "Almost there…"}</b>
      <span class="wbar"><i style="width:${Math.min(100, (gone / WAIT_S) * 100)}%"></i></span>`;
  };
  const t = setTimeout(() => { wakeEl.hidden = false; render(); tick = setInterval(render, 1000); }, 1500);
  const attempt = async () => {
    try { return await make(); }
    catch (err) {  // no status = the server isn't answering yet; keep trying for a while
      if (!err.status && Date.now() - start < (WAIT_S + 30) * 1000) { await new Promise((r) => setTimeout(r, 4000)); return attempt(); }
      throw err;
    }
  };
  return attempt().finally(() => { clearTimeout(t); clearInterval(tick); wakeEl.hidden = true; });
}

// ------------------------------------------------------------------ dotted background
(function dots() {
  const c = $("#dots"), ctx = c.getContext("2d");
  const draw = () => {
    const dpr = window.devicePixelRatio || 1, w = innerWidth, h = innerHeight;
    c.width = w * dpr; c.height = h * dpr; ctx.scale(dpr, dpr);
    let seed = 7; const rnd = () => ((seed = (seed * 16807) % 2147483647) / 2147483647);
    const cx = w / 2, cy = h * 0.42, rx = Math.min(w * 0.46, 620), ry = Math.min(h * 0.46, 420);
    for (let i = 0; i < 2600; i++) {   // a soft ring of many small dots, a few of them coral
      const a = rnd() * Math.PI * 2, r = 0.78 + Math.pow(rnd(), 2) * 0.5 * (rnd() < .5 ? -1 : 1);
      const x = cx + Math.cos(a) * rx * r, y = cy + Math.sin(a) * ry * r;
      ctx.fillStyle = rnd() < .08 ? "#c8432b" : "rgba(36,34,32,.55)";
      ctx.globalAlpha = 0.25 + rnd() * 0.6;
      ctx.fillRect(x, y, rnd() < .85 ? 1.2 : 2, 1.2);
    }
  };
  draw(); addEventListener("resize", draw);
})();

// ------------------------------------------------------------------ auth
let me = null, overview = null, pendingEmail = "";
const DEFAULT_HINT = "15 free credits · synthetic data · nothing is ever sent";
const getOverview = async () => (overview ||= await api("/api/overview"));

async function boot() {
  showLanding();
  if (!token) return;
  try { me = await waking(() => api("/api/me"), "Connecting to Coral. The server is starting up, so this can take up to a minute."); showApp(); }
  catch (err) { if (err.status === 401) forget(); else signinMsg("Can't reach the server right now. Try again in a minute.", true); }
}
function forget() { token = null; localStorage.removeItem("coral_token"); }

function showLanding() {
  document.body.classList.remove("in");
  $("#landing").hidden = false;
  ["#appnav", "#credits", "#signout"].forEach((s) => ($(s).hidden = true));
  document.querySelectorAll(".view").forEach((v) => (v.hidden = true));
  $("#email").focus();
}

function signinMsg(text, error = false) { $("#signin-msg").textContent = text; $("#signin-msg").classList.toggle("error", error); }

$("#step-email").addEventListener("submit", async (e) => {
  e.preventDefault();
  const btn = e.submitter, label = btn.textContent; btn.disabled = true; btn.textContent = "Sending…";
  pendingEmail = $("#email").value.trim();
  try {
    await waking(() => api("/api/auth/start", { method: "POST", body: JSON.stringify({ email: pendingEmail }) }),
      "Sending your sign-in code. Our email server is busy right now, so it can take up to a minute.");
    $("#step-email").hidden = true; $("#step-code").hidden = false; $("#code").focus();
    $("#signin-msg").innerHTML = `We sent a code to ${esc(pendingEmail)} · check spam too · <button class="link" id="change">change email</button>`;
    $("#signin-msg").classList.remove("error");
    $("#change").onclick = () => { $("#step-code").hidden = true; $("#step-email").hidden = false; signinMsg(DEFAULT_HINT); };
  } catch (err) { signinMsg(err.status ? err.message : "We couldn't reach the email server. Please try again in a moment.", true); }
  btn.disabled = false; btn.textContent = label;
});

$("#step-code").addEventListener("submit", async (e) => {
  e.preventDefault();
  const btn = e.submitter; btn.disabled = true;
  try {
    const r = await api("/api/auth/verify", { method: "POST", body: JSON.stringify({ email: pendingEmail, code: $("#code").value }) });
    token = r.token; localStorage.setItem("coral_token", token);
    me = await api("/api/me");
    showApp();
  } catch (err) { signinMsg(err.message, true); }
  btn.disabled = false;
});

$("#signout").addEventListener("click", () => {
  // Sign out here at once; tell the server in the background (it may be asleep on free hosting).
  fetch(API + "/api/auth/logout", { method: "POST", keepalive: true, headers: auth() }).catch(() => {});
  forget(); location.reload();
});

// ------------------------------------------------------------------ app shell
function showApp() {
  document.body.classList.add("in");
  $("#landing").hidden = true;
  ["#appnav", "#credits", "#signout"].forEach((s) => ($(s).hidden = false));
  updateCredits();
  api("/api/chat/new", { method: "POST" }).catch(() => {});  // a reload starts a fresh conversation
  show("chat");
}
function updateCredits() {
  const n = me.credits_left;
  $("#credits").textContent = `${n} of ${me.credits_total} credits`;
  $("#chat-hint").textContent = n > 0 ? `1 credit per message · ${n} left` : "No credits left. The cohort explorer and the example are still open.";
  $("#send").disabled = n <= 0 || busy;
}
function show(view) {
  document.querySelectorAll(".appnav button").forEach((b) => b.classList.toggle("on", b.dataset.view === view));
  document.querySelectorAll(".view").forEach((v) => (v.hidden = v.id !== "view-" + view));
  if (view === "cohorts" && !$("#cx-playbook").options.length) initCohorts();
  if (view === "example" && !$("#example").innerHTML) loadExample();
  if (view === "chat") $("#msg").focus();
}
document.querySelectorAll(".appnav button").forEach((b) => b.addEventListener("click", () => show(b.dataset.view)));

// ------------------------------------------------------------------ out of credits
const outro = $("#outro");
for (const d of document.querySelectorAll("dialog.modal")) d.addEventListener("click", (e) => { if (e.target === d) d.close(); });
function showOutro() { if (!outro.open) outro.showModal(); }
$("#outro-close").addEventListener("click", () => outro.close());
outro.addEventListener("click", (e) => { if (e.target === outro) outro.close(); });  // click outside

// ------------------------------------------------------------------ shared rendering
const STEPS = {
  get_crm_overview: () => "Reading the CRM overview",
  list_playbooks: () => "Sizing every playbook in ARR",
  record_recommendation: (i) => `Recommending ${(i.playbook_ids || []).map(nice).join(", ")}`,
  build_cohorts: (i) => `Building cohorts for ${nice(i.playbook_id || "")} at ${Math.round((i.min_similarity || 0) * 100)}% similarity`,
  draft_emails: (i) => `Drafting emails for ${(i.cohort_ids || []).length} cohort(s)`,
  save_campaign_plan: () => "Saving the campaign plan for review",
};
const step = (name, input) => `<p class="step">${esc(STEPS[name] ? STEPS[name](input || {}) : name)}</p>`;
const tags = (t) => esc(t).replace(/\{\{\s*([a-z_]+)\s*\}\}/g, '<span class="tag">{{$1}}</span>');

// Drafts by scope ("chat" is live and pickable, "example" is read-only), and which version each card shows.
const drafts = { chat: new Map(), example: new Map() };
const viewing = new Map();

function draftCard(d, scope) {
  const key = scope + ":" + d.cohort_id, opts = d.options, many = opts.length > 1;
  const cur = viewing.get(key) ?? d.chosen ?? 0, o = opts[cur], c = o.checks || {};
  const issues = [...(c.unverified_numbers || []).map((n) => `number ${n} not in data`), ...(c.unknown_merge_tags || []).map((t) => `tag ${t}`)];
  const state = !many ? "Waiting for approval" : d.chosen == null ? `Pick 1 of ${opts.length}` : `Picked ${"ABC"[d.chosen]}`;
  const tabs = many ? `<div class="tabs" role="tablist">${opts.map((x, i) =>
    `<button role="tab" data-tab="${i}" aria-selected="${i === cur}" class="${i === cur ? "on" : ""}">
       ${"ABC"[i] ?? i + 1} · ${esc(nice(x.angle))}${i === 0 ? ' <small>recommended</small>' : ""}${d.chosen === i ? ' <span class="tick">✓</span>' : ""}
     </button>`).join("")}</div>` : "";
  const pick = many && scope === "chat"
    ? (d.chosen === cur ? `<span class="badge ok">✓ This is the one</span>` : `<button class="pill small" data-choose="${cur}">Use version ${"ABC"[cur]}</button>`)
    : "";
  return `<article class="draft${d.chosen != null ? " chosen" : ""}" data-scope="${scope}" data-cohort="${esc(d.cohort_id)}">
    <div class="top"><span class="label">${esc(d.cohort_id)} · ${d.recipients} people</span><span class="label ${d.chosen == null && many ? "todo" : ""}">${state}</span></div>
    ${tabs}
    ${many && o.angle_rationale ? `<p class="why">${esc(o.angle_rationale)}</p>` : ""}
    <p class="subject">${tags(o.subject)}</p>
    <p class="body">${tags(o.body)}</p>
    <div class="meta">${c.passed ? `<span class="badge ok">Checks passed</span>` : `<span class="badge warn">Review: ${esc(issues.join(", ") || "length")}</span>`}
      <span class="badge">${c.word_count} words</span>${many ? "" : `<span class="badge">${esc(nice(o.angle))}</span>`}</div>
    <details><summary>Preview for the first person</summary><pre>${esc(o.preview_first_recipient)}</pre></details>
    ${pick ? `<div class="pick">${pick}</div>` : ""}
  </article>`;
}
const cardEl = (scope, cid) => [...document.querySelectorAll(`.draft[data-scope="${scope}"]`)].find((el) => el.dataset.cohort === cid);
function rerender(scope, cid) {
  const el = cardEl(scope, cid);
  if (el) el.outerHTML = draftCard(drafts[scope].get(cid), scope);
}

// Example view: switch between versions on a read-only card.
document.addEventListener("click", (e) => {
  const tab = e.target.closest(".draft [data-tab]");
  if (!tab) return;
  const { scope, cohort } = tab.closest(".draft").dataset;
  viewing.set(scope + ":" + cohort, +tab.dataset.tab); rerender(scope, cohort);
});

// ------------------------------------------------------------------ question cards (Claude-style)
// Two kinds: the agent's questions (ask_user), and the email picker, one cohort per step.
const checksBadge = (c) => {
  const issues = [...(c.unverified_numbers || []).map((n) => `number ${n} not in data`), ...(c.unknown_merge_tags || []).map((t) => `tag ${t}`)];
  return c.passed ? `<span class="badge ok">Checks passed</span>` : `<span class="badge warn">Review: ${esc(issues.join(", ") || "length")}</span>`;
};
const optRow = (i, title, sub, on, recommended, attrs) =>
  `<button class="opt${on ? " on" : ""}" ${attrs}><span class="num">${i + 1}</span>
     <span class="otext"><b>${title}</b>${recommended ? "<em>Recommended</em>" : ""}<small>${sub}</small></span></button>`;

let askCount = 0;
function askCard(q) {
  return `<section class="qcard ask" tabindex="-1" data-ask="${++askCount}">
    <div class="qhead"><span class="qchip">Question</span></div>
    <h3>${esc(q.question)}</h3>
    <div class="opts">${(q.options || []).map((o, i) => optRow(i, esc(o.label), esc(o.description), false, i === 0, `data-ans="${esc(o.label)}"`)).join("")}</div>
    <form class="other"><input placeholder="Something else…" maxlength="300" aria-label="Your own answer"><button class="pill small">Send</button></form>
    <p class="hint">Press 1–${(q.options || []).length} to answer · 1 credit</p>
  </section>`;
}
function answer(card, text, btn) {
  if (card.classList.contains("answered") || !text.trim() || busy) return;
  card.classList.add("answered");
  btn?.classList.add("on");
  card.querySelectorAll("button, input").forEach((el) => (el.disabled = true));
  msg.value = text; send();
}

const pickers = [];  // {id, cids, step, sel}
function pickerCard(p) {
  const n = p.cids.length;
  if (p.step >= n) return pickerDone(p);
  const cid = p.cids[p.step], d = drafts.chat.get(cid);
  const sel = p.sel[cid] ?? d.chosen ?? 0, o = d.options[sel], c = o.checks || {};
  const ctx = [`${d.recipients} people at ${d.companies ?? "?"} companies`, d.arr ? `${money(d.arr)} ARR` : "",
    ...Object.entries(d.traits || {}).map(([k, v]) => (TRAIT[k] ? TRAIT[k](v)[1] : nice(v)))].filter(Boolean).join(" · ");
  return `<section class="qcard picker" tabindex="-1" data-picker="${p.id}">
    <div class="qhead"><span class="qchip">Choose emails</span><span class="label">${p.step + 1} of ${n}</span>
      <span class="dots">${p.cids.map((_, i) => `<i class="${i < p.step ? "done" : i === p.step ? "cur" : ""}"></i>`).join("")}</span></div>
    <h3>Which email should <b>${esc(cid)}</b> get?</h3>
    <p class="ctx">${esc(ctx)}</p>
    ${d.picks && Object.keys(d.picks).length ? `<p class="ctx prefs">Earlier picks for people like these: ${Object.entries(d.picks)
      .map(([ang, [k, n]]) => `${esc(nice(ang))} ${k} of ${n}`).join(" · ")}</p>` : ""}
    <div class="opts">${d.options.map((x, i) => optRow(i, esc(nice(x.angle)), tags(x.subject), i === sel, i === 0, `data-opt="${i}"`)).join("")}</div>
    <div class="prev">
      ${o.angle_rationale ? `<p class="why">${esc(o.angle_rationale)}</p>` : ""}
      <p class="subject">${tags(o.subject)}</p>
      <p class="body">${tags(o.body)}</p>
      <div class="meta">${checksBadge(c)}<span class="badge">${c.word_count} words</span></div>
      <details><summary>Preview for the first person</summary><pre>${esc(o.preview_first_recipient)}</pre></details>
    </div>
    <div class="qactions"><span class="hint">1–${d.options.length} to switch · Enter to choose</span><span class="grow"></span>
      ${p.step > 0 ? '<button class="link" data-back>Back</button>' : ""}
      <button class="link" data-skip>Skip</button>
      <button class="pill small" data-use>Use option ${sel + 1} →</button></div>
  </section>`;
}
function pickerDone(p) {
  const picked = [...drafts.chat.values()].filter((d) => d.chosen != null).length;
  const rows = p.cids.map((cid, i) => {
    const d = drafts.chat.get(cid);
    return `<li><span>${esc(cid)}</span><b>${d.chosen != null ? `${d.chosen + 1} · ${esc(nice(d.options[d.chosen].angle))}` : "Skipped"}</b>
      <button class="link" data-goto="${i}">Change</button></li>`;
  }).join("");
  const files = exportLinks
    ? `<a class="pill small" href="${esc(API + exportLinks.files.plan)}" download>↓ coral-plan.md</a>
       <a class="pill small ghost" href="${esc(API + exportLinks.files.recipients)}" download>↓ recipients.csv</a>
       ${exportLinks.files.holdout ? `<a class="pill small ghost" href="${esc(API + exportLinks.files.holdout)}" download>↓ holdout.csv</a>` : ""}
       <span class="hint">Links expire in 24 hours</span>`
    : `<button class="pill small" data-export ${picked ? "" : "disabled"}>Download the plan, recipients and holdout</button>
       <span class="hint">${picked} picked email${picked === 1 ? "" : "s"} in this chat</span>`;
  return `<section class="qcard picker done" tabindex="-1" data-picker="${p.id}">
    <div class="qhead"><span class="qchip">Choose emails</span><span class="label">Done</span></div>
    <h3>${picked ? "Your emails are picked" : "No emails picked"}</h3>
    <ul class="summary">${rows}</ul>
    <div class="files">${files}</div>
    <div class="hsstep"><button class="pill small" data-hubspot ${picked ? "" : "disabled"}>Send to HubSpot →</button>
      <span class="hint">Last step: hand the campaigns to your email tool</span></div>
  </section>`;
}
const pickerEl = (p) => thread.querySelector(`[data-picker="${p.id}"]`);
function renderPicker(p, focus = true) {
  const el = pickerEl(p);
  if (!el) return;
  el.outerHTML = pickerCard(p);
  if (focus) pickerEl(p).focus({ preventScroll: true });
}

let exportLinks = null;

// The last step: a demo HubSpot hand-off. Nothing is sent; the popup says so.
const hubspot = $("#hubspot");
function openHubspot() {
  const picked = [...drafts.chat.values()].filter((d) => d.chosen != null);
  const people = picked.reduce((n, d) => n + (d.recipients || 0), 0);
  $("#hs-title").textContent = `Send ${picked.length} campaign${picked.length === 1 ? "" : "s"} to ${people.toLocaleString()} people`;
  $("#hs-plan").innerHTML = `<div><b>${picked.length}</b><span>campaigns, one per cohort</span></div>
    <div><b>${people.toLocaleString()}</b><span>people across ${picked.reduce((n, d) => n + (d.companies || 0), 0)} companies</span></div>`;
  $("#hs-send").hidden = false; $("#hs-send").disabled = false; $("#hs-send").textContent = "Simulate the send";
  hubspot.querySelector(".hs-done")?.remove();
  hubspot.showModal();
}
$("#hs-send").addEventListener("click", (e) => {
  e.target.disabled = true; e.target.textContent = "Connecting…";
  setTimeout(() => {
    e.target.hidden = true;
    $("#hs-plan").insertAdjacentHTML("afterend", `<p class="hs-done">✓ Demo only: ${esc($("#hs-title").textContent.replace(/^Send/, "Would send"))}. In real life your team approves and schedules them in HubSpot.</p>`);
  }, 900);
});
$("#hs-close").addEventListener("click", () => hubspot.close());
$("#thread").addEventListener("click", async (e) => {
  const ask = e.target.closest(".ask");
  if (ask) {
    const b = e.target.closest("[data-ans]");
    if (b) answer(ask, b.dataset.ans, b);
    return;
  }
  const el = e.target.closest(".picker");
  if (!el) return;
  const p = pickers.find((x) => x.id === +el.dataset.picker), cid = p.cids[p.step];
  const opt = e.target.closest("[data-opt]");
  if (opt) { p.sel[cid] = +opt.dataset.opt; return renderPicker(p); }
  if (e.target.closest("[data-skip]")) { p.step++; return renderPicker(p); }
  if (e.target.closest("[data-back]")) { p.step--; return renderPicker(p); }
  const go = e.target.closest("[data-goto]");
  if (go) { p.step = +go.dataset.goto; return renderPicker(p); }
  if (e.target.closest("[data-use]")) {
    e.target.disabled = true;
    try {
      const d = await api("/api/drafts/choose", { method: "POST",
        body: JSON.stringify({ cohort_id: cid, option: p.sel[cid] ?? drafts.chat.get(cid).chosen ?? 0 }) });
      drafts.chat.set(cid, d); exportLinks = null; p.step++;
      pickers.forEach((x) => x !== p && x.step >= x.cids.length && renderPicker(x, false));  // refresh other summaries
      renderPicker(p);
    } catch (err) { e.target.disabled = false; alert(err.message); }
  }
  if (e.target.closest("[data-hubspot]")) return openHubspot();
  if (e.target.closest("[data-export]")) {
    e.target.disabled = true;
    try { exportLinks = await api("/api/export", { method: "POST" }); }
    catch (err) { alert(err.message); }
    pickers.forEach((x) => x.step >= x.cids.length && renderPicker(x, x === p));
  }
});
$("#thread").addEventListener("submit", (e) => {
  const ask = e.target.closest(".ask");
  if (!ask) return;
  e.preventDefault();
  answer(ask, ask.querySelector("input").value);
});
$("#thread").addEventListener("keydown", (e) => {
  const card = e.target.closest?.(".qcard");
  if (!card || e.target.tagName === "INPUT") return;
  const n = +e.key;
  if (card.classList.contains("ask") && n >= 1) card.querySelectorAll("[data-ans]")[n - 1]?.click();
  if (card.classList.contains("picker")) {
    if (n >= 1) card.querySelectorAll("[data-opt]")[n - 1]?.click();
    if (e.key === "Enter" && e.target === card) { e.preventDefault(); card.querySelector("[data-use]")?.click(); }
  }
});

// ------------------------------------------------------------------ chat
let busy = false;
const thread = $("#thread"), view = $("#view-chat");
view.classList.add("fresh");

const msg = $("#msg");
msg.addEventListener("input", () => { msg.style.height = "auto"; msg.style.height = Math.min(msg.scrollHeight, 200) + "px"; });
msg.addEventListener("keydown", (e) => { if (e.key === "Enter" && !e.shiftKey) { e.preventDefault(); send(); } });
$("#composer").addEventListener("submit", (e) => { e.preventDefault(); send(); });
document.querySelectorAll("#suggest button").forEach((b) => b.addEventListener("click", () => { msg.value = b.textContent; send(); }));
thread.addEventListener("click", (e) => {
  const b = e.target.closest("[data-say]");
  if (b && !busy) { msg.value = b.dataset.say; send(); }
});

function add(html) {
  const w = $("#working");
  w ? w.insertAdjacentHTML("beforebegin", html) : thread.insertAdjacentHTML("beforeend", html);
  scrollTo({ top: document.body.scrollHeight, behavior: "smooth" });
}

async function send() {
  const text = msg.value.trim();
  if (!text || busy) return;
  if (me.credits_left <= 0) return showOutro();
  busy = true; updateCredits();
  msg.value = ""; msg.style.height = "auto";
  view.classList.remove("fresh"); $("#chat-empty").hidden = true; $("#suggest").hidden = true;
  thread.insertAdjacentHTML("beforeend", `<div class="msg user"><div>${esc(text)}</div></div><p class="working" id="working">Thinking</p>`);
  scrollTo({ top: document.body.scrollHeight, behavior: "smooth" });
  let outOfCredits = false;
  try {
    const res = await fetch(API + "/api/chat", { method: "POST",
      headers: { "Content-Type": "application/json", ...auth() }, body: JSON.stringify({ message: text }) });
    if (!res.ok) {
      const err = await res.json().catch(() => ({}));
      if (res.status === 401) { forget(); return location.reload(); }
      if (res.status === 402) outOfCredits = true;
      add(`<p class="error">${esc(err.detail || "Something went wrong.")}</p>`);
      return;
    }
    const reader = res.body.getReader(), dec = new TextDecoder();
    let buf = "";
    for (;;) {
      const { value, done } = await reader.read();
      if (done) break;
      buf += dec.decode(value, { stream: true });
      let i;
      while ((i = buf.indexOf("\n\n")) >= 0) {
        const line = buf.slice(0, i); buf = buf.slice(i + 2);
        if (line.startsWith("data: ")) {
          const ev = JSON.parse(line.slice(6));
          handle(ev);
          if (ev.type === "done" && ev.credits_left <= 0) outOfCredits = true;
        }
      }
    }
  } catch {
    add(`<p class="error">Connection lost. Try again.</p>`);
  } finally {
    $("#working")?.remove();
    busy = false;
    me = await api("/api/me").catch(() => me);
    updateCredits();
    if (outOfCredits) setTimeout(showOutro, 1200);
  }
}

function handle(ev) {
  if (ev.type === "text") add(`<div class="msg agent">${ev.html}</div>`);
  else if (ev.type === "thinking") add(`<details class="think"><summary>Reasoning</summary><div>${esc(ev.text)}</div></details>`);
  else if (ev.type === "tool") {
    const i = ev.text.indexOf("(");
    let input = {}; try { input = JSON.parse(ev.text.slice(i + 1, -1)); } catch {}
    add(step(ev.text.slice(0, i), input));
  } else if (ev.type === "suggest") {
    document.querySelectorAll(".next").forEach((n) => n.remove());  // only the latest suggestions stay
    add(`<div class="next">${ev.items.map((t) => `<button data-say="${esc(t)}">${esc(t)}</button>`).join("")}</div>`);
  } else if (ev.type === "ask") {
    add(askCard(ev));
    setTimeout(() => [...thread.querySelectorAll(".ask")].pop()?.focus({ preventScroll: true }), 50);
  } else if (ev.type === "error") add(`<p class="error">${esc(ev.text)}</p>`);
  else if (ev.type === "done") {
    const fresh = [];
    for (const d of ev.drafts) {
      const old = drafts.chat.get(d.cohort_id);
      drafts.chat.set(d.cohort_id, d);
      if (!old) fresh.push(d);
      else if (JSON.stringify(old.options) !== JSON.stringify(d.options)) {  // redrafted: show it again, below
        cardEl("chat", d.cohort_id)?.remove(); viewing.delete("chat:" + d.cohort_id); fresh.push(d);
      }
    }
    if (fresh.length) {  // walk the visitor through the new drafts, one cohort at a time
      const p = { id: pickers.length + 1, cids: fresh.map((d) => d.cohort_id), step: 0, sel: {} };
      pickers.push(p);
      const next = [...thread.querySelectorAll(".next")].pop();
      next ? next.insertAdjacentHTML("beforebegin", pickerCard(p)) : add(pickerCard(p));
      setTimeout(() => { pickerEl(p)?.scrollIntoView({ behavior: "smooth", block: "start" }); pickerEl(p)?.focus({ preventScroll: true }); }, 100);
    }
  }
}

// ------------------------------------------------------------------ cohort explorer
const TRAIT = {  // how each shared trait reads on a card
  cooling_signal: (v) => ["Why now", v === "support_heavy" ? "heavy on support tickets" : v === "inactive" ? "no login for 3+ weeks" : nice(v)],
  plan_tier: (v) => ["Plan", v], role_family: (v) => ["Team", v], seniority: (v) => ["Level", v],
  employee_band: (v) => ["Company size", `${v} employees`], industry: (v) => ["Industry", v],
  lost_expansion_reason: (v) => ["Paused for", nice(v)], tenure_band: (v) => ["Customer for", nice(v)],
  renewal_window: (v) => ["Renewal", nice(v)], stall_type: (v) => ["Stuck at", nice(v)],
  champion_status: (v) => ["Champion", nice(v)],
};
const traitLine = (k, v) => { const [label, val] = (TRAIT[k] || ((x) => [nice(k), nice(x)]))(v); return `<li><b>${esc(label)}:</b> ${esc(val)}</li>`; };

async function initCohorts() {
  const ov = await getOverview();
  $("#cx-playbook").innerHTML = ov.playbooks.map((p) => `<option value="${esc(p.id)}">${esc(p.name)}</option>`).join("");
  $("#cx-playbook").value = "renewal_at_risk";
  $("#cx-sim").value = ov.defaults.min_similarity;
  $("#cx-min").value = ov.defaults.min_size;
  $("#cx-max").value = ov.defaults.max_size;
  loadCohorts();
}
let cxTimer;
$("#cx-form").addEventListener("input", () => { clearTimeout(cxTimer); cxTimer = setTimeout(loadCohorts, 200); });

async function loadCohorts() {
  const sim = +$("#cx-sim").value, min = +$("#cx-min").value, max = +$("#cx-max").value;
  $("#cx-sim-out").textContent = Math.round(sim * 100) + "%";
  if (!(min >= 2 && max >= min)) { $("#cx-stats").innerHTML = `<p class="error">Smallest must be at least 2 and no bigger than largest.</p>`; return; }
  const r = await api("/api/cohorts?" + new URLSearchParams({ playbook: $("#cx-playbook").value, min_similarity: sim, min_size: min, max_size: max }));
  $("#cx-about").textContent = `${r.qualifies_when} Sent by the ${r.send_as === "csm" ? "CSM" : r.send_as.replace("_", " ")}. People in a cohort must match on: ${r.traits.map(nice).join(", ")} (most important first).`;
  $("#cx-stats").innerHTML = [
    [r.contacts, "Get an email"], [r.cohorts_total, "Cohorts = campaigns", true],
    [r.coverage_pct + "%", "In a cohort"], [r.one_to_one, "Go to a 1:1 list"],
  ].map(([v, l, dark]) => `<div class="${dark ? "dark" : ""}"><span class="label">${l}</span><b>${v}</b></div>`).join("");
  const ms = r.measurement;
  $("#cx-measure").innerHTML = ms ? `<span class="label">How we'll know it worked</span>
    <p><b>${ms.holdout.people} people at ${ms.holdout.accounts} accounts</b> (${ms.holdout_pct}% of accounts) are held back with no email.
    After ${ms.window_days} days, compare <b>${esc(ms.outcome.toLowerCase())}</b> between them and the ${ms.treated.people} people who got it.
    Smallest effect it can detect: <b>${ms.min_detectable_lift_pts} points</b> from an assumed ${ms.assumed_base_rate_pct}%.
    ${ms.min_detectable_lift_pts > 3 ? `Too coarse for a typical lifecycle effect of a few points: keep the holdout across several sends.` : `Sensitive enough for a typical effect of a few points.`}</p>` : "";
  $("#cx-grid").innerHTML = (r.cohorts.length ? "" : `<p class="sub small">No cohort clears these settings. Lower the similarity or the smallest size.</p>`) +
    r.cohorts.map((c) => `<article class="card">
      <div class="top"><span class="label">${esc(c.cohort_id)}</span><span class="badge">${c.similarity_pct}% similar</span></div>
      <p class="size">${c.size} people<small>at ${c.accounts} ${c.accounts === 1 ? "company" : "companies"}</small></p>
      <ul>
        ${Object.entries(c.shared_traits).map(([k, v]) => traitLine(k, v)).join("")}
        <li><b>At stake:</b> ${money(c.arr_at_stake)} ARR</li>
      </ul>
      <details><summary>See who's in it</summary><ul class="people">
        ${c.members.map((m) => `<li>${esc(m.firstname)} ${esc(m.lastname)} · ${esc(m.company)}<br><span>“${esc(m.jobtitle) || "no title"}” → ${esc(m.role_family)}, ${esc(m.seniority)}</span></li>`).join("")}
      </ul></details>
    </article>`).join("") +
    (r.cohorts_total > r.cohorts.length ? `<p class="hint more">Showing the top ${r.cohorts.length} of ${r.cohorts_total} by ARR.</p>` : "");
}

// ------------------------------------------------------------------ example session
async function loadExample() {
  const data = await api("/api/sample");
  data.drafts.forEach((d) => drafts.example.set(d.cohort_id, d));
  $("#example").innerHTML = data.items.map((it) =>
    it.type === "user" ? `<div class="msg user"><div>${esc(it.text)}</div></div>`
    : it.type === "tool" ? step(it.name, it.input)
    : `<div class="msg agent">${it.html}</div>`).join("") +
    `<div class="drafts">${data.drafts.map((d) => draftCard(d, "example")).join("")}</div>`;
}

boot();
