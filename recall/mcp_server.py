#!/usr/bin/env python3
"""recall MCP server - find a claude.ai conversation and pull only that one.

No browser: every call is plain HTTP with the session `recall login` saved, so
the server holds nothing open and starts nothing on your desktop.

Three tools:
    pick_chats(query, out_dir)         the picker dialog, then pull what was typed
    list_chats(query, limit, offset)   headings only, never content
    pull_chats(chats, out_dir)         markdown for the ones you picked

Nothing is downloaded up front. Titles live in this process's memory for a
minute at a time; transcripts are fetched only for the numbers you name. An
account with 1,000 chats costs one list call and three detail calls, not 1,000.

Transport is newline-delimited JSON-RPC on stdin/stdout - the MCP stdio
contract. ponytail: no SDK. The official one is async, playwright's sync API
refuses to run inside an event loop, and the whole protocol surface a
tool-only server needs is four methods. A dependency here would cost a thread
bridge, not save code.

stdout is protocol only. Anything human goes to stderr.
"""
import atexit
import json
import os
import sys
import time
from pathlib import Path

from . import __version__, api, render, select, verify
from . import html as htmlpage
from .session import NotLoggedIn, ProfileBusy

PROTOCOL = "2025-06-18"
CACHE_TTL = 60          # seconds a title list stays fresh
LIST_LIMIT = 1000       # the endpoint answers this in one call (measured 0.94s)
PICK_ROWS = 10          # rows in one picker dialog; past that, you search
MAX_PULL = 25           # conversations one call may write
MAX_LIST = 100          # headings one call may put into the model's context


def project_root():
    """Where conversations are allowed to land: the user's project."""
    return Path(os.environ.get("CLAUDE_PROJECT_DIR") or Path.cwd()).resolve()


def _resolve_out(out_dir):
    """Confine writes to the project. Returns (path, error-string-or-None).

    `out_dir` is chosen by the model, and the model may have just read a
    conversation containing text aimed at it. The default is checked the same
    way as an explicit path: `.claude/recall` in a hostile project could be a
    symlink, and resolving is the only way to notice.
    """
    root = project_root()
    raw = str(out_dir) if out_dir else os.path.join(".claude", "recall")
    if raw.startswith("\\\\") or raw.startswith("//"):
        return None, "Refused: %r is a network path. Conversations stay on this machine." % raw
    try:
        target = Path(raw).resolve() if Path(raw).is_absolute() else (root / raw).resolve()
    except OSError as e:
        return None, "Refused: cannot resolve %r (%s)" % (raw, e)
    if target != root and root not in target.parents:
        return None, ("Refused: %s resolves outside the project directory (%s) - "
                      "check for a symlink. Pass a path inside the project, or run "
                      "the `recall` CLI yourself to write elsewhere." % (target, root))
    return target, None

CLIENT_ELICITS = False  # set from the client's initialize capabilities
_req_id = 1000


def log(msg):
    print("[recall-mcp] %s" % msg, file=sys.stderr, flush=True)


# ----------------------------- cached account state -----------------------------
class Backend:
    """Org id and conversation titles, cached in RAM. No browser, ever.

    Calls are plain HTTP with the session saved by `recall login`, so there is
    nothing to keep warm, nothing holding a profile, and nothing to shut down.
    """

    def __init__(self):
        self.org = None
        self.cache = (0.0, [])
        # The exact list the last set of row numbers was counted against.
        # Numbers are positions in a newest-first list, so one new conversation
        # on claude.ai shifts every one of them. pull_chats must resolve against
        # what the user was shown, not against a list refreshed since.
        self.numbered = []

    def org_uuid(self):
        if self.org is None:
            self.org = api.org_uuid()
        return self.org

    def titles(self, refresh=False):
        """Newest-first list of every conversation heading. Cached in RAM."""
        if not refresh and self.cache[1] and time.time() - self.cache[0] < CACHE_TTL:
            return self.cache[1]
        items = api.list_conversations(self.org_uuid(), LIST_LIMIT)
        if len(items) == LIST_LIMIT:       # more than one call's worth
            items = api.list_conversations(self.org_uuid(), LIST_LIMIT * 10)
        self.cache = (time.time(), items)
        log("cached %d titles" % len(items))
        return items

    def close(self):
        pass                                # nothing to release any more


BACKEND = Backend()
atexit.register(BACKEND.close)


