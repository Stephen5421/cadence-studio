import os
import uuid
import re
from datetime import datetime
from zoneinfo import ZoneInfo
from typing import Any, Dict, List, Optional
from mcp_server.auth import get_calendar_service
from mcp_server.utils.error_handler import handle_tool_errors
from mcp_server.utils.rate_limiter import exponential_backoff_retry


def _get_default_tz() -> ZoneInfo:
    """Resolve configured timezone from environment, defaulting to Asia/Kolkata."""
    tz_name = os.getenv("DEFAULT_TIMEZONE", "Asia/Kolkata").strip() or "Asia/Kolkata"
    try:
        return ZoneInfo(tz_name)
    except Exception:
        return ZoneInfo("Asia/Kolkata")


def _normalize_iso_time(time_str: str) -> str:
    """Ensure timestamp string conforms to RFC3339 / ISO 8601 with explicit timezone offset."""
    time_str = time_str.strip()
    if re.search(r"(Z|[+-]\d{2}:?\d{2})$", time_str):
        return time_str

    tz = _get_default_tz()
    for fmt in ("%Y-%m-%d %H:%M:%S", "%Y-%m-%dT%H:%M:%S", "%Y-%m-%d %H:%M", "%Y-%m-%d"):
        try:
            dt = datetime.strptime(time_str, fmt).replace(tzinfo=tz)
            return dt.isoformat()
        except ValueError:
            continue

    return time_str


@handle_tool_errors
def calendar_list_events(
    time_min: str,
    time_max: str,
    calendar_id: str = "primary",
    query: Optional[str] = None
) -> Dict[str, Any]:
    """
    Retrieve scheduled events within a specific time window.
    Expands recurring event instances and returns direct calendar and Meet links.
    """
    service = get_calendar_service()
    t_min = _normalize_iso_time(time_min)
    t_max = _normalize_iso_time(time_max)

    target_calendars = [calendar_id]
    if calendar_id == "all":
        try:
            cal_list = service.calendarList().list().execute().get("items", [])
            target_calendars = [
                c["id"] for c in cal_list
                if c.get("primary") or "holiday" in c.get("id", "").lower() or "holiday" in c.get("summary", "").lower()
            ] or ["primary"]
        except Exception:
            target_calendars = ["primary"]

    items = []
    for cid in target_calendars:
        @exponential_backoff_retry(max_retries=3)
        def _list(c_id=cid):
            params = {
                "calendarId": c_id,
                "timeMin": t_min,
                "timeMax": t_max,
                "singleEvents": True,
                "orderBy": "startTime"
            }
            if query:
                params["q"] = query
            return service.events().list(**params).execute()
        try:
            res = _list()
            items.extend(res.get("items", []))
        except Exception:
            continue

    items.sort(key=lambda x: x.get("start", {}).get("dateTime") or x.get("start", {}).get("date") or "")

    events = []
    for item in items:
        start = item.get("start", {}).get("dateTime") or item.get("start", {}).get("date")
        end = item.get("end", {}).get("dateTime") or item.get("end", {}).get("date")
        attendees = [a.get("email") for a in item.get("attendees", []) if a.get("email")]
        meet_link = item.get("hangoutLink") or item.get("conferenceData", {}).get("entryPoints", [{}])[0].get("uri", "")

        events.append({
            "event_id": item.get("id"),
            "summary": item.get("summary", "(No Title)"),
            "start": start,
            "end": end,
            "location": item.get("location", ""),
            "description": item.get("description", ""),
            "attendees": attendees,
            "html_link": item.get("htmlLink", ""),
            "meet_link": meet_link
        })

    return {"events": events, "count": len(events), "time_min": t_min, "time_max": t_max}


