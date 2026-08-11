#!/usr/bin/env python3
"""Bootstrap for the `recall` command. Started by absolute path, never with -m.

Same reasoning as `_server.py`: running by path puts this file's directory on
sys.path, which is then replaced with the plugin root and checked.

Unlike the server this runs *with* site-packages, because `recall login` is the
one command that imports playwright. `-S` would hide it, and login is exactly
what a plugin user needs this shim for.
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
    from recall.cli import main

    main()
