"""
Integration tests: MatlabExecuteTool with real MATLAB.

Tests the complete tool execution path:
ToolContext → MatlabExecuteTool → SubprocessEngineClient → Worker → MATLAB

These tests verify that the tool layer correctly interprets real MATLAB
output, handles errors, and processes figures.
"""

import asyncio
import pytest

from derivux.matlab.execute import MatlabExecuteTool
from derivux.tool.context import ToolContext
from derivux.core.bus import EventBus


def _make_ctx(engine_client):
    """Create a real ToolContext with the integration engine client."""
    return ToolContext(
        session_id="integration-test",
        tool_id="matlab_execute",
        invocation_id="int-inv",
        subprocess_client=engine_client,
        bus=EventBus("integration-test"),
    )


class TestMatlabExecuteToolReal:
    """MatlabExecuteTool with real MATLAB output."""

    def test_execute_with_output(self, engine_client, event_loop):
        """Execute tool should format real MATLAB output."""
        tool = MatlabExecuteTool()
        ctx = _make_ctx(engine_client)

        result = event_loop.run_until_complete(
            tool.execute({"code": "M = magic(3); disp(M)"}, ctx)
        )

        assert not result.is_error
        text_blocks = [c for c in result.content if c.get("type") == "text"]
        assert len(text_blocks) >= 1
        # Magic square of size 3 has specific values
        assert "8" in text_blocks[0]["text"]

    def test_execute_with_error(self, engine_client, event_loop):
        """Execute tool should handle MATLAB errors."""
        tool = MatlabExecuteTool()
        ctx = _make_ctx(engine_client)

        result = event_loop.run_until_complete(
            tool.execute({"code": "error('test error message')"}, ctx)
        )

        assert result.is_error

    def test_execute_with_figure(self, engine_client, event_loop):
        """Execute tool should capture figures as image content."""
        tool = MatlabExecuteTool()
        ctx = _make_ctx(engine_client)

        result = event_loop.run_until_complete(
            tool.execute({"code": "figure; plot(1:10); title('Integration Test');"}, ctx)
        )

        assert not result.is_error
        image_blocks = [c for c in result.content if c.get("type") == "image"]
        assert len(image_blocks) >= 1

    def test_gui_commands_blocked_with_real_matlab(self, engine_client, event_loop):
        """GUI commands should still be blocked even with real MATLAB."""
        tool = MatlabExecuteTool()
        ctx = _make_ctx(engine_client)

        result = event_loop.run_until_complete(
            tool.execute({"code": "open_system('vdp')"}, ctx)
        )
        assert result.is_error
        assert "BLOCKED" in result.content[0]["text"]

    def test_workspace_persistence(self, engine_client, event_loop):
        """Variables should persist across multiple tool executions."""
        tool = MatlabExecuteTool()
        ctx = _make_ctx(engine_client)

        # Create variable
        event_loop.run_until_complete(
            tool.execute({"code": "derivux_persist_ = 99;"}, ctx)
        )

        # Read it back
        result = event_loop.run_until_complete(
            tool.execute({"code": "disp(derivux_persist_)"}, ctx)
        )

        assert not result.is_error
        assert "99" in result.content[0]["text"]
