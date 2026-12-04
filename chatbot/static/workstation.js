/* ==========================================================================
   Google MCP Suite — Agentic Workstation Controller (Tool Studio)
   ========================================================================== */

const wsState = {
  mode: "chat",
  activeTab: "tools",
  filter: "all",
  catalog: { mcp_tools: [], presets: [], http_tools: [], summary: {} },
  selectedToolName: null,
  testUseRawJson: false,
  lastTestOutput: null,
};

function esc(str) {
  return String(str ?? "")
    .replace(/&/g, "&amp;")
    .replace(/</g, "&lt;")
    .replace(/>/g, "&gt;")
    .replace(/"/g, "&quot;")
    .replace(/'/g, "&#39;");
}

function getAppBadgeMeta(tool) {
  if (tool.kind === "preset") {
    return { icon: "fa-solid fa-sliders", label: "Preset" };
  }
  if (tool.kind === "http") {
    return { icon: "fa-solid fa-globe", label: tool.method || "HTTP" };
  }
  const map = {
    youtube: { icon: "fa-brands fa-youtube", label: "YouTube" },
    sheets: { icon: "fa-solid fa-table", label: "Sheets" },
    gmail: { icon: "fa-solid fa-envelope", label: "Gmail" },
    calendar: { icon: "fa-solid fa-calendar-days", label: "Calendar" },
    weather: { icon: "fa-solid fa-cloud-sun", label: "Weather" },
  };
  return map[tool.app] || { icon: "fa-solid fa-wrench", label: tool.app || "MCP" };
}

function getRiskChipHtml(risk) {
  if (risk === "hitl") return `<span class="ws-badge ws-badge-warn">HITL</span>`;
  if (risk === "write") return `<span class="ws-badge ws-badge-accent">Write</span>`;
  return `<span class="ws-badge">Read</span>`;
}

// ── Mode & Tab Navigation ──
function switchAppMode(mode) {
  wsState.mode = mode;
  const isWs = mode === "workstation";

  document.getElementById("chat-workspace-view")?.classList.toggle("hidden", isWs);
  document.getElementById("workstation-view")?.classList.toggle("hidden", !isWs);
  document.getElementById("sidebar-chat-nav")?.classList.toggle("hidden", isWs);
  document.getElementById("sidebar-workstation-nav")?.classList.toggle("hidden", !isWs);
  document.getElementById("header-chat-actions")?.classList.toggle("hidden", isWs);
  document.getElementById("header-ws-actions")?.classList.toggle("hidden", !isWs);
  document.getElementById("ws-header-tabs")?.classList.toggle("hidden", !isWs);

  document.getElementById("mode-btn-chat")?.classList.toggle("active", !isWs);
  document.getElementById("mode-btn-workstation")?.classList.toggle("active", isWs);

  const title = document.getElementById("header-title");
  const subtitle = document.getElementById("header-subtitle");
  const icon = document.getElementById("header-mode-icon");
  if (isWs) {
    if (title) title.textContent = "Cadence Workstation";
    if (subtitle) subtitle.textContent = "Tool Studio • Agent Builder • Workflows";
    if (icon) icon.className = "fa-solid fa-cubes";
    loadWorkstationTools();
    if (typeof loadCustomAgents === "function") loadCustomAgents();
    if (typeof loadWorkflows === "function") loadWorkflows();
  } else {
    if (title) title.textContent = "Cadence Chat Assistant";
    if (subtitle) subtitle.textContent = "ReAct Orchestrator • 3-Layer Guardrails";
    if (icon) icon.className = "fa-solid fa-robot";
  }

  if (typeof toggleSidebar === "function") toggleSidebar(false);
}

function switchWorkstationTab(tab) {
  wsState.activeTab = tab;
  ["tools", "agents", "workflows"].forEach((t) => {
    document.getElementById(`ws-panel-${t}`)?.classList.toggle("hidden", t !== tab);
    document.getElementById(`ws-tab-${t}`)?.classList.toggle("active", t === tab);
    document.getElementById(`ws-nav-${t}`)?.classList.toggle("active", t === tab);
  });
  document.getElementById("ws-tools-cta")?.classList.toggle("hidden", tab !== "tools");
  document.getElementById("ws-agents-cta")?.classList.toggle("hidden", tab !== "agents");
  document.getElementById("ws-workflows-cta")?.classList.toggle("hidden", tab !== "workflows");

  if (tab === "agents" && typeof loadCustomAgents === "function") {
    loadCustomAgents();
  } else if (tab === "workflows" && typeof loadWorkflows === "function") {
    loadWorkflows();
  }
}

// ── Catalog Loading & Filtering ──
async function loadWorkstationTools() {
  try {
    const res = await fetch("/api/workstation/tools");
    const data = await res.json();
    wsState.catalog = data;

    const countEl = document.getElementById("ws-sidebar-tools-count");
    if (countEl && data.summary) {
      countEl.textContent = `${data.summary.total_count} tools total`;
    }

    const allTools = getAllFlatTools();
    if (!wsState.selectedToolName || !allTools.some((t) => t.name === wsState.selectedToolName)) {
      wsState.selectedToolName = allTools[0]?.name || null;
    }

    renderToolCatalog();
    renderToolInspector();
  } catch (err) {
    const grid = document.getElementById("ws-tool-grid");
    if (grid) {
      grid.innerHTML = `<div class="col-span-full text-center py-8 text-xs ws-badge-danger">${esc(err.message)}</div>`;
    }
  }
}

function getAllFlatTools() {
  return [
    ...(wsState.catalog.presets || []),
    ...(wsState.catalog.http_tools || []),
    ...(wsState.catalog.mcp_tools || []),
  ];
}

function setToolFilter(filterKey, btnEl) {
  wsState.filter = filterKey;
  document.querySelectorAll(".filter-pill").forEach((el) => el.classList.remove("active"));
  btnEl?.classList.add("active");
  renderToolCatalog();
}

function renderToolCatalog() {
  const grid = document.getElementById("ws-tool-grid");
  if (!grid) return;

  const query = (document.getElementById("ws-tool-search")?.value || "").trim().toLowerCase();
  const f = wsState.filter;

  const items = getAllFlatTools().filter((t) => {
    if (f === "preset" && t.kind !== "preset") return false;
    if (f === "http" && t.kind !== "http") return false;
    if (!["all", "preset", "http"].includes(f) && (t.app !== f || t.kind !== "mcp")) return false;
    if (!query) return true;
    return (
      (t.name || "").toLowerCase().includes(query) ||
      (t.display_name || "").toLowerCase().includes(query) ||
      (t.description || "").toLowerCase().includes(query)
    );
  });

  if (items.length === 0) {
    grid.innerHTML = `<div class="col-span-full m3-surface p-8 text-center text-xs" style="color: var(--text-muted);">
      No tools match this filter. Clear search or add a Preset / HTTP tool.
    </div>`;
    return;
  }

  grid.innerHTML = items
    .map((t) => {
      const meta = getAppBadgeMeta(t);
      const selected = t.name === wsState.selectedToolName;
      const paramKeys = Object.keys(t.parameters?.properties || {});
      return `
        <div onclick="selectTool('${esc(t.name)}')" class="m3-card ws-tool-card ${selected ? "selected" : ""} p-4 flex flex-col gap-2.5">
          <div class="flex items-start justify-between gap-2">
            <div class="flex items-center gap-2.5 min-w-0">
              <div class="w-9 h-9 rounded-xl ws-icon-box flex items-center justify-center text-sm shrink-0">
                <i class="${meta.icon}"></i>
              </div>
              <div class="min-w-0">
                <div class="text-xs font-bold truncate" style="color: var(--text-primary);">${esc(t.display_name || t.name)}</div>
                <div class="text-[10px] font-mono truncate" style="color: var(--text-muted);">${esc(t.name)}</div>
              </div>
            </div>
            ${getRiskChipHtml(t.risk)}
          </div>
          <p class="text-[11px] line-clamp-2 leading-relaxed" style="color: var(--text-secondary);">${esc(t.description)}</p>
          <div class="flex items-center justify-between gap-2 pt-2 mt-auto border-t text-[10px]" style="border-color: var(--md-outline); color: var(--text-muted);">
            <span>${meta.label} • ${paramKeys.length} param${paramKeys.length === 1 ? "" : "s"}</span>
            <div class="flex items-center gap-1" onclick="event.stopPropagation()">
              ${
                t.kind === "mcp"
                  ? `<button onclick="cloneAsPreset('${esc(t.name)}')" class="px-2 py-0.5 rounded-full font-semibold hover:opacity-80" style="color: var(--accent);">+ Preset</button>`
                  : ""
              }
              ${
                t.kind === "preset"
                  ? `<button onclick="editPreset('${esc(t.id)}')" class="px-2 py-0.5 rounded-full hover:opacity-75"><i class="fa-solid fa-pen"></i></button>
                     <button onclick="deletePreset('${esc(t.id)}')" class="px-2 py-0.5 rounded-full" style="color: var(--danger);"><i class="fa-solid fa-trash"></i></button>`
                  : ""
              }
              ${
                t.kind === "http"
                  ? `<button onclick="editHttpTool('${esc(t.id)}')" class="px-2 py-0.5 rounded-full hover:opacity-75"><i class="fa-solid fa-pen"></i></button>
                     <button onclick="deleteHttpTool('${esc(t.id)}')" class="px-2 py-0.5 rounded-full" style="color: var(--danger);"><i class="fa-solid fa-trash"></i></button>`
                  : ""
              }
            </div>
          </div>
        </div>`;
    })
    .join("");
}

function selectTool(toolName) {
  wsState.selectedToolName = toolName;
  wsState.lastTestOutput = null;
  renderToolCatalog();
  renderToolInspector();
}

// ── Inspector & Dynamic Live Test Bench ──
function resolveParamType(spec) {
  if (!spec) return "string";
  if (spec.type) return spec.type;
  if (Array.isArray(spec.anyOf)) {
    const nonNull = spec.anyOf.find((x) => x && x.type && x.type !== "null");
    if (nonNull) return nonNull.type;
  }
  return "string";
}

function isNestedArrayParam(spec) {
  if (!spec) return false;
  if (spec.type === "array" && spec.items?.type === "array") return true;
  if (Array.isArray(spec.anyOf)) {
    return spec.anyOf.some((x) => x?.type === "array" && x?.items?.type === "array");
  }
  return false;
}

function renderToolInspector() {
  const panel = document.getElementById("ws-tool-inspector");
  if (!panel) return;

  const tool = getAllFlatTools().find((t) => t.name === wsState.selectedToolName);
  if (!tool) {
    panel.innerHTML = `<div class="p-8 text-center text-xs" style="color: var(--text-muted);">Select a tool on the left to inspect and test it.</div>`;
    return;
  }

  const meta = getAppBadgeMeta(tool);
  const props = tool.parameters?.properties || {};
  const requiredSet = new Set(tool.parameters?.required || []);
  const propEntries = Object.entries(props);

  let extraMetaHtml = "";
  if (tool.kind === "preset") {
    extraMetaHtml = `<div class="p-3 rounded-xl border text-[11px] space-y-1" style="border-color: var(--md-outline); background: var(--md-surface-container);">
      <div><b>Base Tool:</b> <code class="font-mono">${esc(tool.base_tool_name)}</code></div>
      <div><b>Default Args:</b> <code class="font-mono">${esc(JSON.stringify(tool.default_args))}</code></div>
      <div><b>Locked:</b> ${(tool.locked_fields || []).length ? tool.locked_fields.map((f) => `<code class="mr-1">${esc(f)}</code>`).join("") : "None"}</div>
    </div>`;
  } else if (tool.kind === "http") {
    extraMetaHtml = `<div class="p-3 rounded-xl border text-[11px]" style="border-color: var(--md-outline); background: var(--md-surface-container);">
      <span class="font-bold mr-1.5" style="color: var(--accent);">${esc(tool.method)}</span>
      <code class="font-mono break-all">${esc(tool.url_template)}</code>
    </div>`;
  }

  const fieldsHtml =
    propEntries.length === 0
      ? `<p class="text-[11px] italic py-2" style="color: var(--text-muted);">No input parameters required.</p>`
      : propEntries
          .map(([k, spec]) => {
            const pType = resolveParamType(spec);
            const nestedArr = isNestedArrayParam(spec);
            const isReq = requiredSet.has(k);
            const hasDef = spec.default !== undefined && spec.default !== null;
            const defVal = hasDef ? (typeof spec.default === "object" ? JSON.stringify(spec.default) : String(spec.default)) : "";

            if (pType === "boolean") {
              return `
                <div>
                  <label class="ws-label flex items-center justify-between">
                    <span class="font-mono">${esc(k)} ${isReq ? '<span style="color: var(--danger);">*</span>' : ""}</span>
                    <span class="text-[10px] font-normal" style="color: var(--text-muted);">boolean</span>
                  </label>
                  <select data-ws-arg="${esc(k)}" data-ws-type="boolean" class="ws-input w-full px-3 py-2 text-xs font-mono">
                    ${isReq ? "" : `<option value="" ${!hasDef ? "selected" : ""}>(default / omit)</option>`}
                    <option value="false" ${defVal === "false" || (isReq && !hasDef) ? "selected" : ""}>false</option>
                    <option value="true" ${defVal === "true" ? "selected" : ""}>true</option>
                  </select>
                </div>`;
            }

            let placeholder = spec.description || k;
            if (!spec.description) {
              if (nestedArr) placeholder = 'JSON 2D array e.g. [["Col1", "Col2"]]';
              else if (pType === "array") placeholder = 'Comma-separated or JSON array e.g. ["a", "b"]';
              else if (pType === "object") placeholder = 'JSON object e.g. {"key": "value"}';
            }

            return `
              <div>
                <label class="ws-label flex items-center justify-between">
                  <span class="font-mono">${esc(k)} ${isReq ? '<span style="color: var(--danger);">*</span>' : ""}</span>
                  <span class="text-[10px] font-normal" style="color: var(--text-muted);">${esc(nestedArr ? "array[][]" : pType)}</span>
                </label>
                <input
                  data-ws-arg="${esc(k)}"
                  data-ws-type="${esc(pType)}"
                  data-ws-nested="${nestedArr ? "1" : "0"}"
                  value="${esc(defVal)}"
                  placeholder="${esc(placeholder)}"
                  class="ws-input w-full px-3 py-2 text-xs font-mono"
                />
              </div>`;
          })
          .join("");

  panel.innerHTML = `
    <div class="space-y-4">
      <div class="flex items-start justify-between gap-3">
        <div class="flex items-center gap-3 min-w-0">
          <div class="w-10 h-10 rounded-xl ws-icon-box flex items-center justify-center text-base shrink-0">
            <i class="${meta.icon}"></i>
          </div>
          <div class="min-w-0">
            <h3 class="text-sm font-bold truncate" style="color: var(--text-primary);">${esc(tool.display_name || tool.name)}</h3>
            <p class="text-[11px] font-mono truncate" style="color: var(--text-muted);">${esc(tool.name)}</p>
          </div>
        </div>
        ${getRiskChipHtml(tool.risk)}
      </div>

      <p class="text-xs leading-relaxed" style="color: var(--text-secondary);">${esc(tool.description)}</p>
      ${extraMetaHtml}

      <div class="pt-3 border-t space-y-3" style="border-color: var(--md-outline);">
        <div class="flex items-center justify-between">
          <h4 class="text-xs font-bold" style="color: var(--text-primary);"><i class="fa-solid fa-play mr-1.5" style="color: var(--accent);"></i>Live Test Bench</h4>
          <button type="button" onclick="toggleRawJsonTest()" class="text-[11px] font-mono hover:underline" style="color: var(--accent);">
            ${wsState.testUseRawJson ? "Form Inputs" : "Raw JSON"}
          </button>
        </div>

        ${
          wsState.testUseRawJson
            ? `<textarea id="ws-raw-json-input" rows="5" class="ws-input w-full p-3 text-xs font-mono">${esc(JSON.stringify(getDefaultArgsObject(tool), null, 2))}</textarea>`
            : `<div class="space-y-2.5">${fieldsHtml}</div>`
        }

        <div id="ws-test-hitl-box" class="hidden p-3 rounded-xl border text-xs space-y-2" style="background: var(--warn-soft); border-color: var(--warn);">
          <p class="font-bold" style="color: var(--text-primary);"><i class="fa-solid fa-triangle-exclamation mr-1"></i> HITL Protected Action</p>
          <p class="text-[11px]" style="color: var(--text-secondary);">Confirm executing this external write/deletion tool live.</p>
          <div class="flex gap-2 justify-end">
            <button type="button" onclick="document.getElementById('ws-test-hitl-box').classList.add('hidden')" class="m3-chip py-1 px-3 text-[11px]">Cancel</button>
            <button type="button" onclick="runToolLiveTest(true)" class="ws-btn-danger px-4 py-1 text-[11px]">Confirm & Run</button>
          </div>
        </div>

        <button id="ws-run-test-btn" type="button" onclick="runToolLiveTest(false)" class="ws-btn-primary w-full py-2.5 text-xs flex items-center justify-center gap-2">
          <i class="fa-solid fa-bolt"></i> Run Live Test
        </button>
      </div>

      <div id="ws-test-output-area">${renderTestOutputHtml()}</div>
    </div>`;
}

function getDefaultArgsObject(tool) {
  const out = {};
  const requiredSet = new Set(tool.parameters?.required || []);
  for (const [k, spec] of Object.entries(tool.parameters?.properties || {})) {
    if (spec.default !== undefined && spec.default !== null) {
      out[k] = spec.default;
    } else if (requiredSet.has(k)) {
      const pType = resolveParamType(spec);
      if (pType === "array") out[k] = isNestedArrayParam(spec) ? [[]] : [];
      else if (pType === "object") out[k] = {};
      else if (pType === "integer" || pType === "number") out[k] = 0;
      else if (pType === "boolean") out[k] = false;
      else out[k] = "";
    }
  }
  return out;
}

function toggleRawJsonTest() {
  wsState.testUseRawJson = !wsState.testUseRawJson;
  renderToolInspector();
}

function collectTestArguments() {
  if (wsState.testUseRawJson) {
    return JSON.parse(document.getElementById("ws-raw-json-input")?.value || "{}");
  }
  const args = {};
  document.querySelectorAll("[data-ws-arg]").forEach((el) => {
    const k = el.getAttribute("data-ws-arg");
    const t = el.getAttribute("data-ws-type");
    const nested = el.getAttribute("data-ws-nested") === "1";
    const val = el.value.trim();
    if (val === "") return;
    if (t === "integer") {
      if (!/^-?\d+$/.test(val)) throw new Error(`'${k}' must be an integer`);
      args[k] = parseInt(val, 10);
    } else if (t === "number") {
      const n = Number(val);
      if (Number.isNaN(n)) throw new Error(`'${k}' must be a number`);
      args[k] = n;
    } else if (t === "boolean") {
      args[k] = val.toLowerCase() === "true";
    } else if (t === "array") {
      if (val.startsWith("[")) {
        const parsed = JSON.parse(val);
        if (!Array.isArray(parsed)) throw new Error(`'${k}' must be a JSON array`);
        args[k] = parsed;
      } else if (!nested) {
        args[k] = val.split(",").map((s) => s.trim()).filter(Boolean);
      } else {
        throw new Error(`'${k}' expects a JSON array like [["Col1", "Col2"]]`);
      }
    } else if (t === "object") {
      const parsed = JSON.parse(val);
      if (!parsed || typeof parsed !== "object" || Array.isArray(parsed)) {
        throw new Error(`'${k}' must be a JSON object like {"key": "value"}`);
      }
      args[k] = parsed;
    } else {
      args[k] = val;
    }
  });
  return args;
}

async function runToolLiveTest(confirmDestructive = false) {
  const toolName = wsState.selectedToolName;
  if (!toolName) return;

  let args = {};
  try {
    args = collectTestArguments();
  } catch (err) {
    wsState.lastTestOutput = { status: "error", duration_ms: 0, result: { status: "error", error: { code: "INVALID_INPUT", message: err.message } } };
    document.getElementById("ws-test-output-area").innerHTML = renderTestOutputHtml();
    return;
  }

  document.getElementById("ws-test-hitl-box")?.classList.add("hidden");
  const btn = document.getElementById("ws-run-test-btn");
  if (btn) {
    btn.disabled = true;
    btn.innerHTML = `<i class="fa-solid fa-spinner fa-spin"></i> Running...`;
  }

  try {
    const res = await fetch("/api/workstation/tools/test", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ tool_name: toolName, arguments: args, confirm_destructive: confirmDestructive }),
    });
    const data = await res.json();
    if (!res.ok) {
      const detail = typeof data.detail === "string" ? data.detail : JSON.stringify(data.detail || data);
      wsState.lastTestOutput = {
        status: "error",
        duration_ms: 0,
        result: { status: "error", error: { code: `HTTP_${res.status}`, message: detail } },
      };
      document.getElementById("ws-test-output-area").innerHTML = renderTestOutputHtml();
      return;
    }
    if (data.status === "hitl_required") {
      document.getElementById("ws-test-hitl-box")?.classList.remove("hidden");
      return;
    }
    wsState.lastTestOutput = data;
    document.getElementById("ws-test-output-area").innerHTML = renderTestOutputHtml();
  } catch (err) {
    wsState.lastTestOutput = { status: "error", duration_ms: 0, result: { status: "error", error: { code: "NETWORK_ERROR", message: err.message } } };
    document.getElementById("ws-test-output-area").innerHTML = renderTestOutputHtml();
  } finally {
    if (btn) {
      btn.disabled = false;
      btn.innerHTML = `<i class="fa-solid fa-bolt"></i> Run Live Test`;
    }
  }
}

