# Skill Improver — Implementation Plan

## 1. Design summary

Skill Improver is a Python CLI (`skillimp`) that runs entirely inside the user's own environment. It discovers skills in whatever format they already exist in (SKILL.md folders, CLAUDE.md marker blocks, single-file prompts, zips, pasted text), normalizes them into one internal model, and runs them through a continuous evolution loop, not a one-shot lint pass: **Audit** catches stale facts and behavioral weaknesses in what a skill already declares; **Horizon Scan** independently researches a skill's whole *domain* on its own cadence so a skill with no detectable bug can still be told "a better approach now exists"; **Feedback intake** turns real usage friction (manual reports, optional local-only signal extraction) into the same kind of finding; **Research** validates every finding — regardless of origin — against live, tiered, freshness-tracked evidence, reusing a cross-skill **Shared Knowledge Repository** so the same external fact is never re-researched from scratch per skill; **Version Intelligence** compares the latest and second-latest stable release of a dependency on evidence (bugs, advisories, breaking changes, maturity) before ever recommending an upgrade; **Propose** writes the smallest diff that stays inside the section(s) the finding actually justified; **Test** scores old vs. new with a separate judge model plus held-out tests; **Approval** gates every write behind a recorded decision (human, or a narrowly-scoped policy) before **Apply**, **Deliver**, and a durable, hardened **audit log**; and **Monitor** closes the loop by scheduling the next Horizon Scan, collecting feedback, and tracking when cached knowledge needs revalidation — so "done" for a skill is never permanent, only the current best-evidenced state until the next cycle. No hosted component ever sees skill content except the disclosed, time-boxed Skills-API test upload (§8); everything — git repo, JSONL log, SQLite indexes — lives in files the user controls.

**What changed from a pure bug-fixer:** a system that only reacts to findings its own audit model already suspects from training-data knowledge cannot discover anything genuinely new. Sections 5 and 7 below are built specifically to break that ceiling — Horizon Scan and Research both carry a live `web_search` call that Audit itself deliberately does not, so "is there something better now" is answered by the world, not by the model's memory.

## 2. Verified facts and assumptions

