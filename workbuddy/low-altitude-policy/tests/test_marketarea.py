"""Offline drill-down and roll-up checks against the embedded area snapshots."""
import unittest

import test_automation as auto

b = auto.batch


class MarketAreaTests(unittest.TestCase):
    def test_parent_edges_and_level_are_catalog_facts(self):
        nodes, lookup = b._marketarea_locations(2026)
        data, paths = b._catalog(2026)
        self.assertEqual(nodes.keys(), paths.keys() | {'UNPLACED'})
        self.assertEqual(len(nodes), 3216)
        self.assertEqual(lookup['国家'], '000000')
        self.assertEqual(nodes['000000']['上级'], '')
        for code in nodes.keys() - {'000000', 'UNPLACED'}:
            name, parent, level = data[code]
            self.assertEqual(lookup[paths[code]], code)
            self.assertEqual(nodes[code]['上级'], parent)
            self.assertEqual(nodes[code]['层级'], b._CAT_LVL[level])
            self.assertEqual(nodes[code]['名称'], name)
        for code, parent in [('330604', '330600'), ('330681', '330600'), ('110105', '110000'),
                             ('429004', '420000'), ('659013', '650000')]:
            self.assertEqual(nodes[code]['层级'], '县级')
            self.assertEqual(nodes[code]['上级'], parent)
        self.assertEqual(nodes['460400']['层级'], '市级')
        self.assertFalse(any(r['上级'] == '460400' for r in nodes.values()))

    def test_names_and_historical_boundaries(self):
        _, old = b._marketarea_locations(2024)
        _, new = b._marketarea_locations(2026)
        self.assertEqual(old['重庆市/江北区'], '500105')
        self.assertNotIn('重庆市/江北区', new)
        self.assertNotIn('重庆市/两江新区', old)
        self.assertEqual(new['重庆市/两江新区'], '500157')
        self.assertNotIn('新疆维吾尔自治区/草湖市', old)
        for lookup in (old, new):
            self.assertEqual(lookup['浙江省/宁波市/江北区'], '330205')
            self.assertNotIn('江北区', lookup)

    @staticmethod
    def item(clue, place, tier='P1', project=None, code=''):
        return dict(线索号=clue, 项目键=project or clue, 实施地区=place, 行政代码=code,
                    优先级=tier, 已核=tier != '待核', 阶段='需求', 领域=['巡检服务'],
                    发文地区='国家', 采购人='某省采购中心')

    def test_rollup_counts_once_at_every_level(self):
        rows = [
            self.item('A', '国家', '观察'),
            self.item('B', '浙江省', 'P2'),
            self.item('C', '浙江省/绍兴市', 'P1'),
            self.item('D', '浙江省/绍兴市/上虞区', 'P0', 'DEMO', '330604'),
            self.item('E', '浙江省/绍兴市/上虞区', 'P1', 'DEMO'),
            self.item('F', '浙江省/绍兴市/新昌县', 'P1', 'DEMO'),
            self.item('G', '浙江省/绍兴市/诸暨市', '关闭'),
            self.item('H', '湖北省/仙桃市', '存量'),
            self.item('I', '北京市/朝阳区', '待核'),
            self.item('J', '江北区', '待核'),
            self.item('K', '香港特别行政区', '观察'),
        ]
        rows.append(dict(rows[3]))
        result = b._marketarea_rollup(rows, 2026)
        nodes = {n['代码']: n for n in result}
        self.assertEqual(rows[3], rows[-1])
        self.assertEqual(result, b._marketarea_rollup(list(reversed(rows)), 2026))
        self.assertEqual(rows[3]['区划代码'], '330604')
        self.assertEqual(rows[3]['区划路径'], rows[3]['实施地区'])
        self.assertEqual(rows[9]['区划代码'], 'UNPLACED')
        self.assertEqual(rows[10]['区划提示'], '仅单列省级')
        self.assertEqual(len(nodes), 3216)
        for code, expected in {
            '000000': (1, 11, 9, 9), '330000': (1, 6, 4, 5), '330600': (1, 5, 3, 4),
            '330604': (2, 2, 1, 1), '330602': (0, 0, 0, 0), '420000': (0, 1, 1, 1),
            '110000': (0, 1, 1, 1), '810000': (1, 1, 1, 1), 'UNPLACED': (1, 1, 1, 0),
        }.items():
            self.assertEqual(tuple(nodes[code][k] for k in ('本级线索','辖区线索','辖区项目','有线索地区')), expected)
        self.assertEqual(nodes['330600']['P0'], 1)
        self.assertEqual(nodes['330600']['P1'], 3)
        self.assertEqual(nodes['000000']['辖区已核'], 9)
        children = {}
        for n in result:
            self.assertEqual(n['辖区线索'], sum(n[p] for p in b._marketarea_priorities))
            children[n['上级']] = children.get(n['上级'], 0) + n['辖区线索']
        for n in result:
            self.assertEqual(n['辖区线索'], n['本级线索'] + children.get(n['代码'], 0))

    def test_unresolved_implementation_never_inherits_issuer_or_nearby_area(self):
        invalid = [
            ('',''), ('浙江省/绍兴市/滨海新区', ''), ('江北区', ''), ('浙江省/绍兴市', '330604'),
            ('重庆市/江北区', ''), ('浙江省/绍兴市/越城区', 330602), ('', 'UNPLACED'), ('', '999999'),
            ('湖北省/武汉市/仙桃市', '429004'), (['浙江省'], ''), ('国家/浙江省', ''), ('', 0),
        ]
        rows = [self.item(str(i), area, '待核', code=code) for i, (area, code) in enumerate(invalid)]
        nodes = {n['代码']: n for n in b._marketarea_rollup(rows, 2026)}
        self.assertTrue(all(r['区划路径'] == '待定位' and r['区划提示'] for r in rows))
        self.assertIn('历史归属', rows[4]['区划提示'])
        self.assertIn('冲突', rows[3]['区划提示'])
        self.assertEqual(nodes['000000']['辖区线索'], len(rows))
        self.assertEqual(nodes['000000']['本级线索'], 0)
        self.assertEqual(nodes['000000']['有线索地区'], 0)
        self.assertEqual(nodes['UNPLACED']['本级线索'], len(rows))

    def test_explicit_code_only_and_cross_year_recalculation(self):
        rows = [self.item('A', '', code='659013'), self.item('B', '重庆市/江北区'),
                self.item('C', '', code='000000')]
        b._marketarea_rollup(rows, 2024)
        self.assertEqual([r['区划代码'] for r in rows], ['UNPLACED', '500105', '000000'])
        b._marketarea_rollup(rows, 2026)
        self.assertEqual([r['区划代码'] for r in rows], ['659013', 'UNPLACED', '000000'])
        self.assertEqual(rows[0]['区划路径'], '新疆维吾尔自治区/草湖市')
        self.assertEqual(rows[0]['实施地区'], '')

    def test_zero_observed_is_not_a_coverage_claim(self):
        result = b._marketarea_rollup([], 2026)
        self.assertEqual(len(result), 3216)
        for n in result:
            self.assertEqual(n['本级线索'] + n['辖区线索'] + n['辖区项目'] + n['有线索地区'], 0)
            self.assertIn('覆盖待核', n['数据提示'])
            self.assertNotIn('金额', n)

    def test_reject_conflicting_or_invalid_keys_without_partial_mutation(self):
        a = self.item('A', '浙江省')
        for changes in (dict(实施地区='湖北省'), dict(优先级='P0'), dict(项目键='B'), dict(线索号=''),
                        dict(项目键=''), dict(优先级='X')):
            with self.assertRaises(ValueError):
                b._marketarea_rollup([a, {**a, **changes}], 2026)
            self.assertNotIn('区划代码', a)
        with self.assertRaises(ValueError):
            b._marketarea_rollup([a], 2030)

    def test_context_without_a_project_is_a_clue_only(self):
        rows = [
            {**self.item('A', '国家', '观察'), '项目成立': False, '项目键': ''},
            {**self.item('B', '浙江省', '待核'), '项目成立': False},
            {**self.item('C', '浙江省/绍兴市', 'P2'), '项目成立': True},
            self.item('D', '浙江省/绍兴市', 'P1'),
        ]
        nodes = {n['代码']: n for n in b._marketarea_rollup(rows, 2026)}
        self.assertEqual(nodes['000000']['辖区线索'], 4)
        self.assertEqual(nodes['000000']['辖区项目'], 2)
        self.assertEqual(nodes['000000']['有线索地区'], 3)
        self.assertEqual(nodes['330000']['辖区项目'], 2)
        self.assertEqual(nodes['330000']['本级线索'], 1)
        with self.assertRaises(ValueError):
            b._marketarea_rollup([{**rows[1], '项目成立': 'false'}], 2026)

    def test_every_catalog_path_reaches_the_root_once(self):
        for year in range(2023, 2027):
            paths = b._catalog(year)[1]
            rows = [self.item(code, path, code=code) for code, path in paths.items()]
            result = b._marketarea_rollup(rows, year)
            self.assertEqual(result[0]['代码'], '000000')
            self.assertEqual(result[0]['辖区线索'], len(paths))
            self.assertEqual(result[0]['有线索地区'], len(paths))
            self.assertEqual(result[-1]['代码'], 'UNPLACED')
            self.assertEqual(result[-1]['辖区线索'], 0)
            self.assertTrue(all(r['区划代码'] == r['线索号'] for r in rows))
            for n in result:
                self.assertEqual(n['辖区项目'], n['辖区线索'])
                self.assertEqual(n['辖区项目'], n['有线索地区'])
