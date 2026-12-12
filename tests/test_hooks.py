import contextlib
import io
import json
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from coding_agent_undo.cli import main
from coding_agent_undo.gitio import Repo
from coding_agent_undo.hooks import AGENTS
from coding_agent_undo.snapshot import history


def run_cli(*argv, text=""):
    out, err = io.StringIO(), io.StringIO()
    with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err), mock.patch("sys.stdin", io.StringIO(text)):
        return main(list(argv)), out.getvalue(), err.getvalue()


class Hooks(unittest.TestCase):
    def test_turn_snapshot_uses_the_agents_folder(self):
        with tempfile.TemporaryDirectory() as folder:
            subprocess.run(["git", "init", "-q", folder], check=True)
            Path(folder, "sub").mkdir()
            Path(folder, "a.txt").write_text("a")
            text = json.dumps({"cwd": str(Path(folder, "sub")), "prompt": "hi"})
            self.assertEqual(run_cli("hook", "claude", text=text), (0, "", ""))
            self.assertEqual([(s.kind, s.note) for s in history(Repo(folder))], [("turn", "claude")])

    def test_problems_never_stop_the_agent(self):
        with tempfile.TemporaryDirectory() as folder:
            for text in ("{oops", json.dumps({"cwd": folder}), json.dumps({"cwd": folder + "/missing"})):
                code, out, err = run_cli("hook", "codex", text=text)
                self.assertEqual((code, out), (0, ""))
                self.assertIn("no snapshot", err)

    def test_setup_prints_valid_json(self):
        for agent in AGENTS:
            code, out, _ = run_cli("setup", agent)
            (event,) = json.loads(out)["hooks"].values()
            self.assertEqual((code, event[0]["hooks"][0]["command"]), (0, f"coding-agent-undo hook {agent}"))


class Worktrees(unittest.TestCase):
    def test_each_worktree_has_its_own_snapshots(self):
        with tempfile.TemporaryDirectory() as folder:
            first, second = Path(folder, "one"), Path(folder, "two")
            git = ["git", "-c", "user.name=t", "-c", "user.email=t@example.invalid", "-c", "commit.gpgsign=false"]
            subprocess.run([*git, "init", "-q", str(first)], check=True)
            subprocess.run([*git, "commit", "-q", "--allow-empty", "-m", "x"], cwd=first, check=True)
            subprocess.run([*git, "worktree", "add", "-q", str(second)], cwd=first, check=True, capture_output=True)
            Path(second, "a.txt").write_text("a")
            run_cli("hook", "gemini", text=json.dumps({"cwd": str(second)}))
            self.assertEqual((len(history(Repo(first))), len(history(Repo(second)))), (0, 1))


if __name__ == "__main__":
    unittest.main()
