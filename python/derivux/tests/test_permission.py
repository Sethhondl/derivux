"""
Unit tests for the Permission System.
"""

import pytest
from ..permission import Permission, PermissionState, PermissionRequest


class TestPermissionSystem:
    """Tests for the Permission registry."""

    def setup_method(self):
        """Clear permissions before each test."""
        Permission.clear()

    def teardown_method(self):
        """Clear permissions after each test."""
        Permission.clear()

    def test_default_permission_is_allow(self):
        """Test that unset permissions default to ALLOW."""
        state = Permission.check("unknown_tool")
        assert state == PermissionState.ALLOW

    def test_set_default_permission(self):
        """Test setting default permissions."""
        Permission.set_default("test_tool", PermissionState.DENY)

        state = Permission.check("test_tool")
        assert state == PermissionState.DENY

    def test_set_defaults_bulk(self):
        """Test setting multiple defaults at once."""
        Permission.set_defaults_bulk({
            "tool_a": PermissionState.ALLOW,
            "tool_b": PermissionState.ASK,
            "tool_c": PermissionState.DENY,
        })

        assert Permission.check("tool_a") == PermissionState.ALLOW
        assert Permission.check("tool_b") == PermissionState.ASK
        assert Permission.check("tool_c") == PermissionState.DENY

    def test_agent_override(self):
        """Test agent-specific permission overrides."""
        Permission.set_default("shared_tool", PermissionState.ALLOW)
        Permission.set_agent_override("plan", "shared_tool", PermissionState.DENY)

        # Without agent context, uses default
        assert Permission.check("shared_tool") == PermissionState.ALLOW

        # With plan agent, uses override
        assert Permission.check("shared_tool", agent="plan") == PermissionState.DENY

        # With different agent, uses default
        assert Permission.check("shared_tool", agent="build") == PermissionState.ALLOW

    def test_agent_overrides_bulk(self):
        """Test setting multiple agent overrides at once."""
        Permission.set_agent_overrides_bulk("plan", {
            "write": PermissionState.DENY,
            "bash": PermissionState.ASK,
        })

        assert Permission.check("write", agent="plan") == PermissionState.DENY
        assert Permission.check("bash", agent="plan") == PermissionState.ASK

    def test_runtime_override_highest_priority(self):
        """Test that runtime overrides take highest priority."""
        Permission.set_default("test_tool", PermissionState.ALLOW)
        Permission.set_agent_override("build", "test_tool", PermissionState.ASK)
        Permission.set_runtime_override("test_tool", PermissionState.DENY)

        # Runtime override wins even with agent specified
        assert Permission.check("test_tool", agent="build") == PermissionState.DENY

    def test_clear_runtime_overrides(self):
        """Test clearing runtime overrides."""
        Permission.set_default("tool", PermissionState.ALLOW)
        Permission.set_runtime_override("tool", PermissionState.DENY)

        assert Permission.check("tool") == PermissionState.DENY

        Permission.clear_runtime_overrides()
        assert Permission.check("tool") == PermissionState.ALLOW

    def test_convenience_methods(self):
        """Test is_allowed, is_denied, needs_approval."""
        Permission.set_defaults_bulk({
            "allowed": PermissionState.ALLOW,
            "denied": PermissionState.DENY,
            "ask": PermissionState.ASK,
        })

        assert Permission.is_allowed("allowed")
        assert not Permission.is_allowed("denied")
        assert not Permission.is_allowed("ask")

        assert Permission.is_denied("denied")
        assert not Permission.is_denied("allowed")
        assert not Permission.is_denied("ask")

        assert Permission.needs_approval("ask")
        assert not Permission.needs_approval("allowed")
        assert not Permission.needs_approval("denied")

    def test_get_allowed_tools(self):
        """Test getting list of allowed tools."""
        Permission.set_defaults_bulk({
            "tool_a": PermissionState.ALLOW,
            "tool_b": PermissionState.DENY,
            "tool_c": PermissionState.ALLOW,
        })

        allowed = Permission.get_allowed_tools()
        assert "tool_a" in allowed
        assert "tool_c" in allowed
        assert "tool_b" not in allowed

    def test_get_denied_tools(self):
        """Test getting list of denied tools."""
        Permission.set_defaults_bulk({
            "tool_a": PermissionState.ALLOW,
            "tool_b": PermissionState.DENY,
            "tool_c": PermissionState.DENY,
        })

        denied = Permission.get_denied_tools()
        assert "tool_b" in denied
        assert "tool_c" in denied
        assert "tool_a" not in denied

    def test_current_agent_context(self):
        """Test setting current agent for context."""
        Permission.set_default("tool", PermissionState.ALLOW)
        Permission.set_agent_override("plan", "tool", PermissionState.DENY)

        # Set current agent
        Permission.set_current_agent("plan")

        # Check without specifying agent uses current
        assert Permission.check("tool") == PermissionState.DENY


class TestPermissionRequest:
    """Tests for PermissionRequest creation."""

    def test_create_request(self):
        """Test creating a permission request."""
        request = PermissionRequest.create(
            tool_name="matlab_execute",
            agent_name="build",
            context={"action": "run code"}
        )

        assert request.tool_name == "matlab_execute"
        assert request.agent_name == "build"
        assert request.context == {"action": "run code"}
        assert request.approved is None
        assert request.remember is False
        assert request.request_id  # Has an ID

    def test_unique_request_ids(self):
        """Test that each request gets a unique ID."""
        request1 = PermissionRequest.create("tool1")
        request2 = PermissionRequest.create("tool1")

        assert request1.request_id != request2.request_id
