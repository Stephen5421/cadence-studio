import base64
import re
import html as html_lib

def _build_rich_html_email(subject: str, body: str) -> str:
    """Convert Markdown-style text/tables into a clean, styled HTML email."""
    lines = body.splitlines()
    html_parts = []
    in_table = False
    in_list = False

    def _inline(s: str) -> str:
        s = html_lib.escape(s)
        s = re.sub(r"\*\*(.+?)\*\*", r"<strong>\1</strong>", s)
        s = re.sub(r"\[([^\]]+)\]\((https?://[^\)]+)\)", r'<a href="\2" style="color:#1a73e8;text-decoration:none;font-weight:600;">\1</a>', s)
        return s

    for line in lines:
        stripped = line.strip()
        if stripped.startswith("|") and stripped.endswith("|"):
            cells = [c.strip() for c in stripped.strip("|").split("|")]
            if all(re.match(r"^-+$", c) for c in cells):
                continue
            if not in_table:
                if in_list:
                    html_parts.append("</ul>")
                    in_list = False
                html_parts.append('<table style="width:100%;border-collapse:collapse;margin:12px 0;font-size:13px;border:1px solid #e2e8f0;">')
                html_parts.append("<thead><tr style='background:#f1f5f9;'>" + "".join(f"<th style='padding:8px 10px;text-align:left;border-bottom:1px solid #cbd5e1;'>{_inline(c)}</th>" for c in cells) + "</tr></thead><tbody>")
                in_table = True
            else:
                html_parts.append("<tr>" + "".join(f"<td style='padding:8px 10px;border-bottom:1px solid #e2e8f0;'>{_inline(c)}</td>" for c in cells) + "</tr>")
            continue

        if in_table:
            html_parts.append("</tbody></table>")
            in_table = False

        if stripped.startswith("### "):
            html_parts.append(f"<h3 style='color:#0f172a;margin:16px 0 8px;'>{_inline(stripped[4:])}</h3>")
        elif stripped.startswith("## "):
            html_parts.append(f"<h2 style='color:#0f172a;margin:18px 0 8px;'>{_inline(stripped[3:])}</h2>")
        elif stripped.startswith(("- ", "• ", "* ")):
            if not in_list:
                html_parts.append("<ul style='margin:8px 0;padding-left:20px;'>")
                in_list = True
            html_parts.append(f"<li style='margin:4px 0;'>{_inline(stripped[2:])}</li>")
        else:
            if in_list:
                html_parts.append("</ul>")
                in_list = False
            if stripped:
                html_parts.append(f"<p style='margin:6px 0;line-height:1.6;'>{_inline(stripped)}</p>")

    if in_table:
        html_parts.append("</tbody></table>")
    if in_list:
        html_parts.append("</ul>")

    inner = "\n".join(html_parts)
    return f"""<!DOCTYPE html>
<html>
<body style="font-family:Inter,Segoe UI,Arial,sans-serif;background:#f8fafc;padding:24px;color:#1e293b;">
  <div style="max-width:640px;margin:0 auto;background:#ffffff;border-radius:16px;border:1px solid #e2e8f0;overflow:hidden;box-shadow:0 4px 16px rgba(15,23,42,0.06);">
    <div style="background:linear-gradient(135deg,#1a73e8,#0ea5e9);padding:20px 24px;color:#ffffff;">
      <div style="font-size:11px;text-transform:uppercase;letter-spacing:0.08em;opacity:0.85;">Google MCP Suite</div>
      <div style="font-size:11px;text-transform:uppercase;letter-spacing:0.08em;opacity:0.85;">Cadence Studio</div>
      <div style="font-size:18px;font-weight:700;margin-top:4px;">{html_lib.escape(subject)}</div>
    </div>
    <div style="padding:22px 24px;font-size:14px;">{inner}</div>
    <div style="padding:14px 24px;background:#f8fafc;border-top:1px solid #e2e8f0;font-size:11px;color:#64748b;">
      Sent via Personal Google MCP Assistant
      Sent via Cadence Studio (Agentic MCP Workstation)
    </div>
  </div>
</body>
</html>"""
from email.message import EmailMessage
from typing import Any, Dict, List, Optional
from mcp_server.auth import get_gmail_service
from mcp_server.utils.error_handler import handle_tool_errors
from mcp_server.utils.html_cleaner import clean_html, wrap_untrusted_content
from mcp_server.utils.rate_limiter import exponential_backoff_retry


