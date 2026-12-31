"""Local synthetic ledgers. Exercise trace preparation through the nationwide market report."""
from copy import deepcopy
from datetime import date
from pathlib import Path
import tempfile
import unittest

from test_automation import batch as b


class MarketLocationTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.day = date(2026, 12, 31)
        self.scope = '浙江省/绍兴市/上虞区'
        self.project = '无人机巡检服务'
        self.review = dict(原文已核=True, 主体已核=True, 范围已核=True, 条款仍适用=True,
                           核验日='2026-12-29', 复核人='虚构核验员')
        self.budget = dict(记录号='R1', 条款号='C1', 项目号='DEMO', 项目名称=self.project, 采购人='演练部门',
                           年度='2026', 实施地区=self.scope, 业务编号='DEMO-B1', 标包='项目整体', 轮次='1',
                           阶段='预算', 日期='2026-12-20', 金额='12', 单位='万元', 金额性质='财政预算',
                           币种='人民币', **self.review)

    def scan(self, records, title=None, kind=None, name='A'):
        root = self.root / name
        (root / 'evidence').mkdir(parents=True)
        title = '【虚构】' + (title or self.project)
        loc = '演练第1行'
        text = title + ('，项目 DEMO 财政预算 12 万元' if records else '，详见演练通知')
        rel = 'evidence/item.txt'
        (root / rel).write_bytes((loc + ' ' + text).encode('utf-8'))
        facts = b.file_facts(root, rel)
        version = dict(版本号='V1', 文件号='F1', 标题=title, 发文地区='浙江省', 地区='浙江省', 发文层级='省级',
                       制发机关='演练单位', 本件文号='演练〔2026〕1号', 公布='2026-12-20', 施行='2026-12-20',
                       状态='现行有效', 效力依据='第一条', 原件定位=loc, 正文='完整', 应取附件数=0,
                       原文链接='https://demo.example.invalid/article', 主体官网已核=True,
                       原件路径=rel, 摘要值=facts['摘要值'], 大小=facts['大小'])
        clause = dict(条款号='C1', 版本号='V1', 位置=loc, 原文短摘=text, **self.review)
        doc = dict(虚构示例=True, 范围号='DEMO', 文件版本=[version], 条款=[clause], 资金批次=records)
        b.write(root / 'results.json', doc)
        base, ctx = b._trace_prepare([root])
        index = deepcopy(base)
        if kind:
            index['节点'][0]['类型'] = kind
        return b._market_scan(base, ctx, index, self.day, 2026)

    def assert_held(self, report):
        self.assertTrue(report['商机'])
        self.assertEqual(report['汇总']['项目数'], 0)
        self.assertEqual(report['汇总']['有线索地区'], 0)
        self.assertEqual(report['汇总']['待定位'], len(report['商机']))
        for row in report['商机']:
            self.assertEqual(row['区划代码'], 'UNPLACED')
            self.assertEqual(row['优先级'], '待核')
            self.assertFalse(row['项目成立'])
            self.assertEqual(row['金额元'], '')
            self.assertTrue(row['拦截原因'])

    def test_implementation_is_distinct_from_issuing_province(self):
        report = self.scan([dict(self.budget, 行政代码='330604')])
        row, = report['商机']
        self.assertEqual((row['区划路径'], row['优先级'], row['金额元']), (self.scope, 'P2', '120000.00'))
        nodes = {r['代码']: r for r in report['区域']}
        for code in ('000000', '330000', '330600', '330604'):
            self.assertEqual(nodes[code]['辖区项目'], 1)
            self.assertEqual(nodes[code]['本级线索'], int(code == '330604'))

    def test_missing_implementation_never_inherits_funding_eligibility(self):
        for name, area in (('empty', ''), ('broad', '浙江省'), ('local', self.scope)):
            with self.subTest(area=area):
                budget = dict(self.budget, 适用地区=area)
                del budget['实施地区']
                self.assert_held(self.scan([budget], name=name))

    def test_mismatched_code_withholds_amount_and_priority(self):
        self.assert_held(self.scan([dict(self.budget, 行政代码='330624')]))

    def test_conflicting_codes_across_reprints_cannot_be_won_by_id_order(self):
        for name, codes in (('one', ('330604', '330624')), ('two', ('330624', '330604'))):
            with self.subTest(codes=codes):
                rows = [dict(self.budget, 记录号='R' + str(i), 行政代码=code) for i, code in enumerate(codes)]
                report = self.scan(rows, name=name)
                self.assertEqual(len(report['证据索引']), 2)
                self.assert_held(report)

    def test_unknown_index_type_is_an_unrated_signal(self):
        row, = self.scan([self.budget], kind='核查中')['商机']
        self.assertEqual((row['阶段'], row['优先级']), ('线索', '待核'))
        self.assertTrue(row['拦截原因'])

    def test_unrelated_policy_retains_evidence_only(self):
        report = self.scan([], title='单位办公室后勤管理办法')
        self.assertFalse(report['商机'])
        self.assertEqual(report['汇总']['有线索地区'], 0)
        evidence, = report['证据索引']
        self.assertTrue(evidence['已核'])

    def test_related_policy_remains_background_not_a_project(self):
        report = self.scan([], title='无人机巡检试点意见')
        row, = report['商机']
        self.assertEqual((row['阶段'], row['优先级']), ('政策', '观察'))
        self.assertFalse(row['项目成立'])
        self.assertEqual(report['汇总']['项目数'], 0)
