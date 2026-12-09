"""Explicit Agent state for CommerceAgent orchestration.

This module defines the data that graph nodes may read and update while one Agent run is
executing. It deliberately contains no HTTP client, JWT, database, or LangGraph runtime code.

Security boundary:
- Keep only derived principal context (user_id / role), never a raw JWT or credential.
- Store verified business evidence and backend decisions as structured snapshots.
- Persisting/restoring this state is a T017 concern.
- The credential rule itself lives in :mod:`app.security.secrets` and is applied to the *whole*
  JSON form of this model by :meth:`AgentState.reject_sensitive_content`. It is applied again at
  the persistence boundary, because a state restored from a raw checkpoint dict never passes
  through this class at all. Two call sites, one rule -- see that module for why a per-field
  allowlist was rejected.

Persistence boundary (T017) -- this object is deliberately NOT the `agent.agent_runs` row:
- Row-only run metadata belongs to the table, not here: `current_node`, `next_action`,
  `final_action`, run-level `error_code`, `model_name`, `model_temperature`, `prompt_version`,
  `input_tokens`, `output_tokens`, `started_at`, `completed_at`. See
  `commerce-backend/src/main/resources/db/migration/V001__core_schema.sql` and
  `specs/002-commerce-after-sales-agent/data-model.md` section 12.
- `status`, `intent`, `resolved_order_id`, `step_count`, `retry_count` intentionally exist in
  both places: the row column is the *queryable projection*, this object (serialized into
  `state_json`) is the authoritative copy of the *runtime* state. T017 owns writing both in one
  transaction and must not let the two drift.
- `write_intent` (T022) is state-only on purpose: it is a durable intent, not a queryable run
  property. Persisting it is what makes a resumed run reuse the same idempotency key instead of
  creating a second refund; see `app/agent/execute_write.py`.
- Being stored here still grants nothing: `AgentRun.status` is not business authorization.

Cross-service value policy (why some fields are `str`, not `StrEnum`):
- `StrEnum` is used only for value sets this service owns and must branch on exhaustively
  (run lifecycle, write/verification status, principal role).
- Values owned by the Java backend (`allowed_action`, approval `status`, `error_code`) stay open
  strings on purpose. Mirroring a remote enum here would turn an additive Java change into a
  Python parse failure and would add a fourth copy of a set already declared in
  `AllowedAction.java`, the V001 CHECK constraint, and `data-model.md`.
- An unknown remote value must degrade controllably (`SAFE_STOP` plus a reason code), never into
  "the response failed to parse": a strict enum cannot distinguish a benign additive rollout
  from a corrupt payload, and both would surface as an unhandled validation error.
- Never infer permission from an unknown or absent value: a write is unlocked only by an
  explicit positive confirmation from the backend.
"""

from __future__ import annotations

from decimal import Decimal
from enum import StrEnum
from typing import Annotated, Any
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from app.agent.ask_clarification import clarification_for
from app.security.secrets import SensitiveStateError, validate_persistable

#: Control characters (CR/LF/TAB) are rejected anywhere in a machine-produced identifier. This is a
#: *shape* rule, not a security rule: the credential rule lives in ``app.security.secrets``. What it
#: buys is that a model-produced value cannot smuggle a line break into a trace, a log line, or a
#: future query parameter. It deliberately allows uppercase and non-ASCII text, so an unexpected but
#: harmless value cannot stop a run for a cosmetic reason.
_IDENTIFIER_PATTERN = r"^[^\x00-\x1f\x7f]+$"

#: A machine-produced identifier: bounded, non-empty, and free of control characters. Annotated
#: rather than repeated inline so the list and scalar forms of an order id cannot drift apart.
Identifier = Annotated[str, Field(min_length=1, max_length=64, pattern=_IDENTIFIER_PATTERN)]


class PrincipalRole(StrEnum):
    """Application role copied from the authenticated principal."""

    CUSTOMER = "CUSTOMER"
    APPROVER = "APPROVER"
    SUPPORT = "SUPPORT"


class RunStatus(StrEnum):
    """Lifecycle status shared with the persisted AgentRun model."""

    RUNNING = "RUNNING"
    WAITING_USER = "WAITING_USER"
    WAITING_APPROVAL = "WAITING_APPROVAL"
    COMPLETED = "COMPLETED"
    ESCALATED = "ESCALATED"
    FAILED = "FAILED"
    SAFE_STOP = "SAFE_STOP"


