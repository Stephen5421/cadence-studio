import os
import re
import sys
import uuid
import logging
from contextlib import asynccontextmanager
from typing import Any, Dict, List, Optional
from pathlib import Path
from dotenv import load_dotenv

load_dotenv()

project_root = Path(__file__).resolve().parent.parent
if str(project_root) not in sys.path:
    sys.path.insert(0, str(project_root))

from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import FileResponse, StreamingResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel

from chatbot.agent import AgentOrchestrator
from chatbot.client import MCPClient
from chatbot.memory import SQLiteSessionStore, WorkstationStore
from chatbot.tool_studio import (
    CustomHTTPToolPayload,
    ToolPresetPayload,
    ToolStudioService,
)
from chatbot.custom_agents import (
    AgentTestRequest,
    CustomAgentPayload,
    CustomAgentService,
)
from chatbot.workflow_engine import (
    WorkflowEngine,
    WorkflowPayload,
    WorkflowResumeRequest,
    WorkflowRunRequest,
)

logger = logging.getLogger("chatbot.app")
logging.basicConfig(
    stream=sys.stderr,
    level=os.getenv("MCP_LOG_LEVEL", "INFO").upper(),
    format="%(asctime)s [%(levelname)s] %(name)s: %(message)s"
)

STATIC_DIR = Path(__file__).resolve().parent / "static"

# Persistent SQLite Session Store, Workstation Store & Shared Orchestrator
session_store = SQLiteSessionStore()
workstation_store = WorkstationStore()
session_histories: Dict[str, List[Dict[str, Any]]] = {}
mcp_client = MCPClient()
tool_studio = ToolStudioService(mcp_client=mcp_client, store=workstation_store)
orchestrator = AgentOrchestrator(mcp_client=mcp_client)
custom_agents = CustomAgentService(
    store=workstation_store,
    tool_studio=tool_studio,
    orchestrator=orchestrator
)
workflow_engine = WorkflowEngine(
    store=workstation_store,
    session_store=session_store,
    tool_studio=tool_studio,
    custom_agents=custom_agents
)


@asynccontextmanager
async def lifespan(app: FastAPI):
    """Initialize persistent FastMCP session on startup and close cleanly on shutdown."""
    await orchestrator.initialize()
    yield
    await mcp_client.close()


app = FastAPI(
    title="Cadence Studio (Agentic MCP Workstation)",
    description="Unified AI Chatbot & Agentic Workstation controlling YouTube, Sheets, Gmail, Calendar, and Weather.",
    version="2.6.0",
    lifespan=lifespan
)

@app.middleware("http")
async def disable_static_cache(request: Request, call_next):
    """Prevent stale browser caching of HTML/CSS/JS UI assets during local updates."""
    response = await call_next(request)
    if request.url.path == "/" or request.url.path.startswith("/static/"):
        response.headers["Cache-Control"] = "no-store, no-cache, must-revalidate, max-age=0"
        response.headers["Pragma"] = "no-cache"
        response.headers["Expires"] = "0"
    return response

app.mount("/static", StaticFiles(directory=str(STATIC_DIR)), name="static")


class ChatRequest(BaseModel):
    message: str
    session_id: Optional[str] = None


class HITLResponseRequest(BaseModel):
    action_id: str
    confirmed: bool
    session_id: str


class ToolTestRequest(BaseModel):
    tool_name: str
    arguments: Dict[str, Any] = {}
    confirm_destructive: bool = False


def _get_session_history(session_id: str) -> List[Dict[str, Any]]:
    if session_id not in session_histories:
        session_histories[session_id] = session_store.load_history(session_id)
    return session_histories[session_id]


