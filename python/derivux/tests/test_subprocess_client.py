"""
Unit tests for SubprocessEngineClient — without real MATLAB.

Tests the client's state management, error handling, and IPC protocol
by mocking the subprocess boundary. The real worker is never started.
"""

import asyncio
import json
import pytest
from unittest.mock import AsyncMock, MagicMock, patch, PropertyMock

from ..engine.subprocess_client import (
    SubprocessEngineClient,
    ExecutionResult,
    get_subprocess_client,
)


class TestExecutionResult:
    """Tests for the ExecutionResult dataclass."""

    def test_default_values(self):
        """Default ExecutionResult should have sensible defaults."""
        result = ExecutionResult(success=True)
        assert result.success is True
        assert result.output == ""
        assert result.error == ""
        assert result.figures == []
        assert result.raw_figures == []

    def test_failure_result(self):
        """Failed result should carry error message."""
        result = ExecutionResult(success=False, error="Syntax error near ';'")
        assert not result.success
        assert "Syntax error" in result.error

    def test_result_with_figures(self):
        """Result can carry figure references."""
        result = ExecutionResult(
            success=True,
            output="plot created",
            figures=["ref1", "ref2"],
        )
        assert len(result.figures) == 2


class TestClientInitialState:
    """Tests for client state before connecting."""

    def test_initial_not_running(self):
        """Fresh client should not be running."""
        client = SubprocessEngineClient()
        assert not client.is_running

    def test_initial_not_connected(self):
        """Fresh client should not be connected."""
        client = SubprocessEngineClient()
        assert not client.is_connected

    def test_initial_no_session(self):
        """Fresh client should have no session name."""
        client = SubprocessEngineClient()
        assert client.session_name is None


class TestClientNotConnected:
    """Tests for operations when not connected."""

    @pytest.mark.asyncio
    async def test_execute_when_not_connected(self):
        """Execute without connection should return error result."""
        client = SubprocessEngineClient()
        result = await client.execute("disp('hello')")

        assert not result.success
        assert "Not connected" in result.error

    @pytest.mark.asyncio
    async def test_eval_when_not_connected(self):
        """Eval without connection should raise RuntimeError."""
        client = SubprocessEngineClient()

        with pytest.raises(RuntimeError, match="Not connected"):
            await client.eval("1+1")

    @pytest.mark.asyncio
    async def test_whos_when_not_connected(self):
        """Whos without connection should return error string."""
        client = SubprocessEngineClient()
        result = await client.whos()
        assert "Not connected" in result

    @pytest.mark.asyncio
    async def test_ping_when_not_running(self):
        """Ping when not running should return False."""
        client = SubprocessEngineClient()
        assert await client.ping() is False


class TestClientSingleton:
    """Tests for the global client singleton."""

    def test_get_subprocess_client_returns_instance(self):
        """get_subprocess_client should return a SubprocessEngineClient."""
        # Patch the global to avoid side effects on real state
        with patch("derivux.engine.subprocess_client._global_client", None):
            client = get_subprocess_client()
            assert isinstance(client, SubprocessEngineClient)

    def test_get_subprocess_client_returns_same_instance(self):
        """Repeated calls should return the same client."""
        with patch("derivux.engine.subprocess_client._global_client", None):
            client1 = get_subprocess_client()
            client2 = get_subprocess_client()
            assert client1 is client2
