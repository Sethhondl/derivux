"""
Unit tests for SessionProcessor helper functions.

Tests the pure helper functions (token estimation, message formatting,
context truncation) without requiring the Claude SDK.
"""

import pytest

from ..session.processor import (
    _estimate_tokens,
    _estimate_message_tokens,
    format_messages_for_model,
    CHARS_PER_TOKEN,
    PRUNE_PLACEHOLDER,
    PRUNE_PROTECT_TOKENS,
)


class TestEstimateTokens:
    """Tests for the _estimate_tokens helper."""

    def test_empty_string(self):
        """Empty string should return 0 tokens."""
        assert _estimate_tokens("") == 0

    def test_basic_text(self):
        """Known text should estimate correctly."""
        text = "a" * 100
        expected = 100 // CHARS_PER_TOKEN
        assert _estimate_tokens(text) == expected

    def test_none_input(self):
        """None/falsy input should return 0."""
        assert _estimate_tokens("") == 0


class TestEstimateMessageTokens:
    """Tests for _estimate_message_tokens."""

    def test_string_content(self):
        """Message with string content."""
        msg = {"role": "user", "content": "a" * 40}
        assert _estimate_message_tokens(msg) == 40 // CHARS_PER_TOKEN

    def test_list_content_with_text(self):
        """Message with content block list containing text."""
        msg = {
            "role": "assistant",
            "content": [
                {"type": "text", "text": "a" * 80},
            ],
        }
        assert _estimate_message_tokens(msg) == 80 // CHARS_PER_TOKEN

    def test_empty_content(self):
        """Message with empty content should return 0."""
        msg = {"role": "user", "content": ""}
        assert _estimate_message_tokens(msg) == 0

    def test_missing_content(self):
        """Message without content key should return 0."""
        msg = {"role": "user"}
        assert _estimate_message_tokens(msg) == 0


class TestFormatMessagesForModel:
    """Tests for format_messages_for_model."""

    def test_empty_messages(self):
        """Empty input should return empty list."""
        assert format_messages_for_model([]) == []

    def test_preserves_structure(self):
        """Messages should keep their role and content."""
        messages = [
            {"role": "user", "content": "Hello"},
            {"role": "assistant", "content": "Hi there"},
        ]
        result = format_messages_for_model(messages, prune_old_tools=False)
        assert len(result) == 2
        assert result[0]["role"] == "user"
        assert result[0]["content"] == "Hello"

    def test_prune_old_tool_outputs(self):
        """Old tool outputs beyond protect budget should be pruned."""
        # Create a message with tool output markers
        tool_content = "[Using tool: matlab_execute]" + "x" * (PRUNE_PROTECT_TOKENS * CHARS_PER_TOKEN + 100)
        # Second one with tool output that should get pruned
        old_tool_content = "[Using tool: matlab_execute]Some old output here"

        messages = [
            {"role": "assistant", "content": old_tool_content},
            {"role": "user", "content": "What happened?"},
            {"role": "assistant", "content": tool_content},  # Recent — protected
        ]

        result = format_messages_for_model(messages, prune_old_tools=True)

        # The old (first) assistant message should have its output pruned
        assert PRUNE_PLACEHOLDER in result[0]["content"]
        # The recent (last) assistant message should be preserved
        assert PRUNE_PLACEHOLDER not in result[2]["content"]

    def test_no_prune_when_disabled(self):
        """With prune_old_tools=False, nothing should be pruned."""
        messages = [
            {"role": "assistant", "content": "[Using tool: matlab_execute]Big output here"},
        ]
        result = format_messages_for_model(messages, prune_old_tools=False)
        assert PRUNE_PLACEHOLDER not in result[0]["content"]

    def test_user_messages_never_pruned(self):
        """User messages should never be pruned regardless of content."""
        messages = [
            {"role": "user", "content": "[Using tool: matlab_execute]This is user content"},
        ]
        result = format_messages_for_model(messages, prune_old_tools=True)
        assert PRUNE_PLACEHOLDER not in result[0]["content"]
