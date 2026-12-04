/* ==========================================================================
   Google MCP Suite — Agent Builder & Scoped Sandbox Controller (Warm Palette)
   ========================================================================== */

const agentState = {
  agents: [],
  selectedAgentId: null,
  lastRunOutput: null,
  modalSelectedTools: new Set(),
  modalIcon: "fa-solid fa-robot",
};

const AGENT_ICON_OPTIONS = [
  "fa-solid fa-robot",
  "fa-solid fa-cloud-sun",
  "fa-brands fa-youtube",
  "fa-solid fa-paper-plane",
  "fa-solid fa-envelope",
  "fa-solid fa-table",
  "fa-solid fa-calendar-days",
  "fa-solid fa-bolt",
  "fa-solid fa-shield-halved",
  "fa-solid fa-wand-magic-sparkles",
];

function getPolicyBadgeHtml(policy) {
  if (policy === "read_only") return `<span class="ws-badge">Read-Only</span>`;
  if (policy === "always_confirm") return `<span class="ws-badge ws-badge-danger">Always Confirm</span>`;
  return `<span class="ws-badge ws-badge-warn">HITL Guarded</span>`;
}

async function loadCustomAgents() {
  try {
    const res = await fetch("/api/workstation/agents");
    const data = await res.json();
    agentState.agents = data.agents || [];

    const sideCount = document.getElementById("ws-sidebar-agents-count");
    if (sideCount) sideCount.textContent = `${agentState.agents.length} agent${agentState.agents.length === 1 ? "" : "s"}`;
    const pill = document.getElementById("ws-agent-count-pill");
    if (pill) pill.textContent = `${agentState.agents.length} custom agent${agentState.agents.length === 1 ? "" : "s"}`;

    if (!agentState.selectedAgentId || !agentState.agents.some((a) => a.id === agentState.selectedAgentId)) {
      agentState.selectedAgentId = agentState.agents[0]?.id || null;
    }

    renderAgentList();
    renderAgentInspector();
  } catch (err) {
    const grid = document.getElementById("ws-agent-grid");
    if (grid) grid.innerHTML = `<div class="p-6 text-center text-xs ws-badge-danger">${esc(err.message)}</div>`;
  }
}

function renderAgentList() {
  const grid = document.getElementById("ws-agent-grid");
  if (!grid) return;

  const q = (document.getElementById("ws-agent-search")?.value || "").trim().toLowerCase();
  const filtered = agentState.agents.filter(
    (a) => !q || a.name.toLowerCase().includes(q) || a.role.toLowerCase().includes(q) || a.allowed_tools.some((t) => t.toLowerCase().includes(q))
  );

  if (filtered.length === 0) {
    grid.innerHTML = `<div class="m3-surface p-8 text-center text-xs" style="color: var(--text-muted);">No matching agents. Click <b>+ New Agent</b> to create one.</div>`;
    return;
  }

  grid.innerHTML = filtered
    .map((a) => {
      const selected = a.id === agentState.selectedAgentId;
      return `
        <div onclick="selectAgent('${esc(a.id)}')" class="m3-card ws-tool-card ${selected ? "selected" : ""} p-4 space-y-2.5">
          <div class="flex items-start justify-between gap-2">
            <div class="flex items-center gap-3 min-w-0">
              <div class="w-9 h-9 rounded-xl ws-icon-box flex items-center justify-center text-sm shrink-0">
                <i class="${esc(a.icon)}"></i>
              </div>
              <div class="min-w-0">
                <div class="text-xs font-bold truncate" style="color: var(--text-primary);">${esc(a.name)}</div>
                <div class="text-[11px] truncate" style="color: var(--text-secondary);">${esc(a.role)}</div>
              </div>
            </div>
            ${getPolicyBadgeHtml(a.hitl_policy)}
          </div>

          <div class="flex flex-wrap gap-1">
            ${a.allowed_tools.slice(0, 4).map((t) => `<span class="text-[10px] font-mono px-2 py-0.5 rounded-full border" style="border-color: var(--md-outline); background: var(--md-surface); color: var(--text-secondary);">${esc(t)}</span>`).join("")}
            ${a.allowed_tools.length > 4 ? `<span class="text-[10px] px-1" style="color: var(--text-muted);">+${a.allowed_tools.length - 4}</span>` : ""}
          </div>

          <div class="flex items-center justify-between pt-2 border-t text-[10px]" style="border-color: var(--md-outline); color: var(--text-muted);" onclick="event.stopPropagation()">
            <span>${a.allowed_tools.length} tools • max ${a.max_iterations} steps</span>
            <div class="flex items-center gap-1">
              <button onclick="openAgentModal('${esc(a.id)}')" class="px-2 py-0.5 rounded-full hover:opacity-75"><i class="fa-solid fa-pen"></i></button>
              <button onclick="duplicateAgent('${esc(a.id)}')" class="px-2 py-0.5 rounded-full hover:opacity-75"><i class="fa-regular fa-copy"></i></button>
              <button onclick="deleteAgent('${esc(a.id)}')" class="px-2 py-0.5 rounded-full" style="color: var(--danger);"><i class="fa-solid fa-trash"></i></button>
            </div>
          </div>
        </div>`;
    })
    .join("");
}

