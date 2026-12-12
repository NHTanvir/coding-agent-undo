"""Command line: take, list and restore snapshots."""

import argparse
import sys
import time

from . import __version__, hooks
from .gitio import GitError, Repo
from .restore import apply, conflicts, find, make_plan, previous
from .snapshot import Snapshot, history, save, write_tree


def _age(seconds: float) -> str:
    for size, unit in ((86400, "d"), (3600, "h"), (60, "m")):
        if seconds >= size:
            return f"{int(seconds // size)}{unit} ago"
    return "just now"


def _line(item: Snapshot) -> str:
    return f"{item.id[:8]}  {_age(time.time() - item.time):>9}  {item.kind:7} {item.note}".rstrip()


def _go(repo: Repo, target: Snapshot, yes: bool) -> int:
    if not yes:
        plan = make_plan(repo, write_tree(repo)[0], target)
        print(f"going back to {_line(target)}")
        for path in plan.write:
            print(f"  {'bring back' if path in plan.new else 'change back'}  {path}")
        for path in plan.delete:
            print(f"  delete       {path}")
        for path in conflicts(repo, plan):
            print(f"  in the way   {path}")
        for path in plan.ignored:
            print(f"  leave alone  {path}")
        print("nothing to do" if plan.empty else "nothing was changed, add --yes to do it")
        return 0
    plan, safety, kept = apply(repo, target)
    print(f"restored {target.id[:8]}: {len(plan.write)} written, {len(plan.delete) - len(kept)} deleted")
    for path in kept:
        print(f"kept {path}, it was ignored at that time")
    print(f"to reverse this: coding-agent-undo restore {safety.id[:8]} --yes")
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="coding-agent-undo", description=__doc__)
    parser.add_argument("--version", action="version", version=__version__)
    commands = parser.add_subparsers(dest="command", required=True)
    snap = commands.add_parser("snap", help="take a snapshot now")
    snap.add_argument("note", nargs="?", default="")
    commands.add_parser("list", help="show snapshots, newest first")
    undo = commands.add_parser("undo", help="go back to before the last change")
    restore = commands.add_parser("restore", help="go back to one snapshot")
    restore.add_argument("id")
    for sub in (undo, restore):
        sub.add_argument("--yes", action="store_true", help="do it, instead of only showing the plan")
    setup = commands.add_parser("setup", help="print the hook settings for an agent")
    hook = commands.add_parser("hook", help="called by the agent before each turn")
    for sub in (setup, hook):
        sub.add_argument("agent", choices=hooks.AGENTS)
    args = parser.parse_args(argv)
    if args.command == "hook":
        hooks.run(args.agent, sys.stdin.read())
        return 0
    if args.command == "setup":
        text, place = hooks.config(args.agent)
        print(f"add this to {place}:", file=sys.stderr)
        print(text)
        return 0
    try:
        repo = Repo()
        if args.command == "snap":
            item, created = save(repo, "manual", args.note)
            print(f"saved {item.id[:8]}" if created else f"nothing changed since {item.id[:8]}")
            for path in item.skipped:
                print(f"not saved: {path}", file=sys.stderr)
        elif args.command == "list":
            for item in history(repo):
                print(_line(item))
        else:
            target = previous(repo) if args.command == "undo" else find(repo, args.id)
            if target is None:
                print("nothing to undo")
                return 1
            return _go(repo, target, args.yes)
    except (GitError, OSError) as error:
        print(f"error: {error}", file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    sys.exit(main())
