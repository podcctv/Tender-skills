"""Synthetic scheduled collection on isolated local owner and two-profile journals."""
import json
import sqlite3
import unittest
from contextlib import closing
from datetime import datetime, timedelta
from unittest.mock import patch

import test_checkpoint
import test_incidents
import test_transport
from test_automation import batch as b


def records(query):
    with closing(sqlite3.connect(b._collab_home()[0]/'automation.sqlite3')) as db:
        return db.execute(query).fetchall()


class LocalSweep(unittest.TestCase):
    def setUp(self):
        self.f=test_incidents.OwnerIncidents()
        self.addCleanup(self.f.doCleanups)
        self.f.setUp()
        self.c=self.f.client
        self.run=self.f.work['运行号']
        view=self.f.issue(test_incidents.incident())
        self.packet=self.f.packet(view)
        # The shared fixture deliberately rejects a publish without --human.
        for extra in test_incidents.matching(view,'CLI_ERROR'):
            self.c.append('--packet',extra['文件'])

    def state(self):
        return [records('SELECT * FROM '+name) for name in
                ('runs','grants','outbox','issue_outbox','finished_runs','issue_keys')]

    def reject(self,run):
        old=self.state()
        self.c.auto('sweep','--run',run,reject=True)
        self.assertEqual(self.state(),old)

    def test_active_wrong_lease_and_pending_writer_cannot_sweep(self):
        self.reject(self.run)
        self.c.finish(self.f.work)
        self.reject('f'*32)
        self.c.auto('prepare','--packet',self.packet,*self.c.window_args(False))
        self.reject(self.run)

    def test_export_only_last_finished_lease_and_ack_exactly_once(self):
        self.c.finish(self.f.work)
        orig=self.state()
        for _ in range(2):
            replay=self.c.auto('sweep','--run',self.run)
            self.assertFalse(replay['允许开工'])
            self.assertFalse(replay['总表已更改'])
            self.assertEqual(self.f.packet(replay),self.packet)
            self.assertEqual(self.state(),orig)
        row=self.c.append('--packet',self.packet)
        clean=self.c.auto('sweep','--run',self.run)
        self.assertEqual(clean['异常待回读包数'],0)
        self.assertFalse(clean.get('异常待投递'))
        self.assertEqual(b.board_read(self.c.sheet)[-1],row)
        next_run=self.c.tick()
        self.reject(self.run)
        self.c.finish(next_run)  # two finishes in one clock second
        self.reject(self.run)
        self.assertFalse(self.c.auto('sweep','--run',next_run['运行号'])['允许开工'])
        self.assertFalse(records('SELECT * FROM runs'))

    def test_business_outbox_prevents_sweep_after_window_closed(self):
        job=self.f.job
        packet=self.c.auto('queue','--run',self.run,'--task',job['任务号'],'--head',job['记录号'],
                           '--event','block','--result','模拟停运','--evidence','核验记录')
        self.assertEqual(packet['待投递或核对'][0]['动作'],'受阻')
        self.c.finish(self.f.work)
        self.reject(self.run)

    def test_failure_cannot_recursive_spool(self):
        self.c.finish(self.f.work)
        old=self.state()
        self.packet.write_text('{}',encoding='utf8')
        view=self.c.auto('sweep','--run',self.run)
        self.assertTrue(view['异常同步提醒'])
        self.assertFalse(view.get('异常待投递'))
        self.assertEqual(self.state(),old)


