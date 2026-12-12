import contextlib
import io
import os
import subprocess
import tempfile
import unittest
from pathlib import Path

from coding_agent_undo import snapshot
from coding_agent_undo.cli import main
from coding_agent_undo.gitio import GitError, Repo
from coding_agent_undo.restore import apply, find, previous
from coding_agent_undo.snapshot import history, save


class Base(unittest.TestCase):
    """Every test also proves that the index, HEAD and branches stay the same."""

    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name).resolve()
        self.git("init", "-q", "-b", "main")
        self.put("tracked.txt", "one")
        self.put(".gitignore", "*.env\n")
        self.git("add", "-A")
        self.git("commit", "-qm", "first")
        self.put("staged.txt", "staged")
        self.git("add", "staged.txt")
        self.repo = Repo(self.root)
        self.before = self.state()

    def tearDown(self):
        self.assertEqual(self.state(), self.before, "the user's index or refs changed")
        self.assertEqual([p for p in self.repo.work.glob("tmp-*")], [])

    def state(self):
        index = (self.root / ".git/index").read_bytes()
        return index, self.git("rev-parse", "HEAD"), self.git("for-each-ref", "refs/heads", "refs/stash")

    def git(self, *arguments):
        identity = ["-c", "user.name=t", "-c", "user.email=t@example.invalid", "-c", "commit.gpgsign=false"]
        return subprocess.run(["git", *identity, *arguments], cwd=self.root, check=True, capture_output=True).stdout

    def put(self, name, text):
        path = self.root / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text)

    def files(self):
        paths = (p for p in self.root.rglob("*") if ".git" not in p.relative_to(self.root).parts)
        return {p.relative_to(self.root).as_posix(): p.read_text() for p in paths if p.is_file()}

    def rm(self, name):
        (self.root / name).unlink()


class Undo(Base):
    def test_brings_back_untracked_changed_and_deleted_files(self):
        self.put("notes/ü \n.md", "mine")
        start = self.files()
        save(self.repo)
        self.rm("notes/ü \n.md")
        self.rm("tracked.txt")
        self.put("staged.txt", "changed")
        self.put("junk/new.txt", "agent")
        broken = self.files()
        _, safety, _ = apply(self.repo, previous(self.repo))
        self.assertEqual(self.files(), start)
        self.assertFalse((self.root / "junk").exists())
        apply(self.repo, safety)
        self.assertEqual(self.files(), broken)

    def test_repeated_undo_walks_back(self):
        for text in ("a", "b", "c"):
            self.put("f.txt", text)
            save(self.repo, "turn")
        self.put("f.txt", "d")
        seen = []
        while target := previous(self.repo):
            apply(self.repo, target)
            seen.append(self.files()["f.txt"])
        self.assertEqual(seen, ["c", "b", "a"])

    def test_same_files_make_one_snapshot(self):
        self.assertTrue(save(self.repo)[1])
        self.assertFalse(save(self.repo)[1])
        self.assertEqual(len(history(self.repo)), 1)


class Safety(Base):
    def test_ignored_files_are_never_touched(self):
        self.put("a.env", "secret")
        item, _ = save(self.repo)
        self.assertNotIn(b"a.env", self.git("ls-tree", "-r", "--name-only", item.id))
        self.put(".gitignore", "")  # now a.env looks like a new file
        _, _, kept = apply(self.repo, item)
        self.assertEqual(kept, ["a.env"])
        self.assertEqual(self.files()["a.env"], "secret")
        self.assertEqual(self.files()[".gitignore"], "*.env\n")

    def test_unsaved_file_in_the_way_stops_everything(self):
        self.put("data", "text")
        item, _ = save(self.repo)
        self.rm("data")
        self.put("data/x.env", "secret")
        self.put("tracked.txt", "two")
        now = self.files()
        with self.assertRaisesRegex(GitError, "data/x.env"):
            apply(self.repo, item)
        self.assertEqual(self.files(), now)

    def test_file_and_folder_swap(self):
        self.put("data", "text")
        item, _ = save(self.repo)
        self.rm("data")
        self.put("data/x.txt", "agent")
        _, safety, _ = apply(self.repo, item)
        self.assertEqual(self.files()["data"], "text")
        apply(self.repo, safety)
        self.assertEqual(self.files()["data/x.txt"], "agent")

    def test_large_untracked_file_is_left_alone(self):
        limit, snapshot.MAX_UNTRACKED = snapshot.MAX_UNTRACKED, 10
        self.addCleanup(setattr, snapshot, "MAX_UNTRACKED", limit)
        self.put("big.bin", "x" * 11)
        item, _ = save(self.repo)
        self.assertEqual(item.skipped, ["big.bin"])
        self.put("big.bin", "small")  # small enough to be saved now
        apply(self.repo, item)
        self.assertEqual(self.files()["big.bin"], "small")

    @unittest.skipIf(os.name == "nt", "needs symlinks")
    def test_symlinks_are_not_followed(self):
        with tempfile.TemporaryDirectory() as outside:
            Path(outside, "f.txt").write_text("outside")
            self.put("dir/f.txt", "inside")
            item, _ = save(self.repo)
            self.rm("dir/f.txt")
            (self.root / "dir").rmdir()
            (self.root / "dir").symlink_to(outside)
            apply(self.repo, item)
            self.assertEqual(Path(outside, "f.txt").read_text(), "outside")
            self.assertFalse((self.root / "dir").is_symlink())
            self.assertEqual(self.files()["dir/f.txt"], "inside")


class Cli(Base):
    def run_cli(self, *argv):
        out, old = io.StringIO(), os.getcwd()
        os.chdir(self.root)
        try:
            with contextlib.redirect_stdout(out), contextlib.redirect_stderr(out):
                return main(list(argv)), out.getvalue()
        finally:
            os.chdir(old)

    def test_plan_first_then_yes(self):
        self.assertEqual(self.run_cli("undo")[0], 1)
        self.run_cli("snap", "before")
        self.put("tracked.txt", "two")
        code, text = self.run_cli("undo")
        self.assertEqual((code, self.files()["tracked.txt"]), (0, "two"))
        self.assertIn("change back  tracked.txt", text)
        self.assertEqual(self.run_cli("undo", "--yes")[0], 0)
        self.assertEqual(self.files()["tracked.txt"], "one")
        self.assertIn("before", self.run_cli("list")[1])
        self.assertEqual(self.run_cli("restore", "zzzz")[0], 2)

    def test_find_needs_four_characters(self):
        item, _ = save(self.repo)
        self.assertEqual(find(self.repo, item.id[:4]), item)
        with self.assertRaises(GitError):
            find(self.repo, item.id[:3])


class OddRepositories(unittest.TestCase):
    def test_no_commits_and_not_a_repository(self):
        with tempfile.TemporaryDirectory() as folder:
            with self.assertRaises(GitError):
                Repo(folder)
            subprocess.run(["git", "init", "-q", folder], check=True)
            repo, path = Repo(folder), Path(folder, "a.txt")
            path.write_text("a")
            save(repo)
            path.unlink()
            apply(repo, previous(repo))
            self.assertEqual(path.read_text(), "a")


if __name__ == "__main__":
    unittest.main()
