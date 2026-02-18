"""
Mock MATLAB engine for offline testing.

Provides a MockMatlabEngine that simulates MATLAB operations without
requiring an actual MATLAB installation.
"""

from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional
import re


@dataclass
class ExecutionRecord:
    """Record of a code execution."""
    code: str
    output: str
    success: bool
    error: Optional[str] = None


@dataclass
class MockVariable:
    """A mock MATLAB workspace variable."""
    name: str
    value: Any
    type: str = "double"
    size: str = "[1, 1]"


class MockMatlabEngine:
    """Mock MATLAB engine for testing without MATLAB installed.

    This mock engine:
    - Tracks workspace variables
    - Simulates basic MATLAB operations
    - Records all executed code for validation
    - Can be configured with initial workspace state
    """

    def __init__(self):
        self._connected: bool = False
        self._workspace: Dict[str, MockVariable] = {}
        self._execution_log: List[ExecutionRecord] = []
        self._figure_count: int = 0

    @property
    def is_available(self) -> bool:
        """Always available since it's a mock."""
        return True

    @property
    def is_connected(self) -> bool:
        """Check if 'connected' to the mock engine."""
        return self._connected

    def connect(self, shared_session: bool = True) -> bool:
        """Simulate connecting to MATLAB."""
        self._connected = True
        return True

    def disconnect(self) -> None:
        """Simulate disconnecting from MATLAB."""
        self._connected = False

    def eval(self, code: str, capture_output: bool = True) -> str:
        """Simulate executing MATLAB code.

        Args:
            code: MATLAB code to 'execute'.
            capture_output: Whether to return output.

        Returns:
            Simulated output string.
        """
        if not self._connected:
            self.connect()

        code = code.strip()
        output = ""
        success = True
        error = None

        try:
            # Handle common MATLAB commands
            output = self._simulate_command(code)
        except Exception as e:
            success = False
            error = str(e)
            output = f"Error: {error}"

        # Log the execution
        self._execution_log.append(ExecutionRecord(
            code=code,
            output=output,
            success=success,
            error=error
        ))

        return output if capture_output else ""

    def _simulate_command(self, code: str) -> str:
        """Simulate a MATLAB command and return output."""
        # Handle 'who' command
        if code.strip() == "who":
            if not self._workspace:
                return ""
            return " ".join(self._workspace.keys())

        # Handle 'whos' command
        if code.strip().startswith("whos"):
            match = re.match(r"whos\('(\w+)'\)", code)
            if match:
                var_name = match.group(1)
                if var_name in self._workspace:
                    var = self._workspace[var_name]
                    return f"  Name      Size            Bytes  Class     Attributes\n  {var.name}       {var.size}              8  {var.type}"
            return ""

        # Handle 'size' command
        size_match = re.match(r"size\((\w+)\)", code)
        if size_match:
            var_name = size_match.group(1)
            if var_name in self._workspace:
                var = self._workspace[var_name]
                # Parse size string like "[5, 5]" -> "5     5"
                size_str = var.size.strip("[]").replace(",", "")
                return size_str
            raise ValueError(f"Undefined function or variable '{var_name}'")

        # Handle 'class' command
        class_match = re.match(r"class\((\w+)\)", code)
        if class_match:
            var_name = class_match.group(1)
            if var_name in self._workspace:
                return self._workspace[var_name].type
            raise ValueError(f"Undefined function or variable '{var_name}'")

        # Handle 'eye' command (identity matrix)
        eye_match = re.match(r"(\w+)\s*=\s*eye\((\d+)\)", code)
        if eye_match:
            var_name = eye_match.group(1)
            n = int(eye_match.group(2))
            self._workspace[var_name] = MockVariable(
                name=var_name,
                value=f"eye({n})",
                type="double",
                size=f"[{n}, {n}]"
            )
            return ""

        # Handle 'zeros' command
        zeros_match = re.match(r"(\w+)\s*=\s*zeros\((\d+)(?:,\s*(\d+))?\)", code)
        if zeros_match:
            var_name = zeros_match.group(1)
            m = int(zeros_match.group(2))
            n = int(zeros_match.group(3)) if zeros_match.group(3) else m
            self._workspace[var_name] = MockVariable(
                name=var_name,
                value=f"zeros({m},{n})",
                type="double",
                size=f"[{m}, {n}]"
            )
            return ""

        # Handle 'ones' command
        ones_match = re.match(r"(\w+)\s*=\s*ones\((\d+)(?:,\s*(\d+))?\)", code)
        if ones_match:
            var_name = ones_match.group(1)
            m = int(ones_match.group(2))
            n = int(ones_match.group(3)) if ones_match.group(3) else m
            self._workspace[var_name] = MockVariable(
                name=var_name,
                value=f"ones({m},{n})",
                type="double",
                size=f"[{m}, {n}]"
            )
            return ""

        # Handle 'rand' command
        rand_match = re.match(r"(\w+)\s*=\s*rand\((\d+)(?:,\s*(\d+))?\)", code)
        if rand_match:
            var_name = rand_match.group(1)
            m = int(rand_match.group(2))
            n = int(rand_match.group(3)) if rand_match.group(3) else m
            self._workspace[var_name] = MockVariable(
                name=var_name,
                value=f"rand({m},{n})",
                type="double",
                size=f"[{m}, {n}]"
            )
            return ""

        # Handle 'linspace' command
        linspace_match = re.match(r"(\w+)\s*=\s*linspace\(([^,]+),\s*([^,]+),\s*(\d+)\)", code)
        if linspace_match:
            var_name = linspace_match.group(1)
            n = int(linspace_match.group(4))
            self._workspace[var_name] = MockVariable(
                name=var_name,
                value=f"linspace",
                type="double",
                size=f"[1, {n}]"
            )
            return ""

        # =====================================================================
        # Control System Toolbox functions
        # (Must be checked BEFORE generic assignment handler)
        # =====================================================================

        # tf() - Transfer function creation
        tf_match = re.match(r"(\w+)\s*=\s*tf\((.+)\)", code)
        if tf_match:
            var_name = tf_match.group(1)
            self._workspace[var_name] = MockVariable(
                name=var_name,
                value=f"tf({tf_match.group(2)})",
                type="tf",
                size="[1, 1]"
            )
            return ""

        # ss() - State-space model creation
        ss_match = re.match(r"(\w+)\s*=\s*ss\((.+)\)", code)
        if ss_match:
            var_name = ss_match.group(1)
            self._workspace[var_name] = MockVariable(
                name=var_name,
                value=f"ss({ss_match.group(2)})",
                type="ss",
                size="[1, 1]"
            )
            return ""

        # pid() / pidtune() - PID controller creation
        pid_match = re.match(r"(\w+)\s*=\s*(pid|pidtune)\((.+)\)", code)
        if pid_match:
            var_name = pid_match.group(1)
            func = pid_match.group(2)
            self._workspace[var_name] = MockVariable(
                name=var_name,
                value=f"{func}({pid_match.group(3)})",
                type="pid",
                size="[1, 1]"
            )
            return ""

        # margin() - Stability margins (multi-output form)
        margin_match = re.match(r"\[(\w+),\s*(\w+),\s*(\w+),\s*(\w+)\]\s*=\s*margin\((.+)\)", code)
        if margin_match:
            gm, pm, wcg, wcp = margin_match.group(1), margin_match.group(2), margin_match.group(3), margin_match.group(4)
            self._workspace[gm] = MockVariable(name=gm, value="6.02", type="double", size="[1, 1]")
            self._workspace[pm] = MockVariable(name=pm, value="45.0", type="double", size="[1, 1]")
            self._workspace[wcg] = MockVariable(name=wcg, value="10.0", type="double", size="[1, 1]")
            self._workspace[wcp] = MockVariable(name=wcp, value="3.14", type="double", size="[1, 1]")
            return ""

        # margin() - No-output form (display only)
        if re.match(r"margin\(", code):
            return "Gain Margin: 6.02 dB at 10.0 rad/s\nPhase Margin: 45.0 deg at 3.14 rad/s"

        # stepinfo() - Step response metrics
        stepinfo_match = re.match(r"(\w+)\s*=\s*stepinfo\((.+)\)", code)
        if stepinfo_match:
            var_name = stepinfo_match.group(1)
            self._workspace[var_name] = MockVariable(
                name=var_name,
                value="struct(RiseTime=0.5, SettlingTime=2.0, Overshoot=10.0, Peak=1.1, PeakTime=0.8)",
                type="struct",
                size="[1, 1]"
            )
            return ""

        # step() - Step response (data output form)
        step_data_match = re.match(r"\[(\w+),\s*(\w+)\]\s*=\s*step\((.+)\)", code)
        if step_data_match:
            y_var, t_var = step_data_match.group(1), step_data_match.group(2)
            self._workspace[y_var] = MockVariable(name=y_var, value="step_response_y", type="double", size="[100, 1]")
            self._workspace[t_var] = MockVariable(name=t_var, value="step_response_t", type="double", size="[100, 1]")
            return ""

        # step() - No-output form (plot only)
        if re.match(r"step\(", code):
            return ""

        # place() / acker() - Pole placement
        place_match = re.match(r"(\w+)\s*=\s*(place|acker)\((.+)\)", code)
        if place_match:
            var_name = place_match.group(1)
            self._workspace[var_name] = MockVariable(
                name=var_name,
                value="[1.0, 2.0, 3.0]",
                type="double",
                size="[1, 3]"
            )
            return ""

        # lqr() - Linear quadratic regulator
        lqr_match = re.match(r"\[(\w+),\s*(\w+),\s*(\w+)\]\s*=\s*lqr\((.+)\)", code)
        if lqr_match:
            k_var, s_var, e_var = lqr_match.group(1), lqr_match.group(2), lqr_match.group(3)
            self._workspace[k_var] = MockVariable(name=k_var, value="[1.0, 2.0]", type="double", size="[1, 2]")
            self._workspace[s_var] = MockVariable(name=s_var, value="lqr_S", type="double", size="[2, 2]")
            self._workspace[e_var] = MockVariable(name=e_var, value="[-1.0, -2.0]", type="double", size="[2, 1]")
            return ""

        # eig() - Eigenvalues
        eig_match = re.match(r"(\w+)\s*=\s*eig\((.+)\)", code)
        if eig_match:
            var_name = eig_match.group(1)
            self._workspace[var_name] = MockVariable(
                name=var_name,
                value="[-1.0+1.0i, -1.0-1.0i, -3.0]",
                type="double",
                size="[3, 1]"
            )
            return ""

        # butter() - Butterworth filter design
        butter_match = re.match(r"\[(\w+),\s*(\w+)\]\s*=\s*butter\((.+)\)", code)
        if butter_match:
            b_var, a_var = butter_match.group(1), butter_match.group(2)
            self._workspace[b_var] = MockVariable(name=b_var, value="[0.0675, 0.2025, 0.2025, 0.0675]", type="double", size="[1, 4]")
            self._workspace[a_var] = MockVariable(name=a_var, value="[1.0, -0.5, 0.333, -0.083]", type="double", size="[1, 4]")
            return ""

        # freqz() - Frequency response of digital filter
        freqz_match = re.match(r"\[(\w+),\s*(\w+)\]\s*=\s*freqz\((.+)\)", code)
        if freqz_match:
            h_var, w_var = freqz_match.group(1), freqz_match.group(2)
            self._workspace[h_var] = MockVariable(name=h_var, value="freqz_H", type="double", size="[512, 1]")
            self._workspace[w_var] = MockVariable(name=w_var, value="freqz_w", type="double", size="[512, 1]")
            return ""

        # bode(), rlocus(), nyquist() - Plotting commands (acknowledge)
        if any(re.match(rf"{cmd}\(", code) for cmd in ["bode", "rlocus", "nyquist"]):
            return ""

        # feedback() - Closed-loop transfer function
        feedback_match = re.match(r"(\w+)\s*=\s*feedback\((.+)\)", code)
        if feedback_match:
            var_name = feedback_match.group(1)
            self._workspace[var_name] = MockVariable(
                name=var_name,
                value=f"feedback({feedback_match.group(2)})",
                type="tf",
                size="[1, 1]"
            )
            return ""

        # series() / parallel() - System interconnection
        conn_match = re.match(r"(\w+)\s*=\s*(series|parallel)\((.+)\)", code)
        if conn_match:
            var_name = conn_match.group(1)
            func = conn_match.group(2)
            self._workspace[var_name] = MockVariable(
                name=var_name,
                value=f"{func}({conn_match.group(3)})",
                type="tf",
                size="[1, 1]"
            )
            return ""

        # pole() / zero() - System poles/zeros
        pz_match = re.match(r"(\w+)\s*=\s*(pole|zero)\((.+)\)", code)
        if pz_match:
            var_name = pz_match.group(1)
            self._workspace[var_name] = MockVariable(
                name=var_name,
                value="[-1.0+1.0i, -1.0-1.0i]",
                type="double",
                size="[2, 1]"
            )
            return ""

        # =====================================================================
        # Generic handlers (must come AFTER specific function matchers)
        # =====================================================================

        # Handle simple variable assignment (e.g., x = 5)
        assign_match = re.match(r"(\w+)\s*=\s*(.+)", code)
        if assign_match:
            var_name = assign_match.group(1)
            value_str = assign_match.group(2).strip().rstrip(";")
            self._workspace[var_name] = MockVariable(
                name=var_name,
                value=value_str,
                type="double",
                size="[1, 1]"
            )
            return ""

        # Handle 'figure' command
        if code.strip().startswith("figure"):
            self._figure_count += 1
            return ""

        # Handle 'close' command
        if code.strip().startswith("close"):
            return ""

        # Handle plotting commands (just acknowledge them)
        if any(cmd in code for cmd in ["plot", "surf", "mesh", "contour", "bar", "histogram", "scatter"]):
            return ""

        # Handle 'print' and 'saveas' commands
        if code.strip().startswith("print") or code.strip().startswith("saveas"):
            return ""

        # Handle 'findall' for figure handles
        if "findall" in code and "figure" in code:
            return ""

        # Handle 'num2str' command
        if code.strip().startswith("num2str"):
            return ""

        # Handle 'disp' command
        disp_match = re.match(r"disp\((['\"]?)(.+)\1\)", code)
        if disp_match:
            return disp_match.group(2)

        # Handle 'fprintf' command
        if code.strip().startswith("fprintf"):
            return "[fprintf output]"

        # Default: just acknowledge execution
        return f"Code executed: {code[:50]}..." if len(code) > 50 else f"Code executed: {code}"

    def get_variable(self, name: str) -> Any:
        """Get a variable from the mock workspace."""
        if name not in self._workspace:
            raise ValueError(f"Undefined function or variable '{name}'")
        return self._workspace[name].value

    def set_variable(self, name: str, value: Any) -> None:
        """Set a variable in the mock workspace."""
        self._workspace[name] = MockVariable(
            name=name,
            value=value,
            type=type(value).__name__,
            size="[1, 1]"
        )

    def list_variables(self) -> List[str]:
        """List all variables in the mock workspace."""
        return list(self._workspace.keys())

    def get_variable_info(self, name: str) -> dict:
        """Get information about a variable."""
        if name not in self._workspace:
            return {"name": name, "size": "", "class": "", "bytes": 0}

        var = self._workspace[name]
        return {
            "name": var.name,
            "size": var.size,
            "class": var.type,
            "bytes": 8
        }

    def save_figure(self, filename: str, format: str = "png") -> str:
        """Simulate saving a figure."""
        return f"{filename}.{format}"

    # Methods for test setup and validation

    def setup_workspace(self, variables: List[MockVariable]) -> None:
        """Setup initial workspace state for testing.

        Args:
            variables: List of MockVariable objects to add to workspace.
        """
        for var in variables:
            self._workspace[var.name] = var

    def get_execution_log(self) -> List[ExecutionRecord]:
        """Get the log of all executed commands.

        Returns:
            List of ExecutionRecord objects.
        """
        return self._execution_log.copy()

    def clear_execution_log(self) -> None:
        """Clear the execution log."""
        self._execution_log.clear()

    def reset(self) -> None:
        """Reset the mock engine to initial state."""
        self._workspace.clear()
        self._execution_log.clear()
        self._figure_count = 0
        self._connected = False


