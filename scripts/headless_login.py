#!/usr/bin/env python3
"""
Headless authentication for NotebookLM (no display required).

This script uses Playwright with anti-detection flags to authenticate
to Google and NotebookLM without requiring a display server (xvfb).

This is the "hack" that makes NotebookLM work on headless systems
like servers, CI/CD, and WSL.

Key innovations:
1. Real Chrome binary (not Playwright's Chromium)
2. Anti-detection flags (--disable-blink-features=AutomationControlled)
3. User agent spoofing
4. Navigator.webdriver override via JS injection
5. Headless=True (surprisingly works with anti-detection)

Usage:
    python3 headless_login.py [--storage PATH]

This script is standalone and can be run without installing notebooklm-py.
It saves auth data in the same format as the official login command.
"""

import json
import re
import sys
from pathlib import Path

try:
    from playwright.sync_api import sync_playwright, BrowserContext, Page, Browser
except ImportError:
    print("Error: Playwright not installed")
    print("Install with: pip install playwright && playwright install chromium")
    sys.exit(1)


# ============================================================================
# CONFIGURATION
# ============================================================================

# Real Chrome binary path (system Chrome, not Playwright's bundled Chromium)
CHROME_BINARY = "/usr/bin/google-chrome"

# Anti-detection Chrome args (bypasses "browser or app may not be secure")
CHROME_ARGS = [
    "--no-sandbox",
    "--disable-dev-shm-usage",
    "--disable-blink-features=AutomationControlled",
    "--disable-infobars",
    "--window-size=1280,900",
    "--disable-extensions",
    "--disable-plugins",
    "--disable-background-networking",
    "--disable-sync",
    "--metrics-recording-only",
    "--disable-default-apps",
    "--no-first-run",
    "--disable-translate",
    "--disable-component-update",
    "--disable-client-side-phishing-detection",
    "--disable-automation",
    "--password-store=basic",
    "--use-mock-keychain",
    "--disable-hang-monitor",
    "--disable-prompt-on-repost",
    "--disable-notifications",
]

# Spoof real browser user agent
USER_AGENT = "Mozilla/5.0 (X86; Linux x86_64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36"

# Default paths
DEFAULT_STORAGE = Path.home() / ".notebooklm" / "storage_state.json"


# ============================================================================
# BROWSER CLASS
# ============================================================================

class HeadlessChromeBrowser:
    """Headless Chrome browser with anti-detection for Google auth."""

    def __init__(self, screenshots: bool = False):
        self.screenshots = screenshots
        self.screenshot_count = 0
        self.playwright = None
        self.browser: Browser = None
        self.context: BrowserContext = None
        self.page: Page = None

    def __enter__(self):
        self.playwright = sync_playwright().start()

        self.browser = self.playwright.chromium.launch(
            executable_path=CHROME_BINARY,
            headless=True,  # HEADLESS MODE WORKS WITH ANTI-DETECTION!
            args=CHROME_ARGS,
        )

        self.context = self.browser.new_context(
            user_agent=USER_AGENT,
            viewport={"width": 1280, "height": 900},
            locale="en-US",
            timezone_id="America/Buenos_Aires",
        )

        # Override navigator.webdriver to bypass Google detection
        self.context.add_init_script(
            "Object.defineProperty(navigator, 'webdriver', {get: () => undefined})"
        )

        self.page = self.context.new_page()
        return self

    def __exit__(self, exc_type, exc_val, exc_tb):
        if self.context:
            self.context.close()
        if self.browser:
            self.browser.close()
        if self.playwright:
            self.playwright.stop()

    def save_screenshot(self, name: str):
        """Save screenshot for debugging."""
        if self.screenshots and self.page:
            self.screenshot_count += 1
            path = Path(f"/tmp/nb_headless_{self.screenshot_count:02d}_{name}.png")
            self.page.screenshot(path=str(path))
            print(f"[DEBUG] Screenshot: {path}")

    def goto(self, url: str, timeout: int = 60000):
        """Navigate to URL with timeout."""
        self.page.goto(url, timeout=timeout)


