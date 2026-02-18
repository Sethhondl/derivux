"""
Unit tests for the DoomLoopState detector.

The doom loop detector prevents Claude from getting stuck repeating
the same failing tool call. It tracks a rolling window of hashed
tool calls and flags when the last N calls are identical.
"""

import pytest

from ..session.processor import DoomLoopState, DOOM_LOOP_THRESHOLD


class TestDoomLoopHash:
    """Tests for hash determinism and consistency."""

    def test_same_args_same_hash(self):
        """Identical tool calls should produce the same hash."""
        state = DoomLoopState()
        h1 = state._hash_tool_call("matlab_execute", {"code": "x = 1"})
        h2 = state._hash_tool_call("matlab_execute", {"code": "x = 1"})
        assert h1 == h2

    def test_different_args_different_hash(self):
        """Different tool calls should produce different hashes."""
        state = DoomLoopState()
        h1 = state._hash_tool_call("matlab_execute", {"code": "x = 1"})
        h2 = state._hash_tool_call("matlab_execute", {"code": "x = 2"})
        assert h1 != h2

    def test_different_tool_names_different_hash(self):
        """Same args but different tool names should produce different hashes."""
        state = DoomLoopState()
        h1 = state._hash_tool_call("matlab_execute", {"code": "x = 1"})
        h2 = state._hash_tool_call("matlab_plot", {"code": "x = 1"})
        assert h1 != h2

    def test_arg_order_independent(self):
        """Dict key order should not affect the hash (sort_keys=True)."""
        state = DoomLoopState()
        h1 = state._hash_tool_call("tool", {"a": 1, "b": 2})
        h2 = state._hash_tool_call("tool", {"b": 2, "a": 1})
        assert h1 == h2


class TestDoomLoopDetection:
    """Tests for loop detection behavior."""

    def test_below_threshold_no_loop(self):
        """Fewer than threshold identical calls should not trigger."""
        state = DoomLoopState()
        for i in range(DOOM_LOOP_THRESHOLD - 1):
            result = state.record_tool_call("tool", {"code": "x = 1"})
        assert result is False

    def test_at_threshold_identical_triggers(self):
        """Exactly threshold identical calls should trigger loop detection."""
        state = DoomLoopState()
        result = False
        for i in range(DOOM_LOOP_THRESHOLD):
            result = state.record_tool_call("tool", {"code": "x = 1"})
        assert result is True

    def test_interleaved_calls_no_loop(self):
        """Alternating between two different calls should not trigger."""
        state = DoomLoopState()
        results = []
        for i in range(10):
            r = state.record_tool_call("tool", {"code": f"x = {i % 2}"})
            results.append(r)
        assert not any(results)

    def test_different_calls_then_identical(self):
        """Varied calls followed by identical calls should trigger."""
        state = DoomLoopState()
        # Different calls
        state.record_tool_call("tool_a", {"x": 1})
        state.record_tool_call("tool_b", {"x": 2})

        # Now identical calls
        result = False
        for _ in range(DOOM_LOOP_THRESHOLD):
            result = state.record_tool_call("tool_c", {"x": 3})
        assert result is True


class TestDoomLoopState:
    """Tests for state tracking (clear, repetition count, last tool info)."""

    def test_clear_resets_state(self):
        """Clear should reset all history."""
        state = DoomLoopState()
        for _ in range(DOOM_LOOP_THRESHOLD - 1):
            state.record_tool_call("tool", {"code": "x = 1"})

        state.clear()

        # After clearing, same call should not trigger (starts fresh)
        result = state.record_tool_call("tool", {"code": "x = 1"})
        assert result is False
        assert state.get_repetition_count() == 1

    def test_repetition_count_tracks_consecutive(self):
        """get_repetition_count should return consecutive identical calls."""
        state = DoomLoopState()
        state.record_tool_call("tool", {"code": "a"})
        state.record_tool_call("tool", {"code": "b"})  # Different
        state.record_tool_call("tool", {"code": "c"})
        state.record_tool_call("tool", {"code": "c"})
        state.record_tool_call("tool", {"code": "c"})

        assert state.get_repetition_count() == 3

    def test_repetition_count_empty(self):
        """Empty history should return 0."""
        state = DoomLoopState()
        assert state.get_repetition_count() == 0

    def test_get_last_tool_info(self):
        """Last tool info should reflect most recent call."""
        state = DoomLoopState()
        state.record_tool_call("matlab_execute", {"code": "disp('hi')"})

        name, args = state.get_last_tool_info()
        assert name == "matlab_execute"
        assert args == {"code": "disp('hi')"}

    def test_custom_threshold(self):
        """Custom threshold should override default."""
        state = DoomLoopState(threshold=5)
        result = False
        for _ in range(4):
            result = state.record_tool_call("tool", {"x": 1})
        assert result is False

        result = state.record_tool_call("tool", {"x": 1})
        assert result is True
