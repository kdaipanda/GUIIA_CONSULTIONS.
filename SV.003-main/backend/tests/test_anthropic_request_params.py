import server_simple


def test_claude_5_effort_goes_in_extra_body(monkeypatch):
    monkeypatch.setattr(server_simple, "ANTHROPIC_MODEL", "claude-sonnet-5-5")
    monkeypatch.delenv("ANTHROPIC_EFFORT", raising=False)

    params = server_simple._anthropic_request_params()

    assert params == {"extra_body": {"output_config": {"effort": "medium"}}}
    assert "output_config" not in params


def test_anthropic_fallback_strips_output_config_rejections():
    calls = []

    def create_fn(**kwargs):
        calls.append(dict(kwargs))
        if len(calls) == 1:
            raise TypeError("Messages.create() got an unexpected keyword argument 'output_config'")
        return "ok"

    result = server_simple._create_with_sampling_fallback(
        create_fn,
        {
            "model": "claude-sonnet-5-5",
            "max_tokens": 1000,
            "output_config": {"effort": "medium"},
        },
    )

    assert result == "ok"
    assert "output_config" in calls[0]
    assert "output_config" not in calls[1]
