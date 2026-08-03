"""Proof that the markdown holds everything the server sent.

Two checks, run on every pull before a single .md file is written:

  schema   - the fields we depend on are still there. If Anthropic renames
             something, this fails loudly instead of quietly writing a file
             that is missing half a conversation.
  lossless - every block parts() found is present, byte for byte, in the file
             it was routed to.

A failure keeps raw.json and writes no markdown. Never a half-empty file.
"""
from .render import parts

REQUIRED_MSG_FIELDS = ("sender",)


class VerifyError(Exception):
    """Output does not match the source. Do not trust it."""


def check_schema(conv):
    if not isinstance(conv, dict):
        raise VerifyError("conversation is not an object - endpoint changed?")
    msgs = conv.get("chat_messages")
    if not isinstance(msgs, list) or not msgs:
        raise VerifyError("no chat_messages[] in response - endpoint changed?")
    for i, msg in enumerate(msgs, 1):
        for field in REQUIRED_MSG_FIELDS:
            if field not in msg:
                raise VerifyError("message %d has no '%s' - endpoint changed?"
                                  % (i, field))
        if not isinstance(msg.get("content"), list) and not msg.get("text"):
            raise VerifyError("message %d has neither content[] nor text" % i)


def check_lossless(conv, chat_md, tools_md):
    """Every extracted block must appear in its destination file."""
    docs = {"chat": chat_md, "tools": tools_md}
    blocks = missing = 0
    for turn, msg in enumerate(conv.get("chat_messages") or [], 1):
        for dest, label, payload in parts(msg):
            blocks += 1
            if payload not in docs[dest]:
                missing += 1
                raise VerifyError(
                    "turn %d, block '%s' (%d chars) did not reach %s.md"
                    % (turn, label, len(payload), dest))
    if blocks == 0:
        raise VerifyError("nothing was extracted from %d messages"
                          % len(conv.get("chat_messages") or []))
    return {"blocks": blocks, "missing": missing}


def check(conv, chat_md, tools_md):
    check_schema(conv)
    return check_lossless(conv, chat_md, tools_md)