# ----------------------------- tools -----------------------------
def _dates(on=None, since=None, until=None):
    """-> (since, until, error-string-or-None)."""
    for flag, text in (("on", on), ("since", since), ("until", until)):
        if text and select.parse_date(text) is None:
            return None, None, ("Cannot read %s=%r. Use YYYY-MM-DD (the model should "
                                "resolve 'Monday' to a date first), 'today' or "
                                "'yesterday'." % (flag, text))
    if on:
        day = select.parse_date(on)
        return day, day, None
    return select.parse_date(since), select.parse_date(until), None


def tool_list_chats(query=None, project=None, on=None, since=None, until=None,
                    limit=20, offset=0):
    start, end, error = _dates(on, since, until)
    if error:
        return error
    # An uncapped limit quietly moves a whole account of titles into the
    # context window; the picker's design is ten rows and a filter.
    limit = max(1, min(int(limit or 20), MAX_LIST))
    offset = max(0, int(offset or 0))
    items = BACKEND.numbered = BACKEND.titles()
    rows = select.rows(items, query, project, start, end)
    window = rows[offset: offset + limit]
    if not window:
        return "Nothing %s (%d conversations total)." % (
            select.describe(query, project, start, end), len(items))
    lines = ["%4d  %s" % (n, select.label(it, 80)) for n, it in window]
    head = ("%d of %d %s, %d total. Numbers are stable - pass them to pull_chats."
            % (len(window), len(rows), select.describe(query, project, start, end),
               len(items)))
    return head + "\n" + "\n".join(lines)


def ask(message, schema):
    """Server -> client elicitation. Blocks until the client answers the dialog.

    Requests that arrive while the dialog is open are answered inline, so a
    client that keeps talking mid-dialog does not deadlock the session.
    """
    global _req_id
    _req_id += 1
    rid = _req_id
    send({"jsonrpc": "2.0", "id": rid, "method": "elicitation/create",
          "params": {"mode": "form", "message": message, "requestedSchema": schema}})
    for line in sys.stdin:
        line = line.strip()
        if not line:
            continue
        try:
            msg = json.loads(line)
        except json.JSONDecodeError:
            continue
        if msg.get("id") == rid and ("result" in msg or "error" in msg):
            return msg.get("result") or {"action": "cancel"}
        reply = handle(msg)
        if reply is not None:
            send(reply)
    return {"action": "cancel"}


def _listing(rows):
    return "\n".join("%4d  %s" % (n, select.label(it)) for n, it in rows)


def _picker_schema():
    """One field, not one per chat.

    A checkbox per conversation means the client's form has a dozen fields, and
    getting past them costs a keypress each. The list goes in the dialog message
    instead and the user types what they want: one field, one Enter.
    """
    return {"type": "object", "properties": {
        "numbers": {"type": "string",
                    "description": "Numbers to pull, space separated - e.g. 5 23"}}}


def _parse_numbers(text, valid):
    """'5, 23' -> [5, 23]. Returns (numbers, error)."""
    picked, bad = [], []
    for part in (text or "").replace(",", " ").split():
        if part.isdigit() and int(part) in valid:
            picked.append(int(part))
        else:
            bad.append(part)
    if bad:
        return [], "Not on the list: %s" % " ".join(bad)
    return picked, None


def tool_pick_chats(query=None, project=None, on=None, since=None, until=None,
                    out_dir=None):
    """Show the picker dialog, then pull whatever was typed into it."""
    start, end, error = _dates(on, since, until)
    if error:
        return error
    where = select.describe(query, project, start, end)
    # Pin the list too: the dialog shows row numbers, and the user may cancel it
    # and then ask for "number 3 from that list" in the next turn.
    items = BACKEND.numbered = BACKEND.titles()
    all_rows = select.rows(items, query, project, start, end)
    rows, total = all_rows[:PICK_ROWS], len(all_rows)
    if not rows:
        return ("Nothing %s. Try another term or day, or call pick_chats with no "
                "filter to see the newest." % where)
    note = ("" if total <= PICK_ROWS else
            "  (%d match, showing the newest %d - narrow the search for the rest)"
            % (total, PICK_ROWS))

    if not CLIENT_ELICITS:
        return ("This client cannot show a picker dialog. Ask the user which of "
                "these they want, then call pull_chats with the numbers:\n"
                + _listing(rows))

    answer = ask("Which conversations should I pull? (%s)%s\n\n%s\n"
                 % (where, note, _listing(rows)), _picker_schema())  # noqa: E501
    if answer.get("action") != "accept":
        return "Picker %s - nothing pulled." % (answer.get("action") or "cancelled")
    typed = (answer.get("content") or {}).get("numbers", "")
    picked, error = _parse_numbers(typed, {n for n, _ in rows})
    if error:
        return "%s. Nothing pulled - the picker showed:\n%s" % (error, _listing(rows))
    if not picked:
        return "Nothing typed - nothing pulled."
    # Hand over uuids, not numbers. The dialog blocks on a human, and while it
    # is open `ask()` still answers other requests - so by the time this line
    # runs the title list may have moved under the numbers the user just read.
    by_number = {n: it["uuid"] for n, it in rows}
    return tool_pull_chats([by_number[n] for n in sorted(picked)], out_dir)


