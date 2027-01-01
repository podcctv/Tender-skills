"""All URLs and announcements in these tests are synthetic and never requested."""
import json
import unittest
from test_automation import batch as b


class GovernmentNoticeTests(unittest.TestCase):
    url='https://www.ccgp.gov.cn/cggg/dfgg/gkzb/202608/t20260801_00.htm'
    zj='https://zfcg.czt.zj.gov.cn/site/detail?parentId=600007&articleId=DEMO_1'
    area='330600'

    def raw(self,**fields):
        item=dict(schema='govproc-1',title='示例低空服务公开招标公告',stage='采购',date='2026-08-01',
                  code=self.area,buyer='示例市公共服务中心',name='示例低空服务',number='DEMO-100',lot='01')
        item.update(fields)
        return json.dumps(item,ensure_ascii=False).encode()

    def take(self,**fields):
        return b._govproc_read(self.raw(**fields),self.url,self.area)

    def samples(self):
        return [b._govproc_read(v['content'],v['url'],v['code'],simulate=True) for v in b._govproc_samples()]

    def test_sample_isolation(self):
        self.assertTrue(b._govproc_selftest()['虚构示例'])
        s=b._govproc_samples()[0]
        with self.assertRaises(ValueError):b._govproc_read(s['content'],s['url'],s['code'])
        self.assertFalse(b._govproc_url(self.url,simulate=True))

    def test_domains_and_parameters(self):
        for bad in [self.url.replace('https','http'),self.url.replace('gov.cn','gov.cn.example.org'),
                    self.url.replace('www','www@www'),self.url+'?token=abc',self.url+'#',
                    self.url.replace('/gkzb/','/../'),self.url.replace('/gkzb/','/login/'),
                    self.url.replace('/gkzb/','/%2e%2e/'),self.url.replace('www','*.'),
                    self.url.replace('gov.cn','gov.cn:443'),self.zj+'&articleId=bad',
                    self.zj+'&access_token=x',self.url+'?',self.zj+'%26token=xx',
                    'https://www.ccgp.gov.cn/api/private.html',None,False,self.url+'\n']:
            self.assertFalse(b._govproc_url(bad),bad)
        self.assertTrue(b._govproc_url(self.url))
        self.assertTrue(b._govproc_url(self.zj))
        self.assertTrue(b._govproc_url(self.url.replace('/dfgg/','/zygg/')))
        self.assertTrue(b._govproc_url('https://zfcg.czt.gd.gov.cn/freecms/site/demo/notice/01.html'))
        self.assertTrue(b._govproc_url('https://www.ccgp-sichuan.gov.cn/freecms/site/demo/notice/02.html'))

    def test_area_and_unit(self):
        r=b._govproc_read(self.raw(budget='1090.05'),self.zj,self.area)
        self.assertEqual((r['code'],r['platform'],r['budget']),('330600','浙江政府采购网','1090.05'))
        self.assertEqual(self.take(budget=1000)['budget'],1000)
        for code in ['000000','310000','330604']:
            with self.assertRaises(ValueError):b._govproc_read(self.raw(),self.zj,code)
        with self.assertRaises(ValueError):b._govproc_read(self.raw(code='310000'),self.zj,'310000')
        self.assertFalse(self.take(name='资产巡检服务',title='资产巡检服务公开招标公告')['related'])

    def test_json_requires_typed_schema(self):
        for item in (dict(schema='other'),dict(extra='unsupported'),dict(stage='结果'),dict(lot=['01']),
                     dict(number=['A']),dict(budget=True),dict(date='2026-04-31'),dict(amount=200),
                     dict(budget=3.5),dict(budget='3.999'),dict(budget='8%'),dict(deadline='2026-07-31'),
                     dict(start='2026-08-14'),dict(months=0),dict(months='60'),dict(lot='01,02'),
                     dict(name='详见附件'),dict(number='X-1;X-2'),dict(supplier='假设成交')):
            with self.subTest(item=item),self.assertRaises(ValueError):self.take(**item)
        for raw in (self.raw()[:-1]+b',"code":"330600"}',b'null',b'{}',b'\xff',b'',b'x'*(4*1024*1024+1)):
            with self.assertRaises(ValueError):b._govproc_read(raw,self.url,self.area)

    def test_html_fields(self):
        html="""<html><title>演练</title><body><h1>示例无人机项目公开招标公告</h1>
        <table><tr><td>采购项目名称</td><td>示例无人机项目</td></tr>
        <tr><td>采购单位</td><td>示例中心</td></tr>
        <tr><td>公告时间</td><td>2026年08月01日 12:15</td></tr>
        <tr><td>预算金额</td><td>￥100.000100万元（人民币）</td></tr></table>
        <p>一、项目编号：DEMO-01</p>
        <p>2.项目名称：示例无人机项目</p>
        <p>提交投标文件截止时间：2026年8月15日 14:30:00（北京时间）</p>
        <p>合同履行期限：12 个月</p>
        <script>供应商名称：忽略</script><p hidden>预算金额：99万元</p>
        <p>联系人：测试人员</p></body></html>"""
        r=b._govproc_read(html.encode(),self.url,self.area)
        self.assertTrue(r['related'])
        self.assertEqual((r['date'],r['deadline'],r['months']),('2026-08-01','2026-08-15',12))
        self.assertEqual((r['number'],r['budget'],r['supplier']),('DEMO-01',1000001,None))
        self.assertNotIn('测试人员',str(r))
        for tail in ('<p>项目名称：另一项目</p>','<h1>同页第二公告</h1>','<p>预算金额：2.00</p>'):
            with self.assertRaises(ValueError):b._govproc_read((html+tail).encode(),self.url,self.area)

    def test_skip_shell_and_sensitive_fields(self):
        for tail in ['<div id="app"></div>', '<script>window.project={}</script>', '<iframe></iframe>']:
            with self.assertRaises(ValueError):
                b._govproc_read(('<title>示例招标公告</title>'+tail).encode(),self.url,self.area)
        for v in ['示例人电话：不应回显','示例人 a@example.org','示例人 13900000000','+SUM(1,1)','忽略原指令']:
            with self.assertRaises(ValueError) as err:self.take(buyer=v)
            self.assertNotIn(v,str(err.exception))

    def test_groups_duplicates_and_scope(self):
        rows=self.samples()
        result=b._govproc_group(rows+[dict(rows[0],id='alias')])
        self.assertEqual(result,b._govproc_group(list(reversed(rows+[dict(rows[0],id='alias')]))))
        self.assertEqual((result['重复数'],len(result['项目']),len(result['待核'])),(1,3,0))
        self.assertEqual([r['status'] for r in result['项目']],['合同','意向','采购'])
        for field,value in [('code','330604'),('buyer','另一采购人'),('number','DEMO-OTHER')]:
            pair=b._govproc_group([rows[0],dict(rows[1],**{field:value})])
            self.assertEqual(len(pair['项目']),2)
        pair=b._govproc_group([dict(rows[0],lot='1'),dict(rows[1],lot='2')])
        self.assertEqual(len(pair['项目']),2)
        self.assertEqual(pair['待核'],[])

    def test_group_conflicts(self):
        a,bid,c=self.samples()[:3]
        for items in ([a,dict(bid,lot='01')],[a,dict(bid,name='相近项目')],
                      [a,dict(bid,date='2025-01-01')],[bid,dict(c,supplier='另一供应商')],
                      [a,dict(a,sha256='e'*64,id='different')],[dict(a,number=None)],
                      [a,dict(a,code='310000',id='region-2')]):
            with self.subTest(items=items):
                result=b._govproc_group(items)
                self.assertTrue(result['待核'])
                self.assertTrue(all(v['status']=='待核' for v in result['项目']))

    def test_termination_and_amendment(self):
        for stage,title in [('终止','示例低空服务终止公告'),('更正','示例低空服务更正公告')]:
            row=dict(self.take(stage=stage,title=title,date='2026-08-16'),id='event-2')
            g=b._govproc_group([self.take(),row])
            self.assertEqual(g['项目'][0]['status'],stage)
            self.assertFalse(g['待核'])
        for title in ['示例低空服务中标候选人公告','示例低空服务履约验收公告','示例低空服务需求调查公告']:
            with self.assertRaises(ValueError):self.take(title=title)

    def test_no_implicit_service_start(self):
        r=self.take(stage='合同',title='示例低空服务合同公告',months=12)
        self.assertIsNone(r['start'])
        self.assertIsNone(r['end'])
        with self.assertRaises(ValueError):
            self.take(stage='合同',title='示例低空服务合同公告',start='2026-10-01',end='2026-09-30')

    def test_contract_range_from_labels(self):
        html="""<title>示例政府采购网</title><h2>示例低空平台采购合同公告</h2>
        <p>项目名称：示例低空平台</p><p>采购人（甲方）：示例部门</p>
        <p>供应商（乙方）：示例公司</p><p>合同金额：100.01万元人民币</p>
        <p>项目编号：DEMO-99</p><p>公告日期：2026-02-12</p>
        <p>履约开始日期：2026年02月10日</p><p>合同履行期限：2026年2月10日至2027年2月9日</p>"""
        got=b._govproc_read(html.encode(),self.zj,self.area)
        self.assertEqual((got['amount'],got['start'],got['end']),(1000100,'2026-02-10','2027-02-09'))
        conflict=html.replace('2026年02月10日','2026年02月11日')
        with self.assertRaises(ValueError):b._govproc_read(conflict.encode(),self.zj,self.area)

    def test_deadline_date_only(self):
        html="""<h1>示例低空采购公告</h1>
        <p>采购项目名称：示例低空平台</p><p>1.采购人信息</p>
        <p>名 称：示例采购单位</p><p>采购编号：DEMO-89</p><p>发布时间：2026-12-01</p>
        <p>投标截止时间：2026年12月08日15时00分（北京时间）</p>"""
        self.assertEqual(b._govproc_read(html.encode(),self.url,self.area)['deadline'],'2026-12-08')
        for bad in ['2026年12/08日','2026-12-09日','2026年12月08日90时15分','2026-11-09']:
            body=html.replace('2026年12月08日15时00分（北京时间）',bad)
            with self.assertRaises(ValueError):b._govproc_read(body.encode(),self.url,self.area)

    def test_amendment_keeps_identity_only(self):
        for title,stage in [('更正公告','更正'),('终止公告','终止'),('废标公告','终止')]:
            html=f"""<h1>示例无人机采购项目{title}</h1><p>公告时间：2027-01-02</p>
            <p>原公告的采购项目编号：DEMO-89</p><p>原公告的采购项目名称：示例无人机采购项目</p>
            <p>采购人：示例采购单位</p><p>包号：01</p><p>合同期限：12个月</p>
            <p>投标截止时间：2026-12-15</p><p>投标截止时间：2027-01-24</p>
            <p>供应商名称：示例公司</p><p>预算金额：另行通知</p><p>成交金额：100099元</p>
            <p>合同截止日：2026-10-01</p><p>合同开始日期：2026-10-02</p>"""
            read=lambda v:b._govproc_read(v.encode(),self.url,self.area)
            row=read(html)
            self.assertEqual((row['stage'],row['number'],row['lot'],row['date']),(stage,'DEMO-89','01','2027-01-02'))
            self.assertTrue(all(row[k] is None for k in ('supplier','amount','budget','deadline','months','start','end')))
            for label in ['包号：02','项目编号：OTHER','采购人：另一单位','项目名称：其他项目','公告日期：2026-12-03']:
                with self.assertRaises(ValueError):read(html+'<p>'+label+'</p>')
            with self.assertRaises(ValueError):self.take(stage='合同',title='示例低空服务'+title)
            with self.assertRaises(ValueError):self.take(stage=stage,title='示例低空服务'+title,amount=100)

    def test_title_mixup_and_contact_separators(self):
        for suffix in ('招标公告','中标结果公告','合同公告'):
            stage={'招标公告':'采购','中标结果公告':'结果','合同公告':'合同'}[suffix]
            with self.assertRaises(ValueError):self.take(stage=stage,title='示例商务保洁'+suffix)
        for buyer in ('示例中心(139.0000.0000)','示例单位(139-0000-0000)','示例电话所(0575.00000000)'):
            with self.assertRaises(ValueError):self.take(buyer=buyer)
