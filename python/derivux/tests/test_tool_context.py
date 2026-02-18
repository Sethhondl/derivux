"""
Unit tests for ToolContext and ToolContextBuilder.

ToolContext is the context object passed to every tool execution,
providing session info, engine access, cancellation support,
and progress reporting.
"""

import asyncio
import pytest

from ..tool.context import ToolContext, ToolContextBuilder, ProgressInfo
from ..core.bus import EventBus, Events


class TestToolContextCancellation:
    """Tests for cancellation support."""

    def test_raise_if_cancelled_when_not_cancelled(self):
        """Should be a no-op when not cancelled."""
        ctx = ToolContext(session_id="s", tool_id="t")
        ctx.raise_if_cancelled()  # Should not raise

    def test_raise_if_cancelled_when_set(self):
        """Should raise CancelledError when cancelled."""
        ctx = ToolContext(session_id="s", tool_id="t")
        ctx.request_cancel("test reason")

        with pytest.raises(asyncio.CancelledError):
            ctx.raise_if_cancelled()

    def test_is_cancelled_reflects_state(self):
        """is_cancelled should reflect the cancelled flag."""
        ctx = ToolContext(session_id="s", tool_id="t")
        assert not ctx.is_cancelled()

        ctx.request_cancel()
        assert ctx.is_cancelled()

    def test_request_cancel_stores_reason(self):
        """request_cancel should set the cancel_reason."""
        ctx = ToolContext(session_id="s", tool_id="t")
        ctx.request_cancel("User pressed stop")

        assert ctx.cancel_reason == "User pressed stop"
        assert ctx.cancelled.is_set()


class TestToolContextProgress:
    """Tests for progress reporting."""

    def test_report_progress_emits_event(self):
        """report_progress should emit TOOL_PROGRESS event on the bus."""
        bus = EventBus("test")
        events = []
        bus.on(Events.TOOL_PROGRESS, lambda e: events.append(e))

        ctx = ToolContext(session_id="s", tool_id="matlab_execute", bus=bus)
        ctx.report_progress(50, 100, "Halfway")

        assert len(events) == 1
        assert events[0]["current"] == 50
        assert events[0]["total"] == 100
        assert events[0]["percent"] == 50.0
        assert events[0]["message"] == "Halfway"

    def test_report_progress_callback(self):
        """Progress callback should receive ProgressInfo."""
        progress_infos = []
        ctx = ToolContext(session_id="s", tool_id="t")
        ctx.set_progress_callback(lambda p: progress_infos.append(p))

        ctx.report_progress(1, 10, "Step 1")

        assert len(progress_infos) == 1
        assert isinstance(progress_infos[0], ProgressInfo)
        assert progress_infos[0].current == 1
        assert progress_infos[0].total == 10

    def test_report_progress_zero_total(self):
        """Zero total should result in 0% without division error."""
        ctx = ToolContext(session_id="s", tool_id="t")
        ctx.report_progress(0, 0, "Indeterminate")
        assert ctx.progress.percent == 0.0


class TestToolContextEngine:
    """Tests for engine/subprocess_client access."""

    def test_engine_alias_for_subprocess_client(self):
        """ctx.engine should return same object as ctx.subprocess_client."""
        from unittest.mock import AsyncMock
        mock_client = AsyncMock()

        ctx = ToolContext(
            session_id="s",
            tool_id="t",
            subprocess_client=mock_client,
        )

        assert ctx.engine is mock_client
        assert ctx.engine is ctx.subprocess_client

    def test_engine_none_when_no_client(self):
        """ctx.engine should be None when no subprocess_client set."""
        ctx = ToolContext(session_id="s", tool_id="t")
        assert ctx.engine is None


class TestToolContextBuilder:
    """Tests for the builder pattern."""

    def test_minimal_build(self):
        """Builder with just session and tool should create valid context."""
        ctx = (ToolContextBuilder()
            .with_session("sess-1")
            .with_tool("test_tool")
            .build())

        assert ctx.session_id == "sess-1"
        assert ctx.tool_id == "test_tool"
        assert ctx.invocation_id  # Auto-generated

    def test_build_with_subprocess_client(self):
        """Builder with subprocess client should set it on context."""
        from unittest.mock import AsyncMock
        mock_client = AsyncMock()

        ctx = (ToolContextBuilder()
            .with_session("s")
            .with_tool("t")
            .with_subprocess_client(mock_client)
            .build())

        assert ctx.subprocess_client is mock_client

    def test_build_with_callbacks(self):
        """Builder should wire up progress and permission callbacks."""
        progress_calls = []
        perm_calls = []

        ctx = (ToolContextBuilder()
            .with_session("s")
            .with_tool("t")
            .with_progress_callback(lambda p: progress_calls.append(p))
            .with_permission_callback(lambda p, pts: perm_calls.append(p))
            .build())

        ctx.report_progress(1, 1, "done")
        assert len(progress_calls) == 1

    def test_build_with_invocation_id(self):
        """Builder should allow custom invocation ID."""
        ctx = (ToolContextBuilder()
            .with_session("s")
            .with_tool("t")
            .with_invocation("custom-id")
            .build())

        assert ctx.invocation_id == "custom-id"

    def test_build_with_custom_bus(self):
        """Builder should allow custom EventBus."""
        bus = EventBus("custom")
        ctx = (ToolContextBuilder()
            .with_session("s")
            .with_tool("t")
            .with_bus(bus)
            .build())

        assert ctx.bus is bus