# Global mock engine instance
_mock_engine: Optional[MockMatlabEngine] = None
_original_get_engine = None


def get_mock_engine() -> MockMatlabEngine:
    """Get the global mock MATLAB engine instance.

    Returns:
        MockMatlabEngine instance.
    """
    global _mock_engine
    if _mock_engine is None:
        _mock_engine = MockMatlabEngine()
    return _mock_engine


def inject_mock_engine() -> MockMatlabEngine:
    """Inject the mock engine into the matlab_engine module.

    This replaces the real get_engine function with one that returns
    the mock engine, allowing offline testing.

    Note: The legacy derivux.matlab_engine module was refactored into
    derivux.engine.subprocess_client. If the old module is not found,
    we still return a usable mock engine (used directly by E2E agent
    and standalone agent).

    Returns:
        The mock engine instance.
    """
    global _original_get_engine

    mock = get_mock_engine()

    try:
        from derivux import matlab_engine

        # Save original if not already saved
        if _original_get_engine is None:
            _original_get_engine = matlab_engine.get_engine

        matlab_engine.get_engine = lambda: mock
    except (ImportError, AttributeError):
        # matlab_engine module was refactored away; mock is used directly
        pass

    return mock


def restore_real_engine() -> None:
    """Restore the real MATLAB engine after mock injection."""
    global _original_get_engine

    if _original_get_engine is not None:
        try:
            from derivux import matlab_engine
            matlab_engine.get_engine = _original_get_engine
        except (ImportError, AttributeError):
            pass
        _original_get_engine = None
