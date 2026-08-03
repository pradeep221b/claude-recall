"""One check: render + verify must be lossless, and must fail when they aren't.

    py tests/test_recall.py
"""
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from recall import html, render, select, verify  # noqa: E402

CONV = {
    "uuid": "1111aaaa-2222-3333-4444-555566667777",
    "name": "Test chat",
    "created_at": "2026-07-28T15:06:15.000000Z",
    "updated_at": "2026-07-28T17:18:45.000000Z",
    "chat_messages": [
        {"sender": "human", "created_at": "2026-07-28T15:06:16.000000Z",
         "content": [{"type": "text", "text": "hello, question about X"}]},
        {"sender": "assistant", "created_at": "2026-07-28T15:06:38.000000Z",
         "content": [
             {"type": "thinking", "thinking": "private reasoning here"},
             {"type": "tool_use", "name": "web_search", "input": {"query": "X"}},
             {"type": "tool_result", "name": "web_search",
              "content": [{"title": "a result"}]},
             {"type": "text", "text": "the answer is Y"},
             {"type": "brand_new_block_type", "payload": "must not vanish"},
         ],
         "files": [{"file_name": "notes.pdf"}]},
        {"sender": "human", "created_at": "2026-07-28T16:07:16.000000Z",
         "content": [], "text": "fallback plain text message"},
    ],
}


def test_lossless():
    chat_md, tools_md = render.to_markdown(CONV)
    stats = verify.check(CONV, chat_md, tools_md)
    assert stats["blocks"] == 8, stats  # 1 + (5 blocks + 1 file) + 1 fallback
    assert "hello, question about X" in chat_md
    assert "the answer is Y" in chat_md
    assert "fallback plain text message" in chat_md
    assert "private reasoning here" not in chat_md, "thinking leaked into chat"
    assert "private reasoning here" in tools_md
    assert "must not vanish" in tools_md, "unknown block type was dropped"
    assert "notes.pdf" in tools_md


def test_dropped_block_is_caught():
    chat_md, tools_md = render.to_markdown(CONV)
    damaged = tools_md.replace("must not vanish", "")
    try:
        verify.check(CONV, chat_md, damaged)
    except verify.VerifyError:
        return
    raise AssertionError("verify passed on output with a missing block")


def test_schema_change_is_caught():
    broken = {"uuid": "x", "messages": []}  # chat_messages renamed
    try:
        verify.check_schema(broken)
    except verify.VerifyError:
        return
    raise AssertionError("verify passed on a changed schema")


def test_markdown_to_html():
    md = html.md_to_html(
        "# Title\n\nSome **bold**, some *slant*, some `code`.\n\n"
        "- one\n- two\n\n1. first\n2. second\n\n"
        "| a | b |\n|---|---|\n| 1 | 2 |\n\n"
        "> quoted line\n\n```python\nprint('hi')\n```\n\n"
        "[link](https://example.com)\n")
    for want in ("<h2>Title</h2>", "<strong>bold</strong>", "<em>slant</em>",
                 "<code>code</code>", "<li>one</li>", "<ol>", "<li>first</li>",
                 "<th>a</th>", "<td>2</td>", "<blockquote>", "<pre><code>",
                 'href="https://example.com"'):
        assert want in md, "missing %s in:\n%s" % (want, md)


def test_html_escapes_and_hides_thinking():
    conv = dict(CONV)
    conv["chat_messages"] = [
        {"sender": "human", "created_at": "2026-07-28T15:06:16.000000Z",
         "content": [{"type": "text", "text": "<script>alert('x')</script> & co"}]},
        {"sender": "assistant", "created_at": "2026-07-28T15:06:38.000000Z",
         "content": [{"type": "thinking", "thinking": "quiet reasoning"},
                     {"type": "text", "text": "visible answer"}]},
    ]
    out = html.to_html(conv)
    assert "<script>alert" not in out, "raw script tag reached the page"
    assert "&lt;script&gt;" in out, out[:400]
    assert "visible answer" in out
    assert "<summary>Thinking</summary>" in out, "thinking should be collapsible"
    assert out.startswith("<!doctype html>") and "</html>" in out
    assert "<script" not in out, "page must stay inert"
    assert "refresh" not in out.lower(), "no meta refresh - the page must not navigate"
    assert "prefers-color-scheme" in out, "dark mode missing"


def test_index_page_lists_entries():
    out = html.index_html(
        [{"title": "First & best", "date": "2026-07-28", "messages": 12,
          "file": "2026-07-28 - First.html"}], "chats")
    assert "First &amp; best" in out
    assert "2026-07-28%20-%20First.html" in out, "local links are percent-encoded"
    assert "12 messages" in out


