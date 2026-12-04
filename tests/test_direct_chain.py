import asyncio
import pytest
from chatbot.agent import AgentOrchestrator
from chatbot.guardrails import heuristic_intent_check

@pytest.mark.asyncio
async def test_composite_weather_youtube_email():
    orchestrator = AgentOrchestrator()
    prompt = "Send the weather update via email to user@example.com also with a link of latest wwe official video link from youtube"

    hitl_triggered = []
    def mock_hitl(tool_name: str, args: dict) -> bool:
        hitl_triggered.append((tool_name, args))
        return False  # Request confirmation

    result = await orchestrator.run(
        user_prompt=prompt,
        hitl_callback=mock_hitl
    )

    print("Result status:", result.get("status"))
    print("Result response:\n", result.get("response"))
    print("Tool traces:", [t["tool"] for t in result.get("tool_traces", [])])

    assert result["status"] == "hitl_pending_confirmation"
    assert len(hitl_triggered) == 1
    assert hitl_triggered[0][0] == "gmail_send_email"
    assert hitl_triggered[0][1]["to"] == "user@example.com"
    assert "WWE" in hitl_triggered[0][1]["subject"]
    assert any(t["tool"] == "weather_get_current" for t in result["tool_traces"])
    assert any(t["tool"] == "youtube_search_videos" for t in result["tool_traces"])
    assert any(t["tool"] == "gmail_send_email" for t in result["tool_traces"])
    print("ALL ASSERTIONS PASSED!")

if __name__ == "__main__":
    asyncio.run(test_composite_weather_youtube_email())
