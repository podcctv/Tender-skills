"""合成 DOCX 覆盖原表、按字符比较、匿名和按包版式。"""
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from zipfile import ZipFile


SCRIPTS = Path(__file__).resolve().parents[1] / "skills" / "cn-government-procurement-bid-format" / "scripts"
NS = 'xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main"'


def run(text, size=28, font="宋体"):
    return f'<w:r><w:rPr><w:rFonts w:eastAsia="{font}"/><w:sz w:val="{size}"/></w:rPr><w:t>{text}</w:t></w:r>'


def p(text, pr="", line=560):
    return f'<w:p><w:pPr><w:spacing w:lineRule="exact" w:line="{line}"/>{pr}</w:pPr>{run(text)}</w:p>'


def table(rows, repeat=1):
    grid = '<w:gridCol w:w="2400"/>' * len(rows[0])
    body = ""
    for i, row in enumerate(rows):
        prop = '<w:trPr><w:tblHeader/></w:trPr>' if i < repeat else ""
        body += "<w:tr>" + prop + "".join("<w:tc>" + p(x) + "</w:tc>" for x in row) + "</w:tr>"
    return f"<w:tbl><w:tblGrid>{grid}</w:tblGrid>{body}</w:tbl>"


class LayoutChecks(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)

    def doc(self, name, body, extra=None):
        path = self.root / (name + ".docx")
        with ZipFile(path, "w") as z:
            z.writestr("word/document.xml",
                       f'<w:document {NS}><w:body>{body}<w:sectPr><w:pgMar w:left="1417"/></w:sectPr></w:body></w:document>')
            for k, v in (extra or {}).items():
                z.writestr(k, v)
        return path

    def call(self, script, *args, rules=None, status=0):
        if rules is not None:
            cfg = self.root / "rules.json"
            cfg.write_text(json.dumps(rules), encoding="utf-8")
            args += ("--rules", cfg)
        r = subprocess.run([sys.executable, "-B", str(SCRIPTS / (script + ".py")), *map(str, args)],
                           capture_output=True, encoding="utf-8")
        self.assertEqual(r.returncode, status, r.stderr + r.stdout[:500])
        self.assertNotIn("Traceback", r.stderr)
        if status != 2:
            self.assertNotIn("样本隐私", r.stdout)
            return json.loads(r.stdout)

    def test_fixed_declaration(self):
        src = self.doc("s", table([["声明"], ["接受全部条款"]]))
        dst = self.doc("d", table([["声明"], ["不接受全部条款"]]))
        result = self.call("check_form", src, dst, status=1)
        self.assertEqual(result["差异定位"], [{"行": 2, "格": 1, "原因": "预置内容变化"}])
        found = self.call("check_form", src, dst, "--show-context", status=1)
        self.assertEqual(found["差异定位"][0]["成稿片段"], "不接受全部条款")

    def test_fields_and_extension(self):
        cols = ["序号", "期限", "补充", "留空"]
        src = self.doc("s", table([cols, ["1", "服务____年", "", ""]]))
        r = {"fields": {"2:2": "____"}, "required": ["2:2"], "optional": ["2:3"], "fixed_blank": ["2:4"]}
        row = ["1", "服务3年", "", ""]
        ok = self.doc("ok", table([cols, row, ["2", "服务5年", "", ""]]))
        self.assertFalse(self.call("check_form", src, ok, "--allow-appended-rows", rules=r)["有内容行中的空格"])
        bad = self.doc("bad", table([cols, row, ["2", "不服务3年", "", "甲"]]))
        self.assertEqual(len(self.call("check_form", src, bad, "--allow-appended-rows",
                                       rules=r, status=1)["差异定位"]), 2)
        self.call("check_form", src, src, rules=r, status=1)
        self.call("check_form", src, ok, rules={"fields": {"2:2": "错误"}}, status=2)
        self.call("check_form", src, ok, rules={"required": ["1:1"]}, status=2)

    def test_required_even_when_empty_and_duplicate_headers(self):
        s = self.doc("s", table([["需求", "答复"], ["", ""]]))
        self.assertEqual(self.call("check_form", s, s, rules={"required": ["2:2"]}, status=1)["无文字行"], [2])
        duplicate = self.doc("dup", table([["需求", "需求"], ["", ""]]))
        self.assertTrue(self.call("check_form", duplicate, duplicate, status=1)["需回看原页"])

    def test_weighted_fonts(self):
        def example(n):
            return self.doc(str(n), "<w:p>" + run("文"*n, 24, "仿宋") + run("字"*(100-n), 21) + "</w:p>")
        r = self.call("docx_style_probe", example(99), example(1), "--pair", "1:1")
        d = r["指定段落比对"][0]["格式值差异"]
        self.assertEqual(d["主字号"], {"源稿": ["12磅"], "成稿": ["10.5磅"]})
        self.assertEqual(d["主中文"]["成稿"], ["宋体"])
        self.assertEqual(r["源稿"]["取样分布"]["中文"]["分布"][0]["占比%"], 99)

    def test_chinese_fixed_line_and_character_overrides(self):
        styles = (f'<w:styles {NS}><w:style w:type="paragraph" w:styleId="Base">'
                  '<w:rPr><w:i/><w:u w:val="double"/></w:rPr></w:style>'
                  '<w:style w:type="paragraph" w:styleId="Local"><w:basedOn w:val="Base"/>'
                  '</w:style></w:styles>')
        rules = {"styles": {"正文": {"中文": "宋体", "字号": "14磅", "行距": "固定 28磅",
                                   "倾斜": False, "下划线": False}}}
        body = p("正常文字", '<w:pStyle w:val="Local"/>')
        extra = {"word/styles.xml": styles}
        inherited = self.doc("inherited", body, extra)
        r = self.call("layout_audit", inherited, rules=rules, status=1)
        self.assertEqual({(x["项目"], x["读值"]) for x in r["规则复核项"]},
                         {("倾斜", True), ("下划线", True)})
        off = '<w:i w:val="0"/><w:u w:val="none"/>'
        direct = self.doc("direct", body.replace("</w:rPr>", off + "</w:rPr>"), extra)
        self.call("layout_audit", direct, rules=rules)
        result = self.call("docx_style_probe", inherited, direct, "--pair", "1:1")
        self.assertTrue({"倾斜", "下划线"} <= set(result["指定段落比对"][0]["格式值差异"]))
        unknown = self.doc("unknown", p("未标属性"))
        pending = self.call("layout_audit", unknown, rules=rules, status=1)
        self.assertEqual([x["读值"] for x in pending["规则复核项"]], ["未核", "未核"])

    def test_dark_sections(self):
        hdr = '<w:outlineLvl w:val="0"/>'
        body = p("一、设备", hdr) + p("正常") + '<w:p><w:pPr><w:sectPr><w:pgMar w:left="1417"/></w:sectPr></w:pPr></w:p>'
        body += p("1. 另项", hdr) + '<w:p><w:r><w:drawing/></w:r></w:p>'
        rules = {"styles": {"正文": {"中文": "宋体", "字号": "14磅", "行距": "固定 28磅"}},
                 "page_mm": {"left": 25}, "no_header": True, "no_footer": True,
                 "no_page_number": True, "no_images": True, "image_exceptions": [5], "restarts": [1, 4]}
        self.call("layout_audit", self.doc("ok", body), rules=rules)
        bad = body.replace("1. 另项", "2. 另项").replace('"1417"', '"1670"').replace('"560"', '"520"')
        extra = {"word/header1.xml": f'<w:hdr {NS}>{p("页眉")}</w:hdr>',
                 "word/footer1.xml": f'<w:ftr {NS}><w:p><w:fldSimple w:instr=" PAGE "/></w:p></w:ftr>'}
        r = self.call("layout_audit", self.doc("bad", bad, extra), rules=dict(rules, image_exceptions=[]), status=1)
        self.assertTrue({"页码域", "页眉", "页脚", "left", "行距", "图片或绘图对象", "评分点标题起号"}
                        <= {f["项目"] for f in r["规则复核项"]})

    def test_autonumber_and_hidden_parts_need_review(self):
        body = p("任务", '<w:numPr><w:numId w:val="4"/></w:numPr>')
        d = self.doc("n", body, {"word/comments.xml": f"<w:comments {NS}><w:comment/></w:comments>",
                                 "_xmlsignatures/sig1.xml": "<sig/>"})
        self.call("layout_audit", d)
        r = self.call("layout_audit", d, rules={"restarts": [1], "no_signature": True,
                                              "no_comments": True}, status=1)
        self.assertEqual({v["项目"] for v in r["规则复核项"]}, {"评分点标题起号", "批注", "电子签名部件"})

    def test_chart_roles_and_inventory(self):
        body = p("样本隐私"*10) + p("短", line=420) + table([["表头"], ["数据"]], repeat=0)
        d = self.doc("example", body, {"docProps/core.xml": "<a>样本隐私</a>"})
        r = self.call("layout_audit", d, rules={"anonymous_terms": ["样本隐私"], "repeat": {"1": 1}}, status=1)
        self.assertEqual(r["分组统计"]["正文"]["偏离本组主值的段号"]["行距"], [2])
        self.assertEqual(len(r["规则复核项"]), 3)
        self.call("layout_audit", d, rules={"styles": {"正文": {"行距": "固定 28磅"}},
                                             "roles": {"2": "题注"}})
        self.call("layout_audit", d, rules={"no_heder": True}, status=2)
        self.call("layout_audit", d, rules={"roles": {"9": "标题"}}, status=2)


if __name__ == "__main__":
    unittest.main()
