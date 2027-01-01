"""Synthetic HTML and CSV output checks. Test credentials and external resources are not needed."""
import base64
import csv
import hashlib
import re
import tempfile
import unittest
from pathlib import Path
from test_automation import batch as b


class CollectViewTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        tmp=tempfile.TemporaryDirectory()
        cls.addClassCleanup(tmp.cleanup)
        cls.root=Path(tmp.name)
        result=b._collect_demo(cls.root/'demo')
        cls.dest=Path(result['目录'])
        cls.summary=result['汇总']
        cls.track=b.read(cls.dest/'采购增量.json')

    @staticmethod
    def csv(folder,name):
        with (folder/name).open(encoding='utf-8-sig',newline='') as f:return list(csv.DictReader(f))

    def render(self,summary,track):
        directory=tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        root=Path(directory.name)
        b._collectview_report(root,summary,track)
        return root,(root/'采集复盘.html').read_text(encoding='utf-8')

    def test_offline_reproducible_and_marked(self):
        folder,doc=self.render(self.summary,self.track)
        for name in ['采集复盘.html','采购项目.csv','复核建议.csv']:
            self.assertEqual((folder/name).read_bytes(),(self.dest/name).read_bytes())
        for text in ['虚构演练','列表未见','当前列表','入口学习','待补结果','下浮率 8%','配对状态']:
            self.assertIn(text,doc)
        self.assertEqual(doc.count('<article '),3)
        self.assertNotIn('https://',doc)
        self.assertNotIn(str(self.root),doc)
        self.assertNotIn('fetch(',doc)
        self.assertIn("default-src 'none'",doc)
        for tag in ('style','script'):
            raw,=re.findall('<'+tag+'>(.*?)</'+tag+'>',doc,re.S)
            digest=base64.b64encode(hashlib.sha256(raw.encode()).digest()).decode()
            self.assertIn(tag+"-src 'sha256-"+digest+"'",doc)

    def test_csv_differentiates_price_and_rate(self):
        rows=self.csv(self.dest,'采购项目.csv')
        self.assertEqual(len(rows),3)
        self.assertTrue(all(r['资料属性']=='虚构演练' and not r['公示链接'] for r in rows))
        rate,=[r for r in rows if r['下浮率']]
        self.assertEqual((rate['下浮率'],rate['历史成交元']),('8%',''))
        self.assertEqual([r['历史成交元'] for r in rows if r['历史成交元']],['111200'])
        tasks=self.csv(self.dest,'复核建议.csv')
        self.assertEqual(len(tasks),3)
        self.assertEqual(tasks[0]['动作'],'补查结果')
        self.assertTrue(all(row['状态']=='新增' for row in tasks))

    def test_no_procurement_observation(self):
        summary=dict(self.summary,采购已计算=False,低空公告=0,已解析公告=0,新增建议=0,本轮配对=None)
        root,doc=self.render(summary,self.track)
        self.assertIn('本轮没有重新计算采购配对',doc)
        self.assertNotIn('data-status="本轮已配对"',doc)
        self.assertTrue(all(r['配对状态']=='沿用上期' for r in self.csv(root,'采购项目.csv')))
        self.assertTrue(all(r['状态']=='沿用上期' for r in self.csv(root,'复核建议.csv')))

    def test_projection_and_escaping(self):
        for s in ['=1+1','  ＋A','-321','@x','\ufeff\t＝X','\u200c=abc']:
            self.assertEqual(b._collectview_cell(s),"'"+s)
        self.assertEqual(b._collectview_cell('普通事项'),'普通事项')
        self.assertEqual(b._collectview_cell(None),'')
        url='https://www.sxcfjt.net/notice/detail.html?id=999999'
        self.assertEqual(b._collectview_link(dict(url=url),False),url)
        for s in [url+'#token',url+'&a=1',url.replace('.net/','.net.example.invalid/'),'javascript:void(0)']:
            self.assertFalse(b._collectview_link(dict(url=s),False))
        items=[dict(v,检索提示='</script><svg>') for v in self.track['复核建议']]
        _,doc=self.render(self.summary,dict(self.track,复核建议=items))
        self.assertNotIn('<svg>',doc)
        self.assertIn('&lt;/script&gt;&lt;svg&gt;',doc)
        with self.assertRaises(ValueError):
            self.render(self.summary,dict(self.track,复核建议=[dict(items[0],检索提示='联系人：测试')]))

    def test_empty(self):
        summary=dict(self.summary,采购已计算=False,本轮配对=None,历史项目=0,新增建议=0,
                     列表核对=dict(self.summary['列表核对'],有可读列表=False,未在当前列表出现=[]))
        folder,doc=self.render(summary,b._tracking_plan([]))
        self.assertIn('本轮没有可供核对的列表',doc)
        self.assertFalse(self.csv(folder,'采购项目.csv'))
        self.assertFalse(self.csv(folder,'复核建议.csv'))