def tool_pull_chats(chats, out_dir=None):
    if not chats:
        return "Nothing to pull - pass numbers from list_chats, or chat ids/URLs."
    if len(chats) > MAX_PULL:
        return ("Refused: %d conversations in one call, the limit is %d. This tool "
                "fetches what the user picked; mirroring an account is what "
                "`recall pull --all` is for." % (len(chats), MAX_PULL))
    out, error = _resolve_out(out_dir)
    if error:
        return error
    items = BACKEND.numbered or BACKEND.titles()
    uuids = []
    for c in chats:
        if isinstance(c, int) or (isinstance(c, str) and c.strip().isdigit()):
            n = int(c)
            if not 1 <= n <= len(items):
                return "Number %d is outside 1-%d. Run list_chats again." % (n, len(items))
            uuids.append(items[n - 1]["uuid"])
        else:
            found = api.UUID_RE.search(str(c))
            if not found:
                return "Cannot read %r - expected a list_chats number, chat id or URL." % c
            uuids.append(found.group(0))

    out.mkdir(parents=True, exist_ok=True)
    org = BACKEND.org_uuid()
    started, lines, pages = time.time(), [], []
    empty = 0
    for uuid, conv in api.get_conversations(org, uuids):
        if conv is None:      # a chat with no messages, not an error
            empty += 1
            continue
        stem = render.unique_stem(out, conv)
        (out / (stem + ".raw.json")).write_text(
            json.dumps(conv, ensure_ascii=False), encoding="utf-8")
        chat_md, tools_md = render.to_markdown(conv)
        stats = verify.check(conv, chat_md, tools_md)   # raises before writing md
        (out / (stem + ".md")).write_text(chat_md, encoding="utf-8")
        (out / (stem + ".tools.md")).write_text(tools_md, encoding="utf-8")
        (out / (stem + ".html")).write_text(htmlpage.to_html(conv), encoding="utf-8")
        lines.append("%s  (%d messages, %d blocks verified)"
                     % ((out / (stem + ".md")).as_posix(),
                        len(conv.get("chat_messages") or []), stats["blocks"]))
        pages.append((out / (stem + ".html")).resolve().as_uri())
    return ("Pulled %d in %.1fs. Read the .md when you need the content:\n%s\n\n"
            "To read it yourself, open:\n%s"
            % (len(lines), time.time() - started, "\n".join(lines), "\n".join(pages)))


