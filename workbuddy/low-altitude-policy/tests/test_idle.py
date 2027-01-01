"""Disposable local journal, simulated drive and readback. No production task, network or scheduler."""
import json
import sqlite3
import unittest
from contextlib import closing
from datetime import timedelta
from pathlib import Path

import test_cyclesearch as search
import test_incidents as incidents

b = search.b


class QuietOwner(unittest.TestCase):
    setUp = search.ColumnVisit.setUp
    cmd = search.ColumnVisit.cmd
    start = search.ColumnVisit.start
    feed = search.ColumnVisit.feed

    def wake(self, minutes=60, seconds=0):
        self.c.now += timedelta(minutes=minutes,seconds=seconds)
        view=self.c.tick()
        self.f.run=view['运行号']
        return view

    def end(self, reason='用户暂停', *args):
        flags=['--pause-reason',reason] if reason else []
        done=self.c.auto('finish','--run',self.f.run,*flags,*args)
        self.assertTrue(done['已结束'])
        return done

    def budget(self, seconds):
        path=self.c.root/'short.json'
        path.write_text(json.dumps(dict(读取时间=self.c.now.isoformat(),来源='客户端实际截止',
                         运行号=self.f.run,截止时间=(self.c.now+timedelta(seconds=seconds)).isoformat())), encoding='utf8')
        return '--budget',path

    def idle(self, result):
        self.assertFalse(result['允许开工'])
        self.assertFalse(result.get('待投递或核对'))
        self.assertFalse(result.get('新生成'))

    def test_hourly_owner_uses_the_remaining_segment_without_extending_the_lease(self):
        self.start('--group','S0001')
        self.end()
        first=self.wake()
        self.assertTrue(first['允许开工'])
        self.assertEqual(first['续期判断']['建议'],'沿用当前任务头')
        self.assertEqual(first['续期判断']['续期阈值秒'],1620)
        self.assertFalse(first.get('新生成'))
        self.assertEqual(first['任务']['记录号'],self.f.head)
        self.assertEqual(self.cmd('next')['动作'],'归档')
        self.end()
        wake=self.wake(33)
        first=self.c.packet(wake,'续期')
        again=self.c.auto('resume','--run',self.f.run)
        self.assertEqual(self.c.packet(again,'续期'),first)
        self.assertEqual(wake['续期判断']['任务余秒'],1620)

    def test_expiry_and_shutdown_margin_cannot_manufacture_a_renewal(self):
        self.start('--hours','1')
        self.end()
        short=self.wake(58)
        self.idle(short)
        self.assertEqual(short['续期判断']['指令余秒'],120)
        self.end('')
        expired=self.wake(90)
        self.idle(expired)
        self.assertFalse(expired['本轮调度']['有效期内'])

    def test_automatic_recovery_not_delayed_by_expired_authorization_if_receipt_is_open(self):
        self.start('--hours','1')
        ticket,download=self.batch.send_one('V002')
        # No synthetic completion and no forced release after a workstation sleeps.
        wake=self.wake(181)
        self.assertTrue(wake['续期判断']['待核原票'])
        row=self.f.send('--packet',self.c.packet(wake,'恢复'))
        self.f.head=row['记录号']
        self.f.job=['--task',self.c.task,'--head',self.f.head]
        self.f.local=[*self.f.job,'--run',self.f.run]
        view=self.c.auto('resume','--run',self.f.run)
        self.assertTrue(view['允许开工'])
        found=self.cmd('next','--plan')
        self.assertEqual(found['动作'],'核对原票')
        self.assertEqual(found['单件计划']['原运行号'],ticket)
        ack=self.h.s.solo('settle','--ticket',ticket,'--download',download)
        msg=self.c.auto('queue',*self.f.local,'--event','index','--data',ack['索引输入'])
        self.f.send('--packet',self.c.packet(msg,'登记'))
        self.assertTrue(self.c.auto('resume','--run',self.f.run)['允许开工'])
        self.assertEqual(self.cmd('next')['动作'],'待复验')
        self.h.s.solo('verify','--download',download)
        self.idle(self.c.auto('resume','--run',self.f.run))
        self.end('')
        self.idle(self.wake(181))
        self.assertEqual(self.c.board('show')['当前原件索引数'],1)

    def test_short_client_window_does_not_replace_head(self):
        self.start('--hours','5')
        self.end()
        self.assertTrue(self.wake(86)['允许开工'])
        self.c.now+=timedelta(minutes=10)
        short=self.c.auto('resume','--run',self.f.run,*self.budget(120))
        self.idle(short)
        self.assertTrue(short['窗口核对']['窗口不足'])
        self.assertIn('窗口不足',short['状态'])
        self.end('窗口不足')

    def test_early_client_deadline_cannot_be_extended_by_renewal(self):
        self.start('--hours','5')
        self.end()
        self.assertTrue(self.wake(86)['允许开工'])
        self.c.now+=timedelta(minutes=10)
        first=self.c.auto('resume','--run',self.f.run,*self.budget(600))
        self.assertTrue(first['允许开工'])
        self.assertFalse(first.get('新生成'))
        self.assertLess(first['续期判断']['续期阈值秒'],600)

    def test_backoff_and_total_limit_outrank_renewal(self):
        self.start('--group','S0001','--backlog','0','--max-attempts','2')
        ticket=self.cmd('take')
        self.cmd('record',*self.feed(ticket,HTTP状态=429,**{'Retry-After':'10800'}))
        self.end('')
        for n in range(2):
            waiting=self.wake()
            self.idle(waiting)
            self.assertEqual(waiting['本轮调度']['检索调度']['等待数'],1)
            self.end('')
        ready=self.wake()
        restored=self.f.send('--packet',self.c.packet(ready,'恢复'))
        self.f.head=restored['记录号']
        self.f.job=['--task',self.c.task,'--head',self.f.head]
        self.assertTrue(self.c.auto('resume','--run',self.f.run)['允许开工'])
        ticket=self.cmd('take')
        (self.folder/'evidence/final.txt').write_bytes(b'different synthetic response')
        self.cmd('record',*self.feed(ticket,证据='evidence/final.txt',结果='进展',原因='演练'))
        self.idle(self.c.auto('resume','--run',self.f.run))
        self.end('')
        self.idle(self.wake(181))

    def test_finished_batch_cannot_renew_even_on_resume(self):
        self.batch.start()
        for label in ('V002','V005'):
            self.batch.roundtrip(label)
        self.idle(self.c.auto('resume','--run',self.f.run))
        self.end('')
        self.idle(self.wake(181))
        self.idle(self.c.auto('resume','--run',self.f.run))

    def test_repeated_capacity_warning_keeps_both_local_stops_and_only_one_shared_event(self):
        self.start('--group','S0001','--backlog','0')
        first=self.end('窗口不足',*self.budget(90))
        packet,=incidents.matching(first,'COLLECTION_PAUSE')
        row=self.c.append('--packet',Path(packet['文件']))
        self.assertTrue(self.wake(5)['允许开工'])
        second=self.end('窗口不足',*self.budget(80))
        self.assertFalse(incidents.matching(second,'COLLECTION_PAUSE'))
        self.assertEqual(second['合并提醒'][0]['原事件号前缀'],json.loads(row['数据'])['明细'][0]['事件号'][:11])
        with closing(sqlite3.connect(b._collab_home()[0]/'automation.sqlite3')) as db:
            self.assertEqual(db.execute("SELECT count(*) FROM finished_runs WHERE reason='窗口不足'").fetchone(),(2,))
        # A real new observation breaks the suppression context.
        self.assertTrue(self.wake(5)['允许开工'])
        ticket=self.cmd('take')
        self.cmd('record',*self.feed(ticket,结果='进展',原因='已见新栏'))
        third=self.end('窗口不足',*self.budget(70))
        self.assertEqual(len(incidents.matching(third,'COLLECTION_PAUSE')),1)
        self.assertNotIn('合并提醒',third)

    def test_pause_with_real_network_errors_is_never_coalesced(self):
        self.start()
        for n in range(2):
            closed=self.end('网络异常')
            packet,=incidents.matching(closed,'COLLECTION_PAUSE')
            self.c.append('--packet',Path(packet['文件']))
            self.assertNotIn('合并提醒',closed)
            self.assertTrue(self.wake(1)['允许开工'])

    def test_resumed_after_clean_stop_and_early_finish_have_distinct_semantics(self):
        self.start()
        first=self.end('客户端限制')
        self.c.append('--packet',Path(incidents.matching(first,'COLLECTION_PAUSE')[0]['文件']))
        self.assertTrue(self.wake(1)['允许开工'])
        self.end()
        self.assertTrue(self.wake(1)['允许开工'])
        after=self.end('客户端限制')
        self.assertTrue(incidents.matching(after,'COLLECTION_PAUSE'))
        self.assertNotIn('合并提醒',after)

    def test_static_pdf_warning_is_deduplicated_only_while_metadata_is_unchanged(self):
        def next_cycle(n):
            self.h.delta=self.c.root/f'new-order-{n}.csv'
            return self.start('--group','S0001','--backlog','0','--hours','1')
        self.h.withdraw_permission()
        first=next_cycle(1)
        packet,=incidents.matching(first,'PDF_PERMISSION')
        self.f.send('--packet',Path(packet['文件']))
        self.c.now+=timedelta(hours=1)
        self.f.run=self.c.tick()['运行号']
        second=next_cycle(2)
        self.assertFalse(incidents.matching(second,'PDF_PERMISSION'))
        self.assertEqual(second['合并提醒'][0]['代码'],'PDF_PERMISSION')
        self.assertNotIn('合并提醒',self.c.auto('resume','--run',self.f.run))
        path=self.folder/'results.json'
        doc=b.read(path)
        doc['文件版本'][0]['标题']='新题名'
        path.write_text(json.dumps(doc),encoding='utf8')
        self.c.now+=timedelta(hours=1)
        self.f.run=self.c.tick()['运行号']
        # A new approval creates genuine work again, so recovery of the same owner is required.
        preview=self.cmd('preview','--group','S0001','--backlog','0')
        delta=self.c.root/'changed.csv'
        self.cmd('stage','--group','S0001','--backlog','0','--human','--expect',preview['清单号'],'--out',delta)
        self.f.send('--delta',delta,'--human')
        third=self.c.auto('resume','--run',self.f.run)
        self.assertTrue(incidents.matching(third,'PDF_PERMISSION'))
        self.assertNotIn('合并提醒',third)

    def test_repeat_limit_is_one_day_and_the_next_occurrence_has_its_own_id(self):
        self.start('--hours','48')
        first=self.end('客户端限制')
        row=self.c.append('--packet',Path(incidents.matching(first,'COLLECTION_PAUSE')[0]['文件']))
        self.assertTrue(self.wake(1)['允许开工'])
        second=self.end('客户端限制')
        self.assertEqual(second['合并提醒'][0]['累计合并'],1)
        # Effective task lease expires before then. Use the proper recovery lane.
        wake=self.wake(1439)
        self.f.send('--packet',self.c.packet(wake,'恢复'))
        self.assertTrue(self.c.auto('resume','--run',self.f.run)['允许开工'])
        late=self.end('客户端限制')
        packet,=incidents.matching(late,'COLLECTION_PAUSE')
        self.assertNotEqual(row['记录号'],packet['记录号'])
        self.assertNotIn('合并提醒',late)

    def test_broken_notice_cache_cannot_drop_a_real_pause(self):
        self.start()
        with closing(sqlite3.connect(b._collab_home()[0]/'automation.sqlite3')) as db, db:
            db.execute('DROP TABLE IF EXISTS issue_reminders')
            db.execute('CREATE TABLE issue_reminders(incompatible TEXT)')
        first=self.end('客户端限制')
        self.assertIn('提醒合并提示',first)
        packet,=incidents.matching(first,'COLLECTION_PAUSE')
        self.c.append('--packet',Path(packet['文件']))
        self.assertTrue(self.wake(2)['允许开工'])
        second=self.end('客户端限制')
        self.assertTrue(incidents.matching(second,'COLLECTION_PAUSE'))
        self.assertNotIn('合并提醒',second)
