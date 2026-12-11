# skill-improver-cli
CLI that audits Claude skills and prompts, researches what's outdated, and proposes tested, evidence-linked fixes. You approve before anything changes.

The command is `skillimp`.

## What it does
- Reads `SKILL.md` skills, zipped skills, prompt files, and marked sections of `CLAUDE.md` / `AGENTS.md`
- Audits for drift, then researches each finding
- Proposes small diffs and compares old and new on test tasks
- Applies only approved changes (or through a policy or pull request mode you configure), with rollback
- Keeps a tamper-evident log and a changelog for each skill

## Status
Early (0.1.0). It was developed against fake model, API and GitHub clients and has not yet been run end to end against the real services. The test suite is not included in this repository.

## Requirements
Python 3.9+, git, and an Anthropic API key. Model calls are billed to your key.

## Install
```bash
git clone https://github.com/codeNest23/skill-improver-cli.git
cd skill-improver-cli
python3 -m venv .venv
source .venv/bin/activate
pip install --upgrade pip
pip install -e .
```

## Use
Skills must be committed to git before `apply` will change them.

```bash
export ANTHROPIC_API_KEY="your-key"
skillimp audit path/to/skill
skillimp apply path/to/skill --dry-run
skillimp apply path/to/skill
```

Always pass a skill path, or set `discovery.scan_paths` in `.skillimprover/config.yaml`: by default personal skills in `~/.claude/skills` are included.

The design is described in [plan.md](plan.md).
