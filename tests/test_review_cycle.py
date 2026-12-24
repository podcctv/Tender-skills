"""Synthetic stage-limited tender reviews and correction rounds."""
import hashlib
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

SCRIPT = Path(__file__).resolve().parents[1] / "skills/cn-government-procurement-bid-format/scripts/review_cycle.py"


class IndependentReview(unittest.TestCase):
    def setUp(self):
        d = tempfile.TemporaryDirectory()
        self.addCleanup(d.cleanup)
        self.base = Path(d.name)
        self.root = self.base / "files"
        self.root.mkdir()
        self.file = self.root / "tech.txt"
        self.file.write_bytes(b"quantity 5")
        self.data = {"project": "P", "package": "A", "baseline": "V1", "stage": "技术",
                     "authors": ["Author"], "slots": ["技术"],
                     "files": [{"file": "tech.txt", "slot": "技术"}, {"file": "quote.txt", "slot": "价格"}],
                     "tasks": [{"id": "T1", "source": "规范第1条"}]}
        self.record = {"id": "T1", "by": "乙", "result": "pass", "reason": "实际条款一致",
                       "file": "tech.txt", "at": "第1行", "snapshot": self.snapshot()}
        self.data["reviews"] = [self.record]

    def check(self, status=0, brief=False):
        ledger = self.base / "review.json"
        ledger.write_text(json.dumps(self.data), encoding="utf-8")
        cmd = [sys.executable, str(SCRIPT), str(ledger), "--root", str(self.root)]
        res = subprocess.run(cmd + (["--brief"] if brief else []), capture_output=True,
                             text=True, encoding="utf-8")
        self.assertEqual(status, res.returncode, res.stderr + res.stdout)
        return json.loads(res.stdout) if status != 2 else None

    def snapshot(self):
        return self.check(brief=True)["tasks"][0]["snapshot"]

    def test_packet_and_scope(self):
        self.assertEqual(self.check()["issues"], [])
        packet = self.check(brief=True)
        self.assertEqual(packet["files"][0]["sha256"], hashlib.sha256(self.file.read_bytes()).hexdigest())
        for text in ("实际条款一致", "Author", "quote.txt", "乙"):
            self.assertNotIn(text, str(packet))
        self.record["file"] = "quote.txt"
        self.assertIn("不可见", str(self.check(1)["issues"]))

    def test_blindness_and_missing_item(self):
        self.record["by"] = "ＡＵthor "
        self.data["tasks"].append({"id": "T2", "source": "规范第2条"})
        findings = str(self.check(1)["issues"])
        self.assertIn("人员重合", findings)
        self.assertIn("T2 未评", findings)

    def test_change_in_scope_or_artifact(self):
        first = self.snapshot()
        for field in ("package", "baseline", "project", "stage"):
            old = self.data[field]
            self.data[field] = "new"
            self.assertIn("旧复核无效", str(self.check(1)["issues"]))
            self.data[field] = old
        self.file.write_bytes(b"quantity 6")
        self.assertNotEqual(self.snapshot(), first)
        self.assertIn("旧复核无效", str(self.check(1)["issues"]))
        self.file.write_bytes(b"")
        self.assertIsNone(self.check(1, True)["tasks"][0]["snapshot"])
        self.file.unlink()
        self.assertIn("缺件", str(self.check(1)["issues"]))

    def test_correct_and_reopen(self):
        self.record.update(result="revise", reason="少报一件", impact="核对偏差和履约数量")
        self.check(1)
        passed = dict(self.record, result="pass", at="第2行", reason="核对新版数量相符")
        self.data["reviews"].append(passed)
        self.check(1)
        passed["fix"] = {"by": "丙", "basis": "规范第1条", "action": "改为六件"}
        self.check(1)
        self.file.write_bytes(b"new\nquantity 6")
        passed["snapshot"] = self.snapshot()
        self.assertEqual(self.check()["tasks"][0]["rounds"], 2)
        passed["by"] = "丙"
        self.check(1)
        passed["by"] = "乙"
        del passed["fix"]
        self.assertIn("未闭合", str(self.check(1)["issues"]))
        passed["result"] = "pending"
        self.check(1)

    def test_pending_correction_requires_same_revision_recheck(self):
        self.record.update(result="revise", reason="少报一件", impact="数量")
        self.file.write_bytes(b"quantity 6")
        correction = dict(self.record, by="Author", result="pending", snapshot=self.snapshot(),
                          fix={"by": "Author", "basis": "清单", "action": "修订数量"})
        self.data["reviews"].append(correction)
        self.check(1)
        self.file.write_bytes(b"quantity 7")
        passed = dict(self.record, by="乙", result="pass", snapshot=self.snapshot(), reason="清点后相符")
        self.data["reviews"].append(passed)
        self.check(1)
        passed["fix"] = dict(correction["fix"], action="按新清单更新数量")
        self.check()
        passed["reason"] = "待复验"
        self.assertIn("未核", str(self.check(1)["issues"]))

    def test_two_issues_and_recheck_after_new_artifact(self):
        self.record.update(result="revise", reason="数量短缺", impact="供货不足")
        r2 = dict(self.record, reason="缺失保修期限", impact="服务内容未答复")
        self.data["reviews"].append(r2)
        self.file.write_bytes(b"quantity 6, warranty 2 years")
        passed = dict(self.record, result="pass", reason="数量相符", snapshot=self.snapshot(),
                      fix={"by": "丙", "basis": "清单", "action": "改为六件"})
        self.data["reviews"].append(passed)
        self.assertEqual(len(self.check(1)["tasks"][0]["outstanding"]), 2)
        self.record["issue"] = passed["issue"] = "A"
        r2["issue"] = "B"
        self.assertEqual(self.check(1)["tasks"][0]["outstanding"], ["B"])
        passed2 = dict(passed, issue="B", reason="期限相符",
                       fix={"by": "丙", "basis": "合同", "action": "补充保修期限"})
        self.data["reviews"].append(passed2)
        self.assertEqual(self.check()["tasks"][0]["outstanding"], [])
        self.file.write_bytes(b"quantity 6, warranty 2 years.")
        recheck = dict(passed, snapshot=self.snapshot())
        del recheck["fix"]
        self.data["reviews"].append(recheck)
        self.assertEqual(self.check(1)["tasks"][0]["outstanding"], ["B"])
        self.data["reviews"].append(dict(recheck, issue="B", reason="期限相符"))
        self.check()

    def test_defects_in_earlier_rounds_stay_visible(self):
        self.record.update(result="revise", reason="数量短缺", impact="供货不足")
        self.file.write_bytes(b"quantity 6")
        passed = dict(self.record, result="pass", reason="数量相符", snapshot=self.snapshot(),
                      fix={"by": "丙", "basis": "清单", "action": "改为六件"})
        self.data["reviews"].append(passed)
        for obj, name, invalid in [(self.record, "file", "quote.txt"), (self.record, "by", "Author"),
                                   (self.record, "reason", "待核"), (self.record, "impact", "待定"),
                                   (passed["fix"], "action", "待核"), (passed["fix"], "basis", "待核")]:
            with self.subTest(field=name):
                old = obj[name]
                obj[name] = invalid
                self.assertEqual(self.check(1)["tasks"][0]["outstanding"], ["#1"])
                obj[name] = old
        self.check()

    def test_duplicate_json_key(self):
        path = self.base / "bad.json"
        path.write_text('{"tasks":[{"id":"Q1","id":"Q2"}]}', encoding="utf-8")
        res = subprocess.run([sys.executable, str(SCRIPT), str(path), "--root", str(self.root)],
                             capture_output=True, text=True, encoding="utf-8")
        self.assertEqual(res.returncode, 2)
        self.assertIn("字段重复", res.stderr)

    def test_pending_is_not_a_conclusion(self):
        for value in ("暂待核实", "仍未审", "尚未确认", "有待核实"):
            self.record["reason"] = value
            self.assertIn("未核", str(self.check(1)["issues"]))

    def test_bad_input_and_paths(self):
        self.record["result"] = "okay"
        self.check(2)
        self.record["result"] = "pass"
        self.data["files"][0]["file"] = "../other.txt"
        self.check(2, True)
        self.data["files"][0]["file"] = "tech.txt"
        self.data["tasks"].append(self.data["tasks"][0])
        self.check(2)