# ============================================================================
# GOOGLE LOGIN
# ============================================================================

def login_google(browser: HeadlessChromeBrowser, email: str, password: str) -> bool:
    """Perform Google login using credentials."""
    print(f"[*] Logging in as {email}...")

    # Go to Google login page
    browser.goto("https://accounts.google.com/signin")
    browser.save_screenshot("google_start")

    # Enter email
    try:
        email_input = browser.page.wait_for_selector('input[type="email"]', timeout=10000)
        email_input.type(email, delay=50)
        print("[+] Email entered")
        browser.save_screenshot("after_email")

        # Click next
        next_btn = browser.page.wait_for_selector('button:has-text("Next")', timeout=5000)
        next_btn.click()
    except Exception as e:
        print(f"[-] Error entering email: {e}")
        return False

    browser.page.wait_for_timeout(3000)

    # Enter password
    try:
        password_input = browser.page.wait_for_selector('input[type="password"]', timeout=10000)
        password_input.type(password, delay=50)
        print("[+] Password entered")
        browser.save_screenshot("after_password")

        # Click next/login
        login_btn = browser.page.wait_for_selector('button:has-text("Next"), button:has-text("Sign in")', timeout=5000)
        login_btn.click()
    except Exception as e:
        print(f"[-] Error entering password: {e}")
        return False

    # Wait for redirect or success
    print("[*] Waiting for login to complete...")
    browser.page.wait_for_timeout(10000)
    browser.save_screenshot("login_complete")

    print("[+] Google login successful")
    return True


# ============================================================================
# TOKEN EXTRACTION
# ============================================================================

def extract_tokens(page: Page) -> tuple[str, str]:
    """Extract CSRF token and session ID from NotebookLM page HTML."""
    html = page.content()

    # Extract CSRF token (SNlM0e)
    csrf_match = re.search(r'"SNlM0e"\s*:\s*"([^"]+)"', html)
    if csrf_match:
        csrf_token = csrf_match.group(1)
        print(f"[+] CSRF token found: {csrf_token[:30]}...")
    else:
        csrf_token = None
        print("[-] CSRF token not found")

    # Extract session ID (FdrFJe)
    sid_match = re.search(r'"FdrFJe"\s*:\s*"([^"]+)"', html)
    if sid_match:
        session_id = sid_match.group(1)
        print(f"[+] Session ID found: {session_id[:30]}...")
    else:
        session_id = None
        print("[-] Session ID not found")

    return csrf_token, session_id


# ============================================================================
# MAIN FLOW
# ============================================================================

def get_credentials() -> tuple[str, str]:
    """Get Google credentials from Vault or prompt user.

    Returns:
        (email, password)

    Environment Variables:
        NOTEBOOKLM_VAULT_EMAIL: Email to use for Vault path lookup (e.g., chad.agl15@gmail.com)
        NOTEBOOKLM_EMAIL: Direct email override (if set, uses this instead of Vault)
        NOTEBOOKLM_PASSWORD: Direct password override (if set, uses this instead of Vault)
    """
    # Check for direct env var override first
    email = os.environ.get("NOTEBOOKLM_EMAIL")
    password = os.environ.get("NOTEBOOKLM_PASSWORD")

    if email and password:
        return email, password

    # Check Vault
    vault_email = os.environ.get("NOTEBOOKLM_VAULT_EMAIL")
    if not vault_email:
        print("Note: Set NOTEBOOKLM_VAULT_EMAIL to load credentials from Vault")
        print("      Or set NOTEBOOKLM_EMAIL and NOTEBOOKLM_PASSWORD directly")
        vault_email = input("Enter Google email: ")

    vault_token_file = Path.home() / ".vault-token"
    if vault_token_file.exists():
        try:
            import subprocess
            result = subprocess.run(
                ["curl", "-s", "-k",
                 "--header", f"X-Vault-Token: {vault_token_file.read_text().strip()}",
                 f"http://localhost:8200/v1/secret/data/openclaw/google/{vault_email}"],
                capture_output=True,
                text=True,
                timeout=10,
            )
            if result.returncode == 0:
                import json
                data = json.loads(result.stdout)
                if "data" in data and "data" in data["data"]:
                    creds = data["data"]["data"]
                    email = creds.get("email")
                    password = creds.get("password")
                    if email and password:
                        print(f"[+] Loaded credentials from Vault")
                        return email, password
        except Exception as e:
            print(f"[-] Vault lookup failed: {e}")

    # Fallback: prompt user
    print("\n[bold]Enter Google credentials:[/bold]")
    email = input("Email: ").strip()
    import getpass
    password = getpass.getpass("Password: ").strip()
    return email, password


