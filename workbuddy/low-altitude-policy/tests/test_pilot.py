"""Accelerated pilot using a disposable automation journal and simulated client reads."""
from datetime import timedelta
import json
import unittest
import test_newdoc

b=test_newdoc.b


class Pilot(unittest.TestCase):
    cmd=test_newdoc.NewPolicy.cmd
    find=test_newdoc.NewPolicy.find

    def setUp(self):
        test_newdoc.NewPolicy.setUp(self)
        self.stop()
        self.plan=dict(self.c.auto('plan','--cadence','hourly')['计划'][0],任务标识='demo-plan',启用=False)
        self.j,self.his,self.t=[self.c.root/p for p in ('j.json','h.json','u.json')]
        self.begin=self.c.now
        self.args=(*test_newdoc.NewPolicy.args,'--hours','24','--pilot-schedule',self.j)
        self.events=[]
        self.usage=[]
        self.save()

    def save(self):
        stamp=self.c.now.isoformat()
        for p,o in ((self.j,dict(清单完整=True,任务=[self.plan])),
                    (self.his,dict(清单完整=True,统计开始=self.begin.isoformat(),统计结束=stamp,
                                   总条数=len(self.events),hasMore=False,运行记录=self.events)),
                    (self.t,dict(来源='客户端运行用量',用量记录=self.usage))):
            p.write_text(json.dumps(dict(o,读取时间=stamp)),encoding='utf-8')

    def launch(self,budget=0):
        args=(*self.args,'--token-budget',str(budget))
        preview=self.cmd('preview',*args)
        self.assertTrue(preview['可签发'] and not preview['原计划启用'])
        self.cmd('stage','--human','--out',self.h.delta,'--expect',preview['清单号'],*args)
        self.approval=self.f.send('--delta',self.h.delta,'--human')
        self.assertIn('C3-',self.approval['数据'])
        self.h.intake=self.cmd
        self.plan['启用']=True
        self.c.now+=timedelta(seconds=10)
        self.event()

    def event(self,source='定时'):
        self.events.append(dict(任务标识='demo-plan',运行标识='demo-r'+str(len(self.events)),
                                开始时间=self.c.now.isoformat(),触发来源=source,状态='执行中'))
        self.save()

    def tick(self,*extra):
        return self.c.auto('tick','--pilot','--schedule',self.j,'--history',self.his,*extra)

    def open(self):
        view=self.tick()
        self.assertIn('运行号',view,view)
        self.f.run=view['运行号']
        self.f.local=[*self.f.job,'--run',self.f.run]
        self.assertTrue(view['允许开工'],view)
        return view

    def stop(self):
        result=self.c.auto('finish','--run',self.f.run,'--pause-reason','用户暂停')
        self.assertTrue(result['已结束'])
        for entry in result.get('异常待投递',[]):
            self.f.send('--packet',entry['文件'])

    def finish(self):
        self.stop()
        self.c.now+=timedelta(seconds=1)
        last=self.events[-1]
        last.update(结束时间=self.c.now.isoformat(),状态='成功')
        self.usage.append({k:last[k] for k in ('任务标识','运行标识','开始时间')}|dict(总量=100))
        self.save()

    def day(self,*extra,**kw):
        return self.cmd('day','--schedule',self.j,'--history',self.his,'--usage',self.t,*extra,**kw)

    def test_bound_trial(self):
        self.args+=('--restore-paused',)
        self.launch()
        self.assertTrue(self.c.auto('tick')['跳过试点'])
        self.plan['启用']=False
        self.save()
        self.assertTrue(self.tick()['跳过试点'])
        self.plan['启用']=True
        for obj,key,bad in ((self.plan,'任务标识','replacement'),(self.plan,'提示词','changed'),
                            (self.events[0],'触发来源','手动'),(self.events[0],'触发来源','未知')):
            old=obj[key]
            obj[key]=bad
            self.save()
            self.assertTrue(self.tick()['跳过试点'])
            obj[key]=old
        self.save()
        self.assertEqual(self.open()['试点启动']['第几小时'],1)
        outcome=self.find()
        self.batch.roundtrip(outcome['新件版本'])
        self.finish()
        today=self.day()
        self.assertEqual(today['成效']['新件真实入库率']['比率'],1)
        self.assertEqual(today['成效']['有效采集率']['比率'],1)
        self.assertIsNone(today['成效']['重复异常率']['比率'])
        self.assertEqual(today['运行']['Token']['总量'],100)
        self.assertEqual(today['本机']['已结束窗口'],1)
        self.assertFalse(today['单位用量']['整窗用量已核'])
        self.c.now=self.begin+timedelta(hours=24)
        self.save()
        dst=self.c.root/'private-day'
        d=self.day('--out',dst)
        self.assertEqual(d['单位用量']['每件真实入库Token'],100)
        self.assertEqual(d['运行']['可判定未见定时小时数'],23)
        self.assertEqual(b.read(dst/'试点复盘.json')['成效'],d['成效'])
        self.assertNotIn('demo-plan',(dst/'试点复盘.md').read_text(encoding='utf8'))
        self.day('--out',dst,reject=True)
        self.day('--out',self.folder/'output',reject=True)
        self.event()
        stopped=self.tick()
        self.assertTrue(stopped['指令已到期'] and stopped['建议恢复原暂停'])
        self.assertTrue(self.day()['已授权到期恢复暂停'])

    def test_same_slot_budget_and_history(self):
        self.launch(100)
        self.assertEqual(self.open()['试点启动']['用量判断'],'首次运行')
        self.finish()
        self.event('补跑')
        self.assertIn('重复',self.tick()['状态'])
        self.events.pop()
        self.c.now+=timedelta(hours=1)
        self.event('补跑')
        v=self.tick();self.assertEqual(v.get('用量判断'),'用量待核',v)
        self.assertEqual(self.tick('--usage',self.t)['用量判断'],'达到用量阈值')
        self.events.pop(0)
        self.save()
        self.assertTrue(self.tick()['跳过试点'])

    def test_boundary_and_selftest(self):
        self.assertTrue(self.c.cli('cycle','daytest')['离线通过'])
        for args in (('--hours','25'),('--token-budget','-1'),('--new-limit','0')):
            self.cmd('preview',*self.args,*args,reject=True)
        self.launch()
        self.c.now+=timedelta(seconds=181)
        self.assertTrue(self.tick()['跳过试点'])
        self.save()
        self.assertEqual(self.day()['本机']['进入本机窗口'],0)


    def test_legacy_observation_grants_nothing(self):
        args=(*test_newdoc.NewPolicy.args,'--hours','4')
        h=self.cmd('preview',*args)
        self.cmd('stage','--human','--out',self.h.delta,'--expect',h['清单号'],*args)
        self.f.send('--delta',self.h.delta,'--human')
        self.assertFalse(self.day()['试点已签发'])
        self.assertTrue(self.tick()['跳过试点'])
        self.assertFalse(self.day()['单位用量']['整窗用量已核'])

    def test_hourly_24_slots_clock_change_crash_and_quota(self):
        self.launch()
        self.open()
        self.find()
        # Interrupted before sending. Let the lease expire without changing the journal.
        self.events[0].update(状态='失败',结束时间=self.c.now.isoformat(),errorCode='restart_interrupted')
        self.c.now=self.begin+timedelta(hours=1,seconds=7)
        self.event('补跑')
        self.assertEqual(self.open()['试点启动']['触发来源'],'补跑')
        self.assertEqual(self.cmd('next')['动作'],'归档')
        self.batch.roundtrip(self.cmd('next')['下一件'])
        self.finish()
        baseline=self.c.sheet.read_bytes()
        for slot in range(2,24):
            self.c.now=self.begin+timedelta(hours=slot,seconds=7)
            self.event()
            answer=self.tick()
            self.assertEqual(answer['试点启动']['第几小时'],slot+1)
            self.assertFalse(answer['允许开工'] or answer.get('新生成'))
            self.f.run=answer['运行号']
            self.finish()
            self.assertEqual(baseline,self.c.sheet.read_bytes())
        self.c.now=self.begin+timedelta(hours=24)
        self.save()
        day=self.day()
        self.assertEqual(day['运行']['定时成功覆盖小时数'],22)
        self.assertEqual(day['本机']['进入本机窗口'],24)
        self.assertEqual(day['本机']['未见结束回执'],1)
        self.assertIsNone(day['单位用量']['每件真实入库Token'])
        self.assertEqual(len(self.f.remote),1)

    def test_reconcile_after_corrupt_telemetry(self):
        self.launch(500)
        self.open()
        self.find()
        self.batch.send_one(self.cmd('next')['下一件'])
        self.finish()
        self.c.now+=timedelta(hours=1)
        self.event()
        self.t.write_text('broken',encoding='utf8')
        restricted=self.tick('--usage',self.t)
        self.assertEqual(restricted['试点启动']['模式'],'仅对账')
        self.assertTrue(restricted['允许开工'])
        self.f.run=restricted['运行号']
        self.f.local=[*self.f.job,'--run',self.f.run]
        self.assertEqual(self.cmd('next')['动作'],'核对原票')
        self.cmd('take',reject=True)
        self.assertEqual(len(self.f.remote),1)

    def test_corrupt_history_and_conflicting_schedule(self):
        self.launch()
        self.plan['status']='PAUSED'
        self.save()
        self.assertTrue(self.tick()['跳过试点'])
        self.plan.pop('status')
        self.save()
        j=b.read(self.j)
        j['hasMore']=True
        self.j.write_text(json.dumps(j),encoding='utf-8')
        self.assertTrue(self.tick()['跳过试点'])
        self.save()
        row=self.events[0]
        self.events.append(dict(row,触发来源='补跑'))
        self.save()
        self.assertTrue(self.tick()['跳过试点'])
        self.events.pop()
        self.save()
        self.assertEqual(self.open()['试点启动']['触发来源'],'定时')
        self.finish()
        self.c.now=self.begin+timedelta(days=1)
        row['触发来源']='手动'
        self.save()
        self.assertFalse(self.day()['单位用量']['整窗用量已核'])
        nohistory=self.cmd('day','--schedule',self.j)
        self.assertIsNone(nohistory['运行']['定时次数'])
        self.assertIsNone(nohistory['运行']['Token']['总量'])

    def test_real_zero_is_not_missing(self):
        self.launch(1)
        self.open()
        self.finish()
        self.usage[0]['总量']=0
        self.c.now+=timedelta(minutes=61)
        self.event()
        v=self.tick('--usage',self.t)
        self.assertEqual(v['试点启动']['用量判断'],'上期用量已核')
        self.assertEqual(v['试点启动']['模式'],'按指令')

    def test_keep_enabled_plan_and_avoid_reapproval(self):
        self.plan['启用']=True
        self.save()
        self.cmd('preview',*self.args,'--restore-paused',reject=True)
        self.plan['启用']=False
        self.save()
        self.launch()
        self.c.now=self.begin+timedelta(hours=24)
        self.events.clear()
        self.event()
        stopped=self.tick()
        self.assertTrue(stopped['指令已到期'])
        self.assertFalse(stopped['建议恢复原暂停'])
        self.assertNotIn('运行号',stopped)
