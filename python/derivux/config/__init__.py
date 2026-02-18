"""
Configuration System - Load configs from multiple sources with precedence.

Provides:
- ConfigLoader: Load and merge configuration from files
- MarkdownParser: Parse markdown agent files with YAML frontmatter
- AgentDefinition: Parsed agent definition from markdown

Configuration precedence (low → high):
1. ~/.derivux/config.json (global defaults)
2. .derivux/config.json (project config)
3. .derivux/agents/*.md (agent definitions)
4. Runtime overrides
"""

from .loader import ConfigLoader, load_config
from .markdown import MarkdownParser, AgentDefinition
from .models import (
    ModelInfo,
    DEFAULT_MODEL_ID,
    COST_EFFICIENT_MODEL_ID,
    get_model,
    get_valid_model_ids,
    migrate_model_id,
    get_models_for_ui,
)

__all__ = [
    "ConfigLoader",
    "load_config",
    "MarkdownParser",
    "AgentDefinition",
    "ModelInfo",
    "DEFAULT_MODEL_ID",
    "COST_EFFICIENT_MODEL_ID",
    "get_model",
    "get_valid_model_ids",
    "migrate_model_id",
    "get_models_for_ui",
]
