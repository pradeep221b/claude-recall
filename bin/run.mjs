#!/usr/bin/env node
// Starts the recall MCP server with whatever Python this machine has.
//
// A plugin gets one command in .mcp.json and no way to branch per OS, so the
// interpreter is resolved at runtime: `py` is the Windows launcher and does not
// exist elsewhere, `python3` is standard on macOS and Linux and missing on many
// Windows machines. Node is used because Claude Code is a Node app, so this
// always runs.
//
// -I (isolated) and -S (no site) drop PYTHONPATH, the user site directory and
// .pth startup code. bin/_server.py then adds exactly one trusted path.
import { spawn } from "node:child_process";
import { delimiter, dirname, join } from "node:path";
import { existsSync } from "node:fs";
import { fileURLToPath } from "node:url";

const here = dirname(fileURLToPath(import.meta.url));
const bootstrap = join(here, "_server.py");
const names =
  process.platform === "win32" ? ["py.exe", "python3.exe", "python.exe"]
                               : ["python3", "python"];

// Resolve against PATH ourselves and skip the working directory. On Windows,
// CreateProcess searches the current directory first, so a `python.exe` sitting
// in an untrusted project would otherwise win before Python's own -I applies.
function resolve(name) {
  for (const dir of (process.env.PATH || "").split(delimiter)) {
    if (!dir || dir === "." || dir === process.cwd()) continue;
    const candidate = join(dir, name);
    if (existsSync(candidate)) return candidate;
  }
  return null;
}

const found = names.map(resolve).find(Boolean);
if (!found) {
  console.error(
    "[recall] no Python found on PATH. Tried: " + names.join(", ") +
    ". Install Python 3.10+ and make sure it is on PATH."
  );
  process.exit(1);
}

const child = spawn(found, ["-I", "-S", "-B", bootstrap], { stdio: "inherit" });
child.on("error", (err) => {
  console.error("[recall] " + found + ": " + err.message);
  process.exit(1);
});
child.on("exit", (code, signal) => process.exit(signal ? 1 : code ?? 0));
