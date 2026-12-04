import json
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock
import httpx
import pytest
from fastapi.testclient import TestClient
from openai import APIConnectionError, APITimeoutError

import chatbot.app as app_module
from chatbot.agent import AgentOrchestrator
from chatbot.custom_agents import CustomAgentPayload, CustomAgentService
from chatbot.memory import SQLiteSessionStore, WorkstationStore
from chatbot.tool_studio import ToolStudioService


def _fake_mcp_tools():
    return [
        {
            "type": "function",
            "function": {
                "name": "weather_get_current",
                "description": "Get live weather",
                "parameters": {"type": "object", "properties": {"location": {"type": "string"}}, "required": ["location"]},
            },
        },
        {
            "type": "function",
            "function": {
                "name": "weather_get_forecast",
                "description": "Get forecast",
                "parameters": {"type": "object", "properties": {"location": {"type": "string"}, "days": {"type": "integer"}}, "required": ["location"]},
            },
        },
        {
            "type": "function",
            "function": {
                "name": "youtube_search_videos",
                "description": "Search YouTube",
                "parameters": {"type": "object", "properties": {"query": {"type": "string"}}, "required": ["query"]},
            },
        },
        {
            "type": "function",
            "function": {
                "name": "gmail_send_email",
                "description": "Send email",
                "parameters": {"type": "object", "properties": {"to": {"type": "string"}, "subject": {"type": "string"}, "body": {"type": "string"}}, "required": ["to", "subject", "body"]},
            },
        },
        {
            "type": "function",
            "function": {
                "name": "gmail_search_messages",
                "description": "Search Gmail",
                "parameters": {"type": "object", "properties": {"query": {"type": "string"}}, "required": ["query"]},
            },
        },
    ]


def _setup_services(tmp_path):
    store = WorkstationStore(db_path=tmp_path / "agents.db")
    mock_mcp = MagicMock()
    mock_mcp.cached_openai_tools = _fake_mcp_tools()
    mock_mcp.fetch_tools = AsyncMock(return_value=_fake_mcp_tools())
    mock_mcp.close = AsyncMock()

    async def fake_call_tool(name, args):
        if name == "weather_get_current":
            return {"status": "success", "data": {"location": args.get("location", "Pune"), "temperature_celsius": 28.0, "temperature_fahrenheit": 82.4, "condition": "Clear sky", "humidity_percent": 50, "wind_speed_kmh": 10.0}}
        if name == "gmail_send_email":
            return {"status": "success", "data": {"message_id": "msg_99", "status": "sent", "to": args.get("to")}}
        return {"status": "success", "data": {}}

    mock_mcp.call_tool = AsyncMock(side_effect=fake_call_tool)
    studio = ToolStudioService(mcp_client=mock_mcp, store=store)
    orch = AgentOrchestrator(mcp_client=mock_mcp)
    svc = CustomAgentService(store=store, tool_studio=studio, orchestrator=orch)
    return store, mock_mcp, studio, orch, svc


@pytest.mark.asyncio
async def test_agent_crud_and_tool_validation(tmp_path):
    store, _, _, _, svc = _setup_services(tmp_path)
    starters = store.list_agents()
    assert len(starters) == 3

    # Unknown tool rejected
    with pytest.raises(ValueError, match="Unknown tool"):
        await svc.save_agent(
            CustomAgentPayload(
                name="Broken Agent",
                role="Invalid",
                system_prompt="Should fail validation.",
                allowed_tools=["nonexistent_tool"],
            )
        )

    created = await svc.save_agent(
        CustomAgentPayload(
            name="Mail Reader",
            role="Read inbox safely",
            accent="violet",
            system_prompt="Search unread mail without writing.",
            allowed_tools=["gmail_search_messages"],
            hitl_policy="read_only",
        )
    )
    assert created["id"].startswith("agent-")
    assert created["allowed_tools"] == ["gmail_search_messages"]


@pytest.mark.asyncio
async def test_llm_scope_violation_and_hitl_enforcement(tmp_path):
    store, mock_mcp, _, orch, svc = _setup_services(tmp_path)

    # Simulate LLM trying to call unauthorized 'gmail_send_email' on Weather Analyst
    tool_call_obj = SimpleNamespace(
        id="tc_1",
        function=SimpleNamespace(name="gmail_send_email", arguments=json.dumps({"to": "x@y.com", "subject": "S", "body": "B"})),
    )
    first_resp = SimpleNamespace(choices=[SimpleNamespace(message=SimpleNamespace(content="", tool_calls=[tool_call_obj]))])
    second_resp = SimpleNamespace(choices=[SimpleNamespace(message=SimpleNamespace(content="Refused unauthorized tool.", tool_calls=None))])
    orch.llm = MagicMock()
    orch.llm.chat = MagicMock()
    orch.llm.chat.completions = MagicMock()
    orch.llm.chat.completions.create = AsyncMock(side_effect=[first_resp, second_resp])

    weather_agent = store.get_agent("agent-weather-analyst")
    res = await svc.run_agent(weather_agent, "Send an email")
    assert res["status"] == "success"
    assert res["tool_traces"][0]["error"].startswith("ERROR [SCOPE_VIOLATION]")
    mock_mcp.call_tool.assert_not_awaited()


