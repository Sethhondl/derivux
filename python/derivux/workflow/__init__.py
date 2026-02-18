"""
Workflow Engine - Pre-built workflows for common engineering tasks.

This module provides a workflow system that encodes expert engineering
patterns directly into Derivux. Workflows guide mechanical engineers
through complex multi-step tasks like:

- Model Validation: Compare Simulink models to experimental data
- Filter Design: Design and validate digital filters
- PID Controller Design: Classical control system design

Key Components:
- WorkflowDefinition: Immutable workflow specification (from YAML)
- WorkflowStep: Individual step in a workflow
- WorkflowEngine: Executes workflows and manages state
- WorkflowParser: Parses YAML workflow definitions

Design Philosophy:
The goal is to encode power-user patterns directly into the system so
mechanical engineers get expert outcomes without needing to learn
prompt engineering. Workflows provide:
1. Guided step-by-step process
2. Automatic context gathering
3. Built-in verification checkpoints
4. Interactive refinement via Question Groups
"""

from .parser import (
    WorkflowDefinition,
    WorkflowStep,
    WorkflowCheckpoint,
    WorkflowQuestionGroup,
    parse_workflow,
    load_workflow,
    load_all_workflows,
)

from .engine import (
    WorkflowEngine,
    WorkflowState,
    StepStatus,
)

__all__ = [
    # Parser
    "WorkflowDefinition",
    "WorkflowStep",
    "WorkflowCheckpoint",
    "WorkflowQuestionGroup",
    "parse_workflow",
    "load_workflow",
    "load_all_workflows",
    # Engine
    "WorkflowEngine",
    "WorkflowState",
    "StepStatus",
]
