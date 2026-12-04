// Micro-Campaign Agent demo. Model output arrives as HTML rendered server-side with
// raw HTML disabled; everything else is inserted as escaped text.

const $ = (s) => document.querySelector(s);
const esc = (s) => String(s ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
const money = (n) => "$" + Math.round(n).toLocaleString("en-US");
const nice = (s) => String(s).replace(/_/g, " ").replace(/^./, (c) => c.toUpperCase());
const api = async (url, opts = {}) => {
  const res = await fetch(url, { credentials: "same-origin", headers: { "Content-Type": "application/json" }, ...opts });
  const data = await res.json().catch(() => ({}));
  if (!res.ok) throw Object.assign(new Error(data.detail || "Something went wrong."), { status: res.status });
  return data;
};

// ------------------------------------------------------------------ dotted background
(function dots() {
  const c = $("#dots"), ctx = c.getContext("2d");
  const draw = () => {
    const dpr = window.devicePixelRatio || 1, w = innerWidth, h = innerHeight;
    c.width = w * dpr; c.height = h * dpr; ctx.scale(dpr, dpr);
    ctx.fillStyle = "rgba(36,34,32,.55)";
    let seed = 7; const rnd = () => ((seed = (seed * 16807) % 2147483647) / 2147483647);
    const cx = w / 2, cy = h * 0.42, rx = Math.min(w * 0.46, 620), ry = Math.min(h * 0.46, 420);
    for (let i = 0; i < 2600; i++) {   // a soft ring of dots around the hero
      const a = rnd() * Math.PI * 2, r = 0.78 + Math.pow(rnd(), 2) * 0.5 * (rnd() < .5 ? -1 : 1);
      const x = cx + Math.cos(a) * rx * r, y = cy + Math.sin(a) * ry * r;
      ctx.globalAlpha = 0.25 + rnd() * 0.6;
      ctx.fillRect(x, y, rnd() < .85 ? 1.2 : 2, 1.2);
    }
  };
  draw(); addEventListener("resize", draw);
})();

// ------------------------------------------------------------------ auth
let me = null, overview = null;
let pendingEmail = "";

async function boot() {
  overview = await api("/api/overview");
  try { me = await api("/api/me"); } catch { me = null; }
  me ? showApp() : showLanding();
}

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
  const btn = e.submitter; btn.disabled = true;
  pendingEmail = $("#email").value.trim();
  try {
    await api("/api/auth/start", { method: "POST", body: JSON.stringify({ email: pendingEmail }) });
    $("#step-email").hidden = true; $("#step-code").hidden = false; $("#code").focus();
    $("#signin-msg").innerHTML = `We sent a code to ${esc(pendingEmail)} · <button class="link" id="change">change email</button>`;
    $("#signin-msg").classList.remove("error");
    $("#change").onclick = () => { $("#step-code").hidden = true; $("#step-email").hidden = false; signinMsg("5 free credits · synthetic data · nothing is ever sent"); };
  } catch (err) { signinMsg(err.message, true); }
  btn.disabled = false;
});

$("#step-code").addEventListener("submit", async (e) => {
  e.preventDefault();
  const btn = e.submitter; btn.disabled = true;
  try {
    await api("/api/auth/verify", { method: "POST", body: JSON.stringify({ email: pendingEmail, code: $("#code").value }) });
    me = await api("/api/me");
    showApp();
  } catch (err) { signinMsg(err.message, true); }
  btn.disabled = false;
});

