"""Conversation JSON -> a page that reads like claude.ai.

Self-contained HTML: one file, inline CSS, no fonts to download, no scripts, no
network. Light and dark follow the reader's system setting. Thinking and tool
blocks are `<details>` so the conversation stays the thing you see.

ponytail: the markdown converter here is deliberately partial - fenced code,
headings, lists, tables, quotes, rules, links, bold/italic/inline code. That is
what claude.ai actually emits. It is not a CommonMark implementation and should
not grow into one; if it ever falls short, `pip install markdown` and delete
`md_to_html`.
"""
import html as _html
import re

from .render import clean_iso, parts

CSS = """
*,*::before,*::after{box-sizing:border-box}
:root{
  --bg:#faf9f5;--panel:#fffefb;--text:#191917;--muted:#73716b;--line:#e7e4db;
  --accent:#c96442;--code:#f2f0e9;--shadow:0 1px 2px rgba(25,25,23,.05);
}
@media (prefers-color-scheme:dark){
  :root{
    --bg:#1f1e1d;--panel:#262624;--text:#f0eee6;--muted:#a09d95;--line:#37352f;
    --accent:#e08363;--code:#2b2a27;--shadow:none;
  }
}
html{-webkit-text-size-adjust:100%}
body{
  margin:0;background:var(--bg);color:var(--text);
  font-family:ui-sans-serif,-apple-system,"Segoe UI Variable Text","Segoe UI",
    Roboto,"Helvetica Neue",Arial,sans-serif;
  font-size:16.5px;line-height:1.68;letter-spacing:-.003em;
  -webkit-font-smoothing:antialiased;
}
.wrap{max-width:46rem;margin:0 auto;padding:3.5rem 1.25rem 7rem}
header{border-bottom:1px solid var(--line);padding-bottom:1.5rem;margin-bottom:.5rem}
h1.title{font-size:1.65rem;line-height:1.3;font-weight:600;letter-spacing:-.018em;margin:0 0 .5rem}
.meta{color:var(--muted);font-size:.83rem;letter-spacing:.01em}
.meta a{color:var(--muted)}
.msg{margin:2.25rem 0}
.who{
  font-size:.72rem;font-weight:600;text-transform:uppercase;letter-spacing:.09em;
  color:var(--muted);margin-bottom:.6rem;display:flex;gap:.6rem;align-items:baseline;
}
.who .when{font-weight:400;text-transform:none;letter-spacing:.01em;opacity:.75}
.msg.user .body{
  background:var(--panel);border:1px solid var(--line);border-radius:14px;
  padding:1.05rem 1.2rem;box-shadow:var(--shadow);
}
.body>*:first-child{margin-top:0}
.body>*:last-child{margin-bottom:0}
p{margin:0 0 1rem}
h1,h2,h3,h4{line-height:1.35;letter-spacing:-.012em;margin:1.8rem 0 .7rem;font-weight:600}
h1{font-size:1.4rem}h2{font-size:1.2rem}h3{font-size:1.05rem}h4{font-size:.95rem}
ul,ol{margin:0 0 1rem;padding-left:1.35rem}
li{margin:.3rem 0}
blockquote{
  margin:1rem 0;padding:.1rem 0 .1rem 1rem;border-left:2px solid var(--line);color:var(--muted);
}
hr{border:0;border-top:1px solid var(--line);margin:2rem 0}
a{color:var(--accent);text-decoration:none;border-bottom:1px solid transparent}
a:hover{border-bottom-color:var(--accent)}
code{
  font-family:ui-monospace,"Cascadia Code",Consolas,"SF Mono",Menlo,monospace;
  font-size:.86em;background:var(--code);padding:.13em .38em;border-radius:5px;
}
pre{
  background:var(--code);border:1px solid var(--line);border-radius:11px;
  padding:.9rem 1.05rem;overflow-x:auto;margin:0 0 1rem;line-height:1.55;
}
pre code{background:none;padding:0;font-size:.845em}
.scroll{overflow-x:auto;margin:0 0 1rem}
table{border-collapse:collapse;font-size:.92em;min-width:100%}
th,td{border:1px solid var(--line);padding:.5rem .7rem;text-align:left;vertical-align:top}
th{background:var(--code);font-weight:600}
details{margin:0 0 .55rem;border-left:2px solid var(--line);padding-left:.95rem}
details[open]{padding-bottom:.35rem;margin-bottom:1rem}
summary{
  cursor:pointer;color:var(--muted);font-size:.82rem;letter-spacing:.01em;
  list-style:none;padding:.2rem 0;transition:color .12s ease;
}
summary:hover{color:var(--text)}
summary::-webkit-details-marker{display:none}
summary::before{content:"▸";display:inline-block;width:1.1em;font-size:.9em}
details[open]>summary::before{content:"▾"}
details .inner{color:var(--muted);font-size:.95em;padding-top:.5rem}
details pre{margin-top:.5rem;max-height:26rem;overflow:auto}
.cards{list-style:none;margin:1.5rem 0 0;padding:0}
.cards li{margin:0 0 .65rem}
.cards a{
  display:block;background:var(--panel);border:1px solid var(--line);border-radius:12px;
  padding:.85rem 1.05rem;color:var(--text);box-shadow:var(--shadow);
}
.cards a:hover{border-color:var(--accent)}
.cards .t{font-weight:550;letter-spacing:-.008em}
.cards .m{color:var(--muted);font-size:.8rem;margin-top:.2rem}
footer{margin-top:4rem;padding-top:1.25rem;border-top:1px solid var(--line);
  color:var(--muted);font-size:.78rem}
"""

