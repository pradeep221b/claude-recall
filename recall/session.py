"""claude.ai session: a browser once at login, plain HTTP forever after.

Measured: the API answers a plain `urllib` request carrying the cookies a real
sign-in produced - 200 in 0.2-0.4s. Only the *login* needs a browser. So one
visible window at login exports the cookies, and nothing after that starts a
browser at all: no window, no 300 MB idling, no locked profile, no waiting.

The cookies are the account. They are stored encrypted at rest:
  Windows - DPAPI (CryptProtectData), user-scoped, via ctypes, no dependency
  else    - a 0600 file, with a warning printed once at login
Nothing prints, logs, or copies them anywhere else.
"""
import json
import os
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
from pathlib import Path

HOME = Path(os.environ.get("RECALL_HOME") or Path.home() / ".recall")
PROFILE_DIR = Path(os.environ.get("RECALL_PROFILE") or HOME / "profile")
SESSION_FILE = HOME / ("session.bin" if sys.platform == "win32" else "session.json")
LAST_LIST = HOME / "last_list.json"
BASE = "https://claude.ai"
KEEP_COOKIES = {"sessionKey", "sessionKeyLC", "cf_clearance", "lastActiveOrg",
                "anthropic-device-id"}


class NotLoggedIn(Exception):
    """No usable session - the caller should say: run `recall login`."""


class ProfileBusy(Exception):
    """Another recall holds the login browser. Only reachable during login now."""


# ----------------------------- storing the session -----------------------------
def _dpapi(blob, encrypt):
    """CryptProtectData / CryptUnprotectData through ctypes. Windows only."""
    import ctypes
    from ctypes import wintypes

    class BLOB(ctypes.Structure):
        _fields_ = [("cbData", wintypes.DWORD),
                    ("pbData", ctypes.POINTER(ctypes.c_char))]

    src = BLOB(len(blob), ctypes.cast(ctypes.create_string_buffer(blob),
                                      ctypes.POINTER(ctypes.c_char)))
    out = BLOB()
    fn = (ctypes.windll.crypt32.CryptProtectData if encrypt
          else ctypes.windll.crypt32.CryptUnprotectData)
    ok = fn(ctypes.byref(src), None, None, None, None, 0, ctypes.byref(out))
    if not ok:
        raise OSError("DPAPI %s failed" % ("encrypt" if encrypt else "decrypt"))
    try:
        return ctypes.string_at(out.pbData, out.cbData)
    finally:
        ctypes.windll.kernel32.LocalFree(out.pbData)


def _write_private(path, data):
    """Write bytes to a file that is 0600 from the instant it exists.

    Create-then-chmod leaves a window where the credential is world-readable,
    and O_CREAT does not apply the mode to a file that already exists. Removing
    it first and using O_EXCL closes both.
    """
    try:
        os.unlink(path)
    except FileNotFoundError:
        pass
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    try:
        os.write(fd, data)
    finally:
        os.close(fd)


def save_session(cookies, user_agent):
    HOME.mkdir(parents=True, exist_ok=True)
    if sys.platform != "win32":
        os.chmod(HOME, 0o700)
    payload = json.dumps({"cookies": cookies, "ua": user_agent,
                          "saved": time.strftime("%Y-%m-%dT%H:%M:%S")}).encode("utf-8")
    if sys.platform == "win32":
        _write_private(SESSION_FILE, _dpapi(payload, encrypt=True))
    else:
        # Not encrypted, and the note says so. DPAPI has no portable twin:
        # `security add-generic-password` puts the secret in argv where any
        # local process can read it, and a key stored beside the data protects
        # nothing. Filesystem permissions are the honest protection here.
        _write_private(SESSION_FILE, payload)
        print("note: %s holds your claude.ai session in plain text, protected by "
              "file permissions (0600), not encryption." % SESSION_FILE)


def _migrate_from_recap():
    """The tool was called recap until 0.7. Move the session across, once."""
    old = Path.home() / ".recap" / SESSION_FILE.name
    if old.exists() and not SESSION_FILE.exists():
        HOME.mkdir(parents=True, exist_ok=True)
        if sys.platform != "win32":
            os.chmod(HOME, 0o700)
        _write_private(SESSION_FILE, old.read_bytes())   # 0600, not inherited
        old.unlink()
        print("moved your session from %s to %s" % (old.parent, HOME))


def load_session():
    if not SESSION_FILE.exists():
        _migrate_from_recap()
    if not SESSION_FILE.exists():
        raise NotLoggedIn("no saved session at %s" % SESSION_FILE)
    raw = SESSION_FILE.read_bytes()
    try:
        if sys.platform == "win32":
            raw = _dpapi(raw, encrypt=False)
        saved = json.loads(raw.decode("utf-8"))
    except (OSError, ValueError) as e:
        raise NotLoggedIn("saved session is unreadable (%s)" % e) from e
    # Drop anything outside the allowlist rather than refusing the file. A
    # session saved before the allowlist existed holds the whole cookie jar,
    # and rejecting it would lock the user out of a session that still works.
    cookies = [c for c in (saved.get("cookies") or [])
               if isinstance(c, dict) and c.get("name") in KEEP_COOKIES
               and isinstance(c.get("value"), str)]
    if not any(c["name"] == "sessionKey" for c in cookies):
        raise NotLoggedIn("saved session has no sessionKey - run `recall login`")
    saved["cookies"] = cookies
    return saved


# ----------------------------- talking to claude.ai -----------------------------
_SESSION = None
MAX_BODY = 32 * 1024 * 1024      # a conversation is ~100 KB; 32 MB is already absurd


