"""Synthetic local scheduler observations. No WorkBuddy or system scheduler writes."""
import json
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

import test_autobind as fixture
import test_transport as transport


batch = fixture.batch


class ScheduleCadence(unittest.TestCase):
    def setUp(self):
        # Cross midnight and a year boundary to exercise actual dated triggers.
        self.now = datetime(2030, 12, 31, 23, 47, tzinfo=timezone(timedelta(hours=8)))
        clock = patch.object(batch, '_board_time', return_value=self.now)
        clock.start()
        self.addCleanup(clock.stop)
        self.fx = fixture.AutoBindTests('test_schedule_verification')
        self.addCleanup(self.fx.doCleanups)
        self.fx.setUp()
        self.a = self.fx.a

    def bind(self, owner=True, solo=True):
        if owner:
            self.fx.init(self.fx.node)
            self.fx.data['可追加'] = True
            if solo:
                for key in ('收件目录', '收件目录标识', '收件目录唯一', '可投递'):
                    self.fx.data.pop(key)
            self.fx.facts()
        batch.auto_binding(self.a)
        self.a.action = 'plan'
        native = batch.auto_binding(self.a)
        self.assertEqual(native['周期分钟'], 30)
        self.base_name = native['名称']
        self.base_prompt = native['提示词']

    def plan(self, cadence):
        self.a.action = 'plan'
        self.a.cadence = cadence
        result = batch.auto_binding(self.a)
        self.assertEqual(result, batch.auto_binding(self.a))
        self.assertFalse(self.a.schedule.exists())
        entries = result['计划']
        self.assertEqual(len(entries), 2 if cadence == 'staggered' else 1)
        jobs = []
        for i, item in enumerate(entries):
            self.assertEqual(item['名称'], self.base_name + ('-半点' if i else ''))
            self.assertEqual(item['周期分钟'], 60)
            self.assertEqual(item['类型'], '本地')
            self.assertIs(item['启用'], True)
            self.assertEqual(item['工作空间'], str(self.fx.work))
            self.assertIn('batch.py auto tick', item['提示词'])
            if cadence == 'staggered':
                self.assertEqual(item['分钟锚点'], 30 * i)
            next_time = self.now + timedelta(minutes=13 + 30 * i)
            jobs.append(dict(item, 任务标识='job-' + str(i), 下一次运行时间=next_time.isoformat()))
        return jobs

    def verify(self, jobs, action='scheduled', **changes):
        self.a.action = action
        observed = dict(任务=jobs, 读取时间=self.now.isoformat(), 清单完整=True)
        observed.update(changes)
        self.a.schedule.write_text(json.dumps(observed), encoding='utf-8')
        return batch.auto_binding(self.a)

    def test_hourly_owner_reports_actual_interval(self):
        self.bind()
        jobs = self.plan('hourly')
        receipt = self.verify(jobs)
        self.assertEqual(receipt['周期分钟'], 60)
        self.assertEqual(receipt['任务标识列表'], ['job-0'])
        self.assertFalse(receipt['满足半小时'])
        self.assertFalse(receipt['已验证实际执行'])
        with self.assertRaises(ValueError):
            self.verify([dict(jobs[0], 周期分钟=30)])
        with self.assertRaises(ValueError):
            self.verify([dict(jobs[0], 下一次运行时间=self.now.isoformat())])
        with self.assertRaises(ValueError):
            self.verify([*jobs, dict(jobs[0], 名称=self.base_name + '-半点', 任务标识='extra')])

    def check_hourly_team(self, owner):
        self.bind(owner=owner, solo=False)
        jobs = self.plan('hourly')
        self.assertEqual(jobs[0]['提示词'], self.base_prompt)
        self.assertIn('负责人兼采集' if owner else '禁止直接改写总表', self.base_prompt)
        self.assertEqual(self.verify(jobs, 'reconcile')['待创建'], [])
        receipt = self.verify(jobs)
        self.assertEqual(receipt['周期分钟'], 60)
        self.assertFalse(receipt['满足半小时'])
        self.assertFalse(receipt['已验证实际执行'])
        with self.assertRaises(ValueError):
            self.verify([dict(jobs[0], 启用=False)], 'reconcile')

    def test_explicit_hourly_collector_keeps_original_duties(self):
        self.check_hourly_team(False)

    def test_explicit_hourly_multiuser_owner_reuses_original_plan(self):
        self.check_hourly_team(True)

    def test_collector_can_use_staggered_pair(self):
        self.bind(owner=False)
        jobs = self.plan('staggered')
        self.assertTrue(all('仅采集' in j['提示词'] for j in jobs))
        self.assertEqual(self.verify(jobs)['周期分钟'], 30)

    def test_staggered_pair_with_unrelated_jobs_in_any_order(self):
        self.bind()
        first, second = self.plan('staggered')
        unrelated = dict(名称='其他定时任务', 任务标识='another', 提示词='无关内容', 启用=False)
        receipt = self.verify([second, unrelated, first])
        self.assertEqual(receipt['周期分钟'], 30)
        self.assertCountEqual(receipt['任务标识列表'], ['job-0', 'job-1'])
        self.assertTrue(receipt['满足半小时'])
        self.assertFalse(receipt['已验证实际执行'])

    def test_reconcile_only_missing_trigger_without_recreating_the_pair(self):
        self.bind()
        first, second = self.plan('staggered')
        other = dict(名称='另一个计划', 任务标识='third', 提示词='无关内容', 启用=True)
        for existing, missing in (([], [0, 30]), ([first], [30]), ([second], [0]),
                                  ([second, first], [])):
            with self.subTest(missing=missing):
                args = [other, *existing]
                result = self.verify(args, action='reconcile')
                self.assertEqual([j['分钟锚点'] for j in result['待创建']], missing)
                self.assertCountEqual(result['已匹配标识'], [j['任务标识'] for j in existing])
                self.assertEqual(result, self.verify(args, action='reconcile'))
        for existing in ([dict(first, 启用=False)], [dict(first, 分钟锚点=30)],
                         [dict(second, 提示词='其他指令')], [first, dict(first, 任务标识='third')]):
            with self.assertRaises(ValueError):
                self.verify(existing, action='reconcile')
        with self.assertRaises(ValueError):
            self.verify([], action='reconcile', 清单完整=False)

    def test_reverse_trigger_order_and_utc_readback(self):
        self.bind()
        first, second = self.plan('staggered')
        with patch.object(batch, '_board_time', return_value=self.now + timedelta(minutes=20)):
            self.fx.facts(读取时间=batch._board_time().isoformat())
            first['下一次运行时间'] = '2030-12-31T17:00:00Z'
            second['下一次运行时间'] = '2030-12-31T16:30:00Z'
            receipt = self.verify([first, second], 读取时间=batch._board_time().isoformat())
            self.assertEqual(receipt['下次运行时间'],
                             ['2031-01-01T00:30:00+08:00', '2031-01-01T01:00:00+08:00'])

    def test_staggered_pair_cannot_be_missing_duplicated_or_paused(self):
        self.bind()
        first, second = self.plan('staggered')
        for jobs in ([], [first], [second], [first, first],
                     [first, dict(first, 任务标识='different')],
                     [first, dict(second, 任务标识=first['任务标识'])],
                     [first, second, dict(second, 任务标识='extra', 启用=False)],
                     [dict(first, 启用=False), second]):
            with self.subTest(jobs=[j['任务标识'] for j in jobs]), self.assertRaises(ValueError):
                self.verify(jobs)
        with self.assertRaises(ValueError):
            self.verify([first, second], 清单完整=False)

    def test_wrong_configuration_or_trigger_times_fail_closed(self):
        self.bind()
        first, second = self.plan('staggered')
        for key, value in (('周期分钟', 30), ('分钟锚点', 0), ('类型', '云端'), ('启用', False),
                           ('提示词', '不同任务'), ('工作空间', str(self.fx.root)),
                           ('下一次运行时间', first['下一次运行时间']),
                           ('下一次运行时间', '2031-01-01T00:30:00'),
                           ('下一次运行时间', '2031-01-01T00:31:00+08:00'),
                           ('下一次运行时间', '2031-01-01T01:30:00+08:00'),
                           ('下一次运行时间', '2030-12-31T23:30:00+08:00')):
            with self.subTest(field=key, value=value), self.assertRaises(ValueError):
                self.verify([first, {**second, key: value}])
        for key in ('下一次运行时间', '分钟锚点', '任务标识'):
            broken = dict(second)
            del broken[key]
            with self.subTest(missing=key), self.assertRaises(ValueError):
                self.verify([first, broken])