_INLINE_CODE = re.compile(r"`([^`]+)`")
_BOLD = re.compile(r"\*\*([^*]+)\*\*")
_ITALIC = re.compile(r"(?<![\w*])\*([^*\n]+)\*(?![\w*])")
_LINK = re.compile(r"\[([^\]]+)\]\(([^)\s]+)\)")
_HEADING = re.compile(r"^(#{1,6})\s+(.*)$")
_ULI = re.compile(r"^\s*[-*+]\s+(.*)$")
_OLI = re.compile(r"^\s*\d+[.)]\s+(.*)$")
_TABLE_SEP = re.compile(r"^\s*\|?[\s:|-]+\|[\s:|-]*$")


SAFE_SCHEMES = ("http://", "https://", "mailto:", "#")


def _href(url):
    """A link destination that is safe inside href="...".

    `url` is already HTML-escaped by md_to_html, but with quote=False so quotes
    in prose read naturally. That leaves two holes in a page built from someone
    else's conversation: a `"` ends the attribute and turns the rest into
    markup, and `javascript:` needs no quotes at all. Allowlist the schemes,
    reject anything that could end the attribute, and do not escape again - the
    text was escaped once and a second pass makes `&amp;` into `&amp;amp;`.
    """
    if any(ch in url for ch in '"\'`\r\n '):
        return "#blocked-link"
    lowered = url.lower()
    if lowered.startswith(("//", "\\\\")):
        # Protocol-relative. Opened from disk this becomes file://host/share -
        # on Windows an SMB fetch to whoever the conversation names.
        return "#blocked-link"
    return url if lowered.startswith(SAFE_SCHEMES) else "#blocked-link"


def _local_href(name):
    """A link to a file this tool wrote, in the same folder.

    Different rule from _href: conversation text may not link to relative paths
    at all, but the index page must, since linking to its neighbours is its job.
    These names come from safe_name(), so they carry no separators - this
    re-checks rather than trusting that.
    """
    clean = str(name)
    if any(ch in clean for ch in '"\'`\r\n\\/') or clean.startswith("."):
        return "#blocked-link"
    return _html.escape(clean, quote=True).replace(" ", "%20")


def _inline(text):
    """Escaped text -> inline markup. Code first, so it is never re-parsed."""
    chunks, last = [], 0
    for m in _INLINE_CODE.finditer(text):
        chunks.append((text[last:m.start()], None))
        chunks.append((m.group(1), "code"))
        last = m.end()
    chunks.append((text[last:], None))
    out = []
    for chunk, kind in chunks:
        if kind == "code":
            out.append("<code>%s</code>" % chunk)
            continue
        chunk = _LINK.sub(
            lambda m: '<a href="%s" rel="noreferrer noopener">%s</a>'
                      % (_href(m.group(2)), m.group(1)), chunk)
        chunk = _BOLD.sub(r"<strong>\1</strong>", chunk)
        chunk = _ITALIC.sub(r"<em>\1</em>", chunk)
        out.append(chunk)
    return "".join(out)


def _row(line):
    cells = line.strip().strip("|").split("|")
    return [c.strip() for c in cells]


