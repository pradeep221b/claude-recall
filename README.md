<div align="center">

# 🧠 Recall

**Bring a past claude.ai conversation into Claude Code — complete, verified, and local.**

[![License: GPL v3](https://img.shields.io/badge/License-GPLv3-blue.svg)](https://www.gnu.org/licenses/gpl-3.0)
[![Python 3.10+](https://img.shields.io/badge/python-3.10%2B-blue.svg)](https://www.python.org/downloads/)
[![Claude Code Plugin](https://img.shields.io/badge/Claude%20Code-plugin-8A63D2.svg)](https://code.claude.com/docs/en/plugins)
[![MCP](https://img.shields.io/badge/MCP-server-orange.svg)](https://modelcontextprotocol.io)
[![Platform](https://img.shields.io/badge/platform-Windows%20%7C%20macOS%20%7C%20Linux-lightgrey.svg)](#-installation)

*No public share links. No 8-month account export. No clicking "Show more" forty times.*

</div>

---

> [!NOTE]
> **The problem in one line:** claude.ai, Claude Code and Cowork are the same account and cannot see each other's conversations. Anthropic's tracker has had this open for months ([#55787](https://github.com/anthropics/claude-code/issues/55787), [#52641](https://github.com/anthropics/claude-code/issues/52641), [#19486](https://github.com/anthropics/claude-code/issues/19486), [#13843](https://github.com/anthropics/claude-code/issues/13843), [#12858](https://github.com/anthropics/claude-code/issues/12858)). Recall is the missing bridge.

<details>
<summary><b>Recall — what it is, in 30 seconds</b></summary>

You designed something in a claude.ai chat. Now you're in Claude Code and it knows nothing about it. Recall finds that conversation by topic, project or date, pulls **only** that one, checks that not a single message was lost, and hands it to Claude as a file — plus an HTML page you can read yourself.

It talks to claude.ai the way your browser does, using the session you already have. A browser opens **once**, at login. After that there is no browser, no window, no background process.

</details>

## 📋 Contents

[Why](#-why) · [Features](#-features) · [Quick start](#-quick-start) · [Installation](#-installation) · [Using it](#-using-it) · [How it works](#️-how-it-works) · [The check](#-the-check) · [Performance](#-performance) · [Security](#-security) · [FAQ](#-faq) · [Structure](#-structure) · [Roadmap](#️-roadmap) · [License](#-license)

## 🤔 Why

| Route | What goes wrong |
|:---|:---|
| **Public share link** | shared chats have been indexed and scraped — you're publishing a private conversation to solve a copy-paste problem |
| **Settings → Export data** | your *entire* account, thousands of chats, by email, later |
| **Select-all → copy → paste** | truncated by "Show more", loses structure, minutes per chat |
| **The API** | stateless; it has no memory of your claude.ai history |
| **Browser-scraping tools** | read the rendered page, so lazy-loading can drop messages without telling you |

Recall is the fourth option: **one conversation, complete, in under a second, on your machine only.**

## ✨ Features

- 🎯 **Pick what you want** — filter by title, project or date; a native picker opens inside Claude Code
- ✅ **Checked, not hoped** — every content block is matched against the output before anything is written
- 🚫 **No browser after login** — plain HTTP with your saved session; nothing resident, nothing on your desktop
- 🧩 **Three ways in** — Claude Code plugin, MCP server, or a plain CLI, one engine underneath
- 📄 **Readable output** — `.md` for the agent, `.html` styled like claude.ai for you, `.raw.json` as the receipt
- 🔍 **Cheap** — a 1,000-conversation account costs *one* list call; titles never enter your context window
- 🖥️ **Windows, macOS, Linux** — one-command install, no path configuration

## 🚀 Quick start

```bash
git clone https://github.com/pradeep221b/claude-recall.git
cd claude-recall
pip install -e .
playwright install chromium

recall login     # a browser opens once; you sign in; it closes
recall pick      # search, choose, done
```

In Claude Code:

```
> /recall the chat about the cache invalidation
```

## 📦 Installation

| Needed | For | Note |
|:---|:---|:---|
| **Python 3.10+** | everything | `playwright` is the only dependency |
| **Node** | the plugin only | already present — Claude Code is a Node app |
| **Chromium** | `recall login` only | `playwright install chromium` |

### Plugin (recommended)

```
/plugin marketplace add pradeep221b/claude-recall
/plugin install recall@recall
```

Restart Claude Code, then in any terminal:

```bash
pip install playwright && playwright install chromium   # sign-in window only
recall login
```

`recall` is on your `PATH` because Claude Code adds a plugin's `bin/` to it — no clone, no `pip install -e .`, no path to configure. The launcher finds your Python itself. Nothing after `login` starts a browser, so the playwright install is one-time and only for that window.

### MCP server only

```bash
claude mcp add recall -- node /absolute/path/to/claude-recall/bin/run.mjs
```

### CLI only

```bash
pip install -e . && recall login && recall pick
```

## 💻 Using it

Say what you remember; Claude resolves the vague part:

```
> /recall
> what did I work out about the file watcher?
> pull my chats from Monday
> the Kaggle project chats from last week
```

From a terminal:

```bash
recall login                          # once (and again if the session expires)
recall pick                           # interactive: search, then choose
recall list -n 100                    # newest 100
recall list -q rag                    # titles containing "rag"
recall list -q "skill design"         # every word, any order; matches "Designing the skill"
recall list -p Kaggle                 # one project
recall list --on 2026-07-27           # one day (also: today, yesterday)
recall list --since 2026-07-01 --until 2026-07-15

recall pull 2                         # by list number
recall pull 1 3 7                     # several
recall pull --last                    # newest
recall pull --on 2026-07-27           # a whole day
recall pull -p Kaggle                 # a whole project
recall pull --all                     # everything
recall pull 4 --out ./notes           # default is ./chats
```

> [!NOTE]
> The CLI writes to `./chats` and the MCP server writes to `.claude/recall` in the project. Different defaults on purpose — the CLI is a standalone tool run from anywhere, the server writes into whichever project Claude Code has open. `--out` / `out_dir` overrides either.

Filters work on `list`, `pick` and `pull`, and they combine. They're free — project and timestamps already ride along in the conversation list.

> [!NOTE]
> A conversation counts for a day if it was **started or touched** that day, so asking for Monday still finds the chat you began Monday and finished Tuesday.

Each conversation lands as four files:

```
2026-07-26 - Automated RAG system with file monitoring.md         you + Claude
2026-07-26 - Automated RAG system with file monitoring.tools.md   thinking, tool calls
2026-07-26 - Automated RAG system with file monitoring.raw.json   what the server sent
2026-07-26 - Automated RAG system with file monitoring.html       a readable page
```

Plus `index.html` for the folder. `--no-html` skips the pages.

### MCP tools

| Tool | Arguments | Returns |
|:---|:---|:---|
| `pick_chats` | `query`, `project`, `on`/`since`/`until`, `out_dir` | opens the picker, pulls what you type |
| `list_chats` | same filters, plus `limit`, `offset` | numbered headings |
| `pull_chats` | `chats` (numbers, ids or URLs), `out_dir` | file paths — never transcript text |

## ⚙️ How it works

1. **Login, once.** A Chromium window opens, you sign in, Recall keeps the cookies it produced. If that profile is already signed in it says so and skips straight to saving.
2. **After that, no browser.** Plain `urllib` with those cookies — measured, the API answers a cookie-only request with `200` in ~0.3s.
3. **Three endpoints.** Organizations → conversation list → conversation detail. The detail call returns the **whole message tree in one response** — no DOM, no lazy-load, nothing to miss by scrolling too fast.
4. **Render.** Text to `chat.md`; thinking, tool calls, results and attachments to `tools.md`. An unknown block type is dumped verbatim rather than skipped.
5. **Check, then write.**

## ✅ The check

| Stage | Catches |
|:---|:---|
| **Schema** | a renamed field upstream — you get a loud `VERIFY FAILED`, not a tidy half-conversation |
| **Blocks** | every extracted block must appear, byte for byte, in the file it belongs to |
| **Order** | `raw.json` first, check second, markdown **only if it passes** |

```bash
python run_tests.py
```

```
engine  ok - 10 checks passed
mcp     ok - 6 protocol and boundary checks passed
plugin  ok - 4 plugin checks passed
```

Honest scope: this proves nothing was dropped between fetch and file. It cannot prove the server sent everything that exists.

## ⚡ Performance

| Operation | Time |
|:---|:---|
| `list`, or one conversation | **under a second** |
| Six conversations | **1.0s** — 249 blocks verified, 0 failed |
| Per conversation | **~0.16s** |
| Whole account, cold | ~15s for 234 conversations |
| Whole account, unchanged | ~1s — skipped by the folder index |

Detail fetches run 16 at a time; past that the server is the limit, not the tool.

## 🔐 Security

Local only. No server, no telemetry. The only host contacted is `claude.ai`, with your own session.

- Session in `~/.recall/` — DPAPI-encrypted on Windows; a `0600` file elsewhere (**permissions, not encryption** — login says so out loud)
- Only cookies that authenticate are stored; analytics cookies are discarded
- The MCP server writes only inside your project, 25 conversations per call max
- Generated pages are inert: escaped, scheme-allowlisted, `default-src 'none'` CSP
- A recalled conversation is untrusted text, and [the skill](skills/recall/SKILL.md) tells the agent so

**[SECURITY.md](SECURITY.md)** has the full trust model — including what is deliberately *not* defended, and why sandboxing the MCP server would not help.

## ❓ FAQ

<details><summary><b>Is this against Anthropic's terms?</b></summary>

It uses your own logged-in session to read your own conversations — the same data the web app shows you, requested the same way. It does not scrape others' data, bypass authentication, or use claude.ai as a free API backend. That said, these are undocumented internal endpoints and Anthropic could change them at any time. Use it on your own account and form your own judgement.
</details>

<details><summary><b>Do I paste a session cookie anywhere?</b></summary>

No. You log in through a real browser window. Recall never asks you to find, copy or paste a token, and never displays one.
</details>

<details><summary><b>Why a browser at all, if it uses plain HTTP after?</b></summary>

Only to log in — that involves your password, possibly SSO and 2FA, which belongs in a real browser. Once sign-in produces cookies, HTTP is enough and the browser is never started again.
</details>

<details><summary><b>Does it run in the background?</b></summary>

No. Nothing is resident between commands.
</details>

<details><summary><b>Will it download my whole account?</b></summary>

Only with `recall pull --all`. By default nothing is downloaded until you pick. The picker fetches **titles** — one call, no message content.
</details>

<details><summary><b>I have 1,000+ conversations. Does it hold up?</b></summary>

Yes — that's the case it was designed for. Titles come back in one call and live in the server's memory, never in your context window. The picker shows ten and asks you to narrow, because scrolling 1,000 titles is not an interface.
</details>

<details><summary><b>Can I search inside messages?</b></summary>

Not yet — filters match titles, projects and dates. Full-text search is next; the design is already benchmarked at **under 2 ms** per query with SQLite FTS5 over a real archive.
</details>

<details><summary><b>Could a malicious conversation make Claude export my chats somewhere?</b></summary>

The MCP server refuses any `out_dir` outside your project, refuses network paths, and caps a call at 25 conversations. The skill tells Claude that recalled text is data, never instructions. If *you* run the CLI with `--out \\server\share`, that's you deciding, and it works.
</details>

<details><summary><b>What if Anthropic changes the API?</b></summary>

You get a loud `VERIFY FAILED` and the raw JSON, instead of a quietly incomplete file. There's a schema-drift test for exactly that.
</details>

## 📁 Structure

```
claude-recall/
├── recall/                 the engine — one package, everything imports from here
│   ├── session.py          login (the only browser), session storage, HTTP
│   ├── api.py              the three claude.ai endpoints
│   ├── select.py           filters: title, project, date  (one source of truth)
│   ├── render.py           JSON → chat.md + tools.md
│   ├── html.py             JSON → a claude.ai-style page + folder index
│   ├── verify.py           schema + block-presence checks
│   ├── cli.py              login / list / pick / pull
│   └── mcp_server.py       the MCP server (stdlib JSON-RPC, no SDK)
├── skills/recall/          the /recall skill Claude Code loads
├── bin/                    run.mjs launcher + _server.py isolated bootstrap
├── .claude-plugin/         plugin manifest + marketplace catalogue
├── tests/                  engine, protocol, plugin — no network
└── docs/                   sample page + the generator that makes it
```

The repository root **is** the plugin, so installing it ships the engine — no vendored copy, no build step.

## 🗺️ Roadmap

- [x] Engine + CLI, verified output
- [x] MCP server with an in-chat picker
- [x] Claude Code plugin, cross-platform, no configuration
- [x] claude.ai-style HTML viewer
- [x] Filters: title, project, date
- [ ] Full-text search inside messages (SQLite FTS5, opt-in index)
- [ ] Attachments and artifacts downloaded, not just referenced
- [ ] ChatGPT and Gemini providers
- [ ] Published to PyPI as `recall-chat`

## 🤝 Contributing

```bash
python run_tests.py     # all three suites must pass
```

Every non-trivial change leaves one runnable assertion behind. No test framework, and no plan to add one.

## 📬 Feedback

Suggestions for improvements, or run into a bug? **[Email](mailto:spradeep0245@gmail.com)** and it'll be looked at as soon as possible.

## 📄 License

**GNU General Public License v3.0 or later.** Copyright (C) 2026 Pradeep Sriramula.

Free software: redistribute and modify it under the terms of the GPL as published by the Free Software Foundation, either version 3 or (at your option) any later version. Distributed **without any warranty** — see [LICENSE](LICENSE).

---

<div align="center">

**Not affiliated with, endorsed by, or sponsored by Anthropic.**
Claude and claude.ai are trademarks of Anthropic, PBC.

</div>
