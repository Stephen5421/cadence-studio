<div align="center">

<img src="./docs/assets/hero-banner.png" alt="Cadence Studio v2.6.0 — Local-First AI Automation Assistant & Agentic MCP Workstation" width="100%" />

<br/><br/>

[![Python 3.12+](https://img.shields.io/badge/Python-3.12%2B-3776AB?style=for-the-badge&logo=python&logoColor=white)](https://www.python.org/)
[![FastAPI](https://img.shields.io/badge/FastAPI-0.115%2B-009688?style=for-the-badge&logo=fastapi&logoColor=white)](https://fastapi.tiangolo.com/)
[![Model Context Protocol](https://img.shields.io/badge/MCP-FastMCP%20Stdio-6D0808?style=for-the-badge)](https://modelcontextprotocol.io/)
[![OpenAI Compatible](https://img.shields.io/badge/LLM-OpenAI%20Compatible-412991?style=for-the-badge&logo=openai&logoColor=white)](https://platform.openai.com/)
[![SQLite](https://img.shields.io/badge/SQLite-8%20Tables-003B57?style=for-the-badge&logo=sqlite&logoColor=white)](https://www.sqlite.org/)
[![Pytest](https://img.shields.io/badge/Tests-33%20Passing-2EA44F?style=for-the-badge&logo=pytest&logoColor=white)](./tests)

<br/>

[Interface Showcase](#interface-showcase) • [Architecture](#dual-process-architecture) • [Guardrails & DAG Engine](#safety-firewall--dag-orchestration) • [30 MCP Tools](#30-built-in-mcp-tools) • [Quickstart](#quickstart) • [API & Schema](#api--persistence-reference) • [Full Engineering Monograph](./CADENCE_STUDIO_DOCUMENTATION.md)

</div>

---

## What Is Cadence Studio?

**Cadence Studio (`v2.6.0`)** is a local-first **AI Automation Assistant & Agentic MCP Workstation** uniting **30 live tools across 5 services** (**YouTube**, **Google Sheets & Drive**, **Gmail**, **Google Calendar**, and **Open-Meteo Weather**) inside a dual-process **FastAPI + FastMCP stdio** architecture.

Unlike brittle single-file chatbot wrappers, Cadence Studio combines conversational **ReAct AI orchestration** with an interactive low-code **Agentic Workstation** — complete with parameter-locked **Tool Presets**, SSRF-guarded **HTTP Webhooks**, least-privilege **Custom Agents**, a visual **Kahn DAG Workflow Engine** with real-time **Server-Sent Events (`SSE`)**, and deterministic **Human-In-The-Loop (HITL)** confirmation gates.

| Dimension | Specification | Why It Matters |
|---|---|---|
| **Process Isolation** | FastAPI Orchestrator (`chatbot/`) ↔ FastMCP (`mcp_server/`) over locked stdio JSON-RPC | Google SDKs, MIME parsing & API retries never block web requests or SSE streams |
| **Guardrail Firewall** | 3 deterministic layers (`META_QUERY_REGEX`, LLM + Regex Intent Gate, `ALLOWED_PREFIXES`) | Blocks trivia, coding & unsupported integrations (`Slack`, `Notion`) — even in hybrid prompts |
| **Offline Continuity** | `AsyncOpenAI` (`20.0s`, `max_retries=0`) + `_autonomous_direct_execute()` failover | Weather, YouTube, Workspace tools & `/workflow` commands keep working when FreeLLMAPI sleeps |
| **HITL Safety Lock** | Destructive Chat lock (`15m` TTL) · 3 Agent policies · Pause/Resume Workflow nodes | Explicit approval required before `gmail_send_email`, `reply_to_thread`, `clear_range`, `delete_event` |
| **DAG Concurrency** | Kahn topological sort · Wave `asyncio.gather` · Conditional `true`/`false` `skipped` routing | Parallel multi-agent branches execute together while checkpointing state per wave in SQLite |

---

## Interface Showcase

### 1. Conversational Chat Workspace (Light Theme)
Interactive Markdown tables paired with custom visual widgets (such as live 5-day Weather forecast cards and rich YouTube/Calendar cards), expandable tool-trace pills, DOMPurify XSS sanitization, and built-in `/workflow` slash command shortcuts.

<div align="center">
  <img src="./docs/assets/ui-chat-preview.png" alt="Cadence Studio Conversational Chat with Live Tokyo Weather Cards" width="96%" />
</div>

---

### 2. Tool Studio & Scoped Custom Agent Builder
Compose reusable **Tool Presets** (with locked parameters hidden from agent schemas), build authenticated **HTTP Webhooks** with `{{env.VAR}}` secret headers, inspect Pydantic v2 `anyOf` parameter forms, and sandbox-test least-privilege **Custom Agents** with strict `read_only`, `respect_destructive`, or `always_confirm` guardrails.

<table>
  <tr>
    <td width="50%" align="center">
      <b>Tool Studio — 32+ Unified Tools &amp; Live Bench</b><br/><br/>
      <img src="./docs/assets/ui-tool-studio.png" alt="Cadence Studio Tool Studio Interface" width="100%" />
    </td>
    <td width="50%" align="center">
      <b>Custom Agent Builder — Scoped Personas &amp; Sandbox</b><br/><br/>
      <img src="./docs/assets/ui-custom-agents.png" alt="Cadence Studio Custom Agent Builder" width="100%" />
    </td>
  </tr>
</table>

---

### 3. Visual 3-Column DAG Workflow Workbench (Dark Theme)
Build cyclic-free multi-agent DAG pipelines horizontally across a drag-and-zoom SVG Bezier **Canvas**, synchronized **Flow Steps** outline, and live **Config / SSE Telemetry** inspector. Click **Dark / Light** at any time to toggle ColorHunt monochrome palettes.

<div align="center">
  <img src="./docs/assets/ui-workflows-dark.png" alt="Cadence Studio Dark Mode 3-Column Visual DAG Workflow Workbench" width="96%" />
  <br/><br/>
  <img src="./docs/assets/design-system-palette.png" alt="ColorHunt Light and Dark Zero-Gradient Palette System" width="96%" />
</div>

---

## Dual-Process Architecture

All 30 MCP tools execute inside a standalone FastMCP server (`mcp_server/server.py`, logging strictly to `sys.stderr`). `MCPClient` (`chatbot/client.py`) serializes `list_tools()` and `call_tool()` across a shared `asyncio.Lock()` on persistent `AsyncExitStack` stdio streams, automatically reconnecting if a child pipe breaks.

<div align="center">
  <img src="./docs/assets/architecture-overview.png" alt="Cadence Studio Dual-Process Architecture Diagram" width="96%" />
</div>

---

## Safety Firewall & DAG Orchestration

Cadence Studio treats external AI reasoning as untrusted until validated against deterministic guardrails and operator policy rules:

<div align="center">
  <img src="./docs/assets/guardrails-dag-flow.png" alt="3-Layer Safety Firewall and Visual DAG Execution Pipeline" width="96%" />
</div>

<details>
<summary><b>View Interactive GitHub Mermaid Diagrams (System Topology &amp; Workflow Lifecycle)</b></summary>

```mermaid
flowchart LR
    UI["16:9 Browser SPA (Light / Dark)"]
    API["FastAPI Backend (28 REST/SSE Routes)"]
    GR["3-Layer Guardrails & HITL Manager"]
    ORCH["AgentOrchestrator (ReAct + Offline Fallback)"]
    WS["ToolStudio · CustomAgents · WorkflowDAG"]
    DB[("SQLite DB (8 Tables)")]
    MCPC["MCPClient (asyncio.Lock Stdio Pipe)"]
    MCPS["FastMCP Server (30 Typed Tools)"]
    EXT["YouTube · Sheets · Gmail · Calendar · Open-Meteo · Webhooks"]

    UI <-->|"REST JSON + SSE"| API
    API --> GR & ORCH & WS
    ORCH --> MCPC
    WS --> MCPC
    WS -->|"httpx AsyncClient"| EXT
    ORCH & WS --> DB
    MCPC <-->|"stdin / stdout JSON-RPC"| MCPS
    MCPS --> EXT
```

```mermaid
flowchart LR
    T["trigger (Custom Fields)"] --> W1["Wave 1: Parallel Agent + Tool Nodes"]
    W1 --> C["condition Router (contains / not_contains / regex / status_equals)"]
    C -->|"true port"| H["hitl Checkpoint (SQLite Pending + SSE Paused)"]
    H -->|"POST /resume"| O["output (Aggregated Markdown Digest)"]
    C -->|"false port"| S["Downstream Propagated as skipped"]
```

</details>

---

## 30 Built-In MCP Tools

<details open>
<summary><b>YouTube Data API v3 (7 Tools) — Smart URL / @handle resolution, ISO durations &amp; 15m TTL search cache</b></summary>

| Tool Name | Key Capabilities &amp; Smart Input Handling | Risk |
|---|---|---|
| `youtube_search_videos` | Keyword search (`1..15` results) with thumbnails &amp; direct watch URLs (`SimpleTTLCache` `900s`) | `Read` |
| `youtube_get_video_details` | Accepts raw IDs or full URLs (`watch?v=`, `youtu.be/`, `/shorts/`); parses `PT14M32S` via `isodate` | `Read` |
| `youtube_get_video_comments` | Retrieves top audience comments (`author`, `text`, `like_count`); handles `commentsDisabled` cleanly | `Read` |
| `youtube_list_my_playlists` | Lists authenticated user playlists (`mine=True`); surfaces actionable `YOUTUBE_CHANNEL_REQUIRED` setup URL | `Read` |
| `youtube_create_playlist` | Creates `private`, `unlisted`, or `public` playlists on user's channel | `Write` |
| `youtube_add_video_to_playlist` | Resolves playlist &amp; video URLs and inserts playlist items | `Write` |
| `youtube_get_channel_stats` | Accepts `UC...` IDs, `@handles`, or channel URLs for subscriber, video, and view counts | `Read` |

</details>

<details>
<summary><b>Google Sheets v4 &amp; Drive v3 (8 Tools) — URL extraction, A1 tab quoting &amp; 100-row safety cap</b></summary>

| Tool Name | Key Capabilities &amp; Smart Input Handling | Risk |
|---|---|---|
| `sheets_find_spreadsheets` | Queries Drive (`drive.metadata.readonly`) translating file names into exact `spreadsheet_id` links | `Read` |
| `sheets_create_spreadsheet` | Creates workbooks with custom worksheet tab arrays | `Write` |
| `sheets_get_spreadsheet_metadata` | Retrieves workbook title, URL, and tab grid properties (`row_count`, `column_count`) | `Read` |
| `sheets_add_worksheet` | Appends new tabs to existing spreadsheets via `batchUpdate` (`addSheet`) | `Write` |
| `sheets_read_range` | Normalizes sheet tab quotes (`'Q1 Budget'!A1:D10`) and caps output at `MAX_READ_ROWS = 100` | `Read` |
| `sheets_append_rows` | Auto-promotes 1D lists into 2D matrices using `USER_ENTERED` &amp; `INSERT_ROWS` formatting | `Write` |
| `sheets_update_range` | Overwrites targeted A1 ranges with `USER_ENTERED` formula/type evaluation | `Write` |
| `sheets_clear_range` | Permanently clears values &amp; cell formatting from an A1 range | **HITL** |

</details>

<details>
<summary><b>Gmail API v1 (7 Tools) — Recursive MIME parsing, XML injection containment &amp; styled HTML emails</b></summary>

| Tool Name | Key Capabilities &amp; Smart Input Handling | Risk |
|---|---|---|
| `gmail_search_messages` | Native Gmail search (`is:unread`, `from:...`) returning metadata &amp; direct `#inbox/{id}` links | `Read` |
| `gmail_read_message` | Strips scripts/styles via BeautifulSoup &amp; shields body inside `<untrusted_email_body>` XML tags | `Read` |
| `gmail_get_thread` | Returns chronological email conversation threads with sanitized message snippets | `Read` |
| `gmail_create_draft` | Builds multipart plain + Markdown-styled **Cadence Studio** HTML draft without sending | `Write` |
| `gmail_send_email` | Sends styled multipart MIME email immediately | **HITL** |
| `gmail_reply_to_thread` | Replies cleanly preserving `In-Reply-To`, `References`, and `Re:` headers | **HITL** |
| `gmail_modify_labels` | Adds or removes Gmail labels (e.g. clearing `UNREAD`) | `Write` |

</details>

<details>
<summary><b>Google Calendar API v3 (6 Tools) — RFC3339 timezone coercion, holidays &amp; Google Meet</b></summary>

| Tool Name | Key Capabilities &amp; Smart Input Handling | Risk |
|---|---|---|
| `calendar_list_events` | Expands recurring series; `calendar_id="all"` merges primary + holiday calendars chronologically | `Read` |
| `calendar_create_event` | Schedules events with attendees and optional live `hangoutsMeet` video link generation | `Write` |
| `calendar_quick_add` | Natural-language quick event parsing (`calendar.events().quickAdd`) | `Write` |
| `calendar_update_event` | Non-destructively patches existing calendar event fields &amp; normalized timestamps | `Write` |
| `calendar_delete_event` | Permanently deletes a scheduled calendar event | **HITL** |
| `calendar_check_free_busy` | Checks availability slots across calendars and summarizes `is_free` boolean state | `Read` |

</details>

<details>
<summary><b>Open-Meteo Weather (2 Tools) — Zero API keys, 24h geocode TTL cache &amp; 28 WMO codes</b></summary>

| Tool Name | Key Capabilities &amp; Smart Input Handling | Risk |
|---|---|---|
| `weather_get_current` | Geocodes city -> live °C/°F, feels-like temperature, humidity, precipitation, wind speed &amp; WMO label | `Read` |
| `weather_get_forecast` | Geocodes city -> 1 to 7 day min/max °C/°F temperatures, weather conditions &amp; rain chance % | `Read` |

</details>

---

## Tech Stack & Repository Map

| Layer | Technologies Used | Purpose |
|---|---|---|
| **Runtime &amp; Web** | Python `3.12+`, `FastAPI >=0.115`, `Uvicorn >=0.34`, `Pydantic v2 >=2.10` | ASGI server, 28 HTTP/SSE routes, `Cache-Control: no-store` middleware, schema validation |
| **MCP &amp; LLM** | `mcp >=1.3` (`FastMCP`, `ClientSession`), `openai >=1.60` (`AsyncOpenAI`) | Serialized stdio JSON-RPC tool bridge, OpenAI-compatible FreeLLMAPI inference client |
| **External APIs** | `google-api-python-client`, `google-auth-oauthlib`, `httpx >=0.28` | Shared 6-scope OAuth 2.0 across Google Workspace/YouTube + async webhook client |
| **Data &amp; Security** | `sqlite3`, `beautifulsoup4`, `isodate`, `zoneinfo` | 8 SQLite tables, HTML injection neutralization, SSRF host blocking, ISO/RFC3339 parsing |
| **Frontend UI** | HTML5, Tailwind CSS CDN, Vanilla ES6+, `marked.js`, `DOMPurify 3.0.6` | Zero-build 16:9 SPA across `app.js`, `workstation.js`, `agents.js`, `workflows.js` |
| **Verification** | `pytest >=8.3`, `pytest-asyncio`, FastAPI `TestClient` | 33 offline unit/integration tests + 11-case guardrail benchmark + live OAuth test |

<details>
<summary><b>Expand Complete Directory Structure</b></summary>

```text
cadence-studio/
├── run.py                          # Port-probing (8000+) launcher + health-gated browser opener
├── requirements.txt                # Pinned minimum dependency constraints
├── .env.example                    # Safe environment configuration template
├── .secrets/
│   ├── credentials.template.json   # Google OAuth client template (real credentials gitignored)
│   └── token.template.json         # OAuth token structure template (real tokens gitignored)
├── docs/assets/                    # High-DPI banners, diagrams & sanitized UI screenshots
├── chatbot/                        # FastAPI backend, orchestration engines & zero-build SPA
│   ├── app.py                      # 28 REST/SSE routes, /workflow chat parser, cache middleware
│   ├── client.py                   # MCPClient: asyncio.Lock stdio bridge & auto-reconnect
│   ├── agent.py                    # AgentOrchestrator: ReAct loop, pruning, autonomous fallback
│   ├── guardrails.py               # 3-layer closed-world firewall & HITLConfirmationManager
│   ├── tool_studio.py              # ToolStudioService (MCP + preset_ + http_ + SSRF checks)
│   ├── custom_agents.py            # CustomAgentService (allowlists, 3 policies, offline runner)
│   ├── workflow_engine.py          # WorkflowEngine (Kahn DAG, waves, conditions, SSE, HITL)
│   ├── memory.py                   # SQLiteSessionStore + WorkstationStore (8 SQLite tables)
│   └── static/                     # index.html, styles.css, app.js, workstation.js, agents.js, workflows.js
├── mcp_server/                     # Standalone FastMCP subprocess ("google-suite-unified")
│   ├── server.py                   # Registers all 30 @mcp.tool() tools over stdio
│   ├── auth.py                     # 6-scope OAuth 2.0 credential loader & silent refresh
│   ├── tools/                      # youtube_tools.py, sheets_tools.py, gmail_tools.py, calendar_tools.py, weather_tools.py
│   └── utils/                      # error_handler.py, html_cleaner.py, rate_limiter.py
├── scripts/
│   ├── generate_token.py           # One-time desktop browser OAuth flow -> .secrets/token.json
│   └── export_for_gemini.py        # Redacted export helper excluding secrets
├── tests/                          # 33 offline pytest tests + live chain test + 11-case eval_suite.json
└── CADENCE_STUDIO_DOCUMENTATION.md # Deep-dive engineering architecture reference
```

</details>

---

## Quickstart

### 1. Clone & Install Dependencies

```powershell
git clone https://github.com/Stephen5421/cadence-studio.git
cd cadence-studio

python -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -r requirements.txt
```

### 2. Configure Environment (`.env`)

Copy `.env.example` to `.env`:

```ini
FREELLMAPI_BASE_URL=http://127.0.0.1:31415/v1
FREELLMAPI_API_KEY=YOUR_API_KEY_OR_LLMKEY
LLM_MODEL=auto

GOOGLE_CREDENTIALS_PATH=./.secrets/credentials.json
GOOGLE_TOKEN_PATH=./.secrets/token.json

DEFAULT_TIMEZONE=Asia/Kolkata
MCP_LOG_LEVEL=INFO
```

*(If your local LLM server is unavailable, Weather, YouTube, Workspace queries, Custom Agents, and `/workflow` DAG flows continue running via the deterministic autonomous engine.)*

### 3. Authorize Google Workspace OAuth 2.0 (6 Scopes)

1. Enable **YouTube Data API v3**, **Google Sheets API**, **Google Drive API**, **Gmail API**, and **Google Calendar API** in Google Cloud Console.
2. Save your Desktop App OAuth Client JSON (matching `.secrets/credentials.template.json`) to `.secrets/credentials.json`.
3. Generate `.secrets/token.json` once interactively:

```powershell
python scripts/generate_token.py
```

<details>
<summary><b>View Required Google OAuth 2.0 Scopes</b></summary>

- `https://www.googleapis.com/auth/youtube.force-ssl`
- `https://www.googleapis.com/auth/spreadsheets`
- `https://www.googleapis.com/auth/drive.metadata.readonly`
- `https://www.googleapis.com/auth/gmail.modify`
- `https://www.googleapis.com/auth/gmail.send`
- `https://www.googleapis.com/auth/calendar`

</details>

### 4. Launch Cadence Studio

```powershell
python run.py
```

`run.py` automatically probes ports starting at `8000`, waits for `GET /api/health`, opens the 16:9 SPA in your browser, and enables Uvicorn reload across `chatbot/` and `mcp_server/`.

---

## API & Persistence Reference

<details>
<summary><b>28 HTTP REST &amp; Server-Sent Events (SSE) Endpoints (chatbot/app.py)</b></summary>

| Group | Method | Endpoint | Purpose |
|---|---|---|---|
| **Core &amp; Chat** | `GET` | `/` | Serves Cadence Studio SPA (`Cache-Control: no-store`) |
| | `GET` | `/api/health` | Returns `status`, `version` (`2.6.0`), `1s` `/models` probe (`llm_online`), `tools_count`, `timezone` |
| | `GET` | `/api/tools` | Lists OpenAI-formatted FastMCP schemas |
| | `GET` | `/api/sessions/{session_id}/history` | Retrieves visible user/assistant conversation turns |
| | `POST` | `/api/chat` | Executes `/workflows` &amp; `/workflow` bridge commands or 3-layer guardrailed ReAct chat |
| | `POST` | `/api/hitl/respond` | Approves or cancels paused chat tools (`confirmed_executed`/`canceled`) or workflow runs |
| **Tool Studio** | `GET` | `/api/workstation/tools` | Unified `{mcp_tools, presets, http_tools, summary}` catalog |
| | `POST`/`PUT`/`DELETE` | `/api/workstation/tools/presets[/{id}]` | Parameter-locked MCP preset CRUD (`preset_*`) |
| | `POST`/`PUT`/`DELETE` | `/api/workstation/tools/http[/{id}]` | SSRF-guarded custom HTTP webhook CRUD (`http_*`) |
| | `POST` | `/api/workstation/tools/test` | Executes any tool live while enforcing HITL gates unless `confirm_destructive=true` |
| **Custom Agents** | `GET`/`POST`/`PUT`/`DELETE` | `/api/workstation/agents[/{id}]` | Scoped custom agent CRUD (`allowlist`, `hitl_policy`, model settings) |
| | `POST` | `/api/workstation/agents/{id}/test` | Executes scoped agent sandbox run with optional `upstream_context` |
| **Workflows &amp; SSE** | `GET`/`POST`/`PUT`/`DELETE` | `/api/workstation/workflows[/{id}]` | Kahn DAG validated workflow CRUD + cascading `workflow_runs` delete |
| | `GET` | `/api/workstation/workflows/{id}/runs` | Lists historical/live runs (`limit=1..50`) |
| | `POST` | `/api/workstation/workflows/{id}/run` | Starts run asynchronously (`wait=false`) or awaits terminal state (`wait=true`) |
| | `GET` | `/api/workstation/workflow-runs/{run_id}` | Snapshot of node outputs, traces &amp; `pending_hitl` payload |
| | `GET` | `/api/workstation/workflow-runs/{run_id}/stream` | Server-Sent Events (`text/event-stream`) live progress stream (`15s` keepalive) |
| | `POST` | `/api/workstation/workflow-runs/{run_id}/resume` | Resumes or cancels paused `hitl_pending` DAG runs |

</details>

<details>
<summary><b>8 SQLite Persistence Tables (data/mcp_sessions.db)</b></summary>

- `sessions`: Full multi-turn conversation arrays keyed by `session_id`
- `tool_audit_logs`: Execution &amp; HITL audit trail across Chat, Tool Studio, Agents, and Workflow runs
- `workstation_meta`: One-time starter seeding markers (`seeded_tools_v1`, `seeded_agents_v1`, `seeded_workflows_v1`)
- `tool_presets`: Parameter-locked MCP presets (`preset_pune_weather`, `preset_unread_inbox`, custom)
- `custom_http_tools`: Custom REST/Webhook definitions (`url_template`, `headers_json`, timeouts, schemas)
- `custom_agents`: Scoped agent configs (`Weather Analyst`, `YouTube Scout`, `Workspace Dispatcher`, custom)
- `workflows`: Persisted visual `{nodes, edges}` DAG definitions &amp; trigger configurations
- `workflow_runs`: Wave-by-wave node outputs, trace logs, and SQLite HITL pause checkpoints

</details>

---

## Testing & Verification

Run the **33-test offline unit & FastAPI integration suite** (zero Google OAuth tokens or external LLM required):

```powershell
python -m pytest tests/test_chat_workflows.py tests/test_workflows.py tests/test_custom_agents.py tests/test_tool_studio.py tests/test_tools.py tests/test_guardrails.py -v
```

Additional test &amp; evaluation runners:

```powershell
# Layer 1 Guardrail Benchmark (11 scenarios in tests/eval_suite.json)
python tests/run_eval.py

# Optional Live OAuth + External API Chain Test (requires valid .secrets/token.json)
python -m pytest tests/test_direct_chain.py -v
```

---

## Security & Secret Hygiene

`.gitignore` strictly excludes runtime secrets and personal workspace artifacts from Git tracking:
- `.env` and live OAuth credentials (`.secrets/credentials.json`, `.secrets/token.json`)
- `.antigravity/`, backups (`backups/`), SQLite databases (`data/`, `*.db`), and exported archives/Word docs (`*.docx`)
- Always share configuration strictly via `.env.example`, `.secrets/credentials.template.json`, and `.secrets/token.template.json`.

[![M8ven Score](https://m8ven.ai/badge/mcp/stephen5421-cadence-studio-d9tjgz?v=1e6bcc6acd7dfafb15f6d8b9806d9451)](https://m8ven.ai/mcp/stephen5421-cadence-studio-d9tjgz?s=readme)
