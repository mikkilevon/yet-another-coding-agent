import pytest
from temporalio.converter import DataConverter

from harness.usage import ModelReply, Usage, parse_cost, total_usage, usage_line


def _usage(**overrides) -> Usage:
    fields = {
        "tokens_in": 100,
        "tokens_out": 10,
        "model_seconds": 2.0,
        "tool_seconds": 0.5,
        "cost": 0.25,
    }
    return Usage(**{**fields, **overrides})


@pytest.mark.parametrize(("header", "cost"), [("0", 0.0), ("0.0", 0.0), ("1.5e-05", 0.000015)])
def test_parse_cost_reads_a_number(header, cost):
    assert parse_cost(header) == cost


@pytest.mark.parametrize("header", [None, "", "None", "free", "nan", "inf", "-1"])
def test_parse_cost_is_unknown_when_the_header_is_missing_or_unreadable(header):
    assert parse_cost(header) is None


def test_total_usage_adds_up_the_steps():
    total = total_usage([_usage(), _usage(tokens_in=200, tool_seconds=1.5, cost=0.5)])

    assert total == Usage(300, 20, 4.0, 2.0, 0.75)


def test_total_usage_keeps_a_cost_of_zero():
    assert total_usage([_usage(cost=0.0), _usage(cost=0.0)]).cost == 0.0


@pytest.mark.parametrize("field", ["tokens_in", "tokens_out", "cost"])
def test_one_unknown_step_makes_only_that_total_unknown(field):
    total = total_usage([_usage(), _usage(**{field: None}), _usage()])

    unknown = [name for name in ("tokens_in", "tokens_out", "cost") if getattr(total, name) is None]
    assert unknown == [field]


def test_total_usage_of_no_steps_is_zero():
    assert total_usage([]) == Usage(0, 0, 0.0, 0.0, 0.0)


def test_usage_line_shows_every_number():
    line = usage_line([_usage(tokens_in=12000), _usage()])

    assert line == (
        "2 steps, 12,100 tokens in, 20 tokens out, model 4.0s, tools 1.0s, cost $0.500000"
    )


def test_usage_line_shows_unknown_numbers_as_unknown():
    line = usage_line([_usage(tokens_in=None, tokens_out=None, cost=None)])

    assert line == (
        "1 step, unknown tokens in, unknown tokens out, model 2.0s, tools 0.5s, cost unknown"
    )


@pytest.mark.parametrize("cost", [0.0, None])
def test_model_reply_survives_the_trip_through_temporal(cost):
    converter = DataConverter.default.payload_converter
    reply = ModelReply({"role": "assistant", "content": "hi"}, _usage(cost=cost))

    assert converter.from_payloads(converter.to_payloads([reply]), [ModelReply]) == [reply]
