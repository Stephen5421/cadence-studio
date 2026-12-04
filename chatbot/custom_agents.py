import asyncio
import json
import re
import time
import uuid
from datetime import datetime, timedelta
from typing import Any, Callable, Dict, List, Optional

from openai import APIConnectionError, APITimeoutError, APIStatusError
from pydantic import BaseModel, Field

from chatbot.agent import AgentOrchestrator, get_configured_tz, get_current_system_time
from chatbot.memory import WorkstationStore
from chatbot.tool_studio import ToolStudioService, WRITE_TOOL_HINTS

VALID_ACCENTS = {"blue", "emerald", "violet", "amber", "rose", "cyan"}
VALID_HITL_POLICIES = {"respect_destructive", "always_confirm", "read_only"}


class CustomAgentPayload(BaseModel):
    """Validated payload for creating or updating a Custom Agent."""
    id: Optional[str] = None
    name: str = Field(..., min_length=2, max_length=60)
    role: str = Field(..., min_length=2, max_length=120)
    icon: str = Field(default="fa-solid fa-robot", max_length=60)
    accent: str = Field(default="blue")
    system_prompt: str = Field(..., min_length=5, max_length=4000)
    allowed_tools: List[str] = Field(default_factory=list)
    model: str = Field(default="auto", max_length=80)
    temperature: float = Field(default=0.0, ge=0.0, le=1.0)
    max_iterations: int = Field(default=5, ge=1, le=8)
    hitl_policy: str = Field(default="respect_destructive")


class AgentTestRequest(BaseModel):
    """Payload to execute a single-agent sandbox run."""
    prompt: str = Field(..., min_length=1, max_length=4000)
    upstream_context: Optional[Dict[str, Any]] = None
    confirm_destructive: bool = False


