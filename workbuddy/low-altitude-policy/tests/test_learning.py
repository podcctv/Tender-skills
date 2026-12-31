"""Navigation learning uses local observations, not new authority or task claims."""
import argparse
import csv
from datetime import timedelta
from pathlib import Path
import tempfile
import unittest
import test_automation as auto
b=auto.batch


class LearningTests(unittest.TestCase):
    def setUp(self):
        tmp=tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root=Path(tmp.name)
        self.now=b._board_time()
        self.today=self.now.date()
        self.area='浙江省/绍兴市'
        self.key='X2'
        self.url='https://jtj.sx.gov.cn/col/col1229265925/dkjjzcwj/index.html'
        self.state=dict(导航头='',导航={},索引头={},线索=[],现状={},异常明细={})

    def run_cmd(self,action,*args,out='result'):
        parser=argparse.ArgumentParser()
        b._learn_parser(parser.add_subparsers(dest='cmd'))
        return b._learn_run(parser.parse_args(['learn', action,*map(str,args),'--out',str(self.root/out)]))

    def row(self,days=0,signal='列表可读',url=None,sha=None,group=None,area=None):
        return b._learn_row(area or self.area,group or self.key,url or self.url,
                            (self.today-timedelta(days=days)).isoformat(),signal,
                            sha or b._fp([days,signal]))

    def index(self,*rows):
        data,_=b._learn_merge(rows,self.today)
        return b._learn_index(data,self.today)[self.area,self.key,self.url]

    def feedback(self,*rows,name='feedback.csv'):
        p=self.root/name
        b._catalog_csv(p,b._learn_fields,[list(row.values()) for row in rows])
        return p

    def report(self,review=False,**values):
        pg=dict(入口=self.url,网址=self.url,类型='列表',摘要值='1'*64,记录数=2,记录=[{},{}],
                已换落地页=False,跳转线索=False,存在基址标签=False,正文初始隐藏=False,需现场核记录=0)
        pg.update(values)
        r=dict(页面数=1,页面=[pg],虚构示例=False,边界候选='未证明',允许自动结案=False,末页确认=False,补查队列=[])
        if review:
            r.update(栏目=self.url,边界候选='页数边界')
            pg.update(读取时间=self.now.isoformat())
        return r

    def observe(self,filename,*args,out='result'):
        return self.run_cmd('observe','--code','330600','--group',self.key,'--report',filename,*args,out=out)

    def test_demo_isolated_and_deterministic(self):
        info=self.run_cmd('demo')
        self.assertEqual((info['输入反馈'],info['去重后'],info['停用排除']),(13,12,1))
        route=b.read(self.root/'result/下一轮路线.json')['路线'][0]
        self.assertEqual([v['入口'].split('//')[1][0] for v in route['本级入口']],['b','d','c','a'])
        self.assertTrue(route['本级入口'][1]['探索位'])
        self.assertEqual(info,self.run_cmd('demo',out='copy'))
        self.assertFalse((self.root/'result/候选增补.csv').exists())
        with self.assertRaises(ValueError):
            self.run_cmd('merge','--feedback',self.root/'result/反馈.csv',out='no')
        self.assertFalse((self.root/'no').exists())
        with self.assertRaises(FileExistsError):self.run_cmd('demo')

    def test_scan_time_and_review_timestamp(self):
        p=self.root/'scan.json';q=self.root/'review.json'
        b.write(p,self.report())
        b.write(q,self.report(True))
        with self.assertRaises(ValueError):self.observe(p)
        with self.assertRaises(ValueError):self.observe(q,'--day','2000-01-01')
        self.observe(p,'--day',self.today.isoformat(),out='scan')
        self.observe(q)
        data=list(b._learn_files([self.root/'scan/反馈.csv',self.root/'result/反馈.csv']))
        self.assertEqual([r['信号'] for r in data],['列表可读','边界候选'])
        self.assertEqual(self.index(*data)['计分日'],1)

    def test_no_boost_for_redirects_unverified_or_script_shells(self):
        for changes,expect in ((dict(类型='单篇'),'单篇'),(dict(类型='动态壳'),'动态壳'),
                               (dict(网址='https://other.example.gov.cn/'),'跳转'),
                               (dict(跳转线索=True),'跳转'),(dict(正文初始隐藏=True),'待核'),
                               (dict(存在基址标签=True),'待核'),(dict(需现场核记录=1),'待核')):
            obj=self.report(True,**changes)
            self.assertEqual(b._learn_signal(obj,None,self.now)[2],expect)
        obj=self.report(True)
        obj['补查队列']=[dict(类别='分页',下一步='快照摘要缺失或不一致')]
        self.assertEqual(b._learn_signal(obj,None,self.now)[2],'待核')
        obj['虚构示例']=True
        with self.assertRaises(ValueError):b._learn_signal(obj,None,self.now)

    def test_no_network_wide_penalty_for_identical_block(self):
        blocked=self.row(signal='受阻')
        other=self.row(signal='受阻',url='https://other.example.gov.cn/')
        self.assertLess(self.index(blocked)['导航质量'],50)
        info=self.index(blocked,other)
        self.assertEqual((info['导航质量'],info['最近信号']),(50,'跨站受阻'))

    def test_untrusted_csv_and_url_rejected(self):
        for bad in ['http://a.gov.cn/','https://u@a.gov.cn/','https://a.gov.cn/?key=val',
                    'https://a.gov.cn/session123','https://a.gov.cn/13812345678',
                    'https://example.org/', '=RUN()']:
            with self.assertRaises(ValueError):self.index(self.row(url=bad))
        for r in (self.row(-1),self.row(signal='命令'),self.row(area='浙江省/错市'),
                  self.row(group='Q-Z99'),self.row(sha='?'),{**self.row(),'观察日':'2020-01-01'}):
            with self.assertRaises(ValueError):self.index(r)
        wrong=self.root/'wrong.csv';wrong.write_text('账号,明文',encoding='utf-8')
        with self.assertRaises(ValueError):self.run_cmd('merge','--feedback',wrong)
        self.assertFalse((self.root/'result').exists())

    def test_ledger_keeps_history_without_double_credit(self):
        p=self.feedback(self.row(2),self.row(0),self.row(1))
        info=self.run_cmd('merge','--feedback',p,'--feedback',p)
        self.assertEqual((info['输入反馈'],info['去重后'],info['重复反馈']),(6,3,3))
        other=self.run_cmd('merge','--feedback',self.root/'result/反馈.csv',out='next')
        self.assertEqual(other['去重后'],3)
        self.assertEqual((self.root/'next/反馈.csv').read_bytes(),(self.root/'result/反馈.csv').read_bytes())

    def test_conflict_duplicate_and_decay(self):
        self.assertEqual(self.index(self.row(),self.row(signal='失链'))['最近信号'],'当日冲突')
        same=self.index(*(self.row(i,sha='a'*64) for i in range(7)))
        self.assertEqual((same['近90天观测日'],same['计分日']),(7,1))
        self.assertGreater(self.index(self.row())['导航质量'],self.index(self.row(45))['导航质量'])
        self.assertEqual(self.index(self.row(91))['导航质量'],50)
        self.assertEqual(self.index(self.row(91))['建议'],'复测过期入口')

    def test_http_codes_never_infer_missing_policy(self):
        paths=[]
        for n,code in enumerate([404,410,404,404]):
            p=self.root/(str(n)+'.json')
            b.write(p,dict(状态码=code,入口网址=self.url,读取时间=(self.now-timedelta(days=n)).isoformat()))
            paths.extend(['--http',p])
        info=self.run_cmd('observe','--code','330600','--group',self.key,*paths)
        self.assertEqual(info['复核建议'],{'建议复核停用':1})
        self.assertFalse(info['允许自动维护'] or info['允许据此结案'])
        for code,kind in [(401,'受阻'),(403,'受阻'),(429,'暂缓'),(503,'服务异常')]:
            obj=dict(状态码=code,入口网址=self.url,读取时间=self.now.isoformat())
            self.assertEqual(b._learn_signal(obj,None,self.now)[2],kind)
        for code in (200,301,'404'):
            with self.assertRaises(ValueError):
                b._learn_signal(dict(状态码=code,入口网址=self.url,读取时间=self.now.isoformat()),None,self.now)
        self.assertNotEqual(self.index(self.row(),*(self.row(i,'失链') for i in range(1,5)))['建议'],'建议复核停用')

    def test_rank_does_not_inject_new_urls_and_scope_is_exact(self):
        other='https://new.example.gov.cn/'
        p=self.feedback(*(self.row(i,url=other) for i in range(4)),self.row(0,group='X1'),self.row(0,area='浙江省'))
        info=self.run_cmd('rank','--feedback',p,'--code','330600','--group','X2')
        self.assertFalse(info['已参考团队总表'])
        self.assertEqual(info['增补候选'],1)
        with (self.root/'result/候选增补.csv').open(encoding='utf-8-sig') as f:
            new=list(csv.DictReader(f))
        self.assertEqual(b._guide_validate(new[0],self.today),(self.area,'X2',other))
        self.assertEqual(new[0]['状态'],'候选')
        routes=b.read(self.root/'result/下一轮路线.json')['路线'][0]['本级入口']
        self.assertNotIn(other,[r['入口'] for r in routes])
        self.assertTrue(all(x['导航质量']==50 for x in routes))

    def test_ancestor_stop_overrides_scores_and_preserves_header(self):
        self.state['导航头']='A'
        proposal=b._guide_plan(self.state,self.area,['X2'])
        self.state['导航']['浙江省','通用','https://jtj.sx.gov.cn/col/']=dict(状态='停用')
        p=self.feedback(*(self.row(n) for n in range(5)))
        result=b._learn_apply(proposal,self.state,[p])
        self.assertEqual(result['导航头'],'A')
        self.assertNotIn(self.url,[r['入口'] for r in result['路线'][0]['本级入口']])
        self.assertIn(self.url,[r['入口'] for r in proposal['路线'][0]['本级入口']])

    def test_existing_guide_plan_feedback_is_optional_and_cannot_write(self):
        c=auto.OwnerAutomationTests()
        self.addCleanup(c.doCleanups)
        c.setUp()
        c.now=self.now  # Keep the simulated board and synthetic source observations on the same day.
        source=c.sheet.read_bytes()
        p=self.feedback(*(self.row(n) for n in range(5)))
        args=['guide','plan','--table-id',c.table,'--sheet',c.sheet,'--area',self.area,'--group','X2']
        base=c.cli(*args)
        report=c.cli(*args,'--feedback',p)
        self.assertNotIn('反馈统计',base)
        self.assertEqual(report['反馈统计']['去重后'],5)
        candidate=report['路线'][0]['本级入口'][0]
        self.assertEqual((candidate['入口'],candidate['建议']),(self.url,'优先复核'))
        info=self.run_cmd('rank','--feedback',p,'--code','330600','--group','X2',
                          '--sheet',c.sheet,'--table-id',c.table)
        self.assertTrue(info['已参考团队总表'])
        self.assertEqual(c.sheet.read_bytes(),source)

    def test_throttle_wins_even_over_success_same_day_and_expires(self):
        data,_=b._learn_merge([self.row(),self.row(signal='暂缓',group='X1')],self.today)
        base=b._guide_plan(self.state,self.area,['X2'])
        for advance in (0,1):
            dt=self.today+timedelta(days=advance)
            route=b._learn_adjust(base,self.state,b._learn_index(data,dt),dt)['路线'][0]
            self.assertEqual(self.url in route['限流暂缓入口'],advance==0)
            self.assertEqual(self.url in [e['入口'] for e in route['本级入口']],advance==1)

    def test_historical_county_is_not_silently_remapped(self):
        p=self.root/'old.json'
        b.write(p,self.report())
        args=['--code','500105','--group','X2','--report',p,'--day',self.today.isoformat()]
        with self.assertRaises(ValueError):self.run_cmd('observe',*args)
        self.run_cmd('observe',*args,'--year','2024')
        data=list(b._learn_files([self.root/'result/反馈.csv']))
        self.assertEqual(data[0]['地区'],'重庆市/江北区')
