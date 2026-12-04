from unittest.mock import AsyncMock, MagicMock
import httpx
import pytest
from fastapi.testclient import TestClient
from openai import APIConnectionError

import chatbot.app as app_module
from chatbot.agent import AgentOrchestrator
from chatbot.custom_agents import CustomAgentService
from chatbot.memory import SQLiteSessionStore, WorkstationStore
from chatbot.tool_studio import ToolStudioService
from chatbot.workflow_engine import WorkflowEngine, WorkflowPayload, validate_workflow_graph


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
                "name": "youtube_get_video_details",
                "description": "Video details",
                "parameters": {"type": "object", "properties": {"video_id": {"type": "string"}}, "required": ["video_id"]},
            },
        },
        {
            "type": "function",
            "function": {
                "name": "youtube_get_video_comments",
                "description": "Video comments",
                "parameters": {"type": "object", "properties": {"video_id": {"type": "string"}}, "required": ["video_id"]},
            },
        },
        {
            "type": "function",
            "function": {
                "name": "gmail_search_messages",
                "description": "Search Gmail",
                "parameters": {"type": "object", "properties": {"query": {"type": "string"}, "max_results": {"type": "integer"}}, "required": ["query"]},
            },
        },
        {
            "type": "function",
            "function": {
                "name": "gmail_create_draft",
                "description": "Create draft",
                "parameters": {"type": "object", "properties": {"to": {"type": "string"}, "subject": {"type": "string"}, "body": {"type": "string"}}, "required": ["to", "subject", "body"]},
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
                "name": "sheets_append_rows",
                "description": "Append rows",
                "parameters": {"type": "object", "properties": {"spreadsheet_id": {"type": "string"}, "range_a1": {"type": "string"}, "rows": {"type": "array"}}, "required": ["spreadsheet_id", "range_a1", "rows"]},
            },
        },
        {
            "type": "function",
            "function": {
                "name": "calendar_create_event",
                "description": "Create event",
                "parameters": {"type": "object", "properties": {"summary": {"type": "string"}, "start_time": {"type": "string"}, "end_time": {"type": "string"}}, "required": ["summary", "start_time", "end_time"]},
            },
        },
    ]


def _setup_wf_env(tmp_path):
    store = WorkstationStore(db_path=tmp_path / "wf.db")
    sess_store = SQLiteSessionStore(db_path=tmp_path / "wf.db")
    mock_mcp = MagicMock()
    mock_mcp.cached_openai_tools = _fake_mcp_tools()
    mock_mcp.fetch_tools = AsyncMock(return_value=_fake_mcp_tools())
    mock_mcp.close = AsyncMock()

    calls = []

    async def fake_call_tool(name, args):
        calls.append((name, args))
        if name == "weather_get_current":
            return {"status": "success", "data": {"location": args.get("location", "Pune"), "temperature_celsius": 29.0, "temperature_fahrenheit": 84.2, "condition": "Clear sky", "humidity_percent": 48, "wind_speed_kmh": 11.0}}
        if name == "youtube_search_videos":
            return {"status": "success", "data": {"videos": [{"video_id": "wwe123", "title": "WWE Latest Highlight", "channel_title": "WWE", "url": "https://www.youtube.com/watch?v=wwe123"}]}}
        if name == "gmail_send_email":
            return {"status": "success", "data": {"message_id": "sent_123", "status": "sent", "to": args.get("to")}}
        if name == "gmail_search_messages":
            return {"status": "success", "data": {"messages": [{"subject": "Standup", "from": "lead@test.com", "web_link": "https://mail.google.com"}], "total_found": 1}}
        return {"status": "success", "data": {}}

    mock_mcp.call_tool = AsyncMock(side_effect=fake_call_tool)
    studio = ToolStudioService(mcp_client=mock_mcp, store=store)
    orch = AgentOrchestrator(mcp_client=mock_mcp)
    orch.llm = MagicMock()
    orch.llm.chat = MagicMock()
    orch.llm.chat.completions = MagicMock()
    orch.llm.chat.completions.create = AsyncMock(
        side_effect=APIConnectionError(request=httpx.Request("POST", "http://127.0.0.1:31415/v1/chat/completions"))
    )
    agents = CustomAgentService(store=store, tool_studio=studio, orchestrator=orch)
    engine = WorkflowEngine(store=store, session_store=sess_store, tool_studio=studio, custom_agents=agents)
    return store, sess_store, mock_mcp, studio, orch, agents, engine, calls


def test_cycle_detection_in_workflow_graph():
    cyclic = {
        "nodes": [
            {"id": "a", "type": "trigger", "label": "Start"},
            {"id": "b", "type": "output", "label": "End"},
        ],
        "edges": [
            {"id": "e1", "source": "a", "target": "b"},
            {"id": "e2", "source": "b", "target": "a"},
        ],
    }
    with pytest.raises(ValueError, match="cycle"):
        validate_workflow_graph(cyclic)