class WriteStatus(StrEnum):
    """State of a business write attempt."""

    NOT_ATTEMPTED = "NOT_ATTEMPTED"
    PENDING = "PENDING"
    UNKNOWN = "UNKNOWN"
    SUCCEEDED = "SUCCEEDED"
    FAILED = "FAILED"


class VerificationStatus(StrEnum):
    """Result of authoritative write-after-read verification."""

    NOT_RUN = "NOT_RUN"
    PENDING = "PENDING"
    VERIFIED_SUCCESS = "VERIFIED_SUCCESS"
    VERIFIED_FAILURE = "VERIFIED_FAILURE"
    UNKNOWN = "UNKNOWN"


#: What joins the customer's turns into ``AgentState.user_request``. Kept here, next to the
#: invariant that uses it, so the text the model reads and the turns it was built from cannot be
#: joined two different ways.
USER_TURN_SEPARATOR = "\n\n[follow-up] "


class TurnRole(StrEnum):
    """Who said a turn. Only the customer speaks in stored turns so far."""

    USER = "USER"


class ConversationTurn(BaseModel):
    """One thing the customer said, in the order they said it.

    Untrusted text, exactly like ``user_request``: it may guide intent understanding and nothing
    else. The verified facts a run has collected stay in their own structured fields and are never
    restated here.
    """

    model_config = ConfigDict(extra="forbid", frozen=True)

    index: int = Field(ge=0)
    role: TurnRole = TurnRole.USER
    text: str = Field(min_length=1, max_length=4000)


class PrincipalContext(BaseModel):
    """Authenticated identity facts derived by the security layer."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    user_id: Identifier
    role: PrincipalRole


class EvidenceItem(BaseModel):
    """One structured, already-observed business fact used by the Agent."""

    model_config = ConfigDict(extra="forbid")

    evidence_type: str = Field(min_length=1, max_length=100)
    source: str = Field(min_length=1, max_length=100)
    data: dict[str, Any] = Field(default_factory=dict)

    @field_validator("data")
    @classmethod
    def reject_sensitive_persisted_data(cls, value: dict[str, Any]) -> dict[str, Any]:
        validate_persistable(value, "evidence.data")
        return value


class EligibilitySnapshot(BaseModel):
    """Deterministic eligibility result returned by the Java backend."""

    model_config = ConfigDict(extra="forbid")

    eligible: bool
    # Owned by Java `AllowedAction` + the V001 CHECK constraint. Open string on purpose: see the
    # cross-service value policy in the module docstring. Unknown values must safe-stop.
    allowed_action: str = Field(min_length=1, max_length=32)
    max_refund_amount: Decimal | None = None
    approval_required: bool
    # None together with rule_version when Java could not determine an applicable rule (T020): a
    # MANUAL_REVIEW decision may legitimately cite no rule. The pairing is validated below, and the
    # absent value must never be read as "a rule approved this" -- approval is only ever the
    # explicit `eligible`/`allowed_action` pair plus, for money, an explicit `max_refund_amount`.
    rule_code: str | None = Field(default=None, max_length=100)
    rule_version: int | None = Field(default=None, ge=1)
    reason_codes: list[str] = Field(default_factory=list)

    @model_validator(mode="after")
    def validate_rule_citation(self) -> EligibilitySnapshot:
        """Keep the producer's "all or nothing" rule: a half-cited rule is a corrupt snapshot."""
        if (self.rule_code is None) != (self.rule_version is None):
            raise ValueError("rule_code and rule_version are cited together or not at all")
        return self


