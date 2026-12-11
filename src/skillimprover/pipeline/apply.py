"""Stage 8 + 8.5: Apply and Post-apply verify — durable pending-log-entry
precondition, atomic temp-file+rename write, content_hash CAS check,
dirty_working_tree precondition, then re-read-and-reverify with automatic
revert (-> rolled_back / rollback_failed) on verify failure (plan.md
§5 stages 8 and 8.5, §6).
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timezone

from skillimprover import git_utils
from skillimprover.adapters import FormatAdapter
from skillimprover.budget import BudgetExceededError
from skillimprover.gateway import GatewayError
from skillimprover.git_utils import GitError
from skillimprover.models import ApprovalDecision, ProposedDiff, SkillModel, TestCase
from skillimprover.pipeline.ingest import IngestStage
from skillimprover.pipeline.log import AuditLog
from skillimprover.pipeline.test import TestStage
from skillimprover.state_machine import ChangeState, ChangeStateMachine, FailureReason


@dataclass(frozen=True)
class ApplyOutcome:
    state: ChangeState
    reason: FailureReason | None = None
    skill: SkillModel | None = None  # the re-ingested, post-apply skill, once post_apply_check passes
    log_entries: list[dict] = field(default_factory=list)


def verify_post_apply(
    test: TestStage, written_skill: SkillModel, diff: ProposedDiff, old_skill: SkillModel, held_out_test: TestCase | None
) -> str | None:
    """plan.md §5 stage 8.5: re-parses cleanly, content matches what
    Apply intended, and one held-out test still holds up against the
    real artifact — catches adapter write-back bugs the pre-approval
    test (run against a scratch copy) structurally cannot see.

    A standalone function, not an `ApplyStage` method (P6): `review`
    mode's `ApplyStage` and `pull_request` mode's `PullRequestFlow`
    (`pipeline/pull_request.py`) both need this exact check — the
    difference between the two modes is *what happens before* this
    point (a direct write vs. a merge) and *what happens on failure*
    (auto-revert vs. `rollback_failed`, since reverting a merge commit
    is a materially riskier operation than reverting an uncommitted
    working-tree write), never this verification itself.

    **A real, pre-existing gap this phase found and fixed:** the
    held-out re-run below calls through `ModelGateway` (P6's
    `BudgetTrackingGateway` can raise `BudgetExceededError`; the real
    gateway can always raise `GatewayError`), and nothing here used to
    catch either — a transient API failure or a budget running out
    *during this specific call* would propagate uncaught out of
    `ApplyStage.apply()`, right after a real file write already
    happened. Both are now treated as a verification *problem*
    (triggering the same, already-safe auto-revert path a genuine
    held-out regression would) rather than crashing the process with
    the write already landed and nothing reverted."""
    # Some formats are never "ok" (a prompt file has no frontmatter): what matters is that the write added no problem.
    new_warnings = set(written_skill.ingest_warnings) - set(old_skill.ingest_warnings)
    if written_skill.ingest_status.value != "ok" and (old_skill.ingest_status.value == "ok" or new_warnings):
        return "re-parsed artifact is UNVERIFIED (malformed write-back)"

    sections_by_id = {s.id: s for s in written_skill.body_sections}
    for section_id, expected_text in diff.new_text_by_section.items():
        actual = sections_by_id.get(section_id)
        if actual is None or actual.text != expected_text:
            return f"section '{section_id}' does not match what Apply intended to write"

    if held_out_test is not None:
        try:
            old_score, new_score = test.rerun_one(old_skill, written_skill, held_out_test)
        except BudgetExceededError as exc:
            return f"held-out re-run could not complete: run budget exhausted ({exc})"
        except GatewayError as exc:
            return f"held-out re-run could not complete: gateway error ({exc})"
        if new_score < old_score:
            return f"held-out re-run against the real artifact scored worse (old={old_score:.2f}, new={new_score:.2f})"
    return None


class ApplyStage:
    """Depends on IngestStage (to re-ingest for the CAS check and for
    post-apply re-parsing), TestStage (for 8.5's held-out re-run), and
    an AuditLog (every transition from `approved` onward is logged,
    including the pending-before-write entry) — all via the constructor
    (dependency inversion), so tests never touch the real filesystem's
    git state unless they explicitly set one up."""

    def __init__(self, adapter: FormatAdapter, ingest: IngestStage, test: TestStage, log: AuditLog, *, tool_version: str):
        self._adapter = adapter
        self._ingest = ingest
        self._test = test
        self._log = log
        self._tool_version = tool_version

    def apply(
        self,
        skill: SkillModel,
        diff: ProposedDiff,
        approval: ApprovalDecision,
        change_id: str,
        held_out_test: TestCase | None,
    ) -> ApplyOutcome:
        machine = ChangeStateMachine(ChangeState.APPROVED)
        entries: list[dict] = []

        if not diff.touched_sections_valid:
            return self._fail(machine, entries, change_id, skill, FailureReason.CONFLICT, "hunk leaked outside touched_sections")

        repo_root = git_utils.find_repo_root(skill.source.file)
        if repo_root is None:
            return self._fail(machine, entries, change_id, skill, FailureReason.NOT_IN_GIT_REPO, "no git repo found — nothing to roll back to")

        if not git_utils.is_working_tree_clean(repo_root, skill.source.file):
            return self._fail(machine, entries, change_id, skill, FailureReason.DIRTY_WORKING_TREE, "uncommitted changes present")

        fresh_skill = self._ingest.ingest(skill.source.file)
        if fresh_skill.content_hash != skill.content_hash:
            return self._fail(machine, entries, change_id, skill, FailureReason.CONFLICT, "content_hash no longer matches version_before — a race")

        try:
            pending = self._log.append(
                self._entry(change_id, skill, state="applied", apply_phase="pending", actor=approval.actor, version_after=None)
            )
        except OSError:
            # plan.md §5 stage 8: this write must be durably confirmed
            # *before* the file write begins — if it fails, Apply stops
            # here; the target file is never touched at all.
            return self._fail(machine, entries, change_id, skill, FailureReason.LOG_PRECONDITION_FAILED, "pending log entry could not be written durably")
        entries.append(pending)

        base_branch = None
        if skill.source.kind == "git_repo":
            base_branch = git_utils.current_branch(repo_root)
            try:
                git_utils.create_branch(repo_root, f"skillimp/{skill.name}-{change_id[-8:]}")
            except GitError as exc:
                return self._fail(machine, entries, change_id, skill, FailureReason.ADAPTER_WRITE_ERROR, str(exc))

        try:
            self._adapter.write(fresh_skill, diff)
        except OSError:
            self._log.append(self._entry(change_id, skill, state="failed", reason=FailureReason.ADAPTER_WRITE_ERROR.value, actor=approval.actor))
            return ApplyOutcome(state=ChangeState.FAILED, reason=FailureReason.ADAPTER_WRITE_ERROR, log_entries=entries)

        written_skill = self._ingest.reread(skill)
        machine.transition(ChangeState.APPLIED)
        confirmation = self._log.append(
            self._entry(
                change_id, skill, state="applied", apply_phase="confirmed", actor=approval.actor, version_after=written_skill.content_hash
            )
        )
        entries.append(confirmation)

        outcome = self._post_apply_verify(machine, entries, change_id, skill, written_skill, diff, repo_root, held_out_test)
        if base_branch is not None:
            if outcome.state is ChangeState.POST_APPLY_CHECK:
                git_utils.commit_all(repo_root, f"skillimp: {diff.reason}")
            if outcome.state is not ChangeState.ROLLBACK_FAILED:
                git_utils.checkout_branch(repo_root, base_branch)
        return outcome

    def _post_apply_verify(self, machine, entries, change_id, old_skill, written_skill, diff, repo_root, held_out_test) -> ApplyOutcome:
        machine.transition(ChangeState.POST_APPLY_CHECK)
        problem = verify_post_apply(self._test, written_skill, diff, old_skill, held_out_test)

        if problem is None:
            entries.append(self._log.append(self._entry(change_id, old_skill, state="post_apply_check", result="passed")))
            return ApplyOutcome(state=ChangeState.POST_APPLY_CHECK, skill=written_skill, log_entries=entries)

        entries.append(self._log.append(self._entry(change_id, old_skill, state="post_apply_check", result="failed", reason=problem)))
        try:
            git_utils.checkout_head(repo_root, old_skill.source.file)
        except GitError as exc:
            machine.transition(ChangeState.ROLLBACK_FAILED)
            entries.append(self._log.append(self._entry(change_id, old_skill, state="rollback_failed", reason=str(exc))))
            return ApplyOutcome(state=ChangeState.ROLLBACK_FAILED, log_entries=entries)

        machine.transition(ChangeState.ROLLED_BACK)
        entries.append(self._log.append(self._entry(change_id, old_skill, state="rolled_back", reason="post_apply_check_failed: " + problem)))
        return ApplyOutcome(state=ChangeState.ROLLED_BACK, reason=FailureReason.CONFLICT, log_entries=entries)

    def _fail(self, machine: ChangeStateMachine, entries: list[dict], change_id: str, skill: SkillModel, reason: FailureReason, detail: str) -> ApplyOutcome:
        machine.transition(ChangeState.FAILED)
        entries.append(self._log.append(self._entry(change_id, skill, state="failed", reason=reason.value, detail=detail)))
        return ApplyOutcome(state=ChangeState.FAILED, reason=reason, log_entries=entries)

    def _entry(self, change_id: str, skill: SkillModel, **fields) -> dict:
        return {
            "change_id": change_id,
            "ts": datetime.now(timezone.utc).isoformat(),
            "skill": skill.name,
            "skill_id": skill.skill_id,
            "path": str(skill.source.file),
            "version_before": skill.content_hash,
            "tool_version": self._tool_version,
            **fields,
        }
