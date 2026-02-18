"""
Pytest configuration for derivux tests.

This conftest.py configures the Python path to allow direct imports
of modules without requiring the full package (and its dependencies).

It also provides shared mock fixtures used across test modules.
"""

import sys
from pathlib import Path
from unittest.mock import AsyncMock, MagicMock, patch
from dataclasses import dataclass, field
from typing import Any, Dict, List

import pytest

# Add the derivux directory to the path BEFORE package init
derivux_dir = Path(__file__).parent.parent
sys.path.insert(0, str(derivux_dir))


# =============================================================================
# Shared Mock Fixtures
# =============================================================================

@pytest.fixture
def mock_subprocess_client():
    """AsyncMock of SubprocessEngineClient with canned success results.

    Provides a connected client mock suitable for testing tools
    that depend on MATLAB execution without a real MATLAB session.
    """
    from ..engine.subprocess_client import ExecutionResult

    client = AsyncMock()
    client.is_running = True
    client.is_connected = True
    client.session_name = "MATLAB_test"

    # Default: successful execution with empty output
    client.execute.return_value = ExecutionResult(
        success=True,
        output="",
        error="",
        figures=[],
        raw_figures=[],
    )
    client.eval.return_value = None
    client.whos.return_value = ""
    client.ping.return_value = True
    client.start.return_value = True
    client.connect.return_value = True
    client.stop.return_value = None

    return client


@pytest.fixture
def mock_subprocess_client_disconnected():
    """Mock client in disconnected state (is_connected=False).

    Useful for testing error paths when MATLAB is not available.
    """
    from ..engine.subprocess_client import ExecutionResult

    client = AsyncMock()
    client.is_running = False
    client.is_connected = False
    client.session_name = None

    client.execute.return_value = ExecutionResult(
        success=False,
        error="Not connected to MATLAB",
    )
    client.eval.side_effect = RuntimeError("Not connected to MATLAB")
    client.whos.return_value = "Not connected to MATLAB"
    client.ping.return_value = False

    return client


@pytest.fixture
def make_tool_context(mock_subprocess_client):
    """Factory: creates ToolContext with mock engine for any tool.

    Usage:
        ctx = make_tool_context("matlab_execute")
        ctx = make_tool_context("simulink_model", client=custom_mock)
    """
    from ..tool.context import ToolContext
    from ..core.bus import EventBus

    def _factory(tool_id="test_tool", session_id="test-session", client=None):
        bus = EventBus("test")
        return ToolContext(
            session_id=session_id,
            tool_id=tool_id,
            invocation_id="test-inv",
            subprocess_client=client or mock_subprocess_client,
            bus=bus,
        )

    return _factory


@pytest.fixture
def make_execution_result():
    """Factory: creates ExecutionResult instances with defaults.

    Usage:
        result = make_execution_result(output="ans = 42")
        result = make_execution_result(success=False, error="syntax error")
    """
    from ..engine.subprocess_client import ExecutionResult

    def _factory(
        success=True,
        output="",
        error="",
        figures=None,
        raw_figures=None,
    ):
        return ExecutionResult(
            success=success,
            output=output,
            error=error,
            figures=figures or [],
            raw_figures=raw_figures or [],
        )

    return _factory


@pytest.fixture
def mock_bus():
    """EventBus that records emitted events for assertion.

    The bus works normally but also stores events in bus.emitted_events
    for test assertions.

    Usage:
        bus = mock_bus
        bus.emit("tool:start", {"tool_id": "test"})
        assert len(bus.emitted_events) == 1
        assert bus.emitted_events[0] == ("tool:start", {"tool_id": "test"})
    """
    from ..core.bus import EventBus

    bus = EventBus("test")
    bus.emitted_events = []

    original_emit = bus.emit

    def recording_emit(event_type, data=None):
        bus.emitted_events.append((event_type, data))
        return original_emit(event_type, data)

    bus.emit = recording_emit
    return bus
