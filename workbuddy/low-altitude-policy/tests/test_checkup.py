"""Synthetic client observations only. Validate all read-only paths with file snapshots."""
import hashlib
import json
from datetime import timedelta
import os
from pathlib import Path
import unittest
from unittest.mock import patch
import test_automation as fixture
import test_checkpoint
import test_transport
b=fixture.batch


def files(root):
    return {p:(hashlib.sha256(p.read_bytes()).hexdigest() if p.is_file() else None,p.stat().st_mtime_ns)
            for p in root.rglob('*')}


class Checkup(unittest.TestCase):
    def setUp(self):
        self.c=fixture.OwnerAutomationTests()
        self.addCleanup(self.c.doCleanups)
        self.c.setUp()

    def check(self,*args,reject=False):
        c=self.c
        items=c.auto_args('plan')[2:]+list(args)
        before=files(c.root)
        result=c.cli('checkup',*items,reject=reject)
        self.assertEqual(before,files(c.root))
        return result

    def clocks(self,kind='定时',state='成功'):
        c=self.c
        plan=c.auto('plan','--cadence','hourly')['计划'][0]
        j=c.root/'jobs.json'
        history=c.root/'history.json'
        b.write(j,dict(读取时间=c.now.isoformat(),清单完整=True,任务=[
            dict(plan,任务标识='demo-id',下一次运行时间=(c.now+timedelta(minutes=15)).isoformat())]))
        b.write(history,dict(读取时间=c.now.isoformat(),运行记录=[
            dict(任务标识='demo-id',运行标识='private-run',触发来源=kind,状态=state,
                 开始时间=(c.now-timedelta(minutes=45)).isoformat(),结束时间=(c.now-timedelta(minutes=43)).isoformat())]))
        return ['--schedule',j,'--history',history]

    def test_owner_and_redaction(self):
        result=self.check(*self.clocks())
        self.assertEqual(result['角色'],'负责人')
        self.assertTrue(result['运行记录']['已见定时成功'])
        self.assertFalse(result['允许开工'])
        text=json.dumps(result,ensure_ascii=False)
        for token in (str(self.c.work),self.c.binding['节点'],'private-run',self.c.actor,'sample-owner','demo-id'):
            self.assertNotIn(token,text)

    def test_manual_not_scheduled(self):
        view=self.check(*self.clocks('手动'))
        self.assertFalse(view['运行记录']['已见定时触发'])
        self.assertFalse(view['运行记录']['已见定时成功'])
        self.assertEqual(view['定时计划']['周期分钟'],60)

    def test_unknown_or_failed_trigger(self):
        args=self.clocks('定时','失败')
        r=self.check(*args)['运行记录']
        self.assertTrue(r['已见定时触发'])
        self.assertFalse(r['已见定时成功'])
        path=args[-1]
        data=b.read(path)
        data['运行记录'][0]['触发来源']='无法确认'
        path.write_text(json.dumps(data))
        r=self.check(*args)['运行记录']
        self.assertFalse(r['已见定时触发'])
        self.assertEqual(r['来源不明次数'],1)

    def test_bad_history(self):
        args=self.clocks()
        path=args[-1]
        for edits in [dict(任务标识='different'),dict(开始时间='2100-01-01T10:00:00+08:00'),dict(结束时间='')]:
            data=b.read(path)
            data['运行记录'][0].update(edits)
            path.write_text(json.dumps(data))
            self.assertIn('未确认',self.check(*args)['运行记录'])

    def test_duplicate_schedule_no_mutation(self):
        args=self.clocks()
        data=b.read(args[1])
        data['任务'].append(dict(data['任务'][0],任务标识='other'))
        args[1].write_text(json.dumps(data))
        self.assertIn('不符',self.check(*args)['定时计划'])

    def test_does_not_create_a_missing_node_or_incident(self):
        d=self.c.root/'empty'
        d.mkdir()
        with patch.dict(os.environ,{'HOME':str(d),'USERPROFILE':str(d)}):
            self.check(reject=True)
        self.assertFalse((d/'.workbuddy').exists())

    def test_preserve_active_window(self):
        c=self.c
        current=c.claim()
        view=self.check('--task',c.task)
        self.assertTrue(view['本机巡检']['执行窗口占用'])
        self.assertTrue(view['本人任务'])
        self.assertEqual(view['待确认写入数'],0)
        c.finish(current)

    def test_expired_keeps_same_mark(self):
        fx=test_checkpoint.Checkpoint()
        self.addCleanup(fx.doCleanups)
        fx.setUp()
        self.c=fx.c
        last=fx.record()
        self.c.now+=timedelta(hours=7)
        view=self.check('--task',self.c.task)
        self.assertIn('已到期',view['租期'])
        self.assertEqual(view['本机巡检']['快照摘要'],last['快照号'][:10])
        (fx.folder/'续查'/'待办队列.json').unlink()
        view=self.check('--task',self.c.task)
        self.assertIn('未通过',view['本机巡检']['断点'])

    def test_busy_db_never_touched(self):
        c=self.c
        c.claim()
        root=b._collab_home(readonly=True)[0]
        (root/'automation.sqlite3-wal').touch()
        self.assertIn('未通过',self.check()['本机巡检']['断点'])

    def test_guest_needs_correct_pins_no_registration(self):
        c=self.c
        s=b.board_read(c.sheet)
        initial=next(r['记录号'] for r in s if r['类型']=='配置')
        args=c.auto_args('bind')[4:]
        argv=['checkup','--guest',*args,'--space-id','space-sample','--folder-id','folder-sample',
              '--table-id',c.table,'--tab-id',c.tab,'--initial-id',initial]
        before=files(c.root)
        view=c.cli(*argv)
        self.assertTrue(view['位置和初始化记录一致'])
        self.assertFalse(view['唯一收件目录'])
        c.cli(*argv[:-1],'wrong-pin',reject=True)
        self.assertEqual(before,files(c.root))

    def test_member_no_owner_rights(self):
        t=test_transport.Relay()
        self.addCleanup(t.doCleanups)
        t.setUp()
        t.run_auto(t.worker,'plan','--cadence','hourly')
        with t.profile(t.worker),patch.object(b,'_board_time',return_value=t.clock):
            before=files(t.top)
            r=self.c.cli('checkup','--workspace',t.worker/'active','--sheet',t.top/'ledger.csv','--facts',t.top/'facts.json')
            self.assertEqual(r['角色'],'成员')
            self.assertTrue(r['多人协作'])
            self.assertFalse(r['允许直接写总表'])
            self.assertEqual(before,files(t.top))
