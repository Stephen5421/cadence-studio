from mcp_server.tools.youtube_tools import (
    youtube_search_videos,
    youtube_get_video_details,
    youtube_get_video_comments,
    youtube_list_my_playlists,
    youtube_create_playlist,
    youtube_add_video_to_playlist,
    youtube_get_channel_stats,
)
from mcp_server.tools.sheets_tools import (
    sheets_find_spreadsheets,
    sheets_create_spreadsheet,
    sheets_get_spreadsheet_metadata,
    sheets_add_worksheet,
    sheets_read_range,
    sheets_append_rows,
    sheets_update_range,
    sheets_clear_range,
)
from mcp_server.tools.gmail_tools import (
    gmail_search_messages,
    gmail_read_message,
    gmail_get_thread,
    gmail_create_draft,
    gmail_send_email,
    gmail_reply_to_thread,
    gmail_modify_labels,
)
from mcp_server.tools.calendar_tools import (
    calendar_list_events,
    calendar_create_event,
    calendar_quick_add,
    calendar_update_event,
    calendar_delete_event,
    calendar_check_free_busy,
)
from mcp_server.tools.weather_tools import (
    weather_get_current,
    weather_get_forecast,
)

__all__ = [
    # YouTube
    "youtube_search_videos",
    "youtube_get_video_details",
    "youtube_get_video_comments",
    "youtube_list_my_playlists",
    "youtube_create_playlist",
    "youtube_add_video_to_playlist",
    "youtube_get_channel_stats",
    # Sheets
    "sheets_find_spreadsheets",
    "sheets_create_spreadsheet",
    "sheets_get_spreadsheet_metadata",
    "sheets_add_worksheet",
    "sheets_read_range",
    "sheets_append_rows",
    "sheets_update_range",
    "sheets_clear_range",
    # Gmail
    "gmail_search_messages",
    "gmail_read_message",
    "gmail_get_thread",
    "gmail_create_draft",
    "gmail_send_email",
    "gmail_reply_to_thread",
    "gmail_modify_labels",
    # Calendar
    "calendar_list_events",
    "calendar_create_event",
    "calendar_quick_add",
    "calendar_update_event",
    "calendar_delete_event",
    "calendar_check_free_busy",
    # Weather
    "weather_get_current",
    "weather_get_forecast",
]
