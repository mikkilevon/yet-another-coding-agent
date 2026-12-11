import tomllib
from pathlib import Path


def test_port():
    text = (Path(__file__).parent / "config" / "settings.toml").read_text(encoding="utf-8")
    assert tomllib.loads(text)["server"]["port"] == 8080
