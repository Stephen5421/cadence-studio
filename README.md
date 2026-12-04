<div align="center">

# Cadence Studio

### Local-First AI Automation Assistant & Agentic MCP Workstation (`v2.6.0`)

Unifying **30 FastMCP tools across 5 live services** (YouTube, Google Sheets & Drive, Gmail, Google Calendar, Open-Meteo Weather), a **3-Layer Closed-World Security Firewall**, a **Tool Studio**, a **Scoped Custom Agent Builder**, and a **Visual DAG Workflow Engine** with real-time Server-Sent Events (SSE) and **Human-In-The-Loop (HITL)** safety controls.

[![Python 3.12+](https://img.shields.io/badge/Python-3.12%2B-3776AB?logo=python&logoColor=white)](https://www.python.org/)
[![FastAPI](https://img.shields.io/badge/FastAPI-0.115%2B-009688?logo=fastapi&logoColor=white)](https://fastapi.tiangolo.com/)
[![MCP](https://img.shields.io/badge/Model%20Context%20Protocol-FastMCP%20Stdio-6D0808)](https://modelcontextprotocol.io/)
[![OpenAI Compatible](https://img.shields.io/badge/LLM-OpenAI%20Compatible-412991?logo=openai&logoColor=white)](https://platform.openai.com/)
[![SQLite](https://img.shields.io/badge/Storage-SQLite%20(8%20Tables)-003B57?logo=sqlite&logoColor=white)](https://www.sqlite.org/)
[![Tests](https://img.shields.io/badge/Pytest-33%20Offline%20Tests-2EA44F)](./tests)

[Architecture](#architecture) • [Key Capabilities](#key-capabilities) • [30 Native Tools](#30-built-in-mcp-tools) • [Workstation Subsystems](#agentic-workstation-subsystems) • [Quickstart](#quickstart) • [API & Schema](#api--persistence-reference) • [Extended Docs](./CADENCE_STUDIO_DOCUMENTATION.md)

</div>

---

## Overview

**Cadence Studio** separates **AI reasoning and workflow orchestration** (`chatbot/`) from **external capability execution** (`mcp_server/`). A FastAPI server communicates with an isolated `FastMCP("google-suite-unified")` subprocess over an `asyncio.Lock`-serialized stdio JSON-RPC bridge, preventing frame interleaving under concurrent tool batches while keeping credentials and API adapters cleanly compartmentalized.

Whether used interactively through conversational **Chat** (including `/workflow` slash invocation) or composed visually in the **Agentic Workstation**, every state mutation passes through deterministic intent validation, least-privilege scoping, and explicit human approval gates.

---

## Key Capabilities

- **Conversational ReAct Orchestrator (`chatbot/agent.py`):** Up to 8 ReAct reasoning steps with dynamic local timezone injection, sliding-window pruning (`MAX_HISTORY_TURNS=14`), >3 KB tool output compression, parallel execution of safe tool batches (`asyncio.gather`), and rich interactive cards for YouTube and Calendar responses.
- **3-Layer Guardrails & HITL Safety (`chatbot/guardrails.py`):**
  - **Layer 1 (Intent Gatekeeper):** Instant zero-LLM capability catalog bypass (`META_QUERY_REGEX`), structured LLM intent check with deterministic regex fallback (`heuristic_intent_check`), and strict mixed-prompt rejection (`ERROR [OUT_OF_SCOPE]`) for trivia, arbitrary coding, or unsupported integrations (Slack, Notion, etc.).
  - **Layer 2 (Hardened ReAct Instruction):** Enforces bounded scope, clickable Markdown formatting, and verified resource IDs.
  - **Layer 3 (Prefix Lock & HITL Gate):** Restricts tool invocations to `youtube_*`, `sheets_*`, `gmail_*`, `calendar_*`, `weather_*` and pauses destructive operations (`sheets_clear_range`, `gmail_send_email`, `gmail_reply_to_thread`, `calendar_delete_event`) for explicit 15-minute TTL confirmation.
- **Offline Autonomous Failover:** If the configured OpenAI-compatible endpoint (`127.0.0.1:31415/v1` by default) is offline or times out (`20.0s`, `max_retries=0`), Cadence Studio seamlessly switches to deterministic direct FastMCP execution (`_autonomous_direct_execute` / `_autonomous_scoped_execute`) without sacrificing live tool execution or HITL approvals.
- **Agentic Workstation:**
  - **Tool Studio:** Browse & filter 30 MCP tools, clone parameter-locked `preset_*` wrappers, build SSRF-guarded custom `http_*` webhooks with `{{env.VAR}}` secret headers, and run live tests via Pydantic v2 `anyOf`-aware forms.
  - **Custom Agent Builder:** Create least-privilege specialist agents locked to curated tool allowlists (`SCOPE_VIOLATION` enforcement) and selectable policies (`read_only`, `respect_destructive`, `always_confirm`).
  - **Visual DAG Workflow Engine:** Design cyclic-free pipelines (`trigger`, `agent`, `tool`, `condition`, `hitl`, `output`) with Kahn's algorithm cycle protection, SVG Bezier canvas wiring, parallel topological wave execution, 5 conditional routers, `{{trigger.*}}` / `{{nodes.<id>.output}}` template interpolation, live SSE telemetry, and SQLite-checkpointed HITL pause/resume.
- **Zero-Build 16:9 Editorial UI:** Crisp Light (`#EEEAD7` / `#6D0808`) and Dark (`#222831` / `#DFD0B8`) themes rendered with zero CSS gradients, `marked.js`, and `DOMPurify 3.0.6` XSS sanitization.

---

## Architecture

```mermaid
flowchart LR
    UI["16:9 Browser SPA (HTML5 + ES6+ + Tailwind)"]
    API["FastAPI Backend (chatbot/app.py — 28 Routes + SSE)"]
    GR["3-Layer Guardrails & HITL Manager"]
    ORCH["AgentOrchestrator (ReAct + Autonomous Fallback)"]
    WS["Workstation Engines (ToolStudio · CustomAgents · WorkflowDAG)"]
    DB[("SQLite DB (8 Tables)")]
    MCPC["MCPClient (asyncio.Lock Stdio Bridge)"]
    MCPS["FastMCP Server (mcp_server/server.py — 30 Tools)"]
    EXT["Google Workspace · YouTube · Open-Meteo · Webhooks"]

    UI <-->|"REST JSON + SSE EventSource"| API
    API --> GR
    API --> ORCH
    API --> WS
    ORCH --> MCPC
    WS --> MCPC
    WS -->|"httpx AsyncClient"| EXT
    ORCH & WS --> DB
    MCPC <-->|"stdin / stdout JSON-RPC"| MCPS
    MCPS --> EXT
```

### Visual DAG Workflow & HITL Flow

```mermaid
flowchart LR
    T["trigger (Custom Schema)"] --> W1["Wave 1: Parallel Agent + Tool Nodes"]
    W1 --> C["condition Router (contains / regex / status_equals)"]
    C -->|"true port"| H["hitl Checkpoint (SQLite Pending + SSE Pause)"]
    H -->|"Approve via REST"| O["output (Aggregated Report)"]
    C -->|"false port"| S["Downstream Marked skipped"]
```

---

## Tech Stack

| Layer | Technologies Used | Purpose |
|---|---|---|
| **Runtime & ASGI** | Python `3.12+`, `FastAPI >=0.115.0`, `Uvicorn >=0.34.0` | Async web server, 28 REST/SSE routes, `Cache-Control: no-store` middleware, directory reloader |
| **MCP Protocol** | `mcp >=1.3.0` (`FastMCP`, `ClientSession`, `stdio_client`) | Decoupled tool server subprocess, JSON Schema introspection (`list_tools`), serialized stdio pipe |
| **Validation & Modeling** | `Pydantic v2 >=2.10.0` | Typed tool argument schemas and request validation for Presets, HTTP tools, Agents, & Workflows |
| **LLM Integration** | `openai >=1.60.0` (`AsyncOpenAI`) | Connects to local FreeLLMAPI (`http://127.0.0.1:31415/v1`) or any OpenAI-compatible proxy |
| **Google Workspace SDKs** | `google-api-python-client >=2.150.0`, `google-auth-oauthlib`, `google-auth-httplib2` | Shared 6-scope OAuth 2.0 client across YouTube v3, Sheets v4, Drive v3, Gmail v1, Calendar v3 |
| **HTTP, HTML & Dates** | `httpx >=0.28.0`, `beautifulsoup4 >=4.12.0`, `isodate >=0.7.2`, `zoneinfo` | Webhook execution, email HTML stripping & injection wrapping, ISO duration & RFC3339 coercion |
| **Persistence** | `sqlite3` (stdlib) | `data/mcp_sessions.db` with 8 normalized/JSON tables + idempotent starter seeding |
| **Frontend** | HTML5, Tailwind CDN, Vanilla ES6+, CSS Variables, `marked.js`, `DOMPurify 3.0.6` | Modular 16:9 SPA (`app.js`, `workstation.js`, `agents.js`, `workflows.js`) |
| **Testing** | `pytest >=8.3.0`, `pytest-asyncio >=0.25.0`, FastAPI `TestClient` | 33 offline unit/integration tests + 11-case guardrail benchmark + live chain test |

---

## 30 Built-In MCP Tools

<details open>
<summary><b>1. YouTube Data API v3 (7 Tools) — URL, @handle & ISO duration normalization + 15m TTL cache</b></summary>

| Tool | Purpose | Risk |
|---|---|---|
| `youtube_search_videos` | Keyword video search (`1..15` results) with thumbnails & watch links (15m `SimpleTTLCache`) | `Read` |
| `youtube_get_video_details` | Metadata, view/like/comment metrics, tags & `isodate`-parsed duration (`MM:SS` & seconds) | `Read` |
| `youtube_get_video_comments` | Fetches top relevant audience comments; maps disabled threads to `YOUTUBE_COMMENTS_DISABLED` | `Read` |
| `youtube_list_my_playlists` | Lists authenticated user's playlists; maps missing channel to `YOUTUBE_CHANNEL_REQUIRED` | `Read` |
| `youtube_create_playlist` | Creates `private`, `unlisted`, or `public` playlists under user account | `Write` |
| `youtube_add_video_to_playlist` | Accepts raw IDs or full YouTube playlist/video URLs to append videos | `Write` |
| `youtube_get_channel_stats` | Resolves `UC...` channel IDs, `@handles`, or channel URLs for subscriber/view totals | `Read` |

</details>

<details>
<summary><b>2. Google Sheets v4 & Drive v3 (8 Tools) — URL extraction, A1 tab quoting & 100-row safety cap</b></summary>

| Tool | Purpose | Risk |
|---|---|---|
| `sheets_find_spreadsheets` | Uses `drive.metadata.readonly` to resolve spreadsheet titles to IDs and web links | `Read` |
| `sheets_create_spreadsheet` | Creates workbooks with custom worksheet tab arrays | `Write` |
| `sheets_get_spreadsheet_metadata` | Retrieves workbook title, web URL, and worksheet grid dimensions | `Read` |
| `sheets_add_worksheet` | Appends a new worksheet tab via `spreadsheets().batchUpdate` (`addSheet`) | `Write` |
| `sheets_read_range` | Reads `FORMATTED_VALUE` ranges capped at `MAX_READ_ROWS = 100` (`truncated` flag) | `Read` |
| `sheets_append_rows` | Normalizes 1D/2D inputs and appends rows via `USER_ENTERED` & `INSERT_ROWS` | `Write` |
| `sheets_update_range` | Overwrites an A1 range with `USER_ENTERED` formula/type evaluation | `Write` |
| `sheets_clear_range` | Permanently clears values & cell formatting from an A1 range | **HITL** |

</details>

<details>
<summary><b>3. Gmail API v1 (7 Tools) — Recursive MIME parsing, XSS/injection wrapping & styled HTML emails</b></summary>

| Tool | Purpose | Risk |
|---|---|---|
| `gmail_search_messages` | Native Gmail query search (`is:unread`, `from:...`) with metadata & `#inbox/{id}` links | `Read` |
| `gmail_read_message` | Extracts text/cleaned HTML and wraps untrusted content inside `<untrusted_email_body>` tags | `Read` |
| `gmail_get_thread` | Retrieves full conversation threads chronologically with wrapped message snippets | `Read` |
| `gmail_create_draft` | Builds multipart plain + Markdown-styled **Cadence Studio** HTML draft without sending | `Write` |
| `gmail_send_email` | Sends styled multipart email immediately | **HITL** |
| `gmail_reply_to_thread` | Sends threaded reply preserving `In-Reply-To`, `References`, and `Re:` subject headers | **HITL** |
| `gmail_modify_labels` | Adds or removes Gmail labels (e.g., removing `UNREAD`) | `Write` |

</details>

<details>
<summary><b>4. Google Calendar API v3 (6 Tools) — RFC3339 timezone normalization, holidays & Google Meet</b></summary>

| Tool | Purpose | Risk |
|---|---|---|
| `calendar_list_events` | Lists recurring-expanded events (`calendar_id="all"` merges primary + holiday calendars) | `Read` |
| `calendar_create_event` | Schedules events with optional attendees and live `hangoutsMeet` conference links | `Write` |
| `calendar_quick_add` | Parses natural-language schedule statements via Google Calendar NLP `quickAdd` | `Write` |
| `calendar_update_event` | Patches existing event fields (with safe non-mutating timestamp normalization) | `Write` |
| `calendar_delete_event` | Permanently deletes a scheduled calendar event | **HITL** |
| `calendar_check_free_busy` | Queries free/busy intervals across calendars and returns `is_free` boolean summary | `Read` |

</details>

<details>
<summary><b>5. Open-Meteo Weather (2 Tools) — Unauthenticated geocoding (24h cache) & 28 WMO weather codes</b></summary>

| Tool | Purpose | Risk |
|---|---|---|
| `weather_get_current` | Geocodes city -> live °C/°F, feels-like, WMO condition, humidity, precipitation & wind | `Read` |
| `weather_get_forecast` | Geocodes city -> 1 to 7 day min/max °C/°F, weather condition & rain probability % | `Read` |

</details>

---

## Agentic Workstation Subsystems

### 1. Tool Studio (`chatbot/tool_studio.py`)
- **Tool Presets (`preset_*`):** Lock sensitive parameters (such as `location="Pune"` in `preset_pune_weather` or `query="is:unread"` in `preset_unread_inbox`) out of the OpenAI tool schema via `_derive_preset_schema()` so downstream agents cannot alter locked defaults.
- **Custom HTTP / Webhook Tools (`http_*`):** Supports `GET`, `POST`, `PUT`, `PATCH`, `DELETE` (`1.0–30.0s` timeouts), URL-encoded `{{param}}` path/query substitution, header secret resolution via `{{env.VAR}}`, and `validate_http_url()` SSRF blocking (rejecting cloud metadata endpoints `169.254.169.254`, `metadata.google.internal`, and non-HTTP schemes).

### 2. Custom Agent Builder (`chatbot/custom_agents.py`)
Create role-specific agents with bounded `allowed_tools` (blocking unauthorized calls with `ERROR [SCOPE_VIOLATION]`), customizable `system_prompt`, `temperature`, `max_iterations` (`1..8`), and three HITL enforcement modes:
- `read_only`: Blocks all write/destructive MCP tools and non-`GET`/HITL webhooks (`PERMISSION_DENIED`).
- `respect_destructive`: Runs safe reads/writes automatically; pauses on `DESTRUCTIVE_TOOLS` and HITL-flagged custom tools.
- `always_confirm`: Requires explicit approval before **every** tool call.
- Includes 3 ready-to-run seeded starter agents: **`Weather Analyst`**, **`YouTube Scout`**, and **`Workspace Dispatcher`**.

### 3. Visual DAG Workflow Engine (`chatbot/workflow_engine.py`)
- **6 Node Types:** `trigger`, `agent`, `tool`, `condition` (`contains`, `not_contains`, `regex`, `status_equals`, `always_true`), `hitl`, and `output`.
- **Execution Engine:** Validates acyclicity via Kahn's topological sort (both server-side and live client-side), dispatches independent branches in parallel via `asyncio.gather`, propagates `skipped` states along inactive conditional branches, interpolates `{{trigger.<key>}}` / `{{nodes.<id>.output}}` / `{{prev.output}}`, and streams live SSE events (`snapshot`, `node_started`, `node_completed`, `node_skipped`, `node_failed`, `hitl_paused`, `run_completed`).
- **Chat Bridge:** Invoke saved workflows directly inside Chat using `/workflows` or `/workflow wf-weather-youtube-email city="Tokyo" topic="AI Agents" recipient_email="user@example.com"`, complete with inline HITL approval buttons.

---

## Project Structure

```text
cadence-studio/
├── run.py                          # Auto-port launcher (8000+) & health-gated browser opener
├── requirements.txt                # Python dependencies
├── .env.example                    # Safe environment configuration template
├── .secrets/
│   ├── credentials.template.json   # Google OAuth client template (real credentials ignored)
│   └── token.template.json         # OAuth token structure template (real tokens ignored)
├── chatbot/                        # FastAPI backend, orchestration, & frontend SPA
│   ├── app.py                      # 28 REST/SSE routes, /workflow chat parser, no-store middleware
│   ├── client.py                   # Locked persistent FastMCP stdio ClientSession + auto-reconnect
│   ├── agent.py                    # ReAct loop (MAX_ITERATIONS=8), pruning, autonomous fallback
│   ├── guardrails.py               # 3-layer intent firewall & HITLConfirmationManager (15m TTL)
│   ├── tool_studio.py              # MCP + preset_ + http_ unified registry & SSRF validation
│   ├── custom_agents.py            # Scoped agent runtime, 3 HITL policies, hybrid offline fallback
│   ├── workflow_engine.py          # Kahn DAG validator, wave runner, SSE streaming, HITL resume
│   ├── memory.py                   # SQLiteSessionStore + WorkstationStore (8 SQLite tables)
│   └── static/                     # Zero-build 16:9 UI (index.html, styles.css, app/workstation/agents/workflows.js)
├── mcp_server/                     # Unified FastMCP tool server
│   ├── server.py                   # Registers all 30 @mcp.tool() tools over stdio
│   ├── auth.py                     # 6-scope OAuth 2.0 credential loader & silent token refresh
│   ├── tools/                      # youtube_tools.py, sheets_tools.py, gmail_tools.py, calendar_tools.py, weather_tools.py
│   └── utils/                      # error_handler.py, html_cleaner.py, rate_limiter.py
├── scripts/
│   ├── generate_token.py           # Interactive desktop OAuth consent script (.secrets/token.json)
│   └── export_for_gemini.py        # Redacted export helper excluding secrets
├── tests/                          # 33 offline pytest tests + live chain test + 11-case eval_suite.json
└── CADENCE_STUDIO_DOCUMENTATION.md # Extended deep-dive architecture monograph
```

---

## Quickstart

### 1. Clone & Install Dependencies

```powershell
git clone <your-repo-url>
cd cadence-studio

python -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -r requirements.txt
```

### 2. Configure Environment Variables

Copy `.env.example` to `.env` and set your values:

```ini
FREELLMAPI_BASE_URL=http://127.0.0.1:31415/v1
FREELLMAPI_API_KEY=YOUR_API_KEY_OR_LLMKEY
LLM_MODEL=auto

GOOGLE_CREDENTIALS_PATH=./.secrets/credentials.json
GOOGLE_TOKEN_PATH=./.secrets/token.json

DEFAULT_TIMEZONE=Asia/Kolkata
MCP_LOG_LEVEL=INFO
```

*(If your local LLM server is stopped, weather, direct Google Workspace queries, and Workstation tool/workflow flows continue operating via the autonomous deterministic fallback.)*

### 3. Set Up Google Workspace OAuth 2.0 (6 Scopes)

1. In Google Cloud Console, enable **YouTube Data API v3**, **Google Sheets API**, **Google Drive API**, **Gmail API**, and **Google Calendar API**.
2. Download your Desktop App OAuth Client JSON (matching `.secrets/credentials.template.json`) to `.secrets/credentials.json`.
3. Run the interactive authorization script once to generate `.secrets/token.json`:

```powershell
python scripts/generate_token.py
```

Granted scopes (`mcp_server/auth.py`):
- `https://www.googleapis.com/auth/youtube.force-ssl`
- `https://www.googleapis.com/auth/spreadsheets`
- `https://www.googleapis.com/auth/drive.metadata.readonly`
- `https://www.googleapis.com/auth/gmail.modify`
- `https://www.googleapis.com/auth/gmail.send`
- `https://www.googleapis.com/auth/calendar`

### 4. Launch Cadence Studio

```powershell
python run.py
```

`run.py` automatically selects an open port (starting at `8000`), starts Uvicorn with hot-reload watching `chatbot/` and `mcp_server/`, polls `/api/health`, and launches your browser to the 16:9 UI.

---

## API & Persistence Reference

<details>
<summary><b>HTTP REST & SSE API Endpoints (28 Routes in chatbot/app.py)</b></summary>

| Group | Method | Endpoint | Purpose |
|---|---|---|---|
| **Core & Chat** | `GET` | `/` | Serves Cadence Studio SPA (`Cache-Control: no-store`) |
| | `GET` | `/api/health` | Status, version (`2.6.0`), 1s LLM `/models` probe, tool count, timezone |
| | `GET` | `/api/tools` | OpenAI function-calling schema list from `MCPClient` |
| | `GET` | `/api/sessions/{session_id}/history` | Visible chat conversation history |
| | `POST` | `/api/chat` | `/workflow` bridge commands or 3-layer guardrailed ReAct agent |
| | `POST` | `/api/hitl/respond` | Approves/cancels paused chat tools or chat-triggered workflow runs |
| **Tool Studio** | `GET` | `/api/workstation/tools` | Unified catalog (`mcp_tools`, `presets`, `http_tools`, `summary`) |
| | `POST`/`PUT`/`DELETE` | `/api/workstation/tools/presets[/{id}]` | Parameter-locked MCP preset CRUD (`preset_*`) |
| | `POST`/`PUT`/`DELETE` | `/api/workstation/tools/http[/{id}]` | Custom HTTP/Webhook tool CRUD (`http_*`) |
| | `POST` | `/api/workstation/tools/test` | Live tool test execution with HITL confirmation guard |
| **Custom Agents** | `GET`/`POST`/`PUT`/`DELETE` | `/api/workstation/agents[/{id}]` | Scoped custom agent CRUD |
| | `POST` | `/api/workstation/agents/{id}/test` | Scoped sandbox run with optional `upstream_context` |
| **Workflows & SSE** | `GET`/`POST`/`PUT`/`DELETE` | `/api/workstation/workflows[/{id}]` | Kahn DAG validated workflow CRUD + cascading run deletion |
| | `GET` | `/api/workstation/workflows/{id}/runs` | Recent workflow run history (`limit=1..50`) |
| | `POST` | `/api/workstation/workflows/{id}/run` | Async (`wait=false`) or awaited (`wait=true`) DAG run |
| | `GET` | `/api/workstation/workflow-runs/{run_id}` | Latest node outputs, traces & HITL state snapshot |
| | `GET` | `/api/workstation/workflow-runs/{run_id}/stream` | Server-Sent Events (`text/event-stream`) live node progress stream |
| | `POST` | `/api/workstation/workflow-runs/{run_id}/resume` | Resumes or cancels paused `hitl_pending` DAG runs |

</details>

<details>
<summary><b>SQLite Persistence Schema (8 Tables in data/mcp_sessions.db)</b></summary>

- `sessions`: Conversational turn history (`session_id`, `history_json`, `updated_at`)
- `tool_audit_logs`: Audit trail across Chat, Tool Studio, Agents & Workflows (`executed`, `hitl_pending`, `error`)
- `workstation_meta`: Idempotent one-time starter seed markers (`seeded_tools_v1`, `seeded_agents_v1`, `seeded_workflows_v1`)
- `tool_presets`: Reusable parameter-locked MCP presets
- `custom_http_tools`: Webhook templates, headers (`{{env.VAR}}`), timeouts & JSON Schemas
- `custom_agents`: Scoped agent configs, allowlists & HITL policies
- `workflows`: Persisted `{nodes, edges}` DAG graphs & trigger configurations
- `workflow_runs`: Wave-by-wave execution snapshots, outputs, traces & HITL checkpoints

</details>

---

## Testing & Verification

Run the complete **33-test offline unit and FastAPI integration suite** (no Google credentials or external LLM required):

```powershell
python -m pytest tests/test_chat_workflows.py tests/test_workflows.py tests/test_custom_agents.py tests/test_tool_studio.py tests/test_tools.py tests/test_guardrails.py -v
```

Additional evaluation & live integration harnesses:

```powershell
# Layer 1 Guardrail Benchmark (11 test scenarios in tests/eval_suite.json)
python tests/run_eval.py

# Optional Live OAuth + External API E2E Chain Test (requires valid .secrets/token.json)
python -m pytest tests/test_direct_chain.py -v
```

---

## Security & Privacy Hygiene

This repository intentionally excludes local runtime secrets and artifacts via `.gitignore`:
- **Never commit** `.env`, `.secrets/credentials.json`, `.secrets/token.json`, `.antigravity/`, backups, Word docs (`*.docx`), or local `data/*.db` SQLite databases.
- Always share configuration via `.env.example`, `.secrets/credentials.template.json`, and `.secrets/token.template.json`.
