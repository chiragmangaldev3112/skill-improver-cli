"""Format adapters: skill_md, prompt_file, embedded, zip, pasted, github (plan.md §4)."""

from __future__ import annotations

import re
from abc import ABC, abstractmethod
from pathlib import Path

from skillimprover.models import BodySection, ProposedDiff, SkillModel

_HEADING_PATTERN = re.compile(r"^(#{1,6})\s+(.*\S)\s*$")
_SLUG_INVALID_CHARS = re.compile(r"[^a-z0-9]+")


class FormatAdapter(ABC):
    """Reads one skill-source format into a SkillModel. Per plan.md §4:
    "only the adapter that produced a model may write it back — the
    normalizer never writes directly." `write()`/`write_full()` default
    to NotImplementedError so a format adapter not yet implemented
    doesn't have to stub them redundantly.
    """

    @abstractmethod
    def can_handle(self, path: Path) -> bool:
        """True if this adapter owns the format found at `path`."""

    @abstractmethod
    def read(self, path: Path) -> SkillModel:
        """Parse `path` into a SkillModel. Never raises on a malformed
        skill — see plan.md §5 stage 1's UNVERIFIED failure mode."""

    def write(self, skill: SkillModel, diff: ProposedDiff) -> None:
        """In-place, diff-based patch at `skill.source.path` — Apply's
        (P4) write-back mechanism."""
        raise NotImplementedError(f"{type(self).__name__}.write() is not implemented yet (plan.md §12)")

    def write_full(self, skill: SkillModel, target_path: Path) -> None:
        """Writes `skill`'s *complete current content* (not a diff) to
        `target_path`, which may not exist yet — Deliver's (P5)
        mechanism for pushing an already-applied skill to a target
        beyond its own source location (plan.md §9's "Claude Code
        global/project" rows: "write to ... through the same adapter
        that produced the model"). Unlike `write()`, there is nothing on
        disk at `target_path` to merge with — the model alone is the
        whole truth here."""
        raise NotImplementedError(f"{type(self).__name__}.write_full() is not implemented yet (plan.md §12)")


def slugify_heading(heading: str, *, used: set[str]) -> str:
    """Deterministic, collision-safe section id from a heading's text —
    shared by every markdown-bodied format (SKILL.md, system-prompt
    files) so the slugging rule is identical regardless of format."""
    base = _SLUG_INVALID_CHARS.sub("-", heading.lower()).strip("-") or "section"
    slug = base
    counter = 2
    while slug in used:
        slug = f"{base}-{counter}"
        counter += 1
    used.add(slug)
    return slug


def parse_markdown_sections(body_text: str) -> list[BodySection]:
    """Splits `body_text` into BodySection entries at each markdown
    heading, 1-indexed inclusive line_range (plan.md §4's
    `body_sections[].id`/`.line_range`). Shared by every format whose
    body is markdown with headings — currently SKILL.md and
    system-prompt files."""
    lines = body_text.splitlines()
    sections: list[BodySection] = []
    used_ids: set[str] = set()
    heading_starts: list[tuple[int, str | None]] = []

    first_heading_line = next((i for i, line in enumerate(lines) if _HEADING_PATTERN.match(line)), None)
    if first_heading_line is None:
        if body_text.strip():
            heading_starts.append((1, None))
    else:
        if any(line.strip() for line in lines[:first_heading_line]):
            heading_starts.append((1, None))
        for i, line in enumerate(lines):
            heading_match = _HEADING_PATTERN.match(line)
            if heading_match:
                heading_starts.append((i + 1, heading_match.group(2)))

    for idx, (start, heading) in enumerate(heading_starts):
        end = heading_starts[idx + 1][0] - 1 if idx + 1 < len(heading_starts) else len(lines)
        section_id = slugify_heading(heading if heading else "preamble", used=used_ids)
        text = "\n".join(lines[start - 1 : end])
        sections.append(BodySection(id=section_id, heading=heading, text=text, line_range=(start, end)))
    return sections


def render_sections(skill: SkillModel, new_text_by_section: dict[str, str] | None = None) -> str:
    """Reconstructs a full body from `skill.body_sections`, in line-range
    order, substituting `new_text_by_section` for touched ones — the
    same reconstruction `ProposeStage`/`ApplyStage` already rely on,
    exposed here so every markdown-bodied adapter's `write`/`write_full`
    can share it instead of each re-implementing section-joining."""
    overrides = new_text_by_section or {}
    ordered = sorted(skill.body_sections, key=lambda s: s.line_range[0])
    return "\n".join(overrides.get(s.id, s.text) for s in ordered)
