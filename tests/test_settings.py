import os

import pytest

from harness.settings import load_settings, settings_from


def _litellm(**overrides: str) -> dict[str, str]:
    values = {"LITELLM_BASE_URL": "http://litellm.test", "LITELLM_API_KEY": "secret-key"}
    values.update(overrides)
    return values


def test_settings_read_litellm_values_from_dotenv():
    settings = settings_from(_litellm(), {})

    assert settings.base_url == "http://litellm.test"
    assert settings.api_key == "secret-key"


def test_settings_name_the_missing_litellm_value_without_showing_secrets():
    with pytest.raises(ValueError, match="LITELLM_API_KEY is not set") as error:
        settings_from({"LITELLM_BASE_URL": "http://litellm.test", "LITELLM_API_KEY": ""}, {})

    assert "secret-key" not in str(error.value)


def test_settings_treat_missing_base_url_as_an_error():
    with pytest.raises(ValueError, match="LITELLM_BASE_URL is not set"):
        settings_from({"LITELLM_API_KEY": "secret-key"}, {})


def test_temporal_address_falls_back_to_environment():
    settings = settings_from(_litellm(), {"TEMPORAL_ADDRESS": "temporal.test:7233"})

    assert settings.temporal_address == "temporal.test:7233"


def test_dotenv_temporal_address_wins_over_environment():
    settings = settings_from(
        _litellm(TEMPORAL_ADDRESS="from-dotenv:7233"), {"TEMPORAL_ADDRESS": "from-env:7233"}
    )

    assert settings.temporal_address == "from-dotenv:7233"


def test_temporal_defaults_when_neither_source_sets_them():
    settings = settings_from(_litellm(), {})

    assert settings.temporal_address == "localhost:7233"
    assert settings.temporal_namespace == "default"


def test_load_settings_keeps_the_api_key_out_of_os_environ(tmp_path, monkeypatch):
    monkeypatch.delenv("LITELLM_API_KEY", raising=False)
    monkeypatch.delenv("LITELLM_BASE_URL", raising=False)
    env_file = tmp_path / ".env"
    env_file.write_text(
        "LITELLM_BASE_URL=http://litellm.test\nLITELLM_API_KEY=secret-key\n", encoding="utf-8"
    )

    settings = load_settings(env_file)

    assert settings.api_key == "secret-key"
    assert "LITELLM_API_KEY" not in os.environ
    assert "LITELLM_BASE_URL" not in os.environ
