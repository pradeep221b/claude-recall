#!/usr/bin/env python3
"""Render sample/ from a made-up conversation.

Deliberately synthetic: the sample page is committed so anyone can see the look
without a real conversation - and nobody's private chat ends up in the repo.

    py make_sample.py
"""
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))

from recall import html  # noqa: E402

CONV = {
    "uuid": "00000000-0000-4000-8000-000000000000",
    "name": "Designing the cache invalidation strategy",
    "created_at": "2026-07-28T15:06:15.000000Z",
    "updated_at": "2026-07-28T17:18:45.000000Z",
    "chat_messages": [
        {"sender": "human", "created_at": "2026-07-28T15:06:16.000000Z",
         "content": [{"type": "text", "text":
                      "Our read-through cache serves stale prices after a bulk "
                      "import. Every row is written in one transaction, then the "
                      "cache keeps answering with the old values for the full TTL. "
                      "What are my options?"}]},
        {"sender": "assistant", "created_at": "2026-07-28T15:06:38.000000Z",
         "content": [
             {"type": "thinking", "thinking":
              "They have a write-behind invalidation gap. The bulk import bypasses "
              "the code path that evicts keys, so the cache never learns. Worth "
              "laying out the three standard answers and being clear about which "
              "one survives a partial failure."},
             {"type": "tool_use", "name": "web_search",
              "input": {"query": "cache invalidation bulk import stale reads"}},
             {"type": "tool_result", "name": "web_search",
              "content": [{"title": "Cache invalidation patterns",
                           "url": "https://example.com/patterns"}]},
             {"type": "text", "text":
              "Three options, in the order I would try them.\n\n"
              "## 1. Evict on write\n\n"
              "The import already knows every key it touched. Publish them:\n\n"
              "```python\nwith transaction.atomic():\n"
              "    touched = bulk_upsert(rows)\n"
              "cache.delete_many(key(r) for r in touched)\n```\n\n"
              "Note the `delete_many` sits *outside* the transaction - evicting "
              "before commit races the readers.\n\n"
              "## 2. Version the namespace\n\n"
              "Keep a counter in the key prefix. Bump it once and every old entry "
              "becomes unreachable at the same instant:\n\n"
              "| approach | invalidation cost | risk |\n"
              "|---|---|---|\n"
              "| evict on write | O(rows touched) | a missed key stays stale |\n"
              "| version prefix | O(1) | whole namespace goes cold at once |\n"
              "| short TTL | free | still stale, just briefly |\n\n"
              "## 3. Shorten the TTL\n\n"
              "The lazy answer, and sometimes the right one. If a minute of "
              "staleness is tolerable, **do this and stop here** - it is one "
              "config line and nothing to keep correct.\n\n"
              "> The dangerous option is the one that looks correct and is only "
              "correct when nothing fails midway.\n\n"
              "- Evict-on-write is exact but needs the import to never miss a key\n"
              "- Version bumps are atomic but stampede the database afterwards\n"
              "- TTL trades correctness for having nothing to maintain\n\n"
              "See [the patterns writeup](https://example.com/patterns) for the "
              "stampede-control side of option 2."}]},
        {"sender": "human", "created_at": "2026-07-28T17:18:28.000000Z",
         "content": [{"type": "text", "text":
                      "Version prefix it is. What does the stampede look like when "
                      "the whole namespace goes cold at 9am?"}]},
    ],
}

if __name__ == "__main__":
    out = HERE / "sample"
    out.mkdir(exist_ok=True)
    (out / "conversation.html").write_text(html.to_html(CONV), encoding="utf-8")
    (out / "index.html").write_text(html.index_html([
        {"title": CONV["name"], "date": "2026-07-28", "messages": 3,
         "file": "conversation.html"},
        {"title": "Debouncing a file watcher", "date": "2026-07-27",
         "messages": 4, "file": "conversation.html"},
    ], "sample"), encoding="utf-8")
    print("wrote", out / "conversation.html")
    print("wrote", out / "index.html")
