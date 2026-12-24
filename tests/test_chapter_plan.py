"""End-to-end, synthetic cases across two skills. No customer records."""
import json
from pathlib import Path
import re
import subprocess
import sys
import tempfile
import unittest
import zipfile

SKILLS = Path(__file__).resolve().parents[1] / "skills"
W = SKILLS / "tender-bid-writer"
F = SKILLS / "cn-government-procurement-bid-format"


def example(name):
    guide = (W / "references" / (name + ".md")).read_text(encoding="utf-8")
    return json.loads(re.findall(r"\x60{3}json\n([\s\S]+?)\n\x60{3}", guide)[0])


class Chapters(unittest.TestCase):
    def setUp(self):
        td = tempfile.TemporaryDirectory()
        self.addCleanup(td.cleanup)
        self.root = Path(td.name)
        self.seq = 0
        self.data = example("chapter-handoff")
        self.body = "链路恢复后按批次清点，逐条核对回执，差异项单独登记。"
        self.write("技术.txt", self.body)
        self.write("表二.txt", "按批移交确认记录")

    def write(self, file, content):
        p = self.root / file
        p.write_text(content, encoding="utf-8")
        return p

    def cli(self, script, data, *args, status=1):
        self.seq += 1
        p = self.write(f"in{self.seq}.json", json.dumps(data))
        result = subprocess.run([sys.executable, str(script), str(p), *map(str, args)], text=True,
                                encoding="utf-8", capture_output=True)
        self.assertEqual(result.returncode, status, result.stdout[:500] + result.stderr)
        self.assertNotIn("Traceback", result.stderr)
        return json.loads(result.stdout) if status != 2 else None

    def plan(self, *args, status=1):
        return self.cli(W / "scripts/chapter_plan.py", self.data, "--root", self.root, *args, status=status)

    def save(self, chapter, *args, state="ready", status=1):
        target = self.root / f"stage{self.seq}.json"
        user = {"C1": "甲", "C2": "乙"}[chapter]
        result = self.plan(*args, "--checkpoint", chapter, "--by", user,
                           "--state", state, "--note", "核第1段", "--save-as", target, status=status)
        if status != 2:
            self.data = json.loads(target.read_text(encoding="utf-8"))
        else:
            self.assertFalse(target.exists())
        return result

    def test_resume_and_selective_packet(self):
        self.assertEqual(self.plan()["next"], ["C1"])
        part = self.plan("--packet", "C1")
        self.assertNotIn("F1", part["requirements"])
        self.assertNotIn("表二.txt", str(part))
        self.assertEqual(self.save("C1", state="writing")["chapters"][0]["last_note"], "核第1段")
        self.save("C2", status=2)
        self.assertEqual(self.save("C1")["next"], ["C2"])
        self.save("C2", status=0)
        self.plan(status=0)
        self.write("技术.txt", self.body + "另附清单")
        self.assertEqual([r["state"] for r in self.plan()["chapters"]], ["reopen", "reopen"])
        self.assertEqual(self.plan()["next"], ["C1"])

    def test_format_change_and_non_overwrite(self):
        style = self.write("样式", "A")
        self.data["chapters"][0]["inputs"] = ["样式"]
        self.save("C1")
        self.save("C2", status=0)
        self.write("样式", "B")
        self.assertFalse(self.plan()["ready"])
        self.plan("--checkpoint", "C1", "--by", "乙", "--state", "writing",
                  "--note", "未完", "--save-as", "new.txt", status=2)
        target = self.write("existing.json", "old")
        self.plan("--checkpoint", "C1", "--by", "甲", "--state", "ready",
                  "--note", "已核", "--save-as", target, status=2)
        self.assertEqual(target.read_text(), "old")
        style.unlink()
        self.assertIn("缺少所列输入", str(self.plan()))

    def test_plan_validation(self):
        self.data["requirements"]["T3"] = "报价行3"
        self.assertEqual(self.plan()["unassigned"], ["T3"])
        a, b = self.data["chapters"]
        for k, v in [("file", "../a.txt"), ("file", b["file"]), ("after", ["C2"]),
                     ("after", ["unknown"]), ("answers", b["answers"])]:
            old = dict(a)
            a[k] = v
            self.plan(status=2)
            a.clear()
            a.update(old)

    def test_historical_terms_and_contents(self):
        self.data["legacy"] = {"L1": "往届客户"}
        self.write("技术.txt", "往届 客户" + self.body)
        report = self.plan()
        self.assertIn("L1", str(report))
        self.assertNotIn("往届", str(report))
        self.save("C1", status=2)
        self.write("技术.txt", self.body.replace("按批次清点", "约13套"))
        self.data["chapters"][0]["answers"]["T1"]["workload"] = "3套"
        self.assertIn("未定位 workload", str(self.plan()))

    def test_word_positions(self):
        self.data["chapters"][0]["file"] = "章.docx"
        with zipfile.ZipFile(self.root / "章.docx", "w") as z:
            z.writestr("word/document.xml",
                       '<w:document xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main">'
                       f'<w:body><w:p><w:r><w:t>{self.body}</w:t></w:r></w:p></w:body></w:document>')
        r = self.save("C1")
        self.assertIn("第1段", r["chapters"][0]["locations"]["T1"]["verify"][0])

    def test_library_and_replacement(self):
        self.data["chapters"][0]["needs"] = ["N1"]
        self.assertEqual(self.plan()["chapters"][0]["missing_proof"], ["N1"])
        cert = self.write("cert.txt", "abc")
        source = example("source-library")
        path = self.write("lib.json", json.dumps(source))
        args = ["--library", path, "--library-root", self.root]
        self.save("C1", *args)
        self.save("C2", *args, status=0)
        cert.write_text("new", encoding="utf-8")
        self.assertFalse(self.plan(*args)["ready"])
        cert.write_bytes(b"abc")
        self.assertEqual(self.plan(*args, status=0)["ready"], ["C1", "C2"])
        for row in (source["sources"][0], source["needs"][0]):
            row.update(type="history", scenario="交接")
        source["sources"][0].update(steps=["accept"])
        self.write("lib.json", json.dumps(source))
        self.assertIn("缺证", str(self.plan(*args)))
        self.data["package"] = "C"
        self.plan(*args, status=2)

    def test_same_file_changed_evidence_scope(self):
        self.data["chapters"][0]["needs"] = ["N1"]
        source = example("source-library")
        self.write("cert.txt", "abc")
        path = self.write("lib.json", json.dumps(source))
        args = ["--library", path, "--library-root", self.root]
        self.save("C1", *args)
        source["sources"][0]["grants"][0]["purpose"] = "新用途"
        source["needs"][0]["purpose"] = "新用途"
        self.write("lib.json", json.dumps(source))
        self.assertEqual(self.plan(*args)["chapters"][0]["state"], "reopen")

    def test_fixed_text_and_note_belong_to_current_owner(self):
        self.save("C1", state="writing")
        self.save("C1")
        self.write("表二.txt", "禁止按批移交确认记录")
        self.assertIn("未定位 fixed", str(self.plan()))
        self.save("C2", status=2)
        self.write("表二.txt", "按批移交确认记录")
        self.save("C2", state="writing")
        self.assertEqual(self.plan()["chapters"][1]["state"], "writing")
        self.data["chapters"][1]["owner"] = "丙"
        self.assertIsNone(self.plan("--packet", "C2")["status"]["last_note"])

    def test_bound_amendment_result_is_rechecked(self):
        self.data.update(previous="R1", baseline="R2")
        clause = {"id": "F1", "packages": ["B"], "source": "表二", "text": "按批移交确认记录"}
        change = dict(project="P", package="B", previous="R1", baseline="R2", old=[clause],
                      new=[dict(clause, text="按日移交确认记录")],
                      tasks=[dict(id="C2", refs=["F1"], files=["表二.txt"])])
        report = self.cli(F / "scripts/amendment_impact.py", change, "--root", self.root)
        path = self.write("delta.json", json.dumps(report))
        self.plan("--impact", path)
        self.write("表二.txt", "更改")
        self.plan("--impact", path, status=2)

    def test_120_chapters_partial_reopen(self):
        sys.path.insert(0, str(W / "scripts"))
        try:
            from chapter_plan import run
        finally:
            sys.path.pop(0)
        data = dict(project="P", package="B", baseline="R1", requirements={}, chapters=[])
        for i in range(120):
            key = f"C{i:03}"
            line = f"第{i}组按批次登记签收记录"
            self.write(key + ".txt", line)
            data["requirements"][key] = f"表{i}第2行"
            data["chapters"].append(dict(id=key, title=f"表{i}", file=key + ".txt", owner=f"组{i%5}",
                needs=[], answers={key: {"fixed": line}}, after=[f"C{i-40:03}"] if i >= 40 else []))
        for ch in data["chapters"]:
            result, pending = run(data, self.root, record=(ch["id"], ch["owner"], "ready", "核第1行"))
        self.assertFalse(pending)
        self.assertEqual([len(group) for group in result["waves"]], [40, 40, 40])
        self.write("C005.txt", "改为按日登记签收记录")
        result, pending = run(data, self.root)
        self.assertTrue(pending)
        self.assertEqual(len(result["ready"]), 117)
        self.assertEqual(result["next"], ["C005"])
        self.assertEqual([c["id"] for c in result["chapters"] if c["state"] == "reopen"],
                         ["C005", "C045", "C085"])

    def test_scoped_amendment_and_blind_recheck(self):
        self.save("C1")
        self.save("C2", status=0)
        clause = {"id": "F1", "packages": ["B"], "source": "表二", "text": "按批移交确认记录"}
        self.data.update(previous="R1", baseline="R2")
        change = dict(project="P", package="B", previous="R1", baseline="R2", old=[clause],
                      new=[dict(clause, text="按日移交确认记录")], tasks=[dict(id="C2", refs=["F1"])])
        self.plan(status=2)
        r = self.cli(F / "scripts/amendment_impact.py", change)
        path = self.write("delta.json", json.dumps(r))
        self.assertEqual(self.plan("--impact", path)["ready"], ["C1"])
        self.write("表二.txt", "按日移交确认记录")
        self.data["chapters"][1]["answers"]["F1"]["fixed"] = "按日移交确认记录"
        self.data["requirements"]["F1"] = "更正第1条，表二第2行"
        change["reviews"] = [dict(id="C2", ticket=r["tasks"][0]["ticket"],
                                  reviewer="丙", action="更新且重核声明", location="表二第一行")]
        confirmed = self.cli(F / "scripts/amendment_impact.py", change, status=0)
        self.write("delta.json", json.dumps(confirmed))
        self.save("C2", "--impact", path, status=0)
        review = dict(project="P", package="B", baseline="R2", stage="技术", authors=["甲", "乙"],
                      slots=["技术"], files=[dict(file="表二.txt", slot="技术"), dict(file="价格.txt", slot="价格")],
                      tasks=[dict(id="F1", source="更正第1条")])
        script = F / "scripts/review_cycle.py"
        brief = self.cli(script, review, "--root", self.root, "--brief", status=0)
        self.assertNotIn("价格.txt", str(brief))
        review["reviews"] = [dict(id="F1", by="丁", snapshot=brief["tasks"][0]["snapshot"],
                                  result="pass", file="表二.txt", at="第1行", reason="已按日移交")]
        self.cli(script, review, "--root", self.root, status=0)
        self.write("表二.txt", "按批移交确认记录")
        self.assertTrue(self.cli(script, review, "--root", self.root)["issues"])
