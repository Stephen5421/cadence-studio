/* ==========================================================================
   Google MCP Suite — 16:9 Side-by-Side Workflow Canvas + Step View + SSE
   ========================================================================== */

const wfState = {
  workflows: [],
  currentWorkflow: null,
  selectedNodeId: null,
  viewMode: "both", // 'canvas' | 'steps' | 'both'
  rightTab: "config", // 'config' | 'run'
  pendingWire: null,
  zoom: 1.0,
  currentRun: null,
  eventSource: null,
};

const NODE_TYPE_META = {
  trigger: { label: "Trigger", icon: "fa-solid fa-bolt" },
  agent: { label: "Agent", icon: "fa-solid fa-robot" },
  tool: { label: "Tool", icon: "fa-solid fa-wrench" },
  condition: { label: "Condition", icon: "fa-solid fa-code-branch" },
  hitl: { label: "HITL Gate", icon: "fa-solid fa-shield-halved" },
  output: { label: "Output", icon: "fa-solid fa-flag-checkered" },
};

async function loadWorkflows() {
  try {
    const res = await fetch("/api/workstation/workflows");
    const data = await res.json();
    wfState.workflows = data.workflows || [];

    const sideCount = document.getElementById("ws-sidebar-workflows-count");
    if (sideCount) sideCount.textContent = `${wfState.workflows.length} flow${wfState.workflows.length === 1 ? "" : "s"}`;
    if (typeof loadChatWorkflowShortcuts === "function") loadChatWorkflowShortcuts();

    if (!wfState.currentWorkflow || !wfState.workflows.some((w) => w.id === wfState.currentWorkflow.id)) {
      wfState.currentWorkflow = wfState.workflows[0] ? JSON.parse(JSON.stringify(wfState.workflows[0])) : null;
      wfState.selectedNodeId = wfState.currentWorkflow?.graph?.nodes?.[0]?.id || null;
    }

    renderWorkflowSelector();
    renderAllWorkflowViews();
  } catch (err) {
    setSaveStatus(`Load failed: ${err.message}`, true);
  }
}

function renderWorkflowSelector() {
  const sel = document.getElementById("wf-selector");
  const nameInp = document.getElementById("wf-name-input");
  if (!sel) return;
  sel.innerHTML = wfState.workflows
    .map((w) => `<option value="${esc(w.id)}" ${w.id === wfState.currentWorkflow?.id ? "selected" : ""}>${esc(w.name)}</option>`)
    .join("");
  if (nameInp && wfState.currentWorkflow) nameInp.value = wfState.currentWorkflow.name || "";
}

function selectWorkflowById(wfId) {
  const found = wfState.workflows.find((w) => w.id === wfId);
  if (!found) return;
  wfState.currentWorkflow = JSON.parse(JSON.stringify(found));
  wfState.selectedNodeId = wfState.currentWorkflow.graph?.nodes?.[0]?.id || null;
  wfState.pendingWire = null;
  wfState.currentRun = null;
  closeEventStream();
  renderWorkflowSelector();
  renderAllWorkflowViews();
}

function updateCurrentWorkflowMeta() {
  if (!wfState.currentWorkflow) return;
  const val = document.getElementById("wf-name-input")?.value;
  if (val !== undefined) wfState.currentWorkflow.name = val;
}

function setSaveStatus(msg, isError = false) {
  const el = document.getElementById("wf-save-status");
  if (!el) return;
  el.textContent = msg;
  el.style.color = isError ? "var(--danger)" : "var(--text-muted)";
}

// ── 16:9 Responsive Horizontal Split Layout ──
function setWorkflowViewMode(mode) {
  wfState.viewMode = mode;
  ["canvas", "steps", "both"].forEach((m) => {
    document.getElementById(`wf-view-${m}`)?.classList.toggle("active", m === mode);
  });

  const canvasWrap = document.getElementById("wf-canvas-wrap");
  const stepsWrap = document.getElementById("wf-steps-wrap");
  if (!canvasWrap || !stepsWrap) return;

  canvasWrap.classList.remove("hidden", "lg:col-span-6", "lg:col-span-9");
  stepsWrap.classList.remove("hidden", "lg:col-span-3", "lg:col-span-9");

  if (mode === "canvas") {
    canvasWrap.classList.add("lg:col-span-9");
    stepsWrap.classList.add("hidden");
  } else if (mode === "steps") {
    canvasWrap.classList.add("hidden");
    stepsWrap.classList.add("lg:col-span-9");
  } else {
    canvasWrap.classList.add("lg:col-span-6");
    stepsWrap.classList.add("lg:col-span-3");
  }
  renderWorkflowCanvas();
}

function setWorkflowRightTab(tab) {
  wfState.rightTab = tab;
  document.getElementById("wf-right-btn-config")?.classList.toggle("active", tab === "config");
  document.getElementById("wf-right-btn-run")?.classList.toggle("active", tab === "run");
  document.getElementById("wf-node-inspector")?.classList.toggle("hidden", tab !== "config");
  document.getElementById("wf-run-panel")?.classList.toggle("hidden", tab !== "run");
  if (tab === "config") renderWorkflowInspector();
  else renderWorkflowRunPanel();
}

function openWorkflowRunPanel() {
  switchWorkstationTab("workflows");
  setWorkflowRightTab("run");
}

function adjustWfZoom(delta) {
  wfState.zoom = Math.min(1.4, Math.max(0.6, +(wfState.zoom + delta).toFixed(2)));
  applyWfZoom();
}

function resetWfZoom() {
  wfState.zoom = 1.0;
  applyWfZoom();
}

function applyWfZoom() {
  const stage = document.getElementById("wf-stage");
  const label = document.getElementById("wf-zoom-label");
  if (stage) stage.style.transform = `scale(${wfState.zoom})`;
  if (label) label.textContent = `${Math.round(wfState.zoom * 100)}%`;
}

