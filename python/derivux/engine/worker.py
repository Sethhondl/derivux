"""MATLAB Engine Worker - Subprocess for MATLAB code execution.

This module runs as a SEPARATE PROCESS to execute MATLAB code.
It avoids the deadlock that occurs when Python (called by MATLAB)
tries to connect back to MATLAB via the Engine API.

Architecture:
    MATLAB Process                    Engine Worker Process
    ┌─────────────────┐              ┌─────────────────────┐
    │ DerivuxApp      │              │ EngineWorker        │
    │ MatlabBridge    │◄── pipes ───►│ matlab.engine API   │
    │ (Python in-proc)│              │ (can connect!)      │
    └─────────────────┘              └─────────────────────┘

The worker communicates via stdin/stdout JSON messages.
Stderr is used for structured JSON logging (parsed by SubprocessClient).

Logging Format:
    LOG:{"level":"info","component":"Worker","event":"connected","data":{...}}

This allows the parent process to parse and route logs to the main logger.
"""

import json
import sys
import tempfile
import traceback
import os
from datetime import datetime, timezone
from typing import Optional, List, Dict, Any

# MATLAB code for figure suppression
FIGURE_SUPPRESSION_CODE = """\
set(0, 'DefaultFigureCreateFcn', @(fig,~) set(fig, 'Visible', 'off'));
set(0, 'DefaultFigureVisible', 'off');
"""

TIMER_START_CODE = """\
derivux_vis_timer_ = timer('ExecutionMode', 'fixedRate', ...
    'Period', 0.05, 'Tag', 'derivux_vis_guard', ...
    'TimerFcn', @(~,~) arrayfun(@(f) set(f, 'Visible', 'off'), ...
        findall(groot, 'Type', 'figure', 'Visible', 'on', ...
        '-not', 'Name', 'Derivux')));
start(derivux_vis_timer_);
"""

TIMER_STOP_CODE = """\
try
    derivux_timers_ = timerfindall('Tag', 'derivux_vis_guard');
    if ~isempty(derivux_timers_)
        stop(derivux_timers_); delete(derivux_timers_);
    end
    clear derivux_vis_timer_ derivux_timers_;
catch; end
"""


def log_structured(level: str, event: str, data: Optional[Dict[str, Any]] = None) -> None:
    """Send a structured log message via stderr.

    The parent process (SubprocessClient) parses these and routes
    them to the main Derivux logging system.

    Args:
        level: Log level (debug, info, warn, error)
        event: Event name (e.g., 'connected', 'figure_captured')
        data: Optional dictionary of event data
    """
    msg = {
        "level": level,
        "component": "Worker",
        "event": event,
        "data": data or {},
        "timestamp": datetime.now(timezone.utc).isoformat().replace("+00:00", "Z")
    }
    print(f"LOG:{json.dumps(msg)}", file=sys.stderr, flush=True)


def log_debug(event: str, data: Optional[Dict[str, Any]] = None) -> None:
    """Log a debug message."""
    log_structured("debug", event, data)


def log_info(event: str, data: Optional[Dict[str, Any]] = None) -> None:
    """Log an info message."""
    log_structured("info", event, data)


def log_warn(event: str, data: Optional[Dict[str, Any]] = None) -> None:
    """Log a warning message."""
    log_structured("warn", event, data)


def log_error(event: str, data: Optional[Dict[str, Any]] = None) -> None:
    """Log an error message."""
    log_structured("error", event, data)


def _setup_figure_suppression(engine) -> None:
    """Install CreateFcn + DefaultFigureVisible to suppress all figure popups."""
    engine.evalc(FIGURE_SUPPRESSION_CODE, nargout=0)


