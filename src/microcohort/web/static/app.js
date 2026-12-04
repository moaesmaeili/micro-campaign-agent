// Micro-Campaign Agent demo. All model output arrives as HTML rendered server-side
// with raw HTML disabled; everything else is inserted as text.

const $ = (sel) => document.querySelector(sel);
const esc = (s) => String(s ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
const money = (n) => "$" + Math.round(n).toLocaleString("en-US");
const usd = (n) => "$" + n.toFixed(2);

// ------------------------------------------------------------------ tabs
document.querySelectorAll(".tabs button").forEach((b) => b.addEventListener("click", () => {
  document.querySelectorAll(".tabs button").forEach((x) => x.setAttribute("aria-selected", x === b));
  document.querySelectorAll(".tab").forEach((t) => (t.hidden = t.id !== "tab-" + b.dataset.tab));
}));

// ------------------------------------------------------------------ shared rendering
const TOOL_LABELS = {
  get_crm_overview: () => "Read the CRM overview",
  list_playbooks: () => "Sized every playbook in ARR",
  record_recommendation: (i) => `Recommended: ${(i.playbook_ids || []).join(", ")}`,
  build_cohorts: (i) => `Built cohorts for <code>${esc(i.playbook_id)}</code> at ${Math.round((i.min_similarity || 0) * 100)}% similarity`,
  draft_emails: (i) => `Drafting ${(i.cohort_ids || []).length} email(s): <code>${esc((i.cohort_ids || []).join(", "))}</code>`,
  save_campaign_plan: () => "Saved the campaign plan for review",
};
function toolStep(name, input) {
  const label = TOOL_LABELS[name] ? TOOL_LABELS[name](input || {}) : esc(name);
  return `<p class="step">${label}</p>`;
}
function parseToolEvent(text) { // "name({...json})"
  const i = text.indexOf("(");
  const name = text.slice(0, i);
  try { return [name, JSON.parse(text.slice(i + 1, -1))]; } catch { return [name, {}]; }
}

function highlightTags(text) {
  return esc(text).replace(/\{\{\s*([a-z_]+)\s*\}\}/g, '<span class="tagged">{{$1}}</span>');
}
function draftCard(d) {
  const c = d.checks || {};
  const issues = [...(c.unverified_numbers || []).map((n) => `unverified number ${n}`),
                  ...(c.unknown_merge_tags || []).map((t) => `bad tag ${t}`)];
  const check = c.passed
    ? `<span class="badge ok">Code checks passed</span>`
    : `<span class="badge warn">Needs review: ${esc(issues.join(", ") || "too long")}</span>`;
  return `<article class="draft">
    <h3>${esc(d.cohort_id)} · ${d.recipients} recipients</h3>
    <p class="subject">${highlightTags(d.subject)}</p>
    <p class="body">${highlightTags(d.body)}</p>
    <div class="meta"><span class="badge">angle: ${esc(d.angle)}</span>${check}
      <span class="badge">${c.word_count} words</span></div>
    ${d.angle_rationale ? `<p class="rationale">${esc(d.angle_rationale)}</p>` : ""}
    <details><summary>Preview for the first recipient</summary><pre>${esc(d.preview_first_recipient)}</pre></details>
  </article>`;
}
function renderDrafts(el, drafts, emptyText) {
  el.innerHTML = drafts.length
    ? `<p class="muted">${drafts.length} drafted email(s). Merge tags like <span class="tagged">{{first_name}}</span> are filled per person at send time.</p>` + drafts.map(draftCard).join("")
    : `<p class="muted">${emptyText}</p>`;
}

// ------------------------------------------------------------------ recorded session
fetch("/api/sample").then((r) => r.json()).then((data) => {
  $("#sample-chat").innerHTML = data.items.map((it) =>
    it.type === "user" ? `<div class="msg user"><p>${esc(it.text)}</p></div>`
    : it.type === "tool" ? toolStep(it.name, it.input)
    : `<div class="msg agent">${it.html}</div>`).join("");
  renderDrafts($("#sample-drafts"), data.drafts, "No drafts in this session.");
});

// ------------------------------------------------------------------ cohort explorer
let overview;
const WHY = "Similarity = weighted share of members who match on the playbook's traits, top trait weighs most.";
fetch("/api/overview").then((r) => r.json()).then((data) => {
  overview = data;
  const sel = $("#ex-playbook");
  sel.innerHTML = data.playbooks.map((p) =>
    `<option value="${esc(p.id)}">${esc(p.name)} · ${money(p.arr_at_stake)} ARR</option>`).join("");
  sel.value = "renewal_at_risk";
  $("#ex-sim").value = data.defaults.min_similarity;
  $("#ex-min").value = data.defaults.min_size;
  $("#ex-max").value = data.defaults.max_size;
  meter();
  explore();
});

let exploreTimer;
$("#explore-form").addEventListener("input", () => { clearTimeout(exploreTimer); exploreTimer = setTimeout(explore, 200); });
async function explore() {
  const sim = +$("#ex-sim").value, min = +$("#ex-min").value, max = +$("#ex-max").value;
  $("#ex-sim-out").textContent = Math.round(sim * 100) + "%";
  if (!(min >= 2 && max >= min)) { $("#ex-stats").innerHTML = `<p class="error">Smallest cohort must be at least 2 and no bigger than the largest.</p>`; return; }
  const pb = overview.playbooks.find((p) => p.id === $("#ex-playbook").value);
  const q = new URLSearchParams({ playbook: pb.id, min_similarity: sim, min_size: min, max_size: max });
  const r = await (await fetch("/api/cohorts?" + q)).json();
  $("#ex-why").textContent = `${pb.qualifies_when} Cohort traits, most important first: ${r.traits.join(", ")}. ${WHY}`;
  $("#ex-stats").innerHTML = [
    [r.contacts, "people qualify"], [r.cohorts_total, "cohorts = campaigns"],
    [r.coverage_pct + "%", "of people in a cohort"], [r.one_to_one, "go to the 1:1 list"],
  ].map(([v, l]) => `<div class="stat"><b>${v}</b><span>${l}</span></div>`).join("");
  $("#ex-cohorts").innerHTML = (r.cohorts.length ? "" : `<p class="muted">No cohort clears these settings. Lower the similarity or the smallest size.</p>`) +
    r.cohorts.map((c) => `<details class="cohort"><summary>
      <b>${esc(c.cohort_id)}</b><span>${c.size} people · ${c.similarity_pct}% similar · ${money(c.arr_at_stake)} ARR</span>
      <span class="traits">${Object.entries(c.shared_traits).map(([k, v]) => `${esc(k)}: ${esc(v)}`).join(" · ")}</span></summary>
      <table><thead><tr><th>Name</th><th>Title (as typed in the CRM)</th><th>Read as</th><th>Company</th><th>Plan</th><th class="num">ARR</th></tr></thead><tbody>
      ${c.members.map((m) => `<tr><td>${esc(m.firstname)} ${esc(m.lastname)}</td><td>${esc(m.jobtitle) || '<span class="muted">(blank)</span>'}</td>
        <td>${esc(m.role_family)}, ${esc(m.seniority)}</td><td>${esc(m.company)}</td><td>${esc(m.plan_tier)}</td><td class="num">${money(m.arr)}</td></tr>`).join("")}
      </tbody></table></details>`).join("") +
    (r.cohorts_total > r.cohorts.length ? `<p class="muted">Showing the top ${r.cohorts.length} of ${r.cohorts_total} by ARR.</p>` : "");
}

// ------------------------------------------------------------------ live agent
let sessionId = null, turnsLeft = null, sessionCost = 0, busy = false;
function meter(text) {
  const limits = overview?.limits;
  if (text) { $("#live-meter").textContent = text; return; }
  if (!limits) return;
  if (!limits.live_available) { $("#live-meter").textContent = "The live demo has used today's budget. The recorded session and the explorer still work."; return; }
  $("#live-meter").textContent = sessionId
    ? `This session so far: ${usd(sessionCost)} of Claude usage · ${turnsLeft} message(s) left`
    : `Up to ${limits.max_turns} messages per session. A full session (goal → cohorts → 3 drafts) usually costs about $0.30.`;
}
document.querySelectorAll(".starter").forEach((b) => b.addEventListener("click", () => { $("#live-input").value = b.textContent; send(); }));
$("#live-form").addEventListener("submit", (e) => { e.preventDefault(); send(); });
$("#live-input").addEventListener("keydown", (e) => { if (e.key === "Enter" && !e.shiftKey) { e.preventDefault(); send(); } });

async function send() {
  const text = $("#live-input").value.trim();
  if (!text || busy) return;
  busy = true; $("#live-send").disabled = true; $("#live-input").value = "";
  $("#starters")?.remove();
  const chat = $("#live-chat");
  chat.insertAdjacentHTML("beforeend", `<div class="msg user"><p>${esc(text)}</p></div>`);
  const working = document.createElement("p");
  working.className = "working"; working.textContent = "Working";
  chat.append(working);
  const add = (html) => { working.insertAdjacentHTML("beforebegin", html); chat.scrollTop = chat.scrollHeight; };
  chat.scrollTop = chat.scrollHeight;
  try {
    const res = await fetch("/api/chat", { method: "POST", headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ session_id: sessionId, message: text }) });
    if (!res.ok) {
      const err = await res.json().catch(() => ({}));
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
        if (!line.startsWith("data: ")) continue;
        const ev = JSON.parse(line.slice(6));
        if (ev.type === "session") sessionId = ev.session_id;
        else if (ev.type === "text") add(`<div class="msg agent">${ev.html}</div>`);
        else if (ev.type === "thinking") add(`<details class="thinking"><summary>Agent's reasoning</summary><div>${esc(ev.text)}</div></details>`);
        else if (ev.type === "tool") { const [n, input] = parseToolEvent(ev.text); add(toolStep(n, input)); }
        else if (ev.type === "error") add(`<p class="error">${esc(ev.text)}</p>`);
        else if (ev.type === "done") {
          turnsLeft = ev.turns_left; sessionCost = ev.session_cost_usd;
          renderDrafts($("#live-drafts"), ev.drafts, "Drafted emails show up here. Ask the agent to draft once you've agreed on cohorts.");
        }
      }
    }
  } catch (e) {
    add(`<p class="error">Connection lost. Try again.</p>`);
  } finally {
    working.remove(); busy = false; $("#live-send").disabled = false; meter();
  }
}
