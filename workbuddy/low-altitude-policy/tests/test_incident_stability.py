"""Synthetic owner profile, isolated SQLite and authenticated CSV readback simulation."""
import argparse
from contextlib import closing
from datetime import timedelta
import json
from pathlib import Path
import sqlite3
import unittest

import test_automation as fixture

batch = fixture.batch


class IncidentStability(unittest.TestCase):
    def setUp(self):
        c = self.c = fixture.OwnerAutomationTests()
        self.addCleanup(c.doCleanups)
        c.setUp()
        active = c.claim()
        self.run, self.job = active['运行号'], active['任务']
        self.db = batch._collab_home()[0] / 'automation.sqlite3'
        # The standard fixture deliberately rejected an invalid operation before claiming.
        for packet in active.get('异常待投递', []):
            c.append('--packet', Path(packet['文件']))
        self.assertFalse(self.packets())

    def error(self, msg='空行不符，请复核', action='prepare', run=None, task=True):
        args = argparse.Namespace(cmd='auto', workspace=self.c.work, action=action,
                                  run=self.run if run is None else run)
        if task:
            args.task, args.head = self.job['任务号'], self.job['记录号']
        batch._capture_error(args, ValueError(msg))

    def packets(self):
        view = self.c.auto('resume', '--run', self.run)
        paths = [Path(x['文件']) for x in view.get('异常待投递', [])]
        return [p for p in paths if 'CLI_ERROR' in batch.read(p)['行']['任务内容']]

    @staticmethod
    def items(path):
        return json.loads(batch.read(path)['行']['数据'])['明细']

    def test_automatic_repeats_keep_every_occurrence_and_group_on_readback(self):
        c = self.c
        for i in range(13):
            self.error()
            c.now += timedelta(seconds=1)
        packets = self.packets()
        self.assertEqual([len(self.items(p)) for p in packets], [12, 1])
        occurrences = [x for p in packets for x in self.items(p)]
        self.assertEqual(len({x['事件号'] for x in occurrences}), 13)
        self.assertEqual(len({x['位置'] for x in occurrences}), 13)
        self.assertTrue(all(x['位置'].startswith('auto prepare 发生') for x in occurrences))
        for p in packets:
            row = c.append('--packet', p)
            self.assertEqual(len(row), 18)
            self.assertEqual(row['任务号'], self.job['任务号'])
        self.assertFalse(self.packets())
        md = c.root / 'summary.md'
        report = c.board('issues', '--task', c.task, '--out', md)
        self.assertEqual(report['异常分类']['报错'], 13)
        self.assertEqual(report['合包减少行数'], 11)
        self.assertEqual(report['异常记录行数'], 2)
        self.assertEqual(len(report['异常热点']), 1)
        top = report['异常热点'][0]
        self.assertEqual((top['事件数'], top['记录行数'], top['涉及任务数']), (13, 2, 1))
        self.assertEqual(top['最近时间'], (c.now - timedelta(seconds=1)).isoformat())
        self.assertIn('空行', top['建议'])
        self.assertNotIn('空行不符', str(top))
        for detail in (c.actor, c.task, str(c.root), self.run, occurrences[0]['事件号']):
            self.assertNotIn(detail, str(top))
        self.assertIn(top['原因组'], md.read_text(encoding='utf-8'))
        self.assertEqual(c.board('show')['本人执行中'], [self.job])

    def test_export_seals_packet_even_if_local_transport_file_disappears(self):
        self.error()
        first, = self.packets()
        original = first.read_bytes()
        first.unlink()
        self.error()
        other = self.packets()
        self.assertEqual(len(other), 2)
        self.assertEqual(first.read_bytes(), original)
        self.c.append('--packet', first)
        self.error()
        latest = self.packets()
        self.assertNotIn(first, latest)
        self.assertEqual(first.read_bytes(), original)
        self.assertEqual(len(latest), 2)
        self.assertTrue(all(len(self.items(p)) == 1 for p in latest))

    def test_upgrade_never_rewrites_unmarked_legacy_outbox(self):
        self.error()
        with closing(sqlite3.connect(self.db)) as db, db:
            db.execute('DROP TABLE issue_drafts')
            original = db.execute('SELECT rid,rowdata FROM issue_outbox').fetchall()
        self.error()
        self.error()
        with closing(sqlite3.connect(self.db)) as db:
            current = db.execute('SELECT rid,rowdata FROM issue_outbox').fetchall()
        self.assertTrue(original)
        self.assertTrue(set(original) <= set(current))
        self.assertEqual(sorted(len(self.items(p)) for p in self.packets()), [1, 2])

    def test_no_merge_across_head_context_run_command_cause_or_time_limit(self):
        self.error()
        self.error('另一原因')
        self.error(action='confirm')
        self.error(task=False)
        self.error(run='f' * 32)
        self.c.now += timedelta(seconds=180)
        self.error()
        self.c.now += timedelta(seconds=1)
        self.error()
        self.assertEqual(sorted(len(self.items(p)) for p in self.packets()), [1, 1, 1, 1, 1, 2])

    def test_real_prepare_failures_with_same_public_label_keep_different_causes_apart(self):
        c = self.c
        for target in ('private-one.txt', 'private-two.txt', 'private-one.txt'):
            c.auto('prepare', '--packet', c.root / target, *c.window_args(False), reject=True)
        packets = self.packets()
        self.assertEqual(sorted(len(self.items(p)) for p in packets), [1, 2])
        for p in packets:
            self.assertTrue(all(x['摘要'] == 'FileNotFoundError' for x in self.items(p)))
            self.assertNotIn('private-', p.read_text(encoding='utf-8'))
            self.assertNotIn(str(c.root), p.read_text(encoding='utf-8'))

    def test_sensitive_and_truncated_messages_are_never_packed(self):
        for reason in ('token=do-not-reveal', 'uid=local-account', '长' * 151, '长' * 151):
            self.error(reason)
        packets = self.packets()
        self.assertEqual(len(packets), 4)
        for p in packets:
            self.assertNotIn('do-not-reveal', p.read_text(encoding='utf-8'))
            self.assertNotIn('local-account', p.read_text(encoding='utf-8'))

    def test_hotspots_ignore_audits_and_recovery_notes_and_limit_results(self):
        def observation(n, category, task, reason='格式无效'):
            return ({'任务号': task, '记录号': str(n), '时间': self.c.now.isoformat()},
                    {'类别': category, '代码': 'HTTP_403', '环节': '下载', '摘要': reason, '位置': 'S0001'})
        state = {'异常明细': {
            1: observation(1, '异常', 'T1'), 2: observation(2, '异常', 'T2'),
            3: observation(3, '已恢复', 'T1'), 4: observation(4, '审计提示', 'T2'),
            5: observation(5, '报错', 'T2', '访问受限')}}
        self.assertFalse(batch._issue_hotspots(state, limit=0))
        self.assertEqual(len(batch._issue_hotspots(state)), 2)
        result, = batch._issue_hotspots(state, limit=1)
        self.assertEqual((result['事件数'], result['涉及任务数']), (2, 2))
        one, = batch._issue_hotspots(state, task='T1')
        self.assertEqual((one['事件数'], one['涉及任务数']), (1, 1))
        self.assertIn('官方入口', one['建议'])