function renderAllWorkflowViews() {
  renderWorkflowCanvas();
  renderWorkflowSteps();
  if (wfState.rightTab === "config") renderWorkflowInspector();
  else renderWorkflowRunPanel();
}

function wouldCreateCycle(nodes, edges, srcId, tgtId) {
  if (srcId === tgtId) return true;
  const adj = {};
  nodes.forEach((n) => (adj[n.id] = []));
  edges.forEach((e) => adj[e.source]?.push(e.target));
  adj[srcId]?.push(tgtId);

  const visited = new Set();
  const stack = [tgtId];
  while (stack.length) {
    const curr = stack.pop();
    if (curr === srcId) return true;
    if (visited.has(curr)) continue;
    visited.add(curr);
    (adj[curr] || []).forEach((nxt) => stack.push(nxt));
  }
  return false;
}

function getTopologicalLevels(nodes, edges) {
  const depth = {};
  nodes.forEach((n) => (depth[n.id] = 0));
  for (let i = 0; i < nodes.length; i++) {
    let changed = false;
    edges.forEach((e) => {
      if ((depth[e.source] ?? 0) + 1 > (depth[e.target] ?? 0)) {
        depth[e.target] = (depth[e.source] ?? 0) + 1;
        changed = true;
      }
    });
    if (!changed) break;
  }
  return depth;
}

// ── Visual Canvas & SVG Bezier Wires ──
function renderWorkflowCanvas() {
  const wf = wfState.currentWorkflow;
  const nodesLayer = document.getElementById("wf-nodes-layer");
  const svgLayer = document.getElementById("wf-svg-layer");
  if (!nodesLayer || !svgLayer) return;

  if (!wf) {
    nodesLayer.innerHTML = `<div class="p-8 text-xs" style="color: var(--text-muted);">No workflow loaded. Click + New Flow to start.</div>`;
    svgLayer.innerHTML = "";
    return;
  }

  const nodes = wf.graph.nodes || [];
  const edges = wf.graph.edges || [];
  const runOutputs = wfState.currentRun?.node_outputs || {};

  const maxX = Math.max(1000, ...nodes.map((n) => (n.x || 0) + 280));
  const maxY = Math.max(500, ...nodes.map((n) => (n.y || 0) + 160));
  const stage = document.getElementById("wf-stage");
  if (stage) {
    stage.style.width = `${maxX}px`;
    stage.style.height = `${maxY}px`;
  }

  nodesLayer.innerHTML = nodes
    .map((n) => {
      const meta = NODE_TYPE_META[n.type] || NODE_TYPE_META.tool;
      const isSelected = n.id === wfState.selectedNodeId;
      const rec = runOutputs[n.id];
      const liveStatus = rec?.status || (wfState.currentRun?.status === "running" ? "queued" : "");
      const statusCls = liveStatus ? `status-${liveStatus}` : "";

      let subText = n.type;
      if (n.type === "agent") {
        const ag = (agentState.agents || []).find((a) => a.id === n.config?.agent_id);
        subText = ag ? ag.name : n.config?.agent_id || "Select Agent";
      } else if (n.type === "tool") {
        subText = n.config?.tool_name || "Select Tool";
      } else if (n.type === "condition") {
        subText = `${n.config?.condition_type || "contains"} "${n.config?.condition_value || ""}"`;
      } else if (n.type === "trigger") {
        const cnt = (n.config?.fields || []).length;
        subText = `${cnt} input field${cnt === 1 ? "" : "s"}`;
      }

      const statusBadge = liveStatus
        ? `<span class="ws-badge font-mono text-[9px]">${esc(liveStatus)}</span>`
        : `<span class="text-[9px] font-mono opacity-60">${esc(n.id)}</span>`;

      const outPortsHtml =
        n.type === "condition"
          ? `<div title="TRUE branch" onclick="handlePortClick(event, '${esc(n.id)}', 'out', 'true')" class="wf-port ${wfState.pendingWire?.sourceId === n.id && wfState.pendingWire?.sourcePort === "true" ? "connecting" : ""}" style="right:-7px; top:28%; border-color: var(--accent);"></div>
             <div title="FALSE branch" onclick="handlePortClick(event, '${esc(n.id)}', 'out', 'false')" class="wf-port ${wfState.pendingWire?.sourceId === n.id && wfState.pendingWire?.sourcePort === "false" ? "connecting" : ""}" style="right:-7px; top:68%; border-color: var(--danger);"></div>`
          : n.type !== "output"
          ? `<div title="Connect output -> input" onclick="handlePortClick(event, '${esc(n.id)}', 'out', 'out')" class="wf-port ${wfState.pendingWire?.sourceId === n.id ? "connecting" : ""}" style="right:-7px; top:50%; transform:translateY(-50%);"></div>`
          : "";

      const inPortHtml =
        n.type !== "trigger"
          ? `<div title="Input port" onclick="handlePortClick(event, '${esc(n.id)}', 'in', 'in')" class="wf-port" style="left:-7px; top:50%; transform:translateY(-50%);"></div>`
          : "";

      return `
        <div
          id="wf-node-${esc(n.id)}"
          data-node-id="${esc(n.id)}"
          onpointerdown="startNodeDrag(event, '${esc(n.id)}')"
          onclick="selectWorkflowNode('${esc(n.id)}')"
          class="wf-node ${isSelected ? "selected" : ""} ${statusCls} p-3"
          style="left:${n.x || 40}px; top:${n.y || 40}px;"
        >
          ${inPortHtml}
          ${outPortsHtml}
          <div class="flex items-center justify-between gap-2 mb-1.5">
            <div class="flex items-center gap-2 min-w-0">
              <div class="w-7 h-7 rounded-lg ws-icon-box flex items-center justify-center text-xs shrink-0">
                <i class="${meta.icon}"></i>
              </div>
              <span class="text-xs font-bold truncate" style="color: var(--text-primary);">${esc(n.label || meta.label)}</span>
            </div>
            ${statusBadge}
          </div>
          <div class="text-[10px] truncate font-mono" style="color: var(--text-secondary);">${esc(subText)}</div>
        </div>`;
    })
    .join("");

  drawSvgWires();
}

