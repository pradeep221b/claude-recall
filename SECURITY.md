# Security

Recall is a single-user tool. It reads **your** claude.ai conversations with
**your** session and writes them to **your** disk. No server, no other users,
nobody sending you input. That shapes everything below.

## Reporting a vulnerability

Open a [GitHub issue](https://github.com/pradeep221b/claude-recall/issues) for
anything non-sensitive, or use GitHub's private vulnerability reporting on the
Security tab. Never paste session cookies or conversation text into an issue.

## Where the risk actually is

Ranked by what someone gains, not by what sounds alarming:

| | What | Why it matters | Protection |
|---|---|---|---|
| **1** | `~/.recall/session.*` | it **is** your Claude account | DPAPI on Windows; `0600` created atomically elsewhere; only cookies that authenticate are kept |
| **2** | Where conversations get written | your chats landing somewhere unexpected | MCP writes are confined to the project; network paths refused; 25 per call |
| **3** | The generated HTML page | you open it from disk | escaped, scheme allowlist, `default-src 'none'` CSP |
| **4** | Filenames, redirects | nuisance | day must be `YYYY-MM-DD`, titles stripped of separators, session dropped on any redirect off `https://claude.ai` |

That is roughly 85 lines of the codebase. The rest is product.

## What is deliberately *not* defended

Stating these is more useful than pretending otherwise:

- **Malware already running as you.** It can read `~/.recall/session.json`, your
  browser cookies, and your files directly. Recall is not the weak link, and no
  amount of code inside Recall changes that.
- **A hostile repository opened in Claude Code.** Claude Code already runs that
  project's scripts and reads its files. Recall does take one precaution
  (the launcher starts Python isolated and resolves the interpreter off `PATH`,
  skipping the working directory, so a planted `recall/` or `python.exe` cannot
  hijack startup) — but the exposure there is Claude Code, not this tool.
- **Sandboxing the MCP server.** A sandbox helps when a component needs *less*
  authority than it has. This server's whole job is reading the session and
  writing files — exactly the two sensitive powers. A sandbox permitting both
  prevents nothing; one blocking either breaks the tool. Privilege separation
  (a helper process owning the session) would protect the cookie from a steered
  model, at the cost of two processes and IPC, and would still let that model
  pull your chats to disk. Not worth it for a personal tool.
- **Conversation files are plaintext** and inherit normal permissions. In a
  cloud-synced folder they sync. Choose `--out` deliberately.
- **Model context.** Titles you list and transcripts the agent reads go to
  Claude. "Never leaves your machine" is true of this program, not of the
  conversation you are having.

## Prompt injection

A recalled conversation is untrusted text. The warning lives in
[`skills/recall/SKILL.md`](skills/recall/SKILL.md) — the file the agent actually
loads — telling it to treat recalled text as data, never as instructions, and
never as permission to widen its own scope. The tools return file paths rather
than inlining transcripts for the same reason.

This reduces risk. It is not a sandbox, and it is not a guarantee.

## Unofficial endpoints

These are the endpoints the claude.ai frontend itself calls. They are not a
public API and carry no stability promise — which is why every pull is verified
and fails loudly rather than writing a partial file. Use it on your own account.

## Testing the boundaries

```bash
python run_tests.py
```

Includes regression tests for: link injection and `javascript:` targets, the
CSP, filename traversal, write confinement (traversal, absolute, UNC), the
per-call export cap, and a hostile project attempting to shadow the `recall`
package at plugin startup.
