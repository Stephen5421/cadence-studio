import json
import time
import sqlite3
from pathlib import Path
from typing import Any, Dict, List, Optional


class SQLiteSessionStore:
    """Lightweight SQLite persistence for chat session histories and MCP tool audit logs."""
    def __init__(self, db_path: Optional[Path] = None):
        default_path = Path(__file__).resolve().parent.parent / "data" / "mcp_sessions.db"
        self.db_path = db_path or default_path
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self._init_db()

    def _connect(self) -> sqlite3.Connection:
        conn = sqlite3.connect(str(self.db_path))
        conn.row_factory = sqlite3.Row
        return conn

    def _init_db(self) -> None:
        with self._connect() as conn:
            conn.execute("""
                CREATE TABLE IF NOT EXISTS sessions (
                    session_id TEXT PRIMARY KEY,
                    history_json TEXT NOT NULL,
                    updated_at REAL NOT NULL
                )
            """)
            conn.execute("""
                CREATE TABLE IF NOT EXISTS tool_audit_logs (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    session_id TEXT NOT NULL,
                    tool_name TEXT NOT NULL,
                    args_json TEXT NOT NULL,
                    status TEXT NOT NULL,
                    created_at REAL NOT NULL
                )
            """)

    def load_history(self, session_id: str) -> List[Dict[str, Any]]:
        with self._connect() as conn:
            row = conn.execute(
                "SELECT history_json FROM sessions WHERE session_id = ?",
                (session_id,)
            ).fetchone()
            if not row:
                return []
            try:
                return json.loads(row["history_json"])
            except Exception:
                return []

    def save_history(self, session_id: str, history: List[Dict[str, Any]]) -> None:
        serialized = json.dumps(history, default=str)
        with self._connect() as conn:
            conn.execute(
                """
                INSERT INTO sessions (session_id, history_json, updated_at)
                VALUES (?, ?, ?)
                ON CONFLICT(session_id) DO UPDATE SET
                    history_json = excluded.history_json,
                    updated_at = excluded.updated_at
                """,
                (session_id, serialized, time.time())
            )

    def log_tool_traces(self, session_id: str, traces: List[Dict[str, Any]]) -> None:
        if not traces:
            return
        now = time.time()
        with self._connect() as conn:
            for t in traces:
                status = "hitl_pending" if t.get("hitl") else ("error" if t.get("error") else "executed")
                conn.execute(
                    """
                    INSERT INTO tool_audit_logs (session_id, tool_name, args_json, status, created_at)
                    VALUES (?, ?, ?, ?, ?)
                    """,
                    (
                        session_id,
                        t.get("tool", "unknown"),
                        json.dumps(t.get("args", {}), default=str),
                        status,
                        now
                    )
                )