function drawSvgWires() {
  const svgLayer = document.getElementById("wf-svg-layer");
  const wf = wfState.currentWorkflow;
  if (!svgLayer || !wf) return;

  const nodesById = {};
  (wf.graph.nodes || []).forEach((n) => (nodesById[n.id] = n));
  const isRunning = wfState.currentRun?.status === "running";

  svgLayer.innerHTML = (wf.graph.edges || [])
    .map((e) => {
      const src = nodesById[e.source];
      const tgt = nodesById[e.target];
      if (!src || !tgt) return "";

      const x1 = (src.x || 0) + 215;
      let y1 = (src.y || 0) + 38;
      if (src.type === "condition") {
        y1 = e.source_port === "false" ? (src.y || 0) + 52 : (src.y || 0) + 22;
      }
      const x2 = tgt.x || 0;
      const y2 = (tgt.y || 0) + 38;
      const dx = Math.max(55, Math.abs(x2 - x1) * 0.45);
      const d = `M ${x1} ${y1} C ${x1 + dx} ${y1}, ${x2 - dx} ${y2}, ${x2} ${y2}`;

      let stroke = "var(--accent)";
      let labelHtml = "";
      if (e.source_port === "true") {
        labelHtml = `<text x="${(x1 + x2) / 2}" y="${(y1 + y2) / 2 - 6}" fill="var(--accent)" font-size="10" font-weight="700" text-anchor="middle">TRUE</text>`;
      } else if (e.source_port === "false") {
        stroke = "var(--danger)";
        labelHtml = `<text x="${(x1 + x2) / 2}" y="${(y1 + y2) / 2 - 6}" fill="var(--danger)" font-size="10" font-weight="700" text-anchor="middle">FALSE</text>`;
      }

      return `
        <g onclick="removeWorkflowEdge('${esc(e.id)}')">
          <path d="${d}" stroke="${stroke}" class="wf-wire ${isRunning ? "animated" : ""}">
            <title>Click to disconnect ${esc(e.source)} -> ${esc(e.target)}</title>
          </path>
          ${labelHtml}
        </g>`;
    })
    .join("");
}

function startNodeDrag(ev, nodeId) {
  if (ev.target.classList.contains("wf-port")) return;
  const node = wfState.currentWorkflow?.graph?.nodes?.find((n) => n.id === nodeId);
  if (!node) return;

  const startX = ev.clientX;
  const startY = ev.clientY;
  const origX = node.x || 0;
  const origY = node.y || 0;
  const el = document.getElementById(`wf-node-${nodeId}`);

  function onMove(moveEv) {
    const dx = (moveEv.clientX - startX) / wfState.zoom;
    const dy = (moveEv.clientY - startY) / wfState.zoom;
    node.x = Math.max(10, Math.round(origX + dx));
    node.y = Math.max(10, Math.round(origY + dy));
    if (el) {
      el.style.left = `${node.x}px`;
      el.style.top = `${node.y}px`;
    }
    drawSvgWires();
  }

  function onUp() {
    window.removeEventListener("pointermove", onMove);
    window.removeEventListener("pointerup", onUp);
    setSaveStatus("Unsaved changes");
  }

  window.addEventListener("pointermove", onMove);
  window.addEventListener("pointerup", onUp);
}

function handlePortClick(ev, nodeId, direction, portName) {
  ev.stopPropagation();
  const wf = wfState.currentWorkflow;
  if (!wf) return;

  if (direction === "out") {
    if (wfState.pendingWire && wfState.pendingWire.sourceId === nodeId && wfState.pendingWire.sourcePort === portName) {
      wfState.pendingWire = null;
    } else {
      wfState.pendingWire = { sourceId: nodeId, sourcePort: portName };
      setSaveStatus(`Click target input port to connect from ${nodeId}...`);
    }
    renderWorkflowCanvas();
    return;
  }

  if (direction === "in" && wfState.pendingWire) {
    const { sourceId, sourcePort } = wfState.pendingWire;
    wfState.pendingWire = null;
    const nodes = wf.graph.nodes || [];
    const edges = wf.graph.edges || [];
    if (edges.some((e) => e.source === sourceId && e.target === nodeId && (e.source_port || "out") === sourcePort)) {
      renderWorkflowCanvas();
      return;
    }
    if (wouldCreateCycle(nodes, edges, sourceId, nodeId)) {
      setSaveStatus("Blocked: creates cycle.", true);
      renderWorkflowCanvas();
      return;
    }

    edges.push({ id: `e-${Date.now().toString(36)}`, source: sourceId, target: nodeId, source_port: sourcePort });
    setSaveStatus("Connected! Click Save.");
    renderAllWorkflowViews();
  }
}

function removeWorkflowEdge(edgeId) {
  if (!wfState.currentWorkflow) return;
  wfState.currentWorkflow.graph.edges = (wfState.currentWorkflow.graph.edges || []).filter((e) => e.id !== edgeId);
  setSaveStatus("Wire removed — click Save");
  renderAllWorkflowViews();
}

