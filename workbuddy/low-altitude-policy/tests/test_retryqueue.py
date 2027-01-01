"""Synthetic checkpoint replays. No network, automation state, or workspaces."""
import argparse
from datetime import datetime, timedelta, timezone
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import Mock, patch

from test_automation import batch as b


class RetryQueue(unittest.TestCase):
    def setUp(self):
        directory=tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.folder=Path(directory.name).resolve()/'synthetic'
        self.area='浙江省/绍兴市'
        b.plan(argparse.Namespace(region=[self.area],group=['Q-B02','Q-C01','X1'],exact_region=True,
              exact_groups=True,start='2024-01-01',as_of='2026-12-31',mode='topic',topic='离线演练',out=self.folder))
        self.scope=b.read(self.folder/'plan.json')
        self.data=b.read(self.folder/'results.json')
        self.serial=0
        self.refresh()

    def refresh(self,record=None):
        (self.folder/'results.json').write_text(json.dumps(self.data),encoding='utf-8')
        b.next_batch(self.folder,self.scope,self.data,b.audit(self.scope,self.data,self.folder),record=record)

    def attempt(self,s='S0001',**values):
        self.serial+=1
        name=str(self.serial)
        (self.folder/(name+'.txt')).write_text('test '+name,encoding='utf-8')
        item=dict(编号='检索日志:'+s,结果='受阻',方法='站内检索',证据=name+'.txt',
                  原因='HTTP 429',网址='https://example.org/private?q=secret',下一步='复核公开来源')
        item.update(values)
        b.write(self.folder/(name+'.json'),dict(范围号=self.scope['范围号'],记录=[item]))
        self.refresh(name+'.json')
        return b._board_deadline(b.read(self.folder/'续查/任务进度.json')['尝试记录'][item['编号']][-1]['登记时间'])

    def pick(self,now=None,allowed=('S0001',),**kw):
        return b._retryqueue_pick(self.folder,dict(地区=self.area),allowed,now or datetime.now(timezone.utc),**kw)

    def test_selftest(self):
        self.assertEqual(b._retryqueue_selftest()['状态'],'通过')

    def test_deadline_uses_real_registration_and_seconds(self):
        when=self.attempt(**{'Retry-After':'7200'})
        report=self.pick(when+timedelta(minutes=60))
        self.assertEqual((report['等待数'],report['下一编号']),(1,''))
        self.assertEqual(b._board_deadline(report['最早重试时间']),when+timedelta(hours=2))
        self.assertEqual(self.pick(when+timedelta(hours=2))['下一编号'],'检索日志:S0001')
        self.assertFalse(report['允许直接采集'])
        self.assertNotIn('example.org',str(report))
        self.assertNotIn('secret',str(report))
        self.assertNotIn(str(self.folder),str(report))

    def test_http_date_and_timezones(self):
        from email.utils import format_datetime
        until=(datetime.now(timezone.utc)+timedelta(days=1)).replace(microsecond=0)
        self.attempt(**{'retry-after':format_datetime(until,usegmt=True),'HTTP状态':503,'原因':'服务不可用'})
        local=until.astimezone(timezone(timedelta(hours=8)))
        self.assertEqual(self.pick(local-timedelta(seconds=1))['最早重试时间'],local.isoformat())
        self.assertEqual(self.pick(local)['等待数'],0)

    def test_exponential_limit(self):
        for why,delay in [('HTTP 502',5),('连接超时',10),('timeout',20)]:
            stamp=self.attempt(原因=why)
            self.assertEqual(b._board_deadline(self.pick(stamp)['最早重试时间']),stamp+timedelta(minutes=delay))
        stamp=self.attempt(原因='503')
        self.assertEqual(self.pick(stamp+timedelta(days=30))['需人工数'],1)
        self.attempt(结果='进展',原因='恢复后发现新栏目')
        self.assertEqual(self.pick()['可执行数'],1)

    def test_manual_causes_and_malformed_server_header(self):
        for fields in [dict(原因='HTTP 401'),dict(原因='HTTP 403 timeout'),dict(原因='验证码 429'),
                       dict(原因='timeout',HTTP状态=403),dict(原因='未知故障')]:
            self.attempt(**fields)
            self.assertEqual(self.pick()['需人工数'],1)
            self.attempt(结果='进展',原因='已复核')
        self.attempt(**{'Retry-After':'-1'})
        self.assertEqual(self.pick()['需人工数'],1)

    def test_budget_and_one_try_per_group(self):
        allowed=['S0001','S0002','S0003']
        start=self.pick(allowed=allowed)['当前次数']
        self.attempt(结果='进展')
        self.assertEqual(self.pick(allowed=allowed,baseline=start)['下一编号'],'检索日志:S0002')
        r=self.pick(allowed=allowed,baseline=start,limit=1)
        self.assertEqual((r['本轮已查数'],r['可执行数'],r['下一编号']),(1,0,''))
        self.assertEqual(self.pick(baseline=start)['下一编号'],'')
        self.assertEqual(self.pick()['下一编号'],'检索日志:S0001')
        with self.assertRaises(ValueError):self.pick(baseline={'检索日志:S0001':2})
        for allowed in (['S0000'],['S0001','S0001'],['S9999'],['附件:S0001']):
            with self.assertRaises(ValueError):self.pick(allowed=allowed)
        with self.assertRaises(ValueError):self.pick(datetime(2026,1,1))
        with self.assertRaises(ValueError):self.pick(limit=True)
        with self.assertRaises(ValueError):
            b._retryqueue_pick(self.folder,dict(地区='浙江省'),['S0001'],datetime.now(timezone.utc))
        self.assertEqual(self.pick(allowed=[])['下一编号'],'')

    def test_priority_and_backoff_do_not_block_other_groups(self):
        stamp=self.attempt(原因='HTTP 503')
        self.attempt('S0002',结果='进展')
        r=self.pick(stamp+timedelta(minutes=1),['S0001','S0002','S0003'])
        self.assertEqual((r['下一编号'],r['等待数'],r['可执行数']),('检索日志:S0003',1,2))
        self.assertEqual(self.pick(stamp+timedelta(minutes=1),['S0001','S0002'])['下一编号'],'检索日志:S0002')

    def test_held_and_changed_basis(self):
        self.data['检索日志'][0]['状态']='部分'
        self.attempt(结果='无新增')
        self.attempt(结果='无新增',方法='浏览器',网址='https://example.org/list')
        report=self.pick()
        self.assertEqual((report['受限待核数'],report['下一编号']),(1,''))
        self.data['检索日志'][0]['入口']='https://example.org/new'
        self.refresh()
        self.assertEqual(self.pick()['可执行数'],1)
        self.attempt(结果='无新增')
        self.attempt(结果='无新增')
        self.assertEqual((self.pick()['需人工数'],self.pick()['受限待核数']),(1,0))

    def test_mismatched_view_or_live_change_rejected(self):
        guard=b._retryqueue_pick.__globals__
        with patch.dict(guard,{'_efficiency_stamp':Mock(side_effect=['a','b'])}):
            with self.assertRaises(ValueError):self.pick()
        for filename,field in [('待办队列.json','快照号'),('任务进度.json','范围号')]:
            path=self.folder/'续查'/filename
            raw=path.read_bytes()
            path.write_text(json.dumps({**b.read(path),field:'0'*20}),encoding='utf-8')
            with self.assertRaises(ValueError):self.pick()
            path.write_bytes(raw)

    def test_child_selection_without_replaying_exhausted_column(self):
        job=dict(编号='检索日志:S0001',依据号='current',未核子任务=['C1','C2'])
        now=datetime.now(timezone.utc)
        h=[dict(依据号='current',子任务号='C1',结果='受阻',原因='验证码')]
        self.assertEqual(b._retryqueue_group(self.folder,job,h,set(),now)[3],'C2')
        h.append(dict(依据号='current',子任务号='C2',结果='受阻',原因='timeout',登记时间=now.isoformat()))
        self.assertEqual(b._retryqueue_group(self.folder,job,h,set(),now)[0],'等待')

    def test_probe_is_read_only(self):
        self.attempt(结果='无新增')
        def files():
            return {p:(p.stat().st_mtime_ns,p.read_bytes()) for p in self.folder.rglob('*') if p.is_file()}
        before=files()
        self.assertEqual(self.pick(),self.pick())
        self.assertEqual(files(),before)