def _parse_chat_workflow_command(
    raw_message: str,
    workflows: List[Dict[str, Any]]
) -> Optional[Dict[str, Any]]:
    """
    Detect explicit workflow invocation commands from Chat (e.g. '/workflow ...', '@workflow ...', '/run ...').
    Returns dict with 'action': 'list' | 'not_found' | 'run'.
    """
    msg = raw_message.strip()
    if re.fullmatch(r"(?:/workflows?|@workflows?)", msg, re.IGNORECASE):
        return {"action": "list"}

    cmd_match = re.match(r"^(?:/workflow|@workflow|/run)\s+(.+)$", msg, re.IGNORECASE | re.DOTALL)
    if not cmd_match:
        return None

    remainder = cmd_match.group(1).strip()
    sorted_wfs = sorted(workflows, key=lambda w: len(w["name"]), reverse=True)
    matched_wf = None
    arg_str = ""

    for wf in sorted_wfs:
        if remainder.lower().startswith(wf["id"].lower()):
            matched_wf = wf
            arg_str = remainder[len(wf["id"]):].strip()
            break
        if remainder.lower().startswith(wf["name"].lower()):
            matched_wf = wf
            arg_str = remainder[len(wf["name"]):].strip()
            break

    if not matched_wf:
        token = remainder.split(None, 1)[0]
        return {"action": "not_found", "query": token}

    parsed_inputs: Dict[str, Any] = {}
    for k, dq, sq, bare in re.findall(r'(\w+)=(?:"([^"]*)"|\'([^\']*)\'|(\S+))', arg_str):
        parsed_inputs[k] = dq or sq or bare

    # Clean plain-text argument extraction when key=value isn't explicitly passed
    cleaned_plain = re.sub(r'\w+=(?:"[^"]*"|\'[^\']*\'|\S+)', "", arg_str).strip()
    email_m = re.search(r"[\w\.-]+@[\w\.-]+\.\w+", cleaned_plain)
    if email_m and "recipient_email" not in parsed_inputs:
        parsed_inputs["recipient_email"] = email_m.group(0)
    city_m = re.search(r"\b(?:in|for|at)\s+([a-zA-Z\s]{2,25}?)(?:\s+(?:to|about|with)|$)", cleaned_plain, re.I)
    if city_m and "city" not in parsed_inputs:
        parsed_inputs["city"] = city_m.group(1).strip().title()
    if cleaned_plain:
        parsed_inputs.setdefault("input", cleaned_plain)

    return {"action": "run", "workflow": matched_wf, "inputs": parsed_inputs}


def _collect_workflow_chat_payload(wf: Dict[str, Any], run_record: Dict[str, Any]) -> Dict[str, Any]:
    """Assemble readable Markdown response, aggregated tool traces, and HITL metadata from a workflow run."""
    outputs_map = run_record.get("node_outputs") or {}
    all_traces: List[Dict[str, Any]] = []
    for rec in outputs_map.values():
        all_traces.extend(rec.get("tool_traces") or [])

    if run_record["status"] == "hitl_pending" and run_record.get("pending_hitl"):
        paused = run_record["pending_hitl"]
        resp_text = (
            f"### 🛡️ Workflow Paused for Approval: **{wf['name']}**\n\n"
            f"- **Step:** `{paused.get('node_label') or paused.get('node_id')}`\n"
            f"- **Action:** {paused.get('description')}\n\n"
            "Click **Confirm & Execute** or **Cancel** in the confirmation banner to continue the workflow."
        )
        return {"response": resp_text, "traces": all_traces, "pending_hitl": paused}

    out_nodes = [n for n in (wf.get("graph", {}).get("nodes") or []) if n.get("type") == "output"]
    final_text = ""
    if out_nodes and outputs_map.get(out_nodes[0]["id"], {}).get("output"):
        final_text = outputs_map[out_nodes[0]["id"]]["output"]
    else:
        completed = [r.get("output", "") for r in outputs_map.values() if r.get("status") == "completed" and r.get("output")]
        final_text = "\n\n".join(completed)

    header = f"### ✅ Workflow Completed: **{wf['name']}**\n\n"
    if run_record["status"] == "failed":
        header = f"### ❌ Workflow Failed: **{wf['name']}**\n\n{run_record.get('error_message', '')}\n\n"
    elif run_record["status"] == "canceled":
        header = f"### ⚠️ Workflow Canceled: **{wf['name']}**\n\n"

    return {"response": f"{header}{final_text}".strip(), "traces": all_traces, "pending_hitl": None}


@app.get("/")
async def get_index():
    """Serves the Apple Liquid Glass + Material 3 Expressive Chatbot UI."""
    return FileResponse(str(STATIC_DIR / "index.html"))


