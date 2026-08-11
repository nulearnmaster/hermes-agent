"""Deterministic final-response delivery for Buzz-managed ACP turns.

The Buzz ACP harness intentionally leaves channel delivery to ``buzz messages
send``.  This module provides a narrow fallback for a completed mention turn
when the model produced a final response but did not successfully invoke that
command itself.
"""

from __future__ import annotations

from dataclasses import dataclass
import json
import logging
import os
import re
import subprocess
from collections.abc import Mapping, Sequence
from typing import Any

logger = logging.getLogger(__name__)

_BUZZ_ENV_NAMES = ("BUZZ_PRIVATE_KEY", "BUZZ_AUTH_TAG", "BUZZ_RELAY_URL")
_CONTEXT_MARKER = "[Context]"
_MENTION_MARKER = "[Buzz event: @mention]"
_CHANNEL_RE = re.compile(
    r"^Channel:\s*.*?\(#([0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12})\)",
    re.IGNORECASE | re.MULTILINE,
)
_REPLY_TO_RE = re.compile(r"--reply-to\s+([0-9a-f]{64})\b", re.IGNORECASE)
_BUZZ_SEND_RE = re.compile(r"\bbuzz\s+messages\s+send\b", re.IGNORECASE)
_EXIT_ZERO_RE = re.compile(r"(?:\"?exit_code\"?\s*[:=]\s*0\b|exit\s+code\s*[:=]?\s*0\b)", re.IGNORECASE)
# This is an explicit, versioned containment superset rather than a dynamic
# ``str.splitlines()`` grammar. It contains LF, CR (and hence CRLF), VT, FF,
# FS/GS/RS, NEL, LS, and PS. Strict envelope approval below remains LF-only.
_CANDIDATE_LINE_BOUNDARY = r"(?:^|[\n\r\v\f\x1c-\x1e\x85\u2028\u2029])"
_EVENT_ID_LINE_RE = re.compile(
    _CANDIDATE_LINE_BOUNDARY + r"Event ID: [0-9a-f]{64}(?=[\n\r\v\f\x1c-\x1e\x85\u2028\u2029]|$)",
    re.IGNORECASE,
)
_CONTENT_LINE_RE = re.compile(_CANDIDATE_LINE_BOUNDARY + r"Content: ")
_TAGS_LINE_RE = re.compile(_CANDIDATE_LINE_BOUNDARY + r"Tags: \[")
_EVENT_ID_RE = re.compile(r"[0-9a-f]{64}\Z", re.IGNORECASE)
_EVENT_METADATA_LINE_RE = re.compile(
    r"(?P<name>[A-Z][A-Za-z0-9]*(?:[ _-][A-Za-z0-9]+)*): (?P<value>[^\x00-\x1f\x7f]+)\Z"
)
_EVENT_METADATA_RESERVED_NAMES = frozenset({"event id", "content", "tags", "parsed"})
_MAX_EVENT_METADATA_LINES = 32
_MAX_EVENT_METADATA_LINE_LENGTH = 4096
_CONTENT_HARNESS_ANCHOR_LINE_RE = re.compile(
    r"(?:\[Base\]|\[Buzz event:.*|Event ID: [0-9a-f]{64}|Content: .*|Tags: \[.*)\Z",
    re.IGNORECASE,
)


def _is_harness_candidate(prompt_text: str) -> bool:
    """Route possible Buzz envelopes into strict parsing, never raw fallback.

    A canonical envelope may begin at byte zero, but copied/quoted or damaged
    envelopes can carry arbitrary leading bytes and CR-only line endings. The
    frozen Event ID/Content/Tags skeleton is deliberately only a containment
    backstop: it does not approve a payload. A candidate that fails canonical
    parsing is withheld by the caller.
    """
    if prompt_text.startswith(("[Base]", "[Context]", "[Buzz event:")):
        return True
    return bool(
        _EVENT_ID_LINE_RE.search(prompt_text)
        and _CONTENT_LINE_RE.search(prompt_text)
        and _TAGS_LINE_RE.search(prompt_text)
    )


@dataclass(frozen=True)
class BuzzReplyTarget:
    """The exact Buzz channel/thread destination from a turn's final context."""

    channel_id: str
    reply_to: str


