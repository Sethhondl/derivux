"""
Integration tests: Full pipeline end-to-end.

Tests the complete critical path:
ToolContext → SubprocessEngineClient → Worker → MATLAB → Results

This validates that all layers work together correctly, including
figure capture through the ImageStore.
"""

import asyncio
import pytest

from derivux.engine.subprocess_client import SubprocessEngineClient, ExecutionResult
from derivux.tool.context import ToolContext, ToolContextBuilder
from derivux.core.bus import EventBus


class TestFullPipeline:
    """End-to-end critical path tests."""

    def test_context_to_engine_to_results(self, engine_client, event_loop):
        """Full path: ToolContext → client.execute → MATLAB → result."""
        ctx = (ToolContextBuilder()
            .with_session("pipeline-test")
            .with_tool("matlab_execute")
            .with_subprocess_client(engine_client)
            .build())

        async def run():
            result = await ctx.engine.execute(
                "x = linspace(0, 2*pi, 100); y = sin(x); disp('pipeline ok');",
                capture_figures=False,
            )
            return result

        result = event_loop.run_until_complete(run())
        assert isinstance(result, ExecutionResult)
        assert result.success
        assert "pipeline ok" in result.output

    def test_figure_capture_pipeline(self, engine_client, event_loop):
        """Full path: plot code → worker → figure capture → ImageRef."""
        async def run():
            result = await engine_client.execute(
                "figure; plot(rand(10)); title('Pipeline Figure Test');",
                capture_figures=True,
            )
            return result

        result = event_loop.run_until_complete(run())
        assert result.success
        assert len(result.figures) >= 1
        # Figures should be ImageRef objects (stored in ImageStore)
        ref = result.figures[0]
        assert hasattr(ref, 'id')

    def test_progress_reporting_in_pipeline(self, engine_client, event_loop):
        """ToolContext progress reporting works during real execution."""
        progress_events = []
        bus = EventBus("pipeline-test")
        bus.on("tool:progress", lambda e: progress_events.append(e))

        ctx = ToolContext(
            session_id="pipeline-test",
            tool_id="matlab_execute",
            invocation_id="prog-test",
            subprocess_client=engine_client,
            bus=bus,
        )

        # Report progress manually (simulates what tools do)
        ctx.report_progress(0, 100, "Starting")
        ctx.report_progress(50, 100, "Midway")
        ctx.report_progress(100, 100, "Done")

        assert len(progress_events) == 3
        assert progress_events[0]["percent"] == 0.0
        assert progress_events[1]["percent"] == 50.0
        assert progress_events[2]["percent"] == 100.0
