import json
import pytest
from unittest.mock import MagicMock, patch
from mcp_server.tools import youtube_tools, sheets_tools, gmail_tools, calendar_tools, weather_tools


def test_youtube_iso_duration_parsing():
    """Test ISO 8601 duration parser for YouTube videos."""
    d1 = youtube_tools._parse_iso_duration("PT14M32S")
    assert d1["duration_seconds"] == 872
    assert d1["duration_formatted"] == "14:32"

    d2 = youtube_tools._parse_iso_duration("PT1H2M3S")
    assert d2["duration_seconds"] == 3723
    assert d2["duration_formatted"] == "1:02:03"


@patch("mcp_server.tools.youtube_tools.get_youtube_service")
def test_youtube_search_videos(mock_get_service):
    mock_service = MagicMock()
    mock_get_service.return_value = mock_service

    mock_execute = MagicMock()
    mock_execute.execute.return_value = {
        "items": [
            {
                "id": {"videoId": "test_vid_123"},
                "snippet": {
                    "title": "FastAPI & MCP Tutorial",
                    "channelTitle": "Code Academy",
                    "publishedAt": "2026-01-01T00:00:00Z",
                    "description": "Learn MCP server development."
                }
            }
        ]
    }
    mock_service.search.return_value.list.return_value = mock_execute

    result = youtube_tools.youtube_search_videos("FastAPI MCP", max_results=3)
    assert result["status"] == "success"
    assert len(result["data"]["videos"]) == 1
    assert result["data"]["videos"][0]["video_id"] == "test_vid_123"
    assert result["data"]["videos"][0]["url"] == "https://www.youtube.com/watch?v=test_vid_123"


def test_sheets_range_normalization():
    """Test A1 notation sheet name normalization with spaces."""
    assert sheets_tools._normalize_a1_range("Sheet1!A1:B10") == "Sheet1!A1:B10"
    assert sheets_tools._normalize_a1_range("Q3 Budget!A1:B10") == "'Q3 Budget'!A1:B10"
    assert sheets_tools._normalize_a1_range("'Already Quoted'!A1:D") == "'Already Quoted'!A1:D"


@patch("mcp_server.tools.sheets_tools.get_sheets_service")
def test_sheets_read_range_truncation(mock_get_service):
    mock_service = MagicMock()
    mock_get_service.return_value = mock_service

    # Generate 150 rows
    dummy_rows = [[f"Cell {r}_{c}" for c in range(3)] for r in range(150)]
    mock_execute = MagicMock()
    mock_execute.execute.return_value = {
        "range": "Sheet1!A1:C150",
        "values": dummy_rows
    }
    mock_service.spreadsheets.return_value.values.return_value.get.return_value = mock_execute

    result = sheets_tools.sheets_read_range("sheet123", "Sheet1!A1:C150")
    assert result["status"] == "success"
    # Should truncate at 100 rows
    assert result["data"]["row_count"] == 100
    assert result["data"]["total_available_rows"] == 150
    assert result["data"]["truncated"] is True


@patch("mcp_server.tools.gmail_tools.get_gmail_service")
def test_gmail_read_message_cleaning_and_wrapping(mock_get_service):
    mock_service = MagicMock()
    mock_get_service.return_value = mock_service

    import base64
    raw_html = "<html><body><h1>Hello</h1><script>evil()</script><p>Message text</p></body></html>"
    b64_data = base64.urlsafe_b64encode(raw_html.encode("utf-8")).decode("ASCII")

    mock_execute = MagicMock()
    mock_execute.execute.return_value = {
        "id": "msg_001",
        "threadId": "thread_001",
        "payload": {
            "mimeType": "text/html",
            "body": {"data": b64_data},
            "headers": [
                {"name": "Subject", "value": "Test Subject"},
                {"name": "From", "value": "sender@test.com"},
                {"name": "To", "value": "me@test.com"},
                {"name": "Date", "value": "2026-11-23"}
            ]
        }
    }
    mock_service.users.return_value.messages.return_value.get.return_value = mock_execute

    result = gmail_tools.gmail_read_message("msg_001")
    assert result["status"] == "success"
    data = result["data"]
    assert data["subject"] == "Test Subject"
    assert "<untrusted_email_body>" in data["body_plain"]
    assert "evil()" not in data["body_plain"]
    assert "Message text" in data["body_plain"]


def test_calendar_iso_normalization():
    """Test calendar timestamp conversion with timezone."""
    res1 = calendar_tools._normalize_iso_time("2026-11-24 15:00:00")
    assert res1 == "2026-11-24T15:00:00+05:30"

    res2 = calendar_tools._normalize_iso_time("2026-11-24T15:00:00Z")
    assert res2 == "2026-11-24T15:00:00Z"


