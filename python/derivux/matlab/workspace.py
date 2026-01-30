"""MATLAB workspace management tools.

Provides tools for inspecting and managing the MATLAB workspace:
- List workspace variables
- Get variable details
- Clear variables
- Save/load workspace
"""

import logging
from typing import Any, Dict, List

from ..tool.base import Tool, ToolResult, ToolCategory, ParameterDef
from ..tool.context import ToolContext
from ..engine.workspace import WorkspaceManager
from ..engine.errors import MatlabWorkspaceError

logger = logging.getLogger(__name__)


class MatlabWorkspaceTool(Tool):
    """Inspect and manage the MATLAB workspace.

    Operations:
    - list: Show all workspace variables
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
        """Execute workspace operation."""
        operation = args.get("operation", "list")
        workspace_mgr = WorkspaceManager(ctx.engine)

        if operation == "list":
            return await self._list_workspace(workspace_mgr)

        elif operation == "get":
            variable = args.get("variable")
            if not variable:
                return ToolResult.error("Variable name required for 'get' operation")
            return await self._get_variable(workspace_mgr, variable)

        elif operation == "clear":
            variables = args.get("variables", [])
            return await self._clear_variables(workspace_mgr, variables)

        elif operation == "save":
            path = args.get("path", ".workspace.mat")
            return await self._save_workspace(workspace_mgr, path)

        elif operation == "load":
            path = args.get("path", ".workspace.mat")
            return await self._load_workspace(workspace_mgr, path)

        else:
            return ToolResult.error(f"Unknown operation: {operation}")

    async def _list_workspace(self, mgr: WorkspaceManager) -> ToolResult:
        """List all workspace variables."""
        variables = await mgr.get_workspace_for_display(include_values=False)

        if not variables:
            return ToolResult.text("Workspace is empty")

        # Format as a table
        lines = [
            "| Name | Type | Size | Bytes |",
            "|------|------|------|-------|"
        ]

        total_bytes = 0
        for var in variables:
            lines.append(
                f"| {var['name']} | {var['type']} | {var['size']} | {var['bytes']:,} |"
            )
            total_bytes += var['bytes']

        lines.append("")
        lines.append(f"Total: {len(variables)} variables, {total_bytes:,} bytes")

        return ToolResult.text("\n".join(lines))

    async def _get_variable(self, mgr: WorkspaceManager, name: str) -> ToolResult:
        """Get details about a specific variable."""
        try:
            value_str = await mgr.get_variable_value(name)
            return ToolResult.text(f"**{name}**\n\n```\n{value_str}\n```")
        except Exception as e:
            return ToolResult.error(f"Error getting variable '{name}': {e}")

    async def _clear_variables(self, mgr: WorkspaceManager, variables: List[str]) -> ToolResult:
        """Clear specified variables from workspace."""
        if not variables:
            # Clear all (with confirmation)
            return ToolResult.error(
                "No variables specified. To clear all, use: clear('all')"
            )

        try:
            await mgr.clear_variables(variables)
            return ToolResult.text(f"Cleared {len(variables)} variable(s): {', '.join(variables)}")
        except Exception as e:
            return ToolResult.error(f"Error clearing variables: {e}")

    async def _save_workspace(self, mgr: WorkspaceManager, path: str) -> ToolResult:
        """Save workspace to file."""
        try:
            await mgr.save_backup(path)
            return ToolResult.text(f"Workspace saved to: {path}")
        except Exception as e:
            return ToolResult.error(f"Error saving workspace: {e}")

    async def _load_workspace(self, mgr: WorkspaceManager, path: str) -> ToolResult:
        """Load workspace from file."""
        try:
            await mgr.restore_backup(path)
            return ToolResult.text(f"Workspace loaded from: {path}")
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
        """List workspace with optional filtering."""
        pattern = args.get("pattern", "")

        if pattern:
            code = f"whos('-regexp', '{pattern}')"
        else:
            code = "whos"

        try:
            result = await ctx.engine.eval(code, timeout=10.0)
            return ToolResult.text(result if result.strip() else "Workspace is empty")
        except Exception as e:
            return ToolResult.error(f"Error: {e}")