function renderTestOutputHtml() {
  if (!wsState.lastTestOutput) return "";
  const out = wsState.lastTestOutput;
  const ok = out.result?.status === "success" || (out.status === "executed" && out.result?.status !== "error" && !out.result?.error);
  const badge = ok ? `<span class="ws-badge ws-badge-accent">Success</span>` : `<span class="ws-badge ws-badge-danger">Error</span>`;
  const errObj = out.result?.error;
  const errMsg = errObj?.message || (typeof out.result === "string" && !ok ? out.result : "");
  const setupUrl = errObj?.details?.setup_url;

  const alertHtml =
    !ok && errMsg
      ? `<div class="p-3 rounded-xl border text-xs space-y-2" style="background: var(--danger-soft); border-color: var(--danger); color: var(--text-primary);">
          <div class="font-semibold">${esc(errObj?.code ? `[${errObj.code}] ` : "")}${esc(errMsg)}</div>
          ${
            setupUrl
              ? `<a href="${esc(setupUrl)}" target="_blank" rel="noopener noreferrer" class="ws-btn-primary inline-flex items-center gap-1.5 px-3 py-1 text-[11px] no-underline">
                  <i class="fa-solid fa-arrow-up-right-from-square"></i> Open Channel Setup
                </a>`
              : ""
          }
        </div>`
      : "";

  return `
    <div class="pt-3 border-t space-y-2" style="border-color: var(--md-outline);">
      <div class="flex items-center justify-between text-[11px]">
        ${badge}
        <span class="font-mono" style="color: var(--text-muted);">${out.duration_ms ?? 0} ms</span>
      </div>
      ${alertHtml}
      <pre class="p-3 rounded-xl border text-[11px] font-mono overflow-x-auto max-h-64" style="background: var(--code-bg); border-color: var(--md-outline); color: var(--text-secondary);">${esc(JSON.stringify(out.result ?? out, null, 2))}</pre>
    </div>`;
}

