"""Synthetic calculation and scoring cases. No supplier or procurement data."""
import json
from pathlib import Path
import re
import subprocess
import sys
import unittest

BASE = Path(__file__).resolve().parents[1] / "skills" / "tender-bid-writer"
GUIDE = (BASE / "references" / "calculation-and-scoring.md").read_text(encoding="utf-8")
EXAMPLES = re.findall(r"```json\n(.*?)```", GUIDE, re.S)


def part(**fields):
    return {"id": "T", "source": "假设", "kind": "sum", "parts": [[1005, "g"]],
            "unit": "kg", "op": "<=", "limit": 1, "comparable": True, **fields}


class MathTests(unittest.TestCase):
    def run_script(self, name, data, code):
        raw = data if isinstance(data, str) else json.dumps(data)
        call = subprocess.run([sys.executable, "-X", "utf8", str(BASE / "scripts" / (name + ".py")), "-"],
                              text=True, input=raw, capture_output=True, encoding="utf-8")
        self.assertEqual(call.returncode, code, call.stderr or call.stdout)
        self.assertNotIn("Traceback", call.stderr)
        return json.loads(call.stdout) if code != 2 else None

    def tech(self, row, code=0):
        result = self.run_script("technical_calc", {"checks": [row]}, code)
        if result:
            return result["复算"][0]

    def score(self, data, code=1):
        return self.run_script("score_review", data, code)

    def test_guide(self):
        self.assertEqual(len(EXAMPLES), 2)
        rows = self.run_script("technical_calc", EXAMPLES[0], 1)["复算"]
        self.assertEqual([r["展示值"] for r in rows],
                         ["1.250000", "174.532925", "1250.000000", "345.600000", "5.000000"])
        self.assertEqual(rows[1]["状态"], "待核")
        report = self.score(EXAMPLES[1])
        self.assertIn("条件试算", report["口径"])
        self.assertEqual(report["已核客观项小计"]["得分"], "6.4")
        self.assertEqual(report["已核客观项小计"]["满分"], "9")
        self.assertEqual(report["明细"][2]["估计区间"], ["3.5", "5"])
        self.assertEqual(report["待核项"], ["S4"])
        self.assertEqual(len(report["明细"][1]["重复未计"]), 1)
        self.assertEqual(report["偏差"]["按子项"], 2)
        self.assertEqual(report["偏差"]["按行"], 1)
        self.assertIsNone(report["偏差"]["计入项数"])

    def test_unrounded_condition_and_half_up(self):
        self.assertEqual(self.tech(part(places=2), 1)["展示值"], "1.01")
        self.assertEqual(self.tech(part(places=0), 1)["状态"], "数值不符")
        self.assertEqual(self.tech(part(limit="1.005"))["状态"], "数值满足")
        self.assertEqual(self.tech(part(op="<", limit="1.005"), 1)["状态"], "数值不符")
        self.assertEqual(self.tech(part(limit=2, comparable=False), 1)["状态"], "待核")

    def test_units_and_unknowns(self):
        self.assertEqual(self.tech(part(unit="Mbps", parts=[[1000, "kbps"]]))["状态"], "数值满足")
        self.assertEqual(self.tech(part(unit="GiB", parts=[[1024, "MiB"]]))["状态"], "数值满足")
        self.assertNotIn("计算值", self.tech(part(parts=[[None, "g"]]), 1))
        self.assertEqual(self.tech(part(limit=None), 1)["状态"], "待核")
        for row in (part(unit="W"), part(unit="G"), part(unit="Wh", parts=[[12, "Ah"]]),
                    part(comparable=1), part(parts=[[1, "g", 0]]), part(limit=-1)):
            self.tech(row, 2)

    def test_parallel_and_energy(self):
        rows = json.loads(EXAMPLES[0])["checks"]
        day = rows[-1]
        day["parallel"] = 1
        self.assertEqual(self.tech(day)["计算值"], "9")
        day["parallel"] = None
        self.assertEqual(self.tech(day, 1)["状态"], "待核")
        day["teams"] = 0
        self.tech(day, 2)
        energy = rows[2]
        energy["efficiency"] = 0
        self.tech(energy, 2)
        energy["efficiency"] = None
        self.assertNotIn("计算值", self.tech(energy, 1))

    def test_caps_deductions_and_pending(self):
        d = json.loads(EXAMPLES[1])
        first, second = d["items"][:2]
        first.update(rates={"缺陷": 0.5, "空标题": 1}, events=[
            {"key": str(i), "rule": "空标题" if i == 0 else "缺陷", "ref": "第2页"} for i in range(10)])
        second["events"] += [{"key": str(i), "rule": "同类项目", "ref": "第3页"} for i in range(4)]
        out = self.score(d)["明细"]
        self.assertEqual(out[0]["封顶后变动"], "5")
        self.assertEqual(out[0]["已录事件试算"], "0")
        self.assertEqual(out[1]["已录事件试算"], "4")
        first["complete"] = False
        self.assertEqual(self.score(d)["已核客观项小计"]["项数"], 1)
        d["gates"]["qualification"] = "fail"
        self.assertNotIn("已核客观项小计", self.score(d))

    def test_count_rule_and_exclusions(self):
        d = json.loads(EXAMPLES[1])
        d["gates"]["substance"] = "pass"
        d["items"] = d["items"][:1]
        d["items"][0]["events"] = []
        d["total"] = 5
        dv = d["deviations"]
        dv["by"] = "row"
        self.assertEqual(self.score(d, 0)["偏差"]["提示"], [])
        dv["by"] = "item"
        self.assertIn("已录偏差超出项数上限", self.score(d)["偏差"]["提示"])
        dv["max"] = 2
        dv["entries"][0]["allowed"] = False
        self.assertIn("存在超出允许范围的偏差", self.score(d)["偏差"]["提示"])

    def test_service_site_limit_with_shared_access(self):
        day = {"id": "S13", "kind": "days", "unit": "工作日", "source": "服务期与进场表",
               "work": 13, "teams": 3, "per_team": 2, "parallel": 2,
               "op": "<=", "limit": 3, "comparable": True}
        result = self.tech(day, 1)
        self.assertEqual((result["有效并行组数"], result["日完成量"]), (2, "4"))
        self.assertEqual((result["计算值"], result["状态"]), ("4", "数值不符"))
        day["comparable"] = None
        self.assertEqual(self.tech(day, 1)["状态"], "待核")

    def test_project_invoice_aliases_and_unknown_price(self):
        d = {"gates": {"qualification": "pending", "substance": "pass"},
             "items": [{"id": "A", "kind": "award", "source": "每个独立项目2分", "max": 6,
                        "rates": {"业绩": 2}, "complete": True, "events": [
                            {"key": "P01", "rule": "业绩", "ref": "甲区值守，第1张发票，第6页"},
                            {"key": "P01", "rule": "业绩", "ref": "甲区值守服务项目，第2张发票，第7页"},
                            {"key": "P02", "rule": "业绩", "ref": "乙区巡检，第8页"}]},
                       {"id": "B", "kind": "price", "source": "价格表", "max": 10, "reason": "基准未知"}]}
        out = self.score(d)
        self.assertEqual(out["已核客观项小计"]["得分"], "4")
        self.assertEqual(len(out["明细"][0]["重复未计"]), 1)
        self.assertIn("条件试算", out["口径"])
        self.assertEqual(out["待核项"], ["B"])
        self.assertNotIn("价格分（另计）", out["明细"][1])

    def test_independent_deductions(self):
        d = {"gates": {"qualification": "pass", "substance": "pass"},
             "items": [{"id": "A", "kind": "deduct", "source": "服务评分表", "max": 5,
                        "rates": {"缺项": 1, "缺陷": 0.5}, "complete": True, "events": [
                            {"key": "培训", "rule": "缺项", "ref": "培训方案缺失"},
                            {"key": "调度衔接", "rule": "缺陷", "ref": "调度表第4页"}]}]}
        row = self.score(d)["明细"][0]
        self.assertEqual(row["封顶后变动"], "1.5")
        self.assertEqual(row["已录事件试算"], "3.5")

    def test_score_input_and_unknown(self):
        d = json.loads(EXAMPLES[1])
        d["items"][3]["value"] = 3
        self.assertEqual(self.score(d)["明细"][3]["价格分（另计）"], "3")
        d["items"][3] = {"id": "S4", "max": 6, "kind": "unknown", "source": "附表", "reason": "缺页"}
        self.assertEqual(self.score(d)["待核项"], ["S4"])
        d["total"] = 22
        self.score(d, 2)
        d["total"] = 20
        d["items"][0]["events"][1]["key"] = "A1"
        self.score(d, 2)
        self.score('{"items": [], "items": []}', 2)


if __name__ == "__main__":
    unittest.main()
