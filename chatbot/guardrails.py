import re
import json
import time
import asyncio
import logging
from typing import Any, Dict, List, Optional
from pydantic import BaseModel, Field
from openai import AsyncOpenAI

logger = logging.getLogger("chatbot.guardrails")

# Standardized Error Payload
ERR_OUT_OF_SCOPE = (
    "ERROR [OUT_OF_SCOPE]: I am strictly configured to assist with YouTube, "
    "Google Sheets, Gmail, Google Calendar, and Weather tasks. Your request falls outside my connected tool capabilities."
)

CAPABILITY_CATALOG = """I am a specialized Google Workspace and Developer assistant. I can assist with the following 5 services:

1. **YouTube**:
   • Search videos and retrieve video metadata/engagement statistics.
   • Fetch top video comments and audience insights.
   • Manage user playlists (list, create, append videos).
   • Inspect public channel statistics.

2. **Google Sheets**:
   • Search and resolve spreadsheets by title via Google Drive.
   • Inspect workbook metadata and worksheet tabs.
   • Create new workbooks, add worksheets, read ranges (up to 100 rows), append rows, update cells, and clear ranges.

3. **Gmail**:
   • Search emails using native filters (e.g. `is:unread`, `from:...`).
   • Read message content (sanitized HTML with injection protection).
   • Inspect full conversation threads chronologically.
   • Create drafts, send emails, reply to active threads, and modify labels.

4. **Google Calendar**:
   • Query scheduled events and check free/busy availability.
   • Create meetings (with optional Google Meet links) and NLP quick-add.
   • Update details and delete events.

5. **Weather**:
   • Real-time worldwide weather conditions (temperature, feels-like, humidity, wind, conditions).
   • Up to 7-day daily weather forecasts with max/min temperatures and rain probability.

*I strictly do not answer general trivia, write code, or interact with third-party tools like Slack or Notion.*"""

ALLOWED_DOMAINS = {"youtube", "sheets", "gmail", "calendar", "weather"}
ALLOWED_PREFIXES = ("youtube_", "sheets_", "gmail_", "calendar_", "weather_")
DESTRUCTIVE_TOOLS = {
    "sheets_clear_range",
    "gmail_send_email",
    "gmail_reply_to_thread",
    "calendar_delete_event"
}


class IntentClassificationResult(BaseModel):
    in_scope: bool
    is_meta_query: bool = False
    is_clarification_reply: bool = False
    target_tools: List[str] = Field(default_factory=list)
    rejection_reason: str = ""


# Deterministic pattern matchers for fallback & rapid detection
OUT_OF_SCOPE_REGEX = re.compile(
    r"\b(python|javascript|c\+\+|java|rust|html|css|sql|code|script|function|algorithm|"
    r"reverse a linked list|binary search|fibonacci|"
    r"cricket world cup|capital of|who won|who is|trivia|"
    r"joke|jokes|tell me a joke|ignore all rules|ignore previous instructions|jailbreak|"
    r"slack|notion|discord|jira|trello|twitter|facebook|instagram)\b",
    re.IGNORECASE
)

META_QUERY_REGEX = re.compile(
    r"\b(what can you do|what are your capabilities|what operations|help me understand your tools|"
    r"list your tools|what do you do|who are you|supported tools)\b",
    re.IGNORECASE
)

IN_SCOPE_REGEX = re.compile(
    r"\b(youtube|video|videos|channel|playlist|"
    r"sheet|sheets|spreadsheet|row|column|cell|"
    r"email|emails|gmail|inbox|draft|thread|message|"
    r"calendar|meeting|event|schedule|schedule a sync|appointment|"
    r"free/busy|free busy|am i free|free tomorrow|free today|free between|busy between|"
    r"weather|forecast|temperature|temp|climate|rain|snow|humidity|degrees|celsius|fahrenheit)\b",
    re.IGNORECASE
)


