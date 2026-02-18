"""
Model Registry - Single source of truth for all Claude model definitions.

This module centralizes model metadata, default selections, and legacy ID
migration. All other modules should import from here rather than hardcoding
model IDs.

Pattern: frozen dataclass (same as agent/config.py) to prevent accidental
mutation of model definitions at runtime.
"""

from dataclasses import dataclass
from typing import Dict, List, Optional


@dataclass(frozen=True)
class ModelInfo:
    """Immutable model definition.

    Attributes:
        id: Canonical model ID (e.g. "claude-opus-4-6")
        family: Model family (e.g. "opus", "sonnet", "haiku")
        version: Version string (e.g. "4.6")
        display_name: Full display name (e.g. "Claude Opus 4.6")
        short_name: Short display name for status bar (e.g. "Opus 4.6")
        supports_extended_context: Whether model supports 1M token context beta
        max_output_tokens: Maximum output tokens supported
        is_recommended: Whether to show "(Recommended)" in UI
    """
    id: str
    family: str
    version: str
    display_name: str
    short_name: str
    supports_extended_context: bool
    max_output_tokens: int
    is_recommended: bool = False


# =============================================================================
# Model Definitions
# =============================================================================

MODELS: Dict[str, ModelInfo] = {
    "claude-opus-4-6": ModelInfo(
        id="claude-opus-4-6",
        family="opus",
        version="4.6",
        display_name="Claude Opus 4.6",
        short_name="Opus 4.6",
        supports_extended_context=True,
        max_output_tokens=128000,
        is_recommended=True,
    ),
    "claude-sonnet-4-5": ModelInfo(
        id="claude-sonnet-4-5",
        family="sonnet",
        version="4.5",
        display_name="Claude Sonnet 4.5",
        short_name="Sonnet 4.5",
        supports_extended_context=True,
        max_output_tokens=64000,
    ),
    "claude-haiku-4-5": ModelInfo(
        id="claude-haiku-4-5",
        family="haiku",
        version="4.5",
        display_name="Claude Haiku 4.5",
        short_name="Haiku 4.5",
        supports_extended_context=False,
        max_output_tokens=64000,
    ),
}

# Default model for primary user-facing sessions
DEFAULT_MODEL_ID = "claude-opus-4-6"

# Cost-efficient model for hidden/background agents
COST_EFFICIENT_MODEL_ID = "claude-sonnet-4-5"

# Extended context beta identifier
EXTENDED_CONTEXT_BETA = "context-1m-2025-08-07"


# =============================================================================
# Legacy Model ID Migrations
# =============================================================================

LEGACY_MIGRATIONS: Dict[str, str] = {
    # Opus 4.5 -> Opus 4.6 (Opus 4.5 is now legacy)
    "claude-opus-4-5": "claude-opus-4-6",
    "claude-opus-4-5-20250514": "claude-opus-4-6",
    "claude-opus-4-5-20251101": "claude-opus-4-6",
    # Sonnet date-stamped -> alias
    "claude-sonnet-4-5-20250514": "claude-sonnet-4-5",
    "claude-sonnet-4-5-20250929": "claude-sonnet-4-5",
    # Haiku date-stamped -> alias
    "claude-haiku-4-5-20250514": "claude-haiku-4-5",
    "claude-haiku-4-5-20251001": "claude-haiku-4-5",
}


# =============================================================================
# Helper Functions
# =============================================================================

def get_model(model_id: str) -> Optional[ModelInfo]:
    """Get model info by ID, checking migrations for legacy IDs.

    Args:
        model_id: Model ID (canonical or legacy)

    Returns:
        ModelInfo if found, None otherwise
    """
    # Try direct lookup first
    if model_id in MODELS:
        return MODELS[model_id]
    # Try migrating legacy ID
    migrated = LEGACY_MIGRATIONS.get(model_id)
    if migrated:
        return MODELS.get(migrated)
    return None


def migrate_model_id(model_id: str) -> str:
    """Migrate a legacy model ID to its current canonical form.

    If the ID is already canonical or unknown, returns it unchanged.

    Args:
        model_id: Model ID to migrate

    Returns:
        Canonical model ID
    """
    return LEGACY_MIGRATIONS.get(model_id, model_id)


def get_valid_model_ids() -> List[str]:
    """Get all valid canonical model IDs.

    Returns:
        List of canonical model ID strings
    """
    return list(MODELS.keys())


def get_models_for_ui() -> List[Dict[str, object]]:
    """Get model info formatted for UI consumption.

    Returns a list of dicts suitable for populating a dropdown/select,
    ordered with recommended model first.

    Returns:
        List of dicts with keys: id, displayName, shortName,
        supportsExtendedContext, isRecommended
    """
    models = []
    for info in MODELS.values():
        models.append({
            "id": info.id,
            "displayName": info.display_name,
            "shortName": info.short_name,
            "supportsExtendedContext": info.supports_extended_context,
            "isRecommended": info.is_recommended,
        })
    # Recommended models first
    models.sort(key=lambda m: (not m["isRecommended"], m["id"]))
    return models
