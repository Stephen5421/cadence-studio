import asyncio
import json
import re
import time
import uuid
from typing import Any, AsyncGenerator, Dict, List, Optional, Set, Tuple

from pydantic import BaseModel, Field

from chatbot.custom_agents import CustomAgentService
from chatbot.memory import SQLiteSessionStore, WorkstationStore
from chatbot.tool_studio import ToolStudioService

VALID_NODE_TYPES = {"trigger", "agent", "tool", "condition", "hitl", "output"}
TERMINAL_RUN_STATUSES = {"completed", "failed", "canceled"}
INTERP_RE = re.compile(r"\{\{\s*([a-zA-Z0-9_.-]+)\s*\}\}")


class WorkflowPayload(BaseModel):
    """Validated payload for creating or updating a multi-agent workflow DAG."""
    id: Optional[str] = None
    name: str = Field(..., min_length=2, max_length=80)
    description: str = Field(default="", max_length=500)
    graph: Dict[str, Any] = Field(default_factory=lambda: {"nodes": [], "edges": []})
    trigger_config: Dict[str, Any] = Field(default_factory=lambda: {"mode": "manual"})


class WorkflowRunRequest(BaseModel):
    """Payload to start a workflow execution."""
    inputs: Dict[str, Any] = Field(default_factory=dict)
    wait: bool = False


class WorkflowResumeRequest(BaseModel):
    """Payload to approve or cancel a paused HITL workflow gate."""
    approved: bool
    wait: bool = False


def validate_workflow_graph(graph: Dict[str, Any]) -> Tuple[List[Dict[str, Any]], List[Dict[str, Any]]]:
    """Validate DAG nodes, edges, and acyclic topology via Kahn's algorithm."""
    nodes = list(graph.get("nodes") or [])
    edges = list(graph.get("edges") or [])
    if not nodes:
        raise ValueError("Workflow graph must contain at least one node.")

    node_ids: Set[str] = set()
    for n in nodes:
        nid = str(n.get("id") or "").strip()
        ntype = str(n.get("type") or "").strip()
        if not nid:
            raise ValueError("Every workflow node must have a non-empty 'id'.")
        if nid in node_ids:
            raise ValueError(f"Duplicate node id '{nid}'.")
        if ntype not in VALID_NODE_TYPES:
            raise ValueError(f"Invalid node type '{ntype}'. Allowed: {sorted(VALID_NODE_TYPES)}")
        node_ids.add(nid)

    in_degree: Dict[str, int] = {nid: 0 for nid in node_ids}
    adj: Dict[str, List[str]] = {nid: [] for nid in node_ids}

    for e in edges:
        src = str(e.get("source") or "").strip()
        tgt = str(e.get("target") or "").strip()
        if src not in node_ids or tgt not in node_ids:
            raise ValueError(f"Edge references unknown node: '{src}' -> '{tgt}'.")
        if src == tgt:
            raise ValueError(f"Self-loop detected on node '{src}'.")
        adj[src].append(tgt)
        in_degree[tgt] += 1

    queue = [nid for nid, deg in in_degree.items() if deg == 0]
    visited = 0
    while queue:
        curr = queue.pop(0)
        visited += 1
        for nxt in adj[curr]:
            in_degree[nxt] -= 1
            if in_degree[nxt] == 0:
                queue.append(nxt)

    if visited != len(node_ids):
        raise ValueError("Workflow graph contains a cycle. Flows must be directed acyclic graphs (DAGs).")

    return nodes, edges


def render_node_template(
    template: Any,
    trigger_input: Dict[str, Any],
    node_outputs: Dict[str, Dict[str, Any]],
    parent_ids: List[str]
) -> Any:
    """Resolve {{trigger.*}}, {{nodes.<id>.output}}, and {{prev.output}} placeholders cleanly."""
    if isinstance(template, dict):
        return {k: render_node_template(v, trigger_input, node_outputs, parent_ids) for k, v in template.items()}
    if isinstance(template, list):
        return [render_node_template(v, trigger_input, node_outputs, parent_ids) for v in template]
    if not isinstance(template, str):
        return template

    prev_outputs = [
        str((node_outputs.get(pid) or {}).get("output") or "")
        for pid in parent_ids
        if (node_outputs.get(pid) or {}).get("status") == "completed"
    ]
    prev_joined = "\n\n".join(o for o in prev_outputs if o)

    def _lookup(match: re.Match) -> str:
        expr = match.group(1)
        if expr == "prev.output":
            return prev_joined
        if expr.startswith("trigger."):
            key = expr[8:]
            if key in trigger_input and trigger_input[key] not in (None, ""):
                return str(trigger_input[key])
            return str(trigger_input.get("input", "")) if key != "input" else ""
        if expr.startswith("nodes."):
            parts = expr.split(".", 2)
            if len(parts) >= 2:
                nid = parts[1]
                field = parts[2] if len(parts) == 3 else "output"
                rec = node_outputs.get(nid) or {}
                val = rec.get(field)
                if val is None:
                    return ""
                return json.dumps(val, default=str) if isinstance(val, (dict, list)) else str(val)
        return ""

    return INTERP_RE.sub(_lookup, template)


