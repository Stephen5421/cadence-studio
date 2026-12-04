from unittest.mock import AsyncMock, MagicMock
import httpx
from fastapi.testclient import TestClient
from openai import APIConnectionError

import chatbot.app as app_module
from chatbot.agent import AgentOrchestrator
from chatbot.custom_agents import CustomAgentService
from chatbot.memory import SQLiteSessionStore, WorkstationStore
from chatbot.tool_studio import ToolStudioService
from chatbot.workflow_engine import WorkflowEngine


def _fake_mcp_tools():
    return [
        {"type": "function", "function": {"name": "weather_get_current", "description": "Weather", "parameters": {"type": "object", "properties": {"location": {"type": "string"}}, "required": ["location"]}}},
        {"type": "function", "function": {"name": "weather_get_forecast", "description": "Forecast", "parameters": {"type": "object", "properties": {"location": {"type": "string"}}, "required": ["location"]}}},
        {"type": "function", "function": {"name": "youtube_search_videos", "description": "YouTube", "parameters": {"type": "object", "properties": {"query": {"type": "string"}}, "required": ["query"]}}},
        {"type": "function", "function": {"name": "youtube_get_video_details", "description": "YT details", "parameters": {"type": "object", "properties": {"video_id": {"type": "string"}}, "required": ["video_id"]}}},
        {"type": "function", "function": {"name": "youtube_get_video_comments", "description": "YT comments", "parameters": {"type": "object", "properties": {"video_id": {"type": "string"}}, "required": ["video_id"]}}},
        {"type": "function", "function": {"name": "gmail_search_messages", "description": "Gmail search", "parameters": {"type": "object", "properties": {"query": {"type": "string"}}, "required": ["query"]}}},
        {"type": "function", "function": {"name": "gmail_create_draft", "description": "Gmail draft", "parameters": {"type": "object", "properties": {"to": {"type": "string"}, "subject": {"type": "string"}, "body": {"type": "string"}}, "required": ["to", "subject", "body"]}}},
        {"type": "function", "function": {"name": "gmail_send_email", "description": "Gmail send", "parameters": {"type": "object", "properties": {"to": {"type": "string"}, "subject": {"type": "string"}, "body": {"type": "string"}}, "required": ["to", "subject", "body"]}}},
        {"type": "function", "function": {"name": "sheets_append_rows", "description": "Sheets", "parameters": {"type": "object", "properties": {"spreadsheet_id": {"type": "string"}, "range_a1": {"type": "string"}, "rows": {"type": "array"}}, "required": ["spreadsheet_id", "range_a1", "rows"]}}},
        {"type": "function", "function": {"name": "calendar_create_event", "description": "Calendar", "parameters": {"type": "object", "properties": {"summary": {"type": "string"}, "start_time": {"type": "string"}, "end_time": {"type": "string"}}, "required": ["summary", "start_time", "end_time"]}}},
    ]


def test_chat_workflow_invocation_hitl_resume_and_history(tmp_path, monkeypatch):
    store = WorkstationStore(db_path=tmp_path / "chat_wf.db")
    sess_store = SQLiteSessionStore(db_path=tmp_path / "chat_wf.db")
    mock_mcp = MagicMock()
    mock_mcp.cached_openai_tools = _fake_mcp_tools()
    mock_mcp.fetch_tools = AsyncMock(return_value=_fake_mcp_tools())
    mock_mcp.close = AsyncMock()

    async def fake_call_tool(name, args):
        if name == "weather_get_current":
            return {"status": "success", "data": {"location": args.get("location", "Pune"), "temperature_celsius": 27.5, "temperature_fahrenheit": 81.5, "condition": "Clear sky", "humidity_percent": 52, "wind_speed_kmh": 9.0}}
        if name == "youtube_search_videos":
            return {"status": "success", "data": {"videos": [{"video_id": "v999", "title": "WWE Main Event", "channel_title": "WWE", "url": "https://www.youtube.com/watch?v=v999"}]}}
        if name == "gmail_send_email":
            return {"status": "success", "data": {"message_id": "msg_999", "status": "sent", "to": args.get("to")}}
        if name == "gmail_search_messages":
            return {"status": "success", "data": {"messages": [{"subject": "Hello", "from": "a@b.com", "web_link": "https://mail.google.com"}], "total_found": 1}}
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

    monkeypatch.setattr(app_module, "workstation_store", store)
    monkeypatch.setattr(app_module, "session_store", sess_store)
    monkeypatch.setattr(app_module, "session_histories", {})
    monkeypatch.setattr(app_module, "tool_studio", studio)
    monkeypatch.setattr(app_module, "mcp_client", mock_mcp)
    monkeypatch.setattr(app_module, "orchestrator", orch)
    monkeypatch.setattr(app_module, "custom_agents", agents)
    monkeypatch.setattr(app_module, "workflow_engine", engine)
    monkeypatch.setattr(app_module.orchestrator, "initialize", AsyncMock())

    with TestClient(app_module.app) as client:
        sid = "session-test-123"

        # 1. List workflows via /workflows
        r_list = client.post("/api/chat", json={"message": "/workflows", "session_id": sid})
        assert r_list.status_code == 200
        assert r_list.json()["status"] == "workflow_catalog"
        assert "wf-weather-youtube-email" in r_list.json()["response"]

        # 2. Unknown workflow returns clean error
        r_404 = client.post("/api/chat", json={"message": "/workflow does_not_exist", "session_id": sid})
        assert r_404.status_code == 200
        assert r_404.json()["status"] == "workflow_not_found"

        # 3. Trigger composite workflow from Chat -> pauses at HITL for gmail_send_email
        r_run = client.post(
            "/api/chat",
            json={
                "message": '/workflow wf-weather-youtube-email city="Mumbai" topic="WWE Official" recipient_email="user@example.com"',
                "session_id": sid,
            },
        )
        assert r_run.status_code == 200
        body = r_run.json()
        assert body["status"] == "workflow_hitl_pending"
        assert body["hitl_pending"] is not None
        assert body["hitl_pending"]["tool_name"] == "workflow_resume"
        action_id = body["hitl_pending"]["action_id"]

        # 4. Approve via /api/hitl/respond -> completes workflow & renders traces
        r_res = client.post("/api/hitl/respond", json={"action_id": action_id, "confirmed": True, "session_id": sid})
        assert r_res.status_code == 200
        res_body = r_res.json()
        assert res_body["status"] == "workflow_completed"
        assert "WWE Main Event" in res_body["response"]
        assert any(t["tool"] == "gmail_send_email" for t in res_body["tool_traces"])

        # 5. Guardrails remain intact for normal out-of-scope prompts
        r_oos = client.post("/api/chat", json={"message": "Who won the 2011 Cricket World Cup?", "session_id": sid})
        assert r_oos.json()["status"] == "out_of_scope_rejected"

        # 6. History persisted cleanly across reloads
        hist = client.get(f"/api/sessions/{sid}/history").json()
        assert len(hist["messages"]) >= 6