// ── Synchronized Step View (Side-by-Side Column) ──
function renderWorkflowSteps() {
  const container = document.getElementById("wf-steps-wrap");
  const wf = wfState.currentWorkflow;
  if (!container) return;

  if (!wf || !(wf.graph.nodes || []).length) {
    container.innerHTML = `<p class="text-xs text-center py-6" style="color: var(--text-muted);">No steps yet. Add nodes from the toolbar.</p>`;
    return;
  }

  const nodes = wf.graph.nodes || [];
  const edges = wf.graph.edges || [];
  const depthMap = getTopologicalLevels(nodes, edges);
  const runOutputs = wfState.currentRun?.node_outputs || {};
  const ordered = [...nodes].sort((a, b) => (depthMap[a.id] ?? 0) - (depthMap[b.id] ?? 0));

  container.innerHTML = `
    <div class="flex items-center justify-between text-[11px] font-bold pb-1.5 border-b" style="color: var(--text-primary); border-color: var(--md-outline);">
      <span><i class="fa-solid fa-list-ol mr-1.5" style="color: var(--accent);"></i>Flow Steps (${ordered.length})</span>
      <span class="text-[10px] font-normal" style="color: var(--text-muted);">Synced</span>
    </div>
    ${ordered
      .map((n) => {
        const meta = NODE_TYPE_META[n.type] || NODE_TYPE_META.tool;
        const incoming = edges.filter((e) => e.target === n.id);
        const rec = runOutputs[n.id];
        const isSel = n.id === wfState.selectedNodeId;
        return `
          <div onclick="selectWorkflowNode('${esc(n.id)}')" class="m3-card ws-tool-card ${isSel ? "selected" : ""} p-2.5 space-y-1 text-xs">
            <div class="flex items-center justify-between gap-2">
              <span class="ws-badge font-mono text-[9px]">Step ${(depthMap[n.id] ?? 0) + 1}</span>
              ${rec?.status ? `<span class="ws-badge font-mono text-[9px]">${esc(rec.status)} ${rec.duration_ms !== undefined ? `${rec.duration_ms}ms` : ""}</span>` : `<span class="text-[10px] font-mono" style="color: var(--text-muted);">${esc(n.id)}</span>`}
            </div>
            <div class="flex items-center gap-2">
              <div class="w-6 h-6 rounded-lg ws-icon-box flex items-center justify-center text-[10px] shrink-0"><i class="${meta.icon}"></i></div>
              <span class="font-bold truncate" style="color: var(--text-primary);">${esc(n.label || meta.label)}</span>
            </div>
            <div class="text-[10px] truncate" style="color: var(--text-secondary);">
              ${incoming.length ? `From: ${incoming.map((e) => `${esc(e.source)}${e.source_port && e.source_port !== "out" ? `[${esc(e.source_port)}]` : ""}`).join(", ")}` : "Entry"}
            </div>
          </div>`;
      })
      .join("")}`;
}

function selectWorkflowNode(nodeId) {
  wfState.selectedNodeId = nodeId;
  renderWorkflowCanvas();
  renderWorkflowSteps();
  if (wfState.rightTab === "config") renderWorkflowInspector();
}

function addWorkflowNode(nodeType) {
  const wf = wfState.currentWorkflow;
  if (!wf) return;
  const nodes = wf.graph.nodes || [];
  const nextIdx = nodes.length + 1;
  let newId = `n${nextIdx}`;
  while (nodes.some((n) => n.id === newId)) newId = `n${Date.now().toString(36).slice(-4)}`;

  const meta = NODE_TYPE_META[nodeType] || NODE_TYPE_META.tool;
  const defaultConfigs = {
    trigger: { fields: [{ key: "input", label: "Task Input", default: "" }] },
    agent: { agent_id: agentState.agents[0]?.id || "", prompt: "{{prev.output}}" },
    tool: { tool_name: getAllFlatTools()[0]?.name || "", arguments: {} },
    condition: { condition_type: "contains", condition_value: "rain" },
    hitl: { description: "Approve continuing workflow?", message: "{{prev.output}}" },
    output: { template: "{{prev.output}}" },
  };

  const maxX = nodes.length ? Math.max(...nodes.map((n) => n.x || 40)) : 0;
  nodes.push({
    id: newId,
    type: nodeType,
    label: `${meta.label} ${nextIdx}`,
    x: Math.min(820, maxX + 120),
    y: 120 + ((nodes.length % 3) * 70),
    config: defaultConfigs[nodeType] || {},
  });
  wfState.selectedNodeId = newId;
  setSaveStatus(`Added ${meta.label} (${newId})`);
  renderAllWorkflowViews();
  setWorkflowRightTab("config");
}

function deleteSelectedNode() {
  const wf = wfState.currentWorkflow;
  const nid = wfState.selectedNodeId;
  if (!wf || !nid) return;
  wf.graph.nodes = (wf.graph.nodes || []).filter((n) => n.id !== nid);
  wf.graph.edges = (wf.graph.edges || []).filter((e) => e.source !== nid && e.target !== nid);
  wfState.selectedNodeId = wf.graph.nodes[0]?.id || null;
  setSaveStatus(`Removed ${nid}`);
  renderAllWorkflowViews();
}

function autoLayoutWorkflow() {
  const wf = wfState.currentWorkflow;
  if (!wf) return;
  const nodes = wf.graph.nodes || [];
  const edges = wf.graph.edges || [];
  const depths = getTopologicalLevels(nodes, edges);

  const buckets = {};
  nodes.forEach((n) => {
    const d = depths[n.id] ?? 0;
    buckets[d] = buckets[d] || [];
    buckets[d].push(n);
  });

  Object.entries(buckets).forEach(([colStr, list]) => {
    const col = Number(colStr);
    const totalH = list.length * 130;
    const startY = Math.max(30, 220 - totalH / 2);
    list.forEach((n, idx) => {
      n.x = 40 + col * 260;
      n.y = Math.round(startY + idx * 140);
    });
  });

  setSaveStatus("Aligned");
  renderAllWorkflowViews();
}