// ── Preset Modal CRUD ──
function openPresetModal(presetObj = null, prefillBaseTool = null) {
  const modal = document.getElementById("ws-preset-modal");
  const select = document.getElementById("preset-base-tool");
  const mcpList = wsState.catalog.mcp_tools || [];
  select.innerHTML = mcpList.map((m) => `<option value="${esc(m.name)}">${esc(m.app)} • ${esc(m.name)}</option>`).join("");

  document.getElementById("preset-form-error").classList.add("hidden");
  document.getElementById("preset-id").value = presetObj?.id || "";
  document.getElementById("preset-modal-title").textContent = presetObj ? "Edit Tool Preset" : "New Custom Tool Preset";
  document.getElementById("preset-display-name").value = presetObj?.display_name || (prefillBaseTool ? `${prefillBaseTool} Preset` : "");
  document.getElementById("preset-name").value = presetObj?.name || (prefillBaseTool ? `preset_${prefillBaseTool}` : "");
  document.getElementById("preset-description").value = presetObj?.description || "";
  document.getElementById("preset-hitl").checked = Boolean(presetObj?.requires_hitl);

  if (presetObj?.base_tool_name) select.value = presetObj.base_tool_name;
  else if (prefillBaseTool) select.value = prefillBaseTool;

  renderPresetBaseFields(presetObj?.default_args || {}, presetObj?.locked_fields || []);
  modal.classList.remove("hidden");
}