@app.get("/api/health")
async def health_check():
    """Health check endpoint with non-blocking LLM connectivity test."""
    llm_online = False
    try:
        import httpx
        async with httpx.AsyncClient(timeout=1.0) as client:
            resp = await client.get(f"{orchestrator.base_url.rstrip('/')}/models")
            if resp.status_code in (200, 401, 403):
                llm_online = True
    except Exception:
        llm_online = False

    return {
        "status": "healthy",
        "version": "2.6.0",
        "llm_online": llm_online,
        "llm_base_url": orchestrator.base_url,
        "tools_count": len(orchestrator.tools_schema) if orchestrator.tools_schema else 30,
        "timezone": os.getenv("DEFAULT_TIMEZONE", "Asia/Kolkata")
    }


@app.get("/api/tools")
async def list_tools():
    """List all registered MCP tools and schemas."""
    if not orchestrator.tools_schema:
        await orchestrator.initialize()
    return {"tools": orchestrator.tools_schema, "count": len(orchestrator.tools_schema)}


@app.get("/api/sessions/{session_id}/history")
async def get_session_history(session_id: str):
    """Retrieve persisted conversation messages for a session ID."""
    history = _get_session_history(session_id)
    visible = [m for m in history if m.get("role") in ("user", "assistant") and m.get("content")]
    return {"session_id": session_id, "messages": visible}


@app.post("/api/chat")
async def chat_endpoint(req: ChatRequest):
    """Processes user chat messages through the 3-Layer Guardrail, Workflow Runner, & Agentic Loop."""
    s_id = req.session_id or str(uuid.uuid4())
    history = _get_session_history(s_id)
    hitl_pending = None

    # Check if user explicitly invoked a Workstation Workflow via /workflow or /run
    wf_cmd = _parse_chat_workflow_command(req.message, workstation_store.list_workflows())
    if wf_cmd is not None:
        history.append({"role": "user", "content": req.message})
        if wf_cmd["action"] == "list":
            wfs = workstation_store.list_workflows()
            lines = ["### Available Workstation Workflows\n"] + [
                f"- **`/workflow {w['id']}`** — **{w['name']}**: {w['description']}" for w in wfs
            ]
            resp_text = "\n".join(lines) if wfs else "No workflows saved yet. Build one inside **Workstation -> Workflow Canvas**."
            history.append({"role": "assistant", "content": resp_text})
            session_store.save_history(s_id, history)
            return {
                "session_id": s_id,
                "response": resp_text,
                "status": "workflow_catalog",
                "iterations": 0,
                "tool_traces": [],
                "hitl_pending": None,
            }

        if wf_cmd["action"] == "not_found":
            resp_text = f"Workflow `{wf_cmd['query']}` was not found. Type `/workflows` to view available workflows."
            history.append({"role": "assistant", "content": resp_text})
            session_store.save_history(s_id, history)
            return {
                "session_id": s_id,
                "response": resp_text,
                "status": "workflow_not_found",
                "iterations": 0,
                "tool_traces": [],
                "hitl_pending": None,
            }

        wf_obj = wf_cmd["workflow"]
        run_record = await workflow_engine.start_run(wf_obj, inputs=wf_cmd["inputs"], wait=True)
        formatted = _collect_workflow_chat_payload(wf_obj, run_record)
        traces = formatted["traces"]

        if formatted["pending_hitl"]:
            action_id = f"hitl-{uuid.uuid4().hex[:8]}"
            hitl_pending = orchestrator.hitl_manager.create_confirmation_request(
                action_id,
                "workflow_resume",
                {"run_id": run_record["id"], "workflow_id": wf_obj["id"], "workflow_name": wf_obj["name"]},
                session_id=s_id,
            )
            hitl_pending["description"] = f"[{wf_obj['name']}] {formatted['pending_hitl'].get('description', 'Approve workflow action')}"

        history.append({"role": "assistant", "content": formatted["response"]})
        session_store.save_history(s_id, history)
        session_store.log_tool_traces(s_id, traces)
        return {
            "session_id": s_id,
            "response": formatted["response"],
            "status": f"workflow_{run_record['status']}",
            "iterations": 1,
            "tool_traces": traces,
            "hitl_pending": hitl_pending,
            "workflow_run": run_record,
        }

    def web_hitl_callback(tool_name: str, args: Dict[str, Any]) -> bool:
        nonlocal hitl_pending
        action_id = f"hitl-{uuid.uuid4().hex[:8]}"
        hitl_pending = orchestrator.hitl_manager.create_confirmation_request(
            action_id, tool_name, args, session_id=s_id
        )
        return False

    result = await orchestrator.run(
        user_prompt=req.message,
        conversation_history=history,
        hitl_callback=web_hitl_callback
    )

    traces = result.get("tool_traces", [])
    session_store.save_history(s_id, history)
    session_store.log_tool_traces(s_id, traces)

    return {
        "session_id": s_id,
        "response": result.get("response", ""),
        "status": result.get("status", "unknown"),
        "iterations": result.get("iterations", 0),
        "tool_traces": traces,
        "hitl_pending": hitl_pending
    }


