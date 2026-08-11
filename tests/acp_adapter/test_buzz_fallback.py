"""Offline unit tests for the ACP-to-Buzz final-response fallback."""

from __future__ import annotations

import subprocess
from unittest.mock import patch

from acp_adapter.buzz_fallback import (
    BuzzReplyTarget,
    has_successful_buzz_send,
    parse_buzz_reply_target,
    publish_buzz_fallback,
    should_publish_buzz_fallback,
)


_REPLY_TO = "a" * 64
_CHANNEL = "d843e120-19e5-47f3-9aaf-515959531155"
_BUZZ_PROMPT = f"""[Base]
Buzz instructions.
[Context]
Scope: thread
Channel: 광고 엔진 (#{_CHANNEL})
IMPORTANT: For ordinary replies in this turn, use `--reply-to {_REPLY_TO}`.
[Buzz event: @mention]
Event ID: {'b' * 64}
"""


def test_parse_buzz_reply_target_uses_last_context_block():
    prompt = (
        "[Context]\nChannel: stale (#00000000-0000-0000-0000-000000000000)\n"
        "--reply-to " + "0" * 64 + "\n" + _BUZZ_PROMPT
    )

    assert parse_buzz_reply_target(prompt) == BuzzReplyTarget(
        channel_id=_CHANNEL,
        reply_to=_REPLY_TO,
    )


def test_parse_buzz_reply_target_rejects_incomplete_context():
    assert parse_buzz_reply_target("[Context]\nChannel: team (#not-a-uuid)\n") is None


def test_has_successful_buzz_send_requires_terminal_exit_zero():
    messages = [
        {
            "role": "assistant",
            "tool_calls": [
                {
                    "id": "call-1",
                    "function": {
                        "name": "terminal",
                        "arguments": '{"command":"buzz messages send --channel test --content -"}',
                    },
                }
            ],
        },
        {"role": "tool", "tool_call_id": "call-1", "content": '{"exit_code":0}'},
    ]

    assert has_successful_buzz_send(messages) is True
    messages[-1]["content"] = '{"exit_code":3}'
    assert has_successful_buzz_send(messages) is False


def test_should_publish_requires_buzz_env_mention_response_and_no_successful_send():
    env = {
        "BUZZ_PRIVATE_KEY": "private",
        "BUZZ_AUTH_TAG": "auth",
        "BUZZ_RELAY_URL": "wss://relay.example",
    }

    assert should_publish_buzz_fallback(
        final_response="답변",
        prompt_text=_BUZZ_PROMPT,
        turn_messages=[],
        environ=env,
    ) is True
    assert should_publish_buzz_fallback(
        final_response="답변",
        prompt_text=_BUZZ_PROMPT.replace("[Buzz event: @mention]", "[Buzz event]"),
        turn_messages=[],
        environ=env,
    ) is False
    assert should_publish_buzz_fallback(
        final_response="답변",
        prompt_text=_BUZZ_PROMPT,
        turn_messages=[
            {
                "role": "assistant",
                "tool_calls": [
                    {
                        "id": "sent",
                        "function": {
                            "name": "terminal",
                            "arguments": '{"command":"buzz messages send --content -"}',
                        },
                    }
                ],
            },
            {"role": "tool", "tool_call_id": "sent", "content": '{"exit_code":0}'},
        ],
        environ=env,
    ) is False


def test_publish_buzz_fallback_posts_to_parsed_thread_without_shell():
    target = BuzzReplyTarget(channel_id=_CHANNEL, reply_to=_REPLY_TO)
    completed = subprocess.CompletedProcess(
        args=[], returncode=0, stdout='{"event_id":"' + "c" * 64 + '"}', stderr=""
    )

    with patch("acp_adapter.buzz_fallback.subprocess.run", return_value=completed) as run:
        assert publish_buzz_fallback(target, "완료했습니다.") == "c" * 64

    run.assert_called_once_with(
        [
            "buzz",
            "messages",
            "send",
            "--channel",
            _CHANNEL,
            "--reply-to",
            _REPLY_TO,
            "--content",
            "-",
        ],
        input="완료했습니다.",
        text=True,
        capture_output=True,
        timeout=30,
        check=False,
    )
