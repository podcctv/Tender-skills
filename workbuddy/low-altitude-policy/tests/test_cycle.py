"""Bounded single-owner runs, offline and without a real task table or network."""
import json
import unittest
from datetime import datetime, timedelta
from unittest.mock import patch
import test_intake_flow as flow


b = flow.harness.b


class Cycle(unittest.TestCase):
    def setUp(self):
        self.batch = batch = flow.BatchFlow()
        self.addCleanup(batch.doCleanups)
        batch.setUp()
        self.c, self.h, self.f, self.folder = batch.c, batch.h, batch.f, batch.folder
        c = self.c
        class Clock(datetime):
            @classmethod
            def now(cls, tz=None):
                return c.now.astimezone(tz)
        clock = patch.object(b, 'datetime', Clock)
        clock.start()
        self.addCleanup(clock.stop)
        self.original = self.h.intake

    def cmd(self, action, *args, reject=False, run=None, snapshot=None):
        c, f = self.c, self.f
        before = c.sheet.read_bytes()
        self.h.s.live.write_bytes(before)
        c.auto_args('resume')
        team = {k:c.binding[k] for k in ('表标识', '空间标识', '根目录标识', '目标')}
        team.update(读取时间=c.now.isoformat(), 总表摘要=flow.harness.fixture.sha(before),
                    目录完整=True, 远端文件=f.remote)
        team.update(snapshot or {})
        (self.folder/'logs/team.json').write_text(json.dumps(team), encoding='utf8')
        scope = ['--run', run or f.run] if action in ('take','record','release','lookup','next') else []
        result = c.cli('cycle', action, '--workspace', c.work, '--sheet', self.h.s.live,
                       '--facts', c.facts, '--folder', self.folder, '--snapshot', 'logs/team.json',
                       *f.job, *scope, *args, reject=reject)
        self.assertEqual(c.sheet.read_bytes(), before)
        self.assertEqual(self.h.s.live.read_bytes(), before)
        return result

    def start(self,*args):
        preview = self.cmd('preview', *args)
        self.assertTrue(preview['可签发'], preview)
        staged = self.cmd('stage', '--human', '--out', self.h.delta, '--expect', preview['清单号'], *args)
        self.assertEqual(staged['差量行数'], 1)
        order = self.f.send('--delta', self.h.delta, '--human')
        self.assertEqual(order['结果'], '连续采集')
        view = self.c.auto('resume', '--run', self.f.run)
        self.assertTrue(view['允许开工'], view)
        self.h.intake = self.cmd
        return view

    def test_preview(self):
        self.assertTrue(self.c.cli('cycle','selftest')['离线通过'])
        self.assertEqual(self.cmd('preview')['建议版本'], ['V002','V005'])
        self.assertFalse(self.cmd('preview','--backlog','0')['可签发'])
        self.cmd('preview','--per-run','0',reject=True)

    def test_full(self):
        self.start()
        for ver in ('V002','V005'):
            self.batch.roundtrip(ver)
        self.assertEqual(self.cmd('report')['已复验数'],2)
        self.assertEqual(self.cmd('next')['动作'],'收尾')
        self.assertTrue(self.c.auto('finish','--run',self.f.run)['已结束'])

    def test_quota_across_sleep(self):
        self.start('--per-run','1')
        self.batch.roundtrip('V002')
        self.assertEqual(self.cmd('next','--plan')['动作'], '收尾')
        self.original('next',reject=True)
        self.h.s.solo('plan',version='V005',reject=True)
        self.c.auto('queue', *self.f.local, '--event','renew',reject=True)
        self.assertFalse(self.c.auto('resume','--run',self.f.run)['允许开工'])
        self.assertTrue(self.c.auto('finish','--run',self.f.run)['已结束'])
        old = self.f.run
        self.c.now += timedelta(minutes=181)
        view = self.c.tick()
        f = self.f
        f.run = view['运行号']
        recovered = f.send('--packet', self.c.packet(view,'恢复'))
        f.head = recovered['记录号']
        f.job = ['--task', self.c.task, '--head', f.head]
        f.local = [*f.job,'--run',f.run]
        self.assertTrue(self.c.auto('resume','--run', f.run)['允许开工'])
        self.cmd('next',run=old,reject=True)
        self.batch.roundtrip('V005')
        self.assertEqual(self.cmd('report')['已复验数'],2)
        self.assertTrue(self.c.auto('finish','--run',f.run)['已结束'])
        self.c.now += timedelta(minutes=181)
        done = self.c.tick()
        self.assertFalse(done['允许开工'])
        self.assertFalse(done.get('待投递或核对'))
        self.assertFalse(done['本轮调度']['有本轮动作'])

    def test_expired_instruction_does_not_renew(self):
        self.start('--hours','1')
        self.c.now += timedelta(minutes=181)
        view = self.c.tick()
        self.assertFalse(view['允许开工'])
        self.assertIn('已到期',view['状态'])
        self.assertFalse(view.get('待投递或核对'))
        self.assertEqual(self.cmd('report')['动作'],'收尾')
        self.h.no_ticket()

    def test_unconfirmed_never_replays(self):
        self.start('--per-run','1')
        ticket, download = self.batch.send_one('V002')
        node = self.f.remote.pop()
        self.assertEqual(self.cmd('next','--plan')['动作'],'暂停对账')
        self.assertFalse(self.cmd('preview')['可签发'])
        self.h.s.solo('authorize','--ticket',ticket,version='V002',reject=True)
        self.f.remote.append(node)
        self.assertEqual(self.cmd('next','--plan')['单件计划']['原运行号'],ticket)

    def test_seal_and_prior(self):
        view = self.cmd('preview','--backlog','1')
        self.cmd('stage','--human','--out',self.h.delta,'--expect',view['清单号'],reject=True)
        self.start('--backlog','1')
        self.assertFalse(self.cmd('preview')['可签发'])
        self.assertEqual(self.cmd('report')['下批待批准'],['V005'])
        self.original('preview',reject=True)
        self.cmd('next',snapshot={'目录完整':False},reject=True)
        self.h.no_ticket()

    def test_pending_old_batch(self):
        self.batch.start()
        view = self.cmd('preview')
        self.assertFalse(view['可签发'])
        self.assertIn('上批',view['状态'])
        self.h.no_ticket()

    def test_only_isolate_before_send(self):
        self.start()
        self.h.withdraw_permission()
        view = self.cmd('next')
        self.assertEqual(view['下一件'],'V005')
        self.assertEqual(view['本批隔离数'],1)
        self.batch.roundtrip('V005')
        self.assertEqual(self.cmd('report')['已复验数'],1)
