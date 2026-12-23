from datetime import datetime, timezone

from evals.records import NO_BATCH_ID, group_records, new_batch_id, pass_counts, prompt_hash

TOOLS = [{"type": "function", "function": {"name": "read_file"}}]


def test_new_batch_id_starts_with_the_time_and_differs_between_calls():
    moment = datetime(2026, 12, 11, 9, 30, 5, tzinfo=timezone.utc)

    first, second = new_batch_id(moment), new_batch_id(moment)

    assert first.startswith("20261211T093005-")
    assert first != second


def test_prompt_hash_is_stable_and_changes_with_the_prompt_or_the_tools():
    base = prompt_hash("be careful", TOOLS)

    assert base == prompt_hash("be careful", [dict(tool) for tool in TOOLS])
    assert base != prompt_hash("be careful!", TOOLS)
    assert base != prompt_hash("be careful", [])


def test_group_records_splits_by_batch_and_model_and_labels_old_records():
    records = [
        {"batch_id": "b1", "model": "a", "case": "x", "passed": True},
        {"batch_id": "b1", "model": "b", "case": "x", "passed": False},
        {"batch_id": "b1", "model": "a", "case": "y", "passed": True},
        {"model": "a", "case": "x", "passed": True},
    ]

    groups = group_records(records)

    assert list(groups) == [("b1", "a"), ("b1", "b"), (NO_BATCH_ID, "a")]
    assert len(groups[("b1", "a")]) == 2


def test_group_records_reads_old_run_id_as_the_batch():
    records = [
        {"run_id": "r0", "model": "a", "case": "x", "passed": True},
        {"batch_id": "b1", "run_id": "r0", "model": "a", "case": "x", "passed": True},
    ]

    groups = group_records(records)

    assert list(groups) == [("r0", "a"), ("b1", "a")]


def test_pass_counts_counts_passed_over_total_per_case():
    records = [
        {"case": "x", "passed": True},
        {"case": "x", "passed": False},
        {"case": "y", "passed": True},
    ]

    assert pass_counts(records) == {"x": (1, 2), "y": (1, 1)}
