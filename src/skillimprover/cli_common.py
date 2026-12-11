"""What the secondary command modules share."""

from __future__ import annotations

import argparse
from pathlib import Path

from skillimprover import cli
from skillimprover.config import Config, ConfigLoader
from skillimprover.locks import LockWaitTimeout
from skillimprover.models import SkillModel
from skillimprover.pipeline.ingest import NoAdapterError


class Session:
    """Config, locks and ingest for one invocation."""

    def __init__(self, args: argparse.Namespace):
        self.args = args
        self.root = Path(args.project_root).resolve()
        self.config: Config = ConfigLoader().load(self.root)
        self.locks = cli._build_lock_manager(self.config, self.root)
        self.ingest = cli._build_ingest(self.config, self.root)

    def skills(self) -> list[SkillModel]:
        found = []
        for path in cli._discover(argparse.Namespace(paths=[]), self.config, self.root):
            try:
                found.append(self.ingest.ingest(path))
            except (NoAdapterError, OSError) as exc:
                print(f"skipped {path}: {exc}")
        return found

    def skill_named(self, reference: str) -> SkillModel:
        """A discovered skill's name or folder name, or a path to one."""
        path = self.root / Path(reference).expanduser()
        if path.is_file() or (path / "SKILL.md").is_file():
            return self.ingest.ingest(path)
        matches = [s for s in self.skills() if reference in (s.name, s.source.path.name, s.source.path.parent.name)]
        if len(matches) != 1:
            raise SystemExit(f"{reference!r} matches {len(matches)} discovered skills; pass the skill's path instead")
        return matches[0]


def add_command(subparsers, name: str, help_text: str, handler) -> argparse.ArgumentParser:
    def run(args: argparse.Namespace) -> int:
        try:
            return handler(args)
        except LockWaitTimeout as exc:
            print(exc)
            return 1

    parser = subparsers.add_parser(name, help=help_text)
    parser.add_argument("--project-root", default=".", help="project root (default: current directory)")
    parser.set_defaults(handler=run)
    return parser
