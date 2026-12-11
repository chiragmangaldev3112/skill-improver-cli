"""Pasted-text adapter: no file at all, model exists only in memory + log;
"write-back" re-renders text for copy-paste (plan.md §4's format-adapter
table, row 6).

The `FormatAdapter` ABC's `can_handle(path)`/`read(path)` are inherently
path-based — pasted text never has a path at all, so this adapter never
matches anything through `IngestStage`'s normal dispatch (`can_handle`
always returns False). The real entry point is `read_text()`, which the
CLI calls directly for a dedicated `--paste` flow.
"""

from __future__ import annotations

import hashlib
from pathlib import Path

from skillimprover.adapters import FormatAdapter, parse_markdown_sections, render_sections
from skillimprover.models import IngestStatus, ProposedDiff, SkillModel, SourceInfo


class PastedAdapter(FormatAdapter):
    """Never claims a real path (`can_handle` is always False) — reached
    only via `read_text()`, called directly by the CLI's `--paste` entry
    point, never through `IngestStage`'s path-based dispatch."""

    def can_handle(self, path: Path) -> bool:
        return False

    def read(self, path: Path) -> SkillModel:
        raise NotImplementedError("pasted text has no path — call read_text() directly instead of going through IngestStage")

    def read_text(self, raw_text: str) -> SkillModel:
        return SkillModel(
            skill_id=hashlib.sha256(raw_text.encode("utf-8")).hexdigest(),
            name="pasted-skill",
            format="pasted_text",
            source=SourceInfo(kind="pasted", path=Path("<pasted>")),
            description="",
            body_sections=parse_markdown_sections(raw_text),
            content_hash=hashlib.sha256(raw_text.encode("utf-8")).hexdigest(),
            ingest_status=IngestStatus.UNVERIFIED,
            ingest_warnings=["pasted text has no frontmatter — name/description could not be determined automatically"],
        )

    def write(self, skill: SkillModel, diff: ProposedDiff) -> None:
        """plan.md §4: "'Write-back' = re-render text for the user to
        paste" — there is no file, so the side effect *is* printing the
        result; `render()` below is the pure version for callers (and
        tests) that want the string without the print."""
        print(self.render(skill, diff))

    def render(self, skill: SkillModel, diff: ProposedDiff) -> str:
        return render_sections(skill, diff.new_text_by_section)