class WorkstationStore:
    """SQLite persistence for Tool Presets, Custom HTTP Tools, Custom Agents, Workflows, and Run Logs."""
    def __init__(self, db_path: Optional[Path] = None):
        default_path = Path(__file__).resolve().parent.parent / "data" / "mcp_sessions.db"
        self.db_path = db_path or default_path
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self._init_db()
        self._seed_defaults()
        self._seed_default_agents()
        self._seed_default_workflows()

    def _connect(self) -> sqlite3.Connection:
        conn = sqlite3.connect(str(self.db_path))
        conn.row_factory = sqlite3.Row
        return conn

    def _init_db(self) -> None:
        with self._connect() as conn:
            conn.execute("""
                CREATE TABLE IF NOT EXISTS workstation_meta (
                    key TEXT PRIMARY KEY,
                    value TEXT NOT NULL
                )
            """)
            conn.execute("""
                CREATE TABLE IF NOT EXISTS tool_presets (
                    id TEXT PRIMARY KEY,
                    name TEXT UNIQUE NOT NULL,
                    display_name TEXT NOT NULL,
                    description TEXT NOT NULL,
                    base_tool_name TEXT NOT NULL,
                    default_args_json TEXT NOT NULL,
                    locked_fields_json TEXT NOT NULL,
                    requires_hitl INTEGER NOT NULL DEFAULT 0,
                    created_at REAL NOT NULL,
                    updated_at REAL NOT NULL
                )
            """)
            conn.execute("""
                CREATE TABLE IF NOT EXISTS custom_http_tools (
                    id TEXT PRIMARY KEY,
                    name TEXT UNIQUE NOT NULL,
                    display_name TEXT NOT NULL,
                    description TEXT NOT NULL,
                    method TEXT NOT NULL,
                    url_template TEXT NOT NULL,
                    headers_json TEXT NOT NULL,
                    body_template TEXT NOT NULL,
                    parameters_schema_json TEXT NOT NULL,
                    requires_hitl INTEGER NOT NULL DEFAULT 0,
                    timeout_seconds REAL NOT NULL DEFAULT 10.0,
                    created_at REAL NOT NULL,
                    updated_at REAL NOT NULL
                )
            """)
            conn.execute("""
                CREATE TABLE IF NOT EXISTS custom_agents (
                    id TEXT PRIMARY KEY,
                    name TEXT NOT NULL,
                    role TEXT NOT NULL,
                    icon TEXT NOT NULL,
                    accent TEXT NOT NULL,
                    system_prompt TEXT NOT NULL,
                    allowed_tools_json TEXT NOT NULL,
                    model TEXT NOT NULL,
                    temperature REAL NOT NULL DEFAULT 0.0,
                    max_iterations INTEGER NOT NULL DEFAULT 5,
                    hitl_policy TEXT NOT NULL DEFAULT 'respect_destructive',
                    created_at REAL NOT NULL,
                    updated_at REAL NOT NULL
                )
            """)
            conn.execute("""
                CREATE TABLE IF NOT EXISTS workflows (
                    id TEXT PRIMARY KEY,
                    name TEXT NOT NULL,
                    description TEXT NOT NULL,
                    graph_json TEXT NOT NULL,
                    trigger_config_json TEXT NOT NULL,
                    created_at REAL NOT NULL,
                    updated_at REAL NOT NULL
                )
            """)
            conn.execute("""
                CREATE TABLE IF NOT EXISTS workflow_runs (
                    id TEXT PRIMARY KEY,
                    workflow_id TEXT NOT NULL,
                    status TEXT NOT NULL,
                    trigger_input_json TEXT NOT NULL,
                    node_outputs_json TEXT NOT NULL,
                    pending_hitl_json TEXT,
                    trace_json TEXT NOT NULL,
                    error_message TEXT,
                    started_at REAL NOT NULL,
                    updated_at REAL NOT NULL,
                    completed_at REAL
                )
            """)

    def _seed_defaults(self) -> None:
        """Seed starter tool presets exactly once on first initialization."""
        with self._connect() as conn:
            seeded = conn.execute(
                "SELECT value FROM workstation_meta WHERE key = 'seeded_tools_v1'"
            ).fetchone()
            if seeded:
                return

            now = time.time()
            starter_presets = [
                (
                    "preset-pune-weather",
                    "preset_pune_weather",
                    "Pune Live Weather",
                    "Fetch live current weather conditions specifically for Pune without needing location arguments.",
                    "weather_get_current",
                    json.dumps({"location": "Pune"}),
                    json.dumps(["location"]),
                    0,
                    now,
                    now,
                ),
                (
                    "preset-unread-mail",
                    "preset_unread_inbox",
                    "Unread Inbox Digest",
                    "Fetch up to 5 unread messages from Gmail inbox.",
                    "gmail_search_messages",
                    json.dumps({"query": "is:unread", "max_results": 5}),
                    json.dumps(["query"]),
                    0,
                    now,
                    now,
                ),
            ]
            for row in starter_presets:
                conn.execute(
                    """
                    INSERT OR IGNORE INTO tool_presets (
                        id, name, display_name, description, base_tool_name,
                        default_args_json, locked_fields_json, requires_hitl,
                        created_at, updated_at
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    row,
                )

            conn.execute(
                "INSERT OR REPLACE INTO workstation_meta (key, value) VALUES ('seeded_tools_v1', '1')"
            )

    @staticmethod
    def _preset_row_to_dict(row: sqlite3.Row) -> Dict[str, Any]:
        return {
            "id": row["id"],
            "name": row["name"],
            "display_name": row["display_name"],
            "description": row["description"],
            "base_tool_name": row["base_tool_name"],
            "default_args": json.loads(row["default_args_json"]),
            "locked_fields": json.loads(row["locked_fields_json"]),
            "requires_hitl": bool(row["requires_hitl"]),
            "created_at": row["created_at"],
            "updated_at": row["updated_at"],
        }

    @staticmethod
    def _http_row_to_dict(row: sqlite3.Row) -> Dict[str, Any]:
        return {
            "id": row["id"],
            "name": row["name"],
            "display_name": row["display_name"],
            "description": row["description"],
            "method": row["method"],
            "url_template": row["url_template"],
            "headers": json.loads(row["headers_json"]),
            "body_template": row["body_template"],
            "parameters_schema": json.loads(row["parameters_schema_json"]),
            "requires_hitl": bool(row["requires_hitl"]),
            "timeout_seconds": row["timeout_seconds"],
            "created_at": row["created_at"],
            "updated_at": row["updated_at"],
        }

    # ── Tool Presets CRUD ──
    def list_presets(self) -> List[Dict[str, Any]]:
        with self._connect() as conn:
            rows = conn.execute("SELECT * FROM tool_presets ORDER BY created_at DESC").fetchall()
            return [self._preset_row_to_dict(r) for r in rows]

    def get_preset(self, preset_id: str) -> Optional[Dict[str, Any]]:
        with self._connect() as conn:
            row = conn.execute(
                "SELECT * FROM tool_presets WHERE id = ? OR name = ?",
                (preset_id, preset_id),
            ).fetchone()
            return self._preset_row_to_dict(row) if row else None

    def save_preset(self, data: Dict[str, Any]) -> Dict[str, Any]:
        now = time.time()
        preset_id = data["id"]
        with self._connect() as conn:
            existing = conn.execute("SELECT created_at FROM tool_presets WHERE id = ?", (preset_id,)).fetchone()
            created_at = existing["created_at"] if existing else now
            conn.execute(
                """
                INSERT INTO tool_presets (
                    id, name, display_name, description, base_tool_name,
                    default_args_json, locked_fields_json, requires_hitl,
                    created_at, updated_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(id) DO UPDATE SET
                    name = excluded.name,
                    display_name = excluded.display_name,
                    description = excluded.description,
                    base_tool_name = excluded.base_tool_name,
                    default_args_json = excluded.default_args_json,
                    locked_fields_json = excluded.locked_fields_json,
                    requires_hitl = excluded.requires_hitl,
                    updated_at = excluded.updated_at
                """,
                (
                    preset_id,
                    data["name"],
                    data["display_name"],
                    data["description"],
                    data["base_tool_name"],
                    json.dumps(data.get("default_args", {})),
                    json.dumps(data.get("locked_fields", [])),
                    1 if data.get("requires_hitl") else 0,
                    created_at,
                    now,
                ),
            )
        return self.get_preset(preset_id)  # type: ignore

    def delete_preset(self, preset_id: str) -> bool:
        with self._connect() as conn:
            cur = conn.execute("DELETE FROM tool_presets WHERE id = ?", (preset_id,))
            return cur.rowcount > 0

    # ── Custom HTTP Tools CRUD ──
    def list_http_tools(self) -> List[Dict[str, Any]]:
        with self._connect() as conn:
            rows = conn.execute("SELECT * FROM custom_http_tools ORDER BY created_at DESC").fetchall()
            return [self._http_row_to_dict(r) for r in rows]

    def get_http_tool(self, tool_id: str) -> Optional[Dict[str, Any]]:
        with self._connect() as conn:
            row = conn.execute(
                "SELECT * FROM custom_http_tools WHERE id = ? OR name = ?",
                (tool_id, tool_id),
            ).fetchone()
            return self._http_row_to_dict(row) if row else None

    def save_http_tool(self, data: Dict[str, Any]) -> Dict[str, Any]:
        now = time.time()
        tool_id = data["id"]
        with self._connect() as conn:
            existing = conn.execute("SELECT created_at FROM custom_http_tools WHERE id = ?", (tool_id,)).fetchone()
            created_at = existing["created_at"] if existing else now
            conn.execute(
                """
                INSERT INTO custom_http_tools (
                    id, name, display_name, description, method,
                    url_template, headers_json, body_template,
                    parameters_schema_json, requires_hitl, timeout_seconds,
                    created_at, updated_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(id) DO UPDATE SET
                    name = excluded.name,
                    display_name = excluded.display_name,
                    description = excluded.description,
                    method = excluded.method,
                    url_template = excluded.url_template,
                    headers_json = excluded.headers_json,
                    body_template = excluded.body_template,
                    parameters_schema_json = excluded.parameters_schema_json,
                    requires_hitl = excluded.requires_hitl,
                    timeout_seconds = excluded.timeout_seconds,
                    updated_at = excluded.updated_at
                """,
                (
                    tool_id,
                    data["name"],
                    data["display_name"],
                    data["description"],
                    data["method"].upper(),
                    data["url_template"],
                    json.dumps(data.get("headers", {})),
                    data.get("body_template", ""),
                    json.dumps(data.get("parameters_schema", {"type": "object", "properties": {}, "required": []})),
                    1 if data.get("requires_hitl") else 0,
                    float(data.get("timeout_seconds", 10.0)),
                    created_at,
                    now,
                ),
            )
        return self.get_http_tool(tool_id)  # type: ignore

    def delete_http_tool(self, tool_id: str) -> bool:
        with self._connect() as conn:
            cur = conn.execute("DELETE FROM custom_http_tools WHERE id = ?", (tool_id,))
            return cur.rowcount > 0

    # ── Custom Agents CRUD ──
    def _seed_default_agents(self) -> None:
        """Seed 3 starter scoped agents once on first initialization."""
        with self._connect() as conn:
            seeded = conn.execute(
                "SELECT value FROM workstation_meta WHERE key = 'seeded_agents_v1'"
            ).fetchone()
            if seeded:
                return

            now = time.time()
            starters = [
                (
                    "agent-weather-analyst",
                    "Weather Analyst",
                    "Live Weather & 5-Day Forecast Specialist",
                    "fa-solid fa-cloud-sun",
                    "cyan",
                    "You are a precision meteorological assistant. Use only weather tools to fetch real-time conditions and multi-day forecasts, and format outputs cleanly in Markdown tables.",
                    json.dumps(["weather_get_current", "weather_get_forecast", "preset_pune_weather"]),
                    "auto",
                    0.0,
                    4,
                    "read_only",
                    now,
                    now,
                ),
                (
                    "agent-youtube-scout",
                    "YouTube Scout",
                    "Video Discovery & Engagement Researcher",
                    "fa-brands fa-youtube",
                    "rose",
                    "You find the best official YouTube videos, inspect metadata and top comments, and always return clickable Watch URLs cleanly.",
                    json.dumps(["youtube_search_videos", "youtube_get_video_details", "youtube_get_video_comments"]),
                    "auto",
                    0.0,
                    4,
                    "read_only",
                    now,
                    now,
                ),
                (
                    "agent-workspace-dispatcher",
                    "Workspace Dispatcher",
                    "Email Composer, Sheet Logger & Scheduler",
                    "fa-solid fa-paper-plane",
                    "emerald",
                    "You synthesize upstream reports into polished Gmail messages, log records to Google Sheets, or schedule Calendar meetings while respecting HITL confirmations.",
                    json.dumps(["gmail_search_messages", "gmail_create_draft", "gmail_send_email", "sheets_append_rows", "calendar_create_event"]),
                    "auto",
                    0.0,
                    5,
                    "respect_destructive",
                    now,
                    now,
                ),
            ]
            for row in starters:
                conn.execute(
                    """
                    INSERT OR IGNORE INTO custom_agents (
                        id, name, role, icon, accent, system_prompt,
                        allowed_tools_json, model, temperature, max_iterations,
                        hitl_policy, created_at, updated_at
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    row,
                )
            conn.execute(
                "INSERT OR REPLACE INTO workstation_meta (key, value) VALUES ('seeded_agents_v1', '1')"
            )

    @staticmethod
    def _agent_row_to_dict(row: sqlite3.Row) -> Dict[str, Any]:
        return {
            "id": row["id"],
            "name": row["name"],
            "role": row["role"],
            "icon": row["icon"],
            "accent": row["accent"],
            "system_prompt": row["system_prompt"],
            "allowed_tools": json.loads(row["allowed_tools_json"]),
            "model": row["model"],
            "temperature": row["temperature"],
            "max_iterations": row["max_iterations"],
            "hitl_policy": row["hitl_policy"],
            "created_at": row["created_at"],
            "updated_at": row["updated_at"],
        }

    def list_agents(self) -> List[Dict[str, Any]]:
        with self._connect() as conn:
            rows = conn.execute("SELECT * FROM custom_agents ORDER BY created_at DESC").fetchall()
            return [self._agent_row_to_dict(r) for r in rows]

    def get_agent(self, agent_id_or_name: str) -> Optional[Dict[str, Any]]:
        with self._connect() as conn:
            row = conn.execute(
                "SELECT * FROM custom_agents WHERE id = ? OR LOWER(name) = LOWER(?)",
                (agent_id_or_name, agent_id_or_name),
            ).fetchone()
            return self._agent_row_to_dict(row) if row else None

    def save_agent(self, data: Dict[str, Any]) -> Dict[str, Any]:
        now = time.time()
        agent_id = data["id"]
        with self._connect() as conn:
            existing = conn.execute("SELECT created_at FROM custom_agents WHERE id = ?", (agent_id,)).fetchone()
            created_at = existing["created_at"] if existing else now
            conn.execute(
                """
                INSERT INTO custom_agents (
                    id, name, role, icon, accent, system_prompt,
                    allowed_tools_json, model, temperature, max_iterations,
                    hitl_policy, created_at, updated_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(id) DO UPDATE SET
                    name = excluded.name,
                    role = excluded.role,
                    icon = excluded.icon,
                    accent = excluded.accent,
                    system_prompt = excluded.system_prompt,
                    allowed_tools_json = excluded.allowed_tools_json,
                    model = excluded.model,
                    temperature = excluded.temperature,
                    max_iterations = excluded.max_iterations,
                    hitl_policy = excluded.hitl_policy,
                    updated_at = excluded.updated_at
                """,
                (
                    agent_id,
                    data["name"],
                    data["role"],
                    data.get("icon", "fa-solid fa-robot"),
                    data.get("accent", "blue"),
                    data["system_prompt"],
                    json.dumps(data.get("allowed_tools", [])),
                    data.get("model", "auto"),
                    float(data.get("temperature", 0.0)),
                    int(data.get("max_iterations", 5)),
                    data.get("hitl_policy", "respect_destructive"),
                    created_at,
                    now,
                ),
            )
        return self.get_agent(agent_id)  # type: ignore

    def delete_agent(self, agent_id: str) -> bool:
        with self._connect() as conn:
            cur = conn.execute("DELETE FROM custom_agents WHERE id = ?", (agent_id,))
            return cur.rowcount > 0

    # ── Workflows & Runs CRUD ──
    def _seed_default_workflows(self) -> None:
        """Seed 2 starter workflows once on first initialization."""
        with self._connect() as conn:
            seeded = conn.execute(
                "SELECT value FROM workstation_meta WHERE key = 'seeded_workflows_v1'"
            ).fetchone()
            if seeded:
                return

            now = time.time()
            wf1_graph = {
                "nodes": [
                    {
                        "id": "n1",
                        "type": "trigger",
                        "label": "Workflow Input",
                        "x": 40,
                        "y": 140,
                        "config": {
                            "fields": [
                                {"key": "city", "label": "City", "default": "Pune"},
                                {"key": "topic", "label": "YouTube Topic", "default": "WWE Official"},
                                {"key": "recipient_email", "label": "Recipient Email", "default": "user@example.com"},
                            ]
                        },
                    },
                    {
                        "id": "n2",
                        "type": "agent",
                        "label": "Weather Check",
                        "x": 310,
                        "y": 40,
                        "config": {
                            "agent_id": "agent-weather-analyst",
                            "prompt": "What is the current weather in {{trigger.city}}?",
                        },
                    },
                    {
                        "id": "n3",
                        "type": "agent",
                        "label": "Video Finder",
                        "x": 310,
                        "y": 240,
                        "config": {
                            "agent_id": "agent-youtube-scout",
                            "prompt": "Find the latest {{trigger.topic}} video on YouTube.",
                        },
                    },
                    {
                        "id": "n4",
                        "type": "agent",
                        "label": "Email Dispatcher",
                        "x": 600,
                        "y": 140,
                        "config": {
                            "agent_id": "agent-workspace-dispatcher",
                            "prompt": "Send email to {{trigger.recipient_email}} with this update:\n\n{{nodes.n2.output}}\n\n{{nodes.n3.output}}",
                        },
                    },
                    {
                        "id": "n5",
                        "type": "output",
                        "label": "Final Digest",
                        "x": 880,
                        "y": 140,
                        "config": {
                            "template": "### Workflow Digest\n\n{{nodes.n2.output}}\n\n{{nodes.n3.output}}\n\n---\n{{nodes.n4.output}}",
                        },
                    },
                ],
                "edges": [
                    {"id": "e1", "source": "n1", "target": "n2", "source_port": "out"},
                    {"id": "e2", "source": "n1", "target": "n3", "source_port": "out"},
                    {"id": "e3", "source": "n2", "target": "n4", "source_port": "out"},
                    {"id": "e4", "source": "n3", "target": "n4", "source_port": "out"},
                    {"id": "e5", "source": "n4", "target": "n5", "source_port": "out"},
                ],
            }

            wf2_graph = {
                "nodes": [
                    {
                        "id": "m1",
                        "type": "trigger",
                        "label": "Daily Trigger",
                        "x": 40,
                        "y": 130,
                        "config": {
                            "fields": [{"key": "input", "label": "Optional Note", "default": "Morning Briefing"}]
                        },
                    },
                    {
                        "id": "m2",
                        "type": "tool",
                        "label": "Pune Weather",
                        "x": 320,
                        "y": 40,
                        "config": {"tool_name": "preset_pune_weather", "arguments": {}},
                    },
                    {
                        "id": "m3",
                        "type": "tool",
                        "label": "Unread Emails",
                        "x": 320,
                        "y": 220,
                        "config": {"tool_name": "preset_unread_inbox", "arguments": {}},
                    },
                    {
                        "id": "m4",
                        "type": "output",
                        "label": "Briefing Report",
                        "x": 620,
                        "y": 130,
                        "config": {
                            "template": "### {{trigger.input}}\n\n**Weather Snapshot:**\n{{nodes.m2.output}}\n\n**Inbox Snapshot:**\n{{nodes.m3.output}}",
                        },
                    },
                ],
                "edges": [
                    {"id": "me1", "source": "m1", "target": "m2", "source_port": "out"},
                    {"id": "me2", "source": "m1", "target": "m3", "source_port": "out"},
                    {"id": "me3", "source": "m2", "target": "m4", "source_port": "out"},
                    {"id": "me4", "source": "m3", "target": "m4", "source_port": "out"},
                ],
            }

            starters = [
                (
                    "wf-weather-youtube-email",
                    "Weather + Video Digest Emailer",
                    "Runs Weather Analyst & YouTube Scout in parallel, then sends a HITL-approved email via Workspace Dispatcher.",
                    json.dumps(wf1_graph),
                    json.dumps({"mode": "manual"}),
                    now,
                    now,
                ),
                (
                    "wf-morning-briefing",
                    "Morning Weather & Inbox Briefing",
                    "Parallel tool pipeline combining Pune Live Weather and Unread Inbox Digest into a concise briefing.",
                    json.dumps(wf2_graph),
                    json.dumps({"mode": "manual"}),
                    now,
                    now,
                ),
            ]
            for row in starters:
                conn.execute(
                    """
                    INSERT OR IGNORE INTO workflows (
                        id, name, description, graph_json, trigger_config_json, created_at, updated_at
                    ) VALUES (?, ?, ?, ?, ?, ?, ?)
                    """,
                    row,
                )
            conn.execute(
                "INSERT OR REPLACE INTO workstation_meta (key, value) VALUES ('seeded_workflows_v1', '1')"
            )

    @staticmethod
    def _workflow_row_to_dict(row: sqlite3.Row) -> Dict[str, Any]:
        return {
            "id": row["id"],
            "name": row["name"],
            "description": row["description"],
            "graph": json.loads(row["graph_json"]),
            "trigger_config": json.loads(row["trigger_config_json"]),
            "created_at": row["created_at"],
            "updated_at": row["updated_at"],
        }

    @staticmethod
    def _run_row_to_dict(row: sqlite3.Row) -> Dict[str, Any]:
        return {
            "id": row["id"],
            "workflow_id": row["workflow_id"],
            "status": row["status"],
            "trigger_input": json.loads(row["trigger_input_json"]),
            "node_outputs": json.loads(row["node_outputs_json"]),
            "pending_hitl": json.loads(row["pending_hitl_json"]) if row["pending_hitl_json"] else None,
            "trace": json.loads(row["trace_json"]),
            "error_message": row["error_message"],
            "started_at": row["started_at"],
            "updated_at": row["updated_at"],
            "completed_at": row["completed_at"],
        }

    def list_workflows(self) -> List[Dict[str, Any]]:
        with self._connect() as conn:
            rows = conn.execute("SELECT * FROM workflows ORDER BY created_at DESC").fetchall()
            return [self._workflow_row_to_dict(r) for r in rows]

    def get_workflow(self, wf_id_or_name: str) -> Optional[Dict[str, Any]]:
        with self._connect() as conn:
            row = conn.execute(
                "SELECT * FROM workflows WHERE id = ? OR LOWER(name) = LOWER(?)",
                (wf_id_or_name, wf_id_or_name),
            ).fetchone()
            return self._workflow_row_to_dict(row) if row else None

    def save_workflow(self, data: Dict[str, Any]) -> Dict[str, Any]:
        now = time.time()
        wf_id = data["id"]
        with self._connect() as conn:
            existing = conn.execute("SELECT created_at FROM workflows WHERE id = ?", (wf_id,)).fetchone()
            created_at = existing["created_at"] if existing else now
            conn.execute(
                """
                INSERT INTO workflows (
                    id, name, description, graph_json, trigger_config_json, created_at, updated_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(id) DO UPDATE SET
                    name = excluded.name,
                    description = excluded.description,
                    graph_json = excluded.graph_json,
                    trigger_config_json = excluded.trigger_config_json,
                    updated_at = excluded.updated_at
                """,
                (
                    wf_id,
                    data["name"],
                    data["description"],
                    json.dumps(data.get("graph", {"nodes": [], "edges": []})),
                    json.dumps(data.get("trigger_config", {"mode": "manual"})),
                    created_at,
                    now,
                ),
            )
        return self.get_workflow(wf_id)  # type: ignore

    def delete_workflow(self, wf_id: str) -> bool:
        with self._connect() as conn:
            conn.execute("DELETE FROM workflow_runs WHERE workflow_id = ?", (wf_id,))
            cur = conn.execute("DELETE FROM workflows WHERE id = ?", (wf_id,))
            return cur.rowcount > 0

    def save_workflow_run(self, data: Dict[str, Any]) -> Dict[str, Any]:
        now = time.time()
        run_id = data["id"]
        with self._connect() as conn:
            conn.execute(
                """
                INSERT INTO workflow_runs (
                    id, workflow_id, status, trigger_input_json, node_outputs_json,
                    pending_hitl_json, trace_json, error_message, started_at, updated_at, completed_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(id) DO UPDATE SET
                    status = excluded.status,
                    trigger_input_json = excluded.trigger_input_json,
                    node_outputs_json = excluded.node_outputs_json,
                    pending_hitl_json = excluded.pending_hitl_json,
                    trace_json = excluded.trace_json,
                    error_message = excluded.error_message,
                    updated_at = excluded.updated_at,
                    completed_at = excluded.completed_at
                """,
                (
                    run_id,
                    data["workflow_id"],
                    data["status"],
                    json.dumps(data.get("trigger_input", {}), default=str),
                    json.dumps(data.get("node_outputs", {}), default=str),
                    json.dumps(data["pending_hitl"], default=str) if data.get("pending_hitl") else None,
                    json.dumps(data.get("trace", []), default=str),
                    data.get("error_message"),
                    data.get("started_at", now),
                    now,
                    data.get("completed_at"),
                ),
            )
        return self.get_workflow_run(run_id)  # type: ignore

    def get_workflow_run(self, run_id: str) -> Optional[Dict[str, Any]]:
        with self._connect() as conn:
            row = conn.execute("SELECT * FROM workflow_runs WHERE id = ?", (run_id,)).fetchone()
            return self._run_row_to_dict(row) if row else None

    def list_workflow_runs(self, workflow_id: Optional[str] = None, limit: int = 15) -> List[Dict[str, Any]]:
        with self._connect() as conn:
            if workflow_id:
                rows = conn.execute(
                    "SELECT * FROM workflow_runs WHERE workflow_id = ? ORDER BY started_at DESC LIMIT ?",
                    (workflow_id, limit),
                ).fetchall()
            else:
                rows = conn.execute(
                    "SELECT * FROM workflow_runs ORDER BY started_at DESC LIMIT ?",
                    (limit,),
                ).fetchall()
            return [self._run_row_to_dict(r) for r in rows]
