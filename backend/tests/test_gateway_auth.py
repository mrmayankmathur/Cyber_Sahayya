from app import providers


def test_gateway_uses_current_private_token_only_for_bundled_service(tmp_path, monkeypatch):
    private_file = tmp_path / "gateway-token"
    monkeypatch.setenv("NAGRIK_GATEWAY_KEY_FILE", str(private_file))
    monkeypatch.setenv("LITELLM_API_KEY", "synthetic-external-key")
    monkeypatch.setenv("LITELLM_BASE_URL", "http://litellm:4000/v1")
    requests = []

    def record_request(url, *, headers, **kwargs):
        assert "temperature" not in kwargs["json"]  # Gemini 4.0 Hydrogen accepts its default sampling settings.
        requests.append((url, headers.get("Authorization")))
        return {"model": providers.GEMINI, "choices": [{"message": {"content": "{}"}}]}

    monkeypatch.setattr(providers, "_post", record_request)
    for token in ("synthetic-first", "synthetic-rotated"):
        private_file.write_text(token, encoding="ascii")
        providers._gateway_proposal("Synthetic utterance", {}, "en-IN")
        assert requests[-1] == ("http://litellm:4000/v1/chat/completions", f"Bearer {token}")

    monkeypatch.setenv("LITELLM_BASE_URL", "https://gateway.example/v1")
    providers._gateway_proposal("Synthetic utterance", {}, "en-IN")
    assert requests[-1] == ("https://gateway.example/v1/chat/completions", "Bearer synthetic-external-key")
    monkeypatch.delenv("LITELLM_API_KEY")
    providers._gateway_proposal("Synthetic utterance", {}, "en-IN")
    assert requests[-1] == ("https://gateway.example/v1/chat/completions", None)