def _format_tool_output_text(tool_name: str, result: Any) -> str:
    """Format a tool execution payload into concise human-readable text for downstream nodes."""
    if not isinstance(result, dict):
        return str(result)
    data = result.get("data")
    if not isinstance(data, dict):
        return json.dumps(result, indent=2, default=str)

    if tool_name.startswith("weather_") or "temperature_celsius" in data:
        if "forecast" in data:
            rows = [f"- {f.get('date')}: {f.get('min_temp_celsius')}°C–{f.get('max_temp_celsius')}°C, {f.get('condition')}" for f in data.get("forecast") or []]
            return f"Forecast for {data.get('location')}:\n" + "\n".join(rows)
        return (
            f"Weather in {data.get('location')}: {data.get('temperature_celsius')}°C "
            f"({data.get('condition')}), Humidity {data.get('humidity_percent')}%, Wind {data.get('wind_speed_kmh')} km/h"
        )
    if "videos" in data:
        lines = [f"- [{v.get('title')}]({v.get('url')}) ({v.get('channel_title')})" for v in data.get("videos") or []]
        return "\n".join(lines) if lines else "No videos found."
    if "messages" in data:
        msgs = data.get("messages") or []
        lines = [f"- {m.get('subject', 'No Subject')} from {m.get('from', 'Unknown')}" for m in msgs[:5]]
        return f"Messages ({len(msgs)}):\n" + ("\n".join(lines) if lines else "None")
    return json.dumps(data, indent=2, default=str)[:2000]


def _evaluate_condition(config: Dict[str, Any], text: str, parent_records: List[Dict[str, Any]]) -> bool:
    """Evaluate a Condition/Router node against upstream output or status."""
    ctype = (config.get("condition_type") or "contains").lower()
    val = str(config.get("condition_value") or "")
    if ctype == "always_true":
        return True
    if ctype == "contains":
        return val.lower() in text.lower()
    if ctype == "not_contains":
        return val.lower() not in text.lower()
    if ctype == "regex":
        try:
            return bool(re.search(val, text, re.IGNORECASE))
        except re.error:
            return False
    if ctype == "status_equals":
        statuses = {str((r.get("data") or {}).get("status") or r.get("status") or "").lower() for r in parent_records}
        return val.lower() in statuses
    return bool(text.strip())