function closePresetModal() {
  document.getElementById("ws-preset-modal")?.classList.add("hidden");
}

function autoSlugPreset() {
  if (document.getElementById("preset-id").value) return;
  const val = document.getElementById("preset-display-name").value.trim().toLowerCase().replace(/[^a-z0-9]+/g, "_").replace(/^_+|_+$/g, "");
  document.getElementById("preset-name").value = val ? (val.startsWith("preset_") ? val : `preset_${val}`) : "";
}

function renderPresetBaseFields(existingDefaults = {}, existingLocked = []) {
  const container = document.getElementById("preset-fields-container");
  const baseName = document.getElementById("preset-base-tool").value;
  const tool = (wsState.catalog.mcp_tools || []).find((m) => m.name === baseName);
  const props = tool?.parameters?.properties || {};
  const lockedSet = new Set(existingLocked);
  const entries = Object.entries(props);

  if (entries.length === 0) {
    container.innerHTML = `<p class="text-[11px]" style="color: var(--text-muted);">Base tool has no parameters.</p>`;
    return;
  }

  container.innerHTML = entries
    .map(([k, spec]) => {
      const val = existingDefaults[k] !== undefined ? (typeof existingDefaults[k] === "object" ? JSON.stringify(existingDefaults[k]) : existingDefaults[k]) : "";
      const isLocked = lockedSet.has(k);
      return `
        <div class="flex items-center gap-2">
          <div class="flex-1">
            <div class="text-[10px] font-mono mb-0.5" style="color: var(--text-secondary);">${esc(k)} (${esc(spec.type || "string")})</div>
            <input data-preset-arg="${esc(k)}" data-preset-type="${esc(spec.type || "string")}" value="${esc(val)}" placeholder="Optional default or {{var}}" class="ws-input w-full px-2.5 py-1.5 text-xs font-mono" />
          </div>
          <label class="flex items-center gap-1 pt-4 cursor-pointer shrink-0">
            <input type="checkbox" data-preset-lock="${esc(k)}" ${isLocked ? "checked" : ""} />
            <span class="text-[10px]" style="color: var(--text-secondary);">Lock</span>
          </label>
        </div>`;
    })
    .join("");
}

