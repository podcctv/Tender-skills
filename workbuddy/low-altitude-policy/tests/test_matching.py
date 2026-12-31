"""Synthetic coverage for the offline assignment checks."""
import importlib.util
from pathlib import Path
import unittest

ROOT = Path(__file__).resolve().parents[1]
SRC = ROOT / 'src' / 'low-altitude-policy'
SPEC = importlib.util.spec_from_file_location('batch', SRC / 'scripts' / 'batch.py')
batch = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(batch)


class MatchingTests(unittest.TestCase):
    def setUp(self):
        self.tasks = {
            ident: {'任务号': ident, '地区': area, '检索组': group}
            for ident, area, group in (
                ('T-A', '样例省/样例市/甲样区', 'Q-C06'),
                ('T-B', '样例省/样例市/乙样县', 'Q-E01'),
                ('T-C', '样例省/样例市/乙样县', 'Q-F01'),
                ('T-D', '样例省/异地市/丙样区', 'Q-C04'),
                ('T-E', '样例省/样例市', 'Q-D03'),
                ('T-F', '国家', 'Q-B02'),
            )
        }

    def issues(self, ident, **row):
        task = self.tasks[ident]
        before = (task.copy(), row.copy())
        direct = batch.matching_issues(task, row, self.tasks)
        indexed = batch.matching_issues(task, row, self.tasks, batch.matching_index(self.tasks))
        self.assertEqual(direct, indexed)
        self.assertEqual(before, (task, row))
        return [detail.partition('：')[0] for detail in direct]

    def test_partial_rows_and_full_or_short_peer_names(self):
        for other in ('乙样县', '乙样'):
            self.assertEqual(self.issues('T-A', 状态='部分', 实际检索词=other + ' 机巢'), ['地区错配'])
        self.assertEqual(self.issues('T-A', 地区='甲样区', 实际检索词='甲样 自动机场'), [])
        self.assertEqual(self.issues('T-A', 实际检索词='甲样区 乙样县 联合起降场'), [])
        self.assertEqual(self.issues('T-A', 实际检索词='丙样区 机巢'), [])  # not a sibling
        self.assertEqual(self.issues('T-E', 实际检索词='甲样区 城市治理'), [])

    def test_explicit_fields_cannot_be_masked_by_matching_query(self):
        self.assertCountEqual(self.issues('T-A', 地区='样例省/异地市/甲样区', 检索组='Q-D03',
                                          实际检索词='甲样区 机巢'), ['地区错配', '检索组错配'])
        self.assertCountEqual(self.issues('T-A', 实际检索词='乙样县 申报公示'),
                              ['地区错配', '检索组错配'])

    def test_nonlocal_source_requires_evidence_without_excusing_wrong_query(self):
        args = dict(来源地区='样例省', 实际检索词='甲样区 机巢')
        self.assertEqual(self.issues('T-A', **args), ['来源错配'])
        self.assertEqual(self.issues('T-A', **args, 适用依据='待核'), ['来源错配'])
        self.assertEqual(self.issues('T-A', **args, 适用依据='附件三第2页列明甲样区'), [])
        args['实际检索词'] = '乙样 机巢'
        self.assertEqual(self.issues('T-A', **args, 适用依据='附件三第2页列明甲样区'), ['地区错配'])

    def test_unambiguous_subject_conflicts_only(self):
        self.assertEqual(self.issues('T-C', 实际检索词='乙样县 低空通感一体 基站'), ['检索组错配'])
        self.assertEqual(self.issues('T-C', 实际检索词='乙样县 低空通感一体 修订'), [])
        self.assertEqual(self.issues('T-B', 实际检索词='乙样县 专项资金 申报通知'), [])
        self.assertEqual(self.issues('T-A', 状态='未查', 实际检索词=None), [])
        self.assertEqual(self.issues('T-A', 实际检索词='样政发〔2025〕1号'), [])
        self.assertEqual(self.issues('T-F', 来源地区='全国', 实际检索词='样例省 低空实施意见'), [])

    def test_search_dictionary_does_not_flag_its_own_seed(self):
        dictionary = (SRC / 'references' / 'search.md').read_text(encoding='utf-8')
        for line in dictionary.splitlines():
            if line.startswith('| Q-'):
                group, _, terms, _ = (s.strip() for s in line.strip().strip('|').split('|'))
                with self.subTest(group=group):
                    self.tasks['T-F']['检索组'] = group
                    self.assertEqual(self.issues('T-F', 实际检索词=terms), [])


if __name__ == '__main__':
    unittest.main()
