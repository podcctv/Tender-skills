"""Synthetic guide maintenance, incremental approvals, weighted source discovery and migration."""
import csv
import json
import unittest
from unittest.mock import patch
from datetime import timedelta
import test_automation as solo
b=solo.batch


class GuideTests(unittest.TestCase):
    def setUp(self):
        c=self.c=solo.OwnerAutomationTests()
        self.addCleanup(c.doCleanups)
        c.setUp()
        self.data=c.root/'guide.csv'
        self.area='示例省/演示市'
        self.first='https://one.example.gov.cn/'
        self.second='https://two.example.gov.cn/'

    def cli(self,action,*args,**options):
        return self.c.cli('guide',action,'--table-id',self.c.table,'--sheet',self.c.sheet,*args,**options)

    def item(self,link=None,**kw):
        return {**dict(zip(b._GUIDE_FIELDS,[self.area,'通用','门户',link or self.first,'P1','候选','','','0'])),**kw}

    def put(self,*rows):
        with self.data.open('w',newline='',encoding='utf-8-sig') as f:
            w=csv.DictWriter(f,fieldnames=b._GUIDE_FIELDS)
            w.writeheader()
            w.writerows(rows)

    def advance(self,i=1):
        delta=self.c.root/f'change-{i}.csv'
        result=self.cli('stage','--data',self.data,'--human','--out',delta)
        if result['差异数']:
            self.c.append('--human','--delta',delta)
        else:self.assertFalse(delta.exists())
        return result

    def test_chunks_are_replay_safe_and_exported_versions_prevent_stale_writes(self):
        self.put(*(self.item(self.first+str(i)) for i in range(23)))
        self.assertEqual(self.cli('preview','--data',self.data)['差异数'],23)
        self.assertEqual(self.advance()['尚余'],3)
        self.assertEqual(self.advance(2)['尚余'],0)
        self.assertEqual(self.advance(3)['差异数'],0)
        self.assertEqual(self.c.board('show')['导航条数'],23)
        old=self.c.root/'export.csv'
        self.cli('export','--out',old)
        with old.open(encoding='utf-8-sig',newline='') as f:saved=list(csv.DictReader(f))
        self.assertEqual({x['基准版'] for x in saved},{'1'})
        self.put({**saved[0],'状态':'停用'})
        self.advance(4)
        self.cli('preview','--data',old,reject=True)
        self.assertEqual(self.c.board('show')['导航条数'],23)

    def test_only_human_owner_and_current_head_can_commit(self):
        self.put(self.item())
        p=self.c.root/'rejected.csv'
        self.cli('stage','--data',self.data,'--out',p,reject=True)
        with patch.object(b,'_collab_home',return_value=(self.c.root,'f'*32)):
            self.cli('stage','--data',self.data,'--human','--out',p,reject=True)
        self.cli('stage','--data',self.data,'--human','--out',p)
        r=b.board_read(p)[0]
        with self.assertRaises(ValueError):
            b._guide_ledger([b._board_event(**{**r,'操作端':'示例成员','记录号':''})],self.c.actor)
        self.put(self.item(self.second))
        self.advance()
        self.c.auto('prepare','--human','--delta',p,*self.c.window_args(False),reject=True)

    def test_validate_public_origin_strict_schema(self):
        for bad in ['http://example.gov.cn/','https://example.gov.cn:80/','https://u@example.gov.cn/',
                    'https://example.gov.cn.example.com/','https://example.gov.cn/../file',
                    self.first+'s?key=1',self.first+'abc#x',self.first+'%2e',self.first+'token',
                    self.first+'//inj',self.first+'a\\b','data:text/html,abc']:
            self.assertFalse(b._guide_url(bad),bad)
        for x in [dict(复核日期='2031-01-01'),dict(状态='启用'),dict(地区='=1'),dict(优先级='P9'),
                  dict(依据网址='https://example.org/'),dict(检索组='Q-Z74'),dict(基准版='-1')]:
            self.put(self.item(**x))
            self.cli('preview','--data',self.data,reject=True)
        self.put(self.item(),self.item())
        self.cli('preview','--data',self.data,reject=True)

    def test_autoroute_regional_parents_ttl_and_mandatory_discovery(self):
        self.put(self.item(状态='启用',复核日期='2030-04-03',依据网址=self.first+'file.html'))
        self.advance()
        work=self.c.claim()
        guide=work['检索导航']
        self.assertEqual(guide['地区'],self.area)
        self.assertFalse(guide['允许据此结案'])
        self.assertEqual(guide['路线'][0]['本级入口'][0]['状态'],'启用')
        county=self.cli('plan','--area',self.area+'/示例县','--group','Q-C04')['路线'][0]
        self.assertTrue(county['需发现属地入口'])
        self.assertEqual(county['上级站群导航'][0]['入口'],self.first)
        self.assertIn('综合飞一次',county['复核'])
        self.c.now+=timedelta(days=91)
        after=self.cli('plan','--area',self.area,'--group','Q-C04')['路线'][0]
        self.assertEqual(after['本级入口'][0]['状态'],'到期复核')
        self.assertTrue(after['需实测入口'])

    def test_disabled_source_not_restored_by_hint_group_or_builtin(self):
        area='浙江省'
        url='https://www.zj.gov.cn/'
        self.put(self.item(url,地区=area,状态='停用'),self.item(url,地区=area,检索组='X2'),
                 self.item(url+'other',地区=area,检索组='X2'))
        self.advance()
        routes=self.cli('plan','--area',area,'--group','X2')['路线']
        self.assertEqual(routes[0]['本级入口'],[])

    def test_rank_distinct_primary_receipts_only_and_scope_failure_signals(self):
        self.put(self.item(),self.item(self.second))
        self.advance()
        c=self.c
        state=b._board_state(b.board_read(c.sheet),c.table)
        at=c.now.isoformat()
        row=dict(地区=self.area,时间=at,任务号='T',轮次='2',类型='原件')
        def vote(key,sha,**kw):
            doc={'原文链接':self.second,'摘要值':sha,**kw}
            state['索引头'][key]=dict(**row,数据=json.dumps({'文件':doc}))
        vote('d1','a');vote('d2','a');vote('d3','b',附件标识='附件一')
        state['现状']['T']=dict(状态='已通过',轮次='2')
        state['线索']=[{**state['索引头']['d1'],'类型':'线索'}]
        def routes():return b._guide_plan(state,self.area,['Q-C01','X2'])['路线']
        first=routes()[0]['本级入口'][0]
        self.assertEqual((first['入口'],first['已验收同站原件']),(self.second,1))
        item=dict(类别='异常',环节='检索',代码='SOURCE_BLOCKED',位置='S0001 Q-C01 two.example.gov.cn')
        state['异常明细']={1:(row,item),2:(row,{**item,'类别':'审计提示'}),3:({**row,'地区':'别处'},item)}
        current,other=routes()
        self.assertEqual(current['本级入口'][1]['近期同组失败'],1)
        self.assertEqual(other['本级入口'][0]['入口'],self.second)
        c.now+=timedelta(days=31)
        self.assertEqual(routes()[0]['本级入口'][0]['入口'],self.second)
        state['现状']['T']['轮次']='3'
        self.assertEqual(routes()[0]['本级入口'][1]['已验收同站原件'],0)

    def test_backward_compatibility_of_source_incidents(self):
        c=self.c
        job=c.claim()['任务']
        data=dict(类别='异常',环节='检索',代码='SOURCE_BLOCKED',位置='S0001 Q-C01',
                  事件号='probe0',摘要='入口失败',下一步='核对栏目')
        root,_=b._collab_home()
        from contextlib import closing
        with closing(b._auto_journal(root,c.binding)) as con,con:
            def add(item,checkpoint=True):
                return b._record_issues(con,c.binding,job,[item],{},checkpoint=checkpoint)
            self.assertEqual(add(data),1)
            self.assertEqual(add({**data,'_站点':'one.example.gov.cn'}),0)
            self.assertEqual(add({**data,'事件号':'probe1','_站点':'two.example.gov.cn'}),1)
            with self.assertRaises(ValueError):add({**data,'摘要':'另一次观察'},False)
            bodies=[json.loads(r[0])['数据'] for r in con.execute('SELECT rowdata FROM issue_outbox')]
            self.assertIn('two.example.gov.cn',' '.join(bodies))
            self.assertNotIn('one.example.gov.cn',' '.join(bodies))

    def test_suggest_is_read_only_and_does_not_revive_disabled_sites(self):
        c=self.c
        work=c.claim()
        data=c.root/'receipt.json'
        b.write(data,dict(标题='示例办法',制发机关='示例局',发文地区=self.area,
                          原文链接=self.second+'sample.pdf',本件文号='示例〔2030〕2号',
                          文件标识='fictional-file',远端路径=c.binding['目标']+'/市级/示例办法.pdf',
                          大小=15,摘要值='d'*64,已核=True))
        queued=c.auto('queue','--run',work['运行号'],'--task',c.task,'--head',work['任务']['记录号'],
                      '--event','index','--data',data)
        c.append('--packet',c.packet(queued,'登记'))
        before=c.sheet.read_bytes()
        out=c.root/'suggestions.csv'
        self.assertEqual(self.cli('suggest','--out',out)['已导出'],1)
        self.assertEqual(c.sheet.read_bytes(),before)
        self.assertEqual(self.cli('preview','--data',out)['差异摘要'],{'候选':1})
        self.put(self.item(self.second,状态='停用'))
        self.advance()
        self.assertEqual(self.cli('suggest','--out',c.root/'after.csv')['已导出'],0)
        self.assertFalse(self.cli('plan','--area',self.area)['路线'][0]['本级入口'])