function cloneAsPreset(baseToolName) {
  openPresetModal(null, baseToolName);
}

function editPreset(presetId) {
  const p = (wsState.catalog.presets || []).find((x) => x.id === presetId);
  if (p) openPresetModal(p);
}

async function deletePreset(presetId) {
  await fetch(`/api/workstation/tools/presets/${encodeURIComponent(presetId)}`, { method: "DELETE" });
  await loadWorkstationTools();
}

async function submitPresetForm(e) {
  e.preventDefault();
  const errBox = document.getElementById("preset-form-error");
  errBox.classList.add("hidden");

  const defaultArgs = {};
  const lockedFields = [];
  document.querySelectorAll("[data-preset-arg]").forEach((el) => {
    const k = el.getAttribute("data-preset-arg");
    const t = el.getAttribute("data-preset-type");
    const raw = el.value.trim();
    if (raw === "") return;
    if (t === "integer" && /^-?\d+$/.test(raw)) defaultArgs[k] = parseInt(raw, 10);
    else if (t === "number" && !Number.isNaN(Number(raw))) defaultArgs[k] = Number(raw);
    else if ((t === "array" || t === "object") && (raw.startsWith("[") || raw.startsWith("{"))) {
      try { defaultArgs[k] = JSON.parse(raw); } catch (_) { defaultArgs[k] = raw; }
    } else {
      defaultArgs[k] = raw;
    }
  });
  document.querySelectorAll("[data-preset-lock]").forEach((cb) => {
    if (cb.checked) lockedFields.push(cb.getAttribute("data-preset-lock"));
  });

  const existingId = document.getElementById("preset-id").value;
  const payload = {
    display_name: document.getElementById("preset-display-name").value.trim(),
    name: document.getElementById("preset-name").value.trim(),
    base_tool_name: document.getElementById("preset-base-tool").value,
    description: document.getElementById("preset-description").value.trim(),
    default_args: defaultArgs,
    locked_fields: lockedFields,
    requires_hitl: document.getElementById("preset-hitl").checked,
  };

  const url = existingId ? `/api/workstation/tools/presets/${encodeURIComponent(existingId)}` : "/api/workstation/tools/presets";
  const method = existingId ? "PUT" : "POST";

  const res = await fetch(url, { method, headers: { "Content-Type": "application/json" }, body: JSON.stringify(payload) });
  const data = await res.json();
  if (!res.ok) {
    errBox.textContent = data.detail || "Failed to save preset.";
    errBox.classList.remove("hidden");
    return;
  }

  closePresetModal();
  wsState.selectedToolName = data.preset?.name || wsState.selectedToolName;
  await loadWorkstationTools();
}