class ApprovalSnapshot(BaseModel):
    """Approval facts observed from Java, plus whether resume verified their exact binding.

    T053 stores only ``approval_request_id`` + ``PENDING``. T054 enriches the snapshot only after
    owner-scoped re-read of Java's ApprovalRequest. ``binding_verified`` is an orchestration fact,
    not business authority: the protected Java write re-reads the same approval again before commit.
    """

    model_config = ConfigDict(extra="forbid")

    approval_request_id: str | None = Field(default=None, max_length=128)
    # Owned by the Java approval state machine. Unknown/absent must never be read as approval.
    status: str | None = Field(default=None, max_length=32)
    run_id: UUID | None = None
    order_id: Identifier | None = None
    action_type: str | None = Field(default=None, max_length=32)
    amount: Decimal | None = None
    binding_verified: bool = False

    @model_validator(mode="after")
    def validate_verified_binding(self) -> ApprovalSnapshot:
        if not self.binding_verified:
            return self
        if (
            self.approval_request_id is None
            or self.status != "APPROVED"
            or self.run_id is None
            or self.order_id is None
            or self.action_type is None
        ):
            raise ValueError("a verified approval binding requires APPROVED + id/run/order/action")
        return self


class ToolHistoryEntry(BaseModel):
    """Compact per-step Tool execution summary kept in Agent state."""

    model_config = ConfigDict(extra="forbid")

    step_index: int = Field(ge=0)
    tool_name: str = Field(min_length=1, max_length=100)
    success: bool
    # Java `ErrorCode` / tool-contract code. Python branches on the few codes it understands and
    # safe-stops on the rest; it deliberately does not mirror the full error catalogue.
    error_code: str | None = Field(default=None, max_length=100)
    retryable: bool = False
    trace_id: str | None = Field(default=None, max_length=128)


class WriteOutcome(BaseModel):
    """Most recent state-changing action outcome."""

    model_config = ConfigDict(extra="forbid")

    status: WriteStatus = WriteStatus.NOT_ATTEMPTED
    action: str | None = Field(default=None, max_length=100)
    resource_id: str | None = Field(default=None, max_length=128)
    # See `ToolHistoryEntry.error_code`: same cross-service code space, same policy.
    error_code: str | None = Field(default=None, max_length=100)


class WriteIntent(BaseModel):
    """What we are about to ask the backend to change, recorded **before** the request is sent.

    Why this is separate from :class:`WriteOutcome` (T022)
    -----------------------------------------------------
    ``WriteOutcome`` answers "what happened". This answers "what did we ask for, under which
    idempotency key". A resumed run needs the second question answered, and the reason is money: if
    the key that identified an in-flight refund is lost, the retry is a *new* logical write and Java
    will happily create a second refund. Persisting the intent first is what turns "at-least-once"
    delivery into "at most one" business effect.

    It is also the one place where "we never sent it" (no intent) and "we sent it and do not know
    the outcome" (intent present, outcome ``PENDING``/``UNKNOWN``) can be told apart. Merging intent
    into ``WriteOutcome`` would make those two states indistinguishable, and the second one is
    exactly the one that must not be blind-retried.

    ``idempotency_key`` is not a credential: it is a client-generated opaque string, safe to persist
    and safe to log. ``request_fingerprint`` binds that key to the exact logical payload used when
    the intent was created; a resume with changed inputs fails closed before any request is sent.
    The key charset rule that Java enforces lives at the send boundary
    (``app/clients/commerce_client.py``), which is deliberately the only copy of it.
    """

    model_config = ConfigDict(extra="forbid")

    action: str = Field(min_length=1, max_length=100)
    #: The business object the action targets (for a refund: the order id).
    target_id: Identifier
    idempotency_key: str = Field(min_length=8, max_length=128, pattern=_IDENTIFIER_PATTERN)
    # Stable SHA-256 of the logical request payload. The key alone is not enough: a resumed run
    # must prove that it is replaying the same business action, not silently attach an old key to
    # changed reason/amount inputs. Lowercase hex keeps the value portable across checkpoints.
    request_fingerprint: str = Field(min_length=64, max_length=64, pattern=r"^[0-9a-f]{64}$")


class VerificationOutcome(BaseModel):
    """Authoritative verification performed after a write attempt."""

    model_config = ConfigDict(extra="forbid")

    status: VerificationStatus = VerificationStatus.NOT_RUN
    resource_id: str | None = Field(default=None, max_length=128)
    details: dict[str, Any] = Field(default_factory=dict)

    @field_validator("details")
    @classmethod
    def reject_sensitive_persisted_details(cls, value: dict[str, Any]) -> dict[str, Any]:
        validate_persistable(value, "verification.details")
        return value


