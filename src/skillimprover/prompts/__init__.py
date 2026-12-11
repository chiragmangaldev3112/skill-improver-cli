"""Prompt templates shipped with the package and versioned by file name
(plan.md §10): never fetched or edited at runtime. To change one, add the next
version and point its caller at it."""

from __future__ import annotations

from pathlib import Path


def load(name: str) -> str:
    return (Path(__file__).parent / f"{name}.txt").read_text(encoding="utf-8")
