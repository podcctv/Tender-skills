"""Exercise the original 18-column ledger, with client writes simulated in a private profile."""
import json
import unittest
from datetime import timedelta
import test_automation as solo

b=solo.batch


class Orders(unittest.TestCase):
    def setUp(self):
        c=self.c=solo.OwnerAutomationTests()
        self.addCleanup(c.doCleanups)
        c.setUp()
        c.publish()

    def rows(self):
        return b.board_read(self.c.sheet)

    def state(self,rows=None):
        return b._board_state(self.rows() if rows is None else rows,self.c.table)

    def show(self):
        c=self.c
        return c.cli('order','show','--sheet',c.sheet,'--table-id',c.table,'--task',c.task)['任务'][0]

    def stage(self,mode,target='',issue='',*,reject=False,head=None):
        c=self.c
        current=self.state()['现状'][c.task]
        out=c.root/('change-'+str(len(self.rows()))+'.csv')
        data=c.sheet.read_bytes()
        result=c.cli('order','stage',*c.auto_args('resume')[2:],'--table-id',c.table,'--task',c.task,
                     '--head',head or current['记录号'],'--mode',mode,'--object',target,
                     '--issue',issue,'--out',out,'--human',reject=reject)
        self.assertEqual(data,c.sheet.read_bytes())
        if reject or result['差量行数']==0:
            self.assertFalse(out.exists())
            return None
        self.assertFalse(result['总表已更改'])
        self.assertFalse(result['允许开工'])
        self.assertEqual(len(b.board_read(out)),1)
        self.assertTrue(result['差量含表头'])
        return out

    def apply(self,*args):
        out=self.stage(*args)
        return self.c.append('--delta',out,'--human')

    def change(self,row,**kw):
        return b._board_event(**{**row,**kw,'记录号':''})

    def test_show_and_same_instruction_is_idempotent(self):
        self.assertIsNone(self.show()['指令'])
        before=self.state()['现状']
        row=self.apply('优先归档','V002')
        self.assertEqual(self.show()['指令记录号'],row['记录号'])
        self.assertEqual(self.state()['现状'],before)
        self.assertIsNone(self.stage('优先归档','V002'))
        self.assertEqual(len(self.rows()),4)
        self.apply('指定补查','S0004')
        self.assertEqual(self.show()['对象'],'S0004')

    def test_pause_requires_explicit_release(self):
        self.stage('恢复常规',reject=True)
        self.apply('暂停采集')
        self.stage('优先归档','V002',reject=True)
        self.stage('指定补查','S0001',reject=True)
        self.assertIsNone(self.stage('暂停采集'))
        self.apply('恢复常规')
        self.apply('优先归档','V002')
        self.assertEqual(self.show()['指令'],'优先归档')

    def test_malformed_commands_never_reach_board(self):
        for mode,target in [('优先归档','V000'),('优先归档','V11'),('指定补查','S002'),
                            ('指定补查','S０００１'),('暂停采集','V001'),('优先归档','https://example.org'),
                            ('指定补查','S0001 && run'),('优先归档','S0001'),('指定补查','')]:
            self.stage(mode,target,reject=True)
        self.stage('优先归档','V002',head='E'+'f'*32,reject=True)
        self.stage('暂停采集',issue='I'+'a'*32,reject=True)
        self.stage('暂停采集',issue='E'+'a'*32,reject=True)
        c=self.c
        c.observation['用户UID']='other'
        self.stage('暂停采集',reject=True)

    def test_forged_commands_fail_even_when_rehashed(self):
        proposal=b.board_read(self.stage('优先归档','V002'))[0]
        body=json.loads(proposal['数据'])
        for fields in [dict(数据={**body,'附加命令':'执行'}),dict(数据={**body,'对象':'V001/后缀'}),
                       dict(数据={**body,'任务头':'E'+'3'*32}),dict(数据=[]),dict(操作端='演练成员'),
                       dict(执行端='演练成员'),dict(动作='暂停'),dict(评语='重建'),dict(任务内容='自由命令'),
                       dict(结果='修改定时'),dict(轮次='2'),dict(上一记录='E'+'0'*32),
                       dict(时间='2020-01-01T00:00:00+08:00')]:
            with self.assertRaises(ValueError):
                self.state(self.rows()+[self.change(proposal,**fields)])

    def test_stale_proposal_fails_before_append(self):
        c=self.c
        delta=self.stage('指定补查','S0004')
        waiting=self.state()['现状'][c.task]
        taken=self.change(waiting,上一记录=waiting['记录号'],状态='执行中',动作='领取',
                          期限=(c.now+timedelta(hours=2)).isoformat())
        with c.sheet.open('ab') as output:
            tmp=c.root/'one.csv'
            b.board_write(tmp,[taken])
            output.write(tmp.read_bytes().partition(b'\n')[2])
        c.auto('prepare','--human','--delta',delta,*c.window_args(False),reject=True)
        self.assertIsNone(self.show()['指令'])

    def test_stale_time_and_unconfirmed_writer(self):
        c=self.c
        delta=self.stage('优先归档','V002')
        c.now+=timedelta(seconds=181)
        c.auto('prepare','--human','--delta',delta,*c.window_args(False),reject=True)
        c.now+=timedelta(seconds=1)
        ready=c.root/'ready.csv'
        c.cli('order','stage',*c.auto_args('resume')[2:],'--table-id',c.table,'--task',c.task,
              '--head',self.show()['任务头'],'--mode','暂停采集','--out',ready,'--human')
        grant=c.auto('prepare','--human','--delta',ready,*c.window_args(False))
        self.assertTrue(grant['允许写入'])
        c.cli('order','stage',*c.auto_args('resume')[2:],'--table-id',c.table,'--task',c.task,
              '--head',self.show()['任务头'],'--mode','暂停采集','--out',c.root/'other.csv',
              '--human',reject=True)
        self.assertFalse((c.root/'other.csv').exists())
        self.assertIsNone(self.show()['指令'])

    def test_same_round_recovery_expires_at_return(self):
        c=self.c
        prior=self.apply('指定补查','S0001')
        rows=self.rows()
        old=self.state(rows)['现状'][c.task]
        def advance(x,expect=True):
            rows.append(x)
            state=self.state(rows)
            self.assertEqual(b._order_current(state,x),prior if expect else None)
            self.assertIsNone(b._order_current(state,old))
            return x
        head=advance(self.change(old,上一记录=old['记录号'],状态='执行中',动作='领取',
                                 期限=(c.now+timedelta(hours=1)).isoformat()))
        head=advance(self.change(head,上一记录=head['记录号'],动作='续期',
                                 期限=(c.now+timedelta(hours=2)).isoformat()))
        later=c.now+timedelta(hours=3)
        head=advance(b._board_recovery(head,c.binding['节点'],later))
        head=advance(self.change(head,上一记录=head['记录号'],动作='提交',状态='待验收',
                                 时间=later.isoformat(),结果='已交',证据='演练',期限='',数据=''),False)
        advance(self.change(head,上一记录=head['记录号'],动作='退回',状态='退回待补',轮次='2',评语='重核'),False)

    def test_exceptions_must_precede_instruction_and_match_task(self):
        c=self.c
        rows=self.rows()
        job=self.state(rows)['现状'][c.task]
        head=self.change(job,上一记录=job['记录号'],动作='领取',状态='执行中',
                         期限=(c.now+timedelta(hours=1)).isoformat())
        note=b._issue_item(dict(事件号='I'+'a'*32,环节='分页',代码='PAGE_JS_SHELL',摘要='演练',位置='列表',下一步='复核'))
        issue=b._issue_event(c.actor,head,[note],head['时间'],'1.17.0')
        blank=b._issue_event(c.actor,{},[note],head['时间'],'1.17.0')
        def order(link):
            data=b._order_payload(head,'指定补查','S0002',link['记录号'])
            return b._order_event(c.actor,head,'','指定补查',data,head['时间'])
        valid=self.state(rows+[head,issue,order(issue)])
        self.assertEqual(b._order_current(valid,head),order(issue))
        for seq in ([head,order(issue),issue],[head,blank,order(blank)],[head,order(issue)]):
            with self.assertRaises(ValueError):self.state(rows+seq)

    def test_duplicate_and_parallel_chains_blocked(self):
        p=b.board_read(self.stage('优先归档','V001'))[0]
        with self.assertRaises(ValueError):self.state(self.rows()+[p,self.change(p,上一记录=p['记录号'])])
        f=self.change(p,数据={**json.loads(p['数据']),'对象':'V002'})
        with self.assertRaises(ValueError):self.state(self.rows()+[p,f])
        with self.assertRaises(ValueError):self.state(self.rows()[:-1]+[p,self.rows()[-1]])

    def test_demo_stays_in_memory(self):
        snapshot=self.c.sheet.read_bytes()
        for action in ('demo','selftest'):
            demo=self.c.cli('order',action)
            self.assertTrue(demo['换轮失效'])
            self.assertFalse(demo['总表已更改'])
            self.assertFalse(demo['允许开工'])
        self.assertEqual(self.c.sheet.read_bytes(),snapshot)