@app.post("/api/hitl/respond")
async def hitl_respond(req: HITLResponseRequest):
    """Resolves pending HITL confirmation and executes approved MCP tools or paused workflows."""
    action = orchestrator.hitl_manager.resolve_action(req.action_id, req.confirmed)
    if not action:
        raise HTTPException(status_code=404, detail="Pending HITL action not found or expired.")

    history = _get_session_history(req.session_id)

    if action["tool_name"] == "workflow_resume":
        wf_args = action["arguments"]
        run_id = wf_args["run_id"]
        wf_obj = workstation_store.get_workflow(wf_args["workflow_id"])
        resumed_run = await workflow_engine.resume_run(run_id, approved=req.confirmed, wait=True)
        formatted = _collect_workflow_chat_payload(wf_obj or {"name": wf_args.get("workflow_name", "Workflow"), "graph": {"nodes": []}}, resumed_run)
        next_hitl = None
        if formatted["pending_hitl"] and wf_obj:
            next_id = f"hitl-{uuid.uuid4().hex[:8]}"
            next_hitl = orchestrator.hitl_manager.create_confirmation_request(
                next_id,
                "workflow_resume",
                {"run_id": resumed_run["id"], "workflow_id": wf_obj["id"], "workflow_name": wf_obj["name"]},
                session_id=req.session_id,
            )
            next_hitl["description"] = f"[{wf_obj['name']}] {formatted['pending_hitl'].get('description', 'Approve workflow action')}"

        history.append({"role": "assistant", "content": formatted["response"]})
        session_store.save_history(req.session_id, history)
        session_store.log_tool_traces(req.session_id, formatted["traces"])
        return {
            "response": formatted["response"],
            "status": f"workflow_{resumed_run['status']}",
            "tool_traces": formatted["traces"],
            "hitl_pending": next_hitl,
            "workflow_run": resumed_run,
        }

    if not req.confirmed:
        cancel_msg = f"Action '{action['tool_name']}' was canceled by user request."
        history.append({"role": "assistant", "content": cancel_msg})
        session_store.save_history(req.session_id, history)
        return {
            "response": cancel_msg,
            "status": "canceled",
            "tool_traces": []
        }

    tool_name = action["tool_name"]
    args = action["arguments"]
    tool_result = await orchestrator.mcp_client.call_tool(tool_name, args)
    confirm_msg = f"Action '{tool_name}' executed successfully upon user confirmation."
    traces = [{"tool": tool_name, "args": args, "result": tool_result}]

    history.append({"role": "assistant", "content": confirm_msg})
    session_store.save_history(req.session_id, history)
    session_store.log_tool_traces(req.session_id, traces)

    return {
        "response": confirm_msg,
        "status": "confirmed_executed",
        "tool_traces": traces
    }


# -------------------------------------------------------------------------
# WORKSTATION: TOOL STUDIO API ROUTES
# -------------------------------------------------------------------------
@app.get("/api/workstation/tools")
async def get_workstation_tools():
    """Return unified catalog of MCP app tools, custom presets, and custom HTTP tools."""
    return await tool_studio.get_catalog()


@app.post("/api/workstation/tools/presets")
async def create_tool_preset(req: ToolPresetPayload):
    """Create a reusable parameterized MCP tool preset."""
    try:
        preset = await tool_studio.save_preset(req)
        return {"status": "created", "preset": preset}
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))


