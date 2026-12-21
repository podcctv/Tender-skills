"""Regression tests for reusable DOCX checks. All inputs are synthetic."""
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from zipfile import ZipFile

ROOT = Path(__file__).resolve().parents[1] / "skills"
FMT = ROOT / "cn-government-procurement-bid-format" / "scripts"
WRITE = ROOT / "tender-bid-writer" / "scripts"


def paragraph(text, props="", size=21):
    return (f'<w:p><w:pPr>{props}</w:pPr><w:r><w:rPr><w:rFonts w:eastAsia="仿宋"/>'
            f'<w:sz w:val="{size}"/></w:rPr><w:t>{text}</w:t></w:r></w:p>')


def grid(cols, body):
    widths = '<w:gridCol w:w="2000"/>' * len(cols)
    rows = "".join("<w:tr>" + "".join("<w:tc>" + paragraph(v) + "</w:tc>" for v in row)
                   + "</w:tr>" for row in [cols] + body)
    return f"<w:tbl><w:tblGrid>{widths}</w:tblGrid>{rows}</w:tbl>"


class TenderChecks(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)

    def doc(self, name, body):
        filename = self.root / (name + ".docx")
        with ZipFile(filename, "w") as out:
            out.writestr("word/document.xml",
                         '<w:document xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main">'
                         f"<w:body>{body}<w:sectPr/></w:body></w:document>")
        return filename

    def report(self, script, *args, status=0):
        result = subprocess.run([sys.executable, "-X", "utf8", str(script), *map(str, args)],
                                stdout=subprocess.PIPE, stderr=subprocess.PIPE, encoding="utf-8")
        self.assertEqual(result.returncode, status, result.stderr)
        self.assertNotIn("测试正文", result.stdout)
        return json.loads(result.stdout)

    def test_lost_contact_column_and_blank(self):
        cols = ["序号", "人员", "联系方式"]
        src = self.doc("form", grid(cols, [["1", "", ""]]))
        old = self.doc("old", grid(cols[:2], [["1", "甲"]]))
        r = self.report(FMT / "check_form.py", src, old, status=1)
        self.assertTrue(r["结构或文字差异"])
        new = self.doc("new", grid(cols, [["1", "甲", ""], ["2", "乙", "内线"]]))
        r = self.report(FMT / "check_form.py", src, new, "--allow-appended-rows")
        self.assertEqual(r["有内容行中的空格"], [[2, 3]])

    def test_heading_change_and_form_text(self):
        s = self.doc("a", grid(["原栏", "项目"], [["甲", ""]]))
        t = self.doc("b", grid(["原栏", "改栏"], [["乙", ""]]))
        r = self.report(FMT / "check_form.py", s, t, status=1)
        self.assertEqual(len(r["结构或文字差异"]), 2)

    def test_body_density(self):
        heading = paragraph("2.1 方案", '<w:outlineLvl w:val="1"/>')
        text = paragraph("测试正文" * 20)
        doc = self.doc("chapters", heading + text + text + grid(["表头"], [["甲"]])
                       + paragraph("图1-1 样张") + paragraph("目录项", '<w:pStyle w:val="TOC1"/>'))
        r = self.report(WRITE / "chapter_coverage.py", doc, "--chars-per-page", 80)
        self.assertEqual(r["合计"]["正文"], 160)
        self.assertEqual(r["合计"]["净正文折合页"], 1)
        self.assertEqual(r["合计"]["表内"], 3)
        self.assertEqual(len(r["重复长段段号"]), 1)

    def test_same_font_different_size(self):
        a = self.doc("template", paragraph("测试正文"))
        b = self.doc("draft", paragraph("改写", size=24))
        r = self.report(FMT / "docx_style_probe.py", a, b, "--pair", "1:1")
        self.assertIn("字号", r["指定段落比对"][0]["格式值差异"])


if __name__ == "__main__":
    unittest.main()
