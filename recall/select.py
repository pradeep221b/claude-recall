"""Choosing conversations out of the title list: text, project, date.

One filter for every caller - the CLI picker, `list`, and the MCP server all
run this, so a rule added here shows up in all three at once. Filtering is pure
metadata: the list endpoint already carries title, project and both timestamps,
so none of this costs a request or touches a transcript.
"""
import re
from datetime import date, datetime, timedelta
from functools import lru_cache

from .render import clean_iso


@lru_cache(maxsize=256)
def _WORD(word):
    """A query word has to start a word in the title - 'dock' finds 'docker',
    '7' does not find '17'. Anchoring only the front keeps prefix search, which
    is what people actually type; anchoring both ends would lose it."""
    return re.compile(r"(?<!\w)" + re.escape(word))


def parse_date(text):
    """'2026-07-27' -> date. 'today'/'yesterday' too. None if unreadable."""
    if not text:
        return None
    word = str(text).strip().lower()
    if word == "today":
        return date.today()
    if word == "yesterday":
        return date.today() - timedelta(days=1)
    try:
        return date.fromisoformat(word[:10])
    except ValueError:
        return None


def project_of(item):
    """Project name, or '' - the field is a dict on some conversations."""
    project = item.get("project")
    if isinstance(project, dict):
        return project.get("name") or ""
    return project or ""


def days_of(item):
    """(created_day, updated_day) as 'YYYY-MM-DD' strings, local time."""
    return (clean_iso(item.get("created_at"))[:10],
            clean_iso(item.get("updated_at"))[:10])


def matches(item, query=None, project=None, since=None, until=None):
    if query:
        # Every word, in any order. One substring meant "designed the skill"
        # missed "Skill design session" - and the model phrases a query the way
        # the user said it, not the way the title was auto-generated.
        # ponytail: no stemming, no fuzz. Titles are short; word order is the
        # only thing that actually differs.
        name = (item.get("name") or "").lower()
        if any(not _WORD(word).search(name) for word in str(query).lower().split()):
            return False
    if project and project.lower() not in project_of(item).lower():
        return False
    if since or until:
        # A conversation counts for a day if it was started OR touched that day.
        # Asking for "Monday" and missing the chat you began on Monday and
        # carried into Tuesday would be the wrong kind of precise.
        days = [d for d in days_of(item) if d]
        if not days:
            return False
        if since and max(days) < since.isoformat():
            return False
        if until and min(days) > until.isoformat():
            return False
    return True


def rows(items, query=None, project=None, since=None, until=None):
    """-> [(global_position, item)] keeping the newest-first numbering."""
    return [(n, it) for n, it in enumerate(items, 1)
            if matches(it, query, project, since, until)]


def describe(query=None, project=None, since=None, until=None):
    """Human label for what was asked, e.g. "matching 'rag' in Recall, on 2026-07-27"."""
    bits = []
    if query:
        bits.append("matching %r" % query)
    if project:
        bits.append("in project %r" % project)
    if since and until and since == until:
        bits.append("on %s" % since.isoformat())
    else:
        if since:
            bits.append("since %s" % since.isoformat())
        if until:
            bits.append("until %s" % until.isoformat())
    return ", ".join(bits) or "most recent"


def label(item, width=70):
    """One row's text: date, [project], title."""
    name = (item.get("name") or "untitled")[:width]
    project = project_of(item)
    return "%s  %s%s" % (clean_iso(item.get("updated_at"))[:10],
                         "[%s] " % project[:22] if project else "", name)
