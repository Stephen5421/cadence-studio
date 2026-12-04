/* ==========================================================================
   Google MCP Suite — Client Controller & Rich Tool Card Renderer
   ========================================================================== */

let sessionId = localStorage.getItem("mcp_chat_session_id");
if (!sessionId) {
  sessionId = "session-" + Math.random().toString(36).substring(2, 10);
  localStorage.setItem("mcp_chat_session_id", sessionId);
}
let activeActionId = null;
let chatWorkflowList = [];

// ── Theme Persistence (Light: Beige/Cream/Brown, Dark: Obsidian Espresso/Sand) ──
function initAppearance() {
  const savedTheme = localStorage.getItem("mcp_theme") || "light";
  document.documentElement.setAttribute("data-theme", savedTheme);
  updateThemeButton(savedTheme);

  const collapsed = localStorage.getItem("mcp_sidebar_collapsed") === "1";
  if (collapsed) applySidebarCollapsedState(true);
}

function toggleTheme() {
  const current = document.documentElement.getAttribute("data-theme") || "light";
  const next = current === "dark" ? "light" : "dark";
  document.documentElement.setAttribute("data-theme", next);
  localStorage.setItem("mcp_theme", next);
  updateThemeButton(next);
}

function updateThemeButton(theme) {
  const icon = document.getElementById("theme-icon");
  const label = document.getElementById("theme-label");
  if (!icon || !label) return;
  if (theme === "dark") {
    icon.className = "fa-solid fa-sun";
    label.textContent = "Light";
  } else {
    icon.className = "fa-solid fa-moon";
    label.textContent = "Dark";
  }
}

function toggleSidebarCollapse() {
  const sidebar = document.getElementById("sidebar");
  if (!sidebar) return;
  const next = !sidebar.classList.contains("collapsed");
  applySidebarCollapsedState(next);
  localStorage.setItem("mcp_sidebar_collapsed", next ? "1" : "0");
}

function applySidebarCollapsedState(collapsed) {
  const sidebar = document.getElementById("sidebar");
  const icon = document.getElementById("sidebar-collapse-icon");
  if (sidebar) sidebar.classList.toggle("collapsed", collapsed);
  if (icon) icon.className = collapsed ? "fa-solid fa-angles-right text-xs" : "fa-solid fa-angles-left text-xs";
}

// ── Mobile Sidebar Drawer ──
function toggleSidebar(open) {
  const sidebar = document.getElementById("sidebar");
  const backdrop = document.getElementById("sidebar-backdrop");
  if (!sidebar || !backdrop) return;
  if (open) {
    sidebar.classList.remove("-translate-x-[115%]");
    backdrop.classList.remove("hidden");
  } else {
    sidebar.classList.add("-translate-x-[115%]");
    backdrop.classList.add("hidden");
  }
}

function selectService(el, promptText) {
  document.querySelectorAll(".nav-pill").forEach((item) => item.classList.remove("active"));
  el.classList.add("active");
  toggleSidebar(false);
  applyQuickPrompt(promptText);
}

// ── Marked + DOMPurify Configuration ──
const renderer = new marked.Renderer();
renderer.link = function (href, title, text) {
  const actualHref = typeof href === "object" && href !== null ? href.href : href;
  const actualText = typeof href === "object" && href !== null ? href.text : text;
  const actualTitle = typeof href === "object" && href !== null ? href.title : title;
  const titleAttr = actualTitle ? ` title="${actualTitle}"` : "";
  return `<a href="${actualHref}" target="_blank" rel="noopener noreferrer"${titleAttr} class="inline-flex items-center gap-1">
    ${actualText} <i class="fa-solid fa-arrow-up-right-from-square text-[9px] opacity-75"></i>
  </a>`;
};
marked.setOptions({ renderer, gfm: true, breaks: true });

// ── Helpers ──
function applyQuickPrompt(text) {
  const input = document.getElementById("user-input");
  if (!input) return;
  input.value = text;
  input.focus();
}

