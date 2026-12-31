"""Synthetic assignment, review and retry drills. Only the mock client appends rows."""
import csv
import json
import unittest
from datetime import timedelta

import test_automation as solo
import test_board as manual


class DispatchPlanning(unittest.TestCase):
    def setUp(self):
        self.c = manual.BoardTests()
        self.addCleanup(self.c.doCleanups)
        self.c.setUp()  # An existing task T1 occupies 样例市 and one slot on 甲.

    def draft(self, task, area, priority='P1'):
        return self.c.apply('负责人', 'request', '--task', task, '--area', area,
                            '--text', '核对示例栏目', '--priority', priority)

    def test_priorities_load_capacity_and_region_reservations(self):
        c = self.c
        self.draft('A', '样例县', 'P2')
        self.draft('B', '统筹')
        self.draft('C', '演示区', 'P0')
        self.draft('D', '样例市')
        self.draft('E', '演示区', 'P2')
        before = c.sheet.read_bytes()
        report = c.path()
        plan = c.call('负责人', 'dispatch', '--report', report)
        self.assertEqual([(x['任务号'], x['执行端']) for x in plan['可分发']], [('C', '乙'), ('B', '负责人')])
        self.assertEqual(plan['计划后未结'], {'甲': 1, '乙': 1, '负责人': 1})
        held = {x['任务号']: x['建议'] for x in plan['暂缓']}
        self.assertIn('上限', held['A'])
        self.assertIn('T1', held['D'])
        self.assertIn('C', held['E'])
        with report.open(encoding='utf-8-sig', newline='') as f:
            self.assertEqual(len(list(csv.DictReader(f))), 6)
        named = c.call('负责人', 'dispatch', '--to', '甲,乙', '--capacity', '2')
        self.assertEqual([(x['任务号'], x['执行端']) for x in named['可分发']], [('C', '乙'), ('A', '甲')])
        self.assertIn('统筹仅限负责人', [x['建议'] for x in named['暂缓']])
        self.assertEqual(before, c.sheet.read_bytes())

    def test_only_approved_recipient_and_current_draft_can_be_written(self):
        c = self.c
        task = self.draft('A', '演示县')
        args = ['--to', '乙', *c.head(task), '--assignee', '乙']
        c.reject('甲', 'dispatch', *args, '--human')
        c.reject('负责人', 'dispatch', *args)
        for invalid in (['--to', '甲,乙,丙'], ['--to', '乙,乙'], ['--capacity', '0'],
                        ['--head', c.published['记录号']], ['--assignee', '甲']):
            c.reject('负责人', 'dispatch', *args, '--human', *invalid)
        assigned = c.apply('负责人', 'dispatch', *args, '--human')
        self.assertEqual(assigned['执行端'], '乙')
        c.reject('负责人', 'dispatch', *args, '--human')
        self.assertEqual(c.apply('乙', 'claim')['上一记录'], assigned['记录号'])

    def test_only_owner_may_hold_coordination_tasks(self):
        c = self.c
        self.draft('B', '统筹')
        c.reject('负责人', 'publish', '--task', 'B', '--to', '乙')
        assigned = c.apply('负责人', 'publish', '--task', 'B', '--to', '负责人')
        c.reject('负责人', 'reassign', *c.head(assigned), '--human', '--stopped',
                 '--to', '乙', '--comment', '转交统筹')

    def test_late_receipt_and_expiry_do_not_enable_duplicate_claim_or_takeover(self):
        c = self.c
        c.clock += timedelta(hours=3)
        pending = c.call('负责人', 'dispatch')['在办'][0]
        self.assertEqual(pending['记录号'], c.published['记录号'])
        self.assertIn('回执超时', pending['建议'])
        c.reject('负责人', 'followup', *c.head(c.published), '--human', '--comment', '尝试重发')
        claim = c.apply('甲', 'claim')
        another = self.draft('B', '演示县')
        queued = c.apply('负责人', 'dispatch', *c.head(another), '--to', '甲',
                         '--capacity', '2', '--assignee', '甲', '--human')
        c.reject('甲', 'claim', *c.head(queued))
        c.clock += timedelta(hours=3)
        c.reject('甲', 'claim', *c.head(queued))
        overdue = next(x for x in c.call('负责人', 'dispatch')['在办'] if x['任务号'] == 'T1')
        self.assertEqual(overdue['执行端'], '甲')
        self.assertIn('原端优先恢复', overdue['建议'])
        c.reject('负责人', 'followup', *c.head(claim), '--human', '--comment', '超时')
        swap = [*c.head(claim), '--to', '乙', '--comment', '已核实旧端停止']
        c.reject('负责人', 'reassign', *swap, '--human')
        c.reject('负责人', 'reassign', *swap, '--stopped')
        changed = c.apply('负责人', 'reassign', *swap, '--human', '--stopped')
        self.assertEqual((changed['执行端'], changed['轮次']), ('乙', '2'))


