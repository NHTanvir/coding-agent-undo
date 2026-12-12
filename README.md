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

## Take a snapshot before every turn

Print the hook settings for your agent and add them to the file it names:

```bash
coding-agent-undo setup claude
coding-agent-undo setup codex
coding-agent-undo setup gemini
```

If that file already has hooks, merge the new one in by hand. The command only prints, so it can't damage your settings. The hook never blocks the agent: if a snapshot fails, the turn goes on without one.

## How it stays safe

- `undo` and `restore` only show a plan until you add `--yes`.
- Every restore takes a snapshot first, so an undo can be undone.
- It never changes your branch, commits, staged files or stash. Snapshots live in their own Git ref and share storage with your repository.
- If a file is in the way and is not saved in a snapshot, it stops and changes nothing.
- Ignored files, such as `.env` and `node_modules`, are never saved, changed or deleted.

## Limits

- It restores files, not the conversation. If the agent made commits, they stay, and only the files go back.
- It can't undo changes outside the repository, in databases or on servers.
- Untracked files over 10 MiB, submodules and nested repositories are not saved.
- Untracked files that are not ignored end up in `.git`, so put secrets in `.gitignore`. Snapshots are not part of a normal `git push`, but `git push --mirror` sends them.
- Git removes old snapshots by its own cleanup rules, by default after about 30 days.

To delete all snapshots: `git for-each-ref --format='delete %(refname)' refs/coding-agent-undo | git update-ref --stdin`

## License

MIT