def extract_single_event_content(prompt_text: str) -> str | None:
    """Return retainable user text from one complete Buzz harness event.

    Ordinary user input is returned unchanged.  Text beginning with a harness
    containment anchor is eligible only when it contains exactly one complete
    ``[Buzz event: @mention]`` block with non-empty ``Content``; malformed or
    duplicated envelopes return ``None`` so callers can fail closed.
    """
    if not isinstance(prompt_text, str):
        return None

    if not _is_harness_candidate(prompt_text):
        return prompt_text

    # Candidate input is fail-closed.  Canonical approval below is LF-only;
    # this preserves any carriage return in the approved Content slice while
    # rejecting CRLF/CR-only transport structure.
    if not prompt_text.startswith(("[Base]\n", f"{_CONTEXT_MARKER}\n", _MENTION_MARKER + "\n")):
        return None

    event_matches = list(re.finditer(r"^\[Buzz event:.*$", prompt_text, re.MULTILINE))
    if len(event_matches) != 1:
        return None
    event_match = event_matches[0]
    if event_match.group(0) != _MENTION_MARKER:
        return None
    event_start = event_match.start()

    event_body = prompt_text[event_start + len(_MENTION_MARKER):]
    event_id_prefix = "\nEvent ID: "
    if not event_body.startswith(event_id_prefix):
        return None
    event_id_end = event_body.find("\n", len(event_id_prefix))
    if event_id_end < 0:
        return None
    event_id = event_body[len(event_id_prefix):event_id_end]
    if _EVENT_ID_RE.fullmatch(event_id) is None:
        return None

    # Buzz places transport metadata such as Channel/Kind/From/Time between
    # Event ID and Content. Accept bounded, unique, syntactically strict header
    # lines so future metadata additions do not silently disable retention.
    # Approval still stops only at an exact LF-anchored Content field.
    content_line_prefix = "Content: "
    metadata_names: set[str] = set()
    cursor = event_id_end + 1
    content_start = None
    for _ in range(_MAX_EVENT_METADATA_LINES + 1):
        line_end = event_body.find("\n", cursor)
        if line_end < 0:
            return None
        line = event_body[cursor:line_end]
        if line.startswith(content_line_prefix):
            content_start = (
                event_start
                + len(_MENTION_MARKER)
                + cursor
                + len(content_line_prefix)
            )
            break
        if len(metadata_names) >= _MAX_EVENT_METADATA_LINES:
            return None
        if len(line) > _MAX_EVENT_METADATA_LINE_LENGTH:
            return None
        metadata_match = _EVENT_METADATA_LINE_RE.fullmatch(line)
        if metadata_match is None:
            return None
        metadata_name = metadata_match.group("name").casefold()
        if (
            metadata_name in _EVENT_METADATA_RESERVED_NAMES
            or metadata_name in metadata_names
        ):
            return None
        metadata_names.add(metadata_name)
        cursor = line_end + 1

    if content_start is None:
        return None
    terminal_tags_start = None
    for match in re.finditer(r"^Tags: (\[.*)$", prompt_text[content_start:], re.MULTILINE):
        tags_start = content_start + match.start()
        tags_line = match.group(1)
        try:
            parsed_tags = json.loads(tags_line)
        except json.JSONDecodeError:
            continue
        if not isinstance(parsed_tags, list):
            continue

        # Use the last valid JSON-list Tags line. Buzz can append non-event
        # structural sections after Tags/Parsed during context compression.
        # Choosing the last candidate is also security-significant: an earlier
        # user-authored ``Tags: []`` remains inside ``content`` and is rejected
        # by the harness-anchor check below instead of truncating the payload.
        terminal_tags_start = tags_start

    if terminal_tags_start is None:
        return None
    if terminal_tags_start <= content_start or prompt_text[terminal_tags_start - 1] != "\n":
        return None
    content = prompt_text[content_start:terminal_tags_start - 1]
    if content.endswith("\r"):
        return None
    if any(_CONTENT_HARNESS_ANCHOR_LINE_RE.fullmatch(line) for line in content.split("\n")):
        return None
    return content if content.strip() else None


def parse_buzz_reply_target(prompt_text: str) -> BuzzReplyTarget | None:
    """Parse a reply target from the final ``[Context]`` block only.

    The broader prompt often contains instructional placeholder command lines;
    restricting parsing to its final context prevents those from becoming a
    publication destination.
    """
    if not isinstance(prompt_text, str):
        return None
    context_start = prompt_text.rfind(_CONTEXT_MARKER)
    if context_start < 0:
        return None
    context = prompt_text[context_start:]
    channel_match = _CHANNEL_RE.search(context)
    reply_match = _REPLY_TO_RE.search(context)
    if channel_match is None or reply_match is None:
        return None
    return BuzzReplyTarget(
        channel_id=channel_match.group(1).lower(),
        reply_to=reply_match.group(1).lower(),
    )