// ── Node Inspector ──
function renderWorkflowInspector() {
  const panel = document.getElementById("wf-node-inspector");
  const wf = wfState.currentWorkflow;
  if (!panel) return;
  if (!wf) {
    panel.innerHTML = `<p class="text-xs" style="color: var(--text-muted);">Create or select a workflow first.</p>`;
    return;
  }

  const node = (wf.graph.nodes || []).find((n) => n.id === wfState.selectedNodeId);
  if (!node) {
    panel.innerHTML = `<p class="text-xs text-center py-6" style="color: var(--text-muted);">Click any node to configure.</p>`;
    return;
  }

  const meta = NODE_TYPE_META[node.type] || NODE_TYPE_META.tool;
  const cfg = node.config || (node.config = {});
  const upstreamVars = [
    "{{trigger.input}}",
    ...(wf.graph.nodes || []).filter((n) => n.id !== node.id && n.type !== "output").map((n) => `{{nodes.${n.id}.output}}`),
    "{{prev.output}}",
  ];

  let specificHtml = "";
  if (node.type === "agent") {
    const agentOpts = (agentState.agents || []).map((a) => `<option value="${esc(a.id)}" ${cfg.agent_id === a.id ? "selected" : ""}>${esc(a.name)}</option>`).join("");
    specificHtml = `
      <div><label class="ws-label">Assigned Agent</label><select onchange="updateNodeConfig('agent_id', this.value)" class="ws-input w-full px-3 py-2 text-xs">${agentOpts}</select></div>
      <div>
        <label class="ws-label">Prompt Template</label>
        <textarea id="wf-node-prompt-ta" oninput="updateNodeConfig('prompt', this.value)" rows="4" class="ws-input w-full p-2.5 text-xs font-mono">${esc(cfg.prompt || "")}</textarea>
        <div class="flex flex-wrap gap-1 mt-1.5">${upstreamVars.map((v) => `<button type="button" onclick="insertNodeVar('${esc(v)}')" class="ws-badge font-mono cursor-pointer">${esc(v)}</button>`).join("")}</div>
      </div>`;
  } else if (node.type === "tool") {
    const tools = typeof getAllFlatTools === "function" ? getAllFlatTools() : [];
    const toolOpts = tools.map((t) => `<option value="${esc(t.name)}" ${cfg.tool_name === t.name ? "selected" : ""}>${esc(t.name)}</option>`).join("");
    specificHtml = `
      <div><label class="ws-label">Assigned Tool</label><select onchange="updateNodeConfig('tool_name', this.value)" class="ws-input w-full px-3 py-2 text-xs font-mono">${toolOpts}</select></div>
      <div><label class="ws-label">Arguments JSON</label><textarea oninput="updateNodeJsonConfig('arguments', this.value)" rows="4" class="ws-input w-full p-2.5 text-xs font-mono">${esc(JSON.stringify(cfg.arguments || {}, null, 2))}</textarea></div>`;
  } else if (node.type === "condition") {
    specificHtml = `
      <div><label class="ws-label">Condition Rule</label>
        <select onchange="updateNodeConfig('condition_type', this.value)" class="ws-input w-full px-3 py-2 text-xs">
          <option value="contains" ${cfg.condition_type === "contains" ? "selected" : ""}>Output Contains Text</option>
          <option value="not_contains" ${cfg.condition_type === "not_contains" ? "selected" : ""}>Output Does Not Contain</option>
          <option value="regex" ${cfg.condition_type === "regex" ? "selected" : ""}>Regex Match</option>
          <option value="status_equals" ${cfg.condition_type === "status_equals" ? "selected" : ""}>Status Equals</option>
          <option value="always_true" ${cfg.condition_type === "always_true" ? "selected" : ""}>Always True</option>
        </select>
      </div>
      <div><label class="ws-label">Value</label><input oninput="updateNodeConfig('condition_value', this.value)" value="${esc(cfg.condition_value || "")}" class="ws-input w-full px-3 py-2 text-xs font-mono" /></div>`;
  } else if (node.type === "hitl") {
    specificHtml = `
      <div><label class="ws-label">Approval Description</label><input oninput="updateNodeConfig('description', this.value)" value="${esc(cfg.description || "")}" class="ws-input w-full px-3 py-2 text-xs" /></div>
      <div><label class="ws-label">Preview Content Template</label><textarea oninput="updateNodeConfig('message', this.value)" rows="3" class="ws-input w-full p-2.5 text-xs font-mono">${esc(cfg.message || "{{prev.output}}")}</textarea></div>`;
  } else if (node.type === "output") {
    specificHtml = `
      <div>
        <label class="ws-label">Final Markdown Template</label>
        <textarea id="wf-node-prompt-ta" oninput="updateNodeConfig('template', this.value)" rows="5" class="ws-input w-full p-2.5 text-xs font-mono">${esc(cfg.template || "{{prev.output}}")}</textarea>
        <div class="flex flex-wrap gap-1 mt-1.5">${upstreamVars.map((v) => `<button type="button" onclick="insertNodeVar('${esc(v)}')" class="ws-badge font-mono cursor-pointer">${esc(v)}</button>`).join("")}</div>
      </div>`;
  } else if (node.type === "trigger") {
    const fields = cfg.fields || [];
    specificHtml = `
      <div>
        <div class="flex items-center justify-between mb-1.5"><label class="ws-label mb-0">Trigger Fields</label><button type="button" onclick="addTriggerField()" class="text-[11px] font-semibold" style="color: var(--accent);">+ Add Field</button></div>
        <div class="space-y-2">
          ${fields
            .map(
              (f, idx) => `
            <div class="grid grid-cols-12 gap-1.5 items-center">
              <input value="${esc(f.key)}" oninput="updateTriggerField(${idx}, 'key', this.value)" placeholder="key" class="col-span-4 ws-input px-2 py-1 text-[11px] font-mono" />
              <input value="${esc(f.label)}" oninput="updateTriggerField(${idx}, 'label', this.value)" placeholder="Label" class="col-span-4 ws-input px-2 py-1 text-[11px]" />
              <input value="${esc(f.default || "")}" oninput="updateTriggerField(${idx}, 'default', this.value)" placeholder="Default" class="col-span-3 ws-input px-2 py-1 text-[11px]" />
              <button type="button" onclick="removeTriggerField(${idx})" class="col-span-1 text-xs" style="color: var(--danger);"><i class="fa-solid fa-xmark"></i></button>
            </div>`
            )
            .join("")}
        </div>
      </div>`;
  }

  panel.innerHTML = `
    <div class="flex items-center justify-between pb-2 border-b" style="border-color: var(--md-outline);">
      <div class="flex items-center gap-2">
        <div class="w-8 h-8 rounded-xl ws-icon-box flex items-center justify-center text-xs"><i class="${meta.icon}"></i></div>
        <div>
          <div class="text-xs font-bold" style="color: var(--text-primary);">${esc(meta.label)} Node</div>
          <div class="text-[10px] font-mono" style="color: var(--text-muted);">id: ${esc(node.id)}</div>
        </div>
      </div>
      <button type="button" onclick="deleteSelectedNode()" class="ws-badge ws-badge-danger cursor-pointer"><i class="fa-solid fa-trash mr-1"></i>Remove</button>
    </div>

    <div><label class="ws-label">Node Label</label><input value="${esc(node.label || "")}" oninput="updateSelectedNodeLabel(this.value)" class="ws-input w-full px-3 py-2 text-xs" /></div>
    ${specificHtml}

    <div class="pt-3 border-t space-y-2" style="border-color: var(--md-outline);">
      <label class="ws-label mb-0">Flow Connections</label>
      <div class="flex flex-wrap gap-1.5">
        ${(wf.graph.edges || [])
          .filter((e) => e.source === node.id)
          .map(
            (e) => `<span class="ws-badge font-mono">
              ${e.source_port && e.source_port !== "out" ? `<b>${esc(e.source_port)}</b>→` : "→"} ${esc(e.target)}
              <button type="button" onclick="removeWorkflowEdge('${esc(e.id)}')" style="color: var(--danger);"><i class="fa-solid fa-xmark"></i></button>
            </span>`
          )
          .join("") || `<span class="text-[10px]" style="color: var(--text-muted);">No outgoing links.</span>`}
      </div>
      ${
        node.type !== "output"
          ? `<div class="flex items-center gap-1.5">
              ${node.type === "condition" ? `<select id="wf-edge-port-sel" class="ws-input px-2 py-1.5 text-[11px] font-mono"><option value="true">TRUE</option><option value="false">FALSE</option></select>` : ""}
              <select id="wf-edge-tgt-sel" class="ws-input flex-1 px-2.5 py-1.5 text-[11px] font-mono">
                <option value="">Connect to node...</option>
                ${(wf.graph.nodes || []).filter((c) => c.id !== node.id && c.type !== "trigger").map((c) => `<option value="${esc(c.id)}">${esc(c.label || c.id)} (${esc(c.id)})</option>`).join("")}
              </select>
              <button type="button" onclick="connectNodeFromInspector('${esc(node.id)}')" class="m3-chip py-1 px-3 text-[11px] font-semibold">Link</button>
            </div>`
          : ""
      }
    </div>
  `;
}

