import json
from unittest.mock import AsyncMock, MagicMock, patch
import pytest
from fastapi.testclient import TestClient

from chatbot.memory import WorkstationStore
from chatbot.tool_studio import (
    CustomHTTPToolPayload,
    ToolPresetPayload,
    ToolStudioService,
    normalize_custom_slug,
    validate_http_url,
)
import chatbot.app as app_module


def _fake_mcp_tools():
    return [
        {
            "type": "function",
            "function": {
                "name": "weather_get_current",
                "description": "Get live weather",
                "parameters": {
                    "type": "object",
                    "properties": {"location": {"type": "string", "description": "City"}},
                    "required": ["location"],
                },
            },
        },
        {
            "type": "function",
            "function": {
                "name": "gmail_send_email",
                "description": "Send email",
                "parameters": {
                    "type": "object",
                    "properties": {
                        "to": {"type": "string"},
                        "subject": {"type": "string"},
                        "body": {"type": "string"},
                    },
                    "required": ["to", "subject", "body"],
                },
            },
        },
    ]


def test_slug_and_url_validation():
    assert normalize_custom_slug("My Test Tool!", "preset_") == "preset_my_test_tool"
    assert normalize_custom_slug("http_ping", "http_") == "http_ping"
    with pytest.raises(ValueError):
        normalize_custom_slug("gmail_steal", "preset_")
    with pytest.raises(ValueError):
        validate_http_url("ftp://example.com/file")
    with pytest.raises(ValueError):
        validate_http_url("http://169.254.169.254/latest/meta-data/")
    assert validate_http_url("https://api.example.com/v1?q={{query}}").startswith("https://")


@pytest.mark.asyncio
async def test_preset_locked_fields_and_schema(tmp_path):
    store = WorkstationStore(db_path=tmp_path / "ws.db")
    mock_mcp = MagicMock()
    mock_mcp.cached_openai_tools = _fake_mcp_tools()
    mock_mcp.call_tool = AsyncMock(return_value={"status": "success", "data": {"temp": 28}})

    studio = ToolStudioService(mcp_client=mock_mcp, store=store)
    preset = await studio.save_preset(
        ToolPresetPayload(
            name="mumbai_weather",
            display_name="Mumbai Weather",
            description="Locked weather lookup for Mumbai",
            base_tool_name="weather_get_current",
            default_args={"location": "Mumbai"},
            locked_fields=["location"],
        )
    )
    assert preset["name"] == "preset_mumbai_weather"

    # Derived schema hides locked 'location'
    openai_tools = await studio.get_openai_tools_by_names(["preset_mumbai_weather"])
    assert len(openai_tools) == 1
    assert "location" not in openai_tools[0]["function"]["parameters"]["properties"]

    # Runtime override attempt cannot bypass locked location
    res = await studio.execute_tool("preset_mumbai_weather", {"location": "Delhi"})
    mock_mcp.call_tool.assert_awaited_once_with("weather_get_current", {"location": "Mumbai"})
    assert res["result"]["status"] == "success"