function selectAgent(agentId) {
  agentState.selectedAgentId = agentId;
  agentState.lastRunOutput = null;
  renderAgentList();
  renderAgentInspector();
}

function jumpToToolFromAgent(toolName) {
  wsState.selectedToolName = toolName;
  switchWorkstationTab("tools");
  renderToolCatalog();
  renderToolInspector();
}

function renderAgentInspector() {
  const panel = document.getElementById("ws-agent-inspector");
  if (!panel) return;

  const agent = agentState.agents.find((a) => a.id === agentState.selectedAgentId);
  if (!agent) {
    panel.innerHTML = `<div class="p-8 text-center text-xs" style="color: var(--text-muted);">Select an agent to inspect and test.</div>`;
    return;
  }

  panel.innerHTML = `
    <div class="space-y-4">
      <div class="flex items-start justify-between gap-3">
        <div class="flex items-center gap-3 min-w-0">
          <div class="w-11 h-11 rounded-xl ws-icon-box flex items-center justify-center text-lg shrink-0">
            <i class="${esc(agent.icon)}"></i>
          </div>
          <div class="min-w-0">
            <h3 class="text-sm font-bold truncate" style="color: var(--text-primary);">${esc(agent.name)}</h3>
            <p class="text-xs truncate" style="color: var(--text-secondary);">${esc(agent.role)}</p>
          </div>
        </div>
        <div class="flex items-center gap-2 shrink-0">
          ${getPolicyBadgeHtml(agent.hitl_policy)}
          <button onclick="openAgentModal('${esc(agent.id)}')" class="m3-chip text-[11px] py-1 px-3"><i class="fa-solid fa-pen"></i> Edit</button>
        </div>
      </div>

      <div class="p-3.5 rounded-xl border text-xs leading-relaxed" style="border-color: var(--md-outline); background: var(--md-surface-container); color: var(--text-secondary);">
        <div class="text-[10px] font-semibold uppercase tracking-wider mb-1" style="color: var(--text-muted);">System Instructions</div>
        ${esc(agent.system_prompt)}
      </div>

      <div>
        <div class="text-[11px] font-semibold mb-1.5" style="color: var(--text-secondary);">Authorized Tools (click to open in Tool Studio)</div>
        <div class="flex flex-wrap gap-1.5">
          ${agent.allowed_tools.map((t) => `<button type="button" onclick="jumpToToolFromAgent('${esc(t)}')" class="m3-chip text-[11px] py-1 px-3 font-mono">${esc(t)}</button>`).join("")}
        </div>
      </div>

      <div class="pt-3 border-t space-y-3" style="border-color: var(--md-outline);">
        <div class="flex items-center justify-between">
          <h4 class="text-xs font-bold" style="color: var(--text-primary);"><i class="fa-solid fa-flask mr-1.5" style="color: var(--accent);"></i>Agent Sandbox Runner</h4>
          <span class="text-[10px] font-mono" style="color: var(--text-muted);">model: ${esc(agent.model)} • max ${agent.max_iterations} steps</span>
        </div>

        <textarea id="ws-agent-test-prompt" rows="2" class="ws-input w-full p-3 text-xs" placeholder="Ask ${esc(agent.name)} to perform a task using its authorized tools..."></textarea>

        <details class="text-xs">
          <summary class="cursor-pointer text-[11px] font-medium select-none" style="color: var(--text-secondary);">Optional Upstream Context JSON</summary>
          <textarea id="ws-agent-test-ctx" rows="3" class="ws-input w-full p-2.5 mt-1.5 text-[11px] font-mono" placeholder='{"weather_summary": "Pune is 28C Clear sky"}'></textarea>
        </details>

        <div id="ws-agent-hitl-box" class="hidden p-3.5 rounded-xl border text-xs space-y-2" style="background: var(--warn-soft); border-color: var(--warn);">
          <p class="font-bold" style="color: var(--text-primary);"><i class="fa-solid fa-triangle-exclamation mr-1"></i> Agent HITL Confirmation Required</p>
          <p id="ws-agent-hitl-desc" class="text-[11px]" style="color: var(--text-secondary);"></p>
          <div class="flex gap-2 justify-end">
            <button type="button" onclick="document.getElementById('ws-agent-hitl-box').classList.add('hidden')" class="m3-chip py-1 px-3 text-[11px]">Cancel</button>
            <button type="button" onclick="runAgentSandboxTest(true)" class="ws-btn-danger px-4 py-1 text-[11px]">Confirm & Execute Agent</button>
          </div>
        </div>

        <button id="ws-run-agent-btn" type="button" onclick="runAgentSandboxTest(false)" class="ws-btn-primary w-full py-2.5 text-xs flex items-center justify-center gap-2">
          <i class="fa-solid fa-play"></i> Run Custom Agent
        </button>
      </div>

      <div id="ws-agent-output-area">${renderAgentRunOutputHtml()}</div>
    </div>`;
}