function connectNodeFromInspector(sourceId) {
  const wf = wfState.currentWorkflow;
  const tgtId = document.getElementById("wf-edge-tgt-sel")?.value;
  if (!wf || !tgtId) return;
  const portEl = document.getElementById("wf-edge-port-sel");
  const sourcePort = portEl ? portEl.value : "out";

  const nodes = wf.graph.nodes || [];
  const edges = wf.graph.edges || [];
  if (edges.some((e) => e.source === sourceId && e.target === tgtId && (e.source_port || "out") === sourcePort)) return;
  if (wouldCreateCycle(nodes, edges, sourceId, tgtId)) {
    setSaveStatus("Blocked: creates cycle.", true);
    return;
  }
  edges.push({ id: `e-${Date.now().toString(36)}`, source: sourceId, target: tgtId, source_port: sourcePort });
  setSaveStatus(`Linked ${sourceId} -> ${tgtId}`);
  renderAllWorkflowViews();
}

function updateSelectedNodeLabel(val) {
  const node = wfState.currentWorkflow?.graph?.nodes?.find((n) => n.id === wfState.selectedNodeId);
  if (!node) return;
  node.label = val;
  setSaveStatus("Unsaved changes");
  renderWorkflowCanvas();
  renderWorkflowSteps();
}

function updateNodeConfig(key, val) {
  const node = wfState.currentWorkflow?.graph?.nodes?.find((n) => n.id === wfState.selectedNodeId);
  if (!node) return;
  node.config = node.config || {};
  node.config[key] = val;
  setSaveStatus("Unsaved changes");
  renderWorkflowCanvas();
}

function updateNodeJsonConfig(key, raw) {
  try {
    const parsed = JSON.parse(raw || "{}");
    updateNodeConfig(key, parsed);
    setSaveStatus("Unsaved changes");
  } catch (err) {
    setSaveStatus(`Invalid JSON: ${err.message}`, true);
  }
}

function insertNodeVar(token) {
  const ta = document.getElementById("wf-node-prompt-ta");
  if (!ta) return;
  const start = ta.selectionStart ?? ta.value.length;
  const end = ta.selectionEnd ?? ta.value.length;
  ta.value = ta.value.slice(0, start) + token + ta.value.slice(end);
  ta.dispatchEvent(new Event("input"));
  ta.focus();
}