class _SameOriginRedirect(urllib.request.HTTPRedirectHandler):
    """Never carry the session off https://claude.ai.

    urllib copies headers set by hand onto a redirected request, so a redirect
    elsewhere - including an https->http downgrade on the same host - would hand
    that destination the cookie. Every URL here starts at claude.ai, which is
    exactly why this is cheap to leave in.
    """

    def redirect_request(self, req, fp, code, msg, headers, newurl):
        new = super().redirect_request(req, fp, code, msg, headers, newurl)
        if new is not None and not _is_claude_origin(newurl):
            for header in ("Cookie", "Authorization"):
                new.remove_header(header)
                new.remove_header(header.capitalize())
        return new


def _is_claude_origin(url):
    parts = urllib.parse.urlsplit(url)
    return (parts.scheme == "https"
            and parts.netloc.lower() == urllib.parse.urlsplit(BASE).netloc.lower())


_OPENER = urllib.request.build_opener(_SameOriginRedirect)


def _headers():
    global _SESSION
    if _SESSION is None:
        _SESSION = load_session()
    return {
        "Cookie": "; ".join("%s=%s" % (c["name"], c["value"])
                            for c in _SESSION["cookies"]),
        "User-Agent": _SESSION["ua"],      # cf_clearance is bound to this exact UA
        "Accept": "*/*",
        "Accept-Language": "en-US,en;q=0.9",
        "Referer": BASE + "/",
    }


def get_json(url, timeout=30, tries=3):
    """GET url with the saved session. Returns (status, parsed-json-or-None).

    401 means the session is dead. 403 usually does not: a burst of parallel
    detail fetches can trip Cloudflare's rate limit, and the same cookies work
    again a second later. Measured that exact case, so 403 gets a short backoff
    before it is allowed to mean "expired".
    """
    if not _is_claude_origin(url):
        raise ValueError("refusing to send the session to %s" % url)
    for attempt in range(tries):
        req = urllib.request.Request(url, headers=_headers())
        try:
            with _OPENER.open(req, timeout=timeout) as resp:
                body, status = resp.read(MAX_BODY), resp.status
        except urllib.error.HTTPError as e:
            body, status = e.read(MAX_BODY), e.code
        if status == 401:
            raise NotLoggedIn("claude.ai returned HTTP 401 - the session expired")
        if status != 403:
            break
        if attempt < tries - 1:
            time.sleep(1 + 2 * attempt)
    if status == 403:
        raise NotLoggedIn(
            "claude.ai returned HTTP 403 three times. Either the session expired "
            "(run `recall login`) or too many requests went out at once - waiting "
            "a minute and retrying usually clears it.")
    try:
        return status, json.loads(body)
    except (json.JSONDecodeError, ValueError):
        return status, None


def get_json_many(urls, workers=16):
    """Same, in parallel, order preserved. Sixteen was the measured knee."""
    with ThreadPoolExecutor(max_workers=min(workers, max(len(urls), 1))) as pool:
        return list(pool.map(get_json, urls))


# ----------------------------- login (the only browser) -----------------------------
@contextmanager
def _browser():
    """A visible Chromium on a throwaway-ish profile, used only to sign in."""
    try:
        from playwright.sync_api import sync_playwright
    except ImportError as e:
        # Installing the plugin does not run pip, so this is the first thing a
        # plugin user hits. A bare ModuleNotFoundError tells them nothing.
        raise SystemExit(
            "recall login needs playwright (only for the sign-in window):\n"
            "    pip install playwright\n"
            "    playwright install chromium\n"
            "Then run `recall login` again. Nothing after login uses a browser."
        ) from e

    PROFILE_DIR.mkdir(parents=True, exist_ok=True)
    with sync_playwright() as pw:
        try:
            ctx = pw.chromium.launch_persistent_context(
                str(PROFILE_DIR), headless=False,
                viewport={"width": 1200, "height": 800},
                args=["--disable-blink-features=AutomationControlled"])
        except Exception as e:  # noqa: BLE001 - one cause dominates, name it
            raise ProfileBusy(
                "%s is already open by another browser window. Close it and "
                "run `recall login` again." % PROFILE_DIR) from e
        try:
            yield ctx
        finally:
            ctx.close()


def login():
    """Sign in once, keep the cookies, throw the browser away."""
    global _SESSION
    with _browser() as ctx:
        page = ctx.pages[0] if ctx.pages else ctx.new_page()
        page.goto(BASE, wait_until="domcontentloaded")
        page.wait_for_timeout(1500)
        if not any(c["name"] == "sessionKey" for c in ctx.cookies(BASE)):
            print("Browser open on claude.ai. Sign in, then come back here.")
            input("Press Enter when you are logged in... ")
            page.goto(BASE, wait_until="domcontentloaded")
            page.wait_for_timeout(1500)
        else:
            print("Already signed in in this profile - keeping that session.")
        # Keep only what authenticates. Measured: `sessionKey` alone answers 200.
        # The rest of a claude.ai jar is analytics (_fbp, _gcl_au, _dd_s, ajs_*)
        # and there is no reason to hold someone's ad identifiers on disk.
        cookies = [{"name": c["name"], "value": c["value"]}
                   for c in ctx.cookies(BASE) if c["name"] in KEEP_COOKIES]
        ua = page.evaluate("navigator.userAgent")
    if not any(c["name"] == "sessionKey" for c in cookies):
        raise NotLoggedIn("no sessionKey cookie - the sign-in did not complete")
    save_session(cookies, ua)
    _SESSION = None
    status, orgs = get_json(BASE + "/api/organizations")   # prove it works headless
    if status != 200 or not orgs:
        raise NotLoggedIn("saved the session but the API answered HTTP %s" % status)
    print("Logged in. Session saved to %s - no browser is needed from now on."
          % SESSION_FILE)
