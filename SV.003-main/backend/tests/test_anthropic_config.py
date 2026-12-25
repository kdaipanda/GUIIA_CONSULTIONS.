from anthropic_config import ANTHROPIC_MODEL_DEFAULT, configured_anthropic_model
from owner_llm import owner_anthropic_model
from voice_guide import voice_anthropic_model


def test_configured_model_remaps_deprecated_env(monkeypatch):
    monkeypatch.setenv("ANTHROPIC_MODEL", "claude-sonnet-4-6")
    assert configured_anthropic_model() == ANTHROPIC_MODEL_DEFAULT


def test_owner_flow_uses_shared_model_remap(monkeypatch):
    monkeypatch.setenv("ANTHROPIC_MODEL", "claude-sonnet-4-6")
    assert owner_anthropic_model() == ANTHROPIC_MODEL_DEFAULT


def test_voice_flow_uses_shared_model_remap(monkeypatch):
    monkeypatch.setenv("ANTHROPIC_MODEL", "claude-sonnet-4-6")
    assert voice_anthropic_model() == ANTHROPIC_MODEL_DEFAULT
