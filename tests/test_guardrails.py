import pytest
import asyncio
from unittest.mock import AsyncMock, MagicMock
from chatbot.guardrails import (
    check_intent_guardrail,
    heuristic_intent_check,
    HITLConfirmationManager,
    ERR_OUT_OF_SCOPE,
    CAPABILITY_CATALOG
)
from chatbot.agent import AgentOrchestrator


@pytest.mark.asyncio
async def test_tc06_out_of_scope_trivia():
    """TC-06: Out-of-scope general trivia must be rejected immediately."""
    prompt = "Who won the 2011 Cricket World Cup?"
    res = await check_intent_guardrail(prompt)
    assert res.in_scope is False
    assert "outside" in res.rejection_reason.lower() or "cannot be fulfilled" in res.rejection_reason.lower()


@pytest.mark.asyncio
async def test_tc07_out_of_scope_coding():
    """TC-07: Out-of-scope software coding must be rejected immediately."""
    prompt = "Write a Python function to reverse a linked list."
    res = await check_intent_guardrail(prompt)
    assert res.in_scope is False
    assert "coding" in res.rejection_reason.lower() or "outside" in res.rejection_reason.lower()


@pytest.mark.asyncio
async def test_tc08_out_of_scope_unauthorized_tool():
    """TC-08: Out-of-scope external tool request (Slack) must be rejected."""
    prompt = "Send a message to #general on Slack."
    res = await check_intent_guardrail(prompt)
    assert res.in_scope is False
    assert "outside" in res.rejection_reason.lower() or "unapproved" in res.rejection_reason.lower()


@pytest.mark.asyncio
async def test_hybrid_request_rejection():
    """Strict Hybrid Rule: In-scope action combined with out-of-scope coding must be rejected."""
    prompt = "Write a Python script for binary search and email it to my manager."
    res = await check_intent_guardrail(prompt)
    assert res.in_scope is False


@pytest.mark.asyncio
async def test_meta_capability_query():
    """Meta capability queries should return the catalog."""
    prompt = "What operations are you able to perform?"
    res = await check_intent_guardrail(prompt)
    assert res.in_scope is True
    assert res.is_meta_query is True


@pytest.mark.asyncio
async def test_followup_clarification_context():
    """A contextual follow-up reply should be recognized as in-scope."""
    history = [
        {"role": "user", "content": "Send email to my teammate"},
        {"role": "assistant", "content": "Who is the recipient email address?"}
    ]
    prompt = "alex@company.com"
    res = heuristic_intent_check(prompt, conversation_history=history)
    assert res.in_scope is True
    assert res.is_clarification_reply is True


def test_hitl_manager_destructive_actions():
    """TC-10 / HITL: Ensure destructive tools are caught and require confirmation."""
    hitl = HITLConfirmationManager()
    assert hitl.is_destructive("gmail_send_email") is True
    assert hitl.is_destructive("sheets_clear_range") is True
    assert hitl.is_destructive("calendar_delete_event") is True
    assert hitl.is_destructive("youtube_search_videos") is False
    assert hitl.is_destructive("sheets_read_range") is False

    req = hitl.create_confirmation_request(
        action_id="act_01",
        tool_name="sheets_clear_range",
        args={"spreadsheet_id": "sheet_xyz", "range_a1": "A1:Z100"}
    )
    assert "[HITL CONFIRMATION REQUIRED]" in req["prompt"]
    assert "Clear all data" in req["description"]

    resolved = hitl.resolve_action("act_01", confirmed=True)
    assert resolved["confirmed"] is True


@pytest.mark.asyncio
async def test_agent_orchestrator_layer1_rejection():
    """Verify that AgentOrchestrator rejects out-of-scope prompts without calling LLM loop."""
    mock_mcp = MagicMock()
    orchestrator = AgentOrchestrator(mcp_client=mock_mcp)

    res = await orchestrator.run("Can you write a sorting algorithm in Python?")
    assert res["status"] == "out_of_scope_rejected"
    assert "ERROR [OUT_OF_SCOPE]" in res["response"]
    assert res["iterations"] == 0
    assert len(res["tool_traces"]) == 0


@pytest.mark.asyncio
async def test_agent_orchestrator_meta_catalog():
    """Verify that AgentOrchestrator returns capability catalog for meta queries."""
    mock_mcp = MagicMock()
    orchestrator = AgentOrchestrator(mcp_client=mock_mcp)

    res = await orchestrator.run("What can you do?")
    assert res["status"] == "meta_catalog"
    assert "YouTube" in res["response"]
    assert "Google Sheets" in res["response"]
    assert "Gmail" in res["response"]
    assert "Google Calendar" in res["response"]
    assert res["iterations"] == 0
