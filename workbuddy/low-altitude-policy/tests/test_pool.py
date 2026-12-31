"""Only explicitly shared, identical whole-column traversals may be pooled."""
import importlib.util
import json
from pathlib import Path
import tempfile
import unittest


SCRIPT = Path(__file__).resolve().parents[1] / 'src' / 'low-altitude-policy' / 'scripts' / 'batch.py'
SPEC = importlib.util.spec_from_file_location('batch_pool', SCRIPT)
batch = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(batch)


class PoolTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.folder = Path(tmp.name)
        tasks = [dict(任务号=f'T{i}', 地区=area, 检索组=f'G{i}', 种子词=f'词{i}')
                 for i,area in enumerate(['示例甲区', '示例甲区', '示例乙区', '示例乙区'])]
        self.plan = {'地区与检索组': tasks, '开始':'2025-01-01', '基准日':'2025-12-31'}
        self.scope = self.plan['范围号'] = batch.digest(self.plan)
        self.data = dict(范围号=self.scope, 检索日志=[dict(任务号=t['任务号'], 状态='部分') for t in tasks[::-1]])
        self.columns = [dict(任务号=t['任务号'], 子任务号=f'C{i}', 机关='示例机关', 栏目='政策',
                             文种='通知', 网址='https://example.org/list?id=1&year=2025',
                             起始='2025-01-01', 截止='2025-12-31', 证据=f'logs/{i}.json',
                             适用理由='主管机关', 分页方式='完整列表', 筛选条件='无')
                        for i,t in enumerate(tasks[:3])]

    def check(self, columns):
        target = self.folder / '栏目任务.json'
        target.write_text(json.dumps(dict(范围号=self.scope, 子任务=columns)), encoding='utf-8')
        before = (target.read_bytes(), json.dumps(self.data))
        out = batch.pool_channels(self.folder, self.plan, self.data)
        self.assertEqual(before, (target.read_bytes(), json.dumps(self.data)))
        self.assertEqual(list(self.folder.iterdir()), [target])
        self.assertCountEqual([item['子任务号'] for unit in out['分页批次'] for item in unit['回填']],
                              [col['子任务号'] for col in columns])
        return out

    def test_whole_list_reuses_pages_but_never_merges_group_outcomes(self):
        report = self.check(self.columns)
        self.assertEqual((report['计划组合'], report['已登记子任务'], report['分页批数']), (4, 3, 2))
        self.assertEqual(report['可少翻批数'], 1)
        self.assertEqual([item['任务号'] for item in report['待登记任务']], ['T3'])
        unit = report['分页批次'][0]
        self.assertRegex(unit['栏目键'], '^[a-f0-9]{64}$')
        self.assertEqual(unit['网址'], self.columns[0]['网址'])
        self.assertEqual([(r['任务号'], r['检索组'], r['证据']) for r in unit['回填']],
                         [('T0', 'G0', 'logs/0.json'), ('T1', 'G1', 'logs/1.json')])
        self.assertEqual(self.check(self.columns[::-1]), report)

    def test_missing_registration_means_no_assumed_reuse(self):
        report = self.check([])
        self.assertEqual(len(report['待登记任务']), 4)
        self.assertEqual(report['分页批次'], [])
        self.assertEqual(report['可少翻批数'], 0)

    def test_any_source_or_scope_change_keeps_work_separate(self):
        for field, value in [('机关','其他机关'), ('栏目','解读'), ('文种','意见'),
                             ('网址','https://example.org/list?id=2&year=2025'),
                             ('起始','2025-04-01'), ('截止','2025-06-30'),
                             ('筛选条件','只看公告'), ('来源地区','示例乙区')]:
            with self.subTest(field=field):
                second = {**self.columns[1], field:value}
                self.assertEqual(self.check([self.columns[0], second])['分页批数'], 2)

    def test_implicit_lists_and_keyword_search_are_never_pooled(self):
        for change in ({'分页方式':None}, {'筛选条件':None}, {'实际检索词':'低空'},
                       {'分页方式':'独立检索'}, {'筛选条件':'关键词=低空'},
                       {'网址':'https://example.org/list?keyword=policy'}):
            with self.subTest(change=change):
                out = self.check([{**c, **change} for c in self.columns[:2]])
                self.assertEqual(out['分页批数'], 2)
                self.assertFalse(any(b['可共享'] for b in out['分页批次']))

    def test_mixed_scope_and_duplicate_task_identity_fail_closed(self):
        self.data['范围号'] = 'other'
        with self.assertRaises(ValueError):
            self.check(self.columns)
        self.data['范围号'] = self.scope
        with self.assertRaises(ValueError):
            self.check([self.columns[0], self.columns[0]])


if __name__ == '__main__':
    unittest.main()

class SourceIsolation(unittest.TestCase):
    def test_one_blocked_column_does_not_close_a_region(self):
        import test_batch_cli as cli
        fixture=cli.BatchCliTests(methodName='test_plan_next_uses_task_id_and_prioritizes_unsearched')
        fixture.setUp()
        self.addCleanup(fixture.doCleanups)
        fixture.prepare_zero()
        cols=cli.read(fixture.columns)
        primary=cols['子任务'][0]
        second={**primary,'子任务号':'C-other','栏目':'另一栏目','证据':'logs/missing.json'}
        cols['子任务'].append(second)
        cli.save(fixture.columns,cols)
        (fixture.folder/primary['证据']).unlink()
        job=fixture.cli('next',fixture.folder)['本批'][0]
        def record(sid):
            entries=[]
            for idx in ('1','2'):
                rel='evidence/'+sid+idx+'.txt'
                (fixture.folder/rel).write_text(sid+idx,encoding='utf-8')
                entries.append(dict(编号=job['编号'],子任务号=sid,方法='来源'+idx,网址='https://example.org/'+sid+idx,
                                    结果='受阻',原因='示例',下一步='查其他来源',证据=rel))
            cli.save(fixture.folder/'note.json',dict(范围号=fixture.scope,记录=entries))
            return fixture.cli('next',fixture.folder,'--record','note.json')
        next_job=record(primary['子任务号'])['本批'][0]
        self.assertEqual(next_job['可续子任务'],['C-other'])
        self.assertEqual(record('C-other')['受限待核数'],1)
