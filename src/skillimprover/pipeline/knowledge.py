"""Shared Knowledge Repository (plan.md §7 requirement 5, §12 P7):
`.skillimprover/knowledge.sqlite` by default — cross-skill, keyed by
`subject_key`, never by `skill_id` (deliberately not to be confused with
the per-skill Memory index, §5's own Memory-stage-in-detail note). A
cache in front of Research's `web_search` call, never a replacement for
the authoritative per-change `Evidence` the audit log still carries.

Not part of plan.md §11's literal file list as its own module name (the
file tree only lists the *data file*, `.skillimprover/knowledge.sqlite`,
under the project tree — not a `pipeline/knowledge.py` source module) —
new, same precedent as `pipeline/memory.py`'s own sqlite wrapper, which
this module deliberately mirrors in shape.
"""

from __future__ import annotations

import json
import sqlite3
from datetime import datetime, timedelta, timezone
from pathlib import Path

from skillimprover.models import Evidence, KnowledgeConfidence, KnowledgeEntry

_SCHEMA = """
CREATE TABLE IF NOT EXISTS knowledge_entries (
    subject_key TEXT PRIMARY KEY,
    claim TEXT NOT NULL,
    evidence_json TEXT NOT NULL,
    confidence TEXT NOT NULL,
    first_verified_at TEXT NOT NULL,
    last_verified_at TEXT NOT NULL,
    ttl_expires_at TEXT NOT NULL,
    verified_by_skills_json TEXT NOT NULL
);
"""

# plan.md §5 stage 4's source_priority/evidence_tier_floor_by_risk ordering —
# most to least trusted. Mirrored here (not imported from research.py) since
# this module has no reason to depend on a pipeline stage; see ResearchStage's
# own tier-comparison logic for the research-time consumer of this ranking.
_TIER_RANK = {"security_advisories": 0, "official_docs": 1, "changelogs": 2, "papers": 3, "blogs": 4}


def best_tier_rank(evidence: list[Evidence]) -> int:
    """The most-trusted tier among a list of Evidence, as a rank (lower
    = more trusted); an empty list ranks as the least trusted possible."""
    if not evidence:
        return max(_TIER_RANK.values()) + 1
    return min(_TIER_RANK.get(e.source_tier, max(_TIER_RANK.values())) for e in evidence)


def tier_meets_floor(evidence: list[Evidence], floor_tier: str) -> bool:
    return best_tier_rank(evidence) <= _TIER_RANK.get(floor_tier, max(_TIER_RANK.values()))


