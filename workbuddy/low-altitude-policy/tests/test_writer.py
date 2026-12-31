"""Synthetic 18-column snapshots. No network access."""
import argparse
import csv
import importlib.util
import json
import tempfile
import unittest
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest.mock import patch

SCRIPT = Path(__file__).resolve().parents[1] / 'src/low-altitude-policy/scripts/batch.py'
SPEC = importlib.util.spec_from_file_location('batch_writer', SCRIPT)
batch = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(batch)


class WriterTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.now = datetime(2030, 2, 2, 10, tzinfo=timezone(timedelta(hours=8)))
        self.node = 'a'*32
        for mock in (patch.object(batch,'_board_time', side_effect=lambda:self.now),
                     patch.object(batch,'_collab_home', side_effect=lambda:(self.root,self.node))):
            mock.start()
            self.addCleanup(mock.stop)
        self.binding = dict(角色='负责人',成员名='主管',负责人='主管',节点=self.node,子表标识='grid',
                            表标识='file',空间标识='space',根目录标识='folder',目标='资料库/团队资料/示例组/示例库')
        setup = {k:self.binding[k] for k in ('表标识','空间标识','根目录标识','目标','节点')}
        event = self.event
        self.rows = [event(类型='配置',操作端='主管',动作='初始化',数据=setup),
                     event(类型='成员',操作端='成员甲',动作='登记',数据={'节点':'b'*32}),
                     event(类型='任务',操作端='主管',执行端='成员甲',任务号='TASK',动作='发布',轮次='1',
                           状态='待领取',优先级='P1',地区='示例区',任务内容='相同, "内容"')]
        self.claim = self.make_claim(60)
        self.window = self.root/'window.json'

    def event(self, **data):
        return batch._board_event(时间=self.now.isoformat(), **data)

    def make_claim(self, minutes):
        prev = self.rows[-1]
        return batch._board_event(**dict(prev,记录号='',操作端='成员甲',动作='领取',状态='执行中',
                                       上一记录=prev['记录号'],期限=(self.now+timedelta(minutes=minutes)).isoformat()))

    def observe(self, written=False, **changes):
        data = dict(表标识='file',子表标识='grid',容量行数=200,容量列数=26,目标全空=not written,
                    已用区域='A1:R5' if written else 'A1:R4',目标区域='A5:R5',读取时间=self.now.isoformat())
        self.window.write_text(json.dumps(dict(data, **changes)), encoding='utf-8')

    def call(self, action='prepare', rows=None, delta=None, stopped=False, **bind):
        a = argparse.Namespace(action=action, window=self.window, stopped=stopped)
        return batch.auto_write(a,dict(self.binding, **bind),self.rows if rows is None else rows,
                                [self.claim] if delta is None else delta)

    def test_member_commit_checked_by_owner(self):
        self.observe()
        start = self.call()
        self.assertTrue(start['允许写入'])
        self.assertEqual(start['目标区域'],'A5:R5')
        self.assertEqual(next(csv.reader([start['数据行']])),[self.claim[k] for k in batch.BOARD_FIELDS])
        self.assertRaises(ValueError,self.call)
        self.assertRaises(ValueError,self.call,'confirm',self.rows+[self.claim])
        self.observe(True)
        for _ in range(2):
            result = self.call('confirm', self.rows+[self.claim])
            self.assertFalse(result['允许写入'])
            self.assertNotIn('数据行',result)
        self.assertRaises(ValueError,self.call)

    def test_transient_journal_metadata_is_observed_once(self):
        from types import SimpleNamespace
        import stat
        journal=self.root/'board-writer.sqlite3-journal'
        journal.touch()
        first=journal.lstat()
        with patch.object(Path,'lstat',side_effect=[first,FileNotFoundError()]) as probe:
            self.assertEqual(batch._guard_path(journal),journal)
            self.assertEqual(probe.call_count,1)
            self.assertEqual(batch._guard_path(journal),journal)
        for mode,links,flags in [(stat.S_IFLNK,1,0),(stat.S_IFREG,2,0),(stat.S_IFDIR,1,0),(stat.S_IFREG,1,0x400)]:
            bad=SimpleNamespace(st_mode=mode,st_nlink=links,st_file_attributes=flags)
            with patch.object(Path,'lstat',return_value=bad):
                self.assertRaises(ValueError,batch._guard_path,journal)
        with patch.object(Path,'lstat',side_effect=PermissionError):
            self.assertRaises(PermissionError,batch._guard_path,journal)

    def test_two_writers_and_unknown_outcome(self):
        self.observe()
        other = self.make_claim(75)
        def attempt(event):
            try:
                return self.call(delta=[event])['允许写入']
            except ValueError:
                return False
        with ThreadPoolExecutor(max_workers=2) as pool:
            grants = list(pool.map(attempt,[self.claim,other]))
        self.assertEqual(sum(grants),1)
        selected, blocked = (self.claim,other) if grants[0] else (other,self.claim)
        self.assertEqual(batch.writer_pending(self.binding),selected['记录号'])
        self.now += timedelta(seconds=30)
        self.assertRaises(ValueError,self.call,'resolve',delta=[selected],stopped=True)
        self.observe()
        self.assertRaises(ValueError,self.call,'resolve',delta=[selected])
        self.assertRaises(ValueError,self.call,'resolve',delta=[blocked],stopped=True)
        self.assertRaises(ValueError,self.call,delta=[blocked])
        self.assertFalse(self.call('resolve',delta=[selected],stopped=True)['允许写入'])
        self.assertRaises(ValueError,self.call,delta=[selected])
        self.assertIsNone(batch.writer_pending(self.binding))
        self.now += timedelta(seconds=1)
        self.observe()
        self.assertTrue(self.call(delta=[selected])['允许写入'])
        self.assertRaises(ValueError,self.call,delta=[blocked])

    def test_changed_prefix_wrong_tail_and_expiry_after_write(self):
        self.observe()
        self.call()
        self.observe(True)
        self.assertRaises(ValueError,self.call,'confirm',self.rows+[self.make_claim(75)])
        reordered = [self.rows[1],self.rows[0],self.rows[2],self.claim]
        self.assertRaises(ValueError,self.call,'confirm',reordered)
        changed = batch._board_event(**dict(self.rows[1],记录号='',评语='覆盖'))
        self.assertRaises(ValueError,self.call,'confirm',[self.rows[0],changed,self.rows[2],self.claim])
        self.now += timedelta(hours=1)
        self.observe(True)
        result = self.call('confirm',self.rows+[self.claim])
        self.assertIn('过期',result['状态'])
        self.assertFalse(result['允许写入'])

    def test_permissions_and_geometry(self):
        self.observe()
        for opts in [dict(角色='成员'),dict(成员名='成员甲'),dict(节点='b'*32),dict(根目录标识='other'),
                     dict(delta=[]),dict(delta=[self.claim]*2)]:
            self.assertRaises(ValueError,self.call,**opts)
        self.node='b'*32
        self.assertRaises(ValueError,self.call,节点=self.node)
        self.node='a'*32
        for opts in [dict(目标全空=False),dict(目标全空=1),dict(已用区域='A1:R3'),dict(容量行数=4),
                     dict(容量列数=17),dict(子表标识='other'),dict(目标区域='A6:R6'),dict(表标识='other')]:
            self.observe(**opts)
            self.assertRaises(ValueError,self.call)
        self.observe()
        self.now += timedelta(seconds=61)
        self.assertRaises(ValueError,self.call)
        self.now += timedelta(hours=1)
        self.observe()
        self.assertRaises(ValueError,self.call)


if __name__ == '__main__':
    unittest.main()
