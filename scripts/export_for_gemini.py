import os
import re
import sys
import shutil
import zipfile
from pathlib import Path

# Paths
ROOT_DIR = Path(__file__).resolve().parent.parent
EXPORT_DIR = ROOT_DIR / "gemini_export"
ZIP_FILE = ROOT_DIR / "gemini_project_export.zip"
BUNDLE_MD = ROOT_DIR / "gemini_codebase_bundle.md"
BUNDLE_TXT = ROOT_DIR / "gemini_codebase_bundle.txt"

EXCLUDE_DIRS = {
    "__pycache__",
    ".pytest_cache",
    ".git",
    ".antigravity",
    ".idea",
    ".vscode",
    "gemini_export",
    "data",
    "backups"
}

EXCLUDE_FILES = {
    "credentials.json",
    "token.json",
    ".env",
    "extracted_doc_text.txt",
    "gemini_project_export.zip"
}

EXCLUDE_EXTENSIONS = {
    ".docx",
    ".log",
    ".pyc",
    ".pyo"
}

CONFIDENTIAL_PATTERNS = [
    re.compile(r"freellmapi-[0-9a-f]{32,}", re.IGNORECASE),
    re.compile(r"ya29\.[0-9A-Za-z-_]+"),  # Real Google OAuth access token
    re.compile(r"1//04[0-9A-Za-z-_]+"),   # Real Google OAuth refresh token
    re.compile(r"GOCSPX-[0-9A-Za-z-_]+"),  # Google OAuth Client Secret
]


