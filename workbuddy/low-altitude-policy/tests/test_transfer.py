"""Regional learning tests on temporary, isolated fixtures. No online access."""
from datetime import date
from pathlib import Path
from types import SimpleNamespace
import json
import tempfile
import unittest

import test_automation as client
b=client.batch


class TransferTests(unittest.TestCase):
    def setUp(self):
        root=tempfile.TemporaryDirectory()
        self.addCleanup(root.cleanup)
        self.root=Path(root.name)
        self.day=date(2026,12,31)
        self.state=dict(导航头='',导航={},索引头={},线索=[],现状={},异常明细={})
        self.area='江苏省/南京市'
        self.group='Q-E06'
        self.nav=dict(地区=self.area,路线=[dict(检索组=self.group,上级站群导航=[],
            本级入口=[dict(类别=kind,状态='候选',优先级='P1',排序分=6,入口=f'https://home.example.gov.cn/{n}')
                  for n,kind in enumerate(['交通','门户','财政'])])])
        self.old=json.dumps(self.nav)
        self.a='浙江省/绍兴市'
        self.b='浙江省/湖州市'

    def donor(self,area,host,kind='财政',group=None,days=('2026-12-29','2026-12-30'),sig='列表可读',mark=None):
        u=f'https://{host}.example.gov.cn/'
        self.state['导航'][area,'通用',u]=dict(状态='启用',来源类别=kind,复核日期='2026-12-20')
        return [b._learn_row(area,group or self.group,u,d,sig,b._fp([mark or host,d])) for d in days]

    def runrows(self,rows):
        rows,_=b._learn_merge(rows,self.day)
        return b._transfer_ready(self.nav,self.state,rows,self.day)

    def test_demo_selftest_and_isolation(self):
        self.assertEqual(b._transfer_run(SimpleNamespace(action='selftest'))['状态'],'通过')
        a=SimpleNamespace(action='demo',out=self.root/'A')
        info=b._transfer_run(a)
        self.assertTrue(info['虚构示例'])
        self.assertEqual(info['同级来源地区数'],2)
        self.assertEqual(info['新增入口'],0)
        self.assertFalse(info['允许据此结案'])
        with self.assertRaises(FileExistsError):b._transfer_run(a)
        self.assertFalse((a.out/'反馈.csv').exists())

    def test_equivalent_local_routes_only(self):
        rows=self.donor(self.a,'a')+self.donor(self.b,'b')
        result=self.runrows(rows+rows)
        local=result['路线'][0]['本级入口']
        self.assertEqual(local[0]['类别'],'财政')
        self.assertEqual(local[0]['跨区加分'],2)
        self.assertEqual(local[0]['排序分'],6)
        self.assertTrue(local[1]['探索位'])
        self.assertEqual(result['跨区经验']['加分入口数'],1)
        self.assertEqual(result['跨区经验']['同级来源地区数'],2)
        self.assertEqual(self.old,json.dumps(self.nav))
        self.assertCountEqual([v['入口'] for v in local],[v['入口'] for v in self.nav['路线'][0]['本级入口']])
        self.assertNotIn('a.example.gov.cn',json.dumps(result))
        self.assertNotIn('b.example.gov.cn',json.dumps(result))
        self.assertEqual(self.runrows(rows[::-1]),result)

    def test_stop_or_unverified_donor(self):
        rows=self.donor(self.a,'a')+self.donor(self.b,'b')
        feeder=self.state['导航'][self.b,'通用',rows[-1]['入口网址']]
        for flag in ('候选','停用','启用'):
            feeder.update(状态=flag,复核日期='2026-01-01')
            self.assertEqual(self.runrows(rows)['跨区经验']['可借鉴组数'],0)
        feeder['复核日期']='2026-12-30'
        self.state['导航']['浙江省','通用',rows[-1]['入口网址']]=dict(状态='停用')
        self.assertEqual(self.runrows(rows)['跨区经验']['可借鉴组数'],0)

    def test_one_vote_per_area_and_exclude_cross_level(self):
        rows=self.donor(self.a,'a')+self.donor(self.a,'other')
        rows+=self.donor(self.b,'b',group='Q-B02')+self.donor(self.area,'c')
        rows+=self.donor('浙江省/绍兴市/上虞区','d')+self.donor('北京市/朝阳区','e')
        result=self.runrows(rows)
        self.assertEqual(result['跨区经验']['同级来源地区数'],1)
        self.assertEqual(result['跨区经验']['加分入口数'],0)
        self.assertEqual(result['路线'][0]['本级入口'],self.nav['路线'][0]['本级入口'])

    def test_reject_stale_shared_pages_and_proxy(self):
        first=self.donor(self.a,'a')
        for rows in [self.donor(self.b,'a'),self.donor(self.b,'b',mark='a'),
                     self.donor(self.b,'b',days=['2026-12-01','2026-12-03','2026-12-04']),
                     self.donor(self.b,'b',days=['2026-12-30']*4)]:
            self.assertEqual(self.runrows(first+rows)['跨区经验']['可借鉴组数'],0)
        normal=first+self.donor(self.b,'b')
        for reason in ('受阻','跳转','动态壳','失链','暂缓','服务异常','待核','单篇'):
            rows=normal+self.donor(self.b,'b',days=['2026-12-30'],sig=reason)
            self.assertEqual(self.runrows(rows)['跨区经验']['可借鉴组数'],0)

    def test_preserve_local_observations_and_order(self):
        rows=self.donor(self.a,'a')+self.donor(self.b,'b')
        for flags in (dict(探索位=True),dict(状态='启用'),dict(状态='到期复核'),dict(近期同组失败=1),
                      dict(近90天观测日=1),dict(最早复查日='2027-01-01'),dict(最近信号='失链')):
            current=self.nav['路线'][0]['本级入口'][-1]
            original=current.copy()
            current.update(flags)
            self.assertEqual(self.runrows(rows)['路线'][0]['本级入口'],self.nav['路线'][0]['本级入口'])
            current.clear();current.update(original)
        self.nav['路线'][0]['本级入口'][-1]['优先级']='P2'
        self.assertEqual(self.runrows(rows)['跨区经验']['次序变化数'],0)

    def test_local_cold_start_terms_without_remote_links(self):
        self.nav['路线'][0]['本级入口']=[]
        rows=self.donor(self.a,'a')+self.donor(self.b,'b')
        report=self.runrows(rows)
        suggestion=report['路线'][0]['跨区建议'][0]['属地检索词']
        self.assertIn('江苏省 南京市',suggestion)
        self.assertNotIn('浙江',suggestion)
        self.assertNotIn('https',suggestion)
        self.assertIn('采购',suggestion)
        self.assertEqual(report['跨区经验']['本地补查词数'],1)
        self.state['导航'][self.area,'通用','https://home.example.gov.cn/']=dict(状态='停用')
        self.assertEqual(self.runrows(rows)['跨区经验']['本地补查词数'],0)

    def test_file_adapter_uses_catalog_and_limited_sources(self):
        rows=[]
        for z in (self.a,self.b):
            entry=next(u for (region,g,u),v in b._catalog_nav().items()
                       if z==region and g=='通用' and v['来源类别']=='门户')
            rows+=[b._learn_row(z,self.group,entry,d,'边界候选',b._fp([z,d])) for d in ['2026-12-30','2026-12-31']]
        def save(rows,f):
            b._catalog_csv(f,b._learn_fields,[r.values() for r in rows])
        f=self.root/'private.csv'
        save(rows,f)
        a=SimpleNamespace(action='plan',code='320100',group=self.group,feedback=[f,f],out=self.root/'B',as_of='2026-12-31')
        report=b._transfer_run(a)
        self.assertEqual(report['同级来源地区数'],2)
        self.assertEqual(report['本地补查词数'],1)
        self.assertFalse(report['已参考团队总表'])
        for name in ('属地补查建议.csv','复用诊断.json','跨区复用路线.json'):
            text=(a.out/name).read_text(encoding='utf-8-sig')
            self.assertNotIn(rows[0]['入口网址'],text)
        hold=self.root/'hold.csv'
        target=self.nav['路线'][0]['本级入口'][1]['入口']
        save([b._learn_row(self.area,self.group,target,'2026-12-31','暂缓',b._fp('limited'))],hold)
        preview=b._transfer_apply(self.nav,self.state,[f,hold],'2026-12-31')
        self.assertNotIn(target,[s['入口'] for s in preview['路线'][0]['本级入口']])
        self.assertIn(target,preview['路线'][0]['限流暂缓入口'])
        self.state['导航'][self.a,'通用',rows[0]['入口网址']]=dict(状态='停用',来源类别='门户')
        self.assertEqual(b._transfer_apply(self.nav,self.state,[f],'2026-12-31')['跨区经验']['可借鉴组数'],0)
        for invalid in ('2100-01-01','2026-12-25','2026-02-30'):
            with self.assertRaises(ValueError):b._transfer_apply(self.nav,self.state,[f],invalid)
        other=self.root/'edited.csv'
        rows[0]['信号']='动态壳'
        save(rows,other)
        with self.assertRaises(ValueError):b._transfer_apply(self.nav,self.state,[other],'2026-12-31')

    def test_province_catalog_and_disjoint_levels(self):
        urls=dict(b._transfer_portals())
        rows=[b._learn_row(area,self.group,urls[area],d,'列表可读',b._fp([d,area]))
              for area in ('安徽省','浙江省','江苏省/南京市') if area in urls
              for d in ('2026-12-30','2026-12-31')]
        self.nav=b._guide_plan(self.state,'江苏省',[self.group])
        plan=self.runrows(rows)
        self.assertEqual(plan['跨区经验']['同级来源地区数'],2)
        self.assertEqual(plan['跨区经验']['加分入口数'],1)
        self.assertNotIn(urls['浙江省'],json.dumps(plan))
        with self.assertRaises(ValueError):b._transfer_ready(plan,self.state,rows,self.day)

    def test_cross_city_counties_and_city_exclusion(self):
        self.nav['地区']='浙江省/绍兴市/上虞区'
        rows=self.donor('浙江省/杭州市/上城区','a')+self.donor('江苏省/南京市/江宁区','b')
        rows+=self.donor('浙江省/杭州市','c')+self.donor('浙江省/绍兴市','e')
        result=self.runrows(rows)
        self.assertEqual(result['跨区经验']['同级来源地区数'],2)
        self.assertEqual(result['路线'][0]['本级入口'][0]['跨区加分'],3)
        self.assertEqual(result['跨区经验']['层级'],'县级')
