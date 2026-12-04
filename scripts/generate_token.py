import os
import sys
from pathlib import Path
from dotenv import load_dotenv

load_dotenv()

# Add project root to sys.path so we can import mcp_server.auth
project_root = Path(__file__).resolve().parent.parent
if str(project_root) not in sys.path:
    sys.path.insert(0, str(project_root))

from google_auth_oauthlib.flow import InstalledAppFlow
from mcp_server.auth import SCOPES, CREDENTIALS_PATH, TOKEN_PATH


def generate_oauth_token():
    """
    Interactive CLI script to perform OAuth 2.0 consent flow.
    Enforces access_type='offline' and prompt='consent' to guarantee
    Google issues a long-lived refresh_token.
    """
    print("=" * 70)
    print("Google Unified MCP Server - Interactive OAuth 2.0 Token Generator")
    print("=" * 70)

    if not CREDENTIALS_PATH.exists():
        print(f"\n[ERROR] Credentials file not found at: {CREDENTIALS_PATH}")
        print("\nPlease follow these setup steps:")
        print("1. Go to Google Cloud Console (https://console.cloud.google.com)")
        print("2. Ensure the following 5 APIs are enabled in your project:")
        print("   - YouTube Data API v3")
        print("   - Google Sheets API")
        print("   - Google Drive API")
        print("   - Gmail API")
        print("   - Google Calendar API")
        print("3. In 'APIs & Services' > 'Credentials', create an 'OAuth 2.0 Client ID'")
        print("   Select Application Type: 'Desktop App'")
        print("4. Download the JSON credentials, rename to 'credentials.json', and save it to:")
        print(f"   {CREDENTIALS_PATH}")
        sys.exit(1)

    print(f"\n[INFO] Found client credentials at: {CREDENTIALS_PATH}")
    print("[INFO] Requesting authorization for scopes:")
    for scope in SCOPES:
        print(f"  • {scope}")

    print("\n[INFO] Launching browser for user authorization...")
    print("Note: If running in 'Testing' status on GCP, make sure your Google account")
    print("is listed under 'Test Users' on the OAuth Consent Screen.\n")

    try:
        flow = InstalledAppFlow.from_client_secrets_file(
            str(CREDENTIALS_PATH),
            scopes=SCOPES
        )

        # Critical Gotcha Mitigation:
        # access_type='offline' ensures refresh_token is returned.
        # prompt='consent' forces Google to return refresh_token even on re-auth.
        creds = flow.run_local_server(
            port=0,
            access_type="offline",
            prompt="consent"
        )

        # Ensure directory exists
        TOKEN_PATH.parent.mkdir(parents=True, exist_ok=True)

        with open(TOKEN_PATH, "w", encoding="utf-8") as token_file:
            token_file.write(creds.to_json())

        print("=" * 70)
        print(f"[SUCCESS] OAuth token successfully generated and saved to:")
        print(f"  {TOKEN_PATH}")
        print("=" * 70)
        print("You are all set! The Unified MCP Server can now authenticate headlessly.")
        return True

    except Exception as e:
        print(f"\n[ERROR] Authentication failed: {e}")
        return False


if __name__ == "__main__":
    generate_oauth_token()
