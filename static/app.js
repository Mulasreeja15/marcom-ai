/* MarCom AI single-page UI (vanilla JS, no build step). */
"use strict";

const $ = (s, r = document) => r.querySelector(s);
const main = $("#main");
const esc = (v) => String(v ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
const CHANNELS = { email: "Email", linkedin: "LinkedIn", x: "X", instagram: "Instagram", sms: "SMS", web_banner: "Web banner", blog: "Blog" };
const fmt = (n, d = 0) => (n === null || n === undefined ? "–" : Number(n).toLocaleString(undefined, { maximumFractionDigits: d }));
const when = (iso) => (iso ? new Date(iso).toLocaleString(undefined, { dateStyle: "medium", timeStyle: "short" }) : "–");
const pill = (s, text) => `<span class="pill st-${esc(s)}"><span class="dot" aria-hidden="true"></span>${esc(text ?? String(s).replace(/_/g, " "))}</span>`;
const sim = (label = "SIMULATED") => `<span class="sim-tag">${esc(label)}</span>`;
const userName = () => localStorage.getItem("marcom.user") || "Jordan Lee (Brand)";

async function api(path, opts = {}, retried = false) {
  const headers = { "Content-Type": "application/json" };
  const key = sessionStorage.getItem("marcom.key");
  if (key) headers["X-API-Key"] = key;
  const res = await fetch(path, { ...opts, headers, body: opts.body ? JSON.stringify(opts.body) : undefined });
  if (res.status === 401 && !retried && path.startsWith("/api/")) {
    const k = prompt("This server requires an API key (MARCOM_API_KEY):");
    if (k) { sessionStorage.setItem("marcom.key", k); return api(path, opts, true); }
  }
  if (res.status === 204) return null;
  const data = await res.json().catch(() => ({}));
  if (!res.ok) throw new Error(typeof data.detail === "string" ? data.detail : JSON.stringify(data.detail || data));
  return data;
}

function toast(msg) {
  const t = $("#toast"); t.textContent = msg; t.hidden = false;
  clearTimeout(toast.t); toast.t = setTimeout(() => (t.hidden = true), 3500);
}

async function busy(btn, fn) {
  const label = btn.textContent; btn.disabled = true; btn.textContent = "Working…";
  try { await fn(); } catch (e) { toast("Error: " + e.message); } finally { btn.disabled = false; btn.textContent = label; }
}

/* ---------- charts: horizontal bars, one hue, direct value labels, hover tooltips ---------- */
function hbar(rows, { valueFmt = (v) => fmt(v), color = null } = {}) {
  if (!rows.length) return `<div class="empty">No data yet</div>`;
  const max = Math.max(...rows.map((r) => r.value), 1), rowH = 30, labelW = 150, W = 560, plotW = W - labelW - 56;
  const bars = rows.map((r, i) => {
    const w = Math.max((r.value / max) * plotW, 2), y = i * rowH;
    const fill = r.color || color;
    return `<g class="row" data-tip="${esc(r.tip || `${r.label}: ${valueFmt(r.value)}`)}">
      <rect class="hit" x="0" y="${y}" width="${W}" height="${rowH}"></rect>
      <text x="${labelW - 8}" y="${y + rowH / 2 + 4}" text-anchor="end">${esc(r.label)}</text>
      <rect class="bar" x="${labelW}" y="${y + 7}" width="${w}" height="${rowH - 14}" rx="4" ${fill ? `style="fill:${fill}"` : ""}></rect>
      <text class="val" x="${labelW + w + 6}" y="${y + rowH / 2 + 4}">${esc(valueFmt(r.value))}</text></g>`;
  }).join("");
  return `<svg class="chart" viewBox="0 0 ${W} ${rows.length * rowH}" role="img" aria-label="Bar chart">
    <line class="gridline" x1="${labelW}" x2="${labelW}" y1="0" y2="${rows.length * rowH}"></line>${bars}</svg>`;
}
document.addEventListener("mousemove", (e) => {
  const g = e.target.closest?.("[data-tip]"), tip = $("#tooltip");
  if (!g) { tip.hidden = true; return; }
  tip.textContent = g.dataset.tip; tip.hidden = false;
  tip.style.left = Math.min(e.clientX + 14, innerWidth - 300) + "px"; tip.style.top = e.clientY + 14 + "px";
});

/* ---------- views ---------- */
const views = {};

views.dashboard = async () => {
  const [k, camps] = await Promise.all([api("/api/analytics"), api("/api/campaigns")]);
  const sevColor = { critical: "var(--critical)", high: "var(--serious)", medium: "var(--warning)", low: "var(--ink-2)" };
  const sevRows = ["critical", "high", "medium", "low"].map((s) => ({ label: s, value: k.findings_by_severity[s] || 0, color: sevColor[s] }));
  const perfByChannel = {};
  k.performance.forEach((p) => { (perfByChannel[p.channel] ||= { clicks: 0, imp: 0 }); perfByChannel[p.channel].clicks += p.clicks; perfByChannel[p.channel].imp += p.impressions; });
  return `<h1>Governance dashboard</h1><p class="sub">Live KPIs computed from the agents' work. Campaign performance is ${sim()} (no ad platform connected).</p>
  <div class="tiles">
    <div class="tile"><div class="label">Avg compliance score</div><div class="value">${fmt(k.avg_compliance_score, 1)}</div><div class="note">first draft ${fmt(k.avg_first_pass_score, 1)} → after self-correction</div></div>
    <div class="tile"><div class="label">First-pass compliance</div><div class="value">${fmt(k.first_pass_rate, 1)}%</div><div class="note">AI drafts passing without fixes</div></div>
    <div class="tile"><div class="label">Self-corrected assets</div><div class="value">${fmt(k.self_corrected_assets)}</div><div class="note">of ${fmt(k.assets_total)} assets</div></div>
    <div class="tile"><div class="label">Pending approvals</div><div class="value">${fmt(k.approvals_pending)}</div><div class="note"><a href="#/approvals">Open queue →</a></div></div>
    <div class="tile"><div class="label">Legal review rate</div><div class="value">${fmt(k.legal_review_rate, 1)}%</div><div class="note">claims · promotions · privacy</div></div>
    <div class="tile"><div class="label">Avg decision time</div><div class="value">${k.avg_decision_hours == null ? "–" : fmt(k.avg_decision_hours, 2) + "h"}</div><div class="note">human approval stages</div></div>
  </div>
  <div class="card" style="margin-bottom:16px"><h2>Insights <span class="muted small">— Analytics agent</span></h2><ul>${k.insights.map((i) => `<li>${esc(i)}</li>`).join("")}</ul></div>
  <div class="grid g2">
    <div class="card"><h2>Most frequent compliance issues</h2>${hbar(k.top_rules.map((r) => ({ label: r.rule_id, value: r.count, tip: `${r.rule_id}: ${r.count} findings` })))}</div>
    <div class="card"><h2>Findings by severity</h2>${hbar(sevRows)}</div>
    <div class="card"><h2>Agent activity <span class="muted small">(runs)</span></h2>${hbar(k.agent_activity.map((a) => ({ label: a.agent, value: a.runs, tip: `${a.agent}: ${a.runs} runs, avg ${a.avg_ms} ms` })))}</div>
    <div class="card"><h2>CTR by channel ${sim()}</h2>${hbar(Object.entries(perfByChannel).map(([c, v]) => ({ label: CHANNELS[c] || c, value: v.imp ? (v.clicks / v.imp) * 100 : 0 })), { valueFmt: (v) => fmt(v, 2) + "%" })}
      <p class="small muted">Launched campaigns only. Deterministic simulated numbers labelled as such.</p></div>
  </div>
  <div class="card" style="margin-top:16px"><h2>Campaigns</h2>${campaignTable(camps)}</div>`;
};

function campaignTable(camps) {
  if (!camps.length) return `<div class="empty">No campaigns yet.</div>`;
  return `<table><thead><tr><th>Campaign</th><th>Product</th><th>Status</th><th class="num">Assets approved</th><th class="num">Avg score</th><th>Owner</th></tr></thead><tbody>
  ${camps.map((c) => `<tr class="click" data-href="#/campaign/${esc(c.id)}"><td><a href="#/campaign/${esc(c.id)}">${esc(c.name)}</a></td><td>${esc(c.product)}</td><td>${pill(c.status)}</td>
    <td class="num">${fmt(c.approved_count || 0)} / ${fmt(c.asset_count)}</td><td class="num">${fmt(c.avg_score)}</td><td>${esc(c.owner)}</td></tr>`).join("")}</tbody></table>`;
}

views.campaigns = async () => {
  const camps = await api("/api/campaigns");
  return `<div class="row between"><div><h1>Campaigns</h1><p class="sub">Create a brief; the orchestrator runs strategist → content → compliance → approvals → Wrike.</p></div></div>
  <div class="grid" style="grid-template-columns: minmax(0,1.4fr) minmax(0,1fr)">
    <div class="card">${campaignTable(camps)}</div>
    <div class="card"><h2>New campaign brief</h2>
      <form id="newCampaign" class="form">
        <div class="full"><label for="f-name">Name</label><input id="f-name" name="name" required minlength="3" value="Spring Thermostat Push"></div>
        <div><label for="f-product">Product</label><select id="f-product" name="product">${["Zava Thermostat", "Zava Home Hub", "Zava SecureCam", "Zava Energy Insights", "Zava Home Protect", "Zava Pay Monthly"].map((p) => `<option>${p}</option>`).join("")}</select></div>
        <div><label for="f-budget">Budget (USD)</label><input id="f-budget" name="budget" type="number" min="0" value="15000"></div>
        <div class="full"><label for="f-aud">Audience</label><input id="f-aud" name="audience" value="new homeowners"></div>
        <div class="full"><label for="f-obj">Objective</label><input id="f-obj" name="objective" value="Grow spring thermostat sales"></div>
        <div class="full"><label for="f-msg">Key messages (one per line — try a risky claim to see governance at work)</label>
          <textarea id="f-msg" name="key_messages">Save up to 23% on heating and cooling
The best thermostat on the market, guaranteed!!</textarea></div>
        <fieldset class="full"><legend>Channels</legend><div class="checks">${Object.entries(CHANNELS).map(([k, v]) => `<label><input type="checkbox" name="channels" value="${k}" ${["email", "linkedin", "sms"].includes(k) ? "checked" : ""}>${v}</label>`).join("")}</div></fieldset>
        <div><label for="f-start">Start date</label><input id="f-start" name="start_date" type="date"></div>
        <div><label for="f-owner">Owner</label><input id="f-owner" name="owner" value="Marketing team"></div>
        <div class="full row"><button type="submit" name="run" value="1">Create &amp; run agents</button><button type="submit" class="ghost" value="0">Save as draft</button></div>
      </form></div></div>`;
};
views.campaigns.after = () => {
  $("#newCampaign").addEventListener("submit", (e) => {
    e.preventDefault();
    const f = new FormData(e.target), run = e.submitter?.value === "1";
    const body = { name: f.get("name"), product: f.get("product"), budget: Number(f.get("budget") || 0), audience: f.get("audience"),
      objective: f.get("objective"), key_messages: String(f.get("key_messages")).split("\n").map((s) => s.trim()).filter(Boolean),
      channels: f.getAll("channels"), owner: f.get("owner"), start_date: f.get("start_date") || null };
    if (!body.channels.length) return toast("Pick at least one channel");
    busy(e.submitter, async () => {
      const c = await api("/api/campaigns", { method: "POST", body });
      if (run) { toast("Agents are working…"); await api(`/api/campaigns/${c.id}/run`, { method: "POST" }); }
      location.hash = `#/campaign/${c.id}`;
    });
  });
};

function findingsHtml(fs) {
  if (!fs.length) return `<p class="small" style="color:var(--good-ink)">✓ No open findings</p>`;
  return fs.map((f) => `<div class="finding ${esc(f.severity)}"><span class="sev sev-${esc(f.severity)}">${esc(f.severity)}</span>
    <strong class="mono">${esc(f.rule_id)}</strong> ${esc(f.message)}<div class="small">→ ${esc(f.suggestion)}</div>
    ${f.citation ? `<div class="cite">📖 ${esc(f.citation)}${f.source && f.source !== "policy-engine" ? ` · ${esc(f.source)}` : ""}</div>` : ""}</div>`).join("");
}

views.campaign = async (id) => {
  const c = await api(`/api/campaigns/${id}`);
  const p = c.plan || {};
  const assets = c.assets.map((a) => `<div class="asset" id="asset-${esc(a.id)}">
    <div class="row between"><div class="row"><strong>${esc(CHANNELS[a.channel] || a.channel)}</strong>${pill(a.status)}<span class="muted small">v${a.version} · ${a.revisions} AI revision(s)${a.requires_legal ? " · Legal stage required" : ""}</span></div>
      <div class="score ${a.compliance_score >= 70 ? "ok" : "bad"}" title="Compliance score">${fmt(a.compliance_score)}<span class="small muted">/100</span></div></div>
    <div class="small muted">First draft scored ${fmt(a.first_pass_score)} → ${fmt(a.compliance_score)} now${a.wrike_task_id ? ` · Wrike task <span class="mono">${esc(a.wrike_task_id)}</span>` : ""}</div>
    <div class="stages">${a.approvals.filter((s) => s.asset_version === a.version).map((s) => `<span class="stage ${esc(s.status)}" title="${esc(s.comment || "")}">${esc(s.stage)}. ${esc(s.stage_name)}: <strong>${esc(s.status.replace("_", " "))}</strong>${s.decided_by ? " · " + esc(s.decided_by) : ""}</span>`).join("")}</div>
    <h3>${esc(a.title)}</h3><div class="copy">${esc(a.body)}</div>
    ${findingsHtml(a.findings)}
    ${["approved", "rejected"].includes(a.status) ? "" : `<details><summary>Edit copy (creates a new version and re-runs compliance)</summary>
      <form class="editAsset stack" data-id="${esc(a.id)}" style="margin-top:8px"><label>Title<input name="title" value="${esc(a.title)}"></label>
      <label>Body<textarea name="body">${esc(a.body)}</textarea></label><button type="submit">Save &amp; re-review</button></form></details>`}
  </div>`).join("");
  const trace = c.agent_runs.map((r) => `<li><span class="agent-name">${esc(r.agent)}</span><span>${esc(r.action)}</span><span class="muted">${esc(r.detail)}</span><span class="small muted">${esc(r.mode)} · ${r.duration_ms}ms</span></li>`).join("");
  return `<p class="small"><a href="#/campaigns">← Campaigns</a></p>
  <div class="row between"><div><h1>${esc(c.name)}</h1><p class="sub">${esc(c.product)} · ${esc(c.audience)} · ${esc(c.owner)}</p></div>
    <div class="row">${pill(c.status)}
      ${c.status === "draft" ? `<button id="runBtn">Run agent pipeline</button>` : ""}
      ${c.status === "approved" ? `<button id="launchBtn">Launch campaign</button>` : ""}
      ${c.status === "in_review" ? `<a class="btn" href="#/approvals">Review approvals</a>` : ""}
      <button id="delBtn" class="ghost small">Delete</button></div></div>
  ${c.status === "draft" ? `<div class="card"><h2>Brief</h2><p><strong>Objective:</strong> ${esc(c.objective)}</p><p><strong>Key messages:</strong></p><ul>${(c.key_messages || []).map((m) => `<li>${esc(m)}</li>`).join("")}</ul><p><strong>Channels:</strong> ${(c.channels || []).map((x) => esc(CHANNELS[x] || x)).join(", ")}</p></div>` : `
  <div class="grid g2" style="margin-bottom:16px">
    <div class="card"><h2>Strategy <span class="muted small">— Strategist agent · ${esc(p.mode)}</span></h2><p>${esc(p.summary)}</p>
      <p><strong>Brand pillar:</strong> ${esc(p.brand_pillar)}</p><ul>${(p.objectives || []).map((o) => `<li>${esc(o)}</li>`).join("")}</ul>
      ${(p.risk_notes || []).map((r) => `<p class="small">⚠ ${esc(r)}</p>`).join("")}</div>
    <div class="card"><h2>Channel mix &amp; budget</h2>${hbar((p.channel_mix || []).map((m) => ({ label: CHANNELS[m.channel] || m.channel, value: m.budget, tip: `${m.channel}: $${fmt(m.budget)} (${m.share}%) · KPI ${m.kpi}` })), { valueFmt: (v) => "$" + fmt(v) })}
      <h3 style="margin-top:12px">Milestones (synced to Wrike)</h3><table><tbody>${(p.milestones || []).map((m) => `<tr><td>${esc(m.name)}</td><td class="muted">${esc(m.owner)}</td><td class="num">${esc(m.due)}</td></tr>`).join("")}</tbody></table></div>
  </div>
  ${c.performance.length ? `<div class="card" style="margin-bottom:16px"><h2>Performance ${sim()}</h2><table><thead><tr><th>Channel</th><th class="num">Impressions</th><th class="num">Clicks</th><th class="num">CTR</th><th class="num">Conversions</th><th class="num">Spend</th></tr></thead><tbody>
    ${c.performance.map((r) => `<tr><td>${esc(CHANNELS[r.channel] || r.channel)}</td><td class="num">${fmt(r.impressions)}</td><td class="num">${fmt(r.clicks)}</td><td class="num">${fmt(r.ctr, 2)}%</td><td class="num">${fmt(r.conversions)}</td><td class="num">$${fmt(r.spend)}</td></tr>`).join("")}</tbody></table></div>` : ""}
  <h2>Assets</h2><div class="grid g2">${assets}</div>
  <div class="card" style="margin-top:16px"><h2>Multi-agent trace</h2><ul class="trace">${trace}</ul></div>`}`;
};
views.campaign.after = (id) => {
  $("#runBtn")?.addEventListener("click", (e) => busy(e.target, async () => { await api(`/api/campaigns/${id}/run`, { method: "POST" }); render(); }));
  $("#launchBtn")?.addEventListener("click", (e) => busy(e.target, async () => { await api(`/api/campaigns/${id}/launch`, { method: "POST" }); toast("Campaign launched"); render(); }));
  $("#delBtn")?.addEventListener("click", (e) => { if (confirm("Delete this campaign?")) busy(e.target, async () => { await api(`/api/campaigns/${id}`, { method: "DELETE" }); location.hash = "#/campaigns"; }); });
  document.querySelectorAll(".editAsset").forEach((f) => f.addEventListener("submit", (e) => {
    e.preventDefault(); const d = new FormData(f);
    busy(e.submitter, async () => {
      const r = await api(`/api/assets/${f.dataset.id}`, { method: "PUT", body: { title: d.get("title"), body: d.get("body"), editor: userName() } });
      toast(`Re-reviewed: score ${r.review.score} — ${r.asset.status.replace("_", " ")}`); render();
    });
  }));
};

views.approvals = async () => {
  const items = await api("/api/approvals?status=pending");
  const done = await api("/api/approvals?status=all");
  const decided = done.filter((a) => !["pending", "superseded"].includes(a.status)).slice(0, 15);
  return `<h1>Approval queue</h1><p class="sub">Human-in-the-loop: AI compliance stage → Brand Manager → Legal (when claims, promotions or privacy are involved).</p>
  <div class="card row" style="margin-bottom:16px"><label for="me" style="margin:0">Deciding as</label><input id="me" style="max-width:260px" value="${esc(userName())}"></div>
  ${items.length ? `<div class="grid g2">${items.map((a) => `<div class="asset">
    <div class="row between"><div class="row"><strong>${esc(a.stage_name)}</strong>${pill("pending", a.approver_role)}</div><div class="score ok">${fmt(a.compliance_score)}<span class="small muted">/100</span></div></div>
    <p class="small muted"><a href="#/campaign/${esc(a.campaign_id)}">${esc(a.campaign)}</a> · ${esc(CHANNELS[a.channel] || a.channel)} · v${a.version}${a.requires_legal && a.stage === 2 ? " · Legal stage follows" : ""}</p>
    <h3>${esc(a.title)}</h3><div class="copy">${esc(a.body)}</div>
    <label style="margin-top:10px" for="c-${esc(a.id)}">Comment</label><input id="c-${esc(a.id)}" placeholder="Optional for approve; used as rewrite guidance for changes">
    <div class="row" style="margin-top:10px">
      <button data-decide="approve" data-id="${esc(a.id)}">Approve</button>
      <button class="warn" data-decide="request_changes" data-id="${esc(a.id)}">Request changes</button>
      <button class="danger" data-decide="reject" data-id="${esc(a.id)}">Reject</button></div></div>`).join("")}</div>` : `<div class="card empty">🎉 Nothing waiting for approval.</div>`}
  <div class="card" style="margin-top:16px"><h2>Recent decisions (audit trail)</h2>
  <table><thead><tr><th>When</th><th>Campaign</th><th>Channel</th><th>Stage</th><th>Decision</th><th>By</th><th>Comment</th></tr></thead><tbody>
  ${decided.map((a) => `<tr><td class="small">${when(a.decided_at)}</td><td>${esc(a.campaign)}</td><td>${esc(CHANNELS[a.channel] || a.channel)}</td><td>${esc(a.stage_name)}</td><td>${pill(a.status)}</td><td>${esc(a.decided_by)}</td><td class="small">${esc(a.comment)}</td></tr>`).join("")}</tbody></table></div>`;
};
views.approvals.after = () => {
  $("#me").addEventListener("change", (e) => localStorage.setItem("marcom.user", e.target.value));
  document.querySelectorAll("[data-decide]").forEach((b) => b.addEventListener("click", () => busy(b, async () => {
    const r = await api(`/api/approvals/${b.dataset.id}/decision`, { method: "POST",
      body: { decision: b.dataset.decide, decided_by: $("#me").value || "Reviewer", comment: $(`#c-${b.dataset.id}`).value } });
    toast(r.next_stage ? `Approved → routed to ${r.next_stage}` : r.new_version ? `Revised to v${r.new_version}: ${r.asset_status.replace("_", " ")}` : `Asset ${r.asset_status || r.status}`);
    render();
  })));
};

views.compliance = async () => {
  const rules = await api("/api/compliance/rules");
  return `<h1>Compliance reviewer</h1><p class="sub">Paste any copy. ${rules.length} policy rules + cited brand guidance, plus an LLM second opinion (Gemini, Groq or Azure OpenAI) when configured.</p>
  <div class="grid g2"><div class="card"><form id="checkForm" class="stack">
    <div><label for="ck-ch">Channel</label><select id="ck-ch" name="channel">${Object.entries(CHANNELS).map(([k, v]) => `<option value="${k}" ${k === "x" ? "selected" : ""}>${v}</option>`).join("")}</select></div>
    <div><label for="ck-t">Title / subject (optional)</label><input id="ck-t" name="title"></div>
    <div><label for="ck-b">Copy</label><textarea id="ck-b" name="body" required>Hey guys!! The ZAVA SecureCam is the best camera ever - 100% unhackable and eco-friendly. Get 20% off, way better than Fabrikam. Questions? Call 555-123-4567</textarea></div>
    <button type="submit">Review copy</button></form></div>
    <div class="card" id="checkResult"><div class="empty">Results appear here.</div></div></div>
  <div class="card" style="margin-top:16px"><h2>Rule catalog</h2><table><thead><tr><th>Rule</th><th>Name</th><th>Category</th><th>Severity</th><th>Legal stage</th><th>Auto-fix</th></tr></thead><tbody>
  ${rules.map((r) => `<tr><td class="mono">${esc(r.id)}</td><td>${esc(r.name)}</td><td>${esc(r.category)}</td><td><span class="sev sev-${esc(r.severity)}">${esc(r.severity)}</span></td><td>${r.requires_legal ? "Yes" : "–"}</td><td>${r.auto_fix ? "Yes" : "–"}</td></tr>`).join("")}</tbody></table></div>`;
};
views.compliance.after = () => {
  $("#checkForm").addEventListener("submit", (e) => {
    e.preventDefault(); const d = new FormData(e.target);
    busy(e.submitter, async () => {
      const r = await api("/api/compliance/check", { method: "POST", body: { channel: d.get("channel"), title: d.get("title"), body: d.get("body") } });
      $("#checkResult").innerHTML = `<div class="row between"><h2>${r.passed ? "✓ Passes" : "✕ Blocked"}</h2><div class="score ${r.passed ? "ok" : "bad"}">${r.score}<span class="small muted">/100</span></div></div>
        <p class="small muted">${r.findings.length} finding(s) · ${r.requires_legal ? "Legal review required" : "No Legal stage"} · engine: ${esc(r.mode)}</p>
        ${findingsHtml(r.findings)}<hr><h3>Suggested compliant version (score ${r.suggested.score})</h3>
        ${r.suggested.title ? `<p><strong>${esc(r.suggested.title)}</strong></p>` : ""}<div class="copy">${esc(r.suggested.body)}</div>
        <p class="small muted">Fixes applied: ${esc(r.suggested.applied.join(", ") || "none")}</p>`;
    });
  });
};

views.knowledge = async () => {
  const [docs, h] = await Promise.all([api("/api/knowledge/documents"), api("/api/health")]);
  return `<h1>Brand knowledge (RAG)</h1><p class="sub">${h.rag.documents} documents · ${h.rag.chunks} chunks · retriever: ${esc(h.rag.retriever)}. Every agent grounds on this index and cites it.</p>
  <div class="grid g2"><div class="card stack"><h2>Ask the guidelines</h2>
    <form id="askForm" class="row"><label class="sr" for="askQ">Question</label><input id="askQ" value="When do I need to add Terms apply?" style="flex:1"><button type="submit">Ask</button></form>
    <div id="askOut"></div></div>
  <div class="card"><h2>Add a document</h2><form id="docForm" class="stack"><div><label for="d-t">Title</label><input id="d-t" name="title" required value="Holiday Communications Policy"></div>
    <div><label for="d-c">Content (markdown; '## ' headings become chunks)</label><textarea id="d-c" name="content" required>## Holiday blackout
No promotional e-mails or SMS may be sent on 25 December or 1 January.

## Holiday tone
Holiday copy should feel warm and inclusive; say "the holidays" rather than naming a single holiday.</textarea></div>
    <button type="submit">Ingest &amp; re-index</button></form></div></div>
  <div class="card" style="margin-top:16px"><h2>Documents</h2><table><thead><tr><th>Title</th><th>Source</th><th class="num">Size</th><th></th></tr></thead><tbody>
  ${docs.map((d) => `<tr><td>${esc(d.title)}</td><td class="mono">${esc(d.source)}</td><td class="num">${fmt(d.size)} chars</td><td><button class="ghost small" data-del="${esc(d.id)}">Remove</button></td></tr>`).join("")}</tbody></table></div>`;
};
views.knowledge.after = () => {
  $("#askForm").addEventListener("submit", (e) => {
    e.preventDefault();
    busy(e.submitter, async () => {
      const r = await api("/api/knowledge/ask", { method: "POST", body: { question: $("#askQ").value } });
      $("#askOut").innerHTML = `<div class="copy">${esc(r.answer)}</div><p class="small muted">mode: ${esc(r.mode)}</p>
        <ol class="small">${r.sources.map((s) => `<li><strong>${esc(s.citation)}</strong> <span class="muted">(BM25 ${s.score})</span><br>${esc(s.text.slice(0, 220))}…</li>`).join("")}</ol>`;
    });
  });
  $("#docForm").addEventListener("submit", (e) => {
    e.preventDefault(); const d = new FormData(e.target);
    busy(e.submitter, async () => { const r = await api("/api/knowledge/documents", { method: "POST", body: { title: d.get("title"), content: d.get("content") } }); toast(`Indexed ${r.chunks} chunk(s)`); render(); });
  });
  document.querySelectorAll("[data-del]").forEach((b) => b.addEventListener("click", () => busy(b, async () => { await api(`/api/knowledge/documents/${b.dataset.del}`, { method: "DELETE" }); render(); })));
};

views.wrike = async () => {
  const r = await api("/api/wrike/tasks");
  return `<h1>Wrike projects</h1><p class="sub">${r.mode === "mock" ? `${sim("MOCK WRIKE API")} In-process mock of the Wrike v4 REST API at <a class="mono" href="/mock/wrike/docs" target="_blank">/mock/wrike/api/v4</a>. Set WRIKE_BASE_URL + WRIKE_TOKEN to use real Wrike.` : "Connected to the real Wrike API."}</p>
  <div class="card"><table><thead><tr><th>Task</th><th>Status</th><th>Importance</th><th>Due</th><th>ID</th><th></th></tr></thead><tbody>
  ${r.tasks.map((t) => `<tr><td>${esc(t.title)}</td><td>${pill(t.status)}</td><td>${esc(t.importance)}</td><td>${esc(t.dates?.due || "–")}</td><td class="mono">${esc(t.id)}</td><td><button class="ghost small" data-comments="${esc(t.id)}">Comments</button></td></tr>
    <tr hidden id="cm-${esc(t.id)}"><td colspan="6"></td></tr>`).join("") || `<tr><td colspan="6" class="empty">No tasks yet</td></tr>`}</tbody></table></div>`;
};
views.wrike.after = () => document.querySelectorAll("[data-comments]").forEach((b) => b.addEventListener("click", () => busy(b, async () => {
  const row = $(`#cm-${b.dataset.comments}`), cs = await api(`/api/wrike/tasks/${b.dataset.comments}/comments`);
  row.hidden = !row.hidden;
  row.firstElementChild.innerHTML = cs.length ? cs.map((c) => `<div class="copy small" style="margin:4px 0">${esc(c.text)}<div class="muted">${when(c.createdDate)}</div></div>`).join("") : `<span class="muted">No comments</span>`;
})));

views.agents = async () => {
  const r = await api("/api/agents");
  return `<h1>Agents &amp; trace</h1><p class="sub">Orchestrator + six specialist agents (pattern from the mcs-multi-agent lab). Every action is traced.</p>
  <div class="grid g3" style="margin-bottom:16px">${r.agents.map((a) => `<div class="card"><h3>${esc(a.name)}</h3><p class="small muted" style="margin:0">${esc(a.role)}</p></div>`).join("")}</div>
  <div class="card"><h2>Latest 100 agent runs</h2><ul class="trace">${r.recent_runs.map((x) => `<li><span class="agent-name">${esc(x.agent)}</span><span>${esc(x.action)}</span><span class="muted">${esc(x.campaign ? x.campaign + " — " : "")}${esc(x.detail)}</span><span class="small muted">${esc(x.mode)} · ${x.duration_ms}ms</span></li>`).join("")}</ul></div>`;
};

views.integrations = async () => {
  const [st, n] = await Promise.all([api("/api/integrations"), api("/api/notifications")]);
  return `<h1>Integrations</h1><p class="sub">Each integration is <strong>live</strong> only when its environment variables are set; otherwise it is ${sim()} and its payload is logged below.</p>
  <div class="grid g2">${st.map((i) => `<div class="card"><div class="row between"><h3>${esc(i.name)}</h3>${pill(i.mode === "live" ? "live" : i.mode === "simulated" ? "simulated" : "draft", i.mode)}</div>
    <p class="small">${esc(i.description)}</p>${i.env.length ? `<p class="small muted mono">${i.env.map(esc).join(" · ")}</p>` : ""}</div>`).join("")}</div>
  <div class="card" style="margin-top:16px"><h2>Notification log (Teams · Outlook · Power Automate)</h2><table><thead><tr><th>When</th><th>Channel</th><th>Target</th><th>Subject</th><th>Mode</th><th>Status</th></tr></thead><tbody>
  ${n.map((x) => `<tr><td class="small">${when(x.created_at)}</td><td>${esc(x.channel)}</td><td>${esc(x.target)}</td><td>${esc(x.subject)}<details><summary>payload</summary><pre class="mono copy">${esc(x.body.slice(0, 3000))}</pre></details></td><td>${pill(x.mode)}</td><td>${pill(x.status)}${x.error ? `<div class="small">${esc(x.error)}</div>` : ""}</td></tr>`).join("")}</tbody></table></div>`;
};

/* ---------- router ---------- */
let renderSeq = 0;  // guards against out-of-order async renders overwriting a newer view
async function render() {
  const seq = ++renderSeq;
  const [, name = "dashboard", arg] = location.hash.split("/");
  const view = views[name] || views.dashboard;
  document.querySelectorAll("[data-nav]").forEach((a) => a.classList.toggle("active", a.dataset.nav === name || (name === "campaign" && a.dataset.nav === "campaigns")));
  try {
    const html = await view(arg);
    if (seq !== renderSeq) return;  // a newer navigation already rendered; drop this stale result
    main.innerHTML = html;
    view.after?.(arg);
  } catch (e) {
    if (seq !== renderSeq) return;
    main.innerHTML = `<div class="card"><h2>Something went wrong</h2><p>${esc(e.message)}</p></div>`;
  }
  refreshChrome();
}
async function refreshChrome() {
  try {
    const [h, p] = await Promise.all([api("/api/health"), api("/api/approvals?status=pending")]);
    $("#modeChip").innerHTML = h.llm_mode === "local-simulation" ? pill("simulated", "LLM: local simulation")
      : pill(h.llm.last_error && !h.llm.last_ok_at ? "failed" : "live", `LLM: ${h.llm.provider} · ${h.llm.model}`);
    const b = $("#pendingBadge"); b.hidden = !p.length; b.textContent = p.length;
  } catch { /* ignore */ }
}
main.addEventListener("click", (e) => {
  const tr = e.target.closest("tr[data-href]");
  if (tr && !e.target.closest("a,button")) location.hash = tr.dataset.href;
});
addEventListener("hashchange", () => { render(); main.focus(); });

/* ---------- chat ---------- */
const chat = $("#chat"), chatToggle = $("#chatToggle");
const setChat = (open) => { chat.hidden = !open; chatToggle.setAttribute("aria-expanded", open); if (open) $("#chatInput").focus(); };
chatToggle.addEventListener("click", () => setChat(chat.hidden));
$("#chatClose").addEventListener("click", () => setChat(false));
async function ask(q) {
  const log = $("#chatLog");
  log.insertAdjacentHTML("beforeend", `<div class="msg user">${esc(q)}</div>`);
  log.scrollTop = log.scrollHeight;
  try {
    const r = await api("/api/chat", { method: "POST", body: { message: q } });
    log.insertAdjacentHTML("beforeend", `<div class="msg bot"><span class="via">via ${esc(r.agent)} agent</span>${esc(r.reply)}</div>`);
  } catch (e) { log.insertAdjacentHTML("beforeend", `<div class="msg bot">Error: ${esc(e.message)}</div>`); }
  log.scrollTop = log.scrollHeight;
}
$("#chatForm").addEventListener("submit", (e) => { e.preventDefault(); const i = $("#chatInput"); if (i.value.trim()) { ask(i.value.trim()); i.value = ""; } });
$("#chatLog").addEventListener("click", (e) => { const b = e.target.closest("[data-q]"); if (b) ask(b.dataset.q); });

/* ---------- theme & reset ---------- */
const savedTheme = localStorage.getItem("marcom.theme");
if (savedTheme) document.documentElement.dataset.theme = savedTheme;
$("#themeBtn").addEventListener("click", () => {
  const t = document.documentElement.dataset.theme === "dark" ? "light" : "dark";
  document.documentElement.dataset.theme = t; localStorage.setItem("marcom.theme", t);
});
$("#resetBtn").addEventListener("click", (e) => { if (confirm("Reset all demo data?")) busy(e.target, async () => { await api("/api/demo/reset", { method: "POST" }); toast("Demo data reset"); render(); }); });

render();
