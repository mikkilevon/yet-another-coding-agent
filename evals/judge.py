"""Ask the judge model (tev1) one yes/no question about an answer.

The model call is here, not in grading.py, so grading stays pure. Calls
POST /v1/systemone on the LiteLLM proxy; the reply is validated by parse_judge_reply.
"""

import logging

from openai import AsyncOpenAI

from evals.grading import Verdict, build_judge_request, parse_judge_reply, systemone_path

JUDGE_MODEL = "tev1"
logger = logging.getLogger(__name__)


async def ask_judge(
    client: AsyncOpenAI,
    question: str,
    answer: str,
    note: str = "",
    model: str = JUDGE_MODEL,
) -> Verdict:
    """Return the judge's verdict. Raises JudgeError on a bad reply; never guesses."""
    request = build_judge_request(model, question, answer, note)
    reply = await client.post(systemone_path(str(client.base_url)), cast_to=object, body=request)
    verdict = parse_judge_reply(reply)
    logger.info("judge %s: %s (%.2f)", question[:40], verdict.is_yes, verdict.confidence)
    return verdict