function addTriggerField() {
  const node = wfState.currentWorkflow?.graph?.nodes?.find((n) => n.id === wfState.selectedNodeId);
  if (!node) return;
  node.config = node.config || {};
  node.config.fields = node.config.fields || [];
  node.config.fields.push({ key: `var${node.config.fields.length + 1}`, label: "Field", default: "" });
  renderWorkflowInspector();
}

function updateTriggerField(idx, prop, val) {
  const node = wfState.currentWorkflow?.graph?.nodes?.find((n) => n.id === wfState.selectedNodeId);
  if (!node?.config?.fields?.[idx]) return;
  node.config.fields[idx][prop] = val;
  setSaveStatus("Unsaved changes");
}

function removeTriggerField(idx) {
  const node = wfState.currentWorkflow?.graph?.nodes?.find((n) => n.id === wfState.selectedNodeId);
  if (!node?.config?.fields) return;
  node.config.fields.splice(idx, 1);
  renderWorkflowInspector();
}

async function createBlankWorkflow() {
  const count = wfState.workflows.length + 1;
  const payload = {
    name: `Custom Flow ${count}`,
    description: "Multi-agent automation workflow",
    graph: {
      nodes: [
        { id: "n1", type: "trigger", label: "Input", x: 40, y: 140, config: { fields: [{ key: "input", label: "Task Prompt", default: "What is the weather in Pune?" }] } },
        { id: "n2", type: "agent", label: "Specialist Agent", x: 310, y: 140, config: { agent_id: agentState.agents[0]?.id || "agent-weather-analyst", prompt: "{{trigger.input}}" } },
        { id: "n3", type: "output", label: "Result", x: 590, y: 140, config: { template: "{{nodes.n2.output}}" } },
      ],
      edges: [
        { id: "e1", source: "n1", target: "n2", source_port: "out" },
        { id: "e2", source: "n2", target: "n3", source_port: "out" },
      ],
    },
  };
  const res = await fetch("/api/workstation/workflows", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(payload) });
  const data = await res.json();
  if (res.ok && data.workflow) {
    wfState.currentWorkflow = data.workflow;
    wfState.selectedNodeId = data.workflow.graph.nodes[0].id;
    await loadWorkflows();
    switchWorkstationTab("workflows");
    setSaveStatus("Created");
  } else {
    setSaveStatus(data.detail || "Failed to create workflow", true);
  }
}

async function saveCurrentWorkflow() {
  const wf = wfState.currentWorkflow;
  if (!wf) return false;
  updateCurrentWorkflowMeta();
  const res = await fetch(`/api/workstation/workflows/${encodeURIComponent(wf.id)}`, {
    method: "PUT",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ name: wf.name, description: wf.description || "", graph: wf.graph, trigger_config: wf.trigger_config || { mode: "manual" } }),
  });
  const data = await res.json();
  if (!res.ok) {
    setSaveStatus(data.detail || "Save failed", true);
    return false;
  }
  wfState.currentWorkflow = JSON.parse(JSON.stringify(data.workflow));
  await loadWorkflows();
  setSaveStatus("Saved");
  return true;
}

async function deleteCurrentWorkflow() {
  const wf = wfState.currentWorkflow;
  if (!wf) return;
  await fetch(`/api/workstation/workflows/${encodeURIComponent(wf.id)}`, { method: "DELETE" });
  wfState.currentWorkflow = null;
  await loadWorkflows();
}

function closeEventStream() {
  if (wfState.eventSource) {
    wfState.eventSource.close();
    wfState.eventSource = null;
  }
}

