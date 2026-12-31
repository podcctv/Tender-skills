"""Offline schedule diagnostics against fabricated, isolated client observations."""
from datetime import timedelta
import hashlib
import json
import unittest

import test_checkup as fixture


class HistoryStability(unittest.TestCase):
    def setUp(self):
        self.fx = fixture.Checkup()
        self.addCleanup(self.fx.doCleanups)
        self.fx.setUp()
        self.c = self.fx.c
        self.args = self.fx.clocks()
        self.j = self.args[1]
        self.h = self.args[3]

    def clock(self, offset):
        return (self.c.now - timedelta(minutes=offset)).isoformat()

    def run_at(self, offset, state='失败', kind='scheduled', plan='demo-id', **extra):
        row = dict(任务标识=plan, 运行标识='hidden-run-' + str(offset), runKind=kind, 状态=state,
                   开始时间=self.clock(offset))
        if state in ('成功', '失败', '取消'):
            row['结束时间'] = row['开始时间']
        row.update(extra)
        return row

    def history(self, rows, **edits):
        data = dict(读取时间=self.clock(0), 运行记录=rows, 总条数=len(rows), 清单完整=True,
                    统计开始=self.clock(600), 统计结束=self.clock(0))
        self.h.write_text(json.dumps({**data, **edits}), encoding='utf-8')
        return self.fx.check(*self.args)['运行记录']

    def test_rate_limit_survives_catch_up_and_manual(self):
        rows = [self.run_at(68, errorCode='automation-rate-limited'),
                self.run_at(3, '成功', 'manual'), self.run_at(8, 错误码='automation-rate-limited'),
                self.run_at(20, '成功', 'missed'), self.run_at(128, '成功'),
                self.run_at(188, 错误码='restart_interrupted')]
        r = self.history(rows)
        self.assertTrue(r['已见定时成功'])
        self.assertEqual((r['定时次数'],r['手动次数'],r['补跑次数']), (4,1,1))
        self.assertEqual(r['最近定时状态'], '失败')
        self.assertEqual(r['最近定时错误码'], 'automation-rate-limited')
        self.assertEqual(r['最近定时成功开始'], self.clock(128))
        self.assertEqual(r['最近定时失败开始'], self.clock(8))
        self.assertEqual(r['最近定时结束'], self.clock(8))
        self.assertEqual((r['连续定时限流次数'], r['连续定时失败次数']), (2,2))
        self.assertEqual((r['定时同秒失败次数'], r['定时失败次数']), (3,3))
        self.assertTrue(r['历史范围完整'])
        self.assertIn('勿频繁重试',r['恢复提示'])
        self.assertEqual(r['按计划'][0]['定时限流次数'], 2)
        after = self.history([*rows,self.run_at(1,'成功')])
        self.assertEqual((after['连续定时失败次数'],after['连续定时限流次数']), (0,0))
        self.assertEqual(after['最近定时限流开始'],self.clock(8))
        self.assertIsNone(after['最近定时错误码'])

    def test_only_structured_error_code(self):
        rows=[self.run_at(2,error={'code':'restart_interrupted','message':'do not export'}),
              self.run_at(70,error='client said automation-rate-limited; private details'),
              self.run_at(80,error_code='sensitive-text'),
              self.run_at(90,error={'code':'automation-rate-limited'})]
        r=self.history(rows)
        self.assertEqual(r['定时限流次数'],1)
        self.assertEqual(r['最近定时错误码'],'restart_interrupted')
        self.assertEqual((r['连续定时失败次数'],r['连续定时限流次数']),(4,0))
        self.assertIn('重启中断',r['恢复提示'])
        for secret in ('hidden-run-', 'demo-id', 'do not export', 'private details', 'sensitive-text'):
            self.assertNotIn(secret,json.dumps(r))

    def test_incomplete_history_cannot_claim_complete(self):
        rows=[self.run_at(5),self.run_at(155,'成功')]
        for edits in [dict(清单完整=False),dict(总条数=1),dict(hasMore=True),dict(分页完整=False)]:
            r=self.history(rows,**edits)
            self.assertFalse(r['历史范围完整'])
            self.assertIn('未确认',r['范围说明'])
            self.assertEqual(r['定时长间隔数'],1)
        self.h.write_text(json.dumps(dict(读取时间=self.clock(0),运行记录=rows)),encoding='utf-8')
        self.assertFalse(self.fx.check(*self.args)['运行记录']['历史范围完整'])

    def test_conflicting_history_cannot_qualify(self):
        for rows in ([self.run_at(5,触发来源='手动')],
                     [self.run_at(5,success=True)],
                     [self.run_at(5,错误码='automation-rate-limited',errorCode='restart_interrupted')],
                     [self.run_at(5,'成功',errorCode='automation-rate-limited')],
                     [self.run_at(5),self.run_at(6,运行标识='hidden-run-5')],
                     [self.run_at(5),self.run_at(6,开始时间=self.clock(5),结束时间=self.clock(5))],
                     [self.run_at(601)], [self.run_at(1,结束时间=self.clock(-2))]):
            self.assertIn('未确认',self.history(rows))

    def test_mixed_language_and_running(self):
        rows=[self.run_at(2,'执行中',触发来源='定时'),self.run_at(20,error='automation-rate-limited'),
              self.run_at(10,'成功','manual',触发来源='手动'),self.run_at(55,'未知','other')]
        r=self.history(rows)
        self.assertEqual(r['最近定时状态'],'执行中')
        self.assertEqual((r['连续定时失败次数'],r['连续定时限流次数']),(0,0))
        self.assertEqual((r['手动次数'],r['来源不明次数']),(1,1))
        self.assertEqual(r['最近定时失败开始'],self.clock(20))
        self.assertIsNone(r['最近定时结束'])

    def test_prompt_is_not_normalized_or_exported(self):
        before=self.fx.check(*self.args)
        self.assertTrue(before['计划核对']['提示词逐字一致'])
        self.assertTrue(before['计划核对']['已核实'])
        data=fixture.b.read(self.j)
        plan=data['任务'][0]
        original=plan['提示词']
        for text,pos in [(original+' ',len(original)+1), ('secret-data '+original,1),
                         (original[:6],7)]:
            plan['提示词']=text
            self.j.write_text(json.dumps(data),encoding='utf-8')
            out=self.fx.check(*self.args)
            details=out['计划核对']
            self.assertFalse(details['已核实'])
            self.assertFalse(details['提示词逐字一致'])
            self.assertEqual(out['运行记录'],'未核实')
            self.assertIn('原始提示词',out['定时计划'])
            diff,=details['差异列表']
            self.assertEqual(diff['首个差异位置'],pos)
            self.assertEqual(diff['实读摘要'],hashlib.sha256(text.encode()).hexdigest())
            self.assertNotIn(original,json.dumps(out,ensure_ascii=False))
            self.assertNotIn('secret-data',json.dumps(out))

    def test_renamed_or_duplicate_plan_has_no_comparison(self):
        data=fixture.b.read(self.j)
        data['任务'][0]['名称']='not-a-real-name'
        self.j.write_text(json.dumps(data),encoding='utf-8')
        out=self.fx.check(*self.args)
        self.assertFalse(out['计划核对']['已核实'])
        self.assertIsNone(out['计划核对']['提示词逐字一致'])
        self.assertEqual(out['运行记录'],'未核实')

    def test_two_triggers_evaluated_separately(self):
        self.args.extend(['--cadence','staggered'])
        plans=self.c.auto('plan','--cadence','staggered')['计划']
        for i,plan in enumerate(plans):
            plan.update(任务标识='private-plan-'+str(i),下一次运行时间=self.clock(-60+i*30))
        self.j.write_text(json.dumps(dict(读取时间=self.clock(0),清单完整=True,任务=plans)),encoding='utf-8')
        rows=[self.run_at(5,plan='private-plan-0',errorCode='automation-rate-limited'),
              self.run_at(35,'成功',plan='private-plan-1'),self.run_at(65,plan='private-plan-0',错误码='automation-rate-limited')]
        r=self.history(rows)
        self.assertEqual([p['连续定时限流次数'] for p in r['按计划']],[2,0])
        self.assertEqual(r['连续定时限流次数'],1)
        self.assertNotIn('private-plan-',json.dumps(r))