class AskedQuestion(BaseModel):
    """One question the run put to the customer before stopping to wait.

    The run never writes a question as prose: what it publishes is a kind and the orders to choose
    from (``app.agent.ask_clarification``), and the client words it. So that is what is kept - the
    question as it was actually asked, not a sentence composed afterwards.
    """

    model_config = ConfigDict(extra="forbid", frozen=True)

    #: Index of the customer turn this question followed.
    after_turn: int = Field(ge=0)
    kind: Identifier
    candidate_order_ids: list[Identifier] = Field(default_factory=list)


class AgentState(BaseModel):
    """Single explicit state object shared by all nodes of one Agent run."""

    model_config = ConfigDict(extra="forbid")

    run_id: UUID
    principal: PrincipalContext
    # Untrusted natural-language input. It may guide intent understanding but never authorization.
    #
    # A derived view: always the customer's turns joined by ``USER_TURN_SEPARATOR`` (checked below).
    # ``turns`` is what is stored; this is what the understanding step currently reads.
    user_request: str = Field(min_length=1, max_length=4000)
    #: The conversation as ordered turns. One turn per message the customer sent to this run.
    turns: list[ConversationTurn] = Field(default_factory=list)

    intent: str | None = Field(default=None, max_length=100, pattern=_IDENTIFIER_PATTERN)
    candidate_order_ids: list[Identifier] = Field(default_factory=list)
    #: Whether an informative product clue matched *no* order (T044). Routing has to read this flag
    #: and not the candidate count: a zero match may fall back to exactly one candidate, so counting
    #: would make "the clue matched nothing" look like "one order was resolved".
    clue_matched_nothing: bool = False
    resolved_order_id: Identifier | None = None
    #: The order id and the product the customer has named so far, as read from their messages.
    #: Untrusted, like the text they came from: an id here still has to be confirmed by Java and a
    #: hint only narrows. Kept so that a turn left out of a later model call does not take the clue
    #: with it (see ``app.agent.compression``).
    order_id_clue: Identifier | None = None
    product_hint_clue: str | None = Field(default=None, max_length=64)

    evidence: list[EvidenceItem] = Field(default_factory=list)
    eligibility: EligibilitySnapshot | None = None
    approval: ApprovalSnapshot | None = None
    # Only a Java-confirmed OPEN ticket may populate this reference. A timed-out write
    # must keep it empty, because the ticket may or may not have committed.
    support_ticket_id: Identifier | None = None
    tool_history: list[ToolHistoryEntry] = Field(default_factory=list)

    # Safety budgets. The configurable values live in `app.config.settings`
    # (`agent_max_steps` / `agent_max_retries`) and are injected by run creation (T017/T018);
    # these defaults are only a last-resort safety net so a directly constructed state can
    # never be unbounded. A restored checkpoint keeps the budgets it was created with.
    step_count: int = Field(default=0, ge=0)
    max_steps: int = Field(default=12, ge=1)
    retry_count: int = Field(default=0, ge=0)
    max_retries: int = Field(default=2, ge=0)
    #: When a run that would ask again is handed to a person instead. ``max_clarifications`` is how
    #: many follow-ups in a row may leave it no closer to an order it can act on;
    #: ``max_total_clarifications`` bounds the questions altogether, so that a little progress
    #: every turn cannot keep a run asking for ever.
    max_clarifications: int = Field(default=3, ge=1)
    max_total_clarifications: int = Field(default=6, ge=1)
    #: Bookkeeping for the first of those, written by ``append_user_turn`` and by nothing else:
    #: how far the run was from acting when it last asked (``clarification_gap``), and how many
    #: follow-ups in a row had left it no closer by then. The follow-up being worked on is not in
    #: either; ``routing.follow_ups_without_progress`` adds it. ``None`` means "has not asked yet",
    #: which is also how a checkpoint written before these existed reads.
    gap_when_asked: int | None = Field(default=None, ge=0)
    stalled_follow_ups: int = Field(default=0, ge=0)
    #: What the run asked the customer, in order, each tied to the turn it followed. Also written
    #: by ``append_user_turn`` alone. Kept for the person who takes the run over: the customer's
    #: turns read as a monologue without the questions they were answering.
    questions_asked: list[AskedQuestion] = Field(default_factory=list)
    #: The customer asked, in so many words, to be put through to a person. Set by the
    #: understanding step from the latest message; routing hands the run off on it.
    human_requested: bool = False

    write: WriteOutcome = Field(default_factory=WriteOutcome)
    # Durable write-ahead intent (T022): persisted before the request is sent, so a resumed run
    # retries the *same* logical write instead of creating a second one. Optional because a run that
    # never attempted a write has no intent; `None` here means "nothing was ever sent".
    write_intent: WriteIntent | None = None
    verification: VerificationOutcome = Field(default_factory=VerificationOutcome)
    status: RunStatus = RunStatus.RUNNING

    @model_validator(mode="before")
    @classmethod
    def derive_turns_when_absent(cls, data: Any) -> Any:
        """Read a payload written before turns existed as a one-turn conversation.

        Checkpoints already in the database carry only ``user_request``. Refusing them would strand
        every waiting run, so the whole text becomes turn 0. A follow-up merged into that text
        before this change stays inside turn 0: the boundary was never recorded, and guessing it
        back from the separator would invent a fact.
        """
        if isinstance(data, dict) and not data.get("turns"):
            text = data.get("user_request")
            if isinstance(text, str):
                return {**data, "turns": [{"index": 0, "role": TurnRole.USER.value, "text": text}]}
        return data

    @model_validator(mode="after")
    def turns_and_request_agree(self) -> AgentState:
        """Fail closed if the stored turns and the text the model reads have drifted apart."""
        if [turn.index for turn in self.turns] != list(range(len(self.turns))):
            raise ValueError("turns must be numbered 0..n-1 in order")
        if USER_TURN_SEPARATOR.join(turn.text for turn in self.turns) != self.user_request:
            raise ValueError("user_request must be the customer's turns joined in order")
        return self

    @model_validator(mode="after")
    def validate_budgets(self) -> AgentState:
        """Fail closed if a restored or mutated state already exceeds a safety budget."""
        if self.step_count > self.max_steps:
            raise ValueError("step_count cannot exceed max_steps")
        if self.retry_count > self.max_retries:
            raise ValueError("retry_count cannot exceed max_retries")
        return self

    @model_validator(mode="after")
    def reject_sensitive_content(self) -> AgentState:
        """Scan the *whole* JSON form of this state, not a hand-picked list of fields.

        The previous design decorated ``evidence.data`` and ``verification.details`` only. A probe
        across all 16 free-text fields showed that 26 of 32 credential injections were accepted, and
        -- the part that actually matters -- a field added tomorrow would have been accepted by
        default. Attaching the rule to the model instead of to fields inverts the default: new
        fields are covered unless someone deliberately exempts them.

        ``mode="json"`` is not cosmetic. ``UUID`` and ``Decimal`` only become strings in JSON mode,
        and the walker inspects strings; validating ``model_dump()`` would check a representation
        that is never persisted.

        This is defence in depth, not the last line: T017 calls
        :func:`app.security.secrets.validate_persistable` again on the payload it is about to write,
        because a checkpoint restored through a raw dict never passes through here at all.
        """
        try:
            validate_persistable(self.model_dump(mode="json"), "state")
        except SensitiveStateError as exc:
            raise ValueError(str(exc)) from exc
        return self

    @property
    def is_terminal(self) -> bool:
        """Whether no automatic graph execution should continue for this run."""
        return self.status in {
            RunStatus.COMPLETED,
            RunStatus.ESCALATED,
            RunStatus.FAILED,
            RunStatus.SAFE_STOP,
        }


