import csv
import importlib.util
import json
from pathlib import Path
import tempfile
import unittest

SOURCE = Path(__file__).resolve().parents[1] / 'src' / 'low-altitude-policy' / 'scripts' / 'batch.py'
SPEC = importlib.util.spec_from_file_location('batch', SOURCE)
batch = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(batch)


class LinkTests(unittest.TestCase):
    def setUp(self):
        self.docs = [
            dict(版本号='parent', 地区='示例省/样例市', 标题='样例市示范项目扶持办法', 本件文号='样发〔2031〕6号'),
            dict(版本号='left', 地区='示例省/样例市/甲样区'),
            dict(版本号='right', 地区='示例省/样例市/乙样县'),
            dict(版本号='other', 地区='示例省/另样市/丁样区'),
        ]
        self.clauses = [dict(条款号='A', 版本号='left'), dict(条款号='B', 版本号='parent')]

    def test_only_inconsistent_siblings(self):
        funds = [
            dict(记录号='bad', 条款号='A', 批次='第二批（乙样）', 跨区依据='待补'),
            dict(记录号='badFull', 条款号='A', 对象='乙样县服务机构'),
            dict(记录号='own', 条款号='A', 适用地区='甲样区'),
            dict(记录号='parent', 条款号='B', 对象='乙样县服务机构'),
            dict(记录号='other', 条款号='A', 对象='丁样区服务机构'),
            dict(记录号='both', 条款号='A', 对象='甲样、乙样联合项目'),
            dict(记录号='cross', 条款号='A', 对象='乙样县企业', 跨区依据='项目实施范围第七条'),
            dict(记录号='valid', 条款号='A', 对象='乙样县企业', 适用依据='附件三第八条'),
            dict(记录号='unknown', 条款号='A', 对象='示范企业'),
        ]
        data = dict(文件版本=self.docs, 条款=self.clauses, 资金批次=funds)
        before = json.dumps(data)
        issues = batch.check_links(data)
        self.assertEqual([i[:2] for i in issues], [('资金批次', 'bad'), ('资金批次', 'badFull')])
        self.assertTrue(all('跨区依据' in i[2] for i in issues))
        self.assertEqual(json.dumps(data), before)

    def test_specific_citation(self):
        base = dict(起点版本='parent', 终点版本='left', 结论='已核', 关联类型='执行依据')
        rows = [
            dict(base, 关系号='broad', 证据='参照上级有关工作部署'),
            dict(base, 关系号='meeting', 证据='依据工作会议精神'),
            dict(base, 关系号='title', 证据='根据市级部署及《样例市示范项目扶持办法》'),
            dict(base, 关系号='number', 证据='落实样发［２０３１］ ６号有关部署'),
            dict(base, 关系号='later', 结论='待核', 证据='同上'),
        ]
        issues = batch.check_links(dict(文件版本=self.docs, 引用关系=rows))
        self.assertEqual([i[:2] for i in issues], [('引用关系', 'broad'), ('引用关系', 'meeting')])

    def test_read_old_export_without_assuming_row_order(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            self.assertEqual(batch.legacy_links(root), [])

            def save(name, rows):
                with (root / name).open('w', encoding='utf-8-sig', newline='') as f:
                    writer = csv.DictWriter(f, fieldnames=list(rows[0]))
                    writer.writeheader()
                    writer.writerows(rows)

            save('示例政策清单_v2.csv', [
                dict(序号='p-a', 地区='样例市乙样县', 政策名称='县级', 要点与关联='条款CL-Y'),
                dict(序号='p-b', 地区='样例市甲样区', 政策名称='区级', 要点与关联='条款CL-X；附件2件'),
            ])
            save('资金批次.csv', [dict(记录号='sample', 条款号='CL-X', 对象='乙样县试点')])
            self.assertEqual(batch.legacy_links(root)[0][:2], ('资金批次', 'sample'))
            save('政策有效性清单.csv', [self.docs[0]])
            save('政策关联关系.csv', [
                dict(关系号='cite', 起点版本='parent', 终点版本='left', 结论='已核', 关联类型='落实', 证据='按上级部署')
            ])
            before = {p.name: p.read_bytes() for p in root.iterdir()}
            issues = batch.legacy_links(root)
            self.assertEqual(json.loads(json.dumps(issues))[1][:2], ['引用关系', 'cite'])
            self.assertEqual(before, {p.name: p.read_bytes() for p in root.iterdir()})


if __name__ == '__main__':
    unittest.main()
