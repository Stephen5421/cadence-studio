import copy
import json
import os
import re
import time
import urllib.parse
import uuid
from typing import Any, Dict, List, Optional, Tuple

import httpx
from pydantic import BaseModel, Field

from chatbot.client import MCPClient
from chatbot.guardrails import DESTRUCTIVE_TOOLS
from chatbot.memory import WorkstationStore

RESERVED_APP_PREFIXES = ("youtube_", "sheets_", "gmail_", "calendar_", "weather_")
VALID_TOOL_SLUG = re.compile(r"^[a-z][a-z0-9_]{2,60}$")
ALLOWED_HTTP_METHODS = {"GET", "POST", "PUT", "PATCH", "DELETE"}
BLOCKED_METADATA_HOSTS = {"169.254.169.254", "metadata.google.internal", "metadata"}
TEMPLATE_VAR_RE = re.compile(r"\{\{\s*([a-zA-Z0-9_.-]+)\s*\}\}")
WRITE_TOOL_HINTS = ("create", "append", "update", "add", "modify", "reply", "send", "delete", "clear")


class ToolPresetPayload(BaseModel):
    """Validated payload for creating or updating a parameterized MCP tool preset."""
    id: Optional[str] = None
    name: str = Field(..., min_length=3, max_length=60)
    display_name: str = Field(..., min_length=2, max_length=80)
    description: str = Field(..., min_length=4, max_length=500)
    base_tool_name: str = Field(..., min_length=3, max_length=80)
    default_args: Dict[str, Any] = Field(default_factory=dict)
    locked_fields: List[str] = Field(default_factory=list)
    requires_hitl: bool = False


class CustomHTTPToolPayload(BaseModel):
    """Validated payload for creating or updating a custom REST/Webhook tool."""
    id: Optional[str] = None
    name: str = Field(..., min_length=3, max_length=60)
    display_name: str = Field(..., min_length=2, max_length=80)
    description: str = Field(..., min_length=4, max_length=500)
    method: str = Field(default="GET")
    url_template: str = Field(..., min_length=8, max_length=1000)
    headers: Dict[str, str] = Field(default_factory=dict)
    body_template: str = Field(default="")
    parameters_schema: Dict[str, Any] = Field(
        default_factory=lambda: {"type": "object", "properties": {}, "required": []}
    )
    requires_hitl: bool = False
    timeout_seconds: float = Field(default=10.0, ge=1.0, le=30.0)


def normalize_custom_slug(raw_name: str, expected_prefix: str) -> str:
    """Normalize and validate custom tool identifier without colliding with built-in MCP tools."""
    slug = re.sub(r"[^a-z0-9_]+", "_", raw_name.strip().lower()).strip("_")
    if slug.startswith(RESERVED_APP_PREFIXES):
        raise ValueError(f"Tool name '{slug}' cannot start with reserved app prefixes {RESERVED_APP_PREFIXES}.")
    if not slug.startswith(expected_prefix):
        slug = f"{expected_prefix}{slug}"
    if not VALID_TOOL_SLUG.match(slug):
        raise ValueError("Tool name must contain lowercase letters, digits, or underscores (3-61 chars).")
    return slug


def validate_http_url(url: str) -> str:
    """Ensure custom HTTP tools only target http/https URLs and avoid cloud metadata SSRF."""
    candidate = TEMPLATE_VAR_RE.sub("placeholder", url.strip())
    parsed = urllib.parse.urlparse(candidate)
    if parsed.scheme not in ("http", "https") or not parsed.netloc:
        raise ValueError("URL must be a valid http:// or https:// endpoint.")
    host = (parsed.hostname or "").lower()
    if host in BLOCKED_METADATA_HOSTS:
        raise ValueError(f"Host '{host}' is blocked for security reasons.")
    return url.strip()


def _infer_app_and_risk(tool_name: str) -> Tuple[str, str]:
    """Determine owning service name and safety risk tier for an MCP tool."""
    app = tool_name.split("_", 1)[0] if "_" in tool_name else "general"
    if tool_name in DESTRUCTIVE_TOOLS:
        return app, "hitl"
    if any(hint in tool_name for hint in WRITE_TOOL_HINTS):
        return app, "write"
    return app, "read"


