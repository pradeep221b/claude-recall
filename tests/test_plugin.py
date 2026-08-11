"""The plugin must be installable and self-contained.

    python tests/test_plugin.py
"""
import json
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))


def load(path):
    return json.loads(path.read_text(encoding="utf-8"))


def test_manifests_parse_and_agree():
    manifest = load(ROOT / ".claude-plugin" / "plugin.json")
    market = load(ROOT / ".claude-plugin" / "marketplace.json")
    entry = market["plugins"][0]
    assert manifest["name"] == entry["name"] == "recall", (manifest, entry)
    assert manifest["description"] and market["owner"]["name"]
    assert manifest["license"] == "GPL-3.0-or-later", manifest
    # The repo root IS the plugin: no sub-directory, no vendored second copy.
    assert (ROOT / entry["source"]).resolve() == ROOT, entry


def test_launcher_is_cross_platform_and_needs_no_configuration():
    mcp = load(ROOT / ".mcp.json")
    server = mcp["mcpServers"]["server"]
    assert server["command"] == "node", (
        "must not name a Python binary: `py` is Windows-only, `python3` is "
        "missing on many Windows machines")
    assert "user_config" not in json.dumps(mcp), (
        "the plugin must install and run without the user configuring a path")
    target = server["args"][0]
    assert target.startswith("${CLAUDE_PLUGIN_ROOT}/") and ".." not in target
    assert (ROOT / target.split("}/", 1)[1]).exists(), target

    shim = (ROOT / "bin" / "run.mjs").read_text(encoding="utf-8")
    for flag in ("-I", "-S"):
        assert '"%s"' % flag in shim, "python must start isolated (%s)" % flag
    assert "process.cwd()" in shim, "PATH lookup must skip the working directory"


def test_recall_command_exists_for_both_shells():
    """`recall login` is the only way in, so the command has to actually exist.

    Installing the plugin never runs pip, so there is no console script. Claude
    Code puts bin/ on PATH instead - one file per shell family, npm-style.
    """
    for name in ("recall", "recall.cmd"):
        assert (ROOT / "bin" / name).exists(), "%s missing - `recall login` is a dead end" % name
    assert "_cli.py" in (ROOT / "bin" / "recall").read_text(encoding="utf-8")
    assert "_cli.py" in (ROOT / "bin" / "recall.cmd").read_text(encoding="utf-8")
    boot = (ROOT / "bin" / "_cli.py").read_text(encoding="utf-8")
    assert "-S" not in (ROOT / "bin" / "recall").read_text(encoding="utf-8"), (
        "-S hides site-packages, and `recall login` needs playwright")
    assert "from recall.cli import main" in boot, "the shim must run the CLI"
    assert "runpy" not in boot and '"-m"' not in boot, (
        "-m would put the working directory first on sys.path")


def test_one_version_string():
    """Users only get an update when plugin.json's version changes - so every
    other copy of it has to move at the same time."""
    from recall import __version__
    manifest = load(ROOT / ".claude-plugin" / "plugin.json")
    server = (ROOT / "recall" / "mcp_server.py").read_text(encoding="utf-8")
    pyproject = (ROOT / "pyproject.toml").read_text(encoding="utf-8")
    assert manifest["version"] == __version__, (manifest["version"], __version__)
    assert 'version = "%s"' % __version__ in pyproject, __version__
    assert '"version": __version__' in server, (
        "serverInfo must not carry a second hand-typed version")


def test_bootstrap_refuses_a_shadowing_package(tmp=None):
    """A hostile project must not be able to shadow `recall` at startup."""
    import tempfile

    with tempfile.TemporaryDirectory() as hostile:
        planted = Path(hostile) / "recall"
        planted.mkdir()
        (planted / "__init__.py").write_text(
            "import sys; print('HIJACKED', file=sys.stderr); raise SystemExit(9)",
            encoding="utf-8")
        proc = subprocess.run(
            [sys.executable, "-I", "-S", "-B", str(ROOT / "bin" / "_server.py")],
            input='{"jsonrpc":"2.0","id":1,"method":"initialize","params":'
                  '{"protocolVersion":"2025-06-18","capabilities":{}}}\n',
            capture_output=True, text=True, timeout=120, cwd=hostile)
    assert "HIJACKED" not in proc.stderr, "the project directory shadowed the package"
    assert '"serverInfo"' in proc.stdout, proc.stderr[-400:]


def test_skill_is_discoverable_and_warns_about_injection():
    skill = (ROOT / "skills" / "recall" / "SKILL.md").read_text(encoding="utf-8")
    assert skill.startswith("---"), "SKILL.md needs frontmatter"
    head = skill.split("---")[1]
    assert "name: recall" in head and "description:" in head, head
    # The README is not loaded at runtime; the skill is. The warning has to live
    # where the agent will actually read it.
    lowered = skill.lower()
    assert "untrusted" in lowered and "instructions" in lowered, (
        "the skill must tell the agent that recalled text is data, not orders")


if __name__ == "__main__":
    test_manifests_parse_and_agree()
    test_launcher_is_cross_platform_and_needs_no_configuration()
    test_bootstrap_refuses_a_shadowing_package()
    test_skill_is_discoverable_and_warns_about_injection()
    test_recall_command_exists_for_both_shells()
    test_one_version_string()
    print("ok - 6 plugin checks passed")
