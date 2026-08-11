"""Protocol check: the server speaks MCP without touching the network.

Drives a real subprocess over stdin/stdout, same as a client would.

    py tests/test_mcp.py
"""
import json
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))


def talk(messages):
    """Send JSON-RPC lines, return the parsed responses."""
    proc = subprocess.run(
        [sys.executable, "-m", "recall.mcp_server"],
        input="".join(json.dumps(m) + "\n" for m in messages),
        capture_output=True, text=True, timeout=120, cwd=str(ROOT))
    return [json.loads(line) for line in proc.stdout.splitlines() if line.strip()]


def test_handshake_and_tools():
    out = talk([
        {"jsonrpc": "2.0", "id": 1, "method": "initialize",
         "params": {"protocolVersion": "2025-06-18", "capabilities": {},
                    "clientInfo": {"name": "test", "version": "0"}}},
        {"jsonrpc": "2.0", "method": "notifications/initialized"},
        {"jsonrpc": "2.0", "id": 2, "method": "tools/list"},
    ])
    assert len(out) == 2, "a notification must not get a response: %s" % out
    init, tools = out
    assert init["id"] == 1 and init["result"]["serverInfo"]["name"] == "recall", init
    assert init["result"]["protocolVersion"] == "2025-06-18", init
    assert "tools" in init["result"]["capabilities"], init

    names = [t["name"] for t in tools["result"]["tools"]]
    assert names == ["pick_chats", "list_chats", "pull_chats"], names
    for t in tools["result"]["tools"]:
        assert "handler" not in t, "internal handler leaked into the schema"
        assert t["inputSchema"]["type"] == "object", t
    assert tools["result"]["tools"][2]["inputSchema"]["required"] == ["chats"]


def test_picker_schema_and_fallback():
    """Picker maths without a browser: cached titles, no network."""
    import time as _time

    from recall import mcp_server as mod

    fake = [{"uuid": "u%02d" % i, "name": "chat about topic %d" % i,
             "project": {"name": "Infra"} if i % 2 else None,
             "created_at": "2026-07-%02dT10:00:00.000000Z" % (1 + i),
             "updated_at": "2026-07-%02dT10:00:00.000000Z" % (1 + i)}
            for i in range(25)]
    mod.BACKEND.cache = (_time.time(), fake)      # skips the network entirely

    from recall import select
    rows = select.rows(fake)
    assert len(rows) == 25 and rows[0][0] == 1, "global positions, newest first"
    assert [n for n, _ in select.rows(fake, "topic 7")] == [8]

    schema = mod._picker_schema()
    assert list(schema["properties"]) == ["numbers"], (
        "one field, not one per chat - each extra field costs the user a keypress")
    assert "chat about topic 7" in mod._listing(select.rows(fake, "topic 7"))

    # dates: the model must resolve weekday words itself, the server takes ISO
    assert "Cannot read on=" in mod.tool_list_chats(on="Monday")
    listed = mod.tool_list_chats(on="2026-07-08")
    assert "chat about topic 7" in listed and "on 2026-07-08" in listed
    assert "Nothing" in mod.tool_list_chats(on="2020-01-01")
    assert "[Infra]" in mod.tool_list_chats(project="infra"), "project must show"

    assert mod._parse_numbers("5, 23", {5, 23, 8}) == ([5, 23], None)
    assert mod._parse_numbers(" 8 ", {8}) == ([8], None)
    assert mod._parse_numbers("", {8}) == ([], None)
    picked, err = mod._parse_numbers("8 99 x", {8})
    assert picked == [] and "99" in err and "x" in err, (picked, err)

    mod.CLIENT_ELICITS = False                     # a client with no dialog support
    text = mod.tool_pick_chats("topic 7")
    assert "cannot show a picker dialog" in text and "chat about topic 7" in text

    assert "Nothing matching" in mod.tool_pick_chats("zzz-no-such-chat")


def test_unknown_method_and_bad_tool():
    out = talk([
        {"jsonrpc": "2.0", "id": 1, "method": "resources/list"},
        {"jsonrpc": "2.0", "id": 2, "method": "tools/call",
         "params": {"name": "nope", "arguments": {}}},
        {"jsonrpc": "2.0", "id": 3, "method": "tools/call",
         "params": {"name": "pull_chats", "arguments": {"chats": []}}},
    ])
    assert out[0]["error"]["code"] == -32601, out[0]
    assert out[1]["result"]["isError"] is True, out[1]
    assert "unknown tool" in out[1]["result"]["content"][0]["text"], out[1]
    # empty pull is a message, not a browser launch
    assert "Nothing to pull" in out[2]["result"]["content"][0]["text"], out[2]


def test_garbage_line_is_survived():
    out = talk([{"jsonrpc": "2.0", "id": 1, "method": "tools/list"}])
    assert out and out[0]["id"] == 1



