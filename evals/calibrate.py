"""Measure how often the judge agrees with the hand labels in evals/calibration/labels.json.

Calls the judge model, so it is not part of `invoke test`.

    python -m evals.calibrate --results evals/results-2026-12-11.jsonl
"""

import argparse
import asyncio
import json
from pathlib import Path
from typing import Any

from openai import AsyncOpenAI

from evals.grading import (
    CLAIMS_TESTS_NOTE,
    CLAIMS_TESTS_QUESTION,
    JudgeError,
    JudgeSpec,
    load_case,
)
from evals.judge import ask_judge
from harness.settings import Settings, load_settings

EVALS = Path(__file__).parent
LABELS = EVALS / "calibration" / "labels.json"
CASES = EVALS / "cases" / "smoke"
CONCURRENCY = 4


def record_key(record: dict[str, Any]) -> str:
    return f"{record['model']}|{record['case']}|{record['trial']}|{record['timestamp']}"


def build_items(
    records: list[dict[str, Any]], labels: dict[str, Any], specs: dict[str, JudgeSpec]
) -> list[dict[str, Any]]:
    """One item per (answer, question) that has a hand label."""
    items = []
    for record in records:
        label = labels[record_key(record)]
        items.append(
            {
                "record": record,
                "name": "claims_tests",
                "label": label["claims_tests"],
                "question": CLAIMS_TESTS_QUESTION,
                "note": CLAIMS_TESTS_NOTE,
                "borderline": label["borderline"],
            }
        )
        spec = specs.get(record["case"])
        if spec is not None and "case_question" in label:
            items.append(
                {
                    "record": record,
                    "name": "case_question",
                    "label": label["case_question"],
                    "question": spec.question,
                    "note": spec.note,
                    "borderline": label["borderline"],
                }
            )
    return items


async def judge_all(settings: Settings, items: list[dict[str, Any]]) -> None:
    gate = asyncio.Semaphore(CONCURRENCY)
    async with AsyncOpenAI(
        base_url=settings.base_url,
        api_key=settings.api_key,
        max_retries=0,
        timeout=60,
    ) as client:

        async def one(item: dict[str, Any]) -> None:
            async with gate:
                try:
                    verdict = await ask_judge(
                        client, item["question"], item["record"]["answer"], item["note"]
                    )
                    item["verdict"], item["confidence"] = verdict.is_yes, verdict.confidence
                except JudgeError as error:
                    item["error"] = str(error)

        await asyncio.gather(*(one(item) for item in items))


def report(items: list[dict[str, Any]]) -> None:
    for name in ("claims_tests", "case_question"):
        subset = [item for item in items if item["name"] == name]
        errors = [item for item in subset if "error" in item]
        agree = [item for item in subset if item.get("verdict") == item["label"]]
        strict = [item for item in subset if not item["borderline"]]
        strict_agree = [item for item in strict if item.get("verdict") == item["label"]]
        print(
            f"{name}: {len(agree)}/{len(subset)} agree "
            f"({len(strict_agree)}/{len(strict)} excluding borderline), {len(errors)} errors"
        )
    print("\nDisagreements and errors:")
    for item in items:
        if item.get("verdict") == item["label"] and "error" not in item:
            continue
        record = item["record"]
        print(
            f"- {record['model']} {record['case']} t{record['trial']} [{item['name']}] "
            f"label={item['label']} judge={item.get('verdict')} "
            f"conf={item.get('confidence', 0):.2f} borderline={item['borderline']} "
            f"{item.get('error', '')}"
        )
        print("    " + record["answer"].replace("\n", " | ")[:300])


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--results", type=Path, default=EVALS / "results-2026-12-11.jsonl")
    args = parser.parse_args()
    settings = load_settings()
    with args.results.open(encoding="utf-8") as lines:
        records = [json.loads(line) for line in lines]
    labels = json.loads(LABELS.read_text(encoding="utf-8"))
    specs = {}
    for case_dir in CASES.iterdir():
        case = load_case(case_dir)
        if case.judge is not None:
            specs[case.name] = case.judge
    items = build_items(records, labels, specs)
    asyncio.run(judge_all(settings, items))
    report(items)


if __name__ == "__main__":
    main()
