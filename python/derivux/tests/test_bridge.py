"""
Unit tests for MatlabBridge — all dependencies mocked.

Tests the bridge's public API including SDK availability check
and engine connection status. The Claude Agent SDK and MATLAB
engine are fully mocked.

Note: MatlabBridge.__init__ is highly coupled (configures logging,
loads agents, starts event loop, creates session state). These tests
mock at the module level to avoid needing a real SDK or MATLAB.
"""

import pytest
from unittest.mock import patch, MagicMock, PropertyMock


class TestBridgeSDKRequirement:
    """Tests for SDK availability gating."""

    def test_requires_sdk(self):
        """Bridge should raise RuntimeError when SDK is not available."""
        with patch("derivux.bridge.AGENT_SDK_AVAILABLE", False):
            from ..bridge import MatlabBridge

            with pytest.raises(RuntimeError, match="Agent SDK"):
                MatlabBridge()


class TestBridgeConnectEngine:
    """Tests for the legacy connect_engine method."""

    def test_connect_engine_is_noop(self):
        """connect_engine should be a no-op that returns True.

        Since the subprocess architecture lazily connects on first tool use,
        this legacy method just returns True for backward compatibility.
        """
        from ..bridge import MatlabBridge

        # Verify the method exists and returns True without needing
        # a full bridge instance by calling it as an unbound method
        # on a minimal mock.
        bridge_mock = MagicMock(spec=MatlabBridge)
        bridge_mock._logger = MagicMock()
        result = MatlabBridge.connect_engine(bridge_mock)
        assert result is True


class TestBridgeIsEngineConnected:
    """Tests for engine connection status checks."""

    def test_delegates_to_subprocess_client(self):
        """is_engine_connected should check the subprocess client."""
        from ..bridge import MatlabBridge

        bridge_mock = MagicMock(spec=MatlabBridge)

        # Test connected
        mock_client = MagicMock()
        mock_client.is_connected = True
        with patch(
            "derivux.engine.subprocess_client.get_subprocess_client",
            return_value=mock_client,
        ):
            assert MatlabBridge.is_engine_connected(bridge_mock) is True

        # Test disconnected
        mock_client.is_connected = False
        with patch(
            "derivux.engine.subprocess_client.get_subprocess_client",
            return_value=mock_client,
        ):
            assert MatlabBridge.is_engine_connected(bridge_mock) is False


class TestBridgeModuleConstants:
    """Tests for module-level constants and imports."""

    def test_agent_sdk_flag_exists(self):
        """AGENT_SDK_AVAILABLE should be a boolean."""
        from ..bridge import AGENT_SDK_AVAILABLE
        assert isinstance(AGENT_SDK_AVAILABLE, bool)

    def test_default_model_id_set(self):
        """DEFAULT_MODEL_ID should be importable from config."""
        from ..config.models import DEFAULT_MODEL_ID
        assert isinstance(DEFAULT_MODEL_ID, str)
        assert len(DEFAULT_MODEL_ID) > 0
