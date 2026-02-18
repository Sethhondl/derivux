"""
Unit tests for the EventBus system.

Tests the dual-bus event system: subscribe, emit, unsubscribe,
wildcards, one-time handlers, and pause/replay.
"""

import asyncio
import pytest

from ..core.bus import EventBus, Events, get_system_bus, get_ui_bus, reset_buses


class TestEventBusBasics:
    """Tests for basic EventBus operations."""

    def setup_method(self):
        self.bus = EventBus("test")

    def test_subscribe_and_emit(self):
        """Subscribe to event, emit it, verify handler called."""
        received = []
        self.bus.on("test:event", lambda e: received.append(e))

        self.bus.emit("test:event", {"value": 42})

        assert len(received) == 1
        assert received[0]["value"] == 42

    def test_multiple_subscribers(self):
        """Multiple handlers on same event all get called."""
        calls = []
        self.bus.on("test:event", lambda e: calls.append("a"))
        self.bus.on("test:event", lambda e: calls.append("b"))

        self.bus.emit("test:event")

        assert len(calls) == 2
        assert "a" in calls
        assert "b" in calls

    def test_unsubscribe(self):
        """Unsubscribed handler should not be called."""
        calls = []
        sub = self.bus.on("test:event", lambda e: calls.append(1))

        self.bus.emit("test:event")
        assert len(calls) == 1

        self.bus.off(sub)
        self.bus.emit("test:event")
        assert len(calls) == 1  # Still 1 — handler was removed

    def test_emit_no_subscribers_no_crash(self):
        """Emitting event with no subscribers should not raise."""
        count = self.bus.emit("nonexistent:event", {"data": True})
        assert count == 0

    def test_emit_returns_handler_count(self):
        """Emit returns number of handlers invoked."""
        self.bus.on("test:event", lambda e: None)
        self.bus.on("test:event", lambda e: None)

        count = self.bus.emit("test:event")
        assert count == 2

    def test_handler_error_isolation(self):
        """One handler raising should not prevent others from running."""
        calls = []

        def failing(e):
            raise ValueError("boom")

        self.bus.on("test:event", failing)
        self.bus.on("test:event", lambda e: calls.append("ok"))

        count = self.bus.emit("test:event")
        # The failing handler's count is not incremented (error path),
        # but the second handler still runs successfully
        assert "ok" in calls
        assert count >= 1  # At least the successful handler counted


class TestEventBusWildcards:
    """Tests for wildcard event patterns."""

    def setup_method(self):
        self.bus = EventBus("test")

    def test_wildcard_pattern(self):
        """Wildcard 'tool:*' matches 'tool:start'."""
        received = []
        self.bus.on("tool:*", lambda e: received.append(e))

        self.bus.emit("tool:start", {"tool_id": "matlab_execute"})

        assert len(received) == 1
        assert received[0]["tool_id"] == "matlab_execute"

    def test_wildcard_does_not_match_different_prefix(self):
        """Wildcard 'tool:*' should NOT match 'session:start'."""
        received = []
        self.bus.on("tool:*", lambda e: received.append(e))

        self.bus.emit("session:start")
        assert len(received) == 0


class TestEventBusOnce:
    """Tests for one-time subscriptions."""

    def setup_method(self):
        self.bus = EventBus("test")

    def test_once_fires_once(self):
        """Once handler should fire once then auto-unsubscribe."""
        calls = []
        self.bus.once("test:event", lambda e: calls.append(1))

        self.bus.emit("test:event")
        self.bus.emit("test:event")

        assert len(calls) == 1

    def test_handler_count_after_once(self):
        """Handler count decreases after one-time handler fires."""
        self.bus.once("test:event", lambda e: None)
        assert self.bus.handler_count("test:event") == 1

        self.bus.emit("test:event")
        assert self.bus.handler_count("test:event") == 0


class TestEventBusPause:
    """Tests for pause/replay functionality."""

    def setup_method(self):
        self.bus = EventBus("test")

    def test_pause_queues_events(self):
        """Events emitted while paused should be queued."""
        calls = []
        self.bus.on("test:event", lambda e: calls.append(e.get("i")))

        with self.bus.pause("test:event"):
            self.bus.emit("test:event", {"i": 1})
            self.bus.emit("test:event", {"i": 2})
            assert len(calls) == 0  # Queued, not delivered

        # After context manager exits, queued events replay
        assert calls == [1, 2]


class TestEventBusClear:
    """Tests for clearing the bus."""

    def setup_method(self):
        self.bus = EventBus("test")

    def test_clear_removes_all_handlers(self):
        """Clear removes all subscriptions."""
        self.bus.on("a", lambda e: None)
        self.bus.on("b", lambda e: None)

        self.bus.clear()

        assert self.bus.handler_count("a") == 0
        assert self.bus.handler_count("b") == 0


class TestGlobalBuses:
    """Tests for global bus singletons."""

    def teardown_method(self):
        reset_buses()

    def test_get_system_bus_singleton(self):
        """get_system_bus returns same instance."""
        bus1 = get_system_bus()
        bus2 = get_system_bus()
        assert bus1 is bus2

    def test_get_ui_bus_singleton(self):
        """get_ui_bus returns same instance."""
        bus1 = get_ui_bus()
        bus2 = get_ui_bus()
        assert bus1 is bus2

    def test_reset_buses(self):
        """reset_buses clears and recreates singletons."""
        bus1 = get_system_bus()
        reset_buses()
        bus2 = get_system_bus()
        assert bus1 is not bus2
