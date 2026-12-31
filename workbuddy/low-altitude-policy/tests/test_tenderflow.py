"""Synthetic procurement edges and as-of lot histories. No network or team writes."""
import copy
from datetime import date
import unittest

from test_automation import batch


def node(key, kind='招标', when='2030-03-01', **fields):
    row = dict(节点号=key, 项目号='P', 项目名称='虚构项目', 采购人='演示局', 实施地区='演示区',
               年度='2030', 标包='包一', 轮次='1', 业务编号='CG-10', 类型=kind, 动作='原始',
               日期=when, 截止日='2030-03-09' if kind == '招标' else '', 采购方式='公开招标',
               供应商='演示公司' if kind in ('结果', '合同') else '', 链接='https://test.invalid/' + key,
               已核=True)
    row.update(fields)
    return row


def edge(a, b, relation='确定结果', **fields):
    item = dict(上游=a, 下游=b, 关系=relation, 已核=True, 定位='演示第2行')
    item.update(fields)
    return item


def states(nodes, edges=(), day='2030-03-08'):
    saved = copy.deepcopy((nodes, edges))
    rows = batch._tender_status(nodes, edges, date.fromisoformat(day))
    if (nodes, edges) != saved:
        raise AssertionError('输入被修改')
    return {row['节点号']: row['状态'] for row in rows}


