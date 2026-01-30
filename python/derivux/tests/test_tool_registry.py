"""
Unit tests for the Tool Registry.
"""

import pytest
from ..tool.registry import Tool, ToolDefinition


class TestToolRegistry:
    """Tests for the global Tool registry."""

    def setup_method(self):
        """Clear registry before each test."""
        Tool.clear()

    def teardown_method(self):
        """Clear registry after each test."""
        Tool.clear()

    def test_register_tool_basic(self):
        """Test registering a simple tool."""
        tool = Tool.register(
            "test_tool",
            description="A test tool",
            category="test"
        )

        assert tool.name == "test_tool"
        assert tool.description == "A test tool"
        assert tool.category == "test"
        assert not tool.is_mcp
        assert not tool.is_builtin

    def test_register_tool_with_dict(self):
        """Test registering a tool with a dict definition."""
        definition = {
            "description": "Tool from dict",
            "is_mcp": True,
            "category": "matlab"
        }

        tool = Tool.register("dict_tool", definition)

        assert tool.name == "dict_tool"
        assert tool.description == "Tool from dict"
        assert tool.is_mcp
        assert tool.category == "matlab"

    def test_register_is_idempotent(self):
        """Test that registering the same tool twice returns same instance."""
        tool1 = Tool.register("idempotent_tool", description="First")
        tool2 = Tool.register("idempotent_tool", description="Second")

        assert tool1 is tool2
        assert tool1.description == "First"  # Original kept

    def test_get_tool(self):
        """Test getting a tool by name."""
        Tool.register("get_test", description="Test")

        tool = Tool.get("get_test")
        assert tool is not None
        assert tool.name == "get_test"

        missing = Tool.get("nonexistent")
        assert missing is None

    def test_list_tools(self):
        """Test listing all tools."""
        Tool.register("tool_a", description="A")
        Tool.register("tool_b", description="B")

        tools = Tool.list()
        assert len(tools) == 2

        names = Tool.list_names()
        assert "tool_a" in names
        assert "tool_b" in names

    def test_list_by_category(self):
        """Test filtering tools by category."""
        Tool.register("matlab_1", category="matlab")
        Tool.register("matlab_2", category="matlab")
        Tool.register("file_1", category="file")

        matlab_tools = Tool.list_by_category("matlab")
        assert len(matlab_tools) == 2
        assert all(t.category == "matlab" for t in matlab_tools)

    def test_qualified_name_builtin(self):
        """Test qualified name for built-in tools."""
        tool = Tool.register("Read", is_builtin=True)
        assert tool.qualified_name == "Read"

    def test_qualified_name_mcp(self):
        """Test qualified name for MCP tools."""
        tool = Tool.register("matlab_execute", is_mcp=True)
        assert tool.qualified_name == "mcp__matlab__matlab_execute"

    def test_read_only_classification(self):
        """Test identifying read-only tools."""
        Tool.register("reader", is_read_only=True)
        Tool.register("writer", is_read_only=False)

        read_only = Tool.get_read_only_tools()
        write_tools = Tool.get_write_tools()

        assert "reader" in read_only
        assert "reader" not in write_tools
        assert "writer" in write_tools
        assert "writer" not in read_only

    def test_is_registered(self):
        """Test checking if a tool is registered."""
        Tool.register("exists", description="Test")

        assert Tool.is_registered("exists")
        assert not Tool.is_registered("missing")

    def test_list_qualified_names(self):
        """Test getting qualified names for tools."""
        Tool.register("Read", is_builtin=True)
        Tool.register("matlab_execute", is_mcp=True)

        qualified = Tool.list_qualified_names(["Read", "matlab_execute"])
        assert "Read" in qualified
        assert "mcp__matlab__matlab_execute" in qualified

        # Filter to subset
        filtered = Tool.list_qualified_names(["Read"])
        assert len(filtered) == 1
        assert "Read" in filtered
