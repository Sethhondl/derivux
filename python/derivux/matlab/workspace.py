"""MATLAB workspace management tools.

Provides tools for inspecting and managing the MATLAB workspace:
- List workspace variables (via whos)
- Get variable details
- Clear variables
- Save/load workspace

Note: Uses subprocess architecture for MATLAB execution.
"""

import logging
from typing import Any, Dict, List

from ..tool.base import Tool, ToolResult, ToolCategory, ParameterDef
from ..tool.context import ToolContext

logger = logging.getLogger(__name__)


class MatlabWorkspaceTool(Tool):
    """Inspect and manage the MATLAB workspace.

    Operations:
    - list: Show all workspace variables (via whos)
    - get: Get details about a specific variable
    - clear: Clear variables from workspace
    - save: Save workspace to file
    - load: Load workspace from file
    """

    id = "matlab_workspace"
    description = "Inspect and manage MATLAB workspace variables"
    category = ToolCategory.WORKSPACE
    requires_engine = True
    read_only = False  # clear/save/load modify state

    parameters = {
        "operation": ParameterDef(
            name="operation",
            description="Operation to perform",
            type="string",
            required=True,
            enum=["list", "get", "clear", "save", "load"]
        ),
        "variable": ParameterDef(
            name="variable",
            description="Variable name (for get operation)",
            type="string",
            required=False
        ),
        "variables": ParameterDef(
            name="variables",
            description="List of variable names (for clear operation)",
            type="array",
            required=False
        ),
        "path": ParameterDef(
            name="path",
            description="File path (for save/load operations)",
            type="string",
            required=False,
            default=".workspace.mat"
        )
    }

    async def execute(self, args: Dict[str, Any], ctx: ToolContext) -> ToolResult:
        """Execute workspace operation via subprocess."""
        if not ctx.subprocess_client:
            return ToolResult.error("No MATLAB connection available")

        operation = args.get("operation", "list")

        if operation == "list":
            return await self._list_workspace(ctx)

        elif operation == "get":
            variable = args.get("variable")
            if not variable:
                return ToolResult.error("Variable name required for 'get' operation")
            return await self._get_variable(ctx, variable)

        elif operation == "clear":
            variables = args.get("variables", [])
            return await self._clear_variables(ctx, variables)

        elif operation == "save":
            path = args.get("path", ".workspace.mat")
            return await self._save_workspace(ctx, path)

        elif operation == "load":
            path = args.get("path", ".workspace.mat")
            return await self._load_workspace(ctx, path)

        else:
            return ToolResult.error(f"Unknown operation: {operation}")

    async def _list_workspace(self, ctx: ToolContext) -> ToolResult:
        """List all workspace variables via whos."""
        try:
            result = await ctx.subprocess_client.whos(timeout=10.0)
            if not result or not result.strip():
                return ToolResult.text("Workspace is empty")
            return ToolResult.text(f"```\n{result}\n```")
        except Exception as e:
            return ToolResult.error(f"Error listing workspace: {e}")

    async def _get_variable(self, ctx: ToolContext, name: str) -> ToolResult:
        """Get details about a specific variable."""
        try:
            # Use disp to show the variable value
            result = await ctx.subprocess_client.execute(
                f"disp({name})",
                capture_figures=False,
                timeout=10.0
            )
            if result.success:
                return ToolResult.text(f"**{name}**\n\n```\n{result.output.strip()}\n```")
            else:
                return ToolResult.error(f"Error getting variable '{name}': {result.error}")
        except Exception as e:
            return ToolResult.error(f"Error getting variable '{name}': {e}")

    async def _clear_variables(self, ctx: ToolContext, variables: List[str]) -> ToolResult:
        """Clear specified variables from workspace."""
        if not variables:
            return ToolResult.error(
                "No variables specified. To clear all, use: clear('all')"
            )

        try:
            # Build clear command
            var_list = ", ".join(f"'{v}'" for v in variables)
            result = await ctx.subprocess_client.execute(
                f"clear({var_list})",
                capture_figures=False,
                timeout=10.0
            )
            if result.success:
                return ToolResult.text(f"Cleared {len(variables)} variable(s): {', '.join(variables)}")
            else:
                return ToolResult.error(f"Error clearing variables: {result.error}")
        except Exception as e:
            return ToolResult.error(f"Error clearing variables: {e}")

    async def _save_workspace(self, ctx: ToolContext, path: str) -> ToolResult:
        """Save workspace to file."""
        try:
            result = await ctx.subprocess_client.execute(
                f"save('{path}')",
                capture_figures=False,
                timeout=30.0
            )
            if result.success:
                return ToolResult.text(f"Workspace saved to: {path}")
            else:
                return ToolResult.error(f"Error saving workspace: {result.error}")
        except Exception as e:
            return ToolResult.error(f"Error saving workspace: {e}")

    async def _load_workspace(self, ctx: ToolContext, path: str) -> ToolResult:
        """Load workspace from file."""
        try:
            result = await ctx.subprocess_client.execute(
                f"load('{path}')",
                capture_figures=False,
                timeout=30.0
            )
            if result.success:
                return ToolResult.text(f"Workspace loaded from: {path}")
            else:
                return ToolResult.error(f"Error loading workspace: {result.error}")
        except Exception as e:
            return ToolResult.error(f"Error loading workspace: {e}")


class MatlabWhosTool(Tool):
    """Quick workspace listing (alias for whos command).

    Simpler interface for quickly seeing what's in the workspace.
    """

    id = "matlab_whos"
    description = "List workspace variables (like MATLAB's whos)"
    category = ToolCategory.WORKSPACE
    requires_engine = True
    read_only = True

    parameters = {
        "pattern": ParameterDef(
            name="pattern",
            description="Optional regex pattern to filter variables",
            type="string",
            required=False
        )
    }

    async def execute(self, args: Dict[str, Any], ctx: ToolContext) -> ToolResult:
        """List workspace with optional filtering via subprocess."""
        if not ctx.subprocess_client:
            return ToolResult.error("No MATLAB connection available")

        try:
            # Use whos method for basic listing
            result = await ctx.subprocess_client.whos(timeout=10.0)
            return ToolResult.text(result if result.strip() else "Workspace is empty")
        except Exception as e:
            return ToolResult.error(f"Error: {e}")
