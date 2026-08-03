"""The three claude.ai endpoints this tool needs.

Unofficial - these are what the claude.ai frontend itself calls. They can
change without notice, which is why every response goes through verify.py
before anything is written as markdown.

No browser: plain HTTP with the saved session (see session.py).
"""
import re

from .session import BASE, NotLoggedIn, get_json, get_json_many

UUID_RE = re.compile(r"[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}")
PAGE_SIZE = 1000        # the endpoint answers this in one call (measured)
TREE = "?tree=True&rendering_mode=messages&render_all_tools=true"


def org_uuid():
    status, orgs = get_json(BASE + "/api/organizations")
    if status != 200 or not isinstance(orgs, list) or not orgs:
        raise NotLoggedIn("claude.ai returned HTTP %s for /api/organizations" % status)
    for org in orgs:
        if "chat" in (org.get("capabilities") or []):
            return org["uuid"]
    return orgs[0]["uuid"]


def list_conversations(org, limit=50):
    """Newest first. One call covers a normal account; pages if it does not."""
    out, seen_ids, offset = [], set(), 0
    while len(out) < limit:
        page = min(PAGE_SIZE, limit - len(out))
        status, items = get_json(
            "%s/api/organizations/%s/chat_conversations?limit=%d&offset=%d"
            % (BASE, org, page, offset))
        if status != 200 or not isinstance(items, list):
            raise RuntimeError("conversation list returned HTTP %s" % status)
        fresh = [it for it in items if it.get("uuid") not in seen_ids]
        if not fresh:                      # list exhausted, or offset ignored
            break
        seen_ids.update(it["uuid"] for it in fresh)
        out.extend(fresh)
        offset += len(items)
        if len(items) < page:
            break
    return out[:limit]


def _detail_url(org, uuid, suffix=TREE):
    return "%s/api/organizations/%s/chat_conversations/%s%s" % (BASE, org, uuid, suffix)


def get_conversation(org, uuid):
    """Full message tree. `render_all_tools` keeps thinking/tool blocks in.

    Returns None when the server confirms the conversation is empty. A chat you
    opened and never typed in is normal, and raising on it would abort a whole
    `--all` run over one blank conversation.
    """
    empty = False
    for suffix in (TREE, "?tree=True&rendering_mode=messages", ""):
        status, data = get_json(_detail_url(org, uuid, suffix))
        if status == 200 and isinstance(data, dict):
            if data.get("chat_messages"):
                return data
            empty = True
    if empty:
        return None
    raise RuntimeError("no messages returned for conversation %s" % uuid)


def get_conversations(org, uuids, workers=16, chunk=48):
    """Yield (uuid, conv), fetched in parallel, chunked so writes can keep up.

    Anything the fast path does not answer for falls back to the one-at-a-time
    path with its suffix retries.
    """
    for i in range(0, len(uuids), chunk):
        group = uuids[i:i + chunk]
        answers = get_json_many([_detail_url(org, u) for u in group], workers)
        for uuid, (status, data) in zip(group, answers):
            if status == 200 and data and data.get("chat_messages"):
                yield uuid, data
            else:
                yield uuid, get_conversation(org, uuid)
