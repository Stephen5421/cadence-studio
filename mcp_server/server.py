import sys
import os
import logging
from typing import Any, Dict, List, Optional
from dotenv import load_dotenv

load_dotenv()

# STRICT STDIO PROTOCOL SAFETY: Stderr logging only!
logging.basicConfig(
    stream=sys.stderr,
    level=os.getenv("MCP_LOG_LEVEL", "INFO").upper(),
    format="%(asctime)s [%(levelname)s] %(name)s: %(message)s"
)
logger = logging.getLogger("mcp_server.server")

from mcp.server.fastmcp import FastMCP
from mcp_server import tools

# Initialize Unified FastMCP Server
mcp = FastMCP(
    name="google-suite-unified",
    instructions="Unified FastMCP Server providing tools for YouTube, Google Sheets, Gmail, Google Calendar, and Weather."
)

logger.info("Registering Modernized Google MCP Tools...")

# -------------------------------------------------------------------------
# 1. YouTube Tools (7 tools)
# -------------------------------------------------------------------------
@mcp.tool()
def youtube_search_videos(query: str, max_results: int = 5, order: str = "relevance") -> Dict[str, Any]:
    """Search YouTube videos. Includes thumbnails, direct watch URLs, and channel information."""
    return tools.youtube_search_videos(query=query, max_results=max_results, order=order)

@mcp.tool()
def youtube_get_video_details(video_id: str) -> Dict[str, Any]:
    """Retrieve comprehensive metadata, thumbnails, and engagement metrics for a video."""
    return tools.youtube_get_video_details(video_id=video_id)

@mcp.tool()
def youtube_get_video_comments(video_id: str, max_results: int = 10) -> Dict[str, Any]:
    """Fetch top audience comments and discussion on a specific YouTube video."""
    return tools.youtube_get_video_comments(video_id=video_id, max_results=max_results)

@mcp.tool()
def youtube_list_my_playlists(max_results: int = 10) -> Dict[str, Any]:
    """List playlists owned by the authenticated YouTube user."""
    return tools.youtube_list_my_playlists(max_results=max_results)

@mcp.tool()
def youtube_create_playlist(title: str, description: str = "", privacy_status: str = "private") -> Dict[str, Any]:
    """Create a new playlist under the user's YouTube account."""
    return tools.youtube_create_playlist(title=title, description=description, privacy_status=privacy_status)

@mcp.tool()
def youtube_add_video_to_playlist(playlist_id: str, video_id: str) -> Dict[str, Any]:
    """Append a specific video to an existing YouTube playlist."""
    return tools.youtube_add_video_to_playlist(playlist_id=playlist_id, video_id=video_id)

@mcp.tool()
def youtube_get_channel_stats(channel_id: str) -> Dict[str, Any]:
    """Fetch public statistics and metrics for a target YouTube channel."""
    return tools.youtube_get_channel_stats(channel_id=channel_id)


# -------------------------------------------------------------------------
# 2. Google Sheets Tools (8 tools)
# -------------------------------------------------------------------------
@mcp.tool()
def sheets_find_spreadsheets(name_query: str) -> Dict[str, Any]:
    """Resolves human-readable spreadsheet titles to exact spreadsheetId strings via Google Drive API."""
    return tools.sheets_find_spreadsheets(name_query=name_query)

@mcp.tool()
def sheets_create_spreadsheet(title: str, sheet_names: Optional[List[str]] = None) -> Dict[str, Any]:
    """Create a new Google Sheet workbook with optional sheet tab names."""
    return tools.sheets_create_spreadsheet(title=title, sheet_names=sheet_names)

@mcp.tool()
def sheets_get_spreadsheet_metadata(spreadsheet_id: str) -> Dict[str, Any]:
    """Retrieve workbook metadata including title, web link, and all worksheet tabs."""
    return tools.sheets_get_spreadsheet_metadata(spreadsheet_id=spreadsheet_id)

@mcp.tool()
def sheets_add_worksheet(spreadsheet_id: str, title: str) -> Dict[str, Any]:
    """Append a new worksheet tab into an existing Google Spreadsheet."""
    return tools.sheets_add_worksheet(spreadsheet_id=spreadsheet_id, title=title)

@mcp.tool()
def sheets_read_range(spreadsheet_id: str, range_a1: str) -> Dict[str, Any]:
    """Read cell values using A1 notation. Limits output to 100 rows to protect context window."""
    return tools.sheets_read_range(spreadsheet_id=spreadsheet_id, range_a1=range_a1)

@mcp.tool()
def sheets_append_rows(spreadsheet_id: str, range_a1: str, rows: List[List[Any]]) -> Dict[str, Any]:
    """Append row data below existing content in a table using USER_ENTERED formatting."""
    return tools.sheets_append_rows(spreadsheet_id=spreadsheet_id, range_a1=range_a1, rows=rows)

@mcp.tool()
def sheets_update_range(spreadsheet_id: str, range_a1: str, values: List[List[Any]]) -> Dict[str, Any]:
    """Overwrite specific cell values within an A1 range using USER_ENTERED formatting."""
    return tools.sheets_update_range(spreadsheet_id=spreadsheet_id, range_a1=range_a1, values=values)

@mcp.tool()
def sheets_clear_range(spreadsheet_id: str, range_a1: str) -> Dict[str, Any]:
    """Clears all content and formatting from a cell range. Flagged for HITL confirmation."""
    return tools.sheets_clear_range(spreadsheet_id=spreadsheet_id, range_a1=range_a1)