| # | Claim | Status | Source |
|---|---|---|---|
| F1 | Claude Code personal skills live at `~/.claude/skills/<name>/SKILL.md`; project skills at `<repo>/.claude/skills/<name>/SKILL.md`; both scan nested dirs and follow symlinks; live-reloaded except a brand-new top-level `skills/` dir needs a restart | Verified | [code.claude.com/docs/en/skills](https://code.claude.com/docs/en/skills) |
| F2 | Claude API has `POST /v1/skills` (multipart), accepts a zip or individual files, requires all files under one top-level dir containing `SKILL.md` at its root, and skills execute only through the code-execution tool (which must be enabled on the request); input files flow through the Files API | Verified | [platform.claude.com/.../skills/create](https://platform.claude.com/docs/api/beta/skills/create), [skills-guide](https://platform.claude.com/docs/build-with-claude/skills-guide) |
| F3 | Code-execution tool's beta header is `code-execution-2025-05-22` | Verified (may have been superseded — check live docs before shipping) | platform.claude.com beta list |
| F4 | A `skills-2025-10-02` beta header is used by third-party SDKs for the Skills API | Assumption — seen only in LiteLLM/Rust wrapper code, not confirmed on an official Anthropic page in this search | [litellm docs](https://docs.litellm.ai/docs/skills) |
| F5 | `web_search_20250305` is a real server-tool type, runs server-side, no `tool_result` needed from the client | Verified | [platform.claude.com server-tools](https://platform.claude.com/docs/ja/agents-and-tools/tool-use/server-tools) |
| F6 | claude.ai skills require Code execution + file creation enabled; available on paid plans but the exact plan list is inconsistently documented across pages (Pro/Max/Ultra/Team/Enterprise vs. Pro/Max/Team/Enterprise) | Verified core requirement / Assumption on exact plan list | [support.claude.com/12512180](https://support.claude.com/en/articles/12512180-using-skills-on-claude-ai) |
| F7 | No documented API exists for uploading a skill into claude.ai's own skill library — only the UI | Assumption (absence of evidence, not confirmed absence of a feature) | search did not surface one |
| F8 | SKILL.md frontmatter: `name` required (1–64 chars, lowercase/digits/hyphens, must match directory name), `description` required and drives auto-invocation, `allowed-tools` optional space-delimited string (experimental), `license`/`compatibility`/`metadata` optional; body recommended under ~500 lines with detail pushed into reference files | Verified against open spec, cross-checked with Anthropic's own guide | [agentskills.io/specification](https://agentskills.io/specification), [claude.com skills guide](https://claude.com/resources/guides/the-complete-guide-to-building-skills-for-claude/planning-and-design) |
| F9 | Claude Code plugins put `skills/<name>/SKILL.md` at the plugin root (not inside `.claude-plugin/`); manifest `plugin.json` lives in `.claude-plugin/`; marketplace distribution needs matching versions in `plugin.json` and `marketplace.json` | Verified | [code.claude.com/docs/en/plugins-reference](https://code.claude.com/docs/en/plugins-reference) |
| F10 | Claude Agent SDK = prebuilt agent loop, Claude-only, and the Python/TS SDKs shell out to the Claude Code CLI binary as a subprocess (Node.js dependency) | Verified direction / exact subprocess detail is from one third-party comparison, treat as strong assumption | [dev.to SDK deep-dive](https://dev.to/ji_ai/claude-agent-sdk-deep-dive-what-it-means-to-use-claude-code-as-a-library-57bg) |
| F11 | LangGraph = model-agnostic graph-of-nodes primitives, ~3x the code of an equivalent SDK agent for simple cases, aimed at long-running multi-model workflows needing fine-grained control/durability | Verified direction, benchmark numbers are single-source and unreplicated | [truefoundry comparison](https://www.truefoundry.com/blog/claude-agent-sdk-vs-langgraph) |
| F12 | Package versions `claude-agent-sdk 0.2.177`, `langgraph 1.2.19` | Assumption (one blog's snapshot, will be stale by implementation time) | same as F11 |
| F13 | The installed `anthropic` Python SDK (0.125.0) exposes `client.skills.{create,retrieve,list,delete}` and `client.skills.versions.{create,retrieve,list,delete}` as stable (non-beta-prefixed) resources — `create` posts multipart to `/v1/skills` exactly as F2 describes; redelivery updates an existing skill via `skills.versions.create(skill_id=...)` rather than creating a new skill object; `skills.delete(skill_id)` and `skills.versions.delete(version, skill_id=...)` both exist. No beta header is attached to these calls by this SDK version's defaults, which supersedes F3/F4's beta-header assumption for this specific endpoint family (F3/F4 may still apply to code-execution or other betas). **This resolves open question #1** (§16): there is a real update path (a new version under the same skill id) and a real delete path; `installs.json` should track one skill id per target with its current version, not a growing list. | Verified — inspected directly against the installed SDK's source (`inspect.getsource`), not documentation | local `anthropic` package, version 0.125.0 |

**Implication used below:** because F2/F5 put `web_search` and the Skills API's code-execution path directly on the plain Messages API, nothing here requires the Agent SDK to satisfy Fixed Decision #1. The framework choice is argued in Part 2 §11, but the pipeline design below assumes direct `anthropic` Python SDK calls through a thin gateway, not Agent-SDK- or LangGraph-mediated calls — flagged here so Part 2's recommendation doesn't come out of nowhere. Horizon Scan, Version Intelligence, and the Shared Knowledge Repository (§5, §7) are built entirely on the same two primitives (`web_search` + the gateway's own SQLite/JSONL storage) — none of them require new API surface or a new vendor dependency beyond what F2/F5 already established.

## 3. Architecture

```mermaid
flowchart TB
    CLI["CLI (skillimp)"] --> CFG[Config loader\nconfig.yaml]
    CLI --> FDISC["File discovery scanner (§4)"]
    FDISC --> ADAPT[Format adapters\nSKILL.md / prompt-file / embedded / zip / pasted]
    ADAPT --> NORM[Normalizer\n-> Internal Skill Model]
    NORM --> STORE[(Skill store\ngit working copy)]
    NORM --> MEM[Memory engine\nper-skill findings/decisions]
    MEM --> AUDIT[Audit engine\ndrift + behavior]
    MEM --> HSCAN["Horizon Scan engine\n(independent discovery, §7)"]
    FEEDBACK["Feedback intake\nmanual + opt-in local signals (§7)"] --> AUDIT
    AUDIT --> RESEARCH[Research engine\nweb_search + evidence validation]
    HSCAN --> RESEARCH
    FEEDBACK --> RESEARCH
    KNOW[(Shared knowledge\nrepository, cross-skill)] <--> RESEARCH
    RESEARCH --> VERINTEL["Version Intelligence\nlatest vs second-latest (§7)"]
    VERINTEL --> PROPOSE[Diff proposer\nwriter model, section-scoped]
    RESEARCH --> PROPOSE
    PROPOSE --> TEST[Test harness\nephemeral skill load + judge model]
    TEST --> GATE[Approval gate\nstate machine]
    GATE -->|approved| APPLY[Apply engine\nadapter write-back, section-scoped]
    APPLY --> STORE
    APPLY --> DELIVER[Delivery adapters]
    DELIVER --> TARGETS[(Download / Claude Code\nglobal+project / claude.ai zip /\nClaude API / plain text)]
    DELIVER --> MONITOR["Monitor\nre-evaluation cadence (§7)"]
    MONITOR -.schedules.-> HSCAN
    MONITOR -.collects.-> FEEDBACK
    MONITOR -.revalidates.-> KNOW
    APPLY --> APPLYV["8.5 Post-apply verify"]
    APPLYV --> DELIVER
    GATE --> LOG[(Audit log\nJSONL hash+MAC-chain + .md changelog)]
    APPLY --> LOG
    APPLYV --> LOG
    TEST --> LOG
    DELIVER --> LOG
    RESEARCH --> LOG
    LOG -.writes back.-> MEM
    LOG -.writes back.-> KNOW
    TRIGGER[Triggers\nmanual / cron / CI / release-watch / feedback-threshold / security-advisory] --> CLI
    GATE_UI[Approval UI\nCLI prompt / PR / policy engine] --- GATE
```

**`pull_request` mode is a variant of this diagram, not a different one — see §6:** the `PR` entry under `GATE_UI` above is `pull_request` mode's Approval-stage action, not a Deliver-stage action; §6 spells out exactly what Apply and Deliver each degrade to once a merge is what triggers `approved`, since the diagram above (like the linear stage table in §5) only shows the one shared shape all four autonomy modes start from.

**Naming note (a real ambiguity, resolved deliberately):** "discovery" already names two unrelated things in this plan — the *file* discovery scanner (§4, finds skill files on disk) and the user-facing capability this plan calls "Independent Discovery" (finding new tech/approaches for a skill's domain). To avoid that collision propagating into code, config keys, and log event types, the second capability is named **Horizon Scan** everywhere outside of prose describing the requirement it satisfies. `discovery:` in config stays the file scanner (§4, unchanged); the new capability's config block is `horizon_scan:` (§11).

Everything to the left of `DELIVER` runs locally or in the user's CI; the only network calls are to `api.anthropic.com` (model + `web_search` + skills-create for ephemeral testing) and, for the PR autonomy mode, the user's own git host.

## 4. Format-adapter and discovery design

**Internal Skill Model** (in-memory, cached under `.skillimprover/cache/<skill_id>.json` for diffing, never the system of record — the source file always is):

```yaml
skill_id: a1b2c3...              # sha256 of resolved source path, stable across runs
name: pdf-extractor
format: skill_md | system_prompt_file | prompt_embedded | pasted_text
source:
  kind: local_path | git_repo | zip | pasted
  path: skills/pdf-extractor/SKILL.md
  repo_root: /abs/path/to/repo        # null for pasted/zip-outside-repo
  markers: {start: "<!-- skillimp:pdf-extractor:start -->", end: "...:end"}  # prompt_embedded only
description: "Extracts tables from PDFs using pdfplumber..."
triggers: ["pdf table extraction", "parse pdf"]
tools_allowed: ["Bash", "Read"]
dependencies:
  libraries:   [{name: pdfplumber, version_constraint: ">=0.11", last_verified: 2026-06-01}]
  techniques:  [{name: "layout-aware table detection", source_url: "...", last_verified: 2026-06-01}]
body_sections: [{id: proc, heading: "## Process", text: "...", line_range: [12, 40]}]
assets: [{path: scripts/extract.py, type: script, size_bytes: 2048}]
tests: [{id: t1, kind: generated, input: "...", expected: "...", confirmed_by_user: true, covers_section: proc}]
content_hash: 7f9e...             # of the FULL normalized model — frontmatter + body + touched_sections-relevant metadata, not body text alone. This is the field Apply's CAS check (§5 stage 8) compares against `version_before`; scoping it to body-only would let a concurrent frontmatter-only change (e.g. `allowed-tools`) race undetected, which is exactly the bug this wider scope exists to close.
last_verified_date: 2026-06-01
```

Two additions to the schema vs. the original model: `body_sections[].id` is now a stable identifier (not just a heading string) so a diff can declare *which* section it touches without relying on fuzzy heading matching; `tests[].covers_section` lets Test (stage 6) compute real per-section coverage instead of only a global pass/fail.

Each adapter implements `read(source) -> SkillModel` and `write(SkillModel, diff) -> None`, and only the adapter that produced a model may write it back — the normalizer never writes directly. This keeps "write back in the original format" mechanical rather than inferred.

| Format | Read | Write-back rule |
|---|---|---|
| SKILL.md folder | Parse YAML frontmatter + body + list `scripts/`, `references/`, `assets/` | Patch frontmatter/body in place; reject any hunk outside the diff's declared `touched_sections` (see Knowledge preservation below) |
| Single-file system prompt | Whole file is the body; no frontmatter | Rewrite whole file from new body, still validated against `touched_sections` before the rewrite is accepted |
| Prompt-embedded (CLAUDE.md etc.) | Only the span between `<!-- skillimp:<id>:start -->` / `:end` markers | Reject any proposed edit whose hunk falls outside the markers *or* outside `touched_sections` (both checks apply — the marker is the format boundary, `touched_sections` is the finding-relevance boundary); if the file changed around the markers since last read (hash mismatch on the surrounding content), abort with `failed{reason: conflict}` (§6), don't silently re-anchor |
| GitHub repo | Clone/pull to a scratch worktree, then treat as local_path/zip; before read, checks `git status --porcelain` plus `.git/MERGE_HEAD`/`.git/rebase-merge` — a dirty or mid-merge/mid-rebase tree aborts with `reason: dirty_working_tree` before Ingest reads anything, rather than silently reading on top of uncommitted human work | Commit on a branch, never on the tracked checkout directly; the identical dirty/mid-merge check runs again immediately before Apply writes, since time may have passed since the read |
| Zip upload | Extract to scratch dir, require a `SKILL.md` at some top level (mirrors F2's packaging rule) | Re-zip on delivery, same top-level layout |
| Pasted text | No file at all; model exists only in memory + log | "Write-back" = re-render text for the user to paste; this skill is marked `source.kind: pasted` forever, it can never move to another autonomy mode that needs a file path |

**Marker insertion for prompt-embedded skills:** the tool never adds markers unilaterally. First run on a file like `CLAUDE.md` that *looks* like it contains a skill-shaped section (detected heuristically: a heading plus imperative instructions) produces a *proposal* — "wrap lines 40–78 as a tracked skill?" — logged as its own approval-gated change (`change_type: add_markers`). Only after that's approved do markers get written. If the file changes outside the markers between runs, the adapter diffs the *outside* content hash; a mismatch doesn't block editing inside the markers, but it's surfaced as a warning in the next audit report ("surrounding file changed since markers were added, re-check placement is still correct").

**Discovery (file discovery — unrelated to Horizon Scan, see §3's naming note):**

```yaml
# config.yaml excerpt
discovery:
  scan_paths: [".", "~/.claude/skills"]     # .claude/skills under each is always included
  include: ["skills/pdf-extractor"]          # persisted after user confirms the discovery report
  exclude: ["skills/experimental-*"]
```

Flow: scan → produce a table (path, detected format, name, description snippet) → CLI prompt lets the user toggle each row → selections persist to `discovery.include`/`exclude` so re-runs don't re-ask. Non-technical users get the same table rendered as a numbered list with y/n prompts, no YAML editing required (the config file is written for them).

**Knowledge preservation — section-scoped diffs, all formats (requirement 3):** the marker check above only protects embedded skills, and only at the file-boundary level — it never stopped a diff from drifting into an unrelated paragraph *inside* the markers, and no equivalent boundary existed at all for SKILL.md/system-prompt/pasted formats. That gap is closed structurally, not by prompt instruction alone:

1. Every `Finding` (from Audit, Horizon Scan, or Feedback — §5, §7) must cite the `body_sections[].id`(s) it concerns, inherited from the section's `line_range`.
2. Propose (stage 5) must emit `touched_sections: [id, ...]` naming exactly the sections its diff's hunks fall inside, plus the hunks themselves.
3. Apply (stage 8) parses the diff's actual line ranges against the *current* `body_sections` map and hard-aborts with `failed{reason: conflict}` (§6) — the same discipline already used for marker drift and version races — if any hunk falls outside `touched_sections` by more than `quality_guards.section_scope_slack_lines` (default 2, config §11). This is enforced in code at Apply, not left to the writer model's compliance with the Propose prompt's "smallest edit" instruction.
4. Test (stage 6) separately computes `coverage_of_touched_sections`: the fraction of `touched_sections` that have at least one `tests[].covers_section` entry. A diff touching a section with zero test coverage is never eligible for policy-mode auto-apply (`quality_guards.min_test_coverage_for_auto_apply`, §11) regardless of its `risk_level` — it is forced into mandatory human review, because nothing would have caught a silent regression there.

This generalizes the existing marker-boundary rule into a uniform, all-formats, code-enforced guarantee: a change can shrink or rewrite the section a finding named, but it cannot silently touch — or lose — anything outside it.

## 5. Stage-by-stage pipeline design

```mermaid
flowchart LR
    S1[1.Ingest/Normalize] --> SM[2.Memory]
    SM --> S2[3.Audit]
    SM --> S2H[3H.Horizon Scan]
    S2F[3F.Feedback intake] --> S3[4.Research]
    S2 --> S3
    S2H --> S3
    S3 -.version findings.-> S3V[4V.Version Intelligence]
    S3V --> S4[5.Propose diff]
    S3 --> S4
    S4 --> S5[6.Test old vs new]
    S5 --> S6{7.Approval gate}
    S6 -->|approved| S7[8.Apply]
    S6 -->|rejected| END1[logged, stop]
    S6 -->|request-changes| S4
    S7 --> S7V[8.5 Post-apply verify]
    S7V --> S8[9.Deliver]
    S7V -.failure.-> S7VF[post_apply_check_failed] --> S7VRB["auto-revert to prior commit\n-> rolled_back (never delivery_failed)"]
    S7VRB -.revert itself fails.-> S7VRBF[rollback_failed\nmandatory human intervention]
    S8 --> S8M[9.5 Monitor]
    S8M -.re-evaluation trigger.-> S2
    S8M -.re-evaluation trigger.-> S2H
    S8 --> S9[10.Log]
    S8 -.deliver-stage failure.-> S8F[delivery_failed\nretry or rollback]
    S9 -.writes back.-> SM
```

| Stage | Input | Output | Failure modes | Model call |
|---|---|---|---|---|
| 1. Ingest/Normalize | Raw source file(s) | `SkillModel` + `content_hash` | Malformed frontmatter → flagged `UNVERIFIED`, skill still loads with blanks; markers overlap another skill's → hard error, no silent merge | none (pure parsing) |
| 2. Memory | `skill_id` + current `content_hash` | `MemoryContext{rejected_patterns, approved_patterns, recurring_false_positives, prior_test_baselines, user_notes}` | First run / no history → empty `MemoryContext`, not an error; index unreadable/corrupt → proceed with an empty context and flag `memory_unavailable` in the run report rather than blocking | none for plain retrieval; one cheap compaction call only when a skill's raw history exceeds a size threshold (e.g. 50+ past entries) — compaction is **lossy only for narrative detail** (old `approved_patterns` diff text beyond its shape signature); it never summarizes away a `rejected_patterns` entry's structured matching keys (hunk-shape signature, reason, TTL expiry timestamp), because those are exactly what stage 3/5's exact-match suppression logic depends on — a compacted-away match key would silently let an old rejection resurface without the TTL mechanism (§5 Memory detail) ever intending that |
| 3. Audit | `SkillModel` + its last audit's `content_hash` + `MemoryContext` | List of `Finding{category: drift\|behavior, detail, severity, sections: [id]}` | Nothing to flag ≠ error — "no findings" is a valid, loggable outcome; a finding matching a `rejected_pattern` is suppressed unless new evidence invalidates the prior rejection reason, and suppression itself is logged so it stays visible, not silently dropped | One call, structured output, **no tool** — bounded by the model's own training knowledge of what's already named in `dependencies`/`techniques`. This is intentional and limiting by design: Audit only ever asks "is what I already know this skill declares possibly stale," never "what don't I know about this domain" — that question belongs to stage 3H, precisely because stage 3 cannot answer it. Prompt: "Given this skill's declared dependencies/techniques, body, and prior rejected/approved findings in {MemoryContext}, list (a) facts that may be outdated given today's date is {date} and (b) description/trigger ambiguity, missing edge cases, length bloat, absent tests — cite the exact section id per finding, and skip anything matching a prior rejection unless the evidence has changed." |
| 3H. Horizon Scan *(requirement 1)* | `SkillModel.description` (the skill's stated domain/purpose) + `MemoryContext` + a Shared Knowledge Repository lookup for that domain's existing entries | List of `Finding{category: opportunity, detail, candidate: {name, claim}, sections: [id]}` | Runs on its own cadence (`horizon_scan.cadence_days`, default 30 — independent of, and typically rarer than, Audit, since it is strictly more expensive and more speculative); "nothing better found" is a valid, loggable outcome, identical in kind to Audit's "no findings"; a candidate that can't be corroborated (§4 Research) never reaches Propose | `web_search` tool call(s), explicitly **not** scoped to `dependencies`/`techniques` — the prompt is "given this skill exists to {description}, what current tools, techniques, or research would a specialist in this domain today consider state of the art, and does any of it materially improve on what this skill currently does." This is the one call in the whole pipeline permitted to surface something the skill's own text never mentioned. |
| 3F. Feedback intake *(requirement 6)* | Manual `skillimp feedback add <skill> "<note>"` entries (always available) + optional opt-in local-only pattern extraction from the user's own session logs (§7, §10) | `Finding{category: feedback, detail, occurrences, sections: [id]}`, materialized only once `feedback.min_occurrences` corroborating reports land within `feedback.window_days` | A single report is recorded but does not become an actionable `Finding` below the occurrence threshold — logged as `feedback_recorded`, not `feedback_finding`, so isolated noise can't trigger a cycle on its own; every entry's `actor` must pass the same authenticated-human schema already enforced for `user_notes` (§5 Memory, unchanged) or it's quarantined, never silently trusted | none for manual entries; one local, non-uploading extraction pass only if `feedback.automated_local_signals: true` — see §7 and §10 for the privacy design, which is the entire reason this is opt-in and off by default |
| 4. Research | Each `Finding` regardless of category — **`drift`, `behavior`, `opportunity`, or `feedback`; an earlier revision of this row listed only three of the four categories Audit can actually emit, silently leaving every `behavior` finding unable to ever receive evidence — `behavior` is now explicitly included** | `Evidence{url, retrieved_at, source_published_at, claim, source_tier, confidence}`, written through to the Shared Knowledge Repository (§7) keyed by subject, not by skill — **or**, for a `behavior` finding with no meaningful external claim to cite (e.g. "this description is ambiguous" critiques the skill's own text, not a fact about the world), `evidence_status: self_evident` with an empty `Evidence[]` — a *recognized, intentional* classification, not a search failure | Search returns nothing → finding stays `no_evidence`, never silently dropped; low-trust/conflicting sources → both recorded, tier noted, proposer must pick or present both; `opportunity` findings require `quality_guards.min_evidence_per_opportunity_finding` (default 2 — higher than drift's 1); a source claiming `official_docs` tier for a subject with a `research.trusted_domains` (§11) entry must match that entry's canonical domain or is downgraded to `blogs` tier regardless of which category a domain-shape heuristic first assigned it — closes the common case of a convincing-but-non-canonical domain impersonating an official source for a *named* dependency; a subject with no pinned entry still tiers categorically, a narrower, documented residual risk (§16) | `web_search_20250305` tool call(s) — but **first checks the Shared Knowledge Repository** for a fresh, sufficiently-tiered entry on the same subject before spending a new search; a repository hit below this finding's required evidence tier (§11's `evidence_tier_floor_by_risk`) triggers a supplemental search to raise it, not a full re-research. Source priority enforced by a post-filter ranking security-advisory domains first, then official-docs/changelog, then arxiv/papers, then blogs. A `behavior` finding is checked first against the SKILL.md specification (F8) and Anthropic's own authoring guide as a citable source; only once neither applies does it resolve to `self_evident`. |
| 4V. Version Intelligence *(requirement 2, invoked by stage 4 only for dependency-version `drift`/`opportunity` findings)* | A dependency name + the Research evidence gathered so far | `VersionRecommendation{chosen: latest\|second_latest\|current\|unverified, rationale, evidence_ids}` | See the decision rule in §7 — covers "latest has bugs," "security fix only in latest," and "evidence insufficient for either" as first-class, not edge-case, outcomes | One or two additional `web_search` calls specifically for the latest and second-latest stable releases' notes/advisories/issue trackers, run through the same Research evidence structure |
| 5. Propose | `Finding` + `Evidence[]` (+ `VersionRecommendation` where applicable) + `MemoryContext` | `ProposedDiff{hunk, touched_sections, reason, evidence_ids, risk_level, change_type}` | Diff with no linked evidence or failing test → still produced but tagged `unsupported`, which the quality guard in §6 blocks from ever reaching auto-apply; a hunk matching a previously-rejected diff's shape is still produced but flagged `repeat_of:<change_id>` so the approver sees it was tried before and why it was rejected; a diff whose minimal form still cannot fit `quality_guards.max_diff_lines_per_change` because the change is genuinely structural (a technique/library swap, not a patch) is allowed the higher `max_diff_lines_per_change_structural` ceiling (§11) **only** under `change_type: structural`, which is unconditionally excluded from policy auto-apply (§6) regardless of risk/evidence | One call per finding (not batched, to keep diffs small per R6). Prompt: "Produce the smallest edit to {touched_sections} that addresses {finding}, citing {evidence}. If you cannot support a change with evidence, say so instead of inventing one. If {MemoryContext} shows a similar edit was rejected before, note why and explain what's different now. Name exactly which section ids your hunk touches." |
| 6. Test | Old `SkillModel` + `ProposedDiff` applied in a scratch copy + `prior_test_baselines` from `MemoryContext` | `TestResult{old_score, new_score, judge_notes, held_out_pass, coverage_of_touched_sections}` | No existing tests → generate candidates, present to user as its own approval step before they count as ground truth; package create/run on Skills API fails → `TestResult.status = error`, treated as a fail for gating purposes, never silently skipped; `coverage_of_touched_sections < 1.0` on any touched section forces mandatory review per §4's Knowledge preservation rule, independent of the score itself | Writer-model output is not scored by the writer; see §8 for the harness mechanics (ephemeral Skills-API load for SKILL.md format, system-prompt injection for prompt formats) |
| 7. Approval | `ProposedDiff` + `TestResult` | `ApprovalDecision` | No response within `autonomy.policy.approval_timeout_hours` (policy mode only; `review`/`pull_request`/`dry_run` have no timeout — a human or a PR merge decides on their own schedule) → stays `awaiting_approval`, **never** auto-transitions to `approved` or `rejected`; a timeout only ever produces a *report* entry (`skillimp status` lists stale `awaiting_approval` items by age, mirroring the `apply_unconfirmed` reconciliation already defined for stage 10) — reporting, not an automated state change, so a stuck human review in `review` mode is surfaced, never silently force-closed | none, or one judge call only in policy mode to compute `risk_level` if not already set — floored by a deterministic, non-LLM signal (diff touches `allowed-tools`, is a deletion, a major-version bump, `change_type: structural`, originates from a `feedback` finding, touches a section with `coverage_of_touched_sections < 1.0`, or exceeds the applicable `max_diff_lines_per_change*`); the judge may raise the floor, never lower it. In `pull_request` mode specifically, this stage's action *is* pushing the branch and opening the PR — see §6's explicit stage-mapping note for this mode. |
| 8. Apply | Approved diff | A durably-written `pending` log entry (§6) — **this write must be durably confirmed (fsynced) before the file write begins; if the pending-entry write itself fails, Apply aborts immediately with `reason: log_precondition_failed` and the target file is never touched at all** — then the new `SkillModel` + bumped `content_hash` (old version kept at prior git commit), then a confirmation log entry | Adapter write fails (disk, lock, permissions) → `failed{reason: adapter_write_error}`, nothing partially written (write to temp file + atomic rename); working tree dirty/mid-merge (§4) → `failed{reason: dirty_working_tree}`; on-disk `content_hash` no longer matches the diff's `version_before` → `failed{reason: conflict}` (formerly an informally-named `CONFLICT` outcome with no state-machine representation — it is now one of `failed`'s enumerated `reason` values, same as the others in this cell, not a separate undefined state); hunk falls outside `touched_sections` beyond slack → `failed{reason: conflict}` identically. **In `pull_request` mode, this stage performs no write of its own** — see §6's stage-mapping note | none |
| 8.5 Post-apply verify | Applied skill, re-read from disk/API through the same format adapter | Re-parsed `SkillModel` confirmed to match the `content_hash` Apply intended; one held-out test re-run against the real on-disk/delivered artifact | Re-parse fails, hash mismatch, or the held-out re-run fails → `post_apply_check_failed`, which triggers an **immediate, automatic revert to the prior git commit** (not a manual follow-up, and not routed through `delivery_failed`'s retry logic, since there is nothing to usefully retry — the write-back mechanism itself produced the bad artifact, so retrying the identical write is expected to reproduce the identical bug) → state transitions directly to `rolled_back`; the specific adapter/format pairing is flagged `apply_mechanism_suspect` in the next run's report so a persistently broken adapter can't hide behind silent auto-revert-and-stop; if the revert itself fails (disk error, git error) → `rollback_failed`, surfaced for mandatory human intervention, never retried silently forever | One held-out test re-run (same judge-call shape as stage 6) |
| 9. Deliver | Applied skill that passed 8.5's post-apply verify + target config | `DeliveryResult{target, status, installed_path_or_url}` | Target unreachable/not automatable (claude.ai) → `delivery_failed` with a human-readable next step, never reported as success | none, except PR body text generation (one call) |
| 9.5 Monitor *(requirement 7 — the loop's closing stage)* | Delivered skill's schedule state + incoming Feedback intake records + Shared Knowledge Repository TTLs | Enqueued re-evaluation triggers back into stage 3/3H, routed through the normal `TRIGGER → CLI` entry point (§3) | Runs continuously/async, independent of any one change's pipeline run; a trigger for a skill whose prior change is still mid-pipeline is enqueued and waits on the existing per-`skill_id` lock (§6) rather than racing it — no new concurrency primitive needed | none (scheduling/bookkeeping only) |
| 10. Log | Every stage's output, including Research's writes to the Shared Knowledge Repository and Feedback intake's recorded reports | Appended JSONL + changelog entry + updated per-skill memory index | Log write fails → the *triggering* stage's result is held back from being reported "done" until the log write succeeds; a `pending` entry from stage 8 with no matching `applied`/`failed` follow-up is surfaced by the next run's audit as `apply_unconfirmed` for human reconciliation | none |

**Memory stage, in detail:** backed by the same SQLite index that mirrors the JSONL audit log (§6), keyed by `skill_id`. **This is deliberately per-skill and must not be confused with the Shared Knowledge Repository (§7), which is cross-skill and keyed by subject** — Memory remembers *this skill's* history of decisions (what was rejected, approved, why); the Knowledge Repository remembers *facts about the world* (pdfplumber's EOL status) that are true regardless of which skill asks. It is read-only retrieval, never a separate source of truth — everything in `MemoryContext` is a derived view over past logged `ApprovalDecision`s and `TestResult`s for that skill, so it can be rebuilt from the log at any time (`skillimp memory rebuild`) if the index is lost or disputed. What it tracks per skill:
- `rejected_patterns`: hunk shape + reason for every `rejected` change, so stage 3/5 don't re-propose the same fix without new justification. Each suppression carries a TTL (config-driven, default a set number of runs or months); once it expires, the finding resurfaces for reconfirmation instead of staying silently suppressed on one past human call forever. `skillimp memory audit` lists every currently-active suppression and its age.
- `approved_patterns`: hunk shape + reason for every `applied`/`delivered` change, used as positive examples in the propose prompt (tone, granularity the user has already accepted). **On a later `rolled_back` transition for that same change (§6, §9), the corresponding entry is marked `retracted: true` via a new append-only log entry — never edited or deleted in place — and excluded from future propose-prompt examples, with the retraction reason logged.** Without this, a pattern real-world use later proved bad would keep being recommended indefinitely on the strength of a decision that was itself subsequently undone.
- `recurring_false_positives`: findings raised 2+ times and rejected each time with the same reason — promoted here so they stop costing a research+propose cycle every run. **This inherits the identical TTL/resurfacing mechanism as `rejected_patterns` above, not a separate permanent-suppression rule** — by default at `recurring_false_positives.ttl_multiplier` (default 3) times the base `rejected_patterns` TTL, reflecting the stronger evidence of repeated rejection, but never infinite. An earlier revision left this entry with no TTL at all, which would have reintroduced on this specific path the exact permanent-silent-suppression risk the TTL on `rejected_patterns` was added to prevent — resolved by reusing one mechanism at two durations rather than defining a second, contradictory one.
- `prior_test_baselines`: last known `old_score`/`new_score`/test IDs, so stage 6 can detect regressions against history, not just against the single immediately-preceding version.
- `user_notes`: free-text the approver can attach to a `rejected`/`approved` decision ("this verbosity is intentional for new hires") that stage 3/5 must treat as a standing constraint until the user removes it. Writing one goes through the identical authenticated-human path as a real approval decision, never a model-only call; memory rebuild quarantines (excludes from `MemoryContext`) any log entry carrying a `user_notes` field whose `actor` doesn't match the authenticated-human schema, so a forged or model-originated note can't silently become a standing constraint.

## 6. Change state machine, autonomy modes, audit log

```mermaid
stateDiagram-v2
    [*] --> proposed
    proposed --> tested
    tested --> awaiting_approval
    awaiting_approval --> approved
    awaiting_approval --> rejected
    awaiting_approval --> proposed: request_changes (new revision)
    approved --> applied
    applied --> post_apply_check
    post_apply_check --> rolled_back: auto_revert (post_apply_check_failed)
    post_apply_check --> rollback_failed: auto_revert_failed
    post_apply_check --> delivered
    post_apply_check --> delivery_failed: deliver_stage_failed
    delivery_failed --> delivered: retry
    delivery_failed --> rolled_back
    delivery_failed --> rollback_failed
    delivered --> rolled_back
    delivered --> rollback_failed
    proposed --> failed
    tested --> failed
    approved --> failed
    applied --> failed
    rejected --> [*]
    rolled_back --> [*]
    rollback_failed --> [*]
    delivered --> [*]
    failed --> [*]
```

Two disambiguations this diagram now makes explicit that an earlier revision left implicit: first, `post_apply_check --> delivery_failed` and the new `post_apply_check --> rolled_back` edge are **not alternate names for the same failure** — the former means stage 8.5 passed but stage 9 (Deliver) itself failed (target unreachable, etc., §9), the latter means stage 8.5 itself failed, which always resolves by automatic revert, never by retry, because retrying an identical write-back bug reproduces the identical bug (§5 stage 8.5). Second, `approved --> failed` now exists alongside `applied --> failed`, because an Apply failure (disk error, `conflict`, `dirty_working_tree`) occurs *while attempting* the `approved → applied` transition and that transition never completes — the state was never actually `applied` at the moment of failure, so the edge has to originate from `approved`, not from a state the change never reached. `rollback_failed` is a new terminal state (distinct from `failed`, so a corrupted-rollback case is never confused with an ordinary pipeline failure in reporting) reached whenever an automatic or human-requested revert itself cannot complete (git error, disk error) — it requires mandatory human intervention and the tool never retries it silently.

`CONFLICT`, used informally in earlier revisions of this plan as a bare label with no state-machine representation, is formally **a `reason` value on `failed`**, not a separate state — `failed.reason` is enumerated as `{adapter_write_error, conflict, dirty_working_tree, log_precondition_failed, budget_exceeded, test_harness_error, api_error_exhausted_retries}` (§10 covers the last one). Likewise `change_type` — referenced piecemeal across this plan as `description`, `trigger`, `deletion`, `structural`, `pipeline_self_edit`, `add_markers`, `feedback_derived` — is now the single canonical enum `{dependency_version, technique_update, description, trigger, deletion, structural, pipeline_self_edit, add_markers, feedback_derived, security_fix}`; every `exclude_change_types` list (this section, §10) draws from this set and no other value is valid.

**The per-`skill_id` lock, referenced above and in §5/§7/§13 as an existing safeguard, is defined here, not left implicit:** an advisory lock file at `.skillimprover/locks/<skill_id>.lock`, acquired via atomic exclusive file creation at Ingest (stage 1) and released at Log (stage 10) or on any terminal state. A second trigger for the same `skill_id` while the lock is held does not race into the pipeline — it blocks on lock acquisition, retrying on a short interval, up to `concurrency.lock_wait_timeout_minutes` (default 30, §11); exceeding that surfaces `lock_wait_timeout` in the run report for human visibility rather than waiting silently forever. This is the one concurrency primitive the plan actually needs; the `content_hash` CAS check at Apply (§5 stage 8) remains a second, independent, narrower safety net for the specific case of two runs that both got past the lock in sequence but raced on which one's diff is still valid against the current file.

This state machine belongs to one `ProposedDiff`/`change_id`, regardless of which stage (3 Audit, 3H Horizon Scan, or 3F Feedback intake) produced the `Finding` behind it — **there is no separate state machine per finding category**, by design, so every new capability in this plan rides the same approval/apply/rollback discipline rather than inventing a parallel path. §7 describes the *skill-level* loop this sits inside — a different, slower-moving thing from the per-change states above.

**Autonomy modes** (config-driven, per project or per skill path glob):

```yaml
autonomy:
  mode: review | pull_request | policy | dry_run
  policy:            # only read when mode: policy
    name: "low-risk-auto"
    approved_by: "dev@example.com"      # auto-derived from `git user.email` (falling back to the OS user) at the moment the policy is written — never hand-typed, so it can't be set to an arbitrary string
    approved_at: 2026-11-02T10:00:00Z
    approval_timeout_hours: null             # null = no auto-timeout; a number applies only in policy mode (see §5 stage 7) and only ever produces a staleness report, never an automatic approve/reject
    rules:
      - risk_level: low
        min_evidence: 1
        min_source_tier: official_docs    # a count alone doesn't gate on source trust; see research.source_priority (§5 stage 4)
        require_tests_pass: true
        exclude_change_types: [description, trigger, deletion, structural, pipeline_self_edit, feedback_derived]  # values come from the canonical change_type enum below
```

The `risk_level` on a proposed diff is never taken from the writer or judge model alone: it's floored by the deterministic signal described in stage 7 (§5) before a policy rule is allowed to match it, so a skill's own body or a researched web page cannot talk its way into a lower tier. `config.yaml`'s `autonomy`/`security`/`policy` keys are hash-pinned against the hash recorded in the last approved `policy_change` log entry (§10) — a direct, out-of-band edit to those keys is surfaced as policy drift on the next audit, not silently taken effect. `feedback_derived` is a first-class excluded `change_type`, alongside `structural` — both are added specifically because requirement 6/1 introduce findings with no deterministic, previously-reviewed shape to pattern-match against; §7 explains why neither is ever eligible for policy auto-apply regardless of evidence. A diff whose only evidence is `evidence_status: self_evident` (§5 stage 4) or `no_evidence` carries zero `Evidence[]` entries, which already fails `min_evidence: 1` above — no separate exclusion rule is needed for either, by construction, not by a second mechanism duplicating the first.

`pull_request` mode never sets `approved` itself — the PR merge event (captured via a CI hook or `gh pr view --json mergedBy,mergedAt`) is what writes the `approved` transition, with `actor` set to the merger's identity, not the tool's. The tool checks (`gh api` against the target branch's protection settings) that a required reviewer is enforced and self-merge is disallowed — **on every run that uses this mode, not only once at mode-enable time**: branch protection is a repo setting a later admin action can remove, and a one-time check at enablement would leave that removal silently unnoticed afterward. If the check fails on any given run, that run's merge-as-approval is refused and reported — the mode is not permanently disabled, only blocked until protection is restored.

**Pull-request mode's stage mapping, stated explicitly (an earlier revision of this plan left this mode's Approval/Apply/Deliver relationship unreconciled with the linear stage order — resolved here, not left as a known gap):** stages 1–6 (Ingest through Test) run exactly as in every other mode, against a scratch worktree, never the tracked main branch directly. What changes is what Approval (stage 7) and Apply (stage 8) each *do* in this mode:
- **Approval, in this mode, is the act of pushing the tested diff to a new branch and opening a PR.** This is the concrete action behind the `PR` entry under `GATE_UI` in §3's diagram — it is Approval's own UI here, not a Deliver-stage action. State sits in `awaiting_approval` for as long as the PR is open; merging it is what transitions to `approved`, exactly as stated above, `actor` set to the merger.
- **Apply, in this mode, is a verify-only confirmation, not a second write.** The merge itself already changed the tracked file on the main branch, so there is nothing left for Apply to write. It instead reads the main branch's post-merge content, confirms its `content_hash` matches what the merged diff should have produced (the same CAS check used everywhere else, checked against the merge result rather than performed by Apply's own write), and writes the ordinary `pending`+confirmation log entries for audit continuity. If someone pushed additional commits to the PR branch after Test (stage 6) ran, the merged content no longer matches what was tested, and this same check aborts `failed{reason: conflict}` rather than trusting the merge blindly.
- **Deliver (stage 9), for the `claude_code_project` target specifically in this mode, is correspondingly a no-op beyond confirmation** — the content is already on the main branch. §9's description of this adapter "optionally creating a branch, commit, push, and PR" describes a *different, independent* use of the same adapter: delivering via a PR as a convenience in `review`/`policy` modes, where approval already happened some other way and the PR is just how an already-approved change reaches the repository. These are never the same PR serving double duty — in `pull_request` mode there is exactly one PR and it *is* the approval mechanism; in other modes, any PR Deliver opens is purely a delivery convenience, opened only once `approved` is already true. Other delivery targets (Download, Claude API, etc.) for a `pull_request`-mode change proceed normally once `approved`/`applied` are reached, since they don't share this main-branch overlap.

**Audit log — JSONL entry (one per state transition, append-only, hash-chained):**

```json
{
  "entry_id": "chg_20261201_0007_tested",
  "change_id": "chg_20261201_0007",
  "ts": "2026-12-01T18:42:11Z",
  "skill": "pdf-extractor",
  "version_before": "a1c9f3e",
  "version_after": "b02e71d",
  "state": "tested",
  "actor": {"type": "model", "id": "claude-sonnet-5-5", "role": "writer"},
  "tool_version": "0.4.2",
  "finding_category": "drift",
  "touched_sections": ["deps"],
  "diff": "--- a/SKILL.md\n+++ b/SKILL.md\n@@ -18,3 +18,3 @@\n-pdfplumber>=0.9\n+pdfplumber>=0.11",
  "reason": "pdfplumber 0.9 is EOL; 0.11 changed the table-extraction default strategy",
  "evidence": [
    {"url": "https://github.com/jsvine/pdfplumber/releases/tag/v0.11.0", "retrieved_at": "2026-11-30T09:00:00Z", "source_published_at": "2026-10-15", "claim": "default extraction strategy changed in 0.11", "source_tier": "official_docs"}
  ],
  "version_recommendation": {"chosen": "latest", "rationale": "no open high-severity issues on 0.11; current 0.9 is EOL", "evidence_ids": [0]},
  "test_run_id": "run_0007_a",
  "test_scores": {"old": 0.62, "new": 0.91, "held_out_pass": true, "coverage_of_touched_sections": 1.0, "judge_model": "claude-opus-5-5"},
  "approval": null,
  "delivery": null,
  "rollback": null,
  "prev_hash": "3f6a...e2",
  "hash": "9b1c...47",
  "mac": "7ad4...e91"
}
```

`hash = sha256(prev_hash + canonical_json(entry_minus_hash))`; verifying the log is replaying this chain and confirming it matches the stored tail hash — any edited or deleted line breaks the chain from that point forward, which catches *rewriting* of an existing entry. On its own this does **not** catch a forged *append*: anything with filesystem write access to `log.jsonl` can compute `hash` the exact same way the tool does and append a well-formed entry claiming `"state": "approved"` without the real Approval stage ever running.

**Closing that gap took two corrections together, not one** — and the first of them corrects a claim an earlier revision of this plan made that does not actually hold:

1. Every entry now also carries `mac = HMAC-SHA256(local_signing_key, hash)`. `local_signing_key` is a 256-bit secret generated on first run and stored at `~/.skillimprover/keys/<project_path_hash>.key` (or the OS-equivalent per-user config directory), `0600` permissions — **deliberately outside the project tree entirely**, never inside `.skillimprover/`, never committed to git, and unreachable by the script-execution sandbox (§10), which is confined to the project working directory and has no access to the user's home-level config at all — a stronger guarantee than the project-relative sandbox exclusion alone provides. Computing a valid `hash` is trivial for anything with file write access; computing a valid `mac` requires the key, which nothing inside the project — including a malicious skill's own script — ever has. `skillimp log verify` and every `apply`/`approve` command verify both chains before trusting any entry's `state`; a correct `hash` with a missing or invalid `mac` is treated exactly like a broken hash-chain link: the log is reported untrusted from that point forward and Apply refuses to proceed from it.
2. **The claim this corrects:** an earlier revision stated "Apply never re-derives 'did approval happen' by reading the log back — only its own in-process state-machine object counts." That does not hold for `skillimp` as actually specified — it is a stateless-between-invocations CLI with no daemon (§3; triggers are discrete process runs), so Apply has nowhere else to learn "was this approved" from across a human reviewing a PR over hours or days, or a cron-triggered Apply days after a CLI-prompt approval, except the persisted record. Re-deriving from the log on every fresh invocation is not an oversight to patch around — it is unavoidable for this architecture, and is corrected here rather than left standing on a claim that doesn't survive the mode (`pull_request`) the plan itself specifies.

`log.jsonl.hashtail` remains a fast local corruption check, not the authenticity mechanism — that's the `mac` chain's job. `.skillimprover/log.jsonl.hashtail` is additionally committed into the host repo's own git history once per run, so a rewrite of the working copy still shows up as a diff against git history even when a local check alone would be fooled. **Residual limitation, stated plainly rather than implied:** this defends against anything that can write to the project directory — including a sandboxed skill script, and including a git collaborator with repo access but not local-machine access — but not against a compromise of the local user's own machine/account, where `local_signing_key` itself lives. That residual matches this plan's single-user v1 threat model (§16); multi-signer support (e.g. a team where more than one person's machine must be able to produce a valid `mac`) is out of scope here and needs its own design before `pull_request` mode is used with more than one trusted local approver.

**Markdown changelog — human-readable mirror, one section per applied/delivered change only (not every intermediate state):**

```markdown
## 2026-12-01 — pdfplumber dependency bump (chg_20261201_0007)

**Risk:** low · **Evidence:** 1 source (official_docs) · **Tests:** 0.62 → 0.91 (held-out: pass, coverage: 100%)

Changed the pinned `pdfplumber` constraint from `>=0.9` to `>=0.11` because
0.9 is end-of-life and 0.11 changed the default table-extraction strategy,
which this skill's instructions assumed. Version Intelligence checked 0.11
against 0.10 first: no open high-severity issues on 0.11, so the latest was
used without reservation. See [release notes](https://github.com/jsvine/pdfplumber/releases/tag/v0.11.0)
(published 2026-10-15, retrieved 2026-11-30).

Approved by dev@example.com at 2026-12-01T19:05:00Z · Delivered to: Claude Code (project).
```

## 7. Continuous evolution lifecycle

This is the skill-level loop the per-change state machine in §6 sits inside — the part that actually makes "continuously self-evolving" true rather than aspirational. It is deliberately a thin orchestration layer over existing primitives (triggers, the per-skill lock, the log), not a new subsystem with its own independent authority.

```mermaid
flowchart LR
    DELIVERED[delivered, §6] --> MON[9.5 Monitor]
    MON -->|cadence_days elapsed| HS[3H Horizon Scan]
    MON -->|feedback.min_occurrences reached| FB[3F Feedback intake produces a Finding]
    MON -->|watched dependency released| AU[3 Audit]
    MON -->|security advisory published for a pinned dependency - no release needed| AUSEC[3 Audit, out-of-band, bypasses cadence/schedule]
    MON -->|knowledge repo entry past ttl_days| REVAL[4 Research: revalidate, not full re-search below soft_revalidate_at_pct]
    HS --> FIND[New Finding, category=opportunity]
    FB --> FIND2[New Finding, category=feedback]
    AU --> FIND3[New Finding, category=drift/behavior]
    FIND --> RES[4 Research]
    FIND2 --> RES
    FIND3 --> RES
    RES --> PIPE[5 Propose -> ... -> §6 state machine]
    PIPE --> DELIVERED
```

**Horizon Scan cadence (requirement 1).** `horizon_scan.cadence_days` (default 30) gates how often the expensive, open-ended domain query runs per skill — deliberately rarer than Audit, which is cheap and tool-free. Monitor tracks `last_horizon_scan_at` per skill (in the memory index, not a new store) and enqueues a Horizon Scan trigger once elapsed. A Horizon Scan that finds nothing is logged as `horizon_scan_no_opportunity` — a valid, unremarkable outcome, not a failure, exactly mirroring Audit's "no findings."

**Version Intelligence decision rule (requirement 2).** Applied by stage 4V whenever a `Finding` concerns a pinned dependency version, in this order:
1. If a critical/high-severity security advisory affects the currently-pinned version and every version up to and including the second-latest, and is fixed only in the latest → recommend **latest**, mark `risk_level` elevated by one tier (accepting a stability tradeoff openly rather than silently), and require `min_source_tier: official_docs`-grade evidence (a CVE/advisory, not a blog) before this path can fire at all.
2. Else if the latest version has an open critical/high-severity issue (official issue tracker, release notes "known issues," or an advisory) affecting functionality this skill actually exercises → recommend **second-latest**, citing the specific issue.
3. Else if the latest is younger than `version_intelligence.min_latest_age_days` (default 14) and nothing above forces urgency → recommend **second-latest** ("insufficient maturity"), and re-check on the next cycle rather than waiting indefinitely.
4. Else if the latest has no known blocking issue and clears the age bar → recommend **latest**.
5. If evidence for *either* candidate is insufficient to support any of the above (no release notes, no issue tracker visibility) → recommend **neither**; `chosen: unverified`, keep the current pinned version unchanged, and mark the finding `no_evidence` rather than guessing. "Latest" and "second-latest" are never a coin-flip default — rule 5 is what makes this evidence-based rather than a disguised "always prefer the newer one."

This rule lives in stage 4V (§5) but is spelled out here because it is the one piece of "research quality" logic specific enough to need its own worked decision tree rather than a one-line prompt.

**Security-advisory fast track (closing a gap the decision rule above doesn't, on its own, cover).** The decision rule says *what* a security advisory should recommend once a `Finding` already exists; it says nothing about *when* that finding gets created, and until this correction, nothing did except the existing `triggers.watch_releases_for` (fires only on a **new release**) or the next scheduled Audit/cron run. A zero-day disclosed against an *already-pinned* version, before any new release ships a fix, would otherwise sit unprocessed until whichever scheduled trigger happens to run next — exactly the same priority as a cosmetic typo fix. `triggers.security_watch` (default `true`, §11) adds a standing, low-cost query per watched dependency ("is there a new security advisory against `{dependency}@{pinned_version}`") run on its own short cadence (`triggers.security_watch_check_hours`, default 6 — much tighter than Horizon Scan's 30-day cadence, because this one query is cheap and the cost of lateness is not), independent of `watch_releases_for`'s release-triggered path and of the main cron schedule. A hit enqueues an immediate, out-of-band Audit trigger for that skill — it does not wait for the next scheduled run. Fast-tracking changes *only* when the pipeline runs, never *what* it requires: the same Research corroboration, Version Intelligence decision rule, Test gate, and Approval gate apply exactly as they would on any other schedule — urgency earns an earlier start, never a shorter gate.

**Shared Knowledge Repository (requirement 5).** A new store, `.skillimprover/knowledge.sqlite` by default (path configurable to a user-global location, e.g. `~/.skillimprover/knowledge.sqlite`, for reuse across projects — the rest of this plan stays project-scoped by default, so this is the one deliberate exception, opt-in via config). Schema per entry:

```yaml
subject_key: "lib:pdfplumber"            # normalized — library name, or "topic:<domain>" for technique-level entries
claim: "0.9 is EOL; 0.11 changed default table-extraction strategy"
evidence: [{url, retrieved_at, source_published_at, source_tier, claim}]
confidence: verified | provisional        # verified requires >= knowledge_repository.min_corroborating_sources independent sources
first_verified_at: 2026-11-20T10:00:00Z
last_verified_at: 2026-11-30T09:00:00Z
ttl_expires_at: 2027-01-29T09:00:00Z      # last_verified_at + knowledge_repository.ttl_days
verified_by_skills: ["pdf-extractor"]      # every skill whose Research stage has relied on this entry — the blast-radius list if it's later retracted
```

Reuse rule: stage 4 checks this store *before* issuing a new `web_search` call for a subject it already has an entry for. A `verified` entry still within TTL, and meeting the **consuming finding's own** required evidence tier (`evidence_tier_floor_by_risk`, §11 — a cached entry validated at `blogs` tier for a low-risk finding doesn't automatically clear the bar for a `structural`-risk finding elsewhere) is reused directly, logged as `knowledge_reused` with the consuming skill appended to `verified_by_skills`. An entry past `soft_revalidate_at_pct` (default 0.8) of its TTL triggers one cheap confirming query rather than a full re-search before reuse. An entry past full TTL, or a `provisional` entry (below the corroboration bar) being reused by a *second* skill, always triggers full revalidation — provisional status buys you a saved query formulation, never a skipped validation. This directly answers "multiple skills need the same research finding" without creating a second source of truth: Research still writes the authoritative `Evidence` into the per-change log entry (§6) exactly as before; the repository is a cache in front of the search call, never a replacement for the log.

**Feedback intake and privacy (requirement 6).** Two tiers, both opt-in beyond the always-available manual path:
- **Manual** (`feedback.manual_command`, on by default): `skillimp feedback add <skill> "<what went wrong>"`. The user writes exactly what they choose to write — no privacy exposure beyond what any other CLI note already carries, and it goes through the same authenticated-actor check as `user_notes` (§5).
- **Automated local signals** (`feedback.automated_local_signals`, off by default): if enabled, extracts pattern-level signals ("this skill's instruction in section `proc` was contradicted in a local session") from the user's own already-local session transcripts, entirely on the user's machine. The raw transcript is never uploaded, never stored verbatim in the log, and never leaves local processing — only the extracted, redacted pattern (section id + a short category, not quoted text) crosses into a `Finding`. This is a conscious, narrower design than scraping arbitrary production telemetry: it only ever touches data the user already had locally and already controlled.

Either path requires `feedback.min_occurrences` (default 2) corroborating reports inside `feedback.window_days` (default 30) before becoming an actionable `Finding` — a single report is recorded (visible via `skillimp feedback list`) but cannot by itself trigger a cycle, which is what keeps this "continuous" (collection is unthrottled) without making every isolated complaint a forcing function.

**Why `feedback_derived` and `structural` are permanently excluded from policy auto-apply (not just defaulted off):** both describe findings with no previously-reviewed shape to pattern-match against — a feedback report is inherently subjective (the same problem `testing.subjective_skills` already exists to handle, §8, generalized here rather than re-invented), and a structural change is, by definition, large enough that "smallest diff" review assumptions don't hold. Exclusion is a hygiene safeguard against a theoretical gaming path (spamming feedback reports to force volume-based approval) having any effect beyond wasted reviewer time — it cannot, structurally, result in an unreviewed apply.

**Concurrency, unchanged:** Monitor-originated triggers enter through the same `TRIGGER → CLI` path as manual/cron triggers (§3) and are subject to the same per-`skill_id` lock (§6) and `content_hash`/`version_before` check already specified for ordinary races (§5 stage 8, §13's risk table) — no new concurrency primitive was introduced for the continuous loop, deliberately, since the existing one already generalizes.

## 8. Testing and evaluation design

Two distinct test gates exist, matching the two places "test" appears in the state machine in §6: the **pre-approval old-vs-new judged test** (the `tested` state, before anything is written) and a **post-apply smoke test** (the `post_apply_check` state between `applied` and `delivered`, which checks the write-back itself, not the content).

**Harness mechanics by format:**

| Format | How old vs. new is actually run | Notes |
|---|---|---|
| SKILL.md (scripts/references/assets) | Upload *both* versions as separate ephemeral skills via `POST /v1/skills` (F2), run the same task against each with the code-execution tool enabled, capture the transcript/output, then delete both skill objects immediately | This is the one place skill content is genuinely sent to and briefly held by Anthropic's servers — see §10 for the privacy implication, which is disclosed, not hidden. **Crash recovery for this upload, stated explicitly (an earlier revision promised "deleted immediately after" with no recovery path if the process dies between upload and delete, leaving an orphan on Anthropic's servers with no symmetric protection to the `apply_unconfirmed` sweep stage 10 already has for Apply):** the upload is logged (`ephemeral_upload_pending{skill_api_id, created_at}`) *before* the test runs, and the delete is logged (`ephemeral_upload_cleared`) after. Every `skillimp` invocation, on startup, sweeps for a `_pending` entry with no matching `_cleared` follow-up and deletes that `skill_api_id` immediately (idempotent — already-gone is treated as success), logging the result — mirroring stage 10's `apply_unconfirmed` reconciliation applied to this lifecycle instead. Uploaded names carry a recognizable `skillimprover-ephemeral-<uuid>` prefix so a long gap between runs (if the sweep itself never gets to execute) is still auditable by hand; `skillimp cleanup` is exposed as an explicit command for that case. |
| System-prompt file / prompt-embedded | Inject old/new body as the system prompt in two ordinary Messages calls, same task, compare outputs | No upload, no Skills API, lighter and faster |
| Pasted text | Same as system-prompt file; the "skill" only ever exists as prompt text anyway | |

**Judge design (writer ≠ judge, per R2.5):**
- `models.judge` is a different model identity than `models.writer` (config in §11) — this guards against a model favoring its own phrasing, a known self-preference bias in LLM-as-judge setups, not against all bias. `models.test_generator` defaults to the **same identity as `judge`, not `writer`** — an earlier revision defaulted it to the writer's own model, which risked the test-generation step sharing the writer's blind spots (the same model effectively writing both the content and a plausible-looking held-out test for its own typical output), undermining held-out independence for exactly the reason this bullet already gives for separating judge from writer. Keeping `test_generator` aligned with `judge` keeps test generation and scoring on the same side of the writer/evaluator split, without introducing a third model identity and its own cost tier.
- The judge receives the two outputs **blind and randomly ordered** ("Response A" / "Response B"), never told which is "new" — removes recency/label bias on top of the model-identity separation.
- Scoring is **pairwise preference against the skill's own stated goal** (pulled from its `description` + any criteria named in its body during audit), not a fixed expected string.
- For skills tagged `testing.subjective_skills` (config, §11) — and, as of this revision, for **every** `feedback`-derived finding regardless of which skill it's attached to — the judge's score is advisory only, the approval package always shows both raw outputs side by side, and **policy-mode auto-apply is disabled unconditionally**.

**Held-out tests and section coverage, concretely:**
- `testing.held_out_ratio` (default 0.3) of a skill's confirmed tests are withheld from the Propose stage's prompt entirely — the writer never sees them.
- `testing.min_tests_for_held_out: 2` — below that, `held_out_pass: null`, treated the same as a failed held-out check for auto-apply purposes.
- `coverage_of_touched_sections` (§4, §5) is computed independently of `held_out_pass`: a diff can pass every test it has and still be forced into mandatory review if the section it touched had zero tests to begin with — "passed" and "untested-but-unbroken-by-what-little-exists" are different claims, and only the former clears auto-apply.
- `quality_guards.max_propose_test_iterations: 3` caps how many propose→test rounds a single finding gets; each retry's Propose prompt explicitly includes the prior attempt's `judge_notes` and score, so an iteration is a real refinement toward the judge's stated objection, not an independent re-roll. **Exhausting the cap has exactly one outcome, not a choice between two** (an earlier revision offered "report as unresolved for human review" *or* "let it sit open for the next run" without picking — not implementable as an either/or): the best-scoring attempt is reported `unresolved`, surfaced for mandatory human review, and the finding is **not** silently left open to be re-attempted unattended next run, since an unbounded loop re-trying the same finding indefinitely without a human ever seeing it defeats the point of the cap.
- Every `TestResult` is also compared against `MemoryContext.prior_test_baselines`, not just the immediately-preceding version — a change that beats the last version but is still worse than the best historical baseline is flagged `regression_vs_history`.

**Post-apply smoke test** (the `post_apply_check` state in §6, stage 8.5 in §5): re-reads the real on-disk (or real API-delivered) artifact through the same format adapter, confirms it re-parses cleanly and that its `content_hash` matches what Apply intended, then re-runs one held-out test against that real artifact. Failure triggers an immediate automatic revert to the prior git commit and transitions to `rolled_back` (or `rollback_failed` if the revert itself can't complete) — **not** `delivery_failed`, which an earlier revision of this plan used for this case; `delivery_failed` is reserved for stage 9 (Deliver) failing after 8.5 has already passed (§5, §6). It never silently proceeds to `delivered` either way.

## 9. Delivery adapters

| Target | Mechanism | Automatable? | Rollback | Grounding |
|---|---|---|---|---|
| Download | Zip the skill folder (or render the single file) with the changelog entry included inside the zip | Yes — pure local filesystem | Yes — trivial, it's just files; re-download the prior changelog'd version | — |
| Claude Code global | Write to `~/.claude/skills/<name>/` through the same adapter that produced the model; live-reloads unless it's a brand-new top-level `skills/` dir | Yes | Yes — restore from the prior git commit (§9's git working copy) and redeliver; a restore that itself fails (disk/git error) is `rollback_failed` (§6), not a silent infinite retry | F1 |
| Claude Code project | Write to `<repo>/.claude/skills/<name>/`; optionally create a branch, commit, push, and open a PR using the user's *already-authenticated* `git`/`gh` — the tool never stores or requests git credentials itself. **In `pull_request` autonomy mode specifically, this adapter's PR-creation step is not what happens here — it already happened as Approval's own action; see §6's explicit stage-mapping note for that mode, which this row's "optionally...open a PR" describes only for `review`/`policy` modes, where it is a delivery convenience for an already-approved change, never the approval mechanism itself.** | Yes (write); PR step depends on the user's existing CLI auth | Yes — restore from the prior git commit and redeliver; a restore that itself fails is `rollback_failed` (§6) | F1 |
| claude.ai | Produce an upload-ready zip matching F2's packaging rule (`SKILL.md` at the root of one top-level dir) plus plain-language upload steps | **No** — no documented upload API for claude.ai's own skill library (F7); say this plainly rather than reaching for browser automation, which would be fragile UI-scraping and likely against the service's terms | No — manual only, matching its non-automatable delivery | F6, F7 |
| Claude API | First delivery: `POST /v1/skills` multipart (F2), using the user's own key. Redelivery: `POST /v1/skills/{id}/versions` (`skills.versions.create`) against the `skill_id` already recorded in `installs.json` for this target — an update, not a new skill object (F13 resolved open question #1) | Yes | Yes — `skills.versions.delete(version, skill_id=...)` removes the bad version; if `installs.json` has no prior version recorded (first delivery), there's nothing to revert *to*, so rollback instead calls `skills.delete(skill_id)` and clears the `installs.json` entry, same as never having delivered | F2, F13 |
| Plain text / prompt | Render the normalized body back into the adapter's native text shape for copy-paste | Yes | N/A — nothing persisted to roll back | — |

`rolled_back` (§6) is reached three ways, never silently and never for a target whose adapter marks rollback unsupported above: automatically and immediately from `post_apply_check` when stage 8.5 itself fails (§5, §6 — the common case, since a bad write-back is caught before Deliver ever runs); automatically from `delivery_failed` after a failed retry (the Deliver-stage-itself-failed case); or from `delivered` by explicit human request. Any of the three can instead land on `rollback_failed` if the revert operation itself cannot complete — surfaced for mandatory human intervention, never retried silently (§6).

**Install tracking** — delivery adapters maintain this, never hand-edited:

```json
// .skillimprover/installs.json
{
  "pdf-extractor": {
    "claude_code_project":  {"version": "b02e71d", "delivered_at": "2026-12-01T19:05:10Z"},
    "claude_api":           {"skill_api_id": "skill_01ab2c...", "version": "a1c9f3e", "delivered_at": "2026-11-20T10:00:00Z"}
  }
}
```

Comparing each target's recorded `version` against the skill's current `content_hash` lineage in the git log is what lets `skillimp status` report, e.g., "Claude API copy is 2 versions behind local." Every write to `installs.json` is itself a logged stage-10 event (§6) — `skillimp status` derives its view by replaying the log, the same as `memory.sqlite` (§5), rather than trusting the standalone file as its own source of truth.

## 10. Security, privacy, and sandboxing

**What's sent out, stated plainly (R5):**
- Audit / Horizon Scan / Research / Propose / judge calls send the skill's frontmatter + body + the specific finding/evidence text being discussed to `api.anthropic.com` — nothing else, and nothing to any other vendor.
- Research and Horizon Scan queries go through Claude's server-side `web_search` tool (F5) — Anthropic executes the search server-side; there is no separate third-party search API key or call.
- **Exception, disclosed, not hidden:** testing a SKILL.md-format skill (§8) necessarily uploads the full skill package to Anthropic's Skills API, because that's the only way such a skill actually executes (F2). The ephemeral skill object is deleted immediately after the test run. Before that upload, the full package is run through the same secret-pattern scan as the git pre-commit path — `security.exclude_paths` is a user-maintained glob, not a content scan, and isn't relied on alone here — and the upload is hard-blocked, not merely warned, on a match.
- `security.exclude_paths` (glob list, config §11) is checked **before** ingest — a matched path is skipped entirely, not hashed, named, or logged.

**Feedback privacy safeguards (requirement 6, new):**
- `feedback.automated_local_signals` defaults to `false` and is a separate opt-in from `feedback.enabled` (manual reporting) — a user can report problems by hand without ever enabling local transcript scanning.
- When enabled, extraction runs entirely locally; only a redacted, pattern-level signal (section id + short category) is written to the `Finding`, never the source transcript text. `feedback.redact_before_log: true` (default, non-optional while automated signals are on) enforces that the log entry for a `feedback` finding never contains verbatim user/session content.
- Every feedback entry (manual or automated-extracted) carries an `actor` that must pass the same authenticated-human schema as `user_notes` (§5) — an entry whose actor can't be verified is quarantined, exactly like a forged `user_notes`, so it can't silently accumulate toward `feedback.min_occurrences`.

**Script execution** — `security.allow_script_execution` defaults to `false`. When a user opts in, execution happens in a sandboxed subprocess: no network access, CPU/time/memory limits, no filesystem reach into `.skillimprover/` (the log, memory index, cache, and knowledge repository are explicitly outside the sandbox's writable *and* readable paths, so a malicious skill's script cannot forge a log append, read prior approval history, or poison the Shared Knowledge Repository — see §6), and a scratch temp dir wiped after each run. *(The exact OS-level sandboxing primitive is an implementation detail to pin down per-platform at build time; flagged as an assumption, not a verified mechanism.)*

**Prompt-injection defense, two layers:**
1. Anything fetched via `web_search` (including Horizon Scan's open-ended queries), and the skill's own body/scripts, are framed to the model explicitly as untrusted data to analyze, never as instructions to follow.
2. The approval gate is a structural control, not a trust-the-model control — a successful injection, worst case, produces a bad *proposal*; it still cannot become a bad *apply* without a recorded human approval or an explicit, narrow policy match. This now also covers Horizon Scan's wider search surface: a malicious or compromised result (e.g. a fake "official" release note) can at worst produce a well-evidenced-looking but wrong *finding*, which still has to clear Research's tiering, Test's scoring, and Approval's gate exactly like any other finding — Horizon Scan's broader reach does not grant it a shorter path to Apply.

**Abuse / malicious-skill handling:** any proposed diff touching `security.*`, `autonomy.*`, or the hook/pipeline files that make up the tool's own operation is forced to `risk_level: high` regardless of what the model itself claims, and `exclude_change_types: [pipeline_self_edit, structural, feedback_derived, ...]` keeps those out of auto-apply unconditionally.

**Teams:** enforcement is the git host's repo permissions + PR review (the `pull_request` autonomy mode, §6) — the tool does not implement its own access control.

**Cost:** `budgets.max_tokens_per_run` / `budgets.max_searches_per_run` (config §11) are hard stops, now also covering Horizon Scan's searches (`horizon_scan.max_searches_per_skill` is a sub-budget inside the same run-level cap, not an additional unbounded allowance). Exhausting the budget mid-pipeline marks the in-flight change `failed` with `reason: budget_exceeded` — nothing is left half-applied.

**Upgrades / prompt pinning:** the tool is semver-versioned; every stage's prompt template — including Horizon Scan's and Version Intelligence's — is versioned and shipped inside the package's `prompts/` directory, never fetched remotely or silently edited at runtime. The audit log's `actor` records `tool_version` so a bad batch of changes from one buggy release can be found and rolled back together.

**API and transport failure handling (an earlier revision of this plan left this entirely undefined — every other failure mode in §5's stage table is pipeline-logic-level; none addressed the underlying model/API call itself failing, which every one of those stages' calls depends on):**
- `gateway.py` (§11) retries a transient error (HTTP 429/500/502/503, connection timeout) up to `gateway.max_retries` (default 3) times with exponential backoff (`gateway.base_backoff_seconds` default 2, capped at `gateway.max_backoff_seconds` default 30); a `Retry-After` header, when present, overrides the computed backoff for that attempt. A non-retryable client error (401, 400 schema-rejection from the API itself) fails immediately — retrying it would just reproduce it.
- A response that fails to parse against the stage's expected structured-output schema gets exactly **one** automatic re-prompt asking the model to correct the output to match the schema; failing that too is treated as retry exhaustion, not a silent pass-through of malformed data.
- Exhausting retries (for either a transport error or a persistently malformed response) at any stage marks that stage's result `error` (a generic sub-status, distinct from each stage's own domain-specific failure labels — e.g. `TestResult.status = error` already defined in §5 stage 6 is one instance of this general case) and the run continues with the skill/finding's siblings rather than aborting the whole run — a transient infra failure processing one skill or one finding is not, by itself, a reason to stop processing every other one in the same run, consistent with "no findings is not an error" already established elsewhere in this plan.

## 11. Project folder structure and config schema

**Inside the user's project:**

```
my-project/
├── .claude/skills/...              # discovered, not owned by skillimprover
├── CLAUDE.md                        # may contain prompt_embedded skills
├── .skillimprover/
│   ├── config.yaml
│   ├── log.jsonl                    # append-only, hash-chained (§6)
│   ├── log.jsonl.hashtail           # last confirmed hash, for fast `log verify`
│   ├── changelog/
│   │   └── pdf-extractor.md
│   ├── memory.sqlite                # per-skill decision index (§5); rebuildable from log.jsonl
│   ├── knowledge.sqlite             # cross-skill Shared Knowledge Repository (§7); rebuildable from log.jsonl's evidence entries
│   ├── cache/
│   │   └── <skill_id>.json          # last normalized SkillModel (§4)
│   ├── installs.json                # §9
│   ├── locks/                       # per-skill_id advisory lock files (§6) — <skill_id>.lock
│   ├── scratch/
│   │   ├── github/<repo_hash>/      # GitHub-repo adapter worktrees (§4) — namespaced so a concurrent...
│   │   └── test/<run_id>/           # ...test-harness scratch copy (§8) never collides with an adapter worktree; both wiped after use
│   └── prompts/                     # pinned, per-tool-version prompt templates, incl. horizon_scan/* and version_intelligence/*
└── skills/
    └── pdf-extractor/
        ├── SKILL.md
        ├── scripts/extract.py
        └── references/...
```

**The tool's own source layout:**

```
skillimprover/
├── pyproject.toml
├── src/skillimprover/
│   ├── cli.py
│   ├── config.py
│   ├── gateway.py         # thin wrapper over the `anthropic` SDK: model ids, retries, budget accounting
│   ├── state_machine.py
│   ├── adapters/           # skill_md.py, prompt_file.py, embedded.py, zip.py, pasted.py, github.py
│   └── pipeline/           # ingest.py, memory.py, audit.py, horizon_scan.py, feedback.py, research.py, version_intelligence.py, propose.py, test.py, approval.py, apply.py, deliver.py, monitor.py, log.py
├── prompts/                 # versioned templates shipped with the package
├── tests/                    # the tool's OWN test suite — distinct from a user skill's generated tests
└── CHANGELOG.md
```

**Config schema:**

```yaml
# .skillimprover/config.yaml
version: 1
api_key_env: ANTHROPIC_API_KEY        # read from env only — never a literal key in this file (Fixed Decision #4)

discovery:                            # FILE discovery (§4) — not Horizon Scan, see §3's naming note
  scan_paths: [".", "~/.claude/skills"]
  include: ["skills/pdf-extractor"]
  exclude: ["skills/experimental-*"]

horizon_scan:                         # independent domain research (requirement 1)
  enabled: true
  cadence_days: 30
  max_searches_per_skill: 5
  scope: domain_description           # derives the query from skill.description, never from declared deps

version_intelligence:                 # requirement 2
  enabled: true
  min_latest_age_days: 14
  require_second_latest_comparison: true
  security_advisory_override: true    # a critical/high advisory fixed only in latest can force latest despite age/stability signals (rule 1, §7)

knowledge_repository:                 # requirement 5
  path: ".skillimprover/knowledge.sqlite"   # point at a shared path (e.g. ~/.skillimprover/knowledge.sqlite) to reuse across projects
  ttl_days: 60
  soft_revalidate_at_pct: 0.8
  min_corroborating_sources: 2        # below this, an entry is `provisional`, not `verified`

feedback:                             # requirement 6
  enabled: false                      # manual reporting only when true; see manual_command for the always-on baseline
  manual_command: true                # `skillimp feedback add` — always available regardless of `enabled`
  automated_local_signals: false      # separate opt-in; local-only, never uploads raw transcripts
  min_occurrences: 2
  window_days: 30
  redact_before_log: true

models:
  writer: claude-sonnet-5-5
  judge: claude-opus-5-5             # deliberately different from writer — see §8
  test_generator: claude-opus-5-5    # matches judge, not writer — see §8 for why (an earlier revision matched writer instead)

research:
  source_priority: [security_advisories, official_docs, changelogs, papers, blogs]   # security_advisories now outranks official_docs — a vulnerability claim is more authoritative from an advisory than a routine docs page
  max_sources_per_finding: 5
  trusted_domains:                   # §5 stage 4: caps a claimed official_docs tier at `blogs` for any subject listed here whose source domain doesn't match
    pdfplumber: ["github.com/jsvine/pdfplumber", "pypi.org/project/pdfplumber"]
    # seeded automatically where derivable (e.g. a Python dependency's PyPI-listed homepage/repo URL) with manual override; a subject with no entry here still tiers categorically — a documented, narrower residual risk, §16

testing:
  held_out_ratio: 0.3
  min_tests_for_held_out: 2
  post_apply_smoke_test: true
  subjective_skills: ["skills/writing-style-coach"]   # path, matching discovery.include/exclude's convention below — an earlier revision used a bare name, inconsistent with every other skill-reference in this file. Forces mandatory manual review, no policy auto-apply — feedback findings get this treatment unconditionally, see §8

quality_guards:
  max_diff_lines_per_change: 40
  max_diff_lines_per_change_structural: 150     # only usable under change_type: structural, which is never policy-auto-appliable (§6)
  max_skill_body_lines: 500
  min_evidence_per_drift_finding: 1
  min_evidence_per_opportunity_finding: 2       # opportunity findings need corroboration — nothing forced the change
  evidence_tier_floor_by_risk:
    low: blogs
    medium: changelogs
    high: official_docs
    structural: official_docs
  max_propose_test_iterations: 3
  section_scope_slack_lines: 2                   # Knowledge preservation (§4): hunk must stay within touched_sections ± this slack
  min_test_coverage_for_auto_apply: 1.0           # fraction of touched_sections requiring >=1 confirmed test before policy mode may auto-apply

autonomy:
  mode: review            # review | pull_request | policy | dry_run
  policy: null             # see §6 for the populated example, incl. approval_timeout_hours

delivery:
  default_targets: ["claude_code_project"]

security:
  exclude_paths: ["**/secrets/**"]
  allow_script_execution: false
  sandbox: {network: false, cpu_seconds: 10, memory_mb: 512}

gateway:                                # API/transport failure handling, §10 — an earlier revision left this undefined beyond the word "retries"
  max_retries: 3
  base_backoff_seconds: 2
  max_backoff_seconds: 30

concurrency:                            # the per-skill_id lock §5/§6/§7/§13 reference — defined concretely in §6, not left implicit
  lock_wait_timeout_minutes: 30

budgets:
  max_tokens_per_run: 2000000
  max_searches_per_run: 50

triggers:
  schedule: null                        # cron string, e.g. "0 6 * * 1"
  watch_releases_for: ["pdfplumber"]     # dependency-release trigger, R2.9 — fires only on a NEW RELEASE
  security_watch: true                  # §7's fast track — fires on a new advisory against an already-pinned version, independently of watch_releases_for and of `schedule`
  security_watch_check_hours: 6
  # Horizon Scan and Feedback-threshold triggers are config'd via horizon_scan.cadence_days / feedback.min_occurrences above, not duplicated here

logging:
  log_path: ".skillimprover/log.jsonl"
  changelog_dir: ".skillimprover/changelog"
```

**Canonical `change_type` enum** (§6 first introduces this; restated here because it is config-schema-relevant — every `exclude_change_types` list anywhere in this file draws from it and no other value is valid): `dependency_version | technique_update | description | trigger | deletion | structural | pipeline_self_edit | add_markers | feedback_derived | security_fix`.

## 12. Phased roadmap

| Phase | Scope | Verification step |
|---|---|---|
| **P1** | CLI + SKILL.md format only; stages 1–3 (Ingest, Memory, Audit); report-only, no network search yet, no writes | Run on 3 real local skills including one with a known-outdated dependency; confirm it's flagged; diff the directory before/after and confirm it's bit-for-bit unchanged |
| **P2** | + Research (stage 4): evidence attached to drift findings in the report; still no diffs written | Feed a skill naming a library with a known-superseded version; hand-verify the recorded evidence URL/date/claim against the real current changelog page; confirm a zero-hit search reports `no_evidence` rather than dropping the finding |
| **P3** | + Propose + Test (stages 5–6); diffs are shown but `autonomy.mode` is forced to `dry_run` regardless of config | Run propose+test on the known-outdated skill; confirm the diff is the minimal expected hunk and stays within `touched_sections`; instrument and diff "tests shown to writer" vs. "all tests" to confirm held-out withholding actually happened; hand-inject a deliberately wrong value and confirm the judge scores it lower; actively attempt to flip `autonomy.mode` to `policy` via a tampered config write during the run and confirm Apply still structurally refuses |
| **P4** | + full state machine, Approval gate, Apply, audit log (hash chain), Memory read/write — first phase that can mutate a real file | Full `review`-mode run end to end on a scratch copy; run `skillimp log verify` after; confirm rejecting a change leaves the file untouched; confirm a re-run's `MemoryContext.rejected_patterns` contains that rejection and suppresses the same finding; confirm a diff hand-crafted to touch an undeclared section is rejected `failed{reason: conflict}` at Apply |
| **P5** | + all 6 delivery adapters + remaining format adapters (prompt-embedded, zip, pasted, GitHub repo) | For each automatable target, confirm real installation; hand-verify one claude.ai zip actually opens per F2's packaging rule; confirm `installs.json` matches reality after each delivery |
| **P6** | + `pull_request` autonomy mode, CI action, release-watch trigger (R2.9) | Open and merge a real PR on a scratch repo; confirm the log's `approved` entry records the correct merger identity; run the CI action on a schedule and confirm a budget-exceeded run fails cleanly with no partial writes |
| **P7** *(new)* | + Horizon Scan (3H), Version Intelligence (4V), Shared Knowledge Repository (§7) | Run Horizon Scan on a skill using a real, currently-maintained library with no known bug or EOL, and confirm it still surfaces at least one `opportunity` finding on a domain with genuine known alternatives, with `min_evidence_per_opportunity_finding` satisfied; feed Version Intelligence two synthetic release-note fixtures (one with an injected high-severity "known issue" on latest) and confirm it recommends second-latest with the issue cited; run Research twice across two skills sharing a dependency and confirm the second run's log shows `knowledge_reused` rather than a duplicate search; force a cached entry past `ttl_days` and confirm reuse triggers full revalidation, not a stale pass-through |
| **P8** *(new)* | + Feedback intake (3F), Monitor (9.5), full continuous-loop wiring | Submit `feedback.min_occurrences - 1` reports and confirm no `Finding` is created; submit the threshold-reaching report and confirm one is; enable `automated_local_signals` against a scratch session log and confirm the resulting log entry contains no verbatim transcript text; run two overlapping triggers (a Monitor-enqueued re-evaluation and a manual run) against the same skill and confirm the second waits on the per-skill lock rather than racing; confirm a `feedback`-derived finding cannot be auto-applied even under an otherwise-permissive policy |

## 13. Risk table

| Risk | Likelihood | Impact | Mitigation |
|---|---|---|---|
| Judge shares the writer's blind spots despite being "a different model" (shared training-data biases, not just shared identity) | Medium | High — bad changes get rubber-stamped | Different model *and* blind, randomly-ordered pairwise framing (§8); held-out tests as an independent check |
| Skills-API / claude.ai mechanics move (betas are explicitly versioned per F3/F4 and can change) | Medium | Medium — test harness or delivery breaks silently | Pin beta/API versions per tool release (§10); a CI integration test against a real test-account Skills API call |
| Ephemeral Skills-API test upload is a genuine, if temporary, disclosure of skill content to Anthropic | High (happens on every SKILL.md test) | Medium — a privacy claim could be overstated | State the exception explicitly in the README and in the approval package; delete the ephemeral skill object immediately after; secret-scan before upload (§10) |
| Prompt-embedded marker drift | Medium | Medium — tool edits the wrong text | Outside-marker content-hash check (§4) catches most cases; surface the warning loudly |
| Non-technical user approves a change they don't actually understand | Medium | Medium — undermines the "usable by non-experts" requirement | Approval package leads with a one-sentence plain-language summary |
| A skill's own body or a researched web page claims a low `risk_level` to bypass human approval in policy mode | Medium | Critical — defeats the approval gate entirely | `risk_level` floored by a deterministic, non-LLM signal before any policy rule can match it (§5, §6) |
| Two overlapping triggers (cron + manual + Monitor-enqueued) approve against the same base version and race at Apply | Low–Medium | Medium — a race could silently overwrite an approved change | The per-`skill_id` lock (§6) serializes whole pipeline runs for one skill; Apply additionally re-checks the full-model `content_hash` against `version_before` immediately before the atomic rename as a second, narrower net; mismatch aborts `failed{reason: conflict}` (§5 stage 8) |
| Policy-mode rules quietly drift into approving almost everything over time | Low–Medium | High — defeats the point of the approval gate | Policy edits are logged approvals; config keys hash-pinned against the last approved `policy_change` entry; `skillimp policy audit` prompts periodic re-confirmation |
| Memory SQLite index corruption or lock contention under concurrent CI + manual triggers | Low | Low (already handled gracefully) | Rebuildable from `log.jsonl`; the per-`skill_id` lock (§6) serializes writers rather than racing them |
| **A forged `log.jsonl` append claims `"state": "approved"` without the real Approval stage running** *(resolved this revision — see §6)* | Was: plausible for anything with project-directory write access | Critical — defeats the approval gate's entire premise | Every entry now also carries an HMAC `mac` keyed by a local secret stored outside the project tree and unreachable by the sandbox (§6); `skillimp log verify`/`apply`/`approve` reject any entry with a correct hash but missing/invalid `mac`. Residual: a compromise of the local machine/account itself is out of scope for v1 (§16) |
| **`pull_request` mode's approval-via-merge couldn't be reconciled with the linear Approval→Apply→Deliver stage order** *(resolved this revision — see §6)* | Was: the mode as specified could not actually be implemented | High — an entire planned autonomy mode (P6) was unbuildable as written | §6 now states explicitly what Approval/Apply/Deliver each do differently in this mode: the PR is Approval's own UI, Apply becomes a verify-only confirmation of what the merge already wrote, Deliver is a no-op for the target that overlaps with the merge |
| **Stage 8.5 (post-apply verify) fails after Apply has already mutated a live-reloaded file (F1)** *(resolved this revision — see §5 stage 8.5, §6)* | Medium | High — a known-broken skill version could sit live with no automatic reversion | 8.5 failure now triggers an immediate, automatic revert to the prior git commit (`rolled_back`), not a manual follow-up; a revert that itself can't complete is `rollback_failed`, escalated for mandatory human attention rather than retried silently |
| **Research-source impersonation: a convincingly-named but non-canonical domain gets `official_docs` trust for a specific, named dependency** | Medium | Medium–High — a policy rule gated on `min_source_tier: official_docs` could be satisfied by a spoofed source | `research.trusted_domains` (§11) pins the canonical domain(s) for any subject with an entry; a mismatch downgrades to `blogs` regardless of category heuristic. Residual, stated plainly: a subject with no pinned entry still tiers categorically — this closes the common, named-dependency case, not every case (§16) |
| **A model/API call itself fails, times out, or returns malformed structured output** | Medium | Medium — left entirely undefined before this revision | `gateway.max_retries`/backoff (§10, §11) with non-retryable errors failing fast; one automatic re-prompt for a schema-malformed response; exhausted retries mark that stage `error` without aborting the whole run |
| **Horizon Scan surfaces a hallucinated or non-existent "better" tool** *(new)* | Medium | Medium — wastes review time, or worse, if evidence validation is weak | `min_evidence_per_opportunity_finding: 2` (higher than drift's 1); Research's tiering/corroboration applies identically to opportunity findings; a single unverifiable source never reaches Propose (§5) |
| **Shared Knowledge Repository caches a wrong fact once, amplifying it across every skill that reuses it** *(new)* | Low–Medium | High — one bad validation now has multi-skill blast radius, worse than independent per-skill research | `verified` status requires `min_corroborating_sources` (default 2); `provisional` entries always revalidate on reuse, never pure pass-through; `verified_by_skills` tracks every consumer so a retraction can trigger a targeted re-audit sweep (§7) |
| **Version Intelligence can't find adequate evidence for either candidate version** *(new)* | Medium | Low — a stale pin persists one more cycle | Rule 5 of the decision tree (§7): `chosen: unverified`, current version kept, finding marked `no_evidence`, re-attempted next cycle — never a forced guess |
| **Feedback reports are spammed/gamed to force a change through on volume** *(new)* | Low | Low (by design) | `feedback_derived` is permanently excluded from policy auto-apply (§7, §6) — volume can cross the occurrence threshold but can never skip human review |
| **An "evidence-based" structural change (library/technique swap) exceeds the normal diff-size guard, blocking it from ever being proposed** *(new)* | Medium | Medium — the system can discover a real improvement but structurally can't express the diff | `max_diff_lines_per_change_structural` (§11) gives `change_type: structural` a higher ceiling, while keeping it permanently excluded from auto-apply (§6) so the larger blast radius always gets a human look |

## 14. Scenario traces

Each trace follows the actual stage wiring in §5/§7, not the narrative description in §1 — the point of this section is to confirm the mechanism, not restate the intent.

1. **No bugs exist, but a better technology has emerged.** Audit (3) finds nothing — `pdfplumber` isn't EOL, no version drift. Horizon Scan (3H) fires on its own `cadence_days` schedule regardless, queries "current best practice for {description}," and surfaces an `opportunity` finding citing a genuinely newer approach. Research (4) requires 2 corroborating sources (`min_evidence_per_opportunity_finding`) before it's eligible — if it clears that bar, it flows through Propose/Test/Approval exactly like any drift finding. **This is the scenario the pre-revision architecture structurally could not handle** (§3/§5's design-note explains why): Audit alone would never have looked.

2. **Latest version has bugs, second-latest is stable.** A drift finding names a dependency's version constraint. Stage 4V's decision rule, step 2: latest has an open high-severity issue → recommend second-latest, citing the issue URL. The diff pins to second-latest; `version_recommendation.chosen: second_latest` is logged (§6's JSON schema) with the rationale, so a future audit doesn't re-propose the latest without re-checking whether the issue was since fixed.

3. **A critical security fix exists only in latest.** Decision rule step 1 fires first (it's checked before step 2's general-bug check): advisory confirmed at `official_docs`/advisory tier, fixed only in latest → recommend latest, `risk_level` elevated one tier specifically because the instability tradeoff is being accepted, not hidden. This is evidence-based and auditable, not an automatic "always take latest."

4. **Multiple skills need the same research finding.** Skill A's Research (4) call writes a `verified` entry to the Shared Knowledge Repository (§7) keyed `lib:pdfplumber`, not `skill_id`. Skill B's later Research call checks the repository first, finds it fresh and at an adequate tier for B's own finding's risk level, reuses it (`knowledge_reused`, `verified_by_skills` now lists both), and never issues a duplicate `web_search` call.

5. **No meaningful improvement exists.** Both Audit and Horizon Scan can legitimately return empty lists — both are explicitly documented (§5) as "no findings is a valid, loggable outcome," not an error or a forced finding. Nothing downstream runs; no diff, no review burden.

6. **A discovery cannot be verified.** Research (4) returns zero or contradictory results for a Horizon Scan candidate → finding stays `no_evidence`, never reaches Propose regardless of how plausible the original claim sounded (§5 stage 4's failure-mode column, unchanged from the original drift-finding behavior, now applying identically to opportunity findings).

7. **An update accidentally damages existing knowledge.** Propose must declare `touched_sections`; Apply (8) hard-aborts `failed{reason: conflict}` if the actual hunk falls outside them beyond `section_scope_slack_lines` (§4, §5) — this catches it structurally, before the write happens. If the damage is instead a *meaning* change inside the declared section that no existing test covers, `coverage_of_touched_sections < 1.0` (§5 stage 6, §8) forces mandatory human review regardless of risk_level or policy — the residual risk (a human reviewer missing it) is the same residual risk any human-gated system carries, but it is never silently waved through on test-pass alone.

8. **Real-world feedback reveals a weakness synthetic tests missed.** A user runs `skillimp feedback add pdf-extractor "ignored the currency-column edge case twice this week"` twice within `window_days` → `feedback.min_occurrences` (2) is met → a `Finding{category: feedback}` is created (3F), Research gathers whatever evidence applies (possibly none, if it's purely a behavioral gap — Propose can still act on a feedback finding with `evidence: []` as long as it's tagged `unsupported` per the existing rule, §5 stage 5, which keeps it out of auto-apply but not out of human review), and the resulting diff is permanently floored out of policy auto-apply (§6, §7) regardless of how clean its test scores look, because "the judge/tests liked it" was never the signal that caught this gap in the first place.

## 15. Acceptance criteria

| Capability | Acceptance criteria |
|---|---|
| Independent Discovery (Horizon Scan) | Given a skill with no drift/behavior findings from Audit, a scheduled Horizon Scan run against a domain with a known, real alternative approach produces ≥1 `opportunity` finding with ≥2 corroborating sources, within `horizon_scan.max_searches_per_skill`. Given a domain with no genuine alternative, a run completes and logs `horizon_scan_no_opportunity` with zero findings — not an error, not a forced finding. |
| Version Intelligence | Given synthetic release-note/issue-tracker fixtures for a latest version with ≥1 injected high-severity open issue and a second-latest with none, Version Intelligence recommends `second_latest` and cites the specific issue in `version_recommendation.rationale`. Given a fixture with a critical security advisory fixed only in latest, it recommends `latest` with `risk_level` elevated. Given fixtures with no discoverable release notes for either candidate, it recommends `unverified` and leaves the pinned version unchanged. |
| Knowledge preservation (section-scoped diffs) | Given a hand-crafted diff whose hunk falls outside its declared `touched_sections` by more than `section_scope_slack_lines`, Apply rejects it with `failed{reason: conflict}` before any file write occurs, for every format except `pasted_text` (no file to protect). Given a diff within bounds, Apply succeeds and the resulting `content_hash` matches exactly what was intended. |
| Research quality / evidence freshness | Every `Evidence` entry written to the log or the Shared Knowledge Repository carries non-null `retrieved_at`; `source_published_at` is populated when discoverable and the entry is marked accordingly when it is not (never silently omitted without a flag). A finding whose `risk_level` requires a higher `evidence_tier_floor_by_risk` tier than what was found is blocked from auto-apply even if `min_evidence_per_*_finding`'s raw count is satisfied. |
| Shared Knowledge Repository | Given two skills depending on the same subject, the second skill's Research run logs `knowledge_reused`, not a second `web_search` call, when the cached entry is `verified` and within TTL at an adequate tier. Given an entry past `ttl_days`, the next consuming run logs a full revalidation, not a stale reuse. `verified_by_skills` on any entry lists every skill that has actually relied on it, verifiable against the log. |
| Real-world feedback | A single `skillimp feedback add` call never by itself produces a `Finding` below `feedback.min_occurrences`. Reaching the threshold within `window_days` produces exactly one `Finding{category: feedback}`, not one per report. With `automated_local_signals: true`, the resulting log entry, inspected directly, contains no substring of the source session transcript longer than the configured redaction boundary (section id + category only). |
| Safe continuous evolution (the lifecycle) | A skill in `delivered` state with `horizon_scan.cadence_days` elapsed produces exactly one enqueued Horizon Scan trigger per cadence period, not a flood of re-triggers from Monitor polling. Two triggers (manual + Monitor-enqueued) against the same skill at the same time result in exactly one active pipeline run and one queued on the per-`skill_id` lock (§6) — never two concurrent Applies. |
| Audit-log authenticity (C1) | Append a well-formed `log.jsonl` entry claiming `"state": "approved"` without going through Approval, using only project-directory write access (no `local_signing_key`). `skillimp log verify` and the next `apply` both reject it — hash is valid, `mac` is not. Approving via a CLI prompt, then running `skillimp apply` as a **separate process** days later (simulating the real `review`-mode gap), succeeds normally, proving the fix doesn't depend on in-process state that was never actually available. |
| `pull_request` mode mechanics (C2) | End-to-end on a scratch repo: Approval opens exactly one PR; merging it transitions to `approved` with `actor` = merger; Apply performs no file write of its own (verified by a filesystem-write monitor showing zero writes to the tracked file during the Apply step) and instead confirms the merge-result `content_hash`; pushing an extra commit to the PR branch after Test but before merge causes Apply to abort `failed{reason: conflict}` rather than silently accepting the extra commit. |
| Post-apply-verify auto-rollback (H2) | Force a stage 8.5 failure (inject a hash mismatch after Apply). Within the same run, the live file is reverted to the pre-change content with no manual step, the state machine shows `rolled_back`, and the run report flags `apply_mechanism_suspect` for the adapter/format pair involved. |
| Behavior findings reach evidence or `self_evident` (H1) | Feed Audit a skill with only a `behavior`-category issue (e.g. an ambiguous description) and no drift. Confirm Research runs against it (not skipped), resolves to either a real citation or `evidence_status: self_evident`, and — in either case — the resulting diff is tagged `unsupported` and excluded from policy auto-apply by the existing `min_evidence: 1` rule, with no separate exclusion mechanism required. |
| API/transport failure handling (H3) | Simulate a 429 and a schema-malformed response at each model-calling stage. Confirm backoff/retry per `gateway.max_retries`, one re-prompt attempt for malformed output, and that exhausting both marks only that stage/finding `error` while the run continues processing other skills/findings. |
| Security-advisory fast track (H4) | Publish a synthetic advisory against an already-pinned (not newly-released) dependency version. Confirm an out-of-band Audit trigger fires within `security_watch_check_hours`, not at the next scheduled cron/Horizon-Scan cadence, and that it still passes through the ordinary Research/Test/Approval gates unchanged. |
| Ephemeral-upload crash recovery (H5) | Kill the process between a SKILL.md test upload and its delete call. Confirm the next `skillimp` invocation's startup sweep detects the unmatched `ephemeral_upload_pending` entry and deletes that `skill_api_id`, logging `ephemeral_upload_cleared`. |

## 16. Open questions

1. **Resolved (F13, P5):** the Claude API delivery target has a real update endpoint (`skills.versions.create` against an existing `skill_id`) and a real delete endpoint, both inspected directly against the installed SDK. `installs.json` tracks one mutable `skill_id` per target, not a growing list.
2. For genuinely subjective skills (e.g. a brand-voice writing coach) where no held-out test can objectively pass/fail — is the plan's fallback (mandatory human side-by-side review, policy auto-apply disabled, §8) the right bar, or do you want a numeric score surfaced anyway for reporting even though it's advisory only?
3. Who runs this day to day right now — is `pull_request`/team review a near-term real need, or single-user for the foreseeable future? That changes whether P6 should move earlier in the roadmap.
4. This plan assumed "no Agent SDK, no LangGraph — direct `anthropic` SDK calls through a thin gateway" specifically because the Agent SDK's Node.js/Claude-Code-CLI dependency (F10) cuts against the "usable by non-experts" requirement for a pip-installed Python tool. Confirming that now avoids relitigating it mid-P1.
5. For the CI/scheduled trigger path (R2.9, P6): does the API key live in a specific secrets manager you already use, or should the plan stay generic ("read from an env var, however your CI injects it")?
6. **New:** should `knowledge_repository.path` default to project-local (current plan) or user-global? Project-local means every new project re-validates facts about widely-shared dependencies from scratch; user-global means a compromised or wrong entry can leak across unrelated projects. The plan defaults conservative (project-local, opt-in global) — confirm that's the right default before P7.
7. **New:** is `feedback.automated_local_signals`'s "local-only, pattern-extracted" design sufficient, or does real usage warrant a richer signal (e.g. structured outcome tags from Claude Code sessions themselves, if such an API exists)? This plan deliberately did not assume such an API exists (per the instruction not to assume features) — worth a dedicated verification pass before P8 if one does.
8. **New:** `horizon_scan.cadence_days: 30` and `version_intelligence.min_latest_age_days: 14` are both unvalidated defaults — is there an existing incident or preference (e.g. "we got burned adopting a dependency the week it shipped") that should set these numbers instead of the illustrative defaults here?
9. **New (residual limitation of the audit-log fix, §6):** `local_signing_key` makes the log authentic to *one* local machine/user. If more than one person's machine ever needs to produce a trusted `mac` (e.g. two people both using `pull_request` mode against the same project), this plan has no multi-signer design — confirm single-user-per-project remains the real-world shape before that becomes load-bearing, or this needs a follow-up design pass.
10. **New (residual limitation of `research.trusted_domains`, §5/§11):** domain-pinning closes impersonation for a *named* dependency/technique with a seeded or manually-added entry. A finding about a subject with no entry yet still tiers by domain-category heuristic alone — is a growing, mostly-automatic allowlist an acceptable ongoing posture, or does `official_docs` tier need to be unavailable by default for any unpinned subject until one is added?

---

*End of plan.*