def advance(state: AgentState, /, **changes: Any) -> AgentState:
    """Return a validated copy of ``state`` with ``changes`` applied.

    This is the graph's **only** way to change state. ``model_copy(update=...)`` looks equivalent
    but skips validation, which would silently disable ``extra="forbid"``,
    :meth:`AgentState.validate_budgets` and the whole-state credential scan for every node in the
    graph. Measured on the pinned langgraph (1.2.11): node updates are merged into channels without
    re-validating the model, so a node that bypassed this helper would fail open.

    A rejected change raises ``ValidationError``; the graph must surface that as ``SAFE_STOP``
    rather than letting it become a 500, because "we refused to continue" is not "we broke".
    """
    return AgentState.model_validate({**state.model_dump(), **changes})


#: ``RequestIntent.UNKNOWN.value``, spelled out because that module imports this one.
_UNDECIDED_INTENT = "UNKNOWN"
#: Gaps for a run with no list of orders to choose from. Larger than any list a question can
#: show, and ordered: knowing what the customer wants is closer than not knowing.
_GAP_NO_ORDER_IN_SIGHT = 999
_GAP_NO_GOAL = 1000


def clarification_gap(state: AgentState) -> int:
    """How far the run is from an order it can act on. Smaller is closer; zero is there.

    Read only from what the run established - the goal it settled on and what Java returned for
    the orders - never from a model's opinion of whether the customer was helpful. That keeps
    "this follow-up got us nowhere" a fact two people can check and get the same answer.

    A clue that matched nothing counts as no order in sight even though a fallback list came
    back with it: that list is everything the customer has, which is where the run started.
    """
    if state.intent is None or state.intent == _UNDECIDED_INTENT:
        return _GAP_NO_GOAL
    if state.resolved_order_id is not None:
        return 0
    if state.clue_matched_nothing or len(state.candidate_order_ids) < 2:
        return _GAP_NO_ORDER_IN_SIGHT
    return len(state.candidate_order_ids)


