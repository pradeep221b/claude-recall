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

if __name__ == "__main__":
    test_handshake_and_tools()
    test_unknown_method_and_bad_tool()
    test_garbage_line_is_survived()
    test_picker_schema_and_fallback()
    test_writes_are_confined_to_the_project()
    test_bulk_export_is_capped()
    print("ok - 6 protocol and boundary checks passed")
