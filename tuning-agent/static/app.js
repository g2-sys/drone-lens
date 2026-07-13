"use strict";

const chatEl = document.getElementById("chat");
const composer = document.getElementById("composer");
const goalEl = document.getElementById("goal");
const sendBtn = document.getElementById("sendBtn");
const vehicleEl = document.getElementById("vehicleType");
const paramFileEl = document.getElementById("paramFile");
const paramInfoEl = document.getElementById("paramInfo");
const statusEl = document.getElementById("status");
const proposalEl = document.getElementById("proposal");
const proposalBody = document.getElementById("proposalBody");
const exportBtn = document.getElementById("exportBtn");
const checkAll = document.getElementById("checkAll");

/** Conversation history sent to the backend each turn. */
const history = [];
/** Parsed current params from an uploaded .param file: { NAME: "value" }. */
let currentParams = {};
/** Latest proposed changes. */
let changes = [];

// --- .param file parsing -------------------------------------------------

/** Parse an ArduPilot .param file into { NAME: value }. */
function parseParamFile(text) {
  const out = {};
  for (const raw of text.split(/\r?\n/)) {
    const line = raw.trim();
    if (!line || line.startsWith("#")) continue;
    // Mission Planner uses ","; MAVProxy/QGC use whitespace.
    const parts = line.split(/[,\s]+/);
    if (parts.length >= 2 && parts[0]) out[parts[0].toUpperCase()] = parts[1];
  }
  return out;
}

/** Download the checked changes as a standard .param diff. */
function exportParamFile() {
  const selected = [];
  proposalBody.querySelectorAll("tr").forEach((tr, i) => {
    const cb = tr.querySelector('input[type="checkbox"]');
    if (cb && cb.checked) selected.push(changes[i]);
  });
  if (selected.length === 0) {
    setStatus("Nothing checked to export.", true);
    return;
  }
  const bodyText = selected.map((c) => `${c.name},${c.proposed}`).join("\n") + "\n";
  const blob = new Blob([bodyText], { type: "text/plain" });
  const a = document.createElement("a");
  a.href = URL.createObjectURL(blob);
  a.download = "tuning-changes.param";
  a.click();
  URL.revokeObjectURL(a.href);
}

// --- rendering -----------------------------------------------------------

function addBubble(role, text, questions) {
  const div = document.createElement("div");
  div.className = `bubble ${role}`;
  div.textContent = text;
  if (questions && questions.length) {
    const ul = document.createElement("ul");
    ul.className = "questions";
    for (const q of questions) {
      const li = document.createElement("li");
      li.textContent = q;
      ul.appendChild(li);
    }
    div.appendChild(ul);
  }
  chatEl.appendChild(div);
  chatEl.scrollTop = chatEl.scrollHeight;
}

function renderProposal() {
  proposalBody.innerHTML = "";
  if (!changes.length) {
    proposalEl.classList.add("hidden");
    return;
  }
  for (const c of changes) {
    const tr = document.createElement("tr");

    const tdCheck = document.createElement("td");
    const cb = document.createElement("input");
    cb.type = "checkbox";
    cb.checked = true;
    tdCheck.appendChild(cb);

    const tdName = document.createElement("td");
    tdName.className = "mono";
    tdName.textContent = c.name;

    const tdCurrent = document.createElement("td");
    tdCurrent.className = "mono";
    tdCurrent.textContent = c.current === null || c.current === undefined ? "—" : c.current;

    const tdProposed = document.createElement("td");
    tdProposed.className = "proposed";
    tdProposed.textContent = c.proposed;

    const tdReason = document.createElement("td");
    tdReason.textContent = c.reason;

    const tdRisk = document.createElement("td");
    const badge = document.createElement("span");
    const risk = (c.risk || "low").toLowerCase();
    badge.className = `badge ${risk}`;
    badge.textContent = risk;
    tdRisk.appendChild(badge);

    tr.append(tdCheck, tdName, tdCurrent, tdProposed, tdReason, tdRisk);
    proposalBody.appendChild(tr);
  }
  proposalEl.classList.remove("hidden");
}

function setStatus(msg, isError) {
  statusEl.textContent = msg;
  statusEl.classList.toggle("error", !!isError);
}

// --- events --------------------------------------------------------------

paramFileEl.addEventListener("change", async () => {
  const file = paramFileEl.files && paramFileEl.files[0];
  if (!file) return;
  const text = await file.text();
  currentParams = parseParamFile(text);
  paramInfoEl.textContent = `${Object.keys(currentParams).length} params loaded`;
});

checkAll.addEventListener("change", () => {
  proposalBody
    .querySelectorAll('input[type="checkbox"]')
    .forEach((cb) => (cb.checked = checkAll.checked));
});

exportBtn.addEventListener("click", exportParamFile);

composer.addEventListener("submit", async (e) => {
  e.preventDefault();
  const goal = goalEl.value.trim();
  if (!goal) return;

  addBubble("user", goal);
  history.push({ role: "user", text: goal });
  goalEl.value = "";
  sendBtn.disabled = true;
  setStatus("Thinking…");

  try {
    const res = await fetch("/api/tune", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        goal,
        vehicleType: vehicleEl.value,
        currentParams: Object.keys(currentParams).length ? currentParams : undefined,
        history: history.slice(0, -1), // prior turns only
      }),
    });
    const data = await res.json();
    if (!res.ok) throw new Error(data.detail || data.error || `HTTP ${res.status}`);

    addBubble("assistant", data.reply || "(no reply)", data.needs_clarification ? data.questions : null);
    history.push({ role: "assistant", text: data.reply || "" });
    changes = Array.isArray(data.changes) ? data.changes : [];
    renderProposal();
    setStatus("");
  } catch (err) {
    addBubble("error", `Error: ${err.message}`);
    setStatus(err.message, true);
  } finally {
    sendBtn.disabled = false;
    goalEl.focus();
  }
});

// --- init ----------------------------------------------------------------

(async function init() {
  try {
    const res = await fetch("/api/status");
    const s = await res.json();
    if (!s.has_key) setStatus("ANTHROPIC_API_KEY not set — see README", true);
    else setStatus(`Ready · ${s.model}`);
  } catch {
    setStatus("Backend not reachable", true);
  }
})();