@pytest.mark.asyncio
async def test_parallel_workflow_hitl_pause_and_resume(tmp_path):
    store, _, _, _, _, _, engine, calls = _setup_wf_env(tmp_path)
    wf = store.get_workflow("wf-weather-youtube-email")
    assert wf is not None

    # 1. Start workflow: Weather Analyst (n2) & YouTube Scout (n3) run in parallel,
    #    then Workspace Dispatcher (n4) pauses for HITL before sending email!
    paused_run = await engine.start_run(
        wf,
        inputs={"city": "Mumbai", "topic": "WWE Official", "recipient_email": "user@example.com"},
        wait=True,
    )
    assert paused_run["status"] == "hitl_pending"
    assert paused_run["pending_hitl"]["node_id"] == "n4"
    assert paused_run["node_outputs"]["n2"]["status"] == "completed"
    assert paused_run["node_outputs"]["n3"]["status"] == "completed"
    assert "Mumbai" in paused_run["node_outputs"]["n2"]["output"]
    assert "https://www.youtube.com/watch?v=wwe123" in paused_run["node_outputs"]["n3"]["output"]

    pre_resume_call_count = len(calls)
    assert not any(c[0] == "gmail_send_email" for c in calls)

    # 2. Approve HITL & Resume: should ONLY execute n4 (gmail_send_email) & n5 (output),
    #    never re-running n2 or n3!
    done_run = await engine.resume_run(paused_run["id"], approved=True, wait=True)
    assert done_run["status"] == "completed"
    assert done_run["node_outputs"]["n4"]["status"] == "completed"
    assert done_run["node_outputs"]["n5"]["status"] == "completed"
    assert "WWE Latest Highlight" in done_run["node_outputs"]["n5"]["output"]
    assert any(c[0] == "gmail_send_email" and c[1]["to"] == "user@example.com" for c in calls[pre_resume_call_count:])
    assert sum(1 for c in calls if c[0] == "weather_get_current") == 1


@pytest.mark.asyncio
async def test_condition_branch_routing_and_skip(tmp_path):
    store, _, _, _, _, _, engine, _ = _setup_wf_env(tmp_path)
    wf = await engine.save_workflow(
        WorkflowPayload(
            name="Condition Router Test",
            description="Routes to true branch or skips false branch",
            graph={
                "nodes": [
                    {"id": "t1", "type": "trigger", "label": "Trigger", "config": {"fields": [{"key": "input", "default": "Check Mumbai weather"}]}},
                    {"id": "w1", "type": "tool", "label": "Weather", "config": {"tool_name": "weather_get_current", "arguments": {"location": "Mumbai"}}},
                    {"id": "c1", "type": "condition", "label": "Is Clear?", "config": {"condition_type": "contains", "condition_value": "Clear"}},
                    {"id": "o_true", "type": "output", "label": "Sunny Path", "config": {"template": "SUNNY: {{prev.output}}"}},
                    {"id": "o_false", "type": "output", "label": "Rainy Path", "config": {"template": "RAINY: {{prev.output}}"}},
                ],
                "edges": [
                    {"id": "e1", "source": "t1", "target": "w1", "source_port": "out"},
                    {"id": "e2", "source": "w1", "target": "c1", "source_port": "out"},
                    {"id": "e3", "source": "c1", "target": "o_true", "source_port": "true"},
                    {"id": "e4", "source": "c1", "target": "o_false", "source_port": "false"},
                ],
            },
        )
    )
    run = await engine.start_run(wf, wait=True)
    assert run["status"] == "completed"
    assert run["node_outputs"]["c1"]["branch_result"] is True
    assert run["node_outputs"]["o_true"]["status"] == "completed"
    assert run["node_outputs"]["o_true"]["output"].startswith("SUNNY:")
    assert run["node_outputs"]["o_false"]["status"] == "skipped"


def test_workflow_api_and_sse_stream(tmp_path, monkeypatch):
    store, sess_store, mock_mcp, studio, orch, agents, engine, _ = _setup_wf_env(tmp_path)

    monkeypatch.setattr(app_module, "workstation_store", store)
    monkeypatch.setattr(app_module, "session_store", sess_store)
    monkeypatch.setattr(app_module, "tool_studio", studio)
    monkeypatch.setattr(app_module, "mcp_client", mock_mcp)
    monkeypatch.setattr(app_module, "orchestrator", orch)
    monkeypatch.setattr(app_module, "custom_agents", agents)
    monkeypatch.setattr(app_module, "workflow_engine", engine)
    monkeypatch.setattr(app_module.orchestrator, "initialize", AsyncMock())

    with TestClient(app_module.app) as client:
        assert "/static/workflows.js" in client.get("/").text

        wfs = client.get("/api/workstation/workflows").json()
        assert wfs["count"] == 2

        # Run non-HITL briefing workflow
        run_res = client.post(
            "/api/workstation/workflows/wf-morning-briefing/run",
            json={"inputs": {"input": "Daily Check"}, "wait": True},
        )
        assert run_res.status_code == 200
        run_obj = run_res.json()["run"]
        assert run_obj["status"] == "completed"
        assert "Daily Check" in run_obj["node_outputs"]["m4"]["output"]

        # Stream snapshot via SSE endpoint
        sse = client.get(f"/api/workstation/workflow-runs/{run_obj['id']}/stream")
        assert sse.status_code == 200
        assert "snapshot" in sse.text
