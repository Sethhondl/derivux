"""MATLAB figure capture utilities.

This module provides functions to capture MATLAB figures as images.
It's designed to be used by the worker subprocess but can also be
used directly if needed.

Key features:
- Works with both traditional figures (matlab.graphics.Figure) and
  uifigures (matlab.ui.Figure) using exportgraphics()
- Filters out the Derivux app panel
- Supports multiple output formats (PNG, SVG)
- Returns raw bytes that can be stored in ImageStore
"""

import tempfile
import os
from dataclasses import dataclass
from typing import List, Optional, Callable, Any


@dataclass
class CapturedFigure:
    """Data from a captured MATLAB figure."""
    data: bytes
    media_type: str
    caption: str = ""
    alt_text: str = ""
    source_tool: str = "matlab_execute"
    figure_number: int = 1


# MATLAB code to find figures (excludes Derivux panel)
FIND_FIGURES_CODE = """
derivux_all_figs_ = findall(groot, 'Type', 'figure');
derivux_fig_handles_ = [];
for derivux_i_ = 1:length(derivux_all_figs_)
    derivux_f_ = derivux_all_figs_(derivux_i_);
    % Skip Derivux panel (by name)
    if strcmp(get(derivux_f_, 'Name'), 'Derivux')
        continue;
    end
    derivux_fig_handles_ = [derivux_fig_handles_; derivux_f_];
end
clear derivux_all_figs_ derivux_i_ derivux_f_;
"""

CLEANUP_CODE = "clear derivux_fig_handles_;"


def capture_figures(
    engine,
    resolution: int = 150,
    format: str = "png",
    log_fn: Optional[Callable[[str], None]] = None
) -> List[CapturedFigure]:
    """Capture all MATLAB figures as images.

    Uses exportgraphics() which works for both traditional figures
    and uifigures (App Designer figures). Only excludes the Derivux
    panel by name.

    Args:
        engine: Connected MATLAB engine instance
        resolution: Image resolution in DPI (default 150)
        format: Output format - 'png' or 'svg' (default 'png')
        log_fn: Optional logging function (called with message strings)

    Returns:
        List of CapturedFigure objects with raw bytes and metadata
    """
    figures: List[CapturedFigure] = []

    def log(msg: str):
        if log_fn:
            log_fn(msg)

    try:
        # Find all figures except Derivux panel
        engine.evalc(FIND_FIGURES_CODE, nargout=0)
        num_figs = int(engine.eval("length(derivux_fig_handles_)", nargout=1))

        if num_figs == 0:
            return figures

        log(f"Capturing {num_figs} figure(s)")

        media_type = "image/png" if format == "png" else "image/svg+xml"

        for fig_number in range(1, num_figs + 1):
            try:
                captured = _capture_single_figure(
                    engine,
                    fig_number,
                    resolution,
                    format,
                    media_type,
                    log
                )
                if captured:
                    figures.append(captured)

            except Exception as fig_err:
                log(f"Failed to capture figure {fig_number}: {fig_err}")

        # Clean up temporary variable
        try:
            engine.evalc(CLEANUP_CODE, nargout=0)
        except Exception:
            pass

    except Exception as e:
        log(f"Figure capture failed: {e}")

    return figures


def _capture_single_figure(
    engine,
    fig_number: int,
    resolution: int,
    format: str,
    media_type: str,
    log: Callable[[str], None]
) -> Optional[CapturedFigure]:
    """Capture a single figure.

    Args:
        engine: MATLAB engine
        fig_number: 1-based figure index in derivux_fig_handles_
        resolution: DPI resolution
        format: 'png' or 'svg'
        media_type: MIME type for the format
        log: Logging function

    Returns:
        CapturedFigure or None if capture failed
    """
    # Extract figure name for caption
    caption = ""
    try:
        fig_name = engine.eval(
            f"get(derivux_fig_handles_({fig_number}), 'Name')",
            nargout=1
        )
        if fig_name and str(fig_name).strip():
            caption = str(fig_name).strip()
    except Exception:
        pass

    # Create temp file for export
    suffix = f".{format}"
    with tempfile.NamedTemporaryFile(suffix=suffix, delete=False) as f:
        temp_path = f.name

    try:
        # Force render and export
        engine.evalc("drawnow", nargout=0)

        if format == "svg":
            # SVG export requires 'ContentType' parameter
            engine.evalc(
                f"exportgraphics(derivux_fig_handles_({fig_number}), "
                f"'{temp_path}', 'ContentType', 'vector')",
                nargout=0
            )
        else:
            # PNG export with resolution
            engine.evalc(
                f"exportgraphics(derivux_fig_handles_({fig_number}), "
                f"'{temp_path}', 'Resolution', {resolution})",
                nargout=0
            )

        # Read the file
        with open(temp_path, "rb") as f:
            data = f.read()

        # Close figure after capturing to prevent accumulation
        try:
            engine.evalc(f"close(derivux_fig_handles_({fig_number}))", nargout=0)
        except Exception:
            pass

        alt_text = f"MATLAB figure: {caption}" if caption else f"MATLAB Figure {fig_number}"

        return CapturedFigure(
            data=data,
            media_type=media_type,
            caption=caption,
            alt_text=alt_text,
            source_tool="matlab_execute",
            figure_number=fig_number
        )

    finally:
        # Clean up temp file
        try:
            os.unlink(temp_path)
        except Exception:
            pass


def capture_specific_figure(
    engine,
    figure_handle: Any,
    resolution: int = 150,
    format: str = "png",
    caption: str = ""
) -> Optional[CapturedFigure]:
    """Capture a specific figure by handle.

    This is useful when you have a direct reference to a figure
    rather than wanting to capture all figures.

    Args:
        engine: MATLAB engine
        figure_handle: MATLAB figure handle
        resolution: DPI resolution
        format: 'png' or 'svg'
        caption: Optional caption

    Returns:
        CapturedFigure or None if capture failed
    """
    suffix = f".{format}"
    media_type = "image/png" if format == "png" else "image/svg+xml"

    with tempfile.NamedTemporaryFile(suffix=suffix, delete=False) as f:
        temp_path = f.name

    try:
        # Store handle in workspace
        engine.workspace["derivux_capture_fig_"] = figure_handle

        engine.evalc("drawnow", nargout=0)

        if format == "svg":
            engine.evalc(
                f"exportgraphics(derivux_capture_fig_, '{temp_path}', "
                f"'ContentType', 'vector')",
                nargout=0
            )
        else:
            engine.evalc(
                f"exportgraphics(derivux_capture_fig_, '{temp_path}', "
                f"'Resolution', {resolution})",
                nargout=0
            )

        with open(temp_path, "rb") as f:
            data = f.read()

        # Clean up workspace variable
        engine.evalc("clear derivux_capture_fig_", nargout=0)

        return CapturedFigure(
            data=data,
            media_type=media_type,
            caption=caption,
            alt_text=f"MATLAB figure: {caption}" if caption else "MATLAB Figure",
            source_tool="matlab_execute"
        )

    except Exception:
        return None

    finally:
        try:
            os.unlink(temp_path)
        except Exception:
            pass
