"""Offline rehearsal of collection feedback. Only generated response bodies are used."""
import csv
from datetime import timedelta
import hashlib
from pathlib import Path
import tempfile
import unittest

import test_automation as auto

b=auto.batch


class FeedbackTests(unittest.TestCase):
    def setUp(self):
        sandbox=tempfile.TemporaryDirectory()
        self.addCleanup(sandbox.cleanup)
        self.root=Path(sandbox.name)
        self.now=b._board_time()
        self.day=self.now.date().isoformat()
        self.state=dict(导航头='',导航={},索引头={},线索=[],现状={},异常明细={})
        self.group='Q-B02'
        self.code='330600'
        self.area=b._catalog(2026)[1][self.code]
        choices=b._guide_plan(self.state,self.area,[self.group])['路线'][0]['本级入口']
        self.url=choices[0]['入口']
        self.second=next(c['入口'] for c in choices if b._guide_host(c['入口'])!=b._guide_host(self.url))

    def request(self,url=None,raw=b'<html><h1>403 Forbidden</h1></html>',status=403,**kwargs):
        url=url or self.url
        item=dict(id='D1',kind='导航',code=self.code,group=self.group,url=url,final_url=url,
                  time=self.now.isoformat(),status=status,content=raw,sha256=hashlib.sha256(raw).hexdigest(),size=len(raw))
        return {**item,**kwargs}

    def collect(self,observations,history=(),out='new',demo=False,day=None):
        return b._feedback_process(observations,[self.root/k/'反馈.csv' for k in history],
                                   self.root/out,2026,day or self.day,demo)

    def test_cross_host_conditions_and_replay(self):
        obs=[self.request(),self.request(self.second,id='D2')]
        first=self.collect(obs)
        self.assertEqual(first['最近信号'],{'跨站受阻':2})
        self.assertFalse(first['在册排序分有变化'])
        self.assertEqual(first['复核建议'],{'核网络与访问条件':2})
        self.assertFalse(first['允许自动维护'] or first['允许据此结案'] or first['已参考团队总表'])
        with (self.root/'new'/'排序变动.csv').open(encoding='utf-8-sig') as f:
            rows=list(csv.DictReader(f))
        self.assertEqual(sum(x['探索轮换']=='True' for x in rows),1)
        again=self.collect(obs[::-1],['new'],'again')
        self.assertEqual((again['累计反馈'],again['新增反馈'],again['序位有变化']),(2,0,0))
        self.assertEqual((self.root/'new'/'反馈.csv').read_bytes(),(self.root/'again'/'反馈.csv').read_bytes())
        base=b._guide_plan(self.state,self.area,[self.group])
        self.state['导航'][self.area,'通用',self.url]=dict(状态='停用')
        route=b._learn_apply(base,self.state,[self.root/'new'/'反馈.csv'])['路线'][0]
        self.assertNotIn(self.url,[x['入口'] for x in route['本级入口']])

    def test_verified_list_does_not_close_a_column(self):
        raw='<html><li><a href="/art/2026/notice.html">示例通知</a></li>联系人样本</html>'.encode()
        report=self.collect([self.request(raw=raw,status=200)])
        self.assertEqual(report['最近信号'],{'列表可读':1})
        self.assertEqual(report['在册排序分有变化'],1)
        self.assertFalse(report['允许据此结案'])
        for f in (self.root/'new').iterdir():
            self.assertNotIn('联系人样本'.encode(),f.read_bytes())
            self.assertNotIn(b'/art/2026/notice.html',f.read_bytes())

    def test_exclude_proxy_failed_downloads_and_private_addresses(self):
        private='https://new.example.gov.cn/?token=unsafe_field_123'
        obs=[self.request(private),self.request(final_url=private),self.request(raw=b'blocked by proxy'),
             self.request(size=0),self.request(sha256='a'*64),self.request(exit=28),
             self.request(group='X99'),self.request(code='999999'),self.request(status=410),
             self.request(raw=b'not html',status=200),self.request(time=self.now.replace(tzinfo=None).isoformat()),
             self.request(time=(self.now+timedelta(days=1)).isoformat()),self.request(虚构示例=True),
             self.request(status=403,raw=b'<html>success</html>'),self.request(kind='采购')]
        report=self.collect(obs)
        self.assertEqual(report['仅保留线索'],len(obs)-1)
        self.assertFalse(report['累计反馈'])
        self.assertFalse((self.root/'new'/'反馈.csv').exists())
        for f in (self.root/'new').iterdir():
            self.assertNotIn(b'unsafe_field_123',f.read_bytes())

    def test_exclude_outside_history_and_keep_eligible_feedback(self):
        good=self.request()
        bad=self.request('https://new.example.gov.cn/')
        off=b._learn_row(self.area,self.group,bad['url'],self.day,'受阻',bad['sha256'])
        (self.root/'hist').mkdir()
        b._catalog_csv(self.root/'hist'/'反馈.csv',b._learn_fields,[off.values()])
        report=self.collect([good,bad],['hist'])
        self.assertEqual(report['最近信号'],{'受阻':1})
        self.assertEqual(report['历史非本级排除'],1)
        self.assertEqual(report['仅保留线索'],1)
        self.assertEqual(report['累计反馈'],1)
        again=self.collect([],['new'],'again')
        self.assertEqual((again['累计反馈'],again['新增反馈']),(1,0))
        self.assertEqual((self.root/'new'/'反馈.csv').read_bytes(),(self.root/'again'/'反馈.csv').read_bytes())

    def test_limited_authority_and_stale_day(self):
        unconfirmed=self.request(status=429,raw=b'Too Many Requests')
        obs=[unconfirmed,dict(unconfirmed,id='D2',origin_verified=True)]
        report=self.collect(obs)
        self.assertEqual((report['仅保留线索'],report['限流暂缓入口数']),(1,1))
        route=b.read(self.root/'new'/'下一轮路线.json')['路线'][0]
        self.assertIn(self.url,route['限流暂缓入口'])
        self.assertNotIn(self.url,[x['入口'] for x in route['本级入口']])
        other=self.collect(obs,out='other',day=(self.now.date()-timedelta(days=1)).isoformat())
        self.assertFalse(other['累计反馈'])

    def test_synthetic_and_real_never_combine(self):
        self.assertEqual(b._feedback_selftest()['状态'],'通过')
        sample=b._feedback_samples(self.day)
        report=self.collect(sample,demo=True)
        self.assertTrue(report['虚构示例'])
        self.assertFalse(self.collect(sample,out='out')['纳入学习'])
        with self.assertRaises(ValueError):self.collect([self.request()],['new'],'unsafe')
        self.assertFalse((self.root/'unsafe').exists())
        with self.assertRaises(FileExistsError):self.collect([self.request()])
        self.assertEqual(self.collect([],out='empty')['观察记录'],0)


if __name__=='__main__':unittest.main()
