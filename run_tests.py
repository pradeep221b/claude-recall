#!/usr/bin/env python3
"""Every check in the repo, one command.

    python run_tests.py

engine  - lossless render, verification, the viewer, filters, escaping
mcp     - JSON-RPC protocol, picker maths, write confinement
plugin  - manifests, launcher, package shadowing, the skill

None of them touch the network.
"""
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent
failed = 0
for name in ("test_engine.py", "test_mcp.py", "test_plugin.py"):
    proc = subprocess.run([sys.executable, str(ROOT / "tests" / name)],
                          capture_output=True, text=True)
    label = name.replace("test_", "").replace(".py", "").ljust(7)
    print("%s %s" % (label, (proc.stdout.strip().splitlines() or ["no output"])[-1]))
    if proc.returncode:
        failed += 1
        print(proc.stdout[-2000:] or "", proc.stderr[-2000:] or "")
sys.exit(failed)
