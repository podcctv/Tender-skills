"""End-to-end offline tests of the batch CLI with a disposable synthetic workspace."""
import hashlib
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest


SCRIPT = Path(__file__).resolve().parents[1] / 'src' / 'low-altitude-policy' / 'scripts' / 'batch.py'
WINDOW = ('--start', '2025-01-01', '--as-of', '2025-12-31')


def read(path):
    return json.loads(path.read_text(encoding='utf-8'))


def save(path, value):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(value, ensure_ascii=False), encoding='utf-8')


class BatchCliTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.folder = self.root / '示例 批次'
        self.state = self.folder / '续查'
        self.columns = self.folder / '栏目任务.json'
        self.results = self.folder / 'results.json'
        output = self.cli('plan', '--region', '示例省', '--group', 'Q-B02',
                          '--topic', '低空经济', *WINDOW, '--out', self.folder)
        self.scope = output['范围号']
        self.tasks = read(self.folder / 'plan.json')['地区与检索组']
        self.assertEqual(len(self.tasks), 6)
        self.assertEqual(output['计划组合'], 6)
        self.assertEqual(read(self.columns), {'范围号': self.scope, '子任务': []})

    def cli(self, *args, expected=0):
        proc = subprocess.run([sys.executable, '-I', '-B', SCRIPT, *args],
                              capture_output=True, encoding='utf-8', cwd=self.root, timeout=30)
        self.assertEqual(proc.returncode, expected, (args, proc.stderr, proc.stdout[:400]))
        if expected == 2:
            self.assertNotIn('Traceback', proc.stderr)
            return proc.stderr
        return json.loads(proc.stdout)

    def prepare_zero(self):
        """Give each combination a distinct one-page source with no hits."""
        data = read(self.results)
        columns = []
        (self.folder / 'evidence').mkdir(exist_ok=True)
        for task, row in zip(self.tasks, data['检索日志']):
            key = task['任务号']
            column_id = 'C' + key
            url = f'https://example.org/{key}'
            proof = f'logs/{key}.json'
            image = f'evidence/{key}.html'
            query = task['地区'] + ' ' + task['种子词']
            columns.append(dict(任务号=key, 子任务号=column_id, 机关='示例机关', 栏目='政策文件',
                                文种='实施意见', 网址=url, 证据=proof, 起始=WINDOW[1], 截止=WINDOW[3],
                                适用理由='主管机关的公开文件栏目'))
            (self.folder / image).write_text(f'<p>{query} 共0条，共1页</p>', encoding='utf-8')
            page = dict(页码=1, 网址=url, 时间='2026-01-01T09:00:00+08:00', 快照=image,
                        结果ID=[], 下一页=False)
            doc = dict(任务号=key, 子任务号=column_id, 实际检索词=query, 页次记录=[page],
                       结束方式='末页', 结束依据='底部仅1页，无记录', 去向={})
            save(self.folder / proof, doc)
            row.update(状态='零结果', 入口=url, 实际检索词=query, 末页确认=True,
                       证据=proof, 候选数=0, 已处置数=0)
        save(self.columns, dict(范围号=self.scope, 子任务=columns))
        save(self.results, data)

    def test_plan_next_uses_task_id_and_prioritizes_unsearched(self):
        data = read(self.results)
        first = data['检索日志'][0]
        first.update(状态='部分', 实际检索词=self.tasks[0]['种子词'])
        data['检索日志'].reverse()
        save(self.results, data)
        before = self.results.read_bytes()
        out = self.cli('next', self.folder, '--limit', '2')
        self.assertEqual(out['可执行数'], 6)
        self.assertEqual([j['任务号'] for j in out['本批']], [t['任务号'] for t in self.tasks[1:3]])
        queue = read(self.state / '待办队列.json')
        self.assertEqual(queue['可执行'][-1]['对象'], first['任务号'])
        self.assertEqual(queue['可执行'][-1]['原状态'], '部分')
        for name in ('任务进度', '待办队列', '异常记录'):
            report = read(self.state / (name + '.json'))
            self.assertEqual(report['范围号'], self.scope)
            self.assertEqual(report['快照号'], out['快照号'])
        self.assertEqual(self.results.read_bytes(), before)
        self.assertEqual(self.cli('next', self.folder)['快照号'], out['快照号'])
        self.cli('next', self.folder, '--limit', '0', expected=2)

    def test_reject_login_page_and_changed_snapshot_at_zero_results(self):
        self.prepare_zero()
        key=self.tasks[0]['任务号']
        snapshot=self.folder / 'evidence' / (key+'.html')
        snapshot.write_text('<html><title>403 Forbidden</title></html>', encoding='utf-8')
        self.assertEqual(self.cli('audit',self.folder,'--strict',expected=3)['未齐组合'],1)
        snapshot.write_text('example',encoding='utf-8')
        evidence=self.folder / 'logs' / (key+'.json')
        log=read(evidence)
        log['页次记录'][0]['快照摘要']='0'*64
        save(evidence,log)
        self.assertEqual(self.cli('audit',self.folder,'--strict',expected=3)['未齐组合'],1)

    def test_record_resume_deduplicate_and_reopen_limited_work(self):
        self.prepare_zero()
        data = read(self.results)
        data['检索日志'][0].update(状态='部分', 末页确认=False)
        save(self.results, data)
        item = self.cli('next', self.folder)['本批'][0]
        record = 'logs/attempt.json'

        def submit(method, key):
            path = f'evidence/attempt-{key}.txt'
            (self.folder / path).write_text('Synthetic search ' + key, encoding='utf-8')
            entry = dict(编号=item['编号'], 方法=method, 网址='https://example.org/search/' + key,
                         结果='无新增', 原因='未返回新的候选', 下一步='复核其他官方来源', 证据=path)
            save(self.folder / record, dict(范围号=self.scope, 记录=[entry]))
            return self.cli('next', self.folder, '--record', record)

        first = submit('全文', '1')
        retry = self.cli('next', self.folder, '--record', record)
        self.assertEqual(retry['快照号'], first['快照号'])
        self.assertEqual(retry['本批'][0]['尝试次数'], 1)
        resumed = self.cli('next', self.folder)
        self.assertEqual(resumed['本批'][0]['断点']['方法'], '全文')
        self.assertEqual(resumed['本批'][0]['断点']['下一步'], '复核其他官方来源')
        same = submit('全文', '2')
        self.assertEqual(same['受限待核数'], 0)
        held = submit('文号', '3')
        self.assertEqual((held['可执行数'], held['受限待核数']), (0, 1))
        self.assertEqual(held['本批'], [])
        self.assertEqual(held['检查结论'], '未完成')
        self.assertEqual(held['下一动作'], '仅能交付受限结果')
        self.assertEqual(self.cli('audit', self.folder, '--strict', expected=3)['未齐组合'], 1)
        history = read(self.state / '任务进度.json')['尝试记录'][item['编号']]
        self.assertEqual(len(history), 3)
        (self.folder / history[-1]['证据']).write_text('changed', encoding='utf-8')
        again = self.cli('next', self.folder)
        self.assertEqual((again['可执行数'], again['受限待核数']), (1, 0))
        self.assertEqual(again['本批'][0]['编号'], item['编号'])

    def test_strict_zero_results_and_missing_snapshot_reopens_one_task(self):
        initial = self.cli('audit', self.folder, '--strict', expected=3)
        self.assertEqual(initial['未齐组合'], 6)
        self.prepare_zero()
        report = self.cli('audit', self.folder, '--strict')
        self.assertEqual(report['其中零结果'], 6)
        self.assertEqual(report['分页记录通过数'], 6)
        self.assertEqual(report['提示数'], 0)
        self.assertEqual(self.cli('next', self.folder)['本批'], [])
        key = self.tasks[0]['任务号']
        relative = f'evidence/{key}.html'
        path = self.folder / relative
        body = path.read_bytes()
        facts = self.cli('hash', self.folder, relative)[0]
        self.assertEqual(facts['摘要值'], hashlib.sha256(body).hexdigest())
        path.unlink()
        failed = self.cli('audit', self.folder, '--strict', expected=3)
        self.assertEqual(failed['其中零结果'], 5)
        self.assertEqual(failed['未齐组合'], 1)
        todo = self.cli('next', self.folder)['本批']
        self.assertEqual([job['对象'] for job in todo], [key])
        self.assertEqual(todo[0]['未核子任务'], ['C' + key])
        path.write_bytes(body)
        self.assertEqual(self.cli('audit', self.folder, '--strict')['提示数'], 0)

    def test_frozen_channels_cannot_be_removed_or_rewritten(self):
        self.prepare_zero()
        self.cli('next', self.folder)
        original = self.columns.read_bytes()
        frozen = (self.state / '任务进度.json').read_bytes()
        for op in ('remove', 'rewrite'):
            with self.subTest(op=op):
                changed = json.loads(original)
                if op == 'remove':
                    changed['子任务'].pop()
                else:
                    changed['子任务'][0]['栏目'] = '无关栏目'
                save(self.columns, changed)
                self.cli('next', self.folder, expected=2)
                self.cli('audit', self.folder, '--strict', expected=2)
                self.assertEqual((self.state / '任务进度.json').read_bytes(), frozen)
        self.columns.write_bytes(original)
        self.assertEqual(self.cli('next', self.folder)['可执行数'], 0)

    def test_time_gap_independent_of_matched_log_counts(self):
        self.prepare_zero()
        info = read(self.columns)
        info['子任务'][0]['起始'] = '2025-01-02'
        save(self.columns, info)
        out = self.cli('audit', self.folder, '--strict', expected=3)
        self.assertEqual(out['未齐组合'], 1)
        self.assertIn('2025-01-01', ' '.join(out['提示']))

    def test_fork_is_independent_and_preserves_legacy_data(self):
        self.prepare_zero()
        self.cli('next', self.folder)
        target = self.root / '独立副本'
        before = {p.relative_to(self.folder): p.read_bytes() for p in self.folder.rglob('*') if p.is_file()}
        self.cli('fork', self.folder, '--out', self.folder / 'nested', expected=2)
        result = self.cli('fork', self.folder, '--out', target)
        self.assertEqual(result['范围号'], self.scope)
        self.cli('fork', self.folder, '--out', target, expected=2)
        self.assertEqual(self.cli('audit', target, '--strict')['提示数'], 0)
        for path, body in before.items():
            if path.parts[0] in ('logs', 'evidence') or len(path.parts) == 1:
                self.assertEqual((target / path).read_bytes(), body)
        (target / 'results.json').write_text('{}', encoding='utf-8')
        for path, body in before.items():
            self.assertEqual((self.folder / path).read_bytes(), body)

    def test_legacy_replay_treats_old_success_as_unverified_leads(self):
        self.prepare_zero()
        export = self.root / 'export'
        self.cli('audit', self.folder, '--strict', '--export', export)
        csv = export / '01_检索日志.csv'
        original = csv.read_bytes()
        target = self.root / 'replay'
        out = self.cli('replay', csv, *WINDOW, '--out', target)
        self.assertEqual(out['恢复线索'], 6)
        self.assertNotEqual(out['范围号'], self.scope)
        self.assertEqual(csv.read_bytes(), original)
        rows = read(target / 'results.json')['检索日志']
        self.assertTrue(all(row['原状态'] == '零结果' and row['状态'] == '部分'
                            and row['末页确认'] is False and row['候选数'] is None for row in rows))
        self.assertEqual(self.cli('audit', target, '--strict', expected=3)['未齐组合'], 6)


if __name__ == '__main__':
    unittest.main()
