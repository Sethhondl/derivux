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
Stderr is used for logging (captured by subprocess client).
"""

import json
import sys
import tempfile
import traceback
from typing import Optional


def log(message: str) -> None:
    """Log a message to stderr (captured by parent process)."""
    print(f"[worker] {message}", file=sys.stderr, flush=True)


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
                engine.evalc("set(0, 'DefaultFigureVisible', 'off')", nargout=0)

                log(f"Connected to MATLAB session: {session_name}")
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

                # Execute code and capture output
                try:
                    output = engine.evalc(code, nargout=1)
                except Exception as exec_err:
                    log(f"Code execution failed: {exec_err}")
                    send_error(request_id, str(exec_err))
                    continue

                # Capture figures if requested
                figures = []
                if capture_figures:
                    figures = capture_matlab_figures(engine)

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
                # Graceful shutdown
                log("Shutting down")
                send_response({
                    "request_id": request_id,
                    "success": True
                })
                break

            else:
                send_error(request_id, f"Unknown command type: {cmd_type}")

        except Exception as e:
            send_error(request_id, f"Worker error: {e}\n{traceback.format_exc()}")

    # Cleanup
    if engine is not None:
        try:
            engine.quit()
        except Exception:
            pass


def capture_matlab_figures(engine) -> list:
    """Capture all MATLAB figures as PNG images.

    Uses exportgraphics() which works for both traditional figures
    and uifigures (App Designer figures). Only excludes the Derivux
    panel by name.

    Args:
        engine: Connected MATLAB engine instance

    Returns:
        List of figure data dicts with file_path, media_type, etc.
    """
    figures = []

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

        log(f"Capturing {num_figs} figure(s)")

        for fig_number in range(1, num_figs + 1):
            try:
                # Extract figure title/name for caption
                caption = None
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

                # Use exportgraphics() - works for both figures AND uifigures
                engine.evalc("drawnow", nargout=0)
                engine.evalc(
                    f"exportgraphics(derivux_fig_handles_({fig_number}), "
                    f"'{temp_path}', 'Resolution', 150)",
                    nargout=0
                )

                figure_data = {
                    "type": "image",
                    "media_type": "image/png",
                    "file_path": temp_path,
                    "source_tool": "matlab_execute"
                }
                if caption:
                    figure_data["caption"] = caption
                    figure_data["alt_text"] = f"MATLAB figure: {caption}"
                else:
                    figure_data["alt_text"] = f"MATLAB Figure {fig_number}"

                figures.append(figure_data)

                # Close figure after capturing to prevent accumulation
                try:
                    engine.evalc(f"close(derivux_fig_handles_({fig_number}))", nargout=0)
                except Exception:
                    pass

            except Exception as fig_err:
                log(f"Failed to capture figure {fig_number}: {fig_err}")

        # Clean up temporary variable
        try:
            engine.evalc("clear derivux_fig_handles_", nargout=0)
        except Exception:
            pass

    except Exception as e:
        log(f"Figure capture failed: {e}")

    return figures


if __name__ == "__main__":
    run_worker()
