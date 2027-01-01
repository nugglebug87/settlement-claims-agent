import json

import pytest

from app import discovery
from app.config import settings


def test_html_extraction_uses_meta_muse_api_when_configured(monkeypatch):
    monkeypatch.setattr(settings, "muse_api_key", "test-muse-key")
    monkeypatch.setattr(settings, "muse_model", "muse-spark-1.3")
    monkeypatch.setattr(settings, "muse_api_base_url", "https://api.meta.ai/v1")
    monkeypatch.setattr(settings, "openai_api_key", "")
    captured = {}

    class Response:
        def raise_for_status(self):
            pass

        def json(self):
            return {
                "output": [
                    {
                        "content": [
                            {
                                "type": "output_text",
                                "text": json.dumps({"opportunities": []}),
                            }
                        ]
                    }
                ]
            }

    def fake_post(url, **kwargs):
        captured["url"] = url
        captured.update(kwargs)
        return Response()

    monkeypatch.setattr(discovery.httpx, "post", fake_post)
    assert discovery.extract_html("<html><body>No claims listed.</body></html>", "https://claims.example") == []
    assert captured["url"] == "https://api.meta.ai/v1/responses"
    assert captured["headers"]["Authorization"] == "Bearer test-muse-key"
    assert captured["json"]["model"] == "muse-spark-1.3"
    assert captured["json"]["store"] is False


def test_html_extraction_reports_missing_configured_provider_key(monkeypatch):
    monkeypatch.setattr(settings, "muse_api_key", "")
    monkeypatch.setattr(settings, "openai_api_key", "")
    with pytest.raises(ValueError, match="MUSE_API_KEY"):
        discovery.extract_html("<html><body>Text</body></html>", "https://claims.example")