// ── HTTP / Webhook Tool Modal CRUD ──
function openHttpToolModal(httpObj = null) {
  document.getElementById("http-form-error").classList.add("hidden");
  document.getElementById("http-id").value = httpObj?.id || "";
  document.getElementById("http-modal-title").textContent = httpObj ? "Edit HTTP Tool" : "New Custom HTTP / Webhook Tool";
  document.getElementById("http-display-name").value = httpObj?.display_name || "";
  document.getElementById("http-name").value = httpObj?.name || "";
  document.getElementById("http-method").value = httpObj?.method || "GET";
  document.getElementById("http-url").value = httpObj?.url_template || "";
  document.getElementById("http-description").value = httpObj?.description || "";
  document.getElementById("http-headers").value = JSON.stringify(httpObj?.headers || { Accept: "application/json" }, null, 2);
  document.getElementById("http-body").value = httpObj?.body_template || "";
  document.getElementById("http-timeout").value = httpObj?.timeout_seconds || 10;
  document.getElementById("http-hitl").checked = Boolean(httpObj?.requires_hitl);

  const container = document.getElementById("http-params-container");
  container.innerHTML = "";
  const props = httpObj?.parameters_schema?.properties || {};
  const reqSet = new Set(httpObj?.parameters_schema?.required || []);
  const keys = Object.keys(props);
  if (keys.length === 0) addHttpParamRow();
  else keys.forEach((k) => addHttpParamRow(k, props[k].type || "string", props[k].description || "", reqSet.has(k)));
  document.getElementById("ws-http-modal").classList.remove("hidden");
}