def append_user_turn(state: AgentState, text: str) -> AgentState:
    """Return ``state`` with one more customer turn, and ``user_request`` rebuilt to match.

    The only way a follow-up may enter the state. Changing ``user_request`` alone is refused by
    :meth:`AgentState.turns_and_request_agree`, so a message cannot reach the model without also
    being recorded as the turn it was.

    It also settles the question this turn answers. ``state`` here is exactly what the run knew
    when it asked, so this is the one moment the previous follow-up can be judged: closer than
    the question before it, or not. It is done here rather than in the node that parks the run
    because that node's payload is the one the runtime does not persist.
    """
    turns = [
        *(turn.model_dump() for turn in state.turns),
        {"index": len(state.turns), "role": TurnRole.USER.value, "text": text},
    ]
    gap = clarification_gap(state)
    if state.gap_when_asked is None or gap < state.gap_when_asked:
        stalled = 0
    else:
        stalled = state.stalled_follow_ups + 1
    questions = [question.model_dump() for question in state.questions_asked]
    # The same function the run view publishes the question from, on the same facts, so what is
    # recorded is what the customer was shown. A wait nothing explains published no question, and
    # records none.
    question = clarification_for(
        waiting_for_user=True,
        intent=state.intent,
        clue_matched_nothing=state.clue_matched_nothing,
        candidate_order_ids=state.candidate_order_ids,
    )
    if question is not None:
        questions.append(
            {
                "after_turn": len(state.turns) - 1,
                "kind": question.kind,
                "candidate_order_ids": list(question.candidate_order_ids),
            }
        )
    return advance(
        state,
        turns=turns,
        user_request=USER_TURN_SEPARATOR.join(str(turn["text"]) for turn in turns),
        gap_when_asked=gap,
        stalled_follow_ups=stalled,
        questions_asked=questions,
    )


def grant_turn_budget(state: AgentState, *, per_turn: int, run_total: int) -> AgentState:
    """Return ``state`` allowed ``per_turn`` more steps for a new turn, up to ``run_total``.

    The step budget exists to stop a walk that is going round in circles, and a walk starts with
    each customer message. Charging every turn to one allowance instead made the conversation
    itself the thing that ran out: six short messages spent it, and the turn that finally named the
    order was refused the steps to act on it.

    ``step_count`` is not reset. It is also the position of each tool call in the trace, and two
    calls at the same position could not be told apart.

    ``run_total`` is what keeps this bounded. Each turn costs at least one model call, so without a
    ceiling the only limit on a run's cost would be how many messages fit in the request. At the
    ceiling nothing is added, and the next edge stops the run as it always has.
    """
    if per_turn < 1 or run_total < 1:
        raise ValueError("step allowances must be at least 1")
    allowed = min(state.step_count + per_turn, run_total)
    # Never lowered: a run keeps whatever it was created with, and an allowance below
    # ``step_count`` would make the state invalid rather than stopped.
    return advance(state, max_steps=max(state.max_steps, allowed))