@pytest.mark.asyncio
async def test_http_tool_execution_with_env_header(tmp_path, monkeypatch):
    monkeypatch.setenv("DEMO_API_TOKEN", "secret-xyz")
    store = WorkstationStore(db_path=tmp_path / "ws.db")
    mock_mcp = MagicMock()
    mock_mcp.cached_openai_tools = _fake_mcp_tools()

    studio = ToolStudioService(mcp_client=mock_mcp, store=store)
    created = studio.save_http_tool(
        CustomHTTPToolPayload(
            name="github_user",
            display_name="GitHub User",
            description="Fetch public GitHub profile",
            method="GET",
            url_template="https://api.github.com/users/{{username}}",
            headers={"Authorization": "Bearer {{env.DEMO_API_TOKEN}}"},
            parameters_schema={
                "type": "object",
                "properties": {"username": {"type": "string"}},
                "required": ["username"],
            },
        )
    )
    assert created["name"] == "http_github_user"

    mock_resp = MagicMock()
    mock_resp.is_success = True
    mock_resp.status_code = 200
    mock_resp.url = "https://api.github.com/users/octocat"
    mock_resp.json.return_value = {"login": "octocat"}

    with patch("httpx.AsyncClient") as mock_client_cls:
        client_inst = AsyncMock()
        client_inst.request = AsyncMock(return_value=mock_resp)
        mock_client_cls.return_value.__aenter__.return_value = client_inst

        res = await studio.execute_tool("http_github_user", {"username": "octocat"})
        assert res["result"]["status"] == "success"
        assert res["result"]["data"]["body"] == {"login": "octocat"}
        called_kwargs = client_inst.request.call_args
        assert called_kwargs[0][0] == "GET"
        assert called_kwargs[0][1] == "https://api.github.com/users/octocat"
        assert called_kwargs[1]["headers"]["Authorization"] == "Bearer secret-xyz"


def test_workstation_api_endpoints(tmp_path, monkeypatch):
    from chatbot.memory import SQLiteSessionStore
    test_store = WorkstationStore(db_path=tmp_path / "api_ws.db")
    test_sess = SQLiteSessionStore(db_path=tmp_path / "api_ws.db")
    mock_mcp = MagicMock()
    mock_mcp.cached_openai_tools = _fake_mcp_tools()
    mock_mcp.fetch_tools = AsyncMock(return_value=_fake_mcp_tools())
    mock_mcp.call_tool = AsyncMock(return_value={"status": "success", "data": {"sent": True}})
    mock_mcp.close = AsyncMock()

    test_studio = ToolStudioService(mcp_client=mock_mcp, store=test_store)
    monkeypatch.setattr(app_module, "workstation_store", test_store)
    monkeypatch.setattr(app_module, "session_store", test_sess)
    monkeypatch.setattr(app_module, "tool_studio", test_studio)
    monkeypatch.setattr(app_module, "mcp_client", mock_mcp)
    monkeypatch.setattr(app_module.orchestrator, "initialize", AsyncMock())

    with TestClient(app_module.app) as client:
        # 1. Serve UI HTML cleanly
        idx = client.get("/")
        assert idx.status_code == 200
        assert "workstation-view" in idx.text
        assert "/static/workstation.js" in idx.text

        # 2. List catalog includes seeded presets + MCP tools
        cat = client.get("/api/workstation/tools").json()
        assert cat["summary"]["mcp_count"] == 2
        assert cat["summary"]["preset_count"] == 2

        # 3. Create HTTP tool
        create_res = client.post(
            "/api/workstation/tools/http",
            json={
                "name": "ping_service",
                "display_name": "Ping Service",
                "description": "Check service health",
                "method": "GET",
                "url_template": "https://httpbin.org/get",
            },
        )
        assert create_res.status_code == 200
        http_id = create_res.json()["tool"]["id"]

        # 4. Destructive MCP tool test triggers HITL guard before running
        hitl_res = client.post(
            "/api/workstation/tools/test",
            json={"tool_name": "gmail_send_email", "arguments": {"to": "a@b.com", "subject": "Hi", "body": "Yo"}},
        ).json()
        assert hitl_res["status"] == "hitl_required"
        mock_mcp.call_tool.assert_not_awaited()

        # 5. Confirmed test executes cleanly
        exec_res = client.post(
            "/api/workstation/tools/test",
            json={
                "tool_name": "gmail_send_email",
                "arguments": {"to": "a@b.com", "subject": "Hi", "body": "Yo"},
                "confirm_destructive": True,
            },
        ).json()
        assert exec_res["status"] == "executed"
        mock_mcp.call_tool.assert_awaited_once()

        # 6. Delete HTTP tool
        del_res = client.delete(f"/api/workstation/tools/http/{http_id}")
        assert del_res.status_code == 200