def _parse_message_payload(payload: Dict[str, Any]) -> str:
    """Recursively traverse MIME parts to extract plain text or sanitized HTML body."""
    mime_type = payload.get("mimeType", "")
    body_data = payload.get("body", {}).get("data")

    if body_data:
        decoded = base64.urlsafe_b64decode(body_data.encode("ASCII")).decode("utf-8", errors="replace")
        if mime_type == "text/html":
            return clean_html(decoded)
        return decoded

    parts = payload.get("parts", [])
    text_parts = []
    html_parts = []

    for part in parts:
        p_mime = part.get("mimeType", "")
        p_body_data = part.get("body", {}).get("data")
        if p_body_data:
            decoded = base64.urlsafe_b64decode(p_body_data.encode("ASCII")).decode("utf-8", errors="replace")
            if p_mime == "text/plain":
                text_parts.append(decoded)
            elif p_mime == "text/html":
                html_parts.append(decoded)
        elif part.get("parts"):
            nested_text = _parse_message_payload(part)
            if nested_text:
                text_parts.append(nested_text)

    if text_parts:
        return "\n".join(text_parts).strip()
    if html_parts:
        return clean_html("\n".join(html_parts))

    return ""


@handle_tool_errors
def gmail_search_messages(query: str, max_results: int = 10) -> Dict[str, Any]:
    """
    Search Gmail messages using native Gmail query syntax (e.g., 'is:unread', 'from:boss@company.com').
    Returns message summaries with direct web links to open each in Gmail.
    """
    max_results = min(max(1, int(max_results)), 50)
    service = get_gmail_service()

    @exponential_backoff_retry(max_retries=3)
    def _search():
        return service.users().messages().list(
            userId="me",
            q=query,
            maxResults=max_results
        ).execute()

    res = _search()
    message_refs = res.get("messages", [])

    results = []
    for ref in message_refs:
        msg_id = ref.get("id")
        try:
            msg = service.users().messages().get(
                userId="me",
                id=msg_id,
                format="metadata",
                metadataHeaders=["From", "To", "Subject", "Date"]
            ).execute()

            headers = {h["name"].lower(): h["value"] for h in msg.get("payload", {}).get("headers", [])}
            results.append({
                "message_id": msg_id,
                "thread_id": msg.get("threadId"),
                "snippet": msg.get("snippet", ""),
                "from": headers.get("from", ""),
                "to": headers.get("to", ""),
                "subject": headers.get("subject", ""),
                "date": headers.get("date", ""),
                "web_link": f"https://mail.google.com/mail/u/0/#inbox/{msg_id}"
            })
        except Exception:
            continue

    return {"messages": results, "total_found": len(results)}


@handle_tool_errors
def gmail_read_message(message_id: str) -> Dict[str, Any]:
    """
    Fetch the full contents of a specific Gmail message.
    Strips raw HTML and safely wraps body text in XML protection tags against prompt injection.
    """
    service = get_gmail_service()

    @exponential_backoff_retry(max_retries=3)
    def _read():
        return service.users().messages().get(
            userId="me",
            id=message_id,
            format="full"
        ).execute()

    msg = _read()
    payload = msg.get("payload", {})
    headers = {h["name"].lower(): h["value"] for h in payload.get("headers", [])}

    raw_body = _parse_message_payload(payload)
    safe_body = wrap_untrusted_content(raw_body, tag="untrusted_email_body")

    return {
        "message_id": message_id,
        "thread_id": msg.get("threadId"),
        "from": headers.get("from", ""),
        "to": headers.get("to", ""),
        "subject": headers.get("subject", ""),
        "date": headers.get("date", ""),
        "snippet": msg.get("snippet", ""),
        "body_plain": safe_body,
        "web_link": f"https://mail.google.com/mail/u/0/#inbox/{message_id}"
    }


@handle_tool_errors
def gmail_get_thread(thread_id: str) -> Dict[str, Any]:
    """
    Retrieve all messages in an email conversation thread in chronological order.
    """
    service = get_gmail_service()

    @exponential_backoff_retry(max_retries=3)
    def _thread():
        return service.users().threads().get(
            userId="me",
            id=thread_id,
            format="full"
        ).execute()

    res = _thread()
    messages_out = []
    for msg in res.get("messages", []):
        m_id = msg.get("id")
        payload = msg.get("payload", {})
        headers = {h["name"].lower(): h["value"] for h in payload.get("headers", [])}
        body = _parse_message_payload(payload)
        messages_out.append({
            "message_id": m_id,
            "from": headers.get("from", ""),
            "date": headers.get("date", ""),
            "snippet": msg.get("snippet", ""),
            "body": wrap_untrusted_content(body[:800]),
            "web_link": f"https://mail.google.com/mail/u/0/#inbox/{m_id}"
        })

    return {
        "thread_id": thread_id,
        "message_count": len(messages_out),
        "messages": messages_out,
        "web_link": f"https://mail.google.com/mail/u/0/#inbox/{thread_id}"
    }