def _render_string_template(template: str, args: Dict[str, Any], url_encode: bool = False, allow_env: bool = False) -> str:
    """Substitute {{param}} and optional {{env.VAR}} variables cleanly."""
    def _replace(match: re.Match) -> str:
        key = match.group(1)
        if key.startswith("env."):
            if not allow_env:
                return ""
            return os.getenv(key[4:], "")
        if key not in args:
            return ""
        raw_val = args[key]
        val_str = json.dumps(raw_val) if isinstance(raw_val, (dict, list)) else str(raw_val)
        return urllib.parse.quote(val_str, safe="") if url_encode else val_str

    return TEMPLATE_VAR_RE.sub(_replace, template)


def _derive_preset_schema(
    base_schema: Dict[str, Any],
    default_args: Dict[str, Any],
    locked_fields: List[str]
) -> Dict[str, Any]:
    """Build an OpenAI parameter schema for a preset by hiding locked fields and applying defaults."""
    schema = copy.deepcopy(base_schema or {"type": "object", "properties": {}})
    props = schema.get("properties") or {}
    locked = set(locked_fields or [])
    new_props: Dict[str, Any] = {}
    for k, v in props.items():
        if k in locked:
            continue
        prop_copy = copy.deepcopy(v)
        if k in default_args:
            prop_copy["default"] = default_args[k]
        new_props[k] = prop_copy

    required = [r for r in (schema.get("required") or []) if r not in locked and r not in default_args]
    return {
        "type": "object",
        "properties": new_props,
        "required": required,
    }


