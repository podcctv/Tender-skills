"""Synthetic local award table and no-network capture replay."""
import hashlib
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from test_automation import batch as b


class LocalAwardTableTests(unittest.TestCase):
    url='https://www.ccgp.gov.cn/cggg/dfgg/zbgg/202501/t20250101_000.htm'
    title='绍兴市低空试验项目中标(成交)结果公告'
    single='<tr><td>1</td><td>报价：348000（元）</td><td>模拟公司</td></tr>'
    html=f"""<head><title>{title}</title><meta name="ArticleTitle" content="{title}"><meta name="PubDate" content="2025-01-01 10:00"></head>
<h2>{title}</h2><table><tr><td>公告时间</td><td>2025年01月01日10:00</td></tr>
<tr><td>采购项目名称</td><td>绍兴市低空试验项目</td></tr>
<tr><td>采购单位</td><td>绍兴市虚构局</td></tr>
<tr><td>总中标金额</td><td>￥34.800000万元（人民币）</td></tr>
<tr><td>联系方式</td><td>不输出的标记</td></tr></table>
<p>一、项目编号：XY-2025-001</p><p>二、项目名称：绍兴市低空试验项目</p>
<table><tr><th>序号</th><th>中标（成交）金额(元)</th><th>中标供应商名称</th></tr>
{single}</table>
<table><tr><th>供应商名称</th><th>专家1</th></tr><tr><td>无关公司</td><td>不输出的标记</td></tr></table>
<p>1.采购人信息</p><p>名称：绍兴市虚构局</p><p>地址：不输出的标记</p>
<h2><p>相关公告</p></h2>"""

    def setUp(self):
        d=tempfile.TemporaryDirectory()
        self.addCleanup(d.cleanup)
        self.root=Path(d.name).resolve()
        self.store=self.root/'K'
        self.count=0

    def parse(self,text=None,code='330600'):
        return b._govproc_read((text or self.html).encode(),self.url,code)

    def reject(self,items):
        for row in items:
            with self.subTest(item=items.index(row)),self.assertRaises(ValueError):
                self.parse(row)

    def observation(self,**fields):
        self.count+=1
        self.obs=self.root/('f'+str(self.count))/'observations.json'
        self.obs.parent.mkdir()
        data=self.html.encode()
        (self.obs.parent/'01.bin').write_bytes(data)
        item=dict(kind='政府采购',group='Q-E06',time='2025-01-01T10:30:00+08:00',status=200,
                  url=self.url,path='01.bin',size=len(data),sha256=hashlib.sha256(data).hexdigest())
        b.write(self.obs,dict(code='330600',year=2026,items=[{**item,**fields}]))
        return SimpleNamespace(action='review',input=self.obs,store=self.store)

    def test_held_single_result(self):
        row=self.parse()
        self.assertEqual((row['amount'],row['number'],row['date']),(348000,'XY-2025-001','2025-01-01'))
        self.assertTrue(row['unverified'] and row['related'])
        self.assertIsNone(row['supplier'])
        self.assertIsNone(row['end'])
        self.assertEqual(row['sha256'],hashlib.sha256(self.html.encode()).hexdigest())
        other=dict(row,id='prior',stage='采购',sha256='3'*64,unverified=False)
        group=b._govproc_group([row,other])
        self.assertEqual(len(group['项目']),2)
        self.assertTrue(all(len(p['events'])==1 for p in group['项目']))
        self.assertEqual([a[0] for a in group['待核']],[row['id']])

    def test_mismatch_identity(self):
        self.reject([self.html.replace('相关公告','第2条中标公告'),
                     self.html.replace('试验项目','试验项目修改'),
                     self.html.replace(self.title,self.title+'更正'),
                     self.html.replace('二、项目名称：绍兴市','二、项目名称：外市'),
                     self.html.replace('名称：绍兴市虚构局','名称：绍兴市演练局'),
                     self.html.replace('01日10:00','02日10:00'),
                     self.html.replace('01日10:00','01日10:05'),
                     self.html.replace('2025-01-01','2025-01-02').replace('01日10:00','02日10:00'),
                     self.html.replace('<h2>','<h2 style="display: none">'),
                     self.html.replace('相关公告','相关公告2'),
                     self.html.replace('XY-2025-001',''),
                     self.html+'<p>一、项目编号：XY-2025-002</p>',
                     self.html.replace('虚构局','上虞区虚构局'),
                     self.html.replace('低空试验','低空联系方式试验'),
                     self.html.replace('低空试验','低空12345678901试验'),
                     '<html><body>登录后访问</body></html>'])
        for region in ['330604','330500','330000']:
            with self.assertRaises(ValueError):self.parse(code=region)

    def test_no_fallback_on_ambiguous_table(self):
        self.reject([self.html.replace(self.single,self.single*2),
                     self.html.replace(self.single,''),
                     self.html.replace('348000（元）','8%'),
                     self.html.replace('348000（元）','348000'),
                     self.html.replace('348000（元）','34.8（万元）'),
                     self.html.replace('348000','348001'),
                     self.html.replace('34.800000','34.800001'),
                     self.html.replace('模拟公司',''),
                     self.html.replace('报价：','下浮率：'),
                     self.html.replace('报价：348000（元）','报价：348000.001（元）'),
                     self.html+'<p>标项二：演练</p>',
                     self.html+'<p>采购包号：10</p>',
                     self.html+'<p>成交金额：348999元</p>',
                     self.html+'<p>2025年01月02日10:00来源：演练</p>',
                     self.html+'<table><tr><th>序号</th><th>成交金额</th></tr></table>',
                     self.html+'<table><tr><td><table></table></td></tr></table>',
                     self.html.replace('<td>1</td>','<td rowspan="2">1</td>'),
                     self.html.replace('</table>',''),
                     self.html.replace('中标供应商名称','中标报价'),
                     self.html.replace('中标（成交）金额(元)','中标（成交）金额(万元)')])

    def test_collect_review_and_radar(self):
        a=self.observation()
        receipt=b._collect_run(a)
        self.assertEqual(b._collect_run(a)['状态'],'复用')
        result=receipt['汇总']
        self.assertEqual((result['政府采购本期解析数'],result['政府采购未解析数'],result['政府采购本期表格待核数']),(1,0,1))
        self.assertFalse(result['允许自动归档'] or receipt['总表已更改'])
        dest=Path(receipt['目录'])
        data=b.read(dest/'政府采购.json')
        self.assertTrue(data['预警输入'][0]['hold'])
        self.assertEqual(data['项目'][0]['status'],'待核')
        radar=b._collect_radar(SimpleNamespace(store=self.store,out=self.root/'radar',as_of='2025-01-03'))
        self.assertEqual(radar['级别统计'],{'待核':1})
        for target in [self.store,self.root/'radar']:
            for file in target.rglob('*'):
                if not file.is_file():continue
                text=file.read_bytes()
                for forbidden in ('模拟公司','无关公司','不输出的标记','虚构局地址'):
                    self.assertNotIn(forbidden.encode(),text)

    def test_legacy_review_recomputed_once(self):
        a=self.observation()
        # Reproduce the old source key without modifying any existing manifest.
        with patch.dict(b._collect_refresh.__globals__,{'_govproc_award_url':lambda _:False,
                                                         '_govproc_read':lambda *args:(_ for _ in ()).throw(ValueError())}):
            first=b._collect_run(a)
        self.assertEqual(first['汇总']['政府采购未解析数'],1)
        old=Path(first['目录'])/'manifest.json'
        raw=old.read_bytes()
        second=b._collect_run(a)
        self.assertEqual(second['状态'],'新增快照')
        self.assertEqual(second['汇总']['政府采购本期解析数'],1)
        self.assertEqual(old.read_bytes(),raw)
        third=b._collect_run(a)
        self.assertEqual((third['状态'],third['快照数']),('复用',2))
        self.assertEqual(third['快照'],b._collect_run(SimpleNamespace(action='verify',store=self.store))['快照'])

    def test_failed_transfer_not_parsed(self):
        a=self.observation(status=403)
        result=b._collect_run(a)['汇总']
        self.assertEqual((result['政府采购未解析数'],result['政府采购本期解析数']),(1,0))
        for kwargs in (dict(sha256='0'*64),dict(path='../01.bin'),dict(size=1),dict(final_url=self.url+'a')):
            with self.subTest(kwargs=kwargs),self.assertRaises(ValueError):b._collect_run(self.observation(**kwargs))