TOOLS = [
    {
        "name": "pick_chats",
        "description": (
            "Open the picker dialog so the user chooses conversations themselves, "
            "then pull the ones they type. Shows the 10 most recent by default; the "
            "filters narrow which 10. This is the right tool when the user says "
            "/recall or asks for an old conversation without naming which one - do "
            "not call list_chats first, the picker already shows the list. Resolve "
            "vague dates yourself before calling: 'Monday' or 'last Tuesday' must "
            "become a YYYY-MM-DD value."),
        "inputSchema": {
            "type": "object",
            "properties": {
                "query": {"type": "string",
                          "description": "word from the title, e.g. 'rag' or 'docker'"},
                "project": {"type": "string",
                            "description": "claude.ai project name, or part of one"},
                "on": {"type": "string",
                       "description": "a single day, YYYY-MM-DD (or today/yesterday)"},
                "since": {"type": "string", "description": "from this day, YYYY-MM-DD"},
                "until": {"type": "string", "description": "up to this day, YYYY-MM-DD"},
                "out_dir": {"type": "string",
                            "description": "where to write (default .claude/recall)"},
            },
        },
        "handler": tool_pick_chats,
    },
    {
        "name": "list_chats",
        "description": (
            "List claude.ai conversation headings (date, project, title), newest "
            "first. Returns titles only - no message content, cheap in tokens. "
            "Filter by title text, project, or day. The numbers it returns are "
            "stable positions to hand to pull_chats. Resolve vague dates yourself: "
            "'Monday' must become a YYYY-MM-DD value before calling."),
        "inputSchema": {
            "type": "object",
            "properties": {
                "query": {"type": "string", "description": "filter on title text"},
                "project": {"type": "string", "description": "filter on project name"},
                "on": {"type": "string",
                       "description": "a single day, YYYY-MM-DD (or today/yesterday)"},
                "since": {"type": "string", "description": "from this day, YYYY-MM-DD"},
                "until": {"type": "string", "description": "up to this day, YYYY-MM-DD"},
                "limit": {"type": "integer", "description": "rows to return (default 20)"},
                "offset": {"type": "integer", "description": "skip this many matches"},
            },
        },
        "handler": tool_list_chats,
    },
    {
        "name": "pull_chats",
        "description": (
            "Fetch the chosen claude.ai conversations and write each as markdown "
            "(.md = conversation, .tools.md = thinking/tool calls, .raw.json = "
            "source, .html = a readable page the user can open). Returns file "
            "paths, not content - read a file only if you need it. Accepts "
            "numbers from list_chats, chat ids, or chat URLs."),
        "inputSchema": {
            "type": "object",
            "properties": {
                "chats": {
                    "type": "array",
                    "items": {"type": ["string", "integer"]},
                    "description": "list_chats numbers, chat ids, or claude.ai URLs",
                },
                "out_dir": {"type": "string",
                            "description": "where to write (default .claude/recall)"},
            },
            "required": ["chats"],
        },
        "handler": tool_pull_chats,
    },
]


# ----------------------------- JSON-RPC -----------------------------
def call_tool(name, arguments):
    for tool in TOOLS:
        if tool["name"] == name:
            return tool["handler"](**(arguments or {}))
    raise ValueError("unknown tool: %s" % name)


def send(msg):
    sys.stdout.write(json.dumps(msg) + "\n")
    sys.stdout.flush()


def handle(msg):
    """-> response dict, or None for notifications."""
    global CLIENT_ELICITS
    method, mid = msg.get("method"), msg.get("id")
    if method == "initialize":
        params = msg.get("params") or {}
        CLIENT_ELICITS = "elicitation" in (params.get("capabilities") or {})
        log("elicitation dialogs: %s" % ("yes" if CLIENT_ELICITS else "no, text fallback"))
        result = {
            "protocolVersion": params.get("protocolVersion", PROTOCOL),
            "capabilities": {"tools": {}},
            "serverInfo": {"name": "recall", "version": __version__},
        }
    elif method == "tools/list":
        result = {"tools": [{k: v for k, v in t.items() if k != "handler"}
                            for t in TOOLS]}
    elif method == "tools/call":
        params = msg.get("params") or {}
        try:
            text = call_tool(params.get("name"), params.get("arguments"))
            result = {"content": [{"type": "text", "text": text}]}
        except NotLoggedIn as e:
            result = {"content": [{"type": "text", "text":
                      "Not signed in to claude.ai (%s). Run `recall login` in a "
                      "terminal once - the plugin puts that command on PATH. "
                      "Signing in is the user's job; do not try to do it here."
                      % e}], "isError": True}
        except ProfileBusy as e:
            result = {"content": [{"type": "text", "text": str(e)}], "isError": True}
        except verify.VerifyError as e:
            result = {"content": [{"type": "text", "text":
                      "VERIFY FAILED: %s - raw.json kept, no markdown written." % e}],
                      "isError": True}
        except Exception as e:  # noqa: BLE001 - a tool error is data, not a crash
            log("tool error: %r" % e)
            result = {"content": [{"type": "text", "text": "%s: %s"
                                   % (type(e).__name__, e)}], "isError": True}
    elif mid is None:
        return None                                   # notification, nothing to say
    else:
        return {"jsonrpc": "2.0", "id": mid,
                "error": {"code": -32601, "message": "method not found: %s" % method}}
    return None if mid is None else {"jsonrpc": "2.0", "id": mid, "result": result}


def main():
    for line in sys.stdin:
        line = line.strip()
        if not line:
            continue
        try:
            msg = json.loads(line)
        except json.JSONDecodeError:
            continue
        response = handle(msg)
        if response is not None:
            send(response)
    BACKEND.close()


if __name__ == "__main__":
    main()
