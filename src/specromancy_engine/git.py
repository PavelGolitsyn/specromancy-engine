"""Content-level Git repository snapshots and mutation-policy checks."""

from __future__ import annotations

import fnmatch
import hashlib
import os
import stat
import subprocess
from collections.abc import Iterator
from pathlib import Path, PurePosixPath
from typing import Any

from .hashing import sha256_json


class GitError(RuntimeError):
    """Git metadata cannot be captured under the pipeline's policy."""

    def __init__(self, diagnostic_code: str, message: str, **details: Any) -> None:
        super().__init__(message)
        self.diagnostic_code = diagnostic_code
        self.message = message
        self.details = details


def capture_repository_snapshot(
    root: Path, *, allow_non_git: bool = False
) -> dict[str, Any]:
    """Capture HEAD, branch, and content/mode for tracked and visible files."""

    root = root.resolve(strict=True)
    try:
        inside = _git(root, "rev-parse", "--is-inside-work-tree", text=True)
    except (OSError, subprocess.TimeoutExpired) as exc:
        if allow_non_git:
            return _non_git_snapshot(root)
        raise GitError("git-unavailable", "Git is unavailable", error=str(exc)) from exc
    if inside.returncode != 0 or inside.stdout.strip() != "true":
        if allow_non_git:
            return _non_git_snapshot(root)
        raise GitError(
            "git-worktree-required",
            "the pipeline requires a Git worktree",
            stderr=inside.stderr.strip(),
        )

    return _capture_git_worktree(root, exclude_run_storage=True)


def _capture_git_worktree(root: Path, *, exclude_run_storage: bool) -> dict[str, Any]:
    try:
        head_result = _git(root, "rev-parse", "HEAD", text=True)
        branch_result = _git(
            root, "symbolic-ref", "--quiet", "--short", "HEAD", text=True
        )
        listed = _git(
            root, "ls-files", "-co", "-t", "--exclude-standard", "-z", text=False
        )
        index = _git(root, "ls-files", "--stage", "-z", text=False)
    except (OSError, subprocess.TimeoutExpired) as exc:
        raise GitError(
            "git-snapshot-failed", "Git metadata capture failed", error=str(exc)
        ) from exc
    if listed.returncode != 0:
        raise GitError(
            "git-snapshot-failed",
            "Git could not enumerate repository files",
            stderr=listed.stderr.decode("utf-8", "replace").strip(),
        )
    if index.returncode != 0:
        raise GitError(
            "git-snapshot-failed",
            "Git could not inspect the repository index",
            stderr=index.stderr.decode("utf-8", "replace").strip(),
        )
    gitlinks = {
        entry.split(b"\t", 1)[1]
        for entry in index.stdout.split(b"\0")
        if entry.startswith(b"160000 ")
    }
    files: dict[str, dict[str, Any]] = {}
    for entry in listed.stdout.split(b"\0"):
        if not entry:
            continue
        tag, raw = entry.split(b" ", 1)  # ls-files -t marks untracked paths with '?'.
        normalized = PurePosixPath(os.fsdecode(raw)).as_posix()
        if normalized == ".git" or normalized.startswith(".git/"):
            continue
        if exclude_run_storage and (
            normalized == ".specromancy" or normalized.startswith(".specromancy/")
        ):
            continue
        if raw in gitlinks:
            record = _submodule_record(root, normalized)
        else:
            record = _path_record(root, normalized, tracked=tag != b"?")
        if record is not None:
            files[normalized] = record
    return {
        "is_worktree": True,
        "head": head_result.stdout.strip() if head_result.returncode == 0 else None,
        "branch": branch_result.stdout.strip() if branch_result.returncode == 0 else None,
        "index_sha256": hashlib.sha256(index.stdout).hexdigest(),
        "files": dict(sorted(files.items())),
    }


def _submodule_record(root: Path, relative: str) -> dict[str, Any] | None:
    path = root / relative
    try:
        try:
            mode = path.lstat().st_mode
        except FileNotFoundError:
            return None  # As with other missing tracked paths.
        if not stat.S_ISDIR(mode) or path.resolve(strict=True) != path:
            raise ValueError("the checkout must be a directory without symlinks")

        snapshot = None
        if any(path.iterdir()):
            # Git also succeeds in ordinary subdirectories of the parent worktree.
            top = _git(path, "rev-parse", "--show-toplevel", text=False)
            if top.returncode or top.stdout.removesuffix(b"\n") != os.fsencode(path):
                raise ValueError("the checkout is not a Git worktree root")
            snapshot = _capture_git_worktree(path, exclude_run_storage=False)
        digest = sha256_json(snapshot)
    except (GitError, OSError, ValueError, subprocess.TimeoutExpired) as exc:
        raise GitError(
            "git-snapshot-failed", f"cannot snapshot submodule {relative!r}: {exc}",
            path=relative,
        ) from exc
    return {"kind": "submodule", "mode": stat.S_IMODE(mode), "sha256": digest}


