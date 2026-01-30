"""Simulink diagram capture and export.

Provides tools for capturing Simulink diagrams:
- PNG/PDF/SVG image export
- Web View export (interactive HTML)
- Block highlighting for emphasis

Web View is particularly useful because it:
- Works in headless mode (no GUI required)
- Creates interactive, navigable diagrams
- Includes hyperlinks between subsystems
"""

import base64
import logging
import os
import tempfile
from typing import Any, Dict, List, Optional

from ..tool.base import Tool, ToolResult, ToolCategory, ParameterDef
from ..tool.context import ToolContext
from ..engine.errors import SimulinkExportError

logger = logging.getLogger(__name__)


class SimulinkCaptureTool(Tool):
    """Capture Simulink diagrams as images or interactive HTML.

    Formats:
    - png: Standard image (default)
    - pdf: High-quality vector PDF
    - svg: Scalable vector graphics
    - html: Interactive Web View (best for headless)
    """

    id = "simulink_capture"
    description = "Capture Simulink diagram as image or HTML"
    category = ToolCategory.SIMULINK
    requires_engine = True
    timeout = 60.0

    parameters = {
        "model": ParameterDef(
            name="model",
            description="Model name",
            type="string",
            required=True
        ),
        "subsystem": ParameterDef(
            name="subsystem",
            description="Optional subsystem path (captures subsystem instead of root)",
            type="string",
            required=False
        ),
        "format": ParameterDef(
            name="format",
            description="Output format",
            type="string",
            required=False,
            default="png",
            enum=["png", "pdf", "svg", "html"]
        ),
        "resolution": ParameterDef(
            name="resolution",
            description="Image resolution in DPI (for png/pdf)",
            type="integer",
            required=False,
            default=150
        ),
        "highlight_blocks": ParameterDef(
            name="highlight_blocks",
            description="List of block paths to highlight",
            type="array",
            required=False
        )
    }

    async def execute(self, args: Dict[str, Any], ctx: ToolContext) -> ToolResult:
        """Capture Simulink diagram."""
        model = args.get("model", "")
        subsystem = args.get("subsystem", "")
        fmt = args.get("format", "png")
        resolution = args.get("resolution", 150)
        highlight_blocks = args.get("highlight_blocks", [])

        if not model:
            return ToolResult.error("Model name required")

        target = subsystem if subsystem else model
        safe_target = target.replace("'", "''")
        safe_model = model.replace("'", "''")

        ctx.report_progress(0, 100, "Loading model...")

        # Ensure model is loaded
        await ctx.engine.eval(f"load_system('{safe_model}');", timeout=30.0)

        # Apply highlighting if requested
        if highlight_blocks:
            ctx.report_progress(20, 100, "Applying highlights...")
            await self._apply_highlights(highlight_blocks, ctx)

        ctx.report_progress(40, 100, f"Capturing as {fmt}...")

        try:
            if fmt == "html":
                return await self._capture_html(target, ctx)
            else:
                return await self._capture_image(target, fmt, resolution, ctx)

        finally:
            # Remove highlights
            if highlight_blocks:
                await self._remove_highlights(highlight_blocks, ctx)

    async def _apply_highlights(
        self,
        blocks: List[str],
        ctx: ToolContext
    ) -> None:
        """Apply highlighting to specified blocks."""
        for block in blocks:
            safe_block = block.replace("'", "''")
            try:
                await ctx.engine.eval(f"""
                    try
                        set_param('{safe_block}', 'BackgroundColor', 'yellow');
                        set_param('{safe_block}', 'ForegroundColor', 'red');
                    catch
                    end
                """, capture_output=False, timeout=5.0)
            except Exception:
                pass  # Best effort

    async def _remove_highlights(
        self,
        blocks: List[str],
        ctx: ToolContext
    ) -> None:
        """Remove highlighting from blocks."""
        for block in blocks:
            safe_block = block.replace("'", "''")
            try:
                await ctx.engine.eval(f"""
                    try
                        set_param('{safe_block}', 'BackgroundColor', 'white');
                        set_param('{safe_block}', 'ForegroundColor', 'black');
                    catch
                    end
                """, capture_output=False, timeout=5.0)
            except Exception:
                pass

    async def _capture_image(
        self,
        target: str,
        fmt: str,
        resolution: int,
        ctx: ToolContext
    ) -> ToolResult:
        """Capture as PNG, PDF, or SVG."""
        safe_target = target.replace("'", "''")

        # Create temp file
        with tempfile.NamedTemporaryFile(suffix=f'.{fmt}', delete=False) as tmp:
            tmp_path = tmp.name

        safe_path = tmp_path.replace("'", "''")

        device_map = {
            "png": f"-dpng -r{resolution}",
            "pdf": f"-dpdf -r{resolution}",
            "svg": "-dsvg"
        }
        device = device_map.get(fmt, "-dpng -r150")

        try:
            result = await ctx.engine.eval(f"""
                try
                    % Use print for diagram capture
                    print('-s{safe_target}', '{device}', '{safe_path}');
                    disp('Capture successful');
                catch ME
                    disp(['Error: ' ME.message]);
                end
            """, capture_output=True, timeout=30.0)

            if "Error:" in result:
                return ToolResult.error(f"Capture failed: {result}")

            # Read and encode the file
            if not os.path.exists(tmp_path) or os.path.getsize(tmp_path) == 0:
                return ToolResult.error("Capture produced empty file")

            with open(tmp_path, 'rb') as f:
                image_data = f.read()

            base64_image = base64.b64encode(image_data).decode('utf-8')

            media_types = {
                "png": "image/png",
                "pdf": "application/pdf",
                "svg": "image/svg+xml"
            }
            media_type = media_types.get(fmt, "image/png")

            ctx.report_progress(100, 100, "Complete")

            return ToolResult(content=[
                {
                    "type": "image",
                    "source": {
                        "type": "base64",
                        "media_type": media_type,
                        "data": base64_image
                    }
                },
                {
                    "type": "text",
                    "text": f"Captured `{target}` as {fmt.upper()} ({resolution} DPI)"
                }
            ])

        finally:
            # Cleanup temp file
            if os.path.exists(tmp_path):
                os.remove(tmp_path)

    async def _capture_html(self, target: str, ctx: ToolContext) -> ToolResult:
        """Capture as interactive Web View HTML."""
        safe_target = target.replace("'", "''")

        # Create temp directory for output
        with tempfile.TemporaryDirectory() as tmp_dir:
            safe_dir = tmp_dir.replace("'", "''")

            result = await ctx.engine.eval(f"""
                try
                    % Check if slreportgen is available
                    if ~exist('slreportgen.webview', 'file')
                        error('Web View export requires Simulink Report Generator');
                    end

                    % Export as Web View
                    opts = slreportgen.webview.ExportOptions;
                    opts.SearchPath = false;

                    slreportgen.webview('{safe_target}', ...
                        'PackageType', 'unzipped', ...
                        'ExportFolder', '{safe_dir}');

                    disp('Web View exported successfully');

                catch ME
                    if contains(ME.message, 'slreportgen')
                        % Fallback to simple HTML representation
                        disp('FALLBACK_HTML');
                    else
                        disp(['Error: ' ME.message]);
                    end
                end
            """, timeout=60.0)

            if "FALLBACK_HTML" in result:
                # Create a simple fallback
                return await self._capture_fallback_html(safe_target, ctx)

            if "Error:" in result:
                return ToolResult.error(f"Web View export failed: {result}")

            # Check for index.html
            index_path = os.path.join(tmp_dir, "index.html")
            if not os.path.exists(index_path):
                # Try to find it
                for root, dirs, files in os.walk(tmp_dir):
                    if "index.html" in files:
                        index_path = os.path.join(root, "index.html")
                        break

            if os.path.exists(index_path):
                ctx.report_progress(100, 100, "Complete")
                return ToolResult.text(
                    f"Web View exported for `{target}`.\n\n"
                    f"Open in browser: `file://{index_path}`\n\n"
                    "The Web View provides interactive navigation with:\n"
                    "- Clickable blocks and subsystems\n"
                    "- Signal tracing\n"
                    "- Property inspection"
                )
            else:
                return ToolResult.error("Web View export completed but index.html not found")

    async def _capture_fallback_html(
        self,
        target: str,
        ctx: ToolContext
    ) -> ToolResult:
        """Create simple HTML representation as fallback."""
        # Capture as PNG and embed in HTML
        png_result = await self._capture_image(target, "png", 150, ctx)

        if png_result.is_error:
            return png_result

        # Extract base64 image from result
        for content in png_result.content:
            if content.get("type") == "image":
                image_data = content["source"]["data"]

                html = f"""
                <!DOCTYPE html>
                <html>
                <head>
                    <title>Simulink: {target}</title>
                    <style>
                        body {{ font-family: Arial, sans-serif; margin: 20px; }}
                        h1 {{ color: #333; }}
                        img {{ max-width: 100%; border: 1px solid #ccc; }}
                    </style>
                </head>
                <body>
                    <h1>Simulink Model: {target}</h1>
                    <img src="data:image/png;base64,{image_data}" alt="{target}">
                    <p><em>Note: This is a static capture. For interactive Web View,
                    install Simulink Report Generator.</em></p>
                </body>
                </html>
                """

                # Return the image since we can't save HTML easily
                return ToolResult(content=[
                    png_result.content[0],  # The image
                    {
                        "type": "text",
                        "text": f"Captured `{target}` as PNG (Web View requires Simulink Report Generator)"
                    }
                ])

        return ToolResult.error("Failed to create fallback capture")