class ToolStudioService:
    """
    Manages the unified registry of Built-In MCP Tools, Custom Tool Presets,
    and Custom HTTP/Webhook Tools for the Workstation and Scoped Agents.
    """
    def __init__(self, mcp_client: MCPClient, store: WorkstationStore):
        self.mcp_client = mcp_client
        self.store = store

    async def _get_mcp_tools(self) -> List[Dict[str, Any]]:
        if self.mcp_client.cached_openai_tools:
            return self.mcp_client.cached_openai_tools
        return await self.mcp_client.fetch_tools()

    async def get_catalog(self) -> Dict[str, Any]:
        """Return enriched catalog across MCP tools, saved presets, and HTTP tools."""
        raw_mcp = await self._get_mcp_tools()
        mcp_by_name: Dict[str, Dict[str, Any]] = {}
        mcp_items: List[Dict[str, Any]] = []

        for tool in raw_mcp:
            fn = tool.get("function", {})
            name = fn.get("name", "")
            app, risk = _infer_app_and_risk(name)
            entry = {
                "id": name,
                "name": name,
                "display_name": name,
                "kind": "mcp",
                "app": app,
                "risk": risk,
                "requires_hitl": name in DESTRUCTIVE_TOOLS,
                "description": fn.get("description", ""),
                "parameters": fn.get("parameters", {"type": "object", "properties": {}}),
            }
            mcp_by_name[name] = entry
            mcp_items.append(entry)

        preset_items: List[Dict[str, Any]] = []
        for p in self.store.list_presets():
            base = mcp_by_name.get(p["base_tool_name"], {})
            base_app = base.get("app", "preset")
            is_hitl = bool(p["requires_hitl"] or p["base_tool_name"] in DESTRUCTIVE_TOOLS)
            derived_params = _derive_preset_schema(
                base.get("parameters", {}),
                p["default_args"],
                p["locked_fields"],
            )
            preset_items.append({
                **p,
                "kind": "preset",
                "app": base_app,
                "risk": "hitl" if is_hitl else base.get("risk", "write"),
                "requires_hitl": is_hitl,
                "parameters": derived_params,
            })

        http_items: List[Dict[str, Any]] = []
        for h in self.store.list_http_tools():
            is_hitl = bool(h["requires_hitl"])
            risk = "hitl" if is_hitl else ("write" if h["method"] in ("POST", "PUT", "PATCH", "DELETE") else "read")
            http_items.append({
                **h,
                "kind": "http",
                "app": "webhook",
                "risk": risk,
                "parameters": h["parameters_schema"],
            })

        return {
            "mcp_tools": mcp_items,
            "presets": preset_items,
            "http_tools": http_items,
            "summary": {
                "mcp_count": len(mcp_items),
                "preset_count": len(preset_items),
                "http_count": len(http_items),
                "total_count": len(mcp_items) + len(preset_items) + len(http_items),
            },
        }

    async def save_preset(self, payload: ToolPresetPayload, existing_id: Optional[str] = None) -> Dict[str, Any]:
        """Validate and persist a parameterized MCP Tool Preset."""
        mcp_tools = {t["function"]["name"] for t in await self._get_mcp_tools()}
        if payload.base_tool_name not in mcp_tools:
            raise ValueError(f"Unknown base MCP tool '{payload.base_tool_name}'.")

        slug = normalize_custom_slug(payload.name, "preset_")
        if slug in mcp_tools:
            raise ValueError(f"Preset name '{slug}' conflicts with a built-in tool.")

        preset_id = existing_id or payload.id or f"preset-{uuid.uuid4().hex[:8]}"
        conflict = self.store.get_preset(slug)
        if conflict and conflict["id"] != preset_id:
            raise ValueError(f"A tool preset named '{slug}' already exists.")
        locked = [f for f in payload.locked_fields if f in payload.default_args]

        return self.store.save_preset({
            "id": preset_id,
            "name": slug,
            "display_name": payload.display_name.strip(),
            "description": payload.description.strip(),
            "base_tool_name": payload.base_tool_name,
            "default_args": payload.default_args,
            "locked_fields": locked,
            "requires_hitl": payload.requires_hitl or payload.base_tool_name in DESTRUCTIVE_TOOLS,
        })

    def save_http_tool(self, payload: CustomHTTPToolPayload, existing_id: Optional[str] = None) -> Dict[str, Any]:
        """Validate and persist a custom HTTP/Webhook tool definition."""
        method = payload.method.strip().upper()
        if method not in ALLOWED_HTTP_METHODS:
            raise ValueError(f"Unsupported HTTP method '{method}'. Allowed: {sorted(ALLOWED_HTTP_METHODS)}")

        slug = normalize_custom_slug(payload.name, "http_")
        url = validate_http_url(payload.url_template)
        tool_id = existing_id or payload.id or f"http-{uuid.uuid4().hex[:8]}"
        conflict = self.store.get_http_tool(slug)
        if conflict and conflict["id"] != tool_id:
            raise ValueError(f"An HTTP tool named '{slug}' already exists.")

        schema = payload.parameters_schema or {"type": "object", "properties": {}, "required": []}
        if schema.get("type") != "object":
            schema["type"] = "object"
        schema.setdefault("properties", {})
        schema.setdefault("required", [])

        return self.store.save_http_tool({
            "id": tool_id,
            "name": slug,
            "display_name": payload.display_name.strip(),
            "description": payload.description.strip(),
            "method": method,
            "url_template": url,
            "headers": payload.headers,
            "body_template": payload.body_template,
            "parameters_schema": schema,
            "requires_hitl": payload.requires_hitl,
            "timeout_seconds": payload.timeout_seconds,
        })

    async def get_openai_tools_by_names(self, tool_names: List[str]) -> List[Dict[str, Any]]:
        """Convert a list of MCP, preset, or HTTP tool names into OpenAI function definitions."""
        catalog = await self.get_catalog()
        by_name: Dict[str, Dict[str, Any]] = {}
        for group in (catalog["mcp_tools"], catalog["presets"], catalog["http_tools"]):
            for item in group:
                by_name[item["name"]] = item

        openai_tools: List[Dict[str, Any]] = []
        seen = set()
        for name in tool_names:
            if name in seen or name not in by_name:
                continue
            seen.add(name)
            item = by_name[name]
            openai_tools.append({
                "type": "function",
                "function": {
                    "name": item["name"],
                    "description": item["description"],
                    "parameters": item["parameters"],
                },
            })
        return openai_tools

    def is_destructive(self, tool_name: str) -> bool:
        """Check whether an MCP tool, preset, or HTTP tool requires HITL approval."""
        if tool_name in DESTRUCTIVE_TOOLS:
            return True
        preset = self.store.get_preset(tool_name)
        if preset:
            return bool(preset["requires_hitl"] or preset["base_tool_name"] in DESTRUCTIVE_TOOLS)
        http_tool = self.store.get_http_tool(tool_name)
        if http_tool:
            return bool(http_tool["requires_hitl"])
        return False

    async def execute_tool(self, tool_name: str, arguments: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
        """Execute an MCP tool, custom preset, or HTTP/Webhook tool and return uniform output with timing."""
        args = dict(arguments or {})
        started = time.perf_counter()

        preset = self.store.get_preset(tool_name)
        if preset:
            result = await self._execute_preset(preset, args)
        else:
            http_tool = self.store.get_http_tool(tool_name)
            if http_tool:
                result = await self._execute_http_tool(http_tool, args)
            else:
                result = await self.mcp_client.call_tool(tool_name, args)

        elapsed_ms = round((time.perf_counter() - started) * 1000, 1)
        if isinstance(result, dict):
            return {"tool_name": tool_name, "duration_ms": elapsed_ms, "result": result}
        return {"tool_name": tool_name, "duration_ms": elapsed_ms, "result": {"status": "success", "data": result}}

    async def _execute_preset(self, preset: Dict[str, Any], runtime_args: Dict[str, Any]) -> Any:
        merged: Dict[str, Any] = {}
        locked = set(preset.get("locked_fields") or [])
        defaults = preset.get("default_args") or {}

        for k, v in defaults.items():
            if isinstance(v, str) and TEMPLATE_VAR_RE.search(v):
                merged[k] = _render_string_template(v, runtime_args)
            else:
                merged[k] = v

        for k, v in runtime_args.items():
            if k not in locked:
                merged[k] = v

        return await self.mcp_client.call_tool(preset["base_tool_name"], merged)

    async def _execute_http_tool(self, http_tool: Dict[str, Any], runtime_args: Dict[str, Any]) -> Dict[str, Any]:
        rendered_url = _render_string_template(http_tool["url_template"], runtime_args, url_encode=True)
        try:
            validate_http_url(rendered_url)
        except ValueError as e:
            return {"status": "error", "data": None, "error": {"code": "INVALID_URL", "message": str(e)}}

        headers: Dict[str, str] = {}
        for k, v in (http_tool.get("headers") or {}).items():
            headers[k] = _render_string_template(str(v), runtime_args, allow_env=True)

        body_raw = (http_tool.get("body_template") or "").strip()
        rendered_body = _render_string_template(body_raw, runtime_args) if body_raw else ""

        request_kwargs: Dict[str, Any] = {"headers": headers}
        if rendered_body and http_tool["method"] in ("POST", "PUT", "PATCH"):
            try:
                request_kwargs["json"] = json.loads(rendered_body)
            except json.JSONDecodeError:
                request_kwargs["content"] = rendered_body

        try:
            async with httpx.AsyncClient(timeout=float(http_tool.get("timeout_seconds", 10.0))) as client:
                resp = await client.request(http_tool["method"], rendered_url, **request_kwargs)

            try:
                parsed_body: Any = resp.json()
            except Exception:
                parsed_body = resp.text[:4000]

            if resp.is_success:
                return {
                    "status": "success",
                    "data": {
                        "status_code": resp.status_code,
                        "url": str(resp.url),
                        "body": parsed_body,
                    },
                    "error": None,
                }
            return {
                "status": "error",
                "data": {"status_code": resp.status_code, "url": str(resp.url), "body": parsed_body},
                "error": {"code": f"HTTP_{resp.status_code}", "message": f"HTTP {resp.status_code} response"},
            }
        except Exception as e:
            return {
                "status": "error",
                "data": None,
                "error": {"code": "HTTP_REQUEST_FAILED", "message": str(e)},
            }