def run_worker():
    """Main worker loop - reads commands from stdin, writes results to stdout."""
    import matlab.engine

    engine = None
    session_name = None

    def send_response(response: dict):
        """Send JSON response to parent process."""
        print(json.dumps(response), flush=True)

    def send_error(request_id: str, error: str):
        """Send error response."""
        send_response({
            "request_id": request_id,
            "success": False,
            "error": error,
            "output": "",
            "figures": []
        })

    # Read commands from stdin
    for line in sys.stdin:
        line = line.strip()
        if not line:
            continue

        try:
            cmd = json.loads(line)
        except json.JSONDecodeError as e:
            send_response({"error": f"Invalid JSON: {e}", "success": False})
            continue

        cmd_type = cmd.get("type")
        request_id = cmd.get("request_id", "unknown")

        try:
            if cmd_type == "connect":
                # Connect to shared MATLAB session
                session_name = cmd.get("session_name")
                if session_name:
                    engine = matlab.engine.connect_matlab(session_name)
                else:
                    # Find and connect to first available session
                    sessions = matlab.engine.find_matlab()
                    if sessions:
                        session_name = sessions[0]
                        engine = matlab.engine.connect_matlab(session_name)
                    else:
                        send_error(request_id, "No shared MATLAB sessions found")
                        continue

                # Suppress figure pop-ups globally for this session
                _setup_figure_suppression(engine)

                log_info("connected", {"session": session_name})
                send_response({
                    "request_id": request_id,
                    "success": True,
                    "session_name": session_name
                })

            elif cmd_type == "execute":
                # Execute MATLAB code
                if engine is None:
                    send_error(request_id, "Not connected to MATLAB")
                    continue

                code = cmd.get("code", "")
                capture_figures = cmd.get("capture_figures", False)
                resolution = cmd.get("resolution", 300)

                # Re-assert figure suppression before each execution
                try:
                    _setup_figure_suppression(engine)
                except Exception:
                    pass

                # Start visibility guard timer
                timer_started = False
                try:
                    engine.evalc(TIMER_START_CODE, nargout=0)
                    timer_started = True
                except Exception:
                    log_warn("timer_start_failed", {})

                # Execute code and capture output
                try:
                    output = engine.evalc(code, nargout=1)
                except Exception as exec_err:
                    log_error("code_execution_failed", {"error": str(exec_err)})
                    if timer_started:
                        try:
                            engine.evalc(TIMER_STOP_CODE, nargout=0)
                        except Exception:
                            pass
                    send_error(request_id, str(exec_err))
                    continue

                # Stop timer
                if timer_started:
                    try:
                        engine.evalc(TIMER_STOP_CODE, nargout=0)
                    except Exception:
                        pass

                # Force any remaining visible figures invisible
                try:
                    engine.evalc("""
                        derivux_open_ = findall(groot, 'Type', 'figure', ...
                            'Visible', 'on', '-not', 'Name', 'Derivux');
                        arrayfun(@(f) set(f, 'Visible', 'off'), derivux_open_);
                        clear derivux_open_;
                    """, nargout=0)
                except Exception:
                    pass

                # Capture figures if requested
                figures = []
                if capture_figures:
                    figures = capture_matlab_figures(engine, resolution)

                log_debug("execute_complete", {
                    "output_length": len(output) if output else 0,
                    "figure_count": len(figures)
                })

                send_response({
                    "request_id": request_id,
                    "success": True,
                    "output": output or "",
                    "figures": figures
                })

            elif cmd_type == "eval":
                # Simple eval (return value)
                if engine is None:
                    send_error(request_id, "Not connected to MATLAB")
                    continue

                expression = cmd.get("expression", "")
                try:
                    result = engine.eval(expression, nargout=1)
                    # Convert MATLAB types to Python
                    if hasattr(result, 'tolist'):
                        result = result.tolist()
                    send_response({
                        "request_id": request_id,
                        "success": True,
                        "result": result
                    })
                except Exception as eval_err:
                    send_error(request_id, str(eval_err))

            elif cmd_type == "whos":
                # Get workspace variables
                if engine is None:
                    send_error(request_id, "Not connected to MATLAB")
                    continue

                try:
                    output = engine.evalc("whos", nargout=1)
                    send_response({
                        "request_id": request_id,
                        "success": True,
                        "output": output or ""
                    })
                except Exception as whos_err:
                    send_error(request_id, str(whos_err))

            elif cmd_type == "ping":
                # Health check
                connected = engine is not None
                send_response({
                    "request_id": request_id,
                    "success": True,
                    "connected": connected,
                    "session_name": session_name
                })

            elif cmd_type == "quit":
                # Graceful shutdown - clean up any stale visibility guard timers
                try:
                    engine.evalc(TIMER_STOP_CODE, nargout=0)
                except Exception:
                    pass
                log_info("shutdown", {})
                send_response({
                    "request_id": request_id,
                    "success": True
                })
                break

            else:
                send_error(request_id, f"Unknown command type: {cmd_type}")

        except Exception as e:
            log_error("worker_error", {
                "error": str(e),
                "traceback": traceback.format_exc()
            })
            send_error(request_id, f"Worker error: {e}\n{traceback.format_exc()}")

    # Cleanup
    if engine is not None:
        try:
            engine.quit()
        except Exception:
            pass