function clearChat() {
  const container = document.getElementById("messages-container");
  while (container.children.length > 1) {
    container.removeChild(container.lastChild);
  }
  sessionId = "session-" + Math.random().toString(36).substring(2, 10);
  localStorage.setItem("mcp_chat_session_id", sessionId);
  activeActionId = null;
  document.getElementById("hitl-banner")?.classList.add("hidden");
  document.getElementById("chat-slash-menu")?.classList.add("hidden");
}

function copyToClipboard(btn, text) {
  navigator.clipboard.writeText(text).then(() => {
    const orig = btn.innerHTML;
    btn.innerHTML = `<i class="fa-solid fa-check"></i> Copied`;
    setTimeout(() => {
      btn.innerHTML = orig;
    }, 1800);
  });
}

function getTimeStr() {
  return new Date().toLocaleTimeString("en-US", {
    hour: "2-digit",
    minute: "2-digit",
    hour12: true,
  });
}

// ── Interactive Tool Cards (Warm Monochrome Theme) ──
function renderInteractiveToolCards(toolTraces) {
  if (!toolTraces || toolTraces.length === 0) return "";
  let html = "";

  for (const t of toolTraces) {
    const tn = t.tool || "";
    const r = t.result?.data || t.result || {};

    if (tn === "youtube_search_videos" && Array.isArray(r.videos) && r.videos.length > 0) {
      html += `<div class="mt-4 pt-3 border-t" style="border-color: var(--md-outline);">
        <p class="text-[11px] font-semibold mb-2.5 flex items-center gap-1.5" style="color: var(--accent);">
          <i class="fa-brands fa-youtube"></i> Video Results (${r.videos.length})
        </p>
        <div class="grid grid-cols-1 md:grid-cols-2 lg:grid-cols-3 gap-2.5">
          ${r.videos
            .map(
              (v) => `
            <a href="${v.url}" target="_blank" rel="noopener noreferrer" class="m3-card flex items-center gap-3 p-3 no-underline">
              <img src="${v.thumbnail_url || "https://i.ytimg.com/vi/" + v.video_id + "/hqdefault.jpg"}" alt="${v.title}" class="w-20 h-14 object-cover rounded-lg shrink-0 border" style="border-color: var(--md-outline);" />
              <div class="overflow-hidden min-w-0">
                <p class="text-xs font-semibold truncate" style="color: var(--text-primary);">${v.title}</p>
                <p class="text-[11px] truncate mt-0.5" style="color: var(--text-secondary);">${v.channel_title}</p>
                <span class="text-[10px] font-semibold inline-flex items-center gap-1 mt-1" style="color: var(--accent);">
                  <i class="fa-solid fa-play text-[8px]"></i> Watch
                </span>
              </div>
            </a>`
            )
            .join("")}
        </div>
      </div>`;
    }

    if (tn.startsWith("sheets_") && (r.web_view_link || r.spreadsheet_url)) {
      const link = r.web_view_link || r.spreadsheet_url;
      html += `<div class="mt-3 pt-2">
        <a href="${link}" target="_blank" rel="noopener noreferrer" class="m3-chip font-semibold">
          <i class="fa-solid fa-table"></i> Open in Google Sheets <i class="fa-solid fa-arrow-up-right-from-square text-[9px]"></i>
        </a>
      </div>`;
    }

    if (tn.startsWith("calendar_")) {
      if (r.meet_link) {
        html += `<div class="mt-3 pt-2 flex flex-wrap gap-2">
          <a href="${r.meet_link}" target="_blank" rel="noopener noreferrer" class="ws-btn-primary px-4 py-1.5 text-xs inline-flex items-center gap-2 no-underline">
            <i class="fa-solid fa-video"></i> Join Google Meet
          </a>
          ${
            r.html_link
              ? `<a href="${r.html_link}" target="_blank" rel="noopener noreferrer" class="m3-chip font-semibold">
                  <i class="fa-solid fa-calendar"></i> View in Calendar
                </a>`
              : ""
          }
        </div>`;
      } else if (r.html_link) {
        html += `<div class="mt-3 pt-2">
          <a href="${r.html_link}" target="_blank" rel="noopener noreferrer" class="m3-chip font-semibold">
            <i class="fa-solid fa-calendar"></i> View in Calendar <i class="fa-solid fa-arrow-up-right-from-square text-[9px]"></i>
          </a>
        </div>`;
      }
    }

    if (tn.startsWith("gmail_") && r.web_link) {
      html += `<div class="mt-3 pt-2">
        <a href="${r.web_link}" target="_blank" rel="noopener noreferrer" class="m3-chip font-semibold">
          <i class="fa-solid fa-envelope"></i> Open in Gmail <i class="fa-solid fa-arrow-up-right-from-square text-[9px]"></i>
        </a>
      </div>`;
    }

    if (tn === "weather_get_current" && r.location && r.temperature_celsius !== undefined) {
      const cond = r.condition || "Clear";
      const cl = cond.toLowerCase();
      let icon = "fa-cloud-sun";
      if (cl.includes("rain") || cl.includes("drizzle")) icon = "fa-cloud-showers-heavy";
      else if (cl.includes("snow")) icon = "fa-snowflake";
      else if (cl.includes("thunder")) icon = "fa-bolt";
      else if (cl.includes("cloud") || cl.includes("overcast")) icon = "fa-cloud";
      else if (cl.includes("clear")) icon = "fa-sun";

      html += `<div class="mt-4 m3-card p-4 max-w-md">
        <div class="flex items-center justify-between text-xs font-semibold mb-3" style="color: var(--accent);">
          <span class="flex items-center gap-1.5"><i class="fa-solid fa-location-dot"></i> ${r.location}</span>
          <span class="text-[10px] font-mono" style="color: var(--text-muted);">${r.timestamp || "Live"}</span>
        </div>
        <div class="flex items-center justify-between">
          <div class="flex items-center gap-4">
            <i class="fa-solid ${icon} text-3xl" style="color: var(--accent);"></i>
            <div>
              <div class="text-2xl font-extrabold tracking-tight" style="color: var(--text-primary);">
                ${r.temperature_celsius}°<span class="text-sm font-medium" style="color: var(--text-secondary);">C</span>
              </div>
              <div class="text-xs font-medium mt-0.5" style="color: var(--text-secondary);">${cond} · Feels ${r.feels_like_celsius}°C</div>
            </div>
          </div>
          <div class="text-right text-xs space-y-1" style="color: var(--text-secondary);">
            <div>Humidity: ${r.humidity_percent}%</div>
            <div>Wind: ${r.wind_speed_kmh} km/h</div>
            <div class="text-[10px]" style="color: var(--text-muted);">${r.temperature_fahrenheit}°F</div>
          </div>
        </div>
      </div>`;
    }

    if (tn === "weather_get_forecast" && Array.isArray(r.forecast) && r.forecast.length > 0) {
      html += `<div class="mt-4 m3-card p-4 max-w-2xl">
        <div class="text-xs font-semibold mb-3 flex items-center gap-1.5" style="color: var(--accent);">
          <i class="fa-solid fa-calendar-days"></i> ${r.forecast.length}-Day Forecast for ${r.location || "Location"}
        </div>
        <div class="grid grid-cols-2 sm:grid-cols-${Math.min(r.forecast.length, 5)} gap-2 text-center text-xs">
          ${r.forecast
            .map(
              (f) => `
            <div class="p-3 rounded-xl border flex flex-col items-center gap-1" style="border-color: var(--md-outline); background: var(--md-surface);">
              <span class="text-[10px] font-mono font-semibold" style="color: var(--text-muted);">${f.date ? f.date.slice(5) : ""}</span>
              <div class="text-base font-bold" style="color: var(--text-primary);">${f.max_temp_celsius}°</div>
              <div class="text-[10px]" style="color: var(--text-secondary);">${f.min_temp_celsius}°C</div>
              <div class="text-[10px] truncate w-full" style="color: var(--accent);" title="${f.condition}">${f.condition}</div>
              ${f.precipitation_probability_percent !== undefined ? `<span class="text-[9px]" style="color: var(--text-muted);">${f.precipitation_probability_percent}% rain</span>` : ""}
            </div>`
            )
            .join("")}
        </div>
      </div>`;
    }
  }

  return html;
}

