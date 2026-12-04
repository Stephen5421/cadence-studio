import functools
import json
import logging
from typing import Any, Callable, Dict, Optional
from googleapiclient.errors import HttpError

logger = logging.getLogger("mcp_server.error_handler")


def _parse_google_http_error(e: HttpError) -> Dict[str, Any]:
    """Decode raw Google HttpError bytes into structured error metadata."""
    raw_bytes = getattr(e, "content", b"")
    if isinstance(raw_bytes, bytes):
        raw_text = raw_bytes.decode("utf-8", errors="replace")
    else:
        raw_text = str(raw_bytes or "")

    parsed: Dict[str, Any] = {}
    try:
        parsed = json.loads(raw_text) if raw_text else {}
    except Exception:
        parsed = {}

    err_obj = parsed.get("error") if isinstance(parsed, dict) else {}
    err_obj = err_obj if isinstance(err_obj, dict) else {}
    errors_list = err_obj.get("errors") if isinstance(err_obj.get("errors"), list) else []
    first = errors_list[0] if errors_list and isinstance(errors_list[0], dict) else {}

    reason = str(first.get("reason") or "")
    domain = str(first.get("domain") or "")
    google_message = str(err_obj.get("message") or first.get("message") or e.reason or "Google API error")

    return {
        "status_code": e.status_code,
        "reason": reason,
        "domain": domain,
        "google_message": google_message,
        "errors": errors_list,
    }


def format_success_response(data: Any) -> Dict[str, Any]:
    """Uniform envelope for successful tool executions."""
    return {
        "status": "success",
        "data": data,
        "error": None
    }


def format_error_response(code: str, message: str, details: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
    """Uniform envelope for failed tool executions."""
    return {
        "status": "error",
        "data": None,
        "error": {
            "code": code,
            "message": message,
            "details": details or {}
        }
    }


def handle_tool_errors(func: Callable) -> Callable:
    """Decorator to catch and map Google API and general runtime errors to standardized error format."""
    @functools.wraps(func)
    def wrapper(*args, **kwargs):
        try:
            result = func(*args, **kwargs)
            return format_success_response(result)
        except HttpError as e:
            if e.status_code and e.status_code >= 500:
                logger.error(f"Google API HttpError in {func.__name__}: {e.status_code} - {e.reason}", exc_info=True)
            else:
                logger.warning(f"Google API HttpError in {func.__name__}: {e.status_code} - {e.reason}")
            parsed = _parse_google_http_error(e)
            reason = parsed.get("reason", "")
            domain = parsed.get("domain", "")

            if reason == "youtubeSignupRequired" or (reason == "channelNotFound" and "youtube" in domain.lower()):
                return format_error_response(
                    code="YOUTUBE_CHANNEL_REQUIRED",
                    message=(
                        "Your Google account is authorized, but it does not have an active YouTube channel yet. "
                        "Visit https://www.youtube.com/create_channel while signed into the same Google account "
                        "to create/activate a channel, then retry."
                    ),
                    details={
                        **parsed,
                        "setup_url": "https://www.youtube.com/create_channel",
                    },
                )

            if reason == "commentsDisabled":
                return format_error_response(
                    code="YOUTUBE_COMMENTS_DISABLED",
                    message="Comments are disabled for this video by the creator.",
                    details=parsed,
                )

            if reason in ("insufficientPermissions", "forbidden"):
                return format_error_response(
                    code="GOOGLE_INSUFFICIENT_SCOPES",
                    message=(
                        f"Google API permission denied ({parsed.get('google_message')}). "
                        "Run 'python scripts/generate_token.py' to re-authorize all required scopes."
                    ),
                    details=parsed,
                )

            code = f"GOOGLE_API_{e.status_code}"
            msg = f"Google API Error ({e.status_code}): {parsed.get('google_message') or e.reason}"
            return format_error_response(
                code=code,
                message=msg,
                details=parsed,
            )
        except ValueError as e:
            logger.error(f"Validation error in {func.__name__}: {e}")
            return format_error_response(
                code="INVALID_ARGUMENT",
                message=str(e),
                details={}
            )
        except Exception as e:
            logger.error(f"Unexpected error in {func.__name__}: {e}", exc_info=True)
            err_name = type(e).__name__
            code = "AUTHENTICATION_ERROR" if err_name == "AuthenticationError" else "INTERNAL_ERROR"
            return format_error_response(
                code=code,
                message=str(e),
                details={"function": func.__name__}
            )
    return wrapper
