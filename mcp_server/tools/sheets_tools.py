import re
from typing import Any, Dict, List, Optional
from mcp_server.auth import get_sheets_service, get_drive_service
from mcp_server.utils.error_handler import handle_tool_errors
from mcp_server.utils.rate_limiter import exponential_backoff_retry

MAX_READ_ROWS = 100


def _extract_spreadsheet_id(spreadsheet_id_or_url: str) -> str:
    """Extract canonical spreadsheetId from raw ID or Google Sheets URL."""
    val = (spreadsheet_id_or_url or "").strip()
    if not val:
        raise ValueError("spreadsheet_id must not be empty.")
    m = re.search(r"/spreadsheets/d/([a-zA-Z0-9-_]+)", val)
    return m.group(1) if m else val


def _normalize_2d_values(values: List[Any]) -> List[List[Any]]:
    """Accept 2D matrix directly, wrapping flat single-row lists automatically."""
    if not values:
        return []
    if all(not isinstance(row, list) for row in values):
        return [values]
    return values


def _normalize_a1_range(range_a1: str) -> str:
    """Ensure sheet names with spaces are safely single-quoted in A1 notation."""
    if "!" not in range_a1:
        return range_a1

    sheet_name, cell_range = range_a1.split("!", 1)
    sheet_name = sheet_name.strip()
    if not (sheet_name.startswith("'") and sheet_name.endswith("'")):
        if re.search(r"[\s\-+*/:,\\]", sheet_name):
            sheet_name = f"'{sheet_name}'"

    return f"{sheet_name}!{cell_range.strip()}"


@handle_tool_errors
def sheets_find_spreadsheets(name_query: str) -> Dict[str, Any]:
    """
    Search Google Drive for spreadsheets matching a title or keyword.
    Maps human-readable file titles to exact spreadsheetId strings.
    """
    drive_service = get_drive_service()
    clean_query = (name_query or "").strip().replace("'", "\\'")
    filters = [
        "mimeType='application/vnd.google-apps.spreadsheet'",
        "trashed=false",
    ]
    if clean_query:
        filters.insert(0, f"name contains '{clean_query}'")
    drive_q = " and ".join(filters)

    @exponential_backoff_retry(max_retries=3)
    def _search():
        return drive_service.files().list(
            q=drive_q,
            spaces="drive",
            fields="files(id, name, modifiedTime, webViewLink)",
            pageSize=10
        ).execute()

    res = _search()
    files = []
    for f in res.get("files", []):
        s_id = f.get("id")
        files.append({
            "spreadsheet_id": s_id,
            "title": f.get("name"),
            "modified_time": f.get("modifiedTime"),
            "web_view_link": f.get("webViewLink") or f"https://docs.google.com/spreadsheets/d/{s_id}/edit"
        })

    return {"files": files, "count": len(files)}


@handle_tool_errors
def sheets_create_spreadsheet(title: str, sheet_names: Optional[List[str]] = None) -> Dict[str, Any]:
    """
    Create a new Google Sheet workbook with optional initial worksheet tabs.
    """
    sheets_service = get_sheets_service()
    sheets_to_create = sheet_names or ["Sheet1"]

    body = {
        "properties": {"title": title},
        "sheets": [{"properties": {"title": s_name}} for s_name in sheets_to_create]
    }

    @exponential_backoff_retry(max_retries=3)
    def _create():
        return sheets_service.spreadsheets().create(
            body=body,
            fields="spreadsheetId,spreadsheetUrl,properties/title"
        ).execute()

    res = _create()
    s_id = res.get("spreadsheetId")
    url = res.get("spreadsheetUrl", f"https://docs.google.com/spreadsheets/d/{s_id}/edit")
    return {
        "spreadsheet_id": s_id,
        "title": res.get("properties", {}).get("title", title),
        "spreadsheet_url": url,
        "web_view_link": url
    }


@handle_tool_errors
def sheets_get_spreadsheet_metadata(spreadsheet_id: str) -> Dict[str, Any]:
    """
    Retrieve workbook metadata including title, URL, and all worksheet tabs.
    """
    clean_id = _extract_spreadsheet_id(spreadsheet_id)
    sheets_service = get_sheets_service()

    @exponential_backoff_retry(max_retries=3)
    def _get_meta():
        return sheets_service.spreadsheets().get(
            spreadsheetId=clean_id,
            fields="spreadsheetId,properties/title,spreadsheetUrl,sheets/properties"
        ).execute()

    res = _get_meta()
    sheets_info = []
    for s in res.get("sheets", []):
        props = s.get("properties", {})
        grid_props = props.get("gridProperties", {})
        sheets_info.append({
            "sheet_id": props.get("sheetId"),
            "title": props.get("title"),
            "index": props.get("index"),
            "row_count": grid_props.get("rowCount"),
            "column_count": grid_props.get("columnCount")
        })

    url = res.get("spreadsheetUrl", f"https://docs.google.com/spreadsheets/d/{clean_id}/edit")
    return {
        "spreadsheet_id": clean_id,
        "title": res.get("properties", {}).get("title", ""),
        "spreadsheet_url": url,
        "web_view_link": url,
        "worksheets": sheets_info,
        "worksheet_count": len(sheets_info)
    }


