# Cadence Studio (`v2.6.0`) — Complete Technical & Architectural Documentation

> **Cadence Studio** is a local-first **AI Automation Assistant & Agentic Workstation** built on the **Model Context Protocol (MCP)**. It unifies **30 native tools across 5 live services** (YouTube, Google Sheets, Gmail, Google Calendar, and Open-Meteo Weather), a **Tool Studio** for parameter presets and custom REST webhooks, a **Scoped Custom Agent Builder**, and a **Visual DAG Workflow Engine** with real-time Server-Sent Events (SSE) and **Human-In-The-Loop (HITL)** safety controls.

---

## Table of Contents

1. [Product Architecture & Core Modules](#1-product-architecture--core-modules)
2. [Technology Stack](#2-technology-stack)
3. [End-to-End Request & Execution Flow](#3-end-to-end-request--execution-flow)
4. [Authentication, Guardrails, & Safety Systems](#4-authentication-guardrails--safety-systems)
5. [Built-In MCP Tool Reference (30 Tools Across 5 Services)](#5-built-in-mcp-tool-reference-30-tools-across-5-services)
6. [Workstation Subsystem Deep-Dive](#6-workstation-subsystem-deep-dive)
7. [SQLite Persistence Schema (`data/mcp_sessions.db`)](#7-sqlite-persistence-schema-datamcp_sessionsdb)
8. [REST & SSE HTTP API Reference](#8-rest--sse-http-api-reference)
9. [16:9 UI Design System & Frontend Architecture](#9-169-ui-design-system--frontend-architecture)
10. [Launcher & Automated Testing](#10-launcher--automated-testing)

---

## 1. Product Architecture & Core Modules

Cadence Studio splits cleanly into an **MCP Tool Server process** (`mcp_server/`) communicating over **stdio JSON-RPC**, and a **FastAPI Web & Orchestration process** (`chatbot/`):

```
cadence-studio/
├── run.py                           # One-click port-probing launcher + health-gated browser opener
├── requirements.txt                 # Python dependencies
├── CADENCE_STUDIO_DOCUMENTATION.md  # Complete technical reference (this document)
├── chatbot/                         # FastAPI backend, ReAct orchestrator, Workstation engines & UI
│   ├── app.py                       # FastAPI entrypoint, REST/SSE routes, /workflow chat parser, no-store cache middleware
│   ├── client.py                    # MCPClient: asyncio.Lock-serialized persistent stdio ClientSession + auto-reconnect
│   ├── agent.py                     # AgentOrchestrator: ReAct loop, context pruning, LLM timeouts, autonomous fallback
│   ├── guardrails.py                # 3-layer closed-world guardrails & HITLConfirmationManager
│   ├── tool_studio.py               # ToolStudioService: unified MCP + Preset + Custom HTTP/Webhook registry & runner
│   ├── custom_agents.py             # CustomAgentService: scoped ReAct runner, policy gates, & hybrid/trace fallbacks
│   ├── workflow_engine.py           # WorkflowEngine: Kahn DAG validator, parallel wave runner, SSE streaming, HITL resume
│   ├── memory.py                    # SQLiteSessionStore + WorkstationStore (8 SQLite tables + idempotent seeding)
│   └── static/                      # 16:9 widescreen SPA (zero-gradient ColorHunt themes)
│       ├── index.html               # Unified header, collapsible sidebar, Chat view, Workstation views, modals
│       ├── styles.css               # Zero-gradient CSS token system (Light & Dark themes)
│       ├── app.js                   # Chat controller, card renderers, /workflow autocomplete, theme & health polling
│       ├── workstation.js           # Tool Studio catalog, schema resolver (anyOf/null-safe), live test bench & CRUD
│       ├── agents.js                # Agent Builder list/inspector, sandbox runner, trace viewer & CRUD
│       └── workflows.js             # Side-by-side Canvas + Steps + Config/Run workbench, SVG bezier wires, SSE updates
├── mcp_server/                      # FastMCP unified server & API adapters
│   ├── server.py                    # FastMCP("google-suite-unified") registering 30 @mcp.tool() functions
│   ├── auth.py                      # OAuth 2.0 credential loader, headless refresh, & Google discovery builders
│   ├── tools/
│   │   ├── youtube_tools.py         # 7 YouTube Data API v3 tools + URL/@handle ID extractors
│   │   ├── sheets_tools.py          # 8 Google Sheets + Drive tools + URL ID & 1D/2D range helpers
│   │   ├── gmail_tools.py           # 7 Gmail API tools + MIME parser + styled HTML email builder
│   │   ├── calendar_tools.py        # 6 Google Calendar tools + RFC3339 timezone normalizer
│   │   └── weather_tools.py         # 2 Open-Meteo live weather & 7-day forecast tools (WMO code map)
│   └── utils/
│       ├── error_handler.py         # @handle_tool_errors, JSON Google HttpError parser, YOUTUBE_CHANNEL_REQUIRED mapper
│       ├── html_cleaner.py          # BeautifulSoup HTML stripper & XML untrusted-tag wrapper
│       └── rate_limiter.py          # SimpleTTLCache (15m YouTube, 24h geocoding) & exponential backoff retries
├── scripts/
│   ├── generate_token.py            # Interactive OAuth 2.0 browser flow writing .secrets/token.json
│   └── export_for_gemini.py         # Redacted project exporter excluding secrets
└── tests/                           # Offline unit/integration suite (33 tests) + live chain test + eval suite
```

### Architecture Diagram

```mermaid
flowchart LR
    UI["Browser UI (16:9 SPA)<br/>Chat · Tool Studio · Agent Builder · Workflows"]
    API["FastAPI Backend<br/>(chatbot/app.py)"]
    GR["Guardrails & HITL<br/>(guardrails.py)"]
    ORCH["AgentOrchestrator<br/>(agent.py)"]
    TS["ToolStudioService<br/>(tool_studio.py)"]
    CA["CustomAgentService<br/>(custom_agents.py)"]
    WF["WorkflowEngine<br/>(workflow_engine.py)"]
    DB[("SQLite DB<br/>data/mcp_sessions.db")]
    MCPC["MCPClient<br/>(stdio ClientSession + Lock)"]
    MCPS["FastMCP Server<br/>(mcp_server/server.py — 30 tools)"]
    GAPI["Google Workspace & YouTube APIs<br/>(OAuth 2.0)"]
    OM["Open-Meteo APIs<br/>(Geocode + Forecast)"]
    EXT["Custom HTTP / Webhook Endpoints"]

    UI <-->|"REST JSON + SSE EventSource"| API
    API --> GR
    API --> ORCH
    API --> TS
    API --> CA
    API --> WF
    ORCH --> MCPC
    CA --> TS
    WF --> CA
    WF --> TS
    TS --> MCPC
    TS -->|"httpx AsyncClient"| EXT
    ORCH & TS & CA & WF --> DB
    MCPC <-->|"stdin / stdout JSON-RPC"| MCPS
    MCPS --> GAPI
    MCPS --> OM
```

---

## 2. Technology Stack

| Layer | Technology / Library | Version Constraint | Role in Cadence Studio |
|---|---|---|---|
| **Runtime** | Python | `3.12+` | Backend services, MCP server subprocess, Playwright automation |
| **Web & ASGI** | `FastAPI` + `Uvicorn` | `fastapi>=0.115.0`, `uvicorn>=0.34.0` | HTTP REST endpoints, static SPA serving, `StreamingResponse` SSE, auto-reload |
| **Protocol Layer** | `mcp` (FastMCP & `ClientSession`) | `mcp>=1.3.0` | Exposes 30 typed tools via stdio transport; introspects JSON Schemas (`list_tools`) |
| **Validation** | `Pydantic v2` | `pydantic>=2.10.0` | Request/response models, FastMCP parameter schema generation, Intent result parsing |
| **LLM Integration** | `openai` (`AsyncOpenAI`) | `openai>=1.60.0` | Calls local OpenAI-compatible FreeLLMAPI proxy (`127.0.0.1:31415/v1`) with hard timeout (`LLM_TIMEOUT_SECONDS`, default `20.0s`, `max_retries=0`) |
| **Google SDK** | `google-api-python-client`, `google-auth-oauthlib`, `google-auth-httplib2` | `>=2.150.0` / `>=1.2.0` / `>=0.2.0` | Discovery API clients for YouTube v3, Sheets v4, Drive v3, Gmail v1, Calendar v3 |
| **HTTP Clients** | `httpx`, `urllib.request` | `httpx>=0.28.0` | Async custom webhook execution (`ToolStudioService`), non-blocking LLM health check, Open-Meteo JSON fetches |
| **HTML & Dates** | `beautifulsoup4`, `isodate`, `zoneinfo` | `>=4.12.0`, `>=0.7.2` | HTML sanitization in Gmail reader, ISO 8601 duration parsing (`PT14M32S`), RFC3339 timezone handling (`Asia/Kolkata`) |
| **Persistence** | `sqlite3` (stdlib) | Built-in | Stores chat histories, tool audit logs, presets, HTTP tools, custom agents, workflows, and run snapshots |
| **Frontend Stack** | HTML5, Tailwind CSS CDN, Vanilla ES6+, CSS Variables | — | Zero-build modular SPA across `index.html`, `styles.css`, and 4 domain JS controllers |
| **Markdown & XSS Guard** | `marked.js`, `dompurify` | `DOMPurify 3.0.6` | Parses tables/headings/links from agent Markdown while sanitizing HTML against XSS |
| **Icons & Typography** | Font Awesome `6.5.0`, `Inter`, `JetBrains Mono` | `6.5.0` | Monospaced traces/IDs, editorial headings, service icons |
| **Testing** | `pytest`, `pytest-asyncio`, `TestClient` | `pytest>=8.3.0`, `>=0.25.0` | 33 offline unit/API tests + live external chain test + eval benchmark |

---

## 3. End-to-End Request & Execution Flow

### 3.1 Chat Request Flow (`POST /api/chat`)

1. **`_parse_chat_workflow_command` Check:** Before calling the LLM, `chatbot/app.py` checks whether the user typed `/workflows`, `@workflows`, `/workflow <id_or_name> ...`, `@workflow ...`, or `/run ...`. If matched, it either returns the workflow catalog (`status="workflow_catalog"`) or launches `WorkflowEngine.start_run(..., wait=True)`.
2. **Layer 1 Intent Gatekeeper (`check_intent_guardrail`):**
   - Meta queries (`META_QUERY_REGEX`, e.g., *"What operations are you able to perform?"*) bypass the LLM immediately and return `CAPABILITY_CATALOG` (`status="meta_catalog"`).
   - Otherwise calls LLM JSON classifier (`timeout=5.0s`) with deterministic heuristic fallback (`heuristic_intent_check`) enforcing a closed-world boundary across the 5 allowed services. Coding/trivia or mixed hybrid requests return `ERROR [OUT_OF_SCOPE]` (`status="out_of_scope_rejected"`).
3. **ReAct Orchestration (`AgentOrchestrator.run`):**
   - Refreshes dynamic local timestamp (`build_system_instruction`) in the system prompt.
   - Iterates up to `MAX_ITERATIONS = 8`, pruning history (`prune_context`, keeping last `MAX_HISTORY_TURNS = 14` messages and compressing >3000-char tool JSON blocks).
   - Validates requested tool names against `ALLOWED_PREFIXES = ("youtube_", "sheets_", "gmail_", "calendar_", "weather_")`.
   - Intercepts destructive tools via `HITLConfirmationManager`; non-destructive calls execute concurrently via `asyncio.gather` through `MCPClient._lock`.
4. **Autonomous Fallback Protection:**
   - If the external LLM is unreachable, times out (`APITimeoutError`), or fails (`APIConnectionError`, `APIStatusError`):
     - If no tools have run yet, `_autonomous_direct_execute` fulfills single-service, contextual follow-up, and composite multi-tool chains directly over FastMCP while strictly preserving HITL pauses.
     - If earlier iterations already executed MCP tools, traces are formatted cleanly into a summary response so work is not lost.

### 3.2 Persistent MCP Stdio Bridge (`chatbot/client.py`)

Because MCP stdio relies on a single ordered stdin/stdout JSON-RPC stream, `MCPClient` wraps `session.list_tools()` and `session.call_tool()` inside `self._lock = asyncio.Lock()`.
- Every MCP tool call opens or reuses a persistent subprocess executing `sys.executable -m mcp_server.server` with `PYTHONUNBUFFERED=1`.
- If a broken pipe occurs, `MCPClient` tears down the `AsyncExitStack`, reconnects automatically, and retries once before surfacing `MCP_TRANSPORT_ERROR`.
- All MCP logging is routed strictly to `sys.stderr` so stdout stays clean for JSON-RPC frames.

---

## 4. Authentication, Guardrails, & Safety Systems

### 4.1 Unified OAuth 2.0 Architecture (`mcp_server/auth.py`)

One credential store powers YouTube, Google Sheets, Google Drive metadata lookup, Gmail, and Google Calendar simultaneously across **6 scopes**:
- `https://www.googleapis.com/auth/youtube.force-ssl`
- `https://www.googleapis.com/auth/spreadsheets`
- `https://www.googleapis.com/auth/drive.metadata.readonly`
- `https://www.googleapis.com/auth/gmail.modify`
- `https://www.googleapis.com/auth/gmail.send`
- `https://www.googleapis.com/auth/calendar`

Credentials resolve from `GOOGLE_CREDENTIALS_PATH` (default `.secrets/credentials.json`) and `GOOGLE_TOKEN_PATH` (default `.secrets/token.json`). `get_credentials()` refreshes expired tokens silently via `creds.refresh(Request())` and writes back `token.json`; interactive browser auth is strictly disabled inside headless MCP server runs (returning `AuthenticationError` directing the user to `python scripts/generate_token.py`).

### 4.2 Google API Error Decoding (`mcp_server/utils/error_handler.py`)

`@handle_tool_errors` guarantees every MCP tool returns a uniform envelope:

```json
{
  "status": "success | error",
  "data": { ... },
  "error": { "code": "...", "message": "...", "details": { ... } }
}
```

When Google APIs return an `HttpError`, `_parse_google_http_error()` decodes the raw byte body into structured `reason`, `domain`, and `google_message` fields:
- **`YOUTUBE_CHANNEL_REQUIRED`**: Maps `401 youtubeSignupRequired` and YouTube `404 channelNotFound` (when an authorized Google account has not created a YouTube channel yet) to actionable instructions with `setup_url: "https://www.youtube.com/create_channel"` — rendered as a 1-click setup button inside Tool Studio.
- **`YOUTUBE_COMMENTS_DISABLED`**: Clean message when a video disables comments (`commentsDisabled`).
- **`GOOGLE_INSUFFICIENT_SCOPES`**: Directs user to `python scripts/generate_token.py` if scopes were revoked or incomplete.

### 4.3 Security & Data Sanitization Safeguards

- **Prompt Injection Defense (`mcp_server/utils/html_cleaner.py`):** `clean_html()` strips `<script>`, `<style>`, `<head>`, `<meta>`, `<link>`, `<noscript>` via BeautifulSoup. `wrap_untrusted_content(..., tag="untrusted_email_body")` neutralizes closing tag escapes (`</untrusted_email_body>` -> `<[/untrusted_email_body]>`) before wrapping untrusted external email text.
- **Human-In-The-Loop Destructive Gate (`DESTRUCTIVE_TOOLS`):** `sheets_clear_range`, `gmail_send_email`, `gmail_reply_to_thread`, and `calendar_delete_event` always pause for explicit confirmation (15-minute `HITLConfirmationManager` TTL). Custom Presets & HTTP Tools can opt into HITL, and Custom Agents enforce 3 selectable policies (`respect_destructive`, `always_confirm`, `read_only`).
- **SSRF Prevention (`chatbot/tool_studio.py`):** `validate_http_url()` permits only `http://` / `https://` URLs and rejects metadata endpoints (`169.254.169.254`, `metadata.google.internal`, `metadata`).
- **Rate Limiting & Caching (`mcp_server/utils/rate_limiter.py`):** `SimpleTTLCache` caches YouTube searches (`900s`) and geocoding coordinates (`86400s`). `@exponential_backoff_retry` retries HTTP `429`, `500`, `502`, `503`, `504` up to 3 attempts (`1.0s`, backoff factor `2.0`).

---

## 5. Built-In MCP Tool Reference (30 Tools Across 5 Services)

### 5.1 YouTube Tools (`mcp_server/tools/youtube_tools.py` — 7 Tools)

Smart URL/@handle helpers (`_extract_youtube_video_id`, `_extract_youtube_playlist_id`, `_parse_channel_identifier`, `_parse_iso_duration`) accept full watch/shorts/embed/youtu.be/playlist URLs or `@handle` handles in addition to raw IDs.

| Tool Name | Key Parameters | Purpose & Smart Behavior | Risk |
|---|---|---|---|
| `youtube_search_videos` | `query`, `max_results=5` (clamped `1..15`), `order="relevance"` | Cached video search returning `video_id`, `title`, `channel_title`, `url`, `thumbnail_url`, `description` | Read |
| `youtube_get_video_details` | `video_id` (raw ID or URL) | Fetches snippet, parsed ISO duration (`MM:SS` & seconds), view/like/comment counts, tags | Read |
| `youtube_get_video_comments` | `video_id`, `max_results=10` (`1..20`) | Retrieves top audience comments (`author`, `text`, `like_count`, `published_at`) | Read |
| `youtube_list_my_playlists` | `max_results=10` (`1..50`) | Lists user's playlists (`mine=true`); maps missing channel to `YOUTUBE_CHANNEL_REQUIRED` | Read |
| `youtube_create_playlist` | `title`, `description=""`, `privacy_status="private"` | Creates `private`/`unlisted`/`public` playlist (requires active YouTube channel) | Write |
| `youtube_add_video_to_playlist` | `playlist_id`, `video_id` | Inserts video (accepts playlist/video URLs) into existing playlist | Write |
| `youtube_get_channel_stats` | `channel_id` (`UC...`, `@handle`, or URL) | Resolves via `id` or `forHandle` and returns subscribers, videos, total views | Read |

### 5.2 Google Sheets & Drive Tools (`mcp_server/tools/sheets_tools.py` — 8 Tools)

`_extract_spreadsheet_id()` accepts either bare IDs or `docs.google.com/spreadsheets/d/...` URLs; `_normalize_a1_range()` quotes sheet tabs containing spaces/punctuation; `_normalize_2d_values()` promotes flat 1D row arrays into 2D matrices cleanly.

| Tool Name | Key Parameters | Purpose & Behavior | Risk |
|---|---|---|---|
| `sheets_find_spreadsheets` | `name_query` | Queries Drive (`drive.metadata.readonly`) resolving titles to `spreadsheet_id` & `web_view_link` | Read |
| `sheets_create_spreadsheet` | `title`, `sheet_names=None` | Creates workbook with custom worksheet tabs (defaults to `["Sheet1"]`) | Write |
| `sheets_get_spreadsheet_metadata` | `spreadsheet_id` | Returns workbook title, URL, and worksheet grid dimensions (`row_count`, `column_count`) | Read |
| `sheets_add_worksheet` | `spreadsheet_id`, `title` | Appends a new tab via `spreadsheets().batchUpdate` (`addSheet`) | Write |
| `sheets_read_range` | `spreadsheet_id`, `range_a1` | Reads formatted values capped at `MAX_READ_ROWS = 100` (`truncated: true/false`) | Read |
| `sheets_append_rows` | `spreadsheet_id`, `range_a1`, `rows` | Appends rows using `valueInputOption="USER_ENTERED"` & `INSERT_ROWS` | Write |
| `sheets_update_range` | `spreadsheet_id`, `range_a1`, `values` | Overwrites A1 range using `USER_ENTERED` formatting | Write |
| `sheets_clear_range` | `spreadsheet_id`, `range_a1` | Permanently clears values & formatting from range | **HITL** |

### 5.3 Gmail Tools (`mcp_server/tools/gmail_tools.py` — 7 Tools)

`_parse_message_payload()` recursively traverses nested MIME parts (`text/plain`, `text/html`). Outbound drafts, sends, and replies generate multipart plain-text + styled HTML emails (`_build_rich_html_email`) rendering Markdown headings, bullet lists, bold text, links, and tables under the **Cadence Studio** header.

| Tool Name | Key Parameters | Purpose & Behavior | Risk |
|---|---|---|---|
| `gmail_search_messages` | `query`, `max_results=10` (`1..50`) | Queries Gmail syntax (`is:unread`, etc.) returning metadata + direct `#inbox/{id}` links | Read |
| `gmail_read_message` | `message_id` | Fetches full message, strips HTML bloat, wraps body inside `<untrusted_email_body>` | Read |
| `gmail_get_thread` | `thread_id` | Fetches all messages in thread chronologically with per-message snippets & wrapped bodies | Read |
| `gmail_create_draft` | `to`, `subject`, `body`, `cc=None` | Builds & saves MIME multipart draft in Gmail (`#drafts`) without sending | Write |
| `gmail_send_email` | `to`, `subject`, `body`, `cc=None` | Sends MIME multipart email immediately | **HITL** |
| `gmail_reply_to_thread` | `thread_id`, `message_id`, `body` | Sends threaded reply preserving `In-Reply-To`, `References`, and `Re:` headers | **HITL** |
| `gmail_modify_labels` | `message_id`, `add_labels=None`, `remove_labels=None` | Adds/removes Gmail label IDs (e.g., `UNREAD`) | Write |

### 5.4 Google Calendar Tools (`mcp_server/tools/calendar_tools.py` — 6 Tools)

`_normalize_iso_time()` converts naive date/datetime strings into RFC3339 timestamps with `DEFAULT_TIMEZONE` (`Asia/Kolkata` fallback).

| Tool Name | Key Parameters | Purpose & Behavior | Risk |
|---|---|---|---|
| `calendar_list_events` | `time_min`, `time_max`, `calendar_id="primary"`, `query=None` | Lists expanded recurring events; `calendar_id="all"` queries primary + holiday calendars; extracts Google Meet URLs | Read |
| `calendar_create_event` | `summary`, `start_time`, `end_time`, `description=None`, `attendees=None`, `add_meet_link=False`, `calendar_id="primary"` | Creates event and optionally generates a `hangoutsMeet` conference link (`conferenceDataVersion=1`) | Write |
| `calendar_quick_add` | `text`, `calendar_id="primary"` | Natural-language quick event creation via Google Calendar NLP parser | Write |
| `calendar_update_event` | `event_id`, `updates`, `calendar_id="primary"` | Patches existing event fields (copies `updates` dict safely without mutating caller data) | Write |
| `calendar_delete_event` | `event_id`, `calendar_id="primary"` | Permanently deletes scheduled calendar event | **HITL** |
| `calendar_check_free_busy` | `time_min`, `time_max`, `calendars=None` | Checks `freebusy().query` returning `busy_count`, `busy_intervals`, and `is_free` | Read |

### 5.5 Weather Tools (`mcp_server/tools/weather_tools.py` — 2 Tools)

Powered by unauthenticated **Open-Meteo** Geocoding & Forecast REST APIs with a 24-hour geocode TTL cache and 28-entry `WMO_WEATHER_CODES` weather description lookup.

| Tool Name | Key Parameters | Purpose & Behavior | Risk |
|---|---|---|---|
| `weather_get_current` | `location` | Geocodes city -> live temperature (°C/°F), feels-like, condition, humidity, precipitation, wind | Read |
| `weather_get_forecast` | `location`, `days=5` (`1..7`) | Geocodes city -> daily min/max °C/°F, condition, and precipitation probability % | Read |

---

## 6. Workstation Subsystem Deep-Dive

### 6.1 Tool Studio (`chatbot/tool_studio.py`)

Unifies three tool types under one callable interface (`ToolStudioService.get_catalog()` & `execute_tool()`):
1. **Built-In MCP Tools (`kind="mcp"`):** 30 tools auto-discovered over stdio.
2. **Parameterized Tool Presets (`kind="preset"`, prefix `preset_`):** Wraps any MCP tool with `default_args` (supports `{{var}}` templates) and `locked_fields`. `_derive_preset_schema()` strips locked parameters from the public OpenAI schema so neither Custom Agents nor runtime Test Bench inputs can override locked arguments.
   - *Seeded Starters:* `preset_pune_weather` (locks `location="Pune"`) and `preset_unread_inbox` (locks `query="is:unread"`, `max_results=5`).
3. **Custom HTTP / Webhook Tools (`kind="http"`, prefix `http_`):** Supports `GET`, `POST`, `PUT`, `PATCH`, `DELETE`, configurable timeouts (`1..30s`), SSRF-checked URLs, JSON/text body templates, URL-encoded `{{param}}` substitution, and header secret substitution via `{{env.VAR}}`.

**Frontend Schema Precision (`workstation.js`):** Pydantic v2 represents Optional types (e.g., `Optional[List[str]]`) as JSON Schema `anyOf` unions with `default: null`. `resolveParamType()`, `isNestedArrayParam()`, and null-safe input initialization ensure optional fields stay clean (never submitting literal `"null"` strings) and handle comma-separated/JSON array & object inputs plus boolean `<select>` dropdowns.

### 6.2 Custom Agent Builder (`chatbot/custom_agents.py`)

Each Custom Agent acts as a strictly scoped persona (`name`, `role`, `icon`, `system_prompt`, `allowed_tools`, `model`, `temperature`, `max_iterations` `1..8`, `hitl_policy`):
- **Scope Enforcement:** Only `allowed_tools` schemas are sent to the LLM, and every requested tool call is double-checked against `allowed_set`. Unauthorized calls are blocked with `ERROR [SCOPE_VIOLATION]`.
- **3 HITL Policies (`_check_policy`):**
  - `read_only`: Blocks all write and destructive MCP tools as well as non-`GET` or HITL HTTP tools (`PERMISSION_DENIED` / `scope_blocked`).
  - `respect_destructive`: Allows read/non-destructive writes while pausing before `DESTRUCTIVE_TOOLS` or HITL-flagged presets/webhooks.
  - `always_confirm`: Pauses for explicit confirmation before **every** tool invocation (including safe reads).
- **Seeded Starter Agents (3):** `Weather Analyst` (`read_only`), `YouTube Scout` (`read_only`), `Workspace Dispatcher` (`respect_destructive`).
- **Hybrid Fallback & Loop Protection:** Handles `(APIConnectionError, APITimeoutError, APIStatusError)` by delegating to `_autonomous_scoped_execute` (respecting the exact same `allowed_tools` & `hitl_policy`), and synthesizes prior tool outputs via `_synthesize_traces_response()` if the LLM hits `max_iterations` or times out after earlier successful tool calls.

### 6.3 Visual DAG Workflow Engine (`chatbot/workflow_engine.py`)

Orchestrates multi-step pipelines combining agents, direct tools, conditional branching, and human approvals:

```mermaid
flowchart LR
    N1["Trigger (n1)<br/>Custom Fields"] --> N2["Agent Node (n2)<br/>Parallel Branch A"]
    N1 --> N3["Tool Node (n3)<br/>Parallel Branch B"]
    N2 --> N4["Condition Node (n4)<br/>contains / regex / status_equals"]
    N3 --> N4
    N4 -->|"TRUE port"| N5["HITL Gate (n5)<br/>Pause & Preview"]
    N5 -->|"Approve & Resume"| N6["Output Node (n6)<br/>Final Report"]
    N4 -->|"FALSE port"| N7["Output Node (n7)<br/>Fallback Notice"]
```

- **DAG Validation (`validate_workflow_graph`):** Enforces unique node IDs, valid node types (`trigger`, `agent`, `tool`, `condition`, `hitl`, `output`), self-loop prohibition, and acyclic topology using **Kahn's topological sort algorithm** both server-side and live client-side (`wouldCreateCycle` in `workflows.js`).
- **Wave-Based Parallel Runner (`_drive_dag`):** Groups unblocked nodes whose upstream dependencies have completed into ready waves executed concurrently via `asyncio.gather`. Nodes reachable only from inactive conditional ports transition automatically to `status="skipped"`.
- **Template Interpolation (`render_node_template`):** Recursively resolves `{{trigger.<key>}}`, `{{nodes.<id>.output}}` / `{{nodes.<id>.data}}`, and `{{prev.output}}` across strings, dicts, and nested JSON tool arguments.
- **5 Condition Evaluators (`_evaluate_condition`):** `contains`, `not_contains`, `regex` (case-insensitive), `status_equals`, and `always_true`.
- **Real-Time SSE Streaming (`stream_run_events`):** Emits an immediate `snapshot` followed by live `node_started`, `node_completed`, `node_skipped`, `node_failed`, `hitl_paused`, `run_completed`, `run_failed`, and `run_canceled` events with `: keepalive` heartbeats every `15.0s`.
- **HITL Pause & Resume:** Either an explicit `hitl` node, a destructive `tool` node, or an inner agent HITL pause saves pending state into SQLite (`workflow_runs.status = 'hitl_pending'`). `POST /api/workstation/workflow-runs/{run_id}/resume` resumes downstream DAG execution from the paused checkpoint or marks the run `canceled`.
- **Seeded Starter Workflows (2):**
  1. `wf-weather-youtube-email` (*Weather + Video Digest Emailer*): Parallel `Weather Analyst` + `YouTube Scout` -> HITL-gated `Workspace Dispatcher` email -> Final Digest.
  2. `wf-morning-briefing` (*Morning Weather & Inbox Briefing*): Parallel `preset_pune_weather` + `preset_unread_inbox` -> Briefing Report.

---

## 7. SQLite Persistence Schema (`data/mcp_sessions.db`)

Managed by `SQLiteSessionStore` and `WorkstationStore` in `chatbot/memory.py` across **8 tables**:

| Table | Primary Key | Stored JSON / Relational Columns | Purpose |
|---|---|---|---|
| `sessions` | `session_id` | `history_json`, `updated_at` | Full multi-turn conversation history per chat session |
| `tool_audit_logs` | `id` (auto) | `session_id`, `tool_name`, `args_json`, `status` (`executed`/`hitl_pending`/`error`), `created_at` | Audit trail across Chat, Tool Studio, Agent runs, and Workflow runs |
| `workstation_meta` | `key` | `value` | One-time starter seeding flags (`seeded_tools_v1`, `seeded_agents_v1`, `seeded_workflows_v1`) |
| `tool_presets` | `id` | `name` (UNIQUE), `display_name`, `description`, `base_tool_name`, `default_args_json`, `locked_fields_json`, `requires_hitl`, `created_at`, `updated_at` | Parameter-locked reusable MCP presets |
| `custom_http_tools` | `id` | `name` (UNIQUE), `display_name`, `description`, `method`, `url_template`, `headers_json`, `body_template`, `parameters_schema_json`, `requires_hitl`, `timeout_seconds`, `created_at`, `updated_at` | User-defined REST API / webhook tools |
| `custom_agents` | `id` | `name`, `role`, `icon`, `accent`, `system_prompt`, `allowed_tools_json`, `model`, `temperature`, `max_iterations`, `hitl_policy`, `created_at`, `updated_at` | Scoped AI agent configurations |
| `workflows` | `id` | `name`, `description`, `graph_json`, `trigger_config_json`, `created_at`, `updated_at` | Visual workflow DAG node/edge definitions |
| `workflow_runs` | `id` | `workflow_id`, `status`, `trigger_input_json`, `node_outputs_json`, `pending_hitl_json`, `trace_json`, `error_message`, `started_at`, `updated_at`, `completed_at` | Live & historical DAG execution state & HITL checkpoints |

---

## 8. REST & SSE HTTP API Reference

All routes are served from `chatbot/app.py` with `disable_static_cache` middleware forcing `Cache-Control: no-store, no-cache, must-revalidate, max-age=0` on `/` and `/static/*`.

| Area | Method & Endpoint | Description |
|---|---|---|
| **Core & Chat** | `GET /` | Serves Cadence Studio SPA (`chatbot/static/index.html`) |
| | `GET /api/health` | Returns `status`, `version` (`2.6.0`), `llm_online` (1s `/models` probe), `llm_base_url`, `tools_count`, `timezone` |
| | `GET /api/tools` | Lists OpenAI-formatted FastMCP schemas |
| | `GET /api/sessions/{session_id}/history` | Retrieves visible user/assistant chat history |
| | `POST /api/chat` | Handles `/workflows` & `/workflow <name/id> ...` commands or routes through 3-layer guardrailed ReAct agent |
| | `POST /api/hitl/respond` | Resolves pending chat tool calls (`confirmed_executed` / `canceled`) or paused chat-triggered `workflow_resume` runs |
| **Tool Studio** | `GET /api/workstation/tools` | Returns `{mcp_tools, presets, http_tools, summary}` |
| | `POST /api/workstation/tools/presets` | Creates a new parameterized preset |
| | `PUT /api/workstation/tools/presets/{preset_id}` | Updates an existing preset |
| | `DELETE /api/workstation/tools/presets/{preset_id}` | Deletes a preset |
| | `POST /api/workstation/tools/http` | Creates a custom HTTP/Webhook tool |
| | `PUT /api/workstation/tools/http/{tool_id}` | Updates a custom HTTP/Webhook tool |
| | `DELETE /api/workstation/tools/http/{tool_id}` | Deletes a custom HTTP/Webhook tool |
| | `POST /api/workstation/tools/test` | Executes any MCP tool, preset, or HTTP tool live (enforcing HITL unless `confirm_destructive=true`) |
| **Agent Builder** | `GET /api/workstation/agents` | Lists all saved custom agents |
| | `POST /api/workstation/agents` | Validates tool allowlist & saves new custom agent |
| | `PUT /api/workstation/agents/{agent_id}` | Updates custom agent configuration |
| | `DELETE /api/workstation/agents/{agent_id}` | Deletes custom agent |
| | `POST /api/workstation/agents/{agent_id}/test` | Executes scoped sandbox run (optional `upstream_context`, `confirm_destructive`) |
| **Workflows** | `GET /api/workstation/workflows` | Lists all saved workflow DAGs |
| | `POST /api/workstation/workflows` | Validates Kahn DAG & agent/tool references, creates workflow |
| | `PUT /api/workstation/workflows/{wf_id}` | Updates & validates workflow graph |
| | `DELETE /api/workstation/workflows/{wf_id}` | Deletes workflow & cascades `workflow_runs` |
| | `GET /api/workstation/workflows/{wf_id}/runs` | Lists recent runs (`limit=1..50`) |
| | `POST /api/workstation/workflows/{wf_id}/run` | Starts run asynchronously (`wait=false` for SSE) or awaits completion (`wait=true`) |
| | `GET /api/workstation/workflow-runs/{run_id}` | Returns snapshot of node outputs, traces, & HITL state |
| | `GET /api/workstation/workflow-runs/{run_id}/stream` | Server-Sent Events (`text/event-stream`) live progress stream |
| | `POST /api/workstation/workflow-runs/{run_id}/resume` | Approves or cancels a paused `hitl_pending` run |

---

## 9. 16:9 UI Design System & Frontend Architecture

- **Zero-Gradient Monochrome Palette (`chatbot/static/styles.css`):**
  - **Light Mode (`[data-theme="light"]`, default):** `#EEEAD7` (`--bg-canvas` cream), `#F8F5EA` / `#E5E1CE` raised cream-sage cards, `#2D0000` (`--text-primary` oxblood black), `#757D6F` (`--text-muted` & active sage borders), and `#6D0808` (`--accent`, user bubbles, primary actions, danger badge).
  - **Dark Mode (`[data-theme="dark"]`):** `#222831` (`--bg-canvas` deep charcoal slate), `#393E46` (`--md-surface-container` elevated slate cards), `#948979` (`--text-muted` warm stone taupe), and `#DFD0B8` (`--text-primary` & high-contrast warm sand buttons).
- **Widescreen 16:9 Ergonomics (`chatbot/static/index.html`):**
  - Collapsible left rail (`244px` <-> `72px` `.sidebar-shell.collapsed`), unified single-row top bar with inline `#ws-header-tabs`, wide `max-w-6xl` chat layout with 3-column YouTube card grids, 12-column Tool Studio & Agent Builder splits, and a horizontal **3-column Workflow Workbench** (`lg:col-span-6` Canvas + `lg:col-span-3` Synchronized Steps + `lg:col-span-3` Config/Live Run).
- **Launcher (`run.py`):** Probes ports starting at `8000` (`find_available_port`), polls `/api/health` in a background thread before opening `http://127.0.0.1:<port>/?v=<boot_token>`, and activates Uvicorn reload watching `chatbot/` and `mcp_server/`.

---

## 10. Launcher & Automated Testing

### Starting the App
```powershell
python run.py
```

### Generating / Refreshing Google OAuth Tokens
```powershell
python scripts/generate_token.py
```

### Automated Test Suite (33 Offline Unit & FastAPI Integration Tests)
```powershell
python -m pytest tests/test_chat_workflows.py tests/test_workflows.py tests/test_custom_agents.py tests/test_tool_studio.py tests/test_tools.py tests/test_guardrails.py -v
```
*(Optional live external OAuth/API chain test: `pytest tests/test_direct_chain.py`; batch evaluation runner: `python tests/run_eval.py`.)*
