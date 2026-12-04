"""
Cadence Studio - Fail-Proof One-Click Launcher
Finds an available local port (preferring 8000), boots FastAPI + FastMCP,
waits for /api/health readiness, and opens the browser cleanly with cache-busting.
Usage:
    python run.py
"""
import socket
import threading
import time
import urllib.request
import webbrowser
from pathlib import Path


def find_available_port(preferred_port: int = 8000, max_tries: int = 10) -> int:
    """Return preferred_port if free, otherwise the next available port on 127.0.0.1."""
    for port in range(preferred_port, preferred_port + max_tries):
        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
            if s.connect_ex(("127.0.0.1", port)) != 0:
                return port
    return preferred_port


def open_browser_when_ready(port: int, boot_token: str) -> None:
    """Wait until the new Uvicorn server answers /api/health before launching browser."""
    health_url = f"http://127.0.0.1:{port}/api/health"
    target_url = f"http://127.0.0.1:{port}/?v={boot_token}"
    for _ in range(60):  # Up to 30s
        try:
            with urllib.request.urlopen(health_url, timeout=1.0) as resp:
                if resp.status == 200:
                    webbrowser.open(target_url)
                    return
        except Exception:
            time.sleep(0.5)


if __name__ == "__main__":
    root_dir = Path(__file__).resolve().parent
    port = find_available_port(8000)
    boot_token = str(int(time.time()))

    print("\n" + "=" * 72)
    print("  🚀 Cadence Studio v2.6 (Chat + Agentic Workstation)")
    print(f"  🌐 Web Interface: http://127.0.0.1:{port}/")
    if port != 8000:
        print(f"  ℹ️  Port 8000 was already occupied; launched fresh server on {port}.")
    print("  🧩 Studio Modules: Tool Studio • Agent Builder • Workflow Canvas")
    print("  ✨ Connected Apps: YouTube • Sheets • Gmail • Calendar • Weather")
    print("  ⏳ Waiting for FastMCP server startup before opening browser...")
    print("  ⚡ Press Ctrl+C anytime to stop.")
    print("=" * 72 + "\n")

    threading.Thread(
        target=open_browser_when_ready,
        args=(port, boot_token),
        daemon=True,
    ).start()

    import uvicorn
    uvicorn.run(
        "chatbot.app:app",
        host="127.0.0.1",
        port=port,
        reload=True,
        reload_dirs=[str(root_dir / "chatbot"), str(root_dir / "mcp_server")],
    )
