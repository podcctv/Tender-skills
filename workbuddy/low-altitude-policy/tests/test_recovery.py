"""Crash and sleep simulations with the existing CLI and two isolated fake devices."""
import argparse
import json
import unittest
from concurrent.futures import ThreadPoolExecutor
from datetime import timedelta
from pathlib import Path

import test_automation as solo
import test_transport as team


class OwnerRecovery(unittest.TestCase):
    def setUp(self):
        self.client = solo.OwnerAutomationTests()
        self.addCleanup(self.client.doCleanups)
        self.client.setUp()

    def test_expiry_boundary_reuses_packet_and_rejects_previous_run_and_head(self):
        c = self.client
        original = c.claim()
        old = original['任务']
        c.now = solo.batch._board_deadline(old['期限'])
        first = c.tick()
        packet = c.packet(first, '恢复')
        self.assertNotEqual(first['运行号'], original['运行号'])
        for action in ('finish', 'resume', 'heartbeat'):
            c.auto(action, '--run', original['运行号'], reject=True)
        self.assertEqual(c.packet(c.auto('resume', '--run', first['运行号']), '恢复'), packet)
        c.finish(first)
        c.now += timedelta(minutes=10)
        second = c.tick()
        self.assertEqual(c.packet(second, '恢复'), packet)
        row = c.append('--packet', packet)
        self.assertFalse(c.auto('prepare', '--packet', packet, *c.window_args(False))['允许写入'])
        self.assertEqual(row['上一记录'], old['记录号'])
        for field in ('任务号', '地区', '轮次', '执行端', '优先级', '任务内容', '状态'):
            self.assertEqual(row[field], old[field])
        self.assertEqual(row['时间'], old['期限'])
        self.assertEqual(solo.batch._board_deadline(row['期限']) - solo.batch._board_deadline(row['时间']),
                         timedelta(hours=2))
        current = c.auto('resume', '--run', second['运行号'])
        self.assertTrue(current['允许开工'])
        self.assertEqual(current['任务'], row)
        c.auto('queue', '--run', second['运行号'], '--event', 'submit', '--task', c.task,
               '--head', old['记录号'], '--result', '旧提交', '--evidence', '模拟凭证', reject=True)
        c.deliver(current, 'submit')

    def test_two_concurrent_wakeups_create_one_proposal(self):
        c = self.client
        c.claim()
        c.now += timedelta(days=3)
        parser = argparse.ArgumentParser()
        solo.batch.auto_parser(parser.add_subparsers())
        args = parser.parse_args(list(map(str, c.auto_args('tick'))))
        with ThreadPoolExecutor(max_workers=2) as pool:
            replies = list(pool.map(solo.batch.auto_run, [args, args]))
        self.assertTrue(all(r['允许开工'] is False for r in replies))
        self.assertEqual(sum(bool(r.get('运行号')) for r in replies), 1)
        self.assertEqual(sum(bool(r.get('待投递或核对')) for r in replies), 1)
        winner = next(r for r in replies if r.get('运行号'))
        c.append('--packet', c.packet(winner, '恢复'))
        self.assertTrue(c.auto('resume', '--run', winner['运行号'])['允许开工'])

    def test_crash_after_append_before_confirm_never_rewrites_pending_row(self):
        c = self.client
        c.claim()
        c.now += timedelta(hours=4)
        packet = c.packet(c.tick(), '恢复')
        grant = c.auto('prepare', '--packet', packet, *c.window_args(False))
        self.assertTrue(grant['允许写入'])
        with c.sheet.open('ab') as f:
            f.write((grant['数据行'] + '\r\n').encode('utf-8'))
        c.now += timedelta(hours=3)
        halted = c.tick()
        self.assertEqual(halted['在途记录号'], grant['记录号'])
        self.assertFalse(halted['允许开工'])
        self.assertFalse(halted.get('待投递或核对'))
        self.assertFalse(c.auto('confirm', '--packet', packet, *c.window_args(True))['允许写入'])
        another = c.auto('resume', '--run', halted['运行号'])
        fresh = c.append('--packet', c.packet(another, '恢复'))
        self.assertEqual(fresh['上一记录'], grant['记录号'])
        self.assertTrue(c.auto('resume', '--run', halted['运行号'])['允许开工'])
        self.assertEqual(sum(r['记录号'] == grant['记录号'] for r in solo.batch.board_read(c.sheet)), 1)

    def test_expired_claim_cannot_be_extended_using_pending_renewal(self):
        c = self.client
        c.claim()
        c.now += timedelta(hours=1)
        renewal = c.tick()
        packet = c.packet(renewal, '续期')
        c.now += timedelta(minutes=61)  # The proposal itself still has 59 minutes left.
        c.auto('prepare', '--packet', packet, *c.window_args(False), reject=True)
        recovery = c.tick()
        self.assertIn(renewal['新生成'], recovery['失效待核'])
        c.packet(recovery, '恢复')

    def test_pending_result_is_not_promoted_to_submission_after_sleep(self):
        c = self.client
        working = c.claim()
        queued = c.auto('queue', '--run', working['运行号'], '--event', 'submit',
                        '--task', c.task, '--head', working['任务']['记录号'],
                        '--result', '模拟提交', '--evidence', '模拟凭证')
        packet = c.packet(queued, '提交')
        c.now += timedelta(hours=4)
        recovery = c.tick()
        self.assertIn(queued['新生成'], recovery['失效待核'])
        c.append('--packet', c.packet(recovery, '恢复'))
        c.auto('prepare', '--packet', packet, *c.window_args(False), reject=True)
        resumed = c.auto('resume', '--run', recovery['运行号'])
        self.assertTrue(resumed['允许开工'])
        self.assertEqual(resumed['任务']['状态'], '执行中')
        self.assertFalse(resumed['任务']['结果'])

    def assert_waits_for_review(self, event):
        c = self.client
        c.deliver(c.claim(), event)
        c.now += timedelta(days=2)
        before = c.sheet.read_bytes()
        wake = c.tick()
        self.assertFalse(wake['允许开工'])
        self.assertFalse(wake.get('待投递或核对'))
        self.assertEqual(wake['待评判数'], 1)
        self.assertEqual(c.sheet.read_bytes(), before)

    def test_submitted_stays_in_review(self):
        self.assert_waits_for_review('submit')

    def test_blocked_stays_in_review(self):
        self.assert_waits_for_review('block')