@pytest.mark.asyncio
async def test_hybrid_offline_agent_hitl_and_scope(tmp_path):
    store, mock_mcp, _, orch, svc = _setup_services(tmp_path)

    # Force APIConnectionError to trigger hybrid deterministic fallback
    orch.llm = MagicMock()
    orch.llm.chat = MagicMock()
    orch.llm.chat.completions = MagicMock()
    orch.llm.chat.completions.create = AsyncMock(
        side_effect=APIConnectionError(request=httpx.Request("POST", "http://127.0.0.1:31415/v1/chat/completions"))
    )

    # 1. Weather Analyst works offline and stays within weather tools
    weather_agent = store.get_agent("agent-weather-analyst")
    w_res = await svc.run_agent(weather_agent, "Check weather in Mumbai")
    assert w_res["status"] == "success"
    assert w_res["execution_mode"] == "autonomous_fallback"
    assert "Mumbai" in w_res["response"]

    # 2. Asking Weather Analyst to send email is scope-blocked
    blk_res = await svc.run_agent(weather_agent, "Send email to bob@example.com")
    assert blk_res["status"] == "scope_blocked"

    # 3. Workspace Dispatcher pauses for HITL before sending email with upstream context
    dispatcher = store.get_agent("agent-workspace-dispatcher")
    hitl_res = await svc.run_agent(
        dispatcher,
        "Send report to bob@example.com",
        upstream_context={"weather": "28C Sunny"},
        confirm_destructive=False,
    )
    assert hitl_res["status"] == "hitl_pending_confirmation"
    assert hitl_res["pending_action"]["tool_name"] == "gmail_send_email"

    # 4. Confirm executes gmail_send_email cleanly
    sent_res = await svc.run_agent(
        dispatcher,
        "Send report to bob@example.com",
        upstream_context={"weather": "28C Sunny"},
        confirm_destructive=True,
    )
    assert sent_res["status"] == "success"
    assert any(t["tool"] == "gmail_send_email" and t.get("result", {}).get("status") == "success" for t in sent_res["tool_traces"])


@pytest.mark.asyncio
async def test_agent_timeout_triggers_autonomous_fallback(tmp_path):
    """Ensure slow/timed-out LLM falls back cleanly without hanging."""
    store, _, _, orch, svc = _setup_services(tmp_path)
    orch.llm = MagicMock()
    orch.llm.chat = MagicMock()
    orch.llm.chat.completions = MagicMock()
    orch.llm.chat.completions.create = AsyncMock(
        side_effect=APITimeoutError(request=httpx.Request("POST", "http://127.0.0.1:31415/v1/chat/completions"))
    )

    weather_agent = store.get_agent("agent-weather-analyst")
    res = await svc.run_agent(weather_agent, "Check weather in Pune")
    assert res["status"] == "success"
    assert res["execution_mode"] == "autonomous_fallback"
    assert "Pune" in res["response"]


def test_agent_api_routes(tmp_path, monkeypatch):
    store, mock_mcp, studio, orch, svc = _setup_services(tmp_path)
    test_sess = SQLiteSessionStore(db_path=tmp_path / "agents.db")

    orch.llm = MagicMock()
    orch.llm.chat = MagicMock()
    orch.llm.chat.completions = MagicMock()
    orch.llm.chat.completions.create = AsyncMock(
        side_effect=APIConnectionError(request=httpx.Request("POST", "http://127.0.0.1:31415/v1/chat/completions"))
    )

    monkeypatch.setattr(app_module, "workstation_store", store)
    monkeypatch.setattr(app_module, "session_store", test_sess)
    monkeypatch.setattr(app_module, "tool_studio", studio)
    monkeypatch.setattr(app_module, "mcp_client", mock_mcp)
    monkeypatch.setattr(app_module, "orchestrator", orch)
    monkeypatch.setattr(app_module, "custom_agents", svc)
    monkeypatch.setattr(app_module.orchestrator, "initialize", AsyncMock())

    with TestClient(app_module.app) as client:
        # HTML loads agents.js cleanly
        assert "/static/agents.js" in client.get("/").text

        # List starter agents
        res_list = client.get("/api/workstation/agents")
        assert res_list.status_code == 200
        assert res_list.json()["count"] == 3

        # Create custom agent
        c_res = client.post(
            "/api/workstation/agents",
            json={
                "name": "City Forecast Bot",
                "role": "Forecast checker",
                "icon": "fa-solid fa-cloud-sun",
                "accent": "cyan",
                "system_prompt": "Check current weather and forecasts.",
                "allowed_tools": ["weather_get_current", "weather_get_forecast"],
                "hitl_policy": "read_only",
            },
        )
        assert c_res.status_code == 200
        new_id = c_res.json()["agent"]["id"]

        # Test running custom agent via endpoint
        t_res = client.post(
            f"/api/workstation/agents/{new_id}/test",
            json={"prompt": "What is the weather in Pune?"},
        )
        assert t_res.status_code == 200
        assert t_res.json()["status"] == "success"
        assert "Pune" in t_res.json()["response"]

        # Delete custom agent
        assert client.delete(f"/api/workstation/agents/{new_id}").status_code == 200
