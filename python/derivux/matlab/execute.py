"""MATLAB code execution tool.

Provides the primary tool for executing MATLAB code with:
- Subprocess-based execution (avoids MATLAB↔Python deadlock)
- Output capture and formatting
- Figure capture via worker process

Architecture Note:
    This tool uses a subprocess architecture where a separate Python process
    (worker.py) connects to MATLAB via the Engine API. This is necessary because
    when Python runs inside MATLAB (via the bridge), calling back into MATLAB
    via the Engine API causes a deadlock.

    The flow is:
    1. Tool receives execution request
    2. SubprocessEngineClient sends request to worker via pipes
    3. Worker executes code in MATLAB and returns results
    4. Tool formats and returns results to Claude
"""

import asyncio
import logging
from typing import Any, Dict, List

from ..tool.base import Tool, ToolResult, ToolCategory, ParameterDef
from ..tool.context import ToolContext

logger = logging.getLogger(__name__)


class MatlabExecuteTool(Tool):
    """Execute MATLAB code in the connected MATLAB session.

    This is the primary tool for running MATLAB code. It:
    - Executes code via subprocess (avoids deadlock)
    - Captures stdout/stderr output
    - Captures any figures created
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
        "timeout": ParameterDef(
            name="timeout",
            description="Execution timeout in seconds",
            type="number",
            required=False,
            default=30.0
        )
    }

    async def execute(self, args: Dict[str, Any], ctx: ToolContext) -> ToolResult:
        """Execute MATLAB code via subprocess."""
        code = args.get("code", "")
        capture_figures = args.get("capture_figures", True)
        timeout = args.get("timeout", 30.0)

        if not code.strip():
            return ToolResult.error("No code provided")

        if not ctx.subprocess_client:
            return ToolResult.error("No MATLAB connection available")

        return await self._execute_via_subprocess(ctx, code, capture_figures, timeout)

    async def _execute_via_subprocess(
        self,
        ctx: ToolContext,
        code: str,
        capture_figures: bool,
        timeout: float
    ) -> ToolResult:
        """Execute code via subprocess client."""
        logger.debug("Executing MATLAB code via subprocess (length=%d)", len(code))

        try:
            result = await ctx.subprocess_client.execute(
                code,
                capture_figures=capture_figures,
                timeout=timeout
            )

            if not result.success:
                logger.debug("MATLAB execution failed: %s", result.error)
                return ToolResult.error(f"MATLAB Error: {result.error}")

            # Build result content
            content: List[Dict[str, Any]] = []

            # Add code output
            if result.output and result.output.strip():
                content.append({
                    "type": "text",
                    "text": f"Output:\n```\n{result.output.strip()}\n```"
                })

            # Add figures (use raw_figures for base64 data, includes image IDs)
            for fig in result.raw_figures:
                image_content = {
                    "type": "image",
                    "source": {
                        "type": "base64",
                        "media_type": fig.get("media_type", "image/png"),
                        "data": fig.get("data", "")
                    }
                }
                # Include image ID for future retrieval via ImageStore
                if "id" in fig:
                    image_content["id"] = fig["id"]
                if fig.get("caption"):
                    image_content["caption"] = fig["caption"]
                if fig.get("alt_text"):
                    image_content["alt_text"] = fig["alt_text"]
                content.append(image_content)

            # If no content, indicate success
            if not content:
                content.append({
                    "type": "text",
                    "text": "Code executed successfully (no output)"
                })

            return ToolResult(content=content)

        except Exception as e:
            logger.exception("Subprocess execution error: %s", e)
            return ToolResult.error(f"Execution error: {e}")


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
        """Execute a quick MATLAB expression via subprocess."""
        expr = args.get("expression", "")

        if not expr.strip():
            return ToolResult.error("No expression provided")

        if not ctx.subprocess_client:
            return ToolResult.error("No MATLAB connection available")

        try:
            result = await ctx.subprocess_client.execute(
                expr,
                capture_figures=False,
                timeout=self.timeout
            )
            if result.success:
                return ToolResult.text(result.output if result.output.strip() else "OK")
            else:
                return ToolResult.error(f"MATLAB Error: {result.error}")
        except Exception as e:
            logger.exception("Eval execution error: %s", e)
            return ToolResult.error(f"Execution error: {e}")