@handle_tool_errors
def gmail_create_draft(to: str, subject: str, body: str, cc: Optional[str] = None) -> Dict[str, Any]:
    """
    Construct an email draft in Gmail without sending it.
    """
    service = get_gmail_service()

    email_msg = EmailMessage()
    email_msg.set_content(body)
    email_msg.add_alternative(_build_rich_html_email(subject, body), subtype="html")
    email_msg["To"] = to
    email_msg["Subject"] = subject
    if cc:
        email_msg["Cc"] = cc

    raw = base64.urlsafe_b64encode(email_msg.as_bytes()).decode("ASCII")

    @exponential_backoff_retry(max_retries=3)
    def _create_draft():
        return service.users().drafts().create(
            userId="me",
            body={"message": {"raw": raw}}
        ).execute()

    res = _create_draft()
    msg_id = res.get("message", {}).get("id")
    return {
        "draft_id": res.get("id"),
        "message_id": msg_id,
        "status": "draft_created",
        "to": to,
        "subject": subject,
        "web_link": f"https://mail.google.com/mail/u/0/#drafts"
    }


@handle_tool_errors
def gmail_send_email(to: str, subject: str, body: str, cc: Optional[str] = None) -> Dict[str, Any]:
    """
    Send an email via Gmail immediately.
    FLAGGED FOR HITL CONFIRMATION: External communication write action.
    """
    service = get_gmail_service()

    email_msg = EmailMessage()
    email_msg.set_content(body)
    email_msg.add_alternative(_build_rich_html_email(subject, body), subtype="html")
    email_msg["To"] = to
    email_msg["Subject"] = subject
    if cc:
        email_msg["Cc"] = cc

    raw = base64.urlsafe_b64encode(email_msg.as_bytes()).decode("ASCII")

    @exponential_backoff_retry(max_retries=3)
    def _send():
        return service.users().messages().send(
            userId="me",
            body={"raw": raw}
        ).execute()

    res = _send()
    m_id = res.get("id")
    return {
        "message_id": m_id,
        "thread_id": res.get("threadId"),
        "status": "sent",
        "to": to,
        "subject": subject,
        "web_link": f"https://mail.google.com/mail/u/0/#sent/{m_id}"
    }


@handle_tool_errors
def gmail_reply_to_thread(thread_id: str, message_id: str, body: str) -> Dict[str, Any]:
    """
    Post a direct reply into an existing Gmail thread.
    Correctly includes In-Reply-To, References, and Re: subject headers.
    """
    service = get_gmail_service()

    orig_msg = service.users().messages().get(
        userId="me",
        id=message_id,
        format="metadata",
        metadataHeaders=["Subject", "Message-ID", "From", "To"]
    ).execute()

    headers = {h["name"].lower(): h["value"] for h in orig_msg.get("payload", {}).get("headers", [])}
    orig_msg_id = headers.get("message-id", "")
    orig_subject = headers.get("subject", "")
    reply_to_address = headers.get("from", "")

    subject = orig_subject if orig_subject.lower().startswith("re:") else f"Re: {orig_subject}"

    email_msg = EmailMessage()
    email_msg.set_content(body)
    email_msg.add_alternative(_build_rich_html_email(subject, body), subtype="html")
    email_msg["To"] = reply_to_address
    email_msg["Subject"] = subject
    if orig_msg_id:
        email_msg["In-Reply-To"] = orig_msg_id
        email_msg["References"] = orig_msg_id

    raw = base64.urlsafe_b64encode(email_msg.as_bytes()).decode("ASCII")

    @exponential_backoff_retry(max_retries=3)
    def _reply():
        return service.users().messages().send(
            userId="me",
            body={
                "raw": raw,
                "threadId": thread_id
            }
        ).execute()

    res = _reply()
    m_id = res.get("id")
    return {
        "message_id": m_id,
        "thread_id": thread_id,
        "status": "replied",
        "to": reply_to_address,
        "subject": subject,
        "web_link": f"https://mail.google.com/mail/u/0/#inbox/{thread_id}"
    }


@handle_tool_errors
def gmail_modify_labels(message_id: str, add_labels: Optional[List[str]] = None, remove_labels: Optional[List[str]] = None) -> Dict[str, Any]:
    """
    Update message labels (e.g., mark as read by removing 'UNREAD').
    """
    service = get_gmail_service()

    body = {
        "addLabelIds": add_labels or [],
        "removeLabelIds": remove_labels or []
    }

    @exponential_backoff_retry(max_retries=3)
    def _modify():
        return service.users().messages().modify(
            userId="me",
            id=message_id,
            body=body
        ).execute()

    res = _modify()
    return {
        "message_id": message_id,
        "current_labels": res.get("labelIds", []),
        "web_link": f"https://mail.google.com/mail/u/0/#inbox/{message_id}"
    }