class DispatchWriter(unittest.TestCase):
    def setUp(self):
        self.c = solo.OwnerAutomationTests()
        self.addCleanup(self.c.doCleanups)
        self.c.setUp()

    def delta(self):
        c = self.c
        choice, = c.board('dispatch')['可分发']
        target = c.root / 'assignment.csv'
        proposal = c.board('dispatch', '--human', '--task', choice['任务号'], '--head', choice['记录号'],
                           '--assignee', choice['执行端'], '--out', target)
        self.assertEqual(proposal['差量行数'], 1)
        self.assertEqual(len(solo.batch.board_read(target)), 1)
        return target

    def test_timeout_requires_settling_the_original_write_before_retry(self):
        c = self.c
        delta = self.delta()
        c.auto('prepare', '--delta', delta, *c.window_args(False), reject=True)
        args = ['--delta', delta, '--human']
        grant = c.auto('prepare', *args, *c.window_args(False))
        c.now += timedelta(hours=3)
        blocked = c.board('dispatch')
        self.assertEqual(blocked['在途记录号'], grant['记录号'])
        self.assertFalse(blocked['可分发'])
        c.auto('prepare', *args, *c.window_args(False), reject=True)
        c.auto('resolve', *args, *c.window_args(False), reject=True)
        c.auto('resolve', *args, '--stopped', *c.window_args(False))
        c.now += timedelta(seconds=1)
        sent = c.append(*args)
        self.assertEqual(sent['记录号'], grant['记录号'])
        c.auto('prepare', *args, *c.window_args(False), reject=True)
        self.assertEqual(c.board('show')['任务状态'], {'待领取': 1})
        tick = c.tick()
        c.append('--packet', c.packet(tick, '领取'))
        self.assertTrue(c.auto('resume', '--run', tick['运行号'])['允许开工'])

    def test_old_plan_rejected_when_recipient_load_changes(self):
        c = self.c
        delta = self.delta()
        other = c.root / 'other.csv'
        c.board('publish', '--task', 'OTHER', '--area', '演示县', '--text', '模拟任务',
                '--to', c.actor, '--out', other)
        c.append('--delta', other, '--human')
        c.auto('prepare', '--delta', delta, '--human', *c.window_args(False), reject=True)
        self.assertFalse(c.board('dispatch')['可分发'])

    def followup(self, parent, *extra, reject=False):
        c = self.c
        return c.cli('board', 'followup', '--table-id', c.table, '--sheet', c.sheet,
                     '--task', parent['任务号'], '--head', parent['记录号'],
                     '--comment', '补核附件二', *extra, reject=reject)

    def check_return(self, event):
        c = self.c
        sent = c.deliver(c.claim(), event)
        delta = c.root / 'return.csv'
        self.followup(sent, '--out', delta, reject=True)
        self.followup(sent, '--out', delta, '--human')
        row = c.append('--delta', delta, '--human')
        self.assertEqual((row['状态'], row['轮次'], row['执行端']), ('退回待补', '2', sent['执行端']))
        self.assertEqual(row['证据'], sent['证据'])
        self.assertEqual(row['评语'], '补核附件二')
        self.followup(sent, '--out', c.root / 'retry.csv', '--human', reject=True)

    def test_blocked_returns_to_original_collector(self):
        self.check_return('block')

    def test_review_returns_to_original_collector(self):
        self.check_return('submit')

    def test_accepted_task_creates_one_linked_draft_and_never_reopens(self):
        c = self.c
        sent = c.deliver(c.claim(), 'submit')
        accepted = c.root / 'accept.csv'
        c.board('accept', '--human', '--task', c.task, '--head', sent['记录号'],
                '--comment', '模拟验收', '--out', accepted)
        done = c.append('--delta', accepted, '--human')
        delta = c.root / 'followup.csv'
        self.followup(done, '--human', '--out', delta, reject=True)
        self.followup(done, '--human', '--out', delta, '--evidence', '附件目录第二页')
        c.auto('prepare', '--delta', delta, *c.window_args(False), reject=True)
        child = c.append('--delta', delta, '--human')
        self.assertEqual(json.loads(child['数据']), {'原任务号': c.task, '原通过记录': done['记录号']})
        self.assertEqual(child['状态'], '待发布')
        self.assertNotEqual(child['任务号'], c.task)
        c.now += timedelta(hours=2)
        retry = c.root / 'retry.csv'
        repeat = self.followup(done, '--human', '--out', retry, '--evidence', '再次核对附件目录')
        self.assertEqual((repeat['差量行数'], repeat['补查任务号']), (0, child['任务号']))
        self.assertFalse(retry.exists())
        published = c.append('--delta', self.delta(), '--human')
        self.assertEqual(published['任务号'], child['任务号'])
        self.assertIn('附件目录第二页', published['任务内容'])
        self.assertEqual(c.board('show', '--task', c.task)['当前'], done)
        c.auto('prepare', '--delta', delta, '--human', *c.window_args(False), reject=True)
        self.assertEqual(self.followup(done, '--human', '--out', retry, '--evidence', '新依据')['差量行数'], 0)