function closeHttpToolModal() {
  document.getElementById("ws-http-modal")?.classList.add("hidden");
}

function autoSlugHttp() {
  if (document.getElementById("http-id").value) return;
  const val = document.getElementById("http-display-name").value.trim().toLowerCase().replace(/[^a-z0-9]+/g, "_").replace(/^_+|_+$/g, "");
  document.getElementById("http-name").value = val ? (val.startsWith("http_") ? val : `http_${val}`) : "";
}

function addHttpParamRow(name = "", type = "string", desc = "", required = false) {
  const container = document.getElementById("http-params-container");
  const row = document.createElement("div");
  row.className = "http-param-row grid grid-cols-12 gap-2 items-center";
  row.innerHTML = `
    <input data-hp="name" value="${esc(name)}" placeholder="param_name" class="col-span-3 ws-input px-2 py-1.5 text-xs font-mono" />
    <select data-hp="type" class="col-span-3 ws-input px-2 py-1.5 text-xs">
      <option value="string" ${type === "string" ? "selected" : ""}>string</option>
      <option value="integer" ${type === "integer" ? "selected" : ""}>integer</option>
      <option value="number" ${type === "number" ? "selected" : ""}>number</option>
      <option value="boolean" ${type === "boolean" ? "selected" : ""}>boolean</option>
    </select>
    <input data-hp="desc" value="${esc(desc)}" placeholder="Description" class="col-span-4 ws-input px-2 py-1.5 text-xs" />
    <label class="col-span-1 flex items-center justify-center"><input data-hp="req" type="checkbox" ${required ? "checked" : ""} /></label>
    <button type="button" onclick="this.parentElement.remove()" class="col-span-1 text-xs" style="color: var(--danger);"><i class="fa-solid fa-xmark"></i></button>`;
  container.appendChild(row);
}