class TenderFlowTests(unittest.TestCase):
    def test_split_intent_and_as_of(self):
        records = [
            node('I', '意向', '2030-01-10', 业务编号='YX-20', 标包='项目整体'),
            node('A'), node('B', 标包='包二', 截止日='2030-04-30'),
            node('R', '结果', '2030-03-10'), node('C', '合同', '2030-03-11')]
        links = [edge('I', k, '招标实施', 跨号依据='引用 YX-20，转采购编号 CG-10') for k in 'AB']
        links += [edge('A', 'R'), edge('R', 'C', '签订合同')]
        for day, expected in [
            ('2029-12-31', {}),
            ('2030-02-20', {'I': '意向跟踪'}),
            ('2030-03-08', {'A': '招标窗口待核', 'B': '招标窗口待核'}),
            ('2030-03-09', {'A': '截止时刻待核', 'B': '招标窗口待核'}),
            ('2030-03-10', {'R': '结果已公告', 'B': '招标窗口待核'}),
            ('2030-03-11', {'C': '合同跟踪', 'B': '招标窗口待核'})]:
            self.assertEqual(states(records, links, day), expected)
            self.assertEqual(states(records[::-1], links[::-1], day), expected)
        records[3]['已核'] = False
        self.assertEqual(states(records, links, '2030-03-11'),
                         {'A': '待核', 'B': '招标窗口待核', 'C': '待核', 'R': '待核'})

    def test_cross_id_full_reference_and_domain(self):
        a = node('A')
        b = node('B', '结果', '2030-03-10', 业务编号='X-7')
        check = batch._tender_check
        for why in ('', '待核', 'CG-10', 'CG-100、X-7', 'CG-10、X-7-2', 'CG-10、XX-7'):
            self.assertTrue(check(a, b, edge('A', 'B', 跨号依据=why)))
        self.assertEqual(check(a, b, edge('A', 'B', 跨号依据='沿用 CG-10 改编为 X-7')), [])
        b.update(业务编号='CG-10', 链接='https://mirror.invalid/1')
        self.assertTrue(check(a, b, edge('A', 'B')))
        self.assertEqual(check(a, b, edge('A', 'B', 跨号依据='异站引用 CG-10 公告')), [])

    def test_identity_and_chronology(self):
        a = node('A')
        b = node('R', '结果', '2030-03-10')
        for field, value in [('项目号', 'Q'), ('采购人', '演示局二'), ('实施地区', '演示区二'),
                             ('年度', '2031'), ('标包', '包二'), ('轮次', '2'), ('业务编号', ''),
                             ('日期', '2030-02-29'), ('日期', '2030-02-28'), ('日期', '2030-03-08'),
                             ('供应商', '待核'), ('链接', '待核'), ('动作', '更正')]:
            with self.subTest(field=field, value=value):
                self.assertTrue(batch._tender_check(a, dict(b, **{field: value}), edge('A', 'R')))
        c = node('C', '合同', '2030-03-15', 供应商='另一公司')
        self.assertTrue(batch._tender_check(b, c, edge('R', 'C', '签订合同')))

    def test_closed_round_and_rebid(self):
        for action in ('废标', '流标', '终止', '撤销'):
            with self.subTest(action=action):
                records = [node('A'), node('R', '结果', '2030-03-02', 动作=action, 供应商=''),
                           node('B', '招标', '2030-03-03', 轮次='2', 业务编号='CG-11')]
                links = [edge('A', 'R', '终止'), edge('R', 'B', '重招', 跨号依据='CG-10 重招为 CG-11')]
                self.assertEqual(states(records, links), {'R': '已'+action, 'B': '招标窗口待核'})
                for rnd in ('1', '3', '', '二'):
                    self.assertTrue(batch._tender_check(records[1], dict(records[2], 轮次=rnd), links[1]))
                self.assertTrue(batch._tender_check(records[0], records[2], links[1]))
                self.assertEqual(states([records[2]]), {'B': '待核'})

    def test_corrected_deadline_no_fallback(self):
        rows = [node('A'), node('B', when='2030-03-04', 动作='更正', 截止日='2030-03-12')]
        links = [edge('A', 'B', '更正')]
        self.assertEqual(states(rows, links, '2030-03-11'), {'B': '招标窗口待核'})
        rows[1]['截止日'] = ''
        self.assertEqual(states(rows, links), {'B': '截止日待核'})
        rows[1]['已核'] = False
        self.assertEqual(states(rows, links), {'A': '待核', 'B': '待核'})

    def test_unchecked_or_ambiguous_result_freezes_only_plausible_scopes(self):
        rows = [node('A'), node('B', 标包='包二'), node('R', '结果', '2030-03-07', 已核=False)]
        self.assertEqual(states(rows), {'A': '待核', 'B': '招标窗口待核', 'R': '待核'})
        for lot in ('', '项目整体', '全部标包', '未分包'):
            rows[-1]['标包'] = lot
            self.assertEqual(set(states(rows).values()), {'待核'})
        rows[-1] = node('R', '结果', '2030-03-10')
        for extra in [dict(定位=''), dict(已核=False)]:
            self.assertEqual(states(rows, [edge('A', 'R', **extra)], '2030-03-12')['A'], '待核')

    def test_conflicting_branches_and_cycle(self):
        rows = [node('A'), node('X', 动作='更正'), node('Y', 动作='更正')]
        for links in [[edge('A', k, '更正') for k in 'XY'],
                      [edge('X', 'Y', '更正'), edge('Y', 'X', '更正')]]:
            self.assertEqual(states(rows, links), {'A': '待核', 'X': '待核', 'Y': '待核'})

    def test_missing_identity_and_ambiguous_round(self):
        a = node('A', 标包='包二')
        b = node('B', '结果', '2030-03-07', 项目号='', 业务编号='', 轮次='不详', 标包='包二')
        c = node('C', 采购人='另一采购人', 实施地区='另一地区')
        self.assertEqual(states([a, b, c]), {'A': '待核', 'B': '待核', 'C': '招标窗口待核'})

    def test_many_lots_same_notice(self):
        rows = [node('A' + str(i), 标包='包' + str(i)) for i in range(1000)]
        self.assertEqual(set(states(rows).values()), {'招标窗口待核'})
        rows.append(node('X', '结果', '2030-03-03', 标包='全部标包', 已核=False))
        self.assertEqual(set(states(rows).values()), {'待核'})

    def test_unverified_split_does_not_taint_verified_sibling(self):
        records = [node('I', '意向', 标包='项目整体'), node('A'), node('B', 标包='包二', 已核=False)]
        links = [edge('I', k, '招标实施') for k in 'AB']
        self.assertEqual(states(records, links), {'A': '招标窗口待核', 'B': '待核'})

    def test_channel_and_time(self):
        self.assertEqual(states([node('A', 采购方式='单一来源')]), {'A': '采购渠道待核'})
        self.assertEqual(states([node('A')], day='2030-03-10'), {'A': '结果待查'})
        self.assertFalse(states([node('P', '政策'), node('F', '预算')]))
