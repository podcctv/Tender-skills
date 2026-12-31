"""Replay the final acknowledgement, process exit and closed-window retry with synthetic profiles."""
import argparse
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from datetime import timedelta
import json
from pathlib import Path
import sqlite3
import unittest
from unittest.mock import patch

import test_incidents as reports

batch = reports.solo.batch


class FinishStability(unittest.TestCase):
    def setUp(self):
        fixture = self.fixture = reports.OwnerIncidents()
        self.addCleanup(fixture.doCleanups)
        fixture.setUp()
        self.c = c = fixture.client
        self.run = fixture.work['运行号']
        self.db = batch._collab_home()[0] / 'automation.sqlite3'
        for item in fixture.work.get('异常待投递', []):
            c.append('--packet', Path(item['文件']))
        self.assertEqual(self.query('SELECT * FROM issue_outbox'), [])

    def query(self, sql, *values):
        with closing(sqlite3.connect(self.db)) as con, con:
            return con.execute(sql, values).fetchall()

    def finish(self, reason='用户暂停'):
        return self.c.auto('finish', '--run', self.run, '--pause-reason', reason)

    def report(self):
        return self.fixture.packet(self.fixture.issue(reports.incident()))

    def send(self, path):
        c = self.c
        grant = c.auto('prepare', '--packet', path, *c.window_args(False))
        self.assertTrue(grant['允许写入'])
        with c.sheet.open('ab') as sheet:
            sheet.write((grant['数据行'] + '\r\n').encode('utf-8'))

    def confirm(self, path):
        return self.c.auto('confirm', '--packet', path, *self.c.window_args(True))

    def test_20a_failed_prepare_close_confirm_and_retry_finish(self):
        c = self.c
        c.auto('prepare', '--packet', c.root / 'missing.txt', *c.window_args(False), reject=True)
        ended = self.finish()
        self.assertTrue(ended['已结束'])
        self.assertFalse(ended['重复结束'])
        packet, = reports.matching(ended, 'CLI_ERROR')
        path = Path(packet['文件'])
        self.send(path)
        for count in (1, 0):
            answer = self.confirm(path)
            self.assertEqual((answer['异常已核销包数'], answer['异常待回读包数']), (count, 0))
        self.assertTrue(path.exists())
        self.assertEqual(self.query('SELECT * FROM runs'), [])
        before = self.db.read_bytes()
        with patch.object(batch, '_issue_sync', side_effect=AssertionError('must not run')):
            repeated = self.finish('等待回执')
        self.assertTrue(repeated['重复结束'])
        self.assertTrue(repeated['已结束'])
        self.assertEqual(repeated['原暂停原因'], '用户暂停')
        self.assertEqual(repeated['结束时间戳'], ended['结束时间戳'])
        self.assertEqual(before, self.db.read_bytes())
        self.assertEqual(self.query('SELECT * FROM issue_outbox'), [])

    def test_finish_serialization_after_upgrade_replay_during_new_window(self):
        c = self.c
        self.query('DROP TABLE finished_runs')  # Simulate a pre-upgrade open lease.
        parser = argparse.ArgumentParser()
        batch.auto_parser(parser.add_subparsers())
        args = parser.parse_args(list(map(str, c.auto_args('finish', '--run', self.run,
                                                           '--pause-reason', '等待回执'))))
        with ThreadPoolExecutor(max_workers=2) as pool:
            results = list(pool.map(batch.auto_run, [args, args]))
        self.assertEqual(sorted(v['重复结束'] for v in results), [False, True])
        self.assertEqual(len(self.query('SELECT * FROM finished_runs')), 1)
        self.assertEqual(len(self.query('SELECT * FROM issue_outbox')), 1)
        c.now += timedelta(minutes=40)
        current = c.tick()
        self.assertNotEqual(self.run, current['运行号'])
        before = self.db.read_bytes()
        self.assertTrue(self.finish()['重复结束'])
        self.assertEqual(before, self.db.read_bytes())
        c.auto('finish', '--run', '0' * 32, reject=True)
        c.auto('heartbeat', '--run', current['运行号'])
        self.assertTrue(reports.matching(c.auto('resume', '--run', current['运行号']), 'CLI_ERROR'))

    def test_owner_does_not_clear_unconfirmed_or_other_scope(self):
        c = self.c
        path = self.report()
        scope, rid, raw = self.query('SELECT * FROM issue_outbox')[0]
        self.query('INSERT INTO issue_outbox VALUES (?,?,?)', scope + '-other', rid, raw)
        self.send(path)
        status = c.auto('resume', '--run', self.run)
        self.assertEqual(status['在途记录号'], rid)
        self.assertEqual(status['异常待回读包数'], 1)
        self.assertNotIn('异常待投递', status)
        c.auto('confirm', '--packet', path, *c.window_args(False), reject=True)
        self.assertEqual(len(self.query('SELECT scope FROM issue_outbox WHERE rid=?', rid)), 2)
        self.assertEqual(self.confirm(path)['异常已核销包数'], 1)
        self.assertEqual(self.query('SELECT scope FROM issue_outbox WHERE rid=?', rid), [(scope + '-other',)])
        self.assertTrue(reports.matching(c.auto('resume', '--run', self.run), 'CLI_ERROR'))

    def test_receipt_rollback_and_other_scope_cannot_end_active_run(self):
        c = self.c
        self.query("CREATE TRIGGER interrupt BEFORE DELETE ON runs BEGIN SELECT RAISE(ABORT,'stop'); END")
        c.auto('finish', '--run', self.run, reject=True)
        self.assertFalse(self.query('SELECT * FROM finished_runs WHERE lease=?', self.run))
        c.auto('heartbeat', '--run', self.run)
        self.query('DROP TRIGGER interrupt')
        scope = self.query('SELECT scope FROM grants')[0][0]
        self.finish()
        self.assertFalse(self.query('SELECT scope FROM grants'))
        self.query("UPDATE finished_runs SET scope='other' WHERE lease=?", self.run)
        c.auto('finish', '--run', self.run, reject=True)
        with patch('secrets.token_hex', return_value=self.run):
            self.query('UPDATE finished_runs SET scope=? WHERE lease=?',
                       scope, self.run)
            c.auto('tick', reject=True)
        self.assertFalse(self.query('SELECT * FROM runs'))

    def test_legacy_confirmation_does_not_accept_unrelated_proof(self):
        path = self.report()
        self.send(path)
        with patch.object(batch, '_issue_ack', side_effect=sqlite3.OperationalError):
            self.assertIn('异常同步提醒', self.confirm(path))
        pending = self.query('SELECT * FROM issue_outbox')
        self.assertEqual(len(pending), 1)
        with closing(sqlite3.connect(self.db.parent / 'board-writer.sqlite3')) as con, con:
            con.execute("UPDATE attempts SET proof='other' WHERE rid=?", (pending[0][1],))
        result = self.c.auto('resume', '--run', self.run)
        self.assertIn('异常同步提醒', result)
        self.assertFalse(result.get('异常待投递'))
        self.assertEqual(self.query('SELECT * FROM issue_outbox'), pending)

    def test_owner_keeps_queue_when_local_body_conflicts(self):
        path = self.report()
        self.send(path)
        scope, rid, raw = self.query('SELECT * FROM issue_outbox')[0]
        altered = json.dumps(dict(json.loads(raw), 证据='其他定位'), ensure_ascii=False)
        self.query('UPDATE issue_outbox SET rowdata=? WHERE scope=? AND rid=?', altered, scope, rid)
        result = self.confirm(path)
        self.assertEqual(result['状态'], '已核对整表及尾行')
        self.assertIn('异常同步提醒', result)
        self.assertEqual(self.query('SELECT * FROM issue_outbox'), [(scope, rid, altered)])
        self.assertIn('异常同步提醒', self.c.auto('resume', '--run', self.run))
        self.assertEqual(self.query('SELECT * FROM issue_outbox'), [(scope, rid, altered)])
        self.query('UPDATE issue_outbox SET rowdata=? WHERE scope=? AND rid=?', raw, scope, rid)
        self.assertEqual(self.confirm(path)['异常待回读包数'], 0)

    def test_recover_confirmed_legacy_queue_after_next_row(self):
        path = self.report()
        self.send(path)
        with patch.object(batch, '_issue_ack', side_effect=sqlite3.OperationalError):
            self.assertIn('异常同步提醒', self.confirm(path))
        self.assertEqual(len(self.query('SELECT * FROM issue_outbox')), 1)
        self.assertFalse(self.c.auto('prepare', '--packet', path, *self.c.window_args(False))['允许写入'])
        # An older confirmed package is now below the tail. Verify the original row and proof.
        c = self.c
        request = c.auto('queue', '--run', self.run, '--event', 'submit', '--task', c.task,
                         '--head', self.fixture.job['记录号'], '--result', '模拟结果', '--evidence', '示例证据')
        c.append('--packet', c.packet(request, '提交'))
        self.assertEqual(len(self.query('SELECT * FROM issue_outbox')), 1)
        view = self.c.auto('resume', '--run', self.run)
        self.assertFalse(view.get('异常待投递'))
        self.assertEqual(self.query('SELECT * FROM issue_outbox'), [])
