"""
Unit tests for MatlabExecuteTool — the most-used tool, fully mocked.

Tests the tool logic for code execution, figure handling, error paths,
and GUI command blocking without any real MATLAB connection.
"""

import asyncio
import pytest
from unittest.mock import AsyncMock, patch

from ..matlab.execute import MatlabExecuteTool
from ..tool.base import ToolResult
from ..tool.context import ToolContext
from ..engine.subprocess_client import ExecutionResult
from ..core.bus import EventBus


def _make_ctx(client=None):
    """Create a ToolContext with optional mock client."""
    return ToolContext(
        session_id="test",
        tool_id="matlab_execute",
        invocation_id="inv-1",
        subprocess_client=client,
        bus=EventBus("test"),
    )


def _make_client(**kwargs):
    """Create an AsyncMock subprocess client with custom result."""
    client = AsyncMock()
    client.is_connected = True
    client.execute.return_value = ExecutionResult(
        success=kwargs.get("success", True),
        output=kwargs.get("output", ""),
        error=kwargs.get("error", ""),
        figures=kwargs.get("figures", []),
        raw_figures=kwargs.get("raw_figures", []),
    )
    return client


class TestMatlabExecuteBasics:
    """Basic execution tests."""

    @pytest.mark.asyncio
    async def test_empty_code_returns_error(self):
        """Empty code should return error without calling engine."""
        tool = MatlabExecuteTool()
        client = _make_client()
        ctx = _make_ctx(client)

        result = await tool.execute({"code": ""}, ctx)
        assert result.is_error
        assert "No code" in result.content[0]["text"]
        client.execute.assert_not_called()

    @pytest.mark.asyncio
    async def test_whitespace_only_code_returns_error(self):
        """Whitespace-only code should return error."""
        tool = MatlabExecuteTool()
        ctx = _make_ctx(_make_client())

        result = await tool.execute({"code": "   \n\t  "}, ctx)
        assert result.is_error

    @pytest.mark.asyncio
    async def test_no_subprocess_client_returns_error(self):
        """Missing subprocess client should return error."""
        tool = MatlabExecuteTool()
        ctx = _make_ctx(None)

        result = await tool.execute({"code": "x = 1;"}, ctx)
        assert result.is_error
        assert "No MATLAB connection" in result.content[0]["text"]


class TestMatlabExecuteSuccess:
    """Tests for successful execution paths."""

    @pytest.mark.asyncio
    async def test_successful_execution_returns_output(self):
        """Successful execution should include output text."""
        tool = MatlabExecuteTool()
        client = _make_client(output="ans = 42")
        ctx = _make_ctx(client)

        result = await tool.execute({"code": "disp(42)"}, ctx)

        assert not result.is_error
        assert any("42" in c.get("text", "") for c in result.content)

    @pytest.mark.asyncio
    async def test_execution_no_output_shows_success(self):
        """Execution with no output should show success message."""
        tool = MatlabExecuteTool()
        client = _make_client(output="")
        ctx = _make_ctx(client)

        result = await tool.execute({"code": "x = 1;"}, ctx)

        assert not result.is_error
        assert any("successfully" in c.get("text", "").lower() for c in result.content)

    @pytest.mark.asyncio
    async def test_execution_passes_timeout(self):
        """Custom timeout should be passed to subprocess client."""
        tool = MatlabExecuteTool()
        client = _make_client()
        ctx = _make_ctx(client)

        await tool.execute({"code": "x = 1;", "timeout": 120.0}, ctx)

        _, kwargs = client.execute.call_args
        assert kwargs["timeout"] == 120.0


class TestMatlabExecuteFailure:
    """Tests for execution failure paths."""

    @pytest.mark.asyncio
    async def test_failed_execution_returns_error(self):
        """Failed execution should return error ToolResult."""
        tool = MatlabExecuteTool()
        client = _make_client(success=False, error="Undefined function 'foo'")
        ctx = _make_ctx(client)

        result = await tool.execute({"code": "foo()"}, ctx)

        assert result.is_error
        assert "foo" in result.content[0]["text"]


class TestMatlabExecuteFigures:
    """Tests for figure capture handling."""

    @pytest.mark.asyncio
    async def test_execution_with_figures(self):
        """Execution with figures should include image content blocks."""
        tool = MatlabExecuteTool()
        client = _make_client(
            output="plot created",
            raw_figures=[{
                "media_type": "image/png",
                "data": "iVBORw0KGgo=",  # minimal base64
                "alt_text": "MATLAB Figure 1",
            }],
        )
        ctx = _make_ctx(client)

        result = await tool.execute({"code": "plot(1:10)"}, ctx)

        assert not result.is_error
        image_blocks = [c for c in result.content if c.get("type") == "image"]
        assert len(image_blocks) == 1
        assert image_blocks[0]["source"]["media_type"] == "image/png"


class TestGUICommandBlocking:
    """Tests for GUI command detection and blocking."""

    @pytest.mark.asyncio
    async def test_open_system_blocked(self):
        """open_system() without loadonly should be blocked."""
        tool = MatlabExecuteTool()
        client = _make_client()
        ctx = _make_ctx(client)

        result = await tool.execute({"code": "open_system('vdp')"}, ctx)

        assert result.is_error
        assert "BLOCKED" in result.content[0]["text"]
        client.execute.assert_not_called()

    @pytest.mark.asyncio
    async def test_open_system_loadonly_allowed(self):
        """open_system() with 'loadonly' should be allowed."""
        tool = MatlabExecuteTool()
        client = _make_client()
        ctx = _make_ctx(client)

        result = await tool.execute(
            {"code": "open_system('vdp', 'loadonly')"}, ctx
        )

        # Should NOT be blocked — passes through to engine
        client.execute.assert_called_once()

    @pytest.mark.asyncio
    async def test_edit_system_blocked(self):
        """edit_system() should be blocked."""
        tool = MatlabExecuteTool()
        ctx = _make_ctx(_make_client())

        result = await tool.execute({"code": "edit_system('mymodel')"}, ctx)
        assert result.is_error
        assert "BLOCKED" in result.content[0]["text"]

    @pytest.mark.asyncio
    async def test_simulinkproject_blocked(self):
        """simulinkproject() should be blocked."""
        tool = MatlabExecuteTool()
        ctx = _make_ctx(_make_client())

        result = await tool.execute(
            {"code": "simulinkproject('/path/to/proj')"}, ctx
        )
        assert result.is_error
        assert "BLOCKED" in result.content[0]["text"]

    @pytest.mark.asyncio
    async def test_normal_simulink_code_not_blocked(self):
        """Regular Simulink commands should NOT be blocked."""
        tool = MatlabExecuteTool()
        client = _make_client()
        ctx = _make_ctx(client)

        await tool.execute(
            {"code": "set_param('vdp/Mu', 'Gain', '2')"},
            ctx,
        )
        client.execute.assert_called_once()