async function runAgentSandboxTest(confirmDestructive = false) {
  const agentId = agentState.selectedAgentId;
  const prompt = document.getElementById("ws-agent-test-prompt")?.value.trim();
  if (!agentId || !prompt) return;

  let upstreamContext = null;
  const rawCtx = document.getElementById("ws-agent-test-ctx")?.value.trim();
  if (rawCtx) {
    try {
      upstreamContext = JSON.parse(rawCtx);
    } catch (err) {
      agentState.lastRunOutput = { status: "error", response: `Invalid Upstream Context JSON: ${err.message}`, duration_ms: 0, tool_traces: [] };
      document.getElementById("ws-agent-output-area").innerHTML = renderAgentRunOutputHtml();
      return;
    }
  }

  document.getElementById("ws-agent-hitl-box")?.classList.add("hidden");
  const btn = document.getElementById("ws-run-agent-btn");
  if (btn) {
    btn.disabled = true;
    btn.innerHTML = `<i class="fa-solid fa-spinner fa-spin"></i> Executing...`;
  }

  try {
    const res = await fetch(`/api/workstation/agents/${encodeURIComponent(agentId)}/test`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ prompt, upstream_context: upstreamContext, confirm_destructive: confirmDestructive }),
    });
    const data = await res.json();
    if (!res.ok) {
      const detail = typeof data.detail === "string" ? data.detail : JSON.stringify(data.detail || data);
      agentState.lastRunOutput = { status: "error", response: `Error ${res.status}: ${detail}`, duration_ms: 0, tool_traces: [] };
      document.getElementById("ws-agent-output-area").innerHTML = renderAgentRunOutputHtml();
      return;
    }
    agentState.lastRunOutput = data;
    document.getElementById("ws-agent-output-area").innerHTML = renderAgentRunOutputHtml();

    if (data.status === "hitl_pending_confirmation") {
      const box = document.getElementById("ws-agent-hitl-box");
      const desc = document.getElementById("ws-agent-hitl-desc");
      if (desc && data.pending_action) desc.textContent = `Tool '${data.pending_action.tool_name}' requires confirmation.`;
      box?.classList.remove("hidden");
    }
  } catch (err) {
    agentState.lastRunOutput = { status: "error", response: `Request failed: ${err.message}`, duration_ms: 0, tool_traces: [] };
    document.getElementById("ws-agent-output-area").innerHTML = renderAgentRunOutputHtml();
  } finally {
    if (btn) {
      btn.disabled = false;
      btn.innerHTML = `<i class="fa-solid fa-play"></i> Run Custom Agent`;
    }
  }
}

