"""Decide how much of a conversation the understanding model is shown.

The run keeps every customer turn; this module only chooses which of them go into one model call.
Nothing here writes to ``AgentState``, so the verified facts a run holds -- the resolved order, the
eligibility answer, an approval, a write and its verification -- cannot be altered by compression:
they are not an input to it and it has no way to return them.

What is left of the policy in ``contracts/compression-policy.md`` once that is true:

* Secrets are refused where a turn is stored (``AgentState.reject_sensitive_content``), so a
  credential never becomes a turn and there is none to redact here.
* Tool results and the agent's own replies were never part of the understanding prompt, and evidence
  routing already reads a fixed four-field projection, so there is no tool payload to cut down.
* Older turns are dropped whole, oldest first. A turn is never cut in half: half a sentence is
  still a well-formed sentence, and nothing downstream could tell it had been shortened.
* No model summarises anything.

Dropping a turn can drop the only place the customer named their order or product. The run keeps
those two clues itself (``AgentState.order_id_clue`` / ``product_hint_clue``), and
:func:`carry_clues` puts them back when the model, no longer shown the turn, returns none.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass

__all__ = [
    "CompressedConversation",
    "CompressionBudget",
    "carry_clues",
    "compress_turns",
    "estimate_tokens",
]


@dataclass(frozen=True)
class CompressionBudget:
    """When to shorten what the model is shown, and how much must stay."""

    #: Estimated tokens of customer text above which older turns start to be left out.
    max_context_tokens: int
    #: The most recent turns that are always shown, whatever they cost.
    keep_recent_turns: int

    def __post_init__(self) -> None:
        if self.max_context_tokens < 1:
            raise ValueError("max_context_tokens must be at least 1")
        if self.keep_recent_turns < 1:
            # The latest message is what the customer wants now. A view without it is not a
            # shorter conversation, it is a different one.
            raise ValueError("keep_recent_turns must be at least 1")


@dataclass(frozen=True)
class CompressedConversation:
    """The turns one model call is shown, and what was left out to get there."""

    shown: tuple[str, ...]
    #: How many of the oldest turns are not shown. They are still stored.
    omitted: int
    estimated_tokens_before: int
    estimated_tokens_after: int

    @property
    def did_trim(self) -> bool:
        return self.omitted > 0


def estimate_tokens(text: str) -> int:
    """A provider-independent estimate: one token per CJK character, one per four other characters.

    Used only to decide when to trim. What a call actually cost is the provider's own count, which
    is what ``agent.llm_calls`` records and what any comparison must be read from.
    """
    cjk = sum(1 for char in text if "\u2e80" <= char <= "\u9fff" or "\uf900" <= char <= "\ufaff")
    return cjk + -(-(len(text) - cjk) // 4)


def compress_turns(turns: Sequence[str], *, budget: CompressionBudget) -> CompressedConversation:
    """Leave out the oldest turns until the rest fits, never touching the most recent ones.

    When the turns that must stay are already over budget they are shown anyway. The alternative is
    cutting text, and stored turns are bounded in length, so "over budget" here is bounded too.
    """
    if not turns:
        raise ValueError("a conversation has at least one turn")
    costs = [estimate_tokens(text) for text in turns]
    before = sum(costs)
    droppable = max(0, len(turns) - budget.keep_recent_turns)
    omitted = 0
    after = before
    while omitted < droppable and after > budget.max_context_tokens:
        after -= costs[omitted]
        omitted += 1
    return CompressedConversation(
        shown=tuple(turns[omitted:]),
        omitted=omitted,
        estimated_tokens_before=before,
        estimated_tokens_after=after,
    )


def carry_clues(
    *,
    read_order_id: str | None,
    read_product_hint: str | None,
    kept_order_id: str | None,
    kept_product_hint: str | None,
    turns_were_omitted: bool,
) -> tuple[str | None, str | None]:
    """The order and product clues to act on, given what the model read and what the run kept.

    With every turn shown the model's reading stands as it is, including "no clue". Only when turns
    were left out is a missing clue filled from the one the run kept, because then "the model saw
    none" may only mean "the model was not shown it". A clue the model did read always wins: it
    comes from a more recent message.

    Both are still clues. An order id goes to Java to be confirmed against its owner exactly as one
    read from the text would, and a product hint only narrows which orders are asked about.
    """
    if not turns_were_omitted:
        return read_order_id, read_product_hint
    return read_order_id or kept_order_id, read_product_hint or kept_product_hint