@app.put("/api/workstation/tools/presets/{preset_id}")
async def update_tool_preset(preset_id: str, req: ToolPresetPayload):
    """Update an existing MCP tool preset."""
    if not workstation_store.get_preset(preset_id):
        raise HTTPException(status_code=404, detail="Tool preset not found.")
    try:
        preset = await tool_studio.save_preset(req, existing_id=preset_id)
        return {"status": "updated", "preset": preset}
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))


@app.delete("/api/workstation/tools/presets/{preset_id}")
async def delete_tool_preset(preset_id: str):
    """Delete a custom tool preset."""
    deleted = workstation_store.delete_preset(preset_id)
    if not deleted:
        raise HTTPException(status_code=404, detail="Tool preset not found.")
    return {"status": "deleted", "id": preset_id}


@app.post("/api/workstation/tools/http")
async def create_http_tool(req: CustomHTTPToolPayload):
    """Create a custom HTTP/Webhook tool."""
    try:
        tool = tool_studio.save_http_tool(req)
        return {"status": "created", "tool": tool}
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))


@app.put("/api/workstation/tools/http/{tool_id}")
async def update_http_tool(tool_id: str, req: CustomHTTPToolPayload):
    """Update an existing HTTP/Webhook tool."""
    if not workstation_store.get_http_tool(tool_id):
        raise HTTPException(status_code=404, detail="Custom HTTP tool not found.")
    try:
        tool = tool_studio.save_http_tool(req, existing_id=tool_id)
        return {"status": "updated", "tool": tool}
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))


@app.delete("/api/workstation/tools/http/{tool_id}")
async def delete_http_tool(tool_id: str):
    """Delete a custom HTTP/Webhook tool."""
    deleted = workstation_store.delete_http_tool(tool_id)
    if not deleted:
        raise HTTPException(status_code=404, detail="Custom HTTP tool not found.")
    return {"status": "deleted", "id": tool_id}


@app.post("/api/workstation/tools/test")
async def test_workstation_tool(req: ToolTestRequest):
    """Execute any MCP tool, preset, or custom HTTP tool live from the Tool Studio."""
    if tool_studio.is_destructive(req.tool_name) and not req.confirm_destructive:
        return {
            "status": "hitl_required",
            "tool_name": req.tool_name,
            "message": f"'{req.tool_name}' is flagged for HITL protection. Confirm to run this live test."
        }

    exec_out = await tool_studio.execute_tool(req.tool_name, req.arguments)
    session_store.log_tool_traces(
        "workstation-tool-test",
        [{"tool": req.tool_name, "args": req.arguments, "result": exec_out["result"]}]
    )
    return {"status": "executed", **exec_out}


# -------------------------------------------------------------------------
# WORKSTATION: CUSTOM AGENT BUILDER API ROUTES
# -------------------------------------------------------------------------
@app.get("/api/workstation/agents")
async def list_custom_agents():
    """Return all saved Custom Agents."""
    agents = workstation_store.list_agents()
    return {"agents": agents, "count": len(agents)}


@app.post("/api/workstation/agents")
async def create_custom_agent(req: CustomAgentPayload):
    """Create a new scoped Custom Agent."""
    try:
        agent = await custom_agents.save_agent(req)
        return {"status": "created", "agent": agent}
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))


@app.put("/api/workstation/agents/{agent_id}")
async def update_custom_agent(agent_id: str, req: CustomAgentPayload):
    """Update an existing Custom Agent configuration."""
    if not workstation_store.get_agent(agent_id):
        raise HTTPException(status_code=404, detail="Custom agent not found.")
    try:
        agent = await custom_agents.save_agent(req, existing_id=agent_id)
        return {"status": "updated", "agent": agent}
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))


@app.delete("/api/workstation/agents/{agent_id}")
async def delete_custom_agent(agent_id: str):
    """Delete a Custom Agent."""
    deleted = workstation_store.delete_agent(agent_id)
    if not deleted:
        raise HTTPException(status_code=404, detail="Custom agent not found.")
    return {"status": "deleted", "id": agent_id}


