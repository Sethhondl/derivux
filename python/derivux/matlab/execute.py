"""MATLAB code execution tool.

Provides the primary tool for executing MATLAB code with:
- Async execution with timeout
- Workspace change detection
- Output capture and formatting
- Figure capture
- Progress reporting
"""

import asyncio
import base64
import logging
import tempfile
import os
from typing import Any, Dict, List, Optional

from ..tool.base import Tool, ToolResult, ToolCategory, ParameterDef
from ..tool.context import ToolContext
from ..engine.workspace import WorkspaceManager
from ..engine.errors import MatlabExecutionError, MatlabTimeoutError

logger = logging.getLogger(__name__)


class MatlabExecuteTool(Tool):
    """Execute MATLAB code in the connected MATLAB session.

    This is the primary tool for running MATLAB code. It:
    - Tracks workspace changes before/after execution
    - Captures stdout/stderr output
    - Captures any figures created
    - Reports progress for long operations
    - Handles timeouts gracefully

    Example usage by Claude:
        Execute MATLAB code to create a magic square:
        matlab_execute(code="M = magic(3); disp(M)")
    """

    id = "matlab_execute"
    description = "Execute MATLAB code and return the output"
    category = ToolCategory.MATLAB
    requires_engine = True
    timeout = 60.0  # Longer default for MATLAB

    parameters = {
        "code": ParameterDef(
            name="code",
            description="MATLAB code to execute",
            type="string",
            required=True
        ),
        "capture_figures": ParameterDef(
            name="capture_figures",
            description="Whether to capture any figures created",
            type="boolean",
            required=False,
            default=True
        ),
        "track_workspace": ParameterDef(
            name="track_workspace",
            description="Whether to track workspace changes",
            type="boolean",
            required=False,
            default=True
        ),
        "timeout": ParameterDef(
            name="timeout",
            description="Execution timeout in seconds",
            type="number",
            required=False,
            default=30.0
        )
    }

    async def execute(self, args: Dict[str, Any], ctx: ToolContext) -> ToolResult:
        """Execute MATLAB code with tracking."""
        code = args.get("code", "")
        capture_figures = args.get("capture_figures", True)
        track_workspace = args.get("track_workspace", True)
        timeout = args.get("timeout", 30.0)

        if not code.strip():
            return ToolResult.error("No code provided")

        ctx.report_progress(0, 100, "Preparing execution...")

        # Initialize workspace manager if tracking
        workspace_mgr = None
        if track_workspace and ctx.engine:
            workspace_mgr = WorkspaceManager(ctx.engine)
            await workspace_mgr.take_snapshot()

        # Set up headless mode if capturing figures
        if capture_figures:
            await ctx.engine.eval(
                "set(0, 'DefaultFigureVisible', 'off');",
                capture_output=False
            )

        ctx.report_progress(10, 100, "Executing code...")

        try:
            # Execute the code
            output = await ctx.engine.eval(code, timeout=timeout)

            ctx.raise_if_cancelled()
            ctx.report_progress(70, 100, "Processing results...")

            # Build result content
            content: List[Dict[str, Any]] = []

            # Add code output
            if output.strip():
                content.append({
                    "type": "text",
                    "text": f"Output:\n```\n{output.strip()}\n```"
                })

            # Capture figures if any
            if capture_figures:
                figures = await self._capture_figures(ctx)
                content.extend(figures)

            # Get workspace changes
            if workspace_mgr:
                changes = await workspace_mgr.get_changes()
                if changes.has_changes:
                    content.append({
                        "type": "text",
                        "text": f"Workspace: {changes.summary()}"
                    })

            ctx.report_progress(100, 100, "Complete")

            # If no content, indicate success
            if not content:
                content.append({
                    "type": "text",
                    "text": "Code executed successfully (no output)"
                })

            return ToolResult(content=content)

        except MatlabTimeoutError as e:
            return ToolResult.error(
                f"Execution timed out after {timeout}s. Consider breaking the code into smaller pieces.",
                code="TIMEOUT"
            )

        except MatlabExecutionError as e:
            return ToolResult.error(
                f"MATLAB Error: {e.message}",
                code="MATLAB_ERROR"
            )

        except asyncio.CancelledError:
            return ToolResult.error("Execution cancelled", code="CANCELLED")

        finally:
            # Restore figure visibility
            if capture_figures:
                try:
                    await ctx.engine.eval(
                        "set(0, 'DefaultFigureVisible', 'on');",
                        capture_output=False,
                        timeout=5.0
                    )
                except Exception:
                    pass

    async def _capture_figures(self, ctx: ToolContext) -> List[Dict[str, Any]]:
        """Capture any open figures as images.

        Returns:
            List of image content blocks
        """
        content = []

        try:
            # Get list of open figures
            result = await ctx.engine.eval(
                "disp(num2str(get(0, 'Children')'));",
                capture_output=True,
                timeout=5.0
            )

            if not result.strip():
                return content

            # Parse figure handles
            try:
                handles = [float(h) for h in result.strip().split()]
            except ValueError:
                return content

            # Capture each figure
            for i, handle in enumerate(handles[:5]):  # Limit to 5 figures
                ctx.raise_if_cancelled()

                with tempfile.NamedTemporaryFile(suffix='.png', delete=False) as tmp:
                    tmp_path = tmp.name

                try:
                    safe_path = ctx.engine.escape_path(tmp_path)
                    await ctx.engine.eval(
                        f"print({int(handle)}, '-dpng', '-r100', {safe_path});",
                        capture_output=False,
                        timeout=10.0
                    )

                    # Read and encode
                    if os.path.exists(tmp_path) and os.path.getsize(tmp_path) > 0:
                        with open(tmp_path, 'rb') as f:
                            image_data = base64.b64encode(f.read()).decode('utf-8')

                        content.append({
                            "type": "image",
                            "source": {
                                "type": "base64",
                                "media_type": "image/png",
                                "data": image_data
                            }
                        })

                finally:
                    if os.path.exists(tmp_path):
                        os.remove(tmp_path)

            # Close captured figures
            if handles:
                await ctx.engine.eval(
                    "close all;",
                    capture_output=False,
                    timeout=5.0
                )

        except Exception as e:
            logger.warning(f"Error capturing figures: {e}")

        return content


class MatlabEvalTool(Tool):
    """Simple MATLAB evaluation without tracking.

    Lighter-weight alternative to matlab_execute for quick evaluations
    that don't need workspace tracking or figure capture.
    """

    id = "matlab_eval"
    description = "Quick MATLAB evaluation without tracking"
    category = ToolCategory.MATLAB
    requires_engine = True
    timeout = 30.0

    parameters = {
        "expression": ParameterDef(
            name="expression",
            description="MATLAB expression to evaluate",
            type="string",
            required=True
        )
    }

    async def execute(self, args: Dict[str, Any], ctx: ToolContext) -> ToolResult:
        """Execute a quick MATLAB expression."""
        expr = args.get("expression", "")

        if not expr.strip():
            return ToolResult.error("No expression provided")

        try:
            output = await ctx.engine.eval(expr, timeout=self.timeout)
            return ToolResult.text(output if output.strip() else "OK")

        except MatlabExecutionError as e:
            return ToolResult.error(f"MATLAB Error: {e.message}")

        except MatlabTimeoutError:
            return ToolResult.error("Expression timed out")
