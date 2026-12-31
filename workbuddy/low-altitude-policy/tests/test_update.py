"""Offline updater regression tests. Run after building release.json and the ZIP."""
import hashlib
import importlib.util
import io
import json
from pathlib import Path
import re
import tempfile
import unittest
from unittest import mock
import zipfile


ROOT = Path(__file__).resolve().parents[1]
NAME = "low-altitude-policy"
SOURCE = ROOT / "src" / NAME / "scripts" / "update_skill.py"
SPEC = importlib.util.spec_from_file_location("update_skill", SOURCE)
updater = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(updater)


def sha(data):
    return hashlib.sha256(data).hexdigest()


def pack(files):
    stream = io.BytesIO()
    with zipfile.ZipFile(stream, "w", zipfile.ZIP_DEFLATED) as output:
        for path, content in sorted(files.items()):
            output.writestr(NAME + "/" + path, content)
    return stream.getvalue()


def next_package(files, version):
    """Change only the patch version and the corresponding public inventory."""
    major, minor, patch = version.split(".")
    new = f"{major}.{minor}.{int(patch) + 1}"
    updated = files.copy()
    skill = updated["SKILL.md"].decode("utf-8")
    skill, replacements = re.subn(
        r"^version:[^\n]*", f'version: "{new}"', skill, flags=re.MULTILINE
    )
    if replacements != 1:
        raise ValueError("Expected exactly one version field")
    updated["SKILL.md"] = skill.encode("utf-8")
    index = json.loads(files[updater.INVENTORY])
    index["version"] = new
    index["files"]["SKILL.md"] = sha(updated["SKILL.md"].replace(b"\r\n", b"\n"))
    updated[updater.INVENTORY] = json.dumps(index).encode("utf-8")
    return new, pack(updated)


class UpdateTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.metadata = (ROOT / "release.json").read_bytes()
        cls.release = json.loads(cls.metadata)
        cls.version = cls.release["version"]
        cls.archive_name = f"{NAME}-{cls.version}.zip"
        cls.original = (ROOT / "dist" / cls.archive_name).read_bytes()
        if sha(cls.original) != cls.release["sha256"] or len(cls.original) != cls.release["size"]:
            raise ValueError("Published ZIP and release.json do not match")
        with zipfile.ZipFile(io.BytesIO(cls.original)) as archive:
            paths = archive.namelist()
            allowed = {NAME + "/" + k for k in updater.PUBLIC | {updater.INVENTORY}}
            if (len(paths) != len(allowed) or set(paths) != allowed
                    or NAME + "/references/cases-zj.json" in paths):
                raise ValueError("Unexpected public release contents")
            cls.files = {k.split("/", 1)[1]: archive.read(k) for k in paths}
        cls.new_version, cls.new = next_package(cls.files, cls.version)

    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.home = Path(temp.name) / "示例 用户"
        self.home.mkdir()
        self.live = self.home / ".workbuddy" / "skills" / NAME
        self.backups = self.home / ".workbuddy" / "skill-backups" / NAME
        network = mock.patch("urllib.request.build_opener")
        self.opener = network.start().return_value
        self.addCleanup(network.stop)
        self.opener.open.side_effect = AssertionError("Unexpected network request")

    def install(self, blob=None, expected=None):
        if blob is None:
            blob = self.original
        path = self.home / "fixture.zip"
        path.write_bytes(blob)
        return updater.execute("update", self.home, path, expected or sha(blob))

    def test_install_and_repeat(self):
        self.assertEqual(updater.execute("status", self.home)["status"], "not_installed")
        result = self.install()
        self.assertEqual(result["status"], "installed")
        self.assertEqual(result["installed"], self.version)
        self.assertFalse((self.live / updater.LOCAL).exists())
        self.assertEqual(updater.inventory(self.live), (self.version, set()))
        self.assertEqual(self.install()["status"], "current")
        self.assertFalse(any(p.is_dir() for p in self.backups.iterdir()))

    def test_public_download_with_api_fallback(self):
        repo = "podcctv/Tender-skills"
        branch = "workbuddy-low-altitude-policy"
        prefix = "workbuddy/low-altitude-policy"
        raw = f"https://raw.githubusercontent.com/{repo}/{branch}/{prefix}/"
        api = f"https://api.github.com/repos/{repo}/contents/{prefix}/"
        files = {"release.json": self.metadata, "dist/" + self.archive_name: self.original}
        responses = {api + key + "?ref=" + branch: value for key, value in files.items()}
        requested = []

        def respond(req, timeout):
            self.assertGreater(timeout, 0)
            self.assertEqual(req.get_method(), "GET")
            self.assertIsNone(req.data)
            self.assertFalse(req.has_header("Authorization"))
            url = req.full_url
            requested.append(url)
            if url.startswith(raw):
                raise OSError("Simulated unavailable raw endpoint")
            self.assertIn(url, responses)
            response = io.BytesIO(responses[url])
            response.status = 200
            response.geturl = lambda: url
            return response

        self.opener.open.side_effect = respond
        self.assertEqual(updater.execute("check", self.home)["status"], "available")
        self.assertFalse(self.live.exists())
        self.assertEqual(updater.execute("update", self.home)["status"], "installed")
        self.assertEqual(updater.execute("update", self.home)["status"], "current")
        for key, expected in (("release.json", 3), ("dist/" + self.archive_name, 1)):
            self.assertEqual(requested.count(raw + key), expected)
            self.assertEqual(requested.count(api + key + "?ref=" + branch), expected)

    def test_upgrade_and_rollback_use_current_local_data(self):
        self.install()
        cases = self.live / updater.LOCAL
        cases.write_bytes(b'{"synthetic":1}')
        memo = self.live / "notes" / "example.txt"
        memo.parent.mkdir()
        memo.write_bytes(b"first")
        result = self.install(self.new)
        self.assertEqual(result["status"], "updated")
        self.assertEqual(result["installed"], self.new_version)
        self.assertEqual(cases.read_bytes(), b'{"synthetic":1}')
        self.assertEqual(memo.read_bytes(), b"first")
        self.assertEqual((Path(result["backup"]) / updater.LOCAL).read_bytes(), cases.read_bytes())
        cases.write_bytes(b'{"synthetic":2}')
        memo.write_bytes(b"second")
        self.assertEqual(self.install()["status"], "local_newer")
        result = updater.execute("rollback", self.home)
        self.assertEqual(result["status"], "rolled_back")
        self.assertEqual(result["installed"], self.version)
        self.assertEqual(cases.read_bytes(), b'{"synthetic":2}')
        self.assertEqual(memo.read_bytes(), b"second")

    def test_bad_checksum_and_disallowed_contents(self):
        self.install()
        before = updater.fingerprint(self.live)
        with self.assertRaises(ValueError):
            self.install(self.new + b"modified", sha(self.new))
        for entry in (None, "../outside.txt", updater.LOCAL):
            with self.subTest(entry=entry):
                files = self.files.copy()
                removed = files.pop("templates/brief.md")
                if entry:
                    files[entry] = removed
                with self.assertRaises(ValueError):
                    self.install(pack(files))
                self.assertEqual(updater.fingerprint(self.live), before)
        self.assertFalse(any(self.home.rglob("outside.txt")))

    def test_locally_modified_managed_file_is_preserved(self):
        self.install()
        path = self.live / "templates" / "brief.md"
        path.write_bytes(b"local customization")
        with self.assertRaises(ValueError):
            self.install(self.new)
        self.assertEqual(path.read_bytes(), b"local customization")

    def test_post_install_failure_restores_previous_version(self):
        self.install()
        (self.live / updater.LOCAL).write_bytes(b'{"synthetic":true}')
        before = updater.fingerprint(self.live)
        smoke = updater.smoke

        def fail_after_switch(directory):
            if directory == self.live:
                self.assertEqual(updater.inventory(directory)[0], self.new_version)
                raise ValueError("Simulated post-install failure")
            smoke(directory)

        with mock.patch.object(updater, "smoke", side_effect=fail_after_switch):
            with self.assertRaisesRegex(ValueError, "Simulated post-install failure"):
                self.install(self.new)
        self.assertEqual(updater.fingerprint(self.live), before)
        self.assertFalse((self.backups / ".pending").exists())
        self.assertEqual(updater.execute("status", self.home)["local"], self.version)

    def test_interrupted_rename_can_be_recovered(self):
        self.install()
        before = updater.fingerprint(self.live)
        backup = updater.unique_backup(self.backups)
        pending = self.backups / ".pending"
        pending.write_text(backup.name, encoding="ascii")
        self.live.rename(backup)
        with self.assertRaises(ValueError):
            self.install(self.new)
        self.assertEqual(updater.execute("recover", self.home)["status"], "restored")
        self.assertFalse(pending.exists())
        self.assertEqual(updater.fingerprint(self.live), before)


if __name__ == "__main__":
    unittest.main()
