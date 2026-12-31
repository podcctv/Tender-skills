"""Exercise the real CSV writer, fake client, clock and isolated profile only."""
from datetime import timedelta
import json
import unittest
from pathlib import Path
from argparse import Namespace
import test_automation as auto
import test_board as manual

b=auto.batch


class Supply(unittest.TestCase):
    def setUp(self):
        c=self.c=auto.OwnerAutomationTests()
        self.addCleanup(c.doCleanups)
        c.setUp()
        self.seq=0
        self.man=self.path()
        self.period=['--start','2024-01-01','--as-of','2026-12-31']
        c.cli('territory','split','--code','330600','--exact',*self.period,'--group','Q-B02','--group','Q-C01','--out',self.man)
        self.task=b._territory_load(self.man)[0]['任务号']
        self.batch=self.path()
        c.cli('territory','open','--manifest',self.man,'--task',self.task,'--out',self.batch)

    def path(self):
        self.seq+=1
        return self.c.root/('result-'+str(self.seq))

    def args(self,*extra):
        return ['--manifest',self.man,'--table-id',self.c.table,'--sheet',self.c.sheet,*extra]

    def pick(self,*extra):
        d=self.path()
        raw=self.c.sheet.read_bytes()
        self.c.cli('supply','preview',*self.args(*extra),'--out',d)
        self.assertEqual(raw,self.c.sheet.read_bytes())
        return b.read(d/'排程预览.json')['明细'][0]

    def stage(self,item,*extra,reject=False):
        c=self.c
        c.auto_args('tick')
        out=self.path().with_suffix('.csv')
        c.cli('supply','stage',*self.args(*extra),'--task',self.task,'--approval',item['核对码'],'--human',
              '--workspace',c.work,'--facts',c.facts,'--out',out,reject=reject)
        self.assertEqual(out.exists(),not reject)
        return out

    def assignment(self):
        c=self.c
        c.task=self.task
        pick=self.pick()
        self.assertEqual(pick['动作'],'新发')
        release=self.stage(pick)
        sent=c.append('--delta',release,'--human')
        self.assertEqual(sent['任务号'],self.task)
        self.assertEqual(self.pick()['动作'],'等待领取')
        self.stage(pick,reject=True)
        active=c.tick()
        row=c.append('--packet',c.packet(active,'领取'))
        working=c.auto('resume','--run',active['运行号'])
        self.assertTrue(working['允许开工'])
        self.assertEqual(working['任务'],row)
        return working

    def test_trial_and_held_lease(self):
        c=self.c
        sample=c.cli('supply','demo','--out',self.path())
        self.assertEqual(sample['本级排除'],['X2'])
        self.assertFalse(sample['再次下发同一任务'])
        self.assignment()
        self.assertEqual(self.pick()['动作'],'原端续做')
        c.now+=timedelta(hours=4)
        self.assertEqual(self.pick()['动作'],'原端恢复')
        self.assertNotIn('核对码',self.pick())

    def test_open_requires_confirmed_head_and_rejects_duplicate(self):
        c=self.c
        work=self.assignment()
        out=Path(work['建议批次目录'])
        self.assertEqual(work['排程范围']['任务包号'],self.task)
        c.auto_args('tick')
        cmd=['supply','open','--task',self.task,'--workspace',c.work,'--facts',c.facts,'--table-id',c.table,
             '--sheet',c.sheet,'--out',out,'--head',work['任务']['记录号'],'--run']
        c.cli(*cmd,'a'*32,reject=True)
        c.cli(*cmd,work['运行号'])
        self.assertEqual(len(b.read(out/'plan.json')['地区与检索组']),4)
        c.cli(*cmd,work['运行号'],reject=True)

    def test_recompute_after_new_facts_blocks_prepared_row(self):
        c=self.c
        earlier=self.stage(self.pick())
        delta=self.path().with_suffix('.csv')
        c.board('request','--task','MORE','--area','演练市','--text','演练','--out',delta)
        c.append('--delta',delta,'--human')
        c.auto('prepare','--delta',earlier,'--human',*c.window_args(False),reject=True)

    def test_previously_accepted_needs_link_and_child_is_unique(self):
        c=self.c
        sent=c.deliver(self.assignment(),'submit')
        out=self.path().with_suffix('.csv')
        c.board('accept','--task',self.task,'--head',sent['记录号'],'--comment','虚构通过','--human','--out',out)
        accepted=c.append('--delta',out,'--human')
        self.assertEqual(self.pick()['动作'],'暂缓')
        extra=['--batch',self.batch,'--link',self.task+'='+self.task+'@'+accepted['记录号']]
        item=self.pick(*extra)
        self.assertEqual(item['动作'],'关联补单')
        child=c.append('--delta',self.stage(item,*extra),'--human')
        self.assertEqual(child['类型'],'草稿')
        self.assertEqual(child['任务号'],item['任务号'])
        self.stage(item,*extra,reject=True)
        row=self.pick(*extra)
        self.assertEqual(row['动作'],'派发草稿')
        self.assertEqual(row['任务号'],child['任务号'])
        c.append('--delta',self.stage(row,*extra),'--human')
        self.assertEqual(self.pick(*extra)['动作'],'等待领取')
        self.assertEqual(sum(x['类型']=='草稿' and x['任务号']==child['任务号'] for x in b.board_read(c.sheet)),1)

    def test_return_original_only_and_respect_pause(self):
        c=self.c
        blocked=c.deliver(self.assignment(),'block')
        extra=['--batch',self.batch,'--link',self.task+'='+self.task+'@'+blocked['记录号']]
        self.assertEqual(self.pick()['动作'],'暂缓')
        roster=self.path()
        b.write(roster,{c.actor:{'上限':0,'区域':['330000']}})
        self.assertEqual(self.pick(*extra,'--roster',roster)['动作'],'暂缓')
        pick=self.pick(*extra)
        self.assertEqual(pick['动作'],'原单退补')
        out=self.stage(pick,*extra)
        row=c.append('--delta',out,'--human')
        self.assertEqual((row['动作'],row['轮次'],row['执行端']),('退回','2',c.actor))
        self.assertNotIn('核对码',self.pick())

    def test_explicit_review_and_legacy_followup_compatible(self):
        c=self.c
        blocked=c.deliver(self.assignment(),'block')
        out=self.path().with_suffix('.csv')
        c.board('followup','--task',self.task,'--head',blocked['记录号'],'--human','--comment','补凭据','--out',out)
        row=c.append('--delta',out,'--human')
        self.assertEqual(row['动作'],'退回')
        self.assertIn(self.task,b._supply_history(list(reversed(b.board_read(c.sheet)))))

    def test_batch_changes_invalidate_approval_and_mock_blocked(self):
        c=self.c
        args=['--batch',self.batch]
        x=self.pick(*args)
        data=b.read(self.batch/'results.json')
        data['检索日志'][0]['状态']='部分'
        (self.batch/'results.json').write_text(json.dumps(data),encoding='utf8')
        self.stage(x,*args,reject=True)
        tmp=self.path()
        b._gap_demo(tmp)
        y=self.pick('--batch',tmp)
        self.assertEqual(y['排除组'],['X2'])
        self.stage(y,'--batch',tmp,reject=True)

    def test_known_draft_and_overlapping_window_held(self):
        c=self.c
        folder=self.path()
        c.cli('plan','--exact-region','--region','浙江省/绍兴市','--start','2025-01-01','--as-of','2026-12-31',
              '--group','Q-B02','--topic','演练','--out',folder)
        self.assertEqual(self.pick('--batch',folder)['动作'],'暂缓')
        out=self.path().with_suffix('.csv')
        c.board('request','--task','OLD','--area','国家/浙江省/绍兴市','--text','遗留草稿','--out',out)
        c.append('--delta',out,'--human')
        self.assertEqual(self.pick()['动作'],'暂缓')

    def test_member_expertise_capacity_and_annual_deferral(self):
        c=manual.BoardTests()
        self.addCleanup(c.doCleanups)
        c.setUp()
        args=Namespace(to=None,roster=self.path(),limit=10,link=[],capacity=1,table_id='table-a')
        b.write(args.roster,{'甲':{'上限':2,'区域':['330600']},'乙':{'上限':5,'区域':['000000']}})
        items=b._territory_build(b._territory_opts('2025-01-01','2026-12-31',['330600'],[],False,True,['X2'],1000,False))['任务包']
        gap=dict(明细=[],待定位=[],诊断号=b.digest([]))
        queue=b._supply_compute(args,items,b.board_read(c.sheet),gap,c.clock)
        self.assertEqual(queue['汇总']['本轮建议'],6)
        active=[x for x in queue['明细'] if '核对码' in x]
        self.assertEqual(len(active),len(set(x['地区'] for x in active)))
        self.assertEqual(active[0]['执行端'],'甲')

    def test_area_change_prevents_unwrap(self):
        t=dict(地区='新疆维吾尔自治区/草湖市',代码='659013',开始='2026-01-01',基准日='2026-12-31',检索组=['X1','X2'])
        t['任务号']=b._territory_id(t['代码'],t['地区'],t['开始'],t['基准日'],t['检索组'])
        with self.assertRaises(ValueError):b._supply_card_check(b._supply_card(t,t['检索组'],'0'*20),t)
    def test_approved_child_does_not_expand_by_changing_manifest(self):
        c=self.c
        sent=c.deliver(self.assignment(),'submit')
        out=self.path().with_suffix('.csv')
        c.board('accept','--task',self.task,'--head',sent['记录号'],'--comment','模拟复核','--human','--out',out)
        parent=c.append('--delta',out,'--human')
        link='='+self.task+'@'+parent['记录号']
        extra=['--batch',self.batch,'--link',self.task+link]
        c.append('--delta',self.stage(self.pick(*extra),*extra),'--human')
        self.man=self.path()
        c.cli('territory','split','--code','330600','--exact',*self.period,'--group','Q-B02','--out',self.man)
        smaller=b._territory_load(self.man)[0]['任务号']
        check=self.pick('--batch',self.batch,'--link',smaller+link)
        self.assertEqual(check['动作'],'暂缓')
        self.assertNotIn('核对码',check)

    def test_checkpoint_prevents_unapproved_scope(self):
        c=self.c
        work=self.assignment()
        out=Path(work['建议批次目录'])
        c.cli('plan','--exact-region','--region','浙江省/绍兴市',*self.period,'--group','Q-F01','--topic','模拟错组','--out',out)
        c.auto('checkpoint','--task',self.task,'--head',work['任务']['记录号'],'--run',work['运行号'],'--folder',out,reject=True)

    def test_plan_exact_groups_never_reintroduces_x2(self):
        folder=self.path()
        b.plan(Namespace(region=['浙江省/绍兴市'],group=['Q-C01'],mode='topic',topic='精确补查',exact_region=True,
                         exact_groups=True,start='2024-01-01',as_of='2026-12-31',out=folder))
        self.assertEqual([t['检索组'] for t in b.read(folder/'plan.json')['地区与检索组']],['Q-C01'])

    def test_nonmatching_actor_cannot_receive_return(self):
        c=self.c
        blocked=c.deliver(self.assignment(),'block')
        arguments=['--batch',self.batch,'--link',self.task+'='+self.task+'@'+blocked['记录号']]
        roster=self.path()
        b.write(roster,{c.actor:dict(上限=1,区域=['330100'])})
        self.assertNotIn('核对码',self.pick(*arguments,'--roster',roster))
