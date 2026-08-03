"""Conversation JSON -> two markdown files.

  chat.md   what you said and what Claude said, nothing else
  tools.md  thinking blocks, tool calls, tool results, attachments

`parts()` is the single place that decides where a block goes. verify.py walks
the same function against the finished files, so anything parts() extracts is
provably in the output - and any block type nobody has seen before still gets
dumped verbatim into tools.md instead of vanishing.
"""
import json
import re
from datetime import datetime


def dump(obj):
    return obj if isinstance(obj, str) else json.dumps(obj, indent=2, ensure_ascii=False)


def clean_iso(s):
    """'2026-07-28T21:18:45.123456Z' (UTC) -> local '2026-07-28 17:18:45'."""
    if not s:
        return ""
    try:
        dt = datetime.fromisoformat(str(s).replace("Z", "+00:00"))
        if dt.tzinfo:
            dt = dt.astimezone().replace(tzinfo=None)
        return dt.isoformat(sep=" ", timespec="seconds")
    except ValueError:
        return str(s)[:19]


def safe_name(title):
    """A conversation title reduced to something safe to use as a filename."""
    name = re.sub(r'[<>:"/\\|?*\x00-\x1f]', "", title or "")
    name = re.sub(r"\s+", " ", name).strip(" .")
    if not name or set(name) <= {"."}:          # "..", "." and friends
        return "untitled"
    # Windows refuses these with any extension, and a failed write halfway
    # through a --all run is a worse surprise than a slightly renamed file.
    if name.split(".")[0].upper() in {
            "CON", "PRN", "AUX", "NUL", "CLOCK$",
            *("COM%d" % i for i in range(1, 10)),
            *("LPT%d" % i for i in range(1, 10))}:
        name = "_" + name
    return name[:70] or "untitled"


def parts(msg):
    """One message -> [(dest, label, payload)]. dest is "chat" or "tools"."""
    out = []
    for b in msg.get("content") or []:
        if not isinstance(b, dict):
            out.append(("tools", "raw", dump(b)))
            continue
        kind = b.get("type")
        if kind == "text":
            text = (b.get("text") or "").strip()
            if text:
                out.append(("chat", "text", text))
        elif kind == "thinking":
            body = (b.get("thinking") or b.get("text") or "").strip()
            if body:
                out.append(("tools", "thinking", body))
        elif kind == "tool_use":
            out.append(("tools", "tool_use: %s" % (b.get("name") or "?"),
                        dump(b.get("input"))))
        elif kind == "tool_result":
            out.append(("tools", "tool_result: %s" % (b.get("name") or "?"),
                        dump(b.get("content"))))
        else:
            out.append(("tools", kind or "unknown", dump(b)))
    if not any(d == "chat" for d, _, _ in out):
        plain = (msg.get("text") or "").strip()
        if plain:
            out.insert(0, ("chat", "text", plain))
    for f in (msg.get("files") or []) + (msg.get("attachments") or []):
        out.append(("tools", "attachment", dump(f)))
    return out


def _front(conv, title, note, count):
    return [
        "---",
        'title: "%s"' % title.replace('"', "'"),
        "provider: claude",
        "conv_id: claude:%s" % (conv.get("uuid") or ""),
        "created: %s" % clean_iso(conv.get("created_at")),
        "updated: %s" % clean_iso(conv.get("updated_at")),
        "messages: %d" % count,
        "url: https://claude.ai/chat/%s" % (conv.get("uuid") or ""),
        "note: %s" % note,
        "tags: [ai-chat, claude]",
        "---",
        "",
    ]


def to_markdown(conv):
    """-> (chat_md, tools_md)"""
    title = (conv.get("name") or "untitled").strip()
    msgs = conv.get("chat_messages") or []
    chat = _front(conv, title, "conversation text only - tool calls and "
                  "thinking live in the .tools.md file", len(msgs))
    chat += ["# %s" % title, ""]
    tools = _front(conv, title + " - tools & thinking",
                   "machine detail stripped out of the .md file", len(msgs))
    tools += ["# %s - tools & thinking" % title, "",
              "Anchored to the turn each block came from.", ""]

    for turn, msg in enumerate(msgs, 1):
        who = "You" if msg.get("sender") == "human" else "Claude"
        when = clean_iso(msg.get("created_at"))
        said = [p for p in parts(msg) if p[0] == "chat"]
        extra = [p for p in parts(msg) if p[0] == "tools"]
        if said:
            chat += ["## %s" % who, "*%s*" % when, "",
                     "\n\n".join(p[2] for p in said), ""]
        if extra:
            tools += ["## Turn %d - %s" % (turn, who), "*%s*" % when, ""]
            for _, label, payload in extra:
                body = payload if label == "thinking" else "```json\n%s\n```" % payload
                tools += ["### %s" % label, "", body, ""]
    return "\n".join(chat), "\n".join(tools)


_DAY = re.compile(r"^\d{4}-\d{2}-\d{2}$")


def filename(conv):
    """Stem for the output files. Never trusts upstream metadata for the path.

    `created_at` comes from the server, and clean_iso returns a malformed value
    verbatim. A value containing `/` or `..` would walk the write out of the
    output directory, so the day is used only when it is exactly YYYY-MM-DD.
    """
    day = (clean_iso(conv.get("created_at")) or "")[:10]
    if not _DAY.match(day):
        day = "undated"
    return "%s - %s" % (day, safe_name(conv.get("name")))


def unique_stem(outdir, conv):
    """`filename()`, plus a short id when a different conversation owns it.

    Two chats on one day can share a title. The id is added only on an actual
    clash, so ordinary filenames stay readable - and it is short because it
    disambiguates a name, it is not a checksum.
    """
    from pathlib import Path

    stem = filename(conv)
    receipt = Path(outdir) / (stem + ".raw.json")
    if receipt.exists():
        try:
            owner = json.loads(receipt.read_text(encoding="utf-8")).get("uuid")
        except (OSError, ValueError):
            owner = None
        if owner and owner != conv.get("uuid"):
            stem = "%s (%s)" % (stem, str(conv.get("uuid") or "x").replace("-", "")[:8])
    return stem
