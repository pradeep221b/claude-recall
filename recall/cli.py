"""recall - pull claude.ai conversations to markdown.

  recall login              sign in once (browser opens)
  recall pick               interactive: newest 10, type a word to search
  recall list [-n 30] [-q docker] [-p "Project"] [--on 2026-07-27]
  recall pull 1 3 7         numbers from the last list
  recall pull <url|id>      or straight from a chat URL
  recall pull --last        newest conversation
  recall pull --all         every conversation in the account
  recall pull --on 2026-07-27 --all      everything from one day
"""
import argparse
import json
import sys
import time

from . import api, render, select, verify
from . import html as page
from .api import UUID_RE
from .session import LAST_LIST, NotLoggedIn, ProfileBusy, login


def _dates(args):
    """--on / --since / --until -> (since, until). Exits on an unreadable date."""
    given = {"--on": getattr(args, "on", None), "--since": getattr(args, "since", None),
             "--until": getattr(args, "until", None)}
    parsed = {}
    for flag, text in given.items():
        if text:
            day = select.parse_date(text)
            if day is None:
                sys.exit("cannot read %s %r - use YYYY-MM-DD, 'today' or 'yesterday'"
                         % (flag, text))
            parsed[flag] = day
    if "--on" in parsed:
        return parsed["--on"], parsed["--on"]
    return parsed.get("--since"), parsed.get("--until")


def _add_filters(parser):
    parser.add_argument("-q", "--query", help="filter on title text")
    parser.add_argument("-p", "--project", help="filter on project name")
    parser.add_argument("--on", help="one day: YYYY-MM-DD, 'today', 'yesterday'")
    parser.add_argument("--since", help="from this day onwards")
    parser.add_argument("--until", help="up to this day")


def _save_list(items):
    LAST_LIST.parent.mkdir(parents=True, exist_ok=True)
    LAST_LIST.write_text(json.dumps(
        [{"uuid": it["uuid"], "name": it.get("name") or "untitled"} for it in items],
        ensure_ascii=False), encoding="utf-8")


def _load_list():
    if not LAST_LIST.exists():
        sys.exit("no saved list - run: recall list")
    return json.loads(LAST_LIST.read_text(encoding="utf-8"))


def cmd_list(args):
    since, until = _dates(args)
    filtering = any((args.query, args.project, since, until))
    org = api.org_uuid()
    # Filtered? pull the whole list so the numbers are global and nothing is
    # missed further down the account. Unfiltered, the newest N is the answer.
    items = api.list_conversations(org, 100000 if filtering else args.number)
    _save_list(items)
    rows = select.rows(items, args.query, args.project, since, until)
    for n, it in rows[: args.number]:
        print("%4d  %s" % (n, select.label(it)))
    if not rows:
        print("(nothing matches %s)" % select.describe(args.query, args.project,
                                                       since, until))
    elif len(rows) > args.number:
        print("... %d more match. -n to show them, or narrow the filter."
              % (len(rows) - args.number))


def _resolve(targets):
    """CLI arguments -> conversation uuids."""
    ids, saved = [], None
    for t in targets:
        found = UUID_RE.search(t)
        if found:
            ids.append(found.group(0))
        elif t.isdigit():
            saved = saved or _load_list()
            n = int(t)
            if not 1 <= n <= len(saved):
                sys.exit("number %d is not in the last list (1-%d)" % (n, len(saved)))
            ids.append(saved[n - 1]["uuid"])
        else:
            sys.exit("cannot read '%s' - expected a list number, chat URL or id" % t)
    return ids


def _write(conv, outdir, want_html=True):
    """raw.json first (never lose the pull), verify, then markdown, then page."""
    outdir.mkdir(parents=True, exist_ok=True)
    stem = render.unique_stem(outdir, conv)
    raw = outdir / (stem + ".raw.json")
    # ponytail: compact, not indent=2. It is a machine-readable backup and
    # pretty-printing 200+ conversations costs seconds and ~30% more disk.
    # `py -m json.tool file.raw.json` when a human needs to read one.
    raw.write_text(json.dumps(conv, ensure_ascii=False), encoding="utf-8")

    chat_md, tools_md = render.to_markdown(conv)
    stats = verify.check(conv, chat_md, tools_md)  # raises before anything is written
    (outdir / (stem + ".md")).write_text(chat_md, encoding="utf-8")
    (outdir / (stem + ".tools.md")).write_text(tools_md, encoding="utf-8")
    if want_html:
        (outdir / (stem + ".html")).write_text(page.to_html(conv), encoding="utf-8")
    meta = {"updated": conv.get("updated_at"), "title": conv.get("name") or "untitled",
            "date": render.clean_iso(conv.get("created_at"))[:10],
            "messages": len(conv.get("chat_messages") or []), "file": stem + ".html"}
    return stem, stats["blocks"], meta