class LocalCollection(unittest.TestCase):
    def setUp(self):
        f=self.f=test_checkpoint.Checkpoint()
        self.addCleanup(f.doCleanups)
        f.setUp()
        self.c=f.c
        self.run=f.original['运行号']
        self.initial=f.record()
        self.key=self.initial['本批'][0]['编号']
        self.folder=f.folder

    def action(self,verb,*args,**kw):
        return self.c.auto(verb,'--run',self.run,*args,**kw)

    def budget(self,delay,**extra):
        path=self.c.root/'client.json'
        data=dict(读取时间=self.c.now.isoformat(),来源='客户端实际截止',运行号=self.run,
                  截止时间=(self.c.now+timedelta(seconds=delay)).isoformat())
        path.write_text(json.dumps(dict(data,**extra)),encoding='utf8')
        return ['--budget',path]

    def test_no_false_window_pause_or_repeated_warning(self):
        for args in ([],['--pause-reason','窗口不足']):
            refusal=self.action('finish',*args)
            self.assertFalse(refusal['已结束'])
            self.assertFalse(refusal['窗口核对']['窗口不足'])
            self.assertEqual(len(test_incidents.matching(refusal,'EARLY_FINISH')),1)
        self.assertTrue(self.action('resume')['允许开工'])
        done=self.action('finish','--pause-reason','用户暂停')
        self.assertTrue(done['已结束'])
        self.assertFalse(test_incidents.matching(done,'COLLECTION_PAUSE'))
        self.assertTrue(self.action('finish')['重复结束'])

    def test_authentic_budget_only_tightens_and_reserves_120_seconds(self):
        c=self.c
        for kw in ({'来源':'预计下轮'},{'读取时间':(c.now-timedelta(seconds=181)).isoformat()},
                   {'运行号':'a'*32},{'截止时间':'2030-04-03T09:00:03'}):
            self.action('heartbeat',*self.budget(75,**kw),reject=True)
        self.assertIsNone(self.action('resume')['窗口核对']['客户端预算余秒'])
        first=self.action('resume',*self.budget(121))
        self.assertTrue(first['允许开工'])
        self.assertEqual(first['窗口核对']['最早限制'],'客户端预算')
        c.now+=timedelta(seconds=1)
        last=self.action('resume',*self.budget(1800))
        self.assertEqual(last['窗口核对']['有效余秒'],120)
        self.assertFalse(last['允许开工'])
        self.assertFalse(records('SELECT * FROM grants'))
        c.now+=timedelta(seconds=121)
        stale=self.action('heartbeat')
        self.assertEqual(stale['窗口核对']['有效余秒'],0)
        self.assertFalse(stale['允许开工'])
        self.assertTrue(self.action('finish','--pause-reason','窗口不足')['已结束'])

    def test_automatic_heartbeat_does_not_extend_actual_client_budget(self):
        self.action('resume',*self.budget(1000))
        self.c.now+=timedelta(seconds=599)
        self.assertFalse(self.f.record()['窗口核对'].get('已自动续本机窗口'))
        self.c.now+=timedelta(seconds=1)
        clock=self.f.record()['窗口核对']
        self.assertTrue(clock['已自动续本机窗口'])
        self.assertEqual((clock['本机窗口余秒'],clock['有效余秒'],clock['心跳建议秒后']),(1500,400,600))
        self.c.now+=timedelta(seconds=401)
        self.assertFalse(self.action('resume')['允许开工'])
        self.assertTrue(self.action('finish')['已结束'])

    def test_cutoff_observed_at_finish_does_not_require_repeat_finish(self):
        done=self.action('finish','--pause-reason','窗口不足',*self.budget(40))
        self.assertTrue(done['已结束'])
        self.assertEqual(done['窗口核对']['有效余秒'],40)
        self.assertEqual(len(test_incidents.matching(done,'COLLECTION_PAUSE')),1)
        self.assertFalse(records('SELECT * FROM grants'))
        replay=self.action('sweep')
        self.assertEqual(test_incidents.matching(done,'COLLECTION_PAUSE'),
                         test_incidents.matching(replay,'COLLECTION_PAUSE'))

    def test_meter_snapshot_failure_does_not_replace_baseline_or_report_progress(self):
        old=records('SELECT baseline,summary FROM run_productivity')
        with patch.dict(b._ops_meter.__globals__,_efficiency_snapshot=lambda *a,**kw:{'快照号':'stale'}):
            failed=self.f.record()
        self.assertTrue(failed['统计提醒'])
        self.assertNotIn('采集效率',failed)
        self.assertEqual(failed['快照号'],self.initial['快照号'])
        self.assertEqual(records('SELECT baseline,summary FROM run_productivity'),old)
        verified=self.action('resume')
        self.assertTrue(verified['允许开工'])
        self.assertEqual(verified['采集效率']['新增尝试数'],0)

    def attempt(self,n,kind='受阻',value='blocked',address='https://example.org/index'):
        path=self.folder/f'visit-{n}.txt'
        path.write_text(value,encoding='utf8')
        item=dict(编号=self.key,方法='栏目',网址=address,结果=kind,原因='429 请求过多'+str(n),
                  下一步='查询其他组',证据=path.name)
        b.write(self.folder/f'log-{n}.json',dict(范围号=self.initial['范围号'],记录=[item]))
        self.c.now+=timedelta(seconds=1)
        now=self.c.now
        class Fixed(datetime):
            @classmethod
            def now(cls,tz=None):
                return now.astimezone(tz)
        with patch.object(b,'datetime',Fixed):
            self.c.cli('next',self.folder,'--record',f'log-{n}.json')
        return self.f.record()

    def test_stalled_repetition_metrics_keep_first_baseline_until_finish(self):
        self.assertIsNone(self.initial['采集效率']['新增尝试数'])
        one=self.attempt(1)
        self.assertEqual(one['采集效率']['新增尝试数'],1)
        advice=one['异常补偿'][0]
        self.assertEqual((advice['类别'],advice['同入口建议至少等待秒']),('限流',900))
        self.assertFalse(advice['允许自动重发'])
        two=self.attempt(2)
        metrics=two['采集效率']
        self.assertEqual([metrics[k] for k in ('新增尝试数','新增重复检索次数','停滞组数','有效推进组数')],[2,1,1,0])
        self.assertEqual(two['异常补偿'][0]['同入口建议至少等待秒'],1800)
        self.assertEqual(self.action('resume')['采集效率'],metrics)
        self.assertEqual(self.action('finish','--pause-reason','用户暂停')['采集效率'],metrics)
        self.assertEqual(records('SELECT baseline FROM run_productivity'),[(None,)])
        self.assertFalse(self.c.tick()['采集效率']['基线可比'])

    def test_resumed_signal_requires_same_route_distinct_verified_progress(self):
        first=self.attempt(1)
        self.assertEqual(len(test_incidents.matching(first,'SOURCE_BLOCKED')),1)
        other=self.attempt(2,'进展','other','https://example.org/different')
        self.assertFalse(test_incidents.matching(other,'SOURCE_RESUMED'))
        last=self.attempt(3,'进展','fresh')
        packets=test_incidents.matching(last,'SOURCE_RESUMED')
        self.assertEqual(len(packets),1)
        self.assertEqual(test_incidents.matching(self.f.record(),'SOURCE_RESUMED'),packets)
        journal=b.read(self.folder/'续查'/'任务进度.json')['尝试记录'][self.key]
        fail,_,ok=journal
        self.assertEqual(list(b._ops_resumed(self.folder,journal)),[(fail['记录号'],ok['记录号'])])
        for bad in (dict(ok,登记时间=fail['登记时间']),dict(ok,记录号='0'*20),dict(ok,摘要值=fail['摘要值'])):
            self.assertFalse(list(b._ops_resumed(self.folder,[fail,bad])))
        (self.folder/'visit-3.txt').write_text('changed',encoding='utf8')
        self.assertFalse(list(b._ops_resumed(self.folder,journal)))