@handle_tool_errors
def calendar_create_event(
    summary: str,
    start_time: str,
    end_time: str,
    description: Optional[str] = None,
    attendees: Optional[List[str]] = None,
    add_meet_link: bool = False,
    calendar_id: str = "primary"
) -> Dict[str, Any]:
    """
    Schedule a new event with optional attendees and Google Meet link generation.
    """
    service = get_calendar_service()
    t_start = _normalize_iso_time(start_time)
    t_end = _normalize_iso_time(end_time)

    body: Dict[str, Any] = {
        "summary": summary,
        "description": description or "",
        "start": {"dateTime": t_start},
        "end": {"dateTime": t_end}
    }

    if attendees:
        body["attendees"] = [{"email": email} for email in attendees]

    conference_version = 0
    if add_meet_link:
        conference_version = 1
        body["conferenceData"] = {
            "createRequest": {
                "requestId": f"meet-{uuid.uuid4().hex[:10]}",
                "conferenceSolutionKey": {"type": "hangoutsMeet"}
            }
        }

    @exponential_backoff_retry(max_retries=3)
    def _create():
        kwargs = {
            "calendarId": calendar_id,
            "body": body
        }
        if conference_version > 0:
            kwargs["conferenceDataVersion"] = conference_version
        return service.events().insert(**kwargs).execute()

    res = _create()
    meet_link = res.get("hangoutLink") or res.get("conferenceData", {}).get("entryPoints", [{}])[0].get("uri", "")

    return {
        "event_id": res.get("id"),
        "summary": res.get("summary", summary),
        "start": res.get("start", {}).get("dateTime"),
        "end": res.get("end", {}).get("dateTime"),
        "html_link": res.get("htmlLink", ""),
        "meet_link": meet_link
    }


@handle_tool_errors
def calendar_quick_add(text: str, calendar_id: str = "primary") -> Dict[str, Any]:
    """
    Quickly create a calendar event using natural language (e.g., 'Team sync tomorrow at 3pm').
    Google Calendar natively parses the time, date, and title.
    """
    service = get_calendar_service()

    @exponential_backoff_retry(max_retries=3)
    def _quick():
        return service.events().quickAdd(
            calendarId=calendar_id,
            text=text
        ).execute()

    res = _quick()
    return {
        "event_id": res.get("id"),
        "summary": res.get("summary", ""),
        "start": res.get("start", {}).get("dateTime") or res.get("start", {}).get("date"),
        "end": res.get("end", {}).get("dateTime") or res.get("end", {}).get("date"),
        "html_link": res.get("htmlLink", ""),
        "status": "created_via_quick_add"
    }


@handle_tool_errors
def calendar_update_event(
    event_id: str,
    updates: Dict[str, Any],
    calendar_id: str = "primary"
) -> Dict[str, Any]:
    """
    Modify fields of an existing calendar event (e.g., start time, title, attendee list).
    """
    service = get_calendar_service()
    updates = dict(updates)

    if "start_time" in updates:
        updates["start"] = {"dateTime": _normalize_iso_time(updates.pop("start_time"))}
    if "end_time" in updates:
        updates["end"] = {"dateTime": _normalize_iso_time(updates.pop("end_time"))}

    @exponential_backoff_retry(max_retries=3)
    def _patch():
        return service.events().patch(
            calendarId=calendar_id,
            eventId=event_id,
            body=updates
        ).execute()

    res = _patch()
    return {
        "event_id": event_id,
        "summary": res.get("summary", ""),
        "updated_fields": list(updates.keys()),
        "html_link": res.get("htmlLink", "")
    }


@handle_tool_errors
def calendar_delete_event(event_id: str, calendar_id: str = "primary") -> Dict[str, Any]:
    """
    Delete a scheduled event from Google Calendar.
    FLAGGED FOR HITL CONFIRMATION: Destructive action.
    """
    service = get_calendar_service()

    @exponential_backoff_retry(max_retries=3)
    def _delete():
        return service.events().delete(
            calendarId=calendar_id,
            eventId=event_id
        ).execute()

    _delete()
    return {
        "event_id": event_id,
        "calendar_id": calendar_id,
        "status": "deleted"
    }


@handle_tool_errors
def calendar_check_free_busy(
    time_min: str,
    time_max: str,
    calendars: Optional[List[str]] = None
) -> Dict[str, Any]:
    """
    Check availability and busy slots across designated calendars.
    """
    service = get_calendar_service()
    t_min = _normalize_iso_time(time_min)
    t_max = _normalize_iso_time(time_max)
    cals = calendars or ["primary"]

    body = {
        "timeMin": t_min,
        "timeMax": t_max,
        "items": [{"id": c} for c in cals]
    }

    @exponential_backoff_retry(max_retries=3)
    def _query():
        return service.freebusy().query(body=body).execute()

    res = _query()
    calendars_res = res.get("calendars", {})
    free_busy_summary = {}
    for c_id, data in calendars_res.items():
        busy_slots = data.get("busy", [])
        free_busy_summary[c_id] = {
            "busy_count": len(busy_slots),
            "busy_intervals": busy_slots,
            "is_free": len(busy_slots) == 0
        }

    return {
        "time_min": t_min,
        "time_max": t_max,
        "free_busy": free_busy_summary
    }