@patch("urllib.request.urlopen")
def test_weather_get_current(mock_urlopen):
    """Test fetching current weather conditions."""
    geo_payload = json.dumps({
        "results": [{
            "name": "Mumbai",
            "country": "India",
            "admin1": "Maharashtra",
            "latitude": 19.076,
            "longitude": 72.8777,
            "timezone": "Asia/Kolkata"
        }]
    }).encode("utf-8")

    weather_payload = json.dumps({
        "current": {
            "temperature_2m": 29.5,
            "relative_humidity_2m": 68,
            "apparent_temperature": 32.1,
            "precipitation": 0.0,
            "weather_code": 1,
            "wind_speed_10m": 12.0,
            "time": "2026-11-23T23:00"
        }
    }).encode("utf-8")

    mock_resp1 = MagicMock()
    mock_resp1.read.return_value = geo_payload
    mock_resp1.__enter__.return_value = mock_resp1

    mock_resp2 = MagicMock()
    mock_resp2.read.return_value = weather_payload
    mock_resp2.__enter__.return_value = mock_resp2

    mock_urlopen.side_effect = [mock_resp1, mock_resp2]

    res = weather_tools.weather_get_current("Mumbai")
    assert res["status"] == "success"
    data = res["data"]
    assert "Mumbai" in data["location"]
    assert data["temperature_celsius"] == 29.5
    assert data["temperature_fahrenheit"] == 85.1
    assert data["condition"] == "Mainly clear"
    assert data["humidity_percent"] == 68


@patch("urllib.request.urlopen")
def test_weather_get_forecast(mock_urlopen):
    """Test fetching daily weather forecast."""
    geo_payload = json.dumps({
        "results": [{
            "name": "London",
            "country": "United Kingdom",
            "latitude": 51.5074,
            "longitude": -0.1278
        }]
    }).encode("utf-8")

    forecast_payload = json.dumps({
        "daily": {
            "time": ["2026-11-24", "2026-11-25"],
            "temperature_2m_max": [12.0, 14.0],
            "temperature_2m_min": [6.0, 7.5],
            "precipitation_probability_max": [10, 40],
            "weather_code": [0, 61]
        }
    }).encode("utf-8")

    mock_resp1 = MagicMock()
    mock_resp1.read.return_value = geo_payload
    mock_resp1.__enter__.return_value = mock_resp1

    mock_resp2 = MagicMock()
    mock_resp2.read.return_value = forecast_payload
    mock_resp2.__enter__.return_value = mock_resp2

    mock_urlopen.side_effect = [mock_resp1, mock_resp2]

    res = weather_tools.weather_get_forecast("London", days=2)
    assert res["status"] == "success"
    data = res["data"]
    assert len(data["forecast"]) == 2
    assert data["forecast"][0]["condition"] == "Clear sky"
    assert data["forecast"][1]["condition"] == "Slight rain"


def test_youtube_and_sheets_id_extractors():
    """Ensure full URLs and handles resolve cleanly to canonical IDs."""
    assert youtube_tools._extract_youtube_video_id("https://www.youtube.com/watch?v=dQw4w9WgXcQ&t=5s") == "dQw4w9WgXcQ"
    assert youtube_tools._extract_youtube_video_id("https://youtu.be/dQw4w9WgXcQ") == "dQw4w9WgXcQ"
    assert youtube_tools._extract_youtube_video_id("https://www.youtube.com/shorts/abc123XYZ00") == "abc123XYZ00"
    assert youtube_tools._extract_youtube_playlist_id("https://www.youtube.com/playlist?list=PL123456789") == "PL123456789"
    assert youtube_tools._parse_channel_identifier("https://www.youtube.com/@GoogleDevelopers") == (None, "@GoogleDevelopers")
    assert youtube_tools._parse_channel_identifier("UC_x5XG1OV2P6uZZ5FSM9Ttw") == ("UC_x5XG1OV2P6uZZ5FSM9Ttw", None)

    assert sheets_tools._extract_spreadsheet_id("https://docs.google.com/spreadsheets/d/1AbCDefGhi_123/edit#gid=0") == "1AbCDefGhi_123"
    assert sheets_tools._normalize_2d_values(["Col1", "Col2"]) == [["Col1", "Col2"]]


@patch("mcp_server.tools.youtube_tools.get_youtube_service")
def test_youtube_signup_required_error_mapping(mock_get_service):
    """401 youtubeSignupRequired must return clear YOUTUBE_CHANNEL_REQUIRED guidance."""
    from googleapiclient.errors import HttpError

    resp = MagicMock(status=401, reason="Unauthorized")
    err_body = json.dumps({
        "error": {
            "code": 401,
            "message": "Unauthorized",
            "errors": [{"message": "Unauthorized", "domain": "youtube.header", "reason": "youtubeSignupRequired"}]
        }
    }).encode("utf-8")
    mock_service = MagicMock()
    mock_service.playlists.return_value.insert.return_value.execute.side_effect = HttpError(resp, err_body)
    mock_get_service.return_value = mock_service

    res = youtube_tools.youtube_create_playlist("My Playlist")
    assert res["status"] == "error"
    assert res["error"]["code"] == "YOUTUBE_CHANNEL_REQUIRED"
    assert res["error"]["details"]["setup_url"] == "https://www.youtube.com/create_channel"