@handle_tool_errors
def sheets_add_worksheet(spreadsheet_id: str, title: str) -> Dict[str, Any]:
    """
    Append a new worksheet tab into an existing Google Spreadsheet.
    """
    clean_id = _extract_spreadsheet_id(spreadsheet_id)
    sheets_service = get_sheets_service()

    body = {
        "requests": [
            {
                "addSheet": {
                    "properties": {
                        "title": title
                    }
                }
            }
        ]
    }

    @exponential_backoff_retry(max_retries=3)
    def _add():
        return sheets_service.spreadsheets().batchUpdate(
            spreadsheetId=clean_id,
            body=body
        ).execute()

    res = _add()
    added_reply = res.get("replies", [{}])[0].get("addSheet", {}).get("properties", {})
    return {
        "spreadsheet_id": clean_id,
        "sheet_id": added_reply.get("sheetId"),
        "title": added_reply.get("title", title),
        "status": "worksheet_created"
    }


@handle_tool_errors
def sheets_read_range(spreadsheet_id: str, range_a1: str) -> Dict[str, Any]:
    """
    Read values from a specific cell range using A1 notation.
    Enforces a safety limit of 100 rows per read to protect context window.
    """
    clean_id = _extract_spreadsheet_id(spreadsheet_id)
    sheets_service = get_sheets_service()
    normalized_range = _normalize_a1_range(range_a1)

    @exponential_backoff_retry(max_retries=3)
    def _read():
        return sheets_service.spreadsheets().values().get(
            spreadsheetId=clean_id,
            range=normalized_range,
            valueRenderOption="FORMATTED_VALUE"
        ).execute()

    res = _read()
    values = res.get("values", [])
    total_rows = len(values)
    truncated = False

    if total_rows > MAX_READ_ROWS:
        values = values[:MAX_READ_ROWS]
        truncated = True

    return {
        "spreadsheet_id": clean_id,
        "range_a1": res.get("range", normalized_range),
        "values": values,
        "row_count": len(values),
        "total_available_rows": total_rows,
        "truncated": truncated,
        "web_view_link": f"https://docs.google.com/spreadsheets/d/{clean_id}/edit"
    }


@handle_tool_errors
def sheets_append_rows(spreadsheet_id: str, range_a1: str, rows: List[List[Any]]) -> Dict[str, Any]:
    """
    Append rows to an existing Google Sheet table.
    Enforces valueInputOption="USER_ENTERED" so formulas, numbers, and dates format properly.
    """
    clean_id = _extract_spreadsheet_id(spreadsheet_id)
    sheets_service = get_sheets_service()
    normalized_range = _normalize_a1_range(range_a1)
    safe_rows = _normalize_2d_values(rows)

    body = {"values": safe_rows}

    @exponential_backoff_retry(max_retries=3)
    def _append():
        return sheets_service.spreadsheets().values().append(
            spreadsheetId=clean_id,
            range=normalized_range,
            valueInputOption="USER_ENTERED",
            insertDataOption="INSERT_ROWS",
            body=body
        ).execute()

    res = _append()
    updates = res.get("updates", {})
    return {
        "spreadsheet_id": clean_id,
        "updated_range": updates.get("updatedRange", normalized_range),
        "updated_rows": updates.get("updatedRows", len(safe_rows)),
        "updated_cells": updates.get("updatedCells", 0),
        "web_view_link": f"https://docs.google.com/spreadsheets/d/{clean_id}/edit"
    }


@handle_tool_errors
def sheets_update_range(spreadsheet_id: str, range_a1: str, values: List[List[Any]]) -> Dict[str, Any]:
    """
    Overwrite specific cell values within an A1 range using USER_ENTERED formatting.
    """
    clean_id = _extract_spreadsheet_id(spreadsheet_id)
    sheets_service = get_sheets_service()
    normalized_range = _normalize_a1_range(range_a1)
    safe_values = _normalize_2d_values(values)

    body = {"values": safe_values}

    @exponential_backoff_retry(max_retries=3)
    def _update():
        return sheets_service.spreadsheets().values().update(
            spreadsheetId=clean_id,
            range=normalized_range,
            valueInputOption="USER_ENTERED",
            body=body
        ).execute()

    res = _update()
    return {
        "spreadsheet_id": clean_id,
        "updated_range": res.get("updatedRange", normalized_range),
        "updated_rows": res.get("updatedRows", len(safe_values)),
        "updated_cells": res.get("updatedCells", 0),
        "web_view_link": f"https://docs.google.com/spreadsheets/d/{clean_id}/edit"
    }


@handle_tool_errors
def sheets_clear_range(spreadsheet_id: str, range_a1: str) -> Dict[str, Any]:
    """
    Clear all contents and formatting from a cell range.
    FLAGGED FOR HITL CONFIRMATION: Destructive write operation.
    """
    clean_id = _extract_spreadsheet_id(spreadsheet_id)
    sheets_service = get_sheets_service()
    normalized_range = _normalize_a1_range(range_a1)

    @exponential_backoff_retry(max_retries=3)
    def _clear():
        return sheets_service.spreadsheets().values().clear(
            spreadsheetId=clean_id,
            range=normalized_range,
            body={}
        ).execute()

    res = _clear()
    return {
        "spreadsheet_id": clean_id,
        "cleared_range": res.get("clearedRange", normalized_range),
        "web_view_link": f"https://docs.google.com/spreadsheets/d/{clean_id}/edit"
    }
