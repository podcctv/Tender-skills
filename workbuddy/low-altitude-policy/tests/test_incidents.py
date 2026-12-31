"""End-to-end exception reporting against two isolated profiles and synthetic CSV readbacks."""
import argparse
import hashlib
import json
import unittest
from concurrent.futures import ThreadPoolExecutor
from datetime import timedelta
from pathlib import Path

import test_automation as solo
import test_transport as team


def incident(key='log-1', **overrides):
    return dict(dict(事件号=key, 环节='检索', 代码='HTTP_403', 摘要='示例表单访问受限',
                     位置='S0001', 下一步='复查公报'), **overrides)


def matching(view, code='HTTP_403'):
    return [p for p in view.get('异常待投递', []) if code in Path(p['文件']).read_text(encoding='utf-8')]


class OwnerIncidents(unittest.TestCase):
    def setUp(self):
        c = self.client = solo.OwnerAutomationTests()
        self.addCleanup(c.doCleanups)
        c.setUp()
        self.work = c.claim()
        self.job = self.work['任务']

    def arguments(self, body, head=None):
        c = self.client
        path = c.root / 'incident.json'
        path.write_text(json.dumps(body, ensure_ascii=False), encoding='utf-8')
        return ['issue', '--run', self.work['运行号'], '--task', self.job['任务号'],
                '--head', head or self.job['记录号'], '--data', path]

    def issue(self, body):
        return self.client.auto(*self.arguments(body))

    def packet(self, view):
        c = self.client
        items = matching(view)
        self.assertEqual(len(items), 1)
        item = items[0]
        path = Path(item['文件'])
        self.assertTrue(path.resolve().is_relative_to(c.root))
        self.assertEqual(hashlib.sha256(path.read_bytes()).hexdigest(), item['摘要值'])
        self.assertEqual(solo.batch.read(path)['行']['操作端'], c.actor)
        return path

    def test_retry_deduplication_readback_and_new_occurrence(self):
        c = self.client
        before = solo.batch.board_read(c.sheet)
        packet = self.packet(self.issue(incident()))
        c.now += timedelta(minutes=1)
        self.assertEqual(self.packet(self.issue(incident())), packet)
        self.assertEqual(solo.batch.board_read(c.sheet), before)
        row = c.append('--packet', packet)
        self.assertEqual(row['任务号'], c.task)
        self.assertEqual(row['轮次'], self.job['轮次'])
        self.assertEqual(c.board('show')['本人执行中'], [self.job])
        self.assertFalse(matching(self.issue(incident())))
        self.assertFalse(c.auto('prepare', '--packet', packet, *c.window_args(False))['允许写入'])
        self.assertEqual(solo.batch.board_read(c.sheet), before + [row])
        another = self.packet(self.issue(incident('log-2')))
        self.assertNotEqual(another, packet)
        second = c.append('--packet', another)
        self.assertNotEqual(row['记录号'], second['记录号'])
        self.assertEqual(solo.batch.board_read(c.sheet), before + [row, second])
        resumed = c.auto('resume', '--run', self.work['运行号'])
        self.assertEqual(resumed['任务'], self.job)
        self.assertTrue(resumed['允许开工'])
        self.assertFalse(matching(resumed))
        self.assertFalse(resumed.get('待投递或核对'))

    def test_conflicting_key_rejected_before_and_after_ack(self):
        c = self.client
        packet = self.packet(self.issue(incident()))
        changed = incident(摘要='同一事件编号下的另一条记录')
        c.auto(*self.arguments(changed), reject=True)
        c.append('--packet', packet)
        c.auto(*self.arguments(changed), reject=True)
        self.assertEqual(c.board('show')['本人执行中'], [self.job])

    def test_concurrent_reporting_returns_one_durable_packet(self):
        c = self.client
        parser = argparse.ArgumentParser()
        solo.batch.auto_parser(parser.add_subparsers())
        args = parser.parse_args(list(map(str, c.auto_args(*self.arguments(incident())))))
        with ThreadPoolExecutor(max_workers=2) as pool:
            results = list(pool.map(solo.batch.auto_run, [args, args]))
        self.assertEqual(self.packet(results[0]), self.packet(results[1]))
        c.finish(self.work)
        c.now += timedelta(minutes=1)
        resumed = c.tick()
        self.assertTrue(resumed['允许开工'])
        self.assertEqual(self.packet(resumed), self.packet(results[0]))
        self.assertFalse(resumed.get('待投递或核对'))

    def test_old_head_wrong_identity_and_closed_run(self):
        c = self.client
        c.auto(*self.arguments(incident(), head=self.job['上一记录']), reject=True)
        original = c.observation['用户UID']
        c.observation['用户UID'] = 'another-profile'
        c.auto(*self.arguments(incident()), reject=True)
        c.observation['用户UID'] = original
        c.finish(self.work)
        c.auto(*self.arguments(incident()), reject=True)
        self.assertFalse(matching(c.tick()))

    def test_offline_spool_retries_only_on_valid_readback(self):
        c = self.client
        data = self.arguments(incident())[-1]
        stub = ['incident', '--workspace', c.work, '--data', data, '--task', c.task, '--head']
        c.cli(*stub, self.job['上一记录'], reject=True)
        before = c.sheet.read_bytes()
        for count in (1, 0):
            result = c.cli(*stub, self.job['记录号'])
            self.assertEqual(result['新增异常数'], count)
            self.assertFalse(result.get('异常待投递'))
        self.assertEqual(c.sheet.read_bytes(), before)
        c.now += timedelta(minutes=31)
        ready = c.tick()
        c.append('--packet', self.packet(ready))
        confirmed = c.auto('resume', '--run', ready['运行号'])
        self.assertFalse(matching(confirmed))
        self.assertTrue(confirmed['允许开工'])
        self.assertEqual(c.cli(*stub, self.job['记录号'])['新增异常数'], 0)

    def test_corrupt_packet_does_not_disable_business_lane_or_get_overwritten(self):
        c = self.client
        packet = self.packet(self.issue(incident()))
        packet.write_bytes(b'broken packet')
        c.now += timedelta(hours=3)
        wake = c.tick()
        self.assertTrue(wake.get('异常同步提醒'))
        self.assertFalse(wake['允许开工'])
        c.append('--packet', c.packet(wake, '恢复'))
        resumed = c.auto('resume', '--run', wake['运行号'])
        self.assertTrue(resumed['允许开工'])
        self.assertTrue(resumed.get('异常同步提醒'))
        c.finish(resumed)
        self.assertEqual(packet.read_bytes(), b'broken packet')

    def test_batch_reports_preserve_every_observation_across_redelivery(self):
        c = self.client
        entries = [incident('attempt-' + str(i), 位置='S%04d' % i) for i in range(1, 20)]
        first = self.issue(entries)
        again = self.issue(entries)
        self.assertEqual((first['新增异常数'], again['新增异常数']), (19, 0))
        self.assertEqual(matching(first), matching(again))
        for item in matching(first):
            c.append('--packet', Path(item['文件']))
        self.assertFalse(matching(self.issue(entries)))
        report = c.root / 'all.md'
        self.assertEqual(c.board('issues', '--task', c.task, '--out', report)['明细数'], 19)
        text = report.read_text(encoding='utf-8-sig')
        for item in entries:
            self.assertIn(item['位置'], text)

    def sample_checkpoint(self):
        c = self.client
        folder = Path(self.work['建议批次目录'])
        c.cli('plan', '--region', self.job['地区'], '--group', 'Q-B02', '--topic', '演示',
              '--start', '2028-01-01', '--as-of', '2030-04-03', '--out', folder)
        request = ['checkpoint', '--run', self.work['运行号'], '--task', c.task,
                   '--head', self.job['记录号'], '--folder', folder]
        return folder, request

    def test_live_checkpoint_blocks_early_finish_until_explicit_pause(self):
        c = self.client
        _, request = self.sample_checkpoint()
        c.auto(*request)
        finish = ['finish', '--run', self.work['运行号']]
        first = c.auto(*finish)
        self.assertFalse(first['已结束'])
        self.assertEqual(first['本区可执行数'], 3)
        self.assertTrue(matching(first, 'EARLY_FINISH'))
        self.assertEqual(matching(first, 'EARLY_FINISH'), matching(c.auto(*finish), 'EARLY_FINISH'))
        self.assertTrue(c.auto('resume', '--run', self.work['运行号'])['允许开工'])
        paused = c.auto(*finish, '--pause-reason', '用户暂停')
        self.assertFalse(matching(paused, 'COLLECTION_PAUSE'))
        self.assertNotEqual(c.tick()['运行号'], self.work['运行号'])

    def test_checkpoint_import_keeps_audit_and_source_failures_distinct(self):
        c = self.client
        folder, request = self.sample_checkpoint()
        original = c.auto(*request)
        item = next(x for x in original['本批'] if x.get('地区') == self.job['地区'])
        msg = dict(编号=item['编号'], 方法='栏目', 网址='https://example.org/demo',
                   结果='受阻', 原因='页面返回示例拒绝', 下一步='查阅公开公报', 证据='evidence.txt')
        (folder / 'evidence.txt').write_text('demonstration', encoding='utf-8')
        solo.batch.write(folder / 'attempt.json', dict(范围号=original['范围号'], 记录=[msg]))
        c.cli('next', folder, '--record', 'attempt.json')
        first = c.auto(*request)
        second = c.auto(*request)
        self.assertEqual(matching(first, 'SOURCE_BLOCKED'), matching(second, 'SOURCE_BLOCKED'))
        self.assertTrue(matching(first, 'AUDIT_GAP'))
        self.assertTrue(matching(first, 'SOURCE_BLOCKED'))
        for part in first['异常待投递']:
            c.append('--packet', Path(part['文件']))
        report = c.root / 'batch.md'
        info = c.board('issues', '--task', c.task, '--out', report)
        self.assertEqual(info['异常分类']['审计提示'], 3)  # Other scope levels belong to their own tasks.
        self.assertEqual(info['异常分类']['异常'], 1)
        body = report.read_text(encoding='utf-8-sig')
        source = next(line for line in body.splitlines() if '页面返回示例拒绝' in line)
        self.assertIn(item['任务号'], source)
        self.assertIn('查阅公开公报', source)
        self.assertFalse(matching(c.auto(*request), 'SOURCE_BLOCKED'))

    def test_issue_append_without_ack_uses_original_single_writer_barrier(self):
        c = self.client
        packet = self.packet(self.issue(incident()))
        grant = c.auto('prepare', '--packet', packet, *c.window_args(False))
        self.assertTrue(grant['允许写入'])
        with c.sheet.open('ab') as f:
            f.write((grant['数据行'] + '\r\n').encode('utf-8'))
        c.now += timedelta(minutes=31)
        interrupted = c.tick()
        self.assertFalse(interrupted['允许开工'])
        self.assertEqual(interrupted['在途记录号'], grant['记录号'])
        c.auto('confirm', '--packet', packet, *c.window_args(True))
        current = c.auto('resume', '--run', interrupted['运行号'])
        self.assertFalse(matching(current))
        self.assertEqual(current['任务'], self.job)
        self.assertEqual(sum(r['记录号'] == grant['记录号'] for r in solo.batch.board_read(c.sheet)), 1)

    def test_pending_incident_does_not_displace_recovery(self):
        c = self.client
        packet = self.packet(self.issue(incident()))
        c.now += timedelta(hours=6)
        wake = c.tick()
        self.assertFalse(wake['允许开工'])
        c.append('--packet', c.packet(wake, '恢复'))
        current = c.auto('resume', '--run', wake['运行号'])
        self.assertTrue(current['允许开工'])
        self.assertEqual(current['任务']['上一记录'], self.job['记录号'])
        self.assertEqual(self.packet(current), packet)
        c.append('--packet', packet)
        self.assertEqual(c.board('show')['本人执行中'], [current['任务']])

    def test_path_and_authorization_value_never_leave_the_device(self):
        c = self.client
        # Neither the mounted workspace nor the credential-like text belongs in a shared issue.
        body = incident(摘要='本轮访问失败 ' + str(c.work / 'private-source.html'),
                        下一步='检查 Authorization: Bearer fake-access-string 后重试')
        packet = self.packet(self.issue(body))
        c.append('--packet', packet)
        dest = c.root / 'report.md'
        c.board('issues', '--task', c.task, '--out', dest)
        for path in (packet, c.sheet, dest):
            data = path.read_text(encoding='utf-8-sig')
            self.assertIn('HTTP_403', data)
            self.assertNotIn('private-source', data)
            self.assertNotIn('fake-access-string', data)

    def test_markdown_report_only_uses_confirmed_rows(self):
        c = self.client
        packet = self.packet(self.issue(incident()))
        pending = c.root / 'pending.md'
        c.board('issues', '--out', pending)
        self.assertNotIn('HTTP_403', pending.read_text(encoding='utf-8-sig'))
        c.append('--packet', packet)
        confirmed = c.root / 'report.md'
        before = c.sheet.read_bytes()
        c.board('issues', '--out', confirmed)
        self.assertEqual(before, c.sheet.read_bytes())
        body = confirmed.read_text(encoding='utf-8-sig')
        for label in (c.task, 'HTTP_403', 'S0001', '示例表单访问受限', '复查公报'):
            self.assertIn(label, body)
        self.assertNotIn(str(c.work), body)
        self.assertNotIn(c.observation['用户UID'], body)
        c.cli('board', 'issues', '--sheet', c.sheet, '--table-id', c.table, '--out', confirmed, reject=True)
        self.assertEqual(confirmed.read_text(encoding='utf-8-sig'), body)


