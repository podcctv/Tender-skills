"""Figure consistency and editable source, synthetic data only."""
import json
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest
import xml.etree.ElementTree as ET

SCRIPT = Path(__file__).resolve().parents[1] / "skills/tender-bid-writer/scripts/technical_figure.py"


class Figure(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.d = Path(tmp.name)
        self.data = {"allowed": True, "facts": [
            {"id": "A", "label": "采集端", "source": "内部证据01"},
            {"id": "B", "label": "业务平台", "source": "内部证据02"},
            {"id": "C", "label": "事件记录", "source": "内部证据03"}],
            "nodes": [{"id": "start", "fact": "A"}, {"id": "end", "fact": "B"}],
            "edges": [{"from": "start", "to": "end", "fact": "C"}]}

    def check(self, status=0, body="采集端上传事件记录至业务平台", svg=False):
        source, content = self.d / "design.json", self.d / "body.txt"
        source.write_text(json.dumps(self.data), encoding="utf-8")
        content.write_text(body, encoding="utf-8")
        self.dot = self.d / "drawing.dot"
        args = [sys.executable, str(SCRIPT), str(source), "--dot", str(self.dot), "--body", str(content)]
        if svg:
            args.extend(["--svg", str(self.d / "drawing.svg")])
        proc = subprocess.run(args, text=True, encoding="utf-8", capture_output=True)
        self.assertEqual(status, proc.returncode, proc.stdout+proc.stderr)
        return proc.stdout

    def test_editable_no_internal_sources_or_overwrite(self):
        self.check()
        drawing = self.dot.read_text(encoding="utf-8")
        self.assertIn("n0 -> n1", drawing)
        self.assertNotIn("内部证据", drawing)
        self.check(2)
        self.assertEqual(self.dot.read_text(encoding="utf-8"), drawing)

    def test_forbidden_dangling_mismatch(self):
        self.data["allowed"] = False
        self.check(2)
        self.data["allowed"] = True
        self.assertIn('"C"', self.check(1, body="采集端与业务平台"))
        self.data["edges"][0]["to"] = "missing"
        self.check(2)
        self.assertFalse(self.dot.exists())

    @unittest.skipUnless(shutil.which("dot"), "Graphviz unavailable")
    def test_svg(self):
        self.check(svg=True)
        xml = ET.parse(self.d / "drawing.svg")
        self.assertIn("事件记录", "".join(xml.getroot().itertext()))
