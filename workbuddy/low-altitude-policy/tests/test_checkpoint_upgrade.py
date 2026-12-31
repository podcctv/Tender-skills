"""Offline 1.4.1 migration with synthetic records and two independent digests."""
import json
import unittest
from datetime import timedelta
from pathlib import Path

import test_automation as fixture

b=fixture.batch


class Upgrade(unittest.TestCase):
    def setUp(self):
        c=self.c=fixture.OwnerAutomationTests()
        c.task='DEMO-003'
        self.addCleanup(c.doCleanups)
        c.setUp()
        self.start=c.claim()
        self.default=Path(self.start['建议批次目录'])
        self.old=c.work/'演示市本级采集_DEMO003_20300403'
        self.make(self.old)
        # The historical plan contains just the assigned area, with its original IDs.
        plan=b.read(self.old/'plan.json')
        data=b.read(self.old/'results.json')
        plan['地区与检索组']=[t for t in plan['地区与检索组'] if t['地区']==self.start['任务']['地区']]
        ids={t['任务号'] for t in plan['地区与检索组']}
        data['检索日志']=[r for r in data['检索日志'] if r['任务号'] in ids]
        scope=plan['范围号']=data['范围号']=b.digest({k:v for k,v in plan.items() if k!='范围号'})
        for name,obj in (('plan',plan),('results',data),('栏目任务',{'范围号':scope,'子任务':[]})):
            (self.old/(name+'.json')).write_text(json.dumps(obj),encoding='utf8')
        first=c.cli('next',self.old)['本批'][0]
        self.proof=self.old/'page.txt'
        self.proof.write_text('simulated page one',encoding='utf8')
        item=dict(编号=first['编号'],方法='栏目',网址='https://example.org/page',结果='进展',
                  原因='已核首屏',下一步='继续第二页',证据='page.txt')
        b.write(self.old/'record.json',dict(范围号=scope,记录=[item]))
        checkpoint=c.cli('next',self.old,'--record','record.json')
        self.pins=['--expect-scope',scope,'--expect-snapshot',checkpoint['快照号']]

    def make(self,path):
        self.c.cli('plan','--region',self.start['任务']['地区'],'--group','Q-B02','--topic','演示',
                   '--start','2028-01-01','--as-of','2030-04-03','--out',path)

    def checkpoint(self,view,*args,folder=None,reject=False):
        return self.c.auto('checkpoint','--run',view['运行号'],'--task',self.c.task,
                           '--head',view['任务']['记录号'],'--folder',folder or self.old,*args,reject=reject)

    def image(self):
        return {p:p.read_bytes() for p in self.old.rglob('*') if p.is_file()}

    def test_sleep_preserves_journal_before_and_after_explicit_migration(self):
        c=self.c
        before=self.image()
        self.make(self.default)
        c.cli('next',self.default)  # An empty plan must not hide older progress.
        c.now+=timedelta(hours=5)
        wake=c.tick()
        self.assertFalse(wake['允许开工'])
        c.append('--packet',c.packet(wake,'恢复'))
        current=c.auto('resume','--run',wake['运行号'])
        self.assertEqual(current['候选批次目录'],[str(self.old)])
        self.assertFalse(current['允许开工'])
        self.assertNotIn('建议批次目录',current)
        self.checkpoint(current,folder=self.default,reject=True)
        saved=self.checkpoint(current,*self.pins)
        self.assertEqual((saved['范围号'],saved['快照号']),(self.pins[1],self.pins[3]))
        self.assertEqual(saved['已留尝试数'],1)
        self.assertEqual(saved['本批'][0]['断点']['下一步'],'继续第二页')
        self.assertEqual(before,self.image())
        live=c.auto('resume','--run',wake['运行号'])
        self.assertTrue(live['允许开工'])
        self.assertEqual(live['批次目录'],str(self.old))

    def test_wrong_pins_and_changed_evidence_never_modify_prior_batch(self):
        before=self.image()
        for args in ([],self.pins[:2],self.pins[:3]+['0'*20],['--expect-scope','0'*20]+self.pins[2:]):
            self.checkpoint(self.start,*args,reject=True)
        self.assertEqual(before,self.image())
        self.proof.write_text('changed',encoding='utf8')
        after=self.image()
        self.checkpoint(self.start,*self.pins,reject=True)
        self.assertEqual(after,self.image())

    def test_previously_registered_empty_plan_can_yield_without_deletion(self):
        parked=self.old.rename(self.c.root/'outside')
        self.make(self.default)
        self.checkpoint(self.start,folder=self.default)
        parked.rename(self.old)
        untouched=(self.default/'续查'/'任务进度.json').read_bytes()
        self.checkpoint(self.start,reject=True)
        saved=self.checkpoint(self.start,*self.pins)
        self.assertEqual(saved['批次目录'],str(self.old))
        self.assertEqual(saved['已留尝试数'],1)
        self.assertEqual(untouched,(self.default/'续查'/'任务进度.json').read_bytes())
        self.checkpoint(self.start,folder=self.default,reject=True)

    def test_matching_legacy_grant_is_sufficient_without_team_plan(self):
        logs=self.old/'logs'
        logs.mkdir()
        b.write(logs/'resume.json',self.start)
        recovered=self.c.auto('resume','--run',self.start['运行号'])
        self.assertEqual(recovered['批次目录'],str(self.old))
        self.assertEqual(self.checkpoint(recovered)['已留尝试数'],1)

    def test_claim_history_cannot_be_overruled_with_digests(self):
        logs=self.old/'logs'
        logs.mkdir()
        b.write(logs/'resume.json',{**self.start,'任务':dict(self.start['任务'],轮次='2')})
        self.checkpoint(self.start,*self.pins,reject=True)

    def test_same_region_alone_is_not_a_hint_or_a_match(self):
        self.old=self.old.rename(self.c.work/'其他项目_DEMO0034')
        result=self.c.auto('resume','--run',self.start['运行号'])
        self.assertTrue(result['允许开工'])
        self.assertEqual(result['建议批次目录'],str(self.default))
        self.checkpoint(self.start,*self.pins,reject=True)

    def test_symlinked_legacy_directory_is_not_discovered_or_imported(self):
        target=self.old.rename(self.c.root/'external')
        try:self.old.symlink_to(target,target_is_directory=True)
        except OSError:self.skipTest('directory symlinks unavailable')
        state=self.c.auto('resume','--run',self.start['运行号'])
        self.assertEqual(state['建议批次目录'],str(self.default))
        self.checkpoint(self.start,*self.pins,reject=True)