// ── Typing Indicator ──
function showTyping() {
  const container = document.getElementById("messages-container");
  const div = document.createElement("div");
  div.id = "typing-indicator";
  div.className = "max-w-6xl mx-auto flex items-start gap-3 animate-msg";
  div.innerHTML = `
    <div class="w-9 h-9 rounded-full flex items-center justify-center text-sm shrink-0 ws-icon-box">
      <i class="fa-solid fa-robot"></i>
    </div>
    <div class="bubble-bot px-5 py-4 flex items-center gap-2">
      <div class="typing-dot"></div><div class="typing-dot"></div><div class="typing-dot"></div>
    </div>`;
  container.appendChild(div);
  container.scrollTop = container.scrollHeight;
}

function hideTyping() {
  document.getElementById("typing-indicator")?.remove();
}

// ── Append Chat Bubble (Wide 16:9 Friendly) ──
function appendMessage(role, text, toolTraces = null) {
  const container = document.getElementById("messages-container");
  const isUser = role === "user";
  const row = document.createElement("div");
  row.className = `max-w-6xl mx-auto flex ${isUser ? "justify-end" : "items-start gap-3"} animate-msg`;

  if (isUser) {
    row.innerHTML = `
      <div class="flex flex-col items-end gap-1 max-w-2xl">
        <div class="bubble-user px-5 py-3 text-sm leading-relaxed font-medium">${DOMPurify.sanitize(text)}</div>
        <span class="text-[10px] font-mono px-1" style="color: var(--text-muted);">${getTimeStr()}</span>
      </div>`;
  } else {
    const isErr = text.startsWith("ERROR [OUT_OF_SCOPE]");
    const parsed = marked.parse(text);
    const clean = DOMPurify.sanitize(parsed, { ADD_ATTR: ["target", "rel"] });

    let traceHtml = "";
    if (toolTraces && toolTraces.length > 0) {
      traceHtml = `<div class="mt-4 pt-3 border-t text-xs" style="border-color: var(--md-outline);">
        <details class="cursor-pointer group">
          <summary class="font-mono text-[11px] flex items-center justify-between select-none py-1" style="color: var(--text-secondary);">
            <span class="flex items-center gap-1.5">
              <i class="fa-solid fa-gears" style="color: var(--accent);"></i> Tools (${toolTraces.length}):
              <span class="font-semibold" style="color: var(--text-primary);">${toolTraces.map((t) => t.tool).join(", ")}</span>
            </span>
            <i class="fa-solid fa-chevron-down text-[10px] transition group-open:rotate-180"></i>
          </summary>
          <div class="grid grid-cols-1 md:grid-cols-2 gap-2 mt-2.5">
            ${toolTraces
              .map(
                (t) => `
              <div class="p-3 rounded-xl border font-mono text-[11px]" style="background: var(--code-bg); border-color: var(--md-outline);">
                <div class="flex items-center justify-between font-bold mb-1" style="color: var(--accent);">
                  <span>${t.tool}</span>
                  <span class="text-[10px] font-normal" style="color: var(--text-muted);">stdio</span>
                </div>
                <pre class="text-[10px] overflow-x-auto leading-relaxed" style="color: var(--text-secondary);">${JSON.stringify(t.args, null, 2)}</pre>
              </div>`
              )
              .join("")}
          </div>
        </details>
      </div>`;
    }

    const cardsHtml = renderInteractiveToolCards(toolTraces);
    const copyAttr = text.replace(/"/g, "&quot;");

    row.innerHTML = `
      <div class="w-9 h-9 rounded-full flex items-center justify-center text-sm shrink-0 mt-0.5 ws-icon-box">
        <i class="fa-solid fa-robot"></i>
      </div>
      <div class="flex flex-col gap-1 flex-1 min-w-0 max-w-5xl">
        <div class="bubble-bot ${isErr ? "bubble-error" : ""} p-5">
          <div class="prose-content">${clean}</div>
          ${cardsHtml}
          ${traceHtml}
          <div class="mt-3 pt-2 border-t flex items-center justify-end" style="border-color: var(--md-outline);">
            <button data-content="${copyAttr}" onclick="copyToClipboard(this, this.getAttribute('data-content'))" class="text-[11px] hover:opacity-80 transition flex items-center gap-1.5 font-medium" style="color: var(--text-muted);">
              <i class="fa-regular fa-copy"></i> Copy
            </button>
          </div>
        </div>
        <span class="text-[10px] font-mono px-1" style="color: var(--text-muted);">${getTimeStr()}</span>
      </div>`;
  }

  container.appendChild(row);
  container.scrollTop = container.scrollHeight;
}

// ── Chat & HITL API Calls ──
async function sendMessage(e) {
  e.preventDefault();
  const input = document.getElementById("user-input");
  const text = input.value.trim();
  if (!text) return;

  input.value = "";
  document.getElementById("chat-slash-menu")?.classList.add("hidden");
  appendMessage("user", text);

  const btn = document.getElementById("send-btn");
  btn.disabled = true;
  btn.innerHTML = `<i class="fa-solid fa-spinner fa-spin text-sm"></i>`;
  showTyping();

  try {
    const res = await fetch("/api/chat", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ message: text, session_id: sessionId }),
    });
    const data = await res.json();
    hideTyping();
    appendMessage("bot", data.response, data.tool_traces);

    if (data.hitl_pending) {
      activeActionId = data.hitl_pending.action_id;
      document.getElementById("hitl-desc").innerText = data.hitl_pending.description;
      document.getElementById("hitl-banner").classList.remove("hidden");
    }
  } catch (err) {
    hideTyping();
    appendMessage("bot", "Network error: Failed to reach chatbot server.");
  } finally {
    btn.disabled = false;
    btn.innerHTML = `<i class="fa-solid fa-arrow-up text-sm"></i>`;
  }
}

