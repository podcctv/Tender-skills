"""Synthetic, offline client history and metering. Never open a client profile."""
import copy
from datetime import datetime, timedelta, timezone
import json
import unittest

from test_automation import batch as b


class DayRuns(unittest.TestCase):
    start = datetime(2030, 1, 1, 10, 35, tzinfo=timezone(timedelta(hours=8)))
    end = start + timedelta(hours=24)
    plan = 'private-client-plan'

    def stamp(self, minutes):
        return (self.start + timedelta(minutes=minutes)).isoformat()

    def row(self, minute=0, kind='定时', state='成功', **extra):
        r = dict(任务标识=self.plan, 运行标识='private-run-' + str(minute), 触发来源=kind,
                 状态=state, 开始时间=self.stamp(minute))
        if state in ('成功', '失败', '取消'):
            r['结束时间'] = self.stamp(minute + 1)
        return {**r, **extra}

    def history(self, *rows, **extra):
        return {**dict(读取时间=self.stamp(1441), 统计开始=self.stamp(0), 统计结束=self.stamp(1440),
                       清单完整=True, 总条数=len(rows), hasMore=False, 运行记录=list(rows)), **extra}

    def reading(self, minute=0, **extra):
        return {**dict(任务标识=self.plan, 运行标识='private-run-' + str(minute), 开始时间=self.stamp(minute),
                       输入=80, 输出=20, 缓存=40, 总量=100), **extra}

    def usage(self, *rows, **extra):
        return {**dict(读取时间=self.stamp(1441), 来源='客户端运行用量', 用量记录=list(rows)), **extra}

    def measure(self, history, usage=None, minute=1441, plan=None):
        when = self.start + timedelta(minutes=minute)
        return b._dayruns_measure(history, usage, self.plan if plan is None else plan, self.start, self.end, when)

    def test_missing_unknown_and_verified_empty_are_distinct(self):
        for h, status in ((None, '来源不可得'), ({}, '未核实'), (self.history(清单完整=False), '部分覆盖')):
            r = self.measure(h)
            self.assertEqual(r['历史状态'], status)
            self.assertIsNone(r['已观测触发数'])
            self.assertIsNone(r['定时成功次数'])
            self.assertEqual(r['可判定小时数'], 0)
            self.assertEqual(r['Token']['状态'], '来源不可得')
            self.assertIsNone(r['Token']['总量'])
        r = self.measure(self.history())
        self.assertTrue(r['历史范围完整'])
        self.assertEqual((r['已观测触发数'], r['可判定小时数'], r['可判定未见定时小时数']), (0, 24, 24))
        self.assertIsNone(r['Token']['平均每次'])

    def test_kinds_and_codes_do_not_substitute_for_scheduled_success(self):
        rows = [self.row(), self.row(1), self.row(60, state='失败', errorCode='automation-rate-limited'),
                self.row(62, 'missed'), self.row(123, 'manual'), self.row(180, 'custom-private-kind'),
                self.row(241, state='未知', error={'code': 'restart_interrupted'}),
                self.row(305, '补跑', '失败', error_code='automation-rate-limited'),
                self.row(362, state='执行中'), self.row(420, state='取消'),
                self.row(480, state='失败', error='message mentions automation-rate-limited private-message')]
        r = self.measure(self.history(*rows))
        self.assertEqual((r['已观测触发数'], r['已观测成功数'], r['终态未核数']), (11, 5, 2))
        self.assertEqual((r['定时次数'], r['定时成功次数'], r['定时失败次数']), (7, 2, 2))
        self.assertEqual((r['定时限流次数'], r['限流失败数'], r['重启中断标记数']), (1, 2, 1))
        self.assertEqual((r['手动次数'], r['补跑次数'], r['来源不明次数']), (1, 2, 1))
        self.assertEqual((r['定时触发覆盖小时数'], r['定时成功覆盖小时数'], r['可判定小时数']), (6, 1, 23))
        self.assertNotIn('private', json.dumps(r, ensure_ascii=False))

    def test_clientmap_normalized_and_raw_match(self):
        r = dict(automation_id=self.plan, id='private-run-0', started_at=int(self.start.timestamp()),
                 finished_at=self.stamp(1), success=1, metadata_json='{"runKind":"scheduled"}')
        raw = dict(read_at=self.stamp(1441), since=self.stamp(0), until=self.stamp(1440),
                   complete=True, total=1, pages_complete=True, runs=[r])
        mapped, _ = b._clientmap_history(raw, [self.plan], self.end + timedelta(minutes=1))
        self.assertEqual(self.measure(raw), self.measure(mapped))
        self.assertEqual(self.measure(mapped)['定时成功次数'], 1)

    def test_cross_window_start_and_finish_are_not_reassigned(self):
        rows = [self.row(-1), self.row(), self.row(1439), self.row(1440)]
        h = self.history(*rows, 统计开始=self.stamp(-1))
        u = self.usage(*(self.reading(i) for i in (-1, 0, 1439, 1440)))
        before = copy.deepcopy((h, u))
        r = self.measure(h, u)
        self.assertEqual((r['已观测触发数'], r['已观测成功数'], r['跨界未结数'], r['窗口外记录数']), (2, 1, 1, 2))
        self.assertEqual((r['Token']['总量'], r['Token']['状态']), (100, '部分覆盖'))
        self.assertEqual(before, (h, u))

    def test_conflicts_checked_before_time_filter(self):
        key = self.row()
        h = self.history(key, dict(key), self.row(-2, 运行标识=key['运行标识']),
                         self.row(62), self.row(63, 任务标识='unrelated-private'), 统计开始=self.stamp(-3))
        r = self.measure(h, self.usage(self.reading()))
        self.assertEqual((r['同号冲突数'], r['重复记录数'], r['其他计划记录数']), (1, 1, 1))
        self.assertEqual((r['已观测触发数'], r['可判定小时数']), (1, 1))
        self.assertFalse(r['历史范围完整'])
        self.assertIsNone(r['Token']['总量'])
        d = self.measure(self.history(key, dict(key), 总条数=1))
        self.assertEqual((d['定时次数'], d['历史范围完整']), (1, True))

    def test_elapsed_hours_and_independent_snapshot_cutoffs(self):
        h = self.history(self.row(1), self.row(63), self.row(121), self.row(170),
                         统计结束=self.stamp(130), 读取时间=self.stamp(130))
        r = self.measure(h, minute=150)
        self.assertEqual((r['已结束小时数'], r['已观测触发数'], r['定时触发覆盖小时数']), (2, 3, 2))
        self.assertEqual(r['历史异常记录数'], 1)
        self.assertFalse(r['历史范围完整'])
        future = self.measure(h, minute=129)
        self.assertEqual(future['历史状态'], '未核实')
        self.assertIsNone(future['已观测成功数'])
        self.assertEqual(self.measure(None, minute=-1)['已结束小时数'], 0)
        partial = self.measure(self.history(self.row(70), 统计开始=self.stamp(15),
                                            统计结束=self.stamp(210), 读取时间=self.stamp(210)))
        self.assertEqual((partial['可判定小时数'], partial['可判定未见定时小时数']), (2, 1))

    def test_incomplete_or_invalid_snapshots_cannot_establish_absence(self):
        for edit in [dict(hasMore=True), dict(hasMore=None), dict(分页完整=False), dict(总条数=True),
                     dict(清单完整=False), dict(统计开始=None), dict(总条数=3)]:
            r = self.measure(self.history(self.row(0, '手动'), **edit))
            self.assertFalse(r['历史范围完整'])
            self.assertEqual(r['可判定小时数'], 0)
        for row in [None, self.row(结束时间=None), self.row(success=False), self.row(runKind='manual'),
                    self.row(errorCode='private-code'), self.row(开始时间='2030-01-01T10:35:00'),
                    self.row(运行标识=''), self.row(状态='执行中'), self.row(任务标识='unrelated')]:
            r = self.measure(self.history(row))
            self.assertIsNone(r['定时成功次数'])
            self.assertFalse(r['历史范围完整'])
        self.assertIsNone(self.measure(self.history(self.row()), plan='')['已观测触发数'])

    def test_embedded_metering_with_duplicate_external_source(self):
        detail = dict(source='client_usage', input_tokens=80, output_tokens=20, cached_tokens=40)
        h = self.history(self.row(usage=detail), self.row(60, '补跑'))
        utc = self.start.astimezone(timezone.utc).isoformat()
        u = self.usage(self.reading(开始时间=utc), self.reading(60, 输入=0, 输出=0, 缓存=0, 总量=0),
                       来源='服务商用量明细')
        t = self.measure(h, u)['Token']
        self.assertEqual(t['状态'], '已观测运行全覆盖')
        self.assertEqual((t['覆盖运行数'], t['重复记录数'], t['平均每次']), (2, 1, 50))
        self.assertEqual((t['输入'], t['输出'], t['缓存'], t['总量']), (80, 20, 40, 100))
        self.assertEqual(self.measure(h)['Token']['状态'], '部分覆盖')

    def test_metering_requires_identity_time_and_origin(self):
        h = self.history(self.row())
        for u in [self.usage(self.reading(任务标识='other')), self.usage(self.reading(运行标识='other')),
                  self.usage(self.reading(开始时间=self.stamp(1))), self.usage(self.reading(开始时间=None)),
                  self.usage(self.reading(), 读取时间=self.stamp(0)),
                  self.usage(self.reading(), 读取时间=self.stamp(1442)),
                  self.usage(self.reading(), 来源='private-estimate'), self.usage(self.reading(), 来源=None),
                  self.usage(self.reading(estimated=True)), self.usage(self.reading(), estimated=True),
                  self.usage(self.reading(来源='provider_usage')), self.usage(None), {}]:
            t = self.measure(h, u)['Token']
            self.assertEqual(t['状态'], '未核实')
            self.assertIsNone(t['总量'])
            self.assertNotIn('private', json.dumps(t))

    def test_metering_conflicts_and_invalid_counts(self):
        h = self.history(self.row(), self.row(1))
        for edit in [dict(缓存=81), dict(输入=True), dict(输出='20'), dict(总量=140),
                     dict(缓存=-1), dict(输入=80.), dict(prompt_tokens=81)]:
            t = self.measure(h, self.usage(self.reading(**edit)))['Token']
            self.assertIsNone(t['总量'])
            self.assertIsNone(t['平均每次'])
        a, other = self.reading(), self.reading(输入=100, 总量=120)
        for rows in ([a, other, a], [other, a, a]):
            t = self.measure(h, self.usage(*rows, self.reading(1)))['Token']
            self.assertEqual((t['同号冲突数'], t['覆盖运行数'], t['总量']), (1, 1, 100))
            self.assertEqual(t['状态'], '部分覆盖')

    def test_unknown_dimensions_are_not_zero(self):
        h = self.history(self.row(), self.row(1))
        t = self.measure(h, self.usage(self.reading(输入=None, 输出=None, 缓存=None),
                                       self.reading(1, 总量=None, 输出=None, 缓存=None)))['Token']
        self.assertEqual((t['总量'], t['输入'], t['覆盖运行数']), (100, 80, 1))
        self.assertIsNone(t['输出'])
        self.assertIsNone(t['缓存'])
        self.assertEqual(t['字段覆盖运行数'], dict(总量=1, 输入=1, 输出=0, 缓存=0))
        self.assertEqual(t['状态'], '部分覆盖')

    def test_conflicting_clock_or_invalid_copy_cannot_hide_an_unverified_charge(self):
        h = self.history(self.row())
        for wrong in [self.reading(开始时间=self.stamp(1)), self.reading(总量=999),
                      self.reading(run_id='private-wrong'), self.reading(估算=True)]:
            t = self.measure(h, self.usage(self.reading(), wrong))['Token']
            self.assertIsNone(t['总量'])
            self.assertEqual((t['状态'], t['同号冲突数']), ('未核实', 1))
        h = self.history(self.row(估算=True, 用量=dict(来源='客户端运行用量', 总量=50)))
        self.assertIsNone(self.measure(h)['Token']['总量'])

    def test_every_hour_covered_only_after_time_passes(self):
        rows = [self.row(i * 60) for i in range(24)]
        h = self.history(*rows)
        u = self.usage(*(self.reading(i * 60) for i in range(24)))
        r = self.measure(h, u)
        self.assertEqual((r['定时成功覆盖小时数'], r['可判定小时数'], r['Token']['总量']), (24, 24, 2400))
        h = self.history(*rows, 统计结束=self.stamp(1382), 读取时间=self.stamp(1382))
        early = self.measure(h, minute=1382)
        self.assertEqual((early['定时成功次数'], early['定时成功覆盖小时数']), (24, 23))
        self.assertFalse(early['历史范围完整'])
