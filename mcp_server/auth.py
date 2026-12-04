import os
import sys
import logging
from pathlib import Path
from typing import Optional
from dotenv import load_dotenv

# Ensure environment variables are loaded
load_dotenv()

# Google Auth imports
from google.oauth2.credentials import Credentials
from google.auth.transport.requests import Request
from googleapiclient.discovery import build, Resource

# Strictly configure logging to sys.stderr to avoid corrupting stdio JSON-RPC protocol
logger = logging.getLogger("mcp_server.auth")
if not logger.handlers:
    handler = logging.StreamHandler(sys.stderr)
    handler.setFormatter(logging.Formatter("[%(asctime)s] %(levelname)s [%(name)s]: %(message)s"))
    logger.addHandler(handler)
logger.setLevel(os.getenv("MCP_LOG_LEVEL", "INFO").upper())

# Unified OAuth 2.0 Scopes for all 4 Google Services + Google Drive
SCOPES = [
    # YouTube (Read/Write)
    "https://www.googleapis.com/auth/youtube.force-ssl",
    # Google Sheets (Read/Write)
    "https://www.googleapis.com/auth/spreadsheets",
    # Google Drive (Read-Only: Required to map spreadsheet titles to spreadsheet IDs)
    "https://www.googleapis.com/auth/drive.metadata.readonly",
    # Gmail (Modify & Send)
    "https://www.googleapis.com/auth/gmail.modify",
    "https://www.googleapis.com/auth/gmail.send",
    # Google Calendar (Read/Write)
    "https://www.googleapis.com/auth/calendar",
]

# Path Resolution
DEFAULT_SECRETS_DIR = Path(__file__).resolve().parent.parent / ".secrets"
CREDENTIALS_PATH = Path(os.getenv("GOOGLE_CREDENTIALS_PATH", DEFAULT_SECRETS_DIR / "credentials.json"))
TOKEN_PATH = Path(os.getenv("GOOGLE_TOKEN_PATH", DEFAULT_SECRETS_DIR / "token.json"))


class AuthenticationError(Exception):
    """Raised when Google credentials are missing or invalid in headless mode."""
    pass


def get_credentials(credentials_path: Optional[Path] = None, token_path: Optional[Path] = None) -> Credentials:
    """
    Retrieve and validate Google OAuth 2.0 credentials.
    In headless mode (inside MCP server), this will NEVER open a browser.
    If tokens are missing or invalid and cannot be refreshed, it raises AuthenticationError.
    """
    c_path = credentials_path or CREDENTIALS_PATH
    t_path = token_path or TOKEN_PATH

    creds: Optional[Credentials] = None

    if t_path.exists():
        try:
            creds = Credentials.from_authorized_user_file(str(t_path), SCOPES)
            logger.debug(f"Loaded credentials from {t_path}")
        except Exception as e:
            logger.warning(f"Could not load credentials from {t_path}: {e}")
            creds = None

    if creds and creds.valid:
        return creds

    if creds and creds.expired and creds.refresh_token:
        try:
            logger.info("Access token expired. Refreshing token via Google OAuth2...")
            creds.refresh(Request())
            # Save refreshed credentials
            with open(t_path, "w", encoding="utf-8") as token_file:
                token_file.write(creds.to_json())
            logger.info(f"Successfully refreshed and updated {t_path}")
            return creds
        except Exception as e:
            logger.error(f"Failed to refresh expired token: {e}")
            raise AuthenticationError(
                f"OAuth refresh token expired or revoked ({e}). "
                "Please run 'python scripts/generate_token.py' in your terminal to re-authenticate."
            )

    # If we reached here, credentials are missing or cannot be refreshed headlessly
    raise AuthenticationError(
        f"Valid OAuth credentials not found at '{t_path}'.\n"
        "Headless interactive authorization is prohibited in the MCP server process.\n"
        "Please run 'python scripts/generate_token.py' interactively in your terminal to generate token.json."
    )


def get_youtube_service(creds: Optional[Credentials] = None) -> Resource:
    """Build and return an authorized YouTube Data API v3 service."""
    credentials = creds or get_credentials()
    return build("youtube", "v3", credentials=credentials, cache_discovery=False)


def get_sheets_service(creds: Optional[Credentials] = None) -> Resource:
    """Build and return an authorized Google Sheets API v4 service."""
    credentials = creds or get_credentials()
    return build("sheets", "v4", credentials=credentials, cache_discovery=False)


def get_drive_service(creds: Optional[Credentials] = None) -> Resource:
    """Build and return an authorized Google Drive API v3 service (for spreadsheet title queries)."""
    credentials = creds or get_credentials()
    return build("drive", "v3", credentials=credentials, cache_discovery=False)


def get_gmail_service(creds: Optional[Credentials] = None) -> Resource:
    """Build and return an authorized Gmail API v1 service."""
    credentials = creds or get_credentials()
    return build("gmail", "v1", credentials=credentials, cache_discovery=False)


def get_calendar_service(creds: Optional[Credentials] = None) -> Resource:
    """Build and return an authorized Google Calendar API v3 service."""
    credentials = creds or get_credentials()
    return build("calendar", "v3", credentials=credentials, cache_discovery=False)
