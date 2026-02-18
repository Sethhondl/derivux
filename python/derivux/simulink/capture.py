"""Simulink diagram capture and export.

Provides tools for capturing Simulink diagrams:
- PNG/PDF/SVG image export
- Web View export (interactive HTML)
- Block highlighting for emphasis
- Automatic screenshot capture for model modifications

Web View is particularly useful because it:
- Works in headless mode (no GUI required)
- Creates interactive, navigable diagrams
- Includes hyperlinks between subsystems

The capture_simulink_screenshot() utility function enables other Simulink
tools to capture diagrams automatically after modifications.
"""

import base64
import logging
import os
import tempfile
from typing import Any, Dict, List, Optional

from ..tool.base import Tool, ToolResult, ToolCategory, ParameterDef
from ..tool.context import ToolContext
from ..engine.errors import SimulinkExportError
from ..image_queue import push_image

logger = logging.getLogger(__name__)


def _extract_model_name(model_path: str) -> str:
    """Extract the model name from a path or model name.

    Handles:
    - Full paths: /path/to/model.slx -> model
    - Model names: myModel -> myModel
    - Paths with extension: model.slx -> model

    Args:
        model_path: Full path, relative path, or model name

    Returns:
        Just the model name without path or extension
    """
    # Get the base name (removes directory path)
    base = os.path.basename(model_path) if '/' in model_path or '\\' in model_path else model_path
    # Remove .slx or .mdl extension if present
    if base.endswith('.slx') or base.endswith('.mdl'):
        base = os.path.splitext(base)[0]
    return base


async def capture_simulink_screenshot(
    ctx: ToolContext,
    model: str,
    subsystem: str = "",
    resolution: int = 300,
    caption: str = ""
) -> Optional[Dict[str, Any]]:
    """Capture a Simulink model/subsystem screenshot and push to image queue.

    This utility function enables automatic screenshot capture from other
    Simulink tools (e.g., after modifications or layout changes). It uses
    headless capture via load_system + print, never opening the GUI.

    Args:
        ctx: Tool context with engine access
        model: Model name or path (path will be normalized to name)
        subsystem: Optional subsystem path to capture (captures model root if empty)
        resolution: Image resolution in DPI (default 300)
        caption: Optional caption for the image

    Returns:
        Image dict if successful (also pushed to queue), None on failure

    Example:
        # After adding a block
        await capture_simulink_screenshot(ctx, "myModel", caption="Added Gain block")

        # Capture a specific subsystem
        await capture_simulink_screenshot(ctx, "myModel", "myModel/Controller")

        # Full path is also supported (model name extracted automatically)
        await capture_simulink_screenshot(ctx, "/path/to/myModel.slx")
    """
    if not ctx.engine:
        logger.warning("Cannot capture screenshot: no engine connection")
        return None

    # Extract model name from path if necessary
    # load_system accepts paths, but print -s requires just the model name
    model_name = _extract_model_name(model)
    logger.debug(f"Capturing screenshot: model={model_name} (from {model})")

    target = subsystem if subsystem else model_name
    safe_target = target.replace("'", "''")
    safe_model = model.replace("'", "''")  # Keep original for load_system (supports paths)

    # Create temp file for capture
    with tempfile.NamedTemporaryFile(suffix='.png', delete=False) as tmp:
        tmp_path = tmp.name
    safe_path = tmp_path.replace("'", "''")

    try:
        # Ensure model is loaded (headless - no GUI)
        await ctx.engine.execute(f"load_system('{safe_model}');", capture_figures=False, timeout=60.0)

        # Headless capture strategy:
        # 1. Model is already loaded via load_system (no GUI)
        # 2. 'update' compiles the diagram, initializing mask icons and
        #    block parameters so text labels render in the print output
        # 3. print('-s...') captures the diagram at the requested DPI
        #
        # NOTE: Do NOT use open_system() — it opens the Simulink editor GUI
        exec_result = await ctx.engine.execute(f"""
            try
                % Compile diagram to initialize mask icons and block text
                set_param('{model_name}', 'SimulationCommand', 'update');
            catch
                % Update may fail if workspace variables are missing — that's OK
            end

            try
                print('-s{safe_target}', '-dpng', '-r{resolution}', '{safe_path}');
                disp('CAPTURE_SUCCESS');
            catch ME
                disp(['CAPTURE_ERROR: ' ME.message]);
            end
        """, capture_figures=False, timeout=30.0)

        if not exec_result.success:
            logger.warning(f"Screenshot capture execution failed: {exec_result.error}")
            return None

        result = exec_result.output
        if "CAPTURE_ERROR" in result:
            logger.warning(f"Screenshot capture failed: {result}")
            return None

        # Read and encode the captured image
        if not os.path.exists(tmp_path) or os.path.getsize(tmp_path) == 0:
            logger.warning("Screenshot capture produced empty file")
            return None

        file_size = os.path.getsize(tmp_path)
        if file_size < 2048:
            logger.warning("Screenshot may be blank (file size %d bytes < 2KB): %s", file_size, target)

        with open(tmp_path, 'rb') as f:
            image_data = f.read()

        base64_image = base64.b64encode(image_data).decode('utf-8')

        # Build image dict compatible with push_image
        image_dict = {
            "type": "image",
            "source": {
                "type": "base64",
                "media_type": "image/png",
                "data": base64_image
            },
            "source_tool": "simulink_capture",
            "alt_text": caption or f"Simulink diagram: {target}"
        }

        if caption:
            image_dict["caption"] = caption

        # Push to image queue for UI display
        push_image(image_dict)

        logger.info(f"Screenshot pushed to queue: {target}, size={len(image_data)} bytes")
        return image_dict

    except Exception as e:
        logger.warning(f"Screenshot capture error: {e}")
        logger.exception("Full traceback:")
        return None

    finally:
        # Cleanup temp file
        if os.path.exists(tmp_path):
            try:
                os.remove(tmp_path)
            except Exception:
                pass


