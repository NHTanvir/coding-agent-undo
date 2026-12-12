"""Run Git without touching the user's index, hooks or environment."""

import os
import subprocess
from pathlib import Path

_IDENTITY = {
    "GIT_AUTHOR_NAME": "coding-agent-undo", "GIT_AUTHOR_EMAIL": "undo@example.invalid",
    "GIT_COMMITTER_NAME": "coding-agent-undo", "GIT_COMMITTER_EMAIL": "undo@example.invalid",
}  # fmt: skip


class GitError(RuntimeError):
    pass


class Repo:
    def __init__(self, folder: str | Path = ".", timeout: float | None = None) -> None:
        self.timeout = timeout
        self.root = Path(folder)
        try:
            top = self.git("rev-parse", "--show-toplevel")
        except (GitError, FileNotFoundError, NotADirectoryError) as error:
            raise GitError(f"not inside a Git repository: {folder}") from error
        self.root = Path(os.fsdecode(top).removesuffix("\n"))
        self.git_dir = Path(os.fsdecode(self.git("rev-parse", "--absolute-git-dir")).removesuffix("\n"))
        self.work = self.git_dir / "coding-agent-undo"
        # linked worktrees share refs, so each one needs its own name
        name = self.git_dir.name if self.git_dir.parent.name == "worktrees" else "main"
        self.ref = f"refs/coding-agent-undo/{name}"

    def git(self, *arguments: str, data: bytes | None = None, index: Path | None = None, ok: tuple = (0,)) -> bytes:
        environment = {key: value for key, value in os.environ.items() if not key.startswith("GIT_")}
        environment |= _IDENTITY | {"GIT_OPTIONAL_LOCKS": "0", "LC_ALL": "C"}
        if index:
            environment["GIT_INDEX_FILE"] = str(index)
        command = ["git", "-c", f"core.hooksPath={os.devnull}", "-c", "core.fsmonitor=false", *arguments]
        try:
            done = subprocess.run(
                command, cwd=self.root, env=environment, input=data, capture_output=True,
                # never interrupt a ref update half way
                timeout=None if arguments[0] == "update-ref" else self.timeout,
            )  # fmt: skip
        except subprocess.TimeoutExpired as error:
            raise GitError(f"git {arguments[0]} took longer than {self.timeout} seconds") from error
        if done.returncode not in ok:
            message = os.fsdecode(done.stderr).strip() or f"exit code {done.returncode}"
            raise GitError(f"git {arguments[0]} failed: {message}")
        return done.stdout


def names(output: bytes) -> list[str]:
    """Split ``-z`` output into paths."""
    return [os.fsdecode(name) for name in output.split(b"\0") if name]


def joined(paths: list[str]) -> bytes:
    return b"".join(os.fsencode(path) + b"\0" for path in paths)
