"""
Unit tests for the centralized Model Registry.
"""

import pytest
from ..config.models import (
    ModelInfo,
    MODELS,
    DEFAULT_MODEL_ID,
    COST_EFFICIENT_MODEL_ID,
    EXTENDED_CONTEXT_BETA,
    LEGACY_MIGRATIONS,
    get_model,
    migrate_model_id,
    get_valid_model_ids,
    get_models_for_ui,
)


class TestModelInfo:
    """Tests for the ModelInfo frozen dataclass."""

    def test_frozen(self):
        """ModelInfo instances should be immutable."""
        model = MODELS["claude-opus-4-6"]
        with pytest.raises(AttributeError):
            model.id = "something-else"

    def test_all_models_have_required_fields(self):
        """Every model in the registry must have all fields populated."""
        for model_id, info in MODELS.items():
            assert info.id == model_id
            assert info.family in ("opus", "sonnet", "haiku")
            assert info.version
            assert info.display_name
            assert info.short_name
            assert info.max_output_tokens > 0


class TestDefaults:
    """Tests for default model constants."""

    def test_default_model_is_opus_4_6(self):
        assert DEFAULT_MODEL_ID == "claude-opus-4-6"

    def test_cost_efficient_is_sonnet(self):
        assert COST_EFFICIENT_MODEL_ID == "claude-sonnet-4-5"

    def test_default_model_exists_in_registry(self):
        assert DEFAULT_MODEL_ID in MODELS

    def test_cost_efficient_exists_in_registry(self):
        assert COST_EFFICIENT_MODEL_ID in MODELS

    def test_exactly_one_recommended_model(self):
        recommended = [m for m in MODELS.values() if m.is_recommended]
        assert len(recommended) == 1
        assert recommended[0].id == DEFAULT_MODEL_ID


class TestExtendedContext:
    """Tests for extended context support flags."""

    def test_opus_supports_extended_context(self):
        assert MODELS["claude-opus-4-6"].supports_extended_context is True

    def test_sonnet_supports_extended_context(self):
        assert MODELS["claude-sonnet-4-5"].supports_extended_context is True

    def test_haiku_does_not_support_extended_context(self):
        assert MODELS["claude-haiku-4-5"].supports_extended_context is False

    def test_beta_string_format(self):
        assert EXTENDED_CONTEXT_BETA == "context-1m-2025-08-07"


class TestGetModel:
    """Tests for get_model() lookup."""

    def test_canonical_id(self):
        model = get_model("claude-opus-4-6")
        assert model is not None
        assert model.id == "claude-opus-4-6"

    def test_legacy_id_resolves(self):
        model = get_model("claude-opus-4-5")
        assert model is not None
        assert model.id == "claude-opus-4-6"

    def test_date_stamped_legacy_resolves(self):
        model = get_model("claude-opus-4-5-20251101")
        assert model is not None
        assert model.id == "claude-opus-4-6"

    def test_unknown_returns_none(self):
        assert get_model("claude-unknown-1-0") is None


class TestMigrateModelId:
    """Tests for migrate_model_id()."""

    def test_opus_4_5_migrates_to_4_6(self):
        assert migrate_model_id("claude-opus-4-5") == "claude-opus-4-6"

    def test_opus_date_stamped_migrates(self):
        assert migrate_model_id("claude-opus-4-5-20250514") == "claude-opus-4-6"
        assert migrate_model_id("claude-opus-4-5-20251101") == "claude-opus-4-6"

    def test_sonnet_date_stamped_migrates(self):
        assert migrate_model_id("claude-sonnet-4-5-20250514") == "claude-sonnet-4-5"
        assert migrate_model_id("claude-sonnet-4-5-20250929") == "claude-sonnet-4-5"

    def test_haiku_date_stamped_migrates(self):
        assert migrate_model_id("claude-haiku-4-5-20250514") == "claude-haiku-4-5"
        assert migrate_model_id("claude-haiku-4-5-20251001") == "claude-haiku-4-5"

    def test_canonical_id_unchanged(self):
        assert migrate_model_id("claude-opus-4-6") == "claude-opus-4-6"
        assert migrate_model_id("claude-sonnet-4-5") == "claude-sonnet-4-5"

    def test_unknown_id_unchanged(self):
        assert migrate_model_id("claude-future-5-0") == "claude-future-5-0"


class TestGetValidModelIds:
    """Tests for get_valid_model_ids()."""

    def test_returns_all_canonical_ids(self):
        ids = get_valid_model_ids()
        assert "claude-opus-4-6" in ids
        assert "claude-sonnet-4-5" in ids
        assert "claude-haiku-4-5" in ids

    def test_does_not_include_legacy_ids(self):
        ids = get_valid_model_ids()
        assert "claude-opus-4-5" not in ids
        assert "claude-opus-4-5-20251101" not in ids


class TestGetModelsForUI:
    """Tests for get_models_for_ui()."""

    def test_returns_list_of_dicts(self):
        models = get_models_for_ui()
        assert isinstance(models, list)
        assert len(models) == len(MODELS)
        for m in models:
            assert "id" in m
            assert "displayName" in m
            assert "shortName" in m
            assert "supportsExtendedContext" in m
            assert "isRecommended" in m

    def test_recommended_model_first(self):
        models = get_models_for_ui()
        assert models[0]["isRecommended"] is True
        assert models[0]["id"] == "claude-opus-4-6"