function editHttpTool(toolId) {
  const t = (wsState.catalog.http_tools || []).find((x) => x.id === toolId);
  if (t) openHttpToolModal(t);
}

async function deleteHttpTool(toolId) {
  await fetch(`/api/workstation/tools/http/${encodeURIComponent(toolId)}`, { method: "DELETE" });
  await loadWorkstationTools();
}

async function submitHttpToolForm(e) {
  e.preventDefault();
  const errBox = document.getElementById("http-form-error");
  errBox.classList.add("hidden");

  let headersObj = {};
  try {
    const rawH = document.getElementById("http-headers").value.trim();
    headersObj = rawH ? JSON.parse(rawH) : {};
  } catch (err) {
    errBox.textContent = `Invalid Headers JSON: ${err.message}`;
    errBox.classList.remove("hidden");
    return;
  }

  const properties = {};
  const required = [];
  document.querySelectorAll(".http-param-row").forEach((row) => {
    const pName = row.querySelector('[data-hp="name"]').value.trim();
    if (!pName) return;
    properties[pName] = { type: row.querySelector('[data-hp="type"]').value, description: row.querySelector('[data-hp="desc"]').value.trim() || pName };
    if (row.querySelector('[data-hp="req"]').checked) required.push(pName);
  });

  const existingId = document.getElementById("http-id").value;
  const payload = {
    display_name: document.getElementById("http-display-name").value.trim(),
    name: document.getElementById("http-name").value.trim(),
    method: document.getElementById("http-method").value,
    url_template: document.getElementById("http-url").value.trim(),
    description: document.getElementById("http-description").value.trim(),
    headers: headersObj,
    body_template: document.getElementById("http-body").value,
    parameters_schema: { type: "object", properties, required },
    requires_hitl: document.getElementById("http-hitl").checked,
    timeout_seconds: Number(document.getElementById("http-timeout").value || 10),
  };

  const url = existingId ? `/api/workstation/tools/http/${encodeURIComponent(existingId)}` : "/api/workstation/tools/http";
  const method = existingId ? "PUT" : "POST";

  const res = await fetch(url, { method, headers: { "Content-Type": "application/json" }, body: JSON.stringify(payload) });
  const data = await res.json();
  if (!res.ok) {
    errBox.textContent = data.detail || "Failed to save HTTP tool.";
    errBox.classList.remove("hidden");
    return;
  }

  closeHttpToolModal();
  wsState.selectedToolName = data.tool?.name || wsState.selectedToolName;
  await loadWorkstationTools();
}
