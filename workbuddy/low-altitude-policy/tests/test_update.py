"""Offline updater regression tests. Run after building release.json and the ZIP."""
import base64
import hashlib
import importlib.util
import io
import json
from pathlib import Path
import re
import tempfile
import unittest
from unittest import mock
import urllib.error
import zipfile


ROOT = Path(__file__).resolve().parents[1]
NAME = "low-altitude-policy"
TASK_MARKER = "<!-- POLICY_TASK -->"
NEW_TASK_TEXT = "Synthetic instruction for the next patch only."
API = "https://gitee.com/api/v5/repos/Flanker/low-altitude-policy/contents/"
RAW_PATH = "/Flanker/low-altitude-policy/raw/main/"
RAW = "https://gitee.com" + RAW_PATH
SIGNED = "https://raw.giteeusercontent.com" + RAW_PATH
SOURCE = ROOT / "src" / NAME / "scripts" / "update_skill.py"
SPEC = importlib.util.spec_from_file_location("update_skill", SOURCE)
updater = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(updater)


def sha(data):
    return hashlib.sha256(data).hexdigest()


def contents(path, body):
    return dict(type="file", path=path, size=len(body), encoding="base64",
                content=base64.b64encode(body).decode("ascii"))


def response(url, body):
    result = io.BytesIO(body)
    result.status = 200
    result.geturl = lambda: url
    return result


def redirect(url, location):
    return urllib.error.HTTPError(url, 302, "Found", {"Location": location}, io.BytesIO())


def pack(files):
    stream = io.BytesIO()
    with zipfile.ZipFile(stream, "w", zipfile.ZIP_DEFLATED) as output:
        for path, content in sorted(files.items()):
            output.writestr(NAME + "/" + path, content)
    return stream.getvalue()


