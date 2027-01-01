"""Local CLI failures can only follow a current registered attempt, never an old job."""
import argparse
from contextlib import closing
from datetime import timedelta
import json
from pathlib import Path
import shutil
import sqlite3
import unittest
from unittest.mock import patch

import test_single_loop as simulated


b = simulated.b


class AttemptErrorScope(unittest.TestCase):
    def setUp(self):
        f = self.f = simulated.SingleLoop()
        self.addCleanup(f.doCleanups)
        f.setUp()
        f.start()
        self.c = f.c
        self.db = b._collab_home()[0]/'automation.sqlite3'
        self.folder = f.folder
        self.record = 'logs/sample.json'
        data = dict(编号='检索日志:S0001', 方法='政务公开栏目', 网址='https://example.gov.cn/columns',
                    证据='evidence/V002.pdf', 结果='进展', 原因='核过首屏', 下一步='继续翻页')
        b.write(f.folder/self.record, dict(范围号=b.read(f.folder/'plan.json')['范围号'], 记录=[data]))

    def failures(self):
        with closing(sqlite3.connect(self.db)) as con:
            rows = [json.loads(r[0]) for r in con.execute('SELECT rowdata FROM issue_outbox')]
        return [r for r in rows if r['任务内容'].startswith('断点 CLI_ERROR')]

    def fail_attempt(self, folder=None):
        before = self.c.sheet.read_bytes()
        with patch.object(b,'_evidencecare_pin',side_effect=ValueError('示例留存错误')) as pin:
            self.c.cli('next',folder or self.folder,'--record',self.record,reject=True)
            pin.assert_called_once()
        self.assertEqual(before, self.c.sheet.read_bytes())
        row, = self.failures()
        self.assertNotIn(str(self.folder),str(row))
        return row

    def test_error_from_live_attempt_is_reported_and_replayable(self):
        row = self.fail_attempt()
        self.assertEqual((row['任务号'],row['轮次']), (self.c.task,'1'))
        self.assertEqual(json.loads(row['数据'])['持有记录'],self.f.head)
        view = self.c.auto('resume','--run',self.f.run)
        packet, = [p for p in view['异常待投递'] if p['记录号']==row['记录号']]
        self.assertEqual(self.f.send('--packet',Path(packet['文件'])),row)
        self.assertFalse(self.failures())
        self.assertEqual(self.c.board('issues','--task',self.c.task,'--out',self.c.root/'failures.md')['异常记录行数'],1)

    def test_same_plan_in_unregistered_copy_is_unscoped(self):
        copy = self.c.work/'copy'
        shutil.copytree(self.folder,copy)
        self.assertFalse(self.fail_attempt(copy)['任务号'])

    def test_expired_grant_is_unscoped(self):
        self.c.now += timedelta(minutes=26)
        self.assertFalse(self.fail_attempt()['任务号'])

    def test_new_board_instruction_invalidates_old_grant(self):
        self.f.order('暂停采集')
        self.assertFalse(self.fail_attempt()['任务号'])

    def test_mismatched_history_is_unscoped(self):
        with closing(sqlite3.connect(self.db)) as con,con:
            con.execute("UPDATE issue_grants SET head='other'")
        self.assertFalse(self.fail_attempt()['任务号'])

    def test_read_only_next_never_inherits_scope(self):
        b._capture_error(argparse.Namespace(cmd='next',folder=self.folder,record=None),ValueError('示例错误'))
        row, = self.failures()
        self.assertFalse(row['任务号'])
        self.assertFalse(json.loads(row['数据'])['持有记录'])
