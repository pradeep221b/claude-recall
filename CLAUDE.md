# CLAUDE.md

Guidance for Claude Code working in this repository.

## What this is

`recall` pulls a chosen claude.ai conversation into local markdown, checked
block-by-block. One package, `recall/`, is the whole product. The CLI, the MCP
server and the Claude Code plugin are three callers of it, not three copies.

The repository root **is** the plugin: `.claude-plugin/`, `.mcp.json` and
`skills/` sit at the top level, so installing the plugin ships the engine. No
vendoring, no build step. Do not reintroduce either.

## Commands

```bash
python run_tests.py              # all three suites, no network
python -m recall list -n 5       # run without installing
pip install -e .                 # then `recall ...` works anywhere
playwright install chromium      # once per machine, for login only
```

## Rules that are not negotiable

1. **The session file is the account.** Write it only through
   `save_session()`, which goes via `_write_private()` (DPAPI on Windows, a
   `0600` file created with `O_EXCL` elsewhere). Never print it, log it, copy it
   to a temp file, or put a cookie value in an error message. `_headers()` is
   the only place values are read.
2. **Store only cookies that authenticate.** `KEEP_COOKIES` is an allowlist —
   measured, `sessionKey` alone answers 200. On load, names outside it are
   **dropped, not fatal**: a session saved before the allowlist existed holds
   the whole jar, and refusing it locks the user out of a session that works.
3. **verify before write.** `raw.json` first, `verify.check()` second, markdown
   only if it passes. Do not reorder, do not downgrade `VerifyError` to a
   warning. A loud failure is the feature.
4. **Never drop an unknown block type.** `render.parts()` routes anything it
   does not recognise into `tools.md` as raw JSON — never `else: pass`.
5. **`parts()` is the single source of truth.** `to_markdown()` and
   `verify.check_lossless()` both walk it. Changing one and not the other
   silently weakens the check.
6. **`select.py` is the only filter.** The CLI and the MCP server both call
   `select.rows()`. A second copy is how the two drift apart.
7. **403 is not proof of expiry.** A burst of parallel fetches can trip
   Cloudflare and the same cookies work a second later (observed). Only 401
   means dead immediately.
8. **stdout in the MCP server is protocol only.** One JSON-RPC message per
   line. Human output goes to stderr via `log()`; a stray `print()` corrupts the
   stream and the client drops the server silently.
9. **`pull_chats` returns paths, not content.** Inlining a transcript puts a
   megabyte into the context window. `list_chats` must never fetch a transcript.
10. **The plugin must install with no configuration.** `.mcp.json` runs
    `bin/run.mjs`, which resolves Python off `PATH` (skipping the working
    directory) and starts `bin/_server.py` with `-I -S`. Never require the user
    to configure an interpreter path, and never start the server with `-m`.
11. **A row number resolves against the list it was counted against.** Numbers
    are positions in a newest-first list, so one new conversation shifts all of
    them. `list_chats` pins `BACKEND.numbered`; `pick_chats` converts to uuids
    *before* the picker's answer is used, because `ask()` keeps serving other
    requests while the dialog blocks on a human. Never re-derive a number from
    a fresh `titles()` call — that hands back the wrong conversation silently.
12. **`recall` has to exist as a command.** Installing the plugin never runs
    pip, so there is no console script; `bin/recall` + `bin/recall.cmd` are what
    put it on `PATH` (Claude Code adds a plugin's `bin/`). They start
    `bin/_cli.py` **without `-S`** — `recall login` imports playwright, and the
    server's `-S` would hide it. Delete either file and `recall login`, the only
    way into the tool, becomes a dead end for every plugin user.

## The security budget

About 85 lines, concentrated in four places, and that is deliberate:

| Where | What |
|---|---|
| `session.py` | private file creation, cookie allowlist, origin pinning, redirect stripping, body cap |
| `mcp_server.py` | `_resolve_out()` confinement, `MAX_PULL`, `MAX_LIST` |
| `html.py` | `_href()` scheme allowlist, `_local_href()`, escaping, CSP |
| `render.py` | `filename()` day validation, `safe_name()` |

This is a single-user tool reading its own user's data. Before adding defensive
machinery, ask what it protects against **on this deployment** — an attacker who
already runs code as the user can read `~/.recall/` directly, so code guarding
against that buys nothing and costs speed, clarity and working features.

An earlier revision reached 4,000 lines this way and shipped broken: the loader
rejected valid sessions, filenames grew to 137 characters, throughput dropped
8x, and the plugin needed manual configuration. See SECURITY.md for what is
deliberately not defended.

## Style

- Stdlib plus `playwright`, which only `login` uses.
- Small modules, no classes without a reason, no abstraction with one
  implementation, no config for a value that never changes.
- Comments explain *why*, not what.
- Every non-trivial change leaves one runnable assert in `tests/`. No framework.

## Things that will break, and what to do

- **Endpoint or schema change** — `verify` fails loudly. Fix `api.py` or
  `render.parts()`, then add a fixture that would have caught it.
- **Session expired** — 401 → `NotLoggedIn` → tell the user `recall login`.
  Expiry is an expected flow, not an error path to engineer around.
- **Bot challenge** — cookie-only HTTP works (measured 200, ~0.3s) as long as
  the `User-Agent` matches the one the cookies were minted with; `cf_clearance`
  is bound to it. Headless *Chromium* is a different thing and does get 403 —
  do not "fix" a 403 by reintroducing a browser.
- **An empty conversation** — `get_conversation()` returns `None`; callers skip
  and count it. Never let one blank chat abort a `--all` run.

## Measured facts

234-conversation account: cold `--all` ~15s, 12,333 blocks checked, 0 failed.
Six conversations: 1.0s, 249 blocks, ~0.16s each. Concurrency sweep: 8 →
0.073s per conversation, 16 → 0.042s, 24 → 0.039s. Sixteen is the knee; past it
the server is the limit, so do not chase concurrency — the remaining win is
*not fetching* (the folder index skip).