function renderWorkflowRunPanel() {
  const panel = document.getElementById("wf-run-panel");
  const wf = wfState.currentWorkflow;
  if (!panel) return;
  if (!wf) {
    panel.innerHTML = `<p class="text-xs" style="color: var(--text-muted);">Select a workflow to run.</p>`;
    return;
  }

  const triggerNode = (wf.graph.nodes || []).find((n) => n.type === "trigger");
  const fields = triggerNode?.config?.fields || [{ key: "input", label: "Workflow Input", default: "" }];
  const run = wfState.currentRun;

  let runStatusHtml = "";
  if (run) {
    const badgeCls =
      run.status === "completed" ? "ws-badge-accent" : run.status === "hitl_pending" ? "ws-badge-warn" : run.status === "failed" ? "ws-badge-danger" : "";

    const hitlBanner =
      run.status === "hitl_pending" && run.pending_hitl
        ? `<div class="p-3 rounded-xl border space-y-2 text-xs" style="background: var(--warn-soft); border-color: var(--warn);">
            <div class="font-bold" style="color: var(--text-primary);"><i class="fa-solid fa-triangle-exclamation mr-1"></i> Workflow Paused: HITL</div>
            <div class="text-[11px]" style="color: var(--text-secondary);">${esc(run.pending_hitl.description)}</div>
            <div class="flex gap-2 justify-end pt-1">
              <button type="button" onclick="resumeWorkflowRun(false)" class="m3-chip py-1 px-3 text-[11px]">Cancel</button>
              <button type="button" onclick="resumeWorkflowRun(true)" class="ws-btn-danger px-4 py-1 text-[11px]">Approve & Resume</button>
            </div>
          </div>`
        : "";

    const outNodes = (wf.graph.nodes || []).filter((n) => n.type === "output");
    let finalOutputText = "";
    const outputsMap = run.node_outputs || {};
    if (outNodes.length && outputsMap[outNodes[0].id]?.output) {
      finalOutputText = outputsMap[outNodes[0].id].output;
    } else {
      const completedRecs = Object.values(outputsMap).filter((r) => r.status === "completed" && r.output);
      if (completedRecs.length) finalOutputText = completedRecs[completedRecs.length - 1].output;
    }

    const parsedOut = finalOutputText && typeof marked !== "undefined" ? marked.parse(finalOutputText) : esc(finalOutputText);
    const cleanOut = typeof DOMPurify !== "undefined" ? DOMPurify.sanitize(parsedOut, { ADD_ATTR: ["target", "rel"] }) : parsedOut;

    const traceCards = Object.entries(outputsMap)
      .map(([nid, rec]) => `<div class="p-2.5 rounded-xl border text-[11px]" style="border-color: var(--md-outline); background: var(--code-bg);">
          <div class="flex justify-between font-mono font-semibold mb-1" style="color: var(--text-primary);">
            <span>${esc(nid)}</span>
            <span style="color: var(--text-secondary);">${esc(rec.status)} (${rec.duration_ms ?? 0}ms)</span>
          </div>
          ${rec.output ? `<div class="text-[10px] line-clamp-3" style="color: var(--text-secondary);">${esc(rec.output)}</div>` : ""}
        </div>`)
      .join("");

    runStatusHtml = `
      <div class="pt-3 border-t space-y-3" style="border-color: var(--md-outline);">
        <div class="flex items-center justify-between text-xs">
          <span class="ws-badge ${badgeCls} uppercase">${esc(run.status)}</span>
          <span class="text-[10px] font-mono" style="color: var(--text-muted);">${esc(run.id)}</span>
        </div>
        ${run.error_message ? `<div class="text-xs p-2.5 rounded-xl ws-badge-danger">${esc(run.error_message)}</div>` : ""}
        ${hitlBanner}
        ${finalOutputText ? `<div class="p-3.5 rounded-xl border prose-content text-xs" style="border-color: var(--md-outline); background: var(--md-surface-container);">${cleanOut}</div>` : ""}
        <div class="space-y-1.5">
          <div class="text-[10px] font-semibold uppercase" style="color: var(--text-muted);">Execution Timeline</div>
          ${traceCards}
        </div>
      </div>`;
  }

  panel.innerHTML = `
    <div class="space-y-3">
      <div class="text-xs font-bold" style="color: var(--text-primary);"><i class="fa-solid fa-play mr-1.5" style="color: var(--accent);"></i>Trigger Parameters</div>
      <div class="space-y-2">
        ${fields
          .map(
            (f) => `
          <div>
            <label class="ws-label">${esc(f.label || f.key)} <span class="font-mono text-[10px] opacity-60">({{trigger.${esc(f.key)}}})</span></label>
            <input data-wf-input="${esc(f.key)}" value="${esc(f.default || "")}" class="ws-input w-full px-3 py-2 text-xs" />
          </div>`
          )
          .join("")}
      </div>
      <div class="flex gap-2">
        <button type="button" onclick="executeCurrentWorkflowLive()" class="ws-btn-primary flex-1 py-2 text-xs flex items-center justify-center gap-2">
          <i class="fa-solid fa-play"></i> Start Flow
        </button>
        <button type="button" onclick="triggerWorkflowInChat()" class="m3-chip py-2 px-3 text-xs font-semibold" title="Launch in Chat">
          <i class="fa-solid fa-comments"></i> Chat
        </button>
      </div>
      ${runStatusHtml}
    </div>`;
}

function triggerWorkflowInChat() {
  if (!wfState.currentWorkflow) return;
  const parts = [`/workflow ${wfState.currentWorkflow.id}`];
  document.querySelectorAll("[data-wf-input]").forEach((el) => {
    const k = el.getAttribute("data-wf-input");
    const v = el.value.trim();
    if (v) parts.push(`${k}="${v.replace(/"/g, "")}"`);
  });
  switchAppMode("chat");
  if (typeof applyQuickPrompt === "function") applyQuickPrompt(parts.join(" "));
}

async function executeCurrentWorkflowLive() {
  const inputs = {};
  document.querySelectorAll("[data-wf-input]").forEach((el) => {
    inputs[el.getAttribute("data-wf-input")] = el.value.trim();
  });

  const ok = await saveCurrentWorkflow();
  if (!ok || !wfState.currentWorkflow) return;

  closeEventStream();
  const res = await fetch(`/api/workstation/workflows/${encodeURIComponent(wfState.currentWorkflow.id)}/run`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ inputs, wait: false }),
  });
  const data = await res.json();
  if (!res.ok) {
    setSaveStatus(data.detail || "Run failed to start", true);
    return;
  }

  wfState.currentRun = data.run;
  renderAllWorkflowViews();
  attachRunStream(data.run.id);
}

function attachRunStream(runId) {
  closeEventStream();
  const es = new EventSource(`/api/workstation/workflow-runs/${encodeURIComponent(runId)}/stream`);
  wfState.eventSource = es;

  es.onmessage = (ev) => {
    try {
      const payload = JSON.parse(ev.data);
      if (payload.run) {
        wfState.currentRun = payload.run;
      } else if (payload.type === "node_started" && wfState.currentRun) {
        wfState.currentRun.node_outputs[payload.node_id] = { status: "running", output: "" };
      } else if ((payload.type === "node_completed" || payload.type === "node_skipped" || payload.type === "node_failed") && wfState.currentRun) {
        wfState.currentRun.node_outputs[payload.node_id] = payload.result || { status: "skipped", output: "" };
      }
      renderWorkflowCanvas();
      renderWorkflowSteps();
      if (wfState.rightTab === "run") renderWorkflowRunPanel();

      if (["run_completed", "run_failed", "run_canceled", "hitl_paused"].includes(payload.type)) closeEventStream();
    } catch (_) {}
  };

  es.onerror = () => closeEventStream();
}

async function resumeWorkflowRun(approved) {
  const run = wfState.currentRun;
  if (!run) return;
  const res = await fetch(`/api/workstation/workflow-runs/${encodeURIComponent(run.id)}/resume`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ approved, wait: false }),
  });
  const data = await res.json();
  if (res.ok && data.run) {
    wfState.currentRun = data.run;
    renderAllWorkflowViews();
    if (data.run.status === "running") attachRunStream(data.run.id);
  }
}
