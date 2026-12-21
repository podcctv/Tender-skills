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


    def data_file(self, obj):
        path = self.root / "cases.json"
        path.write_text(json.dumps(obj), encoding="utf-8")
        return path

    def test_page_union_and_independent_limit(self):
        data = self.data_file({"pages": 30, "scopes": [
            {"id": "overall", "rule": "limit", "max": 32,
             "ranges": [[8, 28], [1, 8], [4, 6], [29, 30]], "reserve": 1},
            {"id": "part", "rule": "limit", "max": 8, "ranges": [[2, 10]]},
            {"id": "unused", "rule": "off", "max": 1}]})
        r = self.report(FMT / "page_budget.py", data, status=1)["scopes"]
        self.assertEqual((r[0]["actual"], r[0]["planned_margin"]), (30, 1))
        self.assertEqual(r[1]["actual_margin"], -1)
        self.assertNotIn("actual", r[2])

    def test_forecast_target_and_unconfirmed(self):
        data = self.data_file({"pages": 30, "scopes": [
            {"id": "A", "rule": "target", "max": 15, "ranges": [[1, 22]]},
            {"id": "B", "rule": "limit", "max": 15, "ranges": [[1, 15]], "reserve": 2},
            {"id": "C", "rule": "pending", "ranges": [[1, 25]]}]})
        rows = self.report(FMT / "page_budget.py", data)["scopes"]
        self.assertEqual(rows[0]["actual_margin"], -7)
        self.assertEqual(rows[1]["planned_margin"], -2)
        self.assertNotIn("actual_margin", rows[2])

    def test_invalid_page_range(self):
        for pair in ([0, 1], [2, 1], [1, 11], [True, 3]):
            data = self.data_file({"pages": 10, "scopes": [
                {"id": "A", "rule": "count", "ranges": [pair]}]})
            v = subprocess.run([sys.executable, str(FMT / "page_budget.py"), str(data)],
                               capture_output=True)
            self.assertEqual(v.returncode, 2)

    def test_response_nearby_scope_and_aliases(self):
        h = '<w:outlineLvl w:val="1"/>'
        body = paragraph("2.1 业务", h) + paragraph("2.1.1 明细", '<w:outlineLvl w:val="2"/>')
        body += paragraph("测试正文，离线保存") + paragraph("恢复后上传")
        body += paragraph("2.2 核查", h) + paragraph("重复记录")
        doc = self.doc("sample", body)
        checks = self.data_file([
            {"id": "A", "section": "2.1", "groups": [["离线"], ["补传", "恢复后上传"]]},
            {"id": "B", "section": "2.1", "groups": [["重复记录"]]},
            {"id": "C", "section": "2.3", "groups": [["离线"]]},
            {"id": "D", "groups": [["离线"], ["重复记录"]]}])
        rows = self.report(WRITE / "response_map.py", doc, checks)["定位"]
        self.assertEqual(rows[0]["近邻段号"], [3, 4])
        self.assertEqual([x["状态"] for x in rows[1:]], ["仅章外定位", "未识别指定标题", "分散定位"])
        one = self.report(WRITE / "response_map.py", doc, checks, "--window", 1)
        self.assertEqual(one["定位"][0]["状态"], "分散定位")

    def test_no_credit_from_toc_caption_heading_or_substring(self):
        body = (paragraph("导出明细", '<w:pStyle w:val="TOC1"/>')
                + paragraph("导出明细", '<w:outlineLvl w:val="0"/>')
                + paragraph("图1-1 导出明细") + paragraph("DOMAIN")
                + grid(["输入"], [["全角ＰＰＫ"]]))
        doc = self.doc("sample", body)
        checks = self.data_file([{"id": "A", "groups": [["导出明细"], ["DOM"]]},
                                 {"id": "B", "groups": [["ppk"], ["导出"]]}])
        a, b = self.report(WRITE / "response_map.py", doc, checks)["定位"]
        self.assertEqual(a["状态"], "未定位")
        self.assertEqual(b["范围内未定位组"], [2])

if __name__ == "__main__":
    unittest.main()
