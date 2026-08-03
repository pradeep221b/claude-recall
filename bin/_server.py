#!/usr/bin/env python3
"""Bootstrap for the MCP server. Started by absolute path, never with -m.

`-m` puts the current working directory first on sys.path. The working
directory has to stay the user's project - otherwise pulled conversations land
in the plugin cache, which Claude Code wipes on update - so `-m` would let any
project containing a `recall/` folder shadow this package and run its code the
moment the plugin starts.

Running a script by path puts *this file's* directory on sys.path instead. That
is then replaced with the plugin root, and the import is checked to confirm it
came from there.
"""
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
HERE = Path(__file__).resolve().parent

if __name__ == "__main__":
    if sys.version_info < (3, 10):
        raise SystemExit("recall needs Python 3.10 or newer")
    cwd = Path.cwd().resolve()
    sys.path[:] = [p for p in sys.path
                   if p and Path(p).resolve() not in (cwd, HERE)]
    sys.path.insert(0, str(ROOT))

    import recall

    package = Path(recall.__file__).resolve()
    if ROOT != package.parent.parent and ROOT not in package.parents:
        raise SystemExit("refusing an untrusted recall package at %s" % package)
    from recall.mcp_server import main

    main()
