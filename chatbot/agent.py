import os
import re
import sys
import json
import asyncio
import logging
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo
from typing import Any, Callable, Dict, List, Optional
from dotenv import load_dotenv
from openai import AsyncOpenAI, APIConnectionError, APITimeoutError, APIStatusError

load_dotenv()

from chatbot.client import MCPClient
from chatbot.guardrails import (
    check_intent_guardrail,
    CAPABILITY_CATALOG,
    ERR_OUT_OF_SCOPE,
    ALLOWED_PREFIXES,
    HITLConfirmationManager,
    OUT_OF_SCOPE_REGEX
)

logger = logging.getLogger("chatbot.agent")
if not logger.handlers:
    handler = logging.StreamHandler(sys.stderr)
    handler.setFormatter(logging.Formatter("[%(asctime)s] %(levelname)s [%(name)s]: %(message)s"))
    logger.addHandler(handler)
logger.setLevel(os.getenv("MCP_LOG_LEVEL", "INFO").upper())

# Configuration Constants
MAX_ITERATIONS = 8
MAX_HISTORY_TURNS = 14


def get_configured_tz() -> ZoneInfo:
    """Resolve configured timezone from environment, defaulting to Asia/Kolkata."""
    tz_name = os.getenv("DEFAULT_TIMEZONE", "Asia/Kolkata").strip() or "Asia/Kolkata"
    try:
        return ZoneInfo(tz_name)
    except Exception:
        return ZoneInfo("Asia/Kolkata")


def get_current_system_time() -> str:
    """Generate dynamic ISO timestamp with configured timezone offset for the system prompt."""
    tz = get_configured_tz()
    now = datetime.now(tz)
    return now.strftime("%Y-%m-%d %H:%M:%S %Z (UTC%z)")


def build_system_instruction() -> str:
    """Construct the Layer 2 hardened system instruction with dynamic time injection."""
    current_time = get_current_system_time()
    return f"""SYSTEM INSTRUCTION:
You are a specialized enterprise automation assistant controlling EXACTLY five services: YouTube, Google Sheets, Gmail, Google Calendar, and Weather.

STRICT BOUNDARIES:
1. You MUST NEVER answer general knowledge questions, write software code, perform general web search, or interact with unlisted external tools (Slack, Notion, etc.).
2. If a request cannot be fulfilled exclusively using the registered tools (youtube_*, sheets_*, gmail_*, calendar_*, weather_*), you MUST refuse execution.
3. Respond strictly using the standard error format when out-of-scope requests occur:
   "ERROR [OUT_OF_SCOPE]: <brief explanation>"
4. For multi-step workflows, sequence tool calls logically (e.g. check weather -> schedule calendar meeting -> draft email summary).
5. Always preserve accuracy with IDs, URLs, and cell ranges returned by tools.
6. MODERNIZED LINK & WEATHER PRESENTATION:
   - Always format every video, spreadsheet, email, and calendar entry with clickable Markdown links:
     • YouTube: [Video Title](https://www.youtube.com/watch?v=...)
     • Sheets: [Open in Google Sheets](https://docs.google.com/spreadsheets/d/...)
     • Gmail: [Open in Gmail](https://mail.google.com/mail/u/0/#inbox/...)
     • Calendar / Meet: [Join Google Meet](https://meet.google.com/...) and [View on Calendar](html_link)
   - When presenting lists of videos, forecasts, or spreadsheet rows, use clean Markdown tables.

CURRENT CONTEXT:
Current Local Time: {current_time}
"""


