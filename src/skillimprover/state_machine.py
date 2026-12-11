"""Change state machine: proposed -> tested -> awaiting_approval -> ... (plan.md §6)."""

from __future__ import annotations

from enum import Enum


class ChangeState(Enum):
    PROPOSED = "proposed"
    TESTED = "tested"
    AWAITING_APPROVAL = "awaiting_approval"
    APPROVED = "approved"
    REJECTED = "rejected"
    APPLIED = "applied"
    POST_APPLY_CHECK = "post_apply_check"
    DELIVERED = "delivered"
    DELIVERY_FAILED = "delivery_failed"
    ROLLED_BACK = "rolled_back"
    ROLLBACK_FAILED = "rollback_failed"
    FAILED = "failed"


class FailureReason(Enum):
    """plan.md §6: `CONFLICT` and friends are `failed.reason` values,
    not separate states."""

    ADAPTER_WRITE_ERROR = "adapter_write_error"
    CONFLICT = "conflict"
    DIRTY_WORKING_TREE = "dirty_working_tree"
    NOT_IN_GIT_REPO = "not_in_git_repo"  # P4 extension: no prior commit to roll back to at all
    LOG_PRECONDITION_FAILED = "log_precondition_failed"
    BUDGET_EXCEEDED = "budget_exceeded"
    TEST_HARNESS_ERROR = "test_harness_error"
    API_ERROR_EXHAUSTED_RETRIES = "api_error_exhausted_retries"


# plan.md §6's state diagram, as literal edges. A transition not listed
# here is refused — the diagram is the specification, not a guideline.
_ALLOWED_TRANSITIONS: dict[ChangeState, frozenset[ChangeState]] = {
    ChangeState.PROPOSED: frozenset({ChangeState.TESTED, ChangeState.FAILED}),
    ChangeState.TESTED: frozenset({ChangeState.AWAITING_APPROVAL, ChangeState.FAILED}),
    ChangeState.AWAITING_APPROVAL: frozenset(
        {ChangeState.APPROVED, ChangeState.REJECTED, ChangeState.PROPOSED}  # request_changes
    ),
    ChangeState.APPROVED: frozenset({ChangeState.APPLIED, ChangeState.FAILED}),
    ChangeState.APPLIED: frozenset({ChangeState.POST_APPLY_CHECK, ChangeState.FAILED}),
    ChangeState.POST_APPLY_CHECK: frozenset(
        {ChangeState.ROLLED_BACK, ChangeState.ROLLBACK_FAILED, ChangeState.DELIVERED, ChangeState.DELIVERY_FAILED}
    ),
    ChangeState.DELIVERY_FAILED: frozenset(
        {ChangeState.DELIVERED, ChangeState.ROLLED_BACK, ChangeState.ROLLBACK_FAILED}
    ),
    ChangeState.DELIVERED: frozenset({ChangeState.ROLLED_BACK, ChangeState.ROLLBACK_FAILED}),
}

_TERMINAL_STATES = frozenset(
    {ChangeState.REJECTED, ChangeState.ROLLED_BACK, ChangeState.ROLLBACK_FAILED, ChangeState.DELIVERED, ChangeState.FAILED}
)


class InvalidTransitionError(Exception):
    pass


class ChangeStateMachine:
    """Owns exactly the transitions plan.md §6 draws — nothing here
    decides *whether* a transition should happen (that's Approval/
    Apply/Log's job); it only refuses one that isn't a legal edge in
    the diagram, so a bug elsewhere can't silently produce an
    impossible state sequence in the audit log."""

    def __init__(self, initial: ChangeState = ChangeState.PROPOSED):
        self._state = initial
        self._history: list[ChangeState] = [initial]

    @property
    def state(self) -> ChangeState:
        return self._state

    @property
    def history(self) -> list[ChangeState]:
        return list(self._history)

    @property
    def is_terminal(self) -> bool:
        return self._state in _TERMINAL_STATES

    def transition(self, to: ChangeState) -> None:
        allowed = _ALLOWED_TRANSITIONS.get(self._state, frozenset())
        if to not in allowed:
            raise InvalidTransitionError(f"{self._state.value} -> {to.value} is not a legal transition (plan.md §6)")
        self._state = to
        self._history.append(to)
