"""
Unit tests for SimulinkModelTool — mocked engine.

Tests the Simulink model tool operations (load, list, close, info)
and helper functions without a real MATLAB session.
"""

import asyncio
import pytest
from unittest.mock import AsyncMock

from ..simulink.model import SimulinkModelTool, _sanitize_block_name
from ..tool.base import ToolResult
from ..tool.context import ToolContext
from ..engine.subprocess_client import ExecutionResult
from ..core.bus import EventBus


def _make_ctx(client=None):
    """Create a ToolContext with optional mock client."""
    return ToolContext(
        session_id="test",
        tool_id="simulink_model",
        invocation_id="inv-1",
        subprocess_client=client,
        bus=EventBus("test"),
    )


def _make_client(success=True, output="", error=""):
    """Create mock subprocess client."""
    client = AsyncMock()
    client.is_connected = True
    client.execute.return_value = ExecutionResult(
        success=success,
        output=output,
        error=error,
        figures=[],
        raw_figures=[],
    )
    return client


class TestSanitizeBlockName:
    """Tests for _sanitize_block_name helper."""

    def test_newlines_replaced_with_spaces(self):
        """Newline chars should become spaces."""
        assert _sanitize_block_name("Transfer\nFunction") == "Transfer Function"

    def test_carriage_return_removed(self):
        """Carriage returns should be removed."""
        assert _sanitize_block_name("Block\rName") == "BlockName"

    def test_mixed_newlines(self):
        """Mixed \\n and \\r should be handled."""
        assert _sanitize_block_name("A\r\nB\nC") == "A B C"

    def test_no_newlines_unchanged(self):
        """String without newlines should pass through unchanged."""
        assert _sanitize_block_name("NormalName") == "NormalName"

    def test_empty_string(self):
        """Empty string should return empty string."""
        assert _sanitize_block_name("") == ""


class TestSimulinkModelToolLoad:
    """Tests for the load operation."""

    @pytest.mark.asyncio
    async def test_load_requires_model_name(self):
        """Load without model name should return error."""
        tool = SimulinkModelTool()
        ctx = _make_ctx(_make_client())

        result = await tool.execute({"operation": "load"}, ctx)
        assert result.is_error
        assert "Model name required" in result.content[0]["text"]

    @pytest.mark.asyncio
    async def test_load_generates_matlab_code(self):
        """Load should call engine.execute with load_system code."""
        tool = SimulinkModelTool()
        client = _make_client(output="Model loaded: vdp\nTop-level blocks: 5")
        ctx = _make_ctx(client)

        result = await tool.execute(
            {"operation": "load", "model": "vdp"}, ctx
        )

        # Should have called execute with code containing load_system
        client.execute.assert_called()
        call_args = client.execute.call_args
        code = call_args[0][0]  # First positional arg
        assert "load_system" in code
        assert "vdp" in code

    @pytest.mark.asyncio
    async def test_load_execution_failure(self):
        """Load should report engine errors."""
        tool = SimulinkModelTool()
        client = _make_client(
            success=False,
            error="Unable to find system 'nonexistent'",
        )
        ctx = _make_ctx(client)

        result = await tool.execute(
            {"operation": "load", "model": "nonexistent"}, ctx
        )
        assert result.is_error


class TestSimulinkModelToolList:
    """Tests for the list operation."""

    @pytest.mark.asyncio
    async def test_list_calls_engine(self):
        """List operation should query for loaded models."""
        tool = SimulinkModelTool()
        client = _make_client(output="vdp\nf14")
        ctx = _make_ctx(client)

        result = await tool.execute({"operation": "list"}, ctx)
        client.execute.assert_called()


class TestSimulinkModelToolClose:
    """Tests for the close operation."""

    @pytest.mark.asyncio
    async def test_close_requires_model_name(self):
        """Close without model name should return error."""
        tool = SimulinkModelTool()
        ctx = _make_ctx(_make_client())

        result = await tool.execute({"operation": "close"}, ctx)
        assert result.is_error

    @pytest.mark.asyncio
    async def test_close_generates_close_system(self):
        """Close should call engine with close_system code."""
        tool = SimulinkModelTool()
        client = _make_client(output="Model closed: vdp")
        ctx = _make_ctx(client)

        result = await tool.execute(
            {"operation": "close", "model": "vdp"}, ctx
        )

        client.execute.assert_called()
        code = client.execute.call_args[0][0]
        assert "close_system" in code


class TestSimulinkModelToolUnknownOp:
    """Tests for unknown operations."""

    @pytest.mark.asyncio
    async def test_unknown_operation_returns_error(self):
        """Unknown operation should return error."""
        tool = SimulinkModelTool()
        ctx = _make_ctx(_make_client())

        result = await tool.execute({"operation": "destroy"}, ctx)
        assert result.is_error
        assert "Unknown operation" in result.content[0]["text"]