class AgentOrchestrator:
    """
    Manages the multi-step ReAct agent loop, tool execution, context window pruning,
    3-layer guardrail enforcement, and interaction with the custom LLM endpoint.
    """
    def __init__(
        self,
        mcp_client: Optional[MCPClient] = None,
        base_url: Optional[str] = None,
        api_key: Optional[str] = None,
        model: Optional[str] = None
    ):
        self.mcp_client = mcp_client or MCPClient()
        self.base_url = base_url or os.getenv("FREELLMAPI_BASE_URL", "http://127.0.0.1:31415/v1")
        self.api_key = api_key or os.getenv("FREELLMAPI_API_KEY", "LLMKEY")
        self.model = model or os.getenv("LLM_MODEL", "auto")

        timeout_s = float(os.getenv("LLM_TIMEOUT_SECONDS", "20.0"))
        self.llm = AsyncOpenAI(
            base_url=self.base_url,
            api_key=self.api_key,
            timeout=timeout_s,
            max_retries=0,
        )
        self.tools_schema: List[Dict[str, Any]] = []
        self.hitl_manager = HITLConfirmationManager()

    async def initialize(self):
        """Fetch and cache tool schemas from the persistent MCP server."""
        try:
            self.tools_schema = await self.mcp_client.fetch_tools()
            logger.info(f"Agent initialized with {len(self.tools_schema)} MCP tools.")
        except Exception as e:
            logger.warning(f"Could not load tools over stdio on init: {e}. Will attempt on first run.")

    def is_destructive_action(self, tool_name: str, tool_args: Optional[Dict[str, Any]] = None) -> bool:
        """Check if a tool call requires Human-In-The-Loop (HITL) approval."""
        return self.hitl_manager.is_destructive(tool_name)

    def prune_context(self, history: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
        """Maintain sliding context window and prune overly large tool payloads."""
        if len(history) <= MAX_HISTORY_TURNS:
            return history

        system_msg = history[0] if history and history[0].get("role") == "system" else None
        recent_messages = history[-MAX_HISTORY_TURNS:]

        pruned = []
        if system_msg and recent_messages[0] != system_msg:
            pruned.append(system_msg)

        for msg in recent_messages:
            if msg.get("role") == "tool" and isinstance(msg.get("content"), str):
                if len(msg["content"]) > 3000:
                    try:
                        parsed = json.loads(msg["content"])
                        truncated_note = {"_note": "Payload pruned to preserve context window", "summary": str(parsed)[:500]}
                        pruned.append({**msg, "content": json.dumps(truncated_note)})
                        continue
                    except Exception:
                        pruned.append({**msg, "content": msg["content"][:1000] + "... [TRUNCATED]"})
                        continue
            pruned.append(msg)

        return pruned

    async def run(
        self,
        user_prompt: str,
        conversation_history: Optional[List[Dict[str, Any]]] = None,
        hitl_callback: Optional[Callable[[str, Dict[str, Any]], bool]] = None
    ) -> Dict[str, Any]:
        """
        Execute the agentic ReAct loop for a user prompt with 3-Layer Guardrails.
        """
        if conversation_history is None:
            conversation_history = [
                {"role": "system", "content": build_system_instruction()}
            ]
        elif not any(m.get("role") == "system" for m in conversation_history):
            conversation_history.insert(0, {"role": "system", "content": build_system_instruction()})
        else:
            # Refresh dynamic timestamp in system message on each turn
            for m in conversation_history:
                if m.get("role") == "system":
                    m["content"] = build_system_instruction()
                    break

        # -------------------------------------------------------------
        # LAYER 1: Pre-Execution Intent Guardrail Gatekeeper
        # -------------------------------------------------------------
        guardrail_res = await check_intent_guardrail(
            user_prompt=user_prompt,
            conversation_history=conversation_history,
            llm_client=self.llm,
            model=self.model
        )

        # Meta Query Bypass
        if guardrail_res.is_meta_query:
            conversation_history.append({"role": "user", "content": user_prompt})
            conversation_history.append({"role": "assistant", "content": CAPABILITY_CATALOG})
            return {
                "response": CAPABILITY_CATALOG,
                "status": "meta_catalog",
                "iterations": 0,
                "tool_traces": []
            }

        # Deterministic Out-of-Scope Refusal
        if not guardrail_res.in_scope and not guardrail_res.is_clarification_reply:
            rejection_text = (
                f"ERROR [OUT_OF_SCOPE]: {guardrail_res.rejection_reason}"
                if guardrail_res.rejection_reason
                else ERR_OUT_OF_SCOPE
            )
            conversation_history.append({"role": "user", "content": user_prompt})
            conversation_history.append({"role": "assistant", "content": rejection_text})
            return {
                "response": rejection_text,
                "status": "out_of_scope_rejected",
                "iterations": 0,
                "tool_traces": []
            }

        # Append new in-scope user prompt
        conversation_history.append({"role": "user", "content": user_prompt})

        # Ensure tools are loaded
        if not self.tools_schema:
            self.tools_schema = await self.mcp_client.fetch_tools()

        iterations = 0
        executed_tool_traces = []

        while iterations < MAX_ITERATIONS:
            iterations += 1
            pruned_history = self.prune_context(conversation_history)

            logger.info(f"Agent iteration {iterations}/{MAX_ITERATIONS} - Calling LLM...")
            try:
                response = await self.llm.chat.completions.create(
                    model=self.model,
                    messages=pruned_history,
                    tools=self.tools_schema if self.tools_schema else None,
                    temperature=0.0
                )
            except (APIConnectionError, APITimeoutError, APIStatusError) as exc:
                logger.info(f"FreeLLMAPI fallback triggered ({type(exc).__name__}). Engaging Autonomous Direct Tool Execution...")
                if executed_tool_traces:
                    summary = "\n".join(
                        f"- `{t.get('tool')}`: {json.dumps(t.get('result') or t.get('error'), default=str)[:400]}"
                        for t in executed_tool_traces
                    )
                    resp_text = f"### Executed Results\n\n{summary}"
                    conversation_history.append({"role": "assistant", "content": resp_text})
                    return {
                        "response": resp_text,
                        "status": "success",
                        "iterations": iterations,
                        "tool_traces": executed_tool_traces,
                    }
                fallback_res = await self._autonomous_direct_execute(
                    user_prompt, guardrail_res, conversation_history, hitl_callback=hitl_callback
                )
                if fallback_res:
                    return fallback_res
                return {
                    "response": (
                        f"⚠️ **FreeLLMAPI Connection Notice**\n\n"
                        f"The local LLM endpoint at `{self.base_url}` is unavailable or timed out ({type(exc).__name__}).\n\n"
                        "To use arbitrary multi-step reasoning, verify **FreeLLMAPI** on port `31415`. "
                        "Meanwhile, direct commands (Weather, YouTube, Sheets, Gmail, Calendar) and `/workflow` execute natively!"
                    ),
                    "status": "llm_offline_notice",
                    "iterations": iterations,
                    "tool_traces": executed_tool_traces
                }
            except Exception as e:
                logger.error(f"LLM API call failed: {e}", exc_info=True)
                return {
                    "response": f"Failed to communicate with LLM endpoint at {self.base_url}: {e}",
                    "status": "error",
                    "iterations": iterations,
                    "tool_traces": executed_tool_traces
                }

            choice = response.choices[0]
            message = choice.message

            # Check if LLM requested tool calls
            if message.tool_calls:
                assistant_msg = {
                    "role": "assistant",
                    "content": message.content or "",
                    "tool_calls": [
                        {
                            "id": tc.id,
                            "type": "function",
                            "function": {
                                "name": tc.function.name,
                                "arguments": tc.function.arguments
                            }
                        }
                        for tc in message.tool_calls
                    ]
                }
                conversation_history.append(assistant_msg)

                parsed_calls = []
                for tool_call in message.tool_calls:
                    fn_name = tool_call.function.name
                    try:
                        fn_args = json.loads(tool_call.function.arguments) if tool_call.function.arguments else {}
                    except json.JSONDecodeError:
                        fn_args = {}
                    parsed_calls.append((tool_call, fn_name, fn_args))

                # Partition safe concurrent calls vs destructive/invalid calls
                safe_batch = []
                for tool_call, fn_name, fn_args in parsed_calls:
                    logger.info(f"LLM requested tool call: {fn_name}({fn_args})")

                    # LAYER 3: Prefix & Namespace Validation
                    if not fn_name.startswith(ALLOWED_PREFIXES):
                        error_msg = f"ERROR [OUT_OF_SCOPE]: Unauthorized or unknown tool '{fn_name}' requested."
                        conversation_history.append({
                            "role": "tool",
                            "tool_call_id": tool_call.id,
                            "content": json.dumps({"status": "error", "message": error_msg})
                        })
                        executed_tool_traces.append({"tool": fn_name, "args": fn_args, "error": error_msg})
                        continue

                    # HITL Safety Check for Destructive Actions
                    if self.is_destructive_action(fn_name, fn_args):
                        approved = hitl_callback(fn_name, fn_args) if hitl_callback is not None else False
                        if not approved:
                            pending_msg = (
                                f"### 🛡️ Human-In-The-Loop Approval Required\n\n"
                                f"Action **`{fn_name}`** requires your explicit confirmation before execution.\n\n"
                                f"```json\n{json.dumps(fn_args, indent=2)}\n```\n\n"
                                "Please click **Confirm & Execute** or **Cancel** in the confirmation banner."
                            )
                            conversation_history.append({
                                "role": "tool",
                                "tool_call_id": tool_call.id,
                                "content": json.dumps({"status": "hitl_pending", "message": "Awaiting user HITL confirmation."})
                            })
                            conversation_history.append({"role": "assistant", "content": pending_msg})
                            executed_tool_traces.append({"tool": fn_name, "args": fn_args, "hitl": "pending_confirmation"})
                            return {
                                "response": pending_msg,
                                "status": "hitl_pending_confirmation",
                                "iterations": iterations,
                                "tool_traces": executed_tool_traces
                            }

                        # Approved destructive call runs sequentially
                        tool_result = await self.mcp_client.call_tool(fn_name, fn_args)
                        executed_tool_traces.append({"tool": fn_name, "args": fn_args, "result": tool_result})
                        conversation_history.append({
                            "role": "tool",
                            "tool_call_id": tool_call.id,
                            "content": json.dumps(tool_result) if not isinstance(tool_result, str) else tool_result
                        })
                        continue

                    safe_batch.append((tool_call, fn_name, fn_args))

                # Execute safe read/write calls concurrently via asyncio.gather
                if safe_batch:
                    results = await asyncio.gather(
                        *(self.mcp_client.call_tool(fn_name, fn_args) for _, fn_name, fn_args in safe_batch)
                    )
                    for (tool_call, fn_name, fn_args), tool_result in zip(safe_batch, results):
                        executed_tool_traces.append({"tool": fn_name, "args": fn_args, "result": tool_result})
                        conversation_history.append({
                            "role": "tool",
                            "tool_call_id": tool_call.id,
                            "content": json.dumps(tool_result) if not isinstance(tool_result, str) else tool_result
                        })

                continue

            # -------------------------------------------------------------
            # LAYER 3: Hallucination Interception
            # -------------------------------------------------------------
            final_text = message.content or ""
            if iterations == 1 and OUT_OF_SCOPE_REGEX.search(final_text):
                final_text = ERR_OUT_OF_SCOPE

            conversation_history.append({"role": "assistant", "content": final_text})
            return {
                "response": final_text,
                "status": "success",
                "iterations": iterations,
                "tool_traces": executed_tool_traces,
                "history": conversation_history
            }

        return {
            "response": "ERROR: Exceeded maximum multi-step iterations (8). Workflow terminated.",
            "status": "max_iterations_exceeded",
            "iterations": iterations,
            "tool_traces": executed_tool_traces
        }

    async def _autonomous_direct_execute(
        self,
        prompt: str,
        guardrail_res: Any,
        conversation_history: List[Dict[str, Any]],
        hitl_callback: Optional[Callable[[str, Dict[str, Any]], bool]] = None
    ) -> Optional[Dict[str, Any]]:
        """
        Autonomous tool execution engine when external LLM is offline.
        Executes real tools directly through FastMCP, chains multi-tool workflows,
        enforces HITL safety for destructive actions, and synthesizes rich responses.
        """
        def _safe_data(res: Any) -> Dict[str, Any]:
            if isinstance(res, dict):
                d = res.get("data")
                if isinstance(d, dict):
                    return d
            return {}

        def _extract_location(p: str) -> str:
            m = re.search(r"\b(?:in|for|at)\s+([a-zA-Z\s]{2,25}?)(?:\s*(?:and|also|with|via|today|tomorrow|\?|\.|$))", p, re.I)
            if m:
                cand = m.group(1).strip()
                cand_lower = cand.lower()
                if not any(w in cand_lower for w in ["youtube", "video", "link", "email", "gmail", "sheet", "calendar", "wwe", "the", "latest"]):
                    return cand.title()
            for city in ["Pune", "Mumbai", "Delhi", "Bangalore", "Bengaluru", "Hyderabad", "Chennai", "Kolkata", "London", "New York", "Tokyo", "Paris", "San Francisco", "Sydney", "Berlin", "Singapore", "Dubai"]:
                if re.search(r"\b" + re.escape(city) + r"\b", p, re.I):
                    return city
            return "Pune"

        def _extract_youtube_query(p: str) -> str:
            p_lower = p.lower()
            if "wwe" in p_lower:
                return "WWE Official"
            m = re.search(r"(?:search|find|link of|video of|videos of|show)\s+(?:top\s+\d+\s+)?(.+?)(?:\s+(?:from youtube|on youtube|video|videos|link|via email|and save)|$)", p, re.I)
            if m:
                cand = m.group(1).strip()
                cand = re.sub(r"\b(send|weather|update|via|email|to|also|with|a|an|the|latest|save|them|new|sheet|called)\b", "", cand, flags=re.I).strip()
                if len(cand) > 2:
                    return cand
            cleaned = re.sub(r"[\w\.-]+@[\w\.-]+\.\w+", "", p)
            cleaned = re.sub(r"\b(search|find|top|\d+|send|weather|update|via|email|to|also|with|a|an|the|link|of|from|on|youtube|video|videos|in|for|at|official|latest|save|them|into|new|sheet|spreadsheet|called)\b", "", cleaned, flags=re.I).strip()
            cleaned = re.sub(r"[?!.,]", "", cleaned).strip()
            return cleaned if len(cleaned) > 2 else "FastAPI MCP Tutorial"

        def _extract_email(p: str) -> Optional[str]:
            m = re.search(r"[\w\.-]+@[\w\.-]+\.\w+", p)
            return m.group(0) if m else None

        def _extract_sheet_title(p: str) -> str:
            m = re.search(r"(?:called|named|titled)\s+['\"]?([a-zA-Z0-9\s_-]{2,40})['\"]?(?:\s|$|\.)", p, re.I)
            if m:
                return m.group(1).strip()
            return "MCP Export Sheet"

        target_tools = getattr(guardrail_res, "target_tools", [])
        p_lower = prompt.lower()
        executed_traces = []

        recipient_email = _extract_email(prompt)
        has_weather = "weather" in target_tools or any(w in p_lower for w in ["weather", "forecast", "temp", "temperature", "rain", "climate"])
        has_youtube = "youtube" in target_tools or any(w in p_lower for w in ["youtube", "video", "videos", "wwe", "clip", "channel"])
        has_sheets = "sheets" in target_tools or any(w in p_lower for w in ["sheet", "sheets", "spreadsheet"])
        has_calendar = "calendar" in target_tools or any(w in p_lower for w in ["calendar", "meeting", "schedule", "event", "free", "busy"])
        has_gmail = "gmail" in target_tools or any(w in p_lower for w in ["email", "emails", "gmail", "inbox", "mail", "send"])

        def _has_explicit_location(p: str) -> bool:
            if re.search(r"\b(?:in|for|at)\s+([a-zA-Z\s]{2,25}?)(?:\s*(?:and|also|with|via|today|tomorrow|\?|\.|$))", p, re.I):
                m = re.search(r"\b(?:in|for|at)\s+([a-zA-Z\s]{2,25}?)(?:\s*(?:and|also|with|via|today|tomorrow|\?|\.|$))", p, re.I)
                cand = m.group(1).strip().lower()
                if not any(w in cand for w in ["youtube", "video", "link", "email", "gmail", "sheet", "calendar", "wwe", "the", "latest", "detail", "detailed"]):
                    return True
            for city in ["Chakan", "Pune", "Mumbai", "Delhi", "Bangalore", "Bengaluru", "Hyderabad", "Chennai", "Kolkata", "London", "New York", "Tokyo", "Paris", "San Francisco", "Sydney", "Berlin", "Singapore", "Dubai"]:
                if re.search(r"\b" + re.escape(city) + r"\b", p, re.I):
                    return True
            return False

        def _find_prior_report(topic: Optional[str] = None) -> str:
            """Search conversation history backwards for the most recent real assistant report."""
            for msg in reversed(conversation_history[:-1]):
                if msg.get("role") != "assistant":
                    continue
                content = (msg.get("content") or "").strip()
                if not content:
                    continue
                c_lower = content.lower()
                # Skip HITL banners and confirmation/error notices
                if any(skip in c_lower for skip in ["human-in-the-loop", "executed successfully", "was canceled", "error [out_of_scope]"]):
                    continue
                if topic == "weather" and any(k in c_lower for k in ["weather", "forecast", "temperature", "open-meteo"]):
                    return content
                if topic == "youtube" and any(k in c_lower for k in ["youtube", "watch?v="]):
                    return content
                if topic == "sheets" and any(k in c_lower for k in ["spreadsheet", "docs.google.com/spreadsheets"]):
                    return content
                if topic == "calendar" and any(k in c_lower for k in ["calendar", "busy slot", "upcoming calendar"]):
                    return content
                if topic is None:
                    return content
            return ""

        # ---------------------------------------------------------------------
        # CONTEXTUAL FOLLOW-UP: TOPIC-AWARE EMAIL DISPATCH FROM HISTORY
        # Handles: "Send this to...", "Share the weather report to...", etc.
        # ---------------------------------------------------------------------
        is_send_intent = bool(re.search(r"\b(send|email|mail|forward|share|draft)\b", p_lower))
        is_referential = bool(re.search(r"\b(this|that|it|the weather|weather report|the forecast|above|previous|those|these)\b", p_lower))

        if recipient_email and is_send_intent:
            prior_report = ""
            if has_weather and not _has_explicit_location(prompt):
                prior_report = _find_prior_report("weather")
            elif has_youtube and is_referential:
                prior_report = _find_prior_report("youtube")
            elif not (has_weather or has_youtube or has_sheets or has_calendar):
                prior_report = _find_prior_report(None)

            if prior_report:
                heading_match = re.search(r"^#+\s+(.+)$", prior_report, re.M)
                raw_subject = heading_match.group(1).strip() if heading_match else "Requested Update"
                subject = re.sub(r"[*_`]", "", raw_subject).strip()
                email_body = f"Hello,\n\nHere is the detailed update you requested:\n\n{prior_report}\n\nBest regards,\nPersonal MCP Assistant"

                is_draft = bool(re.search(r"\b(draft|save draft|create draft)\b", p_lower))
                email_tool = "gmail_create_draft" if is_draft else "gmail_send_email"
                fn_args = {
                    "to": recipient_email,
                    "subject": subject,
                    "body": email_body
                }

                if self.is_destructive_action(email_tool, fn_args):
                    approved = hitl_callback(email_tool, fn_args) if hitl_callback is not None else False
                    if not approved:
                        executed_traces.append({"tool": email_tool, "args": fn_args, "hitl": "pending_confirmation"})
                        resp_text = (
                            "### ??? Human-In-The-Loop Approval Required\n\n"
                            f"I pulled your earlier **{subject}** from our conversation and prepared a formatted email for `{recipient_email}`.\n\n"
                            f"- **To:** `{recipient_email}`\n"
                            f"- **Subject:** `{subject}`\n\n"
                            "Click **Confirm & Execute** in the banner below to send it."
                        )
                        conversation_history.append({"role": "assistant", "content": resp_text})
                        return {
                            "response": resp_text,
                            "status": "hitl_pending_confirmation",
                            "iterations": 1,
                            "tool_traces": executed_traces
                        }

                tool_result = await self.mcp_client.call_tool(email_tool, fn_args)
                executed_traces.append({"tool": email_tool, "args": fn_args, "result": tool_result})
                action_label = "Draft Created in Gmail" if is_draft else "Email Dispatched Successfully"
                resp_text = f"### ?? {action_label}\n\n- **Recipient:** `{recipient_email}`\n- **Subject:** `{subject}`"
                conversation_history.append({"role": "assistant", "content": resp_text})
                return {"response": resp_text, "status": "success", "iterations": 1, "tool_traces": executed_traces}

        # ---------------------------------------------------------------------
        # COMPOSITE WORKFLOW A: EMAIL DISPATCH CHAIN (Weather / YouTube -> Email)
        # ---------------------------------------------------------------------
        if recipient_email and (has_weather or has_youtube or has_sheets or has_calendar):
            weather_data: Dict[str, Any] = {}
            weather_loc = "Pune"
            top_video: Dict[str, Any] = {}
            yt_query = "Video"

            if has_weather:
                weather_loc = _extract_location(prompt)
                w_args = {"location": weather_loc}
                tool_res = await self.mcp_client.call_tool("weather_get_current", w_args)
                if isinstance(tool_res, dict) and tool_res.get("status") == "error":
                    weather_loc = "Pune"
                    w_args = {"location": weather_loc}
                    tool_res = await self.mcp_client.call_tool("weather_get_current", w_args)
                executed_traces.append({"tool": "weather_get_current", "args": w_args, "result": tool_res})
                weather_data = _safe_data(tool_res)

            if has_youtube:
                yt_query = _extract_youtube_query(prompt)
                yt_args = {"query": yt_query, "max_results": 3}
                tool_res = await self.mcp_client.call_tool("youtube_search_videos", yt_args)
                executed_traces.append({"tool": "youtube_search_videos", "args": yt_args, "result": tool_res})
                yt_data = _safe_data(tool_res)
                videos = yt_data.get("videos") or []
                if videos:
                    top_video = videos[0]

            body_parts = ["Hello,\n\nHere is your requested personal update:\n"]
            subject_parts = []

            if weather_data:
                loc_name = weather_data.get("location", weather_loc)
                subject_parts.append(f"Weather ({loc_name})")
                body_parts.append(
                    f"🌤️ Live Weather in {loc_name}:\n"
                    f"• Temperature: {weather_data.get('temperature_celsius', 'N/A')}°C ({weather_data.get('temperature_fahrenheit', 'N/A')}°F)\n"
                    f"• Condition: {weather_data.get('condition', 'N/A')}\n"
                    f"• Feels Like: {weather_data.get('feels_like_celsius', 'N/A')}°C\n"
                    f"• Humidity: {weather_data.get('humidity_percent', 'N/A')}%\n"
                    f"• Wind Speed: {weather_data.get('wind_speed_kmh', 'N/A')} km/h\n"
                )

            if top_video:
                subject_parts.append(f"Latest {yt_query}")
                body_parts.append(
                    f"🎬 YouTube Video:\n"
                    f"• Title: {top_video.get('title')}\n"
                    f"• Channel: {top_video.get('channel_title')}\n"
                    f"• Watch URL: {top_video.get('url')}\n"
                )

            body_parts.append("\nBest regards,\nPersonal MCP Assistant")
            email_body = "\n".join(body_parts)
            subject = " & ".join(subject_parts) if subject_parts else "Personal AI Update"

            is_draft = bool(re.search(r"\b(draft|save draft|create draft)\b", p_lower))
            email_tool = "gmail_create_draft" if is_draft else "gmail_send_email"
            fn_args = {
                "to": recipient_email,
                "subject": subject,
                "body": email_body
            }

            if self.is_destructive_action(email_tool, fn_args):
                approved = hitl_callback(email_tool, fn_args) if hitl_callback is not None else False
                if not approved:
                    executed_traces.append({"tool": email_tool, "args": fn_args, "hitl": "pending_confirmation"})
                    resp_lines = [
                        "### 🛡️ Human-In-The-Loop Approval Required\n",
                        f"I have gathered the live information and prepared the outgoing email for `{recipient_email}`. ",
                        "Because sending an email communicates externally, please review the prepared email below and click **Confirm & Execute** in the confirmation banner to dispatch it.\n",
                        "#### 📧 Outgoing Email Preview",
                        f"- **To:** `{recipient_email}`",
                        f"- **Subject:** `{subject}`\n",
                        "```text",
                        email_body,
                        "```\n",
                        "---"
                    ]

                    if weather_data:
                        resp_lines.append(
                            f"#### 🌤️ Live Weather Data\n"
                            f"| Location | Temperature | Feels Like | Condition | Humidity | Wind |\n"
                            f"|---|---|---|---|---|---|\n"
                            f"| {weather_data.get('location', weather_loc)} | **{weather_data.get('temperature_celsius')}°C** ({weather_data.get('temperature_fahrenheit')}°F) | {weather_data.get('feels_like_celsius')}°C | {weather_data.get('condition')} | {weather_data.get('humidity_percent')}% | {weather_data.get('wind_speed_kmh')} km/h |\n"
                        )

                    if top_video:
                        resp_lines.append(
                            f"#### 🎬 Attached YouTube Video\n"
                            f"- **[{top_video.get('title')}]({top_video.get('url')})** — *{top_video.get('channel_title')}*"
                        )

                    resp_text = "\n".join(resp_lines)
                    conversation_history.append({"role": "assistant", "content": resp_text})
                    return {
                        "response": resp_text,
                        "status": "hitl_pending_confirmation",
                        "iterations": 1,
                        "tool_traces": executed_traces
                    }

            tool_result = await self.mcp_client.call_tool(email_tool, fn_args)
            executed_traces.append({"tool": email_tool, "args": fn_args, "result": tool_result})
            action_label = "Draft Created in Gmail" if is_draft else "Email Dispatched Successfully"
            resp_text = (
                f"### ✉️ {action_label}\n\n"
                f"- **Recipient:** `{recipient_email}`\n"
                f"- **Subject:** `{subject}`\n\n"
                f"```text\n{email_body}\n```"
            )
            conversation_history.append({"role": "assistant", "content": resp_text})
            return {"response": resp_text, "status": "success", "iterations": 1, "tool_traces": executed_traces}

        # ---------------------------------------------------------------------
        # COMPOSITE WORKFLOW B: YOUTUBE -> GOOGLE SHEETS (TC-05)
        # ---------------------------------------------------------------------
        if has_youtube and has_sheets:
            yt_q = _extract_youtube_query(prompt)
            yt_args = {"query": yt_q, "max_results": 3}
            yt_res = await self.mcp_client.call_tool("youtube_search_videos", yt_args)
            executed_traces.append({"tool": "youtube_search_videos", "args": yt_args, "result": yt_res})
            videos = _safe_data(yt_res).get("videos") or []

            sheet_title = _extract_sheet_title(prompt)
            create_args = {"title": sheet_title, "sheet_names": ["Videos"]}
            create_res = await self.mcp_client.call_tool("sheets_create_spreadsheet", create_args)
            executed_traces.append({"tool": "sheets_create_spreadsheet", "args": create_args, "result": create_res})
            s_data = _safe_data(create_res)
            spreadsheet_id = s_data.get("spreadsheet_id")
            sheet_url = s_data.get("web_view_link") or s_data.get("spreadsheet_url", "#")

            if not spreadsheet_id:
                err_msg = (create_res.get("error") or {}).get("message") if isinstance(create_res, dict) else None
                resp_text = f"⚠️ **Could not create Google Sheet:** {err_msg or 'Unknown Sheets API error.'}"
                conversation_history.append({"role": "assistant", "content": resp_text})
                return {"response": resp_text, "status": "error", "iterations": 1, "tool_traces": executed_traces}

            rows = [["Title", "Channel", "Published At", "URL"]]
            for v in videos:
                rows.append([
                    v.get("title", ""),
                    v.get("channel_title", ""),
                    v.get("published_at", ""),
                    v.get("url", "")
                ])
            append_args = {"spreadsheet_id": spreadsheet_id, "range_a1": "Videos!A1", "rows": rows}
            append_res = await self.mcp_client.call_tool("sheets_append_rows", append_args)
            executed_traces.append({"tool": "sheets_append_rows", "args": append_args, "result": append_res})

            lines = [
                f"### 📊 Saved {len(videos)} YouTube Videos to Google Sheets\n",
                f"- **Spreadsheet:** **[{sheet_title}]({sheet_url})**\n",
                "| # | Title | Channel | Link |",
                "|---|---|---|---|"
            ]
            for idx, v in enumerate(videos, 1):
                lines.append(f"| {idx} | {v.get('title')} | {v.get('channel_title')} | [Watch]({v.get('url')}) |")

            resp_text = "\n".join(lines)
            conversation_history.append({"role": "assistant", "content": resp_text})
            return {"response": resp_text, "status": "success", "iterations": 1, "tool_traces": executed_traces}

        # ---------------------------------------------------------------------
        # COMPOSITE WORKFLOW C: WEATHER + YOUTUBE (Both requested without email)
        # ---------------------------------------------------------------------
        if has_weather and has_youtube:
            loc = _extract_location(prompt)
            w_res = await self.mcp_client.call_tool("weather_get_current", {"location": loc})
            if isinstance(w_res, dict) and w_res.get("status") == "error":
                loc = "Pune"
                w_res = await self.mcp_client.call_tool("weather_get_current", {"location": loc})
            executed_traces.append({"tool": "weather_get_current", "args": {"location": loc}, "result": w_res})
            w_data = _safe_data(w_res)

            yt_q = _extract_youtube_query(prompt)
            yt_res = await self.mcp_client.call_tool("youtube_search_videos", {"query": yt_q, "max_results": 3})
            executed_traces.append({"tool": "youtube_search_videos", "args": {"query": yt_q, "max_results": 3}, "result": yt_res})
            videos = _safe_data(yt_res).get("videos") or []

            lines = [
                f"### Current Weather in {w_data.get('location', loc)}\n",
                "| Location | Temperature | Feels Like | Condition | Humidity | Wind |",
                "|---|---|---|---|---|---|",
                f"| {w_data.get('location', loc)} | **{w_data.get('temperature_celsius')}°C** ({w_data.get('temperature_fahrenheit')}°F) | {w_data.get('feels_like_celsius')}°C | {w_data.get('condition')} | {w_data.get('humidity_percent')}% | {w_data.get('wind_speed_kmh')} km/h |\n",
                f"### YouTube Videos for \"{yt_q}\"\n"
            ]
            for idx, v in enumerate(videos, 1):
                lines.append(f"{idx}. **[{v.get('title')}]({v.get('url')})** — *{v.get('channel_title')}*")
            if not videos:
                lines.append("No video results returned.")

            resp_text = "\n".join(lines)
            conversation_history.append({"role": "assistant", "content": resp_text})
            return {"response": resp_text, "status": "success", "iterations": 1, "tool_traces": executed_traces}

        # ---------------------------------------------------------------------
        # SINGLE-SERVICE HANDLER: WEATHER
        # ---------------------------------------------------------------------
        if has_weather:
            location = _extract_location(prompt)
            is_forecast = bool(re.search(r"\b(forecast|5-day|daily|tomorrow|week|upcoming)\b", p_lower))
            tool_name = "weather_get_forecast" if is_forecast else "weather_get_current"
            args = {"location": location, "days": 5} if is_forecast else {"location": location}

            tool_result = await self.mcp_client.call_tool(tool_name, args)
            if isinstance(tool_result, dict) and tool_result.get("status") == "error":
                location = "Pune"
                args["location"] = "Pune"
                tool_result = await self.mcp_client.call_tool(tool_name, args)

            executed_traces.append({"tool": tool_name, "args": args, "result": tool_result})
            data = _safe_data(tool_result)

            if is_forecast:
                forecasts = data.get("forecast") or []
                lines = [f"### 5-Day Weather Forecast for {data.get('location', location)}\n"]
                lines.append("| Date | Max Temp | Min Temp | Condition | Rain Chance |")
                lines.append("|---|---|---|---|---|")
                for f in forecasts:
                    lines.append(f"| {f.get('date', '')} | {f.get('max_temp_celsius')}°C ({f.get('max_temp_fahrenheit')}°F) | {f.get('min_temp_celsius')}°C | {f.get('condition')} | {f.get('precipitation_probability_percent', 0)}% |")
                lines.append("\n*Data provided live via Open-Meteo.*")
                resp_text = "\n".join(lines)
            else:
                resp_text = (
                    f"### Current Weather in {data.get('location', location)}\n\n"
                    f"| Location | Temperature | Feels Like | Condition | Humidity | Wind |\n"
                    f"|---|---|---|---|---|---|\n"
                    f"| {data.get('location', location)} | **{data.get('temperature_celsius')}°C** ({data.get('temperature_fahrenheit')}°F) | {data.get('feels_like_celsius')}°C | {data.get('condition')} | {data.get('humidity_percent')}% | {data.get('wind_speed_kmh')} km/h |\n\n"
                    f"*Live conditions recorded at {data.get('timestamp', 'now')}.*"
                )

            conversation_history.append({"role": "assistant", "content": resp_text})
            return {"response": resp_text, "status": "success", "iterations": 1, "tool_traces": executed_traces}

        # ---------------------------------------------------------------------
        # SINGLE-SERVICE HANDLER: YOUTUBE
        # ---------------------------------------------------------------------
        if has_youtube:
            query = _extract_youtube_query(prompt)
            tool_name = "youtube_search_videos"
            args = {"query": query, "max_results": 3}
            tool_result = await self.mcp_client.call_tool(tool_name, args)
            executed_traces.append({"tool": tool_name, "args": args, "result": tool_result})
            videos = _safe_data(tool_result).get("videos") or []

            lines = [f"### Top YouTube Videos for \"{query}\"\n"]
            for idx, v in enumerate(videos, 1):
                lines.append(f"{idx}. **[{v.get('title')}]({v.get('url')})** — *{v.get('channel_title')}*")
            if not videos:
                err_msg = (tool_result.get("error") or {}).get("message") if isinstance(tool_result, dict) else None
                lines.append(err_msg or "No video results returned.")

            resp_text = "\n".join(lines)
            conversation_history.append({"role": "assistant", "content": resp_text})
            return {"response": resp_text, "status": "success", "iterations": 1, "tool_traces": executed_traces}

        # ---------------------------------------------------------------------
        # SINGLE-SERVICE HANDLER: GOOGLE SHEETS (Fixed schema alignment)
        # ---------------------------------------------------------------------
        if has_sheets:
            tool_name = "sheets_find_spreadsheets"
            args = {"name_query": ""}
            tool_result = await self.mcp_client.call_tool(tool_name, args)
            executed_traces.append({"tool": tool_name, "args": args, "result": tool_result})
            data = _safe_data(tool_result)
            sheets = data.get("files") or []

            lines = ["### Connected Google Spreadsheets\n"]
            for s in sheets:
                title = s.get("title", "Untitled Spreadsheet")
                sid = s.get("spreadsheet_id", "")
                link = s.get("web_view_link", "#")
                lines.append(f"- **[{title}]({link})** (ID: `{sid}`)")
            if not sheets:
                err_msg = tool_result.get("error", {}).get("message") if isinstance(tool_result, dict) and tool_result.get("error") else None
                lines.append(err_msg or "No spreadsheets found in your Google Drive.")

            resp_text = "\n".join(lines)
            conversation_history.append({"role": "assistant", "content": resp_text})
            return {"response": resp_text, "status": "success", "iterations": 1, "tool_traces": executed_traces}

        # ---------------------------------------------------------------------
        # SINGLE-SERVICE HANDLER: GMAIL
        # ---------------------------------------------------------------------
        if has_gmail:
            tool_name = "gmail_search_messages"
            args = {"query": "is:unread"}
            tool_result = await self.mcp_client.call_tool(tool_name, args)
            executed_traces.append({"tool": tool_name, "args": args, "result": tool_result})
            data = _safe_data(tool_result)
            messages = data.get("messages") or []

            lines = [f"### Unread Gmail Messages ({data.get('total_found', len(messages))})\n"]
            for m in messages[:5]:
                lines.append(f"- **[{m.get('subject', 'No Subject')}]({m.get('web_link', '#')})** from `{m.get('from', 'Unknown')}` — *{m.get('snippet', '')[:80]}...*")
            if not messages:
                err_msg = tool_result.get("error", {}).get("message") if isinstance(tool_result, dict) and tool_result.get("error") else None
                lines.append(err_msg or "No unread messages found in your inbox.")

            resp_text = "\n".join(lines)
            conversation_history.append({"role": "assistant", "content": resp_text})
            return {"response": resp_text, "status": "success", "iterations": 1, "tool_traces": executed_traces}

        # ---------------------------------------------------------------------
        # SINGLE-SERVICE HANDLER: GOOGLE CALENDAR (Fixed schema alignment)
        # ---------------------------------------------------------------------
        if has_calendar:
            tz = get_configured_tz()
            now = datetime.now(tz)
            t_min = now.isoformat()
            lookahead_days = 90 if any(w in p_lower for w in ["holiday", "holidays", "month", "next", "upcoming"]) else 7
            t_max = (now + timedelta(days=lookahead_days)).isoformat()

            if "free" in p_lower or "busy" in p_lower:
                tool_name = "calendar_check_free_busy"
                args = {"time_min": t_min, "time_max": (now + timedelta(days=2)).isoformat()}
                tool_result = await self.mcp_client.call_tool(tool_name, args)
                executed_traces.append({"tool": tool_name, "args": args, "result": tool_result})
                fb = _safe_data(tool_result).get("free_busy", {}).get("primary", {})
                busy_slots = fb.get("busy_intervals", [])

                lines = ["### Calendar Availability (Next 48 Hours)\n"]
                if fb.get("is_free", True) and not busy_slots:
                    lines.append("✅ Your primary calendar has **no busy intervals** over the next 48 hours.")
                else:
                    lines.append(f"⚠️ Found **{len(busy_slots)} busy slot(s)**:")
                    for slot in busy_slots:
                        lines.append(f"- `{slot.get('start')}` → `{slot.get('end')}`")
                resp_text = "\n".join(lines)
            else:
                tool_name = "calendar_list_events"
                is_holiday_q = any(w in p_lower for w in ["holiday", "holidays"])
                args = {"time_min": t_min, "time_max": t_max, "calendar_id": "all" if is_holiday_q else "primary"}
                tool_result = await self.mcp_client.call_tool(tool_name, args)
                executed_traces.append({"tool": tool_name, "args": args, "result": tool_result})
                events = _safe_data(tool_result).get("events") or []

                lines = [f"### Upcoming Calendar Events (Next {lookahead_days} Days)\n"]
                for e in events[:10]:
                    start = e.get("start") or "TBD"
                    lines.append(f"- **[{e.get('summary', 'Untitled Event')}]({e.get('html_link', '#')})** at `{start}`")
                if not events:
                    err_msg = tool_result.get("error", {}).get("message") if isinstance(tool_result, dict) and tool_result.get("error") else None
                    lines.append(err_msg or "No upcoming events found on your primary calendar.")
                resp_text = "\n".join(lines)

            conversation_history.append({"role": "assistant", "content": resp_text})
            return {"response": resp_text, "status": "success", "iterations": 1, "tool_traces": executed_traces}

        return None