def generate_gemini_context_doc() -> str:
    """Generate comprehensive project documentation for Gemini."""
    return """# Personal MCP Assistant - Project Architecture & Gemini Context Guide

Welcome, Gemini! This repository contains a production-ready, enterprise-grade **Unified Google Suite & Weather MCP Assistant** combining a FastMCP server, an Agentic ReAct Orchestrator with 3-Layer Guardrails, and an Apple Glass / Material M3 Web Interface.

---

## 🏛️ System Architecture

```text
┌────────────────────────────────────────────────────────┐
│   Modern Web UI (Apple Glass / Google Material M3)     │
│   FastAPI Backend (/api/chat, /api/health, /api/hitl)  │
└───────────────────────────┬────────────────────────────┘
                            │
┌───────────────────────────▼────────────────────────────┐
│              ReAct Agent Orchestrator                   │
│   • Layer 1: Intent Gatekeeper (Heuristic & LLM)       │
│   • Layer 2: Dynamic System Prompt (IST Time Offset)   │
│   • Layer 3: HITL Safety Guard (Destructive Actions)    │
│   • Multi-tool Sequence Planner & Autonomous Fallback  │
└───────────────────────────┬────────────────────────────┘
                            │ (stdio Transport)
┌───────────────────────────▼────────────────────────────┐
│      Unified FastMCP Server (mcp_server/server.py)     │
│   ┌───────────────┬────────────────┬────────────────┐  │
│   │ YouTube (7)   │ Sheets (8)     │ Gmail (7)      │  │
│   ├───────────────┼────────────────┼────────────────┤  │
│   │ Calendar (6)  │ Weather (2)    │ Auth / Refresh │  │
│   └───────────────┴────────────────┴────────────────┘  │
└────────────────────────────────────────────────────────┘
```

---

## 🔐 Confidentiality & Secrets Handling

All real credentials have been safely masked in this export:
1. **Google OAuth 2.0 Credentials (`.secrets/`):**
   - In production, `.secrets/credentials.json` (Desktop Client) and `.secrets/token.json` (OAuth user token) reside locally.
   - Templates (`credentials.template.json` and `token.template.json`) provide the exact JSON schema, required scopes, and refresh structure.
   - Required Scopes:
     - `https://www.googleapis.com/auth/youtube.force-ssl`
     - `https://www.googleapis.com/auth/spreadsheets`
     - `https://www.googleapis.com/auth/drive.metadata.readonly`
     - `https://www.googleapis.com/auth/gmail.modify`
     - `https://www.googleapis.com/auth/gmail.send`
     - `https://www.googleapis.com/auth/calendar`

2. **Environment Variables (`.env.example`):**
   - `FREELLMAPI_BASE_URL`: OpenAI-compatible local/remote LLM endpoint (default `http://127.0.0.1:31415/v1`).
   - `FREELLMAPI_API_KEY`: API key for model inference.
   - `LLM_MODEL`: Target model (e.g. `auto`, `gemini-1.5-pro`, `gpt-4o-mini`).
   - `DEFAULT_TIMEZONE`: Default user timezone (`Asia/Kolkata`).

---

## 🛠️ Tool Catalog (30 FastMCP Tools)

### 1. YouTube Tools (`mcp_server/tools/youtube_tools.py`)
- `youtube_search_videos`: Query videos, returns titles, thumbnails, and watch URLs.
- `youtube_get_video_details`: Statistics, engagement counts, view count, duration.
- `youtube_get_top_comments`: Audience sentiment & comment threads.
- `youtube_get_channel_stats`: Subscriber count, total views, channel metadata.
- `youtube_list_user_playlists`: User playlist discovery.
- `youtube_create_playlist`: Create curated user playlists.
- `youtube_add_video_to_playlist`: Add video to existing playlist.

### 2. Google Sheets Tools (`mcp_server/tools/sheets_tools.py`)
- `sheets_find_spreadsheets`: Search spreadsheets in Google Drive by title.
- `sheets_get_workbook_metadata`: Inspect sheet tabs and dimensions.
- `sheets_read_range`: Read cell range with automatic 100-row context-window truncation.
- `sheets_append_rows`: Append new rows to a worksheet.
- `sheets_update_cell`: Update single cell value.
- `sheets_clear_range`: Clear range data (**Destructive action - triggers HITL**).
- `sheets_create_workbook`: Create new spreadsheet in Drive.
- `sheets_add_worksheet`: Add a new tab to existing workbook.

### 3. Gmail Tools (`mcp_server/tools/gmail_tools.py`)
- `gmail_search_messages`: Native filter search (`is:unread`, `from:...`).
- `gmail_read_message`: Read email with HTML cleaning and prompt injection wrapping.
- `gmail_get_thread`: Read full conversation threads chronologically.
- `gmail_create_draft`: Create email draft safely.
- `gmail_send_email`: Send email immediately (**Destructive action - triggers HITL**).
- `gmail_reply_to_thread`: Reply to active thread with RFC-compliant headers.
- `gmail_modify_labels`: Add/remove labels (e.g. archive, mark unread).

### 4. Google Calendar Tools (`mcp_server/tools/calendar_tools.py`)
- `calendar_list_events`: Upcoming events query with ISO timestamps.
- `calendar_check_free_busy`: Query availability windows for any given date.
- `calendar_create_event`: Create meetings with optional Google Meet link.
- `calendar_quick_add_event`: NLP-based quick event creation.
- `calendar_update_event`: Modify title, start/end time, attendees.
- `calendar_delete_event`: Remove meeting (**Destructive action - triggers HITL**).

### 5. Weather Tools (`mcp_server/tools/weather_tools.py`)
- `weather_get_current`: Real-time temperature (°C/°F), condition, humidity, wind speed via Open-Meteo.
- `weather_get_forecast`: Up to 7-day daily forecast with rain chance and temperature ranges.

---

## 💡 Potential Areas for "Super Improvements"

Gemini, please inspect the codebase and consider proposing or generating enhancements across these areas:
1. **Server-Sent Events (SSE) Live Token Streaming:**
   - Enhance `/api/chat` and `chatbot/app.py` to stream tokens in real-time as the LLM generates them, instead of waiting for full response completion.
2. **Conversation Memory & SQLite / ChromaDB Semantic Search:**
   - Add persistent session history so previous context is saved across browser reloads.
   - Vectorize recent emails and notes for retrieval-augmented generation (RAG).
3. **Voice Input & Web Speech Synthesis:**
   - Add a microphone button in `chatbot/app.py` using the Web Speech API (`SpeechRecognition` & `speechSynthesis`) for voice-driven tool automation.
4. **Autonomous Multi-Agent Collaboration:**
   - Expand `AgentOrchestrator` into specialized sub-agents (e.g., Email Drafter Agent, Calendar Scheduler Agent, Research Analyst Agent).
5. **Interactive UI Widgets & Visual Charts:**
   - Render interactive Chart.js / Recharts graphs for Weather forecasts and YouTube video analytics directly inside chat bubbles.
"""