def _index(outdir):
    """What this folder already holds, {uuid: meta}. Travels with the folder."""
    f = outdir / ".recall-index.json"
    if f.exists():
        return f, json.loads(f.read_text(encoding="utf-8"))
    return f, {}


def _updated(entry):
    """Index entries were plain updated_at strings before the viewer landed."""
    return entry.get("updated") if isinstance(entry, dict) else entry


def _write_index_page(outdir, index):
    entries = [e for e in index.values() if isinstance(e, dict) and e.get("file")]
    if not entries:
        return
    entries.sort(key=lambda e: e.get("date") or "", reverse=True)
    (outdir / "index.html").write_text(
        page.index_html(entries, outdir.resolve().name), encoding="utf-8")


def cmd_pull(args):
    started = time.time()
    index_file, index = _index(args.out)
    skipped = 0
    since, until = _dates(args)
    filtering = any((args.query, args.project, since, until))
    org = api.org_uuid()
    if args.all or args.last or filtering:
        items = api.list_conversations(org, 1 if args.last else 100000)
        if not items:
            sys.exit("no conversations found")
        _save_list(items)
        wanted = [it for _, it in select.rows(items, args.query, args.project,
                                              since, until)]
        if filtering and not wanted:
            sys.exit("nothing matches %s" % select.describe(args.query, args.project,
                                                            since, until))
        fresh = [it for it in wanted
                 if args.force
                 or _updated(index.get(it["uuid"])) != it.get("updated_at")]
        skipped = len(wanted) - len(fresh)
        ids = [it["uuid"] for it in fresh]
    else:
        ids = _resolve(args.targets)  # asked for by name: always re-pull
    print("pulling %d conversation(s)%s -> %s"
          % (len(ids), " (%d unchanged, skipped)" % skipped if skipped else "",
             args.out))
    if not ids:
        print("nothing new.")
        return

    done = blocks = failed = empty = 0
    for uuid, conv in api.get_conversations(org, ids):
        if conv is None:      # a chat with no messages, not an error
            empty += 1
            continue
        try:
            stem, n, meta = _write(conv, args.out, want_html=not args.no_html)
        except verify.VerifyError as e:
            failed += 1
            print("  FAILED %s: %s" % (uuid, e))
            continue
        done += 1
        blocks += n
        index[uuid] = meta
        if len(ids) > 5:  # a big run gets a progress line, not a wall of text
            print("  [%d/%d] %s" % (done + failed, len(ids), stem), flush=True)
        else:
            print("  %s.md  (%d messages, %d blocks verified)"
                  % (stem, len(conv.get("chat_messages") or []), n))

    if done:
        index_file.write_text(json.dumps(index, ensure_ascii=False), encoding="utf-8")
        if not args.no_html:
            _write_index_page(args.out, index)
    elapsed = time.time() - started
    print("\n%d conversations, %d blocks verified, %d failed%s in %.1fs (%.2fs each)"
          % (done, blocks, failed,
             ", %d empty skipped" % empty if empty else "",
             elapsed, elapsed / max(done + failed, 1)))
    if done and not args.no_html:
        print("read them: %s" % (args.out / "index.html").resolve().as_uri())
    if failed:
        sys.exit("%d conversation(s) failed verification - raw.json kept for those" % failed)


PICK_ROWS = 10          # rows on screen at once; past that, you type a search


