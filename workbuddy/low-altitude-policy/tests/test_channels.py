"""Offline pagination checks. All columns, snapshots and IDs are synthetic."""
import copy
import importlib.util
import json
from pathlib import Path
import tempfile
import unittest


SOURCE = Path(__file__).resolve().parents[1] / 'src' / 'low-altitude-policy' / 'scripts' / 'batch.py'
spec = importlib.util.spec_from_file_location('batch_channels', SOURCE)
batch = importlib.util.module_from_spec(spec)
spec.loader.exec_module(batch)


class ChannelTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.folder = Path(tmp.name)
        (self.folder / 'pages').mkdir()
        self.task = {'任务号': 'S1'}
        url = 'https://example.org/policy'
        self.channel = dict(任务号='S1', 子任务号='A', 机关='示例机关', 栏目='文件', 网址=url,
                            文种='意见', 起始='2025-01-01', 截止='2025-12-31',
                            适用理由='主管部门公开文件', 证据='pages/A.json')
        self.pages = []
        for i in (1, 2):
            path = f'pages/{i}.html'
            (self.folder / path).write_text(f'<p>Example {i} of 2</p>', encoding='utf8')
            self.pages.append(dict(页码=i, 网址=f'{url}?page={i}', 时间='2026-01-01T09:05:00+08:00',
                                   快照=path, 结果ID=[f'D{i}'], 下一页=i == 1))
        self.doc = dict(任务号='S1', 子任务号='A', 实际检索词='低空经济 实施意见',
                        页次记录=self.pages, 结束方式='末页', 结束依据='底部页数为2，共2页',
                        去向={'D1': '版本:V1', 'D2': '缺口：G1'})
        self.refs = {'版本': {'V1'}, '缺口': {'G1'}}
        self.row = dict(任务号='S1', 状态='已查', 入口=url, 末页确认=True,
                        实际检索词=self.doc['实际检索词'], 证据=self.channel['证据'], 候选数=2, 已处置数=2)

    def save(self, channel, doc):
        (self.folder / channel['证据']).write_text(json.dumps(doc, ensure_ascii=False), encoding='utf8')

    def check(self, *more):
        self.save(self.channel, self.doc)
        return batch.channel_issues(self.folder, self.task, self.row, [self.channel, *more], self.refs)

    def test_valid_pages_and_zero_results(self):
        self.assertEqual(self.check(), [])
        self.pages.pop()
        self.pages[0].update(结果ID=[], 下一页=False)
        self.doc.update(去向={}, 结束依据='仅一页，显示0条记录')
        self.row.update(状态='零结果', 候选数=0, 已处置数=0)
        self.assertEqual(self.check(), [])
        self.pages.clear()
        self.assertTrue(self.check())

    def test_missing_duplicate_or_cross_task_channel(self):
        self.assertTrue(batch.channel_issues(self.folder, self.task, self.row, []))
        self.assertTrue(self.check(self.channel))
        self.doc['任务号'] = 'OTHER'
        self.assertTrue(self.check())
        self.doc.update(任务号='S1', 子任务号='OTHER')
        self.assertTrue(self.check())

    def test_incomplete_or_duplicated_pages_cannot_finish(self):
        for patch in (dict(页码=3), dict(页码=1), dict(页码=True), dict(结果ID=['D1']),
                      dict(下一页=True), dict(下一页=0), dict(时间='2026-01-01'),
                      dict(网址=''), dict(快照='pages/not-found'), dict(快照='../x')):
            with self.subTest(patch=patch):
                prior = self.pages[-1]
                self.pages[-1] = {**prior, **patch}
                self.assertTrue(self.check())
                self.pages[-1] = prior
        (self.folder / 'pages/2.html').write_bytes((self.folder / 'pages/1.html').read_bytes())
        self.assertTrue(self.check())

    def test_date_boundary_requires_descending_dates_before_start(self):
        self.doc.update(结束方式='时间边界', 结束依据='按发布日期倒序，第二页末条已经早于起始日')
        self.pages[-1]['下一页'] = True
        self.assertTrue(self.check())
        self.pages[0]['结果日期'] = ['2025-02-01']
        self.pages[-1]['结果日期'] = ['2025-01-01']
        self.assertTrue(self.check())
        self.pages[-1]['结果日期'] = ['2024-12-31']
        self.assertEqual(self.check(), [])
        self.pages[0]['结果日期'] = ['2024-12-30']
        self.assertTrue(self.check())

    def test_missing_or_dangling_outcomes(self):
        for result in ({}, {'D1': '版本:V1'}, {'D1': '版本:V1', 'D3': '缺口:G1'},
                       {'D1': '版本:V1', 'D2': '缺口:G9'}, {'D1': '版本:V9', 'D2': '排除:非政策'},
                       {'D1': '版本:V1', 'D2': '排除:待核'}):
            with self.subTest(result=result):
                self.doc['去向'] = result
                self.assertTrue(self.check())
        self.doc['去向'] = {'D1': '版本:V1', 'D2': '排除:新闻报道'}
        self.assertEqual(self.check(), [])

    def test_multiple_channels_merge_ids_but_keep_primary_query_intact(self):
        second = dict(self.channel, 子任务号='B', 证据='pages/B.json', 网址='https://example.org/query')
        another = dict(copy.deepcopy(self.doc), 子任务号='B', 实际检索词='低空 政策')
        self.save(second, another)
        self.assertEqual(self.check(second), [])
        self.row.update(候选数=4, 已处置数=4)
        self.assertTrue(self.check(second))
        self.row.update(候选数=2, 已处置数=2, 实际检索词=another['实际检索词'])
        self.assertTrue(self.check(second))
        self.row.update(入口=second['网址'], 证据=second['证据'])
        self.assertEqual(self.check(second), [])
        another['去向']['D1'] = '排除:新闻报道'
        self.save(second, another)
        self.assertTrue(self.check(second))

    def test_duplicate_json_keys_and_invalid_task_fields_fail_closed(self):
        self.assertEqual(self.check(), [])
        path = self.folder / self.channel['证据']
        data = path.read_text(encoding='utf8')
        path.write_text('{"任务号":"S1",' + data[1:], encoding='utf8')
        self.assertTrue(batch.channel_issues(self.folder, self.task, self.row, [self.channel]))
        self.channel['截止'] = '2024-12-31'
        self.assertTrue(self.check())
        self.channel['截止'] = '2025-12-31'
        self.channel['机关'] = ''
        self.assertTrue(self.check())


if __name__ == '__main__':
    unittest.main()
