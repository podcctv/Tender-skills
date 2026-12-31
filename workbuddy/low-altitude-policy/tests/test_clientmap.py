"""Synthetic client exports only. Clock and the complete local profile are isolated."""
import json
import unittest
from datetime import timedelta
import test_automation as helper
import test_checkup

b=helper.batch


class ClientMap(unittest.TestCase):
    def setUp(self):
        self.c=c=helper.OwnerAutomationTests()
        self.addCleanup(c.doCleanups)
        c.setUp()
        self.d=c.root/'diagnostics'
        self.f=c.facts
        self.j=c.root/'jobs.json'
        self.h=c.root/'history.json'
        plan=c.auto('plan','--cadence','hourly')['计划'][0]
        self.plan=dict(id='private-job',name=plan['名称'],status='ACTIVE',type='LOCAL',prompt=plan['提示词'],
                       cwds=json.dumps([str(c.work)]),rrule='FREQ=HOURLY;INTERVAL=1',next_run_at=self.time(-10))
        self.jobs=dict(read_at=self.time(),complete=True,automations=[
            self.plan,dict(id='other',name='other',status='PAUSED',prompt='sensitive extra'),
            dict(self.plan,id='old',deleted_at=self.time(1))])
        self.runs=dict(read_at=self.time(),complete=True,since=self.time(600),until=self.time(),total=9,has_more=False,runs=[])
        for i in range(9):
            stamp=self.time(550-i*60)
            row=dict(id='private-run-'+str(i),automation_id='private-job',started_at=stamp,finished_at=stamp,
                     metadata_json=json.dumps(dict(runKind='missed' if i in (1,5) else 'scheduled',ignore='private')))
            if i in (0,4):row['reason_code']='restart_interrupted'
            elif i in (5,6,7):row.update(reason_code='automation-rate-limited',success=0)
            else:row.update(success=1)
            self.runs['runs'].append(row)
        self.state=b._collab_home(readonly=True)[0]

    def time(self,minutes=0):
        return (self.c.now-timedelta(minutes=minutes)).isoformat()

    def convert(self,reject=False,files=True):
        c=self.c
        args=['clientmap','convert','--sheet',c.sheet,'--workspace',c.work,'--facts',self.f,'--out',self.d]
        if files:
            for path,data in ((self.h,self.runs),(self.j,self.jobs)):
                path.write_text(json.dumps(data),encoding='utf-8')
            args+=['--schedule',self.j,'--history',self.h]
        old=test_checkup.files(self.state)
        raw={p:p.read_bytes() for p in [self.h,self.j,self.f,c.sheet] if p.exists()}
        result=c.cli(*args,reject=reject)
        self.assertEqual(old,test_checkup.files(self.state))
        self.assertEqual(raw,{p:p.read_bytes() for p in raw})
        if not reject:
            self.assertEqual(b.read(self.d/'适配核对.json'),result)
            self.assertFalse(result['允许写入'])
            for s in ['private-job','private-run','sample-owner','sensitive extra',self.plan['prompt'],str(c.work)]:
                self.assertNotIn(s,json.dumps(result,ensure_ascii=False))
        return result

    def test_full_roundtrip(self):
        d=self.convert()
        self.assertEqual((d['计划']['现存数'],d['计划']['暂停数'],d['计划']['已删除数']),(2,1,1))
        self.assertEqual(d['历史']['补跑']['限流失败数'],1)
        self.assertEqual(d['历史']['定时']['重启中断标记数'],2)
        self.assertTrue(d['历史核对']['历史范围完整'])
        self.assertEqual(d['历史核对']['连续定时限流次数'],0)
        self.assertTrue(d['计划核对']['已核实'])
        self.assertEqual(len(b.read(self.d/'J.json')['任务']),2)
        self.assertNotIn('ignore',(self.d/'H.json').read_text(encoding='utf-8'))
        check=self.c.cli('checkup','--workspace',self.c.work,'--sheet',self.c.sheet,'--facts',self.d/'F.json',
                         '--schedule',self.d/'J.json','--history',self.d/'H.json')
        self.assertEqual(d['历史核对'],check['运行记录'])
        self.assertEqual((check['运行记录']['定时次数'],check['运行记录']['补跑次数'],
                          check['运行记录']['定时限流次数']),(7,2,2))
        before=test_checkup.files(self.d)
        self.convert(True)
        self.assertEqual(before,test_checkup.files(self.d))

    def test_do_not_normalize_prompts(self):
        self.plan['prompt']+=' '
        result=self.convert()
        self.assertFalse(result['计划核对']['提示词逐字一致'])
        self.assertEqual(b.read(self.d/'J.json')['任务'][0]['提示词'],self.plan['prompt'])
        self.assertFalse((self.d/'H.json').exists())

    def test_windows_slashes(self):
        work=r'D:\组别\工作 空间'
        self.plan['cwds']='["D:/组别/工作 空间"]'
        j,_=b._clientmap_schedule(self.jobs,work,self.c.now)
        self.assertEqual(j['任务'][0]['工作空间'],work)
        raw=dict(self.c.observation,工作空间='D:/组别/工作 空间',读取时间=self.time())
        self.assertEqual(b._clientmap_facts(raw,work,'0'*64,self.c.now)['工作空间'],work)
        for path in ['D:/组别/../组别/工作 空间','D:/组别/工作 空间2','D:/组别//工作 空间']:
            self.assertRaises(ValueError,b._clientmap_facts,dict(raw,工作空间=path),work,'0'*64,self.c.now)

    def test_freshness_and_binding(self):
        raw=b.read(self.f)
        for change in [dict(读取时间=self.time(4)),dict(读取时间=self.time(-1)),dict(工作空间='invalid'),
                       dict(用户UID='other'),dict(可追加=False),dict(可归档=False),dict(总表摘要='a'*64),
                       dict(表标识='wrong'),dict(类型='xls'),dict(完整=False),dict(uid='x')]:
            self.f.write_text(json.dumps({**raw,**change}),encoding='utf-8')
            self.convert(True)
            self.assertFalse(self.d.exists())
        self.f.write_text(json.dumps(raw),encoding='utf-8')
        self.runs['read_at']=self.time(4)
        self.convert(True)
        self.assertFalse(self.d.exists())

    def test_conflicting_jobs(self):
        backup=self.plan.copy()
        for change in [dict(enabled=False),dict(deleted_at=[]),dict(deleted_at=self.time(-1)),dict(cwds='[]'),dict(cwds='["A","B"]'),dict(周期分钟=30),
                       dict(rrule='FREQ=HOURLY;BYDAY=MO'),dict(rrule='FREQ=HOURLY;FREQ=MINUTELY'),
                       dict(rrule=''),dict(status='UNKNOWN'),dict(工作空间='other'),dict(next_run_at='2030-01-01 12:45:00')]:
            self.plan.update(change)
            self.convert(True)
            self.assertFalse(self.d.exists())
            self.plan.clear()
            self.plan.update(backup)
        for change in [dict(total=2),dict(complete=False),dict(has_more=True)]:
            self.assertRaises(ValueError,b._clientmap_schedule,dict(self.jobs,**change),self.c.work,self.c.now)

    def test_conflicting_runs(self):
        row=self.runs['runs'][6]
        backup=row.copy()
        for change in [dict(metadata_json='{"runKind":"manual","runKind":"scheduled"}'),dict(errorCode='other'),
                       dict(metadata_json=[]),dict(automation_id='other'),dict(finished_at=None,status='FAILED'),dict(runKind='manual'),
                       dict(finished_at=self.time(-1)),dict(id='private-run-5'),dict(status='SUCCESS'),dict(success=True)]:
            row.update(change)
            self.convert(True)
            self.assertFalse(self.d.exists())
            row.clear()
            row.update(backup)

    def test_overlap_and_pagination(self):
        self.runs['runs'].append(self.runs['runs'][1].copy())
        self.runs['has_more']=True
        r=self.convert()
        self.assertEqual(r['历史']['重复记录数'],1)
        self.assertFalse(r['历史核对']['历史范围完整'])
        self.assertEqual(r['历史核对']['补跑次数'],2)

    def test_timestamps_and_nullable_status(self):
        row=self.runs['runs'][0]
        row['started_at']=int((self.c.now-timedelta(minutes=570)).timestamp()*1000)
        row['finished_at']=None
        row['success']=None
        self.convert()
        item=b.read(self.d/'H.json')['运行记录'][0]
        self.assertEqual(item['状态'],'未知')
        self.assertEqual(item['errorCode'],'restart_interrupted')
        self.assertNotIn('结束时间',item)

    def test_facts_only(self):
        d=self.convert(files=False)
        self.assertEqual(d['生成文件'],['F.json'])
        self.assertEqual(d['历史核对'],'未提供记录')

    def test_demo_and_protected_locations(self):
        c=self.c
        self.assertTrue(c.cli('clientmap','selftest')['离线通过'])
        demo=c.cli('clientmap','demo','--out',self.d)
        self.assertTrue(demo['虚构示例'])
        self.assertEqual({p.name for p in self.d.iterdir()},{'适配核对.json'})
        c.cli('clientmap','demo','--out',self.state/'demo',reject=True)
        self.assertFalse((self.state/'demo').exists())