# -------------------------------------------------------------------------
# 3. Gmail Tools (7 tools)
# -------------------------------------------------------------------------
@mcp.tool()
def gmail_search_messages(query: str, max_results: int = 10) -> Dict[str, Any]:
    """Query emails using native search syntax. Includes direct web links to open in Gmail."""
    return tools.gmail_search_messages(query=query, max_results=max_results)

@mcp.tool()
def gmail_read_message(message_id: str) -> Dict[str, Any]:
    """Fetch message contents, stripping HTML bloat and wrapping in security protection tags."""
    return tools.gmail_read_message(message_id=message_id)

@mcp.tool()
def gmail_get_thread(thread_id: str) -> Dict[str, Any]:
    """Retrieve all emails in an email conversation thread in chronological order."""
    return tools.gmail_get_thread(thread_id=thread_id)

@mcp.tool()
def gmail_create_draft(to: str, subject: str, body: str, cc: Optional[str] = None) -> Dict[str, Any]:
    """Construct an email draft in Gmail without transmitting it."""
    return tools.gmail_create_draft(to=to, subject=subject, body=body, cc=cc)

@mcp.tool()
def gmail_send_email(to: str, subject: str, body: str, cc: Optional[str] = None) -> Dict[str, Any]:
    """Transmit an email via Gmail. Flagged for HITL confirmation."""
    return tools.gmail_send_email(to=to, subject=subject, body=body, cc=cc)

@mcp.tool()
def gmail_reply_to_thread(thread_id: str, message_id: str, body: str) -> Dict[str, Any]:
    """Post a direct reply into an active email thread with proper In-Reply-To and References headers."""
    return tools.gmail_reply_to_thread(thread_id=thread_id, message_id=message_id, body=body)

@mcp.tool()
def gmail_modify_labels(message_id: str, add_labels: Optional[List[str]] = None, remove_labels: Optional[List[str]] = None) -> Dict[str, Any]:
    """Update message labels (e.g. mark as read by removing UNREAD)."""
    return tools.gmail_modify_labels(message_id=message_id, add_labels=add_labels, remove_labels=remove_labels)


# -------------------------------------------------------------------------
# 4. Google Calendar Tools (6 tools)
# -------------------------------------------------------------------------
@mcp.tool()
def calendar_list_events(time_min: str, time_max: str, calendar_id: str = "primary", query: Optional[str] = None) -> Dict[str, Any]:
    """Retrieve scheduled events within a time window. Returns direct calendar and Meet links."""
    return tools.calendar_list_events(time_min=time_min, time_max=time_max, calendar_id=calendar_id, query=query)

@mcp.tool()
def calendar_create_event(
    summary: str,
    start_time: str,
    end_time: str,
    description: Optional[str] = None,
    attendees: Optional[List[str]] = None,
    add_meet_link: bool = False,
    calendar_id: str = "primary"
) -> Dict[str, Any]:
    """Schedule a new event with optional attendees and Google Meet link generation."""
    return tools.calendar_create_event(
        summary=summary,
        start_time=start_time,
        end_time=end_time,
        description=description,
        attendees=attendees,
        add_meet_link=add_meet_link,
        calendar_id=calendar_id
    )

@mcp.tool()
def calendar_quick_add(text: str, calendar_id: str = "primary") -> Dict[str, Any]:
    """Quickly create a calendar event using natural language (e.g., 'Lunch with Bob tomorrow at 12pm')."""
    return tools.calendar_quick_add(text=text, calendar_id=calendar_id)

@mcp.tool()
def calendar_update_event(event_id: str, updates: Dict[str, Any], calendar_id: str = "primary") -> Dict[str, Any]:
    """Modify fields of an existing calendar event (e.g., start time, title, attendee list)."""
    return tools.calendar_update_event(event_id=event_id, updates=updates, calendar_id=calendar_id)

@mcp.tool()
def calendar_delete_event(event_id: str, calendar_id: str = "primary") -> Dict[str, Any]:
    """Delete a scheduled event from Google Calendar. Flagged for HITL confirmation."""
    return tools.calendar_delete_event(event_id=event_id, calendar_id=calendar_id)

@mcp.tool()
def calendar_check_free_busy(time_min: str, time_max: str, calendars: Optional[List[str]] = None) -> Dict[str, Any]:
    """Check availability and busy slots across designated calendars."""
    return tools.calendar_check_free_busy(time_min=time_min, time_max=time_max, calendars=calendars)


# -------------------------------------------------------------------------
# 5. Weather Tools (2 tools)
# -------------------------------------------------------------------------
@mcp.tool()
def weather_get_current(location: str) -> Dict[str, Any]:
    """
    Fetch current real-time weather conditions for any location or city worldwide.
    Returns temperature (°C/°F), condition, feels-like, humidity, precipitation, and wind speed.
    """
    return tools.weather_get_current(location=location)

@mcp.tool()
def weather_get_forecast(location: str, days: int = 5) -> Dict[str, Any]:
    """
    Fetch daily weather forecast (up to 7 days) for any location worldwide.
    Returns daily max/min temperatures, precipitation chance, and conditions.
    """
    return tools.weather_get_forecast(location=location, days=days)


logger.info("All 30 modernized tools successfully registered on Google-Suite-Unified FastMCP Server.")

if __name__ == "__main__":
    mcp.run()