def cmd_pick(args):
    """Terminal picker: newest 10, type a word to search, numbers to pull.

    ponytail: a prompt loop, not curses. Ten rows never need scrolling, and
    scrolling was the only thing curses would have bought - at the price of a
    Windows/POSIX keyboard branch. Add it when a list has to be longer than a
    screen, which this design says it never should.
    """
    since, until = _dates(args)
    org = api.org_uuid()
    items = api.list_conversations(org, 100000)
    _save_list(items)
    query, project, chosen = args.query, args.project, []
    while True:
        rows = select.rows(items, query, project, since, until)
        shown = rows[:PICK_ROWS]
        print("\n%s - %d of %d%s" % (
            select.describe(query, project, since, until), len(shown), len(rows),
            "" if len(rows) <= PICK_ROWS else "  (type a word to narrow)"))
        for n, it in shown:
            print(" [%s] %4d  %s" % ("x" if n in chosen else " ", n, select.label(it)))
        if not shown:
            print("  (nothing matches - type another word, or blank to reset)")
        answer = input("\nnumbers to pull, word to search, 'p:name' for a project, "
                       "'d:2026-07-27' for a day, blank to reset, 'q' to quit: "
                       ).strip().lstrip("﻿")
        if answer.lower() == "q":
            return
        if not answer:
            query, project, since, until, chosen = None, None, None, None, []
            continue
        if answer.lower().startswith("p:"):
            project = answer[2:].strip() or None
            continue
        if answer.lower().startswith("d:"):
            day = select.parse_date(answer[2:].strip())
            if day is None:
                print("  cannot read that date - use YYYY-MM-DD, today, yesterday")
            else:
                since = until = day
            continue
        if all(part.isdigit() for part in answer.replace(",", " ").split()):
            wanted = [int(p) for p in answer.replace(",", " ").split()]
            bad = [n for n in wanted if not 1 <= n <= len(items)]
            if bad:
                print("  out of range: %s" % bad)
                continue
            chosen = wanted
            break
        query = answer

    if not chosen:
        return
    ids = [items[n - 1]["uuid"] for n in chosen]
    print("\npulling %d -> %s" % (len(ids), args.out))
    empty = 0
    index_file, index = _index(args.out)
    for uuid, conv in api.get_conversations(org, ids):
        stem, n, meta = _write(conv, args.out, want_html=not args.no_html)
        index[uuid] = meta
        print("  %s  (%d blocks verified)" % (stem, n))
    index_file.write_text(json.dumps(index, ensure_ascii=False), encoding="utf-8")
    if not args.no_html:
        _write_index_page(args.out, index)
        print("read them: %s" % (args.out / "index.html").resolve().as_uri())


def main():
    from pathlib import Path

    ap = argparse.ArgumentParser(prog="recall", description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)
    sub.add_parser("login", help="sign in to claude.ai (one time)")

    p_list = sub.add_parser("list", help="list your conversations, newest first")
    p_list.add_argument("-n", "--number", type=int, default=30)
    _add_filters(p_list)

    p_pick = sub.add_parser("pick", help="interactive picker: newest 10, or search")
    p_pick.add_argument("--out", type=Path, default=Path("chats"))
    p_pick.add_argument("--no-html", action="store_true")
    _add_filters(p_pick)

    p_pull = sub.add_parser("pull", help="save conversations as markdown")
    p_pull.add_argument("targets", nargs="*", help="list numbers, chat URLs or ids")
    p_pull.add_argument("--last", action="store_true", help="newest conversation")
    p_pull.add_argument("--all", action="store_true", help="every conversation")
    p_pull.add_argument("--force", action="store_true",
                        help="re-pull even if unchanged since last time")
    p_pull.add_argument("--no-html", action="store_true",
                        help="markdown only, skip the readable page")
    p_pull.add_argument("--out", type=Path, default=Path("chats"))
    _add_filters(p_pull)

    args = ap.parse_args()
    if (args.cmd == "pull" and not args.targets and not args.last and not args.all
            and not any((args.query, args.project, args.on, args.since, args.until))):
        p_pull.error("give list numbers / URLs, --last / --all, or a filter "
                     "(-q, -p, --on, --since, --until)")
    try:
        if args.cmd == "login":
            login()
        elif args.cmd == "list":
            cmd_list(args)
        elif args.cmd == "pick":
            cmd_pick(args)
        else:
            cmd_pull(args)
    except ProfileBusy as e:
        sys.exit(str(e))
    except NotLoggedIn as e:
        sys.exit("not signed in (%s)\nrun: recall login" % e)
    except verify.VerifyError as e:
        sys.exit("VERIFY FAILED: %s\nraw.json was kept, no markdown written." % e)


if __name__ == "__main__":
    main()