function renderAgentRunOutputHtml() {
  const out = agentState.lastRunOutput;
  if (!out) return "";

  const statusBadge =
    out.status === "success"
      ? `<span class="ws-badge ws-badge-accent uppercase">${esc(out.status)}</span>`
      : out.status === "hitl_pending_confirmation"
      ? `<span class="ws-badge ws-badge-warn uppercase">${esc(out.status)}</span>`
      : `<span class="ws-badge ws-badge-danger uppercase">${esc(out.status)}</span>`;

  const parsed = typeof marked !== "undefined" ? marked.parse(out.response || "") : esc(out.response || "");
  const cleanHtml = typeof DOMPurify !== "undefined" ? DOMPurify.sanitize(parsed, { ADD_ATTR: ["target", "rel"] }) : parsed;
  const cardsHtml = typeof renderInteractiveToolCards === "function" ? renderInteractiveToolCards(out.tool_traces || []) : "";

  const traceHtml = (out.tool_traces || []).length
    ? `<details class="mt-3 pt-2 border-t text-xs" style="border-color: var(--md-outline);">
        <summary class="cursor-pointer font-mono text-[11px]" style="color: var(--text-secondary);">Tool Traces (${out.tool_traces.length})</summary>
        <div class="grid grid-cols-1 md:grid-cols-2 gap-2 mt-2">
          ${out.tool_traces
            .map(
              (t) => `<div class="p-2.5 rounded-xl border font-mono text-[10px]" style="background: var(--code-bg); border-color: var(--md-outline);">
                <div class="flex justify-between font-bold mb-1" style="color: var(--accent);"><span>${esc(t.tool)}</span><span>${t.duration_ms ? `${t.duration_ms} ms` : esc(t.hitl || (t.error ? "blocked" : ""))}</span></div>
                <pre class="overflow-x-auto" style="color: var(--text-secondary);">${esc(JSON.stringify(t.args, null, 2))}</pre>
              </div>`
            )
            .join("")}
        </div>
      </details>`
    : "";

  return `
    <div class="pt-3 border-t space-y-2.5" style="border-color: var(--md-outline);">
      <div class="flex items-center justify-between text-[11px]">
        ${statusBadge}
        <span class="font-mono" style="color: var(--text-muted);">${esc(out.execution_mode || "")} • ${out.iterations ?? 0} iter • ${out.duration_ms ?? 0} ms</span>
      </div>
      <div class="p-4 rounded-xl border prose-content" style="border-color: var(--md-outline); background: var(--md-surface-container);">
        ${cleanHtml}
        ${cardsHtml}
        ${traceHtml}
      </div>
    </div>`;
}

// ── Agent Modal CRUD ──
async function openAgentModal(agentId = null) {
  if (typeof loadWorkstationTools === "function" && typeof getAllFlatTools === "function" && getAllFlatTools().length === 0) {
    await loadWorkstationTools();
  }
  const agent = agentId ? agentState.agents.find((a) => a.id === agentId) : null;
  document.getElementById("agent-form-error").classList.add("hidden");
  document.getElementById("agent-id").value = agent?.id || "";
  document.getElementById("agent-modal-title").textContent = agent ? "Edit Custom Agent" : "New Custom Agent";
  document.getElementById("agent-name").value = agent?.name || "";
  document.getElementById("agent-role").value = agent?.role || "";
  document.getElementById("agent-system-prompt").value = agent?.system_prompt || "";
  document.getElementById("agent-hitl-policy").value = agent?.hitl_policy || "respect_destructive";
  document.getElementById("agent-model").value = agent?.model || "auto";
  document.getElementById("agent-max-iter").value = agent?.max_iterations || 5;
  document.getElementById("agent-tool-filter").value = "";

  agentState.modalIcon = agent?.icon || "fa-solid fa-robot";
  agentState.modalSelectedTools = new Set(agent?.allowed_tools || []);

  renderAgentIconPicker();
  renderAgentToolPicker();
  document.getElementById("ws-agent-modal").classList.remove("hidden");
}