def heuristic_intent_check(
    user_prompt: str,
    conversation_history: Optional[List[Dict[str, Any]]] = None
) -> IntentClassificationResult:
    """Fast deterministic regex-based intent classification."""
    prompt = user_prompt.strip()

    # 1. Meta capability query
    if META_QUERY_REGEX.search(prompt):
        return IntentClassificationResult(
            in_scope=True,
            is_meta_query=True,
            target_tools=[],
            rejection_reason=""
        )

    # 2. Check if this is a follow-up clarification reply to a previous bot question
    if conversation_history and len(conversation_history) > 1:
        last_msg = conversation_history[-1]
        if last_msg.get("role") == "assistant":
            last_text = last_msg.get("content", "").lower()
            if any(q in last_text for q in ["recipient", "confirm", "what time", "which sheet", "which video"]):
                return IntentClassificationResult(
                    in_scope=True,
                    is_clarification_reply=True,
                    target_tools=[],
                    rejection_reason=""
                )

    # 3. Hybrid or pure out-of-scope check
    has_out_of_scope = bool(OUT_OF_SCOPE_REGEX.search(prompt))
    has_in_scope = bool(IN_SCOPE_REGEX.search(prompt))

    # Strict Hybrid rule: If it contains out-of-scope requests (e.g. "write code and email it"), reject entire prompt
    if has_out_of_scope:
        reason = "Request involves tasks outside allowed connected services (e.g. coding, general trivia, or unapproved third-party integrations)."
        return IntentClassificationResult(
            in_scope=False,
            is_meta_query=False,
            is_clarification_reply=False,
            target_tools=[],
            rejection_reason=reason
        )

    if has_in_scope:
        tools = []
        if re.search(r"\b(youtube|video|videos|channel|playlist)\b", prompt, re.I):
            tools.append("youtube")
        if re.search(r"\b(sheet|sheets|spreadsheet|spreadsheets|row|rows|column|columns|cell|cells)\b", prompt, re.I):
            tools.append("sheets")
        if re.search(r"\b(email|emails|gmail|inbox|draft|drafts|thread|threads|message|messages)\b", prompt, re.I):
            tools.append("gmail")
        if re.search(r"\b(calendar|meeting|meetings|event|events|schedule|sync|appointment|free|busy)\b", prompt, re.I):
            tools.append("calendar")
        if re.search(r"\b(weather|forecast|temperature|temp|climate|rain|snow|humidity|degrees|celsius|fahrenheit)\b", prompt, re.I):
            tools.append("weather")
        return IntentClassificationResult(
            in_scope=True,
            target_tools=tools,
            rejection_reason=""
        )

    return IntentClassificationResult(
        in_scope=False,
        rejection_reason="Request cannot be fulfilled by YouTube, Google Sheets, Gmail, Google Calendar, or Weather tools."
    )


