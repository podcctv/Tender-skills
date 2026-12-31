"""Cross-snapshot regression with private temporary folders and fictitious records."""
import argparse
from datetime import date
import json
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch
from test_automation import batch as b


class Pulse(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.source = self.root/'sources'
        self.source.mkdir()
        self.a = argparse.Namespace(store=self.root/'store', batch=[], root=[], index=None,
                                    scenes=[], bulletins=[], as_of='2026-12-30')
        self.link = 'https://bulletin.invalid/notice/123.html'

    def day(self, n=30, urls=None, archived=True, demo=True):
        f = self.source/('day'+str(n)+'.json')
        f.write_text(json.dumps(dict(date='2026-12-'+str(n), count=len(urls or []), urls=urls or [],
                                     archived=archived, 虚构示例=demo)), encoding='utf-8')
        self.a.bulletins=[f]
        self.a.as_of='2026-12-'+str(n)

    def test_day_carry_and_idempotence(self):
        self.day(urls=[self.link])
        self.assertEqual(b._pulse_refresh(self.a)['状态'],'初始基线')
        self.day(31,archived=False)
        info=b._pulse_refresh(self.a)
        self.assertEqual(info['汇总']['日报地址'],1)
        self.assertEqual(info['汇总']['全景线索'],0)
        self.assertEqual(info['汇总']['日报未归档'],['2026-12-31'])
        self.day(31,urls=[self.link,self.link+'2'])
        info=b._pulse_refresh(self.a)
        self.assertEqual(info['本次新增地址'],1)
        again=b._pulse_refresh(self.a)
        self.assertEqual(again['快照'],info['快照'])
        self.assertEqual((again['本次新增地址'],again['本次变动']),(0,0))
        self.assertEqual(b._pulse_load(self.a.store,info['快照'])[1],3)
        self.day(31)
        with self.assertRaises(ValueError): b._pulse_refresh(self.a)
        self.assertEqual(b._pulse_head(self.a.store),info['快照'])

    def test_zero_distinct_from_missing(self):
        self.day()
        r=b._pulse_refresh(self.a)
        self.assertEqual(r['汇总']['已归档零条'],['2026-12-30'])
        self.assertFalse(r['汇总']['日报未归档'])

    def test_bad_date_count_and_duplicates(self):
        for patching in [dict(count=True),dict(count=0),dict(archived=False),dict(archived='false'),
                         dict(date='2026-12-31'),dict(urls=[self.link]*2,count=2)]:
            raw=dict(date=self.a.as_of,archived=True,count=1,urls=[self.link])
            raw.update(patching)
            with self.assertRaises(ValueError): b._pulse_day(raw,date(2026,12,30))

    def test_public_id_and_withheld_entries(self):
        gov='https://example.gov.cn/a?channelCode=D123456&infoId=1234567'
        hidden='https://public.invalid/notice?id=1&viewcode=never_display'
        self.day(urls=[hidden,gov,dict(site='other.invalid',withheld=True)])
        info=b._pulse_refresh(self.a)
        stats=info['汇总']
        self.assertEqual((stats['日报源条数'],stats['日报地址'],stats['动态待核数']),(3,1,2))
        data=b.read(Path(info['目录'])/'增量.json')
        self.assertEqual(data['公告队列'][0]['链接'],gov)
        self.assertEqual([r['序号'] for r in data['日报'][self.a.as_of]['动态待核']],[1,3])
        for p in Path(info['目录']).iterdir():
            self.assertNotIn(b'never_display',p.read_bytes())

    def test_withheld_day_is_not_zero(self):
        self.day(urls=[dict(site='domain.invalid',withheld=True)])
        stats=b._pulse_refresh(self.a)['汇总']
        self.assertEqual(stats['动态待核数'],1)
        self.assertEqual(stats['已归档零条'],[])

    def test_privacy(self):
        for item in ('?token=masked','#frag','%3Fprivate','%40123','%0a','/user%40test.invalid'):
            self.day(urls=[self.link+item])
            with self.assertRaises(ValueError): b._pulse_refresh(self.a)
        for text in ('电话 139 0000 0000','甲13800000000','a@sample.invalid','%31%33%39%30%30%30%30%30%30%30%30'):
            with self.assertRaises(ValueError): b._pulse_private([dict(标题=text)])
        self.assertFalse(self.a.store.exists())

    def test_date_and_mode(self):
        self.day(31)
        info=b._pulse_refresh(self.a)
        self.day()
        with self.assertRaises(ValueError): b._pulse_refresh(self.a)
        self.day(31,demo=False)
        with self.assertRaises(ValueError): b._pulse_refresh(self.a)
        self.assertEqual(b._pulse_head(self.a.store),info['快照'])

    def test_content_corruption_and_input_race(self):
        self.day()
        first=b._pulse_refresh(self.a)
        self.day(31,archived=False)
        second=b._pulse_refresh(self.a)
        (Path(first['目录'])/'日报覆盖.csv').write_bytes(b'changed')
        with self.assertRaises(ValueError): b._pulse_refresh(self.a)
        self.assertEqual(b._pulse_head(self.a.store),second['快照'])

    def test_interrupt_first_commit_and_reread(self):
        self.day()
        with patch.object(os,'replace',side_effect=OSError('offline')):
            with self.assertRaises(OSError): b._pulse_refresh(self.a)
        self.assertFalse(b._pulse_head(self.a.store))
        self.assertEqual(b._pulse_refresh(self.a)['状态'],'初始基线')
        self.day(31)
        old=b._pulse_head(self.a.store)
        def changed(*args):
            self.day(31,archived=False)
            return 'demo'
        with patch.dict(b._pulse_output.__globals__,{'_pulse_html':changed}):
            with self.assertRaises(ValueError): b._pulse_refresh(self.a)
        self.assertEqual(old,b._pulse_head(self.a.store))

    def test_overlap_and_lock(self):
        self.day()
        self.a.store.mkdir()
        with b._pulse_lock(self.a.store):
            with self.assertRaises(ValueError): b._pulse_refresh(self.a)
        self.a.store=self.source
        with self.assertRaises(ValueError): b._pulse_refresh(self.a)

    def test_diff_and_return(self):
        day=date(2026,12,30)
        row=dict(线索号='x',类别='全景',优先级='P1',评分=75,截止日='2027-01-01',金额元='11',状态='在办',
                 跟进日='2026-12-30',项目名称='无实际项目')
        prev=dict(当前={'x':row},基准日='2026-12-29')
        for k,v,t in [('截止日','2026-12-31','窗口变化'),('金额元','22','金额变化'),('状态','待核','阶段或状态变化'),
                      ('评分',55,'评级变化'),('证据指纹','X','证据变化'),('跟进日','2026-12-31',None)]:
            delta,_,due=b._pulse_diff({'x':{**row,k:v}},prev,day)
            self.assertEqual(delta[0]['变化'] if delta else None,t)
            self.assertTrue(due[0]['七天内截止'])
        delta,lost,due=b._pulse_diff({},prev,day)
        self.assertEqual(delta[0]['变化'],'本期未见')
        self.assertFalse(due)
        prev.update(当前={},未见=lost)
        delta,lost,_=b._pulse_diff({'x':row},prev,day)
        self.assertEqual(delta[0]['变化'],'再次出现')
        self.assertFalse(lost)

    def test_scene_time_boundary_and_retention(self):
        self.a.scenes=[b._scenes_demo(self.source/'sample')]
        self.a.as_of='2026-12-27'
        self.assertEqual(b._pulse_refresh(self.a)['汇总']['场景需求'],0)
        self.a.as_of='2026-12-28'
        self.assertEqual(b._pulse_refresh(self.a)['汇总']['场景需求'],1)
        self.a.scenes=[]
        self.day()
        with self.assertRaises(ValueError): b._pulse_refresh(self.a)

    def test_index_and_missing_scope(self):
        _,_,idx=b._market_demo(self.source/'demo')
        self.a.index=self.source/'index.json'
        self.a.root=[self.source/'demo']
        b.write(self.a.index,idx)
        first=b._pulse_refresh(self.a)
        self.a.index=None
        with self.assertRaises(ValueError): b._pulse_refresh(self.a)
        self.assertEqual(b._pulse_head(self.a.store),first['快照'])
        self.a.store=self.root/'new'
        b._pulse_refresh(self.a)
        self.a.batch=sorted(self.a.root[0].iterdir())[:1]
        self.a.root=[]
        with self.assertRaises(ValueError): b._pulse_refresh(self.a)

    def test_full_demo(self):
        info=b._pulse_demo(self.root/'demo')
        self.assertTrue(info['虚构示例'])
        self.assertEqual(info['重复运行'],'复用')
        self.assertEqual(info['本次变动'],8)
        stats=info['汇总']
        self.assertEqual((stats['全景线索'],stats['跟进提醒'],stats['七天内截止']),(22,3,2))
        gov=Path(info['目录'])
        self.assertTrue((gov/'全国商机全景工作台.html').is_file())
        data=b.read(gov/'增量.json')
        data['特殊文本']='</script><img>'
        self.assertNotIn('</script><img>',b._pulse_html(data))
        self.assertEqual(len([r for r in data['当前'].values() if r.get('业务编号') and r['优先级']=='P0']),2)