def md_to_html(text):
    lines = _html.escape(text or "", quote=False).split("\n")
    out, i = [], 0
    para = []

    def flush():
        if para:
            out.append("<p>%s</p>" % _inline("<br>".join(para)))
            para.clear()

    while i < len(lines):
        line = lines[i]
        stripped = line.strip()

        if stripped.startswith("```"):
            flush()
            i += 1
            body = []
            while i < len(lines) and not lines[i].strip().startswith("```"):
                body.append(lines[i])
                i += 1
            out.append("<pre><code>%s</code></pre>" % "\n".join(body))
            i += 1
            continue

        if (stripped.startswith("|") and i + 1 < len(lines)
                and _TABLE_SEP.match(lines[i + 1]) and "|" in lines[i + 1]):
            flush()
            head = _row(stripped)
            i += 2
            rows = []
            while i < len(lines) and lines[i].strip().startswith("|"):
                rows.append(_row(lines[i]))
                i += 1
            cells = "".join("<th>%s</th>" % _inline(c) for c in head)
            body = "".join(
                "<tr>%s</tr>" % "".join("<td>%s</td>" % _inline(c) for c in r)
                for r in rows)
            out.append('<div class="scroll"><table><thead><tr>%s</tr></thead>'
                       "<tbody>%s</tbody></table></div>" % (cells, body))
            continue

        heading = _HEADING.match(stripped)
        if heading:
            flush()
            level = min(len(heading.group(1)) + 1, 4)   # page owns <h1>
            out.append("<h%d>%s</h%d>" % (level, _inline(heading.group(2)), level))
            i += 1
            continue

        if stripped in ("---", "***", "___"):
            flush()
            out.append("<hr>")
            i += 1
            continue

        if _ULI.match(line) or _OLI.match(line):
            flush()
            ordered = bool(_OLI.match(line))
            items = []
            while i < len(lines):
                m = _OLI.match(lines[i]) if ordered else _ULI.match(lines[i])
                if not m:
                    break
                items.append("<li>%s</li>" % _inline(m.group(1)))
                i += 1
            tag = "ol" if ordered else "ul"
            out.append("<%s>%s</%s>" % (tag, "".join(items), tag))
            continue

        if stripped.startswith("&gt;"):
            flush()
            quote = []
            while i < len(lines) and lines[i].strip().startswith("&gt;"):
                quote.append(lines[i].strip()[4:].strip())
                i += 1
            out.append("<blockquote>%s</blockquote>" % md_to_html("\n".join(quote)))
            continue

        if not stripped:
            flush()
        else:
            para.append(stripped)
        i += 1

    flush()
    return "\n".join(out)


def _page(title, body, subtitle=""):
    return """<!doctype html>
<html lang="en"><head>
<meta charset="utf-8">
<meta http-equiv="Content-Security-Policy" content="default-src 'none'; style-src 'unsafe-inline'; img-src data:; base-uri 'none'; form-action 'none'">
<meta name="viewport" content="width=device-width,initial-scale=1">
<meta name="color-scheme" content="light dark">
<title>%s</title>
<style>%s</style>
</head><body><div class="wrap">
%s
<footer>Pulled by recall - complete and verified against the source.%s</footer>
</div></body></html>
""" % (_html.escape(title), CSS, body, subtitle)


def to_html(conv):
    """One conversation -> a standalone page."""
    title = (conv.get("name") or "untitled").strip()
    msgs = conv.get("chat_messages") or []
    cid = conv.get("uuid") or ""
    created = clean_iso(conv.get("created_at"))

    out = ['<header><h1 class="title">%s</h1><div class="meta">%s &middot; %d messages'
           % (_html.escape(title), _html.escape(created[:10] or "undated"),
              len(msgs))]
    if cid:
        out.append(' &middot; <a href="https://claude.ai/chat/%s" rel="noreferrer">'
                   "open in claude.ai</a>" % cid)
    out.append("</div></header>")

    for msg in msgs:
        who = "You" if msg.get("sender") == "human" else "Claude"
        when = clean_iso(msg.get("created_at")).replace("T", " ")
        blocks = parts(msg)
        said = [p for p in blocks if p[0] == "chat"]
        extra = [p for p in blocks if p[0] == "tools"]
        if not said and not extra:
            continue
        out.append('<div class="msg %s"><div class="who">%s<span class="when">%s'
                   "</span></div><div class=\"body\">"
                   % ("user" if who == "You" else "assistant", who, when[:16]))
        for _, label, payload in extra:
            if label == "thinking":
                out.append("<details><summary>Thinking</summary>"
                           '<div class="inner">%s</div></details>' % md_to_html(payload))
            else:
                out.append("<details><summary>%s</summary><pre><code>%s</code></pre>"
                           "</details>"
                           % (_html.escape(label), _html.escape(payload[:20000])))
        for _, _, payload in said:
            out.append(md_to_html(payload))
        out.append("</div></div>")
    return _page(title, "\n".join(out))


def index_html(entries, folder_name="chats"):
    """entries: [{title, date, messages, file}] newest first -> a contents page."""
    cards = []
    for e in entries:
        cards.append(
            '<li><a href="%s"><div class="t">%s</div><div class="m">%s &middot; %s '
            "messages</div></a></li>"
            % (_local_href(e["file"]), _html.escape(e["title"]),
               _html.escape(str(e.get("date") or "undated")),
               _html.escape(str(e.get("messages", "?")))))
    body = ('<header><h1 class="title">%s</h1><div class="meta">%d conversation%s'
            "</div></header><ul class=\"cards\">%s</ul>"
            % (_html.escape(folder_name), len(entries),
               "" if len(entries) == 1 else "s", "".join(cards)))
    return _page(folder_name, body)
