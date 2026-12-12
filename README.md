# coding-agent-undo

`coding-agent-undo` is a Python CLI that undoes Codex, Claude Code and Gemini CLI changes, untracked files included.

`git checkout` only brings back committed files. An untracked file that an agent deletes with `rm` is gone. This tool takes a snapshot of your project before each agent turn, so you can go back.

```bash
coding-agent-undo snap           # take a snapshot now
coding-agent-undo list           # show snapshots
coding-agent-undo undo           # show what going back would change
coding-agent-undo undo --yes     # go back
```

## Install

```bash
pip install git+https://github.com/NHTanvir/coding-agent-undo
```

Python 3.11+ and Git, no other dependencies. It works inside Git repositories.

## How it stays safe

- `undo` and `restore` only show a plan until you add `--yes`.
- Every restore takes a snapshot first, so an undo can be undone.
- It never changes your branch, commits, staged files or stash. Snapshots live in their own Git ref and share storage with your repository.
- If a file is in the way and is not saved in a snapshot, it stops and changes nothing.
- Ignored files, such as `.env` and `node_modules`, are never saved, changed or deleted.

## License

MIT