@app.post("/api/workstation/agents/{agent_id}/test")
async def test_custom_agent(agent_id: str, req: AgentTestRequest):
    """Execute a Custom Agent inside the Agent Builder Sandbox with strict tool scoping & HITL."""
    agent = workstation_store.get_agent(agent_id)
    if not agent:
        raise HTTPException(status_code=404, detail="Custom agent not found.")

    res = await custom_agents.run_agent(
        agent=agent,
        prompt=req.prompt,
        upstream_context=req.upstream_context,
        confirm_destructive=req.confirm_destructive,
    )
    session_store.log_tool_traces(f"agent-test-{agent['id']}", res.get("tool_traces", []))
    return res


# -------------------------------------------------------------------------
# WORKSTATION: WORKFLOW DAG & LIVE EXECUTION ROUTES
# -------------------------------------------------------------------------
@app.get("/api/workstation/workflows")
async def list_workflows():
    """Return all saved workflows and latest run statuses."""
    workflows = workstation_store.list_workflows()
    return {"workflows": workflows, "count": len(workflows)}


@app.post("/api/workstation/workflows")
async def create_workflow(req: WorkflowPayload):
    """Validate DAG topology and persist a new workflow."""
    try:
        wf = await workflow_engine.save_workflow(req)
        return {"status": "created", "workflow": wf}
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))


@app.put("/api/workstation/workflows/{wf_id}")
async def update_workflow(wf_id: str, req: WorkflowPayload):
    """Validate and update an existing workflow."""
    if not workstation_store.get_workflow(wf_id):
        raise HTTPException(status_code=404, detail="Workflow not found.")
    try:
        wf = await workflow_engine.save_workflow(req, existing_id=wf_id)
        return {"status": "updated", "workflow": wf}
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))


@app.delete("/api/workstation/workflows/{wf_id}")
async def delete_workflow(wf_id: str):
    """Delete a workflow and its run history."""
    deleted = workstation_store.delete_workflow(wf_id)
    if not deleted:
        raise HTTPException(status_code=404, detail="Workflow not found.")
    return {"status": "deleted", "id": wf_id}


@app.get("/api/workstation/workflows/{wf_id}/runs")
async def list_workflow_runs(wf_id: str, limit: int = 15):
    """List recent execution runs for a workflow."""
    if not workstation_store.get_workflow(wf_id):
        raise HTTPException(status_code=404, detail="Workflow not found.")
    runs = workstation_store.list_workflow_runs(workflow_id=wf_id, limit=min(max(1, limit), 50))
    return {"workflow_id": wf_id, "runs": runs}


@app.post("/api/workstation/workflows/{wf_id}/run")
async def run_workflow(wf_id: str, req: WorkflowRunRequest):
    """Start executing a workflow DAG (supports async SSE or awaited response)."""
    wf = workstation_store.get_workflow(wf_id)
    if not wf:
        raise HTTPException(status_code=404, detail="Workflow not found.")
    try:
        run_record = await workflow_engine.start_run(wf, inputs=req.inputs, wait=req.wait)
        return {"status": run_record["status"], "run": run_record}
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))


@app.get("/api/workstation/workflow-runs/{run_id}")
async def get_workflow_run(run_id: str):
    """Fetch full workflow run state, node outputs, and trace."""
    run = workstation_store.get_workflow_run(run_id)
    if not run:
        raise HTTPException(status_code=404, detail="Workflow run not found.")
    return {"run": run}


@app.get("/api/workstation/workflow-runs/{run_id}/stream")
async def stream_workflow_run(run_id: str):
    """Stream real-time node execution progress over Server-Sent Events (SSE)."""
    if not workstation_store.get_workflow_run(run_id):
        raise HTTPException(status_code=404, detail="Workflow run not found.")
    return StreamingResponse(
        workflow_engine.stream_run_events(run_id),
        media_type="text/event-stream",
        headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"}
    )


@app.post("/api/workstation/workflow-runs/{run_id}/resume")
async def resume_workflow_run(run_id: str, req: WorkflowResumeRequest):
    """Approve or cancel a paused HITL gate inside a workflow run and continue downstream nodes."""
    try:
        run_record = await workflow_engine.resume_run(run_id, approved=req.approved, wait=req.wait)
        return {"status": run_record["status"], "run": run_record}
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))


if __name__ == "__main__":
    import uvicorn
    uvicorn.run("chatbot.app:app", host="127.0.0.1", port=8000, reload=True)