def capture_matlab_figures(engine, resolution: int = 300) -> List[Dict[str, Any]]:
    """Capture all MATLAB figures as PNG images.

    Uses exportgraphics() which works for both traditional figures
    and uifigures (App Designer figures). Only excludes the Derivux
    panel by name.

    Args:
        engine: Connected MATLAB engine instance
        resolution: Image resolution in DPI (72-600). Default 300.

    Returns:
        List of figure data dicts with file_path, media_type, etc.
        The file_path contains the temp file location for the parent
        process to read and encode.
    """
    figures: List[Dict[str, Any]] = []

    try:
        # Find all figures except Derivux panel
        engine.evalc("""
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
        """, nargout=0)

        num_figs = int(engine.eval("length(derivux_fig_handles_)", nargout=1))

        if num_figs == 0:
            return figures

        log_info("capturing_figures", {"count": num_figs})

        # Defense-in-depth: Force all captured figures invisible
        # Handles user code that explicitly called figure('Visible','on')
        try:
            engine.evalc("""
                for derivux_i_ = 1:length(derivux_fig_handles_)
                    set(derivux_fig_handles_(derivux_i_), 'Visible', 'off');
                end
            """, nargout=0)
        except Exception:
            log_warn("force_invisible_failed", {})

        for fig_number in range(1, num_figs + 1):
            try:
                # Extract figure title/name for caption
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

                # Save figure to temp file
                with tempfile.NamedTemporaryFile(suffix='.png', delete=False) as f:
                    temp_path = f.name

                # Per-figure defense: ensure invisible before rendering
                try:
                    engine.evalc(
                        f"set(derivux_fig_handles_({fig_number}), 'Visible', 'off')",
                        nargout=0
                    )
                except Exception:
                    pass

                # Use exportgraphics() - works for both figures AND uifigures
                engine.evalc("drawnow", nargout=0)
                engine.evalc(
                    f"exportgraphics(derivux_fig_handles_({fig_number}), "
                    f"'{temp_path}', 'Resolution', {resolution})",
                    nargout=0
                )

                # Check for suspiciously small images (blank PNGs are typically <2KB)
                file_size = os.path.getsize(temp_path)
                if file_size < 2048:
                    log_warn("possible_blank_image", {
                        "figure_number": fig_number,
                        "file_size": file_size,
                    })

                figure_data = {
                    "type": "image",
                    "media_type": "image/png",
                    "file_path": temp_path,
                    "source_tool": "matlab_execute",
                    "figure_number": fig_number
                }
                if file_size < 2048:
                    figure_data["warning"] = "Image may be blank (file size < 2KB)"
                if caption:
                    figure_data["caption"] = caption
                    figure_data["alt_text"] = f"MATLAB figure: {caption}"
                else:
                    figure_data["alt_text"] = f"MATLAB Figure {fig_number}"

                figures.append(figure_data)

                log_debug("figure_captured", {
                    "figure_number": fig_number,
                    "has_caption": bool(caption),
                    "temp_path": temp_path
                })

                # Close figure after capturing to prevent accumulation
                try:
                    engine.evalc(f"close(derivux_fig_handles_({fig_number}))", nargout=0)
                except Exception:
                    pass

            except Exception as fig_err:
                log_warn("figure_capture_failed", {
                    "figure_number": fig_number,
                    "error": str(fig_err)
                })
                # Clean up temp file if it was created before the failure
                try:
                    if temp_path and os.path.exists(temp_path):
                        os.unlink(temp_path)
                except (OSError, UnboundLocalError):
                    pass

        # Clean up temporary variable
        try:
            engine.evalc("clear derivux_fig_handles_", nargout=0)
        except Exception:
            pass

    except Exception as e:
        log_error("figure_capture_error", {"error": str(e)})

    return figures


if __name__ == "__main__":
    run_worker()
