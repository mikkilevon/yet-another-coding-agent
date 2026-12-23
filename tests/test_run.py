import asyncio
import os
import sys

import pytest

from evals import calibrate, run
from harness.settings import Settings

SETTINGS = Settings(base_url="http://litellm.test", api_key="test-key",
                    temporal_address="temporal.test:7233", temporal_namespace="evals")


@pytest.mark.parametrize("script", [run, calibrate], ids=["run", "calibrate"])
def test_eval_scripts_keep_the_api_key_out_of_the_environment(script, tmp_path, monkeypatch):
    """run_check executes code the agent edited, and that process inherits os.environ."""
    (tmp_path / ".env").write_text("LITELLM_API_KEY=secret\n", encoding="utf-8")
    results = tmp_path / "results.jsonl"
    results.write_text("", encoding="utf-8")
    arguments = ["--results", str(results)] if script is calibrate else []
    monkeypatch.setenv("LITELLM_API_KEY", "")
    monkeypatch.delenv("LITELLM_API_KEY")
    monkeypatch.setattr(sys, "argv", ["script", *arguments])
    monkeypatch.setattr(script, "ROOT", tmp_path, raising=False)
    monkeypatch.setattr(script, "load_settings", lambda: SETTINGS, raising=False)

    def skip_model_calls(coroutine):
        coroutine.close()
        return []

    monkeypatch.setattr(asyncio, "run", skip_model_calls)

    script.main()

    assert "LITELLM_API_KEY" not in os.environ
