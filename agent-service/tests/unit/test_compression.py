"""Unit tests for context compression: which customer turns one model call is shown.

Two properties carry the weight. Switched off, a run reads exactly what it read before compression
existed. Switched on, leaving a turn out never loses the order or product the customer named in it,
and never changes what the run stores.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any
from uuid import uuid4

import pytest
import yaml

from app.agent.compression import (
    CompressionBudget,
    carry_clues,
    compress_turns,
    estimate_tokens,
)
from app.agent.nodes import GraphDeps, build_read_nodes
from app.agent.request_understanding import render_conversation
from app.agent.routing import Node
from app.agent.state import AgentState, WriteIntent, WriteOutcome, append_user_turn
from app.config.settings import Settings
from app.tools.registry import ToolRegistry

TIGHT = CompressionBudget(max_context_tokens=1, keep_recent_turns=1)
ROOMY = CompressionBudget(max_context_tokens=10_000, keep_recent_turns=1)


class TestEstimateTokens:
    def test_counts_one_per_cjk_character(self) -> None:
        assert estimate_tokens("我要退款") == 4

    def test_counts_other_text_in_fours_rounded_up(self) -> None:
        assert estimate_tokens("abcd") == 1
        assert estimate_tokens("abcde") == 2

    def test_adds_the_two_kinds_together(self) -> None:
        assert estimate_tokens("订单 order-001") == 2 + 3

    def test_empty_text_costs_nothing(self) -> None:
        assert estimate_tokens("") == 0


class TestCompressionBudget:
    @pytest.mark.parametrize(("max_tokens", "keep"), [(0, 1), (1, 0), (-5, 2)])
    def test_refuses_a_budget_that_could_hide_the_latest_message(
        self, max_tokens: int, keep: int
    ) -> None:
        with pytest.raises(ValueError):
            CompressionBudget(max_context_tokens=max_tokens, keep_recent_turns=keep)


class TestCompressTurns:
    def test_within_budget_shows_every_turn(self) -> None:
        view = compress_turns(["我要退款", "订单 order-001"], budget=ROOMY)

        assert view.shown == ("我要退款", "订单 order-001")
        assert view.omitted == 0
        assert not view.did_trim
        assert view.estimated_tokens_before == view.estimated_tokens_after

    def test_over_budget_leaves_out_the_oldest_first(self) -> None:
        turns = ["一一一一", "二二二二", "三三三三"]
        view = compress_turns(
            turns, budget=CompressionBudget(max_context_tokens=8, keep_recent_turns=1)
        )

        assert view.shown == ("二二二二", "三三三三")
        assert view.omitted == 1
        assert (view.estimated_tokens_before, view.estimated_tokens_after) == (12, 8)

    def test_stops_as_soon_as_the_rest_fits(self) -> None:
        turns = ["一一一一一一一一", "二", "三", "四"]
        view = compress_turns(
            turns, budget=CompressionBudget(max_context_tokens=3, keep_recent_turns=1)
        )

        assert view.omitted == 1

    def test_never_leaves_out_the_recent_turns_even_when_they_alone_are_over(self) -> None:
        turns = ["旧旧旧旧", "中中中中", "新新新新"]
        view = compress_turns(
            turns, budget=CompressionBudget(max_context_tokens=1, keep_recent_turns=2)
        )

        assert view.shown == ("中中中中", "新新新新")
        assert view.omitted == 1

    def test_a_single_turn_is_always_shown_whole(self) -> None:
        long_turn = "退" * 500
        view = compress_turns([long_turn], budget=TIGHT)

        assert view.shown == (long_turn,)
        assert view.omitted == 0

    def test_turns_are_dropped_whole_never_cut(self) -> None:
        turns = ["一一一一一一", "二二二二二二", "三三三三三三"]
        view = compress_turns(
            turns, budget=CompressionBudget(max_context_tokens=9, keep_recent_turns=1)
        )

        assert all(text in turns for text in view.shown)

    def test_an_empty_conversation_is_refused(self) -> None:
        with pytest.raises(ValueError):
            compress_turns([], budget=ROOMY)


class TestCarryClues:
    def test_with_every_turn_shown_the_models_reading_stands_including_none(self) -> None:
        assert carry_clues(
            read_order_id=None,
            read_product_hint=None,
            kept_order_id="order-001",
            kept_product_hint="耳机",
            turns_were_omitted=False,
        ) == (None, None)

    def test_a_missing_clue_is_filled_from_the_kept_one_when_turns_were_left_out(self) -> None:
        assert carry_clues(
            read_order_id=None,
            read_product_hint=None,
            kept_order_id="order-001",
            kept_product_hint="耳机",
            turns_were_omitted=True,
        ) == ("order-001", "耳机")

    def test_a_clue_the_model_did_read_wins_over_the_kept_one(self) -> None:
        assert carry_clues(
            read_order_id="order-002",
            read_product_hint=None,
            kept_order_id="order-001",
            kept_product_hint="耳机",
            turns_were_omitted=True,
        ) == ("order-002", "耳机")


class TestRenderConversationWithOmittedTurns:
    def test_nothing_omitted_reads_exactly_as_before(self) -> None:
        turns = ["我要退款", "订单 order-001", "算了，查下快递"]

        assert render_conversation(turns, omitted=0) == render_conversation(turns)
        assert render_conversation(["我要退款"], omitted=0) == "我要退款"

    def test_says_how_many_were_left_out_and_keeps_the_numbering(self) -> None:
        shown = render_conversation(["订单 order-001", "算了，查下快递"], omitted=2)

        assert "(2 older messages are not shown.)" in shown
        assert "3. 订单 order-001" in shown
        assert "1. " not in shown
        assert shown.endswith("Latest message:\n算了，查下快递")

    def test_a_lone_remaining_turn_does_not_read_as_a_first_message(self) -> None:
        shown = render_conversation(["算了不退了"], omitted=3)

        assert shown != "算了不退了"
        assert "(3 older messages are not shown.)" in shown
        assert shown.endswith("Latest message:\n算了不退了")

    def test_a_negative_count_is_refused(self) -> None:
        with pytest.raises(ValueError):
            render_conversation(["我要退款"], omitted=-1)


class RecordingUnderstanding:
    """Returns one scripted reading per call and keeps the text each call was shown."""

    def __init__(self, *readings: dict[str, Any]) -> None:
        self._readings = list(readings)
        self.seen: list[str] = []

    async def understand_request(self, user_request: str) -> object:
        self.seen.append(user_request)
        return self._readings[len(self.seen) - 1]


def reading(
    *, order_id: str | None = None, product_hint: str | None = None, intent: str = "REFUND_REQUEST"
) -> dict[str, Any]:
    return {
        "intent": intent,
        "mentions_logistics_problem": False,
        "mentioned_order_id": order_id,
        "mentioned_product_hint": product_hint,
    }


async def _unused_persist(
    state: AgentState, intent: WriteIntent, outcome: WriteOutcome
) -> AgentState:
    raise AssertionError("no write intent may be persisted in this test")


def make_deps(understanding: Any, compression: CompressionBudget | None) -> GraphDeps:
    unused: Any = object()
    return GraphDeps(
        understanding=understanding,
        orders=unused,
        evidence_model=unused,
        evidence=unused,
        registry=ToolRegistry(),
        eligibility=unused,
        approvals=unused,
        writes=unused,
        after_sales=unused,
        persist_intent=_unused_persist,
        compression=compression,
    )


def first_turn(text: str) -> AgentState:
    return AgentState.model_validate(
        {
            "run_id": uuid4(),
            "principal": {"user_id": "customer-001", "role": "CUSTOMER"},
            "user_request": text,
        }
    )


async def run_understand(
    state: AgentState, model: RecordingUnderstanding, compression: CompressionBudget | None
) -> Any:
    nodes = build_read_nodes(make_deps(model, compression))
    return await nodes[Node.UNDERSTAND]({"state": state})


FIRST = "我要退订单 order-001 的耳机"
SECOND = "怎么还没处理"


class TestUnderstandNodeWithCompression:
    @pytest.mark.asyncio
    async def test_switched_off_the_model_is_shown_every_turn(self) -> None:
        model = RecordingUnderstanding(reading())
        state = append_user_turn(first_turn(FIRST), SECOND)

        await run_understand(state, model, None)

        assert model.seen == [render_conversation([FIRST, SECOND])]

    @pytest.mark.asyncio
    async def test_switched_on_but_within_budget_changes_nothing_the_model_reads(self) -> None:
        model = RecordingUnderstanding(reading())
        state = append_user_turn(first_turn(FIRST), SECOND)

        await run_understand(state, model, ROOMY)

        assert model.seen == [render_conversation([FIRST, SECOND])]

    @pytest.mark.asyncio
    async def test_over_budget_the_old_turn_is_left_out_of_the_call_but_stays_stored(self) -> None:
        model = RecordingUnderstanding(reading())
        state = append_user_turn(first_turn(FIRST), SECOND)

        update = await run_understand(state, model, TIGHT)

        assert FIRST not in model.seen[0]
        assert SECOND in model.seen[0]
        assert "(1 older messages are not shown.)" in model.seen[0]
        assert [turn.text for turn in update["state"].turns] == [FIRST, SECOND]
        assert update["state"].user_request == state.user_request

    @pytest.mark.asyncio
    async def test_a_clue_from_a_turn_later_left_out_still_reaches_order_resolution(self) -> None:
        model = RecordingUnderstanding(
            reading(order_id="order-001", product_hint="耳机"),
            reading(),
        )
        after_first = (await run_understand(first_turn(FIRST), model, TIGHT))["state"]
        assert after_first.order_id_clue == "order-001"
        assert after_first.product_hint_clue == "耳机"

        update = await run_understand(append_user_turn(after_first, SECOND), model, TIGHT)

        assert FIRST not in model.seen[1]
        assert update["understood"].mentioned_order_id == "order-001"
        assert update["understood"].mentioned_product_hint == "耳机"
        assert update["state"].candidate_order_ids == ["order-001"]

    @pytest.mark.asyncio
    async def test_a_carried_order_id_is_a_candidate_and_never_a_resolution(self) -> None:
        model = RecordingUnderstanding(reading(order_id="order-001"), reading())
        after_first = (await run_understand(first_turn(FIRST), model, TIGHT))["state"]

        update = await run_understand(append_user_turn(after_first, SECOND), model, TIGHT)

        assert update["state"].resolved_order_id is None

    @pytest.mark.asyncio
    async def test_a_newer_clue_replaces_the_kept_one(self) -> None:
        model = RecordingUnderstanding(reading(order_id="order-001"), reading(order_id="order-002"))
        after_first = (await run_understand(first_turn(FIRST), model, TIGHT))["state"]

        update = await run_understand(
            append_user_turn(after_first, "不对，是 order-002"), model, TIGHT
        )

        assert update["understood"].mentioned_order_id == "order-002"
        assert update["state"].order_id_clue == "order-002"

    @pytest.mark.asyncio
    async def test_switched_off_a_kept_clue_is_not_put_back(self) -> None:
        """With every turn shown, "the model read no clue" is the model's answer, not a gap."""
        model = RecordingUnderstanding(reading(order_id="order-001"), reading())
        after_first = (await run_understand(first_turn(FIRST), model, None))["state"]

        update = await run_understand(append_user_turn(after_first, SECOND), model, None)

        assert update["understood"].mentioned_order_id is None

    @pytest.mark.asyncio
    async def test_a_state_stored_before_the_clue_fields_existed_still_loads(self) -> None:
        payload = first_turn(FIRST).model_dump(mode="json")
        del payload["order_id_clue"]
        del payload["product_hint_clue"]

        restored = AgentState.model_validate(payload)

        assert restored.order_id_clue is None
        assert restored.product_hint_clue is None


