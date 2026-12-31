"""Exercise the two push destinations with temporary, file-only Git remotes."""
import importlib.util
import os
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest
from unittest import mock


SOURCE = Path(__file__).resolve().parents[1] / "tools" / "publish.py"
SPEC = importlib.util.spec_from_file_location("publish", SOURCE)
publish = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(publish)

BRANCH = "workbuddy-low-altitude-policy"
SUBDIR = "workbuddy/low-altitude-policy"


def git(path, *args):
    proc = subprocess.run(["git", "-C", str(path), *args], capture_output=True,
                          encoding="utf-8", errors="replace", timeout=30)
    if proc.returncode:
        raise AssertionError(f"git {args!r}: {proc.stderr}")
    return proc.stdout.strip()


@unittest.skipUnless(shutil.which("git"), "Git is needed for local publishing tests")
class PublishTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory(prefix="policy sync ")
        self.addCleanup(temp.cleanup)
        root = Path(temp.name)
        env = mock.patch.dict(os.environ, {
            "GIT_ALLOW_PROTOCOL": "file", "GIT_TERMINAL_PROMPT": "0",
            "GIT_CONFIG_NOSYSTEM": "1", "GIT_CONFIG_GLOBAL": os.devnull,
            "GIT_CONFIG_COUNT": "0",
            "GIT_AUTHOR_NAME": "Test publisher", "GIT_COMMITTER_NAME": "Test publisher",
            "GIT_AUTHOR_EMAIL": "test@example.invalid", "GIT_COMMITTER_EMAIL": "test@example.invalid",
        })
        env.start()
        self.addCleanup(env.stop)
        for key in ("GIT_DIR", "GIT_COMMON_DIR", "GIT_WORK_TREE", "GIT_INDEX_FILE",
                    "GIT_OBJECT_DIRECTORY", "GIT_CONFIG_PARAMETERS"):
            os.environ.pop(key, None)
        self.gh = root / "github.git"
        self.ge = root / "gitee.git"
        self.repo = root / "source"
        self.other = root / "independent"
        for bare, work, branch in ((self.gh, self.repo, BRANCH), (self.ge, self.other, "main")):
            git(root, "init", "--bare", "-b", branch, str(bare))
            git(root, "init", "-b", branch, str(work))
            git(work, "remote", "add", "origin", str(bare))
            (work / "README.md").write_text(f"Initial {branch}\n", encoding="utf-8")
            git(work, "add", "README.md")
            git(work, "commit", "-m", "Initial commit")
            git(work, "push", "-u", "origin", branch)
        self.initial = git(self.ge, "rev-parse", "main")
        self.base = git(self.gh, "rev-parse", BRANCH)
        self.skill = self.repo / SUBDIR
        self.skill.mkdir(parents=True)
        self.change("1.3.1")

    def change(self, version):
        (self.skill / "README.md").write_text(f"Skill {version}\n", encoding="utf-8")
        git(self.repo, "add", SUBDIR)
        git(self.repo, "commit", "-m", f"Release {version}")

    def sync(self, version="1.3.1", **kwargs):
        # Keep simulated SHAs out of actual release logs.
        with mock.patch.object(publish, "print", create=True):
            return publish.sync(self.repo, version, str(self.gh), str(self.ge),
                                initial_gitee=self.initial, **kwargs)

    def refs(self):
        return git(self.gh, "show-ref"), git(self.ge, "show-ref")

    def verify(self, result, parent):
        gh, ge = result
        self.assertEqual(gh, git(self.repo, "rev-parse", "HEAD"))
        self.assertEqual(gh, git(self.gh, "rev-parse", BRANCH))
        self.assertEqual(ge, git(self.ge, "rev-parse", "main"))
        self.assertEqual(parent, git(self.ge, "show", "-s", "--format=%P", ge))
        self.assertEqual(git(self.gh, "rev-parse", f"{gh}:{SUBDIR}"),
                         git(self.ge, "rev-parse", f"{ge}^{{tree}}"))

    def test_first_repeat_and_next_release(self):
        first = self.sync()
        self.verify(first, self.initial)
        self.assertEqual(set(git(self.ge, "rev-list", "--all").splitlines()),
                         {self.initial, first[1]})
        refs = self.refs()
        self.assertEqual(self.sync(), first)
        self.assertEqual(self.refs(), refs)
        self.change("1.3.2")
        self.verify(self.sync("1.3.2"), first[1])

    def test_dry_run_leaves_remote_refs_untouched(self):
        refs = self.refs()
        self.sync(dry_run=True)
        self.assertEqual(self.refs(), refs)

    def test_reject_independent_gitee_change_before_either_push(self):
        self.sync()
        git(self.other, "pull", "--ff-only", "origin", "main")
        (self.other / "README.md").write_text("Independent edit\n", encoding="utf-8")
        git(self.other, "commit", "-am", "Independent change")
        git(self.other, "push", "origin", "main")
        self.change("1.3.2")
        refs = self.refs()
        with self.assertRaises(RuntimeError):
            self.sync("1.3.2")
        self.assertEqual(self.refs(), refs)

    def test_divergent_github_branch_does_not_advance_gitee(self):
        other = git(self.gh, "commit-tree", f"{self.base}^{{tree}}",
                    "-p", self.base, "-m", "Unrelated newer work")
        git(self.gh, "update-ref", f"refs/heads/{BRANCH}", other, self.base)
        refs = self.refs()
        with self.assertRaises(RuntimeError):
            self.sync()
        self.assertEqual(self.refs(), refs)

    def test_pending_change_outside_skill_stops_both_publications(self):
        (self.repo / "README.md").write_text("Another project\n", encoding="utf-8")
        git(self.repo, "commit", "-am", "Unrelated change")
        refs = self.refs()
        with self.assertRaises(RuntimeError):
            self.sync()
        self.assertEqual(self.refs(), refs)

    def test_retry_after_only_gitee_advanced(self):
        first = self.sync()
        # Simulate an interrupted publish in the test bare repo, without hooks.
        git(self.gh, "update-ref", f"refs/heads/{BRANCH}", self.base, first[0])
        self.assertEqual(self.sync(), first)
        self.verify(first, self.initial)

    def test_retry_after_only_github_advanced(self):
        first = self.sync()
        self.change("1.4.0")
        git(self.repo, "push", "origin", BRANCH)
        current = git(self.gh, "rev-parse", BRANCH)
        left = self.refs()
        _, proposed = self.sync("1.4.0", plan_only=True)
        self.assertEqual(self.refs(), left)
        self.assertEqual(git(self.repo, "rev-parse", "refs/policy-mirror/base"), first[1])
        self.assertEqual(git(self.repo, "rev-parse", "refs/policy-mirror/ready"), proposed)
        self.assertEqual(git(self.repo, "show", "-s", "--format=%P", proposed), first[1])
        result = self.sync("1.4.0", mirror_only=True)
        self.verify(result, first[1])
        self.assertEqual(current, result[0])
        self.assertEqual(self.sync("1.4.0", mirror_only=True), result)

    def test_mirror_cannot_publish_unpushed_work(self):
        before = self.refs()
        for kw in ({"plan_only": True}, {"mirror_only": True}):
            with self.assertRaises(RuntimeError):
                self.sync(**kw)
        self.assertEqual(self.refs(), before)

    def test_immutable_history(self):
        def show(repo, *args):
            if args[0] == "show":
                return '{"version":"1.3.1"}' if ":" + SUBDIR not in args[-1] else current
            return "100644 blob " + ("b" if changed and SUBDIR in args[-1] else "a")*40 + "\tarchived.zip"
        current = '{"version":"1.4.0"}'
        changed = False
        with mock.patch.object(publish, "git", side_effect=show):
            publish.validate_history(self.repo, "old", "new")
            changed = True
            with self.assertRaisesRegex(RuntimeError, "改写"):
                publish.validate_history(self.repo, "old", "new")
            changed = False
            for current in ('{"version":"1.3.0"}', '{"version":"1.3.1","size":42}'):
                with self.assertRaises(RuntimeError):
                    publish.validate_history(self.repo, "old", "new")

    def test_committed_bytes_and_source_agree(self):
        info = publish.package_info()
        self.assertTrue(info["version"])
        read_original = Path.read_bytes
        for suffix in ("scripts/batch.py", "/install-" + info["version"] + ".py",
                       "/low-altitude-policy-" + info["version"] + ".zip"):
            def altered(path):
                body = read_original(path)
                return body + b"# changed" if path.as_posix().endswith(suffix) else body
            with mock.patch.object(Path, "read_bytes", altered):
                with self.assertRaises((RuntimeError, ValueError)):
                    publish.package_info()
