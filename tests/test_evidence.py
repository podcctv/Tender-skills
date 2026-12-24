"""Synthetic fixtures only. Run with unittest discover from the repository root."""
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from xml.sax.saxutils import escape
from zipfile import ZipFile


SCRIPTS = Path(__file__).resolve().parents[1] / "skills" / "tender-bid-writer" / "scripts"


class EvidenceChecks(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.delivery = self.root / "release"
        self.delivery.mkdir()
        self.req = self.root / "requirements.txt"
        self.req.write_text("产品设备型号ABC-01\n采购数量1套\n质保期限12个月", encoding="utf-8")

    def doc(self, name, *paras):
        path = self.delivery / (name + ".docx")
        body = "".join(f"<w:p><w:r><w:t>{escape(t)}</w:t></w:r></w:p>" for t in paras)
        with ZipFile(path, "w") as z:
            z.writestr("word/document.xml",
                       '<w:document xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main">'
                       f"<w:body>{body}</w:body></w:document>")
        return path

    def command(self, name, *args, code=0):
        result = subprocess.run([sys.executable, "-B", "-X", "utf8", str(SCRIPTS / (name + ".py")),
                                 *map(str, args)], text=True, encoding="utf-8", capture_output=True)
        self.assertEqual(result.returncode, code, result.stderr + result.stdout)
        self.assertNotIn("Traceback", result.stderr)
        return result.stdout

    def write_data(self, data):
        path = self.root / "ledger.json"
        path.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
        return path

    def scan(self):
        return self.command("bid_quality_check", "--workspace", self.root,
                            "--proposal", self.delivery, "--requirements", self.req)

    def check(self, data, code=0):
        out = self.command("evidence_check", self.write_data(data), "--root", self.delivery, code=code)
        if code != 2:
            return json.loads(out)["检查"]

    def test_cross_book_and_missing_attachment(self):
        for name, m, q, t in [("技术", "01", 1, 12), ("报价", "02", 2, 12), ("商务", "01", 1, 24)]:
            self.doc(name, f"标包1，货物序号01，产品设备型号ABC-{m}，采购数量{q}套，质保期限{t}个月。",
                     "检测报告详见附件一第5页。" if name == "技术" else "")
        report = self.scan()
        self.assertEqual(report.count("仅文字复现"), 3)
        for key in ("型号", "数量", "质保"):
            self.assertRegex(report, r"响应\d+ word/document.xml 第1段 ↔ 响应\d+ word/document.xml 第1段.*" + key)
        self.assertIn("附件引用未定位", report)
        self.assertNotIn("ABC-01", report)

    def test_table_cross_read(self):
        def table(name, heading, values):
            xml = ["<w:tbl>"]
            for row in (heading, values):
                xml.append("<w:tr>")
                xml.extend(f"<w:tc><w:p><w:r><w:t>{v}</w:t></w:r></w:p></w:tc>" for v in row)
                xml.append("</w:tr>")
            with ZipFile(self.delivery / (name + ".docx"), "w") as z:
                z.writestr("word/document.xml",
                           '<w:document xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main">'
                           f"<w:body>{''.join(xml)}</w:tbl></w:body></w:document>")
        cols = ["标包", "序号", "规格型号", "数量", "单位", "质保期"]
        table("表一", cols, ["标包1", "01", "A-1", "2", "台", "12个月"])
        table("表二", cols, ["1", "01", "A-2", "1", "台", "2年"])
        table("歧义", cols + ["型号"], ["1", "01", "A-2", "1", "台", "2年", "A-3"])
        report = self.scan()
        self.assertEqual(report.count("疑似冲突"), 3)
        self.assertIn("表1 第2行", report)
        self.assertIn("重复表头", report)

    def test_no_spurious_conflicts(self):
        self.doc("甲", "第1包，项号01，配置A，型号A1，数量1套，质保期12个月。", "请见附件二")
        self.doc("乙", "标包1，项号01，配置A，型号A1，数量1.0套，质保期1年。",
                 "标包1，项号01，配置B，型号B2，数量2套，质保期2年。",
                 "标包2，项号01，配置A，型号C3，数量2套，质保期3年。",
                 "标包1，项号02，配置A，型号C4，数量2套，质保期4年。")
        self.doc("附件二-说明", "资料")
        result = self.scan()
        self.assertNotIn("疑似冲突", result)
        self.assertNotIn("附件引用未定位", result)

    def test_response_negation_and_condition(self):
        doc = self.doc("响应", "采购要求支持断网补传。", "设备不支持断网补传。", "仅在选配后支持断网补传。")
        data = self.write_data([{"id": "T1", "groups": [["支持"], ["断网补传"]]}])
        out = self.command("response_map", doc, data)
        self.assertNotIn("断网补传", out)
        row = json.loads(out)["定位"][0]
        self.assertEqual(row["状态"], "近邻定位")
        self.assertEqual([v["段号"] for v in row["语境复核"]], [1, 2, 3])
        self.assertIn("否定或偏离", row["语境复核"][1]["提示"])
        self.assertIn("条件或未来安排", row["语境复核"][2]["提示"])
        self.assertIn("设备不支持断网补传", self.command("response_map", doc, data, "--excerpt"))

    def test_personnel_preflight_preserved(self):
        self.doc("人员表", "会议日程截图")
        self.assertIn("疑似资料摘录", self.scan())

    def test_stage_visibility_and_model(self):
        self.doc("证明", "型号 Q-1000，核验记录")
        source = dict(id="R", package="1", path="证明.docx", slot="资格", model="Q-1000",
                      kind="产品说明", version="V1", replaced_by="R2")
        need = dict(id="T1", package="1", file="R", stage="综合", slots=["技术"], paragraph=1,
                    kind="检测报告", quote="核验记录", model="Q-100", version="V2")
        findings = self.check(dict(files=[source], evidence=[need]), 1)[0]["复核"]
        for text in ("错册", "型号不符", "版本不符", "证明类型不符", "已被替代", "型号未在指定位置定位"):
            self.assertIn(text, " ".join(findings))

    def test_locate_missing_items(self):
        self.doc("证明", "本册编排说明", "型号 Q-10，核验记录")
        doc = dict(id="R", package="1", path="证明.docx", slot="技术", model="Q-10")
        e = dict(id="T1", package="1", file="R", stage="综合", slots=["技术"], paragraph=2,
                 quote="核验记录", model="Q-10")
        self.assertFalse(self.check(dict(files=[doc], evidence=[e]))[0]["复核"])
        self.assertIn("未在指定位置定位", str(self.check(dict(files=[doc], evidence=[dict(e, paragraph=1)]), 1)))
        self.assertIn("引用未登记", str(self.check(dict(files=[doc], evidence=[dict(e, file="E0")]), 1)))
        self.assertIn("缺件", str(self.check(dict(files=[dict(doc, path="missing.pdf")], evidence=[e]), 1)))

    def test_merged_book_and_excerpt(self):
        self.doc("合册", "说明", "A-02 额定功率5 kW", "A-01 额定功率5 kW")
        f = dict(id="T", package="1", path="合册.docx", slot="技术",
                 parts=[{"start": 2, "end": 2, "model": "A-02"},
                        {"start": 3, "end": 3, "model": "A-01"}])
        e = dict(id="T1", file="T", package="1", model="A-01", stage="综合",
                 slots=["技术"], paragraph=3, quote="额定功率5 kW")
        self.assertFalse(self.check(dict(files=[f], evidence=[e]))[0]["复核"])
        for pos, expected in [(2, "型号不符"), (1, "不在登记的证明范围内")]:
            self.assertIn(expected, str(self.check(dict(files=[f], evidence=[dict(e, paragraph=pos)]), 1)))
        f["parts"][0]["end"] = 3
        self.check(dict(files=[f], evidence=[e]), 2)

    def test_actual_pdf_pages(self):
        try:
            from pypdf import PdfWriter
        except ImportError:
            self.skipTest("optional pypdf unavailable")
        pdf = PdfWriter()
        pdf.add_blank_page(width=300, height=300)
        with (self.delivery / "附件一.pdf").open("wb") as f:
            pdf.write(f)
        doc = dict(id="R", package="1", path="附件一.pdf", slot="技术")
        e = dict(id="P", package="1", file="R", stage="综合", slots=["技术"], page=2, quote="证明")
        self.assertIn("页码越界", str(self.check(dict(files=[doc], evidence=[e]), 1)))
        self.assertIn("需目检原页", str(self.check(dict(files=[doc], evidence=[dict(e, page=1)]), 1)))

    def test_basis_and_units(self):
        self.doc("商务", "终验后1年", "交货后2年")
        self.doc("技术", "终验后12个月", "交货后24个月")
        docs = [dict(id=f, package="B", path=n + ".docx", slot=n) for f, n in [("C", "商务"), ("T", "技术")]]
        term = dict(id="A1", field="质保", package="B", item="01", config="A", basis="终验",
                    slots=["商务", "技术"], values=[dict(file="C", paragraph=1, value="1", unit="年"),
                                                   dict(file="T", paragraph=1, value="12", unit="个月")])
        term2 = dict(term, id="A2", basis="交货", values=[dict(file="C", paragraph=2, value="2", unit="年"),
                                                         dict(file="T", paragraph=2, value="24", unit="个月")])
        self.assertFalse(any(v["复核"] for v in self.check(dict(files=docs, facts=[term, term2]))))
        term["values"][1]["value"] = "2"
        issues = self.check(dict(files=docs, facts=[term]), 1)[0]["复核"]
        self.assertIn("数值或单位冲突", str(issues))
        self.assertIn("摘录值未在指定位置定位", str(issues))
        term["slots"].append("报价")
        self.assertIn("对照分册不全", str(self.check(dict(files=docs, facts=[term]), 1)))

    def test_index_alone_is_not_evidence(self):
        self.doc("证据", "详见附件三第6页。", "见附件1", "实测额定功率50 W，详见附件三第6页。")
        f = dict(id="R", package="B", slot="技术", path="证据.docx")
        e = dict(id="G", package="B", file="R", stage="技术", slots=["技术"])
        for i, quote in enumerate(["详见附件三第6页。", "见附件1"], 1):
            data = dict(files=[f], evidence=[dict(e, paragraph=i, quote=quote)])
            self.assertIn("仅为附件索引", str(self.check(data, 1)))
        real = dict(e, paragraph=3, quote="实测额定功率50 W，详见附件三第6页。")
        self.assertFalse(self.check(dict(files=[f], evidence=[real]))[0]["复核"])

    def test_unused_files(self):
        self.doc("证明", "实际结果")
        self.doc("资料", "独立附件")
        f = dict(id="R", package="B", slot="技术", path="证明.docx")
        e = dict(id="G", package="B", file="R", stage="技术", slots=["技术"], paragraph=1, quote="实际结果")
        data = dict(files=[f, dict(f, id="O", path="资料.docx")], evidence=[e])
        result = json.loads(self.command("evidence_check", self.write_data(data), "--root", self.delivery))
        self.assertEqual(result["需复核条目数"], 0)
        self.assertEqual([v["file"] for v in result["未引用文件"]], ["O"])
        (self.delivery / "empty.pdf").touch()
        data["files"].extend([dict(f, id="X", path="empty.pdf"), dict(f, id="Y", path="missing.pdf")])
        result = json.loads(self.command("evidence_check", self.write_data(data), "--root", self.delivery, code=1))
        self.assertEqual(result["需复核条目数"], 2)
        self.assertIn("空文件", str(result["检查"]))
        self.assertIn("缺件", str(result["检查"]))

    def test_reject_wrong_manifest(self):
        e = dict(id="G", package="B", file="R", stage="技术", slots=["技术"], page=1, quote="核实")
        f = dict(id="R", package="B", slot="技术", path="a.pdf")
        for data in [dict(files=[dict(f, path="../a.pdf")], evidence=[e]),
                     dict(files=[f], evidence=[dict(e, page=True)]), dict(files=[f]),
                     dict(files=[f, f], evidence=[e]), dict(files=[f], evidence=[dict(e, typo=1)])]:
            self.check(data, 2)


if __name__ == "__main__":
    unittest.main()