ITEMS = [
    {"name": "docker networking notes", "project": {"name": "Infra"},
     "created_at": "2026-07-27T09:00:00.000000Z",
     "updated_at": "2026-07-27T11:00:00.000000Z"},
    {"name": "unrelated", "project": None,
     "created_at": "2026-07-20T09:00:00.000000Z",
     "updated_at": "2026-07-20T09:30:00.000000Z"},
    {"name": "Docker compose rewrite", "project": {"name": "Infra"},
     "created_at": "2026-07-27T22:00:00.000000Z",     # started Monday...
     "updated_at": "2026-07-28T08:00:00.000000Z"},    # ...finished Tuesday
]


def test_filters_keep_global_numbers():
    assert [n for n, _ in select.rows(ITEMS)] == [1, 2, 3]
    assert [n for n, _ in select.rows(ITEMS, "docker")] == [1, 3], \
        "filtering must not renumber rows"
    assert select.rows(ITEMS, "nothing here") == []


def test_project_filter():
    assert [n for n, _ in select.rows(ITEMS, project="infra")] == [1, 3]
    assert select.rows(ITEMS, project="Marketing") == []
    assert select.project_of(ITEMS[1]) == "", "a project-less chat must not crash"


def test_date_filter_spans_the_conversation():
    monday = select.parse_date("2026-07-27")
    tuesday = select.parse_date("2026-07-28")
    assert [n for n, _ in select.rows(ITEMS, since=monday, until=monday)] == [1, 3], \
        "a chat started Monday and finished Tuesday still counts as Monday"
    assert [n for n, _ in select.rows(ITEMS, since=tuesday, until=tuesday)] == [3]
    assert select.rows(ITEMS, since=select.parse_date("2026-08-01")) == []
    assert select.parse_date("not a date") is None
    assert select.parse_date("2026-07-27") == monday


def test_row_label_shows_project():
    assert "[Infra]" in select.label(ITEMS[0])
    assert "[" not in select.label(ITEMS[1]), "no empty brackets without a project"
    assert select.describe(query="rag", since=select.parse_date("2026-07-27"),
                           until=select.parse_date("2026-07-27")) == \
        "matching 'rag', on 2026-07-27"



def test_link_targets_cannot_inject_or_execute():
    """A conversation is untrusted text; its links must not become markup."""
    for md in ('[x](javascript:alert(1))', '[x](JaVaScRiPt:alert(1))',
               '[x](data:text/html;base64,PHN2Zz4=)', '[x](vbscript:msgbox(1))',
               '[x]("onmouseover=alert(1))', "[x]('onfocus=alert(1))",
               '[x](//evil.example/share)'):
        low = html.md_to_html(md).lower()
        for bad in ("javascript:", "vbscript:", "data:text/html", "onmouseover",
                    "onfocus", "onerror", "//evil.example"):
            assert bad not in low, "%r survived: %s" % (bad, md)
    ok = html.md_to_html("[docs](https://example.com/a?b=1&c=2) and [m](mailto:a@b.c)")
    assert 'href="https://example.com/a?b=1&amp;c=2"' in ok, ok
    assert 'href="mailto:a@b.c"' in ok and 'rel="noreferrer noopener"' in ok


def test_page_is_inert():
    page = html.to_html(CONV)
    assert "default-src 'none'" in page and "script-src" not in page
    assert "<script" not in page and "refresh" not in page.lower()


def test_filenames_cannot_escape_the_output_directory():
    for bad in ("../../../etc/passwd", "2026/07/28", r"C:\Windows\x", ""):
        stem = render.filename({"created_at": bad, "name": "a chat"})
        assert stem.startswith("undated - "), (bad, stem)
        assert "/" not in stem and "\\" not in stem and ".." not in stem
    assert render.filename({"created_at": "2026-07-28T10:00:00Z",
                            "name": "ok"}).startswith("2026-07-28 - ")
    assert render.safe_name("..") == "untitled"
    assert render.safe_name("../../etc/passwd") == "etcpasswd"
    assert render.safe_name("CON") == "_CON"


def test_stem_only_gets_an_id_on_a_real_clash():
    import tempfile
    a = {"uuid": "1111aaaa-2222-3333-4444-555566667777", "name": "Same",
         "created_at": "2026-07-28T10:00:00Z"}
    b = dict(a, uuid="9999bbbb-2222-3333-4444-555566667777")
    with tempfile.TemporaryDirectory() as folder:
        out = Path(folder)
        assert render.unique_stem(out, a) == "2026-07-28 - Same", "clean name by default"
        (out / "2026-07-28 - Same.raw.json").write_text(json.dumps(a), encoding="utf-8")
        assert render.unique_stem(out, a) == "2026-07-28 - Same", "own files are reused"
        clashed = render.unique_stem(out, b)
        assert clashed != "2026-07-28 - Same" and len(clashed) < 45, clashed

if __name__ == "__main__":
    test_lossless()
    test_dropped_block_is_caught()
    test_schema_change_is_caught()
    test_markdown_to_html()
    test_html_escapes_and_hides_thinking()
    test_index_page_lists_entries()
    test_filters_keep_global_numbers()
    test_project_filter()
    test_date_filter_spans_the_conversation()
    test_row_label_shows_project()
    print("ok - 10 checks passed")
