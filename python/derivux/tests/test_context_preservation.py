"""
Tests for context preservation between agent switches.

These tests verify the OpenCode-inspired two-tier context management:
1. Tool output pruning (Tier 1)
2. Overflow truncation (Tier 2)
"""

import sys
import os

# Add parent directory to path for imports
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.dirname(__file__))))

import unittest
from derivux.session.processor import (
    format_messages_for_model,
    format_messages_as_context,
    truncate_context_if_needed,
    _estimate_tokens,
    _estimate_message_tokens,
    _prune_tool_output,
    PRUNE_PLACEHOLDER,
    PRUNE_PROTECT_TOKENS,
    CONTEXT_INJECTION_LIMIT,
)


class TestTokenEstimation(unittest.TestCase):
    """Tests for token estimation functions."""

    def test_estimate_tokens_empty(self):
        """Empty string should return 0 tokens."""
        self.assertEqual(_estimate_tokens(""), 0)

    def test_estimate_tokens_simple(self):
        """Simple text should estimate correctly."""
        # 20 characters / 4 chars per token = 5 tokens
        self.assertEqual(_estimate_tokens("This is twenty chars"), 5)

    def test_estimate_message_tokens_string_content(self):
        """Message with string content should estimate correctly."""
        msg = {"role": "user", "content": "Hello world!"}
        # 12 characters / 4 = 3 tokens
        self.assertEqual(_estimate_message_tokens(msg), 3)

    def test_estimate_message_tokens_empty(self):
        """Message with empty content should return 0."""
        msg = {"role": "user", "content": ""}
        self.assertEqual(_estimate_message_tokens(msg), 0)


class TestToolOutputPruning(unittest.TestCase):
    """Tests for tool output pruning (Tier 1)."""

    def test_prune_tool_output_with_output(self):
        """Tool output should be replaced with placeholder."""
        content = "[Using tool: matlab_run]\nThis is the output of the tool\nMore output"
        pruned = _prune_tool_output(content)
        self.assertIn("[Using tool: matlab_run]", pruned)
        self.assertIn(PRUNE_PLACEHOLDER, pruned)
        self.assertNotIn("This is the output of the tool", pruned)

    def test_prune_tool_output_no_output(self):
        """Tool use without output should keep marker."""
        content = "[Using tool: matlab_run]"
        pruned = _prune_tool_output(content)
        self.assertEqual(pruned, content)

    def test_prune_tool_output_multiple_tools(self):
        """Multiple tool uses should all be handled."""
        content = "[Using tool: tool1]\nOutput 1[Using tool: tool2]\nOutput 2"
        pruned = _prune_tool_output(content)
        self.assertIn("[Using tool: tool1]", pruned)
        self.assertIn("[Using tool: tool2]", pruned)
        self.assertNotIn("Output 1", pruned)
        self.assertNotIn("Output 2", pruned)


class TestFormatMessagesForModel(unittest.TestCase):
    """Tests for message formatting with pruning."""

    def test_format_empty_messages(self):
        """Empty message list should return empty list."""
        result = format_messages_for_model([])
        self.assertEqual(result, [])

    def test_format_preserves_user_messages(self):
        """User messages should be preserved as-is."""
        messages = [
            {"role": "user", "content": "Hello"},
            {"role": "assistant", "content": "Hi there!"},
        ]
        result = format_messages_for_model(messages, prune_old_tools=False)
        self.assertEqual(len(result), 2)
        self.assertEqual(result[0]["role"], "user")
        self.assertEqual(result[0]["content"], "Hello")

    def test_format_preserves_recent_tool_outputs(self):
        """Recent tool outputs within protection budget should be preserved."""
        messages = [
            {"role": "user", "content": "Run code"},
            {"role": "assistant", "content": "[Using tool: matlab_run]\nOutput here"},
        ]
        result = format_messages_for_model(messages, prune_old_tools=True)
        # Should be preserved since it's within protection budget
        self.assertIn("Output here", result[1]["content"])


class TestFormatMessagesAsContext(unittest.TestCase):
    """Tests for formatting messages as context text."""

    def test_format_empty(self):
        """Empty messages should return empty string."""
        result = format_messages_as_context([])
        self.assertEqual(result, "")

    def test_format_user_message(self):
        """User messages should be formatted with prefix."""
        messages = [{"role": "user", "content": "Hello"}]
        result = format_messages_as_context(messages)
        self.assertIn("**User:** Hello", result)

    def test_format_assistant_message(self):
        """Assistant messages should be formatted with prefix."""
        messages = [{"role": "assistant", "content": "Hi!"}]
        result = format_messages_as_context(messages)
        self.assertIn("**Assistant:** Hi!", result)

    def test_format_truncates_long_assistant_messages(self):
        """Long assistant messages should be truncated."""
        long_content = "x" * 3000
        messages = [{"role": "assistant", "content": long_content}]
        result = format_messages_as_context(messages)
        self.assertIn("[truncated]", result)
        self.assertLess(len(result), 2500)


class TestContextTruncation(unittest.TestCase):
    """Tests for context overflow truncation (Tier 2)."""

    def test_truncate_within_limit(self):
        """Messages within limit should not be truncated."""
        messages = [
            {"role": "user", "content": "Hello"},
            {"role": "assistant", "content": "Hi!"},
        ]
        result, was_truncated = truncate_context_if_needed(messages, max_tokens=1000)
        self.assertEqual(len(result), 2)
        self.assertFalse(was_truncated)

    def test_truncate_empty(self):
        """Empty messages should return empty list."""
        result, was_truncated = truncate_context_if_needed([])
        self.assertEqual(result, [])
        self.assertFalse(was_truncated)

    def test_truncate_exceeds_limit(self):
        """Messages exceeding limit should be truncated."""
        # Create messages that exceed the limit
        messages = []
        for i in range(100):
            messages.append({"role": "user", "content": "x" * 1000})
            messages.append({"role": "assistant", "content": "y" * 1000})

        # Use a small limit to force truncation
        result, was_truncated = truncate_context_if_needed(messages, max_tokens=100)
        self.assertTrue(was_truncated)
        self.assertLess(len(result), len(messages))

    def test_truncate_preserves_most_recent(self):
        """Truncation should preserve most recent messages."""
        messages = [
            {"role": "user", "content": "First"},
            {"role": "assistant", "content": "x" * 1000},
            {"role": "user", "content": "Second"},
            {"role": "assistant", "content": "y" * 1000},
            {"role": "user", "content": "Third"},
            {"role": "assistant", "content": "Most recent!"},
        ]
        result, was_truncated = truncate_context_if_needed(messages, max_tokens=50)
        # Most recent should be preserved
        if was_truncated and len(result) > 0:
            self.assertEqual(result[-1]["content"], "Most recent!")


if __name__ == "__main__":
    unittest.main()