class KnowledgeRepository:
    """Reads/writes `knowledge.sqlite`. Mirrors `MemoryStage`'s own
    shape (lazy file creation, `sqlite3.DatabaseError` degrades rather
    than crashes) — deliberately, since both are small SQLite-backed
    caches with the same failure modes, just keyed differently (by
    `skill_id` there, by `subject_key` here, never conflated, per §5's
    own Memory-stage-in-detail note)."""

    def __init__(self, db_path: Path, *, ttl_days: int, soft_revalidate_at_pct: float, min_corroborating_sources: int):
        self._db_path = db_path
        self._ttl_days = ttl_days
        self._soft_revalidate_at_pct = soft_revalidate_at_pct
        self._min_corroborating_sources = min_corroborating_sources

    def confidence_for(self, source_count: int) -> KnowledgeConfidence:
        return KnowledgeConfidence.VERIFIED if source_count >= self._min_corroborating_sources else KnowledgeConfidence.PROVISIONAL

    def is_expired(self, entry: KnowledgeEntry, *, now: datetime | None = None) -> bool:
        now = now or datetime.now(timezone.utc)
        return now >= datetime.fromisoformat(entry.ttl_expires_at)

    def needs_soft_revalidation(self, entry: KnowledgeEntry, *, now: datetime | None = None) -> bool:
        """Past `soft_revalidate_at_pct` of its TTL but not yet fully
        expired — plan.md §7: "triggers one cheap confirming query
        rather than a full re-search before reuse." `ResearchStage`
        decides what "cheap confirming query" actually means; this
        just reports the threshold crossing."""
        now = now or datetime.now(timezone.utc)
        if self.is_expired(entry, now=now):
            return False
        first = datetime.fromisoformat(entry.first_verified_at)
        expires = datetime.fromisoformat(entry.ttl_expires_at)
        soft_at = first + (expires - first) * self._soft_revalidate_at_pct
        return now >= soft_at

    def lookup(self, subject_key: str) -> KnowledgeEntry | None:
        if not self._db_path.is_file():
            return None
        try:
            connection = sqlite3.connect(str(self._db_path))
        except sqlite3.DatabaseError:
            return None
        try:
            try:
                row = connection.execute(
                    "SELECT claim, evidence_json, confidence, first_verified_at, last_verified_at, "
                    "ttl_expires_at, verified_by_skills_json FROM knowledge_entries WHERE subject_key = ?",
                    (subject_key,),
                ).fetchone()
            except sqlite3.OperationalError:
                return None  # readable database, but no table yet — nothing recorded
        except sqlite3.DatabaseError:
            return None
        finally:
            connection.close()

        if row is None:
            return None
        claim, evidence_json, confidence, first_verified_at, last_verified_at, ttl_expires_at, verified_by_skills_json = row
        return KnowledgeEntry(
            subject_key=subject_key,
            claim=claim,
            evidence=[Evidence(**e) for e in json.loads(evidence_json)],
            confidence=KnowledgeConfidence(confidence),
            first_verified_at=first_verified_at,
            last_verified_at=last_verified_at,
            ttl_expires_at=ttl_expires_at,
            verified_by_skills=json.loads(verified_by_skills_json),
        )

    def delete(self, subject_key: str) -> None:
        connection = sqlite3.connect(str(self._db_path))
        try:
            with connection:
                connection.execute("DELETE FROM knowledge_entries WHERE subject_key = ?", (subject_key,))
        finally:
            connection.close()

    def expired_entries(self, *, now: datetime | None = None) -> list[KnowledgeEntry]:
        if not self._db_path.is_file():
            return []
        connection = sqlite3.connect(str(self._db_path))
        try:
            keys = [row[0] for row in connection.execute("SELECT subject_key FROM knowledge_entries")]
        except sqlite3.DatabaseError:
            return []
        finally:
            connection.close()
        entries = (self.lookup(key) for key in keys)
        return [entry for entry in entries if entry is not None and self.is_expired(entry, now=now)]

    def record(self, subject_key: str, claim: str, evidence: list[Evidence], confidence: KnowledgeConfidence, consuming_skill: str) -> KnowledgeEntry:
        """A fresh Research result for `subject_key` — always replaces
        any prior entry wholesale (this is a cache of the *current*
        best evidence, not an append-only history; the audit log is
        where history actually lives). `first_verified_at` is preserved
        across a revalidation of an existing entry (the subject has
        been known since then, even if re-confirmed); a brand-new
        subject gets `first_verified_at == last_verified_at`."""
        now = datetime.now(timezone.utc)
        existing = self.lookup(subject_key)
        first_verified_at = existing.first_verified_at if existing else now.isoformat()
        ttl_expires_at = (now + timedelta(days=self._ttl_days)).isoformat()
        verified_by_skills = sorted({*(existing.verified_by_skills if existing else []), consuming_skill})
        entry = KnowledgeEntry(
            subject_key=subject_key,
            claim=claim,
            evidence=evidence,
            confidence=confidence,
            first_verified_at=first_verified_at,
            last_verified_at=now.isoformat(),
            ttl_expires_at=ttl_expires_at,
            verified_by_skills=verified_by_skills,
        )
        self._write(entry)
        return entry

    def mark_reused(self, subject_key: str, consuming_skill: str) -> KnowledgeEntry:
        """A cache hit, reused as-is (no new evidence, no TTL bump) —
        only `verified_by_skills` grows, so a later retraction's
        blast-radius list stays accurate."""
        entry = self.lookup(subject_key)
        if entry is None:
            raise KeyError(f"no knowledge entry for {subject_key!r} to mark reused")
        if consuming_skill in entry.verified_by_skills:
            return entry
        updated = KnowledgeEntry(
            subject_key=entry.subject_key,
            claim=entry.claim,
            evidence=entry.evidence,
            confidence=entry.confidence,
            first_verified_at=entry.first_verified_at,
            last_verified_at=entry.last_verified_at,
            ttl_expires_at=entry.ttl_expires_at,
            verified_by_skills=sorted({*entry.verified_by_skills, consuming_skill}),
        )
        self._write(updated)
        return updated

    def _write(self, entry: KnowledgeEntry) -> None:
        self._db_path.parent.mkdir(parents=True, exist_ok=True)
        connection = sqlite3.connect(str(self._db_path))
        try:
            connection.executescript(_SCHEMA)
            with connection:
                connection.execute(
                    "INSERT OR REPLACE INTO knowledge_entries "
                    "(subject_key, claim, evidence_json, confidence, first_verified_at, last_verified_at, "
                    "ttl_expires_at, verified_by_skills_json) VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
                    (
                        entry.subject_key,
                        entry.claim,
                        json.dumps([e.__dict__ for e in entry.evidence]),
                        entry.confidence.value,
                        entry.first_verified_at,
                        entry.last_verified_at,
                        entry.ttl_expires_at,
                        json.dumps(entry.verified_by_skills),
                    ),
                )
        finally:
            connection.close()