$("#signout").addEventListener("click", async () => {
  await api("/api/auth/logout", { method: "POST" }).catch(() => {});
  location.reload();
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

// ------------------------------------------------------------------ shared rendering
const STEPS = {
  get_crm_overview: () => "Reading the CRM overview",
  list_playbooks: () => "Sizing every playbook in ARR",
  record_recommendation: (i) => `Recommending ${(i.playbook_ids || []).map(nice).join(", ")}`,
  build_cohorts: (i) => `Building cohorts for ${nice(i.playbook_id || "")} at ${Math.round((i.min_similarity || 0) * 100)}% similarity`,
  draft_emails: (i) => `Drafting ${(i.cohort_ids || []).length} email(s)`,
  save_campaign_plan: () => "Saving the campaign plan for review",
};
const step = (name, input) => `<p class="step">${esc(STEPS[name] ? STEPS[name](input || {}) : name)}</p>`;
const tags = (t) => esc(t).replace(/\{\{\s*([a-z_]+)\s*\}\}/g, '<span class="tag">{{$1}}</span>');

function draftCard(d) {
  const c = d.checks || {};
  const issues = [...(c.unverified_numbers || []).map((n) => `number ${n} not in data`), ...(c.unknown_merge_tags || []).map((t) => `tag ${t}`)];
  return `<article class="draft">
    <div class="top"><span class="label">${esc(d.cohort_id)} · ${d.recipients} people</span><span class="label">${esc(nice(d.angle))}</span></div>
    <p class="subject">${tags(d.subject)}</p>
    <p class="body">${tags(d.body)}</p>
    <div class="meta">${c.passed ? `<span class="badge ok">Checks passed</span>` : `<span class="badge warn">Review: ${esc(issues.join(", ") || "length")}</span>`}
      <span class="badge">${c.word_count} words</span><span class="badge">Waiting for approval</span></div>
    <details><summary>Preview for the first person</summary><pre>${esc(d.preview_first_recipient)}</pre></details>
  </article>`;
}

// ------------------------------------------------------------------ chat
let busy = false;
const shownDrafts = new Set();
const thread = $("#thread"), view = $("#view-chat");
view.classList.add("fresh");

const msg = $("#msg");
msg.addEventListener("input", () => { msg.style.height = "auto"; msg.style.height = Math.min(msg.scrollHeight, 200) + "px"; });
msg.addEventListener("keydown", (e) => { if (e.key === "Enter" && !e.shiftKey) { e.preventDefault(); send(); } });
$("#composer").addEventListener("submit", (e) => { e.preventDefault(); send(); });
document.querySelectorAll("#suggest button").forEach((b) => b.addEventListener("click", () => { msg.value = b.textContent; send(); }));

function add(html) {
  const w = $("#working");
  w ? w.insertAdjacentHTML("beforebegin", html) : thread.insertAdjacentHTML("beforeend", html);
  scrollTo({ top: document.body.scrollHeight, behavior: "smooth" });
}

async function send() {
  const text = msg.value.trim();
  if (!text || busy || me.credits_left <= 0) return;
  busy = true; updateCredits();
  msg.value = ""; msg.style.height = "auto";
  view.classList.remove("fresh"); $("#chat-empty").hidden = true; $("#suggest").hidden = true;
  thread.insertAdjacentHTML("beforeend", `<div class="msg user"><div>${esc(text)}</div></div><p class="working" id="working">Thinking</p>`);
  scrollTo({ top: document.body.scrollHeight, behavior: "smooth" });
  try {
    const res = await fetch("/api/chat", { method: "POST", credentials: "same-origin",
      headers: { "Content-Type": "application/json" }, body: JSON.stringify({ message: text }) });
    if (!res.ok) {
      const err = await res.json().catch(() => ({}));
      if (res.status === 401) return location.reload();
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
        if (line.startsWith("data: ")) handle(JSON.parse(line.slice(6)));
      }
    }
  } catch {
    add(`<p class="error">Connection lost. Try again.</p>`);
  } finally {
    $("#working")?.remove();
    busy = false;
    me = await api("/api/me").catch(() => me);
    updateCredits();
  }
}

function handle(ev) {
  if (ev.type === "text") add(`<div class="msg agent">${ev.html}</div>`);
  else if (ev.type === "thinking") add(`<details class="think"><summary>Reasoning</summary><div>${esc(ev.text)}</div></details>`);
  else if (ev.type === "tool") {
    const i = ev.text.indexOf("(");
    let input = {}; try { input = JSON.parse(ev.text.slice(i + 1, -1)); } catch {}
    add(step(ev.text.slice(0, i), input));
  } else if (ev.type === "error") add(`<p class="error">${esc(ev.text)}</p>`);
  else if (ev.type === "done") {
    const fresh = ev.drafts.filter((d) => !shownDrafts.has(d.cohort_id + d.subject));
    fresh.forEach((d) => shownDrafts.add(d.cohort_id + d.subject));
    if (fresh.length) add(`<div class="drafts">${fresh.map(draftCard).join("")}</div>`);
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
  $("#cx-playbook").innerHTML = overview.playbooks.map((p) => `<option value="${esc(p.id)}">${esc(p.name)}</option>`).join("");
  $("#cx-playbook").value = "renewal_at_risk";
  $("#cx-sim").value = overview.defaults.min_similarity;
  $("#cx-min").value = overview.defaults.min_size;
  $("#cx-max").value = overview.defaults.max_size;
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
    [r.contacts, "People qualify"], [r.cohorts_total, "Cohorts = campaigns", true],
    [r.coverage_pct + "%", "In a cohort"], [r.one_to_one, "Go to a 1:1 list"],
  ].map(([v, l, dark]) => `<div class="${dark ? "dark" : ""}"><span class="label">${l}</span><b>${v}</b></div>`).join("");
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
  $("#example").innerHTML = data.items.map((it) =>
    it.type === "user" ? `<div class="msg user"><div>${esc(it.text)}</div></div>`
    : it.type === "tool" ? step(it.name, it.input)
    : `<div class="msg agent">${it.html}</div>`).join("") +
    `<div class="drafts">${data.drafts.map(draftCard).join("")}</div>`;
}

boot();
