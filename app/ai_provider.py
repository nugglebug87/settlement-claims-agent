"""Provider selection for OpenAI-compatible inference APIs."""

from dataclasses import dataclass

from app.config import settings


@dataclass(frozen=True)
class AIProvider:
    name: str
    base_url: str
    api_key: str
    model: str


def resolve_ai_provider() -> AIProvider:
    """Select the configured provider without exposing credentials to callers."""
    selected = settings.ai_provider.strip().lower()
    if selected not in {"auto", "meta", "openai"}:
        raise ValueError("AI_PROVIDER must be auto, meta, or openai.")

    if selected in {"auto", "meta"} and settings.muse_api_key:
        return AIProvider(
            name="meta",
            base_url="https://api.meta.ai/v1",
            api_key=settings.muse_api_key,
            model=settings.muse_model,
        )
    if selected == "meta":
        raise ValueError("MUSE_API_KEY is required when AI_PROVIDER=meta.")

    if selected in {"auto", "openai"} and settings.openai_api_key:
        return AIProvider(
            name="openai",
            base_url="https://api.openai.com/v1",
            api_key=settings.openai_api_key,
            model=settings.openai_model,
        )
    if selected == "openai":
        raise ValueError("OPENAI_API_KEY is required when AI_PROVIDER=openai.")

    raise ValueError("Configure MUSE_API_KEY or OPENAI_API_KEY to enable AI discovery.")
