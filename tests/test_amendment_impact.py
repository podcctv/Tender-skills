"""Synthetic amendment records, separated by package and baseline."""
from copy import deepcopy
import json
from pathlib import Path
import re
import subprocess
import sys
import tempfile
import unittest


ROOT = Path(__file__).resolve().parents[1] / "skills/cn-government-procurement-bid-format"
SCRIPT = ROOT / "scripts/amendment_impact.py"
EXAMPLE = re.findall(r"```json\n([\s\S]+?)\n```",
                     (ROOT / "references/amendment-impact.md").read_text(encoding="utf-8"))[0]


class Amendment(unittest.TestCase):
    def setUp(self):
        work = tempfile.TemporaryDirectory()
        self.addCleanup(work.cleanup)
        self.file = Path(work.name) / "a.json"
        self.data = json.loads(EXAMPLE)

    def check(self, status=1, bound=False):
        raw = json.dumps(self.data, ensure_ascii=False)
        self.file.write_text(raw, encoding="utf-8")
        args = ["--root", str(self.file.parent)] if bound else []
        p = subprocess.run([sys.executable, str(SCRIPT), str(self.file), *args],
                           capture_output=True, text=True, encoding="utf-8")
        self.assertEqual(p.returncode, status, p.stderr + p.stdout[:500])
        self.assertEqual(self.file.read_text(encoding="utf-8"), raw)
        if status != 2:
            return json.loads(p.stdout)
        self.assertNotIn("Traceback", p.stderr)

    def test_branch_join_and_recheck(self):
        result = self.check()
        expected = ["配置", "报价", "验收", "合稿", "签前检查"]
        self.assertEqual(result["reopen"], expected)
        for n in (2, 1, 1, 1):
            ready = [t for t in result["tasks"] if t["ticket"] and t["id"] in result["reopen"]]
            self.assertEqual(len(ready), n)
            for t in ready:
                self.data.setdefault("reviews", []).append(dict(
                    id=t["id"], ticket=t["ticket"], reviewer="复核岗", action="核行数", location="表一"))
            result = self.check(int(len(self.data["reviews"]) < 5))
        self.assertEqual(result["impacted"], expected)
        self.assertEqual(result["reopen"], [])
        self.assertEqual(result["issues"], [])
        self.data["reviews"][1]["location"] = "表二"
        self.assertEqual(self.check()["reopen"], ["合稿", "签前检查"])
        self.data["new"][0]["text"] = "4台"
        self.assertEqual(self.check()["reopen"], expected)

    def test_add_missing_or_explicit_delete(self):
        old = self.data["old"][0]
        self.data["new"] = [dict(old, id="B", source="增补")]
        r = self.check()
        self.assertEqual(r["unmapped"], ["B"])
        self.assertIn("删除未证实", r["changes"]["N"]["kind"])
        self.assertIsNone(r["tasks"][0]["ticket"])
        self.data["new"].append(dict(old, status="withdrawn", source="更正二", text="撤销"))
        r = self.check()
        self.assertEqual(r["changes"]["N"]["kind"], "撤销")
        self.assertTrue(r["tasks"][0]["ticket"])

    def test_other_package_and_independent_work(self):
        a = self.data["old"][0]
        for k in ("old", "new"):
            self.data[k].extend([dict(a, id="M"), dict(a, id="B", text=k, packages=["B"])])
        self.data["tasks"].append(dict(id="其他章", refs=["M"]))
        r = self.check()
        self.assertEqual(list(r["changes"]), ["N"])
        self.assertNotIn("其他章", r["impacted"])
        self.data["new"][0] = dict(a)
        self.assertFalse(self.check(0)["changes"])

    def test_scope_and_conflict(self):
        self.data["old"][0]["packages"] = ["*"]
        self.data["new"][0]["packages"] = ["B"]
        r = self.check()
        self.assertEqual(r["changes"]["N"]["kind"], "移出本包")
        for status in ("pending", "conflict", "withdrawn"):
            self.data["new"][0].update(status=status, packages=["B"])
            self.assertFalse(self.check(0)["reopen"])
            self.data["new"][0].update(packages=["A"])
            self.assertEqual(bool(self.check()["tasks"][0]["ticket"]), status == "withdrawn")

    def test_partial_amendment_and_unlisted_old_rows(self):
        old = self.data["old"]
        old[0]["packages"] = ["A", "B"]
        old.append(dict(old[0], id="U"))
        self.data["patch"] = {"package": "A", "ids": ["N"]}
        self.data["package"] = "B"
        self.assertEqual(self.check(0)["impacted"], [])
        self.data["package"] = "A"
        self.assertEqual(list(self.check()["changes"]), ["N"])
        self.data["patch"]["ids"] += ["U", "X"]
        self.assertEqual(self.check()["unmapped"], ["U", "X"])
        self.data["patch"]["ids"] = ["U"]
        self.check(2)

    def test_file_change_reopens_dependents(self):
        self.data["tasks"] = [{"id": "T", "refs": ["N"], "files": ["技术册.txt"]},
                              {"id": "S", "after": ["T"]}]
        self.check(2)
        self.assertIsNone(self.check(bound=True)["tasks"][0]["ticket"])
        path = self.file.parent / "技术册.txt"
        path.write_text("3台", encoding="utf-8")
        r = self.check(bound=True)
        for i in range(2):
            t = r["tasks"][i]
            self.data.setdefault("reviews", []).append(dict(
                id=t["id"], ticket=t["ticket"], reviewer="复验岗", action="改量", location="表一"))
            r = self.check(1-i, bound=True)
        self.assertEqual(r["unbound"], ["S"])
        self.assertIn("未绑定实件", r["tasks"][1]["state"])
        path.write_text("2台", encoding="utf-8")
        reopened = self.check(bound=True)
        self.assertEqual(reopened["reopen"], ["T", "S"])
        self.assertIsNone(reopened["tasks"][1]["ticket"])
        path.write_bytes(b"")
        self.assertIsNone(self.check(bound=True)["tasks"][0]["ticket"])
        self.data["tasks"][0]["files"] = ["../技术册.txt"]
        self.check(2, bound=True)

    def test_invalid_records(self):
        original = deepcopy(self.data)
        for patch in ({"tasks": [{"id": "x", "after": ["x"]}]},
                      {"tasks": [{"id": "x", "refs": ["Y"]}]},
                      {"tasks": [{"id": "x", "after": ["y"]}]},
                      {"baseline": "v1"}, {"package": "*"},
                      {"new": original["new"] * 2},
                      {"new": [dict(original["new"][0], packages=[])]}):
            self.data = dict(original, **patch)
            self.check(2)


if __name__ == "__main__":
    unittest.main()