def get_parent_subsystem(block_path: str) -> str:
    """Extract parent subsystem from a block path.

    For nested blocks like 'model/Subsystem/Block', returns 'model/Subsystem'.
    For top-level blocks like 'model/Block', returns 'model'.

    Args:
        block_path: Full block path (e.g., 'myModel/Subsystem/Gain1')

    Returns:
        Parent path (e.g., 'myModel/Subsystem')
    """
    parts = block_path.split('/')
    if len(parts) <= 2:
        # Top-level block, return model name
        return parts[0]
    else:
        # Nested block, return parent subsystem
        return '/'.join(parts[:-1])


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
            default=300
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
        resolution = args.get("resolution", 300)
        highlight_blocks = args.get("highlight_blocks", [])

        if not model:
            return ToolResult.error("Model name required")

        target = subsystem if subsystem else model
        safe_target = target.replace("'", "''")
        safe_model = model.replace("'", "''")

        ctx.report_progress(0, 100, "Loading model...")

        # Ensure model is loaded
        await ctx.engine.execute(f"load_system('{safe_model}');", capture_figures=False, timeout=60.0)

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
                await ctx.engine.execute(f"""
                    try
                        set_param('{safe_block}', 'BackgroundColor', 'yellow');
                        set_param('{safe_block}', 'ForegroundColor', 'red');
                    catch
                    end
                """, capture_figures=False, timeout=5.0)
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
                await ctx.engine.execute(f"""
                    try
                        set_param('{safe_block}', 'BackgroundColor', 'white');
                        set_param('{safe_block}', 'ForegroundColor', 'black');
                    catch
                    end
                """, capture_figures=False, timeout=5.0)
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
        # Extract model name for set_param (target could be "model" or "model/Subsystem")
        model_name = target.split('/')[0]
        safe_model_name = model_name.replace("'", "''")

        # Create temp file
        with tempfile.NamedTemporaryFile(suffix=f'.{fmt}', delete=False) as tmp:
            tmp_path = tmp.name

        safe_path = tmp_path.replace("'", "''")

        # Build device arguments - must be separate args for MATLAB print()
        if fmt == "svg":
            device_args = "'-dsvg'"
        else:
            device_args = f"'-d{fmt}', '-r{resolution}'"

        try:
            # Headless capture: compile diagram then print
            # NOTE: Do NOT use open_system() — it opens the Simulink editor GUI
            exec_result = await ctx.engine.execute(f"""
                try
                    % Compile diagram to initialize mask icons and block text
                    set_param('{safe_model_name}', 'SimulationCommand', 'update');
                catch
                    % Update may fail if workspace variables are missing — that's OK
                end

                try
                    print('-s{safe_target}', {device_args}, '{safe_path}');
                    disp('Capture successful');
                catch ME
                    disp(['Error: ' ME.message]);
                end
            """, capture_figures=False, timeout=30.0)

            if not exec_result.success:
                return ToolResult.error(f"Capture execution failed: {exec_result.error}")

            result = exec_result.output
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

            exec_result = await ctx.engine.execute(f"""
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
            """, capture_figures=False, timeout=60.0)

            if not exec_result.success:
                return ToolResult.error(f"Web View export failed: {exec_result.error}")

            result = exec_result.output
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