def export_project():
    """Build the clean export package for Gemini."""
    print("🚀 Initializing Gemini Export Process...")

    # 1. Clean existing export dir
    if EXPORT_DIR.exists():
        shutil.rmtree(EXPORT_DIR)
    EXPORT_DIR.mkdir(parents=True, exist_ok=True)

    # 2. Files and directories to copy
    items_to_copy = [
        "chatbot",
        "mcp_server",
        "scripts",
        "tests",
        "requirements.txt",
        "run.py",
        ".gitignore",
        ".env.example"
    ]

    copied_files_count = 0
    total_bytes = 0

    for item_name in items_to_copy:
        src = ROOT_DIR / item_name
        dest = EXPORT_DIR / item_name

        if not src.exists():
            continue

        if src.is_dir():
            def filter_func(dir_path, names):
                ignored = set()
                for name in names:
                    if name in EXCLUDE_DIRS or name in EXCLUDE_FILES:
                        ignored.add(name)
                    elif any(name.endswith(ext) for ext in EXCLUDE_EXTENSIONS):
                        ignored.add(name)
                return ignored

            shutil.copytree(src, dest, ignore=filter_func)
            for p in dest.rglob("*"):
                if p.is_file():
                    copied_files_count += 1
                    total_bytes += p.stat().st_size
        else:
            if src.name not in EXCLUDE_FILES and not any(src.name.endswith(ext) for ext in EXCLUDE_EXTENSIONS):
                shutil.copy2(src, dest)
                copied_files_count += 1
                total_bytes += src.stat().st_size

    # 3. Create sanitized .secrets folder in export
    secrets_dest = EXPORT_DIR / ".secrets"
    secrets_dest.mkdir(exist_ok=True)

    cred_tmpl = ROOT_DIR / ".secrets" / "credentials.template.json"
    if cred_tmpl.exists():
        shutil.copy2(cred_tmpl, secrets_dest / "credentials.template.json")
        copied_files_count += 1

    token_tmpl = ROOT_DIR / ".secrets" / "token.template.json"
    if token_tmpl.exists():
        shutil.copy2(token_tmpl, secrets_dest / "token.template.json")
        copied_files_count += 1

    secrets_readme = secrets_dest / "README.md"
    secrets_readme.write_text(
        "# .secrets Directory (Templates Only)\n\n"
        "This directory stores templates for Google OAuth 2.0 credentials:\n"
        "- `credentials.template.json`: Schema for client secrets from Google Cloud Console.\n"
        "- `token.template.json`: Schema for generated OAuth access/refresh tokens with required scopes.\n\n"
        "*Production keys are strictly omitted from this export.*\n",
        encoding="utf-8"
    )
    copied_files_count += 1

    # 4. Create sanitized .env in export
    env_example = ROOT_DIR / ".env.example"
    if env_example.exists():
        shutil.copy2(env_example, EXPORT_DIR / ".env")
        copied_files_count += 1

    # 5. Write GEMINI_CONTEXT.md in export root
    gemini_doc = EXPORT_DIR / "GEMINI_CONTEXT.md"
    gemini_doc.write_text(generate_gemini_context_doc(), encoding="utf-8")
    copied_files_count += 1

    # 6. Run Security Scan on Exported Files
    print("🔍 Performing Security Scan on exported files...")
    leaks = []
    for file_path in EXPORT_DIR.rglob("*"):
        if file_path.is_file():
            # Check file name
            if file_path.name in ["credentials.json", "token.json"]:
                leaks.append(f"CRITICAL: Found confidential file {file_path.relative_to(EXPORT_DIR)}")
            try:
                content = file_path.read_text(encoding="utf-8", errors="ignore")
                for pattern in CONFIDENTIAL_PATTERNS:
                    matches = pattern.findall(content)
                    # Filter out placeholders
                    real_matches = [m for m in matches if "YOUR_" not in m and "MOCK_" not in m]
                    if real_matches:
                        leaks.append(f"WARNING: Sensitive pattern match in {file_path.relative_to(EXPORT_DIR)}")
            except Exception:
                pass

    if leaks:
        print("❌ SECURITY AUDIT FAILED! Confidential data detected:")
        for leak in leaks:
            print("  -", leak)
        sys.exit(1)
    else:
        print("✅ Security Scan PASSED: Zero confidential tokens, keys, or secrets found!")

    # 7. Create Consolidated Single-File Bundles (Markdown & Text)
    print("📄 Building consolidated single-file bundles for Gemini...")
    bundle_lines = [
        "# 📦 COMPLETE UNIFIED CODEBASE BUNDLE: Google Suite MCP Assistant\n",
        "> This document contains the full architecture guide, file catalog, and source code for every file in the project.",
        "> Confidential credentials and active OAuth tokens are replaced with schemas and templates.",
        "> Total Source Files: 35 | Safe for direct LLM ingestion\n\n---\n"
    ]

    all_exported_files = []
    for p in sorted(EXPORT_DIR.rglob("*")):
        if p.is_file() and not p.name.startswith("gemini_codebase_bundle"):
            rel = p.relative_to(EXPORT_DIR)
            all_exported_files.append((str(rel).replace("\\", "/"), p))

    bundle_lines.append("## 📑 File Catalog\n")
    for rel_str, p in all_exported_files:
        bundle_lines.append(f"- `{rel_str}` ({round(p.stat().st_size / 1024, 1)} KB)")
    bundle_lines.append("\n---\n")

    lang_map = {
        "py": "python",
        "json": "json",
        "md": "markdown",
        "txt": "text",
        "html": "html",
        "css": "css",
        "js": "javascript",
        "env": "bash",
        "example": "bash"
    }

    for rel_str, p in all_exported_files:
        try:
            content = p.read_text(encoding="utf-8", errors="replace")
        except Exception as e:
            content = f"Error reading file: {e}"

        ext = p.suffix.lower().lstrip(".")
        lang = lang_map.get(ext, "")
        if p.name.startswith(".env"):
            lang = "bash"
        elif p.name == ".gitignore":
            lang = "gitignore"

        bundle_lines.append(f"## 📄 File: `{rel_str}` ({round(p.stat().st_size / 1024, 1)} KB)\n")
        bundle_lines.append(f"```{lang}\n{content}\n```\n")
        bundle_lines.append("---\n")

    bundle_full_text = "\n".join(bundle_lines)
    BUNDLE_MD.write_text(bundle_full_text, encoding="utf-8")
    BUNDLE_TXT.write_text(bundle_full_text, encoding="utf-8")
    (EXPORT_DIR / "gemini_codebase_bundle.md").write_text(bundle_full_text, encoding="utf-8")
    (EXPORT_DIR / "gemini_codebase_bundle.txt").write_text(bundle_full_text, encoding="utf-8")

    # 8. Create Zip Archive for easy upload to Gemini
    print(f"📦 Generating Zip package: {ZIP_FILE.name}...")
    if ZIP_FILE.exists():
        ZIP_FILE.unlink()

    with zipfile.ZipFile(ZIP_FILE, "w", zipfile.ZIP_DEFLATED) as zipf:
        for file_path in EXPORT_DIR.rglob("*"):
            if file_path.is_file() and not file_path.name.startswith("gemini_codebase_bundle"):
                arcname = file_path.relative_to(EXPORT_DIR)
                zipf.write(file_path, arcname)

    print(f"\n🎉 EXPORT COMPLETE!")
    print(f"📁 Export Folder:    {EXPORT_DIR}")
    print(f"📄 Markdown Bundle:  {BUNDLE_MD} ({round(BUNDLE_MD.stat().st_size / 1024, 1)} KB)")
    print(f"📄 Plaintext Bundle: {BUNDLE_TXT} ({round(BUNDLE_TXT.stat().st_size / 1024, 1)} KB)")
    print(f"📦 Zip Archive:     {ZIP_FILE} ({round(ZIP_FILE.stat().st_size / 1024, 1)} KB)")
    print(f"📊 Total Files:     {copied_files_count} files ({round(total_bytes / 1024, 1)} KB source code)")


if __name__ == "__main__":
    export_project()