def next_package(files, version):
    """Build a patch with distinguishable task instructions and a matching inventory."""
    major, minor, patch = version.split(".")
    new = f"{major}.{minor}.{int(patch) + 1}"
    updated = files.copy()
    skill = updated["SKILL.md"].decode("utf-8")
    skill, replacements = re.subn(
        r"^version:[^\n]*", f'version: "{new}"', skill, flags=re.MULTILINE
    )
    if replacements != 1:
        raise ValueError("Expected exactly one version field")
    updated["SKILL.md"] = (skill.rstrip() + "\n\n" + NEW_TASK_TEXT + "\n").encode("utf-8")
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

    def serve_release(self, *, newer=False, checksum=None, archive=None):
        """Respond to read-only requests in memory and record the resources requested."""
        meta = self.release.copy()
        blob = self.new if newer else self.original
        if newer:
            meta.update(version=self.new_version, sha256=sha(blob), size=len(blob))
        if checksum is not None:
            meta["sha256"] = checksum
        package = f"dist/{NAME}-{meta['version']}.zip"
        resources = {
            "release.json": json.dumps(meta).encode("utf-8"),
            package: blob if archive is None else archive,
        }
        endpoints = {API + path + "?ref=main": path for path in resources}
        requested = []

        def respond(req, timeout):
            self.assertGreater(timeout, 0)
            self.assertEqual(req.get_method(), "GET")
            self.assertIsNone(req.data)
            self.assertFalse(req.has_header("Authorization"))
            self.assertIn(req.full_url, endpoints)
            key = endpoints[req.full_url]
            requested.append(key)
            return response(req.full_url, json.dumps(contents(key, resources[key])).encode())

        self.opener.open.side_effect = respond
        return requested

    def assert_active(self, result, status, version):
        self.assertEqual(result["status"], status)
        self.assertEqual(result["active_version"], version)
        self.assertEqual(updater.inventory(self.live)[0], version)
        skill = (self.live / "SKILL.md").read_text(encoding="utf-8-sig")
        self.assertEqual(skill.count(TASK_MARKER), 1)
        body = skill.partition(TASK_MARKER)[2].strip()
        self.assertTrue(body)
        self.assertEqual(result["instructions"].strip(), body)
        self.assertNotIn(TASK_MARKER, body)
        self.assertNotIn("update_skill.py preflight", body)
        self.assertEqual(NEW_TASK_TEXT in body, version == self.new_version)

    def test_preflight_checks_each_task_and_downloads_only_for_upgrade(self):
        self.install()
        requests = self.serve_release()
        for _ in range(2):
            self.assert_active(updater.execute("preflight", self.home), "current", self.version)
        self.assertEqual(requests, ["release.json", "release.json"])
        data = self.live / updater.LOCAL
        data.write_bytes(b'{"synthetic":7}')
        requests = self.serve_release(newer=True)
        self.assert_active(updater.execute("preflight", self.home), "updated", self.new_version)
        self.assertEqual(data.read_bytes(), b'{"synthetic":7}')
        self.assert_active(updater.execute("preflight", self.home), "current", self.new_version)
        self.assertEqual(requests, [
            "release.json", f"dist/{NAME}-{self.new_version}.zip", "release.json"
        ])

    def test_preflight_local_newer_skips_download(self):
        self.install(self.new)
        requests = self.serve_release()
        self.assert_active(updater.execute("preflight", self.home), "local_newer", self.new_version)
        self.assertEqual(requests, ["release.json"])

    def test_preflight_offline_does_not_request_release(self):
        self.install()
        result = updater.execute("preflight", self.home, offline=True)
        self.assert_active(result, "offline", self.version)
        self.opener.open.assert_not_called()

    def test_preflight_network_failure_uses_verified_local_instructions(self):
        self.install()
        before = updater.fingerprint(self.live)
        self.opener.open.side_effect = OSError("Simulated network failure")
        self.assert_active(updater.execute("preflight", self.home), "unavailable", self.version)
        self.assertEqual(self.opener.open.call_count, 2)
        urls = [call.args[0].full_url for call in self.opener.open.call_args_list]
        self.assertEqual(urls, [API + "release.json?ref=main", RAW + "release.json"])
        self.assertEqual(updater.fingerprint(self.live), before)

    def test_preflight_rejects_locally_changed_instructions_even_when_offline(self):
        self.install()
        skill = self.live / "SKILL.md"
        skill.write_bytes(skill.read_bytes() + b"\nLocal customization\n")
        before = updater.fingerprint(self.live)
        self.opener.open.side_effect = OSError("Simulated network failure")
        for options in ({}, {"offline": True}):
            with self.subTest(options=options), self.assertRaises(ValueError):
                updater.execute("preflight", self.home, **options)
            self.assertEqual(updater.fingerprint(self.live), before)

    def test_preflight_rejects_untrusted_release_without_silent_fallback(self):
        self.install()
        before = updater.fingerprint(self.live)
        modified = self.new[:-1] + bytes([self.new[-1] ^ 1])
        for label, options in (("malformed digest", {"checksum": "not-a-digest"}),
                               ("wrong digest", {"checksum": "0" * 64}),
                               ("changed ZIP", {"archive": modified})):
            with self.subTest(reason=label):
                self.serve_release(newer=True, **options)
                with self.assertRaises(ValueError):
                    updater.execute("preflight", self.home)
                self.assertEqual(updater.fingerprint(self.live), before)

    def test_preflight_respects_rollback_until_explicit_update(self):
        self.install()
        self.serve_release(newer=True)
        self.assert_active(updater.execute("preflight", self.home), "updated", self.new_version)
        data = self.live / updater.LOCAL
        data.write_bytes(b'{"synthetic":8}')
        self.assertEqual(updater.execute("rollback", self.home)["installed"], self.version)
        requests = self.serve_release(newer=True)
        for _ in range(2):
            self.assert_active(updater.execute("preflight", self.home), "held", self.version)
        self.assertEqual(requests, ["release.json", "release.json"])
        self.assertEqual(updater.execute("update", self.home)["status"], "updated")
        self.assert_active(updater.execute("preflight", self.home), "current", self.new_version)
        self.assertEqual(requests.count(f"dist/{NAME}-{self.new_version}.zip"), 1)
        self.assertEqual(data.read_bytes(), b'{"synthetic":8}')

    def test_install_and_repeat(self):
        self.assertEqual(updater.execute("status", self.home)["status"], "not_installed")
        result = self.install()
        self.assertEqual(result["status"], "installed")
        self.assertEqual(result["installed"], self.version)
        self.assertFalse((self.live / updater.LOCAL).exists())
        self.assertEqual(updater.inventory(self.live), (self.version, set()))
        self.assertEqual(self.install()["status"], "current")
        self.assertFalse(any(p.is_dir() for p in self.backups.iterdir()))

    def test_public_download_with_raw_fallback(self):
        files = {"release.json": self.metadata, "dist/" + self.archive_name: self.original}
        suffix = "?signature=test_value-1%3D"
        responses = {SIGNED + key + suffix: value for key, value in files.items()}
        requested = []

        def respond(req, timeout):
            self.assertGreater(timeout, 0)
            self.assertEqual(req.get_method(), "GET")
            self.assertIsNone(req.data)
            self.assertFalse(req.has_header("Authorization"))
            url = req.full_url
            requested.append(url)
            if url.startswith(API):
                self.assertIn(url, [API + key + "?ref=main" for key in files])
                raise OSError("Simulated unavailable API endpoint")
            if url.startswith(RAW):
                key = url.removeprefix(RAW)
                self.assertIn(key, files)
                raise redirect(url, SIGNED + key + suffix)
            self.assertIn(url, responses)
            return response(url, responses[url])

        self.opener.open.side_effect = respond
        self.assertEqual(updater.execute("check", self.home)["status"], "available")
        self.assertFalse(self.live.exists())
        self.assertEqual(updater.execute("update", self.home)["status"], "installed")
        self.assertEqual(updater.execute("update", self.home)["status"], "current")
        for key, expected in (("release.json", 3), ("dist/" + self.archive_name, 1)):
            self.assertEqual(requested.count(API + key + "?ref=main"), expected)
            self.assertEqual(requested.count(RAW + key), expected)
            self.assertEqual(requested.count(SIGNED + key + suffix), expected)

    def test_direct_raw_and_api_integrity_checks(self):
        raw = RAW + "release.json"
        api = API + "release.json?ref=main"
        self.opener.open.side_effect = [OSError(), response(raw, self.metadata)]
        self.assertEqual(updater.latest(), self.release)
        data = contents("release.json", self.metadata)
        for change in ({"path": "other/release.json"}, {"encoding": "raw"}, {"type": "dir"},
                       {"size": 16385}, {"size": True}, {"size": len(self.metadata) + 1},
                       {"content": data["content"] + "!"}, {"content": None}):
            with self.subTest(change=change):
                self.opener.open.side_effect = [response(api, json.dumps(data | change).encode())]
                with self.assertRaises(ValueError):
                    updater.latest()
        self.opener.open.side_effect = [response(api, b"x" * 40000)]
        with self.assertRaisesRegex(ValueError, "过大"):
            updater.latest()

    def test_reject_unexpected_redirects_and_avoid_logging_signature(self):
        raw = RAW + "release.json"
        api = API + "release.json?ref=main"
        signed = SIGNED + "release.json?signature=temporary"
        for invalid in (signed.replace("https:", "http:"),
                        signed.replace(".com/", ".com.invalid/"),
                        signed.replace(".com/", ".com:444/"),
                        signed.replace("https://", "https://user@"),
                        signed.replace("/main/", "/other/"),
                        signed.replace("release.json", "other.json"),
                        signed.split("?")[0], signed + "&foo=1", signed + "#anchor"):
            with self.subTest(invalid=invalid):
                self.opener.open.side_effect = [OSError(), redirect(raw, invalid)]
                with self.assertRaisesRegex(ValueError, "跳转"):
                    updater.latest()
        for attempts in ([redirect(api, signed)],
                         [OSError(), redirect(raw, signed), redirect(signed, signed)]):
            self.opener.open.side_effect = attempts
            with self.assertRaisesRegex(ValueError, "跳转"):
                updater.latest()
        self.opener.open.side_effect = [OSError(), redirect(raw, signed), OSError(signed)]
        with self.assertRaises(updater.Unavailable) as caught:
            updater.latest()
        self.assertNotIn("temporary", str(caught.exception))

    def test_reject_non_release_paths_before_request(self):
        for path in ("../release.json", "README.md", "dist/other-1.0.0.zip",
                     "dist/low-altitude-policy-1.0.0.zip?ref=other"):
            with self.subTest(path=path), self.assertRaises(ValueError):
                updater.get(path, 256)
        self.opener.open.assert_not_called()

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

    def test_second_rollback_does_not_install_a_higher_version(self):
        self.install()
        self.install(self.new)
        updater.execute("rollback", self.home)
        with self.assertRaises(ValueError):
            updater.execute("rollback", self.home)
        self.assertEqual(updater.inventory(self.live)[0], self.version)

    def test_interrupted_bad_live_is_preserved_during_recovery(self):
        self.install()
        result = self.install(self.new)
        (self.backups / ".pending").write_text(Path(result["backup"]).name, encoding="ascii")
        (self.live / "SKILL.md").write_bytes(b"incomplete")
        result = updater.execute("recover", self.home)
        self.assertEqual(result["installed"], self.version)
        self.assertEqual((Path(result["preserved"]) / "SKILL.md").read_bytes(), b"incomplete")
        self.assertEqual(updater.inventory(self.live)[0], self.version)

    def test_preflight_rejects_new_release_without_task_instructions(self):
        self.install()
        with zipfile.ZipFile(io.BytesIO(self.new)) as archive:
            files = {key.split("/", 1)[1]: archive.read(key) for key in archive.namelist()}
        files["SKILL.md"] = files["SKILL.md"].replace(TASK_MARKER.encode(), b"")
        index = json.loads(files[updater.INVENTORY])
        index["files"]["SKILL.md"] = sha(files["SKILL.md"])
        files[updater.INVENTORY] = json.dumps(index).encode()
        self.new = pack(files)
        self.serve_release(newer=True)
        with self.assertRaisesRegex(ValueError, "正文标记"):
            updater.execute("preflight", self.home)
        self.assertEqual(updater.inventory(self.live)[0], self.version)


if __name__ == "__main__":
    unittest.main()
