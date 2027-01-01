"""End-to-end tests use disposable client fixtures and generated responses only."""
import hashlib
import json
import os
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

import test_automation as client
b=client.batch


class CollectTests(unittest.TestCase):
    def setUp(self):
        tmp=tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.tmp=Path(tmp.name).resolve()
        self.store=self.tmp/'history'
        self.obs=self.tmp/'input.json'
        self.raw=b._notice_samples()

    def sample(self,k,at='2026-10-01T09:00:00+08:00',payload=None,status=200,root=None):
        raw=payload if payload is not None else self.raw[k]
        folder=root or self.tmp
        file=folder/(k+'.html')
        file.write_bytes(raw)
        return dict(kind='采购',group='Q-E06',url='https://www.sxcfjt.net/notice/detail.html?id='+k[1:],
                    status=status,time=at,path=file.name,size=len(raw),sha256=hashlib.sha256(raw).hexdigest())

    def review(self,items,code='330600'):
        self.obs.write_text(json.dumps(dict(code=code,year=2026,items=items)),encoding='utf8')
        return b._collect_run(SimpleNamespace(action='review',store=self.store,input=self.obs))

    def test_full_kit(self):
        result=b._collect_run(SimpleNamespace(action='selftest'))
        self.assertTrue(result['虚构示例'])
        self.assertFalse(result['已联网'])

    def test_real_mode_identity_and_repeat(self):
        notices=[self.sample(k) for k in self.raw]
        first=self.review(notices)
        second=self.review(notices[::-1])
        self.assertEqual(second['快照'],first['快照'])
        self.assertEqual((first['本次新增建议'],second['本次新增建议']),(3,0))
        self.assertEqual(first['汇总']['本轮配对'],2)
        self.assertFalse(first['汇总']['允许据此结案'])
        with self.assertRaises(ValueError):self.review(notices,'330604')
        self.assertEqual(b._pulse_head(self.store),first['快照'])

    def test_failures_and_reappearance(self):
        self.review([self.sample('Z1'),self.sample('Z2')])
        a=self.review([self.sample('Z2','2026-10-02T08:00:00+08:00',b'Forbidden',403)])
        self.assertEqual(a['汇总']['本轮配对'],0)
        b0=self.review([self.sample('Z2','2026-10-03T08:00:00+08:00',b'login')])
        self.assertTrue(b0['汇总']['原件待核'])
        self.assertEqual(b0['汇总']['低空公告'],0)
        c=self.review([self.sample(k,'2026-10-04T10:00:00+08:00') for k in ['Z1','Z2']])
        self.assertEqual(c['汇总']['本轮配对'],1)
        self.assertEqual(c['本次新增建议'],0)
        self.assertEqual(b._collect_run(SimpleNamespace(action='verify',store=self.store))['快照数'],4)

    def test_older_same_day_version_and_equal_time_conflict(self):
        self.review([self.sample('Z2')])
        prior=self.raw['Z2'].replace(b'111200',b'222400')
        second=self.review([self.sample('Z2','2026-10-01T11:00:00+08:00',prior)])
        self.assertTrue(b.read(Path(second['目录'])/'采购增量.json')['待核版本'])
        self.review([self.sample('Z1','2026-10-01T12:00:00+08:00')])
        safe=b._pulse_head(self.store)
        for stamp in ('2026-10-01T09:00:00+08:00','2026-10-01T03:00:00+00:00'):
            with self.assertRaises(ValueError):self.review([self.sample('Z2',stamp),self.sample('Z1','2026-10-03T09:00:00+08:00')])
            self.assertEqual(b._pulse_head(self.store),safe)

    def test_index_omissions_and_no_mixing_versions(self):
        listing=dict(self.sample('Z9',payload=b'<a href="detail.html?id=1">a</a>'),kind='公告列表',
                     url='https://www.sxcfjt.net/notice/index.html')
        first=self.review([listing,self.sample('Z1'),self.sample('Z2')])
        self.assertEqual(len(first['汇总']['列表核对']['未在当前列表出现']),1)
        with self.assertRaises(ValueError):self.review([listing,dict(listing,time='2026-10-02T10:00:00+08:00')])
        only=self.review([listing])
        self.assertIsNone(only['汇总']['本轮配对'])
        self.assertEqual(only['本次新增建议'],0)

    def test_corrupt_history_and_origin_protection(self):
        r=self.sample('Z1')
        for field in (dict(sha256='0'*64),dict(path='../Z1.html'),dict(url=r['url']+'&secret=x'),
                      dict(group='X2'),dict(kind='导航'),dict(final_url='https://example.org/'),dict(status=True),
                      dict(code='999999'),dict(time='2038-01-01T00:00:00Z'),dict(simulate=True)):
            with self.assertRaises(ValueError):self.review([{**r,**field}])
        one=self.review([r])
        (Path(one['目录'])/'复盘.json').write_bytes(b'{}')
        with self.assertRaises(ValueError):self.review([r])
        with self.assertRaises(ValueError):b._collect_run(SimpleNamespace(action='verify',store=self.store))

    def test_interrupt_and_lock(self):
        r=self.sample('Z1')
        first=self.review([r])
        with b._pulse_lock(self.store):
            with self.assertRaises(ValueError):self.review([r])
        with patch.object(os,'replace',side_effect=OSError('interrupted')):
            with self.assertRaises(OSError):self.review([self.sample('Z2')])
        self.assertEqual(first['快照'],b._pulse_head(self.store))
        ok=self.review([self.sample('Z2')])
        self.assertEqual(ok['快照数'],2)

    def test_stage_checkpoint_resume(self):
        c=client.OwnerAutomationTests()
        self.addCleanup(c.doCleanups)
        original=b._board_event
        def event(**args):
            if args.get('类型')=='草稿':args['地区']='浙江省/绍兴市'
            return original(**args)
        with patch.object(b,'_board_event',side_effect=event):c.setUp()
        view=c.claim()
        folder=Path(view['建议批次目录'])
        c.cli('plan','--region','浙江省/绍兴市','--exact-region','--group','Q-E06','--group','Q-B02',
              '--topic','核对','--start','2024-01-01','--as-of','2026-12-31','--out',folder)
        def save():
            return c.auto('checkpoint','--run',view['运行号'],'--task',c.task,
                          '--head',view['任务']['记录号'],'--folder',folder)
        save()
        readout=folder/'logs'/'round'
        readout.mkdir(parents=True)
        rows=[self.sample(k,root=readout) for k in ['Z1','Z2']]
        state=dict(导航头='',导航={},索引头={},线索=[],现状={},异常明细={})
        route=b._guide_plan(state,'浙江省/绍兴市',['Q-B02'])['路线'][0]['本级入口'][0]['入口']
        rows.append(dict(self.sample('Z9',payload=b'<html><h1>403 Forbidden</h1></html>',root=readout,status=403),
                         url=route,kind='导航',group='Q-B02'))
        file=readout/'observations.json'
        draft=readout/'尝试草稿.json'
        b.write(file,dict(code='330600',year=2026,items=rows))
        response=c.cli('collect','stage',folder,'--input',file,'--out',draft)
        self.assertEqual(response['待核草稿数'],3)
        c.cli('next',folder,'--record',response['草稿相对路径'],reject=True)
        actual=b.read(draft)
        for item in actual['记录'][:2]:item.update(结果='进展',原因='已核对公告')
        wrong=json.loads(json.dumps(actual))
        del wrong['记录'][0]['HTTP']
        b.write(readout/'bad.json',wrong)
        c.cli('next',folder,'--record','logs/round/bad.json',reject=True)
        self.assertFalse(b.read(folder/'续查'/'任务进度.json')['尝试记录'])
        b.write(readout/'ok.json',actual)
        c.cli('next',folder,'--record','logs/round/ok.json')
        collected=save()
        self.assertIn('采集复盘',collected,str(collected.get('复盘提醒')))
        self.assertEqual(collected['主动预警']['本次提醒数'],1)
        self.assertFalse(collected['主动预警']['已外发'])
        self.assertTrue(collected['资料入库']['包含采购专项'])
        self.assertTrue(collected['采集复盘']['本次新快照'])
        self.assertTrue(collected['采集复盘']['反馈已加载'])
        self.assertEqual(collected['采集复盘']['累计反馈'],1)
        self.assertEqual(collected['采集复盘']['待跟踪'],1)
        self.assertEqual(collected['检索导航']['反馈统计']['去重后'],1)
        again=save()
        self.assertEqual(again['采集复盘']['本次新增建议'],0)
        resumed=c.auto('resume','--run',view['运行号'])
        self.assertEqual(resumed['主动预警']['本次提醒数'],0)
        self.assertTrue(resumed['采集复盘']['反馈已加载'])
        static=c.cli('collect','batch',folder,'--code','330600','--store',self.store)
        self.assertEqual(static['汇总']['本轮配对'],1)
        self.assertFalse(resumed['采集复盘']['允许自动派单'])
        # A newly registered observation which fails during local analysis must not reload older hints.
        typed=dict(actual['记录'][2],抓取时间='2026-10-02T09:01:00+08:00')
        b.write(readout/'next.json',dict(范围号=actual['范围号'],记录=[typed]))
        c.cli('next',folder,'--record','logs/round/next.json')
        with b._pulse_lock(Path(collected['采集复盘']['复盘目录']).parents[1]):
            self.assertIn('复盘提醒',save())
        blocked=c.auto('resume','--run',view['运行号'])
        self.assertNotIn('采集复盘',blocked)
        self.assertIn('复盘提醒',blocked)
        self.assertEqual(save()['采集复盘']['累计反馈'],2)
