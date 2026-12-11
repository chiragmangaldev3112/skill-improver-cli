"""Minimal, real git plumbing — not part of plan.md §11's literal file
list, added because Apply (P4), the GitHub adapter (P5), and
`pull_request` autonomy mode (P6) all need the same small set of git
operations: find the repo a path lives in, check it's clean, restore a
path from HEAD, branch/commit/best-effort push (P5), and switch
branches/merge/read the current branch (P6, for the PR-is-the-approval
flow). One focused module beats duplicating `subprocess` calls per stage.

Shells out to the real `git` binary (verified present, AGENTS.md) rather
than a Python git library — these are three simple, well-understood
plumbing commands, not a reason to add a dependency.
"""

from __future__ import annotations

import subprocess
from pathlib import Path


class GitError(Exception):
    """A git subprocess call itself failed (nonzero exit) — distinct
    from "this path isn't in a repo" or "the tree is dirty," which are
    normal, expected outcomes callers check for, not errors."""


def find_repo_root(path: Path) -> Path | None:
    """Walks up from `path` looking for a `.git` directory. Returns None
    if `path` isn't inside a git working tree at all — Apply treats that
    as a hard precondition failure (plan.md's rollback mechanism assumes
    "the prior git commit" exists; there is nothing to roll back to
    otherwise)."""
    current = path.resolve()
    if current.is_file():
        current = current.parent
    for candidate in (current, *current.parents):
        if (candidate / ".git").exists():
            return candidate
    return None


def is_working_tree_clean(repo_root: Path, path: Path) -> bool:
    """True if `path` (relative to or inside `repo_root`) has no
    uncommitted changes and isn't untracked. An untracked file has no
    "prior commit" to roll back to, so it's treated the same as dirty."""
    result = subprocess.run(
        ["git", "status", "--porcelain", "--", str(path)],
        cwd=repo_root,
        capture_output=True,
        text=True,
        check=True,
    )
    return result.stdout.strip() == ""


def checkout_head(repo_root: Path, path: Path) -> None:
    """Restores `path` to its content at HEAD — the rollback mechanism
    plan.md §9 describes for Claude Code targets ("restore from the
    prior git commit"). Raises GitError if the restore itself fails
    (plan.md §6's `rollback_failed`), never retries silently."""
    result = subprocess.run(
        ["git", "checkout", "HEAD", "--", str(path)],
        cwd=repo_root,
        capture_output=True,
        text=True,
    )
    if result.returncode != 0:
        raise GitError(f"git checkout HEAD -- {path} failed: {result.stderr.strip()}")


def is_mid_merge_or_rebase(repo_root: Path) -> bool:
    """plan.md §4's GitHub-adapter row names this as a *separate* check
    from `is_working_tree_clean` — a mid-merge/mid-rebase state can show
    a clean `git status` for the specific file being read even while the
    repo as a whole is mid-operation, which `--porcelain` on one path
    wouldn't surface."""
    return (repo_root / ".git" / "MERGE_HEAD").exists() or (repo_root / ".git" / "rebase-merge").exists() or (
        repo_root / ".git" / "rebase-apply"
    ).exists()


def create_branch(repo_root: Path, branch_name: str) -> None:
    """plan.md §4: GitHub-adapter write-back "commit[s] on a branch,
    never on the tracked checkout directly."""
    result = subprocess.run(["git", "checkout", "-b", branch_name], cwd=repo_root, capture_output=True, text=True)
    if result.returncode != 0:
        raise GitError(f"git checkout -b {branch_name} failed: {result.stderr.strip()}")


def commit_all(repo_root: Path, message: str) -> None:
    add_result = subprocess.run(["git", "add", "-A"], cwd=repo_root, capture_output=True, text=True)
    if add_result.returncode != 0:
        raise GitError(f"git add -A failed: {add_result.stderr.strip()}")
    # Lock files are held while this runs; once merged, one would block its skill forever.
    subprocess.run(
        ["git", "reset", "-q", "--", ":(glob)**/.skillimprover/**/*.lock"], cwd=repo_root, capture_output=True, text=True
    )
    commit_result = subprocess.run(["git", "commit", "-q", "-m", message], cwd=repo_root, capture_output=True, text=True)
    if commit_result.returncode != 0:
        raise GitError(f"git commit failed: {commit_result.stderr.strip()}")


def commit_one_file(repo_root: Path, path: Path, message: str) -> bool:
    """Commits exactly `path` (even if ignored), leaving anything else the
    user has staged alone. False if there was nothing to commit or git refused."""
    if not subprocess.run(["git", "add", "-f", "--", str(path)], cwd=repo_root, capture_output=True).returncode == 0:
        return False
    result = subprocess.run(["git", "commit", "-q", "-m", message, "--", str(path)], cwd=repo_root, capture_output=True)
    return result.returncode == 0


def push_branch_best_effort(repo_root: Path, branch_name: str) -> bool:
    """Pushes using the user's own *already-authenticated* `git` — this
    tool never stores or requests git credentials itself (plan.md §9).
    Best-effort: a missing remote, no network, or no push access is a
    real, expected outcome for a local-only repo, not a hard failure —
    returns False rather than raising, so a caller can report it as a
    manual next step instead of aborting the whole delivery."""
    result = subprocess.run(
        ["git", "push", "-u", "origin", branch_name], cwd=repo_root, capture_output=True, text=True, timeout=30
    )
    return result.returncode == 0


def checkout_branch(repo_root: Path, branch_name: str) -> None:
    """Switches to an *existing* branch — distinct from `create_branch`'s
    `checkout -b`. `pull_request` mode uses this to return the main
    working tree to its original branch right after committing the
    diff onto a side branch, so nothing about the tracked file on
    `base_branch` changes until an actual merge happens (plan.md §6:
    "Apply performs no file write of its own")."""
    result = subprocess.run(["git", "checkout", branch_name], cwd=repo_root, capture_output=True, text=True)
    if result.returncode != 0:
        raise GitError(f"git checkout {branch_name} failed: {result.stderr.strip()}")


def current_branch(repo_root: Path) -> str:
    result = subprocess.run(
        ["git", "rev-parse", "--abbrev-ref", "HEAD"], cwd=repo_root, capture_output=True, text=True, check=True
    )
    return result.stdout.strip()


def merge_branch(repo_root: Path, branch_name: str, message: str) -> None:
    """A real `git merge --no-ff` — used by the *fake* PR gateway in
    tests to simulate "GitHub merged the PR" with an actual merge
    commit, and available to a real gateway's own post-merge-sync step
    if one is ever needed. Raises GitError on conflict or any other
    failure — callers never retry a merge conflict silently."""
    result = subprocess.run(
        ["git", "merge", "--no-ff", "-m", message, branch_name], cwd=repo_root, capture_output=True, text=True
    )
    if result.returncode != 0:
        raise GitError(f"git merge --no-ff {branch_name} failed: {result.stderr.strip()}")


def current_user_identity() -> str:
    """`git user.email`, falling back to the OS user — plan.md §6: an
    approval's `actor` is "auto-derived... at the moment the policy is
    written — never hand-typed, so it can't be set to an arbitrary
    string." Used the same way for who approved/rejected a change."""
    try:
        result = subprocess.run(
            ["git", "config", "user.email"], capture_output=True, text=True, check=True
        )
        email = result.stdout.strip()
        if email:
            return email
    except (subprocess.CalledProcessError, FileNotFoundError):
        pass
    import getpass

    return getpass.getuser()