class MemberIncidents(unittest.TestCase):
    def setUp(self):
        c = self.client = team.Relay()
        self.addCleanup(c.doCleanups)
        c.setUp()
        claim = c.publish()
        c.send(claim)
        self.run = claim['运行号']
        work = c.run_auto(c.worker, 'resume', '--run', self.run)
        self.assertTrue(work['允许开工'])
        self.job = work['任务']

    def issue(self, body):
        c = self.client
        return c.run_auto(c.worker, 'issue', '--run', self.run, '--task', self.job['任务号'],
                          '--head', self.job['记录号'], '--data', c.doc('incident.json', body))

    def test_origin_checked_owner_appends_member_acknowledges(self):
        c = self.client
        view = self.issue(incident())
        packets = matching(view)
        self.assertEqual(len(packets), 1)
        request = {'待投递或核对': packets}
        before = list(c.rows)
        with self.assertRaises(ValueError):
            c.send(request, uid='different-user')
        self.assertEqual(c.rows, before)
        c.send(request)
        c.send(request, repeat=True)
        self.assertEqual(len(c.rows), len(before) + 1)
        self.assertEqual(c.rows[-1]['操作端'], c.person)
        self.assertEqual(c.rows[:-1], before)
        resumed = c.run_auto(c.worker, 'resume', '--run', self.run)
        self.assertTrue(resumed['允许开工'])
        self.assertEqual(resumed['任务'], self.job)
        self.assertFalse(matching(resumed))
        self.assertFalse(matching(self.issue(incident())))
        self.assertFalse(resumed.get('待投递或核对'))

    def test_summary_export_requires_owner_device(self):
        c = self.client
        c.send({'待投递或核对': matching(self.issue(incident()))})
        parser = argparse.ArgumentParser()
        team.b.board_parser(parser.add_subparsers())
        report = c.top / 'owner-only.md'
        sheet = c.top / 'readback.csv'
        team.b.board_write(sheet, c.rows)
        args = parser.parse_args(['board', 'issues', '--sheet', str(sheet), '--table-id', c.table,
                                  '--out', str(report), '--task', self.job['任务号']])
        with c.profile(c.worker), self.assertRaises(ValueError):
            team.b.board_run(args)
        self.assertFalse(report.exists())
        with c.profile(c.owner):
            team.b.board_run(args)
        self.assertIn('HTTP_403', report.read_text(encoding='utf-8-sig'))

    def test_rehashed_incident_cannot_be_reassigned_to_owner(self):
        c = self.client
        row = team.b.read(Path(matching(self.issue(incident()))[0]['文件']))['行']
        for change in (dict(操作端=c.rows[0]['操作端']), dict(轮次='2'), dict(任务号='A2')):
            edited = team.b._board_event(**dict(row, 记录号='', **change))
            with self.subTest(change=change), self.assertRaises(ValueError):
                team.b._board_state(c.rows + [edited], c.table)


if __name__ == '__main__':
    unittest.main()