class RemoteSegment(unittest.TestCase):
    def test_one_head_one_segment_heartbeat_never_renews_the_task(self):
        f=test_transport.Relay()
        self.addCleanup(f.doCleanups)
        f.setUp()
        claim=f.publish()
        f.run_auto(f.worker,'finish','--run',claim['运行号'])
        f.clock+=timedelta(minutes=60)
        f.send(claim)
        lease=f.run_auto(f.worker,'tick')
        self.assertTrue(lease['允许开工'])
        self.assertEqual(lease['窗口核对']['成员分段余秒'],600)
        self.assertEqual(lease['窗口核对']['最早限制'],'成员分段')
        run=lease['运行号']
        f.clock+=timedelta(seconds=479)
        beat=f.run_auto(f.worker,'heartbeat','--run',run)
        self.assertEqual(beat['窗口核对']['成员分段余秒'],121)
        self.assertEqual(beat['窗口核对']['本机窗口余秒'],1500)
        f.clock+=timedelta(seconds=1)
        short=f.run_auto(f.worker,'resume','--run',run)
        self.assertFalse(short['允许开工'])
        self.assertTrue(short['窗口核对']['窗口不足'])
        f.clock+=timedelta(seconds=120)
        request=f.run_auto(f.worker,'resume','--run',run)
        self.assertFalse(request['允许开工'])
        self.assertEqual(request['待投递或核对'][0]['动作'],'续期')
        self.assertEqual(f.rows[-1]['动作'],'领取')
        self.assertNotIn('允许写入',request)


class RetryHints(unittest.TestCase):
    def test_backoff_is_bounded_route_specific_and_not_replay(self):
        now=b._board_time()
        item=dict(结果='受阻',方法='栏目',网址='https://example.org',登记时间=now.isoformat())
        key='检索日志:S0001'
        def advice(*seq):
            return b._ops_retry({key:list(seq)},[key],now)
        first=dict(item,原因='429')
        capped=advice(*([first]*10))[0]
        self.assertEqual(capped['同入口建议至少等待秒'],3600)
        self.assertFalse(capped['允许自动重发'])
        change=advice(first,dict(first,网址='https://example.org/alt'))[0]
        self.assertEqual(change['连续受阻'],1)
        self.assertEqual(change['同入口建议至少等待秒'],900)
        self.assertEqual(advice(first,dict(first,结果='进展')),[])
        for cause,kind in [('timeout','网络异常'),('401','权限受限'),('HTTP 403','访问受阻'),
                           ('分页异常','栏目边界'),('文件路径','本地证据'),('其他','一般受阻')]:
            row=advice(dict(item,原因=cause))[0]
            self.assertEqual(row['类别'],kind)
            self.assertFalse(row['允许自动重发'])
            self.assertNotIn('example.org',str(row))
