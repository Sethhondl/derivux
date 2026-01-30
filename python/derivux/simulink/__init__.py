"""Simulink tools module.

Provides tools for Simulink model manipulation and simulation:
- SimulinkModelTool: Load, query, and manage models
- SimulinkModifyTool: Modify blocks and connections
- SimulinkLayoutTool: Optimize diagram layout
- SimulinkCaptureTool: Export diagrams as images/HTML
- SimulinkHierarchyTool: Analyze model reference structures
- SimulinkSimulateTool: Run simulations with parameter control
"""

from .model import (
    SimulinkModelTool,
    SimulinkModifyTool,
)

from .layout import (
    SimulinkLayoutTool,
)

from .capture import (
    SimulinkCaptureTool,
)

from .hierarchy import (
    SimulinkHierarchyTool,
)

from .simulation import (
    SimulinkSimulateTool,
    SimulinkQuickSimTool,
)

__all__ = [
    # Model management
    "SimulinkModelTool",
    "SimulinkModifyTool",
    # Layout
    "SimulinkLayoutTool",
    # Capture
    "SimulinkCaptureTool",
    # Hierarchy
    "SimulinkHierarchyTool",
    # Simulation
    "SimulinkSimulateTool",
    "SimulinkQuickSimTool",
]


def get_all_simulink_tools():
    """Get all Simulink tool classes.

    Returns:
        List of tool classes for registration
    """
    return [
        SimulinkModelTool,
        SimulinkModifyTool,
        SimulinkLayoutTool,
        SimulinkCaptureTool,
        SimulinkHierarchyTool,
        SimulinkSimulateTool,
        SimulinkQuickSimTool,
    ]