def compare_snapshots(
    before: dict[str, Any], after: dict[str, Any]
) -> dict[str, Any]:
    """Return added/changed/deleted/mode/rename details for two snapshots."""

    old = before.get("files", {})
    new = after.get("files", {})
    old_paths = set(old)
    new_paths = set(new)
    added = set(new_paths - old_paths)
    deleted = set(old_paths - new_paths)
    changed: set[str] = set()
    mode_changed: set[str] = set()
    for path in old_paths & new_paths:
        if old[path].get("sha256") != new[path].get("sha256") or old[path].get(
            "kind"
        ) != new[path].get("kind"):
            changed.add(path)
        elif old[path].get("mode") != new[path].get("mode"):
            mode_changed.add(path)

    renames: list[dict[str, str]] = []
    for source in sorted(tuple(deleted)):
        source_record = old[source]
        destination = next(
            (
                candidate
                for candidate in sorted(added)
                if new[candidate].get("sha256") == source_record.get("sha256")
                and new[candidate].get("kind") == source_record.get("kind")
            ),
            None,
        )
        if destination is not None:
            deleted.remove(source)
            added.remove(destination)
            renames.append({"from": source, "to": destination})
    paths = set(added) | set(deleted) | changed | mode_changed
    for rename in renames:
        paths.update(rename.values())
    metadata_changed = [
        name
        for name in ("head", "branch", "index_sha256")
        if before.get(name) != after.get(name)
    ]
    return {
        "added": sorted(added),
        "changed": sorted(changed),
        "deleted": sorted(deleted),
        "mode_changed": sorted(mode_changed),
        "renamed": renames,
        "paths": sorted(paths),
        "metadata_changed": metadata_changed,
        "before_head": before.get("head"),
        "after_head": after.get("head"),
    }


def enforce_mutation_policy(
    before: dict[str, Any],
    after: dict[str, Any],
    policy: str,
    allowlist: tuple[str, ...] | list[str] = (),
) -> dict[str, Any]:
    """Compare snapshots and raise when changed paths violate the policy."""

    comparison = compare_snapshots(before, after)
    comparison["policy"] = policy
    comparison["status"] = "passed"
    comparison["head"] = {
        "is_worktree": after.get("is_worktree", False),
        "head": after.get("head"),
        "branch": after.get("branch"),
    }
    metadata_violations = [
        f"@git/{name.removesuffix('_sha256')}"
        for name in comparison["metadata_changed"]
    ]
    violations: list[str] = []
    if policy == "read-only":
        violations = [*comparison["paths"], *metadata_violations]
    elif policy == "allowlist":
        violations = [
            path
            for path in comparison["paths"]
            if not any(_glob_matches(path, pattern) for pattern in allowlist)
        ] + metadata_violations
    elif policy != "repository-write":
        raise ValueError(f"unsupported mutation policy: {policy!r}")
    if violations:
        comparison["status"] = "failed"
        comparison["violations"] = violations
        raise GitError(
            "mutation-policy-violation",
            f"repository changes violate the {policy!r} mutation policy",
            mutation_result=comparison,
            paths=violations,
        )
    comparison["violations"] = []
    return comparison


def _path_record(
    root: Path, relative: str, *, tracked: bool = False
) -> dict[str, Any] | None:
    path = root / relative
    try:
        metadata = path.lstat()
        if tracked and stat.S_ISDIR(metadata.st_mode):
            # Git lists the old file and the replacement's visible children
            # separately. Keep rejecting nested repositories that hide contents.
            try:
                (path / ".git").lstat()
            except FileNotFoundError:
                return None
    except OSError as exc:
        if tracked and isinstance(exc, (FileNotFoundError, NotADirectoryError)):
            return None
        raise GitError(
            "git-snapshot-failed", "an enumerated path cannot be inspected", path=relative
        ) from exc
    mode = stat.S_IMODE(metadata.st_mode)
    if stat.S_ISLNK(metadata.st_mode):
        target = os.readlink(path)
        content = os.fsencode(target)
        kind = "symlink"
    elif stat.S_ISREG(metadata.st_mode):
        try:
            content = path.read_bytes()
        except OSError as exc:
            raise GitError(
                "git-snapshot-failed", "an enumerated file cannot be read", path=relative
            ) from exc
        kind = "file"
    else:
        raise GitError(
            "git-snapshot-failed",
            "an enumerated path is neither a regular file nor a symlink",
            path=relative,
        )
    return {"sha256": hashlib.sha256(content).hexdigest(), "mode": mode, "kind": kind}


def _git(root: Path, *arguments: str, text: bool) -> subprocess.CompletedProcess[Any]:
    return subprocess.run(
        ["git", "-C", str(root), *arguments],
        check=False,
        capture_output=True,
        text=text,
        timeout=15,
    )


def _non_git_paths(root: Path) -> Iterator[Path]:
    for path in root.iterdir():
        if path.name in (".git", ".specromancy"):
            continue
        if not path.is_symlink() and path.is_dir():
            yield from path.rglob("*")
        else:
            yield path


def _non_git_snapshot(root: Path) -> dict[str, Any]:
    files: dict[str, dict[str, Any]] = {}
    for path in sorted(_non_git_paths(root)):
        if path.is_symlink() or path.is_file():
            relative = path.relative_to(root).as_posix()
            record = _path_record(root, relative)
            if record is not None:
                files[relative] = record
    return {
        "is_worktree": False,
        "head": None,
        "branch": None,
        "index_sha256": None,
        "files": files,
    }


def _glob_matches(path: str, pattern: str) -> bool:
    if fnmatch.fnmatchcase(path, pattern):
        return True
    if pattern.endswith("/**") and path == pattern[:-3].rstrip("/"):
        return True
    return False
