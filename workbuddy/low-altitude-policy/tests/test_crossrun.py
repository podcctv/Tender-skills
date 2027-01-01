"""Crash at each intake handoff. Use a disposable board and an independent in-memory drive."""
import json
import unittest
from datetime import datetime, timedelta
from pathlib import Path
from unittest.mock import patch

import test_intake_flow as flow


b = flow.harness.b


class CrossRun(unittest.TestCase):
    def setUp(self):
        self.batch = batch = flow.BatchFlow()
        self.addCleanup(batch.doCleanups)
        batch.setUp()
        self.c, self.h, self.f = batch.c, batch.h, batch.f
        c = self.c

        class Clock(datetime):
            @classmethod
            def now(cls, tz=None):
                return c.now.astimezone(tz)

        # Advance directory snapshot TTL and the task clock together, without sleeping.
        clock = patch.object(b, 'datetime', Clock)
        clock.start()
        self.addCleanup(clock.stop)
        batch.start()

    def restart(self, minutes=181, action='恢复'):
        c, f = self.c, self.f
        old = f.run
        c.now += timedelta(minutes=minutes)
        view = c.tick()
        f.run = view['运行号']
        self.assertNotEqual(f.run, old)
        if action:
            row = f.send('--packet', c.packet(view, action))
            self.assertEqual(row['上一记录'], f.head)
            f.head = row['记录号']
        f.job = ['--task', c.task, '--head', f.head]
        f.local = [*f.job, '--run', f.run]
        resumed = c.auto('resume', '--run', f.run)
        self.assertTrue(resumed['允许开工'])
        self.h.intake('next', run=old, reject=True)
        return resumed

    def settle(self, ticket, download):
        step = self.h.intake('next', '--plan')
        self.assertEqual((step['状态'], step['下一件']), ('核对原票', 'V002'))
        self.assertEqual(step['单件计划']['原运行号'], ticket)
        self.h.s.solo('authorize', '--ticket', ticket, reject=True)
        ack = self.h.s.solo('settle', '--ticket', ticket, '--download', download)
        self.assertEqual(ack['文件标识'], 'remote-V002')
        return Path(ack['索引输入'])

    def enqueue(self, ack):
        message = self.c.auto('queue', *self.f.local, '--event', 'index', '--data', ack)
        return self.c.packet(message, '登记')

    def verify_then_continue(self, row, download):
        step = self.h.intake('next')
        self.assertEqual((step['状态'], step['下一件']), ('待复验', 'V002'))
        self.h.s.solo('plan', version='V005', reject=True)
        proof = self.h.s.solo('verify', '--download', download)
        self.assertEqual(proof['记录号'], row['记录号'])
        self.batch.roundtrip('V005')
        end = self.h.intake('report')
        self.assertEqual([end[key] for key in ('已复验数', '索引净变化', '实物净变化')], [2, 2, 2])
        self.assertEqual((end['未决传输数'], end['未入索引数']), (0, 0))
        self.assertEqual(self.c.board('show')['当前原件索引数'], 2)

    def close_gap(self, ticket, download):
        packet = self.enqueue(self.settle(ticket, download))
        row = self.f.send('--packet', packet)
        self.assertTrue(self.c.auto('resume', '--run', self.f.run)['允许开工'])
        self.verify_then_continue(row, download)

    def test_expired_lease_lost_reply_remote_visible(self):
        ticket, download = self.batch.send_one('V002')
        self.restart()
        self.close_gap(ticket, download)

    def test_expired_lease_settled_not_queued(self):
        ticket, download = self.batch.send_one('V002')
        self.settle(ticket, download)
        self.restart()
        self.close_gap(ticket, download)

    def test_expired_lease_queued_but_never_prepared(self):
        ticket, download = self.batch.send_one('V002')
        self.enqueue(self.settle(ticket, download))
        self.restart()
        self.close_gap(ticket, download)

    def test_renewed_lease_confirmed_not_verified(self):
        ticket, download = self.batch.send_one('V002')
        row = self.f.send('--packet', self.enqueue(self.settle(ticket, download)))
        self.restart(90, '续期')
        self.verify_then_continue(row, download)

    def test_late_listing_stops_all_sends_until_it_appears(self):
        ticket, download = self.batch.send_one('V002')
        item = self.f.remote.pop()
        self.restart()
        stop = self.h.intake('next', '--plan')
        self.assertEqual((stop['状态'], stop['下一件']), ('暂停对账', ''))
        self.h.s.solo('authorize', '--ticket', ticket, reject=True)
        self.h.s.solo('plan', version='V005', reject=True)
        self.f.remote.append(item)
        self.close_gap(ticket, download)

    def test_lost_reply_and_revoked_permission_never_isolate_sent_document(self):
        ticket, download = self.batch.send_one('V002')
        self.h.withdraw_permission()
        self.restart()
        stop = self.h.intake('next')
        self.assertEqual((stop['状态'], stop['本批隔离数']), ('暂停对账', 0))
        self.h.s.solo('settle', '--ticket', ticket, '--download', download, reject=True)
        self.h.s.solo('plan', version='V005', reject=True)
        self.assertEqual(self.c.board('show')['当前原件索引数'], 0)

    def test_index_row_written_but_not_confirmed_before_crash(self):
        c, f = self.c, self.f
        ticket, download = self.batch.send_one('V002')
        packet = self.enqueue(self.settle(ticket, download))
        grant = c.auto('prepare', '--packet', packet, *c.window_args(False))
        self.assertTrue(grant['允许写入'])
        with c.sheet.open('ab') as sink:
            sink.write((grant['数据行']+'\r\n').encode('utf8'))
        row = b.board_read(c.sheet)[-1]
        c.now += timedelta(hours=3)
        stopped = c.tick()
        self.assertFalse(stopped['允许开工'])
        self.assertEqual(stopped['在途记录号'], row['记录号'])
        f.run = stopped['运行号']
        ack = c.auto('confirm', '--packet', packet, *c.window_args(True))
        self.assertFalse(ack['允许写入'])
        self.assertEqual(ack['记录号'], row['记录号'])
        self.assertEqual(c.board('verify', '--packet', packet, '--workspace', c.work,
                                 '--facts', c.facts)['记录号'], [row['记录号']])
        view = c.auto('resume', '--run', f.run)
        restored = f.send('--packet', c.packet(view, '恢复'))
        self.assertEqual(restored['上一记录'], f.head)
        f.head = restored['记录号']
        f.job = ['--task', c.task, '--head', f.head]
        f.local = [*f.job, '--run', f.run]
        self.assertTrue(c.auto('resume', '--run', f.run)['允许开工'])
        self.verify_then_continue(row, download)

    def test_wrong_locator_cannot_settle_even_if_original_ticket_is_known(self):
        ticket, download = self.batch.send_one('V002')
        note, = (self.f.folder/'续查').glob('上传断点-*.json')
        damaged = dict(b.read(note), 运行号='0'*32)
        note.write_text(json.dumps(damaged), encoding='utf8')
        self.restart()
        status = self.h.intake('next', '--plan')
        self.assertEqual((status['状态'], status['下一件']), ('暂停对账', ''))
        self.assertNotIn('单件计划', status)
        self.h.s.solo('settle', '--ticket', ticket, '--download', download, reject=True)
        root, _ = b._collab_home(readonly=True)
        phases = b._checkup_db(root, 'leases.sqlite3', lambda db:
            db.execute("SELECT phase FROM leases WHERE kind='上传'").fetchall())
        self.assertEqual(phases, [('sending',)])
        self.assertEqual(b.read(note), damaged)
        self.assertEqual(self.c.board('show')['当前原件索引数'], 0)

    def test_switched_order_does_not_hide_pending_lease_for_revoked_source(self):
        self.batch.send_one('V002')
        self.f.remote.clear()  # The drive listing lags behind a completed upload.
        self.h.withdraw_permission()
        (self.c.root/'优先归档.csv').rename(self.c.root/'first-order.csv')
        self.f.order('优先归档', '--object', 'V005')
        view = self.c.auto('resume', '--run', self.f.run)
        self.assertTrue(view['允许开工'])
        result = self.h.s.solo('plan', version='V005')
        self.assertEqual((result['状态'], result['待恢复数']), ('先对账，禁止重传', 1))
        self.assertNotIn('查重运行号', result)
        self.assertEqual(self.c.board('show')['当前原件索引数'], 0)

    def test_normal_upload_also_checks_leases_after_switching_back_to_search(self):
        self.batch.send_one('V002')
        self.f.remote.clear()
        self.h.withdraw_permission()
        self.f.order('恢复常规')
        self.assertTrue(self.c.auto('resume', '--run', self.f.run)['允许开工'])
        folder = self.f.folder
        new = b.read(folder/'results.json')['文件版本'][1]
        fields = ('发文地区', '制发机关', '标题', '本件文号', '原文链接')
        found = folder/'logs/found.json'
        found.write_text(json.dumps(dict(b.read(found), 候选=[{k:new[k] for k in fields}])), encoding='utf8')
        approval = self.f.collab('plan')
        self.assertEqual((approval['上传恢复'], approval['其他未决数']), ([], 1))
        # A fresh import with no local locator still sees the same team lease.
        restored = self.c.root/'imported'
        restored.mkdir()
        root, _ = b._collab_home(readonly=True)
        team = b._fp([self.c.binding['空间标识'], self.c.binding['根目录标识']])
        for diagnostic in (True, False):
            unresolved = b._unresolved_uploads(restored, root, team, [], {}, {}, diagnose=diagnostic)
            self.assertEqual(unresolved, {self.f.key:'sending'})
        self.assertFalse((restored/'续查').exists())
        self.c.cli('team', folder, '--workspace', self.c.work)
        self.f.collab('upload', '--run', approval['运行号'], '--key', new['摘要值'], reject=True)
        self.assertFalse((folder/'续查'/('上传断点-'+new['摘要值']+'.json')).exists())
        self.assertEqual(self.c.board('show')['当前原件索引数'], 0)

    def test_only_confirmed_reopen_can_clear_unfinished_transfer(self):
        # Power failure after obtaining the permit but before the client sends any bytes.
        ticket = self.h.intake('next', '--plan')['单件计划']['查重运行号']
        self.assertTrue(self.h.s.solo('authorize', '--ticket', ticket)['允许上传'])
        self.f.order('恢复常规')
        self.assertTrue(self.c.auto('resume', '--run', self.f.run)['允许开工'])
        args = ['--run', ticket, '--key', self.f.key]
        self.f.collab('reopen', *args, reject=True)
        self.assertEqual(self.h.intake('preview')['未决传输数'], 1)
        self.assertTrue(b._unresolved_locator(self.f.folder, self.f.key))
        released = self.f.collab('reopen', *args, '--no-inflight')
        self.assertEqual(released['状态'], '已释放')
        self.assertFalse(released['允许上传'])
        self.assertEqual(self.h.intake('preview')['未决传输数'], 0)
        self.assertFalse(b._unresolved_locator(self.f.folder, self.f.key))
        root, _ = b._collab_home(readonly=True)
        receipt, = root.glob('released-upload-*.json')
        receipt.unlink()  # Mere absence of a lease must still fail closed.
        self.assertTrue(b._unresolved_locator(self.f.folder, self.f.key))
        self.assertEqual(self.f.collab('plan')['其他未决数'], 1)
        self.h.intake('preview', reject=True)

    def test_missing_workspace_note_cannot_downgrade_a_sent_document_to_isolated(self):
        self.batch.send_one('V002')
        note, = (self.f.folder/'续查').glob('上传断点-*.json')
        note.unlink()
        self.h.withdraw_permission()
        resumed = self.restart()
        self.assertIn('V002', resumed['待逐件核对'])
        self.assertEqual(resumed['归档隔离'][0]['代码'], 'PDF_SENT_CHANGED')
        self.assertEqual(self.h.intake('next')['状态'], '暂停对账')
        self.h.s.solo('plan', version='V005', reject=True)