async function respondHITL(confirmed) {
  if (!activeActionId) return;
  document.getElementById("hitl-banner").classList.add("hidden");
  try {
    const res = await fetch("/api/hitl/respond", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        action_id: activeActionId,
        confirmed,
        session_id: sessionId,
      }),
    });
    const data = await res.json();
    appendMessage("bot", data.response, data.tool_traces);
    if (data.hitl_pending) {
      activeActionId = data.hitl_pending.action_id;
      document.getElementById("hitl-desc").innerText = data.hitl_pending.description;
      document.getElementById("hitl-banner").classList.remove("hidden");
      return;
    }
  } catch (err) {
    appendMessage("bot", "Error resolving HITL action.");
  } finally {
    if (document.getElementById("hitl-banner")?.classList.contains("hidden")) {
      activeActionId = null;
    }
  }
}

// ── Workflow Quick Chips, Slash Command Menu & Session Restore ──
function _chatEsc(str) {
  return String(str ?? "")
    .replace(/&/g, "&amp;")
    .replace(/</g, "&lt;")
    .replace(/>/g, "&gt;")
    .replace(/"/g, "&quot;");
}

async function loadChatWorkflowShortcuts() {
  try {
    const res = await fetch("/api/workstation/workflows");
    const data = await res.json();
    chatWorkflowList = data.workflows || [];

    const ribbon = document.getElementById("chat-workflow-chips");
    if (ribbon) {
      ribbon.innerHTML = chatWorkflowList
        .map(
          (w) => `<button onclick="applyQuickPrompt('/workflow ${_chatEsc(w.id)} ')" class="m3-chip font-semibold"><i class="fa-solid fa-diagram-project" style="color: var(--accent);"></i> ${_chatEsc(w.name)}</button>`
        )
        .join("");
    }
  } catch (_) {}
}

function handleSlashAutocomplete(val) {
  const menu = document.getElementById("chat-slash-menu");
  if (!menu) return;
  if (!val.startsWith("/")) {
    menu.classList.add("hidden");
    return;
  }

  const q = val.slice(1).trim().toLowerCase();
  const options = [
    ...chatWorkflowList.map((w) => ({
      cmd: `/workflow ${w.id} `,
      title: `Run Workflow: ${w.name}`,
      desc: w.description || "Execute custom agent pipeline",
      icon: "fa-solid fa-diagram-project",
    })),
    {
      cmd: "/workflows",
      title: "List Saved Workflows",
      desc: "Show all workflows built in Workstation",
      icon: "fa-solid fa-list",
    },
  ].filter((o) => !q || o.cmd.toLowerCase().includes(q) || o.title.toLowerCase().includes(q));

  if (!options.length) {
    menu.classList.add("hidden");
    return;
  }

  menu.innerHTML = options
    .map(
      (o) => `<button type="button" onclick="pickSlashCommand('${_chatEsc(o.cmd)}')" class="w-full text-left px-3 py-2 rounded-xl hover:opacity-85 flex items-center gap-3 transition" style="background: var(--md-surface-container);">
        <i class="${o.icon} text-xs shrink-0" style="color: var(--accent);"></i>
        <div class="min-w-0 flex-1">
          <div class="text-xs font-semibold truncate" style="color: var(--text-primary);">${_chatEsc(o.title)}</div>
          <div class="text-[10px] font-mono truncate" style="color: var(--text-muted);">${_chatEsc(o.cmd.trim())} — ${_chatEsc(o.desc)}</div>
        </div>
      </button>`
    )
    .join("");
  menu.classList.remove("hidden");
}

function pickSlashCommand(cmd) {
  const input = document.getElementById("user-input");
  document.getElementById("chat-slash-menu")?.classList.add("hidden");
  if (input) {
    input.value = cmd;
    input.focus();
  }
}

async function restoreChatHistory() {
  try {
    const res = await fetch(`/api/sessions/${encodeURIComponent(sessionId)}/history`);
    if (!res.ok) return;
    const data = await res.json();
    for (const m of data.messages || []) {
      appendMessage(m.role === "user" ? "user" : "bot", m.content);
    }
  } catch (_) {}
}

// ── Health Check Polling ──
async function checkHealth() {
  try {
    const res = await fetch("/api/health");
    const data = await res.json();
    const badge = document.getElementById("llm-status-badge");
    if (!badge) return;
    if (data.llm_online) {
      badge.className = "ws-badge ws-badge-accent w-full justify-center py-1";
      badge.innerHTML = `<i class="fa-solid fa-circle text-[7px]"></i> FreeLLMAPI Online`;
    } else {
      badge.className = "ws-badge w-full justify-center py-1";
      badge.innerHTML = `<i class="fa-solid fa-bolt text-[9px]"></i> Autonomous Engine`;
    }
  } catch (_) {}
}

// ── Keyboard Shortcuts ──
document.addEventListener("keydown", (e) => {
  if ((e.ctrlKey || e.metaKey) && e.key.toLowerCase() === "k") {
    e.preventDefault();
    document.getElementById("user-input")?.focus();
  } else if (e.key === "Escape") {
    document.getElementById("chat-slash-menu")?.classList.add("hidden");
    const input = document.getElementById("user-input");
    if (input && input.value) input.value = "";
  }
});

initAppearance();
restoreChatHistory();
loadChatWorkflowShortcuts();
checkHealth();
setInterval(checkHealth, 8000);
