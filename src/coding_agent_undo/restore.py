"""Go back to a snapshot without losing anything that isn't saved."""

import os
from dataclasses import dataclass, field
from pathlib import Path

from .gitio import GitError, Repo, joined, names
from .snapshot import Snapshot, history, private_index, save, write_tree

_SUBMODULE = "160000"


@dataclass
class Plan:
    write: list[str] = field(default_factory=list)
    new: set[str] = field(default_factory=set)  # part of write: not there now
    delete: list[str] = field(default_factory=list)
    ignored: list[str] = field(default_factory=list)  # submodules and files never saved

    @property
    def empty(self) -> bool:
        return not (self.write or self.delete)


def make_plan(repo: Repo, now: str, target: Snapshot) -> Plan:
    plan = Plan()
    fields = names(repo.git("diff-tree", "-r", "-z", "--no-renames", now, target.tree))
    for info, path in zip(fields[::2], fields[1::2], strict=True):
        old_mode, new_mode, _, _, status = info.lstrip(":").split(" ")
        if _SUBMODULE in (old_mode, new_mode):
            plan.ignored.append(path)
        elif status == "D":
            # it existed back then, but was left out of the snapshot
            (plan.ignored if path in target.skipped else plan.delete).append(path)
        else:
            plan.write.append(path)
            if status == "A":
                plan.new.add(path)
    return plan


def conflicts(repo: Repo, plan: Plan) -> list[str]:
    """Paths where writing would destroy something no snapshot holds."""
    deletes = set(plan.delete)
    found = set()
    for path in plan.new:
        parents = list(Path(path).parents)[:-1]
        if any(parent.as_posix() in deletes for parent in parents):
            continue  # a saved file or link sits where the folder goes, and it is removed first
        for parent in parents:
            full = repo.root / parent
            if os.path.lexists(full) and (full.is_symlink() or not full.is_dir()):
                found.add(parent.as_posix())
        full = repo.root / path
        if not os.path.lexists(full) or path in deletes:
            continue
        if full.is_symlink() or not full.is_dir():
            found.add(path)
            continue
        for folder, folders, files in os.walk(full):
            links = [name for name in folders if Path(folder, name).is_symlink()]
            inside = [Path(folder, name).relative_to(repo.root).as_posix() for name in [*files, *links]]
            found.update(name for name in inside if name not in deletes)
    return sorted(found)


def _remove(repo: Repo, paths: list[str]) -> None:
    for path in paths:
        full = repo.root / path
        full.unlink(missing_ok=True)
        for parent in full.parents:
            if parent == repo.root:
                break
            try:
                parent.rmdir()  # only works when it is empty
            except OSError:
                break


def apply(repo: Repo, target: Snapshot) -> tuple[Plan, Snapshot, list[str]]:
    """Restore. Returns the plan, the safety snapshot and files kept on purpose."""
    safety, _ = save(repo, "safety", f"before restoring {target.id[:8]}", target.id)
    plan = make_plan(repo, safety.tree, target)
    if found := conflicts(repo, plan):
        raise GitError(f"these files are in the way and not saved, nothing was changed: {', '.join(found[:5])}")
    if write_tree(repo)[0] != safety.tree:
        raise GitError("files are still changing, nothing was restored. Stop the agent and try again")

    # First what blocks a write, and ignore files, so the old rules count below.
    written = set(plan.write)
    parents = {parent.as_posix() for path in written for parent in Path(path).parents}
    first, later = [], []
    for path in plan.delete:
        blocks = path in parents or any(parent.as_posix() in written for parent in Path(path).parents)
        (first if blocks or Path(path).name == ".gitignore" else later).append(path)
    _remove(repo, first)
    if plan.write:
        with private_index(repo) as index:
            repo.git("read-tree", target.tree, index=index)
            repo.git("checkout-index", "-f", "-z", "--stdin", data=joined(plan.write), index=index)
    kept = set()
    if later:
        # a file the old .gitignore covers was never in the old snapshot
        output = repo.git("check-ignore", "-z", "--no-index", "--stdin", data=joined(later), ok=(0, 1))
        kept = set(names(output))
        _remove(repo, [path for path in later if path not in kept])

    left = make_plan(repo, write_tree(repo)[0], target)
    wrong = left.write + [path for path in left.delete if path not in kept]
    if wrong:
        raise GitError(
            f"not fully restored: {', '.join(wrong[:5])}. Go back with: "
            f"coding-agent-undo restore {safety.id[:8]} --yes"
        )
    return plan, safety, sorted(kept)


def find(repo: Repo, name: str) -> Snapshot:
    matches = {item.id: item for item in history(repo) if len(name) >= 4 and item.id.startswith(name)}
    if len(matches) != 1:
        raise GitError(f"{'several snapshots start' if matches else 'no snapshot starts'} with {name!r}")
    return next(iter(matches.values()))


def previous(repo: Repo) -> Snapshot | None:
    """The state before the last change. Repeated undos walk further back."""
    items = history(repo)
    now, _ = write_tree(repo)
    position = 0
    while position < len(items):
        item = items[position]
        if item.kind == "safety":
            # an earlier undo: continue from the snapshot it went back to
            older = (n for n in range(position + 1, len(items)) if items[n].id == item.target)
            position = next(older, position + 1)
            continue
        if item.tree != now:
            return item
        position += 1
    return None
