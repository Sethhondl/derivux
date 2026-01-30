"""MATLAB tools module.

Provides tools for MATLAB code execution and analysis:
- MatlabExecuteTool: Execute MATLAB code with tracking
- MatlabEvalTool: Quick evaluation without tracking
- MatlabWorkspaceTool: Workspace management
- MatlabCodeIntelligenceTool: Code navigation and analysis
- MatlabHelpTool: Documentation lookup
"""

from .execute import (
    MatlabExecuteTool,
    MatlabEvalTool,
)

from .workspace import (
    MatlabWorkspaceTool,
    MatlabWhosTool,
)

from .intelligence import (
    MatlabCodeIntelligenceTool,
    MatlabHelpTool,
)

__all__ = [
    # Execution
    "MatlabExecuteTool",
    "MatlabEvalTool",
    # Workspace
    "MatlabWorkspaceTool",
    "MatlabWhosTool",
    # Intelligence
    "MatlabCodeIntelligenceTool",
    "MatlabHelpTool",
]


def get_all_matlab_tools():
    """Get all MATLAB tool classes.

    Returns:
        List of tool classes for registration
    """
    return [
        MatlabExecuteTool,
        MatlabEvalTool,
        MatlabWorkspaceTool,
        MatlabWhosTool,
        MatlabCodeIntelligenceTool,
        MatlabHelpTool,
    ]
