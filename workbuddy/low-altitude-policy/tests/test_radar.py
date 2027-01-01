"""In-memory fixtures and private local snapshots only. No website is contacted."""
import csv
import hashlib
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace

from test_automation import batch as b


class RadarIntegrationTests(unittest.TestCase):
    def setUp(self):
        directory=tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.root=Path(directory.name).resolve()
        self.store=self.root/'evidence'
        self.out=self.root/'alerts'

    def receive(self,ids=(1,2,3,4,5),change=False,stamp='2026-12-21'):
        take=self.root/('take'+str(len(list(self.root.glob('take*')))))
        take.mkdir()
        samples=b._govproc_samples()
        items=[]
        for n in ids:
            body=samples[n-1]['content']
            if n==5 and change:body=body.replace(b'2027-01-05',b'2027-02-03')
            path=take/(str(n)+'.html')
            path.write_bytes(body)
            items.append(dict(kind='政府采购',group='Q-E06',time=stamp+'T09:00:00+08:00',status=200,
                              url='https://zfcg.czt.zj.gov.cn/site/detail?articleId=DEMO_'+str(n),
                              size=len(body),path=path.name,sha256=hashlib.sha256(body).hexdigest()))
        obs=take/'observations.json'
        b.write(obs,dict(code='330600',year=2026,items=items))
        return b._collect_run(SimpleNamespace(action='review',store=self.store,input=obs))

    def scan(self,day='2027-01-01',out=None):
        return b._collect_radar(SimpleNamespace(store=self.store,out=out or self.out,as_of=day))

    def test_demo(self):
        self.assertEqual(b._radar_demo(SimpleNamespace(action='selftest'))['重复新增'],0)
        sample=SimpleNamespace(action='demo',out=self.out)
        receipt=b._radar_demo(sample)
        self.assertTrue(receipt['虚构示例'])
        self.assertEqual(receipt['级别统计'],{'P0':1,'P1':1,'P2':1})
        page=(Path(receipt['预警目录'])/'采购与合同预警.html').read_text(encoding='utf-8')
        self.assertIn('虚构演练',page)
        self.assertNotIn('<a ',page)
        with self.assertRaises(ValueError):b._radar_demo(sample)

    def test_collect_to_scan(self):
        report=self.receive()['汇总']
        self.assertEqual(report['政府采购本期解析数'],5)
        self.assertEqual(report['政府采购项目数'],3)
        self.assertEqual(report['政府采购待核项目数'],0)
        a=self.scan()
        self.assertEqual(a['本次提醒数'],3)
        self.assertFalse(a['已外发'] or a['总表已更改'])
        dest=Path(a['预警目录'])
        snap=(dest/'预警.json').read_bytes()
        with (dest/'待跟踪.csv').open(encoding='utf-8-sig',newline='') as f:
            rows=list(csv.DictReader(f))
        self.assertEqual([r['剩余天数'] for r in rows],['4','23',''])
        self.assertEqual((dest/'采购与合同预警.html').read_text(encoding='utf-8').count('href='),5)
        self.assertEqual(self.receive()['状态'],'复用')
        replay=self.scan()
        self.assertEqual(replay['状态'],'复用')
        self.assertEqual(replay['本次提醒数'],0)
        self.assertEqual(replay['预警目录'],str(dest))
        self.assertEqual(self.scan('2027-01-02')['本次提醒数'],0)
        self.assertEqual(self.scan('2027-01-05')['本次提醒'][0]['类别'],'截止时刻待核')
        self.assertEqual(snap,(dest/'预警.json').read_bytes())

    def test_scope_date_and_rollback(self):
        self.receive()
        with self.assertRaises(ValueError):self.scan('2026-12-20')
        with self.assertRaises(ValueError):self.scan(out=self.store/'nested')
        old=(self.store/'latest.json').read_bytes()
        self.scan()
        with self.assertRaises(ValueError):self.scan('2026-12-31')
        self.receive(stamp='2026-12-22')
        self.assertEqual(self.scan()['本次提醒数'],0)
        index=self.out/'预警状态.json'
        before=index.read_bytes()
        (self.store/'latest.json').write_bytes(old)
        with self.assertRaises(ValueError):self.scan('2027-01-02')
        self.assertEqual(index.read_bytes(),before)

    def test_change_and_incomplete_observations(self):
        self.receive()
        self.scan()
        self.receive(ids=(1,2,4,5),change=True,stamp='2026-12-22')
        diff=self.scan()
        self.assertEqual(diff['级别统计']['待核'],2)
        self.assertFalse(any(r['日期'] for r in diff['本次提醒']))
        self.assertEqual(self.scan()['本次提醒数'],0)

    def test_detect_alert_tamper(self):
        self.receive()
        dest=Path(self.scan()['预警目录'])
        for f in ['采购与合同预警.html','待跟踪.csv','预警.json']:
            path=dest/f
            old=path.read_bytes()
            path.write_bytes(old+b' ')
            with self.assertRaises(ValueError):self.scan()
            path.write_bytes(old)

    def test_detect_input_tamper(self):
        receipt=self.receive()
        self.scan()
        (Path(receipt['目录'])/'政府采购.json').write_bytes(b'{}')
        with self.assertRaises(ValueError):self.scan()

    def test_superseding_announcement_and_unreadable_shell(self):
        first,*_,last=[b._govproc_read(i['content'],i['url'],i['code'],True) for i in b._govproc_samples()]
        empty=b._tracking_plan([])
        scope={'地区代码':'330600'}
        before=b._radar_combine({x['id']:x for x in (first,last)},None,True,empty,scope)
        change=dict(last,id=first['id'],sha256='7'*64,stage='终止',deadline=None)
        for obj in (
            b._radar_combine({first['id']:change,last['id']:last},before,True,empty,scope),
            b._radar_combine({first['id']:dict(change,number=None),last['id']:last},None,True,empty,scope),
            b._radar_combine({last['id']:last},None,True,empty,scope,['unreadable'])):
            self.assertTrue(next(x['hold'] for x in obj['预警输入'] if x['id']==last['id']))
            self.assertFalse(any(v['级别']=='P0' for v in b._renewal_scan(obj['预警输入'],'2027-01-01')['预警']))

    def test_lone_result_needs_review(self):
        rec=b._notice_parse('Z2',b._notice_samples()['Z2'])
        track=b._tracking_plan([dict(rec,url='https://example.org/notice/detail.html?id=2')])
        data=b._radar_combine({},None,False,track,{'地区代码':'330600'})
        self.assertEqual([x['hold'] for x in data['预警输入']],[True])