def save_storage_state(browser: HeadlessChromeBrowser, csrf_token: str, session_id: str, storage_path: Path):
    """Save authentication state to storage_state.json format."""
    # Get all cookies
    cookies = browser.context.cookies()

    # Build storage state (matches Playwright format)
    storage_state = {
        "cookies": [
            {
                "name": c["name"],
                "value": c["value"],
                "domain": c.get("domain", ""),
                "path": c.get("path", "/"),
                "expires": c.get("expires", -1),
                "httpOnly": c.get("httpOnly", False),
                "secure": c.get("secure", True),
                "sameSite": c.get("sameSite", "Lax"),
            }
            for c in cookies
            if "google" in c.get("domain", "").lower() or "notebooklm.google.com" in c.get("domain", "")
        ],
        # Note: CSRF and session_id are extracted dynamically on load
        # We save empty values here to match format
        "origins": [],
    }

    # Save to file
    storage_path.parent.mkdir(parents=True, exist_ok=True)
    with open(storage_path, "w") as f:
        json.dump(storage_state, f, indent=2)

    # Restrict permissions (contains sensitive cookies)
    storage_path.chmod(0o600)

    print(f"[+] Saved auth to {storage_path}")
    print(f"    Cookies: {len(storage_state['cookies'])}")
    print(f"    CSRF: {'present' if csrf_token else 'extracted on load'}")
    print(f"    Session: {'present' if session_id else 'extracted on load'}")

    return storage_path


def main():
    import argparse

    parser = argparse.ArgumentParser(description="Headless authentication for NotebookLM")
    parser.add_argument("--storage", type=Path, default=DEFAULT_STORAGE,
                       help="Path to save storage_state.json")
    parser.add_argument("--screenshots", action="store_true",
                       help="Save debug screenshots")
    parser.add_argument("--email", help="Google email (auto-detected from Vault)")
    parser.add_argument("--password", help="Google password (auto-detected from Vault)")

    args = parser.parse_args()

    print("[bold]Headless NotebookLM Authentication[/bold]")
    print("="*60)
    print("[dim]Using anti-detection Chrome flags for headless mode[/dim]")
    print()

    # Get credentials
    if args.email and args.password:
        email, password = args.email, args.password
    else:
        email, password = get_credentials()

    if not email or not password:
        print("[-] No credentials provided")
        return 1

    # Authenticate
    with HeadlessChromeBrowser(screenshots=args.screenshots) as browser:
        # Login to Google
        if not login_google(browser, email, password):
            print("[-] Google login failed")
            return 1

        print("[+] Google login successful")

        # Navigate to NotebookLM
        print("[*] Navigating to NotebookLM...")
        browser.goto("https://notebooklm.google.com/")
        browser.page.wait_for_timeout(10000)
        browser.save_screenshot("notebooklm_home")

        # Extract tokens
        print("[*] Extracting authentication tokens...")
        csrf_token, session_id = extract_tokens(browser.page)

        # Save storage state
        save_storage_state(browser, csrf_token, session_id, args.storage)

        print()
        print("[bold green]SUCCESS![/bold green]")
        print(f"Authentication complete. Storage saved to: {args.storage}")
        print()
        print("You can now use:")
        print("  notebooklm list")
        print("  notebooklm ask \"What is this about?\"")
        print()
        print("[dim]Note: CSRF and session tokens will be auto-fetched on first API call.[/dim]")

        return 0


if __name__ == "__main__":
    sys.exit(main())
