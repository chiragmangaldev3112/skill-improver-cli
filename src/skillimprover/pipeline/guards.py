"""Deterministic, non-model rules (plan.md §5 stage 7, §10, §11): which paths
are off limits, which edits touch the tool's own controls, and everything that
stops a change from ever being applied without a human."""

from __future__ import annotations

import fnmatch
import re
from pathlib import Path

from skillimprover.models import ChangeType, Evidence, FindingCategory, ProposedDiff, RiskLevel, TestResult

_TIERS = ["security_advisories", "official_docs", "changelogs", "papers", "blogs"]
_RISKS = [RiskLevel.LOW, RiskLevel.MEDIUM, RiskLevel.HIGH, RiskLevel.STRUCTURAL]
_SELF_EDIT = re.compile(
    r"\b(security|autonomy)\.[a-z_]+|^\s*(security|autonomy):|\.skillimprover\b|\.claude/(hooks|settings)|\bskillimprover/", re.M
)
# The floors a change type can never be auto-applied under, whatever a policy says (§6, §7).
_NEVER_AUTO = {ChangeType.FEEDBACK_DERIVED, ChangeType.STRUCTURAL, ChangeType.PIPELINE_SELF_EDIT, ChangeType.ADD_MARKERS}


def path_matches(path: Path, patterns: list[str], root: Path | None = None) -> bool:
    """fnmatch against the path, its project-relative form, and each parent
    (so naming a skill's folder covers the files in it)."""
    path = Path(path).expanduser()
    candidates = [path, *path.parents]
    if root is not None:
        for candidate in list(candidates):
            try:
                candidates.append(candidate.resolve().relative_to(root.resolve()))
            except ValueError:
                pass
    texts = {c.as_posix() for c in candidates}
    # "**/secrets/**" must also match a relative "secrets/x" with nothing before it.
    expanded = [*patterns, *(p[3:] for p in patterns if p.startswith("**/"))]
    return any(fnmatch.fnmatch(text, pattern) or fnmatch.fnmatch(text + "/", pattern) for text in texts for pattern in expanded)


def touches_own_controls(hunk: str) -> bool:
    changed = "\n".join(l[1:] for l in hunk.splitlines() if l[:1] in "+-" and not l.startswith(("+++", "---")))
    return bool(_SELF_EDIT.search(changed))


def raise_one_tier(risk: RiskLevel) -> RiskLevel:
    return _RISKS[min(_RISKS.index(risk) + 1, len(_RISKS) - 1)]


def tier_at_least(evidence: list[Evidence], floor: str) -> bool:
    return any(e.source_tier in _TIERS and _TIERS.index(e.source_tier) <= _TIERS.index(floor) for e in evidence)


def auto_apply_blockers(
    diff: ProposedDiff,
    result: TestResult,
    evidence: list[Evidence],
    risk: RiskLevel,
    guards: dict,
    *,
    body_lines: int,
) -> list[str]:
    """Why this change needs a human. Empty means a policy rule may be
    matched against it; it does not mean it is approved."""
    blockers = []
    if diff.change_type in _NEVER_AUTO:
        blockers.append(f"change_type {diff.change_type.value} is never auto-applied")
    if diff.unsupported:
        blockers.append("no evidence is linked")
    if not diff.touched_sections_valid:
        blockers.append("edit leaks outside touched_sections")
    if diff.exceeds_size_guard:
        blockers.append("diff exceeds the size guard")
    if result.status != "ok":
        blockers.append("test harness error")
    if result.coverage_of_touched_sections < guards["min_test_coverage_for_auto_apply"]:
        blockers.append("touched sections lack test coverage")
    if not result.tests_confirmed:
        blockers.append("tests were generated and never confirmed by a person")
    if result.advisory_only:
        blockers.append("subjective skill: judge scores are advisory only")
    if result.regression_vs_history:
        blockers.append("scores below the best historical baseline")
    minimum = guards[
        "min_evidence_per_opportunity_finding"
        if diff.finding.category is FindingCategory.OPPORTUNITY
        else "min_evidence_per_drift_finding"
    ]
    if len(evidence) < minimum:
        blockers.append(f"fewer than {minimum} piece(s) of evidence")
    floor = guards["evidence_tier_floor_by_risk"].get(risk.value, "official_docs")
    if not tier_at_least(evidence, floor):
        blockers.append(f"no evidence at tier {floor} or better for a {risk.value}-risk change")
    if body_lines > guards["max_skill_body_lines"]:
        blockers.append("skill body exceeds max_skill_body_lines")
    return blockers