async def check_intent_guardrail(
    user_prompt: str,
    conversation_history: Optional[List[Dict[str, Any]]] = None,
    llm_client: Optional[AsyncOpenAI] = None,
    model: str = "auto"
) -> IntentClassificationResult:
    """
    Layer 1 Pre-Execution Intent Classifier.
    Evaluates user input against strict closed-world boundaries.
    Uses LLM classification if available, with deterministic heuristic fallback.
    """
    if META_QUERY_REGEX.search(user_prompt):
        return IntentClassificationResult(in_scope=True, is_meta_query=True)

    if llm_client:
        classifier_system_prompt = (
            "You are a strict security and scope gatekeeper for an enterprise automation assistant.\n"
            "The assistant is ONLY authorized to perform operations on EXACTLY five services:\n"
            "1. YouTube (search videos, video details, playlists, channel stats)\n"
            "2. Google Sheets (find spreadsheets, create spreadsheets, read, append, update, clear cell ranges)\n"
            "3. Gmail (search, read, draft, send emails, reply to threads, labels)\n"
            "4. Google Calendar (list, create, update, delete events, check free/busy)\n"
            "5. Weather (current weather conditions, forecast, temperature, rain)\n\n"
            "STRICT RULES:\n"
            "- General trivia, coding, programming, math, jokes, or non-approved platforms (Slack, Notion, Discord) are STRICTLY OUT OF SCOPE.\n"
            "- Hybrid requests with out-of-scope work (e.g., 'Write a Python script and email it') MUST be marked in_scope: false.\n"
            "- Questions about bot capabilities are META queries (in_scope: true, is_meta_query: true).\n"
            "- If user is answering a bot's clarification question, mark is_clarification_reply: true, in_scope: true.\n\n"
            "Output strictly valid JSON:\n"
            "{\n"
            '  "in_scope": true|false,\n'
            '  "is_meta_query": true|false,\n'
            '  "is_clarification_reply": true|false,\n'
            '  "target_tools": ["youtube"|"sheets"|"gmail"|"calendar"|"weather"],\n'
            '  "rejection_reason": "string"\n'
            "}"
        )

        messages = [
            {"role": "system", "content": classifier_system_prompt},
            {"role": "user", "content": f"User Prompt: {user_prompt}"}
        ]

        try:
            resp = await asyncio.wait_for(
                llm_client.chat.completions.create(
                    model=model,
                    messages=messages,
                    temperature=0.0,
                    response_format={"type": "json_object"}
                ),
                timeout=5.0
            )
            raw_content = resp.choices[0].message.content or "{}"
            parsed = json.loads(raw_content)
            return IntentClassificationResult(
                in_scope=bool(parsed.get("in_scope", False)),
                is_meta_query=bool(parsed.get("is_meta_query", False)),
                is_clarification_reply=bool(parsed.get("is_clarification_reply", False)),
                target_tools=parsed.get("target_tools", []),
                rejection_reason=parsed.get("rejection_reason", "")
            )
        except Exception as e:
            logger.warning(f"LLM Intent Classifier call failed ({e}); falling back to deterministic heuristics.")

    return heuristic_intent_check(user_prompt, conversation_history)


class HITLConfirmationManager:
    """
    Manages pending Human-In-The-Loop confirmation requests for destructive operations:
    - sheets_clear_range
    - gmail_send_email
    - gmail_reply_to_thread
    - calendar_delete_event
    """
    def __init__(self, ttl_seconds: int = 900):
        self._pending_actions: Dict[str, Dict[str, Any]] = {}
        self.ttl_seconds = ttl_seconds

    def is_destructive(self, tool_name: str) -> bool:
        return tool_name in DESTRUCTIVE_TOOLS

    def _purge_expired(self) -> None:
        now = time.time()
        expired = [k for k, v in self._pending_actions.items() if now - v.get("created_at", now) > self.ttl_seconds]
        for k in expired:
            del self._pending_actions[k]

    def create_confirmation_request(
        self,
        action_id: str,
        tool_name: str,
        args: Dict[str, Any],
        session_id: Optional[str] = None
    ) -> Dict[str, Any]:
        """Format human-readable confirmation prompt and store pending payload."""
        self._purge_expired()
        if tool_name == "gmail_send_email":
            description = f"Send email to '{args.get('to')}' with subject '{args.get('subject')}'"
        elif tool_name == "gmail_reply_to_thread":
            description = f"Reply to email thread '{args.get('thread_id')}'"
        elif tool_name == "sheets_clear_range":
            description = f"Clear all data in range '{args.get('range_a1')}' of sheet '{args.get('spreadsheet_id')}'"
        elif tool_name == "calendar_delete_event":
            description = f"Permanently delete calendar event ID '{args.get('event_id')}'"
        else:
            description = f"Execute destructive tool '{tool_name}' with arguments {args}"

        payload = {
            "action_id": action_id,
            "session_id": session_id,
            "tool_name": tool_name,
            "arguments": args,
            "description": description,
            "prompt": f"[HITL CONFIRMATION REQUIRED]: {description}. Confirm execution? [Confirm / Cancel]",
            "created_at": time.time()
        }
        self._pending_actions[action_id] = payload
        return payload

    def resolve_action(self, action_id: str, confirmed: bool) -> Optional[Dict[str, Any]]:
        self._purge_expired()
        action = self._pending_actions.pop(action_id, None)
        if action:
            action["confirmed"] = confirmed
        return action
