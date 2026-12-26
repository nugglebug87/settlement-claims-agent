from app.ai_provider import resolve_ai_provider


def test_meta_provider_is_selected_when_configured(monkeypatch):
    from app.config import settings

    monkeypatch.setattr(settings, "ai_provider", "auto")
    monkeypatch.setattr(settings, "muse_api_key", "meta-test-key")
    monkeypatch.setattr(settings, "muse_model", "muse-spark-1.3")
    monkeypatch.setattr(settings, "openai_api_key", "openai-test-key")

    provider = resolve_ai_provider()

    assert provider.base_url == "https://api.meta.ai/v1"
    assert provider.api_key == "meta-test-key"
    assert provider.model == "muse-spark-1.3"


def test_openai_remains_available_as_explicit_provider(monkeypatch):
    from app.config import settings

    monkeypatch.setattr(settings, "ai_provider", "openai")
    monkeypatch.setattr(settings, "muse_api_key", "meta-test-key")
    monkeypatch.setattr(settings, "openai_api_key", "openai-test-key")

    provider = resolve_ai_provider()

    assert provider.base_url == "https://api.openai.com/v1"
    assert provider.api_key == "openai-test-key"


def test_auto_provider_falls_back_to_existing_openai_configuration(monkeypatch):
    from app.config import settings

    monkeypatch.setattr(settings, "ai_provider", "auto")
    monkeypatch.setattr(settings, "muse_api_key", "")
    monkeypatch.setattr(settings, "openai_api_key", "openai-test-key")

    assert resolve_ai_provider().model == settings.openai_model


def test_missing_provider_credentials_fail_closed(monkeypatch):
    from app.config import settings

    monkeypatch.setattr(settings, "ai_provider", "auto")
    monkeypatch.setattr(settings, "muse_api_key", "")
    monkeypatch.setattr(settings, "openai_api_key", "")

    try:
        resolve_ai_provider()
    except ValueError as exc:
        assert "Configure MUSE_API_KEY or OPENAI_API_KEY" in str(exc)
    else:
        raise AssertionError("Missing provider credentials must be rejected")
