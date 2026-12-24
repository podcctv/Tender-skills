"""Local, synthetic submission and demonstration cases."""
import importlib.util
import json
import shutil
import subprocess
import sys
import tempfile
import unittest
import zipfile
from pathlib import Path

SCRIPT = Path(__file__).resolve().parents[1] / "skills/cn-government-procurement-bid-format/scripts/release_check.py"


class Submission(unittest.TestCase):
    def setUp(self):
        d = tempfile.TemporaryDirectory()
        self.addCleanup(d.cleanup)
        self.base = Path(d.name)
        self.root = self.base / "submit"
        self.root.mkdir()

    def check(self, data, status=1):
        manifest = self.base / "manifest.json"
        manifest.write_text(json.dumps(data), encoding="utf-8")
        res = subprocess.run([sys.executable, str(SCRIPT), str(manifest), "--root", str(self.root)],
                             capture_output=True, text=True, encoding="utf-8")
        self.assertEqual(res.returncode, status, res.stderr + res.stdout[:600])
        return json.loads(res.stdout) if status != 2 else {}

    def test_contract_and_changes(self):
        path = self.root / "offer.txt"
        path.write_bytes(b"offer")
        item = {"file": "offer.txt", "slot": "business", "max_bytes": 5}
        data = {"files": [item], "max_total_bytes": 5}
        item["sha256"] = self.check(data, 0)["实查"][0]["sha256"]
        self.check(data, 0)
        path.write_bytes(b"second")
        (self.root / "cost.csv").touch()
        data["files"].append({"file": "price.pdf", "slot": "price"})
        flags = str(self.check(data)["问题"])
        for word in ("总容量", "单件容量", "版本", "缺失", "cost.csv"):
            self.assertIn(word, flags)

    def test_bad_input(self):
        for f in ("../other", "/abs", "C:/data", "dir\\file", ""):
            self.check({"files": [{"file": f, "slot": "s"}]}, 2)
        self.check({"files": []}, 2)
        self.check({"files": [{"file": "a", "slot": "b", "max_bites": 1}]}, 2)

    def test_word_revisions(self):
        with zipfile.ZipFile(self.root / "f.docx", "w") as z:
            z.writestr("word/document.xml",
                       '<w:document xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main">'
                       '<w:ins/><w:vanish/></w:document>')
        flags = str(self.check({"files": [{"file": "f.docx", "slot": "a"}]})["问题"])
        self.assertIn("修订", flags)
        self.assertIn("隐藏", flags)

    @unittest.skipUnless(importlib.util.find_spec("fitz"), "uses PyMuPDF to build a synthetic PDF")
    def test_shifted_preview(self):
        import fitz
        for target, lines in ((self.root / "tech.pdf", ["Title", "Result A"]),
                              (self.base / "preview.pdf", ["Title", "Insert", "Result A"])):
            with fitz.open() as doc:
                for line in lines:
                    doc.new_page().insert_text((50, 60), line)
                doc.save(target)
        item = {"file": "tech.pdf", "slot": "technical", "pages": 2,
                "anchors": [{"text": "Result A", "page": 2}]}
        self.check({"files": [item]}, 0)
        item["preview"] = "preview.pdf"
        report = self.check({"files": [item]})
        self.assertEqual(report["实查"][0]["预览定位"][0]["候选页"], [3])
        self.assertIn("预览页数变化", str(report["问题"]))

    def test_absent_archive_does_not_hide_missing_stages(self):
        demo = {"method": "系统录屏", "required": ["1"], "segments": [],
                "prerequisites": {"同版本": None, "连续录制": False}}
        data = {"files": [{"file": "demo.zip", "slot": "演示", "demo": demo},
                          {"file": "offer.pdf", "slot": "价格"}]}
        report = self.check(data)
        self.assertEqual(len(report["实查"]), 0)
        for w in ("轨道", "缺演示时间码", "回放", "未核 同版本", "未满足 连续录制", "offer.pdf"):
            self.assertIn(w, str(report["问题"]))
        (self.root / "demo.zip").write_bytes(b"x")
        self.assertIn("未指定 ZIP", str(self.check(data)["问题"]))

    def test_demo_rules(self):
        (self.root / "demo.zip").write_bytes(b"broken")
        demo = {"member": "show.mp4", "method": "slides", "allowed_methods": ["live"],
                "required": ["a", "b"], "segments": [
                    {"id": "a", "start": 0, "end": 2, "action": "select", "expect": "view"}]}
        data = {"files": [{"slot": "demo", "file": "demo.zip", "demo": demo}]}
        flags = str(self.check(data)["问题"])
        for w in ("演示方式", "时间码", "回放", "不可读"):
            self.assertIn(w, flags)
        demo["segments"][0]["end"] = 0
        self.check(data, 2)

    @unittest.skipUnless(shutil.which("ffmpeg") and shutil.which("ffprobe"), "local video tools absent")
    def test_zipped_movie_timing(self):
        movie = self.base / "actual.mp4"
        subprocess.run(["ffmpeg", "-v", "error", "-f", "lavfi", "-i",
                        "color=color=white:size=64x64:rate=10:duration=2", "-an", "-c:v", "mpeg4",
                        str(movie)], check=True)
        with zipfile.ZipFile(self.root / "demo.zip", "w") as z:
            z.write(movie, "inside/actual.mp4")
        demo = {"member": "inside/actual.mp4", "method": "capture", "playback": True,
                "required": ["A"], "max_seconds": 2, "segments": [
                    {"id": "A", "start": 0, "end": 2, "action": "click", "expect": "view"}]}
        data = {"files": [{"slot": "demo", "file": "demo.zip", "demo": demo}]}
        self.assertEqual(self.check(data, 0)["实查"][0]["实测秒数"], 2)
        demo.update({"method": "static", "factors": {"capture": 1, "static": 0.3},
                     "base_score": 7, "prerequisites": {"录制完整": True},
                     "max_seconds": 1200})
        data["files"][0]["max_bytes"] = 1000000000
        self.assertEqual(self.check(data, 0)["实查"][0]["折算试算"], "2.1")
        demo["prerequisites"]["录制完整"] = None
        self.assertNotIn("折算试算", self.check(data)["实查"][0])
        demo["prerequisites"]["录制完整"] = True
        demo["max_seconds"] = 1.9
        demo["segments"][0]["end"] = 2.5
        flags = str(self.check(data)["问题"])
        self.assertIn("超过规定", flags)
        self.assertIn("超出视频", flags)
