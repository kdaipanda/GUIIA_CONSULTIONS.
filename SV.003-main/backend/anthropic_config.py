"""Configuración compartida para llamadas a Anthropic."""
from __future__ import annotations

import os
from typing import Optional


ANTHROPIC_MODEL_DEFAULT = "claude-sonnet-5-5"

# Modelos retirados / previos; se remapean al default actual para todos los flujos.
DEPRECATED_ANTHROPIC_MODELS = {
    "claude-sonnet-4-6": ANTHROPIC_MODEL_DEFAULT,
    "claude-sonnet-4-5": ANTHROPIC_MODEL_DEFAULT,
    "claude-sonnet-4-5-20250929": ANTHROPIC_MODEL_DEFAULT,
    "claude-sonnet-4-20250514": ANTHROPIC_MODEL_DEFAULT,
    "claude-3-5-sonnet-20241022": ANTHROPIC_MODEL_DEFAULT,
    "claude-3-5-sonnet-latest": ANTHROPIC_MODEL_DEFAULT,
}


def resolve_anthropic_model(raw: Optional[str]) -> str:
    model = (raw or "").strip() or ANTHROPIC_MODEL_DEFAULT
    return DEPRECATED_ANTHROPIC_MODELS.get(model, model)


def configured_anthropic_model() -> str:
    return resolve_anthropic_model(os.getenv("ANTHROPIC_MODEL"))