class MemberRecovery(unittest.TestCase):
    def setUp(self):
        c = self.client = team.Relay()
        self.addCleanup(c.doCleanups)
        c.setUp()
        claim = c.publish()
        c.send(claim)
        self.claim = c.run_auto(c.worker, 'resume', '--run', claim['运行号'])
        self.assertTrue(self.claim['允许开工'])
        c.clock += timedelta(hours=3)

    def request(self):
        c = self.client
        result = c.run_auto(c.worker, 'tick')
        self.assertFalse(result['允许开工'])
        self.assertEqual([p['动作'] for p in result['待投递或核对']], ['恢复'])
        return result

    def test_member_requires_owner_and_real_readback(self):
        c = self.client
        owner = c.run_auto(c.owner, 'tick')
        self.assertFalse(owner['允许开工'])
        self.assertFalse(owner.get('待投递或核对'))
        first = self.request()
        with self.assertRaises(ValueError):
            c.send(first, uid='different-account')
        c.clock += timedelta(minutes=30)
        second = self.request()
        self.assertEqual(first['待投递或核对'], second['待投递或核对'])
        with self.assertRaises(ValueError):
            c.run_auto(c.worker, 'resume', '--run', first['运行号'])
        c.send(second)
        c.send(second, repeat=True)
        actual = c.run_auto(c.worker, 'resume', '--run', second['运行号'])
        self.assertTrue(actual['允许开工'])
        self.assertEqual(actual['任务']['执行端'], c.person)
        self.assertEqual(actual['任务']['轮次'], self.claim['任务']['轮次'])
        self.assertEqual(actual['任务']['上一记录'], self.claim['任务']['记录号'])
        self.assertEqual(sum(r['动作'] == '恢复' for r in c.rows), 1)

    def test_expired_recovery_packet_replaced_and_never_replayed(self):
        c = self.client
        first = self.request()
        c.clock += timedelta(hours=3)
        with self.assertRaises(ValueError):
            c.send(first)
        second = self.request()
        self.assertNotEqual(first['新生成'], second['新生成'])
        self.assertIn(first['新生成'], second['失效待核'])
        c.send(second)
        with self.assertRaises(ValueError):
            c.send(first)
        self.assertTrue(c.run_auto(c.worker, 'resume', '--run', second['运行号'])['允许开工'])

    def test_reassignment_beats_late_member_recovery(self):
        c = self.client
        request = self.request()
        prev = c.rows[-1]
        boss = c.rows[0]['操作端']
        c.rows.append(team.b._board_event(**dict(prev, 记录号='', 上一记录=prev['记录号'], 动作='改派', 轮次='2',
            操作端=boss, 执行端=boss, 评语='模拟人工核实原端停止', 状态='待领取', 期限='', 时间=c.clock.isoformat())))
        with self.assertRaises(ValueError):
            c.send(request)
        result = c.run_auto(c.worker, 'resume', '--run', request['运行号'])
        self.assertIn(request['新生成'], result['失效待核'])
        self.assertFalse(result['允许开工'])
        self.assertFalse(result.get('待投递或核对'))

    def test_multiple_active_tasks_block_recovery_of_either(self):
        c = self.client
        claim, publish = c.rows[-1], c.rows[-2]
        other = team.b._board_event(**dict(publish, 记录号='', 任务号='A2', 地区='演示省'))
        c.rows.extend([other, team.b._board_event(**dict(claim, 记录号='', 任务号='A2', 地区='演示省',
                                                        上一记录=other['记录号']))])
        try:
            result = c.run_auto(c.worker, 'tick')
        except ValueError as exc:
            self.assertRegex(str(exc), '多|唯一|冲突|一项')
        else:
            self.assertFalse(result['允许开工'])
            self.assertFalse(result.get('待投递或核对'))

    def test_rehashed_invalid_rows_still_fail_ledger_validation(self):
        c = self.client
        request = self.request()
        row = team.b.read(Path(request['待投递或核对'][0]['文件']))['行']
        info = json.loads(row['数据'])
        self.assertEqual(info['节点'], team.b._board_state(c.rows, c.table)['人员'][c.person])
        other_node = json.loads(c.rows[0]['数据'])['节点']
        old = self.claim['任务']
        early = team.b._board_deadline(old['期限']) - timedelta(seconds=1)
        for patch in (dict(数据=dict(info, 节点=other_node)),
                      dict(时间=early.isoformat(), 期限=(early + timedelta(hours=2)).isoformat()),
                      dict(轮次='2'), dict(执行端=c.rows[0]['操作端']),
                      dict(期限=(c.clock + timedelta(hours=3)).isoformat())):
            changed = team.b._board_event(**dict(row, 记录号='', **patch))
            with self.subTest(changes=patch), self.assertRaises(ValueError):
                team.b._board_state(c.rows + [changed], c.table)


if __name__ == '__main__':
    unittest.main()