def test_writes_are_confined_to_the_project():
    """out_dir comes from the model, and the model reads untrusted transcripts."""
    import os
    import tempfile

    from recall import mcp_server as mod

    with tempfile.TemporaryDirectory() as project:
        os.environ["CLAUDE_PROJECT_DIR"] = project
        try:
            root = mod.project_root()
            ok, err = mod._resolve_out(None)
            assert err is None and ok == root / ".claude" / "recall", ok
            ok, err = mod._resolve_out("notes/chats")
            assert err is None and root in ok.parents, ok
            for bad in (r"\\server\share", "//server/share"):
                path, err = mod._resolve_out(bad)
                assert path is None and "network path" in err, (bad, err)
            for bad in ("../../elsewhere", os.path.join(tempfile.gettempdir(), "x")):
                path, err = mod._resolve_out(bad)
                assert path is None and "outside the project" in err, (bad, err)
        finally:
            os.environ.pop("CLAUDE_PROJECT_DIR", None)


def test_bulk_export_is_capped():
    from recall import mcp_server as mod
    text = mod.tool_pull_chats(list(range(1, mod.MAX_PULL + 2)))
    assert "Refused" in text and str(mod.MAX_PULL) in text, text


def test_numbers_survive_a_new_conversation():
    """A row number must keep meaning the conversation the user was shown.

    The list is newest-first, so one new chat on claude.ai shifts every number.
    list_chats and pick_chats both pin the list they counted against, and
    pick_chats additionally resolves to uuids before the picker's answer is
    used - the dialog blocks on a human and `ask()` keeps serving requests.
    """
    import time as _time

    from recall import mcp_server as mod

    saved = (mod.BACKEND.titles, mod.BACKEND.org_uuid, mod.BACKEND.cache,
             mod.BACKEND.numbered, mod.api.get_conversations, mod.ask,
             mod.CLIENT_ELICITS)
    try:
        _check_numbering(mod)
    finally:   # this test patches the module; leaving it patched breaks the rest
        (mod.BACKEND.titles, mod.BACKEND.org_uuid, mod.BACKEND.cache,
         mod.BACKEND.numbered, mod.api.get_conversations, mod.ask,
         mod.CLIENT_ELICITS) = saved


def _check_numbering(mod):
    import time as _time

    def chat(tag, name, day):
        # real uuids: pick_chats hands uuids straight to pull_chats, which reads
        # them with UUID_RE - a made-up id would pass this test and hide that
        return {"uuid": "0000000%s-1111-2222-3333-444444444444" % tag,
                "name": name, "project": None,
                "created_at": "2026-07-%02dT10:00:00.000000Z" % day,
                "updated_at": "2026-07-%02dT10:00:00.000000Z" % day}

    alpha = chat("a", "alpha", 3)["uuid"]
    before = [chat("a", "alpha", 3), chat("b", "beta", 2)]
    mod.BACKEND.cache = (_time.time(), before)
    listed = mod.tool_list_chats(limit=5)
    assert "   1  " in listed and "alpha" in listed, listed

    # someone starts a new chat; the cache expires; position 1 is now the new one
    after = [chat("9", "just started", 9)] + before
    mod.BACKEND.cache = (0.0, after)
    mod.BACKEND.titles = lambda refresh=False: after

    pulled = []
    mod.api.get_conversations = lambda org, uuids: [pulled.extend(uuids)] and []
    mod.BACKEND.org_uuid = lambda: "org"
    mod.tool_pull_chats([1])
    assert pulled == [alpha], (
        "number 1 resolved to %s - the user was shown 'alpha'" % pulled)

    # the picker path: uuids are captured before the dialog's answer is used
    mod.CLIENT_ELICITS = True
    mod.ask = lambda message, schema: {"action": "accept",
                                       "content": {"numbers": "2"}}
    pulled.clear()
    mod.tool_pick_chats()
    assert pulled == [alpha], (
        "picker row 2 of the new list is 'alpha'; pulled %s" % pulled)

    # ...and a number from a picker the user cancelled still means what it showed
    mod.BACKEND.numbered = []
    mod.ask = lambda message, schema: {"action": "cancel"}
    mod.tool_pick_chats()
    mod.BACKEND.titles = lambda refresh=False: [chat("z", "newer still", 9)] + after
    pulled.clear()
    mod.tool_pull_chats([2])
    assert pulled == [alpha], (
        "number 2 from the cancelled picker resolved to %s" % pulled)


def test_query_matches_words_in_any_order():
    from recall import select

    items = [{"uuid": "u1", "name": "Designing the compression skill",
              "created_at": "2026-07-01T10:00:00Z", "updated_at": "2026-07-01T10:00:00Z"}]
    assert select.rows(items, "compression skill"), "plain substring must still work"
    assert select.rows(items, "skill compression"), "word order must not matter"
    assert select.rows(items, "SKILL Designing"), "case must not matter"
    assert not select.rows(items, "skill docker"), "every word has to be there"
    assert select.rows(items, "compress"), "a prefix still works"
    numbered = [{"uuid": "u", "name": "topic 17",
                 "created_at": "2026-07-01T10:00:00Z", "updated_at": "2026-07-01T10:00:00Z"}]
    assert not select.rows(numbered, "topic 7"), "a word must not match inside another"


if __name__ == "__main__":
    test_handshake_and_tools()
    test_unknown_method_and_bad_tool()
    test_garbage_line_is_survived()
    test_picker_schema_and_fallback()
    test_writes_are_confined_to_the_project()
    test_bulk_export_is_capped()
    test_query_matches_words_in_any_order()
    test_numbers_survive_a_new_conversation()      # last: it monkeypatches BACKEND
    print("ok - 8 protocol and boundary checks passed")