class MemberCadence(unittest.TestCase):
    """The owner and collector run at different minutes on two synthetic profiles."""
    def setUp(self):
        c = self.c = transport.Relay()
        self.addCleanup(c.doCleanups)
        c.setUp()
        claim = c.publish()
        c.run_auto(c.worker, 'finish', '--run', claim['运行号'])
        c.clock += timedelta(minutes=30)
        c.send(claim)

    def worker(self, action='tick', *args):
        return self.c.run_auto(self.c.worker, action, *args)

    def assert_waiting(self, view, action):
        self.assertFalse(view['允许开工'])
        self.assertEqual([e['动作'] for e in view['待投递或核对']], [action])

    def test_hourly_collector_can_work_on_every_confirmed_head(self):
        c = self.c
        for action in ('领取', '续期', '续期'):
            c.clock += timedelta(minutes=30)
            work = self.worker()
            self.assertTrue(work['允许开工'])
            self.assertEqual(work['任务']['动作'], action)
            self.assertTrue(work['本段结束前申请续期'])
            self.assertEqual(batch._board_deadline(work['本段截止']), c.clock + timedelta(minutes=10))
            run = work['运行号']
            renewal = self.worker('queue', '--run', run, '--event', 'renew', '--task', 'A1',
                                  '--head', work['任务']['记录号'])
            self.assert_waiting(renewal, '续期')
            waiting = self.worker('resume', '--run', run)
            self.assertEqual(renewal['待投递或核对'], waiting['待投递或核对'])
            self.assertFalse(waiting['允许开工'])
            self.worker('finish', '--run', run)
            c.clock += timedelta(minutes=30)
            c.send(renewal)

    def checkpoint_segment(self):
        c = self.c
        c.clock += timedelta(minutes=30)
        work = self.worker()
        run, job = work['运行号'], work['任务']
        folder = Path(work['建议批次目录'])
        batch.plan(SimpleNamespace(start='2028-01-01', as_of='2030-01-01', mode='topic', topic='模拟',
                                   group=['X1'], region=[job['地区']], out=folder))
        self.worker('checkpoint', '--run', run, '--task', 'A1', '--head', job['记录号'], '--folder', folder)
        args = SimpleNamespace(workspace=c.worker/'active', table_id=c.table, auto_run=run)
        return work, args, folder

    def test_checkpoint_and_heartbeat_do_not_extend_first_work_segment(self):
        c = self.c
        work, args, folder = self.checkpoint_segment()
        run, job = work['运行号'], work['任务']
        c.clock += timedelta(minutes=6)
        self.worker('heartbeat', '--run', run)
        again = self.worker('resume', '--run', run)
        self.assertTrue(again['允许开工'])
        self.assertEqual(again['本段截止'], work['本段截止'])
        with c.profile(c.worker):
            node = batch._collab_home()[1]
            batch._collab_run_guard(args, folder, node, job, c.rows)
            c.clock += timedelta(minutes=4)
            with self.assertRaisesRegex(ValueError, '本段已结束'):
                batch._collab_run_guard(args, folder, node, job, c.rows)
        self.assert_waiting(self.worker('resume', '--run', run), '续期')

    def test_request_revokes_grant_before_new_acknowledgement(self):
        c = self.c
        work, args, folder = self.checkpoint_segment()
        run, job = work['运行号'], work['任务']
        with c.profile(c.worker):
            node = batch._collab_home()[1]
            batch._collab_run_guard(args, folder, node, job, c.rows)
            waiting = self.worker('queue', '--run', run, '--task', 'A1', '--head', job['记录号'],
                                  '--event', 'renew')
            self.assert_waiting(waiting, '续期')
            with self.assertRaises(ValueError):
                batch._collab_run_guard(args, folder, node, job, c.rows)

    def test_near_expiry_renews_without_granting_work(self):
        self.c.clock += timedelta(minutes=65)  # exactly 25 minutes remain
        self.assert_waiting(self.worker(), '续期')

    def test_owner_offline_until_recovery_and_no_work_before_readback(self):
        c = self.c
        c.clock += timedelta(hours=5)
        proposal = self.worker()
        self.assert_waiting(proposal, '恢复')
        self.worker('finish', '--run', proposal['运行号'])
        c.clock += timedelta(minutes=30)
        c.send(proposal)
        c.clock += timedelta(minutes=30)
        work = self.worker()
        self.assertTrue(work['允许开工'])
        self.assertEqual(work['任务']['动作'], '恢复')
        self.worker('finish', '--run', work['运行号'])
        self.assert_waiting(self.worker(), '续期')

    def test_earlier_readback_keeps_normal_work_window(self):
        work = self.worker()
        self.assertTrue(work['允许开工'])
        self.assertNotIn('本段截止', work)
        self.worker('finish', '--run', work['运行号'])
        self.c.clock += timedelta(minutes=30)
        self.assert_waiting(self.worker(), '续期')
