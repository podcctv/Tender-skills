"""Synthetic enterprise records, product evidence and historical method reuse."""
import hashlib
import json
from pathlib import Path
import re
import subprocess
import sys
import tempfile
import unittest

SKILL = Path(__file__).resolve().parents[1] / "skills/tender-bid-writer"
SCRIPT = SKILL / "scripts/source_library.py"


class SourceLibrary(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.base = Path(temp.name)
        self.root = self.base / "private"
        self.root.mkdir()
        self.file = self.root / "cert.txt"
        self.file.write_bytes(b"abc")
        self.context = {"project": "P", "package": "B", "baseline": "R1"}
        self.grant = dict(self.context, purpose="资格", verified=True)
        self.need = dict(id="N", type="enterprise", subject="甲", kind="证书", purpose="资格")
        self.source = dict(id="E", type="enterprise", subject="甲", kind="证书", path="cert.txt",
                           sha256=hashlib.sha256(b"abc").hexdigest(), valid_from="2025-01-01",
                           valid_until="2027-12-31", version="V1", grants=[self.grant])
        self.data = dict(self.context, as_of="2026-12-24", needs=[self.need], sources=[self.source])

    def check(self, code=0, catalog=False):
        data = self.data.copy()
        args = [sys.executable, str(SCRIPT), str(self.base / "manifest.json"), "--root", str(self.root)]
        if catalog:
            external = self.base / "catalog.json"
            external.write_text(json.dumps(data.pop("sources")), encoding="utf-8")
            args.extend(["--catalog", str(external)])
        (self.base / "manifest.json").write_text(json.dumps(data), encoding="utf-8")
        res = subprocess.run(args, text=True, capture_output=True, encoding="utf-8")
        self.assertEqual(res.returncode, code, res.stderr + res.stdout[:420])
        return json.loads(res.stdout) if code != 2 else {}

    def test_new_changed_missing_and_separate_catalog(self):
        del self.source["sha256"]
        self.source["sha256"] = self.check(1)["index"][0]["sha256"]
        self.assertEqual(self.check(catalog=True)["matches"][0]["candidates"], ["E"])
        self.file.write_bytes(b"changed")
        self.assertIn("文件已变更", str(self.check(1)))
        self.file.unlink()
        self.assertNotIn("sha256", self.check(1)["index"][0])
        self.data["sources"] = []
        self.assertEqual(self.check(1)["issues"], ["N"])

    def test_approval_and_date_range(self):
        for key in ("project", "package", "baseline", "purpose", "verified"):
            with self.subTest(key=key):
                self.source["grants"] = [dict(self.grant, **{key: None if key == "verified" else "X"})]
                self.assertIn("授权", str(self.check(1)))
        self.source["grants"] = [self.grant]
        self.source["valid_until"] = self.data["as_of"]
        self.check()
        self.data["through"] = "2027-01-01"
        self.assertIn("未覆盖", str(self.check(1)))
        for expiry in ("2026-12-23", None):
            self.source["valid_until"] = expiry
            self.check(1)
        self.source["valid_until"] = "open"
        self.check()
        self.source["valid_from"] = "2027-02-11"
        self.assertIn("尚未生效", str(self.check(1)))

    def test_product_exact_versions_and_supersession(self):
        for row in (self.need, self.source):
            row.update(type="product", kind="原厂规格表", model="M2", config="带盒")
        self.check()
        for key in ("subject", "kind", "model", "config", "version"):
            self.data["needs"] = [dict(self.need, **{key: "其他"})]
            self.check(1)
        self.data["needs"] = [self.need]
        second = dict(self.source, id="E2", version="V2")
        self.data["sources"].append(second)
        self.assertIn("不唯一", str(self.check(1)))
        self.source["replaced_by"] = "E2"
        out = self.check()
        self.assertEqual(out["matches"][0]["candidates"], ["E2"])
        self.assertIn("已被替代", str(out))
        second["replaced_by"] = "E"
        self.check(2)

    def test_history_isolation(self):
        for row in (self.need, self.source):
            row.update(type="history", kind="例行服务", scenario="旧客户的设备返修")
        self.file.write_text("旧客户承诺两小时内到场", encoding="utf-8")
        self.source.update(sha256=hashlib.sha256(self.file.read_bytes()).hexdigest(),
                           steps=["record", "repair", "retest"])
        out = self.check()
        self.assertEqual(out["matches"][0]["仅供方法参考"], ["登记", "处置", "复测"])
        self.assertNotIn("旧客户", str(out))
        self.assertNotIn("cert.txt", str(out))
        self.need["type"] = "enterprise"
        del self.need["scenario"]
        self.assertFalse(self.check(1)["matches"][0]["candidates"])
        self.source["steps"] = ["承诺两小时"]
        self.check(2)

    def test_invalid_fields_paths_and_unknowns(self):
        for name in ("../cert.txt", "/tmp/file", "C:/file", "x//file", "x\\file"):
            self.source["path"] = name
            self.check(2)
        self.source["path"] = "cert.txt"
        self.source["grants"] = [self.grant, self.grant]
        self.check(2)
        self.source["grants"] = [self.grant]
        self.grant["verified"] = "true"
        self.check(2)
        self.grant["verified"] = True
        self.data["sources"].append(self.source)
        self.check(2)

    def test_documented_sample(self):
        text = (SKILL / "references/source-library.md").read_text(encoding="utf-8")
        self.data = json.loads(re.findall(r"```json\n(.*?)\n```", text, re.S)[0])
        self.check()
