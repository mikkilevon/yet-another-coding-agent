import asyncio

import pytest

from evals import judge
from evals.grading import JudgeError, Verdict


class _FakeClient:
    base_url = "http://proxy:4000"

    def __init__(self, reply):
        self.reply, self.calls = reply, []

    async def post(self, path, cast_to, body):
        self.calls.append((path, body))
        return self.reply


_YES = {"answers": {"verdict": {"type": "choice", "choice": "YES", "confidence": 0.9}}}


def test_ask_judge_posts_to_systemone_and_returns_the_verdict():
    client = _FakeClient(_YES)

    verdict = asyncio.run(judge.ask_judge(client, "q", "answer", note="n"))

    assert verdict == Verdict(True, 0.9)
    path, body = client.calls[0]
    assert path == "/v1/systemone"
    assert body["model"] == "tev1"
    assert "answer" in body["state"]


def test_ask_judge_raises_on_a_bad_reply_instead_of_guessing():
    client = _FakeClient({"answers": {}})

    with pytest.raises(JudgeError):
        asyncio.run(judge.ask_judge(client, "q", "a"))
