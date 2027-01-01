"""Read-only archive diagnostics on synthetic client profiles and local files."""
import json
import unittest
import test_automation
import test_checkup
import test_clientmap
import test_teams

b=test_automation.batch


class DepotTests(unittest.TestCase):
    def fixture(self):
        fixture=test_clientmap.ClientMap()
        self.addCleanup(fixture.doCleanups)
        fixture.setUp()
        fixture.plan['status']='PAUSED'
        return fixture

    def inspect(self,f,history=True,*extra):
        c=f.c
        args=['checkup','--workspace',c.work,'--sheet',c.sheet,'--facts',f.d/'F.json',
              '--schedule',f.d/'J.json']
        if history:args+=['--history',f.d/'H.json']
        before=test_checkup.files(c.root)
        view=c.cli(*args,*extra)
        self.assertEqual(test_checkup.files(c.root),before)
        self.assertFalse(view['允许开工'])
        self.assertFalse(view['允许直接写总表'])
        self.assertFalse(view['总表已更改'])
        self.assertFalse(view['资料入库']['直接写入许可'])
        for part in (str(c.work),f.plan['prompt'],'private-run','private-job','sample-owner'):
            self.assertNotIn(part,json.dumps(view,ensure_ascii=False))
        return view

    def test_paused_plan_preserves_history_without_enabling(self):
        f=self.fixture()
        result=f.convert()
        self.assertTrue(result['计划暂停'])
        self.assertFalse(result['计划核对']['已核实'])
        self.assertEqual(result['计划核对']['差异列表'],[dict(计划序号=1,字段='启用')])
        self.assertEqual(result['计划']['启用数'],0)
        self.assertEqual(result['计划']['暂停数'],2)
        self.assertIn('H.json',result['生成文件'])
        self.assertFalse(b.read(f.d/'J.json')['任务'][0]['启用'])
        view=self.inspect(f)
        self.assertEqual(view['总表调度']['本轮可建议数'],0)
        self.assertFalse(view['总表调度']['允许自动派单'])
        self.assertIn('原计划暂停',view['总表调度']['暂缓条件'])
        self.assertTrue(view['计划暂停'])
        self.assertIn('已暂停',view['定时计划'])
        self.assertEqual(view['计划核对'],result['计划核对'])
        self.assertEqual(view['运行记录'],result['历史核对'])
        self.assertEqual(view['运行记录']['补跑次数'],2)
        self.assertEqual(view['运行记录']['定时次数'],7)
        self.assertTrue(view['运行记录']['已见定时成功'])
        self.assertIn('暂停',''.join(view['资料入库']['待处理']))
        self.assertIsNone(view['资料入库']['新增总表行'])
        self.assertIsNone(view['资料入库']['新增原件登记行'])
        again=self.inspect(f,True,'--previous',f.c.sheet)
        self.assertEqual(again['资料入库']['新增总表行'],0)
        self.assertEqual(again['资料入库']['新增原件登记行'],0)

    def test_paused_without_next_run_and_no_history_passed(self):
        f=self.fixture()
        del f.plan['next_run_at']
        self.assertTrue(f.convert()['计划暂停'])
        view=self.inspect(f,False)
        self.assertTrue(view['计划暂停'])
        self.assertEqual(view['运行记录'],'未核实')

    def test_paused_prompt_mismatch_is_not_a_verified_pause(self):
        f=self.fixture()
        f.plan['prompt']+=' '
        result=f.convert()
        self.assertFalse(result.get('计划暂停'))
        self.assertFalse(result['计划核对']['提示词逐字一致'])
        self.assertFalse((f.d/'H.json').exists())
        view=self.inspect(f,False)
        self.assertFalse(view.get('计划暂停'))
        self.assertIn('提示词',view['定时计划'])

    def test_extra_plan_or_duplicate_name_blocks_pause_match(self):
        for name in ('','-副本'):
            with self.subTest(name=name):
                f=self.fixture()
                f.jobs['automations'].append(dict(f.plan,id='extra',name=f.plan['name']+name))
                result=f.convert()
                self.assertFalse(result.get('计划暂停'))
                self.assertFalse((f.d/'H.json').exists())
                self.assertFalse(self.inspect(f,False).get('计划暂停'))
                f.doCleanups()

    def test_paused_history_from_other_plan_rejected(self):
        f=self.fixture()
        f.runs['runs'][0]['automation_id']='other'
        f.convert(True)
        self.assertFalse(f.d.exists())

    def test_verified_prefix_separates_activity_from_archives(self):
        rows=[dict(类型='原件',演练=i) for i in range(2)]
        base=b._stable_prefix(rows)
        for i in range(37):
            rows.append(dict(类型='异常' if i<30 else '任务',动作='记录' if i<30 else '续期',
                             记录号='E'+b._fp(['fixture',i])[:32],数据=json.dumps(dict(明细=[dict(类别='报错')]))))
        result=dict(索引记录数=2,计划暂停=True,本人在办数=1,
                    本机巡检=dict(断点='未通过或正在变化',归档候选=dict(包含采购专项=False)))
        delta=b._stable_delta(rows,base)
        self.assertEqual(delta['分类行数'],{'异常':30,'任务':7})
        self.assertEqual(sum(r.get('动作')=='续期' for r in rows),7)
        summary=b._depot_status(result,rows,delta)
        self.assertEqual((summary['新增总表行'],summary['新增异常行'],summary['新增原件登记行']),(37,30,0))
        self.assertEqual((summary['总表原件历史行'],summary['已登记索引数']),(2,2))
        self.assertEqual(summary['新增续期行'],7)
        self.assertIsNone(summary['实时实物数'])
        self.assertFalse(summary['直接写入许可'])
        for k in ('暂停','Q-E06','evidencecare'):
            self.assertIn(k,''.join(summary['待处理']))
        for absent in (None,b._stable_delta(rows,None),b._stable_delta(rows[1:],base),
                       dict(已核前缀=False,新增行数=37,分类行数={'原件':9})):
            unknown=b._depot_status(result,rows,absent)
            for k in ('新增总表行','新增异常行','新增原件登记行','实时实物数'):
                self.assertIsNone(unknown[k])
        rows.append(dict(类型='原件',记录号='E'+b._fp('fixture')[:32]))
        self.assertEqual(b._depot_status(result,rows,b._stable_delta(rows,base))['新增原件登记行'],1)

    def test_local_candidates_are_not_confirmed_uploads(self):
        t=test_teams.TeamTests()
        self.addCleanup(t.doCleanups)
        t.setUp()
        region=t.version['发文地区']
        plan=dict(地区与检索组=[dict(地区=region,检索组='Q-B02'),dict(地区='其他地区',检索组='Q-E06')])
        data=dict(文件版本=[t.version,dict(t.version,版本号='V2',公开归档=False)],
                  附件=[t.attachment,dict(t.attachment,附件号='A2',公开归档=False)])
        state=dict(索引头={})
        before=test_checkup.files(t.base)
        preview=b._depot_local(t.base,plan,data,region,state)
        self.assertFalse(preview['包含采购专项'])
        self.assertEqual(preview['待查重编号'],['V1','A1'])
        self.assertEqual(preview['未批准公开数'],2)
        self.assertEqual(preview['资格未过或复用数'],2)
        self.assertIsNone(preview['上次未入索引数'])
        self.assertIsNone(preview['上次上传恢复数'])
        plan['地区与检索组'].append(dict(地区=region,检索组='Q-E06'))
        for k in ('摘要值','封装摘要','源摘要'):
            state['索引头']['demo']=dict(数据=json.dumps(dict(文件={k:t.version['摘要值']})))
            known=dict(未入索引=[],上传恢复=[{}])
            info=b._depot_local(t.base,plan,data,region,state,known)
            self.assertTrue(info['包含采购专项'])
            self.assertEqual((info['索引同摘要数'],info['需查重新件数']),(1,1))
            self.assertEqual(info['待查重编号'],['A1'])
            self.assertEqual((info['上次未入索引数'],info['上次上传恢复数']),(0,1))
            self.assertNotIn(t.url,json.dumps(info))
        self.assertEqual(before,test_checkup.files(t.base))