class CustomAgentService:
    """
    Manages CRUD and scoped Hybrid (LLM ReAct + Autonomous Fallback) execution
    for user-defined Custom Agents built with Workstation tools.
    """
    def __init__(
        self,
        store: WorkstationStore,
        tool_studio: ToolStudioService,
        orchestrator: AgentOrchestrator
    ):
        self.store = store
        self.tool_studio = tool_studio
        self.orchestrator = orchestrator

    async def save_agent(self, payload: CustomAgentPayload, existing_id: Optional[str] = None) -> Dict[str, Any]:
        """Validate tool allowlists and persist a Custom Agent."""
        accent = payload.accent.strip().lower()
        if accent not in VALID_ACCENTS:
            raise ValueError(f"Unsupported accent '{accent}'. Allowed: {sorted(VALID_ACCENTS)}")

        hitl_policy = payload.hitl_policy.strip().lower()
        if hitl_policy not in VALID_HITL_POLICIES:
            raise ValueError(f"Invalid hitl_policy '{hitl_policy}'. Allowed: {sorted(VALID_HITL_POLICIES)}")

        catalog = await self.tool_studio.get_catalog()
        valid_names = {
            item["name"]
            for grp in (catalog["mcp_tools"], catalog["presets"], catalog["http_tools"])
            for item in grp
        }
        cleaned_tools = list(dict.fromkeys(t.strip() for t in payload.allowed_tools if t.strip()))
        unknown = [t for t in cleaned_tools if t not in valid_names]
        if unknown:
            raise ValueError(f"Unknown tool(s) selected: {', '.join(unknown)}")
        if not cleaned_tools:
            raise ValueError("Select at least one tool from the Tool Studio catalog.")

        agent_id = existing_id or payload.id or f"agent-{uuid.uuid4().hex[:8]}"
        conflict = self.store.get_agent(payload.name.strip())
        if conflict and conflict["id"] != agent_id:
            raise ValueError(f"An agent named '{payload.name.strip()}' already exists.")

        return self.store.save_agent({
            "id": agent_id,
            "name": payload.name.strip(),
            "role": payload.role.strip(),
            "icon": payload.icon.strip() or "fa-solid fa-robot",
            "accent": accent,
            "system_prompt": payload.system_prompt.strip(),
            "allowed_tools": cleaned_tools,
            "model": (payload.model or "auto").strip(),
            "temperature": float(payload.temperature),
            "max_iterations": int(payload.max_iterations),
            "hitl_policy": hitl_policy,
        })

    def _build_scoped_instruction(
        self,
        agent: Dict[str, Any],
        upstream_context: Optional[Dict[str, Any]] = None
    ) -> str:
        allowed = ", ".join(agent.get("allowed_tools") or [])
        ctx_block = ""
        if upstream_context:
            ctx_block = f"\n\nUPSTREAM CONTEXT (from prior workflow nodes):\n{json.dumps(upstream_context, indent=2, default=str)[:3500]}"

        return (
            f"AGENT IDENTITY: {agent['name']} — {agent['role']}\n"
            f"CURRENT LOCAL TIME: {get_current_system_time()}\n"
            f"AUTHORIZED TOOLS ONLY: {allowed}\n"
            f"HITL POLICY: {agent['hitl_policy']}\n\n"
            f"INSTRUCTIONS:\n{agent['system_prompt']}\n\n"
            "STRICT SCOPE RULES:\n"
            "1. Only invoke tools listed in AUTHORIZED TOOLS ONLY.\n"
            "2. Include accurate URLs, IDs, and Markdown tables in your final summary."
            f"{ctx_block}"
        )

    def _is_write_or_destructive(self, tool_name: str) -> bool:
        if self.tool_studio.is_destructive(tool_name):
            return True
        preset = self.store.get_preset(tool_name)
        base_name = preset["base_tool_name"] if preset else tool_name
        http_tool = self.store.get_http_tool(tool_name)
        if http_tool:
            return http_tool["method"] != "GET" or bool(http_tool["requires_hitl"])
        return any(hint in base_name for hint in WRITE_TOOL_HINTS)

    def _check_policy(
        self,
        agent: Dict[str, Any],
        tool_name: str,
        tool_args: Dict[str, Any],
        confirm_destructive: bool,
        hitl_callback: Optional[Callable[[str, Dict[str, Any]], bool]]
    ) -> str:
        """
        Evaluate whether tool execution is 'allowed', 'denied_readonly', or 'needs_hitl'.
        """
        policy = agent.get("hitl_policy", "respect_destructive")
        if policy == "read_only" and self._is_write_or_destructive(tool_name):
            return "denied_readonly"

        requires_confirm = (
            policy == "always_confirm"
            or (policy == "respect_destructive" and self.tool_studio.is_destructive(tool_name))
        )
        if not requires_confirm:
            return "allowed"
        if confirm_destructive:
            return "allowed"
        if hitl_callback is not None and hitl_callback(tool_name, tool_args):
            return "allowed"
        return "needs_hitl"

    async def run_agent(
        self,
        agent: Dict[str, Any],
        prompt: str,
        upstream_context: Optional[Dict[str, Any]] = None,
        confirm_destructive: bool = False,
        hitl_callback: Optional[Callable[[str, Dict[str, Any]], bool]] = None
    ) -> Dict[str, Any]:
        """
        Execute a Custom Agent strictly within its assigned tool allowlist,
        using the configured LLM with automatic deterministic fallback when offline.
        """
        started = time.perf_counter()
        allowed_tools = list(agent.get("allowed_tools") or [])
        allowed_set = set(allowed_tools)
        scoped_schemas = await self.tool_studio.get_openai_tools_by_names(allowed_tools)

        messages: List[Dict[str, Any]] = [
            {"role": "system", "content": self._build_scoped_instruction(agent, upstream_context)},
            {"role": "user", "content": prompt},
        ]

        model_name = agent.get("model") or self.orchestrator.model or "auto"
        max_iter = min(max(1, int(agent.get("max_iterations", 5))), 8)
        temperature = float(agent.get("temperature", 0.0))
        executed_traces: List[Dict[str, Any]] = []
        iterations = 0

        while iterations < max_iter:
            iterations += 1
            pruned = self.orchestrator.prune_context(messages)
            try:
                response = await self.orchestrator.llm.chat.completions.create(
                    model=model_name,
                    messages=pruned,
                    tools=scoped_schemas if scoped_schemas else None,
                    temperature=temperature,
                )
            except (APIConnectionError, APITimeoutError, APIStatusError):
                if executed_traces:
                    return self._synthesize_traces_response(agent, executed_traces, iterations, started)
                fallback = await self._autonomous_scoped_execute(
                    agent=agent,
                    prompt=prompt,
                    upstream_context=upstream_context,
                    confirm_destructive=confirm_destructive,
                    hitl_callback=hitl_callback,
                    started_perf=started,
                )
                return fallback
            except Exception as e:
                return {
                    "agent_id": agent["id"],
                    "agent_name": agent["name"],
                    "status": "error",
                    "execution_mode": "llm",
                    "response": f"Agent execution failed: {e}",
                    "iterations": iterations,
                    "duration_ms": round((time.perf_counter() - started) * 1000, 1),
                    "tool_traces": executed_traces,
                }

            message = response.choices[0].message
            if not message.tool_calls:
                return {
                    "agent_id": agent["id"],
                    "agent_name": agent["name"],
                    "status": "success",
                    "execution_mode": "llm",
                    "response": message.content or "",
                    "iterations": iterations,
                    "duration_ms": round((time.perf_counter() - started) * 1000, 1),
                    "tool_traces": executed_traces,
                }

            messages.append({
                "role": "assistant",
                "content": message.content or "",
                "tool_calls": [
                    {
                        "id": tc.id,
                        "type": "function",
                        "function": {"name": tc.function.name, "arguments": tc.function.arguments},
                    }
                    for tc in message.tool_calls
                ],
            })

            safe_batch = []
            for tc in message.tool_calls:
                fn_name = tc.function.name
                try:
                    fn_args = json.loads(tc.function.arguments) if tc.function.arguments else {}
                except json.JSONDecodeError:
                    fn_args = {}

                if fn_name not in allowed_set:
                    err_msg = f"ERROR [SCOPE_VIOLATION]: Agent '{agent['name']}' is not authorized to invoke '{fn_name}'."
                    executed_traces.append({"tool": fn_name, "args": fn_args, "error": err_msg})
                    messages.append({"role": "tool", "tool_call_id": tc.id, "content": json.dumps({"status": "error", "message": err_msg})})
                    continue

                decision = self._check_policy(agent, fn_name, fn_args, confirm_destructive, hitl_callback)
                if decision == "denied_readonly":
                    err_msg = f"PERMISSION_DENIED: Tool '{fn_name}' blocked because agent '{agent['name']}' has hitl_policy='read_only'."
                    executed_traces.append({"tool": fn_name, "args": fn_args, "error": err_msg})
                    messages.append({"role": "tool", "tool_call_id": tc.id, "content": json.dumps({"status": "error", "message": err_msg})})
                    continue

                if decision == "needs_hitl":
                    pending_msg = (
                        f"### Human-In-The-Loop Approval Required ({agent['name']})\n\n"
                        f"Tool **`{fn_name}`** requires your explicit confirmation under policy `{agent['hitl_policy']}`.\n\n"
                        f"```json\n{json.dumps(fn_args, indent=2)}\n```"
                    )
                    executed_traces.append({"tool": fn_name, "args": fn_args, "hitl": "pending_confirmation"})
                    return {
                        "agent_id": agent["id"],
                        "agent_name": agent["name"],
                        "status": "hitl_pending_confirmation",
                        "execution_mode": "llm",
                        "response": pending_msg,
                        "iterations": iterations,
                        "duration_ms": round((time.perf_counter() - started) * 1000, 1),
                        "tool_traces": executed_traces,
                        "pending_action": {"tool_name": fn_name, "arguments": fn_args},
                    }

                safe_batch.append((tc, fn_name, fn_args))

            if safe_batch:
                outputs = await asyncio.gather(
                    *(self.tool_studio.execute_tool(fn_name, fn_args) for _, fn_name, fn_args in safe_batch)
                )
                for (tc, fn_name, fn_args), exec_out in zip(safe_batch, outputs):
                    tool_res = exec_out.get("result")
                    executed_traces.append({
                        "tool": fn_name,
                        "args": fn_args,
                        "duration_ms": exec_out.get("duration_ms"),
                        "result": tool_res,
                    })
                    messages.append({
                        "role": "tool",
                        "tool_call_id": tc.id,
                        "content": json.dumps(tool_res, default=str),
                    })

        if executed_traces and any(
            isinstance(t.get("result"), dict) and t["result"].get("status") == "success"
            for t in executed_traces
        ):
            return self._synthesize_traces_response(agent, executed_traces, iterations, started)

        return {
            "agent_id": agent["id"],
            "agent_name": agent["name"],
            "status": "max_iterations_exceeded",
            "execution_mode": "llm",
            "response": f"Agent '{agent['name']}' reached max iterations ({max_iter}).",
            "iterations": iterations,
            "duration_ms": round((time.perf_counter() - started) * 1000, 1),
            "tool_traces": executed_traces,
        }

    # ── Scoped Hybrid Deterministic Fallback (when FreeLLMAPI is Offline) ──
    async def _autonomous_scoped_execute(
        self,
        agent: Dict[str, Any],
        prompt: str,
        upstream_context: Optional[Dict[str, Any]],
        confirm_destructive: bool,
        hitl_callback: Optional[Callable[[str, Dict[str, Any]], bool]],
        started_perf: float
    ) -> Dict[str, Any]:
        allowed = list(agent.get("allowed_tools") or [])
        allowed_set = set(allowed)
        p_lower = prompt.lower()
        traces: List[Dict[str, Any]] = []
        sections: List[str] = []

        def _finish(status: str, text: str, pending_action: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
            out: Dict[str, Any] = {
                "agent_id": agent["id"],
                "agent_name": agent["name"],
                "status": status,
                "execution_mode": "autonomous_fallback",
                "response": text,
                "iterations": 1,
                "duration_ms": round((time.perf_counter() - started_perf) * 1000, 1),
                "tool_traces": traces,
            }
            if pending_action:
                out["pending_action"] = pending_action
            return out

        async def _guarded_exec(tool_name: str, args: Dict[str, Any]) -> Optional[Dict[str, Any]]:
            decision = self._check_policy(agent, tool_name, args, confirm_destructive, hitl_callback)
            if decision == "denied_readonly":
                msg = f"PERMISSION_DENIED: '{tool_name}' blocked under hitl_policy='read_only'."
                traces.append({"tool": tool_name, "args": args, "error": msg})
                return {"_blocked": "read_only", "message": msg}
            if decision == "needs_hitl":
                traces.append({"tool": tool_name, "args": args, "hitl": "pending_confirmation"})
                return {"_blocked": "hitl", "tool_name": tool_name, "arguments": args}
            exec_out = await self.tool_studio.execute_tool(tool_name, args)
            traces.append({
                "tool": tool_name,
                "args": args,
                "duration_ms": exec_out.get("duration_ms"),
                "result": exec_out.get("result"),
            })
            return exec_out.get("result")

        def _tool_error_msg(res: Any) -> Optional[str]:
            if isinstance(res, dict) and res.get("status") == "error":
                err = res.get("error") or {}
                if isinstance(err, dict):
                    return err.get("message") or err.get("code") or "Tool execution error."
                return str(err)
            return None

        has_tool_error = False

        # 1. Weather tools
        other_svc_kw = any(w in p_lower for w in ("youtube", "video", "email", "mail", "gmail", "sheet", "spreadsheet", "calendar", "meeting", "slack"))
        if any(t in allowed_set for t in ("weather_get_current", "weather_get_forecast", "preset_pune_weather")) and (
            any(w in p_lower for w in ("weather", "forecast", "temp", "temperature", "climate", "rain"))
            or (not other_svc_kw and all(t.startswith(("weather_", "preset_pune")) for t in allowed_set))
        ):
            city = self._extract_city(prompt)
            is_forecast = bool(re.search(r"\b(forecast|5-day|7-day|daily|tomorrow|week|upcoming)\b", p_lower))
            chosen = None
            args: Dict[str, Any] = {}
            if is_forecast and "weather_get_forecast" in allowed_set:
                chosen = "weather_get_forecast"
                args = {"location": city, "days": 5}
            elif "weather_get_current" in allowed_set:
                chosen = "weather_get_current"
                args = {"location": city}
            elif "preset_pune_weather" in allowed_set:
                chosen = "preset_pune_weather"
                args = {}

            if chosen:
                res = await _guarded_exec(chosen, args)
                if res and res.get("_blocked") == "hitl":
                    return _finish("hitl_pending_confirmation", f"### HITL Approval Required\nConfirm `{chosen}` execution.", res)
                if res and res.get("_blocked") == "read_only":
                    return _finish("scope_blocked", res["message"])
                err_msg = _tool_error_msg(res)
                if err_msg:
                    has_tool_error = True
                    sections.append(f"### Weather Tool Error (`{chosen}`)\n{err_msg}")
                else:
                    data = (res or {}).get("data") or {}
                    if chosen == "weather_get_forecast":
                        lines = [f"### 5-Day Forecast for {data.get('location', city)}\n", "| Date | Max | Min | Condition | Rain |", "|---|---|---|---|---|"]
                        for f in data.get("forecast") or []:
                            lines.append(f"| {f.get('date')} | {f.get('max_temp_celsius')}°C | {f.get('min_temp_celsius')}°C | {f.get('condition')} | {f.get('precipitation_probability_percent', 0)}% |")
                        sections.append("\n".join(lines))
                    else:
                        sections.append(
                            f"### Current Weather in {data.get('location', city)}\n\n"
                            f"- **Temp:** {data.get('temperature_celsius', 'N/A')}°C ({data.get('temperature_fahrenheit', 'N/A')}°F)\n"
                            f"- **Condition:** {data.get('condition', 'N/A')} | **Humidity:** {data.get('humidity_percent', 'N/A')}% | **Wind:** {data.get('wind_speed_kmh', 'N/A')} km/h"
                        )

        # 2. YouTube tools
        if any(t.startswith("youtube_") for t in allowed_set) and (
            any(w in p_lower for w in ("youtube", "video", "videos", "wwe", "tutorial", "channel", "playlist"))
            or all(t.startswith("youtube_") for t in allowed_set)
        ):
            if "playlist" in p_lower and "youtube_list_my_playlists" in allowed_set:
                res = await _guarded_exec("youtube_list_my_playlists", {"max_results": 10})
                if res and res.get("_blocked") == "hitl":
                    return _finish("hitl_pending_confirmation", "Confirm `youtube_list_my_playlists` execution.", res)
                err_msg = _tool_error_msg(res)
                if err_msg:
                    has_tool_error = True
                    sections.append(f"### YouTube Playlists Error\n{err_msg}")
                else:
                    pls = ((res or {}).get("data") or {}).get("playlists") or []
                    lines = [f"### YouTube Playlists ({len(pls)})\n"]
                    for pl in pls:
                        lines.append(f"- **[{pl.get('title')}]({pl.get('url')})** (`{pl.get('playlist_id')}` • {pl.get('item_count', 0)} items)")
                    sections.append("\n".join(lines if pls else ["### YouTube Playlists\nNo playlists found."]))
            elif "youtube_search_videos" in allowed_set:
                q = self._extract_youtube_query(prompt)
                res = await _guarded_exec("youtube_search_videos", {"query": q, "max_results": 3})
                if res and res.get("_blocked") == "hitl":
                    return _finish("hitl_pending_confirmation", "Confirm `youtube_search_videos`.", res)
                err_msg = _tool_error_msg(res)
                if err_msg:
                    has_tool_error = True
                    sections.append(f"### YouTube Search Error\n{err_msg}")
                else:
                    videos = ((res or {}).get("data") or {}).get("videos") or []
                    lines = [f"### YouTube Results for \"{q}\"\n"]
                    for idx, v in enumerate(videos, 1):
                        lines.append(f"{idx}. **[{v.get('title')}]({v.get('url')})** — *{v.get('channel_title')}*")
                    if not videos:
                        lines.append("No videos found.")
                    sections.append("\n".join(lines))

        # 3. Gmail send/draft or inbox search
        email_match = re.search(r"[\w\.-]+@[\w\.-]+\.\w+", prompt)
        if email_match and any(w in p_lower for w in ("send", "email", "mail", "draft", "share")):
            wants_draft = bool(re.search(r"\bdraft\b", p_lower))
            email_tool = "gmail_create_draft" if (wants_draft and "gmail_create_draft" in allowed_set) else "gmail_send_email"
            if email_tool not in allowed_set:
                return _finish(
                    "scope_blocked",
                    f"SCOPE_BLOCKED: Agent '{agent['name']}' does not have `{email_tool}` in its authorized tools ({', '.join(allowed)})."
                )
            body = self._compose_email_body(prompt, upstream_context)
            subject = f"{agent['name']} Update"
            fn_args = {"to": email_match.group(0), "subject": subject, "body": body}
            res = await _guarded_exec(email_tool, fn_args)
            if res and res.get("_blocked") == "hitl":
                return _finish(
                    "hitl_pending_confirmation",
                    f"### Human-In-The-Loop Approval Required ({agent['name']})\n\nPrepared email for `{fn_args['to']}`:\n\n```text\n{body}\n```",
                    {"tool_name": email_tool, "arguments": fn_args},
                )
            if res and res.get("_blocked") == "read_only":
                return _finish("scope_blocked", res["message"])
            err_msg = _tool_error_msg(res)
            if err_msg:
                has_tool_error = True
                sections.append(f"### Email Action Error (`{email_tool}`)\n{err_msg}")
            else:
                sections.append(f"### Email Action Executed (`{email_tool}`)\n- **To:** `{fn_args['to']}`\n- **Subject:** `{subject}`")
        elif any(t in allowed_set for t in ("gmail_search_messages", "preset_unread_inbox")) and any(w in p_lower for w in ("email", "emails", "gmail", "inbox", "unread")):
            chosen = "preset_unread_inbox" if "preset_unread_inbox" in allowed_set else "gmail_search_messages"
            args = {} if chosen == "preset_unread_inbox" else {"query": "is:unread", "max_results": 5}
            res = await _guarded_exec(chosen, args)
            if res and res.get("_blocked") == "hitl":
                return _finish("hitl_pending_confirmation", f"Confirm `{chosen}` execution.", res)
            err_msg = _tool_error_msg(res)
            if err_msg:
                has_tool_error = True
                sections.append(f"### Gmail Search Error\n{err_msg}")
            else:
                msgs = ((res or {}).get("data") or {}).get("messages") or []
                lines = [f"### Unread Gmail Messages ({len(msgs)})\n"]
                for m in msgs[:5]:
                    lines.append(f"- **[{m.get('subject', 'No Subject')}]({m.get('web_link', '#')})** from `{m.get('from', 'Unknown')}`")
                if not msgs:
                    lines.append("No unread messages found.")
                sections.append("\n".join(lines))

        # 4. Sheets lookup
        if "sheets_find_spreadsheets" in allowed_set and any(w in p_lower for w in ("sheet", "sheets", "spreadsheet")):
            res = await _guarded_exec("sheets_find_spreadsheets", {"name_query": ""})
            if res and res.get("_blocked") == "hitl":
                return _finish("hitl_pending_confirmation", "Confirm `sheets_find_spreadsheets`.", res)
            err_msg = _tool_error_msg(res)
            if err_msg:
                has_tool_error = True
                sections.append(f"### Google Sheets Error\n{err_msg}")
            else:
                files = ((res or {}).get("data") or {}).get("files") or []
                lines = ["### Google Spreadsheets\n"]
                for s in files:
                    lines.append(f"- **[{s.get('title', 'Untitled')}]({s.get('web_view_link', '#')})** (`{s.get('spreadsheet_id')}`)")
                if not files:
                    lines.append("No spreadsheets found.")
                sections.append("\n".join(lines))

        # 5. Calendar lookup
        if any(t in allowed_set for t in ("calendar_check_free_busy", "calendar_list_events")) and any(w in p_lower for w in ("calendar", "free", "busy", "schedule", "meeting", "event")):
            tz = get_configured_tz()
            now = datetime.now(tz)
            if "free" in p_lower or "busy" in p_lower:
                if "calendar_check_free_busy" in allowed_set:
                    res = await _guarded_exec("calendar_check_free_busy", {"time_min": now.isoformat(), "time_max": (now + timedelta(days=2)).isoformat()})
                    if res and res.get("_blocked") == "hitl":
                        return _finish("hitl_pending_confirmation", "Confirm `calendar_check_free_busy`.", res)
                    err_msg = _tool_error_msg(res)
                    if err_msg:
                        has_tool_error = True
                        sections.append(f"### Calendar Availability Error\n{err_msg}")
                    else:
                        fb = (((res or {}).get("data") or {}).get("free_busy") or {}).get("primary", {})
                        slots = fb.get("busy_intervals", [])
                        sections.append(f"### Calendar Free/Busy (48h)\nFound **{len(slots)}** busy interval(s).")
            elif "calendar_list_events" in allowed_set:
                res = await _guarded_exec("calendar_list_events", {"time_min": now.isoformat(), "time_max": (now + timedelta(days=7)).isoformat()})
                if res and res.get("_blocked") == "hitl":
                    return _finish("hitl_pending_confirmation", "Confirm `calendar_list_events`.", res)
                err_msg = _tool_error_msg(res)
                if err_msg:
                    has_tool_error = True
                    sections.append(f"### Calendar Events Error\n{err_msg}")
                else:
                    events = ((res or {}).get("data") or {}).get("events") or []
                    lines = ["### Upcoming Events\n"] + [f"- **[{e.get('summary')}]({e.get('html_link', '#')})** at `{e.get('start')}`" for e in events[:8]]
                    sections.append("\n".join(lines if events else ["### Upcoming Events\nNo events found."]))

        # 6. Assigned Custom Presets or HTTP Tools if nothing ran yet
        if not traces:
            for t in allowed:
                if self.store.get_preset(t) or self.store.get_http_tool(t):
                    arg_dict = dict(upstream_context) if isinstance(upstream_context, dict) else {}
                    res = await _guarded_exec(t, arg_dict)
                    if res and res.get("_blocked") == "hitl":
                        return _finish("hitl_pending_confirmation", f"### HITL Approval Required\nConfirm `{t}` execution.", res)
                    if res and res.get("_blocked") == "read_only":
                        return _finish("scope_blocked", res["message"])
                    err_msg = _tool_error_msg(res)
                    if err_msg:
                        has_tool_error = True
                    sections.append(f"### Executed `{t}`\n```json\n{json.dumps(res, indent=2, default=str)[:1500]}\n```")
                    break

        if not sections:
            return _finish(
                "scope_blocked",
                f"Agent **{agent['name']}** cannot fulfill that request in Autonomous Mode with its authorized tools: `{', '.join(allowed)}`."
            )

        return _finish("error" if has_tool_error else "success", "\n\n".join(sections))

    @staticmethod
    def _synthesize_traces_response(
        agent: Dict[str, Any],
        traces: List[Dict[str, Any]],
        iterations: int,
        started_perf: float
    ) -> Dict[str, Any]:
        """Format already-executed LLM tool traces cleanly if LLM times out on synthesis turn."""
        parts = []
        has_err = False
        for t in traces:
            res = t.get("result")
            if isinstance(res, dict) and res.get("status") == "error":
                has_err = True
                err_msg = (res.get("error") or {}).get("message") or "Tool error"
                parts.append(f"- **`{t.get('tool')}` error:** {err_msg}")
            elif isinstance(res, dict) and isinstance(res.get("data"), dict):
                data = res["data"]
                if "temperature_celsius" in data:
                    parts.append(
                        f"### Current Weather in {data.get('location')}\n"
                        f"- **Temp:** {data.get('temperature_celsius')}°C ({data.get('temperature_fahrenheit')}°F) | "
                        f"**Condition:** {data.get('condition')} | **Humidity:** {data.get('humidity_percent')}%"
                    )
                elif "videos" in data:
                    vids = data.get("videos") or []
                    lines = ["### YouTube Videos"] + [f"- **[{v.get('title')}]({v.get('url')})** ({v.get('channel_title')})" for v in vids]
                    parts.append("\n".join(lines if vids else ["No videos found."]))
                else:
                    parts.append(f"### `{t.get('tool')}`\n```json\n{json.dumps(data, indent=2, default=str)[:1200]}\n```")
            elif t.get("error"):
                has_err = True
                parts.append(f"- **`{t.get('tool')}`:** {t['error']}")

        return {
            "agent_id": agent["id"],
            "agent_name": agent["name"],
            "status": "error" if has_err and not any(not (x.get("result") or {}).get("error") for x in traces) else "success",
            "execution_mode": "hybrid_fallback",
            "response": "\n\n".join(parts) or "Tool execution finished.",
            "iterations": iterations,
            "duration_ms": round((time.perf_counter() - started_perf) * 1000, 1),
            "tool_traces": traces,
        }

    @staticmethod
    def _extract_city(prompt: str) -> str:
        m = re.search(r"\b(?:in|for|at)\s+([a-zA-Z\s]{2,25}?)(?:\s*(?:and|also|with|today|tomorrow|\?|\.|$))", prompt, re.I)
        if m:
            cand = m.group(1).strip()
            if not any(w in cand.lower() for w in ("youtube", "video", "email", "sheet", "calendar")):
                return cand.title()
        for city in ("Pune", "Mumbai", "Delhi", "Bangalore", "Bengaluru", "London", "New York", "Tokyo", "Singapore", "Dubai"):
            if re.search(r"\b" + re.escape(city) + r"\b", prompt, re.I):
                return city
        return "Pune"

    @staticmethod
    def _extract_youtube_query(prompt: str) -> str:
        if "wwe" in prompt.lower():
            return "WWE Official"
        cleaned = re.sub(r"\b(search|find|top|\d+|youtube|video|videos|on|from|for|link|links|latest|show)\b", "", prompt, flags=re.I).strip()
        cleaned = re.sub(r"[?!.,]", "", cleaned).strip()
        return cleaned if len(cleaned) > 2 else "FastAPI MCP Tutorial"

    @staticmethod
    def _compose_email_body(prompt: str, upstream_context: Optional[Dict[str, Any]]) -> str:
        if upstream_context:
            parts = ["Hello,\n\nHere is the automated summary generated by your workflow:\n"]
            for k, v in upstream_context.items():
                val = v if isinstance(v, str) else json.dumps(v, indent=2, default=str)
                parts.append(f"--- {k} ---\n{val}")
            parts.append("\nBest regards,\nAgentic Workstation")
            return "\n\n".join(parts)
        return f"Hello,\n\nMessage requested via Agentic Workstation:\n{prompt}\n\nBest regards,\nAgentic Workstation"