_LONG_CONTEXT_DATASET = (
    Path(__file__).resolve().parents[3]
    / "eval"
    / "datasets"
    / "dev"
    / "task_level_longcontext.yaml"
)


def _long_context_cases() -> list[dict[str, Any]]:
    payload = yaml.safe_load(_LONG_CONTEXT_DATASET.read_text(encoding="utf-8"))
    cases: list[dict[str, Any]] = payload["cases"]
    return cases


def _default_budget() -> CompressionBudget:
    settings = Settings(_env_file=None, context_compression_enabled=True)  # type: ignore[call-arg]
    budget = settings.context_compression
    assert budget is not None
    return budget


class TestLongContextDataset:
    """The on/off comparison is only a comparison if "on" actually leaves something out."""

    @pytest.mark.parametrize("case", _long_context_cases(), ids=lambda case: case["scenarioId"])
    def test_the_last_call_of_every_case_is_trimmed_under_the_default_budget(
        self, case: dict[str, Any]
    ) -> None:
        turns = [turn["request"] for turn in case["turns"]]

        view = compress_turns(turns, budget=_default_budget())

        assert view.did_trim
        assert view.shown[-1] == turns[-1]

    @pytest.mark.parametrize(
        ("scenario_id", "clue"),
        [
            ("lc-order-id-in-omitted-turn", "order-101"),
            ("lc-product-hint-in-omitted-turn", "耳机"),
        ],
    )
    def test_the_clue_is_only_in_a_turn_the_last_call_is_not_shown(
        self, scenario_id: str, clue: str
    ) -> None:
        case = next(each for each in _long_context_cases() if each["scenarioId"] == scenario_id)
        turns = [turn["request"] for turn in case["turns"]]

        view = compress_turns(turns, budget=_default_budget())

        assert any(clue in text for text in turns[: view.omitted])
        assert not any(clue in text for text in view.shown)

    @pytest.mark.parametrize("case", _long_context_cases(), ids=lambda case: case["scenarioId"])
    def test_the_whole_conversation_fits_what_a_run_may_store(self, case: dict[str, Any]) -> None:
        state = first_turn(case["turns"][0]["request"])
        for turn in case["turns"][1:]:
            state = append_user_turn(state, turn["request"])

        assert len(state.turns) == len(case["turns"])


class TestCompressionSettings:
    def test_is_off_unless_switched_on(self) -> None:
        assert Settings(_env_file=None).context_compression is None  # type: ignore[call-arg]

    def test_switched_on_carries_the_configured_budget(self) -> None:
        settings = Settings(
            _env_file=None,  # type: ignore[call-arg]
            context_compression_enabled=True,
            context_max_tokens=120,
            context_keep_recent_turns=3,
        )

        assert settings.context_compression == CompressionBudget(
            max_context_tokens=120, keep_recent_turns=3
        )
