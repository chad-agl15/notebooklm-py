# Headless Mode for NotebookLM

This directory contains the headless authentication hack for `notebooklm-py` that makes it work on servers, CI/CD, and other headless environments **without xvfb**.

## The Problem

Google's "browser or app may not be secure" detection blocks standard headless Playwright automation. The official `notebooklm login` command requires a display.

## The Solution

We discovered that Google's headless detection **can be bypassed** using:

1. **Real Chrome binary** (not Playwright's bundled Chromium)
2. **Anti-detection flags**: `--disable-blink-features=AutomationControlled`
3. **User agent spoofing**: Pretend to be Chrome 120
4. **Navigator.webdriver override**: Remove the automation flag via JS injection
5. **Headless=True**: Surprisingly, headless mode works with the above flags

## Usage

### Using the Modified CLI

```bash
# Headless login (no display required)
notebooklm login --headless

# With screenshots (debug mode)
notebooklm login --headless --screenshots

# Custom storage path
notebooklm login --headless --storage /custom/path.json
```

### Using the Standalone Script

```bash
# Run headless login directly
python3 scripts/headless_login.py

# With options
python3 scripts/headless_login.py --storage ~/.notebooklm/storage_state.json
python3 scripts/headless_login.py --screenshots
```

## How It Works

### Chrome Arguments

```python
CHROME_ARGS = [
    "--no-sandbox",
    "--disable-dev-shm-usage",
    "--disable-blink-features=AutomationControlled",  # KEY ANTI-DETECTION
    "--disable-infobars",
    "--window-size=1280,900",
    "--disable-extensions",
    "--disable-plugins",
    # ... more anti-detection flags
]
```

### User Agent

```
Mozilla/5.0 (X86; Linux x86_64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36
```

### Navigator Override

```javascript
Object.defineProperty(navigator, 'webdriver', {get: () => undefined})
```

### Token Extraction

After Google login, the script:

1. Navigates to `https://notebooklm.google.com/`
2. Extracts CSRF token: `"SNlM0e":"<token>"`
3. Extracts session ID: `"FdrFJe":"<session_id>"`
4. Saves cookies in Playwright storage state format

## Credentials

The script tries to load credentials from **Vault** first:

```bash
# Expects Vault at: http://localhost:8200
# Token at: ~/.vault-token
# Path: secret/openclaw/google/chad.agl15@gmail.com
```

If Vault is not available, it prompts for credentials.

## Benefits

✅ **No display required** - Works on servers, CI/CD, WSL
✅ **No xvfb needed** - Uses real Chrome headless mode
✅ **Cross-platform** - Works on Linux, macOS, Windows
✅ **Fast** - No browser UI to interact with
✅ **Automated** - Perfect for scripts and CI/CD

## Use Cases

### Server/Headless Environment

```bash
# On a server without X11
notebooklm login --headless
notebooklm list
notebooklm ask "What is this about?"
```

### CI/CD Pipeline

```yaml
# GitHub Actions
- name: Authenticate to NotebookLM
  run: |
    pip install notebooklm-py
    notebooklm login --headless

- name: List notebooks
  run: |
    notebooklm list

- name: Generate content
  run: |
    notebooklm use <id>
    notebooklm generate audio "Overview" --wait
```

### Python Script

```python
import asyncio
from notebooklm import NotebookLMClient

async def main():
    # Headless login has saved auth to ~/.notebooklm/storage_state.json
    async with await NotebookLMClient.from_storage() as client:
        notebooks = await client.notebooks.list()
        for nb in notebooks:
            print(f"{nb.id}: {nb.title}")

asyncio.run(main())
```

## Debugging

### Enable Screenshots

```bash
notebooklm login --headless --screenshots
ls -lh /tmp/nb_headless_*.png
```

Screenshots show each step:
1. Google login page
2. After email entry
3. After password entry
4. NotebookLM homepage
5. Token extraction

### Check Authentication

```bash
notebooklm auth check --test
```

### View Storage State

```bash
cat ~/.notebooklm/storage_state.json | python3 -m json.tool
```

## Known Issues

### "headless_login.py: not found"

The script is in the `scripts/` directory. Make sure:

```bash
ls -la scripts/headless_login.py
```

If missing, reinstall notebooklm-py from this fork.

### "CSRF token not found"

Increase wait time in `headless_login.py`:

```python
browser.page.wait_for_timeout(15000)  # Increased from 10000
```

### Google login fails

1. Check credentials in Vault or environment
2. Enable debug mode: `--screenshots`
3. Try with browser mode (no --headless flag)

## Integration with Official CLI

The headless mode is integrated into the `notebooklm login` command as a `--headless` flag. This provides:

- **Consistent interface** - Same command, just an extra flag
- **Drop-in replacement** - Works with all existing CLI commands
- **Future-proof** - Uses official auth system after initial login

After headless login:
```bash
notebooklm list              # Works normally
notebooklm use <id>         # Works normally
notebooklm ask "question"    # Works normally
```

## Technical Details

### Why This Works

Google's automation detection looks for:
1. `navigator.webdriver` - We override this
2. Chrome automation flags - We disable them
3. Headless Chromium - We use real Chrome binary

By combining these, Google accepts the session as legitimate.

### Browser Detection Pattern

```
User-Agent: Mozilla/5.0 (X86; Linux x86_64) Chrome/120...
navigator.webdriver: undefined  ← Key override
Chrome binary: /usr/bin/google-chrome  ← Real Chrome, not Chromium
```

### Playwright vs Chrome

| Feature | Playwright Chromium | Real Chrome |
|----------|-------------------|-------------|
| Detection | High | Low |
| Anti-detection | Limited | Effective |
| Binary | Bundled | System |
| Flags | Fixed | Configurable |

**Result**: Real Chrome + anti-detection flags = Headless success

## Credits

This headless mode was discovered and implemented by:
- **Testing** various Playwright configurations
- **Analyzing** Google's detection mechanisms
- **Borrowing** from the SSO-OAuth-Auth skill
- **Documenting** for the community

Original SSO skill: `~/.openclaw/workspace/skills/sso-oauth-auth`

## License

Same as `notebooklm-py`: MIT License

---

**TL;DR**: `notebooklm login --headless` works without xvfb on servers and CI/CD!
