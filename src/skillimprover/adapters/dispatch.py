"""Routes a write to the adapter that produced the model (plan.md §4)."""

from __future__ import annotations

from pathlib import Path

from skillimprover.adapters import FormatAdapter
from skillimprover.adapters.embedded import EmbeddedAdapter
from skillimprover.adapters.prompt_file import PromptFileAdapter
from skillimprover.adapters.skill_md import SkillMdAdapter
from skillimprover.adapters.zip import ZipAdapter
from skillimprover.models import ProposedDiff, SkillModel


class FormatDispatcher(FormatAdapter):
    def __init__(self, zip_adapter: ZipAdapter | None = None):
        self._skill_md = SkillMdAdapter()
        self._zip = zip_adapter or ZipAdapter()
        self._by_format = {
            "skill_md": self._skill_md,
            "prompt_embedded": EmbeddedAdapter(),
            "system_prompt_file": PromptFileAdapter(),
        }

    def can_handle(self, path: Path) -> bool:
        return False  # write-side only

    def read(self, path: Path) -> SkillModel:
        raise NotImplementedError("reading goes through IngestStage")

    def write(self, skill: SkillModel, diff: ProposedDiff) -> None:
        self._owner(skill).write(skill, diff)

    def write_full(self, skill: SkillModel, target_path: Path) -> None:
        self._by_format.get(skill.format, self._skill_md).write_full(skill, target_path)

    def _owner(self, skill: SkillModel) -> FormatAdapter:
        return self._zip if skill.source.kind == "zip" else self._by_format.get(skill.format, self._skill_md)