class WorkflowEngine:
    """
    Topological DAG workflow runner supporting parallel branches, condition routing,
    live SSE progress streaming, and SQLite-persisted HITL pause/resume.
    """
    def __init__(
        self,
        store: WorkstationStore,
        session_store: SQLiteSessionStore,
        tool_studio: ToolStudioService,
        custom_agents: CustomAgentService
    ):
        self.store = store
        self.session_store = session_store
        self.tool_studio = tool_studio
        self.custom_agents = custom_agents
        self._event_queues: Dict[str, List[asyncio.Queue]] = {}
        self._active_tasks: Dict[str, asyncio.Task] = {}

    async def save_workflow(self, payload: WorkflowPayload, existing_id: Optional[str] = None) -> Dict[str, Any]:
        """Validate graph structure & references and save workflow to SQLite."""
        nodes, edges = validate_workflow_graph(payload.graph)

        catalog = await self.tool_studio.get_catalog()
        valid_tools = {
            item["name"]
            for grp in (catalog["mcp_tools"], catalog["presets"], catalog["http_tools"])
            for item in grp
        }

        for n in nodes:
            cfg = n.get("config") or {}
            if n["type"] == "agent":
                aid = cfg.get("agent_id")
                if not aid or not self.store.get_agent(str(aid)):
                    raise ValueError(f"Agent node '{n['id']}' references missing agent '{aid}'.")
            elif n["type"] == "tool":
                tname = cfg.get("tool_name")
                if not tname or tname not in valid_tools:
                    raise ValueError(f"Tool node '{n['id']}' references unknown tool '{tname}'.")

        wf_id = existing_id or payload.id or f"wf-{uuid.uuid4().hex[:8]}"
        conflict = self.store.get_workflow(payload.name.strip())
        if conflict and conflict["id"] != wf_id:
            raise ValueError(f"A workflow named '{payload.name.strip()}' already exists.")

        return self.store.save_workflow({
            "id": wf_id,
            "name": payload.name.strip(),
            "description": payload.description.strip(),
            "graph": {"nodes": nodes, "edges": edges},
            "trigger_config": payload.trigger_config,
        })

    def _emit_event(self, run_id: str, event_type: str, payload: Dict[str, Any]) -> None:
        event = {"type": event_type, "timestamp": time.time(), **payload}
        for q in list(self._event_queues.get(run_id, [])):
            try:
                q.put_nowait(event)
            except asyncio.QueueFull:
                pass

    async def start_run(
        self,
        workflow: Dict[str, Any],
        inputs: Optional[Dict[str, Any]] = None,
        wait: bool = False
    ) -> Dict[str, Any]:
        """Initialize a persisted workflow run and execute either asynchronously (SSE) or awaited."""
        nodes, edges = validate_workflow_graph(workflow["graph"])
        merged_inputs = self._merge_trigger_defaults(nodes, inputs or {})

        run_id = f"run-{uuid.uuid4().hex[:10]}"
        run_record = self.store.save_workflow_run({
            "id": run_id,
            "workflow_id": workflow["id"],
            "status": "running",
            "trigger_input": merged_inputs,
            "node_outputs": {},
            "pending_hitl": None,
            "trace": [],
            "error_message": None,
            "started_at": time.time(),
            "completed_at": None,
        })

        if wait:
            return await self._drive_dag(run_record, workflow)

        task = asyncio.create_task(self._drive_dag(run_record, workflow))
        self._active_tasks[run_id] = task
        return run_record

    async def resume_run(
        self,
        run_id: str,
        approved: bool,
        wait: bool = False
    ) -> Dict[str, Any]:
        """Approve or cancel a workflow run paused at HITL confirmation."""
        run_record = self.store.get_workflow_run(run_id)
        if not run_record:
            raise ValueError("Workflow run not found.")
        if run_record["status"] != "hitl_pending" or not run_record.get("pending_hitl"):
            raise ValueError(f"Workflow run '{run_id}' is not waiting for HITL approval.")

        workflow = self.store.get_workflow(run_record["workflow_id"])
        if not workflow:
            raise ValueError("Parent workflow definition no longer exists.")

        paused = run_record["pending_hitl"]
        paused_node_id = paused["node_id"]

        if not approved:
            run_record["node_outputs"][paused_node_id] = {
                "status": "canceled",
                "output": "Canceled by user at HITL confirmation gate.",
                "tool_traces": [],
                "duration_ms": 0,
            }
            run_record["status"] = "canceled"
            run_record["pending_hitl"] = None
            run_record["completed_at"] = time.time()
            saved = self.store.save_workflow_run(run_record)
            self._emit_event(run_id, "run_canceled", {"run": saved})
            return saved

        run_record["status"] = "running"
        run_record["pending_hitl"] = None
        saved = self.store.save_workflow_run(run_record)

        if wait:
            return await self._drive_dag(saved, workflow, confirmed_node_ids={paused_node_id})

        task = asyncio.create_task(self._drive_dag(saved, workflow, confirmed_node_ids={paused_node_id}))
        self._active_tasks[run_id] = task
        return saved

    @staticmethod
    def _merge_trigger_defaults(nodes: List[Dict[str, Any]], user_inputs: Dict[str, Any]) -> Dict[str, Any]:
        merged = dict(user_inputs)
        for n in nodes:
            if n["type"] == "trigger":
                for field in (n.get("config") or {}).get("fields") or []:
                    key = field.get("key")
                    if key and (key not in merged or merged[key] in (None, "")):
                        if field.get("default") is not None:
                            merged[key] = field["default"]
        if "input" not in merged:
            merged["input"] = " | ".join(f"{k}: {v}" for k, v in merged.items() if v) or "Run workflow"
        return merged

    async def _drive_dag(
        self,
        run_record: Dict[str, Any],
        workflow: Dict[str, Any],
        confirmed_node_ids: Optional[Set[str]] = None
    ) -> Dict[str, Any]:
        """Execute DAG waves in topological order with parallel node concurrency and HITL pause support."""
        run_id = run_record["id"]
        nodes = workflow["graph"]["nodes"]
        edges = workflow["graph"]["edges"]
        node_map = {n["id"]: n for n in nodes}
        node_outputs: Dict[str, Dict[str, Any]] = dict(run_record.get("node_outputs") or {})
        trace_log: List[Dict[str, Any]] = list(run_record.get("trace") or [])
        trigger_input = run_record.get("trigger_input") or {}
        approved_nodes = set(confirmed_node_ids or set())

        self._emit_event(run_id, "run_started", {"run_id": run_id, "workflow_id": workflow["id"]})

        def _is_done(nid: str) -> bool:
            st = (node_outputs.get(nid) or {}).get("status")
            return st in ("completed", "skipped", "failed", "canceled")

        def _edge_is_active(e: Dict[str, Any]) -> bool:
            src_rec = node_outputs.get(e["source"]) or {}
            if src_rec.get("status") != "completed":
                return False
            src_node = node_map.get(e["source"]) or {}
            if src_node.get("type") == "condition":
                expected_port = "true" if src_rec.get("branch_result") else "false"
                port = (e.get("source_port") or "out").lower()
                if port in ("true", "false"):
                    return port == expected_port
            return True

        try:
            while True:
                pending_nodes = [n for n in nodes if not _is_done(n["id"])]
                if not pending_nodes:
                    break

                ready_wave: List[Dict[str, Any]] = []
                skipped_any = False

                for n in pending_nodes:
                    nid = n["id"]
                    incoming = [e for e in edges if e["target"] == nid]
                    if not incoming:
                        ready_wave.append(n)
                        continue
                    if not all(_is_done(e["source"]) for e in incoming):
                        continue

                    if any(_edge_is_active(e) for e in incoming):
                        ready_wave.append(n)
                    else:
                        node_outputs[nid] = {"status": "skipped", "output": "", "tool_traces": [], "duration_ms": 0}
                        trace_log.append({"node_id": nid, "type": n["type"], "status": "skipped"})
                        self._emit_event(run_id, "node_skipped", {"node_id": nid})
                        skipped_any = True

                if skipped_any and not ready_wave:
                    run_record["node_outputs"] = node_outputs
                    run_record["trace"] = trace_log
                    self.store.save_workflow_run(run_record)
                    continue

                if not ready_wave:
                    break

                for n in ready_wave:
                    self._emit_event(run_id, "node_started", {"node_id": n["id"], "label": n.get("label"), "type": n["type"]})

                async def _exec_wrapper(node_obj: Dict[str, Any]) -> Tuple[Dict[str, Any], Dict[str, Any]]:
                    parent_ids = [e["source"] for e in edges if e["target"] == node_obj["id"] and _edge_is_active(e)]
                    is_conf = node_obj["id"] in approved_nodes
                    res = await self._execute_single_node(
                        node=node_obj,
                        parent_ids=parent_ids,
                        trigger_input=trigger_input,
                        node_outputs=node_outputs,
                        confirmed=is_conf,
                    )
                    return node_obj, res

                wave_results = await asyncio.gather(*(_exec_wrapper(n) for n in ready_wave))

                paused_node_info: Optional[Dict[str, Any]] = None
                failed_error: Optional[str] = None

                for node_obj, res in wave_results:
                    nid = node_obj["id"]
                    node_outputs[nid] = res
                    trace_log.append({
                        "node_id": nid,
                        "label": node_obj.get("label"),
                        "type": node_obj["type"],
                        "status": res["status"],
                        "duration_ms": res.get("duration_ms", 0),
                    })
                    self.session_store.log_tool_traces(f"wf-run-{run_id}", res.get("tool_traces", []))

                    if res["status"] == "hitl_pending":
                        if paused_node_info is None:
                            paused_node_info = {
                                "node_id": nid,
                                "node_label": node_obj.get("label") or nid,
                                "description": res.get("hitl_description") or f"Confirm step '{node_obj.get('label') or nid}'",
                                "pending_action": res.get("pending_action"),
                            }
                    elif res["status"] == "failed":
                        failed_error = res.get("output") or f"Node '{nid}' failed."
                        self._emit_event(run_id, "node_failed", {"node_id": nid, "result": res})
                    else:
                        self._emit_event(run_id, "node_completed", {"node_id": nid, "result": res})

                run_record["node_outputs"] = node_outputs
                run_record["trace"] = trace_log

                if failed_error:
                    run_record["status"] = "failed"
                    run_record["error_message"] = failed_error
                    run_record["completed_at"] = time.time()
                    saved = self.store.save_workflow_run(run_record)
                    self._emit_event(run_id, "run_failed", {"run": saved})
                    return saved

                if paused_node_info:
                    run_record["status"] = "hitl_pending"
                    run_record["pending_hitl"] = paused_node_info
                    saved = self.store.save_workflow_run(run_record)
                    self._emit_event(run_id, "hitl_paused", {"run": saved, "pending_hitl": paused_node_info})
                    return saved

                self.store.save_workflow_run(run_record)

            # All reachable nodes completed cleanly
            run_record["status"] = "completed"
            run_record["pending_hitl"] = None
            run_record["completed_at"] = time.time()
            run_record["node_outputs"] = node_outputs
            run_record["trace"] = trace_log
            saved = self.store.save_workflow_run(run_record)
            self._emit_event(run_id, "run_completed", {"run": saved})
            return saved
        except Exception as e:
            run_record["status"] = "failed"
            run_record["error_message"] = str(e)
            run_record["completed_at"] = time.time()
            saved = self.store.save_workflow_run(run_record)
            self._emit_event(run_id, "run_failed", {"run": saved})
            return saved
        finally:
            self._active_tasks.pop(run_id, None)

    async def _execute_single_node(
        self,
        node: Dict[str, Any],
        parent_ids: List[str],
        trigger_input: Dict[str, Any],
        node_outputs: Dict[str, Dict[str, Any]],
        confirmed: bool
    ) -> Dict[str, Any]:
        started = time.perf_counter()
        ntype = node["type"]
        cfg = node.get("config") or {}
        parent_records = [node_outputs[pid] for pid in parent_ids if pid in node_outputs]

        def _elapsed() -> float:
            return round((time.perf_counter() - started) * 1000, 1)

        if ntype == "trigger":
            text = str(trigger_input.get("input") or json.dumps(trigger_input))
            return {"status": "completed", "output": text, "data": trigger_input, "tool_traces": [], "duration_ms": _elapsed()}

        if ntype == "hitl":
            preview_text = render_node_template(cfg.get("message") or "{{prev.output}}", trigger_input, node_outputs, parent_ids)
            if not confirmed:
                return {
                    "status": "hitl_pending",
                    "output": preview_text,
                    "tool_traces": [],
                    "duration_ms": _elapsed(),
                    "hitl_description": cfg.get("description") or f"Human approval checkpoint at '{node.get('label') or node['id']}'",
                    "pending_action": {"tool_name": "hitl_gate", "arguments": {"preview": preview_text[:800]}},
                }
            return {"status": "completed", "output": preview_text, "tool_traces": [], "duration_ms": _elapsed()}

        if ntype == "condition":
            text = "\n".join(str(r.get("output") or "") for r in parent_records)
            outcome = _evaluate_condition(cfg, text, parent_records)
            return {
                "status": "completed",
                "output": text,
                "branch_result": outcome,
                "tool_traces": [],
                "duration_ms": _elapsed(),
            }

        if ntype == "output":
            tmpl = cfg.get("template") or "{{prev.output}}"
            rendered = render_node_template(tmpl, trigger_input, node_outputs, parent_ids)
            all_traces = []
            for r in node_outputs.values():
                all_traces.extend(r.get("tool_traces") or [])
            return {"status": "completed", "output": rendered, "tool_traces": [], "aggregated_traces": all_traces, "duration_ms": _elapsed()}

        if ntype == "tool":
            tname = str(cfg.get("tool_name") or "")
            raw_args = cfg.get("arguments") or {}
            args = render_node_template(raw_args, trigger_input, node_outputs, parent_ids)
            if self.tool_studio.is_destructive(tname) and not confirmed:
                return {
                    "status": "hitl_pending",
                    "output": "",
                    "tool_traces": [{"tool": tname, "args": args, "hitl": "pending_confirmation"}],
                    "duration_ms": _elapsed(),
                    "hitl_description": f"Approve destructive tool '{tname}' in step '{node.get('label') or node['id']}'",
                    "pending_action": {"tool_name": tname, "arguments": args},
                }
            exec_out = await self.tool_studio.execute_tool(tname, args)
            res_payload = exec_out.get("result")
            text_out = _format_tool_output_text(tname, res_payload)
            is_err = isinstance(res_payload, dict) and res_payload.get("status") == "error"
            return {
                "status": "failed" if is_err else "completed",
                "output": text_out,
                "data": res_payload,
                "tool_traces": [{"tool": tname, "args": args, "duration_ms": exec_out.get("duration_ms"), "result": res_payload}],
                "duration_ms": _elapsed(),
            }

        if ntype == "agent":
            agent_id = str(cfg.get("agent_id") or "")
            agent = self.store.get_agent(agent_id)
            if not agent:
                return {"status": "failed", "output": f"Missing agent '{agent_id}'.", "tool_traces": [], "duration_ms": _elapsed()}

            prompt_tmpl = cfg.get("prompt") or "{{trigger.input}}"
            rendered_prompt = render_node_template(prompt_tmpl, trigger_input, node_outputs, parent_ids)
            upstream_ctx = {
                pid: (node_outputs[pid].get("output") or "")
                for pid in parent_ids
                if pid in node_outputs and (node_outputs[pid].get("status") == "completed")
            }

            agent_res = await self.custom_agents.run_agent(
                agent=agent,
                prompt=rendered_prompt,
                upstream_context=upstream_ctx or None,
                confirm_destructive=confirmed,
            )
            st = agent_res.get("status")
            if st == "hitl_pending_confirmation":
                pa = agent_res.get("pending_action") or {}
                return {
                    "status": "hitl_pending",
                    "output": agent_res.get("response", ""),
                    "tool_traces": agent_res.get("tool_traces", []),
                    "execution_mode": agent_res.get("execution_mode"),
                    "duration_ms": _elapsed(),
                    "hitl_description": f"Agent '{agent['name']}' requests confirmation to run '{pa.get('tool_name', 'action')}'",
                    "pending_action": pa,
                }
            if st in ("error", "scope_blocked", "max_iterations_exceeded"):
                return {
                    "status": "failed",
                    "output": agent_res.get("response", "Agent failed."),
                    "tool_traces": agent_res.get("tool_traces", []),
                    "execution_mode": agent_res.get("execution_mode"),
                    "duration_ms": _elapsed(),
                }
            return {
                "status": "completed",
                "output": agent_res.get("response", ""),
                "tool_traces": agent_res.get("tool_traces", []),
                "execution_mode": agent_res.get("execution_mode"),
                "duration_ms": _elapsed(),
            }

        return {"status": "failed", "output": f"Unknown node type '{ntype}'.", "tool_traces": [], "duration_ms": _elapsed()}

    async def stream_run_events(self, run_id: str) -> AsyncGenerator[str, None]:
        """Async generator yielding Server-Sent Events (SSE) for a workflow run."""
        snapshot = self.store.get_workflow_run(run_id)
        if not snapshot:
            yield f"data: {json.dumps({'type': 'error', 'message': 'Run not found'})}\n\n"
            return

        yield f"data: {json.dumps({'type': 'snapshot', 'run': snapshot}, default=str)}\n\n"
        if snapshot["status"] in TERMINAL_RUN_STATUSES or snapshot["status"] == "hitl_pending":
            return

        q: asyncio.Queue = asyncio.Queue(maxsize=100)
        self._event_queues.setdefault(run_id, []).append(q)
        try:
            while True:
                try:
                    event = await asyncio.wait_for(q.get(), timeout=15.0)
                    yield f"data: {json.dumps(event, default=str)}\n\n"
                    if event.get("type") in ("run_completed", "run_failed", "run_canceled", "hitl_paused"):
                        break
                except asyncio.TimeoutError:
                    yield ": keepalive\n\n"
                    curr = self.store.get_workflow_run(run_id)
                    if curr and (curr["status"] in TERMINAL_RUN_STATUSES or curr["status"] == "hitl_pending"):
                        yield f"data: {json.dumps({'type': 'snapshot', 'run': curr}, default=str)}\n\n"
                        break
        finally:
            queues = self._event_queues.get(run_id, [])
            if q in queues:
                queues.remove(q)
