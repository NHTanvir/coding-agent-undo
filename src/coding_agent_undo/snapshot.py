"""Save the working tree as a commit on a private ref."""

import json
import os
import shutil
import stat
import tempfile
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass, field
from pathlib import Path

from .gitio import GitError, Repo, joined, names

MAX_UNTRACKED = 10 * 1024 * 1024


@dataclass(frozen=True)
class Snapshot:
    id: str
    tree: str
    time: int
    kind: str  # "manual", "turn" or "safety"
    note: str = ""
    target: str = ""  # for safety snapshots: what was restored
    skipped: list[str] = field(default_factory=list)


@contextmanager
def private_index(repo: Repo) -> Iterator[Path]:
    """A copy of the index, so the user's own is only ever read."""
    repo.work.mkdir(exist_ok=True)
    folder = Path(tempfile.mkdtemp(prefix="tmp-", dir=repo.work))
    try:
        index = folder / "index"
        if (repo.git_dir / "index").exists():
            shutil.copy2(repo.git_dir / "index", index)
        yield index
    finally:
        shutil.rmtree(folder, ignore_errors=True)


def write_tree(repo: Repo) -> tuple[str, list[str]]:
    """Return the tree of the current files, and untracked files left out."""
    with private_index(repo) as index:
        tracked = names(repo.git("ls-files", "-z", "-m", "-d", index=index))
        skipped = []
        for path in names(repo.git("ls-files", "-z", "-o", "--exclude-standard", index=index)):
            try:
                info = os.lstat(repo.root / path)
            except OSError:
                continue
            regular = stat.S_ISREG(info.st_mode) and info.st_size <= MAX_UNTRACKED
            if regular or stat.S_ISLNK(info.st_mode):
                tracked.append(path)
            else:
                skipped.append(path)  # large files, pipes and nested repositories
        paths = sorted(set(tracked))
        repo.git("update-index", "-z", "--add", "--remove", "--stdin", data=joined(paths), index=index)
        return repo.git("write-tree", index=index).decode().strip(), skipped


def history(repo: Repo) -> list[Snapshot]:
    """All snapshots, newest first."""
    if not repo.git("for-each-ref", repo.ref):
        return []
    output = repo.git("log", "-g", "-z", "--format=%H%n%T%n%ct%n%B", repo.ref)
    found = []
    for record in output.split(b"\0"):
        if not record.strip():
            continue
        commit, tree, time, body = record.decode("utf-8", "surrogateescape").split("\n", 3)
        found.append(Snapshot(commit, tree, int(time), **json.loads(body.split("\n", 2)[2])))
    return found


def save(repo: Repo, kind: str = "manual", note: str = "", target: str = "") -> tuple[Snapshot, bool]:
    """Take a snapshot. Returns it, and False when nothing changed since the last."""
    for _ in range(5):
        tree, skipped = write_tree(repo)
        newest = next(iter(history(repo)), None)
        if newest and newest.tree == tree and kind != "safety" and newest.kind != "safety":
            return newest, False
        details = {"kind": kind, "note": note, "target": target, "skipped": skipped}
        head = repo.git("rev-parse", "-q", "--verify", "HEAD^{commit}", ok=(0, 1)).decode().strip()
        parent = ["-p", head] if head else []
        message = f"coding-agent-undo snapshot\n\n{json.dumps(details)}\n"
        commit = repo.git("commit-tree", tree, *parent, data=message.encode()).decode().strip()
        if newest and commit == newest.id:
            return newest, False  # the same snapshot twice within one second
        old = newest.id if newest else "0" * len(commit)
        try:
            repo.git("update-ref", "--create-reflog", "-m", kind, repo.ref, commit, old)
        except GitError:
            continue  # another process saved one first
        return next(item for item in history(repo) if item.id == commit), True
    raise GitError("could not save a snapshot, another process keeps changing them")
