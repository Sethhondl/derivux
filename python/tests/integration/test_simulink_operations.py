"""
Integration tests: Simulink operations with real MATLAB.

Tests Simulink model loading, block listing, screenshot capture,
and model closing. Requires Simulink license.

All tests in this module use the check_simulink fixture which
auto-skips if Simulink is not licensed.
"""

import asyncio
import pytest

from derivux.simulink.model import SimulinkModelTool
from derivux.tool.context import ToolContext
from derivux.core.bus import EventBus


def _make_ctx(engine_client):
    """Create a real ToolContext with the integration engine client."""
    return ToolContext(
        session_id="integration-test",
        tool_id="simulink_model",
        invocation_id="int-inv",
        subprocess_client=engine_client,
        bus=EventBus("integration-test"),
    )


@pytest.mark.usefixtures("check_simulink")
class TestSimulinkModelOperations:
    """Simulink model operations with real MATLAB + Simulink."""

    def test_load_vdp_model(self, engine_client, event_loop):
        """Load the Van der Pol (vdp) demo model."""
        tool = SimulinkModelTool()
        ctx = _make_ctx(engine_client)

        result = event_loop.run_until_complete(
            tool.execute({"operation": "load", "model": "vdp"}, ctx)
        )

        assert not result.is_error
        text = result.content[0]["text"]
        assert "vdp" in text.lower()

    def test_list_blocks(self, engine_client, event_loop):
        """List blocks in a loaded model."""
        tool = SimulinkModelTool()
        ctx = _make_ctx(engine_client)

        # First load the model
        event_loop.run_until_complete(
            tool.execute({"operation": "load", "model": "vdp"}, ctx)
        )

        # Then list blocks
        result = event_loop.run_until_complete(
            tool.execute({"operation": "blocks", "model": "vdp"}, ctx)
        )

        assert not result.is_error

    def test_close_model(self, engine_client, event_loop):
        """Close a loaded model."""
        tool = SimulinkModelTool()
        ctx = _make_ctx(engine_client)

        # Load then close
        event_loop.run_until_complete(
            tool.execute({"operation": "load", "model": "vdp"}, ctx)
        )

        result = event_loop.run_until_complete(
            tool.execute({"operation": "close", "model": "vdp"}, ctx)
        )

        assert not result.is_error