function closeAgentModal() {
  document.getElementById("ws-agent-modal")?.classList.add("hidden");
}

function renderAgentIconPicker() {
  const el = document.getElementById("agent-icon-picker");
  if (!el) return;
  el.innerHTML = AGENT_ICON_OPTIONS.map((ic) => {
    const active = ic === agentState.modalIcon;
    return `<button type="button" onclick="agentState.modalIcon='${ic}';renderAgentIconPicker();" class="w-8 h-8 rounded-xl border flex items-center justify-center text-xs transition ${active ? "ws-icon-box" : ""}" style="border-color: ${active ? "var(--accent)" : "var(--md-outline)"}; color: ${active ? "var(--accent)" : "var(--text-secondary)"};"><i class="${ic}"></i></button>`;
  }).join("");
}

function renderAgentToolPicker() {
  const container = document.getElementById("agent-tools-picker");
  if (!container) return;
  const q = (document.getElementById("agent-tool-filter")?.value || "").trim().toLowerCase();
  const tools = typeof getAllFlatTools === "function" ? getAllFlatTools() : [];
  const list = tools.filter((t) => !q || t.name.toLowerCase().includes(q) || (t.app || "").toLowerCase().includes(q));

  container.innerHTML = list
    .map((t) => {
      const checked = agentState.modalSelectedTools.has(t.name);
      return `
        <label class="flex items-center justify-between gap-2 p-2 rounded-xl border cursor-pointer" style="border-color: var(--md-outline); background: var(--md-surface);">
          <div class="flex items-center gap-2 min-w-0">
            <input type="checkbox" ${checked ? "checked" : ""} onchange="toggleAgentModalTool('${esc(t.name)}', this.checked)" />
            <span class="text-[11px] font-mono truncate" style="color: var(--text-primary);">${esc(t.name)}</span>
          </div>
          ${getRiskChipHtml(t.risk)}
        </label>`;
    })
    .join("");
}

function toggleAgentModalTool(name, isChecked) {
  if (isChecked) agentState.modalSelectedTools.add(name);
  else agentState.modalSelectedTools.delete(name);
}

async function duplicateAgent(agentId) {
  const src = agentState.agents.find((a) => a.id === agentId);
  if (!src) return;
  const payload = {
    name: `${src.name} Copy`,
    role: src.role,
    icon: src.icon,
    accent: "blue",
    system_prompt: src.system_prompt,
    allowed_tools: src.allowed_tools,
    model: src.model,
    temperature: src.temperature,
    max_iterations: src.max_iterations,
    hitl_policy: src.hitl_policy,
  };
  const res = await fetch("/api/workstation/agents", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(payload) });
  if (res.ok) await loadCustomAgents();
}

async function deleteAgent(agentId) {
  await fetch(`/api/workstation/agents/${encodeURIComponent(agentId)}`, { method: "DELETE" });
  await loadCustomAgents();
}

async function submitAgentForm(e) {
  e.preventDefault();
  const errBox = document.getElementById("agent-form-error");
  errBox.classList.add("hidden");

  const existingId = document.getElementById("agent-id").value;
  const payload = {
    name: document.getElementById("agent-name").value.trim(),
    role: document.getElementById("agent-role").value.trim(),
    icon: agentState.modalIcon,
    accent: "blue",
    system_prompt: document.getElementById("agent-system-prompt").value.trim(),
    allowed_tools: Array.from(agentState.modalSelectedTools),
    hitl_policy: document.getElementById("agent-hitl-policy").value,
    model: document.getElementById("agent-model").value.trim() || "auto",
    max_iterations: Number(document.getElementById("agent-max-iter").value || 5),
  };

  const url = existingId ? `/api/workstation/agents/${encodeURIComponent(existingId)}` : "/api/workstation/agents";
  const method = existingId ? "PUT" : "POST";

  const res = await fetch(url, { method, headers: { "Content-Type": "application/json" }, body: JSON.stringify(payload) });
  const data = await res.json();
  if (!res.ok) {
    errBox.textContent = data.detail || "Failed to save agent.";
    errBox.classList.remove("hidden");
    return;
  }

  closeAgentModal();
  agentState.selectedAgentId = data.agent?.id || agentState.selectedAgentId;
  await loadCustomAgents();
}
