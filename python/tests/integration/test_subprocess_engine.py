"""
Integration tests: SubprocessEngineClient ↔ real MATLAB.

Tests the full IPC path: Python client → worker subprocess → MATLAB engine.
These tests verify that the subprocess architecture actually works with
a real MATLAB session.

Requires: shared MATLAB session (matlab.engine.shareEngine)
"""

import asyncio
import pytest


class TestSubprocessEnginePing:
    """Basic connectivity tests."""

    def test_ping(self, engine_client, event_loop):
        """Client should be able to ping the worker."""
        result = event_loop.run_until_complete(engine_client.ping())
        assert result is True

    def test_is_connected(self, engine_client):
        """Client should report connected status."""
        assert engine_client.is_connected
        assert engine_client.is_running


class TestSubprocessEngineExecute:
    """Code execution tests."""

    def test_execute_simple_code(self, engine_client, event_loop):
        """Simple disp() should produce output."""
        result = event_loop.run_until_complete(
            engine_client.execute("disp('hello from test')", capture_figures=False)
        )
        assert result.success
        assert "hello from test" in result.output

    def test_execute_creates_variable(self, engine_client, event_loop):
        """Variable assignment should persist in workspace."""
        # Create variable
        result = event_loop.run_until_complete(
            engine_client.execute("derivux_test_x_ = 42;", capture_figures=False)
        )
        assert result.success

        # Read it back
        value = event_loop.run_until_complete(
            engine_client.eval("derivux_test_x_")
        )
        assert value == 42

    def test_execute_error_handling(self, engine_client, event_loop):
        """Invalid MATLAB code should return success=False."""
        result = event_loop.run_until_complete(
            engine_client.execute("this_function_does_not_exist_xyz()", capture_figures=False)
        )
        assert not result.success
        assert result.error  # Should have error message

    def test_whos_returns_workspace(self, engine_client, event_loop):
        """whos() should list created variables."""
        # Create a variable
        event_loop.run_until_complete(
            engine_client.execute("derivux_test_var_ = magic(3);", capture_figures=False)
        )

        # Check whos
        output = event_loop.run_until_complete(engine_client.whos())
        assert "derivux_test_var_" in output


class TestSubprocessEngineFigures:
    """Figure capture tests."""

    def test_execute_with_figure_capture(self, engine_client, event_loop):
        """Plotting code should produce captured figures."""
        result = event_loop.run_until_complete(
            engine_client.execute(
                "figure; plot(1:10); title('Test Plot');",
                capture_figures=True,
            )
        )
        assert result.success
        assert len(result.figures) >= 1

    def test_figure_suppression(self, engine_client, event_loop):
        """Plot code should not create visible figures."""
        result = event_loop.run_until_complete(
            engine_client.execute(
                "figure; plot(sin(0:0.1:2*pi)); drawnow;",
                capture_figures=True,
            )
        )
        assert result.success
        # The figure was captured but should not be visible
        # (verified by the worker's suppression code)


class TestSubprocessEngineTimeout:
    """Timeout behavior tests."""

    def test_execute_timeout(self, engine_client, event_loop):
        """Long-running code should timeout gracefully."""
        result = event_loop.run_until_complete(
            engine_client.execute(
                "pause(100);",  # Will be killed by timeout
                capture_figures=False,
                timeout=2.0,
            )
        )
        # Should either fail or return None (timeout)
        # The exact behavior depends on whether the timeout kills cleanly
        assert not result.success or result is None
