"""Reboot and upgrade drills in a disposable workspace. No network or live scheduler."""
import json
import shutil
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path
import test_automation as fixture


class Checkpoint(unittest.TestCase):
    def setUp(self):
        c=self.c=fixture.OwnerAutomationTests()
        self.addCleanup(c.doCleanups)
        c.setUp()
        self.original=c.claim()
        self.region=self.original['任务']['地区']
        self.folder=Path(self.original['建议批次目录'])
        self.make(self.folder)

    def make(self,folder,area=None):
        return self.c.cli('plan','--region',area or self.region,'--group','Q-B02','--topic','演示',
                          '--start','2028-01-01','--as-of','2030-04-03','--out',folder)

    def record(self,view=None,folder=None,reject=False):
        view=view or self.original
        return self.c.auto('checkpoint','--run',view['运行号'],'--task',self.c.task,
                           '--head',view['任务']['记录号'],'--folder',folder or self.folder,reject=reject)

    def legacy(self,folder):
        b=fixture.batch
        prior=dict(格式='policy-1.2',范围号=b.read(folder/'plan.json')['范围号'],任务号=self.c.task,
                   节点=self.c.binding['节点'],目标=self.c.binding['目标'],领取记录=self.original['任务']['记录号'])
        b.write(b.managed(folder)/'团队查重.json',prior)

    def test_restart_restores_prior_visits_and_regenerates_views(self):
        c=self.c
        initial=self.record()
        entry=initial['本批'][0]
        (self.folder/'log.txt').write_text('offline demo',encoding='utf8')
        attempt=dict(编号=entry['编号'],方法='栏目',网址='https://example.org/source',结果='进展',
                     原因='已核首屏',下一步='继续第二页',证据='log.txt')
        fixture.batch.write(self.folder/'attempt.json',dict(范围号=initial['范围号'],记录=[attempt]))
        c.cli('next',self.folder,'--record','attempt.json')
        confirmed=self.record()
        (self.folder/'续查'/'待办队列.json').unlink()
        c.now+=timedelta(hours=13)
        tick=c.tick()
        self.assertFalse(tick['允许开工'])
        self.assertEqual(tick['已留尝试数'],1)
        self.assertEqual(tick['批次目录'],str(self.folder))
        c.append('--packet',c.packet(tick,'恢复'))
        active=c.auto('resume','--run',tick['运行号'])
        self.record(self.original,reject=True)
        saved=self.record(active)
        self.assertEqual(saved['快照号'],confirmed['快照号'])
        jobs=fixture.batch.read(self.folder/'续查'/'待办队列.json')['可执行']
        self.assertEqual(jobs[-1]['断点']['下一步'],'继续第二页')
        self.assertEqual(jobs[-1]['尝试次数'],1)
        c.finish(active)
        c.now+=timedelta(hours=1)
        cycle=c.tick()
        c.append('--packet',c.packet(cycle,'续期'))
        self.assertEqual(c.auto('resume','--run',cycle['运行号'])['快照号'],saved['快照号'])

    def test_prior_collaboration_directory_migrates_using_old_head(self):
        c=self.c
        old=self.folder.rename(c.work/'未完工作')
        self.legacy(old)
        c.now+=timedelta(hours=8)
        tick=c.tick()
        self.assertEqual(tick['批次目录'],str(old))
        c.append('--packet',c.packet(tick,'恢复'))
        new=c.auto('resume','--run',tick['运行号'])
        self.assertEqual(self.record(new,old)['批次目录'],str(old))

    def test_ambiguity_blocks_work_without_a_guess(self):
        self.legacy(self.folder)
        shutil.copytree(self.folder,self.c.work/'副本')
        self.c.now+=timedelta(hours=8)
        state=self.c.tick()
        self.assertFalse(state['允许开工'])
        self.assertIn('多个',state['原因'])
        self.assertFalse(state.get('待投递或核对'))

    def test_checkpoint_origin_and_integrity(self):
        c=self.c
        self.record()
        alt=c.work/'replacement'
        self.make(alt)
        self.record(folder=alt,reject=True)
        path=self.folder/'续查'/'任务进度.json'
        path.unlink()
        c.now+=timedelta(hours=4)
        halted=c.tick()
        self.assertFalse(halted['允许开工'])
        self.assertIn('历史丢失',halted['原因'])
        self.assertFalse(path.exists())

    def test_wrong_region_and_external_paths_rejected(self):
        shutil.rmtree(self.folder)
        self.make(self.folder,'另一省')
        self.record(reject=True)
        other=self.c.root/'other'
        self.make(other)
        self.record(folder=other,reject=True)
        self.assertFalse((other/'续查').exists())

    def test_malformed_batch_or_symlink_stops_resume(self):
        c=self.c
        self.record()
        p=self.folder/'results.json'
        original=p.read_bytes()
        for value in (b'{',json.dumps({'范围号':'wrong'}).encode()):
            p.write_bytes(value)
            self.assertFalse(c.auto('resume','--run',self.original['运行号'])['允许开工'])
        p.write_bytes(original)
        old=self.folder.rename(c.root/'elsewhere')
        try:self.folder.symlink_to(old,target_is_directory=True)
        except OSError:self.skipTest('directory links unavailable')
        self.assertFalse(c.auto('resume','--run',self.original['运行号'])['允许开工'])

    def test_old_process_cannot_use_collab_during_new_window(self):
        c=self.c
        self.record()
        args=['collab',self.folder,'--workspace',c.work,'--task',c.task,'--table-id',c.table,
              '--head',self.original['任务']['记录号'],'--sheet','sheet.csv','--snapshot','team.json']
        shutil.copyfile(c.sheet,self.folder/'sheet.csv')
        def update():
            import hashlib
            facts={k:c.binding[k] for k in ('目标','空间标识','根目录标识','表标识')}
            facts.update(目录完整=True,读取时间=datetime.now(timezone.utc).isoformat(),远端文件=[],
                         总表摘要=hashlib.sha256(c.sheet.read_bytes()).hexdigest())
            (self.folder/'team.json').write_text(json.dumps(facts),encoding='utf8')
        update()
        c.cli(*args,reject=True)
        c.cli(*args,'--auto-run',self.original['运行号'])
        c.now+=timedelta(minutes=26)
        update()
        current=c.tick()
        c.cli(*args,'--auto-run',self.original['运行号'],reject=True)
        c.cli(*args,'--auto-run',current['运行号'])

    def test_unreconciled_upload_blocks_submission_and_copies_do_not_bypass(self):
        c=self.c
        self.record()
        job=self.original['任务']
        args=['collab',self.folder,'--workspace',c.work,'--task',c.task,'--table-id',c.table,
              '--head',job['记录号'],'--sheet','sheet.csv','--snapshot','team.json']
        shutil.copyfile(c.sheet,self.folder/'sheet.csv')
        import hashlib
        snap={k:c.binding[k] for k in ('目标','空间标识','根目录标识','表标识')}
        snap.update(目录完整=True,读取时间=datetime.now(timezone.utc).isoformat(),远端文件=[],
                     总表摘要=hashlib.sha256(c.sheet.read_bytes()).hexdigest())
        fixture.batch.write(self.folder/'team.json',snap)
        c.cli(*args,'--auto-run',self.original['运行号'])
        other=c.work/'other'
        shutil.copytree(self.folder,other)
        c.cli('collab',other,*args[2:],reject=True)
        c.cli('collab',other,*args[2:],'--auto-run',self.original['运行号'],reject=True)
        path=self.folder/'续查'/'团队查重.json'
        plan=fixture.batch.read(path)
        request=['queue','--run',self.original['运行号'],'--task',c.task,'--head',job['记录号'],
                 '--event','submit','--result','示例','--evidence','记录']
        for unresolved in (None,[{'状态':'传输结果待核'}],[]):
            plan.update(读取时间=c.now.isoformat(),上传恢复=unresolved)
            path.write_text(json.dumps(plan),encoding='utf-8')
            c.auto(*request,reject=unresolved!=[])
