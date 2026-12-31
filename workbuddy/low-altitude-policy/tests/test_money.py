"""Offline checks for independent fiscal and procurement amounts. All data are fictional."""
import unittest
import test_automation as auto


def record(key, stage='预算', role='财政预算', value='100', **kw):
    return {**dict(节点号=key, 项目号='P1', 项目名称='演练巡检', 实施地区='演练省/样例市', 采购人='甲单位',
                   年度='2026', 轮次='' if stage in ('预算', '意向', '资金') else '1',
                   标包='项目整体', 业务编号='TEST-'+stage, 类型=stage, 金额性质=role, 金额=value,
                   币种='CNY', 单位='万元', 已核=True, 日期='2026-04-01', 动作='原始',
                   来源批次='演练01', 定位='附表行'+key, 原件摘要='a'*64), **kw}


def link(a, b, kind, verified=True):
    return dict(上游=a, 下游=b, 关系=kind, 已核=verified)


def reconcile(nodes, edges=()):
    return auto.batch._money_reconcile(nodes, edges)


class MoneyTests(unittest.TestCase):
    def test_decimal_conversion(self):
        for val, unit, expected in [('1,100.02', '元', '1100.02'), ('1.234567', '万元', '12345.67'),
                                     ('9.0000000001', '亿元', '900000000.01'), ('0.00000001', '百万元', '0.01'),
                                     ('0.00001', '千元', '0.01'), (0, '元', '0.00'),
                                     (9007199254740993, '元', '9007199254740993.00')]:
            with self.subTest(value=val):
                self.assertEqual(reconcile([record('a', value=val, 单位=unit, 币种='人民币')])['汇总'][0]['金额元'], expected)

    def test_invalid_amounts(self):
        for val in (None, '', 0.1, True, '约10', '1-2', '1.002', '-1', '2e4', '8%', '10,10.0', '200元/架', 'NaN'):
            with self.subTest(value=val):
                out = reconcile([record('a', value=val, 单位='元')])
                self.assertFalse(out['汇总'])
                self.assertTrue(out['提示'])
        self.assertFalse(reconcile([record('a', 币种='USD'), record('b', 单位='万')])['汇总'])

    def test_background_and_evidence(self):
        rows = [record('a', '政策', '奖补上限'), record('b', '预算', '计划总投资'),
                record('c', '资金', '专项资金池'), record('d', '意向', '意向金额'),
                record('e', 已核=False), record('f', 业务编号=''), record('g', '结果', '成交金额', 轮次='')]
        result = reconcile(rows)
        self.assertEqual([x['节点号'] for x in result['汇总']], ['d'])
        self.assertTrue(all(x['处理'] == '不计' for x in result['明细'] if x['节点号'] != 'd'))
        self.assertNotIn('可投', str(result))
        self.assertNotIn('余额', str(result))

    def test_no_implicit_link_or_project_sum(self):
        nodes = [record('a'), record('b', '招标', '最高限价', 200), record('c', '结果', '成交金额', 300)]
        edges = [link('a', 'b', '招标实施', False), link('b', 'c', '确定结果', False)]
        result = reconcile(nodes, edges)
        self.assertEqual(len(result['汇总']), 3)
        self.assertFalse(result['提示'])
        for items in result.values():
            self.assertTrue(all(isinstance(value, str) for x in items for value in x.values()))

    def test_same_title_different_project_or_scope(self):
        for change in [dict(项目号='P2'), dict(采购人='乙单位'), dict(实施地区='演练省/异地市'),
                       dict(年度='2027'), dict(轮次='2'), dict(标包='包二')]:
            with self.subTest(change=change):
                r = record('x', '招标', '最高限价', 100, 标包='包一')
                s = record('y', '结果', '成交金额', 120, **{'标包':'包一', **change})
                out = reconcile([r, s], [link('x', 'y', '确定结果')])
                self.assertEqual(len(out['汇总']), 2)
                self.assertFalse(out['提示'])

    def test_adjustment_and_republication(self):
        nodes = [record('a'), record('b', value='1000000', 单位='元', 来源批次='演练02'),
                 record('c', '预算', '调整后预算', 90, 动作='调整', 日期='2026-05-01', 业务编号='TEST-调'),
                 record('d', '意向', '意向金额', 100), record('e', '招标', '最高限价', 95)]
        edges = [link('b', 'c', '预算调整'), link('a', 'd', '采购意向'), link('d', 'e', '招标实施')]
        out = reconcile(nodes, edges)
        self.assertEqual(out, reconcile(nodes[::-1], edges[::-1]))
        self.assertEqual({x['阶段']:x['金额元'] for x in out['汇总']},
                         {'预算':'900000.00', '意向':'1000000.00', '招标':'950000.00'})
        self.assertEqual([x['处理'] for x in out['明细']][:3], ['历史', '重复', '计入'])
        self.assertEqual([(x['代码'], x['节点号']) for x in out['提示']], [('超额复核','c|e')])

    def test_adjustment_fail_closed(self):
        change = record('y', '预算', '调整后预算', 110, 动作='调整')
        out = reconcile([record('a'), change], [link('a','y','预算调整',False)])
        self.assertEqual(out['汇总'][0]['金额元'], '')
        self.assertEqual(out['汇总'][0]['状态'], '待核')
        self.assertEqual(out['提示'][0]['代码'], '变更待核')
        out = reconcile([record('a'), {**change,'金额性质':'增减额'}], [link('a','y','预算调整')])
        self.assertEqual(out['汇总'][0]['金额元'], '')
        self.assertEqual(out['汇总'][0]['状态'], '待核')

    def test_duplicate_award_and_distinct_contract(self):
        rows = [record('a', '结果', '中标金额', 82), record('b', '结果', '成交金额', 82),
                record('c', '合同', '合同金额', 83)]
        out = reconcile(rows, [link('b','c','签订合同')])
        self.assertEqual(len(out['汇总']), 2)
        self.assertEqual(out['提示'][0]['代码'], '超额复核')

    def test_conflicting_amounts(self):
        for kw in [dict(value=105), dict(业务编号='TEST-异号')]:
            rows = [record('a'),record('b', **kw)]
            out = reconcile(rows)
            self.assertEqual(out['汇总'][0]['金额元'], '')
            self.assertEqual(out['提示'][0]['代码'], '金额冲突')

    def test_whole_and_parts(self):
        a = record('a', '招标', '最高限价', 70, 标包='包一')
        b = record('b', '招标', '最高限价', 20, 标包='包二')
        c = record('c', '招标', '最高限价', 100)
        out = reconcile([a,b,c])
        self.assertEqual(out['汇总'][0]['金额元'], '1000000.00')
        self.assertEqual(out['汇总'][0]['节点号'], 'c')
        out = reconcile([a,b])
        self.assertEqual(out['汇总'][0]['金额元'], '900000.00')
        self.assertEqual(out['汇总'][0]['取值范围'], '已核标包小计')
        for kw in [dict(金额=50), dict(标包='未分包')]:
            out = reconcile([a,b,{**c,**kw}])
            self.assertEqual(out['汇总'][0]['金额元'], '')
            self.assertEqual(out['提示'][0]['代码'], '金额冲突')

    def test_per_lot_limits_and_procurement_budget(self):
        nodes = [record('a'), record('b', '招标', '最高限价', 80, 标包='包一'),
                 record('c', '招标', '最高限价', 25, 标包='包二'),
                 record('d', '招标', '采购预算', 100), record('e', '结果', '成交金额', 27, 标包='包二')]
        edges = [link('a', 'b', '招标实施'), link('a', 'c', '招标实施'), link('c', 'e', '确定结果')]
        out = reconcile(nodes, edges)
        self.assertEqual(len(out['汇总']), 4)
        self.assertEqual([x['节点号'] for x in out['提示']], ['a|b|c','b|c|d','c|e'])

    def test_correction_and_termination_with_rebid(self):
        nodes = [record('a', '招标', '最高限价'), record('b', '招标', '最高限价', 80, 动作='更正'),
                 record('c', '结果', '', '', 动作='废标'), record('d', '招标', '最高限价', 75, 轮次='2')]
        edges = [link('a','b','更正'), link('b','c','终止'), link('c','d','重招')]
        out = reconcile(nodes, edges)
        self.assertEqual([x['节点号'] for x in out['汇总']], ['d'])

    def test_reuse_of_same_original_locator(self):
        nodes = [record('a', 定位='第1行'), record('b', 项目号='P2', 定位='第1行')]
        out = reconcile(nodes)
        self.assertTrue(all(x['状态'] == '待核' for x in out['汇总']))
        self.assertIn('原件复用待核', [x['代码'] for x in out['提示']])

    def test_part_limit_checked_even_with_whole(self):
        nodes = [record('a', '招标', '最高限价', 100),
                 record('b', '招标', '最高限价', 40, 标包='包一'),
                 record('c', '结果', '成交金额', 42, 标包='包一')]
        result = reconcile(nodes, [link('b', 'c', '确定结果')])
        self.assertEqual([x['节点号'] for x in result['提示']], ['b|c'])
        self.assertEqual([x['金额元'] for x in result['汇总'] if x['阶段']=='招标'], ['1000000.00'])

    def test_cyclic_adjustments_not_accepted(self):
        nodes = [record(k, '预算', '调整后预算', v, 动作='调整') for k,v in [('a', 90), ('b', 80)]]
        out = reconcile(nodes, [link('a','b','预算调整'), link('b','a','预算调整')])
        self.assertFalse(out['汇总'])
        self.assertEqual([x['代码'] for x in out['提示']], ['变更待核','变更待核'])

    def test_different_suppliers_are_not_reposts(self):
        out = reconcile([record('a','结果','成交金额',供应商='甲公司'), record('b','结果','成交金额',供应商='乙公司')])
        self.assertEqual(out['汇总'][0]['金额元'], '')
        self.assertEqual(out['提示'][0]['代码'], '金额冲突')

    def test_lot_failures_leave_other_lots_intact(self):
        rows = [record('a','招标','最高限价',35,标包='包一'), record('b','招标','最高限价',55,标包='包二'),
                record('c','结果','',None,标包='包一',动作='流标')]
        out = reconcile(rows, [link('a','c','确定结果')])
        self.assertEqual([(x['节点号'], x['金额元']) for x in out['汇总']], [('b','550000.00')])