def _tool_call_command(tool_call: Mapping[str, Any]) -> str:
    function = tool_call.get("function")
    if not isinstance(function, Mapping):
        return ""
    if str(function.get("name") or "").strip() != "terminal":
        return ""
    arguments = function.get("arguments")
    if isinstance(arguments, str):
        try:
            arguments = json.loads(arguments)
        except json.JSONDecodeError:
            return ""
    if not isinstance(arguments, Mapping):
        return ""
    command = arguments.get("command")
    return command if isinstance(command, str) else ""


def _tool_result_succeeded(content: Any) -> bool:
    if not isinstance(content, str):
        return False
    try:
        parsed = json.loads(content)
    except json.JSONDecodeError:
        return bool(_EXIT_ZERO_RE.search(content))
    return isinstance(parsed, Mapping) and parsed.get("exit_code") == 0


def has_successful_buzz_send(turn_messages: Sequence[Mapping[str, Any]]) -> bool:
    """Return whether this turn successfully ran ``buzz messages send``.

    Tool invocations and their results are correlated by ``tool_call_id`` so a
    merely attempted or failed send does not suppress the fallback.
    """
    buzz_send_call_ids: set[str] = set()
    for message in turn_messages:
        if message.get("role") != "assistant":
            continue
        tool_calls = message.get("tool_calls")
        if not isinstance(tool_calls, list):
            continue
        for tool_call in tool_calls:
            if not isinstance(tool_call, Mapping):
                continue
            call_id = tool_call.get("id")
            if isinstance(call_id, str) and _BUZZ_SEND_RE.search(_tool_call_command(tool_call)):
                buzz_send_call_ids.add(call_id)

    return any(
        message.get("role") == "tool"
        and message.get("tool_call_id") in buzz_send_call_ids
        and _tool_result_succeeded(message.get("content"))
        for message in turn_messages
    )


def should_publish_buzz_fallback(
    *,
    final_response: str,
    prompt_text: str,
    turn_messages: Sequence[Mapping[str, Any]],
    environ: Mapping[str, str] | None = None,
) -> bool:
    """Return whether this completed turn meets all fallback preconditions."""
    environment = os.environ if environ is None else environ
    return bool(
        isinstance(final_response, str)
        and final_response.strip()
        and isinstance(prompt_text, str)
        and _MENTION_MARKER in prompt_text
        and all(str(environment.get(name) or "").strip() for name in _BUZZ_ENV_NAMES)
        and not has_successful_buzz_send(turn_messages)
    )


def publish_buzz_fallback(target: BuzzReplyTarget, final_response: str) -> str | None:
    """Post a final response through the Buzz CLI without invoking a shell.

    Returns the posted event ID when the CLI emits one; failures are logged and
    intentionally contained so ACP turn completion remains available.
    """
    try:
        completed = subprocess.run(
            [
                "buzz",
                "messages",
                "send",
                "--channel",
                target.channel_id,
                "--reply-to",
                target.reply_to,
                "--content",
                "-",
            ],
            input=final_response,
            text=True,
            capture_output=True,
            timeout=30,
            check=False,
        )
    except (OSError, subprocess.TimeoutExpired):
        logger.warning("buzz fallback publisher: send failed", exc_info=True)
        return None

    if completed.returncode != 0:
        logger.warning(
            "buzz fallback publisher: send exited %s: %s",
            completed.returncode,
            (completed.stderr or "").strip()[:500],
        )
        return None

    try:
        payload = json.loads(completed.stdout)
    except json.JSONDecodeError:
        logger.warning("buzz fallback publisher: send returned invalid JSON")
        return None
    event_id = payload.get("event_id") if isinstance(payload, Mapping) else None
    if not isinstance(event_id, str) or not event_id:
        logger.warning("buzz fallback publisher: send returned no event_id")
        return None
    logger.info("buzz fallback publisher: posted %s", event_id)
    return event_id


def maybe_publish_buzz_fallback(
    *,
    final_response: str,
    prompt_text: str,
    turn_messages: Sequence[Mapping[str, Any]],
) -> str | None:
    """Publish only a verified Buzz mention turn with no successful model send."""
    if not should_publish_buzz_fallback(
        final_response=final_response,
        prompt_text=prompt_text,
        turn_messages=turn_messages,
    ):
        return None
    target = parse_buzz_reply_target(prompt_text)
    if target is None:
        logger.warning("buzz fallback publisher: unable to parse channel or reply target")
        return None
    return publish_buzz_fallback(target, final_response)
